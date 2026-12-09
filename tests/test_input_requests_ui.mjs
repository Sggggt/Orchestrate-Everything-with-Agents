import test from "node:test";
import assert from "node:assert/strict";
import {handoffContent,loadInputRequests,renderInputPanel} from "../src/oea/web/static/input-requests.mjs";

test("human request tabs read every page in the selected project",async()=>{
  const cursors=[];
  const app={state:{project:{id:"project"}},rpc:async(method,params)=>{
    assert.equal(method,"inputs.list");
    assert.equal(params.mode,"human");assert.equal(params.project_id,"project");
    cursors.push(params.cursor);
    return {items:[{id:String(params.cursor)}],cursor:params.cursor===0?32:null};
  }};
  await loadInputRequests(app);
  assert.deepEqual(cursors,[0,32]);assert.deepEqual(app.state.inputRequests.map(row=>row.id),["0","32"]);
});

test("reply retries reuse the key and preserve the original request",async()=>{
  const calls=[],editor={value:"User reply"},button={},form={querySelector:tag=>tag==="textarea"?editor:button};
  const root={dataset:{},isConnected:true,querySelector:()=>form};
  let fail=true,refreshed=0;
  const app={state:{project:{id:"project"}},inputError:()=>{},refreshInputs:async()=>{refreshed++;},
    rpc:async(method,params)=>{
      if(method==="inputs.get")return {prompt:"Question",handoff:[{title:"Author",step_id:"internal-step",result:{output:"Previous answer",version:"internal-version"}}]};
      assert.equal(method,"inputs.reply");calls.push(params);
      if(fail){fail=false;throw new Error("Connection interrupted");}
    }};
  await renderInputPanel(app,root,{id:"original",prompt:"Question"});
  assert.match(root.innerHTML,/Previous answer/);assert.doesNotMatch(root.innerHTML,/internal-version|internal-step/);
  editor.oninput();
  await form.onsubmit({preventDefault(){}});
  await form.onsubmit({preventDefault(){}});
  assert.deepEqual(calls[1],calls[0]);assert.equal(calls[0].request_id,"original");
  assert.equal(calls[0].input,"User reply");assert.equal(refreshed,1);
});

test("handoff presents parallel results with Markdown, business fields and published files",()=>{
  const html=handoffContent({outputs:[{run_id:"private-run",instance_id:"private-instance",state:"completed",
    text:"**Original result**",data:{state:"approved",amount:0},artifacts:[{id:"file-id",name:"result.txt"}]},
    {custom:"Original business field",run_id:"business identifier"}]},"project");
  assert.match(html,/<strong>Original result<\/strong>/);
  for(const value of ["第 1 项","第 2 项","approved","amount","result.txt","/api/artifacts/file-id/content?project_id=project","Original business field","business identifier"])assert.ok(html.includes(value),value);
  assert.doesNotMatch(html,/private-run|private-instance|completed/);
});


test("human reply locks and releases the ordinary composer without changing its draft",async()=>{
  const {setConversationInputLock,conversationWaitLabel}=await import("../src/oea/web/static/conversation.mjs");
  const editor={value:"Unsent original draft"},upload={},composer={classList:{toggle(){}}};
  const root={querySelector:selector=>selector==="#composer"?composer:upload};
  for(const pendingHuman of [true,false]){
    setConversationInputLock(root,editor,{pendingHuman,removed:false});
    assert.equal(editor.readOnly,pendingHuman);
    assert.equal(upload.disabled,pendingHuman);
    assert.equal(editor.value,"Unsent original draft");
  }
  for(const [wait,label] of [[{kind:"input",mode:"human"},"等待你回复"],[{kind:"input",mode:"agent"},"等待回复中"],[{kind:"runs"},"等待子任务完成"],[{kind:"confirmation"},"等待核对确认"]]){
    assert.equal(conversationWaitLabel({state:"waiting",wait}),label);
  }
});

test("a question stays unread until its panel is displayed to a visible reader",async t=>{
  const {markVisibleRequest}=await import("../src/oea/web/static/input-requests.mjs");
  const old=globalThis.document;
  t.after(()=>{if(old===undefined)delete globalThis.document;else globalThis.document=old;});
  globalThis.document={visibilityState:"hidden",querySelector:()=>null};
  const request={id:"waiting",state:"pending",unread:true};
  const root={isConnected:true,dataset:{request:"waiting",displayed:"waiting"}};
  const calls=[];
  const app={state:{project:{id:"project"},inputRequests:[request]},refreshFrame(){},
    rpc:async(method,params)=>calls.push([method,params])};
  await markVisibleRequest(app,root);
  globalThis.document.visibilityState="visible";
  root.dataset.displayed="earlier";
  await markVisibleRequest(app,root);
  assert.equal(calls.length,0);
  root.dataset.displayed="waiting";
  await markVisibleRequest(app,root);
  await markVisibleRequest(app,root);
  assert.deepEqual(calls,[["inputs.mark_read",{request_id:"waiting",project_id:"project"}]]);
  assert.equal(request.state,"pending");
  assert.equal(request.unread,false);
  app.rpc=async()=>({items:[{...request,unread:true}],cursor:null});
  await loadInputRequests(app);
  assert.equal(app.state.inputRequests[0].unread,false);
});
