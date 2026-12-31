import { $, element, escape as e, icon, iconButton, modal, rpc } from "./ui.mjs";
import { uiText as t, uiAttr, label, message } from "./preferences.mjs";

const sections={
  staged:["已暂存","Staged"],unstaged:["未暂存","Unstaged"],untracked:["未跟踪","Untracked"]
};
const status={
  A:["新增","Added"],M:["修改","Modified"],D:["删除","Deleted"],R:["重命名","Renamed"],
  U:["冲突","Conflict"],T:["类型变更","Type changed"],"?":["未跟踪","Untracked"]
};
const emptyStates={
  no_folder:["请先选择项目文件夹。","Choose a project folder first."],
  no_git:["工作电脑尚未安装 Git。","Install Git on the project computer."],
  not_git:["项目文件夹不是 Git 仓库根目录。","The project folder is not a Git repository root."],
  clean:["没有待审阅的变更。","No changes to review."],
  changed:["文件状态已变化，请刷新。","The file changed. Refresh the list."],
  binary:["二进制文件无法显示文本差异。","No text preview for binary files."],
  large:["变更过大，无法预览。","This change is too large to preview."],
  empty:["空文件","Empty file"],
  metadata:["文件内容未变化。","No changes to file contents."],
  conflict:["请先解决合并冲突。","Resolve merge conflicts first."],
  loading:["正在读取变更…","Loading changes…"],
  SANDBOX_UNAVAILABLE:["工作电脑的原生沙箱不可用。","The native sandbox is unavailable on the project computer."],
  SANDBOX_VERSION_MISMATCH:["请更新工作电脑的沙箱组件。","Update the sandbox component on the project computer."],
  GIT_REVIEW_TOO_LARGE:["变更过多，暂时无法预览。","There are too many changes to preview."],
  PERMISSION_DENIED:["当前无权查看项目变更。","You do not have access to these project changes."],
  REVISION_CONFLICT:["项目设置已变化，请刷新。","Project settings changed. Refresh the list."],
  WORKSPACE_UNAVAILABLE:["项目文件夹不可用。","The project folder is unavailable."],
  GIT_REVIEW_FAILED:["无法读取 Git 变更。","Unable to read Git changes."]
};
const empty=(state,detail)=>`<div class="git-empty" role="status">${icon(state==="clean"?"check":"branch")}${
  emptyStates[state]?t(...emptyStates[state]):e(detail)||t("无法读取变更。","Unable to read changes.")}</div>`;
const counts=(added,deleted)=>added||deleted?`<span class="git-counts"><span>+${e(added)}</span><span>−${e(deleted)}</span></span>`:"";

export function diffLines(patch){
  const result=[];
  let before,after,hunk=0;
  for(const line of patch.split(/\r?\n/)){
    const match=/^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(?: (.*))?$/.exec(line);
    if(match){
      before=Number(match[1]);after=Number(match[2]);hunk++;
      result.push({title:line});
    }else if(hunk&&line&&" +-".includes(line[0])){
      result.push({hunk,kind:line[0],text:line.slice(1),
        before:line[0]==="+"?null:before++,after:line[0]==="-"?null:after++});
    }else if(line.startsWith("\\ ")){
      result.push({eof:true});
    }
  }
  return result;
}

function lineRange(rows){
  const range=key=>{
    const first=rows.find(line=>line[key]!=null)?.[key];
    if(first==null)return "";
    const last=rows.findLast(line=>line[key]!=null)[key];
    return first===last?String(first):first+"–"+last;
  };
  const from=range("before"),to=range("after");
  return [from&&(label("原行 ",from.includes("–")?"Old lines ":"Old line ")+from),
    to&&(label("新行 ",to.includes("–")?"New lines ":"New line ")+to)].filter(Boolean).join(" → ");
}

export function reviewNote(file,selection,text){
  const location=[label(...sections[file.section]),lineRange(selection)].join(" · ");
  return `${label("请修改","Please update")} ${JSON.stringify(file.path)} (${location})\n${text.trim()}`;
}

export function reviewButton({projectId,input,read=(params,signal)=>rpc("projects.git_review",{project_id:projectId,...params},signal)}){
  const button=element(`<button type="button" class="btn git-open" ${uiAttr("title","审阅 Git 变更","Review Git changes")}
    ${uiAttr("aria-label","审阅 Git 变更","Review Git changes")}>${icon("branch")}${t("审阅","Review")}</button>`);
  button.onclick=()=>openReview(read,input,button);
  return button;
}

function openReview(read,input,button){
  const panel=element(`<div class="git-review">
    <aside>
      <label class="git-filter">${icon("search")}<input type="search" ${uiAttr("placeholder","筛选文件","Filter files")} ${uiAttr("aria-label","筛选文件","Filter files")}></label>
      <nav ${uiAttr("aria-label","变更文件","Changed files")}></nav>
    </aside>
    <section class="git-preview">
      <header>
        ${iconButton("list",message("变更文件","Changed files"),{"data-files":true})}
        <strong></strong><span data-stats></span>
        ${iconButton("chevron",message("上一个文件","Previous file"),{"data-prev":true})}
        ${iconButton("chevron",message("下一个文件","Next file"),{"data-next":true})}
      </header>
      <div class="git-diff" tabindex="0"></div>
      <form hidden>
        <div><strong></strong><span role="status"></span>
        ${iconButton("close",message("取消选区","Clear selection"),{"data-cancel":true})}</div>
        <textarea rows="2" maxlength="8192" ${uiAttr("aria-label","评语","Review comment")}
          ${uiAttr("placeholder","希望 Agent 如何修改这几行？","What should the agent change here?")}></textarea>
        <button class="btn primary" type="submit" disabled>${icon("plus")}${t("加入草稿","Add to draft")}</button>
      </form>
      <button class="btn git-return" hidden></button>
    </section>
  </div>`);
  const close=modal(message("Git 变更","Git changes"),panel,{size:"git-review"});
  const get=q=>$(q,panel);
  const title=panel.closest(".v2-drawer").querySelector("h2");
  const meta=element('<span class="git-branch"></span>');
  const refresh=element(iconButton("refresh",message("刷新","Refresh")));
  title.append(meta,refresh);
  const nav=get("nav"),search=get("input"),preview=get(".git-diff"),heading=get("header strong");
  const prev=get("[data-prev]"),next=get("[data-next]"),stats=get("[data-stats]");
  const form=get("form"),text=get("textarea"),submit=get("[type=submit]"),back=get(".git-return");
  const notes=new Map();
  let files=[],visible=[],current,rows=[],patch,selection,loading,request,truncated=false,added=0;
  button.dismiss=close;
  close.onclose=()=>{
    button.dismiss=null;
    loading?.abort();request?.abort();
    document.removeEventListener("oea-language-change",translateRange);
  };
  refresh.onclick=reload;
  get("[data-files]").onclick=()=>panel.classList.toggle("git-browse");
  search.oninput=renderFiles;
  prev.onclick=()=>show(visible[visible.indexOf(current)-1]);
  next.onclick=()=>show(visible[visible.indexOf(current)+1]);
  back.onclick=async()=>{await close();if(input.isConnected)input.focus();};

  function renderFiles(){
    const query=search.value.toLowerCase();
    visible=files.filter(file=>[file.path,file.from].some(path=>path?.toLowerCase().includes(query)));
    nav.replaceChildren();
    for(const [section,name] of Object.entries(sections)){
      const group=visible.filter(file=>file.section===section);
      if(!group.length)continue;
      nav.append(element(`<h3>${t(...name)}<span>${group.length}</span></h3>`));
      for(const file of group){
        const path=file.from?file.from+" → "+file.path:file.path;
        const mark=status[file.status]||status.M;
        const button=element(`<button type="button" aria-current="${file===current}" title="${e(path)}">
          <b data-kind="${e(file.status)}" ${uiAttr("aria-label",...mark)} ${uiAttr("title",...mark)}>${e(file.status)}</b>
          <bdi>${e(path)}</bdi>${counts(file.added,file.deleted)}</button>`);
        button.onclick=()=>show(file);
        nav.append(button);
      }
    }
    if(files.length&&!visible.length)nav.innerHTML=`<p>${t("没有匹配的文件","No matching files")}</p>`;
    if(truncated)nav.append(element(`<p>${t("仅显示部分变更。","Showing a subset of changes.")}</p>`));
    updateButtons();
  }
  function updateButtons(){
    const index=visible.indexOf(current);
    prev.disabled=index<=0;
    next.disabled=index<0||index===visible.length-1;
  }

  async function reload(){
    loading?.abort();request?.abort();
    loading=new AbortController();
    const {signal}=loading;
    refresh.classList.add("git-loading");
    preview.innerHTML=empty("loading");
    form.hidden=true;
    files=[];truncated=false;renderFiles();
    meta.replaceChildren();heading.replaceChildren();stats.replaceChildren();
    try{
      const page=await read({},signal);
      if(signal.aborted)return;
      if(page.state!=="ready"){preview.innerHTML=empty(page.state);return;}
      files=page.items;truncated=page.truncated;
      if(page.branch)meta.innerHTML=icon("branch")+`<bdi>${e(page.branch)}</bdi>`;
      const file=files.find(file=>current?.path===file.path&&current.section===file.section)||files[0];
      current=file;
      renderFiles();
      if(file)show(file);
      else preview.innerHTML=empty("clean");
    }catch(error){
      if(!signal.aborted)preview.innerHTML=empty(error.code,error.message);
    }finally{
      if(!signal.aborted)refresh.classList.remove("git-loading");
    }
  }

  async function show(file){
    request?.abort();
    request=new AbortController();
    const {signal}=request;
    current=file;
    panel.classList.remove("git-browse");
    const buttons=nav.querySelectorAll("button");
    nav.querySelector('[aria-current="true"]')?.setAttribute("aria-current","false");
    const active=buttons[visible.indexOf(file)];
    active?.setAttribute("aria-current","true");
    active?.scrollIntoView({block:"nearest"});
    updateButtons();
    form.hidden=true;selection=null;rows=[];
    const path=file.from?file.from+" → "+file.path:file.path;
    heading.title=path;heading.textContent=path;
    stats.innerHTML=counts(file.added,file.deleted);
    preview.innerHTML=empty("loading");
    preview.scrollTo(0,0);
    try{
      const page=await read({section:file.section,path:file.path},signal);
      if(signal.aborted)return;
      if(page.state!=="ready"){preview.innerHTML=empty(page.state);return;}
      patch=page.patch;
      rows=diffLines(patch);
      const plus=rows.filter(row=>row.kind==="+").length,minus=rows.filter(row=>row.kind==="-").length;
      stats.innerHTML=counts(plus,minus);
      const first=rows.findIndex(row=>row.hunk);
      preview.innerHTML=`<div class="git-code">${rows.map((row,i)=>{
        if(row.title)return `<div class="git-hunk">${e(row.title)}</div>`;
        if(row.eof)return `<div class="git-eof">${t("文件末尾没有换行","No newline at end of file")}</div>`;
        const tag=input?"button":"span";
        return `<div class="git-line" data-kind="${row.kind}" data-row="${i}">
          <${tag} class="git-lines" ${input?`type="button" tabindex="${i===first?0:-1}" aria-pressed="false"`:""}><span>${row.before??""}</span><span>${row.after??""}</span><b>${row.kind}</b></${tag}>
          <span class="git-source">${e(row.text)}</span></div>`;
      }).join("")}</div>`;
      if(input){
        const key=noteKey(),saved=notes.get(key);
        if(saved&&saved.patch===patch)select(saved.from,saved.to);
      }
    }catch(error){
      if(!signal.aborted)preview.innerHTML=empty(error.code,error.message);
    }
  }

  function noteKey(){return current.section+"\0"+current.path;}
  function selectedRows(){return rows.slice(Math.min(selection.from,selection.to),Math.max(selection.from,selection.to)+1);}
  function translateRange(){
    if(selection)$("strong",form).textContent=lineRange(selectedRows());
  }
  function highlight(next){
    const contains=(range,i)=>range&&i>=Math.min(range.from,range.to)&&i<=Math.max(range.from,range.to);
    const indexes=[selection?.from,selection?.to,next?.from,next?.to].filter(Number.isInteger);
    const lines=preview.firstElementChild.children;
    for(let i=Math.min(...indexes);i<=Math.max(...indexes);i++){
      if(!rows[i].hunk||!!contains(selection,i)===!!contains(next,i))continue;
      const picked=!!contains(next,i);
      lines[i].classList.toggle("git-picked",picked);
      lines[i].firstElementChild.setAttribute("aria-pressed",String(picked));
    }
    selection=next;
  }
  function select(from,to){
    if(rows[from]?.hunk!==rows[to]?.hunk)from=to;
    highlight({from,to});
    form.hidden=false;
    translateRange();
    text.value=notes.get(noteKey())?.body||"";
    text.oninput();
  }
  function clear(){
    notes.delete(noteKey());form.hidden=true;highlight(null);
  }
  get("[data-cancel]").onclick=clear;
  text.oninput=()=>{
    submit.disabled=!text.value.trim();
    $("[role=status]",form).replaceChildren();
    if(text.value)notes.set(noteKey(),{...selection,body:text.value,patch});
    else notes.delete(noteKey());
  };
  form.onsubmit=event=>{
    event.preventDefault();
    if(!selection||!text.value.trim())return;
    const note=reviewNote(current,selectedRows(),text.value);
    const next=input.value?input.value+"\n\n"+note:note;
    const warning=$("[role=status]",form);
    if(!input.isConnected||input.disabled||input.readOnly){
      warning.innerHTML=t("当前对话暂时无法编辑。","This chat is currently read-only.");return;
    }
    if(input.maxLength>=0&&next.length>input.maxLength){
      warning.innerHTML=t("草稿过长，请先缩短内容。","Shorten the draft first.");return;
    }
    input.value=next;
    input.dispatchEvent(new Event("input",{bubbles:true}));
    clear();
    back.hidden=false;
    back.innerHTML=icon("check")+t("已加入 {0} 条评语，返回对话","{0} added to draft · Back to chat",++added);
  };
  text.onkeydown=event=>{
    if((event.ctrlKey||event.metaKey)&&event.key==="Enter"&&!event.isComposing)form.requestSubmit();
  };
  if(input){
    document.addEventListener("oea-language-change",translateRange);
    const hint=["点击、拖动或按住 Shift 选择行","Click, drag or Shift-click to select lines"];
    preview.parentElement.querySelector("header").append(element(`<span class="git-hint" ${uiAttr("title",...hint)}>${icon("info")}</span>`));
    let drag;
    preview.onpointerdown=event=>{
      const line=event.target.closest("button.git-lines");
      if(!line||event.button!==0)return;
      const index=Number(line.parentElement.dataset.row);
      drag={from:event.shiftKey&&selection?selection.from:index,id:event.pointerId};
      preview.setPointerCapture(event.pointerId);
      select(drag.from,index);
    };
    preview.onpointermove=event=>{
      if(drag?.id!==event.pointerId)return;
      const line=document.elementFromPoint(event.clientX,event.clientY)?.closest("[data-row]");
      if(line&&preview.contains(line)&&Number(line.dataset.row)!==selection.to)select(drag.from,Number(line.dataset.row));
    };
    preview.onlostpointercapture=()=>{drag=null;};
    preview.onkeydown=event=>{
      if(!["ArrowDown","ArrowUp"].includes(event.key)||!event.target.matches("button.git-lines"))return;
      event.preventDefault();
      const index=Number(event.target.parentElement.dataset.row),step=event.key==="ArrowDown"?1:-1;
      let to=index+step;
      while(rows[to]&&!rows[to].hunk)to+=step;
      if(!rows[to])return;
      preview.firstElementChild.children[to].firstElementChild.focus();
      if(event.shiftKey)select(selection?.from??index,to);
    };
    preview.onfocusin=event=>{
      if(!event.target.matches("button.git-lines"))return;
      const previous=$("button[tabindex='0']",preview);
      if(previous)previous.tabIndex=-1;
      event.target.tabIndex=0;
    };
    preview.onclick=event=>{
      const line=event.target.closest("button.git-lines");
      if(line&&!event.detail){
        const index=Number(line.parentElement.dataset.row);
        select(event.shiftKey&&selection?selection.from:index,index);
      }
    };
  }
  reload();
}
