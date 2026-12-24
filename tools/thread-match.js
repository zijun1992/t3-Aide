// Shared thread lookup for t3ctl and t3listen. Both install flat into the tools folder and require("./thread-match").
// Contract: exact id, else an id prefix of 8+ characters, else one exact title, else one title containing the words
// (newest updatedAt first). Several matches: AMBIGUOUS, never a guess. A short hex-like prefix says it needs 8+ characters.
// NOT_FOUND names t3q.py. strongMatch is an id, an 8+ prefix, or an exact title, so a partial title still checks the archive.
// lookupThread asks loadArchived() (an array of threads) only when the first list has no strong match; with unique (for changes), unless it has the full id.
// A failed read is appended to NOT_FOUND; a weak match already in hand is kept; AMBIGUOUS is left as it is.
"use strict";
const net = require("net"), os = require("os");
const fs = require("node:fs"), path = require("node:path"), { randomUUID } = require("node:crypto");

function clearAbandoned(lock) {
  try {
    const st = fs.lstatSync(lock);
    if (Date.now() - st.mtimeMs < 15000) return false;
    if (st.isFile()) { fs.unlinkSync(lock); return true; }
    if (!st.isDirectory()) return false;
    const files = fs.readdirSync(lock);
    if (files.length) {
      if (files.length !== 1 || !/^\d+\.[a-f0-9-]{36}$/.test(files[0])) return false;
      try { process.kill(parseInt(files[0], 10), 0); return false; }
      catch (e) { if (e.code !== "ESRCH") return false; }
      fs.unlinkSync(path.join(lock, files[0]));
    }
    fs.rmdirSync(lock);
    return true;
  } catch (e) {
    if (e.code === "ENOENT") return true;
    if (e.code === "ENOTEMPTY" || e.code === "ENOTDIR") return false;
    throw e;
  }
}

function withFileLock(file, change, { waitMs = 5000, busy } = {}) {
  const lock = `${file}.lock`, owner = path.join(lock, `${process.pid}.${randomUUID()}`);
  const deadline = Date.now() + waitMs;
  for (;;) {
    try { fs.mkdirSync(lock, { mode: 0o700 }); break; }
    catch (e) {
      if (e.code !== "EEXIST") throw e;
      if (clearAbandoned(lock)) continue;
      if (Date.now() >= deadline && busy) return busy();
      if (Date.now() >= deadline) throw new Error(`another command is writing ${path.basename(file)}; try again`);
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 25);
    }
  }
  fs.writeFileSync(owner, "", { flag: "wx", mode: 0o600 });
  const release = () => {
    if (!fs.existsSync(owner)) return;
    fs.unlinkSync(owner);
    fs.rmdirSync(lock);
  };
  process.once("exit", release);
  try { return change(); }
  finally { process.off("exit", release); release(); }
}

const norm = (s) => String(s == null ? "" : s).toLowerCase().replace(/\s+/g, " ").trim();
const idLike = (q) => /^[A-Za-z0-9_:-]{8,}$/.test(String(q)); // no whitespace, 8+ chars; colons allowed (thread:project:…)
const strongMatch = (t, q) => { q = String(q); return t.id === q || (q.length >= 8 && String(t.id).startsWith(q)) || norm(t.title) === norm(q); };
function pickThread(all, q) {
  q = String(q); if (!norm(q)) throw new Error("USAGE: the thread id or title is blank");
  const list = (m) => m.slice(0, 8).map((t) => `${t.id}  ${t.title}`).join("\n  ");
  const amb = (m) => { throw new Error(`AMBIGUOUS: ${m.length} threads match "${q}". Pass the full id:\n  ${list(m)}`); };
  const exact = all.find((t) => t.id === q); if (exact) return exact;
  if (q.length >= 8) { const pre = all.filter((t) => String(t.id).startsWith(q)); if (pre.length === 1) return pre[0]; if (pre.length > 1) amb(pre); }
  const query = norm(q), same = [], m = [];
  for (const t of all) {
    const title = norm(t.title);
    if (title === query) same.push(t);
    else if (title.includes(query)) m.push(t);
  }
  if (same.length === 1) return same[0];
  if (same.length > 1) amb(same);
  m.sort((a, b) => String(b.updatedAt || "").localeCompare(String(a.updatedAt || "")));
  if (!m.length) throw new Error(`NOT_FOUND: no thread matches "${q}"${/^[0-9a-f-]{1,7}$/i.test(q) ? " (an id prefix needs 8 or more characters)" : ""}. Find it with: T3_Q='<words>' python3 t3q.py thread`);
  if (m.length > 1) amb(m);
  return m[0];
}
// NOT_FOUND from the lists we could read, plus why the archived list was skipped. Any other error is returned unchanged.
function archiveUnchecked(err, readErr) {
  if (!err || !/^NOT_FOUND/.test(String(err.message))) return err;
  const why = String(readErr && readErr.message != null ? readErr.message : readErr).slice(0, 160);
  return new Error(`${err.message} (T3's archived threads couldn't be checked: ${why})`);
}
async function lookupThread(q, listed, loadArchived, { unique = false } = {}) {
  q = String(q);
  let hit = null, miss = null;
  try { hit = pickThread(listed, q); if (hit.id === q || (!unique && strongMatch(hit, q))) return hit; } catch (e) { if (!norm(q)) throw e; miss = e; }
  let archived;
  try { archived = await loadArchived(); if (!Array.isArray(archived)) throw new Error("T3 returned no list"); } catch (err) {
    if (unique) throw new Error(`ARCHIVE_UNREAD: T3's archived threads couldn't be checked, so "${q}" could mean more than one thread. Pass the full id of an active thread, or try again. (${String(err.message).slice(0, 160)})`);
    if (hit) return hit;
    throw archiveUnchecked(miss, err);
  }
  const seen = new Set(listed.map((t) => t.id));
  const combined = [...listed];
  for (const t of archived) {
    if (seen.has(t.id)) continue;
    seen.add(t.id);
    combined.push(t);
  }
  return pickThread(combined, q);
}
const runtimeInt = (v) => (Number.isInteger(v) ? v : typeof v === "string" && /^\d+$/.test(v) ? +v : NaN);
function canonicalHost(raw) {
  let h = String(raw).trim();
  if (h.startsWith("[") && h.endsWith("]")) h = h.slice(1, -1);
  h = h.toLowerCase();
  if (h === "localhost") return h;
  if (net.isIP(h) === 6) { try { return new URL(`http://[${h}]`).hostname.replace(/^\[|\]$/g, ""); } catch {} }
  return h;
}
function isLocalIP(h) {
  if (net.isIP(h) === 4) { const [a, b] = h.split(".").map(Number); return a === 127 || a === 10 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254) || (a === 100 && b >= 64 && b <= 127); }
  if (net.isIP(h) === 6) return h === "::1" || /^f(?:[cd][0-9a-f]{2}|e[89ab][0-9a-f]):/i.test(h);
  return false;
}
function localInterfaceHosts(ifaces = os.networkInterfaces()) {
  const out = new Set();
  for (const list of Object.values(ifaces || {})) {
    for (const entry of list || []) {
      if (!entry || typeof entry.address !== "string") continue;
      const addr = entry.address.split("%")[0];
      if (addr) out.add(canonicalHost(addr));
    }
  }
  return out;
}
function validateRuntime(rt, { allowRemote = false, tool = "t3ctl", interfaces } = {}) {
  const bad = (msg) => ({ ok: false, code: "BAD_RUNTIME", message: msg });
  if (!rt || typeof rt !== "object" || Array.isArray(rt)) return bad("server-runtime.json is malformed; start T3 Code again.");
  const port = runtimeInt(rt.port);
  if (!(port >= 1 && port <= 65535)) return bad("server-runtime.json has no usable port; start T3 Code again.");
  if (rt.pid !== undefined && rt.pid !== null) {
    const pid = runtimeInt(rt.pid);
    if (!(pid >= 1 && pid <= 2 ** 31 - 1)) return bad("server-runtime.json has an unusable pid; start T3 Code again.");
  }
  let raw = rt.host === undefined || rt.host === null || rt.host === "" ? "127.0.0.1" : rt.host;
  if (typeof raw !== "string" || raw.length > 64) return bad("server-runtime.json has an unusable host; start T3 Code again.");
  const bracketed = raw.startsWith("[") || raw.endsWith("]");
  if (bracketed && !(raw.startsWith("[") && raw.endsWith("]"))) return bad("server-runtime.json has an unusable host; start T3 Code again.");
  const inner = bracketed ? raw.slice(1, -1) : raw;
  if (!inner || !/^[A-Za-z0-9.:-]+$/.test(inner)) return bad("server-runtime.json has an unusable host; start T3 Code again.");
  if ((bracketed || inner.includes(":")) && net.isIP(inner) !== 6) return bad("server-runtime.json has an unusable host; start T3 Code again.");
  let h = canonicalHost(inner);
  if (h === "0.0.0.0" || h === "::") h = "127.0.0.1";
  const loopback = h === "localhost" || h === "::1" || (net.isIP(h) === 4 && h.startsWith("127."));
  const isLocal = loopback || (isLocalIP(h) && localInterfaceHosts(interfaces).has(h));
  if (!isLocal && !allowRemote) {
    return { ok: false, code: "T3_REMOTE_HOST", message: `server-runtime.json names a remote host, and ${tool} sends a bearer token over plain HTTP. Use a local T3 Code, or set T3_ALLOW_REMOTE=1 only on a trusted network.` };
  }
  const base = `http://${h.includes(":") ? `[${h}]` : h}:${port}`;
  try { new URL(base); } catch { return bad("server-runtime.json has an unusable host; start T3 Code again."); }
  return { ok: true, base, host: h, port };
}
const LIVE_RUN = new Set(["preparing", "starting", "running", "waiting"]); // T3 CommandPolicy isActiveRun
function homeRedactor(home = os.homedir()) {
  if (!home || home.length <= 1) return (s) => s;
  const trimmed = home.replace(/[\\/]+$/, "");
  if (trimmed.length <= 1) return (s) => s;
  const esc = trimmed.split(/[\\/]+/).map((p) => p.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[\\\\/]");
  const re = new RegExp(`${esc}(?![A-Za-z0-9_-])`, process.platform === "win32" ? "gi" : "g");
  return (s) => String(s ?? "").replace(re, "~");
}
// SECRET_KEYS: word for word the same as scripts/scan-private.py (tests/install_test.py checks).
const SECRET_KEYS = String.raw`sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}|(?:sk|rk)_[a-z]+_[A-Za-z0-9_]{16,}|whsec_[A-Za-z0-9+/=_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abposr]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}|npm_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----|https://hooks\.slack\.com/services/[A-Za-z0-9/]+|https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+`;
const PEM = /-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|$)/g;
const KEY_NAME = String.raw`(?:[A-Za-z0-9]{1,24}[_-]){0,4}(?:(?:api|secret|access|private|client)[_-]?(?:key|secret)s?|secrets?|passwds?|passwords?)|[a-z][A-Za-z0-9]{0,24}(?:ApiKey|SecretKey|AccessKey|PrivateKey|ClientSecret|AccessToken|RefreshToken|AuthToken|Password|Passwd|Secret|Token)`;
const TOK_NAME = String.raw`(?:[A-Za-z0-9]{1,24}[_-]){0,4}tokens?`;
const QUOTED_VAL = String.raw`"(?:[^"\\\r\n]|\\[^\r\n])*["\\]?|'(?:[^'\\\r\n]|\\[^\r\n])*['\\]?`;
const VAL = String.raw`(?:${QUOTED_VAL}|\S{4,})`;
const TOK_VAL = String.raw`(?:${QUOTED_VAL}|(?!\d+(?:[.,_]\d+)*(?=[,.;}\])]*(?:\s|$|,"[^"\r\n]*":)))\S{4,})`;
const RED = new RegExp(`(?<![A-Za-z0-9])(?:${SECRET_KEYS})|(?:(?<![A-Za-z0-9_-])(?:[A-Za-z0-9]{1,16}[_-])?|(?<=%[0-9A-Fa-f]{2}))eyJ[A-Za-z0-9_-]{15,}\\.[A-Za-z0-9_.-]{1,}|(?<![A-Za-z0-9_])(?:${KEY_NAME})["']?\\s*[:=]\\s*${VAL}|(?<![A-Za-z0-9_])(?:${TOK_NAME})["']?\\s*[:=]\\s*${TOK_VAL}|["']?\\bauthorization["']?\\s*[:=]\\s*(?:${QUOTED_VAL}|[^\\r\\n,}]+)|(?<=://)[^/\\s@?#]+(?=@)|\\bbearer\\s+[A-Za-z0-9._~+/=-]{16,}`, "gi");
const COUNT_TOKEN_KEY = /^(?:(?:max|min|input|output|prompt|completion|cached|cache[_-](?:read|write|creation)|total|context|reasoning|thought)[_-]){1,4}tokens?$/i;
const CRED_KEY = /^(?:(?:[A-Za-z0-9]{1,24}[_-]){0,4}(?:authorization|tokens?|secrets?|passwds?|passwords?|(?:api|secret|access|private|client)[_-]?(?:key|secret)s?)|[a-z][A-Za-z0-9]{0,24}(?:ApiKey|SecretKey|AccessKey|PrivateKey|ClientSecret|AccessToken|RefreshToken|AuthToken|Password|Passwd|Secret|Token))$/i;
const _redactHome = homeRedactor();
const redact = (text) => String(text ?? "").replace(PEM, "[redacted]").replace(RED, "[redacted]");
const clean = (text) => _redactHome(redact(text));
const isCredKey = (key) => CRED_KEY.test(key) && !COUNT_TOKEN_KEY.test(key);
function maskFields(value, key, mask) {
  if (typeof value === "string") {
    if (/(^id$|Id$)/.test(key)) return value;
    return isCredKey(key) ? "[redacted]" : mask(value);
  }
  if (!value || typeof value !== "object") return value;
  if (isCredKey(key)) return "[redacted]";
  if (Array.isArray(value)) return value.map(item => maskFields(item, key, mask));
  const out = {};
  for (const k of Object.keys(value)) out[k] = maskFields(value[k], k, mask);
  return out;
}
const redactValue = (value, key = "") => maskFields(value, key, redact);
const cleanEvent = (value, key = "") => maskFields(value, key, clean);
const threadPath = (id) => `/api/orchestration/threads/${encodeURIComponent(id)}`;
async function recentThread(request, id, holds) {
  const response = await request(`${threadPath(id)}/bounded`);
  if (!response.ok) return null;
  const { projection } = await response.json().catch(() => ({}));
  return projection && holds(projection) ? projection : null;
}
const itemText = (item) => item.text ?? item.content ?? (item.message && item.message.text);
const isReply = (item) => item.type === "assistant_message" && typeof itemText(item) === "string" && /\S/.test(itemText(item));
const ownRows = (projection) => (projection.visibleTurnItems || []).filter((row) => row.visibility === "local").map((row) => row.item);
const byOrdinal = (projection) => [...(projection.runs || [])].sort((a, b) => a.ordinal - b.ordinal);
const unbroken = (runs) => runs.every((run, i) => !i || run.ordinal === runs[i - 1].ordinal + 1);
const neverSent = (run) => run.status === "cancelled" && !run.startedAt;
const isHidden = (run) => run.status === "queued" || run.status === "rolled_back";
const holdsEveryMessage = (projection) => { const runs = byOrdinal(projection); return unbroken(runs) && !runs.some(isHidden); };
function holdsLastReply(projection) {
  const reply = (projection.turnItems || []).findLast(isReply), run = reply && (projection.runs || []).find((r) => r.id === reply.runId);
  return !!run && holdsRunsAfter(projection, run) && !projection.runs.some((r) => r.status === "rolled_back");
}
const holdsRunsAfter = (projection, run) => unbroken(byOrdinal(projection).filter((r) => r.ordinal >= run.ordinal));
function holdsRequestCard(projection, request) {
  return ownRows(projection).some((item) => item.requestId === request.id && (item.type === "user_input_request" || item.type === "approval_request"));
}
const latestOf = (projection, picks) => byOrdinal(projection).filter(picks).at(-1);
const startsBefore = (projection, run) => { const ordinals = new Map((projection.runs || []).map((r) => [r.id, r.ordinal])); return ownRows(projection).some((item) => ordinals.get(item.runId) < run.ordinal); };
function holdsLastStartedRun(projection) {
  const run = latestOf(projection, (r) => r.startedAt);
  return !!run && run.status !== "rolled_back" && holdsRunsAfter(projection, run) && startsBefore(projection, run);
}
function holdsLastTurnCount(projection, isSettled) {
  const run = latestOf(projection, isSettled);
  return !!run && holdsRunsAfter(projection, run) && (projection.checkpoints || []).some((c) => c.runId === run.id && c.appRunOrdinal > 0 && (c.status === "ready" || c.status === "missing"));
}
function holdsRunEnd(projection, run) {
  const own = (projection.turnItems || []).filter((item) => item.runId === run.id);
  const needsError = run.status === "failed" || run.status === "error";
  if (own.some(isReply) && (!needsError || own.some((item) => item.type === "error"))) return true;
  return startsBefore(projection, run);
}
function holdsRunsSince(projection, since) {
  const rows = ownRows(projection), runs = byOrdinal(projection);
  if (!rows.length || !(Date.parse(rows[0].startedAt) < since)) return false;
  const first = runs.findIndex((run) => run.id === rows.find((item) => item.runId)?.runId);
  if (first < 0) return false;
  const shown = runs.slice(first);
  return unbroken(shown) && shown.every((run) => !run.completedAt || Date.parse(run.completedAt) < since || holdsRunEnd(projection, run));
}
module.exports = { threadPath, recentThread, neverSent, holdsLastReply, holdsEveryMessage, holdsRequestCard, holdsRunsAfter, holdsLastStartedRun, holdsLastTurnCount, holdsRunEnd, holdsRunsSince, withFileLock, LIVE_RUN, homeRedactor, SECRET_KEYS, RED, PEM, CRED_KEY, redact, clean, redactValue, cleanEvent, norm, idLike, strongMatch, pickThread, archiveUnchecked, lookupThread, canonicalHost, localInterfaceHosts, validateRuntime };
