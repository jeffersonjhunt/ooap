#!/usr/bin/env python3
"""Write ooap.inc (ca65) and ooap.h (C) from contracts/host.toml, contract (a)'s table.

    tools/gen_host.py [--table contracts/host.toml] [--commit SHA] OUTDIR

The headers name the host contract's version and the ooap commit they were made from. Without --commit, the
commit is the checkout's HEAD, or "unknown" outside a git checkout. The standard library only.
"""

import argparse
import pathlib
import re
import subprocess
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
TABLE = ROOT / "contracts" / "host.toml"
NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
INC_COL = 24        # where ooap.inc's "=" goes
INC_DOC_COL = 48    # and its comments


class TableError(Exception):
    pass


def load(path):
    """Read and check the table. Returns (contract, groups)."""
    with open(path, "rb") as f:
        data = tomllib.load(f)
    contract = data.get("contract")
    if not contract:
        raise TableError("no [contract]")
    for key in ("name", "major", "minor", "prefix"):
        if key not in contract:
            raise TableError(f"[contract] has no {key}")
    groups = data.get("group", [])
    seen = {}
    for g in groups:
        for key in ("id", "title"):
            if key not in g:
                raise TableError(f"a group has no {key}")
        for it in g.get("item", []):
            name = it.get("name")
            if not isinstance(name, str) or not NAME_RE.match(name):
                raise TableError(f"group {g['id']}: bad name {name!r}")
            if name in seen:
                raise TableError(f"{name} is in groups {seen[name]} and {g['id']}")
            seen[name] = g["id"]
            value = it.get("value")
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 0xFFFFFFFF:
                raise TableError(f"{name}: bad value {value!r}")
            if "doc" not in it:
                raise TableError(f"{name} has no doc")
            if radix(g, it) not in ("hex", "dec"):
                raise TableError(f"{name}: bad radix")
            if "base" in g and value > 0x7F:
                raise TableError(f"{name}: a register past the card's own 128 bytes")
    return contract, groups


def radix(group, item):
    return item.get("radix", group.get("radix", "hex"))


def digits(group, item):
    return item.get("digits", group.get("digits", 2))


def number(group, item, lang):
    """An item's value as the language writes it."""
    v = item["value"]
    if radix(group, item) == "dec":
        return str(v)
    hexits = f"{v:0{digits(group, item)}X}"
    return "$" + hexits if lang == "inc" else "0x" + hexits


def expression(group, item, lang):
    """The value as defined: a number, or base + offset for a register."""
    n = number(group, item, lang)
    if "base" in group:
        return f"{group['base']} + {n}" if lang == "inc" else f"({group['base']} + {n})"
    return n


def head_comment(contract, commit, lang):
    lines = [
        f"{'ooap.inc' if lang == 'inc' else 'ooap.h'}: the OO-AP's host interface, contract (a)",
        f"host contract {contract['major']}.{contract['minor']}, ooap commit {commit}",
        "Made by ooap's tools/gen_host.py from contracts/host.toml; don't edit it, change the table.",
        "The includer defines OOAP, the module's block ($F85000), before it uses a register's name.",
        "OOAP_ID, OOAP_ID_V1 and OOAP_DEVICE are the machine's (oo-2's backplane.inc).",
    ]
    return lines


def make_inc(contract, groups, commit):
    p = contract["prefix"]
    out = ["; " + s for s in head_comment(contract, commit, "inc")]
    out += ["", ".ifndef OOAP_INC_", "OOAP_INC_ = 1", ""]
    out.append(pad(f"{p}HOST_MAJOR", INC_COL) + "= " + pad(str(contract["major"]), INC_DOC_COL - INC_COL - 2)
               + "; the host contract's version")
    out.append(pad(f"{p}HOST_MINOR", INC_COL) + "= " + str(contract["minor"]))
    for g in groups:
        out += ["", f"; {g['title']}"]
        for it in g.get("item", []):
            name = p + it["name"]
            expr = expression(g, it, "inc")
            if it.get("machine"):
                out.append(f"; {name} = {expr}: the machine's name, defined by oo-2's backplane.inc")
                continue
            out.append(pad(name, INC_COL) + "= " + pad(expr, INC_DOC_COL - INC_COL - 2) + "; " + it["doc"])
    out += ["", ".endif", ""]
    return "\n".join(out)


def make_h(contract, groups, commit):
    p = contract["prefix"]
    out = ["/*"] + [" * " + s for s in head_comment(contract, commit, "h")] + [" */"]
    out += ["", "#ifndef OOAP_H_", "#define OOAP_H_", ""]
    out.append(f"#define {p}HOST_MAJOR {contract['major']}  /* the host contract's version */")
    out.append(f"#define {p}HOST_MINOR {contract['minor']}")
    for g in groups:
        out += ["", f"/* {g['title']} */"]
        for it in g.get("item", []):
            name = p + it["name"]
            line = f"#define {pad(name, INC_COL - 8)} {pad(expression(g, it, 'h'), 16)} /* {it['doc']} */"
            if it.get("machine"):
                out += [f"#ifndef {name}", line, "#endif"]
            else:
                out.append(line)
    out += ["", "#endif /* OOAP_H_ */", ""]
    return "\n".join(out)


def pad(s, width):
    return s + " " * max(1, width - len(s))


def head_commit():
    try:
        r = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "rev-parse", "HEAD"],
                           capture_output=True, text=True, check=True)
        return r.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--table", default=str(TABLE))
    ap.add_argument("--commit")
    ap.add_argument("outdir")
    args = ap.parse_args(argv)
    try:
        contract, groups = load(args.table)
    except (OSError, tomllib.TOMLDecodeError, TableError) as e:
        print(f"gen_host.py: {e}", file=sys.stderr)
        return 1
    commit = args.commit or head_commit()
    out = pathlib.Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "ooap.inc").write_text(make_inc(contract, groups, commit))
    (out / "ooap.h").write_text(make_h(contract, groups, commit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
