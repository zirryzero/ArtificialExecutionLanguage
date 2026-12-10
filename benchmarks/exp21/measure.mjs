// Compare source token costs for a genuinely repetitive workload.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {writeFileSync,mkdtempSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {select} from "./select.mjs";
const bin=resolve(process.env.AXL_BIN);
const dir=mkdtempSync(join(tmpdir(),"axl-exp19-"));
const balanced=a=>a.length===1?a[0]:"("+balanced(a.slice(0,Math.floor(a.length/2)))+"+"+balanced(a.slice(Math.floor(a.length/2)))+")";
const results=[];
try{
 for(const n of [10,100,1000]){
  const template=JSON.stringify([n,1,1,2,"a*{k}"]);
  const ids=Array.from({length:n},(_,i)=>"f"+String(i).padStart(4,"0"));
  const expanded=ids.map((id,i)=>id+"(a)=a*"+(i+1)).join("\n")+"\nprint("+balanced(ids.map(id=>id+"(2)"))+")\n";
  const python=ids.map((id,i)=>"def "+id+"(a):return a*"+(i+1)).join("\n")+"\nprint("+balanced(ids.map(id=>id+"(2)"))+")\n";
  const candidates={exp05:expanded,exp19:template};
  const ir=[];
  for(const [surface,source] of Object.entries(candidates)){
   const file=join(dir,surface+".axl");writeFileSync(file,source);
   for(const cmd of ["run","ir"]){
    const p=spawnSync(bin,[cmd,"--surface",surface,file],{encoding:"utf8",timeout:30000,maxBuffer:16*1024*1024});
    assert.ifError(p.error);assert.equal(p.status,0,p.stderr);
    if(cmd==="run")assert.equal(p.stdout.trim(),String(n*(n+1)));
    else ir.push(p.stdout);
   }
  }
  assert.equal(ir[0],ir[1]);
  const py=spawnSync(process.env.PYTHON||"python3",["-I","-c",python],{encoding:"utf8",timeout:30000});
  assert.ifError(py.error);assert.equal(py.status,0,py.stderr);assert.equal(py.stdout.trim(),String(n*(n+1)));
  const encodings={};
  for(const e of ["o200k_base","cl100k_base","p50k_base"]){
   encodings[e]={axl:select(candidates,e),python:select({python},e).selected.tokens};
  }
  results.push({functions:n,encodings});
 }
}finally{rmSync(dir,{recursive:true,force:true});}
console.log(JSON.stringify({scope:"Repetitive workload only; actual native execution and canonical equality; no model/guide cost.",results},null,2));
