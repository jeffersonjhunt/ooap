#!/usr/bin/env python3
"""Write the folder a consumer vendors from an ooap release, stamped with the release's commit.

    tools/make_vendor.py --release ooap-0.1 [--tree OOAP_TREE] [--parts headers,vectors] OUTDIR

OOAP_TREE (this checkout, by default) must be at the release's tag, its tracked files unchanged. OUTDIR must be
new or empty. It gets, of what the release has:

- headers: ooap.inc and ooap.h, made by gen_host.py from the tree's contracts/host.toml with the release's commit;
- vectors: vectors/, the small set, as committed;
- gwbasic: gwbasic/, contract (d)'s data (from AP4);
- microword: microword.h, the microword's fields and codes, made by the tree's microword.py (from AP6);
- firmware: ap.mc, bank 0's bare `.MC` file; calls.sym, its call table's symbols, which an overlay assembles
  against; and crom.bin, the constant ROM's bytes (the same as ap.mc's), all made by the tree's make_fw.py and
  crom.py at the release (from ooap-0.6, contracts/firmware.md). It is in the default set, and crom.py needs
  mpmath (tools/requirements.txt): a consumer that wants less passes --parts;

and in the copied folders' Markdown, a relative link to something the copy doesn't hold (a README's ../contracts/)
points at the file in the public repository at the release's commit, or becomes plain text if the tree has none;

and MANIFEST: the commit, the release, each contract's version from contracts/VERSIONS, and every file's sha256.
check_pin.py holds the folder to it (docs/plan.md, section 4). The standard library only.
"""

import argparse
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_pin  # noqa: E402
import gen_host  # noqa: E402
import mcfile  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
PARTS = ("headers", "vectors", "gwbasic", "microword", "firmware")
PUBLIC = "https://github.com/jeffersonjhunt/ooap/blob"   # the public repository, where a vendored link points
# A Markdown link: inline, [text](target), or a reference's definition, [label]: target.
LINK = re.compile(r"(?P<text>!?\[[^\]]*\])\((?P<target>[^)\s]+)\)|^(?P<label>\s*\[[^\]]+\]:[ \t]*)(?P<ref>\S+)",
                  re.MULTILINE)


class VendorError(Exception):
    pass


def git(tree, *args):
    r = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(tree), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise VendorError(f"git {' '.join(args)}: {r.stderr.strip() or 'failed'}")
    return r.stdout.strip()


def release_commit(tree, release):
    """The commit the release's tag names; the tree must be at it, its tracked files unchanged."""
    try:
        commit = git(tree, "rev-parse", "--verify", "--quiet", f"refs/tags/{release}^{{commit}}")
    except VendorError:
        raise VendorError(f"{tree} has no tag {release}") from None
    head = git(tree, "rev-parse", "HEAD")
    if head != commit:
        raise VendorError(f"{tree} is at {head[:12]}, not {release} ({commit[:12]})")
    if git(tree, "status", "--porcelain", "--untracked-files=no"):
        raise VendorError(f"{tree} has changes to tracked files")
    return commit


def is_relative(target):
    """A link into the repository's own files, not a web address, a mail address or an anchor on the same page."""
    return not (target.startswith("#") or target.startswith("/") or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target))


def fix_links(tree, outdir, commit):
    """The copy's Markdown keeps only links that resolve in it: a relative link to a file the copy doesn't hold
    points at that file in the public repository at the commit, or, if the tree has no such file, becomes plain
    text. The copy sits where the tree's folders do, so a link resolves against the same place in each."""
    tree, outdir = tree.resolve(), outdir.resolve()
    for md in sorted(outdir.rglob("*.md")):
        where = md.parent.relative_to(outdir)

        def fix(m, where=where):
            target = m.group("target") or m.group("ref")
            if not is_relative(target):
                return m.group(0)
            path, _, anchor = target.partition("#")
            if (outdir / where / path).resolve().exists():
                return m.group(0)
            in_tree = (tree / where / path).resolve()
            if in_tree.exists() and in_tree.is_relative_to(tree):
                url = f"{PUBLIC}/{commit}/{in_tree.relative_to(tree).as_posix()}" + (f"#{anchor}" if anchor else "")
                return f"{m.group('text')}({url})" if m.group("text") else f"{m.group('label')}{url}"
            return m.group("text").lstrip("!")[1:-1] if m.group("text") else ""

        text = md.read_text()
        fixed = LINK.sub(fix, text)
        if fixed != text:
            md.write_text(fixed)


def run_tool(tree, name, *args):
    r = subprocess.run([sys.executable, "-I", str(tree / "tools" / name), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise VendorError(f"{name}: {r.stderr.strip() or 'failed'}")


def firmware(tree, release, outdir):
    """ap.mc, calls.sym and crom.bin, by the tree's own tools at the release; the image make_fw.py writes beside
    them is the card's, not a part. crom.bin must be the bytes ap.mc carries."""
    with tempfile.TemporaryDirectory() as tmp:
        run_tool(tree, "make_fw.py", "--build", "0", "--release", release, "--mc", str(outdir / "ap.mc"),
                 "--calls", str(outdir / "calls.sym"), tmp)
    run_tool(tree, "crom.py", "--bin", str(outdir / "crom.bin"), "--listing", os.devnull)
    try:
        rom = mcfile.parse_mc((outdir / "ap.mc").read_bytes(), bank=0).crom
    except mcfile.LoadError as e:
        raise VendorError(f"ap.mc: {e}") from None
    if rom != (outdir / "crom.bin").read_bytes():
        raise VendorError("crom.bin isn't the constant ROM ap.mc carries")


def make(tree, release, parts, outdir):
    tree, outdir = pathlib.Path(tree), pathlib.Path(outdir)
    commit = release_commit(tree, release)
    if outdir.exists() and any(outdir.iterdir()):
        raise VendorError(f"{outdir} isn't empty")
    try:
        versions = check_pin.parse_versions((tree / "contracts" / "VERSIONS").read_text())
    except check_pin.PinError as e:
        raise VendorError(str(e)) from None
    available = {"headers": (tree / "contracts" / "host.toml").is_file(), "vectors": (tree / "vectors").is_dir(),
                 "gwbasic": (tree / "gwbasic").is_dir(), "microword": (tree / "tools" / "microword.py").is_file(),
                 "firmware": all((tree / f).is_file() for f in ("tools/make_fw.py", "tools/crom.py",
                                                                 "ucode/calls.uc"))}
    if parts is None:
        parts = [p for p in PARTS if available[p]]
    for p in parts:
        if p not in PARTS:
            raise VendorError(f"no part {p!r}; the parts are {', '.join(PARTS)}")
        if not available[p]:
            raise VendorError(f"{release} has no {p}")
    outdir.mkdir(parents=True, exist_ok=True)
    if "headers" in parts:
        try:
            contract, groups = gen_host.load(tree / "contracts" / "host.toml")
        except gen_host.TableError as e:
            raise VendorError(f"host.toml: {e}") from None
        (outdir / "ooap.inc").write_text(gen_host.make_inc(contract, groups, commit))
        (outdir / "ooap.h").write_text(gen_host.make_h(contract, groups, commit))
    if "microword" in parts:
        r = subprocess.run([sys.executable, "-I", str(tree / "tools" / "microword.py"), "--header",
                            str(outdir / "microword.h"), "--commit", commit], capture_output=True, text=True)
        if r.returncode != 0:
            raise VendorError(f"microword.py: {r.stderr.strip() or 'failed'}")
    if "firmware" in parts:
        firmware(tree, release, outdir)
    for p in ("vectors", "gwbasic"):
        if p in parts:
            shutil.copytree(tree / p, outdir / p)
    fix_links(tree, outdir, commit)
    files = sorted(f.relative_to(outdir).as_posix() for f in outdir.rglob("*") if f.is_file())
    lines = ["# an ooap release, vendored: made by ooap's tools/make_vendor.py; check it with its tools/check_pin.py",
             f"commit    {commit}", f"release   {release}"]
    lines += [f"{name:<9} {check_pin.fmt(v)}" for name, v in versions.items()]
    lines += [f"sha256 {hashlib.sha256((outdir / f).read_bytes()).hexdigest()}  {f}" for f in files]
    (outdir / "MANIFEST").write_text("\n".join(lines) + "\n")
    return commit, files


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--release", required=True, help="the release's tag, ooap-<major>.<minor>")
    ap.add_argument("--tree", default=str(ROOT), help="the ooap checkout (default: this one)")
    ap.add_argument("--parts", help=f"comma-separated, of {', '.join(PARTS)} (default: all the release has)")
    ap.add_argument("outdir")
    args = ap.parse_args(argv)
    parts = args.parts.split(",") if args.parts else None
    try:
        commit, files = make(args.tree, args.release, parts, args.outdir)
    except (OSError, VendorError) as e:
        print(f"make_vendor.py: {e}", file=sys.stderr)
        return 1
    print(f"make_vendor.py: {args.release} ({commit[:12]}): {len(files)} files and the MANIFEST in {args.outdir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
