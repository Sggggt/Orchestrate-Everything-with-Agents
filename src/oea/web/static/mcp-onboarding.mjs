/* Guided MCP onboarding dialogs: import from AI clients, add local config, connect AI clients. */
import { $, escape, icon, iconButton, rpc, notify, modal, element } from "./ui.mjs";
import { codeViewer } from "./code-viewer.mjs";
import { FILTERS, pickPath, revealPath, uiCall } from "./file-picker.mjs";
import { reveal } from "./motion.mjs";

const STATIC_CLIENT_PREVIEWS = {
  codex: '[mcp_servers.oea]\ncommand = "oea"\nargs = ["mcp"]\n',
  antigravity: JSON.stringify({ mcpServers: { oea: { command: "oea", args: ["mcp"], env: { PYTHONDONTWRITEBYTECODE: "1", PYTHONUTF8: "1" } } } }, null, 2),
  other: JSON.stringify({ mcpServers: { oea: { command: "oea", args: ["mcp"] } } }, null, 2),
};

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

export async function showConnectAIClients() {
  const content = element(`<div class="connect-client-flow">
    <div class="client-choice-grid" role="tablist" aria-label="选择 AI 客户端">
      <button type="button" class="client-choice-card active" data-client="codex"><strong>Codex</strong></button>
      <button type="button" class="client-choice-card" data-client="antigravity"><strong>Antigravity</strong></button>
      <button type="button" class="client-choice-card" data-client="other"><strong>其他客户端</strong></button>
    </div>
    <div data-client-panel></div>
    <div data-client-result></div>
    <details class="developer-disclosure">
      <summary>开发者说明</summary>
      <div class="sdk-source">
        <div class="inline-command">${icon("terminal")}<code>oea mcp</code></div>
        <div data-sdk-code></div>
      </div>
    </details>
  </div>`);
  $("[data-sdk-code]", content).append(codeViewer(
    'import asyncio\nfrom oea import PlatformClient\n\nasync def main():\n    async with PlatformClient.from_data_dir() as client:\n        result = await client.call("host.status")\n        print(result)\n\nasyncio.run(main())\n',
    { filename: "client.py", language: "python", download: true },
  ));
  modal("连接 AI 客户端", content, { size: "wide" });

  const panel = $("[data-client-panel]", content);
  const resultHost = $("[data-client-result]", content);
  const order = ["codex", "antigravity", "other"];
  let activeClient = "codex";

  function showWritten(res) {
    const files = res.written_files || [res.config_path];
    resultHost.innerHTML = `<div class="result-banner">
      <div class="result-banner-head">${icon("check")}${escape(res.summary || "配置已保存")}</div>
      <p>${files.map(item => `<code>${escape(item)}</code>`).join(" · ")}</p>
      <div class="result-banner-actions">${iconButton("folderOpen", "打开所在文件夹", { "data-reveal-cfg": true })}</div>
    </div>`;
    $("[data-reveal-cfg]", resultHost).onclick = () => revealPath(res.config_path).catch(error => notify(error.message, true));
  }

  async function renderClient(direction = 0) {
    for (const card of content.querySelectorAll("[data-client]")) card.classList.toggle("active", card.dataset.client === activeClient);
    resultHost.innerHTML = "";
    panel.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    let info;
    try {
      info = await uiCall("/api/ui/clients/configure", { body: { client: activeClient, action: "preview" } });
    } catch (error) {
      if (error.code === "UI_HELPER_UNAVAILABLE") {
        const snippet = STATIC_CLIENT_PREVIEWS[activeClient] || STATIC_CLIENT_PREVIEWS.other;
        panel.innerHTML = `<div class="preview-card"><pre class="field-tight v2-pre">${escape(snippet)}</pre>
          <div class="actions-right v2-actions">${iconButton("copy", "复制配置片段", { "data-copy-fallback": true })}</div></div>`;
        $("[data-copy-fallback]", panel).onclick = async () => {
          try { await navigator.clipboard.writeText(snippet); notify("已复制"); } catch { notify("复制失败", true); }
        };
        return;
      }
      panel.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
      return;
    }

    if (activeClient === "other") {
      panel.innerHTML = `<div class="preview-card">
        <div class="preview-card-head"><div><h4>标准 MCP 配置</h4></div></div>
        <pre class="field-tight v2-pre">${escape(info.preview)}</pre>
        <div class="actions-right v2-actions">
          ${iconButton("copy", "复制配置片段", { "data-copy-client": true })}
          ${iconButton("download", "保存配置文件", { className: "primary", "data-save-other": true })}
        </div>
      </div>`;
      $("[data-copy-client]", panel).onclick = async () => {
        try { await navigator.clipboard.writeText(info.preview); notify("已复制"); } catch { notify("复制失败", true); }
      };
      $("[data-save-other]", panel).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "save", category: "client_save", title: "保存 MCP 配置文件", filters: FILTERS.jsonFile, defaultName: "oea-mcp.json" });
          if (picked.cancelled) return;
          showWritten(await uiCall("/api/ui/clients/configure", { body: { client: "other", action: "save", target_path: picked.path } }));
        } catch (error) { notify(error.message, true); }
      };
    } else {
      panel.innerHTML = `<div class="preview-card">
        <div class="preview-card-head">
          <div><h4>${activeClient === "codex" ? "Codex" : "Antigravity"}</h4></div>
          <span class="meta-chip ${info.exists ? "ok" : ""}">${info.exists ? "合并" : "新建"}</span>
        </div>
        <div class="field-tight field">
          <label>配置文件路径</label>
          <div class="path-picker">
            <input type="text" data-client-target value="${escape(info.config_path)}" autocomplete="off" spellcheck="false">
            ${iconButton("folder", "更改目标文件", { "data-pick-target": true })}
          </div>
        </div>
        <label class="field-tight permission-toggle">
          <input type="checkbox" data-include-skill checked>
          <span>同时安装 OEA Skill</span>
        </label>
        <details class="details-tight developer-disclosure">
          <summary>查看配置片段</summary>
          <pre class="field-tight v2-pre">${escape(info.preview)}</pre>
        </details>
        <div class="actions-right v2-actions">
          ${iconButton("copy", "复制配置片段", { "data-copy-client": true })}
          ${iconButton("download", "另存到其他位置", { "data-save-client": true })}
          ${iconButton("check", "一键生成并合并配置", { className: "primary", "data-apply-client": true })}
        </div>
      </div>`;
      const targetInput = $("[data-client-target]", panel);
      const skillCheck = $("[data-include-skill]", panel);
      $("[data-copy-client]", panel).onclick = async () => {
        try { await navigator.clipboard.writeText(info.preview); notify("已复制"); } catch { notify("复制失败", true); }
      };
      $("[data-pick-target]", panel).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "save", category: "client_save", title: "选择客户端配置文件位置", filters: activeClient === "codex" ? [["TOML (*.toml)", "*.toml"], ["所有文件 (*.*)", "*.*"]] : FILTERS.jsonFile, defaultName: activeClient === "codex" ? "config.toml" : "mcp_config.json", currentValue: targetInput.value });
          if (!picked.cancelled) targetInput.value = picked.path;
        } catch (error) { notify(error.message, true); }
      };
      const apply = async targetPath => {
        const btn = $("[data-apply-client]", panel);
        btn.disabled = true;
        try {
          showWritten(await uiCall("/api/ui/clients/configure", { body: { client: activeClient, action: "apply", target_path: targetPath, include_skill: skillCheck.checked } }));
        } catch (error) { notify(error.message, true); } finally { btn.disabled = false; }
      };
      $("[data-apply-client]", panel).onclick = () => apply(targetInput.value.trim());
      $("[data-save-client]", panel).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "save", category: "client_save", title: "另存客户端配置", filters: activeClient === "codex" ? [["TOML (*.toml)", "*.toml"]] : FILTERS.jsonFile, defaultName: activeClient === "codex" ? "config.toml" : "mcp_config.json", currentValue: targetInput.value });
          if (!picked.cancelled) await apply(picked.path);
        } catch (error) { notify(error.message, true); }
      };
    }
    if (direction) reveal(panel, { direction, distance: 10, duration: 200 });
  }

  for (const card of content.querySelectorAll("[data-client]")) {
    card.onclick = () => {
      const next = card.dataset.client;
      const dir = Math.sign(order.indexOf(next) - order.indexOf(activeClient));
      activeClient = next;
      renderClient(dir);
    };
  }
  await renderClient();
}
