import { localizedText } from "./library.mjs";
import { message as uiMessage, label as languageLabel, uiText, uiAttr } from "./preferences.mjs";
/* Application OAP onboarding wizard, capability grant editor, and connection config writer. */
import { $, escape, icon, iconButton, element, modal, notify } from "./ui.mjs";
import { defaults } from "./configuration-form.mjs";
import { FILTERS, createFolderListEditor, pickPath, revealPath, uiCall } from "./file-picker.mjs";
import { reveal } from "./motion.mjs";
import { LOCAL_TOOLS, renderCheckGrid, toggleItem } from "./capabilities.mjs";
import { prepareBrowserSave } from "./browser-files.mjs";

const APP_CONFIG_PATH_PREFIX = "oea-app-config-path:";

export function rememberedAppConfigPath(appId) {
  try { return localStorage.getItem(APP_CONFIG_PATH_PREFIX + appId) || ""; } catch { return ""; }
}

export function rememberAppConfigPath(appId, path) {
  try {
    if (path) localStorage.setItem(APP_CONFIG_PATH_PREFIX + appId, path);
    else localStorage.removeItem(APP_CONFIG_PATH_PREFIX + appId);
  } catch { /* ignore */ }
}

export function buildConnectionPayload(appRecord, credential, bindings, agents) {
  const origin = typeof location !== "undefined" ? location.origin : "http://127.0.0.1:8890";
  return {
    protocol: "OAP",
    protocol_version: "1.0",
    oap_url: origin + "/api/oap/v1",
    app_id: appRecord.id,
    app_name: appRecord.name,
    credential,
    agents: (bindings || []).map(item => ({
      binding_id: item.id,
      project_id: item.project_id,
      agent_id: item.agent_id,
      agent_name: agents.find(row => row.definition.id === item.agent_id)?.definition.name || item.agent_id,
      enabled: !!item.enabled,
    })),
  };
}

function downloadJson(filename, value) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2) + "\n"], { type: "application/json;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function defaultGrant(grantSchema, rootSchema) {
  const grant = grantSchema ? defaults(grantSchema, rootSchema) : {
    model: true,
    tools: { loading: "deferred", schema_budget_tokens: null, local: [], mcp: [], functions: [] },
    skills: [],
    agent_md: false,
    workspace: { inherit_project: false, read_scope: "configured", environment_mode: "isolated", denied_directories: [], project: null, work: null, references: [], writable_project_paths: [], writable_directories: [], sandbox: "native", network: "deny", shell: [], environment: {}, command_timeout_seconds: 120, command_output_bytes: 1048576, command_inline_bytes: 8192 },
    budget: { max_model_calls: null, max_total_input_tokens: null, max_uncached_input_tokens: null, max_output_tokens: null, max_cost: null, currency: "USD", finalization_fraction: 0.1, recovery_fraction: 0.1, max_tool_calls: null, max_elapsed_seconds: null, max_stalled_model_calls: null },
    trusted_extensions: false,
  };
  grant.workspace = {
    ...(grant.workspace || {}),
    inherit_project: false,
    project: null,
    work: null,
    sandbox: "native",
    network: grant.workspace?.network || "deny",
    writable_project_paths: [],
    references: grant.workspace?.references || [],
    writable_directories: grant.workspace?.writable_directories || [],
  };
  grant.tools = { loading: "deferred", schema_budget_tokens: null, local: [], mcp: [], functions: [], ...(grant.tools || {}) };
  grant.skills = [...(grant.skills || [])];
  grant.budget = { ...(grant.budget || {}) };
  return grant;
}

export function renderConnectionActions(container, { appRecord, credential, bindings, agents, heading = uiMessage("完成连接配置","Finish connection setup") }) {
  const payload = buildConnectionPayload(appRecord, credential, bindings, agents);
  const safeName = (appRecord.name || appRecord.id).replace(/[^A-Za-z0-9._\u4e00-\u9fa5-]/g, "-");
  const savedConfigPath = rememberedAppConfigPath(appRecord.id);

  container.innerHTML = `<div class="result-banner">
      <div class="result-banner-head">${icon("check")}${localizedText(heading)}</div>
      <div class="result-banner-actions">
        ${iconButton("folder", uiMessage("配置到应用（写入配置文件）","Apply to application (write configuration file)"), { className: "primary", "data-write-app-config": true })}
        ${iconButton("download", uiMessage("下载连接配置 JSON","Download connection JSON"), { "data-download-app-config": true })}
      </div>
    </div>
    <div data-write-result></div>
    <details class="developer-disclosure">
      <summary><oea-label data-ui-zh="开发者选项" data-ui-en="Developer options">开发者选项</oea-label></summary>
      <div class="space-before-small preview-card">
        <div class="field-tight field">
          <label for="oap-dev-token"><oea-label data-ui-zh="接入密钥（Authorization: Bearer）" data-ui-en="Access key (Authorization: Bearer)">接入密钥（Authorization: Bearer）</oea-label></label>
          <div class="path-picker">
            <input id="oap-dev-token" type="text" readonly autocomplete="off" spellcheck="false">
            ${iconButton("copy", uiMessage("复制接入密钥","Copy access key"), { "data-copy-token": true })}
          </div>
        </div>
        <p class="field-tight v2-muted"><code>${escape(payload.oap_url)}</code></p>
      </div>
    </details>`;

  const tokenInput = $("#oap-dev-token", container);
  tokenInput.value = credential;
  const writeResult = $("[data-write-result]", container);

  $("[data-copy-token]", container).onclick = async () => {
    try { await navigator.clipboard.writeText(tokenInput.value); notify(uiMessage("已复制","Copied")); }
    catch { tokenInput.select(); notify(uiMessage("请手动复制","Copy manually")); }
  };

  $("[data-download-app-config]", container).onclick = () => {
    downloadJson(`oea-${safeName}-connection.json`, payload);
    notify(uiMessage("已开始下载","Download started"));
  };

  $("[data-write-app-config]", container).onclick = async () => {
    try {
      const destination = await prepareBrowserSave({ filename: "oea-oap-connection.json", id: "oea-application-config" });
      if (!destination) return;
      await destination.write(new Blob([JSON.stringify(payload, null, 2) + "\n"], { type: "application/json" }));
      rememberAppConfigPath(appRecord.id, "");
      writeResult.innerHTML = `<div class="result-banner">
        <div class="result-banner-head">${icon("check")}${uiText("已写入配置","Configuration written")}</div>
        <p>${escape(destination.filename)}</p>
      </div>`;
    } catch (error) { notify(error.message, true); }
  };

  return () => { tokenInput.value = ""; };
}

export function buildCapabilityEditor(grant, { mcpServers = [], skills = [] } = {}) {
  const root = element(`<div class="capability-editor">
    <section class="capability-group">
      <div class="capability-group-head">${icon("plug")}<h3><oea-label data-ui-zh="能用哪些工具" data-ui-en="Allowed tools">能用哪些工具</oea-label></h3></div>
      <label class="field-tight permission-toggle"><input type="checkbox" data-cap="model" ${grant.model ? "checked" : ""}><span><oea-label data-ui-zh="允许调用模型" data-ui-en="Allow model calls">允许调用模型</oea-label></span></label>
      <div class="field-tight field">
        <label><oea-label data-ui-zh="本地工具" data-ui-en="Local tools">本地工具</oea-label></label>
        <div class="grant-grid" data-local-grid></div>
      </div>
      ${mcpServers.length ? '<div class="field-tight field"><label>MCP</label><div class="grant-grid" data-mcp-grid></div></div>' : ""}
      ${skills.length ? '<div class="field-tight field"><label>Skills</label><div class="grant-grid" data-skill-grid></div></div>' : ""}
    </section>

    <section class="capability-group">
      <div class="capability-group-head">${icon("book")}<h3><oea-label data-ui-zh="能读哪些资料" data-ui-en="Readable files">能读哪些资料</oea-label></h3></div>
      <div data-ref-folders></div>
      <label class="field-tight permission-toggle"><input type="checkbox" data-cap="agent_md" ${grant.agent_md ? "checked" : ""}><span><oea-label data-ui-zh="允许读取 AGENT.md" data-ui-en="Allow reading AGENT.md">允许读取 AGENT.md</oea-label></span></label>
    </section>

    <section class="capability-group">
      <div class="capability-group-head">${icon("folder")}<h3><oea-label data-ui-zh="能写哪些文件夹" data-ui-en="Writable folders">能写哪些文件夹</oea-label></h3></div>
      <div data-write-folders></div>
    </section>

    <section class="capability-group">
      <div class="capability-group-head">${icon("globe")}<h3><oea-label data-ui-zh="能否联网" data-ui-en="Network access">能否联网</oea-label></h3></div>
      <div class="field-tight segmented-pills" role="radiogroup" ${uiAttr("aria-label","网络权限","Network permissions")}>
        <button type="button" class="segmented-pill ${grant.workspace.network !== "allow" ? "active" : ""}" data-network="deny" ${uiAttr("title","禁止联网","Block network access")} ${uiAttr("aria-label","禁止联网","Block network access")}>${icon("shield")}<span><oea-label data-ui-zh="禁止联网" data-ui-en="Block network access">禁止联网</oea-label></span></button>
        <button type="button" class="segmented-pill ${grant.workspace.network === "allow" ? "active" : ""}" data-network="allow" ${uiAttr("title","允许联网","Allow network access")} ${uiAttr("aria-label","允许联网","Allow network access")}>${icon("globe")}<span><oea-label data-ui-zh="允许联网" data-ui-en="Allow network access">允许联网</oea-label></span></button>
      </div>
    </section>

    <details class="advanced-panel">
      <summary><oea-label data-ui-zh="费用预算与高级限制" data-ui-en="Budget and advanced limits">费用预算与高级限制</oea-label></summary>
      <div class="compact-form-grid">
        <label class="field"><oea-label data-ui-zh="单次费用上限" data-ui-en="Cost limit per request">单次费用上限</oea-label><input type="number" step="any" min="0" data-budget="max_cost" value="${grant.budget?.max_cost ?? ""}"></label>
        <label class="field"><oea-label data-ui-zh="币种" data-ui-en="Currency">币种</oea-label><input type="text" maxlength="3" data-budget="currency" value="${escape(grant.budget?.currency || "USD")}"></label>
        <label class="field"><oea-label data-ui-zh="输入 token 上限" data-ui-en="Input token limit">输入 token 上限</oea-label><input type="number" min="1" data-budget="max_uncached_input_tokens" value="${grant.budget?.max_uncached_input_tokens ?? ""}"></label>
        <label class="field"><oea-label data-ui-zh="输出 token 上限" data-ui-en="Output token limit">输出 token 上限</oea-label><input type="number" min="1" data-budget="max_output_tokens" value="${grant.budget?.max_output_tokens ?? ""}"></label>
        <label class="field"><oea-label data-ui-zh="最长时间（秒）" data-ui-en="Time limit (seconds)">最长时间（秒）</oea-label><input type="number" min="1" data-budget="max_elapsed_seconds" value="${grant.budget?.max_elapsed_seconds ?? ""}"></label>
      </div>
      <label class="permission-toggle"><input type="checkbox" data-cap="trusted_extensions" ${grant.trusted_extensions ? "checked" : ""}><span><oea-label data-ui-zh="允许受信任扩展" data-ui-en="Allow trusted extensions">允许受信任扩展</oea-label></span></label>
    </details>
  </div>`);

  renderCheckGrid(
    $("[data-local-grid]", root),
    LOCAL_TOOLS.map(([id, name, englishName]) => ({ id, name, englishName })),
    grant.tools.local || [],
    (id, on) => { grant.tools.local = toggleItem(grant.tools.local || [], id, on); },
  );

  if (mcpServers.length) {
    renderCheckGrid(
      $("[data-mcp-grid]", root),
      mcpServers.map(item => ({ id: item.definition.id, name: item.definition.name || item.definition.id })),
      (grant.tools.mcp || []).map(item => item.server_id),
      (id, on) => {
        const existing = grant.tools.mcp || [];
        grant.tools.mcp = on
          ? (existing.some(m => m.server_id === id) ? existing : [...existing, { server_id: id, tools: null }])
          : existing.filter(m => m.server_id !== id);
      },
    );
  }

  if (skills.length) {
    renderCheckGrid(
      $("[data-skill-grid]", root),
      skills.map(item => ({ id: item.definition.id, name: item.definition.name || item.definition.id })),
      grant.skills || [],
      (id, on) => { grant.skills = toggleItem(grant.skills || [], id, on); },
    );
  }

  $("[data-ref-folders]", root).append(createFolderListEditor({
    items: grant.workspace.references || [],
    category: "app_ref_dir",
    title: languageLabel("选择只读资料文件夹","Choose read-only folder"),
    emptyText: uiMessage("暂未添加","None added yet"),
    addLabel: uiMessage("选择资料文件夹","Choose reference folder"),
    onChange: values => { grant.workspace.references = values; },
  }).element);

  $("[data-write-folders]", root).append(createFolderListEditor({
    items: grant.workspace.writable_directories || [],
    category: "app_write_dir",
    title: languageLabel("选择可写文件夹","Choose writable folder"),
    emptyText: uiMessage("仅独立隔离区","Isolated workspace only"),
    addLabel: uiMessage("选择可写文件夹","Choose writable folder"),
    onChange: values => { grant.workspace.writable_directories = values; },
  }).element);

  root.addEventListener("change", event => {
    const t = event.target;
    if (t.dataset.cap) grant[t.dataset.cap] = t.checked;
  });

  root.addEventListener("input", event => {
    const t = event.target;
    if (!t.dataset.budget) return;
    const key = t.dataset.budget;
    if (key === "currency") grant.budget.currency = (t.value || "USD").toUpperCase();
    else grant.budget[key] = t.value.trim() === "" ? null : Number(t.value);
  });

  for (const btn of root.querySelectorAll("[data-network]")) {
    btn.onclick = () => {
      grant.workspace.network = btn.dataset.network;
      for (const other of root.querySelectorAll("[data-network]")) other.classList.toggle("active", other === btn);
    };
  }

  return root;
}

export async function openApplicationWizard(app, { ensureSchema, onCreated }) {
  const schemaInfo = await ensureSchema().catch(() => ({ root: null, grant: null }));
  const availableAgents = (app.state.agents || []).map(row => row.definition);
  const chosenAgents = new Set(availableAgents.length === 1 ? [availableAgents[0].id] : []);
  const grant = defaultGrant(schemaInfo.grant, schemaInfo.root);
  let step = 1, appKind = "adapted", appName = "", createdResult = null, createdBindings = [], cleanupToken = null;

  const content = element(`<div>
    <div class="wizard-steps" data-wizard-steps></div>
    <div data-wizard-body></div>
    <footer class="dialog-footer" data-wizard-footer></footer>
  </div>`);
  const close = modal(uiMessage("接入应用","Connect application"), content, { size: "wide" });
  close.onclose = () => { cleanupToken?.(); };

  const stepsBar = $("[data-wizard-steps]", content);
  const body = $("[data-wizard-body]", content);
  const footer = $("[data-wizard-footer]", content);

  const stepLabels = [uiText("1. 应用名称","1. Application name"), uiText("2. 选择 Agent","2. Select agents"), uiText("3. 可用能力","3. Capabilities"), uiText("4. 连接配置","4. Connection settings")];

  function renderStep() {
    stepsBar.innerHTML = stepLabels.map((text, idx) => `<div class="wizard-step ${idx + 1 === step ? "active" : idx + 1 < step ? "done" : ""}">${text}</div>`).join("");
    body.replaceChildren();
    footer.replaceChildren();

    if (step === 1) {
      body.innerHTML = `<div class="space-after-choice client-choice-grid">
          <button type="button" class="client-choice-card ${appKind === "adapted" ? "active" : ""}" data-kind="adapted"><strong><oea-label data-ui-zh="已适配 OEA 的软件" data-ui-en="OEA-compatible software">已适配 OEA 的软件</oea-label></strong></button>
          <button type="button" class="client-choice-card ${appKind === "custom" ? "active" : ""}" data-kind="custom"><strong><oea-label data-ui-zh="自定义 OAP 软件" data-ui-en="Custom OAP application">自定义 OAP 软件</oea-label></strong></button>
        </div>
        <label class="field"><oea-label data-ui-zh="应用名称" data-ui-en="Application name">应用名称</oea-label><input id="wizard-app-name" required maxlength="80" ${uiAttr("placeholder","应用名称","Application name")} value="${escape(appName)}" autocomplete="off"></label>`;
      for (const card of body.querySelectorAll("[data-kind]")) card.onclick = () => { appKind = card.dataset.kind; renderStep(); };
      const input = $("#wizard-app-name", body);
      input.oninput = () => { appName = input.value; };
      footer.innerHTML = iconButton("arrow", uiMessage("下一步：选择 Agent","Next: Select agents"), { className: "primary", "data-next": true });
      $("[data-next]", footer).onclick = () => {
        if (!appName.trim()) { notify(uiMessage("请先填写应用名称","Enter an application name first"), true); input.focus(); return; }
        step = 2; renderStep(); reveal(body, { direction: 1, distance: 14, duration: 220 });
      };
    } else if (step === 2) {
      body.innerHTML = availableAgents.length
        ? `<div class="catalog-pick-list">${availableAgents.map(agent => `<label class="catalog-pick-item ${chosenAgents.has(agent.id) ? "selected" : ""}">
          <input type="checkbox" data-pick-agent="${escape(agent.id)}" ${chosenAgents.has(agent.id) ? "checked" : ""}>
          <div><strong>${escape(agent.name)}</strong></div>
        </label>`).join("")}</div>`
        : '<p class="quiet-state"><oea-label data-ui-zh="当前项目暂无 Agent" data-ui-en="No agents in this project">当前项目暂无 Agent</oea-label></p>';
      for (const box of body.querySelectorAll("[data-pick-agent]")) {
        box.onchange = () => {
          box.checked ? chosenAgents.add(box.dataset.pickAgent) : chosenAgents.delete(box.dataset.pickAgent);
          box.closest(".catalog-pick-item").classList.toggle("selected", box.checked);
        };
      }
      footer.innerHTML = `${iconButton("reply", uiMessage("上一步","Back"), { "data-prev": true })}${iconButton("arrow", chosenAgents.size ? uiMessage("下一步：配置可用能力","Next: Configure capabilities") : uiMessage("下一步：生成连接配置","Next: Generate connection settings"), { className: "primary", "data-next": true })}`;
      $("[data-prev]", footer).onclick = () => { step = 1; renderStep(); reveal(body, { direction: -1, distance: 14, duration: 220 }); };
      $("[data-next]", footer).onclick = async () => {
        if (chosenAgents.size) { step = 3; renderStep(); reveal(body, { direction: 1, distance: 14, duration: 220 }); }
        else { await finalizeCreation(); reveal(body, { direction: 1, distance: 14, duration: 220 }); }
      };
    } else if (step === 3) {
      body.append(buildCapabilityEditor(grant, { mcpServers: app.state.mcp || [], skills: app.state.skills || [] }));
      footer.innerHTML = `${iconButton("reply", uiMessage("上一步","Back"), { "data-prev": true })}${iconButton("check", uiMessage("创建并生成连接配置","Create application and generate configuration"), { className: "primary", "data-create": true })}`;
      $("[data-prev]", footer).onclick = () => { step = 2; renderStep(); reveal(body, { direction: -1, distance: 14, duration: 220 }); };
      $("[data-create]", footer).onclick = async () => { await finalizeCreation(); reveal(body, { direction: 1, distance: 14, duration: 220 }); };
    } else {
      cleanupToken = renderConnectionActions(body, {
        appRecord: createdResult.application,
        credential: createdResult.credential,
        bindings: createdBindings,
        agents: app.state.agents || [],
        heading: uiMessage("连接配置已就绪","Connection settings ready"),
      });
      footer.innerHTML = iconButton("check", uiMessage("完成","Done"), { className: "primary", "data-finish": true });
      $("[data-finish]", footer).onclick = () => close();
    }
  }

  async function finalizeCreation() {
    const btn = $("[data-create],[data-next]", footer);
    if (btn) btn.disabled = true;
    try {
      if (!createdResult) createdResult = await app.rpc("applications.create", { name: appName.trim() });
      else {
        // Reconcile an uncertain bind before retrying creation with the same identity.
        createdBindings = [];
        let cursor = 0;
        do {
          const page = await app.rpc("applications.bindings", { app_id: createdResult.application.id, cursor, limit: 100 });
          createdBindings.push(...page.items);
          cursor = page.cursor;
        } while (cursor != null);
      }
      for (const agentId of chosenAgents) {
        if (createdBindings.some(binding => binding.agent_id === agentId && binding.project_id === app.state.project.id)) continue;
        const bound = await app.rpc("applications.bind", {
          binding: { app_id: createdResult.application.id, project_id: app.state.project.id, agent_id: agentId, enabled: true, grant },
        });
        createdBindings.push(bound);
      }
      await onCreated(createdResult.application);
      step = 4;
      renderStep();
    } catch (error) {
      notify(error.message, true);
      if (btn) btn.disabled = false;
    }
  }

  renderStep();
}
