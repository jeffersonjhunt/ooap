# The reference model's rules

**Status: AP3, decided (the owner, 2026-12-06).** These are the rules the reference model rounds by, written down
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
milestones' (the plan, section 6). Every value is a Python `Fraction`, and `ref.gw` works in Python's integers. The
square root is exact by `math.isqrt`. AP3 needs nothing from mpmath; its tests use mpmath as an independent check of
the square root.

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
- **Overflow's sign** (newly found while writing `ref.gw`):
  - `DOINF` (math1.s 81-88) signs the infinity by the FAC only while BH, the other operand's exponent, isn't 0.
  - FADD clears BH (965), and so does `$AEXPS` (897).
  - So these overflows give **+max whatever the sign**: FADD's and FSUB's, FMUL's after `$AEXPS`, and SDIV's
    rounding carry (1174-1182, which runs through BH and leaves it 0).
  - FMUL's overflow inside `$AEXPS`, and FDIV's exponent overflows, are signed.
- **Underflow:** GW-BASIC goes to `ZERO` with no message: `$AEXPS` 878-887, `$NORMS` 346-366, SDIV 1087 and 1164.
  `ref.gw` gives the same 0 and sets UNF.
- **Without SINGLE** the register has 32 bits, and `ref.gw` runs the same steps with a 32-bit mantissa:
  - the same 8-bit extension byte;
  - a cut-off at 33 bits apart;
  - a 40-bit quotient and a 40-bit kept product.

  GW-BASIC has no 32-bit single, so no data checks this path.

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

Values are compared as values. GW-BASIC leaves junk mantissa bytes behind an exponent of 0, and the card writes
zeros. Before `ref.gw`, a model that rounded once differed in 4.6% of FADDs, 4.5% of FSUBs and 6.5% of FMULs.
