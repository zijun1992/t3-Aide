const test = require("node:test"), assert = require("node:assert/strict"), fs = require("node:fs"), path = require("node:path");
const { startFake, fakeT3, sleep } = require("./fake-t3");
const { recentThread, holdsEveryMessage, holdsLastReply, holdsRunsAfter, holdsLastStartedRun, holdsLastTurnCount, holdsRunEnd, holdsRunsSince } = require("../tools/thread-match");

const ago = (seconds) => new Date(Date.now() - seconds * 1000).toISOString();
const running = (id, extra) => ({ id, title: `Thread ${id}`, status: "running", activeRunId: `${id}-r`, latestRunId: `${id}-r`, ...extra });
const idle = (id) => running(id, { status: "idle", activeRunId: null });
const reply = (runId, text = "Done.") => ({ id: `${runId}-reply`, type: "assistant_message", runId, text, startedAt: ago(5) });
const work = (runId, n) => Array.from({ length: n }, (_, i) => ({ id: `${runId}-w${i}`, type: "command_execution", runId, startedAt: ago(50) }));
const runOf = (id, status = "running", extra = {}) => ({ id: `${id}-r`, ordinal: 1, status, startedAt: ago(60), completedAt: status === "running" ? null : ago(1), ...extra });

const COUNT_WRITES = `const fs = require("fs"), path = require("path"), out = path.join(__dirname, "writes.txt"), append = fs.appendFileSync;
for (const op of ["writeFileSync", "appendFileSync"]) { const real = fs[op]; fs[op] = (file, ...rest) => { if (typeof file === "string" && path.basename(file).startsWith("listen")) append(out, path.basename(file).replace(/\\.json.*/, ".json") + "\\n"); return real(file, ...rest); }; }
const unlink = fs.unlinkSync; fs.unlinkSync = (file) => { if (String(file).includes("listen-check-in") && fs.existsSync(path.join(__dirname, "mute"))) throw new Error("muted"); return unlink(file); };
const rename = fs.renameSync; fs.renameSync = (from, to) => { append(out, "saved " + path.basename(to) + "\\n"); return rename(from, to); };
setInterval(() => { if (fs.existsSync(path.join(__dirname, "stop"))) process.emit("SIGTERM", "SIGTERM"); }, 50).unref();`;
const checkIns = (f) => fs.readdirSync(f.dir).filter((name) => name.startsWith("listen-check-in"));
async function countingListener(f, env = {}) {
  const file = path.join(f.dir, "count-writes.js"), out = path.join(f.dir, "writes.txt");
  fs.writeFileSync(file, COUNT_WRITES);
  f.start(["--log"], { NODE_OPTIONS: `--require "${file.replace(/\\/g, "/")}"`, T3LISTEN_SAVE_GAP_MS: "100", ...env });
  const log = () => { try { return fs.readFileSync(path.join(f.dir, "listen.log"), "utf8"); } catch { return ""; } };
  await f.waitFor(() => /watching \d+ threads/.test(log()), 8000, "the listener to be ready");
  await sleep(2200);
  fs.writeFileSync(out, "");
  return { log, stopFile: path.join(f.dir, "stop"), saves: () => fs.readFileSync(out, "utf8").split("\n").filter((name) => name === "saved listen-state.json").length, writes: () => fs.readFileSync(out, "utf8").split("\n").filter(Boolean) };
}

test("disk, live: an idle listener writes nothing, an alert saves once, nine at once save at most once each, and a clean stop keeps the held log lines", async () => {
  const f = await startFake(); const ids = Array.from({ length: 10 }, (_, i) => `T${i}`);
  try {
    for (const id of ids) f.setThread(running(id), { runs: [runOf(id)], turnItems: [] });
    const disk = await countingListener(f);
    await sleep(1500); assert.deepEqual(disk.writes(), []);
    const finish = (id) => f.update(idle(id), { runs: [runOf(id, "completed")], turnItems: [reply(`${id}-r`)] });
    finish("T0"); await f.waitFor(() => f.posts.length === 1); await sleep(2300);
    assert.equal(disk.saves(), 1); assert.ok(!disk.writes().includes("listen.log"));
    ids.slice(1).forEach(finish); await f.waitFor(() => f.posts.length === 10);
    const saved = () => Object.values((f.state() || {}).finished || {});
    await f.waitFor(() => saved().length === 10 && saved().every((run) => !run.e), 8000, "every alert to be saved as delivered"); await sleep(500);
    assert.ok(disk.saves() <= 10, `${disk.saves()} saves`);
    assert.doesNotMatch(disk.log(), /sent thread\.finished/);
    fs.writeFileSync(disk.stopFile, ""); await f.waitFor(() => !fs.existsSync(path.join(f.dir, "listen.pid")), 5000, "the clean stop");
    assert.equal(disk.log().match(/sent thread\.finished/g).length, 10);
  } finally { await f.close(); }
});

test("disk, live: status asks the running listener, so last alive and the log are current though neither was written", async () => {
  const f = await startFake();
  try {
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    const disk = await countingListener(f);
    fs.writeFileSync(path.join(f.dir, "listen-alive"), String(Date.now() - 50 * 60000));
    const state = path.join(f.dir, "listen-state.json"); fs.writeFileSync(state, JSON.stringify({ ...f.state(), lastAlive: Date.now() - 50 * 60000 }));
    f.update(idle("A"), { runs: [runOf("A", "completed")], turnItems: [reply("A-r")] });
    await f.waitFor(() => f.posts.length === 1); await sleep(300);
    assert.doesNotMatch(disk.log(), /sent thread\.finished/);
    const { stdout } = await f.cli(["status"]);
    assert.match(stdout, /last alive: .+ \(under a minute ago;/); assert.match(stdout, /sent thread\.finished "Thread A"/);
    assert.ok(!checkIns(f).length);
  } finally { await f.close(); }
});

test("disk, live: a listener killed before its save sends the alert after the restart, with the same id", async () => {
  const f = await startFake();
  try {
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    const env = { T3LISTEN_SAVE_GAP_MS: "60000" };
    f.start([], env); await f.waitFor(() => f.count(/watching 1 threads/) === 1);
    f.setHookStatus(() => 503);
    f.update(idle("A"), { runs: [runOf("A", "completed")], turnItems: [reply("A-r")] });
    await f.waitFor(() => f.hits === 1); await f.stop();
    f.setHookStatus(() => 200); f.start([], env);
    await f.waitFor(() => f.posts.length === 1, 8000, "the alert after the restart");
    assert.equal(f.posts[0].runId, "A-r"); await sleep(500); assert.equal(f.posts.length, 1);
  } finally { await f.close(); }
});

test("small thread reads, live: a finish and a question on a long thread never load the whole thread", async () => {
  const f = await startFake(); f.setWindow(5);
  const old = { id: "old", ordinal: 0, status: "completed", startedAt: ago(900), completedAt: ago(800) };
  try {
    f.setThread(running("A"), { runs: [old, runOf("A")], turnItems: work("old", 40) });
    f.start(); await f.waitFor(() => f.count(/watching 1 threads/) === 1);
    f.update(running("A", { status: "waiting", pendingRuntimeRequest: { id: "q1" } }), { runs: [old, runOf("A", "waiting")], runtimeRequests: [{ id: "q1", kind: "user_input", status: "pending", createdAt: ago(1), responseCapability: { type: "live" } }],
      turnItems: [...work("old", 40), reply("A-r", "I need a choice."), { id: "card", type: "user_input_request", runId: "A-r", requestId: "q1", questions: [{ id: "q", header: "h", question: "Go?", options: [] }] }] });
    await f.waitFor(() => f.posts.length === 1);
    assert.equal(f.posts[0].questions[0].question, "Go?"); assert.equal(f.posts[0].context, "I need a choice.");
    f.update(idle("A"), { runs: [old, runOf("A", "completed")], turnItems: [...work("old", 40), ...work("A-r", 9), reply("A-r")], runtimeRequests: [{ id: "q1", kind: "user_input", status: "resolved", resolvedAt: ago(1), answers: { q: "yes" } }] });
    await f.waitFor(() => f.posts.length === 3);
    assert.equal(f.posts.find((e) => e.event === "thread.finished").lastReply, "Done.");
    assert.deepEqual(f.posts.find((e) => e.event === "request.resolved").answers, { q: "yes" });
    assert.ok(f.wholeReads("A") <= 1, "only the closed question outside the small read needs the whole thread");
  } finally { await f.close(); }
});

test("small thread reads, live: catch-up loads the whole thread when an ended run may be outside the small read", async () => {
  const f = await startFake(); f.setWindow(3);
  const run = (n, status, from, to) => ({ id: `r${n}`, ordinal: n, status, startedAt: ago(from), completedAt: to && ago(to) });
  try {
    f.setThread(running("A", { activeRunId: "r1", latestRunId: "r1" }), { runs: [run(1, "running", 60)], turnItems: [] });
    f.start(); await f.waitFor(() => f.count(/watching 1 threads/) === 1); await f.stop();
    f.setThread({ ...idle("A"), latestRunId: "r3" }, { runs: [run(1, "failed", 60, 3), run(2, "completed", 3, 2), run(3, "completed", 2, 1)],
      turnItems: [reply("r1", "Trying."), { id: "e", type: "error", runId: "r1", text: "It broke", startedAt: ago(3) }, ...work("r2", 5), reply("r2"), ...work("r3", 5), reply("r3")] });
    f.start(); await f.waitFor(() => f.posts.length === 3, 9000, "all three run ends");
    assert.equal(f.posts.find((e) => e.event === "thread.failed").error, "It broke");
    assert.ok(f.wholeReads("A") >= 1);
  } finally { await f.close(); }
});

test("small thread reads: what counts as holding a run's end or a stretch of time", () => {
  const since = Date.now() - 100e3, rows = (...items) => items.map((item) => ({ visibility: "local", item }));
  const run = (n, status, end) => ({ id: `r${n}`, ordinal: n, status, completedAt: end && ago(end) });
  const say = (n, at) => ({ ...reply(`r${n}`), startedAt: ago(at) }), cmd = (n, at) => ({ type: "command_execution", runId: `r${n}`, startedAt: ago(at) });
  const part = (runs, items) => ({ runs, turnItems: items, visibleTurnItems: rows(...items) });
  assert.ok(holdsRunEnd(part([run(2, "completed", 5)], [say(2, 6)]), run(2, "completed", 5)));
  assert.ok(!holdsRunEnd(part([run(2, "cancelled", 5)], [cmd(2, 6)]), run(2, "cancelled", 5)), "its reply may be earlier");
  assert.ok(holdsRunEnd(part([run(1, "completed", 50), run(2, "cancelled", 5)], [cmd(1, 60), cmd(2, 6)]), run(2, "cancelled", 5)), "the whole run is there and has no reply");
  assert.ok(!holdsRunEnd(part([run(2, "failed", 5)], [say(2, 6)]), run(2, "failed", 5)), "its error may be earlier");
  const both = [run(1, "completed", 200), run(2, "completed", 5)];
  assert.ok(holdsRunsSince(part(both, [say(1, 210), say(2, 6)]), since));
  assert.ok(!holdsRunsSince(part(both, [say(2, 6)]), since), "starts after the stretch does");
  assert.ok(!holdsRunsSince(part([run(1, "completed", 200), run(3, "completed", 5)], [say(1, 210), say(3, 6)]), since), "run 2 is missing");
  assert.ok(!holdsRunsSince({ runs: both, turnItems: [] }, since));
});

test("small thread reads: runs T3 leaves out or hides are noticed", () => {
  const runs = (...list) => ({ runs: list.map(([ordinal, status = "completed"]) => ({ id: `r${ordinal}`, ordinal, status })) });
  assert.ok(holdsEveryMessage(runs([4], [5], [6, "running"])));
  assert.ok(!holdsEveryMessage(runs([4], [6])));
  for (const status of ["queued", "rolled_back"]) assert.ok(!holdsEveryMessage(runs([4], [5, status])), status);
  const replied = (part) => ({ ...part, turnItems: [reply("r4")] });
  assert.ok(holdsLastReply(replied(runs([4], [5, "running"]))));
  assert.ok(!holdsLastReply(replied(runs([4], [5, "rolled_back"]))) && !holdsLastReply(replied(runs([4], [6, "running"]))) && !holdsLastReply(runs([4])));
  assert.ok(holdsRunsAfter(runs([1], [4], [5, "queued"]), { ordinal: 4 }));
  assert.ok(!holdsRunsAfter(runs([4], [6, "queued"]), { ordinal: 4 }), "run 5 ended without saying anything");
});

test("small thread reads: the last run's files and turn number need the whole last run, or its checkpoint", () => {
  const started = (n, status = "completed") => ({ id: `r${n}`, ordinal: n, status, startedAt: ago(9) }), row = (n) => ({ visibility: "local", item: { type: "file_change", runId: `r${n}` } }), settled = (r) => r.status === "completed";
  assert.ok(holdsLastStartedRun({ runs: [started(4), started(5)], visibleTurnItems: [row(4), row(5)] }));
  assert.ok(!holdsLastStartedRun({ runs: [started(5)], visibleTurnItems: [row(5)] }), "its first files may be earlier");
  assert.ok(!holdsLastStartedRun({ runs: [started(4), started(5), { id: "r7", ordinal: 7, status: "queued" }], visibleTurnItems: [row(4), row(5)] }), "run 6 is missing");
  assert.ok(!holdsLastStartedRun({ runs: [started(4), started(5, "rolled_back")], visibleTurnItems: [row(4)] }), "T3 hides its files");
  const saved = (n) => ({ runId: `r${n}`, appRunOrdinal: n, status: "ready" });
  assert.ok(holdsLastTurnCount({ runs: [started(5), started(6, "running")], checkpoints: [saved(5)] }, settled));
  assert.ok(!holdsLastTurnCount({ runs: [started(5), started(6)], checkpoints: [saved(5)] }, settled));
  assert.ok(!holdsLastTurnCount({ runs: [started(6, "running")], checkpoints: [saved(5)] }, settled));
});

test("small thread reads: t3ctl lists the last run's files the same way from the small read as from the whole thread", async () => {
  const seen = [], change = (runId, n) => ({ type: "file_change", runId, fileName: `${runId}-${n}.txt` }), shell = () => ({ projects: [], threads: [{ ...idle("th1"), projectId: "p", updatedAt: ago(1) }] });
  const projection = () => ({ runs: [1, 2].map((n) => ({ id: `r${n}`, ordinal: n, status: "completed", startedAt: ago(9), completedAt: ago(8) })), runtimeRequests: [], checkpoints: [], turnItems: [change("r1", 1), change("r1", 2), change("r2", 1), change("r2", 2)] });
  const files = async (window) => { const f = await fakeT3({ shell, projection, window, onRead: (kind) => seen.push(kind) }); try { return (await f.run("files", "--thread", "th1", "--last-turn", "--copy", "no")).out; } finally { f.close(); } };
  const [small, whole] = [await files(3), await files(1)];
  assert.equal(small, whole); assert.match(small, /r2-1\.txt[\s\S]*r2-2\.txt/); assert.doesNotMatch(small, /r1-/);
  assert.deepEqual(seen, ["latest", "latest", "whole"]);
});

test("small thread reads: t3ctl read shows a prompt that still waits in the queue, which the small read hides", async () => {
  const f = await fakeT3({ shell: () => ({ projects: [], threads: [{ ...idle("th1"), projectId: "p", updatedAt: ago(1) }] }), window: 9,
    projection: () => ({ runs: [runOf("th1", "completed"), { id: "q", ordinal: 2, status: "queued" }], runtimeRequests: [], turnItems: [reply("th1-r", "Old answer."), { type: "user_message", runId: "q", text: "Do this next." }] }), onRead: () => {} });
  try { assert.match((await f.run("read", "--thread", "th1", "--last", "1")).out, /Do this next\./); } finally { f.close(); }
});

test("t3ctl read leaves out a prompt cancelled before it was sent, however much of the thread it reads", async () => {
  const projection = () => ({ runs: [runOf("th1", "completed"), { id: "c", ordinal: 2, status: "cancelled" }], runtimeRequests: [], turnItems: [reply("th1-r", "Old answer."), { type: "user_message", runId: "c", text: "Never mind." }] });
  for (const window of [9, null]) {
    const f = await fakeT3({ shell: () => ({ projects: [], threads: [{ ...idle("th1"), projectId: "p", updatedAt: ago(1) }] }), projection, ...(window ? { window } : {}) });
    try { const { out } = await f.run("read", "--thread", "th1", "--last", "2"); assert.match(out, /Old answer\./); assert.doesNotMatch(out, /Never mind/); } finally { f.close(); }
  }
});

test("disk, live: an alert a slow webhook took is saved as sent within moments, so a kill doesn't repeat it", async () => {
  const f = await startFake(), env = { T3LISTEN_SAVE_GAP_MS: "100" };
  try {
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    f.start([], env); await f.waitFor(() => f.count(/watching 1 threads/) === 1); await sleep(200);
    f.setHookStatus(() => ({ status: 200, delayMs: 350 }));
    f.update(idle("A"), { runs: [runOf("A", "completed")], turnItems: [reply("A-r")] });
    await f.waitFor(() => /sent thread\.finished/.test(f.out)); await sleep(500); await f.crash();
    f.start([], env); await f.waitFor(() => f.count(/watching 1 threads/) === 2); await sleep(1000);
    assert.equal(f.posts.length, 1);
  } finally { await f.close(); }
});

test("disk, live: a finish refused with 401 is still counted after a kill", async () => {
  const f = await startFake(), env = { T3LISTEN_SAVE_GAP_MS: "60000" };
  try {
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    f.start([], env); await f.waitFor(() => f.count(/watching 1 threads/) === 1); await sleep(200);
    f.setHookStatus(() => 401);
    f.update(idle("A"), { runs: [runOf("A", "completed")], turnItems: [reply("A-r")] });
    await f.waitFor(() => /combined into the next/.test(f.out)); await sleep(250); await f.crash();
    assert.equal(f.state().missed.count, 1);
  } finally { await f.close(); }
});

test("disk, live: a second bot hears that its question closed, also when the listener was killed right after it was sent", async () => {
  const f = await startFake(), env = { T3LISTEN_SAVE_GAP_MS: "60000" }, team = await f.addHook();
  try {
    f.writeConfig({ main: { skip: [{ projects: ["p1"] }] }, bots: { team: { url: team.url, only: [{ projects: ["p1"] }] } } });
    const asked = (status) => ({ runs: [runOf("A", "waiting")], runtimeRequests: [{ id: "q1", kind: "user_input", status, createdAt: ago(1), ...(status === "resolved" ? { resolvedAt: ago(0) } : {}), responseCapability: { type: "live" } }],
      turnItems: [reply("A-r", "Pick one."), { id: "card", type: "user_input_request", runId: "A-r", requestId: "q1", questions: [{ id: "q", header: "h", question: "Go?", options: [] }] }] });
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    f.start([], env); await f.waitFor(() => f.count(/watching 1 threads/) === 1);
    f.update(running("A", { status: "waiting", pendingRuntimeRequest: { id: "q1" } }), asked("pending"));
    await f.waitFor(() => /sent request\.opened/.test(f.out)); await sleep(250); await f.crash();
    f.setThread(running("A"), asked("resolved")); f.start([], env);
    await f.waitFor(() => team.posts.length === 2, 8000, "the answer"); assert.deepEqual(team.posts.map((e) => e.event), ["request.opened", "request.resolved"]);
  } finally { await f.close(); }
});

test("small thread reads, live: an older question gets the text before it, not newer text", async () => {
  const f = await startFake(); f.setWindow(3);
  try {
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    f.start(); await f.waitFor(() => f.count(/watching 1 threads/) === 1); f.setHookStatus(() => 503);
    f.update(running("A", { status: "waiting", pendingRuntimeRequest: { id: "q1" } }), { runs: [runOf("A", "waiting")], runtimeRequests: [{ id: "q1", kind: "user_input", status: "pending", createdAt: ago(1), responseCapability: { type: "live" } }],
      turnItems: [reply("A-r", "Billing needs a choice."), { id: "card", type: "user_input_request", runId: "A-r", requestId: "q1", questions: [{ id: "q", header: "h", question: "Go?", options: [] }] }, ...work("A-r", 4), { ...reply("A-r", "Staging is up."), id: "later" }] });
    await f.waitFor(() => f.hits === 1); await sleep(100); await f.crash();
    f.setHookStatus(() => 200); f.start();
    await f.waitFor(() => f.posts.length === 1); assert.equal(f.posts[0].context, "Billing needs a choice.");
  } finally { await f.close(); }
});

test("disk, live: a refused alert survives a kill, also when the thread has started its next run", async () => {
  const f = await startFake(), env = { T3LISTEN_SAVE_GAP_MS: "60000" };
  try {
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    f.start([], env); await f.waitFor(() => f.count(/watching 1 threads/) === 1);
    f.setHookStatus(() => 503);
    f.update(idle("A"), { runs: [runOf("A", "completed")], turnItems: [reply("A-r")] });
    await f.waitFor(() => /webhook answered HTTP 503/.test(f.out)); await sleep(250); await f.crash();
    f.setThread(running("A", { activeRunId: "next", latestRunId: "next" }), { runs: [runOf("A", "completed"), { id: "next", ordinal: 2, status: "running", startedAt: ago(0) }], turnItems: [reply("A-r")] });
    f.setHookStatus(() => 200); f.start([], env);
    await f.waitFor(() => f.posts.length === 1, 8000, "the alert after the restart"); assert.equal(f.posts[0].runId, "A-r");
  } finally { await f.close(); }
});

test("disk, live: status clears a leftover check-in, and says so when the listener doesn't answer", async () => {
  const f = await startFake(), checkIn = path.join(f.dir, `listen-check-in-${require("node:crypto").randomUUID()}`), notes = path.join(f.dir, "listen-check-in-notes.txt");
  try {
    f.setThread(running("A"), { runs: [runOf("A")], turnItems: [] });
    const disk = await countingListener(f), alive = path.join(f.dir, "listen-alive");
    f.update(running("A", { title: "Renamed" })); await sleep(200);
    fs.writeFileSync(notes, "mine"); fs.writeFileSync(path.join(f.dir, "mute"), ""); fs.writeFileSync(checkIn, "");
    assert.match((await f.cli(["status"])).stdout, /last saved time, up to an hour old: the listener didn't answer/);
    fs.rmSync(path.join(f.dir, "mute")); fs.writeFileSync(checkIn, "");
    assert.match((await f.cli(["status"])).stdout, /\(under a minute ago; the last message from T3\)/);
    assert.deepEqual(checkIns(f), [path.basename(notes)]); assert.ok(fs.existsSync(alive) && disk.log());
    fs.writeFileSync(path.join(f.dir, "mute"), "");
    const [first, second] = await Promise.all([f.cli(["status"]), sleep(300).then(() => f.cli(["status"]))]);
    for (const { stdout } of [first, second]) assert.match(stdout, /didn't answer/, "one check giving up is no answer to the other");
  } finally { await f.close(); }
});

test("small thread reads: a missing route, a page instead of JSON and a part that isn't enough all mean the whole thread is needed", async () => {
  const answer = (ok, body) => async () => ({ ok, json: async () => { if (body === undefined) throw new Error("not JSON"); return body; } });
  assert.equal(await recentThread(answer(false), "a", () => true), null);
  assert.equal(await recentThread(answer(true), "a", () => true), null);
  assert.equal(await recentThread(answer(true, { projection: { n: 1 }, hasMoreHistory: true }), "a", () => false), null);
  assert.equal(await recentThread(answer(true, { projection: { n: 1 }, hasMoreHistory: false }), "a", () => false), null, "T3 also leaves out rows when there is no more history");
  assert.deepEqual(await recentThread(answer(true, { projection: { n: 1 }, hasMoreHistory: true }), "a", () => true), { n: 1 });
});

test("small thread reads: t3ctl reads the latest part, and the whole thread only when more messages are asked for", async () => {
  const seen = [], items = Array.from({ length: 9 }, (_, i) => ({ type: "assistant_message", runId: "r", text: `m${i}` }));
  const f = await fakeT3({ shell: () => ({ projects: [], threads: [{ ...idle("th1"), projectId: "p", updatedAt: ago(1) }] }), window: 3,
    projection: () => ({ runs: [{ id: "r", ordinal: 1, status: "completed" }], runtimeRequests: [], turnItems: items }), onRead: (kind) => seen.push(kind) });
  try {
    for (const cmd of [["pending"], ["status"], ["read", "--last", "3"], ["watch"]]) assert.equal((await f.run(cmd[0], "--thread", "th1", ...cmd.slice(1))).code, 0, cmd[0]);
    assert.ok(seen.length === 4 && seen.every((kind) => kind === "latest"), seen.join());
    const more = await f.run("read", "--thread", "th1", "--last", "5");
    assert.match(more.out, /m4[\s\S]*m8/); assert.deepEqual(seen.slice(4), ["latest", "whole"]);
  } finally { f.close(); }
});
