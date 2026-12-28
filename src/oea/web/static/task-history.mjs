import { conversationLabel } from "./chat-targets.mjs";
import { $, escape, icon, rpc, element, modal, notify, badge } from "./ui.mjs";
import { setMessage, message as uiMessage, uiOption, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import { compactTitle } from "./presentation.mjs";
import { showRun,taskBadge } from "./runs.mjs";
const historyDateOptions={year:"numeric",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"};
const historyDates=["zh-CN","en"].map(locale=>new Intl.DateTimeFormat(locale,historyDateOptions));

export async function showTaskHistory(app,view="all"){
  const project_id=app.state.project?.id,currentSession=app.state.session?.id;
  if(!project_id)return;
  const attention=view==="attention",selected=new Map();
  let scope="project",page=0,cursors=[0],next=null,items=[],busy=false,closed=false,epoch=0,timer=null,refreshOverview=false;
  const content=element(`<section class="task-history-dialog"><div class="task-history-toolbar"><label>${uiText("范围", "Scope")}<select data-history-scope><option value="project" ${uiOption("当前项目 · 全部会话（含已归档）", "Current project · all sessions (including archived)")}>${languageLabel("当前项目 · 全部会话（含已归档）", "Current project · all sessions (including archived)")}</option>${currentSession?`<option value="session" ${uiOption("当前会话", "Current session")}>${languageLabel("当前会话", "Current session")}</option>`:""}</select></label><div class="task-history-actions">${attention?`<span data-selection-count>${uiText("已选 0 项", "0 selected")}</span><button class="btn small" data-handle disabled>${uiText("标记已处理", "Mark handled")}</button>`:""}<button class="icon-btn" data-refresh ${uiAttr("title", "刷新记录", "Refresh history")} ${uiAttr("aria-label", "刷新记录", "Refresh history")}>${icon("refresh")}</button></div></div>${attention?`<p class="task-history-hint">${uiText("标记后移出待办，任务记录保留。", "Marking a task handled removes it from pending work and preserves execution status, receipts and usage.")}</p>`:""}<div class="task-history-table" data-rows></div><p class="task-history-error" role="status" data-notice></p><footer class="task-history-footer"><span data-page-label></span><div><button class="icon-btn" data-previous ${uiAttr("title", "上一页", "Previous page")} ${uiAttr("aria-label", "上一页", "Previous page")}>${icon("chevron")}</button><button class="icon-btn" data-next ${uiAttr("title", "下一页", "Next page")} ${uiAttr("aria-label", "下一页", "Next page")}>${icon("chevron")}</button></div></footer></section>`);
  const close=modal(attention?languageLabel("所有待处理任务", "All pending tasks"):languageLabel("所有历史任务", "Task history"),content,{size:"wide"});
  function controls(){
    content.setAttribute("aria-busy",String(busy));
    $("[data-previous]",content).disabled=busy||page===0;$("[data-next]",content).disabled=busy||next==null;
    $("[data-refresh]",content).disabled=busy;$("[data-history-scope]",content).disabled=busy;
    if(attention){$("[data-handle]",content).disabled=busy||selected.size===0;setMessage($("[data-selection-count]",content),uiMessage("已选 {0} 项","{0} selected",selected.size));}
    for(const check of content.querySelectorAll('[data-select-task],[data-select-page]'))check.disabled=busy;
  }
  function render(){
    $("[data-rows]",content).innerHTML=items.length?`<table><thead><tr>${attention?`<th class="task-checkbox"><input type="checkbox" data-select-page ${uiAttr("aria-label", "选择本页任务", "Select tasks on this page")}></th>`:""}<th>${uiText("任务", "Task")}</th><th class="task-scope-column">${uiText("会话 / Agent", "Session / agent")}</th><th class="task-state-column">${uiText("状态", "Status")}</th><th class="task-time-column">${uiText("创建时间", "Created")}</th><th><span class="sr-only">${uiText("详情", "Details")}</span></th></tr></thead><tbody>${items.map(run=>{
      const title=compactTitle(run.display?.title||run.goal||(run.instance_name&&conversationLabel(run.instance_name))||languageLabel("工作任务", "Task"));
      return `<tr>${attention?`<td class="task-checkbox"><input type="checkbox" data-select-task="${escape(run.id)}" ${uiAttr("aria-label","选择 {0}","Select {0}",title)} ${selected.has(run.id)?"checked":""}></td>`:""}<td><button class="text-link task-history-title" data-open-task="${escape(run.id)}" title="${escape(title)}">${escape(title)}</button><small>${escape(conversationLabel(run.instance_name))}</small></td><td><span>${escape(run.session_name)}${run.session_archived?uiText(" · 已归档"," · archived"):""}</span><small>${escape(app.state.agents.find(item=>item.definition.id===run.agent_id)?.definition.name||run.agent_id)}</small></td><td>${taskBadge(run)}${run.handling_state==="handled"?`<small>${uiText("执行状态：", "Execution status:")}${badge(run.state)}</small>`:run.attention_reasons?.includes("usage")?`<small>${uiText("用量待核对", "Usage pending review")}</small>`:""}</td><td class="task-history-time">${uiText(...historyDates.map(formatter=>formatter.format(run.created_at)))}</td><td><button class="icon-btn" data-open-task="${escape(run.id)}" ${uiAttr("title", "查看任务详情", "View task details")} ${uiAttr("aria-label","查看 {0} 的详情","View details for {0}",title)}>${icon("arrow")}</button></td></tr>`;
    }).join("")}</tbody></table>`:`<p class="quiet-state">${attention?uiText("此范围没有待处理任务。", "No pending tasks in this scope."):uiText("此范围没有历史任务。", "No task history in this scope.")}</p>`;
    setMessage($("[data-page-label]",content),items.length?uiMessage("第 {0} 页 · 每页 20 条 · 本页 {1} 条","Page {0} · 20 per page · {1} shown",page+1,items.length):uiMessage("第 {0} 页 · 每页 20 条","Page {0} · 20 per page",page+1));
    for(const button of content.querySelectorAll('[data-open-task]'))button.onclick=()=>showRun(app,button.dataset.openTask,items.find(run=>run.id===button.dataset.openTask));
    for(const check of content.querySelectorAll('[data-select-task]'))check.onchange=()=>{
      const row=items.find(item=>item.id===check.dataset.selectTask);
      if(check.checked){if(selected.size>=100){check.checked=false;notify(uiMessage("每次最多选择 100 项，请先处理已有选择", "Handle the current selection before selecting more (100 max)."),true);return;}selected.set(row.id,{run_id:row.id,expected_updated_at:row.updated_at});}
      else selected.delete(row.id);
      selectionState();
    };
    const all=$("[data-select-page]",content);if(all)all.onchange=()=>{
      if(all.checked){const additions=items.filter(row=>!selected.has(row.id));if(selected.size+additions.length>100){all.checked=false;notify(uiMessage("每次最多选择 100 项，请先处理已有选择", "Handle the current selection before selecting more (100 max)."),true);return;}for(const row of additions)selected.set(row.id,{run_id:row.id,expected_updated_at:row.updated_at});}
      else for(const row of items)selected.delete(row.id);
      for(const check of content.querySelectorAll('[data-select-task]'))check.checked=selected.has(check.dataset.selectTask);
      selectionState();
    };
    selectionState();
  }
  function selectionState(){const all=$("[data-select-page]",content);if(all){const count=items.filter(row=>selected.has(row.id)).length;all.checked=count===items.length&&count>0;all.indeterminate=count>0&&count<items.length;}controls();}
  async function load({reset=false}={}){
    if(closed)return;if(reset){page=0;cursors=[0];}
    const request=++epoch;busy=true;controls();
    try{
      const result=await rpc("runs.list",{project_id,view,limit:20,cursor:cursors[page],...(scope==="session"?{session_id:currentSession}:{})});
      if(closed||request!==epoch)return;
      items=result.items;next=result.cursor;
      for(const row of items)if(selected.has(row.id)&&(row.handling_state==="handled"||selected.get(row.id).expected_updated_at!==row.updated_at))selected.delete(row.id);
      render();
    }catch(error){if(!closed)$("[data-notice]",content).textContent=error.message;}
    finally{if(!closed&&request===epoch){busy=false;controls();
      if(document.activeElement===document.body&&content.closest(".v2-dialog-backdrop")===document.querySelector("#modal-root")?.lastElementChild)
        $("[data-history-scope]",content).focus({preventScroll:true});
    }}
  }
  $("[data-history-scope]",content).onchange=event=>{scope=event.target.value;selected.clear();$("[data-notice]",content).textContent="";load({reset:true});};
  $("[data-previous]",content).onclick=()=>{if(page>0){page--;load();}};
  $("[data-next]",content).onclick=()=>{if(next!=null){page++;cursors[page]=next;load();}};
  $("[data-refresh]",content).onclick=()=>load();
  if(attention)$("[data-handle]",content).onclick=async()=>{
    busy=true;controls();const request=[...selected.values()];
    try{
      const result=await rpc("runs.mark_handled",{project_id,items:request});
      if(closed)return;
      for(const item of [...result.items,...result.conflicts])selected.delete(item.run_id);
      setMessage($("[data-notice]",content),result.conflicts.length?uiMessage("{0} 项已处理；{1} 项状态已变化，请重新选择。","{0} handled. Select the {1} changed items again.",result.items.length,result.conflicts.length):uiMessage("已将 {0} 项标记为已处理。","Marked {0} handled.",result.items.length));
      await load({reset:true});await app.reloadInstances();if(app.state.page==="overview")await app.render();refreshOverview=false;
    }catch(error){if(!closed){setMessage($("[data-notice]",content),uiMessage("未确认标记结果：{0}。已重新读取记录。","Update unconfirmed: {0}. History reloaded.",error.message));await load({reset:true});}}
    finally{if(!closed){busy=false;controls();
      if(document.activeElement===document.body&&content.closest(".v2-dialog-backdrop")===document.querySelector("#modal-root")?.lastElementChild)
        $("[data-history-scope]",content).focus({preventScroll:true});
    }}
  };
  const listener=fact=>{
    if(closed||fact.project_id!==project_id||!(/^(run\.|usage\.corrected)/.test(fact.kind)))return;
    refreshOverview=true;
    if(timer)clearTimeout(timer);timer=setTimeout(()=>{timer=null;if(!busy)load();},120);
  };
  app.runListeners.add(listener);
  close.onclose=()=>{closed=true;epoch++;clearTimeout(timer);app.runListeners.delete(listener);if(app.state.page==="overview")(refreshOverview?app.reloadInstances():Promise.resolve()).then(()=>{if(app.state.page==="overview")return app.render();}).catch(error=>notify(error.message,true));};
  await load();
}
