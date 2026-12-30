"""usim.py's tests: the slices and the sequencer on hand-worked cases written from docs/spec.md's section 8 and
docs/microword.md; the crossbar against ref.exact; small programs through the datapath; the kernel run end to end,
its trace the one docs/trace.md shows, and a scalar command served between a job's elements; and bank 0's microcode
over the vectors that cover it, bit for bit (AP8: the FLD files and the job SYNC).

    python3 -m unittest discover -s tools

The skeleton's tests build the firmware image, which takes mpmath (tools/requirements.txt), as crom.py does.
"""

import io
import pathlib
import random
import re
import struct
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
from ref import jobs as J  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
KERNEL = ROOT / "ucode" / "kernel.uc"
UCODE = ROOT / "ucode"
# the vectors bank 0's routines cover so far (AP8 group 1): FLD's round trips run the primitives
COVERED = sorted((ROOT / "vectors").glob("*/fld-*.vec")) + [ROOT / "vectors" / "job" / "sync-mbf.vec"]
# ooap issue 46, step 6: the scalar fixed-point commands, and the float arithmetic on the one-cycle multiplier, the
# barrel shifter and DSTEP, over the basic and edge vectors in every mode
FX_VECTORS = sorted(p for s in ("basic", "edge") for p in (ROOT / "vectors" / s).glob("fx*.vec"))
FLOAT_VECTORS = sorted(p for s in ("basic", "edge") for op in ("fadd", "fsub", "fmul", "fdiv", "fsqrt")
                       for p in (ROOT / "vectors" / s).glob(f"{op}-*.vec"))
# ooap issue 46, step 7: the job operations bank 0's microcode runs (ucode/jobs.uc), over their job vectors: every
# record of the operations it takes on every format, and the float formats' records of the element-wise ones whose
# integer formats are the lane unit's
JOB_ALL_FORMATS = ("vscatter", "vscan", "vhist", "vcompress", "vexpand", "vcount", "vcross")
JOB_FLOAT_LANES = ("vabs", "vneg", "vmin2", "vmax2", "vavg", "vcmp", "vsel", "vramp")
JOB_VECTORS = sorted(p for op in JOB_ALL_FORMATS + JOB_FLOAT_LANES
                     for p in (ROOT / "vectors" / "job").glob(f"{op}-*.vec"))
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

    def test_usim_ring_job_checks_a_built_in_jobs_handles_and_runs(self):
        # a built-in job from the ring is checked and addressed as the card's front end does (R30-6): here the
        # program's $01, a copy, standing for VCOPY
        c = self.card()
        c.mem_alloc(1, 2)
        c.mem_write(1, struct.pack("<4i", 10, 20, 30, 40))       # packed: 4 elements, two a slot
        c.mem_alloc(2, 2)
        before = bytes(c.vmem)
        c.post(usim.JOB_CMD, job(0x01, 2, a=1, d=9))              # to a handle that isn't there
        c.post(usim.JOB_CMD, job(0x01, 3, a=1, d=2))              # 3 elements: past the handles' 2 slots
        c.post(usim.JOB_CMD, job(0x01, 1, a=1, d=2, widths=0x40))  # a reserved WIDTHS bit
        c.service()
        self.assertEqual([r[:3] for r in c.replies], [(1, mcfile.E_HANDLE, 0), (1, mcfile.E_RANGE, 0),
                                                       (1, usim.E_BADJOB, 0)])
        self.assertEqual(bytes(c.vmem), before)                    # nothing written: slot 0 kept
        c.replies.clear()
        # 4-byte elements: A's element 3 (slot 1's high half) to D's element 1 (slot 0's high half)
        c.post(usim.JOB_CMD, job(0x01, 1, a=1, aoff=3, d=2, doff=1, widths=0b010101))
        c.service()
        self.assertEqual(c.replies[-1][:2], (1, 0))
        self.assertEqual(struct.unpack("<4i", c.mem_read(2)), (0, 40, 0, 0))
        self.assertEqual(struct.unpack("<4i", c.mem_read(1)), (10, 20, 30, 40))

    def test_usim_vmem_write_changes_only_the_formats_bytes(self):
        # a store in a narrow format leaves the rest of the slot (or, PACKED, of the half and the other half) as it
        # was: a record's other fields, a byte buffer's neighbours
        for fmt, n in ((2, 1), (3, 2), (1, 4), (0, 5), (4, 4)):
            with self.subTest(fmt=fmt):
                c = self.card()
                c.vmem[0:8] = bytes([0x41, 0, 0, 0, 0x7F, 0, 0, 0])      # A: a value in each format
                c.vmem[8:16] = bytes(range(0xE0, 0xE8))                    # D: something in every byte
                self.assertTrue(c.submit_job(0x01, 1, a=(0, 1), d=(1, 1), fmt=fmt))
                c.run(lambda k: k.job is None, 1000)
                self.assertEqual(bytes(c.vmem[8 + n:16]), bytes(range(0xE0 + n, 0xE8)))
        c = self.card()
        c.vmem[0:8] = bytes([0x41, 0, 0, 0, 0x42, 0, 0, 0])
        c.vmem[8:16] = bytes(range(0xE0, 0xE8))
        self.assertTrue(c.submit_job(0x01, 1, a=(1, 1), d=(3, 1), widths=W4, fmt=2))  # A's high half to D's high
        c.run(lambda k: k.job is None, 1000)
        self.assertEqual(bytes(c.vmem[8:16]), bytes([0xE0, 0xE1, 0xE2, 0xE3, 0x42, 0xE5, 0xE6, 0xE7]))

    def test_usim_a_command_served_before_a_jobs_jmap_leaves_the_jobs_format(self):
        # the idle loop serves a waiting command before it takes a waiting job: the job's routine must still start
        # with the job's format in the latch, not the command's FMT
        c = self.card()
        c.vmem[0:8] = struct.pack("<h", -2) + bytes(6)                       # A: INT16 -2
        self.assertTrue(c.submit_job(0x01, 1, a=(0, 1), d=(1, 1), fmt=3))
        c.command(0x01, regsel=0x00, fmt=7, opbuf=bytes(8))                   # FLD, MBF64, R0 <- 0
        c.run(lambda k: k.job is None, 1000)
        self.assertFalse(c.status & usim.ST_BUSY)                              # the command was served first
        self.assertEqual(bytes(c.vmem[8:16]), struct.pack("<h", -2) + bytes(6))
        self.assertEqual(c.replies, [(0x01, 0, 1, usim.NO_EXCEPTION)])

    def test_usim_regsel_takes_three_bits(self):
        # REGSEL's s and d are 0-7: bit 3 of a nibble must not reach the kernel's R8-R15
        c = self.card()
        c.mant.ram[0], c.exp.ram[0], c.signs[0] = 0x8123456789, 5, 1
        c.mant.ram[8], c.mant.ram[9] = 0x11, 0x22
        self.assertIsNotNone(c.scalar(0x43, regsel=0x98))                    # FMOV R[d] <- R[s]: R1 <- R0
        self.assertEqual((c.mant.ram[1], c.exp.ram[1], c.signs[1]), (0x8123456789, 5, 1))
        self.assertEqual((c.mant.ram[8], c.mant.ram[9]), (0x11, 0x22))

    MID = """
        .bank 0
        .include "{kernel}"
        .context scalar
    mov:    a=s b=d mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN host=DONE
        .map $43 mov
        .context any
    ; a job's element that uses what a command would change: RSEL (its SCALAR), the format latch, format 9's
    ; arguments and the text pointer
    jx:     vmem=RDA
    mid:    dsrc=VMEM b=d mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
            a=s mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD
            dsrc=IMM imm=9 mi=NOP,OR,DZ vmem=LDFMT
            dsrc=OPBUF b=R12 mi=RAMF,OR,DZ ei=RAMF,OR,DZ host=ENDEL
            seq=CJP next=idle host=JOBEND
        .mapjob $01 jx
    """

    def test_usim_a_command_written_mid_element_takes_effect_when_it_is_served(self):
        # a host writes CMD while a job is mid-element: until the command is served, the job keeps its own RSEL,
        # format latch, arguments and text pointer; BUSY is set from the write
        src = pathlib.Path(self.tmp.name) / "mid.uc"
        src.write_text(textwrap.dedent(self.MID.format(kernel=KERNEL)))
        r = uasm.assemble(src, crom=False)
        c = usim.Card(r.mc)
        c.vmem[0:8] = bytes(4) + struct.pack("<h", -2) + bytes(2)          # A: slot 0's high half, INT16 -2
        c.mant.ram[5], c.exp.ram[5], c.signs[5] = 0x8000000000, 1, 0       # R5, the command's source
        self.assertTrue(c.submit_job(0x01, 1, a=(1, 1), d=(3, 1), widths=W4, scalar=3, fmt=3))
        c.run(lambda k: k.upc == r.symbols["mid"], 100)
        text = c.text_ptr
        c.command(0x43, regsel=0x65, fmt=7, opbuf=bytes(range(1, 9)))      # FMOV R6 <- R5, FMT MBF64
        self.assertTrue(c.status & usim.ST_BUSY)
        self.assertEqual(c.text_ptr, text)                                  # not reset at the write
        c.run(lambda k: k.job is None, 100)
        self.assertEqual(c.replies, [(0x01, 0, 1, usim.NO_EXCEPTION)])
        self.assertEqual((c.mant.ram[3], c.exp.ram[3], c.signs[3]), (2, 40, 1))   # R[SCALAR] <- INT16 -2
        self.assertEqual(bytes(c.vmem[8:16]), bytes(4) + struct.pack("<h", -2) + bytes(2))   # INT16, not MBF64
        self.assertEqual(c.mant.ram[12] >> 32 & 0xFF, 0x01)                 # format 9: the job's OP, not CMD $43
        self.assertEqual(c.exp.ram[12] & 0xF, 3)                            # and the job's FMT
        self.assertTrue(c.status & usim.ST_BUSY)                            # the command still waits
        c.run(lambda k: not k.status & usim.ST_BUSY, 100)
        self.assertEqual((c.mant.ram[6], c.exp.ram[6]), (0x8000000000, 1))  # then it runs with its REGSEL

    def assemble_with_kernel(self, body):
        src = pathlib.Path(self.tmp.name) / "k.uc"
        src.write_text(textwrap.dedent("""
            .bank 0
            .include "{kernel}"
            .context scalar
        mov:    a=s b=d mi=RAMF,OR,ZA ei=RAMF,OR,ZA sgn=COPY seq=CRTN host=DONE
            .map $43 mov
            .context any
        """).format(kernel=KERNEL) + textwrap.dedent(body))
        return uasm.assemble(src, crom=False)

    def test_usim_a_vmem_write_in_format_8_writes_bytes_4_to_7_alone(self):
        # format 8, INT32HI, is bytes 4-7 of a slot (a four-byte element's 4 bytes); 9 and 13-15 write nothing
        # (in four-byte elements, the high one; and, R41-3, the low one, where format 8's value bytes go to bytes
        # 0-3). The raw formats, 11 and 12, are usim_raw_formats_roundtrip's
        for fmt in (8, 9, 13, 14, 15):
            for packed, half in ((False, None), (True, 1), (True, 0)):
                with self.subTest(fmt=fmt, packed=packed, half=half):
                    r = self.assemble_with_kernel(f"""
                        jw:     dsrc=IMM imm={fmt} mi=NOP,OR,DZ vmem=LDFMT
                                a=R13 mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD host=ENDEL
                                seq=CJP next=idle host=JOBEND
                            .mapjob $01 jw
                    """)
                    c = usim.Card(r.mc)
                    c.mant.ram[13], c.exp.ram[13], c.signs[13] = 0x12345678, 40, 0
                    c.vmem[8:16] = bytes(range(0xE0, 0xE8))
                    d = (2 + half, 1) if packed else (1, 1)           # slot 1, or one of its halves
                    self.assertTrue(c.submit_job(0x01, 1, d=d, widths=W4 if packed else 0))
                    c.run(lambda k: k.job is None, 100)
                    want = bytes(range(0xE0, 0xE8))
                    if fmt == 8:
                        at = 0 if half == 0 else 4
                        want = want[:at] + (0x12345678).to_bytes(4, "little") + want[at + 4:]
                    self.assertEqual(bytes(c.vmem[8:16]), want)

    RD8 = """
        jr:     dsrc=IMM imm=8 mi=NOP,OR,DZ vmem=LDFMT
                vmem=RDA
                dsrc=VMEM b=R13 mi=RAMF,OR,DZ ei=RAMF,OR,DZ sgn=XBAR
                a=R13 mi=NOP,OR,ZA ei=NOP,OR,ZA vmem=WRD host=ENDEL
                seq=CJP next=idle host=JOBEND
            .mapjob $01 jr
    """

    def test_usim_a_packed_vmem_read_in_format_8_reads_the_half(self):
        # ooap issue 40: under PACKED, a format-8 (INT32HI) read takes the half's 4 bytes into the latch's bytes 4-7,
        # where format 8 reads its value, so each half holding an INT32 reads as that INT32, as format 4 would read it
        r = self.assemble_with_kernel(self.RD8)
        lo, hi = struct.pack("<i", 1234567), struct.pack("<i", -7654321)
        for half, value in ((0, lo), (1, hi)):
            with self.subTest(half=half):
                c = usim.Card(r.mc)
                c.vmem[0:8] = lo + hi
                c.vmem[8:16] = bytes(range(0xE0, 0xE8))
                # read slot 0's half into R13 and write it to the same half of slot 1, both in format 8
                self.assertTrue(c.submit_job(0x01, 1, a=(half, 1), d=(2 + half, 1), widths=W4))
                c.run(lambda k: k.job is None, 100)
                self.assertEqual((c.mant.ram[13], c.exp.ram[13], c.signs[13]), usim.unpack(4, value))
                kept = bytes(range(0xE0, 0xE8))
                self.assertEqual(bytes(c.vmem[8:16]), value + kept[4:] if half == 0 else kept[:4] + value)
                # the element written in format 8 reads back in format 8 as the same value
                self.assertTrue(c.submit_job(0x01, 1, a=(2 + half, 1), d=(4, 1), widths=W4))
                c.run(lambda k: k.job is None, 100)
                self.assertEqual((c.mant.ram[13], c.exp.ram[13], c.signs[13]), usim.unpack(4, value))
        # without PACKED a format-8 read still takes the slot's bytes 4-7
        c = usim.Card(r.mc)
        c.vmem[0:8] = lo + hi
        self.assertTrue(c.submit_job(0x01, 1, a=(0, 1), d=(1, 1)))
        c.run(lambda k: k.job is None, 100)
        self.assertEqual((c.mant.ram[13], c.exp.ram[13], c.signs[13]), usim.unpack(4, hi))

    def test_usim_a_jobs_exception_before_a_written_command_is_served_stays_the_jobs(self):
        # a job raises OPERR after the host has written CMD but before the card serves it: the exception is the
        # job's, in its REPLY, and the command's ERRCODE stays 0
        r = self.assemble_with_kernel("""
            jx:     dsrc=ZERO mi=NOP,OR,DZ
            mid:    dsrc=IMM imm=8 mi=NOP,OR,DZ host=ERR
                    host=ENDEL
                    seq=CJP next=idle host=JOBEND
                .mapjob $01 jx
        """)
        c = usim.Card(r.mc)
        self.assertTrue(c.submit_job(0x01, 1))
        c.run(lambda k: k.upc == r.symbols["mid"], 100)
        c.command(0x43, regsel=0x10)                                       # FMOV R1 <- R0
        c.run(lambda k: k.job is None, 100)
        self.assertEqual(c.replies, [(0x01, 0x43, 1, 0)])                  # OPERR at element 0
        self.assertEqual((c.errcode, c.status & usim.ST_ERR), (0, 0))
        c.run(lambda k: not k.status & usim.ST_BUSY, 100)
        self.assertEqual((c.errcode, c.status & usim.ST_ERR), (0, 0))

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

    def test_the_aligner_sticky_and_the_lzc(self):
        nop_a = uw.slice_i("NOP", "OR", "ZA")
        to = uw.slice_i("RAMF", "OR", "DZ")
        words = [uw.encode({"A": 1, "MI": nop_a}),
                 uw.encode({"DSRC": uw.DSRC["ALIGN"], "ALIGN": uw.ALIGN["RIMM"], "NEXT": 16, "B": 2, "MI": to}),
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
        self.assertTrue(c.submit_job(0x01, 3, a=(2 * 100 + 1, 2), d=(2 * 200 + 1, 1), widths=W4, fmt=exact.MBF32))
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
        # the job's arguments, as format 9 gave them: FLAGS, WIDTHS, SCALAR, FMT, OP; FMT and the mode
        self.assertEqual((c.mant.ram[14], c.exp.ram[14]), (0x0106050000, exact.MBF32 | 0x90))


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

    def run_files(self, paths):
        import make_fw
        image = make_fw.build(1)[0]
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path.relative_to(ROOT).as_posix()):
                n, failures, skipped = usim.run_vectors(image, path)
                self.assertEqual((failures[:3], skipped), ([], 0))
                self.assertTrue(n)

    def test_usim_fx_vectors(self):
        # guards: the microcode's FixedMul, FixedDiv or FixedRecip differing from the reference on any vector,
        # edges included
        self.run_files(FX_VECTORS)

    def test_usim_float_vectors_new_datapath(self):
        # guards: FADD, FSUB, FMUL, FDIV or FSQRT differing from the reference after the move to the barrel shifter
        # and the one-cycle multiplier
        self.run_files(FLOAT_VECTORS)

    def test_usim_int_job_vectors(self):
        # guards: any of these operations differing from the reference, bit for bit, in element order: the REPLY
        # (status, elements done, the first exception's element), R0-R7 after, and every handle's bytes. Run through
        # the Card's front end and ENDEL, so the VCOMPRESS and VEXPAND records over ROWS >= 2 hold the units that
        # run their rows by their own steps (D's, A's) to ref's packed addresses (ooap issue 66, item 1)
        import make_fw
        image = make_fw.build(1)[0]
        rows = set()
        for path in JOB_VECTORS:
            with self.subTest(path.relative_to(ROOT).as_posix()):
                lanes = path.name.split("-")[0] in JOB_FLOAT_LANES
                failures, n = [], 0
                for k, rec in enumerate(usim.read_vectors(path)):
                    jj = J.Job.unpack(rec["args"])
                    if rec["status"] in usim.FRONT_END_REFUSALS or (lanes and jj.fmt in J.INTEGER):
                        continue
                    got = usim.run_job_record(usim.Card(image), rec)
                    want = (rec["status"], rec["done"], rec["first"], [bytes(r) for r in rec["regs_after"]],
                            [bytes(a) for _, _, a in rec["handles"]])
                    n += 1
                    if jj.rows > 1:
                        rows.add(jj.op)
                    if got != want:
                        failures.append((k, usim._show(got), usim._show(want)))
                self.assertEqual(failures[:3], [])
                self.assertTrue(n)
        self.assertLessEqual({J.VCOMPRESS, J.VEXPAND}, rows)

    def test_usim_float_register_source(self):
        # guards: a register-source FADD, FSUB, FMUL, FDIV or FSQRT ($48-$4B, $4D: src is R[s], CMD's bit 6)
        # differing from ref.exact, or changing R[s]; SRCR is a path of its own beside SRC's OPBUF load (ooap
        # issue 62). The float vectors' operands, formats and modes, each record twice: A in R[d] and B in R[s]
        # with d != s, then A in both (d == s).
        import make_fw
        image = make_fw.build(1)[0]

        def go(card, cmd, regsel, fmt, opbuf=bytes(8)):
            self.assertIsNotNone(card.scalar(cmd, regsel=regsel, fmt=fmt, opbuf=opbuf), hex(cmd))
            return card.errcode

        for path in FLOAT_VECTORS:
            with self.subTest(path.relative_to(ROOT).as_posix()):
                failures, n = [], 0
                for k, rec in enumerate(usim.read_vectors(path)):
                    op, mode, fmt, rfmt = rec["op"], rec["mode"], rec["fmt"], rec["result_fmt"]
                    d, s = k % 8, (k + 3) % 8
                    for b, src in ((rec["b"], s), (rec["a"], d)):
                        card = usim.Card(image)
                        card.control = 0x02 | mode
                        err = go(card, 0x01, d << 4, fmt, rec["a"])       # src's load: ref.exact counts it
                        if src != d:
                            err = go(card, 0x01, src << 4, fmt, b)        # and not A's
                        before = (card.mant.ram[src], card.exp.ram[src], card.signs[src])
                        err |= go(card, op | 0x40, (d << 4) | src, fmt)
                        after = (card.mant.ram[src], card.exp.ram[src], card.signs[src])
                        err |= go(card, 0x02, d, rfmt)
                        want, _, want_err, _ = exact.run(op, mode, fmt, rec["a"], b, rfmt)
                        got = (bytes(card.opbuf), err, after if src != d else before)
                        n += 1
                        if got != (want, want_err, before):
                            failures.append((k, src == d, got, (want, want_err, before)))
                self.assertEqual(failures[:3], [])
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

    def test_usim_the_trace_counts_cycles_from_0_at_power_on(self):
        # ooap issue 42: docs/trace.md's cycle is 0 at power-on, so after a FWRESTART (power_on again) the same
        # command traces as it did the first time, cycle numbers and all, not carrying on the earlier count
        t = io.StringIO()
        card = usim.Card(self.image, t)
        card.scalar(0x00)
        first = t.getvalue()
        card.power_on(self.image)
        card.scalar(0x00)
        self.assertEqual(t.getvalue(), first + first)

    def test_badop_noucode_and_the_job_entry(self):
        card = usim.Card(self.image)
        for cmd, err in ((0x06, 0x10), (0x80, 0x10), (0x18, 0x40), (0x43, 0x40)):
            self.assertIsNotNone(card.scalar(cmd))
            self.assertEqual((card.errcode, card.status & usim.ST_ERR), (err, usim.ST_ERR), hex(cmd))
        self.assertIsNotNone(card.scalar(0x00))
        self.assertEqual((card.errcode, card.status & usim.ST_ERR), (0, 0))
        self.assertTrue(card.submit_job(0x7F, 5))
        card.run(lambda c: c.job is None, 1000)
        self.assertFalse(card.submit_job(0x10, 5))
        self.assertEqual(card.replies, [(0x7F, 0, 5, usim.NO_EXCEPTION), (0x10, 0x45, 0, usim.NO_EXCEPTION)])
        self.assertEqual(card.status & (usim.ST_JOBS | usim.ST_IDLE), usim.ST_IDLE)


# -- overlays (ooap issue 29): UCLOAD through the front end's model, overlay ops, LDPTR -------------------------------

EXAMPLE = UCODE / "examples" / "example.uc"
INT32 = 4
W4 = 0b010101           # JOB's WIDTHS: four-byte elements for A, B and D (0.3's PACKED layout)


def i32(xs):
    return b"".join(struct.pack("<i", x) + bytes(4) for x in xs)


def from_i32(b):
    return [struct.unpack_from("<i", b, 8 * i)[0] for i in range(len(b) // 8)]


def job(op, count, a=0, aoff=0, b=0, boff=0, d=0, doff=0, stra=1, strb=1, strd=1, flags=0, scalar=0, param=0,
        fmt=INT32, reserved=0, widths=0):
    """JOB's 44 bytes (contracts/host.md, "JOB"), as ref.jobs packs them."""
    return J.Job(op, flags, count, a, aoff, b, boff, d, doff, stra, strb, strd, scalar, param, fmt, widths,
                 reserved=reserved).pack()


def ucload(length, bank=1, flags=0, reserved=0):
    return struct.pack("<BBHI", bank, flags, reserved, length)


def load(card, data, chunks=1):
    """UCLOAD through the ring, the file's bytes in `chunks` writes; returns the XFERDONE."""
    card.post(usim.UCLOAD_CMD, ucload(len(data)))
    card.service()
    step = -(-len(data) // chunks)
    for i in range(0, len(data), step):
        card.write_data(data[i:i + step])
    return card.events[-1]


def overlay_source(tmp, text):
    p = pathlib.Path(tmp) / "o.uc"
    p.write_text(".bank 1\n.context job\n" + f'.include "{UCODE}/names.uc"\n' + textwrap.dedent(text))
    return p


@unittest.skipUnless(HAVE_MPMATH, "no mpmath")
class Overlays(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import make_fw
        cls.image, r0, _ = make_fw.build(1)
        cls.idle = r0.symbols["idle"]
        cls.calls = {c.name: c for c in r0.calls}
        cls.example = uasm.assemble(EXAMPLE, calls=cls.calls)
        cls.data = mcfile.pack_mc(cls.example.mc)

    def card(self, data=None):
        c = usim.Card(self.image)
        if data is not None:
            self.assertEqual(load(c, data), ("XFERDONE", 0, len(data), 0))
        return c

    def assemble(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            return mcfile.pack_mc(uasm.assemble(overlay_source(tmp, text), calls=self.calls).mc)

    TABLE = [-50, -3, 0, 7, 19, 40, 1000]
    KEYS = [19, -50, 1000, 5, -51, 2000, 0]

    def bsearch(self, c, keys=None):
        keys = keys or self.KEYS
        c.mem_alloc(1, len(self.TABLE) + 1)
        c.mem_write(1, i32([len(self.TABLE)] + self.TABLE))
        c.mem_alloc(2, len(keys))
        c.mem_write(2, i32(keys))
        c.mem_alloc(3, len(keys))
        return job(0x80, len(keys), a=2, b=1, strb=0, d=3)

    def want(self, keys=None):
        return [self.TABLE.index(k) if k in self.TABLE else -1 for k in keys or self.KEYS]

    def test_an_example_overlay_runs_under_usim(self):
        c = self.card(self.data)
        c.post(usim.JOB_CMD, self.bsearch(c))
        c.service()
        self.assertEqual(c.replies, [(0x80, 0, len(self.KEYS), usim.NO_EXCEPTION)])
        self.assertEqual(from_i32(c.mem_read(3)), self.want())
        xs, ys = [1, -5, 2 ** 31 - 1, -2 ** 31, 123456789, 0], [2, 5, 1, -1, -987654321, 0]
        for h, v in ((4, xs), (5, ys), (6, [0] * 6)):
            c.mem_alloc(h, 6)
            c.mem_write(h, i32(v))
        c.post(usim.JOB_CMD, job(0x81, 6, a=4, b=5, d=6))
        c.service()
        # exact; past INT32's range saturated, with the first such element's OPERR
        self.assertEqual(from_i32(c.mem_read(6)), [3, 0, 2 ** 31 - 1, -2 ** 31, 123456789 - 987654321, 0])
        self.assertEqual(c.replies[-1], (0x81, 0x43, 6, 2))

    def test_an_overlay_op_serves_a_scalar_command_at_jnext(self):
        c = self.card(self.data)
        keys = self.KEYS * 4
        rec = J.Job.unpack(self.bsearch(c, keys))
        status, ((a, b, d), bounds, _) = c.overlay_job_check(rec)
        self.assertIsNone(status)
        self.assertTrue(c.submit_job(0x80, len(keys), a, b, d, fmt=INT32, bounds=bounds))
        c.run(lambda k: k.job.done == 3, 20000)
        r3 = exact.encode(exact.MBF40, Fraction(-1234567, 256))
        c.command(0x01, regsel=0x30, fmt=exact.MBF40, opbuf=r3)
        c.run(lambda k: not k.status & usim.ST_BUSY, 20000)
        self.assertIsNotNone(c.job, "served at a jnext, before the job's end")
        self.assertLess(c.job.done, len(keys))
        c.run(lambda k: k.job is None, 1 << 20)
        self.assertEqual(c.replies[-1], (0x80, 0, len(keys), usim.NO_EXCEPTION))
        self.assertEqual(from_i32(c.mem_read(3)), self.want(keys))          # the walk's state kept across it
        self.assertEqual((c.mant.ram[3], usim.sext(c.exp.ram[3], 12), c.signs[3]), usim.unpack(exact.MBF40, r3))

    def test_fst_served_at_jnext_from_the_deepest_allowed_call_returns(self):
        # D = A through fldv and fstv, with jnext called from a subroutine: 1 + 1 + jnext's 3, the stack's 5
        deep = self.assemble("""
            op:     seq=CJS next=jargs
            loop:   seq=CJS next=fldv
                    seq=CJS next=fstv
                    host=ENDEL
                    seq=CJS next=step
                    seq=CJP cond=CZERO next=jend
                    seq=CJP next=loop
            step:   seq=CJS next=jnext
                    seq=CRTN
            .mapjob $80 op
        """)
        c = self.card(deep)
        xs = list(range(-6, 6))
        c.mem_alloc(1, len(xs))
        c.mem_write(1, i32(xs))
        c.mem_alloc(2, len(xs))
        status, ((a, b, d), bounds, _) = c.overlay_job_check(J.Job.unpack(job(0x80, len(xs), a=1, d=2)))
        c.submit_job(0x80, len(xs), a, b, d, fmt=INT32, bounds=bounds)
        c.run(lambda k: k.job.done == 2, 20000)
        c.mant.ram[5], c.exp.ram[5], c.signs[5] = 300 << 31, 9, 0              # 300: past INT8's range
        c.command(0x02, regsel=0x05, fmt=exact.INT8, opbuf=bytes(8))           # FST's deepest path: toint, denorm
        c.run(lambda k: not k.status & usim.ST_BUSY, 20000)
        self.assertIsNotNone(c.job)
        self.assertEqual((c.opbuf[0], c.errcode), (127, 0x08))                 # saturated, OPERR
        c.run(lambda k: k.job is None, 1 << 20)
        self.assertEqual(c.replies[-1], (0x80, 0, len(xs), usim.NO_EXCEPTION))
        self.assertEqual(from_i32(c.mem_read(2)), xs)
        self.assertEqual(c.upc, self.idle)                                      # back in the idle loop

    def test_a_new_overlay_takes_away_the_old_ops(self):
        c = self.card(self.data)
        only = self.assemble("op: seq=CJP next=jend\n.mapjob $81 op\n")
        self.assertEqual(load(c, only)[1], 0)
        c.mem_alloc(1, 1)
        c.post(usim.JOB_CMD, job(0x80, 1, a=1, d=1))
        c.post(usim.JOB_CMD, job(0x81, 1, a=1, d=1))
        c.service()
        self.assertEqual([r[:2] for r in c.replies], [(0x80, usim.E_NOUCODE), (0x81, 0)])

    def test_ucload_reports_why_it_refused(self):
        good = bytearray(self.data)

        def fixed(b):
            b = bytearray(b)
            b[-4:] = struct.pack("<I", mcfile.crc32(bytes(b[:-4])))
            return bytes(b)

        cases = {mcfile.R_MAGIC: fixed(b"OOAPMX" + good[6:]), mcfile.R_VERSION: fixed(good[:6] + b"\x03" + good[7:]),
                 mcfile.R_BANK: fixed(good[:7] + b"\x00" + good[8:]),
                 mcfile.R_LENGTHS: fixed(good[:9] + b"\x0B" + good[10:]),
                 mcfile.R_CRC: bytes(good[:-1]) + bytes([good[-1] ^ 1])}
        entries = 48 + 9 * len(self.example.mc.words)
        cases[mcfile.R_ENTRIES] = fixed(good[:entries] + struct.pack("<H", 0x17F) + good[entries + 2:])
        cases[mcfile.R_NEEDS] = fixed(good[:28] + struct.pack("<I", 0x3) + good[32:])
        cases[mcfile.R_CALLS] = fixed(good[:24] + struct.pack("<H", len(self.calls) + 1) + good[26:])  # bank 0's + 1
        for reason, data in cases.items():
            c = self.card(self.data)
            status = mcfile.E_UCNEED if reason in (mcfile.R_NEEDS, mcfile.R_CALLS) else mcfile.E_DATA
            self.assertEqual(load(c, data), ("XFERDONE", status, len(data), reason), reason)
            self.assertEqual(c.store.ovinfo, bytes(8) + b" " * 8)
        # at the command: +0 not 1, a reserved bit, a length outside 69-38,400: E_PARAM, and nothing changes
        for args in (ucload(len(good), bank=0), ucload(len(good), bank=2), ucload(len(good), flags=0x02),
                     ucload(len(good), reserved=1), ucload(68), ucload(38401), ucload(5, flags=1)):
            c = self.card(self.data)
            before = c.store.ovinfo
            c.post(usim.UCLOAD_CMD, args)
            c.service()
            self.assertEqual((c.events[-1], c.xfer, c.store.ovinfo), (("REPLY", 0x30, mcfile.E_PARAM), None, before))
        c = self.card()
        self.assertEqual(load(c, bytes(69)), ("XFERDONE", mcfile.E_DATA, 69, mcfile.R_MAGIC))   # the least it takes

    def test_ucload_empty_clears_bank_1_and_ovinfo(self):
        c = self.card(self.data)
        self.assertEqual(c.store.ovinfo[0], 1)
        c.post(usim.UCLOAD_CMD, ucload(0, flags=mcfile.U_EMPTY))
        c.post(usim.JOB_CMD, job(0x80, 1))
        c.service()
        self.assertEqual(c.events[-1], ("REPLY", 0x30, 0))
        self.assertIsNone(c.xfer)
        self.assertEqual(c.store.ovinfo, bytes(8) + b" " * 8)
        self.assertEqual(c.store.cstore[0x1000:], [0] * 4096)
        self.assertEqual(c.replies, [(0x80, usim.E_NOUCODE, 0, usim.NO_EXCEPTION)])

    def test_ovinfo_names_the_loaded_overlay(self):
        c = self.card(self.data)
        self.assertEqual(c.store.ovinfo, bytes([1, 1]) + struct.pack("<H", self.example.mc.calls) + self.data[-4:]
                         + b"EXAMPLE ")

    def test_a_reset_keeps_the_overlay_and_fwrestart_empties_it(self):
        c = self.card(self.data)
        c.dp_reset()
        c.reset()                                               # CONTROL's RESET too
        self.assertEqual(c.store.ovinfo[4:], self.data[-4:] + b"EXAMPLE ")
        c.post(usim.JOB_CMD, self.bsearch(c))
        c.service()
        self.assertEqual(from_i32(c.mem_read(3)), self.want())
        c.fwrestart()
        self.assertEqual(c.store.ovinfo, bytes(8) + b" " * 8)
        self.assertEqual(c.store.cstore[0x1000:], [0] * 4096)
        c.post(usim.JOB_CMD, job(0x80, 1))
        c.service()
        self.assertEqual(c.replies[-1][:2], (0x80, usim.E_NOUCODE))

    def test_ucload_aborted_or_reset_mid_transfer_leaves_bank_1_empty(self):
        for how in ("xabort", "dp_reset"):
            c = self.card(self.data)
            c.post(usim.UCLOAD_CMD, ucload(len(self.data)))
            c.service()
            c.write_data(self.data[:len(self.data) // 2])
            getattr(c, how)()
            self.assertIsNone(c.xfer)
            self.assertEqual(c.store.cstore[0x1000:], [0] * 4096, how)
            self.assertTrue(all(c.store.mapping[i] == mcfile.NO_ROUTINE for i in mcfile.OVERLAY_MAP), how)
            self.assertEqual(c.store.ovinfo, bytes(8) + b" " * 8, how)
            if how == "xabort":
                self.assertEqual(c.events[-1], ("XFERDONE", mcfile.E_ABORTED, len(self.data) // 2, 0))

    def test_a_job_behind_ucload_waits_for_its_xferdone(self):
        c = self.card()
        jobrec = self.bsearch(c)
        c.post(usim.UCLOAD_CMD, ucload(len(self.data)))
        c.post(usim.JOB_CMD, jobrec)
        c.service()
        c.write_data(self.data[:-100])          # every word in, the entries and the CRC still to come
        c.service()
        self.assertEqual(c.replies, [], "the JOB ran while the transfer was open")
        self.assertEqual(c.ring[0][0], usim.JOB_CMD)
        c.write_data(self.data[-100:])
        self.assertEqual(c.events[-1][:2], ("XFERDONE", 0))
        c.service()
        self.assertEqual(c.replies, [(0x80, 0, len(self.KEYS), usim.NO_EXCEPTION)])
        self.assertEqual(from_i32(c.mem_read(3)), self.want())

    def test_a_stale_overlay_runs_on_a_moved_bank_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            moved = pathlib.Path(tmp)
            for f in UCODE.glob("*.uc"):
                text = f.read_text().replace(".org $100", ".org $180").replace(".org $300", ".org $400")
                (moved / f.name).write_text(text)
            r1 = uasm.assemble(moved / "bank0.uc", crom=False)
        r0 = uasm.assemble(UCODE / "bank0.uc", crom=False)
        self.assertNotEqual(r0.symbols["norm"], r1.symbols["norm"])
        self.assertNotEqual(r0.symbols["fstv"], r1.symbols["fstv"])
        self.assertEqual([(c.name, c.addr) for c in r0.calls], [(c.name, c.addr) for c in r1.calls])
        for bank0 in (self.image, r1.mc):
            c = usim.Card(bank0)
            self.assertEqual(load(c, self.data)[1], 0)         # built against the first bank 0's calls.sym
            for h, v in ((4, [7, -9]), (5, [8, 2]), (6, [0, 0])):
                c.mem_alloc(h, 2)
                c.mem_write(h, i32(v))
            c.post(usim.JOB_CMD, job(0x81, 2, a=4, b=5, d=6))
            c.post(usim.JOB_CMD, self.bsearch(c))
            c.service()
            self.assertEqual(from_i32(c.mem_read(6)), [15, -7])
            self.assertEqual(from_i32(c.mem_read(3)), self.want())

    def test_overlay_op_front_end_checks(self):
        c = self.card(self.data)
        c.mem_alloc(1, 4)
        c.mem_alloc(2, 4)
        cases = [(job(0x80, 4, a=1, aoff=1, d=2), mcfile.E_RANGE),            # a run past its handle's end
                 (job(0x80, 1, a=1, aoff=4, d=2), mcfile.E_RANGE),            # a first element past it
                 (job(0x80, 3, a=1, aoff=0, stra=-1, d=2), mcfile.E_RANGE),   # backwards, before its start
                 (job(0x80, 1, a=9, d=2), mcfile.E_HANDLE),
                 (job(0x80, 1, a=1, d=2, reserved=1), usim.E_BADJOB),
                 (job(0x80, 0, a=1, d=2), usim.E_BADJOB),
                 (job(0x80, 1, a=1, d=2, scalar=8), usim.E_BADJOB),
                 (job(0x80, 1, a=1, d=2, fmt=8), usim.E_BADJOB),
                 (job(0x80, 1, a=1, d=2, fmt=7, widths=0b010101), usim.E_BADJOB),   # 4-byte elements, MBF64's 8
                 (job(0x80, 1, a=1, d=2, widths=0x40), usim.E_BADJOB),         # a reserved WIDTHS bit
                 (job(0x90, 1, a=1, d=2), usim.E_NOUCODE)]
        for rec, status in cases:
            c.post(usim.JOB_CMD, rec)
        c.service()
        self.assertEqual([r[1:3] for r in c.replies], [(s, 0) for _, s in cases])
        c.replies.clear()
        c.post(usim.JOB_CMD, job(0x81, 4, a=1, b=1, d=2))         # the whole handle: runs
        c.post(usim.JOB_CMD, job(0x81, 4, a=1, aoff=3, stra=-1, b=1, d=2))
        c.service()
        self.assertEqual([r[1] for r in c.replies], [0, 0])

    NEW_CALLS = ["fxmul", "fxdiv", "imul", "idiv", "ildv", "istv", "icmp", "jargs2"]   # contracts/firmware.md's

    def test_calls_new_entries_job_safe(self):
        # The call table's entries 13-20 (ooap issue 46, step 4), each called from an overlay's job under usim on
        # inputs that take its branches (the divides' saturations, OPERR and DZ; signed and unsigned; each width).
        # Watched word by word as it runs, not from uasm's own walk: no word reached ends or writes a scalar
        # command (HOST DONE, TEXT or OPBUF), OPBUF, TEXT and STATUS's DONE are as they were, the job replies, and
        # the stack goes no deeper below the overlay's call than contracts/calls.sym, the frozen table, says.
        self.assertEqual([c.name for c in sorted(self.calls.values(), key=lambda c: c.index)][13:], self.NEW_CALLS)
        frozen = uasm.read_calls(ROOT / "contracts" / "calls.sym")
        lo, hi, edge = -2 ** 31, 2 ** 31 - 1, 65536
        pairs = [(7, 2), (-7, 2), (7, -2), (0, 0), (-5, 0), (5, 0), (lo, 1), (lo, -1), (lo, edge - 1),
                 (lo, -edge), (lo, edge), (lo, -edge - 1), (lo, lo), (5, lo), (hi, 1), (1 << 20, 3), (123, 456)]
        flags = (0, 0x08, 0x10, 0x18)                                    # none, SAT, UNSIGNED, both
        scalar = (uw.HOST["DONE"], uw.HOST["TEXT"], uw.HOST["OPBUF"])
        for name in self.NEW_CALLS:
            pre = "seq=CJS next=jargs2" if name == "jargs2" else ""
            ops = self.assemble(f"""
                op:     seq=CJS next=jargs
                        {pre}
                        seq=CJS next={name}
                        host=ENDEL
                        seq=CJP next=jend
                .mapjob $80 op
            """)
            for (x, y), fl, code in ((p, f, w) for p in pairs for f in flags for w in (3, 2, 1, 0)):
                if code and name not in ("ildv", "istv"):
                    continue                                             # the widths are the raw loads' alone
                with self.subTest(name=name, x=x, y=y, flags=fl, width=code):
                    c = self.card(ops)
                    c.mem_alloc(1, 2)
                    c.mem_write(1, struct.pack("<ii", x, y))
                    c.opbuf[:] = b"OPBUF ok"
                    c.text[:] = bytes(range(len(c.text)))
                    opbuf, text = bytes(c.opbuf), bytes(c.text)
                    c.mant.ram[9], c.mant.ram[10] = (x & 0xFFFFFFFF) << 8, (y & 0xFFFFFFFF) << 8
                    widths = code | code << 2 | code << 4
                    self.assertTrue(c.submit_job(0x80, 1, (0, 1), (0, 1), (1, 1), flags=fl, fmt=INT32,
                                                 widths=widths, param=0xBEEF))
                    deepest, reached = 0, set()
                    while c.job is not None and c.cycle < 10000:
                        f = uw.decode(c.store.cstore[c.upc])
                        if (f["HOST"] & 7) in scalar:
                            reached.add(c.upc)
                        c.step()
                        deepest = max(deepest, len(c.seq.stack))
                    self.assertIsNone(c.job, "the job never replied")
                    self.assertEqual(reached, set(), "a word that ends or writes a scalar command")
                    self.assertEqual((bytes(c.opbuf), bytes(c.text), c.status & usim.ST_DONE), (opbuf, text, 0))
                    self.assertLessEqual(deepest - 1, frozen[name].depth)    # less the overlay's own call

    def test_usim_call_entries_answers(self):
        # The call table's integer entries' answers (ooap issue 55): imul, idiv, icmp, ildv, istv and jargs2, each
        # called from an overlay's job under usim, against a model written from contracts/firmware.md's table (and
        # host.md's "Integer arithmetic"), not from the microcode: the edges (INT32_MIN, ±1, 0, ±65,536, the
        # overflow lines) and a seeded random set, signed and unsigned, with and without SAT; ildv and istv at each
        # pair of widths. fxmul and fxdiv get step 6's vectors.
        m32, lo, hi = 0xFFFFFFFF, -2 ** 31, 2 ** 31 - 1
        sat, uns = 0x08, 0x10                                            # JOB's FLAGS
        e_ovf, e_dz = 0x40, 0x42
        edges = [0, 1, -1, 2, -2, 3, -7, 0x7FFF, 0x8000, -0x8000, 46340, 46341, -46341, 65535, 65536, 65537,
                 -65535, -65536, -65537, 0x12345678, -0x12345678, lo, lo + 1, hi, hi - 1]
        rnd = random.Random(55)
        pairs = [(x, y) for x in edges for y in edges]
        for _ in range(200):
            x = rnd.randint(lo, hi)
            pairs.append((x, rnd.choice((rnd.randint(lo, hi), rnd.randint(-70000, 70000), rnd.randint(-9, 9)))))

        def card(body):
            with tempfile.TemporaryDirectory() as tmp:
                r = uasm.assemble(overlay_source(tmp, "op:  seq=CJS next=jargs\n" + textwrap.dedent(body)
                                                 + "     host=ENDEL\n     seq=CJP next=jend\n.mapjob $80 op\n"),
                                  calls=self.calls)
            return self.card(mcfile.pack_mc(r.mc)), r.symbols

        def run(c, x, y, flags, **job):
            c.replies.clear()
            c.mant.ram[9], c.mant.ram[10] = (x & m32) << 8, (y & m32) << 8
            c.submit_job(0x80, job.pop("count", 1), flags=flags, fmt=INT32, **job)
            c.run(lambda k: k.job is None, 20000)
            self.assertIsNone(c.job, "the job never replied")
            ((_, status, _, _),) = c.replies
            return c.mant.ram[9], c.mant.ram[11], status

        def quotient(a, b):                                              # truncated toward zero, as C
            q = abs(a) // abs(b)
            return -q if (a < 0) != (b < 0) else q

        imul, _ = card("     seq=CJS next=imul\n")
        idiv, _ = card("     seq=CJS next=idiv\n")
        # icmp's answer is its flags: the overlay turns Z, N and C into RW's bits 0, 1 and 2
        icmp, _ = card("""
                 seq=CJS next=icmp
                 dsrc=IMM imm=0 b=RW mi=RAMF,OR,DZ
                 seq=CJP cond=Z next=z
                 seq=CJP next=tn
            z:   dsrc=IMM imm=1 a=RW b=RW mi=RAMF,OR,DA
            tn:  seq=CJP cond=N next=n
                 seq=CJP next=tc
            n:   dsrc=IMM imm=2 a=RW b=RW mi=RAMF,OR,DA
            tc:  seq=CJP cond=C next=c
                 seq=CJP next=out
            c:   dsrc=IMM imm=4 a=RW b=RW mi=RAMF,OR,DA
            out: seq=CONT
        """)
        for x, y in pairs:
            for fl in (0, sat, uns, sat | uns):
                u = bool(fl & uns)
                with self.subTest(entry="imul", x=x, y=y, flags=fl):
                    p = (x & m32) * (y & m32) if u else x * y
                    self.assertEqual(run(imul, x, y, fl), ((p & m32) << 8, (p >> 32 & m32) << 8, 0))
                with self.subTest(entry="idiv", x=x, y=y, flags=fl):
                    a, b = (x & m32, y & m32) if u else (x, y)
                    if b == 0:
                        q, st = (0 if a == 0 else m32 if u else lo if a < 0 else hi), e_dz
                    else:
                        q, st = quotient(a, b), 0
                        if q == 2 ** 31 and not u:                       # INT32_MIN ÷ −1
                            q, st = (hi, e_ovf) if fl & sat else (lo, 0)
                    w, _, status = run(idiv, x, y, fl)
                    self.assertEqual((w, status), ((q & m32) << 8, st))
            with self.subTest(entry="icmp", x=x, y=y):
                want = (x == y) | (x < y) << 1 | ((x & m32) >= (y & m32)) << 2
                self.assertEqual(run(icmp, x, y, 0)[0] & 7, want)

        # ildv then istv over six elements, A's width and D's each 1, 2, 4 bytes or a slot: D's elements show RW's
        # 32 bits (at width 4 or a slot) or their low bytes, and nothing else of D changes
        copy, _ = card("""
            lp:  seq=CJS next=ildv
                 seq=CJS next=istv
                 host=ENDEL
                 seq=CJS next=jnext
                 seq=CJP cond=CZERO next=jend
                 seq=CJP next=lp
        """)
        for ca, wa in enumerate(usim.WIDTH_BYTES):
            vals = [0, 1, -1, 2 ** (8 * min(wa, 4) - 1) - 1, -2 ** (8 * min(wa, 4) - 1), rnd.randint(lo, hi)]
            src = b"".join((v & m32).to_bytes(4, "little")[:wa].ljust(wa, b"\xA5") for v in vals)
            for cd, wd in enumerate(usim.WIDTH_BYTES):
                for fl in (0, uns):
                    with self.subTest(entry="ildv, istv", widths=(wa, wd), flags=fl):
                        copy.vmem[0:64] = src.ljust(64, b"\x5A")
                        copy.vmem[512:576] = b"\xEE" * 64
                        run(copy, 0, 0, fl, count=len(vals), a=(0, 1), d=(512 // wd, 1), widths=ca | cd << 4)
                        want = bytearray(b"\xEE" * 64)
                        for k in range(len(vals)):
                            v = int.from_bytes(src[k * wa:k * wa + min(wa, 4)], "little", signed=not fl)
                            want[k * wd:k * wd + min(wd, 4)] = (v & m32).to_bytes(4, "little")[:min(wd, 4)]
                        self.assertEqual(bytes(copy.vmem[512:576]).hex(), bytes(want).hex())

        # jargs2: PARAM in R13's bytes 0-1, ROWS in 2-3 and MODES in 4, the job's FMT in its exponent's bits 0-3
        # (docs/microword.md), and the format latch back at the job's FMT, as it returns
        j2, sym = card("     seq=CJS next=jargs2\nback: seq=CONT\n")
        for param, rows, modes in ((0xBEEF, 0x1234, 0b010001), (0x0001, 0, 0), (0xFFFF, 0xFFFF, 0b100000)):
            with self.subTest(entry="jargs2", param=param, rows=rows, modes=modes):
                j2.submit_job(0x80, 1, fmt=INT32, param=param, rows=rows, modes=modes, flags=sat)
                while j2.upc != sym["back"] and j2.cycle < 10 ** 6:
                    j2.step()
                self.assertEqual((j2.mant.ram[13], j2.exp.ram[13] & 0x0F, j2.fmt_latch),
                                 (param | rows << 16 | modes << 32, INT32, INT32))
                j2.run(lambda k: k.job is None, 20000)

    def test_an_overlay_unit_with_handle_0_starts_outside(self):
        # R30-1: B and D with handle 0 have no elements, so before any LDPTR they are outside: the write through D
        # is dropped (handle 1's slot 0 keeps its value) and the read through B gives 0, each with OPERR
        ops = self.assemble("""
            op:     seq=CJS next=jargs
                    dsrc=IMM imm=5 b=RW mi=RAMF,OR,DZ
                    a=RW mi=NOP,OR,ZA vmem=WRD
                    vmem=RDB
                    dsrc=VMEM b=RW mi=RAMF,OR,DZ
                    a=RW mi=NOP,OR,ZA vmem=WRA host=ENDEL
                    seq=CJP next=jend
            .mapjob $80 op
        """)
        for b, d, want in ((0, 0, (12345, [0], 0x43, 0)), (1, 1, (5, [5], 0, usim.NO_EXCEPTION))):
            with self.subTest(handles=(b, d)):
                c = self.card(ops)
                self.assertEqual(c.mem_alloc(1, 1), 0)                        # handle 1 at vector memory's slot 0
                c.mem_write(1, i32([12345]))
                c.mem_alloc(2, 1)
                c.mem_write(2, i32([999]))
                c.post(usim.JOB_CMD, job(0x80, 1, a=2, b=b, d=d))
                c.service()
                self.assertEqual((from_i32(c.mem_read(1))[0], from_i32(c.mem_read(2)), c.replies[-1][1],
                                  c.replies[-1][3]), want)


class LDPTR(unittest.TestCase):
    """LDPTR and the bounded address units (docs/microword.md, "VMEM"), word by word: a job whose B is a handle
    of 6 elements from slot 40, with R13 the Y that LDPTR takes."""

    def program(self, *words):
        return usim.Card(mcfile.MC(0, 0, [uw.encode(w) for w in words] + [0], [(0x101, 0)], b""))

    LD = {"A": 13, "MI": uw.slice_i("NOP", "OR", "ZA"), "VMEM": uw.VMEM["LDPTR"], "NEXT": 2}
    READ = ({"VMEM": uw.VMEM["RDB"]}, {"DSRC": uw.DSRC["VMEM"], "B": 14, "MI": uw.slice_i("RAMF", "OR", "DZ"),
                                       "EI": uw.slice_i("RAMF", "OR", "DZ"), "MSEL": uw.SGN["XBAR"]})
    WRITE = ({"A": 15, "MI": uw.slice_i("NOP", "OR", "ZA"), "VMEM": uw.VMEM["WRB"]},)

    def run_words(self, y, words, packed=False, stride=1, before=()):
        c = self.program(*before, self.LD, *words)
        per = 2 if packed else 1
        c.mant.ram[13] = y & usim.M_MASK
        c.mant.ram[15], c.exp.ram[15], c.signs[15] = 77, 40, 0
        for i in range(8 * per):                    # the handle's elements, and its neighbours: value 100 + i
            slot, half = divmod(38 * per + i, per)
            v = struct.pack("<i", 100 + i)
            c.vmem[8 * slot + 4 * half:8 * slot + 4 * half + (4 if packed else 8)] = v + (b"" if packed else bytes(4))
        c.submit_job(0x01, 1, b=(41 * per, stride), widths=W4 if packed else 0, fmt=INT32,
                     bounds=((0, 0), (40 * per, 6 * per), (0, 0)))
        c.fmt_latch = INT32                         # as the front end's JMAP sets it
        for _ in range(len(before) + 1 + len(words)):
            c.step()
        return c

    def value(self, c):
        return -c.mant.ram[14] if c.signs[14] else c.mant.ram[14]

    def test_ldptr_reads_the_record_it_names(self):
        for y in (0, 3, 4):
            c = self.run_words(y, self.READ)
            self.assertEqual((self.value(c), c.job.status), (100 + 3 + y, 0), y)   # the job's start, slot 41, + y
        c = self.run_words(-1, self.READ)
        self.assertEqual(self.value(c), 102)                                      # its handle's first element

    def test_ldptr_outside_the_handle_reads_0_writes_nothing_and_reports_operr(self):
        c = self.run_words(5, self.READ)
        self.assertEqual((self.value(c), c.job.status, c.job.first), (0, 0x43, 0))
        mem = bytes(self.run_words(0, ()).vmem)
        c = self.run_words(5, self.WRITE)
        self.assertEqual((bytes(c.vmem), c.job.status), (mem, 0x43))              # the neighbour slot 46 kept
        c = self.run_words(4, self.WRITE)
        self.assertEqual(struct.unpack_from("<i", c.vmem, 8 * 45)[0], 77)         # inside: written
        self.assertEqual(c.job.status, 0)
        # an LDPTR inside again clears it
        c = self.run_words(2, self.READ, before=({"A": 12, "MI": uw.slice_i("NOP", "OR", "ZA"),
                                                  "VMEM": uw.VMEM["LDPTR"], "NEXT": 2},))
        self.assertEqual(self.value(c), 105)

    def test_ldptr_edges(self):
        # Y against the handle: 6 elements (12 packed) from the job's start, the handle's second slot
        for packed in (False, True):
            per = 2 if packed else 1
            size = 6 * per
            start = per                             # the start's element in the handle
            for y, inside in ((-1 - start, False), (-start, True), (size - 1 - start, True), (size - start, False),
                              (2 ** 15, False), (2 ** 16 + 2, False), (2 ** 39 - 1, False), (-2 ** 39, False),
                              (2 ** 15 - start + 1, False), (2 ** 16 - start, False)):
                with self.subTest(packed=packed, y=y):
                    c = self.run_words(y, self.READ, packed=packed)
                    want = 100 + 2 * per + start + y if inside else 0
                    self.assertEqual((self.value(c), c.job.status), (want, 0 if inside else 0x43))
                    mem = bytes(self.run_words(0, (), packed=packed).vmem)
                    c = self.run_words(y, self.WRITE, packed=packed)
                    if inside:
                        self.assertNotEqual(bytes(c.vmem), mem)
                    else:
                        self.assertEqual((bytes(c.vmem), c.job.status), (mem, 0x43))
            # a negative stride: from the handle's first element a step back leaves it, and a read gives 0
            c = self.run_words(-start, ({"VMEM": uw.VMEM["RDB+"]},) + self.READ, packed=packed, stride=-1)
            self.assertEqual((self.value(c), c.job.status), (0, 0x43))
            c = self.run_words(1 - start, ({"VMEM": uw.VMEM["RDB+"]},) + self.READ, packed=packed, stride=-1)
            self.assertEqual((self.value(c), c.job.status), (100 + 2 * per, 0))


class Units(unittest.TestCase):
    """The address units' three modes (docs/microword.md, VMEM; ooap issue 46) against ref.jobs.units' Unit.index."""

    JOBS_PER_OP = 200

    @staticmethod
    def layout(op, rng):
        """A random JOB for op that ref.jobs accepts, with handles it fits: strides -3 to 3, rows 0-3, pitches up to
        40 either way, any widths and modes, COMPLEX where the operation takes it. (job, memory) or None."""
        shape = J.SHAPES[op]
        for _ in range(2000):
            j = J.Job(op, rng.choice([0, J.COMPLEX] if shape.complex else [0]))
            j.fmt = rng.choice([exact.MBF40, exact.MBF32, exact.IEEE32, exact.INT16, exact.INT32, exact.FIXED,
                                exact.INT8])
            j.widths, j.modes = rng.randrange(64), rng.choice([0, 0, rng.randrange(64)])
            bits = rng.randrange(1, 4)
            if op in (J.FFTPASS, J.BITREV):
                j.count = 1 << rng.randrange(1, 5)
            elif j.modes:
                j.count = (1 << bits) * rng.randrange(1, 4)
            else:
                j.count = rng.randrange(1, 9)
            j.rows = rng.choice([0, 1, 2, 3])
            if op in (J.MATMUL, J.VPOLY, J.VFIR):
                j.param = rng.randrange(1, 5)
            elif op == J.FFTPASS:
                j.param = rng.randrange(J.log2_exact(j.count))
            elif op in J.INDEXED:
                j.param = rng.choice([exact.INT16, exact.INT32, exact.MBF40])
            elif op == J.VCONV:
                j.param = rng.choice([0x10, 0x21, 0x52])
            if any(j.mode(o) == J.BITREVERSED for o in "ABD"):
                j.param = (j.param & 0xFF) | bits << 8
            for k, o in enumerate("abd"):
                setattr(j, "str" + o, rng.randrange(-3, 4))
                setattr(j, o + "pitch", rng.randrange(-40, 41))
                setattr(j, o, k + 1)
            if J.badjob(j):
                continue
            for _ in range(200):
                memory = {}
                for k, o in enumerate("ABD"):
                    circ = j.mode(o) == J.CIRCULAR
                    slots = rng.randrange(1, 8) if circ else 4096
                    memory[k + 1] = bytes(8 * slots)
                    n = 8 * slots // j.width(o)
                    setattr(j, o.lower() + "off", rng.randrange(3 * n if circ else n // 2))
                if J.check(j, memory) is None:
                    return j, memory
        return None

    @staticmethod
    def card_units(j, memory):
        """The units as the front end sets them for j, its handles placed one after another from slot 0."""
        c = usim.Card()
        c.store.named = {0x100 + j.op}
        c.control, c.status, c.ptr = 0x02, 0, {}
        ptrs, bounds, pitches, slot = [], [], [], 0
        for k, o in enumerate("ABD"):
            _, off, stride, pitch = j.operand(o)
            w, slots = j.width(o), len(memory[k + 1]) // 8
            ptrs.append((slot * 8 // w + off, stride))
            bounds.append((slot * 8 // w, slots * 8 // w))
            pitches.append(pitch)
            slot += slots
        assert c.submit_job(j.op, j.count, *ptrs, j.flags, j.scalar, j.param, j.fmt, bounds, widths=j.widths,
                            modes=j.modes, rows=j.rows, pitches=pitches)
        return c.ptr

    def test_units_modes_match_ref_jobs_units(self):
        # guards: a unit's element address differing from ref.jobs.units' Unit.index in any mode: a pair's or a
        # vector's group at a stride (a), a packed operand over rows (b), an indexed element in a row (c)
        own_rows = {J.VCOMPRESS: "D", J.VEXPAND: "A"}
        for op in sorted(J.SHAPES):
            if not J.SHAPES[op].operands:
                continue
            rng = random.Random(4600 + op)
            for _ in range(self.JOBS_PER_OP):
                found = self.layout(op, rng)
                self.assertIsNotNone(found, f"no layout for ${op:02X}")
                j, memory = found
                ptr = self.card_units(j, memory)
                for o, (u, rows, n) in J.units(j, memory).items():
                    p, got, want = ptr[o], [], []
                    with self.subTest(op=J.NAMES.get(op), job=j, operand=o):
                        self.assertEqual((p.w, bool(p.own_rows), p.indexed),
                                         (u.w, own_rows.get(op) == o, J.INDEXED_OPERAND.get(op) == o))
                        here = lambda: None if p.outside else p.index - p.lo     # noqa: E731
                        if p.indexed:               # (c): LDPTR Y in each row, inside and outside the handle
                            for r in range(max(j.rows, 1)):
                                for y in [rng.randrange(-8, 40) for _ in range(4)] + [rng.randrange(-(1 << 22),
                                                                                                    1 << 22)]:
                                    p.ldptr(y)
                                    for part in range(u.w):
                                        pos = u.index(r, y, part)
                                        got.append(here())
                                        want.append(pos if 0 <= pos < u.size else None)
                                        if part + 1 < u.w:
                                            p.step()
                                p.next_row()
                        elif p.own_rows:            # (b): ROWS x COUNT groups by its own steps, no row change
                            for m in range(max(j.rows, 1) * j.count):
                                for part in range(u.w):
                                    got.append(here())
                                    want.append(u.index(m // j.count, m % j.count, part))
                                    p.step()
                        else:                       # (a): each row's groups by steps, then the row change
                            for r in range(rows):
                                for k in range(n):
                                    for part in range(u.w):
                                        got.append(here())
                                        want.append(u.index(r, k, part))
                                        if not (k == n - 1 and part == u.w - 1):
                                            p.step()
                                p.next_row()
                        self.assertEqual(got, want)


class NewCodes(unittest.TestCase):
    """The microword's codes changed and added by ooap issue 46 (U1-U6) and the address units' widths, rows and
    modes (H2-H5), word by word, from docs/microword.md."""

    TO = uw.slice_i("RAMF", "OR", "DZ")
    YA = uw.slice_i("NOP", "OR", "ZA")

    def card(self, *words):
        return usim.Card(mcfile.MC(0, 0, [uw.encode(w) for w in words] + [0], [(0x101, 0)], b""))

    def steps(self, c, n):
        for _ in range(n):
            c.step()

    def ldfmt(self, fmt):
        return {"DSRC": uw.DSRC["IMM"], "NEXT": fmt, "MI": uw.slice_i("NOP", "OR", "DZ"), "VMEM": uw.VMEM["LDFMT"]}

    def test_usim_product_parts(self):
        # MA and MB from R1 and R2 (their bits 39-8, 32 bits each; bits 7-0 aren't the multiplier's), then each part
        # on D into R3. Hand-worked: FixedMul(1.5, -2.0) is -3.0; 3 x 5 is 15; -1 x -1's top is 0, 1's low.
        cases = [(0x18000, -0x20000), (3, 5), (-1, -1), (-2 ** 31, -2 ** 31), (0x12345678, -0x6543210F),
                 (0xFFFFFFFF, 0xFFFFFFFF), (-7, 0x7FFFFFFF)]
        hand = {(0x18000, -0x20000): {"FIX": -0x30000}, (3, 5): {"LO32": 15, "HI32": 0, "HI40": 0},
                (-1, -1): {"LO32": 1, "HI32": 0}}
        for x, y in cases:
            a, b = x & 0xFFFFFFFF, y & 0xFFFFFFFF
            signed, unsigned = usim.sext(a, 32) * usim.sext(b, 32), a * b
            want = {"HI40": (unsigned >> 24, int(bool(unsigned & 0xFFFFFF))),
                    "FIX": (((signed >> 16) & 0xFFFFFFFF) << 8, 0),
                    "LO32": ((signed & 0xFFFFFFFF) << 8, 0),
                    "HI32": (((signed >> 32) & 0xFFFFFFFF) << 8, 0)}
            for part, v in hand.get((x, y), {}).items():
                self.assertEqual(want[part][0], (v & 0xFFFFFFFF) << 8 if part != "HI40" else v, (x, y, part))
            for part, code in uw.PROD.items():
                with self.subTest(x=x, y=y, part=part):
                    c = self.card({"A": 1, "MI": self.YA, "ALIGN": uw.ALIGN["LDMA"]},
                                  {"A": 2, "MI": self.YA, "ALIGN": uw.ALIGN["LDMB"]},
                                  {"DSRC": uw.DSRC["PROD"], "MSEL": code, "B": 3, "MI": self.TO})
                    c.mant.ram[1], c.mant.ram[2] = (a << 8) | 0xA5, (b << 8) | 0x5A
                    self.steps(c, 3)
                    self.assertEqual((c.mant.ram[3], c.sticky), want[part])

    def test_usim_barrel_shifts(self):
        # the Y latch from R1 (and the E latch from R1's exponent), then the shift into R2. 0x8000000080's bit 7 is
        # the one a right shift of 8 loses and of 7 keeps; 0xC000000001's bit 0 any right shift loses
        for y in (0xC000000001, 0x8000000080):
            for n in (0, 1, 7, 8, 39, 40):
                right, lost = y >> n, int(bool(y & ((1 << n) - 1)))
                left = (y << n) & usim.M_MASK
                for mode, want in (("RIMM", (right, lost)), ("REXP", (right, lost)), ("LIMM", (left, 0))):
                    with self.subTest(y=hex(y), n=n, mode=mode):
                        shift = {"DSRC": uw.DSRC["ALIGN"], "ALIGN": uw.ALIGN[mode], "B": 2, "MI": self.TO}
                        if mode != "REXP":
                            shift["NEXT"] = n
                        c = self.card({"A": 1, "MI": self.YA, "EI": self.YA}, shift)
                        c.mant.ram[1], c.exp.ram[1] = y, n
                        self.steps(c, 2)
                        self.assertEqual((c.mant.ram[2], c.sticky), want)
            for n in (41, 2047):        # REXP's difference above 40: everything goes, to 0 and sticky (R51-3)
                with self.subTest(y=hex(y), n=n, mode="REXP"):
                    c = self.card({"A": 1, "MI": self.YA, "EI": self.YA},
                                  {"DSRC": uw.DSRC["ALIGN"], "ALIGN": uw.ALIGN["REXP"], "B": 2, "MI": self.TO})
                    c.mant.ram[1], c.exp.ram[1] = y, n
                    self.steps(c, 2)
                    self.assertEqual((c.mant.ram[2], c.sticky), (0, 1))
        c = self.card({"A": 1, "MI": self.YA, "EI": self.YA},
                      {"DSRC": uw.DSRC["ALIGN"], "ALIGN": uw.ALIGN["REXP"], "B": 2, "MI": self.TO})
        c.mant.ram[1], c.exp.ram[1] = 0xC000000001, -7 & usim.E_MASK
        self.steps(c, 2)
        self.assertEqual((c.mant.ram[2], c.sticky), (0xC000000001, 0))  # a negative difference shifts nothing
        for n in (0, 1, 7, 8, 39, 40):                                   # left by the leading zeros: all of them
            with self.subTest(lzc=n):
                y = (1 << (39 - n)) | 1 if n < 40 else 0
                c = self.card({"A": 1, "MI": self.YA},
                              {"DSRC": uw.DSRC["ALIGN"], "ALIGN": uw.ALIGN["LLZC"], "B": 2, "MI": self.TO})
                c.mant.ram[1] = y
                self.steps(c, 2)
                self.assertEqual(c.mant.ram[2], (y << n) & usim.M_MASK)
                self.assertEqual(c.mant.ram[2] >> 39, int(n < 40))

    def test_usim_dstep_divides(self):
        # n / d by 17 DSTEPs: the divisor d at bits 16-31 (a bit's headroom under the top), the partial remainder
        # from n in R2, Q from 0; each step adds or subtracts by the last step's latched N, and Q takes the
        # inverse of this step's sign. The quotient is Q's low 17 bits; CARRY's own carry-in (0) is overridden.
        step = {"A": 1, "B": 2, "MI": uw.slice_i("RAMQU", "ADD", "AB"), "MSEL": uw.SGN["DSTEP"],
                "HOST": uw.HOST_FLAGS}
        for n, d in ((1000, 7), (65535, 1), (0, 5), (12345, 12345), (65535, 65535), (100, 3), (1, 65535),
                     (131071, 1), (65536 * 3 - 1, 3)):
            with self.subTest(n=n, d=d):
                c = self.card({"A": 2, "MI": self.YA, "HOST": uw.HOST_FLAGS}, *[step] * 17)
                c.mant.ram[1], c.mant.ram[2] = d << 16, n
                self.steps(c, 18)
                self.assertEqual(c.mant.q & 0x1FFFF, n // d)

    def test_usim_raw_formats_roundtrip(self):
        # element 1 of a unit of width 1, 2, 4 or 8 read raw into R3, then written raw through D: R3 holds it
        # sign- or zero-extended to 32 bits at bits 39-8, and D's element alone takes its bytes back; a slot-width
        # element's are its bytes 0-3 alone, read and written (ooap issue 52, R51-3)
        for w, code in ((1, 3), (2, 2), (4, 1), (8, 0)):
            span = max(8, 2 * w)            # A's elements 0 and 1 in the first span, D's element in the second
            for pattern in (b"\x00\x00\x00\x00", b"\x7f\xff\xff\x7f", b"\x80\x00\x00\x80", b"\xff\xff\xff\xff",
                            b"\x5a\xa5\x3c\xc3"):
                elem = pattern[:min(w, 4)]
                for fmt in (usim.FMT_RAWS, usim.FMT_RAWU):
                    with self.subTest(width=w, elem=elem.hex(), fmt=fmt):
                        c = self.card(self.ldfmt(fmt), {"VMEM": uw.VMEM["RDA"]},
                                      {"DSRC": uw.DSRC["VMEM"], "B": 3, "MI": self.TO},
                                      {"A": 3, "MI": self.YA, "VMEM": uw.VMEM["WRD"]})
                        c.vmem[0:span] = (bytes([0x11] * w) + elem + bytes([0x33] * (w - len(elem)))
                                          + bytes([0x22] * (span - 2 * w)))
                        c.vmem[span:2 * span] = bytes([0xEE] * span)
                        widths = code | code << 2 | code << 4
                        c.submit_job(0x01, 1, a=(1, 1), d=(span // w + 1, 1), widths=widths)
                        self.steps(c, 4)
                        v = int.from_bytes(elem, "little", signed=fmt == usim.FMT_RAWS)
                        self.assertEqual(c.mant.ram[3], (v & 0xFFFFFFFF) << 8)
                        self.assertEqual(bytes(c.vmem[span:2 * span]),
                                         bytes([0xEE] * w) + elem + bytes([0xEE] * (span - w - len(elem))))

    def test_usim_tstlt_signed_order(self):
        # a - b with INT32s at bits 39-8 (RAWS's place): TSTLT's N is a < b, signed, also where the subtraction
        # overflows (INT32_MIN against 1, INT32_MAX against -1), which N alone gets wrong
        sub = {"A": 1, "B": 2, "MI": uw.slice_i("NOP", "SUBS", "AB"), "CARRY": uw.CARRY["ONE"][0],
               "MSEL": uw.SGN["TSTLT"], "HOST": uw.HOST_FLAGS}
        top = 2 ** 31
        for a, b in ((-top, 1), (top - 1, -1), (1, -top), (-1, top - 1), (5, 5), (-3, 2), (2, -3), (-top, top - 1),
                     (top - 1, -top), (0, 0)):
            with self.subTest(a=a, b=b):
                c = self.card(sub)
                c.mant.ram[1], c.mant.ram[2] = (a & 0xFFFFFFFF) << 8, (b & 0xFFFFFFFF) << 8
                self.steps(c, 1)
                self.assertEqual(c.flags["N"], int(a < b))

    ARGS = """
        .context scalar
    sa:     dsrc=IMM imm=9 mi=NOP,OR,DZ vmem=LDFMT
            dsrc=OPBUF b=d mi=RAMF,OR,DZ ei=RAMF,OR,DZ
            dsrc=IMM imm=13 mi=NOP,OR,DZ vmem=LDFMT
            dsrc=OPBUF b=R9 mi=RAMF,OR,DZ ei=RAMF,OR,DZ seq=CRTN host=DONE
        .map $44 sa
        .context job
    ja:     dsrc=IMM imm=9 mi=NOP,OR,DZ vmem=LDFMT
            dsrc=OPBUF b=R12 mi=RAMF,OR,DZ ei=RAMF,OR,DZ
            dsrc=IMM imm=13 mi=NOP,OR,DZ vmem=LDFMT
            dsrc=OPBUF b=R13 mi=RAMF,OR,DZ ei=RAMF,OR,DZ
    mid:    seq=CJS next=jnext
            dsrc=IMM imm=9 mi=NOP,OR,DZ vmem=LDFMT
            dsrc=OPBUF b=R14 mi=RAMF,OR,DZ ei=RAMF,OR,DZ
            dsrc=IMM imm=13 mi=NOP,OR,DZ vmem=LDFMT
            dsrc=OPBUF b=R15 mi=RAMF,OR,DZ ei=RAMF,OR,DZ host=ENDEL
            seq=CJP next=idle host=JOBEND
        .mapjob $01 ja
    """

    def test_usim_args2_fields(self):
        # a job's ARGS (R12) and ARGS2 (R13), each field distinct; a scalar command served at jnext reads its own
        # ARGS (REGSEL, CMD, into R[d]) and an ARGS2 of 0 (into R9); after it, the job's again (R14, R15)
        with tempfile.TemporaryDirectory() as tmp:
            src = pathlib.Path(tmp) / "a.uc"
            src.write_text(f'    .bank 0\n    .include "{KERNEL}"\n' + textwrap.dedent(self.ARGS))
            r = uasm.assemble(src, crom=False)
        c = usim.Card(r.mc)
        c.control = 0x02 | 0x10                                     # ROUND: the job's mode
        self.assertTrue(c.submit_job(0x01, 1, flags=0x0A, scalar=5, param=0xBEEF, fmt=4, widths=0b011011,
                                     modes=0b010001, rows=0x1234))
        c.run(lambda k: k.upc == r.symbols["mid"], 100)
        c.control = 0x02 | 0x80                                     # SINGLE: the command's
        c.command(0x44, regsel=0x21, fmt=6)
        c.run(lambda k: k.job is None, 200)
        args = 0x0A | 0b011011 << 8 | 5 << 16 | 4 << 24 | 0x01 << 32
        args2 = 0xBEEF | 0x1234 << 16 | 0b010001 << 32
        for reg, want in ((12, args), (13, args2), (14, args), (15, args2)):
            self.assertEqual((c.mant.ram[reg], c.exp.ram[reg]), (want, 4 | 0x10), reg)
        self.assertEqual((c.mant.ram[2], c.exp.ram[2]), (0x21 << 16 | 0x44 << 32, 6 | 0x80))
        self.assertEqual((c.mant.ram[9], c.exp.ram[9]), (0, 6 | 0x80))

    def loop(self):
        """An element's loop: the raw format, A read into R13, R13 written through D, the element's end, again."""
        return self.card(self.ldfmt(usim.FMT_RAWU), {"VMEM": uw.VMEM["RDA+"]},
                         {"DSRC": uw.DSRC["VMEM"], "B": 13, "MI": self.TO},
                         {"A": 13, "MI": self.YA, "VMEM": uw.VMEM["WRD+"], "HOST": uw.HOST["ENDEL"],
                          "SEQ": uw.SEQ["CJP"], "NEXT": 1})

    def elements(self, c, n):
        """Run n elements of loop(): the values A gave, and "element count zero" after each."""
        self.steps(c, 1)
        got = []
        for _ in range(n):
            self.steps(c, 3)
            got.append((c.mant.ram[13] >> 8, c.cond(uw.COND["CZERO"])))
        return got

    def test_usim_address_modes(self):
        mem = bytes((7 * i + 3) & 0xFF for i in range(64))
        b1, b2, b4 = 3, 2, 1                                        # WIDTHS' codes for 1, 2 and 4 bytes
        with self.subTest("bytes and halfwords, each lane"):
            for code, w in ((b1, 1), (b2, 2), (b4, 4)):
                c = self.loop()
                c.vmem[0:64] = mem
                c.submit_job(0x01, 5, a=(3, 1), d=(512 // w + 3, 1), widths=code | code << 4)
                got = [v for v, _ in self.elements(c, 5)]
                self.assertEqual(got, [int.from_bytes(mem[w * k:w * k + w], "little") for k in range(3, 8)], w)
                self.assertEqual(bytes(c.vmem[512:512 + 3 * w]), bytes(3 * w))           # D's elements 0-2 kept
                self.assertEqual(bytes(c.vmem[512 + 3 * w:512 + 8 * w]), mem[3 * w:8 * w])
                self.assertEqual(bytes(c.vmem[512 + 8 * w:576]), bytes(64 - 8 * w))
        with self.subTest("circular: wraps at its buffer's end"):
            c = self.loop()
            c.vmem[0:64] = mem
            # A: a buffer of 5 bytes from byte 16, its first element its fourth; D: 8 bytes from 512
            c.submit_job(0x01, 8, a=(19, 1), d=(512, 1), widths=b1 | b1 << 4, modes=usim.CIRCULAR,
                         bounds=((16, 5), (0, 0), (512, 8)))
            self.assertEqual([v for v, _ in self.elements(c, 8)], [mem[16 + k % 5] for k in (3, 4, 5, 6, 7, 8, 9, 10)])
            c = self.loop()
            c.vmem[0:64] = mem
            c.submit_job(0x01, 4, a=(17, -2), d=(512, 1), widths=b1 | b1 << 4, modes=usim.CIRCULAR,
                         bounds=((16, 5), (0, 0), (512, 8)))       # backwards by 2: 1, 4, 2, 0 of the buffer
            self.assertEqual([v for v, _ in self.elements(c, 4)], [mem[16 + k] for k in (1, 4, 2, 0)])
        with self.subTest("bit-reversed: PARAM's high byte the bits"):
            for bits, order in ((3, (0, 4, 2, 6, 1, 5, 3, 7)), (2, (0, 2, 1, 3, 4, 6, 5, 7))):
                for stride in (1, 2):
                    c = self.loop()
                    c.vmem[0:64] = mem
                    c.submit_job(0x01, 8, a=(32, stride), d=(512, 1), widths=b1 | b1 << 4, modes=usim.BITREV,
                                 param=bits << 8)
                    self.assertEqual([v for v, _ in self.elements(c, 8)], [mem[32 + k * stride] for k in order],
                                     (bits, stride))
        with self.subTest("rows: each unit to its row's start plus its pitch"):
            c = self.loop()
            c.vmem[0:64] = mem
            # 3 rows of 3: A from byte 2, pitch 10; D from byte 512 + 40, pitch -8; "count zero" at the last's end
            c.submit_job(0x01, 3, a=(2, 1), d=(552, 1), widths=b1 | b1 << 4, rows=3, pitches=(10, 0, -8))
            got = self.elements(c, 9)
            self.assertEqual([v for v, _ in got], [mem[2 + 10 * r + k] for r in range(3) for k in range(3)])
            self.assertEqual([z for _, z in got], [False] * 8 + [True])
            for r in range(3):
                self.assertEqual(bytes(c.vmem[552 - 8 * r:555 - 8 * r]), mem[2 + 10 * r:5 + 10 * r], r)
            self.assertEqual(c.job.done, 9)

    def test_usim_ldptr_wide_bounds(self):
        # LDPTR at the 20-bit indices' limits: a handle of every byte of the 1 MB (width 1) from its first or its
        # last byte, and handles at memory's top in bytes and in slots; a read through B after it, raw
        top = 1 << 20
        cases = [  # (width code, (lo, size), start, y, inside)
            (3, (0, top), 0, top - 1, True), (3, (0, top), 0, top, False), (3, (0, top), 0, -1, False),
            (3, (0, top), 0, 2 ** 21 + 5, False), (3, (0, top), 0, -2 ** 21 + 5, False),
            (3, (0, top), top - 1, -(top - 1), True), (3, (0, top), top - 1, -top, False),
            (3, (0, top), top - 1, 0, True), (3, (0, top), top - 1, 1, False),
            (3, (top - 8, 8), top - 6, 5, True), (3, (top - 8, 8), top - 6, 6, False),
            (3, (top - 8, 8), top - 6, -2, True), (3, (top - 8, 8), top - 6, -3, False),
            (0, (top // 8 - 4, 4), top // 8 - 1, 0, True), (0, (top // 8 - 4, 4), top // 8 - 1, 1, False),
            (0, (top // 8 - 4, 4), top // 8 - 1, -3, True), (0, (top // 8 - 4, 4), top // 8 - 1, -4, False)]
        for code, bounds, start, y, inside in cases:
            with self.subTest(width=code, bounds=bounds, start=start, y=y):
                w = usim.WIDTH_BYTES[code]
                c = self.card(self.ldfmt(usim.FMT_RAWU),
                              {"A": 13, "MI": self.YA, "VMEM": uw.VMEM["LDPTR"], "NEXT": 2},
                              {"VMEM": uw.VMEM["RDB"]}, {"DSRC": uw.DSRC["VMEM"], "B": 14, "MI": self.TO})
                for k in range(-8, 8):                                  # the bytes about each place, each its own
                    for at in (k, bounds[0] * w + k, (start + y) * w + k):
                        if 0 <= at < top:
                            c.vmem[at] = (at * 37 + 11) & 0xFF or 1
                c.mant.ram[13] = y & usim.M_MASK
                c.submit_job(0x01, 1, b=(start, 1), widths=code << 2, bounds=((0, 0), bounds, (0, 0)))
                self.steps(c, 4)
                at = (start + y) * w
                want = int.from_bytes(c.vmem[at:at + min(w, 4)], "little") if inside else 0
                self.assertEqual((c.mant.ram[14] >> 8, c.job.status), (want, 0 if inside else 0x43))
                if inside:
                    self.assertNotEqual(want, 0)


if __name__ == "__main__":
    unittest.main()
