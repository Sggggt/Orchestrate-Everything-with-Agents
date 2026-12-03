import { uiText, message as uiMessage, label as languageLabel, uiAttr } from "./preferences.mjs";
/* Upstream MCP imports and client plugin installation. */
import { $, escape, icon, iconButton, rpc, notify, modal, element } from "./ui.mjs";
import { FILTERS, pickPath, uiCall } from "./file-picker.mjs";

export async function showImportClients({ onImported }) {
  const content = element(`<div>
    <div data-detected-area><p class="muted-status">${icon("refresh")}</p></div>
    <div class="field">
      <label><oea-label data-ui-zh="配置文件" data-ui-en="Configuration file">配置文件</oea-label></label>
      <div class="path-picker">
        <input id="client-config-path" ${uiAttr("placeholder","选择 config.toml / mcp_config.json 或粘贴路径","Choose config.toml or mcp_config.json, or paste a path")} autocomplete="off" spellcheck="false">
        ${iconButton("file", uiMessage("选择配置文件","Choose configuration file"), { id: "pick-client-cfg" })}
        ${iconButton("search", uiMessage("读取服务列表","Read service list"), { id: "load-client-cfg" })}
      </div>
    </div>
    <div id="client-candidates"></div>
    <footer class="dialog-footer">
      ${iconButton("upload", uiMessage("导入选定工具","Import selected tools"), { id: "import-client-submit", className: "primary", disabled: true })}
    </footer>
  </div>`);
  const close = modal(uiMessage("从其他客户端导入工具","Import tools from other clients"), content, { size: "medium" });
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
        candidatesHost.innerHTML = '<p class="quiet-state"><oea-label data-ui-zh="未发现可导入的服务" data-ui-en="No services available to import">未发现可导入的服务</oea-label></p>';
        return;
      }
      candidatesHost.innerHTML = `<div class="catalog-pick-list">${currentItems.map(item => `
        <label class="catalog-pick-item ${item.importable && !item.registered ? "selected" : ""}">
          <input type="checkbox" name="client-server" value="${escape(item.name)}" ${item.importable && !item.registered ? "checked" : ""} ${item.importable && !item.registered ? "" : "disabled"}>
          <div>
            <strong>${escape(item.name)}</strong>
            ${item.error ? `<small>${escape(item.error.message)}</small>` : ""}
          </div>
          <span class="meta-chip ${item.registered ? "ok" : ""}">${item.registered ? uiText("已存在","Already exists") : item.importable ? (item.transport === "stdio" ? uiText("本地","Local") : "HTTP") : uiText("不可用","Unavailable")}</span>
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
      const picked = await pickPath({ mode: "file", category: "client_config", title: languageLabel("选择客户端 MCP 配置文件","Choose client MCP configuration"), filters: FILTERS.clientConfig, currentValue: pathInput.value });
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
      notify(uiMessage(`已导入 ${result.imported.length} 个 MCP 工具${result.skipped.length ? `，跳过 ${result.skipped.length} 个` : ""}${result.errors.length ? `，${result.errors.length} 个失败` : ""}`,`Imported ${result.imported.length} MCP tools. Skipped: ${result.skipped.length}. Failed: ${result.errors.length}.`));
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
      <label><oea-label data-ui-zh="mcp.json 或所在文件夹" data-ui-en="mcp.json or its folder">mcp.json 或所在文件夹</oea-label></label>
      <div class="path-picker">
        <input id="local-mcp-path" ${uiAttr("placeholder","选择文件或文件夹，或粘贴路径","Choose a file or folder, or paste a path")} autocomplete="off" spellcheck="false">
        ${iconButton("file", uiMessage("选择 mcp.json 文件","Choose mcp.json"), { id: "pick-mcp-file" })}
        ${iconButton("folder", uiMessage("选择包含 mcp.json 的文件夹","Choose the folder containing mcp.json"), { id: "pick-mcp-folder" })}
        ${iconButton("search", uiMessage("读取配置预览","Preview configuration"), { id: "inspect-local-mcp" })}
      </div>
    </div>
    <div id="local-mcp-preview"></div>
    <footer class="dialog-footer">
      ${iconButton("check", uiMessage("添加工具","Add tools"), { id: "confirm-local-mcp", className: "primary", disabled: true })}
    </footer>
  </div>`);
  const close = modal(uiMessage("从本地配置添加工具","Add tools from local configuration"), content, { size: "medium" });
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
            <span class="meta-chip ${srv.registered ? "ok" : "accent"}">${srv.registered ? uiText("已登记","Registered") : srv.transport === "stdio" ? uiText("本地","Local") : "HTTP"}</span>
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
            <span class="meta-chip ${item.registered ? "ok" : ""}">${item.registered ? uiText("已存在","Already exists") : item.importable ? uiText("可添加","Available to add") : uiText("不可用","Unavailable")}</span>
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
      const picked = await pickPath({ mode: "file", category: "mcp_config", title: languageLabel("选择 mcp.json 文件","Choose mcp.json"), filters: FILTERS.mcpConfig, currentValue: pathInput.value });
      if (!picked.cancelled) await inspect(picked.path);
    } catch (error) { notify(error.message, true); }
  };
  $("#pick-mcp-folder", content).onclick = async () => {
    try {
      const picked = await pickPath({ mode: "folder", category: "mcp_config", title: languageLabel("选择包含 mcp.json 的文件夹","Choose the folder containing mcp.json"), currentValue: pathInput.value });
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
        notify(uiMessage(`已添加 MCP 工具「${saved.definition.name || saved.definition.id}」`,`Added MCP tool ${saved.definition.name || saved.definition.id}`));
      } else {
        const names = [...preview.querySelectorAll("input[name=local-mcp-item]:checked")].map(el => el.value);
        const result = await uiCall("/api/ui/mcp/import-client", { body: { config_path: inspected.config_path, format: "mcp_servers_json", server_names: names } });
        await onAdded(null);
        close();
        notify(uiMessage(`已添加 ${result.imported.length} 个 MCP 工具`,`Added ${result.imported.length} MCP tools`));
      }
    } catch (error) {
      notify(error.message, true);
      submitBtn.disabled = false;
    }
  };
}

function confirmClientReplacement(name) {
  const content = element(`<div><p><oea-label data-ui-zh="现有 OEA 插件或客户端配置与待安装版本不同。继续安装会先备份冲突文件。" data-ui-en="The installed plugin or client configuration differs. Continuing will back up conflicting files before installation.">现有 OEA 插件或客户端配置与待安装版本不同。继续安装会先备份冲突文件。</oea-label></p>
    <footer class="dialog-footer">
      <button type="button" class="btn" data-cancel><oea-label data-ui-zh="取消" data-ui-en="Cancel">取消</oea-label></button>
      <button type="button" class="btn primary" data-replace><oea-label data-ui-zh="备份并替换" data-ui-en="Back up and replace">备份并替换</oea-label></button>
    </footer></div>`);
  return new Promise(resolve => {
    let replace = false;
    const close = modal(uiMessage(`替换 ${name} 中的 OEA 插件？`,`Replace the OEA plugin in ${name}?`), content, { size: "medium" });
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
    const label = uiMessage(`安装 ${name} 插件`,`Install ${name} plugin`);
    const row = element(`<section class="client-install-row">
      <span class="library-glyph pigment-${color}">${icon(glyph)}</span><h3>${name}</h3>
      ${iconButton("download", label)}</section>`);
    const button = $("button", row);
    function setButton(symbol, title, disabled) {
      button.innerHTML = icon(symbol);
      for (const attr of ["title","aria-label"]) {
        button.setAttribute("data-ui-"+attr+"-zh",title.zh);
        button.setAttribute("data-ui-"+attr+"-en",title.en);
        button.setAttribute(attr,String(title));
      }
      button.disabled = disabled;
    }
    button.onclick = async () => {
      setButton("clock", uiMessage(`正在安装 ${name} 插件`,`Installing ${name} plugin`), true);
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
        if (!receipt?.installed) throw new Error(languageLabel("宿主未确认插件安装成功。","The host has not confirmed installation."));
        installed = true;
        const result = receipt.reused ? uiMessage(`${name} 已装有此版本插件`,`This plugin version is already installed in ${name}`) : uiMessage(`${name} 插件已安装`,`Installed the ${name} plugin`);
        setButton("check", result, true);
        notify(receipt.requires_client_reload ? uiMessage(result.zh+`，请重新加载 ${name}。`,result.en+`. Reload ${name}.`) : result);
      } catch (error) {
        notify(error.code === "CLIENT_PROFILE_UNAVAILABLE" ? uiMessage(`请关闭 ${name} 后重试安装。`,`Close ${name} and retry installation.`) : error.message, true);
      } finally {
        button.removeAttribute("aria-busy");
        if (!installed) setButton("download", label, false);
      }
    };
    content.append(row);
  }
  const close = modal(uiMessage("安装客户端插件","Install client plugin"), content);
  close.onclose = () => { dismissed = true; };
}
