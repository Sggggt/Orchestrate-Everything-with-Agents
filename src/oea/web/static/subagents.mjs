import { $, element, icon, escape as e, modal } from "./ui.mjs";
import { message, uiText as t } from "./preferences.mjs";
import { followReader, latestButton, mergeMessages } from "./history-window.mjs";
import { skeleton } from "./peer-ui.mjs";

const states={
  running:["运行中","Running"],completed:["已完成","Completed"],failed:["失败","Failed"],
  interrupted:["已中断","Interrupted"],waiting:["等待中","Waiting"],unknown:["状态未知","Status unknown"],
};
const status=row=>t(...(states[row.state]||states.unknown));
const name=row=>e(row.title)||t("子代理","Subagent");

export function childPanel({button,call,renderRow}){
  let roots=[],dialog,closed=false,ticket=0,parents=[],current=null;
  let feed,log,picker,breadcrumbs,earlier,jump,notice,updateButton;
  let rows=[],cursor,serial=0,lastIDs=null;
  const positions=new Map();

  async function list(parent_id,signal){
    const result=[];
    let cursor;
    do{
      const page=await call("children",{...(parent_id?{parent_id}:{}),...(cursor!=null?{cursor}:{})});
      if(!signal())return [];
      result.push(...page.items);
      cursor=page.cursor;
    }while(cursor!=null);
    return result;
  }
  function decorate(node,item){
    const ids=(item.child_ids||[]).filter(Boolean);
    const slot=$("summary",node)||node;
    const previous=slot.querySelector("[data-child-links]");
    if(!ids.length){previous?.remove();return;}
    const links=element('<span class="child-links" data-child-links></span>');
    for(const id of ids){
      const link=element(`<button type="button" class="btn" data-child-open>${icon("branch")}${t("查看子代理","View subagent")}</button>`);
      link.onclick=event=>{
        event.preventDefault();event.stopPropagation();
        if(!dialog)open(id);
        else switchTo(id,true);
      };
      links.append(link);
    }
    if(previous)previous.replaceWith(links);
    else slot.append(links);
  }
  function paintSelector(options){
    picker.replaceChildren();
    for(const row of options){
      const child=element(`<button class="btn" aria-pressed="${row.id===current}" type="button"><span>${name(row)}</span><small>${status(row)}</small></button>`);
      child.onclick=()=>{if(current!==row.id)switchTo(row.id);};
      picker.append(child);
    }
  }
  function trail(info,nested){
    breadcrumbs.replaceChildren();
    for(const [i,parent] of parents.entries()){
      const back=element(`<button class="btn" type="button">${name(parent)}</button>`);
      back.onclick=()=>{parents=parents.slice(0,i);switchTo(parent.id);};
      breadcrumbs.append(back,element(icon("chevron")));
    }
    breadcrumbs.append(element(`<strong>${name(info)} · ${status(info)}</strong>`));
    current=info.id;
    if(nested.length){
      const next=element(`<details class="child-branch"><summary>${t("下级子代理（{0}）","Nested subagents ({0})",nested.length)}</summary></details>`);
      for(const row of nested){
        const link=element(`<button class="btn">${name(row)} · ${status(row)}</button>`);
        link.onclick=()=>switchTo(row.id,true);
        next.append(link);
      }
      breadcrumbs.append(next);
    }
  }
  let info;
  function switchTo(id,descend=false){
    if(info&&current===info.id){
      positions.set(current,{top:feed.scrollTop,items:rows,cursor});
      if(descend)parents.push(info);
    }
    current=id;info=null;
    const saved=positions.get(id);
    rows=saved?.items||[];cursor=saved?.cursor;
    log.innerHTML=skeleton();earlier.hidden=true;jump.hidden=true;notice.hidden=true;
    load(true);
  }
  async function load(first=false,more=false){
    const token=++serial,active=()=>dialog&&!closed&&token===serial;
    const target=current;
    earlier.disabled=true;
    try{
      const [history,siblings,nested]=await Promise.all([
        call("child_history",{child_id:target,...(more?{cursor}:{})}),
        !first||!parents.length?null:list(parents.at(-1).id,active),
        first?list(target,active):null,
      ]);
      if(!active())return;
      const restore=first?null:followReader(feed,"[data-id]",more);
      const opened=new Set([...log.querySelectorAll("details[open]")].map(node=>node.dataset.id));
      rows=more?mergeMessages(history.items,rows):mergeMessages(rows,history.items);
      if(more||first&&!positions.has(target))cursor=history.cursor;
      earlier.hidden=cursor==null;
      const nodes=rows.map(row=>{
        const node=renderRow(row);node.dataset.id=row.id;
        if(opened.has(row.id))node.open=true;
        decorate(node,row);return node;
      });
      if(history.live)nodes.push(renderRow({role:"assistant",text:history.live}));
      if(!nodes.length)nodes.push(element(`<p class="peer-empty">${history.state==="running"?
        t("子代理正在运行，暂未返回汇报。","Subagent is running. No report yet."):
        t("暂无可查看的消息。","No messages available yet.")}</p>`));
      log.replaceChildren(...nodes);
      info=history;
      if(first)paintSelector(siblings||roots);
      if(first)trail(history,nested);
      else $("strong",breadcrumbs).innerHTML=`${name(history)} · ${status(history)}`;
      if(first)feed.scrollTop=positions.get(target)?.top??feed.scrollHeight;
      else restore();
      updateButton();
      notice.hidden=true;
    }catch(error){
      if(!active())return;
      if(first||["NOT_FOUND","PERMISSION_DENIED","LOGIN_CHANGED"].includes(error.code))log.replaceChildren();
      notice.hidden=false;
    }finally{if(active())earlier.disabled=false;}
  }

  function open(id){
    if(closed||dialog||!id)return;
    const content=element(`<div class="child-view">
      <div class="peer-row"><span>${icon("eye")} ${t("只读查看中","Read only")}</span>
        <button class="btn" data-refresh>${icon("refresh")}${t("刷新","Refresh")}</button></div>
      <div class="child-picker peer-row"></div><div class="child-trail peer-row"></div>
      <div class="child-scroll"><button class="btn" data-older hidden>${t("加载更早的消息","Load earlier messages")}</button>
        <div class="native-log"></div><p hidden role="alert">${t("暂时无法打开此子代理，请刷新或返回主对话。","This subagent is unavailable. Refresh or return to the main conversation.")}</p></div>
      <button class="btn child-jump" hidden>${t("回到最新","Jump to latest")}</button>
    </div>`);
    feed=$(".child-scroll",content);log=$(".native-log",content);picker=$(".child-picker",content);
    breadcrumbs=$(".child-trail",content);notice=$("[role=alert]",content);
    earlier=$("[data-older]",content);jump=$(".child-jump",content);
    updateButton=latestButton(feed,jump);
    earlier.onclick=()=>load(false,true);
    $("[data-refresh]",content).onclick=()=>load(!info);
    dialog=modal(message("子代理对话","Subagent conversations"),content,{size:"wide"});
    dialog.onclose=()=>{serial++;dialog=null;info=null;parents=[];positions.clear();rows=[];};
    switchTo(id);
  }
  button.onclick=()=>open(roots[0]?.id);

  async function update(items,force=false){
    const ids=items.flatMap(item=>item.child_ids||[]).join("|");
    if(!force&&ids===lastIDs)return;
    lastIDs=ids;
    const n=++ticket,valid=()=>!closed&&n===ticket;
    try{
      const entries=await list(null,valid);
      if(!valid())return;
      roots=entries;
      button.hidden=!roots.length;
      button.innerHTML=t("子代理（{0}）","Subagents ({0})",roots.length);
      if(dialog&&!parents.length)paintSelector(roots);
    }catch{
      if(valid()){lastIDs=null;button.hidden=true;}
    }
  }
  return {decorate,update,open:()=>!!dialog,
    refresh(){if(dialog)load(!info);},
    close(){closed=true;dialog?.();},
  };
}
