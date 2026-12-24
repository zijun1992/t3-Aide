// Shared linear-time secret & home-path redaction in tools/thread-match.js.
const test = require("node:test");
const assert = require("node:assert/strict");
const os = require("os"), path = require("path");
const tm = require(path.join(__dirname, "..", "tools", "thread-match"));

test("redact: hides keys, PEM blocks, JWTs, auth headers, URL userinfo, and snake/camel credential assignments", () => {
  const samples = [
    ["sk-" + "ant-abcdefghijklmnopqrstuvwxyz0123", "[redacted]"],
    ["gh" + "p_" + "a".repeat(25), "[redacted]"],
    ["AK" + "IA" + "0123456789ABCDEF", "[redacted]"],
    ["eyJ" + "a".repeat(20) + ".payload.sig", "[redacted]"],
    ["Bearer%20eyJ" + "a".repeat(20) + ".payload.sig", "Bearer%20[redacted]"],
    ["x-eyJ" + "a".repeat(20) + ".payload.sig", "[redacted]"],
    ["https://deploy:s3cretpass@example.com/repo.git", "https://[redacted]@example.com/repo.git"],
    ["Authorization: Basic dXNlcjpwYXNz", "[redacted]"],
    ["Bearer " + "a".repeat(24), "[redacted]"],
    ["secretAccessKey: myOpaqueSecret123", "[redacted]"],
    ["accessToken=\"tok_val_12345\"", "[redacted]"],
    ["refreshToken=ref_val_98765", "[redacted]"],
    ["aws_secret_access_key = mySecretVal99", "[redacted]"],
    ["-----BEGIN RSA " + "PRIVATE KEY-----\nMIIEowIBAAK\nline2\n-----END RSA " + "PRIVATE KEY-----", "[redacted]"],
    ["api_key=" + "A".repeat(300), "[redacted]"],
    ['api_key="' + "B".repeat(600) + '"', "[redacted]"],
    ["Bearer " + "B".repeat(600), "[redacted]"],
    ["Authorization: " + "C".repeat(600), "[redacted]"],
    ["eyJ" + "a".repeat(600) + "." + "b".repeat(5000), "[redacted]"],
  ];
  for (const [inp, want] of samples) assert.equal(tm.redact(inp), want, inp);
});

test("redact: preserves ordinary identifiers containing sk-, numeric token counts, and plain prose", () => {
  const usage = '{"usage":{"input_tokens":1234,"output_tokens":5678},"done":true}';
  assert.equal(tm.clean(usage), usage);
  for (const plain of ["task" + "-scheduler-retry-backoff-logic", "risk" + "-assessment-for-payments-v2", "author.md", "thread:project:1234567890", "max_tokens: 4096.", "input_tokens: 12000", "tokens: 1234 used", "maxTokens=4096", "src/keyJsonParserUtilities.test.js", "HoneyJarControllerService.ts"]) {
    assert.equal(tm.redact(plain), plain);
  }
});

test("redact: stays linear on adversarial ReDoS inputs (under 100 ms each)", () => {
  const inputs = [
    ["snake", "a_".repeat(50000)],
    ["kebab", "a-".repeat(50000) + "x"],
    ["token-run", "token1_".repeat(30000)],
    ["camel-run", "secretAccess".repeat(20000)],
    ["jwt-flood", "eyJ".repeat(20000)],
    ["unterminated-quote", 'api_key="' + "a".repeat(100000)],
  ];
  for (const [name, s] of inputs) {
    const t0 = performance.now();
    const result = tm.redact(s);
    const dt = performance.now() - t0;
    if (name === "unterminated-quote") assert.equal(result === "[redacted]", true);
    assert.ok(dt < 100, `${name} took ${dt.toFixed(1)} ms`);
  }
});

test("cleanEvent: redacts text and credential keys, preserves ids, and does not mutate input", () => {
  const home = os.homedir();
  const raw = {
    id: "thread:project:abc",
    requestId: "req-123",
    runId: "run-456",
    accessToken: "opaque-value",
    secretAccessKey: "another-opaque",
    read_token: "hf_opaque_val",
    write_token: "sanity_opaque_val",
    cache_read_input_tokens: "12345",
    title: `see ${home}/demo with ` + "sk-" + "ant-abcdefghijklmnopqrstuvwxyz0123",
    nested: [{ prompt: "https://u:p@example.com/x" }],
  };
  const out = tm.cleanEvent(raw);
  assert.equal(out.id, "thread:project:abc");
  assert.equal(out.requestId, "req-123");
  assert.equal(out.runId, "run-456");
  assert.equal(out.accessToken, "[redacted]");
  assert.equal(out.secretAccessKey, "[redacted]");
  assert.equal(out.read_token, "[redacted]");
  assert.equal(out.write_token, "[redacted]");
  assert.equal(out.cache_read_input_tokens, "12345");
  assert.ok(!out.title.includes(home) && !out.title.includes("sk-ant-"), out.title);
  assert.equal(out.nested[0].prompt, "https://[redacted]@example.com/x");
  assert.equal(raw.accessToken, "opaque-value", "input object is not mutated");
});

test("CLI and notifications mask the entire fixture value", () => {
  const listener = require("../tools/t3listen");
  for (const [prefix, size, suffix] of require("./privacy-values.json")) {
    const input = prefix + "Z".repeat(size) + suffix;
    assert.ok(tm.clean(input) === "[redacted]", prefix + " CLI");
    const event = { lastReply: input, threadId: "unchanged" };
    listener.cleanEvent(event);
    assert.ok(event.lastReply === "[redacted]", prefix + " notification");
    assert.equal(event.threadId, "unchanged");
  }
});

test("credential fields hide structured values and preserve counts and ids", () => {
  for (const clean of [tm.cleanEvent, tm.redactValue]) {
    const safe = clean({ apiKey: { text: "opaque" }, input_tokens: 23, threadId: "abc" });
    assert.deepEqual(safe, { apiKey: "[redacted]", input_tokens: 23, threadId: "abc" });
  }
});
