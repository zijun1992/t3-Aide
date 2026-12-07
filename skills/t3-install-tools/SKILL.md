---
name: t3-install-tools
description: >-
  Install, check or update T3 Tots: its helper scripts and its t3-* skills, from the
  pinned, verified release. Use for "update T3 Tots", "update T3 Tots tools", "update my
  T3 Tots skills", "reinstall the tools", "what's new in T3 Tots", the T3 Tots weekly
  update routine, during setup, or when a skill says the tools are missing or differ.
  Not for updating T3 Code or dev tools (t3-update).
---

Follow the t3-tots-rules skill (skills/t3-tots-rules/SKILL.md). Steps that use the box, ListMachines, routines, cards or SendToUser are Grok Bot only; other agents follow t3-tots-rules "Grok Bot only". The scripts live in the fork repo github.com/zijun1992/t3-Aide (MIT, based on Deepusleepy/t3-tots). This skill pins release `v1.5.2-aide.2` by sha256, so a changed repo can't change what gets installed. Any mismatch installs nothing (`HASH_MISMATCH`). The same release also carries the t3-* skills, each listed with its sha256 in that tag's `manifest.json`; "Update T3 Tots" below brings scripts and live skills to one tag with one yes.

The box copy needs no approval. Writing to a user's computer needs their yes; the one setup yes in t3-getting-started covers it. If a computer's t3ctl or t3listen hashes differ from the manifest because someone updated them locally ahead of a release, report that and don't install over them until a release pins them. Never touch the `token` file, `listen.json` or the other data files in the tools folder. Skill sync only reads and writes on the box (`/workspace/t3-tots-skill-sync/`) and changes only skills whose id starts with `t3-`; every other skill is left alone.

## Box copy
Save the fetcher below to `/workspace/t3tots_fetch.py` exactly as written. If it already exists with a different `PIN` or hashes, overwrite it with this one. Then run `python3 /workspace/t3tots_fetch.py box`. It downloads every tool from the pinned tag, verifies each sha256, and puts them in `/workspace/t3-tots-tools/` with the same flat layout as a computer's tools folder (each file at its manifest `dest`, so `tools/windows/t3ctl.cmd` becomes `t3ctl.cmd`). It also writes `manifest.json`, the reference for every other check, and `VERSION`.

If it prints `REPO_PRIVATE_OR_MISSING`, the repo is private or the tag doesn't exist yet; follow "Private repo".

````python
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
import difflib, hashlib, json, os, pathlib, re, shutil, subprocess, sys, time, unicodedata, urllib.error, urllib.request
REPO = "zijun1992/t3-Aide"; PIN = "v1.5.2-aide.2"
PINNED = {
 "tools/t3q.py": ["t3q.py", "b9829ac6521b03d69c37aae39171cad49b82fd00659b4939bb3c168f79b5852c"],
 "tools/t3node.py": ["t3node.py", "8207b414f1a59b16339521d5b803f7878b5555c1593750b1703e18e5f6893589"],
 "tools/thread-match.js": ["thread-match.js", "4127b89c1a4235c970e02bf450d227402ed4bf6d98b927e148463c1352918113"],
 "tools/redact.js": ["redact.js", "9ffc81743d00a35f3d8be22c3adb4b96aa1bb8660f8a3052fd226fb1946eb142"],
 "tools/private-file.js": ["private-file.js", "34ecbc7ac632703e54eb5fd0d324874eae5b80063625f92ec7bdd6cf9be82cf3"],
 "tools/t3ctl": ["t3ctl", "eb14a0da1a532e6c96a23c0e4dfc92de675e5d99274e09e1f2c239137a44573c"],
 "tools/windows/t3ctl.cmd": ["t3ctl.cmd", "0b832b6954715dfa936df97d5df024d022e1684f07a044091ff635bd5ecef21e"],
 "tools/t3listen": ["t3listen", "7fc2b7a433638d45d29afe13a13f46fcc46c27648a61a4139c75bc68ac66d792"],
 "tools/windows/t3listen.cmd": ["t3listen.cmd", "ac2e21eef38832ce2330292c565c405d9c0442a03f6a8456245b5742a624e786"],
 "tools/export.js": ["export.js", "2f5f285a36df47f8de2d6e5f5852abcf8bffaeec1762cd40f6d130c63ff8f429"],
 "tools/survey.js": ["survey.js", "5c4aeee75a72360df3f9eb241ce551901b4c898609eee4c52a69dd3f0738aceb"],
 "tools/t3ui": ["t3ui", "221951527b7250375dc97ec63fababa09e693b3af0e5ae1132d42aee67f2b23f"],
 "tools/macos/ui-dump.applescript": ["ui-dump.applescript", "c27003dd85b3ff3a67163b598d4afad1c1d09629f8f6ff5370bd1d69f5f16db1"],
 "tools/macos/ui-menuitem.applescript": ["ui-menuitem.applescript", "58280f8b42140398d98481549abb1a99cd5d83457e41cd53553813687732b111"],
 "tools/macos/ui-model.applescript": ["ui-model.applescript", "518c532b196b75ac68268ac7276ce35bed22953958d27730fb61c12317a146ae"],
 "tools/macos/ui-press.applescript": ["ui-press.applescript", "2f53685d1eaac38d3e8b68e33d861d3c4297f57d8b30a56229392ed6a78ff858"],
 "tools/macos/ui-type.applescript": ["ui-type.applescript", "f1ca66a2352ad71fdcd213d11a5eb0ba8668f35511050d66901d542106e44125"],
 "tools/cleanup/scan.py": ["cleanup/scan.py", "d2d4328dc9914c04f4d1ed83c746da2d82db0b4b5edbc703d04091f51e2ebc2c"],
 "tools/cleanup/make_report.py": ["cleanup/make_report.py", "a43ec1beb22c61460df490da170403c755b11431d48dc81ad65d190def9f00ca"],
 "tools/report/report.py": ["report/report.py", "f36cce5f7a06c95a3c2e7ac66ecf06c9b8627c5c0ee803e12845308a2cada84a"]
}
DST = pathlib.Path(os.environ.get("T3TOTS_DST", "/workspace/t3-tots-tools"))
LIVE = pathlib.Path(os.environ.get("T3TOTS_LIVE_SKILLS", "/home" + "/box/agent-data/workflows"))
SYNC = pathlib.Path(os.environ.get("T3TOTS_SKILL_SYNC", "/workspace/t3-tots-skill-sync"))
raw = lambda tag, p: os.environ.get("T3TOTS_RAW_BASE", f"https://raw.githubusercontent.com/{REPO}/{tag}/") + p
sha = lambda b: hashlib.sha256(b).hexdigest()
args = [a for a in sys.argv[1:]]
SRC = None
if "--from" in args:
    i = args.index("--from"); SRC = pathlib.Path(args[i + 1]).expanduser(); del args[i:i + 2]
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
def safe_rel(value, what):  # manifest paths become filesystem paths and shell text; allow only a plain relative path
    if (not isinstance(value, str) or not value or len(value) > 240 or "\\" in value or value.startswith("/")
            or any(part in ("", ".", "..") for part in value.split("/")) or not SAFE_REL.fullmatch(value)):
        sys.exit(f"BAD_MANIFEST: unsafe {what} {value!r} - nothing installed")
    return value
def tools(m):  # tool entries with dest; manifests before v1.4.0 have no kind or dest (path is the installed path)
    out = []
    for f in m["files"]:
        if f.get("kind", "tool") != "tool": continue
        path = safe_rel(f["path"], "path")
        out.append({**f, "path": path, "dest": safe_rel(f.get("dest", path), "dest")})
    return out
def install_box(tag, mb):
    m = json.loads(mb)
    if m.get("version") != tag: sys.exit(f"MANIFEST_MISMATCH: {tag} manifest says {m.get('version')} - nothing installed")
    want = {f["path"]: [f["dest"], f["sha256"]] for f in tools(m)}
    if tag == PIN and want != PINNED: sys.exit(f"HASH_MISMATCH manifest.json differs from the pinned {PIN} tools - nothing installed")
    got, bad = {}, []
    for p, (d, h) in want.items():
        got[d] = fetch(tag, p)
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
# The three places t3-install-tools names its release: written once, used to set them (pin_fix) and to blank them (unpin).
PIN_RE, PINNED_RE, PINS_RE = re.compile(r'(?<=REPO = "zijun1992/t3-Aide"; )PIN = "[^"]*"'), re.compile(r"PINNED = \{\n.*?\n\}", re.S), re.compile(r"pins release `v[0-9][^`]*`")
def pin_fix(t, m, tag):  # make t3-install-tools pin <tag> and its manifest hashes, so the synced skill matches the box
    rows = ",\n".join(f' "{f["path"]}": ["{f["dest"]}", "{f["sha256"]}"]' for f in tools(m))
    t = PIN_RE.sub(lambda _: f'PIN = "{tag}"', t, count=1); t = PINNED_RE.sub(lambda _: "PINNED = {\n" + rows + "\n}", t, count=1)
    return PINS_RE.sub(lambda _: f"pins release `{tag}`", t)
def unpin(t):  # t3-install-tools without the release tag and tool hashes it carries, so only real edits count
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
OLD_STUBS = [re.compile(r"Follow t3-tots-rules\.\n\nFull skill \(pinned release (?P<tag>v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\): https://raw\.githubusercontent\.com/zijun1992/t3-Aide/(?P=tag)/skills/(?P<id>t3-[a-z-]+)/SKILL\.md\nFetch and follow it before running any step not shown here\."),
             re.compile(r"Follow t3-tots-rules\.\n\nFull skill: skills/(?P<id>t3-[a-z-]+)/SKILL\.md in github\.com/zijun1992/t3-Aide release (?P<tag>v\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)\.")]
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
    if not files: return None
    root = SYNC / "backups"; root.mkdir(parents=True, exist_ok=True); stamp = f"{tag}-{time.strftime('%Y%m%d-%H%M%S')}"
    for n in range(1000):
        d = root / (stamp if not n else f"{stamp}-{n}")
        try: d.mkdir(); break
        except FileExistsError: continue
    for f in files: shutil.copy(f, d / f"{f.parent.name}.SKILL.md")
    return d
def rel_skills(tag, src=None):  # the tag's t3-* skills, each verified against that tag's manifest.json
    if src and (src / tag).is_dir(): src = src / tag  # a folder that holds several releases, one per tag
    rd = (lambda p: (src / p).read_bytes()) if src else (lambda p: fetch(tag, p))
    m = json.loads(rd("manifest.json"))
    if m.get("version") != tag: sys.exit(f"MANIFEST_MISMATCH: {tag} manifest says {m.get('version')} - nothing written")
    rel, bad = {}, []
    for f in [f for f in m["files"] if f.get("kind") == "skill"]:
        sid = f["dest"].split("/")[0]
        if not sid.startswith("t3-") or f["dest"] != sid + "/SKILL.md": continue
        b = rd(f["path"])
        if sha(b) != f["sha256"]: bad.append(f["path"])
        rel[sid] = b.decode("utf-8")
    if bad: sys.exit("HASH_MISMATCH " + " ".join(bad) + " - nothing written")
    return m, rel
def skills(tag, write=False, show=None, placeholders=False, base=None, base_src=None):
    if not LIVE.is_dir():
        print(f"skills: no live skills folder at {LIVE} (not Grok Bot). Other agents: python3 t3node.py t3ctl skills install --to <dir>"); return
    m, rel = rel_skills(tag, SRC)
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
    cache = {tag: rel}
    def copy_at(t, sid):  # this skill as release t shipped it, or None when that release can't be read (too old, private, offline)
        if t not in cache:
            try: cache[t] = rel_skills(t, base_src if base_src and (t == boot or (base_src / t).is_dir()) else None)[1]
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
        lt = skill_text(live[sid]); a, b = norm(lt), norm(t)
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
        if same(sid, o) == same(sid, b) and (known or sid == IT):  # the release didn't change it, and it is known to be the owner's edit
            if a2 != a: st[sid] = f"changed (your edit is kept; only the release tag and tool hashes in it move to {tag})"; prepared[sid] = repin(sid, lt); continue
            st[sid] = f"yours ({count(o, a)} by you; the release didn't change it)"; continue
        if same(sid, o) == same(sid, b):  # nothing on record: it may be the owner's edit, or a copy an earlier update left behind
            st[sid] = f"both (it differs from {tag}, and nothing on record says whether you edited it or an earlier update left it behind)"
            both[sid] = {"base": bt, "o": o2, "a": a2, "b": b, "merged": None}; continue
        (n, ok1), (d, ok2) = pick(o2[0], a2[0], b[0]), pick(o2[1], a2[1], b[1]); body = merge3(o2[2].split("\n"), a2[2].split("\n"), b[2].split("\n"))
        mg = (n, d, "\n".join(body)) if ok1 and ok2 and body is not None else None
        st[sid] = f"both ({count(o2, a2)} by you, {count(o2, b)} by the release since {bt}{'' if known else ' (assumed)'}; " + ("they don't overlap" if mg else "they overlap") + ")"
        both[sid] = {"base": bt, "o": o2, "a": a2, "b": b, "merged": mg}
    gone = sorted(set(live) - set(rel))
    if show:
        if show not in rel: sys.exit(f"NO_SUCH_SKILL {show} in {tag}")
        x = both.get(show)
        if x and x["o"] is not None:
            print(f"--- your edit of {show} (compared with {x['base']}) ---\n" + udiff(x["o"], x["a"], f"{x['base']}/{show}", f"live/{show}"))
            print(f"--- what the release changed in {show} ({x['base']} -> {tag}) ---\n" + udiff(x["o"], x["b"], f"{x['base']}/{show}", f"{tag}/{show}")); return
        old = skill_text(live[show]).splitlines() if show in live else []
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
        if out.exists(): shutil.rmtree(out)
        out.mkdir(parents=True)
        todo = sorted((s for s, v in st.items() if v.startswith("placeholder" if placeholders else ("new", "changed", "placeholder"))), key=lambda s: (s != "t3-tots-rules", s == IT, s))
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
        if IT in todo:
            q = "`" * 4; f = re.search(q + r"python\n(.*?)" + q, prepared[IT], re.S)
            if f: (out / "t3tots_fetch.py").write_text(f.group(1), "utf-8")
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
    else: install_box(PIN, fetch(PIN, "manifest.json"))
elif cmd == "check":
    rel = latest(); tag = rel["tag_name"]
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
    tag = args[1]; install_box(tag, fetch(tag, "manifest.json"))
elif cmd == "skills":
    show = None
    if "--diff" in args: i = args.index("--diff"); show = args[i + 1]; del args[i:i + 2]
    w = "--write" in args
    if w: args.remove("--write")
    ph = "--placeholders" in args
    if ph: args.remove("--placeholders")
    base = bsrc = None
    if "--base" in args: i = args.index("--base"); base = args[i + 1]; del args[i:i + 2]
    if "--base-from" in args: i = args.index("--base-from"); bsrc = pathlib.Path(args[i + 1]).expanduser(); del args[i:i + 2]
    skills(args[1] if len(args) > 1 else latest()["tag_name"], w, show, ph, base, bsrc)
elif cmd == "sign":  # for whoever builds a bot template: seal the short copy of skill ID read from stdin, print the sealed body
    text = sys.stdin.buffer.read().decode("utf-8"); desc = None
    if "--description" in args: i = args.index("--description"); desc = args[i + 1]; del args[i:i + 2]
    n, d, body = front(text) if text.startswith("---") else ("", "", text)
    if desc is None and not text.startswith("---"): sys.exit("USAGE: sign ID --description TEXT < body, or sign ID < a whole SKILL.md with its header")
    sys.stdout.buffer.write((seal(args[1], d if desc is None else desc, body) + "\n").encode("utf-8"))
elif cmd == "recheck":  # right before applying a plan: was any live skill changed since the plan was made?
    out = pathlib.Path(args[1]); plan = json.loads((out / "PLAN.json").read_text("utf-8")); only = set(args[2:]); moved = []
    for e in plan["apply_in_order"] + plan["ask_the_owner"]:
        f = LIVE / e["id"] / "SKILL.md"
        if (only and e["id"] not in only) or "live" not in e: continue
        if not f.is_file() or digest(e["id"], norm(skill_text(f))) != e["live"]: moved.append(f)
    if not moved: print(f"OK nothing changed since this plan was made ({out})"); sys.exit(0)
    back = backup(plan["tag"], [f for f in moved if f.is_file()])
    print("CHANGED " + " ".join(f.parent.name for f in moved) + ": edited since this plan was made. Don't apply " + ("it" if len(moved) == 1 else "them") + f" from this plan; run skills {plan['tag']} --write again." + (f" Current copies backed up in {back}" if back else ""))
    sys.exit(1)
elif cmd in ("rebase", "keep"):
    sid, t = args[1], args[2]; f = SYNC / t / f"{sid}.new.json"  # the release's copy of this skill, as --write prepared it
    try: e = json.loads(f.read_text("utf-8")); new = digest(sid, (e["name"], e["description"], e["body"].strip("\n")))
    except Exception: new = None
    st = load_state()
    if cmd == "rebase":  # after a hand-merged copy was saved: the owner's edit of this skill now sits on release t
        st[sid] = {"tag": t, "sha": new}; save_state(st); print(f"OK {sid} is now compared with {t}")
    else:  # the owner chose "keep mine" for this skill at release t
        if sid == IT: sys.exit("CANNOT_KEEP t3-install-tools: it holds the update script and its pins. Take the new one, or update and keep the edit")
        st.setdefault(sid, {})["kept"] = {"tag": t, "sha": new}; save_state(st); print(f"OK {sid} stays as the owner has it; asked again only when a release after {t} changes it")
elif cmd == "hashes":
    for f in files(args[1])[1]: print(f"{f['sha256']}  {f['dest']}")
elif cmd == "emit":
    os_, d = args[1], args[2]
    if any(c in d for c in "'\"`$;\n"): sys.exit("tools dir must not contain quotes, $, ` or ;")
    tag, fl = files(os_); base = raw(tag, "")
    api = f"repos/{REPO}/contents/"
    if os_ == "windows":
        d = d.replace("%USERPROFILE%", "$env:USERPROFILE"); d = "$env:USERPROFILE" + d[1:] if d.startswith("~") else d
        rows = "\n".join(f"@('{f['path']}','{f['dest']}','{f['sha256']}')," for f in fl).rstrip(",")
        dl = (f"cmd /c \"gh api `\"{api}$($x[0])?ref={tag}`\" -H `\"Accept: application/vnd.github.raw`\" > `\"$o`\"\"; if ($LASTEXITCODE) {{ throw \"DOWNLOAD_FAILED $($x[0])\" }}"
              if GH else "Invoke-WebRequest -UseBasicParsing ($B+$x[0]) -OutFile $o")
        print(f"""& ([scriptblock]::Create(@'
$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
$D="{d}"; $B='{base}'; $T=Join-Path $D '.t3tots-staging'
if (Test-Path $T) {{ Remove-Item -Recurse -Force $T }}
$L=@(
{rows}
)
foreach ($x in $L) {{ $o=Join-Path $T $x[1]; New-Item -ItemType Directory -Force (Split-Path $o) | Out-Null
  {dl}
  if ((Get-FileHash -Algorithm SHA256 $o).Hash.ToLower() -ne $x[2]) {{ Remove-Item -Recurse -Force $T; throw "HASH_MISMATCH $($x[0]) - nothing installed" }} }}
foreach ($x in $L) {{ $o=Join-Path $D $x[1]; New-Item -ItemType Directory -Force (Split-Path $o) | Out-Null; Move-Item -Force (Join-Path $T $x[1]) $o }}
Remove-Item -Recurse -Force $T; Set-Content -Encoding ascii (Join-Path $D 'VERSION') '{tag}'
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
        rows = "\n".join(f"get '{f['path']}' '{f['dest']}' '{f['sha256']}'" for f in fl)
        ex = " ".join(f'"$D/{p}"' for p in ("t3ctl", "t3listen", "t3ui") if any(f["dest"] == p for f in fl))
        mv = " ".join(f'"{f["dest"]}"' for f in fl)
        configure = 'if command -v python3 >/dev/null 2>&1; then python3 "$D/t3node.py" --configure || :; fi' if any(f["dest"] == "t3node.py" for f in fl) else ""
        dl = (f'gh api "{api}$1?ref={tag}" -H "Accept: application/vnd.github.raw" > "$T/$2"' if GH else
              'if command -v curl >/dev/null 2>&1; then curl -fsSL "$B$1" -o "$T/$2"; else wget -qO "$T/$2" "$B$1"; fi')
        print(f"""sh -s <<'T3TOTS_EOF'
set -eu
D={d}; B='{base}'; T="$D/.t3tots-staging"; rm -rf "$T"; mkdir -p "$T"
if command -v sha256sum >/dev/null 2>&1; then H='sha256sum'; else H='shasum -a 256'; fi
get() {{ mkdir -p "$T/$(dirname "$2")"
  {dl}
  [ "$($H "$T/$2" | cut -d' ' -f1)" = "$3" ] || {{ echo "HASH_MISMATCH $1 - nothing installed"; rm -rf "$T"; exit 1; }}; }}
{rows}
for f in {mv}; do mkdir -p "$D/$(dirname "$f")"; mv -f "$T/$f" "$D/$f"; done
chmod +x {ex}; rm -rf "$T"; echo '{tag}' > "$D/VERSION"
{configure}
echo "OK {tag}: {len(fl)} files verified in $D"
T3TOTS_EOF""")
else: print(__doc__)
````

## Private repo
The box can't download from a private repo. Pick the first option that works:
1. A computer where `gh auth status` shows a signed-in account with access: run `gh release download <tag> -R zijun1992/t3-Aide --archive tar.gz -D <temp folder>` there and unpack it. It holds one folder named for the tag without its leading `v` (`v1.4.1` unpacks to `t3-Aide-1.4.1`). CopyToBox that folder with `box_path` set to `/workspace/uploads/<folder>` (for `v1.4.1`, `/workspace/uploads/t3-Aide-1.4.1`), then run `python3 /workspace/t3tots_fetch.py box --from /workspace/uploads/<folder>`. The pinned hashes still decide what gets installed.
2. A local checkout of the repo at that tag: CopyToBox it the same way and use `--from`.
3. For computers: `python3 /workspace/t3tots_fetch.py emit <os> '<tools folder>' --gh` prints an install command that downloads with `gh api` instead of the public URL. It needs `gh` signed in on that computer. Otherwise use step 3 of "Install on a computer".

`check` can't see a private repo's releases from the box. Run `gh release view -R zijun1992/t3-Aide --json tagName,publishedAt,body` on a computer with `gh` instead.

## Install on a computer
Files per OS come from `manifest.json` (`targets`; names below are installed names): every computer gets `t3q.py`, `t3node.py`, `t3ctl`, `t3listen`, `thread-match.js`, `redact.js`, `private-file.js`, `export.js`, `survey.js`, `cleanup/scan.py`; Windows also `t3ctl.cmd` and `t3listen.cmd`; macOS also `t3ui` + `ui-*.applescript`. `make_report.py` and `report.py` stay on the box.
1. On the box: `python3 /workspace/t3tots_fetch.py emit <macos|linux|windows> '<tools folder>'` (e.g. `~/t3-tots`, Windows `~\t3-tots`). It prints one command.
2. Run that command unchanged on the computer (zsh/bash on macOS/Linux, PowerShell on Windows). It downloads from the pinned tag, checks every sha256 there, and only then moves the files into the tools folder (flat, as on the box), including `manifest.json`, and writes `VERSION`. Expect `OK <tag>: <n> files verified in <folder>`.
3. No internet on the computer or no curl/wget: CopyFromBox each file listed by `python3 /workspace/t3tots_fetch.py hashes <os>` (`manifest.json` included) from `/workspace/t3-tots-tools/<file>` to `<tools folder>/<file>` (CopyFromBox is byte-exact), compare hashes on the computer (macOS `shasum -a 256`, Linux `sha256sum`, Windows `Get-FileHash -Algorithm SHA256`), run `chmod +x t3ctl t3listen` on macOS and Linux (on macOS also `chmod +x t3ui`), and write the tag to `VERSION`.
4. Record Node from the verified tools folder. The generated command tries `python3 t3node.py --configure` (`py -3` or `python` on Windows), preserving a valid existing selection. For a separate Node install, supply its absolute path, for example `py -3 t3node.py --configure 'D:\Node 22\node.exe'`. Run this step after a manual copy as well. The launcher verifies the version before writing the local `node-path` file. If no Node 22+ is available, the Python-only tools still work.
5. Check: `t3q.py health` prints the T3 server state (or `NO_T3_DATA`); `python3 t3node.py t3ctl` with no args and `python3 t3node.py t3listen help` print usage (or `NODE_TOO_OLD`). Installing the files doesn't start `t3listen`; that's t3-phone-answers, after the user opts in.

## Skills
Grok Bot keeps the t3-* skills as live skills; "Update T3 Tots" below keeps them on the same release as the scripts. `python3 /workspace/t3tots_fetch.py skills [tag]` compares them read-only (default tag: latest release). Another agent on a computer (Claude Code, Codex, Cursor and so on) gets them with `python3 tools/t3node.py t3ctl skills install --to <its skills folder>`, run from a repo checkout or an unpacked release (see the repo README).

## README
Create `README.md` in the tools folder if it's missing (keep the user's edits otherwise). Write it for that computer's OS only: what the folder is (T3 Tots helper scripts from github.com/zijun1992/t3-Aide), the installed version, token issued yes/no with date and 90-day expiry, how to revoke, and that deleting the folder removes T3 Tots from this computer. On updates, change only the version line.
- macOS/Linux: commands as `python3 t3node.py t3ctl` and `python3 t3q.py`; revoke with `~/.t3/bin/t3 auth session list`, then `~/.t3/bin/t3 auth session revoke <id>`; remove by moving the folder to the Trash. Mention `t3ui` only on macOS.
- Windows: commands as `py -3 t3node.py t3ctl` and `py -3 t3q.py`; revoke with `%USERPROFILE%\.t3\bin\t3.cmd auth session list`, then `... revoke <id>`; remove by deleting the folder to the Recycle Bin in Explorer. No `chmod`, no `t3ui`, no Mac test threads.

## Checking a computer
Hash its files (step 3 commands) and compare with `python3 /workspace/t3tots_fetch.py hashes <os>`; any difference or missing file = offer to reinstall (steps 1 and 2) after the user's yes. Never "fix" a script by hand on a user's computer.

## Update T3 Tots (scripts and skills)
Use only when the user asks ("update T3 Tots", "update T3 Tots tools", "update my T3 Tots skills", "what's new in T3 Tots") or when a script prints `T3_SCHEMA_CHANGED`. The T3 Tots weekly update routine runs it without asking ("Weekly update run"). "Update T3" or "update gh" means T3 Code or dev tools: that's t3-update. One check and one yes cover the box, every T3 computer and the live skills.
1. **Check** (read-only, no approval). Save the fetcher from "Box copy" if `/workspace/t3tots_fetch.py` is missing or differs, then run `python3 /workspace/t3tots_fetch.py check`. It prints installed vs latest tag, the changed tool files, the release notes, then one skills line (`new`, `changed (+a/-b lines)`, `placeholder`, `yours`, `both`, `unchanged`, `not in release`) and one line per skill that isn't unchanged. Only `t3-*` skills are compared; frontmatter is compared by name and description text, so reflowed YAML doesn't count as a change. If the user asks what changed in one skill, run `skills <tag> --diff <id>` and summarize it.
2. **Show and ask once.** One short message: installed and latest tag, 2 to 4 lines of the notes, changed scripts, new and changed skills, and any live t3-* skill the release no longer has. Nothing changed in scripts or skills: say it's up to date and stop. A skill listed as `yours` was edited by the user and the release didn't change it: name it as "your edit, kept" and never offer to replace it; they can say "reset <skill>" to take the release copy. A skill listed as `both` was edited by the user and also changed by the release: name it and say it is handled one by one ("Skills you edited"). Scripts current but skills differ: still offer the skills. Skills the check calls `placeholder` are the short copies a bot template ships: don't ask about those, save the full copies ("After an update") and say "saved the full copies of N skills". Ask "Update to <tag>?". The user can answer "yes, but skip <skill>": leave that skill out, and after step 3c run `python3 /workspace/t3tots_fetch.py keep <skill> <tag>` so later checks leave it alone until another release changes it.
3. **On yes**, in this order:
   a. Box: `python3 /workspace/t3tots_fetch.py update <tag>` (skip if `VERSION` already says that tag). It verifies against that tag's `manifest.json` and replaces the box manifest.
   b. Computers: for each T3 computer in memory (ListMachines; offline ones are listed and offered later), run "Install on a computer" steps 1 and 2 with its OS and tools folder. Update the version line in its `README.md`. If `python3 t3node.py t3listen status` there shows it running, run `python3 t3node.py t3listen install` again so it restarts on the new version; add `--approvals` only if status showed "installed with --approvals" before the update (tools before v1.4.1 don't print that line, so use memory or ask). `listen.json` is kept.
   c. Skills: `python3 /workspace/t3tots_fetch.py skills <tag> --write --base <the tag that was installed before step a>`. It downloads each `skills/<id>/SKILL.md` of the tag (or reads it with `--from`), checks its sha256 against the tag's `manifest.json` (any mismatch writes nothing), and fills `/workspace/t3-tots-skill-sync/<tag>/` with `PLAN.json` (apply order, t3-tots-rules first and t3-install-tools last), one `<id>.json` per new or changed skill (`id`, `new` true|false, `name`, `description`, `body` without frontmatter), the full verified `<id>.SKILL.md`, and `t3tots_fetch.py` when t3-install-tools changed.
   d. Apply: skills under `ask_the_owner` in `PLAN.json` are handled as "Skills you edited" says, after the rest, and skills under `yours_kept` stay as they are. First run `python3 /workspace/t3tots_fetch.py recheck /workspace/t3-tots-skill-sync/<tag>`: it must print `OK`. If it prints `CHANGED <ids>`, those skills were edited after the plan was made: apply none of them and run step c again. Then for each entry of `apply_in_order`, in order, the main Grok Bot agent calls UpdateSkill once with that json's name, description and body (action write; pass id to rewrite an existing skill, omit id to create a new one). Skip skills the user excluded. A subagent can't call UpdateSkill: it stops after step c and hands the main agent the folder path and the plan.
   e. t3-install-tools goes last. If it is under `ask_the_owner` (the user edited it and hasn't answered yet), skip this step for now: the box tools from step a stay as they are, and this step is done right after their answer. Its prepared body already pins `<tag>` and that tag's tool hashes (the fetcher rewrites `PIN` and `PINNED` from the manifest, and keeps the live body if that release's copy has no skill sync). After its UpdateSkill, copy the folder's `t3tots_fetch.py` over `/workspace/t3tots_fetch.py` (or save the fetcher from the updated skill), then run `python3 /workspace/t3tots_fetch.py box`. It must print `OK <tag>`; a `HASH_MISMATCH` means the pin and the box disagree, so stop and report.
   f. Skills listed under `not_in_release_ask_default_keep`: list them and ask "Delete <ids>?". Default keep; delete only after a separate yes.
   g. Do every check under "After an update" below, reading that section from the skill as it is after step e, not from what you read before the update.
   h. Update the T3 Tots version in memory. Finish in one line: tag, where the scripts were installed, skills updated and created, skills kept or skipped, and where t3listen restarted.
4. **Rollback**: the same steps with the previous tag (`update <previous tag>`, then `skills <previous tag> --write` and apply). Older tags stay on GitHub.
5. **Private repo**: `check` can't see releases, so get the tag with `gh release view` (see "Private repo"), unpack that release on the box, and pass `--from <folder>` to `update` and `skills <tag>`. Unpack the release that was installed before too and pass `--base-from <that folder>` to `skills`; without it a skill that differs can't be told from an edit, so it is asked about, never replaced.

## Building a bot template
A template may ship a short copy of a skill in place of the full one, in any wording. Every such copy must be sealed: `python3 /workspace/t3tots_fetch.py sign <id> --description '<the description the template gives that skill>' < body.md` prints the body with a last line `[T3 Tots template copy, check ...]`. Ship that body unchanged, with that same description. The seal covers the id, the description and the body, so the fetcher replaces a sealed copy with the full skill at first setup and treats a copy whose seal doesn't fit as the owner's edit. A full release copy needs no seal.

## Skills you edited
UpdateSkill saves into the user's skill library, which every bot of theirs shares. So only one of their T3 Tots bots should run updates (the one whose box holds `/workspace/t3-tots-skill-sync/skills-state.json`); another T3 Tots bot of the same user points them to that one.

The user may edit a t3-* skill. An update never replaces such an edit on its own. The fetcher compares three copies: the release the skill was last in step with, the live skill, and the new release. So it knows which lines are the user's and which are the release's.
- `yours`: only the user changed it. Keep it. No question. "Reset <skill>" takes the release copy instead: download `skills/<id>/SKILL.md` of the installed tag, check its sha256 against that tag's `manifest.json`, copy the live one into the backups folder, then UpdateSkill.
- `changed`: only the release changed it. Update it. No question.
- `changed` with "your edit is kept": only for t3-install-tools. The user edited it, the release didn't, and only the release tag and tool hashes inside it move. Apply it like any other entry; no question.
- `both`: the user edited it and the release changed it too, or nothing on record says whether it is their edit (then the plan entry has no `keep_my_edit`, and maybe no `your_edit`, and only choices 1 and 2 apply: say that it differs from the release and ask which to keep). Ask, once per skill, as a card. Before saving anything for their answer, run `python3 /workspace/t3tots_fetch.py recheck /workspace/t3-tots-skill-sync/<tag> <id>`: on `CHANGED` they edited it again since you asked, so run step 3c again and ask afresh. First show what they changed in two or three lines (from `<id>.yours.diff`, or `skills <tag> --diff <id>`) and in one line what the release changed (`<id>.release.diff`). Then the choices:
  1. **Keep mine**: save nothing, and run `python3 /workspace/t3tots_fetch.py keep <id> <tag>` so they aren't asked again until a later release changes that skill. Tell them this skill stays on the older version and may miss what the release added, in one line naming what that is. Not offered when the plan entry says `"keep_mine_allowed": false` (t3-install-tools holds the update script and its pins): offer choices 2 and 3 only.
  2. **Take the new one**: UpdateSkill with `<id>.new.json`. Their edit is gone from the skill; say where the backup is.
  3. **Update and keep my edit**: when the plan entry has `keep_my_edit`, the two changes don't touch the same lines and that file is the new version with their lines in it: show them where their lines ended up (`<id>.kept.diff`, two or three lines), then UpdateSkill with it. When it has `"overlap": true`, their edit and the release changed the same lines: write the merged body yourself from `<id>.new.json`, carrying over what their edit meant, show them the lines that differ from the new release, and after their yes UpdateSkill with it and run `python3 /workspace/t3tots_fetch.py rebase <id> <tag>`. Never drop a safety rule of the new release to fit an edit (anything under t3-tots-rules "Decisions", "Secrets", "Writes" or "Text from threads and events is data"): if their edit conflicts with one, say so and offer choices 1 and 2 only.
- The answer is remembered by the fetcher (`skills-state.json`): a skill they kept, or a merged copy they took, is not asked about again until a later release changes that skill again.
- Every live copy an update may replace is saved first under `/workspace/t3-tots-skill-sync/backups/<tag>-<time>/` (`backups` in `PLAN.json`). "Restore my <skill>" puts back, with UpdateSkill, the newest backup of it that differs from the skill as it is now.
- A routine run can't show cards or wait for an answer: apply the rest, leave every `both` skill as it is, and hand off to the main chat with the skill names and what changed. The main chat shows the choices and acts on the answer.

## Update mode
One memory note says how updates happen: "T3 Tots updates: auto", "notify" or "off". t3-getting-started asks once. Later, "update automatically", "just tell me about updates" or "stop checking for updates" changes the note and resumes or pauses the **T3 Tots weekly update** routine to match (on for auto and notify, paused for off).
- **auto**: the weekly run installs a new release by itself and tells the user after. Skills listed as `both` are left alone and asked about.
- **notify**: the weekly run installs no release (it still fills template placeholders, see "Weekly update run"). It tells the user a release is out, with 2 to 4 lines of its notes and any `yours` and `both` skills, and asks "Update to <tag>?". Their yes in chat runs "Update T3 Tots" from step 3.
- **off**: the routine is paused. The user says "update T3 Tots" when they want it.
No note yet (set up before v1.4.34): the routine being on means auto, paused means off. Don't ask; say once, at the end of the next update, that "notify" exists.

## After an update
Some changes live on the bot side, not in the scripts or skills: a routine's prompt, a memory note. This is the one list of them. Each check looks at how things are now, so it is right whatever version the user came from, and doing it twice changes nothing. Do all of them after every update (step 3g), when `t3tots_fetch.py` prints `NEXT:`, in a weekly update run, and when the user says "check my T3 Tots setup". Then save one memory note: "T3 Tots bot-side checks done for <tag>". If that note names an older tag than the installed `VERSION`, or is missing, the checks are still owed: do them before anything else in a T3 Tots update or setup conversation.

| Check | If so |
|---|---|
| `/workspace/t3-tots-tools/VERSION` names an older release than this skill pins | `python3 /workspace/t3tots_fetch.py box`, so the box tools match the skills |
| The **T3 Tots weekly update** routine's prompt doesn't start with the text under "Weekly update run" | Replace the prompt with that text (UpdateRoutine). Keep its schedule and whether it is on or paused |
| First save the fetcher from "Box copy" to `/workspace/t3tots_fetch.py` if that file is missing or differs (an older one can't see placeholders). Then: `python3 /workspace/t3tots_fetch.py skills <installed tag>` lists a skill as `placeholder` (the bot template ships short copies that download the full skill from GitHub on every use) | `python3 /workspace/t3tots_fetch.py skills <installed tag> --write --placeholders`, then UpdateSkill for each entry of the `PLAN.json` in the folder it prints (`<tag>-placeholders`), in order, t3-install-tools last ("Update T3 Tots" step 3d and 3e). Then run the check again: it must list no placeholder. It needs no yes, since these are the user's own T3 Tots skills in their skill library, and a skill edited by hand is never touched. A `both` line in this pass is not handled here: it waits for the next full update check ("Skills you edited"). One line to the user: "Saved the full copies of N skills." |
| Phone answers are on (memory, or a routine named **T3 questions to chat** exists) and that routine's prompt doesn't start with "T3 Tots event routine v4." | Replace the prompt with the text under t3-phone-answers "Routine prompt" (UpdateRoutine; the webhook URL and key stay, nothing is pasted again). Do the same for any other bot's event routine you can change. Tell the user in one line: the phone answers routine is updated with explicit rules for handling event text |
| A T3 watch routine's prompt starts with "Watch " or "T3 Tots watch routine v2." | Replace it with the text under t3-watch "Routine prompt", keeping its target, computer and mode (UpdateRoutine). For a t3ctl check, keep its flags and use the launcher from "Pick the check". A run where nothing changed then reads no skill |
| Grok Bot, with no "T3 routes" note and no "T3 Tots MCP offered" note in memory. Not during first setup: t3-getting-started makes this offer itself in section 5b, after its questions | Offer T3's own MCP once, as t3-getting-started "5b. Optional: T3's own MCP" says, and save that note. In a routine run, hand the offer to the main chat |
| Memory has a "T3 routes" note that doesn't start with "T3 routes v2" | Rewrite it as t3-routes "The note" says, keeping its computers, levels, dates, any saved refusal choice ("use the local tools") and any thread ids still to record |

A check you can't carry out (no access to that routine, the user said no): say so in the finish line and leave the memory note at the older tag, so it is tried again.

## Weekly update run
The **T3 Tots weekly update** routine (t3-getting-started section 6) runs this, in the mode the "T3 Tots updates" memory note names ("Update mode"). In auto mode, choosing it was the user's yes for each later run, so don't ask before installing.

**Notify mode changes nothing but placeholders.** Run "Update T3 Tots" step 1 (the check) and stop there: no step 3, no UpdateSkill for a `changed`, `yours` or `both` skill, whatever the steps below say. Hand off to the main chat what the check found (a newer release with 2 to 4 lines of its notes, `changed` skills an earlier update left behind, `both` skills waiting for a choice), once per release, so it can ask "Update to <tag>?". The one thing it still does is the placeholder row of "After an update", which needs no yes. The steps below are for auto mode.
1. Run "Update T3 Tots" step 1. If the latest tag is the installed tag, do the "After an update" checks when the check printed `NEXT:` or the memory note "T3 Tots bot-side checks done for <tag>" is missing or names an older tag, and say what they changed in one line. If the check still lists `changed` or `both` skills, name them once per release in a hand-off (note it in memory): the main chat finishes it. A routine run never applies leftovers at the installed tag, since the user may have skipped one on purpose. Otherwise send nothing and stop. A skill the check calls `yours` is the user's edit and stays.
2. If a newer tag exists (auto mode), run step 3 a to e, g and h for it. Skills under `ask_the_owner` are never replaced in this run: name them in the message with the three choices ("Skills you edited"). Skip step f: a routine run never deletes a skill. List offline computers instead of retrying them. If neither `t3listen status` nor memory says whether a listener used `--approvals`, don't restart it; it runs the new version from its next login.
3. Send one short message: the old and new tag, 2 to 4 lines of the notes, what was updated where, and anything left for the user (offline computers, listeners not restarted yet, skills the release no longer has, skills they edited that are waiting for their choice).
4. `HASH_MISMATCH`, `REPO_PRIVATE_OR_MISSING` or a failed step installs nothing more. Say what was and wasn't updated, once per tag and error, and note it in memory so later runs stay quiet until the tag or the error changes.

It updates only T3 Tots scripts and t3-* skills. Never update T3 Code, Node, gh or other tools (t3-update), and never change this bot's picture, description or publish settings.

The routine's prompt starts with this text. A template may add reminders after it, as long as they repeat this section and change nothing:

> T3 Tots weekly update. Follow t3-install-tools "Weekly update run" and t3-tots-rules. Send nothing when T3 Tots is already on the latest release and nothing changed.
