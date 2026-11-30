/* Application management view: organize around which Agents each software can use. */
import { $, escape, icon, iconButton, element, modal, notify, date, confirmRemoval } from "./ui.mjs";
import { uiCall } from "./file-picker.mjs";
import { reveal } from "./motion.mjs";
import {
  buildCapabilityEditor,
  buildConnectionPayload,
  defaultGrant,
  openApplicationWizard,
  rememberedAppConfigPath,
  renderConnectionActions,
} from "./application-wizard.mjs";

export async function manageApplications(app, root) {
  let selected = null, applications = [], cursor = null, bindings = [], bindingCursor = null;
  const statusMap = new Map();
  let grantSchemaCache = null;
  let listRequest = 0, bindingRequest = 0;

  const active = () => root.isConnected && app.state.page === "applications";
  const perform = async action => { try { await action(); } catch (error) { notify(error.message, true); } };

  async function ensureSchema() {
    if (!grantSchemaCache) {
      const guide = await app.rpc("host.guide", { area: "applications", action: "bind" });
      grantSchemaCache = { root: guide.parameters_schema, grant: guide.parameters_schema.$defs.ApplicationGrant };
    }
    return grantSchemaCache;
  }

  function create() {
    return openApplicationWizard(app, { ensureSchema,
      onCreated: async created => { selected = created; await load(); } });
  }

  async function loadStatus(appId, { loud = false } = {}) {
    try {
      const info = await uiCall(`/api/ui/applications/${encodeURIComponent(appId)}/status`, { method: "GET" });
      statusMap.set(appId, info);
      return info;
    } catch (error) {
      if (loud) notify(error.message, true);
      return null;
    }
  }

  const load = async (more = false) => {
    const request = ++listRequest;
    const page = await app.rpc("applications.list", { cursor: more ? cursor : 0, limit: 25 });
    if (!active() || request !== listRequest) return;
    applications = more ? [...applications, ...page.items] : page.items;
    cursor = page.cursor;
    selected = applications.find(item => item.id === selected?.id) || applications[0] || null;
    if (selected) await Promise.all([loadBindings(), loadStatus(selected.id)]);
    else { bindings = []; bindingCursor = null; }
    draw();
  };

  const loadBindings = async (more = false) => {
    if (!selected) return;
    const appId = selected.id, request = ++bindingRequest;
    const page = await app.rpc("applications.bindings", { app_id: appId, cursor: more ? bindingCursor : 0, limit: 25 });
    if (!active() || selected?.id !== appId || request !== bindingRequest) return;
    bindings = more ? [...bindings, ...page.items] : page.items;
    bindingCursor = page.cursor;
  };

  function statusChip(item) {
    const live = statusMap.get(item.id);
    if (live) {
      const cls = live.status === "verified" ? "ok" : live.status === "pending_grant" || live.status === "pending_connection" ? "warn" : "";
      return `<span class="meta-chip ${cls}">${escape(live.label)}</span>`;
    }
    if (item.removed) return '<span class="meta-chip">已删除</span>';
    if (!item.enabled) return '<span class="meta-chip">已停用</span>';
    return '<span class="meta-chip warn">待验证</span>';
  }

  function draw() {
    if (!active()) return;
    root.className = "applications-page";
    if (!applications.length) {
      root.innerHTML = `<section class="library"><header class="library-header"><h1>应用接入</h1></header>
        <div class="library-empty application-empty"><span class="library-glyph pigment-ocean">${icon("plug")}</span>
          <h2>暂无应用</h2><button class="btn primary" data-new>${icon("plus")}接入应用</button></div></section>`;
      $("[data-new]", root).onclick = create;
      return;
    }
    const live = selected ? statusMap.get(selected.id) : null;
    const savedConfigPath = selected ? rememberedAppConfigPath(selected.id) : "";

    root.innerHTML = `<div class="page-heading">
        <div><h1>应用接入</h1></div>
        <div class="v2-actions">${iconButton("plus", "接入应用", { className: "primary", "data-new": true })}</div>
      </div>
      <div class="application-layout">
        <aside class="application-list">
          ${applications.map(item => `<button class="application-item ${selected?.id === item.id ? "active" : ""}" data-select="${escape(item.id)}">
            <strong>${escape(item.name)}</strong>
            ${statusChip(item)}
          </button>`).join("") || '<p class="quiet-state">暂无应用</p>'}
          ${cursor != null ? '<button class="text-link" data-more>加载更多</button>' : ""}
        </aside>
        <section class="application-detail">
          ${selected ? `<div class="v2-panel">
            <div class="section-heading">
              <div>
                <div class="application-identity-row">
                  <h2>${escape(selected.name)}</h2>
                  ${statusChip(selected)}
                </div>
              </div>
              <div class="v2-actions">
                ${iconButton("shield", "验证接入", { "data-verify": true, disabled: selected.removed })}
                ${iconButton("key", "更换接入密钥", { "data-rotate": true, disabled: selected.removed })}
                ${iconButton("power", selected.enabled ? "停用应用" : "启用应用", { "data-toggle": true, disabled: selected.removed })}
                ${iconButton("trash", "删除应用", { className: "danger-text", "data-remove": true, disabled: selected.removed })}
              </div>
            </div>
            ${live?.issues?.length ? `<div class="integration-error">${live.issues.map(escape).join("；")}</div>` : ""}
            <dl class="v2-kv">
              <dt>应用 ID</dt><dd><code>${escape(selected.id)}</code></dd>
              <dt>接入地址</dt><dd><code>${escape(live?.oap_url || "/api/oap/v1")}</code></dd>
              ${live?.last_connected_at ? `<dt>最近连接</dt><dd>${escape(date(live.last_connected_at))}</dd>` : ""}
              ${savedConfigPath ? `<dt>配置文件</dt><dd><code>${escape(savedConfigPath)}</code></dd>` : ""}
            </dl>
          </div>
          <div class="section-heading">
            <h2>可使用的 Agent</h2>
            ${iconButton("plus", "选择可使用的 Agent", { className: "primary", "data-bind": true, disabled: selected.removed })}
          </div>
          <div class="application-bindings">${bindings.map(item => {
            const agentName = app.state.agents.find(row => row.definition.id === item.agent_id)?.definition.name || item.agent_id;
            const localCount = item.grant.tools?.local?.length || 0;
            const mcpCount = item.grant.tools?.mcp?.length || 0;
            const skillCount = item.grant.skills?.length || 0;
            const refCount = item.grant.workspace?.references?.length || 0;
            const writeCount = item.grant.workspace?.writable_directories?.length || 0;
            const allowNet = item.grant.workspace?.network === "allow";
            return `<article class="v2-panel">
              <div class="space-after-none section-heading">
                <div><h3>${escape(agentName)}</h3></div>
                ${iconButton("sliders", "调整可用能力", { "data-edit": item.id, disabled: selected.removed })}
              </div>
              <div class="app-capability-summary">
                <div>${icon("plug")}<span>${item.grant.model ? "模型" : "无模型"} · ${localCount} 工具 · ${mcpCount} MCP · ${skillCount} 技能</span></div>
                <div>${icon("book")}<span>${refCount} 只读目录${item.grant.agent_md ? " + AGENT.md" : ""}</span></div>
                <div>${icon("folder")}<span>${writeCount} 可写目录</span></div>
                <div>${icon("globe")}<span>${allowNet ? "允许联网" : "禁止联网"}</span></div>
              </div>
            </article>`;
          }).join("") || '<p class="quiet-state">尚未开放 Agent</p>'}</div>
          ${bindingCursor != null ? '<button class="text-link" data-more-bindings>加载更多</button>' : ""}` : ""}
        </section>
      </div>`;

    $("[data-new]", root).onclick = create;
    root.querySelectorAll("[data-select]").forEach(button => button.onclick = () => perform(async () => {
      selected = applications.find(item => item.id === button.dataset.select);
      bindings = []; bindingCursor = null; draw();
      await Promise.all([loadBindings(), loadStatus(selected.id)]);
      draw();
      reveal($(".application-detail", root), { distance: 8, duration: 220 });
    }));
    if (cursor != null) $("[data-more]", root).onclick = () => perform(() => load(true));
    if (!selected) return;

    $("[data-verify]", root).onclick = () => perform(async () => {
      const info = await loadStatus(selected.id, { loud: true });
      draw();
      if (!info) return;
      if (info.status === "verified") notify(`已验证接入（${info.enabled_bindings} 个 Agent）`);
      else if (info.status === "pending_grant") notify("待授权：请先选择 Agent", true);
      else if (info.status === "pending_connection") notify("待应用连接");
      else notify(info.label, true);
    });
    $("[data-toggle]", root).onclick = () => perform(async () => {
      await app.rpc("applications.set_enabled", { app_id: selected.id, enabled: !selected.enabled, expected_revision: selected.revision });
      await load();
    });
    $("[data-remove]", root).onclick = () => {
      const target = selected;
      confirmRemoval("删除应用", `删除 ${target.name}`, async () => {
        await app.rpc("applications.remove", { app_id: target.id, expected_revision: target.revision });
        await load();
        notify("应用已删除");
      });
    };
    $("[data-rotate]", root).onclick = () => rotateKey(selected);
    $("[data-bind]", root).onclick = () => editBinding(null);
    root.querySelectorAll("[data-edit]").forEach(button => button.onclick = () => editBinding(bindings.find(item => item.id === button.dataset.edit)));
    if (bindingCursor != null) $("[data-more-bindings]", root).onclick = () => perform(async () => { await loadBindings(true); draw(); });
  }

  function rotateKey(item) {
    const savedConfigPath = rememberedAppConfigPath(item.id);
    const content = element(`<div>
      ${savedConfigPath ? `<label class="permission-toggle"><input type="checkbox" id="sync-app-config" checked><span>同步更新 <code>${escape(savedConfigPath)}</code></span></label>` : ""}
      <footer class="dialog-footer">${iconButton("key", "确认更换接入密钥", { className: "primary", "data-confirm-rotate": true })}</footer>
    </div>`);
    let cleanup = null;
    const close = modal(`更换接入密钥 · ${item.name}`, content, { size: "medium" });
    close.onclose = () => { cleanup?.(); };

    $("[data-confirm-rotate]", content).onclick = () => perform(async () => {
      const btn = $("[data-confirm-rotate]", content);
      const syncChecked = $("#sync-app-config", content)?.checked;
      btn.disabled = true;
      try {
        const value = await app.rpc("applications.rotate_credential", { app_id: item.id, expected_revision: item.revision });
        await load();
        let heading = "已生成新接入密钥";
        if (syncChecked && savedConfigPath) {
          const payload = buildConnectionPayload(value.application, value.credential, bindings, app.state.agents || []);
          try {
            await uiCall("/api/ui/applications/write-config", { body: { target_path: savedConfigPath, config: payload } });
            heading = "已更换密钥并同步配置";
          } catch (error) { notify(error.message, true); }
        }
        content.innerHTML = `<div data-next-conn></div><footer class="dialog-footer">${iconButton("check", "完成", { className: "primary", "data-close-rotate": true })}</footer>`;
        cleanup = renderConnectionActions($("[data-next-conn]", content), {
          appRecord: value.application,
          credential: value.credential,
          bindings,
          agents: app.state.agents || [],
          heading,
        });
        $("[data-close-rotate]", content).onclick = () => close();
      } finally { btn.disabled = false; }
    });
  }

  async function editBinding(saved) {
    const item = selected;
    const schemaInfo = await ensureSchema().catch(() => ({ root: null, grant: null }));
    const grant = saved ? structuredClone(saved.grant) : defaultGrant(schemaInfo.grant, schemaInfo.root);
    const definition = saved
      ? { app_id: item.id, project_id: saved.project_id, agent_id: saved.agent_id, enabled: !!saved.enabled, grant }
      : { app_id: item.id, project_id: app.state.project.id, agent_id: app.state.agents[0]?.definition.id || "", enabled: true, grant };
    const options = app.state.agents.map(row => row.definition);
    if (saved && !options.some(agent => agent.id === saved.agent_id)) options.push({ id: saved.agent_id, name: saved.agent_id });

    const content = element(`<form>
      <div class="space-after-medium compact-form-grid">
        <label class="field">可使用的 Agent<select id="binding-agent" ${saved ? "disabled" : ""}>${options.map(agent => `<option value="${escape(agent.id)}" ${agent.id === definition.agent_id ? "selected" : ""}>${escape(agent.name)}</option>`).join("")}</select></label>
        <div class="field"><label>状态</label><label class="space-before-note permission-toggle"><input type="checkbox" id="binding-enabled" ${definition.enabled ? "checked" : ""}><span>启用</span></label></div>
      </div>
      <div data-grant></div>
      <footer class="dialog-footer">${iconButton("check", "保存可用能力", { type: "submit", className: "primary" })}</footer>
    </form>`);
    $("[data-grant]", content).append(buildCapabilityEditor(definition.grant, { mcpServers: app.state.mcp || [], skills: app.state.skills || [] }));
    const close = modal(saved ? "调整可用能力" : "选择可使用的 Agent", content, { size: "wide" });
    content.onsubmit = event => {
      event.preventDefault();
      perform(async () => {
        definition.agent_id = $("#binding-agent", content).value;
        definition.enabled = $("#binding-enabled", content).checked;
        if (!definition.agent_id) throw new Error("请先在项目中创建一个 Agent");
        const button = $('button[type="submit"]', content);
        button.disabled = true;
        try {
          await app.rpc("applications.bind", { binding: definition, ...(saved ? { binding_id: saved.id, expected_revision: saved.revision } : {}) });
          await close();
          await Promise.all([loadBindings(), loadStatus(selected.id)]);
          draw();
          notify("已保存");
        } finally { button.disabled = false; }
      });
    };
  }

  await load();
}
