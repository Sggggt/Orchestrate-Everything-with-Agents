import assert from "node:assert/strict";
import test from "node:test";
import { createLaunchEditor } from "../src/oea/web/static/launch.mjs";
import { createMCPDirectory } from "../src/oea/web/static/mcp-directory.mjs";
import { createSkillIntegration } from "../src/oea/web/static/skill-directory.mjs";
import { ENTER_EASE, MODAL_IN_EASE, EXIT_EASE, reveal, transitionView } from "../src/oea/web/static/motion.mjs";
import * as settingsModule from "../src/oea/web/static/settings.mjs";
import { LOCAL_TOOLS, toggleItem } from "../src/oea/web/static/capabilities.mjs";

test("launch editor uses single-submit updates under advanced settings without intermediate apply button", async () => {
  const draft = { command: "python", args: ["-B", "server.py", "--port", "8080"] };
  let dirty = false, renders = 0;
  const editor = createLaunchEditor({
    scope: "mcp",
    getDraft: () => draft,
    read: d => d.command ? [d.command, ...d.args] : [],
    write: (d, argv) => { d.command = argv[0]; d.args = argv.slice(1); },
    escape: String,
    icon: () => "",
    render: () => { renders++; },
    defaultMode: "program",
    pick: async kind => kind === "script" ? "/workspace/updated.py" : null,
    markDirty: () => { dirty = true; },
  });

  const html = editor.panel();
  assert.match(html, /高级设置：启动程序与参数/);
  assert.doesNotMatch(html, /launch-apply/);
  assert.doesNotMatch(html, /launch-cancel/);
  assert.match(html, /launch-pick-entry/);

  const scopeNode = { dataset: { launchScope: "mcp" } };
  await editor.action("launch-pick-entry", { closest: () => scopeNode, dataset: {} });
  assert.equal(dirty, true);
  assert.equal(renders, 1);
  assert.deepEqual(editor.commit(), ["python", "-B", "/workspace/updated.py", "--port", "8080"]);
});

test("MCP and Skills directories expose import, client installation and connection actions", async () => {
  const mcpState = {
    project: { id: "p" },
    mcpServers: [{ id: "svc", name: "Docs", description: "", enabled: true, status: "DISCONNECTED", revision: 1, transport: "streamable_http", tool_count: 2 }],
    mcpQuery: "",
    mcpDraft: null,
    mcpCursor: null,
  };
  let installDialogOpened = false;
  const mcp = createMCPDirectory({
    showClientInstallCommands: () => { installDialogOpened = true; },
    state: mcpState, escape: String, icon: () => "", badge: String, markdown: String,
    rpc: async () => ({}), toast: () => {}, render: () => {}, loadBootstrap: async () => {}, time: String,
  });
  const listHtml = mcp.page();
  assert.match(listHtml, /从其他客户端导入工具/);
  assert.match(listHtml, /从本地配置添加工具/);
  const installAction = listHtml.match(/data-action="([^"]+)" title="安装客户端插件"/)[1];
  await mcp.action(installAction, { dataset: {} });
  assert.equal(installDialogOpened, true);
  assert.match(listHtml, /检查连接/);

  mcpState.mcpId = "svc";
  mcpState.mcpDraft = { id: "svc", name: "Docs", description: "", transport: "streamable_http", url: "https://example.invalid/mcp", enabled: true, expose_to_controller: true, session_scope: "consumer", allowed_text: "", headers_text: "{}", env_text: "{}" };
  mcpState.mcpDetail = { id: "svc", status: "CONNECTED", tool_count: 1, expose_to_controller: true, allowed_tools: null, catalog: { tools: [{ name: "search", description: "Search docs" }] } };
  mcpState.mcpTab = "tools";
  const toolsHtml = mcp.page();
  assert.match(toolsHtml, /检查连接/);
  assert.match(toolsHtml, /刷新工具/);

  const skillState = { project: { id: "p" }, skillRegistry: { items: [] }, skillEpoch: 0 };
  const skill = createSkillIntegration({
    state: skillState, escape: String, icon: () => "", markdown: String,
    rpc: async () => ({}), toast: () => {}, render: () => {}, loadBootstrap: async () => {},
  });
  assert.match(skill.page(), /添加技能/);
});

test("MCP directory saves servers globally without a project_id field", async () => {
  const calls = [];
  const state = {
    project: { id: "p" },
    mcpServers: [],
    mcpQuery: "",
    mcpDraft: {
      id: "global-svc", name: "Global Service", description: "",
      transport: "streamable_http", url: "https://example.invalid/mcp",
      enabled: true, expose_to_controller: true, session_scope: "consumer",
      timeout_seconds: 120, allowed_text: "", headers_text: "{}", env_text: "{}",
      command: "", args: [], cwd: "",
    },
    mcpDetail: null,
    mcpId: null,
  };
  const mcp = createMCPDirectory({
    state, escape: String, icon: () => "", badge: String, markdown: String,
    rpc: async (op, params) => {
      calls.push([op, params]);
      if (op === "mcp.save") return { definition: params.definition, revision: 1 };
      return { definition: state.mcpDraft, revision: 1, connection_state: "disconnected", tool_count: 0 };
    },
    toast: () => {}, render: () => {}, loadBootstrap: async () => {}, time: String,
  });

  const prevDocument = globalThis.document;
  globalThis.document = { querySelector: () => null };
  try {
    await mcp.submit({ target: { id: "mcp-form" } });
    const newSave = calls.find(([op]) => op === "mcp.save");
    assert.ok(newSave);
    assert.equal("project_id" in newSave[1].definition, false);

    calls.length = 0;
    state.mcpDraft = {
      ...state.mcpDraft,
      definition: { id: "legacy-svc", project_id: "p", revision: 1 },
      id: "legacy-svc",
      revision: 1,
    };
    await mcp.submit({ target: { id: "mcp-form" } });
    const legacySave = calls.find(([op]) => op === "mcp.save");
    assert.ok(legacySave);
    assert.equal("project_id" in legacySave[1].definition, false);
  } finally {
    if (prevDocument === undefined) delete globalThis.document;
    else globalThis.document = prevDocument;
  }
});

test("Skills directory allows scope selection only for standalone skills, locking plugin-bound skills global", () => {
  const baseState = {
    project: { id: "p" },
    projects: [{ id: "p", name: "Workspace P" }],
    skillRegistry: { items: [] },
    skillFile: "SKILL.md",
    skillSource: "# Doc",
    skillEpoch: 0,
  };
  const standalone = createSkillIntegration({
    state: {
      ...baseState,
      skillDetail: { id: "solo", name: "Solo", description: "", directory: "/tmp/solo", enabled: true, revision: "1", project_id: null, plugin_bound: false, bound_agents: [], metadata: {}, resources: ["SKILL.md"] },
    },
    escape: String, icon: () => "", markdown: String,
    rpc: async () => ({}), toast: () => {}, render: () => {}, loadBootstrap: async () => {},
  });
  assert.match(standalone.page(), /data-skill-scope/);

  const bound = createSkillIntegration({
    state: {
      ...baseState,
      skillDetail: { id: "bundled", name: "Bundled", description: "", directory: "/tmp/bundled", enabled: true, revision: "1", project_id: null, plugin_bound: true, bound_agents: [], metadata: {}, resources: ["SKILL.md"] },
    },
    escape: String, icon: () => "", markdown: String,
    rpc: async () => ({}), toast: () => {}, render: () => {}, loadBootstrap: async () => {},
  });
  assert.doesNotMatch(bound.page(), /data-skill-scope/);
  assert.match(bound.page(), /插件绑定 · 全局/);
});

test("motion, capabilities, and settings modules expose shared modular APIs", () => {
  assert.equal(typeof ENTER_EASE, "string");
  assert.equal(typeof MODAL_IN_EASE, "string");
  assert.equal(typeof EXIT_EASE, "string");
  assert.equal(typeof reveal, "function");
  assert.equal(typeof transitionView, "function");
  assert.equal(reveal(null), null);
  assert.equal(typeof settingsModule.renderSettings, "function");
  assert.equal(typeof settingsModule.removeAgent, "function");
  assert.ok(LOCAL_TOOLS.length >= 5);
  assert.deepEqual(toggleItem(["a"], "b", true), ["a", "b"]);
  assert.deepEqual(toggleItem(["a", "b"], "a", false), ["b"]);
});
