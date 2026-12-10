// exp21: tokenizer-aware selection from an already verified candidate set.
// This does not predict LLM reasoning/generation cost or create source candidates.
import assert from "node:assert/strict";
import {getEncoding} from "js-tiktoken";
import {readFileSync} from "node:fs";
const pkg=JSON.parse(readFileSync(new URL("../node_modules/js-tiktoken/package.json",import.meta.url),"utf8"));
assert.equal(pkg.version,"1.0.21");

export function select(candidates, encoding){
 const enc=getEncoding(encoding);
 const entries=Object.entries(candidates);
 assert.ok(entries.length>0 && entries.length<=32);
 const ranked=entries.map(([surface,source])=>{
  assert.equal(typeof source,"string");
  assert.ok(Buffer.byteLength(source)<=1_048_576);
  const ids=enc.encode(source);
  assert.equal(enc.decode(ids),source);
  return {surface,tokens:ids.length};
 }).sort((a,b)=>a.tokens-b.tokens||(a.surface<b.surface?-1:a.surface>b.surface?1:0));
 return {selected:ranked[0],ranked};
}
