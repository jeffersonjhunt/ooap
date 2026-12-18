"""ref.card: the card's own transcendentals, in integers, bit for bit what every build must give (AP5).

The HLE, the microcode and the RTL match these results bit for bit; `ref.exact` measures their error (the plan,
section 5). Every constant is read from the constant ROM's image (`tools/crom.py`). The algorithms are the owner's
decisions of 2026-12-18 (docs/ref.md, "ref.card"):

- **FSIN, FCOS, FTAN:** x reduced by the ROM's pi/2 (96 fraction bits) to r, |r| <= pi/4, exactly; then 34 steps of
  circular CORDIC in rotation on a 64-bit word with 61 fraction bits, and one last multiply by the angle left.
  Below 2^-16, sin r is r. FTAN divides sine by cosine (or minus cosine by sine, an odd quadrant).
- **FATAN, FATAN2:** the point turned to x > 0 (by pi, x < 0), then 34 steps of circular CORDIC in vectoring, and
  the angle left added as y/x. Where one coordinate is below 2^-16 of the other the angle is y/x, or pi/2 less x/y.
  FATAN(b) is FATAN2(b, 1). FATAN2's magnitude is the correctly rounded square root, as FSQRT gives.
- **FEXP:** x = n ln 2 + r, |r| <= ln 2 / 2, exactly, by the ROM's ln 2; then hyperbolic CORDIC in rotation (shifts
  1-34, 4 and 13 twice), e^r = (cosh + sinh)(1 + the angle left), times 2^n.
- **FLN:** x = m 2^e, m in [sqrt(2)/2, sqrt(2)]; ln m = 2 atanh((m - 1) / (m + 1)) by hyperbolic CORDIC in
  vectoring; below |m - 1| < 2^-16, ln m is 2(m - 1)/(m + 1). Then e ln 2 added.

A divide in them is the quotient correctly rounded, as FDIV's in nearest-even mode. Each result is rounded once, a
half to even, at the register's width, and held to the range. The domains are ref.exact's: FEXP of 89 or more
saturates with OVF, of -89 or less flushes with UNF; FLN of 0 or less is 0 with OPERR; FATAN2(0, 0) is 0 with OPERR.
"""

import functools
from fractions import Fraction

from ref import exact as x
from tools import crom

F = crom.F
ONE = 1 << F
SMALL = Fraction(1, 2 ** 16)
PI_SCALE = 1 << crom.PI_BITS


@functools.lru_cache(maxsize=None)
def _rom():
    r = {name: crom.read(name) for name in ("ATAN", "KINV", "ATANH", "KHINV", "PIO2", "LN2")}
    r["PIO2_F"] = _shift_round(r["PIO2"][0], crom.PI_BITS - F)      # pi/2 at 2^-61
    r["H"] = {i: r["ATANH"][i - 1] for i in range(1, crom.HYP_STEPS + 1)}
    return r


def _shift_round(v, n):
    """v / 2^n to the nearest integer, a half up: the datapath's rounding shift."""
    return (v + (1 << (n - 1))) >> n


def _fixed(v):
    """A Fraction at 2^-61, to the nearest, a half up."""
    return (v * ONE + Fraction(1, 2)).__floor__()


def _rotate(z):
    """Circular CORDIC in rotation from (1/K, 0) by angle z: (cos z, sin z) at 2^-61."""
    rom = _rom()
    a, cx, cy = rom["ATAN"], rom["KINV"][0], 0
    for i in range(crom.CIRC_STEPS):
        if z >= 0:
            cx, cy, z = cx - (cy >> i), cy + (cx >> i), z - a[i]
        else:
            cx, cy, z = cx + (cy >> i), cy - (cx >> i), z + a[i]
    return cx - ((cy * z) >> F), cy + ((cx * z) >> F)


def _vector(px, py):
    """Circular CORDIC in vectoring from (px, py), px > 0: atan(py/px) at 2^-61."""
    a, z = _rom()["ATAN"], 0
    for i in range(crom.CIRC_STEPS):
        if py >= 0:
            px, py, z = px + (py >> i), py - (px >> i), z + a[i]
        else:
            px, py, z = px - (py >> i), py + (px >> i), z - a[i]
    return z + (py << F) // px


def reduce(b):
    """b = k pi/2 + r with the ROM's pi/2, exactly: (k mod 4, r)."""
    c = _rom()["PIO2"][0]
    k = (b * PI_SCALE / c + Fraction(1, 2)).__floor__()
    return k % 4, b - k * Fraction(c, PI_SCALE)


def _sincos(b):
    """(quadrant, sin r, cos r) as Fractions."""
    q, r = reduce(b)
    c, s = _rotate(_fixed(r))
    return q, (r if abs(r) < SMALL else Fraction(s, ONE)), Fraction(c, ONE)


def angle(y, xv):
    """atan2(y, x), (x, y) not (0, 0), as a Fraction."""
    rom = _rom()
    base = 0
    if xv < 0:
        xv, y = -xv, -y
        base = 1 if y <= 0 else -1                      # the original y >= 0: +pi
    pio2, pi = rom["PIO2_F"], 2 * rom["PIO2_F"]
    if xv == 0:
        return Fraction(pio2 if y > 0 else -pio2, ONE)
    if abs(y) < xv * SMALL:
        if base == 0:
            return y / xv
        return Fraction(base * pi + _fixed(y / xv), ONE)
    if xv < abs(y) * SMALL:
        return Fraction(base * pi + (pio2 if y > 0 else -pio2) - _fixed(xv / y), ONE)
    e = x.floor_log2(max(xv, abs(y))) + 1
    px, py = xv * Fraction(2) ** (F - e), y * Fraction(2) ** (F - e)
    if px.denominator != 1 or py.denominator != 1:
        raise x.ModelError("a coordinate past the fixed point's reach")
    return Fraction(base * pi + _vector(int(px), int(py)), ONE)


def exp(b):
    """e^b as a Fraction, |b| < 89."""
    rom = _rom()
    ln2 = rom["LN2"][0]
    n = (b * PI_SCALE / ln2 + Fraction(1, 2)).__floor__()
    z = _fixed(b - n * Fraction(ln2, PI_SCALE))
    h, cx, cy = rom["H"], rom["KHINV"][0], 0
    for i in crom.hyp_sequence():
        if z >= 0:
            cx, cy, z = cx + (cy >> i), cy + (cx >> i), z - h[i]
        else:
            cx, cy, z = cx - (cy >> i), cy - (cx >> i), z + h[i]
    s = cx + cy
    return Fraction(s + ((s * z) >> F), ONE) * Fraction(2) ** n


def ln(b):
    """ln b as a Fraction, b > 0."""
    rom = _rom()
    e = x.floor_log2(b)
    m = b / Fraction(2) ** e
    if m * m > 2:
        m, e = m / 2, e + 1
    if abs(m - 1) < SMALL:
        t = 2 * (m - 1) / (m + 1)
        if e == 0:
            return t
        lnm = _fixed(t)
    else:
        px, py = (m + 1) * ONE, (m - 1) * ONE
        if px.denominator != 1 or py.denominator != 1:
            raise x.ModelError("a mantissa past the fixed point's reach")
        px, py, z, h = int(px), int(py), 0, rom["H"]
        for i in crom.hyp_sequence():
            if py >= 0:
                px, py, z = px - (py >> i), py - (px >> i), z + h[i]
            else:
                px, py, z = px + (py >> i), py + (px >> i), z - h[i]
        lnm = 2 * (z + (py << F) // px)
    return Fraction(_shift_round(e * rom["LN2"][0], crom.PI_BITS - F) + lnm, ONE)


def transcendental(op, b, mode, a=Fraction(0)):
    """As ref.exact.transcendental, by the card's algorithms: (value, flags), or for FATAN2 (angle, magnitude,
    flags)."""
    bits = x.prec(mode)
    if op == x.FATAN2:
        if a == 0 and b == 0:
            return Fraction(0), Fraction(0), x.OPERR
        ang, fa = x.fit(angle(a, b), bits, x.ARITHMETIC_RULE)
        mag, fm = x.arithmetic(x.exact_sqrt_bracket(a * a + b * b, bits), mode)
        return ang, mag, fa | fm
    if op == x.FLN:
        if b <= 0:
            return Fraction(0), x.OPERR
        return x.fit(ln(b), bits, x.ARITHMETIC_RULE)
    if op == x.FEXP:
        if b >= x.EXP_OVER:
            return x.max_value(bits), x.OVF
        if b <= x.EXP_UNDER:
            return Fraction(0), x.UNF
        return x.fit(exp(b), bits, x.ARITHMETIC_RULE)
    if op == x.FATAN:
        return x.fit(angle(b, Fraction(1)), bits, x.ARITHMETIC_RULE)
    q, s, c = _sincos(b)
    if op == x.FSIN:
        v = (s, c, -s, -c)[q]
    elif op == x.FCOS:
        v = (c, -s, -c, s)[q]
    elif op == x.FTAN:
        num, den = (s, c) if q % 2 == 0 else (-c, s)
        if den == 0:
            return (x.max_value(bits) if num >= 0 else -x.max_value(bits)), x.OVF
        v = num / den
    else:
        raise x.ModelError(f"ref.card has no operation {op:#04x}")
    return x.fit(v, bits, x.ARITHMETIC_RULE)


def run(op, mode, fmt, a, b, result_fmt, text=b""):
    """ref.exact.run with the card's transcendentals."""
    return x.run(op, mode, fmt, a, b, result_fmt, text, model=transcendental)
