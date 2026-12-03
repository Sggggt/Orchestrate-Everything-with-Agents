import { localizedText } from "./library.mjs";
import { message as uiMessage, label as languageLabel, uiText } from "./preferences.mjs";
/* Global MCP directory controller wired to OEA RPC and guided onboarding dialogs. */
import { $, escape, icon, iconButton, rpc, notify, modal, element, date } from "./ui.mjs";
import { markdown } from "./markdown.mjs";
import { editorInteraction } from "./presentation.mjs";
import { createMCPDirectory } from "./mcp-directory.mjs";
import { showMCPTrial } from "./mcp-trial.mjs";
import { FILTERS, pickPath } from "./file-picker.mjs";
import { showClientInstaller, showImportClients, showLocalMCPConfig } from "./mcp-onboarding.mjs";

const controllers = new WeakMap();

export async function manageMCP(app, root) {
  let entry = controllers.get(app);
  if (!entry) {
    const state = { project: app.state.project || null, mcpServers: [], mcpQuery: "", mcpDirectory: "", mcpDraft: null, mcpDetail: null, mcpId: null, mcpTab: "connection", mcpCalls: [], mcpEpoch: 0 };
    let component;
    const mounted = new WeakSet();
    const current = () => app.state.page === "plugins" && app.state.pluginTab === "mcp";
    const draw = () => {
      const target = entry.root;
      if (!current() || !target?.isConnected) return;
      state.project = app.state.project || null;
      const focus = document.activeElement?.dataset.focus, selection = document.activeElement?.selectionStart;
      target.className = "";
      target.innerHTML = component.page();
      target.onclick = async event => {
        if (editorInteraction(event)) return;
        const button = event.target.closest("[data-action]");
        if (!button || button.disabled) return;
        try { await component.action(button.dataset.action, button); }
        catch (error) { notify(error.message, true); }
      };
      target.oninput = event => component.input(event.target);
      target.onchange = event => {
        try {
          if (editorInteraction(event)) return;
          if (event.target.tagName === "SELECT" || event.target.type === "checkbox") component.input(event.target);
          component.change(event.target);
        } catch (error) { notify(error.message, true); }
      };
      target.onsubmit = async event => {
        event.preventDefault();
        try { await component.submit(event); }
        catch (error) { notify(error.message, true); }
      };
      if (!mounted.has(target)) {
        mounted.add(target);
        target.addEventListener("toggle", event => { if (current()) component.toggle(event.target); }, { capture: true });
      }
      if (focus) {
        const input = [...target.querySelectorAll("[data-focus]")].find(value => value.dataset.focus === focus);
        if (input) {
          input.focus({ preventScroll: true });
          if (selection != null && ["text", "textarea"].includes(input.type)) input.setSelectionRange(selection, selection);
        }
      }
    };

    const load = async (more = false) => {
      const page = await rpc("mcp.list", { limit: 25, ...(more ? { cursor: state.mcpCursor } : {}) });
      state.mcpServers = more ? [...state.mcpServers, ...page.items.map(component.view)] : page.items.map(component.view);
      state.mcpCursor = page.cursor;
      app.state.mcp = more ? [...app.state.mcp, ...page.items] : page.items;
      app.refreshFrame();
    };

    const showRemove = (saved, after) => {
      const content = element(`<div><p>${uiText("移除 {0}","Remove {0}",saved.name)}</p><footer class="dialog-footer">${iconButton("trash", uiMessage("确认移除 MCP 工具","Confirm MCP tool removal"), { id: "confirm-mcp-remove", className: "danger-text" })}</footer></div>`);
      const close = modal(uiMessage("移除 MCP 工具","Remove MCP tool"), content);
      $("#confirm-mcp-remove", content).onclick = async event => {
        event.currentTarget.disabled = true;
        try {
          await rpc("mcp.remove", { server_id: saved.id, expected_revision: saved.revision });
          close();
          await after();
          notify(uiMessage("工具已移除","Tool removed"));
        } catch (error) { notify(error.message, true); event.currentTarget.disabled = false; }
      };
    };

    const showCredential = async (saved, after) => {
      const target = saved.transport === "stdio" ? "environment" : "header";
      const form = element(`<form><label class="field">${target === "header" ? uiText("HTTP 头名称","HTTP header name") : uiText("环境变量名","Environment variable name")}<input id="mcp-secret-name" required value="${target === "header" ? "Authorization" : "API_KEY"}"></label><label class="field"><oea-label data-ui-zh="认证值" data-ui-en="Credential value">认证值</oea-label><input id="mcp-secret-value" type="password" autocomplete="new-password" required></label><footer class="dialog-footer">${iconButton("check", uiMessage("保存认证","Save credentials"), { type: "submit", className: "primary" })}</footer></form>`);
      const close = modal(uiMessage("设置 MCP 认证","Set MCP credentials"), form);
      form.onsubmit = async event => {
        event.preventDefault();
        try {
          await rpc("mcp.set_credential", { server_id: saved.id, target, name: $("#mcp-secret-name", form).value, value: $("#mcp-secret-value", form).value, expected_revision: saved.revision });
          close();
          await after();
          notify(uiMessage("认证已更新","Credentials updated"));
        } catch (error) { notify(error.message, true); }
      };
    };

    const pickFile = async (kind, currentValue) => {
      const picked = await pickPath({
        mode: "file",
        category: "script",
        title: kind === "program" ? languageLabel("选择运行程序","Choose executable") : languageLabel("选择入口脚本文件","Choose entry script"),
        filters: kind === "program" ? FILTERS.program : FILTERS.script,
        currentValue,
      });
      return picked.cancelled ? null : picked.path;
    };

    const pickFolder = async currentValue => {
      const picked = await pickPath({ mode: "folder", category: "workspace_dir", title: languageLabel("选择工作目录","Choose working directory"), currentValue });
      return picked.cancelled ? null : picked.path;
    };

    component = createMCPDirectory({
      state,
      escape,
      icon,
      badge: value => `<span class="badge ${escape(value)}">${localizedText(({ CONNECTED: uiMessage("已连接","Connected"), CONNECTING: uiMessage("连接中","Connecting"), DISCONNECTED: uiMessage("未连接","Disconnected"), SUCCEEDED: uiMessage("完成","Done"), FAILED: uiMessage("失败","Failed"), UNCERTAIN: uiMessage("待核对","Needs review"), RUNNING: uiMessage("执行中","Running"), QUEUED: uiMessage("已接受","Accepted") })[value] || value)}</span>`,
      markdown,
      rpc,
      toast: notify,
      render: draw,
      loadBootstrap: load,
      showCredential,
      showClientInstaller,
      showImport: () => showImportClients({ onImported: async () => { await load(); draw(); } }),
      showLocalConfig: () => showLocalMCPConfig({
        onAdded: async id => {
          await load();
          if (id) await component.action("mcp-select", { dataset: { id } });
          else draw();
        },
      }),
      showRemove,
      showToolTrial: (server, tool) => {
        const pid = app.state.project?.id;
        if (!pid) { notify(uiMessage("试运行工具请先在左侧选择一个项目","Select a project in the sidebar before running a tool"), true); return; }
        return showMCPTrial(app, pid, server, tool, async () => { await load(); draw(); });
      },
      pickFile,
      pickFolder,
      time: date,
    });
    const refresh = async fact => {
      if (!current()) return false;
      if (fact.data?.removed && state.mcpId === fact.data.server_id) {
        state.mcpEpoch++; state.mcpDraft = null; state.mcpDetail = null; state.mcpId = null;
      }
      await load();
      draw();
      return true;
    };
    entry = { load, draw, refresh };
    controllers.set(app, entry);
  }
  app.onMCPEvent = fact => entry.refresh(fact);
  entry.root = root;
  await entry.load();
  entry.draw();
}
