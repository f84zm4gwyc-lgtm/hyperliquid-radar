"""Public BLS calendar snapshot for the existing GitHub observation job. Standard library only."""
import json
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from urllib.request import Request, build_opener, HTTPRedirectHandler

NY=ZoneInfo('America/New_York')
ICS='https://www.bls.gov/schedule/news_release/bls.ics'
KEYS={'CPI':'Consumer Price Index','NFP':'Employment Situation',
      'PPI':'Producer Price Index','JOLTS':'Job Openings and Labor Turnover'}
ARCHIVE='https://raw.githubusercontent.com/f84zm4gwyc-lgtm/hyperliquid-radar/main/radar-audit/data/bls.json'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def parse(raw):
    text=re.sub(r'\r?\n[ \t]', '', raw.decode('utf-8-sig')).replace('\r','')
    if 'END:VCALENDAR' not in text or len(text)>2500000:
        raise ValueError('incomplete calendar')
    result=set()
    for block in re.findall(r'BEGIN:VEVENT\n(.*?)END:VEVENT', text, re.S):
        if re.search(r'^STATUS:(CANCELLED|TENTATIVE)', block, re.M | re.I):
            continue
        name=re.search(r'^SUMMARY(?:;[^:\n]*)?:(.+)$', block, re.M)
        date=re.search(r'^DTSTART(?:;TZID="?(America/New_York|US/Eastern|Eastern Standard Time)"?)?:(\d{8}T\d{6})(Z?)$', block, re.M)
        if not name or not date or (date[1] and date[3]):
            continue
        when=datetime.strptime(date[2], '%Y%m%dT%H%M%S').replace(tzinfo=timezone.utc if date[3] else NY)
        for key, pattern in KEYS.items():
            if re.match(pattern+r'\b', name[1].strip(), re.I):
                result.add((key,int(when.timestamp())))
    if not result:
        raise ValueError('no recognized events')
    return sorted(result,key=lambda r:r[1])


def validate(raw,now):
    if len(raw)>10000:raise ValueError('archive size')
    obj=json.loads(raw)
    at=obj['checked']
    if obj['source']!=ICS or type(at)!=int or not 0<=now-at<=86400:
        raise ValueError('expired')
    rows=obj['events']
    if not 1<=len(rows)<=40:raise ValueError('count')
    seen=set()
    for key,ts in rows:
        if key not in KEYS or type(ts)!=int or not -86400<=ts-at<=100*86400 or (key,ts) in seen:
            raise ValueError('event')
        local=datetime.fromtimestamp(ts,NY)
        if local.weekday()>4 or not 7<=local.hour<=18 or local.second:
            raise ValueError('time')
        seen.add((key,ts))
    return at,rows


def publish(path,now):
    if path.exists():
        try:
            if now-validate(path.read_bytes(),now)[0]<6*3600:return
        except (ValueError,TypeError,KeyError):pass
    request=Request(ICS,headers={'User-Agent':'CryptoRadarObserver/1.0 calendar','Accept':'text/calendar'})
    with build_opener(NoRedirect).open(request,timeout=12) as res:
        data=res.read(2500001)
    if len(data)>2500000:raise ValueError('size')
    events=[(k,t) for k,t in parse(data) if -86400<=t-now<=100*86400]
    raw=json.dumps(dict(checked=now,events=events,source=ICS),indent=2).encode()
    validate(raw,now)
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.tmp')
    tmp.write_bytes(raw)
    tmp.replace(path)
    print('BLS public events archived:',len(events))
