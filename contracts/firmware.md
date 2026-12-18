# Contract (b): the firmware image

**Version 0.1 (AP6, 2026-12-18; drafted at AP2).** Before 1.0 this contract changes freely, each change in the change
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
both CRCs (the protocol's), and then the body's: the `.MC` magic, its format version, bank 0, the lengths and its
CRC. Any failure is the protocol's `E_FIRMWARE`, and nothing is written.

**PROPOSED: the image is the microcode only.** A build's own front end (the FPGA's bitstream, a soft core's program,
the discrete control board's microcontroller's program) is that build's, loaded by its own path, and isn't in the
`OOFW` image at 0.1. If a later build wants its front end updated by FW_BEGIN too, the body gains a section after
the `.MC`, as an addition.

## The `.MC` file

One file for the resident bank and for an overlay. Little-endian, except the words.

| Offset | Size | What |
| --- | --- | --- |
| 0 | 6 | `OOAPMC` in ASCII |
| 6 | 1 | the format's version: 1 |
| 7 | 1 | the bank: 0 resident, 1 overlay |
| 8 | 1 | the microcode's revision; VER's low nibble reads its low nibble |
| 9 | 1 | reserved, 0 |
| 10 | 2 | *n*, the words: 1-4,096 |
| 12 | 2 | *m*, the mapping entries |
| 14 | 2 | *c*, the constant ROM's bytes: bank 0 only, 0-40,960, a multiple of 5; 0 in an overlay |
| 16 | 9*n* | the words, 9 bytes each, most significant byte first (bit 71 is the first byte's bit 7) |
| … | 4*m* | the mapping entries: an index (2 bytes, 0-511), then a microaddress (2 bytes, 13 bits) |
| … | *c* | the constant ROM |
| … | 4 | the CRC-32 of everything before it |

The file is exactly that long: nothing follows the CRC.

- **The words** go to the bank's own addresses from its start: bank 0's to `$0000-$0FFF`, bank 1's to
  `$1000-$1FFF`. A word's fields are [docs/microword.md](../docs/microword.md)'s. The words past *n* are left as they
  are (bank 1's are left empty, all 0). A word of all 0 is JZ: a jump to `$0000`, the reset.
- **The mapping entries:** index *n* is scalar command *n*'s routine (CMD's whole byte, so CMD `$43`, FMOV with the
  register bit, has an entry of its own), `$100` + *n* job operation *n*'s (the spec, section 8). The entries are in
  ascending order of index, each index once. An entry's microaddress is in the file's own bank. **PROPOSED:** bank
  0's file may name any index but `$180-$1BF`; an overlay's names only `$180-$1BF` (job operations `$80-$BF`), and
  anything else makes it refused.
- **An entry not named** holds `$0001`, the kernel's no-routine trap (decided, 2026-12-18): a scalar command that reaches
  it ends with NOUCODE. The front end refuses a job whose entry wasn't named with `E_NOUCODE`, before it runs, so a
  job never reaches the trap. The resident microcode keeps `$0000` for its reset and `$0001` for the trap.
- **The constant ROM** is 40,960 bytes at most, the discrete build's five 8K×8 parts: words of 40 bits, five bytes
  each, least significant byte first, word 0 first. The FPGA build holds what the file gives; a word past it reads
  0. Its layout is below.
- **An overlay for UCLOAD** is a bare `.MC` with bank 1: no `OOFW` header. The card checks its magic, version, bank,
  lengths, entries and CRC, and refuses a bad one whole (`E_DATA` in its XFERDONE).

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
2. **A `.MC`:** the magic; the format's version; the bank (0 in an image, 1 by UCLOAD); byte 9 0; the length, which
   must be exactly what *n*, *m* and *c* give; the CRC; *n* 1-4,096; the mapping entries in order, each index once,
   each the bank's to name, each microaddress in the bank; *c* a multiple of 5, at most 40,960, and 0 in an overlay.
3. **Booting** (power-on and FWRESTART), from the image marked to boot: the control store's bank 0 from the words,
   bank 1 emptied, every mapping entry set to `$0001` and then the file's entries written, the constant ROM from its
   bytes, VER's low nibble from the revision; STATUS's UCODE set; the sequencer starts at `$0000`.
4. **An overlay** (UCLOAD), checked whole before anything is written: bank 1 emptied and the entries `$180-$1BF` set
   to `$0001`, then the file's words and entries written. A refused file leaves bank 1 empty.

A model may take a file from disk too, but the state it gives must be what the same file gives through the protocol
(the spec, section 9).

## Versions

- **The `.MC` format's version** is +6: 1 at this contract's 0.1. A new version of the format is a new version of
  this contract.
- **An image's version** is the host contract's (+10-11) and a build (+12-13): `ap-0.1.7` implements host 0.1, build 7.
  Builds count up within a major.minor and never repeat.

## Release

- **`make_fw.py`** (AP6) builds `ap-<major>.<minor>.<build>.fw` from a tagged commit of this repository:
  `tools/make_fw.py --build N --release ooap-X.Y OUTDIR` assembles `ucode/bank0.uc`, adds the constant ROM, wraps it
  and loads it back before it writes it. The build number and the commit are in the release's notes. `--dev`
  builds from a tree as it is, for tests; such an image is never released.
- **Where it goes:** `s3://assets.oneoffendeavors.com/ooap/<major>.<minor>/`, with a `.sha256` beside it; never
  Gitea's release assets.
- **When:** only on the owner's word.

## How consumers take it

- **ooe-6502** vendors the image, as it vendors a kit's ROM, and builds it into the model as slot A's image (APE5).
- **A real card** takes it by FW_BEGIN and FW_COMMIT, from the ROM's monitor or OODOS's tool, and boots it on trial.
- **An overlay** (`WOLF.MC` and later) is a program's own file, sent by UCLOAD.

## Change log

- **0.1 (2026-12-06, AP2):** first draft: the protocol's `OOFW` header for the OO-AP, its version the host
  contract's, the `.MC` format from the OO-1's emulator spec (section 9) with bank 1 the only overlay bank. PROPOSED:
  the image the microcode only; the mapping entries each bank may name.
- **0.1, AP6 (2026-12-18):** made real by the first image (`make_fw.py`, `mcfile.py`, `uasm.py`): the constant ROM's
  bytes (5 a word, little-endian) and its tables' layout, `crom.py`'s, fixed; the mapping entries in order, each
  once, in the file's bank; the file exactly its length; the loading steps written down. Decided: an entry not
  named holds `$0001`, the kernel's no-routine trap. No field of the image or the `.MC` changed, so the version
  stays 0.1.
