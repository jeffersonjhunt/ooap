# The OO-AP: the card's spec

**Status: draft, AP2 (2026-12-06).** This is the OO-AP's spec for both builds: the model in ooe-6502 and the FPGA
card. It was oo-2's `hw/expansion/ooap-emulator-spec.md`, brought here with its history
([the plan, section 2](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#2-what-ooap-owns-and-what-stays-elsewhere)) and rewritten for the OO-2: the OO-1's
bus, its emulator's files and its OODOS 1.0 rules are gone, and the corrections of
[the plan's section 6](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#the-corrections-ap2-makes) are made.

- **The design** (why the card is what it is) is [design.md](design.md). Where this spec and the design disagree,
  this spec is the more precise and the design is brought to match it; where it isn't clear which is right, ask the
  owner.
- **The host interface** is contract (a), [contracts/host.md](../contracts/host.md), with its table
  [host.toml](../contracts/host.toml). It holds every register, bit, command, format code, operation and error
  number. This spec says how the card behaves; it doesn't repeat those tables. Where the two differ, host.md says what
  the interface is.
- **The other contracts:** the firmware image ([contracts/firmware.md](../contracts/firmware.md)), the test vectors
  ([contracts/vectors.md](../contracts/vectors.md)) and GW-BASIC's reference data
  ([contracts/gwbasic.md](../contracts/gwbasic.md)). Their versions are in
  [contracts/VERSIONS](../contracts/VERSIONS).
- **What each repository builds, and when,** is [the plan's section 6](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#6-the-milestones-by-repository).
- **The machine's side** stays in oo-2: module 5, the ID byte `$51`, DP_CLASS 4 and DP_DEVICE `$0051` in its
  `hw/design.md` ("The OO-AP", "The device protocol"), the machine file's `ooap` line, the ROM's card list and its
  diagnostics stage 11. This spec cites oo-2 by file and section, as of oo-2 main `b5e8f56`.
- **The emulator's own notes** (its files, the machine-file options, the debugger, its suites' names and labels) are
  ooe-6502's. Sections 2, 3, 10 and 11 say what any build must do, and leave how to each build.

## 0. Read this first

The OO-AP is a microcoded array processor, in the style of a 1970s attached array processor and a bit-slice FPU,
with a SIMD lane unit beside its float slices and exact integer arithmetic beside its floats (ooap issue 46): module
5 on the OO-2's bus, a card in a slot that takes the device protocol, class 4 (a
coprocessor). Every build of it runs the same microcode and must match the same test vectors, bit for bit and, from
the RTL on, cycle for cycle ([design.md, "Implementation path"](design.md#implementation-path)).

Read, before building any part of it:

- [the plan](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md): the owner's decisions, the contracts, the pins and the milestones;
- [design.md](design.md): the datapath, the microcode, the job operations and the game work;
- [contracts/host.md](../contracts/host.md): the host interface;
- oo-2's `hw/design.md`, "The device protocol": the registers at `+$080-$0BF`, the command and event rings, the
  records, handles, transfers, firmware images, the protocol's errors and DP_FEATURES's bytes 0-1. The OO-AP's own
  registers sit below them and its class's commands beside them.

## 1. Scope

**What the card is, in every build**

1. **The host interface** (contract (a)): the card's own registers at `+$00-$7F`, the device protocol above them,
   the class's commands JOB, PROG_DEF, PROG_FREE and UCLOAD, its errors, features and SELFTEST bits.
2. **The scalar unit:** one operation a command, register to register or with OPBUF, used like an FPU (section 6).
3. **Vector jobs:** JOB commands in the protocol's command ring, run over vector memory named by handles, on floats
   or exact integers by their format (section 7).
4. **The direct mode:** SIMD instructions and prepared programs issued from the card's own registers, on sixteen
   vector registers on the chip, with no ring (section 7, contract (a)'s "The direct mode").
5. **The lane unit:** a 64-bit SIMD unit beside the slices, eight bytes, four halfwords or two words a microcycle,
   for the integer and fixed-point jobs and every direct-mode instruction (section 7).
6. **The microcode engine:** control store, mapping RAM, an Am2910-style sequencer, 13 Am2901-style slices, the
   barrel shifter, the leading-zero counter, the one-cycle multiplier, the constant ROM, the crossbar and the address
   units (section 8).
7. **Its firmware:** bank 0's microcode, the mapping RAM's entries and the constant ROM, as the protocol's firmware
   image (contract (b)); overlays by UCLOAD.

**What each build adds**

- **The model** (ooe-6502): a high-level engine (HLE) that gives the microcode's results exactly with modelled
  timing, so software can start before the microcode exists; then the microcode engine, and a `check` engine that
  runs both and fails on any difference.
- **The FPGA card:** the RTL, one module a unit of the datapath, and the protocol's front end
  ([design.md, "Host interface"](design.md#host-interface)).

**Not here**

- OODOS's device group (`$15`, the plan's APD2), oocc's card path (stage CF) and GW-BASIC's floats on the card: each
  is its own repository's, after its own plan.
- Game overlays (`WOLF.MC`, `DOOM.MC`): each game's own, written in its port with the SDK's tools (ooap issue 29),
  not ooap's. ooap ships a small example overlay for its own tests (`ucode/examples/`).
- Doubles in full (the plan's question 2: not in v1).
- The Apple IIe mode: the card is idle and out of sight there (section 2).

## 2. The card on the bus

**Its block:** `$F85000-$F85FFF`, module 5's 4 KB, chosen when the bus's module select names 5 on an I/O cycle; the
card decodes A0-A11. `+$00-$7F` are its own registers (section 4), `+$080-$0BF` the protocol's, `+$400-$7FF` the
command ring and `+$800-$FFF` the event ring, as every protocol card's.

**Its identity**, as the device protocol reports it:

| Register | Value |
|---|---|
| ID byte (`+$7F`) | `$51`: module 5, revision 1 |
| DP_CLASS | 4, a coprocessor |
| DP_VENDOR | `$4F4F` |
| DP_DEVICE | `$0051` |
| DP_MEMSIZE | 16: 1 MB of vector memory, in 64 KB units (ooap issue 46) |
| DP_FEATURES byte 0 | FWUPDATE, READ, WIDE and SELFTEST; APERTURE clear |
| DP_FEATURES byte 2 | the class's: JOBS, OVERLAYS, and DOUBLE (reserved, clear) |
| DP_FWVER | the host contract's version the firmware implements, major then minor (the plan's question 16) |
| DP_FWBUILD | the firmware's build |

The ID byte names the hardware alone: a firmware change never changes it. A host finds what the card can do by
DP_FWVER (`>=`, never `=`) and by DP_FEATURES's bits ([contracts/host.md](../contracts/host.md#finding-the-card)).

**No memory range.** The OO-1's range at `$E40000-$E7FFFF` is gone: vector memory is reached only through the
protocol, by handle. There is no aperture and no option ROM.

**The interrupt:** the card pulls /IRQ while DP_ISR AND DP_IEN isn't 0, or while its scalar unit interrupts
(STATUS's IRQ with CONTROL's IEN), which shows as DP_ISR's OWN. The north bridge reports it as IRQL bit 5; its
vector is IVBASE + 20. Under the bus's fixed priority, lowest ID first, it comes before every other card.

**DMA:** the card asks on /DREQ while a transfer is open and DP_DATA can move a byte, answers the controller's poll
on its own data line, and is named in a grant by module 5. A channel serves it when software writes the channel's
CARD with module 5 (`$05`, or `$15` with WIDE). No channel's reset value names it; under OODOS it is channel 4. In a
grant DP_DATA moves a byte, or a word with WIDE.

**Wait states:** the registers, DP_DATA and the rings answer within the bus's I/O wait state. A build pulls /WAIT
only where its front end must (a ring's memory shared with the front end's processor), and says so in its own
notes.

**Apple IIe mode:** idle and out of sight, as every protocol card: entering the mode pulses /RESET, and the card's
block can't be reached until the machine leaves it.

**What the model's machine file says** (the `ooap` line, its engine and its clock) is ooe-6502's.

## 3. Timing

- **The card's clock is its own:** 25 MHz on the FPGA card. Everything the card does is
  counted in its microcycles, one microword each.
- **The microcode is the timing reference** (the plan's question 3, (c)). The HLE's counts are section 7's table
  until a routine is measured; then **the HLE takes its counts from the release's measured table; the `check`
  engine compares results and flags** (ooap issue 46, D2). Each microcode release writes that table, `counts.sym`
  beside `calls.sym`, with the direct mode's hand-off and the lane unit's slot as rows; it is reported, and no test
  holds a count to a figure. Normalize and align vary with the operands, so the microcode's counts do too. Between
  the microcode engine and the RTL the traces must match exactly: that checks that two builds are the same machine,
  and pins no number.
- **BUSY:** a CMD write sets STATUS's BUSY at once, in the same bus cycle, so a poll right after a command never
  reads "not busy". BUSY clears when the command's count of microcycles has passed. DONE, and the interrupt with
  IEN, come at that same moment.
- **A job** holds the command ring from when the card takes it until its last element is done; then its REPLY is
  queued. The commands after it wait, as the protocol's order says, but a MEM_ transfer that names other handles
  runs beside it (section 7).
- **The protocol's transfers** take bus time only; how fast the card's front end fills vector memory from DP_DATA is
  a build's, and none may slow a grant beyond /WAIT.
- **The direct mode:** DSTAT's BUSY is set in the same bus cycle as the write that issues (DOP's last byte, DRUN,
  or the DIN write that starts an AUTO program), and clears when the instruction's or the program's count has
  passed, with DONE and, with DCTL's IEN, the interrupt.
- **In ooe-6502** the card is a rational clock domain on the machine's master tick, so 25 MHz stays exact,
  native and in WASM alike ([the plan, section 8](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#8-timing)). The model's own timing notes are ooe-6502's.

## 4. The card's own registers

The registers, their offsets and their bits are [contracts/host.md, "The card's own
registers"](../contracts/host.md#the-cards-own-registers). The scalar unit keeps the OO-1's offsets. Of what the
OO-1's job ring, port and control store had, PRECMD now takes `$10`, OVINFO `$20-$2F` and the direct mode `$30-$3F`
and `$60-$78` (ooap issue 46); the rest (`$00`, `$11-$19`, `$1E-$1F`, `$62-$63`, `$79-$7E`) reads `$FF` and ignores
writes.

**Behaviour**

- **CONTROL after a reset is `$02`:** RUN set, and the rest 0, so the rounding is MBF, SINGLE is off and the scalar
  unit's interrupt is off (the plan's question 1). That holds after power-on, /RESET, DP_CTRL's RESET and
  FWRESTART. Every client sets its own mode when it starts. **PROPOSED:** a CONTROL write that sets RESET (bit 0)
  takes its other bits from the value written, as any CONTROL write does, and bit 0 reads 0; so a host that strobes
  RESET writes its mode in the same store.
- **CONTROL's RESET** clears STATUS, ERRCODE, any scalar command under way, the pipeline and the sequencer; it
  keeps vector memory, its handles, the control store and the mapping RAM. **PROPOSED:** it is the scalar unit's
  reset, not the jobs': written while a job runs, it clears the scalar unit's state between two of the job's
  elements, as a scalar command is served (section 6), and leaves the sequencer to the job, which goes on. A running
  job can't be stopped by a command, since the protocol's STOP waits behind it in the ring: a host that wants it gone
  resets the card (DP_CTRL's RESET).
- **/RESET and DP_CTRL's RESET** reset the scalar unit as CONTROL's RESET does, and the front end as the protocol
  says (the open transfer abandoned, the rings empty, handles and vector memory kept). A job running stops where it
  is, with no REPLY: the ring that held it is emptied. A loaded overlay in bank 1 is kept, with its OVINFO; one being
  loaded (a UCLOAD's transfer open) is abandoned with the transfer, and bank 1 is left empty.
- **FWRESTART and power-on** empty vector memory and free every handle, and load the control store again from the
  image marked to boot; bank 1 is empty, and OVINFO none, until the next UCLOAD.
- **PRECMD** is 0 after every reset, CONTROL's RESET among them.
- **The direct mode's state** (a run under way, the vector registers, the prepared programs, its pointers and
  DSTAT) follows contract (a)'s reset table ("The direct mode"): CONTROL's RESET doesn't touch it; STOP and DP_CTRL's
  RESET stop a run and reset the pointers but keep the registers and the programs; FREEALL, FWRESTART and power-on
  clear the registers and free the programs; PROG_FREE of all with CLEAR, which OODOS's `AP_CLOSE` sends, frees the
  programs, clears the registers and resets the pointers, VL, DCTL and DSTAT.
- **The interrupt:** STATUS's IRQ is set by a scalar command's DONE or ERR. The scalar unit interrupts while IRQ and
  CONTROL's IEN are both set, shown as DP_ISR's OWN. CONTROL's IACK clears IRQ. A job's end is its REPLY, an event,
  never STATUS's IRQ.
- **Reading has no side effects** on the card's own registers: a debugger or a bus spy may read them at any time.
- **UBRK:** with its bit 15 set, the card halts when the microaddress about to run matches its 13 bits; STATUS's
  HALTED is set, and CONTROL's STEP or RUN go on.
- **STATUS's UCODE** is set once the control store holds bank 0 from a good image. Without it (a card whose
  images are both bad), every scalar command ends at once with ERRCODE's "no microcode", and JOB replies
  `E_NOUCODE`.
- **VER:** its high nibble is the hardware's revision (the ID byte's low nibble); its low nibble is the resident
  microcode's revision, the low nibble of the running image's `.MC` revision byte (section 9).

## 5. Number formats

The format codes, their layouts and the rounding rules are contract (a)'s ([contracts/host.md,
"Formats"](../contracts/host.md#formats) and ["Rounding"](../contracts/host.md#rounding)). In short:

- **0 MBF40,** the 6502 Microsoft BASICs' 5-byte float; **6 MBF32** and **7 MBF64,** GW-BASIC's single and double;
  **1** IEEE binary32; **2-4** int8, int16 and int32; **5** 16.16 fixed point. 8 and up are reserved and refused as
  a bad opcode.
- **Inside,** every value is a sign, a 12-bit two's-complement exponent, and a 40-bit mantissa: 32 significant bits
  and 8 of guard, round and sticky.
- **MBF rounding** is GW-BASIC's own, bit for bit, as oodos 1.x's translation of GW-BASIC rounds
  (`oodos/gwbasic/res/math1.s` and its neighbours, in the oodos repository). ooap's reference model writes the rule
  down from those routines, and contract (d)'s data hold the card to them.
- **SINGLE** (CONTROL bit 7) rounds every result once, to 24 bits, as GW-BASIC rounds a single.
- **Nearest-even** rounds half to even on guard, round and sticky.
- **Not IEEE arithmetic:** IEEE binary32 is a load and store format only.
- **MBF64** loads round to the 32-bit mantissa and set INEXACT when bits are lost; stores pad with zeros. Doubles in
  full are not in v1.

**Fixed point is exact,** the games' rule: the card's FXMUL, FXDIV and FXRECIP give what these C definitions give,
which is the original DOS games' integer behaviour (Chocolate Doom's `m_fixed.c` behaves this way; linuxdoom's
`FixedDiv2` goes through `double` and can differ in rare cases, so it isn't the reference):

```c
fixed_t FixedMul(fixed_t a, fixed_t b) { return (fixed_t)(((int64_t)a * b) >> 16); }   /* arithmetic shift */
fixed_t FixedDiv(fixed_t a, fixed_t b)                 /* abs() is C's 32-bit abs: abs(INT32_MIN) < 0 */
{
    if (b == 0) return a < 0 ? INT32_MIN : INT32_MAX;                                 /* and DZ */
    if (a == INT32_MIN && b >= -65536 && b < 65536) return b > 0 ? INT32_MIN : INT32_MAX; /* and OPERR */
    if ((abs(a) >> 14) >= abs(b)) return (a ^ b) < 0 ? INT32_MIN : INT32_MAX;
    return (fixed_t)(((int64_t)a << 16) / b);                                         /* truncates toward zero */
}
uint32_t FixedRecip(uint32_t x) { return x ? 0xFFFFFFFFu / x : 0xFFFFFFFFu; }          /* DOOM's dc_iscale */
```

FixedDiv's first two tests are where id's own code has no answer, or crashes: any a over 0, and a = INT32_MIN
over a b of −65,536 to 65,535, whose quotient doesn't fit. The card saturates toward the true quotient's sign (a's,
over 0, which is the answer id's test gives every other a) and flags it (ooap issue 46, D1). Every other input is id's answer exactly. Every build is checked against these on random and edge
operands: 0, ±1, INT32_MIN, INT32_MAX and the clamp's boundary on both sides.

**The integer formats are exact in jobs and the direct mode** (ooap issue 46, D3): on INT8, INT16, INT32 and FIXED a
job's arithmetic is two's complement in the format, wrapping or, with SAT, saturating, by contract (a)'s "Integer
arithmetic". The scalar commands stay float: FLD and FST load and store the integer formats as above.

## 6. Scalar commands

The commands and their numbers are [contracts/host.md, "Scalar commands"](../contracts/host.md#scalar-commands). How
they run:

- **A command** is OPBUF, FMT and REGSEL written, then CMD. CMD's low 6 bits are the operation; bit 6 (`$40`) takes
  the source from R[s] instead of OPBUF. "d" and "s" are REGSEL's nibbles, R0-R7.
- **Results are rounded** by CONTROL's ROUND and SINGLE as they are when CMD is written.
- **Errors** set ERRCODE's bits and STATUS's ERR; ERRCODE is cleared by the next CMD or by a reset. A result that
  overflows is saturated and still written; one that underflows is flushed and still written.
- **FTOA and ATOF** use TEXT (`+$40-$5F`): FTOA writes R[s]'s digits there, NUL-terminated, as GW-BASIC's STR$
  formats a number (oodos 1.x's `oodos/gwbasic/p1/fout.s`); ATOF reads a number from it, as GW-BASIC's VAL does
  (`p1/fin.s`). A job's FTOA and ATOF (`$70`, `$71`) still work in vector memory.
- **The fixed-point commands** (`$20-$22`) ignore REGSEL and FMT and work in OPBUF: they are what game logic calls
  most, so they take the fewest bus accesses. FXDIV sets OPERR and DZ where section 5 says.
- **PRECMD** (`$10`): with a command in it, the write to OPBUF's last byte starts that command as a CMD write would,
  so a FixedMul is four word stores, a poll and two word loads, with no CMD store.
- **A scalar command never waits for a job,** and a job never waits for a scalar command (the plan's question 6,
  (a)): the job's element loop tests "host command pending" between elements, runs the command, and goes on. They
  share only R0-R7; a job that uses a scalar register and a scalar command that uses the same are the host's to
  order.
- **The set is contract (a)'s.** Before `ooap-1.0` it changes freely, each change in host.md's change log; from 1.0
  it only grows ([the plan, section 3](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#3-the-contracts)).

**Transcendentals** (the plan's question 10): CORDIC on the constant ROM's tables, with range reduction, in integer
arithmetic only, so every build gives the same bits. Against the true value: within 1 ulp at 32 bits for
|x| ≤ 2^20, within 1 ulp at 24 bits under SINGLE; beyond 2^20 the result is defined and its error recorded. FTAN
near a pole is within 2 ulps, with OVF where the result can't be held. FEXP saturates with OVF and flushes with UNF;
FLN of 0 or less gives OPERR; FATAN2(0, 0) gives 0 with OPERR. Each routine's error distribution is recorded in the
vectors' README at each microcode release, never asserted beyond these bounds. GW-BASIC's printed digits for SIN,
EXP and the rest therefore differ from its software's; `+ - * /`, the conversions, STR$ and VAL stay bit for bit.

## 7. Jobs and overlays

Vector memory is 1 MB, 131,072 slots of 8 bytes (ooap issue 46; it was 256 KB), and all of it is the host's, named by handles (MEM_ALLOC); the
card's allocation unit is one slot. Data goes in and out by the protocol's MEM_WRITE and MEM_READ, through DP_DATA,
by DMA or the CPU. JOB's, PROG_DEF's, PROG_FREE's and UCLOAD's arguments and replies are [contracts/host.md, "The
class's commands"](../contracts/host.md#the-classs-commands); the operations are its ["Job
operations"](../contracts/host.md#job-operations).

**Elements, offsets, strides and rows** (the plan's question 11, widened by ooap issue 46):

- **An element** is its operand's width, from JOB's WIDTHS: a slot (8 bytes), or 4, 2 or 1 bytes, element *i* at
  byte *i* × width of the handle. It holds a value in JOB's FMT, at its start. Two 4-byte elements share a slot as
  0.3's PACKED halves did, so a GW-BASIC single array sits densely; a byte array is pixels, 8-bit sound or a tile
  map.
- **An offset** names the first element, 24 bits, in elements. **A stride** counts elements, 16 bits signed; 0
  repeats one element. **A row pitch** is 24 bits signed, in elements.
- **Each address unit** keeps a byte index of 20 bits (1 MB), its handle's bounds, its row's start and its pitch;
  a row counter sits beside the element counter. At a row's end (COUNT elements) every unit moves to its row's start
  plus its pitch, in the same microcycle, and "element count zero" (COND 9) comes at the last row's end. So a 2-D
  job's microcode is a 1-D loop.
- **A circular unit** wraps its index at its handle's end; **a bit-reversed unit** reverses the low bits (JOB's
  PARAM's high byte of them) of the element's index in its row, 0 to COUNT − 1, not of the byte index, and steps
  its stride from the row's start by the reversed index (contract (a), ooap issue 49). Each is a mode of the address
  unit, set from JOB's MODES.

**Running a job**

1. **The checks,** before anything is written: the operation and its fields are good (`E_BADJOB`, contract (a)), its routine is in the control
   store (`E_NOUCODE`: an overlay's operation with no overlay loaded), each handle it uses exists (`E_HANDLE`), and
   each operand's run, every row of COUNT elements from its first by its stride, lies inside its handle (`E_RANGE`;
   a circular operand never runs past it). A failed check
   replies at once, with the elements done 0, and nothing is written.
2. **The mode:** CONTROL's ROUND and SINGLE as they are when the job starts are the job's to its end (the plan's
   question 9). A CONTROL write while it runs changes the scalar unit and the jobs after it.
3. **The loop:** element by element, in index order, row by row, each result written as it is made. On the
   integer formats and FIXED, the operations contract (a) marks L run in the lane unit, a slot at a time, which gives
   the same results as element by element; the rest run in the slices' microcode. Reductions (VSUM, VDOT,
   VMAX and VMIN) and FFT passes are exact in that order; the order is part of the result. Each operation's steps,
   and what ACC and COMPLEX do, are [docs/ref.md, "Jobs"](ref.md#jobs-ap7-2026-12-18-host-04s-job-ooap-issue-46), which `ref.jobs` runs.
4. **An exception** (OVF, UNF, DZ or OPERR) doesn't end the job (the plan's question 8, (b)): the element gets the
   saturated or flushed result the scalar unit would give, or the integer rules' wrapped or saturated one, and the job
   runs on. The card keeps the first exception
   and its element.
5. **The REPLY** comes when the job ends: status 0, or the first exception's class error (`$40-$43`); its results
   name the elements done and the first exception's element (host.md). With QUIET, only a non-zero status replies.

**Order:** jobs run one after another in the ring's order; a job sees every effect of the commands before it, MEM_
transfers included. FENCE needs nothing more. A MEM_ transfer behind a job that names none of the job's handles may
run beside it (ooap issue 46): what a host sees is the same, sooner.

**Sharing vector memory** (ooap issue 46): a memory controller gives about three SRAM accesses a microcycle on the
FPGA card (10 ns parts, an estimate to confirm at the board). The first is the datapath's; the others are the front
end's: DIN's and DSEEK's writes, the direct mode's loads and stores, DP_DATA's transfers, and the lane unit's
streaming when it runs a ring job. When no job runs, the front end has them all. A build may share it another way,
as long as what a host sees is the same.

**The lane unit** (ooap issue 46, D5): a second arithmetic unit beside the slices, 64 bits wide, as vector memory is.
It works on eight 8-bit, four 16-bit or two 32-bit lanes a microcycle: add and subtract (wrap or saturate, signed or
unsigned), min, max, average and absolute value, compare to a mask and select by one, and, or, xor and shifts,
multiply (four 16 × 16 or two 32 × 32 a cycle, with FixedMul's part on 32-bit lanes), a shuffle and a 16-entry
lookup within a register, a fused pass of multiply, add, then shift and saturate, reductions across the lanes, and
VRAND's xorshift. It runs a ring job's L operations on the integer formats with no microcode, streaming slots between
the address units, and every direct-mode instruction. A lane operation's result is, bit for bit, what the same
operation gives element by element (contract (a)'s "Integer arithmetic").

**The direct mode** (ooap issue 46; contract (a)'s "The direct mode"):

- **Sixteen vector registers** on the chip, 64 bytes each, beside vector memory, not in it. A SIMD instruction (DOP)
  runs on them in the lane unit, about a slot a microcycle; a prepared program (PROG_DEF, run by DRUN) runs its
  steps in order, each a DOP instruction or a JOB on vector memory and the registers (handle `$FFFF`).
- **Lane instructions don't wait for a ring job:** the registers and the lane unit aren't the slices'. When a ring
  job is using the lane unit, a direct instruction takes it at the next slot, and neither changes the other's
  results.
- **A JOB step waits for a running ring job to end** (D4): a job holds the address units and R12-R15 for its whole
  length. When a ring job and a direct job both wait, the direct job goes first. Scalar commands are still served
  between a job's elements.
- **During a UCLOAD** lane instructions run as usual; a step that names an overlay's operation waits for the load's
  end, as a JOB does, and fails with `E_NOUCODE` if bank 1 is left empty.
- **Bounded like the address units:** after a DSEEK, a DIN write past the handle's end is dropped and a VLD or
  VST whose VL lanes don't fit the handle from its offset moves nothing (each `E_RANGE`); a VGATHER index outside its
  table reads 0 with OPERR.
- **The hand-off** of a JOB step loads the address units from its record, checked at its PROG_DEF, then starts its
  routine as the ring's job would.

**Overlays (UCLOAD):** bank 1 only (the plan's question 5): any other bank is refused with `E_PARAM`, bank 0 being
the firmware's. UCLOAD opens a transfer of the image's length, like MEM_WRITE; the image is a bare `.MC` file with
bank 1 (section 9, contract (b)). Bank 1 is emptied when the transfer opens, the words go in as they arrive, and the
mapping entries (`$180-$1BF`, job operations `$80-$BF`) are written only after the file's CRC and every check have
passed (ooap issue 29). XFERDONE carries 0, `E_DATA` (a bad file) or `E_UCNEED` (a good file that needs a newer
firmware), with the reason at +4; a refused, aborted or reset load leaves bank 1 empty, never part written.
`OOAP_U_EMPTY` empties it without a transfer, and OVINFO names what is loaded. One overlay at a time: a new one
replaces the old. A JOB waits while a class transfer is open, so a job behind a UCLOAD runs on the new overlay. An
overlay's operation is a JOB like the rest, with the same checks (each operand's whole run inside its handle) and the
fields' meanings contract (a) gives; it calls bank 0 through the call table only (contract (b)), and may place an
address unit by LDPTR, held to its handle (docs/microword.md).

**SELFTEST** (the protocol's `$05`): the class's bits are host.md's. **PROPOSED:** each test keeps what it tests:
vector memory's contents and handles survive its test, and the control store and mapping RAM are checked by their
CRC, not rewritten.

**Estimated microcycle counts** (the HLE's, until the microcode measures them and the release's `counts.sym` gives
them; on the one-cycle multiplier and the barrel shifter, ooap issue 46's estimates):

| Work | Microcycles |
| --- | --- |
| FADD, FSUB, FCMP | 8 |
| FMUL | 8 |
| FDIV | 45 |
| FSQRT | 80 |
| FLD, FST, FMOV, FNEG, FABS, FINT, FTRUNC | 12 |
| FXMUL | 8 |
| FXDIV | 45 |
| FXRECIP | 40 |
| FSIN, FCOS, FTAN, FATAN, FATAN2 | 500 |
| FEXP, FLN | 600 |
| FTOA, ATOF | 1,200 |
| A job's start (its checks, its pointers) | 20 |
| Each element: a vector memory read or write | 2 |
| The lane unit: a slot | 1 |
| The direct mode: DOP's or DRUN's issue | 3 |
| The direct mode: a JOB step's hand-off | 10, then the job's start |
| Each element: the operation | its scalar row's |

## 8. The microcode engine

**Control store:** 8K × 72, two 4K banks: bank 0 the resident microcode, bank 1 an overlay. **Mapping RAM:**
512 × 13: entry *n* is scalar CMD *n*'s routine, entry `$100 + n` job operation *n*'s.

**The microword, bit 71 down to 0:**

| Bits | Field | Width |
| --- | --- | --- |
| 71–68 | SEQ | 4 |
| 67–64 | COND | 4 |
| 63–52 | NEXT / IMM | 12 |
| 51–43 | MI (mantissa slices, Am2901 I8–I0) | 9 |
| 42–34 | EI (exponent slices, Am2901 I8–I0) | 9 |
| 33–30 | A | 4 |
| 29–26 | B | 4 |
| 25–23 | DSRC | 3 |
| 22–20 | ALIGN | 3 |
| 19–17 | CARRY | 3 |
| 16–13 | MSEL | 4 |
| 12–9 | VMEM | 4 |
| 8–5 | HOST | 4 |
| 4 | BANK | 1 |
| 3 | BRK | 1 |
| 2–1 | RSEL: A and B from REGSEL (**PROPOSED**, AP6; [microword.md](microword.md#the-register-file-and-its-addresses)) | 2 |
| 0 | reserved, 0 | 1 |

**SEQ: the Am2910's sixteen instructions**, the condition from COND (pass = true): `0` JZ, `1` CJS, `2` JMAP,
`3` CJP, `4` PUSH, `5` JSRP, `6` CJV, `7` JRP, `8` RFCT, `9` RPCT, `A` CRTN, `B` CJPP, `C` LDCT, `D` LOOP, `E` CONT,
`F` TWB. Every build has the 2910's behaviour exactly: the microprogram counter, the 5-deep stack with its full and
empty behaviour, the register/counter, and which source (µPC, register, stack, D) each instruction takes on pass and
on fail. JMAP takes D from the mapping RAM; CJV's vector input is the host command latch. NEXT/IMM is the 2910's D
input. BANK is the 13th bit of the next address, and the stack keeps a bank bit for each entry (a 1-bit bank stack
beside the 2910), so a call from bank 1 into bank 0 returns to bank 1. One bit is enough: bank 1 is the only overlay
bank (the plan's question 5).

**COND (pass when the source is true):** `0` always · `1` Z (mantissa F = 0) · `2` N (F39) · `3` C (mantissa
carry) · `4` V · `5` normalized (F39 = 1 after normalize) · `6` exponent negative · `7` exponent zero · `8` sticky ·
`9` element count zero · `A` host command pending · `B` job pending · `C` Q0 (multiply and divide steps) · `D`
AODD, pointer A's element index odd (it was PACKED's half; [microword.md](microword.md#vmem-vector-memory-and-the-address-units)) · `E` host halt
request · `F` never.

**Slices:** each group has the Am2901's behaviour exactly: a 16-word two-port register file (the A and B addresses
shared across the groups), the Q register, the source select I2–I0 (AQ, AB, ZQ, ZB, ZA, DA, DQ, DZ), the function
I5–I3 (R+S, S−R, R−S, R OR S, R AND S, NOT R AND S, R XOR S, R XNOR S), the destination I8–I6 (QREG, NOP, RAMA,
RAMF, RAMQD, RAMD, RAMQU, RAMU) with the RAM and Q shifters. The mantissa group is 40 bits (10 slices), the exponent
group 12 (3 slices). The carry-in and the shift fills come from CARRY. Flags latch at the end of the microcycle, and
COND reads the last cycle's (the pipeline register's one-cycle delay). The models and their tests are written from
this description and hand-worked cases, never from a datasheet's tables.

**The register file's split** (the plan's question 6): R0-R7 are the host's; R8-R11 the scalar unit's scratch;
R12-R15 the jobs' scratch. A routine run by a scalar command never writes R12-R15, and a job's keeps nothing in
R8-R11 across an element's end (relaxed by the owner, 2026-12-19: it may use them within an element), so a scalar
command can run between a job's elements and the primitives are written once, shared. `uasm.py` checks the scalar
side.

**The mode and the arguments:** no COND or DSRC code reads CONTROL, so the microcode learns the mode (ROUND and
SINGLE, as at CMD's write or a job's start), a scalar command's FMT, and a job's arguments through the crossbar's
format 9, the argument latch ([microword.md](microword.md#a-jobs-arguments-the-format-latch-between-elements-and-text-ap7);
the owner, 2026-12-19). **From ooap issue 46 (U6)** JOB's 44 bytes take two: format 9, ARGS, redefined in place, gives
OP, FLAGS, SCALAR, FMT and WIDTHS, and format 13, ARGS2, gives PARAM (16 bits), ROWS and MODES.

**The other units** (as changed in place by ooap issue 46, U1-U6 and H2-H5, decided by the owner 2026-12-30): DSRC
selects D: `0` zero · `1` the vector memory latch · `2` OPBUF · `3` the constant ROM at IMM · `4` the multiplier's
product (a part of it chosen by MSEL) · `5` the aligner's output · `6` IMM · `7` the LZC count (to the exponent
group). **ALIGN** is a barrel shifter: any shift of 0–40 bits in one cycle, left or right, the amount from IMM, the
exponent difference or the LZC, the bits shifted out ORed into sticky. **The multiplier** gives the whole 32 × 32
product of its two latches (MA and MB) in one cycle, and **MSEL, with DSRC 4,** names the part on D: the top 40 bits
unsigned (a mantissa, the rest into sticky), bits 47-16 signed (FixedMul), the low 32 signed or unsigned, or the top
32 signed. The part is in each word, so there is no placement latch for a served command to disturb. **The sign
unit's codes** (MSEL with another DSRC) gain DSTEP, a divide step (the slices add or subtract by the last word's
sign, the carry-in to match, and the quotient bit into Q through a new fill), and TSTLT (with FLAGS, N latches
N XOR V, a signed "less than"). **The crossbar's formats** gain RAWS and RAWU (codes 11 and 12: an element's two's
complement bits, sign- or zero-extended to 32, at mantissa bits 39-8, and its low bytes written back, unrounded),
and ARGS2 (13). **VMEM:** read or write the element at pointer A, B or D by its unit's width (1, 2, 4 or 8 bytes:
the index is a byte index), step by the stride, move to the next row's start at a row's end, wrap or reverse as
the unit's mode says, and (LDPTR, ooap issue 29) set a pointer to its start plus a computed index, each pointer held
to its handle; LDPTR's check grows with the 20-bit indices (Y 21 bits signed, the start less the handle's first
element 20 bits unsigned, their sum 22 bits signed against 0 and the size). HOST: update the flags, write OPBUF or
TEXT, set DONE, raise IRQ, clear sticky, end a job's element. The last spare bit, bit 0, stays reserved.

**The encodings** of DSRC, ALIGN, CARRY, MSEL, VMEM and HOST are `tools/microword.py`'s (which, with
microword.md, `uasm.py` and `usim.py`, take ooap issue 46's codes at its step 3), the one source that the
microassembler, ooe-6502's engine (by the `microword.h` it writes) and the RTL's package all read. What each code
does, and the datapath's behaviour around them (the crossbar, the sign unit, the shifters, the flags' latch), is
[microword.md](microword.md), written at AP6; its PROPOSED items are the owner's.

**The microword freezes when AP8's kernel runs** (the plan's question 4). After that, a change goes to the owner,
with why, and into [design.md's change log](design.md#change-log): the model and the FPGA card depend on it.

## 9. The toolchain and the `.MC` file

The tools are Python, in this repository's `tools/`, with the standard library and mpmath only (the plan, section
5): `microword.py`, `uasm.py`, `crom.py`, `vecgen.py`, `gen_host.py`, `make_fw.py`, `make_vendor.py`,
`check_pin.py`, `mcfile.py` (the `.MC` file and the image, written and loaded), and `usim.py`, the slow Python
microcode simulator (the plan's question 15). The microcode's source is `ucode/`. The reference model is `ref/`. What each does, and when it lands, is the plan's sections 5 and 6.

- **`uasm.py`** has symbolic fields, labels and macros (align, normalize, round); BANK handling; a check that a COND
  test of a flag never reads a flag written in the same microword (the pipeline delay); the scratch-register split
  check; and a listing that maps each microaddress back to its source line. It writes a `.MC` file: bank 0 for the
  firmware image, or bank 1 for an overlay.
- **`crom.py`** makes the constant ROM: the CORDIC atan and atanh tables and gains, π, ln 2, the divide and
  square-root seeds, and the powers of ten.

**The `.MC` file** is contract (b)'s, [contracts/firmware.md](../contracts/firmware.md#the-mc-file): a header, the
control store words, the mapping RAM's entries, the constant ROM (bank 0 only) and a CRC-32. Bank 0's goes inside
the protocol's `OOFW` firmware image; bank 1's goes by UCLOAD as it is.

**Loading:** a card fills its control store, mapping RAM and constant ROM from the firmware image marked to boot,
at power-on and FWRESTART, and takes an overlay by UCLOAD. There is no other way in: the OO-1's UCODE, UADDR,
MAPIDX and MAPDATA registers are gone. A model may take an image from a file too, but the state it gives must be
what the same image gives through the protocol.

## 10. Debug and the trace

Every build gives the host the same debug view through the card's own registers: UPC, UBRK, CONTROL's STEP and RUN,
STATUS's HALTED, and a debug routine in bank 0 that copies R0-R15, Q and the flags into a handle the host names.

**The microword trace** is one line a microcycle: the microaddress, the microword, the D bus, each slice group's F,
and the flags. The model, the RTL's testbenches and a hardware build's on-chip logic analyzer all write it, so any
two traces diff. Its format is [trace.md](trace.md), written at AP6.

How a build shows its state (ooe-6502's debugger commands, the FPGA's analyzer over JTAG or a UART) is the build's
own.

## 11. Tests

Every build is held to the same things; each repository names its suites ([the plan, section
6](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#6-the-milestones-by-repository)):

| What | Checked against |
| --- | --- |
| The identity: the ID byte, DP_CLASS, DP_DEVICE, DP_MEMSIZE, DP_FEATURES, DP_FWVER the vendored host contract's version | contract (a) |
| The registers: reserved offsets read `$FF`, CONTROL `$02` after each reset, BUSY in the CMD's own cycle, ERRCODE, the interrupt through DP_ISR's OWN and its acknowledge, a reset keeping vector memory | contract (a), section 4 |
| Every scalar command, both rounding modes, with and without SINGLE, every error bit | contract (c)'s vectors |
| MBF32 and MBF64 loads and stores, FADD, FSUB, FMUL and FDIV under SINGLE, FIX and INT, STR$ and VAL | contract (d)'s data, bit for bit and byte for byte |
| FXMUL, FXDIV and FXRECIP | section 5's C definitions, FixedDiv's answers where id's has none among them; millions of random cases are cheap |
| JOB: the checks and their errors, element widths, strides, rows and pitches, the circular and bit-reversed modes, ACC, COMPLEX, SAT and UNSIGNED, the integer formats' exact arithmetic, the mode taken at the start, exceptions and the REPLY, each operation against a loop over the reference in element order | contract (c)'s job vectors; section 7 |
| The lane unit: each lane operation on a packed slot against the same operation element by element | the reference's lanes (ooap issue 46's step 5) |
| The direct mode: DOP, DRUN and AUTO, DIN, DWIN read with no side effect, DSEEK, the errors table and the reset table, PROG_DEF's checks, MEM_FREE's `E_BUSY`, a direct job waiting for a ring job, a lane instruction beside one | contract (a), section 7 |
| PRECMD: the command starting on OPBUF's last byte, and on a 16-bit store's second byte | contract (a) |
| MEM_WRITE and MEM_READ on the real DMA controller, byte and WIDE, on a channel whose CARD names module 5 | the protocol |
| UCLOAD: bank 1 taken, banks 0, 2 and 3 refused, a bad image refused whole | contract (b), section 7 |
| The slices and the sequencer: every source, function and destination; all sixteen sequencer instructions, pass and fail, the stack full and empty, the counter, BANK | hand-worked cases written from section 8 |
| The microcode against the HLE (the `check` engine), then the RTL against the microcode engine | results and flags bit for bit; then the RTL's trace against the engine's, exactly (the counts are reported, not held to a figure: ooap issue 46, D2) |
| Timing: BUSY's length in card microcycles; two runs give identical traces | section 3 |

A suite that needs the large vector sets and lacks them skips (exit 77).

## 12. Milestones

The OO-1's milestones are gone. The OO-AP's are [the plan's section 6](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#6-the-milestones-by-repository): AP
in this repository, APE in ooe-6502, APO in oo-2, APD in oodos, and oocc's stage CF.

## 13. Decisions

**Decided (the owner, 2026-12-06, the plan's questions 1-17 as recommended):** CONTROL `$02` after a reset, so MBF
rounding by default; no doubles in v1; the microcode the timing reference; the microword frozen when AP8's kernel
runs; UCLOAD bank 1 only; a scalar command served between a job's elements, with R8-R11 and R12-R15 split; the
model's default engine chosen on a measurement; exceptions reported in a job's REPLY, the job run to its end; a
job's rounding CONTROL's at its start; CORDIC within 1 ulp; offsets' bit 15 the packed half and strides counted in
elements; the front end on the FPGA's logic or a soft core; the LFE5U-25F on the iCESugar-Pro to prototype and the
LFE5U-45F in caBGA-256 with external vector SRAM for the card; MIT for everything here; `usim.py`; DP_FWVER's
major.minor the host contract's version; these documents moved with their history. The OO-1's decisions (module 5,
the ID byte `$51`, DMA by module ID, channel 4 under OODOS) stand on the OO-2 as oo-2's `hw/design.md` has them.

**Decided (the owner, 2026-12-30, ooap issue 46, as recommended):** FixedDiv saturates toward the true quotient's
sign with OPERR where id's code has none, and DZ for every divide by 0 (D1); no count held to a bound, the release's
measured table reported (D2); integer arithmetic typed by the job's format (D3); a direct program's job waits for a
running ring job (D4); the 64-bit lane unit (D5); the one-cycle 32 × 32 multiplier and the barrel shifter (D6); the
changes landed as one, in place, with no guards for older cards or kits (D7); 1 MB of vector memory; the 45F card's
board brought forward rather than the design trimmed for the 25F prototype; the direct registers in the card's own
block. Earlier, 2026-12-29: the OO-AP is FPGA only, and nothing guards an older card.

**Still the owner's, not to be made alone:**

- any change to the microword after AP8's kernel runs;
- any change that would break a consumer of a contract, from `ooap-1.0`;
- releases, firmware images to S3 and large vector sets to S3;
- starting the game overlays (AP10);
- the PROPOSED items in this spec and the contracts, until the owner answers them.

## Change log

- **2026-12-06, AP2:** moved from oo-2 (`hw/expansion/ooap-emulator-spec.md`, with its history) and rewritten for
  the OO-2. The tables of the host interface moved to contract (a); the emulator's notes (its files, machine-file
  options, debugger commands, suites' names) left for ooe-6502; the OO-1's bus, memory range, job ring, VDATA, UCODE
  port, HOSTIN and HOSTOUT, Apple II clock and milestones dropped. Corrections: JOB's packed half and strides, its
  REPLY's +2-3, its mode taken at its start; UCLOAD bank 1 only; CONTROL `$02` after a reset; SELFTEST's class bits
  (PROPOSED); SEQ the Am2910's sixteen instructions.
- **2026-12-18, AP6:** the codes of DSRC, ALIGN, CARRY, MSEL, VMEM and HOST, and the datapath's behaviour the spec
  left open, in [microword.md](microword.md); the trace's format in [trace.md](trace.md). PROPOSED: bits 2-1 RSEL
  (they were reserved), and the rest that microword.md marks.
- **2026-12-18, AP7:** section 7's offsets: the half bit without PACKED is `E_BADJOB`, as contract (a) said (this
  said `E_PARAM`); JOB's FMT; the operations' steps in docs/ref.md's "Jobs".
- **2026-12-19, AP8's kernel (ooap issue 16), decided by the owner:** section 8's split relaxed (a job's routine
  keeps nothing in R8-R11 across an element's end); the mode reaches the microcode through format 9's exponent.
- **2026-12-29, ooap issue 29, decided by the owner:** section 4's DP_CTRL RESET during a load; section 7's overlays
  (bank 1 emptied at the open, the entries written last, `E_UCNEED`, EMPTY, OVINFO, a JOB waiting for an open
  transfer, the call table, LDPTR); game overlays the games' own.
- **2026-12-30, ooap issue 46, decided by the owner (2026-12-29):** the OO-AP is FPGA only. Two builds, the model
  and the FPGA card; the discrete card, its clock and its debug headers dropped.
- **2026-12-30, ooap issue 46, decided by the owner (2026-12-30), the array-processor design, changed in place:**
  section 1's direct mode and lane unit; DP_MEMSIZE 16 (1 MB); section 3's counts from the release's measured table,
  not held to a bound (D2), and the direct mode's BUSY; section 4's registers that read `$FF`, PRECMD and the direct
  mode's resets; section 5's FixedDiv where id's has none (D1) and the integer formats exact in jobs (D3); section
  6's PRECMD and FXDIV's flags; section 7's element widths, 24-bit offsets, 16-bit strides, rows and the address
  units' modes, the memory controller, the lane unit (D5) and the direct mode (D4), and the counts on the new
  datapath; section 8's barrel shifter, one-cycle multiplier and MSEL's product parts, DSTEP, TSTLT, RAWS, RAWU,
  ARGS and ARGS2 (D6, U1-U6), and the address units' widths, rows and modes (H2-H5); section 11's rows; section 13's
  decisions.
