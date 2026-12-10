import test from "node:test";
import assert from "node:assert/strict";
import {newWorkspaceSettings,renderWorkspaceSettings,openWorkspaceConfiguration} from "../src/oea/web/static/workspace-settings.mjs";

class Node {
  constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.dataset={};this.hidden=false;this.value="";this.textContent="";}
  append(...items){this.children.push(...items);}
  setAttribute(name,value){this[name]=value;}
}
const visit=node=>[node,...node.children.flatMap(visit)];
const field=(node,name)=>visit(node).find(value=>value.dataset.workspaceField===name);
const data=(node,key)=>visit(node).find(value=>key in value.dataset);
function documentFor(t){const previous=globalThis.document;globalThis.document={createElement:tag=>new Node(tag),documentElement:{lang:"zh-CN"}};t.after(()=>{globalThis.document=previous;});}
const event={preventDefault(){}};

test("three workspace controls default to host reads, allowed network and configured writes without changing a loaded draft",t=>{
  documentFor(t);let draft={};const original=structuredClone(draft);
  const view=renderWorkspaceSettings({get:()=>draft,set:value=>draft=value});
  assert.equal(field(view,"read_scope").value,"host");assert.equal(field(view,"network").checked,true);assert.equal(field(view,"write_scope").value,"configured");
  assert.deepEqual(field(view,"write_scope").children.map(option=>option.value),["project","configured"]);
  assert.deepEqual(field(view,"write_scope").children.map(option=>option.dataset.uiEn),["Project directory","Custom directories"]);
  assert.equal(field(view,"network").role,"switch");
  assert.equal(visit(view).filter(node=>node.tagName==="SELECT").length,2);
  assert.equal(field(view,"references").value,"");assert.deepEqual(draft,original);
  assert.deepEqual(newWorkspaceSettings(),{read_scope:"host",environment_mode:"host",network:"allow",write_scope:"configured"});
});

test("permission changes and directory input preserve every hidden workspace setting",t=>{
  documentFor(t);const hidden={inherit_project:false,sandbox:"trusted",environment_mode:"isolated",environment:{CUSTOM:"preserve"},shell:["shell","-c"],denied_directories:["/private"],work:"/work",shared_changes:false,command_output_bytes:1234567,writable_project_paths:["output"]};
  let draft={...structuredClone(hidden),references:["/input"],writable_directories:["/output"]},changes=0;
  const view=renderWorkspaceSettings({get:()=>draft,set:value=>draft=value,changed:()=>changes++});
  const read=field(view,"read_scope"),write=field(view,"write_scope"),network=field(view,"network");
  read.value="configured";read.onchange();network.checked=false;network.onchange();
  write.value="project";write.onchange();assert.equal(field(view,"writable_directories").value,"/output");
  write.value="configured";write.onchange();
  const refs=field(view,"references");refs.value="/first\n /second \n/first";refs.oninput();
  const writable=field(view,"writable_directories");writable.value="";writable.oninput();
  assert.equal(draft.network,"deny");assert.deepEqual(draft.references,["/first","/second"]);assert.deepEqual(draft.writable_directories,[]);assert.equal(draft.write_scope,"configured");
  for(const [key,value] of Object.entries(hidden))assert.deepEqual(draft[key],value,key);
  assert.equal(changes,6);
});

test("custom directory pickers update real draft lists and project mode binds its chosen directory",async t=>{
  documentFor(t);let draft={write_scope:"configured"},configured=0;const project={workspace:{read_scope:"configured",references:["/inherited"]}};
  const picked=[];const view=renderWorkspaceSettings({get:()=>draft,set:value=>draft=value,project,onConfigure:()=>configured++,pick:async options=>{picked.push(options);return {path:picked.length===1?"/picked":"/project",cancelled:false};}});
  assert.equal(field(view,"read_scope").value,"configured");assert.equal(field(view,"references").value,"/inherited");
  field(view,"references").value="";field(view,"references").oninput();assert.equal(field(view,"references").value,"/inherited");
  const writeArea=visit(view).find(node=>node.children.includes(field(view,"writable_directories")));
  await writeArea.children.find(node=>node.tagName==="BUTTON").onclick();assert.deepEqual(draft.writable_directories,["/picked"]);
  const write=field(view,"write_scope");write.value="project";write.onchange();
  const projectBox=data(view,"workspaceProject");assert.equal(projectBox.hidden,false);assert.match(projectBox.children[0].textContent,/尚未配置/);
  await projectBox.children.find(node=>node.tagName==="BUTTON").onclick();assert.equal(draft.project,"/project");assert.equal(projectBox.children[0].textContent,"/project");
  data(view,"workspaceConfig").onclick();assert.equal(configured,1);assert.ok(picked.every(value=>value.mode==="folder"&&value.category==="workspace_dir"));
});

test("TOML import/export preserves raw text, parses the complete draft and keeps invalid edits open",async t=>{
  documentFor(t);let draft={network:"allow",environment:{CUSTOM:"retained"},work:"/private-work"};const original=structuredClone(draft),calls=[],errors=[];let changed=0,closed=0,downloaded;
  const raw='# imported comment\n[workspace]\nnetwork = "deny"\n';
  const form=await openWorkspaceConfiguration({kind:"project_workspace",get:()=>draft,set:value=>draft=value,changed:()=>changed++,
    show:()=>()=>closed++,report:message=>errors.push(message),choose:async()=>({text:async()=>raw}),download:async(blob,filename)=>downloaded={text:await blob.text(),filename},
    call:async(operation,params)=>{calls.push([operation,structuredClone(params)]);if(operation==="configuration.render")return {filename:"config.toml",content:'[workspace]\nnetwork = "allow"\n'};if(params.content==="invalid = [")throw new Error("Invalid TOML");return {value:{...original,network:"deny"}};}});
  assert.deepEqual(calls[0],["configuration.render",{kind:"project_workspace",value:original}]);
  await data(form,"importToml").onclick();assert.equal(data(form,"workspaceToml").value,raw);
  await data(form,"downloadToml").onclick();assert.deepEqual(downloaded,{text:raw,filename:"config.toml"});
  data(form,"workspaceToml").value="invalid = [";await form.onsubmit(event);assert.equal(closed,0);assert.deepEqual(draft,original);assert.equal(data(form,"workspaceToml").value,"invalid = [");assert.deepEqual(errors,["Invalid TOML"]);
  data(form,"workspaceToml").value=raw;await form.onsubmit(event);assert.equal(closed,1);assert.equal(changed,1);assert.deepEqual(draft,{...original,network:"deny"});
  assert.deepEqual(calls.at(-1),["configuration.parse",{kind:"project_workspace",content:raw}]);assert.ok(calls.every(([operation])=>["configuration.render","configuration.parse"].includes(operation)));
});
