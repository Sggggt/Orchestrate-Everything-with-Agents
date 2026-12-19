import { canvasTools, canvasSubtitle, minimap, navigateMap, updateNeighborhood } from "./canvas-shell.mjs";
import { controls, label as localLabel, uiText, uiAttr, uiOption } from "./preferences.mjs";
import { content, schemaView, schemaDefaults, valueEditor, readEditor } from "./presentation.mjs";
import { orderedRuns, workflowInstanceTitle, definitionView, runView, pageView, nodeTypesView } from "./workflow-view.mjs";
import { labels as fieldLabels, resolveSchema } from "./configuration-form.mjs";
import { NODE_WIDTH, NODE_HEIGHT, autoLayout, canConnect, clampZoom, clone, curve, fitViewport, portPoint } from "./workflow-graph.mjs";

export function createWorkflowUI({ openInput, state, escape: esc, icon, badge, markdown, rpc, toast, render, idempotency }) {
  const $ = (selector) => document.querySelector(selector);
  const labels = { get start() { return localLabel("开始", "Start"); }, agent: "Agent", get map() { return localLabel("并行实例", "Parallel instances"); }, get condition() { return localLabel("条件分支", "Condition"); }, get template() { return localLabel("模板转换", "Template"); }, get function() { return localLabel("函数", "Function"); }, get subgraph() { return localLabel("子图", "Subgraph"); }, get wait() { return localLabel("等待输入", "Wait for input"); }, get end() { return localLabel("结束", "End"); } };
  const symbols = { start: "arrow", agent: "agents", map: "agents", condition: "branch", template: "file", function: "terminal", subgraph: "flow", wait: "clock", end: "check" };
  const done = new Set(["SUCCEEDED", "FAILED", "CANCELLED"]);
  const projects = new Map();
  let ws = fresh(null), drag = null, canvasObserver = null, canvasSize = null;
  function fresh(projectId) {
    return { projectId, neighbors:false, library:false, items: [], cursor: null, more: false, archived: false, deletedOnly: false, loading: false, loaded: false,
      draft: null, buffers: new Map(), dirty: false, selected: null, edge: null, types: [], errors: {},
      undo: [], redo: [], validation: null, linking: null, mode: "canvas", runs: [], runCursor: null, runsMore: false,
      run: null, activity: [], selectionEpoch: 0, dialog: null, runInput: '{\n  "input": ""\n}', pendingRuns: new Map(), pendingCreate: null,
      timer: null, epoch: 0, conflict: false, backup: null, inspector: !globalThis.matchMedia?.("(max-width: 760px)").matches };
  }
  const graph = () => ws.mode === "history" && ws.run ? ws.run.graph : ws.draft?.graph;
  const editable = () => ws.mode === "canvas" && ws.draft?.state === "ACTIVE";
  const selected = () => graph()?.nodes.find((node) => node.id === ws.selected);
  const keyFor = (node, field) => `${node.id}:${field}`;
  const json = (value) => JSON.stringify(value, null, 2);
  async function call(method, params = {}) {
    const result = await rpc("workflows." + method, { ...(method === "node_types" ? {} : { project_id: ws.projectId }), ...params });
    if (["get", "create", "update", "remove", "restore", "set_archived"].includes(method)) return definitionView(result);
    if (method === "list") return pageView(result, definitionView);
    if (method === "list_runs") return pageView(result, runView);
    if (method === "inspect" || method === "run") return runView(result);
    if (method === "activity") return result.items;
    if (method === "node_types") return nodeTypesView(result);
    return result;
  }
  function stash() {
    if (ws.draft) ws.buffers.set(ws.draft.id, { draft: clone(ws.draft), dirty: ws.dirty,
      errors: { ...ws.errors }, undo: clone(ws.undo), redo: clone(ws.redo) });
  }
  function snapshot() { return { graph: clone(ws.draft.graph), name: ws.draft.name, description: ws.draft.description, errors: { ...ws.errors } }; }
  function remember() {
    ws.undo.push(snapshot());
    if (ws.undo.length > 60) ws.undo.shift();
    ws.redo = [];
  }
  function dirty() {
    ws.dirty = true;
    ws.validation = null;
    const indicator = $("#wf-save-state");
    if (indicator) indicator.textContent = localLabel("有未保存的修改", "Unsaved changes");
    stash();
  }
  function use(value) {
    stash();
    const buffer = ws.buffers.get(value.id);
    const working = !!buffer?.dirty && value.state !== "DELETED";
    ws.draft = clone(working ? buffer.draft : value);
    ws.draft.state = value.state;
    ws.dirty = working;
    ws.errors = working ? { ...buffer.errors } : {};
    ws.undo = working ? clone(buffer.undo) : [];
    ws.redo = working ? clone(buffer.redo) : [];
    ws.selected = ws.draft.graph.nodes[0]?.id || null;
    ws.edge = null;
    ws.validation = ws.draft.validation;
    ws.conflict = false;
    ws.mode = "canvas";
    ws.run = null;
    ws.runs = [];
    ws.runCursor = null;
    ws.runsMore = false;
    ws.linking = null;
    ws.needsFit = true;
  }
  function refreshDefinition(value) {
    const sameRevision = ws.draft?.id === value.id && ws.draft.revision === value.revision;
    const view = ws.draft?.graph.viewport;
    ws.draft = clone(value);
    if (sameRevision && view) ws.draft.graph.viewport = view;
    else if (ws.mode === "canvas") ws.needsFit = true;
  }
  function clearEditor(target = ws) {
    clearTimeout(target.timer);
    Object.assign(target, { draft: null, dirty: false, errors: {}, undo: [], redo: [],
      selected: null, edge: null, run: null, runs: [], runCursor: null, runsMore: false,
      dialog: null, timer: null, linking: null, conflict: false, validation: null });
  }

  async function load(projectId = state.project?.id, force = false) {
    const switched = projectId !== ws.projectId;
    if (projectId !== ws.projectId) {
      stash();
      clearTimeout(ws.timer);
      ws.timer = null;
      projects.set(ws.projectId, ws);
      ws = projects.get(projectId) || fresh(projectId);
    }
    if (!projectId || (ws.loaded && !force)) { if (switched) render(); return; }
    const current = ws, epoch = ++ws.epoch;
    ws.loading = true;
    render();
    try {
      const [page, types, activity] = await Promise.all([call("list", { project_id: projectId, include_archived: ws.archived, ...(ws.deletedOnly ? { deleted_only: true } : {}) }), call("node_types"), call("activity", { project_id: projectId })]);
      if (ws !== current || ws.epoch !== epoch) return;
      ws.items = page.items;
      ws.cursor = page.cursor;
      ws.more = page.has_more;
      ws.types = types;
      ws.activity = activity;
      ws.loaded = true;
      ws.unavailable = false;
      if ((!ws.draft && page.items.length) || (ws.draft && !ws.dirty)) {
        const identity = ws.draft?.id || page.items[0].id;
        const updated = await call("get", { workflow_id: identity });
        if (ws !== current || ws.epoch !== epoch) return;
        if (!ws.draft) {
          use(updated);
          if (ws.activity.some(item => item.workflow_id === identity && item.active_count)) await history();
        }
        else refreshDefinition(updated);
      }
    } catch (error) {
      if (ws !== current || ws.epoch !== epoch) return;
      if (error.code === "METHOD_NOT_FOUND" || (ws.deletedOnly && error.code === "INVALID_REQUEST")) ws.unavailable = true;
      else throw error;
    } finally {
      if (ws === current && ws.epoch === epoch) { ws.loading = false; render(); }
    }
  }

  function page() {
    if (!state.project) return `<section class="panel-page">${empty(uiText("先选择一个项目", "Select a project"), uiText("每个工作流只属于一个项目。创建项目后，即可在画布上组织工作。", "Create a project to organize its workflows on the canvas."), "new-project", uiText("创建项目", "Create project"))}</section>`;
    if (ws.projectId !== state.project.id) return `<section class="wf-page"><p class="wf-muted">${uiText("正在加载当前项目的工作流…", "Loading project workflows…")}</p></section>`;
    if (ws.unavailable) return `<section class="panel-page">${empty(uiText("工作流引擎等待加载", "Workflow engine unavailable"), uiText("请在现有任务处理完成后重启平台服务，再重连控制 MCP，以加载新的工作流能力。", "After active tasks finish, restart the platform and reconnect the control MCP, to load the workflow engine."), "wf-check-engine", uiText("重新检查", "Check again"))}</section>`;
    return `<section class="wf-page canvas-studio ${ws.draft?"wf-studio":""} ${ws.library?"library-open":""}">
      <div class="wf-heading"><div class="canvas-heading">
      ${ws.draft?`<button type="button" class="icon-btn" data-action="wf-back" ${uiAttr("aria-label","返回主页","Back to home")} ${uiAttr("title","返回主页","Back to home")}>${icon("arrow")}</button>
      <button type="button" class="btn" data-action="wf-library" aria-expanded="${ws.library}">${icon("list")}${uiText("项目工作流","Project workflows")}</button>${canvasSubtitle(true)}`:
      `<h1>${uiText("工作流","Workflows")}</h1>`}</div>
      <div class="heading-actions">${ws.draft?controls():""}<button class="icon-btn" data-action="wf-code-graphs" ${uiAttr("title", "代码图", "Code graphs")} ${uiAttr("aria-label", "代码图", "Code graphs")}>${icon("flow")}</button><button class="icon-btn" data-action="wf-new" ${uiAttr("title", "建立工作流", "Create workflow")} ${uiAttr("aria-label", "建立工作流", "Create workflow")}>${icon("plus")}</button></div></div>
      <div class="wf-workspace"><aside class="wf-library" ${uiAttr("aria-label", "项目工作流", "Project workflows")}><header>${libraryHeader()}</header>
        <div class="wf-library-list">${ws.loading && !ws.loaded ? `<p class="wf-muted">${uiText("正在加载…", "Loading…")}</p>` : ws.items.map(libraryItem).join("") || `<div class="wf-library-empty">${uiText("暂无工作流", "No workflows")}</div>`}</div>
        ${ws.more ? `<button class="btn small" data-action="wf-more">${uiText("加载更多", "Load more")}</button>` : ""}<footer><button class="text-link" data-action="wf-import">${icon("plus")}${uiText("导入工作流", "Import workflow")}</button><input type="file" id="wf-import-file" accept="application/json,.json" hidden></footer></aside>
        ${ws.draft ? editor() : ws.deletedOnly ? empty(uiText("工作流回收站为空", "Workflow trash is empty"), uiText("删除的工作流可在这里恢复，画布与运行记录会一并保留。", "Restore deleted workflows here, including their canvas and run history."), "wf-trash", uiText("返回项目工作流", "Back to project workflows")) : empty(uiText("暂无工作流", "No workflows"), "", "wf-new", uiText("新建工作流", "New workflow"))}</div>${dialog()}</section>`;
  }
  function empty(title, description, action, label) {
    return `<div class="empty wf-empty">${icon("flow")}<h3>${title}</h3><button class="btn primary" data-action="${action}">${icon("plus")}${label}</button></div>`;
  }
  function libraryHeader() {
    return `<strong>${ws.deletedOnly ? localLabel("工作流回收站", "Workflow trash") : localLabel("项目工作流", "Project workflows")} <span>${ws.items.length}</span></strong><div class="wf-library-tools"><button class="icon-btn ${ws.archived && !ws.deletedOnly ? "active" : ""}" data-action="wf-archived" aria-label="${ws.archived && !ws.deletedOnly ? localLabel("隐藏", "Hide ") : localLabel("显示", "Show ")}${localLabel("已归档工作流","archived workflows")}" ${uiAttr("title", "已归档工作流", "archived workflows")}>${icon("folder")}</button><button class="icon-btn ${ws.deletedOnly ? "active" : ""}" data-action="wf-trash" aria-label="${ws.deletedOnly ? localLabel("返回项目工作流", "Back to project workflows") : localLabel("工作流回收站", "Workflow trash")}" title="${ws.deletedOnly ? localLabel("返回项目工作流", "Back to project workflows") : localLabel("工作流回收站", "Workflow trash")}">${icon("trash")}</button></div>`;
  }
  function workflowActions(readOnly) {
    return `<button class="icon-btn" data-action="wf-export" ${uiAttr("aria-label", "导出工作流", "Export workflow")} ${uiAttr("title", "导出工作流", "Export workflow")}>${icon("download")}</button>${ws.draft.state === "DELETED"
      ? `<button class="btn primary small" data-action="wf-restore">${icon("refresh")}${uiText("恢复工作流", "Restore workflow")}</button>`
      : `<button class="icon-btn danger-icon" data-action="wf-delete" ${uiAttr("aria-label", "删除工作流", "Delete workflow")} ${uiAttr("title", "删除工作流", "Delete workflow")}>${icon("trash")}</button><button class="btn small" data-action="wf-archive">${ws.draft.state === "ARCHIVED" ? localLabel("恢复", "Restore") : localLabel("归档", "Archive")}</button>`}
      <button class="btn small" data-action="wf-validate" ${readOnly ? "disabled" : ""}>${icon("shield")}${uiText("校验", "Validate")}</button><button class="btn small" data-action="wf-save" ${readOnly ? "disabled" : ""}>${icon("check")}${uiText("保存", "Save")}</button><button class="btn primary small" data-action="wf-run" ${readOnly ? "disabled" : ""}>${icon("arrow")}${uiText("运行", "Run")}</button>`;
  }
  function editor() {
    const readOnly = !editable();
    return `<section class="wf-editor" ${uiAttr("aria-label", "工作流编辑器", "Workflow editor")}><header class="wf-editor-header"><div class="wf-name-wrap"><input id="wf-name" data-focus="wf-name" data-wf-meta="name" ${uiAttr("aria-label", "工作流名称", "Workflow name")} maxlength="80" value="${esc(ws.draft.name)}" ${readOnly ? "readonly" : ""}><small id="wf-save-state">${ws.draft.state === "DELETED" ? `${localLabel("已删除 · r", "Deleted · r")}${ws.draft.revision}` : ws.dirty ? localLabel("有未保存的修改", "Unsaved changes") : `${localLabel("已保存 · r", "Saved · r")}${ws.draft.revision}`}</small></div><div class="wf-editor-actions">${workflowActions(readOnly)}</div></header>
      <nav class="wf-tabs" ${uiAttr("aria-label", "工作流视图", "Workflow views")}><button class="${ws.mode === "canvas" ? "active" : ""}" data-action="wf-mode" data-mode="canvas">${icon("flow")}${uiText("画布", "Canvas")}</button><button class="${ws.mode === "history" ? "active" : ""}" data-action="wf-mode" data-mode="history">${icon("clock")}${uiText("运行记录", "Run history")}</button></nav>
      ${ws.conflict ? `<div class="wf-notice error">${uiText("已保存版本已更新。当前草稿保留，请导出或重新加载后合并。", "A newer revision is available. Export or reload before merging your draft.")}<button class="text-link" data-action="wf-reload">${uiText("重新加载", "Reload")}</button></div>` : ""}
      ${ws.mode === "canvas" ? palette() : historyStrip()}
      <div class="wf-edit-body ${ws.inspector ? "inspector-open" : ""}">${canvas()}<aside class="wf-inspector" id="wf-inspector" ${uiAttr("aria-label", "节点属性", "Node properties")}>${inspector()}</aside></div>
      ${ws.validation && ws.mode === "canvas" ? validation() : ""}
      <footer class="wf-footer"><span>${icon("folder")}${esc(state.project.name)}<i>·</i>${graph()?.nodes.length || 0}${uiText(" 个节点", " nodes")}<i>·</i>${graph()?.edges.length || 0}${uiText(" 条连线", " edges")}</span><span>${ws.mode === "history" ? localLabel("运行快照 · 只读", "Run snapshot · Read only") : localLabel("拖动节点 · 从输出端口连接到输入端口", "Drag nodes · Connect an output port to an input port")}</span></footer></section>`;
  }
  function palette() {
    return `<div class="wf-palette"><span>${uiText("添加节点", "Add node")}</span>${Object.entries(labels).map(([kind, label]) => `<button class="wf-add-node ${kind}" data-action="wf-add-node" data-kind="${kind}" ${!editable() || (kind === "start" && ws.draft.graph.nodes.some((node) => node.type === "start")) ? "disabled" : ""}>${icon(symbols[kind])}${label}</button>`).join("")}<div class="wf-palette-end"><button class="icon-btn" data-action="wf-undo" ${uiAttr("aria-label", "撤销", "Undo")} ${uiAttr("title", "撤销 · Ctrl Z", "Undo · Ctrl Z")} ${!editable() || !ws.undo.length ? "disabled" : ""}>↶</button><button class="icon-btn" data-action="wf-redo" ${uiAttr("aria-label", "重做", "Redo")} ${uiAttr("title", "重做 · Ctrl Shift Z", "Redo · Ctrl Shift Z")} ${!editable() || !ws.redo.length ? "disabled" : ""}>↷</button><button class="icon-btn" data-action="wf-layout" ${uiAttr("aria-label", "自动布局", "Auto layout")} ${uiAttr("title", "自动布局", "Auto layout")} ${!editable() ? "disabled" : ""}>${icon("grid")}</button><button class="icon-btn" data-action="wf-toggle-inspector" ${uiAttr("aria-label", "切换属性面板", "Toggle properties")} ${uiAttr("title", "属性面板", "Properties")}>${icon("panel")}</button></div></div>`;
  }
  function historyStrip() {
    return `<div class="wf-history-strip"><span class="wf-run-summary">${ws.run ? `${ws.runs.length}${ws.runsMore ? "+" : ""}${localLabel(" 个运行实例 · 当前 r", " runs · current r")}${ws.run.revision}` : localLabel("还没有运行记录", "No runs yet")}</span>
      <div class="wf-run-selector"><label for="wf-run-choice">${uiText("运行实例", "Run instance")}</label><select id="wf-run-choice" data-focus="wf-run-choice" ${uiAttr("aria-label", "切换工作流运行实例", "Switch workflow run")}>
      ${orderedRuns(ws.runs).map((run, index) => `<option value="${esc(run.id)}" ${ws.run?.id === run.id ? "selected" : ""}>${index + 1} · ${statusText(run.state)} · r${run.revision} · ${date(run.created_at)}</option>`).join("")}</select></div>
      ${ws.runsMore ? `<button class="btn small" data-action="wf-more-runs">${uiText("更多记录", "More runs")}</button>` : ""}<button class="icon-btn" data-action="wf-refresh-runs" ${uiAttr("aria-label", "刷新运行记录", "Refresh runs")}>${icon("refresh")}</button>
      ${ws.run && !done.has(ws.run.state) ? `<button class="btn small" data-action="wf-cancel-run">${uiText("取消当前运行", "Cancel current run")}</button>` : ""}<button class="icon-btn" data-action="wf-toggle-inspector" ${uiAttr("aria-label", "切换属性面板", "Toggle properties")}>${icon("panel")}</button></div>`;
  }
  const nodeBadge = value => value === "PENDING" ? `<span class="badge PENDING">${uiText("等待前置", "Waiting for predecessors")}</span>` : badge(value);
  const statusText = value => ({ get QUEUED() { return localLabel("已接受", "Accepted"); }, get RUNNING() { return localLabel("执行中", "Running"); }, get WAITING() { return localLabel("等待", "Waiting"); }, get UNCERTAIN() { return localLabel("待核对", "Needs review"); }, get CANCELLING() { return localLabel("正在取消", "Cancelling"); }, get FAILING() { return localLabel("正在停止", "Stopping"); }, get SUCCEEDED() { return localLabel("完成", "Completed"); }, get FAILED() { return localLabel("失败", "Failed"); }, get CANCELLED() { return localLabel("已取消", "Cancelled"); } }[value] || value);
  const date = stamp => new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(stamp));
  function libraryItem(item) {
    const activity = ws.activity.find(value => value.workflow_id === item.id), count = activity?.active_count || 0;
    return `<button class="wf-library-item ${ws.draft?.id === item.id ? "active" : ""} ${count ? "has-running" : ""} ${count > 1 ? "is-stacked" : ""}" data-action="wf-open" data-id="${esc(item.id)}">
      <span class="wf-library-symbol">${icon("flow")}</span><span><strong>${esc(ws.buffers.get(item.id)?.dirty ? ws.buffers.get(item.id).draft.name : item.name)}${ws.buffers.get(item.id)?.dirty ? '<i class="wf-dirty-dot"></i>' : ""}</strong>
      <small>${item.state === "DELETED" ? localLabel("已删除 · ", "Deleted · ") : item.state === "ARCHIVED" ? localLabel("已归档 · ", "Archived · ") : ""}r${item.revision} · ${item.node_count ?? item.graph?.nodes.length ?? 0}${uiText(" 个节点", " nodes")}${count ? ` · ${count}${localLabel(" 运行", " Run")}` : ""}</small></span>${count > 1 ? `<span class="instance-count">${count}</span>` : ""}</button>`;
  }

  function canvas() {
    const current = graph();
    if (!current) return '<div class="wf-canvas"></div>';
    return `<div class="wf-canvas ${ws.linking ? "connecting" : ""}" id="wf-canvas" role="region" tabindex="0" ${uiAttr("aria-label", "工作流画布，拖动节点和端口进行编排", "Workflow canvas. Drag nodes and ports to connect them.")}><div class="wf-world" id="wf-world"><svg class="wf-edges" width="1" height="1" ${uiAttr("aria-label", "工作流连线", "Workflow edges")}><defs><marker id="wf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z"/></marker></defs><g id="wf-edge-paths">${edges()}</g><path class="wf-connection-preview" id="wf-preview"/></svg>${current.nodes.map(nodeCard).join("")}</div>
      ${ws.linking ? `<div class="wf-connect-hint" role="status">${uiText("选择目标节点的左侧输入端口 ", "Select the target node’s left input port ")}<button class="text-link" data-action="wf-stop-link">${uiText("取消连线", "Cancel connection")}</button></div>` : ""}
      ${canvasTools(true)}
      <button type="button" class="canvas-minimap" id="wf-minimap" ${uiAttr("aria-label","画布缩略导航","Canvas minimap")}></button>${ws.mode === "history" ? `<span class="wf-canvas-caption">${uiText("运行版本 r", "Run revision r")}${ws.run?.revision||"—"}</span>` : ""}</div>`;
  }
  function edges() {
    const current = graph();
    const nodes = new Map(current.nodes.map(node=>[node.id,node]));
    return current.edges.map((edge) => {
      const from = nodes.get(edge.source), to = nodes.get(edge.target);
      if (!from || !to) return "";
      const start = portPoint(from, edge.branch), end = portPoint(to, "default", true), d = curve(start, end);
      const sourceState = ws.mode === "history" ? ws.run?.nodes.find((node) => node.node_id === edge.source) : null;
      const active = sourceState?.state === "SUCCEEDED" && (edge.branch === "default" || sourceState.reference?.branch === edge.branch);
      return `<g data-edge-id="${esc(edge.id)}" class="wf-edge ${ws.edge === edge.id ? "selected" : ""} ${active ? "executed" : ""}"><path class="wf-edge-hit" d="${d}" data-action="wf-select-edge" data-id="${esc(edge.id)}"/><path class="wf-edge-line" d="${d}" marker-end="url(#wf-arrow)"/>${edge.branch && edge.branch !== "default" ? `<text x="${start.x + 26}" y="${start.y - 9}">${edge.branch === "true" ? localLabel("是", "Yes") : localLabel("否", "No")}</text>` : ""}</g>`;
    }).join("");
  }
  function summary(node) {
    const config=node.config;
    if (node.type === "start") return localLabel("接收本次工作输入", "Receive input for this run");
    if (["agent", "map"].includes(node.type)) return (state.agents.find(agent=>agent.id===config.agent_id)?.name || config.agent_id || localLabel("选择项目内的 Agent", "Select an Agent in this project")) + (node.type === "map" ? localLabel(" · 并行映射", " · Parallel map") : "");
    if (node.type === "condition") return `${displayValue(config.left)} ${operators[config.operator] || ""} ${config.operator === "truthy" ? "" : displayValue(config.right)}`;
    if (node.type === "function") return config.name || localLabel("选择已注册的函数", "Select a registered function");
    if (node.type === "subgraph") return config.workflow_id || localLabel("选择项目内的子图", "Select a project subgraph");
    if (node.type === "wait") return config.prompt;
    return displayValue(node.type === "template" ? config.value : config.outputs);
  }
  const displayValue = (value) => typeof value === "string" ? value : JSON.stringify(value);
  function nodeCard(node) {
    const execution = ws.mode === "history" ? ws.run?.nodes.find((item) => item.node_id === node.id) : null;
    return `<article class="wf-node ${esc(node.type)} ${ws.selected === node.id ? "selected" : ""} ${execution ? esc(execution.state) : ""}" data-node-id="${esc(node.id)}" aria-label="${esc(node.title || labels[node.type])}"><button class="wf-node-head" data-action="wf-select-node" data-id="${esc(node.id)}"><span class="wf-node-symbol">${icon(symbols[node.type])}</span><strong>${esc(node.title || labels[node.type])}</strong><span class="wf-node-state" title="${esc(execution?.state || "")}">${execution?.state === "SUCCEEDED" ? icon("check") : execution?.state === "RUNNING" ? icon("activity") : ""}</span></button><p title="${esc(summary(node))}">${esc(summary(node))}</p><footer><span>${esc(node.id)}</span>${execution ? nodeBadge(execution.state) : `<span>${labels[node.type]}</span>`}</footer>
      ${node.type !== "start" ? `<button class="wf-port input" data-action="wf-target-port" data-id="${esc(node.id)}" ${uiAttr("aria-label","{0} 输入端口","{0} input port",node.title || labels[node.type])} ${uiAttr("title", "输入", "Input")} ${!editable() ? "disabled" : ""}></button>` : ""}
      ${node.type !== "end" ? (node.type === "condition" ? ["true", "false"] : ["default"]).map((handle) => `<button class="wf-port output ${handle}" data-action="wf-source-port" data-id="${esc(node.id)}" data-handle="${handle}" aria-label="${esc(node.title || labels[node.type])} ${handle === "true" ? localLabel("是", "Yes") : handle === "false" ? localLabel("否", "No") : localLabel("输出", "Output")}${localLabel("端口"," port")}" title="${handle === "true" ? localLabel("是", "Yes") : handle === "false" ? localLabel("否", "No") : localLabel("输出", "Output")}" ${!editable() ? "disabled" : ""}></button>`).join("") : ""}</article>`;
  }
  const operators = { get eq() { return localLabel("等于", "Equals"); }, get ne() { return localLabel("不等于", "Does not equal"); }, get contains() { return localLabel("包含", "Contains"); }, get gt() { return localLabel("大于", "Greater than"); }, get ge() { return localLabel("大于等于", "Greater than or equal to"); }, get lt() { return localLabel("小于", "Less than"); }, get le() { return localLabel("小于等于", "Less than or equal to"); }, get truthy() { return localLabel("为真", "Is true"); } };
  function textField(label, field, value, { textarea = false, type = "text", hint = "" } = {}) {
    const id = `wf-config-${field}`;
    return `<label class="field">${label}${textarea ? `<textarea id="${id}" data-focus="${id}" data-wf-field="${field}">${esc(value ?? "")}</textarea>` : `<input id="${id}" data-focus="${id}" data-wf-field="${field}" type="${type}" value="${esc(value ?? "")}">`}${hint ? `<small>${hint}</small>` : ""}</label>`;
  }
  function jsonField(label, field, value) {
    return `<div class="field"><span>${esc(label)}</span>${valueEditor(value, "wf-" + field)}<small class="wf-field-error" id="wf-error-${field}" role="status">${esc(ws.errors[keyFor(selected(), field)] || "")}</small></div>`;
  }
  function inputFields(schema) {
    return `<div class="wf-input-fields">${Object.entries(schema.properties || {}).map(([key, field]) => `<div class="wf-input-field"><label class="field">${uiText("变量名称", "Variable name")}<input data-wf-schema="name" data-key="${esc(key)}" data-focus="wf-schema-${esc(key)}-name" value="${esc(key)}" required></label><label class="field">${uiText("显示名称", "Display name")}<input data-wf-schema="title" data-key="${esc(key)}" data-focus="wf-schema-${esc(key)}-title" value="${esc(field.title || "")}" ${uiAttr("placeholder", "例如：工作目标", "e.g. Task objective")}></label><label class="field">${uiText("内容类型", "Content type")}<select data-wf-schema="type" data-key="${esc(key)}">${Object.entries({ get string() { return localLabel("文本", "Text"); }, get number() { return localLabel("数字", "Number"); }, get integer() { return localLabel("整数", "Integer"); }, get boolean() { return localLabel("开关", "Boolean"); }, get array() { return localLabel("列表", "List"); }, get object() { return localLabel("字段组", "Field group"); } }).map(([type, label]) => `<option value="${type}" ${field.type === type ? "selected" : ""}>${label}</option>`).join("")}</select></label><label class="check-row"><input type="checkbox" data-wf-schema="required" data-key="${esc(key)}" ${(schema.required || []).includes(key) ? "checked" : ""}>${uiText("运行前必填", "Required to run")}</label><button class="icon-btn danger-text" data-action="wf-remove-input" data-key="${esc(key)}" ${uiAttr("title", "移除此变量", "Remove variable")} ${uiAttr("aria-label", "移除此变量", "Remove variable")}>${icon("trash")}</button></div>`).join("")}</div><button class="text-link" data-action="wf-add-input">${icon("plus")}${uiText("添加输入变量", "Add input variable")}</button><details class="wf-advanced"><summary>${uiText("输入结构高级设置", "Advanced input schema")}</summary>${jsonField(localLabel("输入结构", "Input schema"), "input_schema", schema)}</details>`;
  }
  function inspector() {
    if (ws.edge) {
      const edge = graph().edges.find((item) => item.id === ws.edge);
      return `<header><h2>${uiText("连线", "Edge")}</h2><button class="icon-btn wf-inspector-close" data-action="wf-toggle-inspector" ${uiAttr("aria-label", "关闭属性面板", "Close properties")}>${icon("close")}</button></header><div class="wf-inspector-body"><p>${esc(edge?.source)} ${icon("arrow")} ${esc(edge?.target)}</p><p class="wf-muted">${edge?.branch === "true" ? localLabel("条件为是", "If true") : edge?.branch === "false" ? localLabel("条件为否", "If false") : localLabel("前置步骤完成后继续", "Continue after predecessors finish")}</p>${editable() ? `<button class="icon-btn danger-text" data-action="wf-delete-edge" data-id="${esc(ws.edge)}" ${uiAttr("title", "删除连线", "Delete edge")} ${uiAttr("aria-label", "删除连线", "Delete edge")}>${icon("trash")}</button>` : ""}</div>`;
    }
    const node = selected();
    if (!node) return `<header><h2>${ws.mode === "history" ? localLabel("运行概览", "Run overview") : localLabel("工作流属性", "Workflow properties")}</h2></header><div class="wf-inspector-body">${ws.mode === "history" ? runOverview() : `<p class="wf-muted">${uiText("选择节点配置输入和输出。可从端口拖动连线，也可使用下方表单。", "Select a node to configure its inputs and outputs. Connect ports by dragging or use the form below.")}</p>${textField(uiText("工作流说明", "Workflow description"), "description", ws.draft.description, { textarea: true })}${connectionForm()}`}</div>`;
    const execution = ws.mode === "history" ? ws.run?.nodes.find((item) => item.node_id === node.id) : null;
    return `<header><span class="wf-node-symbol ${node.type}">${icon(symbols[node.type])}</span><h2>${labels[node.type]}</h2><button class="icon-btn wf-inspector-close" data-action="wf-toggle-inspector" ${uiAttr("aria-label", "关闭属性面板", "Close properties")}>${icon("close")}</button></header><div class="wf-inspector-body">${execution ? runNode(node, execution) : !editable() ? `<h3>${esc(node.title)}</h3>${content(node.config)}` : `${textField(uiText("节点名称", "Node name"), "title", node.title)}${configPanel(node)}${variables(node)}${connections(node)}<details class="wf-advanced"><summary>${uiText("位置与连接", "Position and connections")}</summary><p class="wf-node-id">${uiText("节点标识 · ", "Node ID · ")}${esc(node.id)}</p><div class="form-grid">${textField("X", "x", node.position.x, { type: "number" })}${textField("Y", "y", node.position.y, { type: "number" })}</div>${connectionForm(node)}</details><div class="wf-node-actions"><button class="btn small" data-action="wf-duplicate" ${node.type === "start" ? "disabled" : ""}>${uiText("复制节点", "Duplicate node")}</button><button class="icon-btn danger-text" data-action="wf-delete-node" ${uiAttr("title", "删除节点", "Delete node")} ${uiAttr("aria-label", "删除节点", "Delete node")}>${icon("trash")}</button></div>`}</div>`;
  }
  function configPanel(node) {
    const config=node.config, schema=ws.types.find(type=>type.type===node.type)?.config_schema;
    if(!schema) return `<p class="wf-field-error">${uiText("节点配置结构尚未加载。", "Node configuration schema has not loaded.")}</p>`;
    const fields=Object.entries(schema.properties||{}).map(([field,raw])=>{
      if(node.type==="start" && field==="input_schema")return inputFields(config.input_schema);
      const spec=resolveSchema(raw,schema), title=({task:localLabel("请 Agent 完成什么", "What should the Agent accomplish?"),handoff:localLabel("交给下一步的内容", "Output for the next step"),item_key:localLabel("每项的唯一标识", "Unique item key"),item_label:localLabel("每项的显示名称", "Item display name"),items:localLabel("待处理的列表", "List to process"),input:localLabel("交给 Agent 的资料", "Agent input"),outcome:localLabel("何时进入下一步", "When to continue"),left:localLabel("待判断的值", "Value to evaluate"),right:localLabel("比较目标", "Comparison target"),operator:localLabel("判断方式", "Operator"),value:localLabel("生成的内容", "Generated content"),name:localLabel("函数名称", "Function name"),arguments:localLabel("函数参数", "Function arguments"),workflow_id:localLabel("要运行的工作流", "Workflow to run"),inputs:localLabel("传入的资料", "Input data"),outputs:localLabel("最终交付内容", "Final output"),prompt:localLabel("需要回复的问题", "Question to answer"),policy:localLabel("Agent 执行设置", "Agent execution settings")})[field]||fieldLabels[field]||spec.title||field;
      if(node.type==="wait"&&field==="mode")return `<label class="field">${uiText("由谁回复", "Respondent")}<select data-wf-field="mode"><option value="human" ${config.mode!=="agent"?"selected":""} ${uiOption("请求用户输入", "Request user input")}>${localLabel("请求用户输入", "Request user input")}</option><option value="agent" ${config.mode==="agent"?"selected":""} ${uiOption("等待 Agent 回复", "Wait for an Agent reply")}>${localLabel("等待 Agent 回复", "Wait for an Agent reply")}</option></select></label>`;
      if(node.type==="wait"&&field==="recipient_consumer_id")return config.mode==="agent"?`<details class="wf-advanced" open><summary>${uiText("指定回复方", "Specify respondent")}</summary>${textField(uiText("外部 Agent 会话标识", "External Agent conversation ID"),field,config[field],{hint:localLabel("由外部 Agent 启动时，默认等它回复。从此页面运行时，请填写外部 Agent 提供的会话标识。", "When started by an external Agent, the workflow waits for its reply by default. When running here, enter the conversation ID from the external Agent.")})}</details>`:"";
      if(field==="agent_id") return `<label class="field">${uiText("执行 Agent", "Executing Agent")}<select data-wf-field="agent_id"><option value="" ${uiOption("选择当前项目的 Agent", "Select an Agent in this project")}>${localLabel("选择当前项目的 Agent", "Select an Agent in this project")}</option>${state.agents.map(agent=>`<option value="${esc(agent.id)}" ${config.agent_id===agent.id?"selected":""}>${esc(agent.name)}</option>`).join("")}</select></label>${config.agent_id?`<button class="text-link" data-action="wf-open-agent" data-id="${esc(config.agent_id)}">${uiText("查看 Agent 架构","View agent architecture")} ${icon("arrow")}</button>`:""}`;
      if(spec.enum)return `<label class="field">${esc(title)}<select data-wf-field="${esc(field)}">${spec.enum.map(value=>`<option value="${esc(value)}" ${config[field]===value?"selected":""}>${esc(field==="operator"?operators[value]:({all_succeeded:localLabel("所有项目都成功后", "When all items succeed"),all_settled:localLabel("所有项目都结束后", "When all items finish")})[value]||value)}</option>`).join("")}</select></label>`;
      if(spec.type==="string")return textField(title,field,config[field],{textarea:["prompt","task","handoff"].includes(field)});
      if(["integer","number"].includes(spec.type))return textField(title,field,config[field],{type:"number"});
      return field==="policy"?`<details class="wf-advanced"><summary>${esc(title)}</summary>${jsonField(localLabel("执行规则", "Execution rules"),field,config[field])}</details>`:jsonField(title,field,config[field]);
    }).join("");
    const help={
      agent:localLabel("写清任务目标和下一步需要收到的结果。需要引用前一步的资料时，展开“可用变量”。", "Describe the objective and expected output. To reference earlier steps, expand \"Available variables\"."),
      map:localLabel("列表里的每一项会单独交给 Agent。用显示名称辨认各项，用唯一标识在重复执行时对应同一项。", "Each list item is sent separately to the Agent.. Use display names for identification and unique keys to match items across runs."),
      condition:localLabel("判断成立时沿“是”继续，否则沿“否”继续。可以从可用变量中选择要比较的值。", "If true, follow \"Yes\"; otherwise follow \"No\". Select a value from the available variables."),
      start:localLabel("这里定义用户启动工作流时要填写的资料。勾选必填后，用户需要提供该项才能开始。", "Define what users enter to start this workflow. Required fields must be filled before starting."),
      template:localLabel("组合文字和前面步骤的结果，生成下一步可使用的内容。", "Combine text and earlier results for the next step."),
      function:localLabel("选择宿主已登记的函数，填写该函数需要的参数。", "Choose a registered host function and enter its arguments."),
      subgraph:localLabel("运行另一个工作流，把这里指定的资料交给它。", "Run another workflow with the specified input."),
      wait:localLabel("选择由谁回复，并填写具体问题。收到答复后，工作流从这一步继续。", "Choose a respondent and enter a question. The workflow resumes here when a reply arrives."),
      end:localLabel("选择本次运行完成时交付给用户的内容。", "Choose the output to deliver when the run completes.")
    };
    const guidance=`<details class="wf-advanced"><summary>${uiText("如何设置此步骤", "Configure this step")}</summary><p class="form-hint">${help[node.type]}</p></details>`;
    return fields + guidance + (node.type==="start" ? `<label class="field">${uiText("分支失败时", "On branch failure")}<select data-wf-field="failure_policy"><option value="fail_fast" ${graph().failure_policy!=="collect_independent"?"selected":""} ${uiOption("停止本次运行", "Stop this run")}>${localLabel("停止本次运行", "Stop this run")}</option><option value="collect_independent" ${graph().failure_policy==="collect_independent"?"selected":""} ${uiOption("继续独立分支，保留各自结果", "Continue independent branches and keep their results")}>${localLabel("继续独立分支，保留各自结果", "Continue independent branches and keep their results")}</option></select></label><details class="wf-advanced"><summary>${uiText("运行预算与步数", "Run budget and step limit")}</summary>${textField(uiText("图步数上限", "Maximum graph steps"),"max_steps",graph().max_steps??512,{type:"number"})}${jsonField(localLabel("根预算", "Root budget"),"budget",graph().budget||{})}</details>` : `<label class="field">${uiText("前置节点汇合", "Join predecessors")}<select data-wf-field="join"><option value="all" ${node.join!=="any"?"selected":""} ${uiOption("全部前置完成", "Wait for all predecessors")}>${localLabel("全部前置完成", "Wait for all predecessors")}</option><option value="any" ${node.join==="any"?"selected":""} ${uiOption("任一分支到达", "When any branch arrives")}>${localLabel("任一分支到达", "When any branch arrives")}</option></select></label>`);
  }
  function variables(node) {
    const upstream = new Set(), pending = [node.id];
    while (pending.length) {
      const current = pending.pop();
      for (const edge of graph().edges.filter((item) => item.target === current)) if (!upstream.has(edge.source)) { upstream.add(edge.source); pending.push(edge.source); }
    }
    const start = graph().nodes.find((item) => item.type === "start");
    const names = Object.keys(start?.config.input_schema?.properties || {});
    const refs = ["inputs", ...((names.length ? names : ["input"]).map((name) => "inputs." + name)),
      ...graph().nodes.filter((item) => upstream.has(item.id)).map((item) => `nodes.${item.id}${item.type === "agent" ? ".text" : item.type === "condition" ? ".value" : item.type === "map" ? ".outputs" : ""}`)];
    if (node.type === "map") refs.push("item", "index");
    return `<details class="wf-variables"><summary>${uiText("可用变量 ", "Available variables ")}<span>${refs.length}</span></summary><p class="form-hint">${uiText("点击变量，插入当前输入框。", "Click a variable to insert it into the current field.")}</p>${refs.map((ref) => `<button class="wf-variable" data-action="wf-insert-variable" data-ref="${esc(ref)}">${esc(ref)}</button>`).join("")}</details>`;
  }
  function connections(node) {
    const edges = graph().edges.filter((edge) => edge.source === node.id || edge.target === node.id);
    return `<div class="wf-connections"><h3>${uiText("连接 ", "Connections ")}<span>${edges.length}</span></h3>${edges.map((edge) => `<div><span>${esc(edge.source)} → ${esc(edge.target)}${edge.branch === "true" ? localLabel(" · 是", " · Yes") : edge.branch === "false" ? localLabel(" · 否", " · No") : ""}</span><button class="icon-btn danger-text" data-action="wf-delete-edge" data-id="${esc(edge.id)}" ${uiAttr("aria-label","删除 {0} 到 {1} 的连线","Delete edge from {0} to {1}",edge.source,edge.target)} ${uiAttr("title", "删除连线", "Delete edge")}>${icon("trash")}</button></div>`).join("") || `<p class="form-hint">${uiText("还没有连接。", "No connections yet.")}</p>`}</div>`;
  }
  function connectionForm(node) {
    const current = graph();
    return `<div class="wf-link-form"><label class="field">${uiText("从节点", "Source node")}<select id="wf-link-source" ${uiAttr("aria-label", "连线起点", "Edge source")}>${current.nodes.filter((item) => item.type !== "end").map((item) => `<option value="${esc(item.id)}" ${item.id === node?.id ? "selected" : ""}>${esc(item.title || item.id)}</option>`).join("")}</select></label><label class="field">${uiText("输出端口", "Output port")}<select id="wf-link-handle" ${uiAttr("aria-label", "输出端口", "Output port")}><option value="default" ${uiOption("默认输出", "Default output")}>${localLabel("默认输出", "Default output")}</option><option value="true" ${node?.type === "condition" ? "selected" : ""} ${uiOption("是", "Yes")}>${localLabel("是", "Yes")}</option><option value="false" ${uiOption("否", "No")}>${localLabel("否", "No")}</option></select></label><label class="field">${uiText("到节点", "Target node")}<select id="wf-link-target" ${uiAttr("aria-label", "连线终点", "Edge target")}>${current.nodes.filter((item) => item.type !== "start").map((item) => `<option value="${esc(item.id)}">${esc(item.title || item.id)}</option>`).join("")}</select></label><button class="btn small" data-action="wf-connect">${icon("plus")}${uiText("添加连线", "Add edge")}</button></div>`;
  }
  function validation() {
    const report = ws.validation;
    const issues = [...report.errors, ...report.warnings];
    return `<div class="wf-validation ${report.valid ? "valid" : "error"}" role="status"><div>${icon(report.valid ? "check" : "shield")}<strong>${report.valid ? localLabel("校验通过", "Validation passed") : `${report.errors.length}${localLabel(" 项需要调整", " issues to resolve")}`}</strong><button class="icon-btn" data-action="wf-dismiss-validation" ${uiAttr("aria-label", "收起校验结果", "Collapse validation results")}>${icon("close")}</button></div>${issues.length ? `<ul>${issues.map((issue) => `<li><button data-action="wf-select-issue" data-id="${esc(issue.node_id || "")}" data-edge="${esc(issue.edge_id || "")}">${esc(issue.message)}</button></li>`).join("")}</ul>` : ''}</div>`;
  }
  function runOverview() {
    const run = ws.run;
    if (!run) return `<p class="wf-muted">${uiText("选择一条运行记录查看详情。", "Select a run to see its details.")}</p>`;
    return `${badge(run.state)}<p class="wf-muted">r${run.revision} · ${date(run.created_at)}</p>${run.error ? `<p class="wf-field-error">${esc(run.error.safe_message)}</p>` : ""}${run.error?.code==="EXECUTION_STEP_LIMIT"?`<button class="btn" data-action="wf-resume-limit">${uiText("调整步数并继续", "Adjust steps and continue")}</button>`:""}${run.summary_markdown ? `<div class="markdown">${markdown(run.summary_markdown)}</div>` : ""}<h3>${uiText("节点进度", "Node progress")}</h3><div class="wf-run-node-list">${run.nodes.map((node) => `<button data-action="wf-select-node" data-id="${esc(node.node_id)}"><span>${esc(node.title)}</span>${nodeBadge(node.state)}</button>`).join("")}</div>`;
  }
  function runNode(node, execution) {
    const wait=ws.run.wait?.interrupts?.find(value=>value.node_id===node.id);
    const interrupt=wait?.kind==="input"?wait:null;
    const waiting=interrupt?.mode==="agent"?localLabel("等待回复中", "Waiting for a reply"):interrupt?.prompt || (wait?.kind==="runs"?localLabel("等待子任务完成", "Waiting for child tasks"):wait?.kind==="workflows"?localLabel("等待子工作流完成", "Waiting for child workflows"):"");
    const branch=execution.reference?.branch;
    const sources=(execution.instances||[]).map(item=>{
      const fields=[[localLabel("实例", "Instance"),item.id],["Agent",item.agent_id],[localLabel("所属主实例", "Parent instance"),item.parent_instance_id],[localLabel("成员标识", "Member ID"),item.item_key]];
      return `<details class="wf-advanced"><summary>${esc(workflowInstanceTitle(item))} · ${item.parent_instance_id?localLabel("助手", "Assistant"):localLabel("主实例", "Primary instance")}</summary><dl class="v2-kv">${fields.filter(([,value])=>value!=null).map(([label,value])=>`<dt>${label}</dt><dd>${esc(value)}</dd>`).join("")}</dl>${item.active_run_id?`<button class="text-link" data-action="wf-resume-node" data-id="${esc(node.id)}" data-run-id="${esc(item.active_run_id)}">${uiText("查看运行与等待", "View runs and waits")}</button>`:""}</details>`;
    }).join("");
    const members=(execution.members||[]).map(member=>`<div class="wf-instance"><strong>#${member.ordinal+1}</strong> ${badge(member.state)}${member.error?`<p class="wf-field-error">${esc(member.error.safe_message||member.error.code)}</p>`:""}${member.run_id?`<button class="btn small" data-action="wf-resume-node" data-id="${esc(node.id)}" data-run-id="${esc(member.run_id)}">${uiText("查看等待", "View wait")}</button>`:""}</div>`).join("");
    return `<h3>${esc(node.title||node.id)}</h3>${nodeBadge(execution.state)}${execution.error?`<p class="wf-field-error">${esc(execution.error.safe_message||execution.error.code)}</p>`:""}${waiting?`<p>${esc(waiting)}</p>`:""}${branch?`<p>${uiText("条件结果 · ", "Condition result · ")}${branch==="true"?localLabel("是", "Yes"):localLabel("否", "No")}</p>`:""}${execution.iteration>0?`<p>${uiText("第 ", "Round ")}${esc(execution.iteration)}${uiText(" 轮", " ")}</p>`:""}${members}${["agent","map"].includes(node.type)?`<section><h3>${uiText("节点实例 · ", "Node instances · ")}${esc(execution.instance_count??0)}</h3>${sources}${execution.instance_count>0&&execution.instancesCursor!==null?`<button class="text-link" data-action="wf-node-instances" data-id="${esc(node.id)}">${execution.instances?localLabel("更多实例", "More instances"):localLabel("查看实例", "View instance")}</button>`:""}</section>`:""}${execution.membersCursor!=null?`<button class="text-link" data-action="wf-more-members" data-id="${esc(node.id)}">${uiText("更多并行实例", "More parallel instances")}</button>`:""}${interrupt?.mode==="human"||execution.reference?.kind==="run"?`<button class="text-link" data-action="wf-resume-node" data-id="${esc(node.id)}">${interrupt?localLabel("提供输入并继续", "Provide input and continue"):localLabel("查看运行与等待", "View runs and waits")}</button>`:""}${execution.state==="UNCERTAIN"?`<p class="wf-notice error">${uiText("需先核对原动作回执与外部结果。", "Verify the original receipt and external result first.")}</p>`:""}<details class="wf-advanced"><summary>${uiText("节点配置", "Node configuration")}</summary>${content(node.config)}</details><details class="wf-advanced"><summary>${uiText("节点输出", "Node output")}</summary>${!execution.step_id?localLabel("尚无节点输出", "No node output yet"):execution.outputLoaded?content(execution.output):`<button class="text-link" data-action="wf-read-result" data-id="${esc(node.id)}">${uiText("读取该节点结果", "Load node result")}</button>`}</details>${["FAILED","UNCERTAIN"].includes(execution.state)?`<button class="btn small" data-action="wf-repair-node" data-id="${esc(node.id)}">${uiText("沿原节点继续", "Resume this node")}</button>`:""}<button class="text-link" data-action="wf-run-overview">${uiText("查看运行概览 ", "View run overview ")}${icon("arrow")}</button>`;
  }
  async function inspectNode(identity, append=false) {
    const current=ws, run=ws.run, execution=run?.nodes.find(node=>node.node_id===identity);
    if(!execution?.step_id)return;
    const metadata=await call("node_result",{workflow_run_id:run.id,node_id:identity,step_id:execution.step_id,metadata_only:true});
    if(ws!==current||ws.run!==run)return;
    Object.assign(execution,{reference:metadata.reference,version:metadata.version});
    if(metadata.reference?.kind==="map"){
      const page=await call("members",{workflow_run_id:run.id,node_id:identity,step_id:execution.step_id,version:metadata.version,...(append?{cursor:execution.membersCursor}:{})});
      if(ws!==current||ws.run!==run)return;
      execution.members=[...(append?execution.members||[]:[]),...page.items.map(member=>({...member,state:runView(member).state}))];execution.membersCursor=page.cursor;
    }
    if(ws.selected===identity)render();
  }
  function dialog() {
    if (!ws.dialog) return "";
    if (ws.dialog.type === "delete") return `<div class="wf-dialog-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="wf-dialog-title"><header><h2 id="wf-dialog-title">${uiText("删除工作流？", "Delete workflow?")}</h2><button class="icon-btn" data-action="wf-close-dialog" ${uiAttr("aria-label", "关闭删除确认", "Close deletion confirmation")} ${ws.dialog.pending ? "disabled" : ""}>${icon("close")}</button></header><div class="modal-content"><p>“${esc(ws.dialog.name)}${uiText("”将移入工作流回收站。", "\" will move to workflow trash.")}</p><p class="form-hint">${uiText("画布和运行记录保留，可从项目工作流右上角的回收站恢复。未完成或待核对的运行会阻止删除。", "The canvas and run history can be restored from project workflow trash. Active runs and runs awaiting review prevent deletion.")}</p>${ws.dialog.dirty ? `<p class="form-hint">${uiText("当前未保存的修改将一并丢弃。", "Unsaved changes will be discarded.")}</p>` : ""}</div><footer><button class="btn" id="wf-delete-cancel" data-action="wf-close-dialog" ${ws.dialog.pending ? "disabled" : ""}>${uiText("取消", "Cancel")}</button><button class="icon-btn danger-text" data-action="wf-confirm-delete" ${ws.dialog.pending ? "disabled" : ""} ${uiAttr("title", "确认删除工作流", "Confirm deletion")} ${uiAttr("aria-label", "确认删除工作流", "Confirm deletion")}>${icon("trash")}</button></footer></section></div>`;
    if(ws.dialog.type==="child"){
      const {child,reply}=ws.dialog, kind=child.wait?.kind;
      const actionable=child.state==="waiting"&&kind==="confirmation";
      const prompt=child.wait?.mode==="agent"?localLabel("等待回复中", "Waiting for a reply"):child.wait?.prompt || (child.wait?.kind==="runs"?localLabel("等待子任务完成。", "Waiting for child tasks."):"");
      return `<div class="wf-dialog-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="wf-dialog-title"><header><h2 id="wf-dialog-title">${uiText("实例运行 · ", "Instance run · ")}${esc(statusText(runView(child).state))}</h2></header><div class="modal-content"><p>${esc(prompt || (child.state==="needs_review"?"":localLabel("当前运行没有等待回复。", "This run has no pending replies.")))}</p>${child.state==="needs_review"?`<p>${uiText("请先核对原动作回执及外部结果。", "Verify the original receipt and external result first.")}</p>`:""}${child.error?`<p class="wf-field-error">${esc(child.error.safe_message||child.error.code)}</p>`:""}${actionable?`<label class="field">${kind==="confirmation"?localLabel("核对说明（可选）", "Review notes (optional)"):localLabel("回复", " reply")}<textarea id="wf-child-reply" rows="4">${esc(reply)}</textarea></label>`:""}</div><footer><button class="btn" data-action="wf-close-dialog">${uiText("关闭", "Close")}</button>${actionable?`<button class="btn primary" data-action="wf-confirm-child">${kind==="confirmation"?localLabel("已核对，继续运行", "Reviewed, continue run"):localLabel("回复并继续", "Reply and continue")}</button>`:""}</footer></section></div>`;
    }
    const resume = ws.dialog.type === "resume";
    return `<div class="wf-dialog-backdrop"><section class="modal" role="dialog" aria-modal="true" aria-labelledby="wf-dialog-title"><header><h2 id="wf-dialog-title">${resume ? localLabel("继续等待的节点", "Resume waiting node") : localLabel("运行工作流", "Run workflow")}</h2><button class="icon-btn" data-action="wf-close-dialog" ${uiAttr("aria-label", "关闭运行面板", "Close run panel")}>${icon("close")}</button></header><div class="modal-content"><p>${resume ? localLabel("填写真实输入，继续当前节点。", "Provide input to resume this node.") : `${esc(ws.draft.name)} · r${ws.draft.revision}`}</p><div class="field"><span>${resume ? localLabel("补充信息", "Additional information") : localLabel("运行输入", "Run input")}</span>${valueEditor(resume ? { input: JSON.parse(ws.dialog.input).input || "" } : JSON.parse(ws.dialog.input), "wf-run-inputs", resume ? { type: "object", properties: { input: { type: "string", get title() { return localLabel("补充信息", "Additional information"); } } }, required: ["input"] } : ws.draft.graph.nodes.find(node => node.type === "start")?.config.input_schema)}</div>${resume?`<label class="field">${uiText("本次图执行步数上限（可选）", "Graph step limit (optional)")}<input id="wf-resume-max-steps" type="number" min="1" max="100000" step="1" ${uiAttr("placeholder", "沿用最近有效值", "Use the latest effective value")}></label>`:""}${!resume ? `<details class="wf-advanced"><summary>${uiText("输入说明", "Input details")}</summary>${schemaView(ws.draft.graph.nodes.find(node => node.type === "start")?.config.input_schema)}</details>` : ""}${ws.validation?.warnings.map((issue) => `<p class="form-hint">${esc(issue.message)}</p>`).join("") || ""}<p class="form-hint">${resume ? localLabel("沿原等待与动作回执继续；已完成的节点不会重新执行。", "Continue from the existing wait and action receipts. Completed nodes keep their results.") : localLabel("运行保留固定版本；每次运行使用独立工作空间。相关工作共用本次根预算。", "Each run uses a fixed revision and its own workspace. Related work shares this root budget.")}</p></div><footer><button class="btn" data-action="wf-close-dialog">${uiText("取消", "Cancel")}</button><button class="btn primary" data-action="${resume ? "wf-confirm-resume" : "wf-confirm-run"}">${icon("arrow")}${resume ? localLabel("继续执行", "Continue execution") : localLabel("开始运行", "Start run")}</button></footer></section></div>`;
  }

  async function save() {
    if (!ws.draft || !editable()) return;
    if (Object.values(ws.errors).some(Boolean)) throw new Error(localLabel("请先修复节点参数中的 字段错误。", "Fix the node parameter field errors first."));
    if (!ws.dirty) return ws.draft;
    const current = ws, draft = ws.draft, before = json(snapshot());
    try {
      const saved = await call("update", { workflow_id: draft.id, expected_revision: draft.revision,
        name: draft.name, description: draft.description, graph: draft.graph });
      current.items = current.items.map((item) => item.id === saved.id ? saved : item);
      if (ws === current && ws.draft?.id === saved.id) {
        const changedWhileSaving = json(snapshot()) !== before;
        if (!changedWhileSaving) { ws.draft = clone(saved); ws.dirty = false; ws.errors = {}; }
        else ws.draft.revision = saved.revision;
        ws.validation = changedWhileSaving ? null : saved.validation;
        ws.conflict = false;
        stash();
        render();
      } else {
        const buffer = current.buffers.get(saved.id);
        if (buffer) { buffer.draft.revision = saved.revision; buffer.dirty = true; }
      }
      return saved;
    } catch (error) {
      if (ws === current && ws.draft?.id === draft.id && error.code === "REVISION_CONFLICT") { ws.conflict = true; render(); }
      throw error;
    }
  }

  function seedGraph() {
    return { format_version: 2, nodes: [
      { id: "start", type: "start", get title() { return localLabel("开始", "Start"); }, position: { x: 60, y: 160 }, config: { input_schema: { type: "object", properties: { input: { type: "string", get title() { return localLabel("工作目标", "Task objective"); } } }, required: ["input"] } } },
      { id: "end", type: "end", get title() { return localLabel("结束", "End"); }, position: { x: 420, y: 160 }, config: { outputs: { text: "{{inputs.input}}" } } },
    ], edges: [{ id: "start-end", source: "start", target: "end", branch: "default" }], viewport: { x: 0, y: 0, zoom: 1 } };
  }
  async function create(imported = null) {
    if (!ws.projectId) throw new Error(localLabel("请先选择一个项目。", "Select a project first."));
    const current = ws;
    if (!ws.pendingCreate) ws.pendingCreate = { project_id: ws.projectId, name: imported?.name || localLabel("未命名工作流", "Untitled workflow"),
      description: imported?.description || "", graph: imported?.graph || seedGraph(), workflow_id: "workflow-" + idempotency() };
    let value;
    try { value = await call("create", ws.pendingCreate); }
    catch (error) { if (["INVALID_REQUEST", "PROJECT_MISMATCH", "PROJECT_CLOSED"].includes(error.code)) current.pendingCreate = null; throw error; }
    current.pendingCreate = null;
    if (current !== ws) return;
    const wasDeletedView = ws.deletedOnly;
    if (wasDeletedView) { ws.deletedOnly = false; ws.items = []; }
    if (!ws.items.some((item) => item.id === value.id)) ws.items.push(value);
    use(value);
    render();
    if (wasDeletedView) await load(ws.projectId, true);
    $("#wf-name")?.focus();
    $("#wf-name")?.select();
  }
  async function history(append = false) {
    const current = ws, identity = ws.draft.id;
    const page = await call("list_runs", { workflow_id: identity, ...(append ? { cursor: ws.runCursor } : {}) });
    if (ws !== current || ws.draft?.id !== identity) return;
    ws.runs = orderedRuns(append ? [...new Map([...ws.runs, ...page.items].map(run => [run.id, run])).values()] : page.items);
    ws.runCursor = page.cursor;
    ws.runsMore = page.has_more;
    if (!ws.run && ws.runs.length) await selectRun(ws.runs[0].id);
    else render();
  }
  async function selectRun(identity) {
    const current = ws, workflowId = ws.draft.id, selection = ++ws.selectionEpoch;
    const run = await call("inspect", { workflow_run_id: identity });
    if (ws !== current || ws.draft?.id !== workflowId || selection !== ws.selectionEpoch) return;
    ws.run = run;
    if(!ws.runs.some(item=>item.id===run.id))ws.runs.push(run);
    ws.mode = "history";
    ws.selected = null;
    ws.edge = null;
    ws.runView = null;
    ws.needsFit = true;
    render();
  }
  async function refreshLive() {
    if (!ws.loaded || state.route !== "workflows") return;
    const current = ws, workflowId = ws.draft?.id, runId = ws.run?.id;
    const [activity, page, run] = await Promise.all([
      call("activity", { project_id: ws.projectId }),
      workflowId ? call("list_runs", { workflow_id: workflowId }) : null,
      runId ? call("inspect", { workflow_run_id: runId }) : null,
    ]);
    if (ws !== current) return;
    ws.activity = activity;
    if (ws.draft?.id === workflowId && page) {
      ws.runs = orderedRuns([...new Map([...ws.runs, ...page.items].map(item => [item.id, item])).values()]);
      if (!ws.run && ws.mode === "history" && ws.runs.length) await selectRun(ws.runs[0].id);
    }
    if (run && ws.run?.id === runId) {
      const previous=ws.run.nodes.find(node=>node.node_id===ws.selected);
      const next=run.nodes.find(node=>node.node_id===ws.selected);
      if(next && previous?.instances){
        next.instances=previous.instances;
        next.instancesCursor=previous.instancesCursor;
        if(previous.instancesCursor===null && previous.instance_count!==next.instance_count){
          delete next.instances;
          delete next.instancesCursor;
        }
      }
      ws.run = run;
      if(ws.selected)await inspectNode(ws.selected);
    }
    if (!drag && !ws.dialog) render();
  }
  function scheduleRunRefresh() {
    if (ws.timer) return;
    const current = ws;
    ws.timer = setTimeout(() => {
      current.timer = null;
      if (ws === current) refreshLive().catch(error => toast(error.message, true));
    }, 80);
  }
  function connect(source, target, handle) {
    if (!editable()) return;
    const error = canConnect(ws.draft.graph, source, target, handle);
    if (error) throw new Error(error);
    if (ws.draft.graph.edges.length >= 512) throw new Error(localLabel("每个工作流最多 512 条连线。", "Workflow limit: 512 edges."));
    remember();
    ws.draft.graph.edges.push({ id: "edge-" + idempotency(), source, target, branch: handle });
    ws.linking = null;
    ws.selected = target;
    ws.edge = null;
    dirty();
    render();
  }
  function nodeIdentity(kind) {
    let index = 1;
    while (ws.draft.graph.nodes.some((node) => node.id === `${kind}_${index}`)) index++;
    return `${kind}_${index}`;
  }
  function viewport() {
    return ws.mode === "history" && ws.run ? ws.runView || ws.run.graph.viewport : ws.draft?.graph.viewport;
  }
  function setViewport(value) {
    if (ws.mode === "history") ws.runView = value;
    else if (ws.draft) ws.draft.graph.viewport = value;
    const world = $("#wf-world");
    if (world) world.classList?.toggle("compact-nodes",value.zoom<.5);
    if (world) world.style.transform = `translate(${value.x}px,${value.y}px) scale(${value.zoom})`;
    if ($("#wf-zoom-label")) $("#wf-zoom-label").textContent = Math.round(value.zoom * 100) + "%";
  }
  function fit() {
    const canvas = $("#wf-canvas");
    if (canvas && graph()) setViewport(fitViewport(graph(), canvas.clientWidth, canvas.clientHeight));
  }
  function zoom(factor, x = null, y = null) {
    const canvas = $("#wf-canvas"), view = viewport();
    if (!canvas || !view) return;
    const cx = x ?? canvas.clientWidth / 2, cy = y ?? canvas.clientHeight / 2;
    const scale = clampZoom(view.zoom * factor);
    setViewport({ x: cx - (cx - view.x) * scale / view.zoom, y: cy - (cy - view.y) * scale / view.zoom, zoom: scale });
  }
  function download() {
    const value = { format: "oea.workflow", version: 2, name: ws.draft.name, description: ws.draft.description, graph: ws.draft.graph };
    const url = URL.createObjectURL(new Blob([json(value)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = (ws.draft.name.replace(/[<>:"/\\|?*]/g, "_") || "workflow") + ".json";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function action(name, element) {
    const id = element.dataset.id;
    if(name==="wf-library"){ws.library=!ws.library;render();return;}
    if(name==="wf-neighbors"){ws.neighbors=!ws.neighbors;syncNeighbors();return;}
    if(name==="wf-open"||name==="wf-new")ws.library=false;
    if (name === "wf-check-engine") return load(state.project?.id, true);
    if (name === "wf-new") return create();
    if (name === "wf-open") {
      const current = ws, value = await call("get", { workflow_id: id });
      if (ws === current && value.project_id === ws.projectId) { use(value); render(); if (ws.activity.some(item => item.workflow_id === id && item.active_count)) await history(); }
      return;
    }
    if (name === "wf-more") {
      const current = ws, page = await call("list", { project_id: ws.projectId, cursor: ws.cursor, include_archived: ws.archived, ...(ws.deletedOnly ? { deleted_only: true } : {}) });
      if (current !== ws) return;
      ws.items.push(...page.items.filter((item) => !ws.items.some((old) => old.id === item.id)));
      ws.cursor = page.cursor; ws.more = page.has_more; render(); return;
    }
    if (name === "wf-archived" || name === "wf-trash") {
      stash();
      if (name === "wf-trash") ws.deletedOnly = !ws.deletedOnly;
      else { ws.archived = !ws.archived; ws.deletedOnly = false; }
      clearEditor();
      return load(ws.projectId, true);
    }
    if (name === "wf-delete") {
      ws.dialog = { type: "delete", workflowId: ws.draft.id, name: ws.draft.name, dirty: ws.dirty };
      ws.dialogFocused = false; render(); return;
    }
    if (name === "wf-confirm-delete") {
      const current = ws, modal = ws.dialog;
      if (modal?.type !== "delete" || modal.pending) return;
      modal.pending = true; render();
      try {
        await call("remove", { workflow_id: modal.workflowId, expected_revision: ws.draft.revision, confirmed: true });
        current.buffers.delete(modal.workflowId);
        current.pendingRuns.delete(modal.workflowId);
        current.items = current.items.filter((item) => item.id !== modal.workflowId);
        if (current.draft?.id === modal.workflowId) clearEditor(current);
        if (ws !== current) return;
        ws.dialog = null;
        await load(ws.projectId, true);
        toast(localLabel("工作流已移入回收站", "Workflow moved to trash"));
      } catch (error) {
        if (error.code === "METHOD_NOT_FOUND") throw new Error(localLabel("请重启平台服务并重连控制 MCP，以加载工作流删除能力。", "Restart the platform and reconnect the control MCP, to enable workflow deletion."));
        throw error;
      } finally {
        modal.pending = false;
        if (ws === current) render();
      }
      return;
    }
    if (name === "wf-restore") {
      const current = ws, identity = ws.draft.id;
      const value = await call("restore", { workflow_id: identity, expected_revision: ws.draft.revision });
      current.buffers.delete(identity);
      if (current !== ws) return;
      ws.deletedOnly = false;
      clearEditor(); use(value);
      await load(ws.projectId, true);
      toast(localLabel("工作流已恢复", "Workflow restored")); return;
    }
    if (name === "wf-save") { await save(); toast(localLabel("工作流已保存", "Workflow saved")); return; }
    if (name === "wf-reload") {
      const current = ws, identity = ws.draft.id, saved = await call("get", { workflow_id: identity });
      if (ws !== current || ws.draft?.id !== identity) return;
      ws.backup = snapshot(); ws.buffers.delete(saved.id); ws.dirty = false; use(saved); render(); return;
    }
    if (name === "wf-export") { download(); return; }
    if (name === "wf-import") { $("#wf-import-file")?.click(); return; }
    if (name === "wf-archive") {
      if (ws.dirty && ws.mode !== "canvas") throw new Error(localLabel("请先返回画布保存修改，再归档。", "Return to the canvas and save changes before archiving."));
      if (editable() && ws.dirty) await save();
      const saved = await call("set_archived", { workflow_id: ws.draft.id, expected_revision: ws.draft.revision, archived: ws.draft.state !== "ARCHIVED" });
      ws.draft = clone(saved); ws.dirty = false; ws.buffers.delete(saved.id);
      return load(ws.projectId, true);
    }
    if (name === "wf-mode") {
      ws.mode = element.dataset.mode; ws.edge = null; ws.linking = null;
      if (ws.mode === "history") { ws.selected = null; render(); await history(); }
      else { ws.selected = ws.draft.graph.nodes[0]?.id; render(); }
      return;
    }
    if (name === "wf-validate" || name === "wf-run") {
      if (Object.values(ws.errors).some(Boolean)) throw new Error(localLabel("请先修复节点参数中的 字段错误。", "Fix the node parameter field errors first."));
      const current = ws, draftId = ws.draft.id;
      if (name === "wf-run") await save();
      if (current !== ws || ws.draft.id !== draftId) return;
      if (name === "wf-run" && ws.dirty) throw new Error(localLabel("保存期间有新的修改，请保存后再运行。", "Changes were made during saving. Save again before running."));
      const report = await call("validate", { project_id: ws.projectId, graph: ws.draft.graph });
      if (current !== ws || ws.draft.id !== draftId) return;
      ws.validation = report;
      if (name === "wf-run" && ws.validation.valid) {
        const schema = ws.draft.graph.nodes.find(node => node.type === "start")?.config.input_schema || {};
        const previous = JSON.parse(ws.runInput);
        const inputs = { ...schemaDefaults(schema), ...Object.fromEntries(Object.entries(previous).filter(([key]) => schema.additionalProperties !== false || key in (schema.properties || {}))) };
        const pending = ws.pendingRuns.get(draftId);
        ws.dialog = { type: "run", input: json(inputs), key: idempotency() };
        ws.dialogFocused = false;
      }
      render(); return;
    }
    if (name === "wf-dismiss-validation") { ws.validation = null; render(); return; }
    if (name === "wf-select-issue") { ws.selected = id || null; ws.edge = element.dataset.edge || null; ws.inspector = true; render(); return; }
    if (name === "wf-close-dialog") { if (!ws.dialog?.pending) { ws.dialog = null; render(); } return; }
    if (name === "wf-confirm-run") {
      const inputs = readEditor(document.querySelector('[data-value-editor="wf-run-inputs"]'));
      ws.dialog.input = json(inputs);
      if (!inputs || typeof inputs !== "object" || Array.isArray(inputs)) throw new Error(localLabel("运行输入须为 JSON 对象。", "Run input must be a JSON object."));
      const current = ws, draftId = ws.draft.id;
      if (!ws.pendingRuns.has(draftId)) ws.pendingRuns.set(draftId, { workflow_id: draftId, inputs, idempotency_key: ws.dialog.key, expected_revision: ws.draft.revision });
      const pending = ws.pendingRuns.get(draftId);
      if (JSON.stringify(pending.inputs) !== JSON.stringify(inputs)) throw new Error(localLabel("上一次运行的结果尚未核对，请先保留原输入重试或查看运行记录。", "The previous run needs review. Retry with the same input or check run history."));
      let run;
      try { run = await call("run", pending); }
      catch (error) {
        if (["INVALID_INPUT", "INVALID_WORKFLOW_INPUT", "INVALID_WORKFLOW", "REVISION_CONFLICT", "PROJECT_CLOSED", "INVALID_STATE", "INVALID_REQUEST", "PAYLOAD_TOO_LARGE"].includes(error.code)) current.pendingRuns.delete(draftId);
        throw error;
      }
      current.pendingRuns.delete(draftId);
      if (current !== ws || ws.draft.id !== draftId) return;
      ws.runInput = ws.dialog.input; ws.dialog = null; ws.mode = "history"; ws.run = null;
      await selectRun(run.id); await history(); await refreshLive(); return;
    }
    if (name === "wf-select-run") return selectRun(id);
    if (name === "wf-more-runs") return history(true);
    if (name === "wf-refresh-runs") { if (ws.run) await selectRun(ws.run.id); await history(); return; }
    if (name === "wf-cancel-run") { await call("cancel", { workflow_run_id: ws.run.id }); await selectRun(ws.run.id); return; }
    if (name === "wf-run-overview") { ws.selected = null; ws.edge = null; render(); return; }
    if(name==="wf-read-result") {
      const current=ws,run=ws.run,node=run.nodes.find(value=>value.node_id===id);
      const result=await call("node_result",{workflow_run_id:run.id,node_id:id,step_id:node.step_id,...(node.version?{version:node.version}:{})});
      if(ws===current&&ws.run===run){Object.assign(node,{output:result.output,outputLoaded:true,version:result.version});render();}return;
    }
    if(name==="wf-node-instances"){
      const run=ws.run,node=run.nodes.find(value=>value.node_id===id);
      const page=await call("instances",{workflow_run_id:run.id,node_id:id,cursor:node.instancesCursor??0});
      if(ws.run===run){node.instances=[...(node.instances||[]),...page.items];node.instancesCursor=page.cursor;render();}
      return;
    }
    if(name==="wf-more-members")return inspectNode(id,true);
    if(name==="wf-resume-limit"){ws.dialog={type:"resume",runId:ws.run.id,key:idempotency(),input:json({input:""})};ws.dialogFocused=false;render();return;}
    if (name === "wf-resume-node") {
      const current=ws, run=ws.run, execution=run.nodes.find(node=>node.node_id===id);
      const interrupt=run.wait?.interrupts?.find(value=>value.kind==="input"&&value.node_id===id);
      if(interrupt){
        if(interrupt.mode==="human")await openInput(interrupt.request_id);
        return;
      }else{
        const childId=element.dataset.runId||execution.reference?.run_id;
        if(!childId)throw new Error(localLabel("此节点没有关联的运行。", "This node has no associated run."));
        const child=await rpc("runs.get",{run_id:childId});
        if(ws!==current||ws.run?.id!==run.id||ws.selected!==id)return;
        if(child.state==="waiting"&&child.wait?.kind==="input"&&child.wait.mode==="human")return openInput(child.wait.request_id);
        ws.dialog={type:"child",runId:run.id,nodeId:id,child,key:idempotency(),reply:""};
      }
      ws.dialogFocused=false;render();return;
    }
    if(name==="wf-confirm-child"){
      const dialog=ws.dialog, input=dialog.reply;
      if(dialog.child.wait.kind==="input"&&!input.trim())throw new Error(localLabel("请先填写回复。", "Enter a reply first."));
      await rpc("runs.resume",{run_id:dialog.child.id,idempotency_key:dialog.key,input});
      if(ws.dialog===dialog){ws.dialog=null;await refreshLive();render();}
      return;
    }
    if(name==="wf-confirm-resume") {
      const dialog=ws.dialog, input=readEditor(document.querySelector('[data-value-editor="wf-run-inputs"]')).input;
      const limit=document.querySelector("#wf-resume-max-steps")?.value,limits=limit?{execution_limits:{max_steps:Number(limit)}}:{};
      if(limit&&(!Number.isInteger(Number(limit))||Number(limit)<1||Number(limit)>100000))throw new Error(localLabel("步数上限应为 1 至 100000 的整数。", "The step limit must be an integer from 1 to 100000."));
      const supplement=input?{input}:{};
      await call("resume",{workflow_run_id:dialog.runId,idempotency_key:dialog.key,...supplement,interrupt_id:dialog.interruptId,...limits});
      ws.dialog=null;await selectRun(dialog.runId);return;
    }
    if(name==="wf-repair-node") {await call("resume",{workflow_run_id:ws.run.id,node_id:id,idempotency_key:idempotency()});await selectRun(ws.run.id);return;}
    if (name === "wf-toggle-inspector") { ws.inspector = !ws.inspector; render(); return; }
    if (name === "wf-select-node") { ws.selected = id; ws.edge = null; ws.inspector = true; render(); if(ws.mode==="history")await inspectNode(id); return; }
    if (name === "wf-select-edge") { ws.edge = id; ws.selected = null; ws.inspector = true; render(); return; }
    if (name === "wf-fit") { fit(); return; }
    if (name === "wf-zoom-in" || name === "wf-zoom-out") { zoom(name === "wf-zoom-in" ? 1.2 : 1 / 1.2); return; }
    if (!editable()) return;
    if (name === "wf-add-input" || name === "wf-remove-input") {
      const node = selected();
      if (node?.type !== "start") return;
      remember();
      const schema = node.config.input_schema;
      schema.properties ||= {};
      if (name === "wf-add-input") {
        let number = 1;
        while (schema.properties["input_" + number]) number++;
        schema.properties["input_" + number] = { type: "string", get title() { return localLabel("新输入", "New input"); } };
      } else {
        delete schema.properties[element.dataset.key];
        schema.required = (schema.required || []).filter(key => key !== element.dataset.key);
      }
      dirty(); render(); return;
    }
    if (name === "wf-add-node" || name === "wf-duplicate") {
      const original = name === "wf-duplicate" ? selected() : null, kind = original?.type || element.dataset.kind;
      if (kind === "start" && ws.draft.graph.nodes.some((node) => node.type === "start")) return;
      if (ws.draft.graph.nodes.length >= 128) throw new Error(localLabel("每个工作流最多 128 个节点。", "Workflow limit: 128 nodes."));
      remember();
      const canvas = $("#wf-canvas"), view = viewport(), id = nodeIdentity(kind);
      const node = { id, type: kind, title: original ? original.title + localLabel(" 副本", " Copy") : labels[kind],
        position: original ? { x: original.position.x + 40, y: original.position.y + 150 } : {
          x: Math.round((canvas.clientWidth / 2 - view.x) / view.zoom - 108), y: Math.round((canvas.clientHeight / 2 - view.y) / view.zoom - 60) },
        config: clone(original?.config || ws.types.find((type) => type.type === kind)?.defaults || {}) };
      ws.draft.graph.nodes.push(node); ws.selected = id; ws.edge = null; ws.inspector = true; dirty(); render(); return;
    }
    if (name === "wf-delete-node") {
      if (!ws.selected) return;
      remember();
      ws.draft.graph.nodes = ws.draft.graph.nodes.filter((node) => node.id !== ws.selected);
      ws.draft.graph.edges = ws.draft.graph.edges.filter((edge) => edge.source !== ws.selected && edge.target !== ws.selected);
      for (const key of Object.keys(ws.errors)) if (key.startsWith(ws.selected + ":")) delete ws.errors[key];
      ws.selected = null; ws.linking = null; dirty(); render(); return;
    }
    if (name === "wf-delete-edge") { remember(); ws.draft.graph.edges = ws.draft.graph.edges.filter((edge) => edge.id !== (id || ws.edge)); ws.edge = null; dirty(); render(); return; }
    if (name === "wf-source-port") { ws.linking = { source: id, handle: element.dataset.handle }; render(); return; }
    if (name === "wf-target-port") { if (ws.linking) connect(ws.linking.source, id, ws.linking.handle); return; }
    if (name === "wf-stop-link") { ws.linking = null; render(); return; }
    if (name === "wf-connect") { connect($("#wf-link-source").value, $("#wf-link-target").value, $("#wf-link-handle").value); return; }
    if (name === "wf-layout") { remember(); ws.draft.graph = autoLayout(ws.draft.graph); dirty(); render(); fit(); return; }
    if (name === "wf-undo" || name === "wf-redo") {
      const source = name === "wf-undo" ? ws.undo : ws.redo, target = name === "wf-undo" ? ws.redo : ws.undo;
      if (!source.length) return;
      target.push(snapshot()); const saved = source.pop();
      Object.assign(ws.draft, { graph: saved.graph, name: saved.name, description: saved.description });
      ws.errors = saved.errors; ws.selected = ws.draft.graph.nodes.some((node) => node.id === ws.selected) ? ws.selected : null;
      ws.edge = null; dirty(); render(); return;
    }
    if (name === "wf-insert-variable") {
      const node = selected();
      const fallback = node?.type === "template" ? "wf-value-input" : ["agent", "map"].includes(node?.type) ? "wf-input-input" : node?.type === "end" ? "wf-outputs-text" : "wf-config-left";
      const field = document.querySelector(`[data-focus="${ws.lastField || fallback}"]`) || document.querySelector(`[data-focus="${fallback}"]`);
      if (!field || !["TEXTAREA", "INPUT"].includes(field.tagName)) { toast(`{{${element.dataset.ref}}}`); return; }
      field.focus(); field.setRangeText(`{{${element.dataset.ref}}}`, field.selectionStart ?? field.value.length, field.selectionEnd ?? field.value.length, "end");
      field.dispatchEvent(new Event("input", { bubbles: true })); return;
    }
  }

  function input(element) {
    if(element.id==="wf-child-reply"&&ws.dialog?.type==="child"){ws.dialog.reply=element.value;return;}
    const editor = element.closest("[data-value-editor]");
    const editorId = editor?.dataset.valueEditor;
    if (editorId === "wf-run-inputs" && ws.dialog) {
      try { ws.dialog.input = json({ ...JSON.parse(ws.dialog.input), ...readEditor(editor) }); editor.removeAttribute("data-invalid"); }
      catch (error) { editor.dataset.invalid = error.message; }
      return;
    }
    if (editorId?.startsWith("wf-") && editable() && selected()) {
      const field = editorId.slice(3), key = keyFor(selected(), field);
      remember();
      try { if(field==="budget")graph().budget=readEditor(editor);else selected().config[field] = readEditor(editor); delete ws.errors[key]; }
      catch (error) { ws.errors[key] = error.message; }
      $("#wf-error-" + field).textContent = ws.errors[key] || "";
      dirty(); return;
    }
    if (!editable()) return;
    const node = selected();
    if (element.dataset.wfMeta) { remember(); ws.draft[element.dataset.wfMeta] = element.value; dirty(); return; }
    if (element.dataset.wfSchema && node?.type === "start") {
      const schema = node.config.input_schema, key = element.dataset.key, field = element.dataset.wfSchema;
      remember();
      if (field === "required") {
        schema.required = (schema.required || []).filter(name => name !== key);
        if (element.checked) schema.required.push(key);
      } else if (field === "name") {
        const name = element.value.trim();
        if (!name || (name !== key && Object.hasOwn(schema.properties, name))) {
          ws.errors[keyFor(node, "input_schema")] = localLabel("变量名称不能为空或重复。", "Variable names must be unique and nonempty.");
          element.setCustomValidity(ws.errors[keyFor(node, "input_schema")]); dirty(); return;
        }
        element.setCustomValidity("");
        delete ws.errors[keyFor(node, "input_schema")];
        schema.properties = Object.fromEntries(Object.entries(schema.properties).map(([old, value]) => [old === key ? name : old, value]));
        schema.required = (schema.required || []).map(old => old === key ? name : old);
        element.closest(".wf-input-field").querySelectorAll("[data-key]").forEach(item => { item.dataset.key = name; });
      } else schema.properties[key][field] = element.value;
      dirty(); return;
    }
    if (!element.dataset.wfField) return;
    remember();
    const field = element.dataset.wfField;
    if (field === "description") ws.draft.description = element.value;
    else if (!node) return;
    else if (field === "title") node.title = element.value;
    else if (["x", "y"].includes(field)) node.position[field] = Math.max(-100000, Math.min(100000, Number(element.value) || 0));
    else if(field==="failure_policy")graph().failure_policy=element.value;
    else if(field==="max_steps")graph().max_steps=Number(element.value);
    else if(field==="join")node.join=element.value;
    else if (["left", "right"].includes(field)) {
      try { node.config[field] = JSON.parse(element.value); } catch { node.config[field] = element.value; }
    } else node.config[field] = element.value;
    if(node?.type==="wait"&&((field==="mode"&&node.config.mode==="human")||(field==="recipient_consumer_id"&&!element.value.trim())))delete node.config.recipient_consumer_id;
    dirty();
    if(node?.type==="wait"&&field==="mode")render();else updateGeometry();
  }
  async function change(element) {
    if (element.id === "wf-run-choice") return selectRun(element.value);
    if (element.id === "wf-import-file" && element.files?.length) {
      const file = element.files[0];
      if (file.size > 1024 * 1024) throw new Error(localLabel("工作流文件不能超过 1 MiB。", "The workflow file must not exceed 1 MiB."));
      let value;
      try { value = JSON.parse(await file.text()); } catch { throw new Error(localLabel("请选择有效的工作流 JSON 文件。", "Choose a valid workflow JSON file.")); }
      if (value.format !== "oea.workflow" || value.version !== 2 || !value.graph) throw new Error(localLabel("工作流文件格式或版本不支持。", "Unsupported workflow file format or version."));
      await create(value); return;
    }
    if (element.dataset.wfField === "operator" || element.dataset.wfField === "agent_id") render();
  }
  function syncNeighbors(){
    const canvas=$("#wf-canvas");
    if(canvas&&$("#wf-minimap"))ws.neighbors=updateNeighborhood(canvas,graph(),new Set(ws.selected?[ws.selected]:[]),ws.neighbors);
  }
  function updateGeometry() {
    const cards=new Map([...document.querySelectorAll(".wf-node")].map(item=>[item.dataset.nodeId,item]));
    for (const node of graph()?.nodes || []) {
      const element=cards.get(node.id);
      if (element) { element.style.left = node.position.x + "px"; element.style.top = node.position.y + "px"; }
    }
    if ($("#wf-edge-paths")) $("#wf-edge-paths").innerHTML = edges();
    const map=$("#wf-minimap");
    if(map){
      map.innerHTML=minimap(graph(),NODE_WIDTH,NODE_HEIGHT);
      map.hidden=!graph().nodes.length;
      syncNeighbors();
    }
  }
  function mount() {
    canvasObserver?.disconnect();
    canvasObserver = null;
    const canvas = $("#wf-canvas");
    if (state.route !== "workflows" || !canvas) return;
    const size = { width: canvas.clientWidth, height: canvas.clientHeight };
    if (ws.needsFit || canvasSize && (canvasSize.width !== size.width || canvasSize.height !== size.height)) { ws.needsFit = false; fit(); }
    else if (viewport()) setViewport(viewport());
    canvasSize = size;
    canvasObserver = new ResizeObserver((entries, observer) => {
      if (state.route !== "workflows" || $("#wf-canvas") !== canvas) { observer.disconnect(); return; }
      const width = canvas.clientWidth, height = canvas.clientHeight;
      if (!drag && width > 0 && height > 0 && (canvasSize.width !== width || canvasSize.height !== height)) {
        canvasSize = { width, height };
        fit();
      }
    });
    canvasObserver.observe(canvas);
    updateGeometry();
    const map=$("#wf-minimap");
    if(map)map.onclick=event=>setViewport(navigateMap(event,canvas,viewport()));
    canvas.addEventListener("pointerdown", pointerDown);
    canvas.addEventListener("wheel", (event) => {
      if (!graph()) return;
      event.preventDefault();
      const box = canvas.getBoundingClientRect();
      zoom(event.deltaY < 0 ? 1.08 : 1 / 1.08, event.clientX - box.left, event.clientY - box.top);
    }, { passive: false });
    if (ws.dialog && !ws.dialogFocused) { ws.dialogFocused = true; $(ws.dialog.type === "delete" ? "#wf-delete-cancel" : ws.dialog.type === "child" ? "#wf-child-reply" : '[data-value-editor="wf-run-inputs"] input,[data-value-editor="wf-run-inputs"] textarea')?.focus(); }
  }
  function pointerDown(event) {
    if (event.button !== 0 || !graph()) return;
    const canvas = event.currentTarget, port = event.target.closest(".wf-port.output"), head = event.target.closest(".wf-node-head");
    if (port && editable()) {
      event.preventDefault(); ws.linking = { source: port.dataset.id, handle: port.dataset.handle };
      drag = { type: "link", canvas, pointer: event.pointerId, project: ws.projectId };
    } else if (head && editable()) {
      event.preventDefault(); ws.selected = head.dataset.id; ws.edge = null; ws.inspector = true;
      const node = selected();
      $(".wf-edit-body")?.classList.add("inspector-open");
      document.querySelectorAll(".wf-node").forEach((element) => element.classList.toggle("selected", element.dataset.nodeId === node.id));
      if ($("#wf-inspector")) $("#wf-inspector").innerHTML = inspector();
      syncNeighbors();
      drag = { type: "node", canvas, pointer: event.pointerId, project: ws.projectId, node, x: event.clientX, y: event.clientY,
        initial: { ...node.position }, before: snapshot(), moved: false };
    } else if (!event.target.closest("button, .wf-node, .wf-edge-hit")) {
      event.preventDefault();
      drag = { type: "pan", canvas, pointer: event.pointerId, project: ws.projectId, x: event.clientX, y: event.clientY,
        initial: { ...viewport() }, moved: false };
      canvas.classList.add("panning");
    }
    if (drag) canvas.setPointerCapture(event.pointerId);
  }
  window.addEventListener("pointermove", (event) => {
    if (!drag || drag.pointer !== event.pointerId || drag.project !== ws.projectId) return;
    const view = viewport();
    if (drag.type === "node") {
      if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) > 3) { ws.undo.push(drag.before); ws.redo = []; drag.moved = true; }
      drag.node.position.x = Math.max(-100000, Math.min(100000, Math.round(drag.initial.x + (event.clientX - drag.x) / view.zoom)));
      drag.node.position.y = Math.max(-100000, Math.min(100000, Math.round(drag.initial.y + (event.clientY - drag.y) / view.zoom)));
      updateGeometry();
    } else if (drag.type === "pan") {
      drag.moved = true;
      setViewport({ ...view, x: Math.max(-100000, Math.min(100000, drag.initial.x + event.clientX - drag.x)),
        y: Math.max(-100000, Math.min(100000, drag.initial.y + event.clientY - drag.y)) });
    } else if (ws.linking) {
      const node = graph().nodes.find((item) => item.id === ws.linking.source), box = drag.canvas.getBoundingClientRect();
      const to = { x: (event.clientX - box.left - view.x) / view.zoom, y: (event.clientY - box.top - view.y) / view.zoom };
      $("#wf-preview")?.setAttribute("d", curve(portPoint(node, ws.linking.handle), to));
    }
  });
  function finishDrag(event, cancelled = false) {
    if (!drag || drag.pointer !== event.pointerId) return;
    const previous = drag; drag = null;
    previous.canvas.classList.remove("panning");
    if (previous.canvas.hasPointerCapture(event.pointerId)) previous.canvas.releasePointerCapture(event.pointerId);
    if (previous.project !== ws.projectId) return;
    if (previous.type === "link" && !cancelled) {
      const target = document.elementFromPoint(event.clientX, event.clientY)?.closest(".wf-port.input");
      if (target && ws.linking) {
        try { connect(ws.linking.source, target.dataset.id, ws.linking.handle); } catch (error) { toast(error.message, true); render(); }
      } else render();
    } else if (previous.moved) {
      if (previous.type === "node" && ws.mode === "canvas") dirty();
      render();
    }
  }
  window.addEventListener("pointerup", (event) => finishDrag(event));
  window.addEventListener("pointercancel", (event) => finishDrag(event, true));
  document.addEventListener("focusin", (event) => {
    if (event.target.closest(".wf-inspector") && ["INPUT", "TEXTAREA"].includes(event.target.tagName)) ws.lastField = event.target.id;
  });
  window.addEventListener("keydown", (event) => {
    if (state.route !== "workflows" || state.modal) return;
    if (ws.dialog) {
      if (event.key === "Escape") { event.preventDefault(); if (!ws.dialog.pending) { ws.dialog = null; render(); } }
      if (event.key === "Tab") {
        const items = [...document.querySelectorAll(".wf-dialog-backdrop button, .wf-dialog-backdrop textarea")].filter((item) => !item.disabled);
        if (!items.length) { event.preventDefault(); return; }
        if (event.shiftKey && document.activeElement === items[0]) { event.preventDefault(); items.at(-1)?.focus(); }
        else if (!event.shiftKey && document.activeElement === items.at(-1)) { event.preventDefault(); items[0]?.focus(); }
      }
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault(); save().then(() => toast(localLabel("工作流已保存", "Workflow saved"))).catch((error) => toast(error.message, true)); return;
    }
    if (["INPUT", "TEXTAREA", "SELECT"].includes(event.target.tagName)) return;
    if (event.key === "Escape") { ws.linking = null; ws.selected = null; ws.edge = null; render(); return; }
    if (!editable()) return;
    let command;
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase()==="s")command="wf-save";
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase()==="y")command="wf-redo";
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "z") command = event.shiftKey ? "wf-redo" : "wf-undo";
    else if (["Delete", "Backspace"].includes(event.key)) command = ws.edge ? "wf-delete-edge" : "wf-delete-node";
    if (command) { event.preventDefault(); action(command, { dataset: {} }).catch((error) => toast(error.message, true)); }
    else if (["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key) && selected()) {
      event.preventDefault(); remember(); const node = selected(), step = event.shiftKey ? 10 : 1;
      node.position.x = Math.max(-100000, Math.min(100000, node.position.x + (event.key === "ArrowLeft" ? -step : event.key === "ArrowRight" ? step : 0)));
      node.position.y = Math.max(-100000, Math.min(100000, node.position.y + (event.key === "ArrowUp" ? -step : event.key === "ArrowDown" ? step : 0)));
      dirty(); updateGeometry();
    }
  });
  window.addEventListener("beforeunload", (event) => {
    if (ws.dirty || [...ws.buffers.values()].some((buffer) => buffer.dirty) || [...projects.values()].some((project) => project.dirty || [...project.buffers.values()].some((buffer) => buffer.dirty))) { event.preventDefault(); event.returnValue = ""; }
  });
  async function onEvent(event) {
    if (state.route === "workflows" && ws.loaded && event.payload?.project_id === ws.projectId && event.type.startsWith("workflow.") && event.payload?.workflow_run_id) {
      scheduleRunRefresh();
      return;
    }
    if (state.route !== "workflows" || !ws.loaded || event.payload?.project_id !== ws.projectId ||
        !["workflow.created", "workflow.updated", "workflow.archived", "workflow.deleted", "workflow.restored"].includes(event.type)) return;
    const current = ws, value = await call("get", { workflow_id: event.payload.workflow_id });
    if (ws !== current) return;
    const shown = ws.deletedOnly ? value.state === "DELETED" : value.state !== "DELETED" && (value.state === "ACTIVE" || ws.archived);
    if (!shown) ws.items = ws.items.filter((item) => item.id !== value.id);
    else if (ws.items.some((item) => item.id === value.id)) ws.items = ws.items.map((item) => item.id === value.id ? value : item);
    else ws.items.push(value);
    if (ws.draft?.id === value.id) {
      if (!ws.dirty && !drag) { refreshDefinition(value); ws.errors = {}; }
      else if (value.revision > ws.draft.revision || value.state !== ws.draft.state) ws.conflict = true;
    }
    render();
  }
  return { page, load, selectRun, action, input, change, mount, onEvent, refresh: refreshLive, isInteracting: () => !!drag };
}
