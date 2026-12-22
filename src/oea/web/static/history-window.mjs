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
export function captureReader(feed,selector){
  const edge=feed.getBoundingClientRect().top;
  const nodes=feed.querySelectorAll(selector);
  const anchor=Array.from(nodes).find(node=>node.getBoundingClientRect().bottom>edge);
  const y=anchor?.getBoundingClientRect().top,id=anchor?.dataset.id,oldHeight=feed.scrollHeight;
  return ()=>{
    const current=anchor?.isConnected?anchor:id&&Array.from(feed.querySelectorAll(selector)).find(el=>el.dataset.id===id);
    feed.scrollTop+=current?current.getBoundingClientRect().top-y:feed.scrollHeight-oldHeight;
  };
}

export function mergeMessages(older,newer){
  const map=new Map();
  for(const item of older)map.set(item.id,item);
  for(const item of newer)map.set(item.id,item);
  return [...map.values()];
}
