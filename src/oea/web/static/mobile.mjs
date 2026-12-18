import { $, element, escape, modal, notify, icon } from "./ui.mjs";
import { message, uiAttr, uiText } from "./preferences.mjs";

const modes = {
  default: ["自动", "Automatic"],
  custom: ["自建中继", "Custom relay"],
  disabled: ["仅直连", "Direct only"],
};
const states = {
  pairing: ["用手机扫码或粘贴配对信息，5 分钟内有效", "Scan or paste the invitation within 5 minutes"],
  online: ["手机已连接", "Phone connected"],
  "online-direct": ["手机已连接 · 直连", "Phone connected · Direct"],
  "online-relay": ["手机已连接 · 中继", "Phone connected · Relay"],
  offline: ["等待手机重连", "Waiting for reconnection"],
};
const failures = {
  INVALID_PROJECT: ["项目已变化，请刷新工作台后重新选择。", "Project list changed. Refresh the workbench and select again."],
  BIND_FAILED: ["无法启动连接，请检查本机网络。", "Could not start the link. Check your network."],
  RELAY_UNAVAILABLE: ["中继暂时不可用，请检查网络或切换连接方式。", "Relay unavailable. Check your network or change the connection mode."],
  INVALID_REQUEST: ["请检查中继地址。仅支持不含账号、密码和路径的 HTTPS 地址。", "Check the relay URLs. Use HTTPS without credentials or paths."],
  NO_DIRECT_ADDRESS: ["没有可用的直连地址。请连接局域网或启用中继。", "No direct address available. Join a local network or enable relays."],
  INVITATION_TOO_LONG: ["配对信息过长，请减少中继地址或缩短网址。", "Invitation too long. Use fewer or shorter relay URLs."],
};

export function mobileDialog(projects = [], current = null) {
  const box = element('<div class="mobile-link"></div>');
  const close = modal(message("手机直连", "Connect phone"), box);
  let events, closed = false;
  close.onclose = () => { closed = true; events?.close(); };

  async function request(method = "GET", params, id = "") {
    const response = await fetch("/api/ui/mobile" + id, {
      method, headers: {"Content-Type":"application/json"}, body: JSON.stringify(params),
    });
    const {result, error} = await response.json();
    if (!response.ok || error) throw new Error(error?.code);
    return result;
  }
  function failure(error) {
    const detail = failures[error.message] ?? ["连接状态已变化或请求失败，请刷新后再试。", "Connection changed or request failed. Refresh and try again."];
    const hint = element(`<div role="alert">${uiText(...detail)} <button class="btn" type="button">${uiText("刷新", "Refresh")}</button></div>`);
    $('[role="alert"]', box)?.remove();
    box.append(hint);
    $("button", hint).onclick = refresh;
  }
  function configure() {
    box.innerHTML = `<form>
      <div class="mobile-scope">${icon("phone")}<strong>${uiText("授权一台手机", "Authorize one phone")}</strong></div>
      <fieldset>
        <legend>${uiText("访问范围", "Access")}</legend>
        <label><input type="checkbox" name="limited" ${projects.length ? "" : "disabled"}> ${uiText("只允许选中的项目", "Only selected projects")}</label>
        <div data-projects hidden>${projects.map(p => `<label><input type="checkbox" name="project" value="${escape(p.id)}" ${current?.id === p.id ? "checked" : ""}> ${escape(p.name)}</label>`).join("")}</div>
        <div class="mobile-help" data-access></div>
        <label><input type="checkbox" name="remember"> ${uiText("宿主重启后仍记住此设备", "Remember this device across Host restarts")}</label>
      </fieldset>
      <fieldset>
        <legend>${uiText("连接方式", "Connection mode")}</legend>
        <div class="mobile-mode">${Object.entries(modes).map(([mode, label]) =>
          `<button class="btn" type="button" aria-pressed="${mode === "default"}" data-mode="${mode}">${uiText(...label)}</button>`).join("")}</div>
        <div class="mobile-help"></div>
        <label hidden>${uiText("HTTPS 中继地址（每行一个，最多三个）", "HTTPS relay URLs (one per line, up to three)")}
          <textarea rows="3" name="urls" spellcheck="false" autocomplete="off" placeholder="https://relay.example.com"></textarea>
        </label>
      </fieldset>
      <button class="btn primary" type="submit">${uiText("开启直连", "Start link")}</button></form>`;
    const form = $("form", box), urls = form.elements.urls;
    const limited = form.elements.limited, choices = $("[data-projects]", form);
    const selection = () => limited.checked ? [...choices.querySelectorAll(":checked")].map(input => input.value) : null;
    function scope() {
      choices.hidden = !limited.checked;
      $("[data-access]", form).innerHTML = access(selection());
      $("button[type=submit]", form).disabled = limited.checked && !selection().length;
    }
    limited.onchange = choices.onchange = scope;
    scope();
    const controls = form.querySelectorAll("[data-mode]");
    const help = {
      default: ["优先直连，必要时通过公共中继转发加密数据。", "Connect directly when possible. Public relays forward encrypted data when needed."],
      custom: ["使用指定的 iroh 中继，不使用公共发现服务。", "Use your own iroh relays without public discovery."],
      disabled: ["通过可达的网络地址连接，不使用中继或公共发现服务。", "Connect to a reachable address without relays or public discovery."],
    };
    let selected;
    function choose(mode) {
      selected = mode;
      urls.disabled = urls.parentElement.hidden = mode !== "custom";
      urls.required = !urls.disabled;
      $(".mobile-mode + .mobile-help", box).innerHTML = uiText(...help[mode]);
      controls.forEach(btn => btn.setAttribute("aria-pressed", String(btn.dataset.mode === mode)));
      $('[role="alert"]', box)?.remove();
    }
    controls.forEach(btn => btn.onclick = () => choose(btn.dataset.mode));
    choose("default");
    form.onsubmit = async e => {
      e.preventDefault();
      const button = $("button[type=submit]", form);
      const relay_urls = urls.disabled ? [] : urls.value.split("\n").map(s => s.trim()).filter(Boolean);
      const options = {relay_mode: selected, relay_urls, project_ids: selection(), remember: form.elements.remember.checked};
      button.disabled = true;
      for (const fieldset of form.querySelectorAll("fieldset")) fieldset.disabled = true;
      button.innerHTML = uiText("正在连接…", "Connecting…");
      try {
        const info = await request("POST", options);
        if (!closed) show(info);
      } catch (error) {
        failure(error);
        button.disabled = false;
        for (const fieldset of form.querySelectorAll("fieldset")) fieldset.disabled = false;
        button.innerHTML = uiText("开启直连", "Start link");
      }
    };
  }
  function access(ids) {
    const names = ids?.map(id => projects.find(p => p.id === id)?.name ?? id);
    const scope = ids ? uiText("仅限所选项目 · {0}。", "Selected projects only · {0}. ", names.join("、")) :
      uiText("允许访问所有普通项目、会话和全局 Agent 设置。", "Access all ordinary projects, sessions and global Agent settings. ");
    return scope + uiText("手机可发起任务、归档和调用电脑上已登录的 Codex 与 Antigravity。项目选择不限制第三方工具自身的文件权限。关闭直连或在线解绑即撤权。", "The phone can run tasks, archive items and use signed-in Codex and Antigravity clients. Their own file permissions still apply. Stop the link or unpair online to revoke access.");
  }
  function show(info) {
    box.innerHTML = `<div class="mobile-scope">${icon("shield")}<strong>${uiText(...modes[info.relay_mode])}</strong></div>
      <div class="mobile-help">${access(info.project_ids)}</div>
      <strong>${info.remember ? uiText("重启后保留配对", "Pairing survives restart") : uiText("临时配对，宿主退出后失效", "Temporary pairing ends on Host exit")}</strong>
      <div role="status"></div><div class="mobile-pair"></div>
      <button class="btn" data-stop>${uiText("关闭直连并撤销配对", "Stop link and revoke pairing")}</button>`;
    const pair = $(".mobile-pair", box);
    if (info.code) {
      pair.innerHTML = `<canvas ${uiAttr("aria-label", "配对二维码", "Pairing QR code")}></canvas>
        <div>${uiText("核对码", "Verification code")} <strong class="mobile-pin">${escape(info.code)}</strong></div>
        <button class="btn primary" data-copy>${uiText("复制配对信息", "Copy invitation")}</button>`;
      $("[data-copy]", pair).onclick = async () => {
        try {
          await navigator.clipboard.writeText(info.invitation);
          notify(message("已复制配对信息", "Invitation copied"));
        } catch {
          notify(message("复制失败，请扫码连接。", "Could not copy. Scan the QR code instead."), true);
        }
      };
      const canvas = $("canvas", pair), ctx = canvas.getContext("2d");
      const scale = Math.max(2, Math.floor(340 / info.matrix.length));
      canvas.width = canvas.height = info.matrix.length * scale;
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#000";
      info.matrix.forEach((row, y) => [...row].forEach((bit, x) => {
        if (bit === "1") ctx.fillRect(scale * x, scale * y, scale, scale);
      }));
    }
    const status = $('[role="status"]', box);
    const update = state => {
      if (state !== "pairing") pair.replaceChildren();
      status.innerHTML = uiText(...states[state]);
    };
    update(info.state);
    events = new EventSource("/api/ui/mobile/" + info.id + "/events");
    events.onmessage = e => { if (e.data === "closed") refresh(); else update(e.data); };
    events.onerror = () => { status.innerHTML = uiText("正在重新连接电脑…", "Reconnecting…"); };
    $("[data-stop]", box).onclick = async () => {
      try { await request("DELETE", undefined, "/" + info.id); }
      catch (error) { failure(error); }
    };
  }
  async function refresh() {
    events?.close();
    try {
      const info = await request();
      if (closed) return;
      if (info.restore_error) {
        box.innerHTML = `<p>${uiText("未能恢复已记住的设备。请检查网络或端口后重试，也可撤销配对。", "Could not reconnect. Check the network and port, or revoke the saved pairing.")}</p>
          <button class="btn" data-retry>${uiText("重试", "Retry")}</button>
          <button class="btn" data-revoke>${uiText("撤销配对", "Revoke pairing")}</button>`;
        $("[data-retry]", box).onclick = () => request("POST", {}, "/restore").then(refresh).catch(failure);
        $("[data-revoke]", box).onclick = () => request("DELETE", undefined, "/saved").then(refresh).catch(failure);
      } else if (info.id) show(info); else configure();
    } catch (error) { failure(error); }
  }
  refresh();
}
