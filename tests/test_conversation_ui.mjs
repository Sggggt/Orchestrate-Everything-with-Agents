import test from "node:test";
import assert from "node:assert/strict";
import { observeRun } from "../src/oea/web/static/run-stream.mjs";
import { MarkdownBlocks } from "../src/oea/web/static/stream-markdown.mjs";
import { markdown } from "../src/oea/web/static/markdown.mjs";
import { mergeEntries,conversationItems,conversationItemHTML,completeMessageText } from "../src/oea/web/static/conversation.mjs";
import { overview,shell,agentCards } from "../src/oea/web/static/workbench-shell.mjs";

test("history reconciliation preserves older pages, updates receipts and never duplicates entries",()=>{
  const old=[{id:"a",position:1,text:"earlier"},{id:"b",position:2,text:"partial"}];
  assert.deepEqual(mergeEntries(old,[{id:"c",position:3,text:"latest"},{id:"b",position:2,text:"saved"}]).map(row=>row.text),["earlier","saved","latest"]);
});
test("tool-only turns collapse without hiding prose or crossing Run boundaries",()=>{
  const entries=[{id:"a",run_id:"r",role:"assistant",text:"",action_id:"m1"},{id:"b",run_id:"r",role:"assistant",text:null,action_id:"m2"},{id:"c",run_id:"r",role:"assistant",text:"**Ready** <script>"},{id:"d",run_id:"other",role:"assistant",text:null,action_id:"m3"}];
  const items=conversationItems(entries);
  assert.equal(items.length,3);assert.equal(items[0].entries.length,2);
  assert.match(conversationItemHTML(items[0]),/<details/);
  assert.match(conversationItemHTML(items[1]),/<strong>Ready<\/strong>/);
  assert.doesNotMatch(conversationItemHTML(items[1]),/<script>/);
  assert.doesNotMatch(conversationItemHTML(items[1]),/data-original-action/);
});
test("saved text ranges render together as one message, including Markdown across range boundaries",async()=>{
  const ranges=new Map([[3,{text:"𐐷",next_offset:4}],[4,{text:"** end",next_offset:null}]]);
  const entry=await completeMessageText({id:"entry",text:"**A",next_offset:3},async(id,offset)=>{
    assert.equal(id,"entry");
    return ranges.get(offset);
  });
  const html=conversationItemHTML({kind:"assistant",entry});
  assert.match(html,/<strong>A𐐷<\/strong> end/);
});
test("run stream batches long output, deduplicates facts, retains interrupted text and closes cleanly",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});
  const listeners=new Set(),changes=[];let wire,syncs=0;
  const observer=observeRun({runId:"r",projectId:"p",listeners,source:url=>wire={url,close(){this.closed=true;}},onChange:value=>changes.push(value),onSync:()=>syncs++});
  const emit=frame=>wire.onmessage({data:JSON.stringify(frame)});
  wire.onopen();
  const started={position:1,run_id:"r",kind:"model.started",data:{action_id:"a",attempt_id:"u"}};
  for(const listener of listeners)listener(started);
  emit({kind:"event",event:started});
  for(let i=0;i<100;i++)emit({kind:"model.delta",action_id:"a",attempt_id:"u",attempt_position:1,sequence:i+1,text:"x".repeat(100)});
  assert.equal(changes.length,1);assert.equal(changes[0].text.length,100);t.mock.timers.tick(80);
  assert.equal(changes.length,2);assert.equal(changes.at(-1).text.length,10000);
  assert.equal(changes[0].actionId,"a");
  emit({kind:"event",event:{...started,position:2,kind:"model.completed"}});
  assert.equal(syncs,1);t.mock.timers.tick(80);
  assert.equal(changes.at(-1).text.length,10000,"keep text until the saved history arrives");
  wire.onerror();t.mock.timers.tick(80);
  assert.equal(changes.at(-1).connected,false);assert.equal(changes.at(-1).text.length,10000);
  t.mock.timers.tick(170);
  wire.onopen();t.mock.timers.tick(80);assert.equal(changes.at(-1).text.length,10000);assert.equal(syncs,1);
  emit({kind:"model.delta",action_id:"a2",attempt_id:"u2",attempt_position:3,sequence:1,text:"partial"});
  emit({kind:"run.failed",run:{state:"failed"}});
  assert.equal(changes.at(-1).text,"partial");assert.equal(wire.closed,true);assert.equal(listeners.size,0);
  const count=changes.length;observer.close();t.mock.timers.tick(100);emit({kind:"model.delta",text:"late"});assert.equal(changes.length,count);
});
test("tool boundaries reconcile without joining distinct model turns",t=>{
  t.mock.timers.enable({apis:["setTimeout"]});let wire,latest;
  const observer=observeRun({runId:"r",projectId:"p",source:()=>wire={close(){}},onSync:()=>{},onChange:value=>latest=value});
  const emit=frame=>wire.onmessage({data:JSON.stringify(frame)});
  emit({kind:"model.delta",action_id:"first",attempt_id:"u1",attempt_position:1,sequence:1,text:"first"});emit({kind:"tool.observed",tool:"files.read",isError:false});t.mock.timers.tick(80);
  assert.equal(latest.text,"first");assert.match(latest.note,/files.read/);
  emit({kind:"event",event:{run_id:"r",position:2,kind:"model.started",data:{action_id:"second",attempt_id:"u2"}}});
  emit({kind:"model.delta",action_id:"second",attempt_id:"u2",attempt_position:2,sequence:1,text:"second"});
  emit({kind:"model.delta",action_id:"first",attempt_id:"u1",attempt_position:1,sequence:2,text:"old tail"});
  t.mock.timers.tick(80);assert.equal(latest.text,"second");observer.close();
});

test("hydrate buffers deltas, pins every page and discards duplicates",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});let wire,latest,resolve;const reads=[];
  const observer=observeRun({runId:"r",projectId:"p",source:()=>wire={close(){}},onSync:()=>{},onChange:value=>latest=value,
    readResponse:async params=>{reads.push(params);if(reads.length===1)return await new Promise(done=>resolve=done);return {...snapshot,text:"B",next_offset:null};}});
  const emit=frame=>wire.onmessage({data:JSON.stringify(frame)});
  const snapshot={available:true,action_id:"a",attempt_id:"u",attempt_position:1,sequence:2,version:"live:u:2",status:"streaming",text:"A",next_offset:1};
  wire.onopen();
  emit({kind:"model.delta",action_id:"a",attempt_id:"u",attempt_position:1,sequence:2,text:"B"});
  emit({kind:"model.delta",action_id:"a",attempt_id:"u",attempt_position:1,sequence:3,text:"C"});
  resolve(snapshot);await new Promise(setImmediate);t.mock.timers.tick(80);
  assert.equal(latest.text,"ABC");assert.equal(reads[1].version,"live:u:2");assert.equal(reads[1].attempt_id,"u");observer.close();
});

test("a gap reads exactly that attempt and an obsolete connection cannot overwrite it",async t=>{
  t.mock.timers.enable({apis:["setTimeout"]});let wire,latest;const reads=[],pending=[];
  const observer=observeRun({runId:"r",projectId:"p",source:()=>wire={close(){}},onSync:()=>{},onChange:value=>latest=value,
    readResponse:params=>{reads.push(params);return new Promise(resolve=>pending.push(resolve));}});
  const emit=(sequence,text)=>wire.onmessage({data:JSON.stringify({kind:"model.delta",action_id:"a",attempt_id:"u",attempt_position:1,sequence,text})});
  emit(1,"A");emit(3,"C");assert.equal(reads[0].action_id,"a");assert.equal(reads[0].attempt_id,"u");
  wire.onerror();t.mock.timers.tick(250);wire.onopen();
  pending[1]({available:true,action_id:"a",attempt_id:"u",attempt_position:1,sequence:3,status:"streaming",text:"ABC",next_offset:null});
  await new Promise(setImmediate);
  pending[0]({available:true,action_id:"a",attempt_id:"u",attempt_position:1,sequence:1,status:"streaming",text:"obsolete",next_offset:null});
  await new Promise(setImmediate);t.mock.timers.tick(80);assert.equal(latest.text,"ABC");observer.close();
});

test("progress reconnects from the durable cursor and stops after five failures",t=>{
  t.mock.timers.enable({apis:["setTimeout"]});
  const wires=[];let latest;
  const observer=observeRun({runId:"r",projectId:"p",onSync:()=>{},onChange:value=>latest=value,
    source:url=>{const wire={url,close(){this.closed=true;}};wires.push(wire);return wire;}});
  wires[0].onopen();
  wires[0].onmessage({data:JSON.stringify({kind:"event",event:{run_id:"r",position:12,kind:"model.started",data:{action_id:"a",attempt_id:"u"}}})});
  for(let i=0;i<5;i++){
    wires.at(-1).onerror();
    assert.equal(latest.note,"正在重连");
    t.mock.timers.tick(250*2**i);
    assert.match(wires.at(-1).url,/after=12/);
  }
  wires.at(-1).onerror();t.mock.timers.tick(8000);
  assert.equal(wires.length,6);assert.match(latest.note,/重连未成功/);
  assert.ok(wires.every(wire=>wire.closed));observer.close();
});

test("model reconnect shows its status and keeps the original partial output until new text arrives",t=>{
  t.mock.timers.enable({apis:["setTimeout"]});let wire,latest;
  const observer=observeRun({runId:"r",projectId:"p",source:()=>wire={close(){}},onSync:()=>{},onChange:value=>latest=value});
  const emit=frame=>wire.onmessage({data:JSON.stringify(frame)});
  const fact=(position,kind,data)=>emit({kind:"event",event:{run_id:"r",position,kind,data}});
  const original={action_id:"a",attempt_id:"first"};
  const next={action_id:"a",attempt_id:"second"};
  emit({kind:"model.delta",...original,attempt_position:1,sequence:1,text:"partial"});
  fact(2,"model.reconnecting",{...original,attempt:1,limit:5});
  assert.equal(latest.note,"正在重连");
  fact(3,"model.started",{...next,reconnect:{attempt:1,limit:5}});t.mock.timers.tick(80);
  assert.equal(latest.previous.text,"partial");assert.equal(latest.note,"正在重连");
  emit({kind:"model.delta",...next,attempt_position:3,sequence:1,text:"replacement"});
  assert.equal(latest.text,"replacement");assert.doesNotMatch(latest.note,/重连/);observer.close();
});

test("stable Markdown blocks match full rendering across every token boundary",()=>{
  const text="# Title\n\nParagraph **bold**.\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n\n```js\nconst a = 1;\n\n// blank inside fence\n```\n\n- one\n- two\n\n> quote\n> next\n\nTail <script>\n";
  for(const width of [1,2,7,79,text.length]){
    const projection=new MarkdownBlocks(),blocks=[];let value;
    for(let end=width;end<text.length+width;end+=width){value=projection.update(text.slice(0,end));blocks.push(...value.blocks.map(item=>item.html));}
    assert.equal([...blocks,markdown(value.tail)].filter(Boolean).join("\n"),markdown(text));
    assert.equal(projection.update("replacement").reset,true);
  }
});
test("overview keeps task entry points without the redundant hero",()=>{
  const state={agents:[],instances:[],runs:[{id:"r",agent_id:"worker",state:"waiting",goal:"# Review",instance_name:"Worker",created_at:0}],artifacts:[],summary:{},projects:[],sessions:[],openTabs:[],page:"overview"};
  const html=overview(state);
  assert.doesNotMatch(html,/workspace-brief|next-step|查看任务/);
  assert.doesNotMatch(html,/建立工作流/);
  assert.match(html,/选择角色/);
  assert.equal((html.match(/data-run="r"/g)||[]).length,2);
  assert.equal((shell(state).match(/data-page="workflows"/g)||[]).length,1);
  assert.equal((shell(state).match(/data-action="search"/g)||[]).length,1);
});


test("Agent entries always offer a conversation and a separate settings gear",()=>{
  const html=agentCards({agents:[{definition:{id:"worker",name:"Worker",enabled:false,description:"",model:{},execution:{program:[]},instructions:{system:""}}}],instances:[]});
  assert.match(html,/data-agent-chat="worker"/);assert.match(html,/data-configure-agent="worker"/);
  assert.doesNotMatch(html,/完成配置/);
});

test("history attributes model user turns to the actual responder",()=>{
  const render=source=>conversationItemHTML(conversationItems([{id:"reply",role:"user",text:"**Ready**",created_at:1,source}])[0]);
  for(const [source,label] of [[{kind:"external",name:"Research <A>"},"Research &lt;A&gt;"],[{kind:"external"},"外部 Agent"],[{kind:"instance"},"协作 Agent"],[{kind:"application",name:"Review app"},"Review app"],[{kind:"workflow",workflow_run_id:"run",node_id:"step"},"工作流"]]){
    const html=render(source);
    assert.ok(html.includes(label));assert.match(html,/from-agent/);assert.doesNotMatch(html,/你 ·/);
    assert.match(html,/<strong>Ready<\/strong>/);
  }
  assert.match(render({kind:"external",name:"Research"}),/外部 Agent<\/oea-label> · Research/);
  assert.match(render({kind:"user",name:"client"}),/你 · 用户/);
  assert.match(render({kind:"user",name:"client"}),/from-user/);
  for(const source of [undefined,null,{}]){
    assert.match(render(source),/来源未记录/);assert.doesNotMatch(render(source),/你 ·/);
  }
  assert.match(render({kind:"continuation"}),/继续执行输入 · 来源未记录/);
});

test("archived architecture instructions fold into activity without impersonating the user",()=>{
  const items=conversationItems([{id:"tool",role:"assistant",run_id:"r",text:null,action_id:"action"},
    {id:"instruction",role:"user",run_id:"r",text:"**Node guidance**",source:{kind:"architecture"}},
    {id:"answer",role:"assistant",run_id:"r",text:"Done"}]);
  assert.equal(items.length,2);assert.equal(items[0].entries.length,2);
  const html=conversationItemHTML(items[0]);
  assert.match(html,/来源：架构节点指令/);assert.match(html,/<strong>Node guidance<\/strong>/);
  assert.doesNotMatch(html,/from-user|你 ·/);
});

test("context ring uses the model window and distinguishes estimates and missing capacity",async()=>{
  const {contextMeterHTML}=await import("../src/oea/web/static/conversation.mjs");
  const usage={input_tokens:32000,input_limit_tokens:64000,context_window_tokens:128000};
  assert.match(contextMeterHTML(usage),/stroke-dasharray="25 100"/);
  assert.match(contextMeterHTML({...usage,estimated:true}),/About 25%/);
  assert.doesNotMatch(contextMeterHTML({...usage,context_window_tokens:null}),/\d%|class="meter-fill"/);
  assert.match(contextMeterHTML(null),/No input recorded/);
});

test("task details show the result, the needed decision and a truncated goal notice",async()=>{
  const {taskDetailHTML}=await import("../src/oea/web/static/runs.mjs");
  const html=taskDetailHTML({id:"private-task",state:"waiting",created_at:1,
    display:{title:"Review"},goal:"Decide whether to publish.",goal_truncated:true,
    wait:{mode:"human",kind:"input",prompt:"Publish this version?"},
    actions:[{id:"private-action",name:"internal-tool",state:"completed"}]},
    {},{text:"**Draft ready**"},"project");
  assert.match(html,/<strong>Draft ready<\/strong>/);
  assert.match(html,/Publish this version\?/);
  assert.match(html,/Open the conversation to read the full goal/);
  assert.match(html,/data-reply/);
  assert.doesNotMatch(html,/private-task|private-action|internal-tool|receipts/);
});

test("task details keep confirmation bindings and explain saved failure causes without exposing raw errors",async()=>{
  const {taskDetailHTML}=await import("../src/oea/web/static/runs.mjs");
  const run={state:"needs_review",created_at:1,
    error:{code:"RUN_FAILED",diagnostic:{reason:"MODEL_OUTPUT_LIMIT_REQUIRED"},safe_message:"Internal failure detail"},
    actions:[{id:"review-1",name:"exec_command",state:"needs_review"}]};
  const html=taskDetailHTML(run,null,null,"project");
  assert.match(html,/最大输出 token 数/);
  assert.match(html,/data-confirm="review-1"/);
  assert.match(html,/确认执行结果/);
  assert.doesNotMatch(html,/exec_command|Internal failure detail|MODEL_OUTPUT_LIMIT_REQUIRED/);
  const unknown=taskDetailHTML({...run,error:{code:"UNKNOWN",safe_message:"Internal failure detail"}},null,null,"project");
  assert.match(unknown,/打开对话查看原因/);
  assert.doesNotMatch(unknown,/Internal failure detail/);
});

test("resuming only refreshes the model when explicitly selected",async()=>{
  const {resumeParameters}=await import("../src/oea/web/static/runs.mjs");
  const values=new FormData();
  values.set("input","");
  values.set("max_steps","");
  const original={run_id:"saved-task",idempotency_key:"resume-key"};
  assert.deepEqual(resumeParameters("saved-task","resume-key",values),original);
  values.set("refresh_model","on");
  values.set("input","Continue with the updated configuration");
  values.set("max_steps","24");
  assert.deepEqual(resumeParameters("saved-task","resume-key",values),{
    ...original,refresh_model:true,input:"Continue with the updated configuration",execution_limits:{max_steps:24}
  });
});
