import { messageArrived } from "./motion.mjs";
import { usageHint } from "./usage.mjs";
import { watchEarlier, atLatest, followReader } from "./history-window.mjs";
import { conversationLabel } from "./chat-targets.mjs";
import { $, dateMarkup, escape, icon, rpc, element, modal, notify, badge } from "./ui.mjs";
import { message as uiMessage, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import {humanRequests,renderInputPanel} from "./input-requests.mjs";
import { listChoices } from "./api-box.mjs";
import { diagnosisHTML,integrityLabel,configurationCheck,environmentBadges } from "./diagnostics.mjs";
import { markdown } from "./markdown.mjs";
import { avatar } from "./workbench-shell.mjs";
import { showRun,showAction } from "./runs.mjs";
import { attachImages, imageLinks } from "./composer-images.mjs";
import { uploadArtifact } from "./artifact-directory.mjs";
import { observeRun,liveStates } from "./run-stream.mjs";
import { streamMarkdown } from "./stream-markdown.mjs";

const drafts=new Map(),attachments=new Map();
export async function applyModelChoice(app,{instance,agent,model,agentDefault=false}){
  if(instance.role==="manager"||instance.removed_at)throw new Error(languageLabel("只读对话无法更换模型。", "Model selection is read-only for this instance."));
  const model_ref=model?.id||null,project_id=instance.project_id;
  if(agentDefault){
    await app.rpc("agents.set_model",{agent_id:instance.agent_id,project_id,model_ref,expected_revision:agent.revision,role:"main"});
    await app.reloadAgents();return;
  }
  if(instance.draft){Object.assign(instance,{model_ref,model_summary:model});return;}
  const saved=await app.rpc("instances.set_model",{instance_id:instance.id,project_id,model_ref,expected_revision:instance.model_revision});
  for(const target of new Set([instance,app.state?.selectedInstance,...(app.state?.instances||[])])){
    if(target?.id===saved.id && target.model_revision<=saved.model_revision)Object.assign(target,saved);
  }
}
const historyPageSize=100;
let active=null;
export const nearBottom=atLatest;
export function mergeEntries(current,incoming){return [...new Map([...current,...incoming].map(entry=>[entry.id,entry])).values()].sort((a,b)=>a.position-b.position);}

export async function completeMessageText(entry,read){
  const parts=[entry.text];
  let offset=entry.next_offset;
  while(offset!=null){
    const page=await read(entry.id,offset);
    parts.push(page.text);
    offset=page.next_offset;
  }
  return {...entry,text:parts.join(""),next_offset:null};
}

export function conversationItems(entries){
  const items=[];
  for(const entry of entries){
    if(entry.source?.kind==="architecture"||entry.role!=="user"&&!entry.text?.trim()){
      const previous=items.at(-1);
      if(previous?.kind==="activity"&&previous.runId===entry.run_id)previous.entries.push(entry);
      else items.push({key:entry.id,kind:"activity",runId:entry.run_id,entries:[entry]});
    }else items.push({key:entry.id,kind:entry.role,runId:entry.run_id,entry});
  }
  return items;
}
export function conversationItemHTML(item,projectId){
  if(item.kind==="activity")return `<details class="conversation-activity"><summary>${icon("terminal")}<span>${uiText("操作记录", "Execution activity")}${item.entries.length>1?uiText(" · {0} 轮"," · {0} rounds",item.entries.length):""}</span>${icon("chevron")}</summary><div class="activity-receipts">${item.entries.map(entry=>entry.source?.kind==="architecture"?`<div class="activity-receipt"><small>${uiText("工作流指令", "Source: architecture node instruction")}</small><div class="message-text">${markdown(entry.text)}</div></div>`:entry.action_id?`<div class="activity-receipt" data-activity="${escape(entry.action_id)}"><button class="text-link" data-original-action="${escape(entry.action_id)}">${uiText("查看调用记录", "View call history")}</button></div>`:"").join("")}</div></details>`;
  const entry=item.entry,source=entry.source;
  const fromUser=item.kind==="user"&&source?.kind==="user";
  const sourceLabels={external:["外部智能体","External agent"],instance:["协作智能体","Collaborating agent"],application:["应用","Application"],workflow:["工作流","Workflow"],continuation:["继续对话 · 来源未知","Follow-up · Source unknown"]};
  const sourceLabel=sourceLabels[source?.kind]?uiText(...sourceLabels[source.kind]):uiText("来源未记录", "Source not recorded");
  const name=source?.name;
  const duplicate=sourceLabels[source?.kind]?.includes(name)||source?.kind==="external"&&["外部 Agent","外部智能体","External Agent"].includes(name);
  const sender=item.kind!=="user"?"":fromUser?uiText("你","You"):sourceLabel+(name&&!duplicate?" · "+escape(conversationLabel(name)):"");
  return `<article class="conversation-message ${fromUser?"from-user":"from-agent"}">${sender?`<div class="conversation-time">${sender} · ${dateMarkup(entry.created_at)}</div>`:""}<div class="message-text">${imageLinks(source?.image_ids,projectId)}${markdown(entry.text)}</div>${integrityLabel(entry.integrity)?`<small class="content-integrity">${integrityLabel(entry.integrity)}</small>`:""}</article>`;
}

export function disposeConversation(){active?.close();active=null;}
export function setConversationInputLock(root,editor,{pendingHuman,removed}){
  editor.readOnly=removed||pendingHuman;
  editor.placeholder=pendingHuman?languageLabel("请先回复上方问题", "Reply to the question above first"):languageLabel("输入消息…", "Write a message…");
  $("#conversation-upload",root).disabled=pendingHuman||removed;
  $("#composer",root).classList.toggle("awaiting-reply",pendingHuman);
}

export function contextMeterHTML(usage){
  const used=usage?.input_tokens,window=usage?.context_window_tokens;
  const known=Number.isFinite(used)&&used>=0;
  const percent=known&&window>0?Math.round(100*used/window):null;
  const number=value=>Number(value).toLocaleString();
  const detail=percent!=null
    ?uiText(usage.estimated?"约占上下文窗口的 {0}%":"已用上下文窗口的 {0}%",usage.estimated?"About {0}% of context window used":"{0}% of context window used",percent)
    :uiText("上下文窗口用量","Context window usage");
  const line=known?uiText(usage.estimated?"上次输入约 {0} token":"上次输入 {0} token",usage.estimated?"Last input ≈ {0} tokens":"Last input: {0} tokens",number(used)):
    uiText("暂无输入记录","No input recorded");
  const capacity=window>0?uiText("窗口容量 {0} token","Context window: {0} tokens",number(window)):uiText("窗口容量未知","Context window unknown");
  return `<button class="context-meter" type="button" popovertarget="context-usage-info" ${uiAttr("aria-label","查看上下文窗口用量","View context window usage")}>
    <svg viewBox="0 0 24 24" aria-hidden="true"><circle class="meter-track" cx="12" cy="12" r="8" ${percent==null?'stroke-dasharray="2 2"':""}/>
    ${percent>0?`<circle class="meter-fill" cx="12" cy="12" r="8" pathLength="100" stroke-dasharray="${Math.min(percent,100)} 100"/>`:""}</svg></button>
    <div id="context-usage-info" popover class="context-usage-info"><strong>${detail}</strong><span>${line}</span><span>${capacity}</span></div>`;
}

export function conversationWaitLabel(run){
  if(run?.state!=="waiting")return "";
  if(run.wait?.kind==="confirmation"&&run.wait?.peer_id)return languageLabel("等待对方确认此操作","Waiting for host confirmation");
  if(run.wait?.kind==="input")return run.wait.mode==="agent"?languageLabel("等待回复中", "Awaiting reply"):languageLabel("等待你回复", "Awaiting your reply");
  return ({runs:languageLabel("等待子任务完成", "Waiting for subtasks"),confirmation:languageLabel("等待核对确认", "Awaiting review"),context:languageLabel("等待上下文恢复", "Waiting for context recovery")})[run.wait?.kind]||languageLabel("等待中", "Waiting");
}

export async function renderConversation(app,root){
  const s=app.state,instance=s.selectedInstance;if(!instance){disposeConversation();await app.navigate("overview");return;}
  root.className="conversation-page";
  const removed=Boolean(instance.removed_at);
  if(active?.root===root&&active.instanceId===instance.id&&active.removed===removed){await active.refresh();return;}
  disposeConversation();
  const projectId=s.project.id,sessionId=s.session.id,definition=s.agents.find(row=>row.definition.id===instance.agent_id)?.definition;
  const agentRow=()=>s.agents.find(row=>row.definition.id===instance.agent_id);
  const selectedModel=()=>{
    const latest=s.selectedInstance;
    if(latest.model_ref)return latest.model_summary;
    const role=latest.role==="manager"?"manager":"main";
    return agentRow()?.model_summary?.[role]??latest.model_summary;
  };
  const requiresModel=()=>{const execution=instance.role==="manager"?definition?.manager?.execution||definition?.execution:definition?.execution;return !execution?.program?.length||execution.program_uses_model;};
  const modelReady=()=>!requiresModel()||Boolean(selectedModel()?.enabled&&selectedModel()?.configured);
  const modelLabel=()=>!requiresModel()?languageLabel("本机执行端", "Local executor"):selectedModel()?.name?(selectedModel().name+(modelReady()?"":languageLabel(" · 不可用"," · unavailable"))):languageLabel("请选择可用模型", "Choose an available model");
  const selectable=!removed&&instance.role!=="manager"&&requiresModel();
  if(!drafts.has(instance.id))drafts.set(instance.id,{text:"",key:crypto.randomUUID()});
  const draft=drafts.get(instance.id);
  if(instance.draft&&instance.note){
    draft.text=[draft.text,instance.note].filter(Boolean).join("\n");
    draft.key=crypto.randomUUID();delete instance.note;
  }
  root.innerHTML=`<div class="chat-layout"><section class="chat-panel"><header class="chat-header">${avatar(s,instance.agent_id,true)}<div class="chat-identity"><h2>${instance.draft?uiText("新对话","New conversation"):escape(conversationLabel(instance.name))}</h2></div><div class="chat-header-actions"><button type="button" class="environment-status" data-environment hidden></button><button class="icon-btn" id="conversation-settings" ${uiAttr("title", "设置智能体", "Configure agent")} ${uiAttr("aria-label", "设置智能体", "Configure agent")}>${icon("settings")}</button><span id="conversation-state"></span><button class="icon-btn" id="instance-inspector" ${uiAttr("aria-label", "切换任务记录", "Toggle task history")} aria-expanded="false">${icon("panel")}</button></div></header><div class="conversation transcript" ${uiAttr("aria-label", "对话记录", "Conversation history")}><div class="transcript-inner"><button class="btn small load-more" id="older-conversation" hidden>${uiText("更早消息", "Load earlier messages")}</button><div id="conversation-entries"></div><div id="conversation-live" aria-live="off"></div><div id="conversation-notice"></div></div></div><div class="composer-area"><button class="conversation-jump" id="conversation-latest" hidden>${icon("arrow")} ${uiText("回到最新", "Jump to latest")}</button><div data-input-panel></div><form id="composer" class="composer"><textarea id="chat-input" ${uiAttr("aria-label","发送给 {0} 的消息","Message to {0}",conversationLabel(instance.name))} ${uiAttr("placeholder", "输入消息…", "Write a message…")} rows="2">${escape(draft.text)}</textarea><div class="composer-footer"><div class="composer-tools"><button type="button" class="icon-btn" id="conversation-upload" ${uiAttr("title", "上传文件", "Upload file")} ${uiAttr("aria-label", "上传文件", "Upload file")}>${icon("plus")}</button><span id="composer-status"></span></div>${requiresModel()?'<span data-api-usage></span><span class="context-meter-wrap"></span>':""}${selectable?`<button type="button" class="btn composer-model" data-choose-model ${uiAttr("aria-label", "选择下次任务的模型", "Select model for the next task")}></button>`:'<span class="composer-model"></span>'}<button class="composer-send" type="submit" ${uiAttr("aria-label", "发送消息", "Send message")}>${icon("arrow")}</button><button class="composer-stop" type="button" id="conversation-stop" ${uiAttr("aria-label", "请求停止当前工作", "Stop current work")} hidden><span></span></button></div></form></div></section><aside class="inspector" ${uiAttr("aria-label", "任务记录", "Task history")}><div class="inspector-section"><h3>${uiText("任务记录", "Task history")}</h3><div id="conversation-runs"></div><button class="text-link" id="older-runs" hidden>${uiText("更多任务", "More tasks")}</button></div><details class="inspector-section"><summary>${uiText("执行上下文", "Execution context")}</summary><dl class="v2-kv"><dt>${uiText("实例", "Instance")}</dt><dd>${escape(instance.id)}</dd><dt>${uiText("最近任务的模型", "Last task model")}</dt><dd data-run-model>${uiText("暂无记录", "No records yet")}</dd></dl></details></aside></div>`;
  const feed=$(".transcript",root),editor=$("#chat-input",root),container=$("#conversation-entries",root),live=$("#conversation-live",root),jump=$("#conversation-latest",root);
  let pendingHuman=false,contextUsage=null,apiUsage=null,meterMarkup=null;
  const photos=attachImages($("#composer",root),editor,$("#conversation-upload",root),draft,projectId,sessionId,paintComposer);
  app.paintConversationInput=async()=>{
    if(s.page!=="conversation"||s.selectedInstance?.id!==instance.id||!root.isConnected)return;
    const request=humanRequests(s).find(row=>!row.workflow_run_id&&row.instance_id===instance.id);
    pendingHuman=Boolean(request);
    setConversationInputLock(root,editor,{pendingHuman,removed});
    photos.paint();
    paintComposer();
    await renderInputPanel(app,root.querySelector("[data-input-panel]"),request);
  };
  if(removed){$("#composer",root).classList.add("is-read-only");editor.readOnly=true;}
  let entries=[],before=null,runs=[],runCursor=null,first=true,closed=false,loading=false,again=false,stream=null,streamId=null,submitting=false,refreshTimer=null,liveValue=null,readPosition=0,marking=false;
  const nodes=new Map();
  const current=()=>!closed&&s.project?.id===projectId&&s.selectedInstance?.id===instance.id&&s.page==="conversation";
  let checking=null, warned=false;
  const environment=$("[data-environment]",root);
  function inspectEnvironment(){
    if(checking)return checking;
    environment.disabled=true;
    environment.innerHTML=uiText("检查环境…","Checking environment…");
    checking=rpc("agents.check",{agent_id:instance.agent_id,project_id:projectId}).then(result=>{
      warned=false;
      if(current()){
        environment.innerHTML=environmentBadges(result.workspace_check);
        if(result.tools.unavailable.length)environment.innerHTML+=`<span>${uiText("{0} 项工具不可用","{0} tools unavailable",result.tools.unavailable.length)}</span>`;
        environment.classList.toggle("needs-attention",result.workspace_check.state!=="resolved"||!!result.tools.unavailable.length);
      }
      return result;
    }).catch(error=>{
      environment.innerHTML=uiText("重新检查环境","Recheck environment");
      checking=null;
      if(current())notify(error.message,true);
    }).finally(()=>{environment.disabled=false;});
    return checking;
  }
  function showCheck(result){
    const content=element(configurationCheck(result));
    if(result.workspace_check.state==="needs_configuration"){
      warned=true;
      content.append(element(`<p>${uiText("部分工具不可用。无需使用时可关闭检查。","Local tools may be unavailable. If the task can proceed without them, close this check and send again.")}</p>`));
    }
    const close=modal(uiMessage("已保存配置检查","Saved configuration check"),content);
    const actions=element(`<footer class="dialog-footer">
      <button class="btn" data-settings>${uiText("设置智能体","Configure agent")}</button>
      <button class="btn primary" data-recheck>${uiText("重新检查","Check again")}</button></footer>`);
    content.append(actions);
    $("[data-settings]",actions).onclick=()=>{close();app.openSettings(instance.agent_id);};
    $("[data-recheck]",actions).onclick=async()=>{
      await close();checking=null;
      const updated=await inspectEnvironment();if(updated&&current())showCheck(updated);
    };
  }
  if(!removed&&instance.role==="main"&&(definition?.tools?.local?.length||definition?.execution?.program?.length)){
    environment.hidden=false;
    environment.onclick=async()=>{const result=await inspectEnvironment();if(result&&current())showCheck(result);};
    inspectEnvironment();
  }
  await app.paintConversationInput();
  function preserveScroll(update,prepend=false){
    const restore=first?null:followReader(feed,"[data-entry-id]",prepend);
    update();
    if(first){feed.scrollTop=feed.scrollHeight;first=false;}
    else restore();
    jump.hidden=nearBottom(feed);
  }
  function draw({prepend=false,updateRun=false}={}){
    preserveScroll(()=>{
      const items=conversationItems(entries),keys=new Set();let cursor=container.firstElementChild;
      for(const item of items){
        keys.add(item.key);let record=nodes.get(item.key);
        const incoming=!first&&!record&&!prepend&&item===items.at(-1)&&!cursor;
        if(!record){record={node:document.createElement("div"),item:null};record.node.dataset.entryId=item.key;nodes.set(item.key,record);}
        const old=record.item,unchanged=old?.kind===item.kind&&(item.kind==="activity"?old.entries.length===item.entries.length&&old.entries.every((entry,index)=>entry.action_id===item.entries[index].action_id&&entry.text===item.entries[index].text):["text","characters","action_id","created_at","integrity"].every(key=>old.entry[key]===item.entry[key])&&old.entry.source?.kind===item.entry.source?.kind&&old.entry.source?.name===item.entry.source?.name);
        if(!unchanged){const open=record.node.querySelector("details")?.open;record.node.innerHTML=conversationItemHTML(item,projectId);record.item=item;if(open)record.node.querySelector("details").open=true;}
        if(record.node===cursor)cursor=cursor.nextElementSibling;
        else container.insertBefore(record.node,cursor);
        if(incoming)messageArrived(record.node);
      }
      for(const [key,record] of nodes)if(!keys.has(key)){record.node.remove();nodes.delete(key);}
      if(!items.length&&!container.querySelector(".conversation-empty"))container.innerHTML=`<div class="conversation-empty">${icon("spark")}<h2>${escape(definition?.name||conversationLabel(instance.name))}</h2></div>`;
      if(items.length)container.querySelector(".conversation-empty")?.remove();
      $("#older-conversation",root).hidden=before==null;
      if(updateRun){drawState();drawLive();}
    },prepend);
    bindReceipts();
  }
  function bindReceipts(){
    for(const button of container.querySelectorAll("[data-original-action]"))button.onclick=()=>showAction(button.dataset.originalAction);
    for(const details of container.querySelectorAll(".conversation-activity"))details.ontoggle=async()=>{
      if(!details.open)return;
      for(const receipt of details.querySelectorAll("[data-activity]:not([data-loaded])")){
        receipt.dataset.loaded="true";
        try{const result=await rpc("runs.action",{action_id:receipt.dataset.activity,limit:8192});if(!current())return;
          if(result.next_offset!=null)continue;
          const calls=JSON.parse(result.text||"{}").message?.tool_calls||[];
          if(calls.length)receipt.prepend(element(`<div class="tool-call-list">${calls.map(call=>`<div>${icon("terminal")}<span>${escape(call.function?.name||languageLabel("工具调用", "Tool call"))}</span></div>`).join("")}</div>`));
        }catch(error){delete receipt.dataset.loaded;notify(error.message,true);}
      }
    };
  }
  function conversationBadge(latest){
    const label=pendingHuman?languageLabel("等待你回复", "Awaiting your reply"):conversationWaitLabel(latest);
    return label?`<span class="v2-state waiting"><i class="dot waiting"></i>${label}</span>`:latest?badge(latest.state,true):"";
  }
  function paintComposer(){
    const latest=runs[0],running=runs.find(run=>liveStates.has(run.state));
    $("#conversation-state",root).innerHTML=conversationBadge(latest);
    const stop=$("#conversation-stop",root),send=$(".composer-send",root);
    stop.hidden=!running;stop.disabled=!!running?.cancel_requested_at;send.hidden=!!running;send.disabled=pendingHuman||submitting||(!editor.value.trim()&&!draft.images?.length)||draft.uploading||!modelReady();
    $("#composer-status",root).textContent=removed?languageLabel("对话已删除", "Instance deleted"):pendingHuman?languageLabel("请先回复上方问题", "Reply to the question above first"):running?.cancel_requested_at?languageLabel("正在停止…", "Stop requested. Awaiting confirmation."):latest?.wait?.mode==="agent"&&latest.state==="waiting"?languageLabel("等待回复中", "Awaiting reply"):running?languageLabel("正在工作", "Working"):"";
  }
  function drawState(){
    const latest=runs[0],running=runs.find(run=>liveStates.has(run.state));
    $(".composer-model",root).textContent=modelLabel();
    const meter=$(".context-meter-wrap",root);
    if(meter){
      usageHint($("[data-api-usage]",root),apiUsage,modelLabel());
      const markup=contextMeterHTML(contextUsage);
      if(markup!==meterMarkup){meter.innerHTML=markup;meterMarkup=markup;}
    }
    $("[data-run-model]",root).textContent=latest?.model_summary?.name||languageLabel("暂无记录", "No records yet");
    $("#conversation-runs",root).innerHTML=runs.map(run=>`<button class="task-mini" data-conversation-run="${escape(run.id)}"><span class="title">${escape(run.display?.title||run.goal||languageLabel("工作目标", "Work objective"))}</span><span class="task-mini-meta">${badge(run.state,true)}<time>${dateMarkup(run.created_at)}</time></span></button>`).join("")||`<p class="form-hint">${uiText("暂无任务。", "No tasks yet.")}</p>`;
    $("#older-runs",root).hidden=runCursor==null;
    $("#conversation-notice",root).innerHTML=latest&&!running?`${diagnosisHTML(latest.error)}<div class="conversation-run-footer">${conversationBadge(latest)}<button class="text-link" data-conversation-run="${escape(latest.id)}">${uiText("任务详情", "Task details")}${icon("chevron")}</button></div>`:"";
    for(const button of root.querySelectorAll("[data-conversation-run]"))button.onclick=()=>showRun(app,button.dataset.conversationRun);
    for(const button of root.querySelectorAll("[data-evidence-action]"))button.onclick=()=>showAction(button.dataset.evidenceAction,button.dataset.evidenceAttempt||null);
    paintComposer();
    if((running?.id||null)!==streamId){
      stream?.close();stream=null;streamId=running?.id||null;
      if(running||latest?.state==="completed"){liveValue=null;live.innerHTML="";}
      if(running)stream=observeRun({runId:running.id,projectId,listeners:app.runListeners,readResponse:params=>rpc("runs.response",params),onSync:queueRefresh,onChange:value=>{
        if(!current())return;
        liveValue=value;preserveScroll(drawLive);
      }});
    }
  }
  function drawLive(){
    if(!liveValue)return;
    const value=liveValue,saved=value.actionId&&entries.some(entry=>entry.action_id===value.actionId);
    const output=value.text?value:value.previous;
    if(!live.querySelector(".live-response")){
      live.innerHTML='<div class="message-text live-response"></div><div class="stream-label" role="status"></div>';
      live.renderText=streamMarkdown(live.querySelector(".live-response"));
    }
    const body=live.querySelector(".live-response"),label=live.querySelector(".stream-label");
    body.hidden=!output||saved;
    if(!body.hidden)live.renderText(output.text,output.actionId+":"+output.attemptId);
    const note=value.note?`${value.connected&&(!value.run||liveStates.has(value.run.state))?'<span class="typing-dots" aria-hidden="true"><i></i><i></i><i></i></span>':icon("activity")}<span>${escape(value.note)}</span>`:"";
    if(label.innerHTML!==note)label.innerHTML=note;
  }
  async function readHistory(bounds={}){
    const scope={instance_id:instance.id,project_id:projectId};
    const page=await rpc("instances.history",{...scope,...bounds,limit:historyPageSize,message_page:true,include_usage:!bounds.before});
    const pending=page.items.filter(entry=>entry.next_offset!=null);
    if(!pending.length||!current())return page;
    const bodies=new Map();
    const read=(entry_id,offset)=>rpc("instances.message",{...scope,entry_id,offset});
    let next=0;
    await Promise.all(Array.from({length:Math.min(pending.length,4)},async()=>{
      while(next<pending.length&&current()){
        const entry=await completeMessageText(pending[next++],read);
        bodies.set(entry.id,entry);
      }
    }));
    return {...page,items:page.items.map(entry=>bodies.get(entry.id)||entry)};
  }
  async function readNewHistory(after){
    const page=await readHistory(after==null?{}:{after});
    if(after==null)return page;
    const items=[...page.items];
    let cursor=page.cursor;
    while(cursor!=null&&current()){
      const earlier=await readHistory({after,before:cursor});
      items.push(...earlier.items);
      cursor=earlier.cursor;
    }
    return {...page,items,cursor:null};
  }
  function queueRefresh(){if(!closed&&refreshTimer===null)refreshTimer=setTimeout(()=>{refreshTimer=null;refresh().catch(error=>notify(error.message,true));},100);}
  async function refresh(){
    if(!current())return;if(instance.draft){draw({updateRun:true});return;}if(loading){again=true;return;}loading=true;
    try{do{again=false;const [page,recent]=await Promise.all([readNewHistory(entries.at(-1)?.position),rpc("runs.list",{session_id:sessionId,project_id:projectId,instance_id:instance.id,limit:25})]);if(!current())return;
      contextUsage=page.context_usage;apiUsage=page.usage_summary;
      if(!entries.length)before=page.cursor;entries=mergeEntries(entries,page.items);
      if(!runs.length)runCursor=recent.cursor;runs=[...new Map([...runs,...recent.items].map(run=>[run.id,run])).values()].sort((a,b)=>b.position-a.position);
      draw({updateRun:true});await markRead();
    }while(again);}finally{loading=false;}
  }
  async function markRead(){
    if(marking||!current()||instance.draft||document.visibilityState!=="visible"||$(".v2-dialog-backdrop,.modal-backdrop")||!nearBottom(feed)||!entries.length)return;
    const position=entries.at(-1).position;if(position<=readPosition)return;marking=true;let succeeded=false;
    try{const result=await rpc("instances.mark_read",{instance_id:instance.id,project_id:projectId,position});readPosition=Math.max(readPosition,result.position);succeeded=true;if(current())app.applyUnread(result.summary);}
    catch(error){notify(error.message,true);}finally{marking=false;if(succeeded&&current()&&entries.at(-1)?.position>readPosition)markRead();}
  }
  const visible=()=>{if(document.visibilityState==="visible")markRead();};
  document.addEventListener("visibilitychange",visible);document.addEventListener("oea-modal-close",visible);
  document.addEventListener("oea-language-change",drawState);
  active={root,instanceId:instance.id,removed,refresh,close(){document.removeEventListener("oea-language-change",drawState);closed=true;clearTimeout(refreshTimer);stream?.close();document.removeEventListener("visibilitychange",visible);document.removeEventListener("oea-modal-close",visible);}};
  watchEarlier(feed,()=>$("#older-conversation",root),()=>before);
  $("#older-conversation",root).onclick=async event=>{const button=event.currentTarget;button.disabled=true;try{const older=await readHistory({before});if(!current())return;entries=mergeEntries(entries,older.items);before=older.cursor;draw({prepend:true});}catch(error){notify(error.message,true);}finally{button.disabled=false;}};
  $("#older-runs",root).onclick=async event=>{const button=event.currentTarget;button.disabled=true;try{const page=await rpc("runs.list",{session_id:sessionId,project_id:projectId,instance_id:instance.id,cursor:runCursor,limit:25});if(!current())return;runs.push(...page.items);runCursor=page.cursor;drawState();}catch(error){notify(error.message,true);}finally{button.disabled=false;}};
  if(selectable)$("[data-choose-model]",root).onclick=async()=>{
    try{
      const models=await listChoices(app,"models.list");if(!current())return;
      const selected=s.selectedInstance,row=agentRow(),defaultName=row.model_summary?.main?.name||languageLabel("未选择", "None selected");
      const choice=(id,label,summary)=>{
        const chosen=(selected.model_ref||"")===id;
        return `<div class="model-choice-row"><button type="button" class="model-choice" data-pick="${escape(id)}" aria-pressed="${chosen}">
          <span class="choice-check">${chosen?icon("check"):""}</span><span>${escape(label)}</span></button>
          ${summary?`<button type="button" class="icon-btn" data-set-default="${escape(id)}" ${uiAttr("title","将 {0} 设为默认模型","Use {0} as the agent default",label)} ${uiAttr("aria-label","将 {0} 设为默认模型","Use {0} as the agent default",label)}>${icon("sliders")}</button>`:""}</div>`;
      };
      const content=element(`<div class="model-choices">${choice("",languageLabel("跟随默认 · ","Use default · ")+defaultName,false)}${models.map(model=>choice(model.id,model.name,true)).join("")}
        ${models.length?"":`<button type="button" class="btn" data-box>${uiText("管理模型", "Manage models")}</button>`}</div>`);
      const close=modal(uiMessage("选择模型", "Choose model"),content);
      let saving=false;
      content.onclick=async event=>{
        const button=event.target.closest("button");
        if(!button||saving||!current())return;
        if(button.hasAttribute("data-box")){await close();await app.navigate("api-box");return;}
        const agentDefault=button.hasAttribute("data-set-default");
        const id=agentDefault?button.dataset.setDefault:button.dataset.pick;
        saving=true;content.setAttribute("aria-busy","true");
        try{
          await applyModelChoice(app,{instance:s.selectedInstance,agent:agentRow(),model:models.find(item=>item.id===id)||null,agentDefault});
          if(current())drawState();
          await close();
        }catch(error){notify(error.message,true);}
        finally{saving=false;content.removeAttribute("aria-busy");}
      };
    }catch(error){notify(error.message,true);}
  };
  $("#conversation-settings",root).onclick=()=>app.openSettings(instance.agent_id);
  $("#instance-inspector",root).onclick=event=>{const expanded=$(".chat-layout",root).classList.toggle("show-inspector");event.currentTarget.setAttribute("aria-expanded",String(expanded));};
  jump.onclick=()=>{feed.scrollTop=feed.scrollHeight;jump.hidden=true;};
  feed.addEventListener("scroll",()=>{jump.hidden=nearBottom(feed);if(jump.hidden)markRead();},{passive:true});
  const resize=()=>{editor.style.height="auto";editor.style.height=Math.min(editor.scrollHeight,200)+"px";};
  editor.oninput=()=>{draft.text=editor.value;draft.key=crypto.randomUUID();for(const id of attachments.get(instance.id)?.keys()||[])if(!editor.value.includes(id))attachments.get(instance.id).delete(id);resize();$(".composer-send",root).disabled=pendingHuman||submitting||(!editor.value.trim()&&!draft.images?.length)||draft.uploading||!modelReady();};
  editor.onkeydown=event=>{if(event.key==="Enter"&&!event.shiftKey&&!event.isComposing&&event.keyCode!==229){event.preventDefault();if(!pendingHuman&&!runs.some(run=>liveStates.has(run.state)))$("#composer",root).requestSubmit();}};
  $("#conversation-upload",root).onclick=()=>uploadArtifact(app,artifact=>{
    let selected=attachments.get(instance.id);if(!selected){selected=new Map();attachments.set(instance.id,selected);}
    if(selected.size>=32&&!selected.has(artifact.id))throw new Error(languageLabel("文件已上传；一次工作最多可分配 32 个来源文件。", "File uploaded. Each task accepts up to 32 source files."));
    selected.set(artifact.id,artifact);draft.text+="\nArtifactRef: "+artifact.id+" ("+artifact.name+")";draft.key=crypto.randomUUID();if(current()){editor.value=draft.text;resize();$(".composer-send",root).disabled=pendingHuman||!modelReady();}
  },photos.add);
  $("#conversation-stop",root).onclick=async event=>{const run=runs.find(value=>liveStates.has(value.state)),button=event.currentTarget;if(!run)return;button.disabled=true;try{await rpc("runs.cancel",{run_id:run.id});notify(uiMessage("已请求停止。", "Stop requested. Check the execution receipt for the outcome."));await refresh();}catch(error){button.disabled=false;notify(error.message,true);}};
  $("#composer",root).onsubmit=async event=>{
    if(removed||pendingHuman){event.preventDefault();return;}
    event.preventDefault();const input=editor.value;if(submitting||draft.uploading||(!input.trim()&&!draft.images.length)||!modelReady()||runs.some(run=>liveStates.has(run.state)))return;
    const image_ids=draft.images.map(image=>image.id);
    const key=draft.key,artifact_ids=[...(attachments.get(instance.id)?.keys()||[])].filter(id=>input.includes(id));submitting=true;$(".composer-send",root).disabled=true;
    try{
      if(instance.draft){
        if(checking&&!warned){
          const result=await checking;
          if(!current())return;
          if(result?.workspace_check.state==="needs_configuration"){showCheck(result);return;}
        }
        const oldId=instance.id,created=await rpc("instances.create",{session_id:sessionId,agent_id:instance.agent_id,name:instance.creationName,...(instance.model_ref?{model_ref:instance.model_ref}:{})});
        Object.assign(instance,created,{draft:false});drafts.delete(oldId);drafts.set(instance.id,draft);
        if(attachments.has(oldId)){attachments.set(instance.id,attachments.get(oldId));attachments.delete(oldId);}
        s.conversationDrafts=(s.conversationDrafts||[]).filter(value=>value!==instance);
        if(s.session?.id===sessionId){if(!s.instances.some(value=>value.id===instance.id))s.instances.push(instance);s.openTabs=s.openTabs.map(id=>id===oldId?instance.id:id);}
        if(active?.root===root)active.instanceId=instance.id;
        if(current()){$(".chat-identity h2",root).textContent=conversationLabel(instance.name);app.refreshFrame();}
      }
      await rpc("runs.submit",{spec:{instance_id:instance.id,input:input||"[图片]",artifact_ids,image_ids,idempotency_key:key}});if(draft.key===key){photos.clear();draft.text="";draft.key=crypto.randomUUID();}for(const id of artifact_ids)attachments.get(instance.id)?.delete(id);if(current()){editor.value=draft.text;resize();await refresh();feed.scrollTop=feed.scrollHeight;editor.focus();}await app.reloadInstances();app.refreshFrame();}
    catch(error){notify(error.message,true);}finally{submitting=false;if(current())$(".composer-send",root).disabled=pendingHuman||(!editor.value.trim()&&!draft.images?.length)||draft.uploading||!modelReady();}
  };
  resize();await refresh();
}
