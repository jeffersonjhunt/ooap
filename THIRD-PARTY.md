# Third-party material

Everything not listed here is the project's own, under [LICENSE](LICENSE) (MIT). The OOE logo is not third party
but is all rights reserved ([TRADEMARKS.md](TRADEMARKS.md)).

| What | From | Licence | Folder |
|---|---|---|---|
| The reference model's MBF single-precision arithmetic, written from the meaning of GW-BASIC's MATH1.ASM and MATH2.ASM, by way of oodos's 6502 translation (`oodos/gwbasic/res/math1.s` and `math2.s`). It carries Microsoft's notice: "Derived from Microsoft GW-BASIC (1983). Copyright (c) Microsoft Corporation. MIT licence." | Microsoft GW-BASIC (1983), <https://github.com/microsoft/GW-BASIC> | MIT, Microsoft's: [`ref/LICENSE-GW-BASIC`](ref/LICENSE-GW-BASIC) | [`ref/gw.py`](ref/gw.py) |
| The reference model's STR$ and VAL for a single, and the double routines they use in `ref/gw.py`, written from the meaning of GW-BASIC's MATH1.ASM and MATH2.ASM (`$FOUT`, `$FINDB` and their neighbours); the constant ROM (`tools/crom.py`) carries its tables. It carries Microsoft's notice: "Derived from Microsoft GW-BASIC (1983). Copyright (c) Microsoft Corporation. MIT licence." | Microsoft GW-BASIC (1983), <https://github.com/microsoft/GW-BASIC> | MIT, Microsoft's: [`ref/LICENSE-GW-BASIC`](ref/LICENSE-GW-BASIC) | [`ref/gwtext.py`](ref/gwtext.py) |

mpmath (BSD) is a tools dependency only ([tools/requirements.txt](tools/requirements.txt)), installed in an
uncommitted virtualenv and never vendored.
