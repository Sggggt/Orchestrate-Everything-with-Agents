import {uiText, label} from "./preferences.mjs";
import {modelOptions} from "./api-box.mjs";
import {formField} from "./configuration-form.mjs";

export function renderSummarySettings({get,models,changed=()=>{}}) {
  const section=document.createElement("section");section.className="schema-object summary-settings";
  const title=document.createElement("h3");title.innerHTML=uiText("摘要","Summary");section.append(title);
  const grid=document.createElement("div");grid.className="form-grid";section.append(grid);
  const field=document.createElement("label");field.className="field";field.innerHTML=uiText("摘要模型","Summary model");
  const model=document.createElement("select");model.dataset.summaryModel="";
  model.innerHTML=modelOptions(models,get().summary_model_ref,label("对话模型（默认）","Conversation model (default)"));
  if(model.options?.[0]){model.options[0].dataset.uiZh="对话模型（默认）";model.options[0].dataset.uiEn="Conversation model (default)";}
  model.value=get().summary_model_ref||"";
  model.onchange=()=>{get().summary_model_ref=model.value||null;changed();};
  field.append(model);grid.append(field);
  const schema={anyOf:[{type:"integer",minimum:1},{type:"null"}],default:4096};
  grid.append(formField({schema,root:schema,name:"memory_tokens",path:["context","memory_tokens"],
    get:()=>get().context?.memory_tokens??4096,
    set:value=>{const owner=get();owner.context={...(owner.context||{}),memory_tokens:value??4096};},changed}));
  return section;
}
