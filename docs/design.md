# OO-AP Array Processor — Design Document

**Status: draft, AP2 (2026-12-06).** The OO-AP's design: why the card is what it is. It was oo-2's
`hw/expansion/ooap-design.md`, first written for the OO-1 (2026-11-12), brought here with its history ([the
plan, section 2](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#2-what-ooap-owns-and-what-stays-elsewhere)) and rewritten for the OO-2: the OO-1's bus,
its job ring and its host software are gone, and the corrections of [the plan's section
6](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#the-corrections-ap2-makes) are made.

- **The spec** is [spec.md](spec.md): how the card behaves, for every build. Where this document and the spec
  disagree, the spec is the more precise, and this document is brought to match it.
- **The host interface** is contract (a), [contracts/host.md](../contracts/host.md). The other contracts are the
  firmware image, the test vectors and GW-BASIC's reference data, in [contracts/](../contracts/VERSIONS).
- **The machine's side** (module 5, the ID byte `$51`, DP_CLASS 4, DP_DEVICE `$0051`, the device protocol, the
  bus) is oo-2's `hw/design.md`, cited by section as of oo-2 main `b5e8f56`.

## Overview and goals

OO-AP is a microcoded array processor card for the OO-2 (65816), modelled on 1970s attached array processors and
bit-slice FPUs, with exact integer arithmetic beside its floats and a SIMD lane unit beside its float slices (ooap
issue 46). It is built twice from one microcode source: a model in the emulator
(ooe-6502, native and WASM), then an FPGA card (Lattice ECP5, the LFE5U-45F). On the OO-2's bus it is module 5, a card
in a slot that takes the device protocol, class 4.

**Goals**

- Load and store GW-BASIC's own formats, 4-byte MBF singles and 8-byte MBF doubles, plus the 5-byte MBF40 of the
  6502 Microsoft BASICs, so values cross with no conversion. Inside, every value is a 40-bit mantissa.
- Three ways in: low-latency scalar commands (one operation per command, used like an FPU); vector jobs (SAXPY, dot
  product, FFT passes, matrix multiply, and the integer, mask, scan, histogram and filter operations of an array
  processor) that run from on-card memory; and the direct mode, SIMD instructions and prepared programs issued from
  the card's own registers with no ring (ooap issue 46, issue 25's "SIMD mode").
- Exact integer and 16.16 arithmetic on arrays of bytes, halfwords and words, wrapping or saturating, for games,
  OOGS, sound and graphics, typed by the job's format (ooap issue 46).
- One host interface for both builds, versioned as a contract, so the emulator's model and the FPGA card are the
  same card to a program.
- A datapath shaped like period hardware (bit-slice ALU, sequencer, pipeline register, microcode store).
- One microcode binary and one test-vector suite shared by the emulator and the FPGA card.
- Two programs to use it soon: GW-BASIC's singles, and C's `float` (oocc's stage CF).

**Non-goals**

- Full IEEE 754 compliance. IEEE single is supported as a load/store format only.
- Double-precision arithmetic in v1. MBF64 values load and store, but are worked at 32 bits (the plan's question 2).
- Driving the card from a 68k or x86 host, or matching any existing FPU's instruction set.
- Being a general-purpose CPU. The microsequencer runs math routines, not user programs.
- Floats in the lane unit, a divider making several quotient bits a cycle, matrix inverse and conflict detection
  (ooap issue 46's survey: each is rare for the OO-2's programs, or served another way).

## Historical model

OO-AP borrows its overall structure from attached array processors and its internals from 1970s–80s bit-slice FPU design.

- **Attached array processors** (for example the FPS AP-120B, 1976) hung off a minicomputer. The host loaded data into the processor's own memory, posted a job, and fielded an interrupt when it finished. Wide horizontal microcode drove separate arithmetic units in parallel. OO-AP takes from them the vector memory, the job queue and the host/coprocessor split.
- **Bit-slice FPUs** built the arithmetic from 4-bit ALU slices (Am2901/Am2903), a microsequencer (Am2910), a pipeline register on the microword, PROM microcode and lookup tables for multiply and seeds. OO-AP takes from them the Am2901-style mantissa and exponent slices, the Am2910-style sequencer and the pipelined microword.
- **Calculator and FPU algorithms:** shift-and-add CORDIC (HP-35 style) for trig, exp and log; Newton–Raphson for divide and square root.
- **DSPs and SIMD units** (ooap issue 46's survey: TI's C6x, the SHARC, the 56000, SSE, NEON, AltiVec, the Cray-1): exact and saturating integers, packed lanes, masks and select, circular and bit-reversed addressing, guard bits in a multiply-accumulate, and a path for small vectors with no queue. OO-AP takes them in its lane unit, its address units and its direct mode.

Reference: Mick & Brick, *Bit-Slice Microprocessor Design* (1980), for microword design, sequencer use and pipeline
timing. It is cited, never copied: nothing from it, or from AMD's or Lattice's documents, is in this repository, and
the models and tests are written from our own description.

## System architecture

OO-AP is a control section (sequencer, control store, pipeline register) driving a datapath built around two buses.
Sources feed the D bus, the slices compute, and results leave on the Y bus. A front end of its own speaks the device
protocol to the host.

```
One microword drives every unit; data moves on two buses

+----------------+    +-------------------+    +---------------+    +-------------------+
| Host interface |--->| Sequencer         |--->| Control store |--->| Pipeline register |
| OO-2 bus       |    | Am2910 + map RAM  |    | 8K x 72 SRAM  |    | 72-bit microword  |
| own registers  |    +-------------------+    +---------------+    +-------------------+
| OPBUF, TEXT    |           ^ next address        microword fields to every unit |
| device protocol|           +-------------------------------------------------------+
| front end, IRQ |
|                |--->+---------------+ +--------------+ +------------+ +---------------+
|                |    | Vector memory | | Constant ROM | | Multiplier | | Aligner + LZC |
|                |    | 1 MB SRAM     | | CORDIC, seeds| | 32x32, 1 cy| | barrel shift  |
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

Each microword selects one D-bus source, one operation in each slice group, and where the Y-bus result goes, all in
the same microcycle. The host reaches the card only through the host interface: the scalar unit's registers
directly, and everything else through the front end's command ring.

**A vector job, start to finish**

1. The host allocates handles in vector memory (MEM_ALLOC) and fills them by MEM_WRITE, by DMA or the CPU.
2. It puts a JOB command in the protocol's command ring and rings the doorbell. The front end takes it, checks it,
   and the sequencer's idle loop sees a job pending and MAPs the operation to its routine.
3. The routine loads pointers and the element count, then loops: read slots onto the D bus, compute in the slices,
   write results back over the Y bus. Between elements it serves any scalar command the host has written.
4. At the end the front end queues the job's REPLY (its tag, its status, the elements done and the first
   exception's element), and the event raises the interrupt if the host enabled it.
5. The host reads the results back by MEM_READ, or sends another job that uses them in place.

## Number formats

GW-BASIC on the OO-1 is a 6502 translation of Microsoft's GW-BASIC source (oodos 1.x's `oodos/gwbasic/`), and it
keeps GW-BASIC's formats: singles are 4-byte MBF (MBF32), doubles 8-byte MBF (MBF64), integers 16-bit. Those are
the formats that matter most, and the ones a port to the OO-2 keeps. The 5-byte MBF40 of the 6502 Microsoft BASICs
(Applesoft and its relatives) is kept as a load/store format too. Internally every value is unpacked to a 12-bit
exponent and a 40-bit mantissa, with conversions on load and store. A 16.16 fixed-point path, done as integer ops
in the same slices, serves game engines.

The codes and the byte layouts are contract (a)'s ([contracts/host.md, "Formats"](../contracts/host.md#formats)).
The design's reasons:

- **The MBF family** stores a binary fraction between 1/2 and 1 and an excess-128 exponent, with the fraction's
  always-1 top bit replaced by the sign. MBF40 has 32 significant bits (about 9.6 decimal digits), MBF32 24 (about
  7.2), MBF64 56 (about 16.9); all reach about 10^±38. MBF40's byte order is the 6502 BASICs' (exponent first),
  MBF32's and MBF64's GW-BASIC's (mantissa low byte first, exponent last), so values copy across unchanged.
- **The internal value** has a 12-bit two's-complement exponent, whose extra range holds intermediate overflow and
  underflow until the value is packed, and a 40-bit mantissa: bits 39–8 are 32 significant bits (bit 39 the leading
  1), bits 7–0 guard, round and sticky. The sign is kept beside the slices. The widths fit bit-slices exactly:
  3 × 4-bit slices for the exponent and 10 × 4-bit slices for the mantissa.

**Rules**

- **Rounding:** two modes, set in CONTROL. *MBF* matches GW-BASIC's own routines (`res/math1.s` and its neighbours
  in oodos 1.x's `oodos/gwbasic/`). *Nearest-even* is for numeric work. **MBF is the default:** CONTROL is `$02`
  after a reset (the plan's question 1).
- **Single-precision mode:** CONTROL bit 7 rounds every result to 24 bits, as GW-BASIC rounds a single after each operation. Rounding to 32 bits and then again on the MBF32 store would give different answers from GW-BASIC's software now and then, so a program working in singles sets this bit.
- **Doubles (v1):** an MBF64 load rounds to 32 bits and sets INEXACT if bits were lost; a store pads with zeros. GW-BASIC keeps its software double routines until the card does doubles in full.
- **Overflow and underflow:** the MBF formats have no infinity, NaN or denormals. Overflow saturates to ±max and sets OVF. Underflow flushes to zero and sets UNF.
- **IEEE input:** infinity and NaN set OPERR and convert to ±max and zero respectively. Denormals flush to zero.
- **Float → int:** truncation and floor modes. Out-of-range values saturate and set OPERR.
- **Decimal:** FTOA and ATOF are microcode routines that write or read ASCII digits, in the scalar unit's TEXT buffer or, in a job, in vector memory. They are the slowest part of BASIC on the host and the best candidate for offload.

## Datapath

The datapath is 13 Am2901-style 4-bit slices (3 for the exponent, 10 for the mantissa) on a shared D input bus and Y output bus. Around them sit a barrel shifter, a one-cycle multiplier, a constant ROM and a leading-zero counter, and beside them the lane unit. Every unit is fed directly by microword fields. There is no instruction decode in the datapath. The FPGA has room for what the discrete card couldn't afford (ooap issue 46, D6): the ECP5's DSP blocks give a 32 × 32 product in a cycle, and a 40-bit barrel shifter is a few hundred LUTs.

| Unit | Function | In the FPGA |
| --- | --- | --- |
| Mantissa slices | 40-bit ALU (add, subtract, AND, OR, XOR), Q register, 1-bit up/down shift | 2901 behavioural model × 10 |
| Exponent slices | 12-bit add, subtract, compare; constant input from the microword | 2901 model × 3 |
| Register file | 16 floats: R0–R7 host-visible, R8–R11 the scalar unit's scratch, R12–R15 the jobs' scratch | Inside the slice models |
| Barrel shifter (the aligner) | Shift the D bus 0–40 bits left or right in one cycle; bits shifted out set sticky | About 500 LUTs |
| Leading-zero counter | Count of leading zeros on Y, for normalize | Priority encoder |
| Multiplier | 32 × 32 → 64-bit product in one cycle; MSEL puts a part of it on D | 4 DSP blocks |
| Lane unit | 64-bit SIMD: 8, 4 or 2 lanes of integer add, saturate, min and max, compare and select, logic, shifts, multiply (with FixedMul's part), shuffle, lookup, a fused multiply-add-shift, reductions, xorshift | About 3 k LUTs and 8 DSP blocks |
| Address units | A, B and D: element widths of 1, 2, 4 and 8 bytes, 20-bit byte indices, 16-bit strides, rows with a pitch, circular and bit-reversed modes, each held to its handle | A few hundred LUTs |
| Constant ROM | CORDIC tables, π, ln 2, divide and sqrt seeds, powers of ten | Block RAM |
| Load/store crossbar | Maps memory byte lanes to sign, exponent and mantissa fields by format code | Mux |
| Flags | Z, N, C, V, normalized (bit 39), exponent sign, sticky, loop zero, host and job requests | Registers |

**The register file's split** (the plan's question 6): a scalar command can run between a job's elements, so the
registers are split: a scalar routine never writes R12–R15, and a job's routine keeps nothing in R8–R11 across an
element's end (it may use them within an element: the owner, 2026-12-19). The microassembler checks the scalar
side.

**Shifting**

- Alignment for an add: the exponent difference is computed in the exponent slices, and the barrel shifter takes the mantissa that many bits in one cycle. Differences of 40 or more set sticky alone.
- Normalize: the leading-zero count goes to the barrel shifter, left, in one cycle. The exponent slices subtract the same count.
- So an add's alignment and normalize are a cycle each, not a byte step and then up to seven 1-bit steps: FADD goes from about 16 microcycles to about 8 (an estimate).

**Multiply**

The multiplier gives the whole 32 × 32 product of its two latches in one cycle, and each microword names the part it puts on D (MSEL, with DSRC's product): the top 40 bits for a mantissa (the rest into sticky, so rounding stays exact), bits 47-16 for FixedMul, the low 32 for an integer multiply, or the top 32. The part is named in each word, so there is no placement latch for a served scalar command to disturb. FMUL and FXMUL go from about 30 microcycles to about 8 (estimates). The 8 × 8 table it replaces was the discrete card's economy.

**Divide, square root, transcendentals**

- **Divide** has a step of its own, DSTEP: the slices add or subtract by the last word's sign, with the carry-in to match, and shift the quotient bit into Q, one bit a microcycle, as classic bit-slice dividers do. FXDIV goes from about 95 microcycles to about 45 (estimates), and FDIV, FSQRT and integer divide gain the same way.
- **Square root and the transcendentals** are microcode routines built on the units above (see Microcode and sequencer).

**The lane unit** (ooap issue 46, D5)

Vector memory is 64 bits wide, so every access already brings in eight bytes; a unit as wide works on all of them at once. Byte work runs eight times faster than one element at a time, halfwords four times and words twice, before counting the microcode it saves. It runs the integer and fixed-point jobs' element-wise operations from the ring with no microcode, streaming slots between the address units, and every direct-mode instruction. Each lane can multiply, then add, then shift and saturate in one pass, which covers the common fused patterns (mix, scale and offset, lerp, FixedMul then add) with no trip to memory between. Its results are bit for bit what the same operation gives element by element.

## Microcode and sequencer

A 72-bit horizontal microword drives the whole card from an 8K-word writable control store: a resident math bank
plus an overlay bank that a program loads. An Am2910-style sequencer steps it, with a pipeline register on the
microword output. The resident bank is the card's firmware, in its own flash: the card starts with it, and a fixed
routine is a new firmware image sent by the protocol's update, with no ROM to reburn.

**Microword (72 bits)**

| Field | Bits | Drives |
| --- | --- | --- |
| SEQ | 4 | Sequencer instruction: the Am2910's sixteen (JZ, CJS, JMAP, CJP, PUSH, JSRP, CJV, JRP, RFCT, RPCT, CRTN, CJPP, LDCT, LOOP, CONT, TWB) |
| COND | 4 | Condition select: Z, N, C, V, normalized, exponent sign, exponent zero, sticky, element count zero, host command, job pending, Q0, pointer A's element index odd (AODD; it was the packed half), halt request, always, never |
| NEXT / IMM | 12 | Branch target, or an immediate value for the D bus, the constant ROM address or a counter load |
| MI | 9 | Mantissa slices: source, function, destination (2901 I0–I8) |
| EI | 9 | Exponent slices: source, function, destination |
| A, B | 4 + 4 | Register file addresses (shared by both slice groups) |
| DSRC | 3 | D bus source: none, vector memory, host operand buffer, constant ROM, multiplier, aligner, immediate, LZC |
| ALIGN | 3 | Barrel shifter direction and amount source (microword, exponent difference, LZC), 0–40 bits |
| CARRY | 3 | Carry-in (0, 1, C) and shift fill (0, 1, sticky, this cycle's carry out, this cycle's F's top bit) |
| MSEL | 4 | With DSRC's product, the part of the 32 × 32 product on D; otherwise the sign unit (DSTEP and TSTLT among its codes) |
| VMEM | 4 | Vector memory read/write by the unit's element width, pointer select (A, B, D), step by stride, rows, LDPTR |
| HOST | 4 | One bit latches the flags; the other three write OPBUF or TEXT, end a scalar command (DONE), report an error (ERR), clear sticky, end a job's element (ENDEL) or end the job (JOBEND) |
| BANK, BRK, RSEL, spare | 5 | 1 bit BANK (high microaddress bit: bank 0 resident, bank 1 overlay); 1 bit BRK, a microcode breakpoint; 2 bits RSEL (the A and B addresses from REGSEL's nibbles); 1 reserved |

The exact bit positions, and each field's codes, are [the spec's section 8](spec.md#8-the-microcode-engine).

**Sequencer**

- Behaves like an Am2910: its sixteen instructions, a 12-bit microaddress (plus BANK for 8K words), a 5-deep return stack and a 12-bit loop counter.
- A **mapping RAM** (512 × 13), loaded with the microcode, turns a host scalar opcode (for CJV) or a job opcode (for JMAP) into a routine's entry address.
- A separate 16-bit **element counter** counts vector jobs, because the 2910 counter is only 12 bits.
- **Pipelining:** conditions sample the flags from the previous microcycle. The microassembler enforces the one-cycle delay, so the emulator, the RTL and the FPGA card all run the same binary.
- **Clock targets:** emulator — the card's clock modelled exactly; FPGA 25 MHz.

**Microroutines** (cycle counts are design estimates; the microcode's measured counts replace them)

| Routine | Method | Est. microcycles |
| --- | --- | --- |
| FADD, FSUB, FCMP | Align, add, normalize, round, on the barrel shifter | \~8 |
| FMUL | One-cycle 32 × 32 product, its top 40 bits | \~8 |
| FDIV | Non-restoring division by DSTEP, 1 bit per cycle (2901 Q register) | \~45 |
| FSQRT | Non-restoring square root | \~80 |
| FINT, FTRUNC | Shift + normalize; floor or truncate | 10–20 |
| FXMUL | 16.16 multiply: the product's bits 47-16 | \~8 |
| FXDIV | 16.16 divide by DSTEP, with `FixedDiv`'s overflow clamp and its answers where id's has none | \~45 |
| FXRECIP | `0xffffffff / x` (DOOM's `dc_iscale`, sprite scales) | \~40 |
| FATAN2 | Circular CORDIC in vectoring mode; gives angle and magnitude together | \~500 |
| FSIN, FCOS, FATAN | Range reduction + 32-step circular CORDIC | \~500 |
| FEXP, FLN | Range reduction + hyperbolic CORDIC | \~600 |
| FTOA, ATOF | Powers-of-ten table + digit loop | 1,000–1,500 |
| SAXPY (per element, floats) | Load, FMUL, load, FADD, store | \~25 |
| Integer and fixed jobs (per slot) | The lane unit, streaming | \~1 |

**Toolchain**

The microassembler, `uasm.py`, is Python, in this repository's `tools/` (the owner's decision 3). It has symbolic
field names, macros (`.macro`), and checks of the pipeline's one-cycle delay, the register file's split and the
stack's depth; normalize and round are routines the microcode calls (`norm` and `round`, `ucode/prim.uc`), not
macros. It emits a `.MC` image for the firmware, the emulator, the FPGA and the control store, plus a listing that maps each microaddress back to its
source line. A slow Python microcode simulator, `usim.py`, proves a microcode release against the vectors here,
before any consumer takes it (the plan's question 15).

**Control store map (8K words)**

The control store is 8K × 72, split into two 4K banks by the BANK bit. Bank 0 holds the resident math microcode: the card's firmware image, filled from its flash at power-on. Bank 1 is an overlay that a program loads for itself by UCLOAD, the way a Super FX cartridge carried its own code. The overlay is the program's own (ooap issue 29): a game writes its overlay with the SDK's tools and ships it in its bundle; ooap ships only a small example (`ucode/examples/`) for its tests.

*Bank 0: resident (the firmware image)*

| Microaddress | Block | Example code that lives here |
| --- | --- | --- |
| `$0000`–`$00FF` | Kernel | Reset, idle loop, MAP dispatch, the job runner, JOB's arguments and pointer setup, the REPLY, the scalar command check between elements, error trap |
| `$0100`–`$02FF` | Primitives | Unpack and pack for each format, align, normalize, round (both modes), sticky, overflow and underflow saturation. Every other block calls these |
| `$0300`–`$05FF` | Scalar float | FLD, FST, FADD, FSUB, FCMP, FMUL, FDIV, FSQRT, FINT, FTRUNC |
| `$0600`–`$07FF` | Fixed point and integer | FXMUL, FXDIV, FXRECIP (bit-exact with `m_fixed.c`), 32-bit integer multiply and divide, int ↔ 16.16, the call table's integer entries |
| `$0800`–`$0AFF` | Transcendentals | Circular and hyperbolic CORDIC cores, range reduction, FSIN, FCOS, FATAN, FATAN2, FEXP, FLN |
| `$0B00`–`$0DFF` | Vector jobs | Shared element loop (widths, strides, rows, COUNT), the float formats' VADD…VCLAMP, VSUM, VDOT, VMAX/VMIN, VGATHER, VCONV, VPOLY, MATMUL, MAT4; scatter, scan, histogram, compress, expand, VCROSS (the lane unit takes the integer formats' element-wise work) |
| `$0E00`–`$0EFF` | Signal and text | FFTPASS, BITREV, FTOA, ATOF |
| `$0F00`–`$0FFF` | Debug and self-test | Register and flag dump, breakpoint handler, microcode checksum, SELFTEST's slice tests |

*Bank 1: overlays (one loaded at a time; job opcodes `$80`–`$BF`). Each is its program's own, not ooap's: the rows below are examples of what a program's overlay might hold.*

| Overlay | Example code that lives here |
| --- | --- |
| `WOLF.MC` (Wolfenstein's port) | `RAYCAST`: per-column setup from `finetangent`, the DDA loop over x and y intercepts with tile fetch, door half-tile hits from `doorposition[]`, push-wall offsets, `CalcHeight` (FixedByFrac rotate + one divide), texture column and side. `SPRITEPROJ`: the `TransformActor` math for every actor in one job. Later, a builder that writes scaled-column draw commands straight into a list for the video card |
| `DOOM.MC` (DOOM's port) | `WALLCOLS`: `R_RenderSegLoop` column math (texture column, `dc_iscale`, top/bottom stepping). `PLANEROWS`: `R_MapPlane` with its height cache. `SPRITEPROJ` for `R_ProjectSprite`. Exact `R_PointToAngle` / `R_PointToDist` through `SlopeDiv` + `tantoangle`. Batched game-logic helpers such as `P_InterceptVector` and `P_AproxDistance` |
| Others (examples) | `AMP.MC` for OO-Amp: windowed FFT, magnitude, log scaling, peak hold. `DEMO.MC` for video demos: Mandelbrot row iteration, 3D transform + perspective divide, plasma tables |

**Bank rules**

- Overlay code calls bank 0 through the call table at `$0080`–`$00FF` only, never a routine's own address, so a firmware update keeps every shipped overlay working (ooap issue 29; contracts/firmware.md); bank 0 never calls into bank 1. The sequencer's return stack gets a 1-bit bank stack beside it so far calls return to the right bank.
- The mapping table is SRAM (512 × 13: one entry per scalar opcode, one per job opcode), filled from the firmware image. Each overlay file carries entries for opcodes `$80`–`$BF` only, so an overlay brings its own entry points.
- **One overlay bank** (the plan's question 5): 8K words, bank 1 the only overlay, so BANK stays one bit. UCLOAD's bank 2 and 3 are refused.
- Loading a 4K overlay moves about 36 KB through DP_DATA, by DMA a word a cycle: a few milliseconds. Load it when a program starts, not per frame.
- VER reports the hardware's and the resident microcode's revisions; DP_FWVER the host contract the firmware implements.

## Vector memory and jobs

The card has 1 MB of its own SRAM, organised as 128K 8-byte slots (ooap issue 46: it was 256 KB). All of it is the
host's, named by the device protocol's handles; the host sends jobs as JOB commands in the protocol's command ring,
and the card runs them in order with no host involvement.

**Vector memory**

- 1 MB is 131,072 slots of 8 bytes, DP_MEMSIZE 16: the same eight SRAM parts as 256 KB, in a larger size, with two
  more address lines. Doom's largest level fits in 256 KB; images (a 320 × 200 screen is 64 KB), sound buffers and
  BASIC programs' arrays use the rest.
- An element is 1, 2, 4 or 8 bytes, by JOB's WIDTHS for each operand. MBF40 uses bytes 0–4 of a slot and MBF64 all
  8; 4-byte elements sit two to a slot, so a GW-BASIC single array sits densely, and a byte array is pixels, 8-bit
  sound or a tile map.
- The datapath side is 64 bits wide (8 × 128K×8 SRAM), so a whole slot moves in one access. A memory controller
  shares it: about three accesses a microcycle with 10 ns parts (an estimate to confirm at the board), the first the
  datapath's and the rest the front end's (the direct mode's writes, DP_DATA's transfers, the lane unit's
  streaming), so a transfer can run beside a job and a program double-buffers.
- **The host side is handles,** never addresses: MEM_ALLOC names one (its size rounded up to a slot), MEM_WRITE and MEM_READ fill and read it through DP_DATA, MEM_COPY and MEM_FILL work inside vector memory, and CHECKSUM checks what came. The card places handles where it likes. There is no address range, no aperture and no data port of the card's own.
- Three address units (A, B, D) each hold a 20-bit byte index, the element width, a 16-bit signed stride in
  elements, a row's start and its pitch, and a mode: linear, circular (wrapping at its handle's end, for a filter's
  delay line or a sound buffer) or bit-reversed (an FFT's reorder as it loads). Strides allow columns, every other
  element (real and imaginary parts) and reversed arrays; rows make a 2-D job a 1-D loop in microcode, and a
  transpose a VCOPY with the strides swapped.

**JOB** (the protocol's class command `$20`, 44 bytes from ooap issue 46) carries the operation, FLAGS (accumulate,
complex, saturate, unsigned), the element widths and the addressing modes, the format, COUNT and ROWS, the scalar
register, a 16-bit parameter, and for each of three operands a handle, a first element, a stride and a row pitch.
Its layout, its checks and its REPLY are [contracts/host.md, "JOB"](../contracts/host.md#job-20-len-44); how it runs
is [the spec's section 7](spec.md#7-jobs-and-overlays). The design's choices:

- **Jobs are commands, not a ring of the card's own.** The protocol's ring gives the order, the tags and the REPLY
  that the OO-1's HEAD, TAIL, DONE_TAG and FAIL_TAG gave, and keeps jobs and transfers in one order.
- **The format decides the arithmetic** (ooap issue 46, D3): VADD on INT32 or FIXED is an exact integer add, as on
  every SIMD unit, so one set of operations serves every type and the table stays half the size. C and game logic
  wrap; sound and pixels saturate (FLAGS' SAT); GW-BASIC must see an overflow to raise its error, which the
  saturating form reports.
- **A job runs to its end** (the plan's question 8): an exception saturates or flushes that element and is
  reported in the REPLY with its element, so a long job is never half done for one overflow.
- **A job's mode is CONTROL's at its start** (question 9), so a scalar client that changes the mode can't change a
  job under way.
- **An error before it runs** (a bad operation, a run past a handle's end) writes nothing.

**Job opcodes:** the table is [contracts/host.md, "Job operations"](../contracts/host.md#job-operations), `$01`
VCOPY to `$7F` SYNC, renumbered in place by ooap issue 46 where it helps (nothing had shipped). Beside the float
operations it has what other array processors offer: compare and select, scatter, prefix sum, histogram, compress
and expand, shifts and logic, FIR and biquad filters, ramps, random numbers, an exact 2-D cross product and later a
sort. VFXMUL and VFXDIV are gone: VMUL and VDIV on FIXED are FixedMul and FixedDiv. `$80`–`$BF` are an overlay's,
numbered by each overlay as it likes: a game's port might put RAYCAST or WALLCOLS there in its own `WOLF.MC` or
`DOOM.MC` (see Game workloads). The OO-1's `$F0` and `$F1`, HOSTIN and HOSTOUT, are gone: data moves by the protocol.

## Host interface

The host interface is contract (a), [contracts/host.md](../contracts/host.md), on oo-2's device protocol: module
5's 4 KB block at `$F85000`, the card's own registers in its first 128 bytes, the protocol's registers at
`+$080-$0BF`, its command ring at `+$400` and its event ring at `+$800`.

**The scalar unit stays registers** (`$01-$0F`, PRECMD at `$10`, UPC and UBRK, and the 32-byte TEXT buffer at
`$40-$5F`), at the OO-1's offsets, because an FPU-style operation is a handful of bus accesses and must never queue
behind a job. **The direct mode is registers too** (`$30-$3F` and `$60-$78`, ooap issue 46). Everything else (jobs,
data, overlays, the direct mode's programs) goes through the protocol's rings.

| Way in | How a program reaches it | Good for | Fixed cost a use (estimate) |
| --- | --- | --- | --- |
| Scalar | OPBUF, CMD or PRECMD, STATUS | one operation, like an FPU: GW-BASIC, C `float`, FixedMul | about 70-80 CPU cycles a call, nearly all of it the bus |
| Ring jobs | a JOB in the command ring, through OODOS | whole arrays, FFTs, level loads, anything that must sit in order with transfers | 130-250 µs through an OODOS call |
| Direct | DIN, DOP or DRUN, DSTAT, DWIN | small vectors and small questions that need an answer now | about 2-3 µs, plus about 1 µs a 16-bit word moved |

**Why a direct mode** (ooap issue 25's "SIMD mode"): a ring job is 16-44 bytes copied into the ring, a doorbell, a
reply to find and read, and under OODOS a system call around it, so it can't answer in issue 25's 10 µs. A CPU's
SIMD unit is fast for small vectors because its instruction is issued from a register with no queue and its operands
are already in registers. The direct mode gives the OO-AP both, with the lane unit behind them:

- sixteen vector registers on the chip, which a program fills through a port (DIN) and reads through a window
  (DWIN) that has no side effect on reading, as the card's registers never do;
- a SIMD instruction issued by writing DOP's last byte;
- prepared programs, defined once through the ring (PROG_DEF) and checked then, which run a whole question with one
  store to DRUN, or by themselves when DIN fills their input register. A step may be a job, built-in or an
  overlay's, on the vector registers, so a multi-step question (Doom's sight walk, or "transform, cull, count") runs
  with one store from the CPU, and its results stay on the chip, as on a vector machine.

A SIMD instruction or a prepared program costs about 2-3 µs fixed, set almost entirely by the CPU's own bus
accesses. Lane instructions run beside a ring job; a direct program's job waits for a running ring job to end
(D4), since a job holds the address units and R12-R15 for its whole length, and the holder, who owns both paths
while it holds the card, keeps long jobs out of the ring while it asks. The registers are one set per card: OODOS's
`AP_DIRECT` gives them to one program, whose threads take turns. The registers, the errors, the resets and the order
between the paths are [contracts/host.md, "The direct mode"](../contracts/host.md#the-direct-mode-04).

**PRECMD** (`$10`) saves the CMD store on a command sent again and again: a write to OPBUF's last byte starts it.
A FixedMul is then four word stores, a poll and two word loads, about 70 CPU cycles, of which the bus takes about 65
whatever the card does.

**Scalar command flow (FPU-style use)**

Scalar commands work register-to-register or between a register and OPBUF. One example: `R1 = A + B` in GW-BASIC
singles, with FMT = 6 (MBF32) and CONTROL's SINGLE set.

1. Write A's 4 bytes to OPBUF, REGSEL = `$10`, CMD = FLD (R1 = OPBUF).
2. Write B to OPBUF, CMD = FADD (R1 = R1 + OPBUF).
3. REGSEL = `$01`, CMD = FST (OPBUF = R1). Poll STATUS until BUSY clears, then read 4 bytes.

That is about 20 bus accesses, each with the I/O wait state: about 11 µs at the OO-2's 10.23 MHz, fewer with 16-bit
stores into OPBUF. Writing CMD sets BUSY in the host's clock domain at once, so a poll right after a command can
never read a stale "not busy".

**What the OO-2 changed from the OO-1's design**

| | The OO-1's | The OO-2's |
| --- | --- | --- |
| Identification | ID byte `$51`, and "OAP" at `$7C-$7E` | ID byte `$51` at `+$7F`; DP_CLASS 4, DP_VENDOR `$4F4F`, DP_DEVICE `$0051`; "OAP" dropped |
| Scalar unit | registers at `$00-$0F`; FTOA and ATOF in vector memory at VADDR | the same registers at the same offsets (`$00` reads `$FF`); FTOA and ATOF in TEXT |
| Vector memory | VADDR, VDATA and a memory range at `$E40000` | handles; no range, no port |
| Jobs | 16-byte descriptors in a ring in vector memory; HEAD, TAIL, DONE_TAG, FAIL_TAG | JOB commands in the protocol's ring; the REPLY |
| Moving data | HOSTIN and HOSTOUT jobs on VDATA | MEM_WRITE and MEM_READ on DP_DATA, by DMA (channel 4 under OODOS, WIDE) or the CPU |
| Microcode | UCODE, UADDR, MAPIDX, MAPDATA, loaded from `A:AP.MC` at boot | the protocol's firmware, in the card's flash; overlays by UCLOAD |
| Interrupt | STATUS bit 4 | IRQL bit 5: DP_ISR's events, and the scalar unit's through DP_ISR's OWN |
| Versions | VER, reported, never checked | DP_FWVER, the host contract's version, tested `>=`; DP_FEATURES's bits |

**The front end** (the plan's question 12) is the part that speaks the protocol: the registers at `+$080-$0BF`,
the rings, the handles and their allocator, DP_DATA and its DMA requests, the firmware's two images and their
update. The microcode doesn't run it: it is too slow a place for a ring parser and would cost control store.

- **The FPGA card:** the FPGA's own logic, or a small soft core in it, designed with the RTL. It must answer the
  bus within the I/O wait state and keep answering while the firmware restarts, as the protocol asks.
- **Either way,** logic or soft core, the front end hands the datapath its work through the same two paths the
  OO-1's host had: the scalar registers, and a job's arguments and a "job pending" condition. So the microcode is
  the same in the model and on the card.

## On the bus

- **A card in a slot,** module 5. Its block is chosen by the bus's module select on an I/O cycle, and it decodes
  A0–A11. It needs no memory range, no aperture and no option ROM: the resident microcode is in the card's own
  flash, as the protocol's firmware.
- **DMA by module ID:** the card asks on /DREQ, answers the controller's poll on its own data line, and is named in a
  grant by its ID; any channel whose CARD names module 5 serves it, which under OODOS is channel 4 (CARD `$15` with
  WIDE). DP_DATA takes words, so a WIDE grant moves a word a cycle.
- **Wait states:** none in a slot within the I/O wait state; the card pulls /WAIT only where its front end must.
- **The interrupt:** IRQL bit 5, its vector IVBASE + 20, first in the bus's fixed priority.
- **The backplane's BR0–BR2** stay reserved for a bridged expansion bus; the card uses none of them.
- **The bus is 5 V only.** The FPGA card uses 74LVC245-class level translation, as the video card does.

The bus's own signals and timing are oo-2's (`hw/design.md`, "Module decode", "DMA", and the bus's wait states).

## Host software

All of it is other repositories', each pinned to a release of this one ([the plan, section 4](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#4-version-tracking-and-pins)):

- **OODOS 2.x's device group `$15`** (oodos, APD2, its own plan first): open and close, the scalar calls, JOB,
  MEM_ transfers on channel 4 and UCLOAD, under D10's rules for device groups. Programs reach the card through it,
  since OODOS owns the cards and their rings.
- **C's `float`** (oocc's stage CF): the card's path in the C library, which checks DP_FWVER and the features at
  start-up and falls back to its software float when the card is absent or too old.
- **GW-BASIC's floats on the card,** when GW-BASIC is ported to OODOS 2.x.
- **The ROM:** its card list, its monitor (the plan's section 10 shows a scalar FMUL typed at it), and diagnostics
  stage 11's class tests (oo-2).
- **Tools:** `APTEST` (diagnostics and the test vectors), `APBENCH` (benchmarks) and `APMON` (single-step,
  breakpoints, the microcode and register dump), written with the device group.

**Users**

- **GW-BASIC:** float add, subtract, multiply, divide, SQR, SIN, COS, TAN, ATN, EXP, LOG, STR$ and VAL route to scalar calls for singles, with no format conversion (MBF32, single-precision mode on). Doubles stay in GW-BASIC's software routines for now. STR$ and VAL need FTOA and ATOF to follow GW-BASIC's own number formatting (`p1/fout.s`, `p1/fin.s`). Per-operation offload gains little in an interpreter (about 1.8× on the ASCII Mandelbrot benchmark), so the real wins are whole loops on the card. Optional Dartmouth-style `MAT` statements (`MAT A = B * C`, `MAT A = B + C`, `MAT A = (K) * B`) map onto MATMUL, VADD and VSCALE. The transcendentals are CORDIC's, so their printed digits differ from GW-BASIC's software (the plan's question 10).
- **C:** `+ - * /`, the conversions and `math.h` for `float`, in IEEE binary32 with nearest-even and SINGLE.
- **GW-BASIC arrays:** 4 bytes a single, 8 a double, 2 an integer. Single arrays use 4-byte elements (two per slot) and double arrays one slot each, so MEM_WRITE and MEM_READ copy both with no repacking. Integer (`%`) arrays are INT16 elements, 2 bytes each, worked exactly; an overflow saturates with SAT and is reported, so GW-BASIC can raise its error.
- **OO-Amp:** a 256-point FFT spectrum display through BITREV + FFTPASS + VMAX.
- **Video demos:** MAT4 for 3D wireframes; Mandelbrot rows as vector jobs. Games: Wolfenstein 3D and DOOM-style engines (see Game workloads).
- **OOUI:** nothing required. Scaled layout arithmetic can use scalar calls if it is ever needed.

## Game workloads: Wolfenstein 3D and DOOM

Both engines use integer 16.16 fixed-point math with no floating point at all, so they run on OO-AP's fixed-point ops, not the MBF formats. Wolfenstein 3D comes first, since the card can do its whole ray cast as a single job. DOOM follows as a stretch goal. Video card draw commands are added as each port needs them, starting with Wolfenstein's scaled column. The game overlays wait for the owner (the plan's AP10).

**Sources:** id released the Wolfenstein 3D source on 21 July 1995 under a proprietary license, and later under GPL-2.0-or-later ([id-Software/wolf3d](https://github.com/id-Software/wolf3d)). The DOOM source (linuxdoom, id-Software/DOOM on GitHub) came out in 1997 and has been GPL since 1999. Neither license covers the game data, so use the shareware episodes or copies you own.

**Wolfenstein 3D** (`WL_DRAW.C`, `WL_DR_A.ASM`, `WL_SCALE.C`)

| Engine stage | What it does | On OO-AP |
| --- | --- | --- |
| Ray cast (`AsmRefresh`) | One ray per view column. Steps (DDA) through the 64 × 64 `tilemap` using 16.16 x/y intercepts from `finetangent` (3,600 fine angles) | `RAYCAST` job: the whole frame in one job |
| Wall height (`CalcHeight`) | Rotates the hit point by viewcos/viewsin with `FixedByFrac`, then `heightnumerator / distance` | Inside `RAYCAST` |
| Doors, push walls | Half-tile intercepts from `doorposition[]`; moving-wall offset | Host copies door positions into vector memory each tic |
| Wall drawing (`ScalePost`, compiled scalers) | Scales a 64-texel strip to the wall height | Video card scaled-column command, not OO-AP |
| Sprites (`TransformActor`, `ScaleShape`) | Rotate into view, project, clip against `wallheight[]` | One `VMUL` on FIXED + `VFXRECIP` job over all actors |
| Game logic | Tile-based movement, `CheckLine` sight checks | Stays on the CPU; very little math |

**RAYCAST job (`$80`)**

- **Inputs:** the tile map (4,096 bytes, packed) and a door table in vector memory, each a handle; player x and y (16.16) and view angle in R0–R2; the column count in COUNT; per-column angle offsets in A's handle.
- **Output, one slot per column:** wall height, tile hit, texture column (0–63), side (N/S/E/W or door), and distance (used for sprite clipping).
- **Then the host** sends one scaled-column draw per column to the video card and draws sprites back to front.
- **Cost:** a few microcycles per grid step plus one divide per column. The emulator will measure it.

**DOOM** (linuxdoom `r_*.c`, `p_*.c`, `m_fixed.c`)

| Hotspot | Math | On OO-AP |
| --- | --- | --- |
| `FixedMul`, `FixedDiv` | 32 × 32 → 64-bit product shifted right 16; 64 ÷ 32 with an overflow clamp | Scalar `FXMUL`, `FXDIV`, bit-exact (with PRECMD); batched, `VMUL` on FIXED in the lane unit, two a microcycle |
| `R_RenderSegLoop` | Per column: texture column = `rw_offset − FixedMul(finetangent[angle], rw_distance)`; `dc_iscale = 0xffffffff / rw_scale` | `WALLCOLS` job, one per seg |
| `R_MapPlane` | Per row: distance, xstep, ystep, starting fractions (about 5 `FixedMul`s) | `PLANEROWS` job, one per visplane |
| `R_PointToAngle`, `R_PointToDist` | Octant + `SlopeDiv` + `tantoangle[]` | Exact table version through `VGATHER`; CORDIC `VATAN2` only where rendering can be approximate |
| `R_ProjectSprite` | Rotate by viewcos/viewsin; `xscale = FixedDiv(projection, tz)` | `VMUL` on FIXED + `VFXRECIP` over all vissprites |
| `R_DrawColumn`, `R_DrawSpan` | Per-pixel texel fetch through the colormap | Video card column and span commands, not OO-AP |
| BSP walk, clipping, visplanes | Branch-heavy | CPU |
| Game logic (`P_InterceptVector`, `P_CheckSight`, thrust) | Heavy on `FixedMul`/`FixedDiv` | Scalar `FXMUL`/`FXDIV` |

**Who does what in a frame**

| Part | Wolfenstein 3D | DOOM |
| --- | --- | --- |
| CPU (65816) | Input, game logic, sprite sort, posting jobs and draw commands | BSP walk, clipping, visplanes, game logic, posting jobs |
| OO-AP | `RAYCAST`, sprite projection | `WALLCOLS`, `PLANEROWS`, sprite projection, `FXMUL`/`FXDIV` for game logic |
| Video card FPGA | Scaled wall columns, sprite columns, solid floor and ceiling | Textured columns and spans with colormap lighting |

**Rules for game use**

- **Game logic must be bit-exact** with the original source, or demo playback desyncs. `FXMUL` and `FXDIV` match `m_fixed.c` exactly, including the arithmetic shift and `FixedDiv`'s `(abs(a)>>14) >= abs(b)` clamp. Wherever game logic reads `finesine`, `finetangent` or `tantoangle`, it reads the original tables, never CORDIC results.
- **Rendering may be approximate.** That is where CORDIC and other faster paths are allowed.
- **Game microcode is an overlay.** `RAYCAST`, `WALLCOLS` and `PLANEROWS` live in a game microcode file loaded at startup by UCLOAD, the way a Super FX cartridge carried its own program. The resident math microcode keeps bank 0 (see Control store map).
- **Table space:** DOOM's `finesine` (10,240 entries), `finetangent` (4,096) and `tantoangle` (2,049) take about 65 KB as 4-byte elements.

**Precedents**

- Wolfenstein 3D ran on 65816 machines without help: the SNES (1994) and the Apple IIGS (1998). The OO-2 alone is in that class; the OO-AP takes the ray cast off its CPU.
- SNES DOOM (1995) split the work between the 65816 and a Super FX 2 coprocessor in the cartridge. It used a rewritten engine, a reduced view and no floor or ceiling textures. OO-2 + OO-AP + video card is the same split.

## Implementation path

The card is built twice (emulator, FPGA) from one microcode binary. Each stage has to pass the previous stage's
tests before the next starts. Phases are in order, not to a schedule; the milestones are [the
plan's section 6](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#6-the-milestones-by-repository).

```
Each stage must match the previous one before the next begins

[0 Spec] --spec reviewed--> [1 Model] --vectors pass--> [2 FPGA RTL] --CYCLE-EXACT--> [3 FPGA card] --benchmarks met
 docs/, contracts/          ooe-6502: HLE, then          rtl/: cocotb,                  LFE5U-25F prototype,
 ref/, vectors              the microcode engine         Verilator, the trace           then the LFE5U-45F card
 uasm.py, usim.py           all microroutines            diffed against the model       on the OO-2's bus
```

The cycle-exact gate is the one that matters most: once the RTL matches the model's microcode engine microcycle for
microcycle, every later hardware bug is a wiring or timing bug, not a design bug.

**Gates**

| Gate | Pass criteria |
| --- | --- |
| Spec reviewed | The contracts drafted; the microword frozen when AP8's kernel runs |
| Vectors pass | Every microroutine matches the reference model on the full vector suite, under `usim.py` and the model's `check` engine |
| Cycle-exact | RTL simulation matches the model's microword trace and cycle counts |
| Benchmarks met | The FPGA card runs APTEST and APBENCH on a real OO-2; GW-BASIC's or C's floats run through the card |

**Phase notes**

1. **The model** (ooe-6502, APE1-APE5): the HLE first, in integers only so native and WASM agree, then a
   microcycle-level model of every unit in Datapath, driven by the microassembler's binary, and the `check` engine
   between them. It is a device on the emulator's device-protocol base, and builds native and WASM like the rest.
   Which engine the apps use by default is decided on a measurement, brought to the owner once (the plan's
   question 7).
2. **FPGA RTL** (AP11): one Verilog module per unit of the datapath (sequencer, 2901 slice, barrel shifter, LZC, multiplier, crossbar, address units, lane unit, the direct mode's issue logic and the memory controller), plus the front end. The multiplier is a one-cycle 32 × 32 in four DSP blocks (ooap issue 46, D6). cocotb testbenches drive each module from the reference model and the vectors; Verilator runs the whole card, diffs traces against the model, and is wrapped in ooe-6502 as `engine=rtl` (APE7).
3. **FPGA card** (AP12-AP13, the plan's question 13): first the prototype, the LFE5U-25F on the iCESugar-Pro module
   (the video card's, and on hand), with the core on chip and the vector memory in the module's SDRAM, the
   microclock slowed until a slot's access fits a microcycle. Then the card: the LFE5U-45F in caBGA-256 (the video
   card's part and footprint), with the vector memory in 64 bits of external 10 ns SRAM, level shifters, and the
   front end. This is where OODOS's device group, C's float and GW-BASIC's are brought up on hardware.

**What fits** (ooap issue 46's estimates, until the RTL's synthesis report): the core the plan sized, with this
design's additions (the lane unit about 3 k LUTs and 8 DSP blocks, the barrel shifter about 0.5 k LUTs, the direct
mode's issue logic about 1 k, the address units and the memory controller about 0.5 k and two 18 × 18 multipliers
(an indexed unit's 21 × 16 Y × stride, too wide for one; ooap issue 46), and 4 block RAMs for two copies of the vector registers, the prepared programs
and the port's FIFO), is about 12-18 k of the LFE5U-45F's 44 k LUTs, 59-93 of its 108 block RAMs and 14 of its 72
multipliers: room to spare. The LFE5U-25F prototype was at 55 of its 56 block RAMs before them, so **the 45F
card's board is brought forward now** (the owner, 2026-12-30) rather than the design trimmed to fit the prototype. A faster card clock gains less than these units do: the external SRAM and
the bus's front end set the pace, and 25 MHz stays.

The FPGA's parts, its memory budget and its simulation and debug tools are [the plan's section
7](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#7-the-fpga).

## Verification and debug

One reference model and one test-vector suite gate both builds. The model in ooe-6502 and the FPGA card must both
match it bit for bit, and from the RTL on must report the same microcycle count for each routine.

**Reference model and vectors**

- **The reference model** (`ref/`, Python with mpmath, the owner's decision 3): `ref.exact` gives each operation's
  true value at high precision, rounded by the card's rules; `ref.card` gives the card's own algorithms (CORDIC on
  the constant ROM's tables, FTOA and ATOF) in integers, bit for bit. It is independent of the microcode and of every
  C++ model, so it checks the algorithms, not just the hardware ([the plan, section 5](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#5-the-reference-model-the-microcode-and-the-tools)).
- **Test vectors** (contract (c), [contracts/vectors.md](../contracts/vectors.md)): random operands plus the edge cases: zero, ±max, smallest exponent, overflow, underflow, total cancellation, alignment of 40 or more bits, round-to-even ties, and every int boundary.
- **Cross-check against GW-BASIC** (contract (d), [contracts/gwbasic.md](../contracts/gwbasic.md)): GW-BASIC's own results for the vectors' operands, made by oodos 1.x's GW-BASIC test runner. MBF mode with single precision on must match them bit for bit.
- **Vector jobs:** bit-exact against the reference model in the card's element order. NumPy is a sanity check only.

**Debug features (in every build)**

| Feature | Use |
| --- | --- |
| Single-step microclock (CONTROL bit 2) | Step one microinstruction at a time from `APMON` or the model's debugger |
| UPC readback | See where the card is or where it hung |
| UBRK breakpoint | Halt when the microaddress matches |
| Register and flag dump | A microcode debug routine copies R0–R15, Q and the flags to vector memory |
| Microword trace (model, RTL and FPGA) | Log every microword with bus values, in `docs/trace.md`'s format; the FPGA uses an on-chip logic analyzer of our own, read over JTAG or a UART |

**Benchmarks** (recorded for each build; numbers to be measured)

- Scalar FADD, FMUL, FDIV and FSIN latency as the host sees it, against the software routines.
- SAXPY throughput for 1,000 elements, including the transfers.
- 256-point FFT, start to finish.
- One Mandelbrot frame at 320 × 240.

## Open questions and decisions

**Decided** (the owner, 2026-12-06: the plan's questions 1-17, as recommended):

- [x] **Default rounding:** MBF, CONTROL `$02` after a reset (question 1).
- [x] **Doubles for GW-BASIC:** not in v1; multi-pass microcode on the 40-bit datapath kept possible (question 2). 16 mantissa slices would be a different card.
- [x] **Timing:** the microcode is the timing reference (question 3); the HLE takes its counts from each release's
  measured table, and no test holds a count to a bound (ooap issue 46, D2, 2026-12-30).
- [x] **The microword** freezes when AP8's kernel runs (question 4).
- [x] **Control store size:** 8K words, the resident bank and one overlay bank; UCLOAD's banks 2 and 3 refused (question 5).
- [x] **A scalar command while a job runs:** served between elements, with the scratch registers split (question 6).
- [x] **The model's default engine:** decided on a measurement, brought to the owner once (question 7).
- [x] **Exceptions in a job:** the job runs to its end; the REPLY names the first exception and its element (question 8).
- [x] **A job's rounding:** CONTROL's at its start (question 9).
- [x] **Transcendentals:** CORDIC within 1 ulp; GW-BASIC's polynomials possible as an overlay (question 10).
- [x] **Packed jobs:** an offset's bit 15 is the half; strides count elements (question 11). Replaced by element widths, in place, by ooap issue 46: strides still count elements.
- [x] **The front end:** the FPGA's logic or a soft core (question 12).
- [x] **FPGA part:** the ECP5, the video card's family: the LFE5U-25F on the iCESugar-Pro to prototype, the LFE5U-45F in caBGA-256 with external vector SRAM for the card (question 13).
- [x] **FPGA only** (the owner, 2026-12-29, ooap issue 46): two builds, the model and the FPGA card; the discrete
  bit-slice card is dropped.
- [x] **The array-processor design** (the owner, 2026-12-30, ooap issue 46, "as recommended on everything"; the
  design is the oocs wiki's "OO-AP array processor design (ooap 46)"): FixedDiv saturates toward the true quotient's
  sign with OPERR where id's code has none, and DZ for every divide by 0 (D1); the counts reported, not bounded
  (D2); integer arithmetic typed by the format (D3); a direct program's job waits for the ring's (D4); the 64-bit
  lane unit (D5); the one-cycle multiplier and the barrel shifter (D6); all of it changed in place, as one, with no
  guards for older cards or kits (D7); 1 MB of vector memory; the 45F board now; the direct registers in the card's
  own block, nothing asked of oo-2.
- [x] **Licence:** MIT for everything here; the OOE logo all rights reserved (question 14).
- [x] **`usim.py`:** yes (question 15).
- [x] **DP_FWVER:** the host contract's version (question 16).
- [x] **The microassembler's language:** Python, in this repository (the owner's decision 3); the browser build edits nothing.
- [x] **Attachment, ID, DMA, option ROM, memory map** (the OO-2's, oo-2's batch 5): a card in a slot, module 5, ID `$51` with "OAP" dropped, DMA by module ID on channel 4 under OODOS, no option ROM, no memory range.

**Still open:**

- [ ] **Video card draw commands:** a scaled-column command (Wolfenstein 3D walls and sprites) and textured column/span commands with colormap lighting (DOOM). These belong in the video card's spec; OO-AP only produces their parameters. Approach decided: add them one at a time during the Wolfenstein 3D port, then the DOOM port.
- [ ] **First game target:** Wolfenstein 3D first, then DOOM; started by the owner (AP10).
- [ ] **Name:** OO-AP (One Off Array Processor) is a working name.

## Change log

Every change to the microword after AP8's kernel runs is recorded here, with why: the model and the FPGA card
depend on it.

- **2026-12-30, ooap issue 46 (U1-U6), decided by the owner:** the 72 bits and their fields stay; the last spare
  bit, bit 0, stays spare. **U1:** MSEL, with DSRC's product, names a part of a one-cycle 32 × 32 product of MA and
  MB (the top 40 bits unsigned, bits 47-16 signed, the low 32 signed or unsigned, the top 32 signed); it named a pair
  of bytes for the 8 × 8 table, which goes. **U2:** ALIGN shifts by bits, 0-40 in one cycle, from IMM, the exponent
  difference or the LZC; code 5 stays reserved. **U3:** SGN code 11 is DSTEP, a divide step, with a new fill input
  for the quotient bit. **U4:** the format latch's codes 11 RAWS and 12 RAWU, an element's raw two's complement bits
  at mantissa bits 39-8. **U5:** SGN code 12 is TSTLT, N latching N XOR V. **U6:** format 9, ARGS, redefined in
  place (OP, FLAGS, SCALAR, FMT, WIDTHS), and format 13, ARGS2, new (PARAM, ROWS, MODES). Beside the word, the
  address units take element widths, 20-bit indices, 16-bit strides, rows and the circular and bit-reversed modes
  (H2-H5), and LDPTR's check grows with them. **Why:** the FPGA gives a one-cycle multiplier and shifter for a few
  DSP blocks and LUTs, and with them every float and fixed routine is about twice to four times as fast; a divide
  step and a signed compare save branches the microword couldn't avoid; raw formats make integer jobs exact, where
  they were rounded through the float unit; JOB's 44 bytes don't fit format 9's five. No `.MC` file is kept running
  and no `needs` bit marks the codes: no OO-AP has shipped. `tools/microword.py`, `uasm.py`, `usim.py` and
  docs/microword.md take them in ooap issue 46's step 3, with the kernel and the example overlay assembled again.

- **2026-12-29, ooap issue 29 follow-up (ooap issue 37), decided by the owner:** no field changes. When a CMD write
  takes effect: the command's RSEL and format 9 selection, its format latch and its text pointer's reset take effect
  when CJV serves it, not at the write; BUSY stays the host's bit, set at the write. The job's format latch is loaded
  at its JMAP. **Why:** read as the pages had it, a CMD written while a job is mid-element turned the job's next
  words to the command's register, format, arguments and text pointer: a wrong result. docs/microword.md.

- **2026-12-29, ooap issue 29 (D6), decided by the owner:** VMEM's reserved code 15 is LDPTR: the unit NEXT's low
  2 bits name (1 A, 2 B, 3 D) ← its job start + Y, Y the mantissa's 40-bit two's complement, checked at full width
  against its handle, with no multiply by the stride. Every address unit keeps its handle's bounds and an outside
  bit: while it is set a read gives 0 and a write is dropped, each with OPERR. **Why:** no microword could point a
  unit at a computed index, so no overlay could walk a table (DOOM's BSP, Wolfenstein's tile map, any tree), and
  VGATHER couldn't be written in microcode. It is an addition: a reserved code gets a meaning, and nothing else in the
  word changes. A file that uses it sets its `.MC`'s `needs` bit 0. docs/microword.md, "VMEM".

- **2026-12-06, AP2:** moved from oo-2 (`hw/expansion/ooap-design.md`, with its history) and rewritten for the OO-2.
  Dropped: the OO-1's bus, its register window's job ring, VADDR, VDATA and UCODE, the memory range, the option ROM,
  the expansion bus chassis, the 6502 library and the BDOS group. Corrected: the SEQ row (the Am2910's sixteen
  instructions), the register file's split, JOB in place of the descriptor ring, strides in elements, one overlay
  bank, a front end row in the parts list. The microword itself is unchanged.
