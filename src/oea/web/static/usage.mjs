import { $, element, escape as esc, icon, modal, notify, rpc } from "./ui.mjs";
import { label as t, message, uiText, uiOption } from "./preferences.mjs";

const names={codex:"Codex","claude-code":"Claude Code",antigravity:"Antigravity",hermes:"Hermes","deepseek-harness":"DeepSeek Harness",oea:"OEA"};
const accents=["blue","teal","amber","slate","red"].map(tone=>`var(--chart-${tone})`);

// Use CSSOM for data marks under the workbench's self-only style policy.
function paintMarks(root){
  for(const bar of root.querySelectorAll("[data-height]"))bar.style.height=bar.dataset.height+"%";
  for(const bar of root.querySelectorAll("[data-width]"))bar.style.width=bar.dataset.width+"%";
  for(const swatch of root.querySelectorAll("[data-swatch]"))swatch.style.backgroundColor=swatch.dataset.swatch;
}
const money=(amount,currency)=>new Intl.NumberFormat(undefined,{style:"currency",currency,maximumFractionDigits:amount>0&&amount<10000?6:2}).format(amount/1e6);
const tokens=n=>n==null?"—":new Intl.NumberFormat(undefined,{notation:"compact",maximumFractionDigits:2}).format(n);
const duration=m=>m===10080?t("每周","Weekly"):m%1440===0?t(m/1440+" 天",m/1440+" days"):m%60===0?t(m/60+" 小时",m/60+"h"):m+" min";
const origin=k=>({oea:"OEA",conversation:t("OEA 内的第三方对话","In OEA"),external:t("其他客户端","Other clients")})[k];
const metricNames=()=>[t("API 消费","API cost"),t("订阅折算","API equivalent"),t("Token 用量","Tokens")];
const costKind=k=>({actual:t("实扣","Billed"),estimate:t("工具估算","Tool estimate"),catalog:t("标准价估算","List price"),custom:t("自定价估算","Custom price"),snapshot:t("按调用时单价核算","Recorded rates")})[k]||t("未定价","Unpriced");
const periodEnd=(w)=>w.reset_at?new Date(w.reset_at).toLocaleString(undefined,{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"}):"";
const fresh=w=>!w.reset_at||w.reset_at>Date.now();
function quota(card){
  const stale=Date.now()-card.measured_at>900000;
  const code=card.account?card.code:t("未识别账号","Unidentified account");
  return `<article class="uc-account"><header><b>${card.logo?`<img width="24" height="24" alt="" src="${esc(card.logo)}">`:""}${esc(names[card.provider]||card.provider)}${code?`<small>${esc(code)}</small>`:""}</b>
    <small>${esc(card.subtitle||"")}</small></header>
    ${card.windows.map(w=>`<div class="uc-meter ${!fresh(w)?"is-old":w.remaining<=20?"is-low":""}">
      <div><span>${w.limit_id?esc(w.limit_id)+" · ":""}${esc(w.name||duration(w.minutes))} <b>${!fresh(w)?t("待更新","Pending"):w.remaining===0?t("已用尽","Exhausted"):t("剩余 ","")+w.remaining+"%"+t(""," left")}</b></span>
      <small>${w.reset_at?esc(periodEnd(w))+" "+t("重置","reset"):""}</small></div>
      <div class="uc-track"><i data-width="${fresh(w)?Math.min(100,Math.max(0,+w.remaining)):0}"></i></div></div>`).join("")}
    ${stale?`<small>${t("上次更新","Updated")} ${esc(new Date(card.measured_at).toLocaleString())}</small>`:""}</article>`;
}
export function quotaGroups(devices,visible){
  const groups=new Map();
  for(const device of devices)for(const card of device.limits){
    if(!card.account&&!visible.includes(device))continue;
    const key=JSON.stringify([card.provider,card.account||""]);
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push({device,card});
  }
  return [...groups.values()].filter(group=>group.some(x=>visible.includes(x.device)))
    .map(group=>group.sort((a,b)=>b.card.measured_at-a.card.measured_at));
}
export function quotaViews(devices,visible){
  const groups=quotaGroups(devices,visible);
  const known=new Set(groups.map(g=>g[0].card).filter(c=>c.account).map(c=>c.provider));
  const cards=[],other=[];
  for(const group of groups){
    const {card,device}=group[0];
    if(!card.account){
      // A missing identity is an observation, never evidence of another login.
      if(!known.has(card.provider))cards.push({card,device,count:1});
      other.push(...group.slice(known.has(card.provider)?0:1));
      continue;
    }
    // Select a whole snapshot per meter so its short and long windows stay together.
    const meters=new Map();
    for(const {card:report} of group)for(const w of report.windows){
      const id=w.limit_id||"",time=w.measured_at??report.measured_at,history=!!(w.imported??report.imported);
      let best=meters.get(id);
      if(!best||(best.history!==history?!history:time>best.time)){
        best={report,time,history,windows:[]};
        meters.set(id,best);
      }
      if(best.report===report)best.windows.push(w);
    }
    const selected=meters.get("")?.report??card;
    const windows=[...meters.values()].flatMap(m=>m.windows);
    cards.push({card:{...selected,windows},device,count:group.length});
  }
  return {cards,other};
}
export function measure(items,metric){
  const values=new Map();
  let count=0,partial=false,estimated=false;
  for(const r of items){
    if(metric===2){
      if(r.input_tokens==null&&r.output_tokens==null){partial=true;continue;}
      count+=(r.input_tokens||0)+(r.output_tokens||0);
      partial||=r.partial;
      values.set("tokens",count);
    }else if(r.billing===(metric===0?"api":"subscription")){
      if(r.amount_micros==null||!r.currency){partial=true;continue;}
      estimated||=r.kind!=="actual";
      values.set(r.currency,(values.get(r.currency)||0)+r.amount_micros);
    }
  }
  const display=Array.from(values,([c,v])=>metric===2?tokens(v):money(v,c)).join(" · ")||"—";
  return {values,partial,display,estimated};
}
function details(items){
  const models=new Map();
  for(const row of items){
    const k=JSON.stringify([row.provider,row.model,row.currency,row.billing,row.origin,row.kind,row.time_precision]);
    if(!models.has(k))models.set(k,[]);
    models.get(k).push(row);
  }
  return Array.from(models.values(),group=>{
    const row=group[0],cost=measure(group,row.billing==="subscription"?1:0);
    const fields=["input_tokens","output_tokens","cache_read","cache_write"].map(f=>tokens(group.reduce((n,r)=>r[f]==null?n:(n||0)+r[f],null)));
    const billing=row.billing==="subscription"?t("订阅折算","Subscription equivalent"):row.billing==="api"?"API":t("计费方式未知","Billing unknown");
    const value=row.billing==="unknown"&&row.amount_micros!=null?money(group.reduce((n,r)=>n+r.amount_micros,0),row.currency):cost.display;
    return `<div class="uc-detail"><div><b>${esc(row.model||names[row.provider]||row.provider)}</b>
      <small>${esc(origin(row.origin)||"")} · ${billing}${row.time_precision==="aggregate"?t(" · 会话累计，时间近似"," · Session total, approximate time"):""}</small></div>
      <div><b>${esc(value)}</b><small>${costKind(row.kind)}</small></div>
      <small>${t("输入","In")} ${fields[0]}　${t("输出","Out")} ${fields[1]}　${t("缓存读取","Cache read")} ${fields[2]}　${t("缓存写入","Write")} ${fields[3]}</small></div>`;
  }).join("");
}
export function usageHint(root,summary,product){
  if(!summary)return;
  const {items=[],limits=[]}=summary;
  const windows=limits.flatMap(l=>l.windows).filter(fresh).sort((a,b)=>a.remaining-b.remaining);
  const api=measure(items,0),total=measure(items,2);
  const text=!api.values.size&&windows.length?windows.slice(0,2).map(w=>duration(w.minutes)+" "+t("余","")+w.remaining+"%"+t(""," left")).join("  ·  "):
    api.values.size?(api.partial?t("已知 ","Known "):t("本次 ","This chat "))+(api.estimated?"≈ ":"")+api.display+(api.partial?t(" · 部分未定价"," · Partial"):""):total.values.size?total.display+" tokens":"";
  root.replaceChildren();
  if(!text)return;
  const button=element(`<button type="button" class="uc-hint ${!api.values.size&&windows[0]?.remaining<=20?"is-low":""}">${esc(text)} ${icon("chevron")}</button>`);
  button.onclick=()=>{
    const body=element('<div class="uc-pop"></div>');
    const paint=()=>{body.innerHTML=limits.map(quota).join("")+details(items);paintMarks(body);};
    const close=modal(message(product+" · 用量",product+" · Usage"),body);
    paint();document.addEventListener("oea-language-change",paint);
    close.onclose=()=>document.removeEventListener("oea-language-change",paint);
  };
  root.append(button);
}

function options(entries,selected){
  return entries.map(([v,title])=>`<option value="${esc(String(v))}" ${String(selected)===String(v)?"selected":""}>${esc(title)}</option>`).join("");
}
function configure(settings,items,reload){
  const {tools,peers,catalog,prices}=settings;
  const models=[...new Set([...items.map(i=>i.model).filter(Boolean),...Object.keys(prices),...Object.keys(catalog)])];
  const body=element(`<div class="uc-options">
    <section class="uc-history"><h3>${uiText("本机使用记录","Local tool history")}</h3>
    <p>${uiText("关闭后移除导入记录，原文件保留。","Turning off removes imported records only.")}</p>
    ${tools.map((r,i)=>`<div class="uc-setting"><label><input type="checkbox" data-tool="${i}" ${r.enabled?"checked":""} ${r.provider==="antigravity"?"disabled":""}> ${esc(names[r.provider]||r.provider)} ${r.provider==="antigravity"?uiText("· 仅实时","· Live only"):""}</label>
      <select data-billing="${i}" aria-label="${esc(r.provider)} ${t("付费方式","Billing")}">${[["auto","自动识别","Automatic"],["subscription","未知按订阅","Unknown as subscription"],["api","未知按 API","Unknown as API"],
        ["force_subscription","全部按订阅（含历史）","All as subscription (incl. history)"],["force_api","全部按 API（含历史）","All as API (incl. history)"]].map(([k,zh,en])=>`<option value="${k}" ${uiOption(zh,en)} ${k===r.billing?"selected":""}>${t(zh,en)}</option>`).join("")}</select></div>`).join("")}
    </section>
    <section class="uc-sharing"><h3>${uiText("共享本机用量","Share this computer’s usage")}</h3>
    <p>${uiText("允许下列电脑查看账号额度与费用汇总。不会共享私聊内容。","Share limits and usage totals with selected computers. Private messages stay on this device.")}</p>
    ${peers.map((p,i)=>`<label class="uc-setting"><span>${esc(p.display_name)}</span><input type="checkbox" data-peer="${i}" ${p.shared?"checked":""}></label>`).join("")||`<small>${uiText("还没有连接其他电脑","No other computers connected")}</small>`}
    </section>
    <section class="uc-pricing"><h3>${uiText("模型价格","Model prices")}</h3><p>${uiText("每百万 Token 的估算单价。","Estimated price per million tokens.")}</p>
    <form><label>${uiText("模型","Model")}<input required list="usage-models" name="model" autocomplete="off" value="${esc(models[0]||"")}"></label>
    <datalist id="usage-models">${options(models.map(m=>[m,m]))}</datalist>
    <div class="uc-fields">${["currency","input","output","read","write"].map((f,i)=>`<label>${[uiText("币种","Currency"),uiText("输入","Input"),uiText("输出","Output"),uiText("缓存读","Read"),uiText("缓存写","Write")][i]}<input name="${f}" ${i===0?'pattern="[A-Za-z]{3}" maxlength="3"':'type="number" step="any" min="0"'} ${i<3?"required":""}></label>`).join("")}</div>
    <div class="uc-line"><button class="btn" type="button" data-reset>${uiText("恢复自动价格","Restore default")}</button><button class="btn primary">${uiText("保存价格","Save price")}</button></div></form></section>
    <div role="status"></div></div>`);
  const form=$("form",body),fields=form.elements;
  function fill(){
    const m=fields.model.value,p=prices[m]||catalog[m]||{currency:"USD"};
    for(const k of ["currency","input","output","read","write"])fields[k].value=p[k]??"";
    $("[data-reset]",body).disabled=!prices[m];
  }
  fields.model.oninput=fill;fill();
  const close=modal(message("用量设置","Usage settings"),body);
  async function save(data,button){
    const status=$('[role="status"]',body);
    button.disabled=true;
    try{
      await rpc("usage.configure",data);
      if(data.model)close();
      else{
        button.disabled=false;
        if(data.billing)tools[button.dataset.billing].billing=data.billing;
        status.textContent=t("已保存","Saved");
      }
      await reload(true);
    }catch(err){
      status.textContent=err.message;button.disabled=false;
      if(button.type==="checkbox")button.checked=!button.checked;
      if(data.billing)button.value=tools[button.dataset.billing].billing;
    }
  }
  body.onchange=({target:el})=>{
    const {tool,peer,billing}=el.dataset;
    if(tool!=null)save({provider:tools[tool].provider,enabled:el.checked},el);
    if(billing!=null)save({provider:tools[billing].provider,billing:el.value},el);
    if(peer!=null)save({peer_id:peers[peer].peer_id,shared:el.checked},el);
  };
  form.onsubmit=event=>{
    event.preventDefault();
    const rates={currency:fields.currency.value};
    for(const k of ["input","output","read","write"])if(fields[k].value!=="")rates[k]=fields[k].valueAsNumber;
    save({model:fields.model.value.trim(),rates},event.submitter);
  };
  $("[data-reset]",body).onclick=event=>save({model:fields.model.value},event.currentTarget);
}
function chart(data,metric,days,currency){
  const size=days===1?24:days,values=Array.from({length:size},()=>data.map(()=>0));
  for(const [i,d] of data.entries())for(const r of d.items){
    if(values[r.bucket])values[r.bucket][i]+=measure([r],metric).values.get(currency)||0;
  }
  const max=Math.max(...values.map(a=>a.reduce((s,v)=>s+v,0)));
  if(!max)return "";
  const fmt=n=>metric===2?tokens(n):money(n,currency);
  return `<div class="uc-plot"><div class="uc-axis"><span>${esc(fmt(max))}</span><span>${esc(fmt(max/2))}</span><span>0</span></div>
    <div class="uc-bars">${values.map((bars,i)=>{
      const date=new Date();date.setDate(date.getDate()-size+1+i);
      const when=days===1?i+":00":date.toLocaleDateString(undefined,{month:"numeric",day:"numeric"});
      const sum=bars.reduce((s,v)=>s+v,0);
      return `<div class="uc-col" title="${esc(when+" · "+fmt(sum))}" role="img" aria-label="${esc(when+" · "+fmt(sum))}">
      <div data-height="${sum/max*100}">${bars.map((v,j)=>`<i data-height="${sum?v/sum*100:0}" data-swatch="${data[j].color}"></i>`).join("")}</div>
      <small>${size===7||i%Math.ceil(size/6)===0?esc(when):""}</small></div>`;
    }).join("")}</div></div>`;
}

export async function renderUsage(app,root){
  const state=app.state.usageView??={device:"",metric:0,days:7,source:""};
  const view=element('<section class="usage-center"></section>');
  root.replaceChildren(view);
  let devices=[],busy=false,ticket=0;
  const draw=()=>{
    if(!devices.some(d=>d.id===state.device))state.device="";
    const visible=devices.filter(d=>!state.device||state.device===d.id);
    const filtered=visible.map(d=>({...d,items:d.items.filter(r=>!state.source||r.origin===state.source)}));
    const items=filtered.flatMap(d=>d.items);
    const {cards,other}=quotaViews(devices,visible);
    function cardView({card,device,count}){
      const logo=devices[0]?.logos?.[card.provider];
      if(!card.account)return quota({...card,logo,subtitle:device.label+(card.imported?t(" · 历史"," · History"):"")});
      const accountsForTool=cards.map(g=>g.card).filter(c=>c.account&&c.provider===card.provider)
        .sort((a,b)=>a.account.localeCompare(b.account));
      const number=accountsForTool.indexOf(card)+1;
      return quota({...card,logo,code:accountsForTool.length>1?t("账号 ","Account ")+number:"",
        subtitle:count>1?count+t(" 台设备共用"," computers"):device.label});
    }
    const metrics=metricNames().map((title,i)=>({...measure(items,i),title}));
    const current=metrics[state.metric];
    const key=[...current.values.keys()];
    view.innerHTML=`<div class="uc-line"><h1>${t("用量中心","Usage")}</h1><div class="uc-actions">
      <select data-device aria-label="${t("运行设备","Computer")}">${options([["",t("全部设备","All computers")],...devices.map(d=>[d.id,d.label])],state.device)}</select>
      <button class="icon-btn" data-reload aria-label="${t("刷新","Refresh")}">${icon("refresh")}</button>
      <button class="icon-btn" data-settings aria-label="${t("用量设置","Usage settings")}">${icon("settings")}</button></div></div>
      <div class="uc-line"><h2>${t("账号额度","Account limits")}</h2><small>${t("当前剩余","Remaining")}</small></div>
      <div class="uc-accounts">${cards.map(cardView).join("")||
        `<p>${t("暂未收到额度信息。","No limits reported yet.")}</p>`}</div>
      ${other.length?`<details class="uc-unidentified"><summary>${t("无法确认归属的额度记录","Unattributed quota readings")} (${other.length})</summary>
        <p>${t("这些记录缺少账号标识，可能来自上方已显示的账号。","These readings lack an account ID and may belong to an account shown above.")}</p>
        <div class="uc-accounts">${other.map(cardView).join("")}</div></details>`:""}
      <div class="uc-line"><h2>${t("费用与用量","Cost and tokens")}</h2>
        <div class="uc-actions"><select data-source aria-label="${t("来源","Source")}">${options([["",t("全部来源","All sources")],...["oea","conversation","external"].map(k=>[k,origin(k)])],state.source)}</select>
        <div class="uc-period">${[1,7,30,90].map(n=>`<button data-days="${n}" aria-pressed="${state.days===n}">${n===1?t("今天","Today"):n+t(" 天","d")}</button>`).join("")}</div></div></div>
      <div class="uc-metrics">${metrics.map((v,i)=>`<button aria-pressed="${i===state.metric}" data-metric="${i}">${esc(v.title)}${i===0&&v.estimated?t(" · 估算"," · est."):""}<strong>${v.display.split(" · ").map(text=>`<span>${esc(text)}</span>`).join(" ")}</strong></button>`).join("")}</div>
      <div class="uc-legend"><small>${[t("不含订阅折算","Excludes subscriptions"),t("按 API 价格估算，不计入消费","List-price equivalent, excluded from API cost"),t("已含缓存命中","Includes cache reads")][state.metric]}${current.partial?t(" · 数据不完整"," · Partial"):""}</small>
        ${filtered.filter(d=>d.items.length).map(d=>`<span><i data-swatch="${d.color}"></i>${esc(d.label)}</span>`).join("")}</div>
      ${items.some(r=>r.time_precision==="aggregate")?`<p>${t("Hermes 会话累计按可用记录时间归期，计入合计，不绘入分时图。","Hermes session totals use the available timestamp and are excluded from time charts.")}</p>`:""}
      ${key.map(c=>chart(filtered,state.metric,state.days,c)).join("")}
      ${filtered.filter(d=>d.items.length).map(d=>`<button class="uc-device" data-id="${esc(d.id)}"><i data-swatch="${d.color}"></i>
        ${esc(d.label)} ${d.online?"":esc(t("离线 · ","Offline · ")+new Date(d.updated_at).toLocaleString())}
        <b>${esc(measure(d.items,state.metric).display)}</b>${icon(state.device?"check":"chevron")}</button>`).join("")}
      ${state.device?`<button class="btn" data-clear>${t("查看全部设备","All computers")}</button>`:""}
      <div class="uc-line"><h2>${t("模型明细","Model details")}</h2></div>
      ${visible.flatMap(d=>Object.entries(d.notices||{}).map(([p,status])=>`<small>${esc(d.label)} · ${esc(names[p]||p)} · ${status==="no_history"?t("没有本地历史","No local history"):t("仅显示可用记录","Available records only")}</small>`)).join(" ")}
      ${items.some(r=>r.billing==="unknown")?`<p>${t("未确定付费方式的记录不计入合计。","Unknown billing types are excluded from cost totals. Choose subscription or API in settings.")}</p>`:""}
      ${details(items)||`<p>${t("这段时间暂无用量。","No usage in this period.")}</p>`}`;
    paintMarks(view);
  };
  async function reload(refresh=false){
    const request=++ticket;
    view.setAttribute("aria-busy","true");
    try{
      const response=await rpc("usage.summary",{days:state.days,offset:-new Date().getTimezoneOffset(),refresh});
      if(request!==ticket||!view.isConnected)return;
      devices=response.devices.map((d,i)=>({...d,color:accents[i%accents.length],label:d.name||t("本机","This computer")}));

      draw();
    }catch(err){if(request===ticket&&view.isConnected){devices=[];view.replaceChildren(element(`<div><p>${esc(err.message)}</p><button class="btn" data-reload>${uiText("重试","Retry")}</button></div>`));}}
    finally{if(request===ticket)view.removeAttribute("aria-busy");}
  }
  view.onchange=e=>{
    if(e.target.matches("[data-device]"))state.device=e.target.value;
    if(e.target.matches("[data-source]"))state.source=e.target.value;
    draw();
  };
  view.onclick=async e=>{
    const b=e.target.closest("button");if(!b||busy)return;
    if(b.matches("[data-days]")){state.days=+b.dataset.days;return reload();}
    if(b.matches("[data-reload]"))return reload(true);
    if(b.matches("[data-settings]")){
      busy=true;
      try{const settings=await rpc("usage.settings");if(view.isConnected)configure(settings,devices[0].items,reload);}
      catch(err){notify(err.message,true);}finally{busy=false;}
      return;
    }
    if(b.matches("[data-metric]"))state.metric=+b.dataset.metric;
    if(b.matches("[data-id]"))state.device=state.device?"":b.dataset.id;
    if(b.hasAttribute("data-clear"))state.device="";
    draw();
  };
  app.onPeerChange=()=>{if(view.isConnected)reload();};
  const translate=()=>{if(devices.length&&view.isConnected){devices[0].label=t("本机","This computer");draw();}};
  document.addEventListener("oea-language-change",translate);
  app.disposePeers=()=>{document.removeEventListener("oea-language-change",translate);app.onPeerChange=null;app.disposePeers=null;ticket++;};
  view.innerHTML=`<p role="status">${t("正在读取用量…","Reading usage…")}</p>`;
  await reload();
}
