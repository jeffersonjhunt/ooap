"""crom.py's tests: the constant ROM's tables against mpmath, its words, and the image the card reads.

    python3 -m unittest discover -s tools

They take mpmath (tools/requirements.txt), as crom.py does.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import crom  # noqa: E402
import mpmath  # noqa: E402

from ref import gwtext  # noqa: E402

mpmath.mp.prec = 200


class Tables(unittest.TestCase):
    def assertRounded(self, got, true, bits, msg=None):
        # within half a unit of the last place: the nearest, as the docstring says
        self.assertLessEqual(abs(mpmath.mpf(got) - true * mpmath.mpf(2) ** bits), 0.5, msg)

    def test_the_cordic_tables(self):
        for i, v in enumerate(crom.read("ATAN")):
            self.assertRounded(v, mpmath.atan(mpmath.mpf(2) ** -i), crom.F, i)
        for i, v in enumerate(crom.read("ATANH"), start=1):
            self.assertRounded(v, mpmath.atanh(mpmath.mpf(2) ** -i), crom.F, i)

    def test_the_gains(self):
        k = mpmath.fprod(mpmath.sqrt(1 + mpmath.mpf(4) ** -i) for i in range(crom.CIRC_STEPS))
        self.assertRounded(crom.read("KINV")[0], 1 / k, crom.F)
        seq = crom.hyp_sequence()
        self.assertEqual(sorted({i for i in seq if seq.count(i) == 2}), [4, 13])
        kh = mpmath.fprod(mpmath.sqrt(1 - mpmath.mpf(4) ** -i) for i in seq)
        self.assertRounded(crom.read("KHINV")[0], 1 / kh, crom.F)

    def test_pi_and_ln2(self):
        self.assertRounded(crom.read("PIO2")[0], mpmath.pi / 2, crom.PI_BITS)
        self.assertRounded(crom.read("LN2")[0], mpmath.ln(2), crom.PI_BITS)

    def test_the_seeds_start_newton_within_a_part_in_256(self):
        for i, s in enumerate(crom.read("RECIP_SEED")):
            for m in (1 + mpmath.mpf(i) / 256, 1 + mpmath.mpf(i + 1) / 256):
                self.assertLess(abs(s / mpmath.mpf(2) ** 16 * m - 1), mpmath.mpf(1) / 256, i)
        for i, s in enumerate(crom.read("RSQRT_SEED")):
            lo, w = (1 + mpmath.mpf(i) / 128, mpmath.mpf(1) / 128) if i < 128 else (2 + mpmath.mpf(i - 128) / 64,
                                                                                   mpmath.mpf(1) / 64)
            for m in (lo, lo + w):
                self.assertLess(abs(s / mpmath.mpf(2) ** 16 * mpmath.sqrt(m) - 1), mpmath.mpf(1) / 256, i)

    def test_the_powers_of_ten_and_gwbasics_tables(self):
        self.assertEqual(crom.read("POW10"), [10 ** k for k in range(20)])
        self.assertEqual([t - 256 if t > 127 else t for t in crom.read("GW_FOTB")], list(gwtext.FOTB))
        self.assertEqual((crom.read("GW_FOSTB"), crom.read("GW_FOITB")), (list(gwtext.FOSTB), list(gwtext.FOITB)))
        self.assertEqual(len(crom.read("GW_MDPTEN")), len(gwtext.POW10))


class Image(unittest.TestCase):
    def test_words_are_forty_bits_and_fit_the_rom(self):
        words, symbols = crom.image()
        self.assertLessEqual(len(words), crom.DEPTH)
        self.assertTrue(all(0 <= w < 1 << crom.WORD_BITS for w in words))
        self.assertEqual(len(crom.to_bytes(words)), 5 * len(words))

    def test_tables_dont_overlap(self):
        spans = sorted((a, a + n * k) for a, n, k in crom.image()[1].values())
        for (_, end), (start, _) in zip(spans, spans[1:]):
            self.assertLessEqual(end, start)

    def test_the_command_writes_the_image(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "crom.bin"
            self.assertEqual(crom.main(["--bin", str(out), "--listing", str(pathlib.Path(tmp) / "crom.lst")]), 0)
            self.assertEqual(out.read_bytes(), crom.to_bytes(crom.image()[0]))


if __name__ == "__main__":
    unittest.main()
