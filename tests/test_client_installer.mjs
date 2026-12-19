import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

// Only the rendered controls and dialogs are stubbed. Clicks use the production
// handlers and uiCall, including its HTTP method, serialized body and errors.
function element() {
  const buttons = new Map();
  return {
    children: [],
    append(child) { this.children.push(child); },
    querySelector(selector) {
      if (!buttons.has(selector)) buttons.set(selector, {
        disabled: false,
        setAttribute(key, value) { this[key] = value; },
        removeAttribute(key) { delete this[key]; },
        click() { if (!this.disabled) return this.onclick(); },
      });
      return buttons.get(selector);
    },
  };
}

test("client plugin installation", async t => {
  const hooks = registerHooks({ load(url, context, next) {
    if (!url.endsWith("/ui.mjs")) return next(url, context);
    return { format: "module", shortCircuit: true, source: `
      export * from ${JSON.stringify(url + "?installer-test")};
      export const {element, modal, notify} = globalThis.__installerUI;` };
  } });
  const dialogs = [], notices = [];
  let opened;
  globalThis.__installerUI = {
    element,
    modal(title, content) {
      dialogs.push(content);
      opened?.resolve(content);
      const close = () => { dialogs.pop(); close.onclose?.(); };
      return close;
    },
    notify(message, error = false) { notices.push({ message: String(message), error }); },
  };
  t.after(() => { hooks.deregister(); delete globalThis.__installerUI; });
  const { showClientInstaller } = await import("../src/oea/web/static/mcp-onboarding.mjs");
  async function start(ctx, clientIndex, responses) {
    const requests = [];
    ctx.mock.method(globalThis, "fetch", async (url, options) => {
      if (url === "/api/ui/clients") {
        assert.equal(options.method, "GET");
        return Response.json({result: {items: [{name:"Codex",id:"codex"}, {name:"Antigravity",id:"antigravity"},
          {name:"Sample",id:"sample"}]}});
      }
      assert.equal(url, "/api/ui/clients/install");
      assert.equal(options.method, "POST");
      requests.push(JSON.parse(options.body));
      assert.ok(responses.length, "unexpected install request");
      return Response.json(await responses.shift());
    });
    opened = null;
    dialogs.length = notices.length = 0;
    await showClientInstaller();
    return { button: dialogs[0].children[clientIndex].querySelector("button"), requests };
  }
  const installed = { result: { installed: true, requires_client_reload: true } };
  await t.test("renders a third integration from the host catalog", async ctx => {
    const {button, requests} = await start(ctx, 2, [installed]);
    await button.click();
    assert.deepEqual(requests, [{client: "sample"}]);
  });
  const conflict = { error: { code: "INTEGRATION_CONFLICT", safe_message: "Conflict" } };

  await t.test("a second click cannot duplicate a pending or successful install", async ctx => {
    const response = Promise.withResolvers();
    const { button, requests } = await start(ctx, 0, [response.promise]);
    const installing = button.click();
    button.click();
    assert.equal(button.disabled, true);
    assert.equal(button["aria-busy"], "true");
    response.resolve(installed);
    await installing;
    button.click();
    assert.deepEqual(requests, [{ client: "codex" }]);
    assert.equal(button.disabled, true);
    assert.equal(button["aria-busy"], undefined);
    assert.match(notices.at(-1).message, /重新加载 Codex/);
  });

  await t.test("cancel preserves the conflict and only confirmation submits a replacement", async ctx => {
    const { button, requests } = await start(ctx, 1, [conflict, conflict, installed]);
    opened = Promise.withResolvers();
    const first = button.click();
    (await opened.promise).querySelector("[data-cancel]").click();
    await first;
    assert.equal(button.disabled, false);
    assert.deepEqual(requests, [{ client: "antigravity" }]);

    opened = Promise.withResolvers();
    const second = button.click();
    const confirmation = await opened.promise;
    assert.deepEqual(requests, [{ client: "antigravity" }, { client: "antigravity" }]);
    confirmation.querySelector("[data-replace]").click();
    await second;
    assert.equal(requests.length, 3);
    assert.deepEqual(requests[2], { client: "antigravity", replace: true });
    assert.equal(button.disabled, true);
  });

  await t.test("an unavailable client profile can be retried without replacement", async ctx => {
    const unavailable = { error: { code: "CLIENT_PROFILE_UNAVAILABLE", safe_message: "Profile in use" } };
    const { button, requests } = await start(ctx, 0, [unavailable, installed]);
    await button.click();
    assert.equal(button.disabled, false);
    assert.equal(notices.at(-1).error, true);
    assert.match(notices.at(-1).message, /关闭 Codex/);
    await button.click();
    assert.deepEqual(requests, [{ client: "codex" }, { client: "codex" }]);
    assert.equal(button.disabled, true);
    assert.equal(notices.at(-1).error, false);
  });
});
