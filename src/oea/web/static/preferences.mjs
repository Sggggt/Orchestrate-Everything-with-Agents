const root = () => globalThis.document?.documentElement ?? { lang: "zh-CN", dataset: { theme: "light" } };
export const english = () => root().lang === "en";
export const label = (zh, en) => english() ? en : zh;
function themeIcon(dark) {
  const path = dark ? "M20.5 14A8.7 8.7 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z" : "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8 M12 2v2 M12 20v2 M2 12h2 M20 12h2 M5 5l1.5 1.5 M17.5 17.5L19 19 M5 19l1.5-1.5 M17.5 6.5L19 5";
  return `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${path}"/></svg>`;
}
function themeAction(dark) {
  return dark ? label("切换到浅色模式","Switch to light mode") : label("切换到深色模式","Switch to dark mode");
}
function languageAction() { return label("切换到英文 · English","Switch to Chinese · 中文"); }
export function controls() {
  const dark = root().dataset?.theme === "dark";
  return `<div class="display-preferences"><button type="button" class="icon-btn" data-preference="language" title="${languageAction()}" aria-label="${languageAction()}">${label("EN","中")}</button><button type="button" class="icon-btn" data-preference="theme" title="${themeAction(dark)}" aria-label="${label("深色模式","Dark mode")}" aria-pressed="${dark}">${themeIcon(dark)}</button></div>`;
}
export function switchPreference(button) {
  const key = button.dataset.preference;
  const doc = root();
  const value = key === "language" ? (english() ? "zh-CN" : "en") : (doc.dataset.theme === "dark" ? "light" : "dark");
  if (key === "language") doc.lang = value;
  else { doc.dataset.theme = value; doc.style.colorScheme = value; }
  try { localStorage.setItem("oea-" + key, value); } catch {}
  if (key === "language") updateAttributes();
  if (key === "language") for (const node of document.querySelectorAll("[data-ui-en]")) node.textContent = label(node.dataset.uiZh, node.dataset.uiEn);
  for (const node of document.querySelectorAll("[data-preference]")) {
    if (node.dataset.preference === "language") {
      node.textContent = label("EN","中");
      node.setAttribute("aria-label", languageAction());
      node.title = languageAction();
    } else {
      const dark = doc.dataset.theme === "dark";
      node.innerHTML = themeIcon(dark);
      node.title = themeAction(dark);
      node.setAttribute("aria-label", label("深色模式","Dark mode"));
      node.setAttribute("aria-pressed", String(dark));
    }
  }
  if (key === "language") document.dispatchEvent?.(new Event("oea-language-change"));
}

if (typeof customElements !== "undefined") {
  customElements.define("oea-label", class extends HTMLElement {
    connectedCallback() {
      this.textContent = label(this.dataset.uiZh, this.dataset.uiEn);
    }
  });
}
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, c => ({ "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;" })[c]);
const format = (template, values) => template.replace(/\{(\d+)\}/g, (_, index) => String(values[index] ?? ""));
export function uiOption(zh, en, ...values) {
  return `data-ui-zh="${escapeHtml(format(zh, values))}" data-ui-en="${escapeHtml(format(en, values))}"`;
}
export function uiText(zh, en, ...values) {
  return `<oea-label ${uiOption(zh, en, ...values)}>${escapeHtml(format(label(zh,en), values))}</oea-label>`;
}
const attributes = ["title", "aria-label", "placeholder", "alt"];
export function uiAttr(name, zh, en, ...values) {
  if (!attributes.includes(name)) throw new Error("Unsupported localized attribute");
  const chinese = escapeHtml(format(zh, values)), translated = escapeHtml(format(en, values));
  return `${name}="${label(chinese, translated)}" data-ui-${name}-zh="${chinese}" data-ui-${name}-en="${translated}"`;
}
function updateAttributes() {
  for (const name of attributes) {
    for (const node of document.querySelectorAll(`[data-ui-${name}-en]`)) {
      node.setAttribute(name, node.getAttribute(`data-ui-${name}-${english() ? "en" : "zh"}`));
    }
  }
}

export class LocalizedMessage {
  constructor(zh, en) { this.zh = zh; this.en = en; }
  toString() { return label(this.zh, this.en); }
}
export const message = (zh, en, ...values) => new LocalizedMessage(format(zh, values), format(en, values));
export function setMessage(node, value) {
  if (value instanceof LocalizedMessage) {
    node.dataset.uiZh = value.zh;
    node.dataset.uiEn = value.en;
  } else if (node.dataset) {
    delete node.dataset.uiZh;
    delete node.dataset.uiEn;
  }
  node.textContent = String(value ?? "");
}
