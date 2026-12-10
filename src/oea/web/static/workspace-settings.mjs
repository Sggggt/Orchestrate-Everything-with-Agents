import { icon, modal, notify, rpc } from "./ui.mjs";
import { uiText, label, message as uiMessage } from "./preferences.mjs";
import { pickPath } from "./file-picker.mjs";
import { downloadBlob } from "./browser-files.mjs";

export const newWorkspaceSettings = () => ({read_scope:"host",environment_mode:"host",network:"allow",write_scope:"configured"});

function chooseTomlFile() {
  return new Promise(resolve=>{const input=document.createElement("input");input.type="file";input.accept=".toml,text/plain";input.hidden=true;
    const finish=file=>{input.remove();resolve(file);};input.addEventListener("change",()=>finish(input.files?.[0]||null),{once:true});input.addEventListener("cancel",()=>finish(null),{once:true});document.body.append(input);input.click();});
}

export async function openWorkspaceConfiguration({get,set,kind="workspace",changed=()=>{},call=rpc,choose=chooseTomlFile,download=downloadBlob,show=modal,report=notify}) {
  try {
    const rendered=await call("configuration.render",{kind,value:structuredClone(get()||{})});
    const form=document.createElement("form"),field=document.createElement("label"),input=document.createElement("textarea");field.className="field";field.textContent="config.toml";input.rows=18;input.spellcheck=false;input.dataset.workspaceToml="";input.value=rendered.content;field.append(input);form.append(field);
    const actions=document.createElement("div");actions.className="v2-actions";form.append(actions);
    const button=(target,key,zh,en)=>{const value=document.createElement("button");value.type="button";value.className="btn btn-small";value.dataset[key]="";value.innerHTML=uiText(zh,en);target.append(value);return value;};
    const imported=button(actions,"importToml","导入 TOML","Import TOML"),exported=button(actions,"downloadToml","下载 config.toml","Download config.toml"),footer=document.createElement("footer");footer.className="dialog-footer";form.append(footer);
    const apply=button(footer,"applyToml","载入设置草稿","Load into settings draft");apply.type="submit";apply.className="primary";
    const close=show(uiMessage("工作环境配置文件","Workspace configuration file"),form);
    imported.onclick=async()=>{try{const file=await choose();if(file)input.value=await file.text();}catch(error){report(error.message,true);}};
    exported.onclick=()=>download(new Blob([input.value],{type:"application/toml;charset=utf-8"}),rendered.filename||"config.toml");
    form.onsubmit=async event=>{event.preventDefault();apply.disabled=true;try{const parsed=await call("configuration.parse",{kind,content:input.value});set(parsed.value);changed();close();}catch(error){report(error.message,true);}finally{apply.disabled=false;}};
    return form;
  } catch(error) {report(error.message,true);}
}

export function renderWorkspaceSettings({get,set,project={},changed=()=>{},onConfigure,onProjectFolder,pick=pickPath}) {
  const section=document.createElement("section"); section.className="schema-object workspace-settings";
  const heading=document.createElement("div"); heading.className="v2-heading";
  const title=document.createElement("h3"); title.innerHTML=uiText("工作环境","Workspace"); heading.append(title);
  if(onConfigure){const button=document.createElement("button");button.type="button";button.className="btn btn-small";button.dataset.workspaceConfig="";button.innerHTML=uiText("配置文件","Configuration file");button.onclick=()=>onConfigure();heading.append(button);}
  section.append(heading);
  const networkRow=document.createElement("div");networkRow.className="workspace-network";section.append(networkRow);
  const fields=document.createElement("div");fields.className="workspace-permissions";section.append(fields);
  const workspace=()=>get()||{};
  const inherited=key=>workspace()[key]??(workspace().inherit_project!==false?project.workspace?.[key]:null);
  const update=changes=>{set({...workspace(),...changes});changed();};
  const field=(zh,en,parent=fields)=>{const box=document.createElement("div");box.className="field";const text=document.createElement("label");text.innerHTML=uiText(zh,en);box.append(text);parent.append(box);return box;};
  const identify=(box,input)=>{input.id="workspace-"+crypto.randomUUID();box.children[0].htmlFor=input.id;};
  const group=()=>{const value=document.createElement("div");value.className="workspace-permission";fields.append(value);return value;};
  const readGroup=group();
  const choice=(box,key,options,value)=>{const select=document.createElement("select");identify(box,select);select.dataset.workspaceField=key;for(const [name,zh,en] of options){const option=document.createElement("option");option.value=name;option.dataset.uiZh=zh;option.dataset.uiEn=en;option.textContent=label(zh,en);select.append(option);}select.value=value;box.append(select);return select;};
  const read=choice(field("只读环境","Read-only access",readGroup),"read_scope",[["host","用户环境","User environment"],["configured","自定义目录","Custom directories"]],inherited("read_scope")||"host");
  const readPaths=directories("references","只读目录","Read-only directories",readGroup);
  const networkSwitch=document.createElement("label"),network=document.createElement("input");networkSwitch.className="communication-switch";networkSwitch.innerHTML=uiText("允许联网","Allow network access");network.type="checkbox";network.id="workspace-"+crypto.randomUUID();networkSwitch.htmlFor=network.id;network.setAttribute("role","switch");network.dataset.workspaceField="network";network.checked=(inherited("network")||"allow")==="allow";networkSwitch.append(network);networkRow.append(networkSwitch);network.onchange=()=>update({network:network.checked?"allow":"deny"});
  const writeGroup=group();
  const write=choice(field("写入环境","Write access",writeGroup),"write_scope",[["project","项目目录","Project directory"],["configured","自定义目录","Custom directories"]],inherited("write_scope")||"configured");
  const writePaths=directories("writable_directories","可写目录","Writable directories",writeGroup);
  const projectBox=document.createElement("div");projectBox.className="field";projectBox.dataset.workspaceProject="";writeGroup.append(projectBox);
  const projectPath=document.createElement("p");projectPath.className="form-hint";projectBox.append(projectPath);
  const chooseProject=document.createElement("button");chooseProject.type="button";chooseProject.className="btn btn-small";chooseProject.innerHTML=uiText("选择项目目录","Choose project directory");projectBox.append(chooseProject);
  const hint=document.createElement("p");hint.className="form-hint";hint.innerHTML=uiText("读取权限不授予写入权限；实例私有工作与临时目录保持可写。其余设置请使用配置文件。","Read access does not grant writes. Private work and temporary directories remain writable. Use the configuration file for other settings.");section.append(hint);
  read.onchange=()=>{update({read_scope:read.value});refresh();};
  write.onchange=()=>{update({write_scope:write.value});refresh();};
  chooseProject.onclick=async()=>{chooseProject.disabled=true;try{const picked=await pick({mode:"folder",category:"workspace_dir",title:label("选择项目目录","Choose project directory"),currentValue:workspace().project||project.folder||""});if(!picked.cancelled){if(onProjectFolder)await onProjectFolder(picked.path);else update({project:picked.path});refresh();}}catch(error){notify(error.message,true);}finally{chooseProject.disabled=false;}};
  function directories(key,zh,en,parent){
    const box=field(zh,en,parent),input=document.createElement("textarea");identify(box,input);input.rows=3;input.dataset.workspaceField=key;
    const current=()=>workspace()[key]?.length?workspace()[key]:(workspace().inherit_project!==false&&!(key==="writable_directories"&&workspace().write_scope!=null)?project.workspace?.[key]:[])||[];
    input.value=current().join("\n");
    input.oninput=()=>{update({[key]:[...new Set(input.value.split("\n").map(value=>value.trim()).filter(Boolean))],...(key==="writable_directories"?{write_scope:"configured"}:{})});if(key==="references"&&!workspace()[key].length)input.value=current().join("\n");};
    const button=document.createElement("button");button.type="button";button.className="icon-btn";button.title=label("选择并添加目录","Choose and add directory");button.setAttribute("aria-label",button.title);button.innerHTML=icon("folder");
    button.onclick=async()=>{button.disabled=true;try{const picked=await pick({mode:"folder",category:"workspace_dir",title:label("选择"+zh,"Choose "+en)});if(!picked.cancelled){input.value=[...new Set([...input.value.split("\n").filter(Boolean),picked.path])].join("\n");input.oninput();}}catch(error){notify(error.message,true);}finally{button.disabled=false;}};
    box.append(input,button);if(key==="references"&&workspace().inherit_project!==false&&project.workspace?.references?.length){const hint=document.createElement("small");hint.className="form-hint";hint.innerHTML=uiText("留空时沿用项目的只读目录；继承设置可在配置文件调整。","An empty list uses the project's read directories. Change inheritance in the configuration file.");box.append(hint);}return {box,input,current};
  }
  function refresh(){readPaths.box.hidden=read.value!=="configured";writePaths.box.hidden=write.value!=="configured";writePaths.input.value=writePaths.current().join("\n");projectBox.hidden=write.value!=="project";const path=workspace().project||project.folder;projectPath.textContent=path||label("尚未配置项目目录，请选择目录后保存。","No project directory is configured. Choose a directory and save.");}
  refresh();return section;
}
