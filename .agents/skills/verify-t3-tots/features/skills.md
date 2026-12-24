# Keep local skills

## Sub-features

Update selected skills and keep edits and links.

## How to get to it (user POV)

Install a subset with `node tools/t3ctl skills install --to "<skills folder>" --only t3-checkup` then check the next release.

## Driving it with Node

`node --test --test-name-pattern "linked skills|current tools|empty managed" tests/computer.test.js`

## Gotchas

Require the original link, custom content and partial selection to survive. Windows uses directory junctions.
