# Working here

The owner's rules across the OOCS repositories are in the oocs repository's `AGENTS.md`. This is how testing goes here.

## How work is run

- This repository follows the rules across the OOCS repositories in the oocs repository's `AGENTS.md`, and the
  **sdlc skill** (code-monkeys, 1.6.0 or later) with these settings:

  <!-- sdlc:begin -->
  tracker: gitea
  release.model: train
  roles.coordinator: claude-coord
  roles.builder: claude-builder
  skill.min_version: 1.6.0
  setup.roles: coordinated
  setup.hub: oocs
  setup.model: none
  setup.accepted: 2026-12-25
  <!-- sdlc:end -->

  `setup.hub: oocs`: what OOCS is, how its work reaches the owner and what it uses of the machine are in the
  oocs repository's `AGENTS.md`, and are not repeated here.

- **Work is tracked on the OOCS project board in Gitea:** each piece of work is an issue in the repository whose
  code it changes, a long design is a page in the oocs wiki, and the owner's decisions are quoted on the issue.
  `main` is protected: the owner merges pull requests.
- **This repository keeps what belongs with the code:** the code and its tests, the README and CHANGELOG, the
  guides and references, the specs and frozen interfaces, and this file.
- New issues use the templates in `.gitea/ISSUE_TEMPLATE/`.
- **The plan that left the tree** (2026-12-13): a few comments in `ref/`, `tools/` and `contracts/VERSIONS` still
  cite `docs/plan.md` by section; it is on the GitHub mirror at [the last commit that had it](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md).

## Testing: in proportion to the change

The owner's rule: the testing effort is what limits how fast work moves, so size it to what the change can break.

- **While building:** the unit tests of the tool or the part of the model that changed (`python3 -m unittest` on that
  module).
- **A branch, once, at its end, the gate:** `tools/check.sh`, if tools, `ref/`, the vectors or the microcode changed.
  Its time has not been measured: write it here at the next run.
- **A release or a change to a contract:** `tools/check.sh`, and each consumer of the contract.
- **Content** (a doc line, a page's text, a plan): read your own diff, run the one check that reads it or none, push.
- **New tests** guard behaviour someone could plausibly break in real use. Nothing pins incidental figures (sizes,
  counts, timings).
- **No mutants, and no breaking the code on purpose to watch a test fail,** but where a test guards something that
  matters and it isn't plain from reading it that it can fail.
- **One heavy check on the host at a time.** No check on main after a merge, if the branch's ran on that main.

## A release

ooap's own steps, inside the OOCS release order (oocs's `docs/releases.md`), on the release branch before the tag:

1. **The versions:** `contracts/VERSIONS`, and the release's section in `CHANGELOG.md`.
2. **The frozen call table:** `tools/make_fw.py --build 0 --dev --calls contracts/calls.sym OUTDIR`, and commit it.
   The release carries its own table as the frozen one (contracts/firmware.md, "The call table"): the build checks
   that the table only shrinks or grows at its end against the last release's, and `make_fw.py --release` refuses a
   tree whose `contracts/calls.sym` isn't the table it builds.
3. **The gate:** `tools/check.sh`, and each consumer of a contract that changed.
4. **The tag,** then the firmware image, `tools/make_fw.py --build N --release ooap-X.Y OUTDIR`, and the vendored
   folder, `tools/make_vendor.py --release ooap-X.Y OUTDIR`.
