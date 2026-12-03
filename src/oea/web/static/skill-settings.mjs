import { uiText, message as uiMessage, label as languageLabel, uiOption, uiAttr } from "./preferences.mjs";
/* Skills controller with default-global scope, optional project privacy, and guided picker. */
import { $, escape, icon, iconButton, rpc, notify, modal, element, confirmRemoval } from "./ui.mjs";
import { markdown } from "./markdown.mjs";
import { createSkillIntegration } from "./skill-directory.mjs";
import { FILTERS, pickPath, uiCall } from "./file-picker.mjs";

const controllers = new WeakMap();

export async function manageSkills(app, root) {
  let projects = controllers.get(app);
  if (!projects) { projects = new Map(); controllers.set(app, projects); }
  const project = app.state.project || null;
  const projectId = project?.id || null;
  const scopeKey = projectId || "__global__";
  let entry = projects.get(scopeKey);
  if (!entry) {
    const state = { project, projects: app.state.projects || [], skillRegistry: { items: [] }, skillDetail: null, skillDirectory: "", skillQuery: "", skillEpoch: 0, skillFiles: [] };
    const current = () => (app.state.project?.id || null) === projectId && app.state.page === "plugins" && app.state.pluginTab === "skills";
    let component;
    const draw = () => {
      const target = entry.root;
      if (!current() || !target?.isConnected) return;
      state.projects = app.state.projects || [];
      const focus = document.activeElement?.id, selection = document.activeElement?.selectionStart;
      target.className = "";
      target.innerHTML = component.page();
      target.onclick = async event => {
        const button = event.target.closest("[data-action]");
        if (!button || button.disabled) return;
        try { await component.action(button.dataset.action, button); }
        catch (error) { notify(error.message, true); }
      };
      target.oninput = event => component.input(event.target);
      target.onchange = async event => {
        try { await component.change?.(event.target); }
        catch (error) { notify(error.message, true); draw(); }
      };
      target.onsubmit = async event => {
        event.preventDefault();
        try { await component.submit(event); }
        catch (error) { notify(error.message, true); }
      };
      if (focus) {
        const input = target.querySelector('[id="' + CSS.escape(focus) + '"]');
        if (input) {
          input.focus({ preventScroll: true });
          if (selection != null && input.type === "search") input.setSelectionRange(selection, selection);
        }
      }
    };
    const load = async () => {
      const page = await rpc("skills.list", { project_id: projectId, limit: 25 });
      state.skillRegistry = {
        items: page.items.map(row => ({
          ...row.definition,
          directory: row.definition.path,
          revision: String(row.revision),
          bound_agents: row.bound_agents || [],
          plugin_bound: !!row.plugin_bound || !!row.definition.plugin_owner,
        })),
        cursor: page.cursor,
        has_more: page.cursor != null,
      };
      if ((app.state.project?.id || null) === projectId) {
        app.state.skills = page.items;
        app.refreshFrame();
      }
    };
    const showRemove = (skill, after) => confirmRemoval(uiMessage("删除技能","Delete skill"), uiMessage("删除 {0}","Delete {0}",skill.name), after);

    const showAdd = async openSkill => {
      const allProjects = app.state.projects || [];
      const content = element(`<div>
        <div class="field">
          <label><oea-label data-ui-zh="SKILL.md 或技能文件夹" data-ui-en="SKILL.md or skill folder">SKILL.md 或技能文件夹</oea-label></label>
          <div class="path-picker">
            <input id="manual-skill-path" ${uiAttr("placeholder","选择文件或文件夹，或粘贴路径","Choose a file or folder, or paste a path")} autocomplete="off" spellcheck="false">
            ${iconButton("file", uiMessage("选择 SKILL.md 文件","Choose SKILL.md"), { id: "pick-skill-file" })}
            ${iconButton("folder", uiMessage("选择技能文件夹","Choose skill folder"), { id: "pick-skill-folder" })}
            ${iconButton("search", uiMessage("读取技能预览","Preview skill"), { id: "inspect-skill-btn" })}
          </div>
        </div>
        ${allProjects.length ? `<label class="field"><oea-label data-ui-zh="可见范围" data-ui-en="Visibility">可见范围</oea-label><select id="skill-scope"><option value="" ${uiOption("全局可见","Globally visible")}>${uiText("全局可见","Globally visible")}</option>${allProjects.map(p => `<option value="${escape(p.id)}">${escape(p.name)}</option>`).join("")}</select></label>` : ""}
        <div id="skill-preview-box"></div>
        <footer class="dialog-footer">
          ${iconButton("check", uiMessage("添加技能","Add skill"), { id: "confirm-add-skill", className: "primary", disabled: true })}
        </footer>
      </div>`);
      const close = modal(uiMessage("添加技能","Add skill"), content, { size: "medium" });
      const manualInput = $("#manual-skill-path", content);
      const scopeSelect = $("#skill-scope", content);
      const previewBox = $("#skill-preview-box", content);
      const submitBtn = $("#confirm-add-skill", content);

      let inspected = null, directDir = "";

      async function inspect(rawPath) {
        const value = (rawPath || "").trim();
        if (!value) return;
        manualInput.value = value;
        previewBox.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
        submitBtn.disabled = true;
        directDir = "";
        try {
          inspected = await uiCall("/api/ui/skills/inspect-local", { body: { path: value } });
          const files = inspected.files || [];
          previewBox.innerHTML = `<div class="preview-card">
            <div class="preview-card-head">
              <div><h4>${escape(inspected.name)}</h4></div>
              <span class="meta-chip ${inspected.registered ? "ok" : "accent"}">${inspected.registered ? uiText("已登记","Registered") : `${files.length} ${uiText("个参考文件","reference files")}`}</span>
            </div>
            ${files.length ? `<ul class="preview-list">${files.slice(0, 12).map(f => `<li><span>${escape(f)}</span></li>`).join("")}</ul>` : ""}
          </div>`;
          submitBtn.disabled = !!inspected.registered;
        } catch (error) {
          inspected = null;
          if (error.code === "UI_HELPER_UNAVAILABLE") {
            directDir = value.replace(/[\\/]SKILL\.md$/i, "");
            previewBox.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
            submitBtn.disabled = !directDir;
          } else {
            previewBox.innerHTML = `<div class="integration-error">${escape(error.message)}</div>`;
            submitBtn.disabled = true;
          }
        }
      }

      $("#pick-skill-file", content).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "file", category: "skill_dir", title: languageLabel("选择 SKILL.md 文件","Choose SKILL.md"), filters: FILTERS.skillFile, currentValue: manualInput.value });
          if (!picked.cancelled) await inspect(picked.path);
        } catch (error) { notify(error.message, true); }
      };
      $("#pick-skill-folder", content).onclick = async () => {
        try {
          const picked = await pickPath({ mode: "folder", category: "skill_dir", title: languageLabel("选择技能文件夹","Choose skill folder"), currentValue: manualInput.value });
          if (!picked.cancelled) await inspect(picked.path);
        } catch (error) { notify(error.message, true); }
      };
      $("#inspect-skill-btn", content).onclick = () => inspect(manualInput.value);
      manualInput.onchange = () => { if (manualInput.value.trim()) inspect(manualInput.value); };

      submitBtn.onclick = async () => {
        const targetDir = directDir || inspected?.directory;
        if (!targetDir || submitBtn.disabled) return;
        submitBtn.disabled = true;
        try {
          const chosenScope = scopeSelect?.value || null;
          const saved = await rpc("skills.register_directory", { project_id: chosenScope, directory: targetDir });
          await load();
          close();
          if (!chosenScope || chosenScope === projectId) await openSkill(saved.definition.id);
          else draw();
          notify(uiMessage(`技能「${saved.definition.name}」已添加`,`Added skill ${saved.definition.name}`));
        } catch (error) {
          notify(error.message, true);
          submitBtn.disabled = false;
        }
      };
    };

    component = createSkillIntegration({
      state,
      escape,
      icon,
      markdown,
      rpc,
      toast: notify,
      render: draw,
      loadBootstrap: load,
      showRemove,
      showAdd,
    });
    const refresh = async fact => {
      if (!current()) return false;
      if (fact.kind === "skill.removed" && state.skillDetail?.id === fact.data.skill_id) { state.skillEpoch++; state.skillDetail = null; }
      await load();
      draw();
      return true;
    };
    entry = { load, draw, refresh };
    projects.set(scopeKey, entry);
  }
  app.onSkillEvent = fact => entry.refresh(fact);
  entry.root = root;
  await entry.load();
  entry.draw();
}
