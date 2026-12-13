# Changelog

ooap's releases, newest first. Each release's full notes (its contracts' versions and how a consumer takes it) are
on its tag's Gitea release.

## 0.2 (2026-12-08, tag `ooap-0.2`)

0.1 with contract (d)'s first data, GW-BASIC's own answers (`gwbasic/`, 16 files and 843 records, with the rulings
made at AP4), so a consumer can vendor them. Contracts: host 0.1, vectors 0.1, gwbasic 0.1.

## 0.1 (2026-12-06, tag `ooap-0.1`)

The first release, at AP3: contracts host (a) 0.1, with `ooap.inc` and `ooap.h` made at vendoring, and vectors (c)
0.1; the reference model's `ref.exact` and `ref.gw`; the small vector set (262 files, every record exact); and the
tools a consumer pins and vendors by (`check_pin.py`, `make_vendor.py`, with `vecgen.py`, `gen_host.py` and
`check.sh`). No firmware image yet.
