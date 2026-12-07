// redact.js - shared redaction for text that t3ctl prints.
// SECRET_KEYS is word for word the same as tools/t3q.py and scripts/scan-private.py (tests/install_test.py checks).
"use strict";
const os = require("os");
const SECRET_KEYS = String.raw`sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}|(?:sk|rk)_[a-z]+_[A-Za-z0-9_]{16,}|whsec_[A-Za-z0-9+/=_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abposr]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}|npm_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----|https://hooks\.slack\.com/services/[A-Za-z0-9/]+|https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+`;
const RED = new RegExp(`((?<![A-Za-z0-9])(?:${SECRET_KEYS})|eyJ[A-Za-z0-9_-]{15,}\\.[A-Za-z0-9_.-]+|(?<![A-Za-z0-9])(?:[A-Za-z0-9]+[_-])*(?:(?:api|secret|access|private|client)[_-]?(?:key|secret)s?|tokens?|secrets?|passwds?|passwords?)["']?\\s*[:=]\\s*(?:(?:"(?:[^"\\\\]|\\\\.)*"|'(?:[^'\\\\]|\\\\.)*'|\\\\.|[^\\s"',}\\\\])+)|["']?authorization["']?\\s*[:=]\\s*["']?(?:(?:bearer|basic|token)\\s+)?[A-Za-z0-9._~+/=-]{4,}["']?|(?<=://)[^/\\s@?#]+(?=@)|\\bbearer\\s+[A-Za-z0-9._~+/=-]{16,})`, "gi");
const HOME = os.homedir();
const PEM = /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)/g;

// Replace secrets with [redacted]. Plain words and ids are unchanged. A PEM block is removed whole, not just its
// BEGIN marker, so the encoded key material cannot be reconstructed from the rest of the text.
function redact(text) {
  return String(text).replace(PEM, "[redacted]").replace(RED, "[redacted]");
}

// Secrets plus the user's home folder as ~. Use this for thread text; use redact() for errors that name a local
// file the caller must still be able to open.
function clean(text) {
  const s = redact(text);
  return HOME && HOME.length > 1 ? s.split(HOME).join("~") : s;
}

const CREDENTIAL_KEY = /^(?:(?:[A-Za-z0-9]+[_-])*(?:authorization|tokens?|secrets?|passwds?|passwords?|(?:api|secret|access|private|client)[_-]?(?:key|secret)s?))$/i;

// Every text field of a projection, question, approval or event is cleaned. Key names that end in "id" are kept as
// they are, so a caller can still address the thread or request after reading a redacted payload. A credential-named
// field is redacted even when its value does not match a known pattern.
function cleanEvent(value, key = "") {
  if (typeof value === "string") return /(^id$|Id$)/.test(key) ? value : CREDENTIAL_KEY.test(key) ? "[redacted]" : clean(value);
  if (Array.isArray(value)) return value.map((item) => cleanEvent(item, key));
  if (value && typeof value === "object") {
    for (const k of Object.keys(value)) value[k] = cleanEvent(value[k], k);
    return value;
  }
  return value;
}

module.exports = { SECRET_KEYS, RED, redact, clean, cleanEvent, HOME };
