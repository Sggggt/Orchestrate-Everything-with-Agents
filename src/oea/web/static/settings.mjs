import { $, escape, icon, iconButton, rpc, element, modal, notify, empty, confirmRemoval } from "./ui.mjs";
import { message as uiMessage, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
import { pluginName } from "./library.mjs";
import { listChoices, modelOptions } from "./api-box.mjs";
import { defaults, formField, getAt, setAt, schemaAt } from "./configuration-form.mjs";
import { renderArchitecture } from "./architecture-settings.mjs";
import { reveal } from "./motion.mjs";
import { LOCAL_TOOLS, renderCheckGrid, renderMcpPermissionPicker, toggleItem } from "./capabilities.mjs";

const drafts = new Map();
let selected = null, tab = 0, createRequested = false;

export function selectSettingsAgent(id, create = false) { if (id) selected = id; tab = 0; createRequested = create; }
export function clearRemovedAgent(app, id) { drafts.delete(app.state.project.id + ":" + id); if (selected === id) selected = null; }
export async function removeAgent(app, id, revision) {
  const result = await app.rpc("agents.remove", { agent_id: id, project_id: app.state.project.id, expected_revision: revision });
  clearRemovedAgent(app, id);
  await app.reloadAgents();
  return result;
}

const groups = [
  ["概览与画布", "Overview and canvas", []],
  ["基本信息与职责", "Identity and responsibilities", [["instructions", "system"]]],
  ["工具与运行设置", "Tools and run settings", [["workspace", "inherit_project"], ["workspace", "sandbox"], ["workspace", "network"], ["workspace", "project"], ["workspace", "references"], ["context", "input_tokens"], ["execution", "budget"]]],
  ["通信与协调", "Communication and coordination", []],
];
const basic = {
  workspace: ["inherit_project", "project", "work", "references", "writable_project_paths", "writable_directories", "sandbox", "network"],
  budget: ["max_uncached_input_tokens", "max_output_tokens", "max_cost", "currency", "max_elapsed_seconds"],
};

export function renderAdvancedEnvironment(fields, add) {
  const section = element(`<details class="schema-object"><summary>${uiText("高级工作环境", "Advanced execution environment")}</summary><p>${uiText("系统读取默认只读；项目及其他业务目录写入须显式配置。", "Host reads are read-only; configure project and other business-directory writes explicitly.")}</p><div class="form-grid"></div></details>`);
  fields.append(section);
  const target = $(".form-grid", section);
  for (const name of ["read_scope", "environment_mode", "denied_directories", "shared_changes", "work", "writable_project_paths", "writable_directories", "shell", "environment", "command_timeout_seconds", "command_output_bytes", "command_inline_bytes"]) {
    add(["workspace", name], null, target);
  }
}

function partnerFields(owner, agents, role, changed) {
  const prefix = `partners-${role}`;
  const section = element(`<div class="partner-fields"><div class="field"><label for="${prefix}">${uiText("允许联系的伙伴", "Allowed contacts")}</label><div class="input-actions"><input id="${prefix}" list="${prefix}-options" ${uiAttr("placeholder", "选择伙伴或输入 Agent ID", "Select a partner or enter an agent ID")}><datalist id="${prefix}-options"></datalist>${iconButton("plus", uiMessage("添加伙伴", "Add partner"))}</div><div class="partner-list"></div></div></div>`);
  const input = $("input[list]", section), list = $(".partner-list", section);
  const partners = agents.map(row => row.definition).filter(agent => agent.id !== owner.id);
  const names = new Map(partners.map(agent => [agent.id, agent.name]));
  $("datalist", section).innerHTML = partners.map(agent => `<option value="${escape(agent.id)}" label="${escape(agent.name)}"></option>`).join("");
  const render = () => {
    list.replaceChildren();
    for (const id of owner.communication?.departments || []) {
      const row = element(`<span class="partner-entry"><span title="${escape(id)}">${escape(names.get(id) || id)}</span>${iconButton("close", `移除 ${names.get(id) || id}`)}</span>`);
      $("button", row).onclick = () => { owner.communication.departments = owner.communication.departments.filter(item => item !== id); changed(); render(); };
      list.append(row);
    }
  };
  const add = () => {
    const id = input.value.trim();
    if (!id) return;
    if (!/^[a-z][a-z0-9_-]{0,63}$/.test(id)) { notify(uiMessage("请输入有效的 Agent ID。", "Enter a valid agent ID."), true); return; }
    const permission = owner.communication ??= {};
    permission.departments = [...new Set([...(permission.departments || []), id])];
    input.value = ""; changed(); render();
  };
  $(".input-actions button", section).onclick = add;
  input.onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); add(); } };
  render();
  return section;
}

export function configurationCheck(check) {
  return `<section class="configuration-report"><dl class="v2-kv"><dt>${uiText("模型配置", "Model settings")}</dt><dd>${check.model.state === "configured" ? uiText("已配置", "Configured") : uiText("需要配置", "Setup required")}</dd><dt>${uiText("工具配置", "Tool settings")}</dt><dd>${check.tools.unavailable.length ? escape(check.tools.unavailable.join("、")) : uiText("配置可用", "Configuration ready")}</dd><dt>${uiText("目录检查", "Directory checks")}</dt><dd>${check.workspace_check.state === "resolved" ? uiText("目录已解析", "Directory resolved") : escape(check.workspace_check.issues.map(value => value.code).join("、"))}</dd><dt>${uiText("程序查找", "Executable lookup")}</dt><dd>${check.executables.length ? check.executables.map(value => `${escape(value.kind)}：${value.available ? languageLabel("已找到", "Found") : languageLabel("未找到", "Not found")}`).join("；") : uiText("未配置外部程序", "No external program configured")}</dd></dl><details><summary>${uiText("查看能力与目录", "View capabilities and directories")}</summary><pre class="v2-pre">${escape(JSON.stringify({ tools: check.tools, workspace: check.workspace_check, executables: check.executables }, null, 2))}</pre></details></section>`;
}

function draftFor(app, identity) {
  const key = app.state.project.id + ":" + identity;
  const row = app.state.agents.find(value => value.definition.id === identity);
  const existing = drafts.get(key);
  if (!existing || (row && !existing.dirty && existing.revision !== row.revision)) {
    drafts.set(key, { definition: structuredClone(row.definition), revision: row.revision, dirty: false });
  }
  return drafts.get(key);
}

export async function renderSettings(app, root) {
  const s = app.state;
  root.className = "settings-layout";
  if (selected && !s.agents.some(value => value.definition.id === selected) && !drafts.has(s.project.id + ":" + selected)) selected = null;
  selected ??= s.agents[0]?.definition.id;
  root.innerHTML = `<aside class="settings-list"><button class="icon-btn" id="new-agent" ${uiAttr("title", "新建 Agent", "New agent")} ${uiAttr("aria-label", "新建 Agent", "New agent")}>${icon("plus")}</button><div id="agent-options">${s.agents.map(row => `<button class="settings-agent ${row.definition.id === selected ? "active" : ""}" data-agent="${escape(row.definition.id)}"><span class="v2-avatar">${escape(row.definition.name.slice(0, 1))}</span><span class="settings-agent-name" title="${escape(row.definition.id)}"><strong>${escape(row.definition.name)}</strong></span><span class="dot ${row.definition.enabled ? "online" : ""}" ${row.definition.enabled ? uiAttr("title","启用","Enabled") : uiAttr("title","停用","Disabled")} ${row.definition.enabled ? uiAttr("aria-label","启用","Enabled") : uiAttr("aria-label","停用","Disabled")}></span></button>`).join("")}</div></aside><section class="settings-form"><div class="v2-heading"><div><h1>${uiText("Agent 设置", "Agent settings")}</h1></div><div class="v2-actions"><button class="icon-btn" id="import-agent" ${uiAttr("title", "导入配置", "Import configuration")} ${uiAttr("aria-label", "导入配置", "Import configuration")}>${icon("upload")}</button><button class="icon-btn" id="export-agent" ${uiAttr("title", "导出配置", "Export configuration")} ${uiAttr("aria-label", "导出配置", "Export configuration")}>${icon("download")}</button></div></div><nav class="v2-tabs" ${uiAttr("aria-label", "配置分组", "Configuration groups")}>${groups.map(([title,english], index) => `<button data-tab="${index}" class="${index === tab ? "active" : ""}">${uiText(title,english)}</button>`).join("")}</nav><div id="config-body"></div></section>`;
  for (const button of root.querySelectorAll("[data-agent]")) {
    button.onclick = async () => { selected = button.dataset.agent; await renderSettings(app, root); reveal($("#config-body", root)); };
  }
  for (const button of root.querySelectorAll("[data-tab]")) {
    button.onclick = async () => {
      const nextTab = Number(button.dataset.tab);
      const direction = nextTab === tab ? 0 : nextTab > tab ? 1 : -1;
      tab = nextTab;
      for (const item of root.querySelectorAll("[data-tab]")) item.classList.toggle("active", item === button);
      await renderBody();
      reveal($("#config-body", root), { direction });
    };
  }
  $("#new-agent", root).onclick = () => newAgent(app, root);
  $("#export-agent", root).onclick = () => {
    if (!selected) return;
    const draft = draftFor(app, selected);
    const url = URL.createObjectURL(new Blob([JSON.stringify(draft.definition, null, 2)], { type: "application/json" }));
    const link = document.createElement("a"); link.href = url; link.download = draft.definition.id + ".json"; link.click(); URL.revokeObjectURL(url);
  };
  $("#import-agent", root).onclick = () => {
    const content = element(`<form><div class="field"><label for="agent-import">${uiText("Agent 配置 JSON", "Agent configuration JSON")}</label><textarea id="agent-import" rows="14" required></textarea></div><footer class="dialog-footer">${iconButton("upload", uiMessage("载入表单", "Load form"), { type: "submit", className: "primary" })}</footer></form>`);
    const close = modal(uiMessage("导入 Agent 配置", "Import agent configuration"), content);
    content.onsubmit = event => {
      event.preventDefault();
      try {
        const definition = JSON.parse($("textarea", content).value);
        if ([definition, definition.manager].some(owner => owner && ("model" in owner || "summary_model" in owner))) throw new Error(languageLabel("请通过离线迁移转换旧模型配置，再导入 Box 引用。", "Migrate legacy model settings offline before importing Box references."));
        if (!definition.id || !definition.name) throw new Error(languageLabel("配置需要 id 和 name", "Configuration requires id and name."));
        if (definition.project_id && definition.project_id !== s.project.id) throw new Error(languageLabel("配置属于其他项目，请检查项目归属", "This configuration belongs to a different project."));
        const row = s.agents.find(value => value.definition.id === definition.id);
        definition.project_id ??= s.project.id;
        drafts.set(s.project.id + ":" + definition.id, { definition, revision: row?.revision || 0, dirty: true });
        selected = definition.id; close(); renderSettings(app, root);
      } catch (error) { notify(error.message, true); }
    };
  };

  async function renderBody() {
    const body = $("#config-body", root);
    if (!selected) { body.innerHTML = empty(uiMessage("添加一个 Agent", "Add an agent"), ""); return; }
    const draft = draftFor(app, selected), [, , paths] = groups[tab];
    const definition = draft.definition, tools = definition.tools || {}, toolCount = (tools.local?.length || 0) + (tools.functions?.length || 0);
    const form = element(`<form class="v2-config-form">
      <header class="settings-profile"><span class="settings-profile-avatar" title="${escape(definition.id)}">${icon("agents")}</span><div><h2>${escape(definition.name || selected)}</h2></div>${iconButton("check", uiMessage("保存设置", "Save settings"), { type: "submit", className: "primary", id: "save-agent" })}</header>
      <div class="settings-capabilities"><span ${uiAttr("title", "本地工具", "Local tools")} ${uiAttr("aria-label","{0} 个本地工具","{0} local tools",toolCount)}>${icon("terminal")}${toolCount}</span>${tools.mcp?.length ? `<span ${uiAttr("title", "MCP 服务", "MCP services")} ${uiAttr("aria-label","{0} 个 MCP 服务","{0} MCP services",tools.mcp.length)}>${icon("plug")}${tools.mcp.length}</span>` : ""}<span title="Skills" ${uiAttr("aria-label","{0} 个 Skill","{0} skills",definition.skills?.length || 0)}>${icon("book")}${definition.skills?.length || 0}</span><span ${definition.workspace?.inherit_project !== false ? uiAttr("title","继承项目环境","Use project environment") : uiAttr("title","独立工作环境","Separate environment")} ${definition.workspace?.inherit_project !== false ? uiAttr("aria-label","继承项目环境","Use project environment") : uiAttr("aria-label","独立工作环境","Separate environment")}>${icon("folder")}</span></div>
      <div id="architecture-settings" ${tab !== 0 ? "hidden" : ""}></div><div id="config-fields" class="settings-fields"></div>
      <footer class="settings-management" role="group" ${uiAttr("aria-label", "Agent 管理", "Agent management")}>
        ${iconButton("shield", uiMessage("检查配置", "Check configuration"), { id: "check-agent", disabled: !draft.revision })}
        ${iconButton("trash", uiMessage("删除 Agent", "Delete agent"), { id: "remove-agent", className: "danger-text", disabled: !draft.revision })}
      </footer></form>`);
    body.replaceChildren(form);
    const save = $("#save-agent", form);
    const changed = () => {
      draft.dirty = true;
      save.classList.add("has-changes");
      const zh="保存设置（有未保存的修改）", en="Save settings (unsaved changes)";
      for (const name of ["title","aria-label"]) {
        save.setAttribute(name,languageLabel(zh,en));
        save.setAttribute("data-ui-"+name+"-zh",zh);
        save.setAttribute("data-ui-"+name+"-en",en);
      }
    };
    if (draft.dirty) changed();
    const fields = $("#config-fields", form);
    const add = (path, schema, target = fields) => {
      const name = path.at(-1);
      target.append(formField({ schema: schema || schemaAt(s.schema, path), root: s.schema, get: () => getAt(draft.definition, path), set: value => setAt(draft.definition, path, value), name, path, changed, basic: basic[name] }));
    };
    if (tab === 1) {
      const metadata = element(`<section class="schema-object"><h3>${uiText("基本信息", "General")}</h3><div class="form-grid"></div></section>`);
      $("#config-fields", form).append(metadata);
      for (const key of ["name", "description", "enabled"]) {
        const field = formField({ schema: s.schema.properties[key], root: s.schema, get: () => draft.definition[key], set: value => draft.definition[key] = value, name: key, path: [key], changed });
        $(".form-grid", metadata).append(field);
      }
    }
    if (tab === 2) {
      await capabilitySelectors(app, definition, fields, changed);
    }
    for (const path of paths) add(path);
    if (tab === 2) renderAdvancedEnvironment(fields, add);
    if (tab === 3) {
      const section = element(`<section class="communication-settings"><fieldset><legend>${uiText("主 Agent", "Lead agent")}</legend><div data-main-partners></div></fieldset><section class="manager-settings" aria-labelledby="manager-settings-title"><div class="manager-heading"><div><h3 id="manager-settings-title">${uiText("协调角色", "Manager role")}</h3><p>${uiText("由 Manager 分配实例工作并跟进结果。", "The manager assigns work to instances and follows up on results.")}</p></div><label class="communication-switch"><span>${uiText("启用协调角色", "Enable manager role")}</span><input type="checkbox" role="switch" id="enable-manager"></label></div><div data-manager-fields></div></section></section>`);
      fields.append(section);
      $("[data-main-partners]", section).append(partnerFields(definition, s.agents, "main", changed));
      const managerFields = $("[data-manager-fields]", section), toggle = $("#enable-manager", section);
      let previousManager = definition.manager;
      const models = await listChoices(app, "models.list");
      const renderManager = () => {
        managerFields.replaceChildren();
        if (!definition.manager) return;
        const manager = definition.manager;
        const linked = manager.model_ref == null;
        const model = element(`<div class="manager-model"><label class="communication-switch"><span>${uiText("跟随 Agent 模型", "Use agent model")}</span><input type="checkbox" role="switch" data-link-model></label><label class="field">${uiText("模型", "Model")}<select required>${modelOptions(models, linked ? definition.model_ref : manager.model_ref)}</select></label></div>`);
        const link = $("[data-link-model]", model), select = $("select", model);
        link.checked = linked;
        link.disabled = linked && !models.length;
        select.disabled = linked;
        select.onchange = () => { manager.model_ref = select.value; changed(); };
        link.onchange = () => {
          select.disabled = link.checked;
          if (link.checked) {
            manager.model_ref = null;
            select.value = definition.model_ref || "";
          } else {
            select.value = models.find(item => item.id === definition.model_ref)?.id || models[0]?.id || "";
            manager.model_ref = select.value;
          }
          changed();
        };
        managerFields.append(model);
        add(["manager", "instructions", "system"], null, managerFields);
        managerFields.append(partnerFields(definition.manager, s.agents.filter(row => row.definition.id !== definition.id), "manager", changed));
      };
      toggle.checked = !!definition.manager;
      toggle.onchange = () => {
        if (toggle.checked) definition.manager = previousManager ?? defaults(s.schema.$defs.Manager, s.schema);
        else { previousManager = definition.manager; definition.manager = null; }
        changed(); renderManager();
      };
      renderManager();
    }
    const checkButton = $("#check-agent", form);
    checkButton.onclick = async () => {
      checkButton.disabled = true;
      try {
        const result = await rpc("agents.check", { agent_id: definition.id, project_id: s.project.id });
        if (form.isConnected) modal(uiMessage("已保存配置检查", "Saved configuration check"), element(configurationCheck(result)));
      } catch (error) {
        if (form.isConnected) notify(error.message, true);
      } finally {
        checkButton.disabled = false;
      }
    };
    $("#remove-agent", form).onclick = () => {
      const id = draft.definition.id;
      confirmRemoval(uiMessage("删除 Agent", "Delete agent"), uiMessage("删除 {0} 后将停止接受新工作。历史任务、回执、产物和源文件保留；未结束或待核对的工作会阻止删除。","Deleting {0} stops new work. Task history, receipts, artifacts and source files are kept. Resolve active work and pending reviews first.",draft.definition.name), async () => {
        await removeAgent(app, id, draft.revision);
        await renderSettings(app, root);
        notify(uiMessage("Agent 已删除，历史和文件已保留。", "Agent deleted. History and files have been kept."));
      });
    };
    form.onsubmit = async event => {
      event.preventDefault();
      const button = form.querySelector("button[type=submit]");
      button.disabled = true;
      try {
        const saved = await rpc("agents.save", { definition: draft.definition, expected_revision: draft.revision });
        Object.assign(draft, { revision: saved.revision, definition: saved.definition, dirty: false });
        await app.reloadAgents();
        notify(uiMessage("配置已保存", "Configuration saved"));
        await renderSettings(app, root);
      } catch (error) { notify(error.message, true); } finally { button.disabled = false; }
    };
    if (tab === 0) await renderArchitecture(app, $("#architecture-settings", form), draft);
  }

  await renderBody();
  if (!root.isConnected) return;
  if (createRequested) { createRequested = false; await newAgent(app, root); }
  app.onAgentEvent = fact => {
    if (fact?.kind === "agent.removed") clearRemovedAgent(app, fact.data.agent_id);
    if (s.page !== "agent-settings" || !root.isConnected) return;
    const current = selected && draftFor(app, selected);
    if (current?.dirty) {
      if (fact?.data?.agent_id === selected) notify(uiMessage("服务端已更新，请核对当前草稿", "Server configuration changed. Review your draft."));
    } else renderSettings(app, root);
  };
  app.onArchitectureEvent = fact => {
    if (s.page !== "agent-settings" || !root.isConnected || fact.project_id && fact.project_id !== s.project.id || tab !== 0) return;
    const area = $("#architecture-settings", root), draft = selected && draftFor(app, selected);
    if (area && draft) renderArchitecture(app, area, draft);
  };
}

async function newAgent(app, root) {
  const projectId = app.state.project.id;
  let models;
  try { models = await listChoices(app, "models.list"); } catch (error) { notify(error.message, true); return; }
  if (!root.isConnected || app.state.page !== "agent-settings" || app.state.project?.id !== projectId) return;
  const form = element(`<form><label class="field">${uiText("Agent 名称", "Agent name")}<input name="agentName" required maxlength="80"></label><label class="field">${uiText("稳定标识", "Stable ID")}<input name="identity" required pattern="[a-z][a-z0-9_\\-]{0,63}" placeholder="reviewer"></label>
    <label class="field">${uiText("默认模型", "Default model")}<select name="modelRef" required>${modelOptions(models, null)}</select></label>${models.length ? "" : `<div class="v2-actions"><button type="button" class="icon-btn" data-box ${uiAttr("title", "打开 API Box", "Open API Box")} ${uiAttr("aria-label", "打开 API Box", "Open API Box")}>` + icon("sliders") + "</button></div>"}
    <footer class="dialog-footer">${iconButton("plus", uiMessage("创建配置草稿", "Create configuration draft"), { type: "submit", className: "primary", disabled: !models.length })}</footer></form>`);
  const close = modal(uiMessage("新建 Agent", "New agent"), form);
  if ($("[data-box]", form)) $("[data-box]", form).onclick = () => { close(); app.navigate("api-box"); };
  form.onsubmit = event => {
    event.preventDefault();
    const fields = form.elements, id = fields.identity.value;
    if (app.state.agents.some(row => row.definition.id === id)) { notify(uiMessage("此标识已存在。", "This ID already exists."), true); return; }
    const definition = defaults(app.state.schema, app.state.schema);
    definition.manager ??= defaults(app.state.schema.$defs.Manager, app.state.schema);
    Object.assign(definition, { id, name: fields.agentName.value, model_ref: fields.modelRef.value, project_id: projectId });
    drafts.set(projectId + ":" + id, { definition, revision: 0, dirty: true });
    selected = id; tab = 0; close(); renderSettings(app, root);
  };
}

async function capabilitySelectors(app, definition, fields, changed) {
  const project_id = app.state.project?.id || null;
  const [rawPlugins, mcpRows, skillRows, models] = await Promise.all([
    listChoices(app, "plugins.list"),
    listChoices(app, "mcp.list"),
    listChoices(app, "skills.list", { project_id }),
    listChoices(app, "models.list"),
  ]);
  if (!fields.isConnected) return;

  const plugins = rawPlugins.map(item => ({ id: item.id, name: pluginName(item) }));
  const pluginSection = element(`<section class="schema-object plugin-grants"><h3>${uiText("插件", "Plugins")}</h3><div class="grant-grid" data-plugin-grid></div></section>`);
  fields.append(pluginSection);
  const creation = definition.creation ??= { enabled: false, model_refs: [], plugins: [], recursive: false };
  const factory = element(`<fieldset><legend>${uiText("Agent 工厂", "Agent factory")}</legend><label class="permission-toggle"><input type="checkbox" data-enable>${uiText("允许创建 Agent", "Allow agent creation")}</label><div data-creation></div></fieldset>`);
  renderCheckGrid($("[data-plugin-grid]", pluginSection), plugins, definition.plugins || [], (id, on) => {
    definition.plugins = toggleItem(definition.plugins || [], id, on);
    if (id === "agent-factory" && !on) creation.enabled = false;
    changed();
    syncFactory();
  });
  pluginSection.append(factory);
  const enableFactory = $("[data-enable]", factory), permissions = $("[data-creation]", factory);
  const syncFactory = () => {
    const bound = definition.plugins?.includes("agent-factory");
    factory.hidden = !bound; enableFactory.disabled = !bound; enableFactory.checked = creation.enabled;
    permissions.hidden = !creation.enabled;
  };
  enableFactory.onchange = () => { creation.enabled = enableFactory.checked; changed(); syncFactory(); };
  syncFactory();
  permissions.innerHTML = `<h4>${uiText("允许的模型", "Allowed models")}</h4><div data-models></div><h4>${uiText("允许的插件", "Allowed plugins")}</h4><div data-plugins></div><label class="permission-toggle"><input type="checkbox" data-recursive>${uiText("允许新 Agent 继续创建定义", "Allow new agents to create definitions")}</label>`;
  renderCheckGrid($("[data-models]", permissions), models, creation.model_refs, (id, on) => { creation.model_refs = toggleItem(creation.model_refs, id, on); changed(); });
  renderCheckGrid($("[data-plugins]", permissions), plugins, creation.plugins, (id, on) => { creation.plugins = toggleItem(creation.plugins, id, on); changed(); });
  const recursive = $("[data-recursive]", permissions);
  recursive.checked = creation.recursive;
  recursive.onchange = () => { creation.recursive = recursive.checked; changed(); };

  definition.tools ??= { loading: "deferred", schema_budget_tokens: null, local: [], mcp: [], functions: [] };
  const localSection = element(`<section class="schema-object plugin-grants"><h3>${uiText("本地工具", "Local tools")}</h3><div class="grant-grid" data-local-grid></div></section>`);
  fields.append(localSection);
  renderCheckGrid(
    $("[data-local-grid]", localSection),
    LOCAL_TOOLS.map(([id, name, englishName]) => ({ id, name, englishName })),
    definition.tools.local || [],
    (id, on) => { definition.tools.local = toggleItem(definition.tools.local || [], id, on); changed(); },
  );

  const mcpSection = element('<section class="schema-object plugin-grants"><h3>MCP</h3><div class="grant-grid" data-mcp-grid></div><div data-mcp-tools></div></section>');
  fields.append(mcpSection);
  await renderMcpPermissionPicker({
    grid: $("[data-mcp-grid]", mcpSection),
    toolsHost: $("[data-mcp-tools]", mcpSection),
    mcpRows,
    getBindings: () => definition.tools.mcp,
    setBindings: next => { definition.tools.mcp = next; },
    rpc: app.rpc,
    changed,
  });

  const skillSection = element('<section class="schema-object plugin-grants"><h3>Skills</h3><div class="grant-grid" data-skill-grid></div></section>');
  fields.append(skillSection);
  const skillMap = new Map(skillRows.map(row => [row.definition.id, row.definition.name || row.definition.id]));
  const skillItems = skillRows.map(row => ({ id: row.definition.id, name: row.definition.name || row.definition.id }));
  for (const bound of definition.skills || []) {
    if (!skillMap.has(bound.id)) {
      skillMap.set(bound.id, bound.name || bound.id);
      skillItems.push({ id: bound.id, name: bound.name || bound.id });
    }
  }
  const rememberedSkills = new Map((definition.skills || []).map(item => [item.id, item]));
  renderCheckGrid($("[data-skill-grid]", skillSection), skillItems, (definition.skills || []).map(item => item.id), (skillId, on) => {
    const existing = definition.skills || [];
    if (on) {
      if (!existing.some(item => item.id === skillId)) {
        definition.skills = [...existing, rememberedSkills.get(skillId) || { id: skillId }];
      }
    } else {
      const removed = existing.find(item => item.id === skillId);
      if (removed) rememberedSkills.set(skillId, removed);
      definition.skills = existing.filter(item => item.id !== skillId);
    }
    changed();
  });
}
