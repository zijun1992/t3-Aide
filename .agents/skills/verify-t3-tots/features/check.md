# Check installations

## Sub-features

Find stale and missing skills even with current tools.

## How to get to it (user POV)

Run `node tools/t3ctl computer check --tools "<folder>"` from the release.

## Driving it with Node

`node --test --test-name-pattern "current tools" tests/computer.test.js`

## Gotchas

Require exit 2 and unchanged files before applying repairs.
