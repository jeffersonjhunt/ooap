# Working here

The owner's rules for every One Off repository are in oo-2's AGENTS.md. This is how testing goes here.

## Where work is tracked

- **Plans, designs, decisions and the backlog live in Gitea, not in this repository.** Each piece of work is an
  issue in the repository whose code it changes, on the OOCS project board, with its scope, who it's assigned to,
  what it waits on (its dependencies) and its milestone. A long design is a page in the oocs wiki, linked from its
  issue. The owner's decisions are recorded in the issue, quoted, with the date. Finished plans are listed in the
  wiki's archive index; git history keeps them.
- **This repository keeps what belongs with the code:** the code and its tests, the README and CHANGELOG, the
  guides and references, the specs and frozen interfaces, and this file.
- **A branch names its issue** (`feat/123-short-name`), and its pull request says `Closes #123`. `main` is
  protected: the owner merges pull requests, as merge commits, and is the only one who pushes to it.
- New issues use the templates in `.gitea/ISSUE_TEMPLATE/`.
- **The plan that left the tree** (2026-12-13): a few comments in `ref/`, `tools/` and `contracts/VERSIONS` still
  cite `docs/plan.md` by section; it is on the GitHub mirror at [the last commit that had it](https://github.com/jeffersonjhunt/ooap/blob/9e98cfd72bc5147086273e5a346ba3d87c4e021b/docs/plan.md).

## Testing: in proportion to the change

The owner's rule: the testing effort is what limits how fast work moves, so size it to what the change can break.

- **While building:** the unit tests of the tool or the part of the model that changed (`python3 -m unittest` on that
  module).
- **A branch, once, at its end:** `tools/check.sh`, if tools, `ref/`, the vectors or the microcode changed.
- **A release or a change to a contract:** `tools/check.sh`, and each consumer of the contract.
- **Content** (a doc line, a page's text, a plan): read your own diff, run the one check that reads it or none, push.
- **New tests** guard behaviour someone could plausibly break in real use. Nothing pins incidental figures (sizes,
  counts, timings).
- **No mutants, and no breaking the code on purpose to watch a test fail,** but where a test guards something that
  matters and it isn't plain from reading it that it can fail.
- **One heavy check on the host at a time.** No check on main after a merge, if the branch's ran on that main.
