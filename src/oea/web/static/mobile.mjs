import { $, element, escape, modal, notify, icon } from "./ui.mjs";
import { message, uiText } from "./preferences.mjs";

export function mobileDialog() {
  const box=element('<div class="mobile-link"></div>');
  const close=modal(message("手机直连","Connect phone"),box);
  let events,closed=false;
  close.onclose=()=>{closed=true;events?.close();};

  async function request(method="GET",params,id=""){
    const response=await fetch("/api/ui/mobile"+id,{method,headers:{"Content-Type":"application/json"},body:JSON.stringify(params)});
    const {result,error}=await response.json();
    if(!response.ok||error)throw new Error(error?.code);
    return result;
  }
  function failure(error){
    const detail=error.message==="SIGNAL_UNAVAILABLE"?uiText("公网信令服务不可用，请重试或选择 IP 直连。","Signaling unavailable. Try again or connect by IP."):
      error.message==="BIND_FAILED"?uiText("无法监听该地址，请检查本机 IP 或更换端口。","Cannot listen on this address. Check the local IP or change the port."):
      error.message==="INVALID_IP"?uiText("请填写本机可达的 IPv4 或 IPv6 地址。","Enter a reachable IPv4 or IPv6 address on this computer."):
      uiText("连接状态已变化或请求失败，请刷新后再试。","Connection changed or request failed. Refresh and try again.");
    const hint=element(`<div role="alert">${detail} <button class="btn" type="button">${uiText("刷新","Refresh")}</button></div>`);
    $('[role="alert"]',box)?.remove();
    box.append(hint);
    $("button",hint).onclick=refresh;
  }
  function configure(addresses){
    box.innerHTML=`<form>
      <div class="mobile-scope">${icon("phone")}<strong>${uiText("授权手机访问全部项目与会话","Allow access to all projects and sessions")}</strong></div>
      <div class="mobile-mode">
        <button class="btn" type="button" aria-pressed="true" data-rtc>${uiText("公网直连","Internet")}</button>
        <button class="btn" type="button" aria-pressed="false" data-lan>${uiText("IP 直连","IP address")}</button>
        <button class="btn" type="button" aria-pressed="false" data-emulator>${uiText("本机 Android 模拟器","Local Android Emulator")}</button>
      </div>
      <div class="mobile-address"><label>${uiText("本机 IP 地址","Computer IP")}<input name="ip" required list="mobile-ips" autocomplete="off" maxlength="45" value="${escape(addresses[0]||"")}"></label>
      <datalist id="mobile-ips">${addresses.map(ip=>`<option value="${escape(ip)}"></option>`).join("")}</datalist>
      <label>${uiText("端口","Port")}<input type="number" name="port" required min="1" max="65535" value="8892"></label></div>
      <button class="btn primary" type="submit">${uiText("开启直连","Start link")}</button></form>`;
    const form=$("form",box), ip=form.elements.ip, port=form.elements.port;
    const modes=["rtc","lan","emulator"];
    const controls=modes.map(name=>$("[data-"+name+"]",box));
    let selected="rtc",last=ip.value;
    function choose(mode){
      if(selected==="lan")last=ip.value;
      selected=mode;
      ip.value=mode==="emulator"?"127.0.0.1":last;
      ip.readOnly=mode==="emulator";
      ip.disabled=port.disabled=$(".mobile-address",box).hidden=mode==="rtc";
      controls.forEach((btn,i)=>btn.setAttribute("aria-pressed",String(modes[i]===mode)));
    }
    controls.forEach((btn,i)=>btn.onclick=()=>choose(modes[i]));
    choose("rtc");
    form.onsubmit=async e=>{
      e.preventDefault();
      const button=$("button[type=submit]",form),settings=selected==="rtc"?{mode:"rtc"}:{mode:"lan",ip:ip.value.trim(),port:Number(port.value)};
      button.disabled=true;
      controls.forEach(btn=>btn.disabled=true);
      button.innerHTML=uiText("正在连接…","Connecting…");
      try{const info=await request("POST",settings);if(!closed)show(info);}
      catch(error){
        failure(error);
        controls.forEach(btn=>btn.disabled=false);
        button.innerHTML=uiText("开启直连","Start link");
        button.disabled=false;
      }
    };
  }
  function show(info){
    const rtc=info.mode==="rtc";
    const address=rtc?"":(info.address.includes(":")?"["+info.address+"]":info.address)+":"+info.port;
    box.innerHTML=`<div class="mobile-scope">${icon("shield")}<strong>${rtc?uiText("公网直连","Internet"):escape(address)}</strong></div>
      <div role="status"></div><div class="mobile-pair"></div>
      <button class="btn" data-stop>${uiText("关闭直连并撤销配对","Stop link and revoke pairing")}</button>`;
    const pair=$(".mobile-pair",box);
    if(info.code){
      pair.innerHTML=`<strong class="mobile-pin">${escape(info.code)}</strong><canvas></canvas><div class="mobile-mode">
        <button class="btn" data-code>${uiText("复制配对码","Copy code")}</button>
        ${rtc?"":`<button class="btn" data-copy>${uiText("复制连接信息","Copy connection")}</button>`}</div>`;
      const copy=async value=>{
        try {
          await navigator.clipboard.writeText(value);
          notify(message("已复制","Copied"));
        } catch {
          notify(message("复制失败，请扫码连接。","Could not copy. Scan the QR code instead."),true);
        }
      };
      if(!rtc)$("[data-copy]",pair).onclick=()=>copy(`OEA${info.version}|lan|${info.address}|${info.port}|${info.code}`);
      $("[data-code]",pair).onclick=()=>copy(info.code);
      const canvas=$("canvas",pair),ctx=canvas.getContext("2d");
      canvas.width=canvas.height=info.matrix.length*6;
      ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);ctx.fillStyle="#000";
      info.matrix.forEach((row,y)=>[...row].forEach((bit,x)=>{if(bit==="1")ctx.fillRect(6*x,6*y,6,6);}));
    }
    const status=$('[role="status"]',box);
    const update=state=>{
      if(state!=="pairing"&&state!=="signaling")pair.replaceChildren();
      status.innerHTML=state==="signaling"?uiText("正在恢复公网连接…","Restoring signaling…"):state==="online"?uiText("手机已连接","Phone connected"):
        state==="offline"?uiText("等待手机重连","Waiting for reconnection"):
        uiText("输入配对码或扫码","Enter code or scan");
    };
    update(info.online?"online":info.paired?"offline":"pairing");
    events=new EventSource("/api/ui/mobile/"+info.id+"/events");
    events.onmessage=e=>{if(e.data==="closed")refresh();else update(e.data);};
    events.onerror=()=>{status.innerHTML=uiText("正在重新连接电脑…","Reconnecting…");};
    $("[data-stop]",box).onclick=async()=>{try{await request("DELETE",undefined,"/"+info.id);}catch(error){failure(error);}};
  }
  async function refresh(){
    events?.close();
    try{const info=await request();if(!closed){if(info.id)show(info);else configure(info.addresses);}}
    catch(error){failure(error);}
  }
  refresh();
}
