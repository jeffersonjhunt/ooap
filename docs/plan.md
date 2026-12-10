# The OO-AP: the founding plan

**Status: DRAFT for the owner (2026-12-06).** Plan only: nothing is built until the owner decides. Each question has
options and a recommendation, marked PROPOSED. Then each milestone is its own branch, in the repository that owns
it, merged on the owner's word.

**Written from:**

- oo-2 main `b5e8f56`: `hw/expansion/ooap-design.md`, `hw/expansion/ooap-emulator-spec.md`, `hw/design.md`'s "The
  OO-AP" and "The device models", and `hw/video-card-hw.md`'s FPGA choice;
- ooe-6502 main `49b9e8d`: the device protocol's base (`components/devices/include/dp_card.h`), video and sound on
  it, the timebase, and kit `oo2/0.11`;
- oodos main `a6db636`: D10 in `hw/future/oodos2.md`, S12b and S12c (groups `$10` and `$11`), `OOFS_PIN` and
  `OODOS_TEST_API_PIN`;
- oocc main `c583b3f6`: `BRIEF.md`'s stage CF, and `util/run816/*.pin` with `ci/fetch-pin.sh`;
- Lattice's ECP5 device selection guide (latticesemi.com, the ECP5 product page, read 2026-12-06).

It replaces an earlier draft written as an ooe-6502 plan (ooe-6502 branch `docs/ooap-plan`, `cbff27e`, kept as it
is). Its content is carried here and re-cut around this repository.

## The owner's decisions (2026-12-06)

1. **The OO-AP is a project of its own,** in this repository (Gitea `jeffersonjhunt/ooap`).
2. **ooap, oodos, ooe-6502 and oocc work by contracts,** each versioned. Each consumer pins a release.
3. **The reference model is Python with mpmath** (BSD), installed only in the tools' environment. It is independent
   of the emulator and shares no code with any C++ model. The microassembler and the other tools are Python too.
4. **The twelve questions of the first draft stay open,** with their recommendations (section 9).

## 1. The goal

The OO-AP is the OO-2's math card: a microcoded floating-point array processor, module 5, ID `$51`, a
device-protocol card of class 4. It is built three times from one microcode source:

1. a model in ooe-6502;
2. an FPGA card;
3. a discrete bit-slice card.

This repository holds what the three share. Two programs want the card soon: GW-BASIC's singles, and C's `float`
(oocc's stage CF). The owner: "it would be weird if the only thing that used the OOAP was GW-Basic".

## 2. What ooap owns, and what stays elsewhere

### This repository

| Path | What |
|---|---|
| `docs/design.md` | The card's design, moved from oo-2's `hw/expansion/ooap-design.md` and rewritten for the OO-2. |
| `docs/spec.md` | The card's spec, moved from oo-2's `hw/expansion/ooap-emulator-spec.md`. It becomes the card's spec for every build, not the emulator's. The emulator's own notes go to ooe-6502. |
| `contracts/` | The four contracts' documents (section 3), `VERSIONS`, and `host.toml`, the host interface's table that the headers are made from. |
| `include/` | `ooap.inc` (ca65) and `ooap.h` (C), generated from `host.toml`. Consumers vendor them. |
| `ucode/` | The microcode source: bank 0, then the overlays. |
| `tools/` | `microword.py`, `uasm.py`, `crom.py`, `vecgen.py`, `gen_host.py`, `make_fw.py`, `make_vendor.py`, `check_pin.py`, and `requirements.txt` (mpmath, pinned; everything else is the standard library). |
| `ref/` | The reference model (section 5). |
| `vectors/` | The shared test vectors: a small committed set, and the large sweeps on S3. |
| `gwbasic/` | GW-BASIC's own results, made by oodos (contract d). |
| `docs/trace.md` | The microword trace's format, which the emulator, the RTL testbench and the hardware logic analyzer all write. |
| `rtl/`, `boards/` | Later: the FPGA RTL and its testbenches, then the boards. |

### What oo-2 keeps

Only the machine's side:

- module 5, ID `$51`, DP_CLASS 4 and DP_DEVICE `$0051` in `hw/design.md`, with a link to this repository for
  everything else;
- the machine file's `ooap` line;
- the ROM's card list and its diagnostics stage 11;
- `backplane.inc`'s module-level names (`OOAP`, `OOAP_ID`, `OOAP_ID_V1`, `OOAP_DEVICE`, `NB_IRQ_OOAP`).

Its other `OOAP_` equates (registers, bits, JOB's fields, errors and features) are contract (a)'s. They come from
this repository's `ooap.inc`, vendored at a pin (section 4).

**oo-2 isn't edited by this plan.** Its changes are its own milestones (section 6), made on the owner's
word: `hw/expansion/ooap-*.md` replaced by a pointer here, and "The OO-AP" cut to the machine's side.

### The other repositories

| Repository | Builds |
|---|---|
| **ooe-6502** | The model, `ooap`, on the device protocol's base. The base's two additions. The suites, the debugger's commands, and later a Verilated RTL as an engine. |
| **oodos** | The GW-BASIC reference data, from its 1.x GW-BASIC (contract d). Later, device group `$15`, as an addition after 2.0's freeze. Later still, GW-BASIC's floats on the card, when GW-BASIC is ported to 2.x: on the card when one is present and enabled, on the CPU when not (the owner's answer 9). |
| **oocc** | Stage CF: the card's path in the C library, and the vectors as tests of its software float. |
| **oo-2** | The machine's side (above), the kit with the `ooap` line, and the diagnostics' class tests. |

## 3. The contracts

Each contract has its own document in `contracts/` and its own version, `major.minor`, listed in
`contracts/VERSIONS`:

```
host      0.1
firmware  0.1
vectors   0.1
gwbasic   0.1
```

- **Before 1.0,** a contract changes freely, each change named in its document's change log.
- **From 1.0** (the owner's word, at release `ooap-1.0`), a contract only grows. An addition raises the minor.
  Anything that would break a consumer goes to the owner first, named, with why.
- **A consumer tests with `>=`,** never `=`, as the device protocol and OODOS do.

### (a) The host interface: `contracts/host.md`

- **What it covers:**
  - the card's own registers at `+$00-$7F` and their bits;
  - the scalar commands, the formats and the job operations;
  - JOB (`$20`) and UCLOAD (`$30`), with their arguments and replies;
  - the class's errors (`$40-$45`);
  - DP_FEATURES' class bits (byte 2: JOBS, OVERLAYS, DOUBLE);
  - SELFTEST's class bits;
  - the rounding rules and the formats' encodings.
- **Its source:** `host.toml`. `gen_host.py` writes `include/ooap.inc` and `include/ooap.h` from it, each with a
  header naming the contract's version and the ooap commit.
- **How the card reports it:** by its firmware version and feature bits. An ID's revision never changes for firmware.
  `$51` names the hardware.
  - PROPOSED (question 16): DP_FWVER's major.minor is the host contract version the firmware implements, and
    DP_FWBUILD its build.
  - A feature a program may lack gets a bit in DP_FEATURES byte 2.
  - The emulator's HLE reports the version it implements, the same way.

### (b) The firmware image: `contracts/firmware.md`

- **The format:** the device protocol's `OOFW` image (DP_VENDOR `$4F4F`, DP_DEVICE `$0051`). Its payload is a `.MC`
  file with bank 0 (the control store words, the mapping RAM's entries, the constant ROM), as the spec's section 9
  has it. An overlay for UCLOAD is a bare `.MC` with bank 1.
- **Its version:** the `.MC` format's version, and the image's own version (contract (a)'s version plus a build).
- **Release:**
  - `make_fw.py` builds `ap-<major>.<minor>.<build>.fw` from a tagged commit.
  - The image goes to `s3://assets.oneoffendeavors.com/ooap/<major>.<minor>/`, with a `.sha256` beside it. It never
    goes to Gitea's release assets.
  - Releases happen only on the owner's word.
- **How consumers take it:**
  - ooe-6502 vendors the image (as it vendors a kit's ROM). The model builds it in as slot A's image.
  - A real card takes it by FW_BEGIN and FW_COMMIT.

### (c) The test vectors: `contracts/vectors.md`

- **The format:**
  - a file header: magic, the contract's version, the ooap commit, and the operation and mode it covers;
  - fixed-size records: operation, CONTROL's ROUND and SINGLE, format, operands, the expected result, the flags,
    and an exactness code ("exact" or "within n ulp of the true value");
  - the cycle count, where one is fixed.
- **Who reads it:** the emulator's suites, the RTL's cocotb and Verilator testbenches, a card's `APTEST`, and oocc's
  float tests.
- **Where it lives:**
  - the small set is committed here, about 2 MB at most;
  - the large seeded sweeps go to S3, with a `.sha256` each, made only on the owner's word. A suite that wants them
    and lacks them skips (exit 77).

### (d) The GW-BASIC reference data: `contracts/gwbasic.md`

- **What it is:** GW-BASIC's own results for the vectors' operands, in MBF mode with SINGLE:
  - FADD, FSUB, FMUL and FDIV;
  - MBF32 and MBF64 loads and stores;
  - FIX and INT;
  - STR$ and VAL.
- **How it is made:** by oodos's 1.x GW-BASIC (the OO-1's translation, `oodos/gwbasic/`), run by its test runner
  (`oodos/gwbasic/test/run6502.cpp`) in a mode that reads an operand file and writes results.
- **Where it lives:** committed here, in `gwbasic/`, with a header naming the oodos commit, the GW-BASIC build and the
  tool mode's version.
- **It is data, not a build step.** Nothing here builds from oodos.

## 4. Version tracking and pins

- **Releases** are tags on this repository: `ooap-0.1`, then `ooap-0.2` and so on, then `ooap-1.0` when the owner
  freezes the contracts.
  - A release raises its minor version for additions.
  - A release that breaks a contract goes to the owner first.
  - A release's notes list each contract's version.

### The pin file

Each consumer has a file `ooap.pin`, in the same form everywhere.

```
0123456789abcdef0123456789abcdef01234567
release   ooap-0.1
host      0.1
firmware  -
vectors   0.1
gwbasic   -
# the ooap release this repository uses (ooap's docs/plan.md, section 4)
```

- **Line 1 is the commit,** 40 hex digits, alone. So oocc's `ci/fetch-pin.sh`, which reads line 1, takes it
  unchanged, and the form reads like oodos's `OOFS_PIN`.
- **`release`** is the tag. It must name that commit, so a moved tag is caught.
- **One line a contract:** the version the consumer needs at least, or `-` for a contract it doesn't use.
- **`#` starts a comment.**
- **A consumer moves its pin in a branch of its own.**

### The check

`tools/check_pin.py PIN OOAP_TREE [VENDORED]` uses the standard library only, so every consumer can run it from a
checkout at the pin. It checks:

1. the tag in `OOAP_TREE` names the pin's commit;
2. each pinned contract's version in that tree's `contracts/VERSIONS` is at least the pin's, with the same major;
3. a vendored folder, if given, matches: its MANIFEST's sums hold, and its header names the same release and
   commit.

| Consumer | Pin file | What it vendors | Its check |
|---|---|---|---|
| **ooe-6502** | `ooap/ooap.pin`; it names the folder in use, `ooap/<release>/` | `ooap/<release>/`, written by `make_vendor.py`: `MANIFEST` (sums, the release, the commit), `ooap.h`, `microword.h`, `crom.bin`, `ap.mc` (once it exists), `vectors/` (the small set), `gwbasic/` | `tools/check_kit.py` (or a sibling) holds the folder to its MANIFEST and runs `check_pin.py`. `test_ooap_regs` asserts that the model's DP_FWVER is the vendored host contract's version. |
| **oodos** (group `$15`) | `oodos2/ooap.pin` | `oodos2/include/ooap.inc` and `ooap.h` | The build runs `check_pin.py` on a checkout at the pin (as its Makefile takes oofs at `OOFS_PIN`). At run time the group needs DP_DEVICE `$0051` and DP_FWVER at least the pinned host version, and tests DP_FEATURES' bits for JOBS and OVERLAYS, never the ID's revision. |
| **oocc** (CF) | `util/run816/ooap.pin`, beside `oodos.pin` and `ooe-6502.pin` | `ooap.h` into its library's build; the vectors for its float tests | `ci/fetch-pin.sh ooap` fetches the checkout, then `check_pin.py`. A program is built either for the card or for software float. One built for the card checks DP_FWVER and the features at startup and, if the card is absent, disabled or too old, reports that it requires the OO-AP and exits; it doesn't fall back (the owner's answer 9). |
| **oo-2** (ROM diagnostics) | `backplane/bios/ooap.pin` | `backplane/bios/ooap/` (`ooap.inc` and `ooap.h`, with their MANIFEST: `check_pin.py` holds a vendored folder to it), `ooap/ooap.inc` included by `backplane.inc`; from APO3 | `make_kit.py` refuses a kit if the vendored `ooap.inc`'s header disagrees with the pin, and records the pin in the kit's MANIFEST. Stage 11's class tests check DP_FWVER and the features, not the ID's revision. |

## 5. The reference model, the microcode and the tools

### The reference model (`ref/`)

It is Python with mpmath, and independent of every C++ model: the emulator's HLE is written from `docs/spec.md`,
never from this code. It has two layers:

1. **`ref.exact`:** the true value of each operation at high precision (mpmath), then rounded by the card's rules.
   - MBF mode is GW-BASIC's rule, written down from GW-BASIC's routines and held to contract (d).
   - Nearest-even uses guard, round and sticky.
   - SINGLE rounds once, to 24 bits.
   - It gives the exact results for the basic operations and conversions, and the true values that bound the
     transcendentals.
2. **`ref.card`:** the card's own algorithms in Python integers: CORDIC on the constant ROM's tables, range
   reduction, and FTOA and ATOF. It gives the bit-exact results the HLE, the microcode and the RTL must all match.
   `ref.exact` measures its error.

### The microcode and its tools

- **The microword:** the spec's 72-bit word (section 8) and its `.MC` file (section 9). `microword.py` is the one
  source of the field encodings. It writes `microword.h` for the emulator, and later the RTL's package.
- **The assembler,** `uasm.py`, has:
  - symbolic fields, labels and macros (align, normalize, round);
  - BANK handling;
  - the one-cycle pipeline check;
  - the scratch-register split check (question 6);
  - a listing from each address to its source line.
- **`crom.py`** makes the constant ROM: the CORDIC tables and gains, π, ln 2, the divide and square-root seeds, and
  the powers of ten.
- **`vecgen.py`** makes contract (c)'s files from `ref`, with edge cases and seeded random operands.
- **Microcode in ooap's own tests:** question 15 proposes a slow Python microcode simulator, `usim.py`, so that a
  microcode release is proven against the vectors here, before any consumer takes it.

### What "done" means for each operation

| Operation | Done when |
|---|---|
| FLD, FST, FMOV, FNEG, FABS, FINT, FTRUNC, VCONV | Bit-exact against `ref.exact` for every format pair, with the right flags. |
| FADD, FSUB, FMUL, FDIV, FCMP, FSQRT | Bit-exact against `ref` in both modes, with and without SINGLE: correctly rounded in nearest-even mode; in MBF mode FADD, FSUB, FMUL and FDIV are GW-BASIC's own steps (`ref.gw`, the owner's answer 8). In MBF mode with SINGLE, bit-exact against contract (d) too, UNF allowed where GW-BASIC is silent. |
| FXMUL, FXDIV, FXRECIP | Bit-exact against the spec's C definitions (Chocolate Doom's `m_fixed.c` behaviour), the clamp's boundary on both sides. |
| FSIN, FCOS, FTAN | Bit-exact against `ref.card`. Against the true value: within 1 ulp at 32 bits for \|x\| ≤ 2^20, and within 1 ulp at 24 bits under SINGLE. Beyond 2^20, the result is defined and its error recorded. FTAN near a pole: within 2 ulps, and OVF where the result can't be held. |
| FATAN, FATAN2, FEXP, FLN | Bit-exact against `ref.card`, within 1 ulp everywhere. FEXP saturates with OVF and flushes with UNF. FLN of 0 or less gives OPERR. FATAN2(0, 0) gives 0 with OPERR. |
| FTOA, ATOF | Byte for byte against contract (d)'s STR$ and VAL for singles in MBF mode with SINGLE. Elsewhere, ATOF is correctly rounded and FTOA prints the shortest digits that read back the same. |
| Vector jobs | Bit-exact against `ref` in the card's element order. Reductions and FFT passes are exact in that order. NumPy is a sanity check only. |

**IEEE binary32 isn't IEEE arithmetic.** In: infinity becomes ±max with OPERR, NaN becomes 0 with OPERR, and a
denormal becomes 0. Out: overflow saturates to ±FLT_MAX with OVF, and underflow flushes with UNF. oocc's brief
already says so.

**Each transcendental's error distribution** goes into the vectors' README at each microcode release. It is recorded,
and never asserted beyond the bounds above.

## 6. The milestones, by repository

The names don't collide with the Mac app's M6-M8, the scheduler's P1-P7, oocc's C*, the emulator's past M1-M5, or
oodos's S*:

- **AP** for this repository;
- **APE** for ooe-6502;
- **APO** for oo-2;
- **APD** for oodos;
- **CF** for oocc, which is its own stage.

### In ooap

| Milestone | Branch | What lands | Tested by |
|---|---|---|---|
| **AP1** | `docs/founding-plan` | This plan and the README. | Nothing (docs). |
| **AP2** | `docs/import-spec` | oo-2's two documents, imported with their history (question 17). They are rewritten for the OO-2 as `docs/design.md` and `docs/spec.md`: the OO-1 text listed below goes, and the corrections below are made. The four contracts' documents are drafted at 0.1, with `host.toml` and `gen_host.py`. | `gen_host.py`'s unit tests: the headers agree with the table. |
| **AP3** | `feat/ref-basic` | `ref.exact` for formats 0-7, `+ - * /`, compare, square root, FINT, FTRUNC and fixed point; `vecgen.py`; the first vectors; `check_pin.py`; `make_vendor.py`. **Release `ooap-0.1`:** host 0.1, vectors 0.1, no firmware. | `python3 -m unittest`; `ref` against contract (d) once APD1 lands. |
| **AP4** | `data/gwbasic-0.1` | Contract (d)'s first data, from APD1. | `ref.exact` bit for bit against it. A difference is a finding in `ref`'s MBF rule. **As built (2026-12-07, branch `data/gwbasic-0.1`):** `gwbasic/`, 16 files and 843 records from oodos `d4487f1` against `ooap-0.1`; `ref/test_gwbasic.py`. `ref` agrees but for two CSNG records and flag-only UNF and INEXACT, put to the owner as contract (d)'s AP4 proposals and ruled as proposed (2026-12-07); merged; VERSIONS' gwbasic 0.1; no tag. |
| **AP5** | `feat/ref-trans` | `crom.py`; `ref.card` for the transcendentals, FTOA and ATOF; their vectors with error bounds; more GW-BASIC data (STR$, VAL). **Release `ooap-0.3`** (0.2, 2026-12-08, is AP4's data alone, for APE1). | Unit tests; `ref.card` against `ref.exact` within the bounds. |
| **AP6** | `feat/uasm` | `microword.py`'s encodings; `uasm.py`; the `.MC` format; `make_fw.py`; `docs/trace.md`; the kernel's skeleton; `usim.py` if question 15 says so. **Release `ooap-0.4`:** firmware contract 0.1. | The assembler's unit tests; the skeleton under `usim.py`. |
| **AP7** | `feat/ref-jobs` | `ref` for the job operations, in element order; the job vectors. **Release `ooap-0.5`.** | Unit tests. |
| **AP8** | `feat/ucode-*`, one a routine group | Bank 0 in the control store map's order: kernel, primitives, scalar float, fixed point, transcendentals, vector loops, FFT and text, debug. Each group is a release (`ooap-0.5` on). Its firmware image goes to S3 on the owner's word. | `usim.py` over the vectors, bit for bit. |
| **AP9** | `release/1.0` | The contracts frozen; **`ooap-1.0`**. | The consumers at their new pins. |
| **AP10** | `feat/wolf` | `WOLF.MC` (RAYCAST, SPRITEPROJ), started by the owner. | Its vectors under `usim.py`. |
| **AP11-AP14** | later | RTL in `rtl/` (cocotb and Verilator), then the prototype, then the card, then the discrete build, each gated as the design's implementation path says. | Section 7. |

### In ooe-6502

| Milestone | After | What lands | Tested by |
|---|---|---|---|
| **APE1** | AP3 | **The base:** a per-class allocation unit; the OO-AP's is 8 bytes, while video and sound keep 256. **The model:** class `Ooap : DpCard` (`components/devices/include/ooap.h`): its identity (DP_MEMSIZE 4, DP_FEATURES byte 0 FWUPDATE, READ, WIDE and SELFTEST); its own registers; BUSY on the master tick; the IRQ through OWN. **The HLE's first set,** in integers only, with no host floating point, so native and WASM agree. The machine keyword `ooap` with `engine=hle` and `hz=`. `ooap/0.1/` vendored, and `ooap/ooap.pin`. JOB and UCLOAD reply `E_UNKNOWN`. | `test_ooap_regs`, `test_ooap_scalar`, `test_ooap_gwbasic`, `test_ooap_fixed`, `test_ooap_timing`, and diagnostics stage 11's P1-P6 on a test machine. The labels are `emu dp ooap`. `test_dp_base`, `test_dpvideo` and `test_dpsound` guard the base's change. |
| **APE2** | AP5 | The transcendentals, FTOA and ATOF through TEXT; `ooap/0.3/`. | `test_ooap_scalar` with the bounds; `test_ooap_gwbasic` for STR$ and VAL. |
| **APE3** | AP7 | JOB with every operation `$01-$7F`: run checks (`E_RANGE`), strides, packed mode, ACC, COMPLEX, the REPLY at the job's end. MEM_WRITE and MEM_READ (the base's) on channel 4, WIDE. | `test_ooap_jobs`, and `test_ooap_dma` against the real DMA controller revision 4. |
| **APE4** | AP6 | **The microcode engine:** the slices, the 2910, the units, the `microcode` and `check` engines. **The base's second addition:** the booted slot's image given to the class, so FW_COMMIT changes the microcode. UCLOAD by `open_transfer_into()`; the trace as `docs/trace.md` says; the debugger's `ap`, `apr`, `apm`, `apu` and `aps`. | `test_ooap_2901`, `test_ooap_2910` and `test_ooap_ucode`. They are written from our own description and hand-worked cases, not datasheet tables. |
| **APE5** | each AP8 release | `ap.mc` vendored. Each routine runs under `check` against the HLE. | The vector suites under `check`. |
| **APE6** | APO2 | Kit `oo2/0.12` vendored as built. **The OO-AP switch** (the owner's answer 9): the card is fitted only when enabled, **off by default**: a command-line flag (`--ooap`), a C API and test API option, and, in their own re-vendor units, a setting in the WebUI and the Mac app. With it off, module 5 is empty and every suite runs as before. The Mac app and the website stay on their kits until their own re-vendor units. | `tools/check_kit.py`; the kit's ROM and OODOS suites; `test_ooap_monitor` (section 10). |
| **APE7** | AP11 | The Verilated RTL as `engine=rtl`: an optional build, off by default. | The same suites as `check`, with the RTL in place of the microcode engine. |

### In oo-2

| Milestone | After | What lands | Tested by |
|---|---|---|---|
| **APO1** | AP2 | `hw/expansion/ooap-*.md` replaced by a pointer here. "The OO-AP" cut to the machine's side. **Done 2026-12-06** (oo-2 main 4541507). The pin and the vendored header were deferred to APO3 (the owner, 2026-12-06): the ROM uses only `OOAP_ID_V1` until then. | Every link resolves; the ROM unchanged. |
| **APO2** | APE1 | The `ooap` line in `machine/oo-2.machine`, as `ooap 5000-5FFF space=io name=ooap irq drq engine=hle hz=25000000`, fitted only when the emulator's OO-AP switch is on (the owner's answer 9; APE6), and `make_kit.py` run for kit 0.12. | `make_kit.py`'s pin check. |
| **APO3** | APE2 | Diagnostics stage 11's "class's own tests": SELFTEST's class bits, a scalar FADD and FDIV against known results, and DP_FWVER and the features checked. **With them, from APO1:** `backplane/bios/ooap.pin` and the vendored headers in `backplane/bios/ooap/` with their MANIFEST (`make_vendor.py --parts headers`), backplane.inc including `ooap/ooap.inc` in place of its hand-written register equates (the five module-level names stay); and oodos's `tools/oo2_refresh.py` taught to copy `ooap/ooap.inc` with backplane.inc, in the same step, or OODOS 2.x's kernel won't assemble. | ooe-6502's diagnostics suite on the next kit. |

### In oodos

| Milestone | After | What lands | Tested by |
|---|---|---|---|
| **APD1** | AP3 | A mode in `oodos/gwbasic/test/run6502.cpp` that reads ooap's operand files and writes GW-BASIC's results; its output committed into ooap by AP4. | Its own run, over ooap's first operands. |
| **APD2** | APE3 | Device group `$15`: open and close, the scalar calls, JOB, MEM_ transfers on channel 4, UCLOAD. It follows D10's rules (exclusive, PROPOSED there). `oodos2/ooap.pin`. Its own plan first. | Its suites on the kit, through the test API. |

### In oocc

**CF** is oocc's stage. It pins ooap for `ooap.h` and the vectors. A program chooses the card or software
float when it is built; built for the card, it reports "OO-AP required" and exits when no card is present and
enabled (the owner's answer 9). Its card path can start after APE1 for
`+ - * /` and after APE2 for `math.h`. Its software float is tested against the same vectors, in IEEE format 1 with
nearest-even and SINGLE.

### The OO-1 text that AP2 rewrites

**`ooap-emulator-spec.md`** (it becomes `docs/spec.md`)

| Section | What is the OO-1's |
|---|---|
| Header (lines 15-26) | The OO-1 bus revisions, 8.18 MHz, `$E40000`, channel 4 under OODOS 1.0, oo-1 roadmap links. |
| 0, Read this first | The OO-1 bus; a reading list of OO-1 emulator files and OODOS 1.0's rules. The emulator's reading list moves to ooe-6502. |
| 1, Scope | VDATA, the memory range, the job ring, `tools/ooap/` in the emulator; the 6502 library and the 1.x BDOS group. |
| 2, Machine wiring | Rewritten by batch 5. Its options have no machine-file syntax, and it goes to ooe-6502 with the emulator's other notes. |
| 3, Timing | All of it: CPU cycles, `NATIVE_HZ`, `APPLE_HZ`, `clock_hz()`, the accumulator. It becomes the card's clock in general, and ooe-6502's master-tick model (section 8). |
| 4, Registers | Current, but what CONTROL reads after a reset isn't stated. |
| 5, Formats | Current; the GW-BASIC paths should be named as oodos 1.x's. |
| 6, Scalar commands | FTOA and ATOF "at VADDR" (TEXT on the OO-2); the rule "before OODOS 1.0", which becomes contract (a)'s rule. |
| 7, Jobs | The 16-byte descriptor, the queue, HOSTIN/HOSTOUT; JOB is only a note. |
| 8, Microcode engine | Current, apart from the 1-bit BANK (question 5). |
| 9, Toolchain | `tools/ooap/` in the emulator; loading by UCODE/MAPIDX/MAPDATA; `--ooap-ucode`. |
| 10, Debugger | HEAD and TAIL in `ap`; the CLI's `--ooap-trace`; the trace format "in `emulator/docs/`", which becomes this repository's `docs/trace.md`. |
| 11, Tests | Regs ("OAP"), vmem (VDATA, windows, `$E40000`, the aperture, the cartridge), jobs (ring, stop flag, FAIL_TAG), dma (HOSTIN/HOSTOUT), timing ("native and Apple II clocks"). |
| 12, 13 | The OO-1's milestones and decisions. |

**`ooap-design.md`** (it becomes `docs/design.md`)

| Section | What is the OO-1's |
|---|---|
| Header, Overview | The OO-1 bus revisions. "For the OO-1 and OO-2", "a device in the OO-1 emulator", "one host interface for both machines". |
| System architecture | The host box (register window, VDATA, job ring) and "A vector job, start to finish". |
| Microcode and sequencer | Microcode loaded at boot from `AP.MC`; the UCODE port's half a million OO-1 cycles; `ap_load_overlay`; a loose SEQ list where the spec has the Am2910's sixteen. |
| Vector memory and job descriptors | The slot map with the job ring and text buffers; the descriptor; the queue; `$F0`/`$F1`. |
| Host interface, Backplane attachment | Everything below batch 5's notes: `$C280`, "OAP", the MBF40 example, 8.18 MHz, the memory range, the option ROM, the expansion bus chassis. |
| Host software | The ca65 library for both CPUs, the CP/M BDOS group, `A:AP.MC`, `.COM` tools, the transfer framework. Its users are the OO-1's. |
| Game workloads | "The OO-1 needs the OO-AP". |
| Implementation path | The FPGA card "on the OO-1 bus", the OO-1 gates, phase 1 in the OO-1 emulator. The FPGA part becomes section 7's. |
| Parts list | The host interface's decode of "the memory range". Nothing runs the protocol's front end (question 12). |
| Open questions | The OO-1's list. |

### The corrections AP2 makes

1. **JOB:** the packed half and the strides' unit (question 11), the REPLY's +2-3 (question 8), and rounding taken at
   the job's start (question 9).
2. **UCLOAD's bank:** "1 (2-3 reserved)" (question 5).
3. **CONTROL after a reset:** `$02` (question 1).
4. **SELFTEST's class bits** (unwritten). PROPOSED: bit 0 vector memory, bit 1 the control store's and mapping RAM's
   CRC, bit 2 the slices, bit 3 the constant ROM's CRC.
5. **The SEQ row:** the Am2910's sixteen instructions.
6. **The parts list:** a row for the front end (question 12).
7. **Third-party text:** the design cites Mick & Brick by name, which is fine. Nothing from it, or from AMD's or
   Lattice's documents, is copied into this repository. The models and tests are written from our own description.

## 7. The FPGA

**Decided (the owner, 2026-11-20, oo-2's `hw/video-card-hw.md`): the OO-AP uses the same FPGA family as the video
card, the Lattice ECP5.** The video card's prototype is the LFE5U-25F on Muse Lab's iCESugar-Pro module. Its card
plans on the LFE5U-45F, which has the same caBGA-256 package and pins (batch 4's 14, 2026-12-02). The part, the
prototype and the simulation approach for the OO-AP are open (question 13).

### The parts (Lattice's ECP5 selection guide, read 2026-12-06)

| | LFE5U-25F | LFE5U-45F | LFE5U-85F |
|---|---|---|---|
| LUTs | 24 k | 44 k | 84 k |
| sysMEM blocks, 18 Kbit each | 56 | 108 | 208 |
| Block RAM | 1,008 Kbit | 1,944 Kbit | 3,744 Kbit |
| Distributed RAM | 194 Kbit | 351 Kbit | 669 Kbit |
| 18×18 multipliers | 28 | 72 | 156 |
| caBGA-256 (14 × 14 mm), user I/O | 197 | 197 | **not offered** |
| caBGA-381 (17 × 17 mm), user I/O | 197 | 203 | 205 |

**The 85F is not offered in caBGA-256.** So it can't share the 25F's and 45F's package, as the brief for this
plan assumed. An 85F card would be caBGA-381, where all three parts are offered. Lattice's memory guide
(FPGA-TN-02204) was fetched, but couldn't be read as text here. So the block configurations below assume the usual
9-, 18- and 36-bit widths of an 18 Kbit block. They must be checked against that guide before the RTL's memory map
is fixed.

### What the card needs, in 18 Kbit blocks

| Store | Size | Blocks |
|---|---|---|
| Control store | 8K × 72 = 576 Kbit | 32 (72 bits is 2 × 36, 4 × 18 or 8 × 9; no waste) |
| Mapping RAM | 512 × 13 | 1 |
| Constant ROM, at the discrete build's size (5 × 8K × 8) | 40 KB | 20 |
| Constant ROM, at its likely content (the tables, the seeds, the powers of ten; an estimate) | about 4 KB | 2 |
| The protocol's rings (1 KB and 2 KB), DP_DATA's FIFOs | about 4 KB | 4 |
| A soft core for the front end (question 12; the video card's estimate, 32-64 KB) | 32-64 KB | 16-32 |
| Vector memory, 256 KB, 64 bits wide | 2 Mbit | 128 (bytes in 9-bit lanes) |
| The register file (16 × 52 bits), Q, the flags | under 1 Kbit | distributed RAM |
| The multiplier (the 8×8 table) | | 1 multiplier; 4 for a later 32×32 |
| Logic: 13 slices, sequencer, aligner, LZC, crossbar, address generators, the front end | an estimate | about 7-13 k LUTs |

| Fit | 25F (56) | 45F (108) | 85F (208) |
|---|---|---|---|
| The core: control store, map, constant ROM as filled, rings, a 16-block soft core | 55: fits, at the edge | 55: fits | 55: fits |
| The same with a 32-block soft core and a 40 KB constant ROM | 89: **no** | 89: fits | 89: fits |
| Everything, with vector memory on chip | 183-199: **no** | **no** | 183-199 with the constant ROM as filled: **fits**. With the 40 KB constant ROM and a 32-block core, 217: **no** |
| Multipliers and logic | Fit | Fit | Fit |

**So:**

- **The 45F holds the card,** but not its vector memory. The vector memory goes in external SRAM, 64 bits wide. That
  is about 85 pins, which leaves room within caBGA-256's 197 for the bus's 45 or so. It is also the discrete build's
  own shape: its memory board is 8 × 32K×8 SRAM.
- **The 85F holds everything on chip,** single-cycle and dual-ported. But it is a different package (caBGA-381), a
  different footprint, and no module.
- **The 25F prototype holds the core only,** with the vector memory in the module's SDRAM (the IS42S16160B, 32 MB).

### Simulation and debug

- **cocotb** (with Icarus Verilog or Verilator underneath), in this repository: unit testbenches for each module
  (slice, sequencer, aligner, LZC, crossbar), driven by `ref` and the vectors directly, in Python.
- **Verilator** for the whole card:
  - its trace lines are written to `docs/trace.md`'s format and diffed against ooe-6502's microcode engine;
  - the Verilated model is wrapped as a card in ooe-6502 (`engine=rtl`, APE7), so the real OODOS drives the real RTL.
- **Waveforms:** FST from Verilator or Icarus, viewed in GTKWave (or Surfer).
- **On hardware:**
  - Yosys, nextpnr-ecp5 and Project Trellis, as the video card uses;
  - openFPGALoader to load the part;
  - an on-chip logic analyzer capturing the trace's fields (microaddress, D bus, Y bus, flags), read over JTAG or a
    UART, so a capture from hardware diffs against the emulator like any trace.
- **The risk: Verilator's speed against real time.** A 25 MHz card under Verilator will very likely run well below
  real time. It is unmeasured; an estimate is a few MHz of card clock on a desktop.
  - The wrapped card is evaluated only while it is busy, so an idle card costs nothing.
  - A long job slows the whole emulated machine.
  - That is fine for the suites and not for the apps, where the HLE stays.
  - The speed is measured at AP11, recorded and never asserted.

## 8. Timing

- **The spec's counts** are the HLE's until the microcode is measured: FADD 16 microcycles, FMUL 30, FDIV 45, FSQRT
  80, the transcendentals 500-600, FTOA and ATOF 1,200, a job's start 20, and per element 2 an access plus the
  operation.
- **The card's clock** is its own: 25 MHz for the FPGA build, 6 MHz for the discrete.
- **In ooe-6502 it is a rational clock domain on the master tick** (20 × OSC, 286.36 MHz). Neither rate is a whole
  number of ticks, so a rational domain keeps them exact, with no drift and the same native and in WASM.
  - A CMD write at tick t sets BUSY at once. BUSY clears at the tick where the card's count is done, and the card is
    scheduled, so DONE and its interrupt come at that exact tick.
  - A JOB holds the command ring (`Outcome::Wait`) until its last element's tick, then replies.
  - The protocol's transfers take bus time only.
  - In Apple IIe mode the card is idle and out of sight.
- **The microcode engine** runs one microword a microcycle. It is the reference for the RTL's cycle-exact gate.
- **Normalize and align vary with the operands,** so the microcode's counts do too. How the HLE keeps step is
  question 3.

## 9. Questions for the owner

Questions 1-12 are the first draft's; 13-17 are new with this repository. **All 17 decided as PROPOSED (the owner, 2026-12-06, "as recommended"):** each PROPOSED below is the decision.

1. **The default rounding mode.**
   - Options: MBF (GW-BASIC's) or nearest-even.
   - PROPOSED: **MBF, as CONTROL's value after a reset, `$02` (RUN set, the rest 0).** Every client sets its own
     mode at its start, and a card halted at reset would look dead.
2. **GW-BASIC's doubles in full.**
   - Options: (a) not in v1; (b) multi-pass microcode on the 40-bit datapath; (c) 16 mantissa slices.
   - PROPOSED: **(a) now, with (b) kept possible.** Nothing needs doubles yet: oocc's `double` is 32 bits at
     first, and GW-BASIC's port is later. (c) is a different card.
3. **How the HLE's counts keep step with the microcode's.**
   - Options: (a) exact, data-dependent counts in the HLE; (b) constant-time microcode; (c) the microcode is the
     timing reference, `check` compares results and flags bit for bit, and counts are held to a per-operation
     bound.
   - PROPOSED: **(c).** The cycle-exact gate between the microcode engine and the RTL is unchanged.
4. **When the microword freezes.**
   - PROPOSED: **when AP8's kernel runs.** After that, a change goes to the owner, with why, into the design's
     change log.
5. **UCLOAD's bank 1-3 against an 8K control store.**
   - PROPOSED: **keep 8K; bank 1 only, 2 and 3 `E_PARAM`.** One overlay at a time is the design's rule, and
     overlays share the mapping RAM's `$80-$BF`.
6. **A scalar command while a job runs.**
   - Options: (a) the job's loop tests "host command pending" between elements; (b) wait for the job's end;
     (c) yield every N elements.
   - PROPOSED: **(a),** with the scratch registers split (R8-R11 scalar, R12-R15 jobs) and checked by `uasm.py`.
7. **The emulator's default engine after APE5.**
   - PROPOSED: **decided on a measurement, brought to the owner once.** Lean to the HLE in the apps if the
     microcode engine can't keep real time in WASM.
8. **When an exception ends a job.**
   - Options: (a) any of OVF, UNF, DZ or OPERR ends it; (b) it runs to its end and the REPLY names the first
     exception and its element; (c) a flag chooses.
   - PROPOSED: **(b).**
9. **Rounding and SINGLE in a job.**
   - PROPOSED: **CONTROL's, as it is when the job starts.**
10. **Transcendentals: accurate, or GW-BASIC's.**
    - PROPOSED: **CORDIC within 1 ulp** (section 5). GW-BASIC's printed digits change for SIN, EXP and the rest.
      `+ - * /`, the conversions, STR$ and VAL stay bit for bit. GW-BASIC's polynomials stay possible as an
      overlay.
11. **JOB's packed half and the strides' unit.**
    - PROPOSED: **an offset's bit 15 is the half when packed, and strides count elements.**
12. **Who runs the protocol's front end on a real card.**
    - Options: (a) the FPGA's logic or a soft core, and a microcontroller on the discrete control board; (b) the
      microcode.
    - PROPOSED: **(a),** designed with the RTL, with a row in the parts list now.
13. **The FPGA: the part, the prototype, and simulation and debug.**
    - **Prototype.** PROPOSED: **the LFE5U-25F on the iCESugar-Pro**, the video card's module, with the core on
      chip and the vector memory in the module's SDRAM. The microclock is slowed until a slot's access fits a
      microcycle, so traces still match the emulator cycle for cycle at that clock.
    - **The card.** Options:
      - (a) **the LFE5U-45F in caBGA-256** (the video card's part, package and footprint), with the vector memory in
        64 bits of external 10 ns SRAM;
      - (b) **the LFE5U-85F in caBGA-381,** everything on chip, if the constant ROM stays near its content's size
        (section 7).
    - PROPOSED: **(a).** One part and one footprint across the OO-2's two FPGA cards. And external vector SRAM is the
      discrete build's own memory board, so the FPGA card is a step toward it.
    - **Simulation and debug.** PROPOSED: **all of section 7's:**
      - cocotb for the module testbenches, driven by `ref`;
      - Verilator for the whole card, diffed by trace, and wrapped in ooe-6502 as `engine=rtl`;
      - FST waveforms;
      - openFPGALoader and an on-chip analyzer of our own on the trace's fields.
    - Verilator's speed is measured and recorded, not promised.
14. **The licence.**
    - PROPOSED: **MIT for everything here,** as the other repositories have it: code, microcode, tools, data, RTL
      and the boards. The OOE logo is all rights reserved, with a `LOGO-NOTICE.md`, as in oo-1, oo-2 and ooe-6502
      (since 2026-12-10, `TRADEMARKS.md`, with the names' and logos' trademarks first).
    - mpmath (BSD) is a tools dependency only, never vendored.
    - The GW-BASIC data are results computed by our translation of Microsoft's MIT-licensed GW-BASIC.
    - The alternative for the boards is a hardware licence (CERN-OHL-P). It is not recommended: it gains nothing for
      a one-off design.
15. **A Python microcode simulator in ooap (`usim.py`).**
    - PROPOSED: **yes.** It is slow, exact, and independent of the emulator's C++ engine, so a microcode release is
      proven here before any consumer takes it. Two independent engines agreeing is itself a check. It gives cocotb
      a cycle reference before the emulator is involved.
16. **What DP_FWVER means.**
    - PROPOSED: **DP_FWVER's major.minor is the host contract's version the firmware implements; DP_FWBUILD is the
      build.** Consumers test it with `>=`, and test DP_FEATURES' bits for what may be absent. The ID's revision is
      the hardware's alone.
17. **How the documents move.**
    - Options: (a) imported with their history from oo-2 (the two paths' commits replayed here); (b) copied, naming
      oo-2's commit.
    - PROPOSED: **(a),** as oo-2 itself took its files from the OO-1 "with its history". oo-2 then replaces them
      with a pointer here (APO1).

## 10. What the owner sees first

**Scalar add, multiply and divide, from the ROM's monitor, after APE1 and APO2/APE6 (kit `oo2/0.12`), with the OO-AP switch on.**

Open the kit, break into the monitor's `*`, and drive the card at `F85000`. Only the address and the bytes are typed;
the words after them are notes:

```
F85006: 06              FMT = 6, MBF32 (GW-BASIC's single)
F85008: 00 00 20 82     OPBUF = 2.5
F85005: 10              REGSEL: R1
F85004: 01              FLD: R1 = 2.5
F85008: 00 00 40 81     OPBUF = 1.5
F85004: 0A              FMUL: R1 = R1 x 1.5
F85005: 01              REGSEL: source R1
F85004: 02              FST: OPBUF = R1
F85008.F8500B           00 00 70 82  = 3.75
```

- FADD (`08`) and FDIV (`0B`) work the same way. A divide by 0 sets ERRCODE's DZ (`F85007`).
- `T` at the monitor shows diagnostics stage 11 passing the protocol's checks on the card.
- The same exchange is ooe-6502's `test_ooap_monitor`.

## 11. Risks

- **The microcode engine's speed, and Verilator's.** Either may fall short of real time, in WASM above all. The HLE
  stays the apps' engine where needed. Both speeds are measured, recorded and never asserted.
- **The HLE and the microcode drifting.** `check` runs at every microcode release, and `usim.py` runs before it.
- **Pins going stale.** There are four consumers and four contracts. One pin form and one check script, sums on
  everything vendored, versions tested with `>=`, and each pin moved in its own branch.
- **The GW-BASIC data are the OO-1's.** If the OO-2's later port changes the math routines, APD1's mode is rerun
  against it and contract (d) gains a set.
- **Transcendental accuracy** over a full range is hard. The 2^20 bound and the recorded errors keep it honest.
- **The OO-1 text read as current.** AP2 comes first, and the consumers cite `docs/spec.md` at a pin, never oo-2's
  old files.
- **The base's changes reaching video and sound.** Their suites run on each base branch.
- **A tenth card in the kit.** A ROM or OODOS suite that counts the cards is fixed once in APE6, or stops counting.
- **The 85F's package.** It isn't the video card's, which is one more reason for question 13's (a).
- **FPGA memory figures from the selection guide only.** The block configurations are checked against Lattice's
  memory guide before the RTL's memory map.
- **Scope pulled toward games.** AP10 waits for the owner.
- **Third-party text.** No datasheet text or tables, AMD's or Lattice's, are copied; models and tests come from our
  own description and hand-worked cases.
- **Discrete parts** (Am2901, IDT39C01, Am2910) are new-old stock. This is a risk for AP14, not before it.

## Deferred

These are additions after this plan, not built by it:

- OODOS group `$15` (APD2's own plan);
- GW-BASIC's floats on the card, with GW-BASIC's 2.x port;
- oocc CF's card path;
- OO-Amp's FFT on the card;
- `DOOM.MC` and the video card's draw commands;
- doubles in full (question 2, (b) or (c));
- the RTL, the cards and the discrete build (AP11-AP14), each with a plan of its own when its turn comes.

## The owner's answers

1. The OO-AP is its own repository, `ooap` (2026-12-06).
2. The repositories work by versioned contracts, with pins (2026-12-06).
3. The reference model is Python with mpmath, independent of the emulator; the tools are Python (2026-12-06).
4. Questions 1-17 of section 9, all as PROPOSED ("as recommended, record the ooap answers and merge the plan", 2026-12-06).
   Among them: MBF the default rounding; no doubles in v1; the microcode the timing reference; CORDIC within 1 ulp,
   with `+ - * /` and the conversions bit for bit with GW-BASIC; the 25F on the iCESugar-Pro to prototype, the 45F in
   caBGA-256 with external vector SRAM for the card; MIT for everything, the logo all rights reserved; `usim.py`;
   DP_FWVER's major.minor the host contract's version; the docs moved from oo-2 with their history.
5. **Real hardware on hand** (the owner, 2026-12-06): a few LFE5U-25F iCESugar-Pro development kits, for real-world
   testing of the prototype (AP12) and of the RTL as it grows, alongside the simulation of section 7.
6. **AP2's twelve PROPOSED items, as recommended** (the owner, 2026-12-06): among them the headers in `include/`
   generated by `gen_host.py` and stamped at vendoring by `make_vendor.py`, not committed (section 2's table is read
   that way); the firmware image the microcode only; GW-BASIC's errors mapped to ERRCODE's bits. Each PROPOSED in
   `docs/spec.md`, `docs/design.md` and `contracts/` from AP2 is the decision.
7. **The licence files** (2026-12-06): `LICENSE` (MIT) and `LOGO-NOTICE.md`, added with AP2, as question 14 decided
   (renamed `TRADEMARKS.md` on 2026-12-10, the trademarks first).
8. **AP3's MBF rounding: option 1, as recommended** (the owner, 2026-12-06).
   - MBF mode follows GW-BASIC's own steps, quirks included, bit for bit (`ref.gw`).
   - Nearest-even mode rounds once, correctly.
   - An underflow in MBF mode is GW-BASIC's 0, with UNF set, which contract (d) allows as a difference in flags only.
   - AP3's eleven PROPOSED items are decided as recommended, the vectors' cap rising to 4 MB at AP5. Where an
     arithmetic tie rule meets GW-BASIC's steps in MBF mode, GW-BASIC's steps win.
   - [docs/ref.md](ref.md) records it.
9. **The card is optional, and who falls back** (the owner, 2026-12-06):
   - **The emulator** fits the OO-AP only when a flag or switch enables it, off by default (APO2, APE6).
   - **GW-BASIC** (its 2.x port) uses the card when one is present and enabled, and does its arithmetic on the CPU
     when not. Its results are the same either way in MBF mode, since the card's MBF mode is GW-BASIC's own steps.
   - **A C program** is built either for the card or for software float. One built for the card reports that it
     requires the OO-AP and exits when the card is absent, disabled or too old; it doesn't fall back.
