import { bindProviderTabs } from "./provider-tabs.mjs";
import { conversationLabel } from "./chat-targets.mjs";
import { $, escape, icon, rpc, element, modal, notify, badge, date, confirmRemoval } from "./ui.mjs";
import { message as uiMessage, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import {workflowInstanceTitle} from "./workflow-view.mjs";
import {openWorkflowInstance} from "./workflows.mjs";
import { archiveAgent, confirmArchive } from "./settings.mjs";
import { renderArtifactsPage,previewArtifact,uploadArtifact } from "./artifact-directory.mjs";
export { renderArtifactsPage };
import { avatar,agentCards,unreadBadge } from "./workbench-shell.mjs";
import { showRun } from "./runs.mjs";
import { showTaskHistory } from "./task-history.mjs";
import { markdown } from "./markdown.mjs";
import { pickPath } from "./file-picker.mjs";
import { addInstance } from "./chat.mjs";
import { sharingDialog, decideRequest } from "./peers.mjs";

export { renderConversation,disposeConversation } from "./conversation.mjs";
export function bindWorkbench(app,root){
  bindProviderTabs(app,root);
  for(const b of root.querySelectorAll("[data-at-request]"))b.onclick=()=>decideRequest(app,b,b.dataset.atRequest,b.hasAttribute("data-always")?"always":b.hasAttribute("data-approve")?"yes":"no");
  const menu=$(".build-menu",root);
  if(menu)menu.ontoggle=()=>{app.state.buildOpen=menu.open;};
  const quick=$("[data-draft-for]",root);
  if(quick?.dataset.draftFor){
    const s=app.state,id=quick.dataset.draftFor, key=s.session.id+":"+id;
    const notes=s.quickNotes??=new Map(),input=$("input",quick);
    input.value=notes.get(key)||"";
    input.oninput=()=>notes.set(key,input.value);
    quick.onsubmit=async event=>{
      event.preventDefault();
      if(!input.value.trim())return;
      try{await openDraft(app,id,input.value);notes.delete(key);}
      catch(error){notify(error.message,true);}
    };
  }
  const mobile=$("#mobile-link",root);
  if(mobile)mobile.onclick=()=>app.navigate("devices");
  const toggleNavigation=open=>{app.state.mobileNavigationOpen=open;$(".layout")?.classList.toggle("navigation-open",open);$(".mobile-nav-toggle")?.setAttribute("aria-expanded",String(open));if(open)$(".sidebar-brand")?.focus();else $(".mobile-nav-toggle")?.focus();};
  if($(".mobile-nav-toggle",root))$(".mobile-nav-toggle",root).onclick=()=>toggleNavigation(!app.state.mobileNavigationOpen);
  if($(".nav-scrim",root))$(".nav-scrim",root).onclick=()=>toggleNavigation(false);
  for(const button of root.querySelectorAll("[data-page]"))button.onclick=()=>app.navigate(button.dataset.page);
  for(const button of root.querySelectorAll("[data-configure-agent]"))button.onclick=()=>app.openSettings(button.dataset.configureAgent);
  for(const button of root.querySelectorAll("[data-archive-agent]"))button.onclick=()=>{
    const row=app.state.agents.find(value=>value.definition.id===button.dataset.archiveAgent);
    if(!row)return;
    confirmArchive(row.definition.name,async()=>{
      button.disabled=true;
      try{
        await archiveAgent(app,row.definition.id,row.revision);
        await app.render();app.refreshFrame();
        notify(uiMessage("智能体已归档，可从回收站恢复。","Agent archived. You can restore it from Trash."));
      }
      catch(error){button.disabled=false;notify(error.message,true);}
    });
  };
  for(const button of root.querySelectorAll("[data-agent-chat]"))button.onclick=()=>openAgent(app,button.dataset.agentChat);
  for(const button of root.querySelectorAll("[data-add-agent-instance]"))button.onclick=()=>addInstance(app,{agentId:button.dataset.addAgentInstance,onCreated:async()=>{await app.render();app.refreshFrame();}});
  for(const button of root.querySelectorAll("[data-manage-agent-instances]"))button.onclick=()=>openAgent(app,button.dataset.manageAgentInstances,{manage:true});
  for(const button of root.querySelectorAll("[data-input-request]"))button.onclick=()=>app.openInput(button.dataset.inputRequest).catch(error=>notify(error.message,true));
  for(const button of root.querySelectorAll("[data-instance]"))button.onclick=()=>openInstance(app,button.dataset.instance);
  for(const button of root.querySelectorAll("[data-close-instance]"))button.onclick=()=>{const s=app.state;s.openTabs=s.openTabs.filter(id=>id!==button.dataset.closeInstance);if(s.selectedInstance?.id===button.dataset.closeInstance){s.selectedInstance=null;app.navigate("overview");}else app.refreshFrame();};
  for(const button of root.querySelectorAll("[data-task-history]"))button.onclick=()=>showTaskHistory(app,button.dataset.taskHistory).catch(error=>notify(error.message,true));
  for(const button of root.querySelectorAll("[data-run]"))button.onclick=()=>showRun(app,button.dataset.run);
  for(const button of root.querySelectorAll("[data-artifact]"))button.onclick=()=>previewArtifact(app,button.dataset.artifact);
  const actions={"new-project":app.createProject,"new-session":app.createSession,"open-agent":()=>chooseAgent(app),"add-agent":()=>app.openSettings(null,true),search:()=>quickJump(app),archive:()=>showArchive(app).catch(error=>notify(error.message,true)),upload:()=>uploadArtifact(app),"project-settings":()=>projectSettings(app),"session-settings":()=>sessionSettings(app),"more-projects":()=>app.loadMoreProjects().catch(error=>notify(error.message,true)),"more-sessions":()=>app.loadMoreSessions().catch(error=>notify(error.message,true))};
  for(const button of root.querySelectorAll("[data-action]"))if(actions[button.dataset.action])button.onclick=event=>{
    const menu=button.closest?.(".context-menu");
    if(menu)menu.open=false;
    return actions[button.dataset.action](event);
  };
}
export function renderAgentCatalog(app,root){
  root.innerHTML=`<section class="overview"><div class="page-heading"><h1>${uiText("智能体","Agents")}</h1><button class="icon-btn" data-action="add-agent" ${uiAttr("title", "添加智能体", "Add agent")} ${uiAttr("aria-label", "添加智能体", "Add agent")}>${icon("plus")}</button></div><div class="agent-grid">${agentCards(app.state)}</div></section>`;
  bindWorkbench(app,root);
}
function chooseAgent(app){
  const s=app.state;if(!s.agents.length){app.openSettings(null,true);return;}
  const content=element(`<div>${s.agents.map(row=>`<button class="settings-agent" data-choose-agent="${escape(row.definition.id)}">${avatar(s,row.definition.id)}${escape(row.definition.name)}</button>`).join("")}</div>`),close=modal(uiMessage("选择智能体", "Choose agent"),content);
  for(const button of content.querySelectorAll("[data-choose-agent]"))button.onclick=()=>{close();openAgent(app,button.dataset.chooseAgent);};
}
export async function openAgent(app,identity,{choose=false,manage=false}={}){
  const s=app.state;
  const sessionId=s.session?.id,projectId=s.project?.id;
  if(!sessionId||!projectId){if(!manage&&!choose&&projectId)await openDraft(app,identity);return;}
  const current=()=>s.session?.id===sessionId&&s.project?.id===projectId;
  const directory={project_id:projectId,session_id:sessionId,agent_id:identity,limit:25};
  choose||=manage;
  try{
    const page=await rpc("instances.directory",directory);
    if(!current())return;
    let instances=page.items,cursor=page.cursor;

    const open=row=>row.instance_kind==="workflow"?openWorkflowInstance(app,row):openInstance(app,row.id,current);
    if(!choose&&!instances.length){await openDraft(app,identity);return;}
    if(!choose&&instances.length===1&&cursor==null){await open(instances[0]);return;}
    const name=s.agents.find(row=>row.definition.id===identity)?.definition.name||"Agent";
    const content=element(`<div class="instance-dialog"><div class="instance-picker"></div><button class="text-link" id="more-agent-instances" hidden>${uiText("更多对话", "More chats")}</button>${manage?"":`<footer class="dialog-footer"><button class="icon-btn" id="create-independent-instance" ${uiAttr("title", "新建独立对话", "New conversation")} ${uiAttr("aria-label", "新建独立对话", "New conversation")}>${icon("plus")}</button></footer>`}</div>`),close=modal(`${name} · ${manage?languageLabel("管理对话", "Manage chats"):languageLabel("选择对话", "Choose chat")}`,content,{size:"medium"});
    const draw=()=>{
      $(".instance-picker",content).innerHTML=instances.map(instance=>{
        const run=s.runs.find(value=>value.instance_id===instance.id),state=instance.active_run_id?"running":run?.state;
        const workflow=instance.instance_kind==="workflow";
        const title=conversationLabel(workflow?workflowInstanceTitle(instance):instance.name);
        const kind=workflow?(instance.parent_instance_id?languageLabel("工作流助手", "Workflow assistant"):languageLabel("工作流", "Workflows")):instance.instance_kind==="manager"?languageLabel("负责人", "Coordinator"):"";
        const option=`<button class="instance-option ${instance.active_run_id?"":"is-idle"}" data-choose-instance="${escape(instance.id)}" title="${escape(title)}">
          <div class="instance-option-heading"><span class="instance-title"><strong>${escape(title)}</strong>${kind?`<span class="instance-kind">${kind}</span>`:""}</span>${unreadBadge(instance.unread_count)}${state?badge(state):workflow?"":`<span class="v2-state">${uiText("尚未开始", "Not started")}</span>`}</div>
          ${workflow?"":`<span class="instance-preview">${markdown(run?.goal||languageLabel("尚无消息", "No messages yet"))}</span>`}</button>`;
        const removeLabel=escape(`删除对话 ${title}`);
        return manage&&instance.instance_kind!=="workflow"?`<div class="instance-management-row">${option}<button class="icon-btn danger-text" data-remove-agent-instance="${escape(instance.id)}" title="${removeLabel}" aria-label="${removeLabel}">${icon("trash")}</button></div>`:option;
      }).join("")||`<p class="quiet-state">${uiText("暂无对话。", "No instances yet.")}</p>`;
      $("#more-agent-instances",content).hidden=cursor==null;
      for(const button of content.querySelectorAll("[data-choose-instance]"))button.onclick=()=>{close();if(!current())return;open(instances.find(row=>row.id===button.dataset.chooseInstance)).catch(error=>notify(error.message,true));};
      for(const button of content.querySelectorAll("[data-remove-agent-instance]"))button.onclick=()=>{
        if(!current()){close();return;}
        const instance=instances.find(value=>value.id===button.dataset.removeAgentInstance);
        confirmRemoval(uiMessage("删除对话", "Delete chat"),uiMessage("将永久删除「{0}」及其工作文件。历史记录和已交付文件保留。","Permanently delete {0} and its managed workspace? History and published artifacts will remain.",conversationLabel(instance.name)),async()=>{
          if(!current()){close();return;}
          try{await rpc("instances.remove",{instance_id:instance.id,project_id:projectId});}
          catch(error){if(error.code==="INSTANCE_IN_USE")throw new Error(languageLabel("请先处理对话中未完成或待核对的任务。", "Resolve this instance’s active work and outstanding reviews before deleting it."));throw error;}
          if(!current()){close();return;}
          instances=instances.filter(value=>value.id!==instance.id);draw();
          if(s.session?.id===sessionId){
            await app.reloadInstances();
            if(s.session?.id===sessionId&&s.page==="overview")await app.render();
            app.refreshFrame();
          }
          notify(uiMessage("对话已删除。", "Instance deleted."));
        });
      };
    };
    draw();
    $("#more-agent-instances",content).onclick=async event=>{if(!current()){close();return;}const button=event.currentTarget;button.disabled=true;try{const page=await rpc("instances.directory",{...directory,cursor});if(!current()){close();return;}instances.push(...page.items);cursor=page.cursor;draw();}catch(error){notify(error.message,true);}finally{button.disabled=false;}};
    if(!manage)$("#create-independent-instance",content).onclick=()=>{close();if(current())openDraft(app,identity);};
  }catch(error){notify(error.message,true);}
}
export async function openDraft(app,agentId,text=""){
  const s=app.state;if(!s.session){app.createSession();return;}
  s.conversationDrafts??=[];
  let draft=s.conversationDrafts.find(value=>value.session_id===s.session.id&&value.agent_id===agentId);
  if(!draft){const key=crypto.randomUUID();draft={id:"draft:"+key,agent_id:agentId,session_id:s.session.id,project_id:s.project.id,role:"main",draft:true,name:"新对话",creationName:"对话 · "+new Date().toLocaleString("zh-CN")+" · "+key.slice(0,8)};s.conversationDrafts.push(draft);}
  if(text)draft.note=text;
  await openInstance(app,draft.id);
}
export async function openInstance(app,identity,current){
  const s=app.state;let instance=s.instances.find(value=>value.id===identity)||(s.conversationDrafts||[]).find(value=>value.id===identity);
  if(!instance)instance=await rpc("instances.get",{instance_id:identity});
  if(current&&!current())return;
  if(instance.project_id!==s.project.id)await app.selectProject(instance.project_id);
  if(instance.session_id!==s.session?.id){const session=s.sessions.find(value=>value.id===instance.session_id)||await rpc("sessions.get",{session_id:instance.session_id});if(session.archived)throw new Error(languageLabel("此会话已归档，请先从回收站恢复。", "Restore this archived session from Trash first."));if(!s.sessions.some(value=>value.id===session.id))s.sessions.push(session);await app.selectSession(session.id);}
  s.selectedInstance=instance;
  if(!instance.removed_at){
    if(!instance.draft&&!s.instances.some(value=>value.id===identity))s.instances.push(instance);
    if(!s.openTabs.includes(identity))s.openTabs.push(identity);
  }
  await app.navigate("conversation");
}
export function projectSettings(app){
  const s=app.state;let revision=s.project.revision,folder=s.project.folder;
  const content=element(`<form><label class="field">${uiText("项目名称", "Project name")}<input id="rename-project" required maxlength="80" value="${escape(s.project.name)}"></label><div class="field"><label for="project-folder">${uiText("原件目录", "Source directory")}</label><div class="input-actions"><input id="project-folder" readonly value="${escape(folder||"")}" ${uiAttr("placeholder", "尚未绑定", "Unbound")}><button type="button" class="icon-btn" id="choose-project-folder" ${uiAttr("title", "选择项目目录", "Choose project directory")} ${uiAttr("aria-label", "选择项目目录", "Choose project directory")}>${icon("folder")}</button></div></div><button type="button" class="btn" data-sharing>${icon("desktop")}${uiText("多机协作","Device collaboration")}</button><dl class="v2-kv"><dt>${uiText("数据位置", "Data location")}</dt><dd>${escape(s.status.data_dir)}</dd></dl><div class="inline-actions"><button type="button" class="icon-btn danger-text" id="delete-project" ${uiAttr("title", "永久删除项目", "Permanently delete project")} ${uiAttr("aria-label", "永久删除项目", "Permanently delete project")}>${icon("trash")}</button><button type="submit" class="icon-btn primary" ${uiAttr("title", "保存设置", "Save settings")} ${uiAttr("aria-label", "保存设置", "Save settings")}>${icon("check")}</button></div></form>`),close=modal(uiMessage("项目设置", "Project settings"),content);
  $("[data-sharing]",content).onclick=()=>sharingDialog(app,s.project,(previous,next)=>{if(previous===revision)revision=next;});
  const choose=$("#choose-project-folder",content);
  choose.onclick=async()=>{choose.disabled=true;try{const picked=await pickPath({mode:"folder",category:"workspace_dir",title:languageLabel("选择项目目录","Choose project directory"),currentValue:folder||""});if(!picked.cancelled){folder=picked.path;$("#project-folder",content).value=folder;}}catch(error){notify(error.message,true);}finally{choose.disabled=false;}};
  content.onsubmit=async event=>{event.preventDefault();try{Object.assign(s.project,await rpc("projects.update",{project_id:s.project.id,name:$("#rename-project",content).value,folder,expected_revision:revision}));close();app.refreshFrame();await app.render();}catch(error){notify(error.message,true);}};
  $("#delete-project",content).onclick=()=>{close();deleteProject(app,s.project);};
}
function deleteProject(app,project){
  const key=crypto.randomUUID(),content=element(`<form><p>${uiText("确认后将注销此项目的全部平台记录，包括归档会话、历史任务、未决动作和待核对用量，无法恢复。", "This permanently deletes all project records, including archived sessions, task history, pending actions and unreviewed usage.")}</p><p class="form-hint">${uiText("平台会撤销当前执行，永久删除本项目的托管工作区，包括已归档的工作区。原件、自定义外部目录和备份会保留。已发出的外部动作无法自动撤回。", "Active work will be cancelled. All managed project workspaces, including archived ones, will be deleted. Source files, external directories and backups are kept. External actions already dispatched cannot be rolled back.")}</p><label class="field">${uiText("输入项目名称“", "Enter the project name “")}${escape(project.name)}${uiText("”以确认", "” to confirm")}<input id="delete-project-name" required autocomplete="off" spellcheck="false"></label><button class="icon-btn danger-text" type="submit" ${uiAttr("title", "确认永久删除项目", "Confirm permanent deletion")} ${uiAttr("aria-label", "确认永久删除项目", "Confirm permanent deletion")}>${icon("trash")}</button></form>`),close=modal(uiMessage("永久删除项目", "Permanently delete project"),content);
  content.onsubmit=async event=>{event.preventDefault();const name=$("#delete-project-name",content).value;if(name!==project.name){notify(uiMessage("项目名称不一致，请输入完整项目名称。", "Enter the full project name to confirm."),true);return;}const button=content.querySelector("button");button.disabled=true;try{await rpc("projects.delete",{project_id:project.id,confirm_name:name,idempotency_key:key});close();await app.reloadProjects({deletedId:project.id});}catch(error){notify(error.message,true);}finally{button.disabled=false;}};
}
function sessionSettings(app){
  const s=app.state;if(!s.session)return;const session=s.session,content=element(`<form><label class="field">${uiText("会话名称", "Session name")}<input id="rename-session" required maxlength="80" value="${escape(session.name)}"></label><div class="inline-actions"><button type="button" class="btn archive-session" id="archive-session" title="${session.archived?languageLabel("恢复会话", "Restore session"):languageLabel("归档会话（保留历史）", "Archive session and keep history")}" aria-label="${session.archived?languageLabel("恢复会话", "Restore session"):languageLabel("归档会话", "Archive session")}">${icon(session.archived?"refresh":"archive")}${session.archived?uiText("恢复会话","Restore session"):uiText("归档会话","Archive session")}</button><button type="submit" class="icon-btn primary" ${uiAttr("title", "保存名称", "Save name")} ${uiAttr("aria-label", "保存名称", "Save name")}>${icon("check")}</button></div></form>`),close=modal(uiMessage("会话设置", "Session settings"),content);
  content.onsubmit=async event=>{event.preventDefault();try{Object.assign(session,await rpc("sessions.update",{project_id:s.project.id,session_id:session.id,name:$("#rename-session",content).value}));close();app.refreshFrame();await app.render();}catch(error){notify(error.message,true);}};
  $("#archive-session",content).onclick=async()=>{try{Object.assign(session,await rpc("sessions.set_archived",{project_id:s.project.id,session_id:session.id,archived:!session.archived}));close();await app.reloadSessions();await app.navigate("overview");}catch(error){notify(error.message,true);}};
}
async function showArchive(app){
  const projectId=app.state.project?.id;
  const content=element('<div class="archive-view"></div>'),close=modal(uiMessage("回收站","Trash"),content);
  let kind="session",items=[],cursor=null,loading=false,closed=false;
  close.onclose=()=>{closed=true;};
  const current=()=>!closed&&app.state.project?.id===projectId;

  async function change(item,remove,source){
    if(!current()||source!==kind)return;
    const agent=source==="agent";
    const params=agent?{project_id:projectId,agent_id:item.id,expected_revision:item.revision}
                      :{project_id:projectId,session_id:item.id};
    const method=remove?(agent?"agents.remove":"sessions.delete"):(agent?"agents.set_archived":"sessions.set_archived");
    const result=await rpc(method,remove?params:{...params,archived:false});
    if(!current())return;
    if(kind===source){
      items=items.filter(value=>value.id!==item.id);
      draw();
    }
    if(agent)await Promise.all([app.reloadAgents(),app.reloadInstances()]);
    else await app.reloadSessions(remove?{}:{restored:result});
    if(current()){app.refreshFrame();await app.render();}
  }

  function draw(){
    if(closed)return;
    const scroll=$(".archive-list",content)?.scrollTop||0;
    const agent=kind==="agent";
    const empty=agent?uiText("暂无已归档的智能体。","No archived agents."):uiText("暂无已归档会话。","No archived sessions.");
    content.innerHTML=`<div class="archive-switch">
      <button data-archive-tab="session" aria-pressed="${!agent}" ${loading?"disabled":""}>${uiText("会话","Sessions")}</button>
      <button data-archive-tab="agent" aria-pressed="${agent}" ${loading?"disabled":""}>${uiText("Agent","Agents")}</button>
    </div>
    <div class="archive-list" aria-live="polite" aria-busy="${loading}">
      ${items.map(item=>`<div class="archive-entry">
        <span class="archive-symbol">${icon(agent?"agents":"chat")}</span>
        <span class="archive-title">${escape(item.name)}</span>
        <button class="archive-restore" data-restore-${kind}="${escape(item.id)}" ${uiAttr("aria-label","恢复 {0}","Restore {0}",item.name)}>${icon("refresh")}${uiText("恢复","Restore")}</button>
        <button class="icon-btn danger-text" data-delete-${kind}="${escape(item.id)}" ${uiAttr("title","永久删除","Delete permanently")} ${uiAttr("aria-label","永久删除 {0}","Permanently delete {0}",item.name)}>${icon("trash")}</button>
      </div>`).join("")||`<div class="archive-empty">${icon("archive")}${loading?uiText("正在加载…","Loading…"):empty}</div>`}
      ${cursor!=null?`<button class="btn" id="more-archive" ${loading?"disabled":""}>${loading?uiText("正在加载…","Loading…"):uiText("加载更多","Load more")}</button>`:""}
    </div>`;
    if(scroll&&items.length)$(".archive-list",content).scrollTop=scroll;
    for(const button of content.querySelectorAll("[data-archive-tab]"))button.onclick=()=>{
      if(kind===button.dataset.archiveTab||loading)return;
      kind=button.dataset.archiveTab;items=[];cursor=null;
      return load();
    };
    for(const button of content.querySelectorAll(`[data-restore-${kind}]`))button.onclick=async()=>{
      const item=items.find(value=>value.id===(agent?button.dataset.restoreAgent:button.dataset.restoreSession));
      button.disabled=true;
      try{await change(item,false,kind);}catch(error){button.disabled=false;notify(error.message,true);}
    };
    for(const button of content.querySelectorAll(`[data-delete-${kind}]`))button.onclick=()=>{
      const item=items.find(value=>value.id===(agent?button.dataset.deleteAgent:button.dataset.deleteSession));
      const title=agent?uiMessage("永久删除智能体","Permanently delete agent"):uiMessage("永久删除会话","Permanently delete session");
      const prompt=agent
        ?uiMessage("将永久删除「{0}」及其托管实例工作区，包括其他会话中已归档的实例文件。此操作无法撤销。","Permanently delete {0} and its managed instance workspaces across sessions, including archived files? This cannot be undone.",item.name)
        :uiMessage("将永久删除「{0}」及会话内所有对话的托管工作区。此操作无法撤销。","Permanently delete {0} and all managed workspaces in this session? This cannot be undone.",item.name);
      const source=kind;
      confirmRemoval(title,prompt,()=>change(item,true,source));
    };
    if(cursor!=null)$("#more-archive",content).onclick=load;
  }

  async function load(){
    if(loading||!current())return;
    loading=true;draw();
    try{
      const agent=kind==="agent";
      const page=await rpc(agent?"agents.list":"sessions.list",{project_id:projectId,archived:true,cursor:cursor??0,limit:25});
      if(!current())return;
      items.push(...(agent?page.items.map(row=>({id:row.definition.id,name:row.definition.name,revision:row.revision})):page.items));
      cursor=page.cursor;
    }catch(error){notify(error.message,true);}
    finally{loading=false;draw();}
  }
  if(projectId)await load();else draw();
}
function quickJump(app){
  const s=app.state,content=element(`<div><label class="field">${uiText("搜索或快速跳转", "Search or jump to")}<input id="quick-search" type="search" ${uiAttr("placeholder", "搜索项目、会话或智能体", "Project, session, agent or instance name")}></label><div id="quick-results"></div></div>`),close=modal(uiMessage("快速跳转", "Quick navigation"),content);
  const draw=()=>{const query=$("#quick-search",content).value.toLocaleLowerCase(),items=[
    ...[["overview","主页","Home"],["chat","群聊","Group chat"],["agents","智能体","Agents"],["artifacts","交付物","Deliverables"],["usage","用量中心","Usage"],["devices","已连接设备","Connected devices"],["inbox","收件箱","Inbox"],...(s.session?[["providers","外部智能体","Other agents"]]:[]),["agent-settings","智能体设置","Agent settings"],["workflows","工作流","Workflows"],["api-box","模型服务","Models"],["plugins","插件","Plugins"],["applications","应用接入","Applications"]].map(([id,zh,en])=>({id,name:languageLabel(zh,en),kind:"page",label:languageLabel("页面","Page")})),
    ...s.projects.map(value=>({...value,kind:"project",label:languageLabel("项目", "Project")})),...s.sessions.filter(value=>!value.archived).map(value=>({...value,kind:"session",label:languageLabel("会话", "Session")})),...s.agents.map(row=>({...row.definition,kind:"agent",label:languageLabel("智能体","Agent")})),...s.instances.map(value=>({...value,name:conversationLabel(value.name),kind:"instance",label:languageLabel("对话", "Chat")}))];$("#quick-results",content).innerHTML=items.filter(value=>`${value.name} ${value.id}`.toLocaleLowerCase().includes(query)).map(value=>`<button class="settings-agent" data-quick-kind="${value.kind}" data-quick-id="${escape(value.id)}"><span>${escape(value.name)}<small>${value.label}</small></span></button>`).join("");if(!$("#quick-results",content).innerHTML)$("#quick-results",content).innerHTML=`<p class="quiet-state">${uiText("没有匹配的结果","No results")}</p>`;for(const button of content.querySelectorAll("[data-quick-kind]"))button.onclick=async()=>{close();try{const {quickKind:kind,quickId:id}=button.dataset;if(kind==="page"){if(id==="providers")app.state.providerFilter=null;await app.navigate(id);}if(kind==="project")await app.selectProject(id);if(kind==="session")await app.selectSession(id);if(kind==="agent")await openAgent(app,id);if(kind==="instance")await openInstance(app,id);}catch(error){notify(error.message,true);}};};$("#quick-search",content).oninput=draw;draw();$("#quick-search",content).focus();
}
