import { $, dateMarkup, escape, icon, iconButton, rpc, element, modal, notify, empty } from "./ui.mjs";
import { message as uiMessage, uiOption, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import { markdown } from "./markdown.mjs";
import { mentionTargets,externalJoinInstruction,conversationLabel,deliveryPlan } from "./chat-targets.mjs";

const drafts=new Map();let active=null;
function draft(session){if(!drafts.has(session))drafts.set(session,{content:"",board_id:null,recipients:[],notifyOnly:false,reply:null,key:crypto.randomUUID()});return drafts.get(session);}
const nearBottom=feed=>feed.scrollHeight-feed.scrollTop-feed.clientHeight<90;
export function disposeChat(){if(active?.onVisible){document.removeEventListener("visibilitychange",active.onReturn);document.removeEventListener("visibilitychange",active.onVisible);document.removeEventListener("oea-modal-close",active.onVisible);}active=null;}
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
  root.innerHTML=`<div class="page-heading"><div><h1>${uiText("协作群聊", "Group chat")}</h1></div><div class="v2-actions"><label class="sr-only" for="collaboration-mode">${uiText("协作模式", "Collaboration mode")}</label><select id="collaboration-mode"><option value="direct" ${uiOption("直接管理", "Direct management")}>${languageLabel("直接管理", "Direct management")}</option><option value="collaborative" ${uiOption("manager 协作", "Manager coordination")}>${languageLabel("manager 协作", "Manager coordination")}</option></select><button class="icon-btn" id="add-instance" ${uiAttr("title", "添加实例", "Add instance")} ${uiAttr("aria-label", "添加实例", "Add instance")}>${icon("plus")}</button></div></div><div id="members" class="chat-members" ${uiAttr("aria-label","群聊成员","Room members")}></div><section class="v2-chat"><div id="message-feed" class="conversation group-conversation v2-feed" role="log" ${uiAttr("aria-label", "群聊消息", "Group messages")}></div><button id="new-messages" class="v2-new-messages" hidden></button><form id="group-composer" class="composer v2-composer"><div id="reply-strip"></div>
    <div id="send-preview" role="status"></div>
    <div id="recipient-chips" ${uiAttr("aria-label", "收件人", "Recipients")}></div>
    <label class="sr-only" for="message-content">${uiText("消息正文", "Message")}</label>
    <textarea id="message-content" maxlength="65536" ${uiAttr("placeholder", "写消息，输入 @ 选择收件人…", "Write a message. Type @ to select a recipient…")} required></textarea>
    <div class="v2-compose-bottom"><div class="recipient-picker">
      <button type="button" class="icon-btn mention-button" id="message-target" aria-expanded="false" aria-controls="recipient-menu" ${uiAttr("title", "选择收件人", "Choose recipients")} ${uiAttr("aria-label", "选择收件人", "Choose recipients")}>@</button>
      <div id="recipient-menu" ${uiAttr("aria-label", "收件人", "Recipients")} hidden></div>
    </div><div class="compose-actions">
      <div class="send-modes" role="group" ${uiAttr("aria-label","投递方式","Delivery mode")} hidden>
        <button type="button" id="request-work">${uiText("请求处理","Request work")}</button>
        <button type="button" id="notify-only">${uiText("仅通知","Notify only")}</button>
      </div>
      <button type="submit" class="btn primary" aria-describedby="send-preview">${icon("send")}<span></span></button></div></div></form></section>`;
  active={app,session:s.session.id,project:s.project.id,records:[],history:false,lastMarked:0,readPositions:{}};
  active.onVisible=()=>{if(document.visibilityState==="visible"&&app.state.page==="chat"&&nearBottom($("#message-feed")))markRead(app);};
  active.onReturn=()=>{if(document.visibilityState==="visible")refreshMembers(app).catch(error=>notify(error.message,true));};
  document.addEventListener("visibilitychange",active.onReturn);
  document.addEventListener("visibilitychange",active.onVisible);document.addEventListener("oea-modal-close",active.onVisible);
  $("#collaboration-mode").value=s.session.mode;
  $("#collaboration-mode").onchange=async event=>{try{s.session=await rpc("sessions.set_mode",{session_id:s.session.id,mode:event.target.value,expected_epoch:s.session.epoch});updateTargets();notify(uiMessage("协作模式已更新，已接受的实例工作保留。", "Collaboration mode updated. Accepted work is preserved."));}catch(error){event.target.value=s.session.mode;notify(error.message,true);}};
  $("#add-instance").onclick=()=>addInstance(app,{onCreated:()=>renderChat(app,$("#page"))});
  const composer=$("#group-composer"), input=$("#message-content"), picker=$("#message-target"), menu=$("#recipient-menu");
  const notifyOnly=$("#notify-only"), requestWork=$("#request-work"), preview=$("#send-preview");
  let choices=[], token=null;
  function closePicker(){
    menu.hidden=true;
    picker.setAttribute("aria-expanded","false");
    token=null;
  }
  function selectRecipient(value){
    if(d.reply?.private)return;
    const ids=value==="all"?choices.filter(item=>item.kind==="terminal").map(item=>item.value):[value];
    d.recipients=[...new Set([...d.recipients,...ids])];
    if(token && token.text===input.value.slice(token.start,token.end)){
      input.setRangeText("",token.start,token.end,"start");
      d.content=input.value;
    }
    d.key=crypto.randomUUID();
    closePicker();updateChips();input.focus();
  }
  function showPicker(query=""){
    const term=query.toLocaleLowerCase();
    const matches=choices.filter(item=>[item.label,item.value,...(item.mentionNames||[])].join(" ").toLocaleLowerCase().includes(term));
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
    if(d.reply?.private||!match||end!==input.selectionEnd){closePicker();return;}
    token={start:end-match[1].length-1,end,text:match[0].slice(-match[1].length-1)};
    showPicker(match[1]);
  }
  menu.onclick=async event=>{
    const button=event.target.closest("button");if(!button)return;
    if(button.hasAttribute("data-copy-join")){
      await copyJoin(s);
      return;
    }
    selectRecipient(button.value);
  };
  picker.onclick=()=>{if(menu.hidden){token=null;showPicker();menu.querySelector("button:not(:disabled)")?.focus();}else closePicker();};
  composer.addEventListener("focusout",event=>{if(!composer.contains(event.relatedTarget))closePicker();});
  composer.addEventListener("keydown",event=>{
    if(event.isComposing||menu.hidden)return;
    if(event.key==="Escape"){event.preventDefault();closePicker();input.focus();return;}
    const buttons=[...menu.querySelectorAll("button[value]:not(:disabled)")];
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
  for(const mode of [notifyOnly,requestWork])mode.onclick=()=>{
    d.notifyOnly=mode===notifyOnly; d.key=crypto.randomUUID(); updatePreview();
  };
  $("#new-messages").onclick=()=>loadLatest(app);
  $("#message-feed").addEventListener("scroll",()=>{if(active&&!active.history&&nearBottom($("#message-feed")))markRead(app);},{passive:true});
  $(".v2-composer").onsubmit=async event=>{
    event.preventDefault();
    const button=composer.querySelector("button[type=submit]");
    if(button.disabled||!d.content.trim())return;
    const sentKey=d.key;
    closePicker();button.disabled=true;
    try{
      const plan=deliveryPlan(d.recipients,d.notifyOnly,d.reply?.owner);
      const spec={board_id:d.board_id,content:d.content,idempotency_key:d.key,...plan.spec};
      if(d.reply)spec.reply_to=d.reply.id;
      const receipt=await rpc("messages.send",{spec});
      if(d.key===sentKey){
        d.content="";d.recipients=[];d.reply=null;d.board_id=general?.id;d.notifyOnly=false;d.key=crypto.randomUUID();
        if(composer.isConnected){input.value="";updateReply();}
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
    for(const item of targets)counts.set(item.label,(counts.get(item.label)||0)+1);
    for(const item of targets)if(counts.get(item.label)>1)item.label+=" · "+(item.disambiguator||item.title);
    const valid=new Set(targets.map(item=>item.value)), recipients=d.recipients.filter(value=>valid.has(value));
    if(recipients.length!==d.recipients.length){d.recipients=recipients;d.key=crypto.randomUUID();}
    updateChips();renderMembers(app,choices,selectRecipient);
    if(!menu.hidden)showPicker(token?.text.slice(1)||"");
  }
  function updatePreview(){
    const {local,external,request}=deliveryPlan(d.recipients,d.notifyOnly,d.reply?.owner);
    const scope=d.reply?.private?uiText("私聊 · {0}","Private · {0}",d.reply.name):uiText("群内可见","Visible to the group");
    const effects=[];
    if(request)effects.push(uiText("请求 {0} 位本地成员处理，可能启动任务并消耗运行预算","Request work from {0} local members. May start runs and use their budgets.",local));
    else if(local)effects.push(uiText("仅通知 {0} 位本地成员，不启动任务","Notify {0} local members without starting work",local));
    if(external)effects.push(uiText("仅通知 {0} 位外部成员，不启动客户端","Notify {0} external members without launching clients",external));
    if(!local&&!external)effects.push(uiText("无定向通知，正文中的 @ 不会投递","No recipients. Typed @ text does not deliver notifications."));
    preview.innerHTML=[scope,...effects].join(" · ");
    $(".send-modes",composer).hidden=!local;
    notifyOnly.setAttribute("aria-pressed",String(d.notifyOnly));
    requestWork.setAttribute("aria-pressed",String(!d.notifyOnly));
    $("button[type=submit] span",composer).innerHTML=request?uiText("发送请求","Send request"):
      local||external?uiText("发送通知","Notify"):uiText("发送留言","Post");
  }
  function updateChips(){
    updatePreview();
    picker.disabled=!!d.reply?.private;
    $("#members").inert=picker.disabled;
    const chips=$("#recipient-chips");
    chips.hidden=picker.disabled;
    chips.innerHTML=d.recipients.map((value,index)=>{
      const name=choices.find(item=>item.value===value)?.label||value;
      return `<button type="button" data-remove-target="${index}" ${uiAttr("title","移除 {0}","Remove {0}",name)} ${uiAttr("aria-label","移除 {0}","Remove {0}",name)}><span>@${escape(name)}</span>${icon("close")}</button>`;
    }).join("");
    chips.onclick=event=>{
      const button=event.target.closest("[data-remove-target]");if(!button)return;
      d.recipients.splice(Number(button.dataset.removeTarget),1);d.key=crypto.randomUUID();updateChips();
    };
  }
  function updateReply(){updateChips();$("#reply-strip").innerHTML=d.reply?`<div class="v2-reply-strip"><span>${d.reply.private?uiText("回复私聊", "Reply privately"):uiText("回复", "Reply")}：${escape(d.reply.excerpt)}</span><button type="button" id="cancel-reply" ${uiAttr("aria-label", "取消回复", "Cancel reply")}>${icon("close")}</button></div>`:"";if(d.reply)$("#cancel-reply").onclick=()=>{d.reply=null;d.board_id=general?.id;d.key=crypto.randomUUID();updateReply();};}
  active.updateTargets=updateTargets;
  active.reply=async message=>{d.reply={id:message.id,board_id:message.board_id,private:message.board?.scope==="inbox",owner:message.board?.inbox_owner_id||message.board?.owner_instance_id,name:message.board?.owner_name,excerpt:message.content.slice(0,90)};d.board_id=message.board_id;d.key=crypto.randomUUID();updateReply();$("#message-content").focus();};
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
function renderMembers(app,choices,select){
  const s=app.state;
  const root=$("#members"); if(!root)return;
  const targets=new Map(choices.map(item=>[item.value,item]));
  function member(id,name,status,available,tip){
    const choice=targets.get(id);
    return `<button type="button" data-member="${escape(id)}" ${!choice||choice.disabled?"disabled":""}
       ${uiAttr("title",...tip)}><i class="dot ${available?"online":""}"></i>${escape(name)}<small>${uiText(...status)}</small></button>`;
  }
  const local=s.instances.filter(i=>i.purpose==="work"&&!i.removed_at&&i.session_id===s.session.id).map(i=>{
    const id=i.role==="manager"?"agent:"+i.agent_id:i.id;
    const available=targets.has(id);
    return member(id,targets.get(id)?.label||conversationLabel(i.name),
      !available?["不可用","Unavailable"]:i.active_run_id?["忙碌","Busy"]:["空闲","Idle"],available,
      available?["添加为收件人，可请求处理或仅通知","Add recipient for work or notification"]:["无法投递","Unavailable for delivery"]);
  });
  const external=s.externalMembers.filter(m=>m.left_at==null).map(m=>member("external:"+m.id,
    m.name+" #"+m.registration_no,m.logged_in?["已登录","Signed in"]:["离线","Offline"],m.logged_in,
    ["外部成员仅收通知，离线仍可收件","External members receive notifications only, including when offline"]));
  root.innerHTML=[...local,...external].join("")+(external.length?`<button type="button" data-refresh-members
    ${uiAttr("title","刷新外部成员登录状态","Refresh external member sign-ins")}
    ${uiAttr("aria-label","刷新外部成员登录状态","Refresh external member sign-ins")}>${icon("refresh")}</button>`:"");
  const refresh=$("[data-refresh-members]",root);
  if(refresh)refresh.onclick=async()=>{
    refresh.disabled=true;
    try{await refreshMembers(app);}catch(error){notify(error.message,true);}
    finally{refresh.disabled=false;}
  };
  root.hidden=!root.childElementCount;
  root.onclick=event=>{const button=event.target.closest("[data-member]");if(button)select(button.dataset.member);};
}
function deliverySummary(message){
  const deliveries=(message.deliveries||[]).filter(item=>item.kind!=="user"), issues=message.issues||[];
  const accepted=new Set(deliveries.map(d=>d.run_id).filter(Boolean)).size;
  const status=[uiText("已保存","Saved")];
  if(deliveries.length){
    status.push(uiText("已送达 {0}","Delivered {0}",deliveries.length),
      `${uiText("已读","Read")} <span data-delivery-read-count="${escape(message.id)}">${deliveries.filter(item=>item.read_at).length}</span>/${deliveries.length}`);
    if(accepted)status.push(uiText("关联任务 {0}","Linked runs {0}",accepted));
    else if(message.notify_only)status.push(uiText("仅通知","Notify only"));
  }
  if(issues.length)status.push(`<strong>${uiText("回执问题 {0}","Receipt issues {0}",issues.length)}</strong>`);
  const hints=deliveries.map(item=>[item.instance_name||item.name,item.read_at?new Date(item.read_at).toLocaleString():languageLabel("未读","Unread")].join(" · "));
  return `<span title="${escape(hints.join("\n"))}">${status.join(" · ")}</span>`;
}
async function loadLatest(app){if(!active||app.state.page!=="chat"||!$("#message-feed"))return;const view=active;const page=await rpc("messages.list",{session_id:view.session,project_id:view.project,order:"desc",limit:100});if(active!==view||app.state.page!=="chat")return;view.latestPosition=page.items[0]?.position||0;view.records=page.items.reverse();view.hasOlder=page.cursor!=null;view.history=false;renderFeed(app,true);await markRead(app);}
const starters=[
  ["交叉评审","Review a change","请分别评审当前改动，标明文件、行号和复现条件，再核对彼此的结论。","Review the current changes independently. Cite files, lines and reproduction steps, then compare findings."],
  ["方案比较","Compare designs","请给出两种实现方式，比较成本、风险和可验证的验收条件，最后列出分歧。","Compare two approaches by cost, risk and acceptance checks. List any remaining disagreements."],
  ["跨客户端协作","Pair clients","请由一位成员梳理当前项目的启动步骤，另一位核对依赖和遗漏，最后给出一份简明指南。","Have one teammate outline the startup steps and another check dependencies and gaps. Produce a concise guide."],
  ["离线检查","Offline readiness","请只读检查本地运行需要哪些外部服务，标出断网后仍可用的功能和验证方法。","Identify external dependencies without making changes. List features available offline and how to verify them."],
  ["项目规范","Project conventions","请从项目公开文档提取开发规范，整理成可复用的 Skill 草稿，逐条附上依据。","Turn the public project conventions into a reusable Skill draft and cite the source for each rule."]
];
function starterPanel(){
  return empty(uiMessage("开始协作","Start collaborating"),"",`
    <div class="chat-starters">
      <p>${uiText("已登录的外部客户端可通过 OEA 插件入群，无需在这里另填模型密钥。","Join through the OEA plugin in a signed-in client without adding a model key here.")}</p>
      <button class="btn" data-clients>${uiText("检测本机客户端","Check local clients")}</button>
      <button class="btn primary" data-copy-join>${uiText("复制入群指令","Copy join instructions")}</button>
      <p data-detected role="status"></p>
      <p>${uiText("选一个场景填入草稿，再选择收件人。","Pick a draft to edit, then select recipients.")}</p>
      ${starters.map(([zh,en],i)=>`<button class="btn small" data-starter="${i}">${uiText(zh,en)}</button>`).join("")}
    </div>`);
}
async function copyJoin(s){
  try{await navigator.clipboard.writeText(externalJoinInstruction(s));notify(uiMessage("入群指令已复制，请发给要加入本群的外部 Agent。","Join instructions copied. Send them to the external Agent you want to join."));}
  catch{notify(uiMessage("未能复制入群指令。","Could not copy the join instructions."),true);}
}
function renderFeed(app,bottom=false){const feed=$("#message-feed");if(!feed||!active)return;const scroll=feed.scrollTop;const s=app.state;
  feed.innerHTML=`${active.records.length?`<p><button class="btn" id="older-messages">${uiText("查看更早消息", "View earlier messages")}</button></p>`:starterPanel()}${active.records.map(message=>{const source=message.source,{name}=messageSource(message,s);return `<article class="v2-message ${escape(source.kind)}">${sourceAvatar(message,s)}<div class="v2-message-main"><div class="v2-message-meta"><strong>${escape(name)}</strong><time>${dateMarkup(message.created_at)}</time></div><div class="message-recipients">${recipientLabels(message,s).map(label=>`<span>${escape(label)}</span>`).join("")}</div>${message.reply_to?`<div class="v2-muted">${uiText("↳ 关联原讨论", "↳ Original discussion")}</div>`:""}<div class="v2-bubble markdown">${markdown(message.content)}</div><div class="v2-message-foot">${deliverySummary(message)}<button data-reply="${escape(message.id)}" ${uiAttr("title", "答复", "Reply")} ${uiAttr("aria-label", "答复", "Reply")}>${icon("reply")}</button><button data-receipt="${escape(message.id)}" ${uiAttr("title", "消息回执", "Message receipt")} ${uiAttr("aria-label", "消息回执", "Message receipt")}>${icon("list")}</button></div></div></article>`;}).join("")}`;
  for(const button of feed.querySelectorAll("[data-starter]"))button.onclick=()=>{
    const input=$("#message-content"), task=starters[Number(button.dataset.starter)];
    input.value+=(input.value?"\n":"")+languageLabel(task[2],task[3]);
    input.dispatchEvent(new Event("input"));input.focus();
  };
  const invite=$("[data-copy-join]",feed);
  if(invite)invite.onclick=()=>copyJoin(s);
  const detect=$("[data-clients]",feed);
  if(detect)detect.onclick=async()=>{
    detect.disabled=true;
    try{
      const reply=await fetch("/api/ui/mobile/clients");
      if(!reply.ok)throw Error();
      const {result}=await reply.json();
      const clients=result.map(id=>id==="codex"?"Codex":"Antigravity");
      $("[data-detected]",feed).innerHTML=clients.length
        ?uiText("检测到 {0}。请在客户端确认登录，并启用 OEA 插件。","Found {0}. Sign in and enable the OEA plugin in the client.",clients.join(" / "))
        :uiText("未找到本机客户端。可先添加一位队友。","No local clients found. You can add a teammate instead.");
    }catch{notify(uiMessage("检测失败，请重试。","Could not check the computer. Try again."),true);}
    finally{detect.disabled=false;}
  };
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
  if(newMessage&&!view.history&&nearBottom($("#message-feed"))){view.history=false;view.latestPosition=latest;view.records=page.items.reverse();view.hasOlder=page.cursor!=null;renderFeed(app,true);await markRead(app);}
  else{
    const changes=new Map(page.items.map(value=>[value.id,value]));view.records=view.records.map(value=>changes.get(value.id)||value);renderFeed(app);
    const unread=await rpc("messages.unread",{board_id:null,session_id:view.session,consumer_id:localStorage.getItem("oea-consumer"),project_id:view.project});
    if(active!==view||app.state.page!=="chat")return;view.readPositions=unread.positions;updateReadStamps();
    const button=$("#new-messages");button.hidden=!unread.count&&!view.history;button.textContent=view.history?languageLabel("返回最新消息", "Jump to latest"):unread.count+languageLabel(" 条未读消息"," unread messages");
  }
  await refreshMembers(app);
}
async function refreshMembers(app){
  const view=active;
  if(!view||app.state.page!=="chat"||app.state.session?.id!==view.session)return;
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
