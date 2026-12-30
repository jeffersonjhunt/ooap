OO-AP, the One Off Array Processor
==================================

The OO-AP is the OO-2's math card: a microcoded floating-point array processor in the style of a 1970s attached
processor. It has Am2901-style ALU slices, an Am2910-style sequencer and a 72-bit horizontal microword. Programs
use it two ways:

- **scalar commands,** like an FPU;
- **vector jobs,** for FFTs, matrices and loops over arrays.

It loads and stores GW-BASIC's MBF singles and doubles, MBF40 and IEEE binary32, and 16.16 fixed point for games. On
the OO-2's bus it is module 5, ID `$51`, and a device-protocol card of class 4.

The card is built twice, from one microcode source:

1. a model in the emulator (ooe-6502);
2. an FPGA card (Lattice ECP5, the LFE5U-45F).

This repository holds what the two builds share:

- the card's design and spec;
- the microcode (from AP6);
- the tools: the vendoring, pin and header tools, the vector generator, and from AP6 the microassembler;
- the reference model (Python, with mpmath);
- the test vectors;
- later, the RTL and the card's board.

The emulator's model, OODOS's device group and the C compiler's floating point are in their own repositories. Each
uses this one through versioned contracts, at a pinned release.

**Status:** founding. The plan and the owner's decisions are on the OOCS board on Gitea (the milestone "OO-AP to GW6")
and in the oocs wiki;
[docs/plan.md](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md) was
the plan until then. The card's design and spec are [docs/design.md](docs/design.md) and [docs/spec.md](docs/spec.md),
moved from oo-2 with their history; in `ooap-0.7` the four contracts in [contracts/](contracts/VERSIONS)
are host 0.4, firmware 0.3, vectors 0.3 and gwbasic 0.1. AP3 added the reference model's
basic operations (`ref/`, its rules in [docs/ref.md](docs/ref.md)), the first test vectors (`vectors/`), and the tools a
consumer pins and vendors by (`tools/check_pin.py`, `tools/make_vendor.py`); AP5 added the transcendentals' reference
and the constant ROM (`ref/card.py`, `tools/crom.py`); AP6 added the microword, the microassembler and simulator
(`tools/microword.py`, `tools/uasm.py`, `tools/usim.py`), the kernel's skeleton (`ucode/`) and the first firmware image
(`tools/make_fw.py`); AP7 adds the job operations' reference (`ref/jobs.py`) and the job vectors (`vectors/job/`),
with host and vectors 0.2. AP8 writes bank 0's microcode a group at a time: its first, the kernel and the primitives
with FLD and FST, runs under `usim.py --vectors` over the FLD vectors bit for bit; the overlays' first step (ooap
issue 29) adds the `.MC` file's version 2, the call table, UCLOAD's checks and LDPTR (host 0.3, firmware 0.2), and the
firmware a consumer vendors (`ap.mc`, `calls.sym`, `crom.bin`). The array-processor design (ooap issue 46) adds the
44-byte JOB with typed integers, element widths, rows and address modes, the direct mode, PROG_DEF and PROG_FREE,
PRECMD and 1 MB (host 0.4, firmware 0.3, vectors 0.3), with the float, fixed-point and job operations in bank 0's
microcode at its revision 3. The release is `ooap-0.7` ([CHANGELOG.md](CHANGELOG.md)).

**Setting up and checking** (mpmath, the tools' one dependency, goes in an uncommitted virtualenv):

    python3 -m venv .venv && .venv/bin/pip install --require-hashes -r tools/requirements.txt
    tools/check.sh

Licence and trademarks
----------------------

MIT ([LICENSE](LICENSE)); [THIRD-PARTY.md](THIRD-PARTY.md) lists what was taken from others. The One Off names and
logos (OO-AP and the rest) are trademarks of One Off Endeavors, LLC, not under the licence:
[TRADEMARKS.md](TRADEMARKS.md).
