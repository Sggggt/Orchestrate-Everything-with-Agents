import { localizedText } from "./library.mjs";
import { $, consumerId, controlProtocol, element, escape, icon, iconButton, notify } from "./ui.mjs";
import { message as uiMessage, uiText, label as languageLabel, uiAttr } from "./preferences.mjs";
/* Shared local file/folder/save picker and desktop workbench helper client. */
import { chooseBrowserFile, downloadBlob } from "./browser-files.mjs";

const DIR_PREFIX = "oea-picker-dir:";

export const FILTERS = {
  pluginZip: [["插件压缩包 (*.zip)", "*.zip"], ["所有文件 (*.*)", "*.*"]],
  catalogJson: [["插件清单 (*.json)", "*.json"], ["所有文件 (*.*)", "*.*"]],
  clientConfig: [["客户端配置 (*.toml;*.json)", "*.toml;*.json"], ["TOML (*.toml)", "*.toml"], ["JSON (*.json)", "*.json"], ["所有文件 (*.*)", "*.*"]],
  mcpConfig: [["MCP 配置 (*.json)", "*.json"], ["所有文件 (*.*)", "*.*"]],
  skillFile: [["技能说明 (SKILL.md)", "SKILL.md"], ["Markdown (*.md)", "*.md"], ["所有文件 (*.*)", "*.*"]],
  script: [["脚本与程序", "*.py;*.pyw;*.js;*.mjs;*.cjs;*.ts;*.exe;*.cmd;*.bat;*.ps1;*.sh"], ["Python (*.py)", "*.py;*.pyw"], ["Node.js (*.js;*.mjs;*.ts)", "*.js;*.mjs;*.cjs;*.ts"], ["所有文件 (*.*)", "*.*"]],
  program: [["可执行程序", "*.exe;*.cmd;*.bat;*.com;*.sh"], ["所有文件 (*.*)", "*.*"]],
};
const englishFilterNames = {
  "插件压缩包 (*.zip)":"Plugin archives (*.zip)", "所有文件 (*.*)":"All files (*.*)",
  "插件清单 (*.json)":"Plugin manifests (*.json)", "客户端配置 (*.toml;*.json)":"Client configuration (*.toml;*.json)",
  "MCP 配置 (*.json)":"MCP configuration (*.json)", "技能说明 (SKILL.md)":"Skill instructions (SKILL.md)",
  "脚本与程序":"Scripts and programs", "可执行程序":"Executables",
};


export function rememberDirectory(category, dir) {
  if (!category || !dir) return;
  try { localStorage.setItem(DIR_PREFIX + category, dir); } catch { /* ignore storage restrictions */ }
}

export function recalledDirectory(category) {
  if (!category) return null;
  try { return localStorage.getItem(DIR_PREFIX + category) || null; } catch { return null; }
}

function parentOf(value) {
  if (!value) return null;
  const cleaned = String(value).trim().replace(/[\\/]+$/, "");
  const index = Math.max(cleaned.lastIndexOf("/"), cleaned.lastIndexOf("\\"));
  return index > 0 ? cleaned.slice(0, index) : null;
}

export async function uiCall(path, { method = "POST", body = undefined, rawBody = undefined, contentType = "application/json" } = {}) {
  const headers = { "X-OEA-Protocol-Version": controlProtocol, "X-OEA-Consumer-ID": consumerId() };
  if (rawBody !== undefined) headers["Content-Type"] = contentType;
  else if (body !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: rawBody !== undefined ? rawBody : body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new Error(languageLabel("无法连接本地服务，请确认 OEA 宿主正在运行。", "Cannot connect. Check that the OEA host is running."));
  }
  const payload = await response.json().catch(() => null);
  if (payload?.error) {
    throw Object.assign(new Error(payload.error.safe_message || languageLabel("操作失败", "Operation failed")), payload.error);
  }
  if (response.status === 404) {
    throw Object.assign(new Error(languageLabel("当前运行中的本地服务尚未加载新接口，请重启本地 OEA 服务（仍可手动粘贴路径）。", "Restart OEA to load the new interface, or paste a path manually.")), { code: "UI_HELPER_UNAVAILABLE", status: 404 });
  }
  if (!response.ok) throw new Error(languageLabel("本地服务暂不可用", "Local service unavailable"));
  return payload?.result;
}

export async function uiDownload(path, body, fallbackName = "download.bin", destination = null) {
  const headers = {
    "Content-Type": "application/json",
    "X-OEA-Protocol-Version": controlProtocol,
    "X-OEA-Consumer-ID": consumerId(),
  };
  let response;
  try {
    response = await fetch(path, { method: "POST", headers, body: JSON.stringify(body) });
  } catch {
    throw new Error(languageLabel("无法连接本地服务，请确认 OEA 宿主正在运行。", "Cannot connect. Check that the OEA host is running."));
  }
  if (response.status === 404) {
    throw Object.assign(new Error(languageLabel("当前运行中的本地服务尚未加载 ZIP 导出接口，请重启本地 OEA 服务。", "Restart OEA to enable ZIP export.")), { code: "UI_HELPER_UNAVAILABLE", status: 404 });
  }
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(payload?.error?.safe_message || languageLabel("下载失败", "Download failed"));
  }
  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="([^"]+)"/);
  const filename = match?.[1] || fallbackName;
  if (destination) await destination.write(blob);
  else downloadBlob(blob, filename);
  return { filename: destination?.filename || filename, bytes: blob.size };
}

export async function pickPath({
  mode = "file",
  category = "general",
  title = "",
  filters = [],
  defaultName = "",
  currentValue = "",
} = {}) {
  if (mode === "file" && category === "plugin_zip") {
    const file = await chooseBrowserFile({ id: "oea-plugin-zip" });
    if (!file) return { cancelled: true, path: null };
    const uploaded = await uploadPluginZip(file);
    return { cancelled: false, path: uploaded.source, preview: uploaded.preview };
  }
  const initial_dir = recalledDirectory(category) || (mode === "folder" ? currentValue : parentOf(currentValue)) || null;
  const result = await uiCall("/api/ui/pick", {
    body: { mode, category, title, initial_dir, filters: Object.values(FILTERS).includes(filters) ? filters.map(([name,pattern])=>[languageLabel(name,englishFilterNames[name]||name),pattern]) : filters, default_name: defaultName },
  });
  if (!result || result.cancelled || !result.path) {
    return { cancelled: true, path: null };
  }
  rememberDirectory(category, result.directory || (mode === "folder" ? result.path : parentOf(result.path)));
  return { cancelled: false, path: result.path };
}

export async function revealPath(path) {
  return uiCall("/api/ui/reveal", { body: { path } });
}

export async function uploadPluginZip(file) {
  const query = new URLSearchParams({ filename: file.name || "plugin.zip" });
  return uiCall("/api/ui/plugins/upload?" + query.toString(), {
    method: "POST",
    rawBody: file,
    contentType: "application/zip",
  });
}

export function createPathPicker({
  mode = "file",
  category = "general",
  title = "",
  filters = [],
  defaultName = "",
  value = "",
  placeholder = "",
  buttonLabel = "",
  id = "",
  name = "",
  required = false,
  onPick = null,
  onChange = null,
} = {}) {
  const label = buttonLabel || (mode === "folder" ? languageLabel("选择文件夹", "Choose folder") : mode === "save" ? languageLabel("选择保存位置", "Choose save location") : languageLabel("选择文件", "Choose file"));
  const symbol = mode === "folder" ? "folder" : mode === "save" ? "download" : "file";
  const box = element(`<div class="path-picker">
    <input type="text" ${id ? `id="${escape(id)}"` : ""} ${name ? `name="${escape(name)}"` : ""} value="${escape(value)}" placeholder="${escape(placeholder || languageLabel("点击右侧图标选择，或手动粘贴本机路径", "Choose a location or paste a local path"))}" ${required ? "required" : ""} autocomplete="off" spellcheck="false">
    ${iconButton(symbol, label, { "data-pick": true })}
  </div>`);
  const input = $("input", box);
  const button = $("[data-pick]", box);
  input.addEventListener("input", () => onChange?.(input.value));
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      const picked = await pickPath({ mode, category, title: title || label, filters, defaultName, currentValue: input.value });
      if (picked.cancelled) return;
      input.value = picked.path;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      onPick?.(picked.path);
    } catch (error) {
      notify(error.message, true);
    } finally {
      button.disabled = false;
    }
  });
  return { element: box, input, button };
}

export function createFolderListEditor({
  items = [],
  category = "workspace_dir",
  title = languageLabel("选择文件夹", "Choose folder"),
  emptyText = uiMessage("暂未添加文件夹", "No folders yet"),
  addLabel = uiMessage("选择文件夹", "Choose folder"),
  onChange = () => {},
} = {}) {
  let values = [...new Set((items || []).filter(Boolean))];
  const root = element(`<div class="folder-list-editor">
    <div class="folder-list" data-list></div>
    <div class="folder-list-actions">
      ${iconButton("folder", addLabel, { "data-add-folder": true })}
      <details class="manual-path-disclosure">
        <summary>${uiText("手动粘贴路径", "Paste path")}</summary>
        <div class="path-picker manual-path-row">
          <input type="text" data-manual ${uiAttr("placeholder", "粘贴本机文件夹绝对路径", "Paste an absolute local folder path")} autocomplete="off" spellcheck="false">
          ${iconButton("plus", uiMessage("添加路径", "Add path"), { "data-add-manual": true })}
        </div>
      </details>
    </div>
  </div>`);
  const list = $("[data-list]", root);
  const addBtn = $("[data-add-folder]", root);
  const manualInput = $("[data-manual]", root);
  const addManualBtn = $("[data-add-manual]", root);

  function addValue(path) {
    const cleaned = String(path || "").trim();
    if (!cleaned) return;
    if (!values.includes(cleaned)) {
      values = [...values, cleaned];
      onChange(values);
      draw();
    }
  }

  function draw() {
    list.innerHTML = values.length
      ? values.map((dir, index) => `<div class="folder-pill">
          ${icon("folder")}
          <span class="folder-pill-path" title="${escape(dir)}">${escape(dir)}</span>
          ${iconButton("close", uiMessage("移除此文件夹", "Remove folder"), { className: "danger-text", "data-remove": index })}
        </div>`).join("")
      : `<p class="quiet-state folder-empty">${localizedText(emptyText)}</p>`;
  }

  list.addEventListener("click", event => {
    const btn = event.target.closest("[data-remove]");
    if (!btn) return;
    values = values.filter((_, index) => index !== Number(btn.dataset.remove));
    onChange(values);
    draw();
  });

  addBtn.addEventListener("click", async () => {
    addBtn.disabled = true;
    try {
      const picked = await pickPath({ mode: "folder", category, title });
      if (!picked.cancelled) addValue(picked.path);
    } catch (error) {
      notify(error.message, true);
    } finally {
      addBtn.disabled = false;
    }
  });

  addManualBtn.addEventListener("click", () => {
    if (!manualInput.value.trim()) return;
    addValue(manualInput.value);
    manualInput.value = "";
  });
  manualInput.addEventListener("keydown", event => {
    if (event.key === "Enter") {
      event.preventDefault();
      addManualBtn.click();
    }
  });

  draw();
  return { element: root, getValues: () => [...values] };
}
