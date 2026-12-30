# Contract (b): the firmware image

**Version 0.3 (ooap issue 46, 2026-12-30; 0.2 at ooap issue 29, 2026-12-29; 0.1 at AP6, 2026-12-18; drafted at
AP2).** Before 1.0 this contract changes freely, each change in the change
log below; from `ooap-1.0` it only grows ([the plan, section 3](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md#3-the-contracts)). The first image
is made at AP6, by `tools/make_fw.py`; `tools/mcfile.py` writes and loads both files as this contract says, and is
the reference for a consumer's loader.

The OO-AP's resident microcode is the device protocol's firmware: two images in the card's flash, one booted, the
other kept, updated by FW_BEGIN and FW_COMMIT, booted on trial with a fallback (oo-2's `hw/design.md`, "The device
protocol", "Firmware"). This contract is what an image holds, how an overlay for UCLOAD is laid out, and how both
are versioned and released.

## The image

An image is the protocol's `OOFW` image: its 32-byte header, then a body.

| Header bytes | What, for the OO-AP |
|---|---|
| +0-3 | `OOFW` in ASCII |
| +4-5 | `$4F4F`, DP_VENDOR's |
| +6-7 | `$0051`, DP_DEVICE's |
| +8 | the header's version, 1 |
| +9 | reserved, 0 |
| +10-11 | the image's version, major then minor: **the host contract's version this microcode implements** (the plan's question 16), which DP_FWVER reads once it runs |
| +12-13 | its build, which DP_FWBUILD reads |
| +14-15 | reserved, 0 |
| +16-19 | the body's length |
| +20-23 | the body's CRC-32 |
| +24-27 | reserved, 0 |
| +28-31 | the CRC-32 of +0-27 |

Multi-byte fields are little-endian. The CRC-32 is the common one, as the protocol's: polynomial `$04C11DB7`,
reflected, started at `$FFFFFFFF` and inverted at the end.

**The body is a `.MC` file with bank 0** (below): the control store's resident words, the mapping RAM's entries and
the constant ROM. The card fills its control store, mapping RAM and constant ROM from it at power-on and at
FWRESTART, and sets STATUS's UCODE.

**What the card checks** at FW_COMMIT, before it writes the image: the header's magic, vendor, device, version and
both CRCs (the protocol's), and then the body's: the `.MC` magic, its format version, bank 0, the lengths, its CRC,
its entries, and its `needs` bits (a bit this firmware doesn't know). Any failure is the protocol's `E_FIRMWARE`, and
nothing is written.

**PROPOSED: the image is the microcode only.** A build's own front end (the FPGA's bitstream, a soft core's program)
is that build's, loaded by its own path, and isn't in the `OOFW` image at 0.1. If a later build wants its front end
updated by FW_BEGIN too, the body gains a section after the `.MC`, as an addition.

## The `.MC` file

One file for the resident bank and for an overlay, at **format version 2** (0.2; version 1 is retired). Little-endian,
except the words.

| Offset | Size | What |
| --- | --- | --- |
| 0 | 6 | `OOAPMC` in ASCII |
| 6 | 1 | the format's version: 2 |
| 7 | 1 | the bank: 0 resident, 1 overlay |
| 8 | 1 | the revision. Bank 0: the microcode's, whose low nibble VER reads. Bank 1: the overlay's own, shown in OVREV |
| 9 | 1 | *h*, the header's length in 4-byte units: 12 (48 bytes) at version 2. A reader skips to 4*h*, whatever it knows of the header |
| 10 | 2 | *n*, the words: 1-4,096 |
| 12 | 2 | *m*, the mapping entries. Bank 1: 1-64 |
| 14 | 2 | *c*, the constant ROM's bytes: bank 0, 0-40,960, a multiple of 5; bank 1, 0 |
| 16 | 8 | the name, ASCII, upper case, padded with spaces (`DOOM    `): OVNAME's and the debugger's |
| 24 | 2 | *k*, the call table. Bank 0: the entries its table holds. Bank 1: the entries it uses (the highest called + 1, 0 for none) |
| 26 | 2 | reserved, 0 |
| 28 | 4 | `needs`: what the card must understand to run this file (below) |
| 32 | 16 | reserved, 0 |
| 4*h* | 9*n* | the words, 9 bytes each, most significant byte first (bit 71 is the first byte's bit 7) |
| … | 8*m* | the mapping entries: an index (2 bytes, 0-511), a microaddress (2 bytes, 13 bits), the attributes (4 bytes, reserved, 0) |
| … | *c* | the constant ROM |
| … | 4 | the CRC-32 of everything before it |

The file is exactly that long: nothing follows the CRC. The largest overlay at version 2's own header is 37,428 bytes
(48 + 9 × 4,096 + 8 × 64 + 4) and the smallest 69 (*n* = *m* = 1). UCLOAD takes up to 38,400: 4 × 255, the longest
header *h* can name, + 9 × 4,096 + 8 × 64 + 4.

- **The words** go to the bank's own addresses from its start: bank 0's to `$0000-$0FFF`, bank 1's to
  `$1000-$1FFF`. A word's fields are [docs/microword.md](../docs/microword.md)'s, with the codes of the spec's
  section 8 (below, "The microword's codes at 0.3"). The words past *n* are left as they
  are (bank 1's are left empty, all 0). A word of all 0 is JZ: a jump to `$0000`, the reset.
- **The mapping entries:** index *n* is scalar command *n*'s routine (CMD's whole byte, so CMD `$43`, FMOV with the
  register bit, has an entry of its own), `$100` + *n* job operation *n*'s (the spec, section 8). The entries are in
  ascending order of index, each index once. An entry's microaddress is in the file's own bank, **and before word
  *n***: an entry into the empty words past them would run JZ, the reset, in the middle of a job, which would never
  reply. Bank 0's file may name any index but `$180-$1BF`; an overlay's names only `$180-$1BF` (job operations
  `$80-$BF`), and anything else makes it refused. The attributes are kept for later per-operation facts (an
  operation's results in its REPLY, say), so an entry never needs a new size.
- **An entry not named** holds `$0001`, the kernel's no-routine trap (decided, 2026-12-18): a scalar command that reaches
  it ends with NOUCODE. The front end refuses a job whose entry wasn't named with `E_NOUCODE`, before it runs, so a
  job never reaches the trap. The resident microcode keeps `$0000` for its reset and `$0001` for the trap.
- **The constant ROM** is 40,960 bytes at most (8,192 words): words of 40 bits, five bytes each, least significant
  byte first, word 0 first. The FPGA build holds what the file gives; a word past it reads 0. Its layout is below.
- **An overlay for UCLOAD** is a bare `.MC` with bank 1: no `OOFW` header. The card checks it as contracts/host.md's
  UCLOAD says, and refuses a bad one whole, leaving bank 1 empty.

**`needs`** names what the whole card must have to run the file: its hardware, its front end and its microcode, not
only its loader. A card refuses a file with a bit it doesn't know: an overlay with `E_UCNEED`, a firmware image with
`E_FIRMWARE`.

| Bit | What |
| --- | --- |
| 0 | VMEM's LDPTR, with bounded address units ([docs/microword.md](../docs/microword.md#vmem-vector-memory-and-the-address-units)). `uasm.py` sets it when any word uses VMEM code 15 |

The other bits are reserved, 0.

**The microword's codes at 0.3** (ooap issue 46, U1-U6, changed in place): the 72 bits and their fields stay, and
these codes are what a word in a `.MC` file means from this version: MSEL, with DSRC's product, names a part of the
one-cycle 32 × 32 product of the multiplier's latches (it named a pair of bytes for the table); ALIGN shifts by bits,
0-40, not bytes; SGN code 11 is DSTEP, a divide step, and code 12 TSTLT, a signed "less than"; the format latch's
codes 11 and 12 are RAWS and RAWU, an element's raw two's complement bits, and 13 is ARGS2, the job's second
argument latch, with format 9, ARGS, redefined beside it. A file assembled before them means something else on this
card, so every `.MC` is assembled again; no file is kept running and **no `needs` bit marks the new codes**, since
no card has the old ones. Their exact encodings are `tools/microword.py`'s and docs/microword.md's, which follow in
ooap issue 46's step 3. The `.MC` format itself is unchanged: version 2.

**How the format grows without breaking:** a reserved field is written 0 and ignored on reading. A new field that an
older card may safely ignore goes in reserved bytes, or in a longer header (*h*), at the same version. A new field
the card must understand sets a `needs` bit. Only a change to the existing fields' meaning would be version 3, and
the aim is never to need one.

## The call table

**An overlay calls bank 0 through a table of fixed entry points, never at a routine's own address,** so a firmware
that moves a routine leaves every shipped overlay working. Entry *i* is one word at `$0080` + *i*, in the kernel's
block, that jumps (CJP) to its routine (`ucode/calls.uc`): one microcycle a call. There is room for 128.

- **Entry *i* never moves or changes meaning;** new entries go at the end. Bank 0's header says how many it holds
  (*k*), and an overlay's how many it uses: an overlay that needs more than the card's has is refused (`E_UCNEED`).
- **Its stack depth and what it changes are frozen with it,** and a later firmware may only shrink either. The
  Am2910's stack is 5 deep, and a push when it is full silently writes over the top (docs/microword.md, "SEQ"), so
  `uasm.py` works out from the words how deep each entry goes, and refuses an overlay operation whose deepest call
  path, through the table's depths, goes past 5. The depth is what the entry pushes, below the overlay's own call
  into it. **The frozen table is `contracts/calls.sym`,** the last release's `calls.sym`, written there at each
  release before its tag: `make_fw.py` refuses a bank 0 whose table breaks it (an entry moved, renamed or gone,
  deeper, changing more, or changed in whether it returns) or a tree with a call table and no frozen one, and new
  entries go after it. `make_fw.py --release` refuses a release whose `contracts/calls.sym` isn't the table it
  builds, so each tag carries its own record.
- **A scalar routine goes at most 2 deep, and changes only what `jnext` lists** (`uasm.py` refuses one that doesn't,
  in bank 0), so `jnext`, which serves one, has a fixed depth, 3, and fixed changes: never R12-R15, a pointer or
  the counter, which an overlay's job keeps across it.
- **Every entry is job-safe:** none reaches HOST DONE, TEXT or OPBUF (`uasm.py` refuses one that does), since those end
  or write a *scalar* command and an overlay's operation is a job. A scalar command served at `jnext` is the one
  exception, and is its own.
- **What an entry changes** an overlay keeps nothing in across the call: the registers, Q, sticky, the flags, the
  format latch, the ROM index, the multiplier's latches (`ma`, `mb`), the Am2910's counter (`ct`, loaded by LDCT or
  counted by RPCT) and the pointers. The register rules are docs/microword.md's: R12-R15 are the job's, kept across
  `jnext`; R8-R11 are anyone's within an element.
- **`calls.sym`** (`make_fw.py --calls`, `uasm.py --calls`) lists each entry: its name, its address, its depth and
  what it changes, and `noreturn` for `jend`. An overlay is assembled against it (`uasm.py --import calls.sym`), and
  the kernel's names (RM, RW, RJ, the error bits) are `ucode/names.uc`, which an overlay includes.
- **The constant ROM's tables** only add tables after them, so an overlay may read them by LDROM as they are.

At bank 0's revision 2, as `calls.sym` gives it, entries 0-12:

| Entry | Name | Depth | Changes | What |
| --- | --- | --- | --- | --- |
| 0 | `jargs` | 0 | R8, R12, sticky, the format latch | a job's first call: its arguments into RJ (R12), then `jrest` |
| 1 | `jrest` | 0 | R8, sticky, the format latch | RM from RJ, the format latch from the job's FMT, sticky clear |
| 2 | `jnext` | 3 | R0-R7, R8-R11, Q, sticky, the flags, the format latch, the ROM index, the multiplier's latches | an element's end, or a step of a walk: a waiting scalar command served, then `jrest` |
| 3 | `jend` | 3 (noreturn) | as `jnext` | the job ends: its REPLY, after a waiting scalar command is served. Branched to (CJP) from the operation's top level, never called (`uasm.py` refuses a CJS to it); its depth and changes are what the branch to it may use, as `calls.sym` gives them |
| 4 | `norm` | 0 | R9, the flags | RW normalized (its mantissa not 0) |
| 5 | `round` | 0 | R9, R10, sticky, the flags | RW rounded by RM's mode |
| 6 | `range` | 0 | R9, the flags | RW held to MBF's range: OVF, UNF |
| 7 | `zero` | 0 | R9 | RW = 0 |
| 8 | `max` | 0 | R9, the flags | RW = ±max at RM's precision |
| 9 | `denorm` | 0 | R9, Q, sticky, the flags | RW shifted right to RK's exponent |
| 10 | `toint` | 1 | R9, R11, Q, sticky, the flags | RW to an integer of RT's exponent bits: OPERR when it saturates |
| 11 | `fldv` | 1 | R9-R11, sticky, the flags, pointer A | RW = the element at pointer A, loaded by RM's FMT as FLD loads; A steps |
| 12 | `fstv` | 2 | R8-R11, Q, sticky, the flags, the format latch, pointer D | the element at pointer D = RW, stored by RM's FMT as FST stores; D steps |

**New at 0.3** (ooap issue 46, step 4), after entry 12 and in this order, for overlays built on the new datapath
(`ucode/fixint.uc`, and `jargs2` in `ucode/kernel.uc`), as `calls.sym` gives them and frozen with the rest. An
integer here is **raw**: a 32-bit value at mantissa bits 39-8, bits 7-0 0, as the RAWS and RAWU formats load it;
two's complement, or unsigned where an entry reads RM's UNSIGNED (the job's FLAGS, which `jrest` puts in RM's
mantissa; SAT likewise). The registers' sign bits aren't the value's. The arithmetic entries take RW and RT and answer in
RW, and none of the eight calls another routine:

| Entry | Name | Depth | Changes | What |
| --- | --- | --- | --- | --- |
| 13 | `fxmul` | 0 | R9, the multiplier's latches | RW = FixedMul(RW, RT), exact (the product's FIX part) |
| 14 | `fxdiv` | 0 | R9-R11, Q, sticky, the flags | RW = FixedDiv(RW, RT), exact, by DSTEP, with host.md's answers and flags where id's code has none: OPERR, and DZ for RT = 0 |
| 15 | `imul` | 0 | R9, R11, sticky, the flags, the multiplier's latches | the 64-bit product of RW and RT: its low 32 bits in RW, its high 32 in RK; signed, or unsigned with RM's UNSIGNED |
| 16 | `idiv` | 0 | R9, R10, Q, sticky, the flags | RW = RW ÷ RT, truncated toward zero, by DSTEP; signed, or unsigned with RM's UNSIGNED. RT = 0: DZ, and 0 for RW = 0, else the largest or smallest by RW's sign. INT32_MIN ÷ −1 wraps, or with RM's SAT gives INT32_MAX with OVF |
| 17 | `ildv` | 0 | R9, sticky, the flags, the format latch, pointer A | RW = the element at pointer A, raw by its unit's width: sign-extended (RAWS), or zero-extended with RM's UNSIGNED (RAWU); A steps |
| 18 | `istv` | 0 | sticky, the format latch, pointer D | the element at pointer D = RW, raw: its low bytes by D's width; D steps |
| 19 | `icmp` | 0 | the flags | RW against RT, by TSTLT: Z equal; N RW < RT signed; C RW ≥ RT unsigned |
| 20 | `jargs2` | 0 | R13, sticky, the format latch | the job's second argument latch, ARGS2 (PARAM in bytes 0-1, ROWS in 2-3, MODES in 4), into R13 (RJ2); after `jargs` |

`ildv`, `istv` and `jargs2` put the format latch back after them (to RM's FMT, and `jargs2` to RJ's), so `fldv`
and `fstv` go on working between them.

`fldv` and `fstv` are FLD's and FST's job-safe entries: they share the scalar routines' format code (`fldcvt`,
`fstcvt`) and end with CRTN. `fstv` may set SINGLE in RM (a store that rounds to 24 bits) and leaves the format
latch at RM's FMT.

## The constant ROM's layout

The microcode reads the ROM onto the D bus at IMM plus its ROM index (docs/microword.md); ooe-6502's HLE reads the
same tables from the vendored `crom.bin` (the same bytes). So the tables' places are this contract's: at 0.1 they are
`tools/crom.py`'s, in this order, and a later version only adds tables after them. A value wider than a word takes
several, least significant first; every value is unsigned but `GW_FOTB`'s, which are signed bytes. What each holds,
and its precision, is [docs/ref.md, "`ref.card` and the constant ROM"](../docs/ref.md#refcard-and-the-constant-rom).

| Table | Address | Entries | Words each | What |
| --- | --- | --- | --- | --- |
| `ATAN` | `$0000` | 34 | 2 | atan(2^-i), i = 0-33, at 2^-61 |
| `KINV` | `$0044` | 1 | 2 | the circular CORDIC's gain's inverse, at 2^-61 |
| `ATANH` | `$0046` | 34 | 2 | atanh(2^-i), i = 1-34, at 2^-61 |
| `KHINV` | `$008A` | 1 | 2 | the hyperbolic CORDIC's gain's inverse, at 2^-61 |
| `PIO2` | `$008C` | 1 | 3 | π/2, at 2^-96 |
| `LN2` | `$008F` | 1 | 3 | ln 2, at 2^-96 |
| `RECIP_SEED` | `$0092` | 256 | 1 | 1/m, m in [1, 2), at 2^-16 |
| `RSQRT_SEED` | `$0192` | 256 | 1 | 1/√m, m in [1, 4), at 2^-16 |
| `POW10` | `$0292` | 20 | 2 | 10^0-10^19, exact |
| `GW_MDPTEN` | `$02BA` | 39 | 2 | GW-BASIC's powers of ten, MBF64's 8 bytes |
| `GW_TENTH` | `$0308` | 1 | 2 | GW-BASIC's .1, MBF64's 8 bytes |
| `GW_FOTB` | `$030A` | 256 | 1 | GW-BASIC's `$FOTB` |
| `GW_FOSTB` | `$040A` | 3 | 1 | GW-BASIC's `$FOSTB` |
| `GW_FOITB` | `$040D` | 5 | 1 | GW-BASIC's `$FOITB` |

## Loading

What a consumer does with a file, and what the card does (`tools/mcfile.py` does it so, for `usim.py`):

1. **An `OOFW` image,** at FW_COMMIT: the header's magic, vendor `$4F4F`, device `$0051`, header version 1, its
   reserved fields 0 and its CRC; the body's length and CRC; then the body as a `.MC` with bank 0, below. Any failure
   is `E_FIRMWARE`, and nothing is written.
2. **A `.MC`,** in this order: the magic; the format's version, 2; the bank (0 in an image, 1 by UCLOAD); the
   lengths: *h* 12 or more, *n* 1-4,096, *m* (an overlay's 1-64), *c* (a multiple of 5, at most 40,960, and 0 in an
   overlay), and the file exactly what they give; the CRC; the mapping entries in order, each index once, each the
   bank's to name, each microaddress in the bank and before word *n*; then the `needs` bits, and (an overlay) *k*
   against bank 0's. The reserved fields and the header past what the reader knows are ignored.
3. **Booting** (power-on and FWRESTART), from the image marked to boot: the control store's bank 0 from the words,
   bank 1 emptied and OVINFO none, every mapping entry set to `$0001` and then the file's entries written, the
   constant ROM from its bytes, VER's low nibble from the revision, the call table's length from *k*; STATUS's UCODE
   set; the sequencer starts at `$0000`.
4. **An overlay** (UCLOAD), as contracts/host.md's UCLOAD says: bank 1 emptied, the entries `$180-$1BF` set to
   `$0001` and OVINFO cleared when the transfer opens; the words written as they arrive; the file checked whole at
   the transfer's end, and only then the entries written and OVINFO set. A refusal, an XABORT or a reset during the
   transfer leaves bank 1 empty. DP_CTRL's RESET keeps a loaded overlay; FWRESTART empties it.

A model may take a file from disk too, but the state it gives must be what the same file gives through the protocol
(the spec, section 9).

## Versions

- **The `.MC` format's version** is +6: 2 at this contract's 0.2 (1 at 0.1, retired). A new version of the format is
  a new version of this contract.
- **An image's version** is the host contract's (+10-11) and a build (+12-13): `ap-0.1.7` implements host 0.1, build 7;
  an image for host 0.4 is `ap-0.4.N`.
  Builds count up within a major.minor and never repeat.

## Release

- **`make_fw.py`** (AP6) builds `ap-<major>.<minor>.<build>.fw` from a tagged commit of this repository:
  `tools/make_fw.py --build N --release ooap-X.Y OUTDIR` assembles `ucode/bank0.uc`, adds the constant ROM, wraps it
  and loads it back before it writes it; `--mc` writes the bare `.MC` (`ap.mc`) and `--calls` the call table's
  symbols (`calls.sym`). The build number and the commit are in the release's notes. `--dev`
  builds from a tree as it is, for tests; such an image is never released.
- **Where it goes:** `s3://assets.oneoffendeavors.com/ooap/<major>.<minor>/`, with a `.sha256` beside it; never
  Gitea's release assets.
- **When:** only on the owner's word.

## How consumers take it

- **ooe-6502** vendors the image, as it vendors a kit's ROM, and builds it into the model as slot A's image (APE5).
- **A real card** takes it by FW_BEGIN and FW_COMMIT, from the ROM's monitor or OODOS's tool, and boots it on trial.
- **An overlay** is a program's own file, written by the program with the SDK's tools (`uasm.py`, the call table's
  symbols, and `usim.py` with bank 0's image to test it), and sent by UCLOAD. It goes in the program's bundle,
  `NAME.APP`, beside its `COMMAND.816`; its tables and constants are other files there, loaded into handles, not in
  the `.MC`. No game's overlay lives in ooap: `ucode/examples/example.uc` is ooap's own small example, for its tests.

## Change log

- **0.3 (2026-12-30, ooap issue 46), decided by the owner, changed in place:** the microword's codes U1-U6 (MSEL's
  product parts, ALIGN's bit shifts, DSTEP, TSTLT, the raw formats, ARGS redefined and ARGS2), with every `.MC`
  assembled again and no `needs` bit for them; the call table's entries 13-20 (`fxmul`, `fxdiv`, `imul`, `idiv`,
  `ildv`, `istv`, `icmp`, `jargs2`). The `.MC` format stays version 2, and `needs` bit 0 (LDPTR) stays as it is.

- **0.2 (2026-12-29, ooap issue 29), decided by the owner:** the `.MC` file's format version 2, for both banks, and
  version 1 retired: a header length, a name, the call-table count *k*, the `needs` word (bit 0 LDPTR), reserved
  room, and 8-byte mapping entries with attributes; an entry's microaddress before word *n*; the call table at
  `$0080-$00FF`, each entry's depth and changes frozen and only shrinking, every entry job-safe, a scalar routine at
  most 2 deep; UCLOAD's loading steps (bank 1 emptied at the open, the entries written last). `calls.sym`.

- **0.1 (2026-12-06, AP2):** first draft: the protocol's `OOFW` header for the OO-AP, its version the host
  contract's, the `.MC` format from the OO-1's emulator spec (section 9) with bank 1 the only overlay bank. PROPOSED:
  the image the microcode only; the mapping entries each bank may name.
- **0.1, AP6 (2026-12-18):** made real by the first image (`make_fw.py`, `mcfile.py`, `uasm.py`): the constant ROM's
  bytes (5 a word, little-endian) and its tables' layout, `crom.py`'s, fixed; the mapping entries in order, each
  once, in the file's bank; the file exactly its length; the loading steps written down. Decided: an entry not
  named holds `$0001`, the kernel's no-routine trap. No field of the image or the `.MC` changed, so the version
  stays 0.1.
