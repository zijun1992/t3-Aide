# Update tools

## Sub-features

Resume interrupted updates and refuse a damaged source.

## How to get to it (user POV)

Run `node tools/t3ctl computer update --tools "<folder>"` after approval.

## Driving it with Node

`node --test --test-name-pattern "partial tool|tampered release" tests/computer.test.js`

## Gotchas

Require matching tool bytes after repair and intact local data. A changed source must stop before any writes.
