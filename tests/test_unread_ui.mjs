import test from "node:test";
import assert from "node:assert/strict";
import {unreadBadge,agentCards,shell} from "../src/oea/web/static/workbench-shell.mjs";
import {deliverySummary,messageSource,receiptDetails,recipientLabels} from "../src/oea/web/static/chat.mjs";
import {conversationCounts,receiptNotice,sharedReceipt} from "../src/oea/web/static/chat-receipts.mjs";

const agent={id:"worker",name:"Worker",enabled:true,model:{model:"fixture",base_url:"https://example.invalid"},execution:{program:[]},instructions:{system:""},description:""};
const state={page:"overview",agents:[{definition:agent}],instances:[{id:"i",agent_id:"worker",role:"main",name:"One"}],projects:[],sessions:[],openTabs:[],runs:[],artifacts:[],summary:{},unread:{messages:{count:3},agents:{worker:{instances:101,count:120}}}};

test("unread badges are separate from Agent state and use full aggregate counts",()=>{
 const cards=agentCards(state),frame=shell(state);
 assert.match(cards,/<h3 class="agent-card-name"><span title="Worker">Worker<\/span><span class="badge/);
 assert.match(cards,/120 条未读消息/);
 assert.match(frame,/101 个对话/);
 const overviewTab=frame.match(/class="browser-tab workspace-tab [^"]*" data-page="overview"[^>]*>(.*?)<\/button>/s)[1];
 assert.doesNotMatch(overviewTab,/120 条未读消息/);
 assert.doesNotMatch(overviewTab,/3 条未读消息/);
 assert.match(frame,/3 条未读消息/);
 assert.match(unreadBadge(120),/>99\+</);
 assert.equal(unreadBadge(0),"");
});
test("message labels use the accepted external name or exact instance identity",()=>{
 assert.equal(messageSource({source:{kind:"external",name:"codex"}},state).name,"codex");
 assert.equal(messageSource({source:{kind:"external"}},state).name,"外部智能体");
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

test("conversation status stays with the delivered member and clears on that member's acknowledgement",()=>{
  const receipt={id:"note",deliveries:["One","Two","Three","Four"].map((name,index)=>({
    kind:"external",member_id:name,registration_no:index+1,name,read_at:null,
  })),issues:["WAKE_EXTERNAL","WAKE_PENDING","WAKE_UNCONFIRMED"].map((reason,index)=>({
    field:"external_mentions",reason,target:["Two","Three","Four"][index],
  }))};
  const visible=markup=>markup.replace(/<[^>]+>/g," ").replace(/\s+/g," ").trim();
  const initial=receiptDetails(receipt);
  assert.doesNotMatch(initial,/WAKE_|<strong>|送达异常|未送达/);
  assert.match(visible(initial),/已送达 4 .*已读 0 \/4/);
  assert.match(visible(initial),/One #1 已送达 Two #2 已送达收件箱（由原窗口控制） Three #3 已送达 · 等待对话空闲 Four #4 已送达 · 唤醒未确认/);
  assert.deepEqual(recipientLabels(receipt,state),["群聊","@One #1","@Two #2","@Three #3","@Four #4"]);
  receipt.deliveries[1].read_at=1;
  receipt.issues.shift();
  const replied=receiptDetails(receipt);
  assert.doesNotMatch(replied,/原窗口|送达异常/);
  assert.match(visible(replied),/已读 1 \/4.*Two #2 已读 Three #3 已送达 · 等待对话空闲/);
  receipt.deliveries[2].read_at=2;
  receipt.issues.shift();
  receipt.issues.push({field:"external_mentions",target:"missing",reason:"NOT_DELIVERED"});
  const result=deliverySummary(receipt);
  assert.doesNotMatch(result,/原窗口|等待对话空闲/);
  assert.match(visible(result),/已读 2 \/4.*唤醒未确认 × 1 .*送达异常 1/);
});

test("shared group receipts distinguish delivery, offline queues and conversation status in either language",()=>{
  const prior=globalThis.document;
  try{
    globalThis.document={documentElement:{lang:"en"}};
    const counts=conversationCounts([{reason:"WAKE_EXTERNAL"},{reason:"WAKE_PENDING"},{reason:"WAKE_UNCONFIRMED"}]);
    const shared=sharedReceipt({delivered:4,read:1,queued_offline:1,...counts});
    assert.match(shared,/Queued offline 1/);
    assert.match(shared,/Delivered 4 · Read 1/);
    assert.doesNotMatch(shared,/WAKE_|Receipt issues|<strong>/);
    assert.equal(String(receiptNotice(counts)),"Delivered to inbox (original window in control) · Waiting for the conversation to become idle · Wake unconfirmed");
    const settled=sharedReceipt({delivered:4,read:3,wake_unconfirmed:1});
    assert.doesNotMatch(settled,/original window|become idle/);
    assert.match(settled,/Wake unconfirmed × 1/);
    assert.equal(receiptNotice({delivered:1}),null);
  }finally{if(prior===undefined)delete globalThis.document;else globalThis.document=prior;}
});

test("shared and local receipt details retain every issue and the corresponding execution outcome",()=>{
  const row={id:"entry",delivered:2,read:1,deliveries:[
    {kind:"instance",instance_id:"one",instance_name:"Reviewer",work_accepted:false},
    {kind:"remote_agent",member_id:"two",name:"Writer",read_at:3,work_accepted:true,run_state:"failed",run_error_code:"EXECUTION_FAILED"}
  ],issues:[
    {field:"mentions",target:"one",reason:"WORK_NOT_ACCEPTED",code:"PERMISSION_DENIED"},
    {field:"external_mentions",target:"none",reason:"NOT_DELIVERED"},
    {field:"external_mentions",target:"none",reason:"WAKE_UNCONFIRMED",code:"LOGIN_CHANGED"},
    {field:"external_mentions",target:"<img>",reason:"NOT_DELIVERED"}
  ]};
  for(const html of [sharedReceipt(row),receiptDetails(row)]){
    const text=html.replace(/<[^>]+>/g," ").replace(/\s+/g," ");
    assert.match(text,/Reviewer 已送达 · 工作未接受 · PERMISSION_DENIED/);
    assert.match(text,/Writer 已读 · 工作已接受 · 执行失败 · EXECUTION_FAILED/);
    assert.match(text,/none 未送达 · 唤醒未确认 · LOGIN_CHANGED/);
    assert.doesNotMatch(html,/<img>/);
  }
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
