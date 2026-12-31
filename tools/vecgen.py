#!/usr/bin/env python3
"""Make the OO-AP's test vectors (contracts/vectors.md) from the reference model, or check the committed ones.

    tools/vecgen.py [--commit SHA] OUTDIR     write the small set: OUTDIR/edge/, OUTDIR/basic/, README.md, SHA256SUMS
    tools/vecgen.py --check VECDIR            regenerate it with the commit its files name, and compare byte for byte

AP3's set: the basic operations of ref.exact. "edge" holds chosen cases, "basic" seeded random ones; a file is one
operation, one mode and one operands' format. AP5 adds FTOA and ATOF (in MBF mode with SINGLE GW-BASIC's STR$ and
VAL; in the others the shortest digits and the correctly rounded read; in "edge" and "basic"), the transcendentals'
bounds against their true values ("bound": chosen and seeded cases in one file, exactness n), and the same operands
answered bit for bit by ref.card ("card"). AP7 adds the jobs ("job", contract (c) 0.2's job records): each
operation's cases in each mode, answered by ref.jobs element by element, and the refusals. Without --commit the
commit is the checkout's HEAD.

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
from ref import jobs as J  # noqa: E402

MAGIC = b"OOAPVEC\0"
MAJOR, MINOR = 0, 1                 # contract (c)'s version the scalar files' headers name (their layout is 0.1's)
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


def pack_header(op, mode, fmt, count, seed, commit, set_name, minor=MINOR, record_len=RECORD_LEN):
    if len(commit) != 40:
        raise ValueError(f"a commit is 40 hex digits, not {commit!r}")
    h = bytearray(HEADER_LEN)
    h[0:8] = MAGIC
    struct.pack_into("<BBHHHHBBIQ", h, 8, MAJOR, minor, HEADER_LEN, record_len, 0, op, mode, fmt, count, seed)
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
    """A file's header as a dict, and its records as dicts. Raises ValueError if it isn't contract (c)'s. A job
    file's records (vectors 0.2, a record length of 0) are read_job_record()'s."""
    data = pathlib.Path(path).read_bytes()
    if data[0:8] != MAGIC:
        raise ValueError(f"{path}: not a vectors file")
    major, minor, hlen, rlen, flags, op, mode, fmt, count, seed = struct.unpack_from("<BBHHHHBBIQ", data, 8)
    head = {"major": major, "minor": minor, "flags": flags, "op": op, "mode": mode, "fmt": fmt, "count": count,
            "seed": seed, "commit": data[32:72].decode("ascii"), "set": data[72:104].rstrip(b"\0").decode("ascii"),
            "source": data[104]}
    if hlen != HEADER_LEN:
        raise ValueError(f"{path}: lengths don't agree")
    if rlen == JOB_RECORD_LEN:
        recs, at = [], hlen
        for _ in range(count):
            if at + 8 > len(data):
                raise ValueError(f"{path}: lengths don't agree")
            n = struct.unpack_from("<I", data, at + 4)[0]
            recs.append(read_job_record(data[at:at + n]))
            at += n
        if at != len(data):
            raise ValueError(f"{path}: lengths don't agree")
        return head, recs
    if rlen != RECORD_LEN or len(data) != hlen + count * rlen:
        raise ValueError(f"{path}: lengths don't agree")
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


def edge_pairs_32(fmt):
    """(A, B) for the modes without SINGLE (ooap issue 62): an FMUL whose product's extension byte is $9F, which
    $ROUNS's 32-bit mask makes $80, a tie kept even (bit 4 counted would round it up); and an FMUL whose exponents
    sum to -127 exactly, the product still in range, which MBF mode's underflow test before the product lets
    through. Not under SINGLE: the MBF32 files there are the ones GW-BASIC's answers (gwbasic/) were made from."""
    pairs = [(F(0xF8255D, 2 ** 24), F(0x8B21FB, 2 ** 24)), (F(3, 2 ** 65), F(3, 2 ** 66))]
    return [(try_encode(fmt, a), try_encode(fmt, b)) for a, b in pairs]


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


# --- AP7: the job vectors (vectors 0.3: host 0.4's 44-byte JOB) ------------------------------------------------

JOB_MINOR = 3                       # a job file is contract (c) 0.3's; the scalar files keep 0.1's header unchanged
JOB_RECORD_LEN = 0                  # a job file's header: its records carry their own lengths
JOB_FORMATS = 0xFF                  # a job file's header: the records name their elements' formats
JOB_OP = 0x100                      # the mapping RAM's index of a job operation
JOB_SEVERAL = 0x1FF                 # the file of refusals: each record names its own operation
JOB_HEAD = 152                      # a job record's fixed part
JOB_AT, REGS_AT, AFTER_AT, REPLY_AT = 8, 56, 96, 136
FILL = 0xA5                         # what a handle holds where no element was put: a store changes only its bytes
W4 = J.widths(J.W4, J.W4, J.W4)     # every operand's elements 4 bytes: what vectors 0.2's PACKED was


def pack_job_record(job, mode, regs, regs_after, reply, before, after):
    """A job record (contracts/vectors.md, "A job record"): before and after are {handle: bytes}."""
    r = bytearray(JOB_HEAD)
    struct.pack_into("<HBB", r, 0, JOB_OP + job.op, mode, job.fmt)
    r[JOB_AT:JOB_AT + J.JOB_LEN] = job.pack()
    for i, v in enumerate(regs):
        r[REGS_AT + 5 * i:REGS_AT + 5 + 5 * i] = x.encode(x.MBF40, v)[:5]
    for i, v in enumerate(regs_after):
        r[AFTER_AT + 5 * i:AFTER_AT + 5 + 5 * i] = x.encode(x.MBF40, v)[:5]
    r[REPLY_AT], r[REPLY_AT + 1] = reply.status, len(before)
    struct.pack_into("<HH", r, REPLY_AT + 2, reply.done, reply.first)
    blocks = b"".join(struct.pack("<HHI", h, len(before[h]) // 8, 0) + bytes(before[h]) + bytes(after[h])
                      for h in sorted(before))
    struct.pack_into("<I", r, 4, JOB_HEAD + len(blocks))
    return bytes(r) + blocks


def read_job_record(r):
    op, mode, fmt, length = struct.unpack_from("<HBBI", r, 0)
    regs = [x.decode(x.MBF40, r[REGS_AT + 5 * i:REGS_AT + 5 + 5 * i]) for i in range(8)]
    after = [x.decode(x.MBF40, r[AFTER_AT + 5 * i:AFTER_AT + 5 + 5 * i]) for i in range(8)]
    done, first = struct.unpack_from("<HH", r, REPLY_AT + 2)
    rec = {"op": op, "mode": mode, "fmt": fmt, "job": bytes(r[JOB_AT:JOB_AT + J.JOB_LEN]), "regs": regs,
           "regs_after": after, "status": r[REPLY_AT], "done": done, "first": first,
           "cycles": struct.unpack_from("<I", r, 144)[0], "before": {}, "after": {}}
    at = JOB_HEAD
    for _ in range(r[REPLY_AT + 1]):
        h, slots = struct.unpack_from("<HH", r, at)
        n = slots * 8
        rec["before"][h] = bytes(r[at + 8:at + 8 + n])
        rec["after"][h] = bytes(r[at + 8 + n:at + 8 + 2 * n])
        at += 8 + 2 * n
    if at != length or length != len(r):
        raise ValueError("a job record's lengths don't agree")
    return rec


def job_record(case, mode):
    """A case, (Job, R0-R7, {handle: bytes}), answered by ref.jobs."""
    job, regs, mem = case
    before = {h: bytes(b) for h, b in mem.items()}
    after = {h: bytearray(b) for h, b in mem.items()}
    reply, regs_after = J.run(job.pack(), mode, regs, after)
    return pack_job_record(job, mode, regs, regs_after, reply, before, after)


def job_file_name(op, mode):
    name = "refused" if op == JOB_SEVERAL else J.NAMES[op - JOB_OP]
    return f"{name}-{mode_name(mode)}.vec"


def job_bits(fmt, mode):
    """The mantissa bits of a format's random values: the format's own, and no more than the register's."""
    return min(32 if fmt == x.MBF40 else 24, x.prec(mode))


def job_value(rng, fmt, mode, op, lo=-20, hi=20):
    """A random element in fmt (a Fraction), shaped to the operation: VEXP's small, VSQRT's and VLN's mostly
    positive."""
    if fmt in (x.INT8, x.INT16, x.INT32):
        lo_, hi_ = x.INT_RANGE[fmt]
        return F(rng.randint(max(lo_, -1000), min(hi_, 1000)))
    if fmt == x.FIXED:
        return F(rng.randint(-2 ** 24, 2 ** 24), 65536)
    bits = job_bits(fmt, mode)
    if op == J.VEXP:
        lo, hi = -6, 6
    elif op in (J.VSIN, J.VCOS):
        lo, hi = -20, 10
    v = F(rng.getrandbits(bits - 1) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(lo, hi)
    neg = rng.getrandbits(3) == 0 if op in (J.VSQRT, J.VLN) else rng.getrandbits(1)
    return -v if neg else v


def job_edges(fmt, mode):
    """Elements that make exceptions and edges: 0, the range's ends, a divide by 0's operands, 1/3."""
    bits = job_bits(fmt, mode)
    m = x.max_value(bits)
    vals = [F(0), F(1), F(-1), m, -m, x.TINY, F(-5, 2), F(1, 3), F(2 ** 100), F(1, 2 ** 100), F(3), F(100), F(-100),
            F(1, 2 ** 33), F(2 ** 33) + 1]
    out = []
    for v in vals:
        e = try_encode(fmt, x.round_bits(v, bits, "even"))
        out.append(x.decode(fmt, e) if e is not None else F(0))
    return out


def handle(slots, fmt, packed, values):
    """A handle's bytes: values put at element 0 on, the rest FILL. packed: 4-byte elements (True), slots (False),
    or an element's width in bytes."""
    unit = 4 if packed is True else 8 if packed is False else packed
    b = bytearray([FILL]) * (slots * 8)
    for i, v in enumerate(values):
        if isinstance(v, int):              # an integer element's raw bits (FIXED's in 1/65,536ths)
            e = (v & ((1 << 8 * x.FORMAT_BYTES[fmt]) - 1)).to_bytes(x.FORMAT_BYTES[fmt], "little")
        else:
            e = x.encode(fmt, v)[:x.FORMAT_BYTES[fmt]]
        if i * unit + len(e) > len(b):
            raise ValueError("more elements than the handle holds")
        b[i * unit:i * unit + len(e)] = e
    return b


def full(rng, slots, fmt, packed, mode, op, edges=False):
    n = slots * (2 if packed else 1)
    if edges:
        e = job_edges(fmt, mode)
        vals = [e[(i * 7) % len(e)] for i in range(n)]
    else:
        vals = [job_value(rng, fmt, mode, op) for _ in range(n)]
    return handle(slots, fmt, packed, vals)


def job_regs(rng, mode, **fixed):
    bits = x.prec(mode)
    regs = [x.round_bits(F(rng.getrandbits(bits - 1) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(-8, 8)
                         * (-1 if rng.getrandbits(1) else 1), bits, "even") for _ in range(8)]
    for k, v in fixed.items():
        regs[int(k[1:])] = x.round_bits(F(v), bits, "even")
    return regs


MAP_OPS = (J.VCOPY, J.VFILL, J.VCONV, J.VADD, J.VSUB, J.VMUL, J.VDIV, J.VSCALE, J.SAXPY, J.VLERP, J.VCLAMP, J.VSQRT,
           J.VSIN, J.VCOS, J.VEXP, J.VLN)
INT_MAP_OPS = (J.VCOPY, J.VFILL, J.VCONV, J.VADD, J.VSUB, J.VMUL, J.VDIV, J.VSCALE, J.SAXPY, J.VLERP, J.VCLAMP)
INT_WIDTH = {x.INT8: J.W1, x.INT16: J.W2, x.INT32: J.W4, x.FIXED: J.W4}


def int_edges(fmt, unsigned=False):
    """An integer format's edges, raw: 0, 1, -1 (or 2), the range's ends and their neighbours."""
    lo, hi = J.int_range(fmt, unsigned)
    return [0, 1, 2 if unsigned else -1, lo, lo + 1, hi, hi - 1, hi // 3]


def int_random(rng, fmt, unsigned=False):
    lo, hi = J.int_range(fmt, unsigned)
    n = rng.getrandbits(rng.randint(1, 8 * x.FORMAT_BYTES[fmt]))
    return min(max(-n if rng.getrandbits(1) and not unsigned else n, lo), hi)


def ints_handle(rng, fmt, n, unsigned=False, edges=False):
    """A handle of n integer elements at their format's width, raw: edges first with edges, else random."""
    e = int_edges(fmt, unsigned)
    vals = [e[(i * 3) % len(e)] if edges else int_random(rng, fmt, unsigned) for i in range(n)]
    w = x.FORMAT_BYTES[fmt]
    return handle(-(-n * w // 8), fmt, w, vals)


def int_cases(op, rng):
    """The integer formats, in mode `mbf` (their arithmetic doesn't take the mode): INT8 wrapping, INT16 unsigned,
    INT32 saturating, FIXED, each over its edges and random elements at its own width; SAT and UNSIGNED together;
    and the operation's own (VMUL's and SAXPY's PARAM shift, SAXPY's ACC, VCONV's narrowings)."""
    shape = J.SHAPES[op]
    out = []

    def case(fmt, flags=0, edges=False, n=8, param=0, regs=None, conv=None):
        uns = bool(flags & J.UNSIGNED)
        fin, fout = (conv & 0x0F, conv >> 4) if conv is not None else (fmt, fmt)
        mem = {1: ints_handle(rng, fin, n, uns, edges) if fin in J.INTEGER else full(rng, n, fin, False, 0, op, edges),
               2: ints_handle(rng, fmt, n, uns, not edges), 3: ints_handle(rng, fout, n, uns)
               if fout in J.INTEGER else full(rng, n, fout, False, 0, op)}
        for o, h in (("A", 1), ("B", 2), ("D", 3)):
            if o not in shape.operands:
                del mem[h]
        wa = INT_WIDTH.get(fin, J.W8)
        wd = INT_WIDTH.get(fout, J.W8)
        job = J.Job(op, flags, count=n, a=1 if 1 in mem else 0, b=2 if 2 in mem else 0, d=3 if 3 in mem else 0,
                    fmt=0 if conv is not None else fmt, param=conv if conv is not None else param, scalar=4,
                    widths=J.widths(wa, INT_WIDTH[fmt], wd))
        out.append((job, regs or job_regs(rng, 0, r4=3, r5=-7), mem))

    if op == J.VCONV:
        for conv, flags in ((x.INT32 | x.INT8 << 4, 0), (x.INT32 | x.INT8 << 4, J.SAT),
                            (x.INT16 | x.INT32 << 4, J.UNSIGNED), (x.INT16 | x.FIXED << 4, J.SAT),
                            (x.FIXED | x.INT16 << 4, 0), (x.MBF40 | x.INT16 << 4, J.UNSIGNED),
                            (x.INT32 | x.MBF40 << 4, 0), (x.INT8 | x.IEEE32 << 4, J.UNSIGNED)):
            case(x.INT32, flags, edges=True, conv=conv)
        return out
    case(x.INT8, edges=True)
    case(x.INT16, J.UNSIGNED, edges=True)
    case(x.INT32, J.SAT, edges=True)
    case(x.FIXED, edges=True)
    case(x.INT16, J.SAT | J.UNSIGNED)
    case(x.INT32, n=5)
    if op in (J.VMUL, J.VSCALE, J.SAXPY, J.VLERP):
        case(x.INT16, J.SAT, edges=True, param=15, regs=job_regs(rng, 0, r4=-2 ** 15, r5=-7))     # Q15
        case(x.INT32, param=8 | 0x20)                                                          # rounded
    if op in (J.VSCALE, J.SAXPY, J.VLERP, J.VFILL, J.VCLAMP):
        case(x.INT8, regs=job_regs(rng, 0, r4=1000, r5=-1000))                                 # R[s] past INT8
    if op == J.SAXPY:
        case(x.INT16, J.ACC | J.SAT, edges=True, param=15, regs=job_regs(rng, 0, r4=2 ** 15 - 1, r5=0))
        case(x.INT16, J.SAT, param=0, regs=job_regs(rng, 0, r4=300, r5=0))
        case(x.INT16, J.ACC | J.SAT, param=0, regs=job_regs(rng, 0, r4=300, r5=0))
    if shape.acc:
        case(x.INT16, J.ACC, edges=True)
        case(x.INT8, J.ACC | J.SAT, edges=True)
    return out


def map_cases(op, mode, rng):
    """An element-wise operation: plain; 4-byte elements from an odd element and strides of 2 and -2; D overlapping
    A one element on (each element reads what the last wrote), with ACC where the operation takes it; COMPLEX where
    it does; the edges."""
    shape = J.SHAPES[op]
    small = x.MBF32 if mode & x.ROUND else x.IEEE32
    conv = {0: 0x60, 1: (x.MBF32 << 4) | small, 2: 0x30, 3: (x.INT32 << 4) | x.MBF32}
    out = []

    def case(fmt, packed, slots=8, edges=False, cplx_regs=False, **kw):
        flags = kw.pop("flags", 0)
        fin = fmt
        if op == J.VCONV:
            fin = kw["param"] & 0x0F
        mem = {1: full(rng, slots, fin, packed, mode, op, edges), 2: full(rng, slots, fin, packed, mode, op, edges),
               3: full(rng, slots, fmt if op != J.VCONV else kw["param"] >> 4, packed, mode, op)}
        if "D" not in shape.operands:
            del mem[3]
        if "B" not in shape.operands:
            del mem[2]
        if "A" not in shape.operands:
            del mem[1]
        regs = job_regs(rng, mode, **({"r6": -2, "r7": 3} if op == J.VCLAMP else {}))
        if op != J.VCONV:
            kw.pop("param")
        job = J.Job(op, flags, fmt=fmt if shape.fmt else 0, a=1 if 1 in mem else 0, b=2 if 2 in mem else 0,
                    d=3 if 3 in mem else 0, scalar=6, widths=W4 if packed else 0, **kw)
        out.append((job, regs, mem))

    case(x.MBF40, False, count=8, param=conv[0])
    case(small if not mode & x.SINGLE else x.MBF32, True, count=6, aoff=3, stra=2, boff=15, strb=-2, param=conv[1])
    # D overlapping A, one element on: d is A's handle
    flags = J.ACC if shape.acc else 0
    case(x.MBF40, False, count=7, flags=flags, param=conv[2])
    j, _, mem = out[-1]
    if "A" in shape.operands and "D" in shape.operands:
        j.d, j.doff = 1, 1
        mem.pop(3, None)
    if shape.complex:
        case(x.MBF32, True, count=4, flags=J.COMPLEX | flags, aoff=14, stra=-1, boff=0, strb=1, doff=8, strd=-1,
             param=conv[3])
    case(x.MBF40, False, count=8, edges=True, param=conv[2] if op == J.VCONV else conv[0])
    if op == J.VCONV:                       # MBF40 to IEEE32: the least MBF value underflows
        case(x.MBF32, False, count=8, edges=True, param=(x.IEEE32 << 4) | x.MBF40)
    if mode == 0 and op in INT_MAP_OPS:
        out += int_cases(op, rng)
    return out


def shape_cases(rng):
    """Rows, pitches and the address modes (host 0.4), on VCOPY and VADD in mode `mbf`: a 2-D copy with a transpose's
    swapped stride and pitch; rows of bytes with a negative pitch; a circular A wrapping and starting past its
    handle's end; a bit-reversed D (3 bits over rows of 8); halfwords from an odd element; COUNT x ROWS's E_BADJOB,
    and a run whose last row passes its handle's end (E_RANGE)."""
    t = [rng.randint(-1000, 1000) for _ in range(12)]
    b8 = [rng.randint(0, 255) for _ in range(24)]
    regs = job_regs(rng, 0)
    w1, w2 = J.widths(J.W1, J.W1, J.W1), J.widths(J.W2, J.W2, J.W2)
    w4 = J.widths(J.W4, J.W4, J.W4)
    return [
        (J.Job(J.VCOPY, count=4, rows=3, a=1, stra=3, apitch=1, d=3, strd=1, dpitch=4, fmt=x.INT32, widths=w4),
         regs, {1: handle(6, x.INT32, 4, t), 3: handle(6, x.INT32, 4, [])}),                 # 3 x 4 transposed
        (J.Job(J.VADD, J.UNSIGNED | J.SAT, count=6, rows=3, a=1, aoff=16, apitch=-8, b=2, stra=1, bpitch=0, d=3,
               dpitch=6, fmt=x.INT8, widths=w1), regs,
         {1: handle(3, x.INT8, 1, b8), 2: handle(1, x.INT8, 1, b8[:6]), 3: handle(3, x.INT8, 1, [])}),
        (J.Job(J.VCOPY, count=10, a=1, aoff=13, modes=J.modes(J.CIRCULAR), d=3, fmt=x.INT16, widths=w2), regs,
         {1: handle(2, x.INT16, 2, t[:8]), 3: handle(3, x.INT16, 2, [])}),
        (J.Job(J.VADD, count=8, rows=2, a=1, apitch=8, b=2, strb=0, d=3, dpitch=8, param=3 << 8,
               modes=J.modes(d=J.BITREVERSED), fmt=x.INT32, widths=w4), regs,
         {1: handle(8, x.INT32, 4, t + t[:4]), 2: handle(1, x.INT32, 4, [5]), 3: handle(8, x.INT32, 4, [])}),
        (J.Job(J.VCOPY, count=8, rows=2, a=1, apitch=8, d=3, dpitch=8, param=3 << 8,
               modes=J.modes(J.BITREVERSED), fmt=x.MBF32, widths=w4), regs,
         {1: full(rng, 8, x.MBF32, True, 0, J.VCOPY), 3: handle(8, x.MBF32, True, [])}),
        (J.Job(J.VADD, count=5, a=1, aoff=3, stra=2, b=2, boff=12, strb=-3, d=3, doff=1, fmt=x.INT16,
               widths=w2), regs,
         {1: handle(4, x.INT16, 2, (t + t)[:16]), 2: handle(4, x.INT16, 2, (t[::-1] * 2)[:16]),
          3: handle(4, x.INT16, 2, [])}),
        (J.Job(J.VADD, count=9, a=1, aoff=30, b=2, strb=-1, d=3, doff=1, fmt=x.INT16, widths=w2,
               modes=J.modes(J.CIRCULAR, J.CIRCULAR, J.CIRCULAR)), regs,                       # never E_RANGE
         {1: handle(1, x.INT16, 2, t[:4]), 2: handle(1, x.INT16, 2, t[4:8]), 3: handle(1, x.INT16, 2, [])}),
        (J.Job(J.VCOPY, count=300, rows=300, a=1, d=3, fmt=x.INT8, widths=w1), regs,
         {1: handle(1, x.INT8, 1, []), 3: handle(1, x.INT8, 1, [])}),                         # E_BADJOB
        (J.Job(J.VCOPY, count=4, rows=3, a=1, apitch=4, d=3, dpitch=5, fmt=x.INT32, widths=w4), regs,
         {1: handle(6, x.INT32, 4, t), 3: handle(6, x.INT32, 4, [])}),                        # E_RANGE: row 2's end
    ]


def refusals(op, mode, rng):
    """Refused before it runs, nothing written: a run one element past the end (E_RANGE), a missing handle
    (E_HANDLE), a reserved WIDTHS bit (E_BADJOB)."""
    shape = J.SHAPES[op]
    out = []
    first = shape.operands[0] if shape.operands else None
    if first is None:
        return out
    fmt = x.INT32 if shape.ints else x.MBF40 if shape.fmt else 0
    mem = {h: full(rng, 4, x.MBF40, False, mode, op) for h in (1, 2, 3)}
    base = dict(a=1, b=2, d=3, fmt=fmt, scalar=0, param=0x60 if op == J.VCONV else (3 if op == J.FFTPASS else 0))
    if op == J.MATMUL:
        base.update(param=2, rows=2, apitch=2, bpitch=2, dpitch=2)
    if op in (J.VFIR, J.VBIQUAD, J.VCROSS):
        base.update(param=1 if op == J.VFIR else 0, scalar=2 if op == J.VBIQUAD else 0)
    count = {J.FFTPASS: 4, J.BITREV: 4, J.FTOA: 1, J.ATOF: 1, J.MATMUL: 2, J.MAT4: 1}.get(op, 4)
    if op == J.FFTPASS:
        base["param"] = 0
        count = 2
    if op == J.MAT4:
        mem = {h: full(rng, 16, x.MBF40, False, mode, op) for h in (1, 2, 3)}
    past = {J.FTOA: dict(doff=1), J.ATOF: dict(aoff=1), J.MAT4: dict(count=4, aoff=1), J.MATMUL: dict(rows=3),
            J.FFTPASS: dict(count=4), J.BITREV: dict(count=8)}.get(op, dict(count=count + 1))
    regs = job_regs(rng, mode)
    for kw in (past, {first.lower(): 9}, {"widths": 0x40}):
        out.append((J.Job(op, **{**base, "count": count, **kw}), regs, {h: bytearray(b) for h, b in mem.items()}))
    return out


NEW_OPS = (J.VABS, J.VNEG, J.VMIN2, J.VMAX2, J.VAVG, J.VSCATTER, J.VSCAN, J.VHIST, J.VCMP, J.VSEL, J.VCOMPRESS,
           J.VEXPAND, J.VCOUNT, J.VSHL, J.VSAR, J.VSHR, J.VAND, J.VOR, J.VXOR, J.VRAMP, J.VFIR, J.VBIQUAD, J.VCROSS,
           J.VRAND)
INT_ONLY_MODE_0 = (J.VSHL, J.VSAR, J.VSHR, J.VAND, J.VOR, J.VXOR)


def masked(rng, n):
    """A mask's elements: about half set, some to other values than -1."""
    return [rng.choice((0, 0, -1, 1, 7)) for _ in range(n)]


def new_op_cases(op, mode, rng):
    """Host 0.4's new operations (ooap issue 46): on the floats in every mode where they take them (MBF40 in slots,
    MBF32 in 4-byte elements from an odd element), and in mode `mbf` on the integer formats (INT8 wrapping, INT16
    unsigned, INT32 saturating, FIXED), with each operation's own edges: masks empty and full, indices repeated and
    out of range, a filter over a circular A, a zero seed."""
    shape = J.SHAPES[op]
    out = []
    sm = x.MBF32 if mode & x.SINGLE else x.MBF40

    def mem_for(fmt, n, w, uns=False, edges=False):
        if fmt in J.INTEGER:
            return ints_handle(rng, fmt, n, uns, edges)
        return full(rng, -(-n * w // 8), fmt, w == 4, mode, op, edges)

    def case(fmt, flags=0, n=8, code=None, param=0, regs=None, edges=False, alloc=None, **kw):
        uns = bool(flags & J.UNSIGNED)
        code = code if code is not None else INT_WIDTH.get(fmt, J.W8)
        w = J.WIDTH_BYTES[code]
        al = alloc or n
        mem = {1: mem_for(fmt, al, w, uns, edges), 2: mem_for(fmt, al, w, uns, not edges), 3: mem_for(fmt, al, w, uns)}
        if op in J.INDEXED:                         # A: INT8 indices, repeated and out of range
            mem[1] = handle(2, x.INT8, 1, [rng.choice((0, 1, 3, 3, n - 1, -1, n, 2)) for _ in range(16)])
            param = x.INT8
            kw.setdefault("widths", J.widths(J.W1, code, code))
        if op in J.MASKED:
            mask = masked(rng, al) if not edges else [0] * (al // 2) + [-1] * (al - al // 2)
            mem[2] = handle(-(-al * w // 8), fmt, w, mask if fmt in J.INTEGER else [F(v) for v in mask])
        if op == J.VFIR:
            param = 3
            mem[1] = mem_for(fmt, max(al, n + 2), w, uns, edges)
            mem[2] = handle(-(-3 * w // 8), fmt, w, [1, -2, 3] if fmt in J.INTEGER else [F(1, 2), F(-2), F(3)])
        if op == J.VBIQUAD:
            mem[2] = handle(-(-5 * w // 8), fmt, w, [F(1, 2), F(1, 4), F(1, 8), F(-1, 2), F(1, 4)])
        if op == J.VCROSS:
            mem[1], mem[2] = mem_for(fmt, 2 * al, w, uns, edges), mem_for(fmt, 2 * al, w, uns, not edges)
        if op in J.SHIFTS and "b" not in kw:
            kw["b"] = 0
        used = J.operands(J.Job(op, flags, b=kw.get("b", 2)))
        for o, h in (("A", 1), ("B", 2), ("D", 3)):
            if o not in used:
                mem.pop(h, None)
        job = J.Job(op, flags, count=n, a=1 if 1 in mem else 0, b=2 if 2 in mem else 0, d=3 if 3 in mem else 0,
                    fmt=fmt, param=param, scalar=kw.pop("scalar", 2),
                    widths=kw.pop("widths", J.widths(code, code, code)), **{k: v for k, v in kw.items() if k != "b"})
        out.append((job, regs or job_regs(rng, mode, r2=3, r3=-7), mem))

    if not shape.ints:                              # the floats
        case(sm, n=8)
        case(sm, edges=True, n=8)
        case(x.MBF32, n=6, code=J.W4, aoff=3, stra=2, alloc=32)
        if op == J.VCMP:
            for p in (1, 2, 3, 4):
                case(sm, param=p, edges=True)
        if op == J.VHIST:
            case(sm, J.ACC)
        if op == J.VFIR:
            case(sm, n=6, modes=J.modes(J.CIRCULAR))
        if op == J.VBIQUAD:
            case(sm, regs=job_regs(rng, mode, r2=1, r3=-1, r4=2, r5=0))
        if op == J.VAVG and mode == x.ROUND:        # one element, two classes: A's NaN OPERR, then the add's OVF;
            ieee = x.IEEE32                         # the REPLY's status is the lower class, E_OVF (ooap issue 46)
            out.append((J.Job(op, count=1, a=1, b=2, d=3, fmt=ieee, widths=J.widths(J.W4, J.W4, J.W4)),
                        [F(k) for k in range(8)],
                        {1: handle(1, ieee, True, [0x7FC00000]), 2: handle(1, ieee, True, [F(2) ** 127]),
                         3: handle(1, ieee, True, [])}))
    if (mode == 0 or op == J.VRAND) and not shape.floats:    # the integer formats (VRAND's state in every mode)
        regs = job_regs(rng, 0, r2=100, r3=-7)
        if op == J.VRAND:
            for seed in (2463534242, 1, 0, 2 ** 32 - 1):
                for fmt, fl in ((x.INT8, 0), (x.INT16, J.UNSIGNED), (x.INT32, 0), (x.FIXED, 0)):
                    case(fmt, fl, regs=job_regs(rng, mode, r2=seed))
            return out
        case(x.INT8, edges=True, regs=regs)
        case(x.INT16, J.UNSIGNED, edges=True, regs=regs)
        case(x.INT32, J.SAT, edges=True, regs=regs)
        case(x.FIXED, edges=True, regs=regs)
        case(x.INT16, J.SAT | J.UNSIGNED, regs=regs)
        case(x.INT8, J.SAT, n=8, rows=2, apitch=8, dpitch=8, bpitch=8, regs=regs, alloc=32)
        if op in J.SHIFTS:
            for p in (1, 7, 8, 15, 31, 40):
                case(x.INT16, J.SAT, param=p, edges=True)
                case(x.INT32, J.UNSIGNED, param=p, edges=True)
            case(x.INT8, J.SAT, b=2, edges=True)
            case(x.INT32, 0, b=2)
        if op == J.VCMP:
            for p in (1, 2, 3, 4):
                case(x.INT16, J.UNSIGNED, param=p, edges=True)
                case(x.FIXED, param=p, edges=True)
        if op == J.VHIST:
            case(x.INT16, J.ACC | J.SAT, edges=True, regs=regs)
        if op == J.VFIR:
            case(x.INT16, J.SAT, n=6, modes=J.modes(J.CIRCULAR), edges=True)
        if op == J.VRAMP:
            case(x.INT16, regs=job_regs(rng, 0, r2=32760, r3=3))
            case(x.FIXED, J.SAT, regs=job_regs(rng, 0, r2=-1, r3=F(1, 2)))
    return out


def index_cases(op, mode, rng):
    """VSCATTER's and VHIST's indices in each format A takes (ooap issue 69): FIXED, MBF40 and IEEE32 with fractions
    either side of 0, NaN and the infinities, and huge values, through a D that steps forward, back (so a negative
    index lands) and not at all; INT16 and INT32 indices signed and unsigned, through a D that steps back, so their
    top bit shows; and in mode `mbf` the integer formats at D, VHIST on FIXED with SAT and UNSIGNED (UNSIGNED the
    indices', never FIXED's add) over bins at and either side of 0 and at the range's ends."""
    sm = x.MBF32 if mode & x.SINGLE else x.MBF40
    out = []
    fidx = {                                    # A's elements in each float format, and their width code
        x.FIXED: (J.W4, [0x28000, -0x8000, 0x5555, -0x1C000, 0x7FFFFFFF, -0x80000000, 0x7FFFF, 8 << 16]),
        x.MBF40: (J.W8, [F(27, 10), F(-1, 2), F(1, 3), F(-7, 4), F(2 ** 40), -F(2 ** 100), 8 - F(1, 2 ** 29),
                         F(8)]),
        x.IEEE32: (J.W4, [F(27, 10), 0x7FC00000, F(1, 3), F(-7, 4), 0x7F800000, 0xFF800000, F(2 ** 100),
                          7 + F(999, 1000)]),
    }
    back = {                                    # for D from its element 7 back: negatives land, 8 and past don't
        x.FIXED: [-0x8000, -0x18000, -0x6E666, -0x78000, 0x28000, 0x70000, -0x80000000, 0xFFFF],
        x.MBF40: [F(-1, 2), F(-3, 2), F(-69, 10), F(-15, 2), F(5, 2), F(7), -F(2 ** 40), F(-8)],
        x.IEEE32: [F(-1, 2), F(-3, 2), F(-69, 10), F(-15, 2), 0xFF800000, F(7), 0xFFC00001, F(-8)],
    }
    iidx = {
        x.INT16: (J.W2, [0xFFFF, 0x8000, 0x7FFF, 1, 0, 0xFFFE, 3, 7]),
        x.INT32: (J.W4, [0xFFFFFFFF, 0x80000000, 0xFFFFFFFE, 2, 5, 0x7FFFFFFF, 0, 6]),
    }

    def rounded(fi, vals):
        bits = 32 if fi == x.MBF40 else 24
        return [v if isinstance(v, int) else x.round_bits(v, bits, "even") for v in vals]

    def case(fmt, fi, wi, idx, flags=0, wd=J.W8, d=None, b=None, **kw):
        n = len(idx)
        uses_b = op == J.VSCATTER or flags & J.ACC
        slots = -(-16 * J.WIDTH_BYTES[wd] // 8)
        if fmt in J.INTEGER:
            vals = b if b is not None else [int_random(rng, fmt, bool(flags & J.UNSIGNED)) for _ in range(n)]
            mem_b = handle(-(-n * J.WIDTH_BYTES[wd] // 8), fmt, J.WIDTH_BYTES[wd], vals)
            mem_d = handle(slots, fmt, J.WIDTH_BYTES[wd], d or [])
        else:
            mem_b = handle(n, fmt, False, [job_value(rng, fmt, mode, op) for _ in range(n)])
            mem_d = handle(16, fmt, False, d or [])
        mem = {1: handle(-(-n * J.WIDTH_BYTES[wi] // 8), fi, J.WIDTH_BYTES[wi], idx), 3: mem_d}
        if uses_b:
            mem[2] = mem_b
        job = J.Job(op, flags, count=n, a=1, b=2 if uses_b else 0, d=3, fmt=fmt, param=fi, scalar=2,
                    widths=J.widths(wi, wd, wd), **kw)
        out.append((job, job_regs(rng, mode), mem))

    for fi, (wi, vals) in fidx.items():
        case(sm, fi, wi, rounded(fi, vals))
        case(sm, fi, wi, rounded(fi, back[fi]), doff=7, strd=-1)
        case(sm, fi, wi, rounded(fi, vals), doff=5, strd=0)
    for fi, (wi, vals) in iidx.items():
        case(sm, fi, wi, vals, J.UNSIGNED, doff=7, strd=-1)
        case(sm, fi, wi, vals, doff=7, strd=-1)
    if mode == 0:
        case(x.INT32, x.INT16, J.W2, iidx[x.INT16][1], J.UNSIGNED, wd=J.W4, doff=7, strd=-1)
        case(x.INT16, x.INT32, J.W4, iidx[x.INT32][1], J.UNSIGNED | J.SAT, wd=J.W2, doff=7, strd=-1)
        case(x.FIXED, x.FIXED, J.W4, back[x.FIXED], J.SAT, wd=J.W4, doff=7, strd=-1)
        case(x.FIXED, x.INT16, J.W2, iidx[x.INT16][1], J.UNSIGNED, wd=J.W4, doff=7, strd=-1)
        if op == J.VHIST:
            # bins at -1, -1/2, just under the top, -2^-16, 0, the top, the bottom, 1/2 under the top: each takes
            # two adds, so -1/2 crosses 0 and the top ones pass it (wrapped, or held with SAT)
            bins = [-0x10000, -0x8000, 0x7FFF0000, -1, 0, 0x7FFFFFFF, -0x80000000, 0x7FFF8000]
            twice = [0, 1, 2, 3, 4, 5, 6, 7, 7, 6, 5, 4, 3, 2, 1, 0]
            for fi, wi in ((x.INT16, J.W2), (x.INT32, J.W4), (x.INT8, J.W1)):
                case(x.FIXED, fi, wi, twice, J.SAT | J.UNSIGNED, wd=J.W4, d=bins)
                case(x.FIXED, fi, wi, twice, J.UNSIGNED, wd=J.W4, d=bins)
            case(x.FIXED, x.FIXED, J.W4, [k << 16 | 0x8000 for k in twice], J.SAT, wd=J.W4, d=bins)
            case(x.FIXED, x.INT16, J.W2, twice, J.ACC | J.SAT | J.UNSIGNED, wd=J.W4, d=bins,
                 b=[0x10000, -0x10000, 0x8000, 2, -1, -0x7FFFFFFF, -0x80000000, 0x10000] * 2)
            case(x.FIXED, x.FIXED, J.W4, [k << 16 for k in twice], J.ACC | J.SAT, wd=J.W4, d=bins,
                 b=[0x10000, -0x10000, 0x8000, 2, -1, -0x7FFFFFFF, -0x80000000, 0x10000] * 2)
    return out


def job_cases(op, mode, rng):
    """Each operation's cases in a mode; the refusals with mode 0's."""
    bits = x.prec(mode)
    sm = x.MBF32 if mode & x.SINGLE else x.MBF40
    if op in NEW_OPS:
        out = new_op_cases(op, mode, rng)
        if op in (J.VSCATTER, J.VHIST):
            out += index_cases(op, mode, rng)
    elif op in MAP_OPS:
        out = map_cases(op, mode, rng)
    elif op == J.VFXRECIP:
        def fx(n, edges=False):
            if edges:
                lo, hi, one = -2 ** 31, 2 ** 31 - 1, 65536
                vals = [0, 1, -1, one, -one, lo, hi, 5 << 14, 5, (5 << 14) - 1, 3 * one, 0x123456 << 14, 0x123456]
                return [vals[i % len(vals)] for i in range(n)]
            return [rng.getrandbits(rng.randint(1, 32)) * (-1 if rng.getrandbits(1) else 1) for _ in range(n)]
        out = [(J.Job(op, count=8, a=1, d=3, fmt=0), job_regs(rng, mode),
                {1: handle(8, x.FIXED, False, fx(8)), 3: handle(8, x.FIXED, False, [])}),
               (J.Job(op, count=6, a=1, aoff=3, stra=2, d=3, fmt=0, widths=W4), job_regs(rng, mode),
                {1: handle(8, x.FIXED, True, fx(16)), 3: handle(8, x.FIXED, True, [])}),
               (J.Job(op, count=13, a=1, d=3, fmt=0, widths=W4), job_regs(rng, mode),
                {1: handle(8, x.FIXED, True, fx(16, True)), 3: handle(8, x.FIXED, True, [])})]
    elif op in (J.VSUM, J.VDOT):
        # in element order: 1, then halves of its last bit, gives 1; the other way round, more (the ACC case
        # starts from R[s], so the order shows in both)
        u = F(1, 2 ** bits)
        order = [F(1)] + [u] * 7
        ones = handle(8, sm, False, [F(1)] * 8)
        out = [(J.Job(op, count=8, a=1, b=2, fmt=sm, scalar=2), job_regs(rng, mode),
                {1: handle(8, sm, False, order), 2: ones}),
               (J.Job(op, count=8, a=1, aoff=7, stra=-1, b=2, fmt=sm, scalar=2), job_regs(rng, mode),
                {1: handle(8, sm, False, order), 2: ones}),
               (J.Job(op, J.ACC, count=7, a=1, aoff=1, b=2, fmt=sm, scalar=5), job_regs(rng, mode, r5=1),
                {1: handle(8, sm, False, order), 2: ones}),
               (J.Job(op, count=6, a=1, aoff=3, stra=2, b=2, boff=15, strb=-2, fmt=x.MBF32, scalar=0, widths=W4),
                job_regs(rng, mode), {1: full(rng, 8, x.MBF32, True, mode, op), 2: full(rng, 8, x.MBF32, True, mode,
                                                                                         op)}),
               (J.Job(op, J.COMPLEX | J.ACC, count=4, a=1, b=2, fmt=sm, scalar=6), job_regs(rng, mode),
                {1: full(rng, 8, sm, False, mode, op), 2: full(rng, 8, sm, False, mode, op)}),
               (J.Job(op, count=15, a=1, b=2, fmt=x.MBF40, scalar=0), job_regs(rng, mode),
                {1: full(rng, 16, x.MBF40, False, mode, op, edges=True),
                 2: full(rng, 16, x.MBF40, False, mode, op, edges=True)})]
        # the integer formats, in every mode (R[s] takes the sum as FLD loads it, so SINGLE rounds it): the guard
        # bits, PARAM's shift, SAT, UNSIGNED, ACC, rows
        p = 2 ** 15 - 1
        w2, w4 = J.widths(J.W2, J.W2), J.widths(J.W4, J.W4)
        out += [(J.Job(op, J.SAT, count=8, a=1, b=2, fmt=x.INT16, param=15, widths=w2, scalar=1), job_regs(rng, mode),
                 {1: handle(2, x.INT16, 2, [-2 ** 15] * 8), 2: handle(2, x.INT16, 2, [-2 ** 15] * 8)}),
                (J.Job(op, count=8, rows=2, a=1, apitch=8, b=2, bpitch=8, fmt=x.INT32, widths=w4, scalar=3),
                 job_regs(rng, mode), {1: ints_handle(rng, x.INT32, 16, edges=True),
                                       2: ints_handle(rng, x.INT32, 16, edges=True)}),
                (J.Job(op, J.ACC | J.SAT, count=4, a=1, b=2, fmt=x.INT16, param=2 | 0x20, widths=w2, scalar=4),
                 job_regs(rng, mode, r4=-5), {1: handle(1, x.INT16, 2, [3, p, -p, 3]),
                                              2: handle(1, x.INT16, 2, [1, p, p, 1])}),
                (J.Job(op, J.UNSIGNED, count=8, a=1, b=2, fmt=x.INT8, widths=J.widths(J.W1, J.W1), scalar=0),
                 job_regs(rng, mode), {1: ints_handle(rng, x.INT8, 8, True, True),
                                       2: ints_handle(rng, x.INT8, 8, True)}),
                (J.Job(op, count=6, a=1, b=2, fmt=x.FIXED, widths=w4, scalar=7), job_regs(rng, mode),
                 {1: ints_handle(rng, x.FIXED, 6, edges=True), 2: ints_handle(rng, x.FIXED, 6)})]
        if op == J.VSUM:
            out.append((J.Job(op, J.COMPLEX | J.SAT, count=3, a=1, fmt=x.INT16, widths=w2, scalar=2),
                        job_regs(rng, mode), {1: ints_handle(rng, x.INT16, 6, edges=True)}))
            for j, _, mem in out:
                j.b = j.boff = j.strb = j.bpitch = 0
                j.param = 0 if j.fmt in J.INTEGER else j.param
                mem.pop(2, None)
    elif op in (J.VMAX, J.VMIN):
        ties = [F(3), F(-1), F(7), F(-9), F(7), F(-9), F(2), F(0)]
        out = [(J.Job(op, count=8, a=1, fmt=sm, scalar=3), job_regs(rng, mode), {1: handle(8, sm, False, ties)}),
               (J.Job(op, count=8, a=1, aoff=7, stra=-1, fmt=sm, scalar=3), job_regs(rng, mode),
                {1: handle(8, sm, False, ties)}),
               (J.Job(op, count=6, a=1, aoff=3, stra=2, fmt=x.MBF32, scalar=6, widths=W4),
                job_regs(rng, mode), {1: full(rng, 8, x.MBF32, True, mode, op)}),
               (J.Job(op, count=1, a=1, fmt=sm, scalar=0), job_regs(rng, mode), {1: full(rng, 2, sm, False, mode,
                                                                                          op)}),
               (J.Job(op, count=16, a=1, fmt=x.IEEE32, scalar=0), job_regs(rng, mode),
                {1: handle(16, x.IEEE32, False, [F(1), F(2)] + [F(0)] * 2) + b""})]
        # IEEE32's specials: +inf loads as +max with OPERR, NaN as 0 with OPERR
        mem = out[-1][2][1]
        mem[16:20] = x.ieee32_bytes(0, 255, 0)[:4]
        mem[24:28] = x.ieee32_bytes(0, 255, 1)[:4]
        mem[32:36] = x.ieee32_bytes(1, 255, 0)[:4]
        # integers, signed and unsigned, ties and rows
        tie = [3, -1, 7, -9, 7, -9, 2, 0]
        out += [(J.Job(op, count=4, rows=2, a=1, apitch=4, fmt=x.INT16, widths=J.widths(J.W2), scalar=2),
                 job_regs(rng, mode), {1: handle(2, x.INT16, 2, tie)}),
                (J.Job(op, J.UNSIGNED, count=8, a=1, fmt=x.INT8, widths=J.widths(J.W1), scalar=4),
                 job_regs(rng, mode), {1: handle(1, x.INT8, 1, tie)}),
                (J.Job(op, count=8, a=1, fmt=x.INT32, widths=J.widths(J.W4), scalar=6), job_regs(rng, mode),
                 {1: ints_handle(rng, x.INT32, 8, edges=True)})]
    elif op == J.VGATHER:
        table = [job_value(rng, sm, mode, op) for _ in range(8)]
        idx = [F(v) for v in (0, 7, 3, 3, 8, -1, 2, 5)]
        fidx = [F(27, 10), F(-1, 2), F(6), F(1, 3), F(2 ** 40), F(-7, 4), F(4), F(1)]
        fx_table = [rng.getrandbits(31) for _ in range(16)]
        out = [(J.Job(op, count=8, a=1, b=2, d=3, fmt=sm, param=x.INT16), job_regs(rng, mode),
                {1: handle(8, x.INT16, False, idx), 2: handle(8, sm, False, table), 3: handle(8, sm, False, [])}),
               (J.Job(op, count=8, a=1, b=2, boff=7, strb=-1, d=3, fmt=sm, param=x.MBF40), job_regs(rng, mode),
                {1: handle(8, x.MBF40, False, [x.round_bits(v, 32, "even") for v in fidx]),
                 2: handle(8, sm, False, table), 3: handle(8, sm, False, [])}),
               (J.Job(op, count=6, a=1, aoff=3, stra=2, b=2, boff=2, strb=2, d=3, fmt=x.FIXED, param=x.INT32,
                      widths=W4), job_regs(rng, mode),
                {1: handle(8, x.INT32, True, [F(v) for v in (0, 1, 2, 3, 4, 5, 6, 7, 0, 1, 6, 2, 7, 3, 5, 9)]),
                 2: handle(8, x.FIXED, True, fx_table), 3: handle(8, x.FIXED, True, [])})]
        if mode == 0:                           # a palette: byte indices, unsigned, into a table of halfwords
            pal = [rng.randint(0, 0xFFFF) for _ in range(16)]
            out.append((J.Job(op, J.UNSIGNED, count=16, a=1, b=2, d=3, fmt=x.INT16, param=x.INT8,
                              widths=J.widths(J.W1, J.W2, J.W2)), job_regs(rng, mode),
                        {1: handle(2, x.INT8, 1, [0, 15, 255, 128, 7, 16, 3, 3, 200, 1, 2, 14, 13, 12, 0, 9]),
                         2: handle(4, x.INT16, 2, pal), 3: handle(4, x.INT16, 2, [])}))
    elif op == J.VATAN2:
        out = [(J.Job(op, count=8, a=1, b=2, d=3, fmt=sm), job_regs(rng, mode),
                {1: full(rng, 8, sm, False, mode, op), 2: full(rng, 8, sm, False, mode, op), 3: handle(16, sm, False,
                                                                                                       [])}),
               (J.Job(op, count=6, a=1, aoff=3, stra=2, b=2, boff=15, strb=-2, d=3, doff=10, strd=-1, fmt=x.MBF32,
                      widths=W4), job_regs(rng, mode),
                {1: full(rng, 8, x.MBF32, True, mode, op), 2: full(rng, 8, x.MBF32, True, mode, op),
                 3: handle(8, x.MBF32, True, [])}),
               (J.Job(op, count=8, a=1, b=2, d=3, fmt=sm), job_regs(rng, mode),
                {1: handle(8, sm, False, [F(0), F(0), F(1), F(-1), F(0), F(0), F(-3), x.max_value(job_bits(sm, mode))]),
                 2: handle(8, sm, False, [F(0), F(-1), F(0), F(0), F(1), F(-2), F(-4), x.max_value(job_bits(sm, mode))]),
                 3: handle(16, sm, False, [])})]
    elif op == J.VPOLY:
        coef = [job_value(rng, sm, mode, op, -3, 3) for _ in range(8)]
        out = [(J.Job(op, count=8, a=1, b=2, d=3, fmt=sm, param=3), job_regs(rng, mode),
                {1: full(rng, 8, sm, False, mode, op), 2: handle(8, sm, False, coef), 3: handle(8, sm, False, [])}),
               (J.Job(op, J.ACC, count=8, a=1, b=2, d=1, fmt=sm, param=0, scalar=4), job_regs(rng, mode),
                {1: full(rng, 8, sm, False, mode, op), 2: handle(8, sm, False, coef)}),
               (J.Job(op, count=6, a=1, aoff=3, stra=2, b=2, boff=15, strb=-2, d=3, fmt=x.MBF32, param=7,
                      widths=W4), job_regs(rng, mode),
                {1: full(rng, 8, x.MBF32, True, mode, op, edges=True), 2: handle(8, x.MBF32, True, [x.round_bits(c, 24, "even") for c in coef * 2]),
                 3: handle(8, x.MBF32, True, [])})]
    elif op == J.MATMUL:                        # ROWS m, PARAM n, COUNT p; each matrix's rows its pitch apart
        out = [(J.Job(op, count=2, rows=3, param=4, a=1, apitch=4, b=2, bpitch=2, d=3, dpitch=2, fmt=sm),
                job_regs(rng, mode), {1: full(rng, 12, sm, False, mode, op), 2: full(rng, 8, sm, False, mode, op),
                                      3: handle(6, sm, False, [])}),
               (J.Job(op, count=3, rows=3, param=3, a=1, aoff=3, apitch=3, b=2, bpitch=3, d=3, dpitch=3,
                      fmt=x.MBF32, widths=W4),
                job_regs(rng, mode), {1: full(rng, 6, x.MBF32, True, mode, op), 2: full(rng, 5, x.MBF32, True, mode, op),
                                      3: handle(5, x.MBF32, True, [])}),
               (J.Job(op, count=2, rows=2, param=2, a=1, apitch=2, b=2, bpitch=2, d=3, dpitch=2, fmt=x.MBF40),
                job_regs(rng, mode),
                {1: full(rng, 4, x.MBF40, False, mode, op, edges=True), 2: full(rng, 4, x.MBF40, False, mode, op,
                                                                                edges=True),
                 3: handle(4, x.MBF40, False, [])})]
        if mode == 0:                           # B transposed by its strides; FIXED, saturating; 200 columns wide
            out += [(J.Job(op, J.SAT, count=3, rows=2, param=3, a=1, apitch=3, b=2, strb=3, bpitch=1, d=3, dpitch=3,
                           fmt=x.FIXED, widths=W4), job_regs(rng, mode),
                     {1: ints_handle(rng, x.FIXED, 6, edges=True), 2: ints_handle(rng, x.FIXED, 9),
                      3: handle(3, x.FIXED, 4, [])}),
                    (J.Job(op, count=2, rows=1, param=200, a=1, b=2, bpitch=2, d=3, fmt=x.INT16,
                           widths=J.widths(J.W2, J.W2, J.W2)), job_regs(rng, mode),
                     {1: ints_handle(rng, x.INT16, 200), 2: ints_handle(rng, x.INT16, 400), 3: handle(1, x.INT16, 2,
                                                                                                      [])})]
    elif op == J.MAT4:
        out = [(J.Job(op, count=3, a=1, b=2, d=3, fmt=sm), job_regs(rng, mode),
                {1: full(rng, 12, sm, False, mode, op), 2: full(rng, 16, sm, False, mode, op),
                 3: handle(12, sm, False, [])}),
               (J.Job(op, count=2, a=1, stra=2, b=2, d=3, doff=4, strd=-1, fmt=x.MBF32, widths=W4),
                job_regs(rng, mode),
                {1: full(rng, 8, x.MBF32, True, mode, op), 2: full(rng, 8, x.MBF32, True, mode, op),
                 3: handle(4, x.MBF32, True, [])}),
               (J.Job(op, count=2, a=1, b=2, d=1, fmt=sm), job_regs(rng, mode),        # in place
                {1: full(rng, 8, sm, False, mode, op, edges=True), 2: full(rng, 16, sm, False, mode, op)})]
        if mode == 0:                           # a 3-D transform in 16.16
            out.append((J.Job(op, count=3, a=1, b=2, d=3, fmt=x.FIXED, widths=W4), job_regs(rng, mode),
                        {1: ints_handle(rng, x.FIXED, 12), 2: ints_handle(rng, x.FIXED, 16, edges=True),
                         3: handle(6, x.FIXED, 4, [])}))
    elif op == J.FFTPASS:
        out = []
        tw = full(rng, 8, sm, False, mode, op)
        data = full(rng, 16, sm, False, mode, op)
        for p in range(3):              # three passes over 8 points, in place
            out.append((J.Job(op, count=8, a=1, b=2, d=1, fmt=sm, param=p), job_regs(rng, mode),
                        {1: bytearray(data), 2: bytearray(tw)}))
        out.append((J.Job(op, J.COMPLEX, count=4, a=1, aoff=6, stra=-1, b=2, d=3, fmt=x.MBF32, param=1, widths=W4),
                    job_regs(rng, mode), {1: full(rng, 4, x.MBF32, True, mode, op),
                                          2: full(rng, 2, x.MBF32, True, mode, op),
                                          3: handle(4, x.MBF32, True, [])}))
        out.append((J.Job(op, count=2, a=1, b=2, d=3, fmt=x.MBF40), job_regs(rng, mode),
                    {1: full(rng, 4, x.MBF40, False, mode, op, edges=True),
                     2: full(rng, 2, x.MBF40, False, mode, op, edges=True), 3: handle(4, x.MBF40, False, [])}))
        # the first pass with A bit-reversed as it loads: BITREV and pass 0 in one job
        out.append((J.Job(op, count=8, a=1, b=2, d=3, fmt=sm, param=3 << 8, modes=J.modes(J.BITREVERSED)),
                    job_regs(rng, mode), {1: bytearray(data), 2: bytearray(tw), 3: handle(16, sm, False, [])}))
    elif op == J.BITREV:
        out = [(J.Job(op, count=8, a=1, d=3, fmt=sm), job_regs(rng, mode),
                {1: full(rng, 8, sm, False, mode, op), 3: handle(8, sm, False, [])}),
               (J.Job(op, J.COMPLEX, count=4, a=1, d=3, doff=6, strd=-1, fmt=x.MBF32, widths=W4), job_regs(rng, mode),
                {1: full(rng, 4, x.MBF32, True, mode, op), 3: handle(4, x.MBF32, True, [])}),
               (J.Job(op, count=8, a=1, d=1, fmt=sm), job_regs(rng, mode),            # in place: what order gives
                {1: full(rng, 8, sm, False, mode, op)}),
               (J.Job(op, count=1, a=1, d=3, fmt=x.IEEE32), job_regs(rng, mode),
                {1: handle(1, x.IEEE32, False, [F(3)]), 3: handle(1, x.IEEE32, False, [])})]
        if mode == 0:                           # bytes, two rows
            out.append((J.Job(op, count=8, rows=2, a=1, apitch=8, d=3, dpitch=8, fmt=x.INT8,
                              widths=J.widths(J.W1, d=J.W1)), job_regs(rng, mode),
                        {1: ints_handle(rng, x.INT8, 16), 3: handle(2, x.INT8, 1, [])}))
    elif op == J.FTOA:
        vals = [F(5, 2), F(-1, 3), F(10 ** 7), F(1, 10 ** 6), x.max_value(bits), F(0)]
        out = [(J.Job(op, a=0, d=3, doff=3 if i % 2 else 1, scalar=i, fmt=0, widths=W4 if i % 2 else 0),
                job_regs(rng, mode, **{f"r{i}": v}), {3: handle(6, x.MBF40, False, [])})
               for i, v in enumerate(vals)]
    elif op == J.ATOF:
        texts = [b"2.5", b" -1.5E+10", b"1E39\0", b"0.1", b"16777217", b"1E-45", b"1D2!", b"" ]
        out = []
        for i, t in enumerate(texts):
            mem = bytearray([FILL]) * 48
            at = 12 if i % 2 else 8
            mem[at:at + 32] = (t + b"\0" + bytes(32))[:32]
            out.append((J.Job(op, a=1, aoff=3 if i % 2 else 1, scalar=i % 8, fmt=0, widths=W4 if i % 2 else 0),
                        job_regs(rng, mode), {1: mem}))
    elif op == J.SYNC:
        out = [(J.Job(op, count=1, fmt=0), job_regs(rng, mode), {}),
               (J.Job(op, count=65535, a=7, d=9, fmt=0x0F, scalar=7), job_regs(rng, mode), {1: handle(1, 0, False,
                                                                                                      [])})]
    else:
        raise ValueError(f"no cases for job {op:#04x}")
    if mode == 0:
        out += refusals(op, mode, rng)
    return out


def refused_cases(rng):
    """Refusals that belong to no one operation: operations the card doesn't have (E_BADJOB), an overlay's with
    none loaded (E_NOUCODE), reserved bits, COUNT 0, R[s] past R7, a format wider than an operand's elements, MATMUL's
    n, an FFT's size and pass, SAT and UNSIGNED where no format takes them, an integer format where the operation
    has no integer rule, the address modes' and PARAM's rules, and E_BADJOB before E_HANDLE."""
    regs = job_regs(rng, 0)
    mem = {1: full(rng, 4, x.MBF40, False, 0, 0), 2: full(rng, 4, x.MBF40, False, 0, 0),
           3: full(rng, 4, x.MBF40, False, 0, 0)}
    w2 = J.widths(J.W2, J.W2, J.W2)
    jobs = [J.Job(0x00), J.Job(0x04, a=1, d=3), J.Job(0xC0), J.Job(0xFF), J.Job(0x80, a=1, d=3), J.Job(0xBF),
            J.Job(J.VADD, 0x01, count=2, a=1, b=2, d=3), J.Job(J.VADD, 0x80, count=2, a=1, b=2, d=3),
            J.Job(J.VADD, count=0, a=1, b=2, d=3), J.Job(J.VADD, count=2, a=1, b=2, d=3, reserved=1),
            J.Job(J.VADD, count=2, a=1, b=2, d=3, fmt=8), J.Job(J.VADD, count=2, a=1, b=2, d=3, fmt=x.MBF40, widths=W4),
            J.Job(J.VCONV, count=2, a=1, d=3, param=0x71, widths=W4), J.Job(J.VCLAMP, count=2, a=1, d=3, scalar=7),
            J.Job(J.VSUM, J.COMPLEX, count=2, a=1, scalar=7), J.Job(J.VADD, J.ACC | J.COMPLEX, count=1, a=1, b=2, d=3,
                                                                    scalar=7),
            J.Job(J.VDIV, J.COMPLEX, count=1, a=1, b=2, d=3), J.Job(J.VSCALE, J.ACC, count=1, a=1, d=3),
            J.Job(J.MATMUL, count=1, a=1, b=2, d=3, param=0),
            J.Job(J.MATMUL, count=1, a=1, b=2, d=3, param=1 | 1 << 8, modes=J.modes(J.BITREVERSED)),
            J.Job(J.FFTPASS, count=3, a=1, b=2, d=3), J.Job(J.FFTPASS, count=4, a=1, b=2, d=3, param=2),
            J.Job(J.FFTPASS, count=1, a=1, b=2, d=3), J.Job(J.BITREV, count=6, a=1, d=3),
            J.Job(J.FTOA, count=2, d=3), J.Job(J.VGATHER, count=1, a=1, b=2, d=3, param=0x13),
            J.Job(J.VADD, 0x01, count=1, a=9, b=2, d=3),
            # host 0.4's own
            J.Job(J.VADD, J.SAT, count=2, a=1, b=2, d=3, fmt=x.MBF40),                  # SAT on a float
            J.Job(J.VADD, J.UNSIGNED, count=2, a=1, b=2, d=3, fmt=x.FIXED),             # UNSIGNED on FIXED
            J.Job(J.VADD, count=2, a=1, b=2, d=3, fmt=x.INT16, widths=0xC0 | w2),       # WIDTHS's bits 7-6
            J.Job(J.VADD, count=2, a=1, b=2, d=3, modes=0x40),                          # MODES's bits 7-6
            J.Job(J.VADD, count=2, a=1, b=2, d=3, modes=J.modes(3)),                    # a mode 3
            J.Job(J.VCOPY, count=256, rows=256, a=1, d=3),                              # COUNT x ROWS past 65,535
            J.Job(J.VSQRT, count=2, a=1, d=3, fmt=x.INT32),                             # no integer rule
            J.Job(J.VMUL, J.COMPLEX, count=1, a=1, b=2, d=3, fmt=x.INT16, widths=w2),   # nor a complex product
            J.Job(J.SAXPY, J.ACC, count=1, a=1, b=2, d=3, fmt=x.MBF40),                 # ACC: integers' alone
            J.Job(J.VMUL, count=1, a=1, b=2, d=3, fmt=x.FIXED, param=1),                # FIXED's shift is 16
            J.Job(J.VMUL, count=1, a=1, b=2, d=3, fmt=x.INT16, param=0x40, widths=w2),  # PARAM's bits 6-7
            J.Job(J.VADD, count=2, a=1, b=2, d=3, param=1 << 8),                        # no bit-reversed unit
            J.Job(J.VADD, count=4, a=1, b=2, d=3, modes=J.modes(J.BITREVERSED)),        # its bits 0
            J.Job(J.VADD, count=4, a=1, b=2, d=3, param=3 << 8, modes=J.modes(J.BITREVERSED)),   # COUNT not 8n
            J.Job(J.VADD, count=1, a=1, b=2, d=3, param=21 << 8, modes=J.modes(J.BITREVERSED)),  # past 20 bits
            J.Job(J.VGATHER, count=2, a=1, b=2, d=3, param=1 << 8, modes=J.modes(b=J.BITREVERSED)),
            J.Job(J.FFTPASS, count=8, a=1, b=2, d=3, param=3 << 8, modes=J.modes(b=J.BITREVERSED)),   # R57-1
            J.Job(J.MAT4, count=2, a=1, b=2, d=3, param=1 << 8, modes=J.modes(b=J.BITREVERSED)),
            J.Job(J.VBIQUAD, count=2, a=1, b=2, d=3, param=1 << 8, modes=J.modes(b=J.BITREVERSED)),  # R58-1
            J.Job(J.FTOA, count=1, d=3, modes=J.modes(d=J.CIRCULAR)),                   # text is linear
            J.Job(J.VGATHER, count=2, a=1, b=2, d=3, modes=J.modes(b=J.CIRCULAR)),      # an indexed operand isn't
            J.Job(J.VSCATTER, count=2, a=1, b=2, d=3, modes=J.modes(d=J.CIRCULAR)),     # circular (ooap issue 46)
            J.Job(J.VHIST, count=2, a=1, d=3, modes=J.modes(d=J.CIRCULAR)),
            J.Job(J.VADD, count=2, a=9, b=2, d=3, modes=J.modes(J.CIRCULAR)),           # E_HANDLE
            J.Job(J.VADD, count=1, a=1, aoff=4, b=2, d=3, widths=J.widths(J.W8), fmt=x.MBF40),    # E_RANGE
            ]
    return [(j, regs, {h: bytearray(b) for h, b in mem.items()}) for j in jobs]


def job_plan():
    files = []
    for op in sorted(J.SHAPES):
        modes = (0,) if op in (J.VFXRECIP, J.SYNC) + INT_ONLY_MODE_0 else x.MODES
        for mode in modes:
            seed = SEED_BASE + ((JOB_OP + op) << 16) + (mode << 8) + JOB_FORMATS
            cases = job_cases(op, mode, random.Random(seed))
            if mode == 0:
                cases += [c for c in shape_cases(random.Random(SEED_BASE + JOB_OP)) if c[0].op == op]
            files.append(("job", JOB_OP + op, mode, JOB_FORMATS, seed, cases))
    seed = SEED_BASE + (JOB_SEVERAL << 16) + JOB_FORMATS
    files.append(("job", JOB_SEVERAL, 0, JOB_FORMATS, seed, refused_cases(random.Random(seed))))
    return files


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
                    pairs = compare_pairs(fmt) if op == x.FCMP else edge_pairs(fmt)
                    if op != x.FCMP and not mode & x.SINGLE:
                        pairs += [p for p in edge_pairs_32(fmt) if p not in pairs]
                    edge = [(a, b, rfmt) for a, b in pairs]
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
    return files + job_plan()


def build(entry, commit):
    """One planned file's bytes, made at commit."""
    set_name, op, mode, fmt, seed, cases = entry
    if set_name == "job":
        recs = [job_record(c, mode) for c in cases]
        return pack_header(op, mode, fmt, len(recs), seed, commit, set_name, JOB_MINOR, JOB_RECORD_LEN) \
            + b"".join(recs)
    recs = records_for(op, mode, fmt, cases, by_card=set_name == "card")
    return pack_header(op, mode, fmt, len(recs), seed, commit, set_name) + b"".join(recs)


def entry_name(entry):
    set_name, op, mode, fmt = entry[:4]
    if set_name == "job":
        return f"job/{job_file_name(op, mode)}"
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
        f"version {MAJOR}.{JOB_MINOR}: the job files' headers name {MAJOR}.{JOB_MINOR}, and the others keep "
        f"{MAJOR}.{MINOR}'s, whose layout is unchanged.",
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
        "- **`job/`:** the job operations, one file an operation and mode, bit for bit against `ref.jobs` "
        "element by element, on host 0.4's 44-byte JOB: plain runs, 4-byte elements from odd elements and negative "
        "strides, results overlapping their operands, ACC, COMPLEX, the edges and their exceptions, the integer "
        "formats wrapping and saturating, rows and pitches, circular and bit-reversed operands, and in mode `mbf` "
        "the refusals (`E_RANGE`, `E_HANDLE`, `E_BADJOB`); `refused-mbf.vec` holds the refusals of no one "
        "operation.",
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
