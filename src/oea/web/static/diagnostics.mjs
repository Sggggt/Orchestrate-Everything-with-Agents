import { uiOption, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import {escape,icon} from "./ui.mjs";

const number=value=>value==null?languageLabel("未知", "Unknown"):Number(value).toLocaleString(globalThis.document?.documentElement?.lang||"zh-CN");
const tokens=value=>`${number(value?.input_tokens)} / ${number(value?.output_tokens)}`;
export function usageRows(budget){
  const attempts=budget.attempts,provider=budget.provider_reported,usage=budget.usage;
  const scopes={run_direct:languageLabel("本次运行自身", "This run"),root_work:languageLabel("根工作及子工作", "Root task and subtasks"),shared_budget:languageLabel("共享预算总账", "Shared budget ledger")};
  const reserves=budget.reserves;
  const reserveRows=reserves?`<dt ${uiOption("预算阶段", "Budget phase")}>${languageLabel("预算阶段", "Budget phase")}</dt><dd>${budget.phase==="finalizing"?uiText("收尾", "Finalization"):uiText("执行", "Execution")}</dd><dt ${uiOption("原预算内剩余预留", "Remaining reservation")}>${languageLabel("原预算内剩余预留", "Remaining reservation")}</dt><dd>${uiText("收尾", "Finalization")} ${number(reserves.finalization.output_tokens)}${uiText(" / 恢复 "," / recovery ")}${number(reserves.recovery.output_tokens)} token${reserves.finalization.cost_micros==null?"":` · ${escape(reserves.currency)}${uiText(" 收尾 "," finalization ")}${number(reserves.finalization.cost_micros/1e6)}${uiText(" / 恢复 "," / recovery ")}${number(reserves.recovery.cost_micros/1e6)}`}</dd><dt ${uiOption("剩余费用额度", "Remaining spending allowance")}>${languageLabel("剩余费用额度", "Remaining spending allowance")}</dt><dd>${budget.policy?.max_cost==null?uiText("未设费用上限", "No spending limit"):`${escape(reserves.currency)} ${budget.remaining?.cost_micros==null?languageLabel("未知", "Unknown"):number(budget.remaining.cost_micros/1e6)}`}</dd>`:"";
  const amounts=Object.entries(budget.cost?.currencies||{}).map(([currency,cost])=>`${escape(currency)}${uiText(" · 已结算 "," · settled ")}${(cost.settled_micros/1e6).toLocaleString(globalThis.document?.documentElement?.lang||"zh-CN",{maximumFractionDigits:6})}${uiText(" · 估算 "," · estimated ")}${(cost.estimated_micros/1e6).toLocaleString(globalThis.document?.documentElement?.lang||"zh-CN",{maximumFractionDigits:6})}${uiText(" · 在途 "," · reserved ")}${(cost.reserved_micros/1e6).toLocaleString(globalThis.document?.documentElement?.lang||"zh-CN",{maximumFractionDigits:6})}${uiText(" · 待核对 "," · pending review ")}${(cost.pending_micros/1e6).toLocaleString(globalThis.document?.documentElement?.lang||"zh-CN",{maximumFractionDigits:6})}${uiText(" · 价格修订 "," · price revision ")}${escape(cost.price_revisions.join(", "))}`);
  return `<dt ${uiOption("统计范围", "Scope")}>${languageLabel("统计范围", "Scope")}</dt><dd>${scopes[budget.scope]||escape(budget.scope||languageLabel("共享预算总账", "Shared budget ledger"))}${budget.as_of?" · "+new Date(budget.as_of).toLocaleTimeString(globalThis.document?.documentElement?.lang||"zh-CN"):""}</dd><dt ${uiOption("调用尝试", "Call attempts")}>${languageLabel("调用尝试", "Call attempts")}</dt><dd>${number(usage.model_calls)}</dd><dt ${uiOption("Token 预算 输入 / 输出", "Token budget in / out")}>${languageLabel("Token 预算 输入 / 输出", "Token budget in / out")}</dt><dd>${number(usage.accounted_uncached_tokens)} / ${number(usage.output_tokens)}</dd><dt ${uiOption("供应商报告 总输入 / 输出", "Provider total in / out")}>${languageLabel("供应商报告 总输入 / 输出", "Provider total in / out")}</dt><dd>${tokens(provider)}</dd><dt ${uiOption("非缓存 / 缓存读 / 缓存写", "Uncached / cache reads / cache writes")}>${languageLabel("非缓存 / 缓存读 / 缓存写", "Uncached / cache reads / cache writes")}</dt><dd>${number(usage.input_uncached)} / ${number(usage.cache_read)} / ${number(usage.cache_write)} token</dd><dt ${uiOption("推理 token（包含在输出内）", "Reasoning tokens (included in output)")}>${languageLabel("推理 token（包含在输出内）", "Reasoning tokens (included in output)")}</dt><dd>${number(usage.reasoning)}</dd><dt ${uiOption("费用", "Cost")}>${languageLabel("费用", "Cost")}</dt><dd>${amounts.join("<br>")||languageLabel("未知，未配置价格", "Unknown (pricing unavailable)")}${budget.cost?.unknown_calls?" · "+number(budget.cost.unknown_calls)+languageLabel(" 次费用未知"," calls with unknown cost"):""}</dd>${reserveRows}<dt ${uiOption("估算 输入 / 输出", "Estimated in / out")}>${languageLabel("估算 输入 / 输出", "Estimated in / out")}</dt><dd>${tokens(budget.estimated)}</dd><dt ${uiOption("在途预留 输入 / 输出", "Reserved in / out")}>${languageLabel("在途预留 输入 / 输出", "Reserved in / out")}</dt><dd>${tokens(budget.reserved)}</dd><dt ${uiOption("待核对 输入 / 输出", "Pending review in / out")}>${languageLabel("待核对 输入 / 输出", "Pending review in / out")}</dt><dd>${tokens(budget.needs_review)}</dd>${attempts?`<dt ${uiOption("尝试事实", "Attempt details")}>${languageLabel("尝试事实", "Attempt details")}</dt><dd>${uiText("发送前拒绝 ","Rejected before dispatch ")}${attempts.rejected_before_send}${uiText(" · 收到响应 "," · responses ")}${attempts.responses_received}${uiText(" · 生成完成 "," · completed ")}${attempts.generation_completed}${uiText(" · 失败 "," · failed ")}${attempts.failed}${attempts.historical_unknown?` · ${attempts.historical_unknown} 次历史事实未知`:""}</dd>`:""}`;
}
export function projectionRows(input){
  const value=input?.projection;if(!value)return "";
  const comparison=input.comparison;
  return `<dt ${uiOption("当前工作输入估算", "Estimated work input")}>${languageLabel("当前工作输入估算", "Estimated work input")}</dt><dd>${number(value.input_tokens)} / ${number(value.budget_tokens)} token</dd><dt>${uiText("工具 Schema 估算","Estimated tool schema size")}</dt><dd>${number(value.components?.tool_schemas)}${uiText(" token · 已加载 "," tokens · loaded ")}${number(value.tools?.loaded)} / ${number(value.tools?.deferred)}</dd><dt ${uiOption("投影缩减", "Context reduction")}>${languageLabel("投影缩减", "Context reduction")}</dt><dd>${number(value.input_tokens_before)} → ${number(value.input_tokens)} token</dd>${comparison?`<dt ${uiOption("本次供应商输入 / 预测偏差", "Provider input / prediction error")}>${languageLabel("本次供应商输入 / 预测偏差", "Provider input / prediction error")}</dt><dd>${number(comparison.provider_input_tokens)} / ${number(comparison.difference_tokens)} token</dd>`:""}`;
}
export function cancellationHTML(run){
  if(!run.cancel_requested_at)return "";
  return `<p class="run-wait">${run.stop_confirmed?uiText("已确认执行停止", "Execution stopped"):run.in_flight?uiText("已请求取消 · 执行仍在进行，等待停止确认", "Cancellation requested · still running"):uiText("已请求取消 · 尚未确认执行停止", "Cancellation requested · stop unconfirmed")}</p>`;
}
function environmentIssue(issue){
  const text=issue.safe_message||issue.diagnostic?.what||"";
  if(/0x80070003/i.test(text))return uiText(
    "Windows 无法找到沙箱所需路径。请检查项目目录、排除目录及其父目录所在的磁盘是否可访问。",
    "Windows could not find a sandbox path. Check the project, excluded folders and parent volumes.");
  switch(issue.code){
    case "WRITE_DIRECTORY_UNAVAILABLE":return uiText("找不到写入目录。请创建目录或更新工作环境中的路径。","Create the missing write folder or update its path in workspace settings.");
    case "SANDBOX_VERSION_MISMATCH":return uiText("沙箱组件版本与宿主不匹配。请安装同版本的平台包。","Install the platform package with a native sandbox matching the Host version.");
    case "SANDBOX_UNAVAILABLE":
    case "SANDBOX_EXECUTION_FAILED":return uiText("无法启动原生沙箱。请检查本机沙箱支持与已安装的组件。","The native sandbox could not start. Check local sandbox support and the installed component.");
    case "REFERENCE_UNAVAILABLE":return uiText("找不到引用目录。请更新工作环境中的路径。","A reference folder is missing. Update its path in workspace settings.");
    case "PERMISSION_DENIED":
      if(/Source is outside this project|Filesystem paths are not context references/.test(text))return uiText(
        "请使用此项目已分配的资料引用。读取磁盘路径需使用获准的本地工具。",
        "Use a context reference assigned to this project. Read filesystem paths with an authorized local tool.");
  }
  return "";
}

export function environmentBadges(workspace){
  const {native_component:native,paths}=workspace;
  const health=workspace.state!=="resolved"?uiText("环境需检查","Check environment"):
    native?.backend?.execution_verified?uiText("沙箱已验证","Sandbox verified"):
    native?.backend?.supported?uiText("支持原生沙箱","Native sandbox supported"):
    native?uiText("沙箱未验证","Sandbox unverified"):uiText("目录已解析","Directories resolved");
  const roots=paths?new Set([paths.project_dir,...paths.reference_dirs,...paths.readable_roots,...paths.writable_project_dirs,...paths.writable_directories].filter(Boolean)):null;
  return `<span>${health}</span>${roots?`<span>${uiText("配置目录 {0}","Configured folders {0}",roots.size)}</span>`:""}`;
}

export function configurationCheck(check) {
  const workspace=check.workspace_check;
  return `<section class="configuration-report">
    <div class="environment-status">${environmentBadges(workspace)}
      <span>${check.model.state==="configured"?uiText("模型已配置","Model configured"):uiText("模型待配置","Model setup required")}</span>
    </div>
    <p class="v2-muted">${uiText("检查已保存的设置，不发起模型请求或执行命令。","Checks saved settings without calling the model or running commands.")}</p>
    ${workspace.issues.map(issue=>`<p class="v2-error">${environmentIssue(issue)||escape(issue.safe_message||issue.code)} ${escape(issue.path||"")}</p>`).join("")}
    ${check.tools.unavailable.some(item=>item.endsWith(":host_grant"))?`<p class="v2-error">${uiText("当前宿主未授权执行命令或外部程序，请在电脑端核对启动设置。","The Host has not granted command or program execution. Check startup settings on the computer.")}</p>`:""}
    <dl class="v2-kv">
      <dt>${uiText("工具配置","Tool settings")}</dt>
      <dd>${check.tools.unavailable.length?uiText("{0} 项不可用，详见下方能力列表","{0} unavailable. See the capabilities list below.",check.tools.unavailable.length):uiText("配置可用","Configuration ready")}</dd>
      <dt>${uiText("程序查找","Executable lookup")}</dt>
      <dd>${check.executables.length?check.executables.map(item=>`${escape(item.program||item.kind)} · ${item.available?uiText("已找到","Found"):uiText("未找到","Not found")}`).join(" / "):uiText("未配置外部程序","No external program configured")}</dd>
    </dl>
    <details><summary>${uiText("查看能力与目录","View capabilities and directories")}</summary>
    <pre class="v2-pre">${escape(JSON.stringify({tools:check.tools,workspace,executables:check.executables},null,2))}</pre></details>
  </section>`;
}

export function diagnosisHTML(error){
  if(!error)return "";
  const value=error.diagnostic;
  const advice=environmentIssue(error);
  if(advice)return `<div class="run-diagnostic"><p>${advice}</p><details><summary>${uiText("查看原因","Show details")}</summary>
    <pre>${escape([error.code,error.safe_message,value?.cause].filter(Boolean).join("\n"))}</pre></details>
    ${value?.evidence_ref?.action_id?`<button class="btn" data-evidence-action="${escape(value.evidence_ref.action_id)}" data-evidence-attempt="${escape(value.evidence_ref.attempt_id||"")}">${uiText("读取原回执","Read original receipt")}</button>`:""}</div>`;
  if(!value)return `<p class="v2-error">${escape(error.safe_message)}</p>`;
  const origin=({local:languageLabel("本地", "Local"),transport:languageLabel("链路", "Transport"),provider:languageLabel("供应商", "Provider"),unknown:languageLabel("来源未知", "Unknown source")})[value.origin]||value.origin;
  const sent=value.send_started==null?languageLabel("发送状态未知", "Dispatch status unknown"):value.send_started?languageLabel("已进入发送", "Dispatch started"):languageLabel("发送前停止", "Stopped before dispatch");
  const integrity=({complete:languageLabel("已收到内容完整", "Received content complete"),partial:languageLabel("仅保留部分内容", "Partially retained"),truncated:languageLabel("原始内容受捕获上限影响", "Capture limit reached"),incomplete:languageLabel("生成未完整结束", "Generation incomplete"),unknown:languageLabel("完整性未知", "Completeness unknown")})[value.integrity]||value.integrity;
  const reference=value.evidence_ref;
  const fields=(value.field_errors||[]).map(item=>`<li>${escape(item.path.join("."))}: ${escape(item.message)}</li>`).join("");
  return `<div class="run-diagnostic"><p>${escape(value.what)}</p>${value.cause!==value.what?`<p>${escape(value.cause)}</p>`:""}${fields?`<ul>${fields}</ul>`:""}<small>${escape(origin)} · ${sent}${value.response_received===true?uiText(" · 已收到响应"," · response received"):""} · ${escape(integrity)}</small>${value.continuation==="inspect_then_resume"?`<p>${uiText("核对原回执和原因后，可显式继续原工作。", "Review the receipt and cause before resuming work.")}</p>`:""}${reference?.action_id?`<button class="icon-btn" data-evidence-action="${escape(reference.action_id)}" data-evidence-attempt="${escape(reference.attempt_id||"")}" ${uiAttr("title", "读取原回执", "Read original receipt")} ${uiAttr("aria-label", "读取原回执", "Read original receipt")}>${icon("file")}</button>`:""}</div>`;
}
export function integrityLabel(value){return ({incomplete:languageLabel("生成未完整结束", "Generation incomplete"),partial:languageLabel("部分内容已保留", "Partial content retained"),truncated:languageLabel("原始内容已截断", "Original content truncated")})[value]||"";}
