import { $, icon, element, escape as e, modal, notify, rpc } from "./ui.mjs";
import { message, uiText as t, uiAttr } from "./preferences.mjs";
import { action, deviceBadge, failure, skeleton } from "./peer-ui.mjs";
import { closeProvider, openProvider } from "./provider-tabs.mjs";
import { childPanel } from "./subagents.mjs";
import { followReader, latestButton } from "./history-window.mjs";
import { drawApproval, messageRow } from "./provider-thread.mjs";

const key=()=>crypto.randomUUID().replaceAll("-","");
const explain=()=>t("在所选电脑的独立文件夹内运行。","Runs in a separate folder on the selected computer.");
const operation=(link,action,params={},idempotency_key=key(),signal)=>rpc("peers.provider_action",{
  link_id:link.id,action,params,...(["history","children","child_history"].includes(action)?{}:{idempotency_key})},signal);

export function showProjection(app,link){
  const s=app.state;
  const title=s.peerCatalog.providers.find(p=>p.provider_id===link.provider_id&&p.peer_id===link.peer_id)?.name||link.provider_id;
  return openProvider(app,{id:link.provider_id,name:title,device:link},{...link,title,login_id:link.id});
}

export function projectedDirectory(app,root){
  const s=app.state,devices=s.peerList?.items.filter(p=>p.kind==="desktop"&&["active","paused"].includes(p.state))||[];
  if(!devices.length)return;
  const providers=s.peerCatalog.providers,scope={session_id:s.session.id,project_id:s.project.id};
  const group=element(`<section class="peer-column"></section>`);
  const local=$(".provider-products",root);
  local.before(group);
  const links=element('<div class="peer-column"></div>');
  local.after(links);
  const localList=$(".provider-recent",root);
  let selected="",records=[];
  function showLinks(){
    const subset=records.filter(link=>selected?link.peer_id===selected:!providers.some(p=>p.peer_id===link.peer_id&&devices.some(d=>d.peer_id===link.peer_id&&d.online)));
    links.hidden=!subset.length;
    if(!subset.length){links.replaceChildren();return;}
    links.innerHTML=`<h2>${selected?t("对话","Chats"):t("其他电脑上的对话","Chats on other computers")}</h2>${subset.map((link,i)=>
      `<button class="btn" data-link="${i}">${deviceBadge(link)}${e(providers.find(p=>p.peer_id===link.peer_id&&p.provider_id===link.provider_id)?.name||link.provider_id)}</button>`).join("")}`;
    for(const b of links.querySelectorAll("button"))b.onclick=()=>showProjection(app,subset[b.dataset.link]);
  }
  links.hidden=true;
  if(providers.length){
    const chooser=element(`<div class="peer-row"><strong>${t("选择运行设备","Choose device")}</strong>
      <button class="btn" aria-pressed="true" data-host="">${t("本机","This computer")}</button>
      ${devices.filter(d=>!d.online||providers.some(p=>p.peer_id===d.peer_id)).map(d=>
        `<button class="btn" data-host="${e(d.peer_id)}" aria-pressed="false" ${d.online?"":"disabled"}>${deviceBadge(d)}</button>`).join("")}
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
      options.innerHTML=`<strong>${t("选择工具","Choose tool")}</strong><p>${explain()}</p><div class="peer-row" data-lock>
        ${tools.map((tool,i)=>`<button class="btn" data-new="${i}" ${s.session.archived?"disabled":""}>${icon("plus")}${e(tool.name||tool.provider_id)}</button>`).join("")}</div>`;
      for(const b of options.querySelectorAll("[data-new]")){
        const idempotency_key=key();
        b.onclick=()=>action(b,async()=>{
          const link=await rpc("peers.project_provider",{...scope,peer_id:id,provider_id:tools[b.dataset.new].provider_id,idempotency_key});
          if(options.isConnected)await showProjection(app,link);
        },null);
      }
    };
  }
  rpc("peers.projected_providers",scope).then(({items})=>{
    if(!links.isConnected)return;
    records=items;
    showLinks();
  }).catch(failure);
}

export function renderProjection(app,root){
  const s=app.state,tab=s.providerTab,link=tab.thread;
  const draft=tab.draft,archived=s.session.archived;
  let read,children,painted=false;
  app.disposeProvider=()=>{read?.abort();children?.close();app.disposeProvider=null;app.onPeerChange=null;};
  root.innerHTML=`<section class="peer-page">
    <div class="peer-row">${deviceBadge(link)}<h1>${e(tab.product.name)}</h1>
    <button class="btn" data-children hidden></button>
    <button class="btn" data-refresh>${icon("refresh")}${t("刷新","Refresh")}</button>
    <button class="btn" data-membership></button>
    <button class="btn" data-login ${archived?"disabled":""}>${link.state==="signed_out"?t("重新登录","Sign in"):t("登出","Sign out")}</button>
    <button class="btn danger-text" data-remove ${archived?"disabled":""}>${t("删除对话","Delete conversation")}</button></div>
    <p>${explain()}</p><div data-state></div>
    <div class="peer-feed" data-history>${skeleton()}</div><div class="peer-banner" data-approval hidden></div>
    <button class="btn" data-jump hidden>${t("回到最新","Jump to latest")}</button>
    <form class="peer-form" data-send data-lock>
      <textarea rows="4" maxlength="65536" ${uiAttr("placeholder","输入消息","Write a message")}>${e(draft.text)}</textarea>
      <div class="peer-row"><button type="submit" class="btn primary" disabled>${icon("send")}${t("发送","Send")}</button>
      <button type="button" class="btn" data-stop disabled>${t("停止","Stop")}</button></div>
    </form>
  </section>`;
  const form=$("[data-send]",root),input=$("textarea",form),submit=$("[type=submit]",form);
  const status=$("[data-state]",root),feed=$("[data-history]",root),approval=$("[data-approval]",root);
  const stop=$("[data-stop]",form);
  const updateLatest=latestButton(feed,$("[data-jump]",root));
  const tool=s.peerCatalog.providers.find(p=>p.peer_id===link.peer_id&&p.provider_id===link.provider_id);
  if(tool?.capabilities?.includes("children"))children=childPanel({button:$("[data-children]",root),
    call:(name,args)=>operation(link,name,args),renderRow:item=>messageRow(item,tab.product,tab.project)});
  const load=async()=>{
    read?.abort();
    const {signal}=read=new AbortController();
    const device=s.peerList?.items.find(p=>p.peer_id===link.peer_id);
    const online=!!device?.online;
    submit.disabled=stop.disabled=true;
    if(!device||["blocked","revoked"].includes(device.state)||online&&!s.peerCatalog.providers.some(p=>p.peer_id===link.peer_id&&p.provider_id===link.provider_id))return closeProvider(app,tab,{directory:true});
    status.innerHTML=online?"":`<div class="peer-banner">${t("对方已离线 · 当前显示上次内容（只读）","Offline · Showing last synced view (Read-only)")}</div>`;
    const membership=$("[data-membership]",root);
    membership.innerHTML=link.joined?t("退出群聊","Leave group"):t("加入群聊","Join group");
    membership.disabled=archived||!online||link.state!=="active";
    membership.onclick=()=>action(membership,async()=>{
      Object.assign(link,await operation(link,link.joined?"leave":"join"));await load();
    },null);
    $("[data-login]",root).disabled=archived||!online;
    if(link.state==="signed_out"){
      feed.replaceChildren();tab.history=null;approval.hidden=true;
      status.innerHTML=t("已登出","Signed out");
      return;
    }
    if(online){
      try{
        const history=await operation(link,"history",{},null,signal);
        if(signal.aborted)return;
        tab.history=history;
        if(typeof history.joined==="boolean"){
          link.joined=history.joined;
          membership.innerHTML=link.joined?t("退出群聊","Leave group"):t("加入群聊","Join group");
        }
        if(history.waiting_for_owner)status.innerHTML=`<div class="peer-banner">${t("正在等待对方电脑确认安全操作","Waiting for the host device to approve a local action")}</div>`;
        const pending=history.pending?.find(item=>item.questions?.length);
        approval.hidden=!pending;
        drawApproval(approval,pending,async({request_id,answers})=>{
          await operation(link,"answer",{request_id,answers});await load();
        });
        submit.disabled=archived||!!draft.pending;
        stop.disabled=archived||!["running","waiting"].includes(history.state);
      }catch(error){
        if(signal.aborted)return;
        if(["PERMISSION_DENIED","NOT_FOUND"].includes(error.code))return closeProvider(app,tab,{directory:true});
        failure(error);
      }
    }else approval.hidden=true;
    const restore=followReader(feed,"[data-id]");
    const items=tab.history?.items||[];
    feed.replaceChildren(...items.map(item=>{
      const row=messageRow(item,tab.product,tab.project);
      row.dataset.id=item.id;children?.decorate(row,item);return row;
    }));
    if(!items.length)feed.innerHTML=t("暂无消息","No messages");
    if(tab.history?.live)feed.append(document.createTextNode(tab.history.live));
    if(!painted)feed.scrollTop=feed.scrollHeight;else restore();
    painted=true;updateLatest();
    if(online){children?.update(items);children?.refresh();}
  };
  app.onPeerChange=load;
  $("[data-refresh]",root).onclick=event=>action(event.currentTarget,load,null);
  input.oninput=()=>{draft.text=input.value;draft.key=key();};
  form.onsubmit=async event=>{
    event.preventDefault();
    if(!draft.text.trim()||submit.disabled)return;
    const intent=draft.key.replaceAll("-","");
    await action(submit,async()=>{
      draft.pending=true;
      try{
        await operation(link,"send",{text:draft.text},intent);
        draft.text=input.value="";
        draft.key=key();
      }finally{draft.pending=false;}
    },null);
    if(form.isConnected)await load();
  };
  stop.onclick=()=>action(stop,async()=>{await operation(link,"stop");await load();});
  $("[data-login]",root).onclick=event=>action(event.currentTarget,async()=>{
    const login=link.state==="signed_out";
    await operation(link,login?"resume":"logout");
    link.state=login?"active":"signed_out";
    if(form.isConnected)await app.render();
  });
  $("[data-remove]",root).onclick=()=>{
    const body=element(`<div class="peer-form"><p>${t("这会清理对方电脑上此对话的独立目录。","This removes this conversation’s separate folder on the other computer.")}</p><button class="btn danger-text">${t("确认删除","Delete")}</button></div>`);
    const close=modal(message("删除对话","Delete conversation"),body);
    $("button",body).onclick=event=>action(event.currentTarget,async()=>{
      const result=await operation(link,"delete");
      close();closeProvider(app,tab,{directory:true});
      notify(result.status==="queued_offline"?message("对方电脑上线后将完成清理。","Cleanup will finish when the computer reconnects."):message("已删除","Deleted"));
    },null);
  };
  load();
}
