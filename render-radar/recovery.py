"""Resilience for read-only readers. Historical reconstruction never produces a signal."""
import asyncio
import logging
import time

LOG = logging.getLogger('recovery')
Q = 900000


async def supervise(name, reader, *, heartbeat=None, interval=30, stale=150, pause=10):
    """Restart a stopped reader or a stalled loop, never overlap copies."""
    while True:
        start = time.monotonic()
        task = asyncio.create_task(reader())
        try:
            while not task.done():
                done, _ = await asyncio.wait([task], timeout=interval)
                if done:
                    break
                if heartbeat and time.monotonic() - max(start, heartbeat()) > stale:
                    LOG.warning('READER %s heartbeat expired', name)
                    break
            if task.done() and not task.cancelled():
                task.result()
                LOG.warning('READER %s stopped', name)
        except Exception as exc:
            LOG.warning('READER %s failed %s', name, type(exc).__name__)
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        await asyncio.sleep(pause)


def recover(rows, times):
    """Only price and volume from validated, consecutive, closed Hyperliquid candles."""
    remaining=set(times)
    out=[]
    for b in rows:
        at=b['T']+1
        if at not in remaining or b['t']!=at-Q or b['i']!='15m' or b['s']!='BTC':
            continue
        out.append([at,b['o'],b['h'],b['l'],b['c'],b['v']])
        remaining.remove(at)
    return out


async def store_history(remote, rows, times):
    records=recover(rows,times)
    if not records:
        return 0
    import json
    async with remote.pipeline(transaction=False) as pipe:
        for record in records:
            pipe.set('obs:btc:history:v1:'+str(record[0]),json.dumps(record),ex=172800,nx=True)
        saved=await pipe.execute()
    for record,created in zip(records,saved):
        if created:
            LOG.info('RADAR HISTORICAL_ONLY %s',json.dumps(record))
    return len(records)
