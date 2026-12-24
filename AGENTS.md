# AGENTS.md: installing and verifying T3 Tots

Non-Grok agents follow this file to install and verify. For Grok Bot only steps, do what `skills/t3-tots-rules/SKILL.md` "Grok Bot only" says instead. The skills are in `skills/`; follow `skills/t3-tots-rules/SKILL.md` throughout.

## Rules
- Install only after the user's yes. Never print, copy or overwrite the `token` file or `listen.json` (it holds the user's webhook URL and key), and never open T3 Code's `secrets/` or any auth, token or credential file.
- Who may answer a thread's question or approval (`t3ctl answer`), and when delegated mode applies: `skills/t3-tots-rules/SKILL.md`, "Decisions".
- Install from a **tag**, never from `main`: a release, a checkout of the tag, or `https://raw.githubusercontent.com/zijun1992/t3-Aide/<tag>/<path>`. Download the release with `gh release download <tag> -R zijun1992/t3-Aide --archive tar.gz`, or one file with `gh api "repos/zijun1992/t3-Aide/contents/<path>?ref=<tag>" -H "Accept: application/vnd.github.raw"`.
- Check every file's SHA-256 against `manifest.json` from the same tag **before** moving it into place. On any mismatch install nothing and report `HASH_MISMATCH <path>`.
- Files are stored byte-exact (`.gitattributes`: `* -text`). The `.cmd` wrappers have CRLF line endings on purpose.

## Tools
Tools folder: `~/t3-tots` (Windows `%USERPROFILE%\t3-tots`) unless the user picked another one. After the user's yes, run this from the unpacked release:

```sh
python3 tools/t3node.py t3ctl computer update --tools "<tools folder>"
```

(Or `node tools/t3ctl computer update --tools "<tools folder>"` when Node 22+ is on PATH.) It fills a missing or empty folder, checks every SHA-256 before and after writing, and ends with `VERIFIED <tag>`. It refuses a folder with other files in it. The folder is flat:

| Target | Installed files |
|---|---|
| macOS | `t3q.py`, `t3node.py`, `t3ctl`, `t3listen`, `thread-match.js`, `export.js`, `survey.js`, `cleanup/scan.py`, `cleanup/make_report.py`, `report/report.py`, `t3ui`, `ui-dump.applescript`, `ui-menuitem.applescript`, `ui-model.applescript`, `ui-press.applescript`, `ui-type.applescript` |
| Linux | `t3q.py`, `t3node.py`, `t3ctl`, `t3listen`, `thread-match.js`, `export.js`, `survey.js`, `cleanup/scan.py`, `cleanup/make_report.py`, `report/report.py` |
| Windows | `t3q.py`, `t3node.py`, `t3ctl`, `t3ctl.cmd`, `t3listen`, `t3listen.cmd`, `thread-match.js`, `export.js`, `survey.js`, `cleanup/scan.py`, `cleanup/make_report.py`, `report/report.py` |

Then, from the tools folder (replace `python3` with `py -3` or the saved `python` command on Windows):
- `python3 t3node.py --configure [absolute path to Node 22+]` records the local Node selection in `node-path`. Omit the path to reuse a valid saved executable or discover Node on PATH.
- `python3 t3q.py health` (Windows `py -3 t3q.py health`) prints the T3 server state, or `NO_T3_DATA`.
- `python3 t3node.py t3ctl` with no arguments prints usage (`--version` prints the installed version); `python3 t3node.py t3ctl projects` needs the token.
- `python3 t3node.py t3listen --dry-run --once --timeout 5` connects and prints any open questions (exit 2 = none). Don't run `t3listen install` unless the user asked for phone answers and `listen.json` exists.

## Token
Optional. It gives write access to T3, so issue it only after the user's yes to the token itself. T3 Code must have run once on this computer. From the tools folder run the command for this OS in t3-reference "Token commands" (`skills/t3-reference/SKILL.md`). It writes the token straight to the `token` file; never print it. Check it only with `python3 t3node.py t3ctl projects`. Record the issue date, the 90-day expiry and how to revoke it (`t3 auth session list`, then `t3 auth session revoke <id>`) in the tools folder's `README.md`.

## Skills
From the repo checkout or unpacked release: `python3 tools/t3node.py t3ctl skills install --to <the agent's skills folder> --dry-run`, then without `--dry-run` after the user's yes (folders per agent are in the README). It checks every file against `manifest.json`, installs only missing or changed skills, and keeps skills the user edited unless `--force`.

## Status words
The scripts print status words instead of stack traces. What each means and the next step: `skills/t3-tots-rules/SKILL.md`, "Status words".

## Updating
Check the latest release of this fork with `gh release view -R zijun1992/t3-Aide`. Follow "Checking a computer" in t3-install-tools on every accessible T3 computer even when VERSION already matches. From the verified release root run `python3 tools/t3node.py t3ctl computer check --tools "<tools folder>"`. Show the release notes, differences, local edits and offline computers. Only after approval run `python3 tools/t3node.py t3ctl computer update --tools "<tools folder>"` where needed, then check again. Keep edits and report exceptions. Record running listener settings before changing tools, reinstall any running listener with its previous `--approvals` and `--allow-remote` settings and confirm it restarted. Keep unfinished computers pending for the next check.
