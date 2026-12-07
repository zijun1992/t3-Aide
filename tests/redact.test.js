// Unit and fake-server tests for t3ctl's redaction. Run: node --test tests/*.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), os = require("os"), path = require("path"), http = require("http"), { execFile } = require("child_process");
const r = require(path.join(__dirname, "..", "tools", "redact"));
const t3 = require(path.join(__dirname, "..", "tools", "t3ctl"));

const SK = "sk-proj-" + "A".repeat(24);
const AWS = "AKIA" + "B".repeat(16);
const SLACK = "https://hooks.slack.com/services/" + "T000/B000/XXXX";
const JWT = "eyJ" + "a".repeat(20) + "." + "b".repeat(10) + ".c";
const BASIC = "Authorization: Basic " + "dXNlcjpwYXNz";
const KEYWORD = "token = " + "abcdefghij";
const SECRET_TEXT = `Use ${SK} and ${AWS} and ${SLACK} and ${JWT} and ${BASIC} and ${KEYWORD} now.`;

test("redact: every supported secret shape becomes [redacted], plain words stay", () => {
  for (const value of [SK, AWS, SLACK, JWT, BASIC, KEYWORD]) {
    const out = r.clean(`before ${value} after`);
    assert.match(out, /\[redacted\]/, value);
    assert.ok(!out.includes(value), `raw value survived: ${out}`);
  }
  assert.equal(r.clean("nothing secret here, just words"), "nothing secret here, just words");
});

test("cleanEvent: text is redacted and ids are kept", () => {
  const e = { id: "id-1", threadId: "thread-1", requestId: "request-1", title: SECRET_TEXT,
    questions: [{ id: "question-1", question: SECRET_TEXT, options: [{ label: SECRET_TEXT }] }] };
  r.cleanEvent(e);
  const out = JSON.stringify(e);
  assert.ok(!out.includes(SK), out); assert.ok(!out.includes(AWS), out); assert.match(out, /\[redacted\]/);
  assert.equal(e.id, "id-1"); assert.equal(e.threadId, "thread-1"); assert.equal(e.requestId, "request-1"); assert.equal(e.questions[0].id, "question-1");
});

test("redact: a sk- inside an ordinary word is not a key", () => {
  for (const plain of ["Fix task-" + "scheduler-retry-backoff-logic", "C:\\worktrees\\risk-" + "assessment-for-payments-v2", "desk-" + "booking-system-redesign"]) {
    assert.equal(r.clean(plain), plain);
  }
});

test("redact: quoted Authorization, prefixed env names and credential-named fields", () => {
  const basic = "Basic " + "dXNlcjpwYXNz";
  assert.ok(!r.clean('{"Authorization":"' + basic + '"}').includes("dXNlcjpwYXNz"));
  assert.match(r.clean('{"Authorization":"' + basic + '"}'), /\[redacted\]/);
  for (const line of ["DATABASE_PASSWORD=" + "hunter2secret", "AWS_SECRET_ACCESS_KEY=" + "abcdefghijklmnopqrstuvwxyz0123456789ABCD", "MY_API_KEY=" + "abcdefghijklmnop"]) {
    assert.ok(!r.clean(line).includes(line.split("=")[1]), line); assert.match(r.clean(line), /\[redacted\]/);
  }
  for (const line of ["PASSWORD=hello\\ world command", "PASSWORD=\"hello\"'world' command", "Authorization: Basic dToxMjM0", 'PASSWORD="line1\nline2" command']) {
    assert.match(r.clean(line), /^\[redacted\]/, line); assert.ok(!r.clean(line).includes("world"), line);
  }
  assert.equal(r.clean("DATABASE_URL=postgres://alice:s3cret@db/app"), "DATABASE_URL=postgres://[redacted]@db/app");
  assert.match(r.clean('{"password":"secret","message":"connection refused"}'), /connection refused/);
  const e = { token: "opaque", access_token: "opaque", DATABASE_PASSWORD: "opaque", headers: { Authorization: basic }, password: "hunter2", id: "id-1", threadId: "thread-1" };
  r.cleanEvent(e);
  assert.equal(e.token, "[redacted]"); assert.equal(e.access_token, "[redacted]"); assert.equal(e.DATABASE_PASSWORD, "[redacted]");
  assert.equal(e.headers.Authorization, "[redacted]"); assert.equal(e.password, "[redacted]");
  assert.equal(e.id, "id-1"); assert.equal(e.threadId, "thread-1");
});

test("redact: a complete PEM private key is removed whole", () => {
  const pem = "-----BEGIN " + "PRIVATE KEY-----\n" + "MIIE" + "A".repeat(40) + "\n" + "-----END " + "PRIVATE KEY-----";
  assert.equal(r.clean("before " + pem + " after"), "before [redacted] after");
});

test("matchOption: displayed labels are handles; pick numbers are positional; collisions are refused", () => {
  const home = os.homedir(), q = { options: [{ label: `${home}/project`, value: "wire-1" }, { label: "Other", value: "wire-2" }] };
  assert.equal(t3.matchOption(q, "~/project"), "wire-1");
  assert.equal(t3.matchOption(q, r.clean(q.options[0].label)), "wire-1");
  assert.equal(t3.matchOption(q, "Other"), "wire-2");
  assert.equal(t3.matchOption(q, "#1"), "wire-1"); assert.equal(t3.matchOption(q, "#2"), "wire-2");
  assert.equal(t3.matchOption(q, "missing"), null);
  const numeric = { options: [{ label: "2", value: "first" }, { label: "Other", value: "second" }] };
  assert.equal(t3.matchOption(numeric, "2"), "second", "a bare number is the positional pick, not a label");
  assert.equal(t3.matchOption(numeric, "label:2"), "first", "label: keeps a literal numeric label reachable");
  const collision = { allowCustomAnswer: true, options: [{ label: "sk-proj-" + "A".repeat(24), value: "a" }, { label: "[redacted]", value: "b" }] };
  assert.notEqual(t3.matchOption(collision, "[redacted]"), null, "an ambiguity is not the same as no match");
  assert.throws(() => t3.buildAnswer(collision, "[redacted]", true), /AMBIGUOUS_OPTION/, "the custom-text fallback must not swallow an ambiguity");
});

test("t3ctl read, pending, queue, status and raw redact a fake thread and keep its ids", async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-redact-"));
  for (const f of ["t3ctl", "thread-match.js", "redact.js", "private-file.js"]) fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const thread = { id: "thread-secret-1", title: SECRET_TEXT, projectId: "project-1", status: "idle", updatedAt: "2026-01-01T00:00:00Z" };
  const projection = {
    thread,
    runs: [{ id: "run-secret-1", status: "queued", userMessageId: "message-secret-1", queuePosition: 1 }],
    messages: [{ id: "message-secret-1", text: SECRET_TEXT }],
    turnItems: [{ type: "assistant_message", role: "assistant", text: SECRET_TEXT },
      { type: "user_input_request", requestId: "request-secret-1", questions: [{ id: "question-secret-1", header: "Key", question: SECRET_TEXT, options: [{ label: SECRET_TEXT, description: SECRET_TEXT }] }] }],
    runtimeRequests: [{ id: "request-secret-1", kind: "user_input", status: "pending", createdAt: "2026-01-01T00:00:00Z", responseCapability: { type: "live" } }],
  };
  let failShell = false;
  const srv = http.createServer((req, res) => {
    if (failShell) { res.statusCode = 500; return res.end(`upstream failed: ${SECRET_TEXT}`); }
    const u = decodeURIComponent(req.url);
    if (u === "/api/orchestration/shell") return res.end(JSON.stringify({ projects: [{ id: "project-1", title: "Project", workspaceRoot: tmp }], threads: [thread] }));
    if (u === "/api/orchestration/threads/" + thread.id) return res.end(JSON.stringify({ projection }));
    res.statusCode = 404; res.end("{}");
  });
  await new Promise((done) => srv.listen(0, "127.0.0.1", done));
  fs.mkdirSync(path.join(tmp, "t3"));
  fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: "127.0.0.1", port: srv.address().port }));
  const run = (...args) => new Promise((done) => execFile(process.execPath, [path.join(tmp, "t3ctl"), ...args],
    { env: { ...process.env, T3_HOME: path.join(tmp, "t3") } }, (err, out, errOut) => done({ code: err ? err.code : 0, out: out + errOut })));
  const cleanOf = (out) => !out.includes(SK) && !out.includes(AWS) && !out.includes(JWT) && /\[redacted\]/.test(out);
  try {
    let out = await run("read", "--thread", thread.id, "--last", "1");
    assert.equal(out.code, 0, out.out); assert.ok(cleanOf(out.out), out.out); assert.match(out.out, /thread-secret-1/);
    out = await run("pending", "--thread", thread.id);
    assert.equal(out.code, 0, out.out); assert.ok(cleanOf(out.out), out.out); assert.match(out.out, /request-secret-1/); assert.match(out.out, /question-secret-1/);
    out = await run("pending", "--thread", thread.id, "--json");
    assert.equal(out.code, 0, out.out); assert.ok(cleanOf(out.out), out.out); assert.match(out.out, /"pick":"#1"/); assert.match(out.out, /request-secret-1/);
    out = await run("queue", "--thread", thread.id);
    assert.equal(out.code, 0, out.out); assert.ok(cleanOf(out.out), out.out); assert.match(out.out, /run-secret-1/);
    out = await run("status", "--thread", thread.id, "--json");
    assert.equal(out.code, 0, out.out); assert.ok(cleanOf(out.out), out.out); assert.equal(JSON.parse(out.out.slice(out.out.indexOf("{"))).id, "thread-secret-1");
    out = await run("raw", "--thread", thread.id, "--chars", "20000");
    assert.equal(out.code, 0, out.out); assert.ok(cleanOf(out.out), out.out); assert.match(out.out, /thread-secret-1/); assert.match(out.out, /request-secret-1/);
    failShell = true;
    out = await run("projects");
    assert.equal(out.code, 1, out.out); assert.ok(cleanOf(out.out), out.out); assert.match(out.out, /HTTP 500/);
  } finally { srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});
