import { localizedText } from "./library.mjs";
import { message as uiMessage, label as languageLabel, uiText, uiAttr } from "./preferences.mjs";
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
        <div class="section-heading"><h3>${escape(source.name)}</h3><small>${uiText("{0} 个插件","{0} plugins",source.entry_count)}</small></div>
        <p class="v2-muted">${escape(source.source)}</p><div class="v2-actions">
        ${iconButton("refresh", uiMessage("刷新插件来源","Refresh plugin source"), { "data-refresh-source": true })}
        ${iconButton("trash", uiMessage("移除插件来源","Remove plugin source"), { className: "danger-text", "data-remove-source": true })}</div></article>`).join("") || '<p class="quiet-state"><oea-label data-ui-zh="还没有自定义目录来源。" data-ui-en="No custom directory sources yet.">还没有自定义目录来源。</oea-label></p>';
    list.onclick = async event => {
      const button = event.target.closest("button");
      if (!button || button.disabled) return;
      const source = items[button.closest("[data-source-index]").dataset.sourceIndex];
      if (button.hasAttribute("data-remove-source")) {
        confirmRemoval(uiMessage("移除插件来源","Remove plugin source"), uiMessage("移除 {0}","Remove {0}",source.name), async () => {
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
      if (typeof document !== "undefined") notify(uiMessage("插件来源已添加","Plugin source added"));
    } catch (error) { notify(error.message, true); } finally { button.disabled = false; }
  };
  await load();
}

export async function manageCatalogSources(app, refresh) {
  const content = element(`<div>
    <form>
      <div class="field">
        <label><oea-label data-ui-zh="清单文件或网址" data-ui-en="Manifest file or URL">清单文件或网址</oea-label></label>
        <div class="path-picker">
          <input name="source" required ${uiAttr("placeholder","选择清单 JSON 或粘贴 https:// 清单网址","Choose a JSON manifest or paste its HTTPS URL")} autocomplete="off" spellcheck="false">
          ${iconButton("file", uiMessage("选择清单文件","Choose manifest"), { "data-pick-catalog": true })}
          ${iconButton("search", uiMessage("读取清单预览","Preview manifest"), { "data-inspect-catalog": true })}
        </div>
      </div>
      <label class="field"><oea-label data-ui-zh="来源名称" data-ui-en="Source name">来源名称</oea-label><input name="display" required ${uiAttr("placeholder","读取后自动识别","Detected after reading")}></label>
      <div data-catalog-preview></div>
      <footer class="dialog-footer">${iconButton("plus", uiMessage("添加插件来源","Add plugin source"), { type: "submit", className: "primary" })}</footer>
    </form>
    <section class="plugin-settings-section" data-source-list ${uiAttr("aria-label","已添加的插件来源","Added plugin sources")}></section>
  </div>`);
  modal(uiMessage("管理插件来源","Manage plugin sources"), content, { size: "medium" });

  const form = $("form", content);
  const preview = $("[data-catalog-preview]", content);

  async function inspectCatalog(rawSource) {
    const source = (rawSource || "").trim();
    if (!source) return;
    preview.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    try {
      const info = await uiCall("/api/ui/plugins/inspect-catalog", { body: { source } });
      if (!form.elements.display.value.trim() || form.elements.display.dataset.auto === "true") {
        form.elements.display.value = info.suggested_name || languageLabel("插件来源","Plugin sources");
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
          form.elements.display.value = source.split(/[\\/]/).at(-1)?.replace(/\.json$/i, "") || languageLabel("自定义插件来源","Custom plugin source");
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
      const picked = await pickPath({ mode: "file", category: "plugin_catalog", title: languageLabel("选择插件清单 JSON","Choose plugin manifest JSON"), filters: FILTERS.catalogJson, currentValue: form.elements.source.value });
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
    : '<p class="quiet-state"><oea-label data-ui-zh="暂无可选项" data-ui-en="No options available">暂无可选项</oea-label></p>';

  const content = element(`<form>
    <label class="field"><oea-label data-ui-zh="插件包名称" data-ui-en="Plugin package name">插件包名称</oea-label><input name="pluginName" required pattern="[a-z0-9](?:[a-z0-9.-]{0,62}[a-z0-9])?" placeholder="my-toolkit"></label>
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
      ${iconButton("folder", uiMessage("选择保存位置并导出 ZIP","Choose destination and export ZIP"), { "data-save-as": true })}
      ${iconButton("download", uiMessage("下载插件包 ZIP","Download plugin ZIP"), { type: "submit", className: "primary", "data-download-zip": true })}
    </footer>
  </form>`);
  modal(uiMessage("导出插件包","Export plugin package"), content, { size: "medium" });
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
      <div class="result-banner-head">${icon("check")}${localizedText(title)}</div>
      ${savedPath ? `<p><code>${escape(savedPath)}</code></p><div class="space-before-small v2-actions">${iconButton("folderOpen", uiMessage("打开所在文件夹","Open containing folder"), { "data-reveal": true })}</div>` : ""}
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
      showExportResult(uiMessage("已保存 {0}","Saved {0}",exported.filename));
      notify(uiMessage("插件包已导出","Plugin package exported"));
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
        showExportResult(uiMessage("已下载 {0}","Downloaded {0}",downloaded.filename), result.built.path);
      } catch (downloadErr) {
        if (downloadErr.code === "UI_HELPER_UNAVAILABLE") showExportResult(uiMessage("插件包目录已生成","Plugin package directory created"), result.built.path);
        else throw downloadErr;
      }
      notify(uiMessage("插件包已导出","Plugin package exported"));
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
      ${ops.length ? `<span class="meta-chip">${icon("terminal")}${ops.length} ${uiText("扩展","extensions")}</span>` : ""}
    </div>
    ${comps.length ? `<ul class="preview-list">${comps.map(c => `<li>
      <strong>${escape(c.name)}</strong>
      <small>${c.kind === "mcp" ? "MCP" : "Skill"}</small>
    </li>`).join("")}</ul>` : ""}
  </div>`;
}

export async function confirmProviderUpdate(app, pluginId) {
  if (!pluginId?.startsWith("provider-")) return true;
  const { affected } = await app.rpc("peers.provider_compatibility", {
    provider_id: pluginId.slice("provider-".length), replace_adapter: true,
  });
  if (!affected) return true;
  const body = element(`<div class="peer-form">
    <div>${uiText("更换插件后，{0} 个远程对话可能无法继续。如需继续原对话，请保留当前插件。也可以查看已同步的历史后新建对话。",
      (affected===1?"{0} remote chat":"{0} remote chats")+" may not resume after the update. Keep the current plugin, or review synced history and start a new chat.", affected)}</div>
    <footer class="dialog-footer"><button class="btn" data-cancel>${uiText("取消","Cancel")}</button>
      <button class="btn primary" data-update>${uiText("仍要更新","Update anyway")}</button></footer></div>`);
  const close = modal(uiMessage("检查远程对话","Check remote chats"), body, {size:"medium"});
  return new Promise(resolve => {
    close.onclose = () => resolve(false);
    $("[data-cancel]", body).onclick = close;
    $("[data-update]", body).onclick = () => { resolve(true); close(); };
  });
}

export async function openAddPluginDialog(app, installFn, onInstalled) {
  const content = element(`<div>
    <div class="segmented-bar" role="tablist" ${uiAttr("aria-label","插件来源","Plugin sources")}>
      <button type="button" class="segmented-pill active" data-source-tab="catalog" ${uiAttr("title","从列表选择","Select from list")} ${uiAttr("aria-label","从列表选择","Select from list")}>${icon("cube")}<span>${uiText("列表","Catalog")}</span></button>
      <button type="button" class="segmented-pill" data-source-tab="zip" ${uiAttr("title","选择 ZIP 压缩包","Choose ZIP archive")} ${uiAttr("aria-label","选择 ZIP 压缩包","Choose ZIP archive")}>${icon("file")}<span>${uiText("压缩包","ZIP")}</span></button>
      <button type="button" class="segmented-pill" data-source-tab="folder" ${uiAttr("title","选择本地文件夹","Choose local folder")} ${uiAttr("aria-label","选择本地文件夹","Choose local folder")}>${icon("folder")}<span>${uiText("文件夹","Folder")}</span></button>
      <button type="button" class="segmented-pill" data-source-tab="git" ${uiAttr("title","粘贴 Git 地址","Paste Git URL")} ${uiAttr("aria-label","粘贴 Git 地址","Paste Git URL")}>${icon("branch")}<span>${uiText("仓库","Git")}</span></button>
    </div>
    <div data-source-panel></div>
    <div data-plugin-preview></div>
    <footer class="dialog-footer">
      <button class="btn primary" data-confirm-install disabled>${uiText("安装","Install")}</button>
    </footer>
  </div>`);
  const close = modal(uiMessage("添加插件","Add plugin"), content, { size: "medium" });
  const panel = $("[data-source-panel]", content);
  const preview = $("[data-plugin-preview]", content);
  const submitBtn = $("[data-confirm-install]", content);

  let tab = "catalog";
  let selectedSource = "";
  let pluginId;
  let catalogEntries = null;

  function setPreview(info, errorMessage = "", allowDirect = false) {
    pluginId = info?.name;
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
      panel.innerHTML = `<label class="full-width library-search">${icon("search")}<input type="search" data-cat-search ${uiAttr("placeholder","搜索插件","Search plugins")}></label><div class="catalog-pick-list" data-cat-list><p class="muted-status">${icon("refresh")}</p></div>`;
      if (catalogEntries === null) {
        try { catalogEntries = await listChoices(app, "plugins.catalog"); }
        catch (error) { panel.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`; return; }
      }
      const list = $("[data-cat-list]", panel);
      const drawCatalog = (q = "") => {
        const filtered = catalogEntries.filter(item => `${pluginName(item)} ${item.name} ${item.description || ""} ${item.catalog_name || ""}`.toLocaleLowerCase().includes(q));
        list.innerHTML = filtered.length ? filtered.map((item, idx) => `<button type="button" class="catalog-pick-item ${selectedSource === item.source ? "selected" : ""}" data-cat-index="${idx}" ${item.installed ? "disabled" : ""}>
          <div><strong>${escape(pluginName(item))}</strong></div>
          <span class="meta-chip ${item.installed ? "ok" : ""}">${item.installed ? uiText("已安装","Installed") : "v" + escape(item.version || "1.0.0")}</span>
        </button>`).join("") : '<p class="quiet-state"><oea-label data-ui-zh="暂无匹配插件" data-ui-en="No matching plugins">暂无匹配插件</oea-label></p>';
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
        <label><oea-label data-ui-zh="ZIP 文件" data-ui-en="ZIP file">ZIP 文件</oea-label></label>
        <div class="path-picker">
          <input type="text" data-zip-path ${uiAttr("placeholder","选择 ZIP 或粘贴路径","Choose a ZIP or paste a path")} autocomplete="off" spellcheck="false">
          ${iconButton("file", uiMessage("选择本地 ZIP","Choose local ZIP"), { "data-pick-zip": true })}
          ${iconButton("upload", uiMessage("上传 ZIP","Upload ZIP"), { "data-upload-zip": true })}
          <input type="file" data-file-upload accept=".zip,application/zip" hidden>
        </div>
      </div>`;
      const input = $("[data-zip-path]", panel);
      const fileInput = $("[data-file-upload]", panel);
      $("[data-pick-zip]", panel).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "file", category: "plugin_zip", title: languageLabel("选择插件 ZIP 文件","Choose plugin ZIP"), filters: FILTERS.pluginZip, currentValue: input.value });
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
        <label><oea-label data-ui-zh="插件文件夹" data-ui-en="Plugin folder">插件文件夹</oea-label></label>
        <div class="path-picker">
          <input type="text" data-folder-path ${uiAttr("placeholder","选择文件夹或粘贴路径","Choose a folder or paste a path")} autocomplete="off" spellcheck="false">
          ${iconButton("folder", uiMessage("选择插件文件夹","Choose plugin folder"), { "data-pick-folder": true })}
        </div>
      </div>`;
      const input = $("[data-folder-path]", panel);
      $("[data-pick-folder]", panel).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "folder", category: "plugin_dir", title: languageLabel("选择插件文件夹","Choose plugin folder"), currentValue: input.value });
          if (picked.cancelled) return;
          input.value = picked.path;
          await inspect(picked.path);
        } catch (error) { notify(error.message, true); }
      };
      input.onchange = () => inspect(input.value);
    } else {
      panel.innerHTML = `<div class="field">
        <label><oea-label data-ui-zh="Git 地址（含 #COMMIT）" data-ui-en="Git URL (including #COMMIT)">Git 地址（含 #COMMIT）</oea-label></label>
        <div class="path-picker">
          <input type="text" data-git-url placeholder="https://github.com/org/repo.git#COMMIT" autocomplete="off" spellcheck="false">
          ${iconButton("search", uiMessage("读取 Git 插件信息","Inspect Git plugin"), { "data-inspect-git": true })}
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
      const source = selectedSource;
      if (!await confirmProviderUpdate(app, pluginId) || source !== selectedSource || !content.isConnected) {
        submitBtn.disabled = false;
        return;
      }
      const installed = await installFn(source);
      content.innerHTML = `<div class="result-banner">
        <div class="result-banner-head">${icon("check")}${uiText("已安装 {0}","Installed {0}",pluginName(installed))}</div>
      </div>
      <footer class="dialog-footer">
        ${iconButton("close", uiMessage("关闭","Close"), { "data-done": true })}
        ${iconButton("settings", uiMessage("打开插件设置","Open plugin settings"), { className: "primary", "data-open-detail": true })}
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
