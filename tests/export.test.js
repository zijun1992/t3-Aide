// export.js against a stub T3 server: --key=value parsing, exact matches first, AMBIGUOUS, NOT_FOUND, USAGE
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), os = require("os"), path = require("path"), http = require("http"), { execFile } = require("child_process");

test("export.js: --project=Foo exports only Foo; two exact matches are AMBIGUOUS; bad options are USAGE", async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3export-"));
  for (const f of ["export.js", "survey.js", "thread-match.js"]) fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const now = new Date().toISOString();
  const projects = [["p-foo", "Foo", "/w/foo"], ["p-foobar", "FooBar", "/w/foobar"], ["p-d1", "Dup", "/w/d1"], ["p-d2", "dup", "/w/d2"], ["p-s", "accessToken=surveyDummyValue key " + "sk-" + "ant-abcdefghijklmnopqrstuvwxyz0123", "/w/s"]]
    .map(([id, title, workspaceRoot]) => ({ id, title, workspaceRoot: path.resolve(workspaceRoot) }));
  const threads = projects.map((p) => ({ id: "t-" + p.id, projectId: p.id, title: "work on " + p.title, updatedAt: now, createdAt: now, status: "idle" }));
  threads[0].pendingRuntimeRequest = { id: "req-survey-1" };
  for (const id of ["mcp-recorded", "mcp-unrecorded"]) threads.push({ id, projectId: "p-foo", title: id, updatedAt: now, createdAt: now, status: "idle", creationSource: "mcp" });
  fs.writeFileSync(path.join(tmp, "started-here.json"), JSON.stringify({ "mcp-recorded": now }));
  const srv = http.createServer((req, res) => {
    if (req.url === "/api/orchestration/shell") return res.end(JSON.stringify({ projects, threads }));
    if (req.url.startsWith("/api/orchestration/threads/")) return res.end(JSON.stringify({ projection: { turnItems: [], runs: [], checkpoints: [] } }));
    res.statusCode = 404; res.end("{}");
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  fs.mkdirSync(path.join(tmp, "t3")); fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: "127.0.0.1", port: srv.address().port }));
  const run = (script, ...args) => new Promise((r) => execFile(process.execPath, [path.join(tmp, script), ...args], { env: { ...process.env, T3_HOME: path.join(tmp, "t3") } },
    (err, out, errOut) => r({ code: err ? err.code : 0, out, err: errOut })));
  const titles = (r) => JSON.parse(r.out).projects.map((p) => p.title);
  try {
    let r = await run("export.js", "--project", "Foo", "Bar"); assert.equal(r.code, 1, r.out); assert.match(r.err, /^USAGE: unexpected text/, "a project name that lost its quotes exports nothing"); assert.equal(r.out, "");
    r = await run("export.js", "--project=Foo"); assert.equal(r.code, 0, r.err); assert.deepEqual(titles(r), ["Foo"]);
    const spawned = Object.fromEntries(JSON.parse(r.out).threads.map((t) => [t.title, t.spawned]));
    assert.deepEqual(spawned, { "work on Foo": false, "mcp-recorded": false, "mcp-unrecorded": true }, "a thread T3 Tots started through MCP and recorded counts as the user's");
    r = await run("export.js", "--project", "foo", "--days=3"); assert.deepEqual(titles(r), ["Foo"]); assert.equal(JSON.parse(r.out).days, 3);
    r = await run("export.js", "--project=" + path.resolve("/w/foobar") + path.sep); assert.deepEqual(titles(r), ["FooBar"]);
    r = await run("export.js", "--project=p-d2"); assert.deepEqual(titles(r), ["dup"]);
    r = await run("export.js", "--project=P-D2"); assert.equal(r.code, 1); assert.match(r.err, /NOT_FOUND/); // ids match exactly
    r = await run("export.js", "--project=Dup"); assert.equal(r.code, 1); assert.match(r.err, /AMBIGUOUS/); assert.match(r.err, /p-d1/); assert.match(r.err, /p-d2/);
    r = await run("export.js", "--project=fo"); assert.equal(r.code, 0); assert.deepEqual(titles(r), ["Foo", "FooBar"]); assert.match(r.err, /note: 2 projects contain/);
    r = await run("export.js", "--project=zzz"); assert.equal(r.code, 1); assert.match(r.err, /NOT_FOUND/);
    r = await run("export.js"); assert.equal(r.code, 0); assert.equal(titles(r).length, 5); assert.ok(!r.out.includes("sk-ant-"), "secrets in titles are redacted");
    for (const bad of [["--project="], ["--project"], ["--projet=Foo"], ["--days"], ["--days=0"], ["--out"]]) {
      r = await run("export.js", ...bad); assert.equal(r.code, 1, bad.join(" ")); assert.match(r.err, /USAGE/, bad.join(" "));
    }
    r = await run("survey.js"); assert.equal(r.code, 0, r.err); assert.doesNotMatch(r.out, /surveyDummyValue/); assert.match(r.out, /^threads 7 user-made 6 /, "survey counts the recorded MCP thread, not the unrecorded one"); assert.ok(!r.out.includes("sk-ant-"), "survey redacts titles and project names"); assert.match(r.out, /\[redacted\]/);
    assert.match(r.out, /waiting \(pending request \/ actionable plan \/ error\)\n- Foo \| work on Foo \| request /, "survey's waiting section lists the pending thread with its redacted title");
  } finally { srv.closeAllConnections?.(); srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("export.js: a 404 on one deleted thread records its error without aborting the rest", async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3export-404-"));
  for (const f of ["export.js", "thread-match.js"]) fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const now = new Date().toISOString();
  const projects = [{ id: "p1", title: "Demo", workspaceRoot: path.resolve("/w/demo") }];
  const threads = [
    { id: "t-ok", projectId: "p1", title: "Alive", updatedAt: now, createdAt: now, status: "idle" },
    { id: "t-gone", projectId: "p1", title: "Deleted", updatedAt: now, createdAt: now, status: "idle" },
  ];
  const srv = http.createServer((req, res) => {
    if (req.url === "/api/orchestration/shell") return res.end(JSON.stringify({ projects, threads }));
    if (req.url === "/api/orchestration/threads/t-ok") return res.end(JSON.stringify({ projection: { turnItems: [{ type: "assistant_message", text: "here is the key -----BEGIN OPENSSH PRIVATE " + "KEY-----\nBODYSECRETLINE\n-----END OPENSSH PRIVATE KEY----- and myApiKey = \"supersecretvalue123\"", createdAt: now },
      { type: "file_change", fileName: "a.js" }, { type: "file_change", fileName: "a.js" }],
      runs: [], checkpoints: [{ files: ["a.js", { path: "b.js" }] }] } }));
    res.statusCode = 404; res.end("{}");
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  fs.mkdirSync(path.join(tmp, "t3")); fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: "127.0.0.1", port: srv.address().port }));
  try {
    const r = await new Promise((done) => execFile(process.execPath, [path.join(tmp, "export.js"), "--project=Demo"], { env: { ...process.env, T3_HOME: path.join(tmp, "t3") } },
      (err, out, errOut) => done({ code: err ? err.code : 0, out, err: errOut })));
    assert.equal(r.code, 0, r.err);
    const data = JSON.parse(r.out);
    assert.equal(data.threads.length, 2);
    assert.equal(data.threads[0].title, "Alive");
    assert.deepEqual(data.threads[0].files, [{ file: "a.js", edits: 2 }, { file: "b.js", edits: 1 }]);
    assert.equal(data.threads[0].error, undefined);
    assert.equal(data.threads[1].title, "Deleted");
    assert.match(data.threads[1].error, /404/);
    assert.ok(!r.out.includes("BODYSECRETLINE") && !r.out.includes("supersecretvalue123"), "PEM bodies and camelCase credential values are redacted in exports");
  } finally { srv.closeAllConnections?.(); srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});
