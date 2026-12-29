#!/usr/bin/env python3
"""make_fw.py: build the OO-AP's firmware image from the microcode and the constant ROM (AP6; contract (b)).

    tools/make_fw.py --build N (--release ooap-X.Y | --dev) [--source ucode/bank0.uc] [--mc FILE] [--calls FILE]
                     [--listing FILE] OUTDIR

It assembles bank 0 (uasm.py, with crom.py's ROM), wraps the `.MC` in the device protocol's OOFW header, and writes
OUTDIR/ap-<major>.<minor>.<build>.fw, the version the host contract's in contracts/VERSIONS (the plan's question
16). A release image is built from a tagged commit with no changes to tracked files (--release); --dev builds from
the tree as it is, for tests and work in progress, and is never released. It loads the image back as a card would
(mcfile.py) before it writes it. --mc writes the bare `.MC` too: what a consumer vendors as `ap.mc`. --calls writes
the call table's symbols, calls.sym, that an overlay assembles against (uasm.py --import).

The call table is held to the frozen one, contracts/calls.sym (the last release's, copied there at each release):
an entry keeps its number and name, and its depth and what it changes only shrink; new entries go at the end. A
build that breaks it is refused, since it would break the overlays already shipped against that table; so is a tree
with a call table (ucode/calls.uc) and no frozen one. A release (--release) must carry its own table as the frozen
one: it is refused unless contracts/calls.sym is the table it builds, entry for entry. So the release's step is to
write it first, `make_fw.py --build 0 --dev --calls contracts/calls.sym OUTDIR`, and commit it before the tag
(AGENTS.md, "A release").
"""

import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_pin  # noqa: E402
import make_vendor  # noqa: E402
import mcfile  # noqa: E402
import uasm  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE = ROOT / "ucode" / "bank0.uc"
FROZEN = pathlib.Path("contracts") / "calls.sym"


def host_version(tree=ROOT):
    """The host contract's (major, minor), from contracts/VERSIONS."""
    v = check_pin.parse_versions((pathlib.Path(tree) / "contracts" / "VERSIONS").read_text())["host"]
    if v is None:
        raise ValueError("contracts/VERSIONS names no host version")
    return v


def same_table(calls, frozen):
    """Whether the built table is the frozen one entry for entry: number, name, depth, changes and noreturn."""
    def key(cs):
        return sorted((c.addr, c.name, c.depth, frozenset(c.changes), c.returns) for c in cs)
    return key(calls) == key(frozen.values())


def build(build_no, source=SOURCE, tree=ROOT, frozen=None, release=False):
    """(image bytes, the assembly's Result, (major, minor)). frozen is the frozen call table's file, by default
    the tree's contracts/calls.sym. Raises ValueError for a table that breaks it, for a tree with a call table
    and no frozen one, and with release, for a frozen table that isn't the one built."""
    tree = pathlib.Path(tree)
    version = host_version(tree)
    r = uasm.assemble(source)
    frozen = tree / FROZEN if frozen is None else pathlib.Path(frozen)
    if frozen.is_file():
        table = uasm.read_calls(frozen)
        broken = uasm.check_frozen(r.calls, table)
        if broken:
            raise ValueError(f"the call table breaks {frozen.name}, the frozen one: " + "; ".join(broken))
        if release and not same_table(r.calls, table):
            raise ValueError(f"{FROZEN} isn't the table this release builds: write it with --calls {FROZEN} and "
                             "commit it before the tag (AGENTS.md, \"A release\")")
    elif r.calls or (tree / "ucode" / "calls.uc").is_file():
        raise ValueError(f"{frozen} is missing: a firmware with a call table is held to the frozen one")
    image = mcfile.pack_fw(r.mc, version, build_no)
    fw = mcfile.parse_fw(image)
    if (fw.mc.words, fw.mc.mapping, fw.mc.crom) != (r.mc.words, r.mc.mapping, r.mc.crom):
        raise mcfile.LoadError("the image doesn't load back as it was built")
    return image, r, version


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--build", type=int, required=True, help="the build number, 0-65535")
    how = ap.add_mutually_exclusive_group(required=True)
    how.add_argument("--release", help="the tag this tree must be at, ooap-<major>.<minor>")
    how.add_argument("--dev", action="store_true", help="build from the tree as it is: never a release")
    ap.add_argument("--source", type=pathlib.Path, default=SOURCE)
    ap.add_argument("--mc", type=pathlib.Path, help="write the bare .MC here too")
    ap.add_argument("--calls", type=pathlib.Path, help="write the call table's symbols, calls.sym, here too")
    ap.add_argument("--listing", type=pathlib.Path)
    ap.add_argument("outdir", type=pathlib.Path)
    args = ap.parse_args(argv)
    try:
        if args.release:
            make_vendor.release_commit(ROOT, args.release)
        image, r, (major, minor) = build(args.build, args.source, release=bool(args.release))
    except uasm.AsmError as e:
        for msg in e.errors:
            print(msg, file=sys.stderr)
        return 1
    except (OSError, ValueError, make_vendor.VendorError, mcfile.LoadError, check_pin.PinError) as e:
        print(f"make_fw.py: {e}", file=sys.stderr)
        return 1
    args.outdir.mkdir(parents=True, exist_ok=True)
    out = args.outdir / f"ap-{major}.{minor}.{args.build}.fw"
    out.write_bytes(image)
    if args.mc:
        args.mc.write_bytes(mcfile.pack_mc(r.mc))
    if args.calls:
        args.calls.write_text(uasm.write_calls(r.calls, r.mc.revision))
    if args.listing:
        args.listing.write_text(r.listing)
    print(f"make_fw.py: {out}: host {major}.{minor} build {args.build}, {len(r.mc.words)} words, "
          f"{len(r.mc.mapping)} mapping entries, {r.mc.calls} call-table entries, "
          f"{len(r.mc.crom)} bytes of constant ROM"
          + ("" if args.release else " (--dev: not a release)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
