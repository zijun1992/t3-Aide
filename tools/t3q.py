#!/usr/bin/env python3
"""T3 Tots read-only query tool. Usage: python3 t3q.py <overview|waiting|thread|projects|health|usage>
Settings via env: T3_DAYS, T3_ALL=1, T3_Q (thread name or id), T3_LAST, T3_WEEK=1.
Data folder: T3CODE_HOME (T3 Code's own setting, default ~/.t3) + /userdata; T3_HOME may point at either folder.
Needs Python 3.8+. Opens statev2.sqlite read-only; never reads secrets/token/auth files."""
import sqlite3, os, re, json, sys, datetime as dt, difflib
if sys.version_info < (3, 8): print("PYTHON_TOO_OLD: t3q.py needs Python 3.8 or newer"); sys.exit(1)
try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
except Exception: pass
def t3_dir():  # T3 Code stores state in <T3CODE_HOME or ~/.t3>/userdata (dev builds: /dev), same for stable and Nightly
    for v in (os.environ.get("T3_HOME"), os.environ.get("T3CODE_HOME")):
        v = (v or "").strip()
        if not v: continue
        v = os.path.expanduser(v)
        if os.path.exists(os.path.join(v, "statev2.sqlite")) or os.path.exists(os.path.join(v, "server-runtime.json")): return v
        return os.path.join(v, "userdata")
    base = os.path.join(os.path.expanduser("~"), ".t3")
    for sub in ("userdata", "dev"):
        if os.path.exists(os.path.join(base, sub, "statev2.sqlite")): return os.path.join(base, sub)
    return os.path.join(base, "userdata")
D = t3_dir()
P = os.path.join(D, "statev2.sqlite")
HOME = os.path.expanduser("~")
def tilde(p): return p.replace(HOME, "~", 1) if p.startswith(HOME) else p
def loc(s):
    try:
        t = dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(); z = t.strftime("%Z")
        return t.strftime("%b %d %H:%M ") + (z if len(z) <= 5 else "UTC" + t.strftime("%z"))
    except Exception: return s or "-"
def ago_h(s):
    try: return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(s.replace("Z", "+00:00"))).total_seconds() / 3600
    except Exception: return 0
# SECRET_KEYS: word for word the same as scripts/scan-private.py (tests/install_test.py checks). Thread text can hold a pasted key,
# and everything this script prints goes into the bot's chat, so every text field is redacted on its way out.
SECRET_KEYS = r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}|(?:sk|rk)_[a-z]+_[A-Za-z0-9_]{16,}|whsec_[A-Za-z0-9+/=_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abposr]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}|npm_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----|https://hooks\.slack\.com/services/[A-Za-z0-9/]+|https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+"
PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")
KEY_ASSIGN = r'(?i:(?<![A-Za-z0-9])(?:[A-Za-z0-9]+[_-])*(?:(?:api|secret|access|private|client)[_-]?(?:key|secret)s?|tokens?|secrets?|passwds?|passwords?)["\']?\s*[:=]\s*(?:(?:"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|\\.|[^\s"\',}\\])+))'
RED = re.compile(r"(?<![A-Za-z0-9])(?:" + SECRET_KEYS + r")|eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_.-]+|" + KEY_ASSIGN + r"|(?i:\bbearer)\s+(?=[A-Za-z0-9._~+/=-]*\d)[A-Za-z0-9._~+/=-]{16,}|(?i:(?<=authorization: basic )|(?<=authorization:basic ))[A-Za-z0-9+/=]{4,}|(?<=://)[^/\s@?#]+(?=@)")
def redact(s): return RED.sub("[redacted]", PEM.sub("[redacted]", s))
_print = print
def print(*a, **k): _print(*[redact(x) if isinstance(x, str) else x for x in a], **k)  # titles, git remotes and commit subjects too
def flat(s, n): s = " ".join(redact(s or "").replace(os.path.expanduser("~"), "~").split()); return s if len(s) <= n else s[:n] + "…"
def env_int(name, default):  # whole-number settings; anything else stops with BAD_SETTING instead of a traceback
    v = os.environ.get(name, "").strip() or str(default)
    if not v.isdigit() or int(v) < 1: print(f"BAD_SETTING: {name} must be a whole number of 1 or more (got {v!r})"); sys.exit(1)
    return int(v)
def since(days): return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S")
LIVE = ("queued", "preparing", "starting", "running")
TH = "orchestration_v2_projection_threads"; RU = "orchestration_v2_projection_runs"
RQ = "orchestration_v2_projection_runtime_requests"; MS = "orchestration_v2_projection_messages"
# a queued run whose queue was stopped on purpose is not running: it waits for someone to resume or cancel it
RUNST = "case when r.status='queued' and json_extract(r.payload_json,'$.queueHeld') then 'queue held' else r.status end"
SPAWNED = ("mcp", "provider")  # threads created by agents, not by the user
def _started():  # threads T3 Tots started by any route (started-here.json next to this script); shown like the user's own
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "started-here.json"), encoding="utf-8") as f:
            m = json.load(f)
        return set(m) if isinstance(m, dict) else set()
    except Exception: return set()
STARTED = _started()
def spawned(src, tid): return src in SPAWNED and tid not in STARTED
# last real activity: newest message or run. updated_at also moves when a thread is settled, renamed or snoozed
ACT = f"""max(coalesce(t.created_at,''), coalesce((select max(m.created_at) from {MS} m where m.thread_id=t.thread_id),''),
 coalesce((select max(coalesce(r.completed_at, r.requested_at)) from {RU} r where r.thread_id=t.thread_id),''))"""
SETTLED = "(json_extract(t.payload_json,'$.settledOverride')='settled' or (json_extract(t.payload_json,'$.settledAt') is not null and coalesce(json_extract(t.payload_json,'$.settledOverride'),'')<>'unsettled'))"
def asks_q(text):
    tail = [l.strip(" *_>`)") for l in (text or "").splitlines() if l.strip()][-2:]
    return any(l.endswith("?") for l in tail)
CLOSERS = ("when you say so", "your call", "your go-ahead", "need your", "ready when you", "decisions for you", "up to you")
def asks_you(text):  # a question at the end, or hand-back phrases anywhere in the last reply
    body = " ".join((text or "").split()).lower()
    return asks_q(text) or any(c in body for c in CLOSERS)
CMD = sys.argv[1] if len(sys.argv) > 1 else "overview"
if CMD not in ("overview", "waiting", "thread", "projects", "health", "usage"):
    print("usage: python3 t3q.py overview|waiting|thread|projects|health|usage   (Windows: py -3 or python)"); sys.exit(0 if CMD in ("help", "-h", "--help") else 2)
if CMD != "usage":
    if not os.path.exists(P): print("NO_T3_DATA at", tilde(D), "- T3 Code has not run on this computer yet (or T3CODE_HOME points elsewhere)."); sys.exit(0)
    db = sqlite3.connect("file:" + P.replace("\\", "/") + "?mode=ro", uri=True)
q = lambda s, a=(): db.execute(s, a).fetchall()
# Older T3 builds kept approvals in their own table; newer ones keep them in runtime_requests (already counted)
APPROVALS = "0"
ASKS_USER = "x.status='pending' and x.kind not in ('dynamic_tool_call','auth_refresh')"
ANSWERABLE = ASKS_USER + " and coalesce(json_extract(x.payload_json,'$.responseCapability.type'),'')<>'not_resumable'"
def legacy_approvals():
    global APPROVALS
    if CMD != "usage" and q("select 1 from sqlite_master where type='table' and name='projection_pending_approvals'"):
        APPROVALS = "(select count(*) from projection_pending_approvals a where a.thread_id=t.thread_id and a.status='pending')"

def overview():
    DAYS = env_int("T3_DAYS", 7); ALL = os.environ.get("T3_ALL") == "1"
    rows = q(f"""select * from (select t.thread_id, coalesce(p.title,'(no project)'), t.title, {ACT} act,
     coalesce(json_extract(t.payload_json,'$.creationSource'),'?'),
     (select {RUNST} from {RU} r where r.thread_id=t.thread_id order by ordinal desc limit 1),
     (select count(*) from {RQ} x where x.thread_id=t.thread_id and {ASKS_USER}),
     (select count(*) from {RQ} x where x.thread_id=t.thread_id and {ANSWERABLE}),
     (select role||char(31)||coalesce(json_extract(payload_json,'$.text'),'') from {MS} m where m.thread_id=t.thread_id order by created_at desc limit 1),
     {SETTLED}
     from {TH} t left join projection_projects p on p.project_id=t.project_id
     where t.archived_at is null and t.deleted_at is null) where act >= ? order by act desc""", (since(DAYS),))
    mine = [r for r in rows if ALL or not spawned(r[4], r[0])]
    print(f"T3 threads active in last {DAYS} days: {len(mine)} shown, {len(rows)-len(mine)} agent-spawned hidden (T3_ALL=1 shows them)")
    for tid, proj, title, upd, src, run, pend, blocks, last, settled in mine:
        role, _, text = (last or "\x1f").partition("\x1f")
        st = "needs you" if blocks else "running" if run in LIVE else "needs you" if pend or run in ("waiting", "queue held") else "settled" if settled \
            else "needs you" if role == "assistant" and asks_you(text) else (run or "idle")
        print(f"- [{proj}] {title} | {st} | {loc(upd)} | {role or '-'}: {flat(text,140)}")
    hidden = {}
    for r in rows:
        if r not in mine: hidden[r[1]] = hidden.get(r[1], 0) + 1
    if hidden: print("agent-spawned by project:", ", ".join(f"{k} {v}" for k, v in hidden.items()))

def waiting():
    DAYS = env_int("T3_DAYS", 14)
    rows = q(f"""select * from (select t.thread_id, coalesce(p.title,'(no project)'), t.title, {ACT} act,
     (select {RUNST} from {RU} r where r.thread_id=t.thread_id order by ordinal desc limit 1),
     (select group_concat(kind||'@'||created_at) from {RQ} x where x.thread_id=t.thread_id and {ASKS_USER}),
     (select count(*) from {RQ} x where x.thread_id=t.thread_id and {ANSWERABLE}),
     {APPROVALS},
     coalesce(json_extract(t.payload_json,'$.creationSource'),'?'),
     (select role||char(31)||coalesce(json_extract(payload_json,'$.text'),'') from {MS} m where m.thread_id=t.thread_id order by created_at desc limit 1),
     {SETTLED}
     from {TH} t left join projection_projects p on p.project_id=t.project_id
     where t.archived_at is null and t.deleted_at is null) where act >= ? order by act desc""", (since(DAYS),))
    n = 0
    ALL = os.environ.get("T3_ALL") == "1"
    for tid, proj, title, upd, run, pend, blocks, appr, src, last, settled in rows:
        if spawned(src, tid) and not ALL and not (pend or appr): continue
        role, _, text = (last or "\x1f").partition("\x1f")
        asks = role == "assistant" and asks_you(text) and not settled  # settling a thread means its hand-back was dealt with
        if run in LIVE and not (blocks or appr): continue
        if run not in LIVE and not (pend or appr or run in ("waiting", "queue held") or asks): continue
        n += 1
        why = []
        if pend:
            for k in pend.split(","):
                kind, _, at = k.partition("@"); why.append(f"pending {kind} since {loc(at)}" + (" (stale >24h)" if ago_h(at) > 24 else ""))
        if appr: why.append(f"{appr} pending approval(s)")
        if run == "queue held": why.append(f"queue held: a message waits to start (resume: t3ctl queue --thread '{tid}' --resume, or cancel it)")
        if asks and not why: why.append("last reply asks you a question or hands a decision back")
        print(f"\n## [{proj}] {title}\nid {tid} | last activity {loc(upd)}{' | settled' if settled else ''} | " + "; ".join(why))
        msg = " ".join(redact(text or "").replace(HOME, "~").split())
        if msg: print("last assistant message:" if role == "assistant" else "no reply yet; the user's last message:", msg if len(msg) <= 900 else msg[:400] + " … " + msg[-500:])
    print(f"\n{n} thread(s) waiting on you (last {DAYS} days)" if n else f"Nothing waiting on you (last {DAYS} days)")

def thread():  # fuzzy match a user thread; prints state, git context, goal, last N messages
    import subprocess, re
    Q = " ".join(os.environ.get("T3_Q", "").lower().split()); ALL = os.environ.get("T3_ALL") == "1"
    th = q(f"select t.thread_id, t.title, coalesce(p.title,'(no project)'), p.workspace_root, t.payload_json, t.created_at, {ACT}, coalesce(json_extract(t.payload_json,'$.creationSource'),''), {SETTLED} from {TH} t left join projection_projects p on p.project_id=t.project_id where t.deleted_at is null order by 7 desc")
    byid = [r for r in th if Q and (r[0].lower() == Q or (len(Q) >= 8 and r[0].lower().startswith(Q)))]
    if not ALL: th = [r for r in th if not spawned(r[7], r[0])]  # agent-spawned threads only with T3_ALL=1 (or by id), unless T3 Tots started them
    if byid: th = byid
    if not th: print("no threads"); return
    al = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    words = Q.split()
    def score(r):  # 0..1: query words in the title, whole phrase, similarity, project named in the query, recent activity
        if byid: return 1.0
        t = r[1].lower(); proj = al(r[2])
        cov = sum(w in t for w in words) / len(words)
        named = bool(proj) and (al(Q) == proj or any(al(w) == proj for w in words))
        recent = max(0.0, 1 - ago_h(r[6]) / 720)
        return 0.5 * cov + 0.2 * (Q in t) + 0.15 * difflib.SequenceMatcher(None, Q, t).ratio() + 0.1 * named + 0.05 * recent
    ranked = sorted(th, key=score, reverse=True) if Q else th
    line = lambda r: f"{r[1]} [{r[2]}] {score(r):.2f} | last activity {loc(r[6])} | id {r[0]}"
    if Q:
        print("matches:", " | ".join(f"{r[1]} [{r[2]}] {score(r):.2f}" for r in ranked[:4]))
        best = score(ranked[0]); second = score(ranked[1]) if len(ranked) > 1 else 0
        if best < 0.6:
            print(f'\nNO_GOOD_MATCH: no thread title matches "{Q}" well (best {best:.2f}). Closest:'); [print("-", line(r)) for r in ranked[:5]]; sys.exit(1)
        if best - second < 0.1:
            close = [r for r in ranked[:8] if best - score(r) < 0.1]
            print(f'\nAMBIGUOUS: {len(close)} threads match "{Q}" about equally. Ask which one, or rerun with a fuller name or the id:'); [print("-", line(r)) for r in close]; sys.exit(1)
    tid, title, proj, root, pj, c, u, _, settled = ranked[0]; pj = json.loads(pj or "{}")
    runs = q(f"select status, count(*) from {RU} where thread_id=? group by 1", (tid,))
    last_run = q(f"select {RUNST} from {RU} r where thread_id=? order by ordinal desc limit 1", (tid,))
    pend = q(f"select count(*) from {RQ} where thread_id=? and status='pending'", (tid,))[0][0]
    print(f"\nTHREAD {title} [{proj}] id {tid}{' (settled)' if settled else ''}\ncreated {loc(c)} | last activity {loc(u)} | last run {last_run[0][0] if last_run else '-'} | runs {dict(runs)} | pending requests {pend}")
    wt = pj.get("worktreePath") or root
    def git(*a):
        try: return subprocess.run(["git", "-C", wt, *a], capture_output=True, text=True, timeout=15).stdout.strip()
        except Exception: return ""
    if wt and os.path.isdir(wt):
        st = git("status", "--porcelain")
        print(f"workdir {flat(wt, 200)}\nbranch {pj.get('branch') or git('rev-parse','--abbrev-ref','HEAD')} | remote {git('remote','get-url','origin') or 'none'} | head {git('log','-1','--format=%h %s')} | uncommitted files {len(st.splitlines()) if st else 0}")
        for n in ("AGENTS.md", "CLAUDE.md"):
            f = os.path.join(wt, n); print(f"{n}: {'exists, ' + str(os.path.getsize(f)) + ' bytes' if os.path.exists(f) else 'missing'}")
    first = q(f"select coalesce(json_extract(payload_json,'$.text'),'') from {MS} where thread_id=? and role='user' order by created_at limit 1", (tid,))
    print("\nGOAL (first user message):", flat(first[0][0] if first else "", 1500))
    for role, at, text in reversed(q(f"select role, created_at, coalesce(json_extract(payload_json,'$.text'),'') from {MS} where thread_id=? order by created_at desc limit ?", (tid, env_int("T3_LAST", 8)))):
        print(f"\n[{role} {loc(at)}] {flat(text, 900)}")

def projects():  # T3 projects with folder, thread count and last activity; also guesses the common projects folder
    rows = q(f"""select p.title, p.workspace_root, count(t.thread_id), nullif(max({ACT}),'') from projection_projects p
     left join {TH} t on t.project_id=p.project_id and t.deleted_at is null where p.deleted_at is null group by p.project_id order by 4 desc""")
    print(f"{len(rows)} T3 project(s)")
    for title, root, n, last in rows: print(f"- {title} | {tilde(root or '-')} | {n} thread(s) | last {loc(last) if last else '-'}")
    parents = {}
    for _, root, _, _ in rows:
        if root: par = os.path.dirname(os.path.normpath(root)); parents[par] = parents.get(par, 0) + 1
    if parents:
        top = max(parents.items(), key=lambda x: x[1])
        if top[1] >= 2 or len(rows) == 1: print("projects folder guess:", tilde(top[0]))

# SENSITIVE_NAME: word for word the same as tools/t3ctl (tests/install_test.py checks). One path part, case-insensitive, after
# acronyms then camelCase are split ("HTTPAuth" -> "HTTP_Auth", "googleAuth" -> "google_Auth"): token, secret, credential, password, keys, .env, .ssh, .gnupg, "auth" as its own word
SENSITIVE_NAME = r"token|secret|credential|passw|keychain|private[-_.]?key|id_(?:rsa|dsa|ecdsa|ed25519)|\.env(?:rc)?(?![a-z])|\.pem$|\.p12$|\.pfx$|\.key$|^\.(?:ssh|gnupg|aws|netrc|npmrc|pypirc)$|(?:^|[^a-z0-9])o?auth(?!or(?!i[sz]))"
_SENSITIVE = re.compile(SENSITIVE_NAME, re.I)
def secret_name(n):  # Secrets, auth.json, HTTPAuth, MyToken, .env, id_rsa: never opened, not even sized (author.md is fine)
    n = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", n); n = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", n)
    return bool(_SENSITIVE.search(n))

def health():
    import socket, subprocess, shutil, platform
    OS = platform.system()
    def sh(cmd):  # argument lists only, never a shell string
        try: return subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout
        except Exception: return ""
    rt = {}
    try: rt = json.load(open(os.path.join(D, "server-runtime.json"), encoding="utf-8"))
    except Exception: pass
    host, port, pid = rt.get("host"), rt.get("port"), rt.get("pid")   # only these keys are read
    def whole(v, hi):  # the runtime file is untrusted input: accept only a plain integer in range
        return v if type(v) is int and 0 < v <= hi else int(v) if isinstance(v, str) and v.isdigit() and 0 < int(v) <= hi else None
    port, pid = whole(port, 65535), whole(pid, 2**31 - 1)
    if not isinstance(host, str) or len(host) > 64: host = None
    alive = False
    if pid:
        alive = str(pid) in sh(["tasklist", "/FI", f"PID eq {pid}", "/NH"]) if OS == "Windows" else bool(sh(["ps", "-p", str(pid), "-o", "pid="]).strip())
    listen = False
    if port:
        try: socket.create_connection(("127.0.0.1", int(port)), 1).close(); listen = True
        except Exception: pass
    binds = set()
    if port:
        if OS == "Windows": out = sh(["netstat", "-ano", "-p", "TCP"])
        else: out = next((o for o in (sh([c, *a]) for c, *a in (["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], ["ss", "-ltn"], ["netstat", "-an"]) if shutil.which(c)) if o.strip()), "")
        for line in out.splitlines():
            if f":{port}" in line and "LISTEN" in line.upper():
                for tok in line.split():
                    if tok.endswith(f":{port}") or tok.endswith(f".{port}"): binds.add(tok)
    state = "running" if listen else "process alive but port not reachable" if alive else "not running"
    print(f"T3 server: {state} (pid {pid}) | port {port} reachable: {listen} | runtime file host {host}")
    print("listening on:", ", ".join(sorted(binds)) or "none found")
    if not listen and not binds and host in ("0.0.0.0", "::"):
        print("note: T3's last run was bound to all interfaces (runtime file). If it starts that way again, anyone on the same network can reach it.")
    elif any(b.startswith(("0.0.0.0", "*", "[::]", "::")) for b in binds) or host in ("0.0.0.0", "::"):
        print("WARNING: T3 is bound to all interfaces, so anyone on the same network can reach it. Bind to 127.0.0.1 unless you need remote access.")
    for tid, title, st, at, upd in q(f"select r.thread_id, t.title, {RUNST}, r.requested_at, t.updated_at from {RU} r join {TH} t using(thread_id) where r.status in ('queued','preparing','starting','running','waiting') order by r.requested_at"):
        h = ago_h(at); quiet = ago_h(upd)
        if st == "queue held": print(f"queue held: {title} | a message has waited {h:.1f}h for someone to resume or cancel it"); continue  # stuck = live over 1h AND no thread activity for 30+ min
        print(f"{'STUCK? ' if h > 1 and quiet > 0.5 else ''}live run: {title} | {st} for {h:.1f}h, last activity {quiet*60:.0f} min ago")
    for title, kind, at in q(f"select t.title, x.kind, x.created_at from {RQ} x join {TH} t using(thread_id) where {ASKS_USER}"):
        print(f"pending {kind}: {title} since {loc(at)}" + (" (stale >24h)" if ago_h(at) > 24 else ""))
    tot = 0
    for root, dirs, files in os.walk(D):
        dirs[:] = [d for d in dirs if not secret_name(d)]
        for f in files:
            if secret_name(f): continue
            try: tot += os.path.getsize(os.path.join(root, f))
            except OSError: pass
    print(f"T3 data folder: {tot/1e9:.2f} GB (secret and token files skipped)")
    du = shutil.disk_usage(os.path.expanduser("~")); print(f"disk: {du.free/1e9:.0f} GB free of {du.total/1e9:.0f} GB ({du.used/du.total*100:.0f}% used{'; on macOS trust Settings/diskutil for total used' if OS == 'Darwin' else ''})")
    if OS == "Darwin":
        mem = int(sh(["sysctl", "-n", "hw.memsize"]).strip() or 0); vm = sh(["vm_stat"]); pg = 16384 if "16384" in (vm.splitlines() or [""])[0] else 4096
        g = lambda k: int(next((l.split(":")[1].strip(" .") for l in vm.splitlines() if l.startswith(k)), "0") or 0)
        avail = (g("Pages free") + g("Pages inactive") + g("Pages speculative") + g("Pages purgeable")) * pg
        print(f"memory: ~{avail/1e9:.1f} GB available of {mem/1e9:.0f} GB | pressure: {(sh(['memory_pressure']).strip().splitlines() or [''])[-1]}")
        print("load avg:", os.getloadavg(), "cores", os.cpu_count())
    elif OS == "Windows":
        import ctypes
        class M(ctypes.Structure): _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("tot", "av", "tp", "ap", "tv", "avv", "ext")]
        m = M(); m.l = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        print(f"memory: {m.av/1e9:.1f} GB available of {m.tot/1e9:.0f} GB ({m.load}% used)")
        print("cpu load %:", sh(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average"]).strip(), "| cores", os.cpu_count())
    else:
        mi = dict(l.split(":", 1) for l in open("/proc/meminfo")); kb = lambda k: int(mi[k].split()[0]) * 1024
        print(f"memory: {kb('MemAvailable')/1e9:.1f} GB available of {kb('MemTotal')/1e9:.0f} GB"); print("load avg:", os.getloadavg(), "cores", os.cpu_count())

def is_num(v): return isinstance(v, (int, float)) and not isinstance(v, bool)

def token_rates(entry, suffix="", std=None):
    if not isinstance(entry, dict): return None
    inp, out = entry.get(f"input_cost_per_token{suffix}"), entry.get(f"output_cost_per_token{suffix}")
    if not is_num(inp) or not is_num(out): return None
    def cache(name, field):
        v = entry.get(f"{name}{suffix}")
        if is_num(v): return v
        return std[field] / std["in"] * inp if std and std["in"] > 0 else inp
    return {"in": inp, "out": out, "cr": cache("cache_read_input_token_cost", "cr"), "cw": cache("cache_creation_input_token_cost", "cw")}

def speed_rates(entry, speed):
    if not entry: return None
    std = token_rates(entry)
    if std is None: return None
    if speed == 1:
        pse = entry.get("provider_specific_entry"); mult = pse.get("fast") if isinstance(pse, dict) else None
        if is_num(mult) and mult > 0: return {k: v * mult for k, v in std.items()}
        return token_rates(entry, "_priority", std) or std
    if speed == 2: return token_rates(entry, "_ultrafast", std) or std
    return std

def usage():
    import glob, collections
    DAYS = env_int("T3_DAYS", 7)
    caches = sorted(glob.glob(os.path.join(D, "usage-scan-cache*.json")), key=lambda p: int("".join(c for c in os.path.basename(p) if c.isdigit()) or 0))  # v5 > v4 > unversioned
    if not caches: print("NO_USAGE_CACHE in", tilde(D), "- open T3's Usage view once so it builds the cache."); sys.exit(0)
    src = caches[-1]; u = json.load(open(src, encoding="utf-8"))
    try: rates = json.load(open(os.path.join(D, "usage-model-rates.json"), encoding="utf-8")).get("document", {})
    except Exception: rates = {}
    print("cache updated", loc(dt.datetime.fromtimestamp(os.path.getmtime(src), dt.timezone.utc).isoformat()), "| files:", os.path.basename(src), "+", "usage-model-rates.json" if rates else "(no rates file - costs unavailable)")
    models = u.get("models", []); cut = (dt.datetime.now() - dt.timedelta(days=DAYS)).timestamp() * 1000
    if os.environ.get("T3_WEEK") == "1":  # calendar week, Monday 00:00 local
        n = dt.datetime.now(); cut = (n - dt.timedelta(days=n.weekday())).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000; DAYS = "this week,"
    def rate(m, prov):
        for k in (m, f"{prov}/{m}", m.split("@")[0], "-".join(m.split("-")[:-1])):
            if k in rates and token_rates(rates[k]): return rates[k]
    seen = set(); agg = {k: collections.defaultdict(lambda: [0, 0, 0, 0, 0.0]) for k in ("model", "provider", "day")}; unpriced = collections.Counter()
    for path, f in u.get("files", {}).items():
        prov = f.get("p", "?")
        for r in (f.get("r") or []) + (f.get("t") or []):
            ts, mi, _, inp, cr, cw, out = r[:7]; key = r[8] if len(r) > 8 else None
            if ts < cut: continue
            if key:
                if key in seen: continue
                seen.add(key)
            m = models[mi] if isinstance(mi, int) and mi < len(models) else str(mi)
            if m == "<synthetic>": continue
            rep = r[9] if len(r) > 9 else None; spd = r[10] if len(r) > 10 else 0
            pmi = r[11] if len(r) > 11 else None
            priced_as = models[pmi] if isinstance(pmi, int) and 0 <= pmi < len(models) else m
            rt = speed_rates(rate(priced_as, prov) or rate(m, prov), spd); cost = 0.0
            if is_num(rep): cost = rep
            elif rt: cost = inp * rt["in"] + cr * rt["cr"] + cw * rt["cw"] + out * rt["out"]
            else: unpriced[m] += inp + cr + cw + out
            day = dt.datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d %a")
            for k, v in (("model", m), ("provider", prov), ("day", day)):
                a = agg[k][v]; a[0] += inp; a[1] += cr; a[2] += cw; a[3] += out; a[4] += cost
    T = lambda n: f"{n/1e6:.1f}M"
    tot = [sum(a[i] for a in agg["provider"].values()) for i in range(5)]
    print(f"{DAYS if isinstance(DAYS, str) else f'last {DAYS} days,'} all figures ESTIMATES: {T(sum(tot[:4]))} tokens (input {T(tot[0])}, cache read {T(tot[1])}, cache write {T(tot[2])}, output {T(tot[3])}) ≈ ${tot[4]:,.2f}")
    for k in ("provider", "model", "day"):
        items = sorted(agg[k].items(), key=(lambda x: x[0]) if k == "day" else (lambda x: -x[1][4]))
        print(f"\nby {k}:"); [print(f"  {n}: {T(sum(a[:4]))} tok ≈ ${a[4]:,.2f}") for n, a in items[:15]]
    if unpriced: print("\nunpriced models (tokens, no rate found):", ", ".join(f"{m} {T(n)}" for m, n in unpriced.most_common(8)))
    print("\nnote: API-list-price estimate; subscriptions (Max/Pro/Plus) do not bill per token. T3's Usage view has the exact figures, including custom prices.")

CMDS = {"overview": overview, "waiting": waiting, "thread": thread, "projects": projects, "health": health, "usage": usage}
try: legacy_approvals(); CMDS[CMD]()
except sqlite3.OperationalError as e:
    msg = str(e)
    if "locked" in msg or "busy" in msg: print("T3_DB_BUSY: T3's database is busy; try again in a few seconds.")
    else: print("T3_SCHEMA_CHANGED:", msg, "- this T3 Code version stores data differently; update the T3 Tots tools or report it.")
    sys.exit(1)
except KeyboardInterrupt: pass
