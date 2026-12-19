"""uasm.py's and microword.py's tests: each field encodes where the spec puts it, and bad source is refused with its
file and line.

    python3 -m unittest discover -s tools

A source that reads the constant ROM takes mpmath (tools/requirements.txt), as crom.py does.
"""

import pathlib
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import mcfile  # noqa: E402
import microword as uw  # noqa: E402
import uasm  # noqa: E402


class Source:
    """Temporary source files: write(name, text) and assemble the first."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.tmp.name)

    def write(self, name, text):
        p = self.dir / name
        p.write_text(textwrap.dedent(text))
        return p

    def close(self):
        self.tmp.cleanup()


class Case(unittest.TestCase):
    def setUp(self):
        self.src = Source()

    def tearDown(self):
        self.src.close()

    def asm(self, text, name="t.uc", **kw):
        return uasm.assemble(self.src.write(name, text), crom=False, **kw)

    def refused(self, text, *, line, has, name="t.uc", **kw):
        """The source is refused, with an error at name:line that says `has`."""
        with self.assertRaises(uasm.AsmError) as cm:
            self.asm(text, name, **kw)
        where = f"{self.src.dir / name}:{line}: "
        hits = [e for e in cm.exception.errors if e.startswith(where) and has in e]
        self.assertTrue(hits, f"no error at {where} with {has!r} in {cm.exception.errors}")


class Microword(unittest.TestCase):
    def test_the_fields_tile_72_bits(self):
        bits = sorted(b for hi, lo in uw.FIELDS.values() for b in range(lo, hi + 1))
        self.assertEqual(bits, list(range(72)))

    def test_a_word_by_hand(self):
        # CJP (3) at bits 71-68, NEXT $123 at 63-52, both slice groups NOP (I = 001 000 000) at 51-43 and 42-34
        w = uw.encode({"SEQ": 3, "NEXT": 0x123})
        self.assertEqual(w, (3 << 68) | (0x123 << 52) | (0o100 << 43) | (0o100 << 34))
        self.assertEqual(uw.to_bytes(w)[0], 0x30)     # bit 71 is the first byte's bit 7
        self.assertEqual(uw.decode(w)["NEXT"], 0x123)

    def test_the_header_names_every_field(self):
        h = uw.header("0" * 40)
        for name, (hi, lo) in uw.FIELDS.items():
            self.assertIn(f"#define OOAP_UW_{name}_SHIFT {lo}\n", h)
            self.assertIn(f"#define OOAP_UW_{name}_WIDTH {hi - lo + 1}\n", h)
        self.assertIn(f"#define OOAP_SEQ_TWB {uw.SEQ['TWB']}\n", h)


class Fields(Case):
    def word(self, text, context="any"):
        r = self.asm(f"""
            .context {context}
            there:  {text}
        """)
        return uw.decode(r.mc.words[0])

    def test_each_field(self):
        f = self.word("seq=CJP cond=HOST next=there mi=RAMF,SUBR,DA ei=RAMQU,EXNOR,ZB a=R9 b=3 dsrc=ZERO "
                      "carry=FCO vmem=WRD+ host=OPBUF flags brk sgn=XOR")
        self.assertEqual((f["SEQ"], f["COND"], f["NEXT"], f["BANK"]), (3, 0xA, 0, 0))
        self.assertEqual(f["MI"], (3 << 6) | (1 << 3) | 5)
        self.assertEqual(f["EI"], (6 << 6) | (7 << 3) | 3)
        self.assertEqual((f["A"], f["B"], f["RSEL"]), (9, 3, 0))
        self.assertEqual((f["CARRY"], f["VMEM"], f["HOST"], f["BRK"], f["MSEL"]), (5, 14, 0x9, 1, 5))

    def test_imm_and_the_aligner(self):
        f = self.word("dsrc=ALIGN align=RIMM imm=3")
        self.assertEqual((f["DSRC"], f["ALIGN"], f["NEXT"], f["SEQ"]), (5, 1, 3, uw.SEQ["CONT"]))
        f = self.word("dsrc=IMM imm=$FFF mi=QREG,OR,DZ")
        self.assertEqual((f["DSRC"], f["NEXT"]), (6, 0xFFF))

    def test_the_multiplier_and_the_counter(self):
        self.assertEqual(self.word("dsrc=PROD msel=2,3 mi=RAMF,ADD,DA a=1 b=1")["MSEL"], 2 * 4 + 3)
        f = self.word("seq=LDCT count=33")
        self.assertEqual((f["SEQ"], f["NEXT"]), (uw.SEQ["LDCT"], 33))

    def test_registers_from_regsel(self):
        f = self.word("a=s b=d mi=RAMF,OR,ZA", context="scalar")
        self.assertEqual((f["A"], f["B"], f["RSEL"]), (0, 0, 3))

    def test_reserved_bit_and_defaults(self):
        f = self.word("cont")
        self.assertEqual(f, uw.decode(uw.encode({})))
        self.assertEqual(f["RSVD"], 0)

    def test_the_constant_rom_by_name(self):
        try:
            import crom
            symbols = crom.image()[1]
        except ImportError:
            self.skipTest("no mpmath")
        r = uasm.assemble(self.src.write("c.uc", "dsrc=CROM crom=POW10+2 mi=QREG,OR,DZ\n"))
        self.assertEqual(uw.decode(r.mc.words[0])["NEXT"], symbols["POW10"][0] + 2)
        self.assertEqual(r.mc.crom, crom.to_bytes(crom.image()[0]))


class Program(Case):
    def test_labels_macros_includes_maps_and_the_listing(self):
        self.src.write("inc.uc", """
            .context scalar
            two:    seq=CRTN host=DONE
        """)
        r = self.asm("""
            .revision 7
            .macro GO where
            {@}x:   seq=CJP next={where}
            .endm
            .org $10
            one:    GO two
                    GO one
            .include "inc.uc"
            .map $00-$01 one
            .mapjob $10 two
        """)
        self.assertEqual(r.mc.revision, 7)
        self.assertEqual(r.symbols["one"], 0x10)
        self.assertEqual(r.symbols["two"], 0x12)
        self.assertEqual(len(r.mc.words), 0x13)
        self.assertEqual(r.mc.words[0], 0)                       # a gap is JZ
        self.assertEqual(uw.decode(r.mc.words[0x10])["NEXT"], 0x12)
        self.assertEqual(uw.decode(r.mc.words[0x11])["NEXT"], 0x10)
        self.assertEqual(r.mc.mapping, [(0, 0x10), (1, 0x10), (0x110, 0x12)])
        self.assertIn(f"$0012    {r.mc.words[0x12]:018X}   {self.src.dir / 'inc.uc'}:3:", r.listing)

    def test_an_overlay_calls_bank_0(self):
        r = self.asm("""
            .bank 1
            .context job
            ray:    seq=CJS next=prim
                    seq=CJP next=ray host=JOBEND
            .mapjob $80 ray
        """, imports={"prim": 0x0123})
        self.assertEqual(r.mc.bank, 1)
        f = [uw.decode(w) for w in r.mc.words]
        self.assertEqual((f[0]["BANK"], f[0]["NEXT"]), (0, 0x123))
        self.assertEqual((f[1]["BANK"], f[1]["NEXT"]), (1, 0))
        self.assertEqual(r.mc.mapping, [(0x180, 0x1000)])
        self.assertEqual(mcfile.parse_mc(mcfile.pack_mc(r.mc), bank=1).words, r.mc.words)


class Refused(Case):
    def test_unknown_fields_and_names(self):
        self.refused("\n seq=CJP next=1 colour=red\n", line=2, has="no field colour")
        self.refused("seq=JUMP\n", line=1, has="no SEQ instruction JUMP")
        self.refused("mi=RAMF,ADD\n", line=1, has="destination,function,source")
        self.refused("a=R16\n", line=1, has="R0-R15")
        self.refused("frobnicate\n", line=1, has="what is")

    def test_next_and_imm(self):
        self.refused("x: seq=CJP next=x dsrc=IMM imm=1 mi=QREG,OR,DZ\n", line=1, has="share NEXT/IMM")
        self.refused("seq=CJP\n", line=1, has="needs next=")
        self.refused("dsrc=IMM mi=QREG,OR,DZ\n", line=1, has="give imm=")
        self.refused("dsrc=ALIGN align=RIMM imm=5\n", line=1, has="0-4 bytes")
        self.refused("align=RIMM imm=1\n", line=1, has="only dsrc=ALIGN reads")
        self.refused("seq=CJP next=nowhere\n", line=1, has="nowhere isn't defined")
        self.refused("dsrc=IMM imm=$1000 mi=QREG,OR,DZ\n", line=1, has="12 bits")
        self.refused("sgn=COPY dsrc=PROD msel=0,0\n", line=1, has="sgn= and dsrc=PROD")

    def test_the_pipeline(self):
        self.refused("x: seq=CJP cond=Z next=x mi=NOP,OR,ZA flags\n", line=1, has="reads the last cycle's")
        self.refused("x: seq=CJP cond=Q0 next=x mi=QREG,OR,ZA\n", line=1, has="reads the last cycle's")
        self.refused("x: seq=CJP cond=STICKY next=x mi=RAMD,OR,ZA b=1\n", line=1, has="reads the last cycle's")
        self.asm("x: seq=CJP cond=Z next=x mi=NOP,OR,ZA\n")       # the flags as they were: allowed

    def test_the_register_split(self):
        self.refused("""
            .context scalar
            mi=RAMF,OR,ZA b=R12
        """, line=3, has="never writes R12")
        self.refused("""
            .context common
            sgn=SET b=9
        """, line=3, has="never writes R9")
        self.asm("""
            .context scalar
            mi=RAMF,OR,ZA b=R11
            mi=NOP,OR,ZA a=R12 b=R12
            .context job
            mi=RAMF,OR,ZA b=R9
        """)

    def test_banks_and_the_mapping(self):
        self.refused("seq=CJP next=far\n", line=1, has="never branches into bank 1", imports={"far": 0x1000})
        self.refused("x: cont\n.mapjob $80 x\n", line=2, has="isn't bank 0's")
        self.refused(".bank 1\nx: cont\n.map $00 x\n", line=3, has="isn't bank 1's")
        self.refused("x: cont\n.map $00 x\n.map $00 x\n", line=3, has="named twice")
        self.refused("x: cont\n.map $00 y\n", line=2, has="isn't a label")

    def test_addresses(self):
        self.refused("cont\n.org 0\ncont\n", line=3, has="already holds a word")
        self.refused(".org $1000\n", line=1, has="outside the bank")
        self.refused("x: cont\nx: cont\n", line=2, has="defined twice")

    def test_errors_name_the_included_file_and_the_macros_line(self):
        self.src.write("inc.uc", "cont\nseq=NOPE\n")
        with self.assertRaises(uasm.AsmError) as cm:
            self.asm('cont\n.include "inc.uc"\n')
        self.assertTrue(any(e.startswith(f"{self.src.dir / 'inc.uc'}:2: ") for e in cm.exception.errors))
        self.refused("""
            .macro BAD
                    seq=NOPE
            .endm
                    BAD
        """, line=5, has="(in BAD, ")
        self.refused(".macro M a\ncont\n.endm\nM\n", line=4, has="takes 1 arguments")

    def test_every_error_is_reported(self):
        with self.assertRaises(uasm.AsmError) as cm:
            self.asm("seq=NOPE\ncont\nmi=X,Y,Z\n")
        self.assertEqual(len({e.split(": ")[0] for e in cm.exception.errors}), 2)

    def test_the_command_says_where(self):
        p = self.src.write("bad.uc", "cont\nseq=NOPE\n")
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = uasm.main([str(p), "-o", str(self.src.dir / "out.mc"), "--no-crom"])
        self.assertEqual(rc, 1)
        self.assertIn(f"{p}:2: no SEQ instruction NOPE", err.getvalue())
        self.assertFalse((self.src.dir / "out.mc").exists())


if __name__ == "__main__":
    unittest.main()
