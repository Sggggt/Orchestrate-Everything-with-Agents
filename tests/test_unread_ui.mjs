import test from "node:test";
import assert from "node:assert/strict";
import {unreadBadge,agentCards,shell} from "../src/oea/web/static/workbench-shell.mjs";
import {messageSource,recipientLabels} from "../src/oea/web/static/chat.mjs";

const agent={id:"worker",name:"Worker",enabled:true,model:{model:"fixture",base_url:"https://example.invalid"},execution:{program:[]},instructions:{system:""},description:""};
const state={page:"overview",agents:[{definition:agent}],instances:[{id:"i",agent_id:"worker",role:"main",name:"One"}],projects:[],sessions:[],openTabs:[],runs:[],artifacts:[],summary:{},unread:{messages:{count:3},agents:{worker:{instances:101,count:120}}}};

test("unread badges are separate from Agent state and use full aggregate counts",()=>{
 const cards=agentCards(state),frame=shell(state);
 assert.match(cards,/<h3 class="agent-card-name"><span>Worker<\/span><span class="badge/);
 assert.match(cards,/120 条未读消息/);
 assert.match(frame,/101 个实例/);
 const overviewTab=frame.match(/class="browser-tab workspace-tab [^"]*" data-page="overview"[^>]*>(.*?)<\/button>/s)[1];
 assert.doesNotMatch(overviewTab,/120 条未读消息/);
 assert.doesNotMatch(overviewTab,/3 条未读消息/);
 assert.match(frame,/3 条未读消息/);
 assert.match(unreadBadge(120),/>99\+</);
 assert.equal(unreadBadge(0),"");
});
test("message labels use the accepted external name or exact instance identity",()=>{
 assert.equal(messageSource({source:{kind:"external",name:"codex"}},state).name,"codex");
 assert.equal(messageSource({source:{kind:"external"}},state).name,"外部 Agent");
 assert.equal(messageSource({source:{kind:"instance",instance_id:"i"}},state).instanceId,"i");
 assert.equal(messageSource({source:{kind:"manager",instance_id:"i",agent_id:"worker"}},state).agentId,"worker");
});

test("only explicit user sources use the user message presentation",()=>{
 assert.deepEqual(messageSource({source:{kind:"user",name:"user"}},state),{name:"你",agentId:undefined,instanceId:undefined,kind:"user"});
 for(const source of [{kind:"external"},{kind:"external",name:"leader"},{kind:"external",name:"user"},{kind:"external",name:"external-agent"},{kind:"instance",instance_id:"i"},{kind:"manager",instance_id:"i"}]){
  assert.notEqual(messageSource({source},state).kind,"user");
 }
});

test("group messages show recipients outside the current instance page and failed mentions",()=>{
 assert.deepEqual(recipientLabels({board:{scope:"session"},deliveries:[{instance_id:"off-page",instance_name:"Evidence reviewer"}],issues:[{field:"mentions",target:"i",reason:"NOT_DELIVERED"}]},state),["群聊","@Evidence reviewer","@One（未送达）"]);
 assert.deepEqual(recipientLabels({board:{scope:"session"},deliveries:[]},state),["群聊"]);
});

test("private messages retain their scope and inbox recipient label",()=>{
 const board={scope:"inbox",owner_instance_id:"off-page",owner_name:"Private reviewer"};
 assert.deepEqual(recipientLabels({board,deliveries:[{instance_id:"off-page",instance_name:"Private reviewer"}]},state),["私聊","@Private reviewer"]);
 assert.deepEqual(recipientLabels({board,deliveries:[],issues:[{field:"mentions",target:"off-page",reason:"NOT_DELIVERED"}]},state),["私聊","@Private reviewer（未送达）"]);
});

test("delivered work that was declined retains its recipient and acceptance reason",()=>{
 const message={deliveries:[{instance_id:"i"}],issues:[{field:"mentions",target:"i",reason:"WORK_NOT_ACCEPTED",code:"SESSION_ARCHIVED"}]};
 assert.deepEqual(recipientLabels(message,state),["群聊","@One（未启动 · 会话已归档）"]);
});

test("only human requests highlight tabs and a workflow request retains its own tab",()=>{
 const frame=shell({...state,openTabs:["i"],inputRequests:[
   {id:"human",mode:"human",instance_id:"i"},
   {id:"agent-only",mode:"agent",instance_id:"other"},
   {id:"workflow",mode:"human",workflow_run_id:"flow",node_title:"审阅结果"}
 ]});
 assert.match(frame,/human-input-tab [^"]*"><button class="split" data-instance="i"/);
 assert.match(frame,/data-input-request="workflow"/);
 assert.match(frame,/审阅结果/);
 assert.doesNotMatch(frame,/data-input-request="human"|agent-only/);
});

test("external receipts stay distinct and legacy user targets are hidden",()=>{
 assert.deepEqual(recipientLabels({deliveries:[{kind:"external",member_id:"a",instance_id:null,name:"Codex"},{kind:"external",member_id:"b",instance_id:null,name:"Antigravity"},{kind:"user",member_id:"user",instance_id:null,name:"User"}]},state),["群聊","@Codex","@Antigravity"]);
});

test("instance and workflow tabs use independent per-reader counts",()=>{
  const input={id:"question",mode:"human",workflow_run_id:"flow",node_title:"Question",unread:true};
  const tabs={...state,openTabs:["i"],inputRequests:[input],unread:{...state.unread,instances:{i:2}}};
  const findTab=(html,selector)=>html.split(selector)[1].split("</button>")[0];
  const unread=shell(tabs);
  assert.match(findTab(unread,'data-instance="i"'),/2 条未读消息/);
  assert.match(findTab(unread,'data-input-request="question"'),/1 条未读消息/);
  const seen=shell({...tabs,unread:{...state.unread,instances:{}},inputRequests:[{...input,unread:false}]});
  assert.doesNotMatch(findTab(seen,'data-instance="i"'),/unread-badge/);
  assert.doesNotMatch(findTab(seen,'data-input-request="question"'),/unread-badge/);
});
