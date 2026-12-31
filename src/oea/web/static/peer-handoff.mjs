import { $, icon, escape as e, rpc, dateMarkup } from "./ui.mjs";
import { label, uiText as t, uiAttr } from "./preferences.mjs";
import { action, failure, skeleton } from "./peer-ui.mjs";
import { reviewButton } from "./git-review.mjs";
import { drawApproval, messageRow } from "./provider-thread.mjs";
import { atLatest, followReader, latestButton, watchEarlier } from "./history-window.mjs";
import { readHistory, updateHistory } from "./peer-pages.mjs";

const key=()=>crypto.randomUUID().replaceAll("-","");

export function mountHandoff(app,button,link,reload){
  button.hidden=!link.handoff;
  button.innerHTML=t("收回控制","Take back control");
  button.onclick=()=>action(button,async()=>{
    await rpc("peers.reclaim_provider",{link_id:link.id});
    await reload();
  },null);
}

function programName(app,link){
  const devices=app.state.peerList,id=link.program_peer_id;
  return devices.peer_id===id?label("本机","This computer"):
    devices.items.find(row=>row.peer_id===id)?.display_name||label("其他电脑","Another computer");
}

export function handoffButton(app,link,index,selected){
  return `<button class="btn peer-handoff-link ${selected?"primary":""}" data-handoff="${index}">
    <span>${icon("chat")}${e(link.display_name)}</span>
    <small>${e(programName(app,link))} · ${dateMarkup(link.created_at)}</small></button>`;
}

export function renderHandoff(app,box,{p,session,link,thread,signal,refresh}){
  const scope={project_id:p.project_id,session_id:session.id,link_id:link.id};
  const product={id:link.provider_id,name:link.display_name};
  box.innerHTML=`<section class="peer-card peer-handoff">
    <header class="peer-row">
      <div class="native-title"><strong>${e(product.name)}</strong>
        <small>${t("运行于 {0} · 工作于 {1}","Runs on {0} · Works on {1}",programName(app,link),p.display_name)}</small></div>
      <button type="button" class="btn" data-take hidden></button>
    </header>
    <div class="handoff-feed">
      <button type="button" class="btn" data-earlier hidden>${t("加载更早消息","Load earlier messages")}</button>
      <div class="native-log" role="log">${skeleton()}</div>
    </div>
    <button class="btn" type="button" data-jump hidden>${t("回到最新","Jump to latest")}</button>
    <div class="native-approval" hidden></div>
    <small role="status" data-status></small>
    <form data-composer hidden>
      <textarea rows="3" maxlength="65536" data-compose ${uiAttr("placeholder","输入消息","Write a message")}></textarea>
      <div class="peer-row">
        <button type="button" class="btn" data-stop hidden>${t("停止","Stop")}</button>
        <button type="submit" class="btn primary">${icon("send")}${t("发送","Send")}</button>
      </div>
    </form>
  </section>`;
  const find=selector=>$(selector,box);
  const log=find(".native-log"),feed=find(".handoff-feed"),earlier=find("[data-earlier]");
  const pane=find(".native-approval"),status=find("[data-status]"),control=find("[data-take]");
  const form=find("[data-composer]"),input=find("textarea"),submit=find("[type=submit]"),stop=find("[data-stop]");
  const updateJump=latestButton(feed,find("[data-jump]"));
  let state,reading,again=false,painted=false;
  const call=(op,args={},idempotency_key,abort=signal)=>rpc("peers.request",{
    peer_id:p.peer_id,operation:"handoff."+op,params:{...scope,...args},idempotency_key
  },abort);
  const history=cursor=>readHistory(before=>call("history",before==null?{}:{cursor:before}),cursor,signal);
  const change=(op,args={},intent=key())=>call(op,{...args,revision:state.revision},intent);
  const review=reviewButton({input,read:(args,abort)=>
    call("review",{...args,revision:state.revision},undefined,AbortSignal.any([abort,signal]))});
  signal.addEventListener("abort",()=>review.dismiss?.(),{once:true});
  stop.before(review);
  const mine=()=>state?.control==="self"&&!session.archived;
  function composer(){
    form.hidden=!mine();
    if(form.hidden)review.dismiss?.();
    input.readOnly=!mine()||!!thread.pending;
    submit.disabled=input.readOnly||!input.value.trim()||["running","waiting"].includes(state?.state);
  }
  function paint(page,older=false){
    const restore=followReader(feed,"[data-id]",older);
    updateHistory(thread,page,older);
    earlier.hidden=thread.cursor==null;
    if(!older)state=page;
    log.replaceChildren(...thread.messages.map(item=>{
      const row=messageRow(item,product);
      row.dataset.id=item.id;
      return row;
    }));
    if(state.live)log.append(document.createTextNode(state.live));
    if(!log.childNodes.length)log.innerHTML=`<p>${t("暂无消息","No messages")}</p>`;
    control.hidden=!!session.archived;
    control.disabled=state.control==="other";
    control.classList.toggle("primary",state.control==="available");
    control.innerHTML=mine()?t("交还控制","Release control"):control.disabled?
      t("其他设备控制中","In use on another device"):t("接管对话","Take control");
    stop.hidden=!link.can_stop||!["running","waiting"].includes(state.state);
    if(stop.hidden)thread.stopKey=null;
    const pending=mine()&&state.pending?.find(item=>item.questions?.length);
    pane.hidden=!pending;
    drawApproval(pane,pending,async({request_id,answers})=>{
      await change("answer",{request_id,answers});await load();
    },{answerOnly:true});
    status.innerHTML=state.waiting_for_owner?t("等待运行设备确认","Waiting for the host computer to confirm"):
      state.state==="running"?t("正在运行","Running"):state.state==="interrupted"?t("已停止","Stopped"):
      session.archived?t("已归档 · 只读","Archived · Read only"):"";
    status.hidden=!status.innerHTML;
    composer();
    if(painted)restore();else feed.scrollTop=thread.top??feed.scrollHeight;
    if(!painted&&matchMedia("(max-width:720px)").matches)box.scrollIntoView({block:"start"});
    painted=true;updateJump();
  }
  async function load(){
    if(reading){again=true;return;}
    reading=(async()=>{
      do{
        again=false;
        const page=await history();
        if(!signal.aborted)paint(page);
      }while(again&&!signal.aborted);
    })();
    try{await reading;}
    catch(error){
      if(signal.aborted)return;
      state=null;composer();control.hidden=pane.hidden=true;
      if(["NOT_FOUND","PERMISSION_DENIED","PEER_OFFLINE"].includes(error.code)){
        thread.messages=[];thread.cursor=null;
        log.replaceChildren();refresh();
      }else{
        status.hidden=false;
        status.innerHTML=t("暂时无法同步对话，请刷新。","Couldn’t sync. Refresh to try again.");
      }
    }finally{reading=null;}
  }
  feed.addEventListener("scroll",()=>{if(painted)thread.top=atLatest(feed)?null:feed.scrollTop;},{passive:true});
  watchEarlier(feed,()=>earlier,()=>thread.cursor);
  earlier.onclick=()=>action(earlier,async()=>{
    const cursor=thread.cursor,page=await history(cursor);
    if(!signal.aborted&&cursor===thread.cursor&&state)paint(page,true);
  },null);
  input.value=thread.draft;
  input.oninput=()=>{thread.draft=input.value;thread.intent=key();composer();};
  input.onkeydown=event=>{
    if(!event.isComposing&&event.key==="Enter"&&!event.shiftKey&&!event.altKey){
      event.preventDefault();if(!submit.disabled)form.requestSubmit();
    }
  };
  control.onclick=async()=>{
    const op=mine()?"release":"take";
    await action(control,()=>change(op),null);
    await load();
    if(op==="take"&&mine())input.focus();
  };
  stop.onclick=async()=>{
    await action(stop,()=>change("stop",{},thread.stopKey??=key()),null);
    await load();
  };
  form.onsubmit=async event=>{
    event.preventDefault();
    if(!mine()||submit.disabled)return;
    const intent=thread.intent;
    thread.pending=true;composer();
    try{
      const result=await change("send",{text:thread.draft},intent);
      if(result.status==="delivered"&&intent===thread.intent){
        thread.draft=input.value="";thread.intent=key();
      }else if(result.status==="uncertain")failure({code:"UNCERTAIN"});
    }catch(error){failure(error);}
    finally{thread.pending=false;composer();}
    await load();
  };
  app.refreshHandoff=load;
  load();
}
