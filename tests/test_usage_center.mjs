import test from "node:test";
import assert from "node:assert/strict";
import { measure, quotaGroups, quotaViews } from "../src/oea/web/static/usage.mjs";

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

test("an anonymous Codex observation stays accessible outside the account cards",()=>{
  const quota=(account,measured_at)=>({provider:"codex",account,measured_at,windows:[{minutes:10080,remaining:50}]});
  const known=quota("one",5),unknown=quota("",1),second=quota("two",6);
  const local={id:"local",limits:[known,unknown]};
  const view=quotaViews([local],[local]);
  assert.deepEqual(view.cards.map(row=>row.card.account),["one"]);
  assert.deepEqual(view.other.map(row=>row.card),[unknown]);
  const remote={id:"remote",limits:[second,quota("",7)]};
  const both=quotaViews([local,remote],[local,remote]);
  assert.deepEqual(both.cards.map(row=>row.card.account),["one","two"]);
  assert.equal(both.other.length,2);
  const only={id:"only",limits:[unknown]};
  assert.deepEqual(quotaViews([local,only],[only]).cards.map(row=>row.card),[unknown]);
});

test("each meter keeps its newest live window pair across authorized computers",()=>{
  const report=(measured_at,windows,imported=0)=>({provider:"codex",account:"same",measured_at,imported,windows});
  const named={limit_id:"other",minutes:300,remaining:65,measured_at:9};
  const local={id:"local",limits:[report(2,[{minutes:300,remaining:12},named])]};
  const pair=[{minutes:300,remaining:10},{minutes:10080,remaining:15}];
  const remote={id:"remote",limits:[report(4,[...pair,{...named,measured_at:3,remaining:10}])]};
  const imported={id:"history",limits:[report(10,[{minutes:300,remaining:90}],1)]};
  const {cards,other}=quotaViews([local,remote,imported],[local]);
  assert.equal(cards.length,1);
  assert.equal(cards[0].count,3);
  assert.deepEqual(cards[0].card.windows,[...pair,named]);
  assert.deepEqual(other,[]);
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
