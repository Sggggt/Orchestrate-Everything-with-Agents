import { messageArrived } from "./motion.mjs";
import { reviewButton } from "./git-review.mjs";
import { usageHint } from "./usage.mjs";
import { childPanel } from "./subagents.mjs";
import { watchEarlier, followReader, atLatest, latestButton, mergeMessages } from "./history-window.mjs";
import { $, element, escape, icon, notify, modal } from "./ui.mjs";
import { uiText, uiAttr, label } from "./preferences.mjs";
import { markdown } from "./markdown.mjs";
import { streamMarkdown } from "./stream-markdown.mjs";
import { attachImages, imageLinks, openImage } from "./composer-images.mjs";
import { accountName, threadName, providerCall, productIcon, showProviders, closeProvider } from "./provider-tabs.mjs";

const settings=[
  ["model","模型","Model","chip"],["effort","推理强度","Reasoning effort","sliders"],
  ["permission","权限","Permissions","shield"],["approval","确认方式","Approval","check"],["window","上下文窗口","Context window","grid"]
];

export function messageRow(item,product,project){
  if(item.role==="activity"){
    return element(`<details class="native-activity" data-state="${escape(item.state)}">
      <summary>${icon(item.kind==="command"?"terminal":"sliders")}<span>${escape(item.title)}</span>
      ${item.state==="running"?'<i class="native-pulse"></i>':""}</summary><pre>${escape(item.text)}</pre></details>`);
  }
  if(item.group_mention){
    const {sender,user}=item.group_mention;
    return element(`<article class="native-message native-mention">
      <div class="native-text"><div class="native-mention-label">${icon("mail")} ${uiText("群聊提及","Group mention")} · ${user?uiText("你","You"):escape(sender||label("群成员","Group member"))} <b>@${escape(product.name)}</b></div>
      <div class="markdown">${markdown(item.text)}</div>${imageLinks(item.image_ids,project)}</div>
    </article>`);
  }
  const user=item.role==="user";
  return element(`<article class="native-message ${user?"native-user":"native-assistant"}">
    ${user?"":productIcon(product)}
    <div class="native-text"><div class="markdown">${markdown(item.text)}</div>${imageLinks(item.image_ids,project)}</div>
  </article>`);
}

export function drawApproval(pane,request,submit,{answerOnly=false}={}){
  if(!request){pane.replaceChildren();delete pane.dataset.request;return;}
  if(pane.dataset.request===request.id)return;
  pane.dataset.request=request.id;
  const fields=request.questions||[];
  pane.innerHTML=`<form>
    <strong>${answerOnly?icon("reply")+uiText("等待答复","Waiting for your reply"):icon("shield")+uiText("等待确认","Waiting for your approval")}</strong>
    ${request.prompt?`<pre>${escape(request.prompt)}</pre>`:""}
    ${fields.map((q,index)=>`<fieldset><legend>${escape(q.label)} ${q.required?"*":""}</legend>
      ${q.choices.map(choice=>`<label><input type="${q.multiple?"checkbox":"radio"}" name="q${index}" value="${escape(choice.id)}"> ${escape(choice.name)}</label>`).join("")}
      ${!q.choices.length||q.other?`<input type="${q.secret?"password":"text"}" autocomplete="off" name="text${index}" ${uiAttr("aria-label",q.label,q.label)}>`:""}
    </fieldset>`).join("")}
    <footer>${answerOnly?"":`<button class="btn" value="deny" formnovalidate>${uiText("拒绝","Deny")}</button>`}
    ${request.session?`<button class="btn" value="session">${uiText("本会话允许","Allow for session")}</button>`:""}
    <button class="btn primary" value="once">${fields.length?uiText("提交","Submit"):uiText("允许一次","Allow once")}</button></footer>
  </form>`;
  $("form",pane).onsubmit=async event=>{
    event.preventDefault();
    const choice=event.submitter?.value;
    if(!choice)return;
    const data=new FormData(event.target),answers=Object.create(null);
    if(choice!=="deny"){
      for(const [index,q] of fields.entries()){
        const other=data.get("text"+index);
        const values=other?[other]:data.getAll("q"+index);
        if(q.required&&!values.length){notify(label("请回答必填问题","Answer the required questions"),true);return;}
        if(values.length)answers[q.id]=values;
      }
    }
    const buttons=pane.querySelectorAll("button");
    buttons.forEach(b=>b.disabled=true);
    try{await submit({request_id:request.id,allow:choice!=="deny",session:choice==="session",answers});}
    catch(err){notify(err.message,true);buttons.forEach(b=>b.disabled=false);}
  };
}

export function renderProviderThread(app,root){
  const tab=app.state.providerTab;
  const {product,thread,draft,project,session}=tab;
  const scope={project_id:project,session_id:session,provider:product.id,thread_id:thread.id,
               registration_no:thread.registration_no,login_id:thread.login_id};
  const call=(action,args={})=>providerCall(action,{...scope,...args});
  const supports=feature=>product.capabilities.includes(feature);
  const archived=!!app.state.session?.archived;
  const style=product.presentation||"workspace";
  let active=true,stream,updating=false,changing=false,locked=true,running=false,loading=false,again=false;
  let cursor=null,items=[],controls=null,stage=null,connected=false,releasing=false;
  root.className="provider-thread";
  root.dataset.presentation=style;
  root.innerHTML=`<header class="native-header">
    <button class="icon-btn" data-back ${uiAttr("aria-label","返回对话列表","Back to conversations")}>${icon("chevron")}</button>
    ${productIcon(product)}<div class="native-title"><strong>${escape(threadName(product,thread))}</strong>
      <small data-membership></small></div>
    <button class="btn" type="button" data-children hidden></button>
    <button class="btn" data-join hidden>${uiText("加入群聊","Join group")}</button>
    <details class="context-menu native-actions">
      <summary ${uiAttr("aria-label","更多操作","More actions")}>${icon("more")}</summary>
      <div class="context-menu-panel">
        <button data-pick hidden>${uiText("选择群聊账号","Choose group account")}</button>
        <button data-copy>${uiText("复制对话编号","Copy chat ID")}</button>
        <button data-logout hidden>${uiText("退出账号","Sign out")}</button>
        <button data-leave hidden disabled>${uiText("退出群聊","Leave group")}</button>
      </div>
    </details>
  </header>
  <div class="native-scroll"><div class="native-column">
    <button class="btn" data-earlier hidden>${uiText("更早消息","Load earlier messages")}</button>
    <div class="native-start" hidden>${productIcon(product)}<h2>${escape(product.name)}</h2>
      <p>${uiText("今天想完成什么？","What would you like to work on?")}</p></div>
    <div class="native-log" role="log"></div><div class="native-live"></div>
  </div></div>
  <div class="native-bottom"><button class="btn child-jump" type="button" hidden>${uiText("回到最新","Jump to latest")}</button><div class="native-column">
    <div class="native-approval"></div>
    <div role="status" class="native-status">${uiText("正在连接…","Connecting…")}</div>
    <form class="native-composer">
      <textarea rows="2" maxlength="65536" disabled ${uiAttr("placeholder","向 {0} 发送消息…","Message {0}…",product.name)}></textarea>
      <div class="native-tools"><div class="native-controls"></div><div class="native-submit">
      <button type="button" class="native-stop" data-stop hidden ${uiAttr("aria-label","停止","Stop")}><i></i></button>
      <button type="submit" class="native-send" disabled ${uiAttr("aria-label","发送","Send")}>${icon("arrow")}</button>
      </div></div>
    </form>
    <div class="native-hint"><span data-notice></span><span data-account-usage></span><span data-usage></span></div>
  </div></div>`;
  const find=q=>$(q,root),form=find(".native-composer"),editor=find("textarea"),send=find(".native-send");
  const children=supports("children")?childPanel({button:find("[data-children]"),call,
    renderRow:item=>messageRow(item,product,project)}):null;
  const stop=find("[data-stop]"),leave=find("[data-leave]"),signOut=find("[data-logout]");
  const feed=find(".native-scroll"),log=find(".native-log"),status=find("[role=status]"),live=find(".native-live");
  const options=find(".native-controls"),notice=find("[data-notice]"),earlier=find("[data-earlier]");
  const review=app.state.project?.folder?reviewButton({projectId:project,input:editor}):null;
  if(review)options.append(review);
  const updateLatest=latestButton(feed,find(".child-jump"));
  const approval=find(".native-approval");
  const canEdit=()=>active&&!locked&&!draft.sending&&!changing&&!releasing;
  let photos,latestPage,renderStream;
  function updateHint(){
    if(!latestPage)return;
    usageHint(find("[data-account-usage]"),latestPage.usage_summary,product.name);
    const usage=latestPage.context_usage;
    find("[data-usage]").textContent=usage?.context_window_tokens?
      label("上下文 ","Context ")+Math.round(usage.input_tokens/usage.context_window_tokens*100)+"%":"";
    paint();
  }
  document.addEventListener("oea-language-change",updateHint);
  function paint(){
    editor.disabled=!canEdit();
    send.disabled=editor.disabled||draft.uploading||(!draft.text.trim()&&!draft.images.length);
    stop.hidden=!running||!supports("stop")||locked;
    const joined=!!thread.logged_in,join=find("[data-join]"),pick=find("[data-pick]");
    leave.hidden=signOut.hidden=!joined;
    join.hidden=pick.hidden=joined||archived;
    const membership=find("[data-membership]");
    const badge=joined?label("已加入群聊","In group"):label("私聊","Private chat");
    if(membership.textContent!==badge)membership.textContent=badge;
    join.disabled=pick.disabled=locked||draft.sending||releasing||changing;
    leave.disabled=locked||running||draft.sending||releasing||changing;
    signOut.disabled=!connected||archived||draft.sending||releasing||changing;
    for(const select of options.querySelectorAll("select"))select.disabled=!canEdit()||!controls?.editable||running;
    photos?.paint();
  }
  function resize(){
    editor.style.height="auto";
    editor.style.height=Math.min(editor.scrollHeight,192)+"px";
  }
  editor.value=draft.text;
  editor.oninput=()=>{draft.text=editor.value;draft.key=crypto.randomUUID();resize();paint();};
  editor.onkeydown=e=>{
    if(!e.isComposing&&e.key==="Enter"&&!e.shiftKey&&!e.altKey){e.preventDefault();if(!send.disabled)form.requestSubmit();}
  };
  if(supports("images"))photos=attachImages(form,editor,stop,draft,project,session,paint);
  paint();
  resize();
  feed.onclick=openImage;
  find("[data-back]").onclick=()=>showProviders(app,product.id);
  find("[data-copy]").onclick=async()=>{
    try{await navigator.clipboard.writeText(thread.id);notify(label("已复制对话编号","Chat ID copied"));}
    catch{notify(thread.id);}
  };
  function settingsView(view){
    controls=view;
    options.replaceChildren();
    notice.textContent=view.notice||"";
    for(const [key,zh,en,glyph] of settings){
      const descriptor=view[key];
      if(!descriptor?.choices?.length)continue;
      const field=element(`<label class="native-option" data-option="${key}">${icon(glyph)}
        <span>${uiText(zh,en)}</span><select ${uiAttr("aria-label",zh,en)}></select></label>`);
      const select=$("select",field);
      const choices=descriptor.choices;
      for(const item of choices){
        const opt=new Option(item.name,item.id);
        opt.title=item.description||item.name;
        select.add(opt);
      }
      select.value=descriptor.value;
      if(select.selectedIndex<0){
        const current=new Option(label("当前设置","Current"),"",true,true);
        current.disabled=true;
        select.add(current,0);
      }
      field.title=choices.find(item=>item.id===descriptor.value)?.description||label(zh,en);
      select.onchange=async()=>{
        const item=choices.find(o=>o.id===select.value);
        if(!item||item.id===descriptor.value||!canEdit())return;
        if(item.elevated&&!confirm(item.description||item.name)){select.value=descriptor.value;return;}
        changing=true;paint();
        try{
          const result=await call("configure",{option:key,value:item.id});
          if(active)settingsView(result);
        }catch(err){select.value=descriptor.value;notify(err.message,true);}
        finally{changing=false;paint();}
      };
      options.append(field);
    }
    if(review)options.append(review);
    if(!view.permission&&!view.approval&&!view.notice)notice.textContent=label("请在原应用中调整权限","Permissions are managed by the client");
    paint();
  }
  async function reloadSettings(){
    if(!supports("controls")||changing||updating||!active)return;
    updating=true;
    try{const result=await call("controls");if(active&&!changing)settingsView(result);}
    catch(err){if(active)notice.textContent=err.message;}
    finally{updating=false;}
  }
  function renderItems(){
    const existing=new Map([...log.children].map(node=>[node.dataset.id,node]));
    let next=log.firstChild;
    for(const item of items){
      const old=existing.get(item.id);
      let node=old;
      if(!node||node._item.text!==item.text||node._item.state!==item.state||node._item.title!==item.title||String(node._item.child_ids)!==String(item.child_ids)){
        node=messageRow(item,product,project);
        node.dataset.id=item.id;node._item=item;children?.decorate(node,item);
        if(old?.open)node.open=true;
        if(old===next){next=old.nextSibling;old.replaceWith(node);continue;}
        old?.remove();
      }
      if(node===next)next=next.nextSibling;
      else log.insertBefore(node,next);
    }
    while(next){const stale=next;next=next.nextSibling;stale.remove();}
  }
  async function refresh(more=false){
    if(!active||releasing)return;
    if(loading){again=true;return;}
    loading=true;earlier.disabled=true;
    try{
      const page=await call("history",more?{cursor}:{});
      if(!active||releasing)return;
      const restore=followReader(feed,".native-log > [data-id]",more);
      const previous=items.at(-1)?.id;
      const start=page.items.length?items.findIndex(row=>row.id===page.items[0].id):-1;
      if(more){items=mergeMessages(page.items,items);cursor=page.cursor===cursor?null:page.cursor;}
      else{
        items=start>0?[...items.slice(0,start),...page.items]:page.items;
        if(start<=0)cursor=page.cursor;
      }
      earlier.hidden=cursor==null;
      running=["running","waiting"].includes(page.state);
      locked=archived||!!page.read_only;
      const first=!tab.painted;tab.painted=true;
      connected=true;
      const changed=stage!==page.state;
      stage=page.state;
      status.textContent=page.detail||(archived?label("已归档","Archived"):page.read_only?label("只读","Read only"):
        page.pending?label("等待确认","Awaiting approval"):running?label("正在处理…","Working…"):"");
      status.classList.toggle("running",running);
      find(".native-start").hidden=!!(items.length||page.live||running);
      renderItems();
      if(!first&&!more&&items.length&&items.at(-1).id!==previous&&!live._text)messageArrived(log.lastElementChild);
      children?.update(items);
      if(live._text!==page.live){
        live._text=page.live;
        if(!page.live){live.replaceChildren();renderStream=null;}
        else{
          if(!renderStream){
            const row=messageRow({role:"assistant",text:""},product,project);
            live.replaceChildren(row);
            renderStream=streamMarkdown($(".markdown",row));
          }
          renderStream(page.live,page.attempt_id);
        }
      }
      latestPage=page;updateHint();
      drawApproval(approval,!locked&&supports("approve")?page.pending:null,async args=>{
        await call("approve",args);await refresh();
      });
      if(first)feed.scrollTop=tab.scroll??feed.scrollHeight;
      else restore();
      updateLatest();
      if(first||changed&&!running)reloadSettings();
      paint();
    }catch(err){
      if(!active||releasing)return;
      locked=true;connected=false;paint();status.textContent=err.message;
      if(err.code==="LOGIN_CHANGED"){
        const directory=await providerCall("threads",{project_id:project,session_id:session,provider:product.id}).catch(()=>null);
        const current=directory?.items.find(t=>t.id===thread.id&&t.login_id&&t.login_id!==thread.login_id);
        if(active&&current){rebind(current);return;}
      }
      if(["LOGIN_CHANGED","PLUGIN_DISABLED","NOT_FOUND","SESSION_DELETED","PROJECT_UNAVAILABLE"].includes(err.code)){
        stream?.close();
        closeProvider(app,tab,{directory:true});
      }else{
        const retry=element(`<button class="btn">${uiText("重试","Retry")}</button>`);
        retry.onclick=()=>refresh();status.append(retry);
      }
    }finally{
      loading=false;earlier.disabled=false;
      if(again){again=false;refresh();}
    }
  }
  watchEarlier(feed,()=>earlier,()=>cursor);
  earlier.onclick=()=>refresh(true);
  form.onsubmit=async event=>{
    event.preventDefault();
    if(send.disabled)return;
    draft.sending=true;paint();
    try{
      await call("send",{text:draft.text,image_ids:draft.images.map(i=>i.id),key:draft.key.replaceAll("-","")});
      draft.text="";draft.images=[];draft.key=crypto.randomUUID();
      if(active){editor.value="";resize();photos?.clear();refresh();}
    }catch(err){notify(err.message,true);}
    finally{
      draft.sending=false;
      if(active){paint();editor.focus();}
      else if(app.state.page==="provider"&&app.state.providerTab===tab)app.render();
    }
  };
  stop.onclick=async()=>{
    stop.disabled=true;
    try{await call("stop");await refresh();}catch(err){notify(err.message,true);}
    finally{stop.disabled=false;}
  };
  function rebind(next){
    Object.assign(thread,next);
    Object.assign(scope,{login_id:next.login_id,registration_no:next.registration_no});
    find(".native-title strong").textContent=threadName(product,next);
    app.refreshFrame();
    releasing=false;paint();refresh();
  }
  async function join(number){
    if(!active||releasing)return;
    releasing=true;paint();
    try{
      const next=await call("join",{key:crypto.randomUUID().replaceAll("-",""),registration_no:number??null});
      if(active)rebind(next);
    }catch(err){releasing=false;notify(err.message,true);paint();}
  }
  async function choose(manual){
    const {items}=await providerCall("accounts",{project_id:project,session_id:session,provider:product.id,thread_id:thread.id});
    if(!active||thread.logged_in)return;
    const free=items.filter(i=>i.available);
    const prior=free.find(i=>i.registration_no===thread.last_registration_no);
    if(!manual&&!free.length&&!thread.last_registration_no)return join();
    if(!manual&&prior)return join(prior.registration_no);
    const body=element(`<div class="provider-chat">
      ${items.map(i=>`<button class="provider-row" data-number="${i.registration_no}" ${i.available?"":"disabled"}>
        <strong>${escape(accountName(i,items))}</strong>
        <small>${i.available?(i===prior?uiText("上次使用","Last used"):""):uiText("使用中","In use")}</small></button>`).join("")}
      <button class="btn primary" data-number="">${uiText("新建并加入","Create account and join")}</button></div>`);
    const close=modal(label("加入群聊","Join group"),body);
    for(const btn of body.querySelectorAll("[data-number]"))btn.onclick=()=>{close();join(Number(btn.dataset.number)||null);};
  }
  find("[data-join]").onclick=()=>choose(false).catch(err=>notify(err.message,true));
  find("[data-pick]").onclick=()=>choose(true).catch(err=>notify(err.message,true));
  async function release(action){
    if(releasing)return;
    releasing=true;
    paint();
    try{
      const result=await call(action);
      if(active&&result.thread)rebind(result.thread);
      else if(active)closeProvider(app,tab,{directory:true});
    }catch(err){releasing=false;notify(err.message,true);paint();refresh();}
  }
  signOut.onclick=()=>release("logout");
  leave.onclick=()=>release("leave");
  app.disposeProvider=()=>{
    review?.dismiss?.();
    document.removeEventListener("oea-language-change",updateHint);
    active=false;stream?.close();children?.close();tab.painted=false;
    tab.scroll=atLatest(feed)?null:feed.scrollTop;
    app.disposeProvider=null;app.onProviderChange=null;
  };
  app.onProviderChange=()=>refresh();
  stream=new EventSource("/api/ui/conversation/events?"+new URLSearchParams(scope));
  stream.onmessage=event=>{
    if(children){
      children.refresh();
      if(event.data?.includes("child_id"))children.update(items,true);
    }
    refresh();
  };
  stream.onerror=()=>refresh();
  refresh();
}
