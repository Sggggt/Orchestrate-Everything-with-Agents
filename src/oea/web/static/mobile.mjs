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
    const detail=error.message==="BIND_FAILED"?uiText("无法监听该地址，请检查本机 IP 或更换端口。","Cannot listen on this address. Check the local IP or change the port."):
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
        <button class="btn" type="button" aria-pressed="true" data-lan>${uiText("局域网或可达 IP","Network IP")}</button>
        <button class="btn" type="button" aria-pressed="false" data-emulator>${uiText("本机 Android 模拟器","Local Android Emulator")}</button>
      </div>
      <div class="mobile-address"><label>${uiText("本机 IP 地址","Computer IP")}<input name="ip" required list="mobile-ips" autocomplete="off" maxlength="45" value="${escape(addresses[0]||"")}"></label>
      <datalist id="mobile-ips">${addresses.map(ip=>`<option value="${escape(ip)}"></option>`).join("")}</datalist>
      <label>${uiText("端口","Port")}<input type="number" name="port" required min="1" max="65535" value="8892"></label></div>
      <button class="btn primary" type="submit">${uiText("开启直连","Start link")}</button></form>`;
    const ip=$("input[name=ip]",box),lan=$("[data-lan]",box),emu=$("[data-emulator]",box);
    let last=ip.value;
    function mode(local){
      if(!ip.readOnly)last=ip.value;
      ip.value=local?"127.0.0.1":last;
      ip.readOnly=local;
      lan.setAttribute("aria-pressed",String(!local));
      emu.setAttribute("aria-pressed",String(local));
    }
    lan.onclick=()=>mode(false);
    emu.onclick=()=>mode(true);
    mode(false);
    $("form",box).onsubmit=async e=>{
      e.preventDefault();
      const form=e.currentTarget,button=$("button[type=submit]",form);
      button.disabled=true;
      try{const info=await request("POST",{ip:form.elements.ip.value.trim(),port:Number(form.elements.port.value)});if(!closed)show(info);}
      catch(error){failure(error);button.disabled=false;}
    };
  }
  function show(info){
    const address=(info.address.includes(":")?"["+info.address+"]":info.address)+":"+info.port;
    box.innerHTML=`<div class="mobile-scope">${icon("shield")}<strong>${escape(address)}</strong></div>
      <div role="status"></div><div class="mobile-pair"></div>
      <button class="btn" data-stop>${uiText("关闭直连并撤销配对","Stop link and revoke pairing")}</button>`;
    const pair=$(".mobile-pair",box);
    if(info.code){
      pair.innerHTML=`<canvas></canvas><div class="mobile-mode">
        <button class="btn" data-copy>${uiText("复制连接信息","Copy connection")}</button>
        <button class="btn" data-code>${uiText("复制配对码","Copy code")}</button></div>`;
      const copy=async value=>{
        try {
          await navigator.clipboard.writeText(value);
          notify(message("已复制","Copied"));
        } catch {
          notify(message("复制失败，请扫码连接。","Could not copy. Scan the QR code instead."),true);
        }
      };
      $("[data-copy]",pair).onclick=()=>copy(`OEA${info.version}|${info.address}|${info.port}|${info.code}`);
      $("[data-code]",pair).onclick=()=>copy(info.code);
      const canvas=$("canvas",pair),ctx=canvas.getContext("2d");
      canvas.width=canvas.height=info.matrix.length*6;
      ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);ctx.fillStyle="#000";
      info.matrix.forEach((row,y)=>[...row].forEach((bit,x)=>{if(bit==="1")ctx.fillRect(6*x,6*y,6,6);}));
    }
    const status=$('[role="status"]',box);
    const update=state=>{
      if(state!=="pairing")pair.replaceChildren();
      status.innerHTML=state==="online"?uiText("手机已连接","Phone connected"):
        state==="offline"?uiText("等待手机重连","Waiting for reconnection"):
        uiText("扫码连接","Scan to connect");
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
