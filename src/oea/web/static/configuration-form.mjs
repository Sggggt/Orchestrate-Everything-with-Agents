import { label as languageLabel, uiText } from "./preferences.mjs";
import { icon, notify } from "./ui.mjs";
import { pickPath } from "./file-picker.mjs";

const FOLDER_FIELDS = new Set(["project", "work", "cwd"]);
const FOLDER_LIST_FIELDS = new Set(["references", "writable_directories", "denied_directories"]);

// Rendering follows the server's configuration schema; labels are presentation.
export const labels = {
  id:"标识",name:"名称",description:"职责说明",enabled:"启用",model:"模型",base_url:"API 地址",credential_ref:"密钥来源引用",loading:"工具参数加载",
  system:"系统指令",agent_md:"Agent 运行指令",temperature:"温度",reasoning_effort:"推理强度",max_output_tokens:"最大输出 token 数",
  context_window_tokens:"上下文窗口（token）",token_parameter:"供应商输出参数",timeout_seconds:"请求超时（秒）",local:"本地工具",functions:"Python 函数工具",
  mcp:"MCP 服务绑定",server_id:"服务标识",tools:"允许的工具",skills:"Skills",path:"目录",required:"执行前必需",input_tokens:"最大输入 token 数",
  pressure:"自动压缩阈值（比例）",tool_inline_tokens:"工具输出上限（token）",memory_tokens:"摘要长度上限（token）",safety_tokens:"预留 token 数",recent_turns:"保留的最近对话轮数",
  project:"项目目录",work:"实例工作目录的根目录",references:"只读目录",writable_project_paths:"允许写入的项目子目录",writable_directories:"允许写入的其他目录",inherit_project:"使用项目环境设置",shell:"Shell 参数",environment:"环境变量",
  command_timeout_seconds:"命令超时（秒）",graph:"执行图",graph_version:"代码图版本",program:"进程程序与参数",program_uses_model:"程序需要模型",budget:"运行预算",
  delivery:"交付要求",text_required:"要求正文",min_artifacts:"最少产物数",output_schema:"结构化结果 JSON Schema",max_model_calls:"最大模型调用次数",
  max_total_input_tokens:"总输入 token 上限（含缓存）",max_uncached_input_tokens:"未缓存输入 token 上限",max_cost:"费用上限",currency:"币种",finalization_fraction:"为完成任务预留的预算比例",recovery_fraction:"为恢复任务预留的预算比例",max_output_tokens_budget:"累计输出 token 上限",max_tool_calls:"最大工具调用次数",max_elapsed_seconds:"运行时限（秒）",
  max_stalled_model_calls:"无进展时的模型调用上限",departments:"获准伙伴 Agent标识",can_request:"允许向伙伴请求工作",communication:"通信权限",manager:"manager",
  instructions:"运行指令",context:"上下文与记忆",workspace:"工作环境",execution:"执行与交付",max_steps:"图步数上限（可选）",
  transport:"连接方式",command:"程序与参数",cwd:"程序启动目录",url:"服务地址",environment_refs:"环境变量秘密引用",header_refs:"HTTP 头秘密引用",program_timeout_seconds:"单次进程执行超时（秒）",revision:"Skill 修订（留空采用最新）"
  ,outputs:"业务输出",input:"输入",agent_id:"Agent 能力标识",items:"映射列表",outcome:"结果策略",left:"左值",operator:"比较方式",right:"右值",value:"值",arguments:"函数参数",workflow_id:"子图标识",inputs:"子图输入",prompt:"等待提示"
};
Object.assign(labels,{shared_changes:"共享文件变更感知",read_scope:"文件读取范围",environment_mode:"运行环境",denied_directories:"禁止访问的目录",summary_model:"独立摘要模型（可选）",summary:"摘要生成",thinking:"思考模式",max_attempts:"摘要尝试总上限",pricing:"计费价格",usage_format:"供应商用量格式",input_per_million:"非缓存输入 / 百万 token",output_per_million:"输出 / 百万 token",cache_read_per_million:"缓存读取 / 百万 token",cache_write_per_million:"缓存写入 / 百万 token",cache_upper_bound_per_million:"缓存未知时的保守单价上界",sandbox:"沙箱模式",network:"网络访问",command_output_bytes:"每路命令输出保留上限（字节）",command_inline_bytes:"命令内联输出上限（字节）"});
const englishTitles = {
  shared_changes: "Shared file change awareness", read_scope: "File read access", environment_mode: "Execution environment", denied_directories: "Denied directories",
  id: "ID", description: "Responsibilities", base_url: "API URL", credential_ref: "Credential reference", loading: "Tool schema loading",
  system: "System instructions", agent_md: "Agent instructions", context_window_tokens: "Context window (tokens)",
  max_output_tokens: "Maximum output tokens per call", token_parameter: "Provider output parameter", functions: "Python function tools",
  mcp: "MCP service bindings", required: "Required before execution", pressure: "Auto-compaction threshold (ratio)", recent_turns: "Recent turns to keep",
  input_tokens: "Max input tokens", tool_inline_tokens: "Tool output token limit", memory_tokens: "Summary length limit (tokens)", safety_tokens: "Reserved tokens",
  project: "Project directory", work: "Instance workspace root", references: "Read-only directories", inherit_project: "Use project environment settings",
  program: "Executable and arguments", delivery: "Delivery requirements", min_artifacts: "Minimum artifact count", output_schema: "Output JSON Schema",
  max_total_input_tokens: "Total input token limit (including cached tokens)", max_uncached_input_tokens: "Uncached input token limit",
  max_cost: "Cost limit", max_output_tokens_budget: "Total output token limit", max_stalled_model_calls: "Maximum model calls without progress",
  max_elapsed_seconds: "Time limit (seconds)", budget: "Run budget", max_model_calls: "Maximum model calls", max_tool_calls: "Maximum tool calls",
  finalization_fraction: "Budget fraction reserved for task completion", recovery_fraction: "Budget fraction reserved for recovery",
  departments: "Allowed partner agent IDs", can_request: "Allow requests to partners", context: "Context and memory", execution: "Execution and delivery",
  max_steps: "Maximum workflow steps (optional)", environment_refs: "Environment secret references", header_refs: "HTTP header secret references",
  revision: "Skill revision (blank for latest)", graph: "Execution graph", graph_version: "Code graph version", cwd: "Working directory", url: "Service URL",
  summary_model: "Separate summary model (optional)", summary: "Summary generation", thinking: "Thinking mode", usage_format: "Provider usage format",
  cache_upper_bound_per_million: "Maximum price per million tokens with unknown cache status", sandbox: "Sandbox mode", network: "Network access",
  command_output_bytes: "Retained command output per stream (bytes)", command_inline_bytes: "Inline command output limit (bytes)"
};
function bindAttribute(node, name, zh, en) {
  node.setAttribute(name, languageLabel(zh,en));
  node.setAttribute("data-ui-"+name+"-zh",zh);
  node.setAttribute("data-ui-"+name+"-en",en);
}
const copy = value => structuredClone(value);
export function resolveSchema(schema, root) {
  let value = schema;
  if (value.$ref) value = {...root.$defs[value.$ref.split("/").at(-1)], ...value};
  if (value.anyOf) value = {...value.anyOf.find(item => item.type !== "null"), ...Object.fromEntries(Object.entries(value).filter(([key]) => key !== "anyOf")), nullable:value.anyOf.some(item=>item.type==="null")};
  if (value.$ref) value = {...root.$defs[value.$ref.split("/").at(-1)], ...value};
  return value;
}
export function defaults(schema, root) {
  const value = resolveSchema(schema, root);
  if ("default" in value) return copy(value.default);
  if (value.nullable) return null;
  if (value.type === "object") return Object.fromEntries(Object.entries(value.properties || {}).map(([key, item])=>[key, defaults(item,root)]));
  if (value.type === "array") return [];
  if (value.type === "boolean") return false;
  if (value.type === "integer" || value.type === "number") return value.minimum ?? 0;
  return value.enum?.[0] ?? value.const ?? "";
}
export function schemaAt(root, path) {
  return path.reduce((schema,key)=>resolveSchema(schema,root).properties[key],root);
}
export function getAt(object,path) { return path.reduce((value,key)=>value?.[key],object); }
export function setAt(object,path,value) {
  const keys=[...path], last=keys.pop();
  let owner=object;
  for (const key of keys) { owner[key] ??= {}; owner=owner[key]; }
  owner[last]=value;
}
export function formField({schema,root,get,set,name,path=[],changed=()=>{},basic=null, entryNumber=null}) {
  const spec=resolveSchema(schema,root), box=document.createElement("div"), title=(name==="max_output_tokens" && path.includes("budget")?labels.max_output_tokens_budget:labels[name])||(/[^\w]/.test(name)?name:spec.title||name);
  box.className="field schema-field";
  const key = name === "max_output_tokens" && path.includes("budget") ? "max_output_tokens_budget" : name;
  const englishTitle = labels[key] ? (englishTitles[key] || key.replaceAll("_", " ").replace(/^./, value => value.toUpperCase())) : title;
  const suffix = entryNumber === null ? "" : " " + entryNumber;
  const titleMarkup = uiText(title + suffix, englishTitle + suffix);
  const label=document.createElement("label"); label.innerHTML=titleMarkup;
  const identity="field-"+crypto.randomUUID(); label.htmlFor=identity; box.append(label);
  let value=get();
  if (value===undefined) value=defaults(schema,root);
  const update=value=>{set(value); changed();};
  if (spec.type==="object" && spec.properties) {
    box.className="schema-object";
    const heading=document.createElement("h3"); heading.innerHTML=titleMarkup; box.replaceChildren(heading);
    if (spec.nullable) {
      const toggle=document.createElement("input"); toggle.type="checkbox"; toggle.checked=value!==null;
      const caption=document.createElement("label"); caption.className="toggle-row"; caption.innerHTML=uiText("启用独立配置","Enable separate configuration"); caption.prepend(toggle); box.append(caption);
      toggle.addEventListener("change",()=>{const enabled=Object.fromEntries(Object.entries(spec).filter(([key])=>key!=="default")); update(toggle.checked?defaults({...enabled,nullable:false},root):null); box.replaceWith(formField({schema,root,get,set,name,path,changed,basic}));});
      if (value===null) return box;
    }
    const grid=document.createElement("div"); grid.className="form-grid";
    const advanced=document.createElement("details"); advanced.className="schema-advanced"; advanced.innerHTML=`<summary><oea-label data-ui-zh="高级参数" data-ui-en="Advanced settings">高级参数</oea-label></summary>`;
    const extra=document.createElement("div"); extra.className="form-grid"; advanced.append(extra);
    for (const [key, child] of Object.entries(spec.properties)) {
      const field=formField({schema:child,root,get:()=>get()?.[key],set:item=>{const current=copy(get()||{}); current[key]=item; set(current);},name:key,path:[...path,key],changed,basic:key==="model"?["base_url","model","credential_ref"]:null});
      const target=basic && !basic.includes(key)?extra:grid; target.append(field);
    }
    box.append(grid); if (extra.children.length) box.append(advanced); return box;
  }
  if (spec.type==="array") {
    const item=resolveSchema(spec.items||{},root);
    if (item.enum) {
      const options=document.createElement("div"); options.className="check-options";
      for (const choice of item.enum) {
        const input=document.createElement("input"); input.type="checkbox"; input.checked=(value||[]).includes(choice);
        const caption=document.createElement("label"); caption.append(input,document.createTextNode(choice)); options.append(caption);
        input.addEventListener("change",()=>{const selected=new Set(get()||[]); input.checked?selected.add(choice):selected.delete(choice); update([...selected]);});
      }
      box.append(options); return box;
    }
    if (item.type==="object" && item.properties) {
      const entries=document.createElement("div"); entries.className="schema-entries";
      (value||[]).forEach((entry,index)=>{
        const card=formField({schema:spec.items,root,get:()=>get()?.[index],set:item=>{const next=copy(get()||[]); next[index]=item; set(next);},name,entryNumber:index+1,path:[...path,index],changed});
        const remove=document.createElement("button"); remove.type="button"; remove.className="icon-btn danger-text"; remove.innerHTML=icon("trash"); for (const attr of ["title","aria-label"]) bindAttribute(remove,attr,"移除此项","Remove item");
        remove.addEventListener("click",()=>{update((get()||[]).filter((_,i)=>i!==index)); box.replaceWith(formField({schema,root,get,set,name,path,changed}));}); card.append(remove); entries.append(card);
      });
      const add=document.createElement("button"); add.type="button"; add.className="btn btn-small"; add.innerHTML=uiText("添加 "+title,"Add "+englishTitle);
      add.addEventListener("click",()=>{update([...(get()||[]),defaults(spec.items,root)]); box.replaceWith(formField({schema,root,get,set,name,path,changed}));});
      box.append(entries,add); return box;
    }
  }
  let input;
  if (spec.enum || spec.const!==undefined) {
    input=document.createElement("select");
    const choices=name==="network"?{allow:["允许","Allow"],deny:["禁止","Deny"],unset:["默认","Default"]}:
      name==="read_scope"?{host:["用户系统（只读）","User filesystem (read-only)"],configured:["仅配置目录","Configured directories"],unset:["沿用项目或默认","Use project or default"]}:
      name==="environment_mode"?{host:["宿主环境","Host environment"],isolated:["隔离环境","Isolated environment"],unset:["沿用项目或默认","Use project or default"]}:
      name==="sandbox"?{native:["原生沙箱","Native sandbox"],trusted:["受信任执行","Trusted execution"]}:{};
    for (const choice of [...(spec.nullable?[null]:[]),...(spec.enum||[spec.const])]) {
      const option=document.createElement("option");
      option.value=choice??"";
      const text=choices[choice??"unset"]||(choice==null?["未设置","Unset"]:null);
      if(text){[option.dataset.uiZh,option.dataset.uiEn]=text;option.textContent=languageLabel(...text);}
      else option.textContent=choice;
      input.append(option);
    }
    input.value=value??""; input.addEventListener("change",()=>update(input.value||null));
  } else if (spec.type==="boolean") {
    input=document.createElement("input"); input.type="checkbox"; input.checked=!!value; input.addEventListener("change",()=>update(input.checked));
  } else if (spec.type==="integer" || spec.type==="number") {
    input=document.createElement("input"); input.type="number"; input.step=spec.type==="integer"?"1":"any"; input.value=value??"";
    if (name==="input_tokens"&&path.includes("context")&&spec.nullable) bindAttribute(input,"placeholder","自动","Auto");
    if (spec.minimum!==undefined) input.min=spec.minimum; if (spec.maximum!==undefined) input.max=spec.maximum;
    input.addEventListener("input",()=>{if(input.value!=="" && Number.isFinite(Number(input.value))) update(Number(input.value)); else if(spec.nullable)update(null);});
  } else {
    const array=spec.type==="array", json=spec.type==="object" || (!spec.type && !spec.enum);
    const long=array||json||["system","agent_md","description"].includes(name);
    input=document.createElement(long?"textarea":"input");
    if (!long) input.type="text";
    input.value=json?(value==null?"":JSON.stringify(value,null,2)):array?(value||[]).join("\n"):value??"";
    if (long) input.rows=json?7:array?3:5;
    if (spec.maxLength) input.maxLength=spec.maxLength;
    input.addEventListener("input",()=>{
      try {const next=json?(input.value.trim()?JSON.parse(input.value):null):array?input.value.split("\n").map(item=>item.trim()).filter(Boolean):input.value|| (spec.nullable?null:""); input.setCustomValidity(""); update(next);}
      catch {input.setCustomValidity(languageLabel("请输入有效的 JSON","Enter valid JSON"));}
    });
    if (array) {for(const attr of ["placeholder","title"]) bindAttribute(input,attr,"每行一项","One item per line");}
    if (name==="credential_ref") bindAttribute(input,"placeholder","env:MODEL_API_KEY 或已保存的 vault: 引用","env:MODEL_API_KEY or a saved vault: reference");
  }
  input.id=identity;
  if (name==="max_cost"&&path.includes("budget")) {
    const hint=document.createElement("span");
    hint.className="hint-icon";hint.setAttribute("role","img");hint.innerHTML=icon("info");
    for(const attr of ["title","aria-label"])bindAttribute(hint,attr,"按预计用量检查此上限，实际费用以供应商报告为准。","The limit uses estimated usage. Actual charges follow the provider’s report.");
    label.append(hint);
  }else if (spec.description) {const hint=document.createElement("span"); hint.className="hint-icon"; hint.title=spec.description; hint.setAttribute("role","img"); hint.setAttribute("aria-label",spec.description); hint.innerHTML=icon("info"); label.append(hint);}
  if (FOLDER_FIELDS.has(name) && input.tagName==="INPUT" && input.type==="text") {
    const wrap=document.createElement("div"); wrap.className="path-picker";
    const pickBtn=document.createElement("button"); pickBtn.type="button"; pickBtn.className="icon-btn"; for(const attr of ["title","aria-label"]) bindAttribute(pickBtn,attr,"选择"+title,"Choose "+englishTitle); pickBtn.innerHTML=icon("folder");
    pickBtn.addEventListener("click",async()=>{pickBtn.disabled=true;try{const picked=await pickPath({mode:"folder",category:"workspace_dir",title:languageLabel("选择"+title,"Choose "+englishTitle),currentValue:input.value});if(!picked.cancelled){input.value=picked.path;input.dispatchEvent(new Event("input",{bubbles:true}));}}catch(error){notify(error.message,true);}finally{pickBtn.disabled=false;}});
    wrap.append(input,pickBtn); box.append(wrap); return box;
  }
  if (FOLDER_LIST_FIELDS.has(name) && input.tagName==="TEXTAREA") {
    const pickBtn=document.createElement("button"); pickBtn.type="button"; pickBtn.className="icon-btn"; for(const attr of ["title","aria-label"]) bindAttribute(pickBtn,attr,"选择并添加"+title,"Choose and add "+englishTitle); pickBtn.style.marginTop="4px"; pickBtn.innerHTML=icon("folder");
    pickBtn.addEventListener("click",async()=>{pickBtn.disabled=true;try{const picked=await pickPath({mode:"folder",category:"workspace_dir",title:languageLabel("选择"+title,"Choose "+englishTitle)});if(!picked.cancelled){const existing=input.value.split("\n").map(v=>v.trim()).filter(Boolean);if(!existing.includes(picked.path)){existing.push(picked.path);input.value=existing.join("\n");input.dispatchEvent(new Event("input",{bubbles:true}));}}}catch(error){notify(error.message,true);}finally{pickBtn.disabled=false;}});
    box.append(input,pickBtn); return box;
  }
  box.append(input);
  if(name==="input_tokens"&&path.includes("context")&&spec.nullable){
    const hint=document.createElement("small");
    hint.className="form-hint";hint.id=identity+"-hint";
    hint.innerHTML=uiText("留空时，按模型上下文窗口、已知的输出上限和预留空间计算。","Leave blank to calculate the limit from the model’s context window, known output limit and reserved space.");
    input.setAttribute("aria-describedby",hint.id);box.append(hint);
  }
  return box;
}
