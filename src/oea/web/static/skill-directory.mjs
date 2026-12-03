import { localizedText } from "./library.mjs";
import { message as uiMessage, label as languageLabel, uiText, uiOption, uiAttr } from "./preferences.mjs";
/* Shared Skill registration, visibility scope, and bounded Markdown previews. */
export function createSkillIntegration({ state, escape, icon, markdown, rpc, toast, render, loadBootstrap, showRemove, showAdd = null }) {
  const projectId = () => state.project?.id || null;
  const call = (name, params = {}) => rpc("skills." + name, { project_id: projectId(), ...params });
  const view = row => ({
    ...row.definition,
    directory: row.definition.path,
    revision: String(row.revision),
    bound_agents: row.bound_agents || [],
    metadata: row.metadata || {},
    plugin_bound: !!row.plugin_bound || !!row.definition.plugin_owner,
  });
  const frontmatter = /^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/;
  const scopeLabel = item => {
    if (item.plugin_bound) return uiMessage("插件 · 全局","Plugin · Global");
    if (!item.project_id) return uiMessage("全局","Global");
    const match = (state.projects || []).find(p => p.id === item.project_id);
    return match ? match.name : item.project_id;
  };

  function page() {
    const detail = state.skillDetail;
    if (detail) {
      const source = state.skillSource || "";
      const body = state.skillFile === "SKILL.md" ? source.replace(frontmatter, "") : source;
      const projects = state.projects || [];
      const scopeControl = detail.plugin_bound
        ? `<span class="badge"><oea-label data-ui-zh="插件绑定 · 全局" data-ui-en="Plugin binding · Global">插件绑定 · 全局</oea-label></span>`
        : projects.length
          ? `<label class="skill-scope-picker"><select data-skill-scope ${uiAttr("aria-label","可见范围","Visibility")}><option value="" ${!detail.project_id ? "selected" : ""} ${uiOption("全局可见","Globally visible")}>${uiText("全局可见","Globally visible")}</option>${projects.map(p => `<option value="${escape(p.id)}" ${detail.project_id === p.id ? "selected" : ""}>${escape(p.name)}</option>`).join("")}</select></label>`
          : `<span class="badge">${localizedText(scopeLabel(detail))}</span>`;
      return `<section class="panel-page mcp-page"><div class="page-heading"><div><button class="text-link" data-action="registry-skill-back"><oea-label data-ui-zh="← 返回技能列表" data-ui-en="← Back to skills">← 返回技能列表</oea-label></button><div class="skill-detail-title"><h1>${escape(detail.name)}</h1><span class="badge ${detail.enabled ? "" : "DISABLED"}">${detail.enabled ? uiText("已启用","Enabled") : uiText("已禁用","Disabled")}</span>${scopeControl}</div></div><div class="heading-actions"><button class="icon-btn" data-action="registry-skill-refresh" data-id="${escape(detail.id)}" ${uiAttr("title","刷新目录","Refresh directory")} ${uiAttr("aria-label","刷新目录","Refresh directory")}>${icon("refresh")}</button><button class="icon-btn" data-action="registry-skill-toggle" data-id="${escape(detail.id)}" ${detail.enabled ? uiAttr("title","禁用技能","Disable skill") : uiAttr("title","启用技能","Enable skill")} ${detail.enabled ? uiAttr("aria-label","禁用技能","Disable skill") : uiAttr("aria-label","启用技能","Enable skill")}>${icon("power")}</button><button class="icon-btn danger-text" data-action="registry-skill-delete" data-id="${escape(detail.id)}" ${uiAttr("title","删除 {0}","Delete {0}",detail.name)} ${uiAttr("aria-label","删除 {0}","Delete {0}",detail.name)}>${icon("trash")}</button></div></div><div class="form-section"><div class="document-foot"><span>${escape(detail.directory)}</span></div><div class="skill-picker">${["SKILL.md", ...(state.skillFolder ? [".."] : []), ...detail.resources.filter(path => path !== "SKILL.md")].map(path => `<button data-action="registry-skill-file" data-path="${escape(path)}" class="${state.skillFile === path ? "active" : ""}">${escape(path)}</button>`).join("")}</div><article class="markdown skill-markdown">${markdown(body)}</article>${state.skillOffset != null ? '<button class="btn" data-action="registry-skill-read-more"><oea-label data-ui-zh="继续读取" data-ui-en="Continue reading">继续读取</oea-label></button>' : ""}${state.skillFilesCursor ? '<button class="btn" data-action="registry-skill-more-files"><oea-label data-ui-zh="更多参考文件" data-ui-en="More reference files">更多参考文件</oea-label></button>' : ""}</div></section>`;
    }
    const registry = state.skillRegistry || { items: [] };
    const items = registry.items.filter(s => `${s.name} ${s.description}`.toLowerCase().includes((state.skillQuery || "").toLowerCase()));
    return `<section class="integration-directory"><header class="directory-bar"><h2><oea-label data-ui-zh="技能" data-ui-en="Skills">技能</oea-label></h2><div class="library-tools">
      <label class="library-search">${icon("search")}<input type="search" id="skill-registry-search" data-focus="skill-registry-search" value="${escape(state.skillQuery || "")}" ${uiAttr("aria-label","搜索技能","Search skills")} ${uiAttr("placeholder","搜索技能","Search skills")}></label>
      <button type="button" class="icon-btn primary" data-action="registry-skill-add" ${uiAttr("title","添加技能","Add skill")} ${uiAttr("aria-label","添加技能","Add skill")}>${icon("plus")}</button>
    </div></header>
    <div class="library-grid">${items.map(s => `<article class="library-row"><button class="library-entry skill-card-title" data-action="registry-skill-select" data-id="${escape(s.id)}"><span class="library-glyph pigment-ochre">${icon("book")}</span><span class="library-entry-text"><strong>${escape(s.name)}</strong><span class="row-subtext">${localizedText(scopeLabel(s))}</span></span></button>
      <span class="library-indicator ${s.enabled ? "is-ready" : ""}" role="img" ${s.enabled ? uiAttr("title","已启用","Enabled") : uiAttr("title","已禁用","Disabled")} ${s.enabled ? uiAttr("aria-label","已启用","Enabled") : uiAttr("aria-label","已禁用","Disabled")}></span>
      <details class="entry-menu"><summary ${uiAttr("aria-label","{0} · 更多操作","{0} · More actions",s.name)}>${icon("more")}</summary><div class="entry-menu-list">
      <button data-action="registry-skill-select" data-id="${escape(s.id)}">${icon("book")}${uiText("查看技能","View skill")}</button>
      <button class="danger-text" data-action="registry-skill-delete" data-id="${escape(s.id)}" ${uiAttr("aria-label","删除 {0}","Delete {0}",s.name)}>${icon("trash")}<oea-label data-ui-zh="删除" data-ui-en="Delete">删除</oea-label></button></div></details></article>`).join("") || `<div class="library-empty">${icon("book")}<h2>${state.skillQuery ? uiText("没有匹配的技能","No matching skills") : uiText("暂无技能","No skills yet")}</h2></div>`}</div>${registry.has_more ? '<button class="text-link" data-action="registry-skill-more"><oea-label data-ui-zh="加载更多" data-ui-en="Load more">加载更多</oea-label></button>' : ""}</section>`;
  }

  async function select(id) {
    const epoch = ++state.skillEpoch, project = projectId();
    const [saved, file, files] = await Promise.all([call("describe", { skill_id: id }), call("read", { skill_id: id }), call("files", { skill_id: id, limit: 25 })]);
    if (state.skillEpoch !== epoch || projectId() !== project) return;
    const detail = { ...view(saved), resources: files.items.map(item => item.path) };
    Object.assign(state, { skillDetail: detail, skillSource: file.text, skillFile: "SKILL.md", skillOffset: file.next_offset, skillSha: file.sha256, skillFolder: "", skillFiles: files.items, skillFilesCursor: files.after });
    render();
  }

  async function action(name, element) {
    const id = element.dataset.id;
    if (name === "registry-skill-add" && showAdd) { await showAdd(select); return; }
    if (name === "registry-skill-back") { state.skillEpoch++; state.skillDetail = null; render(); }
    if (name === "registry-skill-select") await select(id);
    if (name === "registry-skill-more" && state.skillRegistry?.cursor != null) {
      const page = await call("list", { cursor: state.skillRegistry.cursor, limit: 25 });
      state.skillRegistry = { items: [...state.skillRegistry.items, ...page.items.map(view)], cursor: page.cursor, has_more: page.cursor != null };
      render();
    }
    if (name === "registry-skill-refresh") {
      await call("refresh", { skill_id: id, expected_revision: Number(state.skillDetail.revision) });
      await loadBootstrap(); await select(id); toast(uiMessage("技能目录已刷新","Skill directory refreshed"));
    }
    if (name === "registry-skill-toggle") {
      await call("set_enabled", { skill_id: id, enabled: !state.skillDetail.enabled, expected_revision: Number(state.skillDetail.revision) });
      await loadBootstrap(); await select(id); toast(state.skillDetail.enabled ? uiMessage("技能已启用","Skill enabled") : uiMessage("技能已禁用","Skill disabled"));
    }
    if (name === "registry-skill-delete") {
      const skill = state.skillDetail?.id === id ? state.skillDetail : state.skillRegistry?.items.find(item => item.id === id);
      if (!skill) throw new Error(languageLabel("技能目录已变化，请重新加载。","The skill directory has changed. Reload to continue."));
      showRemove(skill, async () => {
        await call("remove", { skill_id: skill.id, expected_revision: Number(skill.revision) });
        if (state.skillDetail?.id === skill.id) { state.skillEpoch++; state.skillDetail = null; }
        await loadBootstrap(); render(); toast(uiMessage("技能已删除","Skill deleted"));
      });
    }
    if (name === "registry-skill-file") {
      const path = element.dataset.path;
      if (path === "..") return files(state.skillDetail.id, state.skillFolder.split("/").slice(0, -1).join("/"));
      const entry = state.skillFiles.find(item => item.path === path);
      if (entry?.directory) return files(state.skillDetail.id, path);
      await read(state.skillDetail.id, path);
    }
    if (name === "registry-skill-read-more") await read(state.skillDetail.id, state.skillFile, true);
    if (name === "registry-skill-more-files") await files(state.skillDetail.id, state.skillFolder, true);
  }

  async function change(e) {
    if (!e.hasAttribute("data-skill-scope") || !state.skillDetail) return;
    const nextProject = e.value || null;
    const detail = state.skillDetail;
    await rpc("skills.set_scope", { skill_id: detail.id, project_id: nextProject, expected_revision: Number(detail.revision) });
    await loadBootstrap();
    if (nextProject && nextProject !== projectId()) {
      state.skillEpoch++; state.skillDetail = null; render();
    } else {
      await select(detail.id);
    }
    toast(nextProject ? uiMessage("已设为项目私有","Visibility set to project only") : uiMessage("已设为全局可见","Visibility set to global"));
  }

  async function read(id, path, append = false) {
    const epoch = state.skillEpoch, detail = state.skillDetail;
    const page = await call("read", { skill_id: id, path, revision: Number(detail.revision), offset: append ? state.skillOffset : 0, limit: 8192 });
    if (state.skillEpoch !== epoch || state.skillDetail !== detail) return;
    if (append && state.skillSha !== page.sha256) throw new Error(languageLabel("参考文件已变化，请重新读取。","The reference file has changed. Reload it to continue."));
    Object.assign(state, { skillFile: path, skillSource: append ? state.skillSource + page.text : page.text, skillOffset: page.next_offset, skillSha: page.sha256 }); render();
  }

  async function files(id, path, append = false) {
    const epoch = state.skillEpoch, detail = state.skillDetail;
    const page = await call("files", { skill_id: id, path, after: append ? state.skillFilesCursor : "", limit: 25 });
    if (state.skillEpoch !== epoch || state.skillDetail !== detail) return;
    state.skillFolder = path; state.skillFiles = append ? [...state.skillFiles, ...page.items] : page.items; state.skillFilesCursor = page.after; detail.resources = state.skillFiles.map(item => item.path); render();
  }

  function input(e) {
    if (e.id === "skill-directory") state.skillDirectory = e.value;
    if (e.id === "skill-registry-search") { state.skillQuery = e.value; render(); }
  }

  async function submit(event) {
    if (event.target.id !== "skill-registry-form") return false;
    const directory = document.querySelector("#skill-directory").value.trim();
    const saved = await call("register_directory", { project_id: null, directory });
    const detail = saved.definition;
    state.skillDirectory = ""; await loadBootstrap(); await select(detail.id); toast(uiMessage("技能已添加","Skill added"));
    return true;
  }

  return { page, action, input, change, submit };
}
