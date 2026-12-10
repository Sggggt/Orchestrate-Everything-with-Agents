import test from "node:test";
import assert from "node:assert/strict";
import {renderSummarySettings} from "../src/oea/web/static/summary-settings.mjs";

class Element {
  constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.dataset={};this.value="";this.events={};}
  append(...values){this.children.push(...values);}
  addEventListener(name,callback){this.events[name]=callback;}
  setAttribute(name,value){this[name]=value;}
}
const nodes=root=>[root,...root.children.flatMap(nodes)];
function setup(t){const previous=globalThis.document;globalThis.document={createElement:tag=>new Element(tag),documentElement:{lang:"zh-CN"}};t.after(()=>globalThis.document=previous);}
const models=[{id:"dialogue",name:"Dialogue"},{id:"separate",name:"Separate"}];

test("summary controls display dialogue-model and 4096 defaults without rewriting a saved draft",t=>{
  setup(t);const owner={model_ref:"dialogue",summary_model_ref:null,context:{memory_tokens:null}};
  const before=structuredClone(owner),view=renderSummarySettings({get:()=>owner,models});
  const select=nodes(view).find(node=>node.tagName==="SELECT"),length=nodes(view).find(node=>node.tagName==="INPUT");
  assert.equal(select.value,"");assert.equal(length.value,4096);
  assert.match(select.innerHTML,/对话模型（默认）/);assert.deepEqual(owner,before);
});

test("explicit summary choices preserve conversation model and hidden context policy",t=>{
  setup(t);const owner={model_ref:"dialogue",summary_model_ref:null,context:{input_tokens:48000,pressure:0.8,summary:{max_output_tokens:16384,reasoning_effort:"low"}}};
  let changed=0;const view=renderSummarySettings({get:()=>owner,models,changed:()=>changed++});
  const select=nodes(view).find(node=>node.tagName==="SELECT"),length=nodes(view).find(node=>node.tagName==="INPUT");
  select.value="separate";select.onchange();length.value="2048";length.events.input();
  assert.equal(owner.summary_model_ref,"separate");assert.equal(owner.context.memory_tokens,2048);assert.equal(owner.model_ref,"dialogue");
  assert.deepEqual(owner.context.summary,{max_output_tokens:16384,reasoning_effort:"low"});assert.equal(owner.context.input_tokens,48000);
  select.value="";select.onchange();length.value="";length.events.input();
  assert.equal(owner.summary_model_ref,null);assert.equal(owner.context.memory_tokens,4096);assert.equal(changed,4);
});

test("manager summary choices are independent of the ordinary Agent",t=>{
  setup(t);const agent={summary_model_ref:"separate",context:{memory_tokens:2048}},manager={summary_model_ref:null,context:{memory_tokens:4096}};
  const view=renderSummarySettings({get:()=>manager,models});
  const select=nodes(view).find(node=>node.tagName==="SELECT");select.value="separate";select.onchange();
  const length=nodes(view).find(node=>node.tagName==="INPUT");length.value="1024";length.events.input();
  assert.deepEqual(agent,{summary_model_ref:"separate",context:{memory_tokens:2048}});assert.equal(manager.context.memory_tokens,1024);
});
