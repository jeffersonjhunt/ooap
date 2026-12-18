# The reference model's rules

**Status: AP3, decided (the owner, 2026-12-06); AP5's additions below, decided 2026-12-18, but FTOA's digits in
the 32-bit modes.** These are the rules the reference model rounds by, written down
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
milestones' (the plan, section 6); AP5's part is [above](#what-ap5-adds-2026-12-18). Every value is a Python `Fraction`, and `ref.gw` works in Python's integers. The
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
  - the width and the digits' most: ten.
  - At GW-BASIC's seven, this layout gives STR$'s text from STR$'s digits (`ref/test_trans.py`).
- **Left for the owner:** FTOA in the two 32-bit modes (MBF mode without SINGLE, nearest-even without it).
  - Ten digits are enough for every 24-bit value: under nearest-even with SINGLE every single reads back. 32 bits
    need eleven: in a trial ten digits read back to a different value for 4,142 of 20,000 seeded 32-bit values.
  - **Recommended: eleven digits at most in the 32-bit modes.** Ten stays the most at 24 bits, where nine are always
    enough.
  - Until then FTOA in those modes raises ModelError, and the vectors have no files for it.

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
  - **The layout is provisional** until the firmware contract fixes the `.MC` file's ROM at AP6. The seeds aren't
    used yet: FDIV and FSQRT are correctly rounded, however the microcode reaches them.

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
