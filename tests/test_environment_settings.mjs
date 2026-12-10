import test from "node:test";
import assert from "node:assert/strict";
import {registerHooks} from "node:module";

test("advanced environment renders editable workspace fields in its own details", async t => {
  const grid = {children: [], append(value) {this.children.push(value);}};
  let markup;
  globalThis.__environmentElement = html => {markup = html; return {querySelector: selector => selector === ".form-grid" ? grid : null};};
  const hook = registerHooks({load(url, context, next) {
    if (url.endsWith("/ui.mjs")) return {format:"module", shortCircuit:true,
      source:`export * from ${JSON.stringify(url + "?environment-test")}; export const element=html=>globalThis.__environmentElement(html);`};
    return next(url, context);
  }});
  t.after(() => {hook.deregister(); delete globalThis.__environmentElement;});
  const {renderAdvancedEnvironment} = await import("../src/oea/web/static/settings.mjs");
  const fields = {children: [], append(value) {this.children.push(value);}};
  const rendered = [];
  renderAdvancedEnvironment(fields, (path, schema, target) => {rendered.push(path.join(".")); target.append({path});});
  assert.equal(fields.children.length, 1);
  assert.match(markup, /<details/);
  assert.match(markup, /高级工作环境/);
  for (const name of ["read_scope", "environment_mode", "denied_directories", "work", "writable_project_paths", "writable_directories", "shell", "environment"]) {
    assert.ok(rendered.includes("workspace." + name));
  }
  assert.equal(grid.children.length, rendered.length);
});
