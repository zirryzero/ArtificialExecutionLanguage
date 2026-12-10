import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from "node:fs";
import {join,resolve} from "node:path";
import {tmpdir} from "node:os";
import {getEncoding} from "js-tiktoken";
import {select} from "../exp21/select.mjs";
const dir=mkdtempSync(join(tmpdir(),"axl-report-"));
const root=resolve("integrated");
const path=join(dir,"transactions.csv");
const python=process.env.PYTHON||"python3";
const driver=resolve(process.env.AXL_REPORT_BIN);
function run(cmd,args){const p=spawnSync(cmd,args,{encoding:"utf8",timeout:90000,maxBuffer:16*1024*1024});assert.ifError(p.error);assert.equal(p.status,0,p.stderr);return p.stdout.trim();}
try{
 const lines=["status,amount,payload"];
 for(let i=0;i<100000;i++)lines.push((i%7===0?"no":"ok")+","+(100+(i*17)%9900)+","+"x".repeat(48));
 writeFileSync(path,lines.join("\n")+"\n");
 const py=readFileSync(join(root,"report.py"),"utf8");
 const edited=py.replace("return (175 if","return (200 if");
 assert.notEqual(py,edited);
 const pyChanged=join(dir,"edited.py");writeFileSync(pyChanged,edited);
 const before=JSON.parse(run(python,["-I",join(root,"report.py"),path]));
 const after=JSON.parse(run(python,["-I",pyChanged,path]));
 const native=JSON.parse(run(driver,[root,path]));
 assert.deepEqual(native.before,before);assert.deepEqual(native.after,after);
 const wf=readFileSync(join(root,"workflow.json"),"utf8");
 const sources=Object.fromEntries(native.surfaces.map(s=>[s,readFileSync(join(root,s+".axl"),"utf8")]));
 const host=readFileSync(resolve("../frontend/examples/integrated_report.rs"),"utf8");
 const encodings={};
 for(const e of ["o200k_base","cl100k_base","p50k_base"]){
  const enc=getEncoding(e), n=s=>enc.encode(s).length;
  const c=Object.fromEntries(Object.entries(sources).filter(([s])=>s!=="named"));
  const best=select(c,e);
  const source=Object.fromEntries(Object.entries(sources).map(([s,x])=>[s,{tokens:n(x),bytes:Buffer.byteLength(x),lines:x.trimEnd().split("\n").length}]));
  const observation=JSON.stringify(before);
  const pyline=py.split("\n").find(l=>l.includes("175 if"));
  const newLine=edited.split("\n").find(l=>l.includes("200 if"));
  encodings[e]={source,python:{tokens:n(py),bytes:Buffer.byteLength(py),lines:py.trimEnd().split("\n").length},selector:best.selected,workflow:n(wf),host:n(host),observation:n(observation),axl_task:n(wf)+best.selected.tokens,python_task:n(py),axl_plus_host:n(wf)+best.selected.tokens+n(host),repair:native.repair.reduce((a,s)=>a+n(s),0),context:native.context.reduce((a,s)=>a+n(s),0),python_patch:n(JSON.stringify({old:pyline,new:newLine})),module_replacement:n(native.module.replacement_source)};
 }
 console.log(JSON.stringify({schema:1,rows:100000,bytes:Buffer.byteLength(lines.join("\n")+"\n"),functions:33,native,encodings,scope:"One synthetic transaction reporting application; source payloads, actual equivalent outputs, repair exchanges. AXL uses a reusable Rust benchmark host; host cost reported separately. No LLM generation, model prompt or wall time."},null,2));
}finally{rmSync(dir,{recursive:true,force:true});}
