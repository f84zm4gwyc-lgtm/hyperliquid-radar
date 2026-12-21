"""Offline diagnostic on local archives. Usage: python study_position.py path/to/data"""
from collections import defaultdict
from datetime import datetime
import sys, json, gzip
from pathlib import Path
from statistics import mean
from bisect import bisect_right
from engine import check_bar,TF_MS
from short_watch import indicators
from position import classify, Q


def study(folder):
    allbars = {tf:{} for tf in ('15m','1h','4h')}
    for path in sorted(folder.glob('*.gz')):
        with gzip.open(path) as f:
            doc=json.load(f)
        assert doc['source']=='HYPERLIQUID_OFFICIAL_INFO_CLOSED_CANDLES'
        published=datetime.fromisoformat(doc['generated_at_utc']).timestamp()*1000
        for tf,index in allbars.items():
            for raw in doc['assets']['BTC'][tf]:
                b=check_bar(raw)
                assert b['s']=='BTC' and b['i']==tf and b['T']<published
                assert index.setdefault(b['T']+1,b)==b
    keys={tf:sorted(idx) for tf,idx in allbars.items()}
    for tf,ts in keys.items():
        assert len(ts)>200 and all(b-a==TF_MS[tf] for a,b in zip(ts,ts[1:]))
    start=max(ts[199] for ts in keys.values())
    data={tf:[allbars[tf][t] for t in ts] for tf,ts in keys.items()}
    cache={}
    moves=defaultdict(list)
    for t in range(start,keys['15m'][-1]-4*Q+1,Q):
        stats={}
        for tf,ts in keys.items():
            j=bisect_right(ts,t)
            if (tf,j) not in cache:
                cache[tf,j]=indicators(data[tf][j-200:j])
            stats[tf]=cache[tf,j]
        j=bisect_right(keys['15m'],t)
        x=classify({'15m':data['15m'][j-26:j]},stats)
        if x['trap']:
            sign=1 if x['trap']=='baisse' else -1
            r=10000*sign*(data['15m'][j+3]['c']/data['15m'][j]['o']-1)
            moves['all'].append(r)
            moves[x['regime']].append(r)
    print(datetime.fromtimestamp(start/1000).date(),datetime.fromtimestamp(keys['15m'][-1]/1000).date())
    for k,v in moves.items():
        print(k,len(v),'gross bp',round(mean(v),2),'after approx 13 bp',round(mean(v)-13,2))


if __name__=='__main__':
    study(Path(sys.argv[1]))
