#!/usr/bin/env python3
"""Make the OO-AP's test vectors (contracts/vectors.md) from the reference model, or check the committed ones.

    tools/vecgen.py [--commit SHA] OUTDIR     write the small set: OUTDIR/edge/, OUTDIR/basic/, README.md, SHA256SUMS
    tools/vecgen.py --check VECDIR            regenerate it with the commit its files name, and compare byte for byte

AP3's set: the basic operations of ref.exact. "edge" holds chosen cases, "basic" seeded random ones; a file is one
operation, one mode and one operands' format. AP5 adds FTOA and ATOF (in MBF mode with SINGLE GW-BASIC's STR$ and
VAL; in the others the shortest digits and the correctly rounded read; in "edge" and "basic"), the transcendentals'
bounds against their true values ("bound": chosen and seeded cases in one file, exactness n), and the same operands
answered bit for bit by ref.card ("card"). Without --commit the commit is the checkout's HEAD.

A file keeps the commit that made it while its bytes would be the same: writing into a folder that holds the set
already rewrites only the files whose records change, so the files contract (d)'s data answer (by their CRC-32)
stay as they are. The check makes each file again with the commit it names. The transcendentals take mpmath, so
this runs in the tools' virtualenv (README).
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
from ref import card  # noqa: E402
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


def pack_record(op, mode, fmt, a, b, result, errcode, result_fmt, result2=b"", exact=0, text=b""):
    r = bytearray(RECORD_LEN)
    struct.pack_into("<HBB", r, 0, op, mode, fmt)
    r[4:12] = pad8(a)
    r[12:20] = pad8(b)
    r[20:28] = pad8(result)
    r[28:36] = pad8(result2)
    r[36] = errcode
    r[37] = exact                   # 0: bit for bit; n: within n ulps of the result, the true value rounded
    r[38] = result_fmt
    if len(text) > 31:
        raise ValueError("TEXT is 32 bytes, NUL-terminated")
    r[48:48 + len(text)] = text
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

def records_for(op, mode, fmt, cases, by_card=False):
    """cases: (A, B, result format), or (A, B, result format, text in). Each answered by ref.exact; a
    transcendental's record is its bound: the true value rounded, within bound() ulps. by_card: by ref.card
    instead, bit for bit."""
    out = []
    for case in cases:
        a, b, rfmt = case[:3]
        text = case[3] if len(case) > 3 else b""
        result, result2, err, text_out = (card.run if by_card else x.run)(op, mode, fmt, a, b, rfmt, text)
        exact = bound(op, mode, fmt, b) if op in x.TRANSCENDENTALS and not by_card else 0
        out.append(pack_record(op, mode, fmt, a, b, result, err, rfmt, result2, exact, text_out.rstrip(b"\0")))
    return out


# --- AP5: the transcendentals' bounds, FTOA and ATOF ------------------------------------------------------------------

TRIG = (x.FSIN, x.FCOS, x.FTAN)
TRIG_LIMIT = 2 ** 20                # the plan's bound holds for |x| <= 2^20; beyond, the error is recorded, not bound
RANDOM_TRANS, RANDOM_FTOA, RANDOM_ATOF = 64, 128, 128


def bound(op, mode, fmt, b):
    """A record's ulps: 1 (the plan's section 5), and 2 for FTAN near a pole, |cos x| < 2^-8 (the owner,
    2026-12-18)."""
    if op == x.FTAN:
        v, _ = x.load(fmt, pad8(b), mode)
        if abs(x.transcendental(x.FCOS, v, x.ROUND)[0]) < F(1, 256):
            return 2
    return 1


def trans_format(mode):
    """A transcendental's operands and result: MBF40 for the 32-bit register, MBF32 under SINGLE (stored exactly)."""
    return x.MBF32 if mode & x.SINGLE else x.MBF40


def trans_values(op, mode, rng):
    """(A, B) values, chosen then seeded: inside the bound's domain, and clear of the range's edges by far more than
    the bound, so a result within it has the same flags."""
    bits = 24 if mode & x.SINGLE else 32
    pi = F(884279719003555, 2 ** 48)                  # near pi; rounded to the register below
    chosen = [F(0), F(1), F(-1), F(1, 2), F(-1, 2), F(2), F(3), F(10), F(-10), F(100), F(1, 2 ** 20), F(-1, 2 ** 20),
              F(1, 2 ** 100), x.TINY, F(2 ** 19), F(2 ** 20), F(-2 ** 20), pi / 2, -pi / 2, pi, pi / 4, 3 * pi / 2,
              F(355, 113), F(710, 113) / 2, F(13, 10)]
    if op in TRIG:              # the operands nearest a multiple of pi/2 up to 2^20, 32 bits and 24 (docs/ref.md)
        chosen += [F(4081396326, 2 ** 13), F(12818829, 2 ** 4), -F(4081396326, 2 ** 13)]
    if op == x.FEXP:
        chosen = [F(0), F(1), F(-1), F(1, 2), F(-1, 2), F(10), F(-10), F(88), F(-88), F(89), F(-89), F(100),
                  F(-100), F(2 ** 30), F(-2 ** 30), F(1, 2 ** 40), F(-1, 2 ** 40), x.TINY, x.max_value(bits),
                  -x.max_value(bits), F(693147, 10 ** 6), F(45)]
    elif op == x.FLN:
        chosen = [F(1), F(2), F(1, 2), F(10), F(3), F(1, 3), F(2 ** 100), F(1, 2 ** 100), x.TINY,
                  x.max_value(bits), 1 + F(1, 2 ** 20), 1 - F(1, 2 ** 20), F(0), F(-1), -x.TINY, F(27183, 10000)]
    elif op == x.FATAN:
        chosen += [F(2 ** 100), -F(2 ** 100), x.max_value(bits), -x.max_value(bits)]
    pairs = []
    if op == x.FATAN2:
        ys = [F(0), F(1), F(-1), F(3), F(-4), F(1, 2 ** 60), F(2 ** 60), x.max_value(bits) / 4]
        pairs = [(y, xv) for y in ys for xv in (F(0), F(1), F(-1), F(4), F(-3), F(1, 2 ** 60), F(2 ** 60))]
        pairs += [(x.max_value(bits), x.max_value(bits))]  # the magnitude saturates: OVF
    else:
        pairs = [(F(0), v) for v in chosen]
    out = [(x.round_bits(a, bits, "even"), x.round_bits(b, bits, "even")) for a, b in pairs]
    for _ in range(RANDOM_TRANS):
        if op == x.FEXP:
            b = F(rng.randint(-88 * 2 ** 20, 88 * 2 ** 20), 2 ** 20)
        elif op == x.FLN:
            b = F(rng.getrandbits(bits) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(-120, 120)
        elif op in TRIG:
            b = F(rng.getrandbits(bits) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(-24, 20)
        else:
            b = F(rng.getrandbits(bits) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(-60, 60)
        if rng.getrandbits(1) and op != x.FLN:
            b = -b
        a = F(0)
        if op == x.FATAN2:
            a = F(rng.getrandbits(bits) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(-60, 60)
            a = -a if rng.getrandbits(1) else a
        out.append((x.round_bits(a, bits, "even"), x.round_bits(b, bits, "even")))
    if op in TRIG:
        out = [(a, b) for a, b in out if abs(b) <= TRIG_LIMIT]
    return out


def ftoa_values(rng, bits=24):
    """Values whose text tests FTOA: every power of ten, the fixed and E formats' boundaries, the digits' .5,
    trailing zeros, the range's ends; then seeded ones across the range and within 2^+-30. Singles, or with
    bits=32 the 32-bit register's values, with some that take all eleven digits."""
    vals = [F(0), F(1), F(-1), F(5, 2), F(-5, 2), F(1, 3), F(2, 3), F(-1, 3), F(1, 10), F(1, 100), F(15, 1000),
            F(1234567), F(12345678), F(9999999), F(10 ** 7), F(999999), F(1000000), F(16777215), F(16777216),
            F(9999999, 10), F(9999995, 10 ** 13), F(1, 10 ** 7), F(1, 10 ** 8), F(15, 10 ** 9), F(123456789, 10 ** 12),
            F(14142136, 10 ** 7), F(31415927, 10 ** 7), F(27182818, 10 ** 7), F(1, 2), F(1, 2 ** 20), F(2 ** 30),
            F(99999995, 10 ** 8), F(9999999, 10 ** 14), F(999999949, 1000), x.max_value(24), -x.max_value(24),
            x.TINY, -x.TINY, F(65536), F(-32768), F(1, 16), F(5, 4)]
    vals += [F(10) ** k for k in range(-38, 39)]
    if bits == 32:
        vals += [x.max_value(32), -x.max_value(32), F(4294967295), F(2 ** 32 + 4), F(12345678901), F(10 ** 10 + 2),
                 F(1, 3) * 10 ** 10, F(2, 3) * 10 ** 10]
    out = [x.round_bits(v, bits, "even") for v in vals]
    for _ in range(RANDOM_FTOA):
        power = rng.randint(-30, 30) if rng.random() < 0.75 else rng.randint(-127, 127)
        v = F(rng.getrandbits(bits - 1) | 1 << (bits - 1), 2 ** bits) * F(2) ** power
        out.append(-v if rng.getrandbits(1) else v)
    return dedupe(out)


ATOF_EDGE = ["0", "-0", "1", "-1", "+5", "  -3", ".5", "0.1", "1.5E+10", "1e5", "1E-5", "123.456", ".000001",
             "1E-38", "1.17549E-38", "2.938736E-39", "2.938735E-39", "1e-39", "1E-45", "1E38", "1.7E38",
             "1.701412E+38", "1.8E38", "1E39", "-1E39", "1E400", "1E-400", "9999999", "16777217", "33554433",
             "0.30000001", "1.0000000596046448", "3.14159265358979323846", "99999999999999999999",
             "123456789012345678901", "  12  ", "1,000", "12E3X", "1D2", "1D-2", "1E", "1E+", "1E-", "--1", "+-1",
             "1.2.3", "12abc", "", " ", "1 2 3", "1 . 5", "1E 2", "1.5!", "100%", "2.5#", "1ELSE", "1EQV", "1e+0l",
             "7.5E-1", "1.25e1", "4294967296", "0.000000000000000001", "6.02E23", "1E-37", "1E-76", "1E-77"]


def atof_texts(rng):
    """VAL's texts: the chosen ones (signs, spaces, exponents, the special characters, overflow and underflow,
    CSNG's halves), then seeded ones, all within the 23 characters contract (d)'s runner takes."""
    texts = list(ATOF_EDGE)
    for _ in range(RANDOM_ATOF):
        digits = "".join(rng.choice("0123456789") for _ in range(rng.randint(1, 12)))
        point = rng.randint(0, len(digits))
        t = digits[:point] + ("." if rng.getrandbits(1) else "") + digits[point:]
        if rng.getrandbits(1):
            t += rng.choice("EeDd") + rng.choice(["", "+", "-"]) + str(rng.randint(0, 40))
        if rng.getrandbits(2) == 0:
            t = "-" + t
        texts.append(t[:23])
    return [t.encode("ascii") for t in dedupe(texts)]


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
    # AP5: FTOA and ATOF, GW-BASIC's STR$ and VAL, in MBF mode with SINGLE, MBF32
    for op in (x.FTOA, x.ATOF):
        seed = SEED_BASE + (op << 16) + (x.SINGLE << 8) + x.MBF32
        rng = random.Random(seed)
        if op == x.FTOA:
            vals = ftoa_values(rng)
            n = len(vals) - RANDOM_FTOA
            cases = [(x.encode(x.MBF32, v)[:4], b"", x.MBF32) for v in vals]
        else:
            texts = atof_texts(rng)
            n = len(ATOF_EDGE)
            cases = [(b"", b"", x.MBF32, t) for t in texts]
        files.append(("edge", op, x.SINGLE, x.MBF32, 0, cases[:n]))
        files.append(("basic", op, x.SINGLE, x.MBF32, seed, cases[n:]))
    # AP5: ATOF in the other modes, correctly rounded; FTOA in them, the fewest digits that read back
    for op, mode in ((x.ATOF, 0), (x.ATOF, x.ROUND), (x.ATOF, x.ROUND | x.SINGLE), (x.FTOA, x.ROUND | x.SINGLE),
                     (x.FTOA, 0), (x.FTOA, x.ROUND)):
        fmt = trans_format(mode)
        seed = SEED_BASE + (op << 16) + (mode << 8) + fmt
        rng = random.Random(seed)
        if op == x.FTOA:
            vals = ftoa_values(rng, x.prec(mode))
            n = len(vals) - RANDOM_FTOA
            cases = [(x.encode(fmt, v)[:x.FORMAT_BYTES[fmt]], b"", fmt) for v in vals]
        else:
            texts = atof_texts(rng)
            n = len(ATOF_EDGE)
            cases = [(b"", b"", fmt, t) for t in texts]
        files.append(("edge", op, mode, fmt, 0, cases[:n]))
        files.append(("basic", op, mode, fmt, seed, cases[n:]))
    # AP5: the transcendentals' bounds against the true value
    for op in x.TRANSCENDENTALS:
        for mode in x.MODES:
            fmt = trans_format(mode)
            seed = SEED_BASE + (op << 16) + (mode << 8) + fmt
            rng = random.Random(seed)
            cases = [(x.encode(fmt, a)[:x.FORMAT_BYTES[fmt]], x.encode(fmt, b)[:x.FORMAT_BYTES[fmt]], fmt)
                     for a, b in trans_values(op, mode, rng)]
            files.append(("bound", op, mode, fmt, seed, cases))
            files.append(("card", op, mode, fmt, seed, cases))
    return files


def build(entry, commit):
    """One planned file's bytes, made at commit."""
    set_name, op, mode, fmt, seed, cases = entry
    recs = records_for(op, mode, fmt, cases, by_card=set_name == "card")
    return pack_header(op, mode, fmt, len(recs), seed, commit, set_name) + b"".join(recs)


def entry_name(entry):
    set_name, op, mode, fmt = entry[:4]
    return f"{set_name}/{file_name(op, mode, fmt)}"


def generate(outdir, commit):
    """Write the small set into outdir: a file there already keeps its commit, and its bytes, when the model would
    make the same records. Returns [(relative path, records, sha256, bytes, commit)]."""
    outdir = pathlib.Path(outdir)
    listing = []
    for entry in plan():
        rel = entry_name(entry)
        path = outdir / rel
        data = None
        if path.exists():
            old = path.read_bytes()
            made_at = old[32:72].decode("ascii", "replace")
            if len(made_at) == 40 and build(entry, made_at) == old:
                data = old
        if data is None:
            data = build(entry, commit)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        listing.append((rel, struct.unpack_from("<I", data, 20)[0], hashlib.sha256(data).hexdigest(), len(data),
                        data[32:72].decode("ascii")))
    listing.sort()
    write_index(outdir, listing)
    return listing


def write_index(outdir, listing):
    sums = "".join(f"{h}  {rel}\n" for rel, _, h, _, _ in listing)
    (outdir / "SHA256SUMS").write_text(sums)
    (outdir / "README.md").write_text(readme(listing, hashlib.sha256(sums.encode()).hexdigest()))


def readme(listing, sums_hash):
    total_recs = sum(n for _, n, _, _, _ in listing)
    total_bytes = sum(b for _, _, _, b, _ in listing)
    commits = sorted({c for *_, c in listing})
    lines = [
        "# The OO-AP's test vectors: the small set",
        "",
        "Made by `tools/vecgen.py` from the reference model (`ref.exact`); don't edit them, change the model or the "
        "generator and run it again. Each file was made at the ooap commit its header names (the table below), "
        "and keeps it while its records don't change. The format is [contract (c)](../contracts/vectors.md), "
        f"version {MAJOR}.{MINOR}.",
        "",
        "- **`edge/`:** chosen cases: ties in each mode, alignment past 24, 32 and 40 bits, total cancellation, "
        "the range's edges, zero, divide by zero, IEEE32's specials, every integer format's limits, and the "
        "fixed-point clamp on both sides; STR$'s formats and VAL's syntax.",
        "- **`basic/`:** seeded random cases; each file's header holds its seed.",
        "- **`bound/`:** the transcendentals against their true values (exactness 1, and 2 for FTAN near a pole): "
        "chosen and seeded cases in one file, |x| <= 2^20 for FSIN, FCOS and FTAN, every result clear of the "
        "range's edges.",
        "- **`card/`:** the same operands as `bound/`, answered bit for bit by `ref.card`, the card's own "
        "algorithms on the constant ROM (`tools/crom.py`): what every build gives.",
        "- **Exactness 0 everywhere else:** bit for bit against `ref.exact`, whose MBF mode takes FADD, FSUB, FMUL "
        "and FDIV from GW-BASIC's own steps (`ref.gw`), and FTOA and ATOF under SINGLE from GW-BASIC's STR$ and VAL "
        "(`ref.gwtext`); FTOA and ATOF in the other modes are the shortest digits and the correctly rounded read.",
        "- **Error distributions** of the card's transcendentals are recorded here at each microcode release: none "
        "yet.",
        "- **The check:** `tools/vecgen.py --check vectors` makes the set again and compares it byte for byte "
        "(`tools/check.sh` runs it).",
        "",
        f"{len(listing)} files, {total_recs} records, {total_bytes} bytes, made at "
        + ", ".join(f"`{c[:12]}`" for c in commits) + ". `SHA256SUMS` holds each file's sum "
        "(`sha256sum -c SHA256SUMS`); its own sha256 is",
        f"`{sums_hash}`.",
        "",
        "| File | Records | Made at | sha256 |",
        "|---|---:|---|---|",
    ]
    lines += [f"| `{rel}` | {n} | `{c[:12]}` | `{h}` |" for rel, n, h, _, c in listing]
    return "\n".join(lines) + "\n"


def check(vecdir):
    """Make each file again with the commit it names, and compare; the index too. Returns a list of differences."""
    vecdir = pathlib.Path(vecdir)
    if not list(vecdir.rglob("*.vec")):
        return [f"{vecdir}: no vectors"]
    problems, listing, planned = [], [], set()
    for entry in plan():
        rel = entry_name(entry)
        planned.add(rel)
        path = vecdir / rel
        if not path.exists():
            problems.append(f"{rel}: missing")
            continue
        have = path.read_bytes()
        made_at = have[32:72].decode("ascii", "replace")
        if build(entry, made_at) != have:
            problems.append(f"{rel}: differs")
        listing.append((rel, struct.unpack_from("<I", have, 20)[0], hashlib.sha256(have).hexdigest(), len(have),
                        made_at))
    for p in sorted(vecdir.rglob("*.vec")):
        rel = p.relative_to(vecdir).as_posix()
        if rel not in planned:
            problems.append(f"{rel}: not made by vecgen")
    listing.sort()
    with tempfile.TemporaryDirectory() as tmp:
        write_index(pathlib.Path(tmp), listing)
        for name in ("SHA256SUMS", "README.md"):
            if not (vecdir / name).exists() or (vecdir / name).read_bytes() != (pathlib.Path(tmp) / name).read_bytes():
                problems.append(f"{name}: differs")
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
    print(f"vecgen.py: {len(listing)} files, {sum(n for _, n, _, _, _ in listing)} records")
    return 0


if __name__ == "__main__":
    sys.exit(main())
