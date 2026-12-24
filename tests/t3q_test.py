"""Tests for t3q.py against a tiny fake T3 database. Run: python3 tests/t3q_test.py"""
import json, os, shutil, sqlite3, subprocess, sys, tempfile, datetime as dt, unittest

HERE = os.path.dirname(os.path.abspath(__file__)); T3Q = os.path.join(HERE, "..", "tools", "t3q.py")
NOW = dt.datetime.now(dt.timezone.utc)
iso = lambda h=0: (NOW - dt.timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

def make_db(folder, extra_threads=False):
    db = sqlite3.connect(os.path.join(folder, "statev2.sqlite"))
    db.executescript("""
    create table projection_projects (project_id text, title text, workspace_root text, deleted_at text);
    create table orchestration_v2_projection_threads (thread_id text, project_id text, title text, created_at text, updated_at text, archived_at text, deleted_at text, payload_json text);
    create table orchestration_v2_projection_runs (run_id text, thread_id text, ordinal int, status text, requested_at text, completed_at text, payload_json text);
    create table orchestration_v2_projection_runtime_requests (thread_id text, kind text, status text, created_at text, payload_json text);
    create table orchestration_v2_projection_messages (thread_id text, role text, created_at text, payload_json text);""")
    db.execute("insert into projection_projects values ('p1', 'Demo', '/tmp/demo', null)")
    def thread(tid, title, run_status, held=False, reply="Done.", age=1, updated=None, source="web", **extra):
        db.execute("insert into orchestration_v2_projection_threads values (?,?,?,?,?,null,null,?)", (tid, "p1", title, iso(age + 4), iso(updated if updated is not None else age), json.dumps({"creationSource": source, **extra})))
        db.execute("insert into orchestration_v2_projection_runs values (?,?,1,?,?,null,?)", ("r-" + tid, tid, run_status, iso(age + 2), json.dumps({"queueHeld": held})))
        db.execute("insert into orchestration_v2_projection_messages values (?,?,?,?)", (tid, "assistant", iso(age), json.dumps({"text": reply})))
    thread("t-held", "Held queue", "queued", held=True)
    thread("t-queued", "Behind a run", "queued")
    thread("t-done", "Finished work", "completed")
    thread("t-ask", "Asks a question", "completed", reply="Should I merge it?")
    if extra_threads:
        thread("t-settled", "Settled question", "completed", reply="Want me to open the PR?", settledAt=iso(0))
        thread("t-old", "Old work touched today", "completed", age=24 * 20, updated=0)  # settled or renamed today; last real activity 20 days ago
        thread("t-pm", "Notchbot PM", "completed", age=2)
        thread("t-pm2", "Notchbot release notes", "completed", age=3)
        thread("t-snig-a", "Snig review round", "completed", age=2)
        thread("t-snig-b", "Snig review pass", "completed", age=2)
        thread("t-spawn", "Spawned helper task", "completed", source="mcp")
    db.execute("insert into orchestration_v2_projection_runtime_requests values ('t-done', 'command', 'pending', ?, '{}')", (iso(2),))
    db.commit(); db.close()

def index_db(folder):
    db = sqlite3.connect(os.path.join(folder, "statev2.sqlite"))
    try:
        for table in ("messages", "runs", "runtime_requests"):
            db.execute(f"create index by_thread_{table} on orchestration_v2_projection_{table}(thread_id)")
        db.commit()
    finally: db.close()

def run(folder, cmd, rc=False, script=T3Q, **env_extra):
    env = {**os.environ, "T3_HOME": folder, **env_extra}
    r = subprocess.run([sys.executable, script, cmd], capture_output=True, text=True, env=env, timeout=60)
    return (r.stdout, r.returncode) if rc else r.stdout

class T3qTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); self.dir = tmp.name

    def test_indexed_and_unindexed_reports_agree(self):
        make_db(self.dir, extra_threads=True)
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"))
        try:
            db.execute("insert into orchestration_v2_projection_runs values ('later', 't-queued', 2, 'completed', ?, ?, '{}')", (iso(1), iso(0.5)))
            db.execute("insert into orchestration_v2_projection_messages values ('t-queued', 'assistant', ?, ?)",
                       (iso(0.5), json.dumps({"text": "Use the revised plan?"})))
            db.commit()
        finally:
            db.close()
        def reports():
            return [run(self.dir, cmd, rc=True, T3_Q="notchbot pm") for cmd in ("overview", "waiting", "projects", "thread")]
        before = reports()
        self.assertIn("Demo", before[2][0])
        self.assertIn("THREAD Notchbot PM", before[3][0])
        for out, status in before:
            self.assertEqual(status, 0, out)
        for out, _ in before[:2]:
            self.assertIn("Asks a question", out)
        self.assertIn("Use the revised plan?", before[1][0])
        index_db(self.dir)
        self.assertEqual(before, reports())

    def test_waiting_works_without_the_old_approvals_table(self):
        make_db(self.dir)
        out = run(self.dir, "waiting")
        self.assertNotIn("T3_SCHEMA_CHANGED", out)
        self.assertIn("pending command", out)          # approvals now live in runtime_requests
        self.assertIn("Asks a question", out)
        self.assertIn("3 thread(s) waiting on you", out)

    def test_waiting_keeps_the_question_after_a_private_header(self):
        make_db(self.dir)
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"))
        try:
            db.execute("update orchestration_v2_projection_messages set payload_json=? where thread_id='t-done'",
                       (json.dumps({"text": "Authorization: Bot sample-value\nShould we continue?"}),))
            db.commit()
        finally:
            db.close()
        out = run(self.dir, "waiting")
        self.assertIn("[redacted] Should we continue?", out)
        self.assertNotIn("sample-value", out)

    def test_a_question_from_an_agents_own_helper_is_not_waiting_on_you(self):
        make_db(self.dir)
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"))
        db.execute("insert into orchestration_v2_projection_threads values ('t-helper', 'p1', 'Helper asking', ?, ?, null, null, ?)", (iso(1), iso(1), json.dumps({"creationSource": "mcp"})))
        db.execute("insert into orchestration_v2_projection_messages values ('t-helper', 'assistant', ?, ?)", (iso(0.5), json.dumps({"text": "Want me to continue?"})))
        db.commit(); db.close()
        self.assertNotIn("Helper asking", run(self.dir, "waiting"))

    def test_held_queue_is_waiting_not_running(self):
        make_db(self.dir)
        out = run(self.dir, "waiting")
        self.assertIn("Held queue", out); self.assertIn("queue held", out)
        self.assertNotIn("Behind a run", out)            # an ordinary queued run is still live
        ov = run(self.dir, "overview")
        self.assertIn("Held queue | needs you", ov); self.assertIn("Behind a run | running", ov)

    def test_a_running_thread_blocked_on_a_request_is_waiting(self):
        make_db(self.dir)
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"))
        db.execute("insert into orchestration_v2_projection_threads values (?,?,?,?,?,null,null,?)", ("t-block", "p1", "Blocked on approval", iso(5), iso(1), json.dumps({"creationSource": "web"})))
        db.execute("insert into orchestration_v2_projection_runs values (?,?,1,?,?,null,?)", ("r-t-block", "t-block", "running", iso(3), json.dumps({})))
        db.execute("insert into orchestration_v2_projection_messages values (?,?,?,?)", ("t-block", "assistant", iso(1), json.dumps({"text": "Running the command."})))
        db.execute("insert into orchestration_v2_projection_runtime_requests values ('t-block', 'command', 'pending', ?, '{}')", (iso(1),))
        db.execute("insert into orchestration_v2_projection_runtime_requests values ('t-queued', 'dynamic_tool_call', 'pending', ?, '{}')", (iso(1),))
        db.execute("insert into orchestration_v2_projection_runtime_requests values ('t-queued', 'auth_refresh', 'pending', ?, '{}')", (iso(1),))
        db.execute("insert into orchestration_v2_projection_runtime_requests values ('t-queued', 'command', 'pending', ?, ?)", (iso(30), json.dumps({"responseCapability": {"type": "not_resumable"}})))
        db.execute("insert into orchestration_v2_projection_threads values (?,?,?,?,?,null,null,?)", ("t-noreply", "p1", "No reply yet", iso(5), iso(1), json.dumps({"creationSource": "web"})))
        db.execute("insert into orchestration_v2_projection_runs values (?,?,1,?,?,null,?)", ("r-t-noreply", "t-noreply", "running", iso(3), json.dumps({})))
        db.execute("insert into orchestration_v2_projection_messages values (?,?,?,?)", ("t-noreply", "user", iso(1), json.dumps({"text": "Please run the migration."})))
        db.execute("insert into orchestration_v2_projection_runtime_requests values ('t-noreply', 'command', 'pending', ?, '{}')", (iso(1),))
        db.commit(); db.close()
        out = run(self.dir, "waiting")
        self.assertIn("no reply yet; the user's last message: Please run the migration.", out)
        self.assertNotIn("last assistant message: Please run the migration.", out)
        self.assertIn("last assistant message: Running the command.", out)
        self.assertIn("Blocked on approval", out); self.assertIn("5 thread(s) waiting on you", out)
        self.assertNotIn("Behind a run", out)
        ov = run(self.dir, "overview")
        self.assertIn("Blocked on approval | needs you", ov); self.assertIn("Behind a run | running", ov)

    def test_health_reports_held_queue_not_stuck(self):
        make_db(self.dir)
        out = run(self.dir, "health")
        self.assertIn("queue held: Held queue", out)
        self.assertNotIn("STUCK? live run: Held queue", out)
        self.assertNotIn("\u2014", out)                  # no em dashes in output
        if sys.platform != "darwin": self.assertNotIn("diskutil", out)  # the macOS disk note only on macOS
        with open(os.path.join(self.dir, "server-runtime.json"), "w") as f: json.dump({"host": "0.0.0.0", "port": 1, "pid": 999999}, f)
        out = run(self.dir, "health")                      # T3 closed: the binding is from its last run
        self.assertIn("last run was bound to all interfaces", out); self.assertNotIn("WARNING: T3 is bound", out)

    def test_settled_thread_is_not_waiting(self):
        make_db(self.dir, extra_threads=True)
        self.assertNotIn("Settled question", run(self.dir, "waiting"))
        self.assertIn("Settled question | settled", run(self.dir, "overview"))

    def test_activity_time_ignores_updated_at(self):
        make_db(self.dir, extra_threads=True)
        self.assertNotIn("Old work touched today", run(self.dir, "overview", T3_DAYS="3"))
        self.assertIn("Old work touched today", run(self.dir, "overview", T3_DAYS="30"))

    def test_a_reply_newer_than_the_threads_own_update_still_counts_as_recent(self):
        make_db(self.dir, extra_threads=True)
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"))
        try:
            db.execute("update orchestration_v2_projection_threads set updated_at=? where thread_id='t-ask'", (iso(24 * 20),)); db.commit()
        finally: db.close()
        self.assertIn("Asks a question", run(self.dir, "overview"))
        self.assertIn("Asks a question", run(self.dir, "waiting", T3_DAYS="7"))
        index_db(self.dir)
        self.assertIn("Asks a question", run(self.dir, "overview"))
        self.assertIn("Asks a question", run(self.dir, "waiting", T3_DAYS="7"))

    def test_projects_last_uses_activity(self):
        make_db(self.dir, extra_threads=True)
        out = run(self.dir, "projects")
        self.assertIn("Demo", out); self.assertNotIn("T3_SCHEMA_CHANGED", out)

    def test_thread_status_does_not_refresh_the_git_index(self):
        make_db(self.dir, extra_threads=True)
        root = os.path.join(self.dir, "project")
        subprocess.run(["git", "init", "-q", root], check=True)
        path = os.path.join(root, "example.txt")
        with open(path, "w") as f: f.write("example")
        subprocess.run(["git", "-C", root, "add", "example.txt"], check=True)
        os.utime(path, (1000000000, 1000000000))
        index = os.path.join(root, ".git", "index")
        with open(index, "rb") as f: before = f.read()
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"))
        db.execute("update orchestration_v2_projection_threads set payload_json=? where thread_id='t-settled'",
                   (json.dumps({"worktreePath": root, "branch": "test-branch"}),))
        db.commit(); db.close()
        out = run(self.dir, "thread", T3_Q="t-settled")
        self.assertIn("uncommitted files 1", out)
        self.assertIn("branch test-branch", out)
        with open(index, "rb") as f: self.assertTrue(f.read() == before)

    def test_thread_picks_clear_match(self):
        make_db(self.dir, extra_threads=True)
        out = run(self.dir, "thread", T3_Q="notchbot pm")
        self.assertIn("THREAD Notchbot PM", out); self.assertNotIn("AMBIGUOUS", out)

    def test_thread_by_id(self):
        make_db(self.dir, extra_threads=True)
        self.assertIn("THREAD Settled question", run(self.dir, "thread", T3_Q="t-settled"))

    def test_thread_close_matches_are_ambiguous(self):
        make_db(self.dir, extra_threads=True)
        out = run(self.dir, "thread", T3_Q="snig review")
        self.assertIn("AMBIGUOUS", out); self.assertIn("Snig review round", out); self.assertIn("Snig review pass", out)
        self.assertNotIn("THREAD ", out)

    def test_thread_ranking_keeps_older_stronger_matches_and_stable_ties(self):
        make_db(self.dir)
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"))
        try:
            for i in range(12):
                title = "Review plan" if i == 11 else "Review plan 1"
                db.execute("insert into orchestration_v2_projection_threads values (?,?,?,?,?,null,null,?)",
                           (f"candidate-{i}", "p1", title, iso(i), iso(i), "{}"))
            db.commit()
        finally: db.close()
        out, code = run(self.dir, "thread", rc=True, T3_Q="review plan")
        self.assertEqual(code, 1, out)
        self.assertIn("AMBIGUOUS: 8 threads", out)
        self.assertEqual([line.split(" id ")[-1] for line in out.splitlines() if line.startswith("- ")],
                         ["candidate-11"] + [f"candidate-{i}" for i in range(7)])

    def test_thread_no_good_match(self):
        make_db(self.dir, extra_threads=True)
        out, code = run(self.dir, "thread", rc=True, T3_Q="zzz nonexistent thread")
        self.assertIn("NO_GOOD_MATCH", out); self.assertNotIn("THREAD ", out); self.assertEqual(code, 1)

    def test_unknown_command_exits_nonzero(self):
        make_db(self.dir)
        self.assertEqual(run(self.dir, "bogus", rc=True)[1], 2)
        self.assertEqual(run(self.dir, "help", rc=True)[1], 0)

    def test_thread_skips_spawned_unless_all(self):
        make_db(self.dir, extra_threads=True)
        self.assertNotIn("THREAD Spawned helper task", run(self.dir, "thread", T3_Q="spawned helper task"))
        self.assertIn("THREAD Spawned helper task", run(self.dir, "thread", T3_Q="spawned helper task", T3_ALL="1"))

    def test_a_thread_t3_tots_started_and_recorded_shows_like_the_users_own(self):
        make_db(self.dir, extra_threads=True)
        installed = shutil.copy(T3Q, os.path.join(self.dir, "t3q.py"))
        self.assertIn("agent-spawned by project", run(self.dir, "overview", script=installed))
        with open(os.path.join(self.dir, "started-here.json"), "w", encoding="utf-8") as f: json.dump({"t-spawn": iso(0)}, f)
        self.assertIn("THREAD Spawned helper task", run(self.dir, "thread", script=installed, T3_Q="spawned helper task"))
        self.assertNotIn("agent-spawned by project", run(self.dir, "overview", script=installed))

    @unittest.skipIf(sys.platform == "win32", "NTFS allocates real 5 GB blocks on truncate without FSCTL_SET_SPARSE")
    def test_health_size_skips_secret_folders_and_files_in_any_case(self):
        make_db(self.dir)
        for rel in ("Secrets/blob", "SECRETS2/blob", "Auth.json", "MyToken.txt", "x/Credentials.db", "oauth/blob", "AuthSessions/blob", ".env", "keys/id_rsa", "x/server.pem", ".ssh/blob", ".gnupg/blob", "HTTPAuth.json", "getHTTPAuth.ts", "XMLAuth.json"):
            p = os.path.join(self.dir, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f: f.truncate(5 * 10**9)   # sparse: 5 GB if it were counted
        out = run(self.dir, "health")
        self.assertIn("T3 data folder: 0.00 GB", out)
        with open(os.path.join(self.dir, "author.md"), "wb") as f: f.truncate(2 * 10**9)   # "auth" is a whole word: author.md is counted
        self.assertIn("T3 data folder: 2.00 GB", run(self.dir, "health"))

    def test_health_never_runs_the_runtime_port_through_a_shell(self):
        make_db(self.dir)
        canary = os.path.join(self.dir, "pwned")
        for port in (f"1; touch {canary}", f"$(touch {canary})", [1], True, 70000):
            with open(os.path.join(self.dir, "server-runtime.json"), "w") as f: json.dump({"host": "127.0.0.1", "port": port, "pid": f"1; touch {canary}"}, f)
            out, code = run(self.dir, "health", rc=True)
            self.assertFalse(os.path.exists(canary), port); self.assertEqual(code, 0, out)
            self.assertIn("port None reachable: False", out)

    def test_bad_number_settings_stop_with_a_status_word(self):
        make_db(self.dir, extra_threads=True)
        for cmd, env in (("overview", {"T3_DAYS": "abc"}), ("waiting", {"T3_DAYS": "-3"}), ("thread", {"T3_Q": "Finished work", "T3_LAST": "x"})):
            out, code = run(self.dir, cmd, rc=True, **env)
            self.assertIn("BAD_SETTING", out); self.assertNotIn("Traceback", out); self.assertEqual(code, 1)
        self.assertEqual(run(self.dir, "overview", rc=True, T3_DAYS="3")[1], 0)

    def test_schema_change_and_busy_database_exit_1(self):
        db = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite")); db.execute("create table other (x)"); db.commit(); db.close()
        out, code = run(self.dir, "overview", rc=True)
        self.assertIn("T3_SCHEMA_CHANGED", out); self.assertEqual(code, 1)
        make_db(self.dir)
        lock = sqlite3.connect(os.path.join(self.dir, "statev2.sqlite"), isolation_level=None); lock.execute("pragma journal_mode=delete"); lock.execute("begin exclusive")
        try:
            out, code = run(self.dir, "overview", rc=True)
            self.assertIn("T3_DB_BUSY", out); self.assertEqual(code, 1)
        finally: lock.execute("rollback"); lock.close()

    def test_usage_prices_fast_and_ultrafast_tiers_and_the_pricing_model_like_t3(self):
        make_db(self.dir)
        rates = {"m1": {"input_cost_per_token": 1e-6, "output_cost_per_token": 0, "input_cost_per_token_priority": 2e-6, "output_cost_per_token_priority": 0,
                        "input_cost_per_token_ultrafast": 6e-6, "output_cost_per_token_ultrafast": 0},
                 "m2": {"input_cost_per_token": 1e-6, "output_cost_per_token": 0, "provider_specific_entry": {"fast": 3}}}
        with open(os.path.join(self.dir, "usage-model-rates.json"), "w", encoding="utf-8") as f: json.dump({"document": rates}, f)
        now = int(dt.datetime.now().timestamp() * 1000); M = 1_000_000
        rec = lambda key, model, speed, rate_model=None: [now, model, 0, M, 0, 0, 0, 0, key, None, speed] + ([rate_model] if rate_model is not None else [])
        cache = {"models": ["m1", "display-only", "m2"], "files": {"a.jsonl": {"p": "codex", "r": [
            rec("k1", 0, 0), rec("k2", 0, 1), rec("k3", 0, 2), rec("k4", 1, 0, rate_model=0), rec("k5", 2, 1)], "t": []}}}
        with open(os.path.join(self.dir, "usage-scan-cache-v9.json"), "w", encoding="utf-8") as f: json.dump(cache, f)
        out = run(self.dir, "usage")
        self.assertRegex(out, r"ESTIMATES: 5\.0M tokens .* \$13\.00")
        self.assertRegex(out, r"m1: 3\.0M tok \S+ \$9\.00")
        self.assertRegex(out, r"display-only: 1\.0M tok \S+ \$1\.00")
        self.assertRegex(out, r"m2: 1\.0M tok \S+ \$3\.00")
        self.assertNotIn("unpriced", out)
        self.assertIn("T3's Usage view has the exact figures", out)

    def test_usage_skips_half_priced_entries_and_odd_values_and_falls_back_to_the_shown_model(self):
        make_db(self.dir)
        rates = {"m3": {"input_cost_per_token": 5e-6}, "codex/m3": {"input_cost_per_token": 1e-6, "output_cost_per_token": 0},
                 "m4": {"input_cost_per_token": 1e-6, "output_cost_per_token": 0, "provider_specific_entry": {"fast": True}, "input_cost_per_token_priority": 2e-6, "output_cost_per_token_priority": 0},
                 "m5": {"input_cost_per_token": 1e-6, "output_cost_per_token": 0, "provider_specific_entry": [3]},
                 "broken": [1, 2]}
        with open(os.path.join(self.dir, "usage-model-rates.json"), "w", encoding="utf-8") as f: json.dump({"document": rates}, f)
        now = int(dt.datetime.now().timestamp() * 1000); M = 1_000_000
        rec = lambda key, model, speed, rate_model=None: [now, model, 0, M, 0, 0, 0, 0, key, None, speed, rate_model]
        cache = {"models": ["m3", "m4", "m5", "no-rate-model", "broken"], "files": {"a.jsonl": {"p": "codex", "r": [
            rec("k1", 0, 0), rec("k2", 1, 1), rec("k3", 2, 1), rec("k4", 0, 0, rate_model=3), rec("k5", 4, 0)], "t": []}}}
        with open(os.path.join(self.dir, "usage-scan-cache-v9.json"), "w", encoding="utf-8") as f: json.dump(cache, f)
        out, code = run(self.dir, "usage", rc=True)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"m3: 2\.0M tok \S+ \$2\.00")
        self.assertRegex(out, r"m4: 1\.0M tok \S+ \$2\.00")
        self.assertRegex(out, r"m5: 1\.0M tok \S+ \$1\.00")
        self.assertRegex(out, r"unpriced models.*broken 1\.0M")

    def test_usage_does_not_treat_booleans_as_reported_costs(self):
        # True and False are ints, so isinstance(rep, (int, float)) would bill True as $1 and False as $0
        make_db(self.dir)
        rates = {"m": {"input_cost_per_token": 1e-6, "output_cost_per_token": 0}}
        with open(os.path.join(self.dir, "usage-model-rates.json"), "w", encoding="utf-8") as f: json.dump({"document": rates}, f)
        now = int(dt.datetime.now().timestamp() * 1000); M = 2_000_000
        rec = lambda key, rep: [now, 0, 0, M, 0, 0, 0, 0, key, rep, 0]
        cache = {"models": ["m"], "files": {"a.jsonl": {"p": "codex", "r": [
            rec("k-true", True), rec("k-false", False), rec("k-zero", 0), rec("k-num", 4.25)], "t": []}}}
        with open(os.path.join(self.dir, "usage-scan-cache-v9.json"), "w", encoding="utf-8") as f: json.dump(cache, f)
        out, code = run(self.dir, "usage", rc=True)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"ESTIMATES: 8\.0M tokens .* \$8\.25")
        self.assertRegex(out, r"m: 8\.0M tok \S+ \$8\.25")

    def test_unreadable_usage_cache_requests_refresh_instead_of_reporting_zero(self):
        make_db(self.dir)
        for data in ('{"files":null}', '{"files":{},"models":42}', '[]', '{"files":'):
            with self.subTest(data=data):
                with open(os.path.join(self.dir, "usage-scan-cache-v9.json"), "w", encoding="utf-8") as f:
                    f.write(data)
                out, code = run(self.dir, "usage", rc=True)
                self.assertEqual(code, 1)
                self.assertIn("NO_USAGE_CACHE", out)
                self.assertNotIn("ESTIMATES", out)

    def test_usage_skips_malformed_records_before_deduplication(self):
        make_db(self.dir)
        now = int(dt.datetime.now().timestamp() * 1000)
        good = [now, 0, 0, 1_000_000, 0, 0, 0, 0, "same", 2.5]
        bad = [[now], [10**25] + good[1:], "junk", None, ["oops", 0, 0, 1, 0, 0, 0],
               [now, 0, 0, 999, {}, 0, 0, 0, "same"], good[:8] + [["id"]],
               [now, [], 0, 1, 0, 0, 0], good[:9] + [None, {}]]
        cache = {"models": ["m"], "files": {"a": {"p": "codex", "r": bad + [good], "t": [good]}}}
        with open(os.path.join(self.dir, "usage-scan-cache-v9.json"), "w", encoding="utf-8") as f:
            json.dump(cache, f)
        out, code = run(self.dir, "usage", rc=True)
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"ESTIMATES: 1\.0M tokens .* \$2\.50")
        self.assertIn("9 malformed usage record", out)

    def write_usage_scan(self, base, changes=None):
        with open(os.path.join(self.dir, "usage-model-rates.json"), "w", encoding="utf-8") as f:
            json.dump({"document": {m: {"input_cost_per_token": cost, "output_cost_per_token": 0} for m, cost in (("cheap", 1e-6), ("dear", 10e-6))}}, f)
        path = os.path.join(self.dir, "usage-scan-cache-v21.json")
        with open(path, "w", encoding="utf-8") as f: json.dump(base, f)
        if changes is not None:
            with open(path + ".changes", "w", encoding="utf-8") as f: f.write(changes if isinstance(changes, str) else json.dumps(changes))

    @staticmethod
    def usage_file(key, millions, model=0):
        return {"p": "codex", "r": [[int(NOW.timestamp() * 1000), model, 0, millions * 1_000_000, 0, 0, 0, 0, key, None, 0]], "t": []}

    def test_usage_counts_recent_scans_t3_saved_beside_the_main_cache(self):
        make_db(self.dir)
        old, grown, new = self.usage_file("a", 1), self.usage_file("b", 5), self.usage_file("c", 2, model=1)
        self.write_usage_scan({"baseId": "one", "models": ["cheap"], "files": {"a": old, "b": self.usage_file("b", 1)}},
                              {"baseId": "one", "models": ["cheap", "dear"], "files": {"b": grown, "c": new}})
        out = run(self.dir, "usage")
        self.assertRegex(out, r"ESTIMATES: 8\.0M tokens .* \$26\.00")
        self.assertRegex(out, r"dear: 2\.0M tok \S+ \$20\.00")

    def test_usage_reads_each_saved_file_with_its_own_model_list(self):
        make_db(self.dir)
        self.write_usage_scan({"baseId": "one", "models": ["cheap"], "files": {"a": self.usage_file("a", 1)}},
                              {"baseId": "one", "models": ["dear"], "files": {"b": self.usage_file("b", 1)}})
        out = run(self.dir, "usage")
        self.assertRegex(out, r"cheap: 1\.0M tok \S+ \$1\.00"); self.assertRegex(out, r"dear: 1\.0M tok \S+ \$10\.00")

    def test_usage_drops_files_the_saved_order_leaves_out(self):
        make_db(self.dir)
        self.write_usage_scan({"baseId": "one", "models": ["cheap"], "files": {n: self.usage_file(n, 1) for n in "abc"}},
                              {"baseId": "one", "models": ["cheap"], "files": {"d": self.usage_file("d", 4)}, "order": [[0, 1], [2, 2]]})
        self.assertRegex(run(self.dir, "usage"), r"ESTIMATES: 6\.0M tokens")

    def test_usage_ignores_changes_saved_for_an_older_cache(self):
        make_db(self.dir)
        self.write_usage_scan({"baseId": "two", "models": ["cheap"], "files": {"a": self.usage_file("a", 1)}},
                              {"baseId": "one", "models": ["cheap"], "files": {"a": self.usage_file("a", 9)}})
        self.assertRegex(run(self.dir, "usage"), r"ESTIMATES: 1\.0M tokens")

    def test_usage_says_when_recent_scans_cannot_be_read(self):
        make_db(self.dir)
        base = {"baseId": "one", "models": ["cheap"], "files": {"a": self.usage_file("a", 1)}}
        for changes in ('{"baseId":', '[]', '{"baseId":"one","files":null}'):
            with self.subTest(changes=changes):
                self.write_usage_scan(base, changes)
                out, code = run(self.dir, "usage", rc=True)
                self.assertEqual(code, 0, out)
                self.assertRegex(out, r"ESTIMATES: 1\.0M tokens"); self.assertIn("recent usage may be missing", out)

    def test_usage_counts_recent_scans_whose_order_cannot_be_read_and_says_so(self):
        make_db(self.dir)
        base = {"baseId": "one", "models": ["cheap"], "files": {"a": self.usage_file("a", 1)}}
        cache = os.path.join(self.dir, "usage-scan-cache-v21.json")
        for order in ([[0, 99]], {}, [[0, 1], [0, 1]]):
            with self.subTest(order=order):
                self.write_usage_scan(base, {"baseId": "one", "models": ["cheap"], "files": {"b": self.usage_file("b", 2)}, "order": order})
                os.utime(cache, (NOW.timestamp() - 3 * 86400,) * 2); os.utime(cache + ".changes", (NOW.timestamp(),) * 2)
                with_order = run(self.dir, "usage")
                self.assertRegex(with_order, r"ESTIMATES: 3\.0M tokens"); self.assertIn("may include old usage", with_order)
                os.utime(cache, (NOW.timestamp(),) * 2)
                self.assertEqual(with_order.splitlines()[0], run(self.dir, "usage").splitlines()[0])

    def test_usage_by_day_keeps_the_newest_days(self):
        make_db(self.dir)
        days = [NOW - dt.timedelta(days=n) for n in range(20)]
        rows = [[int(d.timestamp() * 1000), 0, 0, 1_000_000, 0, 0, 0, 0, str(i), None, 0] for i, d in enumerate(days)]
        self.write_usage_scan({"models": ["cheap"], "files": {"a": {"p": "codex", "r": rows, "t": []}}})
        by_day = run(self.dir, "usage", T3_DAYS="30").split("by day:")[1]
        self.assertIn(days[0].astimezone().strftime("%Y-%m-%d"), by_day)
        self.assertNotIn(days[19].astimezone().strftime("%Y-%m-%d"), by_day)

    def test_a_damaged_database_is_named_without_a_traceback(self):
        with open(os.path.join(self.dir, "statev2.sqlite"), "wb") as f: f.write(b"not a database " * 500)
        out, code = run(self.dir, "overview", rc=True)
        self.assertEqual(code, 1); self.assertIn("T3_DB_UNREADABLE", out)

    def test_a_long_reply_never_shows_part_of_a_secret(self):
        key = "sk-" + "a1B2" * 12
        pem = "-----BEGIN PRIVATE " + "KEY-----\n" + "QUJD" * 900 + "\n-----END PRIVATE " + "KEY-----"
        login = "https://someone:" + "Zz9" * 700 + "@example.invalid/path"
        for secret, leak, starts in ((key, "a1B2", (0, 139)), (pem, "QUJD", (0, 120, 139)), (login, "Zz9", (0, 100))):
            for before in starts:
                with self.subTest(leak=leak, before=before), tempfile.TemporaryDirectory() as folder:
                    make_db(folder)
                    db = sqlite3.connect(os.path.join(folder, "statev2.sqlite"))
                    db.execute("update orchestration_v2_projection_messages set payload_json=? where thread_id='t-done'",
                               (json.dumps({"text": "w " * (before // 2) + secret + " tail" * 2000}),))
                    db.commit(); db.close()
                    self.assertNotIn(leak, run(folder, "overview"))

    def test_usage_negative_model_index_does_not_bill_last_model(self):
        make_db(self.dir)
        rates = {"expensive": {"input_cost_per_token": 10e-6, "output_cost_per_token": 0}}
        with open(os.path.join(self.dir, "usage-model-rates.json"), "w", encoding="utf-8") as f: json.dump({"document": rates}, f)
        now = int(dt.datetime.now().timestamp() * 1000)
        cache = {"models": ["expensive"], "files": {"a.jsonl": {"p": "codex", "r": [[now, -1, 0, 1_000_000, 0, 0, 0, 0, "k1", None, 0]], "t": []}}}
        with open(os.path.join(self.dir, "usage-scan-cache-v9.json"), "w", encoding="utf-8") as f: json.dump(cache, f)
        out, code = run(self.dir, "usage", rc=True)
        self.assertEqual(code, 0, out)
        self.assertIn("-1: 1.0M tok", out)
        self.assertIn("$0.00", out)

    def test_size_scan_finishes_when_a_folder_disappears_during_iteration(self):
        import threading
        from unittest.mock import patch
        with open(T3Q, encoding="utf-8") as f: src = f.read()
        ns = {"os": os, "secret_name": lambda name: False}
        exec(src[src.index("def _dir_size("):src.index("def _bind_host(")], ns)
        bad = os.path.join(self.dir, "gone")
        os.mkdir(bad)
        good = os.path.join(self.dir, "good")
        os.mkdir(good)
        with open(os.path.join(good, "ok"), "wb") as f: f.write(b"OK")
        scan = os.scandir
        class Vanished:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def __iter__(self): raise FileNotFoundError()
        totals = []
        with patch("os.scandir", lambda p: Vanished() if p == bad else scan(p)):
            worker = threading.Thread(target=lambda: totals.append(ns["_dir_size"](self.dir)), daemon=True)
            worker.start()
            worker.join(3)
        self.assertEqual(totals, [2])

    def test_dir_size_skips_secrets_cross_platform_and_bind_host_allows_ipv6_loopback(self):
        with open(T3Q, encoding="utf-8") as f: src = f.read()
        ns = {}
        exec("import os, re\n" + src[src.index("HOME = os.path.expanduser"):src.index("def loc")], ns)
        exec("import os, re\n" + src[src.index("SENSITIVE_NAME = r"):src.index("def health():")], ns)
        for rel, size in (("Secrets/a", 4000), ("Auth.json", 4000), ("sub1/author.md", 1234), ("sub2/notes.txt", 2345), ("sub3/deep/x.bin", 3456)):
            p = os.path.join(self.dir, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f: f.write(b"x" * size)
        self.assertEqual(ns["_dir_size"](self.dir, workers=4), 1234 + 2345 + 3456)
        self.assertEqual(ns["_bind_host"]("::1:3773", 3773), "::1")
        self.assertEqual(ns["_bind_host"]("::1.3773", 3773), "::1")
        self.assertEqual(ns["_bind_host"]("[::]:3773", 3773), "[::]")
        self.assertEqual(ns["_bind_host"]("0.0.0.0:3773", 3773), "0.0.0.0")
        wre = ns["_make_home_re"](r"C:\Acct\me", ignore_case=True)
        self.assertEqual(wre.sub("~", r"at C:\Acct\me. PS c:/acct/me> dir C:\Acct\mentor\x"), r"at ~. PS ~> dir C:\Acct\mentor\x")

if __name__ == "__main__": unittest.main(verbosity=1)
