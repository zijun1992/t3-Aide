const { describe, test: rawTest } = require("node:test");
const suite = [];
const test = (...a) => suite.push(a);
const assert = require("node:assert/strict");
const fs = require("node:fs"), path = require("node:path");
const { startFake, sleep } = require("./fake-t3");

const isoNow = () => new Date().toISOString();
const isoAgo = (min) => new Date(Date.now() - min * 60000).toISOString();
const thread = (id, status, extra = {}) => ({ id, title: `Thread ${id}`, status, activeRunId: status === "running" ? `${id}1` : null, latestRunId: `${id}1`, projectId: "p1", ...extra });
const run = (id, status, extra = {}) => ({ id, status, startedAt: "2026-11-07T04:00:00Z", ...(status === "running" ? {} : { completedAt: isoNow() }), ...extra });
const runs = (...list) => ({ runs: list, turnItems: [] });
const question = (id) => ({ id, kind: "user_input", status: "pending", createdAt: isoNow(), responseCapability: { type: "resumable" } });
const asking = (id, requestId) => thread(id, "running", { pendingRuntimeRequest: { id: requestId } });
const askingData = (id, requestId) => ({ runs: [run(`${id}1`, "running")], runtimeRequests: [question(requestId)], turnItems: [{ type: "user_input_request", requestId, questions: [{ id: "q", question: "Go?", options: [{ label: "Yes" }] }] }] });
const answered = (id, requestId) => ({ runs: [run(`${id}1`, "running")], runtimeRequests: [{ ...question(requestId), status: "resolved", resolvedAt: isoNow() }], turnItems: [] });
const events = (posts) => posts.map((e) => `${e.event}:${e.requestId || e.runId || ""}`);
const FAST = { T3LISTEN_RETRY_MS: "250", T3LISTEN_DOWN_FIRST_MS: "100", T3LISTEN_DOWN_RETRY_MS: "250", T3LISTEN_LAG_MS: "250", T3LISTEN_LAG_STEP_MS: "50", T3LISTEN_FLUSH_MS: "100" };

async function finish(f, id, status = "failed", extra = {}) {
  f.update(thread(id, "running", extra), runs(run(`${id}1`, "running"))); await sleep(120);
  f.update(thread(id, status === "completed" ? "idle" : status, extra), runs(run(`${id}1`, status)));
}
async function withListener(config, body, env = FAST) {
  const f = await startFake(config);
  const boot = async (count = f.count(/watching \d+ threads/)) => { f.start([], env); await f.waitFor(() => f.count(/watching \d+ threads/) > count, 12000, "the first snapshot"); };
  try { await body(f, boot); } finally { await f.close(); }
}

test("a webhook that no longer exists gets one try, then silence, also after a restart", () => withListener({}, async (f, boot) => {
  f.setHookStatus(() => 404);
  await boot();
  for (const id of ["A", "B", "C", "D", "E"]) await finish(f, id);
  await sleep(2500);
  assert.equal(f.hits, 1, "five failures and ten retry rounds cost one post");
  await f.stop(); await boot(); await sleep(1500);
  assert.equal(f.hits, 1, "a restart does not start over");
  const status = await f.cli(["status"]);
  assert.match(status.stdout, /webhook refused: main answers HTTP 404/);
}));

test("what a refused webhook missed arrives once its URL is fixed", () => withListener({}, async (f, boot) => {
  const fixed = await f.addHook();
  f.setHookStatus(() => 410);
  await boot();
  await finish(f, "A"); await finish(f, "B");
  await f.waitFor(() => f.hits === 1, 5000, "the refused post"); await sleep(300);
  f.writeConfig({ url: fixed.url });
  await f.waitFor(() => fixed.posts.length === 2, 8000, "both failures at the new URL");
  assert.deepEqual(events(fixed.posts).sort(), ["thread.failed:A1", "thread.failed:B1"]);
}));

test("one event a firewall forbids does not silence the others", () => withListener({}, async (f, boot) => {
  f.setHookStatus((e) => (e.runId === "A1" ? 403 : 200));
  await boot();
  await finish(f, "A"); await f.waitFor(() => f.hits >= 1, 5000, "the forbidden post");
  await finish(f, "B"); await finish(f, "C");
  await f.waitFor(() => f.posts.length === 2, 5000, "the other failures");
}));

test("two events a firewall forbids do not hold back what the webhook accepts", () => withListener({}, async (f, boot) => {
  f.setHookStatus((e) => (["A1", "B1"].includes(e.runId) ? 403 : 200));
  await boot();
  await finish(f, "A"); await finish(f, "B");
  await f.waitFor(() => f.hits >= 2, 5000, "both forbidden posts");
  await finish(f, "C", "completed");
  await f.waitFor(() => f.posts.some((e) => e.event === "thread.missed.summary"), 6000, "the finish, in the summary");
  await finish(f, "D", "completed");
  await f.waitFor(() => events(f.posts).includes("thread.finished:D1"), 6000, "the next finish, on its own");
}, { ...FAST, T3LISTEN_REFUSED_PAUSE_MS: "500" }));

test("a new webhook is not paused by an answer from the one it replaced", () => withListener({}, async (f, boot) => {
  const fixed = await f.addHook();
  f.setHookStatus(() => ({ status: 404, delayMs: 1500 }));
  await boot();
  await finish(f, "A"); await f.waitFor(() => f.hits === 1, 5000, "the post to the old webhook");
  f.writeConfig({ url: fixed.url });
  await f.waitFor(() => /webhooks and subscriptions reloaded/.test(f.out), 5000, "the reload");
  await f.waitFor(() => events(fixed.posts).includes("thread.failed:A1"), 6000, "the failure at the new webhook");
}));

test("a new webhook is not treated as down because the one it replaced failed late", () => withListener({}, async (f, boot) => {
  const fixed = await f.addHook();
  f.setHookStatus(() => ({ status: 503, delayMs: 1200 }));
  await boot();
  await finish(f, "A"); await f.waitFor(() => f.hits === 1, 5000, "the post to the old webhook");
  f.writeConfig({ url: fixed.url });
  await f.waitFor(() => /webhook answered HTTP 503/.test(f.out), 5000, "the old webhook's answer");
  await finish(f, "B");
  await f.waitFor(() => events(fixed.posts).includes("thread.failed:B1"), 3000, "the next failure at the new webhook");
}, { ...FAST, T3LISTEN_RETRY_MS: "60000", T3LISTEN_DOWN_FIRST_MS: "60000" }));

test("the main bot is told once when another bot's webhook is gone", () => withListener({}, async (f, boot) => {
  const team = await f.addHook(); team.status = () => 404;
  f.writeConfig({ bots: { team: { url: team.url, only: [{ events: ["failed"] }] } } });
  await boot();
  await finish(f, "A");
  await f.waitFor(() => f.posts.some((e) => e.event === "listener.unhealthy"), 8000, "the alert");
  await sleep(600);
  const alerts = f.posts.filter((e) => e.event === "listener.unhealthy");
  assert.equal(alerts.length, 1);
  assert.equal(alerts[0].reason, "webhook-refused");
  assert.match(alerts[0].text, /bot "team" answers HTTP 404/);
}, { ...FAST, T3LISTEN_REFUSED_PAUSE_MS: "100" }));

test("one event the webhook fails on does not hold back a question behind it", () => withListener({}, async (f, boot) => {
  f.setHookStatus((e) => (e.runId === "A1" ? 500 : 200));
  await boot();
  await finish(f, "A"); await f.waitFor(() => f.hits >= 1, 5000, "the failing post");
  f.update(asking("Q", "q1"), askingData("Q", "q1"));
  await f.waitFor(() => events(f.posts).includes("request.opened:q1"), 6000, "the question");
}));

test("a bot never hears about the close of a question it was not shown", () => withListener({}, async (f, boot) => {
  const team = await f.addHook(); let down = true; team.status = () => (down ? 500 : 200);
  f.writeConfig({ bots: { team: { url: team.url, only: [{ events: ["questions"] }] } } });
  await boot();
  f.update(asking("Q", "q1"), askingData("Q", "q1"));
  await f.waitFor(() => f.posts.length === 1 && team.hits >= 1, 5000, "the question at the main bot");
  f.update(thread("Q", "running"), answered("Q", "q1"));
  await f.waitFor(() => f.posts.length === 2, 5000, "the close at the main bot");
  down = false; await sleep(1500);
  assert.deepEqual(events(team.posts), []);
}));

test("a bot that refused a question once does not hear that it closed", () => withListener({}, async (f, boot) => {
  const team = await f.addHook(); team.status = (e) => (e.event === "request.opened" ? 403 : 200);
  f.writeConfig({ bots: { team: { url: team.url, only: [{ events: ["questions"] }] } } });
  await boot();
  f.update(asking("Q", "q1"), askingData("Q", "q1"));
  await f.waitFor(() => f.posts.length === 1 && team.hits === 1, 5000, "the question");
  f.update(thread("Q", "running"), answered("Q", "q1"));
  await f.waitFor(() => f.posts.length === 2, 5000, "the close at the main bot"); await sleep(600);
  assert.deepEqual(events(team.posts), []);
}, { ...FAST, T3LISTEN_RETRY_MS: "60000" }));

test("a close stays quiet after every try to send its question was refused", () => withListener({}, async (f, boot) => {
  const team = await f.addHook(); const refuse = (e) => (e.event === "request.opened" ? 400 : 200);
  team.status = refuse; f.setHookStatus(refuse);
  f.writeConfig({ bots: { team: { url: team.url, only: [{ events: ["questions"] }] } } });
  await boot();
  f.update(asking("Q", "q1"), askingData("Q", "q1"));
  await f.waitFor(() => f.count(/giving up on request\.opened/) === 2, 9000, "both bots to give up");
  f.update(thread("Q", "running"), answered("Q", "q1")); await sleep(900);
  assert.deepEqual([events(f.posts), events(team.posts)], [[], []]);
}, { ...FAST, T3LISTEN_RETRY_MS: "60" }));

test("a close stays quiet for a bot that refused every try, also when the listener restarts before the answer", () => withListener({}, async (f, boot) => {
  const team = await f.addHook(); const refuse = (e) => (e.event === "request.opened" ? 400 : 200);
  team.status = refuse; f.setHookStatus(refuse);
  f.writeConfig({ bots: { team: { url: team.url, only: [{ events: ["questions"] }] } } });
  await boot();
  f.update(asking("Q", "q1"), askingData("Q", "q1"));
  await f.waitFor(() => f.count(/giving up on request\.opened/) === 2, 9000, "both bots to give up"); await f.stop();
  f.setHookStatus(() => 200);
  await boot();
  await f.waitFor(() => events(f.posts).includes("request.opened:q1"), 5000, "the question at the main bot");
  f.update(thread("Q", "running"), answered("Q", "q1"));
  await f.waitFor(() => events(f.posts).includes("request.resolved:q1"), 5000, "the close at the main bot"); await sleep(500);
  assert.deepEqual(events(team.posts), []);
}, { ...FAST, T3LISTEN_RETRY_MS: "60" }));

for (const [name, firstTry, expected] of [["refused every try", 400, []], ["may have got it on a try that timed out", 504, ["request.resolved:q1"]]]) {
  test(`a question answered during the last try at a bot that ${name} closes there only if it may have arrived`, () => withListener({}, async (f, boot) => {
    const team = await f.addHook(); let tries = 0;
    team.status = (e) => (e.event !== "request.opened" ? 200 : ++tries === 1 ? firstTry : { status: 400, delayMs: tries === 11 ? 1500 : 0 });
    f.writeConfig({ bots: { team: { url: team.url, only: [{ events: ["questions"] }] } } });
    await boot();
    f.update(asking("Q", "q1"), askingData("Q", "q1"));
    await f.waitFor(() => tries === 11, 9000, "the last try");
    f.update(thread("Q", "running"), answered("Q", "q1"));
    await f.waitFor(() => /giving up on request\.opened/.test(f.out), 5000, "the bot to give up"); await sleep(600);
    assert.deepEqual([events(f.posts), events(team.posts)], [["request.opened:q1", "request.resolved:q1"], expected]);
  }, { ...FAST, T3LISTEN_RETRY_MS: "60" }));
}

for (const name of ["main", "team"]) {
  test(`a question answered while the ${name} bot retries something else before it is never shown or closed there`, () => withListener({}, async (f, boot) => {
    const team = await f.addHook(), [hook, setStatus] = name === "team" ? [team, (answer) => { team.status = answer; }] : [f, f.setHookStatus];
    if (name === "team") f.writeConfig({ bots: { team: { url: team.url, only: [{ events: ["questions", "failed"] }] } } });
    setStatus(() => 500); await boot();
    await finish(f, "A"); await f.waitFor(() => hook.hits === 1, 5000, "the first try");
    setStatus((e) => (e.runId === "A1" ? { status: 200, delayMs: 1500 } : 200));
    f.update(asking("Q", "q1"), askingData("Q", "q1"));
    await f.waitFor(() => hook.posts.length === 1, 6000, "the failure, being retried");
    f.update(thread("Q", "running"), answered("Q", "q1")); await sleep(2500);
    assert.deepEqual(events(hook.posts), ["thread.failed:A1"]);
  }, { ...FAST, T3LISTEN_DOWN_FIRST_MS: "1200", T3LISTEN_RETRY_MS: "60000" }));
}

test("after a restart, a question that never arrived closes quietly", () => withListener({}, async (f, boot) => {
  const fixed = await f.addHook(); f.setHookStatus(() => 404);
  await boot();
  f.update(asking("Q", "q1"), askingData("Q", "q1"));
  await f.waitFor(() => f.hits === 1, 5000, "the refused question"); await sleep(200); await f.stop();
  f.setThread(thread("Q", "running"), answered("Q", "q1")); f.writeConfig({ url: fixed.url });
  await boot(); await sleep(1000);
  assert.deepEqual(events(fixed.posts), []);
}));

test("a question that may have arrived before its try timed out still gets its close", () => withListener({}, async (f, boot) => {
  f.setHookStatus((e) => (e.event === "request.opened" ? 504 : 200));
  await boot();
  f.update(asking("Q", "q1"), askingData("Q", "q1"));
  await f.waitFor(() => f.hits === 1, 5000, "the question"); await sleep(200); await f.stop();
  f.setThread(thread("Q", "running"), answered("Q", "q1"));
  await boot();
  await f.waitFor(() => events(f.posts).includes("request.resolved:q1"), 5000, "the close");
}));

test("a failure T3 has not written down yet is reported as itself, not as the thread's previous result", () => withListener({}, async (f, boot) => {
  await boot();
  const old = run("A0", "completed", { ordinal: 1 });
  f.update(thread("A", "running"), runs(old, run("A1", "running", { ordinal: 2 }))); await sleep(150);
  f.update(thread("A", "failed"), runs(old)); await sleep(600);
  assert.deepEqual(events(f.posts), [], "nothing is guessed while the run is missing");
  f.setThread(thread("A", "failed"), runs(old, run("A1", "failed", { ordinal: 2 })));
  await f.waitFor(() => f.posts.length === 1, 9000, "the failure");
  assert.deepEqual(events(f.posts), ["thread.failed:A1"]);
}));

test("a run T3 still shows as running is reported once it has really ended", () => withListener({}, async (f, boot) => {
  await boot();
  const old = run("A0", "completed", { ordinal: 1 }), lagging = run("A1", "running", { ordinal: 2 });
  f.update(thread("A", "running"), runs(old, lagging)); await sleep(150);
  f.update(thread("A", "failed"), runs(old, lagging));
  f.update(thread("B", "running"), runs(run("B1", "running"))); await sleep(150);
  f.update(thread("B", "running", { activeRunId: "B2", latestRunId: "B2" }), runs(run("B1", "running"))); await sleep(600);
  assert.deepEqual(events(f.posts), [], "nothing is guessed while the runs look unfinished");
  f.setThread(thread("A", "failed"), runs(old, run("A1", "failed", { ordinal: 2 })));
  f.setThread(thread("B", "running", { activeRunId: "B2", latestRunId: "B2" }), runs(run("B1", "failed"), run("B2", "running")));
  await f.waitFor(() => f.posts.length === 2, 9000, "both failures");
  assert.deepEqual(f.posts.map((e) => `${e.runId}:${e.status}`).sort(), ["A1:failed", "B1:failed"]);
}));

test("a run T3 still shows as waiting is reported once it has really ended", () => withListener({}, async (f, boot) => {
  await boot();
  for (const [id, status] of [["A", "idle"], ["B", "failed"]]) {
    const waiting = run(`${id}1`, "waiting", { completedAt: null });
    f.update(thread(id, "running"), runs(run(`${id}1`, "running"))); await sleep(120);
    f.update(thread(id, "waiting", { activityRunStatus: "waiting" }), runs(waiting)); await sleep(120);
    f.update(thread(id, status), runs(waiting));
  }
  await sleep(600);
  assert.deepEqual(events(f.posts), [], "nothing is guessed while the runs look unfinished");
  f.setThread(thread("A", "idle"), runs(run("A1", "completed"))); f.setThread(thread("B", "failed"), runs(run("B1", "failed")));
  await f.waitFor(() => f.posts.length === 2, 6000, "both ends");
  assert.deepEqual(f.posts.map((e) => `${e.event}:${e.status}`).sort(), ["thread.failed:failed", "thread.finished:completed"]);
}));

test("a run whose queued message started next stays quiet after a hard stop", () => withListener({}, async (f, boot) => {
  await boot();
  f.update(thread("A", "running", { activeRunId: "A1", latestRunId: "A1" }), runs(run("A1", "running", { ordinal: 1 }))); await sleep(150);
  const second = (status) => runs(run("A1", "completed", { ordinal: 1 }), run("A2", status, { ordinal: 2 }));
  f.update(thread("A", "running", { activeRunId: "A2", latestRunId: "A2" }), second("running")); await sleep(350);
  await f.crash();
  fs.writeFileSync(path.join(f.dir, "listen-state.json"), JSON.stringify({ ...f.state(), lastAlive: Date.now() - 50 * 60000 })); fs.rmSync(path.join(f.dir, "listen-alive"), { force: true });
  f.setThread(thread("A", "idle", { activeRunId: null, latestRunId: "A2" }), second("completed"));
  await boot(); await f.waitFor(() => f.posts.length >= 1, 6000, "the second finish"); await sleep(500);
  assert.deepEqual(events(f.posts), ["thread.finished:A2"]);
}, { ...FAST, T3LISTEN_SAVE_GAP_MS: "100" }));

test("a run T3 rolled back is over, live and after a restart", () => withListener({}, async (f, boot) => {
  await boot();
  f.update(thread("A", "running"), runs(run("A1", "running"))); await sleep(150);
  f.update(thread("A", "rolled_back"), runs(run("A1", "rolled_back"))); await sleep(900);
  assert.equal(f.wholeReads("A"), 1, "one look is enough"); await f.stop(); await boot(); await sleep(700);
  assert.deepEqual([f.wholeReads("A"), f.state().unread, events(f.posts)], [2, {}, []]);
}));

test("catch-up reads a thread once when its newest message is still waiting to start", () => withListener({}, async (f, boot) => {
  await boot(); await f.stop();
  fs.writeFileSync(path.join(f.dir, "listen-state.json"), JSON.stringify({ ...f.state(), lastAlive: Date.now() - 20 * 60000 })); fs.rmSync(path.join(f.dir, "listen-alive"), { force: true });
  f.setThread(thread("A", "idle", { updatedAt: isoAgo(10) }), runs(run("A1", "queued", { startedAt: null, completedAt: null })));
  await boot(); await sleep(900);
  assert.deepEqual([f.wholeReads("A"), f.state().unread], [1, {}]);
}));

test("a run that stays unfinished in T3's data for every look is reported after a restart, with its own reply", () => withListener({}, async (f, boot) => {
  await boot();
  const reply = { type: "assistant_message", runId: "A0", text: "The earlier answer." };
  const data = (status) => ({ runs: [run("A0", "completed", { ordinal: 1, completedAt: isoAgo(60) }), run("A1", status, { ordinal: 2 })], turnItems: [reply] });
  f.update(thread("A", "running"), data("running")); await sleep(120);
  f.update(thread("A", "failed", { updatedAt: isoAgo(5) }), data("running"));
  await f.waitFor(() => /run end in "Thread A" not reported/.test(f.out), 9000, "the last look");
  assert.deepEqual(events(f.posts), [], "a guess is never sent"); await f.stop();
  f.setThread(thread("A", "failed", { updatedAt: isoAgo(5) }), data("failed"));
  await boot();
  await f.waitFor(() => f.posts.length === 1, 5000, "the failure");
  assert.deepEqual([f.posts[0].runId, f.posts[0].status, f.posts[0].lastReply], ["A1", "failed", null]);
}, { ...FAST, T3LISTEN_LAG_MS: "8", T3LISTEN_LAG_STEP_MS: "4" }));

test("an unfinished run is still looked for after a restart when its thread has moved on to another run", () => withListener({}, async (f, boot) => {
  await boot();
  const shell = thread("B", "running", { activeRunId: "B2", latestRunId: "B2", updatedAt: isoAgo(5) }), data = (status) => runs(run("B1", status, { ordinal: 1 }), run("B2", "running", { ordinal: 2 }));
  f.update(thread("B", "running"), runs(run("B1", "running", { ordinal: 1 }))); await sleep(120);
  f.update(shell, data("running")); await f.waitFor(() => f.reads("B") >= 2, 5000, "the first looks"); await f.stop();
  await boot(); const reads = f.reads("B");
  await f.waitFor(() => f.reads("B") > reads, 5000, "another look");
  f.setThread(shell, data("failed"));
  await f.waitFor(() => f.posts.length === 1, 5000, "the failure");
  assert.deepEqual(events(f.posts), ["thread.failed:B1"]);
}));

for (const [name, readable] of [["T3 still shows as running", true], ["T3 can't return", false]]) {
  test(`a missed failure ${name} is not forgotten when the thread starts another run and the listener restarts`, () => withListener({}, async (f, boot) => {
    await boot(); await f.stop();
    fs.writeFileSync(path.join(f.dir, "listen-state.json"), JSON.stringify({ ...f.state(), lastAlive: Date.now() - 20 * 60000 })); fs.rmSync(path.join(f.dir, "listen-alive"), { force: true });
    const b1 = (status) => run("B1", status, { ordinal: 1, ...(status === "failed" ? { completedAt: isoAgo(10) } : {}) }), b2 = run("B2", "running", { ordinal: 2 });
    f.setThread(thread("B", "failed", { updatedAt: isoAgo(10) }), runs(b1("running"))); if (!readable) f.setReadStatus(() => 500);
    await boot(); await f.stop(); f.setReadStatus(() => 200);
    f.setThread(thread("B", "running", { activeRunId: "B2", latestRunId: "B2" }), runs(b1("running"), b2));
    await boot(); await sleep(150);
    f.setThread(thread("B", "running", { activeRunId: "B2", latestRunId: "B2" }), runs(b1("failed"), b2));
    await f.waitFor(() => events(f.posts).includes("thread.failed:B1"), 5000, "the failure");
  }));
}

test("a long search for a missed failure does not repeat one that was already sent", () => withListener({}, async (f, boot) => {
  await boot(); await finish(f, "A"); await f.waitFor(() => f.posts.length === 1, 5000, "the first failure"); await sleep(200); await f.stop();
  const hours = (n) => Date.now() - n * 36e5, state = f.state();
  state.finished.A1.at = hours(8); state.lastAlive = Date.now() - 60000; state.unread = { A: { from: hours(9), unseenRuns: ["A2"], wholeWindow: false } };
  fs.writeFileSync(path.join(f.dir, "listen-state.json"), JSON.stringify(state)); fs.rmSync(path.join(f.dir, "listen-alive"), { force: true });
  const failed = (id, ordinal, ago) => run(id, "failed", { ordinal, completedAt: isoAgo(ago * 60) });
  f.setThread(thread("A", "failed", { latestRunId: "A2", updatedAt: isoAgo(60) }), runs(failed("A1", 1, 8), failed("A2", 2, 7)));
  await boot(); await f.waitFor(() => f.posts.length >= 2, 5000, "the missed failure"); await sleep(400);
  assert.deepEqual(events(f.posts), ["thread.failed:A1", "thread.failed:A2"]);
}));

test("a live failure T3 can't return yet survives a restart", () => withListener({}, async (f, boot) => {
  await boot();
  f.update(thread("A", "running"), runs(run("A1", "running"))); await sleep(150);
  f.setReadStatus(() => 500);
  const failed = [thread("A", "failed", { updatedAt: isoAgo(4) }), runs(run("A1", "failed", { completedAt: isoNow() }))];
  f.update(...failed);
  await f.waitFor(() => f.reads("A") >= 3, 5000, "the failed reads"); await sleep(200); await f.stop();
  f.setReadStatus(() => 200);
  await boot();
  await f.waitFor(() => f.posts.length === 1, 6000, "the failure");
  assert.deepEqual(events(f.posts), ["thread.failed:A1"]);
}));

test("catch-up keeps looking when T3 answers with no thread or an old one", () => withListener({}, async (f, boot) => {
  await boot(); await f.stop();
  fs.writeFileSync(path.join(f.dir, "listen-state.json"), JSON.stringify({ ...f.state(), lastAlive: Date.now() - 20 * 60000 })); fs.rmSync(path.join(f.dir, "listen-alive"), { force: true });
  const done = (id) => run(id, "failed", { completedAt: isoAgo(10), ordinal: 2 }), shell = (id) => thread(id, "failed", { updatedAt: isoAgo(10) });
  f.setThread(shell("A"), runs(done("A1"))); f.setThread(shell("B"), runs(run("B0", "completed", { completedAt: isoAgo(60), ordinal: 1 })));
  f.setReadStatus((id) => (id === "A" ? 404 : 200));
  await boot(); await sleep(150);
  f.setReadStatus(() => 200); f.setThread(shell("B"), runs(done("B1")));
  await f.waitFor(() => f.posts.length === 2, 6000, "both failures");
  assert.deepEqual(events(f.posts).sort(), ["thread.failed:A1", "thread.failed:B1"]);
}));

test("a question says how many options it needs", () => withListener({}, async (f, boot) => {
  await boot();
  const data = askingData("Q", "q1"); Object.assign(data.turnItems[0].questions[0], { multiSelect: true, minSelections: 2, options: [{ label: "A" }, { label: "B" }] });
  f.update(asking("Q", "q1"), data);
  await f.waitFor(() => f.posts.length === 1, 5000, "the question");
  assert.equal(f.posts[0].questions[0].minSelections, 2);
  assert.match(f.posts[0].text, /pick at least 2/);
}));

test("a question still arrives when T3 briefly has no data for its thread", () => withListener({}, async (f, boot) => {
  await boot();
  f.setReadStatus((id) => (id === "Q" ? 404 : 200));
  f.update(asking("Q", "q1"), askingData("Q", "q1")); await sleep(500);
  f.setReadStatus(() => 200);
  await f.waitFor(() => events(f.posts).includes("request.opened:q1"), 6000, "the question");
}));

test("a failure during downtime survives a failed read, also when the listener restarts before the read works", () => withListener({}, async (f, boot) => {
  await boot(); await f.stop();
  const stateFile = path.join(f.dir, "listen-state.json");
  fs.writeFileSync(stateFile, JSON.stringify({ ...f.state(), lastAlive: Date.now() - 20 * 60000 })); fs.rmSync(path.join(f.dir, "listen-alive"), { force: true });
  f.setThread(thread("A", "failed"), runs(run("A1", "failed", { completedAt: isoAgo(10) })));
  f.setReadStatus(() => 500);
  await boot(); await sleep(200); await f.stop();
  await sleep(100); f.setReadStatus(() => 200);
  await boot();
  await f.waitFor(() => f.posts.length === 1, 8000, "the failure");
  await sleep(500);
  assert.deepEqual(events(f.posts), ["thread.failed:A1"]);
}));

test("after downtime, a thread that is busy again still reports its failure, and its sub-task's finish stays quiet", () => withListener({}, async (f, boot) => {
  await boot(); await f.stop();
  f.setThread(thread("A", "running", { activeRunId: "A2", latestRunId: "A2" }), runs(run("A1", "failed", { ordinal: 1 }), run("A2", "running", { ordinal: 2 })));
  f.setThread(thread("thread:delegated-task:S", "idle", { latestRunId: "S1" }), runs(run("S1", "completed")));
  await boot();
  await f.waitFor(() => f.posts.length > 0, 8000, "the failure"); await sleep(400);
  assert.deepEqual(events(f.posts), ["thread.failed:A1"]);
}));

for (const [name, config, ids] of [["one finish", {}, ["A"]], ["a wave of failures", { failureWaveSeconds: 0.5 }, ["A", "B"]]]) {
  test(`a crash at any save keeps ${name} for its own bot and away from the unsubscribed main bot`, () => withListener(config, async (f, boot) => {
    const team = await f.addHook(), stateFile = path.join(f.dir, "listen-state.json"), keepSaves = path.join(f.dir, "keep-saves.js");
    fs.writeFileSync(keepSaves, `const fs = require("fs"), rename = fs.renameSync; let n = 0;
      fs.renameSync = (from, to) => { rename(from, to); if (to.endsWith("listen-state.json")) { fs.copyFileSync(to, to + ".part"); rename(to + ".part", to + ".save-" + String(n++).padStart(3, "0")); } };`);
    team.status = () => 500;
    f.writeConfig({ main: { skip: [{ projects: ["p1"] }] }, bots: { team: { url: team.url, only: [{ projects: ["p1"] }] } } });
    f.start([], { ...FAST, NODE_OPTIONS: `--require "${keepSaves.replace(/\\/g, "/")}"` });
    await f.waitFor(() => /watching 0 threads/.test(f.out), 12000, "the first snapshot");
    await Promise.all(ids.map((id) => finish(f, id, ids.length > 1 ? "failed" : "completed")));
    await f.waitFor(() => team.hits >= 1, 8000, "the refused post"); await f.stop();
    const saves = fs.readdirSync(f.dir).filter((n) => n.includes(".save-")).sort().map((n) => fs.readFileSync(path.join(f.dir, n), "utf8"))
      .filter((s) => ids.every((id) => JSON.parse(s).finished[`${id}1`]));
    assert.ok(saves.length >= 1, "a save with the finished run was kept");
    team.status = () => 200;
    for (const [i, save] of [...new Set(saves)].entries()) {
      team.posts.length = 0; fs.writeFileSync(stateFile, save); fs.rmSync(path.join(f.dir, "listen-alive"), { force: true });
      await boot();
      const got = () => team.posts.flatMap((e) => (e.failures || [e]).map((x) => x.runId)).sort();
      await f.waitFor(() => got().length >= ids.length, 6000, `the team bot's events after a crash at save ${i}: ${save}`);
      await sleep(300); await f.stop();
      assert.deepEqual(got(), ids.map((id) => `${id}1`), `save ${i}`);
      assert.deepEqual(events(f.posts), [], `the main bot stays out of it at save ${i}`);
    }
  }));
}

test("events name the thread that owns a sub-task", () => withListener({ failureWaveSeconds: 0.5 }, async (f, boot) => {
  const lineage = (parentThreadId) => ({ lineage: { parentThreadId, relationshipToParent: "subagent", rootThreadId: "R" } });
  f.setThread({ ...thread("R", "idle"), title: "team-a: checkout" }, runs());
  await boot();
  f.update({ ...asking("S", "q1"), ...lineage("R") }, askingData("S", "q1"));
  f.update({ ...asking("O", "q2") }, askingData("O", "q2"));
  await f.waitFor(() => f.posts.length === 2, 5000, "both questions");
  const owner = ({ parentThreadId, rootThreadId, rootTitle }) => ({ parentThreadId, rootThreadId, rootTitle });
  const opened = Object.fromEntries(f.posts.map((e) => [e.requestId, owner(e)]));
  assert.deepEqual(opened.q1, { parentThreadId: "R", rootThreadId: "R", rootTitle: "team-a: checkout" });
  assert.deepEqual(opened.q2, { parentThreadId: null, rootThreadId: "O", rootTitle: "Thread O" });
  await Promise.all([finish(f, "T", "failed", lineage("S")), finish(f, "U", "failed", lineage("R"))]);
  await f.waitFor(() => f.posts.some((e) => e.failures), 6000, "the failure wave");
  const failures = Object.fromEntries(f.posts.find((e) => e.failures).failures.map((e) => [e.threadId, owner(e)]));
  assert.deepEqual(failures.T, { parentThreadId: "S", rootThreadId: "R", rootTitle: "team-a: checkout" });
  assert.deepEqual(failures.U, { parentThreadId: "R", rootThreadId: "R", rootTitle: "team-a: checkout" });
}));

test("Windows stops only processes that run this listener", { skip: process.platform !== "win32" ? "Windows only" : false }, () => {
  const { winListenerFilter } = require("../tools/t3listen");
  const self = "C:\\Tools [x]\\t3listen";
  const lines = [`"C:\\Program Files\\nodejs\\node.exe" "${self}" "run" "--log"`, `node.exe --no-warnings "${self}" run`, `node.exe ${self} run`, `node.exe ${self}-preview.js run fixtures`, `node.exe ${self} status --note run`, `node.exe other.js "${self}" run`, `node.exe "C:\\my scripts\\other.js" "${self}" "run"`];
  const quoted = lines.map((l) => `'${l}'`).join(",");
  const out = require("node:child_process").execFileSync("powershell.exe", ["-NoProfile", "-NonInteractive", "-Command", `@(${quoted}) | ForEach-Object { [pscustomobject]@{ CommandLine = $_ } } | Where-Object { ${winListenerFilter(self)} } | ForEach-Object { $_.CommandLine }`], { encoding: "utf8" });
  assert.deepEqual(out.trim().split(/\r?\n/), lines.slice(0, 3));
});

describe("t3listen-reliability", { concurrency: 4 }, () => { for (const a of suite) rawTest(...a); });
