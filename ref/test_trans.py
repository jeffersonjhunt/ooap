"""ref.exact's transcendentals: the true values the card's error is measured from (AP5).

    python3 -m unittest discover -s ref -t .

They take mpmath (tools/requirements.txt); without it these tests skip, and tools/check.sh, which runs in the tools'
virtualenv, fails instead. Each value is checked against Python's own double-precision math, which shares nothing
with mpmath: a double is 21 bits finer than the register's 32, so it says how the true value rounds except within
2^-48 of a halfway point, where the check stands aside.
"""

import importlib.util
import math
import random
import unittest
from fractions import Fraction as F

from ref import exact as x

HAVE_MPMATH = importlib.util.find_spec("mpmath") is not None
NE, NE_S, MBF_S = x.ROUND, x.ROUND | x.SINGLE, x.SINGLE
PI_32 = x.round_bits(F(math.pi), 32, "even")


def rounded_from_double(value, bits):
    """value (a double) rounded to bits, or None when it lies too near a halfway point for a double to say."""
    v = F(value)
    if v == 0:
        return v
    scale = F(2) ** (x.floor_log2(abs(v)) - bits)        # half an ulp
    frac = (abs(v) / scale) % 2
    if abs(frac - 1) < F(1, 2 ** 20):
        return None
    return x.round_bits(v, bits, "even")


@unittest.skipUnless(HAVE_MPMATH, "mpmath isn't installed (tools/requirements.txt)")
class TrueValues(unittest.TestCase):
    def test_the_exact_ones(self):
        for op, b, want in ((x.FSIN, 0, 0), (x.FCOS, 0, 1), (x.FTAN, 0, 0), (x.FATAN, 0, 0), (x.FEXP, 0, 1),
                            (x.FLN, 1, 0)):
            for mode in x.MODES:
                self.assertEqual(x.transcendental(op, F(b), mode), (F(want), 0), x.OP_NAMES[op])

    def test_against_doubles(self):
        fns = {x.FSIN: math.sin, x.FCOS: math.cos, x.FTAN: math.tan, x.FATAN: math.atan, x.FEXP: math.exp,
               x.FLN: math.log}
        rng = random.Random(0xA5)
        for op, fn in fns.items():
            for mode, bits in ((NE, 32), (NE_S, 24)):
                for _ in range(60):
                    if op == x.FEXP:
                        b = F(rng.randint(-80 * 2 ** 16, 80 * 2 ** 16), 2 ** 16)
                    else:
                        b = F(rng.getrandbits(bits) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(-20, 20)
                        if op != x.FLN and rng.getrandbits(1):
                            b = -b
                    want = rounded_from_double(fn(float(b)), bits)
                    if want is not None:
                        self.assertEqual(x.transcendental(op, b, mode), (want, 0), f"{x.OP_NAMES[op]}({b})")

    def test_atan2_and_the_magnitude(self):
        self.assertEqual(x.transcendental(x.FATAN2, F(4), NE, F(3)), (x.round_bits(F(math.atan2(3, 4)), 32, "even"),
                                                                      F(5), 0))
        self.assertEqual(x.transcendental(x.FATAN2, F(-1), NE, F(0)), (PI_32, F(1), 0))   # MBF has no -0
        self.assertEqual(x.transcendental(x.FATAN2, F(1), NE, F(0)), (F(0), F(1), 0))
        self.assertEqual(x.transcendental(x.FATAN2, F(0), NE, F(0)), (F(0), F(0), x.OPERR))
        m = x.max_value(32)
        self.assertEqual(x.transcendental(x.FATAN2, m, NE, m)[1:], (m, x.OVF))           # sqrt(2) max saturates

    def test_the_domains_and_the_range(self):
        for mode in x.MODES:
            bits = x.prec(mode)
            self.assertEqual(x.transcendental(x.FLN, F(0), mode), (F(0), x.OPERR))
            self.assertEqual(x.transcendental(x.FLN, F(-1), mode), (F(0), x.OPERR))
            self.assertEqual(x.transcendental(x.FEXP, F(89), mode), (x.max_value(bits), x.OVF))
            self.assertEqual(x.transcendental(x.FEXP, F(-89), mode), (F(0), x.UNF))
            self.assertEqual(x.transcendental(x.FEXP, F(88), mode)[1], 0)
            self.assertEqual(x.transcendental(x.FEXP, F(-88), mode)[1], 0)

    def test_a_large_argument_is_reduced_exactly(self):
        # sin(2^100): reduced by pi to well over a hundred bits; the C library's sin reduces it exactly too.
        self.assertEqual(x.transcendental(x.FSIN, F(2 ** 100), NE_S),
                         (rounded_from_double(math.sin(2.0 ** 100), 24), 0))

    def test_a_command_stores_both_of_fatan2s_results(self):
        a, b = x.encode(x.MBF40, 3)[:5], x.encode(x.MBF40, 4)[:5]
        out, out2, err, _ = x.run(x.FATAN2, NE, x.MBF40, a, b, x.MBF40)
        self.assertEqual((x.decode(x.MBF40, out2), err), (5, 0))
        self.assertEqual(x.decode(x.MBF40, out), x.round_bits(F(math.atan2(3, 4)), 32, "even"))


class TextOutsideGwBasic(unittest.TestCase):
    def test_ftoa_and_atof_wait_on_the_owner_outside_mbf_single(self):
        for mode in (0, NE, NE_S):
            with self.assertRaises(x.ModelError):
                x.run(x.FTOA, mode, x.MBF32, x.encode(x.MBF32, 1)[:4], b"", x.MBF32)
            with self.assertRaises(x.ModelError):
                x.run(x.ATOF, mode, x.MBF32, b"", b"", x.MBF32, b"1")

    def test_mbf_single_is_str_and_val(self):
        _, _, err, text = x.run(x.FTOA, MBF_S, x.MBF32, x.encode(x.MBF32, F(-5, 2))[:4], b"", x.MBF32)
        self.assertEqual((text.rstrip(b"\0"), err), (b"-2.5", 0))
        out, _, err, _ = x.run(x.ATOF, MBF_S, x.MBF32, b"", b"", x.MBF32, b" 1.5E+3")
        self.assertEqual((out[:4].hex(), err), ("00803b8b", 0))


if __name__ == "__main__":
    unittest.main()
