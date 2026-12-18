# The microword's codes

**Status: AP6 (2026-12-18), for the owner's review.** What each field of the 72-bit microword does, code by code.
[The spec's section 8](spec.md#8-the-microcode-engine) gives the fields, their bits, and the codes of SEQ, COND and
the slices; this page gives the rest, which section 8 left to AP6, and the datapath's behaviour that a build needs
to run the microcode bit for bit. `tools/microword.py` holds the numbers (and writes `microword.h`); `tools/usim.py`
runs them; ooe-6502's engine and the RTL are written from this page and the spec, never from the Python.

Everything marked **decided** is a choice the spec left open, made here and accepted by the owner on 2026-12-18; AP8 may still revise any of them before the microword freezes.
The microword freezes when AP8's kernel runs (the plan's question 4): until then AP8 may change any of this, each
change here and in `microword.py` together.

## One microcycle

A microword runs in one microcycle. In it:

1. **The D bus** takes DSRC's source; the exponent group takes its own D (below).
2. **Both slice groups** compute, on the A and B addresses, D, and CARRY's carry-in and fill.
3. **The sign unit, HOST and VMEM** act on the Y bus.
4. **The sequencer** picks the next microaddress, testing COND on the state the last cycle left (the pipeline
   register's one-cycle delay).
5. **At the cycle's end** the register file, Q, the signs, the flags (with HOST's FLAGS bit), sticky, and the latches
   (Y, the multiplier's, vector memory's, the ROM index, the format) take their new values together.

So a word never sees its own effects: what it writes, the next word reads. `uasm.py` refuses a COND test of something
the same word changes (a flag it latches, sticky, Q0, the element count).

## The register file and its addresses

- **A and B** address both groups' 16-word register files, and the 16 sign bits beside them.
- **RSEL** (bits 2-1, **decided**; the spec has them reserved): 1 takes A from REGSEL's *s*, 2 takes B from REGSEL's
  *d*, 3 both; 0 takes both from the microword. While a scalar command runs (BUSY), *s* and *d* are REGSEL's
  nibbles; otherwise both are the running job's SCALAR (JOB's +19). Without it a routine couldn't reach R[d] and R[s]
  short of a copy for each register. Bit 0 stays reserved, 0.
- **The split** (spec, section 8): a scalar routine never writes R12-R15, a job's never R8-R11. `uasm.py` checks every
  word under `.context scalar`, `job` or `common` (neither) for a write by either group or the sign unit to a register
  the microword names; a write through RSEL goes to R0-R7, the host's.

## The slices

The spec's Am2901 behaviour, for a group *w* bits wide (the mantissa 40, the exponent 12):

- **Sources** R, S: AQ (A, Q), AB (A, B), ZQ (0, Q), ZB (0, B), ZA (0, A), DA (D, A), DQ (D, Q), DZ (D, 0).
- **Functions:** R+S, S−R (S + not R + carry), R−S (R + not S + carry), R OR S, R AND S, (NOT R) AND S, R XOR S,
  R XNOR S. C is the carry out of the top bit; V is the carry into the top bit XOR the carry out. **Decided:** after
  a logic function C and V are 0; the microcode never tests them after one.
- **Destinations:** QREG (Q ← F), NOP, RAMA (RAM[B] ← F, Y = A), RAMF (RAM[B] ← F), RAMQD, RAMD, RAMQU, RAMU. Y is F
  but for RAMA.
- **The shifters** (**decided**): RAM and Q are one double-length register. Down (RAMQD): RAM[B] ← fill, F's top
  bits; Q ← F's bit 0, Q's top bits. Up (RAMQU): RAM[B] ← F's low bits, Q's top bit; Q ← Q's low bits, fill. RAMD and
  RAMU shift RAM alone, the fill at its free end. A mantissa RAMD ORs the bit it shifts out into sticky, so a
  bit-by-bit alignment keeps it.

**The exponent group's D** (**decided**): D's low 12 bits, but for the crossbar (DSRC VMEM and OPBUF), where it is
the crossbar's exponent.

## CARRY: the carry-in and the fill

One code for both groups (**decided**); a fill that names "this cycle's" is each group's own.

| Code | Name | Carry-in | Shift fill |
| --- | --- | --- | --- |
| 0 | Z | 0 | 0 |
| 1 | ONE | 1 | 0 |
| 2 | C | the C flag (as latched) | 0 |
| 3 | F1 | 0 | 1 |
| 4 | FS | 0 | sticky |
| 5 | FCO | 0 | this cycle's carry out: an add's overflow into a down shift |
| 6 | FN | 0 | this cycle's F's top bit: an arithmetic shift |
| 7 | ONEF1 | 1 | 1 |

## DSRC: the D bus

The spec's order. The D bus is 40 bits.

| Code | Name | D |
| --- | --- | --- |
| 0 | ZERO | 0 |
| 1 | VMEM | vector memory's latch, through the crossbar |
| 2 | OPBUF | OPBUF, through the crossbar |
| 3 | CROM | the constant ROM's word at IMM + the ROM index (**Decided:** the index; 13 bits, so all 8K words) |
| 4 | PROD | the multiplier's product, placed by MSEL |
| 5 | ALIGN | the aligner's output |
| 6 | IMM | IMM, 12 bits, zero-extended; the exponent group reads it as 12-bit two's complement |
| 7 | LZC | the leading zeros of the Y latch, 0-40 (to the exponent group as to the mantissa) |

**The Y latch** holds the mantissa group's Y from the last cycle, and the E latch the exponent group's: the aligner
and the leading-zero counter work on them.

**The ROM index** (**decided**) is a 13-bit register, loaded by VMEM's LDROM. Without it IMM's 12 bits reach only
half the 8K words, and a table can't be indexed by data (the seeds by a mantissa's top bits, the powers of ten by an
exponent). The microcode keeps it 0 where it reads by IMM alone.

**The crossbar** (**decided**; the design's "load/store crossbar") moves a value between memory's byte lanes and
the sign, exponent and mantissa, by the format latch: FMT's codes, and 8, its own, for OPBUF's bytes 4-7 as an INT32
(the fixed-point commands' second operand). The value is −1^sign × mantissa × 2^(exponent − 40):

- **Loading** (DSRC VMEM, OPBUF): an MBF value or IEEE32's gives its mantissa with the leading 1 at bit 39 and its
  exponent unbiased (MBF's byte less 128; IEEE's field less 126, so IEEE's infinities and NaNs give 129); a zero (an
  MBF exponent byte 0, an IEEE exponent field 0) gives 0, exponent 0, sign 0. MBF64's 56 bits give their top 40,
  the other 16 ORed into bit 0. An integer gives its magnitude, exponent 40, and its sign; FIXED the same with
  exponent 24. Formats 9-15 give 0 (AP7 proposes 9 and 10, [below](#a-jobs-arguments-the-format-latch-between-elements-and-text-ap7)).
- **Storing** (HOST OPBUF, VMEM's writes): the mantissa's Y, the exponent's Y and R[A]'s sign, placed by the same
  rules backwards; a mantissa of 0 writes the format's zero. MBF32 and IEEE32 take bits 38-16, MBF40 38-8, MBF64
  38-8 then zeros; an integer the mantissa's low bits, negated with the sign. Only the format's bytes change. The
  crossbar only places bits: the microcode rounds and ranges first.
- **The format latch** is FMT when CMD is written, the job's format when a job starts, and VMEM's LDFMT's.

## ALIGN: the aligner and the multiplier's latches

| Code | Name | What |
| --- | --- | --- |
| 0 | PASS | the Y latch unshifted |
| 1 | RIMM | right by IMM bytes, 0-4 |
| 2 | LIMM | left by IMM bytes, 0-4 |
| 3 | REXP | right by the E latch's bytes (the exponent difference ÷ 8; 0 if it isn't positive; 5 or more shifts everything out) |
| 4 | LLZC | left by the Y latch's leading zeros ÷ 8 |
| 6 | LDMA | the multiplicand latch MA ← Y (**decided**) |
| 7 | LDMB | the multiplier latch MB ← Y (**decided**) |

Code 5 is reserved. A right shift ORs the bytes it shifts out into sticky. The shifts act only in a word whose DSRC
is ALIGN (`uasm.py` refuses one that isn't); LDMA and LDMB load in any word. The bit part of an alignment is the
slices' shifts (RAMD with FS or 0 fill).

## MSEL: the multiplier, or the sign unit

**With DSRC PROD,** MSEL is *i* × 4 + *j*: the significant byte *i* of MA times byte *j* of MB (byte 0 is bits 8-15
of the 40, byte 3 bits 32-39), a 16-bit product. **Decided:** it lands on D at byte max(0, *i* + *j* − 3). A
32 × 32 multiply sums the weights 0-2 at byte 0, shifting the sum a byte right after each (its bytes out into sticky),
then weights 3-6 at bytes 0-3: the sum is the product's top 40 bits, exact, and sticky the rest. Sixteen products
and three shifts.

**Otherwise MSEL is SGN,** the sign unit's operation (**decided**; the design's 16 sign bits beside the slices had
no control):

| Code | Name | What |
| --- | --- | --- |
| 0 | KEEP | nothing |
| 1 | COPY | S[B] ← S[A] |
| 2 | NEG | S[B] ← not S[A] |
| 3 | CLR | S[B] ← 0 |
| 4 | SET | S[B] ← 1 |
| 5 | XOR | S[B] ← S[A] XOR S[B]: a product's or a quotient's sign |
| 6 | XBAR | S[B] ← the crossbar's sign (a load) |
| 7 | INV | S[B] ← not S[B] |
| 8 | N | S[B] ← this cycle's mantissa F's top bit (a two's complement result's sign) |
| 9 | TSTA | with HOST's FLAGS, the N flag latches S[A] instead of F's top bit |
| 10 | TSTX | with HOST's FLAGS, the N flag latches S[A] XOR S[B]: do the signs differ? |

Codes 11-15 are reserved. COND has no sign of its own; TSTA and TSTX bring a sign to N.

## VMEM: vector memory and the address units

| Code | Name | What |
| --- | --- | --- |
| 0 | NONE | |
| 1-3 | RDA, RDB, RDD | read the element at pointer A, B or D into vector memory's latch |
| 4-6 | WRA, WRB, WRD | write the Y bus there, through the crossbar |
| 7 | LDROM | the ROM index ← Y's low 13 bits (**decided**) |
| 8 | LDFMT | the format latch ← Y's low 4 bits (**decided**) |
| 9-14 | RDA+ … WRD+ | 1-6, then the pointer steps by its stride |
| 15 | | reserved |

**The address units** A, B and D each hold an element's index (the slot; with PACKED, slot × 2 + half) and a stride,
signed, in elements; a step adds the stride. The front end sets them from JOB's handles, offsets and strides when the
job starts. With PACKED a read takes the half's 4 bytes into the latch's bytes 0-3, and a write writes only them.
COND's packed half (`D`) is pointer A's half bit (**decided**).

## HOST: the host's side

Bit 3 is **FLAGS** (**decided**): the slice flags latch at the end of this word, and only then, so a test may come
any number of words after the operation that set them. Bits 2-0:

| Code | Name | What |
| --- | --- | --- |
| 0 | NONE | |
| 1 | OPBUF | OPBUF ← the Y bus, through the crossbar |
| 2 | TEXT | TEXT's next byte ← Y's low byte; the pointer goes back to 0 at each CMD |
| 3 | DONE | the scalar command ends: BUSY clears, DONE and IRQ set |
| 4 | ERR | Y's low byte ORed into ERRCODE, ERR set; in a job, the first exception's class (OVF, UNF, DZ, OPERR, in that order of bits) and its element kept for the REPLY |
| 5 | CLRSTK | sticky ← 0 (an aligner's or RAMD's bits in the same word still go in) |
| 6 | ENDEL | the element ends: the element counter less 1, the elements done plus 1 |
| 7 | JOBEND | the job ends: the front end queues its REPLY |

**The flags** HOST's FLAGS latches: Z (the mantissa's F is 0), N (its top bit, or a sign by SGN), C, V, the
normalized bit (bit 39 of what the mantissa group writes, after its shifter: a normalize loop's test), the exponent
negative (its F's bit 11) and the exponent zero. **Sticky** changes by its own rules above; the element count, Q0,
and the host's and the job's requests are live.

## SEQ and the mapping RAM

The Am2910's sixteen instructions, as the spec says. NEXT/IMM is D for those that read it (CJS, CJP, PUSH, JSRP,
JRP, RPCT, CJPP, LDCT, TWB): `uasm.py` refuses IMM in their words.

- **JMAP** takes the mapping RAM's entry `$100` + the job's operation, and clears "job pending" (**decided**).
- **CJV** (on pass) takes the mapping RAM's entry for CMD, the host command latch's whole byte, and clears "host
  command pending" (**decided**: the spec's "CJV's vector input is the host command latch", through the mapping
  RAM, so the vector is the command's routine).
- **The bank:** an address from NEXT takes the microword's BANK; from the mapping RAM, the entry's bit 12; from the
  stack or the register, the bank kept with it; µPC, the current bank. `uasm.py` sets BANK to the target's bank and
  refuses a branch from bank 0 into bank 1.
- **The stack** is 5 deep. A push when it is full writes over the top entry; a pop when it is empty does nothing, and
  an empty stack's top reads `$0000` in bank 0 (**decided**, where the part's behaviour isn't a design's to rely
  on).
- **The register/counter** is 12 bits, loaded from NEXT (LDCT, PUSH on pass) with BANK kept beside it.
- **BRK** halts the card before the word runs, as UBRK's match does (STATUS's HALTED).

## The kernel's skeleton

`ucode/kernel.uc` (AP6): `$0000` the reset, `$0001` the no-routine trap (NOUCODE, then DONE), the idle loop, which
calls a scalar command's routine by CJS and CJV (it returns by CRTN with DONE) and goes to a job's by JMAP (it ends
with JOBEND back to the loop), BADOP for every CMD contracts/host.md doesn't have, NOP, and the job SYNC. A scalar
command between a job's elements is the same call, from the job's loop (AP8).

## A job's arguments, the format latch between elements, and text (AP7)

**Decided (AP7) by the owner on 2026-12-18, open to revision before AP8 freezes the microword;** AP6 left these three for AP7 to settle with the jobs' reference
([docs/ref.md, "Jobs"](ref.md#jobs-ap7-2026-12-18)). Nothing here changes `microword.py`'s fields or codes: each
uses the format latch's free codes 9-15, which load 0 today. AP8 builds them, in `microword.py` and `usim.py`
together, before the freeze.

**1. How a job's FLAGS and PARAM reach the microcode.**

- **What the front end sets** when a job passes its checks: the address units (each pointer's index, its stride,
  PACKED's halves), the element counter (COUNT), the format latch (JOB's FMT; for VCONV, PARAM's low nibble), and
  a **job argument latch** holding OP, FLAGS, SCALAR, PARAM and FMT. Then "job pending", and JMAP. SCALAR already
  reaches the slices through RSEL (above).
- **How the microcode reads the latch:** format code **9, JOBARG**. With the format latch at 9, DSRC OPBUF takes the
  job argument latch instead of OPBUF, as an integer: D's bytes 0-4 are FLAGS, PARAM, SCALAR, FMT and OP, the
  exponent 40, the sign 0. A routine that needs them starts with LDFMT 9, one word that writes D into R12 (the
  jobs' scratch), and LDFMT back from R12's FMT byte; ACC and COMPLEX are then tests of R12 (AND with IMM, Z). A
  routine that needs none of them reads nothing.
- **Why this way:** DSRC's eight codes and COND's sixteen are all used; the discrete build's Am2901s can't be
  written from outside the slices, so the front end can't put the arguments in R12 itself; and choosing a routine
  for each combination of the flags through the mapping RAM would take an entry for each operation and
  combination. The crossbar's free format codes cost no microword bits. The alternative, DSRC widened to 4 bits
  from the reserved bit 0, costs the last spare bit for one read a job.

**2. A scalar command served between a job's elements overwrites the format latch.**

- **Recommendation: the hardware does nothing; the job's loop restores what it needs.** A scalar command's routine
  may change the format latch, the ROM index, Q, sticky, the flags, the Y and E latches and the multiplier's latches.
  The rule for job routines: across the element boundary where a command may be served, the job's state lives only
  in R12-R15, the address units and the element counter.
- The loop tests "host command pending" (COND `A`) at each element's end and calls the served command as the idle
  loop does (CJS to a CJV). Its return lands on a restore of two or three words: LDFMT from R12's FMT, and LDROM
  where the routine indexes the ROM. A job with no scalar traffic never runs it.
- **The alternative,** a second format latch owned by the job, chosen by the crossbar while a job's VMEM access
  runs, is more logic in three builds (the RTL, the discrete crossbar's control, the HLE's model) to save those
  words, and the ROM index would still need its restore. Not recommended.

**3. A path for the microcode to read text (ATOF), and to write it to vector memory (the job's FTOA).**

- Format code **10, BYTE:** with the format latch at 10,
  - DSRC OPBUF gives TEXT's byte at the text pointer, and DSRC VMEM byte (pointer mod 8) of vector memory's
    latch, each as an unsigned integer in D's low byte (the exponent 40, the sign 0), and the read steps the
    pointer;
  - a VMEM write writes Y's low byte to byte (pointer mod 8) of the slot alone, and steps the pointer.
- **The text pointer** goes to 0 at each CMD (HOST TEXT's, as now), and at a job's start to its offset's byte in
  the slot (4 for a packed half 1). The job's routine steps the address unit (RDA+, WRD+) each time the pointer
  passes a slot's end.
- So the scalar ATOF reads TEXT, the job's ATOF reads vector memory, and the job's FTOA writes it, with one routine
  each way: only the format latch and the DSRC code differ. HOST TEXT stays the scalar FTOA's write. The front end
  copying TEXT to and from vector memory, the alternative, would share TEXT between a job and the scalar commands
  served inside it.

## Open for AP8, before the freeze

- **The three above,** once the owner has decided them.
- **The microcycle counts** of everything here are the microcode's to measure (spec, section 3).
