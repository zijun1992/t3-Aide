#!/usr/bin/env python3
"""Rewrite manifest.json from the files in this repo, after moving the release pins to VERSION and the current hashes.

Usage: python3 scripts/make-manifest.py [--check]
The version comes from VERSION. Tools are listed in TOOLS below; every file under skills/<name>/ is added.
--check writes nothing and exits 1 if manifest.json or a pin is out of date.
Pins: the tool hashes in scripts/t3tots_fetch.py, then that file's own hash in the t3-install-tools skill,
and the version in the t3-getting-started links.

Each entry: path (in the repo), dest (where it goes), kind (tool, skill or fetcher), bytes, sha256.
Tools also have targets (which computers get them) and purpose. A tool's dest is relative to the
tools folder, which stays flat: tools/windows/ and tools/macos/ files sit next to t3ctl when installed.
A skill's dest is relative to the agent's skills folder (see `t3ctl skills`).
"""
import hashlib, json, pathlib, re, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO = "zijun1992/t3-Aide"
FETCHER = "scripts/t3tots_fetch.py"
SAFE_REL = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*$")


def safe_rel(value, what):
    if (not isinstance(value, str) or not value or len(value) > 240 or "\\" in value or value.startswith("/")
            or any(part in ("", ".", "..") for part in value.split("/")) or not SAFE_REL.fullmatch(value)):
        raise SystemExit(f"BAD_MANIFEST: unsafe {what} {value!r}")
    return value
ALL = ["macos", "linux", "windows", "box"]
TOOLS = [  # repo path, installed path, targets, purpose
    ("tools/t3q.py", "t3q.py", ALL, "read-only T3 database queries"),
    ("tools/t3node.py", "t3node.py", ALL, "launch Node tools with the locally configured Node 22+ executable"),
    ("tools/thread-match.js", "thread-match.js", ALL, "shared thread lookup for t3ctl and t3listen"),
    ("tools/t3ctl", "t3ctl", ALL, "T3 local API client and skills installer (Node 22+)"),
    ("tools/windows/t3ctl.cmd", "t3ctl.cmd", ["windows", "box"], "Windows wrapper for t3ctl"),
    ("tools/t3listen", "t3listen", ALL, "pushes T3 questions (open and close) and thread finish, fail and cancel events to your webhook (Node 22+, optional)"),
    ("tools/windows/t3listen.cmd", "t3listen.cmd", ["windows", "box"], "Windows wrapper for t3listen"),
    ("tools/export.js", "export.js", ALL, "redacted project export"),
    ("tools/survey.js", "survey.js", ALL, "thread activity survey"),
    ("tools/t3ui", "t3ui", ["macos", "box"], "macOS UI fallback"),
    *[(f"tools/macos/ui-{n}.applescript", f"ui-{n}.applescript", ["macos", "box"], "macOS UI fallback helper")
      for n in ("dump", "menuitem", "model", "press", "type")],
    ("tools/cleanup/scan.py", "cleanup/scan.py", ALL, "read-only disk scan"),
    ("tools/cleanup/make_report.py", "cleanup/make_report.py", ALL, "cleanup report builder"),
    ("tools/report/report.py", "report/report.py", ALL, "project report builder"),
]


def repo_files(folder):
    """Files under folder that git would commit (tracked or new, not ignored); every file if git isn't there."""
    try:
        r = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", folder], cwd=ROOT, capture_output=True, text=True)
    except FileNotFoundError:
        r = None
    if r is not None and r.returncode == 0:
        return [p for p in r.stdout.splitlines() if (ROOT / p).is_file()]
    return [f.relative_to(ROOT).as_posix() for f in (ROOT / folder).rglob("*")
            if f.is_file() and not f.name.startswith(".") and "__pycache__" not in f.parts and "out" not in f.relative_to(ROOT / folder).parts]


def entry(path, dest, kind, **extra):
    path, dest = safe_rel(path, "path"), safe_rel(dest, "dest")
    data = (ROOT / path).read_bytes()
    return {"path": path, "dest": dest, "kind": kind, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), **extra}


def pinned_files(version):
    fetcher, skill = ROOT / FETCHER, ROOT / "skills" / "t3-install-tools" / "SKILL.md"
    rows = ",\n".join(f' "{p}": ["{d}", "{hashlib.sha256((ROOT / p).read_bytes()).hexdigest()}"]' for p, d, *_ in TOOLS)
    code = fetcher.read_bytes().decode("utf-8")
    code = replace_one(rf'(?<=REPO = "{re.escape(REPO)}"; )PIN = "[^"]*"', f'PIN = "{version}"', code, FETCHER)
    code = replace_one(r"PINNED = \{\n.*?\n\}", "PINNED = {\n" + rows + "\n}", code, FETCHER)
    pinned = {fetcher: code.encode("utf-8")}
    if skill.exists():
        text = skill.read_bytes().decode("utf-8")
        text = replace_one(r"pins release `v[0-9][^`]*`", f"pins release `{version}`", text, "t3-install-tools")
        text = replace_one(rf"h=[0-9a-f]{{64}}; u=https://raw\.githubusercontent\.com/{re.escape(REPO)}/v[0-9][^/\s]*/",
                           f"h={hashlib.sha256(pinned[fetcher]).hexdigest()}; u=https://raw.githubusercontent.com/{REPO}/{version}/", text, "t3-install-tools")
        pinned[skill] = text.encode("utf-8")
    started = ROOT / "skills" / "t3-getting-started" / "SKILL.md"
    if started.exists():
        text = started.read_bytes().decode("utf-8")
        for before, after in ((f"{REPO}/", "/AGENTS.md"), (r"t3-install-tools pins (`", "`)"), (f"{REPO}/", "/assets/avatar.png \\")):
            text = replace_one(re.escape(before) + r"v[0-9][^`/\s]*" + re.escape(after), before + version + after, text, "t3-getting-started")
        pinned[started] = text.encode("utf-8")
    return pinned


def replace_one(pattern, new, text, where):
    text, n = re.subn(pattern, lambda _: new, text, flags=re.S)
    if n != 1: raise SystemExit(f"BAD_PIN: expected one {pattern} in {where}, found {n}")
    return text


def build(version):
    files = [entry(p, d, "tool", targets=t, purpose=why) for p, d, t, why in TOOLS]
    files.append(entry(FETCHER, "t3tots_fetch.py", "fetcher"))
    shipped = {p for p, *_ in TOOLS}
    loose = sorted(set(repo_files("tools")) - shipped)
    if loose: raise SystemExit("UNLISTED_TOOL: add these to TOOLS in scripts/make-manifest.py: " + ", ".join(loose))
    for rel in sorted(repo_files("skills")):
        parts = pathlib.PurePosixPath(rel).parts
        if len(parts) < 3 or parts[1].startswith(".") or parts[-1].startswith(".") or "__pycache__" in parts:
            continue
        files.append(entry(rel, "/".join(parts[1:]), "skill"))
    seen_paths, seen_dests = set(), set()
    for f in files:
        if f["path"] in seen_paths: raise SystemExit(f"BAD_MANIFEST: duplicate path {f['path']}")
        if f["dest"] in seen_dests: raise SystemExit(f"BAD_MANIFEST: duplicate dest {f['dest']}")
        seen_paths.add(f["path"]); seen_dests.add(f["dest"])
    for p, d, targets, _why in TOOLS:
        if not targets or not set(targets) <= set(ALL): raise SystemExit(f"BAD_MANIFEST: tool {p} has no/unknown targets {targets}")
    return {"name": "t3-tots", "version": version, "repo": f"https://github.com/{REPO}",
            "raw_base": f"https://raw.githubusercontent.com/{REPO}/{version}/",
            "requires": {"python": ">=3.8", "node": ">=22 (t3ctl, t3listen), >=18 (export.js, survey.js)"},
            "files": files}


def main() -> int:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    m = build(version)
    stale = {p: b for p, b in pinned_files(version).items() if p.read_bytes() != b}
    if stale and "--check" in sys.argv[1:]:
        print("PINS_STALE: " + ", ".join(p.relative_to(ROOT).as_posix() for p in stale) + " (run: python3 scripts/make-manifest.py)")
        return 1
    if stale:
        for p, b in stale.items(): p.write_bytes(b)
        m = build(version)
    new = json.dumps(m, indent=1, ensure_ascii=False) + "\n"
    path = ROOT / "manifest.json"
    old = path.read_bytes().decode("utf-8") if path.exists() else ""
    counts = f"{sum(f['kind'] == 'tool' for f in m['files'])} tool files, {len({f['dest'].split('/')[0] for f in m['files'] if f['kind'] == 'skill'})} skills, {version}"
    if "--check" in sys.argv[1:]:
        if old != new:
            print("MANIFEST_STALE: manifest.json (run: python3 scripts/make-manifest.py)")
            return 1
        print(f"manifest ok ({counts})")
        return 0
    path.write_bytes(new.encode("utf-8"))
    print(f"wrote manifest.json ({counts})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
