# Contract (d): GW-BASIC's reference data

**Version 0.1, draft (AP2, 2026-12-06).** Before 1.0 this contract changes freely, each change in the change log
below; from `ooap-1.0` it only grows ([the plan, section 3](../docs/plan.md#3-the-contracts)). The first data come
from oodos at APD1 and are committed here at AP4.

The OO-AP's MBF mode with SINGLE promises GW-BASIC's own answers, bit for bit. These data are those answers:
GW-BASIC's results for the vectors' operands, computed by oodos 1.x's GW-BASIC (the OO-1's translation of
Microsoft's GW-BASIC, `oodos/gwbasic/` in the oodos repository) on the emulated 6502. ooap's reference model is held
to them, and so, through the vectors, is every build.

## What they cover

In MBF mode with SINGLE (CONTROL `$80`), the operands MBF32 unless the row says otherwise:

| Operation | GW-BASIC's | The record's operation |
|---|---|---|
| FADD, FSUB, FMUL, FDIV | `+`, `-`, `*`, `/` on singles | `$08`, `$09`, `$0A`, `$0B` |
| MBF32 to MBF64 | CDBL | FLD (`$01`), the operands' format MBF32, the result's MBF64 |
| MBF64 to MBF32 | CSNG | FLD (`$01`), the operands' format MBF64, the result's MBF32 |
| FIX | FIX | FTRUNC (`$11`) |
| INT | INT | FINT (`$10`) |
| STR$ | STR$ | FTOA (`$30`): the text GW-BASIC makes, its leading space or sign included |
| VAL | VAL | ATOF (`$31`): the text in, GW-BASIC's single out |

Doubles' arithmetic, the transcendentals and PRINT USING aren't covered: the card doesn't do doubles in v1, and its
transcendentals are CORDIC's, not GW-BASIC's (the plan's question 10).

## How they are made

- **By oodos's GW-BASIC test runner** (`oodos/gwbasic/test/run6502.cpp`), in a mode APD1 adds: it reads a vectors
  file of contract (c)'s format and writes a file of this contract's format with the same records in the same
  order, each answered by GW-BASIC's own routines (`res/math1.s` and its neighbours, `p1/fout.s` for STR$,
  `p1/fin.s` for VAL).
- **The operands are the vectors'**: the small set's MBF32 and MBF64 files for these operations, chosen by AP3.
- **It is data, not a build step.** Nothing here builds from oodos. A new set is made by a run in oodos, at the
  owner's word, and committed here by a branch of its own (AP4 is the first).

## The file

**The format is contract (c)'s:** its 128-byte header and its 96-byte records, so the same reader takes both. What
differs:

| Header bytes | In a GW-BASIC file |
|---|---|
| +0-7 | the magic, `OOAPGWB` and a 0 byte |
| +32-71 | the oodos commit that made the data, 40 hex digits in ASCII |
| +72-103 | the GW-BASIC build that answered, ASCII, NUL-padded, as its sign-on names it |
| +104 | the source: 2 |
| +105 | the runner's mode's version: 1 |
| +106-109 | the CRC-32 of the vectors file whose operands it answers |
| +110-127 | reserved, 0 |

- **Each record** keeps its vectors record's operation, mode, formats, operands and text input, and holds
  GW-BASIC's answer in the expected result (or the text, for STR$), with exactness 0.
- **ERRCODE** in a record is GW-BASIC's error mapped to the card's bits: "Overflow" is OVF, "Division by zero" DZ,
  and an "Illegal function call" OPERR; with none, 0. Where GW-BASIC goes on after an overflow with ±max, as it
  does, the record has that result.
- **Underflow is an allowed difference, in flags only** (the owner, 2026-12-06). GW-BASIC flushes an underflow to 0
  with no error, so its record's ERRCODE is 0, while the card, and the vectors, set UNF. A build or `ref` compared
  with these data must give the same value, and may set UNF where the record has none. Every other bit of ERRCODE
  must match.
- **Real GW-BASIC 3.22 is the final word** (the owner, 2026-12-06). Where data from oodos's port and a
  measurement of real 3.22 differ, 3.22 wins. One case is known: FMUL's negative overflow after `$AEXPS`, where the
  port gives +max and 3.22 gives −max
  ([docs/ref.md, "Checked against real GW-BASIC 3.22"](../docs/ref.md#checked-against-real-gw-basic-322-2026-12-06)).
- **Names:** `gwbasic/<operation>-<format>.gwb`, as the vectors' names; `gwbasic/README.md` lists them with their
  sums and the oodos commit.

**PROPOSED:** the whole layout above; in particular that the data reuse contract (c)'s records rather than a format
of their own, and the error mapping.

## How they are used

- **`ref.exact`** against them bit for bit (AP4): a difference is a finding in the reference model's MBF rule, never
  a change to the data.
- **The builds** through the vectors: the MBF32 vectors under SINGLE carry the same answers.
- **ooe-6502's `test_ooap_gwbasic`** takes them in its vendored folder.
- **When GW-BASIC is ported to the OO-2** and its math routines change, APD1's mode is run against the port too, and
  this contract gains a set beside the OO-1's; the OO-1's isn't replaced.

## Change log

- **0.1, AP3 (2026-12-06):** underflow an allowed difference in flags only: the value matches, and UNF may be set
  where GW-BASIC reports nothing (the owner). The version stays 0.1.
- **0.1 (2026-12-06, AP2):** first draft: the operations, how oodos makes the data, contract (c)'s format with its
  own header fields. PROPOSED: the layout and the error mapping.
