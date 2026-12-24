# Listener configuration (`t3listen`)

`t3listen` watches T3 Code over its local WebSocket API and posts events to one or more webhooks configured in `listen.json`.

For initial setup, approvals, and auto-resume behavior, see [t3-phone-answers](../skills/t3-phone-answers/SKILL.md). For who may answer questions and approvals, see [t3-tots-rules](../skills/t3-tots-rules/SKILL.md).

## Event size and bot cost

Every webhook post starts a bot run. The webhook routine prompt (about 2,000 characters) handles finishes, failures, summaries, and closes without loading any skill file. Questions and approvals load one small skill, [t3-event](../skills/t3-event/SKILL.md) (about 5,400 characters).

## Active-use suppression

Set `"suppressWhileActive": true` in `listen.json` to skip automatic webhook posts while the T3 Code desktop app is in the foreground and system keyboard or mouse input happened within the last 15 minutes. Set `"activeIdleMinutes"` to a positive number (for example `5`) to change the idle window.

- Off by default.
- Works on macOS and Windows desktop. On Linux the setting has no effect and `node t3listen status` says so.
- Applies to questions, approvals, run ends, failure batches, and missed-run summaries, including retries and catch-up. Test and `preview-finish` commands still run normally.
- A burst of events reuses one presence check for 10 seconds.
- Presence checks inspect only the foreground app and system-wide idle time, never window titles or thread text. Browser-only sessions, activity on another device, and failed presence checks keep normal delivery.
- Suppressed events are dropped permanently and are not sent later. The close event of a suppressed question stays quiet too. Resolutions of delivered questions still go through so the receiver can close its card (unless `filters.resolved` is `false`).
- Because the receiver gets no post for suppressed events, its delegated-mode actions do not run for them. The listener's own auto-resume logic is unchanged.

## Filters

Add a `filters` object to `listen.json` to hold back run ends that need no action. Without `filters`, every event is sent. `thread.failed`, `request.opened`, and `test` are never filtered.

| Key | Value | Effect |
|---|---|---|
| `resolved` | `false` | Do not send `request.resolved`. The phone card stays open until answered, and `t3ctl answer` returns `NOT_PENDING` if already closed in T3. |
| `finished`, `cancelled` | `false` | Do not send that event type. |
| `finished`, `cancelled` | `{ "postWhen": [...], "skipWhen": [...] }` | Send only when the run's last reply matches a `postWhen` pattern (if any are listed) and matches no `skipWhen` pattern. Runs without a reply are always sent. |
| `negations` | list of strings | Words that invalidate a `notNegated` match. Default: `no`, `not`, `nothing`, `none`, `never`, `neither`, `nor`, `without`, `unless`, `n't`. |

Each pattern is either a JavaScript regex string or an object:

- `pattern` holds the regex string.
- `flags` sets regex flags (for example `"i"`). The `m` flag is always added so `^` and `$` match each line.
- `lines` chooses which part of the reply to test: `all` (default), `first`, `last`, or `edge` (first line and last line tested separately).
- `notNegated` set to `true` counts a match only when its clause has no negation word before it. Clauses end at `.`, `!`, `?`, or `;` followed by whitespace or line end, at `,`, or at a line break. Curly apostrophes count as `'`.

Filters inspect the full last reply (not only the 600-character `lastReply` snippet). Each regex check has a 1-second timeout; a backtracking pattern that exceeds 1 second is cut off, the event is sent, and `listen.log` logs it. Filtered run ends are logged and marked reported so restarts do not send them later.

Run `node t3listen preview-finish --thread <id>` to test whether filters would hold an event back, and `node t3listen status` to check active filters. Invalid filter values stop startup with `BAD_LISTEN_CONFIG`. Unknown keys are ignored and logged so a newer config never breaks an older listener.

Example filter configuration:

```json
"filters": {
  "finished": {
    "postWhen": [
      "^[ \\t>*_`#-]*(STUCK|BLOCKED)\\b(?!-)",
      { "pattern": "^[ \\t>*_`#-]*(stuck|blocked|error)\\b(?!-)", "flags": "i", "lines": "edge" },
      { "pattern": "usage.?limit|(?<![#\\d])\\b429\\b|too many requests", "flags": "i", "lines": "edge", "notNegated": true },
      { "pattern": "\\b(needs?|requires?) (a |an |your )?decisions?\\b|\\bdecision (is )?needed\\b", "flags": "i", "notNegated": true }
    ]
  },
  "cancelled": {
    "skipWhen": [
      "\\bWAITING\\b[^\\n]*\\b([Ww]atch|[Ww]akes?\\b|[Ww]ake-?up|[Mm]onitor|[Pp]oll)"
    ]
  }
}
```

## Busy-setup and outage settings

Built-in protections (always on):

- **Run-end summaries.** Finishes and cancels older than `catchUpMinutes`, over `runEndsPerMinute`, arriving during a rate-limit pause, or undelivered for an hour are combined into one `thread.missed.summary`. Failures, questions, and filtered-out run ends never go into this summary.
- **Rate-limit pauses.** On HTTP 429 (or a reply mentioning "rate limit" or "too many requests"), posting pauses until `Retry-After` or for 15 minutes. The pause survives restarts. Questions and failures are queued and sent first once the pause ends.
- **Refused webhooks.** HTTP 401, 404 or 410 (or 403 for two different events in a row) means the webhook is gone or its key is wrong. An event that gets 403 again after the webhook accepted another one is refused for itself: it gets 10 tries and pauses nothing. Posting to that bot pauses for 1, then 5, then 15 minutes per refusal, also across restarts. Finishes and cancels go into the summary; questions and failures wait up to 24 hours. A new URL or key in `listen.json` ends the pause at once. `node t3listen status` names the refused webhook, and the main bot gets one `listener.unhealthy` when another bot's webhook is refused three times.
- **Priority delivery.** Catch-up runs beside the live stream so live questions and failures go out immediately. On timeouts or 5xx responses, retries back off cleanly with questions and failures first. The least tried event goes first, so one event the webhook can't take doesn't hold up the rest.
- **No duplicates.** Events waiting for retry are not re-queued on reconnect. Timed-out posts (including HTTP 504) retry 3 times; finishes and cancels then move to the summary, while questions and failures retry hourly for a day. Closed questions are never sent late.

Optional `listen.json` settings:

| Setting | Default | Effect |
|---|---|---|
| `catchUpMinutes` | `30` | After a restart or reconnect, send individual finishes and cancels from at most this many minutes back. Older ones go into `thread.missed.summary`. `0` skips all pre-reconnect run ends. Failures always catch up in full. |
| `skipStaleMinutes` | `1440` | At startup or reconnect, skip pending questions older than this many minutes and drop undelivered `request.resolved` closes older than this many minutes so old backlogs do not flood your webhook. `0` disables the limit. |
| `runEndsPerMinute` | `10` | Maximum individual finishes and cancels sent per minute before combining into `thread.missed.summary`. `0` combines all of them. |
| `failureWaveSeconds` | `20` | Wait window to group simultaneous `thread.failed` events into one `thread.failed.batch`. Resets on each new failure. One lone failure still sends as `thread.failed`. `0` disables batching. |
| `failureWaveMaxSeconds` | `120` | Hard cap on how long a failure wave waits after the first failure. |
| `repeatFailureHours` | `0` (off) | Suppress repeat failures on the same thread with the same normalized error within this window. Usage-limit stops that need manual action are never suppressed. The next sent failure includes `repeatsSuppressed` and `repeatsSince`. |

Example `listen.json`:

```json
{
  "url": "https://...",
  "headers": { "Authorization": "..." },
  "catchUpMinutes": 2,
  "failureWaveSeconds": 45,
  "failureWaveMaxSeconds": 120,
  "repeatFailureHours": 6
}
```

### Summary and batch payloads

`thread.missed.summary` includes `machine`, `count`, `firstAt`, `firstAtLocal`, `lastAt`, `lastAtLocal`, `threads` (up to 20 titles), `text`, and `eventId`.

`thread.failed.batch` looks like this:

```json
{
  "event": "thread.failed.batch",
  "kind": "thread-failed-batch",
  "machine": "laptop",
  "title": "3 threads",
  "count": 3,
  "firstAt": "2026-11-03T10:00:01.000Z",
  "lastAt": "2026-11-03T10:00:09.000Z",
  "firstAtLocal": "Nov 3, 11:00 AM CET",
  "lastAtLocal": "Nov 3, 11:00 AM CET",
  "failures": [
    {
      "threadId": "...",
      "title": "Fix login",
      "project": "web",
      "delegated": false,
      "runId": "...",
      "status": "failed",
      "error": "Provider error 503",
      "startedAt": "...",
      "completedAt": "...",
      "completedAtLocal": "...",
      "durationSec": 41,
      "lastReply": "...",
      "usageLimit": true,
      "autoResumeSet": false,
      "repeatsSuppressed": 2,
      "repeatsSince": "..."
    }
  ],
  "text": "T3 failure wave on laptop: 3 threads failed between ...",
  "sentAt": "...",
  "eventId": "..."
}
```

`usageLimit`, `autoResumeSet`, `resumeAt`, and `repeatsSuppressed` appear only when applicable.

## Health, restarts, and remote hosts

- **Silent T3 recovery and supervision.** If T3 Code stops answering heartbeats on an open connection (such as a half-open socket after a restart) and the close does not complete within 5 seconds, `t3listen` abandons the stuck socket and reconnects in the same process on every operating system. After 3 consecutive silent connections without recovery (or if the connection watchdog `watchdogMinutes`, default 10 minutes while T3 is running and accepting the token, sees no T3 activity), it exits with code 1 so your login service restarts a fresh process. On Windows, `t3listen install` writes a windowless `wscript.exe` launcher (`t3listen-hidden.vbs`) that runs `t3listen --supervise` with backoff restarts (and forwards `T3_HOME`/`T3CODE_HOME`) without opening a blank Terminal tab.
- **Health alert (`listener.unhealthy`).** A silent-socket recovery, or more than 3 listener starts within an hour, posts one `listener.unhealthy` event directly to the `main` bot (ignoring routing rules), at most once an hour. It carries `machine`, `reason` (`t3-silent`, `restarts` or `webhook-refused`), `lastAlive` (time of the last message T3 sent), `startsLastHour`, `text`, and `eventId`. It is skipped while the main webhook is rate-limited and is not queued for retry if the webhook is down. Reinstalling with `node t3listen install` clears the start counter so intentional reinstalls do not alert.
- **Status output.** `node t3listen status` prints `last alive` (the last real message received from T3) and `starts in the last hour`. A running listener keeps the last-alive time in memory and saves it to disk at most once an hour, so `status` asks it for the current time through a short-lived `listen-check-in-…` file in the tools folder.
- **Local-only default.** `t3ctl`, `t3listen`, `export.js`, and `survey.js` validate `server-runtime.json` and connect only to loopback (`127.0.0.1`, `localhost`, `::1`) or this machine's own local network interfaces so your bearer token is never sent over plain HTTP to another host by accident. To connect to a remote T3 host on a trusted network, set `T3_ALLOW_REMOTE=1` (or pass `--allow-remote` to `t3listen run` / `t3listen install`, which saves it into the login launcher).

## Multiple bots and subscriptions

One listener can route events to multiple webhooks. The `main` bot receives everything until you unsubscribe it from specific projects, event kinds, or thread sources. Additional bots receive only what they subscribe to.

```sh
node t3listen bot add site --project "my-site"
node t3listen bot add alerts --events failed
node t3listen unsubscribe main --project "my-site"
node t3listen unsubscribe main --events finished,cancelled
node t3listen unsubscribe main --threads others
node t3listen subscribe main --project "my-site"
node t3listen bots
node t3listen test --bot site
node t3listen bot remove site
```

- Event kinds: `questions`, `approvals`, `finished`, `cancelled`, `failed`.
- Thread sources: `--threads tots` matches threads T3 Tots started (recorded in `started-here.json`) and their sub-task subagents (not user-created forks). `--threads others` matches every other thread. Use `unsubscribe main --threads others` to hear only threads T3 Tots started, and `subscribe main --threads others` to undo it. Note: a thread launched through T3's MCP counts as `others` until `t3ctl record --started <threadId>` runs, so an event fired before recording finishes can be skipped when `others` is unsubscribed.
- Pass `--everything` to `bot add` for a full second copy of all events.
- `--project` accepts a title or project ID (repeatable) and saves by ID so renaming a project does not break routing.
- Webhook URLs and Authorization headers are read from stdin and never printed.
- A running listener picks up `listen.json` edits within a few seconds without restarting.
- Each bot keeps its own retry queue, rate-limit pause, run-end limit, and missed-run summary so one slow or failing bot never blocks another.
- Question close events go to the same bots that received the opening event. Events include both `projectId` and `project`.
- Question and run-end events also name the thread that owns the work: `parentThreadId` (or null), `rootThreadId` (the thread itself when it has no parent) and `rootTitle` (null when T3 no longer lists that thread). A sub-task's own title is generated, so route on `rootTitle`. Each entry in `failures` carries them too.
- In `listen.json`, subscriptions live under `"main": { "skip": [...] }` and `"bots": { "<name>": { "url", "headers", "only": [...], "skip": [...] } }`, where each rule is `{ "projects": [{ "id", "title" }], "events": [...], "threads": "tots" | "others" }` (each field optional, at least one required).
