import asyncio
from datetime import datetime
import json
import unittest
from unittest.mock import patch, AsyncMock
import bls_archive as a
import macro_context as m
import recovery as r


class Recovery(unittest.IsolatedAsyncioTestCase):
    async def restart(self,fail):
        active=[]
        starts=[]
        ready=asyncio.Event()
        async def run():
            starts.append(1)
            active.append(1)
            try:
                if len(starts)==1 and fail:raise RuntimeError('test')
                if len(starts)==2:
                    ready.set()
                    self.assertEqual(len(active),1)
                await asyncio.Event().wait()
            finally:
                active.pop()
        task=asyncio.create_task(r.supervise('test',run,heartbeat=lambda:0,interval=.005,stale=.01,pause=.001))
        try:
            await asyncio.wait_for(ready.wait(),1)
            self.assertEqual(len(active),1)
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
            self.assertEqual(active,[])

    async def test_stalled(self):await self.restart(False)
    async def test_crash(self):await self.restart(True)

    async def test_history(self):
        def candle(i):
            return dict(t=(i-1)*r.Q,T=i*r.Q-1,s='BTC',i='15m',o=8,h=12,l=7,c=11,v=10)
        bars=[candle(1),candle(2),candle(2),dict(candle(3),s='ETH')]
        self.assertEqual(r.recover(bars,[2*r.Q,3*r.Q]),[[2*r.Q,8,12,7,11,10]])
        class Store:
            writes=[]
            def pipeline(self,transaction):return self
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            def set(self,k,v,ex,nx):
                assert nx and ex==172800
                self.writes.append(k)
            async def execute(self):return [True]
        store=Store()
        self.assertEqual(await r.store_history(store,bars,[r.Q]),1)
        self.assertEqual(store.writes,['obs:btc:history:v1:900000'])

    async def test_treasury(self):
        raw=b'<feed xmlns:d="urn:x"><d:properties><d:NEW_DATE>2026-12-17T00:00:00</d:NEW_DATE><d:BC_2YEAR>4</d:BC_2YEAR><d:BC_10YEAR>4.1</d:BC_10YEAR></d:properties></feed>'
        newer=raw.replace(b'12-17',b'12-18').replace(b'4.1',b'4.15')
        today=datetime(2026,12,21,tzinfo=m.NY)
        self.assertEqual(m.treasury([raw,newer],today)['bp'],[0,5])
        with self.assertRaises(ValueError):m.treasury([raw,newer],today.replace(day=25))
        with self.assertRaises(ValueError):m.treasury([raw,raw],today)
        with self.assertRaises(ValueError):m.treasury([b'<!DOCTYPE test>'],today)

    async def test_public_cache(self):
        now=datetime(2027,1,1,tzinfo=m.NY)
        t=int(now.timestamp())
        ts=int(now.replace(day=8,hour=8,minute=30).timestamp())
        doc=dict(source=a.ICS,checked=t,events=[['NFP',ts]])
        raw=json.dumps(doc).encode()
        with self.assertRaises(ValueError):a.validate(raw,t+86401)
        with self.assertRaises(ValueError):a.validate(raw,t-1)
        with self.assertRaises(ValueError):a.validate(raw.replace(b'NFP',b'ABC'),t)
        with self.assertRaises(ValueError):a.validate(raw.replace(b'bls.gov',b'example.org'),t)
        link=m.url('BLS',now)
        with patch.dict(m.CACHE,{('BLS',link):(0,[],False)},clear=True),patch.object(m,'fetch',AsyncMock(return_value=raw)),patch.object(m.time,'time',return_value=t+1):
            await m.archive(None,[('BLS',now,link)])
            summary=m.summary(t+1)
            self.assertIn('BLS',summary['missing'])
            self.assertEqual([x['quality'] for x in summary['events'] if x['at']==ts],['cache'])
            self.assertEqual([x['quality'] for x in m.summary(t+86401)['events'] if x['at']==ts],['reference'])
