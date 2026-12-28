import { $, icon, element, escape as e, modal, notify, rpc, dateMarkup } from "./ui.mjs";
import { message, uiText as t, uiAttr } from "./preferences.mjs";
import { action, checked, choices, deviceBadge, failure, skeleton, wakeFields, wakeSettings } from "./peer-ui.mjs";
import { childPanel } from "./subagents.mjs";
import { receiptNotice, sharedReceipt } from "./chat-receipts.mjs";
import { followReader, latestButton } from "./history-window.mjs";
import { drawApproval, messageRow } from "./provider-thread.mjs";
import { inviteDialog, updateDevice } from "./mobile.mjs";

export const remoteKey=p=>JSON.stringify([p.peer_id,p.project_id]);
const key=()=>crypto.randomUUID().replaceAll("-","");
const request=(p,operation,params,idempotency_key,signal)=>rpc("peers.request",{peer_id:p.peer_id,operation,params,idempotency_key},signal);
const ready=item=>item.available!==false&&!["left","offline"].includes(item.status)&&item.online!==false;

function editAgent(p,agent,cache,refresh){
  const form=element(`<form class="peer-form" data-lock>
    ${deviceBadge(p)}
    <fieldset class="peer-field" ${agent?.archived?"disabled":""}><label>${t("名称","Name")}<input required name="title" maxlength="80" value="${e(agent?.name)}"></label>
    <label>${t("描述","Description")}<textarea name="description" maxlength="640">${e(agent?.description)}</textarea></label>
    <label>${t("指令","Instructions")}<textarea rows="5" name="instructions" maxlength="16384">${e(agent?.instructions?.system)}</textarea></label>
    <p>${t("目录路径仅可在项目所属电脑上配置。","Directory paths can only be configured on the project host.")}</p>
    <button class="btn primary" type="submit">${t("提交","Submit")}</button>
    </fieldset>
    ${agent?`<button type="button" class="btn" data-archive>${agent.archived?t("申请恢复","Request restore"):t("申请归档","Request archive")}</button>`:""}
    ${agent?.archived?`<button type="button" class="btn danger-text" data-remove>${t("申请删除","Request deletion")}</button>`:""}
  </form>`);
  const close=modal(message("智能体设置","Agent settings"),form);
  cache.closeEditor=close;close.onclose=()=>{cache.closeEditor=null;};
  const id=agent?.id||"agent_"+key();
  let intent=key();
  form.oninput=()=>{intent=key();};
  function submit(button,change="edit"){
    action(button,async()=>{
      const params={project_id:p.project_id,expected_revision:agent?.revision};
      if(change==="archive")Object.assign(params,{agent_id:id,archived:!agent.archived});
      else if(change==="remove")params.agent_id=id;
      else {
        const system=form.elements.instructions.value;
        params.definition={id,name:form.elements.title.value.trim(),description:form.elements.description.value};
        if(system!==(agent?.instructions?.system||""))params.definition.instructions={system};
      }
      const result=await request(p,change==="archive"?"agents.set_archived":change==="remove"?"agents.remove":agent?"agents.save":"agents.create",params,intent);
      close();
      if(result.status==="awaiting_approval")notify(message("已提交，等待对方同意","Submitted, waiting for approval"));
      else notify(message("已保存","Saved"));
      refresh();
    },null);
  }
  form.onsubmit=event=>{event.preventDefault();submit($("button[type=submit]",form));};
  if(agent)$("[data-archive]",form).onclick=event=>submit(event.currentTarget,"archive");
  if(agent?.archived)$("[data-remove]",form).onclick=event=>{
    const inside=element(`<div><p>${t("从项目中删除「{0}」？","Delete “{0}” from this project?",agent.name)}</p><button class="btn danger-text">${t("删除","Delete")}</button></div>`);
    const dismiss=modal(message("删除智能体","Delete agent"),inside);
    const original=event.currentTarget;
    $("button",inside).onclick=()=>{dismiss();submit(original,"remove");};
  };
}

export function memberDialog(app,device,reply){
  const known=app.state.peerList.items.find(p=>p.peer_id===device.peer_id);
  const body=element(`<div class="peer-form">
    ${device.name?`<strong>${e(device.name)}</strong>`:""}${deviceBadge(known||device)}
    ${reply?`<p>${t("这位成员可以在群聊中联系。","You can reach this member in the group chat.")}</p>
    <button class="btn primary" data-group-reply>${t("在群里回复","Reply in group")}</button>`:""}
    ${known?.online&&known.kind==="desktop"?`<button data-contact class="btn">${t("给这台电脑留言","Message this computer")}</button>`:""}
    ${device.peer_id&&(!known||known.state==="revoked")?`<button data-pair class="btn primary">${t("配对设备","Pair device")}</button>`:""}
    <button data-block class="btn danger-text" ${device.peer_id?"":"hidden"}>${t("拉黑设备","Block device")}</button>
  </div>`);
  const close=modal(message("成员设备","Member device"),body);
  if(reply)$("[data-group-reply]",body).onclick=()=>{close();reply();};
  const contact=$("[data-contact]",body);
  if(contact)contact.onclick=()=>{close();updateDevice(app,known,"message",contact);};
  const pair=$("[data-pair]",body);
  if(pair)pair.onclick=()=>{close();inviteDialog(app,true);};
  $("[data-block]",body).onclick=event=>{close();updateDevice(app,known||device,"block",event.currentTarget);};
}

function bindCopy(app,p){
  const agents=app.state.agents.map(a=>a.definition).filter(a=>!a.remote_workspace&&!a.execution?.program);
  const form=element(`<form data-lock class="peer-form">${deviceBadge(p)}
    <label>${t("复制本机智能体的配置","Copy a local agent’s settings")}
    <select name="agent">${agents.map(a=>`<option value="${e(a.id)}">${e(a.name)}</option>`).join("")}</select></label>
    <label>${t("新名称","New name")}<input required name="title" maxlength="80" value="${e(agents[0]?.name)}"></label>
    <p>${t("模型、密钥和对话保留在本机，写入和执行命令需对方逐次确认。","Models, credentials and conversations stay here. The other computer confirms each write or command.")}</p>
    ${choices("policy",[["confirm","写入或运行命令前确认","Confirm writes and commands"],["read_only","只读","Read only"]],"confirm")}
    ${wakeFields(app.state.peerList.items)}
    <button class="btn primary" type="submit">${t("复制到共享项目","Copy to shared project")}</button>
  </form>`);
  const close=modal(message("复制配置","Copy settings"),form);
  const cache=app.state.peerCache.get(remoteKey(p));
  cache.closeEditor=close;close.onclose=()=>{cache.closeEditor=null;};
  form.elements.agent.onchange=()=>{form.elements.title.value=agents[form.elements.agent.selectedIndex].name;};
  form.onsubmit=event=>{
    event.preventDefault();
    action($("button[type=submit]",form),async()=>{
      await rpc("peers.bind",{peer_id:p.peer_id,project_id:p.project_id,agent_id:form.elements.agent.value,
        name:form.elements.title.value.trim(),workspace_policy:form.elements.policy.value,...wakeSettings(form)});
      close();await Promise.all([app.reloadAgents(),app.refreshPeers()]);
    },["已复制","Copied"]);
  };
}

export function renderShared(app,root){
  const s=app.state,p=s.remote,id=remoteKey(p);
  const existing=s.peerCache.has(id);
  const cache=s.peerCache.get(id)||{sessions:[],agents:[],instances:[],threads:new Map(),providers:[]};
  s.peerCache.set(id,cache);
  const controller=new AbortController(),signal=controller.signal;
  app.disposePeers=()=>{
    controller.abort();app.remoteChildren?.close();app.remoteChildren=null;app.disposePeers=null;
  };
  const query=(operation,params)=>request(p,operation,{project_id:p.project_id,...params},undefined,signal);
  const refresh=()=>{if(!signal.aborted)app.render();};
  const saved=async(operation,args)=>{
    try{return await query(operation,args);}
    catch(error){if(error.code==="PEER_OFFLINE")return {items:[]};throw error;}
  };
  const device=s.peerList.items.find(d=>d.peer_id===p.peer_id);
  const retry=device?.retry_attempt;
  const previous=$("[data-compose]",root);
  const preserving=previous&&root.dataset.remote===id;
  const surface=preserving?document.createElement("div"):root;
  root.dataset.remote=id;
  surface.innerHTML=`<section class="peer-page">
    <div class="peer-row">${deviceBadge(p)}<h1>${e(p.name)}</h1><button data-refresh class="btn">${icon("refresh")}${t("刷新","Refresh")}</button></div>
    ${p.online?"":retry?`<div class="peer-banner">${t("正在重连对方电脑…（第 {0} 次）","Reconnecting… (Attempt {0} of 6)",retry)}</div>`:`<div class="peer-banner peer-row">${t("对方已离线 · 当前显示上次内容（只读）","Offline · Showing last synced view (Read-only)")}<button class="btn" data-connect>${t("重新连接","Reconnect")}</button></div>`}
    <p>${icon("lock")} ${t("目录路径仅可在项目所属电脑上配置。","Directory paths can only be configured on the project host.")}</p>
    <div data-shared>${skeleton()}</div></section>`;
  $("[data-refresh]",surface).onclick=event=>action(event.currentTarget,app.refreshPeers,null);
  if(!p.online&&!retry)$("[data-connect]",surface).onclick=event=>updateDevice(app,p,"connect",event.currentTarget);
  const host=$("[data-shared]",surface);
  async function page(){
    if(p.online){
      const [sessions,agents]=await Promise.all([query("sessions.list"),query("agents.list",{archived:!!cache.archived})]);
      if(signal.aborted)return;
      cache.sessions=sessions.items;
      cache.agents=agents.items;
    }else if(!existing){
      const [sessions,agents]=await Promise.all([saved("sessions.list"),saved("agents.list",{archived:false})]);
      if(signal.aborted)return;
      cache.sessions=sessions.items;
      cache.agents=agents.items;
    }
    const session=cache.sessions.find(row=>row.id===cache.session)||cache.sessions[0];
    if(session&&cache.session!==session.id){cache.session=session.id;cache.target=null;cache.instances=[];}
    const scope={session_id:cache.session};
    if(session&&p.online){
      const rows=await query("instances.list",scope).catch(error=>{
        if(["NOT_FOUND","PERMISSION_DENIED"].includes(error.code))return {items:[]};
        throw error;
      });
      if(signal.aborted)return;
      cache.instances=rows.items;
    }
    if(session&&p.online){
      const histories=await query("provider.conversations",scope);
      if(signal.aborted)return;
      cache.providers=histories.items.map(row=>({...row,session_id:session.id}));
    }
    const target=cache.instances.find(row=>row.id===cache.target);
    const provider=cache.providers.find(row=>row.dir_token===cache.target&&row.session_id===cache.session);
    const copies=(s.peerBindings?.items||[]).filter(b=>b.remote_peer_id===p.peer_id&&b.remote_project_id===p.project_id);
    const tools=s.peerCatalog.providers.filter(d=>d.peer_id===p.peer_id);
    const group=!target&&!provider;
    if(group)cache.target=null;
    const pending=(s.outgoing||[]).filter(row=>row.peer_id===p.peer_id&&row.project_id===p.project_id);
    const threadId=JSON.stringify([scope.session_id,cache.target||null]);
    const savedThread=cache.threads.has(threadId);
    const thread=cache.threads.get(threadId)||{draft:"",images:[],messages:[],members:[],intent:key(),selected:[]};
    cache.threads.set(threadId,thread);
    if(session&&!p.online&&group&&!savedThread){
      const page=await saved("messages.list",scope);
      if(signal.aborted)return;
      thread.messages=page.items;
    }
    if(session&&p.online){
      try{
        const [history,members]=provider?
          [await request(p,"provider.history",{dir_token:provider.dir_token},undefined,signal),null]:
          await Promise.all([group?query("messages.list",scope):query("instances.history",{...scope,instance_id:target.id}),
            group?query("members.list",scope):null]);
        if(signal.aborted)return;
        Object.assign(thread,{messages:history.items,members:members?.items||[],run:history.run,
          locked:false,joined:history.joined,pendingForm:history.pending?.[0],waiting:history.waiting_for_owner,live:history.live});
      }catch(error){
        if(!["NOT_FOUND","PERMISSION_DENIED"].includes(error.code))throw error;
        thread.locked=true;
        thread.messages=[];thread.members=[];
      }
    }
    if(signal.aborted)return;
    const focused=preserving&&document.activeElement===previous;
    const start=previous?.selectionStart,end=previous?.selectionEnd;
    const oldFeed=preserving&&$(".peer-feed",root);
    const restore=oldFeed&&oldFeed.dataset.feedKey===threadId?followReader(oldFeed,"[data-id]"):null;
    if(preserving)root.replaceChildren(...surface.childNodes);
    const disabled=p.online?"":"disabled";
    host.innerHTML=`<div class="peer-remote-grid">
      <div class="peer-column">
        <div class="peer-row"><h2>${t("会话","Session")}</h2>
        <button class="btn" data-new-session ${disabled}>${icon("plus")}${t("新建会话","New session")}</button></div>
        ${session&&!session.archived?`<button class="btn" data-new-thread ${disabled}>${icon("chat")}${t("新建对话","New conversation")}</button>`:""}
        ${session?`<select data-session>${cache.sessions.map(row=>`<option value="${e(row.id)}" ${session.id===row.id?"selected":""}>${e(row.name)}</option>`).join("")}</select>
          <button class="btn ${group?"primary":""}" data-target="">${icon("chat")}${t("协作群聊","Group chat")}</button>
          ${cache.instances.map(i=>`<button class="btn ${target?.id===i.id?"primary":""}" data-target="${e(i.id)}">${e(i.name)}${deviceBadge(p)}</button>`).join("")}`:t("暂无会话","No sessions")}
        ${cache.providers.map((link,i)=>link.session_id===cache.session?`<button class="btn ${provider===link?"primary":""}" data-thread="${i}">${e(link.display_name)}${deviceBadge(p)}</button>`:"").join("")}
        ${session&&!session.archived?tools.map((tool,i)=>`<button class="btn" data-tool="${i}" ${disabled}>${icon("plus")}${t("新建 {0} 对话","New {0} conversation",tool.name)}</button>`).join(""):""}
        ${copies.map((copy,i)=>`<div class="peer-column"><strong>${e(copy.agent_name)}</strong>
          ${session&&!session.archived?`<button class="btn" data-join-agent="${i}" ${disabled}>${icon("plus")}${t("加入本群","Add to group")}</button>`:""}
          <button class="btn" data-wake="${i}">${icon("sliders")}${t("允许谁呼叫","Who can call this agent")}</button></div>`).join("")}
        <div class="peer-row"><h2>${t("智能体","Agents")}</h2><button class="btn" data-archive-view ${disabled}>${cache.archived?t("返回","Back"):t("已归档","Archived")}</button></div>
        ${cache.agents.map((a,i)=>`<button class="btn" data-agent="${i}" ${a.read_only?"disabled":disabled}>${e(a.name)}${deviceBadge(p)}</button>`).join("")}
        <button class="btn" data-agent="new" ${disabled}>${icon("plus")}${t("新建智能体","New agent")}</button>
        ${s.agents.some(a=>!a.definition.remote_workspace&&!a.definition.execution?.program)?`<button class="btn" data-bind ${disabled}>${icon("copy")}${t("复制本机配置","Copy local settings")}</button>`:""}
      </div>
      <div class="peer-column">
        ${pending.map(row=>`<div class="peer-banner peer-row" data-lock data-pending="${e(row.request_id)}">
          ${t("已提交，等待对方同意","Submitted, waiting for approval")}
          <button class="btn" data-cancel ${disabled}>${t("取消申请","Cancel request")}</button></div>`).join("")}
        ${provider&&!thread.locked&&!session.archived?`<button class="btn" data-membership ${disabled}>${thread.joined?t("退出群聊","Leave group"):t("加入群聊","Join group")}</button>`:""}
        <div data-remote-chat></div>
      </div>
    </div>`;
    $("[data-new-session]",host).onclick=()=>startConversation(p,cache,null,refresh);
    const membership=$("[data-membership]",host);
    if(membership)membership.onclick=()=>action(membership,async()=>{
      await request(p,thread.joined?"provider.leave":"provider.join",{dir_token:provider.dir_token},key());
      refresh();
    },null);
    const create=$("[data-new-thread]",host);
    if(create)create.onclick=()=>startConversation(p,cache,session,refresh);
    $("[data-archive-view]",host).onclick=()=>{cache.archived=!cache.archived;refresh();};
    for(const b of host.querySelectorAll("[data-agent]"))b.onclick=()=>editAgent(p,cache.agents[b.dataset.agent],cache,app.refreshPeers);
    for(const b of host.querySelectorAll("[data-thread]"))b.onclick=()=>{cache.target=cache.providers[b.dataset.thread].dir_token;refresh();};
    for(const b of host.querySelectorAll("[data-tool]")){
      const intent=key(),params={project_id:p.project_id,session_id:cache.session,provider_id:tools[b.dataset.tool].provider_id};
      b.onclick=()=>action(b,async()=>{
        const result=await request(p,"provider.new",params,intent);
        if(result.status==="awaiting_approval")notify(message("已提交，等待对方同意","Submitted, waiting for approval"));
        else if(result.dir_token)cache.target=result.dir_token;
        await app.refreshPeers();
      },null);
    }
    for(const b of host.querySelectorAll("[data-join-agent]"))b.onclick=()=>action(b,async()=>{
      await rpc("peers.join_agent",{agent_id:copies[b.dataset.joinAgent].agent_id,session_id:session.id});
      refresh();
    },["已加入群聊","Added to group"]);
    for(const b of host.querySelectorAll("[data-wake]"))b.onclick=()=>{
      const copy=copies[b.dataset.wake];
      const form=element(`<form class="peer-form" data-lock>${wakeFields(s.peerList.items,copy)}
        <button type="submit" class="btn primary">${t("保存","Save")}</button></form>`);
      const close=modal(message("呼叫设置","Call settings"),form);
      cache.closeEditor=close;close.onclose=()=>{cache.closeEditor=null;};
      form.onsubmit=event=>{
        event.preventDefault();
        action($("button",form),async()=>{
          await rpc("peers.agent_wake_policy",{agent_id:copy.agent_id,expected_revision:copy.revision,...wakeSettings(form,copy)});
          close();
          await app.refreshPeers();
        });
      };
    };
    const bind=$("[data-bind]",host);
    if(bind)bind.onclick=()=>bindCopy(app,p);
    for(const button of host.querySelectorAll("[data-cancel]"))button.onclick=()=>action(button,async()=>{
      const request_id=button.closest("[data-pending]").dataset.pending;
      await request(p,"inbox.cancel",{request_id},key());
      await app.refreshPeers();
    },null);
    if(!session)return;
    $("[data-session]",host).onchange=event=>{cache.session=event.target.value;cache.target=null;cache.instances=[];refresh();};
    for(const b of host.querySelectorAll("[data-target]"))b.onclick=()=>{cache.target=b.dataset.target;refresh();};
    const box=$("[data-remote-chat]",host);
    if(thread.locked){
      box.innerHTML=`<p class="peer-banner">${group?t("你已退出此群聊，可随时重新加入。","You left this group. Rejoin at any time."):t("此对话已不可用。","This conversation is unavailable.")}</p>
        ${group&&!session.archived?`<button class="btn" data-rejoin ${disabled}>${t("重新加入群聊","Rejoin group")}</button>`:""}`;
      const rejoin=$("[data-rejoin]",box);
      if(rejoin)rejoin.onclick=()=>action(rejoin,async()=>{
        await request(p,"group.join",{project_id:p.project_id,session_id:session.id},key());
        refresh();
      });
      return;
    }
    drawThread(app,box,{p,thread,threadId,session,target,provider,refresh,signal,restore});
    for(const button of box.querySelectorAll("[data-target-message]"))button.onclick=()=>action(button,async()=>{
      const target=await query("messages.open_target",{...scope,message_id:button.dataset.targetMessage});
      if(signal.aborted)return;
      if(target.kind==="instance")cache.target=target.id;
      else if(target.kind==="shared")cache.target=target.dir_token;
      else return memberDialog(app,target.peer_id?target:{...p,name:target.name},()=>{
        thread.reply=button.dataset.targetMessage;
        thread.intent=key();
        refresh();
      });
      refresh();
    },null);
    if(focused){
      const input=$("[data-compose]",host);
      if(input){input.focus({preventScroll:true});input.setSelectionRange(start,end);}
    }
  }
  page().catch(error=>{
    if(signal.aborted)return;
    failure(error);
    if(preserving&&surface.childNodes.length)root.replaceChildren(...surface.childNodes);
    host.innerHTML=`<p>${t("无法加载此项目，请刷新查看。","Unable to load this project. Refresh to check.")}</p>`;
  });
}

function drawThread(app,box,{p,thread,threadId,session,target,provider,refresh,signal,restore}){
  const scope={project_id:p.project_id,session_id:session.id,...(target?{instance_id:target.id}:{})};
  const disabled=!p.online||session.archived;
  const question=thread.run?.request_id;
  const ownId=app.state.peerList.peer_id;
  const self=thread.members.find(m=>m.kind==="remote_user"&&m.peer_id===ownId);
  const memberBadge=person=>{
    if(person.peer_id&&person.peer_id===ownId)return "";
    const peer=person.peer_id?app.state.peerList.items.find(d=>d.peer_id===person.peer_id)||(person.peer_id===p.peer_id?p:person):p;
    return deviceBadge(peer,true);
  };
  box.innerHTML=`<section class="peer-card">
    <div class="peer-row"><strong>${provider?e(provider.display_name):target?e(target.name):t("协作群聊","Group chat")}</strong>${deviceBadge(p)}
      <button class="btn" data-children hidden></button>
      ${self?`<button class="btn" data-leave ${disabled?"disabled":""}>${t("退出群聊","Leave group")}</button>`:""}</div>
    <div class="peer-feed">${thread.messages.map(m=>`<article data-id="${e(m.id)}">
      ${!target&&!provider&&(!ownId||m.peer_id!==ownId)?`<button type="button" class="peer-avatar" data-target-message="${e(m.id)}" ${uiAttr("aria-label","打开 {0} 的会话","Open conversation with {0}",m.name)} ${disabled?"disabled":""}>${e(m.name?.slice(0,1))||icon("agents")}</button>`:""}
      ${m.role==="user"||ownId&&m.peer_id===ownId?t("你","You"):e(m.name||target?.name||provider?.display_name)} ${m.role==="user"?"":memberBadge(m)} <small>${m.time?dateMarkup(m.time):""}</small>
      <div>${e(m.text)}</div>
      ${(m.image_ids||[]).map(image=>`<button class="btn" data-image="${e(image)}" ${p.online?"":"disabled"}>${icon("download")}${t("下载图片","Download image")}</button>`).join("")}
      ${m.delivered!=null?`<small>${sharedReceipt(m)}</small>`:""}
    </article>`).join("")||t("暂无消息","No messages")}</div>
    ${thread.live?`<div class="peer-summary">${e(thread.live)}</div>`:""}
    <button class="btn" data-jump hidden>${t("回到最新","Jump to latest")}</button>
    <div data-provider-question hidden class="peer-banner"></div>
    ${question?`<div class="peer-banner">${e(thread.run.prompt)}</div>`:thread.waiting||thread.run?.state==="waiting"?`<div class="peer-banner">${t("正在等待对方电脑确认安全操作","Waiting for the host device to approve a local action")}</div>`:""}
    <form class="peer-form" data-lock>
      <div class="peer-row">${thread.members.map((m,i)=>self===m?"":`<label class="peer-member"><input type="checkbox" name="mention" value="${i}" ${!ready(m)||disabled?"disabled":""} ${thread.selected.includes(m.id)&&ready(m)?"checked":""}>@${e(m.name)} ${memberBadge(m)}</label>`).join("")}</div>
      ${thread.members.some(m=>!ready(m))?`<p>${t("可以给离线成员留言，但暂时无法唤醒对方。","You can leave a message for offline members. They can’t respond immediately.")}</p>`:""}
      ${thread.reply?`<div class="peer-row"><small>${t("正在群内回复","Replying in group")} · ${e(thread.messages.find(row=>row.id===thread.reply)?.name)}</small><button type="button" data-clear-reply>${icon("close")}</button></div>`:""}
      <textarea data-compose rows="3" ${disabled?"readonly":""} ${uiAttr("placeholder","输入消息","Write a message")}>${e(thread.draft)}</textarea>
      <div data-photos class="peer-row"></div>
      <div class="peer-row"><input hidden type="file" accept="image/png,image/jpeg,image/webp">
      <button class="btn" data-upload type="button" ${disabled?"disabled":""}>${icon("clip")}${t("添加图片","Add image")}</button><small data-preview></small><button type="submit" class="btn primary" ${disabled||thread.pending?"disabled":""}>${icon("send")}${question?t("回复","Reply"):t("发送","Send")}</button></div>
    </form>
  </section>`;
  const feed=$(".peer-feed",box);
  feed.dataset.feedKey=threadId;
  const product=provider&&app.state.peerCatalog.providers.find(row=>row.peer_id===p.peer_id&&row.provider_id===provider.provider_id);
  if(p.online&&product?.capabilities?.includes("children")){
    const children=app.remoteChildren=childPanel({button:$("[data-children]",box),
      call:(name,args)=>request(p,"provider."+name,{dir_token:provider.dir_token,...args},undefined,signal),
      renderRow:item=>messageRow(item,product,p.project_id)});
    for(const [i,node] of feed.querySelectorAll("article").entries())children.decorate(node,thread.messages[i]);
    children.update(thread.messages);
  }
  if(restore)restore(feed);else feed.scrollTop=thread.top??feed.scrollHeight;
  feed.addEventListener("scroll",()=>{
    thread.top=feed.scrollHeight-feed.clientHeight-feed.scrollTop<=2?null:feed.scrollTop;
  },{passive:true});
  latestButton(feed,$("[data-jump]",box));
  const form=$("form",box),input=$("[data-compose]",form);
  const clearReply=$("[data-clear-reply]",form);
  if(clearReply)clearReply.onclick=()=>{thread.reply=null;thread.intent=key();clearReply.parentElement.remove();};
  const leave=$("[data-leave]",box);
  if(leave)leave.onclick=()=>action(leave,async()=>{
    await request(p,"group.leave",{session_id:session.id,member_id:self.id},key());
    thread.messages=[];thread.members=[];thread.locked=true;
    refresh();
  },["你已退出此群聊，可随时重新加入","You left this group. Rejoin at any time."]);
  if(provider&&thread.pendingForm&&!disabled){
    const pane=$("[data-provider-question]",box);
    pane.hidden=false;
    drawApproval(pane,thread.pendingForm,async({request_id,answers})=>{
      await request(p,"provider.answer",{dir_token:provider.dir_token,request_id,answers},key());
      refresh();
    });
  }
  for(const b of box.querySelectorAll("[data-member-peer]"))b.onclick=()=>{
    const person=[...thread.members,...thread.messages].find(m=>m.peer_id===b.dataset.memberPeer)||p;
    memberDialog(app,person);
  };
  const images={project_id:p.project_id,session_id:session.id};
  const picker=$("input[type=file]",form),attach=$("[data-upload]",form);
  for(const button of box.querySelectorAll("[data-image]"))button.onclick=()=>action(button,()=>download(p,images,button.dataset.image,signal),null);
  const photos=()=>{
    const targets=$("[data-photos]",form);
    targets.innerHTML=thread.images.map((item,i)=>`<button class="btn" type="button" data-remove="${i}" ${disabled?"disabled":""}>${e(item.name)} ${icon("close")}</button>`).join("");
    for(const b of targets.querySelectorAll("button"))b.onclick=()=>{
      thread.images.splice(Number(b.dataset.remove),1);thread.intent=key();photos();
    };
    attach.disabled=disabled||!!question||thread.images.length>=4;
  };
  photos();
  attach.onclick=()=>picker.click();
  picker.onchange=async()=>{
    const file=picker.files[0];
    if(!file||disabled)return;
    picker.value="";
    await action(attach,async()=>{
      const id=await upload(p,images,file,signal);
      thread.images.push({id,name:file.name});thread.intent=key();
    },["已添加","Added"]);
    photos();
  };
  if(provider)attach.hidden=true;
  function selected(){return checked(form,"mention").map(i=>thread.members[i]).filter(ready);}
  function preview(){
    const rows=selected();
    thread.selected=rows.map(m=>m.id);
    $("[data-preview]",box).textContent=rows.map(m=>"@"+m.name).join(" · ");
  }
  preview();
  form.oninput=()=>{thread.draft=input.value;thread.intent=key();preview();};
  form.onsubmit=event=>{
    event.preventDefault();
    if(disabled||thread.pending||(!input.value.trim()&&!thread.images.length))return;
    const params={...scope,text:input.value};
    if(thread.reply)params.reply_to=thread.reply;
    if(thread.images.length&&!question)params.image_ids=thread.images.map(i=>i.id);
    if(!target&&!provider)for(const m of selected()){
      const field=m.kind==="manager"?"agent_mentions":m.kind==="instance"?"mentions":"external_mentions";
      (params[field]??=[]).push(m.id);
    }
    if(question)Object.assign(params,{run_id:thread.run.id,request_id:question});
    const intent=thread.intent;
    action($("button[type=submit]",form),async()=>{
      thread.pending=true;
      try{
        const result=provider?await request(p,"provider.send",{dir_token:provider.dir_token,text:input.value},intent):await request(p,question?"inputs.reply":target?"runs.submit":"messages.send",params,intent);
        if(thread.intent===intent)Object.assign(thread,{draft:"",intent:key(),selected:[],images:[],reply:null});
        notify(result.issues?.length?message("已保存，对方暂未接受呼叫","Saved. Unavailable to respond right now."):
          receiptNotice(result)||message("已提交","Submitted"));
      }finally{
        thread.pending=false;
        if(!signal.aborted)refresh();
      }
    },null);
  };
}

export function groupMembers(app,refresh){
  const s=app.state,project_id=s.project.id,session_id=s.session.id;
  const devices=s.peerList?.items.filter(p=>p.state==="active"&&p.role!=="owner")||[];
  const active=s.externalMembers.filter(m=>m.peer_id&&m.left_at==null);
  const rows=devices.map(d=>({device:d,member:active.find(m=>m.peer_id===d.peer_id&&m.kind==="remote_user")}));
  for(const member of active){
    if(!rows.some(row=>row.member===member))rows.push({device:{...member,display_name:member.display_name||member.name,online:member.status==="online"},member});
  }
  const body=element(`<div class="peer-form">${rows.map(({device,member},i)=>`<div class="peer-row" data-lock>
    ${deviceBadge(device,true)}
    <span class="peer-space">${e(member?.name)}</span>
    ${member&&member.kind!=="remote_user"?"":`<button class="btn" data-toggle="${i}">${member?t("移出群聊","Remove from group"):t("加入群聊","Add to group")}</button>`}
  </div>`).join("")||t("暂无可添加的协作设备。","No devices to add.")}</div>`);
  const close=modal(message("协作成员","Team members"),body);
  for(const button of body.querySelectorAll("[data-toggle]")){
    const {device,member}=rows[button.dataset.toggle];
    button.onclick=()=>action(button,async()=>{
      await rpc("peers.group_member",{project_id,session_id,peer_id:device.peer_id,join:!member});
      close();
      if(s.session?.id===session_id&&s.page==="chat")await refresh();
    });
  }
  for(const b of body.querySelectorAll("[data-member-peer]"))b.onclick=()=>memberDialog(app,rows.find(row=>row.device.peer_id===b.dataset.memberPeer).device);
}

async function upload(p,scope,file,signal){
  const uploadKey=key();
  for(let offset=0;offset<file.size;){
    if(signal.aborted)throw new DOMException("Cancelled","AbortError");
    const end=Math.min(offset+192*1024,file.size);
    const bytes=new Uint8Array(await file.slice(offset,end).arrayBuffer());
    let binary="";
    for(let i=0;i<bytes.length;i+=8192)binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
    const result=await request(p,"image.upload",{...scope,offset,data:btoa(binary),key:uploadKey,final:end===file.size},uploadKey,signal);
    if(result.offset!==end)throw new Error();
    if(result.id)return result.id;
    offset=end;
  }
  throw new Error();
}

async function download(p,scope,image_id,signal){
  const chunks=[];
  let offset=0,checksum;
  do{
    const result=await request(p,"image.read",{...scope,image_id,offset},undefined,signal);
    if(result.offset!==offset||checksum&&checksum!==result.sha256)throw new Error();
    checksum=result.sha256;
    const bytes=Uint8Array.from(atob(result.data),ch=>ch.charCodeAt(0));
    if(result.next_offset!=null&&(!bytes.length||offset+bytes.length!==result.next_offset))throw new Error();
    chunks.push(bytes);
    offset=result.next_offset;
  }while(offset!=null);
  const file=new Blob(chunks);
  const digest=new Uint8Array(await crypto.subtle.digest("SHA-256",await file.arrayBuffer()));
  if([...digest].map(b=>b.toString(16).padStart(2,"0")).join("")!==checksum)throw new Error();
  if(signal.aborted)return;
  const href=URL.createObjectURL(file),link=document.createElement("a");
  link.href=href;link.download="image."+(chunks[0][0]===137?"png":chunks[0][0]===255?"jpg":"webp");
  link.click();
  setTimeout(()=>URL.revokeObjectURL(href),1000);
}

function startConversation(p,cache,session,refresh){
  const form=element(`<form class="peer-form" data-lock>${deviceBadge(p)}
    <label>${session?t("选择智能体","Choose an agent"):t("会话名称","Session name")}
    ${session?`<select required name="agent"></select>`:'<input required maxlength="80" name="title">'}</label>
    <button class="btn primary" type="submit" ${session?"disabled":""}>${t("创建","Create")}</button></form>`);
  const close=modal(session?message("新建对话","New conversation"):message("新建会话","New session"),form);
  const controller=new AbortController();
  cache.closeEditor=close;
  close.onclose=()=>{cache.closeEditor=null;controller.abort();};
  const submit=$("button[type=submit]",form);
  let intent=key();
  form.oninput=()=>{intent=key();};
  if(session){
    const agents=cache.archived?request(p,"agents.list",{project_id:p.project_id},undefined,controller.signal):Promise.resolve({items:cache.agents});
    agents.then(({items})=>{
      if(controller.signal.aborted)return;
      for(const a of items)if(a.enabled!==false&&!a.archived)form.elements.agent.append(new Option(a.name,a.id));
      submit.disabled=!form.elements.agent.value;
      if(submit.disabled)form.prepend(element(`<p>${t("暂无可用智能体","No agents available")}</p>`));
    }).catch(failure);
  }
  form.onsubmit=event=>{
    event.preventDefault();
    action(submit,async()=>{
      const params=session?{session_id:session.id,agent_id:form.elements.agent.value}:{name:form.elements.title.value.trim()};
      const saved=await request(p,session?"instance.create":"session.create",{project_id:p.project_id,...params},intent);
      if(session)cache.target=saved.id;
      else {cache.session=saved.id;cache.target=null;cache.instances=[];}
      close();refresh();
    },["已创建","Created"]);
  };
}
