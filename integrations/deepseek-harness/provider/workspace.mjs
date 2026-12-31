// Cordis services for a single Harness ACP process. Files and commands use the
// project's registered tools, including their existing receipts and approvals.
import { AsyncLocalStorage } from "node:async_hooks";
import { posix, win32 } from "node:path";

export const name = "project-runtime";
export const inject = ["agents", "tools", "systemPrompt", "sandboxPolicy", "approval", "web"];

function notify(event) {
  process.stdout.write(JSON.stringify({ jsonrpc: "2.0", method: "_oea/harness", params: event }) + "\n");
}

const prefix = "mcp__project__";
const commandTools = new Set(["exec_command", "write_stdin"]);

function commandText(page) {
  const { output_refs, ...status } = page;
  // A live command or unread output still needs its original handle and
  // byte cursors. Never turn an uncertain outcome into a completed command.
  if (page.state !== "exited" || !page.process_stopped || page.termination ||
      !Number.isInteger(page.exit_code) || output_refs.some(ref => !ref.available || ref.truncated ||
        page[ref.stream + "_next_offset"] < ref.saved_bytes)) {
    return JSON.stringify({ ...status, output_refs: output_refs.map(({ command_session_id, ...ref }) => ref) });
  }
  let text = page.stdout;
  if (page.stderr) text += (text && !text.endsWith("\n") ? "\n" : "") + "[stderr]\n" + page.stderr;
  if (!text) text = "(no output)";
  if (page.exit_code) text += (text.endsWith("\n") ? "" : "\n") + `[exit code: ${page.exit_code}]`;
  return text;
}

function projectError(error, name, args, internal) {
  if (!error.message.startsWith("{")) throw error;
  const page = JSON.parse(error.message);
  if (commandTools.has(name) && page.command_session_id) {
    // Native ripgrep distinguishes no matches (exit 1) from a failed search.
    if (internal && page.state === "exited" && page.process_stopped) return page;
    throw new Error(commandText(page));
  }
  const detail = page.error;
  if (name === "edit_file" && args.operation === "read" && detail?.code === "NOT_FOUND") {
    throw new Error(`cannot read "${args.path}": not found`);
  }
  if (detail?.safe_message) throw new Error(detail.safe_message);
  throw error;
}

function projectRegistry(ctx) {
  // Harness checks a tool's identity against the current model step. Keep
  // one view per definition and resolve the original in the calling scope.
  const views = new WeakMap();
  let root;
  function offer(tool) {
    if (!tool?.name.startsWith(prefix)) return tool;
    if (views.has(tool)) return views.get(tool);
    const key = tool.name.slice(prefix.length);
    const business = key.includes("__");
    const view = { ...tool, origin: tool, name: business ? "mcp__" + key : key };
    if (!business) view.execute = async (args, exec) => {
      try {
        const result = await tool.execute(args, exec);
        if (!commandTools.has(key)) return result;
        const text = commandText(JSON.parse(result.content[0].text));
        return { content: [{ type: "text", text }] };
      } catch (error) {
        return projectError(error, key, args, false);
      }
    };
    views.set(tool, view);
    return view;
  }
  ctx.tools.setHosts({
    include(source) {
      root = source;
      return () => { root = undefined; };
    },
    getAll: scope => root.getAll(scope).map(offer),
    get(name, scope) {
      const key = name.startsWith("mcp__") ? name.slice(5) : name;
      const projected = offer(root.get(prefix + key, scope));
      if (projected?.name === name) return projected;
      return name.startsWith(prefix) ? undefined : root.get(name, scope);
    },
  });
  return {
    get: (name, scope) => root.get(prefix + name, scope),
    list: scope => root.getAll(scope).filter(tool => tool.name.startsWith(prefix)),
  };
}

function projectFiles(cwd, path, call, calls) {
  const resolve = value => {
    if (typeof value !== "string" || !value.trim() || value.includes("\0")) throw new Error("Invalid path");
    const displayPath = path.isAbsolute(value) ? value : cwd + path.sep + value;
    return { displayPath };
  };
  const edit = args => call("edit_file", args);
  async function contents(first) {
    const parts = [first.text];
    let cursor = first.next_offset;
    while (cursor != null) {
      const source = first.draft_id ? { draft_id: first.draft_id } : { path: first.path };
      const page = await edit({ operation: "read", ...source, offset: cursor, limit: 65536 });
      if ((!first.draft_id && page.baseline.sha256 !== first.baseline.sha256) ||
          (page.next_offset != null && page.next_offset <= cursor)) throw new Error("File changed during read");
      parts.push(page.text);
      cursor = page.next_offset;
    }
    return parts.join("");
  }
  async function change(target, replace) {
    const draft = await edit({ operation: "open", path: target.displayPath, limit: 65536 });
    const draft_id = draft.draft_id;
    const before = draft.baseline.exists ? await contents(draft) : null;
    let after;
    try {
      after = replace(before);
    } catch (error) {
      await edit({ operation: "discard", draft_id });
      throw error;
    }
    await edit({ operation: "write", draft_id, content: after });
    const receipt = await edit({ operation: "commit", draft_id });
    return { before, after, version: receipt.event_id };
  }
  return {
    resolve(value, options) {
      // ACP resolves its own session-store directory before publishing an
      // agent. Never reinterpret that path using the work computer's syntax.
      // A model tool always resolves against the project, even for that name.
      if (!calls.getStore() && options?.cwd === undefined) {
        if (value !== process.cwd()) throw new Error("Unexpected session directory");
        return { displayPath: value };
      }
      return resolve(value);
    },
    processPath: target => target.displayPath,
    async readRegular(value) {
      const entry = await edit({ operation: "read", path: resolve(value).displayPath, limit: 65536 });
      return { status: "file", target: resolve(entry.path), content: await contents(entry),
        info: { type: "file", size: entry.bytes, version: entry.baseline.sha256 } };
    },
    async writeText(target, text) {
      const outcome = await change(target, () => text);
      return { ...outcome, operation: outcome.before == null ? "create" : "update" };
    },
    editText(target, { oldString, newString, replaceAll }) {
      return change(target, before => {
        if (before == null || !oldString || !before.includes(oldString)) throw new Error("Text not found");
        const parts = before.split(oldString);
        if (!replaceAll && parts.length !== 2) throw new Error("More than one match. Include more context.");
        return parts.join(newString);
      });
    },
  };
}

function projectSearch(rg, cwd, call, calls) {
  return {
    async spawn({ argv, stdio, signal }) {
      const exec = calls.getStore();
      if (!rg || !["glob", "grep"].includes(exec?.name) || argv[1] !== "--no-config") {
        throw new Error("Search unavailable");
      }
      const collected = {};
      const done = (async () => {
        // The project command session has an input pipe. Without a path,
        // ripgrep would wait for that pipe instead of searching the cwd.
        const args = [rg, ...argv.slice(1)];
        if (exec.name === "grep" && !args.includes("--")) args.push("--", ".");
        let page = await call("exec_command", { argv: args, cwd, yield_time_ms: 20000 });
        const output = { stdout: "", stderr: "" };
        const lossy = { stdout: false, stderr: false };
        while (true) {
          signal.throwIfAborted();
          for (const { stream, truncated } of page.output_refs) {
            if (truncated) lossy[stream] = true;
            if (!lossy[stream]) {
              output[stream] += page[stream];
              lossy[stream] = page[stream + "_next_offset"] > stdio[stream].maxBytes;
            }
          }
          const remaining = page.output_refs.some(item =>
            !lossy[item.stream] && page[item.stream + "_next_offset"] < item.saved_bytes);
          if (page.state === "exited" && !remaining) break;
          if (!["running", "starting", "exited"].includes(page.state)) throw new Error("Search interrupted");
          page = await call("write_stdin", { command_session_id: page.command_session_id,
            stdout_offset: page.stdout_next_offset, stderr_offset: page.stderr_next_offset, yield_time_ms: 20000 });
        }
        if (!page.process_stopped || page.termination) throw new Error("Search interrupted");
        for (const stream of ["stdout", "stderr"]) {
          collected[stream] = { readFrom: () => ({ text: output[stream], lossy: lossy[stream] }) };
        }
        return { exitCode: page.exit_code, signal: null };
      })();
      return { done, collected };
    },
  };
}

function installWeb(ctx, bindings, call) {
  // Harness owns query validation, merging, HTML conversion and presentation.
  // Each provider request is a normal project MCP call with its own receipt.
  async function request(binding, value, signal) {
    const args = { [binding.key]: binding.key === "queries" ? [value] : value };
    return call(binding.name, args, signal);
  }
  if (bindings.search) ctx.web.registerSearchProvider({
    id: "project",
    available: () => true,
    async search({ query }, signal) {
      const result = await request(bindings.search, query, signal);
      const data = result.structuredContent;
      if (Array.isArray(data?.sources)) return data;
      const content = result.content.filter(item => item.type === "text").map(item => item.text).join("\n");
      if (!content) throw new Error("No project search result");
      return { content, sources: [], truncated: false };
    },
  });
  if (bindings.fetch) ctx.web.registerFetchProvider({
    id: "project",
    available: () => true,
    async fetch({ url }, signal) {
      const result = await request(bindings.fetch, url, signal);
      // Some MCP servers return the same page object as one JSON text
      // block. Plain page text alone does not attest an HTTP response.
      const data = result.structuredContent ?? (result.content.length === 1 &&
        result.content[0].type === "text" ? JSON.parse(result.content[0].text) : null);
      // A different target or a redirect must never trigger a local fetch.
      if (data?.url !== url || !Number.isInteger(data.statusCode) || data.statusCode < 100 ||
          data.statusCode > 599 || (data.statusCode >= 300 && data.statusCode < 400) ||
          !["html", "text"].includes(data.body?.kind) || typeof data.body.content !== "string" ||
          typeof data.truncated !== "boolean") {
        throw new Error("Expected a project page with its original URL, status and body");
      }
      return data;
    },
  });
}

function installChildren(ctx, calls, registry) {
  ctx.on("subagent/start", info => {
    const parent = ctx.agents.get(info.parentSessionId);
    const child = ctx.agents.get(info.id);
    if (!parent || !child) throw new Error("Missing native subagent binding");
    const { mode } = ctx.sandboxPolicy.resolve({ session: parent.session });
    if (mode === "read-only" && ctx.sandboxPolicy.resolve({ session: child.session }).mode !== mode) {
      child.session.append("sandbox/mode", { mode });
    }
    for (const tool of registry.list(parent)) {
      if (tool.name !== prefix + "reply_to_group") child.ctx.tools.register(tool);
    }
    child.ctx.tools.restrict({ deny: ["subagent"] });
    const invocation = calls.getStore();
    const description = invocation?.name === "subagent" && invocation.arguments.description;
    notify({ type: "started", id: info.id, parent: info.parentSessionId,
      title: child.session.header.title || description || "Subagent" });
  });
  ctx.on("subagent/end", info => {
    const text = info.stopReason === "completed"
      ? (info.lastAssistantMessage ?? []).filter(item => item.type === "text").map(item => item.text).join("")
      : "";
    notify({ type: "ended", id: info.id, parent: info.parentSessionId, reason: info.stopReason, text });
  });
}

function installPolicy(ctx) {
  let change = JSON.parse(process.env.OEA_HARNESS_SWITCH ?? "null");
  delete process.env.OEA_HARNESS_SWITCH;
  ctx.on("agent/created", ({ agent }) => {
    const session = agent.session;
    if (session.header.origin === "subagent") return;
    // Harness persists these two session overrides as native log events.
    // Read their effective values from the services, including on resume.
    if (change?.id === session.id) {
      if (change.permission) session.append("sandbox/mode", { mode: change.permission });
      if (change.review) session.append("approval/policy", { policy: change.review });
      change = null;
    }
    const { mode, workspaceRoot } = ctx.sandboxPolicy.resolve({ session });
    notify({ type: "policy", id: session.id, project: workspaceRoot,
      permission: mode, review: ctx.approval.effectivePolicy(session),
      defaults: { permission: ctx.sandboxPolicy.defaultMode, review: ctx.approval.config.policy } });
  });
}

export async function apply(ctx, config) {
  const path = config.windows ? win32 : posix;
  const cwd = config.project;
  const calls = new AsyncLocalStorage();
  const registry = projectRegistry(ctx);
  ctx.on("tools/execute", (exec, next) => calls.run(exec, next));
  async function call(name, args, signal) {
    const exec = calls.getStore();
    if (!exec?.agent) throw new Error("No active tool call");
    exec.signal.throwIfAborted();
    signal?.throwIfAborted();
    const tool = registry.get(name, exec.agent);
    if (!tool) throw new Error("Project tool unavailable");
    if (name.includes("__")) return tool.execute(args, { ...exec, signal });
    try {
      const result = await tool.execute(args, exec);
      return JSON.parse(result.content[0].text);
    } catch (error) {
      return projectError(error, name, args, true);
    }
  }
  ctx.provide("fs", projectFiles(cwd, path, call, calls));
  if (config.rg) ctx.provide("subprocess", projectSearch(config.rg, cwd, call, calls));
  ctx.provide("workingDirectory", {
    defaultDirectory: cwd,
    get: () => cwd,
    host: () => undefined,
    async ensure(agent, signal) {
      signal?.throwIfAborted();
      return cwd;
    },
    async set(agent, directory, signal) {
      signal?.throwIfAborted();
      // In-process children always inherit the prepared project. The spawn
      // tool does not accept an independent work directory.
      if (agent.session.header.origin !== "subagent" && directory !== cwd) throw new Error("Fixed work directory");
      return cwd;
    },
  });
  installChildren(ctx, calls, registry);
  installPolicy(ctx);
  installWeb(ctx, config.web, call);
  ctx.provide("projectRuntime", { cwd });
  notify({ type: "ready" });
}
