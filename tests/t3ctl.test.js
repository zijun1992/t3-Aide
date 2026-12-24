// Unit tests for t3ctl's pure helpers. Run: node --test tests/*.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("path");
const t = require(path.join(__dirname, "..", "tools", "t3ctl"));
const { fakeT3 } = require("./fake-t3");

test("a slow writer keeps its lock, then a crashed writer's lock can be recovered", () => {
  const fs = require("node:fs"), dir = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "t3-lock-"));
  const { withFileLock } = require("../tools/thread-match");
  const file = path.join(dir, "record"), lock = file + ".lock";
  try {
    withFileLock(file, () => {
      fs.utimesSync(lock, 1, 1);
      assert.equal(withFileLock(file, () => "entered", { waitMs: 0, busy: () => "busy" }), "busy");
    });
    const dead = Number(require("node:child_process").execFileSync(process.execPath, ["-p", "process.pid"]));
    fs.mkdirSync(lock);
    fs.writeFileSync(path.join(lock, dead + "." + require("node:crypto").randomUUID()), "");
    fs.utimesSync(lock, 1, 1);
    assert.equal(withFileLock(file, () => "entered", { waitMs: 0, busy: () => "busy" }), "entered");
    assert.equal(fs.existsSync(lock), false);
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test("record releases only its own lock and retains the newest valid timestamps", () => {
  const fs = require("node:fs"), dir = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "t3-record-"));
  try {
    for (const name of ["t3ctl", "thread-match.js"]) fs.copyFileSync(path.join(__dirname, "../tools", name), path.join(dir, name));
    const file = path.join(dir, "started-here.json"), lock = file + ".lock";
    const rows = Array.from({ length: 5000 }, (_, i) => [String(i), new Date(1e12 + i).toISOString()]);
    fs.writeFileSync(file, JSON.stringify({ ...Object.fromEntries(rows), invalid: "bad date" }));
    const hook = path.join(dir, "swap.js");
    fs.writeFileSync(hook, `
      const fs = require("fs"), rename = fs.renameSync;
      fs.renameSync = (from, to) => {
        rename(from, to);
        if (!to.endsWith("started-here.json")) return;
        rename(to + ".lock", to + ".old");
        fs.writeFileSync(to + ".lock", "successor");
      };
    `);
    require("node:child_process").execFileSync(process.execPath, ["-r", hook, path.join(dir, "t3ctl"), "record", "--started", "new"], { timeout: 10000 });
    const result = JSON.parse(fs.readFileSync(file));
    assert.equal(Object.keys(result).length, 5000);
    assert.ok(result.new && result["1"] && !result["0"] && !result.invalid);
    assert.equal(fs.readFileSync(lock, "utf8"), "successor");
  } finally { fs.rmSync(dir, { recursive: true, force: true }); }
});

test("deliveryOf: classifies where a sent message ended up", () => {
  const p = (runs, items = []) => ({ runs, turnItems: items });
  assert.equal(t.deliveryOf(p([{ userMessageId: "m", status: "running" }]), "m", "r1"), "started");
  assert.equal(t.deliveryOf(p([{ userMessageId: "m", status: "queued" }]), "m", "r1"), "queued");
  assert.equal(t.deliveryOf(p([{ userMessageId: "m", status: "queued" }]), "m", null), "stuck");
  assert.equal(t.deliveryOf(p([{ userMessageId: "m", status: "queued", queueHeld: true }]), "m", null), "held");
  assert.equal(t.deliveryOf(p([], [{ id: "x", messageId: "m" }]), "m", "r1"), "steered");
  assert.equal(t.deliveryOf(p([]), "m", null), "unknown");
});

test("stallHint: spots replies that wait on something", () => {
  assert.ok(t.stallHint("Started the capture in the background; I'll report back once it finishes."));
  assert.ok(t.stallHint("Waiting for the reviewer to finish."));
  assert.ok(!t.stallHint("All done. PR #12 is open and the tests pass."));
  assert.ok(!t.stallHint(""));
});

const th = (x = {}) => ({ id: "th1", title: "Demo", updatedAt: "2026-01-01T00:00:00Z", ...x });
const proj = (reply, extra = {}) => ({ runs: [], runtimeRequests: [], turnItems: reply ? [{ type: "assistant_message", text: reply }] : [], ...extra });

test("watchDiff: first check reports, an unchanged second check is silent", () => {
  const now = Date.parse("2026-01-01T00:00:00Z");
  const a = t.watchSnap(th({ activeRunId: "r" }), proj("working"), now);
  assert.equal(t.watchDiff(undefined, a, 20, now)[0].kind, "first");
  const b = t.watchSnap(th({ activeRunId: "r" }), proj("working"), now + 6e4);
  assert.deepEqual(t.watchDiff(a, b, 20, now + 6e4), []);
  assert.equal(JSON.stringify(b), JSON.stringify(a), "unchanged watch snapshot serializes identically so watch-state.json is not rewritten");
});
test("watchDiff: running to idle is 'finished' with the reply", () => {
  const now = Date.now();
  const a = t.watchSnap(th({ activeRunId: "r" }), proj("working"), now);
  const b = t.watchSnap(th({ updatedAt: "2026-01-01T01:00:00Z" }), proj("Done: merged."), now + 6e4);
  const ev = t.watchDiff(a, b, 20, now + 6e4);
  assert.equal(ev[0].kind, "finished"); assert.match(ev[0].text, /Done: merged/);
});
test("watchDiff: an idle thread waiting on a background job is reported stalled once", () => {
  const t0 = Date.parse("2026-01-01T00:00:00Z"); const reply = "Kicked off the screen capture in the background, will check back when it finishes.";
  let prev = t.watchSnap(th(), proj(reply), t0); t.watchDiff(undefined, prev, 20, t0);
  const mid = t.watchSnap(th(), proj(reply), t0 + 10 * 6e4); assert.deepEqual(t.watchDiff(prev, mid, 20, t0 + 10 * 6e4), []); prev = mid;
  const late = t.watchSnap(th(), proj(reply), t0 + 25 * 6e4); const ev = t.watchDiff(prev, late, 20, t0 + 25 * 6e4);
  assert.equal(ev.length, 1); assert.equal(ev[0].kind, "stalled");
  const later = t.watchSnap(th(), proj(reply), t0 + 40 * 6e4); assert.deepEqual(t.watchDiff(late, later, 20, t0 + 40 * 6e4), []);
});
test("watchDiff: new approvals are reported with why they ask, stuck queues are flagged", () => {
  const now = Date.now();
  const a = t.watchSnap(th(), proj("idle"), now);
  const p = proj("idle", { runs: [{ id: "q1", status: "queued", userMessageId: "m" }],
    runtimeRequests: [{ id: "req1", kind: "command", status: "pending", createdAt: "x" }],
    turnItems: [{ type: "assistant_message", text: "idle" }, { type: "approval_request", requestId: "req1", requestKind: "command", prompt: "git push --force", reason: "force push rewrites shared history" }] });
  const b = t.watchSnap(th({ updatedAt: "2026-01-01T02:00:00Z" }), p, now + 6e4);
  const ev = t.watchDiff(a, b, 20, now + 6e4), kinds = ev.map((e) => e.kind);
  assert.equal(b.pending[0].reason, "force push rewrites shared history");
  assert.equal(ev.find((e) => e.kind === "approval").text, "git push --force (why it asks: force push rewrites shared history)");
  assert.ok(kinds.includes("approval"), kinds.join()); assert.ok(kinds.includes("queue-stuck"), kinds.join());
});
test("watchDiff: usage limit is reported with the reset time", () => {
  const now = Date.now();
  const a = t.watchSnap(th({ activeRunId: "r" }), proj("x"), now);
  const b = t.watchSnap(th({ status: "failed", lastErrorClass: "usage_limit", lastError: { message: "limit" }, usageLimitResetAt: "2026-01-01T05:00:00Z" }), proj("x"), now + 6e4);
  const ev = t.watchDiff(a, b, 20, now + 6e4); assert.ok(ev.some((e) => e.kind === "limit" && /05:00/.test(e.text)));
});

test("parseEvery and parseWhen", () => {
  assert.equal(t.parseEvery("30m"), 30 * 6e4); assert.throws(() => t.parseEvery("10s"));
  const iso = t.parseWhen("+2h"); assert.ok(Math.abs(Date.parse(iso) - Date.now() - 2 * 36e5) < 5000);
});

// --- round 2 ---
test("decodeText: UTF-8 BOM, UTF-16 LE/BE (Windows PowerShell 5) and CRLF", () => {
  const s = "Line one\r\nLine two é\r\n";
  assert.equal(t.decodeText(Buffer.from(s, "utf8")), "Line one\nLine two é\n");
  assert.equal(t.decodeText(Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(s, "utf8")])), "Line one\nLine two é\n");
  assert.equal(t.decodeText(Buffer.concat([Buffer.from([0xff, 0xfe]), Buffer.from(s, "utf16le")])), "Line one\nLine two é\n");
  const be = Buffer.from(s, "utf16le"); be.swap16();
  assert.equal(t.decodeText(Buffer.concat([Buffer.from([0xfe, 0xff]), be])), "Line one\nLine two é\n");
});
test("watchDiff: a run that ends on a question or a plan is 'finished'", () => {
  const now = Date.now();
  const a = t.watchSnap(th({ activeRunId: "r" }), proj("working"), now);
  const b = t.watchSnap(th({ updatedAt: "2026-01-01T01:00:00Z" }), proj("Should I merge it?"), now + 6e4);
  assert.equal(t.watchDiff(a, b, 20, now + 6e4)[0].kind, "finished");
  const c = t.watchSnap(th({ updatedAt: "2026-01-01T01:00:00Z", hasActionableProposedPlan: true }), proj("Plan ready."), now + 6e4);
  assert.equal(t.watchDiff(a, c, 20, now + 6e4)[0].kind, "finished");
});
test("watchDiff: a run that starts and ends between two checks is 'finished'", () => {
  const now = Date.now();
  const a = t.watchSnap(th(), proj("old reply"), now);
  const b = t.watchSnap(th({ updatedAt: "2026-01-01T03:00:00Z" }), proj("new reply"), now + 6e4);
  const ev = t.watchDiff(a, b, 20, now + 6e4); assert.equal(ev.length, 1); assert.equal(ev[0].kind, "finished"); assert.match(ev[0].text, /new reply/);
});
test("watchDiff: a request that can't be answered is reported once, not every check", () => {
  const now = Date.now();
  const p = proj("idle", { runtimeRequests: [{ id: "old", kind: "user_input", status: "pending", createdAt: "x", responseCapability: { type: "not_resumable" } }],
    turnItems: [{ type: "assistant_message", text: "idle" }] });
  const a = t.watchSnap(th(), proj("idle"), now);
  const b = t.watchSnap(th(), p, now + 6e4); const c = t.watchSnap(th(), p, now + 12e4);
  const first = t.watchDiff(a, b, 20, now + 6e4).filter((e) => e.kind === "stale-request");
  const again = t.watchDiff(b, c, 20, now + 12e4).filter((e) => e.kind === "stale-request");
  assert.equal(first.length, 1); assert.equal(again.length, 0);
});

test("isMainThread: hides threads agents spawned, keeps the user's", () => {
  assert.equal(t.isMainThread({ creationSource: "web" }), true);
  assert.equal(t.isMainThread({}), true);
  assert.equal(t.isMainThread({ creationSource: "mcp" }), false);
  assert.equal(t.isMainThread({ creationSource: "provider" }), false);
});
test("limitLine: marks a reset time that has already passed", () => {
  const now = Date.parse("2026-01-02T00:00:00Z");
  assert.match(t.limitLine({ id: "a", title: "A", usageLimitResetAt: "2026-01-01T00:00:00Z" }, false, now), /\(passed\)/);
  assert.doesNotMatch(t.limitLine({ id: "b", title: "B", usageLimitResetAt: "2026-01-03T00:00:00Z" }, true, now), /passed|Z\b/);
  assert.match(t.limitLine({ id: "c", title: "C" }, false, now), /resets=\?/);
});
test("limitLine: title first, id last", () => {
  assert.match(t.limitLine({ id: "abc", title: "My thread" }, false), /^My thread  resets=.*  id=abc$/);
});
test("localT: names the zone (IST, not GMT+5:30)", () => {
  const { execFileSync } = require("child_process");
  const out = (tz) => execFileSync(process.execPath, ["-e", `console.log(require(${JSON.stringify(path.join(__dirname, "..", "tools", "t3ctl"))}).localT("2026-01-01T12:00:00Z"))`], { env: { ...process.env, TZ: tz } }).toString().trim();
  assert.match(out("Asia/Kolkata"), /5:30 PM IST$|17:30 IST$/i);
  assert.doesNotMatch(out("America/Los_Angeles"), /GMT/);
  assert.equal(t.localT(null), "-");
});
test("isSettled: settledAt or a settled override, unless overridden back", () => {
  assert.equal(t.isSettled({ settledAt: "2026-01-01T00:00:00Z" }), true);
  assert.equal(t.isSettled({ settledOverride: "settled" }), true);
  assert.equal(t.isSettled({ settledAt: "2026-01-01T00:00:00Z", settledOverride: "unsettled" }), false);
  assert.equal(t.isSettled({}), false);
});
test("threadLine: a held queue shows as queue held, not the last run status", () => {
  const th0 = { id: "x", title: "Snig", status: "cancelled" };
  assert.equal(t.threadLine(th0, { runs: [{ status: "queued", queueHeld: true }] }), "x  queue held  Snig");
  assert.equal(t.threadLine(th0, { runs: [] }), "x  cancelled  Snig");
  assert.equal(t.threadLine({ ...th0, settledAt: "2026-01-01T00:00:00Z" }, null), "x  cancelled (settled)  Snig");
});
test("parseFlags: --key=value keeps a value that starts with --", () => {
  assert.deepEqual(t.parseFlags("answer", ["--text=--force is fine", "--thread", "x", "--redirect"]), { text: "--force is fine", thread: "x", redirect: true });
  assert.deepEqual(t.parseFlags("threads", ["--limit", "0"]), { limit: "0" });
});

test("usage names --timeout for new and send", () => {
  const { execFileSync } = require("child_process");
  const out = execFileSync(process.execPath, [path.join(__dirname, "..", "tools", "t3ctl")], { encoding: "utf8" });
  assert.match(out, /new --project p [^|]*--wait \[--timeout seconds\]/);
  assert.match(out, /send --thread id\|title --prompt t \[--wait \[--timeout seconds\]\]/);
  const src = require("fs").readFileSync(path.join(__dirname, "..", "tools", "t3ctl"), "utf8");
  assert.match(src, /"usage: new [^"]*--timeout seconds/); assert.match(src, /"usage: send [^"]*--timeout seconds/);
});

test("parseFlags: a flag that needs a value but gets none is caught (--from --to dir); --cancel takes one only for queue", () => {
  for (const [cmd, flag, ...rest] of [["skills", "--from", "--to", "dir"], ["read", "--thread"], ["queue", "--cancel"]]) assert.throws(() => t.parseFlags(cmd, [flag, ...rest]), new RegExp(`^Error: USAGE: ${flag} needs a value`));
  assert.deepEqual(t.parseFlags("resume-at-reset", ["--cancel", "--thread", "x"]), { cancel: true, thread: "x" });
  assert.deepEqual(t.parseFlags("skills", ["--from=--odd", "--to", "d"]), { from: "--odd", to: "d" });
});
test("a flag with no value exits 1 with usage before doing anything", () => {
  const { spawnSync } = require("child_process");
  const r = spawnSync(process.execPath, [path.join(__dirname, "..", "tools", "t3ctl"), "skills", "install", "--from", "--to", "/nonexistent-t3tots"], { encoding: "utf8" });
  assert.equal(r.status, 1); assert.match(r.stderr, /^USAGE: --from needs a value/);
});

test("pickThread: exact id, 8+ character prefix, exact title, one title match; several is AMBIGUOUS", () => {
  const ts = [{ id: "aaaa1111-0000", title: "Snig PR review", updatedAt: "2026-01-01" }, { id: "aaaa1112-0000", title: "Snig fixes", updatedAt: "2026-01-03" },
    { id: "cccc3333-0000", title: "Other", updatedAt: "2026-01-02" }, { id: "dddd4444-0000", title: "Other things", updatedAt: "2026-01-04" }];
  assert.equal(t.pickThread(ts, "aaaa1111-0000").id, "aaaa1111-0000");
  assert.equal(t.pickThread(ts, "cccc3333").id, "cccc3333-0000");
  assert.throws(() => t.pickThread(ts, "aaaa111"), /^Error: NOT_FOUND.*8 or more/); // short prefixes never match ids
  assert.throws(() => t.pickThread(ts, "aaaa11"), /NOT_FOUND/);
  assert.throws(() => t.pickThread([...ts, { id: "aaaa1111-9999", title: "x", updatedAt: "" }], "aaaa1111"), /^Error: AMBIGUOUS: 2 threads/);
  assert.equal(t.pickThread(ts, "other").id, "cccc3333-0000"); // exact title beats a longer title containing it
  assert.equal(t.pickThread(ts, "pr review").id, "aaaa1111-0000");
  assert.throws(() => t.pickThread(ts, "snig"), /AMBIGUOUS: 2 threads match "snig"[\s\S]*aaaa1112-0000  Snig fixes/);
});

test("sensitivePath: dotfiles, dot folders and token, auth, secret, credential or .env names are never copied", () => {
  const root = path.join(path.sep, "w", "proj");
  for (const f of [".env", ".env.production", "config/.npmrc", ".ssh/id_rsa", "secrets/db.txt", "api_token.txt", "auth.json", "creds/credentials.json", "my.env", "server.pem", "TOKEN"])
    assert.equal(t.sensitivePath(path.join(root, f), root), true, f);
  for (const f of ["src/app.ts", "README.md", "docs/guide.md"]) assert.equal(t.sensitivePath(path.join(root, f), root), false, f);
  assert.equal(t.sensitivePath(path.join(path.sep, "home", ".hidden", "proj", "a.ts"), path.join(path.sep, "home", ".hidden", "proj")), false); // a dot folder above the root is fine
});
test("pickProject: id, folder, exact title, one title match; several or none is an error, never the first one", () => {
  const r = (d) => path.resolve("/r", d);
  const P = [{ id: "p1", title: "Web", workspaceRoot: r("web") }, { id: "p2", title: "Web admin", workspaceRoot: r("admin") }, { id: "p3", title: "Website", workspaceRoot: r("site") }, { id: "p4", title: "API", workspaceRoot: r("api") }];
  assert.equal(t.pickProject(P, "p3").id, "p3");
  assert.equal(t.pickProject(P, r("admin") + path.sep).id, "p2");
  assert.equal(t.pickProject(P, "web").id, "p1");            // exact title beats the two that contain it
  assert.equal(t.pickProject(P, "ap").id, "p4");             // one title contains it
  assert.throws(() => t.pickProject(P, "eb"), /AMBIGUOUS: 3 projects/);
  assert.throws(() => t.pickProject(P, "zzz"), /NOT_FOUND/);
  for (const q of ["", "   "]) assert.throws(() => t.pickProject(P, q), /--project .* is required/);
  assert.throws(() => t.pickProject([...P, { id: "p5", title: "web", workspaceRoot: path.resolve("/x") }], "Web"), /AMBIGUOUS: 2/);
});
test("outPath: keeps the project-relative path so same-name files don't overwrite each other", () => {
  const root = path.resolve("/proj"), out = path.resolve("/out");
  const a = t.outPath(out, root, path.join(root, "src", "index.ts")), b = t.outPath(out, root, path.join(root, "test", "index.ts"));
  assert.equal(a, path.join(out, "src", "index.ts")); assert.notEqual(a, b);
  assert.equal(t.outPath(out, root, path.resolve("/elsewhere/x.md")), path.join(out, "x.md"));  // outside the project: never ../ out of out/
  assert.equal(t.outPath(out, null, path.resolve("/a/b.md")), path.join(out, "b.md"));
});

test("sensitivePath: auth is a whole word (author.md is fine); keys, .env, .ssh and .gnupg are caught", () => {
  const root = path.join(path.sep, "proj");
  for (const f of ["auth.json", "Auth.json", "oauth.json", "AuthSessions/x", "googleAuth.json", "auth-store/x", "authorize.ts", ".env", ".env.development", "prod.env", "id_rsa", "id_ed25519.pub", "key.pem", "cert.p12", ".ssh/config", ".gnupg/pubring.kbx", "private_key.txt"])
    assert.equal(t.sensitivePath(path.join(root, f), root), true, f);
  for (const f of ["author.md", "AUTHORS", "authors/list.md", "docs/authority.md", "envoy.yaml", "src/environment.ts"]) assert.equal(t.sensitivePath(path.join(root, f), root), false, f);
});

test("sensitivePath: acronyms before a sensitive word (HTTPAuth, getHTTPAuth, XMLAuth) are caught", () => {
  const root = path.join(path.sep, "proj");
  for (const f of ["HTTPAuth.json", "getHTTPAuth.ts", "XMLAuth.json"])
    assert.equal(t.sensitivePath(path.join(root, f), root), true, f);
  for (const f of ["author.md", "AUTHORS", "docs/authority.md"]) assert.equal(t.sensitivePath(path.join(root, f), root), false, f);
});

test("findThread: archivedThreads are searched like search/preview-finish", async () => {
  const fs = require("fs"), os = require("os"), http = require("http"), { execFile } = require("child_process");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-find-"));
  fs.copyFileSync(path.join(__dirname, "..", "tools", "t3ctl"), path.join(tmp, "t3ctl"));
  fs.copyFileSync(path.join(__dirname, "..", "tools", "thread-match.js"), path.join(tmp, "thread-match.js"));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const threads = [{ id: "live-thread-01", title: "Live One", status: "idle" }];
  const archivedThreads = [{ id: "arch-thread-99", title: "Old archived", status: "completed" }];
  const srv = http.createServer((req, res) => {
    const u = decodeURIComponent(req.url);
    if (u === "/api/orchestration/shell") return res.end(JSON.stringify({ projects: [], threads, archivedThreads }));
    const known = [...threads, ...archivedThreads];
    const hit = known.find((x) => u === "/api/orchestration/threads/" + x.id);
    if (hit) return res.end(JSON.stringify({ projection: { thread: hit, turnItems: [], runs: [], runtimeRequests: [] } }));
    res.statusCode = 404; res.end("{}");
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  fs.mkdirSync(path.join(tmp, "t3")); fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: "127.0.0.1", port: srv.address().port }));
  const run = (cmd, q) => new Promise((r) => execFile(process.execPath, [path.join(tmp, "t3ctl"), cmd, "--thread", q],
    { env: { ...process.env, T3_HOME: path.join(tmp, "t3") } }, (err, out, errOut) => r({ code: err ? err.code : 0, out: out + errOut })));
  try {
    let r = await run("read", "arch-thread-99"); assert.equal(r.code, 0, r.out); assert.match(r.out, /arch-thread-99/);
    r = await run("read", "Old archived"); assert.equal(r.code, 0, r.out); assert.match(r.out, /Old archived/);
    r = await run("pending", "arch-thread-99"); assert.equal(r.code, 0, r.out);
    r = await run("read", "no-such-thread-xx"); assert.equal(r.code, 1); assert.match(r.out, /NOT_FOUND/);
  } finally { srv.close(); }
});

test("approvalAllowed: decline and cancel never need anyone; any grant needs the user's yes", () => {
  for (const d of ["decline", "cancel"]) assert.equal(t.approvalAllowed(d, undefined), true, d);
  for (const d of ["accept", "acceptForSession", "approve", ""]) { assert.equal(t.approvalAllowed(d, undefined), false, d); assert.equal(t.approvalAllowed(d, "yes"), false, d); assert.equal(t.approvalAllowed(d, true), true, d); }
});
test("answer: an approval goes through only with --user-approved; decline --redirect keeps the thread moving, end to end", async () => {
  const fs = require("fs"), os = require("os"), http = require("http"), crypto = require("crypto"), { execFile } = require("child_process");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-answer-"));
  fs.copyFileSync(path.join(__dirname, "..", "tools", "t3ctl"), path.join(tmp, "t3ctl"));
  fs.copyFileSync(path.join(__dirname, "..", "tools", "thread-match.js"), path.join(tmp, "thread-match.js"));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const thread = { id: "thread-approve-01", title: "Approve me", status: "idle" };
  const options = [{ decision: "accept", label: "Allow" }, { decision: "acceptForSession", label: "Always allow" }, { decision: "decline", label: "Deny" }];
  let requests = [], sent = [], runs = [], dispatchMode = "ok";
  const srv = http.createServer((req, res) => {
    const u = decodeURIComponent(req.url);
    if (u === "/api/orchestration/shell" && dispatchMode === "lookup" && sent.length) return res.writeHead(503).end();
    if (u === "/api/orchestration/shell") return res.end(JSON.stringify({ projects: [], threads: [thread] }));
    if (u === "/api/orchestration/threads/" + thread.id) return res.end(JSON.stringify({ projection: { thread, runs, runtimeRequests: requests.map(({ prompt, reason, ...r }) => r),
      turnItems: requests.map((r) => ({ type: "approval_request", requestId: r.id, requestKind: "command", prompt: r.prompt, reason: r.reason, options })) } }));
    res.statusCode = 404; res.end("{}");
  });
  srv.on("upgrade", (req, sock) => {
    if (dispatchMode === "handshake" && sent.length) return sock.destroy();
    const accept = crypto.createHash("sha1").update(req.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest("base64");
    sock.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
    let buf = Buffer.alloc(0);
    sock.on("data", (d) => {
      buf = Buffer.concat([buf, d]);
      while (buf.length >= 2) {
        let len = buf[1] & 127, off = 2; if (len === 126) { len = buf.readUInt16BE(2); off = 4; }
        if (buf.length < off + 4 + len) return;
        const op = buf[0] & 15, mask = buf.subarray(off, off + 4), body = Buffer.from(buf.subarray(off + 4, off + 4 + len)).map((b, i) => b ^ mask[i % 4]);
        buf = buf.subarray(off + 4 + len);
        if (op === 8) return sock.end();
        if (op !== 1) continue;
        const m = JSON.parse(body.toString("utf8")); sent.push(m.payload); requests = requests.map((r) => (r.id === m.payload.requestId ? { ...r, status: "resolved" } : r));
        const isMessage = m.payload.type === "message.dispatch";
        if (isMessage && dispatchMode === "dropped") return sock.destroy();
        if (isMessage && dispatchMode === "ok") runs.push({ id: `run-${runs.length + 1}`, userMessageId: m.payload.messageId, status: "running" });
        if (isMessage && dispatchMode === "held") runs.push({ id: `run-${runs.length + 1}`, userMessageId: m.payload.messageId, status: "queued", queueHeld: true });
        const exit = isMessage && dispatchMode === "fail" ? { _tag: "Failure", cause: { message: "thread is busy" } } : { _tag: "Success", value: {} };
        const out = Buffer.from(JSON.stringify({ _tag: "Exit", requestId: m.id, exit }));
        sock.write(Buffer.concat([Buffer.from(out.length < 126 ? [0x81, out.length] : [0x81, 126, out.length >> 8, out.length & 255]), out]));
      }
    });
    sock.on("error", () => {});
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  fs.mkdirSync(path.join(tmp, "t3")); fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: "127.0.0.1", port: srv.address().port }));
  const run = (...a) => new Promise((r) => execFile(process.execPath, [path.join(tmp, "t3ctl"), ...a], { env: { ...process.env, T3_HOME: path.join(tmp, "t3") } },
    (err, out, errOut) => r({ code: err ? err.code : 0, out: out + errOut })));
  const pendingReq = (id, prompt, reason) => ({ id, kind: "command", status: "pending", createdAt: "x", prompt, reason });
  const reset = (p, reason) => { requests = [pendingReq("req-1", p, reason)]; sent = []; };
  const ask = (p, ...a) => { reset(p); return run("answer", "--thread", thread.id, ...a); };
  try {
    let r = await ask(`python3 -c "import shutil; shutil.rmtree('src')"`, "--decision", "accept");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^NEEDS_USER_APPROVAL/); assert.deepEqual(sent, []);
    r = await ask("git status", "--decision", "accept");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^NEEDS_USER_APPROVAL/); assert.deepEqual(sent, []);
    r = await ask("rm -rf ~", "--decision", "decline");
    assert.equal(r.code, 0, r.out); assert.equal(sent.length, 1); assert.equal(sent[0].type, "runtime-request.respond"); assert.equal(sent[0].decision, "decline");
    r = await ask("rm -rf build", "--decision", "accept", "--user-approved");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: accepting needs --request <id>/, "a yes names the request it was given for"); assert.doesNotMatch(r.out, /req-1/, "and the id that is open now is not handed out"); assert.deepEqual(sent, []);
    r = await ask("git status", "--decision", "accept", "--user-approved", "--request", "1");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: .*full request id/); assert.deepEqual(sent, []);
    r = await ask("rm -rf build", "--decision", "accept", "--user-approved", "--request", "req-OLD");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^NOT_PENDING/, "the request the user said yes to is gone; the one that opened since is not accepted"); assert.deepEqual(sent, []);
    r = await ask("rm -rf build", "--decision", "accept", "--user-approved", "--request", "req-1");
    assert.equal(r.code, 0, r.out); assert.equal(sent[0].decision, "accept");
    reset("npm test"); r = await run("answer", "--thread", thread.id, "--decision", "decline", "extra", "words");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: unexpected text/, "words that belong to no flag stop the command"); assert.deepEqual(sent, []);
    reset("npm test"); r = await run("send", "--thread", thread.id, "--prompt", "Fix", "the", "login", "bug");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: unexpected text/, "a prompt whose quotes were lost is not sent as its first word"); assert.deepEqual(sent, []);
    r = await ask("git status", "--decision", "acceptForSession");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^NEEDS_USER_APPROVAL/); assert.deepEqual(sent, []);
    r = await ask("git status && rm -rf ~", "--decision", "accept");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^NEEDS_USER_APPROVAL/); assert.deepEqual(sent, []);
    const why = "git reset --hard discards uncommitted work, including changes from other sessions in this checkout. Prefer git stash.";
    reset("Redo merges with PR names; gate the result", why);
    r = await run("pending", "--thread", thread.id, "--json");
    assert.equal(JSON.parse(r.out)[0].approval.reason, why);
    r = await run("pending", "--thread", thread.id); assert.match(r.out, /why it asks: git reset --hard discards uncommitted work/);
    r = await ask("Redo merges with PR names; gate the result", "--decision", "accept", "--redirect", "--user-approved");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /--redirect only goes with --decision decline/); assert.deepEqual(sent, []);
    reset("Redo merges with PR names; gate the result", why);
    r = await run("answer", "--thread", thread.id, "--decision", "decline", "--redirect");
    assert.equal(r.code, 0, r.out); assert.match(r.out, /REDIRECTED/);
    assert.deepEqual(sent.map((p) => p.type), ["runtime-request.respond", "message.dispatch"]);
    assert.equal(sent[0].decision, "decline");
    assert.match(sent[1].text, /declined this permission request because the user is away: Redo merges with PR names/);
    assert.match(sent[1].text, /Why it asked: git reset --hard discards uncommitted work/);
    assert.match(sent[1].text, /Don't run it again, and don't get around the check/);
    assert.deepEqual(sent[1].dispatchMode, { type: "start_immediately" });
    assert.doesNotMatch(sent[1].text, /git restore|for example/, "the redirect names no command that could discard work");
    for (const mode of ["fail", "lookup", "handshake", "dropped", "held", "unknown"]) {
      dispatchMode = mode; reset("Redo merges with PR names; gate the result", why);
      r = await run("answer", "--thread", thread.id, "--decision", "decline", "--redirect");
      assert.equal(r.code, 1, `${mode}: ${r.out}`); assert.doesNotMatch(r.out, /REDIRECTED:/, mode); assert.equal(sent[0].decision, "decline", mode);
      const beforeSend = mode === "lookup" || mode === "handshake";
      assert.deepEqual(sent.map(p => p.type), beforeSend ? ["runtime-request.respond"] : ["runtime-request.respond", "message.dispatch"], mode);
      if (!beforeSend && mode !== "fail") {
        if (mode === "held") assert.match(r.out, /Ask the user before starting it/);
        assert.match(r.out, mode === "held" ? /QUEUE_HELD/ : /SENT_UNCONFIRMED/);
        assert.doesNotMatch(r.out, /REDIRECT_NOT_DELIVERED|Send it with:|--prompt-file/);
        assert.match(r.out, /do not send it again/i);
        continue;
      }
      const m = r.out.match(/REDIRECT_NOT_DELIVERED: .*Send it with: t3ctl send --thread \S+ --prompt-file (\S+)/);
      assert.ok(m, r.out);
      assert.doesNotMatch(r.out, /SENT_UNCONFIRMED/);
      assert.match(fs.readFileSync(m[1], "utf8"), /Don't run it again/, mode);
    }
    dispatchMode = "ok";
    reset("rm -rf build");
    r = await run("answer", "--thread", thread.id, "--decision", "decline");
    assert.equal(r.code, 0, r.out); assert.doesNotMatch(r.out, /REDIRECTED/); assert.deepEqual(sent.map((p) => p.type), ["runtime-request.respond"]);
    requests = [pendingReq("A-42", "rm -rf build"), pendingReq("B-42", "npm install")]; sent = [];
    r = await run("answer", "--thread", thread.id, "--request", "42", "--decision", "accept", "--user-approved");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: .*full request id/); assert.doesNotMatch(r.out, /A-42|B-42/); assert.deepEqual(sent, []);
    r = await run("answer", "--thread", thread.id, "--decision", "accept", "--user-approved");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /^AMBIGUOUS/); assert.deepEqual(sent, []);
    r = await run("answer", "--thread", thread.id, "--request", "B-42", "--decision", "accept", "--user-approved");
    assert.equal(r.code, 0, r.out); assert.equal(sent.length, 1); assert.equal(sent[0].requestId, "B-42");

    // WRITE_STATE: the last line of a failed write says whether a write request reached T3
    dispatchMode = "fail"; reset("npm test"); sent = [];
    r = await run("send", "--thread", thread.id, "--prompt", "continue");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /\nWRITE_STATE: unknown \([^\n]*never repeat it another way\)\n$/, "T3 got the request and refused it: it may have happened");
    dispatchMode = "ok";
    r = await run("send", "--thread", "no-such-thread-anywhere", "--prompt", "continue");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /\nWRITE_STATE: none \(nothing was sent\)\n$/, "stopped before any write request left"); assert.equal(sent.filter((x) => x.type === "message.dispatch").length, 1);
    r = await run("send", "--thread", thread.id, "--prompt", "continue", "--wait", "--timeout", "1");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /delivered: started[\s\S]*timed out waiting for reply\nWRITE_STATE: sent \(the message was delivered: started; only the wait for a reply ended, so don't send it again\)\n$/, "a wait that ends is not a lost send");
    r = await run("send", "--thread", thread.id, "--prompt", "Fix", "the", "bug");
    assert.match(r.out, /^USAGE: unexpected text[^\n]*\nWRITE_STATE: none \(nothing was sent\)\n$/);
    r = await run("read", "--thread", "no-such-thread-anywhere");
    assert.equal(r.code, 1, r.out); assert.doesNotMatch(r.out, /WRITE_STATE/, "a read never prints it");

    // record: bookkeeping for something done through T3's MCP; needs no T3 and no token
    fs.rmSync(path.join(tmp, "token"));
    r = await run("record", "--started", "mcp:launch:abc123");
    assert.equal(r.code, 0, r.out); assert.match(r.out, /^RECORDED: started/);
    assert.ok(Date.parse(JSON.parse(fs.readFileSync(path.join(tmp, "started-here.json"), "utf8"))["mcp:launch:abc123"]) > Date.now() - 60000);
    const startedFile = path.join(tmp, "started-here.json"), started = () => JSON.parse(fs.readFileSync(startedFile, "utf8"));
    fs.writeFileSync(startedFile, JSON.stringify({ ...started(), "old-thread": new Date(Date.now() - 400 * 864e5).toISOString() }));
    const atOnce = await Promise.all(["mcp:a", "mcp:b", "mcp:c", "mcp:d"].map((id) => run("record", "--started", id)));
    assert.deepEqual(atOnce.map((x) => x.code), [0, 0, 0, 0], atOnce.map((x) => x.out).join("|"));
    for (const id of ["mcp:launch:abc123", "old-thread", "mcp:a", "mcp:b", "mcp:c", "mcp:d"]) assert.ok(started()[id], `${id} is still recorded after records made at the same time`);
    assert.equal(fs.existsSync(`${startedFile}.lock`), false);
    r = await run("record", "--started", "x", "y"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: record --started/); assert.equal(started().x, undefined);
    r = await run("record"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: record --started/); assert.doesNotMatch(r.out, /WRITE_STATE/);
    r = await run("record", "--started"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE/);
  } finally { srv.close(); }
});
test("tools updates never overwrite the data files t3ctl keeps next to itself", () => {
  const fs = require("fs");
  const m = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "manifest.json"), "utf8"));
  const dests = new Set(m.files.filter((f) => f.kind === "tool").map((f) => f.dest));
  for (const data of ["token", "listen.json", "answered-here.json", "started-here.json"]) assert.ok(!dests.has(data), data);
  const fetcher = fs.readFileSync(path.join(__dirname, "..", "scripts", "t3tots_fetch.py"), "utf8");
  for (const del of fetcher.match(/rm -rf "[^"]+"|Remove-Item -Recurse -Force \$\w+/g)) assert.match(del, /\$T\b/, `installer deletes only its staging folder: ${del}`);
});

test("attachments: an invalid later image stops the whole batch before any upload", async () => {
  const fs = require("node:fs"), calls = [];
  const f = await fakeT3({
    shell: () => ({ projects: [{ id: "p", title: "Demo", defaultModelSelection: { model: "m" } }], threads: [] }),
    onRpc: tag => { calls.push(tag); return { rpcFailure: "unexpected request" }; },
  });
  try {
    const a = path.join(f.tmp, "a.png"), b = path.join(f.tmp, "b.jpg");
    fs.writeFileSync(a, "image");
    fs.writeFileSync(b, ""); fs.truncateSync(b, 10 * 1024 * 1024 + 1);
    const run = files => f.run("new", "--project", "p", "--prompt", "look", "--attach", files.join(","));
    for (const [files, error] of [[[a, b], /image too large/], [[a, b + ".txt"], /unsupported image type/]]) {
      const r = await run(files);
      assert.equal(r.code, 1, r.out);
      assert.match(r.out, error);
    }
    fs.truncateSync(b, 10 * 1024 * 1024);
    assert.match((await run(Array(9).fill(b))).out, /total image size/);
    assert.match((await run(Array(101).fill(a))).out, /too many attachments/);
    assert.deepEqual(calls, []);
  } finally { f.close(); fs.rmSync(f.tmp, { recursive: true, force: true }); }
});

test("files: scan long command text without dropping deeply nested paths", async () => {
  const root = path.resolve("demo"), name = path.join(root, "a".repeat(80), ...Array(20).fill("sub"), "made.js");
  const second = path.join(root, "folder with spaces", "other.js");
  const f = await fakeT3({
    shell: () => ({ projects: [{ id: "p", workspaceRoot: root }], threads: [th({ projectId: "p" })] }),
    projection: () => ({ runs: [{ id: "r", startedAt: "2026-01-01" }], turnItems: [
      { type: "assistant_message", runId: "r", text: "/a".repeat(30000) + "\n" + name + " " + second + " (created)" },
    ] }),
  });
  try {
    const r = await f.run("files", "--thread", "th1", "--copy", "no");
    assert.equal(r.code, 0, r.out);
    for (const file of [name, second]) assert.ok(r.out.includes(file + "  [mentioned]"), r.out);
  } finally { f.close(); require("node:fs").rmSync(f.tmp, { recursive: true, force: true }); }
});

test("fork and diff read history only to validate a run or count turns", async () => {
  let reads = 0;
  const calls = [];
  const f = await fakeT3({
    shell: () => ({ projects: [], threads: [th({ projectId: "proj" })] }),
    projection: () => {
      reads++;
      return { runs: [{ id: "r", status: "completed" }], checkpoints: [{ status: "ready", runId: null, appRunOrdinal: null }, { status: "missing", runId: "r", appRunOrdinal: 1 }] };
    },
    onRpc: (tag, payload) => { calls.push(payload); return { diff: "example" }; },
  });
  try {
    const run = (cmd, ...args) => f.run(cmd, "--thread", "th1", ...args);
    assert.equal((await run("fork")).code, 0);
    assert.equal((await run("diff", "--turn", "3")).code, 0);
    assert.equal(reads, 0);
    assert.deepEqual(calls[0].sourcePoint, { type: "latest_stable" });
    assert.equal(calls[1].toTurnCount, 3);
    assert.equal((await run("diff")).code, 0);
    assert.equal(calls[2].toTurnCount, 1);
    assert.equal((await run("fork", "--run", "unknown")).code, 1);
    assert.equal(calls.length, 3);
    assert.equal(reads, 3, "an unknown run is looked up in the whole thread too");
  } finally { f.close(); }
});

test("pr: linked PRs overlap, keep link order and isolate failed checks", async () => {
  const links = [1, 2, 3, 4].map(number => ({ number, repository: "org/demo" }));
  const batch = Promise.withResolvers();
  let active = 0, peak = 0;
  const f = await fakeT3({
    shell: () => ({ projects: [], threads: [th({ projectId: "proj" })] }),
    projection: () => ({ thread: { pullRequests: links } }),
    onRpc: async (tag, { number }) => {
      if (tag === "pullRequests.summary") {
        active++;
        peak = Math.max(peak, active);
        if (active === 3) batch.resolve();
        await batch.promise;
        active--;
        return { title: "review " + number, state: "open" };
      }
      return number === 2 ? { rpcFailure: "checks unavailable" } : { checks: [] };
    },
  });
  const limit = setTimeout(batch.resolve, 5000);
  try {
    const r = await f.run("pr", "--thread", "th1");
    assert.equal(r.code, 0, r.out);
    assert.match(r.out, /org\/demo#1.*review 1.*org\/demo#2.*checks unavailable.*org\/demo#3.*org\/demo#4/s);
    assert.equal(peak, 3);
  } finally { clearTimeout(limit); f.close(); }
});

test("files: a file reached through a linked folder that points outside the project is not copied", async () => {
  const fs = require("fs"), os = require("os");
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-files-"));
  const root = path.join(base, "project"), outside = path.join(base, "outside");
  fs.mkdirSync(root); fs.mkdirSync(outside);
  fs.writeFileSync(path.join(outside, "private.txt"), "not part of the project");
  fs.writeFileSync(path.join(root, "result.txt"), "made by the thread");
  fs.symlinkSync(outside, path.join(root, "linked"), "junction");
  const project = { id: "proj-files-1", title: "Files", workspaceRoot: root };
  const thread = { id: "thread-files-01", title: "Files thread", projectId: project.id, status: "idle" };
  const t3 = await fakeT3({
    shell: () => ({ projects: [project], threads: [thread] }),
    projection: () => ({ thread, runs: [{ id: "run-1", startedAt: "2026-01-01T00:00:00Z", completedAt: "2026-01-01T00:01:00Z" }], checkpoints: [],
      turnItems: [{ runId: "run-1", type: "file_change", fileName: path.join(root, "result.txt") }, { runId: "run-1", type: "file_change", fileName: path.join(root, "linked", "private.txt") }] }),
  });
  try {
    const r = await t3.run("files", "--thread", thread.id);
    assert.equal(r.code, 0, r.out);
    const line = (name) => r.out.split("\n").find((l) => l.includes(name)) || "";
    assert.match(line("private.txt"), /not copied: outside the project/, r.out);
    assert.match(line("result.txt"), /->/, r.out);
    assert.ok(!fs.existsSync(path.join(t3.tmp, "out", "linked", "private.txt")), "the outside file was copied");
  } finally { t3.close(); }
});
test("insideProject: real paths decide; the root itself and sibling folders with a shared prefix are outside", () => {
  const fs = require("fs"), os = require("os");
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-inside-"));
  const root = path.join(base, "app"), sibling = path.join(base, "app-secrets");
  fs.mkdirSync(path.join(root, "src"), { recursive: true }); fs.mkdirSync(sibling);
  fs.writeFileSync(path.join(root, "src", "a.txt"), "x"); fs.writeFileSync(path.join(sibling, "b.txt"), "x");
  assert.ok(t.insideProject(path.join(root, "src", "a.txt"), root));
  assert.ok(!t.insideProject(path.join(sibling, "b.txt"), root));
  assert.ok(!t.insideProject(root, root));
  assert.ok(!t.insideProject(path.join(root, "..", "app-secrets", "b.txt"), root));
  assert.ok(!t.insideProject(path.join(root, "src", "a.txt"), ""));
});
test("modelSel: --effort without --model changes the inherited model's effort instead of being dropped", () => {
  const codex = { instanceId: "codex", model: "gpt-6.1-sol", options: [{ id: "reasoningEffort", value: "low" }, { id: "serviceTier", value: "default" }] };
  assert.deepEqual(t.modelSel({ effort: "xhigh" }, codex, null), { instanceId: "codex", model: "gpt-6.1-sol", options: [{ id: "serviceTier", value: "default" }, { id: "reasoningEffort", value: "xhigh" }] });
  assert.deepEqual(t.modelSel({ effort: "high" }, { instanceId: "claudeAgent", model: "claude-opus-5-5" }, null), { instanceId: "claudeAgent", model: "claude-opus-5-5", options: [{ id: "effort", value: "high" }] });
  assert.deepEqual(t.modelSel({}, codex, null), codex);
  const s = { threads: [{ modelSelection: { instanceId: "codex", model: "gpt-6.1-sol", options: [{ id: "reasoningEffort", value: "low" }] } }] };
  assert.deepEqual(t.modelSel({ model: "gpt-6.1-sol", effort: "max" }, null, s), { instanceId: "codex", model: "gpt-6.1-sol", options: [{ id: "reasoningEffort", value: "max" }] });
});
test("new and tasks --upsert: --worktree starts the thread in its own worktree; without it, the project folder", async () => {
  const project = { id: "proj-wt-1", title: "Worktrees", workspaceRoot: "/work/wt", defaultModelSelection: { instanceId: "codex", model: "gpt-6.1-sol" } };
  const sent = [];
  const t3 = await fakeT3({
    shell: () => ({ projects: [project], threads: [] }),
    onRpc: (tag, payload) => { sent.push({ tag, payload }); return tag === "orchestration.launchThread" ? { threadId: "thread-wt-1" } : { task: { id: "task-1" } }; },
  });
  const strategies = (tag) => sent.filter((x) => x.tag === tag).map((x) => x.payload.workspaceStrategy);
  try {
    let r = await t3.run("new", "--project", project.id, "--prompt", "hi"); assert.equal(r.code, 0, r.out);
    r = await t3.run("new", "--project", project.id, "--prompt", "hi", "--worktree", "main"); assert.equal(r.code, 0, r.out);
    r = await t3.run("new", "--project", project.id, "--prompt", "hi", "--effort", "xhigh"); assert.equal(r.code, 0, r.out);
    r = await t3.run("tasks", "--upsert", "--project", project.id, "--title", "Nightly", "--prompt", "hi", "--every", "1h", "--worktree", "develop"); assert.equal(r.code, 0, r.out);
    assert.deepEqual(strategies("orchestration.launchThread"), [{ type: "root" }, { type: "worktree", baseRef: "main" }, { type: "root" }]);
    assert.deepEqual(strategies("scheduledTasks.upsert"), [{ type: "worktree", baseRef: "develop" }]);
    assert.deepEqual(sent[2].payload.modelSelection, { instanceId: "codex", model: "gpt-6.1-sol", options: [{ id: "reasoningEffort", value: "xhigh" }] });
    const before = sent.length;
    r = await t3.run("new", "--project", project.id, "--prompt", "hi", "--worktree"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE/);
    r = await t3.run("new", "--project", project.id, "--prompt", "hi", "--worktree=  "); assert.equal(r.code, 1, r.out); assert.match(r.out, /--worktree needs the base branch/);
    assert.equal(sent.length, before);
  } finally { t3.close(); }
});
test("archive and unarchive: idle threads only, archived threads found through T3's archived list, nothing sent when already in that state", async () => {
  const idle = { id: "thread-arch-idle", title: "Done work", status: "idle", archivedAt: null };
  const busy = { id: "thread-arch-busy", title: "Still going", status: "running", activeRunId: "run-9", archivedAt: null };
  const old = { id: "thread-arch-old1", title: "Old archived", status: "idle", archivedAt: "2026-01-01T00:00:00Z" };
  const sent = [];
  const t3 = await fakeT3({
    shell: () => ({ projects: [], threads: [idle, busy], archivedThreads: [] }),
    onRpc: (tag, payload) => {
      if (tag === "orchestration.getArchivedShellSnapshot") return { schemaVersion: 1, snapshotSequence: 1, projects: [], threads: [old] };
      sent.push(payload); return {};
    },
  });
  try {
    let r = await t3.run("archive", "--thread", idle.id); assert.equal(r.code, 0, r.out); assert.match(r.out, /archived "Done work"/);
    r = await t3.run("archive", "--thread", busy.id); assert.equal(r.code, 1, r.out); assert.match(r.out, /^THREAD_RUNNING/);
    r = await t3.run("archive", "--thread", old.id); assert.equal(r.code, 0, r.out); assert.match(r.out, /already archived/);
    r = await t3.run("unarchive", "--thread", old.id); assert.equal(r.code, 0, r.out); assert.match(r.out, /unarchived "Old archived"/);
    r = await t3.run("unarchive", "--thread", "Old archived"); assert.equal(r.code, 0, r.out); assert.match(r.out, /unarchived "Old archived"/);
    r = await t3.run("unarchive", "--thread", idle.id); assert.equal(r.code, 0, r.out); assert.match(r.out, /already not archived/);
    r = await t3.run("unarchive", "--thread", "no-such-thread-zz"); assert.equal(r.code, 1, r.out); assert.match(r.out, /NOT_FOUND/);
    assert.deepEqual(sent.map((p) => [p.type, p.threadId]), [["thread.archive", idle.id], ["thread.unarchive", old.id], ["thread.unarchive", old.id]]);
  } finally { t3.close(); }
});

test("files: a file that only changed during the run is listed but copied only when picked with --include", async () => {
  const fs = require("fs"), os = require("os");
  const root = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-include-"));
  fs.writeFileSync(path.join(root, "made.txt"), "the thread wrote this");
  fs.writeFileSync(path.join(root, "other.txt"), "another session wrote this");
  const project = { id: "proj-include-1", title: "Include", workspaceRoot: root };
  const thread = { id: "thread-include-01", title: "Include thread", projectId: project.id, status: "idle" };
  const started = new Date(Date.now() - 60000).toISOString(), done = new Date(Date.now() + 60000).toISOString();
  const t3 = await fakeT3({
    shell: () => ({ projects: [project], threads: [thread] }),
    projection: () => ({ thread, runs: [{ id: "run-1", startedAt: started, completedAt: done }], checkpoints: [],
      turnItems: [{ runId: "run-1", type: "file_change", fileName: path.join(root, "made.txt") }] }),
  });
  const line = (out, name) => out.split("\n").find((l) => l.includes(name)) || "";
  const copied = (name) => fs.existsSync(path.join(t3.tmp, "out", name));
  try {
    let r = await t3.run("files", "--thread", thread.id);
    assert.equal(r.code, 0, r.out);
    assert.match(line(r.out, "made.txt"), /->/);
    assert.match(line(r.out, "other.txt"), /not copied: changed during the run, but nothing shows this thread made it/);
    assert.ok(copied("made.txt") && !copied("other.txt"));
    r = await t3.run("files", "--thread", thread.id, "--include", "other.txt");
    assert.equal(r.code, 0, r.out); assert.match(line(r.out, "other.txt"), /->/); assert.ok(copied("other.txt"));
    fs.rmSync(path.join(t3.tmp, "out"), { recursive: true });
    r = await t3.run("files", "--thread", thread.id, `--include=${path.join(root, "other.txt")}`);
    assert.equal(r.code, 0, r.out); assert.ok(copied("other.txt"), r.out);
  } finally { t3.close(); }
});

test("findThread: an archived thread with the exact title wins over an active thread that only contains the words", async () => {
  const live = { id: "thread-live-follow", title: "Release follow up", status: "idle", archivedAt: null, updatedAt: "2026-10-02T00:00:00Z" };
  const old = { id: "thread-arch-release", title: "Release", status: "idle", archivedAt: "2026-10-01T00:00:00Z", updatedAt: "2026-10-01T00:00:00Z" };
  const notes = { id: "thread-arch-notes", title: "Release notes", status: "idle", archivedAt: "2026-09-01T00:00:00Z", updatedAt: "2026-09-01T00:00:00Z" };
  const sent = [];
  const t3 = await fakeT3({
    shell: () => ({ projects: [], threads: [live], archivedThreads: [] }),
    onRpc: (tag, payload) => (tag === "orchestration.getArchivedShellSnapshot" ? { threads: [old, notes] } : (sent.push(payload), {})),
  });
  try {
    let r = await t3.run("unarchive", "--thread", "Release"); assert.equal(r.code, 0, r.out); assert.match(r.out, /unarchived "Release"/);
    r = await t3.run("archive", "--thread", "Release follow up"); assert.equal(r.code, 0, r.out); assert.match(r.out, /archived "Release follow up"/);
    r = await t3.run("archive", "--thread", "follow"); assert.equal(r.code, 0, r.out); assert.match(r.out, /archived "Release follow up"/);
    r = await t3.run("unarchive", "--thread", "Rel"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^AMBIGUOUS/);
    assert.deepEqual(sent.map((p) => [p.type, p.threadId]), [["thread.unarchive", old.id], ["thread.archive", live.id], ["thread.archive", live.id]]);
  } finally { t3.close(); }
});
test("modelSel: --effort uses each provider's own effort option name", () => {
  for (const [instanceId, key] of [["muse", "reasoningEffort"], ["grok", "reasoningEffort"], ["codex", "reasoningEffort"], ["opencode", "variant"], ["claudeAgent", "effort"]])
    assert.deepEqual(t.modelSel({ effort: "high" }, { instanceId, model: "m" }, null).options, [{ id: key, value: "high" }], instanceId);
});

test("files: a hard link inside the project is held back until the user picks it, since its content may live elsewhere", async () => {
  const fs = require("fs"), os = require("os");
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-hardlink-"));
  const root = path.join(base, "app"), outside = path.join(base, "outside");
  fs.mkdirSync(root); fs.mkdirSync(outside);
  fs.writeFileSync(path.join(outside, "notes.txt"), "OUTSIDE-NOTES");
  fs.linkSync(path.join(outside, "notes.txt"), path.join(root, "linked-notes.txt"));
  fs.writeFileSync(path.join(root, "made.txt"), "made");
  const project = { id: "proj-hardlink-1", title: "Hard link", workspaceRoot: root };
  const thread = { id: "thread-hardlink-01", title: "Hard link thread", projectId: project.id, status: "idle" };
  const t3 = await fakeT3({
    shell: () => ({ projects: [project], threads: [thread] }),
    projection: () => ({ thread, runs: [{ id: "run-1", startedAt: "2026-01-01T00:00:00Z", completedAt: "2026-01-01T00:01:00Z" }], checkpoints: [],
      turnItems: ["linked-notes.txt", "made.txt"].map((n) => ({ runId: "run-1", type: "file_change", fileName: path.join(root, n) })) }),
  });
  const copied = (name) => fs.existsSync(path.join(t3.tmp, "out", name));
  try {
    let r = await t3.run("files", "--thread", thread.id); assert.equal(r.code, 0, r.out);
    assert.match(r.out.split("\n").find((x) => x.includes("linked-notes.txt")) || "", /not copied: hard link/);
    assert.ok(copied("made.txt") && !copied("linked-notes.txt"));
    r = await t3.run("files", "--thread", thread.id, "--include", "linked-notes.txt"); assert.equal(r.code, 0, r.out);
    assert.ok(copied("linked-notes.txt"), r.out);
  } finally { t3.close(); }
});
test("findThread: when T3's archived list can't be read, NOT_FOUND says the archive wasn't checked", async () => {
  const t3 = await fakeT3({
    shell: () => ({ projects: [], threads: [{ id: "thread-live-001", title: "Live", status: "idle" }], archivedThreads: [] }),
    onRpc: (tag) => (tag === "orchestration.getArchivedShellSnapshot" ? { rpcFailure: "archive rpc down" } : {}),
  });
  try {
    const r = await t3.run("read", "--thread", "Release");
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, /^NOT_FOUND: no thread matches "Release".*T3's archived threads couldn't be checked: .*archive rpc down/s);
  } finally { t3.close(); }
});
test("modelSel: --effort ignores empty option slots and trims the value", () => {
  assert.deepEqual(t.modelSel({ effort: " high " }, { instanceId: "codex", model: "gpt-6.1-sol", options: [null, { id: "reasoningEffort", value: "low" }] }, null).options,
    [{ id: "reasoningEffort", value: "high" }]);
});

test("oneById: a full id or a part that fits one item; a part that fits several is AMBIGUOUS, never the first or all of them", () => {
  const runs = [{ id: "run-q1" }, { id: "run-q2" }, { id: "run-q" }], starts = (id, s) => id.startsWith(s);
  assert.equal(t.oneById(runs, "run-q1", "queued run", starts).id, "run-q1");
  assert.equal(t.oneById(runs, "run-q", "queued run", starts).id, "run-q", "an exact id wins over the runs it is a prefix of");
  assert.equal(t.oneById(runs, "run-q2", "queued run", starts).id, "run-q2");
  assert.throws(() => t.oneById(runs, "run", "queued run", starts), /AMBIGUOUS: run matches 3 queued runs \(run-q1, run-q2, run-q\); pass the full id\. Nothing was changed\./);
  assert.throws(() => t.oneById(runs, "nope", "queued run", starts), /no queued run matches nope/);
  assert.throws(() => t.oneById([{ id: "a-sub1" }, { id: "b-sub1" }], "sub1", "subagent", (id, s) => id.endsWith(s)), /AMBIGUOUS: sub1 matches 2 subagents/);
  const o = t.parseFlags("send", ["--prompt", "Fix", "the", "bug", "--queue"]);
  assert.deepEqual([o.prompt, o.queue, o.stray], ["Fix", true, ["the", "bug"]], "words that belong to no flag are kept apart so the command can refuse them");
});

test("threads --main: a thread started through T3's MCP is hidden as agent-spawned until T3 Tots records it as its own", () => {
  const mcp = { id: "mcp:launch:1", creationSource: "mcp" }, user = { id: "u1", creationSource: "web" }, sub = { id: "s1", creationSource: "provider" };
  assert.deepEqual([mcp, user, sub].map((x) => t.isMainThread(x)), [false, true, false]);
  assert.deepEqual([mcp, user, sub].map((x) => t.isMainThread(x, { "mcp:launch:1": "2026-11-13T00:00:00Z" })), [true, true, false]);
});

test("WRITE_STATE: every request t3ctl can send is listed as a write or as a read", () => {
  const src = require("fs").readFileSync(path.join(__dirname, "..", "tools", "t3ctl"), "utf8");
  const writes = new Set(src.match(/const WRITE_TAGS = new Set\(\[([^\]]+)\]\)/)[1].match(/[A-Za-z.]+/g));
  const reads = new Set(["attachments.createUploadUrl", "orchestration.getArchivedShellSnapshot", "orchestration.getFullThreadDiff", "orchestration.searchThreads",
    "pullRequests.checks", "pullRequests.list", "pullRequests.summary", "scheduledTasks.list", "scheduledTasks.subscribe"]);
  const sent = [...new Set([...src.matchAll(/(?:rpc|stream|subscribe)\("([A-Za-z]+\.[A-Za-z]+)"/g)].map((m) => m[1]))];
  assert.ok(sent.length >= 10, `found ${sent.length} request tags`);
  for (const tag of sent) assert.ok(writes.has(tag) !== reads.has(tag), `${tag} must be in WRITE_TAGS or in this test's list of reads, not both or neither`);
  for (const tag of ["orchestration.dispatchCommand", "orchestration.launchThread", "scheduledTasks.upsert", "scheduledTasks.runNow", "scheduledTasks.delete", "scheduledTasks.setEnabled"]) assert.ok(writes.has(tag), `${tag} changes T3`);
});

test("usage lists the options skills pass to new, and a held queue tells the bot to ask first", () => {
  const { execFileSync } = require("child_process"), file = path.join(__dirname, "..", "tools", "t3ctl");
  const usage = execFileSync(process.execPath, [file], { encoding: "utf8" });
  for (const flag of ["--runtime approval-required/auto-accept-edits/auto/full-access", "--title x", "--mode plan", "record --started"]) assert.ok(usage.includes(flag), `usage names ${flag}`);
  const held = require("fs").readFileSync(file, "utf8").match(/QUEUE_HELD: [^`]*/)[0];
  assert.match(held, /Ask the user before starting it/); assert.doesNotMatch(held, /Start it with/);
});

test("watchSnap: redacts secrets and home folder and treats background waiting as running", () => {
  const home = require("os").homedir();
  const s = t.watchSnap(
    { id: "w1", title: "BG", status: "waiting", activeRunId: null, activityRunStatus: "waiting", updatedAt: "2026-01-01T00:00:00Z", lastError: { message: "bad key " + "ghp_" + "a".repeat(25) } },
    { turnItems: [{ type: "assistant_message", text: `saved in ${home}/demo with token ` + "sk-ant-" + "b".repeat(25) }], runs: [], runtimeRequests: [] },
    Date.parse("2026-01-01T00:00:00Z")
  );
  assert.equal(s.state, "running");
  assert.ok(!s.reply.includes("sk-ant-"), s.reply);
  assert.ok(!s.reply.includes(home), s.reply);
  assert.ok(!s.error.includes("ghp_"), s.error);
});

test("send: one queued read followed by a stalled read never claims a resume", async () => {
  const sent = [];
  let reads = 0;
  const f = await fakeT3({
    shell: () => ({ projects: [], threads: [th()] }),
    onRpc: (_, payload) => { sent.push(payload); return {}; },
    projection: () => ++reads === 1 ? { runs: [{ id: "r1", status: "queued", userMessageId: sent[0].messageId }] } : undefined,
  });
  try {
    const r = await f.run("send", "--thread", "th1", "--prompt", "hello");
    assert.equal(r.code, 1, r.out);
    assert.equal(reads, 2);
    assert.deepEqual(sent.map(x => x.type), ["message.dispatch"]);
    assert.match(r.out, /queue was not resumed/i);
    assert.doesNotMatch(r.out, /resuming the queue didn't start it|--resume/);
  } finally { f.close(); require("node:fs").rmSync(f.tmp, { recursive: true, force: true }); }
});

for (const [label, queuedReads, resume] of [
  ["two early queued snapshots do not resume a message about to start", 2, false],
  ["a persistently stuck message resumes once and is verified", 4, true],
]) test("send: " + label, async () => {
  const dispatched = [];
  let reads = 0;
  const f = await fakeT3({
    shell: () => ({ projects: [], threads: [th()] }),
    onRpc: (_, payload) => { dispatched.push(payload); return {}; },
    projection: () => ({ runs: [{ id: "r1", status: ++reads <= queuedReads ? "queued" : "running", userMessageId: dispatched[0].messageId }] }),
  });
  try {
    const r = await f.run("send", "--thread", "th1", "--prompt", "hello");
    assert.equal(r.code, 0, r.out);
    assert.match(r.out, resume ? /DELIVERY_FIXED/ : /started/);
    assert.deepEqual(dispatched.map(x => x.type), resume ? ["message.dispatch", "queue.resume"] : ["message.dispatch"]);
  } finally { f.close(); require("node:fs").rmSync(f.tmp, { recursive: true, force: true }); }
});

test("waiting run, live: send queues cleanly behind waiting, stop interrupts it, status ignores internal/userOnly requests", async () => {
  const dispatched = [];
  const threadObj = { id: "thread-wait-01", title: "BG Task", status: "waiting", activeRunId: null, activityRunStatus: "waiting", updatedAt: "2026-01-01T00:00:00Z", pendingRuntimeRequest: { id: "ti-1", userOnly: true } };
  const runs = [{ id: "run-wait-1", status: "waiting", startedAt: "2026-01-01T00:00:00Z" }];
  const t3 = await fakeT3({
    shell: () => ({ projects: [], threads: [threadObj], archivedThreads: [] }),
    projection: () => ({ thread: threadObj, runs, turnItems: [], runtimeRequests: [{ id: "int-1", kind: "dynamic_tool_call", status: "pending", createdAt: "2026-01-01T00:00:00Z" }] }),
    onRpc: (tag, payload) => {
      if (tag === "orchestration.dispatchCommand") {
        dispatched.push(payload);
        if (payload.type === "message.dispatch") runs.push({ id: "run-q-2", status: "queued", userMessageId: payload.messageId });
        return { ok: true };
      }
      return {};
    },
  });
  try {
    let r = await t3.run("send", "--thread", "thread-wait-01", "--prompt", "follow up");
    assert.equal(r.code, 0, r.out);
    assert.match(r.out, /queued after background work/);
    assert.match(r.out, /queued: the thread is waiting on background work/);
    assert.ok(!dispatched.some((d) => d.type === "queue.resume"), "must not dispatch queue.resume for waiting run");
    r = await t3.run("stop", "--thread", "thread-wait-01");
    assert.equal(r.code, 0, r.out);
    assert.match(r.out, /stopped "BG Task"/);
    assert.ok(dispatched.some((d) => d.type === "run.interrupt" && d.runId === "run-wait-1"), "stop interrupts waiting run");
    r = await t3.run("status", "--thread", "thread-wait-01", "--json");
    assert.equal(r.code, 0, r.out);
    const st = JSON.parse(r.out);
    assert.equal(st.pendingRequests, 0);
    assert.equal(st.userOnlyCard, true);
    assert.equal(st.state, "running");
  } finally { t3.close(); }
});

test("t3ctl redacts secrets across read, pending, raw, status, answer confirmation, and newline-prefixed RPC errors", async () => {
  const sec = "sk-" + "ant-abcdefghijklmnopqrstuvwxyz0123";
  const sec2 = "gh" + "p_" + "b".repeat(25);
  const threadObj = { id: "thread-red-01", title: `Fix ${sec}`, status: "idle", updatedAt: "2026-01-01T00:00:00Z" };
  let resolved = false;
  const req = { id: "req-red-1", kind: "user_input", status: "pending", createdAt: "2026-01-01T00:00:00Z" };
  const qItem = {
    type: "user_input_request", requestId: "req-red-1",
    questions: [{
      id: "q1", header: "Key", question: `Pick ${sec}`, allowCustomAnswer: true, required: true,
      options: [{ label: `Use ${sec}`, value: `wire-${sec}` }, { label: "Plain", value: "plain" }],
    }],
  };
  const t3 = await fakeT3({
    shell: () => ({ projects: [], threads: [threadObj], archivedThreads: [] }),
    projection: () => ({
      thread: threadObj,
      runs: [{ id: "run-1", status: "completed" }],
      runtimeRequests: [{ ...req, status: resolved ? "resolved" : "pending" }],
      turnItems: [{ type: "assistant_message", text: `secretAccessKey: ${sec2}` }, qItem],
    }),
    onRpc: (tag, payload) => {
      if (tag === "orchestration.dispatchCommand" && payload.type === "runtime-request.respond") { resolved = true; return { ok: true }; }
      if (tag === "orchestration.searchThreads") return { rpcFailure: `failed:\n${sec}` };
      return {};
    },
  });
  try {
    for (const args of [["read", "--thread", "thread-red-01"], ["pending", "--thread", "thread-red-01", "--json"], ["status", "--thread", "thread-red-01", "--json"], ["raw", "--thread", "thread-red-01"]]) {
      const r = await t3.run(...args);
      assert.equal(r.code, 0, r.out);
      assert.ok(!r.out.includes(sec) && !r.out.includes(sec2), `${args[0]} leaked secret: ${r.out}`);
      assert.match(r.out, /\[redacted\]/, args[0]);
    }
    const ans = await t3.run("answer", "--thread", "thread-red-01", "--request", "req-red-1", "--pick", "Use [redacted]");
    assert.equal(ans.code, 0, ans.out);
    assert.ok(!ans.out.includes(sec), `answer confirmation leaked secret: ${ans.out}`);
    const errRes = await t3.run("search", "--query", "test");
    assert.equal(errRes.code, 1);
    assert.ok(!errRes.out.includes(sec), `RPC error leaked newline-prefixed secret: ${errRes.out}`);
    assert.match(errRes.out, /\[redacted\]/);
  } finally { t3.close(); }
});

test("matchOption: rejects ambiguous cleaned labels instead of falling back to custom answer", () => {
  const q = {
    id: "q1", allowCustomAnswer: true, multiSelect: false,
    options: [
      { label: "Use " + "sk-" + "ant-aaaaaaaaaaaaaaaaaaaaaaaaaa", value: "v1" },
      { label: "Use " + "sk-" + "ant-bbbbbbbbbbbbbbbbbbbbbbbbbb", value: "v2" },
    ],
  };
  assert.throws(() => t.buildAnswer(q, "Use [redacted]", true), /AMBIGUOUS/);
  assert.equal(t.buildAnswer(q, "2", true), "v2");
});

test("watch keeps credentials out of unreadable-thread notices and saved errors", async () => {
  const fs = require("node:fs");
  const t3 = await fakeT3({ shell: () => ({ projects: [], threads: [], archivedThreads: [] }) });
  try {
    const query = "accessToken=watchDummyValue";
    const state = path.join(t3.tmp, "watch-test.json");
    const run = () => t3.run("watch", "--thread", query, "--state", state, "--json");
    const first = await run();
    assert.equal(first.code, 0, first.out);
    assert.match(first.out, /unreadable/);
    assert.doesNotMatch(first.out + fs.readFileSync(state, "utf8"), /watchDummyValue/);
    const again = await run();
    assert.equal(again.code, 0, again.out);
    assert.equal(again.out.trim(), "");
  } finally { t3.close(); }
});

test("t3ctl --version prints VERSION without T3 running and rejects extra arguments", () => {
  const { execFileSync, spawnSync } = require("child_process"), fs = require("fs");
  const file = path.join(__dirname, "..", "tools", "t3ctl");
  const want = fs.readFileSync(path.join(__dirname, "..", "VERSION"), "utf8").trim();
  assert.equal(t.toolVersion(path.join(__dirname, "..", "tools")), want);
  assert.equal(execFileSync(process.execPath, [file, "--version"], { encoding: "utf8" }).trim(), want);
  const bad = spawnSync(process.execPath, [file, "--version", "extra"], { encoding: "utf8" });
  assert.equal(bad.status, 1);
  assert.match(bad.stderr, /USAGE/);
  assert.equal(t.fetchTimeoutMs(30000, { T3_FETCH_TIMEOUT_MS: "5000" }), 5000);
  assert.equal(t.fetchTimeoutMs(30000, { T3_FETCH_TIMEOUT_MS: "0" }), 30000);
  assert.equal(t.rpcTimeoutMs(60000, { T3_RPC_TIMEOUT_MS: "12000" }), 12000);
});

test("answer --answer-file preserves UTF-8 Chinese curly quotes, supports stdin (-), and rejects conflicting flags", async () => {
  const fs = require("fs"), { execFile } = require("child_process");
  const thread = { id: "thread-af-01", title: "Answer file", status: "running", activeRunId: "r1" };
  let reqs = [{ id: "req-af-1", kind: "user_input", status: "pending", createdAt: "2026-01-01T00:00:00Z", responseCapability: { type: "resumable" } }];
  const questions = [{ id: "q1", header: "Reply", question: "What?", options: [], allowCustomAnswer: true }];
  const sent = [];
  const t3 = await fakeT3({
    shell: () => ({ projects: [], threads: [thread] }),
    projection: () => ({
      thread, runs: [{ id: "r1", status: "running" }],
      runtimeRequests: reqs,
      turnItems: [{ type: "user_input_request", requestId: "req-af-1", questions }],
    }),
    onRpc: (tag, payload) => {
      if (tag === "orchestration.dispatchCommand" && payload.type === "runtime-request.respond") {
        sent.push(payload);
        reqs = [{ ...reqs[0], status: "resolved", answers: payload.answers }];
        return {};
      }
      return {};
    },
  });
  const runWithInput = (input, ...a) => new Promise((r) => {
    const child = execFile(process.execPath, [path.join(t3.tmp, "t3ctl"), ...a],
      { env: { ...process.env, T3_HOME: path.join(t3.tmp, "t3") } },
      (err, out, errOut) => r({ code: err ? err.code : 0, out: out + errOut }));
    child.stdin.end(input);
  });
  try {
    const text = "保留‘单引号’和“双引号”\n第二行";
    const file = path.join(t3.tmp, "reply.txt");
    fs.writeFileSync(file, "\uFEFF" + text.replace("\n", "\r\n"), "utf8");
    let r = await t3.run("answer", "--thread", thread.id, "--request", "req-af-1", "--answer-file", file, "--text", "both");
    assert.equal(r.code, 1);
    assert.match(r.out, /USAGE: give only one of/);
    assert.equal(sent.length, 0);

    r = await t3.run("answer", "--thread", thread.id, "--request", "req-af-1", "--answer-file", file);
    assert.equal(r.code, 0, r.out);
    assert.equal(sent.length, 1);
    assert.deepEqual(sent[0].answers, { q1: text });

    reqs = [{ id: "req-af-1", kind: "user_input", status: "pending", createdAt: "2026-01-01T00:00:00Z", responseCapability: { type: "resumable" } }];
    sent.length = 0;
    r = await runWithInput(text, "answer", "--thread", thread.id, "--request", "req-af-1", "--answer-file", "-");
    assert.equal(r.code, 0, r.out);
    assert.equal(sent.length, 1);
    assert.deepEqual(sent[0].answers, { q1: text });
  } finally { t3.close(); }
});
