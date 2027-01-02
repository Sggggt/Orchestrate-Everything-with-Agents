import { $, icon, element, escape as e, modal, notify, rpc, dateMarkup } from "./ui.mjs";
import { message, uiText as t, uiAttr, uiOption, label } from "./preferences.mjs";
import { action, bindSharing, choices, deviceBadge, failure, sharingFields, skeleton, workspacePreview, wakeFields, wakeSettings } from "./peer-ui.mjs";
import { renderDevices, updateDevice } from "./mobile.mjs";
import { renderShared, remoteKey } from "./peer-project.mjs";
export { visibilityChoice, showAccess } from "./peer-ui.mjs";

async function allPages(operation,params,signal){
  const items=[];
  let cursor;
  do{
    const page=await rpc(operation,cursor==null?params:{...params,cursor},signal);
    items.push(...page.items);
    cursor=page.cursor;
  }while(cursor!=null&&!signal.aborted);
  return items;
}

const inboxQuery=tab=>tab==="messages"?{kind:"messages"}:{status:tab||"all"};

export function initPeers(app){
  const s=app.state;
  let read;
  const acknowledging=new Set();
  s.peerCache=new Map();
  app.refreshPeers=async()=>{
    read?.abort();
    const {signal}=read=new AbortController();
    try{
      const tab=s.inboxFilter||"all";
      const [peerList,peerInbox,peerCatalog,filtered]=await Promise.all([
        rpc("peers.list",{},signal),rpc("inbox.list",{},signal),rpc("peers.catalog",{},signal),
        tab==="all"?null:rpc("inbox.list",inboxQuery(tab),signal)]);
      if(signal.aborted)return;
      const hasDesktop=peerList.items.some(p=>p.kind==="desktop"&&!["blocked","revoked"].includes(p.state));
      const [hosted,outgoing]=hasDesktop?await Promise.all([
        rpc("peers.hosted_providers",{},signal),allPages("peers.outgoing",{},signal)
      ]):[{items:[]},[]];
      if(signal.aborted)return;
      Object.assign(s,{peerList,peerInbox,inboxPage:filtered||peerInbox,peerCatalog,hostedTools:hosted.items});
      s.outgoing=[];
      for(const row of outgoing){
        if(["pending","processing","awaiting_approval"].includes(row.status)){s.outgoing.push(row);continue;}
        const key=row.peer_id+":"+row.request_id;
        if(acknowledging.has(key))continue;
        acknowledging.add(key);
        const result=states[row.status]||["申请已有结果，请查看","Request updated"];
        notify(message(...result),row.status==="conflict");
        rpc("peers.acknowledge",{peer_id:row.peer_id,request_id:row.request_id}).catch(failure)
          .finally(()=>acknowledging.delete(key));
      }
      const known=new Set(peerCatalog.items.map(remoteKey));
      for(const [key,entry] of s.peerCache)if(!known.has(key)){
        entry.closeEditor?.();
        s.peerCache.delete(key);
      }
      if(s.remote){
        s.remote=peerCatalog.items.find(p=>remoteKey(p)===remoteKey(s.remote));
        if(!s.remote&&s.page==="shared"){
          notify(message("此项目已停止共享。","This project is no longer shared."));
          return app.navigate("devices");
        }
      }
      for(const b of document.querySelectorAll("[data-open-peer]")){
        if(!known.has(b.dataset.openPeer))b.remove();
      }
      if($("#project-select"))app.refreshFrame();
      for(const tab of s.providerTabs||[]){
        const device=tab.product.device;
        if(!device)continue;
        const row=peerList.items.find(p=>p.peer_id===device.peer_id);
        if(row)Object.assign(device,{online:row.online,display_name:row.display_name});
        else device.online=false;
      }
      app.onPeerChange?.();
      if(s.page==="shared"&&app.refreshHandoff&&s.remote?.online){
        app.refreshHandoff();return;
      }
      if(s.page==="shared"&&app.remoteChildren?.open()&&s.remote?.online){
        app.remoteChildren.refresh();return;
      }
      if(["devices","inbox","shared"].includes(s.page)&&$("#page"))renderPeers(app,$("#page"));
    }catch(error){if(!signal.aborted)failure(error);}
  };
  app.showSharedProjects=device=>{
    const projects=s.peerCatalog.items.filter(p=>p.peer_id===device.peer_id);
    const body=element(`<div class="peer-form">${deviceBadge(device)}
      ${projects.map(p=>`<button class="btn" data-open-peer="${e(remoteKey(p))}">${icon("folder")}${e(p.name)}</button>`).join("")||t("没有共享项目","No shared projects")}</div>`);
    const close=modal(message("共享项目","Shared projects"),body);
    for(const button of body.querySelectorAll("[data-open-peer]"))button.onclick=()=>{
      s.remote=s.peerCatalog.items.find(p=>remoteKey(p)===button.dataset.openPeer);
      close();
      if(s.remote)app.navigate("shared");
    };
  };
  const events=new EventSource("/api/ui/peer-events");
  events.onmessage=app.refreshPeers;
  let retry=false;
  events.onerror=()=>{retry=true;};
  events.onopen=()=>{if(retry)app.refreshPeers();retry=false;};
  app.refreshPeers();
}

export async function sharingDialog(app,project,updated){
  const content=element(`<div class="peer-form">${skeleton()}</div>`);
  const close=modal(project?message("多机协作","Device collaboration"):message("第三方工具共享","Tool sharing"),content);
  let request,tool="*";
  close.onclose=()=>request?.abort();
  try{
    const select=element(`<select ${uiAttr("aria-label","第三方工具共享","Tool sharing")}><option value="*" ${uiOption("所有可共享工具","All shareable tools")}>${label("所有可共享工具","All shareable tools")}</option></select>`);
    const body=element("<form class='peer-form' data-lock></form>");
    const load=async()=>{
      request?.abort();
      const {signal}=request=new AbortController();
      const params=project?{project_id:project.id}:{provider_id:tool};
      body.innerHTML=skeleton();
      const result=await rpc(project?"peers.sharing":"peers.provider_sharing",params,signal);
      if(signal.aborted)return;
      if(!project&&tool!=="*"&&result.inherited){
        Object.assign(result,await rpc("peers.provider_sharing",{provider_id:"*"},signal));
      }
      if(signal.aborted)return;
      body.innerHTML=`${sharingFields(result,app.state.peerList?.items||[],!project)}
        <button type="submit" class="btn primary">${icon("check")}${t("保存","Save")}</button>`;
      const read=bindSharing(body,result,app.state.peerList?.items||[]);
      body.onsubmit=event=>{
        event.preventDefault();
        const data={...params,...read()};
        if(project)Object.assign(data,{approval_required:body.elements.approval_required.checked,expected_revision:result.revision});
        action($("button[type=submit]",body),async()=>{
          const saved=await rpc(project?"peers.set_sharing":"peers.set_provider_sharing",data);
          if(project){Object.assign(project,saved);updated?.(result.revision,saved.revision);}
          close();
          await app.refreshPeers();
        });
      };
    };
    if(!project){
      const supported=app.state.peerList?.supported_providers||[];
      for(const item of supported)select.append(new Option(item.name,item.id));
      const protocol=await (await fetch("/api/protocol",{signal:(request=new AbortController()).signal})).json();
      for(const item of protocol.agent_providers||[]){
        if(supported.some(row=>row.id===item.id))continue;
        const option=element(`<option disabled ${uiOption("{0} · 仅限本机使用","{0} · Local only",item.name)}></option>`);
        option.textContent=item.name+label(" · 仅限本机使用"," · Local only");
        select.append(option);
      }
      const tools=element('<div class="peer-column"></div>');
      select.onchange=()=>{
        tool=select.value;
        hostedTools(app,tools,tool);
        load().catch(failure);
      };
      content.replaceChildren(select,body,tools);
      hostedTools(app,tools,tool);
    }else{
      const tools=element(`<button class="btn">${icon("plug")}${t("第三方工具共享","Tool sharing")}</button>`);
      tools.onclick=()=>sharingDialog(app);
      content.replaceChildren(body,tools);
    }
    await load();
  }catch(error){close();failure(error);}
}

const titles={
  approval:["项目变更申请","Project change request"],workspace:["对方助手正在等待确认","An assistant needs your approval"],
  message:["协作消息","Message"],notice:["通知","Notice"],
};
const fields={
  provider:["第三方工具","Tool"],name:["名称","Name"],description:["描述","Description"],instructions:["指令","Instructions"],
  enabled:["启用","Enabled"],model_ref:["模型","Model"],archived:["归档","Archived"],removed:["删除","Deleted"],
};
const states={
  approved:["已同意","Approved"],rejected:["已拒绝","Declined"],read:["已读","Read"],
  conflict:["内容已变化，申请未生效","Content changed. Request not applied."],cancelled:["已取消","Cancelled"],
  expired:["已过期","Expired"],completed:["已完成","Completed"],failed:["执行失败","Failed"],
};
const printable=value=>typeof value==="object"&&value!==null?e(value.system??"—"):value==null?"—":typeof value==="boolean"?value?t("是","Yes"):t("否","No"):e(value);

export function inboxCards(items,devices,projects){
  return items.map(item=>{
    const device=devices.find(d=>d.peer_id===item.peer_id);
    const project=projects.find(p=>p.id===item.project_id);
    const workspace=item.kind==="workspace",pending=item.status==="pending";
    return `<article class="peer-card ${workspace&&pending?"waiting":""}" data-request="${e(item.id)}" data-lock>
      <div class="peer-row">${deviceBadge(device||item)}
        <strong>${t(...(titles[item.kind]||titles.notice))}</strong>
        <small>${dateMarkup(item.created_at)}</small>
      </div>
      ${!workspace&&project&&item.summary!==project.name?`<strong>${e(project.name)}</strong>`:""}
      <div class="peer-summary">${workspace?workspacePreview(item):e(item.summary)}</div>
      ${(item.diff||[]).map(diff=>`<div class="peer-diff"><b>${fields[diff.field]?t(...fields[diff.field]):t("内容","Content")}</b>
        <del>${printable(diff.before)}</del><ins>${printable(diff.after)}</ins></div>`).join("")}
      <footer class="peer-row">${pending?`<button class="btn primary" data-decide="yes">${icon("check")}${workspace?t("允许本次","Allow once"):t("同意","Approve")}</button>
        <button class="btn" data-decide="no">${t("拒绝","Decline")}</button>`:
        item.status==="unread"?`<button class="btn" data-decide="read">${t("标为已读","Mark as read")}</button>`:
        t(...(states[item.status]||["等待处理结果","Waiting for an update"]))}
        ${item.kind==="message"&&device?.online?`<button class="btn" data-reply="${e(item.peer_id)}">${icon("reply")}${t("回复","Reply")}</button>`:""}
      </footer>
    </article>`;
  }).join("");
}

function inbox(app,root){
  const s=app.state,tab=s.inboxFilter||"all",page=s.inboxPage;
  const list=page.items;
  root.innerHTML=`<section class="peer-page">
    <div class="peer-row"><h1>${t("收件箱","Inbox")}</h1>
      <button class="btn" data-refresh>${icon("refresh")}${t("刷新","Refresh")}</button></div>
    ${choices("filter",[["all","全部","All"],["pending","待我处理","Needs my attention"],["processed","已处理","Processed"],["messages","协作消息","Messages"]],tab)}
    <div data-hosted></div>
    <div data-cards>${inboxCards(list,s.peerList.items,s.projects)||`<div class="peer-empty">${icon("mail")}${t("这里还没有消息","No messages here yet")}</div>`}</div>
    ${page.cursor?`<button class="btn" data-more>${t("更早消息","Load earlier messages")}</button>`:""}
  </section>`;
  if(tab==="all"||tab==="pending")hostedRequests(app,$("[data-hosted]",root));
  $("[data-refresh]",root).onclick=event=>action(event.currentTarget,app.refreshPeers);
  $(".peer-choices",root).onchange=event=>{s.inboxFilter=event.target.value;app.refreshPeers();};
  const more=$("[data-more]",root);
  if(more)more.onclick=()=>action(more,async()=>{
    const older=await rpc("inbox.list",{...inboxQuery(tab),cursor:page.cursor});
    if(s.page!=="inbox"||s.inboxPage!==page)return;
    page.cursor=older.cursor;
    page.items.push(...older.items);
    inbox(app,root);
  },null);
  for(const button of root.querySelectorAll("[data-decide]")){
    button.onclick=()=>decideRequest(app,button,button.closest("[data-request]").dataset.request,button.dataset.decide);
  }
  for(const b of root.querySelectorAll("[data-reply]"))b.onclick=()=>updateDevice(app,s.peerList.items.find(p=>p.peer_id===b.dataset.reply),"message",b);
}

export function renderPeers(app,root){
  app.disposePeers?.();
  const s=app.state;
  if(!s.peerList){root.innerHTML=skeleton();return;}
  if(s.page==="devices")return renderDevices(app,root,()=>sharingDialog(app));
  if(s.page==="inbox")return inbox(app,root);
  return renderShared(app,root);
}

export function decideRequest(app,button,request_id,decision){
  return action(button,async()=>{
    const response=decision==="read"?await rpc("inbox.read",{request_id}):
      await rpc("inbox.resolve",{request_id,approve:decision!=="no"});
    notify(message(...(states[response.status]||["已提交","Submitted"])),response.status==="conflict");
    await app.refreshPeers();
  },null);
}

function checkUpgrade(provider_id,name){
  const form=element(`<form class="peer-form" data-lock>${skeleton()}</form>`);
  const close=modal(message("检查 {0} 升级兼容性","Check {0} upgrade compatibility",name),form,{size:"medium"});
  const controller=new AbortController();
  close.onclose=()=>controller.abort();
  const check=target_build=>rpc("peers.provider_compatibility",{provider_id,target_build},controller.signal);
  check().then(({items,supported_builds})=>{
    if(!form.isConnected)return;
    if(!items.length){
      form.innerHTML=t("没有需要核对的远程对话。","No remote conversations to check.");
      return;
    }
    const counts=new Map();
    for(const {build,count} of items)counts.set(build,(counts.get(build)||0)+count);
    form.innerHTML=`<strong>${t("原对话使用的版本","Versions used by existing chats")}</strong>
      ${[...counts].map(([build,count])=>`<div class="peer-row">${e(build)} · ${t("{0} 个对话",count===1?"{0} chat":"{0} chats",count)}</div>`).join("")}
      <label>${t("计划安装的版本","Version to install")}
        <input name="build" list="oea-client-builds" required maxlength="256" autocomplete="off"
          ${uiAttr("placeholder","选择或输入完整版本","Choose or enter the full version")}></label>
      <datalist id="oea-client-builds">${supported_builds.map(v=>`<option value="${e(v)}"></option>`).join("")}</datalist>
      <button type="submit" class="btn primary">${t("检查","Check")}</button>
      <div role="status"></div>`;
    const result=$('[role="status"]',form);
    form.oninput=()=>result.replaceChildren();
    form.onsubmit=event=>{
      event.preventDefault();
      const build=form.elements.build.value.trim();
      if(!build)return;
      action($("button",form),async()=>{
        const {affected,supported_builds,items}=await check(build);
        if(!items.length){
          result.innerHTML=t("没有需要核对的远程对话。","No remote conversations to check.");
        }else if(!supported_builds.includes(build)){
          result.innerHTML=t("此版本暂不支持跨机对话，影响 {0} 个对话。请核对完整版本号，或保留原客户端和插件。",
            "This version doesn’t support remote chats. "+(affected===1?"{0} chat is":"{0} chats are")+" affected. Check the full version or keep the original app and plugin.",affected);
        }else if(affected){
          result.innerHTML=t("有 {0} 个对话可能无法继续。请保留原客户端和插件版本，或查看已同步的历史后新建对话。",
            (affected===1?"{0} chat":"{0} chats")+" may not resume. Keep the original app and plugin, or review synced history and start a new chat.",affected);
        }else{
          result.innerHTML=t("所选版本与现有对话匹配。恢复时仍需使用原账号和工作区。","The version matches. Resume with the original account and workspace.");
        }
      },null);
    };
  }).catch(error=>{close();failure(error);});
}

function hostedTools(app,root,tool){
  const entries=(app.state.hostedTools||[]).filter(item=>tool==="*"||item.provider===tool);
  const active=entries.filter(item=>item.state==="active");
  root.replaceChildren();
  const bound=entries.find(item=>item.workspace_bound);
  root.hidden=!active.length&&!(bound&&tool!=="*");
  if(bound&&tool!=="*"){
    const button=element(`<button class="btn">${t("检查升级兼容性","Check upgrade compatibility")}</button>`);
    button.onclick=()=>checkUpgrade(tool,bound.tool_name);
    root.append(button);
  }
  if(!active.length)return;
  root.append(element(`<strong>${t("活跃会话（{0}）","Active conversations ({0})",active.length)}</strong>`));
  for(const item of active){
    const device=app.state.peerList.items.find(row=>row.peer_id===item.peer_id);
    const body=element(`<form data-lock class="peer-form peer-card">
      <div class="peer-row"><strong>${e(item.tool_name)}</strong>${deviceBadge(device||item)}</div>
      ${wakeFields(app.state.peerList.items,item)}
      <button type="submit" class="btn">${t("保存呼叫设置","Save call settings")}</button>
    </form>`);
    root.append(body);
    body.onsubmit=event=>{
      event.preventDefault();
      action($("button[type=submit]",body),async()=>{
        await rpc("peers.provider_wake_policy",{dir_token:item.dir_token,...wakeSettings(body,item)});
        await app.refreshPeers();
      });
    };
  }
}

function hostedRequests(app,root){
  for(const item of app.state.hostedTools||[]){
    if(!item.pending)continue;
    const card=element(`<article data-lock class="peer-card waiting">${deviceBadge(item)}
      <strong>${e(item.tool_name)} · ${t("本机操作确认","Confirm a local action")}</strong>
      <div class="peer-summary">${e(item.pending.prompt)}</div>
      <div class="peer-row"><button class="btn primary" data-allow>${t("允许本次","Allow once")}</button>
      <button class="btn">${t("拒绝","Decline")}</button></div>
    </article>`);
    root.append(card);
    for(const b of card.querySelectorAll("button"))b.onclick=()=>action(b,async()=>{
      await rpc("peers.provider_decide",{dir_token:item.dir_token,request_id:item.pending.id,allow:b.hasAttribute("data-allow")});
      await app.refreshPeers();
    });
  }
}
