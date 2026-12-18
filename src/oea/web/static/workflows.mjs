import { refreshCanvasLabels } from "./workflow-view.mjs";
import { label as localLabel } from "./preferences.mjs";
import { $,escape,icon,rpc,modal,element,notify } from "./ui.mjs";
import { markdown as renderMarkdown } from "./markdown.mjs";
import { createWorkflowUI } from "./workflow-canvas.mjs";
import { editorInteraction } from "./presentation.mjs";

const controllers=new WeakMap();
export async function renderWorkflows(app,root) {
  let entry=controllers.get(app);
  if(!entry) {
    const state={get route(){return app.state.page;},get modal(){return !!$(".v2-dialog-backdrop");}};
    const sync=()=>Object.assign(state,{project:app.state.project,agents:app.state.agents.map(value=>({id:value.definition.id,name:value.definition.name,kind:value.definition.execution.program?.length?"program":"model"})),sessions:app.state.sessions.map(value=>({...value,title:value.name,state:value.closed?"CLOSED":"OPEN"})),session:app.state.session});
    let component;
    const draw=()=>{
      sync();const target=$("#page");if(state.route!=="workflows"||!target||component.isInteracting())return;
      const focused=document.activeElement,key=focused?.dataset.focus||focused?.id,selection=focused?.selectionStart,scrolls=[...target.querySelectorAll(".wf-inspector-body,.wf-library-list")].map(item=>[item.className,item.scrollTop]);
      target.className="";target.innerHTML=component.page();component.mount();
      target.onclick=async event=>{if(editorInteraction(event))return;const control=event.target.closest("[data-action]");if(!control||control.disabled)return;try{
        if(control.dataset.action==="wf-back")return await app.navigate("overview");
        if(control.dataset.action==="wf-open-agent"){
          const agent=app.state.agents.find(row=>row.definition.id===control.dataset.id)?.definition;
          if(!agent)throw new Error(localLabel("Agent 不可用","Agent unavailable"));
          return await app.openAgentCanvas({agent_id:agent.id,...agent.execution.architecture,fromWorkflow:true});
        }
        if(control.dataset.action==="wf-code-graphs"){const graphs=await rpc("executions.graphs");modal(localLabel("Python 代码图", "Python code graphs"),element(`<div>${graphs.map(graph=>`<section><h3>${escape(graph.name)} · ${escape(graph.version)}</h3><pre>${escape(JSON.stringify(graph,null,2))}</pre></section>`).join("")}</div>`));}else await component.action(control.dataset.action,control);}catch(error){notify(error.message,true);}};
      target.oninput=event=>{try{component.input(event.target);}catch(error){notify(error.message,true);}};
      target.onchange=async event=>{try{if(editorInteraction(event))return;if(event.target.tagName==="SELECT"||event.target.type==="checkbox")component.input(event.target);await component.change(event.target);}catch(error){notify(error.message,true);}};
      if(key){const field=[...target.querySelectorAll("input,textarea,select,button")].find(value=>value.dataset.focus===key||value.id===key);if(field){field.focus({preventScroll:true});if(selection!==null&&selection!==undefined&&["text","search","textarea"].includes(field.type))field.setSelectionRange(selection,selection);}}
      for(const [name,top] of scrolls){const item=[...target.querySelectorAll(".wf-inspector-body,.wf-library-list")].find(value=>value.className===name);if(item)item.scrollTop=top;}
    };
    component=createWorkflowUI({openInput:app.openInput,state,escape,icon,badge:value=>`<span class="badge ${escape(value)}">${escape(({ACTIVE:localLabel("使用中", "Active"),ARCHIVED:localLabel("已归档", "Archived"),DELETED:localLabel("已删除", "Deleted"),QUEUED:localLabel("已接受", "Accepted"),RUNNING:localLabel("执行中", "Running"),WAITING:localLabel("等待", "Waiting"),SUCCEEDED:localLabel("完成", "Completed"),FAILED:localLabel("失败", "Failed"),CANCELLED:localLabel("已取消", "Cancelled"),UNCERTAIN:localLabel("待核对", "Needs review"),SKIPPED:localLabel("未执行", "Skipped")})[value]||value)}</span>`,markdown:renderMarkdown,rpc,toast:notify,render:draw,idempotency:()=>crypto.randomUUID()});
    document.addEventListener("oea-language-change", () => {
      if (state.route === "workflows") {
        const page = $("#page");
        if (page) refreshCanvasLabels(page, component.page());
      }
    });
    entry={component,sync,draw};controllers.set(app,entry);
    app.onWorkflowEvent=fact=>{sync();component.onEvent({type:fact.kind,payload:{...fact.data,project_id:fact.project_id}}).catch(error=>notify(error.message,true));};
  }
  entry.sync();entry.draw();await entry.component.load(app.state.project?.id);
}

export async function openWorkflowInstance(app,instance){
  await app.navigate("workflows");
  const {component}=controllers.get(app);
  await component.action("wf-open",{dataset:{id:instance.workflow_id}});
  await component.selectRun(instance.workflow_run_id);
  if(instance.node_id)await component.action("wf-select-node",{dataset:{id:instance.node_id}});
}
