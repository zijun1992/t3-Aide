#!/usr/bin/env python3
"""Launch a T3 Tots Node tool with the Node executable selected at setup."""
import os
import pathlib
import re
import subprocess
import sys
import tempfile


TOOLS = {"t3ctl", "t3listen", "export.js", "survey.js"}


def node_version(executable):
    if executable is None or not executable.is_absolute() or not executable.is_file():
        return None
    # Windows can execute .cmd/.bat files through the shell even with shell=False.
    if os.name == "nt" and executable.suffix.lower() != ".exe":
        return None
    try:
        version = subprocess.check_output([str(executable), "--version"], stderr=subprocess.DEVNULL, timeout=5).strip()
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.fullmatch(rb"v(\d+)\.\d+\.\d+(?:[-+][\w.+-]+)?", version)
    return version.decode("ascii") if match and int(match[1]) >= 22 else None


def nodes_on_path(path_env=None):
    name = "node.exe" if os.name == "nt" else "node"
    raw = os.environ.get("PATH", "") if path_env is None else path_env
    seen = set()
    for entry in raw.split(os.pathsep):
        cleaned = entry.strip().strip('"')
        if not cleaned:
            continue
        candidate = pathlib.Path(cleaned) / name
        if not candidate.is_absolute():
            continue
        key = os.path.normcase(os.path.normpath(str(candidate)))
        if key in seen:
            continue
        seen.add(key)
        if candidate.is_file() and (os.name == "nt" or os.access(candidate, os.X_OK)):
            yield candidate


def node_on_path(path_env=None):
    return next(nodes_on_path(path_env), None)


def saved_node(config):
    try:
        value = config.read_text(encoding="utf-8-sig").rstrip("\r\n")
    except (OSError, UnicodeError):
        return None
    return pathlib.Path(value) if value and not any(c in value for c in "\r\n\0") else None


def record_node(config, executable):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=config.parent, prefix=".node-path-", delete=False) as file:
            temp = pathlib.Path(file.name)
            file.write((str(executable) + "\n").encode("utf-8"))
        temp.replace(config)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def main(args):
    configure = args[:1] == ["--configure"]
    show_version = args == ["--version"]
    if not args or (configure and len(args) > 2) or (not configure and not show_version and args[0] not in TOOLS):
        print("USAGE: t3node.py --configure [absolute Node executable] | --version | <tool> [arguments]", file=sys.stderr)
        return 1
    folder = pathlib.Path(__file__).resolve().parent
    config = folder / "node-path"
    explicit = configure and len(args) == 2
    def candidate_nodes():
        if explicit:
            yield pathlib.Path(args[1])
            return
        saved = saved_node(config)
        if saved is not None:
            yield saved
        yield from nodes_on_path()

    for executable in candidate_nodes():
        version = node_version(executable)
        if version is None:
            continue
        if show_version:
            print(version)
            return 0
        if configure:
            try:
                record_node(config, executable)
            except OSError as error:
                print(f"NODE_CONFIG_FAILED: {error}", file=sys.stderr)
                return 1
            print(f"Node {version} configured")
            return 0
        command = [str(executable), str(folder / args[0]), *args[1:]]
        try:
            if os.name != "nt":
                os.execv(command[0], command)
            return subprocess.call(command)
        except OSError as error:
            print(f"NODE_START_FAILED: {error}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            return 130
    print("NODE_TOO_OLD: Node 22+ is required. Run t3node.py --configure <absolute path to Node 22+> using Python.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
