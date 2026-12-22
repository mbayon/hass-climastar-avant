const esc = value => String(value ?? "—").replace(/[&<>"']/g, c =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[c]);
const choices = {both:"Home holidays · Everyone", first_off:"Person 1 · Home holidays", second_off:"Person 2 · Home holidays",
  first_away:"Person 1 · Away", second_away:"Person 2 · Away", away:"Everyone away", calendar:"Resume calendar"};
// A blueprint reload can briefly leave the previous sensor snapshot visible.
const personLabel = value => ({Off:"Home holidays", Holiday:"Home holidays",
  Home:"Home working", Working:"Home working", Office:"Away"})[value] || value;
function planLabel(value) {
  const [name, people] = String(value).split(" · ");
  if (people) return people.split(" / ").map(personLabel).join(" / ");
  return ({"Everyone off":"Home holidays","One off":"One on holiday",
    "Holiday at home":"Home holidays","Working at home":"Home working",
    "Working + holiday":"Home working + home holidays"})[name] || name;
}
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
    this.labels = {...choices, trip:"Everyone away"};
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
  async act({choice, boost, cancel, pause, resume, open}) {
    if (open) { this.trip = !this.trip; this.render(); return; }
    let service = "choose_plan", data = {choice}, id = this.cfg.entity;
    if (choice === "away" && this.trip && this.until) {
      const input = this.shadowRoot.querySelector("input");
      if (!input.reportValidity()) return;
      data.until = input.value.replace("T"," ") + ":00";
    }
    if (boost || cancel || pause || resume) {
      id = boost || cancel || pause || resume;
      service = pause ? "pause_heating" : resume ? "resume_heating" : boost ? "boost" : "cancel_boost";
      data = boost || pause ? {minutes:this.minutes || 60} : {};
    }
    this.busy = true;
    this.message = "";
    this.render();
    try {
      await this.h.callService("climastar_avant",service,data,{entity_id:id});
      this.trip = false;
      this.until = "";
      this.message = "Request sent. Check the room targets below.";
    } catch (e) { this.message = e.message || "Request failed"; }
    finally { this.busy = false; this.render(); }
  }
  room(id, role, a, stale) {
    const s = this.h.states[id], x = s?.attributes || {};
    const unavailable = !s || ["unavailable","unknown"].includes(s.state);
    const controller = s?.state === "auto" ? "Auto" :
      s?.state === "heat" ? (x.temporary_target_active ? "Calendar" : "Manual") : null;
    const reason = unavailable ? "Unavailable" :
      x.pause_until ? "Paused at " + temp(x.pause_target) + " until " +
        new Date(x.pause_until).toLocaleTimeString([], {timeZone:this.h.config.time_zone,hour:"2-digit",minute:"2-digit"}) :
      x.boost_until ? "Comfort boost" :
      x.temporary_target_monitoring && s.state === "auto" ? "Calendar · Monitoring Auto" :
      controller === "Calendar" ?
        "Holding " + temp(x.temperature) + " until " +
        new Date(x.temporary_target_until).toLocaleTimeString([], {timeZone:this.h.config.time_zone,hour:"2-digit",minute:"2-digit"}) :
      s.state === "off" ? "Heater disabled" : controller === "Manual" ? "Manual hold" :
      stale ? "Plan unconfirmed" : role === "Week" ?
      (a.rooms.office.includes(id) && Object.values(a.people).some(v => personLabel(v) === "Home working")
        ? "Working at home · Weekly schedule" : "Weekly schedule") :
      role === "Away" ? (a.away_end ? "Away" : "Office unused") +
        (x.weekly_program?.[a.weekday]?.[a.hour] === 0 ? " · Frost" : " · Eco") :
      role === "Eco" ? (a.away_end ? "Away · Eco" : "Nobody working here · Eco") :
      role === "Comfort" ? "Holiday · Extra Comfort" : role.toUpperCase()+" schedule";
    const heat = x.hvac_action === "heating";
    let action = heat ? "● Heating" : esc((x.hvac_action || s?.state) === "off" ? "Inactive" : x.hvac_action || s?.state);
    if (x.true_radiant_active && !unavailable) {
      action = "True Radiant · Preheating";
      const clock = new Intl.DateTimeFormat("en-US", {timeZone:this.h.config.time_zone,
        weekday:"short",hour:"2-digit",hourCycle:"h23"}).formatToParts(new Date());
      const part = key => clock.find(v=>v.type===key)?.value;
      const day = ["Sun","Mon","Tue","Wed","Thu","Fri","Sat"].indexOf(part("weekday"));
      for (let h=Number(part("hour"))+1; h<24; h++) {
        if (x.weekly_program?.[day]?.[h] === 2) {
          action += " · Comfort " + String(h).padStart(2,"0") + ":00";
          break;
        }
      }
    }
    const control = (key, label, disabled=false) =>
      `<button data-${key}="${esc(id)}" ${unavailable || disabled ? "disabled":""}>${label}</button>`;
    const blocked = x.locked || (s?.state !== "auto" && !x.temporary_target_until && !x.boost_until);
    const controls = x.pause_until ? control("resume","Resume heating") :
      (x.boost_until ? control("cancel","End boost") : control("boost","Boost",blocked)) +
      control("pause","Pause",blocked);
    return `<div class="room"><div><div class="heading"><strong>${esc(this.cfg.names?.[id] || x.friendly_name || id)}</strong>
        ${controller ? `<span class="controller ${controller}" aria-label="Control source: ${controller}">${controller}</span>` : ""}</div>
      <small>${esc(reason)}${x.locked ? " · Locked" : ""}</small></div>
      <div>${temp(x.current_temperature)} → ${temp(x.temperature)}
      <small class="${heat?"hot":""}">${action}</small></div>
      <div class="controls">${controls}</div></div>`;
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
      `<div><small>${esc(this.cfg[key] || (key==="first"?"Person 1":"Person 2"))}</small>${esc(personLabel(v))}</div>`).join("");
    const buttons = Object.keys(choices).filter(k =>
      (!k.includes("_") || (this.cfg.second!==false && a.people?.second)) &&
      (!k.endsWith("_away") || a.weekday !== undefined));
    const rooms = Object.entries(a.rooms || {}).flatMap(([key,ids]) =>
      ids.map(id=>this.room(id,a.roles[key],a,stale))).join("");
    root.innerHTML = `<style>
      :host{display:block;color:var(--primary-text-color);font:15px/1.45 var(--paper-font-body1_-_font-family,system-ui)}
      article{max-width:980px;margin:auto;padding:16px}
      header,section{background:var(--ha-card-background,var(--card-background-color));border-radius:18px;padding:20px;margin-bottom:14px}
      header{background:linear-gradient(115deg,#113c42,#22695f);color:#fff}
      .people{display:grid;grid-template-columns:repeat(2,1fr);margin:10px 0;gap:8px}
      .choices{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin:12px 0}
      .choices button:first-child,.choices button:last-child,.choices button[data-open]{grid-column:1/-1}
      h1{font-size:30px;margin:6px 0;font-weight:600} h2{font-size:18px;margin:0}
      small{display:block;color:var(--secondary-text-color);font-size:13px}header small{color:#cef2e5}
      .bar,.row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
      .row{justify-content:flex-start;margin:12px 0}a{color:inherit}
      button,select,input{font:inherit;font-size:14px;color:inherit;background:var(--secondary-background-color);border:1px solid #8885;border-radius:12px;min-height:44px;padding:6px 12px;cursor:pointer;max-width:100%;box-sizing:border-box}
      button:hover,button.active{background:#166a60;color:white}button:disabled{opacity:.45}
      .room{display:grid;grid-template-columns:1fr auto auto;gap:16px;align-items:center;padding:15px 0;border-bottom:1px solid #8883}
      .heading{display:flex;align-items:center;flex-wrap:wrap;gap:4px 8px;margin-bottom:4px}
      .controller{border-radius:12px;padding:2px 8px;font-size:12px;font-weight:600;line-height:16px;white-space:nowrap}
      .Auto{background:#d2f3e7;color:#105443}.Calendar{background:#dbeafe;color:#174583}.Manual{background:#ffeac4;color:#744000}
      .controls{display:flex;gap:6px;justify-content:flex-end}.room div{overflow-wrap:anywhere}.hot{color:#e68632} .day{display:grid;grid-template-columns:80px 1fr;gap:8px;padding:10px 0;border-bottom:1px solid #8883}
      .day span{font-variant-numeric:tabular-nums}.day:last-child{border:0}
      @media(max-width:520px){article{padding:6px}section,header{padding:14px}.choices button{font-size:13px}.room{gap:7px;font-size:14px;grid-template-columns:1fr auto}.controls{grid-column:1/-1}.controls button{flex:1}button{padding:5px 9px}.day{grid-template-columns:58px 1fr}}
    </style><article><header><div class="bar"><small>HEATING PLANNER</small>
    ${this.cfg.edit && this.h.user?.is_admin ? '<a href="/config/automation/edit/'+encodeURIComponent(this.cfg.edit)+'">Edit rules</a>':""}</div>
    <h1>${disabled?"Planner unavailable":a.pending?"Updating…":stale?"Check calendar":esc(planLabel(s.state))}</h1>
    <div class="people">${people}</div><small>${a.updated?"Last check "+format(a.updated):"Waiting for the first calendar check"}
    ${a.override?" · "+esc(this.labels[a.override.choice])+" until "+format(a.override.end*1000):" · Calendar"}</small></header>
    <section><h2>Change today's plan</h2><div class="choices">${buttons.map(k=>
      `<button data-${k==="away"?"open":"choice"}="${k}" class="${a.override?.choice===k?"active":""}" ${disabled?"disabled":""}>${esc(this.labels[k])}</button>`).join("")}</div>
    ${this.trip?`<label>Away until · ${esc(timezone)}<div class="row"><input type="datetime-local" value="${esc(this.until||"")}"><button data-choice="away" ${disabled?"disabled":""}>Apply away</button></div></label>`:""}
    <small>Leave the return time blank for midnight. Resume clears your dashboard choice. Calendar absences still apply.</small>
    <div role="status">${esc(this.message || "")}</div></section>
    <section><div class="bar"><h2>Rooms</h2><label>Duration <select>${[30,60,120].map(m=>`<option value="${m}" ${m===(this.minutes||60)?"selected":""}>${m} min</option>`).join("")}</select></label></div>
    <small>Current → target · Boost uses Comfort. Pause holds Frost, then resumes Auto.</small>${rooms}</section>
    <section><h2>Next seven days</h2><small>${stale?"Last known plan · ":""}Local time · ${esc(this.cfg.first || "Person 1")}${this.cfg.second===false?"":" / "+esc(this.cfg.second || "Person 2")}</small>
    ${(a.forecast || []).map(([day,changes])=>`<div class="day"><strong>${esc(day)}</strong><div>${changes.map(([at,label])=>`<span>${esc(at)} &nbsp; ${esc(planLabel(label))}</span>`).join("<br>")}</div></div>`).join("")}
    </section></article>`;
    if (this.busy) root.querySelectorAll("button").forEach(b=>b.disabled=true);
  }
}
if (!customElements.get("climastar-planner")) customElements.define("climastar-planner", ClimastarPlanner);
