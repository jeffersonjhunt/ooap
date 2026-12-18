# Derived from Microsoft GW-BASIC (1983).
# Copyright (c) Microsoft Corporation. MIT licence, see THIRD-PARTY.md.

"""ref.gw: MBF mode's arithmetic, GW-BASIC's own steps, quirks included (the owner, 2026-12-06).

FADD, FSUB, FMUL and FDIV in MBF mode (CONTROL's ROUND 0) don't round the true value once. They do what oodos 1.x's
GW-BASIC does with a single: what it keeps of each operand and product, its extension byte, and its tests. Each step
cites the routine's lines in oodos's `oodos/gwbasic/res/` (oodos f0cb684; math1.s and math2.s), which translate the
8086's MATH1 and MATH2 bit for bit. This is written from those routines' meaning, in Python's integers, and shares no
code with any other model.

The routines work on a single: a 24-bit mantissa and an 8-bit extension byte below it. Under SINGLE that is the
card's register exactly. Without SINGLE the register has 32 bits, and the same steps run with a 32-bit mantissa and
the same 8-bit extension byte (decided with the rest, 2026-12-06; GW-BASIC itself has no 32-bit single).

A value here is a Fraction, 0 or with at most `p` significant bits, in MBF's range. Each function returns
(value, flags): OVF with +-max where GW-BASIC prints "Overflow" and goes on with its infinity; DZ for a divide by 0;
UNF where GW-BASIC flushes a result that wasn't 0 to 0 with no message (the card sets UNF; contract (d) lets
GW-BASIC's data show nothing there).

Where real GW-BASIC 3.22, measured, differs from these routines, 3.22 wins (the owner, 2026-12-06): see FMUL's
overflow below, and docs/ref.md, "Checked against real GW-BASIC 3.22".
"""

from fractions import Fraction

OVF, UNF, DZ = 0x01, 0x02, 0x04
EXT = 8                         # the extension byte's bits (AH in the 8086's names)


def _max(p, sign):
    # math1.s 83-110, DOINF, and INFPD (1203): the infinity is exponent $FF, the mantissa all ones, signed.
    v = Fraction(2 ** 127) - Fraction(2 ** 127, 2 ** p)
    return -v if sign else v


def _split(v, p):
    """(sign, exponent byte, p-bit mantissa with its top bit) of a nonzero value."""
    a = abs(v)
    n, d = a.numerator, a.denominator
    k = n.bit_length() - d.bit_length()
    if not ((n >= d << k) if k >= 0 else (n << -k >= d)):
        k -= 1
    exp = k + 1 + 128                                # a = 0.1mmm... x 2^(exp - 128)
    m = a * Fraction(2) ** (p - (k + 1))
    if m.denominator != 1 or not 1 <= exp <= 255:
        raise ValueError(f"{v} isn't a register value of {p} bits")
    return (1 if v < 0 else 0), exp, m.numerator


def _join(sign, exp, m, p):
    if exp == 0:
        return Fraction(0)                           # an exponent of 0 is 0
    v = Fraction(m) * Fraction(2) ** (exp - 128 - p)
    return -v if sign else v


class _Overflow(Exception):
    """$OVFLS (math1.s 41): the infinity, and on. DOINF (81-88) signs it by the FAC's sign only while BH isn't 0.
    FADD has cleared BH by its overflows (FA20, 965), and SDIV's rounding carry runs through it, so those give
    +infinity whatever the result's sign: they raise this with sign 0. FMUL's overflows are signed (below)."""

    def __init__(self, sign):
        super().__init__()
        self.sign = sign


def _rouns(t, exp, p, sign):
    """$ROUNS then $ROUNM (math2.s 373-396): round the mantissa (t's top p bits) by its extension byte. ROUNS masks
    the byte to its top three bits (374, AND #$E0); $80 and up rounds up (378-379), and exactly $80 is a half, to
    even (392-396). A carry out of the mantissa raises the exponent (387-391), and past $FF overflows, to the
    infinity of `sign` (DOINF's, by what BH holds then). Returns (exponent, mantissa)."""
    ext = t & 0xE0
    m = t >> EXT
    if ext < 0x80:
        return exp, m                                # PAKSP: no carry
    m += 1
    if m == 1 << p:                                  # out of the top byte: STC / RCR, the exponent up
        exp += 1
        if exp == 0x100:
            raise _Overflow(sign)
        return exp, 1 << (p - 1)
    if ext == 0x80:                                  # TSTEVN: a half, to even
        m &= ~1
    return exp, m


def _norms(t, exp, p, sign):
    """$NORMS (math2.s 337-372): shift t (p + 8 bits) left until its top bit is set, a whole byte at a time while its
    top byte is 0 (346-359), then a bit at a time (360-365), the exponent counted down; 0 when the exponent runs out
    (346-348: 8 or less before a byte move; 364-366: 0 after a bit) or after a byte move per byte (358). Then
    $ROUNS; BH holds the exponent then, so an overflow is signed. Returns (exponent, mantissa); exponent 0 is a 0."""
    width = p + EXT
    top = 1 << (width - 1)
    full = (1 << width) - 1
    moves = width // 8                               # CX: 4 for the single
    while not t & top:
        if t >> (width - 8) == 0:
            if exp <= 8:
                return 0, 0
            exp -= 8
            t = (t << 8) & full
            moves -= 1
            if moves == 0:
                return 0, 0
            continue
        t = (t << 1) & full
        exp -= 1
        if exp == 0:
            return 0, 0
    return _rouns(t, exp, p, sign)


def _result(fn, exact, p):
    """Run a routine; turn its overflow into +-max and OVF, and a 0 that the true value isn't into UNF."""
    try:
        sign, exp, m = fn()
    except _Overflow as o:
        return _max(p, o.sign), OVF
    v = _join(sign, exp, m, p)
    if v == 0 and exact != 0:
        return v, UNF
    return v, 0


def fadd(a, b, p):
    """$FADDS (math1.s 910-1073): a + b."""
    a, b = Fraction(a), Fraction(b)
    if b == 0:                                       # 916-917: adding 0
        return a, 0
    if a == 0:                                       # 918-919
        return b, 0

    def run():
        # The larger exponent in AX:SI, the smaller in BX:DX (920-954); equal exponents swap nothing, and then
        # the order doesn't change the answer.
        sl, el, ml = _split(a, p)
        ss, es, ms = _split(b, p)
        if es > el:
            sl, el, ml, ss, es, ms = ss, es, ms, sl, el, ml
        cl = el - es
        sub = sl != ss                               # 955-957: the signs say subtract
        if cl >= p + 1:                              # 966-980: 25 bits apart or more: the larger, unrounded
            return sl, el, ml
        ov = 0                                       # AH, the extension byte; its bit 5 is sticky
        while cl:
            if cl >= 8:                              # 981-1004: a whole byte first
                old = ov
                ov = ms & 0xFF                       # the byte falling into AH
                if old:
                    ov |= 0x20                       # 983-989: a byte falling out of AH is sticky
                ms >>= 8
                cl -= 8
                if ov & 0x1F:                        # 1000-1004: and so are the bits below sticky
                    ov |= 0x20
                continue
            x = ((ms << EXT) | ov) >> 1              # 1012-1015: one bit right; AH's bit 0 is lost
            ms, ov = x >> EXT, x & 0xFF
            if ov & 0x10:                            # 1016-1018, 1005-1010: sticky shifted to bit 4: set it back
                ov |= 0x20
            cl -= 1
        if sub:
            # 1021-1053: AX:SI:00 - BX:DX:AH, the whole extension byte, its leftover low bits and all; a borrow
            # out negates the difference and the sign (1036-1053).
            t = (ml << EXT) - ((ms << EXT) | ov)
            sign = sl
            if t < 0:
                t, sign = -t, 1 - sign
            exp, m = _norms(t, el, p, sign)          # 1073: $NORMS
            return sign, exp, m
        v = ml + ms                                  # 1054-1064: add
        t = (v << EXT) | ov
        exp = el
        if v >> p:                                   # 1065-1070: a carry out: one bit right, so the sticky
            exp += 1                                 # bit goes to bit 4, which $ROUNS's mask drops
            if exp == 0x100:
                raise _Overflow(0)                   # 1072: BH is 0 (965): +infinity
            t >>= 1
        exp, m = _rouns(t, exp, p, 0)                # 1071: $ROUNS, BH still 0
        return sl, exp, m

    return _result(run, a + b, p)


def fsub(a, b, p):
    """$FSUBS (math1.s 910-914): a - b, b's sign turned and added."""
    return fadd(Fraction(a), -Fraction(b), p)


def fmul(a, b, p):
    """$FMULS (math2.s 200-248): a x b."""
    a, b = Fraction(a), Fraction(b)
    if a == 0 or b == 0:                             # 201-204
        return Fraction(0), 0

    def run():
        sa, ea, ma = _split(a, p)
        sb, eb, mb = _split(b, p)
        sign = sa ^ sb
        # $AEXPS (math1.s 838-901): the exponents added, less $101; $80 or more overflows; below -$80 is 0.
        ax = ea + eb - 0x101
        if ax >= 0x80:
            raise _Overflow(sign)                    # before 897 clears BH: signed
        exp = ax + 0x80
        if exp < 0:
            return sign, 0, 0
        # 205-240: the product, of which only the top p + 8 bits are kept (floor(A x B / 2^16) for the single).
        r = (ma * mb) >> (p - EXT)
        if r >> (p + EXT - 1):                       # 231-232, 238-240: already normalised: the exponent up
            exp += 1
            if exp == 0x100:
                raise _Overflow(sign)                # signed: see the note below
        else:
            r = (r << 1) & ((1 << (p + EXT)) - 1)    # 233-237: one bit left, a 0 in
        exp, m = _rouns(r, exp, p, sign)             # 248: $ROUNS; an overflow there is signed too
        # FMUL's overflows after $AEXPS follow real GW-BASIC 3.22, measured 2026-12-06: -1.5 x 2^126 x 1.5 gives
        # -max with "Overflow". The 1983 source forms the product in BX:CX, so at its normalising overflow
        # ($FMULS's FMS30) and at $ROUNS's (reached from FMS37) BH holds the product's top byte, which isn't 0, and
        # DOINF keeps the sign. oodos's translation keeps the product in T2:T1:T0 (math2.s 205-248) and leaves its
        # BH 0 from $AEXPS (math1.s 897), so it, and this model before, gave +max: a slip in the translation.
        return sign, exp, m

    return _result(run, a * b, p)


def fdiv(a, b, p):
    """$FDIVS and SDIV (math1.s 1080-1198): a / b."""
    a, b = Fraction(a), Fraction(b)
    if b == 0:                                       # 1080-1084: Division by zero, the dividend's sign; 0 / 0 is +
        return _max(p, 1 if a < 0 else 0), DZ
    if a == 0:                                       # 1085-1087
        return Fraction(0), 0

    def run():
        sa, ea, ma = _split(a, p)
        sb, eb, mb = _split(b, p)
        sign = sa ^ sb
        e = (ea - 128) - (eb - 128)                  # 1092-1104: the unbiased difference, signed 8 bits
        if e > 127:
            raise _Overflow(sign)
        if e < -128:
            return sign, 0, 0
        exp = e + 128
        # 1105-1148: a quotient of p + 8 bits, a bit at a time; 1149-1155: the remainder ORed in as a sticky bit.
        q, rem = divmod(ma << (p + EXT - 1), mb)
        if rem:
            q |= 1
        if q >> (p + EXT - 1):                       # 1156-1157, 1165-1166: normalised: the exponent up
            exp += 1
            if exp == 0x100:
                raise _Overflow(sign)
        else:
            q <<= 1                                  # 1158-1164: one bit left; an exponent of 0 is 0
            if exp == 0:
                return sign, 0, 0
        dl, m = q & 0xFF, q >> EXT                   # 1167-1181, SROUND: the whole byte, a half to even
        if dl > 0x80 or (dl == 0x80 and m & 1):
            m += 1
            if m == 1 << p:                          # 1174-1182: the carry runs through BH, leaving it 0
                m = 1 << (p - 1)
                exp += 1
                if exp == 0x100:
                    raise _Overflow(0)               # so +infinity
        return sign, exp, m

    return _result(run, a / b, p)



# --- Doubles: what STR$ and VAL work in (AP5) ------------------------------------------------------------------------
#
# STR$ brackets a single by a double's multiply or divide by a power of ten, and VAL builds its number as a double
# (ref.gwtext). These are GW-BASIC's double routines, cited to Microsoft's 1983 source as released, MATH1.ASM and
# MATH2.ASM (oodos's copy of the translation has left oodos main). A double is a 56-bit mantissa and the same 8-bit
# extension byte below it, "DFACL-1".

DP = 56                         # a double's mantissa bits
_M64 = (1 << 64) - 1


def _roundd(t, exp, sign):
    """$ROUND (MATH2.ASM 1739-1755): t is the mantissa (56 bits) over the extension byte. $80 added to the byte
    carries into the mantissa from $80 up; exactly $80 then clears the mantissa's low bit (a half to even, 1751-1755),
    and nothing masks the byte first, unlike $ROUNS. A carry out of the mantissa raises the exponent (1746-1750); past
    $FF overflows (RDD30). Returns (exponent, mantissa)."""
    ext, m = t & 0xFF, t >> EXT
    if ext >= 0x80:
        m += 1
        if m == 1 << DP:
            m = 1 << (DP - 1)
            exp += 1
            if exp == 0x100:
                raise _Overflow(sign)
        if ext == 0x80:
            m &= ~1
    return exp, m


def _normd(t, exp, sign):
    """$NORMD (MATH2.ASM 1064-1104): shift t (56 + 8 bits) left until its top bit is set: a whole byte while its top
    byte is 0, the exponent down 8 (0 when that leaves 0 or less, 1087-1088), else a bit at a time (1069-1081, 0 when
    the exponent reaches 0); 57 bits at most (DL). Then $ROUND."""
    left = 0o71
    while not t >> 63:
        if t >> 56 == 0:
            if exp <= 8 or left <= 8:
                return 0, 0
            exp -= 8
            left -= 8
            t = (t << 8) & _M64
            continue
        t = (t << 1) & _M64
        exp -= 1
        left -= 1
        if exp == 0 or left == 0:
            return 0, 0
    return _roundd(t, exp, sign)


def fmuld(a, b):
    """$FMULD (MATH2.ASM 321-406): a x b in doubles. The whole 112-bit product is formed (Knuth's algorithm M,
    346-380); every bit below the extension byte is sticky in its bit 5 (381-392); one bit left if the product isn't
    normalised (395-402), else the exponent up (404-406); then $ROUND. That is the product correctly rounded."""
    a, b = Fraction(a), Fraction(b)
    if a == 0 or b == 0:                             # 322-330
        return Fraction(0), 0

    def run():
        sa, ea, ma = _split(a, DP)
        sb, eb, mb = _split(b, DP)
        sign = sa ^ sb
        ax = ea + eb - 0x101                         # $AEXPS (MATH1.ASM 2931-2970)
        if ax >= 0x80:
            raise _Overflow(sign)
        exp = ax + 0x80
        if exp < 0:
            return sign, 0, 0
        p = ma * mb
        t = (p >> 48) | (0x20 if p & ((1 << 48) - 1) else 0)
        if p >> 111:
            exp += 1
            if exp == 0x100:
                raise _Overflow(sign)
        else:
            t = (t << 1) & _M64
        exp, m = _roundd(t, exp, sign)
        return sign, exp, m

    return _result(run, a * b, DP)


def faddd(a, b):
    """$FADDD (MATH1.ASM 3137-3263): a + b in doubles; b is the FAC, kept when the exponents are equal."""
    a, b = Fraction(a), Fraction(b)
    if a == 0:                                       # 3141-3143: the ARG is 0
        return b, 0
    if b == 0:                                       # 3144-3146
        return a, 0

    def run():
        sl, el, ml = _split(b, DP)                   # the FAC
        ss, es, ms = _split(a, DP)                   # the ARG
        if es > el:                                  # 3152-3167: the ARG's exponent larger: exchange
            sl, el, ml, ss, es, ms = ss, es, ms, sl, el, ml
        cl = el - es
        if cl >= 57:                                 # 3175-3176: too far apart: the larger, unrounded
            return sl, el, ml
        u = ms << EXT                                # $SHRA (MATH1.ASM 1583-1617) on the ARG and its byte
        while cl:
            if cl >= 8:                              # a byte right; only the old byte's bit 5 stays sticky
                old = u & 0xFF
                u >>= 8
                if old & 0x20:
                    u |= 0x20
                cl -= 8
                continue
            u >>= 1                                  # a bit right; a 1 shifted to bit 4 sets bit 5 again
            if u & 0x10:
                u |= 0x20
            cl -= 1
        f = ml << EXT
        if sl != ss:                                 # 3227-3261: subtract, four words with the bytes
            t = f - u
            sign = sl
            if t < 0:                                # a borrow out: negate, and the sign
                t, sign = -t, 1 - sign
            exp, m = _normd(t, el, sign)
            return sign, exp, m
        t = f + u                                    # 3197-3226: add
        exp = el
        if t >> 64:                                  # a carry out: the exponent up, one bit right
            exp += 1
            if exp == 0x100:
                raise _Overflow(sl)
            t >>= 1
        exp, m = _roundd(t, exp, sl)
        return sl, exp, m

    return _result(run, a + b, DP)


def ddiv(a, b):
    """DDIV (MATH1.ASM 3441-3652): a / b in doubles. Four 16-bit quotient digits of a halved dividend, the remainder
    sticky (3510-3523), normalised (3603-3616), and rounded on the whole extension byte, a half to even (3617-3633):
    the same steps as SDIV's at 56 bits, so fdiv's with p = 56."""
    return fdiv(a, b, DP)


def csd(v):
    """$CSD, CSNG (MATH2.ASM 197-206): a double to a single. The byte below the single's 24 bits, with $40 set, goes
    to $ROUNM: so the first bit lost decides, and a half goes away from zero. A carry past exponent $FF overflows."""
    v = Fraction(v)
    if v == 0:
        return v, 0

    def run():
        sign, exp, m = _split(v, DP)
        ah = ((m >> 24) & 0xFF) | 0x40
        m >>= 32
        if ah >= 0x80:                               # $ROUNM (1780-1795)
            m += 1
            if m == 1 << 24:
                m = 1 << 23
                exp += 1
                if exp == 0x100:
                    raise _Overflow(sign)
        return sign, exp, m

    return _result(run, v, 24)
