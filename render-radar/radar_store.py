"""One application instance; atomic shared reservations across redeploys."""
import json, time, os, math

def validate(record):
    if not isinstance(record,dict) or record.get('side') not in ('SHORT','LONG'):return False
    if not all(isinstance(record.get(k),(float,int)) and math.isfinite(record[k]) and record[k]>0 for k in ('price','stop','at')):return False
    return str(record.get('id','')).startswith(record['side']+'-') and record['id'].split('-',1)[1].isdigit()

class Journal:
    def __init__(self,db,remote=None):
        self.db=db
        self.remote=remote
        if not remote and os.getenv('RADAR_CACHE_URL'):
            from redis.asyncio import Redis
            self.remote=Redis.from_url(os.environ['RADAR_CACHE_URL'],decode_responses=True,
                                       socket_timeout=2,socket_connect_timeout=2,retry_on_timeout=False)
        db.execute('CREATE TABLE IF NOT EXISTS radar_journal (k TEXT PRIMARY KEY, v TEXT)')
        db.commit()
        self.pending={}
        self.last_error=self.get('failure') or ''
    def get(self,k):
        row=self.db.execute('SELECT v FROM radar_journal WHERE k=?',(k,)).fetchone()
        return row[0] if row else None
    def put(self,k,v):
        self.db.execute('INSERT OR REPLACE INTO radar_journal VALUES (?,?)',(k,v))
        self.db.commit()
    async def sync(self,items):
        for x in items:self.pending[x['id']]=json.dumps(x)
        if self.remote:
            if self.pending:
                await self.remote.hset('btc4:events',mapping=self.pending)
                self.pending.clear()
            entries=await self.remote.hgetall('btc4:events')
            records=[json.loads(v) for v in entries.values()]
            items=sorted((x for x in records if validate(x)),key=lambda x:-x['at'])
            if len(items)>100:
                await self.remote.hdel('btc4:events',*[x['id'] for x in items[100:]])
            error=await self.remote.get('btc4:failure')
            if error is not None:self.last_error=error
        else:self.pending.clear()
        self.put('history',json.dumps(items[:12]))
        return items[:12]
    async def reserve(self,day):
        if self.db.execute('SELECT 1 FROM short_sent WHERE day=?',(day,)).fetchone():return False
        key='btc4:day:'+day
        if self.remote:
            # Unknown delivery stays locked. Do not retry an ambiguous POST.
            if not await self.remote.set(key,'pending',nx=True,ex=172800):return False
        self.db.execute('INSERT INTO short_sent VALUES (?)',(day,))
        self.db.commit()
        return True
    async def result(self,day,status):
        self.last_error='' if status=='sent' else time.strftime('%Y-%m-%d %H:%M UTC',time.gmtime())+' · '+status
        self.put('failure',self.last_error)
        if self.remote:
            await self.remote.set('btc4:failure',self.last_error)
            await self.remote.set('btc4:day:'+day,status,ex=172800)
    async def close(self):
        if self.remote:await self.remote.aclose()
