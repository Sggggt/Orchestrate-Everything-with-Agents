import { message as uiMessage, label as languageLabel, uiText, uiAttr } from "./preferences.mjs";
/* Global Plugins workbench directory with Installed, MCP, and Skills tabs. */
import { $, icon, iconButton, notify, confirmRemoval } from "./ui.mjs";
import { renderPluginDetail } from "./plugin-detail.mjs";
import { manageMCP } from "./mcp-settings.mjs";
import { manageSkills } from "./skill-settings.mjs";
import { actionSheet, libraryRow, searchControl, bindSearch, pluginDisplayName, pluginName } from "./library.mjs";
import { bindCatalogSources, buildPlugin, manageCatalogSources, openAddPluginDialog } from "./plugin-dialogs.mjs";

export { bindCatalogSources };
export const pluginTabs = { get installed(){return languageLabel("已安装","Installed")}, mcp: "MCP", skills: "Skills" };

export async function renderPlugins(app, root) {
  const tab = app.state.pluginTab in pluginTabs ? app.state.pluginTab : "installed";
  if (app.state.pluginId) {
    await renderPluginDetail(app, root, { buildPlugin: () => buildPlugin(app) });
    return;
  }
  root.className = "library-page";
  root.innerHTML = `<section class="library"><header class="library-header"><h1><oea-label data-ui-zh="插件" data-ui-en="Plugins">插件</oea-label></h1>${tab === "installed" ? `<div class="library-tools">
      ${searchControl(uiMessage("搜索插件","Search plugins"))}
      <details class="entry-menu header-more-menu">
        <summary class="icon-btn" ${uiAttr("title","更多操作","More actions")} ${uiAttr("aria-label","更多操作","More actions")}>${icon("more")}</summary>
        <div class="entry-menu-list">
          <button type="button" data-sources>${icon("settings")}${uiText("管理插件来源","Manage plugin sources")}</button>
          <button type="button" data-export-pkg>${icon("download")}${uiText("导出插件包","Export plugin package")}</button>
        </div>
      </details>
      ${iconButton("plus", uiMessage("添加插件","Add plugin"), { className: "primary", "data-path": true })}
    </div>` : ""}</header>
    <nav class="v2-tabs library-tabs" ${uiAttr("aria-label","插件分类","Plugin category")}>${Object.entries(pluginTabs).map(([id, title]) => `<button class="${id === tab ? "active" : ""}" data-plugin-tab="${id}" aria-current="${id === tab ? "page" : "false"}">${id === "installed" ? uiText("已安装","Installed") : title}</button>`).join("")}</nav><div data-plugin-content></div></section>`;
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
      const name = pluginDisplayName(item);
      return libraryRow({ index, name, symbol: item.id === "agent-factory" ? "agents" : "cube", tone: item.id === "agent-factory" ? "jade" : "iris", active: item.enabled, openLabel: uiMessage("打开"+(name.zh ?? name)+"设置","Open "+(name.en ?? name)+" settings"), state: item.enabled ? uiMessage("已启用","Enabled") : uiMessage("已停用","Disabled") });
    }).join("") || `<div class="library-empty">${icon("plug")}<h2>${query ? uiText("没有匹配的插件","No matching plugins") : uiText("暂无插件","No plugins yet")}</h2></div>`}</div>
    ${cursor != null ? '<button class="text-link library-next" data-more><oea-label data-ui-zh="加载更多" data-ui-en="Load more">加载更多</oea-label></button>' : ""}`;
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
          { label: uiMessage("插件设置","Plugin settings"), symbol: "settings", run: () => openSettings(item) },
          { label: item.enabled ? uiMessage("停用","Disable") : uiMessage("启用","Enable"), symbol: "power", run: async () => { await app.rpc("plugins.set_enabled", { plugin_id: item.id, enabled: !item.enabled, expected_revision: item.revision }); await refresh(); } },
        ];
        if (item.id === "plugin-creator" && item.enabled) actions.unshift({ label: uiMessage("导出插件包","Export plugin package"), symbol: "download", run: () => buildPlugin(app) });
        if (!item.official) actions.push({ label: uiMessage("移除插件","Remove plugin"), symbol: "trash", danger: true, run: () => confirmRemoval(uiMessage("移除插件","Remove plugin"), pluginName(item), async () => { await app.rpc("plugins.remove", { plugin_id: item.id, expected_revision: item.revision }); await refresh(); }) });
        actionSheet(pluginDisplayName(item), actions);
      }
    } catch (error) { notify(error.message, true); } finally { b.disabled = false; }
  };
  app.onPluginEvent = () => active() && refresh();
  await refresh();
}
