/* Global Plugins workbench directory with Installed, MCP, and Skills tabs. */
import { $, icon, iconButton, notify, confirmRemoval } from "./ui.mjs";
import { renderPluginDetail } from "./plugin-detail.mjs";
import { manageMCP } from "./mcp-settings.mjs";
import { manageSkills } from "./skill-settings.mjs";
import { actionSheet, libraryRow, searchControl, bindSearch, pluginName } from "./library.mjs";
import { bindCatalogSources, buildPlugin, manageCatalogSources, openAddPluginDialog } from "./plugin-dialogs.mjs";

export { bindCatalogSources };
export const pluginTabs = { installed: "已安装", mcp: "MCP", skills: "Skills" };

export async function renderPlugins(app, root) {
  const tab = app.state.pluginTab in pluginTabs ? app.state.pluginTab : "installed";
  if (app.state.pluginId) {
    await renderPluginDetail(app, root, { buildPlugin: () => buildPlugin(app) });
    return;
  }
  root.className = "library-page";
  root.innerHTML = `<section class="library"><header class="library-header"><h1>插件</h1>${tab === "installed" ? `<div class="library-tools">
      ${searchControl("搜索插件")}
      <details class="entry-menu header-more-menu">
        <summary class="icon-btn" title="更多操作" aria-label="更多操作">${icon("more")}</summary>
        <div class="entry-menu-list">
          <button type="button" data-sources>${icon("settings")}管理插件来源</button>
          <button type="button" data-export-pkg>${icon("download")}导出插件包</button>
        </div>
      </details>
      ${iconButton("plus", "添加插件", { className: "primary", "data-path": true })}
    </div>` : ""}</header>
    <nav class="v2-tabs library-tabs" aria-label="插件分类">${Object.entries(pluginTabs).map(([id, title]) => `<button class="${id === tab ? "active" : ""}" data-plugin-tab="${id}" aria-current="${id === tab ? "page" : "false"}">${title}</button>`).join("")}</nav><div data-plugin-content></div></section>`;
  for (const button of root.querySelectorAll("[data-plugin-tab]")) button.onclick = () => app.navigate("plugins", { pluginTab: button.dataset.pluginTab });
  const panel = $("[data-plugin-content]", root);
  const active = () => panel.isConnected && app.state.page === "plugins" && app.state.pluginTab === tab;
  if (tab === "mcp" || tab === "skills") {
    await (tab === "mcp" ? manageMCP : manageSkills)(app, panel);
    return;
  }
  let rows = [], cursor = null, request = 0, query = "";
  const installKeys = new Map();
  async function install(source) {
    if (!installKeys.has(source)) installKeys.set(source, crypto.randomUUID());
    const result = await app.rpc("plugins.install", { source, idempotency_key: installKeys.get(source) });
    installKeys.delete(source);
    await refresh();
    return result;
  }
  async function refresh(more = false) {
    const serial = ++request;
    const found = [];
    let next = more ? cursor : 0;
    do {
      const page = await app.rpc("plugins.list", { cursor: next, limit: 25 });
      if (!active() || serial !== request) return;
      found.push(...page.items); next = page.cursor;
    } while (query && next != null);
    rows = more ? [...rows, ...found] : found; cursor = next; draw();
  }
  function draw() {
    panel.innerHTML = `<div class="library-grid">${rows.map((item, index) => {
      if (![pluginName(item), item.name, item.id].some(text => text.toLocaleLowerCase().includes(query))) return "";
      return libraryRow({ index, name: pluginName(item), symbol: item.id === "agent-factory" ? "agents" : "cube", tone: item.id === "agent-factory" ? "jade" : "iris", active: item.enabled, openLabel: "打开" + pluginName(item) + "设置", state: item.enabled ? "已启用" : "已停用" });
    }).join("") || `<div class="library-empty">${icon("plug")}<h2>${query ? "没有匹配的插件" : "暂无插件"}</h2></div>`}</div>
    ${cursor != null ? '<button class="text-link library-next" data-more>加载更多</button>' : ""}`;
  }
  const openSettings = item => app.navigate("plugins", { pluginId: item.id });
  bindSearch(root, value => { query = value; draw(); if (query && cursor != null) refresh(true).catch(error => notify(error.message, true)); });
  const closeHeaderMenu = () => { const menu = $(".header-more-menu", root); if (menu) menu.open = false; };
  $("[data-sources]", root).onclick = () => { closeHeaderMenu(); manageCatalogSources(app, refresh).catch(error => notify(error.message, true)); };
  if ($("[data-export-pkg]", root)) {
    $("[data-export-pkg]", root).onclick = () => { closeHeaderMenu(); buildPlugin(app).catch(error => notify(error.message, true)); };
  }
  $("[data-path]", root).onclick = () => openAddPluginDialog(app, install, openSettings).catch(error => notify(error.message, true));
  panel.onclick = async event => {
    const b = event.target.closest("button"); if (!b || b.disabled) return;
    const item = rows[b.closest("[data-row]")?.dataset.row];
    b.disabled = true;
    try {
      if (b.hasAttribute("data-more")) await refresh(true);
      if (b.hasAttribute("data-open")) await openSettings(item);
      if (b.hasAttribute("data-options")) {
        const actions = [
          { label: "插件设置", symbol: "settings", run: () => openSettings(item) },
          { label: item.enabled ? "停用" : "启用", symbol: "power", run: async () => { await app.rpc("plugins.set_enabled", { plugin_id: item.id, enabled: !item.enabled, expected_revision: item.revision }); await refresh(); } },
        ];
        if (item.id === "plugin-creator" && item.enabled) actions.unshift({ label: "导出插件包", symbol: "download", run: () => buildPlugin(app) });
        if (!item.official) actions.push({ label: "移除插件", symbol: "trash", danger: true, run: () => confirmRemoval("移除插件", pluginName(item), async () => { await app.rpc("plugins.remove", { plugin_id: item.id, expected_revision: item.revision }); await refresh(); }) });
        actionSheet(pluginName(item), actions);
      }
    } catch (error) { notify(error.message, true); } finally { b.disabled = false; }
  };
  app.onPluginEvent = () => active() && refresh();
  await refresh();
}
