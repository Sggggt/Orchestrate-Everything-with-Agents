/* Upstream MCP imports and client plugin installation. */
import { $, escape, icon, iconButton, rpc, notify, modal, element } from "./ui.mjs";
import { FILTERS, pickPath, uiCall } from "./file-picker.mjs";

export async function showImportClients({ onImported }) {
  const content = element(`<div>
    <div data-detected-area><p class="muted-status">${icon("refresh")}</p></div>
    <div class="field">
      <label>配置文件</label>
      <div class="path-picker">
        <input id="client-config-path" placeholder="选择 config.toml / mcp_config.json 或粘贴路径" autocomplete="off" spellcheck="false">
        ${iconButton("file", "选择配置文件", { id: "pick-client-cfg" })}
        ${iconButton("search", "读取服务列表", { id: "load-client-cfg" })}
      </div>
    </div>
    <div id="client-candidates"></div>
    <footer class="dialog-footer">
      ${iconButton("upload", "导入选定工具", { id: "import-client-submit", className: "primary", disabled: true })}
    </footer>
  </div>`);
  const close = modal("从其他客户端导入工具", content, { size: "medium" });
  const detectedArea = $("[data-detected-area]", content);
  const pathInput = $("#client-config-path", content);
  const candidatesHost = $("#client-candidates", content);
  const importBtn = $("#import-client-submit", content);

  let currentFormat = "auto", currentPath = "", currentItems = [];

  function syncSelection() {
    const selected = [...candidatesHost.querySelectorAll("input[name=client-server]:checked")].length;
    importBtn.disabled = selected === 0;
  }

  async function readConfig(configPath, fmt = "auto") {
    const cleaned = (configPath || "").trim();
    if (!cleaned) return;
    currentPath = cleaned;
    currentFormat = fmt;
    pathInput.value = cleaned;
    candidatesHost.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    importBtn.disabled = true;
    try {
      let page;
      try {
        page = await uiCall("/api/ui/mcp/client-candidates", { body: { config_path: cleaned, format: fmt } });
      } catch (err) {
        if (err.code === "UI_HELPER_UNAVAILABLE" && cleaned.toLowerCase().endsWith(".toml")) {
          page = { ...(await rpc("mcp.codex_candidates", { config_path: cleaned })), format: "codex_toml" };
        } else throw err;
      }
      currentFormat = page.format || fmt;
      currentItems = page.items || [];
      if (!currentItems.length) {
        candidatesHost.innerHTML = '<p class="quiet-state">未发现可导入的服务</p>';
        return;
      }
      candidatesHost.innerHTML = `<div class="catalog-pick-list">${currentItems.map(item => `
        <label class="catalog-pick-item ${item.importable && !item.registered ? "selected" : ""}">
          <input type="checkbox" name="client-server" value="${escape(item.name)}" ${item.importable && !item.registered ? "checked" : ""} ${item.importable && !item.registered ? "" : "disabled"}>
          <div>
            <strong>${escape(item.name)}</strong>
            ${item.error ? `<small>${escape(item.error.message)}</small>` : ""}
          </div>
          <span class="meta-chip ${item.registered ? "ok" : ""}">${item.registered ? "已存在" : item.importable ? (item.transport === "stdio" ? "本地" : "HTTP") : "不可用"}</span>
        </label>`).join("")}</div>`;
      for (const box of candidatesHost.querySelectorAll("input[name=client-server]")) {
        box.onchange = () => {
          box.closest(".catalog-pick-item").classList.toggle("selected", box.checked);
          syncSelection();
        };
      }
      syncSelection();
    } catch (error) {
      candidatesHost.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
      importBtn.disabled = true;
    }
  }

  async function pickConfigFile() {
    try {
      const picked = await pickPath({ mode: "file", category: "client_config", title: "选择客户端 MCP 配置文件", filters: FILTERS.clientConfig, currentValue: pathInput.value });
      if (!picked.cancelled) await readConfig(picked.path, "auto");
    } catch (error) { notify(error.message, true); }
  }

  $("#pick-client-cfg", content).onclick = pickConfigFile;
  $("#load-client-cfg", content).onclick = () => readConfig(pathInput.value, "auto");
  pathInput.onchange = () => { if (pathInput.value.trim()) readConfig(pathInput.value, "auto"); };

  importBtn.onclick = async () => {
    const names = [...candidatesHost.querySelectorAll("input[name=client-server]:checked")].map(el => el.value);
    if (!names.length) return;
    importBtn.disabled = true;
    try {
      let result;
      try {
        result = await uiCall("/api/ui/mcp/import-client", { body: { config_path: currentPath, format: currentFormat, server_names: names } });
      } catch (err) {
        if (err.code === "UI_HELPER_UNAVAILABLE" && currentPath.toLowerCase().endsWith(".toml")) {
          result = await rpc("mcp.import_codex", { config_path: currentPath, server_names: names });
        } else throw err;
      }
      await onImported();
      close();
      notify(`已导入 ${result.imported.length} 个 MCP 工具${result.skipped.length ? `，跳过 ${result.skipped.length} 个` : ""}${result.errors.length ? `，${result.errors.length} 个失败` : ""}`);
    } catch (error) {
      notify(error.message, true);
      importBtn.disabled = false;
    }
  };

  try {
    const detected = await uiCall("/api/ui/mcp/detect-clients", { method: "GET" });
    const found = (detected.items || []).filter(item => item.exists);
    if (found.length) {
      detectedArea.innerHTML = `<div class="detected-clients">${found.map((item, idx) => `<button type="button" class="detected-client-chip ${idx === 0 ? "active" : ""}" data-detected-idx="${idx}">${icon("check")}${escape(item.name)}</button>`).join("")}</div>`;
      for (const btn of detectedArea.querySelectorAll("[data-detected-idx]")) {
        btn.onclick = () => {
          for (const other of detectedArea.querySelectorAll("[data-detected-idx]")) other.classList.toggle("active", other === btn);
          const item = found[Number(btn.dataset.detectedIdx)];
          readConfig(item.config_path, item.format);
        };
      }
      await readConfig(found[0].config_path, found[0].format);
    } else {
      detectedArea.innerHTML = "";
    }
  } catch {
    detectedArea.innerHTML = "";
  }
}

export async function showLocalMCPConfig({ onAdded }) {
  const content = element(`<div>
    <div class="field">
      <label>mcp.json 或所在文件夹</label>
      <div class="path-picker">
        <input id="local-mcp-path" placeholder="选择文件或文件夹，或粘贴路径" autocomplete="off" spellcheck="false">
        ${iconButton("file", "选择 mcp.json 文件", { id: "pick-mcp-file" })}
        ${iconButton("folder", "选择包含 mcp.json 的文件夹", { id: "pick-mcp-folder" })}
        ${iconButton("search", "读取配置预览", { id: "inspect-local-mcp" })}
      </div>
    </div>
    <div id="local-mcp-preview"></div>
    <footer class="dialog-footer">
      ${iconButton("check", "添加工具", { id: "confirm-local-mcp", className: "primary", disabled: true })}
    </footer>
  </div>`);
  const close = modal("从本地配置添加工具", content, { size: "medium" });
  const pathInput = $("#local-mcp-path", content);
  const preview = $("#local-mcp-preview", content);
  const submitBtn = $("#confirm-local-mcp", content);

  let inspected = null, directDir = "";

  async function inspect(rawPath) {
    const value = (rawPath || "").trim();
    if (!value) return;
    pathInput.value = value;
    preview.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    submitBtn.disabled = true;
    directDir = "";
    try {
      inspected = await uiCall("/api/ui/mcp/inspect-local", { body: { path: value } });
      if (inspected.mode === "directory") {
        const srv = inspected.server;
        preview.innerHTML = `<div class="preview-card">
          <div class="preview-card-head">
            <div><h4>${escape(srv.name)}</h4></div>
            <span class="meta-chip ${srv.registered ? "ok" : "accent"}">${srv.registered ? "已登记" : srv.transport === "stdio" ? "本地" : "HTTP"}</span>
          </div>
          <p class="v2-muted"><code>${escape(srv.transport === "stdio" ? srv.command.join(" ") : srv.url)}</code></p>
        </div>`;
        submitBtn.disabled = !!srv.registered;
      } else {
        const items = inspected.items || [];
        preview.innerHTML = `<div class="catalog-pick-list">${items.map(item => `
          <label class="catalog-pick-item ${item.importable && !item.registered ? "selected" : ""}">
            <input type="checkbox" name="local-mcp-item" value="${escape(item.name)}" ${item.importable && !item.registered ? "checked" : ""} ${item.importable && !item.registered ? "" : "disabled"}>
            <div><strong>${escape(item.name)}</strong>${item.error ? `<small>${escape(item.error.message)}</small>` : ""}</div>
            <span class="meta-chip ${item.registered ? "ok" : ""}">${item.registered ? "已存在" : item.importable ? "可添加" : "不可用"}</span>
          </label>`).join("")}</div>`;
        const updateCount = () => {
          submitBtn.disabled = preview.querySelectorAll("input[name=local-mcp-item]:checked").length === 0;
        };
        for (const box of preview.querySelectorAll("input[name=local-mcp-item]")) {
          box.onchange = () => { box.closest(".catalog-pick-item").classList.toggle("selected", box.checked); updateCount(); };
        }
        updateCount();
      }
    } catch (error) {
      inspected = null;
      if (error.code === "UI_HELPER_UNAVAILABLE") {
        directDir = value.replace(/[\\/]mcp\.json$/i, "");
        preview.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
        submitBtn.disabled = !directDir;
      } else {
        preview.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
        submitBtn.disabled = true;
      }
    }
  }

  $("#pick-mcp-file", content).onclick = async () => {
    try {
      const picked = await pickPath({ mode: "file", category: "mcp_config", title: "选择 mcp.json 文件", filters: FILTERS.mcpConfig, currentValue: pathInput.value });
      if (!picked.cancelled) await inspect(picked.path);
    } catch (error) { notify(error.message, true); }
  };
  $("#pick-mcp-folder", content).onclick = async () => {
    try {
      const picked = await pickPath({ mode: "folder", category: "mcp_config", title: "选择包含 mcp.json 的文件夹", currentValue: pathInput.value });
      if (!picked.cancelled) await inspect(picked.path);
    } catch (error) { notify(error.message, true); }
  };
  $("#inspect-local-mcp", content).onclick = () => inspect(pathInput.value);
  pathInput.onchange = () => { if (pathInput.value.trim()) inspect(pathInput.value); };

  submitBtn.onclick = async () => {
    if ((!inspected && !directDir) || submitBtn.disabled) return;
    submitBtn.disabled = true;
    try {
      if (directDir || inspected.mode === "directory") {
        const saved = await rpc("mcp.register_directory", { directory: directDir || inspected.directory });
        await onAdded(saved.definition.id);
        close();
        notify(`已添加 MCP 工具「${saved.definition.name || saved.definition.id}」`);
      } else {
        const names = [...preview.querySelectorAll("input[name=local-mcp-item]:checked")].map(el => el.value);
        const result = await uiCall("/api/ui/mcp/import-client", { body: { config_path: inspected.config_path, format: "mcp_servers_json", server_names: names } });
        await onAdded(null);
        close();
        notify(`已添加 ${result.imported.length} 个 MCP 工具`);
      }
    } catch (error) {
      notify(error.message, true);
      submitBtn.disabled = false;
    }
  };
}

function confirmClientReplacement(name) {
  const content = element(`<div><p>现有 OEA 插件或客户端配置与待安装版本不同。继续安装会先备份冲突文件。</p>
    <footer class="dialog-footer">
      <button type="button" class="btn" data-cancel>取消</button>
      <button type="button" class="btn primary" data-replace>备份并替换</button>
    </footer></div>`);
  return new Promise(resolve => {
    let replace = false;
    const close = modal(`替换 ${name} 中的 OEA 插件？`, content, { size: "medium" });
    close.onclose = () => resolve(replace);
    $("[data-cancel]", content).onclick = close;
    $("[data-replace]", content).onclick = () => { replace = true; close(); };
  });
}

export function showClientInstaller() {
  const content = element('<div class="client-installer"></div>');
  let dismissed = false;
  for (const [name, client, glyph, color] of [
    ["Codex", "codex", "terminal", "iris"],
    ["Antigravity", "antigravity", "layers", "ocean"],
  ]) {
    const label = `安装 ${name} 插件`;
    const row = element(`<section class="client-install-row">
      <span class="library-glyph pigment-${color}">${icon(glyph)}</span><h3>${name}</h3>
      ${iconButton("download", label)}</section>`);
    const button = $("button", row);
    function setButton(symbol, title, disabled) {
      button.innerHTML = icon(symbol);
      button.title = title;
      button.setAttribute("aria-label", title);
      button.disabled = disabled;
    }
    button.onclick = async () => {
      setButton("clock", `正在安装 ${name} 插件`, true);
      button.setAttribute("aria-busy", "true");
      let installed = false;
      try {
        let receipt;
        try {
          receipt = await uiCall("/api/ui/clients/install", { body: { client } });
        } catch (error) {
          if (error.code !== "INTEGRATION_CONFLICT") throw error;
          if (dismissed || !await confirmClientReplacement(name)) return;
          receipt = await uiCall("/api/ui/clients/install", { body: { client, replace: true } });
        }
        if (!receipt?.installed) throw new Error("宿主未确认插件安装成功。");
        installed = true;
        const result = receipt.reused ? `${name} 已装有此版本插件` : `${name} 插件已安装`;
        setButton("check", result, true);
        notify(result + (receipt.requires_client_reload ? `，请重新加载 ${name}。` : "。"));
      } catch (error) {
        notify(error.code === "CLIENT_PROFILE_UNAVAILABLE" ? `请关闭 ${name} 后重试安装。` : error.message, true);
      } finally {
        button.removeAttribute("aria-busy");
        if (!installed) setButton("download", label, false);
      }
    };
    content.append(row);
  }
  const close = modal("安装客户端插件", content);
  close.onclose = () => { dismissed = true; };
}
