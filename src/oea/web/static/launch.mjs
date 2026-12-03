import { uiOption, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
const fileName = value => String(value || "").split(/[\\/]/).at(-1);
const englishModes = {"python-script":"Python script","python-module":"Python module","node-script":"Node.js script",program:"Executable"};
const modes = { "python-script": "Python 脚本", "python-module": "Python 模块", "node-script": "Node.js 脚本", program: "直接运行程序" };
const pythonMode = mode => mode.startsWith("python-");

export function argumentOptions(args) {
  const rows = [];
  let positional = false;
  for (let i = 0; i < args.length; i++) {
    const token = args[i];
    if (token === "--") positional = true;
    const match = !positional && token.match(/^(--?[^\s=]+)(?:=(.*))?$/s);
    if (!match || /^-\d/.test(token)) rows.push({ kind: "argument", value: token, enabled: true });
    else if (match[2] !== undefined) rows.push({ kind: "option", name: match[1], value: match[2], joined: true, enabled: true });
    else if (i + 1 < args.length && (!args[i + 1].startsWith("-") || /^-\d/.test(args[i + 1]))) {
      rows.push({ kind: "option", name: token, value: args[++i], joined: false, enabled: true });
    } else rows.push({ kind: "switch", name: token, enabled: true });
  }
  return rows;
}

export function describeLaunch(command, defaultMode = "python-script") {
  const argv = [...command], program = argv[0] || (defaultMode === "python-script" ? "python" : "");
  const base = fileName(program).toLowerCase();
  let mode = "program", entry = "", index = 1, flags = [];
  if (/^(python(?:\d+(?:\.\d+)*)?w?|py)(?:\.exe)?$/.test(base)) {
    while (["-B", "-u"].includes(argv[index])) flags.push(argv[index++]);
    if (argv[index] === "-m" && argv[index + 1]) { mode = "python-module"; entry = argv[index + 1]; index += 2; }
    else if (/\.pyw?$/i.test(argv[index] || "")) { mode = "python-script"; entry = argv[index++]; }
  } else if (/^(node|nodejs)(?:\.exe)?$/.test(base) && /\.[cm]?[jt]s$/i.test(argv[1] || "")) {
    mode = "node-script"; entry = argv[1]; index = 2;
  }
  if (!argv.length) { mode = defaultMode; flags = pythonMode(mode) ? ["-B"] : []; }
  if (mode === "program") { index = 1; flags = []; }
  return { mode, program, entry, flags, options: argumentOptions(argv.slice(index)) };
}

export function buildLaunch(model) {
  if (!model.program.trim()) throw new Error(languageLabel("请填写用于启动的程序。", "Enter the executable to launch."));
  if (model.mode !== "program" && !model.entry.trim()) throw new Error(model.mode === "python-module" ? languageLabel("请填写模块名称。", "Enter the module name.") : languageLabel("请填写需要运行的入口文件。", "Enter the entry file."));
  const args = [];
  if (pythonMode(model.mode)) args.push(...model.flags);
  if (model.mode === "python-module") args.push("-m");
  if (model.mode !== "program") args.push(model.entry);
  for (const row of model.options) {
    if (!row.enabled) continue;
    if (row.kind === "argument") args.push(row.value);
    else {
      if (!/^--?[^\s=]+$/.test(row.name)) throw new Error(languageLabel("选项名称应以 - 或 -- 开头，且不能包含空格。", "Option names must start with - or -- and contain no spaces."));
      if (row.kind === "switch") args.push(row.name);
      else if (row.joined) args.push(row.name + "=" + row.value);
      else args.push(row.name, row.value);
    }
  }
  return [model.program, ...args];
}

// Single-submit structured launch editor placed under advanced settings, with system file picking.
export function createLaunchEditor({ scope, getDraft, read, write, escape: esc, icon, render, purpose, defaultMode = "python-script", pick = null, markDirty = null }) {
  const views = new WeakMap();
  function view(draft) {
    if (!views.has(draft)) {
      const original = [...read(draft)];
      views.set(draft, {
        original,
        model: describeLaunch(original, defaultMode),
        touched: false,
        expanded: !original.length,
        advanced: false,
      });
    }
    return views.get(draft);
  }

  function syncDraft(draft) {
    const current = view(draft);
    current.touched = true;
    markDirty?.();
    try {
      const argv = buildLaunch(current.model);
      write(draft, argv);
    } catch {
      // Keep partial edits in model until form submit validates and commits.
    }
  }

  function optionRows(model) {
    return model.options.map((row, index) => `<div class="launch-option">
      <label class="check-row"><input type="checkbox" data-launch-option="enabled" data-index="${index}" ${row.enabled ? "checked" : ""}>${uiText("启用", "Enable")}</label>
      ${row.kind !== "argument" ? `<label class="field">${row.kind === "switch" ? uiText("开关名称", "Flag name") : uiText("选项名称", "Option name")}<input data-launch-option="name" data-index="${index}" data-focus="${scope}-option-${index}-name" value="${esc(row.name)}" ${uiAttr("placeholder", "例如 --mode", "e.g. --mode")}></label>` : ""}
      ${row.kind !== "switch" ? `<label class="field">${row.kind === "argument" ? uiText("附加参数", "Additional argument") : uiText("设置值", "Set value")}<input data-launch-option="value" data-index="${index}" data-focus="${scope}-option-${index}-value" value="${esc(row.value)}"></label>` : ""}
      <button type="button" class="icon-btn danger-text" data-action="launch-remove-option" data-index="${index}" ${uiAttr("title", "移除此参数", "Remove argument")} ${uiAttr("aria-label", "移除此参数", "Remove argument")}>${icon("trash")}</button>
    </div>`).join("");
  }

  function panel(draft = getDraft()) {
    const current = view(draft);
    const model = current.model;
    const enabledOptions = model.options.filter(row => row.enabled);
    const programLabel = pythonMode(model.mode) ? languageLabel("Python 运行程序", "Python executable") : model.mode === "node-script" ? languageLabel("Node.js 运行程序", "Node.js executable") : languageLabel("运行程序", "Executable");
    const summaryText = model.program
      ? `${languageLabel(modes[model.mode],englishModes[model.mode])} · ${fileName(model.program)}${model.entry ? " · " + fileName(model.entry) : ""}${enabledOptions.length ? ` · ${enabledOptions.length} ${languageLabel("项参数","arguments")}` : ""}`
      : languageLabel("尚未配置启动程序", "No executable configured");

    const programField = `<div class="field full">
      <label>${esc(programLabel)}</label>
      <div class="path-picker">
        <input data-launch-field="program" data-focus="${scope}-launch-program" value="${esc(model.program)}" placeholder="${pythonMode(model.mode) ? languageLabel("python 或本机 Python 程序路径", "python or the path to a Python executable") : model.mode === "node-script" ? languageLabel("node 或本机 Node.js 路径", "node or the path to a Node.js executable") : languageLabel("本机程序路径或可执行命令", "Local executable path or command")}" required>
        ${pick ? `<button type="button" class="icon-btn" data-action="launch-pick-program" ${uiAttr("title", "选择运行程序", "Choose executable")} ${uiAttr("aria-label", "选择运行程序", "Choose executable")}>${icon("file")}</button>` : ""}
      </div>
    </div>`;

    const entryField = model.mode !== "program" ? `<div class="field full">
      <label>${model.mode === "python-module" ? uiText("Python 模块名称", "Python module name") : uiText("入口脚本文件", "Entry script")}</label>
      <div class="path-picker">
        <input data-launch-field="entry" data-focus="${scope}-launch-entry" value="${esc(model.entry)}" placeholder="${model.mode === "python-module" ? languageLabel("例如 my_service.main", "e.g. my_service.main") : languageLabel("选择或粘贴脚本文件绝对路径", "Choose a script or paste its absolute path")}" required>
        ${pick && model.mode !== "python-module" ? `<button type="button" class="icon-btn" data-action="launch-pick-entry" ${uiAttr("title", "选择入口脚本", "Choose entry script")} ${uiAttr("aria-label", "选择入口脚本", "Choose entry script")}>${icon("file")}</button>` : ""}
      </div>
    </div>` : "";

    return `<details class="form-section form-advanced launch-settings" data-launch-scope="${scope}" data-launch-disclosure="expanded" ${current.expanded ? "open" : ""}>
      <summary>${scope === "agent" ? uiText("高级设置：本机启动方式", "Advanced launch settings") : uiText("高级设置：启动程序与参数", "Advanced executable and arguments")} · <span class="v2-muted">${esc(summaryText)}</span></summary>
      ${purpose ? `<p class="form-hint">${esc(purpose)}</p>` : ""}
      <div class="form-grid">
        <label class="field">${uiText("启动方式", "Launch method")}<select data-launch-field="mode" data-focus="${scope}-launch-mode">${Object.entries(modes).map(([mode, name]) => `<option value="${mode}" ${model.mode === mode ? "selected" : ""} ${uiOption(name,englishModes[mode])}>${languageLabel(name,englishModes[mode])}</option>`).join("")}</select></label>
        ${pythonMode(model.mode) ? `<div class="field"><label>${uiText("Python 运行选项", "Python options")}</label><div class="v2-actions"><label class="check-row"><input type="checkbox" data-launch-flag="-B" ${model.flags.includes("-B") ? "checked" : ""}>${uiText("不生成缓存 (-B)", "Disable bytecode cache (-B)")}</label><label class="check-row"><input type="checkbox" data-launch-flag="-u" ${model.flags.includes("-u") ? "checked" : ""}>${uiText("及时输出 (-u)", "Unbuffered output (-u)")}</label></div></div>` : ""}
        ${programField}
        ${entryField}
      </div>
      <div class="launch-options">${optionRows(model)}</div>
      <div class="launch-option-add">
        <label class="field">${uiText("添加启动参数", "Add launch argument")}<select data-launch-new-kind><option value="option" ${uiOption("带设置值的选项", "Option with a value")}>${languageLabel("带设置值的选项", "Option with a value")}</option><option value="switch" ${uiOption("开启或关闭的开关", "Boolean flag")}>${languageLabel("开启或关闭的开关", "Boolean flag")}</option><option value="argument" ${uiOption("按顺序传入的附加参数", "Positional argument")}>${languageLabel("按顺序传入的附加参数", "Positional argument")}</option></select></label>
        <button type="button" class="icon-btn" data-action="launch-add-option" ${uiAttr("title", "添加参数", "Add argument")} ${uiAttr("aria-label", "添加参数", "Add argument")}>${icon("plus")}</button>
      </div>
    </details>`;
  }

  function commit(draft = getDraft()) {
    const current = view(draft);
    if (!current.touched && read(draft).length) return read(draft);
    const command = buildLaunch(current.model);
    write(draft, command);
    return command;
  }

  async function action(name, element) {
    if (!name.startsWith("launch-") || element.closest("[data-launch-scope]")?.dataset.launchScope !== scope) return false;
    const draft = getDraft();
    const current = view(draft);
    if (name === "launch-remove-option") {
      current.model.options.splice(Number(element.dataset.index), 1);
      syncDraft(draft);
      render();
      return true;
    }
    if (name === "launch-add-option") {
      const kind = element.closest("[data-launch-scope]").querySelector("[data-launch-new-kind]").value;
      current.model.options.push({ kind, name: "", value: "", joined: false, enabled: true });
      current.expanded = true;
      syncDraft(draft);
      render();
      return true;
    }
    if (name === "launch-pick-program" && pick) {
      const picked = await pick("program", current.model.program);
      if (picked) {
        current.model.program = picked;
        syncDraft(draft);
        render();
      }
      return true;
    }
    if (name === "launch-pick-entry" && pick) {
      const picked = await pick("script", current.model.entry);
      if (picked) {
        current.model.entry = picked;
        syncDraft(draft);
        render();
      }
      return true;
    }
    return false;
  }

  function input(element) {
    if (element.closest("[data-launch-scope]")?.dataset.launchScope !== scope) return;
    const draft = getDraft();
    const current = view(draft), model = current.model, field = element.dataset.launchField;
    if (element.dataset.launchOption) {
      model.options[Number(element.dataset.index)][element.dataset.launchOption] = element.type === "checkbox" ? element.checked : element.value;
    }
    if (element.dataset.launchFlag) {
      const flag = element.dataset.launchFlag;
      if (!element.checked) model.flags = model.flags.filter(value => value !== flag);
      else if (!model.flags.includes(flag)) model.flags.push(flag);
    }
    if (field === "entry" || field === "program") model[field] = element.value;
    if (field === "mode" && element.value !== model.mode) {
      model.mode = element.value;
      model.entry = "";
      model.flags = pythonMode(model.mode) ? ["-B"] : [];
      model.program = pythonMode(model.mode) ? "python" : model.mode === "node-script" ? "node" : "";
    }
    syncDraft(draft);
  }

  function change(element) {
    if (element.closest("[data-launch-scope]")?.dataset.launchScope !== scope) return;
    if (element.dataset.launchField === "mode") render();
  }

  function toggle(element) {
    if (!element.isConnected || element.closest("[data-launch-scope]")?.dataset.launchScope !== scope) return;
    if (element.dataset.launchDisclosure) view(getDraft())[element.dataset.launchDisclosure] = element.open;
  }

  return { panel, action, input, change, toggle, commit };
}
