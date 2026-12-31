# Contract (a): the host interface

**Version 0.4, draft (ooap issue 46, 2026-12-30; 0.3 at ooap issue 29, 2026-12-29; 0.2 at AP7, 2026-12-18; 0.1 at
AP2, 2026-12-06).** Before 1.0 this contract changes freely, each change in the change log
below; from `ooap-1.0` it only grows ([the plan, section 3](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#3-the-contracts)).

This is what a host may rely on when it drives the OO-AP: the card's own registers at `+$00-$7F` and their bits;
the scalar commands; the formats, the rounding and the integer arithmetic; the class's commands JOB, PROG_DEF,
PROG_FREE and UCLOAD, their arguments and replies; the job operations; the direct mode; the class's errors, feature
bits and SELFTEST bits. The names and numbers are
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

Every OO-AP has everything this contract describes (0.4): the direct mode, PRECMD, the integer arithmetic and the
operations below need no feature bit, and none is added for them.

- **DP_MEMSIZE** is 16 (1 MB, 0.4). The handles' allocation unit is one slot, 8 bytes (`OOAP_SLOT`).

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
| `$10` | PRECMD | read/write | a scalar command that a write to OPBUF's last byte (`$0F`) starts, as a CMD write of it would; 0, after any reset, for none (0.4, below) |
| `$1A-$1B` | UPC | read | the microaddress now, 13 bits (bit 12 the bank) |
| `$1C-$1D` | UBRK | read/write | a microcode breakpoint, 13 bits; bit 15 (`OOAP_UBRK_EN`) turns it on |
| `$20` | OVSTAT | read | OVINFO: bit 0 (`OOAP_OV_LOADED`), an overlay is loaded; the rest 0 |
| `$21` | OVREV | read | the loaded overlay's revision (its `.MC` header's +8) |
| `$22-$23` | OVCALLS | read | its *k*: the call-table entries it uses |
| `$24-$27` | OVCRC | read | the CRC-32 of the loaded file (its last 4 bytes); 0 when none |
| `$28-$2F` | OVNAME | read | its name, 8 ASCII bytes padded with spaces; spaces when none |
| `$30-$3F` | DWIN | read | the direct mode's read window: 16 bytes of a vector register from DRPTR on (0.4, "The direct mode") |
| `$40-$5F` | TEXT | read/write | 32 bytes: FTOA's result, NUL-terminated, and ATOF's input |
| `$60-$61` | DIN | write | the direct mode's input port: a 16-bit store writes two bytes at DWPTR, or at DSEEK, and steps it |
| `$64-$65` | DWPTR | read/write | where DIN writes: the byte in the register (+0, 0-63) and the register (+1, 0-15); a write outside them is refused ("What goes wrong") |
| `$66-$67` | DRPTR | read/write | where DWIN shows, the same way |
| `$68-$6B` | DOP | write | one SIMD instruction; writing `$6B` issues it |
| `$6C` | DRUN | write | run prepared program 1-31 |
| `$6D` | DSTAT | read | the direct mode's status: the bits below |
| `$6E` | DERR | read | the direct mode's status code, as a REPLY's: 0, the class's or the protocol's |
| `$6F` | VL | read/write | the vector length in lanes, 1-64 |
| `$70-$74` | DSEEK | read/write | a handle (+0-1) and a byte offset in it (+2-4), taken at the write of +4: DIN writes there instead, until the next issue's run ends; handle 0 is off |
| `$75-$76` | DELEM | read | the first exception's lane or element, `$FFFF` (`OOAP_JR_NONE`) with none |
| `$77` | DPSTEP | read | the step of the program that had it, `$FF` (`OOAP_DP_NONE`) with none |
| `$78` | DCTL | read/write | bit 0 IEN (`OOAP_DC_IEN`): DONE or ERR interrupt, through DP_ISR's OWN; bit 6 IACK (`OOAP_DC_IACK`), a strobe, reads 0, clears DSTAT's IRQ; the rest 0 |
| `$7F` | ID | read | `$51` |

A register of two or more bytes is little-endian. `$62-$63` and `$79-$7A` are kept for the direct mode's growth and
read `$FF` until then.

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

**PRECMD** (`$10`, 0.4) saves the CMD store on a command sent again and again, as FixedMul is: while it holds a
command other than 0, the write to OPBUF's last byte, `$0F`, starts that command exactly as a CMD write of the same
value at that moment would, BUSY set in the same cycle. A 16-bit store to `$0E-$0F` writes `$0E` first, so the
command starts on its second byte, with both in OPBUF. CMD still starts any command. PRECMD is 0 after any reset; a
host writes it once and keeps it while it sends the same command.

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
  MBF32 store would now and then give a different answer from GW-BASIC's. A register that holds a 32-bit value
  (loaded or computed without SINGLE) used under SINGLE gives an undefined result: a host sets SINGLE before it
  loads the registers it uses.
- **Fixed point** (FXMUL, FXDIV, FXRECIP, and in jobs VMUL and VDIV on FIXED and VFXRECIP) doesn't round: it is the
  spec's C definitions exactly ([the spec, section 5](../docs/spec.md#5-number-formats)), with FixedDiv's answers
  and flags where id's code has none (0.4, below).
- **IEEE binary32 is a format, not IEEE arithmetic:** no infinities, NaNs or denormals, no exception traps.

## Integer arithmetic (0.4)

**A job's format decides its arithmetic** (ooap issue 46, D3): on the MBF and IEEE formats a job's operations are
float arithmetic, as above; on INT8, INT16, INT32 and FIXED they are exact integer arithmetic, by these rules. The
same operations serve every type: there are no separate integer operations. The direct mode's SIMD instructions
follow the same rules on their lanes.

- **Element-wise:** two's complement in the element's format, or unsigned with FLAGS' UNSIGNED (INT8, INT16 and
  INT32). Wrap by default; with SAT, clamp to the format's range and report OVF (the job's first exception, or
  DSTAT's).
- **Multiply:** INT8, INT16 and INT32 keep the low bits of the product (C's rule) and wrap, or saturate with SAT.
  FIXED is FixedMul. With PARAM's low 5 bits not 0, the full product is shifted right arithmetically by that many
  bits first (PARAM 15 on INT16 is a DSP's Q15 multiply); with PARAM's bit 5 also set, it is rounded half up
  before the shift.
- **Multiply-accumulate** (VDOT, SAXPY with ACC, VFIR, MATMUL, MAT4): the products are summed exactly, in an
  accumulator with 16 guard bits (48 bits for INT8 and INT16, 80 for INT32 and FIXED), so 65,536 products never overflow; then PARAM's
  shift and rounding apply, for VDOT and SAXPY (VFIR's PARAM is its tap count, so VFIR's sum has no shift and no
  rounding, ooap issue 49); then the sum is wrapped, or saturated with SAT, to the destination's format once, at the
  end. FIXED's sum is of the products shifted by 16 bits, so a sum of FixedMuls is C's loop of
  `sum += FixedMul(a, b)` wherever that loop doesn't wrap.
- **Divide:** truncated toward zero, as C. A divide by 0 gives the format's largest or smallest value by the
  dividend's sign (0 for 0), with DZ. The most negative ÷ −1 wraps to itself, or with SAT gives the largest, with
  OVF. FIXED is FixedDiv, with its answers below.
- **Conversions** (VCONV): between integer formats exact, a narrowing wrapping, or saturating with SAT and OVF;
  from a float to an integer as FST stores; from an integer to a float as FLD loads.
- **Scalar commands stay float.** FLD and FST load and store the integer formats as above, and FADD and the rest are
  float arithmetic. The scalar unit's exact integer work is FXMUL, FXDIV and FXRECIP.

**FixedDiv where id's code has none** (ooap issue 46, D1): id's FixedDiv has no answer for a = INT32_MIN with
b = 0, with 0 < b < 65,536, or with −65,536 ≤ b < 0. The card saturates toward the true quotient's sign, as id's own
overflow test answers every other a:

| a, b | Answer | Flag |
| --- | --- | --- |
| INT32_MIN, 0 < b < 65,536 | `$80000000` | OPERR |
| INT32_MIN, −65,536 ≤ b < 0 | `$7FFFFFFF` | OPERR |
| any a, b = 0 | id's answer by a's sign: `$80000000` for a < 0, `$7FFFFFFF` otherwise | DZ |
| every other a, b | id's answer, exactly (b = INT32_MIN included) | none |

So FXDIV, and VDIV on FIXED, set ERRCODE's OPERR and DZ, or a job's `E_OPERR` and `E_DZ`, in these cases. FXMUL and
FXRECIP set no flag.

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
| `$21` | FXDIV | OPBUF[0-3] = FixedDiv(OPBUF[0-3], OPBUF[4-7]); OPERR and DZ as "Integer arithmetic" says |
| `$22` | FXRECIP | OPBUF[0-3] = FixedRecip(OPBUF[0-3]) |
| `$30` | FTOA | TEXT = R[s]'s digits, as GW-BASIC's STR$ writes a single, NUL-terminated |
| `$31` | ATOF | R[d] = the number in TEXT, read as GW-BASIC's VAL reads it |

Any other operation sets BADOP. The fixed-point commands ignore REGSEL and FMT. PRECMD (`$10`) starts any of
these on OPBUF's last byte. The transcendentals' accuracy is
[the spec's section 6](../docs/spec.md#6-scalar-commands).

## The class's commands

Commands `$20`-`$22` and `$30` in the protocol's command ring, with the protocol's 4-byte header. A command the
firmware doesn't have (its feature bit clear) is answered `E_UNKNOWN`, as the protocol answers any.

### JOB (`$20`), LEN 44

The same record for a built-in operation and an overlay's (0.4: it was 24 bytes).

| Bytes | Name | What |
|---|---|---|
| +0 | OP | the job operation (below) |
| +1 | FLAGS | bit 1 ACC, accumulate into the scalar register; bit 2 COMPLEX, (re, im) pairs; bit 3 SAT, integers saturate rather than wrap; bit 4 UNSIGNED, the integer formats read unsigned; the rest 0 |
| +2 | WIDTHS | the element widths, two bits each: A's bits 1-0, B's 3-2, D's 5-4; 0 a slot (8 bytes), 1 four bytes, 2 two, 3 one; bits 7-6 0 |
| +3 | FMT | the elements' format, FMT's codes; VCONV, VFXRECIP, FTOA, ATOF and SYNC ignore it |
| +4-5 | COUNT | elements a row, 1-65,535 |
| +6-7 | ROWS | rows: 0 or 1 for one row, up to 65,535 |
| +8 | SCALAR | the scalar register *s*, 0-7 |
| +9 | MODES | the addressing modes, two bits each as WIDTHS: 0 linear, 1 circular, 2 bit-reversed; 3 is `E_BADJOB`; bits 7-6 0 |
| +10-11 | PARAM | the operation's own, 16 bits |
| +12-21 | A | A's operand (below) |
| +22-31 | B | B's |
| +32-41 | D | the result's |
| +42-43 | | reserved, 0 |

**An operand** is 10 bytes (`OOAP_JO_*`):

| Bytes | What |
|---|---|
| +0-1 | its handle; 0 for none |
| +2-4 | its first element, in elements from the handle's start |
| +5-6 | its stride, signed, in elements; 0 repeats one element |
| +7-9 | its row pitch, signed, in elements (in pairs or vectors, as the stride): where each row starts after the one before |

**Elements, rows and modes** (0.4):

- **An element** is its operand's width: a slot (8 bytes), or 4, 2 or 1 bytes. Element *i* of a handle is its bytes
  *i* × width on, so a handle of bytes is a byte array, and two 4-byte elements share a slot (the 0.3 PACKED
  layout). An element holds a value in FMT, at its start, loaded as FLD loads and stored as FST stores; a store
  writes only the format's bytes. A format wider than its operand's width is `E_BADJOB`. A pair (COMPLEX, and
  VATAN2's result, VCROSS's operands and FFTPASS's points) is two elements, re then im (x then y), and a stride
  and a pitch then count pairs (MAT4's vector is four, and they count vectors; ooap issue 59).
- **A row** is COUNT elements, each its stride from the last. A job of ROWS rows runs a row, then moves each operand
  to its row's start plus its pitch, ROWS times (each operand's own pitch, in the same step). With ROWS 0 or 1 the
  pitches are unused. So a transpose is a 2-D VCOPY with A's stride and pitch swapped.
- **A circular operand** wraps at its handle's end: the handle's whole length is the buffer, and each index (its
  first element too) is taken modulo the handle's length in elements. So it never runs past its handle. An
  operand that A's values index (VGATHER's B, VSCATTER's and VHIST's D) may not be circular (`E_BADJOB`; ooap issue
  46): an index outside its handle is OPERR, never wrapped.
- **A bit-reversed operand** (ooap issue 49) takes, for element index *i* of a row (0 to COUNT − 1), *i* with its
  low *b* bits reversed and the bits above them as they are, *b* PARAM's high byte (1-20), as an FFT's reorder
  wants: the element is the row's start (its first element, plus its pitch for each row before) plus that index
  times its stride. It reverses the element index, never the byte index. COUNT must be a multiple of 2^*b* on a
  bit-reversed operand, else the job is `E_BADJOB`, so its run is the same elements as a linear operand's. A
  bit-reversed operand is `E_BADJOB` on MATMUL, VPOLY and VFIR, whose PARAM is all 16 bits (*n*, the degree, the
  taps), and so is a bit-reversed operand whose run isn't COUNT elements (ooap issue 46): VGATHER's B (a table),
  FFTPASS's B (COUNT ÷ 2 twiddles), MAT4's B (a matrix of 16) and VBIQUAD's B (its five
  coefficients).

**Before it runs** the card checks, and on a failure replies at once with nothing written: an operation it doesn't
know, a reserved FLAGS, WIDTHS or MODES bit or +42-43 set, a mode 3 on an operand the operation uses, COUNT 0, ACC
or COMPLEX where the operation takes neither, SAT or UNSIGNED with a format they don't apply to (UNSIGNED takes
INT8, INT16 and INT32; SAT the integer formats and FIXED), *s* out of range for the operation, a format wider than
the width of an operand the operation uses, a format it can't take, or the operation's own arguments out of range
(docs/ref.md, "Jobs"), is `E_BADJOB` (an operand the operation doesn't use isn't checked: its mode and its width are
ignored); an operation whose routine isn't loaded is `E_NOUCODE`; a handle that doesn't exist is the protocol's
`E_HANDLE`; an operand's run outside its handle, any element of any row (a negative stride or pitch can reach before
its start), is the protocol's `E_RANGE`. For a built-in operation the refusals come in that order (docs/spec.md,
"Running a job"; ref/jobs.py): `E_BADJOB` first, then `E_NOUCODE`, `E_HANDLE` and `E_RANGE`. An overlay's operation
is checked `E_NOUCODE` first (below), since what its fields mean is the overlay's own.
**MATMUL's runs** (ooap issue 49) are its matrices', each by its own stride and pitch: A *m* rows of *n* elements,
B *n* rows of *p*, D *m* rows of *p* (ROWS *m*, PARAM *n*, COUNT *p*).

**PROPOSED** (ooap issue 46): COUNT × ROWS, the job's elements in all, is at most 65,535, so the REPLY's 2-byte
counts hold them; more is `E_BADJOB`. A 320 × 200 screen is 64,000.

**The arithmetic** is the format's: float on the MBF and IEEE formats, exact integer on INT8, INT16, INT32 and
FIXED ("Integer arithmetic"). **The mode:** CONTROL's ROUND and SINGLE as they are when the job starts (the plan's
question 9).

**A JOB waits while a class transfer is open** (0.3): the front end takes no JOB from the ring while a UCLOAD's
transfer is open, until its XFERDONE, so a job behind a UCLOAD sees the new overlay, and a job before it ran on the
old one. (The protocol holds a command back only if it opens a transfer or names the open transfer's handle; UCLOAD's
has no handle.) **A MEM_ transfer runs beside a job** (0.4) when they name different handles: nothing a host can see
changes but the time.

**An overlay's operation** (`$80-$BF`, 0.3) is a JOB like any other: the same record, the same ring and the same
REPLY. The fields the hardware uses keep their meaning, and the rest are the overlay's:

| Field | For an overlay's operation |
| --- | --- |
| A, B, D: handles, offsets, strides, pitches | the three address units, set as for any job; the overlay says what each holds |
| WIDTHS, MODES, ROWS | the address units' widths, modes and rows, as for any job |
| COUNT | the element counter, 1-65,535; the overlay says what an element is |
| PARAM's high byte | a bit-reversed unit's bits, when MODES names one; otherwise the overlay's |
| FLAGS, the rest of PARAM | the overlay's own |
| FMT | the overlay's meaning, but loaded into the format latch: 8 or more is `E_BADJOB` |
| SCALAR | the overlay's meaning, but it drives RSEL: more than 7 is `E_BADJOB` |
| +42-43, WIDTHS' and MODES' bits 7-6, a mode 3 | reserved, 0 (`E_BADJOB`) |

Before it runs the card checks, and on a failure replies at once with nothing written: the routine's entry named
(`E_NOUCODE`); +42-43, WIDTHS, MODES, COUNT, SCALAR, FMT, and a format wider than an operand's width (`E_BADJOB`);
each handle that isn't 0 existing (`E_HANDLE`); and each named operand's whole run, every row of COUNT elements from
its first by its stride, inside its handle (`E_RANGE`), as for a built-in job. An overlay steps each unit at most
COUNT elements a row by its stride; a unit it places by LDPTR (docs/microword.md) is held to its handle on every
access, and a stride of 0 makes its whole run its first element. A unit whose handle is 0 has no elements, so it
starts outside: a read through it gives 0 and a write is dropped, each with OPERR at that element, and no LDPTR
brings it inside.

**Exceptions** don't end a job (the plan's question 8): the element is saturated, flushed or wrapped as the
arithmetic's rules say, and the job runs on.

**The REPLY** comes when the job ends:

| Status | Meaning |
|---|---|
| 0 | done, no exception |
| `$40-$43` (`E_OVF`, `E_UNF`, `E_DZ`, `E_OPERR`) | done, every element written; the status is the lowest class (OVF, UNF, DZ, OPERR, in that order) that the first element with an exception raises, which may be other than the first it raises |
| `$44-$45`, or the protocol's | refused before it ran; nothing written |

| Results | What |
|---|---|
| +0-1 | the elements done, across rows: COUNT × ROWS (COUNT with one row) when it ran, 0 when it was refused |
| +2-3 | the first exception's element index across rows (0 is the first element, COUNT the next row's first), `$FFFF` (`OOAP_JR_NONE`) with none |

With QUIET, a job whose status is 0 sends no REPLY. **PROPOSED:** the REPLY's results are 4 bytes; a later version
may add the exceptions seen, ORed, at +4.

### PROG_DEF (`$21`) and PROG_FREE (`$22`) (0.4)

A **prepared program** is a list of up to 64 steps (`OOAP_PROG_STEPS`) that the direct mode runs with one store to
DRUN ("The direct mode"). There are up to 31, numbered 1-31.

**PROG_DEF**, LEN 4 + its steps, at most 252:

| Bytes | What |
| --- | --- |
| +0 | the program, 1-31 |
| +1 | its input register, 0-15: where DWPTR is put at the program's end |
| +2 | its output register, 0-15, or `$FF` (`OOAP_PD_NOOUT`) for none: where DRPTR is put at the program's end |
| +3 | bit 0 AUTO (`OOAP_PD_AUTO`): run when DIN has filled VL lanes of the input register; bit 1 APPEND (`OOAP_PD_APPEND`): add these steps to the program already defined; bits 2-7 reserved, 0 |
| +4… | the steps |

- **Each step** is a tag byte, then its body: tag 1 (`OOAP_PS_DOP`) a DOP instruction (4 bytes), tag 2
  (`OOAP_PS_JOB`) a JOB record (44 bytes), built-in or an overlay's. So one record holds up to 5 jobs or 49
  instructions, or a mix within its 248 bytes of steps; a longer program is built from several records with
  APPEND.
- **The vector registers in a JOB step:** the reserved handle `$FFFF` (`OOAP_VREG_HANDLE`) is the vector registers,
  register *n* its bytes 64*n* to 64*n* + 63, so a step's operand may name them. Only a program's step may name it: a
  JOB in the ring that names `$FFFF` is `E_HANDLE`, and MEM_ALLOC refuses the name (`E_HANDLE`, as a name in use).
- **The checks:** each step is checked once, at its PROG_DEF, as it would be at its run (a JOB step as JOB is; a DOP
  step as DOP is), and the first failure is the REPLY's status, with nothing defined. A run then re-checks only that
  the step's handles still exist, which MEM_FREE's refusal makes sure of, and an overlay's step its routine (below).
- **An overlay's step** (ooap issue 49), a JOB step whose operation is `$80-$BF`, is checked at PROG_DEF as a JOB
  is, so with no overlay loaded it is `E_NOUCODE`. PROG_DEF waits while a class transfer is open, as JOB does, so a
  PROG_DEF behind a UCLOAD is checked against the new overlay. At a run the step waits for a UCLOAD under way to
  end, as a JOB does; if its routine isn't loaded then (bank 1 left empty), the step is refused with nothing
  written, DERR `E_NOUCODE`.
- **An overlay's step after another overlay is loaded** (ooap issue 46): the card keeps no record of which overlay a
  program was defined against. At a run the step's operation number is looked up in the overlay loaded then, and if
  that overlay has a routine for it, the routine runs on the step's fields, whatever it does. The address units are
  bounded to the step's handles, checked at PROG_DEF, so the card is safe; what the step means is the host's to
  keep. A host that loads a different overlay defines again the programs that name its operations.
- **AUTO** (ooap issue 49): the program runs when DIN has filled VL lanes of its input register at the lane width *w*
  (in bytes) of its first DOP step: the DIN write of the register's byte VL × *w* − 1, VL as it is at that write,
  issues it as a DRUN would. When VL × *w* is past 64 no write fills it. AUTO never fires while DSEEK is on, since
  DIN writes go to the seek's handle then. A PROG_DEF that leaves an AUTO program with no DOP step is `E_PARAM`, and
  so is AUTO on a program whose input register another defined program's AUTO already takes.
- **AUTO on an APPEND record is ignored** (ooap issue 46): a program's AUTO, and its input and output registers,
  are those of the record that defined it, without APPEND. An APPEND record's +1, +2 and AUTO bit change nothing, and
  aren't checked beyond their ranges.
- **PROG_DEF waits for a run under way to end** (ooap issue 49), as PROG_FREE does.
- **Refused with the protocol's `E_PARAM`, nothing defined:** a program number 0 or past 31; a register past 15
  (but +2's `$FF`); a reserved bit set; an unknown tag; a step cut off by LEN; APPEND to a program not defined; more
  than 64 steps in all; AUTO as above.
- **A refused PROG_DEF changes nothing** (ooap issue 49): a program of that number, one an APPEND was adding to
  included, is as it was before it.
- **Without APPEND** a PROG_DEF replaces any program of that number.
- **MEM_FREE of a handle a defined program names** is refused with the protocol's `E_BUSY`; the program keeps it.

**PROG_FREE**, LEN 2:

| Bytes | What |
| --- | --- |
| +0 | the program, 1-31, or 0 for all |
| +1 | bit 0 CLEAR (`OOAP_PF_CLEAR`): clear the vector registers to 0 too, and reset the direct mode (DWPTR and DRPTR at V0's byte 0, DSEEK off, VL 16, DCTL 0, DSTAT, DERR and DELEM 0), for OODOS's `AP_CLOSE`; bits 1-7 reserved, 0 |

A program number past 31 or a reserved bit is `E_PARAM`. Freeing a program not defined is no error. PROG_FREE waits
for a run under way to end.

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

JOB's OP, and DOP's (0.4, renumbered in place where it helps). "A", "B" and "D" are the operands' elements in turn;
R[s] is SCALAR's register. With ACC, a result that would go to D is also added into R[s] (but SAXPY's, below); with
COMPLEX, an element is a (re, im) pair of the format's size. Every element-wise operation is typed by FMT ("Integer
arithmetic") and takes SAT where integer. "L" marks those the lane unit runs on the integer formats and FIXED, a
slot at a time (docs/spec.md, section 7); on the float formats they run in the slices, as every operation not marked
does.

| OP | Name | L | What |
| --- | --- | :-: | --- |
| `$01` | VCOPY | L | D = A; with A's stride and pitch swapped, a transpose |
| `$02` | VFILL | L | D = R[s] |
| `$03` | VCONV | | D = A, converted: PARAM's low nibble A's format, its high nibble D's (PROPOSED); an integer narrowing wraps, or saturates with SAT |
| `$04` | VLD | | DOP only: a register from DSEEK's handle and offset ("The direct mode") |
| `$05` | VST | | DOP only: a register to DSEEK's handle and offset |
| `$06` | VSHUF | | DOP only: each lane of the destination the lane of the first source that the second source's lane names |
| `$07` | VLUT | | DOP only: each lane's low 4 bits index a 16-entry table, the second source's first 16 lanes |
| `$10` | VADD | L | D = A + B |
| `$11` | VSUB | L | D = A − B |
| `$12` | VMUL | L | D = A × B; on FIXED, FixedMul |
| `$13` | VDIV | | D = A ÷ B; on FIXED, FixedDiv |
| `$14` | VSCALE | L | D = R[s] × A |
| `$15` | SAXPY | L | D = R[s] × A + B; with ACC, on the integer formats, the fused multiply-accumulate ("Integer arithmetic"): R[s] × A exact, shifted, plus B, held to the format once, and R[s] not changed; ACC on a float format is `E_BADJOB` |
| `$16` | VLERP | L | D = A + R[s] × (B − A) |
| `$17` | VCLAMP | L | D = A clamped to R[s] and R[s+1] |
| `$18` | VFXRECIP | | D = FixedRecip(A) |
| `$19` | VABS | L | D = \|A\| |
| `$1A` | VNEG | L | D = −A |
| `$1B` | VMIN2 | L | D = the smaller of A and B |
| `$1C` | VMAX2 | L | D = the larger of A and B |
| `$1D` | VAVG | L | D = (A + B) ÷ 2 |
| `$20` | VSUM | L | R[s] = the sum of A, in element order (lane by lane, then across the lanes, on the integer formats) |
| `$21` | VDOT | L | R[s] = the sum of A × B, in element order, as VSUM |
| `$22` | VMAX | L | R[s] = the largest A, R[s+1] its index (the first, on a tie) |
| `$23` | VMIN | L | R[s] = the smallest A, R[s+1] its index (the first, on a tie) |
| `$24` | VGATHER | | D = T[A]: A holds indices, T is the table at B, on any width (palettes and colormaps) |
| `$25` | VSCATTER | | D[A] = B: A holds indices into D, B the values |
| `$26` | VSCAN | | D = the running sum of A, across the whole job (not per row); on the integer formats the sum is wrapped, or saturated with SAT, at each element, and the next adds to that |
| `$27` | VHIST | | D[A] += 1, or with ACC D[A] += B |
| `$28` | VCMP | L | D = −1, 0 or 1 as A is less than, equal to or greater than B (on FIXED −1.0, 0 or 1.0, raw ±65,536); with PARAM 1-4, a mask (−1 or 0, all ones on FIXED too) for <, ≤, =, ≠ |
| `$29` | VSEL | L | D = A where the mask at B is set, else R[s] |
| `$2A` | VCOMPRESS | | D = the A whose mask at B is set, in order; their count to R[s] |
| `$2B` | VEXPAND | | the D whose mask at B is set take A's elements in order |
| `$2C` | VCOUNT | | R[s] = the set elements of the mask at A |
| `$30-$34` | VSQRT, VSIN, VCOS, VEXP, VLN | | D = f(A) |
| `$35` | VATAN2 | | D = atan2(A, B) and the magnitude: each D is an (angle, magnitude) pair, laid out as COMPLEX lays out a pair (PROPOSED) |
| `$38` | VSHL | L | the integer formats only: D = A shifted left, by PARAM, or by B where B's handle isn't 0 |
| `$39` | VSAR | L | D = A shifted right, arithmetic, as VSHL |
| `$3A` | VSHR | L | D = A shifted right, logical, as VSHL |
| `$3B-$3D` | VAND, VOR, VXOR | L | the integer formats only: D = A AND, OR or XOR B |
| `$40` | VPOLY | | D = the polynomial of A whose coefficients are at B, highest first, degree PARAM (Horner's rule) |
| `$41` | VRAMP | L | D = R[s] + i × R[s+1], i the element's index; exact on the integer formats |
| `$42` | VFIR | | D = A filtered by PARAM taps at B, the correlation form: D[k] = Σ over *t* = 0 to PARAM − 1 of B[t] × A[k+t] (all 16 bits of PARAM; no shift); A may be circular |
| `$43` | VBIQUAD | | D = A through a biquad section: five coefficients at B, its state in R[s] to R[s+3] |
| `$44` | VCROSS | | D = −1, 0 or 1 (on FIXED −1.0, 0 or 1.0), the sign of the exact 2-D cross product of A's and B's (x, y) pairs |
| `$45` | VRAND | L | D = xorshift random numbers, seeded from R[s] and the seed written back to it, exactly, all 32 bits, whatever SINGLE says; a seed of 0 stays 0 |
| `$50` | MATMUL | | D (m × p) = A (m × n) × B (n × p), row-major: ROWS is m, PARAM n, COUNT p; each matrix's rows its pitch apart |
| `$51` | MAT4 | | D = the 4 × 4 matrix at B times each 4-vector of A |
| `$52` | VSORT | | D = A's indices in the order of A's keys, stable (an argsort); later (ooap issue 46's last step) |
| `$60` | FFTPASS | | one radix-2 butterfly pass over the complex data at A, the twiddles at B, the pass PARAM |
| `$61` | BITREV | | the FFT's bit-reversed reorder of A into D; a bit-reversed operand does it as any job loads |
| `$70` | FTOA | | R[s]'s digits as text at D, as FTOA writes TEXT |
| `$71` | ATOF | | R[s] = the number in the text at A |
| `$7F` | SYNC | | nothing: a marker in the ring |
| `$80-$BF` | | | an overlay's own operations, defined by the overlay, not by this contract |

Any other number is `E_BADJOB`, and so are VLD, VST, VSHUF and VLUT in a JOB. VFXMUL and VFXDIV (0.3's `$18` and
`$19`) are gone: VMUL and VDIV on FIXED do their work. Each operation's steps, element by element, which operations
take ACC, COMPLEX, SAT and UNSIGNED, and their own arguments' checks (FFTPASS's COUNT a power of 2 and PARAM below
its log, FTOA's and ATOF's COUNT 1, VGATHER's, VSCATTER's and VHIST's PARAM their indices' format) are
[docs/ref.md, "Jobs"](../docs/ref.md#jobs-ap7-2026-12-18) (AP7, decided 2026-12-18); the job vectors are contract
(c)'s. The operations new at 0.4, and the typed integers, are written there, and in the vectors, with the reference
model (ooap issue 46's step 5).

## The direct mode (0.4)

The direct mode is the card's SIMD mode (ooap issue 25): instructions issued from the card's own registers, on
sixteen vector registers on the chip, with no ring and no system call. It runs beside the ring: a SIMD instruction
needs neither the slices nor the ring. How it shares the card is [the spec, section 7](../docs/spec.md#7-jobs-and-overlays).

- **The vector registers, V0-V15,** 64 bytes each (`OOAP_VREG_SIZE`): 64 bytes, 32 halfwords or 16 words. They
  aren't in vector memory. **VL** (`$6F`) is how many lanes an instruction works on, 1-64, at its width; an
  instruction whose VL lanes don't fit a register at its width is `E_BADJOB`, as a VL write outside 1-64 is `E_PARAM`
  (DERR, below), VL unchanged.
- **DIN** (`$60-$61`): each write of a byte goes to DWPTR's byte of DWPTR's register, which then steps by one, to
  the register's last byte at most ("What goes wrong"); so a 16-bit store writes the next two bytes. After a DSEEK,
  DIN writes go to the seek's handle at its offset, which steps the same way; a write past the handle's end is
  dropped (ERR, DERR `E_RANGE`).
- **DSEEK's life** (ooap issue 49): a seek holds from its write through the next issue's run, so that run's VLD and
  VST use it, and goes off when that run ends, a lone DOP's or a program's. DIN writes step its offset; VLD and VST
  don't, so each VLD or VST in a program uses the offset as the seek left it.
- **A seek is taken at the write of DSEEK's last byte, +4** (ooap issue 71): writing +0-3 alone changes nothing
  yet, so a host turns a seek off by writing handle 0 and then +4. It is checked then: the handle must be one the
  card has (not `$FFFF`, which only a program's JOB step names) and the offset inside it, less than its size; an
  offset equal to the size is past its end. **DSEEK reads back its five bytes as last written,** not the offset as
  DIN's writes have stepped it: a host knows where DIN writes by counting its own writes, as for DWPTR. When the seek
  goes off at a run's end, or at a reset, DSEEK reads 0.
- **The seek names its handle, and each use checks it again** (ooap issue 71): a DIN write, VLD, VST or VGATHER
  whose seek's handle is gone is `E_HANDLE`, and one whose offset is no longer inside it (the handle freed and
  allocated again smaller) is `E_RANGE`, each with nothing moved.
- **DWIN** (`$30-$3F`): 16 bytes of DRPTR's register from DRPTR's byte on; past the register's last byte it reads
  `$FF`. **Reading it has no side effect**, as for every register here: the host moves the window by writing
  DRPTR.
- **DOP** (`$68-$6B`): one SIMD instruction. Writing `$6B`, its last byte, issues it, with BUSY set in the same cycle:

  | Byte | What |
  | --- | --- |
  | +0 | the operation: an L operation of "Job operations", lane by lane, or VLD, VST, VSHUF, VLUT or VGATHER |
  | +1 | bits 1-0 the lane width (0 8 bits, 1 16, 2 32; 3 is `E_BADJOB`); bit 2 SAT; bit 3 UNSIGNED; bit 4 CONST, the second source is the constant in +3; bit 5 FIXED, 32-bit lanes are FIXED (VMUL is FixedMul); bits 7-6 0. FIXED on lanes narrower than 32 bits, or with UNSIGNED, is `E_BADJOB` (ooap issue 46), as JOB's UNSIGNED on FIXED is |
  | +2 | the destination register (high nibble) and the first source (low nibble) |
  | +3 | the second source (low nibble), or the constant with CONST |

  Lanes are typed as a job's elements are: INT8, INT16 or INT32 by the width, or FIXED with bit 5, by "Integer
  arithmetic"'s rules. An operation's B is the second source, or the constant in every lane; what a job's form
  takes from R[s] (VFILL, VSCALE) is the constant, or the second source's lane 0. **The constant** (ooap issue 49)
  is +3's byte sign-extended to the lane width, or zero-extended with UNSIGNED; on FIXED lanes it is that integer
  in 16.16, the byte sign-extended and then shifted left 16 bits (+3 = 2 is 2.0, `$00020000`). A reduction (VSUM,
  VDOT, VMAX, VMIN) writes the destination's lane 0, and VMAX's and VMIN's index lane 1. VLD loads VL lanes into the
  destination, and VST stores the first source's, at DSEEK's handle and offset: one whose VL lanes don't fit inside
  the handle from that offset is refused (ERR, DERR `E_RANGE`) and moves nothing. VGATHER loads each destination
  lane from the table at DSEEK's handle and offset, by the index in the first source's lane: entry *i* is the lane's
  width of bytes at the offset + *i* × the width, and an index whose entry isn't wholly inside the handle (negative,
  or past its end) reads 0 for that lane and raises OPERR, as a bounded address unit does. **VLD, VST and VGATHER
  with no seek on** are refused, `E_HANDLE` (ooap issue 71), and move nothing. **VSHUF** takes each lane's index
  from the second source's lane as unsigned at the lane width; an index past the register's last lane at that width
  (64 / *w*, *w* the width in bytes) gives 0 for that lane, with no exception. **Open** (ooap issues 46 and 49):
  where SAXPY, VLERP, VCLAMP and VSEL, which take three inputs, find their third, and where VRAMP and VRAND find R[s]
  and R[s+1] (and VRAND writes its seed back); until it is settled they are `E_BADJOB` in a DOP.
- **DRUN** (`$6C`): writing *n* runs prepared program *n* (PROG_DEF), BUSY set in the same cycle. A program whose AUTO
  bit is set also runs when DIN's write fills VL lanes of its input register (PROG_DEF's AUTO). A program's JOB
  steps wait for a ring job under way to end; its DOP steps don't.
- **At a program's end** DWPTR is put at its input register's byte 0, DRPTR at its output register's byte 0 (if it
  has one), and DSEEK off, as at a lone DOP's end.
- **A lone DOP is a run of one step** (ooap issue 71). At its write, `$6B`, only its operation and bits are
  checked (the table's `E_BADJOB` row, below); what hangs on VL and DSEEK (VL lanes fitting a register, VLD's, VST's
  and VGATHER's seek and range) is checked at its run, as a program's step is, so the issue is made and the run ends
  at that step as the table's last row says, DPSTEP `$FF`. A host tells the two apart by DONE (below).
- **A refused issue** (ooap issue 71): a DOP or DRUN refused at its write is an issue that runs nothing. It clears
  DONE, ERR, the class, DERR, DELEM and DPSTEP as any issue does, then sets ERR and DERR its code; BUSY isn't set
  and DONE stays clear. So a host always sees why a DOP or DRUN was refused, whatever came before, and tells a
  refusal at the write (ERR with DONE clear) from a run's end (DONE set). Nothing else changes: the registers, the
  pointers, VL, and DSEEK, which stays on for the next issue.
- **CONTROL's RUN clear** (ooap issue 71) halts the microcode sequencer, not the lane unit. A direct run's DOP steps
  go on; a JOB step, built-in or an overlay's, is a routine on the sequencer, so it doesn't start, or stops where it
  is, until RUN is set again (CONTROL's STEP runs it a microcycle at a time). BUSY holds meanwhile.
- **Times** (ooap issue 71): the contract promises no direct instruction's or step's length, and a host waits on
  BUSY or DONE. The spec's section 7 gives the estimates; they are reported, and no test checks them.

**DSTAT** (`$6D`), DERR, DELEM and DPSTEP:

| Bit | Name | Meaning |
|---|---|---|
| 7 | BUSY (`OOAP_DS_BUSY`) | an instruction or a program runs; set in the same bus cycle as the write that issues |
| 6 | DONE | the last one finished |
| 5 | ERR | DERR isn't 0: the last one, or a refused write since, had an error or an exception |
| 4 | IRQ | set by DONE or ERR, cleared by DCTL's IACK; while it and DCTL's IEN are both set, the card interrupts and DP_ISR's OWN is set |
| 3-0 | the class (`OOAP_DS_CLASS`) | the first exception's, as ERRCODE's bit: OVF 1, UNF 2, DZ 4, OPERR 8; 0 for none |

- **DERR** is the status a REPLY would have had: 0, an exception's `E_OVF`-`E_OPERR`, or a refusal's code.
- **DELEM** is the first exception's lane, or a JOB step's element; **DPSTEP** the step of the program that had it.
- An issue (DOP's `$6B`, DRUN, an AUTO start), refused or not, clears DONE, ERR, the class, DERR, DELEM and DPSTEP.
- **The first error wins** (ooap issue 49): DERR keeps the first status set since the last issue, and a later one
  doesn't replace it. A refused write during a run sets ERR and DERR (`E_BUSY`) at once; the run's own status is set
  at its end, with DONE, and goes in DERR only if DERR is still 0. DSTAT's class, DELEM and DPSTEP keep the run's
  first exception whatever DERR holds.
- **A step refused at its run** (ooap issue 71) sets DERR its code at that step, if DERR is still 0, so its code
  comes before the run's own status, an earlier step's exception, which DERR then doesn't take. DPSTEP names the
  refused step only when no step before it had an exception: with one, the class, DELEM and DPSTEP keep that first
  exception, as above, so the three always describe one event.
- **An IRQ with BUSY set is a refused write** (ooap issues 44 and 49): the run's DONE follows and sets IRQ again. So
  a host that takes the interrupt (DCTL's IEN) reads DERR and writes IACK once BUSY clears, not at the first IRQ.

**What goes wrong, and what the card does:**

| Case | What happens |
| --- | --- |
| A write to any direct register but DCTL while BUSY | ignored; ERR set, DERR the protocol's `E_BUSY`; the run goes on. A write to a register that is read-only (DWIN, DSTAT, DERR, DELEM, DPSTEP) or kept (`$62-$63`, `$79-$7A`) isn't one: it is ignored, BUSY or not, with no error (ooap issue 71) |
| DIN past a register's last byte | the write is dropped; ERR, DERR `E_RANGE`; DWPTR stays at the end: after the write of byte 63 it reads byte 63, and each DIN write after it is dropped this way until DWPTR is written or a program's end moves it. **DWPTR reads 63 both before and after byte 63 is written** (ooap issue 46): the pointer is 6 bits and doesn't carry. A host knows a register is full by counting its own writes (64 from byte 0); one past it is DERR `E_RANGE` |
| DWPTR or DRPTR written with a byte past 63 (+0) or a register past 15 (+1) | refused; ERR, DERR the protocol's `E_PARAM`; that byte unchanged. Each byte is taken at its own write (ooap issue 71), so in a 16-bit store a good +0 stands when +1 is refused |
| DSEEK naming a handle the card doesn't have (`$FFFF` included), or an offset at or past its end | refused at the seek's +4; ERR, DERR the protocol's `E_HANDLE` or `E_RANGE`; DIN writes are dropped until a good seek or the next issue's run ends, with no error of their own (the seek's was the first) |
| DIN, after a good DSEEK, past the seek's handle's end | the write is dropped; ERR, DERR `E_RANGE` |
| VLD, VST or VGATHER with no seek on, or whose seek's handle is gone | refused at its run; ERR, DERR the protocol's `E_HANDLE`; nothing moved (ooap issue 71) |
| VLD or VST whose VL lanes don't fit inside DSEEK's handle from its offset, or VGATHER whose seek's offset is no longer inside its handle | refused at its run; ERR, DERR `E_RANGE`; nothing moved |
| VGATHER with an index whose entry isn't wholly inside DSEEK's handle from its offset | that lane reads 0 and the instruction runs on; OPERR, the first kept in DSTAT and DELEM |
| DRUN of a program not defined, or DOP with an unknown operation or bad bits | refused at the write, an issue that runs nothing ("A refused issue"); ERR, DERR `E_BADJOB`, DONE clear; nothing else changes |
| An exception inside a run (OVF and the rest) | the run goes on, as a job does; the first is kept in DSTAT, DELEM and DPSTEP |
| A program's step refused at its run (an overlay step's `E_NOUCODE`, a VLD's, VST's or VGATHER's `E_HANDLE` or `E_RANGE`, a DOP step whose VL lanes don't fit, `E_BADJOB`), or a lone DOP's (ooap issues 46 and 71) | the run ends at that step: nothing of the step is written and the steps after it don't run; ERR, DERR its code (the first error still wins), DPSTEP the step unless an earlier step had an exception ("A step refused at its run"), `$FF` for a lone DOP; then DONE, and DWPTR, DRPTR and DSEEK as at any program's end. What the steps before it wrote stays |

**The resets:**

| Event | A run under way | The vector registers | The prepared programs | DWPTR, DRPTR, DSEEK, VL, DCTL, DSTAT |
| --- | --- | --- | --- | --- |
| CONTROL's RESET (the scalar unit's) | goes on | kept | kept | kept |
| STOP (the protocol's `$02`) | stops between steps; DONE and ERR, DERR the protocol's `E_ABORTED` | kept | kept | reset |
| DP_CTRL's RESET, /RESET | stops at once; DONE and ERR, DERR `E_ABORTED` | kept, as vector memory is | kept, as handles are | reset |
| FREEALL | stops as at STOP, so a JOB step under way ends first; then every program freed, then the registers cleared, then every handle (so no `E_BUSY`); FREEALL's REPLY comes after all of it | cleared to 0 | all freed | reset |
| FWRESTART, power-on | gone | cleared to 0 | all freed | reset, DSTAT 0 |
| MEM_FREE of a handle a program names | not touched | – | the program keeps it; MEM_FREE answers `E_BUSY` | – |
| OODOS's `AP_CLOSE` (PROG_FREE of all, with CLEAR) | OODOS waits for BUSY to clear | cleared to 0 | all freed | reset, DSTAT, DERR and DELEM 0 |

"Reset" is DWPTR and DRPTR at V0's byte 0, DSEEK off, VL 16 (`OOAP_VL_INIT`) and DCTL 0, DSTAT's DONE, IRQ, the class
and DERR as the row says.

**Order:** within the direct mode, each instruction sees every DIN write and every instruction before it. Between
the paths, a direct instruction sees a ring command's effects only once that command has finished: a program that
loads a level through the ring waits for its XFERDONE before its first question. A DSEEK write lands while a ring
job runs, without stopping it. Nothing else is promised.

**One set per card.** The card can't tell its users apart: OODOS's `AP_DIRECT` gives the direct registers to one
program until its `AP_CLOSE`, which waits for BUSY to clear and sends PROG_FREE of all with CLEAR (oodos issue
272), so the next holder sees nothing of the last one's: no programs, the registers 0 and the direct mode reset; a program's threads take turns, one question at a time.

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

- **0.4 (2026-12-30, ooap issue 46), decided by the owner, changed in place** (no OO-AP has shipped, so nothing keeps
  0.3, and no feature bit tells the two apart): JOB's record is 44 bytes, for built-in and overlay operations alike:
  per operand a handle, a 24-bit offset, a 16-bit stride and a 24-bit row pitch; ROWS; WIDTHS (1, 2, 4 or 8-byte
  elements) in place of PACKED and the offsets' half bit; MODES (linear, circular, bit-reversed); a 16-bit PARAM;
  FLAGS' SAT and UNSIGNED. The format decides the arithmetic: the integer formats and FIXED are exact integers, with
  "Integer arithmetic"'s rules. FixedDiv's answers where id's code has none, with OPERR and DZ (D1), so FXDIV now
  sets flags. The job operations renumbered where it helps, VFXMUL and VFXDIV gone (VMUL and VDIV on FIXED), and
  the new ones added. PRECMD at `$10`. The direct mode: its registers at `$30-$3F` and `$60-$78`, the vector
  registers, DOP, its errors and its resets; PROG_DEF (`$21`) and PROG_FREE (`$22`); the reserved handle `$FFFF`;
  MEM_FREE of a handle a program names is `E_BUSY`. A MEM_ transfer runs beside a job. DP_MEMSIZE 16, 1 MB.
  **PROPOSED:** a job's COUNT × ROWS at most 65,535.
- **0.4, five rules settled in step 5 (ooap issue 46; the owner, 2026-12-30: "as recommended"), in place:** DWPTR reads 63
  before and after byte 63 is written, and a host counts its writes; a program's run ends at a step refused at its
  run, DERR and DPSTEP naming it; an overlay's step runs whatever the overlay loaded at the run has for its number,
  the host's to define again after another UCLOAD; AUTO, and the registers, on an APPEND record are ignored;
  UNSIGNED with FIXED in a DOP is `E_BADJOB`.
- **0.4, the address units' modes (ooap issue 46; the owner, 2026-12-30: "yes and yes"), in place:** a circular
  operand that A's indices index (VGATHER's B, VSCATTER's and VHIST's D) is `E_BADJOB`.
- **0.4, the float routines' follow-ups (ooap issue 62; the owner, 2026-12-30), in place:** a 32-bit register used
  under SINGLE is undefined; FMT 16 and up sets BADOP on a load or a store, as 8-15 do (the front end had taken
  FMT's low 4 bits).
- **0.4, the direct mode's open questions (ooap issue 71; the owner, 2026-12-30), in place:** a seek taken at
  DSEEK's +4, checked at each use and read back as written; VLD, VST and VGATHER with no seek on `E_HANDLE`;
  VGATHER's table at the seek's offset; VSHUF's index past the register 0; a lone DOP's checks at its write and at
  its run; a refused DOP or DRUN an issue that runs nothing; a step refused at its run and DPSTEP; DWPTR's and
  DRPTR's bytes each taken at its write; read-only and kept registers ignored with no error; DONE at STOP and the
  resets, and FREEALL after a JOB step; CONTROL's RUN and a direct run; no times promised.
- **0.4, the rules left unclear (ooap issue 49), decided by the owner, in place:** when AUTO fires and its
  `E_PARAM`s; a bit-reversed operand reverses the element index, COUNT a multiple of 2^*b*, and not on MATMUL, VPOLY
  or VFIR; VFIR's sum has no shift; DOP's constant, and VRAMP and VRAND open in a DOP; DSEEK's life, VLD and VST not
  stepping it; the first error wins in DERR, and an IRQ with BUSY set is a refused write; DWPTR and DRPTR out of
  range are `E_PARAM`, and DWPTR after the last byte; an overlay's step, PROG_DEF waiting for a run, a refused
  PROG_DEF changing nothing; `E_RANGE` is outside the handle, and MATMUL's runs.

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
