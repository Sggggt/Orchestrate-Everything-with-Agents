import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { readFileSync } from "node:fs";
import { switchPreference } from "../src/oea/web/static/preferences.mjs";

test("display preferences update labels in place and survive a reload", () => {
  const root = { dataset: {}, style: {} };
  const node = { dataset: { uiZh: "设置", uiEn: "Settings" } };
  const editor = { value: "未保存的草稿", selectionStart: 2 };
  const document = { documentElement: root, activeElement: editor,
    querySelectorAll: selector => selector === "[data-ui-en]" ? [node] : [] };
  const values = new Map();
  const localStorage = { getItem: key => values.get(key), setItem: (key,value) => values.set(key,value) };
  const bootstrap = readFileSync(new URL("../src/oea/web/static/preferences-bootstrap.js", import.meta.url), "utf8");
  const reload = () => vm.runInNewContext(bootstrap, { document, localStorage });
  Object.assign(globalThis, { document, localStorage });
  try {
    reload();
    assert.equal(root.lang, "zh-CN");
    assert.equal(root.dataset.theme, "light");
    switchPreference({ dataset: { preference: "language" } });
    switchPreference({ dataset: { preference: "theme" } });
    reload();
    assert.equal(root.lang, "en");
    assert.equal(node.textContent, "Settings");
    assert.equal(root.style.colorScheme, "dark");
    switchPreference({ dataset: { preference: "language" } });
    assert.equal(node.textContent, "设置");
    assert.equal(document.activeElement, editor);
    assert.equal(editor.value, "未保存的草稿");
    assert.equal(editor.selectionStart, 2);
  } finally {
    delete globalThis.document;
    delete globalThis.localStorage;
  }
});

test("workspace localization keeps user names and interpolated values literal", async () => {
  const { shell, overview } = await import("../src/oea/web/static/workbench-shell.mjs");
  const { uiText, uiAttr } = await import("../src/oea/web/static/preferences.mjs");
  globalThis.document = { documentElement: { lang: "en", dataset: { theme: "dark" } } };
  try {
    const agent = { id: "agent", name: "设置", enabled: true, execution: { program: [] } };
    const state = { page: "overview", project: { id: "p", name: "项目设置" },
      projects: [], sessions: [], openTabs: [], agents: [{ definition: agent }],
      instances: [], runs: [], artifacts: [], summary: {}, attentionRuns: [] };
    const frame = shell(state);
    const page = overview(state);
    assert.match(frame, /class="breadcrumb-root">项目设置<\/span>/);
    assert.match(frame, />Workbench<\/oea-label>/);
    assert.match(page, /<h3 class="agent-card-name"><span title="设置">设置<\/span>/);
    assert.match(page, /aria-label="Configure 设置"/);
    assert.match(page, />Recent tasks<\/oea-label>/);
    const hostileName = '<b title="设置">工作区</b>';
    assert.doesNotMatch(uiText("删除 {0}", "Delete {0}", hostileName), /<b\b/);
    assert.match(uiAttr("aria-label", "删除 {0}", "Delete {0}", hostileName), /Delete &lt;b title=&quot;设置&quot;&gt;工作区/);
  } finally {
    delete globalThis.document;
  }
});

test("drawer preferences leave the open form and its unsaved input in place", async () => {
  const { modal } = await import("../src/oea/web/static/ui.mjs");
  const root = { lang: "zh-CN", dataset: { theme: "light" }, style: {} };
  const editor = { value: "", focus() { document.activeElement = this; } };
  const form = { querySelector: () => editor };
  const body = { append(node) { this.content = node; } };
  const close = {};
  const layer = { addEventListener() {}, querySelector(selector) {
    return { ".dialog-body": body, ".v2-drawer": {}, "[data-dialog-close]": close }[selector];
  } };
  const stack = { append(node) { this.current = node; } };
  const template = { content: { firstElementChild: layer } };
  globalThis.document = { documentElement: root, createElement: () => template,
    querySelector: () => stack, querySelectorAll: () => [] };
  try {
    modal("Configuration", form);
    assert.match(template.innerHTML, /class="dialog-header-actions".*data-preference="language".*data-preference="theme".*data-dialog-close/);
    editor.value = "设置 <draft>";
    for (const preference of ["language", "theme", "language"]) {
      switchPreference({ dataset: { preference } });
      assert.equal(stack.current, layer);
      assert.equal(body.content.querySelector("input"), editor);
      assert.equal(document.activeElement, editor);
      assert.equal(editor.value, "设置 <draft>");
    }
    assert.equal(root.dataset.theme, "dark");
  } finally {
    delete globalThis.document;
  }
});
