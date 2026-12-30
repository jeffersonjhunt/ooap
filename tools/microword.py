#!/usr/bin/env python3
"""microword.py: the OO-AP's 72-bit microword, its fields and their codes (AP6).

    tools/microword.py --header FILE [--commit SHA]     write microword.h, for ooe-6502's microcode engine

This is the one source of the encodings (docs/spec.md, section 8): the microassembler, the simulator (usim.py) and,
through the header it writes, the emulator's engine and later the RTL's package all read it. What each code does is
docs/microword.md; this file holds the numbers. The standard library only.

The microword froze when AP8's kernel ran (the plan's question 4; ooap issue 16): a change here now goes to the
owner first, and is a change to docs/microword.md too.
"""

import argparse
import pathlib
import subprocess
import sys

WIDTH = 72
WORD_BYTES = 9

# name: (most significant bit, least significant bit), bit 71 down to 0 (docs/spec.md, section 8)
FIELDS = {
    "SEQ": (71, 68),
    "COND": (67, 64),
    "NEXT": (63, 52),       # the Am2910's D input: a branch target, or IMM
    "MI": (51, 43),         # the mantissa slices' I8-I0
    "EI": (42, 34),         # the exponent slices' I8-I0
    "A": (33, 30),
    "B": (29, 26),
    "DSRC": (25, 23),
    "ALIGN": (22, 20),
    "CARRY": (19, 17),
    "MSEL": (16, 13),       # with DSRC PROD, the product's part (PROD); otherwise the sign unit's operation (SGN)
    "VMEM": (12, 9),
    "HOST": (8, 5),
    "BANK": (4, 4),
    "BRK": (3, 3),
    "RSEL": (2, 1),         # PROPOSED: the register addresses from REGSEL; was reserved
    "RSVD": (0, 0),         # reserved, 0
}


def width(field):
    hi, lo = FIELDS[field]
    return hi - lo + 1


# The Am2910's sixteen instructions (spec, section 8)
SEQ = {"JZ": 0x0, "CJS": 0x1, "JMAP": 0x2, "CJP": 0x3, "PUSH": 0x4, "JSRP": 0x5, "CJV": 0x6, "JRP": 0x7,
       "RFCT": 0x8, "RPCT": 0x9, "CRTN": 0xA, "CJPP": 0xB, "LDCT": 0xC, "LOOP": 0xD, "CONT": 0xE, "TWB": 0xF}
# the instructions whose result depends on the condition
SEQ_TESTS = {"CJS", "CJP", "PUSH", "JSRP", "CJV", "JRP", "CRTN", "CJPP", "LOOP", "TWB"}
# the instructions that read NEXT as the 2910's D (a branch target, or the counter's load): NEXT can't be IMM there.
# JMAP and CJV take D from the mapping RAM instead (docs/microword.md).
SEQ_USES_NEXT = {"CJS", "CJP", "PUSH", "JSRP", "JRP", "RPCT", "CJPP", "LDCT", "TWB"}
SEQ_LOADS_COUNT = {"PUSH", "LDCT"}

# COND: pass when the source is true (spec, section 8). AODD (ooap issue 46, step 3): pointer A's element index is
# odd, in elements of its width (with 4-byte elements, the high half of a slot; it was PACKED's half)
COND = {"ALWAYS": 0x0, "Z": 0x1, "N": 0x2, "C": 0x3, "V": 0x4, "NORM": 0x5, "ENEG": 0x6, "EZERO": 0x7,
        "STICKY": 0x8, "CZERO": 0x9, "HOST": 0xA, "JOB": 0xB, "Q0": 0xC, "AODD": 0xD, "HALT": 0xE, "NEVER": 0xF}
# the conditions the slice flags give: latched by HOST's FLAGS bit (docs/microword.md)
COND_FLAGS = {"Z", "N", "C", "V", "NORM", "ENEG", "EZERO"}

# The Am2901's instruction, I8-I0: destination (I8-I6), function (I5-I3), source (I2-I0) (spec, section 8)
SRC = {"AQ": 0, "AB": 1, "ZQ": 2, "ZB": 3, "ZA": 4, "DA": 5, "DQ": 6, "DZ": 7}
FUNC = {"ADD": 0, "SUBR": 1, "SUBS": 2, "OR": 3, "AND": 4, "NOTRS": 5, "EXOR": 6, "EXNOR": 7}
DEST = {"QREG": 0, "NOP": 1, "RAMA": 2, "RAMF": 3, "RAMQD": 4, "RAMD": 5, "RAMQU": 6, "RAMU": 7}
DEST_WRITES_RAM = {"RAMA", "RAMF", "RAMQD", "RAMD", "RAMQU", "RAMU"}
DEST_WRITES_Q = {"QREG", "RAMQD", "RAMQU"}
I_NOP = (DEST["NOP"] << 6) | (FUNC["ADD"] << 3) | SRC["AQ"]     # a slice group that does nothing


def slice_i(dest, func, src):
    return (DEST[dest] << 6) | (FUNC[func] << 3) | SRC[src]


def slice_parts(i):
    """(dest, func, src) names of a 9-bit I."""
    def name(table, v):
        return next(k for k, c in table.items() if c == v)
    return name(DEST, (i >> 6) & 7), name(FUNC, (i >> 3) & 7), name(SRC, i & 7)


# DSRC: the D bus's source (spec, section 8; the order is the spec's)
DSRC = {"ZERO": 0, "VMEM": 1, "OPBUF": 2, "CROM": 3, "PROD": 4, "ALIGN": 5, "IMM": 6, "LZC": 7}
DSRC_USES_IMM = {"CROM", "IMM"}

# ALIGN: the barrel shifter's shift of the Y latch, by bits (ooap issue 46, U2); and the multiplier's latches
# (docs/microword.md). Code 5 is reserved.
ALIGN = {"PASS": 0, "RIMM": 1, "LIMM": 2, "REXP": 3, "LLZC": 4, "LDMA": 6, "LDMB": 7}
ALIGN_USES_IMM = {"RIMM", "LIMM"}
ALIGN_SHIFTS = {"RIMM", "LIMM", "REXP", "LLZC"}
ALIGN_MAX_BITS = 40

# CARRY: the slices' carry-in and their shift fill (docs/microword.md): name -> (code, carry-in, fill)
CARRY = {"Z": (0, "0", "0"), "ONE": (1, "1", "0"), "C": (2, "C", "0"), "F1": (3, "0", "1"),
         "FS": (4, "0", "STICKY"), "FCO": (5, "0", "COUT"), "FN": (6, "0", "SIGN"), "ONEF1": (7, "1", "1")}

# PROD: MSEL's meaning with DSRC PROD (ooap issue 46, U1), the part of the one-cycle 32 x 32 product of MA's and
# MB's bits 39-8 that goes on D (docs/microword.md): HI40 the unsigned product's bits 63-24 at D's 39-0, its bits
# 23-0 ORed into sticky; FIX the signed product's bits 47-16, LO32 its bits 31-0 (the same signed or unsigned),
# HI32 the signed product's bits 63-32, each at D's 39-8. Codes 4-15 are reserved.
PROD = {"HI40": 0, "FIX": 1, "LO32": 2, "HI32": 3}

# SGN: MSEL's meaning when DSRC isn't PROD, the sign unit's operation (docs/microword.md). DSTEP (U3) and TSTLT (U5)
# came with ooap issue 46; 13-15 are reserved.
SGN = {"KEEP": 0, "COPY": 1, "NEG": 2, "CLR": 3, "SET": 4, "XOR": 5, "XBAR": 6, "INV": 7, "N": 8,
       "TSTA": 9, "TSTX": 10, "DSTEP": 11, "TSTLT": 12}
SGN_WRITES = {"COPY", "NEG", "CLR", "SET", "XOR", "XBAR", "INV", "N"}
SGN_FLAG = {"TSTA", "TSTX", "TSTLT"}     # these set the N flag's latch, with HOST's FLAGS

# The crossbar's format latch: FMT's codes 0-7, then its own (docs/microword.md, "The crossbar"). 14-15 are reserved.
FMT_LATCH = {"INT32HI": 8, "ARGS": 9, "BYTE": 10, "RAWS": 11, "RAWU": 12, "ARGS2": 13}

# VMEM: vector memory and the address units (docs/microword.md). Codes 9-14 are 1-6 with the pointer stepped.
VMEM = {"NONE": 0, "RDA": 1, "RDB": 2, "RDD": 3, "WRA": 4, "WRB": 5, "WRD": 6, "LDROM": 7, "LDFMT": 8,
        "RDA+": 9, "RDB+": 10, "RDD+": 11, "WRA+": 12, "WRB+": 13, "WRD+": 14, "LDPTR": 15}
# LDPTR (ooap issue 29, D6; decided by the owner 2026-12-29): the unit it loads is NEXT's low 2 bits
LDPTR_UNITS = {"A": 1, "B": 2, "D": 3}

# HOST: bit 3 latches the slice flags; bits 2-0 an action (docs/microword.md)
HOST_FLAGS = 0x8
HOST = {"NONE": 0, "OPBUF": 1, "TEXT": 2, "DONE": 3, "ERR": 4, "CLRSTK": 5, "ENDEL": 6, "JOBEND": 7}

# RSEL (PROPOSED): 1 A from REGSEL's s, 2 B from REGSEL's d, 3 both
RSEL = {"NONE": 0, "AS": 1, "BD": 2, "BOTH": 3}

# The register file's split (spec, section 8)
HOST_REGS = range(0, 8)
SCALAR_SCRATCH = range(8, 12)
JOB_SCRATCH = range(12, 16)

# A word that does nothing and goes on: CONT, both slice groups NOP, every other field 0
DEFAULTS = {f: 0 for f in FIELDS}
DEFAULTS.update(SEQ=SEQ["CONT"], MI=I_NOP, EI=I_NOP)


def encode(fields):
    """A dict of field -> int (missing fields take DEFAULTS) to the 72-bit word."""
    word = 0
    for name, value in {**DEFAULTS, **fields}.items():
        if name not in FIELDS:
            raise KeyError(f"no field {name}")
        w = width(name)
        if not 0 <= value < 1 << w:
            raise ValueError(f"{name}: {value} isn't {w} bits")
        word |= value << FIELDS[name][1]
    return word


def decode(word):
    """The 72-bit word to a dict of field -> int."""
    if not 0 <= word < 1 << WIDTH:
        raise ValueError("a microword is 72 bits")
    return {name: (word >> lo) & ((1 << (hi - lo + 1)) - 1) for name, (hi, lo) in FIELDS.items()}


def to_bytes(word):
    """Nine bytes, most significant first: bit 71 is the first byte's bit 7 (contracts/firmware.md)."""
    return word.to_bytes(WORD_BYTES, "big")


def from_bytes(b):
    return int.from_bytes(b, "big")


def header(commit="unknown"):
    """microword.h: the fields' positions and widths, and every code, for a C or C++ engine."""
    out = ["/* microword.h: the OO-AP's microword, made by ooap's tools/microword.py. Don't edit it. */",
           f"/* ooap commit {commit}; what each code does is ooap's docs/microword.md */",
           "#ifndef OOAP_MICROWORD_H", "#define OOAP_MICROWORD_H", "",
           f"#define OOAP_UW_WIDTH {WIDTH}", f"#define OOAP_UW_BYTES {WORD_BYTES}", ""]
    for name, (hi, lo) in FIELDS.items():
        out.append(f"#define OOAP_UW_{name}_SHIFT {lo}")
        out.append(f"#define OOAP_UW_{name}_WIDTH {hi - lo + 1}")
    tables = [("SEQ", SEQ), ("COND", COND), ("SRC", SRC), ("FUNC", FUNC), ("DEST", DEST), ("DSRC", DSRC),
              ("ALIGN", ALIGN), ("CARRY", {k: v[0] for k, v in CARRY.items()}), ("PROD", PROD), ("SGN", SGN),
              ("FMT", FMT_LATCH),
              ("VMEM", {k.replace("+", "_STEP"): v for k, v in VMEM.items()}), ("HOST", HOST), ("RSEL", RSEL)]
    for prefix, table in tables:
        out.append("")
        out += [f"#define OOAP_{prefix}_{k} {v}" for k, v in table.items()]
    out += [""] + [f"#define OOAP_LDPTR_UNIT_{k} {v}" for k, v in LDPTR_UNITS.items()]
    out += ["", f"#define OOAP_HOST_FLAGS {HOST_FLAGS}", f"#define OOAP_ALIGN_MAX_BITS {ALIGN_MAX_BITS}", "",
            "#endif", ""]
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--header", type=pathlib.Path, required=True, help="write microword.h here")
    ap.add_argument("--commit", help="the ooap commit to name (default: HEAD, or unknown)")
    args = ap.parse_args(argv)
    commit = args.commit
    if commit is None:
        r = subprocess.run(["git", "-C", str(pathlib.Path(__file__).resolve().parent), "rev-parse", "HEAD"],
                           capture_output=True, text=True)
        commit = r.stdout.strip() if r.returncode == 0 else "unknown"
    args.header.write_text(header(commit))
    return 0


if __name__ == "__main__":
    sys.exit(main())
