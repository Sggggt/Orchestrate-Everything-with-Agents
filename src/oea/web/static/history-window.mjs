// Fetch only on upward movement. Moving the anchor down after a prepend must not fetch another page.
export function watchEarlier(feed,control,cursor) {
  let last=feed.scrollTop,requested=null;
  feed.addEventListener("scroll",()=>{
    const top=feed.scrollTop,up=top<last;
    last=top;
    if(!up||top>Math.max(320,feed.clientHeight))return;
    const button=control(),before=cursor();
    if(!button||button.hidden||button.disabled||before==null||before===requested)return;
    requested=before;
    button.click();
  },{passive:true});
}

// Use the first visible message rather than the height of the whole feed. The tail can stream during a read.
export const atLatest=feed=>feed.scrollHeight-feed.clientHeight-feed.scrollTop<=2;

export function captureReader(feed,selector,{prepend=false}={}){
  const edge=feed.getBoundingClientRect().top;
  const anchor=Array.from(feed.querySelectorAll(selector)).find(node=>node.getBoundingClientRect().bottom>edge);
  const key=node=>node?.dataset.id??node?.dataset.entryId;
  const top=feed.scrollTop,height=feed.scrollHeight,offset=anchor?.getBoundingClientRect().top-edge,id=key(anchor);
  return (target=feed)=>{
    const current=anchor?.isConnected&&target===feed?anchor:id&&Array.from(target.querySelectorAll(selector)).find(node=>key(node)===id);
    if(current)target.scrollTop+=current.getBoundingClientRect().top-target.getBoundingClientRect().top-offset;
    else target.scrollTop=top+(prepend?target.scrollHeight-height:0);
  };
}

export function followReader(feed,selector,more=false){
  if(!more&&atLatest(feed))return (target=feed)=>{target.scrollTop=target.scrollHeight;};
  return captureReader(feed,selector,{prepend:more});
}

export function latestButton(feed,button){
  const update=()=>{button.hidden=atLatest(feed);};
  button.onclick=()=>{feed.scrollTop=feed.scrollHeight;update();};
  feed.addEventListener("scroll",update,{passive:true});
  update();
  return update;
}

export function mergeMessages(older,newer){
  const map=new Map();
  for(const item of older)map.set(item.id,item);
  for(const item of newer)map.set(item.id,item);
  return [...map.values()];
}
