const test = require("node:test"), assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path"), os = require("node:os"), crypto = require("node:crypto");
const { spawnSync } = require("node:child_process");
const ctl = path.resolve(__dirname, "../tools/t3ctl");
const hash = body => crypto.createHash("sha256").update(body).digest("hex");
const write = (p, body) => { fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, body); };
const read = p => fs.readFileSync(p, "utf8");

function fixture(t, { addSkill = false } = {}) {
  const home = fs.mkdtempSync(path.join(os.tmpdir(), "tots computer "));
  t.after(() => fs.rmSync(home, { recursive: true, force: true }));
  const tools = path.join(home, "my tools"), source = path.join(home, "release");
  const skills = agent => path.join(home, "." + agent, "skills");
  const skill = (agent, name) => path.join(skills(agent), name, "SKILL.md");
  const cli = (...args) => {
    const p = spawnSync(process.execPath, [ctl, ...args], { encoding: "utf8", timeout: 10000,
      env: { ...process.env, USERPROFILE: home, HOME: home } });
    assert.ifError(p.error);
    return { code: p.status, out: p.stdout + p.stderr };
  };
  function release(version) {
    const files = [];
    const names = ["t3-a", "t3-b", "t3-c"];
    if (addSkill && version === "v1.0.1") names.push("t3-new");
    for (const name of names) {
      const dest = name + "/SKILL.md", body = version + name;
      write(path.join(source, "skills", dest), body);
      files.push({ kind: "skill", path: "skills/" + dest, dest, sha256: hash(body) });
    }
    for (const dest of ["t3ctl", "cleanup/scan.py"]) {
      write(path.join(source, "tools", dest), version + dest);
      files.push({ kind: "tool", path: "tools/" + dest, dest, targets: ["windows", "linux", "macos"], sha256: hash(version + dest) });
    }
    files.push({ kind: "tool", path: "tools/other", dest: "other", targets: ["box"], sha256: hash("other") });
    write(path.join(source, "manifest.json"), JSON.stringify({ name: "t3-tots", version, files }));
  }
  function seedTools() {
    fs.cpSync(path.join(source, "tools"), tools, { recursive: true });
    const manifest = read(path.join(source, "manifest.json"));
    write(path.join(tools, "manifest.json"), manifest);
    write(path.join(tools, "VERSION"), JSON.parse(manifest).version + "\n");
  }
  const run = (verb, ...extra) => cli("computer", verb, "--from", source, "--tools", tools, ...extra);
  release("v1.0.0");
  seedTools();
  for (const name of ["codex", "agents"]) {
    const selection = addSkill && name === "agents" ? [] : ["--only", "t3-a,t3-b"];
    const r = cli("skills", "install", "--from", source, "--to", skills(name), ...selection);
    assert.equal(r.code, 0, r.out);
  }
  release("v1.0.1");
  return { home, tools, source, run, skill, skills, seedTools };
}

test("full installs get newly released skills without expanding a partial selection", t => {
  const { run, skill, skills } = fixture(t, { addSkill: true });
  const record = path.join(skills("agents"), ".t3-tots-skills.json");
  const legacy = JSON.parse(read(record));
  write(record, JSON.stringify({ version: legacy.version, skills: legacy.skills }));
  write(skill("claude", "other"), "unrelated");
  assert.match(run("check").out, /agents t3-new missing/);
  const result = run("update");
  assert.equal(result.code, 0, result.out);
  assert.equal(read(skill("agents", "t3-new")), "v1.0.1t3-new");
  assert.equal(fs.existsSync(skill("codex", "t3-new")), false);
  assert.deepEqual(fs.readdirSync(skills("claude")), ["other"]);
  assert.equal(run("check").code, 0);
});

test("an earlier link and its edited target count as one local edit", t => {
  const { run, skill } = fixture(t);
  const link = path.dirname(skill("agents", "t3-a"));
  fs.rmSync(link, { recursive: true });
  fs.symlinkSync(path.dirname(skill("codex", "t3-a")), link, "junction");
  write(skill("codex", "t3-a"), "mine");
  const result = run("update");
  assert.equal(result.code, 0, result.out);
  assert.match(result.out, /1 skill exceptions/);
  assert.equal(read(skill("agents", "t3-a")), "mine");
  assert.equal(fs.lstatSync(link).isSymbolicLink(), true);
});

test("Finder metadata does not prevent updates and broken links stay unverified", t => {
  const { skill, skills, run } = fixture(t);
  write(path.join(skills("agents"), "t3-b", ".DS_Store"), "finder");
  const result = run("update");
  assert.equal(result.code, 0, result.out);
  assert.equal(read(skill("agents", "t3-b")), "v1.0.1t3-b");
  fs.mkdirSync(skills("cursor"), { recursive: true });
  const target = path.join(skills("agents"), "t3-b");
  fs.symlinkSync(target, path.join(skills("cursor"), "t3-b"), "junction");
  fs.rmSync(target, { recursive: true });
  const check = run("check");
  assert.equal(check.code, 1, check.out);
  assert.match(check.out, /CHECK_INCOMPLETE.*broken link/);
});

test("current tools cannot mask stale, missing or customized local skills", t => {
  const { run, skill, skills, seedTools } = fixture(t);
  seedTools();
  write(skill("agents", "t3-a"), "my changes");
  write(skill("claude", "other"), "unrelated");
  fs.rmSync(path.dirname(skill("codex", "t3-b")), { recursive: true });
  const check = run("check");
  assert.equal(check.code, 2, check.out);
  assert.match(check.out, /t3-b.*missing/);
  assert.equal(read(skill("agents", "t3-b")), "v1.0.0t3-b");
  assert.equal(fs.existsSync(skill("codex", "t3-b")), false);
  const update = run("update");
  assert.equal(update.code, 0, update.out);
  assert.match(update.out, /VERIFIED_WITH_EDITS/);
  assert.equal(read(skill("agents", "t3-a")), "my changes");
  assert.equal(read(skill("agents", "t3-b")), "v1.0.1t3-b");
  assert.equal(read(skill("codex", "t3-b")), "v1.0.1t3-b");
  assert.equal(fs.existsSync(skill("codex", "t3-c")), false);
  assert.deepEqual(fs.readdirSync(skills("claude")), ["other"]);
  assert.equal(fs.existsSync(skills("hermes")), false);
  assert.match(run("check").out, /VERIFIED_WITH_EDITS/);
});

test("a partial tool update can resume and verify the actual files", t => {
  const { tools, run } = fixture(t);
  write(path.join(tools, "VERSION"), "v1.0.1");
  fs.unlinkSync(path.join(tools, "cleanup/scan.py"));
  write(path.join(tools, "local.data"), "mine");
  assert.equal(run("check").code, 2);
  const r = run("update");
  assert.equal(r.code, 0, r.out);
  assert.equal(read(path.join(tools, "t3ctl")), "v1.0.1t3ctl");
  assert.equal(read(path.join(tools, "cleanup/scan.py")), "v1.0.1cleanup/scan.py");
  assert.equal(read(path.join(tools, "local.data")), "mine");
  assert.match(run("check").out, /VERIFIED v1.0.1/);
  write(path.join(tools, "t3ctl"), "local edit");
  const blocked = run("update");
  assert.notEqual(blocked.code, 0);
  assert.match(blocked.out, /t3ctl.*(edited|unknown)/);
  assert.equal(read(path.join(tools, "t3ctl")), "local edit");
});

test("tampered release fails before writing tools or skills", t => {
  const { source, tools, skill, run } = fixture(t);
  write(path.join(source, "tools/cleanup/scan.py"), "broken");
  assert.match(run("update").out, /HASH_MISMATCH/);
  assert.equal(read(path.join(tools, "t3ctl")), "v1.0.0t3ctl");
  assert.equal(read(skill("codex", "t3-a")), "v1.0.0t3-a");
});

test("linked skills follow their managed originals and are never replaced", t => {
  const { skills, skill, run } = fixture(t);
  fs.mkdirSync(skills("cursor"), { recursive: true });
  const link = path.dirname(skill("cursor", "t3-a"));
  fs.symlinkSync(path.dirname(skill("agents", "t3-a")), link, "junction");
  const r = run("update");
  assert.equal(r.code, 0, r.out);
  assert.match(r.out, /VERIFIED v1.0.1/);
  assert.equal(fs.lstatSync(link).isSymbolicLink(), true);
  assert.equal(read(skill("cursor", "t3-a")), "v1.0.1t3-a");
});

test("an empty managed folder is repaired but unrecognized contents are kept", t => {
  const { skill, run } = fixture(t);
  fs.unlinkSync(skill("agents", "t3-b"));
  write(path.join(path.dirname(skill("codex", "t3-b")), ".local"), "keep");
  const r = run("update");
  assert.equal(r.code, 0, r.out);
  assert.match(r.out, /VERIFIED_WITH_EDITS/);
  assert.equal(read(skill("agents", "t3-b")), "v1.0.1t3-b");
  assert.equal(read(path.join(path.dirname(skill("codex", "t3-b")), ".local")), "keep");
});

test("damaged records or missing tracked content cannot pass as verified", t => {
  const { skills, tools, run, skill } = fixture(t);
  fs.unlinkSync(skill("agents", "t3-a"));
  write(path.join(skills("agents"), "t3-a", "notes.txt"), "mine");
  assert.equal(run("update").code, 1);
  assert.equal(read(path.join(skills("agents"), "t3-a", "notes.txt")), "mine");
  write(path.join(skills("agents"), ".t3-tots-skills.json"), "[]");
  assert.equal(run("check").code, 1);
  assert.equal(read(path.join(tools, "VERSION")), "v1.0.0\n");
});

test("a VERSION label alone never authorizes writing into a different folder", t => {
  const { tools, run } = fixture(t);
  fs.rmSync(tools, { recursive: true });
  write(path.join(tools, "VERSION"), "v1.0.0");
  assert.equal(run("update").code, 1);
  assert.deepEqual(fs.readdirSync(tools), ["VERSION"]);
});

test("weekly checks cover offline and unfinished computers without turning notifications into writes", () => {
  const instructions = read(path.resolve(__dirname, "../skills/t3-install-tools/SKILL.md"));
  const check = instructions.slice(instructions.indexOf("## Checking a computer"), instructions.indexOf("## Update T3 Tots"));
  const update = instructions.slice(instructions.indexOf("## Update T3 Tots"), instructions.indexOf("## Building a bot"));
  const weekly = instructions.slice(instructions.indexOf("## Weekly update run"));
  assert.match(check, /ListMachines/);
  assert.match(check, /offline.*failed.*skipped.*restart-pending/);
  assert.match(check, /computer check --tools/);
  assert.match(check, /computer update --tools/);
  assert.match(update.split("2. **Show")[0], /Checking a computer/);
  assert.match(update, /--approvals.*--allow-remote/);
  assert.match(weekly, /Notify mode.*step 1.*stop there/);
  assert.match(weekly, /installed tag.*step 3b.*except deliberate skips/);
});

test("one update command installs into a missing or empty folder and verifies it", t => {
  const { run, tools, source } = fixture(t);
  for (const prepare of [() => {}, () => fs.mkdirSync(tools)]) {
    fs.rmSync(tools, { recursive: true });
    prepare();
    const check = run("check");
    assert.equal(check.code, 2, check.out);
    assert.match(check.out, /NOT_INSTALLED/);
    assert.ok(check.out.includes(`node "${ctl}" computer update --tools "${tools}" --from "${source}"`), check.out);
    assert.equal(fs.existsSync(path.join(tools, "t3ctl")), false);
    const update = run("update");
    assert.equal(update.code, 0, update.out);
    assert.match(update.out, /^VERIFIED v1\.0\.1/m);
    assert.deepEqual(fs.readdirSync(tools).filter(n => n !== "out").sort(), ["VERSION", "cleanup", "manifest.json", "t3ctl"]);
    assert.equal(read(path.join(tools, "cleanup/scan.py")), "v1.0.1cleanup/scan.py");
    if (process.platform !== "win32") assert.ok(fs.statSync(path.join(tools, "t3ctl")).mode & 0o100);
    assert.equal(run("check").code, 0);
  }
});

test("the first check also lists what the install would change in existing skills", t => {
  const { run, tools, skill } = fixture(t);
  fs.rmSync(tools, { recursive: true });
  const check = run("check");
  assert.equal(check.code, 2, check.out);
  assert.match(check.out, /codex t3-a outdated/); assert.match(check.out, /NOT_INSTALLED/);
  assert.equal(fs.existsSync(tools), false); assert.equal(read(skill("codex", "t3-a")), "v1.0.0t3-a");
});

test("a folder that Finder has opened still counts as empty, and a file is not a folder", t => {
  const { run, tools } = fixture(t);
  fs.rmSync(tools, { recursive: true });
  write(tools, "a file");
  assert.match(run("update").out, /^CHECK_INCOMPLETE: Not a folder/m);
  fs.rmSync(tools); write(path.join(tools, ".DS_Store"), "finder");
  const update = run("update"); assert.equal(update.code, 0, update.out);
});

test("a newer release finishes a first install that an older one left partway", t => {
  const { run, tools, source } = fixture(t);
  fs.rmSync(tools, { recursive: true });
  const mf = path.join(source, "manifest.json"), good = read(mf), m = JSON.parse(good), body = "older t3ctl", dest = "x".repeat(230);
  const newer = read(path.join(source, "tools/t3ctl"));
  write(path.join(source, "tools/t3ctl"), body); write(path.join(source, "tools", dest), "long");
  m.version = "v1.0.0"; m.files.find(f => f.dest === "t3ctl").sha256 = hash(body);
  m.files.push({ kind: "tool", path: "tools/" + dest, dest, targets: ["windows", "linux", "macos"], sha256: hash("long") });
  write(mf, JSON.stringify(m));
  assert.equal(run("update").code, 1); assert.equal(read(path.join(tools, "t3ctl")), body);
  write(path.join(source, "tools/t3ctl"), newer); write(mf, good);
  const again = run("update"); assert.equal(again.code, 0, again.out); assert.match(again.out, /^VERIFIED v1\.0\.1/m);
});

test("a first install that stopped partway finishes when the command runs again", t => {
  const { run, tools, source } = fixture(t);
  fs.rmSync(tools, { recursive: true });
  const mf = path.join(source, "manifest.json"), good = read(mf), m = JSON.parse(good);
  const dest = "x".repeat(230);
  write(path.join(source, "tools", dest), "long");
  m.files = [...m.files.filter(f => f.dest === "cleanup/scan.py"),
    { kind: "tool", path: "tools/" + dest, dest, targets: ["windows", "linux", "macos"], sha256: hash("long") },
    ...m.files.filter(f => f.dest !== "cleanup/scan.py")];
  write(mf, JSON.stringify(m));
  assert.equal(run("update").code, 1);
  assert.equal(fs.existsSync(path.join(tools, "VERSION")), false);
  write(mf, good);
  const again = run("update");
  assert.equal(again.code, 0, again.out);
  assert.match(again.out, /^VERIFIED v1\.0\.1/m);
});

test("a folder with someone else's files is never installed into", t => {
  const { run, tools } = fixture(t);
  fs.rmSync(tools, { recursive: true });
  write(path.join(tools, "notes.txt"), "mine");
  for (const verb of ["check", "update"]) {
    const r = run(verb);
    assert.equal(r.code, 1, r.out);
    assert.match(r.out, /CHECK_INCOMPLETE/);
  }
  assert.deepEqual(fs.readdirSync(tools), ["notes.txt"]);
});

test("no write on invalid options", t => {
  const { run, tools } = fixture(t);
  for (const option of ["--force", "--dry-run", "--only"]) assert.equal(run("update", option).code, 1);
  assert.equal(read(path.join(tools, "VERSION")), "v1.0.0\n");
});

test("a corrupt skill in the release blocks tool updates too", t => {
  const { run, source, tools } = fixture(t);
  write(path.join(source, "skills/t3-a/SKILL.md"), "broken");
  assert.match(run("update").out, /HASH_MISMATCH/);
  assert.equal(read(path.join(tools, "VERSION")), "v1.0.0\n");
});

test("computer check and update accept -aide.N fork release versions", t => {
  const { run, source, tools } = fixture(t);
  const mf = path.join(source, "manifest.json");
  const m = JSON.parse(read(mf));
  m.version = "v1.6.1-aide.1";
  write(mf, JSON.stringify(m));
  write(path.join(source, "VERSION"), "v1.6.1-aide.1\n");
  const check = run("check");
  assert.equal(check.code, 2, check.out);
  assert.match(check.out, /^UPDATE_REQUIRED v1\.6\.1-aide\.1/m);
  const upd = run("update");
  assert.equal(upd.code, 0, upd.out);
  assert.match(upd.out, /^VERIFIED v1\.6\.1-aide\.1/m);
  assert.equal(read(path.join(tools, "VERSION")), "v1.6.1-aide.1\n");
});
