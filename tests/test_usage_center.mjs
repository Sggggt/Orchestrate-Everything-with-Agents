import test from "node:test";
import assert from "node:assert/strict";
import { measure, quotaGroups } from "../src/oea/web/static/usage.mjs";

test("quota ownership follows identified accounts and retains unattributed readings",()=>{
  const quota=(account,measured_at,provider="codex")=>({provider,account,measured_at});
  const local={id:"local",limits:[quota("a",1),quota("b",3),quota("",4)]};
  const remote={id:"remote",limits:[quota("a",2),quota("a",7,"claude-code"),quota("",5)]};
  const devices=[local,remote];
  const groups=quotaGroups(devices,devices);
  assert.deepEqual(groups.map(group=>group.map(x=>x.card.measured_at)),[[2,1],[3],[5,4],[7]]);
  const visible=quotaGroups(devices,[local]);
  assert.deepEqual(visible.map(group=>group.map(x=>x.card.measured_at)),[[2,1],[3],[4]]);
  assert.equal(visible[2][0].device,local);
});

test("billing totals isolate currency, payment method and partial reports",()=>{
  const item=(billing,currency,amount_micros,kind="actual")=>({
    billing,currency,amount_micros,kind,input_tokens:10,output_tokens:2,cache_read:3,cache_write:1
  });
  const rows=[item("api","USD",2300),item("api","USD",100),item("api","EUR",900,"estimate"),
    item("subscription","USD",2000,"catalog"),item("unknown","USD",80),item("api",null,null)];
  const api=measure(rows,0);
  assert.deepEqual([...api.values],[["USD",2400],["EUR",900]]);
  assert.ok(api.partial&&api.estimated);
  assert.deepEqual([...measure(rows,1).values],[["USD",2000]]);
  assert.equal(measure(rows,2).values.get("tokens"),72);
});
