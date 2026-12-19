import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import short_watch as w
import desk
class DeskChecks(unittest.TestCase):
 def test_sequences(self):
    rows=[dict(t=i,T=i+1,c=100+i%7,l=98,h=110,v=50) for i in range(200)]
    bars={x:rows for x in ('5m','15m','1h','4h')}
    stats={x:w.indicators(rows) for x in bars}
    sides=[w.assess(bars,103,stats,b) for b in (True,False)]
    cache={}
    panel=desk.panel(bars,stats,sides,102,103,cache,w.indicators)
    for k,v in panel['series'].items():
        self.assertEqual(len(v),72)
        self.assertEqual(v[-1][1:3],[stats[k]['k'],stats[k]['d']])
    self.assertEqual(panel,desk.panel(bars,stats,sides,102,103,cache,None))
    self.assertFalse(any(s['active'] for s in sides))
 def test_rss(self):
    doc=b'<rss><channel><item><title>Bitcoin</title><link>https://coindesk.com/news</link><pubDate>Sat, 19 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>'
    ts=desk.parsedate_to_datetime('Sat, 19 Dec 2026 10:00:00 GMT').timestamp()
    self.assertEqual(len(desk.parse(doc,'coindesk.com',ts)),1)
    for other in (ts-1,ts+73*3600):self.assertFalse(desk.parse(doc,'coindesk.com',other))
    self.assertFalse(desk.parse(doc,'fake.com',ts))
    with self.assertRaises(ValueError):desk.parse(b'<!DOCTYPE test>'+doc,'coindesk.com',ts)
if __name__=='__main__':unittest.main()
