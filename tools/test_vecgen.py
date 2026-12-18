"""vecgen.py's tests: the file format at contract (c)'s offsets, and the committed set's names, records and size.
(tools/check.sh's `vecgen.py --check vectors` makes the set again and compares it byte for byte.)

    python3 -m unittest discover -s tools
"""

import pathlib
import struct
import sys
import tempfile
from fractions import Fraction as F
import unittest
from unittest import mock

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

    def test_text_and_the_second_result(self):
        r = vecgen.pack_record(x.FATAN2, 0x10, x.MBF40, b"", b"", b"\x03", 0, x.MBF40, b"\x04", 1, b" 2.5")
        self.assertEqual((r[28:36], r[37], r[48:80]), (b"\x04" + bytes(7), 1, b" 2.5" + bytes(28)))

    def test_names(self):
        self.assertEqual(vecgen.file_name(x.FADD, x.SINGLE, x.MBF32), "fadd-mbf-single-mbf32.vec")
        self.assertEqual(vecgen.file_name(x.FLD, x.ROUND, x.MBF64), "fld-ne-mbf64.vec")


class TheSet(unittest.TestCase):
    """The committed set, vectors/: what the gate's check compares the generator's output with."""
    dir = HERE.parent / "vectors"

    def test_it_covers_ap3s_operations_modes_and_formats(self):
        names = {p.relative_to(self.dir).as_posix() for p in self.dir.rglob("*.vec")}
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

    def test_it_covers_ap5s(self):
        names = {p.relative_to(self.dir).as_posix() for p in self.dir.rglob("*.vec")}
        for op in (x.FTOA, x.ATOF):
            for s in ("edge", "basic"):
                self.assertIn(f"{s}/{vecgen.file_name(op, x.SINGLE, x.MBF32)}", names)
        for op, mode in ((x.ATOF, 0), (x.ATOF, x.ROUND), (x.ATOF, x.ROUND | x.SINGLE), (x.FTOA, x.ROUND | x.SINGLE),
                         (x.FTOA, 0), (x.FTOA, x.ROUND)):
            for s in ("edge", "basic"):
                self.assertIn(f"{s}/{vecgen.file_name(op, mode, vecgen.trans_format(mode))}", names)
        for op in x.TRANSCENDENTALS:
            for mode in x.MODES:
                for s in ("bound", "card"):
                    self.assertIn(f"{s}/{vecgen.file_name(op, mode, vecgen.trans_format(mode))}", names)

    def test_records_read_back_and_agree_with_the_model(self):
        scalar = sorted(p for p in self.dir.rglob("*.vec") if p.parent.name != "job")
        for path in scalar[::17] + sorted((self.dir / "card").glob("*.vec"))[::7]:
            head, recs = vecgen.read_vec(path)
            self.assertEqual(head["source"], 1)
            self.assertEqual(head["count"], len(recs))
            for r in recs:
                self.assertEqual((r["op"], r["mode"], r["fmt"]), (head["op"], head["mode"], head["fmt"]))
                text = r["text"] if r["op"] == x.ATOF else b""
                run = vecgen.card.run if path.parent.name == "card" else x.run
                out, out2, err, text_out = run(r["op"], r["mode"], r["fmt"], r["a"], r["b"], r["result_fmt"], text)
                self.assertEqual((r["result"], r["result2"], r["errcode"], r["text"]), (out, out2, err, text_out))

    def test_the_cards_bits_are_within_the_bounds(self):
        for path in sorted((self.dir / "card").glob("*.vec")):
            _, card = vecgen.read_vec(path)
            _, bound = vecgen.read_vec(self.dir / "bound" / path.name)
            self.assertEqual(len(card), len(bound), path.name)
            for c, b in zip(card, bound):
                self.assertEqual((c["a"], c["b"], c["errcode"], c["result2"]), (b["a"], b["b"], b["errcode"],
                                                                                b["result2"]), path.name)
                fmt = b["result_fmt"]
                bits = 24 if b["mode"] & x.SINGLE else 32
                got, want = x.decode(fmt, c["result"]), x.decode(fmt, b["result"])
                if got != want:
                    ulp = F(2) ** (x.floor_log2(max(abs(got), abs(want))) - bits + 1)
                    self.assertLessEqual(abs(got - want) / ulp, b["exact"], path.name)

    def test_bound_records_hold_their_ulps(self):
        for path in sorted((self.dir / "bound").glob("*.vec")):
            _, recs = vecgen.read_vec(path)
            self.assertEqual({r["exact"] for r in recs} - {1, 2}, set(), path.name)
            if "ftan" not in path.name:
                self.assertEqual({r["exact"] for r in recs}, {1}, path.name)

    def test_mbf_mode_records_are_gwbasics_steps(self):
        # The FMUL GW-BASIC rounds down past a half (docs/ref.md): its answer in MBF mode, the correct one in NE.
        for mode, want in ((x.SINGLE, "ce650282"), (x.SINGLE | x.ROUND, "cf650282")):
            _, recs = vecgen.read_vec(self.dir / "edge" / vecgen.file_name(x.FMUL, mode, x.MBF32))
            got = [r["result"][:4].hex() for r in recs if r["a"][:4].hex() == "3ebb4f81" and
                   r["b"][:4].hex() == "6cb22081"]
            self.assertEqual(got, [want])

    def test_job_records_read_back_and_agree_with_the_model(self):
        # every job file: a build allocates each handle, writes its bytes before, sets R0-R7 and CONTROL, sends
        # the JOB, and compares the REPLY, R0-R7 and every handle's bytes after
        files = sorted((self.dir / "job").glob("*.vec"))
        self.assertTrue(files)
        for path in files:
            head, recs = vecgen.read_vec(path)
            self.assertEqual((head["major"], head["minor"], head["fmt"], head["count"]), (0, 2, 0xFF, len(recs)))
            for r in recs:
                if head["op"] != vecgen.JOB_SEVERAL:
                    self.assertEqual((r["op"], r["mode"]), (head["op"], head["mode"]), path.name)
                after = {h: bytearray(b) for h, b in r["before"].items()}
                reply, regs = vecgen.J.run(r["job"], r["mode"], r["regs"], after)
                self.assertEqual((r["status"], r["done"], r["first"], r["regs_after"]),
                                 (reply.status, reply.done, reply.first, regs), path.name)
                self.assertEqual(r["after"], {h: bytes(b) for h, b in after.items()}, path.name)

    def test_job_files_cover_every_operation(self):
        names = {p.name for p in (self.dir / "job").glob("*.vec")}
        for op in vecgen.J.SHAPES:
            self.assertIn(vecgen.job_file_name(vecgen.JOB_OP + op, 0), names)

    def test_within_the_contracts_four_megabytes(self):
        total = sum(p.stat().st_size for p in self.dir.rglob("*") if p.is_file())
        self.assertLessEqual(total, 4 * 1024 * 1024)


class KeepingCommits(unittest.TestCase):
    """A file keeps the commit that made it while its records don't change: contract (d)'s data name their vectors
    files by CRC-32, so a file made again for nothing would cut them loose."""

    def test_an_unchanged_file_keeps_its_bytes_and_a_changed_one_is_made_again(self):
        entry = ("edge", x.FADD, x.SINGLE, x.MBF32, 0, [(x.encode(x.MBF32, 1)[:4], x.encode(x.MBF32, 2)[:4], x.MBF32)])
        changed = entry[:5] + ([(x.encode(x.MBF32, 1)[:4], x.encode(x.MBF32, 3)[:4], x.MBF32)],)
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(vecgen, "plan", return_value=[entry]):
                vecgen.generate(tmp, COMMIT)
                first = (pathlib.Path(tmp) / vecgen.entry_name(entry)).read_bytes()
                vecgen.generate(tmp, "f" * 40)
                self.assertEqual((pathlib.Path(tmp) / vecgen.entry_name(entry)).read_bytes(), first)
                self.assertEqual(vecgen.check(tmp), [])
            with mock.patch.object(vecgen, "plan", return_value=[changed]):
                self.assertEqual(vecgen.check(tmp), [f"{vecgen.entry_name(entry)}: differs"])
                vecgen.generate(tmp, "f" * 40)
                self.assertEqual(vecgen.read_vec(pathlib.Path(tmp) / vecgen.entry_name(entry))[0]["commit"], "f" * 40)


if __name__ == "__main__":
    unittest.main()
