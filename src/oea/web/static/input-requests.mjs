import { uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import {escape,icon} from "./ui.mjs";
import {content} from "./presentation.mjs";

import {artifactDownload} from "./artifacts.mjs";
import {markdown} from "./markdown.mjs";

export function handoffContent(output,projectId){
  if(typeof output==="string")return `<div class="markdown">${markdown(output)}</div>`;
  if(!output||typeof output!=="object"||Array.isArray(output))return content(output);
  if(Array.isArray(output.outputs)&&Object.keys(output).length===1){
    return output.outputs.length?output.outputs.map((member,index)=>
      `<article><h4>${uiText("第 {0} 项","Item {0}",index+1)}</h4>${handoffContent(member,projectId)}</article>`).join(""):content([]);
  }
  if(!Object.hasOwn(output,"run_id")||!Object.hasOwn(output,"state")||
    !(Object.hasOwn(output,"text")||Object.hasOwn(output,"error")||Object.hasOwn(output,"instance_id")))return content(output);
  const {run_id,instance_id,state,text,data,artifacts,error,...extra}=output;
  const files=(artifacts||[]).map(file=>file?.id&&file?.name?
    `<li><a href="${escape(artifactDownload(file.id,projectId))}" download>${escape(file.name)}</a></li>`:`<li>${content(file)}</li>`);
  const hasData=data!=null&&(typeof data!=="object"||Object.keys(data).length>0);
  const body=[text?`<div class="markdown">${markdown(text)}</div>`:"",hasData?content(data):"",
    files.length?`<ul>${files.join("")}</ul>`:"",error?content(error):"",Object.keys(extra).length?content(extra):""].join("");
  return body||content(({completed:languageLabel("已完成，未提供交接内容", "Completed without a handoff"),failed:languageLabel("执行失败", "Failed"),cancelled:languageLabel("已取消", "Cancelled"),skipped:languageLabel("未执行", "Not started")})[state]||state);
}

export function humanRequests(state){
  return (state.inputRequests||[]).filter(request=>request.mode==="human");
}

export async function loadInputRequests(app){
  const state=app.state,project=state.project?.id;
  const revision=state.inputRevision=(state.inputRevision||0)+1;
  if(!project){state.inputRequests=[];return;}
  const items=[];
  let cursor=0;
  do{
    const page=await app.rpc("inputs.list",{project_id:project,mode:"human",cursor,limit:100});
    if(state.project?.id!==project||state.inputRevision!==revision)return;
    items.push(...page.items);cursor=page.cursor;
  }while(cursor!=null);
  // A list response may have been read before a concurrent mark-read committed.
  const seen=new Set((state.inputRequests||[]).filter(row=>row.unread===false).map(row=>row.id));
  for(const item of items)if(seen.has(item.id))item.unread=false;
  state.inputRequests=items;
  const pending=new Set(items.map(item=>item.id));
  for(const id of state.inputDrafts?.keys()||[])if(!pending.has(id))state.inputDrafts.delete(id);
}

export async function markVisibleRequest(app,root){
  const request=app.state.inputRequests?.find(item=>item.id===root?.dataset.request);
  if(!request?.unread||!root.isConnected||root.dataset.displayed!==request.id||
    root.dataset.marking===request.id||document.visibilityState!=="visible"||document.querySelector(".v2-dialog-backdrop,.modal-backdrop"))return;
  const project_id=app.state.project?.id;
  root.dataset.marking=request.id;
  try{
    await app.rpc("inputs.mark_read",{request_id:request.id,project_id});
    if(app.state.project?.id!==project_id)return;
    const current=app.state.inputRequests.find(item=>item.id===request.id);
    if(current?.unread){current.unread=false;app.refreshFrame();}
  }finally{if(root.dataset.marking===request.id)delete root.dataset.marking;}
}

export async function renderInputPanel(app,root,request){
  const state=app.state,project_id=state.project?.id;
  if(!request){root.replaceChildren();delete root.dataset.request;return;}
  if(root.dataset.request===request.id)return markVisibleRequest(app,root);
  root.dataset.request=request.id;
  const detail=await app.rpc("inputs.get",{project_id,request_id:request.id}).catch(error=>{delete root.dataset.request;throw error;});
  if(root.dataset.request!==request.id||state.project?.id!==project_id||!root.isConnected)return;
  state.inputDrafts??=new Map();
  const draft=state.inputDrafts.get(request.id)||{text:"",key:crypto.randomUUID()};
  state.inputDrafts.set(request.id,draft);
  root.innerHTML=`<form class="human-input-panel"><header>${icon("mail")}<strong>${uiText("等待你回复", "Awaiting your reply")}</strong></header>${request.workflow_run_id?`<p class="input-source">${escape([request.workflow_name,request.node_title].filter(Boolean).join(" · "))}</p>`:""}${detail.handoff?.length?`<section><h3>${uiText("上一步的交接", "Previous step handoff")}</h3>${detail.handoff.map(item=>`<article><h4>${escape(item.title||item.node_id)}</h4>${handoffContent(item.result.output,project_id)}</article>`).join("")}</section>`:""}<label><span>${escape(detail.prompt||request.prompt)}</span><textarea rows="3" required ${uiAttr("placeholder", "输入你的回复…", "Write your reply…")}>${escape(draft.text)}</textarea></label><footer><button class="btn primary" type="submit">${uiText("回复并继续", "Reply and continue")} ${icon("arrow")}</button></footer></form>`;
  const form=root.querySelector("form"),editor=form.querySelector("textarea"),button=form.querySelector("button");
  editor.oninput=()=>{draft.text=editor.value;draft.key=crypto.randomUUID();};
  form.onsubmit=async event=>{
    event.preventDefault();if(!editor.value.trim()||button.disabled)return;
    button.disabled=true;editor.readOnly=true;
    try{
      await app.rpc("inputs.reply",{request_id:request.id,project_id,input:editor.value,idempotency_key:draft.key});
      state.inputDrafts.delete(request.id);
      await app.refreshInputs();
    }catch(error){app.inputError(error);}finally{button.disabled=false;editor.readOnly=false;}
  };
  root.dataset.displayed=request.id;
  await markVisibleRequest(app,root);
}
