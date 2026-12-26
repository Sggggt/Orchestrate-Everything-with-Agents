import { $, icon, element, escape as e, modal, rpc, dateMarkup } from "./ui.mjs";
import { message, uiText as t, uiAttr } from "./preferences.mjs";
import { action, checked, choices, deviceBadge, deviceState } from "./peer-ui.mjs";

const modes=[["default","自动（优先局域网直连）","Automatic (LAN first)"],["disabled","仅局域网直连","Local network only"],["custom","自建中继","Custom relay"]];
const roleOptions=[["owner","我的手机","My phone"],["peer","协作手机","Teammate’s phone"]];

function phoneAccess(projects,device={}){
  return `<fieldset class="peer-field" data-phone>
    <legend>${t("手机用途","Phone access")}</legend>
    ${choices("role",roleOptions,device.role||"owner")}
    <p data-owner>${t("本人使用，可看私密项目和审批收件箱。","Personal use, including private projects and approval requests.")}</p>
    <p data-peer>${t("仅限获准的共享项目。可在各项目的「多机协作」中设置共享范围。","Shared projects only. Choose access in each project’s Device collaboration settings.")}</p>
    <label><input type="checkbox" name="limited" ${device.allowed_projects?"checked":""} ${projects.length?"":"disabled"}>${t("只允许选中的项目","Limit access to selected projects")}</label>
    <p data-limited>${t("仅可查看和审批所选项目。不会显示其他电脑共享的项目、非项目私信或整机操作确认。","Only selected projects and their approvals are available. Other computers’ projects, direct messages and computer-wide approvals are hidden.")}</p>
    <div data-projects>${projects.map(p=>`<label><input type="checkbox" name="project" value="${e(p.id)}" ${device.allowed_projects?.includes(p.id)?"checked":""}>${e(p.name)}</label>`).join("")}</div>
  </fieldset>`;
}

function setupPhone(form){
  const draw=()=>{
    $("[data-owner]",form).hidden=form.elements.role.value!=="owner";
    $("[data-peer]",form).hidden=!$("[data-owner]",form).hidden;
    const personal=form.elements.role.value==="owner";
    form.elements.limited.parentElement.hidden=!personal;
    $("[data-projects]",form).hidden=!personal||!form.elements.limited.checked;
    $("[data-limited]",form).hidden=!form.elements.limited.checked||form.elements.role.value!=="owner";
    const mobile=!form.elements.kind||form.elements.kind.value==="mobile";
    $("button[type=submit]",form).disabled=mobile&&personal&&form.elements.limited.checked&&!checked(form,"project").length;
  };
  form.addEventListener("change",draw);
  draw();
  return ()=>({role:form.elements.role.value,project_ids:form.elements.role.value==="owner"&&form.elements.limited.checked?checked(form,"project"):null});
}

export function inviteDialog(app,join=false){
  const form=element(`<form class="peer-form" data-lock>
    ${choices("kind",[["desktop","连接电脑","Connect computer"],["mobile","添加手机","Add phone"]],"desktop")}
    <fieldset class="peer-field" data-desktop>
      ${choices("mode",[["invite","发出邀请","Invite"],["join","粘贴邀请","Use invitation"]],join?"join":"invite")}
      <div data-join>
        <label>${t("对方电脑的一次性邀请","One-time invitation from the other computer")}<textarea name="invitation" rows="3" spellcheck="false" autocomplete="off"></textarea></label>
        <strong class="mobile-pin" data-verification></strong>
        <label>${t("备注名（可选）","Nickname (optional)")}<input name="display_name" maxlength="80"></label>
      </div>
    </fieldset>
    ${phoneAccess(app.state.projects)}
    <fieldset class="peer-field" data-network>
      <legend>${t("连接方式","Connection mode")}</legend>${choices("relay",modes,"default")}
      <label hidden>${t("HTTPS 中继地址，每行一个，最多三个","HTTPS relay addresses, one per line, up to three")}<textarea name="urls" rows="3" spellcheck="false"></textarea></label>
    </fieldset>
    <button type="submit" class="btn primary"></button></form>`);
  const close=modal(message("添加设备","Add device"),form);
  const phone=setupPhone(form),fields=form.elements,submit=$("button[type=submit]",form);
  const update=()=>{
    const mobile=fields.kind.value==="mobile",accept=!mobile&&fields.mode.value==="join";
    $("[data-phone]",form).hidden=!mobile;
    $("[data-desktop]",form).hidden=mobile;
    $("[data-network]",form).hidden=accept;
    $("[data-join]",form).hidden=!accept;
    fields.invitation.required=accept;
    fields.urls.required=!accept&&fields.relay.value==="custom";
    fields.urls.parentElement.hidden=!fields.urls.required;
    submit.innerHTML=accept?t("请求连接","Request connection"):t("生成一次性邀请","Create one-time invitation");
  };
  fields.invitation.oninput=()=>{
    $("[data-verification]",form).textContent=fields.invitation.value.trim().match(/\|(\d{6})$/)?.[1]||"";
  };
  form.onchange=event=>{if(event.target.type==="radio")update();};
  update();
  form.onsubmit=event=>{
    event.preventDefault();
    const kind=fields.kind.value,join=kind==="desktop"&&fields.mode.value==="join";
    const params=join?{invitation:fields.invitation.value.trim(),display_name:fields.display_name.value.trim()}:
      {kind,...(kind==="mobile"?phone():{role:"peer"}),relay_mode:fields.relay.value,
        relay_urls:fields.relay.value==="custom"?fields.urls.value.split("\n").map(s=>s.trim()).filter(Boolean):[]};
    action(submit,async()=>{
      await rpc(join?"peers.connect":"peers.invite",params);
      close();
      if(app.state.page!=="devices")await app.navigate("devices");
      await app.refreshPeers();
    },join?["已请求连接，等待对方同意","Waiting for approval"]:["邀请已生成","Invitation created"]);
  };
}

function invitation(root,offer){
  root.innerHTML=`<article class="peer-card"><div class="peer-row">
    <strong>${t("核对码","Verification code")} <span class="mobile-pin">${e(offer.code)}</span></strong>
    <button class="btn" data-cancel>${t("停止邀请","Cancel invitation")}</button></div>
    <p>${t("邀请五分钟内有效。请核对六位数字，并在这里同意连接。","Check the six digits and approve here within five minutes.")}</p>
    <div class="mobile-pair">${offer.kind==="mobile"?`<canvas ${uiAttr("aria-label","配对二维码","Pairing QR code")}></canvas>`:""}
    <button class="btn primary" data-copy>${icon("copy")}${t("复制邀请","Copy invitation")}</button></div></article>`;
  $("[data-copy]",root).onclick=event=>action(event.currentTarget,()=>navigator.clipboard.writeText(offer.invitation),["已复制邀请","Invitation copied"]);
  const canvas=$("canvas",root);
  if(!canvas)return;
  const ctx=canvas.getContext("2d"),scale=Math.max(2,Math.floor(320/offer.matrix.length));
  canvas.width=canvas.height=offer.matrix.length*scale;
  ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle="#000";
  offer.matrix.forEach((row,y)=>[...row].forEach((bit,x)=>{
    if(bit==="1")ctx.fillRect(scale*x,scale*y,scale,scale);
  }));
}

function deviceCard(p,paused){
  const blocked=p.state==="blocked",active=p.state==="active";
  return `<article class="peer-card" data-device="${e(p.peer_id)}" data-lock>
    <div class="peer-row">
      ${deviceBadge(p)}<button class="icon-btn" data-update="rename" ${uiAttr("aria-label","修改备注","Rename")}>${icon("edit")}</button>
      <small>${t(...deviceState(p))}${p.last_seen_at?` · ${t("上次连接","Last connected")} ${dateMarkup(p.last_seen_at)}`:""}</small>
      ${blocked?`<button class="btn" data-update="unblock">${t("解除拉黑","Unblock")}</button>`:
        `<button class="btn" data-update="${active&&p.online?"pause":"connect"}" ${paused?"disabled":""}>${active&&p.online?t("断开","Disconnect"):t("重新连接","Reconnect")}</button>
         <details class="context-menu"><summary ${uiAttr("aria-label","更多操作","More options")}>${icon("more")}</summary><div class="context-menu-panel">
           ${p.kind==="mobile"?`<button data-update="scope">${t("调整手机权限","Phone access")}</button>`:
           `<button data-update="message">${t("发送消息","Send message")}</button><button data-update="projects">${t("查看共享项目","Shared projects")}</button>`}
           ${!p.online&&active?`<button data-update="pause">${t("主动断开","Disconnect")}</button>`:""}
           <button data-update="revoke">${t("移除设备","Remove device")}</button>
           <button data-update="block">${t("拉黑设备","Block device")}</button></div></details>`}
    </div>
  </article>`;
}

export function updateDevice(app,device,change,button){
  const peer_id=device.peer_id;
  const apply=async params=>{
    await rpc("peers.update",{peer_id,action:change,...params});
    await app.refreshPeers();
  };
  if(["pause","connect"].includes(change))return action(button,()=>apply({}),change==="pause"?["已主动断开","Disconnected"]:["已请求连接","Connection requested"]);
  const titles={rename:["修改备注","Rename"],scope:["手机权限","Phone access"],revoke:["移除设备","Remove device"],block:["拉黑设备","Block device"],unblock:["解除拉黑","Unblock"],message:["发送消息","Send message"]};
  const note=change==="block"?t("将断开连接并停止这台设备在所有群聊中的呼叫。","Disconnect this device and stop calls from it in every group."):
    t("以后连接需要重新配对。","Pair again to reconnect.");
  const form=element(`<form class="peer-form" data-lock>${deviceBadge(device)}
    ${change==="rename"?`<input required name="label" maxlength="80" value="${e(device.display_name)}">`:
      change==="scope"?phoneAccess(app.state.projects,device):
      change==="message"?`<textarea required name="content" rows="5" ${uiAttr("placeholder","输入协作消息","Write a message")}></textarea>`:`<p>${note}</p>`}
    <button type="submit" class="btn primary">${t(...(change==="rename"||change==="scope"?["保存","Save"]:titles[change]))}</button>
  </form>`);
  const close=modal(message(...titles[change]),form);
  const scope=change==="scope"?setupPhone(form):null;
  let key=crypto.randomUUID().replaceAll("-","");
  if(change==="message")form.elements.content.oninput=()=>{key=crypto.randomUUID().replaceAll("-","");};
  form.onsubmit=event=>{
    event.preventDefault();
    action($("button[type=submit]",form),async()=>{
      if(change==="message")await rpc("inbox.send",{peer_id,content:form.elements.content.value.trim(),idempotency_key:key});
      else await apply(scope?scope():change==="rename"?{display_name:form.elements.label.value.trim()}:change==="block"?{display_name:device.display_name}:{});
      close();
    },change==="message"?["消息已提交","Message submitted"]:["已更新","Updated"]);
  };
}

export function renderDevices(app,root,tools){
  const {items,paused,pending,invitation:offer,connecting}=app.state.peerList;
  const names=new Map([...root.querySelectorAll("[data-confirm]")].map(card=>[card.dataset.confirm,$("[data-name]",card).value]));
  const expanded=new Set([...root.querySelectorAll("[data-device] details[open]")].map(el=>el.closest("[data-device]").dataset.device));
  const visible=!!root.querySelector("[data-blocked][open]");
  const groups=[
    [t("协作电脑","Computers"),p=>p.kind==="desktop"],
    [t("我的手机","My phones"),p=>p.kind==="mobile"&&p.role==="owner"],
    [t("协作手机","Teammates’ phones"),p=>p.kind==="mobile"&&p.role==="peer"],
  ];
  const active=items.filter(p=>!["blocked","revoked"].includes(p.state));
  const blocked=items.filter(p=>p.state==="blocked");
  root.innerHTML=`<section class="peer-page">
    <div class="peer-row"><h1>${t("已连接设备","Connected devices")}</h1>
      <button class="btn" aria-pressed="${paused}" data-pause>${icon("power")}${paused?t("恢复全部连接","Resume all connections"):t("暂停全部连接","Pause all connections")}</button>
      <button class="btn primary" data-add ${paused||offer||pending.length?"disabled":""}>${icon("plus")}${t("添加设备","Add device")}</button></div>
    ${paused?`<p class="peer-banner">${t("所有连接已暂停。恢复前不会接受新的连接。","All connections are paused. New connections are disabled.")}</p>`:""}
    ${connecting?.length?`<p class="peer-banner">${t("正在连接，等待对方确认…","Connecting, waiting for approval…")}</p>`:""}
    <div data-invitation></div>
    ${pending.map(request=>`<article class="peer-card waiting" data-lock data-confirm="${e(request.request_id)}">
      <strong>${t("新设备请求连接","New device wants to connect")}</strong> ${deviceBadge(request)}
      <label>${t("备注名（可选）","Nickname (optional)")}<input data-name type="text" maxlength="80" value="${e(names.get(request.request_id))}" placeholder="${e(request.display_name)}"></label>
      <div class="peer-row"><button class="btn primary" data-accept>${t("同意连接","Approve")}</button><button class="btn" data-decline>${t("拒绝","Decline")}</button></div>
    </article>`).join("")}
    ${groups.map(([title,match])=>{
      const group=active.filter(match);
      return group.length?`<section><h2>${title}</h2>${group.map(p=>deviceCard(p,paused)).join("")}</section>`:"";
    }).join("")}
    ${!active.length&&!offer&&!pending.length?`<div class="peer-empty">${icon("desktop")}${t("添加电脑或手机，开始共享项目。","Add a computer or phone to share projects.")}</div>`:""}
    <button class="btn" data-tools>${icon("plug")}${t("第三方工具共享","Tool sharing")}</button>
    <details data-blocked ${visible?"open":""}><summary>${t("黑名单","Blocked devices")} · ${blocked.length}</summary>${blocked.map(p=>deviceCard(p,paused)).join("")}</details>
  </section>`;
  for(const details of root.querySelectorAll("[data-device] details"))details.open=expanded.has(details.closest("[data-device]").dataset.device);
  if(offer){
    invitation($("[data-invitation]",root),offer);
    $("[data-cancel]",root).onclick=event=>action(event.currentTarget,async()=>{await rpc("peers.cancel");await app.refreshPeers();});
  }
  $("[data-add]",root).onclick=()=>inviteDialog(app);
  $("[data-pause]",root).onclick=event=>action(event.currentTarget,async()=>{await rpc("peers.pause_all",{paused:!paused});await app.refreshPeers();});
  $("[data-tools]",root).onclick=tools;
  for(const button of root.querySelectorAll("[data-accept],[data-decline]")){
    button.onclick=()=>action(button,async()=>{
      const card=button.closest("[data-confirm]"),approve=button.hasAttribute("data-accept");
      await rpc("peers.confirm",{request_id:card.dataset.confirm,approve,display_name:approve?$("[data-name]",card).value.trim():""});
      await app.refreshPeers();
    });
  }
  for(const button of root.querySelectorAll("[data-update]")){
    button.onclick=()=>{
      const device=items.find(p=>p.peer_id===button.closest("[data-device]").dataset.device);
      if(button.dataset.update==="projects")return app.showSharedProjects(device);
      updateDevice(app,device,button.dataset.update,button);
    };
  }
}
