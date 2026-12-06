#!/usr/bin/env python3
"""Make the OO-AP's test vectors (contracts/vectors.md) from the reference model, or check the committed ones.

    tools/vecgen.py [--commit SHA] OUTDIR     write the small set: OUTDIR/edge/, OUTDIR/basic/, README.md, SHA256SUMS
    tools/vecgen.py --check VECDIR            regenerate it with the commit its files name, and compare byte for byte

AP3's set: the basic operations of ref.exact. "edge" holds chosen cases, "basic" seeded random ones; a file is one
operation, one mode and one operands' format. Without --commit the commit is the checkout's HEAD. The standard
library only (ref.exact is too).
"""

import argparse
import hashlib
import pathlib
import random
import struct
import subprocess
import sys
import tempfile
from fractions import Fraction as F

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ref import exact as x  # noqa: E402

MAGIC = b"OOAPVEC\0"
MAJOR, MINOR = 0, 1                 # contract (c)'s version these files follow
HEADER_LEN, RECORD_LEN = 128, 96
SOURCE_REF = 1
SEED_BASE = 0x00A0_0300_0000_0000   # "AP3": a file's seed is this plus its operation, mode and format

FLOATS = (x.MBF32, x.IEEE32, x.MBF40)
BINARY = (x.FADD, x.FSUB, x.FMUL, x.FDIV)
UNARY = (x.FSQRT, x.FINT, x.FTRUNC)
FIXED_OPS = (x.FXMUL, x.FXDIV, x.FXRECIP)
RANDOM_BINARY, RANDOM_UNARY, RANDOM_FLD, RANDOM_FIXED = 96, 32, 4, 256


# --- The file format ------------------------------------------------------------------------------------------------

def mode_name(mode):
    return ("ne" if mode & x.ROUND else "mbf") + ("-single" if mode & x.SINGLE else "")


def file_name(op, mode, fmt):
    return f"{x.OP_NAMES[op]}-{mode_name(mode)}-{x.FORMAT_NAMES[fmt]}.vec"


def pack_header(op, mode, fmt, count, seed, commit, set_name):
    if len(commit) != 40:
        raise ValueError(f"a commit is 40 hex digits, not {commit!r}")
    h = bytearray(HEADER_LEN)
    h[0:8] = MAGIC
    struct.pack_into("<BBHHHHBBIQ", h, 8, MAJOR, MINOR, HEADER_LEN, RECORD_LEN, 0, op, mode, fmt, count, seed)
    h[32:72] = commit.encode("ascii")
    h[72:72 + len(set_name)] = set_name.encode("ascii")
    h[104] = SOURCE_REF
    return bytes(h)


def pack_record(op, mode, fmt, a, b, result, errcode, result_fmt):
    r = bytearray(RECORD_LEN)
    struct.pack_into("<HBB", r, 0, op, mode, fmt)
    r[4:12] = pad8(a)
    r[12:20] = pad8(b)
    r[20:28] = pad8(result)
    r[36] = errcode
    r[37] = 0                       # exactness: bit for bit
    r[38] = result_fmt
    return bytes(r)


def pad8(b):
    b = bytes(b)
    if len(b) > 8:
        raise ValueError("an operand is 8 bytes at most")
    return b + bytes(8 - len(b))


def read_vec(path):
    """A file's header as a dict, and its records as dicts. Raises ValueError if it isn't contract (c)'s."""
    data = pathlib.Path(path).read_bytes()
    if data[0:8] != MAGIC:
        raise ValueError(f"{path}: not a vectors file")
    major, minor, hlen, rlen, flags, op, mode, fmt, count, seed = struct.unpack_from("<BBHHHHBBIQ", data, 8)
    if (hlen, rlen) != (HEADER_LEN, RECORD_LEN) or len(data) != hlen + count * rlen:
        raise ValueError(f"{path}: lengths don't agree")
    head = {"major": major, "minor": minor, "flags": flags, "op": op, "mode": mode, "fmt": fmt, "count": count,
            "seed": seed, "commit": data[32:72].decode("ascii"), "set": data[72:104].rstrip(b"\0").decode("ascii"),
            "source": data[104]}
    recs = []
    for i in range(count):
        r = data[hlen + i * rlen: hlen + (i + 1) * rlen]
        op_, mode_, fmt_ = struct.unpack_from("<HBB", r, 0)
        recs.append({"op": op_, "mode": mode_, "fmt": fmt_, "a": r[4:12], "b": r[12:20], "result": r[20:28],
                     "result2": r[28:36], "errcode": r[36], "exact": r[37], "result_fmt": r[38],
                     "cycles": struct.unpack_from("<I", r, 40)[0], "text": r[48:80]})
    return head, recs


# --- Operands -------------------------------------------------------------------------------------------------------

def float_bytes(fmt, sign, power, mant):
    """A float's bytes from its parts: the value is 0.1mmm... x 2^power, mant the bits after the first."""
    if fmt == x.MBF32:
        return bytes([mant & 0xFF, (mant >> 8) & 0xFF, ((mant >> 16) & 0x7F) | sign << 7, power + 128])
    if fmt == x.MBF40:
        return bytes([power + 128, ((mant >> 24) & 0x7F) | sign << 7, (mant >> 16) & 0xFF, (mant >> 8) & 0xFF,
                      mant & 0xFF])
    if fmt == x.IEEE32:
        return x.ieee32_bytes(sign, power + 126, mant)[:4]
    raise ValueError(fmt)


def power_range(fmt):
    return (-125, 128) if fmt == x.IEEE32 else (-127, 127)


def random_float(rng, fmt, near=None):
    """A random float in fmt: mostly within 2^+-20, sometimes anywhere; near=p puts its power within 35 of p."""
    lo, hi = power_range(fmt)
    if near is not None:
        power = near + rng.randint(-35, 35)
    elif rng.random() < 0.75:
        power = rng.randint(-20, 20)
    else:
        power = rng.randint(lo, hi)
    power = max(lo, min(hi, power))
    bits = 31 if fmt == x.MBF40 else 23
    return float_bytes(fmt, rng.getrandbits(1), power, rng.getrandbits(bits))


def power_of(fmt, data):
    v = x.decode(fmt, data)
    return x.floor_log2(abs(v)) + 1 if isinstance(v, F) and v != 0 else 0


def try_encode(fmt, v):
    try:
        return x.encode(fmt, v)[:x.FORMAT_BYTES[fmt]]
    except x.ModelError:
        return None


U24, H24, U32, H32 = F(1, 2 ** 23), F(1, 2 ** 24), F(1, 2 ** 31), F(1, 2 ** 32)
MAX24, MAX32 = x.max_value(24), x.max_value(32)


def float_specials(fmt):
    """Operands that only a format's bytes can say: IEEE32's infinities, NaN, denormal and -0; MBF's zero
    with a mantissa; the format's own max and least."""
    if fmt == x.IEEE32:
        return [x.ieee32_bytes(0, 255, 0)[:4], x.ieee32_bytes(1, 255, 0)[:4], x.ieee32_bytes(0, 255, 0x400000)[:4],
                x.ieee32_bytes(0, 0, 1)[:4], x.ieee32_bytes(1, 0, 0)[:4], x.ieee32_bytes(0, 254, 0x7FFFFF)[:4],
                x.ieee32_bytes(0, 253, 0)[:4], x.ieee32_bytes(1, 1, 0)[:4]]
    if fmt == x.MBF32:
        return [bytes.fromhex("ffffff00"), bytes.fromhex("ffff7fff"), bytes.fromhex("000000" "01")]
    if fmt == x.MBF40:
        return [bytes.fromhex("00ffffffff"), bytes.fromhex("ff7fffffff"), bytes.fromhex("0100000000")]
    return []


def least(fmt):
    return F(1, 2 ** 126) if fmt == x.IEEE32 else x.TINY


def edge_pairs(fmt):
    """(A, B) values for the binary operations: ties, alignment, cancellation, the range's edges, zero."""
    t = least(fmt)
    m = MAX32 if fmt == x.MBF40 else MAX24
    pairs = [
        (F(5, 2), F(3, 2)), (F(1), F(-1)), (F(-1), F(1)), (F(1), F(3)), (F(2), F(3)), (F(10), F(3)), (F(1), F(10)),
        # ties at 24 bits, and at 32 for MBF40
        (F(1), H24), (1 + U24, H24), (F(1), H24 + F(1, 2 ** 40)), (F(1), -H24 / 2), (F(-1), -H24),
        (F(1), H32), (1 + U32, H32), (F(1), -H32 / 2),
        (1 + F(1, 2 ** 12), 1 + F(1, 2 ** 12)), (1 + F(1, 2 ** 16), 1 + F(1, 2 ** 16)),
        # alignment of 24, 32, 40 bits and more; cancellation
        (F(1), F(1, 2 ** 40)), (F(1), -F(1, 2 ** 40)), (F(1, 2 ** 40), F(1)), (F(1), F(1, 2 ** 60)),
        (F(3, 4), F(3, 4)), (1 + U24, F(-1)), (m, m), (m, -m), (-m, -m),
        # the range
        (m, F(2)), (-m, F(2)), (m, F(1, 2)), (F(2 ** 126), F(2 ** 126)), (F(2 ** 64), F(2 ** 64)),
        (F(1, 2 ** 64), F(1, 2 ** 64)), (F(1, 2 ** 100), F(1, 2 ** 40)), (t, F(1, 2)), (t, F(2)), (t, -t),
        (F(1, 2 ** 63), F(2 ** 64)), (m, 1 / m),
        # zero and division by zero
        (F(1), F(0)), (F(0), F(1)), (F(0), F(0)), (F(-5, 2), F(0)),
    ]
    # GW-BASIC's quirks in MBF mode (docs/ref.md): an FMUL past a half taken for a tie, an FADD's sticky bit lost on a
    # carry, an FADD 25 bits apart, an FSUB that takes the extension byte whole; and FMUL's signed overflow after
    # $AEXPS, as real GW-BASIC 3.22 gives it
    pairs += [tuple(x.decode(x.MBF32, bytes.fromhex(h)) for h in pair) for pair in
              (("3ebb4f81", "6cb22081"), ("4b3a7d81", "629d2b7d"), ("00000081", "01008068"), ("b3ac2781", "0e893d7c"),
               ("0000c0ff", "00004081"))]
    core = [F(0), F(1), F(-3, 2), m, t]
    pairs += [(a, b) for a in core for b in core]
    out = []
    for a, b in pairs:
        ea, eb = try_encode(fmt, a), try_encode(fmt, b)
        if ea is not None and eb is not None:
            out.append((ea, eb))
    one, two = try_encode(fmt, 1), try_encode(fmt, 2)
    for s in float_specials(fmt):
        out += [(s, one), (two, s)]
    return dedupe(out)


def compare_pairs(fmt):
    """FCMP's: equal, either sign, a last bit apart, zero against MBF's zero with a mantissa, the range's ends."""
    t = least(fmt)
    m = MAX32 if fmt == x.MBF40 else MAX24
    ulp = U32 if fmt == x.MBF40 else U24
    pairs = [(F(1), F(1)), (F(-1), F(1)), (F(1), F(-1)), (F(1), 1 + ulp), (1 + ulp, F(1)), (-1 - ulp, F(-1)),
             (F(-1), -1 - ulp), (F(0), F(0)), (F(0), t), (-t, F(0)), (t, -t), (m, -m), (-m, m), (m, m), (F(-2), F(-3)),
             (F(3), F(2)), (F(1, 2), F(2))]
    out = [(try_encode(fmt, a), try_encode(fmt, b)) for a, b in pairs]
    out = [(a, b) for a, b in out if a is not None and b is not None]
    zero, one = try_encode(fmt, 0), try_encode(fmt, 1)
    for s in float_specials(fmt):
        out += [(zero, s), (s, one)]
    return dedupe(out)


def edge_singles(fmt):
    """Values for the unary operations and FLD: integer boundaries, roots, the range's edges."""
    t = least(fmt)
    m = MAX32 if fmt == x.MBF40 else MAX24
    vals = [F(0), F(1), F(-1), F(1, 2), F(-1, 2), F(3, 2), F(-3, 2), F(5, 2), F(-5, 2), F(2), F(3), F(4), F(10),
            F(13421773, 2 ** 27),                           # 0.1, rounded to 24 bits
            1 - H24, -(1 - H24), F(2 ** 23) - F(1, 2), F(2 ** 23) + F(1, 2), F(2 ** 24), F(2 ** 31) - 1,
            F(-2 ** 31), F(2 ** 31), F(2 ** 100), -F(2 ** 100) - F(2 ** 77), m, -m, t, -t, F(2 ** 15), F(-2 ** 15),
            F(127), F(-129), F(32768), 1 + H24, 1 + H32, 1 + U24, F(1, 2 ** 17), F(-1, 2 ** 17)]
    out = [e for e in (try_encode(fmt, v) for v in vals) if e is not None]
    return dedupe(out + float_specials(fmt))


def edge_loads(fmt):
    """FLD's operands in each format: the ones that round, saturate or flag."""
    if fmt in FLOATS:
        t = least(fmt)
        m = MAX32 if fmt == x.MBF40 else MAX24
        vals = [F(0), F(1), F(-1), F(-1, 2), F(3, 2), F(-5, 2), F(13421773, 2 ** 27), 1 + H24, -(1 + H24), 1 + H32,
                1 + U24, F(2 ** 15), F(-2 ** 15), F(127), F(-129), F(2 ** 31) - 1, F(-2 ** 31), F(2 ** 31),
                F(2 ** 100), m, -m, t, F(1, 2 ** 17), F(-1, 2 ** 17)]
        return dedupe([e for e in (try_encode(fmt, v) for v in vals) if e is not None] + float_specials(fmt))
    if fmt == x.MBF64:
        vals = [F(0), F(1), F(-1), F(5, 2), 1 + H24, -(1 + H24), 1 + H24 + F(1, 2 ** 55), 1 + U24 + H24,
                1 + H32, -(1 + H32), 1 + U32 + H32, 1 + F(1, 2 ** 40), F(6004799503160661, 2 ** 54),  # 1/3
                x.HUGE - x.HUGE / 2 ** 56, -(x.HUGE - x.HUGE / 2 ** 56), x.TINY, x.TINY * (1 + F(1, 2 ** 50))]
        return dedupe([x.encode(x.MBF64, v) for v in vals] + [bytes.fromhex("ffffffffffffff00")])
    lo, hi = x.INT_RANGE[fmt]
    if fmt == x.FIXED:
        raws = [0, 1, -1, 65536, -65536, 32768, -32768, hi, lo, 3 << 16 | 0x4000, (1 << 24) + 1, -(1 << 24) - 3]
        return dedupe([n.to_bytes(4, "little", signed=True) for n in raws])
    vals = {0, 1, -1, hi, lo, hi - 1, lo + 1, 5, -100}
    if fmt == x.INT32:
        vals |= {(1 << 24) + 1, (1 << 24) + 3, -(1 << 24) - 1, 123456789, (1 << 31) - 129, (1 << 31) - 128}
    return dedupe([n.to_bytes(x.FORMAT_BYTES[fmt], "little", signed=True) for n in sorted(vals)])


def random_load(rng, fmt):
    if fmt in FLOATS:
        return random_float(rng, fmt)
    if fmt == x.MBF64:
        power = rng.randint(-20, 20) if rng.random() < 0.75 else rng.randint(-127, 127)
        mant = rng.getrandbits(55)
        return (mant & ((1 << 48) - 1)).to_bytes(6, "little") + bytes([((mant >> 48) & 0x7F) | rng.getrandbits(1)
                                                                        << 7, power + 128])
    n = rng.getrandbits(8 * x.FORMAT_BYTES[fmt])
    return n.to_bytes(x.FORMAT_BYTES[fmt], "little")


def edge_fixed(op):
    lo, hi, one = -2 ** 31, 2 ** 31 - 1, 65536
    if op == x.FXRECIP:
        return [(v & 0xFFFFFFFF, 0) for v in (0, 1, 2, 3, -1, one, -one, lo, hi, 0x10000 + 1, 0x7FFF)]
    pairs = [(one, one), (-one, 3 * one // 2), (lo, 1), (lo, -1), (hi, hi), (lo, lo), (lo, 0), (-1, 0), (0, 0),
             (one, 0), (-one, 0), (0, one), (-1, 1), (1, -1), (hi, 1), (hi, -1), (3 * one, 2 * one)]
    for b in (1, 5, one, 0x7FFF, 0x123456):
        pairs += [(b << 14, b), ((b << 14) - 1, b), (-(b << 14), b), (-(b << 14) + 1, b), (b << 14, -b),
                  ((b << 14) - 1, -b)]
    return [(a & 0xFFFFFFFF, b & 0xFFFFFFFF) for a, b in pairs if -2 ** 31 <= a < 2 ** 31]


def random_fixed(rng):
    def one():
        n = rng.getrandbits(rng.randint(1, 32))
        return -n if rng.getrandbits(1) else n
    return [(one() & 0xFFFFFFFF, one() & 0xFFFFFFFF) for _ in range(RANDOM_FIXED)]


def dedupe(items):
    seen, out = set(), []
    for it in items:
        if it not in seen:
            seen.add(it)
            out.append(it)
    return out


# --- The set ----------------------------------------------------------------------------------------------------------

def records_for(op, mode, fmt, cases):
    """cases: (A, B, result format). Each answered by ref.exact."""
    out = []
    for a, b, rfmt in cases:
        result, err = x.execute(op, mode, fmt, a, b, rfmt)
        out.append(pack_record(op, mode, fmt, a, b, result, err, rfmt))
    return out


def plan():
    """Every file of the small set: (set, op, mode, fmt, seed, cases)."""
    files = []
    for op in BINARY + (x.FCMP,) + UNARY:
        for mode in x.MODES:
            for fmt in FLOATS:
                rfmt = x.INT8 if op == x.FCMP else fmt
                seed = SEED_BASE + (op << 16) + (mode << 8) + fmt
                rng = random.Random(seed)
                if op in UNARY:
                    edge = [(bytes(4), v, rfmt) for v in edge_singles(fmt)]
                    rand = [(bytes(4), random_float(rng, fmt), rfmt) for _ in range(RANDOM_UNARY)]
                else:
                    edge = [(a, b, rfmt) for a, b in (compare_pairs(fmt) if op == x.FCMP else edge_pairs(fmt))]
                    count = RANDOM_UNARY if op == x.FCMP else RANDOM_BINARY
                    rand = []
                    for _ in range(count):
                        a = random_float(rng, fmt)
                        near = power_of(fmt, a) if op in (x.FADD, x.FSUB, x.FCMP) else None
                        rand.append((a, random_float(rng, fmt, near), rfmt))
                files.append(("edge", op, mode, fmt, 0, edge))
                files.append(("basic", op, mode, fmt, seed, rand))
    for mode in x.MODES:
        for fmt in sorted(x.FORMAT_NAMES):
            seed = SEED_BASE + (x.FLD << 16) + (mode << 8) + fmt
            rng = random.Random(seed)
            rand = [random_load(rng, fmt) for _ in range(RANDOM_FLD)]
            files.append(("edge", x.FLD, mode, fmt, 0, [(a, b"", r) for a in edge_loads(fmt) for r in range(8)]))
            files.append(("basic", x.FLD, mode, fmt, seed, [(a, b"", r) for a in rand for r in range(8)]))
    for op in FIXED_OPS:
        seed = SEED_BASE + (op << 16) + x.FIXED
        rng = random.Random(seed)

        def opbuf(a, b):
            return a.to_bytes(4, "little") + b.to_bytes(4, "little")
        files.append(("edge", op, 0, x.FIXED, 0, [(opbuf(a, b), b"", x.FIXED) for a, b in edge_fixed(op)]))
        rand = random_fixed(rng)
        if op == x.FXRECIP:
            rand = [(a, 0) for a, _ in rand]
        files.append(("basic", op, 0, x.FIXED, seed, [(opbuf(a, b), b"", x.FIXED) for a, b in rand]))
    return files


def generate(outdir, commit):
    """Write the small set into outdir. Returns [(relative path, records, sha256)]."""
    outdir = pathlib.Path(outdir)
    listing = []
    for set_name, op, mode, fmt, seed, cases in plan():
        recs = records_for(op, mode, fmt, cases)
        data = pack_header(op, mode, fmt, len(recs), seed, commit, set_name) + b"".join(recs)
        rel = f"{set_name}/{file_name(op, mode, fmt)}"
        path = outdir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        listing.append((rel, len(recs), hashlib.sha256(data).hexdigest(), len(data)))
    listing.sort()
    sums = "".join(f"{h}  {rel}\n" for rel, _, h, _ in listing)
    (outdir / "SHA256SUMS").write_text(sums)
    (outdir / "README.md").write_text(readme(listing, commit, hashlib.sha256(sums.encode()).hexdigest()))
    return listing


def readme(listing, commit, sums_hash):
    total_recs = sum(n for _, n, _, _ in listing)
    total_bytes = sum(b for _, _, _, b in listing)
    lines = [
        "# The OO-AP's test vectors: the small set",
        "",
        f"Made by `tools/vecgen.py` from the reference model (`ref.exact`) at ooap commit `{commit}`; don't edit "
        "them, change the model or the generator and run it again. The format is "
        "[contract (c)](../contracts/vectors.md), version " + f"{MAJOR}.{MINOR}.",
        "",
        "- **`edge/`:** chosen cases: ties in each mode, alignment past 24, 32 and 40 bits, total cancellation, "
        "the range's edges, zero, divide by zero, IEEE32's specials, every integer format's limits, and the "
        "fixed-point clamp on both sides.",
        "- **`basic/`:** seeded random cases; each file's header holds its seed.",
        "- **Every record is exact (exactness 0):** AP3's operations are all bit for bit against `ref.exact`, "
        "whose MBF mode takes FADD, FSUB, FMUL and FDIV from GW-BASIC's own steps (`ref.gw`). "
        "No transcendental is here yet, so there are no error distributions to record.",
        "- **The check:** `tools/vecgen.py --check vectors` makes the set again and compares it byte for byte "
        "(`tools/check.sh` runs it).",
        "",
        f"{len(listing)} files, {total_recs} records, {total_bytes} bytes. `SHA256SUMS` holds each file's sum "
        "(`sha256sum -c SHA256SUMS`); its own sha256 is",
        f"`{sums_hash}`.",
        "",
        "| File | Records | sha256 |",
        "|---|---:|---|",
    ]
    lines += [f"| `{rel}` | {n} | `{h}` |" for rel, n, h, _ in listing]
    return "\n".join(lines) + "\n"


def check(vecdir):
    """Regenerate the set with the commit its files name, and compare. Returns a list of differences."""
    vecdir = pathlib.Path(vecdir)
    vecs = sorted(vecdir.rglob("*.vec"))
    if not vecs:
        return [f"{vecdir}: no vectors"]
    commits = {read_vec(p)[0]["commit"] for p in vecs}
    if len(commits) != 1:
        return [f"the files name {len(commits)} commits: {sorted(commits)}"]
    problems = []
    with tempfile.TemporaryDirectory() as tmp:
        generate(tmp, commits.pop())
        tmp = pathlib.Path(tmp)
        have = {p.relative_to(vecdir).as_posix() for p in vecdir.rglob("*") if p.is_file()}
        want = {p.relative_to(tmp).as_posix() for p in tmp.rglob("*") if p.is_file()}
        for rel in sorted(have - want):
            problems.append(f"{rel}: not made by vecgen")
        for rel in sorted(want - have):
            problems.append(f"{rel}: missing")
        for rel in sorted(have & want):
            if (vecdir / rel).read_bytes() != (tmp / rel).read_bytes():
                problems.append(f"{rel}: differs")
    return problems


def head_commit():
    try:
        r = subprocess.run(["git", "-c", "safe.directory=*", "-C", str(ROOT), "rev-parse", "HEAD"],
                           capture_output=True, text=True, check=True)
        return r.stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "0" * 40


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--commit")
    ap.add_argument("--check", action="store_true", help="check DIR instead of writing it")
    ap.add_argument("dir")
    args = ap.parse_args(argv)
    if args.check:
        problems = check(args.dir)
        for p in problems:
            print(f"vecgen.py: {p}", file=sys.stderr)
        if not problems:
            n = len(list(pathlib.Path(args.dir).rglob("*.vec")))
            print(f"vecgen.py: {n} files match the reference model byte for byte")
        return 1 if problems else 0
    listing = generate(args.dir, args.commit or head_commit())
    print(f"vecgen.py: {len(listing)} files, {sum(n for _, n, _, _ in listing)} records")
    return 0


if __name__ == "__main__":
    sys.exit(main())
