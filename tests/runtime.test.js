const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), os = require("os"), path = require("path"), http = require("http"), { execFile, spawn } = require("child_process");
const tm = require(path.join(__dirname, "..", "tools", "thread-match.js"));
const t3ctl = require(path.join(__dirname, "..", "tools", "t3ctl"));
const t3listen = require(path.join(__dirname, "..", "tools", "t3listen"));

const REMOTE_TEST_IP = "198.51.100.10";
const lanAddress = () => Object.values(os.networkInterfaces()).flat()
  .find((x) => x && (x.family === "IPv4" || x.family === 4) && !x.internal && tm.validateRuntime({ host: x.address, port: 1 }).ok)?.address;

function tempTools() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3runtime-"));
  for (const f of ["t3ctl", "t3listen", "export.js", "survey.js", "thread-match.js"]) {
    fs.copyFileSync(path.join(__dirname, "..", "tools", f), path.join(tmp, f));
  }
  fs.writeFileSync(path.join(tmp, "token"), "test-fixture");
  fs.writeFileSync(path.join(tmp, "listen.json"), JSON.stringify({ url: "http://127.0.0.1:9/hook", headers: {}, machine: "m" }));
  fs.mkdirSync(path.join(tmp, "t3"));
  return tmp;
}

const run = (tmp, tool, args, env = {}) => new Promise((done) => execFile(process.execPath, [path.join(tmp, tool), ...args],
  { env: { ...process.env, T3_ALLOW_REMOTE: "0", T3_HOME: path.join(tmp, "t3"), ...env } }, (err, out, errOut) => done({ code: err ? err.code : 0, out: out + errOut })));

test("validateRuntime accepts canonical loopback, bracketed IPv6 wildcards, null pid, and local interface IPs", () => {
  const ifaces = { en0: [{ address: "192.168.1.44", family: "IPv4", internal: false }, { address: "fe80::1%en0", family: "IPv6", internal: false }] };
  assert.equal(tm.validateRuntime({ host: "LOCALHOST", port: 1 }, { interfaces: ifaces }).base, "http://localhost:1");
  assert.equal(tm.validateRuntime({ host: "0:0:0:0:0:0:0:1", port: 1 }, { interfaces: ifaces }).base, "http://[::1]:1");
  assert.equal(tm.validateRuntime({ host: "[::1]", port: 1 }, { interfaces: ifaces }).base, "http://[::1]:1");
  assert.equal(tm.validateRuntime({ host: "[::]", port: 1 }, { interfaces: ifaces }).base, "http://127.0.0.1:1");
  assert.equal(tm.validateRuntime({ host: "0:0:0:0:0:0:0:0", port: 1 }, { interfaces: ifaces }).base, "http://127.0.0.1:1");
  assert.equal(tm.validateRuntime({ host: "127.0.0.1", port: 1, pid: null }, { interfaces: ifaces }).base, "http://127.0.0.1:1");
  assert.equal(tm.validateRuntime({ host: "192.168.1.44", port: 43521 }, { interfaces: ifaces }).base, "http://192.168.1.44:43521");
  assert.equal(tm.validateRuntime({ host: "fe80::1", port: 43521 }, { interfaces: ifaces }).base, "http://[fe80::1]:43521");
  assert.equal(tm.validateRuntime({ host: REMOTE_TEST_IP, port: 43521 }, { interfaces: ifaces }).code, "T3_REMOTE_HOST");
  const pubIfaces = { eth0: [{ address: REMOTE_TEST_IP, family: "IPv4", internal: false }, { address: "2600::1", family: "IPv6", internal: false }] };
  assert.equal(tm.validateRuntime({ host: REMOTE_TEST_IP, port: 43521 }, { interfaces: pubIfaces }).code, "T3_REMOTE_HOST");
  assert.equal(tm.validateRuntime({ host: "2600::1", port: 43521 }, { interfaces: pubIfaces }).code, "T3_REMOTE_HOST");
  assert.equal(tm.validateRuntime({ host: REMOTE_TEST_IP, port: 43521 }, { interfaces: pubIfaces, allowRemote: true }).base, `http://${REMOTE_TEST_IP}:43521`);
  assert.equal(tm.validateRuntime({ host: "fd::1", port: 43521 }, { interfaces: { eth0: [{ address: "fd::1", family: "IPv6" }] } }).code, "T3_REMOTE_HOST");
  const ulaIfaces = { eth0: [{ address: "fd00::5", family: "IPv6", internal: false }, { address: "172.16.0.9", family: "IPv4", internal: false }] };
  assert.equal(tm.validateRuntime({ host: "fd00::5", port: 43521 }, { interfaces: ulaIfaces }).base, "http://[fd00::5]:43521");
  assert.equal(tm.validateRuntime({ host: "172.16.0.9", port: 43521 }, { interfaces: ulaIfaces }).base, "http://172.16.0.9:43521");
  assert.equal(tm.validateRuntime({ host: REMOTE_TEST_IP, port: 43521 }, { interfaces: ifaces, allowRemote: true }).base, `http://${REMOTE_TEST_IP}:43521`);
  assert.equal(t3ctl.runtimeBase({ host: "LOCALHOST", port: 1 }), "http://localhost:1");
  assert.equal(t3listen.canonicalHost("0:0:0:0:0:0:0:1"), "::1");
});

test("validateRuntime rejects non-object JSON, malformed ports, pids, brackets, and colon hosts", () => {
  for (const rt of [null, [], "127.0.0.1", { host: "127.0.0.1", port: 0 }, { host: "127.0.0.1", port: 70000 },
    { host: "127.0.0.1", port: 43521, pid: -1 }, { host: "127.0.0.1; touch nope", port: 43521 },
    { host: "127.0.0.1:8080", port: 43521 }, { host: ":::", port: 43521 }, { host: "a:b", port: 43521 },
    { host: "[::1", port: 43521 }, { host: "::1]", port: 43521 }, { host: "[127.0.0.1]", port: 43521 }]) {
    const r = tm.validateRuntime(rt, { allowRemote: true });
    assert.equal(r.ok, false, JSON.stringify(rt));
    assert.equal(r.code, "BAD_RUNTIME", JSON.stringify(rt));
  }
});

test("t3ctl, t3listen, export.js and survey.js all refuse a remote runtime host and malformed JSON", async () => {
  const tmp = tempTools();
  try {
    fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: REMOTE_TEST_IP, port: 43521, pid: process.pid }));
    for (const [tool, args] of [
      ["t3ctl", ["projects"]],
      ["t3listen", ["preview-finish", "--dry-run", "--thread", "thread-1"]],
      ["export.js", ["--project", "all"]],
      ["survey.js", []],
    ]) {
      const r = await run(tmp, tool, args);
      assert.equal(r.code, 1, `${tool}: ${r.out}`);
      assert.match(r.out, /T3_REMOTE_HOST/, `${tool}: ${r.out}`);
    }
    fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), "null");
    for (const [tool, args] of [["t3ctl", ["projects"]], ["export.js", ["--project", "all"]], ["survey.js", []]]) {
      const r = await run(tmp, tool, args);
      assert.equal(r.code, 1, `${tool}: ${r.out}`);
      assert.match(r.out, /BAD_RUNTIME/, `${tool}: ${r.out}`);
    }
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("this machine's own LAN IP is treated as local without T3_ALLOW_REMOTE", async (t) => {
  const lan = lanAddress(); if (!lan) return t.skip("no non-loopback IPv4 address");
  const tmp = tempTools();
  const srv = http.createServer((req, res) => res.end(JSON.stringify({ projects: [], threads: [] })));
  await new Promise((done) => srv.listen(0, "0.0.0.0", done));
  fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: lan, port: srv.address().port, pid: process.pid }));
  try {
    const r = await run(tmp, "t3ctl", ["projects"]);
    assert.equal(r.code, 0, r.out);
    assert.doesNotMatch(r.out, /T3_REMOTE_HOST/);
  } finally { srv.closeAllConnections?.(); srv.close(); fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("t3listen run logs T3_REMOTE_HOST to listen.log and waits instead of crash-looping", async () => {
  const tmp = tempTools();
  fs.writeFileSync(path.join(tmp, "t3", "server-runtime.json"), JSON.stringify({ host: REMOTE_TEST_IP, port: 43521, pid: process.pid }));
  const child = spawn(process.execPath, [path.join(tmp, "t3listen"), "run", "--log"], {
    env: { ...process.env, T3_ALLOW_REMOTE: "0", T3_HOME: path.join(tmp, "t3") },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let exited = false;
  child.on("exit", () => { exited = true; });
  try {
    const logPath = path.join(tmp, "listen.log");
    const deadline = Date.now() + 5000;
    let text = "";
    while (Date.now() < deadline) {
      try { text = fs.readFileSync(logPath, "utf8"); } catch {}
      if (/T3_REMOTE_HOST/.test(text)) break;
      await new Promise((r) => setTimeout(r, 50));
    }
    assert.match(text, /T3_REMOTE_HOST/, "the remote-host refusal is written to listen.log");
    await new Promise((r) => setTimeout(r, 250));
    assert.equal(exited, false, "the listener stays up waiting for T3 instead of exiting in a restart loop");
  } finally {
    child.kill();
    await new Promise((r) => child.once("exit", r));
    fs.rmSync(tmp, { recursive: true, force: true });
  }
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
  assert.deepEqual(t3listen.installArgs("/tools/t3listen", ["--allow-remote"], {}), ["/tools/t3listen", "run", "--log", "--allow-remote"]);
  assert.deepEqual(t3listen.installArgs("/tools/t3listen", [], { T3_ALLOW_REMOTE: "yes" }), ["/tools/t3listen", "run", "--log"]);
});
