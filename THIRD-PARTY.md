# Third-party material

- **`ref/gw.py`** follows the single-precision arithmetic routines of Microsoft's GW-BASIC (1983): MATH1.ASM and
  MATH2.ASM, released by Microsoft under the MIT licence. It is written from their meaning, by way of oodos's 6502
  translation (`oodos/gwbasic/res/math1.s` and `math2.s`), and carries Microsoft's notice: "Derived from Microsoft
  GW-BASIC (1983). Copyright (c) Microsoft Corporation. MIT licence."
- **mpmath** (BSD) is a tools dependency only (`tools/requirements.txt`), installed in an uncommitted virtualenv and
  never vendored.

Everything else here is the project's own, under [LICENSE](LICENSE) (MIT); the OOE logo is all rights reserved
([LOGO-NOTICE.md](LOGO-NOTICE.md)).
