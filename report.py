"""Aurora-dark interactive HTML report (with live what-if levers) and an Excel workbook."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd

from .engine import Result, _balance_at


def _payload(res: Result, company: str) -> dict:
    sim, s = res.sim, res.summary
    p10, p50, p90 = sim.quantiles()
    comp = {k: np.round(v.mean(0), 2).tolist() for k, v in sim.components.items()}
    hist_dates = pd.DatetimeIndex([sim.as_of - pd.Timedelta(weeks=25 - i) for i in range(26)])
    hist = _balance_at(res.tx, hist_dates)
    rng = np.random.default_rng(1)
    paths = sim.balance[rng.choice(len(sim.balance), min(600, len(sim.balance)), replace=False)]
    streams = sim.streams.copy()
    if len(streams):
        streams = streams[streams.active | streams["flags"].map(len).gt(0)]
        streams = streams.assign(first=streams["first"].dt.date.astype(str), last=streams["last"].dt.date.astype(str),
                                 next_due=streams.next_due.dt.date.astype(str))
    cats = res.tx.groupby(["category", "source"]).size().unstack(fill_value=0)
    return {
        "company": company, "generated": datetime.now().strftime("%b %d, %Y"), "summary": s,
        "weeks": [d.strftime("%Y-%m-%d") for d in sim.weeks], "hist_dates": [d.strftime("%Y-%m-%d") for d in hist_dates],
        "hist": np.round(hist, 0).tolist(), "p10": np.round(p10, 0).tolist(), "p50": np.round(p50, 0).tolist(),
        "p90": np.round(p90, 0).tolist(), "paths": np.round(paths, -1).astype(int).tolist(), "components": comp,
        "ar": {k: np.round(v, 0).tolist() for k, v in sim.ar_by_customer.items()},
        "ar_open": {k: np.round(v, 0).tolist() for k, v in sim.ar_open_by_customer.items()},
        "customers": json.loads(sim.customers.round(2).to_json(orient="records")) if len(sim.customers) else [],
        "streams": json.loads(streams.drop(columns=["first"], errors="ignore").round(2).to_json(orient="records")) if len(streams) else [],
        "savings": json.loads(res.savings.round(0).to_json(orient="records")),
        "backtest": json.loads(res.backtest.round(4).to_json(orient="records", date_format="iso")),
        "categories": {c: {k: int(v) for k, v in row.items()} for c, row in cats.iterrows()},
    }


def render_html(res: Result, path, company: str = "Northwind Supply Co.") -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TEMPLATE.replace("__DATA__", json.dumps(_payload(res, company), default=str)), encoding="utf-8")
    return path


def write_excel(res: Result, path) -> Path:
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    sim = res.sim
    p10, p50, p90 = sim.quantiles()
    weekly = pd.DataFrame({"week_ending": sim.weeks.date})
    for k, v in sorted(sim.components.items()):
        weekly[k] = v.mean(0).round(2)
    weekly["net_flow"] = weekly.drop(columns="week_ending").sum(axis=1).round(2)
    weekly["balance_p10"], weekly["balance_p50"], weekly["balance_p90"] = p10.round(2), p50.round(2), p90.round(2)
    weekly["prob_below_floor"] = (sim.balance < res.floor).mean(0).round(4)
    summary = pd.DataFrame([(k, v) for k, v in res.summary.items() if not isinstance(v, list)], columns=["metric", "value"])
    sheets = {
        "Summary": summary, "13-Week Forecast": weekly, "Customers": sim.customers,
        "Recurring": sim.streams.assign(flags=sim.streams["flags"].map("; ".join)) if len(sim.streams) else sim.streams,
        "Savings Leads": res.savings, "Backtest": res.backtest,
        "Transactions": res.tx[["date", "description", "amount", "balance", "category", "source", "confidence"]],
    }
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
            ws = xw.sheets[name]
            for c in ws[1]:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", fgColor="1E1B4B")
            for i, col in enumerate(df.columns, 1):
                width = max(len(str(col)), *(len(str(x)) for x in df[col].head(200))) if len(df) else len(str(col))
                ws.column_dimensions[get_column_letter(i)].width = min(48, width + 2)
            ws.freeze_panes = "A2"
    return path


TEMPLATE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>cashpilot · 13-Week Cash Forecast</title><style>
:root{--bg:#060512;--p:rgba(255,255,255,.04);--l:rgba(255,255,255,.09);--t:#eef0fb;--m:#9aa0c3;--f:#61668c;
--em:#34d399;--co:#fb7185;--am:#fbbf24;--vi:#a78bfa;--cy:#22d3ee;--pk:#f472b6;--in:#818cf8}
*{box-sizing:border-box;margin:0;padding:0}html{background:var(--bg)}
body{font:14px/1.5 "Segoe UI",Inter,system-ui,sans-serif;color:var(--t);min-height:100vh;position:relative;overflow-x:hidden}
.aurora{position:fixed;inset:-20%;z-index:-1;filter:blur(70px);opacity:.75;pointer-events:none}
.aurora i{position:absolute;border-radius:50%;mix-blend-mode:screen;animation:drift 26s ease-in-out infinite alternate}
.aurora i:nth-child(1){width:46vw;height:46vw;left:58%;top:-6%;background:radial-gradient(circle,rgba(34,211,238,.32),transparent 65%)}
.aurora i:nth-child(2){width:44vw;height:44vw;left:-4%;top:10%;background:radial-gradient(circle,rgba(167,139,250,.34),transparent 65%);animation-duration:32s}
.aurora i:nth-child(3){width:38vw;height:38vw;left:30%;top:52%;background:radial-gradient(circle,rgba(244,114,182,.22),transparent 65%);animation-duration:38s}
.aurora i:nth-child(4){width:30vw;height:30vw;left:72%;top:58%;background:radial-gradient(circle,rgba(52,211,153,.2),transparent 65%);animation-duration:29s}
@keyframes drift{to{transform:translate(4vw,3vh) scale(1.12)}}
.grid{position:fixed;inset:0;z-index:-1;background:linear-gradient(rgba(255,255,255,.022) 1px,transparent 1px) 0 0/100% 34px;mask:linear-gradient(#000,transparent 85%)}
.w{max-width:1360px;margin:0 auto;padding:34px 28px 56px}.num{font-variant-numeric:tabular-nums}
header{display:flex;justify-content:space-between;align-items:flex-end;flex-wrap:wrap;gap:16px;margin-bottom:24px}
.brand{display:flex;gap:14px;align-items:center}.logo{width:48px;height:48px;border-radius:15px;display:grid;place-items:center;
background:conic-gradient(from 210deg,rgba(34,211,238,.35),rgba(167,139,250,.35),rgba(244,114,182,.3),rgba(52,211,153,.3),rgba(34,211,238,.35));border:1px solid var(--l);box-shadow:0 0 34px -6px rgba(167,139,250,.7)}
.ey{font-size:11px;letter-spacing:.2em;text-transform:uppercase;font-weight:700;background:linear-gradient(90deg,var(--cy),var(--vi),var(--pk));-webkit-background-clip:text;background-clip:text;color:transparent}
h1{font-size:29px;letter-spacing:-.02em}.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{font-size:12px;color:var(--m);padding:6px 12px;border-radius:99px;background:var(--p);border:1px solid var(--l)}.chip b{color:var(--t)}
.card{background:linear-gradient(180deg,rgba(255,255,255,.055),rgba(255,255,255,.025));border:1px solid var(--l);border-radius:20px;padding:20px;position:relative;overflow:hidden;backdrop-filter:blur(14px)}
.card h2{font-size:13px;color:var(--m);font-weight:600;margin-bottom:14px;display:flex;justify-content:space-between;gap:10px;align-items:baseline}
.sub{color:var(--f);font-weight:400;font-size:12px}.g{display:grid;gap:16px}
.k{grid-template-columns:repeat(6,1fr);margin-bottom:16px}
.tile{padding:18px 18px 16px}.tile::before{content:"";position:absolute;inset:0 0 auto 0;height:3px;background:var(--a,var(--cy));box-shadow:0 0 18px var(--a,var(--cy))}
.tile::after{content:"";position:absolute;right:-40px;top:-40px;width:120px;height:120px;border-radius:50%;background:radial-gradient(circle,var(--a,var(--cy)),transparent 70%);opacity:.16}
.lb{font-size:11px;color:var(--m);text-transform:uppercase;letter-spacing:.08em}.v{font-size:27px;font-weight:750;margin-top:6px;letter-spacing:-.02em}.s{font-size:12px;color:var(--f)}
.main{grid-template-columns:1fr 360px;margin-bottom:16px}.row{grid-template-columns:1fr 1fr;margin-bottom:16px}.row3{grid-template-columns:1.15fr .85fr;margin-bottom:16px}
table{width:100%;border-collapse:collapse;font-size:13px}th{text-align:left;color:var(--m);font-size:11px;text-transform:uppercase;letter-spacing:.07em;padding:9px 10px;border-bottom:1px solid var(--l);font-weight:600}
td{padding:9px 10px;border-bottom:1px solid rgba(255,255,255,.045)}.r{text-align:right}tr:hover td{background:rgba(255,255,255,.02)}
.pill{font-size:11px;padding:2px 9px;border-radius:99px;border:1px solid;display:inline-block;margin:2px 4px 2px 0;white-space:nowrap}
.bar{height:7px;border-radius:9px;background:rgba(255,255,255,.07);overflow:hidden;width:110px;display:inline-block;vertical-align:middle}.bar i{display:block;height:100%;border-radius:9px}
.lever{margin-bottom:16px}.lever label{display:flex;justify-content:space-between;font-size:12.5px;color:var(--m);margin-bottom:7px}.lever label b{color:var(--t);font-weight:650}
input[type=range]{-webkit-appearance:none;appearance:none;width:100%;height:6px;border-radius:9px;background:linear-gradient(90deg,var(--c1,var(--vi)) var(--pct,0%),rgba(255,255,255,.08) var(--pct,0%));outline:none}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:18px;height:18px;border-radius:50%;background:#fff;box-shadow:0 0 0 4px var(--c1,var(--vi)),0 0 18px var(--c1,var(--vi));cursor:pointer}
input[type=range]::-moz-range-thumb{width:16px;height:16px;border-radius:50%;background:#fff;border:3px solid var(--c1,var(--vi));cursor:pointer}
select{width:100%;background:rgba(0,0,0,.35);color:var(--t);border:1px solid var(--l);border-radius:10px;padding:7px 10px;font:inherit;font-size:13px;margin-bottom:8px;outline:none}
.res{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:4px}.rbox{background:rgba(0,0,0,.25);border:1px solid var(--l);border-radius:14px;padding:11px 12px}
.rbox b{display:block;font-size:19px;margin-top:2px}.delta{font-size:12px;font-weight:600}
.btn{background:transparent;border:1px solid var(--l);color:var(--m);border-radius:10px;padding:6px 12px;font:inherit;font-size:12px;cursor:pointer}.btn:hover{color:var(--t);border-color:rgba(167,139,250,.6)}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--m);margin-top:8px}.legend i{display:inline-block;width:14px;height:4px;border-radius:3px;margin-right:6px;vertical-align:middle}
.tip{position:fixed;pointer-events:none;background:rgba(12,10,30,.92);border:1px solid var(--l);border-radius:12px;padding:10px 12px;font-size:12px;opacity:0;transition:opacity .12s;z-index:9;backdrop-filter:blur(8px);min-width:170px}
.tip b{color:var(--t)}.tip div{display:flex;justify-content:space-between;gap:14px;color:var(--m)}
.heat td.rk{font-weight:650;border-radius:8px}svg text{font-family:inherit}
footer{margin-top:24px;color:var(--f);font-size:12px;display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px}
.fade{opacity:0;transform:translateY(10px);animation:in .7s cubic-bezier(.2,.7,.2,1) forwards}@keyframes in{to{opacity:1;transform:none}}
.method{font-size:12.5px;color:var(--m);line-height:1.7}.method b{color:var(--t)}
@media(max-width:1150px){.k{grid-template-columns:repeat(3,1fr)}.main,.row,.row3{grid-template-columns:1fr}}
@media(max-width:640px){.k{grid-template-columns:repeat(2,1fr)}.w{padding:22px 14px}}
</style></head><body><div class="aurora"><i></i><i></i><i></i><i></i></div><div class="grid"></div><div class="w">
<header class="fade"><div class="brand"><div class="logo"><svg width="28" height="28" viewBox="0 0 28 28"><defs><linearGradient id="lg" x1="0" y1="1" x2="1" y2="0"><stop stop-color="#34d399"/><stop offset=".5" stop-color="#22d3ee"/><stop offset="1" stop-color="#a78bfa"/></linearGradient></defs>
<path d="M3 21 C8 21 9 12 14 13 S20 6 25 5" stroke="url(#lg)" stroke-width="3" fill="none" stroke-linecap="round"/><circle cx="25" cy="5" r="2.6" fill="#f472b6"/></svg></div>
<div><div class="ey" id="co"></div><h1>13-Week Cash Forecast</h1></div></div><div class="chips" id="meta"></div></header>
<section class="g k" id="kpis"></section>
<section class="g main"><div class="card fade"><h2><span>Cash balance · history &amp; 13-week forecast</span><span class="sub">shaded = 80% range · dashed = your cash floor</span></h2>
<div id="chart"></div><div class="legend"><span><i style="background:#c4c8e8"></i>Actual</span><span><i style="background:linear-gradient(90deg,#34d399,#fbbf24,#fb7185)"></i>Forecast (median)</span>
<span><i style="background:rgba(129,140,248,.45)"></i>80% range</span><span><i style="background:#f472b6"></i>What-if scenario</span><span><i style="background:#fb7185;height:2px"></i>Cash floor</span></div></div>
<div class="card fade" id="whatif"><h2><span>What-if levers</span><button class="btn" id="reset">Reset</button></h2>
<div class="lever"><label>Customer pays later<b id="v_delay">0 days</b></label><select id="cust"></select><input type="range" id="delay" min="0" max="60" step="5" value="0" style="--c1:var(--pk)"></div>
<div class="lever"><label>Collections push (open invoices paid sooner)<b id="v_push">0 days</b></label><input type="range" id="push" min="0" max="30" step="5" value="0" style="--c1:var(--em)"></div>
<div class="lever"><label>New hire (fully loaded, per month)<b id="v_hire">$0</b></label><input type="range" id="hire" min="0" max="20000" step="500" value="0" style="--c1:var(--am)"></div>
<div class="lever"><label>Ad spend change<b id="v_ads">0%</b></label><input type="range" id="ads" min="-50" max="50" step="5" value="0" style="--c1:var(--cy)"></div>
<div class="lever"><label>One-time purchase<b id="v_buy">$0</b></label><input type="range" id="buy" min="0" max="100000" step="2500" value="0" style="--c1:var(--co)">
<label style="margin-top:9px">in week<b id="v_bw">3</b></label><input type="range" id="bw" min="1" max="13" step="1" value="3" style="--c1:var(--co)"></div>
<div class="res"><div class="rbox"><span class="lb">Low point</span><b class="num" id="r_low"></b><span class="delta" id="r_lowd"></span></div>
<div class="rbox"><span class="lb">Floor breach risk</span><b class="num" id="r_risk"></b><span class="delta" id="r_riskd"></span></div>
<div class="rbox"><span class="lb">Cash in 13 weeks</span><b class="num" id="r_end"></b><span class="delta" id="r_endd"></span></div>
<div class="rbox"><span class="lb">Danger week</span><b class="num" id="r_week"></b><span class="sub" id="r_weeks"></span></div></div></div></section>
<section class="g row3"><div class="card fade"><h2><span>13-week cash bridge</span><span class="sub">expected flows by category</span></h2><div id="bridge"></div></div>
<div class="card fade"><h2><span>Week by week</span><span class="sub">median balance · chance below floor</span></h2><table class="heat"><thead><tr><th>Week ending</th><th class="r">In</th><th class="r">Out</th><th class="r">Balance</th><th class="r">Risk</th></tr></thead><tbody id="weeks"></tbody></table></div></section>
<section class="g row"><div class="card fade"><h2><span>Who pays slowly</span><span class="sub">actual days to pay vs terms · last 12 months</span></h2><table><thead><tr><th>Customer</th><th class="r">Terms</th><th class="r">Pays in</th><th>Days late</th><th class="r">Open</th><th class="r">Overdue</th></tr></thead><tbody id="cust_t"></tbody></table></div>
<div class="card fade"><h2><span>Recurring payments</span><span class="sub" id="rec_sub"></span></h2><div style="max-height:560px;overflow:auto"><table><thead><tr><th>Payment</th><th>Every</th><th class="r">Amount</th><th class="r">Per year</th><th>Signals</th></tr></thead><tbody id="rec"></tbody></table></div></div></section>
<section class="g row"><div class="card fade"><h2><span>Money found</span><span class="sub">consolidation and price-creep leads, per year</span></h2><table><tbody id="sav"></tbody></table></div>
<div class="card fade"><h2><span>How the forecast was tested</span><span class="sub" id="bt_sub"></span></h2><div id="bt"></div><p class="method" id="method"></p></div></section>
<footer><span>Generated by <b>cashpilot</b> · Blue Peak Intelligence</span><span id="gen"></span></footer></div><div class="tip" id="tip"></div>
<script>
const D=__DATA__,S=D.summary,$=i=>document.getElementById(i),H=13;
const usd=(v,c=0)=>(v<0?'−':'')+'$'+Math.abs(v).toLocaleString(undefined,{maximumFractionDigits:c});
const k$=v=>{const a=Math.abs(v);return (v<0?'−':'')+'$'+(a>=1e6?(a/1e6).toFixed(2)+'M':a>=1e4?Math.round(a/1e3)+'k':a>=1e3?(a/1e3).toFixed(1)+'k':Math.round(a))};
const pct=(v,d=0)=>(v*100).toFixed(d)+'%',esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const dshort=s=>new Date(s+'T12:00').toLocaleDateString(undefined,{month:'short',day:'numeric'});
const riskCol=p=>p>=.5?'var(--co)':p>=.2?'var(--am)':'var(--em)';
$('co').textContent=D.company;$('gen').textContent='Generated '+D.generated;
$('meta').innerHTML=`<span class="chip">As of <b>${dshort(S.as_of)}</b></span><span class="chip">Cash floor <b>${usd(S.floor)}</b></span><span class="chip"><b>${S.sims.toLocaleString()}</b> simulated futures</span><span class="chip"><b>${S.transactions.toLocaleString()}</b> transactions</span>`;
const tiles=[
 ['Cash today',usd(S.cash_today),'opening balance','var(--cy)'],
 ['Low point (median)',usd(S.low_p50),'week of '+dshort(S.low_week),S.low_p50<S.floor?'var(--co)':'var(--am)'],
 ['Chance below floor',pct(S.breach_prob),S.first_risk_week?'risk starts '+dshort(S.first_risk_week):'next 13 weeks',riskCol(S.breach_prob)],
 ['Cash in 13 weeks',k$(S.end_p50),'range '+k$(S.end_p10)+' – '+k$(S.end_p90),'var(--em)'],
 ['Forecast accuracy',S.bt_accuracy!=null?pct(S.bt_accuracy,1):'n/a',S.bt_error_reduction!=null?pct(S.bt_error_reduction)+' less error than run-rate':'needs 26+ weeks','var(--vi)'],
 ['Money found',k$(S.savings_annual)+'/yr',k$(S.cash_tied_up)+' tied up in late payers','var(--pk)']];
$('kpis').innerHTML=tiles.map((t,i)=>`<div class="card tile fade" style="--a:${t[3]};animation-delay:${i*60}ms"><div class="lb">${t[0]}</div><div class="v num">${t[1]}</div><div class="s">${t[2]}</div></div>`).join('');

/* ---------- scenario engine ---------- */
const custs=Object.keys(D.ar).sort((a,b)=>D.ar[b].reduce((x,y)=>x+y,0)-D.ar[a].reduce((x,y)=>x+y,0));
$('cust').innerHTML=custs.map(c=>`<option>${esc(c)}</option>`).join('');
function shift(arr,days){const o=new Array(H).fill(0),w=days/7,i=Math.floor(w),f=w-i;arr.forEach((v,k)=>{const a=k+i,b=k+i+1;if(a<H&&a>=0)o[a]+=v*(1-f);if(b<H&&b>=0&&f)o[b]+=v*f;});return o}
function earlier(arr,days){const o=new Array(H).fill(0),w=days/7,i=Math.floor(w),f=w-i;arr.forEach((v,k)=>{const a=Math.max(0,k-i),b=Math.max(0,k-i-1);o[a]+=v*(1-f);if(f)o[b]+=v*f;});return o}
function scenario(){
 const g=id=>+$(id).value,d=new Array(H).fill(0);
 const c=$('cust').value,delay=g('delay');
 if(delay&&D.ar[c]){const s=shift(D.ar[c],delay);for(let k=0;k<H;k++)d[k]+=s[k]-D.ar[c][k]}
 const push=g('push');if(push){for(const cu in D.ar_open){const s=earlier(D.ar_open[cu],push);for(let k=0;k<H;k++)d[k]+=s[k]-D.ar_open[cu][k]}}
 const hire=g('hire');if(hire)for(let k=1;k<H;k++)d[k]-=hire*12/52;
 const ads=g('ads')/100,adv=D.components['Advertising'];if(ads&&adv)for(let k=0;k<H;k++)d[k]+=adv[k]*ads;
 const buy=g('buy');if(buy)d[g('bw')-1]-=buy;
 const cum=[];d.reduce((a,v,k)=>(cum[k]=a+v),0);return cum}
function stats(cum){
 const p50=D.p50.map((v,k)=>v+cum[k]);let low=0;p50.forEach((v,k)=>{if(v<p50[low])low=k});
 let br=0;const wk=new Array(H).fill(0);D.paths.forEach(p=>{let hit=false;p.forEach((v,k)=>{if(v+cum[k]<S.floor){hit=true;wk[k]++}});if(hit)br++});
 const first=wk.findIndex(c=>c/D.paths.length>=.2);
 return{p50,low,lowv:p50[low],risk:br/D.paths.length,end:p50[H-1],first,wk:wk.map(c=>c/D.paths.length)}}
const base=stats(new Array(H).fill(0));

/* ---------- main chart ---------- */
const CW=900,CH=560,PL=62,PR=16,PT=16,PB=34;
function chart(cum){
 const all=[...D.hist,...D.p10,...D.p90,S.floor,0],sc=cum.some(v=>v)?D.p50.map((v,k)=>v+cum[k]):null;if(sc)all.push(...sc);
 const lo=Math.min(...all),hi=Math.max(...all),pad=(hi-lo)*.08,y0=lo-pad,y1=hi+pad,n=D.hist.length+H;
 const X=i=>PL+i/(n-1)*(CW-PL-PR),Y=v=>PT+(1-(v-y0)/(y1-y0))*(CH-PT-PB),h0=D.hist.length-1;
 let g='';const step=Math.pow(10,Math.floor(Math.log10((y1-y0)/4))),tick=[1,2,2.5,5,10].map(m=>m*step).find(t=>(y1-y0)/t<=6);
 for(let v=Math.ceil(y0/tick)*tick;v<=y1;v+=tick)g+=`<line x1="${PL}" x2="${CW-PR}" y1="${Y(v)}" y2="${Y(v)}" stroke="rgba(255,255,255,.06)"/><text x="${PL-8}" y="${Y(v)+4}" text-anchor="end" font-size="11" fill="#61668c">${k$(v)}</text>`;
 const lab=[...D.hist_dates,...D.weeks];for(let i=0;i<n;i+=4)g+=`<text x="${X(i)}" y="${CH-10}" text-anchor="middle" font-size="11" fill="#61668c">${dshort(lab[i])}</text>`;
 const fx=k=>X(h0+1+k),band=D.p90.map((v,k)=>`${fx(k)},${Y(v)}`).join(' ')+' '+D.p10.map((v,k)=>`${fx(k)},${Y(v)}`).reverse().join(' ');
 const bandStart=`${X(h0)},${Y(D.hist[h0])}`;
 const hp=D.hist.map((v,i)=>`${X(i)},${Y(v)}`).join(' ');
 const mp=[[X(h0),Y(D.hist[h0])],...D.p50.map((v,k)=>[fx(k),Y(v)])];
 const fy=Y(S.floor),gy=Y(S.floor*1.6);
 const stopF=v=>Math.max(0,Math.min(1,(v-PT)/(CH-PT-PB)));
 let s=`<svg viewBox="0 0 ${CW} ${CH}" width="100%" id="csvg"><defs>
 <linearGradient id="bandg" x1="0" x2="1"><stop stop-color="#22d3ee" stop-opacity=".28"/><stop offset="1" stop-color="#a78bfa" stop-opacity=".34"/></linearGradient>
 <linearGradient id="medg" gradientUnits="userSpaceOnUse" x1="0" y1="${PT}" x2="0" y2="${CH-PB}"><stop offset="0" stop-color="#34d399"/><stop offset="${stopF(gy)}" stop-color="#34d399"/><stop offset="${stopF((gy+fy)/2)}" stop-color="#fbbf24"/><stop offset="${stopF(fy)}" stop-color="#fb7185"/><stop offset="1" stop-color="#fb7185"/></linearGradient>
 <linearGradient id="histf" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#c4c8e8" stop-opacity=".18"/><stop offset="1" stop-color="#c4c8e8" stop-opacity="0"/></linearGradient>
 <filter id="glow"><feGaussianBlur stdDeviation="3.2" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter></defs>${g}
 <rect x="${X(h0)}" y="${PT}" width="${CW-PR-X(h0)}" height="${CH-PT-PB}" fill="rgba(167,139,250,.045)"/>
 <rect x="${PL}" y="${fy}" width="${CW-PL-PR}" height="${Math.max(0,CH-PB-fy)}" fill="rgba(251,113,133,.06)"/>
 <polygon points="${X(0)},${CH-PB} ${hp} ${X(h0)},${CH-PB}" fill="url(#histf)"/>
 <polygon points="${bandStart} ${band}" fill="url(#bandg)"/>
 <line x1="${PL}" x2="${CW-PR}" y1="${fy}" y2="${fy}" stroke="#fb7185" stroke-dasharray="6 5" stroke-width="1.6"/><text x="${CW-PR-4}" y="${fy-6}" text-anchor="end" font-size="11" fill="#fb7185">floor ${k$(S.floor)}</text>
 <polyline points="${hp}" fill="none" stroke="#c4c8e8" stroke-width="2.2"/>
 <polyline points="${mp.map(p=>p.join(',')).join(' ')}" fill="none" stroke="url(#medg)" stroke-width="3.6" filter="url(#glow)" stroke-linecap="round" stroke-linejoin="round"/>`;
 if(sc)s+=`<polyline points="${X(h0)},${Y(D.hist[h0])} ${sc.map((v,k)=>fx(k)+','+Y(v)).join(' ')}" fill="none" stroke="#f472b6" stroke-width="2.6" stroke-dasharray="7 5" filter="url(#glow)"/>`;
 const st=stats(cum),lx=fx(st.low),ly=Y(st.lowv);
 s+=`<line x1="${X(h0)}" x2="${X(h0)}" y1="${PT}" y2="${CH-PB}" stroke="rgba(255,255,255,.25)" stroke-dasharray="2 4"/><text x="${X(h0)+6}" y="${PT+12}" font-size="11" fill="#9aa0c3">today</text>
 <circle cx="${lx}" cy="${ly}" r="6" fill="#060512" stroke="${st.lowv<S.floor?'#fb7185':'#fbbf24'}" stroke-width="2.5" filter="url(#glow)"/><text x="${lx}" y="${ly+22}" text-anchor="middle" font-size="11.5" font-weight="650" fill="${st.lowv<S.floor?'#fb7185':'#fbbf24'}">low ${k$(st.lowv)}</text>
 <rect id="hov" x="${PL}" y="${PT}" width="${CW-PL-PR}" height="${CH-PT-PB}" fill="transparent"/><line id="hl" y1="${PT}" y2="${CH-PB}" stroke="rgba(255,255,255,.35)" opacity="0"/></svg>`;
 $('chart').innerHTML=s;
 const svg=$('csvg'),tip=$('tip'),hl=$('hl');
 svg.addEventListener('mousemove',e=>{const r=svg.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*CW,i=Math.max(0,Math.min(n-1,Math.round((x-PL)/(CW-PL-PR)*(n-1))));
  hl.setAttribute('x1',X(i));hl.setAttribute('x2',X(i));hl.setAttribute('opacity',1);
  let html;if(i<=h0)html=`<b>${dshort(D.hist_dates[i])}</b><div>Actual<span class="num">${usd(D.hist[i])}</span></div>`;
  else{const k=i-h0-1;html=`<b>Week ending ${dshort(D.weeks[k])}</b><div>Median<span class="num">${usd(D.p50[k])}</span></div><div>80% range<span class="num">${k$(D.p10[k])} – ${k$(D.p90[k])}</span></div><div>Below floor<span style="color:${riskCol(base.wk[k])}">${pct(base.wk[k])}</span></div>`+(sc?`<div style="color:#f472b6">Scenario<span class="num">${usd(sc[k])}</span></div>`:'')}
  tip.innerHTML=html;tip.style.opacity=1;tip.style.left=Math.min(innerWidth-200,e.clientX+16)+'px';tip.style.top=(e.clientY-10)+'px'});
 svg.addEventListener('mouseleave',()=>{tip.style.opacity=0;hl.setAttribute('opacity',0)});
}
function delta(el,v,fmt,goodUp=true){if(Math.abs(v)<.5&&fmt!==pct||fmt===pct&&Math.abs(v)<.005){el.textContent='no change';el.style.color='var(--f)';return}
 const good=goodUp?v>0:v<0;el.textContent=(v>0?'+':'−')+(fmt===pct?pct(Math.abs(v)):k$(Math.abs(v)));el.style.color=good?'var(--em)':'var(--co)'}
function update(){
 [['delay',v=>v+' days'],['push',v=>v+' days'],['hire',v=>usd(+v)],['ads',v=>(v>0?'+':'')+v+'%'],['buy',v=>usd(+v)],['bw',v=>v+' · '+dshort(D.weeks[v-1])]].forEach(([id,f])=>{const el=$(id);$('v_'+id).textContent=f(el.value);el.style.setProperty('--pct',(el.value-el.min)/(el.max-el.min)*100+'%')});
 const cum=scenario(),st=stats(cum);chart(cum);
 $('r_low').textContent=usd(st.lowv);$('r_low').style.color=st.lowv<S.floor?'var(--co)':'var(--t)';delta($('r_lowd'),st.lowv-base.lowv,k$);
 $('r_risk').textContent=pct(st.risk);$('r_risk').style.color=riskCol(st.risk);delta($('r_riskd'),st.risk-base.risk,pct,false);
 $('r_end').textContent=usd(st.end);delta($('r_endd'),st.end-base.end,k$);
 $('r_week').textContent=st.first>=0?dshort(D.weeks[st.first]):'none';$('r_week').style.color=st.first>=0?'var(--am)':'var(--em)';
 $('r_weeks').textContent=st.first>=0?'first week with ≥20% risk':'no week reaches 20% risk';}
['cust','delay','push','hire','ads','buy','bw'].forEach(id=>$(id).addEventListener('input',update));
$('reset').onclick=()=>{['delay','push','hire','ads','buy'].forEach(id=>$(id).value=0);$('bw').value=3;update()};
update();

/* ---------- bridge ---------- */
(function(){const tot=Object.entries(D.components).map(([k,v])=>[k,v.reduce((a,b)=>a+b,0)]).filter(e=>Math.abs(e[1])>1);
 const ins=tot.filter(e=>e[1]>0).sort((a,b)=>b[1]-a[1]),outs=tot.filter(e=>e[1]<0).sort((a,b)=>a[1]-b[1]);
 const steps=[['Cash today',S.cash_today,'t'],...ins.map(e=>[e[0],e[1],'i']),...outs.map(e=>[e[0],e[1],'o']),['In 13 weeks',S.cash_today+tot.reduce((a,e)=>a+e[1],0),'t']];
 let run=0;const bars=steps.map(s=>{if(s[2]==='t'){run=s[1];return[s[0],0,s[1],s[2],s[1]]}const a=run;run+=s[1];return[s[0],Math.min(a,run),Math.max(a,run),s[2],s[1]]});
 const mx=Math.max(...bars.map(b=>b[2])),W=620,rh=24,LW=170,HH=bars.length*rh+8,X=v=>LW+v/mx*(W-LW-70);
 let s=`<svg viewBox="0 0 ${W} ${HH}" width="100%"><defs><linearGradient id="gi" x1="0" x2="1"><stop stop-color="#10b981"/><stop offset="1" stop-color="#34d399"/></linearGradient><linearGradient id="go" x1="0" x2="1"><stop stop-color="#fb7185"/><stop offset="1" stop-color="#f472b6"/></linearGradient><linearGradient id="gt" x1="0" x2="1"><stop stop-color="#22d3ee"/><stop offset="1" stop-color="#a78bfa"/></linearGradient></defs>`;
 bars.forEach((b,i)=>{const y=i*rh+4,col=b[3]==='i'?'url(#gi)':b[3]==='o'?'url(#go)':'url(#gt)';
  s+=`<text x="${LW-10}" y="${y+15}" text-anchor="end" font-size="12" fill="${b[3]==='t'?'#eef0fb':'#9aa0c3'}" font-weight="${b[3]==='t'?650:400}">${esc(b[0])}</text>
  <rect x="${X(b[1])}" y="${y+3}" width="${Math.max(2,X(b[2])-X(b[1]))}" height="${rh-8}" rx="4" fill="${col}" opacity=".92"><animate attributeName="width" from="0" to="${Math.max(2,X(b[2])-X(b[1]))}" dur=".8s" fill="freeze"/></rect>
  <text x="${X(b[2])+6}" y="${y+15}" font-size="11.5" fill="${b[3]==='i'?'#34d399':b[3]==='o'?'#fb7185':'#eef0fb'}" class="num">${b[3]==='t'?k$(b[4]):(b[4]>0?'+':'−')+k$(Math.abs(b[4])).replace('−','')}</text>`;
  if(i<bars.length-1&&b[3]!=='t'||i===0){const nx=b[3]==='o'?b[1]:b[2];s+=`<line x1="${X(nx)}" x2="${X(nx)}" y1="${y+rh-5}" y2="${y+rh+3}" stroke="rgba(255,255,255,.2)"/>`}});
 $('bridge').innerHTML=s+'</svg>'})();

/* ---------- week table ---------- */
$('weeks').innerHTML=D.weeks.map((w,k)=>{let i=0,o=0;for(const c in D.components){const v=D.components[c][k];v>0?i+=v:o+=v}
 const r=base.wk[k],bg=r>=.5?'rgba(251,113,133,.22)':r>=.2?'rgba(251,191,36,.18)':'rgba(52,211,153,.1)';
 return`<tr><td>${dshort(w)}</td><td class="r num" style="color:var(--em)">${k$(i)}</td><td class="r num" style="color:var(--co)">${k$(o)}</td><td class="r num">${usd(D.p50[k])}</td><td class="r rk num" style="background:${bg};color:${riskCol(r)}">${pct(r)}</td></tr>`}).join('');

/* ---------- customers ---------- */
const maxLate=Math.max(1,...D.customers.map(c=>c.avg_days_late||0));
$('cust_t').innerHTML=D.customers.map(c=>{const l=Math.max(0,c.avg_days_late||0),col=l>20?'var(--co)':l>8?'var(--am)':'var(--em)';
 return`<tr><td>${esc(c.customer)}</td><td class="r num">Net ${c.terms}</td><td class="r num">${Math.round(c.avg_days_to_pay)}d</td><td><span class="bar"><i style="width:${l/maxLate*100}%;background:${col};box-shadow:0 0 10px ${col}"></i></span> <span class="num" style="color:${col};font-size:12px">+${Math.round(l)}</span></td><td class="r num">${k$(c.open_ar)}</td><td class="r num" style="color:${c.overdue_ar>0?'var(--co)':'var(--f)'}">${c.overdue_ar>0?k$(c.overdue_ar):'—'}</td></tr>`}).join('');

/* ---------- recurring ---------- */
const flagCol=f=>f.startsWith('price')?'#fbbf24':f.startsWith('overlap')?'#f472b6':f==='stopped'?'#61668c':'#22d3ee';
$('rec_sub').textContent=k$(S.monthly_recurring)+'/month committed';
$('rec').innerHTML=[...D.streams].sort((a,b)=>(b.flags.length>0)-(a.flags.length>0)||a.annual_cost-b.annual_cost).map(s=>`<tr style="${s.active?'':'opacity:.55'}"><td>${esc(s.key.replace(/\b\w/g,c=>c.toUpperCase()).replace(/\B\w/g,c=>c.toLowerCase()))}<div class="sub">${esc(s.category)}</div></td><td>${s.cadence}</td><td class="r num">${usd(-s.amount)}</td><td class="r num">${k$(-s.annual_cost)}</td><td>${s.flags.map(f=>`<span class="pill" style="color:${flagCol(f)};border-color:${flagCol(f)}55">${esc(f.replace(/\(.*\)/,'').trim())}</span>`).join('')}</td></tr>`).join('');

/* ---------- savings ---------- */
$('sav').innerHTML=D.savings.map(s=>`<tr><td><b>${esc(s.lead)}</b><div class="sub">${esc(s.detail)}</div></td><td class="r num" style="color:var(--em);font-weight:650;font-size:15px">${usd(s.annual_value)}</td></tr>`).join('')+
 `<tr><td><b>Collect from late payers on terms</b><div class="sub">average cash carried because customers pay after the due date</div></td><td class="r num" style="color:var(--cy);font-weight:650;font-size:15px">${usd(S.cash_tied_up)}</td></tr>`;

/* ---------- backtest ---------- */
(function(){const b=D.backtest;if(!b.length){$('bt').innerHTML='<p class="sub">Needs at least 26 weeks of history.</p>';return}
 $('bt_sub').textContent=b.length+' past forecasts scored';
 const W=560,rh=26,HH=b.length*rh+30,mx=Math.max(...b.map(r=>Math.max(r.error_pct,r.naive_error_pct))),X=v=>120+v/mx*(W-250);
 let s=`<svg viewBox="0 0 ${W} ${HH}" width="100%"><text x="120" y="12" font-size="11" fill="#a78bfa">■ cashpilot</text><text x="210" y="12" font-size="11" fill="#61668c">■ run-rate baseline</text>`;
 b.forEach((r,i)=>{const y=i*rh+22;s+=`<text x="110" y="${y+14}" text-anchor="end" font-size="11.5" fill="#9aa0c3">from ${dshort(String(r.as_of).slice(0,10))}</text>
 <rect x="120" y="${y+2}" width="${X(r.naive_error_pct)-120}" height="7" rx="3" fill="#61668c" opacity=".55"/><rect x="120" y="${y+11}" width="${X(r.error_pct)-120}" height="8" rx="3" fill="url(#gt2)"/>
 <text x="${X(Math.max(r.error_pct,r.naive_error_pct))+6}" y="${y+16}" font-size="11" fill="#eef0fb">${pct(r.error_pct)} vs ${pct(r.naive_error_pct)}</text>`});
 $('bt').innerHTML=s+'<defs><linearGradient id="gt2" x1="0" x2="1"><stop stop-color="#22d3ee"/><stop offset="1" stop-color="#a78bfa"/></linearGradient></defs></svg>';
 $('method').innerHTML=`Each bar re-runs the forecast as of a past date and compares the weekly balance path with what actually happened (error as a share of average balance). Across ${b.length} back-dated forecasts the median path was <b>${pct(S.bt_accuracy,1)} accurate</b> versus ${pct(S.bt_naive_accuracy,1)} for a trailing run-rate, and <b>${pct(S.bt_coverage)}</b> of actual balances fell inside the 80% range (scored leave-one-out). Receivables are timed invoice by invoice from each customer's own payment history; payroll, rent, loans and subscriptions sit on their real calendar; taxes follow IRS due dates; everything else follows its 26-week run-rate shaped by last year's seasonality.`})();
</script></body></html>"""
