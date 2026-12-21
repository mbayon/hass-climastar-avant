// Home Assistant history/history_during_period uses epoch seconds and compressed states.
const number = v => v == null || v === "" || !Number.isFinite(+v) ? null : +v;
const fmt = (v, n=1) => v == null ? "—" : v.toFixed(n);
const duration = s => s == null ? "—" : Math.floor(Math.round(s/60)/60)+"h "+Math.round(s/60)%60+"m";

function localDay(zone, offset=0, now=new Date()) {
  const format = new Intl.DateTimeFormat("sv-SE", {timeZone: zone, year:"numeric",
    month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit", hourCycle:"h23"});
  const date = format.format(now).slice(0,10);
  function midnight(days) {
    const wall = Date.parse(date+"T00:00Z")+days*86400000;
    let guess = wall;
    for(let i=0;i<3;i++)
      guess += wall-Date.parse(format.format(new Date(guess)).replace(" ","T")+"Z");
    return guess/1000;
  }
  const start = midnight(offset), end = midnight(offset+1);
  return {start, end, stop: Math.min(now.valueOf()/1000,end), zone};
}

function measure(day, climate=[], energy=[], prices=[]) {
  const {start, end, stop} = day;
  let kwh=0, cost=0, previous=null, priced=true, baseline=false, reset=false;
  let heat=0, known=0, below=0, comfort=0, deficit=0, last=null;
  const spans=[];
  for (let i=0;i<climate.length;i++){
    const row=climate[i], a=row.a || {};
    const from=Math.max(start,row.lu), to=Math.min(stop,climate[i+1]?.lu ?? stop);
    if(from>=to) continue;
    const temp=number(a.current_temperature), target=number(a.temperature);
    last=null;
    if(["unknown","unavailable"].includes(row.s) || temp==null || target==null) continue;
    const secs=to-from, heating=a.hvac_action==="heating";
    const isComfort=target===number(a.program_temperatures?.[2]) && a.program_units==="C";
    if(heating) heat+=secs;
    if(a.hvac_action) known+=secs;
    if(isComfort){
      comfort+=secs;
      deficit+=Math.max(0,target-temp)*secs;
      if(temp<target-0.5) below+=secs;
    }
    last={temp,target,heating};
    spans.push({...last,from,to});
  }
  let p=0, price=null;
  for(const row of energy){
    if(row.lu>=end || row.lu>stop) break;
    const value=number(row.s);
    if(value==null) continue;
    if(row.lu<=start) baseline=true;
    if(previous!=null && row.lu>start){
      const delta=value-previous;
      if(delta<0) reset=true;
      if(delta>0){
        kwh+=delta;
        // The vendor reports the preceding interval on its hourly refresh.
        const at=Math.max(start,row.lu-1800);
        while(p<prices.length && prices[p].lu<=at) {
          const item=prices[p++];
          price=item.a?.unit_of_measurement==="€/kWh" ? number(item.s) : null;
        }
        if(price==null) priced=false;
        else cost+=price*delta;
      }
    }
    previous=value;
  }
  const valid=baseline && !reset && number(energy.at(-1)?.s)!=null;
  return {spans,last,kwh:valid?kwh:null,cost:valid&&priced?cost:null,
    heat:known?heat:null, coverage:known/Math.max(1,stop-start),
    below:comfort?below:null, deficit:comfort?deficit/comfort:null};
}

function plot(day, spans) {
  const x=t=>(43+(t-day.start)*552/(day.end-day.start)).toFixed(2);
  const values=spans.flatMap(s=>[s.temp,s.target]);
  const low=Math.floor(Math.min(16,...values)/2)*2;
  const high=Math.ceil(Math.max(24,...values)/2)*2;
  const y=t=>(109-(t-low)*96/(high-low)).toFixed(2);
  const parts=['<svg viewBox="0 0 600 140" role="img" aria-label="Room temperature, target and heating intervals">'];
  for(const t of [low,(low+high)/2,high])
    parts.push(`<path d="M43 ${y(t)}H600" stroke="currentColor" opacity=".13"/><text x="1" y="${+y(t)+5}">${t}°</text>`);
  let actual="", target="", prev;
  for(const r of spans){
    const from=x(r.from), to=x(r.to);
    if(r.heating) parts.push(`<path d="M${from} 121H${to}" stroke="#e89642" stroke-width="5"/>`);
    const join=prev?.to===r.from?"L":"M";
    actual+=join+from+" "+y(r.temp)+"H"+to;
    target+=join+from+" "+y(r.target)+"H"+to;
    prev=r;
  }
  parts.push(`<path d="${target}" stroke="#a78bda" stroke-dasharray="6 4" stroke-width="2.5" fill="none"/><path d="${actual}" stroke="#16aa9d" stroke-width="3" fill="none"/>`);
  for(let t=day.start;t<day.end;t+=3600) {
    const h=new Intl.DateTimeFormat("en-GB",{timeZone:day.zone,hour:"2-digit",hourCycle:"h23"}).format(new Date(t*1000));
    if(+h%6===0) parts.push(`<text x="${x(t)}" y="139">${h}:00</text>`);
  }
  return parts.join("")+"</svg>";
}

class HeatingAnalytics extends HTMLElement {
  constructor(){
    super();
    this.attachShadow({mode:"open"});
    this.offset=0;
    this.serial=0;
  }
  setConfig(config){
    if(!config.rooms?.length || !config.price) throw Error("Set rooms and price");
    this.cfg=config;
    if(this.ha && this.isConnected) this.load();
  }
  set hass(value){
    this.ha=value;
    if(!this.serial && this.isConnected && this.cfg) this.load();
  }
  connectedCallback(){
    if(this.ha && this.cfg) this.load();
    this.timer=setInterval(()=>{if(!this.offset && this.ha && !document.hidden) this.load()},300000);
  }
  disconnectedCallback(){ clearInterval(this.timer); this.serial++; }
  async load(){
    const seq=++this.serial, {rooms,price}=this.cfg;
    const day=localDay(this.ha.config.time_zone,this.offset);
    if(!this.shadowRoot.children.length) this.shadowRoot.textContent="Loading heating history…";
    try{
      const data=await this.ha.callWS({type:"history/history_during_period",
        start_time:new Date(day.start*1000).toISOString(),end_time:new Date(day.stop*1000).toISOString(),
        entity_ids:[price,...rooms.flatMap(r=>[r.climate,r.energy])],
        significant_changes_only:false,include_start_time_state:true,minimal_response:false,no_attributes:false});
      if(seq!==this.serial) return;
      this.draw(day,rooms.map(r=>measure(day,data[r.climate],data[r.energy],data[price])));
    }catch(error){
      if(seq!==this.serial) return;
      this.shadowRoot.textContent="Heating history unavailable. ";
      const retry=document.createElement("button");
      retry.textContent="Retry";
      retry.onclick=()=>this.load();
      this.shadowRoot.append(retry);
    }
  }
  draw(day,results){
    const root=this.shadowRoot;
    const sum=k=>results.every(r=>r[k]!=null)?results.reduce((n,r)=>n+r[k],0):null;
    const title=new Intl.DateTimeFormat(undefined,{timeZone:day.zone,weekday:"short",day:"numeric",month:"short"}).format(day.start*1000);
    root.innerHTML=`<style>
      :host{display:block;color:var(--primary-text-color);font-variant-numeric:tabular-nums}
      ha-card{display:block;padding:18px;border-radius:18px;background:var(--card-background-color)}
      header,nav,.metrics,.totals{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
      .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,395px),1fr));gap:12px;margin:12px 0}
      button{cursor:pointer;color:inherit;font:inherit;border:0;border-radius:10px;padding:8px 13px;background:var(--secondary-background-color)}
      button:disabled{opacity:.4;cursor:default}
      h2,h3{margin:0;font-weight:600}h2{font-size:22px}h3{font-size:18px}
      .totals{margin:18px 0;justify-content:start;gap:6px 26px;font-size:23px}
      .metrics{margin-top:14px;align-items:start;gap:10px}
      .metrics div{font-weight:550;font-size:16px}
      @media(max-width:500px){.metrics{display:grid;grid-template-columns:repeat(3,1fr)}.totals{font-size:19px;gap:8px 16px}}
      small,footer{display:block;color:var(--secondary-text-color);font-size:13px;font-weight:400;line-height:1.55}
      svg{display:block;width:100%;margin:12px 0 4px;color:var(--secondary-text-color)}text{fill:currentColor;font:18px sans-serif}
      .temp{font-size:21px;font-weight:600}.note{margin-top:10px}
      .hot{color:#d27d24}.key{display:inline-block;width:17px;border-top:3px solid;margin:0 6px 3px 12px}
      .key:first-child{margin-left:0}.warn{color:var(--warning-color,#bf720a)}
    </style>
    <ha-card><header><h2>Heating analytics</h2><nav>
      <button id="prev" aria-label="Previous day">‹</button><strong id="date"></strong>
      <button id="next" aria-label="Next day">›</button><button id="today">Today</button>
    </nav></header>
    <div class="totals"><div><small>Recorded energy</small>${fmt(sum("kwh"),2)} kWh</div>
    <div><small>Estimated cost</small>€${fmt(sum("cost"),2)}</div>
    <div><small>Heater hours</small>${duration(sum("heat"))}</div></div>
    <small><i class="key" style="border-color:#16aa9d"></i>Room<i class="key" style="border-color:#a78bda;border-top-style:dashed"></i>Target<i class="key" style="border-color:#e89642"></i>Heating</small></ha-card>
    <div class="grid"></div>
    <footer>Times use the home time zone. Temperature is the last reading for the selected day. Heating time counts reported heating intervals across devices. Shortfall is the mean positive gap during Comfort. Below goal counts time more than 0.5 °C under Comfort. A dash means insufficient data or no Comfort period. Cost uses PVPC near the midpoint of the hour preceding each recorded energy increase. Updates can cross midnight.</footer>`;
    const q=s=>root.querySelector(s);
    q("#date").textContent=title;
    q("#prev").disabled=this.offset<=-6;
    q("#next").disabled=q("#today").disabled=!this.offset;
    for(const [id,n] of [["prev",-1],["next",1],["today",0]])
      q("#"+id).onclick=()=>{this.offset=n?Math.min(0,Math.max(-6,this.offset+n)):0;this.load()};
    results.forEach((r,i)=>{
      const card=document.createElement("ha-card");
      card.innerHTML=`<header><div><h3></h3><small class="${r.last?.heating?"hot":""}">${!r.last?"No reading":r.last.heating?"Heating":"Idle"}</small></div>
        <div class="temp">${fmt(r.last?.temp)} °C<small>Target ${fmt(r.last?.target)} °C</small></div></header>
        ${plot(day,r.spans)}
        <div class="metrics"><div><small>Energy</small>${fmt(r.kwh,2)} kWh</div>
        <div><small>Est. cost</small>€${fmt(r.cost,2)}</div><div><small>Heating</small>${duration(r.heat)}</div>
        <div><small>Below goal</small>${duration(r.below)}</div><div><small>Shortfall</small>${fmt(r.deficit)} °C</div></div>
        ${r.coverage<.99?'<small class="note warn">Partial history · '+Math.round(r.coverage*100)+'% coverage</small>':""}`;
      card.querySelector("h3").textContent=this.cfg.rooms[i].name;
      q(".grid").append(card);
    });
  }
}
if(!customElements.get("climastar-analytics"))
  customElements.define("climastar-analytics",HeatingAnalytics);
