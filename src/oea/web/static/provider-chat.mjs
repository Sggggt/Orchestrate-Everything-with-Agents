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
  if(!response.ok||body.error)throw new Error(body.error?.safe_message||label("无法打开对话","Conversation unavailable"));
  return body.result;
}

export function openProviderChat(project_id,session_id,archived){
  const root=element('<div class="provider-chat"></div>');
  modal(message("其他 Agent","Other agents"),root,{size:"wide"});
  let stream, generation=0;
  const observer=new MutationObserver(()=>{
    if(!root.isConnected){generation++;stream?.close();observer.disconnect();}
  });
  observer.observe($("#modal-root"),{childList:true,subtree:true});
  const error=err=>notify(err.message,true);
  function reset(){
    stream?.close();
    root.innerHTML=`<p>${uiText("正在连接…","Connecting…")}</p>`;
    return ++generation;
  }
  async function list(){
    const ticket=reset();
    const {items}=await call("list",{project_id});
    if(ticket!==generation)return;
    root.innerHTML=`<p>${uiText("选择产品，查看当前群聊已登录的对话。","Choose a product to see conversations signed in to this chat.")}</p>`;
    for(const product of items){
      const row=element(`<button class="provider-row" ${product.available?"":"disabled"}>${icon("terminal")}<strong>${escape(product.name)}</strong>
        <small>${escape(product.detail)}</small>${icon("chevron")}</button>`);
      row.onclick=()=>threads(product,true).catch(error);
      root.append(row);
    }
    if(!items.length)root.innerHTML=uiText("请先启用对话插件。","Enable a conversation plugin first.");
  }
  async function threads(product,direct){
    const ticket=reset();
    const scope={project_id,session_id,provider:product.id};
    const {items}=await call("threads",scope);
    if(ticket!==generation)return;
    if(direct&&items.length===1)return open(product,items[0]);
    root.innerHTML=`<div class="provider-actions"><button class="btn" data-products>${uiText("返回","Back")}</button>
      <strong>${escape(product.name)}</strong><button class="btn primary" data-new ${archived?"disabled":""}>${uiText("新建并加入群聊","New and join chat")}</button></div>`;
    $("[data-products]",root).onclick=()=>list().catch(error);
    $("[data-new]",root).onclick=async event=>{
      const button=event.currentTarget;
      button.disabled=true;
      try{
        const created=await call("new",{...scope,key:crypto.randomUUID().replaceAll("-","")});
        if(generation===ticket)open(product,created);
      }catch(err){error(err);button.disabled=false;}
    };
    for(const thread of items){
      const row=element(`<button class="provider-row">${escape(thread.title)}${icon("chevron")}</button>`);
      row.onclick=()=>open(product,thread);
      root.append(row);
    }
    if(!items.length)root.insertAdjacentHTML("beforeend",`<p>${uiText("本群暂时没有可打开的对话。","No available conversations in this chat.")}</p>`);
  }
  function open(product,thread){
    const ticket=reset();
    const scope={project_id,session_id,provider:product.id,thread_id:thread.id};
    const id=JSON.stringify(scope);
    if(!drafts.has(id))drafts.set(id,{text:"",images:[],key:crypto.randomUUID()});
    const draft=drafts.get(id);
    root.innerHTML=`<div class="provider-actions"><button class="btn" data-back>${uiText("对话列表","Conversations")}</button>
      <strong>${escape(thread.title)}</strong><button class="btn" data-leave>${uiText("退出群聊","Leave chat")}</button></div>
      <div class="provider-log" role="log"></div><small role="status"></small>
      <form class="composer"><textarea rows="3" maxlength="65536" disabled ${uiAttr("placeholder","输入私聊消息…","Write a private message…")}></textarea>
      <div class="composer-footer"><button type="button" class="btn" data-stop hidden>${uiText("停止","Stop")}</button>
      <button type="submit" class="btn primary" disabled>${uiText("发送","Send")}</button></div></form>`;
    const form=$("form",root),editor=$("textarea",form),send=$("[type=submit]",form),stop=$("[data-stop]",form);
    const feed=$(".provider-log",root),status=$("[role=status]",root),leave=$("[data-leave]",root);
    let busy=false,locked=true,loading=false,again=false;
    editor.value=draft.text;
    const photos=product.capabilities.includes("images")?attachImages(form,editor,stop,draft,project_id,session_id,paint):null;
    function paint(){
      editor.disabled=locked||busy;
      send.disabled=editor.disabled||draft.uploading||(!draft.text.trim()&&!draft.images.length);
      photos?.paint();
    }
    editor.oninput=()=>{draft.text=editor.value;draft.key=crypto.randomUUID();paint();};
    editor.onkeydown=e=>{if(!e.isComposing&&e.key==="Enter"&&(e.metaKey||e.ctrlKey)){e.preventDefault();form.requestSubmit();}};
    $("[data-back]",root).onclick=()=>threads(product,false).catch(error);
    async function refresh(){
      if(ticket!==generation)return;
      if(loading){again=true;return;}
      loading=true;
      try{
        const page=await call("history",scope);
        if(generation!==ticket)return;
        const bottom=feed.scrollHeight-feed.scrollTop-feed.clientHeight<70;
        const running=["running","waiting"].includes(page.state);
        locked=archived||page.read_only;
        leave.disabled=running||archived;
        stop.hidden=!running||!product.capabilities.includes("stop")||locked;
        status.textContent=page.detail||(page.pending?label("请在手机或原客户端处理确认请求。","Resolve the prompt on your phone or in the original client."):running?label("正在处理…","Working…"):"");
        feed.innerHTML=page.items.map(row=>`<div class="message-text ${row.role==="user"?"provider-user":""}">${imageLinks(row.image_ids,project_id)}${row.role==="activity"?escape(row.title):markdown(row.text)}</div>`).join("")+
          (page.live?`<div class="message-text">${markdown(page.live)}</div>`:"");
        if(bottom)feed.scrollTop=feed.scrollHeight;
        paint();
      }catch(err){if(generation===ticket){locked=true;paint();status.textContent=err.message;stream?.close();}}
      finally{loading=false;if(again){again=false;refresh();}}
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
    stop.onclick=()=>call("stop",scope).then(refresh).catch(error);
    leave.onclick=()=>call("leave",scope).then(()=>{drafts.delete(id);if(ticket===generation)return threads(product,false);}).catch(error);
    stream=new EventSource("/api/ui/conversation/events?"+new URLSearchParams(scope));
    stream.onmessage=refresh;
    stream.onerror=()=>{status.textContent=label("对话连接中断，请从列表重新打开。","Connection lost. Reopen the conversation.");};
  }
  list().catch(error);
}
