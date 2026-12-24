#!/usr/bin/env python3
"""Find private details in files before they reach the repo.

Usage: python3 scripts/scan-private.py [--require-words] [--redact-hits] FILE_OR_FOLDER...   (exit 1 and print each hit if anything is found; --redact-hits prints file:line and kind only, for CI logs)
  --require-words  also exit 1 (NO_PRIVATE_WORDS) when no private words are set, unless T3TOTS_NO_PRIVATE_WORDS=1 says you chose to skip them
Blocks: email addresses, home folders (/Users/<name>, /home/<name>, C:\\Users\\<name>, with or without a trailing slash),
personal folders under the home folder (~ or $HOME then Developer, Projects, Documents, ...), machine ids (UUIDs),
computer names (<name>-MacBook..., MacBook host names written without a space, <host>.local, DESKTOP-<id>, LAPTOP-<id>),
secret-looking keys and webhook URLs, and your own private words, one per line in ~/.config/t3-tots/private-words.txt or comma separated in
T3TOTS_PRIVATE_WORDS. Never commit that list.
"""
import hashlib, os, pathlib, re, sys

# SECRET_KEYS is shared word for word with tools/t3listen and tools/export.js, which redact with it (tests/install_test.py checks)
SECRET_KEYS = r"sk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}|(?:sk|rk)_[a-z]+_[A-Za-z0-9_]{16,}|whsec_[A-Za-z0-9+/=_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|xox[abposr]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}|npm_[A-Za-z0-9]{30,}|glpat-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|-----BEGIN [A-Z ]*PRIVATE KEY-----|https://hooks\.slack\.com/services/[A-Za-z0-9/]+|https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/[\w-]+"
HOME_VAR = r"(?:~|\$HOME|\$\{HOME\}|%USERPROFILE%|\$env:USERPROFILE)"
PATTERNS = [
    # Allow rules must match the whole hit, so an allowed address followed by another domain is still caught.
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
     re.compile(r"[A-Za-z0-9._%+-]+@(?:example\.(?:com|org)|users\.noreply\.github\.com)|git@github\.com", re.I)),
    # Home folders with or without a trailing separator. Placeholder names (you, me, name, user), Shared and the Linuxbrew
    # service account are allowed.
    ("home folder", re.compile(r"/(?:Users|home)/[A-Za-z][A-Za-z0-9._-]*|[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)[A-Za-z][A-Za-z0-9._-]*", re.I),
     re.compile(r"/(?:Users|home)/(?:you|me|name|user|Shared|linuxbrew)|[A-Za-z]:(?:\\{1,2}|/)Users(?:\\{1,2}|/)(?:you|me|name|user|Public)", re.I)),
    # A personal folder under the home folder. Dot folders, Library and t3-tots are generic, so they pass.
    ("personal path", re.compile(HOME_VAR + r"[/\\](?:Developer|Projects|Documents|Desktop|Code|src|dev|work|repos|git|GitHub|Sites)\b", re.I), None),
    ("machine id", re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
     re.compile(r"00000000-0000-0000-0000-000000000000|[0-9a-f]{8}-0000-0000-0000-0000000000[0-9a-f]{2}|258EAFA5-E914-47DA-95CA-C5AB0DC85B11")),
    ("computer name", re.compile(r"\b[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*-(?:MacBook|Mac-mini|iMac|Mac-Studio|Mac-Pro)[A-Za-z0-9-]*"
                                 r"|\bMac(?:Book|mini|Studio)-?(?:Pro|Air)?-?\d*\.local\b|\bMacBook-?(?:Pro|Air)(?:-\d+)?(?![ \w])"
                                 r"|\b(?i:DESKTOP|LAPTOP)-(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{5,15}\b|\b[A-Za-z0-9-]+\.local\b"),
     re.compile(r"^(?:localhost|example|name|computer|my-computer|your-computer)\.local$", re.I)),
    ("secret key", re.compile(SECRET_KEYS), None),
]

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Exact values that only exist to exercise this repo's own checks, stored as SHA-256 hashes so this list contains no
# fixture text itself. A value is allowed in the named file and nowhere else: a new value in the same file, or the same
# value in another file, is still a leak. main() counts every skipped hit so the bypass is visible in every scan.
TEST_FIXTURES = {
    "tests/install_test.py": {
        "fb98d44ad7501a959f3f4f4a3f004fe2d9e581ea6207e218c4b02c08a4d75adf",
        "d7f8c86b64ac6484685c89ff3326e62f0aaa7b8dd14c5db95f072d0db9b68eea",
        "8ae0b52e7831f074fbc25b5aa83bb19c4f0ff9141ddaef3f8dfb17be6f22aee1",
        "979c4c98102baf742c782f766ba945d63ede2c5e38292096057447fb8c1e42b9",
        "ad4918fdff96a7dd62b7a1596623dee027cef7609087b2afbf81c0ff7656bba1",
    },
    "tests/scan_test.py": {
        "372b5c5f175677d3f90b7b92c8c1a3ed680dc5cb79804a1e238f087b780496b7",
        "6c19ab126765f11dd06f275d92fbd4ce12a3fef7eb2d6d73e5aeffc4be6aa1cd",
        "3d1f0cbf99691266c5cfe74fd1e8d07c0116578698c173e6914e2eaff6ac5507",
        "2cd94cbdb1999e30d139b502060a3a932b3ab6c79608972f4c7bca1e218cbff7",
        "a995799640aba3b19e5c3d4c0362145d4ca69c328757b9178871162fdd0f32a4",
        "a555d894b0ff31abdc60bfd73f22c11c5e7c645682252c1f2c8afe8b7bbe138b",
    },
    "tests/t3listen.test.js": {
        "25cfd52d3808fa02d1a8e91f5bb286d85745e536ecde96e3d6fdd52de7f70a89",
        "f9e409c5c16ecfdd5883da4f3ad045b4af5677740c9e703ad2d47ba231718350",
        "809a89d384a3f0219a2dd5ff869c89770a57df2dc02fabe6f8976935ac6d38a5",
    },
}


def fixture_key(f):
    try:
        return f.resolve().relative_to(ROOT).as_posix()
    except (OSError, ValueError):
        return None  # outside this checkout: never match a repo fixture key, even for a relative path


NO_WORDS_WARNING = ("warning: no private words set, so your name and private project names are not checked "
                    "(add them to ~/.config/t3-tots/private-words.txt)")


def private_words():
    words = []
    f = pathlib.Path.home() / ".config" / "t3-tots" / "private-words.txt"
    if f.is_file():
        words += [w.strip() for w in f.read_text(encoding="utf-8").splitlines()]
    words += os.environ.get("T3TOTS_PRIVATE_WORDS", "").split(",")
    return sorted({w.strip() for w in words if w.strip()}, key=str.lower)


def files(args):
    for a in args:
        p = pathlib.Path(a)
        if p.is_dir():
            if ".git" in p.parts or "__pycache__" in p.parts: continue
            for root, dirs, names in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__"))
                for name in sorted(names):
                    if name in (".git", "__pycache__"): continue
                    entry = pathlib.Path(root) / name
                    if entry.is_file(): yield entry
        elif p.is_file():
            yield p


def scan(paths, words, skipped=None, redact=False):
    word_res = [(w, re.compile(r"(?<!\w)" + re.escape(w) + r"(?!\w)", re.I)) for w in words]
    hits = []
    skipped = [] if skipped is None else skipped
    for f in paths:
        fixtures = TEST_FIXTURES.get(fixture_key(f), ())
        data = f.read_bytes()
        if b"\0" in data[:8192]:
            continue  # binary
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            for kind, rx, allow in PATTERNS:
                for m in rx.finditer(line):
                    if allow and allow.fullmatch(m.group(0)):
                        continue
                    if fixtures and hashlib.sha256(m.group(0).encode("utf-8")).hexdigest() in fixtures:
                        skipped.append(f"{f}:{n}: {kind}")
                        continue
                    hits.append(f"{f}:{n}: {kind}: {'[redacted]' if redact else m.group(0)}")
            for w, rx in word_res:
                if rx.search(line):
                    hits.append(f"{f}:{n}: private word {'[redacted]' if redact else repr(w)}")
    return hits


def main():
    require = "--require-words" in sys.argv[1:]
    redact = "--redact-hits" in sys.argv[1:]
    paths = [a for a in sys.argv[1:] if a not in ("--require-words", "--redact-hits")]
    if not paths:
        print(__doc__.strip())
        return 2
    words = private_words()
    skipped = []
    hits = scan(list(files(paths)), words, skipped, redact)
    for h in hits:
        print(h)
    opted_out = os.environ.get("T3TOTS_NO_PRIVATE_WORDS") == "1"
    if not words:
        print(NO_WORDS_WARNING + (" (skipped on purpose: T3TOTS_NO_PRIVATE_WORDS=1)" if opted_out else ""))
    bypass = f"; {len(skipped)} intentional test-fixture hit(s) skipped" if skipped else ""
    print(f"{'LEAKS FOUND' if hits else 'clean'} ({len(words)} private words checked{bypass})")
    if require and not words and not opted_out:
        print("NO_PRIVATE_WORDS: add your name and private project names, one per line, to ~/.config/t3-tots/private-words.txt "
              "(or set T3TOTS_NO_PRIVATE_WORDS=1 to skip this on purpose)")
        return 1
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
