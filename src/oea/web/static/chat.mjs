import { messageArrived } from "./motion.mjs";
import { memberDialog, groupMembers } from "./peer-project.mjs";
import { conversationCounts, conversationStatus, conversationStatuses, receiptNotice } from "./chat-receipts.mjs";
import { action, deviceBadge } from "./peer-ui.mjs";
import { watchEarlier, atLatest, captureReader, mergeMessages } from "./history-window.mjs";
import { showProjection } from "./peer-provider.mjs";
import { productIcon, providerCall, openProvider } from "./provider-tabs.mjs";
import { $, dateMarkup, escape, icon, iconButton, rpc, element, modal, notify, empty } from "./ui.mjs";
import { message as uiMessage, uiOption, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import { markdown } from "./markdown.mjs";
import { mentionTargets,externalJoinInstruction,conversationLabel,deliveryPlan } from "./chat-targets.mjs";

import { attachImages, imageLinks } from "./composer-images.mjs";
import { showProviders } from "./provider-tabs.mjs";

const drafts=new Map();let active=null;
function draft(session){if(!drafts.has(session))drafts.set(session,{content:"",board_id:null,recipients:[],notifyOnly:false,reply:null,key:crypto.randomUUID()});return drafts.get(session);}
const nearBottom=atLatest;
export function disposeChat(){if(active?.onVisible){document.removeEventListener("oea-language-change",active.updateTargets);document.removeEventListener("visibilitychange",active.onReturn);document.removeEventListener("visibilitychange",active.onVisible);document.removeEventListener("oea-modal-close",active.onVisible);}active=null;}
const productMap=items=>new Map(items.flatMap(p=>[p.id,p.name].map(k=>[k.toLowerCase(),p])));
export async function refreshChatProducts(app){
  const view=active;
  if(!view)return;
  const products=await providerCall("list",{project_id:view.project});
  if(view!==active||app.state.page!=="chat")return;
  app.state.chatProducts=productMap(products.items);
  view.updateTargets();
  const records=new Map(view.records.map(row=>[row.id,row]));
  for(const avatar of document.querySelectorAll("#message-feed .v2-message.external > .v2-avatar")){
    const row=records.get(avatar.parentElement.dataset.id);
    if(row)avatar.replaceWith(element(sourceAvatar(row,app.state)));
  }
}
export async function renderChat(app,root){
  disposeChat();
  const s=app.state;if(!s.session){root.innerHTML=empty(uiMessage("暂无会话", "No sessions yet"),"",`<button class="btn primary" id="create-session">${uiText("新建会话", "New session")}</button>`);$("#create-session").onclick=app.createSession;active=null;return;}
  const sessionId=s.session.id,projectId=s.project.id,d=draft(sessionId);
  let [products,boardPage,memberPage]=await Promise.all([providerCall("list",{project_id:projectId}),rpc("boards.list",{project_id:projectId,session_id:sessionId,limit:100}),rpc("members.list",{project_id:projectId,session_id:sessionId,limit:100})]);
  const externalMembers=[...memberPage.items];
  while(memberPage.cursor!=null){memberPage=await rpc("members.list",{project_id:projectId,session_id:sessionId,cursor:memberPage.cursor,limit:100});externalMembers.push(...memberPage.items);}
  let general=boardPage.items.find(board=>board.scope==="session");
  while(!general&&boardPage.cursor!=null){boardPage=await rpc("boards.list",{project_id:projectId,session_id:sessionId,cursor:boardPage.cursor,limit:100});general=boardPage.items.find(board=>board.scope==="session");}
  if(s.session?.id!==sessionId||s.project?.id!==projectId||s.page!=="chat")return;
  s.externalMembers=externalMembers;
  s.chatProducts=productMap(products.items);
  d.board_id=d.reply?.board_id||general?.id;
  root.className="panel-page collaboration-page";
  root.innerHTML=`<div class="v2-actions chat-controls">${s.peerList?.items?.length||externalMembers.some(m=>m.peer_id)?`<button class="btn" id="peer-members">${icon("desktop")}${uiText("协作成员","Team members")}</button>`:""}<button id="other-agents" class="btn">${uiText("外部智能体","Other agents")}</button><label class="sr-only" for="collaboration-mode">${uiText("协作模式", "Collaboration mode")}</label><select id="collaboration-mode"><option value="direct" ${uiOption("直接管理", "Direct management")}>${languageLabel("直接管理", "Direct management")}</option><option value="collaborative" ${uiOption("分工协作", "Coordinated")}>${languageLabel("分工协作", "Coordinated")}</option></select><button class="icon-btn" id="add-instance" ${uiAttr("title", "新建对话", "Add instance")} ${uiAttr("aria-label", "新建对话", "Add instance")}>${icon("plus")}</button></div><section class="v2-chat"><div id="message-feed" class="conversation group-conversation v2-feed" role="log" ${uiAttr("aria-label", "群聊消息", "Group messages")}></div><button id="new-messages" class="v2-new-messages" hidden></button><form id="group-composer" class="composer v2-composer"><div id="reply-strip"></div>
    <div id="send-preview" role="status" hidden></div>
    <div id="recipient-chips" ${uiAttr("aria-label", "收件人", "Recipients")}></div>
    <label class="sr-only" for="message-content">${uiText("消息正文", "Message")}</label>
    <textarea id="message-content" maxlength="65536" ${uiAttr("placeholder", "写消息，输入 @ 选择收件人…", "Write a message. Type @ to select a recipient…")}></textarea>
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
  $("#collaboration-mode").onchange=async event=>{try{s.session=await rpc("sessions.set_mode",{session_id:s.session.id,mode:event.target.value,expected_epoch:s.session.epoch});updateTargets();notify(uiMessage("协作方式已更新。", "Collaboration mode updated. Accepted work is preserved."));}catch(error){event.target.value=s.session.mode;notify(error.message,true);}};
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
    if(d.reply?.private||!choices.some(item=>item.value===value&&!item.disabled))return;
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
    const renderTarget=item=>{
      const product=s.chatProducts.get(item.provider);
      return `<button type="button" value="${escape(item.value)}" title="${escape(item.title)}" ${item.disabled?'disabled aria-disabled="true"':""}>${product?.logo?productIcon(product):icon(item.kind)}<span>${escape(item.label)}</span>${deviceBadge(deviceInfo(s,item.device))}</button>`;
    };
    const external=matches.filter(item=>item.value.startsWith("external:"));
    const others=matches.filter(item=>item.value!=="all"&&!item.value.startsWith("external:"));
    let options=matches.filter(item=>item.value==="all").map(renderTarget).join("");
    if(external.length||!term){
      options+=`<h3>${languageLabel("外部智能体","External agents")}</h3>`;
      options+=external.length?external.map(renderTarget).join(""):`<div class="no-recipients">${languageLabel("尚无外部智能体 加入本群","No external agents have joined this chat")}</div>`;
      if(external.some(item=>item.disabled))options+=`<p class="no-recipients">${uiText("离线时仍可留言，但暂时无法唤醒对方。","You can leave a message while they’re offline. They can’t respond immediately.")}</p>`;
      options+=`<button type="button" data-copy-join>${icon("link")}<span>${languageLabel("复制邀请","Copy join instructions")}</span></button>`;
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
    if(menu.hidden)openPicker();
    else if(!menu.hasAttribute("aria-busy"))showPicker(match[1]);
  }
  menu.onclick=async event=>{
    const button=event.target.closest("button");if(!button||button.disabled)return;
    if(button.hasAttribute("data-copy-join")){
      await copyJoin(s);
      return;
    }
    selectRecipient(button.value);
  };
  async function openPicker(){
    // A login can change while the chat is idle. Refresh once per opening,
    // keeping the current search term if the user keeps typing.
    const view=active;
    menu.hidden=false;
    menu.setAttribute("aria-busy","true");
    menu.innerHTML=`<div class="no-recipients">${uiText("正在读取成员…","Loading members…")}</div>`;
    picker.setAttribute("aria-expanded","true");
    try{
      await refreshMembers(app);
      if(view===active&&!menu.hidden&&!token&&document.activeElement===picker)menu.querySelector("button:not(:disabled)")?.focus();
    }catch(error){
      if(view===active){closePicker();notify(error.message,true);}
    }finally{menu.removeAttribute("aria-busy");}
  }
  picker.onclick=()=>{if(menu.hidden){token=null;openPicker();}else closePicker();};
  const members=$("#peer-members",root);
  if(members)members.onclick=()=>groupMembers(app,()=>renderChat(app,root));
  $("#other-agents",root).onclick=()=>showProviders(app);
  const photos=attachImages(composer,input,picker,d,projectId,sessionId);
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
  watchEarlier($("#message-feed"),()=>$("#older-messages",root),()=>active?.records[0]?.position);
  $("#new-messages").onclick=()=>loadLatest(app);
  $("#message-feed").addEventListener("scroll",()=>{if(active&&nearBottom($("#message-feed"))){if(active.history)loadLatest(app,false);else markRead(app);}},{passive:true});
  $(".v2-composer").onsubmit=async event=>{
    event.preventDefault();
    const button=composer.querySelector("button[type=submit]");
    if(button.disabled||d.uploading||(!d.content.trim()&&!d.images.length))return;
    const sentKey=d.key;
    closePicker();button.disabled=true;
    try{
      const plan=deliveryPlan(d.recipients,d.notifyOnly,d.reply?.owner);
      const spec={board_id:d.board_id,content:d.content||"[图片]",image_ids:d.images.map(image=>image.id),idempotency_key:d.key,...plan.spec};
      if(d.reply)spec.reply_to=d.reply.id;
      const receipt=await rpc("messages.send",{spec});
      if(d.key===sentKey){
        photos.clear();
        d.content="";d.recipients=[];d.reply=null;d.board_id=general?.id;d.notifyOnly=false;d.key=crypto.randomUUID();
        if(composer.isConnected){input.value="";updateReply();}
      }
      if(composer.isConnected){
        const counts=conversationCounts(receipt.issues);
        if(receipt.issues?.some(issue=>issue.reason==="WORK_NOT_ACCEPTED"))notify(uiMessage("已保存，部分成员未能接收任务。", "Message saved. Some recipients did not accept work. See the receipt."));
        else if(counts.issues)notify(uiMessage("已保存，请查看送达详情。", "Message saved. See the receipt for the outcome."));
        else if(receipt.issues?.length)notify(receiptNotice(counts));
        await loadLatest(app);
      }
    }catch(error){notify(error.message,true);}finally{button.disabled=false;}
  };
  function updateTargets(){
    choices=mentionTargets(s);
    const targets=choices.filter(item=>item.value!=="all"&&!item.disabled);
    const counts=new Map();
    for(const item of targets)counts.set(item.label,(counts.get(item.label)||0)+1);
    for(const item of targets)if(counts.get(item.label)>1)item.label+=" · "+(item.disambiguator||item.title);
    const valid=new Set(targets.map(item=>item.value)), recipients=d.recipients.filter(value=>valid.has(value));
    if(recipients.length!==d.recipients.length){d.recipients=recipients;d.key=crypto.randomUUID();}
    updateChips();
    if(!menu.hidden)showPicker(token?.text.slice(1)||"");
  }
  function updatePreview(){
    const {local,external,request}=deliveryPlan(d.recipients,d.notifyOnly,d.reply?.owner);
    const scope=d.reply?.private?uiText("私聊 · {0}","Private · {0}",d.reply.name):uiText("群内可见","Visible to the group");
    const effects=[];
    if(request)effects.push(uiText("请 {0} 位成员处理，可能产生费用","Request work from {0} local members. May start runs and use their budgets.",local));
    else if(local)effects.push(uiText("仅通知 {0} 位成员","Notify {0} local members without starting work",local));
    if(external)effects.push(d.notifyOnly
      ?uiText("仅通知 {0} 位外部成员","Notify {0} external members without waking a conversation",external)
      :uiText("请 {0} 位外部成员处理","Request work from {0} external members. May wake supported signed-in conversations.",external));
    preview.hidden=effects.length===0;
    preview.innerHTML=preview.hidden?"":[scope,...effects].join(" · ");
    $(".send-modes",composer).hidden=!local&&!external;
    notifyOnly.setAttribute("aria-pressed",String(d.notifyOnly));
    requestWork.setAttribute("aria-pressed",String(!d.notifyOnly));
    $("button[type=submit] span",composer).innerHTML=request||external&&!d.notifyOnly?uiText("发送请求","Send request"):
      local||external?uiText("发送通知","Notify"):uiText("发送留言","Post");
  }
  function updateChips(){
    updatePreview();
    picker.disabled=!!d.reply?.private;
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
  document.addEventListener("oea-language-change",updateTargets);
  active.reply=async message=>{d.reply={id:message.id,board_id:message.board_id,private:message.board?.scope==="inbox",owner:message.board?.inbox_owner_id||message.board?.owner_instance_id,name:message.board?.owner_name,excerpt:message.content.slice(0,90)};d.board_id=message.board_id;d.key=crypto.randomUUID();updateReply();$("#message-content").focus();};
  updateTargets();updateReply();
  const saved=s.groupReader;
  s.groupReader=null;
  if(saved&&saved.session===sessionId&&saved.project===projectId){
    Object.assign(active,saved);
    renderFeed(app);
    $("#message-feed").scrollTop=saved.top;
    await refreshChat(app);
  }else await loadLatest(app);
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
    return `@${name}（${reason==="RECIPIENT_AMBIGUOUS"?languageLabel("请选择对话", "Choose an instance"):reason==="SESSION_REQUIRED"?languageLabel("请选择对话", "Choose a session instance"):languageLabel("未送达", "Undelivered")}）`;
  });
  return [message.board?.scope==="inbox"?languageLabel("私聊", "Private chat"):languageLabel("群聊", "Group chat"),...[...recipients].map(([id,value])=>"@"+(conversationLabel(state.instances.find(item=>item.id===id)?.name||value.name||id))+(value.workIssue?languageLabel(`（未启动 · ${value.workIssue}）`,` (not started · ${value.workIssue})`):value.failed?languageLabel("（未送达）", " (undelivered)"):"")),...unresolved];
}
export function messageSource(message,state){
  const source=message.source,instance=state.instances.find(value=>value.id===source.instance_id);
  const name=source.kind==="external"&&source.registration_no?(source.product||source.name||languageLabel("外部智能体","External Agent"))+" #"+source.registration_no:source.kind==="user"?languageLabel("你", "You"):source.name||instance?.name||state.agents.find(row=>row.definition.id===source.agent_id)?.definition.name||(source.kind==="external"?languageLabel("外部智能体","External Agent"):"Agent");
  return {name:conversationLabel(source.peer_id?source.name||source.display_name||name:name),agentId:source.agent_id||instance?.agent_id,instanceId:source.instance_id,kind:source.kind};
}
function deviceInfo(s,source){
  if(!source?.peer_id)return null;
  return s.peerList?.items?.find(p=>p.peer_id===source.peer_id)||{...source,online:source.status==="online",display_name:source.device_name||source.display_name||source.name};
}
function sourceAvatar(message,state){
  const source=messageSource(message,state);
  const product=source.kind==="external"&&state.chatProducts?.get(message.source.product?.toLowerCase());
  const avatar=product?.logo?productIcon(product):escape(source.name.slice(0,1));
  const style=`v2-avatar ${escape(source.kind)}${product?.logo?" has-logo":""}`;
  if(source.kind==="user"&&!message.source.peer_id)return `<span class="${style}">${avatar}</span>`;
  return `<button type="button" class="${style}" data-message-target="${escape(message.id)}"
    ${uiAttr("aria-label","打开 {0} 的会话","Open conversation with {0}",source.name)}>${avatar}</button>`;
}

async function openTarget(app,button){
  const s=app.state,view=active;
  if(!view)return;
  const row=view.records.find(row=>row.id===button.dataset.messageTarget);
  if(!row)return;
  const scope={project_id:view.project,session_id:view.session};
  const result=await rpc("messages.open_target",{...scope,message_id:row.id});
  if(active!==view)return;
  const feed=$("#message-feed");
  if(!nearBottom(feed))s.groupReader={...scope,session:view.session,project:view.project,top:feed.scrollTop,
    records:view.records,hasOlder:view.hasOlder,latestPosition:view.latestPosition,history:view.history};
  if(result.kind==="instance")return app.openInstance(result.id);
  if(result.kind==="provider"){
    const tool=s.chatProducts.get(result.provider.toLowerCase());
    if(tool&&result.login_id)return openProvider(app,tool,{...result,title:result.name,logged_in:true});
    return showProviders(app,result.provider);
  }
  if(result.kind==="projected"){
    const page=await rpc("peers.projected_providers",scope);
    if(active!==view)return;
    const link=page.items.find(link=>link.id===result.id);
    if(link)return showProjection(app,link);
  }
  s.groupReader=null;
  const device=deviceInfo(s,result.peer_id?result:row.source);
  return memberDialog(app,{...device,name:result.name||row.source.name},()=>{
    if(active===view)view.reply(row);
  });
}

export function deliverySummary(message){
  const deliveries=(message.deliveries||[]).filter(item=>item.kind!=="user"), issues=message.issues||[];
  const queued=deliveries.filter(d=>d.status==="queued_offline").length;
  const accepted=new Set(deliveries.map(d=>d.run_id).filter(Boolean)).size;
  const status=[uiText("已保存","Saved")];
  if(queued)status.push(uiText("离线待送达 {0}","Queued offline {0}",queued));
  if(deliveries.length>queued){
    status.push(uiText("已送达 {0}","Delivered {0}",deliveries.length-queued),
      `${uiText("已读","Read")} <span data-delivery-read-count="${escape(message.id)}">${deliveries.filter(item=>item.read_at!=null).length}</span>/${deliveries.length-queued}`);
    if(accepted)status.push(uiText("关联任务 {0}","Linked runs {0}",accepted));
    else if(message.notify_only)status.push(uiText("仅通知","Notify only"));
  }
  const counts=conversationCounts(issues);
  status.push(...conversationStatuses(counts));
  if(counts.issues)status.push(`<strong>${uiText("送达异常 {0}","Receipt issues {0}",counts.issues)}</strong>`);
  const hints=deliveries.map(item=>[conversationLabel(item.instance_name||item.name),item.read_at?new Date(item.read_at).toLocaleString():languageLabel("未读","Unread")].join(" · "));
  return `<span title="${escape(hints.join("\n"))}">${status.join(" · ")}</span>`;
}
export function receiptDetails(receipt){
  const recipients=(receipt.deliveries||[]).filter(d=>d.kind!=="user");
  const outcomes=new Map((receipt.issues||[]).map(issue=>[issue.target,issue.reason]));
  const rows=recipients.map(d=>{
    const recipient=conversationLabel(d.instance_name||d.name||languageLabel("群成员","Group member"));
    const name=d.registration_no?recipient+" #"+d.registration_no:recipient;
    const reason=outcomes.get(d.member_id||d.instance_id);
    const state=d.status==="queued_offline"?uiText("离线待送达","Queued offline"):
      d.read_at!=null?uiText("已读","Read"):uiText("已送达","Delivered");
    const detail=conversationStatus(reason)||(reason==="WORK_NOT_ACCEPTED"?uiText("工作未接受","Work not accepted"):"");
    const parts=reason==="WAKE_EXTERNAL"?[detail]:[state,detail];
    return `<dt>${escape(name)}</dt><dd>${parts.filter(Boolean).join(" · ")}</dd>`;
  });
  return `<div class="v2-message-foot">${deliverySummary(receipt)}</div>`+
    (rows.length?`<dl class="v2-kv">${rows.join("")}</dl>`:"");
}
function applyLatest(view,page){
  const rows=page.items.slice().reverse();
  const overlap=rows.length&&view.records.some(row=>row.id===rows[0].id);
  if(!overlap||view.records[0]?.id===rows[0]?.id)view.hasOlder=page.cursor!=null;
  view.records=overlap?mergeMessages(view.records,rows):rows;
  view.latestPosition=rows.at(-1)?.position||0;
  view.history=false;
}
async function loadLatest(app,jump=true){if(!active||app.state.page!=="chat"||!$("#message-feed"))return;const view=active;const page=await rpc("messages.list",{session_id:view.session,project_id:view.project,order:"desc",limit:100});if(active!==view||app.state.page!=="chat")return;if(!jump&&!nearBottom($("#message-feed")))return;applyLatest(view,page);renderFeed(app,true);await markRead(app);}
const starters=[
  ["交叉评审","Review a change","请分别评审当前改动，标明文件、行号和复现条件，再核对彼此的结论。","Review the current changes independently. Cite files, lines and reproduction steps, then compare findings."],
  ["方案比较","Compare designs","请给出两种实现方式，比较成本、风险和可验证的验收条件，最后列出分歧。","Compare two approaches by cost, risk and acceptance checks. List any remaining disagreements."],
  ["一起协作","Pair clients","请由一位成员梳理当前项目的启动步骤，另一位核对依赖和遗漏，最后给出一份简明指南。","Have one agent outline the startup steps and another check dependencies and gaps. Produce a concise guide."],
  ["离线检查","Offline readiness","请只读检查本地运行需要哪些外部服务，标出断网后仍可用的功能和验证方法。","Identify external dependencies without making changes. List features available offline and how to verify them."],
  ["项目规范","Project conventions","请从项目公开文档提取开发规范，整理成可复用的 Skill 草稿，逐条附上依据。","Turn the public project conventions into a reusable Skill draft and cite the source for each rule."]
];
function starterPanel(){
  return empty(uiMessage("开始协作","Start collaborating"),"",`
    <div class="chat-starters">
      <button class="btn" data-clients>${uiText("检查连接","Check local clients")}</button>
      <button class="btn primary" data-copy-join>${uiText("复制邀请","Copy join instructions")}</button>
      <p data-detected role="status"></p>
      ${starters.map(([zh,en],i)=>`<button class="btn small" data-starter="${i}">${uiText(zh,en)}</button>`).join("")}
    </div>`);
}
async function copyJoin(s){
  try{await navigator.clipboard.writeText(externalJoinInstruction(s));notify(uiMessage("已复制邀请，发给对方即可。","Join instructions copied. Send them to the external Agent you want to join."));}
  catch{notify(uiMessage("未能复制邀请。","Could not copy the join instructions."),true);}
}
function renderFeed(app,bottom=false){const feed=$("#message-feed");if(!feed||!active)return;const restore=bottom?null:captureReader(feed,".v2-message");const s=app.state;
  const latest=active.records.at(-1)?.id??null,prior=active.visibleTail;
  active.visibleTail=latest;
  if(!active.records.length){
    active.rendered=new Map();
    feed.innerHTML=starterPanel();
  }else{
    const old=active.rendered||new Map(), rendered=new Map();
    if(!old.size)feed.replaceChildren();
    if(active.hasOlder&&!$("#older-messages",feed)){
      feed.prepend(element(`<p><button class="btn" id="older-messages">${uiText("更早消息","Earlier messages")}</button></p>`));
    }
    let cursor=feed.querySelector("article.v2-message");
    for(const message of active.records){
      const {source,id,content}=message;
      const name=messageSource(message,s).name;
      const meta=`${sourceAvatar(message,s)}<div class="v2-message-main">
        <div class="v2-message-meta"><strong>${escape(name)}</strong>${deviceBadge(deviceInfo(s,source),true)}<time>${dateMarkup(message.created_at)}</time></div>
        <div class="message-recipients">${recipientLabels(message,s).map(label=>`<span>${escape(label)}</span>`).join("")}</div>
        ${message.reply_to?`<div class="v2-muted">${uiText("↳ 关联原讨论","↳ Original discussion")}</div>`:""}
        <div class="v2-bubble markdown"></div><div class="v2-message-foot">${deliverySummary(message)}
        <button data-reply="${escape(id)}" ${uiAttr("title","回复","Reply")} ${uiAttr("aria-label","回复","Reply")}>${icon("reply")}</button>
        <button data-receipt="${escape(id)}" ${uiAttr("title","送达详情","Delivery details")} ${uiAttr("aria-label","送达详情","Delivery details")}>${icon("list")}</button>
        <span class="v2-read-state" data-read-position="${message.position}" data-read-board="${escape(message.board_id)}"></span></div></div>`;
      const images=imageLinks(source.image_ids,s.project.id);
      let entry=old.get(id);
      if(!entry||entry.meta!==meta||entry.content!==content||entry.images!==images){
        const node=element(`<article data-id="${escape(id)}" class="v2-message ${escape(source.kind)}">${meta}</article>`);
        const bubble=$(".v2-bubble",node);
        // A delivery change should never reparse Markdown, math or image previews.
        if(entry&&entry.content===content&&entry.images===images)bubble.replaceWith($(".v2-bubble",entry.node));
        else bubble.innerHTML=images+markdown(content);
        const peer=$("[data-member-peer]",node);
        if(peer)peer.onclick=()=>memberDialog(app,deviceInfo(s,source));
        if(entry?.node===cursor)cursor=cursor.nextElementSibling;
        entry?.node.remove();
        entry={node,meta,images,content};
      }
      if(entry.node===cursor)cursor=cursor.nextElementSibling;
      else feed.insertBefore(entry.node,cursor);
      rendered.set(id,entry);
    }
    for(const [id,entry] of old)if(!rendered.has(id))entry.node.remove();
    active.rendered=rendered;
    if(bottom&&latest&&prior!==undefined&&latest!==prior)messageArrived(rendered.get(latest)?.node);
  }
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
      const clients=result.map(name=>escape(name));
      $("[data-detected]",feed).innerHTML=clients.length
        ?uiText("检测到 {0}。请在客户端确认登录，并启用 OEA 插件。","Found {0}. Sign in and enable the OEA plugin in the client.",clients.join(" / "))
        :uiText("未找到本机客户端。可先添加一位智能体。","No local clients found. You can add an agent instead.");
    }catch{notify(uiMessage("检测失败，请重试。","Could not check the computer. Try again."),true);}
    finally{detect.disabled=false;}
  };
  feed.onclick=event=>{
    const button=event.target.closest("[data-message-target]");
    if(button)action(button,()=>openTarget(app,button),null);
  };
  if(!active.hasOlder)$("#older-messages",feed)?.parentElement.remove();
  updateReadStamps();
  if(bottom)feed.scrollTop=feed.scrollHeight;else restore();
  for(const button of feed.querySelectorAll("[data-reply]"))button.onclick=()=>active.reply(active.records.find(value=>value.id===button.dataset.reply));
  for(const button of feed.querySelectorAll("[data-receipt]"))button.onclick=async()=>{
    const view=active,id=button.dataset.receipt;
    try{
      const receipt=await rpc("messages.get",{message_id:id,project_id:view.project});
      if(view!==active)return;
      const body=element(`<div>${receiptDetails(receipt)}</div>`);
      view.receipt={id,body};
      modal(uiMessage("送达详情","Message receipt"),body).onclose=()=>{view.receipt=null;};
    }catch(error){notify(error.message,true);}
  };
  const previous=$("#older-messages",feed);
  if(previous){
    previous.disabled=!!active.loadingOlder;
    previous.onclick=async()=>{
      const view=active;
      if(!view||view.loadingOlder||!view.hasOlder)return;
      view.loadingOlder=previous.disabled=true;
      const before=view.records[0].position;
      try{
        const page=await rpc("messages.list",{session_id:view.session,project_id:view.project,order:"desc",before,limit:250});
        if(active!==view||view.records[0]?.position!==before)return;

        view.records=mergeMessages(page.items.reverse(),view.records);
        view.hasOlder=page.cursor!=null&&view.records[0].position<before;
        renderFeed(app);
      }catch(error){notify(error.message,true);}
      finally{
        view.loadingOlder=false;
        const button=$("#older-messages",feed);
        if(button)button.disabled=false;
      }
    };
  }
}
function updateReadStamps(){
  if(!active)return;
  for(const stamp of document.querySelectorAll("[data-read-position]"))stamp.textContent=Number(stamp.dataset.readPosition)<=(active.readPositions[stamp.dataset.readBoard]||0)?languageLabel("我已读", "Read"):languageLabel("未读", "Unread");
  const counts=new Map(active.records.map(message=>[message.id,(message.deliveries||[]).filter(item=>item.kind!=="user"&&item.read_at!=null).length]));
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
  if(view.receipt){
    const row=page.items.find(item=>item.id===view.receipt.id);
    if(row)view.receipt.body.innerHTML=receiptDetails(row);
  }
  const latest=page.items[0]?.position||0,newMessage=latest>(view.latestPosition||0);
  if(newMessage&&!view.history&&nearBottom($("#message-feed"))){applyLatest(view,page);renderFeed(app,true);await markRead(app);}
  else{
    const changes=new Map(page.items.map(value=>[value.id,value]));view.records=view.records.map(value=>changes.get(value.id)||value);renderFeed(app);if(newMessage)view.history=true;
    const unread=await rpc("messages.unread",{board_id:null,session_id:view.session,consumer_id:localStorage.getItem("oea-consumer"),project_id:view.project});
    if(active!==view||app.state.page!=="chat")return;view.readPositions=unread.positions;updateReadStamps();
    const button=$("#new-messages");button.hidden=!unread.count&&!view.history;button.textContent=view.history?languageLabel("返回最新消息", "Jump to latest"):unread.count+languageLabel(" 条未读消息"," unread messages");
  }
  await refreshMembers(app);
}
async function refreshMembers(app){
  const view=active;
  if(!view||app.state.page!=="chat"||app.state.session?.id!==view.session)return;
  const request=view.memberRequest=Symbol();
  let memberPage=await rpc("members.list",{session_id:view.session,project_id:view.project,limit:100});
  const members=[...memberPage.items];
  while(memberPage.cursor!=null){memberPage=await rpc("members.list",{session_id:view.session,project_id:view.project,cursor:memberPage.cursor,limit:100});members.push(...memberPage.items);}
  if(active!==view||view.memberRequest!==request||app.state.session?.id!==view.session)return;
  app.state.externalMembers=members;
  view.updateTargets?.();const mode=$("#collaboration-mode");if(mode)mode.value=app.state.session.mode;
}
export function addInstance(app,{agentId=null,onCreated}={}){
  const s=app.state,session=s.session,page=s.page;
  if(!session){app.createSession();return;}
  const agents=s.agents.map(row=>row.definition).filter(agent=>agent.enabled&&(!agentId||agent.id===agentId));
  if(!agents.length){notify(uiMessage("暂无可用智能体。", "No agents are available for a new instance."),true);return;}
  const content=element(`<form><div class="field"><label for="instance-agent">${uiText("智能体","Agent")}</label><select id="instance-agent" ${agentId?"disabled":""}>${agents.map(agent=>`<option value="${escape(agent.id)}">${escape(agent.name)}</option>`).join("")}</select></div><div class="field" data-instance-role hidden><label for="instance-role">${uiText("角色", "Role")}</label><select id="instance-role"><option value="main" ${uiOption("执行者", "Lead agent")}>${languageLabel("执行者", "Lead agent")}</option><option value="manager" ${uiOption("负责人","Coordinator")}>${languageLabel("负责人","Coordinator")}</option></select></div><div class="field"><label for="instance-name">${uiText("对话名称", "Chat name")}</label><input id="instance-name" required maxlength="256" ${uiAttr("placeholder", "例如：文档审阅 01", "e.g. Document reviewer 01")}></div><footer class="dialog-footer"><button class="btn primary">${uiText("创建", "Create")}</button></footer></form>`);
  const agent=$("#instance-agent",content),role=$("#instance-role",content),roleField=$("[data-instance-role]",content);
  const updateRole=()=>{
    roleField.hidden=session.mode!=="collaborative";
    const instances=s.instances.filter(item=>item.agent_id===agent.value);
    const managerOption=role.querySelector('option[value="manager"]');
    managerOption.disabled=!agents.find(item=>item.id===agent.value)?.manager||instances.filter(item=>item.role==="main").length<2||instances.some(item=>item.role==="manager");
    if(roleField.hidden||managerOption.disabled)role.value="main";
  };
  agent.onchange=updateRole;updateRole();
  const close=modal(uiMessage("新建对话", "New chat"),content);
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
