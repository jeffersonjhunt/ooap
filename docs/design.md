# OO-AP Array Processor — Design Document

> **Ported from oo-1 v1.0.1 on 2026-12-02** as the OO-2's starting point. It describes the OO-1 until the
> OO-2's spec rewrites it; where it differs from [the kickoff](../kickoff.md), the kickoff stands.
>
> **The OO-2's spec, batch 5 (2026-12-02, decided by the owner's dispositions the same day; the kickoff's 17 and batch 3's
> dispositions decided its outline):** on the OO-2 the OO-AP takes the device protocol, and
> [design.md, "The OO-AP"](../design.md#the-oo-ap) is its host interface: module 5 at `$F85000`, ID byte `$51`,
> DP_CLASS 4, DP_DEVICE `$0051`; the scalar registers kept at their offsets in the block's first 128 bytes; jobs as
> the JOB command in the protocol's command ring; vector memory named by handles; HOSTIN and HOSTOUT replaced by
> MEM_WRITE and MEM_READ; the resident microcode the protocol's firmware, an overlay loaded by the UCLOAD command;
> no memory range in the top megabyte; no use of BR0-BR2. The parts of this document marked **OO-2 (batch 5)** say
> so where they stand; the rest (the datapath, the microcode, the formats, the job operations, the game work) is
> unchanged, and the OO-1's host interface below is kept as the card's first design.

Nov 12, 2026 · @Jefferson · Status: Draft for review · exported from the Claude doc; the emulator spec is [ooap-emulator-spec.md](ooap-emulator-spec.md)

Revised 2026-11-27: the OO-1's GW-BASIC is a translation of Microsoft's GW-BASIC, so its floats are 4-byte and 8-byte MBF, not the 5-byte MBF40 this document first assumed. MBF32 and MBF64 are now load/store formats, CONTROL bit 7 is single-precision mode, the 5-byte slot-pack mode is dropped, and GW-BASIC doubles are an open question.

Revised 2026-11-27 for the new bus ([hw/design.md, "The new bus"](../design.md#the-new-bus-memory-by-address-dma-by-module-id-one-backplane); the owner's decisions in [hw/roadmap.md](https://github.com/jeffersonjhunt/oo-1/blob/v1.0.1/hw/roadmap.md#decided-and-still-open)): OO-AP is a normal card, module ID 5, in a backplane slot or on the expansion bus (BR0–BR2), not ROM B through the Game Cart edge. Its DMA is by module ID on channel 4, which the DMA spec gives it ([hw/oodos.md, the DMA campaign's decisions](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-dma-campaigns-decisions), open question 6), through the transfer framework, with WIDE words on VDATA, not DRQ3 and /DACK3. A slow path pulls /WAIT; the design clock is 8.18 MHz ([hw/clock-8mhz.md](../clock-8mhz.md)); there is no +24 V. Vector memory leaves ROM B's flash blocks for a range of its own in the 24-bit map. The datapath, the microcode, the formats, the jobs, the register offsets and the game work are unchanged.

Revised 2026-11-27 for the owner's answers ("recommendations as listed"): vector memory at `$E40000`–`$E7FFFF`; under OODOS a window onto it that the `ooap` library maps, under a contract like OOLIB's W1 contract, designed with the library after 1.0; wait states by /WAIT; no option ROM on the bus; the FPGA card in a slot if one is free, the discrete build on the expansion bus with its own supply ([Open questions](#open-questions-and-decisions-for-review)).

## Overview and goals

OO-AP is a microcoded floating-point array processor card for the OO-1 (6502) and OO-2 (65816), modelled on 1970s attached array processors and bit-slice FPUs. It is built three times from one microcode source: a C++ emulator (a device in the OO-1 emulator, native and WASM), then an FPGA card, then a discrete-logic card.

**Goals**

- Load and store the OO-1 GW-BASIC's own formats, 4-byte MBF singles and 8-byte MBF doubles, plus the 5-byte MBF40 of the 6502 Microsoft BASICs, so values cross with no conversion. Inside, every value is a 40-bit mantissa.
- Two modes: low-latency scalar commands (one operation per command, used like an FPU) and queued vector jobs (SAXPY, dot product, FFT passes, matrix multiply) that run from on-card memory.
- One host interface and one software API for both machines. The OO-2 gets faster transfers, not a different card.
- A datapath shaped like period hardware (bit-slice ALU, sequencer, pipeline register, microcode store), so every module in the FPGA has a direct discrete equivalent.
- One microcode binary and one test-vector suite shared by the emulator, the FPGA and the discrete card.

**Non-goals**

- Full IEEE 754 compliance. IEEE single is supported as a load/store format only.
- Double-precision arithmetic in v1. MBF64 values load and store, but are worked at 32 bits; full doubles are an open question.
- Driving the card from a 68k or x86 host, or matching any existing FPU's instruction set.
- Being a general-purpose CPU. The microsequencer runs math routines, not user programs.

## Historical model

OO-AP borrows its overall structure from attached array processors and its internals from 1970s–80s bit-slice FPU design.

- **Attached array processors** (for example the FPS AP-120B, 1976) hung off a minicomputer. The host loaded data into the processor's own memory, posted a job, and fielded an interrupt when it finished. Wide horizontal microcode drove separate arithmetic units in parallel. OO-AP takes from them the vector memory, the job queue and the host/coprocessor split.
- **Bit-slice FPUs** built the arithmetic from 4-bit ALU slices (Am2901/Am2903), a microsequencer (Am2910), a pipeline register on the microword, PROM microcode and lookup tables for multiply and seeds. OO-AP takes from them the Am2901-style mantissa and exponent slices, the Am2910-style sequencer and the pipelined microword.
- **Calculator and FPU algorithms:** shift-and-add CORDIC (HP-35 style) for trig, exp and log; Newton–Raphson for divide and square root; table-driven partial-product multiply.

Reference: Mick & Brick, *Bit-Slice Microprocessor Design* (1980), for microword design, sequencer use and pipeline timing.

## System architecture

OO-AP is a control section (sequencer, control store, pipeline register) driving a datapath built around two buses. Sources feed the D bus, the slices compute, and results leave on the Y bus.

```
One microword drives every unit; data moves on two buses

+----------------+    +-------------------+    +---------------+    +-------------------+
| Host interface |--->| Sequencer         |--->| Control store |--->| Pipeline register |
| OO-1/OO-2 bus  |    | Am2910 + map RAM  |    | 8K x 72 SRAM  |    | 72-bit microword  |
| register window|    +-------------------+    +---------------+    +-------------------+
| OPBUF in/out   |           ^ next address        microword fields to every unit |
| VDATA port     |           +-------------------------------------------------------+
| job ring, IRQ  |
|                |--->+---------------+ +--------------+ +------------+ +---------------+
|                |    | Vector memory | | Constant ROM | | Multiplier | | Aligner + LZC |
|                |    | 256 KB SRAM   | | CORDIC, seeds| | 8x8 table  | | byte shift    |
|                |    +-------+-------+ +------+-------+ +-----+------+ +-------+-------+
|                |            v                v               v                v
|                |---> ============================ D bus ===============================
|                |            v                                        v
|                |    +-----------------+   +----------------------------------------+
|                |    | Exponent slices |   | Mantissa slices + 16 registers         |
|                |    | 12-bit, 3x2901  |   | 40-bit, 10x2901, Q register            |
|                |    +--------+--------+   +-------------------+--------------------+
|                |             v                                v
|                |<--- ============================ Y bus ===============================
+----------------+      (Y bus results go back to vector memory, multiplier, aligner, host)
```

Each microword selects one D-bus source, one operation in each slice group, and where the Y-bus result goes, all in the same microcycle. The host reaches the card only through the host interface.

**A vector job, start to finish**

1. The host copies operands into vector memory (VDATA port, by DMA or the CPU, or its memory range) and writes a descriptor into the job ring.
2. The host bumps HEAD. The sequencer's idle loop sees a job pending and MAPs the opcode to its routine.
3. The routine loads pointers and the element count, then loops: read slots onto the D bus, compute in the slices, write results back over the Y bus.
4. At the end it writes DONE\_TAG, advances TAIL, and raises IRQ if the descriptor asked for it.
5. The host copies results back, or chains another job that uses them in place.

## Number formats

The OO-1's GW-BASIC is a 6502 translation of Microsoft's GW-BASIC source (`oodos/gwbasic`), and it keeps GW-BASIC's formats: singles are 4-byte MBF (MBF32), doubles 8-byte MBF (MBF64), integers 16-bit. Those are the formats that matter most. The 5-byte MBF40 of the 6502 Microsoft BASICs (Applesoft and its relatives) is kept as a load/store format too. Internally every value is unpacked to a 12-bit exponent and a 40-bit mantissa, with conversions on load and store. A 16.16 fixed-point path, done as integer ops in the same slices, serves game engines.

**MBF40 (packed, in memory)**

| Byte | Contents |
| --- | --- |
| 0 | Exponent, excess-128. 0 means the value is zero |
| 1 | Bit 7 = sign (replaces the implied leading 1); bits 6–0 = mantissa high bits |
| 2–4 | Mantissa, most significant byte first |

Value = 0.1m…m (binary) × 2^(exponent − 128). That gives 32 significant bits (about 9.6 decimal digits) and a range of about 10^±38. The byte order matches 6502 Microsoft BASIC's variable storage, so values copy across unchanged.

**MBF32 and MBF64 (GW-BASIC, packed, in memory)**

| Format | Bytes 0 … n−2 | Byte n−1 |
| --- | --- | --- |
| MBF32 (single) | Mantissa, least significant byte first; bit 7 of byte 2 = sign (replaces the implied leading 1) | Exponent, excess-128; 0 means zero |
| MBF64 (double) | Mantissa, least significant byte first; bit 7 of byte 6 = sign | Exponent, excess-128; 0 means zero |

The value rule is MBF40's: 0.1m…m (binary) × 2^(exponent − 128). MBF32 has 24 significant bits (about 7.2 decimal digits), MBF64 56 (about 16.9); both share the 8-bit exponent and its range of about 10^±38. This is how `gwbasic.inc` lays out the FAC: the low mantissa byte first, the sign and high mantissa, the exponent last.

**Internal (unpacked, in registers)**

| Field | Width | Notes |
| --- | --- | --- |
| Sign | 1 bit | Kept beside the slices, not inside them |
| Exponent | 12 bits | Two's complement, unbiased. The extra range holds intermediate overflow and underflow until the value is packed |
| Mantissa | 40 bits | Bits 39–8 = 32 significant bits (bit 39 = the leading 1). Bits 7–0 = guard, round and sticky extension |

The widths are chosen to fit bit-slices exactly: 3 × 4-bit slices for the exponent and 10 × 4-bit slices for the mantissa.

**Load/store formats (selected per command or per job)**

| Code | Format | Bytes | Byte order |
| --- | --- | --- | --- |
| 0 | MBF40 | 5 | Exponent first (BASIC order) |
| 1 | IEEE 754 binary32 | 4 | Little-endian |
| 2 | int8 | 1 | — |
| 3 | int16 | 2 | Little-endian |
| 4 | int32 | 4 | Little-endian |
| 5 | 16.16 fixed point (`fixed_t`) | 4 | Little-endian; integer ops only, bit-exact with DOOM's `m_fixed.c` |
| 6 | MBF32 (GW-BASIC single) | 4 | Mantissa low byte first, exponent last |
| 7 | MBF64 (GW-BASIC double) | 8 | Mantissa low byte first, exponent last |
| 8+ | Reserved | — | For IEEE binary64 or fixed-point variants later |

**Rules**

- **Rounding:** two modes, set in the control register. *MBF* matches GW-BASIC's own routines (`res/math1.s` and its neighbours in `oodos/gwbasic`). *Nearest-even* is for numeric work. The default is an open question.
- **Single-precision mode:** CONTROL bit 7 rounds every result to 24 bits, as GW-BASIC rounds a single after each operation. Rounding to 32 bits and then again on the MBF32 store would give different answers from GW-BASIC's software now and then, so a program working in singles sets this bit.
- **Doubles (v1):** an MBF64 load rounds to 32 bits and sets INEXACT if bits were lost; a store pads with zeros. GW-BASIC keeps its software double routines until the card does doubles in full.
- **Overflow and underflow:** MBF40 has no infinity, NaN or denormals. Overflow saturates to ±max and sets OVF. Underflow flushes to zero and sets UNF.
- **IEEE input:** infinity and NaN set OPERR and convert to ±max and zero respectively. Denormals flush to zero.
- **Float → int:** truncation and floor modes. Out-of-range values saturate and set OPERR.
- **Decimal:** FTOA and ATOF are microcode routines that write or read ASCII digits in vector memory. They are the slowest part of BASIC on the host and the best candidate for offload.

## Datapath

The datapath is 13 Am2901-style 4-bit slices (3 for the exponent, 10 for the mantissa) on a shared D input bus and Y output bus. Around them sit a byte aligner, a table multiplier, a constant ROM and a leading-zero counter. Every unit is fed directly by microword fields. There is no instruction decode in the datapath.

| Unit | Function | FPGA | Discrete |
| --- | --- | --- | --- |
| Mantissa slices | 40-bit ALU (add, subtract, AND, OR, XOR), Q register, 1-bit up/down shift | 2901 behavioural model × 10 | Am2901 / IDT39C01 × 10 + 74F182 carry lookahead |
| Exponent slices | 12-bit add, subtract, compare; constant input from the microword | 2901 model × 3 | Am2901 / IDT39C01 × 3 |
| Register file | 16 floats: R0–R7 host-visible, R8–R15 microcode scratch | Inside the slice models | Inside the slices; 16 sign bits in a 74F189 |
| Byte aligner | Shift the D bus 0–4 bytes left or right; bytes shifted out set sticky | Mux | 74F244/74F157 byte lanes + 74F32 sticky OR |
| Leading-zero counter | Count of leading zeros on Y, for normalize | Priority encoder | 74F148 × 6 |
| Multiplier | 8 × 8 → 16-bit product by table lookup | DSP block (same timing as the table) | 2 × 64K×8 ROM + byte-select muxes |
| Constant ROM | CORDIC tables, π, ln 2, divide and sqrt seeds, powers of ten | Block RAM | 5 × 8K×8 ROM |
| Load/store crossbar | Maps memory byte lanes to sign, exponent and mantissa fields by format code | Mux | 22V10 GAL + 74F244 lanes |
| Flags | Z, N, C, V, normalized (bit 39), exponent sign, sticky, loop zero, host and job requests | Registers | 74F74 / 74F174 |

**Shifting**

- Alignment for an add: the exponent difference is computed in the exponent slices, then split into a byte part (done by the aligner in one cycle) and a bit part (0–7 cycles of 2901 1-bit shifts). Differences of 40 or more skip the shift and set sticky.
- Normalize: the leading-zero count gives a byte part (aligner, left) and a bit part (2901 shifts, left). The exponent slices subtract the same count.
- The average is about 4–5 microcycles per shift, which costs about 25 chips instead of the roughly 60 a full 40-bit barrel shifter would need. A CPLD barrel shifter can replace it later without any microcode changes (see Open questions).

**Multiply**

A 32 × 32 mantissa product is 16 byte × byte partial products. Microcode sums them in order of weight, least significant first. After each weight it shifts the accumulator right one byte, and the byte that falls off goes into sticky. That keeps the top 40 bits exact for rounding. Cost is about 16 lookups plus 7 byte shifts, around 30 microcycles with setup. A faster multiplier can replace the table later behind the same microword field.

**Divide, square root, transcendentals**

These have no dedicated hardware. They are microcode routines built on the units above (see Microcode and sequencer).

## Microcode and sequencer

A 72-bit horizontal microword drives the whole card from an 8K-word writable control store: a resident math bank plus an overlay bank that each program loads. An Am2910-style sequencer steps it, with a pipeline register on the microword output. The host loads microcode at boot, so fixing a routine is just copying a file, with no ROM to reburn.

**Microword (72 bits)**

| Field | Bits | Drives |
| --- | --- | --- |
| SEQ | 4 | Sequencer op: CONT, JUMP, JSR, RET, branch on true/false, MAP (dispatch on opcode), LOOP, load counter, WAIT, HALT |
| COND | 4 | Condition select: Z, N, C, V, normalized, exponent sign, sticky, loop zero, element count zero, host command, job pending, always |
| NEXT / IMM | 12 | Branch target, or an immediate value for the D bus, the constant ROM address or a counter load |
| MI | 9 | Mantissa slices: source, function, destination (2901 I0–I8) |
| EI | 9 | Exponent slices: source, function, destination |
| A, B | 4 + 4 | Register file addresses (shared by both slice groups) |
| DSRC | 3 | D bus source: none, vector memory, host operand buffer, constant ROM, multiplier, aligner/LZC, immediate |
| ALIGN | 3 | Aligner direction and amount source (microword, exponent difference, LZC) |
| CARRY | 3 | Carry-in (0, 1, C) and shift fill (0, 1, sticky, Q) |
| MSEL | 4 | Multiplier byte selects (i, j) |
| VMEM | 4 | Vector memory read/write, pointer select (A, B, D), step by stride |
| HOST | 4 | Update flags, write result buffer, set DONE, raise IRQ, clear sticky |
| BANK, spare | 5 | 1 bit BANK (high microaddress bit: bank 0 resident, bank 1 overlay); 4 reserved, one planned as a microcode breakpoint |

**Sequencer**

- Behaves like an Am2910: 12-bit microaddress (plus BANK for 8K words), a 5-deep return stack and a 12-bit loop counter. In the discrete build it is an Am2910 if one can be found. Otherwise it is 74F163 counters, a 74F157 next-address mux and a small stack built from SRAM.
- A **mapping R**AM (512 × 13), loaded with the microcode, turns a host scalar opcode or a job opcode into a routine entry address for MAP.
- A separate 16-bit **element counter** (74F163 × 4) counts vector jobs, because the 2910 counter is only 12 bits.
- **Pipelining:** conditions sample the flags from the previous microcycle. The microassembler enforces the one-cycle delay, so the emulator, the RTL and the discrete card all run the same binary.
- **Clock targets:** emulator — no target; FPGA 25–50 MHz; discrete 5–8 MHz.

**Microroutines** (cycle counts are design estimates; the emulator replaces them with measured values)

| Routine | Method | Est. microcycles |
| --- | --- | --- |
| FADD, FSUB, FCMP | Align, add, normalize, round | 12–20 |
| FMUL | 16 table partial products | \~30 |
| FDIV | Non-restoring division, 1 bit per cycle (2901 Q register) | \~45 |
| FSQRT | Non-restoring square root | \~80 |
| FLT, FIX, FINT | Shift + normalize; truncate or floor | 10–20 |
| FXMUL | 16.16 multiply: 32 × 32 → 64 via the table, arithmetic shift right 16 | \~30 |
| FXDIV | 16.16 divide with `FixedDiv`'s overflow clamp | \~45 |
| FXRECIP | `0xffffffff / x` (DOOM's `dc_iscale`, sprite scales) | \~40 |
| FATAN2 | Circular CORDIC in vectoring mode; gives angle and magnitude together | \~500 |
| FSIN, FCOS, FATAN | Range reduction + 32-step circular CORDIC | \~500 |
| FEXP, FLN | Range reduction + hyperbolic CORDIC | \~600 |
| FTOA, ATOF | Powers-of-ten table + digit loop | 1,000–1,500 |
| SAXPY (per element) | Load, FMUL, load, FADD, store | \~55 |

**Toolchain**

The microassembler is written in Python. It has symbolic field names, macros for common sequences (align, normalize, round) and timing checks. It emits a binary image for the emulator, the FPGA and the control store, plus a listing that maps each microaddress back to its source line.

**Control store map (8K words)**

The control store is 8K × 72, split into two 4K banks by the BANK bit. Bank 0 holds the resident math microcode, loaded from `AP.MC` at boot. Bank 1 is an overlay that each program loads for itself (`WOLF.MC`, `DOOM.MC` and so on), the way a Super FX cartridge carried its own code.

*Bank 0: resident (`AP.MC`)*

| Microaddress | Block | Example code that lives here |
| --- | --- | --- |
| `$0000`–`$00FF` | Kernel | Reset, idle loop, MAP dispatch, job-queue runner, descriptor decode and pointer setup, DONE/TAIL/IRQ, error trap |
| `$0100`–`$02FF` | Primitives | Unpack and pack for each format, align, normalize, round (both modes), sticky, overflow and underflow saturation. Every other block calls these |
| `$0300`–`$05FF` | Scalar float | FLD, FST, FADD, FSUB, FCMP, FMUL, FDIV, FSQRT, FLT, FIX, FINT |
| `$0600`–`$07FF` | Fixed point and integer | FXMUL, FXDIV, FXRECIP (bit-exact with `m_fixed.c`), 32-bit integer multiply and divide, int ↔ 16.16 |
| `$0800`–`$0AFF` | Transcendentals | Circular and hyperbolic CORDIC cores, range reduction, FSIN, FCOS, FATAN, FATAN2, FEXP, FLN |
| `$0B00`–`$0DFF` | Vector jobs | Shared element loop (strides, packed mode, COUNT), VADD…VCLAMP, VFX\*, VSUM, VDOT, VMAX/VMIN, VGATHER, VCONV, VPOLY, MATMUL, MAT4 |
| `$0E00`–`$0EFF` | Signal and text | FFTPASS, BITREV, FTOA, ATOF |
| `$0F00`–`$0FFF` | Debug and self-test | Register and flag dump, breakpoint handler, microcode checksum, power-on ALU and SRAM tests |

*Bank 1: overlays (one loaded at a time; job opcodes `$80`–`$BF`)*

| Overlay | Example code that lives here |
| --- | --- |
| `WOLF.MC` (first) | `RAYCAST`: per-column setup from `finetangent`, the DDA loop over x and y intercepts with tile fetch, door half-tile hits from `doorposition[]`, push-wall offsets, `CalcHeight` (FixedByFrac rotate + one divide), texture column and side. `SPRITEPROJ`: the `TransformActor` math for every actor in one job. Later, a builder that writes scaled-column draw commands straight into a list for the video card |
| `DOOM.MC` (second) | `WALLCOLS`: `R_RenderSegLoop` column math (texture column, `dc_iscale`, top/bottom stepping). `PLANEROWS`: `R_MapPlane` with its height cache. `SPRITEPROJ` for `R_ProjectSprite`. Exact `R_PointToAngle` / `R_PointToDist` through `SlopeDiv` + `tantoangle`. Batched game-logic helpers such as `P_InterceptVector` and `P_AproxDistance` |
| Others (examples) | `AMP.MC` for OO-Amp: windowed FFT, magnitude, log scaling, peak hold. `DEMO.MC` for video demos: Mandelbrot row iteration, 3D transform + perspective divide, plasma tables |

**Bank rules**

- Overlay code calls bank-0 primitives freely; bank 0 never calls into bank 1. The sequencer's return stack gets a 1-bit bank stack beside it so far calls return to the right bank.
- The mapping table moves from ROM to SRAM (512 × 13: one entry per scalar opcode, one per job opcode). Each overlay file carries entries for opcodes `$80`–`$BF`, so an overlay brings its own entry points.
- Loading a 4K overlay moves 36 KB through the UCODE port, about half a million CPU cycles on the OO-1. Load it when a program starts, not per frame.
- `ooap` gets `ap_load_overlay("WOLF.MC")`. VER reports both the resident and the overlay revision.

## Vector memory and job descriptors

The card has 256 KB of its own SRAM, organised as 32K 8-byte slots. The host writes 16-byte job descriptors into a ring in that memory, and the card works through them in order with no host involvement.

**Vector memory**

- 256 KB is 32,768 slots of 8 bytes. One element is one slot. MBF40 uses bytes 0–4 and MBF64 all 8. In packed mode (descriptor FLAGS bit 4) a slot holds two 4-byte values, so a GW-BASIC single array sits densely in vector memory.
- The datapath side is 64 bits wide (8 × 32K×8 SRAM), so a whole element moves in one access.
- The host side is byte-addressable and linear: byte address = slot × 8 + byte. How each machine reaches it is covered in Host interface.
- Three address generators (A, B, D) each hold a 15-bit slot pointer and an 8-bit signed stride in slots. Strides allow columns, every other element (real and imaginary parts) and reversed arrays.

| Slots | Bytes | Use |
| --- | --- | --- |
| 0–127 | $00000–$003FF | Job ring: 64 descriptors × 16 bytes |
| 128–255 | $00400–$007FF | Text buffers for FTOA/ATOF, error log |
| 256–32767 | $00800–$3FFFF | User data, about 32.5K elements |

**Descriptor (16 bytes)**

| Byte | Field | Meaning |
| --- | --- | --- |
| 0 | OP | Job opcode (table below) |
| 1 | FLAGS | Bit 0 IRQ when done · bit 1 accumulate into the scalar register · bit 2 complex (interleaved re/im pairs) · bit 3 stop the queue after this job · bit 4 packed 4-byte elements (two per slot; byte address = slot × 8 + half × 4) · bits 5–7 reserved |
| 2–3 | COUNT | Element count, 1–65,535 |
| 4–5 | SRC\_A | Slot index of the first A operand |
| 6–7 | SRC\_B | Slot index of the first B operand |
| 8–9 | DST | Slot index of the first result |
| 10–12 | STRIDE\_A/B/D | Signed strides in slots (0 = repeat one element) |
| 13 | SCALAR | Register for the scalar input/output (R0–R7) |
| 14 | PARAM | Op-specific: formats, polynomial degree, FFT pass, matrix dimension |
| 15 | TAG | Host job ID, copied to DONE\_TAG when the job finishes |

**Queue protocol** (the OO-1's; **OO-2 (batch 5):** a job is the protocol's JOB command, its arguments this
descriptor with handles and slot offsets for SRC_A, SRC_B and DST, TAG and FLAGS's bits 0 and 3 gone; its REPLY is
the job's end, [design.md](../design.md#jobs-the-job-command))

1. The host writes descriptors at the ring head, then writes the new head index to HEAD.
2. The card runs jobs while TAIL ≠ HEAD, advancing TAIL and writing DONE\_TAG after each one.
3. On an error the card stops, sets ERR, leaves TAIL on the failing job, and raises IRQ if enabled.

**Job opcodes**

| Op | Mnemonic | Operation |
| --- | --- | --- |
| `$01` | VCOPY | D = A |
| `$02` | VFILL | D = R\[s\] |
| `$03` | VCONV | D = convert(A); PARAM = source and destination format codes |
| `$10` | VADD | D = A + B |
| `$11` | VSUB | D = A − B |
| `$12` | VMUL | D = A × B |
| `$13` | VDIV | D = A ÷ B |
| `$14` | VSCALE | D = R\[s\] × A |
| `$15` | SAXPY | D = R\[s\] × A + B |
| `$16` | VLERP | D = A + R\[s\] × (B − A) |
| `$17` | VCLAMP | D = clamp(A, R\[s\], R\[s+1\]) |
| `$18` | VFXMUL | D = FixedMul(A, B), 16.16 |
| `$19` | VFXDIV | D = FixedDiv(A, B), 16.16 |
| `$1A` | VFXRECIP | D = 0xffffffff / A |
| `$20` | VSUM | R\[s\] = Σ A |
| `$21` | VDOT | R\[s\] = Σ A × B |
| `$22` / `$23` | VMAX / VMIN | R\[s\] = max/min of A; its index goes to R\[s+1\] |
| `$24` | VGATHER | D = T\[A\], where T is the table at SRC\_B and A holds the indices |
| `$30`–`$34` | VSQRT, VSIN, VCOS, VEXP, VLN | D = f(A), element by element |
| `$35` | VATAN2 | D = atan2(A, B) and magnitude, by CORDIC vectoring |
| `$40` | VPOLY | D = polynomial(A), coefficients at B, degree in PARAM (Horner) |
| `$50` | MATMUL | D(m×p) = A(m×n) × B(n×p), dense row-major; COUNT = m, STRIDE\_A = n, STRIDE\_B = p |
| `$51` | MAT4 | D = 4×4 matrix at B × each 4-vector in A (3D transforms) |
| `$60` | FFTPASS | One radix-2 butterfly pass on complex data at A, twiddles at B, pass number in PARAM |
| `$61` | BITREV | Bit-reversed reorder for the FFT |
| `$70` / `$71` | FTOA / ATOF | R\[s\] ↔ ASCII text at D or A |
| `$7F` | SYNC | No operation; marks a point in the queue (use with the IRQ flag) |
| `$80` | RAYCAST | Game overlay: Wolfenstein 3D–style grid ray cast, one result per column (see Game workloads) |
| `$81` | WALLCOLS | Game overlay: DOOM `R_RenderSegLoop` column math for one seg |
| `$82` | PLANEROWS | Game overlay: DOOM `R_MapPlane` row math for one visplane |
| `$F0` / `$F1` | HOSTIN / HOSTOUT | DMA copy between host memory and vector memory through VDATA: the card requests on /DREQ and the DMA controller grants module 5, on channel 4, which OODOS's transfer framework gives it (see Backplane attachment). **OO-2 (batch 5): gone;** the protocol's MEM_WRITE and MEM_READ move data, through DP_DATA, on the same channel |

## Host interface

**OO-2 (batch 5):** the OO-2's host interface is [design.md, "The OO-AP"](../design.md#the-oo-ap): the device
protocol at `$F85000` + `$080`, and of the window below only the scalar unit's registers (`$01-$0F`), UPC and UBRK,
with a 32-byte TEXT buffer at `$40-$5F`. HEAD, TAIL, DONE_TAG, FAIL_TAG, VADDR, VDATA and UCODE go, and `$00` reads
`$FF`. The rest of this section is the OO-1's.

Both machines see the same 32-byte register window with the same offsets. The registers and the VDATA port answer with no wait state; only a slower path (the memory range while the datapath holds it, or the expansion bus's link) pulls /WAIT (see Backplane attachment). The OO-2 differs only in how its CPU reaches vector memory: by long addresses straight into the card's memory range, where the OO-1 maps a window onto it.

**Register window** (module 5's I/O block, `$C280`–`$C2FF`: ID 5 × `$80`, chosen by PS0–PS3 = 5 with /MEM and /DMA high. Offsets `$20`–`$7B` are for later registers; `$7C`–`$7E` read "OAP" and `$7F` is the ID byte, as every card's block ends)

| Offset | Name | R/W | Contents |
| --- | --- | --- | --- |
| `$00` | ID | R | `$41` ("A") |
| `$01` | VER | R | Hardware revision (high nibble) and microcode revision (low nibble) |
| `$02` | STATUS | R | 7 BUSY · 6 DONE · 5 ERR · 4 IRQ pending · 3 queue running · 2 queue empty · 1 halted · 0 microcode loaded |
| `$03` | CONTROL | R/W | 0 reset · 1 run/halt · 2 single-step · 3 IRQ enable · 4 rounding mode · 5 microcode load mode · 6 IRQ acknowledge · 7 single precision (round results to 24 bits) |
| `$04` | CMD | W | Scalar opcode; writing it starts the routine |
| `$05` | REGSEL | W | Destination register (high nibble), source register (low nibble) |
| `$06` | FMT | W | Format code for OPBUF transfers |
| `$07` | ERRCODE | R | OVF, UNF, DZ, OPERR, bad opcode, INEXACT (an MBF64 load lost bits) |
| `$08`–`$0F` | OPBUF | R/W | 8-byte operand and result buffer |
| `$10` | HEAD | R/W | Job ring head index (host writes it) |
| `$11` | TAIL | R | Job ring tail index (card advances it) |
| `$12` | DONE\_TAG | R | TAG of the last finished job |
| `$13` | FAIL\_TAG | R | TAG of the job that set ERR |
| `$14`–`$16` | VADDR | R/W | 18-bit vector-memory byte pointer |
| `$18`–`$19` | VDATA | R/W | Data port; every access steps VADDR. Two addresses, so one 16-bit 65816 access moves two bytes. It is also the card's DMA data register, 16 bits wide: a WIDE grant moves a word, the even byte (D0–D7) at VADDR and the odd (D8–D15) at VADDR + 1, and VADDR steps by 2 |
| `$1A`–`$1B` | UPC | R | Current microaddress (debug) |
| `$1C`–`$1D` | UBRK | W | Microcode breakpoint address |
| `$1E` | UCODE | W | Microcode load port: 9 bytes per word, address steps automatically |
| `$17`, `$1F` | — | — | Reserved |

**Scalar command flow (FPU-style use)**

Scalar commands work register-to-register or between a register and OPBUF. One example: `R1 = A + B`.

1. Write A's 5 bytes to OPBUF, REGSEL = `$10`, CMD = FLD (R1 = OPBUF).
2. Write B to OPBUF, CMD = FADD (R1 = R1 + OPBUF).
3. CMD = FST (OPBUF = R1). Poll STATUS until BUSY clears, then read 5 bytes.

That is about 22 bus accesses. Writing CMD sets BUSY in the host clock domain immediately, so a poll right after a command can never read a stale "not busy".

**OO-1 and OO-2 differences**

|  | OO-1 (6502) | OO-2 (65816) |
| --- | --- | --- |
| Register window | 32 bytes in the I/O page | **OO-2 (batch 5):** the scalar registers at the same offsets in module 5's block (`$F85000`), the device protocol above them |
| Vector memory | VADDR/VDATA port; any 16 KB of the card's memory range through a window, which under OODOS the `ooap` library maps (see Backplane attachment) | **Handles** (MEM_ALLOC), 256 KB; no memory range, no port |
| Bulk copy by the CPU | About 14 cycles per byte (`LDA (zp),Y` / `STA VDATA` / `INY` / `BNE`) | MEM_WRITE or MEM_READ, then 16-bit accesses to DP_DATA |
| Bulk copy by DMA | HOSTIN/HOSTOUT: fly-by on VDATA, with WIDE a word a cycle, about half a cycle per byte | MEM_WRITE or MEM_READ through DP_DATA, channel 4 under OODOS, WIDE: a word a cycle |
| Jobs | descriptors in the ring, HEAD and TAIL | the JOB command in the protocol's command ring, its REPLY the end |
| Pointers | 16-bit, zero page | 24-bit long pointers, direct page |
| Interrupts | /IRQ, shared; IRQL bit 5 (ID 5) and STATUS bit 4 identify the card | IRQL bit 5 (ID 5), its vector at IVBASE + 20; DP_ISR's events, and the scalar unit's through DP_ISR's OWN |
| Library build | ooap, 6502 | ooap, 65816: same API, 16-bit registers |

**Electrical and timing** (the OO-1's; **OO-2 (batch 5):** no memory range, so the card decodes its block alone,
PS0-PS3 = 5 with A0-A11; its registers, DP_DATA and the rings answer within the bridge's I/O wait state at 10.23 MHz,
and the card pulls /WAIT only where its front end must, [design.md](../design.md#what-else))

- Signals: PS0–PS3 (the card's ID, 5), /MEM, /DMA, /IACK, A0–A6 for the registers, D0–D15, RWB, /OE, /WORD, PHI2, /RESET, /IRQ, /DREQ, TC and /WAIT (open drain). The memory range adds A7–A23 with /MEM low: A18–A23 decoded for the range, and A0–A17 to address within its 256 KB. The 98-pin edge carries A16–A23 from the CPU card ([hw/modules.md](../modules.md#bus-pin-out)), so the OO-2's long addresses need no bank latch on the card: the north bridge latches the 65816's bank byte on the CPU card ([hw/design.md](../design.md#future-a-65c816-and-16-mb)).
- The card runs on its own oscillator. Host writes land in registers clocked by PHI2, and commands cross to the card clock through two-flop synchronisers (a flip-flop handshake in the discrete build). RDY is never the card's: it is the DMA controller's and the Console card's. A card that needs time pulls /WAIT, and the north bridge turns it into RDY ([hw/design.md](../design.md#wait-states-and-the-read-budget)).
- The design clock is 8.18 MHz: 122.2 ns a cycle, about 27.5 ns to spare on a card's CPLD register read and 47.2 ns for memory over the backplane ([hw/clock-8mhz.md](../clock-8mhz.md)). The register window answers from latches, and VDATA from a read-ahead latch and a small write buffer, so neither needs a wait state in a slot.
- The bus is 5 V only ([hw/modules.md](../modules.md)). The FPGA build uses 74LVC245-class level translation on the card, the same as the video card; the discrete build is 5 V native.

## Backplane attachment

**OO-2 (batch 5):** a card in a slot, module 5, its 4 KB block at `$F85000`; DMA by module ID on channel 4 (CARD
`$15` with WIDE) for MEM_WRITE and MEM_READ; no memory range in the top megabyte, which keeps no room for it; no
option ROM (the resident microcode is in the card's own flash, as the protocol's firmware); /WAIT only where its
front end must. **The discrete build** puts its control board in the slot and its arithmetic and memory boards on
its private ribbon, with their own supply: it uses none of BR0-BR2, which stay reserved for a bridged expansion bus.
The rest of this section is the OO-1's.

OO-AP is a normal card on the new bus ([hw/design.md, "The new bus"](../design.md#the-new-bus-memory-by-address-dma-by-module-id-one-backplane)): module ID `0x5` (listed as proposed for the OO-AP in the ID table), one of the six IDs freed when memory came to be selected by address ([today's cards and their IDs](../design.md#one-backplane-the-slots-and-the-reserved-pins)). ID `0xF` is the idle bus's, never a card's. ROM B is the game cartridge, a card of its own selected by its address, and OO-AP has no part in it. The card sits in a backplane slot or on the expansion bus (BR0–BR2); which one is the board design's choice (the owner, 2026-11-27), and everything below holds for both.

**Signal use**

| Backplane signal | OO-AP use |
| --- | --- |
| PS0–PS3 = `0x5`, /MEM and /DMA high | Registers in module 5's I/O block, `$C280`–`$C2FF` (ID 5 × `$80`); the card decodes A0–A6, ID byte at `+$7F` |
| D0–D15, RWB, /OE, /WORD, PHI2 | Register window and VDATA on D0–D7 (byte cycles); a WIDE DMA grant on VDATA on D0–D15 (a word cycle, /WORD low); reads and writes of the memory range, bytes or words |
| /MEM low, A0–A23 | The card's memory range, `$E40000`–`$E7FFFF` (see below), decoded on A18–A23, with A0–A17 within it: the card answers by address, as the video card answers its aperture at `$E00000` |
| /DREQ, /DMA with PS0–PS3 = `0x5`, TC | **HOSTIN/HOSTOUT.** The card pulls /DREQ while a job wants data and has room (or has data); in the DMA controller's poll (/DMA and /IACK low) it pulls D5; in a grant (/DMA low, /IACK high, PS = 5) VDATA moves a byte, or a word with WIDE, fly-by; TC ends the block. The channel is 4, the one the DMA spec gives the OO-AP, armed by OODOS's transfer framework with a CARD that names module 5 ([DMA revision 2](../design.md#the-dma-controller-revision-2), [16-bit transfers](../design.md#16-bit-transfers); the campaign in [hw/oodos.md, "The transfer framework"](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-transfer-framework)) |
| /IRQ, /IACK | Job-done and error interrupt: IRQL bit 5 (ID 5) reads 0 while OO-AP is interrupting |
| /RESET | Open drain both ways: the card resets with the host and may hold reset during its own power-up |
| /WAIT | Pulled only by a slow path (below); never RDY |
| BE, SYNC, VPB, AMODE, /BOOTSEL, OSC, /NMI, RDY | Not used |

**DMA by module ID.** The new bus has no DRQ or DACK lines: a card asks on the shared /DREQ, answers the controller's poll on its own data line, and is named in a grant by its ID on PS0–PS3. So OO-AP needs no request or grant lines of its own: any channel whose CARD names module 5 serves it. Under OODOS that is channel 4, the DMA spec's for it ([hw/oodos.md, the DMA campaign's decisions](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-dma-campaigns-decisions), open question 6, decided 2026-11-27). Vector memory is one endpoint in OODOS's transfer framework (the owner, 2026-11-27), which arms channel 4 with CARD = `$05`, or `$15` with WIDE, for each HOSTIN or HOSTOUT. VDATA takes words (the owner, 2026-11-27: WIDE on the OO-AP), so a word grant costs what a byte grant does, one cycle, and a 512-byte demand take costs 2 + 256 cycles. That is the same on the OO-1 and the OO-2: the 16-bit path is the DMA controller's, not the CPU's. The card requests only while its buffer has room for a word (or holds one), so a grant never waits on it.

**Vector memory in the memory map (decided, the owner, 2026-11-27).** The first design showed vector memory in ROM B's flash blocks 48–63. ROM B is now the cartridge, chosen by its address at `$F80000`–`$FFFFFF`, so a window's ROM bit can no longer reach OO-AP. The physical map keeps `$E10000`–`$EFFFFF` for cards' memory ([the physical map](../design.md#the-physical-map-on-the-new-bus)), and the wider windows reach it: WINnH `$0E` with BLOCK *b* is physical `$E00000` + *b* × `$4000`. **Decided: `$E40000`–`$E7FFFF`,** the first 256 KB boundary above the aperture's 64 KB, decoded on A18–A23 alone.
- The OO-1 maps any 16 KB of it with WINnH `$0E` and BLOCK 16–31; RO in the window keeps its meaning (writes dropped).
- **Under OODOS the windows are OODOS's** (AGENTS.md), so a program doesn't map one itself. Decided (the owner, 2026-11-27): the `ooap` library maps a window onto the range, under a contract like OOLIB's W1 contract ([the Programmer's Guide, chapter 5](https://github.com/jeffersonjhunt/oodos/blob/v1.0/docs/oodos-programmers-guide/05-memory-and-banking.md#the-w1-contract)), designed with the library after 1.0.
- The OO-2 reaches all of it by long address, banks `$E4`–`$E7`, which answers the old "which four banks" question.
- The DMA controller reaches it by address too, memory to memory (2 cycles a word with WIDE). Fly-by on VDATA stays twice as fast, and works without the range.
- Host accesses share the vector SRAM with the datapath. A host access that finds the datapath using it pulls /WAIT until the next free microcycle: at most one wait state at the FPGA's 25 MHz, two at the discrete build's 6 MHz.
- Until the library and its window contract exist (after 1.0), programs go through VDATA and the transfer framework, which is enough for every job and for DMA.

**Wait states: /WAIT, not WAIT0–WAIT3 (decided, the owner, 2026-11-27).** The first design had the BIOS set one wait state for ID 5 in the north bridge's WAIT1 (bits 3–2) for a cabled chassis. On the new bus it is /WAIT instead, pulled by whatever is slow:
- **In a slot:** the registers and VDATA take none at 8.18 MHz (above); only the memory range's contention pulls /WAIT.
- **On the expansion bus:** its bridge pulls /WAIT for its link, as many cycles as the cable and its buffers need; 8.18 MHz leaves less room than 7.16 MHz did, so at least one ([the 8-slot correction](../design.md#wait-states-and-the-read-budget): an expansion bus's cards take wait states anyway).
- **Why /WAIT:**
  - It is how any card asks for wait states on the new bus ([hw/design.md](../design.md#wait-states-and-the-read-budget)). WAIT0–WAIT3 are reserved for a turbo, slow nothing in the emulator (B2, the owner's answer 4), and stay 0 at 8.18 MHz ([hw/clock-8mhz.md](../clock-8mhz.md)).
  - A WAIT1 setting needs software to find the card before its reads are safe, but finding it is a read of its ID byte. /WAIT holds from the first cycle after reset.
  - The ROM diagnostics own WAIT3 while they run and write every wait state 0 on the way out, so a WAIT1 set at boot wouldn't survive them.
  - The DMA controller stretches a grant by /WAIT, so HOSTIN/HOSTOUT across the bridge stays correct; a north bridge wait setting slows only the CPU's cycles.

**Option ROM (decided, the owner, 2026-11-27: none).** The first design gave OO-AP a block of ROM B for an option ROM (the `ooap` driver, `AP.MC` and the self-test), to load microcode without a disk. ROM B is the cartridge's alone now. Decided: no option ROM on the bus. `AP.MC` loads from `A:` through UCODE, as the CP/M plan says; a boot flash on the card that fills the control store at reset is the later choice, if a start without a disk is wanted, and needs no address space. The old cart-signature rule goes with the option ROM.

**Where it sits: a slot or the expansion bus**

The backplane has 8 slots, and a possible expansion bus on BR0–BR2 takes the machine to 15 cards: 13 cards with IDs plus the RAM card and the cartridge; OO-AP is its likely only device ([one backplane](../design.md#one-backplane-the-slots-and-the-reserved-pins), corrected by the owner, 2026-11-22). Decided (the owner, 2026-11-27): **the FPGA card goes in a slot if one of the 8 is free; the discrete build goes on the expansion bus, with its own supply.**

- **In a slot:** the control board is the backplane card, and the arithmetic and memory boards ride the private ribbon or stacking bus (see Discrete build parts list). It takes the slot's +5 V and needs no bridge or wait states. Six +5V contacts carry a slot's whole current; whether they carry the discrete build's several amps is open with the connector ([hw/modules.md](../modules.md)), so the FPGA card is the natural slot card.
- **On the expansion bus:** a bridge card in a backplane slot, a short buffered cable, and a chassis with the control, arithmetic and memory boards on their own backplane, its own supply, and a front panel with microaddress LEDs, single-step and status lamps. The expansion bus is not designed yet. For OO-AP it must carry:
  - PS0–PS3, /MEM, /DMA, /IACK, /WORD, RWB, /OE, A0–A23 and PHI2 out; D0–D15 both ways, steered by RWB and the bridge's own decode of what lies behind it;
  - /IRQ, /DREQ, /WAIT and /RESET back, open drain;
  - the interrupt poll's D5 and the DMA poll's D5, answered within their cycles;
  - TC out, with a grant's last transfer.
- **Cable and power (expansion bus):** short (30–50 cm), ground between signal pairs, about 33 Ω series termination on driven lines, PHI2 shielded by grounds as on the backplane. A separate supply sized for the discrete build, grounds tied through the cable, and the bridge's buffers disabled until both sides are powered, so neither side back-feeds the other. The bus carries 5 V only; nothing else crosses.
- Carts plug into the cartridge's own slot, so OO-AP needs no pass-through.

## Host software

A single ca65 library, `ooap`, builds for both the 6502 and the 65816 with the same API. When no card is present it falls back to software float, so programs run (slowly) without one. CP/M programs reach the card through BDOS, and GW-BASIC uses it for its float math. All of this software comes after OODOS 1.0, as additions (the owner, 2026-11-27): the library, the BDOS function group, GW-BASIC's singles on the card and OO-Amp's FFT. The emulator comes first, in parallel with the work before 1.0 ([hw/roadmap.md](https://github.com/jeffersonjhunt/oo-1/blob/v1.0.1/hw/roadmap.md#the-oo-ap-track-a4-parallel-after-phase-1)).

**Library layers**

**OO-2 (batch 5):** the library's layers keep their calls; on the OO-2, `ap_init` finds the card by the device
protocol (DP_CLASS 4, DP_DEVICE `$0051`) and needs no load, `ap_load_ucode` sends UCLOAD for an overlay, `ap_put` and
`ap_get` are MEM_WRITE and MEM_READ on a handle, and `ap_submit` sends JOB, its tag the protocol's.

| Layer | Calls | Notes |
| --- | --- | --- |
| Init | `ap_init`, `ap_load_ucode` | Detects the card by its ID register and loads the microcode. Carry set means no card, so the software fallback is used |
| Scalar | `FLD`, `FST`, `FADD`, `FSUB`, `FMUL`, `FDIV`, `FCMP`, `FSQRT`, `FSIN`, … | Macros over the CMD/OPBUF flow; operands are MBF32 (GW-BASIC singles), MBF40 or any other format, per FMT |
| Transfer | `ap_put`, `ap_get` | Host memory ↔ vector memory. Uses VDATA, by DMA through OODOS's transfer framework (vector memory is one of its endpoints) or by the CPU, and `MVN` into the memory range on the OO-2 |
| Jobs | `ap_submit`, `ap_wait`, `ap_poll` | Writes a descriptor to the ring, bumps HEAD and returns the TAG |
| Fallback | Same entry points | Software MBF routines; vector jobs become loops of scalar calls |

```
; R1 = (a + b) * c, result to x          (same source for 6502 and 65816)
        FLD   1, a
        FADD  1, b
        FMUL  1, c
        FST   1, x

; y = 2.5 * x + y over 1000 elements, on the card
        ap_put  xs,   VX, 1000          ; host array -> slots VX..
        ap_put  ys,   VY, 1000
        FLD     2, k2_5                 ; scalar a in R2
        ap_submit job_saxpy             ; OP=$15 SRC_A=VX SRC_B=VY DST=VY SCALAR=2
        ap_wait                         ; or take the IRQ
        ap_get  VY,   ys, 1000
```

**Calling conventions**

- 6502: parameters go in a zero-page block (`ap_zp`); macros fill it. A pointer is 16 bits.
- 65816: the same block in direct page, with 24-bit pointers. The library runs in native mode with 16-bit A/X/Y and restores the caller's mode on exit.
- Both builds are reentrant only with interrupts masked. The IRQ handler only sets a flag; it never touches the register window.

**GW-BASIC arrays**

GW-BASIC stores arrays densely: 4 bytes a single, 8 a double, 2 an integer. Single arrays use the descriptor's packed 4-byte mode (two per slot) and double arrays one slot each, so `ap_put` and `ap_get` copy both with no repacking. Integer arrays go through VCONV. The 5-byte slot-pack mode proposed earlier for MBF40 arrays is dropped, and CONTROL bit 7 becomes single-precision mode.

**CP/M and BDOS**

- A new BDOS function group (numbers to be assigned in the OO-1 BDOS table): query card, submit job, wait, transfer. It comes after OODOS 1.0, as an addition; from then on it only grows, as every interface programs use does ([AGENTS.md](https://github.com/jeffersonjhunt/oodos/blob/v1.0/AGENTS.md), "Interfaces programs use").
- Transfers go through OODOS's transfer framework, which owns the DMA channels: vector memory is its endpoint, on channel 4, and HOSTIN/HOSTOUT the endpoint's way to finish a piece.
- At cold boot OODOS loads `A:AP.MC` into the control store. VER reports the hardware and microcode revisions, as SYSINFO reports versions: reported, never checked.
- Tools: `APTEST.COM` (diagnostics and test vectors), `APBENCH.COM` (benchmarks), `APMON.COM` (single-step, breakpoints and microcode/register dump).

**Users**

- **GW-BASIC:** float add, subtract, multiply, divide, SQR, SIN, COS, TAN, ATN, EXP, LOG, STR$ and VAL route to scalar calls for singles, with no format conversion (MBF32, single-precision mode on). Doubles stay in GW-BASIC's software routines for now. STR$ and VAL need FTOA and ATOF to follow GW-BASIC's own number formatting (`p1/fout.s`, `p1/fin.s`). Per-operation offload gains little in an interpreter (about 1.8× on the ASCII Mandelbrot benchmark), so the real wins are whole loops on the card. Optional Dartmouth-style `MAT` statements (`MAT A = B * C`, `MAT A = B + C`, `MAT A = (K) * B`) map onto MATMUL, VADD and VSCALE.
- **OO-Amp:** a 256-point FFT spectrum display through BITREV + FFTPASS + VMAX.
- **Video demos:** MAT4 for 3D wireframes; Mandelbrot rows as vector jobs. Games: Wolfenstein 3D and DOOM-style engines (see Game workloads).
- **OOUI:** nothing required. Scaled layout arithmetic can use scalar calls if it is ever needed.

## Game workloads: Wolfenstein 3D and DOOM

Both engines use integer 16.16 fixed-point math with no floating point at all, so they run on OO-AP's fixed-point ops, not MBF40. Wolfenstein 3D comes first, since the card can do its whole ray cast as a single job. DOOM follows as a stretch goal for the OO-2. Video card draw commands are added as each port needs them, starting with Wolfenstein's scaled column.

**Sources:** id released the Wolfenstein 3D source on 21 July 1995 under a proprietary license, and later under GPL-2.0-or-later ([id-Software/wolf3d](https://github.com/id-Software/wolf3d)). The DOOM source (linuxdoom, id-Software/DOOM on GitHub) came out in 1997 and has been GPL since 1999. Neither license covers the game data, so use the shareware episodes or copies you own.

**Wolfenstein 3D** (`WL_DRAW.C`, `WL_DR_A.ASM`, `WL_SCALE.C`)

| Engine stage | What it does | On OO-AP |
| --- | --- | --- |
| Ray cast (`AsmRefresh`) | One ray per view column. Steps (DDA) through the 64 × 64 `tilemap` using 16.16 x/y intercepts from `finetangent` (3,600 fine angles) | `RAYCAST` job: the whole frame in one job |
| Wall height (`CalcHeight`) | Rotates the hit point by viewcos/viewsin with `FixedByFrac`, then `heightnumerator / distance` | Inside `RAYCAST` |
| Doors, push walls | Half-tile intercepts from `doorposition[]`; moving-wall offset | Host copies door positions into vector memory each tic |
| Wall drawing (`ScalePost`, compiled scalers) | Scales a 64-texel strip to the wall height | Video card scaled-column command, not OO-AP |
| Sprites (`TransformActor`, `ScaleShape`) | Rotate into view, project, clip against `wallheight[]` | One `VFXMUL` + `VFXRECIP` job over all actors |
| Game logic | Tile-based movement, `CheckLine` sight checks | Stays on the CPU; very little math |

**RAYCAST job (`$80`)**

- **Inputs:** the tile map (4,096 bytes, packed) and a door table in vector memory; player x and y (16.16) and view angle in R0–R2; the column count in COUNT; per-column angle offsets at SRC\_A.
- **Output, one slot per column:** wall height, tile hit, texture column (0–63), side (N/S/E/W or door), and distance (used for sprite clipping).
- **Then the host** sends one scaled-column draw per column to the video card and draws sprites back to front.
- **Cost:** a few microcycles per grid step plus one divide per column. The emulator will measure it.

**DOOM** (linuxdoom `r_*.c`, `p_*.c`, `m_fixed.c`)

| Hotspot | Math | On OO-AP |
| --- | --- | --- |
| `FixedMul`, `FixedDiv` | 32 × 32 → 64-bit product shifted right 16; 64 ÷ 32 with an overflow clamp | Scalar `FXMUL`, `FXDIV`, bit-exact |
| `R_RenderSegLoop` | Per column: texture column = `rw_offset − FixedMul(finetangent[angle], rw_distance)`; `dc_iscale = 0xffffffff / rw_scale` | `WALLCOLS` job, one per seg |
| `R_MapPlane` | Per row: distance, xstep, ystep, starting fractions (about 5 `FixedMul`s) | `PLANEROWS` job, one per visplane |
| `R_PointToAngle`, `R_PointToDist` | Octant + `SlopeDiv` + `tantoangle[]` | Exact table version through `VGATHER`; CORDIC `VATAN2` only where rendering can be approximate |
| `R_ProjectSprite` | Rotate by viewcos/viewsin; `xscale = FixedDiv(projection, tz)` | `VFXMUL` + `VFXRECIP` over all vissprites |
| `R_DrawColumn`, `R_DrawSpan` | Per-pixel texel fetch through the colormap | Video card column and span commands, not OO-AP |
| BSP walk, clipping, visplanes | Branch-heavy | CPU |
| Game logic (`P_InterceptVector`, `P_CheckSight`, thrust) | Heavy on `FixedMul`/`FixedDiv` | Scalar `FXMUL`/`FXDIV` |

**Who does what in a frame**

| Part | Wolfenstein 3D | DOOM |
| --- | --- | --- |
| CPU (6502 or 65816) | Input, game logic, sprite sort, posting jobs and draw commands | BSP walk, clipping, visplanes, game logic, posting jobs |
| OO-AP | `RAYCAST`, sprite projection | `WALLCOLS`, `PLANEROWS`, sprite projection, `FXMUL`/`FXDIV` for game logic |
| Video card FPGA | Scaled wall columns, sprite columns, solid floor and ceiling | Textured columns and spans with colormap lighting |

**Rules for game use**

- **Game logic must be bit-exact** with the original source, or demo playback desyncs. `FXMUL` and `FXDIV` match `m_fixed.c` exactly, including the arithmetic shift and `FixedDiv`'s `(abs(a)>>14) >= abs(b)` clamp. Wherever game logic reads `finesine`, `finetangent` or `tantoangle`, it reads the original tables, never CORDIC results.
- **Rendering may be approximate.** That is where CORDIC and other faster paths are allowed.
- **Game microcode is an overlay.** `RAYCAST`, `WALLCOLS` and `PLANEROWS` live in a game microcode file loaded at startup, the way a Super FX cartridge carried its own program. The resident math microcode keeps bank 0 (see Control store map).
- **Table space:** DOOM's `finesine` (10,240 entries), `finetangent` (4,096) and `tantoangle` (2,049) take about 65 KB in packed 4-byte mode.

**Precedents**

- Wolfenstein 3D ran on 65816 machines without help: the SNES (1994) and the Apple IIGS (1998). The OO-2 alone is in that class; the OO-1 needs the OO-AP.
- SNES DOOM (1995) split the work between the 65816 and a Super FX 2 coprocessor in the cartridge. It used a rewritten engine, a reduced view and no floor or ceiling textures. OO-2 + OO-AP + video card is the same split.

## Implementation path

The card is built three times (emulator, FPGA, discrete) from one microcode binary. Each build has to pass the previous build's tests before the next starts. Phases are in order, not to a schedule.

```
Each build must match the previous one before the next begins

[0 Spec] --spec reviewed--> [1 Emulator] --vectors pass--> [2 FPGA RTL] --CYCLE-EXACT--> [3 FPGA card] --benchmarks met--> [4 Discrete] --matches FPGA
 this document              golden model                    TTL-shaped modules            on the OO-1 bus                 control board
 microword frozen           microassembler                  sim vs emulator               ooap, BASIC, demos              arithmetic board
                            all microroutines                                                                             memory board
                                                                  In parallel with 3-4:  [OO-2 port: 65816 ooap build, linear 24-bit map]
```

The cycle-exact gate is the one that matters most: once the RTL matches the emulator microcycle for microcycle, every later hardware bug is a wiring or timing bug, not a design bug.

**Gates**

| Gate | Pass criteria |
| --- | --- |
| Spec reviewed | Open questions answered; microword layout and register map frozen |
| Vectors pass | Every microroutine matches the golden model on the full vector suite |
| Cycle-exact | RTL simulation matches the emulator's microword trace and cycle counts |
| Benchmarks met | FPGA card runs APTEST and APBENCH on a real OO-1; GW-BASIC float runs through the card |
| Matches FPGA | Discrete card gives the same results and cycle counts at its own clock speed |

**Phase notes**

1. **Emulator (C++):** a microcycle-level model of every unit in Datapath, driven by the microassembler's binary. It is a bus device in the OO-1 emulator and builds native and WASM like the rest of that system. It is the reference for cycle counts, links directly into the Verilator testbench for trace diffs, and lets you run `ooap` before hardware exists, including in the browser. Offline tools (microassembler, golden model, vector generator) stay in Python and emit files the emulator loads.
2. **FPGA RTL:** one Verilog module per discrete chip group (sequencer, 2901 slice, aligner, LZC, multiplier table, crossbar, address generators). No FPGA-only shortcuts except the DSP multiplier, which keeps the table's timing. Verilator runs the same vectors and diffs traces against the emulator.
3. **FPGA card:** the RTL on a backplane card with level shifters and the 256 KB SRAM. This is where `ooap`, the BDOS functions, the GW-BASIC hooks and the OO-Amp FFT are brought up.
4. **Discrete card, one board at a time:**
   1. Control board first, with the FPGA standing in for the arithmetic and memory boards over the private bus. Prove microcode loading, stepping and branching.
   2. Arithmetic board next, replacing the FPGA's datapath. Run the scalar vectors.
   3. Memory board last. Run the vector jobs and benchmarks.
5. **OO-2 port:** in parallel with phases 3–4. The 65816 library build, the linear bank map and `MVN` transfers. The card hardware does not change. **OO-2 (batch 5):** the card's host interface does change, to the device protocol ([design.md](../design.md#the-oo-ap)); the datapath and the microcode don't.

## Verification and debug

One golden model and one test-vector suite gate every build. The emulator, the FPGA and the discrete card must all match it bit for bit, and must report the same microcycle count for each routine.

**Golden model and vectors**

- **Python reference:** exact MBF32, MBF40 and MBF64 arithmetic using exact rationals, rounded per mode and precision. It is independent of the microcode, so it checks the algorithms, not just the hardware.
- **Test vectors:** random operands plus the edge cases: zero, ±max, smallest exponent, overflow, underflow, total cancellation, alignment of 40 or more bits, round-to-even ties, and every int boundary.
- **Cross-check against GW-BASIC:** run the same vectors through the OO-1 GW-BASIC's own float routines with its test runner (`oodos/gwbasic/test/run6502.cpp`). MBF mode with single precision on must match them bit for bit.
- **Vector jobs:** compared against NumPy (SAXPY, dot product, FFT, matrix multiply) within a stated ULP tolerance, because summation order differs.

**Debug features (in every build)**

| Feature | Use |
| --- | --- |
| Single-step microclock (CONTROL bit 2) | Step one microinstruction at a time from `APMON` |
| UPC readback | See where the card is or where it hung |
| UBRK breakpoint | Halt when the microaddress matches |
| Register and flag dump | A microcode debug routine copies R0–R15, Q and the flags to vector memory |
| Microword trace (emulator and FPGA) | Log every microword with bus values; the FPGA uses its internal logic analyzer |
| Logic analyzer headers (discrete) | Microaddress, D bus, Y bus and flags on 2 × 20 headers |
| Microaddress LEDs (discrete) | Visible on stream; shows the card thinking |

**Benchmarks** (recorded for each build; numbers to be measured)

- Scalar FADD, FMUL, FDIV and FSIN latency as the host sees it, against the software routines.
- SAXPY throughput for 1,000 elements, including the transfers.
- 256-point FFT, start to finish.
- One Mandelbrot frame at 320 × 240.

## Discrete build parts list (estimate)

The discrete card comes to roughly 160–170 ICs on three boards. All counts are planning estimates from memory of the part families; check each datasheet before layout.

| Board | Function | Parts | ICs |
| --- | --- | --- | --- |
| Control | Control store, 8K × 72 | 9 × fast SRAM (8K×8, 15–25 ns) + load counter/latches | 12 |
| Control | Pipeline register | 74F574 × 9 | 9 |
| Control | Sequencer | Am2910, or 74F163/74F157 + SRAM stack | 1–10 |
| Control | Mapping RAM, bank stack, condition mux, element counter | 27C/SST39 flash, 74F151 × 2, 74F163 × 4 | 8 |
| Control | Host interface | 74F245 × 2 (D0–D15, for WIDE grants), 74F574 latches, 22V10 decode (PS0–PS3, /DMA, the memory range), /WAIT and /DREQ drivers, synchronisers | 15 |
| Control | Clock, reset, debug | Oscillator, 74F74, LED drivers, headers | 8 |
| Arithmetic | Mantissa and exponent slices | Am2901 / IDT39C01 × 13, 74F182 × 4 | 17 |
| Arithmetic | Sign bits and flags | 74F189, 74F174, 74F74 | 5 |
| Arithmetic | Byte aligner and sticky | 74F244/74F157 lanes, 74F32 | 22 |
| Arithmetic | Leading-zero counter | 74F148 × 6 | 6 |
| Arithmetic | Multiplier | 2 × 64K×8 ROM + byte-select muxes | 10 |
| Arithmetic | Constant ROM | 5 × 8K×8 ROM | 5 |
| Arithmetic | Load/store crossbar | 22V10 + 74F244 lanes | 10 |
| Memory | Vector SRAM, 256 KB | 8 × 32K×8 SRAM | 8 |
| Memory | Address generators A/B/D + host pointer | 74F283 adders, 74F574 registers, muxes | 24 |

**Notes**

- **Power:** bipolar Am2901s and 74F parts are hungry. Prefer the CMOS IDT39C01 and 74ACT where the timing allows. Budget several amps at 5 V and measure on the first board.
- **Sourcing:** Am2901, IDT39C01 and Am2910 are NOS or pulled parts. Buy spares and test them in a socket before committing a board. All other parts are current production or easy to find.
- **Boards:** three cards on a private ribbon or stacking bus (control, arithmetic, memory). Only the control card touches the OO bus, in a backplane slot or on the expansion bus (see Backplane attachment).
- **Allowed modern parts:** fast SRAM, flash in place of PROM, and 22V10 GALs. A CPLD is allowed only where Open questions says so.

## Open questions and decisions for review

**OO-2 (decided 2026-12-02, batch 5's dispositions):** the OO-2's port is [the plan's batch 5 dispositions](../plans/spec.md#batch-5s-dispositions-2026-12-02),
16 to 21: the card's identity (ID `$51`, class 4, device `$0051`, 256 KB), the JOB command, the microcode as the
protocol's firmware with UCLOAD for overlays, its own registers and TEXT buffer, its class's errors and features, and
the discrete build on a private ribbon. They answer, for the OO-2, the ID byte below ("OAP" dropped), the memory map
(no range), the option ROM (the card's own flash), and slot or expansion bus (a slot). The OO-1's answers below stand
as its record.

- [x] **ROM B split:** replaced (the owner, 2026-11-27): OO-AP is a normal card, module ID 5, with its registers in its own I/O block at `$C280`–`$C2FF`. ROM B is the cartridge, chosen by its address, and OO-AP has no part of it.
- [x] **Game Cart edge pins:** no longer asked (2026-11-27). The 62-pin bus and its cart edge are the first design's; OO-AP plugs into the new bus's 98-pin edge, or the expansion bus.
- [ ] **ID byte:** `$51` (module 5, revision 1, as `$71`, `$92` and `$A3` name theirs), with "OAP" at `$7C`–`$7E` to tell OO-AP from any other card given ID 5. Recommended: confirm both.
- [x] **Vector memory in the memory map:** decided (the owner, 2026-11-27): `$E40000`–`$E7FFFF`, in the region the physical map keeps for cards' memory; the OO-1 reaches 16 KB of it through a window (WINnH `$0E`, BLOCK 16–31), the OO-2 by long address, and a host access the datapath is holding pulls /WAIT.
- [x] **A window onto vector memory under OODOS:** decided (the owner, 2026-11-27): the windows are OODOS's, so the `ooap` library maps a window onto the range, under a contract like OOLIB's W1 contract, designed with the library after 1.0. Until then programs go through VDATA and the transfer framework.
- [x] **OO-2 linear map:** answered by the memory range (banks `$E4`–`$E7`). The new bus carries A16–A23 from the CPU card, so the card needs no bank-byte latch.
- [x] **The DMA channel:** replaced (the owner, 2026-11-27): the first design's DRQ3 and /DACK3 are gone. DMA is by module ID, on channel 4, which the DMA spec gives the OO-AP ([hw/oodos.md, the DMA campaign's decisions](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-dma-campaigns-decisions), open question 6). Vector memory is an endpoint of OODOS's transfer framework, which arms channel 4 with CARD = module 5 for each HOSTIN or HOSTOUT.
- [x] **WIDE on VDATA:** decided (the owner, 2026-11-27): VDATA takes words in a WIDE grant, on the OO-1 and the OO-2 alike.
- [x] **Wait states:** decided (the owner, 2026-11-27): /WAIT, pulled by the card for the memory range's contention and by the expansion bus's bridge for its link, not WAIT0–WAIT3. It is how any card asks on the new bus, it holds before software has found the card, the DMA controller obeys it in a grant, and WAIT0–WAIT3 are a turbo's, slow nothing in the emulator and are cleared by the ROM diagnostics.
- [x] **Option ROM:** decided (the owner, 2026-11-27): no option ROM on the bus; `AP.MC` loads from `A:`. A boot flash on the card that fills the control store at reset is the later choice if a start without a disk is wanted.
- [x] **Slot or expansion bus:** decided (the owner, 2026-11-27): the FPGA card in a slot, if one of the 8 is free (no bridge, no wait states, 5 V from the slot); the discrete build on the expansion bus, with its own supply, since six +5V contacts may not carry its several amps. The expansion bus, when it is designed, must carry what Backplane attachment lists.
- [x] **/IACK poll:** answered by design.md: OO-AP pulls D5 during /IACK with A0 = 0 (IRQL bit 5). Unchanged on the new bus.
- [ ] **Default rounding:** MBF mode (matches GW-BASIC's routines bit for bit) or nearest-even?
- [ ] **FPGA part:** the same family and board style as the video card, so the toolchain and level shifting are reused?
- [ ] **Emulator host:** decided: a C++ device in the OO-1 emulator, native and WASM, built in parallel after phase 1 (the owner, 2026-11-27). Still open: should the microassembler also be C++, so microcode can be edited and reloaded in the browser build?
- [ ] **Shifter in the discrete build:** byte aligner + 1-bit slice shifts (period-correct, about 25 chips), or a CPLD barrel shifter (faster, fewer chips, not period)?
- [ ] **Am2910 vs discrete sequencer:** commit to sourcing the Am2910, or design the 74F version from the start?
- [ ] **Doubles for GW-BASIC:** MBF64's 56-bit mantissa plus the 8 guard bits needs 64 bits: 16 mantissa slices instead of 10, or multi-pass microcode on the 40-bit datapath. Until then GW-BASIC's doubles stay in software.
- [ ] **Video card draw commands:** a scaled-column command (Wolfenstein 3D walls and sprites) and textured column/span commands with colormap lighting (DOOM). These belong in the video card spec; OO-AP only produces their parameters. Approach decided: add them one at a time during the Wolfenstein 3D port, then the DOOM port, and keep the options open until then.
- [x] **Control store size:** decided: 8K words, resident bank plus overlay bank (see Control store map).
- [x] **Attachment:** decided (the owner, 2026-11-27): a normal card on the new bus, module ID `0x5`, DMA by module ID; a backplane slot or the expansion bus is the board design's choice. This replaces the first decision, ROM B through the Game Cart edge connector in an external chassis with a pass-through cart slot. ID `0xF` is the idle bus's, never a card's.
- [x] **Software schedule:** decided (the owner, 2026-11-27): the emulator (milestones 1–5) runs in parallel after phase 1; the `ooap` library, the BDOS function group, GW-BASIC's floats on the card and OO-Amp's FFT come after OODOS 1.0, as additions.
- [ ] **First game target:** decided: Wolfenstein 3D first, then DOOM. Still open: start with a `RAYCAST` demo on the OO-1, or port the Wolfenstein 3D source straight to the OO-2?
- [ ] **Name:** OO-AP (One Off Array Processor) is a working name.
