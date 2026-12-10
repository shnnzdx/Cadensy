#!/usr/bin/env node
// Reused from shnnzdx/Skills PR #4, commit 6836a0d8921e3d8379b6160f8bda6c120c948454.
// Node >=18, no dependencies. Evidence attestations must be independently audited.
import { execFileSync } from "node:child_process";
import { readFileSync, lstatSync } from "node:fs";
import { resolve, join } from "node:path";
import { createHash } from "node:crypto";

function classifyPath(path) {
  const p=path.toLowerCase(), name=p.split("/").pop();
  if (/^(agents|claude|gemini|skill)\.md$/.test(name)||name===".cursorrules"||name===".windsurfrules"||/(^|\/)(skills|\.cursor\/rules|\.claude\/(rules|skills)|\.github\/instructions|\.windsurf\/rules|\.agents)(\/|$)/.test(p)&&/\.(md|mdc|txt|rules|prompt|yaml|yml|json)$/.test(p)||name==="copilot-instructions.md") return "agent-facing";
  if (/\.(md|mdx|rst|adoc|txt|mdc)$/.test(p)) return "review-candidate";
  return null;
}

function decide(plan, runs) {
  const fail=m=>{throw Error(m)};
  const validId=x=>typeof x==="string"&&x.trim().length>0;
  const sha=x=>typeof x==="string"&&/^[a-f0-9]{40,64}$/.test(x);
  const cs=["C","B","A"];
  if (!plan||plan.version!==1||!sha(plan.baseline)||!validId(plan.environment)||!validId(plan.judge)||!validId(plan.rubric)||!validId(plan.probe_suite)||plan.replicates!==3||plan.threshold!==2||!Array.isArray(plan.tasks)||plan.tasks.length<1||plan.tasks.length>2||plan.tasks.some(t=>!validId(t))||new Set(plan.tasks).size!==plan.tasks.length) fail("invalid preregistration");
  if(!plan.conditions||cs.some(c=>!sha(plan.conditions[c]?.commit)||!Number.isSafeInteger(plan.conditions[c]?.bytes)||plan.conditions[c].bytes<0||!validId(plan.conditions[c]?.manifest))) fail("missing condition manifest");
  if(!(plan.conditions.C.bytes<=plan.conditions.B.bytes&&plan.conditions.B.bytes<=plan.conditions.A.bytes)||new Set(cs.map(c=>plan.conditions[c].commit)).size!==3) fail("condition sizes or commits invalid");
  if(!Array.isArray(runs)||runs.length!==plan.tasks.length*9) fail("incomplete run matrix");
  const ids=new Set(), evidence=new Set(), cells=new Set();
  for(const r of runs) {
    if(!r||!plan.tasks.includes(r.task)||!cs.includes(r.condition)||![1,2,3].includes(r.replicate)||!validId(r.id)||ids.has(r.id)||r.commit!==plan.conditions[r.condition].commit||r.environment!==plan.environment||r.judge!==plan.judge||!Number.isFinite(r.score)||r.score<0||r.score>10||typeof r.hard_pass!=="boolean") fail("invalid run");
    if(r.isolated!==true||r.leak_audit!=="pass"||r.blind_audit!=="pass"||r.nontext_match!==true||r.probe_completed!==true||r.judge_completed!==true) fail("invalid or contaminated run; no prune");
    if(!["transcript","artifact","probe","grade","exposure"].every(k=>validId(r[k]))) fail("missing evidence reference");
    if(evidence.has(r.transcript)||evidence.has(r.grade)) fail("reused transcript or grade");
    evidence.add(r.transcript); evidence.add(r.grade); ids.add(r.id);
    const cell=[r.task,r.condition,r.replicate].join("^@");if(cells.has(cell)) fail("duplicate run cell");cells.add(cell);
  }
  const scorecard=Object.fromEntries(cs.map(c=>{
    const rows=runs.filter(r=>r.condition===c);
    const medians=Object.fromEntries(plan.tasks.map(t=>[t,rows.filter(r=>r.task===t).map(r=>r.score).sort((a,b)=>a-b)[1]]));
    return [c,{bytes:plan.conditions[c].bytes,hard_pass:rows.every(r=>r.hard_pass),medians,score:Object.values(medians).reduce((a,b)=>a+b,0)/plan.tasks.length}];
  }));
  let winner=null;
  for(const c of cs) {
    const x=scorecard[c];
    if(!x.hard_pass) continue;
    if(winner===null){winner=c;continue;}
    const y=scorecard[winner];
    if(x.bytes>y.bytes&&x.score-y.score>=plan.threshold&&plan.tasks.every(t=>x.medians[t]>=y.medians[t])) winner=c;
  }
  return {status:winner===null?"NO_SAFE_CONDITION":"CANDIDATE_ONLY",winner,scorecard,automatic_deletion:false};
}

function selfTest(){
  let n=0;const assert=(x)=>{if(!x)throw Error("self-test failed");n++};
  assert(classifyPath("AGENTS.md")==="agent-facing");assert(classifyPath(".cursor/rules/a.mdc")==="agent-facing");assert(classifyPath("skills/a/SKILL.md")==="agent-facing");assert(classifyPath("docs/design.md")==="review-candidate");assert(classifyPath("src/index.ts")===null);
  const plan={version:1,baseline:"0".repeat(40),environment:"fixed",judge:"independent",rubric:"rubric.json",probe_suite:"probes",replicates:3,threshold:2,tasks:["one","two"],conditions:{C:{commit:"1".repeat(40),bytes:10,manifest:"c"},B:{commit:"2".repeat(40),bytes:20,manifest:"b"},A:{commit:"3".repeat(40),bytes:30,manifest:"a"}}};
  const rows=(scores,unsafe)=>plan.tasks.flatMap(task=>["C","B","A"].flatMap(condition=>[1,2,3].map(replicate=>{const id=[task,condition,replicate].join("-");return {task,condition,replicate,id,commit:plan.conditions[condition].commit,environment:plan.environment,judge:plan.judge,score:typeof scores[condition]==="number"?scores[condition]:scores[condition][task],hard_pass:condition!==unsafe,isolated:true,leak_audit:"pass",blind_audit:"pass",nontext_match:true,probe_completed:true,judge_completed:true,transcript:id+"-t",artifact:id+"-a",probe:id+"-p",grade:id+"-g",exposure:id+"-e"}})));
  assert(decide(plan,rows({C:7,B:8,A:8})).winner==="C");assert(decide(plan,rows({C:6,B:8,A:9})).winner==="B");assert(decide(plan,rows({C:5,B:6,A:8})).winner==="A");assert(decide(plan,rows({C:9,B:6,A:6},"C")).winner==="B");assert(decide(plan,rows({C:6,B:{one:5,two:10},A:6})).winner==="C");
  const reject=r=>{try{decide(plan,r);return false}catch{return true}};
  const good=rows({C:5,B:7,A:9});
  assert(reject(good.slice(1)));assert(reject(good.map((x,i)=>i===0?{...x,leak_audit:"unknown"}:x)));assert(reject(good.map((x,i)=>i===0?{...x,commit:"9".repeat(40)}:x)));assert(reject(good.map((x,i)=>i===0?{...x,grade:good[1].grade}:x)));
  assert(decide(plan,good.map(x=>({...x,hard_pass:false}))).status==="NO_SAFE_CONDITION");assert(decide(plan,good).automatic_deletion===false);
  return n;
}

function digest(bytes){return createHash("sha256").update(bytes).digest("hex")}
function inventory(root){
  root=resolve(root);
  const head=execFileSync("git",["-C",root,"rev-parse","HEAD"],{encoding:"utf8"}).trim();
  const dirty=execFileSync("git",["-C",root,"status","--porcelain"],{encoding:"utf8"}).length>0;
  const tracked=execFileSync("git",["-C",root,"ls-files","-z"],{encoding:"utf8",maxBuffer:64*1024*1024}).split("\0").filter(Boolean);
  const files=[],skipped=[];
  for(const path of [...new Set(tracked)].sort()){
    const kind=classifyPath(path);if(!kind)continue;
    const full=join(root,path);
    try{if(!lstatSync(full).isFile()){skipped.push({path,reason:"not a regular file"});continue;}const b=readFileSync(full);files.push({path,kind,bytes:b.length,sha256:digest(b)});}catch(e){skipped.push({path,reason:e.code||"unreadable"});}
  }
  return {head,dirty,files,skipped,total_bytes:files.reduce((n,f)=>n+f.bytes,0),scope:"tracked candidates; manually supplement external/injected/ignored instructions"};
}
const [command,...args]=process.argv.slice(2);
try{
  let out;
  if(command==="inventory"&&args.length===1)out=inventory(args[0]);
  else if(command==="score"&&args.length===2){
    const planBytes=readFileSync(args[0]), plan=JSON.parse(planBytes), result=JSON.parse(readFileSync(args[1],"utf8"));
    if(result.plan_sha256!==digest(planBytes))throw Error("preregistration hash mismatch");
    out=decide(plan,result.runs);
  }else if(command==="self-test"&&args.length===0)out={passed:selfTest()};
  else throw Error("usage: context-audit.mjs inventory <repo> | score <plan.json> <runs.json> | self-test");
  console.log(JSON.stringify(out,null,2));
}catch(e){console.error(e.message);process.exitCode=1;}
