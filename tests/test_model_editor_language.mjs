import test from "node:test";
import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { createServer } from "node:http";
import { access, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { promisify } from "node:util";

const run = promisify(execFile);
async function browserPath() {
  const candidates = [
    process.env.OEA_TEST_BROWSER,
    process.env["ProgramFiles(x86)"] && join(process.env["ProgramFiles(x86)"], "Microsoft/Edge/Application/msedge.exe"),
    "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser",
  ].filter(Boolean);
  for (const path of candidates) {
    try { await access(path); return path; } catch (error) { if (error.code !== "ENOENT") throw error; }
  }
}

test("switching an open model editor to Chinese preserves its draft", async context => {
  const browser = await browserPath();
  if (!browser) return context.skip("Chromium browser unavailable");
  const fixture = "/tests/test_model_editor_language.html";
  const server = createServer(async (request, response) => {
    const path = request.url;
    if (path !== fixture && !/^\/src\/oea\/web\/static\/[\w-]+\.mjs$/.test(path)) {
      response.writeHead(404).end();
      return;
    }
    try {
      const data = await readFile(new URL(".." + path, import.meta.url));
      response.writeHead(200, { "Content-Type": path === fixture ? "text/html; charset=utf-8" : "text/javascript; charset=utf-8" }).end(data);
    } catch { response.writeHead(404).end(); }
  });
  const profile = await mkdtemp(join(process.env.OEA_BROWSER_TEST_TMP || tmpdir(), "oea-browser-"));
  try {
    await new Promise((resolve, reject) => server.once("error", reject).listen(0, "127.0.0.1", resolve));
    const url = `http://127.0.0.1:${server.address().port}${fixture}`;
    const { stdout } = await run(browser, ["--headless", "--disable-gpu", "--no-first-run", "--disable-sync", "--disable-background-networking",
      "--disable-extensions", "--user-data-dir=" + profile, "--virtual-time-budget=2500", "--dump-dom", url], { timeout: 30000, maxBuffer: 4 << 20 });
    assert.equal(stdout.match(/<output id="result">([\s\S]*?)<\/output>/)?.[1], "PASS");
  } finally {
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
    await rm(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
});
