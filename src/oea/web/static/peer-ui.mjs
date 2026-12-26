import { $, icon, escape as e, notify } from "./ui.mjs";
import { message, uiText as t, uiAttr } from "./preferences.mjs";

export const skeleton=()=>`<div class="peer-skeleton" role="status" ${uiAttr("aria-label","正在加载","Loading")}><i></i><i></i><i></i></div>`;
export const choices=(name,items,selected)=>`<div class="peer-choices">${items.map(([value,zh,en])=>`<label><input type="radio" name="${e(name)}" value="${e(value)}" ${selected===value?"checked":""}>${t(zh,en)}</label>`).join("")}</div>`;
export const checked=(root,name)=>[...root.querySelectorAll(`input[name="${name}"]:checked`)].map(i=>i.value);
export const deviceState=device=>device.online?["在线","Online"]:device.retry_attempt?["正在重连（第 {0} 次）","Reconnecting (Attempt {0} of 6)",device.retry_attempt]:({
  paused:["已主动断开","Disconnected"],blocked:["已拉黑","Blocked"],revoked:["已移除","Removed"],
  reconnecting:["重连中","Reconnecting"],connecting:["连接中","Connecting"],
})[device.state]||["离线","Offline"];
export function deviceBadge(device,interactive=false){
  if(!device?.peer_id)return "";
  let color=0;
  for(const char of device.peer_id)color=(color*31+char.codePointAt(0))%359;
  const tag=interactive?"button":"span";
  const tooltip=device.online&&device.path==="relay"?["加密中继","Encrypted relay"]:
    device.online&&device.path==="direct"?["局域网直连","Direct connection"]:deviceState(device);
  return `<${tag} class="peer-badge" ${interactive?'type="button" data-member-peer="'+e(device.peer_id)+'"':""} style="--device-hue:${color}" ${uiAttr("title",...tooltip)}>${icon(device.kind==="mobile"?"phone":"desktop")}${e(device.display_name)||t("协作设备","Team device")}<i class="${device.online?"live":device.state==="reconnecting"||device.retry_attempt?"retry":""}"></i></${tag}>`;
}

const failures={
  REVISION_CONFLICT:["内容已变化，请刷新后核对。","The content changed. Refresh to review it."],
  PERMISSION_DENIED:["当前没有此操作的权限。","You do not have permission to do that."],
  INVALID_REQUEST:["请检查填写的内容。","Check the information you entered."],
  PEER_OFFLINE:["对方设备已离线。","The other device is offline."],
  RELAY_UNAVAILABLE:["中继暂时不可用，请更换连接方式。","Relay unavailable. Choose another connection method."],
  NO_DIRECT_ADDRESS:["没有可用的直连地址，请检查局域网。","No direct connection available. Check your local network."],
  INVALID_INVITATION:["邀请无效或已过期，请重新获取。","Invalid or expired invitation. Request a fresh one."],
  NOT_FOUND:["内容已不可用，请刷新查看。","No longer available. Refresh to check."],
  UNCERTAIN:["连接中断，暂时无法确认结果。请先刷新查看。","Connection interrupted. Refresh to check the result before retrying."],
};
export function failure(error){
  if(error.name==="AbortError")return;
  notify(message(...(failures[error.code]||failures.UNCERTAIN)),true);
}

export async function action(button,work,success=["已更新","Updated"]){
  const group=button.closest("[data-lock]")||button;
  if(group.matches("[aria-busy=true]"))return;
  const controls=[button,...group.querySelectorAll("button,input,select,textarea")].filter(c=>!c.disabled);
  group.setAttribute("aria-busy","true");
  button.classList.add("peer-busy");
  controls.forEach(c=>c.disabled=true);
  try{
    await work();
    if(success)notify(message(...success));
  }catch(error){failure(error);}
  finally{
    group.removeAttribute("aria-busy");
    button.classList.remove("peer-busy");
    controls.forEach(c=>c.disabled=false);
  }
}

export const visibilityChoice=(value,tool=false)=>`<fieldset class="peer-field">
  <legend>${tool?t("使用范围","Who can use this"):t("可见范围","Visibility")}</legend>
  ${choices("visibility",tool?[["private","仅自己使用","Only me"],["shared","共享给已连接设备","Share with devices"]]:
    [["shared","共享（团队可见）","Shared (Team)"],["private","私密（仅自己可见）","Private (Only me)"]],value)}
</fieldset>`;

export function sharingFields(policy,devices,tool=false){
  const peers=devices.filter(p=>p.role!=="owner"&&!["blocked","revoked"].includes(p.state));
  return `${visibilityChoice(policy.visibility,tool)}
    <fieldset class="peer-field" data-scope ${tool||peers.length>=2?"":"hidden"}>
      <legend>${t("共享范围","Share with")}</legend>
      ${choices("share_scope",[["all_peers","全部已连接设备","All connected devices"],["selected_peers","仅指定设备可见","Only selected devices"],["exclude_peers","除指定设备外均可看","Everyone except selected"]],policy.share_scope||"all_peers")}
      <div data-selection>${peers.map(p=>`<label><input type="checkbox" name="peer_ids" value="${e(p.peer_id)}" ${policy.peer_ids?.includes(p.peer_id)?"checked":""}>${deviceBadge(p)}</label>`).join("")||t("尚未连接协作设备","No collaboration devices yet")}</div>
    </fieldset>
    ${tool?`<p>${t("获准设备可直接创建对话，在这台电脑的独立目录中工作，并遵守项目权限。","Authorized devices can create conversations directly. They run in separate folders here with access limited by project permissions.")}</p>`:
    `<label class="peer-toggle"><input type="checkbox" name="approval_required" ${policy.approval_required?"checked":""}>${t("别人修改时需我同意","Require my approval for changes")}</label>
    <p>${t("对方创建、修改或删除本项目中的 Agent 和其他内容时，会先发到你的收件箱等你确认。正常对话与运行不受影响。","Requests to create, edit or delete agents and other project content go to your inbox. Regular conversations and runs can continue.")}</p>`}`;
}

export function bindSharing(form,policy){
  const scope=$("[data-scope]",form), hidden=scope.hidden;
  const refresh=()=>{
    scope.hidden=hidden||form.elements.visibility.value==="private";
    $("[data-selection]",form).hidden=form.elements.share_scope.value==="all_peers";
  };
  form.onchange=refresh;
  refresh();
  return ()=>{
    const visibility=form.elements.visibility.value;
    const share_scope=form.elements.share_scope.value;
    const peer_ids=share_scope==="all_peers"?[]:hidden?(policy.peer_ids||[]):checked(form,"peer_ids");
    return {visibility,share_scope,peer_ids};
  };
}

const previewActions={
  command:["执行命令","Run command"],file:["修改文件","Update file"],input:["发送输入","Send input"],publish:["发布文件","Publish file"],
};

export function workspacePreview(item){
  const preview=item.preview;
  if(!preview)return t("对方助手正等待确认","An assistant is waiting for approval");
  const heading=previewActions[preview.kind]||["确认操作","Review action"];
  return `<span class="peer-operation"><strong>${t(...heading)}</strong>
    ${preview.target?`<span>${e(preview.target)}</span>`:""}
    ${preview.detail?`<code>${e(preview.detail)}</code>`:""}</span>`;
}

export function wakeFields(devices,policy={}){
  const scope=policy.wake_scope||"project_members";
  return `<strong>${t("允许谁呼叫","Who can call this agent")}</strong>
    ${choices("wake",[["project_members","群内成员均可呼叫","All group members"],["paired_peers","仅已连接设备","Paired devices only"],["host_only","仅项目负责人","Project owner only"]],scope)}
    <details><summary>${t("禁止下列设备呼叫","Block calls from selected devices")}</summary>
      ${devices.filter(d=>["active","paused"].includes(d.state)).map(d=>`<label><input type="checkbox" name="excluded" value="${e(d.peer_id)}" ${policy.excluded_peer_ids?.includes(d.peer_id)?"checked":""}>${deviceBadge(d)}</label>`).join("")}
    </details>`;
}

export function wakeSettings(form,policy={}){
  const exclusions=checked(form,"excluded");
  const displayed=new Set([...form.querySelectorAll('[name="excluded"]')].map(field=>field.value));
  for(const id of policy.excluded_peer_ids||[])if(!displayed.has(id))exclusions.push(id);
  return {wake_scope:form.elements.wake.value,excluded_peer_ids:exclusions};
}
