# The reference model's rules

**Status: AP3 (2026-12-06), for the owner.** `ref.exact` ([ref/exact.py](../ref/exact.py)) computes each basic
operation's true value and rounds it once. This page writes down the rules it rounds by, as contract (a) says the
model would ([contracts/host.md, "Rounding"](../contracts/host.md#rounding)). It also records what GW-BASIC's own
routines do, read line by line, and where they and a round-once rule part. Items marked **PROPOSED** are choices
the contracts left open; each has a recommendation.

## What AP3 covers

| | |
|---|---|
| Operations | FLD's round trip (a load in one format, a store in another), FADD, FSUB, FMUL, FDIV, FCMP, FSQRT, FINT, FTRUNC; FXMUL, FXDIV, FXRECIP |
| Formats | all eight: MBF40, IEEE32, INT8, INT16, INT32, FIXED, MBF32, MBF64 |
| Modes | MBF and nearest-even (CONTROL's ROUND), each with and without SINGLE |
| Flags | OVF, UNF, DZ, OPERR, BADOP (a format code of 8 or more), INEXACT |

The rest of the scalar set (FST alone, FMOV, FNEG, FABS, the transcendentals, FTOA and ATOF) and the jobs are later
milestones' (the plan, section 6). Every value is a Python `Fraction`, so it is exact until its one rounding. The
square root is exact by `math.isqrt`. AP3 needs nothing from mpmath; its tests use mpmath as an independent check
of the square root. The transcendentals (AP5) will need it.

## The rules

**A register** holds 0, or a sign and a mantissa of 32 bits (24 under SINGLE) times a power of 2.

- **Its range is MBF's** (PROPOSED): 2^-128 ≤ |x| < 2^127, an exponent byte of 1 to 255.
  - A result past it saturates to ±max with OVF: the mantissa all ones, at the register's width.
  - A result below it flushes to 0 with UNF.
  - Both are judged after rounding.
  - The datapath's 12-bit exponent is room inside an operation. A result never leaves it out of MBF's range.
  - Why: GW-BASIC reports Overflow on the operation that overflows, and contract (d) records that. A register
    that held 2^200 would put the OVF on a later FST instead.
  - What follows: an IEEE32 store can't overflow, because 2^127 is below FLT_MAX. An IEEE32 load of 2^127 or more
    saturates with OVF.
- **SINGLE rounds every result to 24 bits,** loads included (PROPOSED). An MBF40, INT32 or FIXED load under SINGLE
  is rounded. That is how FLD from MBF64 under SINGLE gives CSNG's answer, rounding once.

**Rounding to nearest has two tie rules** (PROPOSED: the recommendation):

| | MBF mode (ROUND 0) | Nearest-even (ROUND 1) |
|---|---|---|
| An arithmetic result: FADD, FSUB, FMUL, FDIV, FSQRT (FINT and FTRUNC are exact) | half to even | half to even |
| A conversion: any load, and a store to MBF32 or IEEE32 | half away from zero | half to even |
| A store to INT8, INT16, INT32 or FIXED | truncated toward zero; saturated with OPERR out of range | the same |

- The MBF column is what GW-BASIC's routines do with the bits they keep (below). `$ROUNS` and SDIV break a tie to
  even, and `$CSD` (CSNG) breaks it away from zero.
- **So, rounded once, MBF and nearest-even differ only in conversions.** Their arithmetic is the same. The
  difference GW-BASIC shows in arithmetic comes from the bits it drops before it rounds, not from its tie rule.
  This is the finding the owner has to settle (below).

**Loads**

- **MBF64:** rounded to the register's width by the conversion rule. INEXACT when bits are lost; OVF as well when
  the rounding passes the range.
- **IEEE32:**
  - an infinity loads as ±max with OPERR;
  - a NaN as 0 with OPERR;
  - a denormal or -0 as 0, with no flag, as host.md's list says.
- **INEXACT belongs to MBF64 alone** (PROPOSED). Under SINGLE an MBF40 or INT32 load also rounds, but host.md names
  only MBF64's.
- **An MBF zero** is its exponent byte alone: an exponent of 0 is 0, whatever the mantissa bytes hold. A store of 0
  writes every byte 0.

**Operations**

- **FDIV by 0:** DZ, and ±max with the dividend's sign; 0 / 0 is +max. GW-BASIC's `$DIV0S` gives the same:
  oodos's `mbf.py` models it as +max when the dividend is 0.
- **FSQRT of a negative:** 0 with OPERR (PROPOSED). host.md gives the flag but not the value. 0 is what an IEEE NaN
  loads as.
- **FCMP:** `$FF`, `$00` or `$01` in OPBUF[0]. The vectors give it the INT8 result format.

**Fixed point** is the spec's C definitions, in 32-bit two's complement:

- the shift right is arithmetic;
- the casts keep the low 32 bits;
- `abs()` is 32-bit, so `abs(INT32_MIN)` is `INT32_MIN`. FixedDiv(INT32_MIN, b) is therefore never clamped for
  b > 0, and FixedDiv(INT32_MIN, INT32_MIN) is.
- **PROPOSED:** FixedDiv(INT32_MIN, 0), a divide by 0 in C, gives the clamp's `INT32_MIN`. The fixed-point commands
  set no flags.

## GW-BASIC: what its routines do

Read from oodos's 1.x GW-BASIC (oodos `f0cb684`, `oodos/gwbasic/res/math1.s` and `math2.s`; the 6502 repository's
copies are the same). The routines translate the 8086's MATH1 and MATH2 bit for bit. `oodos/gwbasic/test/mbf.py`
models them, and oodos's `check.py` holds the 6502 to that model.

**Confirmed:** these routines round the true value once, as `ref.exact` does.

- **FDIV (`SDIV`, math1.s 1088-1198).**
  - It forms a 32-bit quotient a bit at a time.
  - The remainder is ORed into the quotient's last bit as a sticky bit (1149-1155).
  - It normalises (1156-1164) and rounds on the whole byte below the mantissa (`SROUND`, 1167-1181): above `$80`
    up, below down, exactly `$80` to even.
  - That is correct rounding with a half to even.
- **CSNG (`$CSD`, math2.s 41-58).**
  - It takes the byte below the single's mantissa and sets `$40` in it (`ORA #$40`).
  - It goes to `$ROUNM` (377-396) without `$ROUNS`'s mask, so an exact half can never reach the "to even" path
    (`TSTEVN`, 392-396).
  - Any byte of `$80` or more rounds up, so a half goes away from zero.
  - The bits below that byte can't change the answer.
- **Overflow:**
  - `OVFLS` (math1.s 41) puts the signed infinity in the FAC through `DOINF` (83-110).
  - The single's infinity is `INFPD`'s last four bytes (1203), `$FF $FF $7F $FF`: MBF32's max. That is
    `ref.exact`'s saturated value under SINGLE.
  - A rounding that carries out of the exponent overflows too (math2.s 389-391; math1.s 1178-1182). That is
    overflow judged after rounding.
- **Divide by 0:** `$FDIVS` gives the dividend's sign to the infinity (math1.s 1080-1086).

**Contradicted:** these routines drop bits before they round, so they aren't a round-once rule.

- **FMUL (`$FMULS`, math2.s 200-248).**
  - The product's 48 bits are formed (205-240), but only the top 32 are kept (241-248).
  - `$ROUNS` (373-375) then masks the byte below the mantissa to its top three bits (`AND #$E0`) and rounds a
    pattern of `100` to even.
  - With nothing kept below those three bits, a product just above a half is taken for a tie. When the mantissa
    is even it rounds down, where the true value rounds up.
- **FADD and FSUB (`$FADDS`, math1.s 910-1073).**
  - The aligner keeps a sticky bit in bit 5 of the extension byte (981-1020), and `$ROUNS` reads three bits.
  - Two paths lose it:
    - **A carry out of the sum** (1065-1071) shifts the extension right once. The sticky bit goes to bit 4, which
      the `$E0` mask drops.
    - **A subtraction** (1021-1053) subtracts the whole extension byte, sticky and leftover low bits and all. The
      three bits `$NORMS` and `$ROUNS` then read (math2.s 337-375) aren't the true difference's guard, round and
      sticky.
  - **A sum whose exponents differ by 25 or more** returns the larger operand unrounded (math1.s 966-980). When the
    larger is a power of 2 and the other is subtracted, a correct rounding would step down a bit.
- **Underflow is silent.**
  - `$AEXPS` (math1.s 878-887), `$NORMS` (math2.s 366) and SDIV (math1.s 1087, 1164) go to `ZERO` with no
    message.
  - Contract (d) maps "no error" to ERRCODE 0, while the card sets UNF. GW-BASIC's data will show 0 where the
    vectors show UNF.

**Measured** (a scratch run, not committed). `ref.exact` in MBF mode with SINGLE was run against oodos's `mbf.py`
on 100,000 seeded random MBF32 pairs each, with exponents within 2^±30, and for FADD and FSUB within 26 of each
other:

| Operation | Results that differ |
|---|---|
| FADD | 4,565 (4.6%) |
| FSUB | 4,493 (4.5%) |
| FMUL | 6,450 (6.5%) |
| FDIV | 0 |
| CSNG (MBF64 to MBF32) | 0, with 20% exact ties |

FMUL's rate is what its rule predicts. A product's three kept bits are `100` one time in eight, and its mantissa
is even half the time, so about 1 in 16 products differ. In each of those the bits below are non-zero, so the true
value is past the half.

## For the owner: contract (a) against GW-BASIC

Contract (a) says MBF mode is "GW-BASIC's own rounding, bit for bit". The plan's section 5 says FADD to FDIV are
"correctly rounded" in both modes, and also bit-exact against contract (d) in MBF mode with SINGLE. Those can't
both hold for FADD, FSUB and FMUL. About 5% of random cases differ.

`ref.exact` follows this brief: it rounds once. AP4's comparison with contract (d) will show the differences above.
It doesn't decide between the two. The choices:

1. **MBF mode is GW-BASIC's algorithm.** `ref` gains GW-BASIC's own steps for FADD, FSUB and FMUL in MBF mode (the
   kept bits, the `$E0` mask, the subtraction of the whole extension byte), and so does the microcode. GW-BASIC's
   answers then hold bit for bit, but MBF mode is no longer "correctly rounded". The datapath has guard, round and
   sticky, so the microcode can mask as GW-BASIC does.
2. **MBF mode rounds once**, as now. Contract (d) becomes the record of where GW-BASIC differs, not a bit-for-bit
   target for `+ - *`. GW-BASIC on the card would then print a different last digit now and then.
3. **Both:** a third rounding mode, CONTROL's bit 5 (reserved now), for GW-BASIC's algorithm, with MBF mode
   rounding once.

Whichever is chosen, the underflow flag needs its own answer. Either contract (d) records UNF where GW-BASIC flushes
silently, or the card's MBF mode doesn't set it.
