#!/usr/bin/env node
// export.js (Node 18+) --project <name|path|id|all> [--days 14] [--out file.json]  : read-only, redacted project activity for reports
const fs=require("fs"),path=require("path"),os=require("os");
const die=(c,m)=>{console.error(c+": "+m);process.exit(1)};
const {validateRuntime,clean,redact}=(()=>{try{return require("./thread-match")}catch(e){if(e.code!=="MODULE_NOT_FOUND")throw e;die("TOOLS_INCOMPLETE","thread-match.js must be next to export.js. Reinstall the tools (t3-install-tools).")}})();
// args like t3ctl: --key value, --key=value (use = for a value that starts with --), --flag
const args=(v)=>{const o={};for(let i=0;i<v.length;i++){if(!v[i].startsWith("--"))die("USAGE",`unexpected text: a value with spaces must be quoted as one argument`);const eq=v[i].indexOf("=");if(eq>2){o[v[i].slice(2,eq)]=v[i].slice(eq+1);continue}
 o[v[i].slice(2)]=v[i+1]!==undefined&&!v[i+1].startsWith("--")?v[++i]:true}return o};
const a=args(process.argv.slice(2));
for(const k of Object.keys(a))if(!["project","days","out"].includes(k))die("USAGE",`unknown option --${k} (export.js --project <id|folder|title|all> [--days 14] [--out file.json])`);
for(const k of ["days","out"])if(a[k]===true||a[k]==="")die("USAGE",`--${k} needs a value`);
if(a.days!==undefined&&!(+a.days>0))die("USAGE","--days needs a positive number");
const Q=("project" in a&&a.project!==true?String(a.project):"project" in a?"":"all").trim(),q=Q.toLowerCase(); // ids match exactly; titles and folders ignore case
if(!q)die("USAGE","--project needs a value (a project id, folder, title, or all)");
if(+process.versions.node.split(".")[0]<18||typeof fetch==="undefined")die("NODE_TOO_OLD","needs Node 18 or newer (found "+process.version+"). Install the current LTS from https://nodejs.org");
const t3Dir=()=>{const H=os.homedir();for(let v of [process.env.T3_HOME,process.env.T3CODE_HOME]){v=(v||"").trim();if(!v)continue;if(v.startsWith("~"))v=path.join(H,v.slice(1));return fs.existsSync(path.join(v,"server-runtime.json"))||fs.existsSync(path.join(v,"statev2.sqlite"))?v:path.join(v,"userdata")}
 const b=path.join(H,".t3");return ["userdata","dev"].map(d=>path.join(b,d)).find(d=>fs.existsSync(path.join(d,"server-runtime.json")))||path.join(b,"userdata")};
let rt;try{rt=JSON.parse(fs.readFileSync(path.join(t3Dir(),"server-runtime.json"),"utf8"))}catch{die("T3_NOT_RUNNING","T3 Code isn't running on this computer (no server-runtime.json). Open T3 Code and try again.")}
const rv=validateRuntime(rt,{allowRemote:process.env.T3_ALLOW_REMOTE==="1",tool:"export.js"});if(!rv.ok)die(rv.code,rv.message);
let T="";try{T=fs.readFileSync(path.join(__dirname,"token"),"utf8").trim()}catch{}if(!T)die("NO_TOKEN","no `token` file next to this script yet. Ask T3 Tots to issue one (setup step), then retry.");
const H={Authorization:"Bearer "+T,"x-t3-orchestration-protocol":"2"};const B=rv.base;
const fetchTimeoutMs=()=>{const ms=Number(process.env.T3_FETCH_TIMEOUT_MS);return Number.isInteger(ms)&&ms>0&&ms<=2147483647?ms:30000};
const get=async p=>{let r;try{r=await fetch(B+p,{headers:H,signal:AbortSignal.timeout(fetchTimeoutMs())})}catch(e){throw new Error(`T3_NOT_REACHABLE: can't reach T3 at ${B} (${(e.cause&&e.cause.code)||e.message}). Is T3 Code open?`)}
 if(r.status===401||r.status===403)throw new Error(`TOKEN_REJECTED (HTTP ${r.status}): the T3 Tots token expired or was revoked. Reissue it (see Token in t3-tots-rules).`);if(!r.ok)throw new Error(p+" "+r.status);return r.json()};
const red=s=>clean(s??"");
const np=s=>String(s||"").toLowerCase().replace(/\\/g,"/").replace(/\/+$/,"");
const cut=(s,n)=>{s=red(s);return s.length>n?s.slice(0,n)+"…":s};
(async()=>{const sh=await get("/api/orchestration/shell");const days=+a.days||14,since=Date.now()-days*864e5;
// "all", else an exact id, else an exact folder, else an exact title (more than one: AMBIGUOUS, like t3ctl), else every title containing the words (named in a note)
const tiers=q==="all"?[sh.projects]:[p=>p.id===Q,p=>np(p.workspaceRoot)===np(path.resolve(Q.replace(/^~(?=$|[\/\\])/,os.homedir()))),p=>String(p.title||"").toLowerCase()===q].map(f=>sh.projects.filter(f));
const exact=tiers.find(m=>m.length)||[];
if(q!=="all"&&exact.length>1)die("AMBIGUOUS",`${exact.length} projects match "${red(q)}" exactly. Pass the id or folder:\n  ${exact.slice(0,8).map(p=>`${p.id}  ${red(p.title)}  ${red(p.workspaceRoot)}`).join("\n  ")}`);
const projs=exact.length?exact:sh.projects.filter(p=>String(p.title||"").toLowerCase().includes(q)); // several titles containing the words: all of them, and they are listed below
if(!projs.length)die("NOT_FOUND",`no project matches "${red(q)}"`);if(!exact.length&&projs.length>1)console.error(`note: ${projs.length} projects contain "${red(q)}": ${projs.map(p=>red(p.title)).join(" | ")}`);const pid=new Set(projs.map(p=>p.id));
const ts=sh.threads.filter(t=>pid.has(t.projectId)&&Date.parse(t.updatedAt)>=since);
let started={};try{started=JSON.parse(fs.readFileSync(path.join(__dirname,"started-here.json"),"utf8"))||{}}catch{} // threads T3 Tots started count as the user's (same rule as t3ctl)
const projMap=new Map(projs.map(p=>[p.id,red(p.title)]));
const out={generatedAt:new Date().toISOString(),days,computer:os.hostname(),projects:projs.map(p=>({title:red(p.title),root:red(p.workspaceRoot)})),threads:new Array(ts.length)};
const CONC=8;let nextIdx=0;
const worker=async()=>{for(;;){const idx=nextIdx++;if(idx>=ts.length)return;const t=ts[idx];
 let p;try{p=(await get("/api/orchestration/threads/"+encodeURIComponent(t.id))).projection}catch(e){if(/^(TOKEN_REJECTED|T3_NOT_REACHABLE)/.test(e.message))throw e;out.threads[idx]={title:red(t.title),project:projMap.get(t.projectId),status:t.status,createdAt:t.createdAt,updatedAt:t.updatedAt,error:red(e.message)};continue}
 const items=p.turnItems;
 const files=new Map();for(const i of items)if(i.type==="file_change"){const fn=red(i.fileName);if(fn)files.set(fn,(files.get(fn)||0)+1)}
 for(const c of p.checkpoints||[])for(const f of c.files||[]){const fn=red(typeof f==="string"?f:f?.path||f?.filePath);if(fn&&!files.has(fn))files.set(fn,1)}
 const msgItems=items.filter(i=>(i.type==="user_message"||i.type==="assistant_message")&&i.text);
 const fmt=i=>({role:i.type==="user_message"?"user":"assistant",at:i.createdAt||i.startedAt,text:cut(i.text,i.type==="user_message"?700:900)});
 const conversation=msgItems.length<=8?msgItems.map(fmt):[...msgItems.slice(0,4).map(fmt),{role:"gap",text:`… ${msgItems.length-8} more messages …`},...msgItems.slice(-4).map(fmt)];
 out.threads[idx]={title:red(t.title),project:projMap.get(t.projectId),spawned:/^(mcp|provider)$/.test(t.creationSource)&&!started[t.id],model:t.modelSelection?.model,effort:(t.modelSelection?.options||[]).find(o=>/effort|variant/i.test(o.id))?.value||null,
  status:t.activeRunId?"running":t.status,settled:t.settledOverride==="settled"||(!!t.settledAt&&t.settledOverride!=="unsettled"),pendingRequest:!!t.pendingRuntimeRequest,actionablePlan:!!t.hasActionableProposedPlan,lastError:t.lastError?cut(t.lastError.message||JSON.stringify(t.lastError),200):null,
  createdAt:t.createdAt,updatedAt:t.updatedAt,runs:p.runs.length,commands:items.filter(i=>i.type==="command_execution").length,files:[...files].map(([f,n])=>({file:f,edits:n})).slice(0,60),conversation};}};
await Promise.all(Array.from({length:Math.min(CONC,ts.length)},worker));
const s=JSON.stringify(out,null,1);if(a.out){fs.mkdirSync(path.dirname(path.resolve(a.out)),{recursive:true});fs.writeFileSync(a.out,s,{mode:0o600});console.log("wrote",a.out,out.threads.length,"threads")}else console.log(s);})().catch(e=>{console.error("error:",redact(e.message));process.exit(1)});
