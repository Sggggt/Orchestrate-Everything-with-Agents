import { message } from "./preferences.mjs";
// Attempt identities and sequence numbers reconcile transient text with receipts.
export const liveStates=new Set(["accepted","running"]);
const endings=new Set(["run.completed","run.failed","run.cancelled","run.needs_review","run.waiting"]);
const maxReconnects=5;

export function observeRun({runId,projectId,listeners,onChange,onSync,readResponse,source=url=>new EventSource(url)}){
  const state={text:"",previous:null,actionId:null,attemptId:null,attemptPosition:0,sequence:0,blockId:"content",note:message("正在连接执行进度…","Connecting to run progress…"),connected:false,run:null,saved:false};
  let stopped=false,position=0,timer=null,generation=0,hydration=null,wire=null,retryTimer=null,retries=0,connectionNote="",modelReconnect=null;
  const paint=()=>{clearTimeout(timer);timer=null;if(!stopped)onChange({...state,note:String(connectionNote||state.note)});};
  const schedule=()=>{if(timer===null)timer=setTimeout(paint,80);};
  const sync=()=>{if(!stopped)onSync();};
  function adopt(frame){
    if(!frame.action_id||!frame.attempt_id)return false;
    if(frame.attempt_id===state.attemptId&&frame.action_id===state.actionId)return true;
    if(frame.attempt_position<=state.attemptPosition)return false;
    const previous=frame.action_id===state.actionId?(state.text?{actionId:state.actionId,attemptId:state.attemptId,text:state.text}:state.previous):null;
    Object.assign(state,{actionId:frame.action_id,attemptId:frame.attempt_id,attemptPosition:frame.attempt_position,
      sequence:0,blockId:frame.block_id||"content",text:"",previous,saved:false});
    return true;
  }
  function delta(frame){
    if(!adopt(frame)||state.saved||frame.sequence<=state.sequence)return;
    if(frame.sequence!==state.sequence+1){hydrate({action_id:state.actionId,attempt_id:state.attemptId});return;}
    const first=!state.text;
    state.text+=frame.text;state.sequence=frame.sequence;state.note=message("正在输出…","Streaming…");modelReconnect=null;
    if(first)paint();else schedule();
  }
  async function hydrate(params={}){
    if(!readResponse||stopped||hydration)return;
    const pending={generation,frames:[],overflow:false};hydration=pending;
    try{
      let page=await readResponse({run_id:runId,...params,limit:16384}),text=page.text||"";
      const snapshot=page;
      while(page.next_offset!=null){
        if(stopped||pending.generation!==generation)return;
        page=await readResponse({run_id:runId,action_id:snapshot.action_id,attempt_id:snapshot.attempt_id,
          version:snapshot.version,offset:page.next_offset,limit:16384});
        text+=page.text;
      }
      if(stopped||pending.generation!==generation)return;
      if(snapshot.available&&adopt(snapshot)){
        if(!snapshot.unsaved_gap){
          state.text=text;state.sequence=snapshot.sequence??state.sequence;state.saved=snapshot.status==="saved";
        }
        state.note=modelReconnect|| (snapshot.unsaved_gap?message("临时正文尚无已保存回执 · 等待原请求结算","Waiting for the original request receipt"):state.saved?message("正在载入已保存的结果…","Loading the saved result…"):message("正在输出…","Streaming…"));
        paint();
      }
    }catch(error){
      if(!stopped&&pending.generation===generation){state.note=message("补读未完成 · {0}","Response read incomplete · {0}",error.message);paint();}
    }finally{
      if(hydration===pending)hydration=null;
      if(!stopped&&pending.generation===generation){
        if(pending.overflow)hydrate();
        else for(const frame of pending.frames)receive(frame);
      }
    }
  }
  function fact(value){
    if(stopped||value.run_id!==runId||value.position<=position)return;
    position=value.position;
    const data=value.data||{};
    if(value.kind==="model.started"&&data.purpose!=="summary"){
      if(adopt({...data,attempt_position:value.position})&&!state.text&&!state.saved){
        modelReconnect=data.reconnect?message("正在重连","Reconnecting"):null;
        state.note=modelReconnect||message("正在准备请求…","Preparing request…");schedule();
      }
    }
    const current=data.attempt_id===state.attemptId;
    if(value.kind==="model.reconnecting"&&(!state.attemptId||current)){
      modelReconnect=message("正在重连","Reconnecting");state.note=modelReconnect;paint();
    }
    if(current&&value.kind==="model.send_started"&&!state.text){state.note=modelReconnect||message("正在连接模型…","Connecting to the model…");schedule();}
    if(current&&value.kind==="model.response_received"&&!state.text){modelReconnect=null;state.note=message("已收到响应，等待内容…","Response received. Waiting for content…");schedule();}
    if(current&&(value.kind==="model.completed"||value.kind==="model.failed")){
      modelReconnect=null;
      state.note=value.kind==="model.failed"?message("本轮输出中断，正在读取已保存的结果","Output interrupted. Loading the saved result…"):message("正在整理执行结果…","Preparing the result…");paint();sync();
      hydrate({action_id:state.actionId,attempt_id:state.attemptId});
    }
    if(value.kind==="action.accepted"){state.note=data.tool?message("正在调用 {0}","Calling {0}",data.tool):message("正在调用工具","Calling a tool");paint();}
    if(value.kind.startsWith("run.")||value.kind.startsWith("action.")||value.kind==="command.settled")sync();
  }
  const listener=value=>receive({kind:"event",event:value});
  listeners?.add(listener);
  function connect(){
    const params=new URLSearchParams({run_id:runId,project_id:projectId});
    if(position)params.set("after",position);
    const stream=wire=source("/api/events?"+params);
    stream.onopen=()=>{
      if(stopped||wire!==stream)return;
      generation++;hydration=null;retries=0;connectionNote="";state.connected=true;state.note=modelReconnect||message("正在核对执行进度…","Checking run progress…");schedule();hydrate();
    };
    stream.onerror=()=>{if(!stopped&&wire===stream)disconnected();};
    stream.onmessage=event=>{if(wire===stream)receive(JSON.parse(event.data));};
  }
  function disconnected(){
    wire?.close();wire=null;generation++;hydration=null;state.connected=false;
    if(retries===maxReconnects){connectionNote=message("重连未成功 · 可重新打开对话查看回执","Reconnect failed. Reopen the conversation to view the receipt.");paint();return;}
    retries++;connectionNote=message("正在重连","Reconnecting");paint();
    retryTimer=setTimeout(()=>{retryTimer=null;connect();},250*2**(retries-1));
  }
  function receive(frame){
    if(stopped)return;
    if(hydration&&(frame.kind==="model.delta"||frame.kind==="event")){
      if(hydration.frames.length<4096)hydration.frames.push(frame);else hydration.overflow=true;
      return;
    }
    if(frame.kind==="event"){fact(frame.event);return;}
    if(frame.kind==="model.delta")delta(frame);
    else if(frame.kind==="tool.observed"){state.note=frame.command_session_id?(frame.state==="running"?message("命令仍在运行 · 已保存当前输出","Command running · output saved"):frame.state==="unknown"?message("命令状态待核对","Command status needs review"):frame.exit_code!=null?message("命令已退出 · 退出码 {0}","Command exited · code {0}",frame.exit_code):frame.stop_confirmed?message("命令已停止","Command stopped"):message("命令回执已保存","Command receipt saved")):frame.isError?message("工具返回错误 · {0}","Tool error · {0}",frame.tool):message("已运行 {0}","Ran {0}",frame.tool);paint();sync();}
    else if(frame.kind==="program.progress"){state.note=frame.text;schedule();}
    else if(frame.kind==="run.snapshot"){state.run=frame.run;schedule();sync();hydrate();}
    else if(frame.kind==="resync"){state.note=message("正在补读原响应…","Loading the original response…");schedule();hydrate();}
    else if(endings.has(frame.kind)){
      state.run=frame.run||{id:runId,state:frame.kind.slice(4)};
      connectionNote="";
      const count=state.run.error?.details?.reconnect_attempts;
      state.note=frame.kind==="run.completed"?message("正在载入已保存的结果…","Loading the saved result…"):count?message("重连未成功 · 请查看任务详情","Reconnect failed. See task details."):state.text||state.previous?message("本轮输出已结束 · 请在任务详情中核对回执","Output ended. Check the receipt in task details."):"";
      paint();sync();close();
    }else if(frame.kind==="host.closed"){
      disconnected();
    }
  }
  function close(){if(stopped)return;globalThis.document?.removeEventListener?.("oea-language-change",paint);stopped=true;generation++;hydration=null;wire?.close();wire=null;clearTimeout(timer);clearTimeout(retryTimer);listeners?.delete(listener);}
  globalThis.document?.addEventListener?.("oea-language-change",paint);
  connect();
  return {close};
}
