import { uiAttr, uiText } from "./preferences.mjs";
import { icon } from "./ui.mjs";

// Both editors own their graph, history and routing. These controls act on the current view only.
export function canvasTools(workflow=false){
  const command=name=>workflow?`data-action="wf-${name}"`:`data-act="${name}"`;
  const button=(name,body,zh,en,extra="")=>`<button type="button" ${command(name)} ${extra}
    ${uiAttr("aria-label",zh,en)} ${uiAttr("title",zh,en)}>${body}</button>`;
  return `<div class="canvas-tools ${workflow?"wf-canvas-controls":"ag-canvas-tools"}" role="group" ${uiAttr("aria-label","画布视图","Canvas view")}>
    ${workflow?"":button("pan","✥","移动画布（空格拖动）","Pan canvas (hold Space and drag)")}
    ${button("zoom-out","−","缩小","Zoom out")}<span ${workflow?'id="wf-zoom-label"':"data-zoom"}>100%</span>
    ${button("zoom-in","+","放大","Zoom in")}
    ${button("fit",icon("external"),"适应画布","Fit to canvas")}
    ${button("neighbors",icon("branch"),"只看相邻节点","Show neighbors only",'aria-pressed="false" disabled')}
    ${workflow?"":button("layout",icon("flow"),"自动布局","Auto layout")}
  </div>`;
}

export function canvasSubtitle(workflow=false){
  return `<span class="canvas-subtitle">${workflow?uiText("工作流 · 跨 Agent 执行顺序","Workflow · Execution order across agents"):uiText("Agent 架构 · 单个智能体的执行步骤","Agent architecture · Steps within one agent")}</span>`;
}

export function adjacentNodes(edges,selection){
  const nodes=new Set(selection);
  for(const {source,target} of edges){
    if(selection.has(source))nodes.add(target);
    if(selection.has(target))nodes.add(source);
  }
  return nodes;
}

export function updateNeighborhood(area,graph,selection,enabled){
  const button=area.querySelector('[data-act="neighbors"],[data-action="wf-neighbors"]');
  button.disabled=!selection.size;
  const active=enabled&&selection.size>0;
  if(!active&&button.getAttribute("aria-pressed")==="false")return false;
  button.setAttribute("aria-pressed",String(active));
  const visible=active?adjacentNodes(graph.edges,selection):null;
  for(const node of area.querySelectorAll(".ag-node,.wf-node")){
    node.classList.toggle("outside-view",active&&!visible.has(node.dataset.node??node.dataset.nodeId));
  }
  const lines=area.querySelectorAll(".ag-edge,.wf-edge");
  const map=new Map(graph.edges.map(edge=>[edge.id,edge]));
  for(const line of lines){
    const edge=map.get(line.dataset.edge??line.dataset.edgeId);
    line.classList.toggle("outside-view",!!(active&&edge&&!(visible.has(edge.source)&&visible.has(edge.target))));
  }
  return active;
}

// A small, linear projection avoids re-running layout or duplicating the editable graph on drag.
export function minimap(graph,width,height){
  if(!graph.nodes.length)return "";
  const points=new Map(graph.nodes.map(node=>[node.id,node.position]));
  const xs=graph.nodes.map(node=>node.position.x),ys=graph.nodes.map(node=>node.position.y);
  const left=Math.min(...xs),top=Math.min(...ys);
  const segments=[];
  for(const edge of graph.edges){
    const from=points.get(edge.source),to=points.get(edge.target);
    if(from&&to)segments.push(`M${from.x+width} ${from.y+height/2}L${to.x} ${to.y+height/2}`);
  }
  return `<svg viewBox="${left} ${top} ${Math.max(...xs)-left+width} ${Math.max(...ys)-top+height}" aria-hidden="true">
    <path d="${segments.join("")}" fill="none" stroke="currentColor" stroke-width="7"/>
    ${graph.nodes.map(({position})=>`<rect x="${position.x}" y="${position.y}" width="${width}" height="${height}" rx="16"/>`).join("")}
  </svg>`;
}

export function navigateMap(event,area,view){
  const svg=event.currentTarget.querySelector("svg"),matrix=svg?.getScreenCTM();
  if(!matrix)return view;
  const point=event.detail?new DOMPoint(event.clientX,event.clientY).matrixTransform(matrix.inverse()):
    {x:svg.viewBox.baseVal.x+svg.viewBox.baseVal.width/2,y:svg.viewBox.baseVal.y+svg.viewBox.baseVal.height/2};
  return {x:area.clientWidth/2-point.x*view.zoom,y:area.clientHeight/2-point.y*view.zoom,zoom:view.zoom};
}
