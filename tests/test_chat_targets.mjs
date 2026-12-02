import assert from "node:assert/strict";
import test from "node:test";
import { mentionTargets } from "../src/oea/web/static/chat-targets.mjs";

const definition=(id,options={})=>({definition:{id,name:id,enabled:true,manager:{},...options}});
const instance=(id,agent_id,role="main",options={})=>({id,name:id,agent_id,role,session_id:"s",purpose:"work",...options});
const state=()=>({session:{id:"s",mode:"collaborative"},
  agents:[definition("Ready"),definition("Disabled",{enabled:false}),definition("Unconfigured",{manager:null}),definition("NoManager")],
  instances:[instance("busy-worker","Ready","main",{active_run_id:"running"}),instance("manager","Ready","manager"),
    instance("disabled-worker","Disabled"),instance("disabled-manager","Disabled","manager"),
    instance("old-manager","Unconfigured","manager"),instance("ordinary-only","NoManager"),
    instance("probe","Ready","main",{purpose:"model_probe"}),instance("removed","Ready","main",{removed_at:1}),
    instance("other-session","Ready","manager",{session_id:"other"}),instance("missing-definition","Missing")]});

test("manager choices require an existing usable manager; ordinary choices retain busy recipients",()=>{
  const choices=mentionTargets(state());
  assert.deepEqual(choices.map(item=>item.value),["all","agent:Ready","busy-worker","ordinary-only"]);
  assert.equal(choices.find(item=>item.value==="agent:Ready").category,"manager");
  assert.equal(choices.find(item=>item.value==="busy-worker").label,"Ready · busy-worker");
  assert.equal(choices.filter(item=>item.kind==="terminal").some(item=>item.value==="manager"),false);
});

test("direct choices contain only usable ordinary instances",()=>{
  const current=state();current.session.mode="direct";
  assert.deepEqual(mentionTargets(current).map(item=>item.value),["busy-worker","ordinary-only"]);
});

test("disabling an Agent or removing its manager immediately removes the corresponding choices",()=>{
  const current=state();current.agents[0].definition.manager=null;
  assert.equal(mentionTargets(current).some(item=>item.category==="manager"),false);
  current.agents[0].definition.enabled=false;
  assert.deepEqual(mentionTargets(current).map(item=>item.value),["all","ordinary-only"]);
});
