# Derived from Microsoft GW-BASIC (1983).
# Copyright (c) Microsoft Corporation. MIT licence, see THIRD-PARTY.md.

"""ref.gwtext: GW-BASIC's STR$ and VAL for a single, its own steps, quirks included (AP5).

FTOA and ATOF in MBF mode with SINGLE are GW-BASIC's STR$ and VAL, byte for byte (the plan's section 5; contract
(d)). This is written from the meaning of Microsoft's 1983 source as released, MATH1.ASM, MATH2.ASM and BISTRS.ASM,
each step citing its lines, in Python's integers and Fractions, on ref.gw's single and double routines. It shares no
code with any other model.

- **STR$** ($FOUT, MATH2.ASM 788-821, and $FOFMT, MATH1.ASM 1335-1448): the number is brought by powers of ten
  until its seven digits are its integer part ($FOTNV), each step a double's multiply or divide and then CSNG; it is
  rounded by adding .5 in single arithmetic, and its digits are taken by subtracting powers of ten ($FOTCV). Fixed
  or E format follows from the decimal exponent and the trailing zeros ($SIGD). So STR$ isn't correctly rounded:
  the single nearest 1/3 prints .3333334.
- **VAL** (BISTRS.ASM 800-828) is $FIN with doubles forced ($FINDB, MATH1.ASM 2060-2161): the digits are gathered
  in a double, the exponent applied by a double's multiply or divide by a power of ten from GW-BASIC's own table
  ($FINE and MDPTEN, MATH1.ASM 1165-1250), and the double made a single by CSNG ($CSD), as an assignment to a single
  makes it. Spaces are skipped anywhere (CHRGTR).

What a text may hold here: printable ASCII. VAL's `&H` and `&O` forms, and control characters, aren't modelled
(ModelError): what the card does with them is for the owner (docs/ref.md).
"""

import math
from fractions import Fraction

from ref import gw

SP = 24                         # a single's mantissa bits


class ModelError(Exception):
    """A text or value this model doesn't cover."""


def _mbf64(octal_bytes):
    """A double from its eight bytes as the source lists them (low mantissa byte first, the exponent last)."""
    b = [int(o, 8) for o in octal_bytes.split(",")]
    if b[7] == 0:
        return Fraction(0)
    m = ((b[6] | 0x80) << 48) | int.from_bytes(bytes(b[:6]), "little")
    v = Fraction(m) * Fraction(2) ** (b[7] - 128 - 56)
    return -v if b[6] & 0x80 else v


# $DP00-$DP38 (MATH1.ASM 572-611): the doubles' powers of ten, 10^0 to 10^38, as GW-BASIC holds them. From 10^25 up
# they aren't exactly the powers (the table's own rounding), and its bytes are what GW-BASIC multiplies by.
POW10 = [_mbf64(s) for s in (
    "000,000,000,000,000,000,000,201", "000,000,000,000,000,000,040,204", "000,000,000,000,000,000,110,207",
    "000,000,000,000,000,000,172,212", "000,000,000,000,000,100,034,216", "000,000,000,000,000,120,103,221",
    "000,000,000,000,000,044,164,224", "000,000,000,000,200,226,030,230", "000,000,000,000,040,274,076,233",
    "000,000,000,000,050,153,156,236", "000,000,000,000,371,002,025,242", "000,000,000,100,267,103,072,245",
    "000,000,000,020,245,324,150,250", "000,000,000,052,347,204,021,254", "000,000,200,364,040,346,065,257",
    "000,000,240,061,251,137,143,262", "000,000,004,277,311,033,016,266", "000,000,305,056,274,242,061,271",
    "000,100,166,072,153,013,136,274", "000,350,211,004,043,307,012,300", "000,142,254,305,353,170,055,303",
    "200,172,027,267,046,327,130,306", "220,254,156,062,170,206,007,312", "264,127,012,077,026,150,051,315",
    "241,355,314,316,033,302,123,320", "205,024,100,141,121,131,004,324", "246,031,220,271,245,157,045,327",
    "017,040,364,047,217,313,116,332", "012,224,370,170,071,077,001,336", "014,271,066,327,007,217,041,341",
    "117,147,004,315,311,362,111,344", "043,201,105,100,174,157,174,347", "266,160,053,250,255,305,035,353",
    "343,114,066,022,031,067,105,356", "034,340,303,126,337,204,166,361", "021,154,072,226,013,023,032,365",
    "026,007,311,173,316,227,100,370", "333,110,273,032,302,275,160,373", "211,015,265,120,231,166,026,377")]
TENTH = _mbf64("315,314,314,314,314,314,114,175")   # $DPM01 (571): .1, which $DIV10 takes as a single

# $FOTB (MATH1.ASM 526-559): by a single's exponent byte, the power of ten $FOTNV multiplies by next (0: done).
FOTB = ([38] * 25 + [37, 37, 37, 36, 36, 36, 35, 35, 35, 34, 34, 34, 34, 33, 33, 33, 32, 32, 32, 31, 31, 31, 31,
                     30, 30, 30, 29, 29, 29, 29, 28, 28, 28, 27, 27, 27, 26, 26, 26, 25, 25, 25, 25, 24, 24, 24, 23,
                     23, 23, 23, 22, 22, 22, 22, 21, 21, 21, 20, 20, 20, 19, 19, 19, 19, 18, 18, 18, 17, 17, 17, 16,
                     16, 16, 16, 15, 15, 15, 14, 14, 14, 13, 13, 13, 13, 12, 12, 12, 11, 11, 11, 10, 10, 10, 10, 9,
                     9, 9, 8, 8, 8, 7, 7, 7, 6, 6, 6, 6, 5, 5, 5, 4, 4, 4, 3, 3, 3, 3, 2, 2, 2, 1, 1, 1, 0, 0, 0, 0,
                     -1, -1, -1, -2, -2, -2, -3, -3, -3, -3, -4, -4, -4, -5, -5, -5, -6, -6, -6, -6, -7, -7, -7, -8,
                     -8, -8, -9, -9, -9, -9, -10, -10, -10, -11, -11, -11, -12, -12, -12, -12, -13, -13, -13, -14,
                     -14, -14, -15, -15, -15, -15, -16, -16, -16, -17, -17, -17, -18, -18, -18, -18, -19, -19, -19,
                     -20, -20, -20, -21, -21, -21, -21, -22, -22, -22, -23, -23, -23, -24, -24, -24, -25, -25, -25,
                     -25, -26, -26, -26, -27, -27, -27, -28, -28, -28, -28, -29, -29, -29, -30, -30, -30, -31, -31,
                     -31, -31, -32])
FOSTB = (1000000, 100000, 10000)        # MATH1.ASM 752-760, three bytes each
FOITB = (10000, 1000, 100, 10, 1)       # 762-771, a word each


def _exp_byte(v):
    return gw._split(v, SP)[1]


def _value(pair):
    return pair[0]


# --- STR$ -----------------------------------------------------------------------------------------------------------

def _mdpten_single(x, t):
    """MDPTEN (MATH1.ASM 1181-1250) on a single: made a double (FRCDBL), multiplied by 10^t or divided by 10^-t in
    doubles (MDP10), made a single again ($CSD)."""
    d = gw.fmuld(x, POW10[t]) if t > 0 else gw.ddiv(x, POW10[-t])
    return _value(gw.csd(d[0]))


def _mul10(x):
    """$MUL10 on a single (MATH1.ASM 1547-1565, $MLSP): the double 10 made a single, then $FMULS."""
    return _value(gw.fmul(x, _value(gw.csd(POW10[1])), SP))


def _div10(x):
    """$DIV10 on a single (1541-1545): $MLSP with .1: a multiply by the single nearest .1, not a divide."""
    return _value(gw.fmul(x, _value(gw.csd(TENTH)), SP))


def _addh(x):
    """$FADDH (1536-1540): .5 added in single arithmetic ($FADDS)."""
    return _value(gw.fadd(x, Fraction(1, 2), SP))


def _fotnv(x):
    """$FOTNV (MATH2.ASM 716-771) for a single: bring x until $FOTB says done, then once more by 10 if it is below
    10^6 ($DP06's single half, 735-744). Returns (x, the decimal exponent of its integer part)."""
    e10 = 0
    while True:
        t = FOTB[_exp_byte(x)]
        if t == 0:
            break
        e10 -= t
        x = _mdpten_single(x, t)
    if x < 1000000:
        x = _mul10(x)
        e10 -= 1
    return x, e10


def _sigd(x, cl):
    """$SIGD (MATH2.ASM 1827-1882) for a single: CL counts the integer's trailing zero digits, each found by INT(Z/10),
    times 10, compared with Z; Z is INT(x + .5) unless x's exponent byte is $98 or more (1846)."""
    z = x if (_exp_byte(x) - 0x98) & 0x80 == 0 else Fraction(math.floor(_addh(x)))
    while True:
        z1 = z
        z = Fraction(math.floor(_div10(z)))
        if _mul10(z) != z1:
            return cl
        cl = (cl + 1) & 0xFF


def _s8(n):
    n &= 0xFF
    return n - 0x100 if n & 0x80 else n


class _Buffer:
    """$FBUFF and BX: the bytes written, and where the next goes."""

    def __init__(self):
        self.b = bytearray(40)
        self.bx = 0

    def put(self, ch):
        self.b[self.bx] = ord(ch)


def _foted(buf, ch, cl):
    """$FOTED (MATH2.ASM 522-536): the decimal point when CH counts down to 0; a comma when CL does (never here)."""
    ch = (ch - 1) & 0xFF
    if ch == 0:
        buf.put(".")
        buf.bx += 1
        return 0, 0
    cl = (cl - 1) & 0xFF
    if cl == 0:
        buf.put(",")
        buf.bx += 1
        cl = 3
    return ch, cl


def _fotan(buf, ch, cl):
    """$FOTAN (MATH2.ASM 510-521): leading zeros after a decimal point when CH counts below 0. Returns (CH, CL,
    whether the point is written: ZF)."""
    ch = (ch - 1) & 0xFF
    if ch & 0x80:
        buf.put(".")
        while True:
            buf.bx += 1
            buf.put("0")
            ch = (ch + 1) & 0xFF
            if ch == 0:
                break
        buf.bx += 1
        return 0, 0, True
    if ch == 0:
        buf.put(".")
        buf.bx += 1
        return 0, 0, True
    cl = (cl - 1) & 0xFF
    if cl == 0:
        buf.put(",")
        buf.bx += 1
        cl = 3
    return ch, cl, False


def _fotcv(buf, x, ch, cl):
    """$FOTCV for a single (MATH2.ASM 611-672, then $FCI4, MATH1.ASM 76-95): .5 added unless x is an integer
    already, the integer taken ($QINT), and seven digits by subtracting powers of ten, each digit what the
    subtractions count (so a digit past 9 would be ':'), with $FOTED before each and after the last."""
    if Fraction(math.floor(x)) != x:
        x = _addh(x)
    n = math.floor(x)                                # $QINT: positive, truncated
    for p in FOSTB + FOITB[1:]:
        ch, cl = _foted(buf, ch, cl)
        d = 0
        while n >= p:
            n -= p
            d += 1
        buf.put(chr(ord("0") + d))
        buf.bx += 1
    ch, cl = _foted(buf, ch, cl)
    buf.put("\0")


def str_single(v):
    """STR$ of a single: GW-BASIC's text, a space or '-' first."""
    v = Fraction(v)
    gw._split(v, SP) if v else None                  # a ModelError's worth of checking: v must be a single
    buf = _Buffer()
    buf.put("-" if v < 0 else " ")                   # S (MATH2.ASM 788-803)
    buf.bx = 1
    buf.put("0")
    if v == 0:                                       # $FOUT (806-812): " 0"
        return " 0"
    x = abs(v)
    # $FOFMT (MATH1.ASM 1335-1448)
    ch = cl = 8
    x, e10 = _fotnv(x)
    al = e10
    if al > 0:                                       # FFM15, FFM20: E format
        al, ch = al + ch, 3
    elif al + 7 >= 0:                                # FFM16, FFM18: fixed
        al = al + ch
        ch += 1
        if ch < al:
            ch = 3
        else:
            ch, al = al + 1, 2
    else:                                            # FFM17: as many digits as the trailing zeros allow
        cl = _sigd(x, cl)
        if _s8(al + cl) <= 0:
            al, ch = al + ch, 3
        else:
            ch, al = ch + al + 1, 2
    al = _s8(al - 2)                                 # FFM30: 0 is "no exponent"
    cl = 0
    ch, cl, point = _fotan(buf, ch & 0xFF, cl)
    buf.put("0")
    if point:
        buf.bx += 1
    _fotcv(buf, x, ch, cl)
    while True:                                      # FFM50: trailing zeros go, and a point left last
        buf.bx -= 1
        if buf.b[buf.bx] != ord("0"):
            break
    if buf.b[buf.bx] != ord("."):
        buf.bx += 1
    if al:                                           # $PUEXP (1404-1438)
        buf.put("E")
        buf.bx += 1
        buf.put("-" if al < 0 else "+")
        buf.bx += 1
        e = abs(al)
        buf.put(chr(ord("0") + e // 10))
        buf.bx += 1
        buf.put(chr(ord("0") + e % 10))
        buf.bx += 1
    buf.put("\0")
    return buf.b[:buf.bx].decode("ascii")


# --- VAL ------------------------------------------------------------------------------------------------------------

class _Text:
    """The text and CHRGTR (GWMAIN.ASM 1716-1830): the next character, spaces, tabs and line feeds skipped."""

    def __init__(self, text):
        self.s = text
        self.i = -1

    def at(self):
        return self.s[self.i] if 0 <= self.i < len(self.s) else "\0"

    def chrgt(self):
        while True:
            self.i += 1
            c = self.at()
            if c not in " \t\n":
                return c


def _fine(acc, dx, neg, di, flags):
    """$FINE (MATH1.ASM 1165-1180) and MDPTEN (1181-1250) on a double: the exponent, less the digits after the
    point, applied by multiplying or dividing by GW-BASIC's powers of ten; 10^39 and up overflows, and below
    10^-76 is 0. Returns (value, flags)."""
    if neg:
        dx = -dx
    dx -= di
    if not -0x8000 <= dx <= 0x7FFF:                  # JO: 0
        return Fraction(0), flags | (gw.UNF if acc else 0)
    if dx == 0:
        return acc, flags
    if dx > 0:
        if acc == 0:
            return Fraction(0), flags
        if dx >= 39:                                 # $OVFLS: the double infinity, with "Overflow"
            return gw._max(gw.DP, 0), flags | gw.OVF
        r, f = gw.fmuld(acc, POW10[dx])
        return r, flags | f
    if dx >= -38:
        r, f = gw.ddiv(acc, POW10[-dx])
        return r, flags | f
    dx += 38
    if dx < -38:
        return Fraction(0), flags | (gw.UNF if acc else 0)
    r, f = gw.ddiv(acc, POW10[-dx])
    r, f2 = gw.ddiv(r, POW10[38])
    return r, flags | f | f2


def _fine_single(acc, di, flags):
    """MDPTEN on a single (after '!'): the double steps, then CSNG."""
    if di == 0:
        return acc, flags
    r, f = _fine(acc, 0, False, di, flags)
    s, f2 = gw.csd(r)
    return s, f | f2


def val(text):
    """VAL's number (a double, or a single after '!'), as $FINDB builds it. Returns (value, flags)."""
    for c in text:
        if not " " <= c <= "~":
            raise ModelError(f"VAL of a control character ({ord(c):#04x}) isn't modelled")
    t = _Text(text)
    c = t.chrgt()                                    # VAL: DEC BX, CHRGTR (BISTRS.ASM 816-817)
    if c == "&":
        raise ModelError("VAL's &H and &O forms aren't modelled")
    neg = c == "-"                                   # FN40-FN50: a sign
    if c not in "-+":
        t.i -= 1
    acc, flags = Fraction(0), 0
    di, point = 0, False
    while True:
        c = t.chrgt()
        if "0" <= c <= "9":                          # $FIDIG (MATH2.ASM 21-84): acc x 10 + the digit, in doubles
            if point:
                di += 1
            m, f = gw.fmuld(acc, 10)
            acc, f2 = gw.faddd(m, int(c))
            flags |= f | f2
            continue
        if c == "." and not point:                   # FN100
            point = True
            continue
        break
    dx, eneg = 0, False
    if c in "EeDd":
        if c in "Ee":                                # $CHKEL (2984-2998): "EL" or "EQ" is ELSE or EQV, not an exponent
            save = t.i
            nxt = t.chrgt()
            t.i = save
            if nxt in "LlQq":
                c = ""
        if c:                                        # $FINEX (MATH2.ASM 100-137)
            e = t.chrgt()
            if e in "-+":
                eneg = e == "-"
                e = t.chrgt()
            while "0" <= e <= "9":
                dx = 32767 if dx >= 3276 else dx * 10 + int(e)
                e = t.chrgt()
    elif c == "!":                                   # FN600, $FINS: made a single, then the point applied
        s, f = gw.csd(acc)
        acc, flags = _fine_single(s, di, flags | f)
        return (-acc if neg else acc), flags
    acc, flags = _fine(acc, dx, eneg, di, flags)     # FN96 ('%', '#' and the rest end the same way)
    return (-acc if neg else acc), flags


def scan(text):
    """VAL's syntax alone, for ATOF outside MBF mode with SINGLE: the same characters read the same way as val()
    reads them (CHRGTR's skipping, one sign, digits and one point, E or D with $CHKEL's ELSE and EQV, the exponent
    saturating at 32767; '!', '%', '#' and the rest end the number), without GW-BASIC's double arithmetic. Returns
    (negative, the digits as an integer, the power of ten they are scaled by)."""
    for c in text:
        if not " " <= c <= "~":
            raise ModelError(f"VAL of a control character ({ord(c):#04x}) isn't modelled")
    t = _Text(text)
    c = t.chrgt()
    if c == "&":
        raise ModelError("VAL's &H and &O forms aren't modelled")
    neg = c == "-"
    if c not in "-+":
        t.i -= 1
    digits, di, point = 0, 0, False
    while True:
        c = t.chrgt()
        if "0" <= c <= "9":
            if point:
                di += 1
            digits = digits * 10 + int(c)
            continue
        if c == "." and not point:
            point = True
            continue
        break
    dx, eneg = 0, False
    if c in "EeDd":
        if c in "Ee":
            save = t.i
            nxt = t.chrgt()
            t.i = save
            if nxt in "LlQq":
                c = ""
        if c:
            e = t.chrgt()
            if e in "-+":
                eneg = e == "-"
                e = t.chrgt()
            while "0" <= e <= "9":
                dx = 32767 if dx >= 3276 else dx * 10 + int(e)
                e = t.chrgt()
    return neg, digits, (-dx if eneg else dx) - di


def val_single(text):
    """ATOF in MBF mode with SINGLE: VAL's number made a single ($FS, $CSD). Returns (value, flags)."""
    v, flags = val(text)
    s, f = gw.csd(v)
    return s, flags | f
