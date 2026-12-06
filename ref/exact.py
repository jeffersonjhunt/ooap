"""ref.exact: the OO-AP's basic operations, each computed exactly and rounded once.

AP3's set (docs/plan.md, section 6): the loads and stores of formats 0-7, FADD, FSUB, FMUL, FDIV, FCMP, FSQRT,
FINT, FTRUNC, and the fixed-point FXMUL, FXDIV and FXRECIP. Every value is a fractions.Fraction, so a result is
the true value until the one rounding that the mode asks for; the square root is exact by math.isqrt. Nothing
here needs mpmath, which the transcendentals (AP5) will.

The rules, written down here as contract (a) says they would be (contracts/host.md, "Formats" and "Rounding";
docs/ref.md records them and the owner's decisions of 2026-12-06):

- A register holds 0, or a sign and a mantissa of PREC bits (32, or 24 under CONTROL's SINGLE) times a power of
  2, inside MBF's range: 2^-128 <= |x| < 2^127. A result outside it saturates to +-max (OVF) or flushes to 0
  (UNF), judged after rounding.
- In nearest-even mode an arithmetic result (FADD, FSUB, FMUL, FDIV, FSQRT) is the true value rounded once, a half
  to even. In MBF mode FADD, FSUB, FMUL and FDIV are GW-BASIC's own steps, quirks included (ref.gw; the owner,
  2026-12-06), and FSQRT rounds once, a half to even.
- A conversion (a load, or a store to a narrower float format) rounds to nearest; a half goes away from zero in
  MBF mode, as GW-BASIC's $CSD (CSNG) rounds, and to even in nearest-even mode.
- A store to an integer or FIXED truncates toward zero, and saturates with OPERR outside the range.
- Fixed point is the spec's C definitions exactly (docs/spec.md, section 5), in 32-bit two's complement.

The numbers are contract (a)'s (contracts/host.toml); ref/test_exact.py holds them to the table.
"""

import math
from fractions import Fraction

from ref import gw

# Formats (FMT)
MBF40, IEEE32, INT8, INT16, INT32, FIXED, MBF32, MBF64 = range(8)
FORMAT_NAMES = {MBF40: "mbf40", IEEE32: "ieee32", INT8: "int8", INT16: "int16", INT32: "int32", FIXED: "fixed",
                MBF32: "mbf32", MBF64: "mbf64"}
FORMAT_BYTES = {MBF40: 5, IEEE32: 4, INT8: 1, INT16: 2, INT32: 4, FIXED: 4, MBF32: 4, MBF64: 8}

# ERRCODE's bits
OVF, UNF, DZ, OPERR, BADOP, NOUCODE, INEXACT = 0x01, 0x02, 0x04, 0x08, 0x10, 0x40, 0x80

# CONTROL's mode bits
ROUND = 0x10        # 0 MBF, 1 nearest-even
SINGLE = 0x80       # every result rounded to 24 bits
MODES = (0x00, SINGLE, ROUND, ROUND | SINGLE)

# Scalar commands (CMD), the ones AP3 models
FLD, FADD, FSUB, FMUL, FDIV, FCMP, FSQRT = 0x01, 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D
FINT, FTRUNC = 0x10, 0x11
FXMUL, FXDIV, FXRECIP = 0x20, 0x21, 0x22
OP_NAMES = {FLD: "fld", FADD: "fadd", FSUB: "fsub", FMUL: "fmul", FDIV: "fdiv", FCMP: "fcmp", FSQRT: "fsqrt",
            FINT: "fint", FTRUNC: "ftrunc", FXMUL: "fxmul", FXDIV: "fxdiv", FXRECIP: "fxrecip"}
CMP_LT, CMP_EQ, CMP_GT = 0xFF, 0x00, 0x01

# The register's range: MBF's, an exponent byte of 1-255 (a value 0.1mmm... times 2^(byte - 128))
TINY = Fraction(1, 2 ** 128)        # the smallest magnitude, exponent byte 1
HUGE = Fraction(2 ** 127)           # the first magnitude past exponent byte 255
IEEE_TINY = Fraction(1, 2 ** 126)   # binary32's smallest normal
INT_RANGE = {INT8: (-2 ** 7, 2 ** 7 - 1), INT16: (-2 ** 15, 2 ** 15 - 1), INT32: (-2 ** 31, 2 ** 31 - 1),
             FIXED: (-2 ** 31, 2 ** 31 - 1)}


class ModelError(Exception):
    """A caller's mistake: a value that can't be what the model was asked to encode."""


def prec(mode):
    """The register's mantissa bits in this mode."""
    return 24 if mode & SINGLE else 32


def conversion_rule(mode):
    """How a conversion breaks a tie: away from zero in MBF mode ($CSD's), to even in nearest-even mode."""
    return "even" if mode & ROUND else "away"


ARITHMETIC_RULE = "even"    # a true value's one rounding: nearest-even mode's arithmetic, and FSQRT in both


def max_value(bits):
    """+max with a mantissa of this many bits: exponent byte 255, the mantissa all ones."""
    return HUGE - HUGE / 2 ** bits


def floor_log2(x):
    """floor(log2(x)) of a positive Fraction, exactly."""
    n, d = x.numerator, x.denominator
    k = n.bit_length() - d.bit_length()
    if (n >= d << k) if k >= 0 else (n << -k >= d):
        return k
    return k - 1


def round_bits(x, bits, rule):
    """x rounded to a mantissa of `bits` significant bits, by `rule`: "even", "away" or "trunc"."""
    if rule not in ("even", "away", "trunc"):
        raise ModelError(f"no rounding rule {rule!r}")
    if x == 0:
        return Fraction(0)
    a = abs(x)
    shift = bits - 1 - floor_log2(a)              # a * 2^shift is in [2^(bits-1), 2^bits)
    scaled = a * Fraction(2) ** shift
    n, rem = divmod(scaled.numerator, scaled.denominator)
    twice = 2 * rem
    den = scaled.denominator
    if rule != "trunc" and (twice > den or (twice == den and (rule == "away" or n & 1))):
        n += 1
    r = Fraction(n) / Fraction(2) ** shift
    return -r if x < 0 else r


def fit(x, bits, rule):
    """Round x to the register (or a store's) mantissa, then hold it to MBF's range. Returns (value, flags)."""
    r = round_bits(x, bits, rule)
    if abs(r) >= HUGE:
        m = max_value(bits)
        return (-m if r < 0 else m), OVF
    if r != 0 and abs(r) < TINY:
        return Fraction(0), UNF
    return r, 0


# --- The formats' bytes ---------------------------------------------------------------------------------------------

def _mbf_parts(x, bits):
    """(exponent byte, mantissa with its top bit, sign) of a nonzero value that has `bits` bits or fewer."""
    a = abs(x)
    power = floor_log2(a) + 1                     # a = f * 2^power, f in [1/2, 1)
    exp = power + 128
    m = a * Fraction(2) ** (bits - power)
    if m.denominator != 1 or not 1 <= exp <= 255:
        raise ModelError(f"{x} doesn't fit an MBF mantissa of {bits} bits")
    return exp, m.numerator, 0x80 if x < 0 else 0


def _mbf_value(exp, m, sign, bits):
    if exp == 0:
        return Fraction(0)
    v = Fraction(m) * Fraction(2) ** (exp - 128 - bits)
    return -v if sign else v


def decode(fmt, data):
    """The exact value a format's bytes hold, before any rounding. IEEE32's specials come back as strings:
    "+inf", "-inf", "nan"; a denormal or a zero as 0."""
    b = bytes(data)
    if fmt not in FORMAT_BYTES:
        raise ModelError(f"no format {fmt}")
    if len(b) < FORMAT_BYTES[fmt]:
        raise ModelError(f"format {fmt} wants {FORMAT_BYTES[fmt]} bytes")
    if fmt == MBF40:
        m = ((b[1] | 0x80) << 24) | (b[2] << 16) | (b[3] << 8) | b[4]
        return _mbf_value(b[0], m, b[1] & 0x80, 32)
    if fmt == MBF32:
        m = ((b[2] | 0x80) << 16) | (b[1] << 8) | b[0]
        return _mbf_value(b[3], m, b[2] & 0x80, 24)
    if fmt == MBF64:
        m = ((b[6] | 0x80) << 48) | int.from_bytes(b[0:6], "little")
        return _mbf_value(b[7], m, b[6] & 0x80, 56)
    if fmt == IEEE32:
        w = int.from_bytes(b[0:4], "little")
        sign, e, frac = w >> 31, (w >> 23) & 0xFF, w & 0x7FFFFF
        if e == 0xFF:
            return "nan" if frac else ("-inf" if sign else "+inf")
        if e == 0:
            return Fraction(0)
        v = Fraction((1 << 23) | frac) * Fraction(2) ** (e - 127 - 23)
        return -v if sign else v
    n = int.from_bytes(b[0:FORMAT_BYTES[fmt]], "little", signed=True)
    return Fraction(n, 65536) if fmt == FIXED else Fraction(n)


def encode(fmt, x):
    """A value's bytes in a format, padded to 8. The value must fit the format exactly (a store rounds first)."""
    x = Fraction(x)
    if fmt == MBF40:
        out = bytes(5) if x == 0 else _enc_mbf40(x)
    elif fmt == MBF32:
        if x == 0:
            out = bytes(4)
        else:
            exp, m, s = _mbf_parts(x, 24)
            out = bytes([m & 0xFF, (m >> 8) & 0xFF, ((m >> 16) & 0x7F) | s, exp])
    elif fmt == MBF64:
        if x == 0:
            out = bytes(8)
        else:
            exp, m, s = _mbf_parts(x, 56)
            out = (m & ((1 << 48) - 1)).to_bytes(6, "little") + bytes([((m >> 48) & 0x7F) | s, exp])
    elif fmt == IEEE32:
        out = _enc_ieee32(x)
    elif fmt in INT_RANGE:
        n = x * 65536 if fmt == FIXED else x
        lo, hi = INT_RANGE[fmt]
        if n.denominator != 1 or not lo <= n <= hi:
            raise ModelError(f"{x} isn't a {FORMAT_NAMES[fmt]}")
        out = int(n).to_bytes(FORMAT_BYTES[fmt], "little", signed=True)
    else:
        raise ModelError(f"no format {fmt}")
    return out + bytes(8 - len(out))


def _enc_mbf40(x):
    exp, m, s = _mbf_parts(x, 32)
    return bytes([exp, ((m >> 24) & 0x7F) | s, (m >> 16) & 0xFF, (m >> 8) & 0xFF, m & 0xFF])


def _enc_ieee32(x):
    if x == 0:
        return bytes(4)
    a = abs(x)
    e = floor_log2(a)
    f = a * Fraction(2) ** (23 - e)
    if f.denominator != 1 or not -126 <= e <= 127:
        raise ModelError(f"{x} isn't a normal binary32")
    w = ((1 << 31) if x < 0 else 0) | ((e + 127) << 23) | (f.numerator - (1 << 23))
    return w.to_bytes(4, "little")


def ieee32_bytes(sign, biased, frac):
    """A binary32's bytes from its fields, for infinities, NaNs and denormals."""
    return ((sign << 31) | (biased << 23) | frac).to_bytes(4, "little") + bytes(4)


# --- Loads and stores -----------------------------------------------------------------------------------------------

def load(fmt, data, mode):
    """A load into a register, as FLD (or a command's source from OPBUF) does it. Returns (value, flags)."""
    if fmt not in FORMAT_BYTES:
        return Fraction(0), BADOP
    v = decode(fmt, data)
    bits, rule = prec(mode), conversion_rule(mode)
    if isinstance(v, str):                          # IEEE32's infinity or NaN
        if v == "nan":
            return Fraction(0), OPERR
        m = max_value(bits)
        return (-m if v == "-inf" else m), OPERR
    r, flags = fit(v, bits, rule)
    if fmt == MBF64 and r != v:
        flags |= INEXACT
    return r, flags


def store(fmt, x, mode):
    """A register stored in a format, as FST does it. Returns (8 bytes, flags)."""
    if fmt not in FORMAT_BYTES:
        return bytes(8), BADOP
    rule = conversion_rule(mode)
    if fmt in (MBF40, MBF64):
        return encode(fmt, x), 0                    # a register's 32 bits always fit
    if fmt == MBF32:
        r, flags = fit(x, 24, rule)
        return encode(fmt, r), flags
    if fmt == IEEE32:
        r = round_bits(x, 24, rule)
        if r != 0 and abs(r) < IEEE_TINY:
            return encode(fmt, 0), UNF
        return encode(fmt, r), 0                    # |r| <= 2^127 < FLT_MAX: never an overflow
    n = math.trunc(x * 65536 if fmt == FIXED else x)
    lo, hi = INT_RANGE[fmt]
    if n < lo or n > hi:
        n = lo if n < lo else hi
        return _int_bytes(fmt, n), OPERR
    return _int_bytes(fmt, n), 0


def _int_bytes(fmt, n):
    return n.to_bytes(FORMAT_BYTES[fmt], "little", signed=True) + bytes(8 - FORMAT_BYTES[fmt])


# --- The operations, on register values -----------------------------------------------------------------------------

def arithmetic(x, mode):
    """An arithmetic result's one rounding, into the register."""
    return fit(x, prec(mode), ARITHMETIC_RULE)


def mbf_mode(mode):
    return not mode & ROUND


def fadd(a, b, mode):
    if mbf_mode(mode):
        return gw.fadd(a, b, prec(mode))
    return arithmetic(a + b, mode)


def fsub(a, b, mode):
    if mbf_mode(mode):
        return gw.fsub(a, b, prec(mode))
    return arithmetic(a - b, mode)


def fmul(a, b, mode):
    if mbf_mode(mode):
        return gw.fmul(a, b, prec(mode))
    return arithmetic(a * b, mode)


def fdiv(a, b, mode):
    """a / b; a divide by 0 gives DZ and +-max with a's sign (+max for 0 / 0), as GW-BASIC's $DIV0S."""
    if b == 0:
        m = max_value(prec(mode))
        return (-m if a < 0 else m), DZ
    if mbf_mode(mode):
        return gw.fdiv(a, b, prec(mode))
    return arithmetic(a / b, mode)


def fcmp(a, b):
    """FCMP's OPBUF[0]: $FF, $00 or $01 as a is less than, equal to or greater than b."""
    return CMP_LT if a < b else (CMP_GT if a > b else CMP_EQ)


def fsqrt(b, mode):
    """The square root, rounded once; OPERR and 0 for a negative."""
    if b < 0:
        return Fraction(0), OPERR
    if b == 0:
        return Fraction(0), 0
    return arithmetic(exact_sqrt_bracket(b, prec(mode)), mode)


def exact_sqrt_bracket(x, bits):
    """A value that rounds as sqrt(x) does at `bits` bits, by any rule: sqrt(x) itself when it is a dyadic
    rational, else a point strictly between the same two integers at a scale where the rounding's boundaries are
    whole numbers."""
    t = x.denominator.bit_length() - 1             # x's denominator is 2^t
    if x.denominator != 1 << t:
        raise ModelError("a register value has a power of 2 below it")
    s = max((t + 1) // 2, bits + 3 - floor_log2(x) // 2)
    n = x * Fraction(4) ** s                        # an integer, with sqrt(n) >= 2^(bits+2)
    if n.denominator != 1:
        raise ModelError("scaling didn't make an integer")
    q = math.isqrt(n.numerator)
    if q * q == n.numerator:
        return Fraction(q) / Fraction(2) ** s
    return Fraction(2 * q + 1) / Fraction(2) ** (s + 1)


def fint(b, mode):
    """floor(b): an integer that the register's bits always hold."""
    return arithmetic(Fraction(math.floor(b)), mode)


def ftrunc(b, mode):
    return arithmetic(Fraction(math.trunc(b)), mode)


# --- Fixed point: the spec's C definitions, in 32-bit two's complement ------------------------------------------------

def _s32(n):
    n &= 0xFFFFFFFF
    return n - (1 << 32) if n & 0x80000000 else n


def _cdiv(a, b):
    """C's integer division: truncated toward zero."""
    q = abs(a) // abs(b)
    return q if (a < 0) == (b < 0) else -q


def fixed_mul(a, b):
    """FixedMul: (fixed_t)(((int64_t)a * b) >> 16), the shift arithmetic, the cast keeping 32 bits."""
    return _s32((a * b) >> 16)


def fixed_div(a, b):
    """FixedDiv: the clamp when (abs(a) >> 14) >= abs(b), else (fixed_t)(((int64_t)a << 16) / b). abs() is
    32-bit, so abs(INT32_MIN) is INT32_MIN; INT32_MIN / 0, a divide by 0 in C, takes the clamp's INT32_MIN."""
    aa, ab = _s32(abs(a)), _s32(abs(b))
    if (aa >> 14) >= ab or b == 0:
        return -2 ** 31 if (a ^ b) < 0 else 2 ** 31 - 1
    return _s32(_cdiv(a << 16, b))


def fixed_recip(x):
    """FixedRecip: 0xFFFFFFFF / x unsigned, and 0xFFFFFFFF for 0."""
    x &= 0xFFFFFFFF
    return 0xFFFFFFFF // x if x else 0xFFFFFFFF


# --- A command, as a vectors record asks it ------------------------------------------------------------------------

def execute(op, mode, fmt, a, b, result_fmt):
    """Run one command as contract (c) describes a record: A loaded into R[d] by FLD, B the source in OPBUF by
    FMT, CONTROL = mode, CMD = op, and the result stored by FST in result_fmt. Returns (result's 8 bytes,
    ERRCODE): ERRCODE is the command's ORed with the FST's that stores its result (FLD's round trip: the load's
    and the store's); FLD's setup of A isn't counted."""
    a, b = bytes(a) + bytes(8), bytes(b) + bytes(8)
    if op in (FXMUL, FXDIV, FXRECIP):
        x = int.from_bytes(a[0:4], "little", signed=True)
        y = int.from_bytes(a[4:8], "little", signed=True)
        if op == FXMUL:
            r = fixed_mul(x, y)
        elif op == FXDIV:
            r = fixed_div(x, y)
        else:
            r = _s32(fixed_recip(x))
        return r.to_bytes(4, "little", signed=True) + bytes(4), 0
    if op == FLD:
        v, f1 = load(fmt, a, mode)
        out, f2 = store(result_fmt, v, mode)
        return out, f1 | f2
    ra, _ = load(fmt, a, mode)
    src, fb = load(fmt, b, mode)
    if op == FCMP:
        return bytes([fcmp(ra, src)]) + bytes(7), fb
    if op in (FADD, FSUB, FMUL, FDIV):
        fn = {FADD: fadd, FSUB: fsub, FMUL: fmul, FDIV: fdiv}[op]
        r, fr = fn(ra, src, mode)
    elif op in (FSQRT, FINT, FTRUNC):
        r, fr = {FSQRT: fsqrt, FINT: fint, FTRUNC: ftrunc}[op](src, mode)
    else:
        raise ModelError(f"ref.exact has no operation {op:#04x} (AP3's set)")
    out, fs = store(result_fmt, r, mode)
    return out, fb | fr | fs
