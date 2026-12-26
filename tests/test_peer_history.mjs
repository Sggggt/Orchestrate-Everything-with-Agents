import assert from "node:assert/strict";
import test from "node:test";
import { renderShared } from "../src/oea/web/static/peer-project.mjs";

// The real shared-project renderer replaces the feed after loading a new page.
// Fixed-height rows make the expected scroll compensation deterministic.
class Feed {
  constructor(ids){
    this.dataset={};
    this.clientHeight=120;
    this.scrollHeight=ids.length*40;
    this.rows=ids.map((id,index)=>({
      dataset:{id},
      getBoundingClientRect:()=>({top:index*40-this.scrollTop,bottom:(index+1)*40-this.scrollTop}),
    }));
  }
  get scrollTop(){return this.top||0;}
  set scrollTop(value){this.top=Math.max(0,Math.min(value,this.scrollHeight-this.clientHeight));}
  getBoundingClientRect(){return {top:0};}
  querySelectorAll(){return this.rows;}
  addEventListener(){}
}

test("refreshing a shared group keeps the visible message when the oldest row leaves the page",async t=>{
  let feed,first=0;
  const surface=()=>({
    dataset:{},childNodes:[],
    set innerHTML(html){
      if(html.includes('class="peer-feed"')){
        feed=new Feed(Array.from(html.matchAll(/<article data-id="([^"]+)"/g),m=>m[1]));
      }
    },
    querySelector(selector){
      if(selector===".peer-feed")return feed;
      if(selector==="[data-compose]"&&!feed)return null;
      return this;
    },
    querySelectorAll(){return [];},
    replaceChildren(){},
    addEventListener(){},
  });
  const previous=globalThis.document;
  globalThis.document={createElement:surface};
  t.after(()=>{if(previous)globalThis.document=previous;else delete globalThis.document;});
  t.mock.method(globalThis,"fetch",async (_,options)=>{
    const {operation}=JSON.parse(options.body).params;
    let items=[];
    if(operation==="sessions.list")items=[{id:"session",name:"Group"}];
    if(operation==="messages.list")items=Array.from({length:15},(_,i)=>({id:String(first+i),name:"Author",text:"Message"}));
    return {ok:true,json:async()=>({result:{items}})};
  });
  const app={state:{peerCache:new Map(),remote:{peer_id:"host",project_id:"p",online:true},
                    peerList:{items:[]},peerCatalog:{providers:[]},agents:[]}};
  const root=surface();
  async function refresh(){
    const old=feed;
    renderShared(app,root);
    await new Promise(resolve=>setImmediate(resolve));
    assert.notEqual(feed,old);
  }
  await refresh();
  feed.scrollTop=205;
  first++;
  await refresh();
  assert.equal(feed.scrollTop,165);
  assert.equal(feed.rows[4].dataset.id,"5");
  assert.equal(feed.rows[4].getBoundingClientRect().top,-5);
});
