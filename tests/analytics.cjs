const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const ctx = { HTMLElement: class {}, customElements:{get:()=>true} };
vm.runInNewContext(fs.readFileSync(__dirname+"/../custom_components/climastar_avant/analytics.js","utf8"),ctx);
const {measure,localDay} = ctx;
for(const [date,hours] of [["2026-03-29",23],["2026-10-25",25],["2026-12-20",24]]){
  const day=localDay("Europe/Madrid",0,new Date(date+"T12:00Z"));
  assert.equal(day.end-day.start,3600*hours);
}
const day={start:0,stop:7200,end:86400};
const sample=(lu,current_temperature,hvac_action)=>({lu,s:"auto",a:{
  current_temperature,hvac_action,temperature:22,program_units:"C",program_temperatures:[5,17,"22.0"]
}});
const climate=[sample(0,20,"heating"),sample(1800,21.5,"idle"),{lu:3600,s:"unavailable"},sample(5400,23,"idle")];
const energy=[{lu:0,s:"1"},{lu:3600,s:"2"},{lu:7200,s:"4"}];
const tariff=(lu,s)=>({lu,s,a:{unit_of_measurement:"€/kWh"}});
const prices=[tariff(0,"0.20"),tariff(3600,"0.1")];
const r=measure(day,climate,energy,prices);
assert.equal(r.heat,1800);
assert.equal(r.coverage,0.75);
assert.equal(r.kwh,3);
assert.equal(r.cost,0.4);
assert.equal(r.below,1800);
assert.equal(r.deficit,2.5/3);
assert.equal(r.last.temp,23);
assert.equal(measure(day,climate,energy,[]).cost,null);
assert.equal(measure(day,climate,energy.slice(1),prices).kwh,null);
assert.equal(measure(day,climate,[...energy,{lu:7200,s:"0"}],prices).kwh,null);
assert.equal(measure(day).heat,null);
assert.equal(measure({...day,end:7200},climate,energy,prices).kwh,1);
console.log("Passed local day boundaries, DST, temperature, tariff, gaps and counter resets");
