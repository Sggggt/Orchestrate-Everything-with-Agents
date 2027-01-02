import { localizedText } from "./library.mjs";
import { message as uiMessage, label as languageLabel, uiText, uiOption, uiAttr } from "./preferences.mjs";
import { $, element, escape, icon, iconButton, modal, notify, confirmRemoval } from "./ui.mjs";
import { glyph, pluginDisplayName, pluginName } from "./library.mjs";
import { markdown } from "./markdown.mjs";
import { describeLaunch, buildLaunch } from "./launch.mjs";
import { FILTERS, pickPath, uiCall, uploadPluginZip } from "./file-picker.mjs";
import { listChoices } from "./api-box.mjs";
import { confirmProviderUpdate } from "./plugin-dialogs.mjs";

const launchModes = {
  "python-script": uiMessage("Python 脚本","Python script"),
  "python-module": uiMessage("Python 模块","Python module"),
  "node-script": uiMessage("Node.js 脚本","Node.js script"),
  program: uiMessage("直接运行程序","Run executable"),
};

function renderVersionDelta(oldVer, newVer) {
  if (!newVer || oldVer === newVer) {
    return `<span class="meta-chip">${uiText("当前版本 {0}（版本号未变化）","Current version {0} (unchanged)",oldVer || languageLabel("未知","Unknown"))}</span>`;
  }
  return `<span class="meta-chip accent">${escape(oldVer || "0.0.0")} → ${escape(newVer)}</span>`;
}

function renderComponentPreview(preview) {
  const components = preview.components || [];
  const ops = preview.operations || [];
  const rows = components.map(item => `<li>
    <strong>${escape(item.name)}</strong>
    <small>${item.kind === "mcp" ? `${uiText("MCP 工具","MCP tools")}${item.transport ? " · " + item.transport : ""}` : item.kind === "agent_provider" ? uiText("第三方对话插件","Agent provider") : uiText("技能 Skill","Skill")}</small>
  </li>`);
  for (const op of ops) {
    rows.push(`<li><strong>${escape(op)}</strong><small><oea-label data-ui-zh="平台操作" data-ui-en="Platform actions">平台操作</oea-label></small></li>`);
  }
  return `<div class="preview-card">
    <div class="preview-card-head">
      <div>
        <h4>${escape(preview.name)}</h4>
        ${preview.description ? `<p>${escape(preview.description)}</p>` : ""}
      </div>
      <div class="preview-meta">
        <span class="meta-chip accent">v${escape(preview.version || "0.0.0")}</span>
        <span class="meta-chip">${uiText("{0} 个组件","{0} components",components.length)}</span>
      </div>
    </div>
    ${rows.length ? `<ul class="preview-list">${rows.join("")}</ul>` : '<p class="quiet-state"><oea-label data-ui-zh="此插件未声明额外组件。" data-ui-en="This plugin declares no additional components.">此插件未声明额外组件。</oea-label></p>'}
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
    <div class="segmented-pills" role="tablist" ${uiAttr("aria-label","更新来源","Update source")}>
      ${knownSource ? `<button type="button" class="segmented-pill ${startMode === "known" ? "active" : ""}" data-mode="known" ${uiAttr("title","检查已知来源更新","Check known sources for updates")} ${uiAttr("aria-label","检查已知来源更新","Check known sources for updates")}>${icon("refresh")}</button>` : ""}
      <button type="button" class="segmented-pill ${startMode === "zip" ? "active" : ""}" data-mode="zip" ${uiAttr("title","选择新版 ZIP","Choose new ZIP")} ${uiAttr("aria-label","选择新版 ZIP","Choose new ZIP")}>${icon("file")}</button>
      <button type="button" class="segmented-pill ${startMode === "folder" ? "active" : ""}" data-mode="folder" ${uiAttr("title","选择新版文件夹","Choose new folder")} ${uiAttr("aria-label","选择新版文件夹","Choose new folder")}>${icon("folder")}</button>
    </div>
    <div data-update-stage></div>
    <div data-update-preview></div>
    <footer class="dialog-footer">
      ${iconButton("check", uiMessage("更新插件","Update plugin"), { className: "primary", "data-confirm-update": true, disabled: true })}
    </footer>
  </div>`);
  const close = modal(uiMessage("更新 {0}","Update {0}",pluginName(plugin)), body, { size: "medium" });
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
      ${mismatch ? `<div class="integration-error">${uiText("所选包的插件标识为「{0}」，与当前插件「{1}」不一致。","The selected package ID ({0}) differs from the current plugin ID ({1}).",info.name,plugin.id)}</div>` : ""}`;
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
            <h4><oea-label data-ui-zh="已记录来源" data-ui-en="Saved source">已记录来源</oea-label></h4>
            <p>${catalogMatch ? uiText("来源目录："+(catalogMatch.catalog_name || "自定义来源"),"Source catalog: "+(catalogMatch.catalog_name || "Custom source")) : escape(knownSource)}</p>
          </div>
          ${iconButton("refresh", uiMessage("重新检查更新","Check again"), { "data-recheck": true })}
        </div>
      </div>`;
      $("[data-recheck]", stage).onclick = () => inspectSource(knownSource, true);
      inspectSource(knownSource, true);
    } else if (mode === "zip") {
      stage.innerHTML = `<div class="field">
          <label><oea-label data-ui-zh="新版插件 ZIP 压缩包" data-ui-en="New plugin ZIP">新版插件 ZIP 压缩包</oea-label></label>
          <div class="path-picker">
            <input type="text" data-source-input ${uiAttr("placeholder","点击右侧图标选择 ZIP，或手动粘贴本机路径","Choose a ZIP file or paste a local path")} autocomplete="off" spellcheck="false">
            ${iconButton("file", uiMessage("选择新版 ZIP","Choose new ZIP"), { "data-pick-zip": true })}
            <label class="icon-btn" ${uiAttr("title","上传新版 ZIP","Upload new ZIP")} ${uiAttr("aria-label","上传新版 ZIP","Upload new ZIP")} role="button" tabindex="0">${icon("upload")}<input type="file" accept=".zip" data-upload-zip hidden></label>
          </div>
        </div>`;
      const input = $("[data-source-input]", stage);
      $("[data-pick-zip]", stage).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "file", category: "plugin_zip", title: languageLabel("选择新版插件 ZIP","Choose new plugin ZIP"), filters: FILTERS.pluginZip, currentValue: input.value });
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
        <label><oea-label data-ui-zh="新版插件文件夹（含 plugin.json）" data-ui-en="New plugin folder (with plugin.json)">新版插件文件夹（含 plugin.json）</oea-label></label>
        <div class="path-picker">
          <input type="text" data-source-input ${uiAttr("placeholder","点击右侧图标选择文件夹，或手动粘贴本机路径","Choose a folder or paste a local path")} autocomplete="off" spellcheck="false">
          ${iconButton("folder", uiMessage("选择新版文件夹","Choose new folder"), { "data-pick-folder": true })}
        </div>
      </div>`;
      const input = $("[data-source-input]", stage);
      $("[data-pick-folder]", stage).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "folder", category: "plugin_dir", title: languageLabel("选择新版插件文件夹","Choose new plugin folder"), currentValue: input.value });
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
      if (!await confirmProviderUpdate(app, plugin.id) || keySource !== selectedSource || !body.isConnected) {
        submitBtn.disabled = false;
        return;
      }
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
        <div class="result-banner-head">${icon("check")}${uiText("插件已更新完成","Plugin updated")}</div>
        <p><strong>${escape(pluginName(updated))}</strong>：${oldVersion === newVersion ? uiText("版本保持 v{0}（已重新应用新包）","Reapplied the package at v{0}",newVersion) : uiText("已从 v{0} 更新到 v{1}","Updated from v{0} to v{1}",oldVersion,newVersion)}。</p>
        <p>${uiText("当前包含 {0} 个组件，后续新任务将自动使用新版本。","Includes {0} components. New tasks will use this version.",compCount)}</p>
      </div>
      <footer class="dialog-footer">${iconButton("check", uiMessage("完成","Done"), { className: "primary", "data-done": true })}</footer>`;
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
        <small>stdio · ${component.ownership === "reference" ? uiText("引用","Referenced") : uiText("专属","Dedicated")}</small>
      </div>
      ${needsConfig ? '<span class="meta-chip warn"><oea-label data-ui-zh="待完成连接设置" data-ui-en="Connection setup required">待完成连接设置</oea-label></span>' : '<span class="meta-chip ready"><oea-label data-ui-zh="已配置" data-ui-en="Configured">已配置</oea-label></span>'}
    </div>
    <form class="inline-connect-form">
      <div class="inline-connect-grid">
        <label class="field"><oea-label data-ui-zh="认证环境变量名（可选）" data-ui-en="Credential environment variable (optional)">认证环境变量名（可选）</oea-label><input name="secretName" value="${escape(envKeys[0] || "API_KEY")}" ${uiAttr("placeholder","例如 API_KEY","e.g. API_KEY")}></label>
        <label class="field"><oea-label data-ui-zh="密钥值（留空保持当前认证）" data-ui-en="Key value (leave blank to keep current credentials)">密钥值（留空保持当前认证）</oea-label><input name="secretValue" type="password" autocomplete="new-password" ${envKeys.length ? uiAttr("placeholder","已保存：{0}","Saved: {0}",envKeys.join(", ")) : uiAttr("placeholder","如服务需要密钥，请粘贴到此处","Paste a key if the service requires one")}></label>
      </div>
      <details class="advanced-panel" ${needsConfig || !def.command?.length ? "open" : ""}>
        <summary>${uiText("启动程序与参数设置","Launch command and arguments")} (${localizedText(launchModes[model.mode] || uiMessage("本地程序","Local program"))} · ${model.program ? escape(model.program) : uiText("未设置","Unset")})</summary>
        <div class="inline-connect-form" data-stdio-fields></div>
      </details>
      <div class="inline-connect-footer">
        <span class="v2-muted"><oea-label data-ui-zh="密钥保存在本机秘密存储中，不会明文回显。" data-ui-en="Keys are stored in the local secret store and hidden from view.">密钥保存在本机秘密存储中，不会明文回显。</oea-label></span>
        ${iconButton("check", uiMessage("保存连接","Save connection"), { type: "submit", className: "primary" })}
      </div>
    </form>
  </article>`);

  const fieldsBox = $("[data-stdio-fields]", card);
  let cwdValue = def.cwd || "";

  function drawStdioFields() {
    const isPy = model.mode.startsWith("python-");
    fieldsBox.innerHTML = `<div class="compact-form-grid">
        <label class="field"><oea-label data-ui-zh="显示名称" data-ui-en="Display name">显示名称</oea-label><input data-std="display" value="${escape(def.name)}" required></label>
        <label class="field"><oea-label data-ui-zh="启动方式" data-ui-en="Launch method">启动方式</oea-label><select data-std="mode">${Object.entries(launchModes).map(([k, label]) => `<option value="${k}" ${model.mode === k ? "selected" : ""} ${uiOption(label.zh,label.en)}>${label}</option>`).join("")}</select></label>
      </div>
      <div class="field">
        <label><oea-label data-ui-zh="运行程序" data-ui-en="Executable">运行程序</oea-label></label>
        <div class="path-picker">
          <input data-std="program" value="${escape(model.program)}" ${uiAttr("placeholder","例如 python、node 或本机程序路径","e.g. python, node or an executable path")} required>
          ${iconButton("file", uiMessage("选择运行程序","Choose executable"), { "data-pick-program": true })}
        </div>
      </div>
      ${model.mode !== "program" ? `<div class="field">
        <label>${model.mode === "python-module" ? uiText("Python 模块名称","Python module name") : uiText("入口脚本文件","Entry script")}</label>
        <div class="path-picker">
          <input data-std="entry" value="${escape(model.entry)}" ${model.mode === "python-module" ? uiAttr("placeholder","例如 my_mcp.server","e.g. my_mcp.server") : uiAttr("placeholder","选择或粘贴脚本文件路径","Choose or paste a script path")} required>
          ${model.mode !== "python-module" ? iconButton("file", uiMessage("选择入口脚本","Choose entry script"), { "data-pick-entry": true }) : ""}
        </div>
      </div>` : ""}
      <div class="field">
        <label><oea-label data-ui-zh="工作目录（可选）" data-ui-en="Working directory (optional)">工作目录（可选）</oea-label></label>
        <div class="path-picker">
          <input data-std="cwd" value="${escape(cwdValue)}" ${uiAttr("placeholder","留空使用默认工作目录","Leave blank for the default working directory")}>
          ${iconButton("folder", uiMessage("选择工作目录","Choose working directory"), { "data-pick-cwd": true })}
        </div>
      </div>
      ${isPy ? `<div class="v2-actions">
        <label class="check-row"><input type="checkbox" data-std-flag="-B" ${model.flags.includes("-B") ? "checked" : ""}>${uiText("不生成 Python 缓存","Disable Python bytecode cache")}</label>
        <label class="check-row"><input type="checkbox" data-std-flag="-u" ${model.flags.includes("-u") ? "checked" : ""}>${uiText("及时传回输出","Stream output immediately")}</label>
      </div>` : ""}
      <div class="launch-options">
        ${model.options.map((row, idx) => `<div class="launch-option">
          <label class="check-row"><input type="checkbox" data-opt-field="enabled" data-opt-index="${idx}" ${row.enabled ? "checked" : ""}>${uiText("启用","Enable")}</label>
          ${row.kind !== "argument" ? `<label class="field">${row.kind === "switch" ? uiText("开关","Flag") : uiText("选项","Option")}<input data-opt-field="name" data-opt-index="${idx}" value="${escape(row.name)}" placeholder="--mode"></label>` : ""}
          ${row.kind !== "switch" ? `<label class="field">${row.kind === "argument" ? uiText("参数值","Argument value") : uiText("选项值","Option value")}<input data-opt-field="value" data-opt-index="${idx}" value="${escape(row.value)}"></label>` : ""}
          ${iconButton("trash", uiMessage("移除参数","Remove argument"), { className: "danger-text", "data-remove-opt": idx })}
        </div>`).join("")}
      </div>
      <div class="launch-option-add">
        <label class="field"><oea-label data-ui-zh="添加启动参数" data-ui-en="Add launch argument">添加启动参数</oea-label><select data-new-opt-kind>
          <option value="option" ${uiOption("带值选项（如 --port 8000）","Option with value (e.g. --port 8000)")}>${uiText("带值选项（如 --port 8000）","Option with value (e.g. --port 8000)")}</option>
          <option value="switch" ${uiOption("布尔开关（如 --verbose）","Flag (e.g. --verbose)")}>${uiText("布尔开关（如 --verbose）","Flag (e.g. --verbose)")}</option>
          <option value="argument" ${uiOption("位置参数","Positional argument")}>${uiText("位置参数","Positional argument")}</option>
        </select></label>
        ${iconButton("plus", uiMessage("添加参数","Add argument"), { "data-add-opt": true })}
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
          const picked = await pickPath({ mode: "file", category: "script", title: languageLabel("选择运行程序","Choose executable"), filters: FILTERS.program, currentValue: model.program });
          if (!picked.cancelled) { model.program = picked.path; drawStdioFields(); }
        } else if (pickEntry) {
          const picked = await pickPath({ mode: "file", category: "script", title: languageLabel("选择入口脚本","Choose entry script"), filters: FILTERS.script, currentValue: model.entry });
          if (!picked.cancelled) { model.entry = picked.path; drawStdioFields(); }
        } else if (pickCwd) {
          const picked = await pickPath({ mode: "folder", category: "workspace_dir", title: languageLabel("选择工作目录","Choose working directory"), currentValue: cwdValue });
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
      notify(uiMessage(`已保存「${definition.name}」的连接设置${secretValue ? "并更新认证密钥" : ""}。`,`Saved connection settings for ${definition.name}.${secretValue ? " Credentials updated." : ""}`));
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
        <small>HTTP · ${component.ownership === "reference" ? uiText("引用","Referenced") : uiText("专属","Dedicated")}</small>
      </div>
      ${needsConfig ? '<span class="meta-chip warn"><oea-label data-ui-zh="请填写地址与密钥" data-ui-en="Enter the URL and key">请填写地址与密钥</oea-label></span>' : '<span class="meta-chip ready"><oea-label data-ui-zh="已配置" data-ui-en="Configured">已配置</oea-label></span>'}
    </div>
    <form class="inline-connect-form">
      <div class="inline-connect-grid">
        <label class="field"><oea-label data-ui-zh="服务地址" data-ui-en="Service URL">服务地址</oea-label><input name="url" type="url" required placeholder="https://your-service/mcp" value="${escape(def.url || "")}"></label>
        <label class="field"><oea-label data-ui-zh="访问密钥（留空保持当前认证）" data-ui-en="Access key (leave blank to keep current credentials)">访问密钥（留空保持当前认证）</oea-label><input name="secretValue" type="password" autocomplete="new-password" ${headerKeys.length ? uiAttr("placeholder","已保存：{0}","Saved: {0}",headerKeys.join(", ")) : uiAttr("placeholder","粘贴服务提供的密钥或 Bearer Token","Paste the service key or bearer token")}></label>
      </div>
      <details class="advanced-panel">
        <summary><oea-label data-ui-zh="名称与请求头设置" data-ui-en="Name and request headers">名称与请求头设置</oea-label></summary>
        <div class="compact-form-grid">
          <label class="field"><oea-label data-ui-zh="显示名称" data-ui-en="Display name">显示名称</oea-label><input name="display" required value="${escape(def.name)}"></label>
          <label class="field"><oea-label data-ui-zh="认证请求头名称" data-ui-en="Authentication header name">认证请求头名称</oea-label><input name="secretName" value="${escape(headerKeys[0] || "Authorization")}" placeholder="Authorization"></label>
        </div>
      </details>
      <div class="inline-connect-footer">
        <span class="v2-muted"><oea-label data-ui-zh="普通连接只需填写服务地址与密钥；密钥安全保存在本机。" data-ui-en="Enter the service URL and key. The key is stored securely on this device.">普通连接只需填写服务地址与密钥；密钥安全保存在本机。</oea-label></span>
        ${iconButton("check", uiMessage("保存连接","Save connection"), { type: "submit", className: "primary" })}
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
      notify(uiMessage(`已保存「${definition.name}」的连接地址${secretValue ? "和访问密钥" : ""}。`,`Saved the connection URL for ${definition.name}.${secretValue ? " Access key updated." : ""}`));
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
  root.innerHTML = `<section class="library plugin-detail" ${uiAttr("aria-label","插件设置","Plugin settings")}>
    <button class="text-link plugin-back" data-back>${icon("chevron")}${uiText("返回插件","Back to plugins")}</button>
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
        panel.innerHTML = `<h1><oea-label data-ui-zh="插件已移除" data-ui-en="Plugin removed">插件已移除</oea-label></h1>`;
        return;
      }
      plugin = saved;
      const name = pluginDisplayName(plugin);
      const provider = plugin.manifest?.extensions?.["org.oea"]?.agent_provider;
      const issues = plugin.manifest?.extensions?.["org.oea"]?.issues || [];
      const mcpComponents = (plugin.components || []).map((c, idx) => ({ component: c, idx })).filter(({ component }) => component.kind === "mcp" && component.definition);
      const skillComponents = (plugin.components || []).map((c, idx) => ({ component: c, idx })).filter(({ component }) => component.kind !== "mcp");

      panel.innerHTML = `<header class="library-header">
          <div class="plugin-identity">
            ${glyph(name, plugin.id === "agent-factory" ? "agents" : "cube", plugin.id === "agent-factory" ? "jade" : "iris")}
            <div>
              <h1>${localizedText(name)}</h1>
              <small>${plugin.official ? uiText("官方内置 · ","Official · ") : ""}v${escape(plugin.version)}${plugin.description && !provider ? " · " + escape(plugin.description) : ""}</small>
            </div>
          </div>
          <div class="v2-actions">
            ${plugin.id === "plugin-creator" && plugin.enabled ? iconButton("download", uiMessage("导出插件包","Export plugin package"), { className: "primary", "data-build": true }) : ""}
            ${plugin.official ? "" : `${iconButton("refresh", uiMessage("更新插件","Update plugin"), { "data-update": true })}${iconButton("trash", uiMessage("移除插件","Remove plugin"), { className: "danger-text", "data-remove": true })}`}
            <button type="button" class="plugin-switch" role="switch" ${plugin.enabled ? uiAttr("title","已启用，点击停用","Enabled. Click to disable.") : uiAttr("title","已停用，点击启用","Disabled. Click to enable.")} ${uiAttr("aria-label","启用插件","Enable plugin")} aria-checked="${plugin.enabled}" data-toggle>
              <span aria-hidden="true"></span>
            </button>
          </div>
        </header>
        ${issues.length ? `<div class="boundary-note">${icon("info")}<div>${issues.map(issue => `${localizedText(issue.component || issue.field || uiMessage("插件","Plugin"))}：${localizedText(issue.reason === "CONFIGURATION_REQUIRED" ? uiMessage("请在下方填写连接信息后保存","Enter the connection details below and save") : issue.error?.safe_message || issue.error?.code || issue.reason || uiMessage("组件不可用","Component unavailable"))}`).join("；")}</div></div>` : ""}
        ${mcpComponents.length ? '<section class="plugin-settings-section"><h2><oea-label data-ui-zh="连接信息" data-ui-en="Connection details">连接信息</oea-label></h2><div data-inline-connections></div></section>' : ""}
        ${provider ? `<section class="plugin-settings-section"><h2>${uiText("第三方对话","Agent provider")}</h2>
          <p>${uiText("支持与 {0} 私聊，也可在群聊中 @ 它。",
            "Chat with {0} privately or mention it in a group.",provider.name)}</p></section>` : ""}
        ${skillComponents.length ? `<section class="plugin-settings-section"><h2><oea-label data-ui-zh="包含技能" data-ui-en="Included skills">包含技能</oea-label></h2><ul class="plugin-components">${skillComponents.map(({ component, idx }) => {
          const title = component.definition?.name || component.name || component.skill_id;
          return `<li class="plugin-component">
            ${glyph(title, "book", "ochre")}
            <span class="plugin-component-name"><strong>${escape(title)}</strong><small>Skill · ${component.ownership === "reference" ? uiText("引用","Referenced") : uiText("插件专属","Plugin-specific")}</small></span>
            ${iconButton("eye", uiMessage("查看技能","View skill"), { "data-read": idx })}
          </li>`;
        }).join("")}</ul></section>` : ""}
        ${(plugin.operations || []).length ? `<section class="plugin-settings-section"><h2><oea-label data-ui-zh="平台能力" data-ui-en="Platform capabilities">平台能力</oea-label></h2><div class="plugin-operations">${plugin.operations.map(op => `<code>${escape(op)}</code>`).join("")}</div></section>` : ""}`;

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
        panel.innerHTML = `<div role="alert">${escape(error.message)}</div>${iconButton("refresh", uiMessage("重新读取","Reload"), { "data-retry": true })}`;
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
        confirmRemoval(uiMessage("移除插件","Remove plugin"), pluginName(saved), async () => {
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
