import { $, element, escape as e, icon, modal, notify, rpc } from "./ui.mjs";
import { label, message, uiAttr, uiOption, uiText as t } from "./preferences.mjs";
import { action, checked, failure, skeleton } from "./peer-ui.mjs";

const permissions=[
  ["write","写入项目文件","Write project files"],
  ["commands","执行命令","Run commands"],
  ["network","联网","Network access"]
];
const extensions=[
  ["plugins","插件","Plugins"],["mcp_servers","MCP 服务","MCP servers"],["skills","Skills","Skills"]
];
const effects={
  immediate:["立即生效","Immediately"],next_turn:["下次发送时生效","Next turn"],restart:["重启会话后生效","On restart"]
};
const fields={
  model:["模型","Model"],effort:["推理强度","Reasoning effort"],permission:["会话权限","Permissions"],
  reasoning_effort:["推理强度","Reasoning effort"],
  mode:["工作模式","Mode"],review:["审核方式","Review"],thought_level:["推理强度","Reasoning effort"],
  approval:["审核方式","Approval"],window:["上下文窗口","Context window"]
};

export function workspaceFields(catalog,selected){
  const active=selected||{};
  return `<fieldset class="peer-field"><legend>${t("工作环境","Workspace")}</legend>
    <div class="peer-row">${permissions.map(([id,zh,en])=>
      `<label><input type="checkbox" name="${id}" ${selected||!catalog[id]?"disabled":""} ${active[id]?"checked":""}>${t(zh,en)}</label>`
    ).join("")}</div></fieldset>
    ${extensions.map(([id,zh,en])=>{
      const items=catalog[id]||[],chosen=new Set(active[id]),stale=new Set(catalog.stale?.[id]);
      const missing=[...chosen].filter(value=>!items.some(row=>row.id===value));
      if(!items.length&&!missing.length)return "";
      return `<fieldset class="peer-field"><legend>${t(zh,en)}</legend>
        ${id==="mcp_servers"&&items.length?`<p data-network-required>${t("需允许联网","Network access required")}</p>`:""}
        <div data-selection>${items.map(row=>{
          const changed=stale.has(row.id),on=chosen.has(row.id)&&!changed;
          const network=id==="mcp_servers"||row.requires_network;
          return `<div class="peer-row">
            <label class="peer-space"><input type="checkbox" name="${id}" value="${e(row.id)}" ${on?"checked":""} ${network?"data-network":""}>${e(row.name)}${changed?`<span data-stale>${t("已更新，请重新选择","Updated, reselect to use")}</span>`:""}</label>
            <label data-required ${on?"":"hidden"}><input type="checkbox" name="required" value="${e(row.id)}" ${on&&active.required?.includes(row.id)?"checked":""} ${uiAttr("aria-label","必需 · {0}","Require {0}",row.name)}>${t("必需","Required")}</label>
          </div>`;
        }).join("")}${missing.length?t("已不可用（{0}）","Unavailable ({0})",missing.length):""}</div>
      </fieldset>`;
    }).join("")}`;
}

export function readWorkspace(form){
  return Object.fromEntries([
    ...permissions.map(([id])=>[id,form.elements[id].checked&&!form.elements[id].disabled]),
    ...extensions.map(([id])=>[id,checked(form,id)]),
    ["required",checked(form,"required")]
  ]);
}

export function workspaceDialog(project,device,product,link,start,disabled=[]){
  const body=element(`<form class="peer-form" data-lock>${skeleton()}</form>`);
  const close=modal(link?message("工作环境","Workspace"):message("新建 {0} 对话","New {0} conversation",product),body);
  const controller=new AbortController();
  close.onclose=()=>controller.abort();
  const scope={project_id:project.id,...(link?{link_id:link.id}:{})};
  const refresh=()=>rpc("peers.provider_workspace",scope,controller.signal).then(catalog=>{
    if(controller.signal.aborted)return;
    const selected=catalog.workspace;
    if(!selected&&catalog.has_folder===false){
      body.innerHTML=t("请先在项目设置中选择文件夹。","Choose a folder in project settings first.");
      return;
    }
    for(const key of ["network","commands"])if(disabled.includes(key))catalog[key]=false;
    const scope=disabled.includes("children")?t(" · 仅主会话"," · Main conversation only"):"";
    body.innerHTML=`<strong>${t("运行于 {0} · 工作于本机","Runs on {0} · Works on this computer",device)} · ${e(project.name)}${scope}</strong>
      ${selected?"":`<p>${t("对话和任务所需的文件片段、工具结果会发送给 {0} 上的程序及所选模型服务。","Messages, relevant file excerpts and tool results go to the app on {0} and the selected model service.",device)}</p>`}
      ${workspaceFields(catalog,selected)}
      <button class="btn primary" type="submit">${selected?icon("check")+t("保存","Save"):icon("chat")+t("新建对话","Start conversation")}</button>`;
    let intent=crypto.randomUUID().replaceAll("-","");
    const network=$("[data-network-required]",body);
    const save=$("button[type=submit]",body);
    function syncSave(){
      if(!selected)return;
      save.disabled=[...extensions.map(([id])=>id),"required"].every(id=>
        JSON.stringify(checked(body,id).sort())===JSON.stringify([...selected[id]].sort()))&&
        !Object.values(catalog.stale).some(items=>items.length);
    }
    function showRequired(input){
      const row=input.closest(".peer-row"),required=$("[data-required]",row),stale=$("[data-stale]",row);
      required.hidden=!input.checked;
      if(stale){
        stale.hidden=input.checked;
        if(input.checked)$("input",required).checked=selected.required.includes(input.value);
      }
      if(required.hidden)$("input",required).checked=false;
    }
    function syncNetwork(){
      const allowed=body.elements.network.checked;
      if(network)network.hidden=allowed;
      for(const input of body.querySelectorAll('[data-network]')){
        input.disabled=!allowed;
        if(input.disabled){input.checked=false;showRequired(input);}
      }
    }
    syncNetwork();
    syncSave();
    body.onchange=({target})=>{
      intent=crypto.randomUUID().replaceAll("-","");
      if(target===body.elements.network)syncNetwork();
      else if(extensions.some(([id])=>target.name===id))showRequired(target);
      syncSave();
    };
    body.onsubmit=event=>{
      event.preventDefault();
      if(save.disabled)return;
      const workspace=readWorkspace(body);
      action(save,async()=>{
        if(selected){
          for(const [flag] of permissions)delete workspace[flag];
          let result;
          try{
            result=await rpc("peers.provider_action",{link_id:link.id,action:"update_workspace",
              params:{expected_revision:catalog.workspace_revision,workspace},idempotency_key:intent},controller.signal);
          }catch(error){
            if(error.code!=="REVISION_CONFLICT")throw error;
            notify(message("工作环境已变化，请核对最新选项。","Workspace changed. Review the latest choices."),true);
            await refresh();
            return;
          }
          if(controller.signal.aborted)return;
          notify(message("已保存，新增工具和 Skills 将在下次发送时加载。","Saved. New tools and Skills load on the next turn."));
          await start(result,controller.signal);
        }else await start({workspace,idempotency_key:intent},controller.signal);
        close();
      },null);
    };
  }).catch(error=>{close();failure(error);});
  refresh();
  return close;
}

export function optionFields(view,allowed){
  return view.options.map((field,i)=>{
    const [zh,en]=fields[field.id]||[field.name,field.name];
    const editable=allowed&&field.editable&&field.choices.length;
    const current=field.choices.find(row=>row.id===field.value);
    const effective=current?.name||field.value;
    const follow=field.inherited&&effective?message("跟随原程序（{0}）","App default ({0})",effective):message("跟随原程序","Use app default");
    const note=!allowed?null:!field.editable?
      ["此选项只读","Read-only"]:effects[field.effect];
    return `<div class="peer-column"><label class="projection-option"><strong>${t(zh,en)}</strong>
      <select data-option="${i}" ${editable?"":"disabled"}>
        <option value="" ${uiOption(follow.zh,follow.en)} ${field.inherited?"selected":""}>${e(label(follow.zh,follow.en))}</option>
        ${!current&&effective&&!field.inherited?`<option selected disabled value="${e(field.value)}">${e(effective)}</option>`:""}
        ${field.choices.map(row=>`<option value="${e(row.id)}" ${!field.inherited&&row===current?"selected":""}>${e(row.name)}</option>`).join("")}
      </select></label>${note?`<p>${t(...note)}</p>`:""}</div>`;
  }).join("");
}

export function optionChanges(form,view){
  const changes=Object.create(null);
  for(const entry of form.querySelectorAll("select[data-option]")){
    const field=view.options[entry.dataset.option];
    if(!field.editable||entry.disabled)continue;
    const value=entry.value||null;
    if(value!==(field.inherited?null:field.value))changes[field.id]=value;
  }
  return changes;
}

export function settingsDialog(call,allowed){
  const body=element(`<form class="peer-form" data-lock>${skeleton()}</form>`);
  const close=modal(message("会话设置","Conversation settings"),body);
  const controller=new AbortController();
  const {signal}=controller;
  close.onclose=()=>controller.abort();
  function paint(view){
    if(signal.aborted)return;
    body.innerHTML=optionFields(view,allowed)||t("当前会话没有可用设置","No settings available for this conversation");
    if(!allowed){
      if(view.options.length)body.prepend(element(`<p>${t("运行设备未开放设置","Settings locked by the host")}</p>`));
      return;
    }
    if(!view.options.some(field=>field.editable&&field.choices.length))return;
    const save=element(`<button type="submit" class="btn primary" disabled>${icon("check")}${t("保存","Save")}</button>`);
    body.append(save);
    let intent;
    body.onchange=()=>{
      save.disabled=!Object.keys(optionChanges(body,view)).length;
      intent=crypto.randomUUID().replaceAll("-","");
    };
    body.onsubmit=event=>{
      event.preventDefault();
      if(save.disabled)return;
      const changes=optionChanges(body,view);
      action(save,async()=>{
        try{
          const result=await call("configure",{changes,expected_revision:view.revision},intent);
          if(signal.aborted)return;
          paint(result);
          notify(message("已应用到当前会话","Applied to this conversation"));
        }catch(error){
          if(signal.aborted) return;
          if(error.code==="REVISION_CONFLICT"){
            notify(message("设置已变化，请核对最新选项。","Settings changed. Review the latest options."),true);
          }else{
            failure(error);
          }
          await refresh();
        }
      },null);
    };
  }
  const refresh=()=>call("controls",{},null,signal).then(paint).catch(error=>{close();failure(error);});
  refresh();
  return close;
}
