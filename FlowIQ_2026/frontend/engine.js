/* ================= utilities ================= */
const $ = id => document.getElementById(id);
const fmtINR = n => '\u20B9' + Math.round(n).toLocaleString('en-IN');
function mulberry32(a){return function(){a|=0;a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}
function erf(x){const s=x<0?-1:1;x=Math.abs(x);const t=1/(1+.3275911*x);const y=1-((((1.061405429*t-1.453152027)*t+1.421413741)*t-.284496736)*t+.254829592)*t*Math.exp(-x*x);return s*y}
const normCDF=x=>.5*(1+erf(x/Math.SQRT2));
const lognormCDF=(t,mu,sg)=>t<=0?0:normCDF((Math.log(t)-mu)/sg);
function lognormInv(u,mu,sg){const a=[-39.69683028665376,220.9460984245205,-275.9285104469687,138.3577518672690,-30.66479806614716,2.506628277459239],b=[-54.47609879822406,161.5858368580409,-155.6989798598866,66.80131188771972,-13.28068155288572],c=[-.007784894002430293,-.3223964580411365,-2.400758277161838,-2.549732539343734,4.374664141464968,2.938163982698783],d=[.007784695709041462,.3224671290700398,2.445134137142996,3.754408661907416];const pl=.02425;let q,r,z;if(u<pl){q=Math.sqrt(-2*Math.log(u));z=(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)}else if(u<=1-pl){q=u-.5;r=q*q;z=(((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q/(((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)}else{q=Math.sqrt(-2*Math.log(1-u));z=-(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5])/((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)}return Math.exp(mu+sg*z)}

/* ================= constants (mirror flowiq/config.py) ================= */
const W_READY={prog:.35,inv:.25,proc:.20,docs:.10,bill:.10};
const LADDER=[[0,'WARD COORDINATOR'],[12,'DUTY MEDICAL OFFICER'],[24,'DISCHARGE EXECUTIVE'],[48,'OPERATIONS HEAD']];
const CHANNELS=[[0,'IN-APP'],[6,'SMS'],[18,'WHATSAPP']];
const ARPOB=65572, STALE_H=4, THREE_DAY_H=72;
const COLORS={on:'#0E7C86',delay:'#C77700',esc:'#C0362C'};
const REASON_LABEL={AWAITING_INVESTIGATION:'Awaiting investigation',TPA_APPROVAL_PENDING:'TPA approval pending',INCOMPLETE_DOCUMENTATION:'Documentation pending',PROCEDURE_NOT_COMPLETED:'Procedure not completed',UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE:'Discharge Executive queue'};

/* ================= state ================= */
const rng = mulberry32(DATA.sim?.seed||20260708);
const T0 = new Date(DATA.as_of.replace(' ','T')).getTime();
let simNow=T0, speed=5, paused=false, dischargedCount=0, familyMsgs=0, eventsProcessed=0, lastEventAt=T0;
const patients=new Map(); const schedule=[]; let mode='embed';
const hoursIn=p=>(simNow-p.admitTs)/3.6e6;

function drawTrueLOS(p){const t=Math.max(hoursIn(p)/24,.01);const F=lognormCDF(t,p.mu,p.sigma);const u=F+Math.pow(rng(),1.8)*(1-F)*.995+1e-6;return lognormInv(Math.min(u,.9999),p.mu,p.sigma)}
function addEvent(t,ev){schedule.push({t,...ev});schedule.sort((a,b)=>a.t-b.t)}

function scheduleOps(p){
  const h=3.6e6;
  for(let i=0;i<p.ops.open_investigations;i++) addEvent(simNow+(0.5+rng()*7.5)*h*(i+1),{type:'RESULT_FILED',id:p.id});
  if(p.payer==='TPA'&&p.ops.billing_initiated&&!p.ops.tpa_approval_received) addEvent(simNow+(2+rng()*16)*h,{type:'TPA_APPROVED',id:p.id});
  if(p.ops.discharge_decided&&(!p.ops.summary_completed||!p.ops.docs_completed)) addEvent(simNow+(1+rng()*9)*h,{type:'DOCS_DONE',id:p.id});
  if(p.ops.procedure_scheduled&&!p.ops.procedure_completed) addEvent(simNow+(1+rng()*11)*h,{type:'PROC_DONE',id:p.id});
}
function initPatients(){
  DATA.patients.forEach(src=>{
    const p={...src,ops:{...src.ops},admitTs:new Date(src.admitted.replace(' ','T')).getTime(),
             noteFlags:[...(src.note_flags||[])],comms:[],gone:false,notified75:false,bypass:null,tpaWaitStart:null};
    if(p.payer==='TPA'&&p.ops.billing_initiated&&!p.ops.tpa_approval_received) p.tpaWaitStart=p.admitTs+rng()*.5*(simNow-p.admitTs);
    p.trueLOS=drawTrueLOS(p);
    patients.set(p.id,p); scheduleOps(p);
  });
  (DATA.incoming_pool||[]).forEach(inc=>addEvent(T0+inc.arrive_after_min*6e4,{type:'ADMIT',inc}));
}
function blockers(p){const b=[];
  if(p.ops.open_investigations>0)b.push('inv');
  if(p.payer==='TPA'&&p.ops.billing_initiated&&!p.ops.tpa_approval_received)b.push('tpa');
  if(p.ops.discharge_decided&&(!p.ops.summary_completed||!p.ops.docs_completed))b.push('docs');
  if(p.ops.procedure_scheduled&&!p.ops.procedure_completed)b.push('proc');
  return b}

function evaluate(p){
  const losH=hoursIn(p),losD=losH/24;
  p.hours_past_edd=losH-p.los_p50*24;
  p.hours_past_p90=losH-p.los_p90*24;
  const rs=[];
  if(p.hours_past_edd>0&&!p.bypass){
    if(p.ops.open_investigations>0&&p.ops.oldest_pending_result_hours>STALE_H)rs.push('AWAITING_INVESTIGATION');
    if(p.payer==='TPA'&&p.ops.billing_initiated&&!p.ops.tpa_approval_received)rs.push('TPA_APPROVAL_PENDING');
    if(p.ops.discharge_decided&&(!p.ops.summary_completed||!p.ops.docs_completed))rs.push('INCOMPLETE_DOCUMENTATION');
    if(p.ops.procedure_scheduled&&!p.ops.procedure_completed)rs.push('PROCEDURE_NOT_COMPLETED');
    if(!rs.length)rs.push('UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE');
  }
  p.delay_reasons=rs;
  p.escalation='NONE';
  if(p.hours_past_p90>=0)for(const[th,n]of LADDER)if(p.hours_past_p90>=th)p.escalation=n;
  p.channel='IN-APP';
  if(p.hours_past_p90>=0)for(const[th,c]of CHANNELS)if(p.hours_past_p90>=th)p.channel=c;
  p.threeDay=p.hours_past_edd>=THREE_DAY_H;
  const prog=Math.min(losD/p.los_p50,1);
  const inv=Math.max(0,1-p.ops.open_investigations/Math.max(p.ops.total_investigations,1));
  const proc=p.ops.procedure_scheduled?p.ops.procedure_completed:1;
  const docs=(p.ops.summary_completed+p.ops.docs_completed)/2;
  const bill=p.payer==='TPA'?p.ops.tpa_approval_received:1;
  p.readiness=Math.round(100*(W_READY.prog*prog+W_READY.inv*inv+W_READY.proc*proc+W_READY.docs*docs+W_READY.bill*bill));
  const t=Math.max(losD,.01),S=Math.max(1-lognormCDF(t,p.mu,p.sigma),1e-6);
  p.p24=Math.min(Math.max((lognormCDF(t+1,p.mu,p.sigma)-lognormCDF(t,p.mu,p.sigma))/S,0),1);
  p.p48=Math.min(Math.max((lognormCDF(t+2,p.mu,p.sigma)-lognormCDF(t,p.mu,p.sigma))/S,0),1);
  p.revenue=Math.max(p.hours_past_edd/24,0)*ARPOB;
  p.state=p.escalation!=='NONE'?'esc':(p.hours_past_edd>0?'delay':'on');
}

/* ---- family communications (WhatsApp simulation) ---- */
function comm(p,txt){p.comms.push({t:fmtClock(simNow),txt});familyMsgs++;
  pushFeed(fmtClock(simNow),p.id,'wa','FAMILY · WHATSAPP',txt,true)}
function checkFamily(p){
  if(!p.notified75&&p.readiness>=75&&!p.gone){p.notified75=true;
    const edd=new Date(p.admitTs+p.los_p50*24*3.6e6);
    comm(p,`Discharge preparation has begun. Expected discharge around ${fmtClock(edd.getTime())} ${edd.toDateString().slice(0,10)}.`)}
}

/* ================= event firing ================= */
function fireEvent(ev){
  eventsProcessed++; lastEventAt=ev.t;
  const clk=fmtClock(ev.t);
  if(ev.type==='ADMIT'){
    const inc=ev.inc;
    const p={...inc,ops:{total_investigations:2+Math.floor(rng()*5),open_investigations:1+Math.floor(rng()*2),
      oldest_pending_result_hours:0,billing_initiated:0,tpa_approval_received:0,discharge_decided:0,
      summary_completed:0,docs_completed:0,procedure_scheduled:rng()<.4?1:0,procedure_completed:0},
      admitTs:ev.t,noteFlags:[],comms:[],gone:false,notified75:false,bypass:null,tpaWaitStart:null,
      readmission_risk:.08+rng()*.2};
    p.trueLOS=lognormInv(Math.min(rng(),.999),p.mu,p.sigma);
    patients.set(p.id,p);scheduleOps(p);
    pushFeed(clk,p.id,'ok','NEW ADMISSION',`${p.specialty} · ${p.payer}${p.insurer?' ('+p.insurer+')':''} · EDD band ${p.los_p10}\u2013${p.los_p90}d, expected ${p.los_p50}d`,true);
    toast(`New admission ${p.id} \u2192 ${p.ward}`); renderBoard(); return;
  }
  const p=patients.get(ev.id); if(!p||p.gone)return;
  if(ev.type==='RESULT_FILED'&&p.ops.open_investigations>0){p.ops.open_investigations--;p.ops.oldest_pending_result_hours=0;
    pushFeed(clk,p.id,'ok','LAB RESULT FILED',`${p.pending_test||'Investigation'} reported · ${p.ops.open_investigations} still open`,true)}
  if(ev.type==='TPA_APPROVED'){p.ops.tpa_approval_received=1;
    pushFeed(clk,p.id,'ok','TPA APPROVAL RECEIVED',`${p.insurer||'Insurer'} cleared · billing can proceed`,true);toast(`TPA approval · ${p.id} (${p.insurer||''})`)}
  if(ev.type==='DOCS_DONE'){p.ops.summary_completed=1;p.ops.docs_completed=1;
    pushFeed(clk,p.id,'ok','DOCUMENTATION COMPLETE',`Summary filed${p.doc_owner?' by '+p.doc_owner:''}`,true)}
  if(ev.type==='PROC_DONE'){p.ops.procedure_completed=1;
    pushFeed(clk,p.id,'ok','PROCEDURE COMPLETED','Scheduled procedure done',true)}
  if(ev.type==='ARRIVAL_NUDGE'&&!p.gone){comm(p,'Discharge completing in about 45 minutes. You can start for the hospital now.')}
  if(ev.type==='DISCHARGE'){
    p.gone=true;dischargedCount++;
    comm(p,'Digital discharge kit sent: summary, prescriptions, follow-up date, diet instructions.');
    pushFeed(clk,p.id,'ok','DISCHARGED · BED RELEASED',`${p.ward} · LOS ${(hoursIn(p)/24).toFixed(1)}d vs predicted ${p.los_p50}d`,true);
    toast(`${p.id} discharged · bed released in ${p.ward}`);
    const g=document.querySelector(`.chipg[data-id="${p.id}"]`);
    if(g){g.classList.add('leaving');setTimeout(()=>renderBoard(),650)}else renderBoard();
  }
}
function maybeDischarge(){
  patients.forEach(p=>{
    if(p.gone||p.dischargeQueued)return;
    const clinicallyDone=hoursIn(p)/24>=p.trueLOS;
    if((clinicallyDone&&blockers(p).length===0)||(p.bypass&&clinicallyDone)){
      p.dischargeQueued=true;
      addEvent(simNow+15*6e4,{type:'ARRIVAL_NUDGE',id:p.id});
      addEvent(simNow+60*6e4,{type:'DISCHARGE',id:p.id});
    }});
}
function agePending(dtH){patients.forEach(p=>{if(!p.gone&&p.ops.open_investigations>0)p.ops.oldest_pending_result_hours+=dtH})}

/* ================= rendering ================= */
function fmtClock(ms){const d=new Date(ms);return String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0')}
const alive=()=>[...patients.values()].filter(p=>!p.gone);

let prevKpi={};
function renderKPIs(){
  const A=alive();
  const onTrack=A.filter(p=>p.state==='on').length;
  const e24=A.reduce((s,p)=>s+p.p24,0),e48=A.reduce((s,p)=>s+p.p48,0);
  const rev=A.reduce((s,p)=>s+p.revenue,0);
  const vals={census:A.length,on:Math.round(100*onTrack/Math.max(A.length,1))+'%',delayed:A.length-onTrack,
    e24:e24.toFixed(1),e48:e48.toFixed(1),rev:fmtINR(rev),dis:dischargedCount};
  $('kpis').innerHTML=`
    <div class="kpi" data-tip="<b>Live census.</b> Inpatients currently on the board. Rises with admissions, falls with discharges, in real time."><div class="v" id="k-census">${vals.census}</div><div class="l">Live census</div></div>
    <div class="kpi good" data-tip="<b>On track.</b> Share of the census still inside their predicted discharge window (before their P50 Expected Discharge Date)."><div class="v" id="k-on">${vals.on}</div><div class="l">On track (${onTrack})</div></div>
    <div class="kpi warn" data-tip="<b>Past predicted discharge.</b> Patients beyond their EDD right now. Each carries an auto-classified cause in the Delay Reasons panel."><div class="v" id="k-delayed">${vals.delayed}</div><div class="l">Past predicted discharge</div></div>
    <div class="kpi good" data-tip="<b>Beds releasing in 24h.</b> Sum of every patient's own probability of discharging within 24 hours, from their calibrated LOS distribution. Fractional by design: 6.7 expected beds is more honest than a fake integer."><div class="v" id="k-e24">${vals.e24}</div><div class="l">Beds releasing · 24h</div></div>
    <div class="kpi good" data-tip="<b>Beds releasing in 48h.</b> Same computation over a 48 hour horizon. Feeds the ward occupancy risk view."><div class="v" id="k-e48">${vals.e48}</div><div class="l">Beds releasing · 48h</div></div>
    <div class="kpi crit" data-tip="<b>Bed-day value at risk.</b> Hours past EDD across all delayed patients, priced at the hospital's ARPOB of \u20B965,572 per occupied bed day. Recomputed every simulated minute."><div class="v" id="k-rev">${vals.rev}</div><div class="l">Bed-day value at risk</div></div>
    <div class="kpi good" data-tip="<b>Discharged this session.</b> Beds returned to the pool since this view opened, including the family notification and digital discharge kit flow."><div class="v" id="k-dis">${vals.dis}</div><div class="l">Discharged this session</div></div>`;
  for(const k in vals)if(prevKpi[k]!==undefined&&prevKpi[k]!==vals[k]){
    const el=$('k-'+k);if(el){el.classList.add('bump');setTimeout(()=>el.classList.remove('bump'),520)}}
  prevKpi=vals;
}

function chipTip(p){
  return `<b>${p.id}</b> · ${p.ward} · ${p.specialty}<br>${p.payer}${p.insurer?' · '+p.insurer:''} · age ${p.age}<br>EDD ${p.los_p50}d (band ${p.los_p10}\u2013${p.los_p90}d)<br>Readiness <b>${p.readiness}</b> · P(24h) ${Math.round(p.p24*100)}%${p.delay_reasons.length?'<br>'+p.delay_reasons.map(r=>REASON_LABEL[r]).join(', '):''}${p.threeDay?'<br><b>Three-day rule active</b>':''}<br><i>Click for full intelligence</i>`;
}
function renderBoard(){
  const svg=$('flowboard');
  const pts=alive().sort((a,b)=>b.hours_past_edd-a.hours_past_edd);
  const W=1416,rowH=25,pad={l:58,r:18,t:32,b:24};
  const H=pad.t+pts.length*rowH+pad.b;
  svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.setAttribute('height',Math.max(H,120));
  const minH=-96,maxH=168;
  const x=h=>pad.l+(Math.max(minH,Math.min(maxH,h))-minH)/(maxH-minH)*(W-pad.l-pad.r);
  let g='';
  for(let h=minH;h<=maxH;h+=24){
    const lab=h===0?'NOW':(h>0?'+'+h/24+'d':h/24+'d');
    g+=`<line x1="${x(h)}" y1="${pad.t-8}" x2="${x(h)}" y2="${H-pad.b}" stroke="${h===0?'#0F2430':'#DCE4E9'}" stroke-width="${h===0?2:1}"/>`;
    g+=`<text x="${x(h)}" y="${pad.t-13}" text-anchor="middle" font-size="10" font-family="ui-monospace,monospace" fill="${h===0?'#0F2430':'#8AA0AB'}">${lab}</text>`;
  }
  pts.forEach((p,i)=>{
    const y=pad.t+i*rowH+rowH/2,c=COLORS[p.state];
    const hEdd=-p.hours_past_edd;
    const bandLo=hEdd-(p.los_p50-p.los_p10)*24,bandHi=hEdd+(p.los_p90-p.los_p50)*24;
    g+=`<text x="${pad.l-8}" y="${y+3}" text-anchor="end" font-size="10" font-family="ui-monospace,monospace" fill="#4A5F6B">${p.id.slice(-4)}</text>`;
    g+=`<g class="chipg" tabindex="0" role="listitem" data-id="${p.id}" data-tipid="${p.id}">`;
    g+=`<line x1="${x(bandLo)}" y1="${y}" x2="${x(bandHi)}" y2="${y}" stroke="${c}" stroke-opacity=".3" stroke-width="6" stroke-linecap="round"/>`;
    const cx=x(hEdd);
    g+=`<rect class="body" x="${cx-33}" y="${y-9}" width="66" height="18" rx="9" fill="${c}"/>`;
    g+=`<text x="${cx}" y="${y+3.5}" text-anchor="middle" font-size="9.5" font-family="ui-monospace,monospace" fill="#fff" pointer-events="none">${p.ward.split(' ')[0]} · ${p.readiness}</text>`;
    if(p.threeDay)g+=`<circle cx="${cx+40}" cy="${y}" r="3.5" fill="#C0362C"/>`;
    g+='</g>';
  });
  svg.innerHTML=g;
}

function renderDelayChart(){
  const counts={};
  alive().forEach(p=>p.delay_reasons.forEach(r=>counts[r]=(counts[r]||0)+1));
  const rows=Object.entries(counts).sort((a,b)=>b[1]-a[1]);
  const max=Math.max(...rows.map(r=>r[1]),1);
  const colors={AWAITING_INVESTIGATION:'#C77700',TPA_APPROVAL_PENDING:'#C0362C',INCOMPLETE_DOCUMENTATION:'#8A6FB0',PROCEDURE_NOT_COMPLETED:'#B8860B',UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE:'#4A5F6B'};
  $('delaychart').innerHTML=rows.length?rows.map(([r,n])=>`
    <div class="hbar-row" data-tip="<b>${REASON_LABEL[r]}.</b> ${n} patient(s) currently flagged. ${r==='TPA_APPROVAL_PENDING'?'See the Payer Intelligence tab for per-insurer clocks.':r==='UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE'?'These need one human tap; everything else classified itself.':'Auto-detected from structured HMS data.'}">
      <span class="w">${REASON_LABEL[r]}</span>
      <div style="flex:1"><div class="hbar" style="width:${n/max*100}%;background:${colors[r]||'#4A5F6B'}"></div></div>
      <span class="hbar-val">${n}</span></div>`).join('')
    :'<div style="padding:14px 16px;font-size:12.5px;color:var(--green)">No delayed patients right now.</div>';
}

function renderEscPanel(){
  const esc=alive().filter(p=>p.escalation!=='NONE'||p.threeDay||p.delay_reasons.includes('UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE'))
    .sort((a,b)=>b.hours_past_p90-a.hours_past_p90);
  $('escpanel').innerHTML=esc.length?esc.map(p=>`
    <div class="feed-item">
      <span class="who" data-id="${p.id}">${p.id}</span>
      <div style="flex:1">
        ${p.escalation!=='NONE'?`<span class="tag esc" data-tip="Escalation level from hours past the P90 upper bound: 0h ward coordinator, 12h duty medical officer, 24h discharge executive, 48h operations head.">${p.escalation}</span>`:''}
        ${p.threeDay?`<span class="tag esc" data-tip="<b>Three-day rule.</b> Same delay persisting 72 hours. Auto-escalated to unit head with a persistence summary. Cannot be overridden at ward level.">3-DAY RULE</span>`:''}
        ${p.delay_reasons.includes('UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE')?`<span class="tag delay">EXEC QUEUE</span>`:''}
        <div class="escpath" data-tip="<b>Adaptive channel escalation.</b> Notification intensity rises with unresolved time past P90: in-app first, SMS at 6h, WhatsApp at 18h. In production the timing adapts to historical response patterns per recipient and hour of day.">
          ${CHANNELS.map(([th,c],i)=>`<span class="ch ${p.channel===c||CHANNELS.findIndex(x=>x[1]===p.channel)>i?'hit':''}">${c}</span>${i<2?'<span class="arr">\u2192</span>':''}`).join('')}
        </div>
        <div style="font-size:11.5px;color:var(--ink-soft);margin-top:4px">${p.delay_reasons.map(r=>REASON_LABEL[r]).join(' · ')||'past P90 band'} · ${Math.max(0,Math.round(p.hours_past_edd))}h past EDD</div>
      </div></div>`).join('')
    :'<div style="padding:14px 16px;font-size:12.5px;color:var(--green)">No active escalations.</div>';
}

function renderWardCards(){
  const A=alive();
  $('wardcards').innerHTML=(DATA.wards_meta||[]).map(w=>{
    const inWard=A.filter(p=>p.ward===w.ward);
    const census=inWard.length, rel24=inWard.reduce((s,p)=>s+p.p24,0);
    const projected=census-rel24+w.forecast_adm_24h;
    const occ=projected/w.capacity;
    const risk=occ>=1?'HIGH':occ>=.9?'MODERATE':'LOW';
    const over=A.filter(p=>p.ward===w.ward&&p.hours_past_edd>0).length;
    return `<div class="wardcard" data-tip="<b>${w.ward}.</b> Projected 24h occupancy: census ${census} minus ${rel24.toFixed(1)} expected releases plus ${w.forecast_adm_24h} forecast admissions = ${projected.toFixed(1)} against ${w.capacity} beds (${Math.round(occ*100)}%). ${risk==='HIGH'?'Action today: pull forward the highest-readiness discharges in this ward.':risk==='MODERATE'?'Watch: little slack if admissions run hot.':'Comfortable slack.'}">
      <h3>${w.ward}</h3>
      <div class="wc-row"><span>Census / capacity</span><b>${census} / ${w.capacity}</b></div>
      <div class="occbar"><div class="fill" style="width:${Math.min(occ,1.15)/1.15*100}%;background:${risk==='HIGH'?'var(--crit)':risk==='MODERATE'?'var(--amber)':'var(--teal)'}"></div><div class="cap" style="left:${1/1.15*100}%"></div></div>
      <div class="wc-row"><span>Expected releases 24h</span><b>${rel24.toFixed(1)}</b></div>
      <div class="wc-row"><span>Forecast admissions 24h</span><b>${w.forecast_adm_24h}</b></div>
      <div class="wc-row"><span>Past EDD in ward</span><b>${over}</b></div>
      <div class="wc-row"><span>Projected occupancy</span><b>${Math.round(occ*100)}%</b></div>
      <div style="margin-top:7px"><span class="risk ${risk}">${risk} RISK</span></div>
    </div>`}).join('');
}

function renderWards(){
  const agg={};
  alive().forEach(p=>{const a=agg[p.ward]=agg[p.ward]||{w24:0,w48:0};a.w24+=p.p24;a.w48+=p.p48});
  const rows=Object.entries(agg).sort();
  const max=Math.max(...rows.map(([,v])=>v.w48),.1);
  $('wards').innerHTML=rows.map(([w,v])=>`
    <div class="hbar-row" data-tip="<b>${w}.</b> ${v.w24.toFixed(1)} beds expected free within 24h, ${v.w48.toFixed(1)} within 48h. Hover the Wards tab cards for the full occupancy math.">
      <span class="w">${w}</span>
      <div style="flex:1"><div class="hbar" style="width:${v.w24/max*100}%;background:var(--teal)"></div>
      <div class="hbar" style="width:${v.w48/max*100}%;background:var(--teal-soft);border:1px solid var(--teal);margin-top:3px"></div></div>
      <span class="hbar-val">${v.w24.toFixed(1)} / ${v.w48.toFixed(1)}</span></div>`).join('');
}

function renderOPD(){
  $('opdrows').innerHTML=(DATA.opd_ipd||[]).map(o=>`
    <tr><td class="mono">${o.id}</td><td>${o.specialty}</td><td>${o.procedure}</td>
    <td class="mono" data-tip="Probability this OPD case converts to inpatient admission today, from the conversion model.">${Math.round(o.prob*100)}%</td>
    <td>${o.prob>=.6?`<span class="tag ok" data-tip="Conversion probability at or above 60 percent: recommend holding a bed in the suggested ward.">${o.ward}</span>`:`<span style="color:var(--ink-faint);font-size:11.5px">watch</span>`}</td></tr>`).join('');
}

function renderPayer(){
  const A=alive();
  const waiting=A.filter(p=>p.payer==='TPA'&&p.ops.billing_initiated&&!p.ops.tpa_approval_received);
  const maxH=Math.max(...waiting.map(p=>Math.max((simNow-(p.tpaWaitStart||simNow))/3.6e6,p.insurer_avg_tat_h||8)),14);
  $('tpaclocks').innerHTML=waiting.length?waiting.sort((a,b)=>(simNow-(b.tpaWaitStart||simNow))-(simNow-(a.tpaWaitStart||simNow))).map(p=>{
    const el=Math.max((simNow-(p.tpaWaitStart||simNow))/3.6e6,0);
    const bench=p.insurer_avg_tat_h||8;
    const late=el>bench;
    return `<div class="hbar-row" data-tip="<b>${p.id} · ${p.insurer||'TPA'}.</b> Waiting ${el.toFixed(1)}h for approval against this insurer's historical average of ${bench}h. ${late?'Running late versus the insurer\u2019s own norm: candidate for a proactive call to the TPA desk.':'Within the insurer\u2019s normal window.'} Click the patient ID on any panel for the full case.">
      <span class="w mono" style="min-width:190px">${p.id} · ${p.insurer||'TPA'}</span>
      <div style="flex:1;position:relative"><div class="hbar" style="width:${el/maxH*100}%;background:${late?'var(--crit)':'var(--amber)'}"></div>
      <div style="position:absolute;top:-3px;bottom:-3px;left:${bench/maxH*100}%;width:2px;background:var(--ink)"></div></div>
      <span class="hbar-val">${el.toFixed(1)}h / ${bench}h</span></div>`}).join('')
    :'<div style="padding:14px 16px;font-size:12.5px;color:var(--green)">No TPA approvals pending right now.</div>';

  const byIns={};
  A.forEach(p=>{if(p.insurer&&p.delay_reasons.includes('TPA_APPROVAL_PENDING'))byIns[p.insurer]=(byIns[p.insurer]||0)+p.revenue});
  const rows=Object.entries(byIns).sort((a,b)=>b[1]-a[1]);
  const maxR=Math.max(...rows.map(r=>r[1]),1);
  $('payerrev').innerHTML=rows.length?rows.map(([ins,r])=>`
    <div class="hbar-row" data-tip="Bed-day value currently at risk on patients whose delay involves a pending ${ins} approval."><span class="w">${ins}</span>
      <div style="flex:1"><div class="hbar" style="width:${r/maxR*100}%;background:var(--crit)"></div></div>
      <span class="hbar-val" style="min-width:86px">${fmtINR(r)}</span></div>`).join('')
    :'<div style="padding:14px 16px;font-size:12.5px;color:var(--green)">No insurer-linked revenue at risk right now.</div>';

  const mix={};A.forEach(p=>mix[p.payer]=(mix[p.payer]||0)+1);
  const mrows=Object.entries(mix).sort((a,b)=>b[1]-a[1]);
  const mc={CASH:'#0E7C86',TPA:'#C77700',CORPORATE:'#4A5F6B',GOVT_SCHEME:'#8A6FB0'};
  $('payermix').innerHTML=mrows.map(([k,n])=>`
    <div class="hbar-row" data-tip="${k}: ${n} of ${A.length} current inpatients (${Math.round(n/A.length*100)}%)."><span class="w">${k}</span>
      <div style="flex:1"><div class="hbar" style="width:${n/A.length*100}%;background:${mc[k]||'#4A5F6B'}"></div></div>
      <span class="hbar-val">${n}</span></div>`).join('');
}

function renderReports(){
  const wr=DATA.weekly_report||{};
  $('weekof').textContent='week of '+(wr.week_of||'');
  $('issues').innerHTML=(wr.top_issues||[]).map((iss,i)=>`
    <div class="issue" data-tip="Systemic issue ${i+1} of 3, ranked by delay minutes attributable this week. The recommendation is zero-cost-first by design.">
      <h3>${i+1}. ${iss.title}</h3><p>${iss.detail}</p>
      <div class="act"><b>Recommended action:</b> ${iss.action}</div></div>`).join('');
  $('alosrows').innerHTML=(wr.alos_variance||[]).map(a=>{
    const d=(a.current-a.baseline).toFixed(1);
    return `<tr><td>${a.specialty}</td><td class="mono">${a.baseline}d</td><td class="mono">${a.current}d</td>
      <td class="mono" style="color:var(--green)" data-tip="${Math.abs(d)} day(s) recovered per average ${a.specialty.toLowerCase()} episode versus the pre-FlowIQ baseline.">${d}d</td></tr>`}).join('');
  const s=wr.excellence_series||[];
  if(s.length){
    const svg=$('excellence'),W=430,H=150,pl=34,pb=22,pt=14,pr=14;
    svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
    const min=Math.min(...s)-4,max=Math.max(...s)+4;
    const px=i=>pl+i/(s.length-1)*(W-pl-pr),py=v=>H-pb-(v-min)/(max-min)*(H-pb-pt);
    let g='';[min+4,max-4].forEach(v=>{g+=`<line x1="${pl}" y1="${py(v)}" x2="${W-pr}" y2="${py(v)}" stroke="#EEF2F4"/><text x="${pl-5}" y="${py(v)+3}" text-anchor="end" font-size="9" fill="#8AA0AB" font-family="ui-monospace,monospace">${v}</text>`});
    let path='';s.forEach((v,i)=>{path+=(i?'L':'M')+px(i)+','+py(v)});
    g+=`<path d="${path}" fill="none" stroke="#0E7C86" stroke-width="2.5"/>`;
    s.forEach((v,i)=>{g+=`<circle cx="${px(i)}" cy="${py(v)}" r="3" fill="#0E7C86"/><text x="${px(i)}" y="${H-7}" text-anchor="middle" font-size="8.5" fill="#8AA0AB" font-family="ui-monospace,monospace">W${i+1}</text>`});
    g+=`<text x="${px(s.length-1)+2}" y="${py(s[s.length-1])-8}" font-size="12" font-family="ui-monospace,monospace" fill="#0E7C86">${s[s.length-1]}</text>`;
    svg.innerHTML=g;
  }
}

function renderModelCard(){
  const m=DATA.model_card;
  $('modelcard').innerHTML=`
    <div class="row" data-tip="Mean absolute error of the P50 Expected Discharge Date on a 20 percent held-out test set."><span>Point accuracy (MAE, held-out)</span><span class="mv">${m.edd_mae_days} days</span></div>
    <div class="row" data-tip="Configured coverage level for the P10 to P90 band."><span>Interval coverage — target</span><span class="mv">${Math.round(m.conformal_target_coverage*100)}%</span></div>
    <div class="row" data-tip="Coverage measured on a verification split the model and the calibrator never touched."><span>Interval coverage — verified</span><span class="mv">${(m.conformal_verified_coverage*100).toFixed(1)}%</span></div>
    <div class="row" data-tip="Conformity correction learned on the calibration split; the amount by which the raw model band is widened to earn the guarantee."><span>Conformal correction</span><span class="mv">\u00B1${m.conformal_correction_days} days</span></div>
    <div class="row" data-tip="Discrimination of the 30-day readmission model, in line with published LACE and HOSPITAL score performance."><span>30-day readmission AUC</span><span class="mv">${m.readmission_auc}</span></div>
    <div class="row"><span>Training episodes</span><span class="mv">${m.n_training_episodes.toLocaleString()}</span></div>
    <div class="row" data-tip="Delay causes are classified by deterministic rules over structured HMS fields: same input, same answer, every time, with a full audit trail."><span>Delay classification</span><span class="mv">deterministic · 100%</span></div>
    <div class="guarantee">Coverage is <b>mathematically guaranteed</b> by conformalized quantile regression (distribution-free): the true LOS falls inside the displayed band at least ${Math.round(m.conformal_target_coverage*100)}% of the time, even under case-mix drift.</div>`;
}

/* ================= feed & toast ================= */
function pushFeed(t,id,cls,tag,txt,fresh){
  const div=document.createElement('div');
  div.className='feed-item'+(fresh?' fresh':'');
  div.innerHTML=`<span class="t">${t}</span><span class="who" data-id="${id}">${id}</span>
    <div><span class="tag ${cls}">${tag}</span><div style="margin-top:3px">${txt}</div></div>`;
  $('feed').prepend(div);
  while($('feed').children.length>70)$('feed').lastChild.remove();
}
function seedFeed(){
  alive().forEach(p=>{
    p.noteFlags.forEach(f=>pushFeed(fmtClock(T0),p.id,'nlp','NOTE · '+f.flag.replaceAll('_',' '),`\u201C${f.evidence}\u201D — nursing note (NLP)`));
    p.delay_reasons.forEach(r=>{
      let extra='';
      if(r==='AWAITING_INVESTIGATION'&&p.pending_test)extra=` · ${p.pending_test} pending ${p.ops.oldest_pending_result_hours.toFixed(0)}h`;
      if(r==='INCOMPLETE_DOCUMENTATION'&&p.doc_owner)extra=` · summary owner ${p.doc_owner}`;
      if(r==='TPA_APPROVAL_PENDING'&&p.insurer)extra=` · ${p.insurer}`;
      pushFeed(fmtClock(T0),p.id,p.escalation!=='NONE'?'esc':'delay',REASON_LABEL[r].toUpperCase(),
        `${Math.round(p.hours_past_edd)}h past predicted discharge${extra}`);
    });
  });
}
let toastTimer=null;
function toast(msg){const t=$('toast');t.textContent=msg;t.classList.add('show');
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove('show'),2600)}

/* ================= drawer ================= */
function ringSvg(v,color){const R=32,C=2*Math.PI*R;
  return `<svg width="86" height="86" viewBox="0 0 86 86"><circle cx="43" cy="43" r="${R}" fill="none" stroke="#EEF2F4" stroke-width="8"/><circle cx="43" cy="43" r="${R}" fill="none" stroke="${color}" stroke-width="8" stroke-dasharray="${C*v/100} ${C}" stroke-linecap="round" transform="rotate(-90 43 43)"/><text x="43" y="49" text-anchor="middle" font-size="19" font-family="ui-monospace,monospace" fill="#0F2430">${v}</text></svg>`}
let drawerId=null;
function openDrawer(id){
  const p=patients.get(id);if(!p||p.gone)return;
  drawerId=id;
  const c=COLORS[p.state];
  const rr=p.readmission_risk??.12,rrCol=rr>.35?'#C0362C':rr>.18?'#C77700':'#1F7A4D';
  const eddStr=new Date(p.admitTs+p.los_p50*24*3.6e6).toISOString().slice(0,16).replace('T',' ');
  const tpaEl=p.tpaWaitStart?Math.max((simNow-p.tpaWaitStart)/3.6e6,0):0;
  $('drawer').innerHTML=`
    <div class="drawer-head"><h3>${p.id}</h3>
      <span class="tag" style="background:${c}1a;color:${c}">${p.state==='on'?'ON TRACK':p.state==='delay'?'PAST EDD':'ESCALATED'}</span>
      ${p.threeDay?'<span class="tag esc" data-tip="Same delay persisting 72 hours: auto-escalated to unit head, cannot be silenced at ward level.">3-DAY RULE</span>':''}
      <button class="close" onclick="closeDrawer()" aria-label="Close">\u2715</button></div>
    <div class="dsec"><h4>Profile</h4><div class="meta">
      <div><b>Ward</b><br><span>${p.ward}</span></div><div><b>Specialty</b><br><span>${p.specialty}</span></div>
      <div><b>Diagnosis group</b><br><span>${p.diagnosis}</span></div><div><b>Payer</b><br><span>${p.payer}${p.insurer?' · '+p.insurer:''}</span></div>
      <div><b>Age / comorbidities</b><br><span>${p.age} / ${p.comorbidities}</span></div>
      <div><b>Hours in</b><br><span>${hoursIn(p).toFixed(1)}h</span></div></div></div>
    <div class="dsec"><h4>Expected discharge — calibrated band <span class="info" data-tip="P50 is the Expected Discharge Date. The band P10 to P90 is conformally calibrated: the true stay lands inside it at least 90 percent of the time, guaranteed. The dark dot is this patient's live position in their stay.">i</span></h4>
      <div style="font-family:var(--mono);font-size:15px">${eddStr}</div>
      <div style="font-size:11.5px;color:var(--ink-soft);margin:4px 0 9px">P10 ${p.los_p10}d · <b style="color:var(--ink)">P50 ${p.los_p50}d</b> · P90 ${p.los_p90}d</div>
      <svg width="100%" height="32" viewBox="0 0 460 32">
        <line x1="20" y1="16" x2="440" y2="16" stroke="#DCE4E9" stroke-width="2"/>
        <line x1="${20+p.los_p10/(p.los_p90*1.15)*420}" y1="16" x2="${20+p.los_p90/(p.los_p90*1.15)*420}" y2="16" stroke="${c}" stroke-opacity=".3" stroke-width="12" stroke-linecap="round"/>
        <circle cx="${20+p.los_p50/(p.los_p90*1.15)*420}" cy="16" r="7" fill="${c}"/>
        <circle cx="${20+Math.min(hoursIn(p)/24,p.los_p90*1.15)/(p.los_p90*1.15)*420}" cy="16" r="4" fill="#0F2430"/>
      </svg></div>
    <div class="dsec"><h4>Readiness &amp; probabilities — live <span class="info" data-tip="Composite of five sub-scores: stay progress vs prediction (35%), investigation completion (25%), procedure completion (20%), documentation (10%), billing clearance (10%). Above 75 the family is proactively notified and the ward can pre-allocate the bed.">i</span></h4>
      <div class="readring">${ringSvg(p.readiness,c)}
        <div class="rr-label">P(discharge \u2264 24h)<span class="big">${Math.round(p.p24*100)}%</span></div>
        <div class="rr-label">P(discharge \u2264 48h)<span class="big">${Math.round(p.p48*100)}%</span></div></div>
      ${p.readiness>=75?'<div style="font-size:11.5px;color:var(--green);margin-top:7px">Above 75: family notified, bed pre-allocation window open.</div>':''}</div>
    <div class="dsec"><h4>Active signals — attributed</h4>
      ${p.delay_reasons.length?p.delay_reasons.map(r=>{
        let detail='';
        if(r==='AWAITING_INVESTIGATION')detail=`<span class="evidence">${p.pending_test||'test'} · pending ${p.ops.oldest_pending_result_hours.toFixed(0)}h (threshold 4h)</span>`;
        if(r==='INCOMPLETE_DOCUMENTATION')detail=`<span class="evidence">summary owner: ${p.doc_owner||'treating doctor'}</span>`;
        if(r==='TPA_APPROVAL_PENDING')detail=`<span class="evidence">${p.insurer||'insurer'} · waiting ${tpaEl.toFixed(1)}h vs ${p.insurer_avg_tat_h||'?'}h average</span>`;
        return `<div class="dr-flag"><span class="tag ${r.includes('UNCLASS')?'esc':'delay'}">${REASON_LABEL[r].toUpperCase()}</span>${detail}</div>`}).join('')
      :'<div style="font-size:12.5px;color:var(--green)">No delay signals.</div>'}
      ${(p.noteFlags||[]).map(f=>`<div class="dr-flag"><span class="tag nlp">${f.flag.replaceAll('_',' ')}</span><span class="evidence">\u201C${f.evidence}\u201D — nursing note</span></div>`).join('')}
      ${p.payer==='TPA'&&p.tpaWaitStart&&!p.ops.tpa_approval_received?`
        <div class="tatclock" data-tip="Live TAT clock for this insurer. Black marker is ${p.insurer}'s historical average approval time.">
          <div class="lbl"><span>TPA clock · ${p.insurer}</span><span>${tpaEl.toFixed(1)}h / avg ${p.insurer_avg_tat_h}h</span></div>
          <div class="tatbar"><div class="el" style="width:${Math.min(tpaEl/((p.insurer_avg_tat_h||8)*1.6)*100,100)}%"></div><div class="bench" style="left:${1/1.6*100}%"></div></div></div>`:''}
      ${p.escalation!=='NONE'?`<div class="dr-flag"><span class="tag esc">ESCALATED · ${p.escalation}</span></div>
        <div class="escpath">${CHANNELS.map(([th,ch],i)=>`<span class="ch ${CHANNELS.findIndex(x=>x[1]===p.channel)>=i?'hit':''}">${ch}</span>${i<2?'<span class="arr">\u2192</span>':''}`).join('')}</div>`:''}
      ${p.delay_reasons.includes('UNCLASSIFIED_TO_DISCHARGE_EXECUTIVE')?`
        <div style="font-size:11.5px;color:var(--ink-soft);margin-top:8px">One-tap confirmation (Discharge Executive):</div>
        <div class="bypass">
          <button onclick="bypass('${p.id}','Family not ready')" data-tip="Records the human-confirmed cause in one tap and stops further auto-escalation for this episode.">Family not ready</button>
          <button onclick="bypass('${p.id}','Clinically not stable')">Clinically not stable</button>
          <button onclick="bypass('${p.id}','Social placement pending')">Social placement</button>
        </div>`:''}
      ${p.bypass?`<div class="dr-flag"><span class="tag ok">CONFIRMED · ${p.bypass.toUpperCase()}</span><span class="evidence">one-tap by Discharge Executive</span></div>`:''}</div>
    <div class="dsec"><h4>Family communications <span class="info" data-tip="WhatsApp milestone messages to the registered family contact: proactive expected-time message when readiness crosses 75, arrival nudge 45 minutes before completion, and the digital discharge kit on settlement.">i</span></h4>
      <div class="comms">${p.comms.length?p.comms.map(c=>`<div class="c-item"><span class="ct">${c.t}</span><span class="tag wa">WA</span><span>${c.txt}</span></div>`).join(''):'<span style="color:var(--ink-faint);font-size:12px">No messages yet. First milestone sends when readiness crosses 75.</span>'}</div></div>
    <div class="dsec"><h4>Safety counterweight <span class="info" data-tip="Discharge speed must never compromise safety. High readmission risk triggers a follow-up protocol at discharge, not a hold.">i</span></h4>
      <div style="font-size:12.5px">30-day readmission risk: <b style="font-family:var(--mono);color:${rrCol}">${Math.round(rr*100)}%</b>
      ${rr>.35?' — high: verify discharge plan, schedule 72h tele-follow-up.':rr>.18?' — moderate: confirm follow-up appointment at discharge.':' — low.'}</div></div>
    <div class="dsec"><h4>Financial impact — live</h4>
      <div style="font-size:12.5px">Bed-day value at risk: <b style="font-family:var(--mono)">${fmtINR(p.revenue)}</b> <span style="color:var(--ink-soft)">(ARPOB \u20B965,572/day)</span></div></div>`;
  $('drawer').classList.add('open');$('overlay').classList.add('show');
  drawKM(`${p.specialty}|${['TPA','CASH'].includes(p.payer)?p.payer:'CASH'}`);
}
function closeDrawer(){drawerId=null;$('drawer').classList.remove('open');$('overlay').classList.remove('show')}
function bypass(id,reason){const p=patients.get(id);if(!p)return;p.bypass=reason;
  pushFeed(fmtClock(simNow),id,'ok','EXEC CONFIRMED · '+reason.toUpperCase(),'One-tap confirmation recorded; auto-escalation paused for this episode',true);
  evaluate(p);openDrawer(id);renderAll()}

function drawKM(key){
  const c=DATA.curves[key];if(!c)return;
  $('curvelabel').textContent=`${c.cohort} · n=${c.n} · median ${c.median_los}d`;
  const svg=$('kmcurve'),W=420,H=168,pl=38,pb=24,pt=12,pr=12;
  svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
  const days=Object.keys(c.prob_discharged_by_day).map(Number);
  const px=d=>pl+(d-1)/(days.length-1)*(W-pl-pr),py=p=>H-pb-p*(H-pb-pt);
  let g='';[0,.5,1].forEach(p=>{g+=`<line x1="${pl}" y1="${py(p)}" x2="${W-pr}" y2="${py(p)}" stroke="#EEF2F4"/><text x="${pl-6}" y="${py(p)+3}" text-anchor="end" font-size="9" fill="#8AA0AB" font-family="ui-monospace,monospace">${p*100}%</text>`});
  let path='';days.forEach((d,i)=>{const X=px(d),Y=py(c.prob_discharged_by_day[d]);path+=(i?`L${X},${Y}`:`M${X},${Y}`);
    if(d%2===1)g+=`<text x="${X}" y="${H-8}" text-anchor="middle" font-size="9" fill="#8AA0AB" font-family="ui-monospace,monospace">d${d}</text>`});
  g+=`<path d="${path}" fill="none" stroke="#0E7C86" stroke-width="2.5"/>`;
  days.forEach(d=>{g+=`<circle cx="${px(d)}" cy="${py(c.prob_discharged_by_day[d])}" r="2.6" fill="#0E7C86"/>`});
  svg.innerHTML=g;
}

/* ================= IT sync monitor ================= */
function renderSync(){
  const ageMin=Math.round((simNow-lastEventAt)/6e4);
  $('sync-n').textContent=eventsProcessed;
  $('sync-age').textContent=ageMin+'m';
  const dot=$('syncbox').querySelector('span');
  dot.className=ageMin>30?'bad':'ok';
}

/* ================= main loop ================= */
function renderAll(){renderKPIs();renderBoard();renderDelayChart();renderEscPanel();renderWardCards();renderWards();renderPayer();renderSync()}
function step(simMinutes){
  let remaining=simMinutes;
  do{
    const chunk=Math.min(remaining,30);
    const target=simNow+chunk*6e4;
    agePending(chunk/60);
    while(schedule.length&&schedule[0].t<=target){const ev=schedule.shift();simNow=ev.t;fireEvent(ev)}
    simNow=target;
    alive().forEach(p=>{evaluate(p);checkFamily(p)});
    maybeDischarge();
    remaining-=chunk;
  }while(remaining>0);
  $('clock').textContent=fmtClock(simNow);
  $('clockdate').textContent=new Date(simNow).toDateString();
  renderAll();
  if(drawerId)openDrawer(drawerId);
}
function tickLoop(){if(!paused&&mode==='embed')step(speed);setTimeout(tickLoop,1000)}

/* ================= connection manager ================= */
function setMode(m){mode=m;const b=$('modebadge');
  if(m==='live'){b.className='mode-badge live';b.innerHTML='<span class="live-dot"></span>LIVE · FLOWIQ API'}
  else{b.className='mode-badge embed';b.innerHTML='<span class="live-dot"></span>LIVE · EMBEDDED ENGINE'}}
function connect(){
  let settled=false;
  const to=setTimeout(()=>{if(!settled){settled=true;setMode('embed')}},1500);
  try{fetch(API_BASE+'/health',{signal:AbortSignal.timeout?AbortSignal.timeout(1200):undefined})
    .then(r=>r.ok?r.json():Promise.reject()).then(()=>{if(settled)return;settled=true;clearTimeout(to);
      try{const es=new EventSource(API_BASE+'/v2/stream');
        es.onmessage=e=>{const s=JSON.parse(e.data);applyServerState(s)};
        es.onerror=()=>{es.close();setMode('embed')};setMode('live')}catch(_){setMode('embed')}})
    .catch(()=>{if(!settled){settled=true;clearTimeout(to);setMode('embed')}});
  }catch(_){if(!settled){settled=true;clearTimeout(to);setMode('embed')}}
}
function applyServerState(s){if(!s||!s.patients)return;
  simNow=new Date(s.as_of.replace(' ','T')).getTime();
  s.patients.forEach(sp=>{const p=patients.get(sp.id);if(p)Object.assign(p,sp,{ops:sp.ops||p.ops})});
  alive().forEach(evaluate);
  $('clock').textContent=fmtClock(simNow);renderAll()}

/* ================= tooltip system ================= */
const tipEl=()=> $('tip');
function showTip(html,x,y){const t=tipEl();t.innerHTML=html;t.classList.add('show');
  const r=t.getBoundingClientRect();
  let L=x+14,T=y+14;
  if(L+r.width>window.innerWidth-8)L=x-r.width-12;
  if(T+r.height>window.innerHeight-8)T=y-r.height-12;
  t.style.left=Math.max(L,6)+'px';t.style.top=Math.max(T,6)+'px'}
function hideTip(){tipEl().classList.remove('show')}
document.addEventListener('mousemove',e=>{
  const chip=e.target.closest&&e.target.closest('.chipg');
  if(chip){const p=patients.get(chip.dataset.tipid);if(p&&!p.gone){showTip(chipTip(p),e.clientX,e.clientY);return}}
  const el=e.target.closest&&e.target.closest('[data-tip]');
  if(el){showTip(el.dataset.tip,e.clientX,e.clientY)}else hideTip();
});
document.addEventListener('scroll',hideTip,true);

/* ================= wiring ================= */
document.querySelectorAll('.tab').forEach(t=>t.addEventListener('click',()=>{
  document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('active',x===t));
  document.querySelectorAll('.view').forEach(v=>v.classList.toggle('active',v.id===t.dataset.view));
}));
document.querySelectorAll('.ctl[data-speed]').forEach(b=>b.addEventListener('click',()=>{
  speed=+b.dataset.speed;paused=false;$('btn-pause').textContent='Pause';
  document.querySelectorAll('.ctl[data-speed]').forEach(x=>x.classList.toggle('active',x===b))}));
$('btn-pause').addEventListener('click',()=>{paused=!paused;$('btn-pause').textContent=paused?'Play':'Pause'});
document.addEventListener('click',e=>{
  const chip=e.target.closest&&e.target.closest('.chipg');if(chip){openDrawer(chip.dataset.id);return}
  const who=e.target.closest&&e.target.closest('.who');if(who)openDrawer(who.dataset.id)});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape')closeDrawer();
  if(e.key==='Enter'){const t=e.target.closest&&e.target.closest('.chipg');if(t)openDrawer(t.dataset.id)}
  if(e.key===' '&&e.target===document.body){e.preventDefault();$('btn-pause').click()}});
$('overlay').addEventListener('click',closeDrawer);

/* ================= boot ================= */
initPatients();
alive().forEach(evaluate);
renderModelCard();renderOPD();renderReports();
seedFeed();
step(0);
drawKM(Object.keys(DATA.curves).find(k=>k.includes('TPA'))||Object.keys(DATA.curves)[0]);
connect();tickLoop();

window.FlowSim={step,patients,schedule,get simNow(){return simNow},get discharged(){return dischargedCount},openDrawer,closeDrawer,bypass};
