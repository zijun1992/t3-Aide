#!/usr/bin/env node
// survey.js (Node 18+): read-only activity survey of T3 threads (projects, models, waiting, stale). Token: `token` next to this script.
const fs=require("fs"),path=require("path"),os=require("os"),net=require("net");
const {clean,redact}=(()=>{try{return require("./redact")}catch(e){if(e.code!=="MODULE_NOT_FOUND")throw e;console.error("TOOLS_INCOMPLETE: redact.js must be next to survey.js. Reinstall the tools (t3-install-tools).");process.exit(1)}})();
const die=(c,m)=>{console.error(c+": "+m);process.exit(1)};
if(+process.versions.node.split(".")[0]<18||typeof fetch==="undefined")die("NODE_TOO_OLD","needs Node 18 or newer (found "+process.version+"). Install the current LTS from https://nodejs.org");
const t3Dir=()=>{const H=os.homedir();for(let v of [process.env.T3_HOME,process.env.T3CODE_HOME]){v=(v||"").trim();if(!v)continue;if(v.startsWith("~"))v=path.join(H,v.slice(1));return fs.existsSync(path.join(v,"server-runtime.json"))||fs.existsSync(path.join(v,"statev2.sqlite"))?v:path.join(v,"userdata")}
 const b=path.join(H,".t3");return ["userdata","dev"].map(d=>path.join(b,d)).find(d=>fs.existsSync(path.join(d,"server-runtime.json")))||path.join(b,"userdata")};
let rt;try{rt=JSON.parse(fs.readFileSync(path.join(t3Dir(),"server-runtime.json"),"utf8"))}catch{die("T3_NOT_RUNNING","T3 Code isn't running on this computer (no server-runtime.json). Open T3 Code and try again.")}
const runtimeInt=v=>Number.isInteger(v)?v:typeof v==="string"&&/^\d+$/.test(v)?+v:NaN;
const canonicalHost=h=>{h=String(h).toLowerCase();if(h==="localhost")return h;if(net.isIP(h)===6){try{return new URL(`http://[${h}]`).hostname.replace(/^\[|\]$/g,"")}catch{}}return h};
function runtimeBase(rt){
 const port=runtimeInt(rt.port);if(!(port>=1&&port<=65535))die("BAD_RUNTIME","server-runtime.json has no usable port; start T3 Code again.");
 if(rt.pid!==undefined){const pid=runtimeInt(rt.pid);if(!(pid>=1&&pid<=2**31-1))die("BAD_RUNTIME","server-runtime.json has an unusable pid; start T3 Code again.");}
 let h=rt.host===undefined||rt.host===null||rt.host===""?"127.0.0.1":rt.host;
 if(typeof h!=="string"||h.length>64||!/^[A-Za-z0-9.:-]+$/.test(h))die("BAD_RUNTIME","server-runtime.json has an unusable host; start T3 Code again.");
 if(h==="0.0.0.0"||h==="::")h="127.0.0.1";
 h=canonicalHost(h);
 const loopback=h==="localhost"||h==="::1"||(net.isIP(h)===4&&h.startsWith("127."));
 if(!loopback&&process.env.T3_ALLOW_REMOTE!=="1")die("T3_REMOTE_HOST","server-runtime.json names a non-loopback host, and survey.js sends a bearer token over plain HTTP. Use a local T3 Code, or set T3_ALLOW_REMOTE=1 only on a trusted network.");
 return `http://${h.includes(":")?`[${h}]`:h}:${port}`;
}
const fetchTimeoutMs=()=>{const ms=Number(process.env.T3_FETCH_TIMEOUT_MS);return Number.isInteger(ms)&&ms>0&&ms<=2147483647?ms:30000};
const B=runtimeBase(rt);
let T="";try{T=fs.readFileSync(path.join(__dirname,"token"),"utf8").trim()}catch{}if(!T)die("NO_TOKEN","no `token` file next to this script yet. Ask T3 Tots to issue one (setup step), then retry.");
const H={Authorization:"Bearer "+T,"x-t3-orchestration-protocol":"2"};
const get=async p=>{let r;try{r=await fetch(B+p,{headers:H,signal:AbortSignal.timeout(fetchTimeoutMs())})}catch(e){throw new Error(`T3_NOT_REACHABLE: can't reach T3 at ${B} (${(e.cause&&e.cause.code)||e.name||e.message}). Is T3 Code open?`)}
 if(r.status===401||r.status===403)throw new Error(`TOKEN_REJECTED (HTTP ${r.status}): the T3 Tots token expired or was revoked. Reissue it (see Token in t3-tots-rules).`);if(!r.ok)throw new Error(`${p} ${r.status} ${redact(await r.text()).slice(0,300)}`);return r.json()};
const red=s=>clean(s??""); // titles and project names are redacted like export.js
(async()=>{const j=await get("/api/orchestration/shell");for(const t of j.threads)t.title=red(t.title);
const P=Object.fromEntries(j.projects.map(p=>[p.id,red(p.title)]));const now=Date.now(),d=s=>(now-Date.parse(s))/864e5;
let started={};try{started=JSON.parse(fs.readFileSync(path.join(__dirname,"started-here.json"),"utf8"))||{}}catch{} // threads T3 Tots started count as the user's (same rule as t3ctl)
const user=j.threads.filter(t=>!/^(mcp|provider)$/.test(t.creationSource)||!!started[t.id]);
console.log("threads",j.threads.length,"user-made",user.length,"projects",j.projects.length);
const by={};for(const t of user){const k=P[t.projectId]||"?";by[k]=by[k]||{n:0,n7:0,n30:0,last:""};by[k].n++;if(d(t.updatedAt)<7)by[k].n7++;if(d(t.updatedAt)<30)by[k].n30++;if(t.updatedAt>by[k].last)by[k].last=t.updatedAt}
console.log("\nproject total/7d/30d/last");for(const [k,v] of Object.entries(by).sort((a,b)=>b[1].n30-a[1].n30))console.log(k,v.n,v.n7,v.n30,v.last.slice(0,10));
const m={};for(const t of user.filter(t=>d(t.updatedAt)<30)){const k=t.modelSelection?.model+" "+((t.modelSelection?.options||[]).find(o=>/effort|variant/i.test(o.id))?.value||"");m[k]=(m[k]||0)+1}
console.log("\nmodels 30d");for(const [k,v] of Object.entries(m).sort((a,b)=>b[1]-a[1]).slice(0,12))console.log(v,k);
console.log("\nstatus");const st={};for(const t of user)st[t.status]=(st[t.status]||0)+1;console.log(st);
console.log("\nwaiting (pending request / actionable plan / error)");for(const t of user)if(t.pendingRuntimeRequest||t.hasActionableProposedPlan||t.lastError)console.log("-",P[t.projectId],"|",t.title,"|",t.pendingRuntimeRequest?"request":t.hasActionableProposedPlan?"plan":"error",t.updatedAt.slice(0,10));
console.log("\nstale active (not settled, idle 3-30d)");for(const t of user)if(!(t.settledOverride==="settled"||(!!t.settledAt&&t.settledOverride!=="unsettled"))&&!t.archivedAt&&d(t.updatedAt)>3&&d(t.updatedAt)<30)console.log("-",P[t.projectId],"|",t.title,"|",t.updatedAt.slice(0,10));
console.log("\nrecent titles 30d");for(const t of user.filter(t=>d(t.updatedAt)<30).sort((a,b)=>b.updatedAt.localeCompare(a.updatedAt)).slice(0,70))console.log(t.updatedAt.slice(5,10),P[t.projectId],"|",t.title);
})().catch(e=>{console.error("error:",redact(e.message));process.exit(1)});
