// The runtime file is untrusted; the bearer token must not be sent to a non-loopback host without an explicit opt-in.
require("./node-version");
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), os = require("os"), path = require("path"), http = require("http"), { execFile } = require("child_process");
const t3ctl = require(path.join(__dirname, "..", "tools", "t3ctl"));
const t3listen = require(path.join(__dirname, "..", "tools", "t3listen"));

const lanAddress = () => Object.values(os.networkInterfaces()).flat()
  .find((x) => x && (x.family === "IPv4" || x.family === 4) && !x.internal)?.address;

async function tempTools() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3runtime-"));
  for (const f of ["t3ctl", "t3listen", "export.js", "survey.js", "thread-match.js", "private-file.js", "redact.js"]) fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  fs.mkdirSync(path.join(tmp, "t3"));
  return tmp;
}
const run = (tmp, tool, args, env = {}) => new Promise((done) => execFile(process.execPath, [path.join(tmp, tool), ...args],
  { env: { ...process.env, T3_ALLOW_REMOTE: "0", T3_HOME: path.join(tmp, "t3"), ...env } }, (err, out, errOut) => done({ code: err ? err.code : 0, out: out + errOut })));

test("t3ctl refuses a non-loopback runtime host before opening a socket", async (t) => {
  const lan = lanAddress(); if (!lan) return t.skip("no non-loopback IPv4 address");
  const tmp = await tempTools();
  let hits = 0;
  const srv = http.createServer((req, res) => { hits++; res.end(JSON.stringify({ projects: [], threads: [] })); });
  srv.on("connection", () => { hits++; });
  await new Promise((done) => srv.listen(0, "0.0.0.0", done));
  fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: lan, port: srv.address().port, pid: process.pid }));
  try {
    const denied = await run(tmp, "t3ctl", ["projects"]);
    assert.equal(denied.code, 1, denied.out); assert.match(denied.out, /T3_REMOTE_HOST/); assert.equal(hits, 0, "no socket was opened");
    const allowed = await run(tmp, "t3ctl", ["projects"], { T3_ALLOW_REMOTE: "1" });
    assert.doesNotMatch(allowed.out, /T3_REMOTE_HOST/, "the explicit opt-in passes validation");
  } finally { srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("t3ctl rejects a malformed runtime host or port with BAD_RUNTIME", async () => {
  const tmp = await tempTools();
  try {
    for (const rt of [{ host: "127.0.0.1", port: 0 }, { host: "127.0.0.1; touch nope", port: 43521 }, { host: "127.0.0.1", port: 43521, pid: -1 }]) {
      fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify(rt));
      const r = await run(tmp, "t3ctl", ["projects"]);
      assert.equal(r.code, 1, r.out); assert.match(r.out, /BAD_RUNTIME/);
    }
    assert.equal(fs.existsSync(path.join(tmp, "nope")), false);
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("canonical loopback spellings are accepted, not treated as remote", () => {
  assert.equal(t3ctl.runtimeBase({ host: "LOCALHOST", port: 1 }), "http://localhost:1");
  assert.equal(t3ctl.runtimeBase({ host: "0:0:0:0:0:0:0:1", port: 1 }), "http://[::1]:1");
  assert.equal(t3listen.canonicalHost("LOCALHOST"), "localhost");
  assert.equal(t3listen.canonicalHost("0:0:0:0:0:0:0:1"), "::1");
});

test("autostart keeps an explicit T3_ALLOW_REMOTE opt-in, and only the value 1", () => {
  const old = process.env.T3_ALLOW_REMOTE;
  try {
    process.env.T3_ALLOW_REMOTE = "1";
    assert.equal(t3listen.autostartEnv().T3_ALLOW_REMOTE, "1");
    process.env.T3_ALLOW_REMOTE = "0";
    assert.equal(t3listen.autostartEnv().T3_ALLOW_REMOTE, undefined);
  } finally { if (old === undefined) delete process.env.T3_ALLOW_REMOTE; else process.env.T3_ALLOW_REMOTE = old; }
  assert.deepEqual(t3listen.installArgs("/tools/t3listen", [], { T3_ALLOW_REMOTE: "1" }), ["/tools/t3listen", "run", "--log", "--allow-remote"]);
  assert.deepEqual(t3listen.installArgs("/tools/t3listen", ["--approvals"], {}), ["/tools/t3listen", "run", "--log", "--approvals"]);
  assert.deepEqual(t3listen.installArgs("/tools/t3listen", [], { T3_ALLOW_REMOTE: "yes" }), ["/tools/t3listen", "run", "--log"]);
});

test("t3listen refuses a non-loopback runtime host before opening a socket", async (t) => {
  const lan = lanAddress(); if (!lan) return t.skip("no non-loopback IPv4 address");
  const tmp = await tempTools();
  let hits = 0;
  const srv = http.createServer((req, res) => { hits++; res.end("{}"); });
  srv.on("connection", () => { hits++; });
  await new Promise((done) => srv.listen(0, "0.0.0.0", done));
  fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: lan, port: srv.address().port, pid: process.pid }));
  try {
    const r = await run(tmp, "t3listen", ["preview-finish", "--dry-run", "--thread", "thread-1"]);
    assert.equal(r.code, 1, r.out); assert.match(r.out, /T3_REMOTE_HOST/); assert.equal(hits, 0, "no socket was opened");
    const saved = await run(tmp, "t3listen", ["preview-finish", "--dry-run", "--thread", "thread-1", "--allow-remote"]);
    assert.doesNotMatch(saved.out, /T3_REMOTE_HOST/, "the flag saved in the login command passes validation without the environment");
  } finally { srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("export.js and survey.js refuse non-loopback runtime hosts with zero connections and reject malformed runtimes", async (t) => {
  const lan = lanAddress(); if (!lan) return t.skip("no non-loopback IPv4 address");
  const tmp = await tempTools();
  let hits = 0;
  const srv = http.createServer((req, res) => { hits++; res.end(JSON.stringify({ projects: [], threads: [] })); });
  srv.on("connection", () => { hits++; });
  await new Promise((done) => srv.listen(0, "0.0.0.0", done));
  try {
    fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: lan, port: srv.address().port, pid: process.pid }));
    for (const tool of ["export.js", "survey.js"]) {
      const denied = await run(tmp, tool, []);
      assert.equal(denied.code, 1, denied.out);
      assert.match(denied.out, /T3_REMOTE_HOST/, tool);
      assert.equal(hits, 0, `${tool} opened a socket to a non-loopback host`);
    }
    for (const tool of ["export.js", "survey.js"]) {
      const allowed = await run(tmp, tool, [], { T3_ALLOW_REMOTE: "1" });
      assert.doesNotMatch(allowed.out, /T3_REMOTE_HOST/, `${tool} with T3_ALLOW_REMOTE=1 passes validation`);
    }
    for (const rt of [{ host: "127.0.0.1", port: 0 }, { host: "127.0.0.1; bad", port: 43521 }, { host: "127.0.0.1", port: 43521, pid: -1 }]) {
      fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify(rt));
      for (const tool of ["export.js", "survey.js"]) {
        const r = await run(tmp, tool, []);
        assert.equal(r.code, 1, `${tool} ${JSON.stringify(rt)}`);
        assert.match(r.out, /BAD_RUNTIME/, `${tool} ${JSON.stringify(rt)}`);
      }
    }
  } finally { srv.closeAllConnections(); srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});
