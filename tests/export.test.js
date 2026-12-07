// export.js against a stub T3 server: --key=value parsing, exact matches first, AMBIGUOUS, NOT_FOUND, USAGE
require("./node-version");
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), os = require("os"), path = require("path"), http = require("http"), { execFile } = require("child_process");

test("export.js: --project=Foo exports only Foo; two exact matches are AMBIGUOUS; bad options are USAGE", async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3export-"));
  for (const f of ["export.js", "survey.js", "redact.js", "private-file.js"]) fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const now = new Date().toISOString();
  const projects = [["p-foo", "Foo", "/w/foo"], ["p-foobar", "FooBar", "/w/foobar"], ["p-d1", "Dup", "/w/d1"], ["p-d2", "dup", "/w/d2"], ["p-s", "key " + "sk-" + "ant-abcdefghijklmnopqrstuvwxyz0123", "/w/s"]]
    .map(([id, title, workspaceRoot]) => ({ id, title, workspaceRoot: path.resolve(workspaceRoot) }));
  const threads = projects.map((p) => ({ id: "t-" + p.id, projectId: p.id, title: "work on " + p.title, updatedAt: now, createdAt: now, status: "idle" }));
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
    let r = await run("export.js", "--project=Foo"); assert.equal(r.code, 0, r.err); assert.deepEqual(titles(r), ["Foo"]);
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
    r = await run("survey.js"); assert.equal(r.code, 0, r.err); assert.match(r.out, /^threads 7 user-made 6 /, "survey counts the recorded MCP thread, not the unrecorded one"); assert.ok(!r.out.includes("sk-ant-"), "survey redacts titles and project names"); assert.match(r.out, /\[redacted\]/);
  } finally { srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("export.js and survey.js redact PEM blocks, URL userinfo, prefixed env secrets; export --out writes privately and respects fetch timeout", async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3export-sec-"));
  for (const f of ["export.js", "survey.js", "redact.js", "private-file.js"]) fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  const now = new Date().toISOString();
  const pem = "-----BEGIN " + "PRIVATE KEY-----\nMIIE" + "B".repeat(40) + "\n-----END " + "PRIVATE KEY-----";
  const secretMsg = `db postgres://alice:s3cretpass@db/app DATABASE_PASSWORD=hunter2secret MY_API_KEY=abcdefghijklmnop\n${pem}`;
  const projects = [{ id: "p1", title: "Demo DATABASE_PASSWORD=hunter2secret", workspaceRoot: path.resolve("/w/demo") }];
  const threads = [{ id: "t1", projectId: "p1", title: "URL postgres://alice:s3cretpass@db/app MY_API_KEY=abcdefghijklmnop", updatedAt: now, createdAt: now, status: "idle" }];
  let hang = false;
  const srv = http.createServer((req, res) => {
    if (hang) return;
    if (req.url === "/api/orchestration/shell") return res.end(JSON.stringify({ projects, threads }));
    if (req.url.startsWith("/api/orchestration/threads/")) return res.end(JSON.stringify({ projection: { turnItems: [{ type: "assistant_message", text: secretMsg, createdAt: now }], runs: [], checkpoints: [] } }));
    res.statusCode = 404; res.end("{}");
  });
  await new Promise((r) => srv.listen(0, "127.0.0.1", r));
  fs.mkdirSync(path.join(tmp, "t3")); fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: "127.0.0.1", port: srv.address().port }));
  const run = (script, args = [], env = {}) => new Promise((r) => execFile(process.execPath, [path.join(tmp, script), ...args],
    { env: { ...process.env, T3_HOME: path.join(tmp, "t3"), ...env } }, (err, out, errOut) => r({ code: err ? err.code : 0, out, err: errOut })));
  try {
    const outFile = path.join(tmp, "exported", "report.json");
    let r = await run("export.js", ["--project=all", "--out", outFile]);
    assert.equal(r.code, 0, r.err);
    const body = fs.readFileSync(outFile, "utf8");
    for (const bad of ["s3cretpass", "hunter2secret", "abcdefghijklmnop", "MIIEBBBB"]) assert.ok(!body.includes(bad), `${bad} leaked in export: ${body}`);
    assert.match(body, /\[redacted\]/);
    if (process.platform !== "win32") assert.equal(fs.statSync(outFile).mode & 0o077, 0, "export --out must be 0600 on POSIX");

    r = await run("survey.js");
    assert.equal(r.code, 0, r.err);
    for (const bad of ["s3cretpass", "hunter2secret", "abcdefghijklmnop"]) assert.ok(!r.out.includes(bad), `${bad} leaked in survey: ${r.out}`);
    assert.match(r.out, /\[redacted\]/);

    hang = true;
    r = await run("export.js", ["--project=all"], { T3_FETCH_TIMEOUT_MS: "250" });
    assert.equal(r.code, 1); assert.match(r.err, /T3_NOT_REACHABLE.*TimeoutError/);
    r = await run("survey.js", [], { T3_FETCH_TIMEOUT_MS: "250" });
    assert.equal(r.code, 1); assert.match(r.err, /T3_NOT_REACHABLE.*TimeoutError/);
  } finally { srv.closeAllConnections(); srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});
