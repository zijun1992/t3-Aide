// Fail fast when `node --test` is invoked with Node < 22 instead of timing out in live WebSocket tests.
"use strict";
const major = Number(String(process.versions.node || "").split(".")[0]);
if (!(major >= 22) || typeof WebSocket === "undefined") {
  console.error(`NODE_TOO_OLD: tests require Node 22 or newer (found ${process.version}). Put Node 22+ first on PATH.`);
  process.exit(1);
}
