import test from "node:test";
import assert from "node:assert/strict";
import {markdown} from "../src/oea/web/static/markdown.mjs";
import {mergeMessages,watchEarlier} from "../src/oea/web/static/history-window.mjs";

test("formulas preserve subscripts, fractions and multiple delimiters",()=>{
  const rendered=markdown("**算式** $a_b^2$ 和 \\(x+y\\)\n\n$$\\frac{1}{2}$$\n\n\\[\n\\sqrt{5}\n\\]");
  assert.equal(rendered.match(/<math /g)?.length,4);
  assert.equal(rendered.match(/class="math-display"/g)?.length,2);
  for(const tag of ["<mfrac>","<msqrt>","<msubsup>","<strong>算式</strong>"])assert.ok(rendered.includes(tag));
});
test("amounts, escapes, literal code and incomplete math are kept out of typesetting",()=>{
  for(const text of ["Cost $15 and $24","\\$x\\$","\x60$x$\x60","\x60\x60\x60tex\n$$x$$\n\x60\x60\x60","$$x","\\[x","$x+1"]){
    assert.doesNotMatch(markdown(text),/<math /);
  }
  assert.doesNotMatch(markdown("$\\href{javascript:alert(1)}{link}$ $\\includegraphics{https://example.org/a}$"),/<img |href=|<script/i);
  assert.match(markdown("$\\unknown<test>$"),/&lt;test&gt;/);
});
test("math preserves link targets and literal fenced source",()=>{
  const link=markdown("[$x$](https://example.org/a$b$c)");
  assert.match(link, /href="https:\/\/example\.org\/a\$b\$c"/);
  assert.match(link, /<a [^>]+><span class="math-inline">.*<math /);
  assert.doesNotMatch(link, /[\u0000-\u0002]/);
  assert.doesNotMatch(markdown("text\n~~~~tex\n~~~\n$x$\n~~~~"), /<math /);
  assert.match(markdown("~~~tex\n$x$\n~~~\n$x$"), /<code class="language-tex">\$x\$<\/code>.*\n.*<math /);
});
test("older pages keep the new tail and update repeated ids",()=>{
  const head=[{id:"a"},{id:"b",text:"old"}],tail=[{id:"b",text:"new"},{id:"c"}];
  assert.deepEqual(mergeMessages(head,tail),[head[0],...tail]);
});
test("prefetch is driven by reader movement and cannot repeat a cursor",()=>{
  let scroll,count=0,position=100;
  const feed={scrollTop:2000,clientHeight:640,addEventListener:(_,f)=>{scroll=f;}};
  watchEarlier(feed,()=>({click(){count++;}}),()=>position);
  for(const y of [1300,600,500,400,900,590]){feed.scrollTop=y;scroll();}
  assert.equal(count,1);
  position=50;feed.scrollTop=400;scroll();
  assert.equal(count,2);
});
