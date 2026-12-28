import { label as languageLabel, uiText, uiAttr, LocalizedMessage, setMessage, controls } from "./preferences.mjs";
import { animate, reducedMotion, MODAL_IN_EASE, EXIT_EASE } from "./motion.mjs";
export const controlProtocol="9.0";
export const $=(selector,root=document)=>root.querySelector(selector);
export const escape=(value="")=>String(value??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[c]);
const paths = {
  desktop: "M3 3h18v13H3z M12 16v5 M7 21h10",
  phone: "M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Z M11 18h2",
  more: "M4 12h1 M11.5 12h1 M19 12h1",
  layers: "m12 3 9 5-9 5-9-5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  cube: "m12 2 9 5v10l-9 5-9-5V7z M3 7l9 5 9-5 M12 12v10 M7 4.8l9 5",
  chip: "M6 6h12v12H6z M9 2v4 M15 2v4 M9 18v4 M15 18v4 M2 9h4 M2 15h4 M18 9h4 M18 15h4 M10 10h4v4h-4z",
  edit: "m15 4 5 5 M4 20l4-1 13-13-4-4L4 15z",
  power: "M12 2v10 M7 5a8 8 0 1 0 10 0",
  plug: "M8 2v5 M16 2v5 M6 7h12v4a6 6 0 0 1-6 6v5 M12 17a6 6 0 0 1-6-6",
  book: "M4 3h7a3 3 0 0 1 3 3v15a4 4 0 0 0-4-2H4z M14 6a3 3 0 0 1 3-3h4v16h-3a4 4 0 0 0-4 2",
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  agents:
    "M8 8a4 4 0 1 0 8 0a4 4 0 0 0-8 0 M4 21v-2a8 8 0 0 1 16 0v2 M3 8H1 M23 8h-2",
  settings:
    "M10 2h4l.5 3 2 1.2 2.8-1 2 3.4-2.3 2v2.8l2.3 2-2 3.4-2.8-1-2 1.2-.5 3h-4l-.5-3-2-1.2-2.8 1-2-3.4 2.3-2v-2.8l-2.3-2 2-3.4 2.8 1 2-1.2Z M12 8a4 4 0 1 0 0 8a4 4 0 0 0 0-8",
  chat: "M21 11a8 8 0 0 1-8 8H6l-4 3V11a8 8 0 0 1 8-8h3a8 8 0 0 1 8 8 M7 9h9 M7 13h6",
  arrow: "M5 12h14 M14 7l5 5-5 5",
  plus: "M12 5v14 M5 12h14",
  trash: "M3 6h18 M9 6V3h6v3 M5 6l1 15h12l1-15 M10 10v7 M14 10v7",
  flow: "M4 3h6v6H4z M14 15h6v6h-6z M7 9v9h7 M10 6h7v9",
  mail: "M3 5h18v14H3z M3 5l9 8 9-8",
  send: "M22 2L9 15 M22 2l-7 20-6-7-7-6z",
  terminal: "M5 6l6 6-6 6 M13 18h7",
  shield: "M12 2l8 4v6c0 5-8 10-8 10S4 17 4 12V6z M8 12l3 3 5-6",
  branch:
    "M6 3v12a4 4 0 0 0 4 4h8 M6 3a2 2 0 1 0 0 4a2 2 0 0 0 0-4 M18 5v6a4 4 0 0 1-4 4H6 M18 3a2 2 0 1 0 0 4a2 2 0 0 0 0-4",
  clip: "M8 14l7-7a3 3 0 0 1 4 4l-9 9a5 5 0 0 1-7-7l10-10",
  file: "M5 2h9l5 5v15H5z M14 2v6h5 M8 13h8 M8 17h6",
  close: "M6 6l12 12 M6 18L18 6",
  refresh:
    "M20 7v5h-5 M4 17v-5h5 M5 7a8 8 0 0 1 14-2l1 7 M4 12l1 7a8 8 0 0 0 14-2",
  clock: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18 M12 7v6l4 2",
  check: "M5 12l4 4L19 6",
  external: "M14 3h7v7 M21 3L10 14 M10 3H3v18h18v-7",
  search: "M11 3a8 8 0 1 0 0 16a8 8 0 0 0 0-16 M17 17l4 4",
  menu: "M4 6h16 M4 12h16 M4 18h16",
  chevron: "M9 5l7 7-7 7",
  spark: "m12 3 2.5 6.5L21 12l-6.5 2.5L12 21l-2.5-6.5L3 12l6.5-2.5Z",
  activity: "M2 12h4l3-8 6 16 3-8h4",
  list: "M9 6h12 M9 12h12 M9 18h12 M3 6h1 M3 12h1 M3 18h1",
  board: "M3 4h5v16H3z M10 4h5v11h-5z M17 4h5v14h-5z",
  panel: "M3 4h18v16H3z M15 4v16",
  upload: "M12 16V3 m-5 5 5-5 5 5 M4 16v5h16v-5",
  reply: "M9 5l-6 6 6 6 M3 11h11a7 7 0 0 1 7 7",
  download: "M12 3v12 m-5-5 5 5 5-5 M4 16v5h16v-5",
  folder: "M3 7V4h6l3 3h9v13H3z",
  code: "m8 6-6 6 6 6 M16 6l6 6-6 6 M14 3l-4 18",
  copy: "M8 8h12v13H8z M16 8V3H3v13h5",
  info: "M12 3a9 9 0 1 0 0 18a9 9 0 0 0 0-18 M12 11v6 M12 7v1",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12 M12 9a3 3 0 1 0 0 6a3 3 0 0 0 0-6",
  lock: "M5 10h14v11H5z M8 10V6a4 4 0 0 1 8 0v4 M12 14v3",
  unlink: "M9 15l6-6 M4 4l16 16 M8 5l2-2a4 4 0 0 1 6 6l-1 1 M9 14l-1 1a4 4 0 0 0 6 6l2-2",
  archive: "M3 3h18v5H3z M5 8v13h14V8 M9 12h6",
  sliders: "M4 3v18 M12 3v18 M20 3v18 M1 8h6 M9 16h6 M17 7h6",
  globe: "M12 2a10 10 0 1 0 0 20a10 10 0 1 0 0-20 M2 12h20 M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10",
  key: "M21 2l-2 2m-7.6 7.6a5.5 5.5 0 1 1-7.8 7.8 5.5 5.5 0 0 1 7.8-7.8zm0 0L15.5 7.5m0 0 3 3L22 7l-3-3m-3.5 3.5L19 4",
  folderOpen: "M2 7V5a2 2 0 0 1 2-2h5l2 2h9a2 2 0 0 1 2 2v2 M2 9h20l-2 10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2L2 9z",
  link: "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71 M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71",
};
export const icon=name=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]||paths.agents}"/></svg>`;
export function iconButton(name,label,{className="",type="button",...attributes}={}){
  const attrs=Object.entries(attributes).filter(([,value])=>value!==false&&value!=null).map(([key,value])=>`${key}="${escape(value===true?"":value)}"`).join(" ");
  return `<button type="${escape(type)}" class="icon-btn ${escape(className)}" ${messageAttributes(label)} ${attrs}>${icon(name)}</button>`;
}
const messageAttributes=value=>value instanceof LocalizedMessage ? `${uiAttr("title",value.zh,value.en)} ${uiAttr("aria-label",value.zh,value.en)}` : `title="${escape(value)}" aria-label="${escape(value)}"`;
export const signal=(state,label)=>`<span class="status-signal ${escape(state)}" role="img" ${messageAttributes(label)}><i aria-hidden="true"></i></span>`;
export const hint=label=>`<span class="hint-icon" title="${escape(label)}" role="img" aria-label="${escape(label)}">${icon("info")}</span>`;
export const stateLabel={accepted:"已接受",running:"执行中",waiting:"等待输入或依赖",completed:"交付完成",failed:"执行失败",cancelled:"已取消",needs_review:"结果待核对",skipped:"前置工作未完成"};
const englishStates={accepted:"Accepted",running:"Running",waiting:"Waiting for input or dependencies",completed:"Delivered",failed:"Failed",cancelled:"Cancelled",needs_review:"Needs review",skipped:"Prerequisite incomplete"};
export const badge=(state,node=false)=>`<span class="v2-state ${escape(state)}"><i class="dot ${escape(state)}"></i>${stateLabel[state]?uiText(node&&state==="completed"?"已完成":stateLabel[state],node&&state==="completed"?"Completed":englishStates[state]):escape(state)}</span>`;
const dateFormats = new Map(["zh-CN","en"].map(locale => [locale, new Intl.DateTimeFormat(locale, {
  month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit",
})]));
export function date(value, locale=globalThis.document?.documentElement?.lang || "zh-CN") {
  const timestamp = new Date(value);
  return Number.isNaN(timestamp.getTime()) ? timestamp.toString() : (dateFormats.get(locale) || dateFormats.get("zh-CN")).format(timestamp);
}
export const dateMarkup=value=>uiText(date(value,"zh-CN"),date(value,"en"));
export function notify(message,error=false) {const root=$("#toast"); setMessage(root,message); root.className=error?"visible error":"visible"; clearTimeout(notify.timer); notify.timer=setTimeout(()=>root.className="",4500);}
export function consumerId() {
  try {
    let consumer = localStorage.getItem("oea-consumer");
    if (!consumer) { consumer = "browser-" + crypto.randomUUID(); localStorage.setItem("oea-consumer", consumer); }
    return consumer;
  } catch { return "browser"; }
}
const workspaceMessages={
  AGENT_IN_USE:"请先处理这个智能体未结束或待核对的任务。",
  AGENT_SHARED:"其他项目仍有这个智能体的实例，无法在当前项目归档或删除。",
  SESSION_IN_USE:"会话中还有未结束或待核对的任务，请先恢复会话并处理这些任务。",
  WORKSPACE_CONFLICT:"目标位置已有工作区。请检查原目录和归档目录，文件未覆盖。",
  WORKSPACE_BUSY:"工作区暂时无法移动，请关闭占用文件的程序后重试。",
  WORKSPACE_UNSAFE:"工作区路径不属于可操作的托管目录，未处理该目录。",
  WORKSPACE_CLEANUP_PENDING:"删除已登记，部分工作区文件未能清理。请关闭占用文件的程序后重试。"
};
export async function rpc(operation,params={},signal) {
  const consumer=consumerId();
  let response;
  try {response=await fetch("/api/rpc",{signal,method:"POST",headers:{"Content-Type":"application/json","X-OEA-Protocol-Version":controlProtocol,"X-OEA-Consumer-ID":consumer},body:JSON.stringify({protocol_version:controlProtocol,operation,params,request_id:crypto.randomUUID()})});}
  catch (error) {if(signal?.aborted)throw error;throw new Error(languageLabel("连接中断，请先查看上次操作结果。","Connection lost. Check the original receipt before resuming."));}
  const body=await response.json(); if(body.error){const detail=body.error.details?.errors?.map(item=>item.path.join(".")+": "+item.message).join("\n");const message=workspaceMessages[body.error.code];throw Object.assign(new Error((message?languageLabel(message,body.error.safe_message):body.error.safe_message)+(detail?"\n"+detail:"")),body.error);} if(!response.ok)throw new Error(languageLabel("本地服务暂不可用","The local service is unavailable.")); return body.result;
}
export function element(html) {const template=document.createElement("template");template.innerHTML=html.trim();return template.content.firstElementChild;}
export function modal(title,content,{size="default"}={}) {
  const previous=document.activeElement, backdrop=element(`<div class="v2-dialog-backdrop"><section class="v2-drawer dialog-${escape(size)}" role="dialog" aria-modal="true" ${title instanceof LocalizedMessage?uiAttr("aria-label",title.zh,title.en):`aria-label="${escape(title)}"`}><header><h2>${title instanceof LocalizedMessage?uiText(title.zh,title.en):escape(title)}</h2><div class="dialog-header-actions">${controls()}<button type="button" data-dialog-close class="icon-btn" ${uiAttr("aria-label","关闭","Close")} ${uiAttr("title","关闭","Close")}>${icon("close")}</button></div></header><div class="dialog-body"></div></section></div>`);
  $(".dialog-body",backdrop).append(content);$("#modal-root").append(backdrop);
  const drawer=$(".v2-drawer",backdrop);
  animate(backdrop,[{opacity:0},{opacity:1}],{duration:120,easing:"ease-out"});
  animate(drawer,[{opacity:0,transform:"translateY(6px)"},{opacity:1,transform:"translateY(0)"}],{duration:160,easing:MODAL_IN_EASE});
  let closed=false,closing,downOnBackdrop=false;
  const close=()=>{
    if(closed)return closing;closed=true;document.removeEventListener?.("keydown",trap);close.onclose?.();
    const finish=()=>{backdrop.remove();const top=$("#modal-root").lastElementChild;if(previous?.isConnected&&(!top||top.contains(previous)))previous.focus({preventScroll:true});document.dispatchEvent(new Event("oea-modal-close"));};
    if(reducedMotion()||!backdrop.animate){finish();return;}
    const opacity=getComputedStyle(backdrop).opacity,drawerOpacity=getComputedStyle(drawer).opacity,transform=getComputedStyle(drawer).transform;
    for(const animation of backdrop.getAnimations({subtree:true}))animation.cancel();
    backdrop.inert=true;backdrop.classList.add("is-closing");
    animate(drawer,[{opacity:drawerOpacity,transform},{opacity:0,transform:"translateY(4px)"}],{duration:105,easing:EXIT_EASE,fill:"forwards"});
    closing=animate(backdrop,[{opacity},{opacity:0}],{duration:105,easing:"ease-in",fill:"forwards"}).finished.catch(()=>{}).then(finish);
    return closing;
  };
  $("[data-dialog-close]",backdrop).onclick=close;
  backdrop.addEventListener("pointerdown",event=>{downOnBackdrop=event.target===backdrop;});
  backdrop.addEventListener("click",event=>{if(downOnBackdrop&&event.target===backdrop)close();downOnBackdrop=false;});
  function trap(event){
    if($("#modal-root").lastElementChild!==backdrop||event.defaultPrevented||closed)return;
    if(event.key==="Escape"){
      event.preventDefault();event.stopPropagation();close();return;
    }
    if(event.key!=="Tab")return;
    const items=[...backdrop.querySelectorAll('button,input,textarea,select,a[href],summary,[tabindex]:not([tabindex="-1"])')]
      .filter(item=>!item.disabled&&item.getClientRects().length);
    const first=items[0],last=items.at(-1);
    if(!backdrop.contains(document.activeElement)||document.activeElement===(event.shiftKey?first:last)){
      event.preventDefault();(event.shiftKey?last:first)?.focus();
    }
  }
  document.addEventListener?.("keydown",trap);
  (content.querySelector('input:not([type="hidden"]),textarea,select,[tabindex="0"]')||$("[data-dialog-close]",backdrop))?.focus();return close;
}
export function empty(title,text,action="") {return `<div class="v2-empty"><img class="brand-mark" src="/assets/mark.svg" alt=""><h2>${title instanceof LocalizedMessage?uiText(title.zh,title.en):escape(title)}</h2>${text?`<p>${escape(text)}</p>`:""}${action}</div>`;}
export function confirmRemoval(title,message,action) {
  const content=element(`<div><p>${message instanceof LocalizedMessage?uiText(message.zh,message.en):escape(message)}</p><button type="button" class="icon-btn danger-text" data-confirm-remove ${uiAttr("title","确认删除","Confirm deletion")} ${uiAttr("aria-label","确认删除","Confirm deletion")}>${icon("trash")}</button></div>`),close=modal(title,content);
  const button=$("[data-confirm-remove]",content);
  button.onclick=async()=>{button.disabled=true;try{await action();close();}catch(error){notify(error.message,true);button.disabled=false;}};
  return close;
}
