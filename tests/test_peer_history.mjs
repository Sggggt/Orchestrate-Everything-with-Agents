import assert from "node:assert/strict";
import test from "node:test";
import { renderShared } from "../src/oea/web/static/peer-project.mjs";
import { readDirectory, updateHistory } from "../src/oea/web/static/peer-pages.mjs";
import { bindSharing } from "../src/oea/web/static/peer-ui.mjs";

// The real shared-project renderer replaces the feed after loading a new page.
// Fixed-height rows make the expected scroll compensation deterministic.
class Feed {
  constructor(ids){
    this.dataset={};
    this.clientHeight=120;
    this.listeners=[];
    this.paint(ids);
  }
  paint(ids){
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
  addEventListener(name,listen){if(name==="scroll")this.listeners.push(listen);}
  insertAdjacentHTML(where,html){
    assert.equal(where,"afterbegin");
    this.paint([...articles(html),...this.rows.map(row=>row.dataset.id)]);
  }
}

const articles=html=>Array.from(html.matchAll(/<article data-id="([^"]+)"/g),m=>m[1]);

function renderer(t,history){
  let feed;
  const earlier={
    click(){return this.onclick();}, closest(){return null;}, matches(){return this.disabled;},
    querySelectorAll(){return [];}, setAttribute(){}, removeAttribute(){}, classList:{add(){},remove(){}},
  };
  const surface=()=>({
    dataset:{},childNodes:[],
    set innerHTML(html){
      if(html.includes('class="peer-feed"')){
        feed=new Feed(articles(html));
        earlier.hidden=html.includes("data-earlier hidden");
      }
    },
    querySelector(selector){
      if(selector===".peer-feed")return feed;
      if(selector==="[data-earlier]")return earlier;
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
    const {operation,params}=JSON.parse(options.body).params;
    let items=[];
    if(operation==="sessions.list")items=[{id:"session",name:"Group"}];
    const result=operation==="messages.list"?history(params.cursor):{items};
    return {ok:true,json:async()=>({result})};
  });
  const app={state:{peerCache:new Map(),remote:{peer_id:"host",project_id:"p",online:true},
                    peerList:{items:[]},peerCatalog:{providers:[]},agents:[]}};
  const root=surface();
  async function refresh(){
    const old=feed;
    renderShared(app,root);
    await new Promise(resolve=>setImmediate(resolve));
    assert.notEqual(feed,old);
    return feed;
  }
  return {refresh,earlier};
}

test("refreshing a shared group keeps the visible message when the oldest row leaves the page",async t=>{
  let first=0;
  const {refresh}=renderer(t,()=>({items:Array.from({length:15},(_,i)=>({id:String(first+i),name:"Author",text:"Message"}))}));
  let feed=await refresh();
  feed.scrollTop=205;
  first++;
  feed=await refresh();
  assert.equal(feed.scrollTop,165);
  assert.equal(feed.rows[4].dataset.id,"5");
  assert.equal(feed.rows[4].getBoundingClientRect().top,-5);
});

test("shared history auto-loads up, skips filtered pages and prepends once without moving the reader",async t=>{
  const requests=[];
  const {refresh,earlier}=renderer(t,cursor=>{
    requests.push(cursor);
    const [start,count,next]=cursor==null?[10,10,10]:cursor===10?[0,0,8]:cursor===8?[6,5,6]:[1,6,null];
    return {items:Array.from({length:count},(_,i)=>({id:String(start+i),text:"Entry"})),cursor:next};
  });
  let feed=await refresh();
  feed.scrollTop=25;
  feed.listeners.forEach(listener=>listener());
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests,[undefined,10,8]);
  assert.equal(feed.scrollTop,185);
  assert.equal(feed.rows[4].getBoundingClientRect().top,-25);
  await earlier.click();
  assert.equal(feed.scrollTop,385);
  assert.equal(earlier.hidden,true);
  feed=await refresh();
  assert.equal(feed.scrollTop,385);
  assert.deepEqual(feed.rows.map(item=>item.dataset.id),Array.from({length:19},(_,i)=>String(i+1)));
  assert.equal(earlier.hidden,true);
});

test("a refreshed tail updates receipts and removes transient rows without resetting an older cursor",()=>{
  const thread={messages:[{id:"first"},{id:"second"},{id:"live"}],cursor:"saved:40"};
  updateHistory(thread,{items:[{id:"second",read:1},{id:"third"}],cursor:"saved:80"});
  assert.deepEqual(thread.messages,[{id:"first"},{id:"second",read:1},{id:"third"}]);
  assert.equal(thread.cursor,"saved:40");
});

test("conversation history keeps publications on overlapping pages and drops displaced windows",()=>{
  const transcript={messages:[]};
  updateHistory(transcript,{items:[{id:"now"}],artifacts:[{id:"current"}],cursor:2});
  updateHistory(transcript,{items:[{id:"prior"}],artifacts:[{id:"older"},{id:"current"}],cursor:null},true);
  updateHistory(transcript,{items:[{id:"now"}],artifacts:[{id:"current"}],cursor:2});
  assert.deepEqual(transcript.artifacts.map(file=>file.id),["older","current"]);
  updateHistory(transcript,{items:[{id:"later"}],cursor:3});
  assert.deepEqual(transcript.artifacts,[]);
});

test("chat and group access stay independent from the devices selected for sharing",()=>{
  const selected={peer_ids:["desktop"],chat:["0"],mentions:["1"]};
  const form={
    elements:{visibility:{value:"shared"},share_scope:{value:"selected_peers"}},
    querySelector:()=>({}),
    querySelectorAll:selector=>selected[selector.match(/name="([^"]+)"/)[1]].map(value=>({value})),
  };
  const read=bindSharing(form,{agents:[{id:"first"},{id:"second"}]},[]);
  assert.deepEqual(read(),{visibility:"shared",share_scope:"selected_peers",peer_ids:["desktop"],
    agent_access:[{agent_id:"first",allow_chat:true,allow_mentions:false},{agent_id:"second",allow_chat:false,allow_mentions:true}]});
  form.elements.allow_settings={checked:true};
  assert.deepEqual(read(),{visibility:"shared",share_scope:"selected_peers",peer_ids:["desktop"],allow_settings:true});
});

test("a burst spanning multiple shared group pages keeps the older reading position",async t=>{
  let latest=20;
  const {refresh}=renderer(t,cursor=>{
    const first=(cursor??latest+1)-10;
    return {items:Array.from({length:10},(_,i)=>({id:String(first+i),position:first+i,text:"Entry"})),cursor:first};
  });
  let feed=await refresh();
  feed.scrollTop=72;
  feed.listeners.forEach(listener=>listener());
  await new Promise(resolve=>setImmediate(resolve));
  feed.scrollTop=180;
  feed.listeners.forEach(listener=>listener());
  latest=45;
  feed=await refresh();
  assert.equal(feed.scrollTop,180);
  assert.deepEqual(feed.rows.map(row=>row.dataset.id),Array.from({length:45},(_,i)=>String(i+1)));
});

test("shared directories support more, search and locating a selected item beyond empty pages",async()=>{
  const calls=[];
  function read(cursor){
    calls.push(cursor);
    const index=cursor??0;
    return {items:index===1?[]:[{id:String(index)}],cursor:index===4?null:index+1};
  }
  const page=await readDirectory(read);
  assert.deepEqual(calls,[undefined]);
  await page.more();
  assert.deepEqual(calls,[undefined,1,2]);
  await page.more(true);
  assert.equal(page.cursor,null);
  assert.deepEqual(page.items.map(row=>row.id),["0","2","3","4"]);
  const selected=await readDirectory(read,{targets:["3"]});
  assert.equal(selected.items.at(-1).id,"3");
  assert.equal(selected.cursor,4);
  const controller=new AbortController();
  await assert.rejects(readDirectory(()=>{controller.abort();return {items:[],cursor:4};},{signal:controller.signal}),
    {name:"AbortError"});
});
