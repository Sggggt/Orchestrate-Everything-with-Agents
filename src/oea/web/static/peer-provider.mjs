import { $, icon, element, escape as e, modal, notify, rpc, dateMarkup } from "./ui.mjs";
import { label, message, uiText as t, uiAttr } from "./preferences.mjs";
import { action, deviceBadge, failure, skeleton } from "./peer-ui.mjs";
import { closeProvider, openProvider, productIcon, showProviders } from "./provider-tabs.mjs";
import { childPanel } from "./subagents.mjs";
import { atLatest, followReader, latestButton, watchEarlier } from "./history-window.mjs";
import { readHistory, updateHistory } from "./peer-pages.mjs";
import { attachImages, openImage } from "./composer-images.mjs";
import { drawApproval, messageRow } from "./provider-thread.mjs";
import { settingsDialog, workspaceDialog } from "./projection-settings.mjs";
import { reviewButton } from "./git-review.mjs";
import { mountHandoff } from "./peer-handoff.mjs";

const key=()=>crypto.randomUUID().replaceAll("-","");
const operation=(link,action,params={},idempotency_key=key(),signal)=>rpc("peers.provider_action",{
  link_id:link.id,action,params,...(["history","children","child_history","controls"].includes(action)?{}:{idempotency_key})},signal);

const reasons={
  unsupported:["程序暂不支持跨机工作","This app does not support working across computers"],
  upgrade_required:["请先更新运行设备上的程序","Update the app on the host computer"],
  offline:["运行设备已离线","Host computer offline"],
  incompatible:["请在运行电脑上恢复原客户端和插件版本，或查看已同步的历史后新建对话。","Restore the original app and plugin on the host computer, or review synced history and start a new chat."],
  login_required:["请在运行设备上登录原账号","Sign in to the original account on the host computer"],
  signed_out:["会话已登出","Signed out"],
  missing:["程序不可用或已停止共享","App unavailable or no longer shared"]
};
const reasonText=code=>t(...(reasons[code]||reasons.unsupported));
export const canProject=tool=>tool?.workspace_protocol===1&&tool.available===true;
const findTool=(s,link)=>s.peerCatalog?.providers.find(p=>p.provider_id===link.provider_id&&p.peer_id===link.peer_id);
const findDevice=(s,link)=>s.peerList?.items.find(p=>p.peer_id===link.peer_id);
const toolName=(s,link)=>findTool(s,link)?.name||link.tool_name||label("其他 Agent","Other agent");

export function showProjection(app,link){
  const s=app.state,title=toolName(s,link);
  return openProvider(app,{id:link.provider_id,name:title,device:findDevice(s,link)||link},{...link,title,login_id:link.id});
}

export function projectedDirectory(app,root){
  const s=app.state,devices=s.peerList?.items.filter(p=>p.kind==="desktop"&&["active","paused"].includes(p.state))||[];
  const providers=s.peerCatalog?.providers||[],scope={session_id:s.session.id,project_id:s.project.id};
  const group=element(`<section class="peer-column"></section>`);
  const local=$(".provider-products",root);
  local.before(group);
  const links=element('<div class="peer-column"></div>');
  local.after(links);
  const localList=$(".provider-recent",root);
  let selected="",records=[];
  app.onPeerChange=()=>{
    if(!group.isConnected)return;
    group.remove();links.remove();
    local.hidden=localList.hidden=localList.previousElementSibling.hidden=false;
    s.projectionHost=selected;
    projectedDirectory(app,root);
  };
  const hosts=devices.filter(d=>providers.some(p=>p.peer_id===d.peer_id));
  function showLinks(){
    const subset=records.filter(link=>selected?link.peer_id===selected:!hosts.some(d=>d.peer_id===link.peer_id&&d.online));
    links.hidden=!subset.length;
    if(!subset.length){links.replaceChildren();return;}
    links.innerHTML=`<h2>${selected?t("对话","Chats"):t("其他电脑上的对话","Chats on other computers")}</h2>${subset.map((link,i)=>
      `<button class="btn" data-link="${i}">${deviceBadge(findDevice(s,link)||link)}${e(toolName(s,link))}
        ${link.created_at?dateMarkup(link.created_at):""}
        ${canProject(link)?"":t("历史","History")}</button>`).join("")}`;
    for(const b of links.querySelectorAll("button"))b.onclick=()=>showProjection(app,subset[b.dataset.link]);
  }
  links.hidden=true;
  if(hosts.length){
    const chooser=element(`<div class="peer-row"><strong>${t("选择运行设备","Run on")}</strong>
      <button class="btn" aria-pressed="true" data-host="">${t("本机","This computer")}</button>
      ${hosts.map(d=>
        `<button class="btn" data-host="${e(d.peer_id)}" aria-label="${e(d.display_name)}" aria-pressed="false" ${d.online?"":"disabled"}>${deviceBadge(d)}</button>`).join("")}
    </div>`);
    const options=element('<div class="peer-column"></div>');
    group.append(chooser,options);
    for(const button of chooser.querySelectorAll("[data-host]"))button.onclick=()=>{
      const id=button.dataset.host;
      for(const b of chooser.querySelectorAll("button"))b.setAttribute("aria-pressed",String(button===b));
      selected=id;
      local.hidden=!!id;
      localList.hidden=!!id;
      localList.previousElementSibling.hidden=!!id;
      showLinks();
      if(!id){options.replaceChildren();return;}
      const tools=providers.filter(p=>p.peer_id===id);
      options.innerHTML=`<div class="peer-row">
        ${tools.map((tool,i)=>`<button class="btn" data-new="${i}" ${s.session.archived||!canProject(tool)?"disabled":""}>${icon("plus")}${e(tool.name)}
          ${canProject(tool)?"":reasonText(tool.reason)}</button>`).join("")}</div>`;
      for(const b of options.querySelectorAll("[data-new]")){
        const tool=tools[b.dataset.new];
        b.onclick=()=>workspaceDialog(s.project,hosts.find(d=>d.peer_id===id).display_name,tool.name,null,async (config,signal)=>{
          const link=await rpc("peers.project_provider",{...scope,peer_id:id,provider_id:tool.provider_id,...config});
          if(!signal.aborted&&s.page==="providers"&&s.project?.id===scope.project_id&&s.session?.id===scope.session_id)
            await showProjection(app,link);
        },tool.disabled);
      }
    };
    const host=[...chooser.querySelectorAll("[data-host]")].find(b=>b.dataset.host===s.projectionHost&&!b.disabled);
    if(host)host.click();
  }
  s.projectionHost=null;
  rpc("peers.projected_providers",scope).then(({items})=>{
    if(!links.isConnected)return;
    records=items;
    showLinks();
  }).catch(failure);
}

export function renderProjection(app,root){
  const s=app.state,tab=s.providerTab,{thread:link,product,draft}=tab;
  const archived=!!s.session.archived,call=(...args)=>operation(link,...args);
  const supports=id=>(findTool(s,link)?.capabilities||link.capabilities||[]).includes(id);
  const transcript=tab.transcript??={messages:[]};
  let read,children,dialog,optionsDialog,photos,painted=false,active=true,canWrite=false;
  root.className="provider-thread";
  root.dataset.presentation=product.presentation||"workspace";
  root.innerHTML=`<header class="native-header">
    <button class="icon-btn" data-back ${uiAttr("aria-label","返回对话列表","Back to conversations")}>${icon("chevron")}</button>
    <div class="native-title"><strong>${e(product.name)}</strong><div class="projection-host" data-host></div></div>
    <button class="btn" data-reclaim hidden></button>
    <button class="btn" data-children hidden></button>
    <button class="btn" data-join hidden></button>
    <details class="context-menu native-actions">
      <summary ${uiAttr("aria-label","更多操作","More actions")}>${icon("more")}</summary>
      <div class="context-menu-panel">
        <button data-refresh>${icon("refresh")}${t("刷新","Refresh")}</button>
        <button data-login hidden></button>
        <button class="danger-text" data-remove ${archived?"hidden":""}>${icon("trash")}${t("删除对话","Delete conversation")}</button>
      </div>
    </details>
  </header>
  <div class="native-scroll"><div class="native-column">
    <button class="btn" data-earlier hidden>${t("更早消息","Load earlier messages")}</button>
    <div class="native-start" hidden>${productIcon(product)}<h2>${e(product.name)}</h2>
      <p>${t("今天想完成什么？","What would you like to work on?")}</p></div>
    <div class="native-log" role="log">${skeleton()}</div>
  </div></div>
  <div class="native-bottom"><button class="btn child-jump" type="button" hidden>${t("回到最新","Jump to latest")}</button>
    <div class="native-column"><div class="native-approval"></div><div role="status" class="native-status"></div>
      <form class="native-composer">
        <textarea rows="2" maxlength="65536" readonly ${uiAttr("placeholder","向 {0} 发送消息…","Message {0}…",product.name)}></textarea>
        <div class="native-tools"><div class="native-controls">
          <button type="button" class="btn" data-settings hidden>${icon("sliders")}${t("会话设置","Settings")}</button>
          <button type="button" class="btn" data-workspace ${link.workspace?"":"hidden"}>${icon("folder")}${t("工作环境","Workspace")}</button>
        </div><div class="native-submit">
          <button type="button" class="native-stop" data-stop hidden ${uiAttr("aria-label","停止","Stop")}><i></i></button>
          <button type="submit" class="native-send" disabled ${uiAttr("aria-label","发送","Send")}>${icon("arrow")}</button>
        </div></div>
      </form>
    </div>
  </div>`;
  const find=selector=>$(selector,root);
  const form=find("form"),input=find("textarea"),submit=find("[type=submit]"),stop=find("[data-stop]");
  const status=find(".native-status"),feed=find(".native-scroll"),log=find(".native-log"),approval=find(".native-approval");
  const earlier=find("[data-earlier]"),membership=find("[data-join]"),login=find("[data-login]"),settings=find("[data-settings]");
  const review=reviewButton({projectId:tab.project,input});
  find(".native-controls").append(review);
  const workspace=find("[data-workspace]");
  const updateLatest=latestButton(feed,find(".child-jump"));
  app.disposeProvider=()=>{
    active=false;read?.abort();children?.close();dialog?.();optionsDialog?.();review.dismiss?.();
    app.disposeProvider=null;app.onPeerChange=null;
  };
  feed.addEventListener("scroll",()=>{if(painted)tab.scroll=atLatest(feed)?null:feed.scrollTop;},{passive:true});
  feed.onclick=openImage;
  find("[data-back]").onclick=()=>{s.projectionHost=link.peer_id;showProviders(app);};
  find(".native-actions").addEventListener("click",event=>{if(event.target.closest("button"))find(".native-actions").open=false;});
  const row=item=>{
    const node=messageRow(item,product,tab.project);
    node.dataset.id=item.id;children?.decorate(node,item);return node;
  };
  function paintFeed(history,more=false){
    const restore=followReader(feed,"[data-id]",more);
    if(history)updateHistory(transcript,history,more);
    const items=transcript.messages;
    earlier.hidden=transcript.cursor==null;
    log.replaceChildren(...items.map(row));
    if(tab.live)log.append(document.createTextNode(tab.live));
    find(".native-start").hidden=!!(items.length||tab.live);
    if(painted)restore();else feed.scrollTop=tab.scroll??feed.scrollHeight;
    painted=true;updateLatest();
    children?.update(items);children?.refresh();
  }
  function paintInput(){
    input.readOnly=!canWrite||!!draft.pending;
    submit.disabled=input.readOnly||draft.uploading||(!draft.text.trim()&&!draft.images.length);
    photos?.paint();
  }
  function resize(){
    input.style.height="auto";
    input.style.height=Math.min(input.scrollHeight,192)+"px";
  }
  input.value=draft.text;resize();
  input.oninput=()=>{draft.text=input.value;draft.key=key();resize();paintInput();};
  input.onkeydown=event=>{
    if(!event.isComposing&&event.key==="Enter"&&!event.shiftKey&&!event.altKey){
      event.preventDefault();if(!submit.disabled)form.requestSubmit();
    }
  };
  function lock(){
    canWrite=false;
    children?.close();children=null;find("[data-children]").hidden=true;
    settings.hidden=membership.hidden=stop.hidden=approval.hidden=true;
    optionsDialog?.();optionsDialog=null;
    paintInput();
  }
  const historyPage=(cursor,signal)=>readHistory(before=>call("history",before==null?{}:{cursor:before},null,signal),cursor,signal);
  earlier.onclick=()=>action(earlier,async()=>{
    const {signal}=read;
    const page=await historyPage(transcript.cursor,signal);
    if(!signal.aborted)paintFeed(page,true);
  },null);
  watchEarlier(feed,()=>earlier,()=>transcript.cursor);
  async function load(){
    if(!active)return;
    read?.abort();
    const {signal}=read=new AbortController();
    const device=findDevice(s,link),tool=findTool(s,link);
    const online=device?.online&&device.state==="active";
    const ready=online&&canProject(tool)&&link.workspace_protocol===1&&!archived;
    const reason=!online?["revoked","blocked"].includes(device?.state)?"missing":"offline":
      !tool?"missing":link.workspace_protocol!==1?"upgrade_required":tool.reason;
    const name=device?.display_name||link.display_name;
    find("[data-host]").innerHTML=t("运行于 {0} · 工作于本机","Runs on {0} · Works on this computer",name);
    workspace.onclick=()=>{dialog=workspaceDialog(s.project,name,product.name,link,async summary=>{
      Object.assign(link,summary);
      await load();
    },link.disabled);};
    if(!ready)lock();
    login.hidden=!ready;
    status.innerHTML=archived?t("已归档 · 只读","Archived · Read-only"):ready?"":reasonText(reason);
    try{
      const history=await historyPage(null,signal);
      if(signal.aborted)return;
      if(history.projection)Object.assign(link,history.projection);
      const signedOut=link.state==="signed_out";
      mountHandoff(app,find("[data-reclaim]"),link,load);
      login.hidden=!ready||!!link.handoff||link.reason==="incompatible";
      find("[data-remove]").hidden=archived||!!link.handoff;
      workspace.disabled=archived;
      login.innerHTML=signedOut?t("恢复会话","Resume conversation"):t("登出会话","Sign out of conversation");
      canWrite=ready&&canProject(link)&&link.state==="active"&&!history.read_only&&!link.handoff;
      if(!canWrite){
        lock();
        if(link.handoff)status.innerHTML=t("由 {0} 控制","Controlled by {0}",link.handoff);
        else if(ready)status.innerHTML=reasonText(link.reason);
      }
      if(supports("images")&&!photos)photos=attachImages(form,input,stop,draft,tab.project,tab.session,paintInput);
      if(typeof history.joined==="boolean")link.joined=history.joined;
      membership.hidden=!canWrite;
      membership.innerHTML=link.joined?t("退出群聊","Leave group"):t("加入群聊","Join group");
      if(canWrite&&supports("children")&&!children)children=childPanel({button:find("[data-children]"),call,
        renderRow:item=>messageRow(item,product,tab.project)});
      if(history.waiting_for_owner&&canWrite)status.innerHTML=t("等待运行设备确认","Waiting for confirmation on the host computer");
      const pending=canWrite&&history.pending?.find(item=>item.questions?.length);
      approval.hidden=!pending;
      drawApproval(approval,pending,async({request_id,answers})=>{
        await call("answer",{request_id,answers});await load();
      },{answerOnly:true});
      stop.hidden=!canWrite||!supports("stop")||!["running","waiting"].includes(history.state);
      settings.hidden=!canWrite||!supports("controls");
      settings.disabled=["running","waiting"].includes(history.state);
      const allowed=tool?.allow_settings===true&&link.allow_settings===true;
      if(optionsDialog&&(!allowed||settings.hidden||settings.disabled)){optionsDialog();optionsDialog=null;}
      settings.onclick=()=>{optionsDialog=settingsDialog(call,allowed);};
      tab.live=history.live;
      paintFeed(history);
    }catch(error){
      if(signal.aborted)return;
      lock();
      login.innerHTML=link.state==="signed_out"?t("恢复会话","Resume conversation"):t("登出会话","Sign out of conversation");
      if(!painted)paintFeed();
      if(ready&&["PROVIDER_CHANGED","PROVIDER_UNSUPPORTED"].includes(error.code)){
        login.hidden=true;
        status.innerHTML=reasonText("incompatible");
      }else if(ready&&link.state==="signed_out")status.innerHTML=reasonText("signed_out");
      else if(ready)status.innerHTML=["PERMISSION_DENIED","NOT_FOUND"].includes(error.code)?reasonText("missing"):
        t("暂时无法同步对话，请刷新。","Couldn’t sync. Refresh to try again.");
    }
    paintInput();
  }
  app.onPeerChange=load;
  find("[data-refresh]").onclick=event=>action(event.currentTarget,load,null);
  membership.onclick=()=>action(membership,async()=>{
    Object.assign(link,await call(link.joined?"leave":"join"));await load();
  },null);
  form.onsubmit=async event=>{
    event.preventDefault();
    if(submit.disabled||!canWrite)return;
    const intent=draft.key,params={text:draft.text};
    if(draft.images.length)params.image_ids=draft.images.map(image=>image.id);
    draft.pending=true;paintInput();
    try{
      await action(submit,async()=>{
        const result=await call("send",params,intent.replaceAll("-",""));
        if(result?.status==="uncertain")return failure({code:"UNCERTAIN"});
        if(draft.key===intent){
          draft.text=input.value="";photos?.clear();draft.key=key();resize();
        }
      },null);
    }finally{draft.pending=false;}
    paintInput();await load();
  };
  stop.onclick=()=>action(stop,async()=>{await call("stop");await load();},["已请求停止","Stop requested"]);
  login.onclick=()=>action(login,async()=>{
    const resume=link.state==="signed_out";
    await call(resume?"resume":"logout");
    link.state=resume?"active":"signed_out";await load();
  });
  find("[data-remove]").onclick=()=>{
    const body=element(`<div class="peer-form"><p>${t("删除这条对话和对应的会话资料？","Delete this conversation and its session data?")}</p><button class="btn danger-text">${t("确认删除","Delete")}</button></div>`);
    const close=dialog=modal(message("删除对话","Delete conversation"),body);
    const intent=key();
    $("button",body).onclick=event=>action(event.currentTarget,async()=>{
      const result=await call("delete",{},intent);
      close();closeProvider(app,tab,{directory:true});
      notify(result.status==="queued_offline"?message("运行设备上线后将完成清理。","Cleanup will finish when the host reconnects."):message("已删除","Deleted"));
    },null);
  };
  load();
}
