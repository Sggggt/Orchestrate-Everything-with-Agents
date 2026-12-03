import { label } from "./preferences.mjs";
/* Browser-owned system dialogs for file uploads and exported content. */

const cancelled = error => error?.name === "AbortError";

export async function chooseBrowserFile({ accept = ".zip", id = "oea-upload" } = {}) {
  if (globalThis.showOpenFilePicker) {
    try {
      const [handle] = await globalThis.showOpenFilePicker({ id, multiple: false,
        types: [{ description: label("插件压缩包","Plugin archive"), accept: { "application/zip": [accept] } }] });
      return await handle.getFile();
    } catch (error) { if (cancelled(error)) return null; throw error; }
  }
  return new Promise(resolve => {
    const input = document.createElement("input");
    input.type = "file"; input.accept = accept; input.hidden = true;
    const finish = file => { input.remove(); resolve(file); };
    input.addEventListener("change", () => finish(input.files?.[0] || null), { once: true });
    input.addEventListener("cancel", () => finish(null), { once: true });
    document.body.append(input); input.click();
  });
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob), link = document.createElement("a");
  link.href = url; link.download = filename; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function prepareBrowserSave({ filename, mime = "application/json", extension = ".json", id = "oea-export" }) {
  if (!globalThis.showSaveFilePicker) return { filename, write: blob => downloadBlob(blob, filename) };
  let handle;
  try {
    handle = await globalThis.showSaveFilePicker({ id, suggestedName: filename,
      types: [{ description: extension === ".zip" ? label("插件压缩包","Plugin archive") : label("连接配置","Connection configuration"), accept: { [mime]: [extension] } }] });
  } catch (error) { if (cancelled(error)) return null; throw error; }
  return { filename: handle.name, write: async blob => {
    const stream = await handle.createWritable();
    try { await stream.write(blob); await stream.close(); }
    catch (error) { await stream.abort(); throw error; }
  } };
}
