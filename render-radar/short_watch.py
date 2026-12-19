"""BTC monitoring only. No account or order endpoints."""
import asyncio
import logging
import math
import os
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from aiohttp import ClientSession, ClientTimeout, web
from engine import TF_MS, check_bar, atr

LOG = logging.getLogger("short")
PARIS = ZoneInfo("Europe/Paris")
API = "https://api.hyperliquid.xyz/info"


def smooth(xs, n, alpha):
    out = [sum(xs[:n])/n]
    for x in xs[n:]:
        out.append(out[-1] + alpha*(x-out[-1]))
    return out


def indicators(bars):
    c = [b["c"] for b in bars]
    line = [a-b for a,b in zip(smooth(c,12,2/13)[14:], smooth(c,26,2/27))]
    signal = smooth(line,9,0.2)
    diff = [b-a for a,b in zip(c,c[1:])]
    up = smooth([max(x,0) for x in diff],14,1/14)
    down = smooth([max(-x,0) for x in diff],14,1/14)
    rsi = [100*a/(a+b) if a+b else 50 for a,b in zip(up,down)]
    st = []
    for i in range(len(rsi)-5,len(rsi)):
        w = rsi[i-13:i+1]
        span = max(w)-min(w)
        if not span:
            st = []
            break
        st.append(100*(w[-1]-min(w))/span)
    k = [sum(st[i-2:i+1])/3 for i in range(2,len(st))]
    return dict(macd=line[-1], signal=signal[-1], hist=line[-1]-signal[-1],
                previous=line[-2]-signal[-2], k=k[-1] if k else None,
                d=sum(k)/3 if k else None)


def setup(bars, px, stats):
    m, h = bars["15m"], bars["1h"]
    a = atr(m)
    if not a:
        return
    mac = stats["1h"]
    if h[-1]["c"] < h[-2]["l"]:
        confirm = "clôture 1 h sous le creux précédent"
    elif mac["hist"] < min(0, mac["previous"]):
        confirm = "histogramme MACD 1 h négatif en baisse"
    else:
        return
    # Prior 6h range, then two separate closed candles.
    base, first, last = m[-26:-2], m[-2], m[-1]
    hi = max(b["h"] for b in base)
    lo = min(b["l"] for b in base)
    swings = [b["l"] for i,b in enumerate(base) if 0<i<len(base)-1
              and base[i-1]["l"]>b["l"]<base[i+1]["l"]]
    if (swings and first["h"] >= hi and swings[-1] <= first["c"] < hi
            and last["c"] < swings[-1]):
        level, reason = swings[-1], f"rejet de {hi:.0f} puis rupture du creux"
    elif first["c"] < lo and last["h"] >= lo and last["c"] < lo:
        level, reason = lo, "support cassé puis reprise échouée"
    else:
        return
    if not level-a <= px < level or bars["5m"][-1]["c"] >= level:
        return
    stop = max(first["h"], last["h"]) + 0.1*a
    if stop >= px*1.05/1.0125:
        return
    # Once broken, a setup cannot be reactivated during this 15m interval.
    if any(b["h"] >= stop or b["c"] >= level for b in bars["5m"]
           if b["t"] > last["T"]):
        return
    lows = sorted({b["l"] for tf in ("15m","1h","4h")
                   for i,b in enumerate(bars[tf]) if 0<i<len(bars[tf])-1
                   and bars[tf][i-1]["l"]>b["l"]<bars[tf][i+1]["l"]
                   and b["l"] < px-0.1*a}, reverse=True)
    if not lows:
        return
    return dict(reason=reason, level=level, confirm=confirm, stop=stop,
                supports=[lows[0]]+[x for x in lows if x<lows[0]-0.5*a][:1])


async def closed(session, tf, now, cache):
    step = TF_MS[tf]
    end = now//step*step
    if tf not in cache or cache[tf][-1]["T"]+1 != end:
        req = dict(coin="BTC", interval=tf, startTime=end-200*step, endTime=end-1)
        async with session.post(API,json=dict(type="candleSnapshot",req=req)) as r:
            r.raise_for_status()
            raw = await r.json()
        rows = [check_bar(b) for b in raw if int(b["T"]) < end]
        if (len(rows)<150 or rows[-1]["T"]+1!=end or
            any(b["s"]!="BTC" or b["i"]!=tf for b in rows) or
            any(y["t"]-x["t"]!=step for x,y in zip(rows,rows[1:]))):
            raise ValueError("incomplete")
        cache[tf] = rows
    return cache[tf]


def message(data, s):
    px = data["price"]
    levels = " / ".join(f"{x:.0f}" for x in s["supports"])
    return (f"BTC perp · Hyperliquid · Bid · {data['time']} Paris · {px:.0f} $\n"
            f"MACD 4 h (hist.) {data['stats']['4h']['hist']:+.1f} · "
            f"Short potentiel · {s['reason']} à {s['level']:.0f} $ (15 min), {s['confirm']}.\n"
            f"Invalidation {s['stop']:.0f} $ · supports {levels} $ · "
            f"perte théorique {10000*(s['stop']/px-1):.0f} USDC sur 500 ×20 hors frais. "
            f"Liquidation isolée estimée {px*1.05/1.0125:.0f} $. Aucun ordre.")


def verified_bid(engine, now):
    mark = engine.mark.get("BTC", {})
    book = engine.book.get("BTC", {})
    if not engine.connected or any(not 0 <= now-q.get("_ts",0) < 30 for q in (book, mark)):
        raise ValueError("stale quote")
    bid, ask, ref = book["bid"], book["ask"], mark["mark"]
    if not (0 < bid < ask and math.isfinite(ask) and math.isfinite(ref)
            and ask-bid <= bid*0.0005 and abs(ref-bid) <= bid*0.002):
        raise ValueError("unreliable quote")
    return bid


async def watch(app):
    cache = {}
    hook = os.getenv("BTC_SHORT_SLACK_WEBHOOK","").strip()
    if not hook.startswith("https://hooks.slack.com/services/T0CB33N2TNH/"):
        hook = ""
    engine = app["engine"]
    db = engine.conn
    db.execute("CREATE TABLE IF NOT EXISTS short_sent(day TEXT PRIMARY KEY)")
    db.commit()
    blocked = None
    retry_after = 0
    async with ClientSession(timeout=ClientTimeout(total=5)) as session:
        while True:
            start = time.monotonic()
            data = dict(time=datetime.now(PARIS).isoformat(timespec="seconds"),
                        slack=bool(hook), ok=False, checked=time.time())
            try:
                now = int(time.time()*1000)
                if now % 300000 < 3000:
                    await asyncio.sleep(3)
                    now = int(time.time()*1000)
                bars = {tf: await closed(session,tf,now,cache) for tf in ("5m","15m","1h","4h")}
                price = verified_bid(engine, time.time())
                if int(time.time())//300 != now//300000:
                    raise ValueError("boundary")
                stats = {tf:indicators(b) for tf,b in bars.items()}
                s = setup(bars,price,stats)
                stamp = bars["15m"][-1]["T"]
                if s and (engine.mark["BTC"]["mark"] >= s["stop"] or
                          any(b["h"] >= s["stop"] for b in
                              engine.bars.get(("BTC","5m"),{}).values() if b["t"] > stamp)):
                    blocked = stamp
                if stamp == blocked:
                    s = None
                data.update(time=datetime.now(PARIS).isoformat(timespec="seconds"),ok=True,price=price,stats=stats,
                            closes={tf:b[-1]["T"]+1 for tf,b in bars.items()},signal=s)
                if s:
                    alert = message(data,s)
                    data["text"] = alert.split(" · perte théorique")[0]
                    day = data["time"][:10]
                    if hook and time.time() >= retry_after and not db.execute("SELECT 1 FROM short_sent WHERE day=?", (day,)).fetchone():
                        retry_after = time.time() + 300
                        async with session.post(hook,json={"text":alert},allow_redirects=False) as r:
                            if r.status != 200 or (await r.text()).strip() != "ok":
                                raise RuntimeError("delivery")
                        db.execute("INSERT INTO short_sent VALUES (?)",(day,))
                        db.commit()
                        data["sent"] = True
                if not app["short_state"].get("ok") or bool(s) != bool(app["short_state"].get("signal")) or now%300000 < 30000:
                    LOG.info("BTC short check price=%s signal=%s slack=%s",data["price"],bool(s),bool(hook))
            except Exception as exc:
                data["error"] = type(exc).__name__
                if data["ok"]:
                    data["delivery_failed"] = True
                LOG.warning("BTC short check failed: %s",data["error"])
            app["short_state"].clear()
            app["short_state"].update(data)
            await asyncio.sleep(max(1,30-(time.monotonic()-start)))


async def status(request):
    data = request.app["short_state"]
    if time.time()-data.get("checked",0)>60:
        data = {"ok":False}
    return web.json_response(data,headers={"Cache-Control":"no-store"})

async def live(request):
    return web.Response(content_type="text/html",text="""<!doctype html><html lang="fr">
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Radar BTC</title><style>body{background:#091719;color:#e8fafa;font:18px/1.6 system-ui;max-width:680px;margin:9vh auto;padding:20px}h1{color:#69efd3}main{white-space:pre-line}small{color:#adcac7}</style>
<small>HYPERLIQUID · BTC PERP · LECTURE SEULE</small><h1 id="price">Radar BTC</h1>
<main id="detail">Connexion…</main><small id="stamp"></small>
<script>
async function refresh(){
const out=document.querySelector('main'), p=document.querySelector('h1'), stamp=document.querySelector('#stamp');
try{
const d=await (await fetch('/btc-short.json',{cache:'no-store',signal:AbortSignal.timeout(15000)})).json();
if(!d.ok || Math.abs(Date.now()/1000-d.checked)>75)throw Error();
p.textContent=d.price.toLocaleString('fr-FR')+' $';
out.textContent=(d.text||'Aucun nouveau signal confirmé.')+'\\n\\n'+Object.entries(d.stats).map(([tf,x])=>tf+' · Histogramme MACD '+x.hist.toFixed(2)+' · Stoch RSI '+(x.k?.toFixed(1)??'—')+' / '+(x.d?.toFixed(1)??'—')).join('\\n');
stamp.textContent=d.time+' · Slack '+(d.error?'en erreur':d.slack?'configuré':'non configuré');
}catch{p.textContent='Radar BTC';out.textContent='Données indisponibles ou périmées. Nouvelle vérification dans 30 s.';stamp.textContent=''}
}
refresh();setInterval(refresh,30000)
</script></html>""")

