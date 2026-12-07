// private-file.js - write generated T3 Tots data so another local user cannot read it.
// POSIX: 0700 for the containing folder, 0600 for files. Windows: reset inherited ACLs and grant only the current user.
// A file is created inside an already-private folder, so it is never readable at its temporary pathname.
"use strict";
const fs = require("fs"), path = require("path"), crypto = require("crypto"), cp = require("child_process");

const BUFFER = new Int32Array(new SharedArrayBuffer(4)), BUSY = new Set(["EBUSY", "EPERM", "EACCES"]);
const privateDirs = new Set(), secured = new Set();

function rename(tmp, file, removeOnFail = true) {
  for (let i = 0; ; i++) {
    try { fs.renameSync(tmp, file); return; }
    catch (e) {
      if (i >= 40 || !BUSY.has(e.code)) { if (removeOnFail) try { fs.rmSync(tmp, { force: true }); } catch {} throw e; }
      Atomics.wait(BUFFER, 0, 0, 25); // Windows won't replace a file another process has open
    }
  }
}

function winPrincipal(env = process.env) {
  const user = String(env.USERNAME || "").trim();
  const domain = String(env.USERDOMAIN || "").trim();
  return domain && user ? `${domain}\\${user}` : user;
}

function pidGone(pid) {
  if (!Number.isInteger(pid) || pid <= 0 || pid === process.pid) return false;
  try { process.kill(pid, 0); return false; } catch (e) { return !!(e && e.code === "ESRCH"); }
}

function cleanOrphanDirs(dir, isGone = pidGone) {
  let entries;
  try { entries = fs.readdirSync(dir, { withFileTypes: true }); } catch { return 0; }
  const uid = typeof process.getuid === "function" ? process.getuid() : null;
  let removed = 0;
  for (const e of entries) {
    const m = /^\.t3tots-private-(\d+)$/.exec(e.name);
    if (!m) continue;
    if (!isGone(Number(m[1]))) continue;
    const full = path.join(dir, e.name);
    try {
      const st = fs.lstatSync(full);
      if (st.isSymbolicLink() || !st.isDirectory()) continue;
      if (process.platform !== "win32" && uid !== null && st.uid !== uid) continue;
      fs.rmSync(full, { recursive: true, force: true });
      removed++;
    } catch {}
  }
  return removed;
}

function lockDown(dir, mode = 0o600) {
  if (process.platform !== "win32") { fs.chmodSync(dir, mode); return; }
  const principal = winPrincipal();
  if (!principal) throw new Error("couldn't restrict generated file permissions (icacls): USERNAME is not set");
  let isDir = false;
  try { isDir = fs.lstatSync(dir).isDirectory(); } catch {}
  const grant = isDir ? `${principal}:(OI)(CI)F` : `${principal}:F`;
  try {
    cp.execFileSync("icacls", [dir, "/reset"], { stdio: "ignore", windowsHide: true }); // drop explicit ACEs for other principals too
    cp.execFileSync("icacls", [dir, "/inheritance:r", "/grant:r", grant], { stdio: "ignore", windowsHide: true });
  } catch (e) { throw new Error(`couldn't restrict generated file permissions (icacls): ${e.message}`); }
}

function ensurePrivateDir(dir) {
  // A per-process staging folder avoids deleting a .part file another t3ctl/t3listen process is still writing.
  const sub = path.join(dir, `.t3tots-private-${process.pid}`);
  if (privateDirs.has(sub)) return sub;
  cleanOrphanDirs(dir);
  const uid = typeof process.getuid === "function" ? process.getuid() : null;
  const ownedByUs = (s) => uid === null || s.uid === uid;
  let st;
  try { st = fs.lstatSync(sub); } catch (e) { if (e.code !== "ENOENT") throw e; }
  if (st && st.isSymbolicLink()) { fs.unlinkSync(sub); st = null; } // never follow or delete through a planted link
  if (st && !st.isDirectory()) throw new Error(`staging path is not a directory: ${sub}`);
  if (st && process.platform !== "win32" && !ownedByUs(st)) throw new Error(`staging path is owned by another user: ${sub}`);
  if (!st) fs.mkdirSync(sub, { recursive: true });
  st = fs.lstatSync(sub);
  if (st.isSymbolicLink() || !st.isDirectory() || (process.platform !== "win32" && !ownedByUs(st)))
    throw new Error(`staging path is not a private directory: ${sub}`);
  for (const f of fs.readdirSync(sub)) { try { fs.rmSync(path.join(sub, f), { recursive: true, force: true }); } catch {} }
  lockDown(sub, 0o700); // the staging folder is empty; no existing file ACL is reset
  privateDirs.add(sub);
  process.once("exit", () => { try { fs.rmSync(sub, { recursive: true, force: true }); } catch {} });
  return sub;
}

function writePrivate(file, data, mode = 0o600) {
  const dir = ensurePrivateDir(path.dirname(file)), tmp = path.join(dir, `.t3tots-${crypto.randomUUID()}.part`);
  let fd;
  try {
    fd = fs.openSync(tmp, "wx", mode); // the staging folder is already private before this file exists
    if (process.platform !== "win32") fs.chmodSync(tmp, mode);
    fs.writeFileSync(fd, data);
    fs.closeSync(fd); fd = undefined;
    rename(tmp, file);
  } catch (e) {
    try { if (fd !== undefined) fs.closeSync(fd); } catch {}
    try { fs.rmSync(tmp, { force: true }); } catch {}
    throw e;
  }
  secured.add(file);
  return file;
}

function withFileLock(file, change, { timeoutMs = 5000, staleMs = 15000, busyMessage } = {}) {
  const lock = `${file}.lock`, giveUpAt = Date.now() + timeoutMs;
  for (;;) {
    try { fs.closeSync(fs.openSync(lock, "wx")); break; } catch (e) {
      if (e.code !== "EEXIST") throw e;
      try { if (Date.now() - fs.statSync(lock).mtimeMs > staleMs) fs.rmSync(lock, { force: true }); } catch {}
      if (Date.now() > giveUpAt) throw new Error(busyMessage || `another process is writing ${path.basename(file)}; try again`);
      Atomics.wait(BUFFER, 0, 0, 25);
    }
  }
  try { return change(); } finally { try { fs.rmSync(lock, { force: true }); } catch {} }
}

function appendPrivate(file, data, opts = 0o600) {
  const mode = typeof opts === "number" ? opts : (opts && opts.mode) || 0o600;
  const maxBytes = typeof opts === "object" && opts && Number(opts.maxBytes) > 0 ? Number(opts.maxBytes) : 0;
  return withFileLock(file, () => {
    if (maxBytes > 0 && fs.existsSync(file)) {
      let size = 0;
      try { size = fs.statSync(file).size; } catch {}
      if (size > maxBytes) {
        try { rename(file, file + ".1", false); secured.delete(file); } catch {}
      }
    }
    if (!fs.existsSync(file)) { writePrivate(file, data, mode); return file; } // created or rotated: use private staging
    if (!secured.has(file)) {
      if (process.platform !== "win32") {
        const st = fs.lstatSync(file);
        if (st.isSymbolicLink() || !st.isFile()) {
          fs.unlinkSync(file);
          writePrivate(file, data, mode);
          return file;
        }
        if ((st.mode & 0o077) !== 0) fs.chmodSync(file, mode);
        secured.add(file);
        fs.appendFileSync(file, data, { mode });
        return file;
      }
      // On Windows, serialize read-modify-write under the file lock so concurrent writers never clobber each other.
      const old = fs.readFileSync(file);
      writePrivate(file, Buffer.concat([old, Buffer.from(data)]), mode);
      return file;
    }
    fs.appendFileSync(file, data, { mode });
    return file;
  });
}

function copyPrivate(src, dst, mode = 0o600) {
  const dir = ensurePrivateDir(path.dirname(dst)), tmp = path.join(dir, `.t3tots-${crypto.randomUUID()}.part`);
  let input, output;
  try {
    input = fs.openSync(src, "r");
    output = fs.openSync(tmp, "wx", mode); // the folder is already private before this file exists
    if (process.platform !== "win32") fs.chmodSync(tmp, mode);
    const buf = Buffer.allocUnsafe(1024 * 1024); // copy through this private descriptor, never through the source file mode
    for (;;) {
      const n = fs.readSync(input, buf, 0, buf.length, null); if (!n) break;
      for (let off = 0; off < n;) off += fs.writeSync(output, buf, off, n - off);
    }
  } catch (e) {
    try { fs.rmSync(tmp, { force: true }); } catch {}
    throw e;
  } finally {
    try { if (input !== undefined) fs.closeSync(input); } catch {}
    try { if (output !== undefined) fs.closeSync(output); } catch {}
  }
  rename(tmp, dst);
  secured.add(dst);
  return dst;
}

module.exports = { writePrivate, appendPrivate, copyPrivate, withFileLock, lockDown, winPrincipal, pidGone, cleanOrphanDirs };
