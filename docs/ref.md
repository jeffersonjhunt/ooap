# The reference model's rules

**Status: AP3, decided (the owner, 2026-12-06); AP5's additions below, decided (the owner, 2026-12-18); AP7's jobs, for the owner's review.** These are the rules the reference model rounds by, written down
as contract (a) says the model would ([contracts/host.md, "Rounding"](../contracts/host.md#rounding)). There are two
paths:

- **`ref.exact`** ([ref/exact.py](../ref/exact.py)) computes a true value and rounds it once.
- **`ref.gw`** ([ref/gw.py](../ref/gw.py)) is MBF mode's arithmetic: GW-BASIC's own steps, each cited to its
  routine's lines.

This page also records what GW-BASIC's routines do, read line by line, and the owner's decisions.

## The owner's decisions (2026-12-06)

"As recommended, option 1":

1. **MBF mode follows GW-BASIC's own steps, quirks included,** bit for bit. That covers FADD, FSUB, FMUL and FDIV
   (below, "GW-BASIC's steps"), and CSNG as found. This is `ref.gw`. MBF mode isn't correctly rounded.
2. **Nearest-even mode rounds once, correctly.** It is the card's correctly rounded mode.
3. **Underflow in MBF mode** gives GW-BASIC's 0, and the card still sets UNF. Contract (d) allows the difference in
   flags only: the value must match, and UNF may be set where GW-BASIC reports nothing.
4. **AP3's eleven proposals are decided as recommended**: the rules below, the vectors' layout
   ([contracts/vectors.md](../contracts/vectors.md)), `-` in `contracts/VERSIONS`, `check_pin.py`'s and
   `make_vendor.py`'s choices, and the vectors' cap raised to 4 MB at AP5. One adjustment: where the arithmetic
   ties of rule 1 below meet GW-BASIC's steps in MBF mode, GW-BASIC's steps win.

## What AP3 covers

| | |
|---|---|
| Operations | FLD's round trip (a load in one format, a store in another), FADD, FSUB, FMUL, FDIV, FCMP, FSQRT, FINT, FTRUNC; FXMUL, FXDIV, FXRECIP |
| Formats | all eight: MBF40, IEEE32, INT8, INT16, INT32, FIXED, MBF32, MBF64 |
| Modes | MBF and nearest-even (CONTROL's ROUND), each with and without SINGLE |
| Flags | OVF, UNF, DZ, OPERR, BADOP (a format code of 8 or more), INEXACT |

The rest of the scalar set (FST alone, FMOV, FNEG, FABS, the transcendentals, FTOA and ATOF) and the jobs are later
milestones' (the plan, section 6); AP5's part is [above](#what-ap5-adds-2026-12-18), AP7's [below](#jobs-ap7-2026-12-18). Every value is a Python `Fraction`, and `ref.gw` works in Python's integers. The
square root is exact by `math.isqrt`. AP3 needs nothing from mpmath; its tests use mpmath as an independent check of
the square root.

## What AP5 adds (2026-12-18)

**The transcendentals' true values** (`ref.exact.transcendental`): FSIN, FCOS, FTAN, FATAN, FATAN2, FEXP and FLN.

- **How:** mpmath, imported only when needed, at a precision that doubles until the value's whole error interval
  rounds one way (Ziv's method). The result is rounded once, a half to even, at the register's width, and held to
  the range like any other result. FATAN2's magnitude is the exact square root, `math.isqrt`, as FSQRT's is.
- **What they are for:** they measure the card's error. A `bound/` record holds the rounded true value and its
  ulps. The card's own bits are `ref.card`'s ([below](#refcard-and-the-constant-rom)).
- **The domains**, as the plan's section 5 says, with one addition (the owner, 2026-12-18):
  - FEXP saturates to ±max with OVF and flushes to 0 with UNF. From |x| ≥ 89 the result is decided without
    mpmath.
  - FLN of 0 or less gives **0** with OPERR, as FSQRT of a negative does. The plan names only the flag.
  - FATAN2(0, 0) gives 0 with OPERR, and its magnitude is 0. atan2(0, x < 0) is π, because MBF has no −0.
- **The bounds the vectors hold:**
  - 1 ulp. For FSIN, FCOS and FTAN that holds only for |x| ≤ 2^20, so their records stay within it.
  - FTAN's 2 ulps "near a pole" apply where |cos x| < 2^-8 (the owner, 2026-12-18).
  - No record lies near OVF's or UNF's threshold, so a result within its bound has the same flags.

**FTOA and ATOF in MBF mode with SINGLE are GW-BASIC's STR$ and VAL:** `ref.gwtext`
([ref/gwtext.py](../ref/gwtext.py)). These steps come from Microsoft's own 8086 source (MATH1.ASM and MATH2.ASM,
1983), each named by its routine.

- **The double routines they use** are added to `ref.gw`:
  - `fmuld` is `$FMULD`;
  - `faddd` is `$FADDD`, with `$SHRA`'s aligner (a sticky bit at the extension byte's bit 5), `$NORMD` and `$ROUND`;
  - `ddiv` is `$DDIV`, which is the correct rounding at 56 bits;
  - `csd` is CSNG, `$CSD`, where the first lost bit decides.
- **STR$** (`$FOUT`):
  - `$FOTNV` brings the number between 10^6 and 10^7 by `$FOTB`'s powers of ten, in doubles, then makes it a
    single;
  - `$FOFMT` chooses fixed or E format, with `$SIGD` counting the trailing zeros;
  - `$FOTCV` adds .5 in single arithmetic and takes the digits by subtraction;
  - trailing zeros go, and an exponent prints as E±dd.
  - It isn't correctly rounded: the single nearest 1/3 prints as .3333334.
- **VAL** (`$FINDB`, then CSNG):
  - digits gather in a double, ×10 by `$FMULD` and the digit added by `$FADDD`;
  - `$FINE` scales by `MDPTEN`'s table, whose entries from 10^25 up are inexact, as GW-BASIC's are;
  - spaces, tabs and line feeds are skipped anywhere;
  - E and D start an exponent, except where E begins ELSE or EQV (`$CHKEL`);
  - `%`, `#` and `!` end the number;
  - an exponent saturates at 32767;
  - overflow gives ±max with OVF, and underflow gives 0 with UNF, the flag allowed beside GW-BASIC's silence
    (contract (d)).
  - Not modelled: `&H` and `&O`, and control characters. `ref.gwtext` raises ModelError for them.
- **A round trip loses:**
  - seven digits are fewer than a single holds, and STR$ isn't correctly rounded;
  - so GW-BASIC's own VAL(STR$(x)) misses x by up to nine ulps (measured on 20,000 seeded singles), within two
    units of the seventh digit;
  - the largest single prints as 1.701412E+38, which reads back as an overflow.
- **Checked against OOBASIC** (oobasic `63aea4b`; its `run816` runs Microsoft's routines translated for the 65C816):
  - all 434 of the committed FTOA and ATOF records agree;
  - so do 12,737 seeded ones (8,737 singles, many next to a decimal boundary, and 4,000 texts);
  - both counted texts byte for byte, and values and flags with UNF allowed.
  - This is a trial, not contract (d)'s data: those come from run816 on a branch of their own, at the owner's word
    (2026-12-18).
  - One finding for oobasic: run816 stops on a VAL overflow, because GW-BASIC prints "Overflow" twice there (once
    in `$FINE`, once in CSNG). The trial let it through; it is oobasic's issue 24.

### FTOA and ATOF in the other modes (the owner, 2026-12-18)

`ref.exact.ftoa` and `ref.exact.atof`, for MBF mode without SINGLE and nearest-even mode with or without it:

- **ATOF** reads VAL's syntax (`ref.gwtext.scan`: the same characters as VAL, read the same way) and rounds the
  number it names once, correctly, to the register: a tie by the mode's conversion rule (away from zero in MBF mode,
  to even in nearest-even), and past the range with OVF or UNF. It is not VAL's arithmetic: 16777217 is 16777216
  under nearest-even with SINGLE, where VAL gives 16777218.
- **FTOA** writes STR$'s layout with the fewest digits that ATOF, in the same mode, reads back to the same value:
  - a space or '-' first;
  - fixed while the integer's digits fit in the width, or, below 1, the point's leading zeros and the digits do;
  - E format otherwise, E+dd, and trailing zeros go;
  - the width and the digits' most: ten at 24 bits, eleven at 32 (the owner, 2026-12-18). Nine are always enough
    at 24 bits; 32 bits can need eleven (ten don't read back for about a fifth of 32-bit values).
  - At GW-BASIC's seven, this layout gives STR$'s text from STR$'s digits (`ref/test_trans.py`).
  - Measured: every one of 20,000 seeded values a mode reads back, in each of the three modes.

### `ref.card` and the constant ROM

The owner's decisions of 2026-12-18, as recommended. `ref.card` ([ref/card.py](../ref/card.py)) is the card's own
algorithms in integers, each constant read from the constant ROM's image, `tools/crom.py`'s. HLE, microcode and RTL
match it bit for bit; `ref.exact` measures it.

- **FSIN, FCOS, FTAN:**
  - x = kπ/2 + r, reduced exactly with the ROM's π/2. A search of every multiple of π/2 up to 2^20 found that 82
    fraction bits are needed for 1 ulp: the 32-bit operand nearest one is 4081396326·2^-13, about 2^-30.8 from
    317175·π/2. The ROM holds 96 bits, which matches "about 90".
  - 34 steps of circular CORDIC in rotation on a 64-bit word, 61 bits of fraction, then one multiply by the angle
    left.
  - Below |r| < 2^-16, sin r is r.
  - FTAN divides sine by cosine, or minus cosine by sine in an odd quadrant: a correctly rounded quotient.
  - Beyond 2^20 the same reduction applies, and the error is recorded, not bound.
- **FATAN, FATAN2:**
  - The point is turned to x > 0, by π when x < 0.
  - Then 34 steps of circular CORDIC in vectoring, and the angle left added as y/x.
  - Where one coordinate is under 2^-16 of the other the angle is y/x, or ±π/2 less x/y.
  - FATAN(b) is FATAN2(b, 1).
  - FATAN2's magnitude is the correctly rounded square root, as FSQRT gives.
- **FEXP:**
  - x = n ln 2 + r, exactly, with the ROM's ln 2 (96 bits).
  - Hyperbolic CORDIC in rotation, with shifts 1-34 and 4 and 13 taken twice.
  - e^r = (cosh + sinh)(1 + the angle left), times 2^n.
- **FLN:**
  - x = m·2^e, with m in [√2/2, √2].
  - ln m = 2 atanh((m − 1)/(m + 1)) by hyperbolic CORDIC in vectoring, or 2(m − 1)/(m + 1) where |m − 1| < 2^-16.
  - Then e ln 2 is added.
- **Each result** is rounded once, a half to even, and held to the range. The domains are `ref.exact`'s.
- **Measured:** 20,000 seeded operands an operation and mode, all within 1 ulp of the correctly rounded value, with
  the same flags; the hardest reductions are bit for bit. The vectors' `card/` set
  holds the card's bits for `bound/`'s operands, and `tools/test_vecgen.py` holds them within `bound/`'s ulps.
- **The constant ROM** (`tools/crom.py`) has the design's 40-bit words, 1,044 of 8K used, each entry rounded to
  nearest:
  - the circular and hyperbolic tables and their gains, at 2^-61;
  - π/2 and ln 2 to 96 bits;
  - 256-entry, 16-bit seeds for 1/m and 1/√m (each within a part in 256);
  - 10^0-10^19;
  - GW-BASIC's MDPTEN, .1, $FOTB, $FOSTB and $FOITB for STR$ and VAL.
  - A value wider than a word takes several, least significant first.
  - **The layout is contract (b)'s** since AP6 ([contracts/firmware.md](../contracts/firmware.md#the-constant-roms-layout)):
    a new table goes after these. The seeds aren't used yet: FDIV and FSQRT are correctly rounded, however the
    microcode reaches them.

## Jobs (AP7, 2026-12-18)

**Status: for the owner's review.** `ref.jobs` ([ref/jobs.py](../ref/jobs.py)) runs a JOB as every build must:
its checks, then its elements one at a time, in index order, each made by the scalar steps above and written to
vector memory before the next element is read. JOB's layout is [contract (a)'s](../contracts/host.md#job-20-len-24);
these are the rules behind it. Everything marked **PROPOSED** is a choice the spec and the plan left open.

**What an element is**

- **The elements' format** is JOB's new byte +21, FMT, with contract (a)'s codes (**PROPOSED**, host 0.2). The JOB
  layout had no format, and the scalar unit's FMT register can't serve: a host writes it before every scalar
  command, and a queued job starts when the ring reaches it. A JOB of host 0.1 sends 0 there, which is MBF40.
  VCONV takes its two formats from PARAM instead, and VFXMUL, VFXDIV and VFXRECIP, FTOA, ATOF and SYNC ignore FMT.
- **Unpacked,** an element is a slot, its format's bytes at the slot's start. **With PACKED,** it is a half slot, and
  the format must fit 4 bytes (IEEE32, the integers, FIXED, MBF32); MBF40 and MBF64 are `E_BADJOB`.
- **An element is loaded** as FLD loads OPBUF (the mode's conversion, SINGLE's 24 bits, IEEE32's specials), and
  **stored** as FST stores it (rounded by the mode, saturated or flushed). A store writes only its format's bytes;
  the rest of the slot, or of the half, is left as it was.
- **An element's exceptions** are its loads', its operation's steps' and its stores' OVF, UNF, DZ and OPERR, ORed.
  INEXACT and BADOP aren't exceptions. The first element with any is the REPLY's; its status is the lowest of those
  bits, in the order OVF, UNF, DZ, OPERR, as microword.md's HOST ERR keeps it.
- **A pair** (COMPLEX, VATAN2's result, FFTPASS's points) is two elements, re then im, at consecutive indices, so
  one slot with PACKED and a 4-byte format, two slots without. **MAT4's vector** is four. For these, the operand's
  stride counts pairs or vectors, and its offset names the first one's first element.

**The order**

- **Element by element:** element *k* of an operand is its offset's index plus *k* × its stride × its width (1, or
  2 for a pair, 4 for MAT4's vector). Its loads come first, then its steps, then its stores, then ACC's add.
- **Overlap is the order's:** a result written over a later element's operand is what that element reads. A job
  whose D runs one element behind A makes a running result; BITREV in place, without a copy, gives what this order
  gives.
- **Each step is a scalar command's,** in the job's mode: FADD, FSUB, FMUL and FDIV are GW-BASIC's steps in MBF mode
  and correctly rounded in nearest-even mode; FSQRT and the transcendentals are `ref.exact`'s and `ref.card`'s.
  Each step rounds its own result; nothing is held wider between steps.
- **A sum** starts from 0 and adds in element order (VSUM, VDOT, MATMUL's and MAT4's dot products). With ACC, VSUM
  and VDOT start from R[s] instead (**PROPOSED**).

**The operations' steps** (R[s] is SCALAR's register; "+", "−", "×" and "÷" are the scalar unit's)

| OP | Each element |
|---|---|
| VCOPY | D = A, a load and a store in FMT (**PROPOSED**: not a byte copy, which is the protocol's MEM_COPY) |
| VFILL | D = R[s]; with COMPLEX, (R[s], R[s+1]) |
| VCONV | D = A, loaded in PARAM's low nibble's format and stored in its high nibble's |
| VADD, VSUB, VMUL, VDIV | D = A + B, A − B, A × B, A ÷ B |
| VSCALE | D = R[s] × A |
| SAXPY | D = (R[s] × A) + B |
| VLERP | D = A + (R[s] × (B − A)) |
| VCLAMP | D = R[s] where A < R[s], else R[s+1] where A > R[s+1], else A |
| VFXMUL, VFXDIV, VFXRECIP | D = FixedMul(A, B), FixedDiv(A, B), FixedRecip(A), on 4-byte FIXED elements whatever FMT says; no flags |
| VSUM | R[s] = R[s] + A, from 0 (or R[s] with ACC) |
| VDOT | R[s] = R[s] + (A × B), from 0 (or R[s] with ACC) |
| VMAX, VMIN | R[s] the largest or smallest A, R[s+1] its element index (the first, on a tie: a later one replaces it only when strictly larger or smaller) |
| VGATHER | D = B's element BOFF + *i* × STRB, where *i* is A loaded in PARAM's low nibble's format and truncated toward 0 (**PROPOSED**); an *i* outside B's handle gives the format's 0 and OPERR. PARAM's high nibble is 0 |
| VSQRT, VSIN, VCOS, VEXP, VLN | D = f(A) |
| VATAN2 | D = (atan2(A, B), the magnitude): FATAN2 with A as y and B as x |
| VPOLY | D = Horner's rule: *r* = B's element 0; then *r* = (*r* × A) + B's element *c*, for *c* = 1 to PARAM, B's elements BOFF + *c* × STRB |
| MATMUL | D[i][j] = the sum over *k* of A[i][k] × B[k][j], from 0, *k* in order; rows *i* in order, then columns *j*; A, B and D row-major and contiguous, *m* COUNT, *n* STRA and *p* STRB (1-127 each), STRD unused. An element of the REPLY is a row |
| MAT4 | D's vector = the matrix at B (16 contiguous elements, row-major) times A's vector: each row's sum from 0, the columns in order |
| FFTPASS | with *h* = 2^PARAM, for each group of 2*h* points in order and *t* = 0 to *h* − 1: *w* = B's pair *t* × COUNT / 2*h*; *v* = A's point *i*₁ × *w*; D's *i*₀ = A's *i*₀ + *v*, D's *i*₁ = A's *i*₀ − *v*, where *i*₀ = the group's start + *t* and *i*₁ = *i*₀ + *h*. Both points are read before either is written; *i*₀ is written first. COUNT is a power of 2 from 2, PARAM below its log |
| BITREV | D's element rev(*k*) = A's element *k*, *k* in order, rev reversing log₂ COUNT bits; COUNT a power of 2 |
| FTOA | R[s]'s text, as the scalar FTOA writes TEXT, and its NUL, at D's offset; COUNT 1 |
| ATOF | R[s] = the text at A's offset, read to its NUL or 32 bytes, as the scalar ATOF reads TEXT; COUNT 1 |
| SYNC | nothing |

- **A complex product** is four products and two sums: (*ar* × *br* − *ai* × *bi*, *ar* × *bi* + *ai* × *br*), the
  products in that order. VMUL, VDOT and FFTPASS use it. VADD, VSUB, VCOPY, VCONV, VSCALE, SAXPY and VLERP work on
  re, then im, with R[s] real.
- **FFTPASS's twiddles** are the host's: the pass takes B's pairs as they are, so the sign of the transform is the
  host's choice. A whole transform is BITREV, then passes 0 to log₂ COUNT − 1.
- **FTOA and ATOF take 32 bytes** at their offset in the range check, TEXT's size, though FTOA's text and its NUL are shorter.
  They are one number a job (**PROPOSED**): the contract names R[s] alone.

**Which operations take ACC and COMPLEX** (**PROPOSED**; otherwise either flag is `E_BADJOB`)

- **ACC:** VCOPY, VCONV, VADD, VSUB, VMUL, VDIV, VSQRT, VSIN, VCOS, VEXP, VLN and VPOLY add each result, as it is
  before its store, into R[s] (and im into R[s+1]); VSUM and VDOT start from R[s]. Not the operations that read R[s]
  (VFILL, VSCALE, SAXPY, VLERP, VCLAMP), nor the others.
- **COMPLEX:** VCOPY, VFILL, VCONV, VADD, VSUB, VMUL, VSCALE, SAXPY, VLERP, VSUM, VDOT and BITREV. FFTPASS's points
  are pairs with COMPLEX set or not.

**The checks** (contract (a)'s, in this order; the first that fails is the REPLY, with 0 elements done, `$FFFF` for
the exception's element, and nothing written)

1. **`E_BADJOB`:** an operation the card doesn't have (not `$01-$7F`'s and not an overlay's); a reserved FLAGS bit; +22-23 not 0; COUNT 0; ACC or COMPLEX
   where the operation doesn't take it; R[s] and the registers after it that the operation uses past R7; a half bit
   in an offset the operation uses, without PACKED; a format of 8 or more, or one wider than 4 bytes with PACKED;
   and the operations' own: FFTPASS's and BITREV's COUNT, FFTPASS's PARAM, MATMUL's STRA and STRB, FTOA's and
   ATOF's COUNT, VGATHER's PARAM. Only the operands, registers, offsets and formats an operation uses are checked;
   the others are ignored.
2. **`E_NOUCODE`:** an overlay's operation (`$80-$BF`) with no overlay loaded. The reference has no overlay; an
   overlay's arguments are the overlay's own, so the checks of 1 don't apply to them.
3. **`E_HANDLE`** (3): a handle the operation uses that doesn't exist. 0 never does.
4. **`E_RANGE`** (13): an operand's run, its first and last elements and their widths, outside its handle. A
   handle holds its size ÷ 8 elements, or ÷ 4 with PACKED. VPOLY's B covers PARAM + 1 elements, FFTPASS's B
   COUNT ÷ 2 pairs, MATMUL's operands their whole matrices, MAT4's B 16 elements, and VGATHER's B its first
   element only (each lookup is checked as it is made).

**Measured, not pinned:** `vectors/job/`, one file an operation and mode, every record answered by `ref.jobs` and
regenerated byte for byte by `vecgen.py --check`.

## The rules

**A register** holds 0, or a sign and a mantissa of 32 bits (24 under SINGLE) times a power of 2.

- **Its range is MBF's:** 2^-128 ≤ |x| < 2^127, an exponent byte of 1 to 255.
  - Outside MBF mode's four operations, a result past the range saturates to ±max with OVF, and one below it
    flushes to 0 with UNF. Both are judged after rounding.
  - MBF mode's four operations overflow and underflow where GW-BASIC's steps do (below).
  - The datapath's 12-bit exponent is room inside an operation.
  - So an IEEE32 store can't overflow, because 2^127 is below FLT_MAX, and an IEEE32 load of 2^127 or more
    saturates with OVF.
- **SINGLE rounds every result to 24 bits,** loads included. FLD from MBF64 under SINGLE therefore gives CSNG's
  answer in one rounding.

**How each result is rounded**

| | MBF mode (ROUND 0) | Nearest-even (ROUND 1) |
|---|---|---|
| FADD, FSUB, FMUL, FDIV | GW-BASIC's steps (`ref.gw`) | the true value, once, a half to even |
| FSQRT (FINT and FTRUNC are exact) | the true value, once, a half to even | the same |
| A conversion: any load, and a store to MBF32 or IEEE32 | the true value, once, a half away from zero (CSNG's) | the true value, once, a half to even |
| A store to INT8, INT16, INT32 or FIXED | truncated toward zero; saturated with OPERR out of range | the same |

**Loads**

- **MBF64:** rounded to the register's width by the conversion rule. INEXACT when bits are lost; OVF as well when
  the rounding passes the range.
- **IEEE32:** an infinity loads as ±max with OPERR, a NaN as 0 with OPERR, and a denormal or -0 as 0 with no flag.
- **INEXACT belongs to MBF64 alone.** Under SINGLE an MBF40 or INT32 load also rounds, without it.
- **An MBF zero** is its exponent byte alone. A store of 0 writes every byte 0.

**Operations**

- **FDIV by 0:** DZ, and ±max with the dividend's sign; 0 / 0 is +max. That is GW-BASIC's `$DIV0S`.
- **FSQRT of a negative:** 0 with OPERR.
- **FCMP:** `$FF`, `$00` or `$01` in OPBUF[0], with the INT8 result format in the vectors.

**Fixed point** is the spec's C definitions, in 32-bit two's complement:

- the shift right is arithmetic;
- the casts keep the low 32 bits;
- `abs()` is 32-bit, so `abs(INT32_MIN)` is `INT32_MIN`;
- FixedDiv(INT32_MIN, 0) gives `INT32_MIN`;
- the commands set no flags.

## GW-BASIC's steps (`ref.gw`)

Read from oodos's 1.x GW-BASIC: oodos `f0cb684`, `oodos/gwbasic/res/math1.s` and `math2.s`. The 6502 repository's
copies are identical. They translate the 8086's MATH1 and MATH2 bit for bit. Each step in `ref/gw.py` names its
lines.

- **The extension byte.** A single is a 24-bit mantissa with an 8-bit extension byte below it, AH. `$ROUNS`
  (math2.s 373-396) masks AH to its top three bits (`AND #$E0`). It rounds up from `$80`, and rounds exactly `$80`
  to even (`TSTEVN`, 392-396).
- **FMUL** (`$FMULS`, math2.s 200-248):
  - the exponents go through `$AEXPS` (math1.s 838-901);
  - all 48 bits of the product are formed (205-240), but only the top 32 are kept (241-248);
  - one bit left when the product isn't yet normalised (231-237);
  - then `$ROUNS`. A product just past a half is taken for a tie.
- **FADD and FSUB** (`$FADDS`, math1.s 910-1073):
  - **Too far apart:** exponents 25 or more apart give the larger operand, unrounded (966-980).
  - **The aligner:** it shifts the smaller operand whole bytes first, keeping a sticky bit at AH's bit 5 (981-1004),
    then single bits (1005-1020).
  - **A carry out of the sum** shifts AH right once (1065-1070). That puts the sticky bit at bit 4, which `$ROUNS`'s
    mask drops.
  - **A subtraction** takes AH whole, its leftover low bits too (1021-1053). `$NORMS` (math2.s 337-372) and
    `$ROUNS` then read those bits.
- **FDIV** (`SDIV`, math1.s 1088-1198):
  - a 32-bit quotient, with the remainder ORed in as a sticky bit (1149-1155);
  - the whole extension byte rounds it, a half to even (`SROUND`, 1167-1181).
  - This is the correct rounding, except where its exponent tests decide a zero before rounding.
- **CSNG** (`$CSD`, math2.s 41-58) sets `$40` in the extension byte, so a half rounds away from zero. That is the
  conversion rule above, which gives the same bits.
- **Overflow's sign:**
  - `DOINF` (math1.s 81-88) signs the infinity by the FAC only while BH isn't 0.
  - FADD clears BH (965), so FADD's and FSUB's overflows give **+max whatever the sign**. Real 3.22 does the same
    (below).
  - SDIV's rounding carry runs through BH and leaves it 0 (1174-1182), so it gives +max too.
  - FMUL's overflows are all signed, and so are FDIV's exponent overflows.
    - Inside `$AEXPS` BH holds an exponent.
    - After `$AEXPS`, in the 8086's code, BH holds the product's top byte.
    - oodos's translation leaves BH 0 there instead, and gives +max. Real 3.22 gives the signed answer (below), and
      `ref.gw` follows 3.22.
    - (Since fixed: oodos `6b7db2d` signs it as 3.22 does, and AP4's data hold −max; contract (d), 2026-12-07.)
- **Underflow:** GW-BASIC goes to `ZERO` with no message: `$AEXPS` 878-887, `$NORMS` 346-366, SDIV 1087 and 1164.
  `ref.gw` gives the same 0 and sets UNF.
- **Without SINGLE** the register has 32 bits, and `ref.gw` runs the same steps with a 32-bit mantissa:
  - the same 8-bit extension byte;
  - a cut-off at 33 bits apart;
  - a 40-bit quotient and a 40-bit kept product.

  GW-BASIC has no 32-bit single, so no data checks this path.

## Checked against real GW-BASIC 3.22 (2026-12-06)

- **Method:** 21 programs were run under DOSBox, on the owner's MS-DOS 3.30 / GW-BASIC 3.22 disk image. They
  covered 10,000 random MBF32 pairs, the four quirk pairs, and 22 special cases of
  overflow, underflow and divide by zero. Each result was read back as `MKS$`'s bytes, and the screen's messages
  were kept. Values were compared as values: an exponent of 0 is 0.
- **The ruling** (the owner, 2026-12-06): where they differ, measured 3.22 behaviour wins. The difference is
  recorded, and the model is adjusted to match.

| Cases | Run | Agree with `ref.gw` (before) | Agree with `ref.gw` (now) |
|---|---:|---:|---:|
| FADD, random (full range, 2^±30, near exponents) | 3,000 | 3,000 | 3,000 |
| FSUB, random (the same three sets) | 3,000 | 3,000 | 3,000 |
| FMUL, random (full range, 2^±30) | 2,000 | 2,000 | 2,000 |
| FDIV, random (full range, 2^±30) | 2,000 | 2,000 | 2,000 |
| The four quirk pairs | 4 | 4 | 4 |
| Special cases: overflow (FADD's and FSUB's +max included), underflow, divide by 0 | 22 | 21 | 22 |

Nearest-even, rounding once, agreed with 3.22 on only 9,709 of the 10,000 random cases. The flags matched the screen
throughout: "Overflow" and "Division by zero" where the model sets OVF and DZ, and nothing where it sets UNF alone.

**The one difference.**

- **The case:** FMUL of `0000c0ff` × `00004081` (−1.5·2^126 × 1.5). It overflows only after `$AEXPS`, when the
  product is normalised.
  - Real 3.22 gives `ffffffff`, −max, with "Overflow".
  - `ref.gw` gave `ffff7fff`, +max, following oodos's translation.
- **The cause:** a slip in the translation, not 3.22 departing from the 1983 source.
  - The 8086 code forms the product in BX:CX. So at `$FMULS`'s normalising overflow, and at a rounding overflow in
    `$ROUNS`, BH holds the product's top byte. That byte isn't 0, and DOINF keeps the sign.
  - The 6502 translation forms the product in T2:T1:T0 (math2.s 205-248). It leaves BH as `$AEXPS` cleared it
    (math1.s 897), so DOINF gives +max.
  - oodos's port prints `FF FF 7F FF` with "Overflow" for this case: it differs from real 3.22, and that is left
    for the owner.
- **The resolution:** `ref.gw` now signs both of FMUL's overflows after `$AEXPS`, citing 3.22. It agrees with all
  26 special cases and all 10,000 random cases. A test pins −1.5·2^126 × 1.5 = −max with OVF, and the vectors were
  regenerated.

**PC-BASIC** (2.0.7) differed from 3.22 in 29 cases: 26 random ones, the quirk FADD that loses its sticky bit on a
carry, and two negative FADD and FSUB overflows. These are PC-BASIC's errors, not GW-BASIC's behaviour.

**The cross-check.** oodos's `oodos/gwbasic/test/mbf.py` models the same routines in Python. It was written for
oodos's check of its 6502 translation, from the 8086 source, and it carries Microsoft's copyright line under the MIT
licence. Its provenance isn't plainly ooap's, so the cross-check is kept out of this repository.

It ran on 2026-12-06 against `ref.exact` in MBF mode with SINGLE, over MBF32 operands, two seeds of 100,000 random
pairs for each operation. Half the pairs spanned the whole range, and half lay within 2^±30. For FADD and FSUB, b's
exponent was within 26 of a's in three quarters of them.

| Operation | Values that differ | Flags that differ | UNF where GW-BASIC is silent |
|---|---|---|---|
| FADD | 0 / 0 | 0 / 0 | 33 / 36 |
| FSUB | 0 / 0 | 0 / 0 | 46 / 30 |
| FMUL | 0 / 0 | 0 / 0 | 6,262 / 6,204 |
| FDIV | 0 / 0 | 0 / 0 | 6,147 / 6,200 |
| CSNG (MBF64 to MBF32) | 0 / 0 | | |

That run came before the 3.22 adjustment. On seed 1 again afterwards, it agreed except for 30 FMULs, every one a
negative overflow after `$AEXPS`. There `ref.gw` now gives −max, as 3.22 does, and `mbf.py` gives +max, as the
translation does.

Values are compared as values. GW-BASIC leaves junk mantissa bytes behind an exponent of 0, and the card writes
zeros. Before `ref.gw`, a model that rounded once differed in 4.6% of FADDs, 4.5% of FSUBs and 6.5% of FMULs.
