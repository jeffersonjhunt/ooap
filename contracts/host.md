# Contract (a): the host interface

**Version 0.3, draft (ooap issue 29, 2026-12-29; 0.2 at AP7, 2026-12-18; 0.1 at AP2, 2026-12-06).** Before 1.0 this contract changes freely, each change in the change log
below; from `ooap-1.0` it only grows ([the plan, section 3](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#3-the-contracts)).

This is what a host may rely on when it drives the OO-AP: the card's own registers at `+$00-$7F` and their bits;
the scalar commands; the formats and the rounding; the class's commands JOB and UCLOAD, their arguments and
replies; the job operations; the class's errors, feature bits and SELFTEST bits. The names and numbers are
[host.toml](host.toml)'s, and `tools/gen_host.py` makes `ooap.inc` (ca65) and `ooap.h` (C) from it. How the card
behaves behind this interface is [the spec](../docs/spec.md).

The device protocol itself (its registers at `+$080-$0BF`, the rings, the records, handles, transfers, the firmware
update, its errors `$01-$3F` and DP_FEATURES's bytes 0-1) is the OO-2's, in oo-2's `hw/design.md`, "The device
protocol", and isn't repeated here.

## Finding the card

- **Module 5,** its block at `$F85000`. The ID byte at `+$7F` reads `$51`; `$FF` is an empty slot.
- **The protocol's identity:** DP_MAGIC "DP", DP_CLASS 4, DP_VENDOR `$4F4F`, DP_DEVICE `$0051`.
- **The version:** DP_FWVER's major and minor are the version of this contract that the running firmware implements;
  DP_FWBUILD is its build (the plan's question 16). A host needs DP_FWVER at least the version it was built for,
  with the same major: it compares with `>=`, never `=`. The ID byte's revision is the hardware's and never changes
  for firmware.
- **What may be absent:** a host tests DP_FEATURES's bits, never a version, for what a card may lack:

| Byte | Bit | Name | Set when |
|---|---|---|---|
| 0 | 0 | FWUPDATE | always: FW_BEGIN and FW_COMMIT work |
| 0 | 1 | READ | always: MEM_READ works |
| 0 | 2 | WIDE | always: DP_DATA takes words |
| 0 | 3 | APERTURE | never: the card has no aperture |
| 0 | 4 | SELFTEST | always |
| 2 | 0 | `OOAP_F_JOBS` | JOB works |
| 2 | 1 | `OOAP_F_OVERLAYS` | UCLOAD works |
| 2 | 2 | `OOAP_F_DOUBLE` | reserved: doubles in full; 0 in v1 |

Bytes 3-7 and the rest of byte 2 are reserved, 0. A host ignores bits it doesn't know.

- **DP_MEMSIZE** is 4 (256 KB). The handles' allocation unit is one slot, 8 bytes (`OOAP_SLOT`).

## The card's own registers

Offsets from the block (`OOAP`). Every offset not listed reads `$FF` and ignores writes. Reading never has a side
effect.

| Offset | Name | Access | What |
| --- | --- | --- | --- |
| `$01` | VER | read | the hardware's revision (high nibble); the resident microcode's revision (low nibble), 0 for none |
| `$02` | STATUS | read | the bits below |
| `$03` | CONTROL | read/write | the bits below; `$02` after any reset |
| `$04` | CMD | write | a scalar command: writing it starts the command and sets BUSY in the same cycle, and takes FMT and CONTROL's mode as they are then; the card reads REGSEL when it serves the command, between a running job's elements, so the job's element isn't disturbed, and OPBUF and TEXT while its routine runs. Until BUSY clears or a reset, a host doesn't write OPBUF, REGSEL, FMT or TEXT (below) |
| `$05` | REGSEL | write | the destination register *d* (high nibble) and the source *s* (low nibble), 0-7 |
| `$06` | FMT | write | the format of OPBUF's loads and stores |
| `$07` | ERRCODE | read | the bits below; cleared by the next CMD write and by any reset |
| `$08-$0F` | OPBUF | read/write | the 8-byte operand and result buffer |
| `$1A-$1B` | UPC | read | the microaddress now, 13 bits (bit 12 the bank) |
| `$1C-$1D` | UBRK | read/write | a microcode breakpoint, 13 bits; bit 15 (`OOAP_UBRK_EN`) turns it on |
| `$20` | OVSTAT | read | OVINFO: bit 0 (`OOAP_OV_LOADED`), an overlay is loaded; the rest 0 |
| `$21` | OVREV | read | the loaded overlay's revision (its `.MC` header's +8) |
| `$22-$23` | OVCALLS | read | its *k*: the call-table entries it uses |
| `$24-$27` | OVCRC | read | the CRC-32 of the loaded file (its last 4 bytes); 0 when none |
| `$28-$2F` | OVNAME | read | its name, 8 ASCII bytes padded with spaces; spaces when none |
| `$40-$5F` | TEXT | read/write | 32 bytes: FTOA's result, NUL-terminated, and ATOF's input |
| `$7F` | ID | read | `$51` |

A two-byte or four-byte register is little-endian.

**From CMD's write until BUSY clears, or a reset, a host doesn't write OPBUF, REGSEL, FMT or TEXT** (0.3, ooap
issues 39 and 42); reading them is harmless. The card reads REGSEL when it serves the command (which a running job
can delay to its element's end) and OPBUF and TEXT while the command's routine runs, so a write to one of them
changes the command. FMT and CONTROL's mode it takes at the write, so a later write to FMT doesn't change this
command; FMT is in the rule so that a host has one rule for the four registers a command reads. Any reset
(power-on, /RESET, DP_CTRL's RESET, CONTROL's RESET or FWRESTART) ends the window as BUSY clearing does: the
command is abandoned.

**OVINFO** (`$20-$2F`) names the overlay in bank 1. **It has meaning only when DP_FEATURES' `OOAP_F_OVERLAYS` is set:**
a card without overlays (an older firmware among them) may read anything there, `$FF` on a bus with nothing driving it,
which would look like "loaded", so a host tests the bit first and reads OVINFO only then. The CRC is its identity: a
program built with `DOOM.MC` knows its CRC (the header `uasm.py --header` writes) and loads it only when OVCRC differs.
OVINFO reads none (all 0, the name spaces) after power-on, FWRESTART, `OOAP_U_EMPTY` or a refused, aborted or reset
UCLOAD, and from the moment a UCLOAD's transfer opens until its checks pass. DP_CTRL's RESET keeps a loaded overlay's
OVINFO, as it keeps bank 1.

**STATUS**

| Bit | Name | Meaning |
|---|---|---|
| 7 | BUSY | a scalar command runs |
| 6 | DONE | the last scalar command finished |
| 5 | ERR | it set an ERRCODE bit |
| 4 | IRQ | set by a scalar command's DONE or ERR, cleared by IACK; while it and CONTROL's IEN are both set, the card interrupts and DP_ISR's OWN is set |
| 3 | JOBS | a job runs |
| 2 | IDLE | no job waits |
| 1 | HALTED | the sequencer is halted: RUN clear, a step done, or UBRK hit |
| 0 | UCODE | the resident microcode is up |

**A command's ERR sets IRQ while BUSY is still set** (ooap issue 44): an IRQ seen with BUSY set is the command's
ERR, and its DONE follows and sets IRQ again. So a host that takes the interrupt (CONTROL's IEN) reads ERRCODE and
writes IACK once BUSY clears, not at the first IRQ, when ERRCODE may not yet hold all of the command's bits.

**CONTROL**

| Bit | Name | Meaning |
|---|---|---|
| 0 | RESET | a strobe, reads 0: resets the scalar unit (the spec, section 4) |
| 1 | RUN | 1 runs; 0 halts |
| 2 | STEP | a strobe, reads 0: one microcycle, while halted |
| 3 | IEN | the scalar unit's DONE and ERR interrupt |
| 4 | ROUND | 0 MBF, 1 nearest-even |
| 5 | | reserved, 0 |
| 6 | IACK | a strobe, reads 0: clears STATUS's IRQ |
| 7 | SINGLE | round every result to 24 bits |

**CONTROL after a reset is `$02`** (`OOAP_CONTROL_INIT`): running, MBF rounding, SINGLE off, the interrupt off. That
holds after power-on, /RESET, DP_CTRL's RESET and FWRESTART. **PROPOSED:** a write with RESET set takes its other
bits from the value written, as every CONTROL write does.

**ERRCODE**

| Bit | Name | Meaning |
|---|---|---|
| 0 | OVF | overflow: the result saturated |
| 1 | UNF | underflow: the result flushed to 0 |
| 2 | DZ | a divide by 0 |
| 3 | OPERR | an operand outside the operation's domain, or an IEEE infinity or NaN loaded |
| 4 | BADOP | a command or format the card doesn't know |
| 5 | | reserved, 0 |
| 6 | NOUCODE | the command's routine isn't in the control store |
| 7 | INEXACT | an MBF64 load lost bits |

## Formats

FMT, VCONV's PARAM, and the vectors' records name a format by its code. Each is described by its meaning; the
byte layouts below are the whole rule.

| Code | Name | Bytes | Layout |
| --- | --- | --- | --- |
| 0 | MBF40 | 5 | byte 0 the exponent; byte 1 the sign (bit 7) and the mantissa's top 7 bits; bytes 2-4 the rest of the mantissa, most significant first |
| 1 | IEEE32 | 4 | IEEE 754 binary32, little-endian |
| 2 | INT8 | 1 | two's complement |
| 3 | INT16 | 2 | two's complement, little-endian |
| 4 | INT32 | 4 | two's complement, little-endian |
| 5 | FIXED | 4 | 16.16 fixed point: an INT32 that counts 1/65,536ths |
| 6 | MBF32 | 4 | bytes 0-1 the mantissa's low bits, least significant first; byte 2 the sign (bit 7) and the mantissa's top 7 bits; byte 3 the exponent |
| 7 | MBF64 | 8 | bytes 0-5 the mantissa's low bits, least significant first; byte 6 the sign (bit 7) and the mantissa's top 7 bits; byte 7 the exponent |

Codes 8 and up are reserved: a load or store with one sets BADOP.

**The MBF family** (Microsoft's binary format, as BASICs of the 6502 and the 8086 kept their floats): a value is a
binary fraction between 1/2 and 1, times a power of 2. The exponent byte is the power plus 128, and an exponent of 0
means the value is 0, whatever the other bytes hold (a store writes them 0). Since the fraction's first bit is always
1, it isn't stored: the sign takes its place. So MBF40 holds 32 significant bits, MBF32 24 and MBF64 56, and all
three reach about 10^±38.

**Inside the card** a value is a sign, a 12-bit two's-complement exponent and a 40-bit mantissa (32 significant
bits, then guard, round and sticky), so every load is exact except an MBF64's, or any load under SINGLE.

**A register's range is MBF's** (decided, 2026-12-06): 2^-128 ≤ |x| < 2^127. An operation's result past it saturates
to ±max with OVF, and one below it flushes to 0 with UNF, so the operation that overflows is the one that says so,
as GW-BASIC's does: after rounding, or, for MBF mode's FADD, FSUB, FMUL and FDIV, where GW-BASIC's steps decide.
The 12-bit exponent is room inside an operation. So an IEEE32 store never overflows, and an IEEE32 load of 2^127 or
more saturates with OVF.

**Loads**

- **MBF64** rounds to 32 bits by the mode, and sets INEXACT when bits were lost.
- **IEEE32:** an infinity loads as ±max with OPERR; a NaN as 0 with OPERR; a denormal as 0.
- **The integers and FIXED** load exactly.
- **Under SINGLE** every load rounds to 24 bits, as every result does (decided, 2026-12-06): so FLD from MBF64 gives
  CSNG's answer in one rounding. INEXACT stays an MBF64 load's alone.

**Stores**

- **A narrower format** (MBF32, IEEE32, or a 32-bit result to MBF32) is rounded by the mode.
- **MBF64** pads the mantissa's low bits with zeros.
- **Overflow** saturates to ±max with OVF: for the MBF formats, exponent `$FF` and the mantissa all ones; for
  IEEE32, ±FLT_MAX. IEEE32 is never written as an infinity or a NaN.
- **Underflow** flushes to 0 with UNF. IEEE32 is never written as a denormal.
- **The integers and FIXED** (PROPOSED): truncated toward zero, and saturated with OPERR when out of range. A host
  that wants floor uses FINT first.

## Rounding

- **MBF** (ROUND 0, the default) **is GW-BASIC's arithmetic, not correctly rounded** (the owner, 2026-12-06). FADD,
  FSUB, FMUL and FDIV take GW-BASIC's own steps, bit for bit, quirks included, as oodos 1.x's translation does them
  ([docs/ref.md, "GW-BASIC's steps"](../docs/ref.md#gw-basics-steps-refgw); `ref.gw`):
  - FMUL keeps only the product's top 32 bits;
  - FADD and FSUB lose the sticky bit on a carry out and take the extension byte whole when they subtract;
  - FADD returns the larger operand unrounded when the exponents are 25 or more apart;
  - FADD's and FSUB's overflows are +max whatever the sign, as GW-BASIC's DOINF gives them.

  About 5% of random results differ from the correctly rounded ones. Everything else in MBF mode is rounded once
  from the true value: FSQRT a half to even, and a conversion (a load, or a store to MBF32 or IEEE32) a half away
  from zero, as GW-BASIC's CSNG (`$CSD`). An underflow gives GW-BASIC's 0, and the card sets UNF, where GW-BASIC
  says nothing. Without SINGLE the same steps run with a 32-bit mantissa. Where real GW-BASIC 3.22 differs from the
  routines, measured 3.22 wins ([docs/ref.md](../docs/ref.md#checked-against-real-gw-basic-322-2026-12-06)).
- **Nearest-even** (ROUND 1) **is the correctly rounded mode:** every result is the true value rounded once, a half
  to even, on guard, round and sticky.
- **SINGLE** (CONTROL bit 7): every result is rounded once, to 24 bits. Rounding to 32 bits and then again on an
  MBF32 store would now and then give a different answer from GW-BASIC's.
- **Fixed point** (FXMUL, FXDIV, FXRECIP, and the jobs `$18-$1A`) doesn't round: it is the spec's C definitions
  exactly ([the spec, section 5](../docs/spec.md#5-number-formats)).
- **IEEE binary32 is a format, not IEEE arithmetic:** no infinities, NaNs or denormals, no exception traps.

## Scalar commands

CMD's bits 0-5 are the operation; bit 6 (`OOAP_C_REG`) takes the source from R[s] instead of OPBUF; bit 7 is 0.
"src" is OPBUF, loaded by FMT, or R[s] with bit 6. *d* and *s* are REGSEL's nibbles.

| CMD | Name | What |
| --- | --- | --- |
| `$00` | NOP | nothing |
| `$01` | FLD | R[d] = OPBUF, loaded by FMT |
| `$02` | FST | OPBUF = R[s], stored by FMT |
| `$03` | FMOV | R[d] = src |
| `$04` | FNEG | R[d] = −src |
| `$05` | FABS | R[d] = \|src\| |
| `$08` | FADD | R[d] = R[d] + src |
| `$09` | FSUB | R[d] = R[d] − src |
| `$0A` | FMUL | R[d] = R[d] × src |
| `$0B` | FDIV | R[d] = R[d] ÷ src; DZ on 0, the result ±max |
| `$0C` | FCMP | OPBUF[0] = `$FF`, `$00` or `$01` as R[d] is less than, equal to or greater than src |
| `$0D` | FSQRT | R[d] = √src; OPERR, and 0, on a negative |
| `$10` | FINT | R[d] = floor(src) |
| `$11` | FTRUNC | R[d] = src truncated toward 0 |
| `$18` | FSIN | R[d] = sin(src) |
| `$19` | FCOS | R[d] = cos(src) |
| `$1A` | FTAN | R[d] = tan(src) |
| `$1B` | FATAN | R[d] = atan(src) |
| `$1C` | FATAN2 | R[d] = atan2(R[d], src), R[d+1] = the magnitude; *d* 7 sets BADOP |
| `$1D` | FEXP | R[d] = e^src |
| `$1E` | FLN | R[d] = ln(src); OPERR on 0 or less |
| `$20` | FXMUL | OPBUF[0-3] = FixedMul(OPBUF[0-3], OPBUF[4-7]) |
| `$21` | FXDIV | OPBUF[0-3] = FixedDiv(OPBUF[0-3], OPBUF[4-7]) |
| `$22` | FXRECIP | OPBUF[0-3] = FixedRecip(OPBUF[0-3]) |
| `$30` | FTOA | TEXT = R[s]'s digits, as GW-BASIC's STR$ writes a single, NUL-terminated |
| `$31` | ATOF | R[d] = the number in TEXT, read as GW-BASIC's VAL reads it |

Any other operation sets BADOP. The fixed-point commands ignore REGSEL and FMT. The transcendentals' accuracy is
[the spec's section 6](../docs/spec.md#6-scalar-commands).

## The class's commands

Commands `$20` and `$30` in the protocol's command ring, with the protocol's 4-byte header. A command the firmware
doesn't have (its feature bit clear) is answered `E_UNKNOWN`, as the protocol answers any.

### JOB (`$20`), LEN 24

| Bytes | Name | What |
|---|---|---|
| +0 | OP | the job operation (below) |
| +1 | FLAGS | bit 1 ACC, accumulate into the scalar register; bit 2 COMPLEX, (re, im) pairs; bit 4 PACKED, 4-byte elements, two a slot; the rest 0 |
| +2-3 | COUNT | elements, 1-65,535 |
| +4-5 | A | A's handle; 0 for none |
| +6-7 | AOFF | A's first element |
| +8-9 | B | B's handle |
| +10-11 | BOFF | its first element |
| +12-13 | D | the result's handle |
| +14-15 | DOFF | its first element |
| +16 | STRA | A's stride, signed, in elements |
| +17 | STRB | B's stride |
| +18 | STRD | the result's stride |
| +19 | SCALAR | the scalar register *s*, 0-7 |
| +20 | PARAM | the operation's own |
| +21 | FMT | the elements' format, FMT's codes; VCONV, the fixed-point jobs, FTOA, ATOF and SYNC ignore it (0.2: a 0.1 host's 0 is MBF40) |
| +22-23 | | reserved, 0 |

**Elements, offsets and strides** (the plan's question 11):

- **An element** is a slot, 8 bytes; with PACKED, a half slot, 4 bytes: bytes 0-3 are half 0, bytes 4-7 half 1.
  It holds a value in FMT, at its start, loaded as FLD loads and stored as FST stores; a store writes only the
  format's bytes. With PACKED the format must fit 4 bytes. A pair (COMPLEX) is two elements, re then im, and a
  stride then counts pairs.
- **An offset's** bits 0-14 are its slot in the handle; bit 15 (`OOAP_OFF_HALF`) is its half with PACKED, and must
  be 0 without it.
- **A stride** counts elements, -128 to 127; 0 repeats one element. With PACKED an element's index is
  slot × 2 + half, and the stride steps the index.

**Before it runs** the card checks, and on a failure replies at once with nothing written: an operation it doesn't know,
a reserved FLAGS bit or +22-23 set, COUNT 0, ACC or COMPLEX where the operation takes neither, *s* out of range for the
operation, an offset's half bit without PACKED, a format it can't take, or the operation's own arguments out of range
(docs/ref.md, "Jobs"), is `E_BADJOB`; an operation whose routine isn't loaded is `E_NOUCODE`; a handle that doesn't
exist is the protocol's `E_HANDLE`; an operand's run past its handle's end is the protocol's `E_RANGE`. For a built-in
operation the refusals come in that order (docs/spec.md, "Running a job"; ref/jobs.py): `E_BADJOB` first, then
`E_NOUCODE`, `E_HANDLE` and `E_RANGE`. An overlay's operation is checked `E_NOUCODE` first (below), since what its
fields mean is the overlay's own.

**The mode:** CONTROL's ROUND and SINGLE as they are when the job starts (the plan's question 9).

**A JOB waits while a class transfer is open** (0.3): the front end takes no JOB from the ring while a UCLOAD's
transfer is open, until its XFERDONE, so a job behind a UCLOAD sees the new overlay, and a job before it ran on the
old one. (The protocol holds a command back only if it opens a transfer or names the open transfer's handle; UCLOAD's
has no handle.)

**An overlay's operation** (`$80-$BF`, 0.3) is a JOB like any other: the same record, the same ring and the same
REPLY. The fields the hardware uses keep their meaning, and the rest are the overlay's:

| Field | For an overlay's operation |
| --- | --- |
| A, B, D, their offsets and strides | the three address units, set as for any job; the overlay says what each holds |
| COUNT | the element counter, 1-65,535; the overlay says what an element is |
| FLAGS bit 4, PACKED | the hardware's packed halves, as for any job |
| FLAGS' other bits, PARAM | the overlay's own |
| FMT | the overlay's meaning, but loaded into the format latch: 8 or more is `E_BADJOB` |
| SCALAR | the overlay's meaning, but it drives RSEL: more than 7 is `E_BADJOB` |
| +22-23 | reserved, 0 (`E_BADJOB`) |

Before it runs the card checks, and on a failure replies at once with nothing written: the routine's entry named
(`E_NOUCODE`); +22-23, COUNT, SCALAR, FMT, PACKED with a format wider than 4 bytes, and an offset's half bit without
PACKED (`E_BADJOB`); each handle that isn't 0 existing (`E_HANDLE`); and each named operand's whole run, COUNT
elements from its first by its stride, inside its handle (`E_RANGE`), as for a built-in job. An overlay steps each
unit at most COUNT elements by its stride; a unit it places by LDPTR (docs/microword.md) is held to its handle on
every access, and a stride of 0 makes its whole run its first element.
A unit whose handle is 0 has no elements, so it starts outside: a read through it gives 0 and a write is dropped,
each with OPERR at that element, and no LDPTR brings it inside.

**Exceptions** don't end a job (the plan's question 8): the element is saturated or flushed as the scalar unit
would, and the job runs on.

**The REPLY** comes when the job ends:

| Status | Meaning |
|---|---|
| 0 | done, no exception |
| `$40-$43` (`E_OVF`, `E_UNF`, `E_DZ`, `E_OPERR`) | done, every element written; the status is the first exception's |
| `$44-$45`, or the protocol's | refused before it ran; nothing written |

| Results | What |
|---|---|
| +0-1 | the elements done: COUNT when it ran, 0 when it was refused |
| +2-3 | the first exception's element index (0 is the first element), `$FFFF` (`OOAP_JR_NONE`) with none |

With QUIET, a job whose status is 0 sends no REPLY. **PROPOSED:** the REPLY's results are 4 bytes; a later version
may add the exceptions seen, ORed, at +4.

### UCLOAD (`$30`), LEN 8

| Bytes | What |
|---|---|
| +0 | the bank: 1 (`OOAP_U_OVERLAY`). Anything else is refused with the protocol's `E_PARAM` (the plan's question 5) |
| +1 | bit 0 `OOAP_U_EMPTY`: empty bank 1 and open no transfer; bits 1-7 reserved, 0 |
| +2-3 | reserved, 0 |
| +4-7 | the image's length in bytes, 69-38,400 (`OOAP_U_MIN`, `OOAP_U_MAX`): a bare `.MC` file with bank 1 ([contract (b)](firmware.md#the-mc-file)); 0 with EMPTY |

**At the command** the card checks +0, the reserved bits (a set one is `E_PARAM`) and the length. 38,400 is the
longest header *h* can name with the most words and entries, so a later, longer header at the same version still
loads; 69 is the shortest file. An `E_PARAM` refusal changes nothing: bank 1, OVINFO and any open transfer are as
they were. **EMPTY** (+1 bit 0, a length of 0) empties bank 1, sets the entries `$180-$1BF` to the trap and clears
OVINFO, opens no transfer, and replies 0.

**Otherwise UCLOAD opens a transfer to the card,** like MEM_WRITE; its REPLY comes when the transfer is open. Then:

1. **When the transfer opens,** the card empties bank 1, sets the entries `$180-$1BF` to the trap (`$0001`), and
   clears OVINFO.
2. **The words go into bank 1 as they arrive.** No entry points at them yet, so no job can reach them.
3. **The mapping entries are held back** (at most 512 bytes), and written only after the CRC and every check below
   have passed; OVINFO is set at the same moment.
4. **Any refusal, an XABORT, or any reset during the transfer** leaves bank 1 empty, with the trap in every entry.

So no part-loaded overlay ever runs, and a refused file never leaves the old one answering the new one's numbers:
empty answers `E_NOUCODE`, which a program can see.

**The checks,** in this order, at the transfer's end:

| Check | XFERDONE's status | Reason (`OOAP_UR_*`) |
| --- | --- | --- |
| The magic | `E_DATA` | 1 MAGIC |
| The format's version isn't 2 | `E_DATA` | 2 VERSION |
| The bank isn't 1 | `E_DATA` | 3 BANK |
| *h* under 12; *n* 0 or over 4,096; *m* 0 or over 64; *c* not 0; the length isn't exactly what *h*, *n*, *m* and *c* give | `E_DATA` | 4 LENGTHS |
| The CRC | `E_DATA` | 5 CRC |
| An entry's index outside `$180-$1BF`, out of order or repeated; a microaddress outside bank 1, or at or past word *n* | `E_DATA` | 6 ENTRIES |
| A `needs` bit this firmware doesn't know | `E_UCNEED` | 7 NEEDS |
| *k* more than bank 0's call table holds | `E_UCNEED` | 8 CALLS |

**XFERDONE** carries the protocol's +0-3 (the bytes moved), then **the reason at +4** (`OOAP_UX_REASON`), 0 unless the
status is `E_DATA` or `E_UCNEED`. Its status is 0 when the overlay is in, the protocol's `E_DATA` (the file is bad) or
`E_ABORTED`, or the class's `E_UCNEED` (the file is good, but this card's firmware is older than it needs: update
the card). A host passes the status and the reason on to its caller as they are, and doesn't fold an unknown status
into a general failure.

A new overlay replaces the old one, and the mapping entries for `$80-$BF` with it. Only one overlay is in bank 1 at a
time; a program that wants several libraries' microcode assembles them into its one overlay from source.

## Job operations

JOB's OP. "A", "B" and "D" are the operands' elements in turn; R[s] is SCALAR's register. With ACC, a result that
would go to D is also added into R[s]; with COMPLEX, an element is a (re, im) pair of the format's size.

| OP | Name | What |
| --- | --- | --- |
| `$01` | VCOPY | D = A |
| `$02` | VFILL | D = R[s] |
| `$03` | VCONV | D = A, converted: PARAM's low nibble A's format, its high nibble D's (PROPOSED) |
| `$10` | VADD | D = A + B |
| `$11` | VSUB | D = A − B |
| `$12` | VMUL | D = A × B |
| `$13` | VDIV | D = A ÷ B |
| `$14` | VSCALE | D = R[s] × A |
| `$15` | SAXPY | D = R[s] × A + B |
| `$16` | VLERP | D = A + R[s] × (B − A) |
| `$17` | VCLAMP | D = A clamped to R[s] and R[s+1] |
| `$18` | VFXMUL | D = FixedMul(A, B) |
| `$19` | VFXDIV | D = FixedDiv(A, B) |
| `$1A` | VFXRECIP | D = FixedRecip(A) |
| `$20` | VSUM | R[s] = the sum of A, in element order |
| `$21` | VDOT | R[s] = the sum of A × B, in element order |
| `$22` | VMAX | R[s] = the largest A, R[s+1] its index (the first, on a tie) |
| `$23` | VMIN | R[s] = the smallest A, R[s+1] its index (the first, on a tie) |
| `$24` | VGATHER | D = T[A]: A holds indices, T is the table at B |
| `$30-$34` | VSQRT, VSIN, VCOS, VEXP, VLN | D = f(A) |
| `$35` | VATAN2 | D = atan2(A, B) and the magnitude: each D is an (angle, magnitude) pair, laid out as COMPLEX lays out a pair (PROPOSED) |
| `$40` | VPOLY | D = the polynomial of A whose coefficients are at B, highest first, degree PARAM (Horner's rule) |
| `$50` | MATMUL | D (m × p) = A (m × n) × B (n × p), row-major: COUNT is m, STRA n, STRB p |
| `$51` | MAT4 | D = the 4 × 4 matrix at B times each 4-vector of A |
| `$60` | FFTPASS | one radix-2 butterfly pass over the complex data at A, the twiddles at B, the pass PARAM |
| `$61` | BITREV | the FFT's bit-reversed reorder of A into D |
| `$70` | FTOA | R[s]'s digits as text at D, as FTOA writes TEXT |
| `$71` | ATOF | R[s] = the number in the text at A |
| `$7F` | SYNC | nothing: a marker in the ring |
| `$80-$BF` | | an overlay's own operations, defined by the overlay, not by this contract |

Any other number is `E_BADJOB`. Each operation's steps, element by element, which operations take ACC and
COMPLEX, and their own arguments' checks (FFTPASS's COUNT a power of 2 and PARAM below its log, MATMUL's STRA and
STRB 1-127, FTOA's and ATOF's COUNT 1, VGATHER's PARAM its indices' format) are
[docs/ref.md, "Jobs"](../docs/ref.md#jobs-ap7-2026-12-18) (AP7, decided 2026-12-18); the job vectors are contract (c)
0.2's.

## The class's errors

| Code | Name | Meaning |
|---|---|---|
| `$40` | `E_OVF` | a job's first exception: overflow |
| `$41` | `E_UNF` | underflow |
| `$42` | `E_DZ` | a divide by 0 |
| `$43` | `E_OPERR` | an operand out of the operation's domain |
| `$44` | `E_BADJOB` | an operation the card doesn't know, or bad arguments for it |
| `$45` | `E_NOUCODE` | the operation's routine isn't in the control store |
| `$46` | `E_UCNEED` | UCLOAD's XFERDONE: the overlay is good, but this card's firmware is older than it needs (0.3) |

`$47-$7F` are reserved. The protocol's errors (`$01-$3F`) keep their meanings.

## SELFTEST's class bits

The protocol's SELFTEST (`$05`) takes these in its +0-3. **PROPOSED** (the plan's correction 4):

| Bit | Name | Tests |
|---|---|---|
| 0 | `OOAP_T_VMEM` | vector memory, with its contents and handles kept |
| 1 | `OOAP_T_CSTORE` | the control store's and the mapping RAM's CRC against the image's |
| 2 | `OOAP_T_SLICES` | the slices: their functions, shifts and carries |
| 3 | `OOAP_T_CROM` | the constant ROM's CRC against the image's |

The other bits are reserved, 0.

## The headers

`tools/gen_host.py` writes `ooap.inc` and `ooap.h` from [host.toml](host.toml); each starts with this contract's
version and the ooap commit it was made from, and defines `OOAP_HOST_MAJOR` and `OOAP_HOST_MINOR`.

- **Every name is `OOAP_` and the table's,** the same in both languages, with the same value.
- **A register's name is an address,** `OOAP` + its offset, as oo-2's `backplane.inc` has named them. The includer
  defines `OOAP` (oo-2's `backplane.inc` does, as `$F85000`; a C program defines it as the block's address in its own
  terms) before it uses one.
- **The machine's names** (`OOAP_ID`, `OOAP_ID_V1` and `OOAP_DEVICE`, with `OOAP` and `NB_IRQ_OOAP`) are oo-2's
  ([the plan, section 2](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#what-oo-2-keeps)). `ooap.inc` names the first three in a comment only, so
  `backplane.inc` and `ooap.inc` never define one twice; `ooap.h` defines them only where they aren't defined.
- **PROPOSED:** the headers are made, not committed: `make_vendor.py` (AP3) writes them into a consumer's vendored
  folder with the release's commit, since a committed file can't name the commit it is in.

## Change log

- **0.3, wording (ooap issues 37, 39 and 42), no change:** CMD's row says when FMT and the mode are taken (at the
  write), when REGSEL is read (when the command is served) and when OPBUF and TEXT are (while its routine runs). The
  rule below says "doesn't write", gives FMT its own reason and says a reset ends the window.
- **0.3, wording (ooap issue 44), no change:** the rule's window ends at any reset (power-on, /RESET, DP_CTRL's
  RESET, CONTROL's RESET, FWRESTART); STATUS says an IRQ with BUSY set is a command's ERR, its
  DONE follows, and a host reads ERRCODE and writes IACK once BUSY clears.
- **0.3, an addition before publication (ooap issue 39), decided by the owner:** from CMD's write until BUSY
  clears, a host doesn't write OPBUF, REGSEL, FMT or TEXT.
- **0.3 (2026-12-29, ooap issue 29), decided by the owner:** UCLOAD's +1 bit 0, `OOAP_U_EMPTY`; its reserved bits
  and +2-3 checked (`E_PARAM`, which changes nothing), and its length 69-38,400; bank 1 emptied when the transfer
  opens, the words in as they arrive, the entries written only after every check; the checks' order and the reason
  at XFERDONE's +4; `E_UCNEED` (`$46`) for a good overlay that needs a newer firmware. OVINFO, `$20-$2F`. A JOB waits
  while a class transfer is open. What JOB's fields mean for an overlay's operation, and its checks. All growth: no
  existing field, code or register changed meaning. OVINFO has meaning only when `OOAP_F_OVERLAYS` is set (ooap
  issue 31).

- **0.2 (2026-12-18, AP7), decided by the owner:** JOB's +21 is FMT, the elements' format (it was reserved, so a 0.1 host's
  JOB means MBF40); +22-23 stay reserved and are checked. JOB's `E_BADJOB` covers ACC and COMPLEX where an
  operation doesn't take them, a format it can't take, and the operations' own arguments. The operations' steps in
  element order are docs/ref.md's "Jobs". `OOAP_J_FMT` in host.toml.

- **0.1 (2026-12-06, AP2):** first draft, from oo-2's "The OO-AP" (batch 5) and the OO-1's design, with the plan's
  decisions: CONTROL `$02` after a reset; JOB's offsets' bit 15 the packed half and strides in elements; JOB's
  REPLY +2-3 the first exception's element, the job run to its end; the mode taken at a job's start; UCLOAD bank 1
  only; DP_FWVER this contract's version. PROPOSED: SELFTEST's class bits, CONTROL's RESET write, integer stores,
  VCONV's PARAM, the REPLY's length, the headers not committed.
- **0.1, AP3 (2026-12-06):** the rounding written down by `ref.exact` and `ref.gw` ([docs/ref.md](../docs/ref.md)),
  decided by the owner: MBF mode is GW-BASIC's arithmetic, quirks included, and nearest-even the correctly rounded
  mode; MBF mode's underflow is GW-BASIC's 0 with UNF; a register held to MBF's range; SINGLE rounding loads too;
  conversions in MBF mode a half away from zero; FSQRT of a negative 0. No register, number or layout changed, so
  the version stays 0.1.
