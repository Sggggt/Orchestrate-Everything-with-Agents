import { conversationLabel } from "./chat-targets.mjs";
import { $, dateMarkup, escape, icon, iconButton, rpc, element, modal, notify, empty, badge } from "./ui.mjs";
import { message as uiMessage, uiOption, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import { markdown } from "./markdown.mjs";
import { integrityLabel } from "./diagnostics.mjs";
import { artifactDownload } from "./artifacts.mjs";
import { content as displayContent, compactTitle } from "./presentation.mjs";

export const taskBadge=run=>run.handling_state==="handled"?`<span class="badge handled">${uiText("已处理", "Handled")}</span>`:badge(run.state,true);

export async function renderRuns(app,root){
  const s=app.state;if(!s.session){root.innerHTML=empty(uiMessage(languageLabel("还没有工作会话", "No work sessions yet"), "No work sessions yet"),languageLabel("先创建会话，再开始一个明确的工作目标。", "Create a session to start work."),`<button class="btn primary" id="create-session">${uiText("新建会话", "New session")}</button>`);$("#create-session").onclick=app.createSession;return;}
  const page=await rpc("runs.list",{session_id:s.session.id,project_id:s.project.id,limit:25});if(s.page!=="runs")return;
  root.className="v2-content";root.innerHTML=`<div class="v2-heading"><div><h1>${uiText("运行记录", "Run history")}</h1></div><button class="btn primary" id="new-run">${icon("plus")} ${uiText("新工作", "New task")}</button></div><div class="v2-run-list">${page.items.map(run=>`<article class="v2-run-card"><div><h3>${escape(run.display?.title||conversationLabel(run.instance_name))} <small class="v2-muted">${escape(run.agent_id)} · ${run.model_role==="manager"?"manager":uiText("实例", "Instance")}</small></h3><p>${escape(run.goal||languageLabel("明确工作意图", "Define the task"))}</p><p class="v2-muted">${dateMarkup(run.created_at)}</p></div><div class="v2-actions">${taskBadge(run)}<button class="btn" data-run="${escape(run.id)}">${uiText("查看工作", "View work")}</button></div></article>`).join("")||empty(uiMessage(languageLabel("开始第一个工作", "Start your first task"), "Start your first task"),languageLabel("给 Agent 一个明确目标，交付和错误会保留在这里。", "Give an agent a goal. Deliverables and errors appear here."))}</div>`;
  $("#new-run").onclick=()=>newRun(app);for(const button of root.querySelectorAll("[data-run]"))button.onclick=()=>showRun(app,button.dataset.run);
}
const taskErrors=new Map([
  ["MODEL_OUTPUT_LIMIT_REQUIRED",["请在模型服务中编辑模型，填写“最大输出 token 数”。","In API Box, edit the model and set Max output tokens."]],
  ["MODEL_NOT_CONFIGURED",["请在模型服务中检查模型名称、API 地址和密钥。","Check the model name, API URL and key in API Box."]],
  ["MODEL_CONTEXT_BUDGET",["当前内容超出了可用的输入空间。请检查模型的上下文窗口和 Agent 的输入上限。","The content exceeds the available input space. Check the model’s context window and the agent’s input limit."]],
  ["MODEL_CONTEXT_REJECTED",["模型无法接收这么长的输入。请检查上下文窗口设置。","The input is too long for the model. Check the context window setting."]],
  ["BUDGET_EXHAUSTED",["任务已达到预算上限。打开对话查看详情。","The task reached its budget limit. Open the conversation for details."]]
]);

function taskStatusMessage(run){
  if(run.cancel_requested_at&&!run.stop_confirmed)return uiText("正在确认任务是否已停止","Checking whether the task has stopped");
  const failure=run.error||run.wait?.reason;
  if(failure){
    const message=taskErrors.get(failure.diagnostic?.reason)||taskErrors.get(failure.code);
    return message?uiText(...message):uiText("任务遇到问题，打开对话查看原因。","The task ran into a problem. Open the conversation for details.");
  }
  if(run.wait?.kind==="confirmation")return uiText("现在可以继续任务。","You can now resume the task.");
  if(run.wait?.kind==="runs")return uiText("正在等待子任务完成。","Waiting for subtasks to finish.");
  return escape(run.wait?.prompt||"");
}

export function taskDetailHTML(run,summary,result,projectId){
  const title=compactTitle(run.display?.title||run.goal||summary?.goal||languageLabel("工作任务","Task"));
  const goal=run.goal||summary?.goal;
  const published=run.artifacts||[];
  const reported=run.usage?.run_direct?.provider_reported;
  const hasUsage=reported&&(reported.input_tokens>0||reported.output_tokens>0);
  const review=(run.actions||[]).filter(action=>action.state==="needs_review");
  const human=run.state==="waiting"&&run.wait?.mode==="human";
  const resume=["failed","waiting"].includes(run.state)&&run.wait?.kind!=="input"&&!run.cancel_requested_at;
  const info=taskStatusMessage(run);
  const actions=[
    human?`<button class="btn primary" data-reply>${uiText("回复并继续","Reply and continue")}</button>`:"",
    resume?`<button class="btn" id="resume-run">${uiText("继续任务","Resume task")}</button>`:"",
    ...review.map((action,index)=>`<button class="btn" data-confirm="${escape(action.id)}">${review.length===1?uiText("确认执行结果","Review outcome"):uiText("确认第 {0} 项执行结果","Review outcome {0}",index+1)}</button>`)
  ].join("");
  const resultBody=[result?.text?markdown(result.text):"",result?.data&&Object.keys(result.data).length?displayContent(result.data):""].join("");
  return `<div class="task-detail-heading">${badge(run.state,true)}<h3>${escape(title)}</h3>
    <p>${[summary?.instance_name&&conversationLabel(summary.instance_name),run.model_summary?.name].filter(Boolean).map(escape).concat(dateMarkup(run.created_at)).join('<span aria-hidden="true">·</span>')}</p></div>
    ${goal&&goal!==title?`<section class="task-detail-section"><h4>${uiText("目标","Goal")}</h4><div class="markdown">${markdown(goal)}</div>${run.goal_truncated?`<p class="form-hint">${uiText("目标较长，打开对话可查看完整内容。","Open the conversation to read the full goal.")}</p>`:""}</section>`:""}
    ${info||actions?`<section class="task-detail-attention"><h4>${actions?uiText("下一步","Next step"):uiText("当前状态","Status")}</h4>${info?`<p>${info}</p>`:""}${actions?`<div class="inline-actions">${actions}</div>`:""}</section>`:""}
    ${resultBody?`<section class="task-detail-section"><h4>${uiText("结果","Result")}</h4><div class="task-result markdown">${resultBody}</div></section>`:""}
    ${published.length?`<section class="task-detail-section"><h4>${uiText("文件","Files")}</h4><div class="task-result-files">${published.map(file=>`<a href="${escape(artifactDownload(file.id,projectId))}" download>${icon("file")}<span>${escape(file.name)}</span>${icon("download")}</a>`).join("")}</div></section>`:""}
    ${hasUsage?`<dl class="task-detail-usage"><div><dt>${uiText("输入 token","Input tokens")}</dt><dd>${reported.input_tokens==null?"—":Number(reported.input_tokens).toLocaleString()}</dd></div><div><dt>${uiText("输出 token","Output tokens")}</dt><dd>${reported.output_tokens==null?"—":Number(reported.output_tokens).toLocaleString()}</dd></div></dl>`:""}`;
}

export async function showRun(app,identity,summaryOverride=null){
  const content=element(`<div class="run-dialog task-detail"><div id="run-observation">${uiText("正在读取任务…","Loading task…")}</div>
    <footer class="dialog-footer"><button class="btn" id="run-files">${icon("folder")}${uiText("浏览文件","Browse files")}</button>
    <button class="icon-btn" id="refresh-run" ${uiAttr("aria-label","刷新任务","Refresh task")}>${icon("refresh")}</button>
    <button class="btn" id="open-run-chat">${icon("chat")}${uiText("打开对话","Open conversation")}</button></footer></div>`);
  const close=modal(uiMessage("任务详情","Task details"),content,{size:"medium"});
  let closed=false,loading=false,dirty=false,run=null,timer=null,result=null;
  const listener=fact=>{if(fact.run_id===identity&&!timer&&(/^(run|artifact|input)\./.test(fact.kind)||["model.completed","model.failed","usage.corrected"].includes(fact.kind)))timer=setTimeout(()=>{timer=null;render().catch(error=>notify(error.message,true));},120);};
  app.runListeners.add(listener);
  close.onclose=()=>{closed=true;clearTimeout(timer);app.runListeners.delete(listener);};
  async function render(){
    if(closed)return;
    if(loading){dirty=true;return;}
    loading=true;
    try{do{
      dirty=false;
      run=await rpc("runs.inspect",{run_id:identity});
      if(closed)return;
      if(run.state==="completed"&&run.result_available&&!result)result=await rpc("runs.result",{run_id:identity});
      if(closed)return;
      const summary=summaryOverride||app.state.runs.find(value=>value.id===identity);
      $("#run-observation",content).innerHTML=taskDetailHTML(run,summary,result,app.state.project.id);
      const reply=$("[data-reply]",content),resume=$("#resume-run",content);
      if(reply)reply.onclick=()=>{close();app.openInput(run.wait.request_id).catch(error=>notify(error.message,true));};
      if(resume)resume.onclick=()=>resumeRun(run,render);
      for(const button of content.querySelectorAll("[data-confirm]"))button.onclick=()=>confirmAction(app,run.actions.find(action=>action.id===button.dataset.confirm),render);
    }while(dirty&&!closed);}finally{loading=false;}
  }
  $("#run-files",content).onclick=()=>{if(run)showCandidates(app,run.id);};
  $("#refresh-run",content).onclick=()=>render().catch(error=>notify(error.message,true));
  $("#open-run-chat",content).onclick=async()=>{if(!run)return;try{close();await app.openInstance(run.instance_id);}catch(error){notify(error.message,true);}};
  try{await render();}catch(error){if(!closed)$("#run-observation",content).textContent=error.message;notify(error.message,true);}
}
export async function showCommand(app,runId,identity){
  const content=element(`<div><p id="command-status"></p><dl class="v2-kv" id="command-environment"></dl><p class="v2-muted" id="command-capture"></p><div id="command-downloads" class="inline-actions"></div><h3>${uiText("标准输出", "Standard output")}</h3><pre id="command-stdout" class="v2-pre"></pre><h3>${uiText("标准错误", "Standard error")}</h3><pre id="command-stderr" class="v2-pre"></pre><button class="btn" id="command-read">${uiText("读取后续已保存输出", "Load remaining saved output")}</button></div>`);
  modal(uiMessage(languageLabel("原命令会话", "Original command session"), "Original command session"),content);let stdout=0,stderr=0;
  const read=async()=>{const button=$("#command-read",content);button.disabled=true;try{
    const result=await rpc("runs.command",{project_id:app.state.project.id,run_id:runId,command_session_id:identity,stdout_offset:stdout,stderr_offset:stderr});
    $("#command-status",content).textContent=result.state==="unknown"?languageLabel("执行归属已丢失 · 停止未确认", "Execution ownership lost · stop unconfirmed"):result.process_stopped?`进程已停止 · 退出码 ${result.exit_code??languageLabel("未知", "Unknown")}${result.termination?" · "+result.termination:""}`:languageLabel("命令仍在运行", "Command still running");
    $("#command-environment",content).innerHTML=`<dt>${uiText("后端", "Backend")}</dt><dd>${escape(result.environment.backend)}</dd><dt>${uiText("工作目录", "Working directory")}</dt><dd>${escape(result.cwd)}</dd><dt>${uiText("环境修订", "Environment revision")}</dt><dd>${escape(result.environment.revision)}</dd>`;
    $("#command-capture",content).textContent=result.output_refs.some(value=>value.truncated===true)?languageLabel("部分输出未被保留；下载只包含已保存字节。", "Some output was not retained. The download contains the saved bytes."):result.state==="unknown"?languageLabel("已保存的原日志仍可读取；原始输出完整性未知。", "Saved logs are available. Output completeness is unknown."):languageLabel("下载不会重新执行命令；运行中的下载是当前保存内容的快照。", "Downloads use saved output. For a running command, the download is a snapshot.");
    $("#command-downloads",content).innerHTML=result.output_refs.filter(value=>value.available).map(value=>`<a class="btn btn-small" href="${escape(value.download_url)}" download>${uiText("下载", "Download")} ${escape(value.stream)} · ${value.saved_bytes} ${uiText("字节", "bytes")}</a>`).join("");
    $("#command-stdout",content).textContent+=result.stdout;$("#command-stderr",content).textContent+=result.stderr;
    stdout=result.stdout_next_offset;stderr=result.stderr_next_offset;
  }catch(error){notify(error.message,true);}finally{button.disabled=false;}};
  $("#command-read",content).onclick=read;await read();
}
export async function showCandidates(app,runId){
  const project_id=app.state.project.id;
  const content=element(`<div><label class="field">${uiText("候选来源","Candidate source")}<select id="candidate-source"><option value="patches" ${uiOption("补丁回执","Patch receipts")}>${languageLabel("补丁回执","Patch receipts")}</option><option value="outputs" ${uiOption("本次运行输出目录","Run output directory")}>${languageLabel("本次运行输出目录","Run output directory")}</option></select></label><div id="candidate-directory" class="inline-actions"></div><div id="candidate-list"></div><p id="candidate-notice" class="v2-muted"></p><div class="inline-actions"><button class="btn" id="candidate-refresh">${uiText("重新读取", "Reload")}</button><button class="btn" id="candidate-more" hidden>${uiText("下一页", "Next page")}</button></div></div>`);
  modal(uiMessage(languageLabel("文件候选与来源版本", "Candidate files and source versions"), "Candidate files and source versions"),content);let cursor=0,version=null,directory="",loading=false;
  const read=async(reset=false)=>{
    if(loading)return;loading=true;
    for(const selector of ["#candidate-source","#candidate-refresh","#candidate-more"])$(selector,content).disabled=true;
    for(const button of content.querySelectorAll("[data-directory]"))button.disabled=true;
    $("#candidate-notice",content).textContent=languageLabel("正在读取候选…", "Loading candidates…");
    if(reset){cursor=0;version=null;}
    try{
      const source=$("#candidate-source",content).value;
      const page=await rpc("artifacts.candidates",{project_id,run_id:runId,source,cursor,...(source==="outputs"?{directory,version}:{})});
      $("#candidate-list",content).innerHTML=page.items.map(item=>`<section class="v2-panel"><strong>${escape(item.name)}</strong><pre class="v2-pre">${escape(item.path)}</pre><p>${item.published===true?uiText("当前内容已有发布副本", "Published copy available"):item.published===false?uiText("此版本尚未发布", "Unpublished version"):uiText("发布状态待内容校验", "Verify contents to determine publication status")} · ${uiText("{0} 字节","{0} bytes",item.bytes)} · ${item.sha256?escape(item.sha256):uiText("尚未校验内容", "Contents unverified")}</p><p data-candidate-state="${escape(item.reference)}" class="v2-muted">${uiText("保留原观察；当前来源尚未复核。", "Original observation retained. The current source has not been verified.")}</p><button class="btn btn-small" data-candidate-check="${escape(item.reference)}">${uiText("复核当前文件版本", "Verify current file version")}</button></section>`).join("")||`<p class="quiet-state">${uiText("暂无候选文件", "No candidate files")}</p>`;
      $("#candidate-directory",content).innerHTML=source==="outputs"?`<span>${uiText("输出目录 /", "Output /")} ${escape(directory)}</span>${directory?`<button class="btn btn-small" data-directory="">${uiText("返回输出根目录", "Back to output root")}</button>`:""}${(page.directories||[]).map(path=>`<button class="btn btn-small" data-directory="${escape(path)}">${escape(path)}/</button>`).join("")}`:"";
      $("#candidate-notice",content).textContent=page.truncated?languageLabel("当前目录仅观察前 1000 项。请选择更具体的目录，或用命令核验其余文件。", "Showing the first 1,000 entries. Choose a subdirectory or use a command to check the remaining files."):languageLabel("文件需要明确发布后才会出现在工作产物中。", "Publish a file to add it to artifacts.");
      cursor=page.cursor;version=page.version||null;$("#candidate-more",content).hidden=cursor==null;
      for(const button of content.querySelectorAll("[data-directory]"))button.onclick=()=>{directory=button.dataset.directory;read(true);};
      for(const button of content.querySelectorAll("[data-candidate-check]"))button.onclick=async()=>{
        button.disabled=true;
        try{
          const result=await rpc("artifacts.candidate",{project_id,reference:button.dataset.candidateCheck,check_source:true});
          const labels={unchanged:languageLabel("内容与原可选版本一致。", "Contents match the candidate version."),changed:languageLabel("来源已经变化，请复核引用旧版本的结论。", "The source changed. Review conclusions based on the previous version."),missing:languageLabel("来源文件已不存在；原候选记录仍保留。", "The source file is gone. Its candidate record is retained."),first_verification:languageLabel("已完成首次内容校验，原观察只记录了文件元数据。", "First content check complete. The original observation recorded metadata only.")};
          const target=button.parentElement.querySelector("[data-candidate-state]");target.textContent=labels[result.source_state]||result.source_state;
          if(result.current?.sha256)target.textContent+=languageLabel(" 当前 SHA-256："," Current SHA-256: ")+result.current.sha256;
          if(result.current?.published!=null)target.textContent+=result.current.published?languageLabel(" · 当前内容已有发布副本。"," · Published copy available."):languageLabel(" · 当前内容尚未发布。"," · This content is unpublished.");
        }catch(error){notify(error.message,true);}finally{button.disabled=false;}
      }
    }catch(error){$("#candidate-notice",content).textContent=error.message;notify(error.message,true);}finally{
      loading=false;for(const selector of ["#candidate-source","#candidate-refresh","#candidate-more"])$(selector,content).disabled=false;
      for(const button of content.querySelectorAll("[data-directory]"))button.disabled=false;
    }
  };
  $("#candidate-source",content).onchange=()=>{directory="";read(true);};
  $("#candidate-refresh",content).onclick=()=>read(true);$("#candidate-more",content).onclick=()=>read();await read();
}
export function resumeParameters(runId,key,values){
  const params={run_id:runId,idempotency_key:key};
  const input=values.get("input"),limit=values.get("max_steps");
  if(input)params.input=input;
  if(limit)params.execution_limits={max_steps:Number(limit)};
  if(values.has("refresh_model"))params.refresh_model=true;
  return params;
}

function resumeRun(run,refresh){
  const form=element(`<form>
    <label class="field">${uiText("补充说明（可选）","Additional instructions (optional)")}<textarea name="input" rows="4" maxlength="1048576"></textarea></label>
    <label class="permission-toggle"><input type="checkbox" name="refresh_model" aria-describedby="resume-model-hint"><span>${uiText("使用最新模型设置","Use current model settings")}</span></label>
    <p id="resume-model-hint" class="form-hint">${uiText("如果已在 API Box 修改模型设置，勾选此项可将更改用于本次任务。","Select this to apply model settings you have changed in API Box.")}</p>
    <details class="advanced-panel"><summary>${uiText("高级选项","Advanced options")}</summary>
      <label class="field">${uiText("本次图执行步数上限","Graph step limit for this run")}<input name="max_steps" type="number" min="1" max="100000" step="1" ${uiAttr("placeholder","沿用最近有效值","Use last valid value")}></label>
      <p class="form-hint">${uiText("步数按 LangGraph super-step 计算。任务继续使用原有预算。","Steps are counted as LangGraph super-steps. The original task budget still applies.")}</p>
    </details><footer class="dialog-footer"><button type="submit" class="btn primary">${uiText("继续任务","Resume task")}</button></footer></form>`);
  const close=modal(uiMessage("继续任务","Resume task"),form),key=crypto.randomUUID();
  form.onsubmit=async event=>{
    event.preventDefault();const button=form.querySelector("button[type=submit]");button.disabled=true;
    try{
      await rpc("runs.resume",resumeParameters(run.id,key,new FormData(form)));
      close();await refresh();
    }catch(error){notify(error.message,true);}finally{button.disabled=false;}
  };
}
function confirmAction(app,action,refresh){
  const form=element(`<form><p>${uiText("请核对真实效果后保存证据。", "Verify the outcome before saving evidence.")}</p><p><code>${escape(action.id)}</code></p><div class="field"><label for="confirmation-outcome">${uiText("核对结论", "Review outcome")}</label><select id="confirmation-outcome"><option value="completed" ${uiOption("原动作已经完成，填入实际结果", "Action completed. Enter the observed result.")}>${languageLabel("原动作已经完成，填入实际结果", "Action completed. Enter the observed result.")}</option><option value="not_applied" ${uiOption("已确认原动作没有产生效果", "Confirmed that the action had no effect")}>${languageLabel("已确认原动作没有产生效果", "Confirmed that the action had no effect")}</option></select></div><div class="field"><label for="confirmation-evidence">${uiText("核对依据", "Evidence")}</label><textarea id="confirmation-evidence" rows="4" required maxlength="8192" ${uiAttr("placeholder", "说明核对的外部回执、原文件或其他可验证事实。", "Identify the external receipt, original file, or other evidence.")}></textarea></div><div class="field" id="confirmation-result-field"><label for="confirmation-result">${uiText("原动作实际结果（JSON 对象）", "Observed action result (JSON object)")}</label><textarea id="confirmation-result" rows="7" required ${uiAttr("placeholder", "按原工具的结果契约填写。", "Use the original tool’s result format.")}></textarea></div><p>${iconButton("check",uiMessage("保存核对证据", "Save review evidence"),{type:"submit",className:"primary"})}</p></form>`);
  const close=modal(uiMessage(languageLabel("核对原动作", "Review original action"), "Review original action"),form),key=crypto.randomUUID(),outcome=$("#confirmation-outcome",form),result=$("#confirmation-result",form);
  outcome.onchange=()=>{const completed=outcome.value==="completed";$("#confirmation-result-field",form).hidden=!completed;result.required=completed;};
  form.onsubmit=async event=>{event.preventDefault();const button=form.querySelector("button");button.disabled=true;try{await rpc("runs.confirm_action",{action_id:action.id,project_id:app.state.project.id,idempotency_key:key,evidence:$("#confirmation-evidence",form).value,outcome:outcome.value,result:outcome.value==="completed"?JSON.parse(result.value):null});close();notify(uiMessage(languageLabel("核对结果已保存在原回执中。请检查后继续原工作。", "Review saved to the original receipt. Check it before resuming."), "Review saved to the original receipt. Check it before resuming."));await refresh();}catch(error){notify(error.message,true);}finally{button.disabled=false;}};
}
export async function showAction(identity,selectedAttempt=null){let offset=0,attempt=selectedAttempt;const content=element(`<div><p class="v2-muted" id="action-version"></p><p class="v2-muted" id="action-integrity"></p><pre class="v2-pre" id="action-text"></pre><button class="btn" id="action-next">${uiText("读取下一页", "Load next page")}</button></div>`);modal(uiMessage(languageLabel("原动作回执", "Original action receipt"), "Original action receipt"),content);const read=async()=>{try{const params={action_id:identity,offset,limit:8192};if(attempt)params.attempt_id=attempt;const page=await rpc("runs.action",params);attempt=page.attempt_id||attempt;$("#action-version",content).textContent=attempt?languageLabel("模型尝试：","Model attempt: ")+attempt+languageLabel(" · 继续读取保持该版本"," · Further reads use this revision"):languageLabel("原动作结果", "Original action result");$("#action-integrity",content).textContent=integrityLabel(page.content_view?.integrity)+(page.offset_unit?languageLabel(" · 续读单位："," · Read unit: ")+page.offset_unit:"");$("#action-text",content).textContent=page.text||JSON.stringify(page.error,null,2)||languageLabel("原结果尚不可用", "Original result unavailable");$("#action-next",content).hidden=page.next_offset==null;offset=page.next_offset;}catch(error){notify(error.message,true);}};$("#action-next",content).onclick=read;await read();}
async function showAttempts(app,identity){let cursor=0;const content=element(`<div><div id="attempt-list"></div><button class="btn" id="attempt-more">${uiText("更早尝试", "Earlier attempts")}</button></div>`);modal(uiMessage(languageLabel("模型尝试历史", "Model attempt history"), "Model attempt history"),content);const read=async()=>{try{const page=await rpc("runs.attempts",{action_id:identity,project_id:app.state.project.id,cursor,limit:25});$("#attempt-list",content).innerHTML=page.items.map(item=>`<section class="v2-panel"><p>${dateMarkup(item.created_at)} · ${escape(item.attempt_id)}</p><p class="v2-muted">${escape(item.error?.safe_message||languageLabel("原调用失败", "Original call failed"))}</p><button class="btn" data-attempt="${escape(item.attempt_id)}">${uiText("读取原响应与错误", "View original response and error")}</button></section>`).join("")||`<p class="v2-muted">${uiText("没有更早的失败尝试。", "No earlier failed attempts.")}</p>`;for(const button of content.querySelectorAll("[data-attempt]"))button.onclick=()=>showAction(identity,button.dataset.attempt);cursor=page.cursor;$("#attempt-more",content).hidden=cursor==null;}catch(error){notify(error.message,true);}};$("#attempt-more",content).onclick=read;await read();}
function newRun(app){const s=app.state, key=crypto.randomUUID(),name="work-"+key.slice(0,8);const form=element(`<form><div class="field"><label for="run-agent">${uiText("Agent 能力", "Agent capabilities")}</label><select id="run-agent">${s.agents.filter(row=>row.definition.enabled).map(row=>`<option value="${escape(row.definition.id)}">${escape(row.definition.name)}</option>`).join("")}</select></div><div class="field"><label for="run-instance">${uiText("继续已有实例（可选）", "Resume an existing instance (optional)")}</label><select id="run-instance"><option value="" ${uiOption("创建新的独立实例", "Create a separate instance")}>${languageLabel("创建新的独立实例", "Create a separate instance")}</option>${s.instances.filter(value=>value.role==="main").map(value=>`<option value="${escape(value.id)}">${escape(value.name)}</option>`).join("")}</select></div><div class="field"><label for="run-goal">${uiText("工作目标与交付要求", "Objective and deliverables")}</label><textarea id="run-goal" rows="7" required maxlength="1048576" ${uiAttr("placeholder", "说明目标、输入来源和可验证的交付。", "Describe the goal, input sources, and expected deliverables.")}></textarea></div><p>${iconButton("send",uiMessage("提交明确工作", "Submit task"),{type:"submit",className:"primary"})}</p></form>`);const close=modal(uiMessage(languageLabel("新工作", "New task"), "New task"),form);form.onsubmit=async event=>{event.preventDefault();const button=form.querySelector("button");button.disabled=true;try{let instance=$("#run-instance",form).value;if(!instance)instance=(await rpc("instances.create",{session_id:s.session.id,agent_id:$("#run-agent",form).value,name})).id;const run=await rpc("runs.submit",{spec:{instance_id:instance,input:$("#run-goal",form).value,idempotency_key:key}});close();await app.reloadInstances();await renderRuns(app,$("#page"));await showRun(app,run.id);}catch(error){notify(error.message,true);}finally{button.disabled=false;}};}
