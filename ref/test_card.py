"""ref.card's tests: the card's transcendentals against the true values, within the plan's bounds (AP5).

    python3 -m unittest discover -s ref -t .

They take mpmath (tools/requirements.txt), for the true values and the constant ROM; without it they skip, and
tools/check.sh, which runs in the tools' virtualenv, fails instead.
"""

import importlib.util
import random
import unittest
from fractions import Fraction as F

from ref import exact as x

HAVE_MPMATH = importlib.util.find_spec("mpmath") is not None
NE, NE_S = x.ROUND, x.ROUND | x.SINGLE
TRIG = (x.FSIN, x.FCOS, x.FTAN)


def ulps(a, b, bits):
    if a == b:
        return 0
    return abs(a - b) / F(2) ** (x.floor_log2(max(abs(a), abs(b))) - bits + 1)


def bound(op, b, mode):
    """The plan's: 1 ulp, and 2 for FTAN where |cos x| < 2^-8 (the owner, 2026-12-18)."""
    if op == x.FTAN and abs(x.transcendental(x.FCOS, b, NE)[0]) < F(1, 256):
        return 2
    return 1


@unittest.skipUnless(HAVE_MPMATH, "mpmath isn't installed (tools/requirements.txt)")
class WithinTheBounds(unittest.TestCase):
    def check(self, op, b, mode, a=F(0)):
        from ref import card
        bits = x.prec(mode)
        args = (op, b, mode, a) if op == x.FATAN2 else (op, b, mode)
        want, got = x.transcendental(*args), card.transcendental(*args)
        name = f"{x.OP_NAMES[op]}({float(a)}, {float(b)})" if op == x.FATAN2 else f"{x.OP_NAMES[op]}({b})"
        self.assertEqual(want[1:], got[1:], name)                       # flags, and FATAN2's magnitude
        self.assertLessEqual(ulps(want[0], got[0], bits), bound(op, b, mode), name)

    def test_seeded_operands_in_every_mode(self):
        rng = random.Random(0xCA5D)

        def val(bits, lo, hi, neg=True):
            v = F(rng.getrandbits(bits - 1) | 1 << (bits - 1), 2 ** bits) * F(2) ** rng.randint(lo, hi)
            return -v if neg and rng.getrandbits(1) else v

        for mode in x.MODES:
            bits = x.prec(mode)
            for _ in range(150):
                self.check(x.FSIN, val(bits, -24, 20), mode)
                self.check(x.FCOS, val(bits, -24, 20), mode)
                self.check(x.FTAN, val(bits, -24, 20), mode)
                self.check(x.FATAN, val(bits, -60, 60), mode)
                self.check(x.FATAN2, val(bits, -60, 60), mode, val(bits, -60, 60))
                self.check(x.FEXP, x.round_bits(F(rng.randint(-88 * 2 ** 20, 88 * 2 ** 20), 2 ** 20), bits, "even"),
                           mode)
                self.check(x.FLN, val(bits, -127, 126, False), mode)
                self.check(x.FLN, 1 + val(bits, -30, -2), mode)

    def test_the_paths_edges(self):
        # where each routine changes path: 2^-16 for the small arguments, pi/4 for the reduction, sqrt(2) for FLN
        for mode in x.MODES:
            bits = x.prec(mode)
            for e in (-17, -16, -15):
                for v in (F(2) ** e, F(2) ** e * (1 - F(1, 2 ** bits)), -F(2) ** e):
                    for op in TRIG + (x.FATAN, x.FEXP):
                        self.check(op, v, mode)
                    self.check(x.FLN, 1 + v, mode)
                    self.check(x.FATAN2, F(1), mode, v)
                    self.check(x.FATAN2, v, mode, F(1))
                    self.check(x.FATAN2, F(-1), mode, v)
            for v in (x.round_bits(F(314159265, 4 * 10 ** 8), bits, "even"), x.round_bits(F(14142136, 10 ** 7), bits,
                                                                                          "even")):
                for op in TRIG + (x.FLN,):
                    self.check(op, v, mode)

    def test_the_hardest_reductions(self):
        # the operands nearest a multiple of pi/2 up to 2^20 (docs/ref.md), and the edge itself
        for v, mode in ((F(4081396326, 2 ** 13), NE), (F(4081396326, 2 ** 13), 0), (F(12818829, 2 ** 4), NE_S),
                        (F(2 ** 20), NE), (-F(2 ** 20), NE_S)):
            for op in TRIG:
                self.check(op, v, mode)

    def test_the_domains_are_ref_exacts(self):
        from ref import card
        for mode in x.MODES:
            for op, b in ((x.FLN, F(0)), (x.FLN, F(-3)), (x.FEXP, F(89)), (x.FEXP, F(-89)), (x.FEXP, F(100))):
                self.assertEqual(card.transcendental(op, b, mode), x.transcendental(op, b, mode))
            self.assertEqual(card.transcendental(x.FATAN2, F(0), mode, F(0)), (F(0), F(0), x.OPERR))
            self.assertEqual(card.transcendental(x.FATAN2, F(-1), mode, F(0))[0],
                             x.transcendental(x.FATAN2, F(-1), mode, F(0))[0])
            m = x.max_value(x.prec(mode))
            for op, b in ((x.FEXP, F(887, 10)), (x.FEXP, F(-887, 10)), (x.FATAN, m), (x.FATAN, -m), (x.FLN, m),
                          (x.FLN, x.TINY)):
                self.check(op, x.round_bits(b, x.prec(mode), "even"), mode)


if __name__ == "__main__":
    unittest.main()
