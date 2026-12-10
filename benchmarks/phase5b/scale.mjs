import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {getEncoding} from "js-tiktoken";
import {readFileSync} from "node:fs";
const J=JSON.stringify;
const bin=process.env.AXL_DATA_BIN;
assert.ok(bin,"AXL_DATA_BIN must point to the compiled native executable");
const pkg=JSON.parse(readFileSync(new URL("../node_modules/js-tiktoken/package.json",import.meta.url),"utf8"));
assert.equal(pkg.version,"1.0.21");
const sizes=[10,50,200,500,1000], seeds=[17,73], cases=[];
const add=(n,seed,id,input,stages,py,expected)=>cases.push({n,seed,id,input,stages,py,expected});
const aliases={get:"g",set:"t",parse:"j",select:"s",filter:"f",sort:"o",sum:"+",min:"m",max:"M",count:"#",split:"x",join:"k",replace:"r",length:"l",assert:"a",exists:"e"};
const sum=a=>a.reduce((x,y)=>x+y,0);
const sort=a=>a.slice().sort((x,y)=>x-y);
const stageText=stages=>stages.map(([op,...args])=>aliases[op]+(args.length?" "+args.map(J).join(","):"")).join(";");
const compact=(input,stages)=>J(input)+";"+stageText(stages);
const legacy=(input,stages)=>stages.length===1?stages[0][0]+" "+J([input,...stages[0].slice(1)]):"pipe "+J([input,stages]);
function records(n,seed){
 return Array.from({length:n},(_,i)=>({id:i,state:i%3!==0?"ok":"bad",zone:i%2===0?"N":"S",amount:(i*seed+31)%10007-2000}));
}
for(const n of sizes)for(const seed of seeds){
 const a=Array.from({length:n},(_,i)=>(i*seed+7)%10007-2000);
 const rows=records(n,seed), ok=rows.filter(r=>r.state==="ok"), north=ok.filter(r=>r.zone==="N");
 const data={rows};
 add(n,seed,"sum",a,[["sum"]],"y=sum(x)",sum(a));
 add(n,seed,"sort",a,[["sort"]],"y=sorted(x)",sort(a));
 add(n,seed,"filter_sum",data,[["get","/rows"],["filter","/state","ok"],["select","/amount"],["sum"]],'y=sum(r["amount"] for r in x["rows"] if r["state"]=="ok")',sum(ok.map(r=>r.amount)));
 add(n,seed,"filter_count",rows,[["filter","/state","ok"],["count"]],'y=sum(r["state"]=="ok" for r in x)',ok.length);
 add(n,seed,"filter_max",rows,[["filter","/state","ok"],["select","/amount"],["max"]],'y=max(r["amount"] for r in x if r["state"]=="ok")',Math.max(...ok.map(r=>r.amount)));
 add(n,seed,"select_sort",rows,[["select","/amount"],["sort"]],'y=sorted(r["amount"] for r in x)',sort(rows.map(r=>r.amount)));
 add(n,seed,"nested_min",{metrics:{latencies:a}},[["get","/metrics/latencies"],["min"]],'y=min(x["metrics"]["latencies"])',Math.min(...a));
 const small=a.map(n=>({n}));
 add(n,seed,"parse_extract",J({items:small}),[["parse"],["get","/items"],["select","/n"],["sum"]],'y=sum(r["n"] for r in json.loads(x)["items"])',sum(a));
 const text=a.map(v=>"item"+v).join(",");
 add(n,seed,"split_join",text,[["split",","],["join","|"]],'y=x.replace(",","|")',text.replaceAll(",","|"));
 const unicode=Array.from({length:n},(_,i)=>"a--🌎"+(i%10)).join("--");
 add(n,seed,"replace_length",unicode,[["replace","--"," "],["length"]],'y=len(x.replace("--"," "))',[...unicode.replaceAll("--"," ")].length);
 const expected=Math.min(...north.map(r=>r.amount));
 add(n,seed,"seven_stages",data,[["get","/rows"],["filter","/state","ok"],["filter","/zone","N"],["select","/amount"],["sort"],["get","/0"],["assert",expected]],'y=min(r["amount"] for r in x["rows"] if r["state"]=="ok" and r["zone"]=="N");assert y=='+expected,expected);
 add(n,seed,"set_min",data,[["get","/rows"],["set","/0/amount",-5000],["select","/amount"],["min"]],'x["rows"][0]["amount"]=-5000;y=min(r["amount"] for r in x["rows"])',-5000);
}
assert.equal(cases.length,120);
function run(program,args,lines){
 const p=spawnSync(program,args,{input:lines.join("\n")+"\n",encoding:"utf8",timeout:90000,maxBuffer:32*1024*1024});
 assert.ifError(p.error);assert.equal(p.status,0,p.stderr);return p.stdout.trimEnd().split("\n");
}
const py=process.env.PYTHON||"python3";
const prefix="import json,sys\nx=json.load(sys.stdin)\n";
const suffix='\nprint(json.dumps(y,ensure_ascii=False,separators=(",",":"),sort_keys=True))';
for(const c of cases){
 c.inputText=J(c.input);c.old=legacy(c.input,c.stages);c.new=compact(c.input,c.stages);
 assert.ok(Buffer.byteLength(c.old+"\n")<=65536,c.id);
 assert.ok(Buffer.byteLength(c.new+"\n")<=65536,c.id);
 c.cold=prefix+c.py+suffix;
}
const oldReplies=run(bin,[],cases.map(c=>c.old));
const newReplies=run(bin,["--compact"],cases.map(c=>c.new));
assert.equal(oldReplies.length,cases.length);assert.equal(newReplies.length,cases.length);
for(let i=0;i<cases.length;i++){
 const c=cases[i];c.oldReply=oldReplies[i];c.newReply=newReplies[i];
 const observed=JSON.parse(c.oldReply);
 assert.equal(observed.status,"ok",c.id+" "+c.n+" "+c.oldReply.slice(0,100));
 assert.deepEqual(observed.value,c.expected,c.id);
 assert.equal(c.newReply[0],"=",c.id+" "+c.n+" "+c.newReply.slice(0,100));
 assert.deepEqual(JSON.parse(c.newReply.slice(1)),c.expected,c.id);
 const p=spawnSync(py,["-I","-c",c.cold],{input:c.inputText,encoding:"utf8",timeout:5000,maxBuffer:2**20});
 assert.ifError(p.error);assert.equal(p.status,0,p.stderr);
 c.pyReply=p.stdout.trimEnd();assert.deepEqual(JSON.parse(c.pyReply),c.expected,c.id);
}
// Repeated queries: identical datasets, each side uploads once in the warm
// condition. Python session uses a trusted benchmark-only code harness, not
// an untrusted-code sandbox. Upload acknowledgement is charged on both sides.
const worker=String.raw`import sys,json
ns={"json":json}
for line in sys.stdin:
    cmd=line.rstrip("\n")
    exec(cmd,ns)
    print(json.dumps(ns.pop("y",None),ensure_ascii=False,separators=(",",":"),sort_keys=True))
`;
const repeated=[];
for(const n of sizes)for(const q of [10,25]){
 const rows=records(n,17);
 const queries=Array.from({length:q},(_,i)=>{
   const zone=i%2===0?"N":"S", state=i%3===0?"bad":"ok";
   const stages=[["filter","/zone",zone],["filter","/state",state],["select","/amount"],[["sum","min","max","count"][i%4]]];
   const xs=rows.filter(r=>r.zone===zone&&r.state===state).map(r=>r.amount);
   const op=stages[3][0],expr='[r["amount"] for r in x if r["zone"]=='+J(zone)+' and r["state"]=='+J(state)+']';
   const pyop=op==="count"?"len":op;
   return {stages,code:"y="+pyop+"("+expr+")",expected:op==="sum"?sum(xs):op==="min"?Math.min(...xs):op==="max"?Math.max(...xs):xs.length};
 });
 const inline=queries.map(v=>compact(rows,v.stages));
 const retained=["put "+J(rows),...queries.map(v=>"@1;"+stageText(v.stages))];
 const pyCommands=["x="+J(rows),...queries.map(v=>v.code)];
 const inReply=run(bin,["--compact"],inline);
 const retReply=run(bin,["--compact"],retained);
 const pyReplies=run(py,["-I","-c",worker],pyCommands);
 assert.deepEqual(inReply,queries.map(v=>"="+J(v.expected)));
 assert.deepEqual(retReply,["=1",...inReply]);
 assert.deepEqual(pyReplies.map(JSON.parse),[null,...queries.map(v=>v.expected)]);
 repeated.push({n,q,inline,retained,pyCommands,inReply,retReply,pyReplies,bytes:Buffer.byteLength(J(rows))});
}
// Token counts include exact text payloads, not hidden system prompts,
// framing, live LLM reasoning or latency. Warm isolated Python counts input
// and code separately; shared Python counts its actual assignment and replies.
const output={schema:1,base:"a841e7366e92f9ade8eaa660a935921a02f3bda5",tokenizer:pkg.version,cases:cases.length,native_legacy:cases.length,native_exp17:cases.length,python:cases.length,templates:12,sizes,seeds,largest_input_bytes:Math.max(...cases.map(c=>Buffer.byteLength(c.inputText))),largest_request_bytes:Math.max(...cases.map(c=>Buffer.byteLength(c.old+"\n"))),largest_stages:Math.max(...cases.map(c=>c.stages.length)),encodings:{}};
for(const name of ["o200k_base","cl100k_base","p50k_base"]){
 const enc=getEncoding(name);
 const count=s=>enc.encode(s).length;
 const metrics=cases.map(c=>({id:c.id,n:c.n,seed:c.seed,data:count(c.inputText),legacy_request:count(c.old),legacy_reply:count(c.oldReply),exp17_request:count(c.new),exp17_reply:count(c.newReply),python_cold:count(c.inputText)+count(c.cold)+count(c.pyReply),python_warm:count(c.inputText)+count(c.py)+count(c.pyReply),py_code:count(c.py),py_reply:count(c.pyReply),exp17_operations:count(stageText(c.stages)),old_control:count(legacy(null,c.stages)),exp17_control:count("null;"+stageText(c.stages))}));
 function aggregate(rows){
  const t={};for(const k of Object.keys(rows[0]).filter(k=>!["id","n","seed"].includes(k)))t[k]=rows.reduce((s,r)=>s+r[k],0);
  t.legacy_total=t.legacy_request+t.legacy_reply;t.exp17_total=t.exp17_request+t.exp17_reply;
  return t;
 }
 const ct=lines=>lines.reduce((s,x)=>s+count(x),0);
 output.encodings[name]={totals:aggregate(metrics),by_size:sizes.map(n=>({n,...aggregate(metrics.filter(r=>r.n===n))})),by_template:[...new Set(cases.map(c=>c.id))].map(id=>({id,...aggregate(metrics.filter(r=>r.id===id))})),repeated:repeated.map(r=>({n:r.n,queries:r.q,input_bytes:r.bytes,inline:ct(r.inline)+ct(r.inReply),retained:ct(r.retained)+ct(r.retReply),python_retained:ct(r.pyCommands)+ct(r.pyReplies)})),wins_vs_warm:metrics.filter(r=>r.exp17_request+r.exp17_reply<r.python_warm).length};
}
console.log(JSON.stringify(output,null,2));
