import { mergeMessages } from "./history-window.mjs";

// A host can legitimately return an empty page with a cursor after scope filtering.
// Fetch only the visible pages, unless locating a selection or searching the directory.
export async function readDirectory(read,{pages=1,targets=[],all=false,signal}={}){
  const missing=new Set(targets.filter(Boolean)),seen=new Set(),cursors=new Set();
  const page={items:[],pages:0,more};
  async function more(exhaust=false){
    const size=page.items.length;
    do{
      signal?.throwIfAborted();
      const result=await read(page.cursor);
      signal?.throwIfAborted();
      if(result.cursor!=null&&cursors.has(result.cursor))throw new Error("Repeated directory cursor");
      cursors.add(result.cursor);
      page.cursor=result.cursor;
      page.pages++;
      if(result.self_id)page.selfId=result.self_id;
      for(const row of result.items){
        const key=JSON.stringify([row.kind,row.id]);
        missing.delete(row.id);
        if(!seen.has(key)){page.items.push(row);seen.add(key);}
      }
    }while(page.cursor!=null&&(exhaust||missing.size||page.pages<pages||size===page.items.length));
  }
  await more(all);
  return page;
}

// A refreshed tail replaces the previous tail, including transient activities.
// Retain the previously loaded prefix only when the windows actually overlap.
export function updateHistory(thread,page,earlier=false){
  if(earlier){
    thread.messages=mergeMessages(page.items,thread.messages);
    if(page.artifacts)thread.artifacts=mergeMessages(page.artifacts,thread.artifacts||[]);
    thread.cursor=page.cursor;
    return;
  }
  const start=page.cursor!=null&&page.items.length?thread.messages.findIndex(m=>m.id===page.items[0].id):-1;
  if(page.artifacts||thread.artifacts)thread.artifacts=mergeMessages(start>0?thread.artifacts||[]:[],page.artifacts||[]);
  thread.messages=mergeMessages(start>0?thread.messages.slice(0,start):[],page.items);
  if(start<=0)thread.cursor=page.cursor;
}

export async function readHistory(read,cursor,signal,through){
  const cursors=new Set(),pages=[];
  let first;
  do{
    signal.throwIfAborted();
    cursors.add(cursor);
    const result=await read(cursor);
    signal.throwIfAborted();
    cursor=result.cursor;
    if(cursor!=null&&cursors.has(cursor))throw new Error("Repeated history cursor");
    first??=result;
    if(first!==result&&result.artifacts)first.artifacts=mergeMessages(result.artifacts,first.artifacts||[]);
    if(result.items.length)pages.push(result.items);
    // A burst can move the reader's whole window behind the latest group page.
    if(cursor==null||pages.length&&(through==null||cursor<=through)){
      return {...first,items:pages.length===1?pages[0]:pages.reverse().flat(),cursor};
    }
  }while(true);
}
