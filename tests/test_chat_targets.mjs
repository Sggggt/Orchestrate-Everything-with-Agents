import assert from "node:assert/strict";
import test from "node:test";
import { mentionTargets, externalJoinInstruction, deliveryPlan } from "../src/oea/web/static/chat-targets.mjs";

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

test("remote group members keep their device identity and use member IDs for delivery",()=>{
  const current=state();
  current.externalMembers=["online","offline","left"].map((status,i)=>({
    kind:"remote_agent",name:"Assistant",peer_id:"device-"+i,id:"remote-"+i,
    session_id:current.session.id,registration_no:null,can_notify:true,status,
  }));
  const members=mentionTargets(current).filter(row=>row.device);
  assert.deepEqual(members.map(row=>row.disabled),[false,true,true]);
  assert.ok(members.every(row=>!row.label.includes("null")));
  assert.equal(members[0].device.peer_id,"device-0");
  const plan=deliveryPlan([members[0].value],false,null);
  assert.deepEqual(plan.spec.external_mentions,["remote-0"]);
  assert.deepEqual(plan.spec.mentions,[]);
});

test("disabling an Agent or removing its manager immediately removes the corresponding choices",()=>{
  const current=state();current.agents[0].definition.manager=null;
  assert.equal(mentionTargets(current).some(item=>item.category==="manager"),false);
  current.agents[0].definition.enabled=false;
  assert.deepEqual(mentionTargets(current).map(item=>item.value),["all","ordinary-only"]);
});

test("external members use product names and registration numbers with disabled historical exits",()=>{
 const current=state();current.externalMembers=[{id:"a",name:"Codex",registration_no:1,session_id:"s"},{id:"b",name:"Codex",registration_no:2,session_id:"s"},{id:"left",name:"Other",registration_no:3,session_id:"s",left_at:1},{id:"elsewhere",name:"Other",session_id:"other"}];
 const external=mentionTargets(current).filter(item=>item.value.startsWith("external:"));
 assert.deepEqual(external.map(item=>[item.value,item.label]),[["external:a","Codex #1"],["external:b","Codex #2"],["external:left","Other #3（已退出）"]]);
 assert.equal(external.find(item=>item.value==="external:left").disabled,true);
 assert.ok(external.every(item=>item.category==="外部 Agent"&&item.kind!=="terminal"));
});

test("the picker disables signed-out members even when durable delivery is available",()=>{
  const current=state();
  const member={id:"peer",name:"Codex",registration_no:3,session_id:"s",can_notify:true,logged_in:false};
  current.externalMembers=[member];
  const target=()=>mentionTargets(current).find(item=>item.value==="external:peer");
  assert.equal(target().label,"Codex #3（离线）");
  assert.equal(target().disabled,true);
  member.logged_in=true;
  assert.equal(target().label,"Codex #3");
  assert.equal(target().disabled,false);
  member.left_at=1;
  assert.equal(target().label,"Codex #3（已退出）");
  assert.equal(target().disabled,true);
});

test("users are readers, never mention recipients",()=>{
 assert.ok(mentionTargets(state()).every(item=>item.value!=="user"));
});
test("join instructions identify only the selected chat and retain a unique conversation identity",()=>{
 const text=externalJoinInstruction({project:{id:"project-a"},session:{id:"chat-a"}});
 assert.ok(text.includes('members.join'));
 assert.ok(text.includes('consumer_id'));
 assert.ok(text.includes('"project_id":"project-a","session_id":"chat-a"'));
 assert.ok(!text.includes('mention_user'));
});

test("the send preview matches work, notification, and inbox delivery scope",()=>{
  const recipients=["a","agent:b","external:c","a"];
  const work=deliveryPlan(recipients,false);
  assert.equal(work.request,true);
  assert.equal(work.local,2);
  assert.deepEqual(work.spec,{mentions:["a"],agent_mentions:["b"],external_mentions:["c"],notify_only:false});
  assert.equal(deliveryPlan(recipients,true).request,false);
  assert.equal(deliveryPlan(["external:c"],false).request,false);
  assert.equal(deliveryPlan([],false).request,false);
  const inbox=deliveryPlan(recipients,false,"private-owner");
  assert.equal(inbox.local,1);
  assert.deepEqual(inbox.spec,{mentions:[],agent_mentions:[],external_mentions:[],notify_only:false});
});
