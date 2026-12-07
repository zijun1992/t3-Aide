// Generated state, logs, prompts and copied files must not be readable by another local user.
require("./node-version");
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), os = require("os"), path = require("path");
const { writePrivate, appendPrivate, copyPrivate, winPrincipal, cleanOrphanDirs } = require(path.join(__dirname, "..", "tools", "private-file"));

test("writePrivate, appendPrivate and copyPrivate keep generated files at 0600", { skip: process.platform === "win32" }, () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-"));
  const state = path.join(tmp, "state.json"), log = path.join(tmp, "listen.log"), copied = path.join(tmp, "copied.md");
  try {
    writePrivate(state, "one");
    assert.equal(fs.readFileSync(state, "utf8"), "one");
    assert.equal(fs.statSync(state).mode & 0o077, 0, "state is not group/world readable");
    assert.deepEqual(fs.readdirSync(tmp).filter((f) => f.includes(".part")), [], "no temp file is left");
    const staging = fs.readdirSync(tmp).filter((f) => f.startsWith(".t3tots-private-"));
    assert.equal(staging.length, 1); assert.equal(fs.statSync(path.join(tmp, staging[0])).mode & 0o077, 0, "the staging folder is private");
    writePrivate(state, "two");
    assert.equal(fs.readFileSync(state, "utf8"), "two");
    appendPrivate(log, "a line\n"); appendPrivate(log, "another\n");
    assert.equal(fs.readFileSync(log, "utf8"), "a line\nanother\n");
    assert.equal(fs.statSync(log).mode & 0o077, 0);
    fs.unlinkSync(log); appendPrivate(log, "after rotation\n");
    assert.equal(fs.readFileSync(log, "utf8"), "after rotation\n");
    assert.equal(fs.statSync(log).mode & 0o077, 0, "a recreated log is private too");
    writePrivate(copied, "source"); copyPrivate(state, copied);
    assert.equal(fs.readFileSync(copied, "utf8"), "two");
    assert.equal(fs.statSync(copied).mode & 0o077, 0);
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("winPrincipal prefers USERDOMAIN\\USERNAME and falls back to USERNAME", () => {
  assert.equal(winPrincipal({ USERDOMAIN: "CORP", USERNAME: "alice" }), "CORP\\alice");
  assert.equal(winPrincipal({ USERDOMAIN: "", USERNAME: "alice" }), "alice");
  assert.equal(winPrincipal({ USERNAME: "alice" }), "alice");
});

test("Windows locks the containing folder once with (OI)(CI)F and windowsHide, before replacements", { skip: process.platform !== "win32" }, () => {
  const cp = require("child_process"), real = cp.execFileSync, calls = [];
  cp.execFileSync = (file, args, opts) => { calls.push([file, args, opts]); return Buffer.from(""); };
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-")), state = path.join(tmp, "state.json");
  try {
    writePrivate(state, "x"); writePrivate(state, "y");
    assert.equal(calls[0][0], "icacls"); assert.ok(calls[0][1].includes("/reset"), "explicit other-user ACEs are dropped");
    assert.equal(calls[0][2]?.windowsHide, true, "icacls /reset hides console window");
    assert.ok(calls[1][1].includes("/inheritance:r"));
    const grantIdx = calls[1][1].indexOf("/grant:r");
    assert.ok(grantIdx >= 0);
    assert.equal(calls[1][1][grantIdx + 1], `${winPrincipal()}:(OI)(CI)F`);
    assert.equal(calls[1][2]?.windowsHide, true, "icacls /grant:r hides console window");
    assert.equal(calls.filter((c) => c[0] === "icacls").length, 2, "the private folder is locked once; new files inherit it");
  } finally { cp.execFileSync = real; fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("Windows real ACL test (unmocked icacls): private folder strips inheritance and written files grant only the current user", { skip: process.platform !== "win32" }, () => {
  const cp = require("child_process");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-real-acl-"));
  const state = path.join(tmp, "state.json"), src = path.join(tmp, "src.txt"), copied = path.join(tmp, "copied.txt");
  const parseAces = (target) => {
    const out = cp.execFileSync("icacls", [target], { encoding: "utf8", windowsHide: true });
    const lines = out.split(/\r?\n/);
    const aces = [];
    for (let i = 0; i < lines.length; i++) {
      let line = lines[i];
      if (i === 0 && line.toLowerCase().startsWith(target.toLowerCase())) line = line.slice(target.length);
      line = line.trim();
      if (!line) break;
      aces.push(line);
    }
    return aces;
  };
  try {
    writePrivate(state, "secret-one");
    assert.equal(fs.readFileSync(state, "utf8"), "secret-one");
    writePrivate(state, "secret-two");
    assert.equal(fs.readFileSync(state, "utf8"), "secret-two");
    fs.writeFileSync(src, "copy-source");
    copyPrivate(src, copied);
    assert.equal(fs.readFileSync(copied, "utf8"), "copy-source");

    const staging = path.join(tmp, `.t3tots-private-${process.pid}`);
    const userLower = String(process.env.USERNAME || "").toLowerCase();
    const dirAces = parseAces(staging);
    assert.equal(dirAces.length, 1, `expected only current user ACE on staging dir, got: ${JSON.stringify(dirAces)}`);
    assert.ok(dirAces[0].toLowerCase().includes(`${userLower}:`), dirAces[0]);
    assert.match(dirAces[0], /\(OI\)\(CI\)\(F\)/);
    assert.doesNotMatch(dirAces[0], /\(I\)/, "staging folder must not inherit parent ACLs");

    for (const f of [state, copied]) {
      const aces = parseAces(f);
      assert.equal(aces.length, 1, `expected only current user ACE on ${f}, got: ${JSON.stringify(aces)}`);
      assert.ok(aces[0].toLowerCase().includes(`${userLower}:`), aces[0]);
      assert.match(aces[0], /\(F\)/);
      assert.doesNotMatch(aces[0], /SYSTEM|Administrators|Everyone|BUILTIN\\Users|LogonSessionId/i);
    }
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("orphan .t3tots-private-<pid> folders for dead PIDs are cleaned up while live PIDs are kept", () => {
  const cp = require("child_process");
  const exited = cp.spawnSync(process.execPath, ["-e", ""], { windowsHide: true });
  const deadPid = exited.pid || 999999;
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-orphan-"));
  const dead = path.join(tmp, `.t3tots-private-${deadPid}`);
  const live = path.join(tmp, `.t3tots-private-${process.ppid}`);
  const mine = path.join(tmp, `.t3tots-private-${process.pid}`);
  const unrelated = path.join(tmp, ".t3tots-private-notes");
  try {
    for (const d of [dead, live, unrelated]) fs.mkdirSync(d);
    fs.writeFileSync(path.join(dead, "leftover.part"), "x");
    const removed = cleanOrphanDirs(tmp, (pid) => pid === deadPid);
    assert.equal(removed, 1);
    assert.equal(fs.existsSync(dead), false, "dead PID staging folder removed");
    assert.equal(fs.existsSync(live), true, "live PID staging folder kept");
    assert.equal(fs.existsSync(unrelated), true, "non-PID folder kept");

    // End-to-end: ensurePrivateDir cleans dead orphan directories on startup
    fs.mkdirSync(dead);
    writePrivate(path.join(tmp, "data.json"), "ok");
    assert.equal(fs.existsSync(dead), false, "writePrivate cleans orphan staging folder for a dead PID");
    assert.equal(fs.existsSync(live), true, "live PID staging folder stays untouched");
    assert.equal(fs.existsSync(mine), true, "current process staging folder stays");
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("Windows writes data only after the temporary ACL is restricted", { skip: process.platform !== "win32" }, () => {
  const cp = require("child_process"), realExec = cp.execFileSync, realWrite = fs.writeFileSync, calls = [];
  cp.execFileSync = (file, args) => { calls.push([file, args]); return Buffer.from(""); };
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-order-")), file = path.join(tmp, "state.json");
  let aclCallsAtWrite = -1;
  fs.writeFileSync = (target, data, ...rest) => {
    if (typeof target === "number") aclCallsAtWrite = calls.length;
    return realWrite(target, data, ...rest);
  };
  try {
    writePrivate(file, "secret");
    assert.equal(aclCallsAtWrite, 2, "the containing folder is reset and restricted before the file is created");
  } finally { cp.execFileSync = realExec; fs.writeFileSync = realWrite; fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("Windows icacls failure stops the write before data is published", { skip: process.platform !== "win32" }, () => {
  const cp = require("child_process"), real = cp.execFileSync;
  cp.execFileSync = () => { throw new Error("denied"); };
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-fail-")), file = path.join(tmp, "state.json"), src = path.join(tmp, "src"), dst = path.join(tmp, "dst");
  try {
    fs.writeFileSync(src, "project bytes");
    assert.throws(() => writePrivate(file, "secret"), /icacls/);
    assert.equal(fs.existsSync(file), false, "the destination was not published");
    assert.equal(fs.existsSync(`${file}.${process.pid}.part`), false, "the temporary file was removed");
    assert.throws(() => copyPrivate(src, dst), /icacls/);
    assert.equal(fs.existsSync(dst), false, "the copied destination was not published");
  } finally { cp.execFileSync = real; fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("a planted staging symlink is removed, not followed", { skip: process.platform === "win32" }, () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-link-")), target = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-target-"));
  const sub = path.join(tmp, `.t3tots-private-${process.pid}`);
  try {
    fs.writeFileSync(path.join(target, "keep"), "keep");
    fs.symlinkSync(target, sub, "dir");
    writePrivate(path.join(tmp, "state.json"), "x");
    assert.equal(fs.readFileSync(path.join(target, "keep"), "utf8"), "keep", "the link target is untouched");
    assert.equal(fs.lstatSync(sub).isSymbolicLink(), false, "the planted link was replaced by a real staging folder");
    assert.equal(fs.readFileSync(path.join(tmp, "state.json"), "utf8"), "x");
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); fs.rmSync(target, { recursive: true, force: true }); }
});

test("copyPrivate keeps the temporary file private until rename", { skip: process.platform === "win32" }, () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-copy-")), src = path.join(tmp, "src"), dst = path.join(tmp, "dst");
  let tempMode = -1;
  const real = fs.renameSync;
  try {
    writePrivate(src, "project bytes");
    fs.renameSync = (from, to) => { tempMode = fs.statSync(from).mode & 0o077; return real(from, to); };
    copyPrivate(src, dst);
    assert.equal(tempMode, 0, "the .part path is 0600 when it becomes dst");
    assert.equal(fs.readFileSync(dst, "utf8"), "project bytes");
  } finally { fs.renameSync = real; fs.rmSync(tmp, { recursive: true, force: true }); }
});

test("state, logs, watch state, prompts and copied files all use the private helper", () => {
  const read = (f) => fs.readFileSync(path.join(__dirname, "..", "tools", f), "utf8");
  const t3ctl = read("t3ctl"), t3listen = read("t3listen");
  for (const needle of ["writePrivate(HERE", "writePrivate(STARTED", "writePrivate(f, text)", "copyPrivate(f.path, dst)", "writePrivate(sf"]) assert.ok(t3ctl.includes(needle), needle);
  assert.ok(!/function withFileLock\b/.test(t3ctl), "t3ctl reuses shared withFileLock from private-file.js");
  for (const needle of ["writePrivate(CONF", "writePrivate(STATE", "appendPrivate(LOG"]) assert.ok(t3listen.includes(needle), needle);
  assert.ok(read("export.js").includes("writePrivate("), "export.js --out uses writePrivate");
  assert.match(t3listen, /const sh = \([^)]*\) => cp\.execFileSync\([^)]*windowsHide:\s*true/, "t3listen sh() hides console windows");
});

test("appendPrivate serializes concurrent processes and rotation without clobbering lines", async () => {
  const { spawn } = require("child_process");
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-concurrent-"));
  const log = path.join(tmp, "listen.log");
  const helper = path.join(__dirname, "..", "tools", "private-file");
  const workers = 5, perWorker = 10;
  try {
    const runWorker = (id) => new Promise((resolve, reject) => {
      const code = `const { appendPrivate } = require(${JSON.stringify(helper)});
        for (let i = 0; i < ${perWorker}; i++) appendPrivate(${JSON.stringify(log)}, "w${id}-" + i + "\\n");`;
      const child = spawn(process.execPath, ["-e", code], { windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
      let err = ""; child.stderr.on("data", (d) => { err += d; });
      child.once("exit", (c) => (c === 0 ? resolve() : reject(new Error(`worker ${id} exit ${c}: ${err}`))));
    });
    await Promise.all(Array.from({ length: workers }, (_, i) => runWorker(i)));
    const lines = fs.readFileSync(log, "utf8").trim().split(/\r?\n/);
    assert.equal(lines.length, workers * perWorker, "every line from every concurrent process survived");
    for (let w = 0; w < workers; w++) for (let i = 0; i < perWorker; i++) {
      assert.ok(lines.includes(`w${w}-${i}`), `missing w${w}-${i}`);
    }
    assert.equal(fs.existsSync(`${log}.lock`), false, "lock file cleaned up");

    // Atomic rotation via maxBytes moves old log to .1 and starts a fresh private log
    appendPrivate(log, "after-rotate\n", { maxBytes: 10 });
    assert.equal(fs.readFileSync(log, "utf8"), "after-rotate\n");
    assert.ok(fs.existsSync(`${log}.1`), "rotated backup exists");
    assert.equal(fs.readFileSync(`${log}.1`, "utf8").trim().split(/\r?\n/).length, workers * perWorker);
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});
