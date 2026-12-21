// Run with Node and jsdom installed in the test environment.
const { JSDOM } = require("jsdom");
const assert = require("node:assert/strict");
const w = new JSDOM().window;
Object.assign(global, { HTMLElement: w.HTMLElement, document: w.document, customElements: w.customElements });
require("../custom_components/climastar_avant/week.js");
const card = document.createElement("climastar-week");
card.setConfig({entity: "climate.room"});
const calls = [];
const week = Object.fromEntries(Array.from({length: 7}, (_, i) => [i, Array(24).fill(1)]));
function refresh(mode, attrs = {}) {
  card.hass = {
    states: {"climate.room": {state: mode === "auto" ? "auto" : "heat", attributes: {
      native_mode: mode, weekly_program: week, program_temperatures: [5,17,22],
      program_units: "C", ...attrs,
    }}},
    callService: async (...args) => calls.push(args),
  };
}
const buttons = () => [...card.shadowRoot.querySelectorAll("#comfort button")];
(async () => {
  refresh("auto");
  assert.deepEqual(buttons().map(b => b.textContent), ["30 min", "60 min", "120 min", "30 min", "60 min", "120 min"]);
  card.shadowRoot.querySelectorAll("#tools button")[2].click();
  card.shadowRoot.querySelector(".grid button").click();
  buttons()[1].click();
  await Promise.resolve();
  assert.deepEqual(calls[0], ["climastar_avant", "boost", {entity_id:"climate.room", minutes:60}]);
  refresh("manual", {boost_until: new Date().toISOString(), comfort_recovery: {
    started: new Date().toISOString(), initial: 18, target: 22, minutes: 45,
  }});
  assert.equal(card.dirty, true);
  assert.match(card.shadowRoot.querySelector("#comfort").textContent, /45 min/);
  buttons()[0].click();
  await Promise.resolve();
  assert.deepEqual(calls[1], ["climastar_avant", "cancel_boost", {entity_id:"climate.room"}]);
  refresh("auto");
  buttons()[5].click();
  await Promise.resolve();
  assert.deepEqual(calls[2], ["climastar_avant", "pause_heating", {entity_id:"climate.room", minutes:120}]);
  refresh("manual", {pause_until:new Date().toISOString(), pause_target:5});
  assert.equal(buttons()[0].textContent,"Resume heating");
  buttons()[0].click();
  await Promise.resolve();
  assert.deepEqual(calls[3], ["climastar_avant", "resume_heating", {entity_id:"climate.room"}]);
  assert.equal(card.dirty,true);
  refresh("manual");
  assert.ok(buttons().every(b => b.disabled));
  console.log("Timed controls, recovery, cancellation and draft preservation passed");
})();
