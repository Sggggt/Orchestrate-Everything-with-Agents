import { $, element, escape } from "./ui.mjs";
import { uiText } from "./preferences.mjs";
/* Shared capability checkbox pickers for Agent settings and Application grants. */
import { reveal } from "./motion.mjs";

export const LOCAL_TOOLS = [
  ["exec_command", "执行命令","Run command"],
  ["write_stdin", "命令输入","Send command input"],
  ["apply_patch", "编辑文件","Edit files"],
  ["edit_file", "受管文件与草稿","Managed files and drafts"],
  ["view_image", "查看图片","View images"],
  ["publish_artifact", "发布产物","Publish artifacts"],
];

export const toggleItem = (items, id, enabled) => (
  enabled ? [...new Set([...items, id])] : items.filter(value => value !== id)
);

export function renderCheckGrid(parent, items, selectedIds, onToggle) {
  const chosen = new Set(selectedIds || []);
  for (const item of items) {
    const label = element(`<label class="permission-toggle"><input type="checkbox" ${chosen.has(item.id) ? "checked" : ""}>${item.englishName?uiText(item.name,item.englishName):escape(item.name)}</label>`);
    $("input", label).onchange = event => onToggle(item.id, event.target.checked);
    parent.append(label);
  }
}

export async function renderMcpPermissionPicker({
  grid,
  toolsHost,
  mcpRows,
  getBindings,
  setBindings,
  rpc,
  changed,
}) {
  const mcpMap = new Map(mcpRows.map(row => [row.definition.id, row.definition.name || row.definition.id]));
  const mcpItems = mcpRows.map(row => ({ id: row.definition.id, name: row.definition.name || row.definition.id }));
  for (const bound of getBindings() || []) {
    if (!mcpMap.has(bound.server_id)) {
      mcpMap.set(bound.server_id, bound.server_id);
      mcpItems.push({ id: bound.server_id, name: bound.server_id });
    }
  }
  const remembered = new Map((getBindings() || []).map(item => [item.server_id, item]));
  const toolCatalogCache = new Map();
  let renderToken = 0;

  async function renderBoundTools(animate = false) {
    const token = ++renderToken;
    const boundList = getBindings() || [];
    toolsHost.replaceChildren();
    if (!boundList.length) return;
    const fetched = await Promise.all(boundList.map(async binding => {
      if (!toolCatalogCache.has(binding.server_id)) {
        try {
          const res = await rpc("mcp.tools", { server_id: binding.server_id });
          toolCatalogCache.set(binding.server_id, (res.tools || []).map(t => t.upstream_name));
        } catch {
          toolCatalogCache.set(binding.server_id, []);
        }
      }
      return { binding, tools: toolCatalogCache.get(binding.server_id) || [] };
    }));
    if (token !== renderToken || !toolsHost.isConnected) return;
    for (const { binding, tools } of fetched) {
      const allTools = [...new Set([...tools, ...(binding.tools || [])])];
      if (!allTools.length) continue;
      const group = element(`<fieldset><legend>${escape(mcpMap.get(binding.server_id) || binding.server_id)}</legend><div class="grant-grid"></div></fieldset>`);
      const box = $(".grant-grid", group);
      const allowedSet = new Set(binding.tools == null ? allTools : binding.tools);
      for (const toolName of allTools) {
        const label = element(`<label class="permission-toggle"><input type="checkbox" ${allowedSet.has(toolName) ? "checked" : ""}>${escape(toolName)}</label>`);
        $("input", label).onchange = event => {
          event.target.checked ? allowedSet.add(toolName) : allowedSet.delete(toolName);
          const next = allTools.filter(name => allowedSet.has(name));
          binding.tools = tools.length && next.length === allTools.length ? null : next;
          changed();
        };
        box.append(label);
      }
      toolsHost.append(group);
      if (animate) reveal(group, { distance: 6, duration: 190 });
    }
  }

  renderCheckGrid(grid, mcpItems, (getBindings() || []).map(item => item.server_id), (serverId, on) => {
    const existing = getBindings() || [];
    if (on) {
      if (!existing.some(item => item.server_id === serverId)) {
        setBindings([...existing, remembered.get(serverId) || { server_id: serverId, tools: null }]);
      }
    } else {
      const removed = existing.find(item => item.server_id === serverId);
      if (removed) remembered.set(serverId, removed);
      setBindings(existing.filter(item => item.server_id !== serverId));
    }
    changed();
    renderBoundTools(true);
  });
  await renderBoundTools();
}
