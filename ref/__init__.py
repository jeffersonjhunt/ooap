"""The OO-AP's reference model (docs/plan.md, section 5).

- ref.exact: each operation's true value, rounded once by the card's rules (AP3: the basic operations).
- ref.gw: MBF mode's FADD, FSUB, FMUL and FDIV, GW-BASIC's own steps (the owner, 2026-12-06).
- ref.card: the card's own algorithms in integers (AP5).
- ref.jobs: the job operations, element by element in the card's order, on the others' steps (AP7).

Independent of every C++ model: ooe-6502's HLE is written from docs/spec.md, never from this code.
"""
