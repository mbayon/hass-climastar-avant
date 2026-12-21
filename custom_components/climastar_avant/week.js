const days = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const order = [1, 2, 3, 4, 5, 6, 0];
const names = ["Frost", "Eco", "Comfort"];

class ClimastarWeek extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this.mode = 1;
    this.source = 1;
  }
  setConfig(config) {
    if (!config.entity?.startsWith("climate."))
      throw Error("Choose a climate entity");
    if (this.idForHeater !== config.entity) {
      this.base = null;
      this.entity = null;
    }
    this.idForHeater = config.entity;
  }
  set hass(value) {
    this.ha = value;
    const state = value.states[this.idForHeater];
    if (state && state === this.entity) return;
    if (
      state &&
      this.entity &&
      state.state === this.entity.state &&
      [
        "boost_until", "pause_until", "pause_target",
        "temporary_target_until", "temporary_target",
        "comfort_recovery",
        "native_mode",
        "locked",
        "weekly_program",
        "program_temperatures",
        "program_units",
        "friendly_name",
      ].every(
        (k) =>
          JSON.stringify(state.attributes[k]) ===
          JSON.stringify(this.entity.attributes[k]),
      )
    )
      return;
    this.entity = state;
    this.live = ["unknown", "unavailable"].includes(state?.state)
      ? null
      : state?.attributes.weekly_program;
    if (!this.base || (!this.dirty && !this.busy)) this.reset();
    else this.render();
  }
  get dirty() {
    return JSON.stringify(this.base) !== JSON.stringify(this.draft);
  }
  reset() {
    this.base = this.live;
    this.draft = structuredClone(this.live);
    this.message = "";
    this.render();
  }
  async hold(service, minutes) {
    this.boostBusy = true;
    this.boostError = "";
    this.render();
    try {
      await this.ha.callService("climastar_avant", service, {
        entity_id: this.idForHeater,
        ...(minutes ? { minutes } : {}),
      });
    } catch (error) {
      this.boostError = error.message || "Check the heater before retrying";
    } finally {
      this.boostBusy = false;
      this.render();
    }
  }
  async save() {
    this.busy = true;
    this.render();
    try {
      await this.ha.callService("climastar_avant", "set_week", {
        entity_id: this.idForHeater,
        program: this.draft,
        expected: this.base,
      });
      this.base = this.draft;
      this.draft = structuredClone(this.base);
      this.message = "Submitted · use Auto to follow this week";
    } catch (error) {
      this.message = error.message || "Save failed";
    } finally {
      this.busy = false;
      this.render();
    }
  }
  render() {
    const root = this.shadowRoot;
    root.innerHTML = `<style>
      ha-card{display:block;padding:16px} h3{margin:0 0 12px}
      .bar{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0;align-items:center}
      button,select{font:inherit;color:inherit;background:var(--secondary-background-color);
        border:0;border-radius:8px;min-height:36px;padding:5px 9px;cursor:pointer}
      button:disabled{opacity:.48;cursor:default}
      [data-m="0"]{background:#a6e2fc;color:#143651}
      [data-m="1"]{background:#b4dea1;color:#173b24}
      [data-m="2"]{background:#ffcb66;color:#513100}
      [aria-pressed=true]{outline:2px solid var(--primary-text-color);outline-offset:1px}
      .grid{display:grid;grid-template-columns:42px repeat(7,minmax(30px,1fr));
        gap:3px;overflow:auto;max-height:460px;text-align:center;align-items:center}
      .grid button{padding:0;touch-action:manipulation}
      b{position:sticky;top:0;background:var(--card-background-color);padding:8px 0}
      small{font-variant-numeric:tabular-nums}
      #save{background:var(--primary-color);color:var(--text-primary-color)}
      #comfort{padding:12px;background:var(--secondary-background-color);border-radius:12px;margin-bottom:16px}
      #comfort button{background:var(--card-background-color);border:1px solid var(--divider-color)}
      #comfort small{display:block;color:var(--secondary-text-color);line-height:1.55}
      #comfort [role=alert]{color:var(--error-color)}
    </style><ha-card><h3></h3><div id="comfort" hidden></div><div class="bar" id="tools"></div>
      <div class="grid"></div><div class="bar" id="copy"></div>
      <div class="bar"><button id="save">Save week</button><button id="reset">Discard</button>
      <span role="status"></span></div></ha-card>`;
    const q = (s) => root.querySelector(s);
    const add = (parent, tag, text, click) => {
      const el = document.createElement(tag);
      el.textContent = text;
      if (click) el.onclick = click;
      parent.append(el);
      return el;
    };
    const a = this.entity?.attributes;
    q("h3").textContent = a?.friendly_name || this.idForHeater;
    if (this.live && a?.program_units === "C") {
      const panel = q("#comfort");
      panel.hidden = false;
      const clock = iso => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
      const until = a.pause_until || a.boost_until;
      const frost = a.program_temperatures[0];
      add(panel, "strong", a.pause_until ? "Paused at " + a.pause_target + " °C until " + clock(until) :
        a.boost_until ? "Boost until " + clock(until) :
        "Temporary Comfort · " + a.program_temperatures[2] + " °C");
      if (a.temporary_target_until)
        add(panel, "small", "Temporary target · " + a.temporary_target + " °C until " +
          new Date(a.temporary_target_until).toLocaleString());
      const actions = add(panel, "div", "");
      actions.className = "bar";
      if (a.pause_until) {
        add(actions, "button", "Resume heating", () => this.hold("resume_heating")).disabled = this.boostBusy;
      } else {
        const disabled = this.boostBusy || a.locked ||
          (a.native_mode !== "auto" && !a.temporary_target_until && !a.boost_until);
        if (a.boost_until)
          add(actions, "button", "End boost", () => this.hold("cancel_boost")).disabled = this.boostBusy;
        else
          for (const n of [30, 60, 120])
            add(actions, "button", n + " min", () => this.hold("boost", n)).disabled = disabled;
        add(panel, "strong", "Pause heating · Frost " + frost + " °C");
        const pause = add(panel, "div", "");
        pause.className = "bar";
        for (const n of [30, 60, 120])
          add(pause, "button", n + " min", () => this.hold("pause_heating", n)).disabled = disabled;
      }
      add(panel, "small", !until && (a.native_mode !== "auto" && !a.temporary_target_until) ? "Select Auto to boost or pause." :
        "Auto resumes when Home Assistant and the heater are online.");
      if (this.boostError) add(panel, "small", this.boostError).setAttribute("role", "alert");
      const r = a.comfort_recovery;
      if (r) {
        const outcome = r.minutes != null ? r.minutes + " min to within 0.5 °C" :
          r.ended ? "ended below target" : "warming up";
        add(panel, "small", (r.ended ? "Last" : "Current") + " Comfort · " +
          clock(r.started) + " · " + r.initial + " → " + r.target + " °C · " + outcome);
      }
    }
    const stale = JSON.stringify(this.base) !== JSON.stringify(this.live);
    const status = q("[role=status]");
    const update = () => {
      q("#save").disabled = this.busy || !this.live || stale || !this.dirty;
      q("#reset").disabled = this.busy || (!this.dirty && !stale);
      status.textContent = !this.live
        ? "Waiting for a complete weekly schedule"
        : stale
          ? "Schedule changed. Discard to reload."
          : this.busy
            ? "Saving…"
            : this.message ||
              (this.dirty ? "Unsaved edits" : "Choose a mode, then tap hours");
    };
    update();
    if (!this.live || !this.draft) return;
    q("#save").onclick = () => this.save();
    q("#reset").onclick = () => this.reset();
    names.forEach((name, i) => {
      const temp = a.program_temperatures?.[i];
      const btn = add(
        q("#tools"),
        "button",
        name + (temp == null ? "" : " " + temp + "°" + a.program_units),
        () => {
          this.mode = i;
          for (const other of q("#tools").children)
            other.setAttribute("aria-pressed", other === btn);
        },
      );
      btn.dataset.m = i;
      btn.setAttribute("aria-pressed", this.mode === i);
    });
    const grid = q(".grid");
    add(grid, "b", "Hour");
    for (const d of order) add(grid, "b", days[d]);
    for (let h = 0; h < 24; h++) {
      const time = String(h).padStart(2, "0") + ":00";
      add(grid, "small", time);
      for (const d of order) {
        const paint = () => {
          const m = this.draft[d][h];
          cell.dataset.m = m;
          cell.textContent = names[m][0];
          cell.setAttribute(
            "aria-label",
            days[d] + " " + time + " " + names[m],
          );
        };
        const cell = add(grid, "button", "", () => {
          this.draft[d][h] = this.mode;
          this.message = "";
          paint();
          update();
        });
        cell.disabled = this.busy;
        paint();
      }
    }
    const bar = q("#copy");
    add(bar, "span", "Copy");
    const from = add(bar, "select", "");
    from.setAttribute("aria-label", "Source day");
    for (const d of order) add(from, "option", days[d]).value = d;
    from.value = this.source;
    from.onchange = () => {
      this.source = Number(from.value);
    };
    add(bar, "span", "to");
    for (const d of order)
      add(bar, "button", days[d], () => {
        this.draft[d] = [...this.draft[this.source]];
        this.message = "";
        this.render();
      }).disabled = this.busy;
  }
}
if (!customElements.get("climastar-week"))
  customElements.define("climastar-week", ClimastarWeek);

// Load the optional dashboard card alongside the already registered resource.
if (typeof window !== "undefined") import("./analytics.js");
if (typeof window !== "undefined") import("./planner.js");
