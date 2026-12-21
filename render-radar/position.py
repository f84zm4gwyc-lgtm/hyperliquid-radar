"""Read-only BTC companion. Browser-only position inputs. Independent observations."""
import asyncio
import logging
import json

Q = 900000
LOG = logging.getLogger("observation")


def classify(bars, stats):
    m = bars["15m"]
    h, h4 = stats["1h"], stats["4h"]
    last, first = m[-1], m[-2]
    base = m[-26:-2]
    high, low = max(b["h"] for b in base), min(b["l"] for b in base)
    trap = ("hausse" if first["c"] > high and last["c"] <= high else
            "baisse" if first["c"] < low and last["c"] >= low else None)
    if last["h"] - last["l"] >= 2 * stats["15m"]["atr"] > 0:
        regime = "Volatilité élevée"
    elif all(x["close"] > x["ema20"] > x["ema50"] for x in (h, h4)):
        regime = "Hausse alignée"
    elif all(x["close"] < x["ema20"] < x["ema50"] for x in (h, h4)):
        regime = "Baisse alignée"
    else:
        regime = "Mixte ou latéral"
    return dict(regime=regime, trap=trap, high=high, low=low)


class Monitor:
    def __init__(self):
        self.previous = None
        self.record = None
        self.pending = {}
        self.flow_at = None
        self.saved_at = None

    async def coverage(self, remote, rows=None):
        """One short-lived marker per quarter, independent of all alert keys."""
        if remote is None or self.record is None or self.saved_at == self.previous:
            return
        at = self.previous
        key = 'obs:btc:v1:'
        try:
            async with asyncio.timeout(1):
                async with remote.pipeline(transaction=False) as pipe:
                    pipe.set(key+str(at), str(self.record['lag']), ex=172800, nx=True)
                    pipe.mget([key+str(at-i*Q) for i in range(97)])
                    _, entries = await pipe.execute()
            if entries[0] is None:
                return
            # Only count gaps bounded by two actual samples. No claim before first record.
            last = max(i for i,v in enumerate(entries) if v is not None)
            values = entries[:last+1]
            self.record.update(span=len(values), missing=values.count(None),
                               late=sum(float(v)>120 for v in values if v is not None),
                               first=float(values[0]))
            if rows and self.record['missing']:
                from recovery import store_history
                missing=[at-i*Q for i,v in enumerate(values) if v is None]
                self.record['history']=await asyncio.wait_for(store_history(remote,rows,missing),1)
            self.saved_at = at
            LOG.info("RADAR COVERAGE %s", json.dumps(self.record))
        except Exception as exc:
            LOG.warning("Coverage unavailable %s",type(exc).__name__)


    def observe(self, data, bars):
        at = data["closes"]["15m"]
        if self.previous is None or at > self.previous:
            lag = round(data["checked"] - at / 1000, 1)
            gap = None if self.previous is None else (at - self.previous) // Q - 1
            record = dict(at=at, lag=lag, gap=gap, **classify(bars, data["stats"]))
            for origin in list(self.pending):
                if at >= origin + 4*Q:
                    old = self.pending.pop(origin)
                    # Descriptive 1h return only. Missing observations stay missing.
                    if at == origin + 4*Q and gap == 0:
                        LOG.info("RADAR OUTCOME %s", json.dumps(dict(
                            at=origin, regime=old["regime"], trap=old["trap"],
                            active=old["active"], move_bp=round(
                                10000*(bars["15m"][-1]["c"]/old["close"]-1), 2))))
            if gap:
                self.pending.clear()
            record["close"] = bars["15m"][-1]["c"]
            record["rvol"] = data["stats"]["15m"].get("rvol")
            record["active"] = [s["side"] for s in data["sides"] if s["active"]]
            if 0 <= lag <= 120 and (record["trap"] or record["active"]):
                self.pending[at] = record
            LOG.info("RADAR OBS %s", json.dumps(record, ensure_ascii=False))
            self.record, self.previous = record, at
        if at == self.previous:
            data["observation"] = self.record

    def flow(self, flow):
        if not self.record or self.flow_at == self.previous or not flow or flow.get("asof") != self.previous:
            return
        values = {k:flow.get(k) for k in ("buy", "delta", "hourly")}
        if all(v is not None for v in values.values()):
            LOG.info("RADAR FLOW %s", json.dumps(dict(at=self.previous, **values)))
            self.flow_at = self.previous


HTML = """
<style>
#extras #position input,#extras #position select{display:block;width:100%;margin:5px 0;padding:10px;border:1px solid #36505d;border-radius:8px;color:#eff6fa;background:#09151c;font-size:16px}
#position .metrics>*{min-width:0;overflow-wrap:anywhere}
#riskMessage{font-weight:650}
#observation{margin:12px 0;padding:9px 13px;border-left:3px solid #579ccc;background:#101f29}
</style>
<div id="observation"></div>
<section id="position" hidden>
<div class="row"><h2>Ma position · BTC</h2><button id="clearPos">Effacer</button></div>
<small>Calcul local, dans cet onglet seulement. Saisie perdue au rechargement. Surveillance visuelle uniquement lorsque cet onglet est affiché. Aucun ordre ni accès au portefeuille.</small>
<div class="metrics" id="posInputs">
<label>Sens<select id="pSide"><option value="">Choisir</option><option>LONG</option><option>SHORT</option></select></label>
<label>Entrée ($)<input id="pEntry" type="number" step="any" min="0"></label>
<label>Taille restante (BTC)<input id="pQty" type="number" step="any" min="0"></label>
<label>Levier (×)<input id="pLev" type="number" min="1" max="40"></label>
<label>Stop ($)<input id="pStop" type="number" step="any" min="0"></label>
<label>Liquidation affichée ($)<input id="pLiq" type="number" step="any" min="0" placeholder="Facultatif"></label>
<label>Funding net reçu (+) ou payé (−) en USDC<input id="pFund" type="number" step="any" placeholder="Facultatif"></label>
</div>
<p id="riskMessage" role="status"></p><div id="posValues" class="metrics"></div>
<small>Estimation sur la taille restante. Frais supposés de 0,045 % par côté, glissement de sortie de 0,02 %. Marge initiale théorique. Le prix de marque sert à comparer les seuils saisis. Actualise la liquidation et le financement après chaque changement. Aucun suivi entre deux relevés, ni contrôle de l’exécution du stop.</small>
</section>
"""

JS = r"""
function observation(d){
 const x=d.observation, box=el('observation');
 if(!x){box.textContent='État des clôtures indisponible';return}
 const prior=x.first!=null&&x.first<x.lag;
 const lag=x.first??x.lag;
 const mode=lag<0?'Horloge à vérifier':lag>120?'Première lecture tardive':'Lecture sous 2 min';
 box.textContent='15 min · '+clock(x.at)+' Paris · '+mode+' (+'+num(lag)+' s) · '+
 (x.span?'Sur '+x.span+' clôture(s) · '+x.missing+' sans direct'+(x.history?' ('+x.history+' reconstituée(s), prix seuls)':'')+' · '+x.late+' tardive(s)'+(prior?' · déjà lue avant reprise':''):
 x.gap===null?'Démarrage, continuité inconnue':x.gap?x.gap+' clôture(s) manquée(s)':'Clôtures consécutives')+
 ' · Étude : '+x.regime+(x.trap?' · Fausse cassure à la '+x.trap+' du niveau '+usd(x.trap==='hausse'?x.high:x.low):'');
}
function positionView(){
 const msg=el('riskMessage'), boxes=el('posValues'), side=el('pSide').value;
 const sign=side==='LONG'?1:-1, n=k=>el('p'+k).valueAsNumber;
 const e=n('Entry'),q=n('Qty'),l=n('Lev'),sl=n('Stop'),liq=n('Liq'),fund=n('Fund');
 boxes.replaceChildren();msg.className='gold';
 if(!snap?.ok||!Number.isFinite(snap.mark)||Math.abs(Date.now()/1000-snap.checked)>65){
   msg.textContent='Cotation indisponible';return
 }
 if(!side||![e,q,l,sl].every(v=>Number.isFinite(v)&&v>0)||!Number.isInteger(l)||l>40||
   el('pFund').validity.badInput||el('pLiq').validity.badInput||liq<=0){
   msg.textContent='Renseigne le sens, le prix, la quantité en BTC, le levier entier de 1 à 40 et le stop.';return
 }
 const px=sign>0?snap.price:snap.ask, mark=snap.mark;
 const f=Number.isFinite(fund)?fund:0, fee=.00045, slip=.0002;
 const pnl=p=>{const exit=p*(1-sign*slip);return q*(sign*(exit-e)-fee*(e+exit))+f};
 const be=(e*(sign+fee)-f/q)/((sign-fee)*(1-sign*slip));
 const stopDist=sign*(mark-sl), margin=e*q/l, net=pnl(px), atStop=pnl(sl);
 if(![px,mark,be,margin].every(v=>v>0&&Number.isFinite(v))||![net,atStop].every(Number.isFinite)){
   msg.textContent='Valeurs incohérentes, vérifie la saisie.';return
 }
 const notes=[],h=snap.stats['1h'], a=snap.stats['15m'].atr;
 if(Number.isFinite(liq)){
   if(sign*(mark-liq)<=0)notes.push('Seuil de liquidation atteint ou dépassé, vérifie Hyperliquid');
   else if(sign*(sl-liq)<=0)notes.push('Liquidation possible avant ou au stop');
   else if(sign*(sl-liq)<a)notes.push('Moins d’un ATR 15 min entre stop et liquidation');
 }else notes.push('Liquidation non renseignée');
 if(stopDist<=0)notes.push('Stop atteint ou dépassé au relevé');
 else if(stopDist<a)notes.push('Stop à moins d’un ATR 15 min');
 if(sign*h.hist<0&&sign*(h.hist-h.previous)<0)notes.push('MACD 1 h défavorable et en accélération');
 if(net>0&&atStop<0&&stopDist>0)notes.push('Gain latent, sortie au stop encore déficitaire');
 if(notes.length)msg.className='down';
 msg.textContent=notes.join(' · ')||'Aucun seuil saisi franchi au relevé';
 const cash=v=>num(v,2)+' USDC';
 boxes.innerHTML=metric('PnL net estimé',cash(net),net>=0?'up':'down',Number.isFinite(fund)?'Funding saisi inclus':'Hors funding')+
 metric('PnL net au stop',cash(atStop),atStop>=0?'up':'down','Exécution non garantie')+
 metric('Seuil de rentabilité',num(be,2)+' $','blue','Coûts estimés inclus')+
 metric('Prix de marque',usd(mark),'blue','Sortie au carnet ≈ '+usd(px))+
 metric('Marge initiale',cash(margin),'','Nominal '+cash(e*q))+
 metric('Distance liquidation',Number.isFinite(liq)?num(100*sign*(mark-liq)/mark,2)+' %':'Inconnue','gold','Au prix de marque');
}
el('posInputs').oninput=positionView;
el('clearPos').onclick=()=>{for(const v of el('posInputs').querySelectorAll('input,select'))v.value='';positionView()};
"""
