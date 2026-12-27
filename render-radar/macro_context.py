"""Read-only US event risk. No order, strategy, notification or account calls."""
import bls_archive
import asyncio,csv,io,logging,math,re,time
from datetime import datetime,timedelta
from html.parser import HTMLParser
from zoneinfo import ZoneInfo
from aiohttp import ClientSession,ClientTimeout

NY=ZoneInfo('America/New_York')
PARIS=ZoneInfo('Europe/Paris')
BEA='https://www.bea.gov/news/schedule'
FED='https://www.federalreserve.gov/newsevents/'
BLS='https://www.bls.gov/schedule/'
FRED='https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS2,DGS10'
LABELS={'CPI':'Inflation CPI','NFP':'Emploi et chômage','PPI':'Prix à la production','JOLTS':'Offres d’emploi JOLTS','GDP':'PIB américain','PCE':'Revenus et dépenses · inflation PCE','FOMC':'Décision de la Fed','PRESS':'Conférence de la Fed','MIN':'Compte rendu de la Fed'}
KEYS={'BLS':{'CPI':'Consumer Price Index','NFP':'Employment Situation','PPI':'Producer Price Index','JOLTS':'Job Openings and Labor Turnover'},'BEA':{'PCE':'Personal Income and Outlays','GDP':'GDP|Gross Domestic Product'}}
CACHE={}
LOG=logging.getLogger('macro')
def url(src,d):
    if src=='BEA':return BEA
    if src=='BLS':return BLS+d.strftime('%Y/%m_sched_list.htm')
    return FED+d.strftime('%Y-%B').lower()+'.htm'

def event(src,key,d,link,quality='live'):
    return dict(at=int(d.timestamp()),name=LABELS[key],key=key,source=src,url=link,quality=quality)

# Dated backup, never treated as a successful refresh. All times are US Eastern.
def backup():
    from lab_live import FED as dates
    for date in dates:
        d=datetime.strptime(date+'1400','%Y%m%d%H%M').replace(tzinfo=NY)
        yield event('Fed','FOMC',d,'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm','reference')
    for src,key,date in [('BEA','GDP','202612230830'),('BEA','PCE','202612230830'),('Fed','MIN','202612301400'),('BLS','JOLTS','202701051000'),('BLS','NFP','202701080830'),('BLS','CPI','202701130830'),('BLS','PPI','202701140830'),
                         ('BLS','JOLTS','202702021000'),('BLS','NFP','202702050830'),
                         ('BLS','CPI','202702110830'),('BLS','PPI','202702120830'),
                         ('BLS','NFP','202703050830'),('BLS','JOLTS','202703091000'),
                         ('BLS','CPI','202703100830'),('BLS','PPI','202703120830')]:
        d=datetime.strptime(date,'%Y%m%d%H%M').replace(tzinfo=NY)
        yield event(src,key,d,url(src,d),'reference')

class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[]
        self.ignore=0
    def handle_starttag(self,tag,attrs):
        if tag in ('style','script'):self.ignore+=1
        if tag=='tr':self.parts.append('|')
    def handle_endtag(self,tag):
        if tag in ('style','script'):self.ignore=max(0,self.ignore-1)
    def handle_data(self,data):
        if not self.ignore:self.parts.append(data)

def parse_schedule(raw,src,base,link):
    parser=Text()
    parser.feed(raw.decode('utf-8-sig',errors='replace'))
    text=' '.join(' '.join(parser.parts).split())
    out=[]
    if src=='Fed':
        if 'FOMC Meetings' not in text:raise ValueError('Fed format')
        for match in re.finditer(r'(\d{1,2}:\d\d) ([ap])\.m\. FOMC (Minutes|Press Conference|Meeting)\b(.{0,180}?)(?=\d{1,2}:\d\d [ap]\.m\.|$)',text.split('FOMC Meetings',1)[1].split('Statistical Releases')[0][:700].strip(),re.I):
            clock,amp,name,tail=match.groups()
            day=re.search(r'(?:^|\s)(\d{1,2})\s*$',tail)
            if not day or ('-' in tail and len(re.findall(r'\d+',tail))<3):continue
            t=datetime.strptime(clock+amp+'M','%I:%M%p')
            d=base.replace(day=int(day[1]),hour=t.hour,minute=t.minute,second=0,microsecond=0)
            out.append(event(src,{'minutes':'MIN','meeting':'FOMC','press conference':'PRESS'}[name.lower()],d,link))
    else:
        year=base.year
        for row in text.split('|'):
            y=re.search(r'Year\s+(20\d\d)',row)
            if y:year=int(y[1])
            m=re.search(r'([A-Z][a-z]+ \d{1,2})(?:, (20\d\d))?\s+(\d{1,2}:\d\d [AP]M)\b',row)
            if not m or re.search('cancelled|canceled|postponed',row,re.I):continue
            for key,pattern in KEYS[src].items():
                if not re.search(r'\b(?:'+pattern+r')\b',row[m.end():],re.I):continue
                d=datetime.strptime(f'{m[1]} {m[2] or year} {m[3]}','%B %d %Y %I:%M %p').replace(tzinfo=NY)
                if src=='BLS' and (d.year,d.month)!=(base.year,base.month):continue
                out.append(event(src,key,d,link))
    if not out:raise ValueError('no recognized events')
    return out

def rates(raw,now):
    rows={}
    for row in csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))):
        date=datetime.strptime(row.get('observation_date') or row['DATE'],'%Y-%m-%d').date()
        if date>now.date() or date in rows:raise ValueError('date')
        if any(row[k] in ('','.') for k in ('DGS2','DGS10')):continue
        values=[float(row[k]) for k in ('DGS2','DGS10')]
        if not all(math.isfinite(x) and -5<x<30 for x in values):raise ValueError('yield')
        rows[date]=values
    prev,last=sorted(rows)[-2:]
    if (now.date()-last).days>4 or (last-prev).days>5:raise ValueError('stale')
    return dict(date=str(last),prev=str(prev),values=rows[last],bp=[round((a-b)*100) for a,b in zip(rows[last],rows[prev])])

async def fetch(session,link):
    async with session.get(link,allow_redirects=False) as r:
        if r.status!=200:raise ValueError('HTTP '+str(r.status))
        buf=bytearray()
        async for part in r.content.iter_chunked(32768):
            buf.extend(part)
            if len(buf)>2500000:raise ValueError('size')
        return bytes(buf)

ICS = BLS + 'news_release/bls.ics'


def ical(raw):
    return [event('BLS',key,datetime.fromtimestamp(ts,NY),ICS) for key,ts in bls_archive.parse(raw)]


TREASURY='https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month='

def treasury(pages,now):
    from xml.etree import ElementTree as ET
    rows=['DATE,DGS2,DGS10']
    for raw in pages:
        if b'<!' in raw.upper() and (b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper()):
            raise ValueError('unsafe XML')
        for entry in ET.fromstring(raw).iter():
            if entry.tag.split('}')[-1]!='properties':continue
            fields={v.tag.split('}')[-1]:v.text for v in entry}
            if all(fields.get(k) for k in ('NEW_DATE','BC_2YEAR','BC_10YEAR')):
                rows.append(','.join([fields['NEW_DATE'][:10],fields['BC_2YEAR'],fields['BC_10YEAR']]))
    return dict(rates('\n'.join(rows).encode(),now),provider='U.S. Treasury')


async def fallback_rates(session,now):
    pages=[]
    for date in (now,now.replace(day=1)-timedelta(days=1)):
        try:
            pages.append(await fetch(session,TREASURY+date.strftime('%Y%m')))
            return treasury(pages,now)
        except (ValueError,IndexError):
            if now.day>7:raise
    raise ValueError('missing yields')


async def archive(session,jobs):
    if not any(src=='BLS' and not CACHE[src,link][2] for src,d,link in jobs):return
    try:
        ts,items=bls_archive.validate(await fetch(session,bls_archive.ARCHIVE),time.time())
        for src,d,link in jobs:
            if src!='BLS' or CACHE[src,link][2] or CACHE[src,link][0]>=ts:continue
            rows=[event('BLS',key,datetime.fromtimestamp(t,NY),ICS,'cache') for key,t in items
                  if datetime.fromtimestamp(t,NY).strftime('%Y%m')==d.strftime('%Y%m')]
            if rows:CACHE[src,link]=(ts,rows,False)
        LOG.info('MACRO BLS archive ts=%d',ts)
    except Exception as exc:
        LOG.info('MACRO BLS archive unavailable %s',type(exc).__name__)


async def update():
    base=datetime.now(NY).replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    nxt=(base+timedelta(days=32)).replace(day=1)
    jobs=[(s,d,url(s,d)) for s in ('BLS','Fed') for d in (base,nxt)]
    jobs.extend([('BEA',base,BEA),('FRED',base,FRED+'&cosd='+str((datetime.now(NY)-timedelta(days=20)).date()))])
    async with ClientSession(timeout=ClientTimeout(total=12),headers={'User-Agent':'BTC-Radar/4.3 public calendar reader'}) as session:
        async def one(src,d,link):
            key=(src,link)
            try:
                raw=await fetch(session,link)
                data=await asyncio.to_thread(rates,raw,datetime.now(NY)) if src=='FRED' else await asyncio.to_thread(parse_schedule,raw,src,d,link)
                CACHE[key]=(int(time.time()),data,True)
            except Exception as exc:
                if src=='FRED':
                    try:
                        result=await fallback_rates(session,datetime.now(NY))
                        CACHE[key]=(int(time.time()),result,True)
                        LOG.info('MACRO Treasury date=%s',result['date'])
                        return
                    except Exception as err:
                        LOG.info('MACRO Treasury unavailable %s',type(err).__name__)
                at,data,_=CACHE.get(key,(0,[],False))
                CACHE[key]=(at,data,False)
                LOG.info('MACRO source %s %s %s',src,d.strftime('%Y-%m'),str(exc)[:50])
        await asyncio.gather(*(one(*j) for j in jobs))
        failed = {(d.year,d.month) for src,d,link in jobs if src=='BLS' and not CACHE[src,link][2]}
        if failed:
            try:
                items = ical(await fetch(session, ICS))
                for src,d,link in jobs:
                    if src!='BLS' or (d.year,d.month) not in failed:continue
                    rows = [e for e in items if datetime.fromtimestamp(e['at'],NY).strftime('%Y%m')==d.strftime('%Y%m')]
                    if rows:
                        CACHE[src,link]=(int(time.time()),rows,True)
                        LOG.info('MACRO BLS iCal %s events=%d',d.strftime('%Y-%m'),len(rows))
            except Exception as exc:
                LOG.info('MACRO BLS iCal unavailable %s',type(exc).__name__)
            await archive(session,jobs)
    for k in set(CACHE)-{(s,l) for s,d,l in jobs}:del CACHE[k]

def summary(now):
    events={}
    sources={}
    yields=None
    for (src,link),(at,items,ok) in CACHE.items():
        age=now-at
        live=ok and 0<=age<3600
        if src=='FRED':
            if live:yields=items
            continue
        if not 0<=age<86400:continue
        for item in items:
            if -1800<=item['at']-now<=60*86400:
                events[item['key'],item['at']]=dict(item,quality='live' if live else 'cache',observed=at)
                if live:sources[src]=max(at,sources.get(src,0))
    for item in backup():
        if not -1800<=item['at']-now<=60*86400:continue
        if item['source']=='BLS':
            link=url('BLS',datetime.fromtimestamp(item['at'],NY))
            seen,rows,ok=CACHE.get(('BLS',link),(0,[],False))
            if ok and 0<=now-seen<3600 and any(e['key']==item['key'] for e in rows):continue
        if any(x['key']==item['key'] and abs(x['at']-item['at'])<14*86400 for x in events.values()):continue
        events[item['key'],item['at']]=item
    ordered=sorted(events.values(),key=lambda x:x['at'])
    near=[e for e in ordered if -1800<=e['at']-now<=3600]
    horizon=[e for e in ordered if 3600<e['at']-now<=43200]
    missing=sorted({'Fed','BLS','BEA'}-set(sources))
    for (src,link),(at,items,ok) in CACHE.items():
        if src in ('Fed','BLS','BEA') and (not ok or not 0<=now-at<3600) and src not in missing:
            missing.append(src)
    state='proche' if near else 'horizon' if horizon else 'partiel' if missing or any(e['quality']!='live' for e in ordered) else 'suivi'
    return dict(state=state,events=ordered[:16],sources=sources,missing=missing,rates=yields,checked=int(now))

async def monitor():
    while True:
        try:
            await update()
            s=summary(time.time())
            LOG.info('MACRO agenda %s sources=%s rates=%s events=%s',s['state'],list(s['sources']),bool(s['rates']),[(x['key'],x['at'],x['quality']) for x in s['events'][:8]])
        except Exception:LOG.exception('MACRO unavailable')
        await asyncio.sleep(1800)
