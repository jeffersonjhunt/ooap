"""usim.py's tests: the slices and the sequencer on hand-worked cases written from docs/spec.md's section 8 and
docs/microword.md; the crossbar against ref.exact; small programs through the datapath; the kernel run end to end,
its trace the one docs/trace.md shows, and a scalar command served between a job's elements; and bank 0's microcode
over the vectors that cover it, bit for bit (AP8: the FLD files and the job SYNC).

    python3 -m unittest discover -s tools

The skeleton's tests build the firmware image, which takes mpmath (tools/requirements.txt), as crom.py does.
"""

import io
import pathlib
import re
import sys
import tempfile
import textwrap
import unittest
from fractions import Fraction

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import mcfile  # noqa: E402
import microword as uw  # noqa: E402
import uasm  # noqa: E402
import usim  # noqa: E402

from ref import exact  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
KERNEL = ROOT / "ucode" / "kernel.uc"
UCODE = ROOT / "ucode"
# the vectors bank 0's routines cover so far (AP8 group 1): FLD's round trips run the primitives
COVERED = sorted((ROOT / "vectors").glob("*/fld-*.vec")) + [ROOT / "vectors" / "job" / "sync-mbf.vec"]
try:
    import mpmath  # noqa: F401
    HAVE_MPMATH = True
except ImportError:
    HAVE_MPMATH = False


def slice4():
    """One 4-bit slice, as a hand works it: R1 = 5, R2 = 3, Q = 9."""
    s = usim.Slices(4)
    s.ram[1], s.ram[2], s.q = 0x5, 0x3, 0x9
    return s


def run(s, dest, func, src, d=0xC, cin=0, fill=0):
    r = s.compute(uw.slice_i(dest, func, src), 1, 2, d, cin, lambda cout, msb: fill)
    s.commit(r)
    return r


class Slices(unittest.TestCase):
    def test_the_sources(self):
        want = {"AQ": (0xE, 0), "AB": (0x8, 0), "ZQ": (0x9, 0), "ZB": (0x3, 0), "ZA": (0x5, 0), "DA": (0x1, 1),
                "DQ": (0x5, 1), "DZ": (0xC, 0)}
        for src, (f, c) in want.items():
            r = run(slice4(), "NOP", "ADD", src)
            self.assertEqual((r["f"], r["cout"]), (f, c), src)

    def test_the_functions(self):
        # R = A = 0101, S = B = 0011
        want = {"ADD": (0, 0x8, 0, 1), "SUBR": (1, 0xE, 0, 0), "SUBS": (1, 0x2, 1, 0), "OR": (0, 0x7, 0, 0),
                "AND": (0, 0x1, 0, 0), "NOTRS": (0, 0x2, 0, 0), "EXOR": (0, 0x6, 0, 0), "EXNOR": (0, 0x9, 0, 0)}
        for func, (cin, f, c, v) in want.items():
            r = run(slice4(), "NOP", func, "AB", cin=cin)
            self.assertEqual((r["f"], r["cout"], r["ovr"]), (f, c, v), func)

    def test_the_destinations_and_shifts(self):
        s = slice4()
        r = run(s, "QREG", "OR", "ZA")
        self.assertEqual((s.q, s.ram[2], r["y"]), (0x5, 0x3, 0x5))
        s = slice4()
        run(s, "NOP", "OR", "ZA")
        self.assertEqual((s.q, s.ram[2]), (0x9, 0x3))
        s = slice4()
        r = run(s, "RAMA", "ADD", "AB")
        self.assertEqual((s.ram[2], r["y"]), (0x8, 0x5))
        s = slice4()
        run(s, "RAMF", "OR", "ZA")
        self.assertEqual(s.ram[2], 0x5)
        s = slice4()     # F = 0101, Q = 1001; down, fill 1: RAM 1010, Q 1100
        run(s, "RAMQD", "OR", "ZA", fill=1)
        self.assertEqual((s.ram[2], s.q), (0xA, 0xC))
        s = slice4()
        r = run(s, "RAMD", "OR", "ZA")
        self.assertEqual((s.ram[2], r["out_bit"], s.q), (0x2, 1, 0x9))
        s = slice4()     # up, fill 0: RAM 1010 with Q's top 1 = 1011; Q 0010
        run(s, "RAMQU", "OR", "ZA")
        self.assertEqual((s.ram[2], s.q), (0xB, 0x2))
        s = slice4()
        run(s, "RAMU", "OR", "ZA", fill=1)
        self.assertEqual(s.ram[2], 0xB)


D, UPC, MAPPED, VECTOR, TOP = (0, 0x100), (0, 0x011), (1, 0x050), (0, 0x060), (0, 0x0AA)


class Sequencer(unittest.TestCase):
    def go(self, name, cc, r=2):
        q = usim.Sequencer()
        q.stack = [TOP]
        q.r, q.r_bank = r, 0
        return q.next(uw.SEQ[name], cc, D, UPC, MAPPED, VECTOR), q

    def test_all_sixteen_pass_and_fail(self):
        # name: ((next, stack, R) on pass, the same on fail), R 2 to start
        want = {
            "JZ": (((0, 0), [], 2), ((0, 0), [], 2)),
            "CJS": ((D, [TOP, UPC], 2), (UPC, [TOP], 2)),
            "JMAP": ((MAPPED, [TOP], 2), (MAPPED, [TOP], 2)),
            "CJP": ((D, [TOP], 2), (UPC, [TOP], 2)),
            "PUSH": ((UPC, [TOP, UPC], 0x100), (UPC, [TOP, UPC], 2)),
            "JSRP": ((D, [TOP, UPC], 2), ((0, 2), [TOP, UPC], 2)),
            "CJV": ((VECTOR, [TOP], 2), (UPC, [TOP], 2)),
            "JRP": ((D, [TOP], 2), ((0, 2), [TOP], 2)),
            "RFCT": ((TOP, [TOP], 1), (TOP, [TOP], 1)),
            "RPCT": ((D, [TOP], 1), (D, [TOP], 1)),
            "CRTN": ((TOP, [], 2), (UPC, [TOP], 2)),
            "CJPP": ((D, [], 2), (UPC, [TOP], 2)),
            "LDCT": ((UPC, [TOP], 0x100), (UPC, [TOP], 0x100)),
            "LOOP": ((UPC, [], 2), (TOP, [TOP], 2)),
            "CONT": ((UPC, [TOP], 2), (UPC, [TOP], 2)),
            "TWB": ((UPC, [], 1), (TOP, [TOP], 1)),
        }
        self.assertEqual(set(want), set(uw.SEQ))
        for name, cases in want.items():
            for cc, w in zip((True, False), cases):
                nxt, q = self.go(name, cc)
                self.assertEqual((nxt, q.stack, q.r), w, f"{name} {'pass' if cc else 'fail'}")

    def test_the_counter_at_zero(self):
        self.assertEqual(self.go("RFCT", True, r=0)[0], UPC)
        self.assertEqual(self.go("RFCT", True, r=0)[1].stack, [])
        self.assertEqual(self.go("RPCT", True, r=0)[0], UPC)
        nxt, q = self.go("TWB", False, r=0)
        self.assertEqual((nxt, q.stack, q.r), (D, [], 0))

    def test_the_stack_full_and_empty(self):
        q = usim.Sequencer()
        for i in range(6):
            q.push((0, i))
        self.assertEqual(q.stack, [(0, 0), (0, 1), (0, 2), (0, 3), (0, 5)])
        q = usim.Sequencer()
        self.assertEqual(q.next(uw.SEQ["CRTN"], True, D, UPC, MAPPED, VECTOR), (0, 0))
        self.assertEqual(q.stack, [])

    def test_the_bank_rides_with_the_address(self):
        q = usim.Sequencer()
        self.assertEqual(q.next(uw.SEQ["CJS"], True, (0, 0x200), (1, 0x011), MAPPED, VECTOR), (0, 0x200))
        self.assertEqual(q.next(uw.SEQ["CRTN"], True, D, (0, 0x201), MAPPED, VECTOR), (1, 0x011))


class Crossbar(unittest.TestCase):
    VALUES = [Fraction(1), Fraction(-3, 8), Fraction(12345, 64), Fraction(-2 ** 100), Fraction(1, 2 ** 120)]

    def value(self, mant, exp, sign):
        v = Fraction(mant) * Fraction(2) ** (usim.sext(exp, 12) - 40)
        return -v if sign else v

    def test_loads_give_ref_exacts_values(self):
        for fmt in (exact.MBF40, exact.IEEE32, exact.MBF32, exact.MBF64):
            for x in self.VALUES + [Fraction(0)]:
                if fmt == exact.IEEE32 and abs(x) > 2 ** 100:
                    continue
                b = exact.encode(fmt, x)
                self.assertEqual(self.value(*usim.unpack(fmt, b)), exact.decode(fmt, b), (fmt, x))
                buf = bytearray(8)
                usim.pack(fmt, *usim.unpack(fmt, b), buf)
                self.assertEqual(bytes(buf), b, (fmt, x))
        for fmt, n in ((exact.INT8, -128), (exact.INT16, 32767), (exact.INT32, -2 ** 31), (exact.FIXED, -65536 * 3)):
            b = exact.encode(fmt, Fraction(n, 65536) if fmt == exact.FIXED else n)
            self.assertEqual(self.value(*usim.unpack(fmt, b)), exact.decode(fmt, b), fmt)
            buf = bytearray(8)
            usim.pack(fmt, *usim.unpack(fmt, b), buf)
            self.assertEqual(bytes(buf), b, fmt)

    def test_mbf64s_lost_bits_go_to_bit_0(self):
        b = exact.encode(exact.MBF64, 1 + Fraction(1, 2 ** 50))
        m, e, s = usim.unpack(exact.MBF64, b)
        self.assertEqual((m, e, s), ((1 << 39) | 1, 1, 0))

    def test_ieee_specials_and_the_high_int32(self):
        self.assertEqual(usim.unpack(exact.IEEE32, (0x7F800000).to_bytes(4, "little"))[1], 129)
        self.assertEqual(usim.unpack(usim.FMT_INT32HI, bytes(4) + (-5).to_bytes(4, "little", signed=True)),
                         (5, 40, 1))


PROGRAM = """
    .bank 0
    .include "{kernel}"
    .context scalar
mov:    a=s b=d mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN host=DONE
fld:    dsrc=OPBUF b=d mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR seq=CRTN host=DONE
fst:    a=s mi=NOP,OR,ZA ei=NOP,OR,ZA host=OPBUF
        seq=CRTN host=DONE
    .map $43 mov
    .map $01 fld
    .map $02 fst
    .context job
; a packed copy: D = A, element by element
copy:   vmem=RDA+
        dsrc=VMEM b=R12 mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
        a=R12 mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD+ host=ENDEL
        seq=CJP cond=CZERO next=done
        seq=CJP next=copy
done:   seq=CJP next=idle host=JOBEND
    .mapjob $01 copy
"""


class Programs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        src = pathlib.Path(cls.tmp.name) / "p.uc"
        src.write_text(textwrap.dedent(PROGRAM.format(kernel=KERNEL)))
        cls.mc = uasm.assemble(src, crom=False).mc

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def card(self, words=None):
        if words is None:
            return usim.Card(self.mc)
        return usim.Card(mcfile.MC(0, 0, words, [], b""))

    def test_cond_reads_the_last_cycles_flags(self):
        nop_or_d = uw.slice_i("NOP", "OR", "DZ")
        words = [uw.encode({"SEQ": uw.SEQ["CJP"], "COND": uw.COND["Z"], "NEXT": 5, "MI": nop_or_d,
                            "HOST": uw.HOST_FLAGS}),
                 uw.encode({"SEQ": uw.SEQ["CJP"], "COND": uw.COND["Z"], "NEXT": 5}),
                 0, 0, 0, uw.encode({})]
        c = self.card(words)
        seen = []
        for _ in range(3):
            seen.append(c.upc)
            c.step()
        self.assertEqual(seen, [0, 1, 5])

    def test_a_register_moves_with_its_sign_by_regsel(self):
        c = self.card()
        c.mant.ram[3], c.exp.ram[3], c.signs[3] = 0x8123456789, 0xFFE, 1
        cycles = c.scalar(0x43, regsel=0x53)
        self.assertIsNotNone(cycles)
        self.assertEqual((c.mant.ram[5], c.exp.ram[5], c.signs[5]), (0x8123456789, 0xFFE, 1))
        self.assertEqual(c.errcode, 0)

    def test_a_load_and_a_store_through_the_crossbar(self):
        c = self.card()
        for fmt, x in ((exact.MBF32, Fraction(-1234567, 1024)), (exact.MBF40, Fraction(0x9ABCDEF1, 2 ** 40)),
                       (exact.INT16, -300)):
            b = exact.encode(fmt, x)
            c.scalar(0x01, regsel=0x70, fmt=fmt, opbuf=b)
            c.opbuf[:] = bytes(8)
            c.scalar(0x02, regsel=0x07, fmt=fmt)
            self.assertEqual(bytes(c.opbuf), b, fmt)

    def test_the_multiplier_places_its_product(self):
        nop_a = uw.slice_i("NOP", "OR", "ZA")
        words = [uw.encode({"A": 1, "MI": nop_a, "ALIGN": uw.ALIGN["LDMA"]}),
                 uw.encode({"A": 2, "MI": nop_a, "ALIGN": uw.ALIGN["LDMB"]}),
                 uw.encode({"DSRC": uw.DSRC["PROD"], "MSEL": 3 * 4 + 3, "B": 3,
                            "MI": uw.slice_i("RAMF", "OR", "DZ")}),
                 uw.encode({"DSRC": uw.DSRC["PROD"], "MSEL": 1 * 4 + 0, "B": 4,
                            "MI": uw.slice_i("RAMF", "OR", "DZ")})]
        c = self.card(words)
        c.mant.ram[1] = (0xAB << 32) | (0x12 << 16)
        c.mant.ram[2] = (0xCD << 32) | (0x34 << 8)
        for _ in words:
            c.step()
        self.assertEqual(c.mant.ram[3], (0xAB * 0xCD) << 24)      # weight 6 at byte 3
        self.assertEqual(c.mant.ram[4], 0x12 * 0x34)              # weight 1 at byte 0

    def test_the_aligner_sticky_and_the_lzc(self):
        nop_a = uw.slice_i("NOP", "OR", "ZA")
        to = uw.slice_i("RAMF", "OR", "DZ")
        words = [uw.encode({"A": 1, "MI": nop_a}),
                 uw.encode({"DSRC": uw.DSRC["ALIGN"], "ALIGN": uw.ALIGN["RIMM"], "NEXT": 2, "B": 2, "MI": to}),
                 uw.encode({"DSRC": uw.DSRC["LZC"], "B": 3, "MI": to})]
        c = self.card(words)
        c.mant.ram[1] = 0x0012345601
        for _ in words:
            c.step()
        self.assertEqual((c.mant.ram[2], c.sticky), (0x0000001234, 1))
        self.assertEqual(c.mant.ram[3], 27)           # 0x1234 has 27 leading zeros in 40 bits

    def test_a_byte_at_the_text_pointer(self):
        to = uw.slice_i("RAMF", "OR", "DZ")
        words = [uw.encode({"DSRC": uw.DSRC["IMM"], "NEXT": usim.FMT_BYTE, "MI": uw.slice_i("NOP", "OR", "DZ"),
                            "VMEM": uw.VMEM["LDFMT"]}),
                 uw.encode({"DSRC": uw.DSRC["OPBUF"], "B": 1, "MI": to}),
                 uw.encode({"DSRC": uw.DSRC["OPBUF"], "B": 2, "MI": to}),
                 uw.encode({"A": 1, "MI": uw.slice_i("NOP", "OR", "ZA"), "VMEM": uw.VMEM["WRA"]})]
        c = self.card(words)
        c.text[:3] = b"AB7"
        for _ in words:
            c.step()
        self.assertEqual((c.mant.ram[1], c.mant.ram[2]), (0x41, 0x42))
        self.assertEqual(bytes(c.vmem[:8]), bytes([0, 0, 0x41, 0, 0, 0, 0, 0]))   # the slot's byte 2 alone
        self.assertEqual(c.text_ptr, 3)

    def test_a_packed_job_with_strides(self):
        c = self.card()
        xs = [Fraction(i * 3 - 7, 4) for i in range(8)]
        for i, x in enumerate(xs):     # A: 8 singles packed, from slot 100
            slot, half = divmod(i, 2)
            c.vmem[8 * (100 + slot) + 4 * half:8 * (100 + slot) + 4 * half + 4] = exact.encode(exact.MBF32, x)[:4]
        # every other element of A, from its second, into D's elements from slot 200 half 1, densely
        self.assertTrue(c.submit_job(0x01, 3, a=(2 * 100 + 1, 2), d=(2 * 200 + 1, 1), flags=0x10, fmt=exact.MBF32))
        c.run(lambda k: k.job is None, 1000)
        self.assertEqual(c.replies, [(0x01, 0, 3, usim.NO_EXCEPTION)])
        got = [exact.decode(exact.MBF32, c.vmem[8 * 200 + 4 * k:8 * 200 + 4 * k + 4]) for k in (1, 2, 3)]
        self.assertEqual(got, [xs[1], xs[3], xs[5]])
        self.assertEqual(bytes(c.vmem[8 * 200:8 * 200 + 4]), bytes(4))


SERVED = """
    .bank 0
    .include "{ucode}/kernel.uc"
    .include "{ucode}/prim.uc"
    .include "{ucode}/sfloat.uc"
    .context job
; a copy, D = A, that reads its arguments and lets a scalar command in between its elements
copy:   seq=CJS next=jargs
cloop:  vmem=RDA+
        dsrc=VMEM b=R13 mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
        a=R13 mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD+ host=ENDEL
        a=RJ b=R14 mi=RAMF,OR,ZA ei=RAMF,OR,ZA
        seq=CJS next=jnext
        seq=CJP cond=CZERO next=jend
        seq=CJP next=cloop
    .mapjob $01 copy
"""


class Kernel(unittest.TestCase):
    def test_a_command_served_between_a_jobs_elements(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "served.uc"
            src.write_text(textwrap.dedent(SERVED.format(ucode=UCODE)))
            mc = uasm.assemble(src, crom=False).mc
        c = usim.Card(mc)
        c.control = 0x02 | 0x90         # nearest-even, SINGLE: the job's mode
        xs = [Fraction(i * 5 - 9, 8) for i in range(6)]
        for i, v in enumerate(xs):
            c.vmem[8 * (10 + i):8 * (10 + i) + 8] = exact.encode(exact.MBF32, v)
        self.assertTrue(c.submit_job(0x01, 6, a=(10, 1), d=(20, 1), scalar=5, param=0x33, fmt=exact.MBF32))
        c.run(lambda k: k.job.done == 2, 1000)
        c.control = 0x02                # MBF mode, and MBF40, for the command alone
        r3_bytes = exact.encode(exact.MBF40, Fraction(-0x87654321, 2 ** 20))    # 32 bits: SINGLE would round it
        c.command(0x01, regsel=0x30, fmt=exact.MBF40, opbuf=r3_bytes)
        c.run(lambda k: not k.status & usim.ST_BUSY, 1000)
        self.assertIsNotNone(c.job, "served between the elements, not after the job")
        c.run(lambda k: k.job is None, 5000)
        self.assertEqual(c.replies, [(0x01, 0, 6, usim.NO_EXCEPTION)])
        got = [exact.decode(exact.MBF32, c.vmem[8 * (20 + i):8 * (20 + i) + 4]) for i in range(6)]
        self.assertEqual(got, xs)       # the job's format put back after the command's
        self.assertEqual(c.errcode, 0)
        r3 = (c.mant.ram[3], usim.sext(c.exp.ram[3], 12), c.signs[3])
        self.assertEqual(r3, usim.unpack(exact.MBF40, r3_bytes))     # the command's own mode, not the job's
        # the job's arguments, as format 9 gave them: FLAGS, PARAM, SCALAR, FMT, OP; FMT and the mode
        self.assertEqual((c.mant.ram[14], c.exp.ram[14]), (0x0106053300, exact.MBF32 | 0x90))


@unittest.skipUnless(HAVE_MPMATH, "no mpmath")
class Vectors(unittest.TestCase):
    def test_bank_0_over_the_vectors_it_covers(self):
        import make_fw
        image = make_fw.build(1)[0]
        for path in COVERED:
            with self.subTest(path.relative_to(ROOT).as_posix()):
                n, failures, skipped = usim.run_vectors(image, path)
                self.assertEqual((failures[:3], skipped), ([], 0))
                self.assertTrue(n)


@unittest.skipUnless(HAVE_MPMATH, "no mpmath")
class Skeleton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import make_fw
        cls.image = make_fw.build(1)[0]

    def test_nop_end_to_end_with_the_trace_trace_md_shows(self):
        trace = io.StringIO()
        card = usim.Card(self.image, trace)
        self.assertEqual(card.scalar(0x00), 4)
        self.assertEqual(card.status, usim.ST_DONE | usim.ST_IRQ | usim.ST_IDLE | usim.ST_UCODE)
        doc = (ROOT / "docs" / "trace.md").read_text()
        example = re.search(r"```\n(# ooap trace 1\n.*?)```", doc, re.S).group(1)
        self.assertEqual(trace.getvalue(), example)

    def test_two_runs_give_the_same_trace(self):
        traces = []
        for _ in range(2):
            t = io.StringIO()
            card = usim.Card(self.image, t)
            card.scalar(0x40)
            card.submit_job(0x7F, 2)
            card.run(lambda c: c.job is None, 1000)
            traces.append(t.getvalue())
        self.assertEqual(traces[0], traces[1])

    def test_badop_noucode_and_the_job_entry(self):
        card = usim.Card(self.image)
        for cmd, err in ((0x06, 0x10), (0x80, 0x10), (0x08, 0x40), (0x43, 0x40)):
            self.assertIsNotNone(card.scalar(cmd))
            self.assertEqual((card.errcode, card.status & usim.ST_ERR), (err, usim.ST_ERR), hex(cmd))
        self.assertIsNotNone(card.scalar(0x00))
        self.assertEqual((card.errcode, card.status & usim.ST_ERR), (0, 0))
        self.assertTrue(card.submit_job(0x7F, 5))
        card.run(lambda c: c.job is None, 1000)
        self.assertFalse(card.submit_job(0x10, 5))
        self.assertEqual(card.replies, [(0x7F, 0, 5, usim.NO_EXCEPTION), (0x10, 0x45, 0, usim.NO_EXCEPTION)])
        self.assertEqual(card.status & (usim.ST_JOBS | usim.ST_IDLE), usim.ST_IDLE)


if __name__ == "__main__":
    unittest.main()
