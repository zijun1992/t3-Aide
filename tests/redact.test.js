// Unit and fake-server tests for t3ctl's redaction. Run: node --test tests/*.test.js
require("./node-version");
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

test("t3ctl subtasks, prs errors, tasks --run and watch pending questions are all redacted", async () => {
  const crypto = require("crypto");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3ctl-redact-extra-"));
  for (const f of ["t3ctl", "thread-match.js", "redact.js", "private-file.js"]) fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const pem = "-----BEGIN " + "PRIVATE KEY-----\nMIIE" + "C".repeat(40) + "\n-----END " + "PRIVATE KEY-----";
  const secretA = `DATABASE_PASSWORD=hunter2secret postgres://alice:s3cretpass@db/app ${SK}`;
  const thread = { id: "thread-sub-1", title: `Work ${secretA}`, projectId: "project-1", status: "idle", updatedAt: "2026-01-01T00:00:00Z" };
  const projection = {
    thread,
    runs: [],
    subagents: [{ id: "sub-1", runId: "run-1", status: "running", origin: "mcp", driver: "codex", title: `Sub ${secretA}`, prompt: `Prompt ${pem}` }],
    turnItems: [{ type: "user_input_request", requestId: "req-watch-1", questions: [{ id: "q1", header: "DB", question: `Enter ${secretA}\n${pem}`, options: [{ label: "Ok" }] }] }],
    runtimeRequests: [{ id: "req-watch-1", kind: "user_input", status: "pending", createdAt: "2026-01-01T00:00:00Z", responseCapability: { type: "live" } }],
  };
  // Unit check watchSnap redacts title and pending question
  const snap = t3.watchSnap(thread, projection, Date.now());
  for (const bad of ["hunter2secret", "s3cretpass", SK, "MIIECCCC"]) {
    assert.ok(!JSON.stringify(snap).includes(bad), `watchSnap leaked ${bad}: ${JSON.stringify(snap)}`);
  }
  assert.match(snap.pending[0].question, /\[redacted\]/);

  const srv = http.createServer((req, res) => {
    const u = decodeURIComponent(req.url);
    if (u === "/api/orchestration/shell") return res.end(JSON.stringify({ projects: [{ id: "project-1", title: `Proj MY_API_KEY=abcdefghijklmnop`, workspaceRoot: tmp }], threads: [thread] }));
    if (u === "/api/orchestration/threads/" + thread.id) return res.end(JSON.stringify({ projection }));
    res.statusCode = 404; res.end("{}");
  });
  srv.on("upgrade", (req, sock) => {
    const accept = crypto.createHash("sha1").update(req.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest("base64");
    sock.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
    sock.on("data", (d) => {
      if ((d[0] & 15) === 8) return sock.end();
      if ((d[0] & 15) !== 1) return;
      let len = d[1] & 127, off = 2; if (len === 126) { len = d.readUInt16BE(2); off = 4; }
      const mask = d.subarray(off, off + 4), m = JSON.parse(Buffer.from(d.subarray(off + 4, off + 4 + len)).map((b, i) => b ^ mask[i % 4]).toString("utf8"));
      let value = {};
      if (m.tag === "pullRequests.list") value = { entries: [], errors: [{ projectTitle: `Proj ${secretA}`, message: `Failed ${pem} MY_API_KEY=abcdefghijklmnop` }] };
      else if (m.tag === "scheduledTasks.runNow") value = { ok: true, token: "opaque-secret-token", detail: `Run ${secretA} ${pem}` };
      const out = Buffer.from(JSON.stringify({ _tag: "Exit", requestId: m.id, exit: { _tag: "Success", value } }));
      const hdr = out.length < 126 ? Buffer.from([0x81, out.length]) : Buffer.from([0x81, 126, out.length >> 8, out.length & 255]);
      sock.write(Buffer.concat([hdr, out]));
    });
  });
  await new Promise((done) => srv.listen(0, "127.0.0.1", done));
  fs.mkdirSync(path.join(tmp, "t3"));
  fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: "127.0.0.1", port: srv.address().port }));
  const run = (...args) => new Promise((done) => execFile(process.execPath, [path.join(tmp, "t3ctl"), ...args],
    { env: { ...process.env, T3_HOME: path.join(tmp, "t3") } }, (err, out, errOut) => done({ code: err ? err.code : 0, out: out + errOut })));
  const assertClean = (label, text) => {
    for (const bad of ["hunter2secret", "s3cretpass", SK, "MIIECCCC", "abcdefghijklmnop", "opaque-secret-token"]) {
      assert.ok(!text.includes(bad), `${label} leaked ${bad}: ${text}`);
    }
    assert.match(text, /\[redacted\]/, label);
  };
  try {
    let r = await run("subtasks", "--thread", thread.id);
    assert.equal(r.code, 0, r.out); assertClean("subtasks", r.out);
    r = await run("prs", "--project", "project-1");
    assert.equal(r.code, 0, r.out); assertClean("prs", r.out);
    r = await run("tasks", "--run", "task-1");
    assert.equal(r.code, 0, r.out); assertClean("tasks --run", r.out);
    const stateFile = path.join(tmp, "watch-state.json");
    r = await run("watch", "--thread", thread.id, "--state", stateFile);
    assert.equal(r.code, 0, r.out); assertClean("watch stdout", r.out);
    assertClean("watch state", fs.readFileSync(stateFile, "utf8"));
  } finally { srv.closeAllConnections(); srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});
