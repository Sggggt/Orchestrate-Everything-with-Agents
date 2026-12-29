import { $, icon, element, escape as e, modal, notify, rpc, dateMarkup } from "./ui.mjs";
import { message, uiText as t, uiAttr, uiOption, label } from "./preferences.mjs";
import { action, bindSharing, checked, choices, deviceBadge, failure, sharingFields, skeleton, workspacePreview, workspaceScope, wakeFields, wakeSettings } from "./peer-ui.mjs";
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
      const [peerBindings,hosted,outgoing]=hasDesktop?await Promise.all([
        rpc("peers.bindings",{},signal),rpc("peers.hosted_providers",{},signal),allPages("peers.outgoing",{},signal)
      ]):[{items:[],hosted:[]},{items:[]},[]];
      if(signal.aborted)return;
      Object.assign(s,{peerList,peerInbox,inboxPage:filtered||peerInbox,peerCatalog,peerBindings,hostedTools:hosted.items});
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
        if(!row||["blocked","revoked"].includes(row.state)||row.online&&!peerCatalog.providers.some(p=>p.peer_id===row.peer_id&&p.provider_id===tab.product.id)){
          tab.history=null;tab.draft={text:"",images:[],key:crypto.randomUUID()};
        }
      }
      app.onPeerChange?.();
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
  const close=modal(message("多机协作","Device collaboration"),content);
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
      select.onchange=()=>{tool=select.value;load().catch(failure);};
      const tools=element('<div class="peer-column"></div>');
      const note=element(`<p>${t("选择支持共享的工具。仅限本机使用的工具不会共享。","Choose a shareable tool. Local-only tools stay on this computer.")}</p>`);
      content.replaceChildren(note,select,body,tools);
      hostedTools(app,tools);
    }else{
      const tools=element(`<button class="btn">${icon("plug")}${t("第三方工具共享","Tool sharing")}</button>`);
      tools.onclick=()=>sharingDialog(app);
      const grants=element('<div class="peer-column"></div>');
      content.replaceChildren(body,tools,grants);
      for(const binding of app.state.peerBindings?.hosted||[]){
        if(binding.project_id===project.id)workspacePolicy(app,grants,binding);
      }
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
        ${workspace?`<button class="btn" data-decide="always">${t("设置自动允许…","Set up auto-approval…")}</button>`:""}
        <button class="btn" data-decide="no">${t("拒绝","Decline")}</button>`:
        item.status==="unread"?`<button class="btn" data-decide="read">${t("标为已读","Mark as read")}</button>`:
        t(...(states[item.status]||["等待处理结果","Waiting for an update"]))}
        ${item.policy==="allow"?`<button class="btn" data-revoke>${t("撤销自动允许","Revoke auto-approval")}</button>
          ${item.expires_at?dateMarkup(item.expires_at):t("长期有效","No expiry")}`:""}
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
  for(const button of root.querySelectorAll("[data-revoke]"))button.onclick=()=>action(button,async()=>{
    const item=list.find(row=>row.id===button.closest("[data-request]").dataset.request);
    await rpc("peers.workspace_grant",{...bindingOf(item),expected_revision:item.binding_revision,policy:"confirm"});
    await app.refreshPeers();
  });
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
  if(decision==="always"){
    const page=app.state.page==="inbox"?app.state.inboxPage:app.state.peerInbox;
    const item=page.items.find(row=>row.id===request_id);
    return grantDialog(app,item,async options=>{
      const response=await rpc("inbox.resolve",{request_id,approve:true,always:true,...options});
      notify(message(...states[response.status]),response.status!=="approved");
    });
  }
  return action(button,async()=>{
    const response=decision==="read"?await rpc("inbox.read",{request_id}):
      await rpc("inbox.resolve",{request_id,approve:decision!=="no"});
    notify(message(...(states[response.status]||["已提交","Submitted"])),response.status==="conflict");
    await app.refreshPeers();
  },null);
}

const bindingOf=({peer_id,project_id,agent_id})=>({peer_id,project_id,agent_id});
async function grantDialog(app,item,save){
  const body=element(`<form class="peer-form" data-lock>${skeleton()}</form>`);
  const close=modal(message("确认自动允许","Confirm auto-approval"),body);
  const controller=new AbortController();
  close.onclose=()=>controller.abort();
  try{
    const binding=[item.peer_id,item.project_id,item.agent_id];
    const pending=await allPages("inbox.list",{status:"pending",binding},controller.signal);
    if(controller.signal.aborted)return;
    if(item.id&&!pending.some(row=>row.id===item.id)){
      close();
      notify(message("此请求已处理，请核对最新状态。","This request has been handled. Check its latest status."));
      return app.refreshPeers();
    }
    const others=pending.filter(row=>row.id!==item.id);
    const device=app.state.peerList.items.find(d=>d.peer_id===item.peer_id);
    body.innerHTML=`${deviceBadge(device||item)}
      ${item.id?workspacePreview(item):`<strong>${e(item.project_name)} · ${e(item.agent_name)}</strong>${workspaceScope(item.scope)}`}
      <p>${t("此设备上的此助手将能在该项目的沙箱权限内自动写入、执行命令、发送输入和发布文件。到期后恢复逐次确认，可在项目的多机协作设置中随时撤销。",
      "This agent on this device can write, run commands, send input and publish files within this project’s sandbox permissions. Approval resumes on expiry. Revoke access in Device collaboration.")}</p>
      <fieldset class="peer-field"><legend>${t("有效期","Duration")}</legend>
        ${choices("duration",[["hour","1 小时","1 hour"],["day","24 小时","24 hours"],["week","7 天","7 days"],["permanent","长期","No expiry"]],"hour")}
      </fieldset>
      ${others.length?`<strong>${t("同时批准以下待处理操作（可选）","Also approve pending actions (optional)")}</strong>
        ${others.map(row=>`<label class="peer-card"><input type="checkbox" name="selected" value="${e(row.id)}">${dateMarkup(row.created_at)}${workspacePreview(row)}</label>`).join("")}
        <small>${t("未勾选的操作仍需单独处理。","Unchecked requests stay pending.")}</small>`:""}
      <button class="btn primary" type="submit">${item.id?t("允许本次并开启自动允许","Approve this request and enable auto-approval"):t("确认开启自动允许","Enable auto-approval")}</button>`;
    body.onsubmit=event=>{
      event.preventDefault();
      const options={duration:body.elements.duration.value,approve_ids:checked(body,"selected")};
      action($("[type=submit]",body),async()=>{await save(options);close();await app.refreshPeers();},null);
    };
  }catch(error){close();failure(error);}
}

function hostedTools(app,root){
  for(const item of app.state.hostedTools||[]){
    const body=element(`<form data-lock class="peer-form peer-card">
      ${deviceBadge(item)}<strong>${e(item.tool_name)}</strong>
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

function workspacePolicy(app,root,item){
  const device=app.state.peerList?.items.find(d=>d.peer_id===item.peer_id);
  const form=element(`<form class="peer-form peer-card" data-lock>
    ${deviceBadge(device)}<strong>${t("工作区权限","Workspace permissions")} · ${e(item.agent_name||item.name||item.agent_id.slice(-6))}</strong>
    <span data-expiry>${item.expires_at?dateMarkup(item.expires_at):""}</span>
    ${choices("policy",[["read_only","只读","Read only"],["confirm","写入和执行前确认","Confirm writes and commands"],
      ["allow","允许写入和执行","Allow writes and commands"],["revoke","撤销","Revoke"]],JSON.parse(item.workspace_policy_json))}
    <button class="btn" type="submit">${t("更新权限","Update permissions")}</button>
  </form>`);
  root.append(form);
  form.onsubmit=event=>{
    event.preventDefault();
    const policy=form.elements.policy.value;
    const save=async options=>{
      const result=await rpc("peers.workspace_grant",{...bindingOf(item),expected_revision:item.revision,policy,...options});
      if(policy==="revoke")form.remove();
      else{
        item.revision=result.revision;
        $("[data-expiry]",form).innerHTML=result.expires_at?dateMarkup(result.expires_at):"";
      }
    };
    if(policy==="allow")return grantDialog(app,item,save);
    action($("button",form),async()=>{await save({});await app.refreshPeers();});
  };
}
