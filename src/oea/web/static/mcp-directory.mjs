import { localizedAttr } from "./library.mjs";
import { message as uiMessage, label as languageLabel, uiText, uiAttr, uiOption } from "./preferences.mjs";
import { createLaunchEditor } from "./launch.mjs";
import { content, schemaView, valueEditor, readEditor } from "./presentation.mjs";

export function createMCPDirectory({ state, escape, icon, badge, markdown, rpc, toast, render, loadBootstrap, showCredential, showClientInstaller, showImport, showLocalConfig, showRemove, showToolTrial, pickFile = null, pickFolder = null, time }) {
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
    `<nav class="profile-tabs" ${uiAttr("aria-label","配置分页","Configuration tabs")}>${items.map(([key, title, symbol]) => `<button type="button" class="profile-tab ${current === key ? "active" : ""}" data-action="${action}" data-tab="${key}" data-focus="${action}-${key}" aria-current="${current === key ? "page" : "false"}">${icon(symbol)}${title}</button>`).join("")}</nav>`;
  const input = (label, name, value, { type = "text", full = false, hint = "", placeholder = "", readonly = false } = {}) =>
    `<label class="field ${full ? "full" : ""}">${label}<input data-mcp="${name}" data-focus="mcp-${name}" type="${type}" value="${escape(value ?? "")}" ${localizedAttr("placeholder",placeholder)} ${readonly ? "readonly" : ""} ${["id", "name"].includes(name) ? "required" : ""}>${hint ? `<span class="hint-icon" role="img" ${localizedAttr("title",hint)} ${localizedAttr("aria-label",hint)}>${icon("info")}</span>` : ""}</label>`;
  const textarea = (label, name, value, hint = "", extra = "") =>
    `<label class="field full">${label}<textarea class="code-editor ${extra}" data-mcp="${name}" data-focus="mcp-${name}" spellcheck="false">${escape(value || "")}</textarea>${hint ? `<span class="hint-icon" role="img" ${localizedAttr("title",hint)} ${localizedAttr("aria-label",hint)}>${icon("info")}</span>` : ""}</label>`;

  function mcpCards() {
    const query = state.mcpQuery.trim().toLocaleLowerCase();
    const items = state.mcpServers.filter(s => `${s.name} ${s.id} ${s.description}`.toLocaleLowerCase().includes(query));
    return items.length ? `<div class="library-grid mcp-grid">${items.map(s => `<article class="library-row">
      <button class="library-entry mcp-name" data-action="mcp-select" data-id="${escape(s.id)}">
        <span class="library-glyph pigment-ocean">${icon(s.transport === "stdio" ? "terminal" : "external")}</span>
        <span class="library-entry-text"><strong>${escape(s.name)}</strong>${s.tool_count != null ? `<span class="row-subtext">${s.tool_count}${uiText(" 个可用工具"," available tools")}</span>` : ""}</span></button>
      <span class="library-indicator ${s.status === "CONNECTED" ? "is-ready" : ""}" role="img" ${s.status === "CONNECTED" ? uiAttr("title","已连接","Connected") : uiAttr("title","未连接","Disconnected")} ${s.status === "CONNECTED" ? uiAttr("aria-label","已连接","Connected") : uiAttr("aria-label","未连接","Disconnected")}></span>
      <details class="entry-menu"><summary ${uiAttr("aria-label","{0} · 更多操作","{0} · More actions",s.name)}>${icon("more")}</summary><div class="entry-menu-list mcp-card-actions">
        <button data-action="mcp-select" data-id="${escape(s.id)}" ${uiAttr("title","管理服务","Manage service")}>${icon("settings")}${uiText("管理服务","Manage service")}</button>
        <button data-action="mcp-connect" data-id="${escape(s.id)}" ${!s.enabled || state.mcpPending === s.id ? "disabled" : ""}>${icon("refresh")}<oea-label data-ui-zh="检查连接" data-ui-en="Test connection">检查连接</oea-label></button>
        <button class="danger-text" data-action="mcp-remove" data-id="${escape(s.id)}" ${uiAttr("title","删除 {0}","Delete {0}",s.name)} ${uiAttr("aria-label","删除 {0}","Delete {0}",s.name)}>${icon("trash")}<oea-label data-ui-zh="删除" data-ui-en="Delete">删除</oea-label></button></div></details></article>`).join("")}</div>`
      : `<div class="library-empty">${icon("plug")}<h2>${query ? uiText("没有匹配的 MCP 工具","No matching MCP tools") : uiText("暂无 MCP 工具","No MCP tools yet")}</h2></div>`;
  }

  function mcpPage() {
    if (state.mcpDraft) return mcpEditor();
    return `<section class="integration-directory"><header class="directory-bar"><h2><oea-label data-ui-zh="MCP 工具" data-ui-en="MCP tools">MCP 工具</oea-label></h2><div class="library-tools">
      <label class="library-search">${icon("search")}<input type="search" id="mcp-search" data-focus="mcp-search" ${uiAttr("aria-label","搜索 MCP 服务","Search MCP services")} ${uiAttr("placeholder","搜索工具","Search tools")} value="${escape(state.mcpQuery)}"></label>
      <button type="button" class="icon-btn" data-action="mcp-import" ${uiAttr("title","从其他客户端导入工具","Import tools from other clients")} ${uiAttr("aria-label","从其他客户端导入工具","Import tools from other clients")}>${icon("upload")}</button>
      <button type="button" class="icon-btn" data-action="mcp-local-config" ${uiAttr("title","从本地配置添加工具","Add tools from local configuration")} ${uiAttr("aria-label","从本地配置添加工具","Add tools from local configuration")}>${icon("folder")}</button>
      <button type="button" class="icon-btn" data-action="mcp-install-integration" ${uiAttr("title","安装客户端插件","Install client plugin")} ${uiAttr("aria-label","安装客户端插件","Install client plugin")}>${icon("link")}</button>
      <button type="button" class="icon-btn primary" data-action="mcp-new" ${uiAttr("title","手动添加工具","Add a tool manually")} ${uiAttr("aria-label","手动添加工具","Add a tool manually")}>${icon("plus")}</button>
      </div></header>
      <div id="mcp-cards">${mcpCards()}</div>${state.mcpCursor != null ? '<button class="text-link" data-action="mcp-load-more"><oea-label data-ui-zh="加载更多" data-ui-en="Load more">加载更多</oea-label></button>' : ""}</section>`;
  }

  function mcpEditor() {
    const d = state.mcpDraft, saved = state.mcpDetail;
    const contentHtml = state.mcpTab === "tools" ? mcpTools() : state.mcpTab === "calls" ? mcpHistory() : mcpConnectionForm(d, saved);
    return `<section class="panel-page mcp-page"><button class="text-link back-link" data-action="mcp-home"><oea-label data-ui-zh="← 返回工具目录" data-ui-en="← Back to tools">← 返回工具目录</oea-label></button><div class="page-heading"><div><h1>${state.mcpId ? escape(d.name) : uiText("添加 MCP 工具","Add MCP tool")}</h1><p>${state.mcpId ? `${escape(d.id)} · ${d.transport === "stdio" ? uiText("本地进程","Local process") : uiText("HTTP 服务","HTTP service")}` : ""}</p></div>${state.mcpId ? `<div class="heading-actions">${badge(saved?.status || "DISCONNECTED")}<button type="button" class="icon-btn" data-action="mcp-connect" data-id="${escape(state.mcpId)}" ${state.mcpPending ? uiAttr("title","正在检查连接…","Testing connection…") : uiAttr("title","检查连接","Test connection")} ${state.mcpPending ? uiAttr("aria-label","正在检查连接…","Testing connection…") : uiAttr("aria-label","检查连接","Test connection")} ${!d.enabled || state.mcpPending ? "disabled" : ""}>${icon("refresh")}</button></div>` : ""}</div>${tabs(
      [
        ["connection", uiText("连接配置","Connection settings"), "settings"],
        ["tools", uiText("可用工具 {0}","Available tools {0}",saved?.tool_count || 0), "plug"],
        ["calls", uiText("调用记录","Call history"), "activity"],
      ],
      state.mcpTab,
      "mcp-tab",
    )}${saved?.last_error ? `<div class="integration-error">${escape(saved.last_error.safe_message)}<small>${escape(saved.last_error.code)}</small></div>` : ""}${contentHtml}</section>`;
  }

  function mcpConnectionForm(d, saved) {
    const cwdField = `<div class="field full"><label><oea-label data-ui-zh="工作目录（可选）" data-ui-en="Working directory (optional)">工作目录（可选）</oea-label></label><div class="path-picker"><input data-mcp="cwd" data-focus="mcp-cwd" type="text" value="${escape(d.cwd ?? "")}" ${uiAttr("placeholder","点击右侧图标选择文件夹，或粘贴路径","Choose a folder or paste its path")}>${pickFolder ? `<button type="button" class="icon-btn" data-action="mcp-pick-cwd" ${uiAttr("title","选择工作目录","Choose working directory")} ${uiAttr("aria-label","选择工作目录","Choose working directory")}>${icon("folder")}</button>` : ""}</div></div>`;
    return `<form id="mcp-form" class="integration-form">
      <section class="form-section">
        <h3><oea-label data-ui-zh="基本信息与连接方式" data-ui-en="Service details and connection">基本信息与连接方式</oea-label></h3>
        <div class="form-grid">
          ${input(uiText("显示名称","Display name"), "name", d.name, { placeholder: uiMessage("例如：文档工具","e.g. Document tools") })}
          ${input(uiText("服务 ID","Service ID"), "id", d.id, { placeholder: uiMessage("小写字母、数字和连字符","Lowercase letters, digits and hyphens"), readonly: !!state.mcpId })}
          ${input(uiText("服务描述","Service description"), "description", d.description, { full: true, placeholder: uiMessage("这个工具提供什么能力？","What does this tool do?") })}
          <label class="field"><oea-label data-ui-zh="连接方式" data-ui-en="Connection type">连接方式</oea-label><select data-mcp="transport" data-focus="mcp-transport"><option value="stdio" ${d.transport === "stdio" ? "selected" : ""} ${uiOption("STDIO · 本地服务","STDIO · Local service")}>${uiText("STDIO · 本地服务","STDIO · Local service")}</option><option value="streamable_http" ${d.transport === "streamable_http" ? "selected" : ""}>Streamable HTTP</option></select></label>
          <label class="field"><oea-label data-ui-zh="会话共享方式" data-ui-en="Session sharing">会话共享方式</oea-label><select data-mcp="session_scope" data-focus="mcp-session_scope"><option value="consumer" ${d.session_scope === "consumer" ? "selected" : ""} ${uiOption("按调用方隔离（推荐）","Separate session per caller (recommended)")}>${uiText("按调用方隔离（推荐）","Separate session per caller (recommended)")}</option><option value="shared" ${d.session_scope === "shared" ? "selected" : ""} ${uiOption("共享同一个会话","Share one session")}>${uiText("共享同一个会话","Share one session")}</option></select></label>
        </div>
      </section>
      <section class="form-section">
        <h3>${d.transport === "stdio" ? uiText("运行目录与认证","Working directory and credentials") : uiText("连接地址与认证","Endpoint and credentials")}</h3>
        <div class="form-grid">
          ${d.transport === "stdio"
            ? `${cwdField}<div class="field full"><span><oea-label data-ui-zh="环境变量（可选）" data-ui-en="Environment variables (optional)">环境变量（可选）</oea-label></span><small>${saved?.env_keys?.length ? uiText("已保存：","Saved: ") + escape(saved.env_keys.join("、")) + "。" : ""}${uiText("留空保留当前认证","Leave blank to keep current credentials")}</small>${valueEditor(JSON.parse(d.env_text || "{}"), "mcp-env", { type: "object", additionalProperties: { type: "string", writeOnly: true } })}</div>`
            : `${input(uiText("MCP 服务 URL","MCP service URL"), "url", d.url, { full: true, type: "url", placeholder: "https://your-service/mcp" })}<div class="field full"><span><oea-label data-ui-zh="认证及请求头（可选）" data-ui-en="Authentication and headers (optional)">认证及请求头（可选）</oea-label></span><small>${saved?.header_keys?.length ? uiText("已保存：","Saved: ") + escape(saved.header_keys.join("、")) + "。" : ""}${uiText("留空保留当前认证","Leave blank to keep current credentials")}</small>${valueEditor(JSON.parse(d.headers_text || "{}"), "mcp-headers", { type: "object", additionalProperties: { type: "string", writeOnly: true } })}</div>`}
        </div>
      </section>
      ${d.transport === "stdio" ? launch.panel(d) : ""}
      <details class="form-section form-advanced">
        <summary><oea-label data-ui-zh="访问与运行高级设置" data-ui-en="Advanced access and execution settings">访问与运行高级设置</oea-label></summary>
        <div class="form-grid">
          ${input(uiText("工具调用超时（秒）","Tool call timeout (seconds)"), "timeout_seconds", d.timeout_seconds, { type: "number" })}
          ${textarea(uiText("工具允许列表（可选）","Allowed tools (optional)"), "allowed_text", d.allowed_text, uiMessage("每行一个原始工具名称；留空表示允许服务发现的全部工具。Agent 还可以选择更小的工具范围。","Enter one original tool name per line. Leave blank to allow all discovered tools. Agents can select a smaller set."))}
        </div>
        <label class="toggle-row"><span><oea-label data-ui-zh="启用服务" data-ui-en="Enable service">启用服务</oea-label></span><input type="checkbox" data-mcp="enabled" ${d.enabled ? "checked" : ""}></label>
        <label class="toggle-row"><span><oea-label data-ui-zh="允许外部控制端调用" data-ui-en="Allow external controllers">允许外部控制端调用</oea-label></span><input type="checkbox" data-mcp="expose_to_controller" ${d.expose_to_controller ? "checked" : ""}></label>
      </details>
      <footer class="settings-footer">
        <div class="inline-actions">${state.mcpId ? `<button type="button" class="icon-btn" data-action="mcp-disconnect" data-id="${escape(state.mcpId)}" ${uiAttr("title","断开连接","Disconnect")} ${uiAttr("aria-label","断开连接","Disconnect")}>${icon("unlink")}</button><button type="button" class="icon-btn" data-action="mcp-credential" ${uiAttr("title","设置认证","Configure authentication")} ${uiAttr("aria-label","设置认证","Configure authentication")}>${icon("lock")}</button><button type="button" class="icon-btn danger-text" data-action="mcp-remove" ${uiAttr("title","删除 MCP 服务","Delete MCP service")} ${uiAttr("aria-label","删除 MCP 服务","Delete MCP service")}>${icon("trash")}</button>` : ""}</div>
        <button class="icon-btn primary" type="submit" ${state.mcpSaving ? uiAttr("title","正在保存…","Saving…") : uiAttr("title","保存配置","Save settings")} ${state.mcpSaving ? uiAttr("aria-label","正在保存…","Saving…") : uiAttr("aria-label","保存配置","Save settings")} ${state.mcpSaving ? "disabled" : ""}>${icon("check")}</button>
      </footer>
    </form>`;
  }

  function mcpTools() {
    const tools = state.mcpDetail?.catalog?.tools || [];
    if (!state.mcpId) return '<div class="empty"><h3><oea-label data-ui-zh="先保存连接配置" data-ui-en="Save the connection settings first">先保存连接配置</oea-label></h3></div>';
    return `<div class="section-heading"><h2>${uiText("可用工具","Available tools")} <span class="section-count">${tools.length}</span></h2><button type="button" class="icon-btn" data-action="mcp-connect" data-id="${escape(state.mcpId)}" ${uiAttr("title","刷新工具","Refresh tools")} ${uiAttr("aria-label","刷新工具","Refresh tools")} ${state.mcpPending ? "disabled" : ""}>${icon("refresh")}</button></div>${
      tools.length
        ? `<div class="tool-catalog">${tools.map(t => {
          const allowed = state.mcpDetail.allowed_tools == null || state.mcpDetail.allowed_tools.includes(t.name);
          return `<article class="tool-card"><div class="tool-card-head"><span class="tool-symbol">${icon("terminal")}</span><h3>${escape(t.name)}</h3><span class="badge ${allowed ? "" : "DISABLED"}">${!allowed ? uiText("未开放","Unavailable") : t.annotations?.readOnlyHint ? uiText("只读提示","Read-only hint") : uiText("可执行","Executable")}</span><button type="button" class="icon-btn" data-action="mcp-test-tool" data-tool="${escape(t.name)}" ${uiAttr("title","试运行","Trial run")} ${uiAttr("aria-label","试运行 {0}","Try {0}",t.name)} ${!allowed || !state.mcpDetail.expose_to_controller ? "disabled" : ""}>${icon("arrow")}</button></div>${t.description ? content(t.description) : uiText("此工具未提供描述。","This tool has no description.")}<details><summary><oea-label data-ui-zh="参数协议" data-ui-en="Parameter schema">参数协议</oea-label></summary>${schemaView(t.inputSchema || {})}</details></article>`;
        }).join("")}</div>`
        : `<div class="empty">${icon("plug")}<h3><oea-label data-ui-zh="工具会在检查连接后出现在这里" data-ui-en="Test the connection to see available tools">工具会在检查连接后出现在这里</oea-label></h3></div>`
    }`;
  }

  function mcpHistory() {
    return `<div class="section-heading"><h2><oea-label data-ui-zh="最近调用" data-ui-en="Recent calls">最近调用</oea-label></h2><button class="icon-btn" data-action="mcp-refresh-calls" ${uiAttr("title","刷新","Refresh")} ${uiAttr("aria-label","刷新","Refresh")}>${icon("refresh")}</button></div>${state.mcpCalls.length ? `<div class="mcp-history">${state.mcpCalls.map(c => `<article><span class="tool-symbol">${icon("terminal")}</span><div><strong>${escape(c.tool_name)}</strong><small>${escape(c.consumer_id)}</small>${c.error ? `<small class="danger-text">${escape(c.error.code)}</small>` : ""}</div>${badge(c.state)}<span class="call-duration">${c.duration_ms == null ? uiText("执行中","Running") : c.duration_ms + " ms"}<small>${time(c.started_at)}</small></span></article>`).join("")}</div>` : `<div class="empty">${icon("activity")}<h3><oea-label data-ui-zh="暂无调用" data-ui-en="No calls yet">暂无调用</oea-label></h3></div>`}${state.mcpCallsCursor != null ? '<button class="btn load-more" data-action="mcp-more-calls"><oea-label data-ui-zh="加载更早的调用" data-ui-en="Load earlier calls">加载更早的调用</oea-label></button>' : ""}`;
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
      if (!saved) throw new Error(languageLabel("服务目录已变化，请重新加载。","The service directory has changed. Reload it."));
      showRemove(saved, async () => {
        if (state.mcpId === id) { state.mcpEpoch++; state.mcpDraft = null; state.mcpDetail = null; state.mcpId = null; }
        await loadBootstrap();
        render();
      });
    }
    if (name === "mcp-connect") {
      if (state.mcpPending) return;
      if (state.mcpId === id && state.mcpDirty) throw new Error(languageLabel("请先保存连接配置，再检查连接。","Save the connection settings before testing."));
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
        toast(count == null ? uiMessage("连接正常，工具列表已刷新","Connected. Tool list refreshed.") : uiMessage(`连接正常，共发现 ${count} 个可用工具`,`Connected. Found ${count} tools.`));
      } finally { state.mcpPending = null; render(); }
    }
    if (name === "mcp-disconnect") {
      await call("disconnect", { server_id: id });
      await loadBootstrap();
      if (state.mcpId === id) state.mcpDetail = view(await call("inspect", { server_id: id }));
      render();
      toast(uiMessage("连接已断开；后续调用会按需重新连接","Disconnected. Future calls will reconnect as needed."));
    }
    if (name === "mcp-test-tool") {
      const tool = state.mcpDetail?.catalog?.tools?.find(value => value.name === element.dataset.tool);
      if (!tool) throw new Error(languageLabel("请先刷新工具。","Refresh the tools first."));
      await showToolTrial(state.mcpId, tool);
    }
    if (name === "mcp-credential") await showCredential(state.mcpDetail, async () => { await select(id); await loadBootstrap(); });
    if (name === "mcp-install-integration") showClientInstaller();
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
      toast(uiMessage("MCP 工具已添加","MCP tool added"));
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
    if (Object.values(credentials).some(value => typeof value !== "string")) throw new Error(languageLabel("凭据名称和值都需要是文本。","Credential names and values must be text."));
    state.mcpSaving = true; render();
    try {
      let saved = await call("save", { definition, expected_revision: draft.revision || 0 });
      for (const [name, value] of Object.entries(credentials)) {
        const receipt = await call("set_credential", { server_id: definition.id, target: draft.transport === "stdio" ? "environment" : "header", name, value, expected_revision: saved.revision });
        saved.revision = receipt.revision;
      }
      if (state.mcpDraft === draft) await select(definition.id);
      await loadBootstrap();
      toast(uiMessage("MCP 工具配置已保存，可点击「检查连接」验证","MCP tool settings saved. Select Test connection to verify."));
    } finally { state.mcpSaving = false; render(); }
  }

  return { page: mcpPage, action, input: onInput, change, submit, toggle: launch.toggle, view };
}
