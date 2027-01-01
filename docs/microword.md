# The microword's codes

**Status: AP6 (2026-12-18); AP8's kernel (2026-12-19, ooap issue 16); LDPTR and the bounded address units (2026-12-29,
ooap issue 29); the one-cycle multiplier, the barrel shifter, DSTEP, TSTLT, the raw formats, ARGS2 and the address
units' widths, rows and modes (2026-12-30, ooap issue 46, U1-U6 and H2-H5, decided by the owner with the design);
the address units' group, own-rows and indexed modes (2026-12-30, ooap issue 46, the owner's "yes").**
What each field of the 72-bit microword does, code by code.
[The spec's section 8](spec.md#8-the-microcode-engine) gives the fields, their bits, and the codes of SEQ, COND and
the slices; this page gives the rest, which section 8 left to AP6, and the datapath's behaviour that a build needs
to run the microcode bit for bit. `tools/microword.py` holds the numbers (and writes `microword.h`); `tools/usim.py`
runs them; ooe-6502's engine and the RTL are written from this page and the spec, never from the Python.

Everything marked **decided** is a choice the spec left open, made here and accepted by the owner on 2026-12-18
(AP6 and AP7) and 2026-12-19 (AP8's kernel). The microword freezes when AP8's kernel runs (the plan's question 4):
AP8 group 1 (ooap issue 16) is that kernel, running under `usim.py` over the vectors. From its merge, a change to
anything here goes to the owner first, with why, and into [design.md's change log](design.md#change-log).

## One microcycle

A microword runs in one microcycle. In it:

1. **The D bus** takes DSRC's source; the exponent group takes its own D (below).
2. **Both slice groups** compute, on the A and B addresses, D, and CARRY's carry-in and fill.
3. **The sign unit, HOST and VMEM** act on the Y bus.
4. **The sequencer** picks the next microaddress, testing COND on the state the last cycle left (the pipeline
   register's one-cycle delay).
5. **At the cycle's end** the register file, Q, the signs, the flags (with HOST's FLAGS bit), sticky, the latches
   (Y, the multiplier's, vector memory's, the ROM index, the format), and the element and row counters take their
   new values together.

So a word never sees its own effects: what it writes, the next word reads. `uasm.py` refuses a COND test of something
the same word changes (a flag it latches, sticky, Q0, the element count).

## The register file and its addresses

- **A and B** address both groups' 16-word register files, and the 16 sign bits beside them.
- **RSEL** (bits 2-1, **decided**; the spec has them reserved): 1 takes A from REGSEL's *s*, 2 takes B from REGSEL's
  *d*, 3 both; 0 takes both from the microword. While a scalar command is **served**, from the CJV that takes its
  routine to its DONE, *s* and *d* are REGSEL's nibbles; otherwise both are the running job's SCALAR (JOB's +19).
  BUSY, set at CMD's write, is only the host's bit: a job mid-element when CMD is written keeps its SCALAR until
  its jnext serves the command (ooap issue 37). Without it a routine couldn't reach R[d] and R[s]
  short of a copy for each register. Bit 0 stays reserved, 0.
- **The split** (spec, section 8; relaxed by the owner, 2026-12-19): a scalar routine never writes R12-R15; a job's
  routine keeps nothing in R8-R11 across an element's end, where a scalar command may be served, and may use them
  within an element, so the primitives are written once and shared. `uasm.py` checks every word under `.context
  scalar` (not R12-R15) or `common` (neither) for a write by either group or the sign unit to a register the
  microword names; `job` has no check of its own, since an element's end is the routine's to keep to. A write
  through RSEL goes to R0-R7, the host's.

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
- **DSTEP** (SGN code 11, below) overrides the mantissa group's function, carry-in and fill for its word.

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
| 4 | PROD | a part of the multiplier's product, named by MSEL ([below](#msel-the-multiplier-or-the-sign-unit)) |
| 5 | ALIGN | the barrel shifter's output |
| 6 | IMM | IMM, 12 bits, zero-extended; the exponent group reads it as 12-bit two's complement |
| 7 | LZC | the leading zeros of the Y latch, 0-40 (to the exponent group as to the mantissa) |

**The Y latch** holds the mantissa group's Y from the last cycle, and the E latch the exponent group's: the aligner
and the leading-zero counter work on them.

**The ROM index** (**decided**) is a 13-bit register, loaded by VMEM's LDROM. Without it IMM's 12 bits reach only
half the 8K words, and a table can't be indexed by data (the seeds by a mantissa's top bits, the powers of ten by an
exponent). The microcode keeps it 0 where it reads by IMM alone.

**The crossbar** (**decided**; the design's "load/store crossbar") moves a value between memory's byte lanes and
the sign, exponent and mantissa, by the format latch: FMT's codes, and 8, its own, for OPBUF's bytes 4-7 as an INT32
(the fixed-point commands' second operand). The value is −1^sign × mantissa × 2^(exponent − 40), but for the raw
formats, which only place bits:

- **Loading** (DSRC VMEM, OPBUF): an MBF value or IEEE32's gives its mantissa with the leading 1 at bit 39 and its
  exponent unbiased (MBF's byte less 128; IEEE's field less 126, so IEEE's infinities and NaNs give 129); a zero (an
  MBF exponent byte 0, an IEEE exponent field 0) gives 0, exponent 0, sign 0. MBF64's 56 bits give their top 40,
  the other 16 ORed into bit 0. An integer gives its magnitude, exponent 40, and its sign; FIXED the same with
  exponent 24. Format 9 gives the argument latch, 13 the second
  ([below](#a-jobs-arguments-the-format-latch-between-elements-and-text-ap7)), and 10 a byte. **11 RAWS and 12
  RAWU** (ooap issue 46, U4) give an element's two's complement bits, its width's bytes (1, 2 or 4; a slot's bytes
  0-3; OPBUF's bytes 0-3) as vector memory's latch was read, sign-extended (RAWS) or zero-extended (RAWU) to 32
  bits, at mantissa bits 39-8, with the exponent 0 and the sign 0 (**PROPOSED**, ooap issue 46's step 3: the
  crossbar only places the bits). At bits 39-8 the ALU's carry and overflow out of bit 39 are 32-bit
  overflow's. 14-15 give 0.
- **Storing** (HOST OPBUF, VMEM's writes): the mantissa's Y, the exponent's Y and R[A]'s sign, placed by the same
  rules backwards; a mantissa of 0 writes the format's zero. MBF32 and IEEE32 take bits 38-16, MBF40 38-8, MBF64
  38-8 then zeros; an integer the mantissa's low bits, negated with the sign; RAWS and RAWU mantissa bits 39-8 as
  they are, unrounded, of which the element keeps its low bytes. Only the format's bytes change. The
  crossbar only places bits: the microcode rounds and ranges first. **A VMEM write's bytes** in a slot, by the
  format latch: MBF40 0-4; MBF32, INT32, FIXED, IEEE32, RAWS and RAWU 0-3; INT8 0; INT16 0-1; MBF64 0-7; 8 (INT32HI)
  4-7; 10 (BYTE) the text pointer's byte (below); 9 and 13-15 none, the write dropped with no exception. **In an
  element narrower than a slot** (its unit's width, [VMEM](#vmem-vector-memory-and-the-address-units)) the same
  bytes from the element's start, at most its width: a halfword's RAWS store writes 2 bytes (ooap issues 39 and 46).
- **The format latch** is FMT when the command is served (its CJV; FMT as it was at CMD's write), the job's format at
  the job's JMAP (when its routine starts, so a command the idle loop serves between the job's handover and its JMAP
  doesn't leave its FMT there), and VMEM's LDFMT's.

## ALIGN: the aligner and the multiplier's latches

**A barrel shifter** (ooap issue 46, U2): any shift of the Y latch by 0-40 bits in one microcycle.

| Code | Name | What |
| --- | --- | --- |
| 0 | PASS | the Y latch unshifted |
| 1 | RIMM | right by IMM bits, 0-40 |
| 2 | LIMM | left by IMM bits, 0-40 |
| 3 | REXP | right by the E latch's bits (the exponent difference; 0 if it isn't positive; 40 or more shifts everything out) |
| 4 | LLZC | left by the Y latch's leading zeros, 0-40: a normalize in one word (a Y of 0 stays 0) |
| 6 | LDMA | the multiplicand latch MA ← Y (**decided**) |
| 7 | LDMB | the multiplier latch MB ← Y (**decided**) |

Code 5 is reserved. A right shift ORs the bits it shifts out into sticky; a left shift's bits out of the top are
lost. The shifts act only in a word whose DSRC is ALIGN (`uasm.py` refuses one that isn't, and an IMM past 40);
LDMA and LDMB load in any word. (At AP6 the aligner shifted whole bytes and the slices the bits left; the kernel's
`RIMM 3` and the primitives' `RIMM 1` and `LIMM 1` became 24 and 8 bits, the same shifts.)

## MSEL: the multiplier, or the sign unit

**With DSRC PROD** (ooap issue 46, U1), the multiplier gives the whole product of MA's and MB's bits 39-8, 32 bits
each (a mantissa's significant bits, or a raw integer's place), in one microcycle, and MSEL names the part on D.
The part is in each word, so there is no placement latch for a served command to disturb, and nothing to reset:

| Code | Name | D |
| --- | --- | --- |
| 0 | HI40 | the unsigned product's bits 63-24 at D's 39-0; its bits 23-0 ORed into sticky (a mantissa's product, exact for rounding) |
| 1 | FIX | the signed product's bits 47-16 at D's 39-8 (FixedMul: id's `(a * b) >> 16`) |
| 2 | LO32 | the product's bits 31-0 at D's 39-8 (C's 32-bit multiply; the same bits signed or unsigned) |
| 3 | HI32 | the signed product's bits 63-32 at D's 39-8 (with LO32, the 64-bit product) |

Codes 4-15 are reserved: D is 0 (`uasm.py` refuses them by name). In the three 32-bit parts D's bits 7-0 are 0.
An unsigned 64-bit product's top 32 bits are HI40's bits 39-8. (At AP6 MSEL named a byte of each latch for an 8 × 8
table, and a 32 × 32 product took sixteen of them and three shifts.)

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
| 11 | DSTEP | a divide step (ooap issue 46, U3), below |
| 12 | TSTLT | with HOST's FLAGS, the N flag latches this cycle's N XOR V: signed "less than" after a subtraction (U5) |

Codes 13-15 are reserved. COND has no sign of its own; TSTA, TSTX and TSTLT bring one to N. **TSTLT** after
R − S (or S − R) of two values at the same place, 32-bit integers at bits 39-8 for one, is R < S signed, also where
the subtraction overflows (INT32_MIN − 1), which N alone gets wrong; COND's sixteen codes are all used.

**DSTEP** is the classic bit-slice divider's step, one quotient bit a microcycle, in the mantissa group. Its MI
gives the destination and the sources, and DSTEP replaces the function and the carry-in: **R + S with carry-in 0
when the latched N flag is set** (the last step's partial remainder negative), **else S − R with carry-in 1.** The
shift's fill (RAMQU's into Q, or RAMU's) is **the quotient bit, the inverse of this cycle's F's top bit**, whatever
CARRY says; the exponent group takes CARRY as usual. A DSTEP word carries HOST's FLAGS so that the next one sees
this one's sign. With the divisor in A, the partial remainder in B and RAMQU, each step is r ← 2(r ± d) with Q's
top bit coming in below and the quotient bit going into Q; the divisor sits at least a bit below the top, so the
remainder's sign is kept across the shift, and the first step needs N clear. With MSEL shared, a word with DSRC PROD
can't use DSTEP or TSTLT (`uasm.py` refuses it).

## VMEM: vector memory and the address units

| Code | Name | What |
| --- | --- | --- |
| 0 | NONE | |
| 1-3 | RDA, RDB, RDD | read the element at pointer A, B or D into vector memory's latch |
| 4-6 | WRA, WRB, WRD | write the Y bus there, through the crossbar |
| 7 | LDROM | the ROM index ← Y's low 13 bits (**decided**) |
| 8 | LDFMT | the format latch ← Y's low 4 bits (**decided**) |
| 9-14 | RDA+ … WRD+ | 1-6, then the pointer steps by its stride |
| 15 | LDPTR | the unit NEXT's low 2 bits name (1 A, 2 B, 3 D) ← its job start + Y (**decided**, 2026-12-29) |

**The address units** A, B and D (ooap issue 46, H2-H5) each hold an element's index, in elements of the unit's
**width** (1, 2, 4 or 8 bytes, JOB's WIDTHS: element *i* is vector memory's bytes *i* × width on, a 20-bit byte
address for the 1 MB), a **stride** (16 bits, signed, in elements), its row's start and a **pitch**, and a **mode**
(JOB's MODES). The front end sets them from JOB's handles, offsets, strides, pitches, WIDTHS and MODES when the job
starts.

**The units' three modes** (**decided**, ooap issue 46: the owner's "yes" of 2026-12-30). The front end also sets each
unit's way of moving from the operation (OP), for the built-in operations only, as `ref/jobs.py`'s `Unit` and `units`
place their elements and as contracts/host.md has a pair's and a vector's strides and pitches count pairs and
vectors. An overlay's units are all group width 1 and neither of the others, so they move as they always did.

- **(a) The group width** *w*, every unit: 1; 2 for a pair (every operand with COMPLEX, FFTPASS's three, VATAN2's D,
  VCROSS's A and B); 4 for MAT4's A and D (a vector). The unit's element is a group's part: a step goes to the
  group's next element, and from the group's last element the unit moves on to the next group, by stride × *w*; a
  row moves by pitch × *w*. With *w* 1 that is the step and the row as they were.
- **(b) Rows by its own steps** (VCOMPRESS's D, VEXPAND's A, the packed operand): the unit counts its own groups
  stepped, and after COUNT of them it goes to its row's start plus its pitch (× *w*), as a row's end takes the others;
  it ignores ENDEL's row change. So its packed element *n* is row *n* ÷ COUNT's element *n* mod COUNT, however many
  of the others' elements went by.
- **(c) Indexed** (VSCATTER's and VHIST's D, VGATHER's B, the table): its LDPTR places it at its row's start + Y ×
  stride × *w*, Y's low *b* bits reversed first in a bit-reversed unit (as its step reverses its element's number),
  with LDPTR's bounds check and OPERR (below); its steps then go through the group as (a). Its row's start moves
  at ENDEL's row change as any unit's does.

- **A read** of an element narrower than a slot takes its bytes into the latch's bytes from 0, the rest 0, or, with
  the format latch at 8 in the read's word, into bytes 4-7; a slot's read, and any read with the format latch at
  10 (BYTE), takes the whole slot. The latch keeps the width it was read at, for RAWS and RAWU. **A write** writes
  only the format's bytes, at most the element's width from its start (for format 8, the value's bytes 4-7). So an
  element written and read back in the same format gives the same value (ooap issues 40 and 44).
- **A step** (RDA+ … WRD+): within a group (a), the group's next element; from a group's last element, a linear
  unit adds the stride × *w*; a **circular** unit adds it modulo its handle's elements (the handle's whole length is
  the buffer), so it never leaves the handle; a **bit-reversed** unit counts its group *n* in the row and goes to the
  row's start plus *n* with its low *b* bits reversed (the bits above as they are), times the stride × *w*, *b*
  being PARAM's high byte.
- **Rows** (H4): a row counter sits beside the element counter. At the end of a row (HOST ENDEL taking the element
  counter to 0 with rows still to run), every unit but one that runs its rows by its own steps (b) goes to its row's
  start plus its pitch × *w* (a circular one's modulo its handle), in the same cycle, and the element counter is
  COUNT again. So "element count zero" (COND 9) comes at the last row's end only, and a 2-D job's microcode is a 1-D
  loop. A row's start inside the handle clears a unit's outside bit, as an LDPTR does; a handle-0 unit stays
  outside.

**COND `D`, AODD** (**PROPOSED**, ooap issue 46's step 3; it was PACKED's half): pointer A's element index is odd,
in elements of its width, whatever the width. With four-byte elements it is the high half of a slot, as the half
bit was; it is a tap of the index's bit 0, so it needs nothing new.

**LDPTR and the bounded units** (ooap issue 29, D6; decided by the owner on 2026-12-29, a change after the freeze:
[design.md's change log](design.md#change-log)). Without it no microword can point a unit at a computed index, so no
microcode could walk a table, follow a node's child or keep a stack in vector memory.

- **Which unit:** NEXT's low 2 bits, 1 A, 2 B, 3 D (0 loads none). So an LDPTR word neither branches (its SEQ is one
  that doesn't read NEXT) nor reads IMM; `uasm.py` refuses one that tries, and writes the unit from `unit=`.
- **What it loads:** the unit's job start (the operand's first element: its handle's start plus its offset) + Y, Y
  the mantissa group's 40-bit two's complement value, in elements of the unit's width. The sum is checked as the
  20-bit units do it (below), with no wrap and no truncation, against [0, the handle's elements). A circular unit
  is checked the same way, not taken modulo (**PROPOSED**, ooap issue 46's step 3: a modulo of any Y is a divide,
  where the step's wrap is one compare and subtract). A circular unit's job start is its first element as placed,
  taken modulo the handle at the job's start, so a first element past the handle's end counts from the element it
  lands on, and LDPTR 0 is that element (ooap issue 52); a bit-reversed unit's next step goes on from its row's next
  element as its mode says. An LDPTR places the unit at a group's first element. **There is no multiply by the
  stride** but in an indexed unit (c): elsewhere the stride is kept, for stepping (RDB+ walks a record's fields after
  an LDPTR to it), and an overlay scales Y by its record's size itself, by shifts or the multiplier.
- **An indexed unit's LDPTR** (c) loads its row's start + Y × stride × *w* instead, checked against its handle as
  any LDPTR is, so an index outside the handle is OPERR and the access dropped (a read gives 0), VSCATTER's,
  VHIST's and VGATHER's rule. A Y beyond its 21 bits is outside, but where the stride is 0 (the product is 0
  whatever Y is). **The check covers the whole product,** Y × stride up to 37 bits signed before × *w*: a product
  whose bits above the 22-bit add aren't all equal to its sign is outside, and never wrapped back inside the handle
  by the add's dropping them. An indexed unit is never circular: the front end refuses a circular one with `E_BADJOB`
  (contracts/host.md; the owner, 2026-12-30), so its sum is never taken modulo.
- **Each unit keeps its handle's bounds,** and every access through it is checked. A unit outside its handle, by an
  LDPTR or by a step, has its **outside** bit set; an LDPTR inside the handle clears it. While it is set, a read
  gives 0 (the format's 0) and a write is dropped, each reporting OPERR at that element as a job exception (the first
  is kept for the REPLY), and the job runs on. For reads that is VGATHER's rule; the dropped write is new.
  A unit whose JOB handle is 0 has no elements, so it starts the job outside: every read through it gives 0 and
  every write is dropped, each with OPERR, and since its bounds are its handle's, no LDPTR brings it inside.
  **While a unit is outside, its index is the last one it held inside its handle** (the step or LDPTR that would
  have left it is not taken; a handle-0 unit's is 0), so COND's AODD (`D`, pointer A's index's bit 0) reads that
  index's bit 0; and **a dropped BYTE-format write doesn't step the text pointer** (`tools/usim.py` does both so;
  ooap issue 37).
- **A file that uses it says so:** `needs` bit 0 in its `.MC` header ([contracts/firmware.md](../contracts/firmware.md)),
  which `uasm.py` sets for any word with VMEM 15, so a card without LDPTR refuses it with `E_UCNEED`.
- **Its cost** (grown with H3's 20-bit indices, RD46-9): a 2-bit decode of NEXT, gated by VMEM 15; the check is Y's
  top 20 bits all equal to its sign, leaving Y 21 bits signed; the start less the handle's first element is 20 bits
  unsigned (a byte handle has up to 2^20 elements); their sum, a 22-bit signed add, compared with 0 and the size; and
  a compare on every access. **The three modes** (above) add one product, for an indexed unit's LDPTR: Y's 21
  bits by the stride's 16, signed (× *w* is a shift of 0-2 bits), one for the three units, as a word loads one
  unit. A 21 × 16 product doesn't fit one of the ECP5's 18 × 18 multipliers, so it takes two (Y's low 17 bits,
  unsigned, by the stride, and its high 4 bits, signed, by the stride, the second shifted 17 and added): on the
  LFE5U-45F, 14 of its 72 multipliers with the multiplier's and the lane unit's (docs/design.md, "What fits"). And a 2-bit counter of a group's parts in each unit, and a 16-bit count of its own
  groups, compared with COUNT, in a unit that runs its rows by its own steps.

## HOST: the host's side

Bit 3 is **FLAGS** (**decided**): the slice flags latch at the end of this word, and only then, so a test may come
any number of words after the operation that set them. Bits 2-0:

| Code | Name | What |
| --- | --- | --- |
| 0 | NONE | |
| 1 | OPBUF | OPBUF ← the Y bus, through the crossbar |
| 2 | TEXT | TEXT's next byte ← Y's low byte; the pointer goes back to 0 at each CMD |
| 3 | DONE | the scalar command ends: BUSY clears, DONE and IRQ set |
| 4 | ERR | while a command is served, Y's low byte ORed into ERRCODE, ERR and IRQ set when that byte isn't 0 (host.md's STATUS; ooap issues 42 and 44); otherwise, in a job, the first element with an exception kept for the REPLY, with the lowest class that element raises (OVF, UNF, DZ, OPERR, in that order of bits): while the kept exception is on the element the job is on, a later ERR of a lower class replaces the status (one compare in the card) |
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

## The kernel and the primitives

`ucode/kernel.uc`: the skeleton (AP6): `$0000` the reset, `$0001` the no-routine trap (NOUCODE, then DONE), the idle
loop, which calls a scalar command's routine by CJS and CJV (it returns by CRTN with DONE) and goes to a job's by JMAP
(it ends with JOBEND back to the loop), BADOP for every CMD contracts/host.md doesn't have, NOP, and the job SYNC.
AP8 (ooap issue 16) adds:

- **`args`**, a scalar routine's first call: the argument latch (format 9) into R8, the mode word, and sticky clear.
  The format latch is left at 9, so a routine reads OPBUF by FMT before it, and sets the format it writes OPBUF in
  (LDFMT from IMM) before that write.
- **`jargs`**, a job routine's first call: the argument latch into R12, then **`jrest`**: R8 from R12, the format
  latch from R12's FMT byte, sticky clear.
- **`jnext`**, called by a job's loop at each element's end: a waiting scalar command is served by the idle loop's
  own call, then `jrest` puts back what the job keeps. **`jend`**: JOBEND, the REPLY with the exception HOST ERR
  kept.

**A job operation's stack** (ooap issue 69): JMAP reaches a job's routine with the stack empty, so what its calls
push, a command served at `jnext` counted in (`jnext`'s call, then its own 3), is all the stack holds, and it goes
at most 5 deep. A job calls `jnext` only at its top level, never from a routine it calls, so a served command's
routine always runs at the same depth below JMAP, whatever the job's own helpers do. `uasm.py` refuses a bank 0 job
operation that breaks either, and names its deepest path; an overlay's operations are held to the 5 through the
call table's depths (contracts/firmware.md, "The call table").

**The call table** (ooap issue 29), `$0080-$00FF` (`ucode/calls.uc`): an overlay's interface to bank 0, an entry a
word that jumps to its routine. Its entries, their stack depths and what each changes are [contracts/firmware.md,
"The call table"](../contracts/firmware.md#the-call-table). Two rules bind bank 0's microcode: no entry reaches HOST
DONE, TEXT or OPBUF, and no scalar routine goes more than 2 deep on the stack or changes more than `jnext` lists
(never R12-R15, a pointer or the Am2910's counter), so `jnext` has a fixed depth (3) and fixed changes. The table
only shrinks against `contracts/calls.sym`, the frozen one.
`fldv` and `fstv` (`ucode/sfloat.uc`) are FLD's and FST's job-safe entries, through pointers A and D; FLD and FST
share their format code with them (`fldcvt`, `fstcvt`). The exact integer entries (`ucode/fixint.uc`, ooap issue 46's
step 4: `fxmul`, `fxdiv`, `imul`, `idiv`, `ildv`, `istv`, `icmp`) work on raw 32-bit values at bits 39-8, on the
product's parts, DSTEP, TSTLT and the raw formats; `jargs2` (`kernel.uc`) puts ARGS2 in R13. The float arithmetic
(`sfloat.uc`, step 6), FADD, FSUB, FMUL, FDIV and FSQRT, works on RW (src, then the result) and RT (R[d], by `getd`,
which brings S[d] over by TSTX) and ends with R[d] = RW; MBF mode's rounding as GW-BASIC's $ROUNS does it is
`mbfrnd`, and `rnde` is `round` by the even rule in either mode. FXMUL, FXDIV and FXRECIP (`fixint.uc`) read OPBUF
raw and through format 8, and write it back raw.

**The registers the routines share** (`kernel.uc`'s names, in `ucode/names.uc`, which an overlay includes too): R8 (RM) the mode word, the argument latch as read,
FMT and the mode in its exponent; R9 (RW) the working value; R10 and R11 (RT, RK) temporaries; R12 (RJ) and R13
(RJ2) a job's arguments, when it reads them.

**The primitives** (`ucode/prim.uc`, `$0100`) work on RW, with the precision (SINGLE: 24 bits, else 32) and the rule
(ROUND: to even, else away from zero) from RM's exponent: `norm` (by the LZC and the aligner, then a bit at a time),
`round` (under SINGLE a byte right first, so the guard is always bit 7; sticky folded into bit 0; a carry out of
the top seen as a mantissa of 0 after the cut), `range` (saturate with OVF, flush with UNF), `zero`, `max`, `denorm`
(right until the exponent is R11's, bytes then bits, into sticky) and `toint` (truncate to an integer of R10's
exponent bits, saturating with OPERR). A caller that rounds a store to 24 bits sets SINGLE in RM first. FLD and FST
(`ucode/sfloat.uc`, `$0300`) are their first callers.

## A job's arguments, the format latch between elements, and text (AP7)

**Decided (AP7) by the owner on 2026-12-18; the first revised by the owner on 2026-12-19 (AP8).** AP6 left these
three for AP7 to settle with the jobs' reference ([docs/ref.md, "Jobs"](ref.md#jobs-ap7-2026-12-18-host-04s-job-ooap-issue-46)). Nothing here
changes `microword.py`'s fields or codes: each uses one of the format latch's free codes 9-15. AP8 built them in
`usim.py` (ooap issue 16).

**1. How a job's FLAGS and PARAM reach the microcode.**

- **What the front end sets** when a job passes its checks: the address units (each pointer's index, its stride,
  width, mode, pitch and row), the element and row counters (COUNT, ROWS) and two **job argument latches**, ARGS's
  OP, FLAGS, WIDTHS, SCALAR and FMT and ARGS2's PARAM, ROWS and MODES (ooap issue 46, U6).
  Then "job pending", and JMAP, **which loads the format latch with JOB's FMT** for every operation (above, "The format
  latch"; ooap issue 39). VCONV, which ignores FMT, loads its two formats from PARAM by LDFMT in its own routine,
  **before every element's read** the low nibble and before every store the high nibble (where `fstv` takes it, RM's
  FMT): `jrest`, after `jargs` and after every command served at `jnext`, puts JOB's FMT back in the format latch and RM
  (ooap issue 42). SCALAR already reaches the slices through RSEL (above).
- **How the microcode reads the latches:** format codes **9, ARGS** (it was JOBARG) and **13, ARGS2**. With the
  format latch at either, DSRC OPBUF takes that argument latch instead of OPBUF, as an integer, the sign 0:
  - **the exponent group's D** (revised by the owner, 2026-12-19; it was 40) is FMT in bits 0-3, CONTROL's ROUND
    in bit 4 and SINGLE in bit 7: the format and the mode as they were at CMD's write, or at the job's start. So
    the microcode can learn the mode at all (no COND or DSRC code reads CONTROL), and a scalar command's FMT;
  - **the mantissa's D**, while a scalar command is served (from its CJV to its DONE): ARGS's byte 2 REGSEL and
    byte 4 CMD, the rest 0, and ARGS2 0 (a scalar command has none of its fields); otherwise the job's: **ARGS's
    bytes 0-4 FLAGS, WIDTHS, SCALAR, FMT and OP** (WIDTHS where 0.3's PARAM was, so every other byte keeps its
    place), and **ARGS2's bytes 0-1 PARAM, 2-3 ROWS and 4 MODES** (**PROPOSED**, ooap issue 46's step 3). RSEL's
    rule picks which (served, the command's, else the job's), so a command written mid-element or served between a
    job's elements never disturbs the job's latches. The exponent's D is the same for both.

  A routine that needs them reads them once: a job's with LDFMT 9, one word that writes D into R12 (the jobs'
  scratch), and LDFMT back from R12's FMT byte (`jargs`); ACC and COMPLEX are then tests of R12 (AND with IMM, Z).
  A routine that needs PARAM, ROWS or MODES reads ARGS2 the same way, into R13 (the call table's `jargs2`, ooap
  issue 46's step 4).
  A scalar routine's into R8 (`args`); the mode and FMT are tests of its exponent (AND with IMM, the exponent
  zero). A routine that needs none of them reads nothing.
- **Why this way:** DSRC's eight codes and COND's sixteen are all used; the front end doesn't write the slices'
  registers, so it can't put the arguments in R12 itself; and choosing a routine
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
  runs, is more logic in both builds (the RTL and the HLE's model) to save those
  words, and the ROM index would still need its restore. Not recommended.

**3. A path for the microcode to read text (ATOF), and to write it to vector memory (the job's FTOA).**

- Format code **10, BYTE:** with the format latch at 10,
  - DSRC OPBUF gives TEXT's byte at the text pointer, and DSRC VMEM byte (pointer mod 8) of vector memory's
    latch, each as an unsigned integer in D's low byte (the exponent 40, the sign 0), and the read steps the
    pointer;
  - a VMEM write writes Y's low byte to byte (pointer mod 8) of the slot alone, and steps the pointer.
- **The text pointer** goes to 0 when each command is served (its CJV; HOST TEXT's, as now), and at a job's start to
  pointer A's first element's byte in its slot (its byte address mod 8). The job's routine steps the address unit
  (RDA+, WRD+) each time the pointer passes a slot's end.
- **As built (AP8, `usim.py`):** with the format latch at 10 a VMEM read latches the whole slot, whatever the
  unit's width, so byte (pointer mod 8) is the slot's own, and a write writes that byte of the element's slot; the
  pointer at a job's start takes pointer A's byte in its slot. Both are for the
  text group (FTOA and ATOF, AP8's group 7) to confirm: the job's FTOA writes through pointer D, and a scalar
  command served between its elements sets the pointer to 0.
- So the scalar ATOF reads TEXT, the job's ATOF reads vector memory, and the job's FTOA writes it, with one routine
  each way: only the format latch and the DSRC code differ. HOST TEXT stays the scalar FTOA's write. The front end
  copying TEXT to and from vector memory, the alternative, would share TEXT between a job and the scalar commands
  served inside it.

## Open after the freeze

- **The text pointer at a job's start** and a byte read through a unit narrower than a slot (above), for the text
  group to confirm with the owner.
- **The microcycle counts** of everything here are the microcode's to measure (spec, section 3).
