import assert from "node:assert/strict";
import test from "node:test";
import { diffLines,reviewNote } from "../src/oea/web/static/git-review.mjs";

test("old and new line numbers advance independently across hunks and EOF markers",()=>{
  const rows=diffLines("@@ -7,3 +10,2 @@ function\n same\n-first\n-second\n+new\n\\ No newline at end of file\n@@ -25 +32,2 @@\n next\n+extra\n");
  assert.deepEqual(rows.filter(row=>row.hunk).map(row=>[row.before,row.after]),
    [[7,10],[8,null],[9,null],[null,11],[25,32],[null,33]]);
  const file={path:"lib/module.js",section:"unstaged"};
  const note=reviewNote(file,rows.slice(2,5),"Check bounds");
  assert.match(note,/lib\/module\.js/);
  assert.match(note,/8–9.*11/);
  assert.match(note,/Check bounds$/);
  assert.doesNotMatch(note,/first|second/);
  assert.doesNotMatch(reviewNote(file,rows.slice(-1),"Add a check"),/25/);
});

test("added files start at one, and source content cannot supply a hunk marker",()=>{
  const rows=diffLines("@@ -0,0 +1,3 @@\r\n+@@ -5 +20 @@\r\n+\r\n+++ line\r\n");
  assert.deepEqual(rows.slice(1).map(row=>[row.before,row.after,row.text]),
    [[null,1,"@@ -5 +20 @@"],[null,2,""],[null,3,"++ line"]]);
  const note=reviewNote({section:"untracked",path:"name\nnote"},rows.slice(1),"Detail");
  assert.equal(note.split("\n").length,2);
  assert.match(note,/1–3/);
});
