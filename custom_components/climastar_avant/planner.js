const esc = value => String(value ?? "—").replace(/[&<>"']/g, c =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[c]);
const choices = {both:"Both off", first_off:"Person 1 off", second_off:"Person 2 off",
  away:"Away today", trip:"Trip", calendar:"Resume calendar"};
const temp = n => Number.isFinite(n) ? n + "°" : "—";

class ClimastarPlanner extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
    this.shadowRoot.addEventListener("click", e => {
      const button = e.target.closest("button");
      if (button && !this.busy) this.act(button.dataset);
    });
    this.shadowRoot.addEventListener("input", e => { this.until = e.target.value; });
    this.shadowRoot.addEventListener("change", e => {
      if (e.target.tagName === "SELECT") this.minutes = Number(e.target.value);
    });
  }
  setConfig(config) {
    this.cfg = config;
    this.labels = {...choices, both: config.second === false ? "Day off" : "Both off",
      first_off: (config.first || "Person 1")+" off",
      second_off: (config.second || "Person 2")+" off"};
  }
  set hass(hass) {
    this.h = hass;
    const plan = hass.states[this.cfg.entity];
    const rooms = Object.values(plan?.attributes.rooms || {}).flat();
    const refs = [plan, hass.states[this.cfg.automation], ...rooms.map(id => hass.states[id])];
    if (!this.refs || refs.some((v,i) => v !== this.refs[i])) {
      this.refs = refs;
      this.render();
    }
  }
  connectedCallback() {
    this.timer = setInterval(() => this.render(), 60000);
  }
  disconnectedCallback() { clearInterval(this.timer); }
  async act({choice, boost, cancel, open}) {
    if (open) { this.trip = !this.trip; this.render(); return; }
    let service = "choose_plan", data = {choice}, id = this.cfg.entity;
    if (choice === "trip") {
      const input = this.shadowRoot.querySelector("input");
      if (!input.reportValidity()) return;
      data.until = input.value.replace("T"," ") + ":00";
    }
    if (boost || cancel) {
      id = boost || cancel;
      service = boost ? "boost" : "cancel_boost";
      data = boost ? {minutes:this.minutes || 60} : {};
    }
    this.busy = true;
    this.message = "";
    this.render();
    try {
      await this.h.callService("climastar_avant",service,data,{entity_id:id});
      this.trip = false;
      this.message = "Request sent. Check the room targets below.";
    } catch (e) { this.message = e.message || "Request failed"; }
    finally { this.busy = false; this.render(); }
  }
  room(id, role, a, stale) {
    const s = this.h.states[id], x = s?.attributes || {};
    const unavailable = !s || ["unavailable","unknown"].includes(s.state);
    const reason = unavailable ? "Unavailable" : x.boost_until ? "Comfort boost" :
      s.state === "off" ? "Off" : x.native_mode === "manual" && !x.temporary_target_until ? "Manual hold" :
      stale ? "Plan unconfirmed" : role === "Week" ?
      (a.rooms.office.includes(id) && Object.values(a.people).includes("Home")
        ? "Working at home · Weekly schedule" : "Weekly schedule") :
      role === "Eco" ? (a.away_end ? "Away · Eco" : "Nobody working here · Eco") :
      role === "Comfort" ? "Day off · Extra Comfort" : role.toUpperCase()+" schedule";
    const heat = x.hvac_action === "heating";
    const button = x.boost_until ? "cancel" : "boost";
    return `<div class="room"><div><strong>${esc(this.cfg.names?.[id] || x.friendly_name || id)}</strong>
      <small>${esc(reason)}${x.locked ? " · Locked" : ""}</small></div>
      <div>${temp(x.current_temperature)} → ${temp(x.temperature)}
      <small class="${heat?"hot":""}">${heat?"● Heating":esc(x.hvac_action || s?.state)}</small></div>
      <button data-${button}="${esc(id)}" ${unavailable?"disabled":""}>${x.boost_until?"End boost":"Boost"}</button></div>`;
  }
  render() {
    if (!this.h) return;
    const root = this.shadowRoot;
    if (!this.busy && root.activeElement?.tagName === "INPUT") return;
    const s = this.h.states[this.cfg.entity], a = s?.attributes || {};
    const timezone = this.h.config.time_zone;
    const format = d => new Date(d).toLocaleString("en-GB",{timeZone:timezone,day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"});
    const disabled = !s || ["unknown","unavailable"].includes(s.state) ||
      this.h.states[this.cfg.automation]?.state !== "on";
    const stale = disabled || !a.updated || Date.now()-Date.parse(a.updated)>900000 || a.pending;
    const people = Object.entries(a.people || {}).map(([key,v]) =>
      esc(this.cfg[key] || (key==="first"?"Person 1":"Person 2"))+" · "+esc(v)).join(" &nbsp; / &nbsp; ");
    const buttons = Object.keys(choices).filter(k => this.cfg.second!==false || !k.endsWith("_off"));
    const rooms = Object.entries(a.rooms || {}).flatMap(([key,ids]) =>
      ids.map(id=>this.room(id,a.roles[key],a,stale))).join("");
    root.innerHTML = `<style>
      :host{display:block;color:var(--primary-text-color);font:15px/1.45 var(--paper-font-body1_-_font-family,system-ui)}
      article{max-width:980px;margin:auto;padding:16px}
      header,section{background:var(--ha-card-background,var(--card-background-color));border-radius:18px;padding:20px;margin-bottom:14px}
      header{background:linear-gradient(115deg,#113c42,#22695f);color:#fff}
      h1{font-size:30px;margin:6px 0;font-weight:600} h2{font-size:18px;margin:0}
      small{display:block;color:var(--secondary-text-color);font-size:13px}header small{color:#cef2e5}
      .bar,.row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
      .row{justify-content:flex-start;margin:12px 0}a{color:inherit}
      button,select,input{font:inherit;font-size:14px;color:inherit;background:var(--secondary-background-color);border:1px solid #8885;border-radius:12px;min-height:44px;padding:6px 12px;cursor:pointer;max-width:100%;box-sizing:border-box}
      button:hover,button.active{background:#166a60;color:white}button:disabled{opacity:.45}
      .room{display:grid;grid-template-columns:1fr auto auto;gap:16px;align-items:center;padding:15px 0;border-bottom:1px solid #8883}
      .room div{overflow-wrap:anywhere}.hot{color:#e68632} .day{display:grid;grid-template-columns:80px 1fr;gap:8px;padding:10px 0;border-bottom:1px solid #8883}
      .day span{font-variant-numeric:tabular-nums}.day:last-child{border:0}
      @media(max-width:520px){article{padding:6px}section,header{padding:14px}.room{gap:7px;font-size:14px}button{padding:5px 9px}.day{grid-template-columns:58px 1fr}}
    </style><article><header><div class="bar"><small>HEATING PLANNER</small>
    ${this.cfg.edit && this.h.user?.is_admin ? '<a href="/config/automation/edit/'+encodeURIComponent(this.cfg.edit)+'">Edit rules</a>':""}</div>
    <h1>${disabled?"Planner unavailable":a.pending?"Updating…":stale?"Check calendar":esc(s.state)}</h1>
    ${people}<small>${a.updated?"Last check "+format(a.updated):"Waiting for the first calendar check"}
    ${a.override?" · "+esc(this.labels[a.override.choice])+" until "+format(a.override.end*1000):" · Calendar"}</small></header>
    <section><h2>Change today's plan</h2><div class="row">${buttons.map(k=>
      `<button data-${k==="trip"?"open":"choice"}="${k}" class="${a.override?.choice===k?"active":""}" ${disabled?"disabled":""}>${esc(this.labels[k])}</button>`).join("")}</div>
    ${this.trip?`<label>Resume at · ${esc(timezone)}<div class="row"><input type="datetime-local" required value="${esc(this.until||"")}"><button data-choice="trip" ${disabled?"disabled":""}>Start trip</button></div></label>`:""}
    <small>Changes expire at midnight except trips. Resume clears the dashboard choice. Calendar absences still apply. Days off extend Comfort on workdays only.</small>
    <div role="status">${esc(this.message || "")}</div></section>
    <section><div class="bar"><h2>Rooms</h2><label>Boost <select>${[30,60,120].map(m=>`<option value="${m}" ${m===(this.minutes||60)?"selected":""}>${m} min</option>`).join("")}</select></label></div>
    <small>Current → target · Reasons show the plan. Actual heat depends on the heater.</small>${rooms}</section>
    <section><h2>Next seven days</h2><small>${stale?"Last known plan · ":""}Local time · ${esc(this.cfg.first || "Person 1")}${this.cfg.second===false?"":" / "+esc(this.cfg.second || "Person 2")} · Home means working at home</small>
    ${(a.forecast || []).map(([day,changes])=>`<div class="day"><strong>${esc(day)}</strong><div>${changes.map(([at,label])=>`<span>${esc(at)} &nbsp; ${esc(label)}</span>`).join("<br>")}</div></div>`).join("")}
    </section></article>`;
    if (this.busy) root.querySelectorAll("button").forEach(b=>b.disabled=true);
  }
}
if (!customElements.get("climastar-planner")) customElements.define("climastar-planner", ClimastarPlanner);
