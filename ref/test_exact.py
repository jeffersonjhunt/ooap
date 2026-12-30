"""ref.exact's tests: hand-worked cases, every mode at a halfway case, the range's edges, the flags.

    python3 -m unittest discover -s ref -t .

The square root is checked against mpmath (tools/requirements.txt); without mpmath that one test skips, and
tools/check.sh, which runs in the tools' virtualenv, fails instead.
"""

import pathlib
import random
import tomllib
import unittest
from fractions import Fraction as F

from ref import exact as x

ROOT = pathlib.Path(__file__).resolve().parent.parent

MBF, MBF_S, NE, NE_S = 0x00, x.SINGLE, x.ROUND, x.ROUND | x.SINGLE
H = bytes.fromhex


def mbf32(v):
    return x.encode(x.MBF32, v)[:4]


def run(op, mode, fmt, a, b, rfmt=None):
    out, err = x.execute(op, mode, fmt, a, b, fmt if rfmt is None else rfmt)
    return out[:x.FORMAT_BYTES[fmt if rfmt is None else rfmt]], err


class HandWorked(unittest.TestCase):
    """Values worked by hand from the formats' layouts (contracts/host.md, "Formats")."""

    def test_the_plans_first_result(self):
        # The plan's section 10: 2.5 x 1.5 = 3.75, 00 00 70 82 in MBF32, in every mode.
        for mode in x.MODES:
            self.assertEqual(run(x.FMUL, mode, x.MBF32, H("00002082"), H("00004081")), (H("00007082"), 0))

    def test_add_and_divide(self):
        self.assertEqual(run(x.FADD, MBF_S, x.MBF32, H("00002082"), H("00004081")), (H("00000083"), 0))  # 4
        # 2.5 / 1.5 = 5/3 = 0.110101...b x 2^1: the 25th bit is 0, so it truncates to D5 55 55.
        self.assertEqual(run(x.FDIV, MBF_S, x.MBF32, H("00002082"), H("00004081")), (H("55555581"), 0))
        self.assertEqual(run(x.FSUB, MBF_S, x.MBF32, H("00004081"), H("00002082")), (H("00008081"), 0))  # -1

    def test_layouts_of_one(self):
        one = {x.MBF40: "8100000000", x.IEEE32: "0000803f", x.INT8: "01", x.INT16: "0100", x.INT32: "01000000",
               x.FIXED: "00000100", x.MBF32: "00000081", x.MBF64: "0000000000000081"}
        for fmt, hexits in one.items():
            self.assertEqual(x.encode(fmt, 1)[:x.FORMAT_BYTES[fmt]], H(hexits), x.FORMAT_NAMES[fmt])
            self.assertEqual(x.decode(fmt, H(hexits)), 1)
        self.assertEqual(x.encode(x.MBF40, F(-3, 4))[:5], H("80c0000000"))   # 0.11b x 2^0: the sign in byte 1
        self.assertEqual(x.encode(x.INT16, -2)[:2], H("feff"))

    def test_mbf_zero_is_its_exponent(self):
        self.assertEqual(x.decode(x.MBF32, H("12345600")), 0)
        self.assertEqual(x.decode(x.MBF40, H("00ffffffff")), 0)
        self.assertEqual(run(x.FLD, MBF, x.MBF32, H("ffffff00"), b""), (H("00000000"), 0))

    def test_compare(self):
        one, minus = mbf32(1), mbf32(-1)
        self.assertEqual(run(x.FCMP, MBF, x.MBF32, minus, one, x.INT8), (H("ff"), 0))
        self.assertEqual(run(x.FCMP, MBF, x.MBF32, one, minus, x.INT8), (H("01"), 0))
        self.assertEqual(run(x.FCMP, MBF, x.MBF32, H("00000000"), H("abcdef00"), x.INT8), (H("00"), 0))

    def test_floor_and_truncate(self):
        for v, fl, tr in ((F(5, 2), 2, 2), (F(-5, 2), -3, -2), (F(-1, 2), -1, 0), (F(7), 7, 7)):
            self.assertEqual(x.fint(v, MBF), (fl, 0))
            self.assertEqual(x.ftrunc(v, MBF), (tr, 0))

    def test_square_root_exact_cases(self):
        self.assertEqual(x.fsqrt(F(4), MBF), (2, 0))
        self.assertEqual(x.fsqrt(x.TINY, MBF), (F(1, 2 ** 64), 0))
        self.assertEqual(x.fsqrt(F(9, 16), NE_S), (F(3, 4), 0))
        self.assertEqual(x.fsqrt(F(0), MBF), (0, 0))


class Halfway(unittest.TestCase):
    """Each mode, with and without SINGLE, at an exact half: arithmetic to even, conversions by the mode."""

    def test_arithmetic_ties_go_to_even_in_both_modes(self):
        for mode, bits in ((MBF, 32), (NE, 32), (MBF_S, 24), (NE_S, 24)):
            half = F(1, 2 ** bits)                      # half an ulp of 1 (0.1b x 2^1: its ulp is 2^(1-bits))
            ulp = 2 * half
            self.assertEqual(x.fadd(F(1), half, mode), (1, 0))                       # even: down
            self.assertEqual(x.fadd(1 + ulp, half, mode), (1 + 2 * ulp, 0))          # odd: up to even
            self.assertEqual(x.fadd(F(1), half + half / 2 ** 20, mode), (1 + ulp, 0))   # past the half: up
            self.assertEqual(x.fsub(F(-1), half, mode), (-1, 0))                     # the sign is no matter

    def test_a_product_at_a_tie(self):
        a = 1 + F(1, 2 ** 12)                           # a * a = 1 + 2^-11 + 2^-24, a tie under SINGLE
        self.assertEqual(x.fmul(a, a, MBF_S), (1 + F(1, 2 ** 11), 0))
        self.assertEqual(x.fmul(a, a, NE_S), (1 + F(1, 2 ** 11), 0))
        self.assertEqual(x.fmul(a, a, MBF), (1 + F(1, 2 ** 11) + F(1, 2 ** 24), 0))  # exact in 32 bits

    def test_conversion_ties_follow_the_mode(self):
        for single, bits in ((x.SINGLE, 24), (0, 32)):
            v = 1 + F(1, 2 ** bits)                     # an MBF64 exactly half way at the register's bits
            up, down = 1 + F(2, 2 ** bits), F(1)
            for sign in (1, -1):
                data = x.encode(x.MBF64, sign * v)
                self.assertEqual(x.load(x.MBF64, data, MBF | single), (sign * up, x.INEXACT))   # away
                self.assertEqual(x.load(x.MBF64, data, NE | single), (sign * down, x.INEXACT))  # to even

    def test_a_store_ties_follow_the_mode(self):
        v = 1 + F(1, 2 ** 24)                           # a 32-bit register half way at 24 bits
        for fmt in (x.MBF32, x.IEEE32):
            self.assertEqual(x.store(fmt, v, MBF), (x.encode(fmt, 1 + F(1, 2 ** 23)), 0))
            self.assertEqual(x.store(fmt, v, NE), (x.encode(fmt, 1), 0))

    def test_a_divide_rounds_once(self):
        # 1 / (1 + 2^-23) under SINGLE is 1 - 2^-23 + 2^-46 - ...: it rounds to 1 - 2^-23, ulp 2^-24 below 1.
        b = 1 + F(1, 2 ** 23)
        q = F(1) / b
        r, _ = x.fdiv(F(1), b, MBF_S)
        self.assertLessEqual(abs(r - q), F(1, 2 ** 25))
        self.assertEqual(r, 1 - F(1, 2 ** 23))


class GwBasicQuirks(unittest.TestCase):
    """MBF mode is GW-BASIC's own steps (ref.gw; the owner, 2026-12-06). Each case is one where GW-BASIC's answer,
    confirmed against oodos's mbf.py, isn't the correctly rounded one, so each fails if MBF mode rounds once.
    Nearest-even mode keeps the correct answer."""

    def both(self, op, a, b, gw, correct):
        self.assertEqual(run(op, MBF_S, x.MBF32, H(a), H(b)), (H(gw), 0))
        self.assertEqual(run(op, NE_S, x.MBF32, H(a), H(b)), (H(correct), 0))

    def test_fmul_just_past_a_half_rounds_down(self):
        # $FMULS keeps the product's top 32 bits and $ROUNS reads three below the mantissa: 100, a "tie", to even.
        self.both(x.FMUL, "3ebb4f81", "6cb22081", "ce650282", "cf650282")

    def test_fadd_loses_the_sticky_bit_on_a_carry(self):
        # A carry out of the sum shifts the sticky bit to bit 4, which $ROUNS's $E0 mask drops (math1.s 1065-1071).
        self.both(x.FADD, "4b3a7d81", "629d2b7d", "10fa0382", "11fa0382")

    def test_fadd_25_bits_apart_returns_the_larger_unrounded(self):
        # 1 - (2^-25 + 2^-48): correctly 1 - 2^-24; GW-BASIC's 25-bit cut-off gives 1 (math1.s 966-980).
        self.both(x.FADD, "00000081", "01008068", "00000081", "ffff7f80")

    def test_fsub_takes_the_extension_byte_whole(self):
        # The subtraction takes AH with its leftover low bits, so $ROUNS reads the wrong three (math1.s 1021-1053).
        self.both(x.FSUB, "b3ac2781", "0e893d7c", "6ac02181", "6bc02181")

    def test_an_overflow_after_bh_is_cleared_is_positive(self):
        # DOINF signs the infinity only while BH isn't 0; FADD has cleared it (965): +max, as 3.22 gives too.
        m24 = x.max_value(24)
        self.assertEqual(x.fadd(-m24, -m24, MBF_S), (m24, x.OVF))
        self.assertEqual(x.fadd(-m24, -m24, NE_S), (-m24, x.OVF))
        self.assertEqual(x.fmul(F(-2 ** 126), F(4), MBF_S), (-m24, x.OVF))          # in $AEXPS: signed
        # After $AEXPS: signed, as real GW-BASIC 3.22 gives it (measured 2026-12-06; oodos's translation gives +).
        self.assertEqual(run(x.FMUL, MBF_S, x.MBF32, H("0000c0ff"), H("00004081")), (H("ffffffff"), x.OVF))
        self.assertEqual(x.fmul(F(2 ** 126) * F(3, 2), F(3, 2), MBF_S), (m24, x.OVF))

    def test_underflow_is_gwbasics_zero_with_unf(self):
        # GW-BASIC flushes silently; the card gives the same 0 and sets UNF (contract (d) allows the difference).
        self.assertEqual(x.fmul(F(1, 2 ** 100), F(1, 2 ** 40), MBF_S), (0, x.UNF))
        self.assertEqual(x.fdiv(x.TINY, F(4), MBF), (0, x.UNF))


class Range(unittest.TestCase):
    def test_overflow_saturates_with_ovf(self):
        m24 = x.max_value(24)
        self.assertEqual(x.fmul(m24, F(2), MBF_S), (m24, x.OVF))
        self.assertEqual(x.fmul(-m24, F(2), NE_S), (-m24, x.OVF))
        self.assertEqual(x.fadd(x.max_value(32), x.max_value(32), MBF), (x.max_value(32), x.OVF))
        # GW-BASIC's single infinity is $FF $FF $7F $FF (math1.s's INFPD): the MBF32 max.
        self.assertEqual(mbf32(m24), H("ffff7fff"))

    def test_overflow_is_judged_after_rounding(self):
        m24 = x.max_value(24)
        half = F(2 ** 127, 2 ** 25)                     # half m24's ulp: m24 is odd, so the tie rounds up, out
        self.assertEqual(x.fadd(m24, half, MBF_S), (m24, x.OVF))
        self.assertEqual(x.fadd(m24, half / 2, MBF_S), (m24, 0))

    def test_underflow_flushes_with_unf_after_rounding(self):
        self.assertEqual(x.fmul(x.TINY, F(1, 2), MBF), (0, x.UNF))
        just_under = x.TINY * (1 - F(1, 2 ** 26))       # rounds up to TINY at 24 bits: no underflow
        self.assertEqual(x.arithmetic(just_under, MBF_S), (x.TINY, 0))
        self.assertEqual(x.arithmetic(just_under, MBF), (0, x.UNF))   # exact in 32 bits, and below the range

    def test_zero_has_no_flags(self):
        v = F(5, 8)
        self.assertEqual(x.fsub(v, v, MBF), (0, 0))
        self.assertEqual(x.fadd(v, -v, NE_S), (0, 0))
        self.assertEqual(x.fmul(F(0), v, MBF), (0, 0))
        self.assertEqual(x.store(x.IEEE32, F(0), MBF), (bytes(8), 0))

    def test_divide_by_zero_sets_dz(self):
        self.assertEqual(x.fdiv(F(5, 2), F(0), MBF_S), (x.max_value(24), x.DZ))
        self.assertEqual(x.fdiv(F(-5, 2), F(0), MBF), (-x.max_value(32), x.DZ))
        self.assertEqual(x.fdiv(F(0), F(0), NE), (x.max_value(32), x.DZ))
        self.assertEqual(run(x.FDIV, MBF_S, x.MBF32, H("0000a082"), H("00000000")), (H("ffffffff"), x.DZ))

    def test_ieee32_store_underflows_below_its_normals(self):
        self.assertEqual(x.store(x.IEEE32, F(1, 2 ** 127), MBF), (bytes(8), x.UNF))
        self.assertEqual(x.store(x.IEEE32, F(1, 2 ** 126), MBF)[1], 0)


class Flags(unittest.TestCase):
    """ERRCODE's bits: their numbers are contract (a)'s, and each condition sets its own."""

    def test_numbers_match_the_host_table(self):
        with open(ROOT / "contracts" / "host.toml", "rb") as f:
            table = {it["name"]: it["value"] for g in tomllib.load(f)["group"] for it in g.get("item", [])}
        for name in ("OVF", "UNF", "DZ", "OPERR", "BADOP", "NOUCODE", "INEXACT"):
            self.assertEqual(getattr(x, name), table["EC_" + name], name)
        self.assertEqual((x.ROUND, x.SINGLE), (table["CT_ROUND"], table["CT_SINGLE"]))
        for code, name in x.FORMAT_NAMES.items():
            self.assertEqual(code, table["FMT_" + name.upper()])
        for code, name in x.OP_NAMES.items():
            self.assertEqual(code, table["C_" + name.upper()])
        self.assertEqual((x.CMP_LT, x.CMP_EQ, x.CMP_GT), (table["CMP_LT"], table["CMP_EQ"], table["CMP_GT"]))

    def test_ieee32_specials(self):
        inf, ninf, nan = x.ieee32_bytes(0, 255, 0), x.ieee32_bytes(1, 255, 0), x.ieee32_bytes(0, 255, 1)
        self.assertEqual(x.load(x.IEEE32, inf, MBF_S), (x.max_value(24), x.OPERR))
        self.assertEqual(x.load(x.IEEE32, ninf, MBF), (-x.max_value(32), x.OPERR))
        self.assertEqual(x.load(x.IEEE32, nan, NE), (0, x.OPERR))
        self.assertEqual(x.load(x.IEEE32, x.ieee32_bytes(1, 0, 5), NE), (0, 0))      # a denormal: 0, no flag
        self.assertEqual(x.load(x.IEEE32, x.ieee32_bytes(1, 0, 0), NE), (0, 0))      # -0
        self.assertEqual(x.load(x.IEEE32, x.encode(x.IEEE32, F(2 ** 127)), NE), (x.max_value(32), x.OVF))

    def test_inexact_is_an_mbf64_loads_alone(self):
        self.assertEqual(x.load(x.MBF64, x.encode(x.MBF64, 1 + F(1, 2 ** 40)), MBF), (1, x.INEXACT))
        self.assertEqual(x.load(x.MBF64, x.encode(x.MBF64, 1 + F(1, 2 ** 31)), MBF), (1 + F(1, 2 ** 31), 0))
        # An MBF40 under SINGLE, or an INT32 past 24 bits, rounds too, but isn't INEXACT.
        self.assertEqual(x.load(x.MBF40, x.encode(x.MBF40, 1 + F(1, 2 ** 30)), MBF_S), (1, 0))
        self.assertEqual(x.load(x.INT32, x.encode(x.INT32, 2 ** 24 + 1), NE_S), (2 ** 24, 0))

    def test_integer_stores_truncate_and_saturate_with_operr(self):
        self.assertEqual(x.store(x.INT8, F(-7, 2), MBF), (x.encode(x.INT8, -3), 0))
        self.assertEqual(x.store(x.INT8, F(128), MBF), (x.encode(x.INT8, 127), x.OPERR))
        self.assertEqual(x.store(x.INT16, F(-32769), MBF), (x.encode(x.INT16, -32768), x.OPERR))
        self.assertEqual(x.store(x.INT32, F(2 ** 31), MBF), (x.encode(x.INT32, 2 ** 31 - 1), x.OPERR))
        self.assertEqual(x.store(x.FIXED, F(2 ** 15), MBF), (x.encode(x.FIXED, F(2 ** 31 - 1, 65536)), x.OPERR))
        self.assertEqual(x.store(x.FIXED, F(-1, 2 ** 17), MBF), (bytes(8), 0))         # truncated to 0

    def test_square_root_of_a_negative_is_operr(self):
        self.assertEqual(x.fsqrt(F(-1), MBF), (0, x.OPERR))

    def test_a_bad_format_is_badop(self):
        self.assertEqual(x.load(8, bytes(8), MBF), (0, x.BADOP))
        self.assertEqual(x.store(9, F(1), MBF), (bytes(8), x.BADOP))

    def test_a_record_ors_the_commands_and_the_stores_flags(self):
        # 2.5 / 0 without SINGLE: DZ and the 32-bit max, which an MBF32 store rounds past the range: OVF too.
        self.assertEqual(run(x.FDIV, MBF, x.MBF32, H("00002082"), bytes(4)), (H("ffff7fff"), x.DZ | x.OVF))


class FixedPoint(unittest.TestCase):
    ONE = 65536

    def test_multiply(self):
        self.assertEqual(x.fixed_mul(self.ONE, self.ONE), self.ONE)
        self.assertEqual(x.fixed_mul(-self.ONE, 3 * self.ONE // 2), -3 * self.ONE // 2)
        self.assertEqual(x.fixed_mul(-1, 1), -1)                    # the shift is arithmetic: floor
        self.assertEqual(x.fixed_mul(2 ** 31 - 1, 2 ** 31 - 1), x._s32((2 ** 31 - 1) ** 2 >> 16))  # kept 32 bits

    def test_divide_and_its_clamp_on_both_sides(self):
        one = self.ONE

        def q(a, b):
            return x.fixed_div(a, b)[0]
        self.assertEqual(q(3 * one, 2 * one), 3 * one // 2)
        self.assertEqual(q(-1, 3), x._s32(-(65536 // 3)))  # truncated toward zero
        b = 5
        self.assertEqual(q(b << 14, b), 2 ** 31 - 1)        # (|a| >> 14) == |b|: the clamp
        self.assertEqual(q((b << 14) - 1, b), ((b << 14) - 1 << 16) // b)   # just inside
        self.assertEqual(q(-(b << 14), b), -2 ** 31)
        self.assertEqual(q(one, 0), 2 ** 31 - 1)
        self.assertEqual(q(-one, 0), -2 ** 31)
        self.assertEqual(q(-2 ** 31, 0), -2 ** 31)
        self.assertEqual(q(-2 ** 31, -2 ** 31), 2 ** 31 - 1)  # abs(INT32_MIN) is itself: the clamp
        self.assertEqual(q(-2 ** 31, 65536), -2 ** 31)              # INT32_MIN / 1.0, id's own answer

    def test_ref_fixeddiv_no_answer_cases(self):
        # D1 (ooap issue 46): a = INT32_MIN with b in -65,536..65,535 is where C's 32-bit abs() lets id's clamp test
        # pass a quotient that doesn't fit. The card saturates toward the true quotient's sign with OPERR, and b = 0
        # gives the clamp by a's sign with DZ; b = -65,536 and below, and 65,536 and up, are id's answer, exact.
        lo, hi = -2 ** 31, 2 ** 31 - 1
        for b in range(-65536, 65536):
            want = (lo, x.DZ) if b == 0 else ((lo, x.OPERR) if b > 0 else (hi, x.OPERR))
            self.assertEqual(x.fixed_div(lo, b), want, b)
        for b in (-65537, 65536, 65537, lo, hi):
            self.assertEqual(x.fixed_div(lo, b), (x._s32(x._cdiv(lo << 16, b)) if b != lo else hi, 0), b)
        # through FXDIV's record: the flags are ERRCODE's
        opbuf = lo.to_bytes(4, "little", signed=True) + (1).to_bytes(4, "little", signed=True)
        out, err = x.execute(x.FXDIV, MBF, x.FIXED, opbuf, b"", x.FIXED)
        self.assertEqual((int.from_bytes(out[:4], "little", signed=True), err), (lo, x.OPERR))

    def test_reciprocal(self):
        self.assertEqual(x.fixed_recip(0), 0xFFFFFFFF)
        self.assertEqual(x.fixed_recip(1), 0xFFFFFFFF)
        self.assertEqual(x.fixed_recip(2), 0x7FFFFFFF)
        self.assertEqual(x.fixed_recip(-1), 1)                        # unsigned: 0xFFFFFFFF / 0xFFFFFFFF

    def test_a_record_reads_opbufs_eight_bytes(self):
        a = (3 * self.ONE).to_bytes(4, "little", signed=True) + (2 * self.ONE).to_bytes(4, "little", signed=True)
        out, err = x.execute(x.FXMUL, MBF, x.FIXED, a, b"", x.FIXED)
        self.assertEqual((int.from_bytes(out[:4], "little", signed=True), err), (6 * self.ONE, 0))


class SquareRootAgainstMpmath(unittest.TestCase):
    """isqrt's rounding against an independent oracle: mpmath at 400 bits."""

    def test_random_square_roots_are_the_nearest(self):
        try:
            import mpmath
        except ImportError:
            self.skipTest("mpmath isn't installed (tools/requirements.txt)")
        mp = mpmath.mp
        mp.prec = 400
        rng = random.Random(3)
        for _ in range(2000):
            mode = rng.choice(x.MODES)
            bits = x.prec(mode)
            v = F(rng.getrandbits(bits) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(-127, 127)
            r, flags = x.fsqrt(v, mode)
            self.assertEqual(flags, 0)
            true = mp.sqrt(mp.mpf(v.numerator) / v.denominator)
            err = abs(mp.mpf(r.numerator) / r.denominator - true)
            half_ulp = mp.mpf(2) ** (x.floor_log2(r) + 1 - bits) / 2
            self.assertLess(err, half_ulp, (v, mode))     # never a tie: a square root can't sit on one here


if __name__ == "__main__":
    unittest.main()
