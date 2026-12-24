#!/usr/bin/env python3
"""T3 Tots read-only query tool. Usage: python3 t3q.py <overview|waiting|thread|projects|health|usage>
Settings via env: T3_DAYS, T3_ALL=1, T3_Q (thread name or id), T3_LAST, T3_WEEK=1.
Data folder: T3CODE_HOME (T3 Code's own setting, default ~/.t3) + /userdata; T3_HOME may point at either folder.
Needs Python 3.8+. Opens statev2.sqlite read-only; never reads secrets/token/auth files."""
import sqlite3, os, re, json, sys, pathlib, datetime as dt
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
def _make_home_re(home, ignore_case=os.name == "nt"):
    trimmed = (home or "").rstrip("\\/")
    if len(trimmed) <= 1: return None
    parts = re.split(r"[\\/]+", trimmed)
    pat = r"[\\/]".join(re.escape(part) for part in parts) + r"(?![A-Za-z0-9_-])"
    return re.compile(pat, re.I if ignore_case else 0)
_HOME_RE = _make_home_re(HOME)
def tilde(p): return _HOME_RE.sub("~", p, count=1) if _HOME_RE and p else p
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
_KEY_NAME = r"(?:[A-Za-z0-9]{1,24}[_-]){0,4}(?:(?:api|secret|access|private|client)[_-]?(?:key|secret)s?|secrets?|passwds?|passwords?)|[a-z][A-Za-z0-9]{0,24}(?:ApiKey|SecretKey|AccessKey|PrivateKey|ClientSecret|AccessToken|RefreshToken|AuthToken|Password|Passwd|Secret|Token)"
_TOK_NAME = r"(?:[A-Za-z0-9]{1,24}[_-]){0,4}tokens?"
_QUOTED = r'''"(?:[^"\\\r\n]|\\[^\r\n])*["\\]?|'(?:[^'\\\r\n]|\\[^\r\n])*['\\]?'''
_VAL = r"(?:" + _QUOTED + r"|\S{4,})"
_TOK_VAL = r"(?:" + _QUOTED + r"|(?!\d+(?:[.,_]\d+)*(?=[,.;}\])]*(?:\s|$|,\"[^\"\r\n]*\":)))\S{4,})"
_QUOTE = "\"'"
_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|$)", re.I)
RED = re.compile(r"(?<![A-Za-z0-9])(?:" + SECRET_KEYS + r")|(?:(?<![A-Za-z0-9_-])(?:[A-Za-z0-9]{1,16}[_-])?|(?<=%[0-9a-f]{2}))eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_.-]+|(?<![A-Za-z0-9_])(?:" + _KEY_NAME + r")[" + _QUOTE + r"]?\s*[:=]\s*" + _VAL + r"|(?<![A-Za-z0-9_])(?:" + _TOK_NAME + r")[" + _QUOTE + r"]?\s*[:=]\s*" + _TOK_VAL + r"|[" + _QUOTE + r"]?\bauthorization[" + _QUOTE + r"]?\s*[:=]\s*(?:" + _QUOTED + r"|[^\r\n,}]+)|(?<=://)[^/\s@?#]+(?=@)|\bbearer\s+[A-Za-z0-9._~+/=-]{16,}", re.I)
def redact(text):
    return RED.sub("[redacted]", _PEM.sub("[redacted]", text))
_print = print
def print(*a, **k): _print(*[redact(x) if isinstance(x, str) else x for x in a], **k)  # titles, git remotes and commit subjects too
def clean_line(s):
    t = redact(s or "")
    hre = globals().get("_HOME_RE")
    t = hre.sub("~", t) if hre else t.replace(os.path.expanduser("~"), "~")
    return " ".join(t.split())
def up_to_a_space(s, n):
    space = re.compile(r"\s").search(s, n)
    return s[:space.start()] if space else s
def flat(s, n):
    s = s or ""; head = clean_line(up_to_a_space(s, 2048)) if len(s) > 2048 else ""
    s = head if len(head) > n + 512 else clean_line(s)
    return s if len(s) <= n else s[:n] + "…"
def message_preview(msg):
    text = clean_line(msg)
    return text if len(text) <= 900 else text[:400] + " … " + text[-500:]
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
GROUPED_ACT = "max(coalesce(t.created_at,''), coalesce(ma.mx,''), coalesce(ra.mx,''))"
ACT_JOIN = f"left join (select thread_id, max(created_at) mx from {MS} group by thread_id) ma on ma.thread_id=t.thread_id left join (select thread_id, max(coalesce(completed_at,requested_at)) mx from {RU} group by thread_id) ra on ra.thread_id=t.thread_id"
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
    db = sqlite3.connect(pathlib.Path(P).resolve().as_uri() + "?mode=ro", uri=True)
q = lambda s, a=(): db.execute(s, a).fetchall()
ASKS_USER = "x.status='pending' and x.kind not in ('dynamic_tool_call','auth_refresh')"
ANSWERABLE = ASKS_USER + " and coalesce(json_extract(x.payload_json,'$.responseCapability.type'),'')<>'not_resumable'"

UPDATED_LAG_DAYS = 2
NEWEST_MESSAGE = f"(select max(m.created_at) from {MS} m where m.thread_id=t.thread_id)"
def touched_since(days, indexed):
    return f"""(t.rowid in (select rowid from {TH} where updated_at >= '{since(days + UPDATED_LAG_DAYS)}')
     or t.thread_id in (select t.thread_id from {TH} t where {NEWEST_MESSAGE} >= '{since(days)}'))""" if indexed else f"t.thread_id in (select thread_id from {MS} where created_at >= '{since(days)}' union select thread_id from {TH} where updated_at >= '{since(days + UPDATED_LAG_DAYS)}')"
def newest_messages(tids): return dict(q(f"select t.value, (select max(m.created_at) from {MS} m where m.thread_id=t.value) from json_each(?) t", (json.dumps(tids),)))
def latest_possible_activity(updated_at, newest_message):
    try: updated_by = (dt.datetime.fromisoformat(updated_at.replace("Z", "+00:00")) + dt.timedelta(days=UPDATED_LAG_DAYS)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    except (AttributeError, ValueError): return "9999-12-31T00:00:00.000Z"
    return max(updated_by, newest_message or "")
SHOWN_BY_DEFAULT = f"""(coalesce(json_extract(t.payload_json,'$.creationSource'),'') not in ('mcp','provider')
 or t.thread_id in (select value from json_each(?)) or t.thread_id in (select x.thread_id from {RQ} x where {ASKS_USER}))"""

def _chunks(seq, n=400):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]

def thread_indexes():
    if sqlite3.sqlite_version_info < (3, 25, 0): return True
    for table in (MS, RU, RQ):
        if not q("""select 1 from pragma_index_list(?) i join pragma_index_info(i.name) k
                    where i.partial=0 and k.seqno=0 and k.name='thread_id' limit 1""", (table,)):
            return False
    return True

def _thread_details_grouped(tids, with_pend_list=False):
    out = {}
    for part in _chunks(tids):
        ph = ",".join("?" * len(part))
        settled = dict(q(f"select t.thread_id, {SETTLED} from {TH} t where t.thread_id in ({ph})", part))
        runs = dict(q(f"select r.thread_id, {RUNST} from (select thread_id, status, payload_json, row_number() over (partition by thread_id order by ordinal desc) rn from {RU} where thread_id in ({ph})) r where r.rn=1", part))
        if with_pend_list:
            pend = dict(q(f"select thread_id, group_concat(kind||'@'||created_at) from {RQ} x where x.thread_id in ({ph}) and {ASKS_USER} group by thread_id", part))
        else:
            pend = dict(q(f"select thread_id, count(*) from {RQ} x where x.thread_id in ({ph}) and {ASKS_USER} group by thread_id", part))
        ans = dict(q(f"select thread_id, count(*) from {RQ} x where x.thread_id in ({ph}) and {ANSWERABLE} group by thread_id", part))
        last = dict(q(f"select thread_id, role||char(31)||coalesce(json_extract(payload_json,'$.text'),'') from (select thread_id, role, payload_json, row_number() over (partition by thread_id order by created_at desc) rn from {MS} where thread_id in ({ph})) where rn=1", part))
        for tid in part:
            if tid in settled: out[tid] = (runs.get(tid), pend.get(tid) if with_pend_list else pend.get(tid, 0), ans.get(tid, 0), last.get(tid), settled[tid])
    return out

def _thread_details(tids, indexed, with_pend_list=False):
    out = {}
    if not tids: return out
    if not indexed: return _thread_details_grouped(tids, with_pend_list)
    pend_expr = f"(select group_concat(kind||'@'||created_at) from {RQ} x where x.thread_id=t.thread_id and {ASKS_USER})" if with_pend_list else f"(select count(*) from {RQ} x where x.thread_id=t.thread_id and {ASKS_USER})"
    for part in _chunks(tids):
        ph = ",".join("?" * len(part))
        for row in q(f"""select t.thread_id,
         (select {RUNST} from {RU} r where r.thread_id=t.thread_id order by ordinal desc limit 1),
         {pend_expr},
         (select count(*) from {RQ} x where x.thread_id=t.thread_id and {ANSWERABLE}),
         (select role||char(31)||coalesce(json_extract(payload_json,'$.text'),'') from {MS} m where m.thread_id=t.thread_id order by created_at desc limit 1),
         {SETTLED}
         from {TH} t where t.thread_id in ({ph})""", part):
            out[row[0]] = row[1:]
    return out

_MAT = "materialized " if sqlite3.sqlite_version_info >= (3, 35, 0) else ""
def overview():
    DAYS = env_int("T3_DAYS", 7); ALL = os.environ.get("T3_ALL") == "1"
    indexed = thread_indexes()
    activity, joins = (ACT, "") if indexed else (GROUPED_ACT, ACT_JOIN)
    rows = q(f"""with active as {_MAT}(
     select t.thread_id, t.project_id, t.title, coalesce(json_extract(t.payload_json,'$.creationSource'),'?') src, {activity} act
     from {TH} t {joins} where {touched_since(DAYS, indexed)} and t.archived_at is null and t.deleted_at is null
    )
    select a.thread_id, coalesce(p.title,'(no project)'), a.title, a.act, a.src
    from active a left join projection_projects p on p.project_id=a.project_id
    where a.act >= ? order by a.act desc""", (since(DAYS),))
    mine = []; hidden = {}
    for r in rows:
        if ALL or not spawned(r[4], r[0]): mine.append(r)
        else: hidden[r[1]] = hidden.get(r[1], 0) + 1
    details = _thread_details([r[0] for r in mine], indexed, with_pend_list=False)
    print(f"T3 threads active in last {DAYS} days: {len(mine)} shown, {len(rows)-len(mine)} agent-spawned hidden (T3_ALL=1 shows them)")
    for tid, proj, title, upd, src in mine:
        det = details.get(tid)
        if det is None: continue
        run, pend, blocks, last, settled = det
        role, _, text = (last or "\x1f").partition("\x1f")
        st = "needs you" if blocks else "running" if run in LIVE else "needs you" if pend or run in ("waiting", "queue held") else "settled" if settled \
            else "needs you" if role == "assistant" and asks_you(text) else (run or "idle")
        print(f"- [{proj}] {title} | {st} | {loc(upd)} | {role or '-'}: {flat(text,140)}")
    if hidden: print("agent-spawned by project:", ", ".join(f"{k} {v}" for k, v in hidden.items()))

def waiting():
    DAYS = env_int("T3_DAYS", 14); ALL = os.environ.get("T3_ALL") == "1"
    indexed = thread_indexes()
    activity, joins = (ACT, "") if indexed else (GROUPED_ACT, ACT_JOIN)
    shown, params = ("1", ()) if ALL else (SHOWN_BY_DEFAULT, (json.dumps(list(STARTED)),))
    rows = q(f"""with active as {_MAT}(
     select t.thread_id, t.project_id, t.title, coalesce(json_extract(t.payload_json,'$.creationSource'),'?') src, {activity} act
     from {TH} t {joins} where {touched_since(DAYS, indexed)} and t.archived_at is null and t.deleted_at is null and {shown}
    )
    select t.thread_id, coalesce(p.title,'(no project)'), t.title, t.act, t.src,
     (select 1 from {RQ} x where x.thread_id=t.thread_id and {ASKS_USER} limit 1)
    from active t left join projection_projects p on p.project_id=t.project_id
    where t.act >= ? order by t.act desc""", (*params, since(DAYS)))
    keep = [r for r in rows if ALL or not spawned(r[4], r[0]) or r[5]]
    details = _thread_details([r[0] for r in keep], indexed, with_pend_list=True)
    n = 0
    for tid, proj, title, upd, src, _ in keep:
        det = details.get(tid)
        if det is None: continue
        run, pend, blocks, last, settled = det
        role, _, text = (last or "\x1f").partition("\x1f")
        asks = role == "assistant" and asks_you(text) and not settled
        if run in LIVE and not blocks: continue
        if run not in LIVE and not (pend or run in ("waiting", "queue held") or asks): continue
        n += 1
        why = []
        if pend:
            for k in pend.split(","):
                kind, _, at = k.partition("@"); why.append(f"pending {kind} since {loc(at)}" + (" (stale >24h)" if ago_h(at) > 24 else ""))
        if run == "queue held": why.append(f"queue held: a message waits to start (resume: t3ctl queue --thread '{tid}' --resume, or cancel it)")
        if asks and not why: why.append("last reply asks you a question or hands a decision back")
        print(f"\n## [{proj}] {title}\nid {tid} | last activity {loc(upd)}{' | settled' if settled else ''} | " + "; ".join(why))
        msg = message_preview(text)
        if msg: print("last assistant message:" if role == "assistant" else "no reply yet; the user's last message:", msg)
    print(f"\n{n} thread(s) waiting on you (last {DAYS} days)" if n else f"Nothing waiting on you (last {DAYS} days)")

def thread():  # fuzzy match a user thread; prints state, git context, goal, last N messages
    import subprocess, difflib
    Q_RAW = " ".join(os.environ.get("T3_Q", "").split())
    Q = Q_RAW.lower(); ALL = os.environ.get("T3_ALL") == "1"
    byid = []; refine = False
    if Q and " " not in Q:
        cols = f"t.thread_id, t.title, coalesce(p.title,'(no project)'), p.workspace_root, json_extract(t.payload_json,'$.worktreePath'), t.created_at, {ACT}, coalesce(json_extract(t.payload_json,'$.creationSource'),''), {SETTLED}, json_extract(t.payload_json,'$.branch')"
        byid = q(f"select {cols} from {TH} t left join projection_projects p on p.project_id=t.project_id where t.deleted_at is null and t.thread_id=? order by 7 desc", (Q_RAW,))
        if not byid:
            if len(Q) >= 8:
                byid = q(f"select {cols} from {TH} t left join projection_projects p on p.project_id=t.project_id where t.deleted_at is null and (lower(t.thread_id)=? or substr(lower(t.thread_id),1,?)=?) order by 7 desc", (Q, len(Q), Q))
            else:
                byid = q(f"select {cols} from {TH} t left join projection_projects p on p.project_id=t.project_id where t.deleted_at is null and lower(t.thread_id)=? order by 7 desc", (Q,))
    if byid:
        th = byid
    else:
        use_sql_started = (not ALL) and len(STARTED) <= 500
        src_filter = "" if ALL else (f" and (coalesce(json_extract(t.payload_json,'$.creationSource'),'') not in ('mcp','provider')" + (f" or t.thread_id in ({','.join('?'*len(STARTED))})" if STARTED else "") + ")") if use_sql_started else ""
        params = tuple(STARTED) if (use_sql_started and STARTED) else ()
        refine = bool(Q) and thread_indexes()
        activity, joins = ("t.updated_at", "") if refine else (ACT, "") if thread_indexes() else (GROUPED_ACT, ACT_JOIN)
        th = q(f"select t.thread_id, t.title, coalesce(p.title,'(no project)'), p.workspace_root, json_extract(t.payload_json,'$.worktreePath'), t.created_at, {activity}, coalesce(json_extract(t.payload_json,'$.creationSource'),''), {SETTLED}, json_extract(t.payload_json,'$.branch') from {TH} t left join projection_projects p on p.project_id=t.project_id {joins} where t.deleted_at is null{src_filter} order by 7 desc", params)
        if not ALL and not use_sql_started: th = [r for r in th if not spawned(r[7], r[0])]
    if not th: print("no threads"); return
    al = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    words = Q.split(); words_al = [al(w) for w in words]; q_al = al(Q)
    def score(r, similarity=None):
        if not Q: return 1.0
        if byid: return 1.0 if r[0].lower() == Q else 0.85
        t = r[1].lower(); proj = al(r[2])
        cov = sum(w in t for w in words) / len(words)
        named = bool(proj) and (q_al == proj or proj in words_al)
        recent = max(0.0, 1 - ago_h(r[6]) / 720)
        if similarity is None: similarity = difflib.SequenceMatcher(None, Q, t).ratio()
        return 0.5 * cov + 0.2 * (Q in t) + 0.15 * similarity + 0.1 * named + 0.05 * recent
    at_activity = lambda r, activity: (*r[:6], activity, *r[7:])
    newest = newest_messages(sorted(r[0] for r in th)) if refine else {}
    best_case = [(score(at_activity(r, latest_possible_activity(r[6], newest.get(r[0]))) if refine else r, similarity=1.0), r) for r in th]
    scored = []
    for best_score, row in sorted(best_case, key=lambda pair: pair[0], reverse=True):
        if len(scored) == 8 and best_score < scored[-1][0]: break
        if refine: row = at_activity(row, q(f"select {ACT} from {TH} t where t.thread_id=?", (row[0],))[0][0])
        scored.append((score(row), row))
        scored.sort(key=lambda pair: (pair[0], pair[1][6]), reverse=True)
        del scored[8:]
    line = lambda sc, r: f"{r[1]} [{r[2]}] {sc:.2f} | last activity {loc(r[6])} | id {r[0]}"
    if Q:
        print("matches:", " | ".join(f"{r[1]} [{r[2]}] {sc:.2f}" for sc, r in scored[:4]))
        best = scored[0][0]; second = scored[1][0] if len(scored) > 1 else 0
        if best < 0.6:
            print(f'\nNO_GOOD_MATCH: no thread title matches "{Q}" well (best {best:.2f}). Closest:'); [print("-", line(sc, r)) for sc, r in scored[:5]]; sys.exit(1)
        if best - second < 0.1:
            close = [(sc, r) for sc, r in scored[:8] if best - sc < 0.1]
            print(f'\nAMBIGUOUS: {len(close)} threads match "{Q}" about equally. Ask which one, or rerun with a fuller name or the id:'); [print("-", line(sc, r)) for sc, r in close]; sys.exit(1)
    tid, title, proj, root, worktree, c, u, _, settled, branch = scored[0][1]
    runs = q(f"select status, count(*) from {RU} where thread_id=? group by 1", (tid,))
    last_run = q(f"select {RUNST} from {RU} r where thread_id=? order by ordinal desc limit 1", (tid,))
    pend = q(f"select count(*) from {RQ} where thread_id=? and status='pending'", (tid,))[0][0]
    print(f"\nTHREAD {title} [{proj}] id {tid}{' (settled)' if settled else ''}\ncreated {loc(c)} | last activity {loc(u)} | last run {last_run[0][0] if last_run else '-'} | runs {dict(runs)} | pending requests {pend}")
    wt = worktree or root
    def git(*a):
        try: return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", wt, *a], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15).stdout.strip()
        except Exception: return ""
    if wt and os.path.isdir(wt):
        st = git("status", "--porcelain")
        print(f"workdir {flat(wt, 200)}\nbranch {branch or git('rev-parse','--abbrev-ref','HEAD')} | remote {git('remote','get-url','origin') or 'none'} | head {git('log','-1','--format=%h %s')} | uncommitted files {len(st.splitlines()) if st else 0}")
        for n in ("AGENTS.md", "CLAUDE.md"):
            f = os.path.join(wt, n); print(f"{n}: {'exists, ' + str(os.path.getsize(f)) + ' bytes' if os.path.exists(f) else 'missing'}")
    first = q(f"select coalesce(json_extract(payload_json,'$.text'),'') from {MS} where thread_id=? and role='user' order by created_at limit 1", (tid,))
    print("\nGOAL (first user message):", flat(first[0][0] if first else "", 1500))
    for role, at, text in reversed(q(f"select role, created_at, coalesce(json_extract(payload_json,'$.text'),'') from {MS} where thread_id=? order by created_at desc limit ?", (tid, env_int("T3_LAST", 8)))):
        print(f"\n[{role} {loc(at)}] {flat(text, 900)}")

def activity_of(rowid): return q(f"select {ACT} from {TH} t where t.rowid=?", (rowid,))[0][0]
def projects_by_activity():
    found = {pid: [title, root, 0, None] for pid, title, root in q("select project_id, title, workspace_root from projection_projects where deleted_at is null")}
    newest = {rowid: at for rowid, at in q(f"select t.rowid, {NEWEST_MESSAGE} from {TH} t")}
    kept = {rowid for rowid, in q(f"select rowid from {TH} where deleted_at is null")}
    for pid, updated_at, rowid in sorted(q(f"select project_id, updated_at, rowid from {TH}"), key=lambda t: t[1] or "", reverse=True):
        row = found.get(pid)
        if row is None or rowid not in kept: continue
        row[2] += 1
        if row[3] is None or latest_possible_activity(updated_at, newest.get(rowid)) >= row[3]: row[3] = max(row[3] or "", activity_of(rowid)) or None
    return sorted(found.values(), key=lambda row: row[3] or "", reverse=True)

def projects():  # T3 projects with folder, thread count and last activity; also guesses the common projects folder
    rows = projects_by_activity() if thread_indexes() else q(f"""select title, workspace_root, n, nullif(mx,'') from (
     select p.title, p.workspace_root, count(t.thread_id) n, max({GROUPED_ACT}) mx from projection_projects p
     left join {TH} t on t.project_id=p.project_id and t.deleted_at is null {ACT_JOIN} where p.deleted_at is null group by p.project_id
    ) order by 4 desc""")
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
_CAMEL_1 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_2 = re.compile(r"([a-z0-9])([A-Z])")
def secret_name(n):
    if not n.islower():
        n = _CAMEL_2.sub(r"\1_\2", _CAMEL_1.sub(r"\1_\2", n))
    return bool(_SENSITIVE.search(n))

def _win_sys_times(ctypes):
    class FT(ctypes.Structure): _fields_ = [("lo", ctypes.c_uint32), ("hi", ctypes.c_uint32)]
    i, k, u = FT(), FT(), FT()
    if not ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u)): return None
    val = lambda f: (f.hi << 32) | f.lo
    return val(i), val(k), val(u)

def _win_pid_alive(pid, ctypes):
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    k32.GetExitCodeProcess.restype = ctypes.c_int
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = ctypes.c_int
    h = k32.OpenProcess(0x1000, 0, int(pid))
    if not h:
        return True if ctypes.get_last_error() == 5 else False
    try:
        code = ctypes.c_uint32()
        return bool(k32.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259
    finally:
        k32.CloseHandle(h)

def _dir_size(root, workers=4):
    import stat as stmod, threading, queue
    try: has_win_attrs = hasattr(os.stat(root), "st_file_attributes")
    except OSError: return 0
    def scan_dir(cur):
        local = 0; subdirs = []
        try:
            with os.scandir(cur) as it:
                for e in it:
                    if secret_name(e.name): continue
                    try:
                        if has_win_attrs:
                            st = e.stat(follow_symlinks=False)
                            if st.st_file_attributes & 0x400: continue
                            if stmod.S_ISDIR(st.st_mode): subdirs.append(e.path)
                            elif stmod.S_ISREG(st.st_mode): local += st.st_size
                        else:
                            if e.is_dir(follow_symlinks=False): subdirs.append(e.path)
                            elif e.is_file(follow_symlinks=False): local += e.stat(follow_symlinks=False).st_size
                    except OSError: pass
        except OSError: pass
        return local, subdirs
    tot, subdirs = scan_dir(root)
    if len(subdirs) == 1:
        local, more = scan_dir(subdirs[0])
        tot += local; subdirs = more
    if not subdirs: return tot
    q_dirs = queue.SimpleQueue()
    for d in subdirs: q_dirs.put(d)
    lock = threading.Lock(); in_flight = [len(subdirs)]; totals = [tot]
    def worker():
        my_tot = 0
        while True:
            cur = q_dirs.get()
            if cur is None: break
            local, more = scan_dir(cur)
            my_tot += local
            with lock:
                for d in more:
                    in_flight[0] += 1
                    q_dirs.put(d)
                in_flight[0] -= 1
                if in_flight[0] == 0:
                    for _ in range(workers): q_dirs.put(None)
        with lock: totals[0] += my_tot
    threads = [threading.Thread(target=worker, daemon=True) for _ in range(workers)]
    for t in threads: t.start()
    for t in threads: t.join()
    return totals[0]

def _bind_host(tok, port):
    for sep in (f":{port}", f".{port}"):
        if tok.endswith(sep): return tok[:-len(sep)]
    return tok

def health():
    import socket, subprocess, shutil, platform, time, threading
    OS = platform.system()
    win_ctypes = None; cpu_t0 = None; cpu_wall0 = 0.0
    if OS == "Windows":
        import ctypes
        win_ctypes = ctypes
        try: cpu_t0 = _win_sys_times(ctypes); cpu_wall0 = time.monotonic()
        except Exception: cpu_t0 = None
    size_box = [None]
    size_t = threading.Thread(target=lambda: size_box.__setitem__(0, _dir_size(D)), daemon=True)
    size_t.start()
    def sh(cmd):  # argument lists only, never a shell string
        try: return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20).stdout
        except Exception: return ""
    rt = {}
    try:
        with open(os.path.join(D, "server-runtime.json"), encoding="utf-8") as f: rt = json.load(f)
    except Exception: pass
    host, port, pid = rt.get("host"), rt.get("port"), rt.get("pid")   # only these keys are read
    def whole(v, hi):  # the runtime file is untrusted input: accept only a plain integer in range
        return v if type(v) is int and 0 < v <= hi else int(v) if isinstance(v, str) and v.isdigit() and 0 < int(v) <= hi else None
    port, pid = whole(port, 65535), whole(pid, 2**31 - 1)
    if not isinstance(host, str) or len(host) > 64: host = None
    alive = False
    if pid:
        if OS == "Windows":
            try: alive = _win_pid_alive(pid, win_ctypes)
            except Exception: alive = str(pid) in sh(["tasklist", "/FI", f"PID eq {pid}", "/NH"])
        else:
            alive = bool(sh(["ps", "-p", str(pid), "-o", "pid="]).strip())
    listen = False
    if port:
        for probe in (("127.0.0.1", int(port)), *( (("::1", int(port)),) if host in ("::1", "[::1]", "::") else () )):
            try: socket.create_connection(probe, 1).close(); listen = True; break
            except Exception: pass
    binds = set()
    if port and (listen or alive):
        if OS == "Windows": out = sh(["netstat", "-ano", "-p", "TCP"])
        else:
            out = ""
            for c, *a in (["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], ["ss", "-ltn"], ["netstat", "-an"]):
                if shutil.which(c): out = sh([c, *a]); break
        for line in out.splitlines():
            if (f":{port}" in line or f".{port}" in line) and "LISTEN" in line.upper():
                for tok in line.split():
                    if tok.endswith(f":{port}") or tok.endswith(f".{port}"): binds.add(tok)
    state = "running" if listen else "process alive but port not reachable" if alive else "not running"
    print(f"T3 server: {state} (pid {pid}) | port {port} reachable: {listen} | runtime file host {host}")
    print("listening on:", ", ".join(sorted(binds)) or "none found")
    if not listen and not binds and host in ("0.0.0.0", "::"):
        print("note: T3's last run was bound to all interfaces (runtime file). If it starts that way again, anyone on the same network can reach it.")
    elif any(_bind_host(b, port) in ("0.0.0.0", "*", "[::]", "::") for b in binds) or host in ("0.0.0.0", "::"):
        print("WARNING: T3 is bound to all interfaces, so anyone on the same network can reach it. Bind to 127.0.0.1 unless you need remote access.")
    for tid, title, st, at, upd in q(f"select r.thread_id, t.title, {RUNST}, r.requested_at, t.updated_at from {RU} r join {TH} t using(thread_id) where r.status in ('queued','preparing','starting','running','waiting') order by r.requested_at"):
        h = ago_h(at); quiet = ago_h(upd)
        if st == "queue held": print(f"queue held: {title} | a message has waited {h:.1f}h for someone to resume or cancel it"); continue  # stuck = live over 1h AND no thread activity for 30+ min
        print(f"{'STUCK? ' if h > 1 and quiet > 0.5 else ''}live run: {title} | {st} for {h:.1f}h, last activity {quiet*60:.0f} min ago")
    for title, kind, at in q(f"select t.title, x.kind, x.created_at from {RQ} x join {TH} t using(thread_id) where {ASKS_USER}"):
        print(f"pending {kind}: {title} since {loc(at)}" + (" (stale >24h)" if ago_h(at) > 24 else ""))
    size_t.join(timeout=20)
    tot = size_box[0]
    print("T3 data folder: size unavailable" if tot is None else f"T3 data folder: {tot/1e9:.2f} GB (secret and token files skipped)")
    du = shutil.disk_usage(HOME); print(f"disk: {du.free/1e9:.0f} GB free of {du.total/1e9:.0f} GB ({du.used/du.total*100:.0f}% used{'; on macOS trust Settings/diskutil for total used' if OS == 'Darwin' else ''})")
    if OS == "Darwin":
        mem = int(sh(["sysctl", "-n", "hw.memsize"]).strip() or 0); vm = sh(["vm_stat"]); pg = 16384 if "16384" in (vm.splitlines() or [""])[0] else 4096
        g = lambda k: int(next((l.split(":")[1].strip(" .") for l in vm.splitlines() if l.startswith(k)), "0") or 0)
        avail = (g("Pages free") + g("Pages inactive") + g("Pages speculative") + g("Pages purgeable")) * pg
        print(f"memory: ~{avail/1e9:.1f} GB available of {mem/1e9:.0f} GB | pressure: {(sh(['memory_pressure']).strip().splitlines() or [''])[-1]}")
        print("load avg:", os.getloadavg(), "cores", os.cpu_count())
    elif OS == "Windows":
        ctypes = win_ctypes
        class M(ctypes.Structure): _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in ("tot", "av", "tp", "ap", "tv", "avv", "ext")]
        m = M(); m.l = ctypes.sizeof(M); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        print(f"memory: {m.av/1e9:.1f} GB available of {m.tot/1e9:.0f} GB ({m.load}% used)")
        cpu_pct = ""
        if cpu_t0 is not None:
            rem = 0.15 - (time.monotonic() - cpu_wall0)
            if rem > 0: time.sleep(rem)
            try:
                cpu_t1 = _win_sys_times(ctypes)
                if cpu_t1:
                    di, dk, du_ = cpu_t1[0] - cpu_t0[0], cpu_t1[1] - cpu_t0[1], cpu_t1[2] - cpu_t0[2]
                    tot_t = dk + du_
                    if tot_t > 0: cpu_pct = str(max(0, min(100, round((tot_t - di) * 100 / tot_t))))
            except Exception: pass
        if not cpu_pct:
            cpu_pct = sh(["powershell", "-NoProfile", "-Command", "(Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average"]).strip()
        print("cpu load %:", cpu_pct, "| cores", os.cpu_count())
    else:
        with open("/proc/meminfo", encoding="utf-8") as f: mi = dict(l.split(":", 1) for l in f if ":" in l)
        kb = lambda k: int(mi[k].split()[0]) * 1024
        avail_k = "MemAvailable" if "MemAvailable" in mi else "MemFree"
        print(f"memory: {kb(avail_k)/1e9:.1f} GB available of {kb('MemTotal')/1e9:.0f} GB"); print("load avg:", os.getloadavg(), "cores", os.cpu_count())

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

def read_usage_scan(path):
    try:
        with open(path, encoding="utf-8") as f: scan = json.load(f)
    except (OSError, ValueError): return None
    ok = isinstance(scan, dict) and isinstance(scan.get("files"), dict) and isinstance(scan.get("models", []), list)
    return scan if ok else None

def in_saved_order(names, ranges):
    if ranges is None: return names
    if not isinstance(ranges, list): return None
    try: spans = [(start, count) for start, count in ranges]
    except (TypeError, ValueError): return None
    if any(type(n) is not int for span in spans for n in span) or any(a < 0 or n <= 0 or a + n > len(names) for a, n in spans): return None
    ordered = [name for a, n in spans for name in names[a:a + n]]
    return ordered if len(set(ordered)) == len(ordered) else None

def merged_usage_files(base, changes_path):
    """[(file, model names)], with T3's newer scans laid over the main cache, and what became of those: "none", "merged", "unordered" or "unreadable"."""
    models = lambda scan: [m if isinstance(m, str) else str(i) for i, m in enumerate(scan.get("models", []))]
    base_models = models(base); files = {name: (f, base_models) for name, f in base["files"].items()}
    if base.get("baseId") is None or not os.path.exists(changes_path): return list(files.values()), "none"
    changes = read_usage_scan(changes_path)
    if changes is None: return list(files.values()), "unreadable"
    if changes.get("baseId") != base["baseId"]: return list(files.values()), "none"
    changed_models = models(changes); files.update((name, (f, changed_models)) for name, f in changes["files"].items())
    names = in_saved_order(list(files), changes.get("order"))
    return [files[name] for name in (files if names is None else names)], "unordered" if names is None else "merged"

def usage():
    import glob, collections, math
    DAYS = env_int("T3_DAYS", 7)
    def _cache_ver(p):
        m = re.search(r"-v(\d+)\.json$", os.path.basename(p))
        return int(m.group(1)) if m else 0
    caches = sorted(glob.glob(os.path.join(D, "usage-scan-cache*.json")), key=_cache_ver)  # v5 > v4 > unversioned
    if not caches: print("NO_USAGE_CACHE in", tilde(D), "- open T3's Usage view once so it builds the cache."); sys.exit(0)
    src = caches[-1]
    u = read_usage_scan(src)
    if u is None:
        print("NO_USAGE_CACHE: unreadable cache. Open T3's Usage view to refresh it.")
        sys.exit(1)
    try:
        with open(os.path.join(D, "usage-model-rates.json"), encoding="utf-8") as f: rates = json.load(f).get("document", {})
    except Exception: rates = {}
    changes_path = src + ".changes"
    files, newer = merged_usage_files(u, changes_path)
    updated = max(os.path.getmtime(p) for p in ((src, changes_path) if newer in ("merged", "unordered") else (src,)))
    print("cache updated", loc(dt.datetime.fromtimestamp(updated, dt.timezone.utc).isoformat()), "| files:", os.path.basename(src), "+", "usage-model-rates.json" if rates else "(no rates file - costs unavailable)")
    if newer == "unreadable": print("note: T3's newest scans couldn't be read, so recent usage may be missing. Open T3's Usage view to refresh it.")
    if newer == "unordered": print("note: T3's list of which scans still count couldn't be read, so totals may include old usage. Open T3's Usage view to refresh it.")
    cut = (dt.datetime.now() - dt.timedelta(days=DAYS)).timestamp() * 1000
    if os.environ.get("T3_WEEK") == "1":  # calendar week, Monday 00:00 local
        n = dt.datetime.now(); cut = (n - dt.timedelta(days=n.weekday())).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000; DAYS = "this week,"
    def rate(m, prov):
        for k in (m, f"{prov}/{m}", m.split("@")[0], "-".join(m.split("-")[:-1])):
            if k in rates and token_rates(rates[k]): return rates[k]
    seen = set(); seen_add = seen.add
    buckets = {}  # (prov, model, priced as, spd, hk) -> [inp, cr, cw, out, rep_cost]; rep_cost uses spd=-2
    malformed = 0
    day_cache = {}
    for f, models in files:
        if not isinstance(f, dict) or not isinstance(f.get("p", "?"), str):
            malformed += 1
            continue
        prov = f.get("p", "?"); models_len = len(models)
        for group in (f.get("r"), f.get("t")):
            if group is None: continue
            if not isinstance(group, list):
                malformed += 1
                continue
            for r in group:
                if not isinstance(r, list) or len(r) < 7 or type(r[0]) not in (int, float):
                    malformed += 1
                    continue
                ts = r[0]
                if ts < cut: continue
                mi, inp, cr, cw, out = r[1], r[3], r[4], r[5], r[6]
                rlen = len(r)
                key = r[8] if rlen > 8 else None
                rep = r[9] if rlen > 9 else None
                spd = r[10] if rlen > 10 else 0
                pmi = r[11] if rlen > 11 else None
                if (type(mi) not in (int, str) or type(inp) is not int or type(cr) is not int or
                        type(cw) is not int or type(out) is not int or
                        (key is not None and type(key) not in (str, int)) or
                        (spd is not None and type(spd) not in (int, str)) or
                        (pmi is not None and type(pmi) not in (int, str)) or
                        (type(rep) is float and not math.isfinite(rep))):
                    malformed += 1
                    continue
                try:
                    hk = int(ts // 900000)
                    if hk not in day_cache:
                        day_cache[hk] = dt.datetime.fromtimestamp(hk * 900).strftime("%Y-%m-%d %a")
                except (ValueError, OSError, OverflowError):
                    malformed += 1
                    continue
                if key:
                    if key in seen: continue
                    seen_add(key)
                if type(rep) in (int, float):
                    spd = -2
                else:
                    rep = 0.0
                m = models[mi] if type(mi) is int and 0 <= mi < models_len else str(mi)
                bk = (prov, m, models[pmi] if type(pmi) is int and 0 <= pmi < models_len else m, spd, hk)
                b = buckets.get(bk)
                if b is None: buckets[bk] = [inp, cr, cw, out, rep]
                else: b[0] += inp; b[1] += cr; b[2] += cw; b[3] += out; b[4] += rep
    if malformed: print(f"note: skipped {malformed} malformed usage record(s)")
    agg = {k: collections.defaultdict(lambda: [0, 0, 0, 0, 0.0]) for k in ("model", "provider", "day")}
    agg_m, agg_p, agg_d = agg["model"], agg["provider"], agg["day"]
    unpriced = collections.Counter(); rate_cache = {}
    for (prov, m, priced_as, spd, hk), (inp, cr, cw, out, rep_cost) in buckets.items():
        if m == "<synthetic>": continue
        if spd == -2:
            cost = rep_cost
        else:
            rk = (priced_as, m, prov, spd)
            rt = rate_cache.get(rk)
            if rt is None and rk not in rate_cache:
                raw = speed_rates(rate(priced_as, prov) or rate(m, prov), spd)
                rt = (raw["in"], raw["out"], raw["cr"], raw["cw"]) if raw else None
                rate_cache[rk] = rt
            if rt: cost = inp * rt[0] + cr * rt[2] + cw * rt[3] + out * rt[1]
            else: cost = 0.0; unpriced[m] += inp + cr + cw + out
        day = day_cache[hk]
        a = agg_m[m]; a[0] += inp; a[1] += cr; a[2] += cw; a[3] += out; a[4] += cost
        a = agg_p[prov]; a[0] += inp; a[1] += cr; a[2] += cw; a[3] += out; a[4] += cost
        a = agg_d[day]; a[0] += inp; a[1] += cr; a[2] += cw; a[3] += out; a[4] += cost
    T = lambda n: f"{n/1e6:.1f}M"
    tot = [sum(a[i] for a in agg["provider"].values()) for i in range(5)]
    print(f"{DAYS if isinstance(DAYS, str) else f'last {DAYS} days,'} all figures ESTIMATES: {T(sum(tot[:4]))} tokens (input {T(tot[0])}, cache read {T(tot[1])}, cache write {T(tot[2])}, output {T(tot[3])}) ≈ ${tot[4]:,.2f}")
    for k in ("provider", "model", "day"):
        items = sorted(agg[k].items(), key=(lambda x: x[0]) if k == "day" else (lambda x: -x[1][4]))
        print(f"\nby {k}:"); [print(f"  {n}: {T(sum(a[:4]))} tok ≈ ${a[4]:,.2f}") for n, a in (items[-15:] if k == "day" else items[:15])]
    if unpriced: print("\nunpriced models (tokens, no rate found):", ", ".join(f"{m} {T(n)}" for m, n in unpriced.most_common(8)))
    print("\nnote: API-list-price estimate; subscriptions (Max/Pro/Plus) do not bill per token. T3's Usage view has the exact figures, including custom prices.")

CMDS = {"overview": overview, "waiting": waiting, "thread": thread, "projects": projects, "health": health, "usage": usage}
try:
    if CMD != "usage": q("pragma cache_size=-65536")
    CMDS[CMD]()
except sqlite3.OperationalError as e:
    msg = str(e)
    if "locked" in msg or "busy" in msg: print("T3_DB_BUSY: T3's database is busy; try again in a few seconds.")
    else: print("T3_SCHEMA_CHANGED:", msg, "- this T3 Code version stores data differently; update the T3 Tots tools or report it.")
    sys.exit(1)
except sqlite3.DatabaseError as e: print("T3_DB_UNREADABLE:", str(e), "- T3's database file is damaged or isn't a database."); sys.exit(1)
except KeyboardInterrupt: pass
