#!/usr/bin/env python3
"""tools/cleanup/scan.py --dupes: duplicates are found, and secret, key, .env, .ssh and token files are never opened or hashed."""
import builtins, importlib.util, io, json, ntpath, os, pathlib, posixpath, runpy, shutil, subprocess, sys, tempfile, unittest, contextlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCAN = str(ROOT / "tools" / "cleanup" / "scan.py")


class Dupes(unittest.TestCase):
    def test_dupes_skip_sensitive_paths_before_opening(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        body = b"same bytes " * 20000
        plain = ["a/movie.bin", "b/movie copy.bin", "author.md", "docs/authority.bin"]
        sensitive = ["secrets/movie.bin", ".ssh/id_backup", "app/.env", "app/.env.development", "MyToken.bin", "keys/server.pem", "auth/cache.bin", "googleAuth.bin", "x/id_ed25519", "HTTPAuth.bin", "getHTTPAuth.ts", "XMLAuth.bin"]
        for rel in plain + sensitive:
            p = tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(body)
        opened, real_open = [], builtins.open
        def spy(f, *a, **k):
            opened.append(os.fspath(f)) if not isinstance(f, int) else None; return real_open(f, *a, **k)
        out, argv = io.StringIO(), sys.argv
        sys.argv = [SCAN, str(tmp), "--dupes", "--dupe-min-mb", "0.01", "--jobs", "1"]
        try:
            builtins.open = spy
            with contextlib.redirect_stdout(out): runpy.run_path(SCAN, run_name="__main__")
        finally:
            builtins.open = real_open; sys.argv = argv
        rel = lambda p: pathlib.PurePath(os.path.relpath(p, tmp)).as_posix()
        dup = [sorted(rel(p) for p in g["paths"]) for g in json.loads(out.getvalue())["results"][0]["duplicates"]]
        self.assertEqual(dup, [sorted(plain)])
        touched = {rel(p) for p in opened if p.startswith(str(tmp))}
        self.assertFalse(touched & set(sensitive), touched & set(sensitive))


class CleanupSuggestions(unittest.TestCase):
    OLD = 1_600_000_000

    def setUp(self):
        self.tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-tips-")))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        spec = importlib.util.spec_from_file_location("scan_tips", SCAN)
        self.scan = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.scan)

    def add(self, rel, size=1000, old=True):
        p = self.tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x" * size)
        if old: os.utime(p, (self.OLD, self.OLD))
        return p

    def results(self, **options):
        a = type("A", (), {"min_gb": 10, "share": 0.5, "max_depth": 8, "stale_days": 30, "dupes": False, "dupe_min_mb": 0.0001, "big_mb": 0.0001, "old_days": 30, "jobs": 1, **options})()
        with mock.patch.object(self.scan, "STALE_MIN_BYTES", 500): return self.scan.scan_one(str(self.tmp), a)

    def stale(self): return sorted(pathlib.Path(x["path"]).relative_to(self.tmp).as_posix() for x in self.results()["stale_artifacts"])

    def test_a_build_folder_needs_a_project_beside_it(self):
        self.add("Photos/build/holiday.raw"); self.add("app/build/out.bin"); self.add("app/CMakeLists.txt")
        self.assertEqual(self.stale(), ["app/build"])

    def test_dependencies_of_a_project_edited_recently_are_not_stale(self):
        for project in ("active", "idle"):
            self.add(f"{project}/package.json"); self.add(f"{project}/node_modules/a/index.js")
            self.add(f"{project}/node_modules/a/package.json"); self.add(f"{project}/node_modules/a/node_modules/b.js")
            self.add(f"{project}/src/main.js", old=project == "idle")
        self.assertEqual(self.stale(), ["idle/node_modules"])

    def test_one_file_with_two_names_is_not_a_duplicate(self):
        real = self.add("a/movie.bin"); (self.tmp / "b").mkdir()
        try: os.link(real, self.tmp / "b" / "movie.bin")
        except OSError: self.skipTest("hard links unsupported here")
        self.assertEqual(self.results(dupes=True)["duplicates"], [])
        copy = self.add("c/movie.bin")
        groups = self.results(dupes=True)["duplicates"]
        self.assertEqual(len(groups), 1); self.assertEqual(len(groups[0]["paths"]), 2); self.assertIn(str(copy), groups[0]["paths"])

    def test_a_project_built_recently_keeps_its_dependencies(self):
        self.add("app/package.json"); self.add("app/node_modules/x.bin"); self.add("app/dist/out.bin", old=False)
        self.assertEqual(self.stale(), [])

    def test_a_build_folder_holding_cloud_only_files_is_not_offered(self):
        self.add("app/package.json"); self.add("app/build/here.bin"); self.add("app/build/cloud/a.bin")
        self.scan.os = CloudFolder(self.scan.os, "cloud", {"st_file_attributes": 0x401020})
        try: self.assertEqual(self.stale(), [])
        finally: self.scan.os = os

    def test_a_file_that_moves_to_the_cloud_during_the_scan_is_not_opened(self):
        self.add("cloud/a.bin"); self.add("here/b.bin")
        class MovedLater(CloudFolder):
            def scandir(self, path): return CloudFolder(self.real, None, {}).scandir(path)
        self.scan.os = MovedLater(os, "cloud", {"st_file_attributes": 0x401020}); opened = []
        with mock.patch.object(self.scan, "open", side_effect=lambda p, *a: opened.append(p) or open(p, *a), create=True):
            try: r = self.results(dupes=True)
            finally: self.scan.os = os
        self.assertEqual([p for p in opened if pathlib.Path(p).parent.name == "cloud"], [])
        self.assertEqual((r["duplicates"], r["cloud_only_skipped"]), ([], 1))

    def test_a_file_found_in_the_cloud_while_comparing_is_no_longer_offered(self):
        self.add("app/package.json", size=10); self.add("app/build/remote/a.bin"); self.add("app/build/b.bin"); self.add("copy/c.bin")
        for name, moves_at in (("the first check", 1), ("the partial read", 2), ("the full read", 3)):
            with self.subTest(moved_before=name):
                class MovedLater(CloudFolder):
                    checks = 0
                    def scandir(self, path): return CloudFolder(self.real, None, {}).scandir(path)
                    def stat(self, path, **k):
                        if pathlib.Path(path).name == "a.bin": self.checks += 1
                        return super().stat(path, **k) if self.checks >= moves_at else self.real.stat(path, **k)
                self.scan.os = MovedLater(os, "remote", {"st_file_attributes": 0x401420})
                try: r = self.results(dupes=True)
                finally: self.scan.os = os
                self.assertEqual(r["stale_artifacts"], [])
                self.assertEqual(sorted(pathlib.Path(x["path"]).name for x in r["big_old_files"]), ["b.bin", "c.bin"])
                self.assertEqual([sorted(pathlib.Path(p).name for p in g["paths"]) for g in r["duplicates"]], [["b.bin", "c.bin"]])
                self.assertEqual(r["cloud_only_skipped"], 1)

    def test_files_that_are_only_in_the_cloud_are_never_opened_or_offered(self):
        for flags in ({"st_file_attributes": 0x401020}, {"st_file_attributes": 0x401420}, {"st_file_attributes": 0x1020}, {"st_flags": 0x40000000}):
            with self.subTest(flags=flags):
                self.add("cloud/a.bin"); self.add("cloud/b.bin"); self.add("here/c.bin"); self.add("here/d.bin")
                self.scan.os = CloudFolder(self.scan.os, "cloud", flags); opened = []
                try:
                    with mock.patch.object(self.scan, "hash_file", side_effect=lambda p, n=None: opened.append(p) or "same"):
                        r = self.results(dupes=True)
                finally: self.scan.os = os
                self.assertEqual({pathlib.Path(p).parent.name for p in opened}, {"here"})
                self.assertEqual({pathlib.Path(x["path"]).parent.name for x in r["big_old_files"]}, {"here"})
                self.assertEqual(r["cloud_only_skipped"], 2)


class CloudFolder:
    """The os module, except that files in one folder look like cloud placeholders."""
    def __init__(self, real, folder, flags): self.real, self.folder, self.flags = real, folder, flags
    def __getattr__(self, name): return getattr(self.real, name)
    def marked(self, st, path):
        fields = {n: getattr(st, n) for n in dir(st) if n.startswith("st_")}
        fields.setdefault("st_file_attributes", 0)
        if pathlib.Path(path).parent.name == self.folder: fields.update(self.flags)
        return type("Stat", (), fields)()
    def stat(self, path, **k): return self.marked(self.real.stat(path, **k), path)
    def scandir(self, path):
        with self.real.scandir(path) as entries:
            return Listing(type("Entry", (), {"path": e.path, "name": e.name, "is_symlink": staticmethod(e.is_symlink),
                                      "stat": staticmethod(lambda follow_symlinks=False, e=e: self.marked(e.stat(follow_symlinks=follow_symlinks), e.path))})() for e in entries)


class Listing(list):
    def __enter__(self): return self
    def __exit__(self, *_): pass


class OtherUsers(unittest.TestCase):
    def scan(self, home, *roots):
        out, argv, env = io.StringIO(), sys.argv, dict(os.environ)
        sys.argv = [SCAN, *map(str, roots), "--jobs", "1", "--min-gb", "0"]
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
        try:
            with contextlib.redirect_stdout(out): runpy.run_path(SCAN, run_name="__main__")
        finally:
            sys.argv = argv; os.environ.clear(); os.environ.update(env)
        return json.loads(out.getvalue())["results"]

    def test_a_wide_scan_never_enters_another_users_home(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        for rel in ("home/me/mine.bin", "home/other/theirs.bin", "home/Shared/all.bin", "data/home2/x.bin"):
            p = tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x" * 300000)
        seen, real_scandir = [], os.scandir
        def spy(path="."):
            seen.append(os.fspath(path)); return real_scandir(path)
        os.scandir = spy
        try: res = self.scan(tmp / "home" / "me", tmp)[0]
        finally: os.scandir = real_scandir
        self.assertEqual(res["other_users_skipped"], 1)
        self.assertFalse([p for p in seen if pathlib.Path(p).name == "other"], "the other account's folder is never listed")
        for kept in ("me", "Shared", "home2"): self.assertTrue([p for p in seen if pathlib.Path(p).name == kept], kept)

    def test_other_accounts_are_recognised_on_every_layout(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3scan-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        out, argv = io.StringIO(), sys.argv
        sys.argv = [SCAN, str(tmp), "--jobs", "1"]
        try:
            with contextlib.redirect_stdout(out): other = runpy.run_path(SCAN, run_name="__main__")["other_user_home"]
        finally: sys.argv = argv
        for path, home, osp, want in [
            ("/Users/other", "/Users/me", posixpath, True), ("/Users/me", "/Users/me", posixpath, False), ("/Users/Shared", "/Users/me", posixpath, False),
            ("/home/other", "/root", posixpath, True), ("/home/other", "/home/me", posixpath, True), ("/home", "/home/me", posixpath, False),
            ("/home/me/code/app/users/alice", "/home/me", posixpath, False), ("/srv/app/users/alice", "/home/me", posixpath, False),
            ("/home/team", "/home/team/me", posixpath, False), ("/data/homes/other", "/data/homes/me", posixpath, False),
            ("D:\\Users\\other", "C:\\Users\\me", ntpath, True), ("C:\\Users\\Other", "c:\\users\\me", ntpath, True), ("C:\\Users\\ME", "c:\\users\\me", ntpath, False),
            ("C:\\Users\\Public", "C:\\Users\\me", ntpath, False), ("C:\\Users\\me\\src\\users\\bob", "C:\\Users\\me", ntpath, False),
        ]:
            self.assertEqual(other(path, home, osp), want, f"{path} with home {home}")

    def test_the_users_own_home_under_another_spelling_is_scanned(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = tmp / "home" / "me" / "a.bin"; p.parent.mkdir(parents=True); p.write_bytes(b"x")
        try: os.symlink(tmp / "home" / "me", tmp / "home" / "alias", target_is_directory=True)
        except OSError: self.skipTest("this account can't create a symlink")
        self.assertNotIn("error", self.scan(tmp / "home" / "me", tmp / "home" / "alias")[0])

    def test_another_account_reached_through_a_link_to_the_accounts_folder_is_skipped(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        for rel in ("home/me/a.bin", "home/other/b.bin"):
            p = tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
        try: os.symlink(tmp / "home", tmp / "alias", target_is_directory=True)
        except OSError: self.skipTest("this account can't create a symlink")
        res = self.scan(tmp / "home" / "me", tmp / "alias")[0]
        self.assertNotIn("error", res); self.assertEqual(res["other_users_skipped"], 1)

    def test_a_root_inside_another_users_home_is_refused(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        for rel in ("home/me/a.bin", "home/other/deep/b.bin"):
            p = tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
        res = self.scan(tmp / "home" / "me", tmp / "home" / "other" / "deep", tmp / "home" / "me")
        self.assertIn("another user", res[0]["error"]); self.assertNotIn("error", res[1])

    def test_deep_tree_counts_files_beyond_the_recursion_limit(self):
        with tempfile.TemporaryDirectory() as root:
            leaf = pathlib.Path(root).joinpath(*(["x"] * 65))
            leaf.mkdir(parents=True)
            (leaf / "data").write_bytes(b"x" * 8_000_000)
            limit = sys.getrecursionlimit()
            try:
                sys.setrecursionlimit(60)
                result = self.scan(root, root)[0]
            finally:
                sys.setrecursionlimit(limit)
            self.assertEqual(result["errors"], 0)
            self.assertEqual(result["tree"]["apparent_gb"], 0.01)

    def test_trailing_slash_on_accounts_root_still_skips_other_users(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        for rel in ("home/me/a.bin", "home/other/b.bin"):
            p = tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
        spec = importlib.util.spec_from_file_location("scan_mod", SCAN)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        env = dict(os.environ)
        os.environ["HOME"] = os.environ["USERPROFILE"] = str(tmp / "home" / "me")
        try:
            a = type("A", (), {"min_gb": 0, "share": 0.05, "max_depth": 4, "stale_days": 90, "dupes": False, "dupe_min_mb": 50, "big_mb": 1000, "old_days": 365})()
            sc = mod.Scanner(a, str(tmp / "home"))
            sc.walk(str(tmp / "home") + os.sep, os.stat(tmp / "home").st_dev)
        finally:
            os.environ.clear(); os.environ.update(env)
        self.assertEqual(len(sc.other_users), 1)

    def test_stale_artifacts_found_inside_small_projects(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-stale-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        proj = tmp / "small-proj"
        nm = proj / "node_modules"
        nested = nm / "pkg" / "node_modules"
        nested.mkdir(parents=True)
        manifest = proj / "package.json"; manifest.write_text("{}", encoding="utf-8")
        pkg_json = nm / "pkg" / "package.json"
        pkg_json.write_text("{}", encoding="utf-8")
        f = nm / "pkg.bin"; f.write_bytes(b"x" * 1000)
        f2 = nested / "inner.bin"; f2.write_bytes(b"y" * 1000)
        old = 1_600_000_000
        for p in (manifest, pkg_json, f, f2, nested, nm): os.utime(p, (old, old))
        spec = importlib.util.spec_from_file_location("scan_mod2", SCAN)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        a = type("A", (), {"min_gb": 10, "share": 0.5, "max_depth": 8, "stale_days": 30, "dupes": False, "dupe_min_mb": 50, "big_mb": 1000, "old_days": 365, "jobs": 1})()
        with mock.patch.object(mod, "STALE_MIN_BYTES", 500):
            res = mod.scan_one(str(tmp), a)
        self.assertEqual(len(res["stale_artifacts"]), 1, res["stale_artifacts"])
        self.assertEqual(pathlib.Path(res["stale_artifacts"][0]["path"]), nm)

    def test_cleanup_inherits_one_machine_but_rejects_ambiguous_drives(self):
        report = ROOT / "tools" / "cleanup" / "make_report.py"
        with tempfile.TemporaryDirectory() as folder:
            src, dst = pathlib.Path(folder) / "plan.json", pathlib.Path(folder) / "report.html"
            item = {"id": "a", "name": "Cache", "path": "C:/cache", "machine": "one", "size_bytes": 4096, "risk": "safe"}
            plan = {"machine": "one", "drives": [{"name": "C:"}], "items": [item]}
            for flags in ([], ["-O"]):
                with self.subTest(flags=flags):
                    def render(items):
                        src.write_text(json.dumps({**plan, "items": items}), encoding="utf-8")
                        return subprocess.run([sys.executable, *flags, str(report), str(src), str(dst)],
                                              capture_output=True, text=True, timeout=10)
                    result = render([item])
                    self.assertEqual(result.returncode, 0, result.stderr)
                    data = json.loads(dst.read_text(encoding="utf-8").split("const P=")[1].split(";const RISK")[0])
                    self.assertEqual(data["drives"][0]["machine"], "one")
                    self.assertEqual(data["drives"][0]["reclaimable_bytes"], 4096)
                    dst.unlink()
                    result = render([item, {**item, "id": "b", "machine": "two"}])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("machine", result.stderr)
                    self.assertFalse(dst.exists())

    def test_make_report_and_report_escape_and_drive_matching(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3rep-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        # make_report.py: title with __DATA__, XSS confidence, case-insensitive drive, longest Unix mount prefix
        mr_spec = importlib.util.spec_from_file_location("mr_mod", str(ROOT / "tools" / "cleanup" / "make_report.py"))
        mr = importlib.util.module_from_spec(mr_spec); mr_spec.loader.exec_module(mr)
        self.assertEqual(mr.guess_drive({"path": "C:\\foo", "machine": "m"}, [{"name": "c:", "machine": "m"}]), "c:")
        self.assertEqual(mr.guess_drive({"path": "/Volumes/Data/a", "machine": "m"}, [{"name": "/", "machine": "m"}, {"name": "/Volumes/Data", "machine": "m"}]), "/Volumes/Data")
        plan_p = tmp / "plan.json"; out_p = tmp / "out.html"
        plan_p.write_text(json.dumps({
            "title": "Plan __DATA__ <tag>", "machine": "m", "date": "2026-12-11",
            "drives": [{"machine": "m", "name": "c:", "total_bytes": 0, "used_bytes": 0}],
            "items": [{"id": "a 1", "name": "x __TITLE__ y", "path": "C:\\tmp\\x", "machine": "m", "size_bytes": 1000, "category": "c", "risk": "safe", "confidence": "50%\"><img src=x onerror=alert(1)>", "what_it_is": "<!--", "where_from": "w", "what_to_know": "k", "command": ""}]
        }), encoding="utf-8")
        mr.main(str(plan_p), str(out_p))
        html_out = out_p.read_text(encoding="utf-8")
        self.assertIn("<title>Plan __DATA__ &lt;tag&gt;</title>", html_out)
        self.assertIn('"name": "x __TITLE__ y"', html_out.split("const P=")[1].split(";const RISK")[0], "a plan field containing __TITLE__ is not rewritten to the page title")
        self.assertNotIn("<!--", html_out.split("const P=")[1].split(";const RISK")[0])
        # report.py: --tz before positional args, md() bold not crossing <code>, T() escaping, preparing badge
        exp_p = tmp / "exp.json"; rep_p = tmp / "rep.html"
        exp_p.write_text(json.dumps({
            "generatedAt": "<bad>", "days": 7, "computer": "box",
            "projects": [{"title": "Demo"}],
            "threads": [{"title": "T1", "spawned": False, "updatedAt": "bad<script>", "status": "preparing", "settled": False, "pendingRequest": False, "actionablePlan": False, "lastError": None, "model": "m", "effort": None, "runs": 1, "commands": 0, "files": [],
                         "conversation": [{"role": "user\" onclick=x", "text": "use `a ** b` and **bold**"}]}]
        }), encoding="utf-8")
        import subprocess
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "report" / "report.py"), "--tz", "UTC", str(exp_p), str(rep_p)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        rhtml = rep_p.read_text(encoding="utf-8")
        self.assertNotIn("<script>", rhtml)
        self.assertNotIn('onclick=x', rhtml)
        self.assertIn("<code>a ** b</code> and <b>bold</b>", rhtml)
        self.assertIn('<span class="b run">running</span>', rhtml)

    def test_hardlinks_count_once_at_root_and_once_per_sibling_subtree(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-hl-")))
        self.addCleanup(shutil.rmtree, tmp, True)
        a = tmp / "a"; b = tmp / "b"; a.mkdir(); b.mkdir()
        src = a / "blob.bin"; src.write_bytes(b"x" * 10_000_000)
        try: os.link(src, b / "blob.bin")
        except OSError: self.skipTest("hardlinks unsupported here")
        with os.scandir(a) as it:
            st = next(it).stat(follow_symlinks=False)
        if st.st_nlink < 2 or not st.st_ino:
            self.skipTest("scandir does not expose hardlink count/inode on this platform")
        out, argv = io.StringIO(), sys.argv
        sys.argv = [SCAN, str(tmp), "--min-gb", "0.005", "--max-depth", "2", "--jobs", "1"]
        try:
            with contextlib.redirect_stdout(out): runpy.run_path(SCAN, run_name="__main__")
        finally:
            sys.argv = argv
        r = json.loads(out.getvalue())["results"][0]
        self.assertEqual(r["hardlinks_counted_once"], 1)
        by_name = {os.path.basename(c["path"]): c["apparent_gb"] for c in r["tree"]["children"]}
        self.assertEqual(by_name.get("a"), 0.01)
        self.assertEqual(by_name.get("b"), 0.01)
        self.assertEqual(r["tree"]["apparent_gb"], 0.01)



class PublicSafetyFixtures(unittest.TestCase):
    """The public-safety scan allows only the exact fixture values in the test files that need them."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("scan_private", ROOT / "scripts" / "scan-private.py")
        cls.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.m)

    def test_repo_test_fixtures_are_clean_and_counted_as_skipped(self):
        for rel, allowed in self.m.TEST_FIXTURES.items():
            skipped = []
            self.assertEqual(self.m.scan([ROOT / rel], [], skipped), [], rel)
            self.assertTrue(skipped, f"{rel} should contain intentional fixtures")
            seen = set()
            for line in (ROOT / rel).read_text(encoding="utf-8", errors="replace").splitlines():
                for _, rx, allow in self.m.PATTERNS:
                    for m in rx.finditer(line):
                        if allow and allow.fullmatch(m.group(0)):
                            continue
                        h = self.m.hashlib.sha256(m.group(0).encode("utf-8")).hexdigest()
                        if h in allowed:
                            seen.add(h)
            self.assertEqual(seen, allowed, f"stale TEST_FIXTURES entries in {rel}")

    def test_the_same_value_outside_its_test_file_is_still_a_leak(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3scan-fixture-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        f = tmp / "notes.md"
        f.write_text("/Users/other\nsk-" + "scheduler-retry-backoff-logic\n", encoding="utf-8")
        self.assertEqual(len(self.m.scan([f], [])), 2)

    def test_a_copy_of_a_test_file_outside_the_repo_is_still_scanned(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3scan-fixture-copy-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        f = tmp / "scan_test.py"
        shutil.copyfile(ROOT / "tests" / "scan_test.py", f)
        self.assertTrue(self.m.scan([f], []), "fixtures are allowed only in their repo path")
        (tmp / "tests").mkdir(); shutil.copyfile(ROOT / "tests" / "scan_test.py", tmp / "tests" / "scan_test.py")
        old = os.getcwd()
        try:
            os.chdir(tmp)
            self.assertTrue(self.m.scan([pathlib.Path("tests/scan_test.py")], []), "a relative path outside the repo is not a fixture key")
        finally:
            os.chdir(old)

    def test_the_allowlist_is_exact_and_cannot_hide_a_new_value(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3scan-fixture-new-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        f = tmp / "x.md"
        f.write_text("/Users/other\n/Users/" + "mallory\n", encoding="utf-8")
        with mock.patch.object(self.m, "fixture_key", return_value="tests/scan_test.py"):
            skipped = []
            hits = self.m.scan([f], [], skipped)
        self.assertEqual(len(skipped), 1, skipped)
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("/Users/" + "mallory", hits[0])


if __name__ == "__main__":
    unittest.main()
