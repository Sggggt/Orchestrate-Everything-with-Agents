import test from "node:test";
import assert from "node:assert/strict";
import { closeProvider,openProvider,providerTabs,resetProviderTabs } from "../src/oea/web/static/provider-tabs.mjs";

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
