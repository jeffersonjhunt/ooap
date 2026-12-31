"""uasm.py's and microword.py's tests: each field encodes where the spec puts it, and bad source is refused with its
file and line.

    python3 -m unittest discover -s tools

A source that reads the constant ROM takes mpmath (tools/requirements.txt), as crom.py does.
"""

import pathlib
import re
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
        self.assertEqual(self.word("dsrc=PROD msel=LO32 mi=RAMF,ADD,DA a=1 b=1")["MSEL"], uw.PROD["LO32"])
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
                    seq=CJP next=jend
            .mapjob $80 ray
        """, calls={"prim": uasm.CallEntry("prim", 0x23, 0, []), "jend": uasm.CallEntry("jend", 3, 3, [], False)})
        self.assertEqual(r.mc.bank, 1)
        f = [uw.decode(w) for w in r.mc.words]
        self.assertEqual((f[0]["BANK"], f[0]["NEXT"]), (0, 0x0A3))
        self.assertEqual((f[1]["BANK"], f[1]["NEXT"]), (0, 0x083))                  # jend, entry 3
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
        self.refused("dsrc=ALIGN align=RIMM imm=41\n", line=1, has="0-40 bits")
        self.refused("align=RIMM imm=1\n", line=1, has="only dsrc=ALIGN reads")
        self.refused("seq=CJP next=nowhere\n", line=1, has="nowhere isn't defined")
        self.refused("dsrc=IMM imm=$1000 mi=QREG,OR,DZ\n", line=1, has="12 bits")
        self.refused("sgn=COPY dsrc=PROD msel=HI40\n", line=1, has="sgn= and dsrc=PROD")

    def test_uasm_refuses_bad_new_codes(self):
        # DSTEP and TSTLT are the sign unit's, in MSEL: a word whose DSRC is the product reads MSEL as the product's
        # part instead, so either there would silently be a product part (ooap issue 46, U1, U3, U5)
        for sgn in ("DSTEP", "TSTLT"):
            with self.subTest(sgn=sgn):
                self.refused(f"dsrc=PROD sgn={sgn} a=1 b=2 mi=RAMQU,ADD,AB flags\n", line=1, has="sgn= and dsrc=PROD")
                self.refused(f"dsrc=PROD msel=FIX sgn={sgn} b=2 mi=RAMF,OR,DZ flags\n", line=1,
                             has="sgn= and dsrc=PROD")
        # DSTEP adds or subtracts by the latched N, which only a word with HOST's FLAGS latches: without it the
        # word would assemble and give a wrong quotient (ooap issue 52, R51-2)
        self.refused("sgn=DSTEP a=1 b=2 mi=RAMQU,ADD,AB\n", line=1, has="give flags")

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


# -- overlays (ooap issue 29): the call table, the stack, the refusals, the header ------------------------------------

TABLE = {c.name: c for c in (uasm.CallEntry("jargs", 0, 0, ["R8", "R12"]), uasm.CallEntry("jnext", 2, 3, ["R8"]),
                             uasm.CallEntry("jend", 3, 3, [], returns=False), uasm.CallEntry("norm", 4, 0, ["R9"]),
                             uasm.CallEntry("toint", 10, 1, ["R9"]), uasm.CallEntry("fstv", 12, 2, ["R9"]))}


class Overlays(Case):
    def overlay(self, body, **kw):
        return self.asm(".bank 1\n.context job\n" + textwrap.dedent(body), calls=TABLE, **kw)

    def refused_overlay(self, body, *, line, has, **kw):
        self.refused(".bank 1\n.context job\n" + textwrap.dedent(body), line=line, has=has, calls=TABLE, **kw)

    def test_uasm_refuses_a_call_into_bank_0_outside_the_table(self):
        # bank 0's whole label file, as uasm --sym writes it: norm's own address, not its table entry
        self.refused_overlay("""
            op:     seq=CJS next=prim_norm
                    seq=CJP next=jend
            .mapjob $80 op
        """, line=4, has="isn't a call-table entry", imports={"prim_norm": 0x0100})
        self.refused(".bank 1\nop: seq=CJP next=idle\n.mapjob $80 op\n", line=2, has="isn't a call-table entry",
                     imports={"idle": 0x0005})
        self.overlay("""
            op:     seq=CJS next=norm
                    seq=CJP next=jend
            .mapjob $80 op
        """, imports={"prim_norm": 0x0100})

    def test_uasm_writes_the_calls_an_overlay_uses(self):
        r = self.overlay("""
            op:     seq=CJS next=jargs
                    seq=CJS next=toint
                    seq=CJP next=jend
            .mapjob $80 op
        """)
        self.assertEqual(r.mc.calls, 11)                   # toint is entry 10: the highest called + 1
        self.assertEqual(mcfile.parse_mc(mcfile.pack_mc(r.mc), calls=11).calls, 11)
        with self.assertRaises(mcfile.LoadError):
            mcfile.parse_mc(mcfile.pack_mc(r.mc), calls=10)            # a firmware whose table ends at toint's
        r = self.overlay("op: seq=CJP next=jend\n.mapjob $80 op\n")
        self.assertEqual(r.mc.calls, 4)                    # jend is entry 3

    def test_uasm_header_names_the_ops_and_the_crc(self):
        p = self.src.write("ex.uc", """
            .bank 1
            .name ex
            .revision 4
            .context job
            sight:  seq=CJP next=jend
            walk:   seq=CJP next=jend
            .mapjob $81 sight
            .mapjob $80 walk
        """)
        calls = self.src.write("calls.sym", uasm.write_calls(TABLE.values()))
        out, h, inc = self.src.dir / "EX.MC", self.src.dir / "EX.h", self.src.dir / "EX.inc"
        self.assertEqual(uasm.main([str(p), "--import", str(calls), "-o", str(out), "--header", str(h),
                                    "--inc", str(inc)]), 0)
        data = out.read_bytes()
        crc = int.from_bytes(data[-4:], "little")
        self.assertEqual(data[16:24], b"EX      ")
        ht, it = h.read_text(), inc.read_text()
        for want in ("#define EX_OP_WALK 0x80 ", "#define EX_OP_SIGHT 0x81 ", f"#define EX_CRC 0x{crc:08X}u ",
                     '#define EX_NAME "EX      "', "#define EX_REVISION 0x04 "):
            self.assertIn(want, ht)
        for want in ("EX_OP_WALK = $80 ", "EX_OP_SIGHT = $81 ", f"EX_CRC = ${crc:08X} "):
            self.assertIn(want, it)

    def test_uasm_refuses_a_call_path_deeper_than_the_stack(self):
        five = """
            op:     seq=CJS next=sub1
                    seq=CJP next=jend
            sub1:   seq=CJS next=jnext
                    seq=CRTN
            .mapjob $80 op
        """
        self.overlay(five)                                  # 1 + 1 + jnext's 3: the stack's 5
        self.refused_overlay("""
            op:     seq=CJS next=sub1
                    seq=CJP next=jend
            sub1:   seq=CJS next=sub2
                    seq=CRTN
            sub2:   seq=CJS next=jnext
                    seq=CRTN
            .mapjob $80 op
        """, line=10, has="goes 6 deep")
        self.refused_overlay("""
            op:     seq=CJS next=op
                    seq=CJP next=jend
            .mapjob $80 op
        """, line=4, has="calls itself")
        self.refused("""
            .context scalar
            a1:     seq=CJS next=a2
                    seq=CRTN host=DONE
            a2:     seq=CJS next=a3
                    seq=CRTN
            a3:     seq=CJS next=a4
                    seq=CRTN
            a4:     seq=CRTN
            .map $05 a1
        """, line=10, has="a scalar routine goes at most 2")

    def test_uasm_header_names_are_c_and_ca65_identifiers(self):
        r = self.overlay("""
            .name ex
            .walk:  seq=CJP next=jend
            sight.near: seq=CJP next=jend
            .mapjob $80 .walk
            .mapjob $81 sight.near
        """)
        h, inc = uasm.make_headers(r, mcfile.pack_mc(r.mc))
        self.assertIn("#define EX_OP_WALK 0x80 ", h)              # a leading `.` dropped: `__` is C++'s
        self.assertIn("#define EX_OP_SIGHT_NEAR 0x81 ", h)
        self.assertIn("EX_OP_SIGHT_NEAR = $81 ", inc)
        for line in h.splitlines() + inc.splitlines():
            m = re.match(r"#define (\S+) |(\w\S*) = ", line)
            if m:
                self.assertRegex(m.group(1) or m.group(2), r"^[A-Za-z_][A-Za-z0-9_]*$")
        for one, other, made in (("a.b", "a_b", "EX_OP_A_B"), (".walk", "walk", "EX_OP_WALK")):
            r = self.overlay(f"""
                .name ex
                {one}:  seq=CJP next=jend
                {other}: seq=CJP next=jend
                .mapjob $80 {one}
                .mapjob $81 {other}
            """)
            with self.assertRaisesRegex(ValueError, f"both make {made}"):
                uasm.make_headers(r, mcfile.pack_mc(r.mc))

    def test_uasm_refuses_an_op_that_cannot_reply(self):
        # each shape never reaches jend, so its job never replies and holds the ring for ever
        self.refused_overlay("op: seq=CJS next=jargs\n seq=CRTN\n.mapjob $80 op\n", line=5,
                             has="can return (a CRTN at its top level)")
        self.refused_overlay("op: seq=CJS next=jargs\n seq=JZ\n.mapjob $80 op\n", line=5,
                             has="can reach $1001, JZ or an empty word")
        self.refused_overlay("""
            op:     seq=CJS next=jargs
                    seq=CJP cond=Z next=far
            .org $010
            far:    seq=CJP next=jend
            .mapjob $80 op
        """, line=8, has="can reach $1002, JZ or an empty word")    # Z clear: on past the last word into the gap
        self.overlay("op: seq=CJS next=jargs\n seq=CJP next=jend\n.mapjob $80 op\n")

    def test_uasm_refuses_an_op_with_no_way_to_end(self):
        # a job that loops for ever never replies and holds the ring
        self.refused_overlay("op: seq=CJS next=jargs\nlp: seq=CJS next=jnext\n seq=CJP next=lp\n.mapjob $80 op\n",
                             line=6, has="has no way to end")
        self.refused_overlay("""
            op:     seq=CJS next=jargs
                    seq=CJS next=spin
                    seq=CJP next=jend
            spin:   seq=CJP next=spin
            .mapjob $80 op
        """, line=5, has="neither returns nor ends")
        self.overlay("""
            op:     seq=CJS next=jargs
            lp:     seq=CJS next=jnext
                    seq=CJP cond=CZERO next=jend
                    seq=CJP next=lp
            .mapjob $80 op
        """)

    def test_uasm_refuses_jmap_and_cjv_in_bank_1(self):
        self.refused_overlay("op: seq=JMAP\n.mapjob $80 op\n", line=3, has="never uses JMAP")
        self.refused_overlay("op: seq=CJV cond=HOST\n seq=CJP next=jend\n.mapjob $80 op\n", line=3,
                             has="never uses CJV")
        self.refused_overlay("op: seq=CJP next=op host=JOBEND\n.mapjob $80 op\n", line=3,
                             has="never uses HOST JOBEND")

    def test_uasm_sets_needs_bit_0_for_ldptr(self):
        r = self.overlay("""
            op:     a=R13 mi=NOP,OR,ZA vmem=LDPTR unit=B
                    seq=CJP next=jend
            .mapjob $80 op
        """)
        self.assertEqual(r.mc.needs & mcfile.NEED_LDPTR, mcfile.NEED_LDPTR)
        self.assertEqual(uw.decode(r.mc.words[0])["VMEM"], 15)
        self.assertEqual(uw.decode(r.mc.words[0])["NEXT"], 2)             # B
        r = self.overlay("op: vmem=RDB+\n seq=CJP next=jend\n.mapjob $80 op\n")
        self.assertEqual(r.mc.needs, 0)
        s = mcfile.Store()
        s.boot(mcfile.MC(0, 1, [0], [], b"", calls=13))
        s.known_needs = 0                                   # a card without D6 refuses the first
        with self.assertRaises(mcfile.LoadError) as cm:
            s.overlay(mcfile.pack_mc(self.overlay("""
                op:     a=R13 mi=NOP,OR,ZA vmem=LDPTR unit=D
                        seq=CJP next=jend
                .mapjob $80 op
            """).mc))
        self.assertEqual(cm.exception.status, mcfile.E_UCNEED)
        self.refused_overlay("op: a=R13 vmem=LDPTR unit=B seq=CJP next=op\n.mapjob $80 op\n", line=3,
                             has="can't branch")
        self.refused_overlay("op: dsrc=IMM imm=3 mi=NOP,OR,DZ vmem=LDPTR unit=A\n.mapjob $80 op\n", line=3,
                             has="can't branch")
        self.refused_overlay("op: a=R13 vmem=LDPTR\n.mapjob $80 op\n", line=3, has="unit=A, B or D")

    def test_no_table_entry_ends_a_scalar_command(self):
        bank0 = pathlib.Path(__file__).resolve().parent.parent / "ucode" / "bank0.uc"
        r = uasm.assemble(bank0, crom=False)
        self.assertEqual([c.name for c in r.calls][:4], ["jargs", "jrest", "jnext", "jend"])
        self.assertEqual(r.mc.calls, len(r.calls))
        self.refused("""
            .context scalar
            fst:    a=s mi=NOP,OR,ZA host=OPBUF
                    seq=CRTN host=DONE
            .map $02 fst
            .org $080
            .call fst
        """, line=7, has="ends or writes a scalar command")

    def test_job_stack_depth_within_limit(self):
        # bank 0's job operations: JMAP reaches each with the stack empty, and a command served at jnext adds
        # jnext's own call, serve's and the served routine's 2; uasm refuses a deeper one, or one whose helper
        # calls jnext, so the resident microcode assembles only within the Am2910's 5
        bank0 = pathlib.Path(__file__).resolve().parent.parent / "ucode" / "bank0.uc"
        jobs = uasm.assemble(bank0, crom=False).jobs
        self.assertIn("vscatter", [label for label, _, _ in jobs.values()])
        for op, (label, depth, path) in jobs.items():
            self.assertLessEqual(depth, uasm.STACK_DEPTH, f"${op:02X} {label}: {' > '.join(path)}")
        kernel = """
            .bank 0
            idle:   seq=CJS cond=HOST next=serve
                    seq=CJP cond=JOB next=job
                    seq=CJP next=idle
            serve:  seq=CJV
            job:    seq=JMAP
            jnext:  seq=CJP cond=HOST next=jserve
                    seq=CRTN
            jserve: seq=CJS next=serve
                    seq=CRTN
            jend:   seq=CJP next=idle host=JOBEND
            nop:    seq=CRTN host=DONE
            h1:     seq=CJS next=h2
                    seq=CRTN
            h2:     seq=CRTN
            .map $00 nop
            .mapjob $25 op
        """
        r = self.asm(kernel + """
            op:     seq=CJS next=h1                 ; 2 deep
                    seq=CJS next=jnext              ; 1 + jnext's 3: 4
                    seq=CJP next=jend
        """)
        self.assertEqual(r.jobs[0x25][1], 4)
        self.refused(kernel + """
            op:     seq=CJS next=h3                 ; h3 > h4 > h5 > h6 > h1 > h2: 6 deep
                    seq=CJP next=jend
            h3:     seq=CJS next=h4
                    seq=CRTN
            h4:     seq=CJS next=h5
                    seq=CRTN
            h5:     seq=CJS next=h6
                    seq=CRTN
            h6:     seq=CJS next=h1
                    seq=CRTN
        """, line=18, has="goes 6 deep")
        self.refused(kernel + """
            op:     seq=CJS next=elem
                    seq=CJP next=jend
            elem:   seq=CJS next=jnext              ; jnext below the top level: 1 + 1 + 3, within 5
                    seq=CRTN
        """, line=20, has="calls jnext only at its top level")

    def test_uasm_counts_the_counter_among_an_entrys_changes(self):
        # an entry that loads the Am2910's counter, or counts it down, changes it: an overlay can't keep a loop's
        # count there across the call
        r = self.asm("""
            .bank 0
            four:   seq=LDCT count=3
            lp:     seq=RPCT next=lp
                    seq=CRTN
            down:   seq=RPCT next=down
                    seq=CRTN
            none:   seq=CRTN
            .org $080
            .call four
            .call down
            .call none
        """)
        self.assertEqual([(c.name, "ct" in c.changes) for c in r.calls],
                         [("four", True), ("down", True), ("none", False)])
        text = uasm.write_calls(r.calls)
        self.assertIn("four = $0080 depth=0 changes=ct\n", text)
        self.assertEqual({n: "ct" in c.changes for n, c in uasm.read_calls(self.src.write("c.sym", text)).items()},
                         {"four": True, "down": True, "none": False})

    def test_uasm_refuses_a_scalar_routine_that_changes_more_than_jnext_lists(self):
        # a scalar command served at an overlay's jnext must leave what the job keeps: R12-R15, the pointers and
        # the counter
        for word, what in (("a=s b=R12 mi=RAMF,OR,ZA", "R12"), ("vmem=RDA+", "ptrA"), ("seq=LDCT count=2", "ct")):
            with self.subTest(what=what):
                self.refused(f"""
                    .bank 0
                    cmd:    {word}
                            seq=CRTN host=DONE
                    .map $01 cmd
                """, line=5, has=f"changes {what}, which jnext doesn't list")
        self.asm(".bank 0\ncmd: a=s b=R9 mi=RAMF,OR,ZA\n seq=CRTN host=DONE\n.map $01 cmd\n")


if __name__ == "__main__":
    unittest.main()
