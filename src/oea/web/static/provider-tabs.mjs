import { deviceBadge } from "./peer-ui.mjs";
import { escape, icon, controlProtocol } from "./ui.mjs";
import { label, uiText, uiAttr } from "./preferences.mjs";

export async function providerCall(action,args) {
  const response=await fetch("/api/ui/conversation",{
    method:"POST",headers:{"Content-Type":"application/json","X-OEA-Protocol-Version":controlProtocol},
    body:JSON.stringify({op:"provider."+action,args})
  });
  const body=await response.json();
  if(!response.ok||body.error)throw Object.assign(
    new Error(body.error?.safe_message||label("无法打开对话","Conversation unavailable")),{code:body.error?.code});
  return body.result;
}

export function productIcon(product) {
  return product.logo ? `<img class="provider-logo" alt="" src="${escape(product.logo)}">` :
    `<span class="provider-initial" aria-hidden="true">${escape([...product.name][0])}</span>`;
}

// Only remove decorations the Host generated. Keep user-supplied names as entered.
export function threadName(product,thread) {
  const raw=thread.title||product.name;
  const suffix=thread.id?.slice(-6);
  if(suffix&&raw.startsWith(product.name+" · "+suffix)){
    const mode=raw.slice(product.name.length+3+suffix.length);
    return product.name+mode;
  }
  const number=thread.registration_no||thread.last_registration_no;
  return number?raw.replace(" #"+number,""):raw;
}

export function accountName(entry,items) {
  const same=items.filter(i=>i.name===entry.name);
  return same.length>1?entry.name+" · "+entry.registration_no:entry.name;
}

export function providerTabs(s) {
  if(!s.session)return "";
  const directory=`<button class="browser-tab workspace-tab ${s.page==="providers"?"active":""}" data-provider-home>
    ${icon("terminal")}<span class="tab-name">${uiText("外部智能体","Other agents")}</span></button>`;
  return directory+(s.providerTabs||[]).map((tab,i)=>{
    const {product,thread}=tab,title=threadName(product,thread),active=tab===s.providerTab&&s.page==="provider";
    return `<div class="browser-tab provider-tab ${active?"active":""}">
      <button class="split" data-provider-tab="${i}" ${active?'aria-current="page"':""} title="${escape(title)}">
        ${product.device?deviceBadge(product.device):productIcon(product)}<span class="tab-name">${escape(title)}</span>
      </button><button class="tab-close" data-close-provider="${i}" ${uiAttr("aria-label","关闭 {0} 标签","Close {0} tab",title)}>×</button></div>`;
  }).join("");
}

export function resetProviderTabs(app) {
  app.disposeProvider?.();
  Object.assign(app.state,{providerTabs:[],providerTab:null,providerFilter:null});
  if(["provider","providers"].includes(app.state.page))app.state.page="overview";
}

export function showProviders(app,productId=null) {
  app.state.providerFilter=productId;
  return app.navigate("providers");
}

export function openProvider(app,product,thread) {
  const s=app.state;
  const tabs=s.providerTabs??=[];
  let tab=tabs.find(item=>item.product.id===product.id&&item.thread.id===thread.id&&
    item.product.device?.peer_id===product.device?.peer_id);
  if(!tab){
    tab={};
    tabs.push(tab);
  }
  if(!tab.draft||tab.thread.login_id!==thread.login_id&&(!thread.conversation_key||thread.conversation_key!==tab.thread.conversation_key)){
    tab.draft={text:"",images:[],key:crypto.randomUUID()};
    tab.scroll=null;
  }
  Object.assign(tab,{product,thread,project:s.project.id,session:s.session.id});
  s.providerTab=tab;
  return app.navigate("provider");
}

export function closeProvider(app,tab,{directory=false}={}) {
  const s=app.state,index=s.providerTabs.indexOf(tab);
  if(index<0)return;
  s.providerTabs.splice(index,1);
  if(s.providerTab===tab){
    s.providerTab=s.providerTabs[index]||s.providerTabs.at(-1)||null;
    if(s.page==="provider"){
      if(directory||!s.providerTab)return showProviders(app,tab.product.id);
      return app.navigate("provider");
    }
  }
  app.refreshFrame();
}

export function bindProviderTabs(app,root) {
  for(const el of root.querySelectorAll("[data-provider-home]"))el.onclick=()=>showProviders(app);
  for(const el of root.querySelectorAll("[data-provider-tab]"))el.onclick=()=>{
    const tab=app.state.providerTabs[Number(el.dataset.providerTab)];
    if(tab)openProvider(app,tab.product,tab.thread);
  };
  for(const el of root.querySelectorAll("[data-close-provider]"))el.onclick=()=>{
    closeProvider(app,app.state.providerTabs[Number(el.dataset.closeProvider)]);
  };
  root.querySelector(".provider-tab.active")?.scrollIntoView?.({block:"nearest",inline:"nearest"});
}
