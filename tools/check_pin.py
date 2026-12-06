#!/usr/bin/env python3
"""Check a consumer's ooap pin against a checkout of ooap, and its vendored folder against its MANIFEST.

    tools/check_pin.py PIN OOAP_TREE [VENDORED]

The three checks of docs/plan.md, section 4:

1. the release's tag in OOAP_TREE names the pin's commit, and the tree is checked out at it;
2. each contract the pin names has, in that tree's contracts/VERSIONS, a version at least the pin's, with the same
   major;
3. VENDORED, if given, matches its MANIFEST: every file's sum holds, no file is missing or extra, and the
   MANIFEST (and each generated header in it) names the pin's release and commit.

It prints each failure and exits 1, or exits 0. The standard library only, so every consumer can run it from a
checkout at its pin.
"""

import hashlib
import pathlib
import re
import subprocess
import sys

COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
VERSION_RE = re.compile(r"^(\d+)\.(\d+)$")
CONTRACTS = ("host", "firmware", "vectors", "gwbasic")
STAMPED = ("ooap.h", "ooap.inc")     # the headers make_vendor.py stamps with the commit


class PinError(Exception):
    pass


def parse_version(text, where):
    if text == "-":
        return None
    m = VERSION_RE.match(text)
    if not m:
        raise PinError(f"{where}: {text!r} isn't major.minor or -")
    return int(m.group(1)), int(m.group(2))


def parse_lines(text):
    """(key, value) for each line that isn't blank or a comment, in order, with its line number."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        out.append((n, line.split()))
    return out


def parse_pin(text):
    """A pin file: {"commit", "release", "contracts": {name: (major, minor) or None}}."""
    lines = text.splitlines()
    if not lines or not COMMIT_RE.match(lines[0]):
        raise PinError("the pin's line 1 must be a commit, 40 hex digits, alone")
    pin = {"commit": lines[0].strip(), "release": None, "contracts": {}}
    for n, parts in parse_lines("\n".join(lines[1:])):
        n += 1
        if len(parts) != 2:
            raise PinError(f"pin line {n}: want a name and a value")
        key, value = parts
        if key == "release":
            if pin["release"] is not None:
                raise PinError(f"pin line {n}: a second release")
            pin["release"] = value
        elif key in CONTRACTS:
            if key in pin["contracts"]:
                raise PinError(f"pin line {n}: {key} twice")
            pin["contracts"][key] = parse_version(value, f"pin line {n}")
        else:
            raise PinError(f"pin line {n}: no contract {key!r}")
    if pin["release"] is None:
        raise PinError("the pin names no release")
    return pin


def parse_versions(text):
    """contracts/VERSIONS: {name: (major, minor) or None}; - is a contract drafted but not in the release."""
    out = {}
    for n, parts in parse_lines(text):
        if len(parts) != 2:
            raise PinError(f"VERSIONS line {n}: want a name and a version")
        out[parts[0]] = parse_version(parts[1], f"VERSIONS line {n}")
    return out


def git(tree, *args):
    r = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(tree), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def check_tree(pin, tree):
    """Checks 1 and 2. Returns a list of failures."""
    problems = []
    tagged = git(tree, "rev-parse", "--verify", "--quiet", f"refs/tags/{pin['release']}^{{commit}}")
    if tagged is None:
        problems.append(f"check 1: {tree} has no tag {pin['release']}")
    elif tagged != pin["commit"]:
        problems.append(f"check 1: {pin['release']} names {tagged}, the pin {pin['commit']}")
    head = git(tree, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if head != pin["commit"]:
        problems.append(f"check 1: {tree} is at {head}, not the pin's commit")
    try:
        versions = parse_versions((pathlib.Path(tree) / "contracts" / "VERSIONS").read_text())
    except (OSError, PinError) as e:
        return problems + [f"check 2: {e}"]
    for name, want in sorted(pin["contracts"].items()):
        if want is None:
            continue
        have = versions.get(name)
        if have is None:
            problems.append(f"check 2: {name} {fmt(want)} is pinned, and the release has no {name} contract")
        elif have[0] != want[0]:
            problems.append(f"check 2: {name} is {fmt(have)}, a different major from the pin's {fmt(want)}")
        elif have < want:
            problems.append(f"check 2: {name} is {fmt(have)}, below the pin's {fmt(want)}")
    return problems


def fmt(v):
    return "-" if v is None else f"{v[0]}.{v[1]}"


def parse_manifest(text):
    """MANIFEST: {"commit", "release", "versions", "files": {path: sha256}}."""
    m = {"commit": None, "release": None, "versions": {}, "files": {}}
    for n, parts in parse_lines(text):
        if parts[0] == "sha256" and len(parts) == 3:
            if parts[2] in m["files"]:
                raise PinError(f"MANIFEST line {n}: {parts[2]} twice")
            m["files"][parts[2]] = parts[1]
        elif parts[0] in ("commit", "release") and len(parts) == 2:
            m[parts[0]] = parts[1]
        elif parts[0] in CONTRACTS and len(parts) == 2:
            m["versions"][parts[0]] = parse_version(parts[1], f"MANIFEST line {n}")
        else:
            raise PinError(f"MANIFEST line {n}: not understood")
    return m


def check_vendored(pin, folder):
    """Check 3. Returns a list of failures."""
    folder = pathlib.Path(folder)
    try:
        man = parse_manifest((folder / "MANIFEST").read_text())
    except (OSError, PinError) as e:
        return [f"check 3: {e}"]
    problems = []
    if man["commit"] != pin["commit"]:
        problems.append(f"check 3: the MANIFEST names commit {man['commit']}, the pin {pin['commit']}")
    if man["release"] != pin["release"]:
        problems.append(f"check 3: the MANIFEST names release {man['release']}, the pin {pin['release']}")
    present = {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()} - {"MANIFEST"}
    for rel in sorted(present - set(man["files"])):
        problems.append(f"check 3: {rel} isn't in the MANIFEST")
    for rel, want in sorted(man["files"].items()):
        path = folder / rel
        if rel not in present:
            problems.append(f"check 3: {rel} is missing")
            continue
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != want:
            problems.append(f"check 3: {rel} has changed since its MANIFEST")
        if rel in STAMPED and f"ooap commit {pin['commit']}".encode() not in data:
            problems.append(f"check 3: {rel}'s header doesn't name the pin's commit")
    return problems


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) not in (2, 3) or argv[0] in ("-h", "--help"):
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 0 if argv[:1] in (["-h"], ["--help"]) else 2
    try:
        pin = parse_pin(pathlib.Path(argv[0]).read_text())
    except (OSError, PinError) as e:
        print(f"check_pin.py: {e}", file=sys.stderr)
        return 1
    problems = check_tree(pin, argv[1])
    if len(argv) == 3:
        problems += check_vendored(pin, argv[2])
    for p in problems:
        print(f"check_pin.py: {p}", file=sys.stderr)
    if problems:
        return 1
    print(f"check_pin.py: {pin['release']} at {pin['commit'][:12]} holds" + (", and so does the vendored folder"
                                                                             if len(argv) == 3 else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
