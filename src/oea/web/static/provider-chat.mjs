import { $, element, escape, icon, modal, notify, controlProtocol } from "./ui.mjs";
import { message, uiText, uiAttr, label } from "./preferences.mjs";
import { markdown } from "./markdown.mjs";
import { attachImages, imageLinks } from "./composer-images.mjs";

const drafts=new Map();

async function call(action,args) {
  const response=await fetch("/api/ui/conversation",{
    method:"POST",headers:{"Content-Type":"application/json","X-OEA-Protocol-Version":controlProtocol},
    body:JSON.stringify({op:"provider."+action,args})
  });
  const body=await response.json();
  if(!response.ok||body.error)throw Object.assign(
    new Error(body.error?.safe_message||label("无法打开对话","Conversation unavailable")),{code:body.error?.code});
  return body.result;
}

export function openProviderChat(project_id,session_id,archived,destination=null){
  const root=element('<div class="provider-chat"></div>');
  const suffix=destination?` · ${destination.project} / ${destination.chat}`:"";
  const close=modal(message("其他 Agent"+suffix,"Other agents"+suffix),root,{size:"wide"});
  let stream, generation=0;
  const observer=new MutationObserver(()=>{
    if(!root.isConnected){generation++;stream?.close();observer.disconnect();}
  });
  observer.observe($("#modal-root"),{childList:true,subtree:true});
  function error(err){
    notify(err.message,true);
    if(root.querySelector("[data-loading]")){
      root.innerHTML=`<button class="btn">${uiText("返回产品列表","Back to providers")}</button>`;
      $("button",root).onclick=()=>list().catch(error);
    }
  }
  function reset(){
    stream?.close();
    root.innerHTML=`<p data-loading>${uiText("正在连接…","Connecting…")}</p>`;
    return ++generation;
  }
  async function list(providerId){
    const ticket=reset();
    const {items}=await call("list",{project_id});
    if(ticket!==generation)return;
    const selected=items.find(product=>product.id===providerId);
    if(selected)return threads(selected);
    root.innerHTML=`<p>${uiText("选择产品，查看当前群聊的对话记录。","Choose a product to see conversations in this chat.")}</p>`;
    for(const product of items){
      const row=element(`<button class="provider-row">${icon("terminal")}<strong>${escape(product.name)}</strong>
        <small>${escape(product.detail)}</small>${icon("chevron")}</button>`);
      row.onclick=()=>threads(product).catch(error);
      root.append(row);
    }
    if(!items.length)root.innerHTML=uiText("请先启用对话插件。","Enable a conversation plugin first.");
  }
  const key=()=>crypto.randomUUID().replaceAll("-","");
  async function logout(product,thread,button){
    const ticket=generation;
    button.disabled=true;
    try{
      await call("logout",{project_id,session_id,provider:product.id,thread_id:thread.id,
        registration_no:thread.registration_no,login_id:thread.login_id});
      notify(label("已登出，群聊成员和历史对话已保留。","Signed out. Group membership and history are preserved."));
    }catch(err){
      error(err);
      if(err.code!=="LOGIN_CHANGED"){button.disabled=false;return;}
    }
    if(ticket===generation)await threads(product);
  }
  async function threads(product){
    const ticket=reset();
    const scope={project_id,session_id,provider:product.id};
    const {items,other_chats=[]}=await call("threads",scope);
    if(ticket!==generation)return;
    root.innerHTML=`<div class="provider-actions"><button class="btn" data-products>${uiText("返回","Back")}</button>
      <strong>${escape(product.name)}</strong><button class="btn" data-manage>${uiText("账号管理","Manage accounts")}</button>
      <button class="btn primary" data-new ${archived||!product.available?"disabled":""}>${uiText("新建对话","New conversation")}</button></div>`;
    $("[data-products]",root).onclick=()=>list().catch(error);
    $("[data-manage]",root).onclick=()=>accounts(product,null,true).catch(error);
    $("[data-new]",root).onclick=()=>accounts(product).catch(error);
    if(!product.available)root.append(element(`<p>${escape(product.detail)}</p>`));
    for(const thread of items){
      const status=thread.logged_in?uiText("已登录","Signed in"):uiText("历史","History");
      const stamp=new Date(thread.updated_at).toLocaleString();
      const row=element(`<button class="provider-row" ${!product.available||archived&&!thread.logged_in?"disabled":""}>
        <strong>${escape(thread.title)}</strong><small>${status} · ${escape(stamp)} · ${escape(thread.id.slice(-6))}</small>
        ${icon("chevron")}</button>`);
      row.onclick=()=>thread.logged_in?open(product,thread):accounts(product,thread).catch(error);
      if(thread.logged_in&&!archived){
        const actions=element(`<div class="provider-actions"><button class="btn" data-logout>${uiText("登出","Sign out")}</button></div>`);
        const button=$("[data-logout]",actions);
        button.onclick=()=>logout(product,thread,button).catch(error);
        actions.prepend(row);
        root.append(actions);
      }else root.append(row);
    }
    if(!items.length)root.append(element(`<p>${uiText("本群暂无对话。离线注册号可用于新建对话。","No conversations here. You can reuse a signed-out registration for a new conversation.")}</p>`));
    if(other_chats.length)root.append(element(`<strong>${uiText("其他群聊中的对话","Conversations in other chats")}</strong>`));
    for(const group of other_chats){
      const numbers=group.numbers.map(n=>"#"+n).join(" · ");
      const link=element(`<button class="provider-row">
        <strong>${escape(group.project)} / ${escape(group.chat)}</strong>
        <small>${escape(numbers)} · ${uiText("{0} 条对话","{0} conversations",group.total)}</small>
        ${icon("chevron")}</button>`);
      link.onclick=async()=>{
        await close();
        openProviderChat(group.project_id,group.session_id,false,{...group,provider:product.id});
      };
      root.append(link);
    }
  }
  async function accounts(product,thread=null,manage=false){
    const ticket=reset();
    const scope={project_id,session_id,provider:product.id};
    const target=thread?{...scope,thread_id:thread.id}:scope;
    const reload=()=>accounts(product,thread,manage).catch(error);
    const {items}=await call("accounts",target);
    if(ticket!==generation)return;
    const heading=manage?uiText("账号管理","Manage accounts"):uiText("选择账号","Choose account");
    root.innerHTML=`<div class="provider-actions"><button class="btn" data-back>${uiText("对话列表","Conversations")}</button>
      <strong>${escape(product.name)} · ${heading}</strong>
      <button class="btn" data-refresh>${uiText("刷新","Refresh")}</button>
      <button class="btn primary" data-add ${archived?"disabled":""}>${uiText("新增账号","Add account")}</button></div>
      <small>${manage?uiText("注册号用于让第三方对话加入 OEA 群聊。","A registration lets a conversation join an OEA group chat."):
        thread?uiText("为历史对话选择群聊注册号 · {0}","Choose a group registration for conversation · {0}",thread.id.slice(-6)):
        uiText("选择账号，新建对话并加入当前群聊。","Choose an account to start a conversation and join this chat.")}</small>
      <div data-editor hidden></div>`;
    $("[data-back]",root).onclick=()=>threads(product).catch(error);
    $("[data-refresh]",root).onclick=reload;
    $("[data-add]",root).onclick=()=>edit();
    const editor=$("[data-editor]",root);
    async function submit(action,args){
      const buttons=root.querySelectorAll("button:enabled");
      buttons.forEach(btn=>btn.disabled=true);
      try{
        const result=await call(action,{...args,key:key()});
        if(ticket!==generation)return;
        if(action==="open"||action==="new")open(product,result);
        else await reload();
      }catch(err){
        if(ticket!==generation)return;
        error(err);
        buttons.forEach(btn=>btn.disabled=false);
        if(action==="open"||action==="new")await reload();
      }
    }
    function edit(account,remove=false){
      editor.hidden=false;
      editor.innerHTML=`<form class="provider-actions">
        ${remove?`<p>${uiText("删除 {0} #{1}？该账号将退出所有群聊，历史对话和消息会保留。","Delete {0} #{1}? The account will leave all chats. Conversations and messages will be kept.",account.name,account.registration_no)}</p>`:
          `<label>${uiText("账号名称","Account name")} <input name="name" maxlength="80" required></label>`}
        <button type="button" class="btn">${uiText("取消","Cancel")}</button>
        <button class="btn primary" type="submit">${remove?uiText("确认删除","Delete account"):uiText("保存","Save")}</button></form>`;
      const form=$("form",editor),input=$("input",editor);
      if(input){input.value=account?.name||"";input.focus();}
      $("[type=button]",editor).onclick=()=>{editor.hidden=true;editor.replaceChildren();};
      form.onsubmit=ev=>{
        ev.preventDefault();
        if(input&&!input.value.trim()){input.focus();return;}
        submit(remove?"account_delete":account?"account_rename":"account_create",
          {...scope,registration_no:account?.registration_no,name:input?.value.trim()});
      };
      editor.scrollIntoView({block:"nearest"});
    }
    if(!items.length)root.append(element(`<p>${uiText("暂无账号。请先新增账号。","Add an account to get started.")}</p>`));
    for(const entry of items){
      const number=entry.registration_no;
      const available=entry.available&&(!archived||entry.current);
      const status=entry.current?uiText("当前注册号","Current registration"):
        entry.reason==="this_chat"?uiText("本群已有对话登录","Signed in to this chat"):
        entry.reason==="other_login"?uiText("已登录 · {0} / {1}","Signed in · {0} / {1}",entry.location.project,entry.location.chat):
        entry.reason==="external"?uiText("外部连接已登录，未绑定本群对话","External login without a conversation in this chat"):
        entry.reason==="bound"?uiText("此对话已登录，请先登出","Sign out of this conversation first"):
        entry.occupied?uiText("使用中","In use"):
        archived?uiText("已归档","Archived"):uiText("可用","Available");
      const name=`<strong>${escape(entry.name)} #${number}</strong><small>${status}</small>`;
      const row=element(`<div class="provider-actions">
        ${manage?`<div class="provider-row">${name}</div>`:
          `<button class="provider-row" data-choose ${available?"":"disabled"}>${name}${available?icon("chevron"):""}</button>`}
        ${manage?`<button class="btn" data-edit ${archived?"disabled":""}>${uiText("编辑","Edit")}</button>
        <button class="btn" data-remove ${archived||entry.occupied?"disabled":""}>${uiText("删除","Delete")}</button>`:""}</div>`);
      if(!manage)$("[data-choose]",row).onclick=()=>submit(thread?"open":"new",{...target,registration_no:number});
      else{
        $("[data-edit]",row).onclick=()=>edit(entry);
        $("[data-remove]",row).onclick=()=>edit(entry,true);
      }
      root.append(row);
    }
  }
  function open(product,thread){
    const ticket=reset();
    const scope={project_id,session_id,provider:product.id,thread_id:thread.id,registration_no:thread.registration_no,login_id:thread.login_id};
    const id=JSON.stringify(scope);
    if(!drafts.has(id))drafts.set(id,{text:"",images:[],key:crypto.randomUUID()});
    const draft=drafts.get(id);
    root.innerHTML=`<div class="provider-actions"><button class="btn" data-back>${uiText("对话列表","Conversations")}</button>
      <strong>${escape(thread.title)}</strong>
      <button class="btn" data-logout ${archived?"disabled":""}>${uiText("登出","Sign out")}</button>
      <button class="btn" data-leave ${archived?"disabled":""}>${uiText("退出群聊","Leave chat")}</button></div>
      <button class="btn" data-earlier hidden>${uiText("加载更早的消息","Load earlier messages")}</button>
      <div class="provider-log" role="log"></div><small role="status"></small>
      <form class="composer"><textarea rows="3" maxlength="65536" disabled ${uiAttr("placeholder","输入私聊消息…","Write a private message…")}></textarea>
      <div class="composer-footer"><button type="button" class="btn" data-stop hidden>${uiText("停止","Stop")}</button>
      <button type="submit" class="btn primary" disabled>${uiText("发送","Send")}</button></div></form>`;
    const form=$("form",root),editor=$("textarea",form),send=$("[type=submit]",form),stop=$("[data-stop]",form);
    const feed=$(".provider-log",root),status=$("[role=status]",root),leave=$("[data-leave]",root);
    let busy=false,locked=true,loading=false,again=false,cursor=null,items=[];
    const earlier=$("[data-earlier]",root);
    earlier.onclick=()=>refresh(true);
    editor.value=draft.text;
    const photos=product.capabilities.includes("images")?attachImages(form,editor,stop,draft,project_id,session_id,paint):null;
    function paint(){
      editor.disabled=locked||busy;
      send.disabled=editor.disabled||draft.uploading||(!draft.text.trim()&&!draft.images.length);
      photos?.paint();
    }
    editor.oninput=()=>{draft.text=editor.value;draft.key=crypto.randomUUID();paint();};
    editor.onkeydown=e=>{if(!e.isComposing&&e.key==="Enter"&&(e.metaKey||e.ctrlKey)){e.preventDefault();form.requestSubmit();}};
    $("[data-back]",root).onclick=()=>threads(product).catch(error);
    const signOut=$("[data-logout]",root);
    signOut.onclick=()=>logout(product,thread,signOut).catch(error);
    async function refresh(more=false){
      if(ticket!==generation)return;
      if(loading){again=true;return;}
      loading=true;
      earlier.disabled=true;
      try{
        const page=await call("history",more?{...scope,cursor}:scope);
        if(generation!==ticket)return;
        const height=feed.scrollHeight;
        const bottom=height-feed.scrollTop-feed.clientHeight<70;
        const start=page.items.length?items.findIndex(row=>row.id===page.items[0].id):-1;
        if(more){
          items=[...page.items,...items];
          cursor=page.cursor;
        }else{
          items=start>0?[...items.slice(0,start),...page.items]:page.items;
          if(start<=0)cursor=page.cursor;
        }
        earlier.hidden=cursor==null;
        const running=["running","waiting"].includes(page.state);
        locked=archived||page.read_only;
        leave.disabled=running||archived;
        stop.hidden=!running||!product.capabilities.includes("stop")||locked;
        status.textContent=page.detail||(page.pending?label("请在手机或原客户端处理确认请求。","Resolve the prompt on your phone or in the original client."):running?label("正在处理…","Working…"):"");
        feed.innerHTML=items.map(row=>`<div class="message-text ${row.role==="user"?"provider-user":""}">${imageLinks(row.image_ids,project_id)}${row.role==="activity"?escape(row.title):markdown(row.text)}</div>`).join("")+
          (page.live?`<div class="message-text">${markdown(page.live)}</div>`:"");
        if(more)feed.scrollTop+=feed.scrollHeight-height;
        else if(bottom)feed.scrollTop=feed.scrollHeight;
        paint();
      }catch(err){
        if(generation!==ticket)return;
        locked=true;paint();status.textContent=err.message;stream?.close();
        if(err.code==="LOGIN_CHANGED")threads(product).catch(error);
      }
      finally{loading=false;earlier.disabled=false;if(again){again=false;refresh();}}
    }
    form.onsubmit=async event=>{
      event.preventDefault();
      if(send.disabled)return;
      busy=true;paint();
      try{
        await call("send",{...scope,text:draft.text,image_ids:draft.images.map(i=>i.id),key:draft.key.replaceAll("-","")});
        editor.value=draft.text="";draft.key=crypto.randomUUID();photos?.clear();refresh();
      }catch(err){error(err);}
      finally{busy=false;paint();}
    };
    stop.onclick=()=>call("stop",scope).then(()=>refresh()).catch(error);
    leave.onclick=()=>call("leave",scope).then(()=>{drafts.delete(id);if(ticket===generation)return threads(product);}).catch(error);
    stream=new EventSource("/api/ui/conversation/events?"+new URLSearchParams(scope));
    stream.onmessage=()=>refresh();
    stream.onerror=()=>{if(ticket===generation)refresh();};
  }
  list(destination?.provider).catch(error);
}
