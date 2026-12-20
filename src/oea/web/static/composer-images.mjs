import { element, escape, icon, notify } from "./ui.mjs";
import { label, uiAttr, uiText } from "./preferences.mjs";
import { uploadFile } from "./artifact-directory.mjs";

function imageURL(project,id) {
  return `/api/artifacts/${encodeURIComponent(id)}/content?project_id=${encodeURIComponent(project)}&inline=true`;
}

export function imageLinks(ids,project) {
  if(!ids?.length || !project)return "";
  return `<div class="message-images">${ids.map(id=>{
    const url=escape(imageURL(project,id));
    return `<a href="${url}" target="_blank" rel="noopener"><img loading="lazy" src="${url}" ${uiAttr("alt","查看图片","View image")}></a>`;
  }).join("")}</div>`;
}

export function openImage(event) {
  const link=event.target.closest(".message-images a");
  if(!link||event.ctrlKey||event.metaKey||event.shiftKey||event.altKey)return;
  event.preventDefault();
  const dialog=document.createElement("dialog");
  dialog.className="image-viewer";
  const picture=link.querySelector("img").cloneNode();
  picture.loading="eager";
  const close=element(`<button type="button" class="icon-btn" ${uiAttr("aria-label","关闭图片","Close image")}>${icon("close")}</button>`);
  dialog.append(picture,close);
  dialog.onclick=e=>{
    if(e.target===picture)dialog.classList.toggle("actual-size");
    else dialog.close();
  };
  dialog.onclose=()=>dialog.remove();
  document.body.append(dialog);
  dialog.showModal();
}

export function attachImages(form,editor,anchor,draft,project,session,changed=()=>{}) {
  draft.images??=[];
  const picker=element(`<input type="file" multiple accept="image/png,image/jpeg,image/webp" hidden>`);
  const button=element(`<button type="button" class="icon-btn add-image" ${uiAttr("title","添加图片","Attach images")} ${uiAttr("aria-label","添加图片","Attach images")}>
    <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="15" cy="9" r="1.4"/><path d="m3 17 6-6 5 5 3-3 4 4"/></svg></button>`);
  const strip=element('<div class="pending-images" aria-live="polite"></div>');
  anchor.before(button,picker);
  editor.before(strip);
  function paint(){
    strip.innerHTML=draft.images.map(({id,name},index)=>`<div><img src="${escape(imageURL(project,id))}" alt="${escape(name)}">
      <button type="button" data-index="${index}" ${uiAttr("aria-label","移除图片","Remove image")}>${icon("close")}</button></div>`).join("")+
      (draft.uploading?uiText("上传图片中…","Uploading images…"):"");
    button.disabled=Boolean(draft.uploading||draft.images.length>=4||editor.disabled||editor.readOnly);
  }
  function update(){
    draft.key=crypto.randomUUID();
    paint();
    changed();
  }
  async function add(files){
    if(draft.uploading||editor.disabled||editor.readOnly)return;
    const images=[...files].filter(file=>file.type.startsWith("image/"));
    if(!images.length)return;
    if(images.length+draft.images.length>4)return notify(label("每条消息最多 4 张图片。","Attach up to four images."),true);
    draft.uploading=true;
    update();
    try{
      for(const file of images){
        if(!["image/png","image/webp","image/jpeg"].includes(file.type)||!file.size||file.size>5*1024*1024)
          throw new Error(label("请使用 5 MiB 以内的 PNG、JPEG 或 WebP 图片。","Choose PNG, JPEG or WebP images up to 5 MiB each."));
        const bitmap=await createImageBitmap(file);
        const pixels=bitmap.width*bitmap.height;
        bitmap.close();
        if(pixels>20000000)throw new Error(label("图片不能超过 2000 万像素。","Use images up to 20 megapixels."));
        const suffix=file.type.split("/")[1];
        const normalized=new File([file],file.name.replace(/\.[^.]+$/,"")+"."+suffix,{type:file.type});
        draft.images.push(await uploadFile(normalized,project,session));
      }
    }catch(error){notify(error.message,true);}
    finally{draft.uploading=false;update();}
  }
  strip.onclick=event=>{
    const remove=event.target.closest("[data-index]");
    if(remove){draft.images.splice(Number(remove.dataset.index),1);update();}
  };
  button.onclick=()=>picker.click();
  picker.onchange=()=>{add(picker.files);picker.value="";};
  editor.addEventListener("paste",event=>{
    const files=event.clipboardData.files;
    if([...files].some(file=>file.type.startsWith("image/"))){event.preventDefault();add(files);}
  });
  form.addEventListener("dragover",event=>{if(event.dataTransfer.types.includes("Files"))event.preventDefault();});
  form.addEventListener("drop",event=>{if(event.dataTransfer.files.length){event.preventDefault();add(event.dataTransfer.files);}});
  paint();
  return {add,paint,clear(){draft.images=[];paint();}};
}
