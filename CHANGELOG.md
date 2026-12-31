# Changelog

ooap's releases, newest first. Each release's full notes (its contracts' versions and how a consumer takes it) are
on its tag's Gitea release.

## Unreleased

- `contracts/host.md`, the direct mode (ooap issue 71): the questions the emulator's model of the 0.7 card met,
  settled in place (host 0.4, no version change): DSEEK, VLD's, VST's, VGATHER's and VSHUF's edges, refused issues
  and steps, DPSTEP, the pointers' bytes, the read-only registers, DONE at STOP and the resets, and CONTROL's RUN.
- `vectors/job/` (ooap issue 69, item 1): VSCATTER and VHIST over each index format A takes, not INT8's alone: FIXED,
  MBF40 and IEEE32 indices with fractions either side of 0, NaN, the infinities and huge values, through a D that
  steps forward, back and not at all; INT16 and INT32 indices signed and unsigned; and VHIST on FIXED with SAT and
  UNSIGNED over bins at and either side of 0 and at the range's ends. New records in the existing files (vectors
  0.3, no version change); bank 0's microcode answers every one as `ref.jobs` does.
- `tools/uasm.py` (ooap issue 69, item 2): bank 0's job operations are held to the Am2910's 5-deep stack, counted
  from JMAP with a command served at `jnext` in it, and call `jnext` only at their top level; a bank 0 that breaks
  either is refused with the deepest path named (docs/microword.md, "The kernel and the primitives").

## 0.7 (2026-12-30, tag `ooap-0.7`)

0.6 with the array-processor design (ooap issue 46, decided by the owner 2026-12-30), steps 2 to 7: the 44-byte JOB,
typed integers, the lane unit's reference, the direct mode, PROG_DEF and PROG_FREE, PRECMD and 1 MB, and the float,
fixed-point and job operations in bank 0's microcode, **bank 0's revision 3**. Contracts: host 0.4, firmware 0.3,
vectors 0.3, gwbasic 0.1, each changed in place since 0.6 (no OO-AP has shipped).

**For a consumer:** host 0.4's JOB is 44 bytes (it was 24), the operations are renumbered (VFXMUL and VFXDIV are gone:
VMUL and VDIV on FIXED), and the job vectors carry the new record, so a consumer of host 0.3 or vectors 0.2 takes the
new headers and vectors together. The frozen call table, `contracts/calls.sym`, grows at its end from 13 entries to 21
(`fxmul` to `jargs2`); the first 13 are unchanged. No measured counts yet: the HLE keeps `docs/spec.md`'s estimates
until a release carries `counts.sym`. Not yet in microcode: VFIR, VBIQUAD and VSORT (the issue's step 16).

The array-processor design, step 7 (ooap issue 46): the job operations the lane unit doesn't take, in bank 0's
microcode, **bank 0's revision 3** (the owner: it moves once, when these land). Contracts unchanged; `calls.sym`'s
entries unchanged.

- `ucode/jobs.uc`: VSCATTER, VSCAN, VHIST, VCOMPRESS, VEXPAND, VCOUNT and VCROSS on every format, and VABS, VNEG,
  VMIN2, VMAX2, VAVG, VCMP, VSEL and VRAMP on the float formats, each an element at a time through ENDEL and `jnext`;
  the integer formats' adds on their bits at the mantissa's top, so the format's own carry and overflow decide.
- `ucode/sfloat.uc`: FADD, FMUL and FDIV each a scalar end around a core (`faddc`, `fmulc`, `fdivc`) that a job
  calls, the scalar commands keeping their depth of 2. `ucode/names.uc`: `FLAG_ACC`.
- `tools/test_usim.py`: bank 0 over these operations' job vectors (the element-wise ones' float records), the
  multi-row VCOMPRESS and VEXPAND records holding the own-rows units through the Card's ENDEL (ooap issue 66, item 1).

The array-processor design, the address units' three modes (ooap issue 46, before step 7). **Host 0.4, one rule
in place** (the owner, 2026-12-30): a circular operand that A's indices index (VGATHER's B, VSCATTER's and VHIST's
D) is `E_BADJOB`.

- `docs/microword.md`, VMEM: the front end sets each unit's mode from a built-in operation: a group width (pairs,
  MAT4's vectors) whose stride and pitch count groups, rows by a unit's own steps (VCOMPRESS's D, VEXPAND's A), and
  an indexed LDPTR at the row's start + Y × stride × width (VSCATTER's and VHIST's D, VGATHER's B); one multiplier.
- `tools/usim.py`: the units so, the group widths taken from `ref.jobs.units`; JOBEND's REPLY counts every row's
  elements, COUNT × ROWS, not COUNT. `tools/test_usim.py`: the units' addresses against `ref.jobs.units` in each mode.
- `ref/jobs.py` and `contracts/host.md`: the circular indexed operand's `E_BADJOB`; `tools/vecgen.py` and
  `vectors/job/refused-mbf.vec`: its three refusals. `docs/design.md`: 13 of the 45F's 72 multipliers.

The array-processor design, step 6 (ooap issue 46): the float arithmetic and the scalar fixed-point commands in
bank 0's microcode. Contracts unchanged.

- `ucode/sfloat.uc`: FADD, FSUB, FMUL, FDIV and FSQRT ($08-$0B, $0D, and with the register bit $48-$4B, $4D) on the
  one-cycle multiplier (FMUL's HI40), the barrel shifter (FADD's alignment by REXP) and DSTEP (FDIV's quotient and
  FSQRT's root, a bit a step), nearest-even mode rounding the true value once and MBF mode taking GW-BASIC's steps.
  `ucode/fixint.uc`: FXMUL, FXDIV and FXRECIP ($20-$22) on `fxmul`, `fxdiv` and `udiv32`.
- `tools/test_usim.py`: bank 0 over the basic and edge vectors of the five float operations and the three
  fixed-point ones; the no-routine example is FSIN now that FADD has one.
- Not yet: the job operations (step 7).

The array-processor design, step 5 (ooap issue 46): the reference and the vectors on host 0.4's JOB.
**Vectors contract 0.3, changed in place**; host 0.4 gains five rules, in place.

- `ref/jobs.py`: the 44-byte JOB (element widths, rows and pitches, circular and bit-reversed operands, SAT and
  UNSIGNED, the 16-bit PARAM) and the integer formats' exact arithmetic (wrap or saturate, the product's shift and
  rounding, the guarded multiply-accumulate, the divides); VMUL and VDIV on FIXED in place of VFXMUL and VFXDIV.
  `ref/exact.py`: FixedDiv's answers and flags where id's code has none (D1), so FXDIV sets flags.
- `tools/vecgen.py` and `vectors/`: the job records carry the 44-byte JOB (contract (c) 0.3), with integer, row,
  pitch and address-mode cases and host 0.4's refusals; FXDIV's records follow D1.
- `tools/usim.py`: the front end reads the 44-byte JOB; the 24-byte bridge is gone.
- `contracts/host.md`: DWPTR at byte 63, a program step refused at its run, an overlay's step after another
  overlay is loaded, AUTO on an APPEND record, and UNSIGNED with FIXED in a DOP.
- `docs/ref.md`: the jobs' rules on the 44-byte JOB, the integer rules, and FixedDiv's D1.
- `ref/lanes.py`: the lane unit, a slot at a time (part 2). `ref/jobs.py`: host 0.4's new job operations, VABS to
  VRAND, and their vectors.
- Not yet: the microcode (steps 6 and 7); VSORT (the issue's last step).

The OO-AP as an array processor, step 2 (ooap issue 46, decided by the owner 2026-12-30): **host contract 0.4 and
firmware contract 0.3, changed in place** (no OO-AP has shipped). Vectors 0.2 and gwbasic 0.1 unchanged.

- `contracts/host.md` and `host.toml`: JOB's 44-byte record (element widths, 24-bit offsets, 16-bit strides, rows
  and pitches, circular and bit-reversed modes, a 16-bit PARAM, SAT and UNSIGNED); the format decides the
  arithmetic, exact on the integer formats and FIXED; FixedDiv's answers where id's code has none (OPERR, DZ); the
  operations renumbered, VFXMUL and VFXDIV gone and the new ones added; PRECMD; the direct mode's registers, errors
  and resets, its accesses after DSEEK bounded, and AP_CLOSE's reset by PROG_FREE with CLEAR; PROG_DEF and
  PROG_FREE; DP_MEMSIZE 16 (1 MB). The headers gain the new names.
- `contracts/firmware.md`: the microword's new codes (U1-U6), with no `needs` bit for them, and the call table's
  entries 13-20.
- `docs/spec.md` and `docs/design.md`: the lane unit, the direct mode, the one-cycle multiplier, the barrel shifter
  and DSTEP, the address units, the memory controller, the counts reported and not bounded, and the decisions.
- `contracts/host.md` and `docs/spec.md`, still host 0.4 (ooap issue 49): the rules pull request 48's review left
  unclear: AUTO, bit-reversed addressing, VFIR's PARAM, DOP's constant, DSEEK's life, DERR's first error, the
  pointers out of range, an overlay's step in a program and PROG_DEF's waits, and `E_RANGE`.
- `ucode/fixint.uc` and `ucode/kernel.uc` (step 4): the call table's entries 13-20 are in the microcode (`fxmul`,
  `fxdiv`, `imul`, `idiv`, `ildv`, `istv`, `icmp`, `jargs2`), and `tools/test_usim.py` checks the integer entries'
  answers against a model written from the contracts (ooap issue 55).
- Not yet: the rest of the microcode, the tools, the reference and the vectors still implement host 0.3's JOB and
  codes; they follow in the issue's later steps.

usim follows the pages, and the pages are put right where usim was (ooap issue 37, decided by the owner
2026-12-29). Contracts unchanged: host 0.3, firmware 0.2, vectors 0.2, gwbasic 0.1.

- `tools/usim.py`: a VMEM write changes only the format's bytes (from the slot's start, or the half's); REGSEL's
  nibbles are 3 bits; a command's RSEL and argument selection, its format latch and its text pointer take effect
  when CJV serves it (from its CJV to its DONE), with BUSY still set at CMD's write, and HOST ERR goes to the
  command only while it is served.
- `docs/microword.md`: the same, and the job's format latch loaded at its JMAP; what an outside unit's index holds
  and that a dropped BYTE write doesn't step the text pointer. `contracts/host.md`'s CMD row says a running job's
  element isn't disturbed by a CMD write.
- The REPLY's elements done stays COUNT; the oocs wiki's overlay design page, which said "ENDEL's count", is
  corrected.
- Pull request 38's follow-ups (ooap issue 39): **host contract 0.3 gains a rule, before its publication**: from
  CMD's write until BUSY clears, a host leaves OPBUF, REGSEL, FMT and TEXT alone. host.md's CMD row says FMT and the
  mode are taken at the write and REGSEL and TEXT read when the command is served. `tools/usim.py`: a VMEM write in
  format 8 (INT32HI) changes bytes 4-7 alone (a packed half's 4), and formats 9 and 11-15 write nothing; the page
  says each format's bytes. `docs/microword.md`: JMAP loads JOB's FMT for every operation, VCONV's routine its
  formats from PARAM by LDFMT.
- A packed element reads back as written (ooap issue 40): `tools/usim.py`'s VMEM read under PACKED with the format
  latch at 8 (INT32HI) takes the half's 4 bytes into the latch's bytes 4-7, the rest 0, and `docs/microword.md` says
  so.
- Pull request 41's follow-ups (ooap issue 42): host.md's rule says a host "doesn't write" the four registers, from
  CMD's write until BUSY clears or a reset, with FMT's own reason, and the CMD row names the same registers and
  when each is read; `docs/microword.md`'s VCONV loads its formats before every element's read, as `jrest` restores
  JOB's FMT. `tools/usim.py`: the trace's cycle starts at 0 at power-on and FWRESTART, as `docs/trace.md` says, and
  a scalar command's HOST ERR sets STATUS's IRQ, as host.md's STATUS says; microword.md's HOST ERR row says so.
- Pull request 43's follow-ups (ooap issue 44), wording: host.md's rule ends at any reset, power-on and FWRESTART
  among them, and its STATUS says an IRQ with BUSY set is a command's ERR, so a host reads ERRCODE and writes IACK
  once BUSY clears; `docs/microword.md`'s HOST ERR row sets ERR and IRQ only when the byte isn't 0, and the format
  latch in a read's own word decides where a packed half lands.

## 0.6 (2026-12-29, tag `ooap-0.6`)

0.5 with AP8's first group of bank 0's microcode and the overlays' first step, the vendorable firmware among it.
Contracts: host 0.3, firmware 0.2, vectors 0.2, gwbasic 0.1.

Overlays (ooap issue 29, decided by the owner 2026-12-29): ooap's part, with the review follow-ups of ooap issues
31 and 33. Contracts: host 0.3, firmware 0.2; vectors 0.2 and gwbasic 0.1 unchanged.

**For a consumer:** from 0.6, `make_vendor.py`'s default parts include `firmware` (`ap.mc`, `calls.sym`,
`crom.bin`), so vendoring the default set gets the firmware files and needs mpmath (`tools/requirements.txt`), as
`crom.py` does. A consumer that wants less names its parts, `--parts headers,vectors` and so on.

- **The `.MC` file at format version 2** for both banks, version 1 retired (contract (b) 0.2): a header length, a
  name, the call-table count *k*, the `needs` word, reserved room, 8-byte mapping entries; an entry before the last
  word. `mcfile.py` writes and loads it.
- **The call table,** `$0080-$00FF` (`ucode/calls.uc`): 13 entries from group 1, each one's stack depth and what it
  changes worked out by `uasm.py` and written to `calls.sym` (`make_fw.py --calls`). FLD and FST share their format
  code with their new job-safe entries, `fldv` and `fstv`. The kernel's names moved to `ucode/names.uc`. Bank 0's
  revision is 2.
- **UCLOAD** (contract (a) 0.3): its reserved bits checked, EMPTY, the length 69-38,400; bank 1 emptied when the
  transfer opens and the entries written only after every check; the reason at XFERDONE's +4; `E_UCNEED` (`$46`);
  OVINFO at `$20-$2F`; a JOB waiting while a class transfer is open; an overlay operation's JOB fields and checks.
- **LDPTR** (VMEM code 15, a microword addition, design.md's change log): the unit NEXT names set to its job start +
  Y, checked at full width against its handle; every unit bounded, a read outside giving 0 and a write dropped, each
  with OPERR. `needs` bit 0 marks a file that uses it.
- **`uasm.py`:** v2 output; `.name` and `.call`; *k*; `--calls`, `--header` and `--inc`; refuses an overlay's call
  or branch into bank 0 outside the table, JMAP and CJV in bank 1, an operation whose call path is deeper than the
  stack's 5, a scalar routine deeper than 2, a call-table entry that ends a scalar command, an entry at or past the
  last word; sets `needs` bit 0 for LDPTR.
- **`usim.py`:** a small model of the front end (handles, the ring, UCLOAD's transfer and checks, an overlay
  operation's checks), the bounded units and LDPTR, and `--overlay`.
- **The review's follow-ups** (ooap issue 31): `make_vendor.py`'s `firmware` part, `ap.mc`, `calls.sym` and
  `crom.bin`, by the release's own tools; OVINFO read only with `OOAP_F_OVERLAYS`; `uasm.py` refuses an overlay
  op that can't reply (a top-level CRTN, JZ, or an empty word), counts the Am2910's counter (`ct`) among an entry's
  changes, refuses a scalar routine that changes more than `jnext` lists, and makes the header's names C and ca65
  identifiers; `make_fw.py` holds the call table to the frozen `contracts/calls.sym`; `usim.py` checks and
  addresses a built-in job from the ring as the front end does; `jend`'s row and LDPTR's cost (19-bit sums) put
  right.
- **Pull request 32's follow-ups** (ooap issue 33): `make_fw.py --release` refuses a tree whose
  `contracts/calls.sym` isn't the table it builds, and any build a tree with a call table and no frozen one; the
  release's steps in AGENTS.md; `uasm.py` refuses an op with no way to end and a call to a routine that neither
  returns nor ends; a label's leading `.` dropped from the header's names; `make_vendor.py` checks `crom.bin`
  against `ap.mc`'s parsed ROM; a built-in job's order of refusals in host.md; LDPTR's sum is 19 bits.
- **`ucode/examples/example.uc`:** a small general overlay, EXAMPLE.MC, for the tests: a binary search (LDPTR, a
  loop, `jnext` at each step) and an exact integer add through the call table.

AP8 group 1 (ooap issue 16): bank 0's kernel and primitives, the first microcode past the skeleton. Contracts
unchanged: host 0.2, firmware 0.1, vectors 0.2, gwbasic 0.1.

- `ucode/kernel.uc`: a command's and a job's arguments (`args`, `jargs`), the scalar command served between a
  job's elements with the job's state put back (`jnext`, `jrest`), and the REPLY (`jend`).
- `ucode/prim.uc` (`$0100`): normalize, round in both modes at 24 or 32 bits, the range's saturation (OVF) and
  flush (UNF), the shift to an exponent, and the integer store (truncated, saturated with OPERR). Written once and
  shared by scalar routines and jobs.
- `ucode/sfloat.uc` (`$0300`): FLD and FST, every format, by the mode. The image's microcode revision is 1.
- Decided by the owner (2026-12-19): format 9, the argument latch, carries FMT and the mode (ROUND, SINGLE) in its
  exponent, and while a scalar command runs its REGSEL and CMD; a job's routine keeps nothing in R8-R11 across an
  element's end, and may use them within one (spec section 8, docs/microword.md). The microword freezes with this
  kernel.
- `tools/usim.py`: formats 9 (the argument latch) and 10 (a byte at the text pointer); CONTROL's mode taken at CMD's
  write and a job's start; `--vectors`, which runs contract (c)'s scalar and job records as a host would and
  reports any that differ. Every `fld-*` file in `edge` and `basic` and `job/sync-mbf.vec` pass bit for bit.
- `tools/uasm.py`: `.context job` no longer refuses writes to R8-R11.
- `tools/make_vendor.py` (ooap issue 11): in a vendored folder's Markdown, a relative link to something the copy
  doesn't hold, such as a README's `../contracts/` link, now points at the file in the public repository at the
  release's commit, or becomes plain text if there is no such file. Consumers take it at their next vendored
  release.
- `ref/LICENSE-GW-BASIC` (ooap issue 2): Microsoft's MIT licence for GW-BASIC, beside the code derived from it;
  `THIRD-PARTY.md` links it.

## 0.5 (2026-12-18, tag `ooap-0.5`)

0.4 with AP7: the job operations' reference and their vectors. Contracts: host 0.2 (JOB's FMT), firmware 0.1,
vectors 0.2 (the job records), gwbasic 0.1.

- `ref/jobs.py`: every job operation, `$01-$7F`, in element order on the scalar reference: the checks first
  (`E_BADJOB`, `E_NOUCODE`, `E_HANDLE`, `E_RANGE`; a refused job writes nothing), then each element read, worked
  and written before the next; strides, PACKED's halves, ACC, COMPLEX and the REPLY. The rules are docs/ref.md's
  "Jobs".
- Host contract (a) 0.2: JOB's byte +21, reserved in 0.1, is FMT, the elements' format; a 0.1 host's 0 is MBF40.
- Vectors contract (c) 0.2: job files in `vectors/job/` (121 files), a record holding the JOB, R0-R7 before and
  after, the REPLY and each handle's bytes before and after. The 0.1 scalar files are unchanged.
- docs/microword.md answers AP6's three questions: a job-argument latch read through format code 9, the format
  latch restored by the job's loop after a served command, and a byte path (format code 10) for text; open to
  revision before AP8 freezes the microword.
- spec.md says `E_BADJOB`, as host.md does, for a half offset without PACKED.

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
