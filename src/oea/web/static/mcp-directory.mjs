import { createLaunchEditor } from "./launch.mjs";
import { content, schemaView, valueEditor, readEditor } from "./presentation.mjs";

export function createMCPDirectory({ state, escape, icon, badge, markdown, rpc, toast, render, loadBootstrap, showCredential, showClientInstallCommands, showImport, showLocalConfig, showRemove, showToolTrial, pickFile = null, pickFolder = null, time }) {
  const projectId = () => state.project?.id || null;
  const call = (name, params = {}) => rpc("mcp." + name, params);
  const json = value => JSON.stringify(value, null, 2);
  const server = id => state.mcpServers.find(value => value.id === id);
  const launch = createLaunchEditor({
    scope: "mcp",
    getDraft: () => state.mcpDraft,
    read: d => d.command ? [d.command, ...d.args] : [],
    write: (d, argv) => { d.command = argv[0]; d.args = argv.slice(1); state.mcpDirty = true; },
    escape,
    icon,
    render,
    defaultMode: "program",
    purpose: "",
    pick: pickFile ? (kind, current) => pickFile(kind, current) : null,
    markDirty: () => { state.mcpDirty = true; },
  });
  const view = row => ({
    ...row.definition,
    name: row.definition.name || row.definition.id,
    command: row.definition.command?.[0] || "",
    args: row.definition.command?.slice(1) || [],
    status: ({ connected: "CONNECTED", connecting: "CONNECTING", disconnected: "DISCONNECTED" })[row.connection_state] || "DISCONNECTED",
    revision: row.revision,
    tool_count: row.tool_count,
    active_calls: row.active_calls || 0,
    bound_agents: row.bound_agents || [],
    session_scope: row.definition.session_scope,
    allowed_tools: row.definition.allowed_tools,
    expose_to_controller: row.definition.expose_to_controller,
    env_keys: Object.keys(row.definition.environment_refs || {}),
    header_keys: Object.keys(row.definition.header_refs || {}),
    definition: row.definition,
  });
  const draftFor = value => ({ ...value, env_text: "", headers_text: "", allowed_text: (value.allowed_tools || []).join("\n") });
  const defaultMcp = () => draftFor({ id: "", name: "", description: "", transport: "stdio", command: "", args: [], cwd: "", url: "", enabled: true, expose_to_controller: true, session_scope: "consumer", allowed_tools: null, timeout_seconds: 120, environment: {}, environment_refs: {}, header_refs: {}, revision: 0 });
  const tabs = (items, current, action) =>
    `<nav class="profile-tabs" aria-label="配置分页">${items.map(([key, title, symbol]) => `<button type="button" class="profile-tab ${current === key ? "active" : ""}" data-action="${action}" data-tab="${key}" data-focus="${action}-${key}" aria-current="${current === key ? "page" : "false"}">${icon(symbol)}${title}</button>`).join("")}</nav>`;
  const input = (label, name, value, { type = "text", full = false, hint = "", placeholder = "", readonly = false } = {}) =>
    `<label class="field ${full ? "full" : ""}">${label}<input data-mcp="${name}" data-focus="mcp-${name}" type="${type}" value="${escape(value ?? "")}" placeholder="${escape(placeholder)}" ${readonly ? "readonly" : ""} ${["id", "name"].includes(name) ? "required" : ""}>${hint ? `<span class="hint-icon" role="img" title="${escape(hint)}" aria-label="${escape(hint)}">${icon("info")}</span>` : ""}</label>`;
  const textarea = (label, name, value, hint = "", extra = "") =>
    `<label class="field full">${label}<textarea class="code-editor ${extra}" data-mcp="${name}" data-focus="mcp-${name}" spellcheck="false">${escape(value || "")}</textarea>${hint ? `<span class="hint-icon" role="img" title="${escape(hint)}" aria-label="${escape(hint)}">${icon("info")}</span>` : ""}</label>`;

  function mcpCards() {
    const query = state.mcpQuery.trim().toLocaleLowerCase();
    const items = state.mcpServers.filter(s => `${s.name} ${s.id} ${s.description}`.toLocaleLowerCase().includes(query));
    return items.length ? `<div class="library-grid mcp-grid">${items.map(s => `<article class="library-row">
      <button class="library-entry mcp-name" data-action="mcp-select" data-id="${escape(s.id)}">
        <span class="library-glyph pigment-ocean">${icon(s.transport === "stdio" ? "terminal" : "external")}</span>
        <span class="library-entry-text"><strong>${escape(s.name)}</strong>${s.tool_count != null ? `<span class="row-subtext">${s.tool_count} 个可用工具</span>` : ""}</span></button>
      <span class="library-indicator ${s.status === "CONNECTED" ? "is-ready" : ""}" role="img" title="${s.status === "CONNECTED" ? "已连接" : "未连接"}" aria-label="${s.status === "CONNECTED" ? "已连接" : "未连接"}"></span>
      <details class="entry-menu"><summary aria-label="${escape(s.name)} · 更多操作">${icon("more")}</summary><div class="entry-menu-list mcp-card-actions">
        <button data-action="mcp-select" data-id="${escape(s.id)}" title="管理服务">${icon("settings")}管理服务</button>
        <button data-action="mcp-connect" data-id="${escape(s.id)}" ${!s.enabled || state.mcpPending === s.id ? "disabled" : ""}>${icon("refresh")}检查连接</button>
        <button class="danger-text" data-action="mcp-remove" data-id="${escape(s.id)}" title="删除 ${escape(s.name)}" aria-label="删除 ${escape(s.name)}">${icon("trash")}删除</button></div></details></article>`).join("")}</div>`
      : `<div class="library-empty">${icon("plug")}<h2>${query ? "没有匹配的 MCP 工具" : "暂无 MCP 工具"}</h2></div>`;
  }

  function mcpPage() {
    if (state.mcpDraft) return mcpEditor();
    return `<section class="integration-directory"><header class="directory-bar"><h2>MCP 工具</h2><div class="library-tools">
      <label class="library-search">${icon("search")}<input type="search" id="mcp-search" data-focus="mcp-search" aria-label="搜索 MCP 服务" placeholder="搜索工具" value="${escape(state.mcpQuery)}"></label>
      <button type="button" class="icon-btn" data-action="mcp-import" title="从其他客户端导入工具" aria-label="从其他客户端导入工具">${icon("upload")}</button>
      <button type="button" class="icon-btn" data-action="mcp-local-config" title="从本地配置添加工具" aria-label="从本地配置添加工具">${icon("folder")}</button>
      <button type="button" class="icon-btn" data-action="mcp-install-integration" title="安装客户端插件" aria-label="安装客户端插件">${icon("link")}</button>
      <button type="button" class="icon-btn primary" data-action="mcp-new" title="手动添加工具" aria-label="手动添加工具">${icon("plus")}</button>
      </div></header>
      <div id="mcp-cards">${mcpCards()}</div>${state.mcpCursor != null ? '<button class="text-link" data-action="mcp-load-more">加载更多</button>' : ""}</section>`;
  }

  function mcpEditor() {
    const d = state.mcpDraft, saved = state.mcpDetail;
    const contentHtml = state.mcpTab === "tools" ? mcpTools() : state.mcpTab === "calls" ? mcpHistory() : mcpConnectionForm(d, saved);
    return `<section class="panel-page mcp-page"><button class="text-link back-link" data-action="mcp-home">← 返回工具目录</button><div class="page-heading"><div><h1>${escape(state.mcpId ? d.name : "添加 MCP 工具")}</h1><p>${state.mcpId ? `${escape(d.id)} · ${d.transport === "stdio" ? "本地进程" : "HTTP 服务"}` : ""}</p></div>${state.mcpId ? `<div class="heading-actions">${badge(saved?.status || "DISCONNECTED")}<button type="button" class="icon-btn" data-action="mcp-connect" data-id="${escape(state.mcpId)}" title="${state.mcpPending ? "正在检查连接…" : "检查连接"}" aria-label="${state.mcpPending ? "正在检查连接…" : "检查连接"}" ${!d.enabled || state.mcpPending ? "disabled" : ""}>${icon("refresh")}</button></div>` : ""}</div>${tabs(
      [
        ["connection", "连接配置", "settings"],
        ["tools", `可用工具 ${saved?.tool_count || 0}`, "plug"],
        ["calls", "调用记录", "activity"],
      ],
      state.mcpTab,
      "mcp-tab",
    )}${saved?.last_error ? `<div class="integration-error">${escape(saved.last_error.safe_message)}<small>${escape(saved.last_error.code)}</small></div>` : ""}${contentHtml}</section>`;
  }

  function mcpConnectionForm(d, saved) {
    const cwdField = `<div class="field full"><label>工作目录（可选）</label><div class="path-picker"><input data-mcp="cwd" data-focus="mcp-cwd" type="text" value="${escape(d.cwd ?? "")}" placeholder="点击右侧图标选择文件夹，或粘贴路径">${pickFolder ? `<button type="button" class="icon-btn" data-action="mcp-pick-cwd" title="选择工作目录" aria-label="选择工作目录">${icon("folder")}</button>` : ""}</div></div>`;
    return `<form id="mcp-form" class="integration-form">
      <section class="form-section">
        <h3>基本信息与连接方式</h3>
        <div class="form-grid">
          ${input("显示名称", "name", d.name, { placeholder: "例如：文档工具" })}
          ${input("服务 ID", "id", d.id, { placeholder: "小写字母、数字和连字符", readonly: !!state.mcpId })}
          ${input("服务描述", "description", d.description, { full: true, placeholder: "这个工具提供什么能力？" })}
          <label class="field">连接方式<select data-mcp="transport" data-focus="mcp-transport"><option value="stdio" ${d.transport === "stdio" ? "selected" : ""}>STDIO · 本地服务</option><option value="streamable_http" ${d.transport === "streamable_http" ? "selected" : ""}>Streamable HTTP</option></select></label>
          <label class="field">会话共享方式<select data-mcp="session_scope" data-focus="mcp-session_scope"><option value="consumer" ${d.session_scope === "consumer" ? "selected" : ""}>按调用方隔离（推荐）</option><option value="shared" ${d.session_scope === "shared" ? "selected" : ""}>共享同一个会话</option></select></label>
        </div>
      </section>
      <section class="form-section">
        <h3>${d.transport === "stdio" ? "运行目录与认证" : "连接地址与认证"}</h3>
        <div class="form-grid">
          ${d.transport === "stdio"
            ? `${cwdField}<div class="field full"><span>环境变量（可选）</span><small>${saved?.env_keys?.length ? "已保存：" + escape(saved.env_keys.join("、")) + "。" : ""}留空保留当前认证</small>${valueEditor(JSON.parse(d.env_text || "{}"), "mcp-env", { type: "object", additionalProperties: { type: "string", writeOnly: true } })}</div>`
            : `${input("MCP 服务 URL", "url", d.url, { full: true, type: "url", placeholder: "https://your-service/mcp" })}<div class="field full"><span>认证及请求头（可选）</span><small>${saved?.header_keys?.length ? "已保存：" + escape(saved.header_keys.join("、")) + "。" : ""}留空保留当前认证</small>${valueEditor(JSON.parse(d.headers_text || "{}"), "mcp-headers", { type: "object", additionalProperties: { type: "string", writeOnly: true } })}</div>`}
        </div>
      </section>
      ${d.transport === "stdio" ? launch.panel(d) : ""}
      <details class="form-section form-advanced">
        <summary>访问与运行高级设置</summary>
        <div class="form-grid">
          ${input("工具调用超时（秒）", "timeout_seconds", d.timeout_seconds, { type: "number" })}
          ${textarea("工具允许列表（可选）", "allowed_text", d.allowed_text, "每行一个原始工具名称；留空表示允许服务发现的全部工具。Agent 还可以选择更小的工具范围。")}
        </div>
        <label class="toggle-row"><span>启用服务</span><input type="checkbox" data-mcp="enabled" ${d.enabled ? "checked" : ""}></label>
        <label class="toggle-row"><span>允许外部控制端调用</span><input type="checkbox" data-mcp="expose_to_controller" ${d.expose_to_controller ? "checked" : ""}></label>
      </details>
      <footer class="settings-footer">
        <div class="inline-actions">${state.mcpId ? `<button type="button" class="icon-btn" data-action="mcp-disconnect" data-id="${escape(state.mcpId)}" title="断开连接" aria-label="断开连接">${icon("unlink")}</button><button type="button" class="icon-btn" data-action="mcp-credential" title="设置认证" aria-label="设置认证">${icon("lock")}</button><button type="button" class="icon-btn danger-text" data-action="mcp-remove" title="删除 MCP 服务" aria-label="删除 MCP 服务">${icon("trash")}</button>` : ""}</div>
        <button class="icon-btn primary" type="submit" title="${state.mcpSaving ? "正在保存…" : "保存配置"}" aria-label="${state.mcpSaving ? "正在保存…" : "保存配置"}" ${state.mcpSaving ? "disabled" : ""}>${icon("check")}</button>
      </footer>
    </form>`;
  }

  function mcpTools() {
    const tools = state.mcpDetail?.catalog?.tools || [];
    if (!state.mcpId) return '<div class="empty"><h3>先保存连接配置</h3></div>';
    return `<div class="section-heading"><h2>可用工具 <span class="section-count">${tools.length}</span></h2><button type="button" class="icon-btn" data-action="mcp-connect" data-id="${escape(state.mcpId)}" title="刷新工具" aria-label="刷新工具" ${state.mcpPending ? "disabled" : ""}>${icon("refresh")}</button></div>${
      tools.length
        ? `<div class="tool-catalog">${tools.map(t => {
          const allowed = state.mcpDetail.allowed_tools == null || state.mcpDetail.allowed_tools.includes(t.name);
          return `<article class="tool-card"><div class="tool-card-head"><span class="tool-symbol">${icon("terminal")}</span><h3>${escape(t.name)}</h3><span class="badge ${allowed ? "" : "DISABLED"}">${!allowed ? "未开放" : t.annotations?.readOnlyHint ? "只读提示" : "可执行"}</span><button type="button" class="icon-btn" data-action="mcp-test-tool" data-tool="${escape(t.name)}" title="试运行" aria-label="试运行 ${escape(t.name)}" ${!allowed || !state.mcpDetail.expose_to_controller ? "disabled" : ""}>${icon("arrow")}</button></div>${content(t.description || "此工具未提供描述。")}<details><summary>参数协议</summary>${schemaView(t.inputSchema || {})}</details></article>`;
        }).join("")}</div>`
        : `<div class="empty">${icon("plug")}<h3>工具会在检查连接后出现在这里</h3></div>`
    }`;
  }

  function mcpHistory() {
    return `<div class="section-heading"><h2>最近调用</h2><button class="icon-btn" data-action="mcp-refresh-calls" title="刷新" aria-label="刷新">${icon("refresh")}</button></div>${state.mcpCalls.length ? `<div class="mcp-history">${state.mcpCalls.map(c => `<article><span class="tool-symbol">${icon("terminal")}</span><div><strong>${escape(c.tool_name)}</strong><small>${escape(c.consumer_id)}</small>${c.error ? `<small class="danger-text">${escape(c.error.code)}</small>` : ""}</div>${badge(c.state)}<span class="call-duration">${c.duration_ms == null ? "执行中" : c.duration_ms + " ms"}<small>${time(c.started_at)}</small></span></article>`).join("")}</div>` : `<div class="empty">${icon("activity")}<h3>暂无调用</h3></div>`}${state.mcpCallsCursor != null ? '<button class="btn load-more" data-action="mcp-more-calls">加载更早的调用</button>' : ""}`;
  }

  async function select(id) {
    const epoch = ++state.mcpEpoch;
    const saved = await call("inspect", { server_id: id });
    if (epoch !== state.mcpEpoch) return;
    const detail = view(saved);
    Object.assign(state, { mcpId: id, mcpDetail: detail, mcpDraft: draftFor(detail), mcpTab: "connection", mcpDirty: false, mcpCalls: [], mcpCallsCursor: null });
    render();
  }

  async function toolsFor(id) {
    try {
      const catalog = await call("tools", { server_id: id });
      return { tools: catalog.tools.map(tool => ({ name: tool.upstream_name, description: tool.spec.description, inputSchema: tool.spec.input_schema })) };
    } catch (error) {
      if (error.code === "MCP_NOT_DISCOVERED") return { tools: [] };
      throw error;
    }
  }

  async function calls(more = false) {
    const id = state.mcpId, pid = projectId();
    const page = await call("calls", { server_id: id, ...(pid ? { project_id: pid } : {}), limit: 25, ...(more ? { cursor: state.mcpCallsCursor } : {}) });
    if (state.mcpId !== id) return;
    const values = page.items.map(item => ({
      ...item,
      tool_name: item.tool_name,
      consumer_id: item.consumer_id || item.instance_name,
      state: ({ completed: "SUCCEEDED", failed: "FAILED", needs_review: "UNCERTAIN", intent: "QUEUED", dispatched: "RUNNING" })[item.state],
      duration_ms: ["completed", "failed"].includes(item.state) ? item.updated_at - item.created_at : null,
      started_at: item.created_at,
    }));
    state.mcpCalls = more ? [...state.mcpCalls, ...values] : values;
    state.mcpCallsCursor = page.cursor;
    render();
  }

  async function action(name, element) {
    if (await launch.action(name, element)) return;
    const id = element.dataset.id || state.mcpId;
    if (name === "mcp-home") { state.mcpEpoch++; state.mcpDraft = null; state.mcpDetail = null; state.mcpId = null; render(); }
    if (name === "mcp-new") { state.mcpEpoch++; Object.assign(state, { mcpId: null, mcpDraft: defaultMcp(), mcpDetail: null, mcpTab: "connection", mcpDirty: false }); render(); }
    if (name === "mcp-select") await select(id);
    if (name === "mcp-pick-cwd" && pickFolder && state.mcpDraft) {
      const picked = await pickFolder(state.mcpDraft.cwd);
      if (picked) { state.mcpDraft.cwd = picked; state.mcpDirty = true; render(); }
    }
    if (name === "mcp-tab") {
      state.mcpTab = element.dataset.tab;
      if (state.mcpTab === "tools" && state.mcpId) {
        const catalog = await toolsFor(state.mcpId);
        state.mcpDetail.catalog = catalog;
      }
      if (state.mcpTab === "calls" && state.mcpId) await calls();
      render();
    }
    if (name === "mcp-refresh-calls") await calls();
    if (name === "mcp-more-calls" && state.mcpCallsCursor != null) await calls(true);
    if (name === "mcp-load-more") { await loadBootstrap(true); render(); }
    if (name === "mcp-import") await showImport();
    if (name === "mcp-local-config" && showLocalConfig) await showLocalConfig();
    if (name === "mcp-remove") {
      const saved = server(id) || (state.mcpDetail?.id === id ? state.mcpDetail : null);
      if (!saved) throw new Error("服务目录已变化，请重新加载。");
      showRemove(saved, async () => {
        if (state.mcpId === id) { state.mcpEpoch++; state.mcpDraft = null; state.mcpDetail = null; state.mcpId = null; }
        await loadBootstrap();
        render();
      });
    }
    if (name === "mcp-connect") {
      if (state.mcpPending) return;
      if (state.mcpId === id && state.mcpDirty) throw new Error("请先保存连接配置，再检查连接。");
      state.mcpPending = id; render();
      try {
        await call("discover", { server_id: id });
        await loadBootstrap();
        let count = null;
        if (state.mcpId === id) {
          const detail = view(await call("inspect", { server_id: id }));
          detail.catalog = await toolsFor(id);
          state.mcpDetail = detail;
          count = detail.catalog.tools.length;
        }
        toast(count == null ? "连接正常，工具列表已刷新" : `连接正常，共发现 ${count} 个可用工具`);
      } finally { state.mcpPending = null; render(); }
    }
    if (name === "mcp-disconnect") {
      await call("disconnect", { server_id: id });
      await loadBootstrap();
      if (state.mcpId === id) state.mcpDetail = view(await call("inspect", { server_id: id }));
      render();
      toast("连接已断开；后续调用会按需重新连接");
    }
    if (name === "mcp-test-tool") {
      const tool = state.mcpDetail?.catalog?.tools?.find(value => value.name === element.dataset.tool);
      if (!tool) throw new Error("请先刷新工具。");
      await showToolTrial(state.mcpId, tool);
    }
    if (name === "mcp-credential") await showCredential(state.mcpDetail, async () => { await select(id); await loadBootstrap(); });
    if (name === "mcp-install-integration") showClientInstallCommands();
  }

  function onInput(e) {
    launch.input(e);
    const editor = e.closest("[data-value-editor]"), field = { "mcp-env": "env_text", "mcp-headers": "headers_text" }[editor?.dataset.valueEditor];
    if (field) {
      try { state.mcpDraft[field] = json(readEditor(editor)); editor.removeAttribute("data-invalid"); state.mcpDirty = true; }
      catch (error) { editor.dataset.invalid = error.message; }
      return;
    }
    if (e.id === "mcp-search") { state.mcpQuery = e.value; document.querySelector("#mcp-cards").innerHTML = mcpCards(); }
    if (e.id === "mcp-directory") state.mcpDirectory = e.value;
    if (e.dataset.mcp && state.mcpDraft) {
      state.mcpDraft[e.dataset.mcp] = e.type === "checkbox" ? e.checked : e.type === "number" ? Number(e.value) : e.value;
      state.mcpDirty = true;
    }
  }

  function change(e) { launch.change(e); if (e.dataset.mcp === "transport") render(); }

  async function submit(event) {
    if (event.target.id === "mcp-registry-form") {
      await call("register_directory", { directory: state.mcpDirectory.trim() });
      state.mcpDirectory = "";
      await loadBootstrap();
      render();
      toast("MCP 工具已添加");
      return;
    }
    if (event.target.id !== "mcp-form" || state.mcpSaving) return;
    const draft = state.mcpDraft;
    if (draft.transport === "stdio") launch.commit(draft);
    const { project_id: _ignored, ...base } = draft.definition || {};
    const definition = {
      ...base,
      id: draft.id,
      name: draft.name,
      description: draft.description,
      enabled: draft.enabled,
      expose_to_controller: draft.expose_to_controller,
      session_scope: draft.session_scope,
      allowed_tools: draft.allowed_text.trim() ? draft.allowed_text.trim().split(/\r?\n/).map(value => value.trim()).filter(Boolean) : null,
      transport: draft.transport,
      timeout_seconds: draft.timeout_seconds,
      command: draft.transport === "stdio" ? [draft.command, ...draft.args] : [],
      cwd: draft.transport === "stdio" ? draft.cwd || null : null,
      url: draft.transport === "stdio" ? "" : draft.url,
      environment: draft.transport === "stdio" ? draft.environment || {} : {},
      environment_refs: draft.transport === "stdio" ? draft.environment_refs || {} : {},
      header_refs: draft.transport === "stdio" ? {} : draft.header_refs || {},
    };
    const field = draft.transport === "stdio" ? "mcp-env" : "mcp-headers", editor = document.querySelector('[data-value-editor="' + field + '"]');
    const credentials = editor ? readEditor(editor) : {};
    if (Object.values(credentials).some(value => typeof value !== "string")) throw new Error("凭据名称和值都需要是文本。");
    state.mcpSaving = true; render();
    try {
      let saved = await call("save", { definition, expected_revision: draft.revision || 0 });
      for (const [name, value] of Object.entries(credentials)) {
        const receipt = await call("set_credential", { server_id: definition.id, target: draft.transport === "stdio" ? "environment" : "header", name, value, expected_revision: saved.revision });
        saved.revision = receipt.revision;
      }
      if (state.mcpDraft === draft) await select(definition.id);
      await loadBootstrap();
      toast("MCP 工具配置已保存，可点击「检查连接」验证");
    } finally { state.mcpSaving = false; render(); }
  }

  return { page: mcpPage, action, input: onInput, change, submit, toggle: launch.toggle, view };
}
