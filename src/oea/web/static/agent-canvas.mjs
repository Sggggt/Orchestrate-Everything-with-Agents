import { canvasTools, canvasSubtitle, updateNeighborhood, minimap, navigateMap } from "./canvas-shell.mjs";
import { refreshCanvasLabels } from "./workflow-view.mjs";
import { label as localLabel, uiText, uiAttr, uiOption, controls } from "./preferences.mjs";
import { $,escape as esc,icon,element,modal,notify } from "./ui.mjs";
import { valueEditor,readEditor,editorInteraction,content } from "./presentation.mjs";
import { defaults } from "./configuration-form.mjs";
import { codeViewer } from "./code-viewer.mjs";
import { selectArchitecture,architectureCall } from "./architecture-settings.mjs";
import { WIDTH,HEIGHT,copy,nodeKinds,branchLabels,blankGraph,ensureLayout,layoutGraph,fit,port,pathBetween,arrowBetween,edgeShape,portsFor,connect,duplicate,deleteSelection } from "./agent-graph.mjs";

// Only translate presentation metadata in a new copy of a built-in template.
// Existing graph fields and executable instructions always retain their original text.
function templateGraph(template){
  const graph=ensureLayout(template);
  const names={
    plan:"制定计划", save_plan:"保存计划", save_step:"保存步骤结果", plan_done:"计划完成判断", replan:"重新规划判断",
    save_answer:"保存尝试结果",keep_answer:"保留结果",evaluate:"评估结果",save_feedback:"保存反馈",accepted:"验收判断",
    bounded:"次数判断",reflect:"反思",save_experience:"保存经验",next_attempt:"下一次尝试",restore_answer:"恢复结果"
  };
  for(const node of graph.nodes){
    const kind=nodeKinds[node.type];
    if(!kind)continue;
    const title=node.title==="Execute next step"?"执行下一步":names[node.id]||kind[0];
    node.title=localLabel(title,node.title);
    if(node.description)node.description=localLabel(kind[3],node.description);
  }
  return graph;
}

export async function renderAgentCanvas(app,root){
  app.canvasController?.dispose();
  const route=app.state.canvasRoute,project_id=app.state.project.id,agent_id=route.agent_id;
  const call=architectureCall(app,project_id);
  const abort=new AbortController(),signal=abort.signal;
  let graph,record,neighbors=false,readonly=false,dirty=false,busy=false,conflict=false,selection=new Set(),edgeSelected=null,scope=[],view={x:0,y:0,zoom:1},undo=[],redo=[],clipboard=null;
  let tab="node",drag=null,space=false,panTool=false,debugOpen=false,run=null,steps=[],runGraph=null,runGraphName="",runRead=0,stepCursor=null,fieldGroup=null,functions=[],functionCursor=null;
  const schemas=new Map(),functionsByName=new Map();
  let schema,resize,disposed=false,loadEpoch=0,generation=0,saveTask=null,trialStarting=false;
  const trialKey=`oea-canvas-trial:${project_id}:${agent_id}`;
  let trialRecord=JSON.parse(sessionStorage.getItem(trialKey)||"null");
  const currentGraph=()=>scope.reduce((value,id)=>value.nodes.find(node=>node.id===id).config.graph,graph);
  const displayedGraph=()=>tab==="run"&&runGraph?runGraph:currentGraph();
  const editing=()=>!readonly&&tab!=="run";
  const chosen=()=>selection.size===1?currentGraph().nodes.find(node=>selection.has(node.id)):null;
  const snapshot=()=>({graph:copy(graph),name:record.name});
  function remember(){undo.push(snapshot());if(undo.length>60)undo.shift();redo=[];}
  function changed(){dirty=true;generation++;updateStatus();}
  function replaceCurrent(next){if(scope.length){const parent=scope.slice(0,-1).reduce((g,id)=>g.nodes.find(n=>n.id===id).config.graph,graph);parent.nodes.find(n=>n.id===scope.at(-1)).config.graph=next;}else graph=next;}
  function mutate(fn){if(!editing())return;remember();fn();fieldGroup=null;changed();draw();}
  function updateStatus(){if(disposed)return;const node=$("[data-save-status]",root);if(node)node.textContent=conflict?localLabel("服务端有新修订，请核对", "New server revision available"):readonly?localLabel("代码图 · 只读", "Code graph · Read only"):dirty?localLabel("有未保存的修改", "Unsaved changes"):record?.id?`${localLabel("草稿 r", "Draft r")}${record.revision}${localLabel(" · 已保存", " · Saved")}`:localLabel("基于生效版本 · 尚未创建草稿", "Based on the active version · No draft yet");for(const button of root.querySelectorAll('[data-act="save"],[data-act="validate"],[data-act="trial"]'))button.disabled=busy||trialStarting||(readonly&&button.dataset.act!=="trial")||(button.dataset.act==="trial"&&run&&["accepted","running","waiting","needs_review"].includes(run.state));const un=$("[data-act=undo]",root),re=$("[data-act=redo]",root);if(un)un.disabled=!undo.length||!editing();if(re)re.disabled=!redo.length||!editing();}
  function persistTrial(){sessionStorage.setItem(trialKey,JSON.stringify(trialRecord));}
  function listen(target,type,fn,options={}){target.addEventListener(type,fn,{...options,signal});}
  function statusError(error){if(error.code==="REVISION_CONFLICT"||error.code==="ARCHITECTURE_REMOVED"){conflict=true;updateStatus();drawConflict();}notify(error.message,true);}
  function drawConflict(){const area=$("[data-conflict]",root);area.hidden=!conflict;area.innerHTML=`${uiText("服务端草稿已变化，本地修改仍保留。", "The server draft changed. Your local edits are preserved.")}<button class="btn small" data-act="reload">${uiText("重新载入", "Reload")}</button><button class="btn small" data-act="save-copy">${uiText("另存为新草稿", "Save as new draft")}</button>`;}
  async function read(){
    const token=++loadEpoch;
    const [agent,contract]=await Promise.all([app.rpc("agents.get",{agent_id}),app.rpc("architectures.schema")]);
    schema=contract;
    if(route.architecture_id){const value=await call("get",{architecture_id:route.architecture_id,...(route.version?{version:route.version}:{})});
      readonly=value.representation==="python";
      record={...value,id:!route.version&&!value.removed&&value.owner_agent_id===agent_id?value.id:null,name:value.name,source:{...value.source,...(route.version||value.owner_agent_id!==agent_id?{copied_from:{architecture_id:value.id,version:route.version||null,revision:value.revision}}:{})}};
      if(readonly){const preview=await call("preview",{architecture_id:value.id,...(route.version?{version:route.version}:{}),detail:"canvas"});graph=ensureLayout(preview.canvas||blankGraph());record.python=value.definition||value.draft;}
      else graph=ensureLayout(value.definition||value.draft);
    }else if(!agent.definition.execution.program.length&&agent.definition.execution.graph==="default"){
      graph=templateGraph((await app.rpc("architectures.templates",{name:"react"})).graph);record={id:null,name:localLabel("ReAct 草稿", "ReAct Draft"),source:{template:"react"},representation:"declarative"};
    }else{
      readonly=true;const status=await call("status",{agent_id,canvas:true});graph=ensureLayout(status.canvas||blankGraph());record={id:null,name:agent.definition.name,representation:"python",python:{graph:status.graph,graph_version:status.graph_version},source:{}};
    }
    if(disposed||token!==loadEpoch)return;
    root.innerHTML=`<section class="ag-studio canvas-studio" ${uiAttr("aria-label", "Agent 画布工作台", "Agent canvas workspace")}><header class="ag-toolbar"><button class="icon-btn" data-act="back" ${uiAttr("aria-label", "返回", "Back")} ${uiAttr("title", "返回", "Back")}>${icon("arrow")}</button><div class="ag-document"><span class="ag-document-icon">${icon("flow")}</span><div><input data-name ${uiAttr("aria-label", "草稿名称", "Draft name")} maxlength="120" value="${esc(record.name)}" ${readonly?"readonly":""}><small data-save-status></small></div></div>${canvasSubtitle()}${controls()}<div class="ag-toolbar-actions"><button class="icon-btn" data-act="undo" ${uiAttr("aria-label", "撤销", "Undo")} ${uiAttr("title", "撤销 Ctrl+Z", "Undo Ctrl+Z")}>↶</button><button class="icon-btn" data-act="redo" ${uiAttr("aria-label", "重做", "Redo")} ${uiAttr("title", "重做 Ctrl+Shift+Z", "Redo Ctrl+Shift+Z")}>↷</button><span class="ag-divider"></span><button class="btn" data-act="validate">${icon("shield")}${uiText("校验", "Validate")}</button><button class="btn" data-act="debug">${icon("terminal")}${uiText("试运行面板", "Trial run panel")}</button><button class="btn primary" data-act="save">${icon("check")}${uiText("保存草稿", "Save draft")}</button></div></header>
      <div class="ag-conflict" data-conflict hidden></div><div class="ag-compact-controls"><button type="button" class="btn" aria-controls="ag-library-panel" data-side="library" aria-expanded="false">${icon("layers")}${uiText("节点库", "Node library")}</button><button type="button" class="btn" aria-controls="ag-inspector-panel" data-side="inspector" aria-expanded="false">${icon("sliders")}${uiText("属性", "Properties")}</button></div><div class="ag-workspace"><aside class="ag-library" id="ag-library-panel"><div class="ag-panel-title">${uiText("节点库", "Node library")}<span>${Object.keys(nodeKinds).length}</span></div><label class="ag-search">${icon("search")}<input data-search ${uiAttr("placeholder", "搜索节点…", "Search nodes…")} ${uiAttr("aria-label", "搜索节点", "Search nodes")}></label><div class="ag-library-items"></div><div class="ag-library-footer"><button class="btn small" data-act="templates">${icon("plus")}${uiText("从模板开始", "Start from a template")}</button><button class="icon-btn" data-act="export" ${uiAttr("title", "导出架构源码", "Export architecture source")} ${uiAttr("aria-label", "导出架构源码", "Export architecture source")}>${icon("code")}</button></div></aside>
      <main class="ag-center"><nav class="ag-crumbs" ${uiAttr("aria-label", "子图层级", "Subgraph path")}></nav><div class="ag-viewport" tabindex="0" ${uiAttr("aria-label", "节点画布", "Node canvas")}><div class="ag-world"><svg class="ag-edges"><g data-links></g><path data-linking class="ag-linking"/><path data-linking-arrow class="ag-linking-arrow"/></svg><div class="ag-nodes"></div></div><div class="ag-selection-box" hidden></div><div class="ag-canvas-empty" hidden>${uiText("空画布", "Empty canvas")}</div>${canvasTools()}<button class="ag-minimap canvas-minimap" data-act="minimap" ${uiAttr("title", "点击定位画布", "Click to navigate")} ${uiAttr("aria-label", "画布缩略导航", "Canvas minimap")}></button></div><section class="ag-debug" hidden></section><footer class="ag-statusbar"><span data-count></span></footer></main>
      <aside class="ag-inspector" id="ag-inspector-panel"><nav class="ag-inspector-tabs"><button data-tab="node" class="active">${uiText("属性", "Properties")}</button><button data-tab="state">${uiText("状态", "Status")}</button><button data-tab="graph">${uiText("图设置", "Graph settings")}</button></nav><div class="ag-inspector-body"></div></aside></div></section>`;
    dirty=false;undo=[];redo=[];selection=new Set();scope=[];mount();drawLibrary();draw();fitView();
    if(trialRecord?.run_id){debugOpen=true;await refreshRun();}
  }
  function drawLibrary(query=""){$(".ag-library-items",root).innerHTML=[localLabel("执行", "Execution"),localLabel("控制", "Control"),localLabel("数据", "Data")].map(group=>`<div class="ag-library-group"><h3>${group}</h3>${Object.entries(nodeKinds).filter(([type,[name,,category]])=>category===group&&(name+type).toLowerCase().includes(query.toLowerCase())).map(([type,[name,symbol,,description]])=>`<button class="ag-library-node" data-add="${type}" draggable="${!readonly}" ${readonly?"disabled":""} title="${description}"><span>${icon(symbol)}</span><span><strong>${name}</strong></span>${icon("plus")}</button>`).join("")}</div>`).join("");}
  function draw(){if(disposed||!root.isConnected)return;drawScene();drawInspector();drawCrumbs();drawDebug();updateStatus();}
  function drawCrumbs(){$(".ag-crumbs",root).innerHTML=`<button data-scope="0">${icon("flow")}${esc(tab==="run"?runGraphName:record.name)}</button>${scope.map((id,index)=>`<span>/</span><button data-scope="${index+1}">${esc(id)}</button>`).join("")}${readonly?`<span class="ag-pill">${uiText("已注册代码图 · 只读", "Registered code graph · Read only")}</span>`:!record.id?`<span class="ag-pill">${uiText("工作副本", "Working copy")}</span>`:""}`;}
  function drawScene(){
    const g=displayedGraph();
    const nodeById=new Map(g.nodes.map(n=>[n.id,n]));
    const selectedEdge=edgeSelected&&g.edges.find(edge=>edge.id===edgeSelected),edges=selectedEdge?[...g.edges.filter(edge=>edge!==selectedEdge),selectedEdge]:g.edges;
    $("[data-links]",root).innerHTML=edges.map(edge=>{const shape=edgeShape(edge,g,nodeById);return `<g class="ag-edge ${edgeSelected===edge.id?"selected":""}" data-edge="${esc(edge.id)}"><path class="ag-edge-hit" d="${shape.path}"/><path class="ag-edge-line" d="${shape.path}"/><path class="ag-edge-arrow" d="${shape.arrow}"/></g>`;}).join("");
    $(".ag-nodes",root).innerHTML=g.nodes.map(node=>{const ports=portsFor(node,g),kind=nodeKinds[node.type],execution=tab==="run"?steps.filter(s=>s.node_id===node.id&&s.scope.split(":")[0]==="root").at(-1):null;return `<article class="ag-node ${selection.has(node.id)?"selected":""} ${execution?"ag-node-"+execution.state:""}" data-node="${esc(node.id)}"  tabindex="0" aria-label="${esc(node.title||kind?.[0]||node.id)}"><div class="ag-node-heading"><span class="ag-node-icon">${icon(kind?.[1]||"code")}</span><strong>${esc(node.title||kind?.[0]||node.id)}</strong>${g.entry===node.id?`<span class="ag-entry">${uiText("入口", "Entry")}</span>`:""}</div><div class="ag-node-type">${esc(kind?.[0]||localLabel("Python 节点", "Python Node"))}<span>${execution?esc(execution.state):esc(node.id.slice(0,20))}</span></div><button class="ag-port ag-input" data-in="${esc(node.id)}"  ${uiAttr("aria-label","{0} 输入端口","{0} input port",node.title||node.id)}></button>${ports.map((branch,index)=>`<button class="ag-port ag-output" data-out="${esc(node.id)}" data-branch="${branch}"  title="${branchLabels[branch]||branch}" ${uiAttr("aria-label","{0} {1}输出","{0} {1} output",node.title||node.id,branchLabels[branch]||branch)}></button>`).join("")}${node.type==="subgraph"&&tab!=="run"?`<button class="ag-subgraph-open" data-enter="${esc(node.id)}" ${uiAttr("aria-label", "编辑子图", "Edit subgraph")}>${uiText("进入子图 ", "Open subgraph ")}${icon("arrow")}</button>`:""}</article>`;}).join("");
    for(const element of root.querySelectorAll('.ag-node')){const node=nodeById.get(element.dataset.node);element.style.left=node.position.x+'px';element.style.top=node.position.y+'px';element.querySelector('[data-in]').style.top=(HEIGHT/2-1)+'px';const ports=element.querySelectorAll('[data-out]');ports.forEach((p,i)=>p.style.top=(29+(i+1)*65/(ports.length+1))+'px');}
    $(".ag-canvas-empty",root).hidden=!!g.nodes.length;
    $("[data-count]",root).textContent=`${g.nodes.length}${localLabel(" 个节点 · ", " nodes · ")}${g.edges.length}${localLabel(" 条连线", " edges")}${selection.size?`${localLabel(" · 已选 ", " · Selected ")}${selection.size}`:""}`;
    const map=$(".ag-minimap",root);
    map.innerHTML=minimap(g,WIDTH,HEIGHT);
    map.hidden=!g.nodes.length;
    neighbors=updateNeighborhood(root,g,selection,neighbors);
    applyView();
  }
  function applyView(){$(".ag-world",root).classList.toggle("compact-nodes",view.zoom<.5);$(".ag-world",root).style.transform=`translate(${view.x}px,${view.y}px) scale(${view.zoom})`;$("[data-zoom]",root).textContent=Math.round(view.zoom*100)+"%";}
  function fitView(){const area=$(".ag-viewport",root);if(area){view=fit(displayedGraph(),area.clientWidth-64,area.clientHeight-64);view.x+=32;view.y+=32;applyView();}}
  function zoom(factor,x,y){const area=$(".ag-viewport",root);x??=area.clientWidth/2;y??=area.clientHeight/2;const z=Math.max(.08,Math.min(3,view.zoom*factor));view={x:x-(x-view.x)*z/view.zoom,y:y-(y-view.y)*z/view.zoom,zoom:z};applyView();}
  const localPoint=event=>{const r=$(".ag-viewport",root).getBoundingClientRect();return {x:(event.clientX-r.left-view.x)/view.zoom,y:(event.clientY-r.top-view.y)/view.zoom};};
  function translateSchema(kind,value){const labels={instruction:localLabel("模型指令", "Model instructions"),instruction_field:localLabel("从状态追加指令", "Append instructions from state"),tools:localLabel("允许模型选择工具", "Allow tool selection"),values:localLabel("状态赋值", "State assignments"),field:localLabel("判断字段", "Condition field"),response_text:localLabel("读取模型正文", "Read model text"),operator:localLabel("比较方式", "Operator"),value:localLabel("比较值", "Comparison value"),name:localLabel("函数名称", "Function name"),arguments:localLabel("函数参数", "Function arguments"),prompt:localLabel("等待提示", "Wait prompt"),...(kind==="wait"?{mode:localLabel("由谁回复", "Respondent"),recipient_consumer_id:localLabel("外部 Agent 会话标识", "External Agent conversation ID")}:{}),label:localLabel("记忆名称", "Memory name"),response_field:localLabel("模型输出引用字段", "Model output reference field"),items:localLabel("待分发数组字段", "Array to dispatch"),target:localLabel("计算节点", "Compute node"),item_field:localLabel("成员输入字段", "Member input field")};for(const [key,field]of Object.entries(value.properties||{}))field.title=labels[key]||field.title;}
  async function nodeSchema(kind){
    if(!schemas.has(kind)){
      const value=(await app.rpc("architectures.node_types",{kind})).config_schema;
      translateSchema(kind,value);
      schemas.set(kind,value);
    }
    return schemas.get(kind);
  }
  async function add(kind,point){if(!editing())return;const config=defaults(await nodeSchema(kind),schema);if(kind==="subgraph")config.graph=templateGraph((await app.rpc("architectures.templates",{name:"react"})).graph);const area=$(".ag-viewport",root);point??={x:(area.clientWidth/2-view.x)/view.zoom-WIDTH/2,y:(area.clientHeight/2-view.y)/view.zoom-HEIGHT/2};mutate(()=>{const id=kind+"-"+crypto.randomUUID().slice(0,8),g=currentGraph();g.nodes.push({id,type:kind,title:nodeKinds[kind][0],position:point,config,inputs:{},outputs:{},policy:{},join:"all"});g.entry||=id;selection=new Set([id]);});}
  function drawInspector(languageChange=false){
    const setContent = (panel, markup) => {
      if (languageChange) refreshCanvasLabels(panel, markup);
      else panel.innerHTML = markup;
    };
    const area=$(".ag-inspector-body",root);for(const button of root.querySelectorAll('[data-tab]'))button.classList.toggle('active',button.dataset.tab===tab);
    const g=currentGraph(),node=chosen();
    if(tab==="run"){setContent(area,`<h3>${uiText("试运行结果", "Trial result")}</h3><button class="btn" data-act="edit-mode">${uiText("返回编辑", "Back to editor")}</button><div data-node-result></div>`);return;}
    if(tab==="state"){
      const stateSchema={type:"object",additionalProperties:{type:"object",properties:{type:{type:"string",enum:["string","integer","number","boolean","object","array","any"]},reducer:{type:"string",enum:["replace","append","sum","merge"]},default:{}},required:["type","reducer","default"]}};
      setContent(area,`<h3>${uiText("图状态", "Graph state")}</h3><div data-edit-field="state">${valueEditor(g.state||{},"ag-state",stateSchema)}</div>`);
    }else if(tab==="graph"){
      setContent(area,`<h3>${uiText("图设置", "Graph settings")}</h3><label class="field">${uiText("入口节点", "Entry node")}<select data-graph-entry>${g.nodes.map(n=>`<option value="${esc(n.id)}" ${g.entry===n.id?"selected":""}>${esc(n.title||n.id)}</option>`).join("")}</select></label><label class="field">${uiText("执行步数上限", "Execution step limit")}<input type="number" min="1" max="100000" data-max-steps value="${g.max_steps||512}"></label><details><summary>${uiText("源码与元数据", "Source and metadata")}</summary><button class="btn small" data-act="declaration">${uiText("编辑声明 JSON", "Edit declaration JSON")}</button><button class="btn small" data-act="export">${uiText("导出 Python", "Export Python")}</button></details>`);
    }else if(edgeSelected){const edge=g.edges.find(e=>e.id===edgeSelected);setContent(area,edge?`<h3>${uiText("连线", "Edge")}</h3><p>${esc(edge.source)} → ${esc(edge.target)}</p><p class="ag-muted">${esc(branchLabels[edge.branch]||edge.branch)}</p><button class="btn" data-act="delete">${icon("trash")}${uiText("删除连线", "Delete edge")}</button>`:"");
    }else if(!node){setContent(area,`<div class="ag-inspector-empty">${icon("sliders")}<h3>${selection.size?localLabel("多个节点已选中", "Multiple nodes selected"):localLabel("选择一个节点", "Select a node")}</h3></div>`);
    }else{
      const kind=nodeKinds[node.type];let config=schemas.get(node.type);if(config&&node.type==="function"&&functionsByName.has(node.config.name))config={...config,properties:{...config.properties,arguments:functionsByName.get(node.config.name).input_schema}};
      const configValues=config?{...defaults(config,config),...node.config}:node.config;
      setContent(area,`<div class="ag-property-title">${icon(kind?.[1]||"code")}<h3>${esc(kind?.[0]||localLabel("代码节点", "Code node"))}</h3></div><label class="field">${uiText("名称", "Name")}<input data-node-title value="${esc(node.title||"")}" maxlength="120"></label><p class="ag-muted">${esc(node.id)}</p><label class="field">${uiText("说明", "Description")}<textarea data-node-description rows="2">${esc(node.description||"")}</textarea></label>${node.type==="subgraph"?`<button class="btn" data-enter="${esc(node.id)}">${icon("flow")}${uiText("进入子图编辑", "Edit subgraph")}</button>`:`${node.type==="function"?`<label class="field">${uiText("已注册纯函数", "Registered pure functions")}<select data-function><option value="" ${uiOption("选择函数", "Select function")}>${localLabel("选择函数", "Select function")}</option>${functions.map(f=>`<option value="${esc(f.name)}" ${node.config.name===f.name?"selected":""}>${esc(f.name)}</option>`).join("")}</select></label>${functionCursor!=null?`<button class="text-link" data-act="more-functions">${uiText("加载更多函数", "Load more functions")}</button>`:""}`:""}<h4>${uiText("节点参数", "Node parameters")}</h4><div data-edit-field="config">${config?valueEditor(configValues||{},"ag-config",config):`<span class="ag-muted">${uiText("正在读取参数…", "Loading parameters…")}</span>`}</div>`}
        ${["model","observe"].includes(node.type)?`<label class="field">${uiText("输出方式", "Output mode")}<select data-routing><option value="branches" ${portsFor(node,g).length>1?"selected":""}>${localLabel("决策分支", "Decision branches")}</option><option value="default" ${portsFor(node,g).length===1?"selected":""} ${uiOption("单一路径", "Single path")}>${localLabel("单一路径", "Single path")}</option></select></label>`:""}
        <details><summary>${uiText("输入与输出映射", "Input and output mappings")}</summary><p class="ag-muted">${uiText("使用 $字段名 读取状态；输出值填写目标状态字段。", "Use $field name to read state. Set output values to the destination state fields.")}</p><h4>${uiText("输入", "Input")}</h4><div data-edit-field="inputs">${valueEditor(node.inputs||{},"ag-inputs")}</div><h4>${uiText("输出", "Output")}</h4><div data-edit-field="outputs">${valueEditor(node.outputs||{},"ag-outputs",{type:"object",additionalProperties:{type:"string"}})}</div></details>
        <details><summary>${uiText("权限与高级选项", "Permissions and advanced settings")}</summary><p class="ag-muted">${uiText("节点只能收窄 Agent 已获准的能力。", "Nodes can narrow the capabilities granted to the Agent.")}</p><div data-edit-field="policy">${valueEditor(node.policy||{},"ag-policy")}</div><label class="field">${uiText("汇合方式", "Join mode")}<select data-join><option value="all" ${node.join!=="any"?"selected":""} ${uiOption("等待全部分支", "Wait for all branches")}>${localLabel("等待全部分支", "Wait for all branches")}</option><option value="any" ${node.join==="any"?"selected":""} ${uiOption("任一分支", "Any branch")}>${localLabel("任一分支", "Any branch")}</option></select></label></details><div class="ag-property-actions"><button class="btn small" data-act="entry">${uiText("设为入口", "Set as entry")}</button><button class="icon-btn danger-text" data-act="delete" ${uiAttr("aria-label", "删除节点", "Delete node")}>${icon("trash")}</button></div>`);
      if(node.type==="wait"){
        const mode=area.querySelector('select[data-focus="ag-config-mode"]');
        for(const option of mode?.options||[]){
          const title={human:localLabel("请求用户输入", "Request user input"),agent:localLabel("等待 Agent 回复", "Wait for Agent reply")}[JSON.parse(option.value)];
          if(title)option.textContent=title;
        }
      }
      if(!config&&!readonly)nodeSchema(node.type).then(()=>{if(chosen()?.id===node.id&&!disposed)drawInspector();}).catch(statusError);
      if(node.type==="function"&&!functions.length)loadFunctions().catch(statusError);
    }
    if(readonly)for(const control of area.querySelectorAll('input,textarea,select,button'))control.disabled=true;
  }
  async function loadFunctions(append=false){const page=await app.rpc("architectures.functions",{limit:25,...(append?{cursor:functionCursor}:{})});functions=append?[...functions,...page.items]:page.items;functionCursor=page.cursor;if(!disposed&&chosen()?.type==="function"){if(functions.length)drawInspector();}}
  function updateInput(target){
    if(!editing())return;
    const field=target.closest('[data-edit-field]'),g=currentGraph(),node=chosen(),group=field?.dataset.editField||target.dataset.nodeTitle!==undefined&&"title"||target.dataset.nodeDescription!==undefined&&"description"||target.dataset.name!==undefined&&"name"||target.dataset.maxSteps!==undefined&&"max_steps";
    if(!group)return;
    let value;if(field)value=readEditor($("[data-value-editor]",field));else value=target.type==="number"?Number(target.value):target.value;
    if(fieldGroup!==group){remember();fieldGroup=group;}
    if(group==="name")record.name=value;
    else if(group==="max_steps")g.max_steps=value;
    else if(group==="state")g.state=value;
    else if(node)node[group]=value;
    changed();if(group==="title")drawScene();
  }
  async function save(asCopy=false){if(saveTask)return saveTask;saveTask=saveDraft(asCopy);try{return await saveTask;}finally{saveTask=null;}}
  async function saveDraft(asCopy=false){
    if(readonly)return record;
    if(!record.name.trim())throw new Error(localLabel("请填写草稿名称", "Enter a draft name"));
    if(conflict&&!asCopy)throw new Error(localLabel("请先核对服务端修订，或另存为新草稿", "Review the server revision or save as a new draft"));
    const savedGeneration=generation;busy=true;updateStatus();
    try{
      if(!record.id||asCopy){record.pendingId??="architecture-"+crypto.randomUUID();const value=await call("create",{definition:{id:record.pendingId,project_id,owner_agent_id:agent_id,name:record.name,representation:"declarative",source:record.source||{}},draft:graph});record={...value,name:generation===savedGeneration?value.name:record.name};}
      else if(dirty){const value=await call("save",{architecture_id:record.id,expected_revision:record.revision,draft:graph,name:record.name});record={...value,name:generation===savedGeneration?value.name:record.name};}
      dirty=generation!==savedGeneration;conflict=false;drawConflict();selectArchitecture(app,agent_id,record.id);route.architecture_id=record.id;route.version=null;app.updateCanvasRoute?.();notify(localLabel("草稿已保存，当前生效版本未改变", "Draft saved. The active version stays in use."));return record;
    }finally{busy=false;updateStatus();}
  }
  async function validate(){await save();if(dirty)throw new Error(localLabel("保存期间有新的修改，请再次保存后校验", "Changes were made during saving. Save again before validating."));const result=await call("validate",{architecture_id:record.id,expected_revision:record.revision});showDiagnostics(result);return result;}
  function showDiagnostics(result){const panel=element(`<div>${result.valid?`<p class="ag-success">${uiText("架构校验通过", "Architecture validated")}</p>`:""}${[...result.errors,...result.warnings].map((item,index)=>`<button class="ag-diagnostic" data-error-index="${index}"><strong>${esc(item.node_id||item.path.join("."))}</strong><span>${esc(item.message)}</span></button>`).join("")}</div>`),close=modal(localLabel("架构校验", "Validate architecture"),panel,{size:"wide"});const diagnostics=[...result.errors,...result.warnings];for(const button of panel.querySelectorAll('[data-error-index]'))button.onclick=()=>{const item=diagnostics[Number(button.dataset.errorIndex)];scope=[];let value=graph,path=item.path;for(let i=0;i<path.length-2;i++)if(path[i]==="nodes"&&Number.isInteger(path[i+1])&&path[i+2]==="config"&&path[i+3]==="graph"){const node=value.nodes[path[i+1]];scope.push(node.id);value=node.config.graph;i+=3;}const edgeIndex=path.lastIndexOf("edges");if(edgeIndex>=0){edgeSelected=value.edges[path[edgeIndex+1]]?.id;selection.clear();}else{const nodeIndex=path.lastIndexOf("nodes"),id=nodeIndex>=0?value.nodes[path[nodeIndex+1]]?.id:item.node_id;selection=new Set(id?[id]:[]);edgeSelected=null;}tab=path.includes("state")?"state":"node";close();draw();fitView();};}
  function drawDebug(){const area=$(".ag-debug",root);area.hidden=!debugOpen;if(!debugOpen)return;const oldInput=$("[data-trial-input]",area)?.value||trialRecord?.input||"",resume=$("[data-resume-input]",area)?.value||"";
    area.innerHTML=`<header><strong>${icon("terminal")}${uiText("试运行", "Trial run")}</strong><span class="ag-muted">${run?esc(({running:localLabel("执行中", "Running"),waiting:localLabel("等待输入", "Waiting for input"),completed:localLabel("已完成", "Completed"),failed:localLabel("失败", "Failed"),cancelled:localLabel("已取消", "Cancelled"),needs_review:localLabel("待核对", "Needs review"),accepted:localLabel("已接受", "Accepted")})[run.state]||run.state):localLabel("独立会话与实例 · 不切换生效版本", "Independent session and instance · Keeps the active version")}</span><button class="icon-btn" data-act="debug" ${uiAttr("aria-label", "收起试运行", "Collapse trial run")}>${icon("close")}</button></header><div class="ag-debug-body"><div class="ag-trial-input"><textarea data-trial-input ${uiAttr("placeholder", "输入本次试运行任务…", "Enter a task for this trial…")} ${uiAttr("aria-label", "试运行输入", "Trial input")}>${esc(oldInput)}</textarea><button class="btn primary" data-act="trial" ${busy||run&&["accepted","running","waiting","needs_review"].includes(run.state)?"disabled":""}>${icon("send")}${trialRecord&&!trialRecord.run_id?localLabel("核对试运行", "Review trial"):localLabel("试运行", "Trial run")}</button><small>${uiText("使用当前 Agent 的模型、权限和预算，会执行真实工具。", "Uses this Agent ’s model, permissions and budget, and calls real tools.")}</small></div><div class="ag-trial-output">${run?`<div class="ag-trial-actions"><button class="btn small" data-act="show-run">${uiText("查看节点轨迹", "View node trace")}</button><button class="btn small" data-act="run-result">${uiText("完整结果", "Full result")}</button><button class="btn small" data-act="refresh-run">${uiText("刷新状态", "Refresh status")}</button>${["accepted","running","waiting"].includes(run.state)?`<button class="btn small" data-act="cancel-run">${uiText("取消运行", "Cancel run")}</button>`:""}</div><p class="ag-muted">${esc(run.id)}</p>${run.error?content(run.error):""}${run.state==="waiting"&&run.wait?.kind==="input"?(run.wait.mode==="human"?`<button class="btn" data-act="open-input">${uiText("回复请求", "Reply request")}</button>`:`<p class="ag-muted">${uiText("等待回复中", "Awaiting reply")}</p>`):run.state==="waiting"?`<div class="input-actions"><textarea data-resume-input ${uiAttr("aria-label", "中断回复", "Interrupt response")} ${uiAttr("placeholder", "提供输入并继续原运行", "Provide input and resume the original run")}>${esc(resume)}</textarea><button class="btn" data-act="resume-run">${uiText("继续", "Continue")}</button></div>`:""}<div class="ag-step-list">${steps.map(item=>`<button data-step="${esc(JSON.stringify([item.scope,item.node_id,item.activation]))}">${esc(item.node_id)}<span>${esc(item.state)}</span></button>`).join("")}${stepCursor!=null?`<button class="btn small" data-act="more-steps">${uiText("加载更多节点记录", "Load more node records")}</button>`:""}</div>`:`<div class="ag-debug-empty">${uiText("结果与节点轨迹会显示在这里", "Results and node traces appear here")}</div>`}</div></div>`;
  }
  async function trial(){
    if(trialStarting)return;trialStarting=true;updateStatus();
    try{if(!trialRecord||trialRecord.run_id){
      const input=$("[data-trial-input]",root).value.trim();if(!input)throw new Error(localLabel("请填写试运行输入", "Enter trial input"));
      if(!readonly)await save();if(dirty)throw new Error(localLabel("保存期间有新的修改，请再次保存后试运行", "Changes were made during saving. Save again before starting the trial."));if(!record.id&&!route.architecture_id)throw new Error(localLabel("请先保存可试运行的架构", "Save a runnable architecture first"));
      const binding=route.version?{architecture_id:route.architecture_id,version:route.version}:await call("publish",{architecture_id:record.id||route.architecture_id,expected_revision:record.revision});
      run=null;steps=[];stepCursor=null;runGraph=null;if(tab==="run")tab="node";trialRecord={input,key:crypto.randomUUID(),binding:{architecture_id:binding.architecture_id||record.id,version:binding.version}};persistTrial();
    }
    busy=true;updateStatus();
    try{const session=await app.rpc("sessions.create",{project_id,session_id:"canvas-trials-"+agent_id,name:localLabel("Agent 画布试运行", "Agent Canvas trial")});if(!trialRecord.instance_id){const instance=await app.rpc("instances.create",{session_id:session.id,agent_id,name:localLabel("试运行 ", "Trial run ")+trialRecord.key});trialRecord.instance_id=instance.id;persistTrial();}
      const handle=await call("run",{binding:trialRecord.binding,spec:{instance_id:trialRecord.instance_id,input:trialRecord.input,idempotency_key:trialRecord.key}});trialRecord.run_id=handle.id;persistTrial();await refreshRun();
    }finally{busy=false;drawDebug();updateStatus();}
    }finally{trialStarting=false;updateStatus();}
  }
  async function refreshRun(){if(!trialRecord?.run_id||disposed)return;const token=++runRead,identity=trialRecord.run_id;const [value,detail]=await Promise.all([app.rpc("runs.get",{run_id:identity}),call("inspect",{run_id:identity,limit:100})]);if(disposed||token!==runRead||trialRecord?.run_id!==identity)return;run=value;steps=[...new Map([...steps,...detail.items].map(step=>[[step.scope,step.node_id,step.activation].join("|"),step])).values()];stepCursor=detail.cursor;trialRecord.binding=detail.architecture||trialRecord.binding;persistTrial();if(tab==="run")drawScene();drawDebug();}
  async function showRun(){if(!run)return;const value=await call("get",{...{architecture_id:trialRecord.binding.architecture_id,version:trialRecord.binding.version}});if(value.representation!=="declarative")return notify(localLabel("代码图的详细执行证据请从完整运行结果查看", "View detailed code graph evidence in the full run result"));runGraph=ensureLayout(value.definition);runGraphName=`${value.name} · v${trialRecord.binding.version}`;tab="run";scope=[];selection.clear();edgeSelected=null;draw();fitView();}
  async function nodeResult(scope,node_id,activation){const result=await call("node_result",{run_id:run.id,scope,node_id,activation});modal(localLabel("节点执行结果", "Node execution result"),element(`<div>${content(result)}</div>`),{size:"wide"});}
  function leave(){if(!dirty)return Promise.resolve(true);return new Promise(resolve=>{let answered=false;const panel=element(`<div><p>${uiText("画布有未保存的修改。", "The canvas has unsaved changes.")}</p><p class="v2-error"></p><footer class="dialog-footer"><button class="btn" data-stay>${uiText("继续编辑", "Keep editing")}</button><button class="btn" data-discard>${uiText("放弃修改", "Discard changes")}</button><button class="btn primary" data-save>${uiText("保存并离开", "Save and leave")}</button></footer></div>`),close=modal(localLabel("离开画布", "Leave canvas"),panel);close.onclose=()=>{if(!answered)resolve(false);};const done=value=>{answered=true;close();resolve(value);};$("[data-stay]",panel).onclick=()=>done(false);$("[data-discard]",panel).onclick=()=>{dirty=false;done(true);};$("[data-save]",panel).onclick=async()=>{try{await save();done(true);}catch(error){$("p.v2-error",panel).textContent=error.message;}};});}
  const actions={
    back:()=>route.fromWorkflow?app.navigate("workflows"):app.openSettings(agent_id),save:()=>save(),"save-copy":()=>save(true),validate,trial,debug:()=>{debugOpen=!debugOpen;drawDebug();},
    undo:()=>{if(!editing()||!undo.length)return;redo.push(snapshot());const saved=undo.pop();graph=saved.graph;record.name=saved.name;$("[data-name]",root).value=record.name;scope=[];selection.clear();changed();draw();},
    redo:()=>{if(!editing()||!redo.length)return;undo.push(snapshot());const saved=redo.pop();graph=saved.graph;record.name=saved.name;$("[data-name]",root).value=record.name;scope=[];selection.clear();changed();draw();},
    delete:()=>mutate(()=>{replaceCurrent(deleteSelection(currentGraph(),[...selection],edgeSelected));selection.clear();edgeSelected=null;}),
    entry:()=>mutate(()=>{if(chosen())currentGraph().entry=chosen().id;}),
    neighbors:()=>{neighbors=updateNeighborhood(root,displayedGraph(),selection,!neighbors);},
    layout:()=>mutate(()=>{replaceCurrent(layoutGraph(currentGraph()));fitView();}),fit:fitView,
    "zoom-in":()=>zoom(1.2),"zoom-out":()=>zoom(1/1.2),pan:()=>{panTool=!panTool;$("[data-act=pan]",root).classList.toggle("active",panTool);},
    "edit-mode":()=>{tab="node";selection.clear();draw();fitView();},"show-run":showRun,"refresh-run":refreshRun,
    "run-result":async()=>{const result=await app.rpc("runs.result",{run_id:run.id,timeout:0});modal(localLabel("完整试运行结果", "Full trial result"),element(`<div>${content(result)}</div>`),{size:"wide"});},
    "cancel-run":async()=>{await app.rpc("runs.cancel",{run_id:run.id});await refreshRun();},
    "open-input":()=>app.openInput(run.wait.request_id),
    "resume-run":async()=>{trialRecord.resumeKey??=crypto.randomUUID();persistTrial();await app.rpc("runs.resume",{run_id:run.id,idempotency_key:trialRecord.resumeKey,input:$("[data-resume-input]",root).value});delete trialRecord.resumeKey;persistTrial();await refreshRun();},
    "more-steps":async()=>{const detail=await call("inspect",{run_id:run.id,cursor:stepCursor,limit:100});steps=[...new Map([...steps,...detail.items].map(step=>[[step.scope,step.node_id,step.activation].join("|"),step])).values()];stepCursor=detail.cursor;drawDebug();},
    "more-functions":()=>loadFunctions(true),
    reload:async()=>{if(await leave()){conflict=false;await read();}},
    export:()=>{const source=readonly?JSON.stringify(record.python,null,2):JSON.stringify(graph,null,2);if(record.id&&!dirty)return call("export",{architecture_id:record.id}).then(value=>modal(localLabel("架构源码", "Architecture source"),codeViewer(typeof value.source==="string"?value.source:JSON.stringify(value.source,null,2),{filename:value.filename||"execution.json",language:value.filename?"python":"json",download:true}),{size:"wide"}));modal(localLabel("当前声明", "Current declaration"),codeViewer(source,{filename:"architecture.json",language:"json",download:true}),{size:"wide"});},
    declaration:()=>{const form=element(`<form><textarea class="ag-json-editor" rows="22" ${uiAttr("aria-label", "架构 JSON", "Architecture JSON")}>${esc(JSON.stringify(currentGraph(),null,2))}</textarea><p class="v2-error"></p><footer class="dialog-footer"><button class="btn primary" type="submit">${uiText("应用到画布", "Apply to canvas")}</button></footer></form>`),close=modal(localLabel("编辑完整声明", "Edit full declaration"),form,{size:"wide"});form.onsubmit=event=>{event.preventDefault();try{const value=JSON.parse($("textarea",form).value);if(!Array.isArray(value.nodes)||!Array.isArray(value.edges))throw new Error(localLabel("声明需要 nodes 和 edges 数组", "The declaration requires nodes and edges arrays"));mutate(()=>replaceCurrent(ensureLayout(value)));close();fitView();}catch(error){$("p",form).textContent=error.message;}};},
    templates:()=>{const panel=element(`<div class="ag-template-list"><p>${uiText("模板替换当前图，可撤销；保存后仍需在设置页确认切换。", "Applying a template replaces the current graph. You can undo this. After saving, activate the version in settings.")}</p><button class="btn" data-template="react">ReAct</button><button class="btn" data-template="plan_execute">Plan & Execute</button><button class="btn" data-template="reflexion">Reflexion</button></div>`),close=modal(localLabel("选择模板", "Choose template"),panel);for(const button of panel.querySelectorAll('[data-template]'))button.onclick=async()=>{try{const value=await app.rpc("architectures.templates",{name:button.dataset.template});if(readonly){readonly=false;record={id:null,name:button.textContent+localLabel(" 草稿", " Draft"),representation:"declarative",source:{template:button.dataset.template}};$("[data-name]",root).readOnly=false;$("[data-name]",root).value=record.name;graph=templateGraph(value.graph);dirty=true;drawLibrary();draw();}else mutate(()=>replaceCurrent(templateGraph(value.graph)));close();fitView();}catch(error){statusError(error);}};}
  };
  function mount(){
    // One delegated listener set survives scene redraws; reload replaces it via the view lifetime.
    root.onclick=async event=>{try{if(editorInteraction(event))return;const target=event.target.closest('button,[data-edge]');if(!target||target.disabled)return;if(target.dataset.side){
        const studio=$(".ag-studio",root);
        const side=studio.dataset.side===target.dataset.side?"":target.dataset.side;
        studio.dataset.side=side;
        for(const button of root.querySelectorAll("button[data-side]"))button.setAttribute("aria-expanded",String(side===button.dataset.side));
        return;
      }if(target.dataset.act){await actions[target.dataset.act]?.();return;}if(target.dataset.add){await add(target.dataset.add);$(".ag-studio",root).dataset.side="";for(const button of root.querySelectorAll("button[data-side]"))button.setAttribute("aria-expanded","false");return;}if(target.dataset.tab){const wasRun=tab==="run";tab=target.dataset.tab;if(wasRun){selection.clear();drawScene();fitView();}drawInspector();return;}if(target.dataset.scope!==undefined){scope=scope.slice(0,Number(target.dataset.scope));selection.clear();tab="node";draw();fitView();return;}if(target.dataset.enter){scope.push(target.dataset.enter);selection.clear();tab="node";draw();fitView();return;}if(target.dataset.step){await nodeResult(...JSON.parse(target.dataset.step));return;}if(target.dataset.edge){edgeSelected=target.dataset.edge;selection.clear();draw();}}catch(error){statusError(error);}};
    root.oninput=event=>{try{if(event.target.matches('[data-search]'))drawLibrary(event.target.value);else if(!event.target.matches('[data-trial-input],[data-resume-input]'))updateInput(event.target);}catch(error){notify(error.message,true);}};
    root.onchange=async event=>{try{if(editorInteraction(event))return;const target=event.target,node=chosen();fieldGroup=null;if(target.matches('[data-graph-entry]'))mutate(()=>currentGraph().entry=target.value);if(target.matches('[data-join]')&&node)mutate(()=>node.join=target.value);if(target.matches('[data-routing]')&&node)mutate(()=>{const g=currentGraph();g.edges=g.edges.filter(e=>e.source!==node.id);if(target.value==="default"){const next=g.nodes.find(n=>n.id!==node.id);if(next)g.edges.push({id:"edge-"+crypto.randomUUID(),source:node.id,target:next.id,branch:"default"});}});if(target.matches('[data-function]')&&node){const name=target.value;if(!name)return;const info=await app.rpc("architectures.functions",{name});functionsByName.set(name,info);mutate(()=>{node.config.name=name;node.config.arguments??={};});}}catch(error){statusError(error);}};
    const area=$(".ag-viewport",root);
    area.onwheel=event=>{event.preventDefault();const r=area.getBoundingClientRect();if(event.ctrlKey||event.metaKey)zoom(Math.exp(-event.deltaY*.005),event.clientX-r.left,event.clientY-r.top);else{view.x-=event.deltaX;view.y-=event.deltaY;applyView();}};
    area.onpointerdown=event=>{
      if(event.button===2||event.target.closest('.ag-canvas-tools,.ag-minimap,[data-enter]'))return;
      area.focus({preventScroll:true});const point=localPoint(event),output=event.target.closest('[data-out]'),node=event.target.closest('[data-node]');
      if(space||panTool||event.button===1){drag={type:"pan",start:{x:event.clientX,y:event.clientY},view:{...view}};}
      else if(output&&editing()){drag={type:"link",source:output.dataset.out,branch:output.dataset.branch};}
      else if(node){const id=node.dataset.node;if(tab==="run"){const step=steps.filter(s=>s.node_id===id&&s.scope.split(":")[0]==="root").at(-1);if(step)nodeResult(step.scope,id,step.activation).catch(statusError);return;}if(event.shiftKey){selection.has(id)?selection.delete(id):selection.add(id);}else if(!selection.has(id))selection=new Set([id]);edgeSelected=null;drawInspector();if(editing())drag={type:"nodes",point,positions:new Map(currentGraph().nodes.filter(n=>selection.has(n.id)).map(n=>[n.id,{...n.position}])),started:false};drawScene();}
      else if(!event.target.closest('[data-edge]')){if(!event.shiftKey)selection.clear();edgeSelected=null;drag={type:"box",point,initial:new Set(selection)};drawInspector();}
      if(drag){area.setPointerCapture(event.pointerId);event.preventDefault();}
    };
    area.onpointermove=event=>{if(!drag)return;const point=localPoint(event);if(drag.type==="pan"){view={...drag.view,x:drag.view.x+event.clientX-drag.start.x,y:drag.view.y+event.clientY-drag.start.y};applyView();}else if(drag.type==="link"){const node=currentGraph().nodes.find(n=>n.id===drag.source);const start=port(node,drag.branch,currentGraph());$("[data-linking]",root).setAttribute('d',pathBetween(start,point));$("[data-linking-arrow]",root).setAttribute('d',arrowBetween(start,point));}else if(drag.type==="nodes"){const dx=point.x-drag.point.x,dy=point.y-drag.point.y;if(!drag.started&&Math.abs(dx)+Math.abs(dy)>2){remember();drag.started=true;}if(drag.started){for(const n of currentGraph().nodes)if(drag.positions.has(n.id)){const before=drag.positions.get(n.id);n.position={x:Math.round((before.x+dx)/8)*8,y:Math.round((before.y+dy)/8)*8};}drawScene();}}else if(drag.type==="box"){const left=Math.min(point.x,drag.point.x),top=Math.min(point.y,drag.point.y),right=Math.max(point.x,drag.point.x),bottom=Math.max(point.y,drag.point.y),box=$(".ag-selection-box",root);box.hidden=false;Object.assign(box.style,{left:left*view.zoom+view.x+'px',top:top*view.zoom+view.y+'px',width:(right-left)*view.zoom+'px',height:(bottom-top)*view.zoom+'px'});selection=new Set([...drag.initial,...currentGraph().nodes.filter(n=>n.position.x>=left&&n.position.y>=top&&n.position.x+WIDTH<=right&&n.position.y+HEIGHT<=bottom).map(n=>n.id)]);drawScene();}};
    area.onpointerup=event=>{if(!drag)return;const previous=drag;drag=null;$("[data-linking]",root).setAttribute('d','');$("[data-linking-arrow]",root).setAttribute('d','');$(".ag-selection-box",root).hidden=true;if(previous.type==="link"){const input=document.elementFromPoint(event.clientX,event.clientY)?.closest('[data-in]');if(input)try{mutate(()=>replaceCurrent(connect(currentGraph(),previous.source,input.dataset.in,previous.branch)));}catch(error){statusError(error);}}else if(previous.type==="nodes"&&previous.started)changed();draw();};
    area.onpointercancel=()=>{if(drag?.type==="nodes"&&drag.started)changed();drag=null;$("[data-linking]",root).setAttribute('d','');$("[data-linking-arrow]",root).setAttribute('d','');$(".ag-selection-box",root).hidden=true;};
    root.ondragstart=event=>{const target=event.target.closest('[data-add]');if(target)event.dataTransfer.setData('application/oea-agent-node',target.dataset.add);};area.ondragover=event=>{if(event.dataTransfer.types.includes('application/oea-agent-node'))event.preventDefault();};area.ondrop=event=>{event.preventDefault();const kind=event.dataTransfer.getData('application/oea-agent-node');if(nodeKinds[kind])add(kind,localPoint(event)).catch(statusError);};
    $(".ag-minimap",root).onclick=event=>{view=navigateMap(event,area,view);applyView();};
    resize?.disconnect();resize=new ResizeObserver(()=>applyView());resize.observe(area);
  }
  listen(window,"keydown",event=>{if(disposed||!root.isConnected||document.querySelector('.v2-dialog-backdrop:not(.is-closing)'))return;const text=event.target.closest('input,textarea,select,[contenteditable]'),mod=event.ctrlKey||event.metaKey;
    if(mod&&event.key.toLowerCase()==="s"){event.preventDefault();save().catch(statusError);return;}if(text)return;
    const k=event.key.toLowerCase();if(k===" "){space=true;event.preventDefault();}
    if(mod&&k==="z"){event.preventDefault();actions[event.shiftKey?'redo':'undo']();}else if(mod&&k==="y"){event.preventDefault();actions.redo();}else if(mod&&k==="a"){event.preventDefault();selection=new Set(currentGraph().nodes.map(n=>n.id));draw();}else if(mod&&k==="c"){clipboard={graph:copy(currentGraph()),ids:[...selection]};event.preventDefault();}else if(mod&&(k==="v"||k==="d")){event.preventDefault();if(k==="d")clipboard={graph:copy(currentGraph()),ids:[...selection]};if(clipboard&&editing())mutate(()=>{const added=duplicate(clipboard.graph,clipboard.ids);const g=currentGraph(),original=new Set(clipboard.graph.nodes.map(n=>n.id)),originalEdges=new Set(clipboard.graph.edges.map(e=>e.id));g.nodes.push(...added.graph.nodes.filter(n=>!original.has(n.id)));g.edges.push(...added.graph.edges.filter(e=>!originalEdges.has(e.id)));selection=new Set(added.ids);});}else if(k==="delete"||k==="backspace"){event.preventDefault();actions.delete();}else if(k==="escape"){drag=null;selection.clear();edgeSelected=null;draw();}});
  listen(window,"keyup",event=>{if(event.code==="Space")space=false;});
  listen(document,"oea-language-change",()=>{
    if (!root.querySelector(".ag-studio")) return;
    for(const [kind,value] of schemas) translateSchema(kind,value);
    drawLibrary($("[data-search]",root).value);
    drawScene();drawInspector(true);drawCrumbs();drawDebug();updateStatus();
  });
  listen(window,"beforeunload",event=>{if(dirty){event.preventDefault();event.returnValue="";}});
  const onEvent=fact=>{if(disposed||fact.project_id&&fact.project_id!==project_id)return;if(fact.kind.startsWith('architecture.')&&fact.data.architecture_id===record?.id){if(fact.kind==='architecture.published')return;if(!busy&&fact.data.revision!==record.revision){conflict=true;updateStatus();drawConflict();}}if(trialRecord?.run_id&&fact.run_id===trialRecord.run_id){if(fact.kind.startsWith("architecture.node_")){const step={...fact.data,state:fact.kind.endsWith("started")?"running":"completed"},index=steps.findIndex(s=>s.scope===step.scope&&s.node_id===step.node_id&&s.activation===step.activation);if(index>=0)steps[index]={...steps[index],...step};else steps.push(step);if(tab==="run")drawScene();drawDebug();}else if(fact.kind.startsWith("run."))refreshRun().catch(statusError);}};
  app.runListeners.add(onEvent);
  const controller={leave,dispose(){disposed=true;abort.abort();resize?.disconnect();app.runListeners.delete(onEvent);root.onclick=root.oninput=root.onchange=root.ondragstart=null;},get dirty(){return dirty;}};app.canvasController=controller;
  try{await read();}catch(error){root.innerHTML=`<section class="ag-empty"><h2>${uiText("无法打开画布", "Could not open canvas")}</h2><p>${esc(error.message)}</p><button class="btn" data-back>${uiText("返回设置", "Back to settings")}</button></section>`;$("[data-back]",root).onclick=()=>app.openSettings(agent_id);}
}
