const puppeteer = require("puppeteer-core");
const assert = require("node:assert/strict");
(async()=>{
  const browser = await puppeteer.launch({executablePath:process.env.CHROME,
    headless:true,args:["--disable-background-networking"]});
  try {
    const p = await browser.newPage();
    await p.setContent('<style>body{background:#101820;--card-background-color:#1d2934;--primary-text-color:#f5f8fa;--secondary-text-color:#afbeca;--secondary-background-color:#314050;margin:0}</style>');
    await p.addScriptTag({path:"custom_components/climastar_avant/planner.js"});
    await p.evaluate(()=>{
      const now = new Date();
      const rooms = {living:["climate.lounge"],bedroom:["climate.bed"],office:["climate.office"]};
      const forecast = ["Mon 21","Tue 22","Wed 23","Thu 24","Fri 25","Sat 26","Sun 27"].map((day,i)=>
        [day,[[i?"00:00":"13:30",["Everyone off","Working + holiday · Holiday / Working","Working at home · Away / Working","Holiday at home","Holiday at home","Working at home","Working at home"][i]]]]);
      forecast[5][1].push(["11:00","Away"],["17:30","Working at home"]);
      const states = {"automation.calendar":{state:"on"},"sensor.plan":{state:"Everyone off",
        attributes:{rooms,weekday:1,hour:17,roles:{living:"sat",bedroom:"sat",office:"Away"},forecast,
          people:{first:"Off",second:"Off"},updated:now.toISOString()}}};
      Object.values(rooms).flat().forEach((id,i)=>states[id]={state:"auto",attributes:{
        friendly_name:["Living room","Bedroom","Office"][i],current_temperature:[18.5,18,19.5][i],
        temperature:[17,17,17][i],true_radiant_active:i===0,hvac_action:i===0?"heating":"idle"}});
      const card = document.createElement("climastar-planner");
      card.setConfig({entity:"sensor.plan",automation:"automation.calendar",first:"Person 1",second:"Person 2",edit:"calendar"});
      states["climate.lounge"].state="heat";
      Object.assign(states["climate.lounge"].attributes,{native_mode:"manual",temperature:22,
        true_radiant_active:false,temporary_target_active:true,temporary_target:22,
        temporary_target_until:new Date(Date.now()+3600000).toISOString()});
      states["climate.bed"].state="heat";
      Object.assign(states["climate.bed"].attributes,{pause_until:new Date(Date.now()+3600000).toISOString(),
        pause_target:5,temperature:5});
      Object.assign(states["climate.office"].attributes,{temporary_target_monitoring:true,
        temporary_target:17,temporary_target_until:new Date(Date.now()+1800000).toISOString()});
      document.body.append(card);
      window.calls=[];
      card.hass={config:{time_zone:"Europe/Madrid"},states,user:{is_admin:true},callService:async(...args)=>calls.push(args)};
    });
    const visible = await p.evaluate(()=>document.querySelector("climastar-planner").shadowRoot.querySelector("article").innerText);
    assert.doesNotMatch(visible, /\boff\b/i);
    assert.match(visible, /Person 1\s+Home holidays/);
    assert.match(visible, /Home working/);
    assert.match(visible, /Calendar · Monitoring Auto/);
    for (const [width,name] of [[1080,"desktop"],[390,"phone"]]) {
      await p.setViewport({width,height:820});
      assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      if (process.env.PREVIEW) await p.screenshot({path:process.env.PREVIEW+"/"+name+".png",fullPage:true});
    }
    const badges = await p.evaluate(()=>{
      const card=document.querySelector("climastar-planner");
      const read=()=>Array.from(card.shadowRoot.querySelectorAll(".room"),
        row=>row.querySelector(".controller")?.textContent ?? null);
      const original=card.h;
      const result=[read()];
      const lounge=original.states["climate.lounge"];
      for(const [state,attributes] of [
        ["heat",{...lounge.attributes,temperature:20,temporary_target_active:false}],
        ["heat",{temperature:22,boost_until:lounge.attributes.temporary_target_until}],
        ["auto",{temperature:17}],["unavailable",{}],["unknown",{}]
      ]) {
        card.hass={...original,states:{...original.states,"climate.lounge":{state,attributes}}};
        result.push(read()[0]);
      }
      card.hass=original;
      return result;
    });
    assert.deepEqual(badges,[["Calendar","Manual","Auto"],"Manual","Manual","Auto",null,null]);
    const calls = await p.evaluate(async()=>{
      const root=document.querySelector("climastar-planner").shadowRoot;
      for(const key of ["both","first_off","second_off","first_away","second_away","calendar"]) {
        root.querySelector('[data-choice="'+key+'"]').click();
        await Promise.resolve();
      }
      root.querySelector("[data-open]").click();
      const input=root.querySelector("input");
      input.value="2030-01-01T14:00";
      input.dispatchEvent(new Event("input",{bubbles:true}));
      root.querySelector("[data-choice=away]").click();
      await Promise.resolve();
      root.querySelector("[data-boost]").click();
      await Promise.resolve();
      root.querySelector("[data-pause]").click();
      await Promise.resolve();
      root.querySelector("[data-resume]").click();
      return window.calls;
    });
    assert.deepEqual(calls.slice(0,7).map(c=>c[2].choice),["both","first_off","second_off","first_away","second_away","calendar","away"]);
    assert.equal(calls[6][2].until,"2030-01-01 14:00:00");
    assert.deepEqual(calls[7],["climastar_avant","boost",{minutes:60},{entity_id:"climate.lounge"}]);
    assert.deepEqual(calls[8],["climastar_avant","pause_heating",{minutes:60},{entity_id:"climate.lounge"}]);
    assert.deepEqual(calls[9],["climastar_avant","resume_heating",{},{entity_id:"climate.bed"}]);
    console.log("Planner layouts, choices, trip time and boost passed");
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
