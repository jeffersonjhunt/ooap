# Contract (d): GW-BASIC's reference data

**Version 0.1, draft (AP2, 2026-12-06).** Before 1.0 this contract changes freely, each change in the change log
below; from `ooap-1.0` it only grows ([the plan, section 3](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#3-the-contracts)). The first data come
from oodos at APD1 and are committed here at AP4 (2026-12-07): [`gwbasic/`](../gwbasic/README.md). AP4's
proposals were ruled on by the owner on 2026-12-07, all six as proposed: [below](#ruled-at-ap4-the-owner-2026-12-07).

The OO-AP's MBF mode with SINGLE promises GW-BASIC's own answers, bit for bit. These data are those answers: GW-BASIC's
results for the vectors' operands, computed, for the first data, by oodos 1.x's GW-BASIC (the OO-1's translation of
Microsoft's GW-BASIC, then `oodos/gwbasic/` in the oodos repository, now oobasic's) on the emulated 6502; a new set is
OOBASIC's, the same translation carried to the 65816, in the oobasic repository. ooap's reference model is held to them,
and so, through the vectors, is every build.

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

- **By a GW-BASIC test runner.** The first data were made by oodos's (`oodos/gwbasic/test/run6502.cpp`, in a mode APD1
  added); oodos's GW-BASIC has since gone to the oobasic repository, and a new set is made there, by `make ooap-data
  OOAP=<an ooap checkout> OUT=<a folder>` (`test/ooap_data.py`, which runs `test/run816.cpp --ooap-operands`). Either
  runner reads a vectors file of contract (c)'s format and writes a file of this contract's format with the same records
  in the same order, each answered by GW-BASIC's own routines (`res/math1.s` and its neighbours, `p1/fout.s` for STR$,
  `p1/fin.s` for VAL).
- **The operands are the vectors'**: the small set's MBF32 and MBF64 files for these operations, chosen by AP3.
- **It is data, not a build step.** Nothing here builds from oodos or oobasic. A new set is made by a run in
  oobasic, at the owner's word, and committed here by a branch of its own (AP4 is the first).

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
  measurement of real 3.22 differ, 3.22 wins. No case is known now (the owner, 2026-12-07; item 5
  below). FMUL's negative overflow after `$AEXPS`, where the port gave +max and 3.22 gives −max
  ([docs/ref.md, "Checked against real GW-BASIC 3.22"](../docs/ref.md#checked-against-real-gw-basic-322-2026-12-06)),
  was fixed in oodos `6b7db2d`, and the port now gives −max, as 3.22 does; AP4's data hold it.
- **Names:** `gwbasic/<set>/<operation>-<format>.gwb`, the vectors' set and name (the owner, 2026-12-07; item 4
  below); `gwbasic/README.md` lists them with their sums, the oodos commit and the ooap tag and commit answered.

**PROPOSED:** the whole layout above; in particular that the data reuse contract (c)'s records rather than a format
of their own, and the error mapping.

## Ruled at AP4 (the owner, 2026-12-07)

**Decided by the owner on 2026-12-07** ("as recommended, merge AP4"): all six as AP4 proposed them. AP4's test
(`ref/test_gwbasic.py`) applies 1-3 and fails on any other difference; a later ruling changes the test, never the
data.

**The first data.** oodos main `d4487f1` (APD1, merged), `make -C oodos/gwbasic ooap-data` against ooap's
`ooap-0.1` tag: 16 files, 843 records, in `gwbasic/edge/` and `gwbasic/basic/`; `gwbasic/SHA256SUMS`'s own sha256 is
`5158da5ee5d799f49ce928c415be1cee2f1c0b5153f4befa070fd9f2a0a3e437`. `ref.exact` gives the same value as GW-BASIC on
841 records. The two others are items 1 and 2.

1. **CSNG of the double −max (`edge/fld-mbf64.gwb` #14, A `ffffffffffffffff`): its sign is GW-BASIC's undefined
   (stale BH).** CSNG's overflow is signed by DOINF from whatever BH holds when it's reached. That is left over from
   the routine before, not set by CSNG: GW-BASIC gives +max when CSNG runs alone, as the runner does, and −max
   after an FMUL. The record stays in the data, with GW-BASIC's +max and OVF. A comparison takes its magnitude and
   its flags and not its sign. `ref` gives −max with OVF, and keeps it.
2. **CSNG of an exponent of 0 with mantissa bits (`edge/fld-mbf64.gwb` #17, A `ffffffffffffff00`): `ref` keeps
   "exponent 0 is 0", and GW-BASIC's answer is a known difference.** GW-BASIC rounds the mantissa bits that lie
   behind the zero exponent, and the carry gives `00008001` (−2^-128); `ref` gives 0, as every load of an MBF zero
   does ([docs/ref.md](../docs/ref.md), "An MBF zero is its exponent byte alone"). A comparison expects exactly
   these two answers for this record.
3. **INEXACT is an allowed difference in flags only, as UNF is.** The card sets INEXACT on an MBF64 load that loses
   bits; GW-BASIC has no such flag, so its records have none. A build or `ref` may set INEXACT where the record has
   none; the value must still match. (AP4's data: 16 CSNG records differ only in it, and 10 FSUB, FMUL and FDIV
   records only in UNF.)
4. **APD1's choices, adopted as this contract's wording:**
   - **the names** are `gwbasic/<set>/<operation>-<format>.gwb`, the set the vectors' (`edge`, `basic`), since
     `<operation>-<format>` alone names a file in each set;
   - **FLD** keeps only the records this contract covers: from MBF32 those stored to MBF64 (CDBL), from MBF64 those
     stored to MBF32 (CSNG). The header's record count is the count kept, so the file has fewer records than its
     vectors file;
   - **a zero result** is written as all-zero bytes, as the card stores 0, not with GW-BASIC's leftover mantissa
     bytes;
   - **the build field** (+72-103) reads `GW-BASIC for the OO-1`;
   - **the ooap commit** whose vectors were answered goes in `gwbasic/README.md`, with the tag, since the header has
     no field for it (the CRC-32 at +106-109 ties each file to its vectors file);
   - **the version bytes** (+8, +9) are this contract's, 0.1.
5. **The known case is gone:** "Real GW-BASIC 3.22 is the final word" no longer names FMUL's negative overflow after
   `$AEXPS`, which oodos fixed in `6b7db2d` (above).
6. **ATOF's text is 23 characters at most for now.** The runner takes an ATOF input of up to 23 characters, while
   contract (c)'s text field allows 31. There are no FTOA or ATOF vectors at `ooap-0.1`, so nothing is lost yet; the
   limit is to be raised to 31 in oodos when AP5 brings those vectors.

The rest is as it was: FCMP and FSQRT aren't in this contract's table, and FTOA and ATOF come with AP5.

## How they are used

- **`ref.exact`** against them bit for bit (AP4): a difference is a finding in the reference model's MBF rule, never
  a change to the data.
- **The builds** through the vectors: the MBF32 vectors under SINGLE carry the same answers.
- **ooe-6502's `test_ooap_gwbasic`** takes them in its vendored folder.
- **When GW-BASIC is ported to the OO-2** and its math routines change, APD1's mode is run against the port too, and
  this contract gains a set beside the OO-1's; the OO-1's isn't replaced.

## Change log

- **AP5 (2026-12-18), no new data:**
  - `ref.gwtext` models STR$ and VAL from Microsoft's source, and the vectors carry FTOA's and ATOF's records.
  - A trial with OOBASIC's run816 (oobasic `63aea4b`) agreed on all of them
    ([docs/ref.md](../docs/ref.md#what-ap5-adds-2026-12-18)).
  - STR$ and VAL as data come from OOBASIC's run816 (oodos's run6502 is gone from oodos's `main`), on a branch of
    their own, at the owner's word (the owner, 2026-12-18).

- **0.1, AP4 (2026-12-07):** the first data, in `gwbasic/` (oodos `d4487f1`, against `ooap-0.1`'s vectors), and
  `ref.exact` checked against them bit for bit (`ref/test_gwbasic.py`). The six items "Ruled at AP4",
  decided by the owner on 2026-12-07 as proposed; the test applies 1-3. The header and the records are
  unchanged (item 4 renames the files only), and before 1.0 a contract changes freely, so the version stays
  0.1. `contracts/VERSIONS` now lists gwbasic 0.1, which the next release carries.

- **0.1, AP3 (2026-12-06):** underflow an allowed difference in flags only: the value matches, and UNF may be set
  where GW-BASIC reports nothing (the owner). The version stays 0.1.
- **0.1 (2026-12-06, AP2):** first draft: the operations, how oodos makes the data, contract (c)'s format with its
  own header fields. PROPOSED: the layout and the error mapping.
