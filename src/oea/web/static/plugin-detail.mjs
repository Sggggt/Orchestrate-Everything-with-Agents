import { $, element, escape, icon, iconButton, modal, notify, confirmRemoval } from "./ui.mjs";
import { glyph, pluginName } from "./library.mjs";
import { markdown } from "./markdown.mjs";
import { describeLaunch, buildLaunch } from "./launch.mjs";
import { FILTERS, pickPath, uiCall, uploadPluginZip } from "./file-picker.mjs";
import { listChoices } from "./api-box.mjs";

const LAUNCH_MODES = {
  "python-script": "Python 脚本",
  "python-module": "Python 模块",
  "node-script": "Node.js 脚本",
  program: "直接运行程序",
};

function renderVersionDelta(oldVer, newVer) {
  if (!newVer || oldVer === newVer) {
    return `<span class="meta-chip">当前版本 ${escape(oldVer || "未知")}（版本号未变化）</span>`;
  }
  return `<span class="meta-chip accent">${escape(oldVer || "0.0.0")} → ${escape(newVer)}</span>`;
}

function renderComponentPreview(preview) {
  const components = preview.components || [];
  const ops = preview.operations || [];
  const rows = components.map(item => `<li>
    <strong>${escape(item.name)}</strong>
    <small>${item.kind === "mcp" ? `MCP 工具${item.transport ? " · " + item.transport : ""}` : "技能 Skill"}</small>
  </li>`);
  for (const op of ops) {
    rows.push(`<li><strong>${escape(op)}</strong><small>平台操作</small></li>`);
  }
  return `<div class="preview-card">
    <div class="preview-card-head">
      <div>
        <h4>${escape(preview.name)}</h4>
        ${preview.description ? `<p>${escape(preview.description)}</p>` : ""}
      </div>
      <div class="preview-meta">
        <span class="meta-chip accent">v${escape(preview.version || "0.0.0")}</span>
        <span class="meta-chip">${components.length} 个组件</span>
      </div>
    </div>
    ${rows.length ? `<ul class="preview-list">${rows.join("")}</ul>` : '<p class="quiet-state">此插件未声明额外组件。</p>'}
  </div>`;
}

async function openUpdateDialog(app, plugin, refresh) {
  const isRemoteSource = /^https:\/\//i.test(plugin.source || "");
  let catalogMatch = null;
  try {
    const entries = await listChoices(app, "plugins.catalog");
    catalogMatch = entries.find(item => item.id === plugin.id && !item.official) || null;
  } catch { /* catalog lookup is optional */ }

  const knownSource = catalogMatch?.source || (isRemoteSource ? plugin.source : "");
  const startMode = knownSource ? "known" : (/\.zip$/i.test(plugin.source || "") ? "zip" : "folder");

  const body = element(`<div class="plugin-update-flow">
    <div class="segmented-pills" role="tablist" aria-label="更新来源">
      ${knownSource ? `<button type="button" class="segmented-pill ${startMode === "known" ? "active" : ""}" data-mode="known" title="检查已知来源更新" aria-label="检查已知来源更新">${icon("refresh")}</button>` : ""}
      <button type="button" class="segmented-pill ${startMode === "zip" ? "active" : ""}" data-mode="zip" title="选择新版 ZIP" aria-label="选择新版 ZIP">${icon("file")}</button>
      <button type="button" class="segmented-pill ${startMode === "folder" ? "active" : ""}" data-mode="folder" title="选择新版文件夹" aria-label="选择新版文件夹">${icon("folder")}</button>
    </div>
    <div data-update-stage></div>
    <div data-update-preview></div>
    <footer class="dialog-footer">
      ${iconButton("check", "更新插件", { className: "primary", "data-confirm-update": true, disabled: true })}
    </footer>
  </div>`);
  const close = modal(`更新 ${pluginName(plugin)}`, body, { size: "medium" });
  const stage = $("[data-update-stage]", body);
  const previewBox = $("[data-update-preview]", body);
  const submitBtn = $("[data-confirm-update]", body);

  let mode = startMode;
  let selectedSource = "";
  let inspected = null;
  let keySource = "";
  let idempotencyKey = "";

  function setPreview(info, errorMessage = "", allowDirect = false) {
    inspected = info;
    if (errorMessage) {
      previewBox.innerHTML = allowDirect
        ? `<div class="boundary-note">${icon("info")}<span>${escape(errorMessage)}</span></div>`
        : `<div class="integration-error">${escape(errorMessage)}</div>`;
      submitBtn.disabled = !allowDirect;
      return;
    }
    if (!info) {
      previewBox.innerHTML = "";
      submitBtn.disabled = true;
      return;
    }
    const mismatch = info.name && info.name !== plugin.id;
    previewBox.innerHTML = `${renderVersionDelta(plugin.version, info.version)}
      ${renderComponentPreview(info)}
      ${mismatch ? `<div class="integration-error">所选包的插件标识为「${escape(info.name)}」，与当前插件「${escape(plugin.id)}」不一致。</div>` : ""}`;
    submitBtn.disabled = mismatch;
  }

  async function inspectSource(source, fetch = false) {
    selectedSource = source.trim();
    if (!selectedSource) { setPreview(null); return; }
    previewBox.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    submitBtn.disabled = true;
    try {
      const info = await uiCall("/api/ui/plugins/inspect", { body: { source: selectedSource, fetch } });
      setPreview(info);
    } catch (error) {
      if (error.code === "UI_HELPER_UNAVAILABLE") setPreview(null, error.message, true);
      else setPreview(null, error.message);
    }
  }

  function renderStage() {
    for (const btn of body.querySelectorAll("[data-mode]")) {
      btn.classList.toggle("active", btn.dataset.mode === mode);
    }
    setPreview(null);
    if (mode === "known") {
      stage.innerHTML = `<div class="preview-card">
        <div class="preview-card-head">
          <div>
            <h4>已记录来源</h4>
            <p>${escape(catalogMatch ? `来源目录：${catalogMatch.catalog_name || "自定义来源"}` : knownSource)}</p>
          </div>
          ${iconButton("refresh", "重新检查更新", { "data-recheck": true })}
        </div>
      </div>`;
      $("[data-recheck]", stage).onclick = () => inspectSource(knownSource, true);
      inspectSource(knownSource, true);
    } else if (mode === "zip") {
      stage.innerHTML = `<div class="field">
          <label>新版插件 ZIP 压缩包</label>
          <div class="path-picker">
            <input type="text" data-source-input placeholder="点击右侧图标选择 ZIP，或手动粘贴本机路径" autocomplete="off" spellcheck="false">
            ${iconButton("file", "选择新版 ZIP", { "data-pick-zip": true })}
            <label class="icon-btn" title="上传新版 ZIP" aria-label="上传新版 ZIP" role="button" tabindex="0">${icon("upload")}<input type="file" accept=".zip" data-upload-zip hidden></label>
          </div>
        </div>`;
      const input = $("[data-source-input]", stage);
      $("[data-pick-zip]", stage).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "file", category: "plugin_zip", title: "选择新版插件 ZIP", filters: FILTERS.pluginZip, currentValue: input.value });
          if (picked.cancelled) return;
          input.value = picked.path;
          await inspectSource(picked.path);
        } catch (error) { notify(error.message, true); }
      };
      $("[data-upload-zip]", stage).onchange = async event => {
        const file = event.target.files?.[0];
        if (!file) return;
        previewBox.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
        try {
          const uploaded = await uploadPluginZip(file);
          input.value = uploaded.source;
          selectedSource = uploaded.source;
          setPreview(uploaded.preview);
        } catch (error) { setPreview(null, error.message); }
      };
      input.onchange = () => inspectSource(input.value);
    } else {
      stage.innerHTML = `<div class="field">
        <label>新版插件文件夹（含 plugin.json）</label>
        <div class="path-picker">
          <input type="text" data-source-input placeholder="点击右侧图标选择文件夹，或手动粘贴本机路径" autocomplete="off" spellcheck="false">
          ${iconButton("folder", "选择新版文件夹", { "data-pick-folder": true })}
        </div>
      </div>`;
      const input = $("[data-source-input]", stage);
      $("[data-pick-folder]", stage).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "folder", category: "plugin_dir", title: "选择新版插件文件夹", currentValue: input.value });
          if (picked.cancelled) return;
          input.value = picked.path;
          await inspectSource(picked.path);
        } catch (error) { notify(error.message, true); }
      };
      input.onchange = () => inspectSource(input.value);
    }
  }

  for (const btn of body.querySelectorAll("[data-mode]")) {
    btn.onclick = () => { mode = btn.dataset.mode; renderStage(); };
  }

  submitBtn.onclick = async () => {
    if (!selectedSource || submitBtn.disabled) return;
    if (keySource !== selectedSource) {
      idempotencyKey = crypto.randomUUID();
      keySource = selectedSource;
    }
    submitBtn.disabled = true;
    try {
      const updated = await app.rpc("plugins.update", {
        plugin_id: plugin.id,
        source: selectedSource,
        expected_revision: plugin.revision,
        idempotency_key: idempotencyKey,
      });
      await refresh();
      const oldVersion = plugin.version;
      const newVersion = updated.version || inspected?.version || oldVersion;
      const compCount = (updated.components || []).length;
      body.innerHTML = `<div class="result-banner">
        <div class="result-banner-head">${icon("check")}插件已更新完成</div>
        <p><strong>${escape(pluginName(updated))}</strong>：${oldVersion === newVersion ? `版本保持 v${escape(newVersion)}（已重新应用新包）` : `已从 v${escape(oldVersion)} 更新到 v${escape(newVersion)}`}。</p>
        <p>当前包含 ${compCount} 个组件，后续新任务将自动使用新版本。</p>
      </div>
      <footer class="dialog-footer">${iconButton("check", "完成", { className: "primary", "data-done": true })}</footer>`;
      $("[data-done]", body).onclick = () => close();
    } catch (error) {
      notify(error.message, true);
      submitBtn.disabled = false;
    }
  };

  renderStage();
}

async function readSkill(app, component, active) {
  let offset = 0, revision;
  const text = [];
  do {
    const page = await app.rpc("skills.read", { project_id: null, skill_id: component.skill_id, offset, limit: 16384, ...(revision ? { revision } : {}) });
    if (!active()) return;
    text.push(page.text);
    revision = page.revision;
    offset = page.next_offset;
  } while (offset != null);
  modal(component.skill_id, element(`<article class="markdown">${markdown(text.join(""))}</article>`));
}

function buildStdioInlineEditor(component, index, plugin, app, refresh) {
  const def = component.definition;
  const model = describeLaunch(def.command || [], "program");
  const envKeys = Object.keys(def.environment_refs || {});
  const needsConfig = (plugin.manifest?.extensions?.["org.oea"]?.issues || []).some(
    issue => issue.component === (component.id || "").replace(/^mcp:/, "") || issue.component === def.name,
  );
  const card = element(`<article class="inline-connect-card" data-component-index="${index}">
    <div class="inline-connect-head">
      ${glyph(def.name || component.server_id, "terminal", "ocean")}
      <div>
        <strong>${escape(def.name || component.server_id)}</strong>
        <small>stdio · ${component.ownership === "reference" ? "引用" : "专属"}</small>
      </div>
      ${needsConfig ? '<span class="meta-chip warn">待完成连接设置</span>' : '<span class="meta-chip ready">已配置</span>'}
    </div>
    <form class="inline-connect-form">
      <div class="inline-connect-grid">
        <label class="field">认证环境变量名（可选）<input name="secretName" value="${escape(envKeys[0] || "API_KEY")}" placeholder="例如 API_KEY"></label>
        <label class="field">密钥值（留空保持当前认证）<input name="secretValue" type="password" autocomplete="new-password" placeholder="${envKeys.length ? "已保存：" + escape(envKeys.join("、")) : "如服务需要密钥，请粘贴到此处"}"></label>
      </div>
      <details class="advanced-panel" ${needsConfig || !def.command?.length ? "open" : ""}>
        <summary>启动程序与参数设置（${escape(LAUNCH_MODES[model.mode] || "本地程序")} · ${escape(model.program || "未设置")}）</summary>
        <div class="inline-connect-form" data-stdio-fields></div>
      </details>
      <div class="inline-connect-footer">
        <span class="v2-muted">密钥保存在本机秘密存储中，不会明文回显。</span>
        ${iconButton("check", "保存连接", { type: "submit", className: "primary" })}
      </div>
    </form>
  </article>`);

  const fieldsBox = $("[data-stdio-fields]", card);
  let cwdValue = def.cwd || "";

  function drawStdioFields() {
    const isPy = model.mode.startsWith("python-");
    fieldsBox.innerHTML = `<div class="compact-form-grid">
        <label class="field">显示名称<input data-std="display" value="${escape(def.name)}" required></label>
        <label class="field">启动方式<select data-std="mode">${Object.entries(LAUNCH_MODES).map(([k, label]) => `<option value="${k}" ${model.mode === k ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      </div>
      <div class="field">
        <label>运行程序</label>
        <div class="path-picker">
          <input data-std="program" value="${escape(model.program)}" placeholder="例如 python、node 或本机程序路径" required>
          ${iconButton("file", "选择运行程序", { "data-pick-program": true })}
        </div>
      </div>
      ${model.mode !== "program" ? `<div class="field">
        <label>${model.mode === "python-module" ? "Python 模块名称" : "入口脚本文件"}</label>
        <div class="path-picker">
          <input data-std="entry" value="${escape(model.entry)}" placeholder="${model.mode === "python-module" ? "例如 my_mcp.server" : "选择或粘贴脚本文件路径"}" required>
          ${model.mode !== "python-module" ? iconButton("file", "选择入口脚本", { "data-pick-entry": true }) : ""}
        </div>
      </div>` : ""}
      <div class="field">
        <label>工作目录（可选）</label>
        <div class="path-picker">
          <input data-std="cwd" value="${escape(cwdValue)}" placeholder="留空使用默认工作目录">
          ${iconButton("folder", "选择工作目录", { "data-pick-cwd": true })}
        </div>
      </div>
      ${isPy ? `<div class="v2-actions">
        <label class="check-row"><input type="checkbox" data-std-flag="-B" ${model.flags.includes("-B") ? "checked" : ""}>不生成 Python 缓存</label>
        <label class="check-row"><input type="checkbox" data-std-flag="-u" ${model.flags.includes("-u") ? "checked" : ""}>及时传回输出</label>
      </div>` : ""}
      <div class="launch-options">
        ${model.options.map((row, idx) => `<div class="launch-option">
          <label class="check-row"><input type="checkbox" data-opt-field="enabled" data-opt-index="${idx}" ${row.enabled ? "checked" : ""}>启用</label>
          ${row.kind !== "argument" ? `<label class="field">${row.kind === "switch" ? "开关" : "选项"}<input data-opt-field="name" data-opt-index="${idx}" value="${escape(row.name)}" placeholder="--mode"></label>` : ""}
          ${row.kind !== "switch" ? `<label class="field">${row.kind === "argument" ? "参数值" : "选项值"}<input data-opt-field="value" data-opt-index="${idx}" value="${escape(row.value)}"></label>` : ""}
          ${iconButton("trash", "移除参数", { className: "danger-text", "data-remove-opt": idx })}
        </div>`).join("")}
      </div>
      <div class="launch-option-add">
        <label class="field">添加启动参数<select data-new-opt-kind>
          <option value="option">带值选项（如 --port 8000）</option>
          <option value="switch">布尔开关（如 --verbose）</option>
          <option value="argument">位置参数</option>
        </select></label>
        ${iconButton("plus", "添加参数", { "data-add-opt": true })}
      </div>`;

    let displayName = def.name;
    fieldsBox.oninput = event => {
      const target = event.target;
      if (target.dataset.std === "display") displayName = target.value;
      if (target.dataset.std === "program") model.program = target.value;
      if (target.dataset.std === "entry") model.entry = target.value;
      if (target.dataset.std === "cwd") cwdValue = target.value;
      if (target.dataset.stdFlag) {
        const flag = target.dataset.stdFlag;
        model.flags = target.checked ? [...new Set([...model.flags, flag])] : model.flags.filter(v => v !== flag);
      }
      if (target.dataset.optField) {
        model.options[Number(target.dataset.optIndex)][target.dataset.optField] = target.type === "checkbox" ? target.checked : target.value;
      }
      card.dataset.displayName = displayName;
    };
    fieldsBox.onchange = event => {
      if (event.target.dataset.std === "mode") {
        model.mode = event.target.value;
        if (model.mode.startsWith("python-") && !model.program) model.program = "python";
        if (model.mode === "node-script" && !model.program) model.program = "node";
        drawStdioFields();
      }
    };
    fieldsBox.onclick = async event => {
      const pickProg = event.target.closest("[data-pick-program]");
      const pickEntry = event.target.closest("[data-pick-entry]");
      const pickCwd = event.target.closest("[data-pick-cwd]");
      const addOpt = event.target.closest("[data-add-opt]");
      const remOpt = event.target.closest("[data-remove-opt]");
      try {
        if (pickProg) {
          const picked = await pickPath({ mode: "file", category: "script", title: "选择运行程序", filters: FILTERS.program, currentValue: model.program });
          if (!picked.cancelled) { model.program = picked.path; drawStdioFields(); }
        } else if (pickEntry) {
          const picked = await pickPath({ mode: "file", category: "script", title: "选择入口脚本", filters: FILTERS.script, currentValue: model.entry });
          if (!picked.cancelled) { model.entry = picked.path; drawStdioFields(); }
        } else if (pickCwd) {
          const picked = await pickPath({ mode: "folder", category: "workspace_dir", title: "选择工作目录", currentValue: cwdValue });
          if (!picked.cancelled) { cwdValue = picked.path; drawStdioFields(); }
        } else if (addOpt) {
          const kind = $("[data-new-opt-kind]", fieldsBox).value;
          model.options.push({ kind, name: "", value: "", joined: false, enabled: true });
          drawStdioFields();
        } else if (remOpt) {
          model.options.splice(Number(remOpt.dataset.removeOpt), 1);
          drawStdioFields();
        }
      } catch (error) { notify(error.message, true); }
    };
  }

  drawStdioFields();
  const form = $("form", card);
  form.onsubmit = async event => {
    event.preventDefault();
    const btn = $('button[type="submit"]', form);
    btn.disabled = true;
    try {
      const command = buildLaunch(model);
      const nextName = ($('[data-std="display"]', card)?.value || def.name || "").trim();
      const definition = { ...def, name: nextName || def.name, command, cwd: cwdValue.trim() || null, enabled: true };
      const savedPlugin = await app.rpc("plugins.configure_component", {
        plugin_id: plugin.id,
        component_id: component.id,
        definition,
        expected_revision: plugin.revision,
      });
      const secretName = form.elements.secretName.value.trim();
      const secretValue = form.elements.secretValue.value;
      if (secretName && secretValue) {
        const updatedComp = (savedPlugin.components || []).find(item => item.id === component.id);
        const serverId = updatedComp?.server_id || component.server_id;
        if (serverId) {
          await app.rpc("mcp.set_credential", {
            server_id: serverId,
            target: "environment",
            name: secretName,
            value: secretValue,
            expected_revision: updatedComp?.revision || 1,
          });
        }
      }
      notify(`已保存「${definition.name}」的连接设置${secretValue ? "并更新认证密钥" : ""}。`);
      await refresh();
    } catch (error) {
      notify(error.message, true);
    } finally {
      btn.disabled = false;
    }
  };
  return card;
}

function buildHttpInlineEditor(component, index, plugin, app, refresh) {
  const def = component.definition;
  const headerKeys = Object.keys(def.header_refs || {});
  const needsConfig = (plugin.manifest?.extensions?.["org.oea"]?.issues || []).some(
    issue => issue.component === (component.id || "").replace(/^mcp:/, "") || issue.component === def.name,
  ) || (def.url || "").includes("example.invalid");

  const card = element(`<article class="inline-connect-card" data-component-index="${index}">
    <div class="inline-connect-head">
      ${glyph(def.name || component.server_id, "external", "ocean")}
      <div>
        <strong>${escape(def.name || component.server_id)}</strong>
        <small>HTTP · ${component.ownership === "reference" ? "引用" : "专属"}</small>
      </div>
      ${needsConfig ? '<span class="meta-chip warn">请填写地址与密钥</span>' : '<span class="meta-chip ready">已配置</span>'}
    </div>
    <form class="inline-connect-form">
      <div class="inline-connect-grid">
        <label class="field">服务地址<input name="url" type="url" required placeholder="https://your-service/mcp" value="${escape(def.url || "")}"></label>
        <label class="field">访问密钥（留空保持当前认证）<input name="secretValue" type="password" autocomplete="new-password" placeholder="${headerKeys.length ? "已保存：" + escape(headerKeys.join("、")) : "粘贴服务提供的密钥或 Bearer Token"}"></label>
      </div>
      <details class="advanced-panel">
        <summary>名称与请求头设置</summary>
        <div class="compact-form-grid">
          <label class="field">显示名称<input name="display" required value="${escape(def.name)}"></label>
          <label class="field">认证请求头名称<input name="secretName" value="${escape(headerKeys[0] || "Authorization")}" placeholder="Authorization"></label>
        </div>
      </details>
      <div class="inline-connect-footer">
        <span class="v2-muted">普通连接只需填写服务地址与密钥；密钥安全保存在本机。</span>
        ${iconButton("check", "保存连接", { type: "submit", className: "primary" })}
      </div>
    </form>
  </article>`);

  const form = $("form", card);
  form.onsubmit = async event => {
    event.preventDefault();
    const btn = $('button[type="submit"]', form);
    btn.disabled = true;
    try {
      const definition = {
        ...def,
        name: form.elements.display.value.trim() || def.name,
        url: form.elements.url.value.trim(),
        enabled: true,
      };
      const savedPlugin = await app.rpc("plugins.configure_component", {
        plugin_id: plugin.id,
        component_id: component.id,
        definition,
        expected_revision: plugin.revision,
      });
      const secretName = form.elements.secretName.value.trim() || "Authorization";
      const secretValue = form.elements.secretValue.value;
      if (secretValue) {
        const updatedComp = (savedPlugin.components || []).find(item => item.id === component.id);
        const serverId = updatedComp?.server_id || component.server_id;
        if (serverId) {
          await app.rpc("mcp.set_credential", {
            server_id: serverId,
            target: "header",
            name: secretName,
            value: secretValue,
            expected_revision: updatedComp?.revision || 1,
          });
        }
      }
      notify(`已保存「${definition.name}」的连接地址${secretValue ? "和访问密钥" : ""}。`);
      await refresh();
    } catch (error) {
      notify(error.message, true);
    } finally {
      btn.disabled = false;
    }
  };
  return card;
}

// Both entry points use this page and the same revision-checked platform operations.
export async function renderPluginDetail(app, root, { buildPlugin }) {
  const pluginId = app.state.pluginId;
  root.innerHTML = `<section class="library plugin-detail" aria-label="插件设置">
    <button class="text-link plugin-back" data-back>${icon("chevron")}返回插件</button>
    <div data-plugin-settings aria-busy="true"></div></section>`;
  const panel = $("[data-plugin-settings]", root);
  $("[data-back]", root).onclick = app.leavePluginSettings;
  const active = () => panel.isConnected && app.state.page === "plugins" && app.state.pluginId === pluginId;
  let sequence = 0, plugin = null, saving = false;

  async function refresh() {
    if (!active()) return;
    const request = ++sequence;
    try {
      const saved = await app.rpc("plugins.get", { plugin_id: pluginId });
      if (!active() || request !== sequence) return;
      if (saved.removed) {
        plugin = null;
        panel.innerHTML = "<h1>插件已移除</h1>";
        return;
      }
      plugin = saved;
      const name = pluginName(plugin);
      const issues = plugin.manifest?.extensions?.["org.oea"]?.issues || [];
      const mcpComponents = (plugin.components || []).map((c, idx) => ({ component: c, idx })).filter(({ component }) => component.kind === "mcp" && component.definition);
      const skillComponents = (plugin.components || []).map((c, idx) => ({ component: c, idx })).filter(({ component }) => component.kind !== "mcp");

      panel.innerHTML = `<header class="library-header">
          <div class="plugin-identity">
            ${glyph(name, plugin.id === "agent-factory" ? "agents" : "cube", plugin.id === "agent-factory" ? "jade" : "iris")}
            <div>
              <h1>${escape(name)}</h1>
              <small>${plugin.official ? "官方内置 · " : ""}v${escape(plugin.version)}${plugin.description ? " · " + escape(plugin.description) : ""}</small>
            </div>
          </div>
          <div class="v2-actions">
            ${plugin.id === "plugin-creator" && plugin.enabled ? iconButton("download", "导出插件包", { className: "primary", "data-build": true }) : ""}
            ${plugin.official ? "" : `${iconButton("refresh", "更新插件", { "data-update": true })}${iconButton("trash", "移除插件", { className: "danger-text", "data-remove": true })}`}
            <button type="button" class="plugin-switch" role="switch" title="${plugin.enabled ? "已启用，点击停用" : "已停用，点击启用"}" aria-label="启用插件" aria-checked="${plugin.enabled}" data-toggle>
              <span aria-hidden="true"></span>
            </button>
          </div>
        </header>
        ${issues.length ? `<div class="boundary-note">${icon("info")}<div>${issues.map(issue => `${escape(issue.component || issue.field || "插件")}：${escape(issue.reason === "CONFIGURATION_REQUIRED" ? "请在下方填写连接信息后保存" : issue.error?.safe_message || issue.error?.code || issue.reason || "组件不可用")}`).join("；")}</div></div>` : ""}
        ${mcpComponents.length ? '<section class="plugin-settings-section"><h2>连接信息</h2><div data-inline-connections></div></section>' : ""}
        ${skillComponents.length ? `<section class="plugin-settings-section"><h2>包含技能</h2><ul class="plugin-components">${skillComponents.map(({ component, idx }) => {
          const title = component.definition?.name || component.name || component.skill_id;
          return `<li class="plugin-component">
            ${glyph(title, "book", "ochre")}
            <span class="plugin-component-name"><strong>${escape(title)}</strong><small>Skill · ${component.ownership === "reference" ? "引用" : "插件专属"}</small></span>
            ${iconButton("eye", "查看技能", { "data-read": idx })}
          </li>`;
        }).join("")}</ul></section>` : ""}
        ${(plugin.operations || []).length ? `<section class="plugin-settings-section"><h2>平台能力</h2><div class="plugin-operations">${plugin.operations.map(op => `<code>${escape(op)}</code>`).join("")}</div></section>` : ""}`;

      const connHost = $("[data-inline-connections]", panel);
      if (connHost) {
        for (const { component, idx } of mcpComponents) {
          const card = component.definition.transport === "stdio"
            ? buildStdioInlineEditor(component, idx, plugin, app, refresh)
            : buildHttpInlineEditor(component, idx, plugin, app, refresh);
          connHost.append(card);
        }
      }
    } catch (error) {
      if (active() && request === sequence) {
        plugin = null;
        panel.innerHTML = `<div role="alert">${escape(error.message)}</div>${iconButton("refresh", "重新读取", { "data-retry": true })}`;
      }
    } finally {
      if (active() && request === sequence) panel.setAttribute("aria-busy", "false");
    }
  }

  panel.onclick = async event => {
    const button = event.target.closest("button");
    if (!button || button.disabled || !active()) return;
    if (button.closest(".inline-connect-card")) return;
    if (button.hasAttribute("data-retry")) { await refresh(); return; }
    if (!plugin || saving) return;
    const saved = plugin;
    try {
      if (button.hasAttribute("data-toggle")) {
        saving = true; button.disabled = true;
        await app.rpc("plugins.set_enabled", { plugin_id: saved.id, enabled: !saved.enabled, expected_revision: saved.revision });
        await refresh();
      } else if (button.hasAttribute("data-read")) {
        button.disabled = true;
        await readSkill(app, saved.components[Number(button.dataset.read)], active);
      } else if (button.hasAttribute("data-build")) {
        await buildPlugin(app);
      } else if (button.hasAttribute("data-update")) {
        await openUpdateDialog(app, saved, refresh);
      } else if (button.hasAttribute("data-remove")) {
        confirmRemoval("移除插件", pluginName(saved), async () => {
          await app.rpc("plugins.remove", { plugin_id: saved.id, expected_revision: saved.revision });
          if (active()) await app.leavePluginSettings();
        });
      }
    } catch (error) { notify(error.message, true); }
    finally { saving = false; button.disabled = false; }
  };
  app.onPluginEvent = fact => { if (!fact || fact.data?.id === pluginId) return refresh(); };
  await refresh();
}
