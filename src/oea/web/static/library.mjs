import { $, element, escape, icon, modal, notify } from "./ui.mjs";
import { LocalizedMessage, uiText, uiAttr, message } from "./preferences.mjs";

export const pluginDisplayName = item => !item.official ? item.name : item.id === "plugin-creator" ? message("插件创建器", "Plugin creator") : item.id === "agent-factory" ? message("Agent 工厂", "Agent factory") : item.name;

export const pluginName = item => String(pluginDisplayName(item));

export const localizedText = value => value instanceof LocalizedMessage ? uiText(value.zh,value.en) : escape(value);
export const localizedAttr = (name,value) => value instanceof LocalizedMessage ? uiAttr(name,value.zh,value.en) : name+'="'+escape(value)+'"';

const tones = ["iris", "jade", "ochre", "ocean", "rose"];
export function glyph(name, symbol, tone) {
  const hash = Array.from(String(name)).reduce((sum, char) => sum + char.codePointAt(0), 0);
  return `<span class="library-glyph pigment-${tone || tones[hash % tones.length]}" aria-hidden="true">${icon(symbol)}</span>`;
}

export function actionSheet(title, actions) {
  const content = element('<div class="library-actions"></div>');
  const close = modal(title, content);
  for (const {label, symbol, run, disabled, danger} of actions) {
    const button = element(`<button type="button" class="library-action${danger ? " danger-text" : ""}" ${disabled ? "disabled" : ""}>${icon(symbol)}<span>${localizedText(label)}</span></button>`);
    button.onclick = async () => { await close(); try { await run(); } catch(error) { notify(error.message,true); } };
    content.append(button);
  }
  return close;
}

export function searchControl(label) {
  return `<label class="library-search">${icon("search")}<input type="search" data-library-search ${localizedAttr("placeholder",label)} ${localizedAttr("aria-label",label)}></label>`;
}

export function libraryRow({name, symbol, tone, index, state, active, openLabel}) {
  return `<article class="library-row" data-row="${index}"><button type="button" class="library-entry" data-open ${localizedAttr("title",openLabel || name)}>
    ${glyph(name, symbol, tone)}<strong>${localizedText(name)}</strong></button>
    <span class="library-indicator ${active ? "is-ready" : ""}" role="img" ${localizedAttr("title",state)} ${localizedAttr("aria-label",state)}></span>
    <button type="button" class="icon-btn" data-options ${uiAttr("title",(name.zh ?? name)+" · 更多操作","More actions for "+(name.en ?? name))} ${uiAttr("aria-label",(name.zh ?? name)+" · 更多操作","More actions for "+(name.en ?? name))}>${icon("more")}</button></article>`;
}

export function bindSearch(root, filter) {
  const input = $("[data-library-search]", root);
  input.oninput = () => filter(input.value.trim().toLocaleLowerCase());
}
