import { message, uiText } from "./preferences.mjs";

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
  return [...parts,...conversationStatuses(row)].join(" · ");
}

export function receiptNotice(counts){
  const zh=[],en=[];
  for(const [field,chinese,english] of states.values()){
    if(counts[field]>0){zh.push(chinese);en.push(english);}
  }
  return zh.length?message(zh.join(" · "),en.join(" · ")):null;
}
