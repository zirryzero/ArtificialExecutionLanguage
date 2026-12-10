// Deterministic source generation, not LLM inference. All emitted programs run.
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {mkdtempSync,writeFileSync,readFileSync,rmSync} from "node:fs";
import {tmpdir} from "node:os";
import {join,resolve} from "node:path";
import {getEncoding} from "js-tiktoken";
import {select} from "../exp21/select.mjs";
const J=JSON.stringify, pkg=JSON.parse(readFileSync(new URL("../node_modules/js-tiktoken/package.json",import.meta.url),"utf8"));
assert.equal(pkg.version,"1.0.21");
assert.ok(process.env.AXL_CODE_BIN,"Set AXL_CODE_BIN to built benchmark example");
const driver=resolve(process.env.AXL_CODE_BIN);
const python=process.env.PYTHON||"python3", rustc=process.env.RUSTC||"rustc";
const lit=n=>({v:n}), ref={v:"a"}, bin=(op,a,b)=>({op,k:[a,b]}), iff=(c,a,b)=>({op:"if",k:[c,a,b]}), call=(f,n)=>({op:"call",f,k:[lit(n)]});
const plus=(a,b)=>bin("+",a,b),mul=(a,b)=>bin("*",a,b),mod=(a,b)=>bin("%",a,b);
function sumTree(items){if(items.length===1)return items[0];const m=Math.floor(items.length/2);return plus(sumTree(items.slice(0,m)),sumTree(items.slice(m)));}
function term(i,special=false){
 const k=lit(special?7777:11+i%53),c=lit(3+i%19);
 switch(i%6){
 case 0:return plus(mul(ref,k),c);
 case 1:return mod(plus(mul(ref,k),c),lit(97));
 case 2:return iff(bin(">",ref,k),plus(mul(ref,lit(3)),c),plus(ref,c));
 case 3:return plus(mul(plus(ref,k),c),mod(ref,lit(7)));
 case 4:return iff(bin("==",mod(ref,lit(2)),lit(0)),mul(ref,k),plus(ref,c));
 default:return plus(mod(mul(ref,k),lit(113)),mul(ref,c));
 }
}
function evaluate(t,a,fs){
 if("v" in t)return t.v==="a"?a:t.v;
 if(t.op==="call")return evaluate(fs.get(t.f),evaluate(t.k[0],a,fs),fs);
 if(t.op==="if")return evaluate(t.k[0],a,fs)?evaluate(t.k[1],a,fs):evaluate(t.k[2],a,fs);
 const [x,y]=t.k.map(k=>evaluate(k,a,fs));
 switch(t.op){case "+":return x+y;case "*":return x*y;case "%":return x%y;case ">":return x>y;case "==":return x===y;default:throw Error(t.op);}
}
function pathTo(t,n){
 if(t.v===n)return [];
 for(let i=0;i<(t.k||[]).length;i++){const p=pathTo(t.k[i],n);if(p!==null)return [i,...p];}
 return null;
}
function replace(t,path,n){if(!path.length)return lit(n);const k=t.k.slice();k[path[0]]=replace(k[path[0]],path.slice(1),n);return {...t,k};}
const precedence={if:1,"==":2,">":2,"+":3,"*":4,"%":4};
function infix(t,lang,min=0){
 if("v" in t)return String(t.v);
 if(t.op==="call")return t.f+"("+infix(t.k[0],lang)+")";
 const p=precedence[t.op], [a,b,c]=t.k;
 let s;
 if(t.op==="if"){
  if(lang==="python")s=infix(b,lang,2)+" if "+infix(a,lang,2)+" else "+infix(c,lang,1);
  else if(lang==="rust")s="if "+infix(a,lang)+"{"+infix(b,lang)+"}else{"+infix(c,lang)+"}";
  else if(lang==="infija"||lang==="exp04")s="if("+[a,b,c].map(k=>infix(k,lang)).join(",")+")";
  else s=infix(a,lang,2)+"?"+infix(b,lang,2)+":"+infix(c,lang,1);
 }else{
  s=infix(a,lang,p)+t.op+infix(b,lang,p+1);
 }
 return p<min?"("+s+")":s;
}
const indexedName=name=>/^f\d{4}$/.test(name)?"@"+name.slice(1):name;
function prefix(t,packed=false,indexed=false,positional=false){
 if("v" in t)return [positional&&t.v==="a"?"$0":String(t.v)];
 return [t.op==="call"?(indexed?indexedName(t.f):t.f):t.op==="if"?(packed?"?":"if"):t.op,...t.k.flatMap(k=>prefix(k,packed,indexed,positional))];
}
function pack(tokens){
 let s="";
 for(const t of tokens){
  if((/[a-z]$/.test(s)&&/^[a-z]/.test(t))||(/\d$/.test(s)&&/^\d/.test(t)))s+=" ";
  s+=t;
 }
 return s;
}
function tree(t){
 if("v" in t)return String(t.v);
 return "("+(t.op==="call"?"@"+t.f:t.op)+" "+t.k.map(tree).join(" ")+")";
}
function graphFunction(name,t,entry=false){
 const rows=[];
 function emit(t){
  let row;
  if("v" in t)row=t.v==="a"?["i","r","a"]:["i","l",t.v];
  else{
   const kids=t.k.map(emit);
   row=[t.op===">"||t.op==="=="?"b":"i",t.op==="if"?"?":t.op==="call"?"c":t.op,...(t.op==="call"?[t.f]:[]),...kids];
  }
  rows.push(row);
  return rows.length-1;
 }
 let root=emit(t);
 if(entry){rows.push(["u","p",root]);root=rows.length-1;}
 return J([name,entry?[]:[["a","i"]],entry?"u":"i",root,rows]);
}
function program(fs,entry,lang){
 const lines=[];
 for(const [name,t] of fs){
  if(lang==="graph")lines.push(graphFunction(name,t));
  else if(lang==="arbol")lines.push(name+"(a:int):int="+tree(t));
  else if(lang==="infija")lines.push(name+"(a:int):int="+infix(t,lang));
  else if(lang==="exp04")lines.push(name+"(a)="+infix(t,lang));
  else if(lang==="packed")lines.push(name+"/1="+pack(prefix(t,true)));
  else if(lang==="indexed"||lang==="positional")lines.push(indexedName(name)+"/1="+pack(prefix(t,true,true,lang==="positional")));
  else if(lang==="exp07")lines.push(name+"(a)="+prefix(t).join(" "));
  else if(lang==="exp05")lines.push(name+"(a)="+infix(t,lang));
  else if(lang==="python")lines.push("def "+name+"(a):return "+infix(t,lang));
  else if(lang==="rust")lines.push("fn "+name+"(a:i64)->i64{"+infix(t,lang)+"}");
  else throw Error(lang);
 }
 if(lang==="graph")lines.push(graphFunction("main",entry,true));
 else if(lang==="arbol")lines.push("main():unit=(print "+tree(entry)+")");
 else if(lang==="packed")lines.push(pack(["p",...prefix(entry,true)]));
 else if(lang==="indexed"||lang==="positional")lines.push(pack(["p",...prefix(entry,true,true,lang==="positional")]));
 else if(lang==="exp07")lines.push("print "+prefix(entry).join(" "));
 else if(lang==="rust")lines.push('fn main(){println!("{}",'+infix(entry,lang)+");}");
 else lines.push("print("+infix(entry,lang)+")");
 return lines.join("\n")+"\n";
}
const cases=[];
function add(id,group,n,fs,entry,target){
 const path=pathTo(fs.get(target),7777);
 assert.notEqual(path,null);
 const edited=new Map(fs);
 edited.set(target,replace(fs.get(target),path,7778));
 const langs=["exp05","exp07","infija","exp04","arbol","python","rust","indexed","positional","graph",...(group==="dense"?["packed"]:[])];
 const sources={},changed={};
 for(const lang of langs){sources[lang]=program(fs,entry,lang);changed[lang]=program(edited,entry,lang);}
 const before=evaluate(entry,0,fs),after=evaluate(entry,0,edited);
 assert.ok(Number.isSafeInteger(before)&&Number.isSafeInteger(after)&&before!==after);
 cases.push({id,group,n,target,path,before,after,sources,changed});
}
for(const n of [25,100,250,500,1000]){
 const fs=new Map(),calls=[],targetIndex=Math.floor(n/12)*6;
 for(let i=0;i<n;i++){
  const name="f"+String(i).padStart(4,"0");
  fs.set(name,term(i,i===targetIndex));
  calls.push(call(name,10+i%79));
 }
 add("modular-"+n,"modular",n,fs,sumTree(calls),"f"+String(targetIndex).padStart(4,"0"));
}
for(const n of [64,256,1024,2048]){
 const fs=new Map(),calls=[];
 for(const [i,name] of ["f","g","h","j"].entries()){
  const ts=Array.from({length:n/4},(_,j)=>term(i*n/4+j,i===2&&j===0));
  // Guarantee the patched term is an unconditionally evaluated arithmetic term.
  if(i===2)ts[0]=term(0,true);
  fs.set(name,sumTree(ts));calls.push(call(name,19+i));
 }
 add("dense-"+n,"dense",n,fs,sumTree(calls),"h");
}
function run(program,args,options={}){
 const p=spawnSync(program,args,{encoding:"utf8",timeout:60000,maxBuffer:16*1024*1024,...options});
 assert.ifError(p.error);assert.equal(p.status,0,p.stderr);return p.stdout;
}
const dir=mkdtempSync(join(tmpdir(),"axl-code-scale-"));
let native;
try{
 const fixture=join(dir,"cases.json");writeFileSync(fixture,J(cases));
 native=JSON.parse(run(driver,[fixture]));
 assert.equal(native.length,cases.length);
 for(let i=0;i<cases.length;i++){
  const c=cases[i],actual=native[i];
  assert.equal(actual.id,c.id);
  assert.equal(actual.before,c.before);assert.equal(actual.after,c.after);
  for(const [version,expected] of [["sources",c.before],["changed",c.after]]){
   const py=join(dir,"test.py"),rs=join(dir,"test.rs"),exe=join(dir,process.platform==="win32"?"test.exe":"test");
   writeFileSync(py,c[version].python);writeFileSync(rs,c[version].rust);
   assert.equal(run(python,["-I",py]).trim(),String(expected),c.id);
   run(rustc,["--edition=2024","-Awarnings","-C","opt-level=0",rs,"-o",exe]);
   assert.equal(run(exe,[]).trim(),String(expected),c.id);
  }
 }
}finally{rmSync(dir,{recursive:true,force:true});}
const output={schema:1,base:"ce814ec8eae8fcf57d9d056b0b597dd2ba311c18",scope:"Deterministic generated code, actual native AXL/Python/Rust execution before and after edit. No model inference, no guide or tool framing tokens.",tokenizer:pkg.version,graph_lexical_limit:300000,cases:cases.length,native_validated:native.map(r=>({id:r.id,nodes:r.nodes,surfaces:r.surfaces,before:r.before,after:r.after})),encodings:{}};
for(const name of ["o200k_base","cl100k_base","p50k_base"]){
 const enc=getEncoding(name),count=s=>{const ids=enc.encode(s);assert.equal(enc.decode(ids),s);return ids.length;};
 output.encodings[name]=cases.map((c,i)=>{
  const actual=native[i],source=Object.fromEntries(Object.entries(c.sources).map(([lang,s])=>[lang,{tokens:count(s),bytes:Buffer.byteLength(s),lines:s.trimEnd().split("\n").length}]));
  const adaptive=select(Object.fromEntries(Object.entries(c.sources).filter(([lang])=>actual.surfaces.includes(lang))),name);
  assert.equal(adaptive.selected.tokens,source[adaptive.selected.surface].tokens);
  const patch={};
  for(const lang of Object.keys(c.sources)){
   const before=c.sources[lang].split("\n"),after=c.changed[lang].split("\n");
   const changes=before.map((line,k)=>line===after[k]?null:[line,after[k]]).filter(Boolean);
   assert.equal(changes.length,1);
   const [oldLine,newLine]=changes[0];
   patch[lang]={full_rewrite:count(c.changed[lang]),function_replacement:count(newLine),search_replace:count(J({old:oldLine,new:newLine})),minimal_literal:count("7777->7778")};
  }
  return {id:c.id,group:c.group,n:c.n,nodes:actual.nodes,source,adaptive,patch,agent:{surface:actual.surface,edit_request:count(actual.edit_request),edit_reply:count(actual.edit_reply),inspection_request:actual.inspection_requests.reduce((s,x)=>s+count(x),0),inspection_reply:actual.inspection_replies.reduce((s,x)=>s+count(x),0),inspection_calls:actual.inspection_requests.length,compact_find_exchange:actual.find_exchange.reduce((s,x)=>s+count(x),0),compact_path_exchange:actual.path_exchange.reduce((s,x)=>s+count(x),0),compact_direct_path:actual.direct_path_exchange.reduce((s,x)=>s+count(x),0),full_repair_exchange:[...actual.inspection_requests,...actual.inspection_replies,actual.edit_request,actual.edit_reply].reduce((s,x)=>s+count(x),0)}};
 });
}
console.log(JSON.stringify(output,null,2));
