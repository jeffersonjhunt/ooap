"""ref.gwtext's tests: GW-BASIC's STR$ and VAL for a single, by cases worked from the routines, and their round trip.

    python3 -m unittest discover -s ref -t .

The standard library only.
"""

import random
import unittest
from fractions import Fraction as F

from ref import exact as x
from ref import gw, gwtext as g


def single(v):
    return x.round_bits(F(v), 24, "even")


def mbf32(v):
    return x.encode(x.MBF32, v)[:4].hex()


class StrS(unittest.TestCase):
    """$FOUT's text: the sign or space, fixed or E format, seven digits rounded by .5 in single arithmetic."""

    def test_the_layouts(self):
        cases = {F(0): " 0", F(1): " 1", F(-5, 2): "-2.5", F(1, 2): " .5", F(1, 100): " .01", F(15, 1000): " .015",
                 F(1234567): " 1234567", F(9999999): " 9999999", F(12345678): " 1.234568E+07",
                 F(10 ** 10): " 1E+10", F(1, 10 ** 8): " 1E-08", F(15, 10 ** 9): " 1.5E-08",
                 x.max_value(24): " 1.701412E+38", x.TINY: " 2.938736E-39", -x.TINY: "-2.938736E-39"}
        for v, want in cases.items():
            self.assertEqual(g.str_single(single(v)), want, v)

    def test_not_correctly_rounded(self):
        # The single nearest 1/3 is .33333334327: $FOUT's .5, added in single arithmetic, carries it to ...34.
        self.assertEqual(g.str_single(single(F(1, 3))), " .3333334")

    def test_fixed_while_the_digits_fit(self):
        # Below 10^-7 a number stays fixed while its trailing zeros make room ($SIGD): 1E-07 does, 1.5E-07 and
        # 1E-08 don't.
        self.assertEqual(g.str_single(single(F(1, 10 ** 7))), " .0000001")
        self.assertEqual(g.str_single(single(F(15, 10 ** 8))), " 1.5E-07")
        self.assertEqual(g.str_single(single(F(1, 10 ** 6))), " .000001")

    def test_the_bracketing_rounds_to_a_single_first(self):
        # 67694.7 is 67694.703125 as a single; times 100 in doubles, then made a single ($FOTNV's CSNG), it is
        # 6769470.5, and the .5 added makes the seventh digit 1.
        self.assertEqual(g.str_single(single(F(6769470, 100))), " 67694.71")


class Val(unittest.TestCase):
    """$FINDB's number made a single by CSNG."""

    def val(self, text):
        v, flags = g.val_single(text)
        return mbf32(v), flags

    def test_digits_signs_and_spaces(self):
        self.assertEqual(self.val("1"), ("00000081", 0))
        self.assertEqual(self.val("  -3"), ("0000c082", 0))
        self.assertEqual(self.val("1 2 3"), ("00007687", 0))        # CHRGTR skips spaces anywhere
        self.assertEqual(self.val(".5"), ("00000080", 0))
        self.assertEqual(self.val("--1"), ("00000000", 0))          # a second sign ends the number
        self.assertEqual(self.val(""), ("00000000", 0))

    def test_exponents_and_the_special_characters(self):
        self.assertEqual(self.val("1.5E+3"), ("00803b8b", 0))
        self.assertEqual(self.val("1D2"), self.val("100"))
        self.assertEqual(self.val("1ELSE"), self.val("1"))          # $CHKEL: "EL" is ELSE, not an exponent
        self.assertEqual(self.val("1E"), self.val("1"))
        self.assertEqual(self.val("12abc"), self.val("12"))
        self.assertEqual(self.val("1.2.3"), self.val("1.2"))
        self.assertEqual(self.val("2.5#"), self.val("2.5"))
        self.assertEqual(self.val("1.5!"), self.val("1.5"))

    def test_csng_rounds_a_half_away(self):
        # 2^24 + 1 is a half between two singles: CSNG's $40 makes the first lost bit decide, so it goes up.
        self.assertEqual(g.val_single("16777217")[0], 16777218)
        self.assertEqual(g.val_single("-16777217")[0], -16777218)

    def test_overflow_and_underflow(self):
        m = x.max_value(24)
        self.assertEqual(g.val_single("1.8E38"), (m, gw.OVF))
        self.assertEqual(g.val_single("-1E39"), (-m, gw.OVF))
        self.assertEqual(g.val_single("1E400"), (m, gw.OVF))         # the exponent saturates at 32767
        self.assertEqual(g.val_single("1E-39"), (0, gw.UNF))         # GW-BASIC's silent 0; the card sets UNF
        self.assertEqual(g.val_single("1E-400"), (0, gw.UNF))

    def test_what_isnt_modelled_says_so(self):
        for text in ("&H10", "&O17", "1\x01"):
            with self.assertRaises(g.ModelError, msg=repr(text)):
                g.val_single(text)


class RoundTrip(unittest.TestCase):
    """VAL of STR$ comes back within two units of the seventh digit. Not to the same single: seven digits are
    fewer than a single's, and STR$ isn't correctly rounded, so GW-BASIC's own round trip misses by up to nine ulps."""

    def test_seeded_singles(self):
        rng = random.Random(0xA5)
        for _ in range(400):
            v = F(rng.getrandbits(23) | 1 << 23, 2 ** 24) * F(2) ** rng.randint(-127, 126)
            v = -v if rng.getrandbits(1) else v
            text = g.str_single(v)
            back, flags = g.val_single(text)
            k = len(str(int(abs(v)))) - 1 if abs(v) >= 1 else -len(str(int(1 / abs(v))))
            unit = F(10) ** (k - 6)
            self.assertLessEqual(abs(back - v), 2 * unit, f"{mbf32(v)} {text}")
            if flags:                                 # the largest singles print past the largest
                self.assertEqual((abs(back), flags), (x.max_value(24), gw.OVF), text)

    def test_the_largest_single_reads_back_as_an_overflow(self):
        m = x.max_value(24)
        self.assertEqual(g.str_single(m), " 1.701412E+38")
        self.assertEqual(g.val_single(" 1.701412E+38"), (m, gw.OVF))


class Doubles(unittest.TestCase):
    """The double routines VAL and STR$ use: correctly rounded multiply and divide, and CSNG."""

    def test_multiply_and_divide_round_to_56_bits(self):
        third = F(1, 3)
        q, flags = gw.ddiv(1, 3)
        self.assertEqual((q, flags), (x.round_bits(third, 56, "even"), 0))
        p, _ = gw.fmuld(q, 3)
        self.assertEqual(p, x.round_bits(q * 3, 56, "even"))

    def test_csng_of_a_tenth(self):
        self.assertEqual(mbf32(gw.csd(g.TENTH)[0]), "cdcc4c7d")

    def test_the_power_table_is_gwbasics(self):
        self.assertEqual(g.POW10[:25], [F(10) ** k for k in range(25)])
        self.assertNotEqual(g.POW10[28], F(10) ** 28)             # the table's own rounding, kept


if __name__ == "__main__":
    unittest.main()
