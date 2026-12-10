import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { getEncoding } from "js-tiktoken";

const local = (name) => new URL(name, import.meta.url);
const cases = JSON.parse(readFileSync(local("cases.json"), "utf8"));
const installed = JSON.parse(readFileSync(local("../node_modules/js-tiktoken/package.json"), "utf8"));
assert.equal(installed.version, "1.0.21");
assert.equal(cases.length, 20);
assert.equal(new Set(cases.map(c => c.id)).size, cases.length);
const bin = process.env.AXL_DATA_BIN;
assert.ok(bin, "Set AXL_DATA_BIN to the built native executable; no simulated responses");
function run(program, args, input) {
  const p = spawnSync(program, args, {input, encoding:"utf8", timeout:20000, maxBuffer:2**20});
  assert.ifError(p.error);
  assert.equal(p.status, 0, p.stderr);
  return p.stdout.trimEnd();
}
const legacy = run(bin, [], cases.map(c=>c.legacy).join("\n")+"\n").split("\n");
const compact = run(bin, ["--compact"], cases.map(c=>c.compact).join("\n")+"\n").split("\n");
assert.equal(legacy.length, cases.length);
assert.equal(compact.length, cases.length);
const prefix = 'import json,sys\nx=json.load(sys.stdin)\n';
const suffix = '\nprint(json.dumps(y,ensure_ascii=False,separators=(",",":"),sort_keys=True))';
for (let i=0;i<cases.length;i++) {
  const c=cases[i];
  c.python_cold=prefix+c.py+suffix;
  c.python_reply=run(process.env.PYTHON||"python3", ["-I","-c",c.python_cold], JSON.stringify(c.input));
  assert.deepEqual(JSON.parse(c.python_reply),c.expected,c.id);
  const r=JSON.parse(legacy[i]);
  assert.equal(r.status,"ok",c.id);
  assert.deepEqual(r.value,c.expected,c.id);
  assert.equal(compact[i][0],"=",c.id);
  assert.deepEqual(JSON.parse(compact[i].slice(1)),c.expected,c.id);
  c.legacy_reply=legacy[i];
  c.compact_reply=compact[i];
}
// Separate experiment: store one shared input once and issue three queries.
// Include the upload, handle acknowledgement, queries, and every reply.
const repeatedInput = cases.find(c=>c.id==="select").input;
const queries = [";s \"/amount\";+", ";f \"/status\",\"ok\";#", ";f \"/status\",\"ok\";s \"/amount\";M"];
const inline = queries.map(q=>JSON.stringify(repeatedInput)+q);
const retained = ["put "+JSON.stringify(repeatedInput), ...queries.map(q=>"@1"+q)];
const inlineReplies = run(bin,["--compact"],inline.join("\n")+"\n").split("\n");
const retainedReplies = run(bin,["--compact"],retained.join("\n")+"\n").split("\n");
assert.deepEqual(inlineReplies,["=299","=2","=120"]);
assert.deepEqual(retainedReplies,["=1",...inlineReplies]);
const results={schema:1,tokenizer:installed.version,native_legacy:20,native_compact:20,python:20,scope:"fixed valid inputs; no guides, model calls, retries or transport framing",encodings:{}};
for (const name of ["o200k_base","cl100k_base","p50k_base"]) {
  const enc=getEncoding(name);
  const n=s=>{const ids=enc.encode(s);assert.equal(enc.decode(ids),s);return ids.length;};
  const rows=cases.map(c=>{
    const data=n(JSON.stringify(c.input));
    const oldRequest=n(c.legacy), oldReply=n(c.legacy_reply);
    const newRequest=n(c.compact), newReply=n(c.compact_reply);
    const pyReply=n(c.python_reply);
    return {id:c.id, data, legacy_request:oldRequest,legacy_reply:oldReply,legacy_total:oldRequest+oldReply,compact_request:newRequest,compact_reply:newReply,compact_total:newRequest+newReply,python_cold_total:data+n(c.python_cold)+pyReply,python_warm_total:data+n(c.py)+pyReply};
  });
  const totals=Object.fromEntries(Object.keys(rows[0]).filter(k=>k!=="id").map(k=>[k,rows.reduce((s,r)=>s+r[k],0)]));
  const sum=lines=>lines.reduce((s,line)=>s+n(line),0);
  results.encodings[name]={totals,rows,shared_input:{inline_total:sum(inline)+sum(inlineReplies),retained_total:sum(retained)+sum(retainedReplies)}};
}
console.log(JSON.stringify(results,null,2));
