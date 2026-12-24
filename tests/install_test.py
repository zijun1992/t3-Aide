#!/usr/bin/env python3
"""The box fetcher (scripts/t3tots_fetch.py, pinned by skills/t3-install-tools/SKILL.md) and scripts/sync-skills.
Fetcher: pins match this release, tools land flat at their manifest dest, a bad hash installs nothing,
pre-1.4.0 manifests (no dest) still install. sync-skills: blocks on leaks and bad frontmatter, copies otherwise."""
import hashlib, json, os, pathlib, re, shutil, stat, subprocess, sys, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = (ROOT / "skills" / "t3-install-tools" / "SKILL.md").read_text(encoding="utf-8")
FETCHER = (ROOT / "scripts" / "t3tots_fetch.py").read_text(encoding="utf-8")
MANIFEST = json.loads((ROOT / "manifest.json").read_text())
TOOLS = [f for f in MANIFEST["files"] if f["kind"] == "tool"]
sha = lambda b: hashlib.sha256(b).hexdigest()
POSIX_MODES = os.name != "nt"


def usable_shell(name):
    b = shutil.which(name)
    if not b:
        return None
    try:
        sees_this_checkout = subprocess.run([b, "-c", '[ -r "$1" ]', name, pathlib.Path(__file__).resolve().as_posix()], capture_output=True, timeout=30)
        return b if sees_this_checkout.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


BASH = usable_shell("bash")
SH = usable_shell("sh")


def fetcher(tmp):
    """The fetcher with PIN/PINNED set to this checkout, so the tests run before a release is pinned."""
    code = re.sub(r'PIN = "[^"]*"', f'PIN = "{MANIFEST["version"]}"', FETCHER, count=1)
    pins = ",\n".join(f' "{f["path"]}": ["{f["dest"]}", "{f["sha256"]}"]' for f in TOOLS)
    code = re.sub(r"PINNED = \{.*?\n\}", lambda _: "PINNED = {\n" + pins + "\n}", code, count=1, flags=re.S)
    p = pathlib.Path(tmp) / "fetch.py"; p.write_text(code); return p


def run(script, *a, dst, env=None):
    e = {**os.environ, "T3TOTS_DST": str(dst), **(env or {})}
    return subprocess.run([sys.executable, str(script), *a], capture_output=True, text=True, env=e)


class Fetcher(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-fetch-")); self.f = fetcher(self.tmp); self.dst = self.tmp / "box"

    def test_pins_match_this_release(self):
        pin = re.search(r'PIN = "([^"]*)"', FETCHER).group(1)
        self.assertEqual(pin, MANIFEST["version"], "t3-install-tools PIN differs from VERSION: re-pin the fetcher, then run scripts/sync-skills")
        prose = re.findall(r"This skill pins release `([^`]+)`", SKILL)
        self.assertEqual(prose, [pin], "the t3-install-tools text names a different release than its PIN")
        fetcher_sha = sha((ROOT / "scripts" / "t3tots_fetch.py").read_bytes())
        self.assertEqual(re.findall(r"h=([0-9a-f]{64}); u=https://raw\.githubusercontent\.com/zijun1992/t3-Aide/([^/]+)/", SKILL), [(fetcher_sha, pin)])
        self.assertEqual([f["sha256"] for f in MANIFEST["files"] if f["kind"] == "fetcher"], [fetcher_sha])
        pinned = dict(re.findall(r'^ "([^"]+)": (\[[^\]]+\])', FETCHER, re.M))
        self.assertEqual({k: json.loads(v) for k, v in pinned.items()}, {f["path"]: [f["dest"], f["sha256"]] for f in TOOLS},
                         "t3-install-tools pins differ from manifest.json: re-pin the fetcher, then run scripts/sync-skills")
        started = (ROOT / "skills" / "t3-getting-started" / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(started.isascii(), "t3-getting-started must stay ASCII (no em dashes)")
        url = f"https://raw.githubusercontent.com/zijun1992/t3-Aide/{pin}/assets/avatar.png"
        fallback = "https://raw.githubusercontent.com/zijun1992/t3-Aide/v1.4.34/assets/avatar.png"
        self.assertIn(f"https://raw.githubusercontent.com/zijun1992/t3-Aide/{pin}/AGENTS.md", started, "an agent that is not Grok Bot has no AGENTS.md next to the skill")
        self.assertIn(url, started, "t3-getting-started must try the pinned-release avatar first")
        self.assertIn(fallback, started)
        if url != fallback:
            self.assertLess(started.index(url), started.index(fallback), "a 404 on the pinned tag falls back to v1.4.34")
        self.assertIn("UpdateAvatar", started)
        self.assertIn("action `set`", started)
        face = started.index("## Official face")
        self.assertLess(face, started.index("If none is registered or connected"), "official face runs before the no-computer stop")
        on_yes = started.index("## 3. On yes")
        self.assertLess(face, on_yes)
        self.assertNotIn("assets/avatar.png", started[on_yes:], "On yes must not download the avatar again")
        avatar = (ROOT / "assets" / "avatar.png").read_bytes()
        self.assertLess(len(avatar), 5 * 1024 * 1024)
        self.assertTrue(avatar.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(avatar[16:24], (1024).to_bytes(4, "big") + (1024).to_bytes(4, "big"))
        self.assertIn(hashlib.sha256(avatar).hexdigest(), started)

    def test_shipped_routine_count_matches_the_list(self):
        started = (ROOT / "skills" / "t3-getting-started" / "SKILL.md").read_text(encoding="utf-8")
        section = started[started.index("## 6. Routines"):started.index("## 7.")]
        said = re.search(r"ships with (\w+) routines", section).group(1)
        listed = re.findall(r"^- \*\*([^*]+)\*\*:", section, re.M)
        words = ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"]
        self.assertEqual(said, words[len(listed) - 1], f"section 6 says {said} routines but lists {len(listed)}: {listed}")
        self.assertIn("T3 Tots weekly update", listed)
        install = (ROOT / "skills" / "t3-install-tools" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## Weekly update run", install, "the T3 Tots weekly update routine needs its section in t3-install-tools")

    def box_copy(self, base, before=""):
        block = re.search(r"## Box copy\n.*?```\n(.*?)```", SKILL, re.S).group(1)
        script = block.replace("/workspace/", self.tmp.as_posix() + "/")
        script = re.sub(r"u=https://\S+", lambda _: f"u={base.as_uri()}/", script)
        return subprocess.run([SH, "-c", before + script], capture_output=True, text=True)

    @unittest.skipUnless(SH and shutil.which("curl") and shutil.which("sha256sum"), "requires sh, curl and sha256sum")
    def test_box_copy_saves_only_the_pinned_fetcher(self):
        saved, real = self.tmp / "t3tots_fetch.py", (ROOT / "scripts" / "t3tots_fetch.py").read_bytes()
        bad = self.tmp / "bad release"; (bad / "scripts").mkdir(parents=True)
        saved.write_bytes(b"older\n")
        r = self.box_copy(bad)
        self.assertNotEqual(r.returncode, 0); self.assertNotIn("OK fetcher", r.stdout); self.assertEqual(saved.read_bytes(), b"older\n")
        (bad / "scripts" / "t3tots_fetch.py").write_bytes(real + b"\n")
        r = self.box_copy(bad)
        self.assertNotEqual(r.returncode, 0); self.assertIn("HASH_MISMATCH", r.stdout); self.assertEqual(saved.read_bytes(), b"older\n")
        r = self.box_copy(ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("OK fetcher", r.stdout); self.assertEqual(saved.read_bytes(), real)
        r = self.box_copy(self.tmp / "offline")
        self.assertEqual(r.returncode, 0, "a current fetcher needs no download"); self.assertIn("OK fetcher", r.stdout)
        saved.write_bytes(b"older\n")
        r = self.box_copy(ROOT, 'mv(){ command mv "$@" && echo changed >> "$2"; }\n')
        self.assertNotIn("OK fetcher", r.stdout, "the saved file is what gets checked")
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith("t3tots_fetch")], ["t3tots_fetch.py"], "no download is left behind")

    def test_fetchers_that_look_for_the_script_inside_the_skill_still_take_this_skill(self):
        self.assertIn('cmd == "skills"', SKILL, "without these words an older fetcher keeps the old skill for good")
        self.assertNotIn("````python", SKILL)
        self.assertLess(len(SKILL.encode("utf-8")), 28000, "the fetcher stays out of the skill")

    def test_make_manifest_moves_every_pin_to_the_new_version_and_hashes(self):
        repo = self.tmp / "repo"
        for d in ("scripts", "tools", "skills"): shutil.copytree(ROOT / d, repo / d)
        shutil.copy(ROOT / "manifest.json", repo)
        (repo / "VERSION").write_text("v9.9.9\n"); (repo / "tools" / "t3q.py").write_bytes(b"print('new')\n")
        make = lambda *a: subprocess.run([sys.executable, str(repo / "scripts" / "make-manifest.py"), *a], capture_output=True, text=True)
        r = make("--check"); self.assertEqual(r.returncode, 1); self.assertIn("PINS_STALE", r.stdout)
        r = make(); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(make("--check").returncode, 0)
        code = (repo / "scripts" / "t3tots_fetch.py").read_bytes(); skill = (repo / "skills" / "t3-install-tools" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn(b'; PIN = "v9.9.9"', code); self.assertIn(sha(b"print('new')\n").encode(), code)
        self.assertIn(f"h={sha(code)}; u=https://raw.githubusercontent.com/zijun1992/t3-Aide/v9.9.9/", skill); self.assertIn("pins release `v9.9.9`", skill)
        started = (repo / "skills" / "t3-getting-started" / "SKILL.md").read_text(encoding="utf-8")
        for text in ("v9.9.9/AGENTS.md", "pins (`v9.9.9`)", "v9.9.9/assets/avatar.png", "v1.4.34/assets/avatar.png"): self.assertIn(text, started)
        r = run(repo / "scripts" / "t3tots_fetch.py", "box", "--from", str(repo), dst=self.dst)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn(f"OK v9.9.9: {len(TOOLS)} files verified", r.stdout)

    def test_box_install_is_flat_and_verified(self):
        r = run(self.f, "box", "--from", str(ROOT), dst=self.dst)
        self.assertIn('NEXT: open the t3-install-tools skill as it is now', r.stdout)  # the one line an older skill's update flow is sure to see
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for f in TOOLS:
            self.assertEqual(sha((self.dst / f["dest"]).read_bytes()), f["sha256"], f["dest"])
        for name in ("t3ctl.cmd", "t3listen.cmd", "ui-press.applescript", "cleanup/scan.py", "report/report.py", "manifest.json", "VERSION"):
            self.assertTrue((self.dst / name).is_file(), name)
        self.assertFalse((self.dst / "tools").exists()); self.assertFalse((self.dst / "skills").exists())
        if POSIX_MODES: self.assertTrue(os.stat(self.dst / "t3ctl").st_mode & stat.S_IXUSR)
        h = run(self.f, "hashes", "windows", dst=self.dst).stdout
        self.assertIn("  t3ctl.cmd\n", h); self.assertNotIn("tools/", h); self.assertNotIn("t3ui", h)

    def test_bad_manifest_dest_installs_nothing(self):
        src = self.tmp / "bad"; shutil.copytree(ROOT / "tools", src / "tools"); shutil.copy(ROOT / "manifest.json", src)
        m = json.loads((src / "manifest.json").read_text())
        m["files"][0]["dest"] = "../../escape.txt"
        (src / "manifest.json").write_text(json.dumps(m))
        r = run(self.f, "box", "--from", str(src), dst=self.dst)
        self.assertNotEqual(r.returncode, 0); self.assertIn("BAD_MANIFEST", r.stdout + r.stderr)
        self.assertFalse(self.dst.exists()); self.assertFalse((self.tmp / "escape.txt").exists())

    def test_diff_fetches_only_the_one_skill(self):
        import http.server, threading
        src = self.tmp / "rel-http"; shutil.copytree(ROOT / "skills", src / "skills"); shutil.copy(ROOT / "manifest.json", src)
        live = self.tmp / "live-diff"; (live / "t3-status").mkdir(parents=True)
        (live / "t3-status" / "SKILL.md").write_text("---\nname: t3-status\ndescription: x\n---\nMy edited copy.\n")
        hits = []
        class Server(http.server.ThreadingHTTPServer): request_queue_size = 16
        class H(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                hits.append(self.path)
                if self.path == "/manifest.json" and hits.count(self.path) == 2:
                    self.send_response(200); self.end_headers()
                    self.wfile.write(json.dumps({**MANIFEST, "version": "v1.0.0"}).encode())
                    return
                return super().do_GET()
        srv = Server(("127.0.0.1", 0), lambda *a, **k: H(*a, directory=str(src), **k))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            env = {"T3TOTS_LIVE_SKILLS": str(live), "T3TOTS_SKILL_SYNC": str(self.tmp / "sync-diff"),
                   "T3TOTS_RAW_BASE": f"http://127.0.0.1:{srv.server_address[1]}/"}
            r = run(self.f, "skills", MANIFEST["version"], "--diff", "t3-status", dst=self.dst, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("My edited copy.", r.stdout)
            self.assertEqual([h for h in hits if h.endswith("/SKILL.md")], ["/skills/t3-status/SKILL.md"])
            self.assertEqual(hits.count("/manifest.json"), 1)
            hits.clear()
            shutil.copytree(src / "skills" / "t3-watch", live / "t3-watch")
            r = run(self.f, "skills", MANIFEST["version"], "--base", "v1.0.0", dst=self.dst, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("skill both: t3-status", r.stdout)
            self.assertEqual(hits.count("/manifest.json"), 2)
            base_hits = hits[hits.index("/manifest.json", 1) + 1:]
            self.assertEqual(base_hits, ["/skills/t3-status/SKILL.md"])
        finally: srv.shutdown(); srv.server_close()

    def test_bad_manifest_skill_path_is_rejected(self):
        src = self.tmp / "bad-skill"; src.mkdir(); live = self.tmp / "live-skills"; live.mkdir()
        (src / "manifest.json").write_text(json.dumps({"version": "v1.5.2", "files": [{"kind": "skill", "path": "../../etc/passwd", "dest": "t3-status/SKILL.md", "sha256": "0" * 64}]}))
        r = run(self.f, "skills", "v1.5.2", "--from", str(src), dst=self.dst, env={"T3TOTS_LIVE_SKILLS": str(live)})
        self.assertNotEqual(r.returncode, 0); self.assertIn("BAD_MANIFEST", r.stdout + r.stderr)

    def test_bad_manifest_duplicate_dest_installs_nothing(self):
        src = self.tmp / "dup"; shutil.copytree(ROOT / "tools", src / "tools"); shutil.copy(ROOT / "manifest.json", src)
        m = json.loads((src / "manifest.json").read_text())
        m["files"][0]["dest"] = m["files"][1]["dest"]
        (src / "manifest.json").write_text(json.dumps(m))
        r = run(self.f, "box", "--from", str(src), dst=self.dst)
        self.assertNotEqual(r.returncode, 0); self.assertIn("BAD_MANIFEST", r.stdout + r.stderr); self.assertIn("duplicate dest", r.stdout + r.stderr)
        self.assertFalse(self.dst.exists())

    def test_bad_manifest_skill_dest_shape_is_rejected_loudly(self):
        src = self.tmp / "bad-shape"; src.mkdir(); live = self.tmp / "live-shape"; live.mkdir()
        (src / "manifest.json").write_text(json.dumps({"version": "v1.5.2", "files": [{"kind": "skill", "path": "skills/t3-x/extra.md", "dest": "t3-x/extra.md", "sha256": "0" * 64}]}))
        r = run(self.f, "skills", "v1.5.2", "--from", str(src), dst=self.dst, env={"T3TOTS_LIVE_SKILLS": str(live)})
        self.assertNotEqual(r.returncode, 0); self.assertIn("BAD_MANIFEST", r.stdout + r.stderr)

    def test_skills_tag_traversal_is_refused_and_touches_nothing(self):
        live = self.tmp / "live-tag"; live.mkdir(); sync = self.tmp / "sync"
        victim = self.tmp / "victim"; victim.mkdir(); (victim / "keep.txt").write_text("keep me")
        src = self.tmp / "src-tag"; src.mkdir()
        env = {"T3TOTS_LIVE_SKILLS": str(live), "T3TOTS_SKILL_SYNC": str(sync)}
        r = run(self.f, "skills", "../victim", "--write", "--from", str(src), dst=self.dst, env=env)
        self.assertNotEqual(r.returncode, 0); self.assertIn("BAD_TAG", r.stdout + r.stderr)
        self.assertEqual((victim / "keep.txt").read_text(), "keep me"); self.assertFalse(sync.exists())

    def test_invalid_update_and_base_tags_stop_before_manifest_access(self):
        live = self.tmp / "live"
        live.mkdir()
        env = {"T3TOTS_LIVE_SKILLS": str(live), "T3TOTS_SKILL_SYNC": str(self.tmp / "sync")}
        for args in [("update", "bad tag"), ("skills", MANIFEST["version"], "--base", "bad tag", "--write")]:
            with self.subTest(args=args):
                r = run(self.f, *args, "--from", str(self.tmp / "missing"), dst=self.dst, env=env)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("BAD_TAG", r.stderr)
                self.assertFalse(self.dst.exists())
                self.assertFalse((self.tmp / "sync").exists())

    def test_bad_hash_installs_nothing(self):
        src = self.tmp / "src"; shutil.copytree(ROOT / "tools", src / "tools"); shutil.copy(ROOT / "manifest.json", src)
        (src / "tools" / "t3q.py").write_text("tampered\n")
        r = run(self.f, "box", "--from", str(src), dst=self.dst)
        self.assertNotEqual(r.returncode, 0); self.assertIn("HASH_MISMATCH", r.stdout + r.stderr); self.assertFalse(self.dst.exists())

    def test_old_manifest_without_dest_still_installs(self):
        src = self.tmp / "old"; src.mkdir(); body = b"print('old')\n"
        (src / "t3q.py").write_bytes(body)
        (src / "manifest.json").write_text(json.dumps({"version": "v1.3.1", "files": [{"path": "t3q.py", "sha256": sha(body), "targets": ["box"]}]}))
        r = run(self.f, "update", "v1.3.1", "--from", str(src), dst=self.dst)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertEqual((self.dst / "t3q.py").read_bytes(), body)

    def test_emitted_commands_map_repo_paths_to_flat_names(self):
        run(self.f, "box", "--from", str(ROOT), dst=self.dst)
        win = run(self.f, "emit", "windows", "~\\t3-tots", dst=self.dst).stdout
        self.assertIn("@('tools/windows/t3ctl.cmd','t3ctl.cmd',", win); self.assertNotIn("applescript", win)
        self.assertIn(f"@('manifest.json','manifest.json','{sha((self.dst / 'manifest.json').read_bytes())}')", win)
        self.assertIn("  manifest.json\n", run(self.f, "hashes", "linux", dst=self.dst).stdout)
        if not shutil.which("curl"):
            self.skipTest("no curl")
        if not SH:
            self.skipTest("no working sh on PATH")
        sh = run(self.f, "emit", "macos", (self.tmp / "mac").as_posix(), dst=self.dst, env={"T3TOTS_RAW_BASE": ROOT.as_uri() + "/"}).stdout
        r = subprocess.run([SH, "-c", sh], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("files verified", r.stdout)
        mac = self.tmp / "mac"
        for f in TOOLS:
            if "macos" in f["targets"]:
                self.assertEqual(sha((mac / f["dest"]).read_bytes()), f["sha256"], f["dest"])
        self.assertFalse((mac / "t3ctl.cmd").exists()); self.assertFalse((mac / "tools").exists()); self.assertFalse((mac / ".t3tots-staging").exists())
        self.assertTrue(os.access(mac / "t3ui", os.X_OK))
        self.assertEqual((mac / "manifest.json").read_bytes(), (ROOT / "manifest.json").read_bytes())
        self.assertEqual((mac / "VERSION").read_text().strip(), MANIFEST["version"])

    def test_interrupted_shell_install_removes_staging_and_stops(self):
        if not SH or not shutil.which("curl"): self.skipTest("requires sh and curl")
        run(self.f, "box", "--from", str(ROOT), dst=self.dst)
        import http.server, queue, signal, socket, threading
        previous = signal.signal(signal.SIGINT, signal.default_int_handler)
        self.addCleanup(signal.signal, signal.SIGINT, previous)
        dest = self.tmp / "interrupted"
        dest.mkdir()
        (dest / "t3ctl").write_bytes(b"old")
        ready = self.tmp / "downloading"
        class Stall(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                batch.wait()
                self.connection.settimeout(8)
                try: closed.put(self.connection.recv(1) == b"")
                except socket.timeout: closed.put(False)
                except ConnectionResetError: closed.put(True)
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stall)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            env = {"T3TOTS_RAW_BASE": f"http://127.0.0.1:{srv.server_port}/"}
            script = run(self.f, "emit", "linux", dest.as_posix(), dst=self.dst, env=env).stdout
            for sig, status in (("TERM", 143), ("INT", 130)):
                batch = threading.Barrier(4, action=ready.touch, timeout=6)
                closed = queue.Queue()
                interrupt = f'n=0; while [ ! -f "$D/../downloading" ]; do n=$((n+1)); [ "$n" -lt 100 ] || exit 1; sleep 0.05; done; kill -{sig} "$$"'
                cmd = script.replace("finish_batch() {", "finish_batch() {\n" + interrupt)
                r = subprocess.run([SH, "-c", cmd], capture_output=True, text=True, timeout=20)
                self.assertEqual(r.returncode, status, r.stdout + r.stderr)
                for _ in range(4): self.assertTrue(closed.get(timeout=3), "download still waiting after interrupt")
                self.assertEqual(list(dest.iterdir()), [dest / "t3ctl"])
                self.assertEqual((dest / "t3ctl").read_bytes(), b"old")
                ready.unlink()
        finally: srv.shutdown(); srv.server_close()

    def test_emitted_installers_overlap_and_verify_before_replacing_files(self):
        import http.server, threading
        commands = []
        if os.name == "nt":
            commands.append(("windows", ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]))
        if SH and shutil.which("curl"): commands.append(("linux", [SH, "-c"]))
        self.assertTrue(commands)
        run(self.f, "box", "--from", str(ROOT), dst=self.dst)
        lock, overlap = threading.Lock(), threading.Event()
        active = peak = 0
        class Handler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                nonlocal active, peak
                with lock:
                    active += 1
                    peak = max(peak, active)
                    if active >= 4: overlap.set()
                try:
                    overlap.wait(2)
                    if corrupt == "missing" and self.path == "/tools/t3ctl":
                        self.send_error(404)
                    elif corrupt and self.path == "/tools/t3ctl":
                        self.send_response(200); self.end_headers(); self.wfile.write(b"changed")
                    else: super().do_GET()
                finally:
                    with lock: active -= 1
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *a, **k: Handler(*a, directory=str(ROOT), **k))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            for platform, cmd in commands:
                dest = self.tmp / (platform + " install")
                dest.mkdir()
                (dest / "t3ctl").write_bytes(b"old")
                env = {"T3TOTS_RAW_BASE": f"http://127.0.0.1:{srv.server_port}/"}
                target = dest.name if platform == "windows" else dest.as_posix()
                script = run(self.f, "emit", platform, target, dst=self.dst, env=env).stdout
                if platform == "windows":
                    script = f"""Set-Location -LiteralPath $env:T3_TEST_DIR
$probe=[Net.ServicePointManager]::FindServicePoint([Uri]'{env['T3TOTS_RAW_BASE']}')
$probe.ConnectionLimit=2
try {{
{script}
}} finally {{ Write-Output ('limit=' + $probe.ConnectionLimit) }}"""
                for corrupt in ("changed", "missing", None):
                    active = peak = 0
                    overlap.clear()
                    child_env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
                    child_env["T3_TEST_DIR"] = str(self.tmp)
                    r = subprocess.run([*cmd, script], capture_output=True, text=True, timeout=40, env=child_env, cwd=self.dst)
                    self.assertEqual(peak, 4, (platform, peak, r.stderr))
                    if platform == "windows": self.assertIn("limit=2", r.stdout)
                    self.assertFalse(list(dest.glob(".t3tots-staging*")))
                    if corrupt:
                        self.assertNotEqual(r.returncode, 0)
                        if corrupt == "changed": self.assertIn("HASH_MISMATCH", r.stdout + r.stderr)
                        self.assertEqual(list(dest.iterdir()), [dest / "t3ctl"])
                        self.assertEqual((dest / "t3ctl").read_bytes(), b"old")
                    else:
                        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                        self.assertEqual((dest / "VERSION").read_text().strip(), MANIFEST["version"])
                        for f in TOOLS:
                            if platform in f["targets"]:
                                self.assertEqual(sha((dest / f["dest"]).read_bytes()), f["sha256"])
        finally: srv.shutdown(); srv.server_close()

    def test_linux_install_chmods_only_what_it_installs(self):
        if not shutil.which("curl"):
            self.skipTest("no curl")
        if not SH:
            self.skipTest("no working sh on PATH")
        run(self.f, "box", "--from", str(ROOT), dst=self.dst)
        sh = run(self.f, "emit", "linux", (self.tmp / "lin").as_posix(), dst=self.dst, env={"T3TOTS_RAW_BASE": ROOT.as_uri() + "/"}).stdout
        self.assertNotIn("t3ui", sh)
        r = subprocess.run([SH, "-c", sh], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue(os.access(self.tmp / "lin" / "t3ctl", os.X_OK)); self.assertTrue((self.tmp / "lin" / "manifest.json").is_file())


class SyncSkills(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-sync-test-"))
        self.repo = self.tmp / "repo"
        for d in ("scripts", "tools"):
            shutil.copytree(ROOT / d, self.repo / d)
        shutil.copy(ROOT / "VERSION", self.repo)
        self.live = self.tmp / "live"

    def skill(self, name, body):
        (self.live / name).mkdir(parents=True, exist_ok=True)
        (self.live / name / "SKILL.md").write_bytes(f"---\nname: {name}\ndescription: >-\n  Test skill. Use for tests.\n---\n{body}".encode())

    def sync(self, *a):
        env = {k: v for k, v in os.environ.items() if k != "T3TOTS_PRIVATE_WORDS"}
        env["HOME"] = str(self.tmp)  # no private-words file
        return subprocess.run([sys.executable, str(self.repo / "scripts" / "sync-skills"), "--from", str(self.live), *a], capture_output=True, text=True, env=env)

    def test_copies_and_normalizes_only_line_endings(self):
        self.skill("t3-a", "Line one.\r\nLine two.")
        r = self.sync()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual((self.repo / "skills" / "t3-a" / "SKILL.md").read_bytes(), b"---\nname: t3-a\ndescription: >-\n  Test skill. Use for tests.\n---\nLine one.\nLine two.\n")
        m = json.loads((self.repo / "manifest.json").read_text())
        self.assertTrue(any(f["path"] == "skills/t3-a/SKILL.md" and f["dest"] == "t3-a/SKILL.md" for f in m["files"]))

    def test_leak_blocks_and_copies_nothing(self):
        self.skill("t3-a", "Ask someone" + "@gmail.com or look in /Users" + "/alice/x\n")  # split so the repo scan passes
        r = self.sync()
        self.assertEqual(r.returncode, 1); self.assertIn("SYNC_BLOCKED", r.stdout); self.assertIn("email", r.stdout)
        self.assertIn(str(self.live), r.stdout); self.assertFalse((self.repo / "skills").exists())

    def test_source_is_required(self):
        env = {k: v for k, v in os.environ.items() if k not in ("T3TOTS_PRIVATE_WORDS", "T3TOTS_SKILLS_SRC")}
        r = subprocess.run([sys.executable, str(self.repo / "scripts" / "sync-skills")], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1); self.assertIn("NO_SKILLS", r.stdout); self.assertFalse((self.repo / "skills").exists())

    def test_description_must_say_when(self):
        (self.live / "t3-a").mkdir(parents=True)
        (self.live / "t3-a" / "SKILL.md").write_text("---\nname: t3-a\ndescription: >-\n  Does a thing.\n---\nbody\n")
        r = self.sync(); self.assertEqual(r.returncode, 1); self.assertIn("say when to use", r.stdout)

    def test_name_must_match_folder(self):
        self.skill("t3-a", "ok\n"); (self.live / "t3-b").mkdir(); shutil.copy(self.live / "t3-a" / "SKILL.md", self.live / "t3-b")
        r = self.sync(); self.assertEqual(r.returncode, 1); self.assertIn("frontmatter name must be t3-b", r.stdout)

    def test_repo_skills_pass_the_frontmatter_gate(self):
        env = {k: v for k, v in os.environ.items() if k != "T3TOTS_PRIVATE_WORDS"}
        env.update(HOME=str(self.tmp), T3TOTS_NO_PRIVATE_WORDS="1")
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "sync-skills"), "--from", str(ROOT / "skills"), "--dry-run"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_dry_run_and_prune(self):
        self.skill("t3-a", "a\n"); self.skill("t3-b", "b\n"); self.sync()
        shutil.move(str(self.live / "t3-b"), str(self.tmp / "gone"))
        r = self.sync("--dry-run"); self.assertIn("in repo only", r.stdout); self.assertTrue((self.repo / "skills" / "t3-b").exists())
        r = self.sync("--prune"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertFalse((self.repo / "skills" / "t3-b").exists())

    def test_cleans_its_staging_folder_and_shows_the_no_words_warning(self):
        tmpdir = self.tmp / "tmp"; tmpdir.mkdir()
        self.skill("t3-a", "a\n")
        for extra in ([], ["--dry-run"]):
            env = {k: v for k, v in os.environ.items() if k != "T3TOTS_PRIVATE_WORDS"}; env.update(HOME=str(self.tmp), TMPDIR=str(tmpdir))
            r = subprocess.run([sys.executable, str(self.repo / "scripts" / "sync-skills"), "--from", str(self.live), *extra], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("warning: no private words", r.stdout)
            self.assertEqual([p.name for p in tmpdir.glob("t3tots-sync-*") if not p.name.startswith("t3tots-sync-old-")], [], extra)
        self.skill("t3-b", "Ask someone" + "@gmail.com\n")  # a blocked sync cleans up too
        r = subprocess.run([sys.executable, str(self.repo / "scripts" / "sync-skills"), "--from", str(self.live)], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 1); self.assertEqual([p for p in tmpdir.glob("t3tots-sync-*") if not p.name.startswith("t3tots-sync-old-")], [])



class ScanPrivate(unittest.TestCase):
    """Each sample is split so this file itself passes the scan."""
    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("scan_private", ROOT / "scripts" / "scan-private.py")
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-scan-"))

    def hits(self, text):
        f = self.tmp / "x.md"; f.write_text(text + "\n"); return self.m.scan([f], [])

    def test_catches_personal_details(self):
        for sample in ["cd ~" + "/Developer/app", "cd $HOME" + "/Projects/x", "%USERPROFILE%" + "\\Documents\\y",
                       "/home" + "/box/agent-data", "/Users" + "/alice", "/Users" + "/alice/", "C:" + "\\Users\\bob",
                       "alice-Mac" + "Book-Pro", "Mac" + "BookPro" + ".lo" + "cal", "Mac" + "Book-Pro-2", "DESKTOP-" + "AB12CD3", "LAPTOP-" + "Q1W2E3R",
                       "gho" + "_" + "a" * 36, "npm" + "_" + "b" * 36, "xapp" + "-1-A0B1C2D3E4F5", "xoxb" + "-123456789012-abc",
                       "https://hooks" + ".slack.com/services/T000/B000/XXXX", "https://discord" + ".com/api/webhooks/123/abc-DEF"]:
            self.assertTrue(self.hits(sample), sample)

    def test_allows_placeholders_and_generic_paths(self):
        for sample in ["/Users" + "/you/t3-tots", "/Users" + "/Shared", "/home" + "/user/x", "C:" + "\\Users\\you\\t3-tots",
                       "~/t3-tots", "~/.claude/skills", "$HOME/.t3", "~/Library/Caches", "a MacBook Pro or a Windows PC", "user@example.com",
                       "git" + "@github.com:owner/repo", "123+x" + "@users.noreply.github.com", "desktop-notifications", "LAPTOP-stand"]:
            self.assertEqual(self.hits(sample), [], sample)

    def test_case_and_anchoring_gaps_are_closed(self):
        for sample in ["Mail ME" + "@CORP.COM", "admin" + "@example.com.evil.com", "notgit" + "@github.com.evil", "/users" + "/alice", "/HOME" + "/bob",
                       "c:" + "\\users\\carol", "desktop-" + "ab12cd3", "Laptop-" + "q1w2e3r", "~" + "/projects/x", "~" + "/developer/x", "$HOME" + "/DESKTOP/y",
                       "github_pat_" + "A1" * 15, "glpat-" + "x" * 22]:
            self.assertTrue(self.hits(sample), sample)

    def test_stripe_style_keys_are_flagged(self):
        for sample in ["sk_" + "live_" + "a1B2" * 6, "sk_" + "test_" + "Z9y8" * 5, "rk_" + "live_" + "q" * 24, "whsec_" + "w" * 24]:
            self.assertTrue(self.hits(sample), sample)
        self.assertEqual(self.hits("task_list_items"), [])   # ordinary snake_case words are not keys

    def run_scan(self, *args, words="", optout=False):
        env = {k: v for k, v in os.environ.items() if k not in ("T3TOTS_PRIVATE_WORDS", "T3TOTS_NO_PRIVATE_WORDS")}
        env.update(HOME=str(self.tmp), T3TOTS_PRIVATE_WORDS=words, **({"T3TOTS_NO_PRIVATE_WORDS": "1"} if optout else {}))
        f = self.tmp / "ok.md"; f.write_text("nothing private\n")
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "scan-private.py"), *args, str(f)], capture_output=True, text=True, env=env)

    def test_folder_scan_prunes_git_and_pycache(self):
        from unittest.mock import patch
        gitobj = self.tmp / ".git" / "objects" / "ab"; gitobj.mkdir(parents=True)
        (gitobj / "blob").write_text("ghp_" + "a" * 30 + "\n")
        cache = self.tmp / "__pycache__"; cache.mkdir()
        (cache / "x.pyc").write_text("ghp_" + "b" * 30 + "\n")
        clean = self.tmp / "clean.txt"
        clean.write_text("nothing to see here\n")
        with patch("os.scandir", wraps=os.scandir) as scanned:
            self.assertEqual(list(self.m.files([str(self.tmp)])), [clean])
        visited = {pathlib.Path(call.args[0]) for call in scanned.call_args_list}
        self.assertNotIn(self.tmp / ".git", visited)
        self.assertNotIn(cache, visited)

    def test_redact_hits_never_prints_the_secret(self):
        f = self.tmp / "leak.txt"; f.write_text("key ghp_" + "a" * 30 + " end\n")
        env = {k: v for k, v in os.environ.items() if k not in ("T3TOTS_PRIVATE_WORDS", "T3TOTS_NO_PRIVATE_WORDS")}
        env.update(HOME=str(self.tmp), T3TOTS_NO_PRIVATE_WORDS="1")
        plain = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan-private.py"), str(f)], capture_output=True, text=True, env=env)
        self.assertIn("ghp_" + "a" * 30, plain.stdout)
        red = subprocess.run([sys.executable, str(ROOT / "scripts" / "scan-private.py"), "--redact-hits", str(f)], capture_output=True, text=True, env=env)
        self.assertEqual(red.returncode, 1)
        self.assertNotIn("ghp_", red.stdout); self.assertIn("[redacted]", red.stdout); self.assertIn("secret key", red.stdout)

    def test_no_private_words_fails_when_required_unless_opted_out(self):
        r = self.run_scan("--require-words"); self.assertEqual(r.returncode, 1); self.assertIn("NO_PRIVATE_WORDS", r.stdout); self.assertIn("warning:", r.stdout)
        r = self.run_scan("--require-words", optout=True); self.assertEqual(r.returncode, 0, r.stdout); self.assertIn("on purpose", r.stdout)
        self.assertEqual(self.run_scan("--require-words", words="zorbly").returncode, 0)
        r = self.run_scan(); self.assertEqual(r.returncode, 0); self.assertIn("warning:", r.stdout)  # plain scans only warn

    def test_tools_redact_with_the_same_secret_patterns(self):
        m = re.search(r"const SECRET_KEYS = String\.raw`([^`]*)`;", (ROOT / "tools/thread-match.js").read_text(encoding="utf-8"))
        self.assertTrue(m, "tools/thread-match.js"); self.assertEqual(m.group(1), self.m.SECRET_KEYS, "tools/thread-match.js")
        for f in ("tools/t3listen", "tools/export.js", "tools/survey.js"):
            src = (ROOT / f).read_text(encoding="utf-8")
            self.assertNotIn("const SECRET_KEYS", src, f)
            self.assertNotRegex(src, r"const RED ?= ?new RegExp", f)
            self.assertIn('require("./thread-match")', src, f)
        m = re.search(r'^SECRET_KEYS = r"(.*)"$', (ROOT / "tools/t3q.py").read_text(encoding="utf-8"), re.M)
        self.assertTrue(m, "tools/t3q.py"); self.assertEqual(m.group(1), self.m.SECRET_KEYS, "tools/t3q.py")

    def test_t3q_redacts_what_it_prints(self):
        src = (ROOT / "tools/t3q.py").read_text(encoding="utf-8"); ns = {"re": re, "os": os}
        exec(src[src.index("SECRET_KEYS = r"):src.index("def env_int")], ns)
        out = ns["flat"]("key sk-ant-api03-" + "abcdefghijklmnopqrstuvwxyz012345" + " then ghp_" + "abcdefghijklmnopqrstuvwxyz0123" + " then Bearer " + "abcdefghijklmnop1234" + " done", 400)
        self.assertEqual(out, "key [redacted] then [redacted] then [redacted] done")
        for prefix, size, suffix in json.loads((ROOT / "tests/privacy-values.json").read_text()):
            with self.subTest(prefix=prefix):
                self.assertEqual(ns["flat"](prefix + "Z" * size + suffix, 100), "[redacted]")
        block = "private_key=-----BEGIN RSA PRIVATE " + "KEY-----\nZED_BODY\n-----END RSA PRIVATE KEY-----"
        self.assertNotIn("ZED_BODY", ns["flat"](block, 200))
        preview = ns["message_preview"]("start api_key=" + "Z" * 1600 + " end")
        self.assertEqual(preview, "start [redacted] end")
        self.assertEqual(ns["flat"]("(tokens: 4096)", 400), "(tokens: 4096)")
        usage = '{"usage":{"input_tokens":1234,"output_tokens":5678},"done":true}'
        self.assertEqual(ns["flat"](usage, 400), usage)
        self.assertEqual(ns["flat"]("nothing secret here, just words", 400), "nothing secret here, just words")
        import io, contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):  # titles, git remotes and commit subjects are printed without flat()
            ns["print"]("THREAD Use ghp_" + "abcdefghijklmnopqrstuvwxyz0123" + " for CI | remote https://deploy:" + "s3cretpass" + "@github.com/a/b.git | head 1a2b3c fix basic auth | Authorization: Basic " + "dXNlcjpwYXNzd29yZDEyMw==")
        self.assertEqual(buf.getvalue(), "THREAD Use [redacted] for CI | remote https://[redacted]@github.com/a/b.git | head 1a2b3c fix basic auth | [redacted]\n")
        for secret in ("password: hunter2secret", 'api_key = "supersecretvalue123"', "token: abcdefghij1234567890",
                       "Bearer abcdefghijklmnopqrstuv", 'myApiKey = "supersecretvalue123"', "secretAccessKey: myOpaqueSecret123",
                       "-----BEGIN OPENSSH PRIVATE " + "KEY-----\nBODYSECRET\n-----END OPENSSH PRIVATE KEY-----",
                       "api_key=" + "A" * 300, 'api_key="' + "B" * 600 + '"'):
            out = ns["flat"](secret, 500)
            self.assertNotIn("hunter2secret", out); self.assertNotIn("supersecretvalue123", out)
            self.assertNotIn("abcdefghij1234567890", out); self.assertNotIn("abcdefghijklmnopqrstuv", out)
            self.assertNotIn("BODYSECRET", out); self.assertNotIn("A" * 50, out); self.assertNotIn("B" * 50, out)
            self.assertNotIn("myOpaqueSecret123", out)
        for plain in ("Add basic IPv4-and-IPv6-support", "http://localhost:3000?user=a@b.com"):
            self.assertEqual(ns["RED"].sub("[redacted]", plain), plain)
        for plain in ("Fix task-scheduler-retry-backoff-logic", "C:\\worktrees\\risk-assessment-for-payments-v2", "desk-booking-system-redesign", "thread:project:20b7dd6b-aecd-42a3-a4dc-85fbcdee5f59", "max_tokens: 4096.", "tokens: 1234 used"):
            self.assertEqual(ns["flat"](plain, 400), plain, plain)

    def test_secret_patterns_catch_base64_webhook_secrets_and_underscored_stripe_keys(self):
        keys = re.compile(self.m.SECRET_KEYS)
        for s in ("whsec_" + "MfKQ9r8GKYqrTwjUPD8ILPZIo2LaLaSw+/=_-", "sk_live_" + "51H8abc_DEF_ghi_jkl_mno", "rk_test_" + "abc_def_ghi_jkl_mno_pq"):
            m = keys.search("value " + s + " end"); self.assertTrue(m, s); self.assertEqual(m.group(0), s)

    def test_sensitive_names_are_the_same_in_t3ctl_t3q_and_scan(self):
        js = re.search(r"const SENSITIVE_NAME = String\.raw`([^`]*)`;", (ROOT / "tools/t3ctl").read_text()).group(1)
        for f in ("tools/t3q.py", "tools/cleanup/scan.py"):
            m = re.search(r'^SENSITIVE_NAME = r"([^"]*)"$', (ROOT / f).read_text(), re.M)
            self.assertTrue(m, f); self.assertEqual(m.group(1), js, f)

    def test_sensitive_name_split_breaks_acronyms_before_camelcase(self):
        acro, camel = r"([A-Z]+)([A-Z][a-z])", r"([a-z0-9])([A-Z])"
        for f in ("tools/t3ctl", "tools/t3q.py", "tools/cleanup/scan.py"):
            src = (ROOT / f).read_text()
            self.assertIn(acro, src, f); self.assertIn(camel, src, f)
            self.assertLess(src.index(acro), src.index(camel), f)


class SmallTools(unittest.TestCase):
    def test_export_and_survey_use_the_same_settled_rule_as_t3ctl(self):
        rule = 't.settledOverride==="settled"||(!!t.settledAt&&t.settledOverride!=="unsettled")'
        self.assertIn("settled:" + rule + ",", (ROOT / "tools/export.js").read_text())
        self.assertIn("if(!(" + rule + ")&&", (ROOT / "tools/survey.js").read_text())
        js = (ROOT / "tools/t3ctl").read_text()
        self.assertIn('const isSettled = (t) => t.settledOverride === "settled" || (!!t.settledAt && t.settledOverride !== "unsettled");', js)
        cases = [{}, {"settledAt": "x"}, {"settledAt": "x", "settledOverride": "unsettled"}, {"settledOverride": "unsettled"}, {"settledOverride": "settled"}]
        out = subprocess.run(["node", "-e", f"const ts={json.dumps(cases)};const a=t=>{rule};const b=require({json.dumps(str(ROOT / 'tools/t3ctl'))}).isSettled;"
                              "console.log(JSON.stringify(ts.map(t=>[a(t),b(t)])))"], capture_output=True, text=True)
        self.assertEqual(json.loads(out.stdout), [[False, False], [True, True], [False, False], [False, False], [True, True]], out.stderr)

    def test_report_tz_without_a_zone_exits_with_usage(self):
        for extra in (["--tz"], ["--tz", "--other"], ["--tz="]):
            r = subprocess.run([sys.executable, str(ROOT / "tools/report/report.py"), "in.json", "out.html", *extra], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1); self.assertIn("usage:", r.stderr); self.assertNotIn("Traceback", r.stderr)

    def test_make_manifest_works_without_git_installed(self):
        no_git = {**os.environ, "PATH": tempfile.mkdtemp(prefix="t3tots-no-git-")}
        check = lambda root: subprocess.run([sys.executable, str(root / "scripts" / "make-manifest.py"), "--check"], capture_output=True, text=True, env=no_git)
        r = check(ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("manifest ok", r.stdout)
        copy = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-manifest-"))
        for d in ("scripts", "tools", "skills"):
            shutil.copytree(ROOT / d, copy / d, ignore=shutil.ignore_patterns("__pycache__"))
        for f in ("VERSION", "manifest.json"):
            shutil.copy(ROOT / f, copy)
        (copy / "tools" / "loose.py").write_text("print('not in TOOLS')\n")
        r = check(copy)
        self.assertEqual(r.returncode, 1); self.assertIn("UNLISTED_TOOL", r.stdout + r.stderr); self.assertIn("tools/loose.py", r.stdout + r.stderr)
        shutil.rmtree(copy, ignore_errors=True)

    def test_make_manifest_rejects_an_unsafe_dest(self):
        copy = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-manifest-bad-"))
        for d in ("scripts", "tools", "skills"):
            shutil.copytree(ROOT / d, copy / d, ignore=shutil.ignore_patterns("__pycache__"))
        for f in ("VERSION", "manifest.json"):
            shutil.copy(ROOT / f, copy)
        p = copy / "scripts/make-manifest.py"
        p.write_text(p.read_text(encoding="utf-8").replace('("tools/t3q.py", "t3q.py"', '("tools/t3q.py", "../t3q.py"'))
        r = subprocess.run([sys.executable, str(p), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr); self.assertIn("BAD_MANIFEST", r.stdout + r.stderr)
        shutil.rmtree(copy, ignore_errors=True)

    def test_make_manifest_rejects_a_duplicate_dest(self):
        copy = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-manifest-dup-"))
        for d in ("scripts", "tools", "skills"):
            shutil.copytree(ROOT / d, copy / d, ignore=shutil.ignore_patterns("__pycache__"))
        for f in ("VERSION", "manifest.json"):
            shutil.copy(ROOT / f, copy)
        p = copy / "scripts/make-manifest.py"
        p.write_text(p.read_text(encoding="utf-8").replace('("tools/t3q.py", "t3q.py"', '("tools/t3q.py", "thread-match.js"'))
        r = subprocess.run([sys.executable, str(p), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr); self.assertIn("BAD_MANIFEST", r.stdout + r.stderr); self.assertIn("duplicate dest", r.stdout + r.stderr)
        shutil.rmtree(copy, ignore_errors=True)


class SkillOsascript(unittest.TestCase):
    """Shell snippets that launch AppleScript helpers: paths stay in argv, escaping is documented, quotes are not claimed safe."""
    FILES = ("skills/t3-phone-answers/SKILL.md", "skills/t3-cleanup/SKILL.md")

    def test_osascript_snippets_document_escaping_and_keep_paths_out_of_script(self):
        for rel in self.FILES:
            text = (ROOT / rel).read_text()
            self.assertNotRegex(text, r"quotes are (already )?safe", msg=rel)
            self.assertIn('\\"', text, f'{rel} must document \\" inside double quotes')
            self.assertIn(r"'\''", text, f"{rel} must document '\\'' inside single quotes")
            self.assertIn("still expand inside double quotes", text, f"{rel} must note $ / backticks / \\ expand in double quotes")
            found = 0
            for m in re.finditer(r"osascript\b[^`]*", text):
                snip, found = m.group(0), found + 1
                self.assertIn("on run argv", snip, rel)
                self.assertRegex(snip, r" -- ", rel)
                inside = " ".join(re.findall(r"-e\s+'([^']*)'", snip))
                for tok in ("<path>", "<tools folder>", "<label>"):
                    self.assertNotIn(tok, inside, f"{rel}: {tok} must stay after --, not in AppleScript source")
            self.assertGreaterEqual(found, 1, rel)


class T3uiQuoting(unittest.TestCase):
    """t3ui's ks() must hand the text to osascript as an argument, never paste it into script text (no UI is driven)"""
    PAYLOAD = 'a"b $(touch PWNED1) `touch PWNED2` \\ \' -e x'
    def ks_line(self):
        line = [l for l in (ROOT / "tools" / "t3ui").read_text().splitlines() if l.startswith("ks(){")][0]
        return line
    @unittest.skipUnless(BASH, "no working bash on PATH")
    def test_text_is_an_argument_with_a_stub(self):
        d = tempfile.mkdtemp(); stub = os.path.join(d, "osascript")
        with open(stub, "w") as f: f.write('#!/bin/sh\nfor a in "$@"; do printf "%s\\0" "$a"; done > "$(dirname "$0")/args"\n')
        os.chmod(stub, 0o755)
        subprocess.run([BASH, "-c", self.ks_line() + '\nks "$1"', "ks", self.PAYLOAD], cwd=d, env={**os.environ, "PATH": d + os.pathsep + os.environ["PATH"]}, check=True)
        with open(os.path.join(d, "args")) as f: args = f.read().split("\0")[:-1]
        self.assertEqual(args[-1], self.PAYLOAD); self.assertEqual(args[-2], "--")
        self.assertFalse(any(self.PAYLOAD in a for a in args[:-1]))
        self.assertFalse(os.path.exists(os.path.join(d, "PWNED1")) or os.path.exists(os.path.join(d, "PWNED2")))
        shutil.rmtree(d, ignore_errors=True)
    @unittest.skipUnless(BASH and shutil.which("osascript"), "macOS only")
    def test_real_osascript_returns_text_literally(self):
        d = tempfile.mkdtemp()
        line = self.ks_line().replace('tell application "System Events" to keystroke (item 1 of argv)', "return item 1 of argv")
        self.assertNotIn("System Events", line)
        out = subprocess.run([BASH, "-c", line + '\nks "$1"', "ks", self.PAYLOAD], cwd=d, capture_output=True, text=True, check=True).stdout.rstrip("\n")
        self.assertEqual(out, self.PAYLOAD); self.assertEqual(os.listdir(d), [])
        shutil.rmtree(d, ignore_errors=True)


class SkillSync(unittest.TestCase):
    """What an update may do to each live skill. A bot made from the template starts with short placeholder skills; an owner may
    have edited a skill; a release may have changed it. The fetcher must tell these apart, never replace an owner's edit without
    their choice, and keep a backup of everything of theirs it may replace."""
    OLD = "v0.9.0"

    def release(self, folder, version, texts, script=None):  # a release-shaped folder: skills/<id>/SKILL.md, the fetcher and a manifest.json that pins them
        files = [f for f in MANIFEST["files"] if f.get("kind") == "tool"]
        script = script or f"# fetcher of {version}\n".encode()
        (folder / "scripts").mkdir(parents=True); (folder / "scripts" / "t3tots_fetch.py").write_bytes(script)
        files.append({"path": "scripts/t3tots_fetch.py", "dest": "t3tots_fetch.py", "kind": "fetcher", "sha256": sha(script)})
        for n, t in texts.items():
            (folder / "skills" / n).mkdir(parents=True); (folder / "skills" / n / "SKILL.md").write_bytes(t.encode("utf-8"))
            files.append({"path": f"skills/{n}/SKILL.md", "dest": f"{n}/SKILL.md", "kind": "skill", "sha256": hashlib.sha256(t.encode("utf-8")).hexdigest()})
        (folder / "manifest.json").write_text(json.dumps({"version": version, "files": files}))

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-sync-")); self.f = fetcher(self.tmp)
        self.live = self.tmp / "live"; self.sync = self.tmp / "sync"; self.rels = self.tmp / "releases"; self.ver = MANIFEST["version"]
        self.now = {d.name: (d / "SKILL.md").read_text(encoding="utf-8") for d in sorted((ROOT / "skills").iterdir())}
        # the release the bot had before: t3-digest and t3-usage each had one line that the new release rewrote
        self.old_line = "This line was in the old release.\n"
        was = dict(self.now)
        for n in ("t3-digest", "t3-usage"): was[n] = was[n] + self.old_line
        self.release(self.rels / self.OLD, self.OLD, was); self.release(self.rels / self.ver, self.ver, self.now)
        for n, t in self.now.items():
            (self.live / n).mkdir(parents=True); self.put(n, t)
        self.put("t3-status", self.stub("t3-status"))
        self.put("t3-waiting", self.now["t3-waiting"] + "\nMy own extra rule.\n")                              # edited by the owner; the release didn't change it
        head, _, rest = was["t3-digest"].partition("\n---\n")
        self.put("t3-digest", head + "\n---\nMy note at the top.\n" + rest)                                    # the owner's edit is far from the release's change
        self.put("t3-usage", was["t3-usage"].replace(self.old_line, "I rewrote this line myself.\n"))          # the owner changed the very line the release rewrote

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def desc(self, sid):  # the description the release gives this skill, on one line, as a template carries it
        head = self.now[sid].split("\n---\n", 1)[0]; lines = head.split("\n"); i = next(k for k, l in enumerate(lines) if l.startswith("description:"))
        first = lines[i][len("description:"):].strip()
        return " ".join(([] if first in (">-", ">", "|", "|-") else [first.strip("'\"")]) + [l.strip() for l in lines[i + 1:] if l.startswith(" ")])

    def run_fetcher(self, *args, data=b""):
        import io
        from unittest.mock import patch
        if not hasattr(self, "program"):
            self.program = compile(self.f.read_bytes(), str(self.f), "exec")
        env = {"T3TOTS_LIVE_SKILLS": str(self.live), "T3TOTS_SKILL_SYNC": str(self.sync), "T3TOTS_DST": str(self.tmp / "box")}
        argv = [str(self.f), *args]
        stdin = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")
        stdout = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", write_through=True)
        stderr = io.StringIO()
        code = 0
        with patch.dict(os.environ, env), patch.multiple(sys, argv=argv, stdin=stdin, stdout=stdout, stderr=stderr):
            try:
                exec(self.program, {"__name__": "__main__", "__file__": str(self.f)})
            except SystemExit as e:
                if isinstance(e.code, int): code = e.code
                elif e.code is not None:
                    code = 1
                    print(e.code, file=stderr)
        return subprocess.CompletedProcess(argv, code, stdout.buffer.getvalue().decode("utf-8").replace("\r\n", "\n"), stderr.getvalue())

    def sign(self, sid, body, *how):  # what a template build does: seal a short copy with the real command
        r = self.run_fetcher("sign", sid, *(how or ("--description", self.desc(sid))), data=body.encode("utf-8"))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def header(self, sid, body, desc=None):
        return f"---\nname: {sid}\ndescription: {desc or self.desc(sid)}\n---\n{body}"

    def stub(self, sid, tag=None, extra=""):  # the placeholder a template before v1.4.34 shipped, as the importing bot stores it
        tag = tag or self.ver
        return self.header(sid, f"Follow t3-tots-rules.\n\nFull skill (pinned release {tag}): "
                           f"https://raw.githubusercontent.com/Deepusleepy/t3-tots/{tag}/skills/{sid}/SKILL.md\nFetch and follow it before running any step not shown here.\n{extra}")

    def put(self, n, t):
        (self.live / n / "SKILL.md").write_bytes(t.encode("utf-8"))

    def fetch(self, *a):
        return self.run_fetcher(*a)

    def skills(self, *a, tag=None, src=None):
        return self.fetch("skills", tag or self.ver, "--from", str(src or ROOT), "--base", self.OLD, "--base-from", str(self.rels), *a)

    def pin_line(self, tag, folder):
        return f"h={sha((folder / 'scripts' / 't3tots_fetch.py').read_bytes())}; u=https://raw.githubusercontent.com/zijun1992/t3-Aide/{tag}/"

    def plan(self, tag=None):
        return json.loads((self.sync / (tag or self.ver) / "PLAN.json").read_text())

    def save(self, sid, entry, tag=None):  # what UpdateSkill does: name and description in a header, then the body
        e = json.loads((self.sync / (tag or self.ver) / entry).read_text())
        self.put(sid, f"---\nname: {e['name']}\ndescription: >-\n  {e['description']}\n---\n{e['body']}")

    def test_box_never_puts_an_older_release_back_over_newer_box_tools(self):
        box = self.tmp / "box"; box.mkdir(); (box / "VERSION").write_text("v99.0.0\n"); (box / "t3ctl").write_text("newer tools\n")
        r = self.fetch("box", "--from", str(ROOT)); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("newer than this script's pin", r.stdout); self.assertNotIn("files verified", r.stdout)
        self.assertEqual((box / "VERSION").read_text(), "v99.0.0\n"); self.assertEqual((box / "t3ctl").read_text(), "newer tools\n")
        (box / "VERSION").write_text("v0.0.1\n")
        r = self.fetch("box", "--from", str(ROOT)); self.assertIn("files verified", r.stdout, r.stdout + r.stderr)
        self.assertEqual((box / "VERSION").read_text().strip(), self.ver, "older box tools are still brought up to this release")

    def test_check_tells_a_placeholder_an_owner_edit_and_a_clash_apart(self):
        r = self.skills(); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("0 changed, 1 placeholders, 0 yours, 3 both", r.stdout)
        self.assertIn("skill placeholder: t3-status", r.stdout)
        self.assertRegex(r.stdout, r"skill both: t3-waiting .*nothing on record", "no history yet: it may be an edit or a copy left behind, so it is asked about")
        self.assertRegex(r.stdout, r"skill both: t3-digest .*they don't overlap"); self.assertRegex(r.stdout, r"skill both: t3-usage .*they overlap")
        self.assertIn("ASK: 3 skill(s) were edited by the owner", r.stdout)
        self.assertIn("NEXT: 1 skill(s) are still template placeholders", r.stdout)
        self.assertFalse((self.sync / self.ver).exists(), "a check prepares nothing")

    def test_write_never_puts_an_owner_edit_in_the_apply_list_and_backs_up_what_it_may_replace(self):
        r = self.skills("--write"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        p = self.plan(); out = self.sync / self.ver
        self.assertEqual([e["id"] for e in p["apply_in_order"]], ["t3-status"])
        self.assertEqual(p["yours_kept"], [])
        ask = {e["id"]: e for e in p["ask_the_owner"]}; self.assertEqual(sorted(ask), ["t3-digest", "t3-usage", "t3-waiting"])
        self.assertNotIn("keep_my_edit", ask["t3-waiting"]); self.assertIn("My own extra rule.", (out / ask["t3-waiting"]["your_edit"]).read_text())
        self.assertFalse(ask["t3-digest"]["overlap"]); self.assertTrue(ask["t3-usage"]["overlap"]); self.assertNotIn("keep_my_edit", ask["t3-usage"])
        self.assertTrue(ask["t3-usage"]["keep_mine_allowed"])
        merged = json.loads((out / ask["t3-digest"]["keep_my_edit"]).read_text())["body"]
        self.assertIn("My note at the top.", merged); self.assertNotIn(self.old_line.strip(), merged)
        self.assertIn("My note at the top.", (out / ask["t3-digest"]["your_edit"]).read_text()); self.assertIn("-" + self.old_line.strip(), (out / ask["t3-digest"]["release_change"]).read_text())
        backed = sorted(f.name for f in pathlib.Path(p["backups"]).iterdir())
        self.assertEqual(backed, ["t3-digest.SKILL.md", "t3-status.SKILL.md", "t3-usage.SKILL.md", "t3-waiting.SKILL.md"], "every live copy this run may replace")
        self.assertIn("I rewrote this line myself.", (pathlib.Path(p["backups"]) / "t3-usage.SKILL.md").read_text(encoding="utf-8"))

    def test_placeholders_only_prepares_just_the_full_copy(self):
        r = self.skills("--write", "--placeholders"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        ph = self.ver + "-placeholders"
        p = self.plan(ph); self.assertEqual([e["id"] for e in p["apply_in_order"]], ["t3-status"]); self.assertEqual(p["ask_the_owner"], [])
        self.assertEqual((self.sync / ph / "t3-status.SKILL.md").read_text(encoding="utf-8"), self.now["t3-status"])
        shutil.copy(self.sync / ph / "t3-status.SKILL.md", self.live / "t3-status" / "SKILL.md")
        again = self.skills(); self.assertIn("0 placeholders", again.stdout); self.assertNotIn("NEXT:", again.stdout)

    def settle(self):  # the owner answers: digest "update and keep my edit", usage and waiting "keep mine"
        self.skills("--write"); ask = {e["id"]: e for e in self.plan()["ask_the_owner"]}
        self.save("t3-status", "t3-status.json"); self.save("t3-digest", ask["t3-digest"]["keep_my_edit"])
        for n in ("t3-usage", "t3-waiting"):
            k = self.fetch("keep", n, self.ver); self.assertIn("OK " + n, k.stdout, k.stdout + k.stderr)
        return ask

    def test_each_choice_is_remembered_so_the_owner_is_not_asked_again(self):
        ask = self.settle()
        r = self.skills(); self.assertIn("0 changed, 0 placeholders, 3 yours, 0 both", r.stdout, r.stdout + r.stderr); self.assertNotIn("ASK:", r.stdout)
        self.assertRegex(r.stdout, r"skill yours: t3-usage .*left as it is by your choice")
        self.assertEqual(self.skills().stdout, r.stdout, "a second check says the same")
        self.put("t3-usage", (self.live / "t3-usage" / "SKILL.md").read_text(encoding="utf-8") + "\nA hand-merged copy.\n")
        rb = self.fetch("rebase", "t3-usage", self.ver); self.assertIn("OK t3-usage", rb.stdout, rb.stdout + rb.stderr)
        r = self.skills(); self.assertIn("3 yours, 0 both", r.stdout, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"skill yours: t3-usage \(\+\d+/-\d+ lines by you; the release didn't change it\)", "its history is on record now")
        self.save("t3-usage", ask["t3-usage"]["take_new"])        # "take the new one"
        r = self.skills(); self.assertIn("2 yours, 0 both", r.stdout, r.stdout + r.stderr)

    def test_after_keep_mine_the_next_release_still_updates_the_untouched_skills_and_asks_only_about_what_changed_again(self):
        self.settle(); self.skills()
        nxt = dict(self.now); nxt["t3-new-thread"] += "\nA new rule in the next release.\n"; nxt["t3-usage"] += "\nThe next release changed this skill again.\n"
        self.release(self.tmp / "next", "v9.9.9", nxt)
        r = self.skills(tag="v9.9.9", src=self.tmp / "next"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 changed, 0 placeholders, 2 yours, 1 both", r.stdout, r.stdout)
        self.assertIn("skill changed: t3-new-thread", r.stdout); self.assertIn("skill changed: t3-install-tools", r.stdout)
        self.assertIn("skill yours: t3-digest", r.stdout); self.assertIn("skill yours: t3-waiting", r.stdout)
        self.assertRegex(r.stdout, r"skill both: t3-usage .*since v0\.9\.0", "asked again, and still compared with the release the owner's edit was made on")
        same = dict(self.now); same["t3-new-thread"] += "\nA new rule in the next release.\n"
        self.release(self.tmp / "quiet", "v9.9.8", same)
        q = self.skills(tag="v9.9.8", src=self.tmp / "quiet")
        self.assertRegex(q.stdout, r"skill yours: t3-usage .*left as it is by your choice", "a release that didn't touch the kept skill doesn't ask"); self.assertNotIn("ASK:", q.stdout)

    def test_the_update_skill_itself_is_never_taken_for_an_owner_edit_because_of_its_pins_and_cannot_be_kept(self):
        rows = re.search(r"PINNED = \{\n(.*?)\n\}", FETCHER, re.S).group(1).split(",\n")
        embedded = self.now["t3-install-tools"] + "\n````python\n" + FETCHER + "````\n"
        shutil.rmtree(self.rels / self.OLD); self.release(self.rels / self.OLD, self.OLD, {**self.now, "t3-install-tools": embedded})
        shuffled = embedded.replace(",\n".join(rows), ",\n".join(rows[1:] + rows[:1])).replace(f'PIN = "{self.ver}"', 'PIN = "v0.9.0"')
        self.put("t3-install-tools", shuffled)   # an older copy: another pin, and its rows in another order
        r = self.skills(); self.assertIn("skill changed: t3-install-tools", r.stdout, r.stdout + r.stderr); self.assertNotIn("your edit is kept", r.stdout)
        k = self.fetch("keep", "t3-install-tools", self.ver); self.assertNotEqual(k.returncode, 0); self.assertIn("CANNOT_KEEP", k.stdout + k.stderr)

    def test_an_edited_update_skill_keeps_the_edit_and_only_its_pins_move_with_no_question(self):
        for n in ("t3-status", "t3-digest", "t3-usage", "t3-waiting"): self.put(n, self.now[n])
        self.put("t3-install-tools", self.now["t3-install-tools"] + "\nMy own note about installing.\n")
        r = self.skills(); self.assertIn("skill yours: t3-install-tools", r.stdout, r.stdout + r.stderr); self.assertNotIn("ASK:", r.stdout)
        self.release(self.tmp / "next", "v9.9.9", dict(self.now))
        r = self.skills("--write", tag="v9.9.9", src=self.tmp / "next"); self.assertNotIn("ASK:", r.stdout, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"skill changed: t3-install-tools .*your edit is kept")
        p = self.plan("v9.9.9"); self.assertEqual([e["id"] for e in p["apply_in_order"]], ["t3-install-tools"]); self.assertEqual(p["ask_the_owner"], [])
        self.save("t3-install-tools", "t3-install-tools.json", "v9.9.9")
        text = (self.live / "t3-install-tools" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("My own note about installing.", text); self.assertIn(self.pin_line("v9.9.9", self.tmp / "next"), text)
        self.assertEqual((self.sync / "v9.9.9" / "t3tots_fetch.py").read_bytes(), b"# fetcher of v9.9.9\n")
        for _ in range(2):
            r = self.skills(tag="v9.9.9", src=self.tmp / "next")
            self.assertIn("skill yours: t3-install-tools", r.stdout, r.stdout + r.stderr); self.assertNotIn("ASK:", r.stdout)

    def test_an_edited_update_skill_that_the_release_also_changed_is_asked_about_and_cannot_be_kept(self):
        self.put("t3-install-tools", self.now["t3-install-tools"] + "\nMy own note about installing.\n"); self.skills()
        nxt = dict(self.now); nxt["t3-install-tools"] = nxt["t3-install-tools"].replace("## Box copy", "## Box copy\nA new line from the release.", 1)
        self.release(self.tmp / "next", "v9.9.9", nxt)
        self.skills("--write", tag="v9.9.9", src=self.tmp / "next")
        e = {x["id"]: x for x in self.plan("v9.9.9")["ask_the_owner"]}["t3-install-tools"]
        self.assertFalse(e["keep_mine_allowed"]); self.assertFalse(e["overlap"])
        body = json.loads((self.sync / "v9.9.9" / e["keep_my_edit"]).read_text())["body"]
        self.assertIn("My own note about installing.", body); self.assertIn("A new line from the release.", body); self.assertIn(self.pin_line("v9.9.9", self.tmp / "next"), body)

    def test_a_fetcher_that_does_not_match_the_release_stops_the_update_before_anything_is_written(self):
        self.put("t3-install-tools", "---\nname: t3-install-tools\ndescription: x\n---\nolder\n")
        self.release(self.tmp / "next", "v9.9.9", dict(self.now))
        (self.tmp / "next" / "scripts" / "t3tots_fetch.py").write_bytes(b"tampered\n")
        shutil.rmtree(self.rels / self.OLD); self.release(self.rels / self.OLD, self.OLD, {**self.now, "t3-install-tools": (self.live / "t3-install-tools" / "SKILL.md").read_text()})
        r = self.skills("--write", tag="v9.9.9", src=self.tmp / "next")
        self.assertNotEqual(r.returncode, 0); self.assertIn("HASH_MISMATCH scripts/t3tots_fetch.py", r.stderr); self.assertFalse((self.sync / "v9.9.9").exists())

    def test_going_back_to_a_release_with_the_fetcher_inside_the_skill_prepares_that_fetcher(self):
        for n in ("t3-status", "t3-digest", "t3-usage", "t3-waiting"): self.put(n, self.now[n])
        self.skills()
        old = {**self.now, "t3-install-tools": self.now["t3-install-tools"] + "\n````python\n" + FETCHER + "````\n"}
        folder = self.tmp / "back"; self.release(folder, "v0.8.0", old)
        m = json.loads((folder / "manifest.json").read_text()); m["files"] = [f for f in m["files"] if f["kind"] != "fetcher"]
        (folder / "manifest.json").write_text(json.dumps(m)); shutil.rmtree(folder / "scripts")
        r = self.skills("--write", tag="v0.8.0", src=folder); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([e["id"] for e in self.plan("v0.8.0")["apply_in_order"]], ["t3-install-tools"])
        self.assertIn('; PIN = "v0.8.0"', (self.sync / "v0.8.0" / "t3tots_fetch.py").read_text(encoding="utf-8"))

    def test_a_skill_whose_history_cannot_be_read_is_asked_about_never_replaced(self):
        self.put("t3-templates", self.now["t3-templates"] + "\nMy own rule.\n")
        r = self.fetch("skills", self.ver, "--from", str(ROOT), "--base", "v0.1.0", "--write")   # that release can't be read from this folder
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertRegex(r.stdout, r"skill both: t3-templates .*can't be read")
        p = self.plan(); self.assertNotIn("t3-templates", [e["id"] for e in p["apply_in_order"]])
        e = {x["id"]: x for x in p["ask_the_owner"]}["t3-templates"]; self.assertNotIn("keep_my_edit", e); self.assertNotIn("your_edit", e)
        self.assertIn("My own rule.", (pathlib.Path(p["backups"]) / "t3-templates.SKILL.md").read_text(encoding="utf-8"))

    def test_a_state_file_that_cannot_be_trusted_never_leads_to_a_silent_replace(self):
        self.skills()
        for junk in ("[]", "{not json", '{"t3-usage": 5}'):
            (self.sync / "skills-state.json").write_text(junk)
            r = self.skills("--write"); self.assertEqual(r.returncode, 0, junk + r.stdout + r.stderr)
            self.assertEqual([e["id"] for e in self.plan()["apply_in_order"]], ["t3-status"], junk)
            self.assertEqual(sorted(e["id"] for e in self.plan()["ask_the_owner"]), ["t3-digest", "t3-usage", "t3-waiting"], junk)

    def test_skipping_one_update_never_makes_another_skill_look_edited(self):
        for n in ("t3-status", "t3-digest", "t3-usage", "t3-waiting"): self.put(n, self.now[n])
        self.skills()
        v2 = dict(self.now); v2["t3-new-thread"] += "\nNew in v2.\n"; v2["t3-watch"] += "\nNew in v2.\n"
        self.release(self.tmp / "v2", "v9.9.2", v2); self.skills("--write", tag="v9.9.2", src=self.tmp / "v2")
        self.save("t3-new-thread", "t3-new-thread.json", "v9.9.2")   # applied; t3-watch was skipped
        self.skills(tag="v9.9.2", src=self.tmp / "v2")
        v3 = dict(v2); v3["t3-new-thread"] += "\nNew in v3.\n"
        self.release(self.tmp / "v3", "v9.9.3", v3)
        r = self.skills(tag="v9.9.3", src=self.tmp / "v3")
        self.assertIn("skill changed: t3-new-thread", r.stdout, r.stdout + r.stderr); self.assertIn("skill changed: t3-watch", r.stdout)
        self.assertIn("0 yours, 0 both", r.stdout); self.assertNotIn("ASK:", r.stdout)

    def test_a_saved_copy_is_recognised_at_the_next_release_even_when_no_check_ran_in_between(self):
        self.skills("--write"); ask = {e["id"]: e for e in self.plan()["ask_the_owner"]}
        self.save("t3-status", "t3-status.json")                    # applied from the plan
        self.save("t3-usage", ask["t3-usage"]["take_new"])           # the owner took the new one
        self.save("t3-digest", ask["t3-digest"]["keep_my_edit"])     # the owner kept their edit on the new version
        self.assertIn("My note at the top.", (self.sync / self.ver / ask["t3-digest"]["merged_vs_new"]).read_text())
        nxt = dict(self.now)
        for n in ("t3-status", "t3-usage", "t3-digest"): nxt[n] += "\nNew in the next release.\n"
        self.release(self.tmp / "next", "v9.9.9", nxt)
        r = self.skills(tag="v9.9.9", src=self.tmp / "next"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skill changed: t3-status", r.stdout, r.stdout); self.assertIn("skill changed: t3-usage", r.stdout, "it is the plain release copy now")
        self.assertRegex(r.stdout, r"skill both: t3-digest \(\+\d+/-0 lines by you, .*since " + re.escape(self.ver), "only the owner's own lines count as theirs")

    def test_box_tools_already_on_this_release_say_nothing_about_a_skill_that_differs(self):
        for n in ("t3-status", "t3-digest", "t3-waiting"): self.put(n, self.now[n])
        self.put("t3-usage", (self.rels / self.OLD / "skills" / "t3-usage" / "SKILL.md").read_text(encoding="utf-8"))   # an untouched copy of the older release
        box = self.tmp / "box"; box.mkdir(); (box / "VERSION").write_text(self.ver + "\n")
        r = self.fetch("skills", self.ver, "--from", str(ROOT), "--write"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertRegex(r.stdout, r"skill both: t3-usage .*can't be read"); self.assertNotIn("skill yours: t3-usage", r.stdout)
        self.assertEqual(self.plan()["apply_in_order"], [])

    def test_only_the_exact_template_text_is_a_placeholder_so_one_the_owner_added_to_is_asked_about(self):
        for n in ("t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        self.put("t3-status", self.stub("t3-status", "v1.4.30"))                                        # an older template's placeholder
        self.put("t3-watch", self.header("t3-watch", "Follow t3-tots-rules.\n\nFull skill: skills/t3-watch/SKILL.md in github.com/Deepusleepy/t3-tots release v1.4.28.\n"))
        self.put("t3-usage", self.stub("t3-usage", extra="MY RULE: always answer in Spanish.\n"))         # the owner added a line to theirs
        self.put("t3-sync", self.stub("t3-update"))                                                     # it names another skill
        self.put("t3-templates", "---\nname: t3-templates\ndescription: Mine.\n---\nMy own short version. See skills/t3-templates/SKILL.md.\n")
        r = self.skills("--write", "--placeholders"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skill placeholder: t3-status", r.stdout); self.assertIn("skill placeholder: t3-watch", r.stdout)
        for mine in ("t3-usage", "t3-sync", "t3-templates"): self.assertRegex(r.stdout, "skill both: " + mine, r.stdout)   # not a template's text: asked about
        self.assertEqual(sorted(e["id"] for e in self.plan(self.ver + "-placeholders")["apply_in_order"]), ["t3-status", "t3-watch"])
        self.skills("--write"); p = self.plan()
        self.assertEqual(sorted(e["id"] for e in p["apply_in_order"]), ["t3-status", "t3-watch"])
        self.assertEqual(sorted(e["id"] for e in p["ask_the_owner"]), ["t3-sync", "t3-templates", "t3-usage"]); self.assertEqual(p["yours_kept"], [])
        self.assertIn("MY RULE", (pathlib.Path(p["backups"]) / "t3-usage.SKILL.md").read_text(encoding="utf-8"))

    def test_a_sealed_template_copy_is_a_placeholder_in_any_wording_until_one_character_changes(self):
        for n in ("t3-status", "t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        short = "My own wording for a short copy.\n\nRead the full skill on GitHub before any step.\n"
        signed = self.sign("t3-watch", short); self.assertRegex(signed, r"\n\[T3 Tots template copy, check [0-9a-f]{64}\]\n$")
        cases = {"t3-watch": signed,                                                        # as shipped
                 "t3-sync": self.sign("t3-sync", short).replace("\n", "\r\n"),             # the platform stored other line ends
                 "t3-update": self.sign("t3-update", short).replace("copy.\n", "copy.  \n") + "\n\n",  # trailing spaces and blank lines
                 "t3-templates": self.sign("t3-templates", short).replace("My own", "My OWN"),            # the owner changed one word
                 "t3-new-thread": self.sign("t3-new-thread", short).rsplit("\n[", 1)[0] + "\n",          # the seal line is gone
                 "t3-handoff": self.sign("t3-watch", short),                                              # another skill's sealed copy
                 "t3-checkup": self.sign("t3-checkup", short).replace("\n[T3", "\nMY RULE: answer in Spanish.\n[T3")}  # a line added above the seal
        for sid, body in cases.items(): self.put(sid, self.header(sid, body))
        r = self.skills("--write"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for sid in ("t3-watch", "t3-sync", "t3-update"): self.assertIn(f"skill placeholder: {sid}", r.stdout, r.stdout)
        for sid in ("t3-templates", "t3-new-thread", "t3-handoff", "t3-checkup"): self.assertNotIn(f"skill placeholder: {sid}", r.stdout, r.stdout)
        p = self.plan(); self.assertEqual(sorted(e["id"] for e in p["apply_in_order"]), ["t3-sync", "t3-update", "t3-watch"])
        kept = set(p["yours_kept"]) | {e["id"] for e in p["ask_the_owner"]}
        self.assertEqual(kept, {"t3-templates", "t3-new-thread", "t3-handoff", "t3-checkup"}, "each is the owner's: kept or asked about, never replaced")

    def test_a_template_copy_with_an_edited_description_is_the_owners_sealed_or_not(self):
        for n in ("t3-status", "t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        short = "A short copy.\n"
        self.put("t3-watch", self.header("t3-watch", self.sign("t3-watch", short), "MINE: only watch on weekdays."))           # sealed body, edited description
        self.put("t3-sync", self.header("t3-sync", self.stub("t3-sync").split("\n---\n", 1)[1], "MINE: never sync on Fridays."))  # an old template's text, edited description
        self.put("t3-update", self.header("t3-update", self.sign("t3-update", short)))                                          # sealed and untouched
        r = self.skills("--write", "--placeholders"); self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("skill placeholder: t3-update", r.stdout, r.stdout)
        for mine in ("t3-watch", "t3-sync"): self.assertNotIn(f"skill placeholder: {mine}", r.stdout, r.stdout)
        self.assertEqual([e["id"] for e in self.plan(self.ver + "-placeholders")["apply_in_order"]], ["t3-update"])

    def test_sign_gives_one_seal_for_a_body_or_a_whole_skill_file_and_it_survives_how_a_platform_stores_text(self):
        for n in ("t3-status", "t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        body = "Caf\u00e9 rules.\nSecond line.\n"
        signed = self.sign("t3-watch", body)
        self.assertEqual(self.sign("t3-watch", self.header("t3-watch", body)), signed, "the header's description is used when no --description is given")
        import unicodedata
        self.put("t3-watch", self.header("t3-watch", unicodedata.normalize("NFD", signed)))   # the same characters, spelled the other way
        self.assertIn("skill placeholder: t3-watch", self.skills().stdout)
        r = subprocess.run([sys.executable, str(self.f), "sign", "t3-watch"], input=b"a body with no header and no description\n", capture_output=True)
        self.assertNotEqual(r.returncode, 0); self.assertIn("USAGE", (r.stdout + r.stderr).decode())

    def test_a_skill_edited_after_the_plan_was_made_is_caught_before_it_is_applied_and_backed_up(self):
        for n in ("t3-status", "t3-digest", "t3-waiting"): self.put(n, self.now[n])
        self.put("t3-usage", (self.rels / self.OLD / "skills" / "t3-usage" / "SKILL.md").read_text(encoding="utf-8"))   # untouched, on the older release
        self.skills("--write"); self.assertIn("t3-usage", [e["id"] for e in self.plan()["apply_in_order"]])
        ok = self.fetch("recheck", str(self.sync / self.ver)); self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr); self.assertIn("OK nothing changed", ok.stdout)
        self.put("t3-usage", (self.live / "t3-usage" / "SKILL.md").read_text(encoding="utf-8") + "\nA rule I added while the plan was waiting.\n")
        r = self.fetch("recheck", str(self.sync / self.ver)); self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("CHANGED t3-usage", r.stdout); folder = pathlib.Path(re.search(r"backed up in (.+)$", r.stdout.strip()).group(1))
        self.assertIn("A rule I added while the plan was waiting.", (folder / "t3-usage.SKILL.md").read_text(encoding="utf-8"))
        one = self.fetch("recheck", str(self.sync / self.ver), "t3-digest"); self.assertEqual(one.returncode, 0, "only the named skill is looked at")

    def test_two_runs_in_the_same_second_never_share_a_backup_folder(self):
        a = self.skills("--write"); first = self.plan()["backups"]
        self.put("t3-usage", (self.live / "t3-usage" / "SKILL.md").read_text(encoding="utf-8") + "\nEdited between the two runs.\n")
        b = self.skills("--write"); second = self.plan()["backups"]
        self.assertNotEqual(first, second); self.assertNotIn("Edited between", (pathlib.Path(first) / "t3-usage.SKILL.md").read_text(encoding="utf-8"))
        self.assertIn("Edited between", (pathlib.Path(second) / "t3-usage.SKILL.md").read_text(encoding="utf-8"))

    def test_a_placeholders_only_run_leaves_the_choices_still_waiting_for_the_owner(self):
        self.skills("--write"); before = self.plan()["ask_the_owner"]; self.assertEqual(len(before), 3)
        self.skills("--write", "--placeholders")
        self.assertEqual(self.plan()["ask_the_owner"], before); self.assertTrue((self.sync / self.ver / before[0]["take_new"]).exists())

    def test_naming_the_release_being_checked_as_the_base_says_nothing_about_a_skill(self):
        for n in ("t3-status", "t3-digest", "t3-waiting"): self.put(n, self.now[n])
        self.put("t3-usage", (self.rels / self.OLD / "skills" / "t3-usage" / "SKILL.md").read_text(encoding="utf-8"))   # an untouched copy of the older release
        r = self.fetch("skills", self.ver, "--from", str(ROOT), "--base", self.ver)
        self.assertRegex(r.stdout, r"skill both: t3-usage .*can't be read", r.stdout + r.stderr); self.assertNotIn("skill yours: t3-usage", r.stdout)

    def test_keep_mine_holds_at_the_next_release_with_no_check_in_between(self):
        self.skills("--write"); k = self.fetch("keep", "t3-usage", self.ver); self.assertIn("OK t3-usage", k.stdout, k.stdout + k.stderr)
        same = dict(self.now); same["t3-new-thread"] += "\nA new rule in the next release.\n"
        self.release(self.tmp / "quiet", "v9.9.8", same)
        q = self.skills(tag="v9.9.8", src=self.tmp / "quiet")
        self.assertRegex(q.stdout, r"skill yours: t3-usage .*left as it is by your choice", q.stdout + q.stderr); self.assertNotRegex(q.stdout, r"skill both: t3-usage")

    def test_state_records_of_the_wrong_shape_are_dropped_not_crashed_on(self):
        self.skills()
        for junk in ('{"t3-usage": {"offered": "x"}}', '{"t3-usage": {"kept": "v1"}}', '{"t3-usage": {"tag": 5}}', '{"t3-usage": {"offered": {"tag": "v1"}}}'):
            (self.sync / "skills-state.json").write_text(junk)
            r = self.skills(); self.assertEqual(r.returncode, 0, junk + r.stdout + r.stderr); self.assertNotIn("Traceback", r.stderr, junk)
            self.assertRegex(r.stdout, r"skill both: t3-usage", junk)

    def test_yes_but_skip_is_remembered_so_a_later_check_leaves_the_skipped_skill_alone(self):
        for n in ("t3-status", "t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        self.skills()
        v2 = dict(self.now); v2["t3-watch"] += "\nNew in v2.\n"
        self.release(self.tmp / "v2", "v9.9.2", v2); self.skills("--write", tag="v9.9.2", src=self.tmp / "v2")
        k = self.fetch("keep", "t3-watch", "v9.9.2"); self.assertIn("OK t3-watch", k.stdout, k.stdout + k.stderr)   # "yes, but skip t3-watch"
        r = self.skills("--write", tag="v9.9.2", src=self.tmp / "v2")
        self.assertRegex(r.stdout, r"skill yours: t3-watch .*left as it is by your choice"); self.assertNotIn("t3-watch", [e["id"] for e in self.plan("v9.9.2")["apply_in_order"]])
        v3 = dict(v2); v3["t3-watch"] += "\nNew in v3.\n"
        self.release(self.tmp / "v3", "v9.9.3", v3)
        self.assertIn("skill changed: t3-watch", self.skills(tag="v9.9.3", src=self.tmp / "v3").stdout, "a later release changed it again, and it was never edited: it updates")

    def test_a_sealed_copy_survives_a_platform_that_reflows_blank_lines(self):
        for n in ("t3-status", "t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        signed = self.sign("t3-watch", "First line.\n\nSecond line.\n")
        self.put("t3-watch", self.header("t3-watch", signed.replace("\n\n", "\n")))     # a blank line was dropped
        self.put("t3-sync", self.header("t3-sync", self.sign("t3-sync", "First line.\n\nSecond line.\n").replace("Second", "2nd")))   # a word was changed
        r = self.skills(); self.assertIn("skill placeholder: t3-watch", r.stdout, r.stdout); self.assertNotIn("skill placeholder: t3-sync", r.stdout)

    def test_odd_files_are_read_not_tripped_over(self):
        for n in ("t3-status", "t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        (self.live / "t3-watch" / "SKILL.md").write_bytes(b"\xef\xbb\xbf" + self.header("t3-watch", self.sign("t3-watch", "A short copy.\n")).encode("utf-8"))   # a byte-order mark
        self.put("t3-sync", self.stub("t3-sync", "v1.4.30").replace("Follow t3-tots-rules.\n", "Follow t3-tots-rules.  \n"))                              # an old template's text with spaces at a line end
        (self.live / "t3-update" / "SKILL.md").write_bytes(self.now["t3-update"].encode("utf-8") + b"\n\xff\xfe not text\n")                               # not valid UTF-8
        r = self.skills(); self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertNotIn("Traceback", r.stderr)
        self.assertIn("skill placeholder: t3-watch", r.stdout, r.stdout); self.assertIn("skill placeholder: t3-sync", r.stdout)
        self.assertRegex(r.stdout, r"skill both: t3-update", "it differs, so it is asked about; the other skills are still looked at")

    def test_a_note_that_looks_like_the_pin_line_is_left_as_the_owner_wrote_it(self):
        for n in ("t3-status", "t3-digest", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        self.skills()
        head, _, rest = self.now["t3-install-tools"].partition("\n---\n")
        self.put("t3-install-tools", head + "\n---\nRemember PIN = \"local-only\".\n" + rest)
        self.release(self.tmp / "next", "v9.9.9", dict(self.now))
        self.skills("--write", tag="v9.9.9", src=self.tmp / "next")
        body = json.loads((self.sync / "v9.9.9" / "t3-install-tools.json").read_text())["body"]
        self.assertIn('Remember PIN = "local-only".', body); self.assertIn(self.pin_line("v9.9.9", self.tmp / "next"), body)

    def test_the_placeholder_hint_names_the_installed_release_not_a_newer_one_being_checked(self):
        box = self.tmp / "box"; box.mkdir(); (box / "VERSION").write_text(self.ver + "\n")
        self.release(self.tmp / "next", "v9.9.9", dict(self.now))
        r = self.skills(tag="v9.9.9", src=self.tmp / "next")   # a check against a newer release, as the weekly run does
        self.assertIn(f"skills {self.ver} --write --placeholders", r.stdout, r.stdout + r.stderr); self.assertNotIn("skills v9.9.9 --write", r.stdout)
        (box / "VERSION").unlink()
        r = self.skills(tag="v9.9.9", src=self.tmp / "next")
        self.assertIn("skills v9.9.9 --write --placeholders", r.stdout, "with no box tools yet, the release being checked is all there is")

    def test_keep_my_edit_carries_an_edited_name_or_description_too(self):
        for n in ("t3-status", "t3-waiting", "t3-usage"): self.put(n, self.now[n])
        base = (self.rels / self.OLD / "skills" / "t3-digest" / "SKILL.md").read_text(encoding="utf-8")
        self.put("t3-digest", base.replace("description: >-\n", "description: >-\n  MINE:", 1))   # only the description was edited
        self.skills("--write"); e = {x["id"]: x for x in self.plan()["ask_the_owner"]}["t3-digest"]
        self.assertIn("MINE:", (self.sync / self.ver / e["your_edit"]).read_text(), "the owner's edit is shown even when the body is untouched")
        merged = json.loads((self.sync / self.ver / e["keep_my_edit"]).read_text())
        self.assertTrue(merged["description"].startswith("MINE:"), merged["description"]); self.assertNotIn(self.old_line.strip(), merged["body"])

    def test_merge_joins_changes_on_neighbouring_lines_and_refuses_ones_that_meet(self):
        ns = {}; exec(FETCHER[FETCHER.index("def merge3("):FETCHER.index("pick = lambda")], {"difflib": __import__("difflib")}, ns); m3 = ns["merge3"]
        self.assertEqual(m3(list("abc"), list("Abc"), list("aBc")), list("ABc"), "one changed line each, side by side")
        self.assertEqual(m3(list("abc"), list("xabc"), list("abcy")), list("xabcy"), "one added at the start, one at the end")
        self.assertIsNone(m3(list("abc"), list("aXbc"), list("aYbc")), "both added at the same place")
        self.assertIsNone(m3(list("abc"), list("aXc"), list("aYc")), "both changed the same line")
        self.assertIsNone(m3(list("abc"), list("aXbc"), list("aBc")), "an added line right at a changed one")
        self.assertEqual(m3(list("aab"), list("aaXb"), list("Aab")), list("AaXb"), "repeated lines")

    def test_an_edit_that_only_changes_indentation_counts_as_an_edit(self):
        lines = self.now["t3-templates"].split("\n"); i = max(k for k, l in enumerate(lines) if l.startswith("- "))
        lines[i] = "  " + lines[i]; self.put("t3-templates", "\n".join(lines))
        self.assertRegex(self.skills().stdout, r"skill both: t3-templates", "it is not taken for an untouched copy")

    def test_fetcher_missing_args_print_usage_and_parallel_http_install_works(self):
        for bad in (["--from"], ["update"], ["emit", "macos"], ["hashes"], ["recheck"], ["rebase", "t3-status"], ["keep", "t3-status"], ["sign"]):
            r = run(self.f, *bad, dst=self.tmp / "dst")
            self.assertNotEqual(r.returncode, 0, bad)
            self.assertIn("USAGE:", r.stdout + r.stderr, bad)
            self.assertNotIn("Traceback", r.stdout + r.stderr, bad)
        import http.server, threading
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT), **k)
            def log_message(self, *a): pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
        try:
            dst = self.tmp / "http-dst"
            env = {**os.environ, "T3TOTS_DST": str(dst), "T3TOTS_RAW_BASE": f"http://127.0.0.1:{srv.server_address[1]}/"}
            r = subprocess.run([sys.executable, str(self.f), "box"], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn(f"OK {self.ver}: {len(TOOLS)} files verified", r.stdout)
        finally:
            srv.shutdown(); srv.server_close()


class AideCustomizations(unittest.TestCase):
    def test_t3node_version_gate_and_path_iteration(self):
        import runpy
        from unittest import mock
        launch = runpy.run_path(str(ROOT / "tools/t3node.py"))
        candidate = pathlib.Path(sys.executable)
        with mock.patch.object(subprocess, "check_output", return_value=b"v20.19.1\n"):
            self.assertIsNone(launch["node_version"](candidate))
        with mock.patch.object(subprocess, "check_output", return_value=b"v22.0.0\n"):
            self.assertEqual(launch["node_version"](candidate), "v22.0.0")
        with tempfile.TemporaryDirectory() as d:
            d1, d2 = pathlib.Path(d) / "old", pathlib.Path(d) / "new"
            d1.mkdir(); d2.mkdir()
            name = "node.exe" if os.name == "nt" else "node"
            f1, f2 = d1 / name, d2 / name
            f1.write_bytes(b""); f2.write_bytes(b"")
            if os.name != "nt":
                os.chmod(f1, 0o755); os.chmod(f2, 0o755)
            found = list(launch["nodes_on_path"](f"{d1}{os.pathsep}{d2}"))
            self.assertEqual(found, [f1, f2])

    def test_t3node_configured_node_works_off_path_and_windows_wrappers_use_it(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not on PATH")
        ver = subprocess.check_output([node, "--version"], text=True).strip()
        if int(ver.lstrip("v").split(".")[0]) < 22:
            self.skipTest(f"PATH node is {ver} (< 22)")
        with tempfile.TemporaryDirectory(prefix="t3 tots node ") as directory:
            folder = pathlib.Path(directory)
            launcher = folder / "t3node.py"
            shutil.copyfile(ROOT / "tools/t3node.py", launcher)
            for tool in ("t3ctl", "t3listen"):
                (folder / tool).write_text("console.log(process.argv[1], process.argv[2]);", encoding="utf-8")
            run_n = lambda *a, **kw: subprocess.run([sys.executable, str(launcher), *a], capture_output=True, text=True, **kw)
            self.assertEqual(run_n("--configure", node).returncode, 0)
            self.assertEqual((folder / "node-path").read_text(encoding="utf-8").strip(), str(pathlib.Path(node)))
            python_path = [str(pathlib.Path(sys.executable).parent)]
            if os.name == "nt":
                py = shutil.which("py")
                if py: python_path.append(str(pathlib.Path(py).parent))
                python_path.append(str(pathlib.Path(os.environ["SystemRoot"]) / "System32"))
            env = {**os.environ, "PATH": os.pathsep.join(python_path)}
            off_path = run_n("t3ctl", "hello world", env=env)
            self.assertEqual(off_path.returncode, 0, off_path.stderr)
            self.assertIn("t3ctl hello world", off_path.stdout)
            if os.name == "nt":
                for tool in ("t3ctl", "t3listen"):
                    wrapper = tool + ".cmd"
                    shutil.copyfile(ROOT / "tools/windows" / wrapper, folder / wrapper)
                    res = subprocess.run([os.environ["ComSpec"], "/d", "/c", ".\\" + wrapper, "hello world"],
                                         cwd=folder, env=env, capture_output=True, text=True)
                    self.assertEqual(res.returncode, 0, res.stderr)
                    self.assertIn(tool + " hello world", res.stdout)

    def test_fetcher_semver_and_aide_revision_ordering(self):
        ns = {}
        start = FETCHER.index("def vt(v):")
        end = FETCHER.index("cmd = args[0]")
        exec(FETCHER[start:end], {"re": re}, ns)
        vt = ns["vt"]
        ordered = [
            "v1.5.2-alpha.1",
            "v1.5.2-beta.1",
            "v1.5.2-rc.1",
            "v1.5.2-rc.2",
            "v1.5.2",
            "v1.5.2-aide.1-rc.1",
            "v1.5.2-aide.1",
            "v1.5.2-aide.2",
            "v1.5.2-aide.10",
            "v1.6.1-rc.1",
            "v1.6.1",
            "v1.6.1-aide.1",
        ]
        for a, b in zip(ordered, ordered[1:]):
            self.assertLess(vt(a), vt(b), f"expected {a} < {b}")
        self.assertEqual(vt("v1.6.1+build.99"), vt("v1.6.1"))

    def test_windows_emit_configures_t3node_gracefully(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3tots-emit-"))
        try:
            f = fetcher(tmp); dst = tmp / "box"
            r = run(f, "box", "--from", str(ROOT), dst=dst)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            win = run(f, "emit", "windows", "~\\t3-tots", dst=dst).stdout
            self.assertIn("t3node.py", win)
            self.assertIn("--configure", win)
            self.assertIn("https://raw.githubusercontent.com/zijun1992/t3-Aide/", win)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=1)
