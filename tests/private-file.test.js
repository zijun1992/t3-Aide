// Generated state, logs, prompts and copied files must not be readable by another local user.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("fs"), os = require("os"), path = require("path");
const { writePrivate, appendPrivate, copyPrivate } = require(path.join(__dirname, "..", "tools", "private-file"));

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

test("Windows locks the containing folder once, before replacements", { skip: process.platform !== "win32" }, () => {
  const cp = require("child_process"), real = cp.execFileSync, calls = [];
  cp.execFileSync = (file, args) => { calls.push([file, args]); return Buffer.from(""); };
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "t3private-")), state = path.join(tmp, "state.json");
  try {
    writePrivate(state, "x"); writePrivate(state, "y");
    assert.equal(calls[0][0], "icacls"); assert.ok(calls[0][1].includes("/reset"), "explicit other-user ACEs are dropped");
    assert.ok(calls[1][1].includes("/inheritance:r")); assert.ok(calls[1][1].some((a) => /^\/grant:r$/.test(a)));
    assert.equal(calls.filter((c) => c[0] === "icacls").length, 2, "the private folder is locked once; new files inherit it");
  } finally { cp.execFileSync = real; fs.rmSync(tmp, { recursive: true, force: true }); }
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
  for (const needle of ["writePrivate(CONF", "writePrivate(STATE", "appendPrivate(LOG"]) assert.ok(t3listen.includes(needle), needle);
});
