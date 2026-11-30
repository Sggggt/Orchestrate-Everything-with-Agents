import { $, element, escape, icon, iconButton, modal, notify, confirmRemoval } from "./ui.mjs";
import { actionSheet, glyph, searchControl, bindSearch } from "./library.mjs";
import { uiCall } from "./file-picker.mjs";

const PROVIDERS = [
  { id: "openai", name: "OpenAI", protocol: "openai", base_url: "https://api.openai.com/v1", desc: "GPT / o 系列" },
  { id: "anthropic", name: "Anthropic", protocol: "anthropic", base_url: "https://api.anthropic.com/v1", desc: "Claude Messages" },
  { id: "deepseek", name: "DeepSeek", protocol: "openai", base_url: "https://api.deepseek.com/v1", desc: "OpenAI 兼容" },
  { id: "openrouter", name: "OpenRouter", protocol: "openai", base_url: "https://openrouter.ai/api/v1", desc: "多模型网关" },
  { id: "ollama", name: "Ollama 本地", protocol: "openai", base_url: "http://127.0.0.1:11434/v1", desc: "本机模型服务" },
  { id: "custom-openai", name: "自定义 OpenAI", protocol: "openai", base_url: "", desc: "OpenAI 兼容协议" },
  { id: "custom-anthropic", name: "自定义 Anthropic", protocol: "anthropic", base_url: "", desc: "Anthropic 协议" },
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

export function modelOptions(items, selected, placeholder = "请选择模型") {
  const options = [`<option value="">${escape(placeholder)}</option>`];
  if (selected && !items.some(item => item.id === selected)) {
    options.push(`<option selected disabled value="${escape(selected)}">当前模型不可用 · ${escape(selected)}</option>`);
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
  if (!Number.isFinite(num)) throw new Error("请填写有效数字。");
  if (integer && !Number.isInteger(num)) throw new Error("请填写整数。");
  return num;
}

export function modelPriceValue(raw) {
  const text = String(raw ?? "").trim();
  if (!text) return null;
  if (!Number.isFinite(Number(text)) || Number(text) < 0) throw new Error("请填写非负价格。");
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

function editModel(app, item, refresh) {
  const currentModel = item?.model || { protocol: "openai", base_url: "https://api.openai.com/v1", model: "", max_output_tokens: 4096, timeout_seconds: 120, token_parameter: "max_completion_tokens" };
  let activeProvider = detectProvider(item ? currentModel : null);
  const pricing = currentModel.pricing || null;
  const hasPricing = pricing != null;
  let fetchedModels = [];

  const form = element(`<form class="api-connect-form">
    ${item ? "" : `<div class="field"><label>服务商或协议模板</label><div class="provider-grid" data-providers>${PROVIDERS.map(p => `<button type="button" class="provider-card ${p.id === activeProvider ? "active" : ""}" data-provider="${p.id}"><strong>${escape(p.name)}</strong></button>`).join("")}</div></div>`}
    <div class="compact-form-grid">
      <label class="field">API 协议<select name="protocol">
        <option value="openai" ${currentModel.protocol !== "anthropic" ? "selected" : ""}>OpenAI Chat Completions</option>
        <option value="anthropic" ${currentModel.protocol === "anthropic" ? "selected" : ""}>Anthropic Messages</option>
      </select></label>
      <label class="field">API 地址<input name="endpoint" type="url" required placeholder="https://api.openai.com/v1" value="${escape(currentModel.base_url || "")}"></label>
    </div>
    <div class="field">
      <label>API 密钥${item?.has_credential ? "（地址和协议不变时，留空保持原密钥）" : "（本机加密保存）"}</label>
      <div class="path-picker">
        <input name="apiKey" type="password" autocomplete="new-password" placeholder="${item?.has_credential ? "已保存密钥，如需更换请在此输入新密钥" : "粘贴服务商 API Key（本地模型可留空）"}">
        ${iconButton("refresh", "读取可用模型列表", { "data-fetch-models": true })}
      </div>
    </div>
    <div data-fetched-models></div>
    <div class="compact-form-grid">
      <label class="field">上游模型 ID<input name="upstream" required placeholder="例如 gpt-4.1、claude-sonnet-4-5" value="${escape(item?.model_id || "")}"></label>
      <label class="field">显示名称（别名）<input name="displayName" required maxlength="80" placeholder="用于工作台展示的名称" value="${escape(item?.name || "")}"></label>
    </div>

    <details class="advanced-panel">
      <summary>高级参数：生成设置、上下文窗口与计费价格</summary>
      <div class="compact-form-grid">
        <label class="field">温度（0–2，留空默认）<input name="temperature" type="number" step="any" min="0" max="2" value="${currentModel.temperature ?? ""}" placeholder="默认"></label>
        <label class="field">单次最大输出 token<input name="max_output_tokens" type="number" min="1" max="131072" value="${currentModel.max_output_tokens ?? 4096}"></label>
        <label class="field">推理强度<select name="reasoning_effort">
          <option value="" ${!currentModel.reasoning_effort ? "selected" : ""}>默认不设置</option>
          ${["none", "minimal", "low", "medium", "high", "xhigh", "max"].map(v => `<option value="${v}" ${currentModel.reasoning_effort === v ? "selected" : ""}>${v}</option>`).join("")}
        </select></label>
        <label class="field">思考模式<select name="thinking">
          <option value="" ${!currentModel.thinking ? "selected" : ""}>默认不设置</option>
          <option value="enabled" ${currentModel.thinking === "enabled" ? "selected" : ""}>启用 (enabled)</option>
          <option value="disabled" ${currentModel.thinking === "disabled" ? "selected" : ""}>关闭 (disabled)</option>
        </select></label>
        <label class="field">请求超时（秒）<input name="timeout_seconds" type="number" step="any" min="1" max="3600" value="${currentModel.timeout_seconds ?? 120}"></label>
        <label class="field" data-token-param-wrap>输出上限参数名<select name="token_parameter">
          <option value="max_completion_tokens" ${currentModel.token_parameter !== "max_tokens" ? "selected" : ""}>max_completion_tokens</option>
          <option value="max_tokens" ${currentModel.token_parameter === "max_tokens" ? "selected" : ""}>max_tokens</option>
        </select></label>
        <label class="field full">模型上下文窗口 token（未知请留空，系统不自动猜测）<input name="context_window_tokens" type="number" min="1024" value="${currentModel.context_window_tokens ?? ""}" placeholder="留空表示未知"></label>
      </div>

      <div class="developer-disclosure">
        <label class="form-note-after permission-toggle"><input type="checkbox" name="hasPricing" ${hasPricing ? "checked" : ""}><span>配置计费价格（未知请留空，不自动猜测）</span></label>
        <div class="compact-form-grid" data-pricing-fields ${hasPricing ? "" : "hidden"}>
          <label class="field">币种（3位代码）<input name="pricing_currency" maxlength="3" placeholder="USD" value="${escape(pricing?.currency || "USD")}"></label>
          <label class="field">价格版本说明<input name="pricing_revision" placeholder="例如 2026-01" value="${escape(pricing?.revision || "")}"></label>
          <label class="field">非缓存输入 / 百万 token<input name="pricing_input" type="number" step="any" min="0" value="${pricing?.input_per_million ?? ""}" placeholder="例如 2.5"></label>
          <label class="field">输出 / 百万 token<input name="pricing_output" type="number" step="any" min="0" value="${pricing?.output_per_million ?? ""}" placeholder="例如 10"></label>
          <label class="field">缓存读取 / 百万 token（可选）<input name="pricing_cache_read" type="number" step="any" min="0" value="${pricing?.cache_read_per_million ?? ""}" placeholder="留空表示未知"></label>
          <label class="field">缓存写入 / 百万 token（可选）<input name="pricing_cache_write" type="number" step="any" min="0" value="${pricing?.cache_write_per_million ?? ""}" placeholder="留空表示未知"></label>
          <label class="field full">缓存未知保守上界 / 百万 token（可选）<input name="pricing_cache_upper" type="number" step="any" min="0" value="${pricing?.cache_upper_bound_per_million ?? ""}" placeholder="留空不设置"></label>
        </div>
      </div>

      <details class="developer-disclosure" data-json-disclosure>
        <summary>使用 JSON 编辑高级参数（高级入口）</summary>
        <label class="field-tight field">模型参数 JSON<textarea name="advanced" class="code-editor" rows="8">${escape(JSON.stringify(extractAdvanced(currentModel), null, 2))}</textarea></label>
      </details>
    </details>

    <footer class="dialog-footer">
      ${iconButton("check", item ? "保存修改" : "保存模型连接", { type: "submit", className: "primary" })}
    </footer>
  </form>`);

  const close = modal(item ? `编辑模型 · ${item.name}` : "连接模型 API", form, { size: "medium" });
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
      max_output_tokens: cleanNumber(fields.max_output_tokens.value, true) ?? 4096,
      timeout_seconds: cleanNumber(fields.timeout_seconds.value, false) ?? 120,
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
      if (!/^[A-Z]{3}$/.test(currency)) throw new Error("计费币种请填写 3 位大写字母代码（例如 USD、CNY）。");
      if (!revision) throw new Error("请填写价格版本说明（例如 2026-01）。");
      if (inputPrice === null || outputPrice === null) throw new Error("启用计费价格时，请填写非缓存输入和输出单价；未知价格请取消勾选。");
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
  fields.advanced.oninput = () => { jsonDirty = true; };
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
      : '<p class="inset-small quiet-state">无匹配模型</p>';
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
    if (!endpoint) { notify("请先填写 API 地址。", true); fields.endpoint.focus(); return; }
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
        fetchedHost.innerHTML = `<div class="boundary-note">${icon("info")}<span>未返回可选模型</span></div>`;
        return;
      }
      fetchedHost.innerHTML = `<div class="model-pick-box">
        <div class="field-tight section-heading">
          <small class="v2-muted">${fetchedModels.length}</small>
          <label class="search-compact library-search">${icon("search")}<input type="search" data-model-filter placeholder="筛选模型"></label>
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
          throw new Error("请填写非秘密模型参数对象。");
        }
      } else {
        advancedObj = buildAdvancedFromForm();
      }
      const saved = await app.rpc("models.save", {
        ...(savedDraft ? { id: savedDraft.id, expected_revision: savedDraft.revision } : {}),
        name: fields.displayName.value.trim(),
        model: {
          ...advancedObj,
          protocol: fields.protocol.value,
          model: fields.upstream.value.trim(),
          base_url: fields.endpoint.value.trim(),
        },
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
      await refresh();
      notify(`已保存模型「${saved.name}」的连接配置${newKey ? "，密钥已加密保存" : ""}。`);
    } catch (error) {
      notify(error.message, true);
    } finally {
      button.disabled = false;
    }
  };
}

function setCredential(app, item, refresh) {
  const form = element(`<form><label class="field">新密钥<input type="password" required autocomplete="new-password" placeholder="粘贴新的 API Key"></label><footer class="dialog-footer">${iconButton("check", "保存密钥", { type: "submit", className: "primary" })}</footer></form>`);
  const close = modal(`更新密钥 · ${item.name}`, form);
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
      notify(`已更新「${item.name}」的密钥。`);
    } catch (error) { notify(error.message, true); } finally { button.disabled = false; }
  };
}

function probe(app, item) {
  const session = app.state.session;
  const form = element(`<form><label class="field">探测使用的 Agent<select required>${app.state.agents.map(row => `<option value="${escape(row.definition.id)}">${escape(row.definition.name)}</option>`).join("")}</select></label><p class="v2-muted">会话 · ${escape(session.name)}</p><div role="status"></div><footer class="dialog-footer">${iconButton("activity", "测试连接", { type: "submit", className: "primary" })}</footer></form>`);
  modal(`测试连接 · ${item.name}`, form);
  const key = crypto.randomUUID();
  let run = null;
  form.onsubmit = async event => {
    event.preventDefault();
    const button = $("button", form), agent = $("select", form), status = $("[role=status]", form);
    button.disabled = true; agent.disabled = true;
    try {
      run ??= await app.rpc("models.probe", { model_ref: item.id, agent_id: agent.value, session_id: session.id, idempotency_key: key });
      status.textContent = "已提交探测 · " + run.id;
      await app.rpc("runs.result", { run_id: run.id, timeout: 30 });
      status.textContent = "模型已正常响应 · " + run.id;
      button.hidden = true;
    } catch (error) {
      status.textContent = error.message;
      button.title = run ? "查看探测结果" : "重试";
      button.setAttribute("aria-label", button.title);
    } finally { button.disabled = false; }
  };
}

export async function renderBox(app, root) {
  let rows = [], query = "", request = 0;
  const current = () => root.isConnected && app.state.page === "api-box" && app.onBoxEvent === refresh;
  root.className = "library-page";
  root.innerHTML = `<section class="library"><header class="library-header"><h1>API Box</h1><div class="library-tools">${searchControl("搜索模型")}${iconButton("plus", "连接模型 API", { className: "primary", "data-add": true })}</div></header><div class="library-grid" data-model-list></div></section>`;
  const list = $("[data-model-list]", root);
  let cursor = null;

  function draw() {
    list.innerHTML = rows.map((item, index) => {
      if (!(item.name.toLocaleLowerCase().includes(query) || item.model_id.toLocaleLowerCase().includes(query))) return "";
      const proto = item.model?.protocol === "anthropic" ? "Anthropic" : "OpenAI";
      const sub = `${item.model_id} · ${proto} · ${item.has_credential ? "已配密钥" : "无密钥"}`;
      return `<article class="library-row" data-row="${index}">
        <button type="button" class="library-entry" data-open title="编辑 ${escape(item.name)}">
          ${glyph(item.name, "chip", item.model?.protocol === "anthropic" ? "ochre" : "iris")}
          <span class="library-entry-text"><strong>${escape(item.name)}</strong><span class="row-subtext">${escape(sub)}</span></span>
        </button>
        <button type="button" class="inline-switch" role="switch" aria-checked="${item.enabled}" aria-label="${item.enabled ? "停用" : "启用"} ${escape(item.name)}" title="${item.enabled ? "已启用，点击停用" : "已停用，点击启用"}" data-toggle-model>
          <span aria-hidden="true"></span>
        </button>
        <button type="button" class="icon-btn" data-options title="${escape(item.name)} · 更多操作" aria-label="${escape(item.name)} · 更多操作">${icon("more")}</button>
      </article>`;
    }).join("") || `<div class="library-empty">${icon("chip")}<h2>${query ? "没有匹配的模型" : "暂无模型连接"}</h2>${query ? "" : iconButton("plus", "连接模型 API", { className: "primary", "data-add": true })}</div>`;
    if (cursor != null) list.insertAdjacentHTML("beforeend", '<button class="text-link library-next" data-more>加载更多</button>');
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
        { label: "编辑模型连接", symbol: "edit", run: () => editModel(app, item, refresh) },
        { label: "更新密钥", symbol: "key", run: () => setCredential(app, item, refresh) },
        { label: "测试连接", symbol: "activity", disabled: !item.enabled || !app.state.session || !app.state.agents.length, run: () => probe(app, item) },
        { label: "删除模型", symbol: "trash", danger: true, run: () => confirmRemoval("删除模型", `删除 ${item.name} 后，现有引用需要重新选择。`, async () => { await app.rpc("models.remove", { model_ref: item.id, expected_revision: item.revision }); await refresh(); }) },
      ]);
    }
  };
  app.onBoxEvent = refresh;
  await refresh();
}
