# Third-party material

Everything not listed here is the project's own, under [LICENSE](LICENSE) (MIT). The OOE logo is not third party
but is all rights reserved ([LOGO-NOTICE.md](LOGO-NOTICE.md)).

| What | From | Licence | Folder |
|---|---|---|---|
| The reference model's MBF single-precision arithmetic, written from the meaning of GW-BASIC's MATH1.ASM and MATH2.ASM, by way of oodos's 6502 translation (`oodos/gwbasic/res/math1.s` and `math2.s`). It carries Microsoft's notice: "Derived from Microsoft GW-BASIC (1983). Copyright (c) Microsoft Corporation. MIT licence." | Microsoft GW-BASIC (1983), <https://github.com/microsoft/GW-BASIC> | MIT, Microsoft's | [`ref/gw.py`](ref/gw.py) |

mpmath (BSD) is a tools dependency only ([tools/requirements.txt](tools/requirements.txt)), installed in an
uncommitted virtualenv and never vendored.
