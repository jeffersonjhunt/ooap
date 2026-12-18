# Changelog

ooap's releases, newest first. Each release's full notes (its contracts' versions and how a consumer takes it) are
on its tag's Gitea release.

## 0.4 (2026-12-18, tag `ooap-0.4`)

0.3 with AP6: the microword, the microassembler, the simulator and the kernel's skeleton, and the first firmware
image. Contracts: host 0.1, firmware 0.1 (first in a release), vectors 0.1 (unchanged), gwbasic 0.1.

- Firmware contract (b) 0.1 made real: the first image, by `tools/make_fw.py` (`ap-<major>.<minor>.<build>.fw`), and
  `tools/mcfile.py`, which writes and loads the `.MC` file and the `OOFW` image as the contract says. The constant
  ROM's layout is fixed: `crom.py`'s tables, at their addresses, five bytes a word.
- The microword's codes (`tools/microword.py`, which writes `microword.h`; what they do is `docs/microword.md`),
  with the choices the spec left open, decided by the owner on 2026-12-18, among them bits 2-1 as RSEL, the register addresses from REGSEL.
- `tools/uasm.py`, the microassembler: labels, macros, includes, the mapping entries, banks, the pipeline's and the
  register split's checks, a listing, and errors with file and line.
- `tools/usim.py`, the microcode simulator, with the trace (`docs/trace.md`).
- The kernel's skeleton, `ucode/`: reset, the idle loop, the dispatch for scalar commands and jobs, the no-routine
  trap, BADOP, NOP and the job SYNC.
- `make_vendor.py`'s part `microword`: `microword.h`, for ooe-6502's microcode engine (APE4).

## 0.3 (2026-12-18, tag `ooap-0.3`)

0.2 with AP5: the transcendentals' reference, the constant ROM and number text in every mode. Contracts: host 0.1,
vectors 0.1 (the layout unchanged; new files under `bound/`, `card/` and FTOA/ATOF), gwbasic 0.1.


- The transcendentals' true values in `ref.exact` (mpmath), and their vectors with bounds (`vectors/bound/`).
- `ref.gwtext`: GW-BASIC's STR$ and VAL for a single, from Microsoft's source, and the vectors' FTOA and ATOF
  records in MBF mode with SINGLE.
- `ref.gw` gains GW-BASIC's double multiply, add and divide, and CSNG.
- `vecgen.py` keeps each file's commit while its records are unchanged.
- `tools/crom.py`, the constant ROM, and `ref.card`, the card's transcendentals on it (CORDIC, as the owner decided
  on 2026-12-18), with the vectors' `card/` set: within 1 ulp of the true value.
- FTOA and ATOF in the other modes: the fewest digits that read back (at most 10 at 24 bits, 11 at 32) and the
  correctly rounded read, by VAL's syntax.

## 0.2 (2026-12-08, tag `ooap-0.2`)

0.1 with contract (d)'s first data, GW-BASIC's own answers (`gwbasic/`, 16 files and 843 records, with the rulings
made at AP4), so a consumer can vendor them. Contracts: host 0.1, vectors 0.1, gwbasic 0.1.

## 0.1 (2026-12-06, tag `ooap-0.1`)

The first release, at AP3: contracts host (a) 0.1, with `ooap.inc` and `ooap.h` made at vendoring, and vectors (c)
0.1; the reference model's `ref.exact` and `ref.gw`; the small vector set (262 files, every record exact); and the
tools a consumer pins and vendors by (`check_pin.py`, `make_vendor.py`, with `vecgen.py`, `gen_host.py` and
`check.sh`). No firmware image yet.
