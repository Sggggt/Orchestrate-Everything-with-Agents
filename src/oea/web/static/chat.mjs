import { $, dateMarkup, escape, icon, iconButton, rpc, element, modal, notify, empty } from "./ui.mjs";
import { message as uiMessage, uiOption, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import { markdown } from "./markdown.mjs";
import { mentionTargets,externalJoinInstruction,conversationLabel } from "./chat-targets.mjs";

const drafts=new Map();let active=null;
function draft(session){if(!drafts.has(session))drafts.set(session,{content:"",board_id:null,recipients:[],notifyOnly:false,reply:null,key:crypto.randomUUID()});return drafts.get(session);}
const nearBottom=feed=>feed.scrollHeight-feed.scrollTop-feed.clientHeight<90;
export function disposeChat(){if(active?.onVisible){document.removeEventListener("visibilitychange",active.onVisible);document.removeEventListener("oea-modal-close",active.onVisible);}active=null;}
export async function renderChat(app,root){
  disposeChat();
  const s=app.state;if(!s.session){root.innerHTML=empty(uiMessage("暂无会话", "No sessions yet"),"",`<button class="btn primary" id="create-session">${uiText("新建会话", "New session")}</button>`);$("#create-session").onclick=app.createSession;active=null;return;}
  const sessionId=s.session.id,projectId=s.project.id,d=draft(sessionId);
  let [boardPage,memberPage]=await Promise.all([rpc("boards.list",{project_id:projectId,session_id:sessionId,limit:100}),rpc("members.list",{project_id:projectId,session_id:sessionId,limit:100})]);
  const externalMembers=[...memberPage.items];
  while(memberPage.cursor!=null){memberPage=await rpc("members.list",{project_id:projectId,session_id:sessionId,cursor:memberPage.cursor,limit:100});externalMembers.push(...memberPage.items);}
  let general=boardPage.items.find(board=>board.scope==="session");
  while(!general&&boardPage.cursor!=null){boardPage=await rpc("boards.list",{project_id:projectId,session_id:sessionId,cursor:boardPage.cursor,limit:100});general=boardPage.items.find(board=>board.scope==="session");}
  if(s.session?.id!==sessionId||s.project?.id!==projectId||s.page!=="chat")return;
  s.externalMembers=externalMembers;
  d.board_id=d.reply?.board_id||general?.id;
  root.className="panel-page collaboration-page";
  root.innerHTML=`<div class="page-heading"><div><h1>${uiText("协作群聊", "Group chat")}</h1></div><div class="v2-actions"><label class="sr-only" for="collaboration-mode">${uiText("协作模式", "Collaboration mode")}</label><select id="collaboration-mode"><option value="direct" ${uiOption("直接管理", "Direct management")}>${languageLabel("直接管理", "Direct management")}</option><option value="collaborative" ${uiOption("manager 协作", "Manager coordination")}>${languageLabel("manager 协作", "Manager coordination")}</option></select><button class="icon-btn" id="add-instance" ${uiAttr("title", "添加实例", "Add instance")} ${uiAttr("aria-label", "添加实例", "Add instance")}>${icon("plus")}</button></div></div><section class="v2-chat"><div id="message-feed" class="conversation group-conversation v2-feed" role="log" ${uiAttr("aria-label", "群聊消息", "Group messages")}></div><button id="new-messages" class="v2-new-messages" hidden></button><form id="group-composer" class="composer v2-composer"><div id="reply-strip"></div>
    <div id="recipient-chips" ${uiAttr("aria-label", "收件人", "Recipients")}></div>
    <label class="sr-only" for="message-content">${uiText("消息正文", "Message")}</label>
    <textarea id="message-content" maxlength="65536" ${uiAttr("placeholder", "写消息，输入 @ 选择收件人…", "Write a message. Type @ to select a recipient…")} required></textarea>
    <div class="v2-compose-bottom"><div class="recipient-picker">
      <button type="button" class="icon-btn mention-button" id="message-target" aria-expanded="false" aria-controls="recipient-menu" ${uiAttr("title", "选择收件人", "Choose recipients")} ${uiAttr("aria-label", "选择收件人", "Choose recipients")}>@</button>
      <div id="recipient-menu" ${uiAttr("aria-label", "收件人", "Recipients")} hidden></div>
    </div><div class="compose-actions"><label class="notify-option"><input type="checkbox" id="notify-only">${uiText("仅通知", "Notify only")}</label>
      ${iconButton("send",uiMessage("发送消息", "Send message"),{type:"submit",className:"primary"})}</div></div></form></section>`;
  active={app,session:s.session.id,project:s.project.id,records:[],history:false,lastMarked:0,readPositions:{}};
  active.onVisible=()=>{if(document.visibilityState==="visible"&&app.state.page==="chat"&&nearBottom($("#message-feed")))markRead(app);};
  document.addEventListener("visibilitychange",active.onVisible);document.addEventListener("oea-modal-close",active.onVisible);
  $("#collaboration-mode").value=s.session.mode;
  $("#collaboration-mode").onchange=async event=>{try{s.session=await rpc("sessions.set_mode",{session_id:s.session.id,mode:event.target.value,expected_epoch:s.session.epoch});updateTargets();notify(uiMessage("协作模式已更新，已接受的实例工作保留。", "Collaboration mode updated. Accepted work is preserved."));}catch(error){event.target.value=s.session.mode;notify(error.message,true);}};
  $("#add-instance").onclick=()=>addInstance(app,{onCreated:()=>renderChat(app,$("#page"))});
  const composer=$("#group-composer"), input=$("#message-content"), picker=$("#message-target"), menu=$("#recipient-menu");
  const notifyOnly=$("#notify-only");
  let choices=[], token=null;
  const mentionNames=new Map();
  function closePicker(){
    menu.hidden=true;
    picker.setAttribute("aria-expanded","false");
    token=null;
  }
  function selectRecipient(value){
    const ids=value==="all"?choices.filter(item=>item.kind==="terminal").map(item=>item.value):[value];
    d.recipients=[...new Set([...d.recipients,...ids])];
    if(token){
      input.setRangeText("",token.start,token.end,"start");
      d.content=input.value;
    }
    d.key=crypto.randomUUID();
    closePicker();updateChips();input.focus();
  }
  function showPicker(query=""){
    const term=query.toLocaleLowerCase();
    const matches=choices.filter(item=>(item.label+" "+item.value).toLocaleLowerCase().includes(term));
    const renderTarget=item=>`<button type="button" value="${escape(item.value)}" title="${escape(item.title)}" ${item.disabled?'disabled aria-disabled="true" class="v2-muted"':""}>${icon(item.kind)}<span>${escape(item.label)}</span></button>`;
    const external=matches.filter(item=>item.value.startsWith("external:"));
    const others=matches.filter(item=>item.value!=="all"&&!item.value.startsWith("external:"));
    let options=matches.filter(item=>item.value==="all").map(renderTarget).join("");
    if(external.length||!term){
      options+=`<h3>${languageLabel("外部 Agent","External agents")}</h3>`;
      options+=external.length?external.map(renderTarget).join(""):`<div class="no-recipients">${languageLabel("尚无外部 Agent 加入本群","No external agents have joined this chat")}</div>`;
      options+=`<button type="button" data-copy-join>${icon("link")}<span>${languageLabel("复制入群指令","Copy join instructions")}</span></button>`;
    }
    let group="";
    for(const item of others){if(item.category&&item.category!==group)options+=`<h3>${escape(item.category)}</h3>`;group=item.category;options+=renderTarget(item);}
    menu.innerHTML=options||`<div class="no-recipients">${uiText("没有匹配的成员", "No matching members")}</div>`;
    menu.hidden=false;
    picker.setAttribute("aria-expanded","true");
  }
  function detectMention(){
    const end=input.selectionStart;
    const match=input.value.slice(0,end).match(/(?:^|[^\p{L}\p{N}_.+-]|[\p{Script=Han}])[@＠]([^\s@＠]*)$/u);
    if(!match||end!==input.selectionEnd){closePicker();return;}
    token={start:end-match[1].length-1,end};
    showPicker(match[1]);
  }
  menu.onclick=async event=>{
    const button=event.target.closest("button");if(!button)return;
    if(button.hasAttribute("data-copy-join")){
      try{await navigator.clipboard.writeText(externalJoinInstruction(s));notify(uiMessage("入群指令已复制，请发给要加入本群的外部 Agent。","Join instructions copied. Send them to the external Agent you want to join."));}
      catch(error){notify(error.message,true);}
      return;
    }
    selectRecipient(button.value);
  };
  picker.onclick=()=>{if(menu.hidden){token=null;showPicker();menu.querySelector("button:not(:disabled)")?.focus();}else closePicker();};
  composer.addEventListener("focusout",event=>{if(!composer.contains(event.relatedTarget))closePicker();});
  composer.addEventListener("keydown",event=>{
    if(event.isComposing||menu.hidden)return;
    if(event.key==="Escape"){event.preventDefault();closePicker();input.focus();return;}
    const buttons=[...menu.querySelectorAll("button:not(:disabled)")];
    if(buttons.length&&["ArrowDown","ArrowUp"].includes(event.key)){
      event.preventDefault();
      const i=buttons.indexOf(document.activeElement);
      const next=event.key==="ArrowDown"?i+1:i<0?buttons.length-1:i-1;
      buttons[(next+buttons.length)%buttons.length].focus();
    }else if(token&&event.target===input&&event.key==="Enter"&&!event.ctrlKey&&!event.metaKey&&!event.shiftKey&&buttons.length&&token.end>token.start+1){
      event.preventDefault();selectRecipient(buttons[0].value);
    }
  });
  input.value=d.content;
  input.oninput=event=>{d.content=input.value;d.key=crypto.randomUUID();if(!event.isComposing)detectMention();};
  input.oncompositionend=detectMention;
  input.onclick=detectMention;
  input.onkeyup=event=>{if(["ArrowLeft","ArrowRight","Home","End"].includes(event.key))detectMention();};
  input.onkeydown=event=>{if(!event.isComposing&&event.key==="Enter"&&(event.ctrlKey||event.metaKey)){event.preventDefault();composer.requestSubmit();}};
  notifyOnly.checked=d.notifyOnly;
  notifyOnly.onchange=()=>{d.notifyOnly=notifyOnly.checked;d.key=crypto.randomUUID();};
  $("#new-messages").onclick=()=>loadLatest(app);
  $("#message-feed").addEventListener("scroll",()=>{if(active&&!active.history&&nearBottom($("#message-feed")))markRead(app);},{passive:true});
  $(".v2-composer").onsubmit=async event=>{
    event.preventDefault();
    const button=composer.querySelector("button[type=submit]");
    if(button.disabled||!d.content.trim())return;
    const sentKey=d.key;
    closePicker();button.disabled=true;
    try{
      const recipients=new Set(d.recipients);
      for(const match of d.content.matchAll(/(?<![\p{Script=Latin}\p{N}_.+-])[@＠]([^\s@＠，。！？、：；,!?;:（）()]+)/gu)){
        const targets=mentionNames.get(match[1]);
        if(!targets||targets.some(value=>recipients.has(value)))continue;
        if(targets.length>1)throw new Error(languageLabel("存在同名成员，请从收件人列表中选择 ","Multiple members share that name. Choose a recipient: ")+match[1]+"。");
        recipients.add(targets[0]);
      }
      const spec={board_id:d.board_id,mentions:[...recipients].filter(id=>id!=="user"&&!id.startsWith("agent:")&&!id.startsWith("external:")),content:d.content,idempotency_key:d.key};
      spec.external_mentions=[...recipients].filter(id=>id.startsWith("external:")).map(id=>id.slice(9));
      if(d.notifyOnly)spec.notify_only=true;
      const agents=[...recipients].filter(id=>id.startsWith("agent:")).map(id=>id.slice(6));if(agents.length)spec.agent_mentions=agents;if(d.reply)spec.reply_to=d.reply.id;
      const receipt=await rpc("messages.send",{spec});
      if(d.key===sentKey){
        d.content="";d.reply=null;d.board_id=general?.id;d.notifyOnly=false;d.key=crypto.randomUUID();
        if(composer.isConnected){input.value="";notifyOnly.checked=false;updateChips();updateReply();}
      }
      if(composer.isConnected){
        if(receipt.issues?.some(issue=>issue.reason==="WORK_NOT_ACCEPTED"))notify(uiMessage("消息已保存，部分收件人的工作未接受。请查看消息回执。", "Message saved. Some recipients did not accept work. See the receipt."));
        else if(receipt.issues?.length)notify(uiMessage("消息已保存，请查看回执中的处理结果。", "Message saved. See the receipt for the outcome."));
        await loadLatest(app);
      }
    }catch(error){notify(error.message,true);}finally{button.disabled=false;}
  };
  updateTargets();updateReply();await loadLatest(app);
  function updateTargets(){
    choices=mentionTargets(s);
    const targets=choices.filter(item=>item.value!=="all"&&!item.disabled);
    const counts=new Map();
    mentionNames.clear();
    for(const item of targets){
      counts.set(item.label,(counts.get(item.label)||0)+1);
      const id=item.value.startsWith("agent:")?item.value.slice(6):item.value;
      for(const name of new Set([item.label,id,...(item.mentionNames||[])])){
        if(!mentionNames.has(name))mentionNames.set(name,[]);
        mentionNames.get(name).push(item.value);
      }
    }
    for(const item of targets)if(counts.get(item.label)>1)item.label+=" · "+(item.disambiguator||item.title);
    const valid=new Set(targets.map(item=>item.value)), recipients=d.recipients.filter(value=>valid.has(value));
    if(recipients.length!==d.recipients.length){d.recipients=recipients;d.key=crypto.randomUUID();}
    updateChips();renderMembers(app);
  }
  function updateChips(){
    const chips=$("#recipient-chips");
    chips.innerHTML=d.recipients.map((value,index)=>{
      const name=choices.find(item=>item.value===value)?.label||value;
      return `<button type="button" data-remove-target="${index}" ${uiAttr("title","移除 {0}","Remove {0}",name)} ${uiAttr("aria-label","移除 {0}","Remove {0}",name)}><span>@${escape(name)}</span>${icon("close")}</button>`;
    }).join("");
    chips.onclick=event=>{
      const button=event.target.closest("[data-remove-target]");if(!button)return;
      d.recipients.splice(Number(button.dataset.removeTarget),1);d.key=crypto.randomUUID();updateChips();
    };
  }
  function updateReply(){$("#reply-strip").innerHTML=d.reply?`<div class="v2-reply-strip"><span>${d.reply.private?uiText("回复私聊", "Reply privately"):uiText("回复", "Reply")}：${escape(d.reply.excerpt)}</span><button type="button" id="cancel-reply" ${uiAttr("aria-label", "取消回复", "Cancel reply")}>${icon("close")}</button></div>`:"";if(d.reply)$("#cancel-reply").onclick=()=>{d.reply=null;d.board_id=general?.id;d.key=crypto.randomUUID();updateReply();};}
  active.updateTargets=updateTargets;
  active.reply=async message=>{d.reply={id:message.id,board_id:message.board_id,private:message.board?.scope==="inbox",excerpt:message.content.slice(0,90)};d.board_id=message.board_id;d.key=crypto.randomUUID();updateReply();$("#message-content").focus();};
}

const workIssueLabels = new Map([
  ["SESSION_ARCHIVED",["会话已归档","Session archived"]],
  ["MANAGER_UNAVAILABLE",["Manager 不可用","Manager unavailable"]],
  ["PERMISSION_DENIED",["缺少权限","Permission required"]],
]);

export function recipientLabels(message,state){
  const recipients=new Map((message.deliveries||[]).filter(item=>item.kind!=="user").map(item=>[item.instance_id||item.member_id,{name:item.instance_name||(item.registration_no?item.name+" #"+item.registration_no:item.name),failed:false}]));
  for(const issue of message.issues||[]){
    if(!["mentions","external_mentions"].includes(issue.field))continue;
    const recipient=recipients.get(issue.target)||{};
    if(issue.reason==="WORK_NOT_ACCEPTED")recipient.workIssue=(workIssueLabels.has(issue.code)?languageLabel(...workIssueLabels.get(issue.code)):issue.code)||languageLabel("工作未接受", "Work not accepted");
    else if(!recipients.has(issue.target))recipient.failed=true;
    recipients.set(issue.target,recipient);
  }
  if(message.board?.scope==="inbox"&&!recipients.has(message.board.owner_instance_id))recipients.set(message.board.owner_instance_id,{name:message.board.owner_name,failed:true});
  if(message.board?.scope==="inbox"&&!recipients.get(message.board.owner_instance_id).name)recipients.get(message.board.owner_instance_id).name=message.board.owner_name;
  const unresolved=(message.issues||[]).filter(issue=>issue.field==="agent_mentions").map(({target,reason})=>{
    const name=state.agents?.find(row=>row.definition.id===target)?.definition.name||target;
    return `@${name}（${reason==="RECIPIENT_AMBIGUOUS"?languageLabel("请指定实例", "Choose an instance"):reason==="SESSION_REQUIRED"?languageLabel("需指定会话实例", "Choose a session instance"):languageLabel("未送达", "Undelivered")}）`;
  });
  return [message.board?.scope==="inbox"?languageLabel("私聊", "Private chat"):languageLabel("群聊", "Group chat"),...[...recipients].map(([id,value])=>"@"+(conversationLabel(state.instances.find(item=>item.id===id)?.name||value.name||id))+(value.workIssue?languageLabel(`（未启动 · ${value.workIssue}）`,` (not started · ${value.workIssue})`):value.failed?languageLabel("（未送达）", " (undelivered)"):"")),...unresolved];
}
export function messageSource(message,state){
  const source=message.source,instance=state.instances.find(value=>value.id===source.instance_id);
  const name=source.kind==="external"&&source.registration_no?(source.product||source.name||languageLabel("外部 Agent","External Agent"))+" #"+source.registration_no:source.kind==="user"?languageLabel("你", "You"):source.name||instance?.name||state.agents.find(row=>row.definition.id===source.agent_id)?.definition.name||(source.kind==="external"?languageLabel("外部 Agent","External Agent"):"Agent");
  return {name:conversationLabel(name),agentId:source.agent_id||instance?.agent_id,instanceId:source.instance_id,kind:source.kind};
}
function sourceAvatar(message,state){
  const source=messageSource(message,state),target=source.kind==="manager"&&source.agentId?`data-message-agent="${escape(source.agentId)}"`:source.instanceId?`data-message-instance="${escape(source.instanceId)}"`:"";
  return target?`<button class="v2-avatar ${escape(source.kind)}" ${target} title="${source.kind==="manager"?languageLabel("选择实例", "Choose instance"):languageLabel("打开对话", "Open conversation")}" aria-label="${escape(source.name)} · ${source.kind==="manager"?languageLabel("选择实例", "Choose instance"):languageLabel("打开对话", "Open conversation")}">${escape(source.name.slice(0,1))}</button>`:`<span class="v2-avatar ${escape(source.kind)}">${escape(source.name.slice(0,1))}</span>`;
}
function renderMembers(app){const s=app.state,root=$("#members");if(!root)return;root.innerHTML=s.instances.map(value=>`<div class="v2-member"><span class="v2-avatar">${escape(value.name.slice(0,1))}</span><strong>${escape(value.name)}</strong></div>`).join("");}
async function loadLatest(app){if(!active||app.state.page!=="chat"||!$("#message-feed"))return;const view=active;const page=await rpc("messages.list",{session_id:view.session,project_id:view.project,order:"desc",limit:100});if(active!==view||app.state.page!=="chat")return;view.latestPosition=page.items[0]?.position||0;view.records=page.items.reverse();view.hasOlder=page.cursor!=null;view.history=false;renderFeed(app,true);await markRead(app);}
function renderFeed(app,bottom=false){const feed=$("#message-feed");if(!feed||!active)return;const scroll=feed.scrollTop;const s=app.state;
  feed.innerHTML=`${active.records.length?`<p><button class="btn" id="older-messages">${uiText("查看更早消息", "View earlier messages")}</button></p>`:empty(uiMessage("暂无留言", "No messages yet"),"")}${active.records.map(message=>{const source=message.source,{name}=messageSource(message,s);const deliveries=(message.deliveries||[]).filter(item=>item.kind!=="user"),issues=message.issues||[];return `<article class="v2-message ${escape(source.kind)}">${sourceAvatar(message,s)}<div class="v2-message-main"><div class="v2-message-meta"><strong>${escape(name)}</strong><time>${dateMarkup(message.created_at)}</time></div><div class="message-recipients">${recipientLabels(message,s).map(label=>`<span>${escape(label)}</span>`).join("")}</div>${message.reply_to?`<div class="v2-muted">${uiText("↳ 关联原讨论", "↳ Original discussion")}</div>`:""}<div class="v2-bubble markdown">${markdown(message.content)}</div><div class="v2-message-foot"><span>${uiText("通知", "Notify")} ${deliveries.length} ${uiText("· 已读","· Read")} <span data-delivery-read-count="${escape(message.id)}">${deliveries.filter(item=>item.read_at).length}</span>${issues.length?languageLabel(" · 回执问题 "," · receipt issues: ")+issues.length:""}</span><button data-reply="${escape(message.id)}" ${uiAttr("title", "答复", "Reply")} ${uiAttr("aria-label", "答复", "Reply")}>${icon("reply")}</button><button data-receipt="${escape(message.id)}" ${uiAttr("title", "消息回执", "Message receipt")} ${uiAttr("aria-label", "消息回执", "Message receipt")}>${icon("list")}</button></div></div></article>`;}).join("")}`;
  for(const button of feed.querySelectorAll("[data-message-agent]"))button.onclick=()=>app.openAgent(button.dataset.messageAgent,{choose:true});
  for(const button of feed.querySelectorAll("[data-message-instance]"))button.onclick=()=>app.openInstance(button.dataset.messageInstance).catch(error=>notify(error.message,true));
  if(!active.hasOlder)$("#older-messages",feed)?.parentElement.remove();
  feed.querySelectorAll(".v2-message-foot").forEach((footer,index)=>{const stamp=document.createElement("span");stamp.className="v2-read-state";stamp.dataset.readPosition=String(active.records[index].position);stamp.dataset.readBoard=active.records[index].board_id;stamp.title=languageLabel("当前浏览器的用户阅读位置，与 Agent 阅读或工作完成分别记录。", "Your reading position in this browser is tracked separately from agent reads and task completion.");footer.append(stamp);});
  updateReadStamps();
  if(bottom)feed.scrollTop=feed.scrollHeight;else feed.scrollTop=scroll;
  for(const button of feed.querySelectorAll("[data-reply]"))button.onclick=()=>active.reply(active.records.find(value=>value.id===button.dataset.reply));
  for(const button of feed.querySelectorAll("[data-receipt]"))button.onclick=async()=>{try{const receipt=await rpc("messages.get",{message_id:button.dataset.receipt,project_id:s.project.id});modal(uiMessage("消息回执", "Message receipt"),element(`<div><pre class="v2-pre">${escape(JSON.stringify(receipt,null,2))}</pre></div>`));}catch(error){notify(error.message,true);}};
  if($("#older-messages"))$("#older-messages").onclick=async event=>{const view=active,control=event.currentTarget;control.disabled=true;try{const page=await rpc("messages.list",{session_id:view.session,project_id:view.project,order:"desc",before:view.records[0].position,limit:250});if(active!==view)return;if(!page.items.length){view.hasOlder=false;renderFeed(app);notify(uiMessage("已到最早的消息。", "You’ve reached the first message."));return;}view.records=page.items.reverse();view.hasOlder=page.cursor!=null;view.history=true;renderFeed(app);feed.scrollTop=0;const button=$("#new-messages");button.hidden=false;button.textContent=languageLabel("返回最新消息", "Jump to latest");}catch(error){notify(error.message,true);}finally{control.disabled=false;}};
}
function updateReadStamps(){
  if(!active)return;
  for(const stamp of document.querySelectorAll("[data-read-position]"))stamp.textContent=Number(stamp.dataset.readPosition)<=(active.readPositions[stamp.dataset.readBoard]||0)?languageLabel("我已读", "Read"):languageLabel("未标记已读", "Unread");
  const counts=new Map(active.records.map(message=>[message.id,(message.deliveries||[]).filter(item=>item.kind!=="user"&&item.read_at).length]));
  for(const count of document.querySelectorAll("[data-delivery-read-count]"))if(counts.has(count.dataset.deliveryReadCount))count.textContent=counts.get(count.dataset.deliveryReadCount);
}
async function markRead(app){
  if(!active||active.history||!active.records.length||app.state.page!=="chat"||document.visibilityState!=="visible"||$(".v2-dialog-backdrop,.modal-backdrop")||!$("#message-feed"))return;
  const view=active,position=view.records.at(-1).position;if(position<=view.lastMarked)return;view.lastMarked=position;
  try{const read=await rpc("messages.mark_read",{board_id:null,session_id:view.session,consumer_id:localStorage.getItem("oea-consumer"),position,project_id:view.project});view.readPositions=read.positions;if(active!==view)return;app.applyUnread(read.summary);updateReadStamps();const button=$("#new-messages");if(button)button.hidden=true;}
  catch(error){view.lastMarked=0;notify(error.message,true);}
}
export async function refreshChat(app){
  if(!active||active.session!==app.state.session?.id||!$("#message-feed"))return;
  const view=active;
  const page=await rpc("messages.list",{session_id:view.session,project_id:view.project,order:"desc",limit:100});
  if(active!==view||app.state.page!=="chat"||!$("#message-feed"))return;
  const latest=page.items[0]?.position||0,newMessage=latest>(view.latestPosition||0);
  if(newMessage){view.history=false;view.latestPosition=latest;view.records=page.items.reverse();view.hasOlder=page.cursor!=null;renderFeed(app,true);await markRead(app);}
  else{
    const changes=new Map(page.items.map(value=>[value.id,value]));view.records=view.records.map(value=>changes.get(value.id)||value);renderFeed(app);
    const unread=await rpc("messages.unread",{board_id:null,session_id:view.session,consumer_id:localStorage.getItem("oea-consumer"),project_id:view.project});
    if(active!==view||app.state.page!=="chat")return;view.readPositions=unread.positions;updateReadStamps();
    const button=$("#new-messages");button.hidden=!unread.count&&!view.history;button.textContent=view.history?languageLabel("返回最新消息", "Jump to latest"):unread.count+languageLabel(" 条未读消息"," unread messages");
  }
  let memberPage=await rpc("members.list",{session_id:view.session,project_id:view.project,limit:100});
  const members=[...memberPage.items];
  while(memberPage.cursor!=null){memberPage=await rpc("members.list",{session_id:view.session,project_id:view.project,cursor:memberPage.cursor,limit:100});members.push(...memberPage.items);}
  if(active!==view||app.state.session?.id!==view.session)return;
  app.state.externalMembers=members;
  view.updateTargets?.();const mode=$("#collaboration-mode");if(mode)mode.value=app.state.session.mode;
}
export function addInstance(app,{agentId=null,onCreated}={}){
  const s=app.state,session=s.session,page=s.page;
  if(!session){app.createSession();return;}
  const agents=s.agents.map(row=>row.definition).filter(agent=>agent.enabled&&(!agentId||agent.id===agentId));
  if(!agents.length){notify(uiMessage("当前没有可添加实例的 Agent。", "No agents are available for a new instance."),true);return;}
  const content=element(`<form><div class="field"><label for="instance-agent">Agent</label><select id="instance-agent" ${agentId?"disabled":""}>${agents.map(agent=>`<option value="${escape(agent.id)}">${escape(agent.name)}</option>`).join("")}</select></div><div class="field" data-instance-role hidden><label for="instance-role">${uiText("角色", "Role")}</label><select id="instance-role"><option value="main" ${uiOption("主 Agent", "Lead agent")}>${languageLabel("主 Agent", "Lead agent")}</option><option value="manager">manager</option></select></div><div class="field"><label for="instance-name">${uiText("实例名称", "Instance name")}</label><input id="instance-name" required maxlength="256" ${uiAttr("placeholder", "例如：文档审阅 01", "e.g. Document reviewer 01")}></div><p><button class="btn primary">${uiText("添加实例", "Add instance")}</button></p></form>`);
  const agent=$("#instance-agent",content),role=$("#instance-role",content),roleField=$("[data-instance-role]",content);
  const updateRole=()=>{
    roleField.hidden=session.mode!=="collaborative";
    const instances=s.instances.filter(item=>item.agent_id===agent.value);
    const managerOption=role.querySelector('option[value="manager"]');
    managerOption.disabled=!agents.find(item=>item.id===agent.value)?.manager||instances.filter(item=>item.role==="main").length<2||instances.some(item=>item.role==="manager");
    if(roleField.hidden||managerOption.disabled)role.value="main";
  };
  agent.onchange=updateRole;updateRole();
  const close=modal(uiMessage("添加工作实例", "Add work instance"),content);
  if(agentId)$("#instance-name",content).focus();
  content.onsubmit=async event=>{
    event.preventDefault();
    const button=$("button",content);if(button.disabled)return;button.disabled=true;
    try{await rpc("instances.create",{session_id:session.id,agent_id:agent.value,name:$("#instance-name",content).value,role:role.value});await close();
      if(s.session?.id===session.id&&s.page===page){await app.reloadInstances();if(s.session?.id===session.id&&s.page===page)await onCreated?.();}}
    catch(error){notify(error.message,true);}
    finally{button.disabled=false;}
  };
}
