#!/usr/bin/env python3
"""tools/cleanup/scan.py --dupes: duplicates are found, and secret, key, .env, .ssh and token files are never opened or hashed."""
import builtins, importlib.util, io, json, ntpath, os, pathlib, posixpath, runpy, shutil, sys, tempfile, unittest, contextlib
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCAN = str(ROOT / "tools" / "cleanup" / "scan.py")


class Dupes(unittest.TestCase):
    def test_dupes_skip_sensitive_paths_before_opening(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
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
        out, argv = io.StringIO(), sys.argv
        sys.argv = [SCAN, tempfile.mkdtemp(prefix="t3scan-"), "--jobs", "1"]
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
        p = tmp / "home" / "me" / "a.bin"; p.parent.mkdir(parents=True); p.write_bytes(b"x")
        try: os.symlink(tmp / "home" / "me", tmp / "home" / "alias", target_is_directory=True)
        except OSError: self.skipTest("this account can't create a symlink")
        self.assertNotIn("error", self.scan(tmp / "home" / "me", tmp / "home" / "alias")[0])

    def test_another_account_reached_through_a_link_to_the_accounts_folder_is_skipped(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        for rel in ("home/me/a.bin", "home/other/b.bin"):
            p = tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
        try: os.symlink(tmp / "home", tmp / "alias", target_is_directory=True)
        except OSError: self.skipTest("this account can't create a symlink")
        res = self.scan(tmp / "home" / "me", tmp / "alias")[0]
        self.assertNotIn("error", res); self.assertEqual(res["other_users_skipped"], 1)

    def test_a_root_inside_another_users_home_is_refused(self):
        tmp = pathlib.Path(os.path.realpath(tempfile.mkdtemp(prefix="t3scan-")))
        for rel in ("home/me/a.bin", "home/other/deep/b.bin"):
            p = tmp / rel; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x")
        res = self.scan(tmp / "home" / "me", tmp / "home" / "other" / "deep", tmp / "home" / "me")
        self.assertIn("another user", res[0]["error"]); self.assertNotIn("error", res[1])


class PublicSafetyFixtures(unittest.TestCase):
    """The public-safety scan allows only the exact fixture values in the test files that need them."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("scan_private", ROOT / "scripts" / "scan-private.py")
        cls.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.m)

    def test_repo_test_fixtures_are_clean_and_counted_as_skipped(self):
        for rel in ("tests/install_test.py", "tests/scan_test.py", "tests/t3listen.test.js"):
            skipped = []
            self.assertEqual(self.m.scan([ROOT / rel], [], skipped), [], rel)
            self.assertTrue(skipped, f"{rel} should contain intentional fixtures")

    def test_the_same_value_outside_its_test_file_is_still_a_leak(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3scan-fixture-")); f = tmp / "notes.md"
        f.write_text("/Users/other\nsk-" + "scheduler-retry-backoff-logic\n", encoding="utf-8")
        self.assertEqual(len(self.m.scan([f], [])), 2)

    def test_a_copy_of_a_test_file_outside_the_repo_is_still_scanned(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3scan-fixture-copy-")); f = tmp / "scan_test.py"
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
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="t3scan-fixture-new-")); f = tmp / "x.md"
        f.write_text("/Users/other\n/Users/" + "mallory\n", encoding="utf-8")
        with mock.patch.object(self.m, "fixture_key", return_value="tests/scan_test.py"):
            skipped = []
            hits = self.m.scan([f], [], skipped)
        self.assertEqual(len(skipped), 1, skipped)
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("/Users/" + "mallory", hits[0])


if __name__ == "__main__":
    unittest.main()
