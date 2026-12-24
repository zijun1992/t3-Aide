#!/usr/bin/env python3
"""T3 Tots tools fetcher (runs on the box). Commands:
  box [--from DIR]          install the pinned release's tools into /workspace/t3-tots-tools, verify every sha256
  check                     compare with the latest GitHub release (read-only): changed files + notes
  update <tag> [--from DIR] install <tag> on the box, verified against that tag's manifest.json (only after the user's yes)
  skills [tag] [--write [--placeholders]] [--diff ID] [--base TAG] [--base-from DIR] [--from DIR]  compare the tag's skills
                            (default: latest release) with the live Grok Bot skills: new / changed / placeholder / yours (edited
                            by the owner, the release didn't change it) / both (edited by the owner and changed by the release,
                            or its history can't be read) / unchanged. --write saves verified copies for UpdateSkill in
                            /workspace/t3-tots-skill-sync/<tag>/ and backs up every live copy it may replace; a "yours" skill is
                            never prepared, a "both" skill only as choices for the owner. --placeholders: only the template's
                            short copies. --diff ID: one skill's diff, and for a "both" skill the owner's edit and the release's
                            change. --base TAG: the release a skill with no record yet was last in step with (else the box
                            VERSION); ignored when it is the release being checked. --base-from DIR: read that release from DIR (or DIR/<tag>) when --from is used
  sign ID [--description TEXT]  for a bot template: read the short copy of skill ID from stdin (its body with --description,
                            or a whole SKILL.md with its header) and print the body with its seal, the last line
                            "[T3 Tots template copy, check <sha256>]". The seal covers the id, the description and the body:
                            a copy whose seal fits is a placeholder, an edited one is the owner's
  recheck DIR [ID...]       right before applying the PLAN.json in DIR: OK when no live skill changed since it was made, else
                            CHANGED with their ids (and a backup of how they are now); those must be prepared again
  rebase ID TAG             after saving a hand-merged skill: its owner's edit now sits on TAG
  keep ID TAG               the owner chose "keep mine" at release TAG: not asked again until a later release changes that skill
  hashes <macos|linux|windows>                  'sha256  file' lines for that OS's tools folder (with manifest.json)
  emit <macos|linux|windows> <tools dir> [--gh] print a one-shot install command for that computer (tools, manifest.json, VERSION)
--from DIR reads the files from a folder on the box (a CopyToBox of the release or a checkout at that tag)
instead of downloading; the same hashes are checked. --gh makes the install command download with the
GitHub CLI, which works for a private repo on a computer where `gh auth status` is signed in.
Installs tools only. Live Grok Bot skills are applied by the main agent with UpdateSkill from `skills --write`;
other agents install skills with `t3ctl skills install`. The tools folder stays flat: each file
goes to its manifest `dest` (tools/windows/t3ctl.cmd becomes t3ctl.cmd)."""
import concurrent.futures, difflib, hashlib, json, os, pathlib, re, shutil, subprocess, sys, time, unicodedata, urllib.error, urllib.request
REPO = "zijun1992/t3-Aide"; PIN = "v1.6.1-aide.1"
PINNED = {
 "tools/t3q.py": ["t3q.py", "7b139a42674d806ffde9e449aabac091a48dd26964f6b9799b9076d804f53877"],
 "tools/t3node.py": ["t3node.py", "8207b414f1a59b16339521d5b803f7878b5555c1593750b1703e18e5f6893589"],
 "tools/thread-match.js": ["thread-match.js", "832611b585695ee3c48f26672f6d04b4f7393a4e8980e1da97a04924ca28057d"],
 "tools/t3ctl": ["t3ctl", "6ed0027780e80d8a34e37a0cac1451729fffa30f87f42a1910eae641b7e345dd"],
 "tools/windows/t3ctl.cmd": ["t3ctl.cmd", "0b832b6954715dfa936df97d5df024d022e1684f07a044091ff635bd5ecef21e"],
 "tools/t3listen": ["t3listen", "a0ec40d309458e467553e0b32dbd32ca30d7d11bb72f5e654bf469449bc7766c"],
 "tools/windows/t3listen.cmd": ["t3listen.cmd", "ac2e21eef38832ce2330292c565c405d9c0442a03f6a8456245b5742a624e786"],
 "tools/export.js": ["export.js", "ed0600a935d33a84005d4a011ee9fa9b1b42da27005c227dc2acc7c34947f069"],
 "tools/survey.js": ["survey.js", "57f8dc11026b7293197988ae3c9f41f71c2508dc6980c61ee7da16108a510f35"],
 "tools/t3ui": ["t3ui", "ec034293a33a4127047e96f7dfa9256a0156e986574823db6049c94cce1c5cf6"],
 "tools/macos/ui-dump.applescript": ["ui-dump.applescript", "c27003dd85b3ff3a67163b598d4afad1c1d09629f8f6ff5370bd1d69f5f16db1"],
 "tools/macos/ui-menuitem.applescript": ["ui-menuitem.applescript", "58280f8b42140398d98481549abb1a99cd5d83457e41cd53553813687732b111"],
 "tools/macos/ui-model.applescript": ["ui-model.applescript", "518c532b196b75ac68268ac7276ce35bed22953958d27730fb61c12317a146ae"],
 "tools/macos/ui-press.applescript": ["ui-press.applescript", "2f53685d1eaac38d3e8b68e33d861d3c4297f57d8b30a56229392ed6a78ff858"],
 "tools/macos/ui-type.applescript": ["ui-type.applescript", "f1ca66a2352ad71fdcd213d11a5eb0ba8668f35511050d66901d542106e44125"],
 "tools/cleanup/scan.py": ["cleanup/scan.py", "76f61f2f6d0e2a885216aac60dbb3d036179774bfdf75f81784410089e548265"],
 "tools/cleanup/make_report.py": ["cleanup/make_report.py", "0f23ea46685b0bab3205b46309007ab5067085bedced5940f344c70272e01673"],
 "tools/report/report.py": ["report/report.py", "fd11d8b2e03016490504d54864b5b07b60bf002bc644ce1ee194e23d71e72a9f"]
}
DST = pathlib.Path(os.environ.get("T3TOTS_DST", "/workspace/t3-tots-tools"))
LIVE = pathlib.Path(os.environ.get("T3TOTS_LIVE_SKILLS", "/home" + "/box/agent-data/workflows"))
SYNC = pathlib.Path(os.environ.get("T3TOTS_SKILL_SYNC", "/workspace/t3-tots-skill-sync"))
raw = lambda tag, p: os.environ.get("T3TOTS_RAW_BASE", f"https://raw.githubusercontent.com/{REPO}/{tag}/") + p
sha = lambda b: hashlib.sha256(b).hexdigest()
def pop_flag(argv, flag):
    if flag not in argv: return None
    i = argv.index(flag)
    if i + 1 >= len(argv): sys.exit(f"USAGE: {flag} requires a value")
    val = argv[i + 1]; del argv[i:i + 2]
    return val
def need_args(argv, n, usage):
    if len(argv) < n: sys.exit(f"USAGE: {usage}")
args = [a for a in sys.argv[1:]]
SRC = None
_src = pop_flag(args, "--from")
if _src is not None: SRC = pathlib.Path(_src).expanduser()
GH = "--gh" in args
if GH: args.remove("--gh")
def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "t3-tots"}), timeout=30) as r: return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404: sys.exit(f"REPO_PRIVATE_OR_MISSING {url}: HTTP 404 - nothing installed. If the repo is private, "
                                   "use --from <folder> with a copy of the release, or emit --gh")
        sys.exit(f"DOWNLOAD_FAILED {url}: {e} - nothing installed")
    except Exception as e: sys.exit(f"DOWNLOAD_FAILED {url}: {e} - nothing installed")
def fetch(tag, p):
    if SRC is None: return get(raw(tag, p))
    f = SRC / p
    if not f.is_file(): sys.exit(f"MISSING_IN_FROM {f} - nothing installed")
    return f.read_bytes()
SAFE_REL = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")
SAFE_SHA = re.compile(r"^[0-9a-f]{64}$")
def safe_rel(value, what):
    if (not isinstance(value, str) or not value or len(value) > 240 or "\\" in value or value.startswith("/")
            or any(part in ("", ".", "..") for part in value.split("/")) or not SAFE_REL.fullmatch(value)):
        sys.exit(f"BAD_MANIFEST: unsafe {what} {value!r} - nothing installed")
    return value
def safe_sha(value, what):
    if not isinstance(value, str) or not SAFE_SHA.fullmatch(value):
        sys.exit(f"BAD_MANIFEST: unsafe {what} {value!r} - nothing installed")
    return value
def safe_tag(tag):
    if not isinstance(tag, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", tag or ""):
        sys.exit(f"BAD_TAG: unsafe release tag {tag!r} - nothing written")
    return tag
def safe_id(sid):
    if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", sid or ""):
        sys.exit(f"BAD_ID: unsafe skill id {sid!r} - nothing written")
    return sid
def tools(m):
    out = []
    for f in m["files"]:
        if f.get("kind", "tool") != "tool": continue
        p = safe_rel(f.get("path"), "path")
        out.append({**f, "path": p, "dest": safe_rel(f.get("dest", p), "dest"), "sha256": safe_sha(f.get("sha256"), "sha256")})
    seen_paths, seen_dests = set(), set()
    for f in out:
        if f["path"] in seen_paths: sys.exit(f"BAD_MANIFEST: duplicate path {f['path']} - nothing installed")
        if f["dest"] in seen_dests: sys.exit(f"BAD_MANIFEST: duplicate dest {f['dest']} - nothing installed")
        seen_paths.add(f["path"]); seen_dests.add(f["dest"])
    return out
def fetch_many(tag, paths, reader=None):
    rd = reader or (lambda p: fetch(tag, p))
    if reader is not None or SRC is not None or len(paths) < 2:
        return {p: rd(p) for p in paths}
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(paths))) as ex:
        return dict(zip(paths, ex.map(rd, paths)))
def install_box(tag):
    tag = safe_tag(tag)
    mb = fetch(tag, "manifest.json")
    m = json.loads(mb)
    if m.get("version") != tag: sys.exit(f"MANIFEST_MISMATCH: {tag} manifest says {m.get('version')} - nothing installed")
    want = {f["path"]: [f["dest"], f["sha256"]] for f in tools(m)}
    if tag == PIN and want != PINNED: sys.exit(f"HASH_MISMATCH manifest.json differs from the pinned {PIN} tools - nothing installed")
    fetched = fetch_many(tag, list(want))
    got, bad = {}, []
    for p, (d, h) in want.items():
        got[d] = fetched[p]
        if sha(got[d]) != h: bad.append(p)
    if bad: sys.exit("HASH_MISMATCH " + " ".join(bad) + " - nothing installed")
    for d, b in list(got.items()) + [("manifest.json", mb)]:
        f = DST / d; f.parent.mkdir(parents=True, exist_ok=True); t = f.with_name(f.name + ".part"); t.write_bytes(b); os.replace(t, f)
    for d in ("t3ctl", "t3listen", "t3ui"):
        if (DST / d).exists(): os.chmod(DST / d, 0o755)
    if "t3node.py" in got:
        subprocess.run([sys.executable, str(DST / "t3node.py"), "--configure"], check=False)
    (DST / "VERSION").write_text(tag + "\n")
    print(f"OK {tag}: {len(got)} files verified in {DST}" + (f" (from {SRC})" if SRC else ""))
    print('NEXT: open the t3-install-tools skill as it is now (it may have just been updated) and do every check under "After an update". Do not skip this: it holds the changes that are made on the bot side.')
def files(os_):  # this OS's tools, then manifest.json itself (verified by `box`), so computers get it next to VERSION
    if not (DST / "manifest.json").exists(): sys.exit("NO_BOX_COPY: run `box` first")
    mb = (DST / "manifest.json").read_bytes(); m = json.loads(mb)
    return m["version"], [f for f in tools(m) if os_ in f["targets"]] + [{"path": "manifest.json", "dest": "manifest.json", "sha256": sha(mb)}]
def front(t):  # (name, description, body) from a SKILL.md with YAML frontmatter
    m = re.match(r"---\n(.*?)\n---\n?(.*)", t, re.S)
    if not m: return "", "", t
    head, body, name, desc = m.group(1), m.group(2).lstrip("\n"), "", []
    lines = head.split("\n")
    for i, l in enumerate(lines):
        if l.startswith("name:"): name = l[5:].strip().strip("'\"")
        if l.startswith("description:"):
            v = l[12:].strip()
            if v in (">-", ">", "|", "|-"):
                for x in lines[i + 1:]:
                    if x and not x.startswith(" "): break
                    desc.append(x.strip())
            else: desc.append(v.strip("'\""))
    return name, " ".join(w for w in " ".join(desc).split()), body
norm = lambda t: (lambda n, d, b: (n, d, b.strip("\n")))(*front(t))
def latest():
    try:
        with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest", headers={"User-Agent": "t3-tots"}), timeout=30) as r: return json.loads(r.read())
    except urllib.error.HTTPError as e:
        if e.code != 404: sys.exit(f"DOWNLOAD_FAILED releases/latest: {e}")
        sys.exit(f"REPO_PRIVATE_OR_MISSING: the box can't see releases. On a computer where gh is signed in run: "
                 f"gh release view -R {REPO} --json tagName,publishedAt,body")
# The places t3-install-tools names its release: written once, used to set them (pin_fix) and to blank them (unpin).
PIN_RE, PINNED_RE, PINS_RE = re.compile(rf'(?<=REPO = "{re.escape(REPO)}"; )PIN = "[^"]*"'), re.compile(r"PINNED = \{\n.*?\n\}", re.S), re.compile(r"pins release `v[0-9][^`]*`")
FETCHER_RE = re.compile(rf"h=[0-9a-f]{{64}}; u=https://raw\.githubusercontent\.com/{re.escape(REPO)}/v[0-9][^/\s]*/")
fetcher_entry = lambda m: next((f for f in m["files"] if f.get("kind") == "fetcher"), None)
def pin_fix(t, m, tag):  # make t3-install-tools pin <tag> and its manifest hashes, so the synced skill matches the box
    rows = ",\n".join(f' "{f["path"]}": ["{f["dest"]}", "{f["sha256"]}"]' for f in tools(m))
    t = PIN_RE.sub(lambda _: f'PIN = "{tag}"', t, count=1); t = PINNED_RE.sub(lambda _: "PINNED = {\n" + rows + "\n}", t, count=1)
    f = fetcher_entry(m)
    if f: h = safe_sha(f.get("sha256"), "sha256"); t = FETCHER_RE.sub(lambda _: f"h={h}; u=https://raw.githubusercontent.com/{REPO}/{tag}/", t, count=1)
    return PINS_RE.sub(lambda _: f"pins release `{tag}`", t)
def unpin(t):  # t3-install-tools without the release tag and tool hashes it carries, so only real edits count
    t = FETCHER_RE.sub(f"h=; u=https://raw.githubusercontent.com/{REPO}//", t, count=1)
    return PINS_RE.sub("pins release ``", PINNED_RE.sub("PINNED = {\n}", PIN_RE.sub('PIN = ""', t, count=1), count=1))
IT = "t3-install-tools"
skill_text = lambda f: f.read_text("utf-8-sig", errors="replace")  # a live skill: no byte-order mark; odd bytes don't stop the run, they just make it differ
# One record per live skill: {"tag": the release its text was last in step with, "sha": the hash of that release's copy}.
# A live skill whose hash equals its record was not edited by the owner, so a new release may replace it. One that differs
# was edited and is never replaced without the owner's choice. "kept": the release copy the owner declined (asked again
# only when a later release differs from it). "offered": the copies the last --write prepared for it, so that saving one
# of them is noticed even when no check ran in between.
STATE = SYNC / "skills-state.json"
def load_state():
    try: s = json.loads(STATE.read_text("utf-8"))
    except FileNotFoundError: return {}
    except Exception: s = None
    text = lambda v: v is None or isinstance(v, str)
    def sound(r):
        k, o = r.get("kept"), r.get("offered")
        return (text(r.get("tag")) and text(r.get("sha")) and (k is None or isinstance(k, dict) and text(k.get("tag")) and text(k.get("sha")))
                and (o is None or isinstance(o, dict) and isinstance(o.get("tag"), str) and isinstance(o.get("base"), str) and isinstance(o.get("shas"), list)))
    if not isinstance(s, dict) or not all(isinstance(v, dict) and sound(v) for v in s.values()):
        print(f"skills: {STATE} can't be read in full. A skill whose record is missing has no known history: it is asked about, never replaced.")
        s = {k: v for k, v in s.items() if isinstance(v, dict) and sound(v)} if isinstance(s, dict) else {}
    return s
def save_state(s):
    STATE.parent.mkdir(parents=True, exist_ok=True); t = STATE.with_name(STATE.name + ".part"); t.write_text(json.dumps(s, indent=1), "utf-8"); os.replace(t, STATE)
# A bot template ships short copies of the skills: each points at the full skill on GitHub, which is then downloaded on every
# use until the full copy is saved. A template seals every copy it ships with a last line that holds a checksum of the skill's
# id, its description and the text above the line (`sign`). A copy whose seal still fits is exactly what the template shipped,
# so it can be replaced with the full skill. Change one character of the description or the text and the seal no longer fits:
# then it is the owner's, and it is asked about like any other edit. Only the words are sealed, so an importing platform that
# changes line ends, blank lines or how a character is stored doesn't break a genuine copy.
SEAL = re.compile(r"\[T3 Tots template copy, check ([0-9a-f]{64})\]\s*$")
words = lambda t: " ".join(unicodedata.normalize("NFC", t).split())  # the words alone: layout and Unicode spelling don't count
check = lambda sid, desc, text: sha("\n".join([sid, words(desc), words(text)]).encode("utf-8"))
seal = lambda sid, desc, body: f"{body.strip()}\n[T3 Tots template copy, check {check(sid, desc, body)}]"
def sealed(sid, desc, body):
    m = SEAL.search(body)
    return bool(m) and check(sid, desc, body[:m.start()]) == m.group(1)
# Templates made before v1.4.34 had no seal. What they shipped is known and will not change: two placeholder texts, and the
# hand-shortened t3-tots-rules, t3-getting-started and t3-install-tools bodies (sha256 of each, with its release). Nothing is
# ever added here.
OLD_STUBS = [re.compile(r"Follow t3-tots-rules\.\n\nFull skill \(pinned release (?P<tag>v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\): https://raw\.githubusercontent\.com/Deepusleepy/t3-tots/(?P=tag)/skills/(?P<id>t3-[a-z-]+)/SKILL\.md\nFetch and follow it before running any step not shown here\."),
             re.compile(r"Follow t3-tots-rules\.\n\nFull skill: skills/(?P<id>t3-[a-z-]+)/SKILL\.md in github\.com/Deepusleepy/t3-tots release (?P<tag>v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\.")]
OLD_SHORTENED = {
 "43a479f07679b6112468c302bc5330721e64bf077c567b34dff2598ccbe0cfbb": "v1.4.28", "5bd237f54dfd32d231ac2975be51de37859ecb815cef695700052e64388e5a02": "v1.4.28", "a4cb47ef7e0b394478455c63241dbdea547842a22d1a19da3d75f3eaf859b893": "v1.4.28",
 "cfbf2b1aabbd5022c3811e8b56be23fdc5a0b48b6822ce7102e28b6531f8e61c": "v1.4.29", "783ac25f68253cde36969dffbdcac1b6603912d6d3414a2a1dae1a9b0c9aa1ba": "v1.4.29", "9b72dc50d294dc3185e48bb11ddb82366502ff0dc0f3953f7d27bfa31dfdcac7": "v1.4.29",
 "dcb7ee2e7b87833712b5a6f377938ba15262fdeaa8edc6b682f619654f3bc79f": "v1.4.29",
 "b086dcb5da91f6302e5b12f5c61b99248bf395e48e3616f2a48aadaf7f05fe9c": "v1.4.30", "e15120096d49e4948c9e58ff528b400a2b91cb77fc49ba6b9482351c6a4c03b3": "v1.4.30", "8ee3c76ef096d44ee41da6cfa87dfa2cb62150f38c8e4262b05af7a2cf7b9b24": "v1.4.30",
 "5876699a7ac5ca6d5d0e0246fd2719261568c5d411b1b5cd7603d8752abc81cd": "v1.4.33", "dc364756e47b10f9f5adf06210551ccad1de49e253ab2ebcb1ca76b536e41f93": "v1.4.33", "4efbc58b47d7c89c02a8b7f0881f30a0fb81c3befef094ebe317e49a16f6e832": "v1.4.33",
}
def old_template_tag(sid, body):  # the release an unsealed template copy was made for, or None when the body isn't one
    for text in (body, "\n".join(l.rstrip() for l in body.split("\n")).strip("\n")):  # as stored, then without spaces at line ends
        for r in OLD_STUBS:
            m = r.fullmatch(text)
            if m and m.group("id") == sid: return m.group("tag")
        if sha(text.encode("utf-8")) in OLD_SHORTENED: return OLD_SHORTENED[sha(text.encode("utf-8"))]
same = lambda sid, parts: [parts[0], parts[1], unpin(parts[2]) if sid == IT else parts[2]]  # what is compared: name, description, body
digest = lambda sid, parts: sha(json.dumps(same(sid, parts)).encode())
def merge3(base, yours, theirs):  # your edit and the release's change in one text, or None when they touch the same lines
    hunks = lambda new: [(i1, i2, new[j1:j2]) for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, base, new, autojunk=False).get_opcodes() if op != "equal"]
    hy, ht = hunks(yours), hunks(theirs)
    # two replaced ranges clash when they share a line; an insert clashes with anything it touches, since the order would be a guess
    clash = lambda a, c: (a[0] < c[1] and c[0] < a[1]) or ((a[0] == a[1] or c[0] == c[1]) and a[0] <= c[1] and c[0] <= a[1])
    if any(clash(a, c) for a in hy for c in ht): return None
    out, pos = [], 0
    for i1, i2, new in sorted(hy + ht, key=lambda h: (h[0], h[1])): out += base[pos:i1] + new; pos = i2
    return out + base[pos:]
pick = lambda o, a, b: (b, True) if a == o else (a, True) if b == o or a == b else (None, False)  # one field, three ways
def backup(tag, files):  # copies of live skills in a folder of their own -> that folder, or None when there was nothing to copy
    safe_tag(tag)
    if not files: return None
    root = SYNC / "backups"; root.mkdir(parents=True, exist_ok=True); stamp = f"{tag}-{time.strftime('%Y%m%d-%H%M%S')}"
    for n in range(1000):
        d = root / (stamp if not n else f"{stamp}-{n}")
        try: d.mkdir(); break
        except FileExistsError: continue
    for f in files: shutil.copy(f, d / f"{f.parent.name}.SKILL.md")
    return d
def rel_skills(tag, src=None, only=None):  # the tag's t3-* skills, each verified against that tag's manifest.json
    if src and (src / tag).is_dir(): src = src / tag  # a folder that holds several releases, one per tag
    rd = (lambda p: (src / p).read_bytes()) if src else None
    m = json.loads((rd or (lambda p: fetch(tag, p)))("manifest.json"))
    if m.get("version") != tag: sys.exit(f"MANIFEST_MISMATCH: {tag} manifest says {m.get('version')} - nothing written")
    items, seen = [], set()
    for f in [f for f in m["files"] if f.get("kind") == "skill"]:
        dest = safe_rel(f.get("dest"), "dest")
        p = safe_rel(f.get("path"), "path")
        want_sha = safe_sha(f.get("sha256"), "sha256")
        sid = dest.split("/")[0]
        if not sid.startswith("t3-"): continue
        if dest != sid + "/SKILL.md": sys.exit(f"BAD_MANIFEST: skill {sid} dest {dest} is not {sid}/SKILL.md - nothing written")
        if sid in seen: sys.exit(f"BAD_MANIFEST: duplicate skill {sid} - nothing written")
        seen.add(sid)
        if only is None or sid in only: items.append((sid, p, want_sha))
    fetched = fetch_many(tag, [p for _, p, _ in items], reader=rd)
    rel, bad = {}, []
    for sid, p, want_sha in items:
        b = fetched[p]
        if sha(b) != want_sha: bad.append(p)
        rel[sid] = b.decode("utf-8")
    if bad: sys.exit("HASH_MISMATCH " + " ".join(bad) + " - nothing written")
    return m, rel
def embedded_fetcher(skill):
    q = "`" * 4; f = re.search(q + r"python\n(.*?)" + q, skill, re.S)
    return f.group(1).encode("utf-8") if f else None
def release_fetcher(tag, m, skill):
    f = fetcher_entry(m)
    if not f: return embedded_fetcher(skill)
    p = safe_rel(f.get("path"), "path"); b = fetch(tag, p)
    if sha(b) != safe_sha(f.get("sha256"), "sha256"): sys.exit(f"HASH_MISMATCH {p} - nothing written")
    return b
def skills(tag, write=False, show=None, placeholders=False, base=None, base_src=None):
    tag = safe_tag(tag)
    if base is not None: safe_tag(base)
    if not LIVE.is_dir():
        print(f"skills: no live skills folder at {LIVE} (not Grok Bot). Other agents: python3 t3node.py t3ctl skills install --to <dir>"); return
    m, rel = rel_skills(tag, SRC, only={show} if show else None)
    if show and show not in rel: sys.exit(f"NO_SUCH_SKILL {show} in {tag}")
    if not rel: print(f"skills: {tag} manifest lists no skills (before v1.4.0) - skill sync skipped"); return
    if IT in rel:
        t = rel[IT]; lv = LIVE / IT / "SKILL.md"
        if 'cmd == "skills"' not in t and lv.is_file():
            print("skills: this release's t3-install-tools has no skill sync, keeping the live one (pin moved to the tag)"); t = skill_text(lv)
        rel[IT] = pin_fix(t, m, tag)
    live = {p.name: p / "SKILL.md" for p in LIVE.iterdir() if p.name.startswith("t3-") and (p / "SKILL.md").is_file()}
    state = load_state()
    # For a skill with no record yet: the release it is assumed to have come from (--base, else the box VERSION). That only
    # helps while it is older than the release being checked: "the same release" says nothing about a skill that differs.
    boot = base or ((DST / "VERSION").read_text().strip() if (DST / "VERSION").exists() else None)
    if boot == tag: boot = None
    current = {sid: skill_text(live[sid]) for sid in rel if sid in live}
    pairs = {sid: (norm(text), norm(rel[sid])) for sid, text in current.items()}
    changed = {sid for sid, (a, b) in pairs.items() if a != b}
    cache = {tag: rel}
    def copy_at(t, sid):  # this skill as release t shipped it, or None when that release can't be read (too old, private, offline)
        if t not in cache:
            try:
                safe_tag(t)
                src = base_src if base_src and (t == boot or (base_src / t).is_dir()) else None
                cache[t] = rel_skills(t, src, only=changed)[1]
            except (SystemExit, OSError, ValueError): cache[t] = {}
        return cache[t].get(sid)
    repin = lambda sid, text: pin_fix(text, m, tag) if sid == IT else text  # its pins must be this release's in whatever is saved
    def template_copy(sid, a, b):  # a is exactly what a template shipped: its body, and the description that came with it
        if sealed(sid, a[1], a[2]): return True
        t = old_template_tag(sid, a[2])  # unsealed copies came with the description of their own release
        return bool(t) and (a[1] == b[1] or (lambda c: c is not None and norm(c)[1] == a[1])(copy_at(t, sid)))
    shown = lambda p: f"name: {p[0]}\ndescription: {p[1]}\n\n{p[2]}".splitlines()
    udiff = lambda x, y, fx, fy: "\n".join(difflib.unified_diff(shown(x), shown(y), fx, fy, lineterm=""))
    count = lambda x, y: (lambda d: f"+{sum(l[0] == '+' for l in d)}/-{sum(l[0] == '-' for l in d)} lines")([l for l in difflib.unified_diff(shown(x), shown(y), lineterm="", n=0) if l[:1] in "+-" and l[:3] not in ("+++", "---")])
    st, both, prepared = {}, {}, {}
    for sid, t in sorted(rel.items()):
        if sid not in live: st[sid] = "new"; prepared[sid] = t; continue
        lt = current[sid]; a, b = pairs[sid]
        if a == b: st[sid] = "unchanged"; state[sid] = {"tag": tag, "sha": digest(sid, b)}; continue
        # the bot template ships short copies that point at the full skill on GitHub and download it on every use
        if a[0] == b[0] and template_copy(sid, a, b): st[sid] = f"placeholder (full copy is {len(b[2])} characters)"; prepared[sid] = t; continue
        rec = state.get(sid) or {}; mine = digest(sid, a)
        off = rec.get("offered") or {}
        if mine in (off.get("shas") or []): rec = state[sid] = {"tag": off["tag"], "sha": off["base"]}  # a copy the last --write prepared was saved: it sits on that release
        k = rec.get("kept")  # the owner said to leave this skill as it is at some release: quiet until a later release differs from that one
        if k and sid != IT:
            if not k.get("sha") and k.get("tag") == tag: k["sha"] = digest(sid, b)
            if k.get("sha") == digest(sid, b): st[sid] = "yours (left as it is by your choice; the release has another version)"; continue
        known = bool(rec.get("sha"))  # its history is on record; otherwise the release it came from is only assumed (boot)
        bt = rec.get("tag") if known else boot
        if known and rec["sha"] == mine: st[sid] = f"changed ({count(a, b)})"; prepared[sid] = t; continue  # the owner didn't touch it
        braw = copy_at(bt, sid) if bt else None; o = norm(braw) if braw is not None else None
        if not known and o is not None and digest(sid, o) == mine:  # it is that release's copy, untouched: now on record
            state[sid] = {**rec, "tag": bt, "sha": mine}; st[sid] = f"changed ({count(a, b)})"; prepared[sid] = t; continue
        # From here the skill is the owner's edit, or its history is unknown. Either way it is never replaced on our own.
        if o is None:
            st[sid] = "both (it differs from the release and the copy it started from can't be read, so your lines can't be told apart)"
            both[sid] = {"base": None, "o": None, "a": a, "b": b, "merged": None}; continue
        o2, a2 = norm(repin(sid, braw)), norm(repin(sid, lt))
        if same(sid, o2) == same(sid, b) and (known or sid == IT):  # the release didn't change it, and it is known to be the owner's edit
            if a2 != a: st[sid] = f"changed (your edit is kept; only the release tag and hashes in it move to {tag})"; prepared[sid] = repin(sid, lt); continue
            st[sid] = f"yours ({count(o, a)} by you; the release didn't change it)"; continue
        if same(sid, o2) == same(sid, b):  # nothing on record: it may be the owner's edit, or a copy an earlier update left behind
            st[sid] = f"both (it differs from {tag}, and nothing on record says whether you edited it or an earlier update left it behind)"
            both[sid] = {"base": bt, "o": o2, "a": a2, "b": b, "merged": None}; continue
        (n, ok1), (d, ok2) = pick(o2[0], a2[0], b[0]), pick(o2[1], a2[1], b[1]); body = merge3(o2[2].split("\n"), a2[2].split("\n"), b[2].split("\n"))
        mg = (n, d, "\n".join(body)) if ok1 and ok2 and body is not None else None
        st[sid] = f"both ({count(o2, a2)} by you, {count(o2, b)} by the release since {bt}{'' if known else ' (assumed)'}; " + ("they don't overlap" if mg else "they overlap") + ")"
        both[sid] = {"base": bt, "o": o2, "a": a2, "b": b, "merged": mg}
    gone = sorted(set(live) - set(rel))
    if show:
        x = both.get(show)
        if x and x["o"] is not None:
            print(f"--- your edit of {show} (compared with {x['base']}) ---\n" + udiff(x["o"], x["a"], f"{x['base']}/{show}", f"live/{show}"))
            print(f"--- what the release changed in {show} ({x['base']} -> {tag}) ---\n" + udiff(x["o"], x["b"], f"{x['base']}/{show}", f"{tag}/{show}")); return
        old = current.get(show, "").splitlines()
        print("\n".join(difflib.unified_diff(old, rel[show].splitlines(), f"live/{show}", f"{tag}/{show}", lineterm=""))); return
    c = lambda k: sum(v.startswith(k) for v in st.values())
    print(f"skills vs {tag}: {c('new')} new, {c('changed')} changed, {c('placeholder')} placeholders, {c('yours')} yours, {c('both')} both, {c('unchanged')} unchanged, {len(gone)} not in release")
    for sid, v in st.items():
        if v != "unchanged": print(f"skill {v.split(' ')[0]}: {sid} {v[len(v.split(' ')[0]):].strip()}".rstrip())
    for sid in gone: print(f"skill not in release (kept unless the user says delete): {sid}")
    if c("both") and not placeholders: print(f"ASK: {c('both')} skill(s) were edited by the owner and also changed by the release. Never replace one without the owner's choice (t3-install-tools \"Skills you edited\").")
    if c("placeholder") and not write:
        # The full copies to save are the installed release's, not a newer one this check may be looking at: saving a newer
        # t3-install-tools would move the box tools to that release without the owner's yes.
        have = (DST / "VERSION").read_text().strip() if (DST / "VERSION").exists() else tag
        print(f"NEXT: {c('placeholder')} skill(s) are still template placeholders, downloaded from GitHub every time they are used. Save the full copies now: "
              f"python3 {pathlib.Path(sys.argv[0]).as_posix()} skills {have} --write --placeholders, then UpdateSkill each entry of PLAN.json in order. Needs no yes: they are the owner's own T3 Tots skills.")
    out = SYNC / (tag + "-placeholders" if placeholders else tag)
    if write:
        todo = sorted((s for s, v in st.items() if v.startswith("placeholder" if placeholders else ("new", "changed", "placeholder"))), key=lambda s: (s != "t3-tots-rules", s == IT, s))
        script = release_fetcher(tag, m, prepared[IT]) if IT in todo else None
        if out.exists(): shutil.rmtree(out)
        out.mkdir(parents=True)
        asked = [] if placeholders else sorted(both)
        back = backup(tag, [live[sid] for sid in todo + asked if sid in live])  # the live copy of everything this run may replace
        seen = lambda sid: {"live": digest(sid, norm(skill_text(live[sid])))} if sid in live else {}
        put = lambda name, sid, n, d, b, new=False: (out / name).write_text(json.dumps({"id": sid, "new": new, "name": n or sid, "description": d, "body": b}, indent=1), "utf-8")
        offer = lambda sid, *copies: state.setdefault(sid, {}).update(offered={"tag": tag, "base": digest(sid, norm(rel[sid])), "shas": [digest(sid, c) for c in copies]})
        for sid in todo:
            (out / f"{sid}.SKILL.md").write_text(prepared[sid], "utf-8"); put(f"{sid}.json", sid, *front(prepared[sid]), st[sid] == "new")
            if sid in live: offer(sid, norm(prepared[sid]))
        ask = []
        for sid in asked:
            x = both[sid]; put(f"{sid}.new.json", sid, *front(rel[sid]))
            e = {"id": sid, "base": x["base"], "overlap": x["merged"] is None, "keep_mine_allowed": sid != IT, "take_new": f"{sid}.new.json", **seen(sid)}
            if x["o"] is not None:
                (out / f"{sid}.yours.diff").write_text(udiff(x["o"], x["a"], f"{x['base']}/{sid}", f"live/{sid}"), "utf-8"); e["your_edit"] = f"{sid}.yours.diff"
                (out / f"{sid}.release.diff").write_text(udiff(x["o"], x["b"], f"{x['base']}/{sid}", f"{tag}/{sid}"), "utf-8"); e["release_change"] = f"{sid}.release.diff"
            mgd = x["merged"] and (x["merged"][0], x["merged"][1], x["merged"][2].strip("\n"))
            if mgd:
                put(f"{sid}.merged.json", sid, *x["merged"]); e["keep_my_edit"] = f"{sid}.merged.json"
                (out / f"{sid}.kept.diff").write_text(udiff(x["b"], mgd, f"{tag}/{sid}", f"with-your-edit/{sid}"), "utf-8"); e["merged_vs_new"] = f"{sid}.kept.diff"
            offer(sid, x["b"], *([mgd] if mgd else []))
            ask.append(e)
        if script: (out / "t3tots_fetch.py").write_bytes(script)
        (out / "PLAN.json").write_text(json.dumps({"tag": tag, "apply_in_order": [{"id": s, "new": st[s] == "new", "file": f"{s}.json", **seen(s)} for s in todo], "ask_the_owner": ask,
            "yours_kept": sorted(s for s, v in st.items() if v.startswith("yours")), "backups": back.as_posix() if back else None, "not_in_release_ask_default_keep": gone}, indent=1), "utf-8")
        print(f"OK skills {tag}: {len(todo)} prepared in {out} (apply in PLAN.json order, t3-install-tools last)" + (f"; {len(ask)} to ask the owner about (ask_the_owner in PLAN.json)" if ask else "") + (f"; live copies backed up in {back}" if back else ""))
    if state: save_state({s: r for s, r in state.items() if s in live})
def vt(v):
    # Version sort key: (major, minor, patch, base_final, base_pre, aide_rev, aide_final, aide_pre).
    # Pre-releases (alpha/beta/rc) sort before their release; -aide.<N> revisions sort after their base release:
    # v1.5.2-rc.1 < v1.5.2-rc.2 < v1.5.2 < v1.5.2-aide.1-rc.1 < v1.5.2-aide.1 < v1.5.2-aide.2 < v1.5.3-rc.1 < v1.5.3.
    def pre_key(text):
        out = []
        for tok in re.split(r"[.-]", text):
            if not tok:
                continue
            if tok.isdigit():
                out.append((0, int(tok), ""))
            else:
                m2 = re.fullmatch(r"([A-Za-z]+)(\d+)", tok)
                if m2:
                    out.append((1, 0, m2.group(1).lower()))
                    out.append((0, int(m2.group(2)), ""))
                else:
                    out.append((1, 0, tok.lower()))
        return tuple(out)
    raw = str(v).strip().split("+", 1)[0]
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:-(.+))?$", raw)
    if m:
        maj, minor, patch, rest = int(m.group(1)), int(m.group(2)), int(m.group(3)), m.group(4) or ""
        if not rest:
            return (maj, minor, patch, 1, (), 0, 1, ())
        ma = re.search(r"(?:^|-)aide\.(\d+)(?:-(.+))?$", rest)
        if ma:
            base_pre_str = rest[:ma.start()].rstrip("-")
            aide_rev = int(ma.group(1))
            aide_pre_str = ma.group(2) or ""
            return (maj, minor, patch, 0 if base_pre_str else 1, pre_key(base_pre_str) if base_pre_str else (), aide_rev, 0 if aide_pre_str else 1, pre_key(aide_pre_str) if aide_pre_str else ())
        return (maj, minor, patch, 0, pre_key(rest), 0, 1, ())
    nums = [int(x) for x in re.findall(r"\d+", raw)]
    a, b, c = (nums + [0, 0, 0])[:3]
    return (a, b, c, 1, (), 0, 1, ())
cmd = args[0] if args else "box"
if cmd == "box":
    cur = (DST / "VERSION").read_text().strip() if (DST / "VERSION").exists() else ""
    # An update installs the new tools first and this script last. Until it is replaced (for example while the owner still
    # has to answer about their edit of t3-install-tools), it must not put its own older release back.
    if cur and vt(cur) > vt(PIN): print(f"OK box tools are {cur}, newer than this script's pin {PIN}: left as they are. This script is replaced when t3-install-tools is updated.")
    else: install_box(PIN)
elif cmd == "check":
    rel = latest(); tag = safe_tag(rel["tag_name"])
    cur = (DST / "VERSION").read_text().strip() if (DST / "VERSION").exists() else "none"
    print(f"installed {cur} | latest {tag} ({rel.get('published_at', '')[:10]})")
    if tag != cur:
        old = {f["dest"]: f["sha256"] for f in files("box")[1][:-1]} if (DST / "manifest.json").exists() else {}
        new = {f["dest"]: f["sha256"] for f in tools(json.loads(get(raw(tag, "manifest.json"))))}
        for p in sorted(set(old) | set(new)):
            if old.get(p) != new.get(p): print("new:" if p not in old else "removed:" if p not in new else "changed:", p)
        print("release notes:\n" + (rel.get("body") or "(none)"))
    skills(tag)
elif cmd == "update":
    need_args(args, 2, "update <tag>"); install_box(args[1])
elif cmd == "skills":
    show = pop_flag(args, "--diff")
    w = "--write" in args
    if w: args.remove("--write")
    ph = "--placeholders" in args
    if ph: args.remove("--placeholders")
    base = pop_flag(args, "--base")
    _bsrc = pop_flag(args, "--base-from"); bsrc = pathlib.Path(_bsrc).expanduser() if _bsrc is not None else None
    skills(args[1] if len(args) > 1 else latest()["tag_name"], w, show, ph, base, bsrc)
elif cmd == "sign":  # for whoever builds a bot template: seal the short copy of skill ID read from stdin, print the sealed body
    desc = pop_flag(args, "--description")
    need_args(args, 2, "sign ID [--description TEXT] < body")
    text = sys.stdin.buffer.read().decode("utf-8")
    n, d, body = front(text) if text.startswith("---") else ("", "", text)
    if desc is None and not text.startswith("---"): sys.exit("USAGE: sign ID --description TEXT < body, or sign ID < a whole SKILL.md with its header")
    sys.stdout.buffer.write((seal(args[1], d if desc is None else desc, body) + "\n").encode("utf-8"))
elif cmd == "recheck":  # right before applying a plan: was any live skill changed since the plan was made?
    need_args(args, 2, "recheck DIR [ID...]")
    out = pathlib.Path(args[1]); plan = json.loads((out / "PLAN.json").read_text("utf-8")); only = set(args[2:]); moved = []
    for e in plan["apply_in_order"] + plan["ask_the_owner"]:
        f = LIVE / safe_id(e["id"]) / "SKILL.md"
        if (only and e["id"] not in only) or "live" not in e: continue
        if not f.is_file() or digest(e["id"], norm(skill_text(f))) != e["live"]: moved.append(f)
    if not moved: print(f"OK nothing changed since this plan was made ({out})"); sys.exit(0)
    back = backup(plan["tag"], [f for f in moved if f.is_file()])
    print("CHANGED " + " ".join(f.parent.name for f in moved) + ": edited since this plan was made. Don't apply " + ("it" if len(moved) == 1 else "them") + f" from this plan; run skills {plan['tag']} --write again." + (f" Current copies backed up in {back}" if back else ""))
    sys.exit(1)
elif cmd in ("rebase", "keep"):
    need_args(args, 3, f"{cmd} ID TAG")
    sid, t = safe_id(args[1]), safe_tag(args[2]); f = SYNC / t / f"{sid}.new.json"
    try: e = json.loads(f.read_text("utf-8")); new = digest(sid, (e["name"], e["description"], e["body"].strip("\n")))
    except Exception: new = None
    st = load_state()
    if cmd == "rebase":  # after a hand-merged copy was saved: the owner's edit of this skill now sits on release t
        st[sid] = {"tag": t, "sha": new}; save_state(st); print(f"OK {sid} is now compared with {t}")
    else:  # the owner chose "keep mine" for this skill at release t
        if sid == IT: sys.exit("CANNOT_KEEP t3-install-tools: it holds the update script and its pins. Take the new one, or update and keep the edit")
        st.setdefault(sid, {})["kept"] = {"tag": t, "sha": new}; save_state(st); print(f"OK {sid} stays as the owner has it; asked again only when a release after {t} changes it")
elif cmd == "hashes":
    need_args(args, 2, "hashes <macos|linux|windows>")
    for f in files(args[1])[1]: print(f"{f['sha256']}  {f['dest']}")
elif cmd == "emit":
    need_args(args, 3, "emit <macos|linux|windows> <tools dir>")
    os_, d = args[1], args[2]
    if any(c in d for c in "'\"`$;\n"): sys.exit("tools dir must not contain quotes, $, ` or ;")
    tag, fl = files(os_); tag = safe_tag(tag); base = raw(tag, "")
    api = f"repos/{REPO}/contents/"
    if os_ == "windows":
        d = d.replace("%USERPROFILE%", "$env:USERPROFILE"); d = "$env:USERPROFILE" + d[1:] if d.startswith("~") else d
        rows = "\n".join(f"@('{f['path']}','{f['dest']}','{f['sha256']}')," for f in fl).rstrip(",")
        gh_download = f"cmd /c \"gh api `\"{api}$($x[0])?ref={tag}`\" -H `\"Accept: application/vnd.github.raw`\" > `\"$o`\"\"; if ($LASTEXITCODE) {{ throw \"DOWNLOAD_FAILED $($x[0])\" }}"
        downloads = f"""foreach ($x in $L) {{
  $o=Join-Path $T $x[1]
  {gh_download}
}}""" if GH else """$site=[Net.ServicePointManager]::FindServicePoint([Uri]$B)
$limit=$site.ConnectionLimit
try {
  $site.ConnectionLimit=[Math]::Max(4,$limit)
  for ($i=0; $i -lt $L.Count; $i+=4) {
    $clients=@()
    try {
      $jobs=foreach ($x in $L[$i..([Math]::Min($i+3,$L.Count-1))]) {
        $client=New-Object Net.WebClient
        $clients+=$client
        $client.DownloadFileTaskAsync([Uri]($B+$x[0]), (Join-Path $T $x[1]))
      }
      [Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]$jobs)
    } finally { foreach ($client in $clients) { $client.Dispose() } }
  }
} finally { $site.ConnectionLimit=$limit }"""
        print(f"""& ([scriptblock]::Create(@'
$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
$D=$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath("{d}")
$B='{base}'; $T=Join-Path $D ('.t3tots-staging-'+[guid]::NewGuid())
$L=@(
{rows}
)
try {{
  foreach ($x in $L) {{ New-Item -ItemType Directory -Force (Split-Path (Join-Path $T $x[1])) | Out-Null }}
  {downloads}
  foreach ($x in $L) {{
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $T $x[1])).Hash.ToLower() -ne $x[2]) {{ throw "HASH_MISMATCH $($x[0]) - nothing installed" }}
  }}
  foreach ($x in $L) {{ $o=Join-Path $D $x[1]; New-Item -ItemType Directory -Force (Split-Path $o) | Out-Null; Move-Item -Force -LiteralPath (Join-Path $T $x[1]) -Destination $o }}
}} finally {{ if (Test-Path -LiteralPath $T) {{ Remove-Item -Recurse -Force -LiteralPath $T }} }}
Set-Content -Encoding ascii (Join-Path $D 'VERSION') '{tag}'
try {{ $sid=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value; if ($sid) {{ icacls "$D" /inheritance:r /grant:r "*${{sid}}:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null }} }} catch {{}}
if ($L | Where-Object {{ $_[1] -eq 't3node.py' }}) {{
  $launch = Join-Path $D 't3node.py'
  $prevEap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {{
    $cfgOut = $null; $cfgRan = $false
    if (Get-Command py -ErrorAction SilentlyContinue) {{ $cfgOut = & py -3 $launch --configure 2>&1; $cfgRan = $true }}
    elseif (Get-Command python -ErrorAction SilentlyContinue) {{ $cfgOut = & python $launch --configure 2>&1; $cfgRan = $true }}
    if ($cfgRan -and $LASTEXITCODE -ne 0) {{
      Write-Output "note: t3node.py --configure exited $LASTEXITCODE (tools were still installed): $($cfgOut -join ' ')"
      $global:LASTEXITCODE = 0
    }} elseif ($cfgOut) {{ $cfgOut | ForEach-Object {{ "$_" }} }}
  }} catch {{
    Write-Output "note: t3node.py --configure skipped (tools were still installed): $($_.Exception.Message)"
  }} finally {{ $ErrorActionPreference = $prevEap }}
}}
"OK {tag}: $($L.Count) files verified in $D"
'@))""")
    else:
        d = f"\"$HOME\"'{d[1:]}'" if d.startswith("~") else f"'{d}'"
        rows = "\n".join(f"get '{f['path']}' '{f['dest']}'" + ('\nfinish_batch' if i % 4 == 0 or i == len(fl) else '')
                         for i, f in enumerate(fl, 1))
        checks = "\n".join(f"verify '{f['path']}' '{f['dest']}' '{f['sha256']}'" for f in fl)
        ex = " ".join(f'"$D/{p}"' for p in ("t3ctl", "t3listen", "t3ui") if any(f["dest"] == p for f in fl))
        mv = " ".join(f'"{f["dest"]}"' for f in fl)
        configure = 'if command -v python3 >/dev/null 2>&1; then python3 "$D/t3node.py" --configure || :; fi' if any(f["dest"] == "t3node.py" for f in fl) else ""
        dl = (f'gh api "{api}$1?ref={tag}" -H "Accept: application/vnd.github.raw" > "$T/$2" &' if GH else
              'if command -v curl >/dev/null 2>&1; then curl -fsSL --connect-timeout 20 --speed-limit 1 --speed-time 30 "$B$1" -o "$T/$2" & else wget -T 30 -t 2 -qO "$T/$2" "$B$1" & fi')
        print(f"""sh -s <<'T3TOTS_EOF'
set -eu
D={d}; B='{base}'; mkdir -p "$D"; T=$(mktemp -d "$D/.t3tots-staging-XXXXXXXX")
trap 'rm -rf "$T"' EXIT
pids=""
cancel() {{
  trap '' INT TERM HUP
  for p in $pids; do kill "$p" 2>/dev/null || :; done
  wait
  exit "$1"
}}
trap 'cancel 130' INT
trap 'cancel 143' TERM
trap 'cancel 129' HUP
if command -v sha256sum >/dev/null 2>&1; then H='sha256sum'; else H='shasum -a 256'; fi
get() {{
  mkdir -p "$T/$(dirname "$2")"
  {dl}
  pids="$pids $!"
}}
finish_batch() {{
  failed=0
  set -- $pids
  while [ "$#" -gt 0 ]; do
    wait "$1" || failed=1
    shift
    pids="$*"
  done
  [ "$failed" = 0 ] || exit 1
}}
verify() {{
  [ "$($H "$T/$2" | cut -d' ' -f1)" = "$3" ] || {{ echo "HASH_MISMATCH $1 - nothing installed"; exit 1; }}
}}
{rows}
{checks}
for f in {mv}; do mkdir -p "$D/$(dirname "$f")"; mv -f "$T/$f" "$D/$f"; done
chmod +x {ex}; echo '{tag}' > "$D/VERSION"
{configure}
echo "OK {tag}: {len(fl)} files verified in $D"
T3TOTS_EOF""")
else: print(__doc__)
