import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {fileURLToPath} from "node:url";
import {getEncoding} from "js-tiktoken";
import {readFileSync} from "node:fs";
const python=process.env.PYTHON||"python3";
assert.ok(process.env.AXL_DATA_BIN);
const p=spawnSync(python,["-I",fileURLToPath(new URL("large_files.py",import.meta.url))],{encoding:"utf8",timeout:240000,maxBuffer:2**20});
assert.ifError(p.error);
assert.equal(p.status,0,p.stderr);
const {rows,batch_rows,direct_query,host_recipe,python_code,inline_example}=JSON.parse(p.stdout);
const pkg=JSON.parse(readFileSync(new URL("../node_modules/js-tiktoken/package.json",import.meta.url),"utf8"));
assert.equal(pkg.version,"1.0.21");
assert.equal(rows.length,7);
const encodings={};
for(const name of ["o200k_base","cl100k_base","p50k_base"]){
 const enc=getEncoding(name),n=s=>enc.encode(s).length;
 encodings[name]={
  direct_query:n(direct_query),host_recipe:n(host_recipe),python_code:n(python_code),
  inline_10k_total:n(inline_example)+n(rows[0].chunked.reply),
  direct_10k_total:n(direct_query)+n(rows[0].direct.reply),
  rows:rows.map(r=>({bytes:r.bytes,native_direct_total:r.direct.status==="ok"?n(direct_query)+n(r.direct.reply):null,host_adapter_recipe_total:n(host_recipe)+n(r.chunked.reply),python_source_total:n(python_code)+n(r.python.reply)}))
 };
}
console.log(JSON.stringify({schema:1,base:"c748ca8025c29e62028244f1f6d6e2a49d044907",tokenizer:pkg.version,scope:"Synthetic CSV files, real binaries. Chunked host adapter is NOT native streaming. Token counts are instructions and final replies, excluding host setup, file paths, guides, reasoning, retries, and interprocess data.",batch_rows,rows,encodings},null,2));
