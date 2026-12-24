#!/usr/bin/env node
// survey.js (Node 18+): read-only activity survey of T3 threads (projects, models, waiting, stale). Token: `token` next to this script.
const fs=require("fs"),path=require("path"),os=require("os");
const die=(c,m)=>{console.error(c+": "+m);process.exit(1)};
const {validateRuntime,clean,redact}=(()=>{try{return require("./thread-match")}catch(e){if(e.code!=="MODULE_NOT_FOUND")throw e;die("TOOLS_INCOMPLETE","thread-match.js must be next to survey.js. Reinstall the tools (t3-install-tools).")}})();
if(+process.versions.node.split(".")[0]<18||typeof fetch==="undefined")die("NODE_TOO_OLD","needs Node 18 or newer (found "+process.version+"). Install the current LTS from https://nodejs.org");
const t3Dir=()=>{const H=os.homedir();for(let v of [process.env.T3_HOME,process.env.T3CODE_HOME]){v=(v||"").trim();if(!v)continue;if(v.startsWith("~"))v=path.join(H,v.slice(1));return fs.existsSync(path.join(v,"server-runtime.json"))||fs.existsSync(path.join(v,"statev2.sqlite"))?v:path.join(v,"userdata")}
 const b=path.join(H,".t3");return ["userdata","dev"].map(d=>path.join(b,d)).find(d=>fs.existsSync(path.join(d,"server-runtime.json")))||path.join(b,"userdata")};
let rt;try{rt=JSON.parse(fs.readFileSync(path.join(t3Dir(),"server-runtime.json"),"utf8"))}catch{die("T3_NOT_RUNNING","T3 Code isn't running on this computer (no server-runtime.json). Open T3 Code and try again.")}
const rv=validateRuntime(rt,{allowRemote:process.env.T3_ALLOW_REMOTE==="1",tool:"survey.js"});if(!rv.ok)die(rv.code,rv.message);
let T="";try{T=fs.readFileSync(path.join(__dirname,"token"),"utf8").trim()}catch{}if(!T)die("NO_TOKEN","no `token` file next to this script yet. Ask T3 Tots to issue one (setup step), then retry.");
const H={Authorization:"Bearer "+T,"x-t3-orchestration-protocol":"2"};const B=rv.base;
const fetchTimeoutMs=()=>{const ms=Number(process.env.T3_FETCH_TIMEOUT_MS);return Number.isInteger(ms)&&ms>0&&ms<=2147483647?ms:30000};
const get=async p=>{let r;try{r=await fetch(B+p,{headers:H,signal:AbortSignal.timeout(fetchTimeoutMs())})}catch(e){throw new Error(`T3_NOT_REACHABLE: can't reach T3 at ${B} (${(e.cause&&e.cause.code)||e.message}). Is T3 Code open?`)}
 if(r.status===401||r.status===403)throw new Error(`TOKEN_REJECTED (HTTP ${r.status}): the T3 Tots token expired or was revoked. Reissue it (see Token in t3-tots-rules).`);if(!r.ok)throw new Error(p+" "+r.status);return r.json()};
const red=s=>clean(s??"");
(async()=>{const j=await get("/api/orchestration/shell");
const P=Object.fromEntries(j.projects.map(p=>[p.id,red(p.title)]));const now=Date.now();
let started={};try{started=JSON.parse(fs.readFileSync(path.join(__dirname,"started-here.json"),"utf8"))||{}}catch{} // threads T3 Tots started count as the user's (same rule as t3ctl)
const user=j.threads.filter(t=>!/^(mcp|provider)$/.test(t.creationSource)||!!started[t.id]);
console.log("threads",j.threads.length,"user-made",user.length,"projects",j.projects.length);
const by=Object.create(null),m=Object.create(null),st={},waiting=[],stale=[],recent=[];
for(const t of user){
  const age=(now-Date.parse(t.updatedAt))/864e5, k=P[t.projectId]||"?", b=by[k]=by[k]||{n:0,n7:0,n30:0,last:""};
  b.n++; if(age<7)b.n7++; if(age<30)b.n30++; if(t.updatedAt>b.last)b.last=t.updatedAt;
  st[t.status]=(st[t.status]||0)+1;
  if(age<30){const mk=t.modelSelection?.model+" "+((t.modelSelection?.options||[]).find(o=>/effort|variant/i.test(o.id))?.value||"");m[mk]=(m[mk]||0)+1;recent.push(t)}
  if(t.pendingRuntimeRequest||t.hasActionableProposedPlan||t.lastError)waiting.push(t);
  if(!(t.settledOverride==="settled"||(!!t.settledAt&&t.settledOverride!=="unsettled"))&&!t.archivedAt&&age>3&&age<30)stale.push(t);
}
console.log("\nproject total/7d/30d/last");for(const [k,v] of Object.entries(by).sort((a,b)=>b[1].n30-a[1].n30))console.log(k,v.n,v.n7,v.n30,v.last.slice(0,10));
console.log("\nmodels 30d");for(const [k,v] of Object.entries(m).sort((a,b)=>b[1]-a[1]).slice(0,12))console.log(v,k);
console.log("\nstatus");console.log(st);
console.log("\nwaiting (pending request / actionable plan / error)");for(const t of waiting)console.log("-",P[t.projectId],"|",red(t.title),"|",t.pendingRuntimeRequest?"request":t.hasActionableProposedPlan?"plan":"error",t.updatedAt.slice(0,10));
console.log("\nstale active (not settled, idle 3-30d)");for(const t of stale)console.log("-",P[t.projectId],"|",red(t.title),"|",t.updatedAt.slice(0,10));
console.log("\nrecent titles 30d");recent.sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt));for(const t of recent.slice(0,70))console.log(t.updatedAt.slice(5,10),P[t.projectId],"|",red(t.title));
})().catch(e=>{console.error("error:",redact(e.message));process.exit(1)});
