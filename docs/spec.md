# OO-AP emulator implementation spec

> **Ported from oo-1 v1.0.1 on 2026-12-02** as the OO-2's starting point. It describes the OO-1 until the
> OO-2's spec rewrites it; where it differs from [the kickoff](../kickoff.md), the kickoff stands.

Status: draft for the agent extending the OO-1 emulator, 2026-11-14; revised 2026-11-27 for GW-BASIC's MBF32 and
MBF64 formats (the OO-1 GW-BASIC is a translation of Microsoft's, not a 6502 Microsoft BASIC).
Revised 2026-11-27 for the new bus: module ID 5 as a normal card (a slot or the expansion bus), DMA by module ID on
a channel OODOS assigns with WIDE words on VDATA, /WAIT for wait states, the 8.18 MHz design clock, vector memory's
proposed range at `$E40000`, and the machine wiring corrected to today's emulator (the owner's decisions,
[hw/roadmap.md](https://github.com/jeffersonjhunt/oo-1/blob/v1.0.1/hw/roadmap.md#decided-and-still-open)).
Revised 2026-11-27 for the owner's answers to the design's open questions ("recommendations as listed"): vector
memory at `$E40000`–`$E7FFFF`, so the `ooapmem` line is built; /WAIT for wait states; no option ROM; channel 4
under OODOS ([hw/oodos.md, the DMA campaign's decisions](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-dma-campaigns-decisions), open question 6).
Design source of truth: [ooap-design.md](ooap-design.md), in this folder. Where this spec and the design document
disagree, stop and ask the owner. Where this spec is more precise (bit layouts, file formats, emulator wiring), it
is the proposal to implement, and the design document gets updated to match.

## 0. Read this first

OO-AP is a microcoded array processor (bit-slice style, 1970s attached-processor model): a normal card on the OO-1's
new bus, module ID 5, in a backplane slot or on the expansion bus (the board design's choice; the emulator models
the bus, not where the card sits). This pass builds it as an emulator device: phase 1 of the design document's
implementation path, run in parallel with the work before OODOS 1.0 (the owner, 2026-11-27). The emulator device becomes the reference that the later FPGA and
discrete builds must match, cycle for cycle.

Before writing code, read:

- [AGENTS.md](https://github.com/jeffersonjhunt/oodos/blob/v1.0/AGENTS.md): the owner's rules. Especially: OODOS owns interrupts, DMA channels and the north
  bridge's windows; interfaces programs use change freely before OODOS 1.0, each change named, and only grow after
  it; no superseded hardware and no version gates before 1.0.
- [emulator/README.md](https://github.com/jeffersonjhunt/ooe-6502/blob/v1.0/README.md) and [emulator/docs/EMULATOR_PLAN.md](https://github.com/jeffersonjhunt/ooe-6502/blob/v1.0/docs/EMULATOR_PLAN.md).
- [hw/design.md](../design.md): "North bridge registers" (I/O blocks at `$C000 + ID × $80`, the ID byte at `+$7F`,
  the window format, WINnH), "The new bus" and "The physical map on the new bus" (memory by address, the region
  kept for cards' memory), "The DMA controller, revision 2" (the poll, the grant, CARD's MODULE and WIDE),
  "16-bit transfers", "One backplane", "Wait states and the read budget" (/WAIT), "Interrupts", "Emulator".
- [hw/modules.md](../modules.md): the new bus's 98-pin draft pin-out and the module ID list.
- [hw/clock-8mhz.md](../clock-8mhz.md): the 8.18 MHz design clock, and [hw/oodos.md, "The transfer framework"](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-transfer-framework) with [hw/design.md, "The DMA
  controller, revision 3"](../design.md#the-dma-controller-revision-3) (the DMA campaign's spec, built and removed):
  the DMA campaign, WIDE on the cards and the transfer framework.
- `emulator/components/bus/include/device.h` and `decoder.h`: the `Device` interface, spaces, mappings, /WAIT
  (a mapping's `wait`), /DREQ (`drq()`, a mapping's `Dreq::Wired`) and the grant's hooks (`dack_read`,
  `dack_write` and their `_word` forms).
- `emulator/components/machine/machine.cpp`: how a machine-file line becomes a device (the `video` and `aperture`
  pair is the closest model).
- `emulator/components/devices/include/video_card.h` (`VideoAperture` forwarding to its card, and the port's word
  grant as two PDATA accesses) and `sound_card3.h` (a timed card with its own processor, /DREQ by its module, an
  ID byte).
- `emulator/test/host/harness.h`, `test_sound.cpp`, `test_dma.cpp`, `test_video_rev2.cpp`: how suites are
  written.

House rules that apply here: namespace `ooe::emu`; the file header block every source file carries; the full
warning set with `-Werror`; ASan/UBSan in the `dev` preset; everything builds for the `web` (WASM) preset too.

## 1. Scope of this pass

**In scope**

1. The card's host interface: the register block, vector memory through the VDATA port (and through its memory
   range, once that is decided: section 2), the job ring, IRQ, DMA by module ID 5 in bytes and WIDE words.
2. A high-level execution engine (HLE) that carries out scalar commands and jobs exactly (bit-exact results) with
   modelled timing. Software (the `ooap` library, test programs, the Wolfenstein 3D work) can start against it.
3. The microcode engine: control store, mapping RAM, Am2910-style sequencer, the 13 Am2901-style slices, the
   aligner, LZC, multiplier table, constant ROM, crossbar, address generators. It runs `AP.MC` microcode.
4. The microcode toolchain in Python (`tools/ooap/`): microassembler, golden model, test-vector generator,
   constant-ROM generator.
5. Microcode for bank 0 (resident), routine by routine, each one checked bit-exact against the HLE and the golden
   vectors, then switched from HLE to microcode.
6. Host test suites and debugger commands.

**Out of scope (later passes, or the owner's call)**

- The `ooap` 6502 library, the BDOS function group, GW-BASIC's floats on the card and OO-Amp's FFT. They come after
  OODOS 1.0, as additions (the owner, 2026-11-27). Tests in this pass drive the registers and the DMA controller
  directly from C++ and from small test programs.
- Game overlays (`WOLF.MC`, `DOOM.MC`) beyond what section 12 lists.
- WebUI panels. Exposing state through the web bindings is welcome but not required.
- The OO-2 linear map.

## 2. Machine wiring

Add the card to `machines/backplane.machine` as the other cards are added on the new bus (read
`emulator/components/machine/machine.cpp`'s line parser first). Put the lines in module order, before the serial
card's:

```
ooap     280-2FF        space=io  name=ooap  irq  drq    # OO-AP: module 5's I/O block; /DREQ by module 5
ooapmem  E40000-E7FFFF  name=ooap_mem                    # vector memory by address (decided, the owner, 2026-11-27)
```

- **The module ID comes from the I/O block.** A `space=io` line takes its module from its offset (`first >> 7`, so
  5 for `280`), and must not cross a 128-byte block. Don't add `module=`: behind the north bridge only I/O lines
  use one.
- **The interrupt:** `irq` wires the card's `irq()`; the backplane bridge gathers IRQL and IRQH from the wired
  mappings by their module, so OO-AP is IRQL bit 5 with no new code.
- **DMA:** `drq` is a bare flag (since B2): the card pulls /DREQ through `drq()`, answers the controller's poll on
  its module's data line, and a grant finds it by its module (`Decoder::dreq_from()`, `dreq_card()`). The machine file
  names no channel. A channel serves the card when software writes its CARD with MODULE 5 (`$05`, or `$15` with
  WIDE); no channel's reset value names module 5, so nothing is granted until one is armed, as OODOS's transfer
  framework will do.
- **`ooapmem` pairs with `ooap` as `aperture` pairs with `video`:** one card per machine; `ooapmem` forwards to the
  card. With no `ooap` line it isn't mapped, as `machine.cpp` maps the aperture only with a video card, so its range
  floats `$FF` and drops writes. It is in the memory space (no `space=`), and carries no `module=`: memory is chosen
  by address. Check the range as the parser checks the aperture's (`E00000-E0FFFF`): 256 KB at `E40000-E7FFFF`,
  the range the owner decided (2026-11-27). Milestone 1 builds it with VDATA.
- The parser's type list gains `ooap` and `ooapmem`, with "only one per machine" as the other cards have.
- Add `Machine::ooap_card()` and the `MachineOptions` fields:
  - `ooap_microcode` (path to `AP.MC`; empty: the card starts with no microcode and runs HLE only),
  - `ooap_engine` (`hle`, `microcode`, or `check`: run both and fail on any difference; default `hle` until bank 0's
    microcode is complete),
  - `ooap_clock_hz` (the card's microcycle clock, default 25,000,000 for the FPGA build; 6,000,000 models the
    discrete build).
- Emulator CLI flags mirror them: `--ooap-ucode FILE`, `--ooap-engine hle|microcode|check`, `--ooap-clock HZ`.
- **Wait states are /WAIT, a line's `wait=`** (the decoder's only source of them; the north bridge's WAIT0–3 slow
  nothing). In a slot the card needs none: leave `wait=` off. On the expansion bus its bridge pulls /WAIT for the
  link: model it as `wait=N` on both lines, which holds the CPU and stretches a DMA grant alike. The memory range's
  contention wait (a host access while the datapath holds the SRAM) varies by cycle, which a mapping's constant
  `wait` can't say; leave it unmodelled, as the emulator leaves the video aperture cache's misses until the video
  card's RTL exists ([hw/clock-8mhz.md](../clock-8mhz.md#open-questions), open question 3), and say so in the
  card's header.

## 3. Timing model

- The decoder ticks timed devices in CPU cycles: native mode is `BackplaneBridge::NATIVE_HZ`, 7,159,090 today and
  8,181,818 once the emulator moves to the 8.18 MHz design clock (phase 2, [hw/clock-8mhz.md](../clock-8mhz.md)),
  and Apple II mode about 1.02 MHz (`APPLE_HZ`). Take the rate from those names, never a literal. The card
  runs on its own clock: convert with an exact fixed-point accumulator (microcycles += cycles × card_hz; carry by
  cpu_hz), never floating point, so runs are deterministic and identical native and in WASM.
- Use the north bridge's current CPU clock (`clock_hz()`, which is `APPLE_HZ` in Apple II mode and 0 for native,
  meaning `NATIVE_HZ`), so Apple II mode's slower CPU sees the card run faster per CPU cycle, as the real hardware
  would.
- **HLE timing:** each scalar command and each job element takes the microcycle count in the table in section 7.
  BUSY stays set until that many microcycles have passed. When a routine moves to microcode, its HLE count is
  replaced by the measured count, so both engines agree (the `check` engine compares them).
- **Microcode timing:** one microword per microcycle, exactly.
- Host-visible rule: writing CMD (or HEAD with a job pending) sets BUSY in the same CPU cycle. A poll right after a
  command never reads "not busy".

## 4. Register block (`$C280`–`$C2FF`)

Offsets are from `$C280`. The card decodes A0–A6.

| Offset | Name | R/W | Contents |
| --- | --- | --- | --- |
| `$00` | ID | R | `$41` ("A") |
| `$01` | VER | R | Hardware revision (high nibble), resident microcode revision (low nibble; 0 = none loaded) |
| `$02` | STATUS | R | 7 BUSY · 6 DONE · 5 ERR · 4 IRQ pending · 3 queue running · 2 queue empty · 1 halted · 0 microcode loaded |
| `$03` | CONTROL | R/W | 0 reset (strobe) · 1 run (0 = halt) · 2 single-step (strobe) · 3 IRQ enable · 4 rounding mode (0 MBF, 1 nearest-even) · 5 microcode load mode · 6 IRQ acknowledge (strobe) · 7 single precision (round every result to 24 bits, as GW-BASIC singles) |
| `$04` | CMD | W | Scalar opcode (section 6); writing starts it |
| `$05` | REGSEL | W | Destination register (high nibble), source register (low nibble), R0–R7 |
| `$06` | FMT | W | Format code for OPBUF transfers (section 5) |
| `$07` | ERRCODE | R | 0 OVF · 1 UNF · 2 DZ · 3 OPERR · 4 bad opcode · 5 bad descriptor · 6 no microcode · 7 INEXACT (an MBF64 load lost bits). Cleared by the next CMD or by CONTROL reset |
| `$08`–`$0F` | OPBUF | R/W | 8-byte operand and result buffer |
| `$10` | HEAD | R/W | Job ring head index, 0–63 (host writes) |
| `$11` | TAIL | R | Job ring tail index (card advances) |
| `$12` | DONE_TAG | R | TAG of the last finished job |
| `$13` | FAIL_TAG | R | TAG of the job that set ERR |
| `$14`–`$16` | VADDR | R/W | 18-bit vector-memory byte address, low byte first |
| `$17` | — | — | Reserved, reads `$FF` |
| `$18`, `$19` | VDATA | R/W | Data port at VADDR; every access steps VADDR by 1. Both addresses are the same port, so a 16-bit 65816 access moves two bytes. |
| `$1A`–`$1B` | UPC | R | Current microaddress, 13 bits (BANK in bit 12) |
| `$1C`–`$1D` | UBRK | R/W | Microcode breakpoint address, 13 bits; bit 15 enables it. A hit halts the card and sets STATUS halted |
| `$1E` | UCODE | R/W | Control-store port: 9 bytes per word, most significant first; UADDR steps after the 9th byte. Writes only in load mode |
| `$1F` | — | — | Reserved |
| `$20`–`$21` | UADDR | R/W | Control-store address for UCODE, 13 bits |
| `$22`–`$23` | MAPIDX | R/W | Mapping RAM index, 0–511, low byte first (`$100 + n` is job OP n) |
| `$24`–`$25` | MAPDATA | R/W | Mapping RAM entry at MAPIDX, 13 bits, low byte first; writing `$25` commits and steps MAPIDX |
| `$26`–`$7B` | — | — | Reserved, read `$FF` |
| `$7C`–`$7E` | SIG | R | "OAP" (`$4F $41 $50`) |
| `$7F` | ID | R | `$51`: type 5 (module ID), revision 1 |

**Behaviour**

- Load mode (CONTROL bit 5) holds the sequencer; leaving it with bit 1 set starts the kernel at microaddress 0.
- CONTROL reset clears STATUS, ERRCODE, the pipeline and the sequencer; it keeps vector memory, the control store and
  the mapping RAM. Backplane /RESET does the same (override `bus_reset()`).
- IRQ: STATUS bit 4 is set by job completion with descriptor FLAGS bit 0, by any ERR, and by a SYNC job. The card's
  `irq()` output is `STATUS.4 && CONTROL.3`, and so drives IRQL bit 5 through the existing /IACK model. CONTROL bit 6
  clears STATUS bit 4.
- `peek()` has no side effects (VDATA's peek doesn't step VADDR).
- In Apple II mode (AMODE) the bridge sends `$C000`–`$CFFF` to the IIe's slots, not the native I/O hole, so the
  block can't be reached, as no native card's can; the card keeps running.

## 5. Number formats

| Code | Format | Bytes | Byte order |
| --- | --- | --- | --- |
| 0 | MBF40 | 5 | Exponent, then mantissa with the sign in bit 7 of the first mantissa byte (6502 Microsoft BASIC order) |
| 1 | IEEE 754 binary32 | 4 | Little-endian |
| 2 | int8 | 1 | — |
| 3 | int16 | 2 | Little-endian |
| 4 | int32 | 4 | Little-endian |
| 5 | 16.16 fixed (`fixed_t`) | 4 | Little-endian |
| 6 | MBF32 (GW-BASIC single) | 4 | Mantissa least significant byte first, bit 7 of byte 2 the sign; exponent last |
| 7 | MBF64 (GW-BASIC double) | 8 | Mantissa least significant byte first, bit 7 of byte 6 the sign; exponent last |
| 8+ | Reserved | | Bad-opcode error |

**MBF40:** value = 0.1m…m (binary) × 2^(exponent − 128); exponent 0 means zero (the other bytes are don't-care on
input and written 0 on output). 32 significant bits. Used by the 6502 Microsoft BASICs; the OO-1's GW-BASIC doesn't use it.

**MBF32 and MBF64:** the same value rule with 24 and 56 significant bits, stored little-endian with the exponent
last, as the OO-1 GW-BASIC's FAC (`oodos/gwbasic/gwbasic.inc`). These are GW-BASIC's single and double. An MBF64
load rounds to the 32-bit internal mantissa (sets a new ERRCODE bit 7, INEXACT, when bits were lost); a store pads
the low bits with zeros. Full double arithmetic is out of scope for this pass.

**Internal:** sign (1), exponent (12-bit two's complement, unbiased), mantissa (40 bits: bits 39–8 significant, bit
39 the leading 1 when normalized; bits 7–0 guard, round, sticky). Zero is mantissa 0.

**Rounding** (to 32 bits, or to 24 with CONTROL bit 7, single precision):

- MBF mode (default for now; the owner hasn't decided): GW-BASIC's own rounding, bit for bit, as the port's
  routines do it (`oodos/gwbasic/res/math1.s` and its neighbours). The golden model writes the rule down from that
  code, and `test_ooap_gwbasic` checks the card against the routines themselves.
- Single precision (CONTROL bit 7) rounds every result to 24 bits, once. Rounding to 32 and again on the MBF32
  store would differ from GW-BASIC now and then.
- Nearest-even mode: IEEE-style round half to even, using guard, round and sticky.
- Overflow saturates to ±max (exponent `$FF`, mantissa all ones) and sets OVF. Underflow flushes to zero and sets UNF.

**Conversions:** IEEE binary32 in: infinity → ±max with OPERR; NaN → 0 with OPERR; denormals → 0. Float → int:
truncate toward zero (FTRUNC) or floor (FINT); out of range saturates with OPERR.

**Fixed point (exact, the game rule):** these must match Chocolate Doom's `m_fixed.c`, which is the original DOS
`idiv`/`imul` behaviour. linuxdoom's `FixedDiv2` goes through `double` and can differ in rare cases; don't copy it.

```c
fixed_t FixedMul(fixed_t a, fixed_t b) { return (fixed_t)(((int64_t)a * b) >> 16); }   /* arithmetic shift */
fixed_t FixedDiv(fixed_t a, fixed_t b)
{
    if ((abs(a) >> 14) >= abs(b)) return (a ^ b) < 0 ? INT32_MIN : INT32_MAX;
    return (fixed_t)(((int64_t)a << 16) / b);                                         /* truncates toward zero */
}
uint32_t FixedRecip(uint32_t x) { return x ? 0xFFFFFFFFu / x : 0xFFFFFFFFu; }          /* DOOM's dc_iscale */
```

Write a C++ test that checks the card against these C definitions on random and edge operands (0, ±1, INT32_MIN,
INT32_MAX, the clamp boundary on both sides).

## 6. Scalar commands (CMD)

Low 6 bits: the operation. Bit 6 (`$40`): the source is R[src] instead of OPBUF. "d" and "s" are REGSEL's
nibbles. Results are rounded per CONTROL bit 4. Version 1 of the set. Before OODOS 1.0 it may change, each change
named; once software built on it ships after 1.0, it only grows (AGENTS.md).

| CMD | Name | Operation |
| --- | --- | --- |
| `$00` | NOP | |
| `$01` | FLD | R[d] = OPBUF, converted from FMT |
| `$02` | FST | OPBUF = R[s], converted to FMT |
| `$03` | FMOV | R[d] = src |
| `$04` | FNEG | R[d] = −src |
| `$05` | FABS | R[d] = abs(src) |
| `$08` | FADD | R[d] = R[d] + src |
| `$09` | FSUB | R[d] = R[d] − src |
| `$0A` | FMUL | R[d] = R[d] × src |
| `$0B` | FDIV | R[d] = R[d] ÷ src (DZ on zero; result ±max) |
| `$0C` | FCMP | OPBUF[0] = `$FF`, `$00` or `$01` for R[d] <, =, > src |
| `$0D` | FSQRT | R[d] = sqrt(src) (OPERR on negative) |
| `$10` | FINT | R[d] = floor(src) |
| `$11` | FTRUNC | R[d] = trunc(src) |
| `$18` | FSIN | R[d] = sin(src) |
| `$19` | FCOS | R[d] = cos(src) |
| `$1A` | FTAN | R[d] = tan(src) |
| `$1B` | FATAN | R[d] = atan(src) |
| `$1C` | FATAN2 | R[d] = atan2(R[d], src); R[d+1] = the magnitude |
| `$1D` | FEXP | R[d] = e^src |
| `$1E` | FLN | R[d] = ln(src) (OPERR on ≤ 0) |
| `$20` | FXMUL | OPBUF[0–3] = FixedMul(OPBUF[0–3], OPBUF[4–7]) |
| `$21` | FXDIV | OPBUF[0–3] = FixedDiv(OPBUF[0–3], OPBUF[4–7]) |
| `$22` | FXRECIP | OPBUF[0–3] = FixedRecip(OPBUF[0–3]) |
| `$30` | FTOA | ASCII digits of R[s] at VADDR, zero-terminated, following GW-BASIC's number formatting (`p1/fout.s`) |
| `$31` | ATOF | R[d] = the number in ASCII at VADDR, parsed as GW-BASIC does (`p1/fin.s`) |

The fixed-point commands ignore REGSEL and FMT; they are what game logic calls most, so they cost the fewest bus
accesses.

**Accuracy of transcendentals:** the golden model's correctly rounded result, within 1 ulp (32-bit mantissa).
Record the actual error distribution in the vector suite; HLE and microcode must agree bit for bit, so the HLE uses
the same algorithm (range reduction + CORDIC with the constant-ROM tables), in integer arithmetic. No host `libm`.

## 7. Jobs

Vector memory is 256 KB: 32,768 slots of 8 bytes. Slots 0–127 hold the job ring (64 descriptors × 16 bytes, two
slots each); slots 128–255 hold text buffers and the error log; the rest is user data.

**Descriptor (16 bytes):**

| Byte | Field | Meaning |
| --- | --- | --- |
| 0 | OP | Job opcode |
| 1 | FLAGS | 0 IRQ when done · 1 accumulate into the scalar register · 2 complex (interleaved re/im) · 3 stop the queue after this job · 4 packed 4-byte elements (two per slot: byte address = slot × 8 + half × 4) · 5–7 reserved (0) |
| 2–3 | COUNT | Elements, 1–65,535 (0 is a bad descriptor) |
| 4–5 | SRC_A | First A slot (bit 15 is the half when packed) |
| 6–7 | SRC_B | First B slot |
| 8–9 | DST | First result slot |
| 10–12 | STRIDE_A/B/D | Signed strides in elements |
| 13 | SCALAR | Scalar register for input or output |
| 14 | PARAM | Op-specific |
| 15 | TAG | Copied to DONE_TAG when the job finishes |

**Queue:** the card runs jobs while TAIL ≠ HEAD (indices mod 64), advancing TAIL after each and writing DONE_TAG.
On an error it stops with ERR set, TAIL on the failing job, FAIL_TAG set, and IRQ if enabled. A HEAD write while
stopped on an error restarts nothing until CONTROL reset.

**Opcodes:** as the design document's job table: `$01` VCOPY … `$7F` SYNC, `$18`–`$1A` the fixed-point vector ops,
`$24` VGATHER, `$35` VATAN2, `$80`–`$BF` overlay ops, `$F0`/`$F1` HOSTIN/HOSTOUT. Unknown opcode: bad descriptor.

**HOSTIN / HOSTOUT, DMA by module ID:** the host arms a channel (any of 0–6; under OODOS, channel 4, which its
transfer framework gives the OO-AP, [hw/oodos.md](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-dma-campaigns-decisions); channel 7 is the
north bridge's millisecond mirror) with CARD's MODULE 5, WIDE set or clear, and
ADDR, COUNT and MODE (card to memory or memory to card), then posts the job; DST or SRC_A and COUNT give the
vector-memory side. The card raises `drq()` while the job has room for a word (HOSTIN) or holds one (HOSTOUT), so
a grant never waits on it. In a byte grant `dack_read()` and `dack_write()` move one byte; in a WIDE grant
`dack_read_word()` and `dack_write_word()` move two, the even byte (D0–D7) at VADDR and the odd (D8–D15) at
VADDR + 1 (override both: the defaults are a byte-only card). VADDR steps by each byte; the controller sends a lone
odd head or tail byte as a byte grant. TC ends the job. Test it against the real `DmaController` in single, demand
and block modes, byte and WIDE, and with the card's `wait=` set (the expansion bus's bridge) to see the grant
stretched.

**Estimated microcycle counts** (HLE until measured):

| Work | Microcycles |
| --- | --- |
| FADD, FSUB, FCMP | 16 |
| FMUL | 30 |
| FDIV | 45 |
| FSQRT | 80 |
| FLD, FST, FMOV, FNEG, FABS, FINT, FTRUNC | 12 |
| FXMUL | 30 |
| FXDIV | 45 |
| FXRECIP | 40 |
| FSIN, FCOS, FTAN, FATAN, FATAN2 | 500 |
| FEXP, FLN | 600 |
| FTOA, ATOF | 1,200 |
| Job start (descriptor decode, pointer setup) | 20 |
| Per element: one vector-memory read or write | 2 |
| Per element: the operation | as its scalar row |

## 8. The microcode engine

**Control store:** 8K × 72 (two 4K banks). **Mapping RAM:** 512 × 13: entry n is scalar CMD n, entry `$100 + n` is
job OP n. (The design document says 256 entries; 512 lets every scalar and job opcode have its own entry. Update the
design document's bank rules to match.)

**Microword, bit 71 down to 0:**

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
| 2–0 | reserved, 0 | 3 |

**SEQ: the Am2910's sixteen instructions**, with the condition from COND (pass = true): `0` JZ, `1` CJS, `2` JMAP,
`3` CJP, `4` PUSH, `5` JSRP, `6` CJV, `7` JRP, `8` RFCT, `9` RPCT, `A` CRTN, `B` CJPP, `C` LDCT, `D` LOOP, `E` CONT,
`F` TWB. Model the 2910 exactly: the microprogram counter, the 5-deep stack with its full/empty behaviour, the
register/counter, and which source (µPC, register, stack, D) each instruction selects on pass and fail. JMAP takes D
from the mapping RAM; CJV's vector input is the host command latch. BANK is the 13th address bit of the next address;
the stack keeps a bank bit per entry (the 1-bit bank stack beside a real 2910). NEXT/IMM is the 2910's D input.

**COND (pass when the source is true):** `0` always · `1` Z (mantissa F = 0) · `2` N (F39) · `3` C (mantissa
carry) · `4` V · `5` normalized (F39 = 1 after normalize) · `6` exponent negative · `7` exponent zero · `8` sticky ·
`9` element count zero · `A` host command pending · `B` job pending · `C` Q0 (multiply/divide step) · `D` packed half
· `E` host halt request · `F` never.

**Slices:** model the Am2901 exactly for each group: a 16-word two-port register file (shared A/B addresses across
groups), Q register, source select I2–I0 (AQ, AB, ZQ, ZB, ZA, DA, DQ, DZ), function I5–I3 (R+S, S−R, R−S, R OR S, R
AND S, NOT R AND S, R XOR S, R XNOR S), destination I8–I6 (QREG, NOP, RAMA, RAMF, RAMQD, RAMD, RAMQU, RAMU) with the
RAM and Q shifters. The mantissa group is 40 bits (10 slices); the exponent group is 12 bits (3 slices). Carry,
overflow and the shift fills come from CARRY. Flags latch at the end of the microcycle; COND reads last cycle's
flags (the pipeline register's one-cycle delay).

**Other units:** DSRC selects D: `0` zero · `1` vector-memory latch · `2` OPBUF · `3` constant ROM at IMM · `4`
multiplier product (positioned by MSEL) · `5` aligner output · `6` IMM · `7` LZC count (to the exponent group).
ALIGN: byte shifts of 0–4 left or right, amount from IMM, the exponent difference or the LZC, with bytes shifted
out ORed into sticky. MSEL: byte i of the mantissa operand latch × byte j of the multiplier latch → 16-bit product
(computed, not a 128 KB table). VMEM: read or write the 8-byte slot at pointer A, B or D, step by stride, packed
half. HOST: update flags, write the result buffer, set DONE, raise IRQ, clear sticky, signal job done.

The agent defines the exact bit encodings of DSRC, ALIGN, CARRY, MSEL, VMEM and HOST in `tools/ooap/microword.py`
as the single source the microassembler and the C++ engine both read (generate a C++ header from it at build time,
or check one in and have a test compare them). Every change to the microword after the first routine works goes in
the design document's change log: the FPGA and discrete builds depend on it.

## 9. Toolchain (`tools/ooap/`, Python 3, no third-party packages beyond the repo's existing ones)

- `microword.py`: the field layout and encodings (section 8); emits `ooap_microword.h`.
- `uasm.py`: the microassembler. Symbolic fields, labels, macros (align, normalize, round), BANK handling, a check
  that a COND test of a flag never reads the flag written in the same microword (the pipeline delay), and a listing
  that maps each microaddress back to its source line. Output: `AP.MC` (bank 0) or an overlay (bank 1).
- `golden.py`: exact reference arithmetic with `fractions.Fraction`; the rounding modes; fixed point; CORDIC tables'
  ideal values.
- `vecgen.py`: test vectors (random plus edge cases) as a binary file the C++ suites read.
- `crom.py`: the constant ROM image (CORDIC atan and atanh tables, the CORDIC gains, π, ln 2, the divide and sqrt
  seeds, powers of ten).

**`.MC` file format (little-endian):**

| Offset | Size | Field |
| --- | --- | --- |
| 0 | 6 | Magic "OOAPMC" |
| 6 | 1 | Format version (1) |
| 7 | 1 | Bank (0 resident, 1 overlay) |
| 8 | 1 | Microcode revision (VER's low nibble) |
| 9 | 1 | Reserved, 0 |
| 10 | 2 | Word count n (≤ 4096) |
| 12 | 2 | Mapping entry count m |
| 14 | 2 | Constant ROM byte count c (bank 0 only; 0 in an overlay) |
| 16 | 9n | Words, 9 bytes each, most significant byte first |
| … | 4m | Mapping entries: index (2 bytes), microaddress (2 bytes) |
| … | c | Constant ROM image |
| … | 4 | CRC-32 of everything before it |

The emulator loads it through the same UCODE/MAPIDX/MAPDATA path software uses (a test checks that a file loaded
by `--ooap-ucode` and one loaded through the registers give identical state).

## 10. Debugger and tracing

- Debugger commands at `debug>`: `ap` (STATUS, ERRCODE, UPC, HEAD/TAIL, the engine in use), `apr` (R0–R15
  unpacked and as decimal, Q, flags), `apm ADDR [N]` / `apm ADDR BYTE...` (peek and poke vector memory), `apu ADDR
  [N]` (disassemble microwords with the listing's labels if loaded), `aps [N]` (step N microcycles with the CPU held).
- `--ooap-trace FILE`: one line per microcycle (microaddress, microword hex, D, F for each slice group, flags). This
  is the format the FPGA RTL's Verilator testbench will diff against, so keep it stable and documented in
  `emulator/docs/`.

## 11. Tests (`emulator/test/host/`)

| Suite | Checks |
| --- | --- |
| `test_ooap_regs` | ID `$51` and "OAP", reserved bytes `$FF`, CONTROL bits, BUSY set in the CMD's own cycle, ERRCODE, IRQ through IRQL bit 5 and its acknowledge, reset keeping vector memory |
| `test_ooap_vmem` | VDATA stepping, the two VDATA addresses, packed 4-byte elements, peek without side effects, and vector memory by address: through a window (WINnH `$0E`, BLOCK 16–31 for `$E40000`), the RO bit dropping writes, DMA memory to memory in and out of it (bytes and WIDE), the aperture at `$E00000` and the cartridge unaffected, and the range floating `$FF` with no `ooap` line |
| `test_ooap_scalar` | Every scalar command against the golden vectors, both rounding modes, every error flag |
| `test_ooap_gwbasic` | MBF32 and MBF64 loads and stores, and FADD, FSUB, FMUL, FDIV in single precision, against the OO-1 GW-BASIC's own routines run on the emulated 6502 (as `oodos/gwbasic/test/run6502.cpp` does): bit for bit |
| `test_ooap_fixed` | FXMUL/FXDIV/FXRECIP against the C definitions in section 5 (millions of random cases are cheap) |
| `test_ooap_jobs` | The ring, strides, packed mode, accumulate, stop flag, bad descriptors, FAIL_TAG, SYNC, each opcode against a C++ loop over the scalar reference |
| `test_ooap_dma` | HOSTIN/HOSTOUT through the real `DmaController` on a channel whose CARD names module 5 (and on another channel, to show the channel is the software's choice), all three transfer modes, byte and WIDE grants (odd head and tail bytes as byte grants), TC, no grant with no channel armed for module 5, and a grant stretched by the card's `wait=` |
| `test_ooap_2901` | Every source × function × destination combination of the slice model, carries and shifts, against hand-worked results |
| `test_ooap_2910` | All sixteen sequencer instructions, pass and fail, stack full and empty, the counter, BANK |
| `test_ooap_ucode` | The `check` engine over the vector suites: microcode and HLE identical in results, flags and microcycle counts |
| `test_ooap_timing` | BUSY duration in CPU cycles at native and Apple II clocks; determinism (two runs, identical traces) |

Register each suite in `test/host/CMakeLists.txt` the way the existing ones are, and with the labels the others
use. Suites that need generated vectors exit 77 (skipped) when they're absent, like the fixture suites.

## 12. Milestones

1. **Card shell:** registers, vector memory through VDATA and by address (`ooapmem` at `E40000-E7FFFF`), IRQ,
   machine wiring, `test_ooap_regs` and `test_ooap_vmem`.
2. **HLE arithmetic:** formats, scalar commands, fixed point, golden vectors; `test_ooap_scalar`, `test_ooap_fixed`.
3. **HLE jobs and DMA:** the ring, all job opcodes up to `$7F`, DMA by module ID with WIDE, on the emulator's
   controller; `test_ooap_jobs`, `test_ooap_dma`. The tests arm the controller directly. The transfer framework's
   endpoint (`EP_OOAP`, channel 4, [hw/oodos.md](https://github.com/jeffersonjhunt/oodos/blob/v1.0/hw/oodos.md#the-transfer-framework)) comes with the OO-AP's software
   after OODOS 1.0. If DMA revision 3 lands first, `test_ooap_dma` is written to its map; if it lands after, its
   unit M2 moves the suite to the new map. Software could start against the card here; by the owner's schedule it
   comes after OODOS 1.0.
4. **Microcode engine:** slices, sequencer, units, the microword header from `microword.py`, `.MC` loading, trace,
   debugger; `test_ooap_2901`, `test_ooap_2910`.
5. **Bank 0 microcode,** in the design document's control-store map order (kernel, primitives, scalar float, fixed
   point, transcendentals, vector loops, FFT and text, debug). Switch each routine from HLE to microcode as it
   passes `check`. When all pass, make `microcode` the default engine.
6. **First overlay: `WOLF.MC`**, `RAYCAST` and `SPRITEPROJ` as the design document's game section describes. Write
   the HLE version first from the Wolfenstein 3D source's own algorithm (`WL_DR_A.ASM`'s ray cast, `CalcHeight`,
   `FixedByFrac`), then the microcode. Ask the owner before starting this milestone.

At each milestone: everything builds in the `dev` (with sanitizers), `release` and `web` presets, all suites pass,
and the owner gets a short report of what changed and what's still open.

## 13. Decisions to bring to the owner, not make alone

- The ID byte `$51` with "OAP" (the registers at `$C280`, module 5's block, are decided).
- *Decided (the owner, 2026-11-27), not to reopen:* module ID 5 as a normal card; DMA by module ID, on channel 4
  under OODOS, with WIDE on VDATA; vector memory at `$E40000`–`$E7FFFF` (the `ooapmem` line); wait states by
  /WAIT, not WAIT0–WAIT3; no option ROM on the bus (`AP.MC` from `A:`); the FPGA card in a slot if one is free, the
  discrete build on the expansion bus with its own supply; the software after 1.0.
- The default rounding mode.
- Whether the card does GW-BASIC doubles in full (16 mantissa slices, or multi-pass microcode).
- Any change to the microword layout after milestone 5 starts.
- Anything that touches OODOS, the BIOS or OOLIB interfaces.
