# Contract (c): the test vectors

**Version 0.3, draft (ooap issue 46, 2026-12-30; 0.2 at AP7, 2026-12-18; 0.1 at AP2, 2026-12-06).** Before 1.0 this contract changes freely, each change in the change log
below; from `ooap-1.0` it only grows ([the plan, section 3](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#3-the-contracts)). The first vectors
are made at AP3, by `vecgen.py` from the reference model.

The vectors are what every build of the OO-AP is held to: the model in ooe-6502, the RTL's cocotb and Verilator
testbenches, a real card's `APTEST`, and oocc's software float. This contract is their file format, what a record
asks of a build, and where the files live.

## What 0.1 covers

**Scalar operations:** every scalar command, loads and stores in each format, with both rounding modes, with and
without SINGLE. **Jobs** (0.2, AP7; 0.3 for host 0.4's 44-byte JOB): every job operation the reference runs,
element by element, with element widths, strides, rows and pitches, the address modes, ACC, COMPLEX, SAT and
UNSIGNED, the integer formats' exact arithmetic, exceptions and the refusals, in records of their own
([below](#job-files-02)).

## A file

A file is a 128-byte header and then fixed-size records, all little-endian. A file covers one operation in one mode.

**The header**

| Bytes | What |
|---|---|
| +0-7 | the magic, `OOAPVEC` and a 0 byte |
| +8 | this contract's major |
| +9 | its minor |
| +10-11 | the header's length, 128 |
| +12-13 | a record's length, 96 |
| +14-15 | flags: bit 0, the records carry cycle counts; the rest 0 |
| +16-17 | the operation (below) |
| +18 | the mode: CONTROL's ROUND (bit 4) and SINGLE (bit 7), as CONTROL holds them; the other bits 0 |
| +19 | the operands' format (contract (a)'s codes) |
| +20-23 | the records |
| +24-31 | the seed of the random operands, 0 for a file of chosen cases only |
| +32-71 | the ooap commit that made the file, 40 hex digits in ASCII: the commit `vecgen.py` ran at, so the commit that adds the files comes after it |
| +72-103 | the set's name, ASCII, NUL-padded: `basic`, `edge`, `sweep-1`, … |
| +104 | the source: 1 ooap's reference model; 2 GW-BASIC ([contract (d)](gwbasic.md)) |
| +105-127 | reserved, 0; contract (d) gives some of them a meaning in its own files |

**The operation** is the mapping RAM's index: a scalar command's CMD (`$00-$3F`, without the `$40` bit), or `$100`
plus a job operation (vectors 0.2). A load and store pair, a format's round trip, is FLD (`$01`): the operand loaded
by its format and the result stored by the record's result format.

**A record** (96 bytes)

| Bytes | What |
|---|---|
| +0-1 | the operation, as the header's |
| +2 | the mode, as the header's |
| +3 | the operands' format |
| +4-11 | operand A, in its format, padded with zeros to 8 bytes: R[d]'s value before the command, or OPBUF's 8 bytes for the fixed-point commands |
| +12-19 | operand B, the same: the source (OPBUF, loaded by FMT) |
| +20-27 | the expected result, in the result's format, padded: R[d] stored, OPBUF after FST, OPBUF[0] after FCMP, OPBUF[0-3] after the fixed-point commands |
| +28-35 | a second expected result: R[d+1] after FATAN2; 0 otherwise |
| +36 | the expected ERRCODE: the command's, ORed with that of the FST that stores its result (AP3); for FLD's round trip, the load's and the store's |
| +37 | the exactness: 0, the result must match bit for bit; *n* (1-255), it must be within *n* ulps of +20-27, which is then the true value correctly rounded |
| +38 | the result's format; FCMP's is INT8 (2), its `$FF`, `$00` or `$01` |
| +39 | reserved, 0 |
| +40-43 | the expected microcycles, 0 when not fixed |
| +44-47 | reserved, 0 |
| +48-79 | text, 32 bytes, NUL-padded: FTOA's expected TEXT, or ATOF's input |
| +80-95 | reserved, 0 |

- **What a build does with a record:** load A into R[d] (by FLD with the operands' format), put B in OPBUF with FMT
  the operands' format, set CONTROL to the mode, write CMD, wait for BUSY to clear, then compare: the result (stored
  by FST with the result's format), the second result, ERRCODE (read after the command and after the FST, ORed),
  and TEXT for FTOA. A unary command reads B only;
  FLD's round trip reads A only (its load is the step under test); FTOA reads A, and ATOF the text.
- **Exactness 0** is the rule for everything bit-exact in [the plan's section 5](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#what-done-means-for-each-operation):
  the basic operations, the conversions, fixed point, and the transcendentals against `ref.card`. **Exactness *n*** is
  for a bound against the true value (`ref.exact`), so a transcendental has two files: its bits, and its bound.
- **Cycle counts** are checked only by the builds the plan holds to them (the microcode engine against the RTL);
  the HLE checks them against its bound for the operation, never exactly.

## Job files (0.2)

**Decided (AP7, the owner, 2026-12-18):** 0.2 adds job files beside 0.1's scalar files, whose layout, and whose headers, are unchanged:
a reader of 0.2 reads both. A job file is the same 128-byte header and then job records, each carrying its own
length, since a job's handles differ in size. **0.3** (ooap issue 46) changes the job record in place for host
0.4's 44-byte JOB; no 0.2 job file is kept, since no OO-AP has shipped.

**The header's differences:**

- +9, the minor, is 3 (2 at 0.2);
- +12-13, a record's length, is 0: each record gives its own;
- +16-17, the operation, is `$100` plus the job operation; `$1FF` for the file of refusals, `refused-mbf.vec`,
  whose records each name their own;
- +19, the operands' format, is `$FF`: each record names its own;
- +72-103, the set, is `job`.

**A job record**

| Bytes | What |
|---|---|
| +0-1 | the operation, `$100` plus JOB's OP |
| +2 | the mode: CONTROL's ROUND and SINGLE, set before the JOB is sent |
| +3 | the elements' format, JOB's +3 (FMT) |
| +4-7 | the record's length in bytes |
| +8-51 | the JOB's 44 bytes (host 0.4), as the command ring holds them after the protocol's header |
| +52-55 | reserved, 0 |
| +56-95 | R0-R7 before the job, each in MBF40 (5 bytes), which holds any register's value exactly |
| +96-135 | R0-R7 after it, the same |
| +136 | the REPLY's status: 0, `E_OVF`-`E_OPERR`, `E_BADJOB`, `E_NOUCODE`, or the protocol's `E_HANDLE` (3) or `E_RANGE` (13) |
| +137 | the handles that follow, *n* |
| +138-139 | the REPLY's +0-1: the elements done |
| +140-141 | its +2-3: the first exception's element, `$FFFF` with none |
| +142-143 | reserved, 0 |
| +144-147 | the expected microcycles, 0 when not fixed |
| +148-151 | reserved, 0 |
| +152 on | *n* handles, in ascending order: +0-1 its name (the host's, MEM_ALLOC's), +2-3 its size in slots, +4-7 reserved 0, then its bytes before the job (size × 8), then its bytes after it |

- **What a build does with a record:** MEM_ALLOC each handle by its name and size, MEM_WRITE its bytes before; set
  R0-R7 by FLD from MBF40 with CONTROL at the record's mode (the values are of the mode's width, so the loads are
  exact); send the JOB without QUIET; wait for its REPLY; then compare the REPLY's status and results, R0-R7 (by
  FST to MBF40), and every handle's bytes (MEM_READ) with the record's after. A handle the JOB names that the record
  doesn't list doesn't exist: the build leaves it free, and the record expects `E_HANDLE`. A refused job's after is
  its before.
- **Exactness** is 0 for every job record: each element is bit for bit `ref.jobs`'s, the transcendentals
  `ref.card`'s.
- **Names:** `job/<operation>-<mode>.vec`, the operation by its contract (a) name in lower case: `job/vadd-ne.vec`.
  VFXRECIP and SYNC have mode `mbf` alone, which they ignore. The refusals of operations and their arguments are
  in each operation's `mbf` file, and those of no one operation in `job/refused-mbf.vec`. The integer formats'
  cases are in each operation's `mbf` file, since their arithmetic doesn't take the mode; VSUM's, VDOT's, VMAX's
  and VMIN's are in every mode's, since R[s] takes their result as FLD loads it and SINGLE rounds it.

## Where they live

- **The small set** is committed in this repository's `vectors/`, 4 MB at most in all (2 MB until AP5): the chosen edge cases (0,
  ±max, the smallest exponent, overflow, underflow, total cancellation, alignment of 40 bits or more, ties for
  nearest-even, every integer boundary, the fixed-point clamp on both sides) and a few thousand seeded random cases
  an operation.
- **The large seeded sweeps** go to `s3://assets.oneoffendeavors.com/ooap/vectors/<major>.<minor>/`, each with a
  `.sha256` beside it, and are made only on the owner's word. A suite that wants them and lacks them skips (exit
  77).
- **Names:** `<set>/<operation>-<mode>-<format>.vec`, the operation by its contract (a) name in lower case:
  `edge/fadd-mbf-single-mbf32.vec`. The mode is `mbf` or `ne`, with `-single` under SINGLE.
- **AP3's small set:** two sets, `edge` (chosen cases, seed 0) and `basic` (seeded random). FADD,
  FSUB, FMUL, FDIV, FCMP, FSQRT, FINT and FTRUNC each have a file per mode for MBF32, IEEE32 and MBF40. FLD has a
  file per mode for each of the eight formats, each operand stored in all eight. FXMUL, FXDIV and FXRECIP have one
  file each, in mode `mbf`, which they ignore. That is 262 files and 1.78 MB, so the cap rises to 4 MB at AP5, for
  the transcendentals (the owner, 2026-12-06). MBF mode's FADD, FSUB, FMUL and FDIV records are GW-BASIC's steps
  (`ref.gw`), exact like the rest.
- **AP5's additions:**
  - FTOA and ATOF in `edge` and `basic`, exactness 0, TEXT compared byte for byte up to its NUL, every input text
    23 characters at most:
    - in mode `mbf-single` with MBF32, GW-BASIC's STR$ and VAL (`ref.gwtext`);
    - ATOF and FTOA in `mbf` and `ne` with MBF40 and `ne-single` with MBF32: the
      correctly rounded read and the fewest digits (docs/ref.md).
  - The set `bound`: FSIN, FCOS, FTAN, FATAN, FATAN2, FEXP and FLN in every mode, chosen and seeded cases in one
    file. The format is MBF40, or MBF32 under SINGLE.
    - A record's result is the true value rounded once, and its exactness is 1. FTAN has 2 where |cos x| < 2^-8
      (the owner, 2026-12-18).
    - FATAN2's magnitude is RESULT2, exact.
    - FSIN, FCOS and FTAN stay within |x| ≤ 2^20, the hardest reductions included.
  - The set `card`: `bound`'s operands answered by `ref.card`, exactness 0: the bits every build gives.
- **AP7's additions:** the set `job`, one file an operation and mode: a plain run, PACKED with half offsets and
  strides of 2 and −2, a result overlapping its operand one element on (with ACC where the operation takes it),
  COMPLEX where it does, the edges and their exceptions, and each operation's own cases (a sum whose order changes
  its bits, VMAX's ties, VGATHER's indices out of range, MATMUL's and MAT4's shapes, the FFT's three passes, BITREV in
  place, FTOA's and ATOF's texts). Handles are a few slots, so the set stays small.
- **0.3's (ooap issue 46):** the job records carry host 0.4's 44-byte JOB. 0.2's PACKED cases are 4-byte elements
  (WIDTHS) at the same element indices, and VFXMUL's and VFXDIV's are VMUL's and VDIV's on FIXED. Added: the
  integer formats on each operation with an integer rule (INT8 wrapping, INT16 unsigned, INT32 saturating,
  FIXED, their edges; PARAM's product shift and its rounding; SAXPY's ACC; VCONV between the integer, fixed and
  float formats; VSUM's and VDOT's guard bits); rows and pitches (a transpose by a 2-D VCOPY, rows of bytes with a
  negative pitch, MATMUL's sizes from ROWS, PARAM and COUNT, one 200 wide); circular and bit-reversed operands (an
  FFT pass reordering as it loads); byte and halfword elements (VGATHER through a byte-indexed palette); and host
  0.4's refusals; and host 0.4's new operations, VABS to VRAND, on the floats in every mode that takes them and on the
  integer formats in `mbf` (VRAND's in every mode, for its state's write-back), with masks empty and full, indices
  repeated and out of range, a filter over a circular A and a zero seed. The shifts and the bitwise operations, the
  integer formats alone, have mode `mbf` alone. FXDIV's scalar records follow FixedDiv's answers and flags where id's code has none (host 0.4,
  D1); the scalar records' layout and headers are 0.1's.
- **A file's commit** is the commit it was made at. It keeps that commit while the model would make the same
  records, so contract (d)'s data, which name a vectors file by its CRC-32, stay tied to it.
- **The self-check:** `tools/vecgen.py --check vectors` makes each file again with the commit it names, and
  compares every file byte for byte; `tools/check.sh` runs it.
- **`vectors/README.md`** lists the files with their sums (`vectors/SHA256SUMS` holds them for `sha256sum -c`),
  and records each transcendental's error distribution at each microcode release: recorded, never asserted beyond
  the plan's bounds.
- **Consumers** take the small set in their vendored folder (`make_vendor.py`, AP3) and the sweeps by their sums.

## Change log

- **0.3 (2026-12-30, ooap issue 46), with host 0.4, changed in place** (no OO-AP has shipped): the job record carries
  the 44-byte JOB at +8-51, so R0-R7 move to +56 and +96, the REPLY to +136-141, the microcycles to +144 and the
  handles to +152, and a job file's header names minor 3. The set `job` gains the integer formats, rows and
  pitches, the address modes and host 0.4's refusals, and host 0.4's new operations (VABS to VRAND); VFXMUL's and
  VFXDIV's files go with the operations.
  FXDIV's scalar records carry FixedDiv's flags and D1's answers; the scalar records' layout is unchanged.

- **0.2, AP7 (2026-12-18), decided by the owner:** job files: the header's record length 0 and format `$FF`, the job record
  with the JOB, R0-R7 before and after, the REPLY, and each handle's bytes before and after; the set `job`. The
  scalar files are unchanged, their headers still 0.1's, so contract (d)'s CRCs of them hold.

- **0.1, AP5 (2026-12-18):**
  - FTOA's and ATOF's records, and the set `bound` for the transcendentals.
  - The cap is 4 MB, as decided at AP3.
  - Each file keeps the commit it was made at while its records don't change. A header's commit is now the
    commit its file was made at, not one commit for the whole set.
  - FTAN's 2 ulps where |cos x| < 2^-8, and the set `card` (the owner, 2026-12-18).
  - FTOA and ATOF in the other modes, FTOA's digits at most 10 at 24 bits and 11 at 32 (the owner, 2026-12-18).
  - The layout is unchanged, so the version stays 0.1.

- **0.1, AP3 (2026-12-06):** the first files, from `ref.exact` and, for MBF mode's arithmetic, `ref.gw`. Decided by
  the owner: a record's ERRCODE the command's ORed with its FST's; the header's commit the one `vecgen.py` ran
  at; FCMP's result INT8; the fixed-point files in mode `mbf`; the sets `edge` and `basic`, with `SHA256SUMS`; the
  cap raised to 4 MB at AP5. The layout is unchanged, so the version stays 0.1.
- **0.1 (2026-12-06, AP2):** first draft: the header, the 96-byte scalar record, exactness by bits or by ulps of
  the true value, the small set here and the sweeps on S3. PROPOSED: the whole layout; job vectors at 0.2.
