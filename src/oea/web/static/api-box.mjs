import { message as uiMessage, label, uiText, uiOption, uiAttr } from "./preferences.mjs";
import { $, element, escape, icon, iconButton, modal, notify, confirmRemoval } from "./ui.mjs";
import { actionSheet, glyph, searchControl, bindSearch } from "./library.mjs";
import { uiCall } from "./file-picker.mjs";

const PROVIDERS = [
  { id: "openai", name: "OpenAI", protocol: "openai", base_url: "https://api.openai.com/v1", desc: "GPT / o 系列" },
  { id: "anthropic", name: "Anthropic", protocol: "anthropic", base_url: "https://api.anthropic.com/v1", desc: "Claude Messages" },
  { id: "deepseek", name: "DeepSeek", protocol: "openai", base_url: "https://api.deepseek.com/v1", desc: "OpenAI 兼容" },
  { id: "openrouter", name: "OpenRouter", protocol: "openai", base_url: "https://openrouter.ai/api/v1", desc: "多模型网关" },
  { id: "ollama", name: "Ollama 本地", en: "Local Ollama", protocol: "openai", base_url: "http://127.0.0.1:11434/v1", desc: "本机模型服务" },
  { id: "custom-openai", name: "自定义 OpenAI", en: "Custom OpenAI", protocol: "openai", base_url: "", desc: "OpenAI 兼容协议" },
  { id: "custom-anthropic", name: "自定义 Anthropic", en: "Custom Anthropic", protocol: "anthropic", base_url: "", desc: "Anthropic 协议" },
];

export async function listChoices(app, operation, params = {}) {
  const items = [];
  let cursor = 0;
  do {
    const page = await app.rpc(operation, { ...params, cursor, limit: 100 });
    items.push(...page.items);
    cursor = page.cursor;
  } while (cursor != null);
  return items;
}

export function modelOptions(items, selected, placeholder = null) {
  const options = [`<option value="" ${placeholder == null ? uiOption("请选择模型","Choose a model") : ""}>${escape(placeholder ?? label("请选择模型","Choose a model"))}</option>`];
  if (selected && !items.some(item => item.id === selected)) {
    options.push(`<option selected disabled value="${escape(selected)}" ${uiOption("当前模型不可用 · {0}", "Model unavailable · {0}",selected)}>${label("当前模型不可用","Model unavailable")} · ${escape(selected)}</option>`);
  }
  for (const item of items) {
    options.push(`<option value="${escape(item.id)}" ${item.id === selected ? "selected" : ""}>${escape(item.name)}${item.model_id && item.model_id !== item.name ? " · " + escape(item.model_id) : ""}</option>`);
  }
  return options.join("");
}

function detectProvider(model) {
  if (!model) return "openai";
  const url = (model.base_url || "").replace(/\/+$/, "").toLowerCase();
  const matched = PROVIDERS.find(p => p.base_url && p.base_url.toLowerCase() === url && p.protocol === (model.protocol || "openai"));
  if (matched) return matched.id;
  return model.protocol === "anthropic" ? "custom-anthropic" : "custom-openai";
}

function cleanNumber(raw, integer = false) {
  const text = String(raw ?? "").trim();
  if (!text) return null;
  const num = Number(text);
  if (!Number.isFinite(num)) throw new Error(label("请填写有效数字。", "Enter a valid number."));
  if (integer && !Number.isInteger(num)) throw new Error(label("请填写整数。", "Enter a whole number."));
  return num;
}

export function modelPriceValue(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return null;
  if (!Number.isFinite(Number(text)) || Number(text) < 0) throw new Error(label("请填写非负价格。", "Enter a nonnegative price."));
  return text;
}

function extractAdvanced(model) {
  const copy = { ...(model || {}) };
  delete copy.base_url;
  delete copy.model;
  delete copy.protocol;
  delete copy.credential_ref;
  if (model?.protocol === "anthropic") delete copy.usage_format;
  return copy;
}

export function preserveAdvancedModelFields(model, displayed) {
  const managed = new Set(["max_output_tokens", "timeout_seconds", "token_parameter", "temperature", "reasoning_effort", "thinking", "context_window_tokens", "pricing"]);
  const preserved = Object.fromEntries(Object.entries(extractAdvanced(model)).filter(([key]) => !managed.has(key)));
  return { ...preserved, ...displayed };
}

export function modelForSave(advanced, connection) {
  const model = { ...advanced, ...connection };
  const limit = model.max_output_tokens;
  if (model.protocol === "anthropic" && limit == null) {
    throw new Error(label("Anthropic Messages 需要填写最大输出 token 数。","Anthropic Messages requires a maximum output token count."));
  }
  if (limit != null && (!Number.isSafeInteger(limit) || limit < 1)) {
    throw new Error(label("最大输出 token 数必须是正整数。","Maximum output tokens must be a positive integer."));
  }
  if (model.timeout_seconds !== undefined && !(Number.isFinite(model.timeout_seconds) && model.timeout_seconds > 0 && model.timeout_seconds <= 3600)) {
    throw new Error(label("请求超时必须大于 0 且不超过 3600 秒。","Request timeout must be greater than zero and at most 3,600 seconds."));
  }
  return model;
}

const defaultModelTimeout = 600;

export function editModel(app, item, refresh) {
  const currentModel = item?.model || { protocol: "openai", base_url: "https://api.openai.com/v1", model: "", max_output_tokens: null, timeout_seconds: defaultModelTimeout, token_parameter: "max_completion_tokens" };
  let activeProvider = detectProvider(item ? currentModel : null);
  const pricing = currentModel.pricing || null;
  const hasPricing = pricing != null;
  let fetchedModels = [];

  const form = element(`<form class="api-connect-form">
    ${item ? "" : `<div class="field"><label><oea-label data-ui-zh="服务商或协议模板" data-ui-en="Provider or protocol template">服务商或协议模板</oea-label></label><div class="provider-grid" data-providers>${PROVIDERS.map(p => `<button type="button" class="provider-card ${p.id === activeProvider ? "active" : ""}" data-provider="${p.id}"><strong>${p.en ? uiText(p.name,p.en) : escape(p.name)}</strong></button>`).join("")}</div></div>`}
    <div class="compact-form-grid">
      <label class="field"><oea-label data-ui-zh="API 协议" data-ui-en="API protocol">API 协议</oea-label><select name="protocol">
        <option value="openai" ${currentModel.protocol !== "anthropic" ? "selected" : ""}>OpenAI Chat Completions</option>
        <option value="anthropic" ${currentModel.protocol === "anthropic" ? "selected" : ""}>Anthropic Messages</option>
      </select></label>
      <label class="field"><oea-label data-ui-zh="API 地址" data-ui-en="API URL">API 地址</oea-label><input name="endpoint" type="url" required placeholder="https://api.openai.com/v1" value="${escape(currentModel.base_url || "")}"></label>
    </div>
    <div class="field">
      <label>${item?.has_credential ? uiText("API 密钥（地址和协议不变时，留空保持原密钥）","API key (leave blank to keep the key if the URL and protocol stay the same)") : uiText("API 密钥（本机加密保存）","API key (encrypted on this device)")}</label>
      <div class="path-picker">
        <input name="apiKey" type="password" autocomplete="new-password" ${item?.has_credential ? uiAttr("placeholder","已保存密钥，如需更换请在此输入新密钥","Enter a new key to replace the saved key") : uiAttr("placeholder","粘贴服务商 API Key（本地模型可留空）","Paste an API key (optional for local models)")}>
        ${iconButton("refresh", uiMessage("读取可用模型列表", "Fetch available models"), { "data-fetch-models": true })}
      </div>
    </div>
    <div data-fetched-models></div>
    <div class="compact-form-grid">
      <label class="field"><oea-label data-ui-zh="上游模型 ID" data-ui-en="Provider model ID">上游模型 ID</oea-label><input name="upstream" required ${uiAttr("placeholder","例如 gpt-4.1、claude-sonnet-4-5","e.g. gpt-4.1 or claude-sonnet-4-5")} value="${escape(item?.model_id || "")}"></label>
      <label class="field"><oea-label data-ui-zh="显示名称（别名）" data-ui-en="Display name (alias)">显示名称（别名）</oea-label><input name="displayName" required maxlength="80" ${uiAttr("placeholder","用于工作台展示的名称","Name shown in the workbench")} value="${escape(item?.name || "")}"></label>
    </div>

    <details class="advanced-panel">
      <summary><oea-label data-ui-zh="高级参数：生成设置、上下文窗口与计费价格" data-ui-en="Generation, context window and pricing">高级参数：生成设置、上下文窗口与计费价格</oea-label></summary>
      <div class="compact-form-grid">
        <label class="field"><oea-label data-ui-zh="温度（0–2，留空默认）" data-ui-en="Temperature (0–2, blank for default)">温度（0–2，留空默认）</oea-label><input name="temperature" type="number" step="any" min="0" max="2" value="${currentModel.temperature ?? ""}" ${uiAttr("placeholder","默认","Default")}></label>
        <label class="field">${uiText("最大输出 token 数","Max output tokens")}<input name="max_output_tokens" type="number" min="1" step="1" aria-describedby="output-limit-help" value="${currentModel.max_output_tokens ?? ""}"><small class="form-hint" id="output-limit-help"></small></label>
        <label class="field"><oea-label data-ui-zh="推理强度" data-ui-en="Reasoning effort">推理强度</oea-label><select name="reasoning_effort">
          <option value="" ${!currentModel.reasoning_effort ? "selected" : ""} ${uiOption("默认不设置","Unset by default")}>${uiText("默认不设置","Unset by default")}</option>
          ${["none", "minimal", "low", "medium", "high", "xhigh", "max"].map(v => `<option value="${v}" ${currentModel.reasoning_effort === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></label>
        <label class="field"><oea-label data-ui-zh="思考模式" data-ui-en="Thinking mode">思考模式</oea-label><select name="thinking">
          <option value="" ${!currentModel.thinking ? "selected" : ""} ${uiOption("默认不设置","Unset by default")}>${uiText("默认不设置","Unset by default")}</option>
          <option value="enabled" ${currentModel.thinking === "enabled" ? "selected" : ""} ${uiOption("启用 (enabled)","On (enabled)")}>${uiText("启用 (enabled)","On (enabled)")}</option>
          <option value="disabled" ${currentModel.thinking === "disabled" ? "selected" : ""} ${uiOption("关闭 (disabled)","Off (disabled)")}>${uiText("关闭 (disabled)","Off (disabled)")}</option>
        </select></label>
        <label class="field"><oea-label data-ui-zh="请求超时（秒）" data-ui-en="Request timeout (seconds)">请求超时（秒）</oea-label><input name="timeout_seconds" type="number" step="any" min="0" max="3600" value="${currentModel.timeout_seconds ?? defaultModelTimeout}"></label>
        <label class="field" data-token-param-wrap><oea-label data-ui-zh="输出上限参数名" data-ui-en="Output limit parameter">输出上限参数名</oea-label><select name="token_parameter">
          <option value="max_completion_tokens" ${currentModel.token_parameter !== "max_tokens" ? "selected" : ""}>max_completion_tokens</option>
          <option value="max_tokens" ${currentModel.token_parameter === "max_tokens" ? "selected" : ""}>max_tokens</option>
        </select></label>
        <label class="field full"><oea-label data-ui-zh="上下文窗口（token）" data-ui-en="Context window (tokens)">上下文窗口（token）</oea-label><input name="context_window_tokens" type="number" min="1024" value="${currentModel.context_window_tokens ?? ""}" ${uiAttr("placeholder","留空表示未知","Leave blank if unknown")}></label>
      </div>

      <div class="developer-disclosure">
        <label class="form-note-after permission-toggle"><input type="checkbox" name="hasPricing" ${hasPricing ? "checked" : ""}><span><oea-label data-ui-zh="配置计费价格（未知请留空，不自动猜测）" data-ui-en="Pricing (leave blank if unknown)">配置计费价格（未知请留空，不自动猜测）</oea-label></span></label>
        <div class="compact-form-grid" data-pricing-fields ${hasPricing ? "" : "hidden"}>
          <label class="field"><oea-label data-ui-zh="币种（3位代码）" data-ui-en="Currency (3-letter code)">币种（3位代码）</oea-label><input name="pricing_currency" maxlength="3" placeholder="USD" value="${escape(pricing?.currency || "USD")}"></label>
          <label class="field"><oea-label data-ui-zh="价格版本说明" data-ui-en="Pricing version">价格版本说明</oea-label><input name="pricing_revision" ${uiAttr("placeholder","例如 2026-01","e.g. 2026-01")} value="${escape(pricing?.revision || "")}"></label>
          <label class="field"><oea-label data-ui-zh="非缓存输入 / 百万 token" data-ui-en="Uncached input per million tokens">非缓存输入 / 百万 token</oea-label><input name="pricing_input" type="number" step="any" min="0" value="${pricing?.input_per_million ?? ""}" ${uiAttr("placeholder","例如 2.5","e.g. 2.5")}></label>
          <label class="field"><oea-label data-ui-zh="输出 / 百万 token" data-ui-en="Output per million tokens">输出 / 百万 token</oea-label><input name="pricing_output" type="number" step="any" min="0" value="${pricing?.output_per_million ?? ""}" ${uiAttr("placeholder","例如 10","e.g. 10")}></label>
          <label class="field"><oea-label data-ui-zh="缓存读取 / 百万 token（可选）" data-ui-en="Cache reads per million tokens (optional)">缓存读取 / 百万 token（可选）</oea-label><input name="pricing_cache_read" type="number" step="any" min="0" value="${pricing?.cache_read_per_million ?? ""}" ${uiAttr("placeholder","留空表示未知","Leave blank if unknown")}></label>
          <label class="field"><oea-label data-ui-zh="缓存写入 / 百万 token（可选）" data-ui-en="Cache writes per million tokens (optional)">缓存写入 / 百万 token（可选）</oea-label><input name="pricing_cache_write" type="number" step="any" min="0" value="${pricing?.cache_write_per_million ?? ""}" ${uiAttr("placeholder","留空表示未知","Leave blank if unknown")}></label>
          <label class="field full"><oea-label data-ui-zh="缓存未知保守上界 / 百万 token（可选）" data-ui-en="Maximum unknown cache cost per million tokens (optional)">缓存未知保守上界 / 百万 token（可选）</oea-label><input name="pricing_cache_upper" type="number" step="any" min="0" value="${pricing?.cache_upper_bound_per_million ?? ""}" ${uiAttr("placeholder","留空不设置","Leave blank to omit")}></label>
        </div>
      </div>

      <details class="developer-disclosure" data-json-disclosure>
        <summary><oea-label data-ui-zh="使用 JSON 编辑高级参数（高级入口）" data-ui-en="Edit advanced settings as JSON">使用 JSON 编辑高级参数（高级入口）</oea-label></summary>
        <label class="field-tight field"><oea-label data-ui-zh="模型参数 JSON" data-ui-en="Model parameters (JSON)">模型参数 JSON</oea-label><textarea name="advanced" class="code-editor" rows="8">${escape(JSON.stringify(extractAdvanced(currentModel), null, 2))}</textarea></label>
      </details>
    </details>

    <footer class="dialog-footer">
      ${iconButton("check", item ? uiMessage("保存修改", "Save changes") : uiMessage("保存模型连接", "Save model connection"), { type: "submit", className: "primary" })}
    </footer>
  </form>`);

  const close = modal(item ? uiMessage("编辑模型 · {0}","Edit model · {0}",item.name) : uiMessage("连接模型 API", "Connect a model API"), form, { size: "medium" });
  const keyInput = form.elements.apiKey;
  close.onclose = () => { keyInput.value = ""; };

  const fields = form.elements;
  const pricingBox = $("[data-pricing-fields]", form);
  const tokenParamWrap = $("[data-token-param-wrap]", form);
  const jsonDisclosure = $("[data-json-disclosure]", form);
  const fetchedHost = $("[data-fetched-models]", form);
  let jsonDirty = false;
  let savedDraft = item;

  function buildAdvancedFromForm() {
    const out = {
      max_output_tokens: cleanNumber(fields.max_output_tokens.value, true),
      timeout_seconds: cleanNumber(fields.timeout_seconds.value, false) ?? defaultModelTimeout,
    };
    if (fields.protocol.value !== "anthropic") {
      out.token_parameter = fields.token_parameter.value || "max_completion_tokens";
    }
    const temp = cleanNumber(fields.temperature.value, false);
    if (temp !== null) out.temperature = temp;
    if (fields.reasoning_effort.value) out.reasoning_effort = fields.reasoning_effort.value;
    if (fields.thinking.value) out.thinking = fields.thinking.value;
    const win = cleanNumber(fields.context_window_tokens.value, true);
    if (win !== null) out.context_window_tokens = win;
    if (fields.hasPricing.checked) {
      const currency = (fields.pricing_currency.value || "").trim().toUpperCase();
      const revision = (fields.pricing_revision.value || "").trim();
      const inputPrice = modelPriceValue(fields.pricing_input.value);
      const outputPrice = modelPriceValue(fields.pricing_output.value);
      if (!/^[A-Z]{3}$/.test(currency)) throw new Error(label("计费币种请填写 3 位大写字母代码（例如 USD、CNY）。", "Enter a three-letter uppercase currency code, such as USD or CNY."));
      if (!revision) throw new Error(label("请填写价格版本说明（例如 2026-01）。", "Enter a pricing version, such as 2026-01."));
      if (inputPrice === null || outputPrice === null) throw new Error(label("启用计费价格时，请填写非缓存输入和输出单价；未知价格请取消勾选。", "Enter input and output prices or turn off pricing if unknown."));
      const priceObj = { currency, revision, input_per_million: inputPrice, output_per_million: outputPrice };
      const cr = modelPriceValue(fields.pricing_cache_read.value);
      const cw = modelPriceValue(fields.pricing_cache_write.value);
      const cu = modelPriceValue(fields.pricing_cache_upper.value);
      if (cr !== null) priceObj.cache_read_per_million = cr;
      if (cw !== null) priceObj.cache_write_per_million = cw;
      if (cu !== null) priceObj.cache_upper_bound_per_million = cu;
      out.pricing = priceObj;
    }
    return preserveAdvancedModelFields(currentModel, out);
  }

  function syncJsonFromForm() {
    try {
      fields.advanced.value = JSON.stringify(buildAdvancedFromForm(), null, 2);
      jsonDirty = false;
    } catch { /* keep current JSON until fields are valid */ }
  }

  function syncProtocolUI() {
    const isAnthropic = fields.protocol.value === "anthropic";
    fields.endpoint.placeholder = isAnthropic ? "https://api.anthropic.com/v1" : "https://api.openai.com/v1";
    if (tokenParamWrap) tokenParamWrap.hidden = isAnthropic;
    fields.max_output_tokens.required = isAnthropic && !jsonDirty;
    $("#output-limit-help",form).innerHTML = isAnthropic
      ? uiText("Anthropic Messages 必填。","Required by Anthropic Messages.")
      : uiText("留空时使用服务商默认值。","Leave blank to use the provider default.");
  }
  syncProtocolUI();

  for (const card of form.querySelectorAll("[data-provider]")) {
    card.onclick = () => {
      activeProvider = card.dataset.provider;
      const spec = PROVIDERS.find(p => p.id === activeProvider);
      for (const other of form.querySelectorAll("[data-provider]")) other.classList.toggle("active", other === card);
      fields.protocol.value = spec.protocol;
      if (spec.base_url) fields.endpoint.value = spec.base_url;
      else if (PROVIDERS.some(p => p.base_url && p.base_url === fields.endpoint.value)) fields.endpoint.value = "";
      syncProtocolUI();
      fetchedHost.innerHTML = "";
    };
  }

  fields.protocol.onchange = () => { syncProtocolUI(); if (!jsonDirty) syncJsonFromForm(); };
  fields.hasPricing.onchange = () => { pricingBox.hidden = !fields.hasPricing.checked; if (!jsonDirty) syncJsonFromForm(); };
  fields.advanced.oninput = () => { jsonDirty = true; fields.max_output_tokens.required = false; };
  fields.max_output_tokens.oninvalid = () => { fields.max_output_tokens.closest("details").open = true; };
  jsonDisclosure.addEventListener("toggle", () => { if (jsonDisclosure.open && !jsonDirty) syncJsonFromForm(); });

  fields.displayName.oninput = () => { fields.displayName.dataset.auto = "false"; };

  function renderFetchedModels(filter = "") {
    if (!fetchedModels.length) return;
    const q = filter.trim().toLocaleLowerCase();
    const visible = fetchedModels.filter(m => `${m.id} ${m.name} ${m.owned_by || ""}`.toLocaleLowerCase().includes(q));
    const list = $("[data-model-pick-list]", fetchedHost);
    if (!list) return;
    list.innerHTML = visible.length
      ? visible.slice(0, 80).map(m => `<button type="button" class="model-pick-option ${fields.upstream.value === m.id ? "selected" : ""}" data-choose-upstream="${escape(m.id)}" data-choose-name="${escape(m.name)}">
          <span>${escape(m.id)}</span>
          <small>${escape(m.name !== m.id ? m.name : m.owned_by || "")}</small>
        </button>`).join("")
      : '<p class="inset-small quiet-state"><oea-label data-ui-zh="无匹配模型" data-ui-en="No matching models">无匹配模型</oea-label></p>';
    for (const btn of list.querySelectorAll("[data-choose-upstream]")) {
      btn.onclick = () => {
        fields.upstream.value = btn.dataset.chooseUpstream;
        if (!fields.displayName.value.trim() || fields.displayName.dataset.auto === "true") {
          fields.displayName.value = btn.dataset.chooseName || btn.dataset.chooseUpstream;
          fields.displayName.dataset.auto = "true";
        }
        renderFetchedModels($("[data-model-filter]", fetchedHost)?.value || "");
      };
    }
  }

  $("[data-fetch-models]", form).onclick = async () => {
    const btn = $("[data-fetch-models]", form);
    const endpoint = fields.endpoint.value.trim();
    if (!endpoint) { notify(uiMessage("请先填写 API 地址。", "Enter the API URL first."), true); fields.endpoint.focus(); return; }
    btn.disabled = true;
    fetchedHost.innerHTML = `<p class="muted-status">${icon("refresh")}</p>`;
    try {
      const res = await uiCall("/api/ui/models/fetch", {
        body: {
          protocol: fields.protocol.value,
          base_url: endpoint,
          api_key: fields.apiKey.value.trim() || null,
          model_ref: item?.id || null,
        },
      });
      fetchedModels = res.items || [];
      if (!fetchedModels.length) {
        fetchedHost.innerHTML = `<div class="boundary-note">${icon("info")}<span><oea-label data-ui-zh="未返回可选模型" data-ui-en="No models returned">未返回可选模型</oea-label></span></div>`;
        return;
      }
      fetchedHost.innerHTML = `<div class="model-pick-box">
        <div class="field-tight section-heading">
          <small class="v2-muted">${fetchedModels.length}</small>
          <label class="search-compact library-search">${icon("search")}<input type="search" data-model-filter ${uiAttr("placeholder","筛选模型","Filter models")}></label>
        </div>
        <div class="model-pick-list" data-model-pick-list></div>
      </div>`;
      $("[data-model-filter]", fetchedHost).oninput = event => renderFetchedModels(event.target.value);
      renderFetchedModels();
    } catch (error) {
      fetchedHost.innerHTML = `<div class="boundary-note">${icon("info")}<span>${escape(error.message)}</span></div>`;
    } finally {
      btn.disabled = false;
    }
  };

  form.onsubmit = async event => {
    event.preventDefault();
    const button = $('button[type="submit"]', form);
    button.disabled = true;
    try {
      let advancedObj;
      if (jsonDirty) {
        advancedObj = JSON.parse(fields.advanced.value || "{}");
        if (!advancedObj || Array.isArray(advancedObj) || typeof advancedObj !== "object" || "credential_ref" in advancedObj) {
          throw new Error(label("请填写非秘密模型参数对象。", "Enter a model parameter object without secrets."));
        }
      } else {
        advancedObj = buildAdvancedFromForm();
      }
      const saved = await app.rpc("models.save", {
        ...(savedDraft ? { id: savedDraft.id, expected_revision: savedDraft.revision } : {}),
        name: fields.displayName.value.trim(),
        model: modelForSave(advancedObj, {
          protocol: fields.protocol.value,
          model: fields.upstream.value.trim(),
          base_url: fields.endpoint.value.trim(),
        }),
        enabled: item ? item.enabled : true,
      });
      savedDraft = saved;
      const newKey = fields.apiKey.value.trim();
      if (newKey) {
        savedDraft = await app.rpc("models.set_credential", {
          model_ref: saved.id,
          value: newKey,
          expected_revision: saved.revision,
        });
      }
      close();
      await refresh(savedDraft);
      notify(uiMessage(`已保存模型「${saved.name}」的连接配置${newKey ? "，密钥已加密保存" : ""}。`, `Saved the connection for ${saved.name}.${newKey ? " The key was encrypted." : ""}`));
    } catch (error) {
      notify(error.message, true);
    } finally {
      button.disabled = false;
    }
  };
}

function setCredential(app, item, refresh) {
  const form = element(`<form><label class="field"><oea-label data-ui-zh="新密钥" data-ui-en="New key">新密钥</oea-label><input type="password" required autocomplete="new-password" ${uiAttr("placeholder","粘贴新的 API Key","Paste the new API key")}></label><footer class="dialog-footer">${iconButton("check", uiMessage("保存密钥", "Save key"), { type: "submit", className: "primary" })}</footer></form>`);
  const close = modal(uiMessage("更新密钥 · {0}","Update key · {0}",item.name), form);
  const input = $("input", form);
  close.onclose = () => { input.value = ""; };
  form.onsubmit = async event => {
    event.preventDefault();
    const button = $("button", form);
    button.disabled = true;
    try {
      await app.rpc("models.set_credential", { model_ref: item.id, value: input.value, expected_revision: item.revision });
      close();
      await refresh();
      notify(uiMessage(`已更新「${item.name}」的密钥。`, `Updated the key for ${item.name}.`));
    } catch (error) { notify(error.message, true); } finally { button.disabled = false; }
  };
}

function probe(app, item) {
  const session = app.state.session;
  const form = element(`<form><label class="field"><oea-label data-ui-zh="探测使用的 Agent" data-ui-en="Agent for connection test">探测使用的 Agent</oea-label><select required>${app.state.agents.map(row => `<option value="${escape(row.definition.id)}">${escape(row.definition.name)}</option>`).join("")}</select></label><p class="v2-muted">${uiText("会话 · {0}","Session · {0}",session.name)}</p><div role="status"></div><footer class="dialog-footer">${iconButton("activity", uiMessage("测试连接", "Test connection"), { type: "submit", className: "primary" })}</footer></form>`);
  modal(uiMessage("测试连接 · {0}","Test connection · {0}",item.name), form);
  const key = crypto.randomUUID();
  let run = null;
  form.onsubmit = async event => {
    event.preventDefault();
    const button = $("button", form), agent = $("select", form), status = $("[role=status]", form);
    button.disabled = true; agent.disabled = true;
    try {
      run ??= await app.rpc("models.probe", { model_ref: item.id, agent_id: agent.value, session_id: session.id, idempotency_key: key });
      status.innerHTML = uiText("已提交探测 · {0}","Test submitted · {0}",run.id);
      await app.rpc("runs.result", { run_id: run.id, timeout: 30 });
      status.innerHTML = uiText("模型已正常响应 · {0}","Model responded · {0}",run.id);
      button.hidden = true;
    } catch (error) {
      status.textContent = error.message;
      const action = run ? uiMessage("查看探测结果", "View test result") : uiMessage("重试", "Retry");
      for (const attr of ["title","aria-label"]) {
        button.setAttribute("data-ui-"+attr+"-zh", action.zh);
        button.setAttribute("data-ui-"+attr+"-en", action.en);
        button.setAttribute(attr, String(action));
      }
    } finally { button.disabled = false; }
  };
}

export async function renderBox(app, root) {
  let rows = [], query = "", request = 0;
  const current = () => root.isConnected && app.state.page === "api-box" && app.onBoxEvent === refresh;
  root.className = "library-page";
  root.innerHTML = `<section class="library"><header class="library-header"><h1>API Box</h1><div class="library-tools">${searchControl(uiMessage("搜索模型", "Search models"))}${iconButton("plus", uiMessage("连接模型 API", "Connect a model API"), { className: "primary", "data-add": true })}</div></header><div class="library-grid" data-model-list></div></section>`;
  const list = $("[data-model-list]", root);
  let cursor = null;

  function draw() {
    list.innerHTML = rows.map((item, index) => {
      if (!(item.name.toLocaleLowerCase().includes(query) || item.model_id.toLocaleLowerCase().includes(query))) return "";
      const proto = item.model?.protocol === "anthropic" ? "Anthropic" : "OpenAI";
      const sub = uiText(item.has_credential ? "{0} · {1} · 已配密钥" : "{0} · {1} · 无密钥", item.has_credential ? "{0} · {1} · Key configured" : "{0} · {1} · No key", item.model_id, proto);
      return `<article class="library-row" data-row="${index}">
        <button type="button" class="library-entry" data-open ${uiAttr("title","编辑 {0}","Edit {0}",item.name)}>
          ${glyph(item.name, "chip", item.model?.protocol === "anthropic" ? "ochre" : "iris")}
          <span class="library-entry-text"><strong>${escape(item.name)}</strong><span class="row-subtext">${sub}</span></span>
        </button>
        <button type="button" class="inline-switch" role="switch" aria-checked="${item.enabled}" ${uiAttr("aria-label", item.enabled?"停用 {0}":"启用 {0}",item.enabled?"Disable {0}":"Enable {0}",item.name)} ${item.enabled?uiAttr("title","已启用，点击停用","Enabled. Click to disable."):uiAttr("title","已停用，点击启用","Disabled. Click to enable.")} data-toggle-model>
          <span aria-hidden="true"></span>
        </button>
        <button type="button" class="icon-btn" data-options ${uiAttr("title","{0} · 更多操作","{0} · More actions",item.name)} ${uiAttr("aria-label","{0} · 更多操作","{0} · More actions",item.name)}>${icon("more")}</button>
      </article>`;
    }).join("") || `<div class="library-empty">${icon("chip")}<h2>${query ? uiText("没有匹配的模型","No matching models") : uiText("暂无模型连接","No model connections yet")}</h2>${query ? "" : iconButton("plus", uiMessage("连接模型 API", "Connect a model API"), { className: "primary", "data-add": true })}</div>`;
    if (cursor != null) list.insertAdjacentHTML("beforeend", '<button class="text-link library-next" data-more><oea-label data-ui-zh="加载更多" data-ui-en="Load more">加载更多</oea-label></button>');
  }

  async function load(more = false) {
    const ticket = ++request;
    let next = more ? cursor : 0;
    const found = [];
    do {
      const page = await app.rpc("models.list", { include_disabled: true, cursor: next, limit: 100 });
      if (!current() || ticket !== request) return;
      found.push(...page.items); next = page.cursor;
    } while (query && next != null);
    rows = more ? [...rows, ...found] : found; cursor = next; draw();
  }

  function refresh() { return load(); }
  bindSearch(root, value => { query = value; draw(); if (query && cursor != null) load(true).catch(error => notify(error.message, true)); });

  root.onclick = async event => {
    const button = event.target.closest("button");
    if (!button || button.disabled) return;
    const item = rows[button.closest("[data-row]")?.dataset.row];
    if (button.hasAttribute("data-add")) editModel(app, null, refresh);
    if (button.hasAttribute("data-more")) load(true).catch(error => notify(error.message, true));
    if (button.hasAttribute("data-open")) editModel(app, item, refresh);
    if (button.hasAttribute("data-toggle-model") && item) {
      button.disabled = true;
      try {
        await app.rpc("models.set_enabled", { model_ref: item.id, enabled: !item.enabled, expected_revision: item.revision });
        await refresh();
      } catch (error) { notify(error.message, true); } finally { button.disabled = false; }
    }
    if (button.hasAttribute("data-options") && item) {
      actionSheet(item.name, [
        { label: uiMessage("编辑模型连接", "Edit model connection"), symbol: "edit", run: () => editModel(app, item, refresh) },
        { label: uiMessage("更新密钥", "Update key"), symbol: "key", run: () => setCredential(app, item, refresh) },
        { label: uiMessage("测试连接", "Test connection"), symbol: "activity", disabled: !item.enabled || !app.state.session || !app.state.agents.length, run: () => probe(app, item) },
        { label: uiMessage("删除模型", "Delete model"), symbol: "trash", danger: true, run: () => confirmRemoval(uiMessage("删除模型", "Delete model"), uiMessage(`删除 ${item.name} 后，现有引用需要重新选择。`,`After deleting ${item.name}, select a new model wherever it is referenced.`), async () => { await app.rpc("models.remove", { model_ref: item.id, expected_revision: item.revision }); await refresh(); }) },
      ]);
    }
  };
  app.onBoxEvent = refresh;
  await refresh();
}
