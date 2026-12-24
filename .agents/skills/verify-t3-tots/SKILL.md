---
name: verify-t3-tots
description: Verify T3 Tots computer checks, updates and skill installs through the real CLI with isolated files.
---

## Launch

From the repository root with Node 22+ and Python 3.8+, run `node tools/t3ctl skills list`. Expect the checkout version and verified hashes. No server or account is needed.

## Doctor

Run `python scripts/make-manifest.py --check`. Stop on stale hashes. Set TEMP, TMP and TMPDIR to a fresh scratch directory outside the checkout before running tests.

## Drive

Choose a journey in [the feature map](features/README.md). Run `node --test tests/computer.test.js` for all three. The suite launches the real CLI with isolated home folders, local release files and a separate tools directory. Never point an update test at a live install.

## Evidence

Keep the test output and exit status in the session transcript. Require both a passing exit and the expected file assertions. These tests do not run a bot, contact another computer or restart a listener.

## Cleanup

Each fixture removes its own temporary home after the test. Verify the scratch directory is empty and remove it. No service stays running.
