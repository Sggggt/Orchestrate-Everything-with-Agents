import test from "node:test";
import assert from "node:assert/strict";
import { chooseBrowserFile, prepareBrowserSave } from "../src/oea/web/static/browser-files.mjs";
import { preserveAdvancedModelFields, modelPriceValue } from "../src/oea/web/static/api-box.mjs";

test("browser picker cancellation produces no upload or file write", async t => {
  const previous = globalThis.showOpenFilePicker;
  t.after(() => previous === undefined ? delete globalThis.showOpenFilePicker : globalThis.showOpenFilePicker = previous);
  globalThis.showOpenFilePicker = async () => { throw Object.assign(new Error("cancelled"), { name: "AbortError" }); };
  assert.equal(await chooseBrowserFile(), null);
});

test("save opens the browser dialog before content generation and commits the chosen stream", async t => {
  const previous = globalThis.showSaveFilePicker;
  t.after(() => previous === undefined ? delete globalThis.showSaveFilePicker : globalThis.showSaveFilePicker = previous);
  const events = [];
  globalThis.showSaveFilePicker = async options => {
    events.push(["choose", options.suggestedName]);
    return { name: "chosen.json", createWritable: async () => ({ write: async blob => events.push(["write", await blob.text()]), close: async () => events.push(["close"]) }) };
  };
  const destination = await prepareBrowserSave({ filename: "config.json" });
  events.push(["generate"]);
  await destination.write(new Blob(["configuration"]));
  assert.equal(destination.filename, "chosen.json");
  assert.deepEqual(events, [["choose", "config.json"], ["generate"], ["write", "configuration"], ["close"]]);
});

test("editing visible model controls preserves unshown usage configuration", () => {
  const changed = preserveAdvancedModelFields({ protocol: "openai", base_url: "https://example.invalid/v1", model: "m", usage_format: "anthropic", temperature: 0.8, context_window_tokens: 16000 }, { max_output_tokens: 4096 });
  assert.equal(changed.usage_format, "anthropic");
  assert.equal(changed.temperature, undefined);
  assert.equal(changed.context_window_tokens, undefined);
  assert.equal(changed.base_url, undefined);
});

test("pricing inputs retain their decimal precision", () => {
  assert.equal(modelPriceValue("0.1000000000000000001"), "0.1000000000000000001");
  assert.equal(modelPriceValue(""), null);
  assert.throws(() => modelPriceValue("-1"));
});
