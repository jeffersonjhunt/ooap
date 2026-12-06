"""vecgen.py's tests: the file format at contract (c)'s offsets, the set's names and size, and the self-check.

    python3 -m unittest discover -s tools
"""

import pathlib
import struct
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import vecgen  # noqa: E402
from vecgen import x  # noqa: E402  (ref.exact)

COMMIT = "0123456789abcdef0123456789abcdef01234567"


class Format(unittest.TestCase):
    def test_header_offsets(self):
        h = vecgen.pack_header(x.FADD, x.SINGLE, x.MBF32, 7, 0x1122334455667788, COMMIT, "edge")
        self.assertEqual(len(h), 128)
        self.assertEqual(h[0:8], b"OOAPVEC\0")
        self.assertEqual((h[8], h[9]), (0, 1))
        self.assertEqual(struct.unpack_from("<HHH", h, 10), (128, 96, 0))
        self.assertEqual(struct.unpack_from("<H", h, 16)[0], x.FADD)
        self.assertEqual((h[18], h[19]), (0x80, 6))
        self.assertEqual(struct.unpack_from("<I", h, 20)[0], 7)
        self.assertEqual(h[24:32], bytes.fromhex("8877665544332211"))
        self.assertEqual(h[32:72], COMMIT.encode())
        self.assertEqual(h[72:104], b"edge" + bytes(28))
        self.assertEqual(h[104], 1)
        self.assertEqual(h[105:128], bytes(23))

    def test_record_offsets(self):
        r = vecgen.pack_record(x.FDIV, 0x90, x.MBF40, b"\x01" * 5, b"\x02" * 5, b"\x03" * 4, 0x84, x.IEEE32)
        self.assertEqual(len(r), 96)
        self.assertEqual(struct.unpack_from("<HBB", r, 0), (x.FDIV, 0x90, x.MBF40))
        self.assertEqual(r[4:12], b"\x01" * 5 + bytes(3))
        self.assertEqual(r[12:20], b"\x02" * 5 + bytes(3))
        self.assertEqual(r[20:28], b"\x03" * 4 + bytes(4))
        self.assertEqual(r[28:36], bytes(8))
        self.assertEqual((r[36], r[37], r[38], r[39]), (0x84, 0, x.IEEE32, 0))
        self.assertEqual(r[40:96], bytes(56))

    def test_names(self):
        self.assertEqual(vecgen.file_name(x.FADD, x.SINGLE, x.MBF32), "fadd-mbf-single-mbf32.vec")
        self.assertEqual(vecgen.file_name(x.FLD, x.ROUND, x.MBF64), "fld-ne-mbf64.vec")


class TheSet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = pathlib.Path(cls.tmp.name) / "v"
        cls.listing = vecgen.generate(cls.dir, COMMIT)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_it_covers_ap3s_operations_modes_and_formats(self):
        names = {rel for rel, _, _, _ in self.listing}
        for op in vecgen.BINARY + vecgen.UNARY + (x.FCMP,):
            for mode in x.MODES:
                for fmt in vecgen.FLOATS:
                    for s in ("edge", "basic"):
                        self.assertIn(f"{s}/{vecgen.file_name(op, mode, fmt)}", names)
        for mode in x.MODES:
            for fmt in x.FORMAT_NAMES:
                self.assertIn(f"edge/{vecgen.file_name(x.FLD, mode, fmt)}", names)
        for op in vecgen.FIXED_OPS:
            self.assertIn(f"edge/{vecgen.file_name(op, 0, x.FIXED)}", names)

    def test_records_read_back_and_agree_with_the_model(self):
        for path in sorted(self.dir.rglob("*.vec"))[::17]:
            head, recs = vecgen.read_vec(path)
            self.assertEqual((head["commit"], head["source"]), (COMMIT, 1))
            self.assertEqual(head["count"], len(recs))
            for r in recs:
                self.assertEqual((r["op"], r["mode"], r["fmt"]), (head["op"], head["mode"], head["fmt"]))
                want = x.execute(r["op"], r["mode"], r["fmt"], r["a"], r["b"], r["result_fmt"])
                self.assertEqual((r["result"], r["errcode"]), want)

    def test_mbf_mode_records_are_gwbasics_steps(self):
        # The FMUL GW-BASIC rounds down past a half (docs/ref.md): its answer in MBF mode, the correct one in NE.
        for mode, want in ((x.SINGLE, "ce650282"), (x.SINGLE | x.ROUND, "cf650282")):
            _, recs = vecgen.read_vec(self.dir / "edge" / vecgen.file_name(x.FMUL, mode, x.MBF32))
            got = [r["result"][:4].hex() for r in recs if r["a"][:4].hex() == "3ebb4f81" and
                   r["b"][:4].hex() == "6cb22081"]
            self.assertEqual(got, [want])

    def test_within_the_contracts_two_megabytes(self):
        total = sum(p.stat().st_size for p in self.dir.rglob("*") if p.is_file())
        self.assertLessEqual(total, 2 * 1024 * 1024)

    def test_the_self_check_passes_and_catches_a_change(self):
        self.assertEqual(vecgen.check(self.dir), [])
        victim = self.dir / "basic" / vecgen.file_name(x.FMUL, x.SINGLE, x.MBF32)
        data = bytearray(victim.read_bytes())
        data[128 + 20] ^= 1                                  # the first record's result
        victim.write_bytes(bytes(data))
        extra = self.dir / "edge" / "stray.vec"
        extra.write_bytes(victim.read_bytes())
        try:
            problems = vecgen.check(self.dir)
        finally:
            data[128 + 20] ^= 1
            victim.write_bytes(bytes(data))
            extra.unlink()
        self.assertIn(f"basic/{victim.name}: differs", problems)
        self.assertIn("edge/stray.vec: not made by vecgen", problems)
        self.assertEqual(vecgen.check(self.dir), [])


if __name__ == "__main__":
    unittest.main()
