import { renderToString } from "./vendor/katex/katex.mjs";

const delimiters=[["$$","$$"],["\\[","\\]"],["\\(","\\)"],["$","$"]];

export const codeFence=/^\s*(\x60{3,}|~{3,})\s*([\w+-]*)[^\n]*$/;
export const closesFence=(line,marker)=>line.trim().startsWith(marker)&&
  [...line.trim()].every(c=>c===marker[0]);

// Extract formulas before Markdown can interpret TeX subscripts, stars and table bars.
// Fences, code spans and escaped delimiters are always literal.
export function formulas(source){
  const values=[];
  let output="",last=0,fence=null;
  for(let i=0;i<source.length;){
    if(!i||source[i-1]==="\n"){
      const end=source.indexOf("\n",i);
      const line=source.slice(i,end<0?undefined:end);
      const marker=line.match(codeFence);
      if(fence||marker){
        fence=fence?(closesFence(line,fence)?null:fence):marker[1];
        i=end<0?source.length:end+1;
        continue;
      }
    }
    const c=source[i];
    if(c==="]"&&source[i+1]==="("){
      i+=2;
      while(i<source.length&&!/[)\s]/.test(source[i]))i++;
      continue;
    }
    if(c==="\x60"){
      let j=i+1;
      while(source[j]===c)j++;
      const stop=source.indexOf(source.slice(i,j),j);
      i=stop<0?j:stop+j-i;
      continue;
    }
    if(c!=="$"&&c!=="\\"){i++;continue;}
    const pair=delimiters.find(([open])=>source.startsWith(open,i));
    if(!pair){i+=2;continue;}
    const [open,close]=pair,display=open==="$$"||open==="\\[";
    const start=i+open.length;
    if(open==="$"&&/\s/.test(source[start])){i=start;continue;}
    let j=start;
    for(;j<source.length&&j-start<=4096;j++){
      if(source.startsWith(close,j))break;
      if(!display&&source[j]==="\n"||source[j]==="\x60")break;
      if(source[j]==="\\")j++;
    }
    if(!source.startsWith(close,j)||j-start>4096||j===start||
        open==="$"&&(/\s/.test(source[j-1])||/\d/.test(source[j+1]))){i=start;continue;}
    const body=source.slice(start,j).trim();
    if(!body){i=j+close.length;continue;}
    const end=j+close.length;
    values.push({body,display,raw:source.slice(i,end)});
    output+=source.slice(last,i)+"\u0001"+(values.length-1)+"\u0002";
    last=i=end;
  }
  return {text:output+source.slice(last),values};
}

export function typeset({body,display}){
  try{
    return renderToString(body,{output:"mathml",displayMode:display,throwOnError:true,
      trust:false,strict:"error",maxExpand:500,maxSize:12});
  }catch{
    return null;
  }
}
