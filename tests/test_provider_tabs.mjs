import test from "node:test";
import assert from "node:assert/strict";
import { closeProvider,openProvider,providerTabs,resetProviderTabs } from "../src/oea/web/static/provider-tabs.mjs";
import { canProject, showProjection } from "../src/oea/web/static/peer-provider.mjs";
import { optionChanges, readWorkspace, workspaceFields } from "../src/oea/web/static/projection-settings.mjs";

function workbench(){
  const state={project:{id:"project"},session:{id:"group"},page:"overview"};
  return {state,navigate(page){state.page=page;},refreshFrame(){}};
}

test("Home tabs are keyed by native thread and product, not registration or title",()=>{
  const app=workbench(),s=app.state;
  const thread={id:"thread",title:"Demo #1",login_id:"login"};
  const product={id:"first",name:"One",logo:"/api/ui/conversation/logo/first?revision=1"};
  openProvider(app,product,thread);
  const first=s.providerTab;
  first.draft.text="unsent";
  openProvider(app,{id:"second",name:"Two"},thread);
  const second=s.providerTab;
  assert.equal(second.draft.text,"");
  openProvider(app,product,{...thread});
  assert.equal(s.providerTabs.length,2);
  assert.equal(s.providerTab.draft.text,"unsent");
  assert.match(providerTabs(s),/logo\/first\?revision=1/);
  closeProvider(app,first);
  assert.equal(s.providerTab,second);
  assert.equal(s.page,"provider");
  closeProvider(app,second);
  assert.equal(s.page,"providers");
  assert.equal(s.providerTabs.length,0);
});

test("New logins and session changes cannot inherit an earlier private draft",()=>{
  const app=workbench(),s=app.state,product={id:"first",name:"One"};
  const thread={id:"same",title:"Demo #1",login_id:"first"};
  openProvider(app,product,thread);
  s.providerTab.draft.text="unsent";
  openProvider(app,product,{...thread,login_id:"second"});
  assert.equal(s.providerTab.draft.text,"");
  assert.equal(s.providerTabs.length,1);
  resetProviderTabs(app);
  assert.equal(s.page,"overview");
  assert.equal(s.providerTab,null);
  assert.equal(s.providerTabs.length,0);
});

test("projected threads keep separate drafts across hosts, local sessions and reconnects",()=>{
  const app=workbench(),s=app.state;
  const link={provider_id:"assistant",id:"same",tool_name:"Assistant",peer_id:"first"};
  openProvider(app,{id:link.provider_id,name:link.tool_name},{id:link.id,login_id:link.id});
  s.providerTab.draft.text="local";
  showProjection(app,link);
  assert.equal(s.providerTab.draft.text,"");
  s.providerTab.draft.text="shared";
  s.providerTab.scroll=40;
  showProjection(app,{...link,peer_id:"second"});
  assert.equal(s.providerTab.draft.text,"");
  showProjection(app,{...link,online:false});
  assert.equal(s.providerTab.draft.text,"shared");
  assert.equal(s.providerTab.scroll,40);
  assert.equal(s.providerTabs.length,3);
});

test("a remote app must support the work protocol before starting a projected chat",()=>{
  assert.equal(canProject({available:true}),false);
  assert.equal(canProject({workspace_protocol:1,available:false}),false);
  assert.equal(canProject({workspace_protocol:1,available:true}),true);
  const form={
    elements:{network:{checked:true},commands:{checked:true,disabled:true},write:{checked:false}},
    querySelectorAll:selector=>selector.includes('"skills"')||selector.includes('"required"')?[{value:"writer"}]:[],
  };
  assert.deepEqual(readWorkspace(form),{network:true,commands:false,write:false,
    plugins:[],mcp_servers:[],skills:["writer"],required:["writer"]});
});

test("native option updates include only edits, including explicit resets to inherited defaults",()=>{
  const options=[
    {id:"permission",editable:true,value:"write"},
    {id:"approval",editable:true,value:"ask"},
    {id:"effort",editable:false,value:"low"},
    {id:"model",editable:true,inherited:true,value:"main"}
  ];
  const values=["write","", "high",""];
  const form={querySelectorAll:()=>values.map((value,option)=>({value,dataset:{option}}))};
  assert.deepEqual({...optionChanges(form,{options})},{approval:null});
  values[0]="read";values[1]="ask";values[3]="main";
  assert.deepEqual({...optionChanges(form,{options})},{permission:"read",model:"main"});
});

test("editing a projected workspace keeps stable grants and requires a new selection for changed sources",()=>{
  const catalog={network:true,plugins:[{id:"index",name:"Index",requires_network:true}],
    skills:[{id:"review",name:"Review <guide>"}],stale:{skills:["review"]}};
  const selected={network:true,plugins:["index"],skills:["review","removed"],required:["index","review"]};
  const html=workspaceFields(catalog,selected);
  assert.match(html,/name="network" disabled checked/);
  assert.match(html,/name="plugins" value="index" checked data-network/);
  assert.match(html,/name="required" value="index" checked/);
  assert.doesNotMatch(html,/value="review" checked|removed|<guide>/);
  assert.match(html,/Review &lt;guide&gt;/);
});
