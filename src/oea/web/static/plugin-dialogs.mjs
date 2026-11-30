/* Guided plugin dialogs: catalog sources, export package, and add-plugin wizard. */
import { $, element, escape, icon, iconButton, modal, notify, confirmRemoval } from "./ui.mjs";
import { listChoices } from "./api-box.mjs";
import { pluginName } from "./library.mjs";
import { FILTERS, pickPath, revealPath, uiCall, uiDownload, uploadPluginZip } from "./file-picker.mjs";
import { reveal } from "./motion.mjs";
import { prepareBrowserSave } from "./browser-files.mjs";

export async function bindCatalogSources(app, content, onChange) {
  const form = $("form", content), list = $("[data-source-list]", content);
  let sequence = 0;
  async function load() {
    const request = ++sequence;
    const { items } = await app.rpc("plugins.sources");
    if (request !== sequence || !content.isConnected) return;
    list.innerHTML = items.map((source, index) => `<article class="v2-panel" data-source-index="${index}">
        <div class="section-heading"><h3>${escape(source.name)}</h3><small>${escape(source.entry_count)} 个插件</small></div>
        <p class="v2-muted">${escape(source.source)}</p><div class="v2-actions">
        ${iconButton("refresh", "刷新插件来源", { "data-refresh-source": true })}
        ${iconButton("trash", "移除插件来源", { className: "danger-text", "data-remove-source": true })}</div></article>`).join("") || '<p class="quiet-state">还没有自定义目录来源。</p>';
    list.onclick = async event => {
      const button = event.target.closest("button");
      if (!button || button.disabled) return;
      const source = items[button.closest("[data-source-index]").dataset.sourceIndex];
      if (button.hasAttribute("data-remove-source")) {
        confirmRemoval("移除插件来源", `移除 ${source.name}`, async () => {
          await app.rpc("plugins.remove_source", { source_id: source.id });
          await changed();
        });
      } else if (button.hasAttribute("data-refresh-source")) {
        button.disabled = true;
        try { await app.rpc("plugins.refresh_source", { source_id: source.id }); await changed(); }
        catch (error) { notify(error.message, true); } finally { button.disabled = false; }
      }
    };
  }
  async function changed() { await Promise.all([load(), onChange()]); }
  form.onsubmit = async event => {
    event.preventDefault();
    const button = $('button[type="submit"]', form) || $("button", form);
    if (button.disabled) return;
    button.disabled = true;
    try {
      await app.rpc("plugins.add_source", { name: form.elements.display.value.trim(), source: form.elements.source.value.trim() });
      form.reset();
      const preview = $("[data-catalog-preview]", content);
      if (preview && preview !== list) preview.innerHTML = "";
      await changed();
      if (typeof document !== "undefined") notify("插件来源已添加");
    } catch (error) { notify(error.message, true); } finally { button.disabled = false; }
  };
  await load();
}

export async function manageCatalogSources(app, refresh) {
  const content = element(`<div>
    <form>
      <div class="field">
        <label>清单文件或网址</label>
        <div class="path-picker">
          <input name="source" required placeholder="选择清单 JSON 或粘贴 https:// 清单网址" autocomplete="off" spellcheck="false">
          ${iconButton("file", "选择清单文件", { "data-pick-catalog": true })}
          ${iconButton("search", "读取清单预览", { "data-inspect-catalog": true })}
        </div>
      </div>
      <label class="field">来源名称<input name="display" required placeholder="读取后自动识别"></label>
      <div data-catalog-preview></div>
      <footer class="dialog-footer">${iconButton("plus", "添加插件来源", { type: "submit", className: "primary" })}</footer>
    </form>
    <section class="plugin-settings-section" data-source-list aria-label="已添加的插件来源"></section>
  </div>`);
  modal("管理插件来源", content, { size: "medium" });

  const form = $("form", content);
  const preview = $("[data-catalog-preview]", content);

  async function inspectCatalog(rawSource) {
    const source = (rawSource || "").trim();
    if (!source) return;
    preview.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    try {
      const info = await uiCall("/api/ui/plugins/inspect-catalog", { body: { source } });
      if (!form.elements.display.value.trim() || form.elements.display.dataset.auto === "true") {
        form.elements.display.value = info.suggested_name || "插件来源";
        form.elements.display.dataset.auto = "true";
      }
      preview.innerHTML = `<div class="preview-card">
        <div class="preview-card-head">
          <div><h4>${escape(form.elements.display.value || info.suggested_name)}</h4></div>
          <span class="meta-chip accent">${info.entry_count}</span>
        </div>
        ${info.items.length ? `<ul class="preview-list">${info.items.slice(0, 12).map(item => `<li>
          <strong>${escape(item.name)}</strong>
          ${item.version ? `<small>v${escape(item.version)}</small>` : ""}
        </li>`).join("")}</ul>` : ""}
      </div>`;
    } catch (error) {
      if (error.code === "UI_HELPER_UNAVAILABLE") {
        if (!form.elements.display.value.trim()) {
          form.elements.display.value = source.split(/[\\/]/).at(-1)?.replace(/\.json$/i, "") || "自定义插件来源";
          form.elements.display.dataset.auto = "true";
        }
        preview.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
      } else {
        preview.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
      }
    }
  }

  form.elements.display.oninput = () => { form.elements.display.dataset.auto = "false"; };
  $("[data-pick-catalog]", content).onclick = async () => {
    try {
      const picked = await pickPath({ mode: "file", category: "plugin_catalog", title: "选择插件清单 JSON", filters: FILTERS.catalogJson, currentValue: form.elements.source.value });
      if (picked.cancelled) return;
      form.elements.source.value = picked.path;
      await inspectCatalog(picked.path);
    } catch (error) { notify(error.message, true); }
  };
  $("[data-inspect-catalog]", content).onclick = () => inspectCatalog(form.elements.source.value);
  form.elements.source.onchange = () => { if (form.elements.source.value.trim()) inspectCatalog(form.elements.source.value); };

  await bindCatalogSources(app, content, refresh);
}

export async function buildPlugin(app) {
  const [servers, skills] = await Promise.all([
    listChoices(app, "mcp.list"),
    listChoices(app, "skills.list", { project_id: null }),
  ]);
  const renderChoices = (records, name) => records.length
    ? `<div class="capability-check-grid">${records.map(({ definition }) => `<label class="capability-check"><input type="checkbox" name="${name}" value="${escape(definition.id)}"><span>${escape(definition.name)}</span></label>`).join("")}</div>`
    : '<p class="quiet-state">暂无可选项</p>';

  const content = element(`<form>
    <label class="field">插件包名称<input name="pluginName" required pattern="[a-z0-9](?:[a-z0-9.-]{0,62}[a-z0-9])?" placeholder="my-toolkit"></label>
    <div class="capability-group">
      <div class="capability-group-head">${icon("plug")}<h3>MCP</h3></div>
      ${renderChoices(servers, "servers")}
    </div>
    <div class="capability-group">
      <div class="capability-group-head">${icon("book")}<h3>Skills</h3></div>
      ${renderChoices(skills, "skills")}
    </div>
    <div data-export-result></div>
    <footer class="dialog-footer">
      ${iconButton("folder", "选择保存位置并导出 ZIP", { "data-save-as": true })}
      ${iconButton("download", "下载插件包 ZIP", { type: "submit", className: "primary", "data-download-zip": true })}
    </footer>
  </form>`);
  modal("导出插件包", content, { size: "medium" });
  const resultHost = $("[data-export-result]", content);
  let key = crypto.randomUUID(), last = "";

  async function buildPackage() {
    if (!content.reportValidity()) return null;
    const checked = name => [...content.querySelectorAll(`[name=${name}]:checked`)].map(node => node.value);
    const name = content.elements.pluginName.value.trim();
    const server_ids = checked("servers"), skill_ids = checked("skills");
    const signature = JSON.stringify([name, server_ids, skill_ids]);
    if (signature !== last) { key = crypto.randomUUID(); last = signature; }
    const built = await app.rpc("plugins.build", { name, server_ids, skill_ids, idempotency_key: key, portable: true });
    return { name, built };
  }

  function showExportResult(title, savedPath = "") {
    resultHost.innerHTML = `<div class="result-banner">
      <div class="result-banner-head">${icon("check")}${escape(title)}</div>
      ${savedPath ? `<p><code>${escape(savedPath)}</code></p><div class="space-before-small v2-actions">${iconButton("folderOpen", "打开所在文件夹", { "data-reveal": true })}</div>` : ""}
    </div>`;
    const revealBtn = $("[data-reveal]", resultHost);
    if (revealBtn) revealBtn.onclick = () => revealPath(savedPath).catch(error => notify(error.message, true));
  }

  $("[data-save-as]", content).onclick = async event => {
    const btn = event.currentTarget;
    if (!content.reportValidity()) return;
    btn.disabled = true;
    try {
      const name = content.elements.pluginName.value.trim() || "plugin";
      const destination = await prepareBrowserSave({ filename: `${name}.zip`, mime: "application/zip", extension: ".zip", id: "oea-plugin-export" });
      if (!destination) return;
      const result = await buildPackage();
      if (!result) return;
      const exported = await uiDownload("/api/ui/plugins/export-zip", { path: result.built.path }, `${name}.zip`, destination);
      showExportResult(`已保存 ${exported.filename}`);
      notify("插件包已导出");
    } catch (error) { notify(error.message, true); } finally { btn.disabled = false; }
  };

  content.onsubmit = async event => {
    event.preventDefault();
    const btn = $("[data-download-zip]", content);
    btn.disabled = true;
    try {
      const result = await buildPackage();
      if (!result) return;
      try {
        const downloaded = await uiDownload("/api/ui/plugins/export-zip", { path: result.built.path }, `${result.name}.zip`);
        showExportResult(`已下载 ${downloaded.filename}`, result.built.path);
      } catch (downloadErr) {
        if (downloadErr.code === "UI_HELPER_UNAVAILABLE") showExportResult("插件包目录已生成", result.built.path);
        else throw downloadErr;
      }
      notify("插件包已导出");
    } catch (error) { notify(error.message, true); } finally { btn.disabled = false; }
  };
}

function renderPluginPreview(info) {
  const comps = info.components || [];
  const ops = info.operations || [];
  return `<div class="preview-card">
    <div class="preview-card-head">
      <div><h4>${escape(info.name)}</h4></div>
      <span class="meta-chip accent">v${escape(info.version || "0.0.0")}</span>
    </div>
    <div class="preview-chips">
      <span class="meta-chip">${icon("plug")}${comps.filter(c => c.kind === "mcp").length} MCP</span>
      <span class="meta-chip">${icon("book")}${comps.filter(c => c.kind === "skill").length} Skill</span>
      ${ops.length ? `<span class="meta-chip">${icon("terminal")}${ops.length} 扩展</span>` : ""}
    </div>
    ${comps.length ? `<ul class="preview-list">${comps.map(c => `<li>
      <strong>${escape(c.name)}</strong>
      <small>${c.kind === "mcp" ? "MCP" : "Skill"}</small>
    </li>`).join("")}</ul>` : ""}
  </div>`;
}

export async function openAddPluginDialog(app, installFn, onInstalled) {
  const content = element(`<div>
    <div class="segmented-bar" role="tablist" aria-label="插件来源">
      <button type="button" class="segmented-pill active" data-source-tab="catalog" title="从列表选择" aria-label="从列表选择">${icon("cube")}</button>
      <button type="button" class="segmented-pill" data-source-tab="zip" title="选择 ZIP 压缩包" aria-label="选择 ZIP 压缩包">${icon("file")}</button>
      <button type="button" class="segmented-pill" data-source-tab="folder" title="选择本地文件夹" aria-label="选择本地文件夹">${icon("folder")}</button>
      <button type="button" class="segmented-pill" data-source-tab="git" title="粘贴 Git 地址" aria-label="粘贴 Git 地址">${icon("branch")}</button>
    </div>
    <div data-source-panel></div>
    <div data-plugin-preview></div>
    <footer class="dialog-footer">
      ${iconButton("check", "安装插件", { className: "primary", "data-confirm-install": true, disabled: true })}
    </footer>
  </div>`);
  const close = modal("添加插件", content, { size: "medium" });
  const panel = $("[data-source-panel]", content);
  const preview = $("[data-plugin-preview]", content);
  const submitBtn = $("[data-confirm-install]", content);

  let tab = "catalog";
  let selectedSource = "";
  let catalogEntries = null;

  function setPreview(info, errorMessage = "", allowDirect = false) {
    if (errorMessage) {
      preview.innerHTML = `<div class="integration-error">${escape(errorMessage)}</div>`;
      submitBtn.disabled = !allowDirect;
      return;
    }
    if (!info) {
      preview.innerHTML = "";
      submitBtn.disabled = true;
      return;
    }
    preview.innerHTML = renderPluginPreview(info);
    submitBtn.disabled = false;
  }

  async function inspect(source, fetch = false, fallbackEntry = null) {
    selectedSource = source.trim();
    if (!selectedSource) { setPreview(null); return; }
    preview.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    submitBtn.disabled = true;
    try {
      const info = await uiCall("/api/ui/plugins/inspect", { body: { source: selectedSource, fetch } });
      setPreview(info);
    } catch (error) {
      if (error.code === "UI_HELPER_UNAVAILABLE") {
        if (fallbackEntry) setPreview({ name: fallbackEntry.name, version: fallbackEntry.version || "1.0.0", components: [], operations: [] });
        else setPreview(null, error.message, true);
      } else {
        setPreview(null, error.message);
      }
    }
  }

  async function renderTab() {
    for (const btn of content.querySelectorAll("[data-source-tab]")) btn.classList.toggle("active", btn.dataset.sourceTab === tab);
    selectedSource = "";
    setPreview(null);

    if (tab === "catalog") {
      panel.innerHTML = `<label class="full-width library-search">${icon("search")}<input type="search" data-cat-search placeholder="搜索插件"></label><div class="catalog-pick-list" data-cat-list><p class="muted-status">${icon("refresh")}</p></div>`;
      if (catalogEntries === null) {
        try { catalogEntries = await listChoices(app, "plugins.catalog"); }
        catch (error) { panel.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`; return; }
      }
      const list = $("[data-cat-list]", panel);
      const drawCatalog = (q = "") => {
        const filtered = catalogEntries.filter(item => `${pluginName(item)} ${item.name} ${item.description || ""} ${item.catalog_name || ""}`.toLocaleLowerCase().includes(q));
        list.innerHTML = filtered.length ? filtered.map((item, idx) => `<button type="button" class="catalog-pick-item ${selectedSource === item.source ? "selected" : ""}" data-cat-index="${idx}" ${item.installed ? "disabled" : ""}>
          <div><strong>${escape(pluginName(item))}</strong></div>
          <span class="meta-chip ${item.installed ? "ok" : ""}">${item.installed ? "已安装" : "v" + escape(item.version || "1.0.0")}</span>
        </button>`).join("") : '<p class="quiet-state">暂无匹配插件</p>';
        for (const row of list.querySelectorAll("[data-cat-index]")) {
          row.onclick = async () => {
            const picked = filtered[Number(row.dataset.catIndex)];
            selectedSource = picked.source;
            for (const other of list.querySelectorAll("[data-cat-index]")) other.classList.toggle("selected", other === row);
            await inspect(picked.source, false, picked);
          };
        }
      };
      $("[data-cat-search]", panel).oninput = e => drawCatalog(e.target.value.trim().toLocaleLowerCase());
      drawCatalog();
    } else if (tab === "zip") {
      panel.innerHTML = `<div class="field">
        <label>ZIP 文件</label>
        <div class="path-picker">
          <input type="text" data-zip-path placeholder="选择 ZIP 或粘贴路径" autocomplete="off" spellcheck="false">
          ${iconButton("file", "选择本地 ZIP", { "data-pick-zip": true })}
          ${iconButton("upload", "上传 ZIP", { "data-upload-zip": true })}
          <input type="file" data-file-upload accept=".zip,application/zip" hidden>
        </div>
      </div>`;
      const input = $("[data-zip-path]", panel);
      const fileInput = $("[data-file-upload]", panel);
      $("[data-pick-zip]", panel).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "file", category: "plugin_zip", title: "选择插件 ZIP 文件", filters: FILTERS.pluginZip, currentValue: input.value });
          if (picked.cancelled) return;
          input.value = picked.path;
          await inspect(picked.path);
        } catch (error) { notify(error.message, true); }
      };
      $("[data-upload-zip]", panel).onclick = () => fileInput.click();
      fileInput.onchange = async () => {
        const file = fileInput.files?.[0];
        if (!file) return;
        preview.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
        submitBtn.disabled = true;
        try {
          const uploaded = await uploadPluginZip(file);
          input.value = uploaded.source;
          selectedSource = uploaded.source;
          setPreview(uploaded.preview);
        } catch (error) { setPreview(null, error.message); }
      };
      input.onchange = () => inspect(input.value);
    } else if (tab === "folder") {
      panel.innerHTML = `<div class="field">
        <label>插件文件夹</label>
        <div class="path-picker">
          <input type="text" data-folder-path placeholder="选择文件夹或粘贴路径" autocomplete="off" spellcheck="false">
          ${iconButton("folder", "选择插件文件夹", { "data-pick-folder": true })}
        </div>
      </div>`;
      const input = $("[data-folder-path]", panel);
      $("[data-pick-folder]", panel).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "folder", category: "plugin_dir", title: "选择插件文件夹", currentValue: input.value });
          if (picked.cancelled) return;
          input.value = picked.path;
          await inspect(picked.path);
        } catch (error) { notify(error.message, true); }
      };
      input.onchange = () => inspect(input.value);
    } else {
      panel.innerHTML = `<div class="field">
        <label>Git 地址（含 #COMMIT）</label>
        <div class="path-picker">
          <input type="text" data-git-url placeholder="https://github.com/org/repo.git#COMMIT" autocomplete="off" spellcheck="false">
          ${iconButton("search", "读取 Git 插件信息", { "data-inspect-git": true })}
        </div>
      </div>`;
      const input = $("[data-git-url]", panel);
      $("[data-inspect-git]", panel).onclick = () => inspect(input.value, true);
      input.onchange = () => { if (input.value.trim()) inspect(input.value, false); };
    }
  }

  const sourceOrder = ["catalog", "zip", "folder", "git"];
  for (const btn of content.querySelectorAll("[data-source-tab]")) {
    btn.onclick = async () => {
      const next = btn.dataset.sourceTab;
      const direction = Math.sign(sourceOrder.indexOf(next) - sourceOrder.indexOf(tab));
      tab = next;
      await renderTab();
      reveal(panel, { direction, distance: 10, duration: 200 });
    };
  }

  submitBtn.onclick = async () => {
    if (!selectedSource || submitBtn.disabled) return;
    submitBtn.disabled = true;
    try {
      const installed = await installFn(selectedSource);
      content.innerHTML = `<div class="result-banner">
        <div class="result-banner-head">${icon("check")}已安装 ${escape(pluginName(installed))}</div>
      </div>
      <footer class="dialog-footer">
        ${iconButton("close", "关闭", { "data-done": true })}
        ${iconButton("settings", "打开插件设置", { className: "primary", "data-open-detail": true })}
      </footer>`;
      $("[data-done]", content).onclick = () => close();
      $("[data-open-detail]", content).onclick = () => { close(); onInstalled?.(installed); };
    } catch (error) {
      notify(error.message, true);
      submitBtn.disabled = false;
    }
  };

  await renderTab();
}
