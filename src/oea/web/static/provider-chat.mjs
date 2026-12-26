import { projectedDirectory } from "./peer-provider.mjs";
import { $, element, escape, icon, notify } from "./ui.mjs";
import { uiText, label, uiAttr } from "./preferences.mjs";
import { providerCall as call, productIcon, openProvider, showProviders, closeProvider } from "./provider-tabs.mjs";

const key=()=>crypto.randomUUID().replaceAll("-","");

export function renderProviderDirectory(app,root){
  const s=app.state, project_id=s.project.id, session_id=s.session.id, archived=!!s.session.archived;
  let generation=0,mode="home",active=true;
  root.className="provider-directory provider-chat";
  app.disposeProvider=()=>{active=false;generation++;app.onProviderChange=null;app.disposeProvider=null;};
  app.onProviderChange=()=>{
    if(mode==="home")list().catch(error);
    else if(mode==="threads")list(s.providerFilter).catch(error);
  };
  function error(err){
    if(!active)return;
    notify(err.message,true);
    if(root.querySelector("[data-loading]")){
      root.innerHTML=`<button class="btn" data-retry>${uiText("返回产品列表","Back to providers")}</button>`;
      $("[data-retry]",root).onclick=()=>list().catch(error);
    }
  }
  function reset(next){
    mode=next;
    root.innerHTML=`<p data-loading>${uiText("正在连接…","Connecting…")}</p>`;
    return ++generation;
  }
  async function list(providerId){
    const ticket=reset("home");
    const {items,threads:recent}=await call("home",{project_id,session_id});
    if(ticket!==generation)return;
    const byId=new Map(items.map(item=>[item.id,item]));
    const selected=byId.get(providerId);
    if(selected)return threads(selected);
    s.providerFilter=null;
    root.innerHTML=`<header class="provider-heading"><h1>${uiText("其他 Agent","Other agents")}</h1>
      <button class="btn" data-refresh>${uiText("刷新","Refresh")}</button></header>
      <div class="provider-products"></div>
      <header class="provider-heading"><h2>${uiText("本群对话","Group conversations")}</h2>
      <div class="provider-filters"><button data-filter="managed">${uiText("OEA 创建","Created in OEA")}</button>
      <button data-filter="external">${uiText("外部接入","External")}</button></div></header>
      <div class="provider-recent"></div>`;
    $("[data-refresh]",root).onclick=()=>list().catch(error);
    for(const product of items){
      const count=recent.filter(t=>t.provider===product.id).length;
      const card=element(`<button class="provider-product">${productIcon(product)}
        <strong>${escape(product.name)}</strong><small>${product.available?uiText("{0} 个会话",count===1?"{0} conversation":"{0} conversations",count):uiText("暂不可用","Unavailable")}</small>${icon("chevron")}</button>`);
      card.onclick=()=>threads(product).catch(error);
      $(".provider-products",root).append(card);
    }
    if(!items.length)$(".provider-products",root).innerHTML=uiText("请先启用对话插件。","Enable a conversation plugin first.");
    const results=$(".provider-recent",root);
    function filter(source){
      s.providerSource=source;
      for(const button of root.querySelectorAll("[data-filter]"))button.setAttribute("aria-pressed",button.dataset.filter===source);
      results.replaceChildren();
      for(const thread of recent){
        if(thread.managed===(source==="managed")&&byId.has(thread.provider))results.append(threadRow(byId.get(thread.provider),thread));
      }
      if(!results.children.length)results.innerHTML=`<p class="provider-empty">${source==="managed"?
        uiText("本群还没有由 OEA 创建的对话。选择上方产品即可新建。","Choose a product above to start this group’s first conversation in OEA."):
        uiText("本群还没有关联原生 ID 的外部会话。","No external conversations with a native ID in this group.")}</p>`;
    }
    for(const button of root.querySelectorAll("[data-filter]"))button.onclick=()=>filter(button.dataset.filter);
    filter(s.providerSource||"managed");
    projectedDirectory(app,root);
  }
  function threadRow(product,thread){
    const status=thread.logged_in?uiText("已登录","Signed in"):uiText("历史","History");
    const source=thread.managed?uiText("OEA 创建","Created in OEA"):uiText("外部接入","External");
    const opened=s.providerTabs?.some(t=>t.product.id===product.id&&t.thread.id===thread.id);
    const row=element(`<div class="provider-entry">
      <button class="provider-row" ${!product.available||archived&&!thread.logged_in?"disabled":""} title="${escape(product.name+" · "+thread.id)}">
        ${productIcon(product)}<span><strong>${escape(thread.title)}</strong>
        <small>${escape(product.name)} · ${source} · ${escape(thread.id.slice(-8))}</small></span>
        <small class="provider-date">${escape(new Date(thread.updated_at).toLocaleString())}</small>
        <small class="${thread.logged_in?"online":""}">${opened&&thread.logged_in?uiText("已打开","Open"):status}</small>${icon("chevron")}
      </button></div>`);
    $("button",row).onclick=()=>thread.logged_in?openProvider(app,product,thread):accounts(product,thread).catch(error);
    if(thread.logged_in&&!archived){
      const exit=element(`<button class="btn" data-logout>${uiText("登出","Sign out")}</button>`);
      exit.onclick=async()=>{
        exit.disabled=true;
        try{
          await call("logout",{project_id,session_id,provider:product.id,thread_id:thread.id,
            registration_no:thread.registration_no,login_id:thread.login_id});
          if(!active)return;
          const tab=s.providerTabs?.find(t=>t.product.id===product.id&&t.thread.login_id===thread.login_id);
          if(tab)closeProvider(app,tab);
          notify(label("已登出，保留群聊成员和历史对话。","Signed out. Membership and history are preserved."));
          await list(s.providerFilter);
        }catch(err){exit.disabled=false;error(err);}
      };
      row.append(exit);
    }
    return row;
  }
  async function threads(product){
    s.providerFilter=product.id;
    const ticket=reset("threads");
    const {items,other_chats=[]}=await call("threads",{project_id,session_id,provider:product.id});
    if(ticket!==generation)return;
    root.innerHTML=`<div class="provider-actions"><button class="btn" data-products>${uiText("返回","Back")}</button>
      ${productIcon(product)}<strong>${escape(product.name)}</strong>
      <button class="btn" data-manage>${uiText("账号管理","Manage accounts")}</button>
      <button class="btn primary" data-new ${archived||!product.available?"disabled":""}>${uiText("新建对话","New conversation")}</button></div>`;
    $("[data-products]",root).onclick=()=>list().catch(error);
    $("[data-manage]",root).onclick=()=>accounts(product,null,true).catch(error);
    $("[data-new]",root).onclick=()=>accounts(product).catch(error);
    if(!product.available)root.append(element(`<p>${escape(product.detail)}</p>`));
    for(const thread of items)root.append(threadRow(product,thread));
    if(!items.length)root.append(element(`<p class="provider-empty">${uiText("本群暂无对话。离线注册号可用于新建对话。","No conversations here. You can reuse a signed-out registration for a new conversation.")}</p>`));
    if(other_chats.length)root.append(element(`<h2>${uiText("其他群聊中的对话","Conversations in other chats")}</h2>`));
    for(const group of other_chats){
      const numbers=group.numbers.map(n=>"#"+n).join(" · ");
      const link=element(`<button class="provider-row">
        <strong>${escape(group.project)} / ${escape(group.chat)}</strong>
        <small>${escape(numbers)} · ${uiText("{0} 条对话","{0} conversations",group.total)}</small>
        ${icon("chevron")}</button>`);
      link.onclick=async()=>{
        try{
          link.disabled=true;
          while(!s.projects.some(p=>p.id===group.project_id)&&s.projectCursor!=null)await app.loadMoreProjects();
          if(!active)return;
          if(project_id!==group.project_id)await app.selectProject(group.project_id);
          if(s.project?.id!==group.project_id)return;
          while(!s.sessions.some(c=>c.id===group.session_id)&&s.sessionCursor!=null)await app.loadMoreSessions();
          if(!s.sessions.some(c=>c.id===group.session_id))throw new Error(label("群聊已不可用","Chat unavailable"));
          await app.selectSession(group.session_id);
          if(s.session?.id===group.session_id)await showProviders(app,product.id);
        }catch(err){notify(err.message,true);link.disabled=false;}
      };
      root.append(link);
    }
  }
  async function accounts(product,thread=null,manage=false){
    const ticket=reset('accounts');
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
        if(action==="open"||action==="new")await openProvider(app,product,result);
        else await reload();
      }catch(err){
        if(ticket!==generation)return;
        error(err);
        buttons.forEach(btn=>btn.disabled=false);
        if(action==="open"||action==="new")await reload();
      }
    }
    let launch;
    if(!manage&&!thread&&product.launch_modes?.length){
      launch=element(`<label class="provider-launch">${uiText("启动权限","Launch permissions")}<select>
        <option value="">${label("默认","Default")}</option>
        ${product.launch_modes.map(m=>`<option value="${escape(m.id)}">${escape(m.name)}</option>`).join("")}</select><small></small></label>`);
      $("select",launch).onchange=e=>$("small",launch).textContent=product.launch_modes.find(m=>m.id===e.target.value)?.description||"";
      root.append(launch);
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
      if(!manage)$("[data-choose]",row).onclick=()=>submit(thread?"open":"new",{...target,registration_no:number,...(launch&&$("select",launch).value?{launch_mode:$("select",launch).value}:{})});
      else{
        $("[data-edit]",row).onclick=()=>edit(entry);
        $("[data-remove]",row).onclick=()=>edit(entry,true);
      }
      root.append(row);
    }
  }
  list(s.providerFilter).catch(error);
}
