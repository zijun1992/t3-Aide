const test = require("node:test"), assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path");
const { fakeT3 } = require("./fake-t3");
const REPO = path.join(__dirname, "..");
const t3ctl = require("../tools/t3ctl");

const NOW = "2026-01-01T00:00:00Z";
const codex = { instanceId: "codex", model: "gpt-x", options: [{ id: "serviceTier", value: "fast" }] };
const project = { id: "p1", title: "Demo", workspaceRoot: "/work/demo", defaultModelSelection: codex };
const thread = (x = {}) => ({ id: "thread-one-0001", title: "Alpha", projectId: "p1", status: "idle", updatedAt: NOW, modelSelection: codex, ...x });

async function withT3({ threads = [thread()], archived = [], tasks = [], projection = () => ({}), reply = () => ({}) }, body) {
  const sent = [], archive = { down: false, reads: 0 };
  const t3 = await fakeT3({
    shell: () => ({ projects: [project], threads }), projection: () => projection(sent),
    onRpc: (tag, payload) => {
      if (tag === "orchestration.getArchivedShellSnapshot") { archive.reads++; return archive.down ? { rpcFailure: "archive offline" } : archive.odd ? {} : { threads: archived }; }
      if (tag === "scheduledTasks.subscribe") return { tasks };
      sent.push({ tag, ...payload });
      return reply(tag, payload);
    },
  });
  try { await body({ ...t3, sent, archive }); } finally { t3.close(); fs.rmSync(t3.tmp, { recursive: true, force: true }); }
}

test("flags: an unknown flag, a bad switch value or an empty value stops with USAGE and sends nothing", () => withT3({}, async ({ run, sent }) => {
  const refused = [
    ["send", "--thread", "Alpha", "--prompt", "hi", "--dry-run"],
    ["send", "--thread", "Alpha", "--prompt", "hi", "--queue=maybe"],
    ["send", "--thread", "Alpha", "--prompt", "hi", "--queue", "false"],
    ["archive", "--thread", "Alpha", "--force"],
    ["tasks", "--delete", "task-1", "--yes=no"],
    ["tasks", "--run="],
    ["fork", "--thread", "Alpha", "--run", ""],
    ["model", "--thread", "Alpha", "--provider", "codex"],
    ["sned", "--thread", "Alpha", "--prompt", "hi"],
  ];
  const results = await Promise.all(refused.map((a) => run(...a)));
  results.forEach((r, i) => { assert.equal(r.code, 1, `${refused[i].join(" ")}: ${r.out}`); assert.match(r.out, /^USAGE: /, refused[i].join(" ")); });
  assert.deepEqual(sent, []);
}));

test("commands: a wrong value, a repeated option or two actions at once stop with USAGE and send nothing", () => withT3({ tasks: [storedTask], projection: () => ({ runs: [{ id: "run-1", status: "queued" }] }) }, async ({ run, sent }) => {
  const upsert = ["tasks", "--upsert", "--id", "task-1"], queue = ["queue", "--thread", "Alpha"], create = ["new", "--project", "p1", "--prompt", "hi"];
  const refused = [
    [...create, "--mode", "Plan"], [...upsert, "--mode", "plna"], [...create, "--runtime", "full"], [...create, "--wait", "--timeout", "soon"],
    [...upsert, "--days", "1,2,"], [...upsert, "--days", "1, ,2"],
    ["threads", "--limit", "abc"], ["files", "--thread", "Alpha", "--copy=false"],
    [...upsert, "--prompt", "new", "--run", "task-1"], [...upsert, "--title", "z", "--delete", "task-1", "--yes"], ["tasks", "--enable", "x", "--disable", "x"],
    ["tasks", "--id", "task-1", "--title", "Renamed"], ["tasks", "--run", "task-1", "--title", "z"],
    [...queue, "--cancel", "run-1", "--resume"], [...queue, "--text", "hello"], [...queue, "--move", "run-1", "--first", "--before", "end"],
    ["rename", "--thread", "Alpha", "--thread", "Beta", "--title", "Q"], ["tasks", "--delete", "task-1", "--yes=false", "--yes"],
    ["send", "--thread", "Alpha", "--prompt", "one", "--prompt-file", "two.md"],
  ];
  for (let i = 0; i < refused.length; i += 6) await Promise.all(refused.slice(i, i + 6).map(async (a) => { const r = await run(...a); assert.equal(r.code, 1, `${a.join(" ")}: ${r.out}`); assert.match(r.out, /^USAGE: /, a.join(" ")); }));
  assert.deepEqual(sent, []);
}));

test("commands: text left over after lost quotes is not repeated back", () => withT3({}, async ({ run, sent }) => {
  const r = await run("send", "--thread", "Alpha", "--prompt", "password", "hunter2222x"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^USAGE: unexpected text/); assert.doesNotMatch(r.out, /hunter2222x/); assert.deepEqual(sent, []);
}));

test("settle: an archived thread is settled without a stack trace", () => withT3({ threads: [], archived: [thread({ archivedAt: NOW })] }, async ({ run, sent }) => {
  const r = await run("settle", "--thread", "thread-one-0001"); assert.equal(r.code, 0, r.out); assert.match(r.out, /^settled "Alpha"/); assert.equal(sent.length, 1);
}));

test("flags: a switch is on when bare or =true and off with =false", () => withT3({ projection: (sent) => ({ runs: sent.filter((x) => x.messageId).map((x) => ({ id: "r", status: "running", userMessageId: x.messageId })) }),
  threads: [thread({ activeRunId: "run-1", status: "running" })] }, async ({ run, sent }) => {
  let r = await run("tasks", "--delete", "task-1", "--yes=false");
  assert.equal(r.code, 1, r.out); assert.match(r.out, /add --yes/); assert.deepEqual(sent, []);
  for (const yes of ["--yes", "--yes=true"]) { r = await run("tasks", "--delete", "task-1", yes); assert.equal(r.code, 0, r.out); }
  assert.deepEqual(sent.splice(0).map((x) => [x.tag, x.id]), [["scheduledTasks.delete", "task-1"], ["scheduledTasks.delete", "task-1"]]);
  r = await run("send", "--thread", "Alpha", "--prompt", "hi", "--queue=false"); assert.equal(r.code, 0, r.out);
  assert.equal(sent[0].dispatchMode.type, "steer_active");
}));

test("flags: every t3ctl command quoted in the skills and docs still parses", () => {
  const files = ["README.md", "AGENTS.md", ...["skills", "docs"].flatMap((d) => fs.readdirSync(path.join(REPO, d), { recursive: true }).filter((f) => f.endsWith(".md")).map((f) => path.join(d, f)))];
  const names = Object.keys(t3ctl.FLAGS), commands = [];
  for (const file of files) for (const line of fs.readFileSync(path.join(REPO, file), "utf8").split("\n")) {
    for (const quoted of [...line.matchAll(/`([^`]+)`/g)].map((m) => m[1]).concat(/^\s*(node )?[\w./~-]*t3ctl /.test(line) ? line : [])) {
      const direct = quoted.match(/(?:^|[\s/])t3ctl(?:\.cmd)? +([a-z][a-z-]*)(?= |$)(.*)/), table = file.includes("t3-reference") && quoted.match(/^([a-z-]+)( .*--.*)$/);
      const m = direct || table; if (!m || !(direct || names.includes(m[1]))) continue;
      const takesValue = (k) => !!t3ctl.FLAGS[m[1]]?.split(" ").includes(`${k}=`);
      const argv = m[2].replace(/'[^']*'|"[^"]*"|<[^>]*>/g, "X").replace(/\[,[^\]]*\]/g, "").replace(/--([a-z-]+) \.\.\./g, (_, k) => (takesValue(k) ? `--${k} X` : `--${k}`)).replace(/\s#.*$/, "").replace(/\s\\?\|\s|\.\.\.|[[\]()]/g, " ").split(/\s+/).filter(Boolean);
      if (takesValue(argv.at(-1)?.slice(2))) argv.push("X");
      commands.push({ where: `${file}: ${quoted}`, cmd: m[1], argv });
    }
  }
  assert.ok(commands.length > 70, `found only ${commands.length} commands`);
  const broken = commands.flatMap(({ where, cmd, argv }) => {
    try { const o = t3ctl.parseFlags(cmd, argv); return o.stray.length > (cmd === "skills" || cmd === "computer" ? 1 : 0) ? [`${where}: unexpected ${o.stray}`] : []; } catch (e) { return [`${where}: ${e.message}`]; }
  });
  assert.deepEqual(broken, []);
});

const storedTask = {
  id: "task-1", title: "Nightly", prompt: "check the build", enabled: false, schedule: { type: "fixed_time", timeOfDay: "09:30", weekdays: [1, 2] }, projectId: "p1", threadId: "thread-one-0001",
  workspaceStrategy: { type: "worktree", baseRef: "main" }, modelSelection: { instanceId: "claudeAgent", model: "claude-x", options: [{ id: "effort", value: "low" }, { id: "fast", value: "on" }] },
  runtimeMode: "approval-required", interactionMode: "plan", createdBy: "agent", creationSource: "mcp",
};
const KEPT = ["title", "prompt", "enabled", "schedule", "projectId", "threadId", "workspaceStrategy", "modelSelection", "runtimeMode", "interactionMode", "createdBy", "creationSource"];

test("tasks --upsert --id: an edit changes only what the caller passed", () => withT3({ tasks: [storedTask], reply: (tag, p) => ({ task: { ...storedTask, ...p } }) }, async ({ run, sent }) => {
  const edits = [
    [["--title", "Renamed"], { title: "Renamed" }],
    [["--prompt", "new words"], { prompt: "new words" }],
    [["--disabled=false"], { enabled: true }],
    [["--at", "10:00"], { schedule: { type: "fixed_time", timeOfDay: "10:00", weekdays: [1, 2] } }],
    [["--days", "5"], { schedule: { type: "fixed_time", timeOfDay: "09:30", weekdays: [5] } }],
    [["--every", "2h"], { schedule: { type: "interval", everyMs: 7200000 } }],
    [["--effort", "high"], { modelSelection: { instanceId: "claudeAgent", model: "claude-x", options: [{ id: "fast", value: "on" }, { id: "effort", value: "high" }] } }],
    [["--runtime", "auto"], { runtimeMode: "auto" }],
    [["--mode", "default"], { interactionMode: "default" }],
    [["--worktree", "dev"], { workspaceStrategy: { type: "worktree", baseRef: "dev" } }],
  ];
  for (const [flags, change] of edits) {
    const r = await run("tasks", "--upsert", "--id", "task-1", ...flags); assert.equal(r.code, 0, `${flags.join(" ")}: ${r.out}`);
    const p = sent.pop(), want = { ...storedTask, ...change };
    assert.deepEqual(Object.fromEntries(KEPT.map((k) => [k, p[k]])), Object.fromEntries(KEPT.map((k) => [k, want[k]])), flags.join(" "));
    assert.equal(p.id, "task-1"); assert.equal(p.requireExisting, true);
    assert.match(r.out, new RegExp(`enabled=${want.enabled}`));
  }
  const r = await run("tasks", "--upsert", "--id", "task-9", "--title", "x"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^NOT_FOUND/); assert.deepEqual(sent, []);
}));

test("tasks --upsert: creating keeps its defaults, and a secret in the title is not printed", () => withT3({ reply: () => ({ task: { id: "task-new" } }) }, async ({ run, sent }) => {
  const r = await run("tasks", "--upsert", "--project", "p1", "--title", "password=hunter2222", "--prompt", "x", "--every", "1h"); assert.equal(r.code, 0, r.out);
  const { commandId, ...p } = sent[0];
  assert.deepEqual(p, { tag: "scheduledTasks.upsert", title: "password=hunter2222", prompt: "x", enabled: true, schedule: { type: "interval", everyMs: 3600000 }, projectId: "p1", threadId: null, workspaceStrategy: { type: "root" },
    modelSelection: codex, runtimeMode: "full-access", interactionMode: "default", createdBy: "user", creationSource: "web" });
  assert.doesNotMatch(r.out, /hunter2222/);
  for (const missing of [["--title", "x"], ["--project", "p1", "--title", "x", "--prompt", "y"]]) assert.equal((await run("tasks", "--upsert", ...missing)).code, 1);
  assert.equal(sent.length, 1);
}));

test("tasks --run: reports what T3 says happened, exits 1 on a failure, never prints the prompt", async () => {
  const prompt = "private prompt words ".repeat(30);
  const cases = [
    [{ lastRunStatus: "failed", lastRunError: "no worktree for password=hunter2222" }, 1, /TASK_FAILED.*no worktree/],
    [{ lastRunStatus: "succeeded", lastRunInProgress: true }, 0, /^started task task-1/],
    [{ lastRunStatus: "succeeded", lastRunQueued: true }, 0, /^queued task task-1/],
    [{ lastRunStatus: "never" }, 1, /SENT_UNCONFIRMED/],
    [null, 1, /SENT_UNCONFIRMED/],
  ];
  let task; await withT3({ reply: () => (task ? { task: { ...storedTask, title: "Nightly password=hunter2222", prompt, ...task } } : {}) }, async ({ run }) => {
    for (const [state, code, says] of cases) {
      task = state; const r = await run("tasks", "--run", "task-1");
      assert.equal(r.code, code, r.out); assert.match(r.out, says); assert.doesNotMatch(r.out, /private prompt|hunter2222/);
    }
  });
});

test("files: a hidden or sensitive file reached through a link inside the project is not copied", async () => {
  const root = fs.mkdtempSync(path.join(require("node:os").tmpdir(), "t3ctl-alias-"));
  const names = [[".local", "public"], ["googleAuth", "shared"], ["docs", "manual"]];
  for (const [real, alias] of names) { fs.mkdirSync(path.join(root, real)); fs.writeFileSync(path.join(root, real, "note.txt"), real); fs.symlinkSync(path.join(root, real), path.join(root, alias), "junction"); }
  const saved = project.workspaceRoot; project.workspaceRoot = root;
  try {
    await withT3({ projection: () => ({ runs: [{ id: "r", startedAt: NOW, completedAt: NOW }], turnItems: names.map(([, alias]) => ({ runId: "r", type: "file_change", fileName: path.join(root, alias, "note.txt") })) }) }, async ({ run, tmp }) => {
      const r = await run("files", "--thread", "Alpha"); assert.equal(r.code, 0, r.out);
      const copied = names.map(([, alias]) => fs.existsSync(path.join(tmp, "out", alias, "note.txt")));
      assert.deepEqual(copied, [false, false, true], r.out); assert.equal(r.out.match(/not copied: sensitive name/g).length, 2);
    });
  } finally { project.workspaceRoot = saved; fs.rmSync(root, { recursive: true, force: true }); }
});

test("thread lookup: a blank selector is an error for reads and writes", () => withT3({}, async ({ run, sent }) => {
  for (const a of [["send", "--prompt", "hi"], ["read"], ["archive"]]) { const r = await run(...a, "--thread", "  "); assert.equal(r.code, 1, r.out); assert.match(r.out, /blank/); }
  assert.deepEqual(sent, []);
}));

test("thread lookup: a write needs a name that is unique across active and archived threads", () => withT3({
  threads: [thread({ id: "abcdefgh-active", title: "Release" }), thread({ id: "zzzzzzzz-active", title: "arch-full-id-1" })],
  archived: [thread({ id: "abcdefgh-old", title: "Release", archivedAt: NOW }), thread({ id: "arch-full-id-1", title: "Other", archivedAt: NOW })],
}, async ({ run, sent, archive }) => {
  const writes = [["rename", "--title", "x"], ["settle"], ["archive"], ["interrupt"], ["fork"], ["snooze", "--until", "+1h"], ["model", "--effort", "high"], ["queue", "--resume"], ["send", "--prompt", "hi"], ["stop"]];
  for (const q of ["Release", "abcdefgh"]) for (const r of await Promise.all(writes.map((w) => run(...w, "--thread", q)))) { assert.equal(r.code, 1, r.out); assert.match(r.out, /^AMBIGUOUS/); }
  assert.deepEqual(sent, []);
  let r = await run("unarchive", "--thread", "arch-full-id-1"); assert.equal(r.code, 0, r.out); assert.equal(sent.pop().threadId, "arch-full-id-1");
  archive.reads = 0; archive.down = true;
  r = await run("rename", "--title", "x", "--thread", "abcdefgh-active"); assert.equal(r.code, 0, r.out); assert.equal(sent.pop().threadId, "abcdefgh-active"); assert.equal(archive.reads, 0);
  r = await run("rename", "--title", "x", "--thread", "Release"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^ARCHIVE_UNREAD: .*full id/); assert.deepEqual(sent, []);
  archive.down = false; archive.odd = true;
  r = await run("rename", "--title", "x", "--thread", "Release"); assert.equal(r.code, 1, r.out); assert.match(r.out, /^ARCHIVE_UNREAD/); assert.deepEqual(sent, []);
  for (const read of [["read"], ["queue"], ["model"]]) { r = await run(...read, "--thread", "Release"); assert.equal(r.code, 0, `${read}: ${r.out}`); }
}));

function questionT3(question, status = "resolved") {
  return { projection: (sent) => ({ runtimeRequests: [{ id: "req-1", kind: "user_input", status: sent.length ? status : "pending", createdAt: NOW }],
    turnItems: [{ type: "user_input_request", requestId: "req-1", questions: [{ id: "q", header: "Choice", question: "Which?", ...question }] }] }) };
}
const opt = (label, value) => ({ label, description: label, ...(value === undefined ? {} : { value }) });

test("answer: a shown label wins over a hidden value, and an unclear pick is refused", () => withT3(questionT3({ options: [opt("First", "other"), opt("other", "second"), opt("Third", "2"), opt("Same", "s1"), opt("Same", "s2")] }), async ({ run, sent }) => {
  const pick = (v) => run("answer", "--thread", "Alpha", "--pick", v);
  for (const [v, want] of [["other", "second"], ["OTHER", "second"], ["s1", "s1"], ["5", "s2"]]) { const r = await pick(v); assert.equal(r.code, 0, r.out); assert.deepEqual(sent.splice(0)[0].answers, { q: want }); }
  for (const v of ["Same", "2"]) { const r = await pick(v); assert.equal(r.code, 1, r.out); assert.match(r.out, /^AMBIGUOUS/); }
  assert.deepEqual(sent, []);
}));

test("answer: minSelections is shown and enforced on distinct picks", () => withT3(questionT3({ multiSelect: true, minSelections: 2, options: [opt("A"), opt("B"), opt("C")] }), async ({ run, sent }) => {
  let r = await run("pending", "--thread", "Alpha"); assert.match(r.out, /pick at least 2/);
  r = await run("pending", "--thread", "Alpha", "--json"); assert.equal(JSON.parse(r.out)[0].questions[0].minSelections, 2);
  for (const a of [["--pick", "A"], ["--pick", '["A","A"]'], ["--text", "whatever"]]) { r = await run("answer", "--thread", "Alpha", ...a); assert.equal(r.code, 1, r.out); assert.match(r.out, /at least 2/); }
  assert.deepEqual(sent, []);
  r = await run("answer", "--thread", "Alpha", "--pick", '["A","C"]'); assert.equal(r.code, 0, r.out); assert.deepEqual(sent[0].answers, { q: ["A", "C"] });
}));

for (const status of ["cancelled", "expired"]) test(`answer: a request that ends up ${status} is a failure`, () => withT3(questionT3({ options: [opt("A")] }, status), async ({ run, sent, tmp }) => {
  const r = await run("answer", "--thread", "Alpha", "--pick", "A");
  assert.equal(r.code, 1, r.out); assert.match(r.out, new RegExp(`^NOT_ANSWERED: .*${status}`)); assert.doesNotMatch(r.out, /^answered/m); assert.equal(sent.length, 1);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(tmp, "answered-here.json"), "utf8")), {});
}));

test("answer: another decision that got in first is reported, and nothing is sent on top of it", () => withT3({
  projection: (sent) => ({ runtimeRequests: [{ id: "req-1", kind: "command_execution", status: sent.length ? "resolved" : "pending", createdAt: NOW, ...(sent.length ? { decision: "accept" } : {}) }],
    turnItems: [{ type: "approval_request", requestId: "req-1", prompt: "rm -rf build" }] }),
}, async ({ run, sent }) => {
  const r = await run("answer", "--thread", "Alpha", "--decision", "decline", "--redirect");
  assert.equal(r.code, 1, r.out); assert.match(r.out, /^NOT_ANSWERED: .*accept/); assert.equal(sent.length, 1);
}));

test("answer --answers-file: reads the JSON from a file, in the encodings Windows writes", () => withT3(questionT3({ options: [opt("two words")] }), async ({ run, sent, tmp }) => {
  const file = path.join(tmp, "answers.json"), json = '{"q":"two words"}';
  for (const data of [json, "\ufeff" + json, Buffer.from("\ufeff" + json, "utf16le")]) {
    fs.writeFileSync(file, data);
    const r = await run("answer", "--thread", "Alpha", "--answers-file", file); assert.equal(r.code, 0, r.out); assert.deepEqual(sent.splice(0)[0].answers, { q: "two words" });
  }
  fs.writeFileSync(file, "{q:two words}");
  for (const a of [["--answers-file", file], ["--answers-file", file, "--answers", json]]) { const r = await run("answer", "--thread", "Alpha", ...a); assert.equal(r.code, 1, r.out); }
  assert.deepEqual(sent, []);
}));

test("new --attach: launches with a thread id, as T3 requires for uploaded images, and records the id it printed", () => withT3({
  reply: (tag, p) => tag === "attachments.createUploadUrl" ? { relativeUrl: "/upload", attachmentId: "pending-1" }
    : p.initialMessage.attachments.length && !p.threadId ? { rpcFailure: "Uploaded attachments need a thread id at launch." } : { threadId: p.threadId || "thread-made-by-t3" },
}, async ({ run, sent, tmp }) => {
  const image = path.join(tmp, "a.png"); fs.writeFileSync(image, "image");
  let r = await run("new", "--project", "p1", "--prompt", "look", "--attach", image); assert.equal(r.code, 0, r.out);
  const id = sent.at(-1).threadId; assert.ok(id);
  assert.match(r.out, new RegExp(`^thread ${id} `, "m")); assert.deepEqual(Object.keys(JSON.parse(fs.readFileSync(path.join(tmp, "started-here.json"), "utf8"))), [id]);
  r = await run("new", "--project", "p1", "--prompt", "look"); assert.equal(r.code, 0, r.out); assert.match(r.out, /thread thread-made-by-t3 /);
}));

test("diff: asks for the last settled turn and prints every repository's patch", async () => {
  const runs = ["completed", "failed", "cancelled", "running"].map((status, i) => ({ id: `r${i + 1}`, status }));
  const checkpoints = [{ status: "ready", runId: null, appRunOrdinal: null }, ...runs.map((r, i) => ({ status: ["ready", "stale", "missing", "ready"][i], runId: r.id, appRunOrdinal: i + 1 }))];
  let answer; await withT3({ projection: () => ({ runs, checkpoints }), reply: () => answer }, async ({ run, sent }) => {
    answer = { diff: "", repositories: [{ name: "api", relativePath: "services/api", diff: "+api password=hunter2222" }, { name: "web", relativePath: "web", diff: "+web line" }] };
    let r = await run("diff", "--thread", "Alpha"); assert.equal(r.code, 0, r.out);
    assert.equal(sent[0].toTurnCount, 3);
    assert.match(r.out, /services\/api[\s\S]*\+api[\s\S]*web[\s\S]*\+web line/); assert.doesNotMatch(r.out, /empty diff|hunter2222/);
    answer = { diff: "+root line", repositories: [{ name: "api", relativePath: "api", diff: "" }] };
    r = await run("diff", "--thread", "Alpha"); assert.match(r.out, /\+root line/); assert.doesNotMatch(r.out, /empty diff/);
    answer = { diff: "", repositories: [{ name: "api", relativePath: "api", diff: "" }] };
    r = await run("diff", "--thread", "Alpha"); assert.match(r.out, /empty diff/);
  });
});

for (const status of ["cancelled", "rolled_back"]) test(`send: a queued message that was ${status} before it started is not reported as delivered`, () => {
  let startedAt = null;
  return withT3({ projection: (sent) => ({ runs: [{ id: "r", status, startedAt, userMessageId: sent.at(-1).messageId }] }) }, async ({ run }) => {
    let r = await run("send", "--thread", "Alpha", "--prompt", "hi");
    assert.equal(r.code, 1, r.out); assert.match(r.out, /NOT_DELIVERED: .*Ask the user before sending it again/); assert.doesNotMatch(r.out, /delivered: |WRITE_STATE: sent/);
    startedAt = NOW; r = await run("send", "--thread", "Alpha", "--prompt", "hi"); assert.equal(r.code, 0, r.out); assert.match(r.out, /delivered: started/);
  });
});

test("status and watch: show T3's error when lastError is a string", () => withT3({ projection: () => ({ turnItems: [] }), threads: [thread({ status: "failed", lastError: "quota exceeded password=hunter2222" })] }, async ({ run }) => {
  let r = await run("status", "--thread", "Alpha", "--json"); assert.match(JSON.parse(r.out).lastError, /^quota exceeded/); assert.doesNotMatch(r.out, /hunter2222/);
  r = await run("watch", "--thread", "Alpha"); assert.match(r.out, /quota exceeded/); assert.doesNotMatch(r.out, /hunter2222/);
}));

test("model: --effort and --model keep the thread's other options", () => withT3({}, async ({ run, sent }) => {
  const effort = { id: "reasoningEffort", value: "high" };
  for (const [flags, model, options] of [[["--effort", "high"], "gpt-x", [...codex.options, effort]], [["--model", "gpt-y", "--effort", "high"], "gpt-y", [...codex.options, effort]], [["--model", "gpt-y"], "gpt-y", codex.options]]) {
    const r = await run("model", "--thread", "Alpha", ...flags); assert.equal(r.code, 0, r.out); assert.deepEqual(sent.pop().modelSelection, { instanceId: "codex", model, options }, flags.join(" "));
  }
}));
