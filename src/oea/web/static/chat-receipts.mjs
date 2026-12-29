import { message, uiText, label } from "./preferences.mjs";
import { escape } from "./ui.mjs";
import { conversationLabel } from "./chat-targets.mjs";

const states=new Map([
  ["WAKE_EXTERNAL",["wake_external","已送达收件箱（由原窗口控制）","Delivered to inbox (original window in control)"]],
  ["WAKE_PENDING",["wake_pending","等待对话空闲","Waiting for the conversation to become idle"]],
  ["WAKE_UNCONFIRMED",["wake_unconfirmed","唤醒未确认","Wake unconfirmed"]],
]);

// A recipient can have a delivery and a separate conversation state.
export function conversationCounts(issues=[]){
  const counts={issues:0};
  for(const issue of issues){
    const field=states.get(issue.reason)?.[0]||"issues";
    counts[field]=(counts[field]||0)+1;
  }
  return counts;
}

export function conversationStatus(reason){
  const state=states.get(reason);
  return state?uiText(state[1],state[2]):"";
}

export function conversationStatuses(counts){
  const parts=[];
  for(const [field,zh,en] of states.values()){
    if(counts[field]>0)parts.push(uiText(zh+" × {0}",en+" × {0}",counts[field]));
  }
  return parts;
}

export function sharedReceipt(row){
  const parts=[uiText("已保存","Saved")];
  if(row.queued_offline)parts.push(uiText("离线待送达 {0}","Queued offline {0}",row.queued_offline));
  if(row.delivered)parts.push(uiText("已送达 {0} · 已读 {1}","Delivered {0} · Read {1}",row.delivered,row.read));
  const accepted=row.deliveries?.filter(item=>item.work_accepted||item.run_id).length;
  if(accepted)parts.push(uiText("关联任务 {0}","Linked runs {0}",accepted));
  const counts=Array.isArray(row.issues)?conversationCounts(row.issues):row;
  parts.push(...conversationStatuses({...row,...counts}));
  if(counts.issues)parts.push(`<strong>${uiText("送达异常 {0}","Receipt issues {0}",counts.issues)}</strong>`);
  const summary=`<small>${parts.join(" · ")}</small>`;
  const details=receiptRows(row);
  return details?`<details><summary>${summary}</summary>${details}</details>`:summary;
}

const workStates=new Map([
  ["accepted",["工作已接受","Work accepted"]],["running",["运行中","Running"]],
  ["waiting",["等待中","Waiting"]],["completed",["已完成","Completed"]],
  ["failed",["执行失败","Execution failed"]],["cancelled",["已取消","Cancelled"]],
  ["needs_review",["待核对","Needs review"]],
]);
const reasons=new Map([
  ["NOT_DELIVERED",["未送达","Undelivered"]],["WORK_NOT_ACCEPTED",["工作未接受","Work not accepted"]],
  ["SESSION_REQUIRED",["请选择会话","Choose a session"]],["RECIPIENT_AMBIGUOUS",["请选择对话","Choose a conversation"]],
  ["REFERENCE_UNAVAILABLE",["引用不可用","Reference unavailable"]],
]);

export function receiptRows(receipt){
  const people=new Map();
  for(const item of receipt.deliveries||[]){
    if(item.kind==="user")continue;
    const name=conversationLabel(item.instance_name||item.name||label("群成员","Group member"));
    const key=item.instance_id||item.member_id;
    people.set(key,{item,name:item.registration_no?name+" #"+item.registration_no:name,issues:[]});
  }
  for(const issue of Array.isArray(receipt.issues)?receipt.issues:[]){
    const recipient=["mentions","agent_mentions","external_mentions"].includes(issue.field);
    const key=recipient?issue.target:issue.field;
    if(!people.has(key))people.set(key,{name:recipient?conversationLabel(key):label("引用","Reference"),issues:[]});
    people.get(key).issues.push(issue);
  }
  const rows=[];
  for(const {name,item,issues} of people.values()){
    const parts=[];
    if(item){
      if(item.status==="queued_offline")parts.push(uiText("离线待送达","Queued offline"));
      else if(item.read_at!=null)parts.push(uiText("已读","Read"));
      else if(!issues.some(i=>i.reason==="WAKE_EXTERNAL"))parts.push(uiText("已送达","Delivered"));
      if(receipt.notify_only)parts.push(uiText("仅通知","Notify only"));
      if(item.work_accepted||item.run_id)parts.push(uiText(...workStates.get("accepted")));
      if(item.run_state&&item.run_state!=="accepted"&&workStates.has(item.run_state))parts.push(uiText(...workStates.get(item.run_state)));
      if(item.run_error_code)parts.push(escape(item.run_error_code));
    }
    for(const issue of issues){
      parts.push(conversationStatus(issue.reason)||(reasons.has(issue.reason)?uiText(...reasons.get(issue.reason)):escape(issue.reason)));
      if(issue.code)parts.push(escape(issue.code));
    }
    rows.push(`<dt>${escape(name)}</dt><dd>${parts.join(" · ")}</dd>`);
  }
  return rows.length?`<dl class="v2-kv">${rows.join("")}</dl>`:"";
}

export function receiptNotice(counts){
  const zh=[],en=[];
  for(const [field,chinese,english] of states.values()){
    if(counts[field]>0){zh.push(chinese);en.push(english);}
  }
  return zh.length?message(zh.join(" · "),en.join(" · ")):null;
}
