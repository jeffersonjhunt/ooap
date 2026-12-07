"""ref.exact against GW-BASIC's own answers: contract (d)'s data in gwbasic/, bit for bit (AP4).

    python3 -m unittest discover -s ref -t .

Each record is run through ref.exact.execute as contract (c) says a build runs it, and its result's eight bytes and
its ERRCODE are compared with GW-BASIC's. A difference is a finding in ref's MBF rule, never a change to the data
(contracts/gwbasic.md, "How they are used"). The allowances are the contract's, and only those:

- a flag-only difference: ref may set UNF (the owner, 2026-12-06) or INEXACT (proposed, AP4) where GW-BASIC has
  none, the value matching; every other bit of ERRCODE must match;
- CSNG of the double -max (edge/fld-mbf64.gwb #14): its sign is GW-BASIC's stale BH, so the sign isn't compared
  (proposed, AP4);
- CSNG of an exponent of 0 with mantissa bits (edge/fld-mbf64.gwb #17): ref keeps "exponent 0 is 0", and GW-BASIC's
  answer is a known difference (proposed, AP4).

The standard library only.
"""

import hashlib
import pathlib
import struct
import unittest
import zlib

from ref import exact as x

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "gwbasic"
VECTORS = ROOT / "vectors"

MAGIC = b"OOAPGWB\0"
HEADER_LEN, RECORD_LEN = 128, 96
SOURCE_GWBASIC, RUNNER_MODE = 2, 1
MODE = x.SINGLE                                   # MBF mode with SINGLE: CONTROL $80

# Contract (d)'s table as the data name it: gwbasic/<set>/<operation>-<format>.gwb, each answering
# vectors/<set>/<operation>-mbf-single-<format>.vec.
SETS = ("edge", "basic")
FILES = [(op, x.MBF32) for op in (x.FADD, x.FSUB, x.FMUL, x.FDIV, x.FINT, x.FTRUNC)] + [(x.FLD, x.MBF32),
                                                                                         (x.FLD, x.MBF64)]

FLAG_ONLY = x.UNF | x.INEXACT                     # ref may set these where GW-BASIC has none
MBF32_SIGN = (2, 0x80)                            # MBF32's sign: byte 2's top bit


def name(op, fmt):
    return f"{x.OP_NAMES[op]}-{x.FORMAT_NAMES[fmt]}.gwb"


# The records ref and GW-BASIC are allowed to differ on, each by its file, its index (from 0) and its operand A, so
# a moved record isn't silently excused.
SIGN_UNDEFINED = {("edge/fld-mbf64.gwb", 14): "ffffffffffffffff"}
KNOWN_DIFFERENCES = {
    # A, GW-BASIC's result, ref's result (MBF32), the flags the same
    ("edge/fld-mbf64.gwb", 17): ("ffffffffffffff00", "00008001", "00000000"),
}


def read_gwb(path):
    """A contract (d) file: its header as a dict, its records as dicts. Raises ValueError if it isn't one."""
    data = path.read_bytes()
    if data[0:8] != MAGIC:
        raise ValueError(f"{path}: not a GW-BASIC data file")
    major, minor, hlen, rlen, flags, op, mode, fmt, count = struct.unpack_from("<BBHHHHBBI", data, 8)
    if (hlen, rlen) != (HEADER_LEN, RECORD_LEN) or len(data) != hlen + count * rlen:
        raise ValueError(f"{path}: lengths don't agree")
    head = {"version": (major, minor), "flags": flags, "op": op, "mode": mode, "fmt": fmt, "count": count,
            "oodos": data[32:72], "build": data[72:104], "source": data[104], "runner": data[105],
            "crc": struct.unpack_from("<I", data, 106)[0], "reserved": data[110:128]}
    recs = []
    for i in range(count):
        r = data[hlen + i * rlen: hlen + (i + 1) * rlen]
        op_, mode_, fmt_ = struct.unpack_from("<HBB", r, 0)
        recs.append({"op": op_, "mode": mode_, "fmt": fmt_, "a": r[4:12], "b": r[12:20], "result": r[20:28],
                     "result2": r[28:36], "errcode": r[36], "exact": r[37], "result_fmt": r[38]})
    return head, recs


def compare(rel, i, rec):
    """'' if ref.exact gives GW-BASIC's answer to the record under the contract's allowances, else the finding."""
    out, err = x.execute(rec["op"], rec["mode"], rec["fmt"], rec["a"], rec["b"], rec["result_fmt"])
    gw, gw_err = bytearray(rec["result"]), rec["errcode"]
    ref = bytearray(out)
    key = (rel, i)
    if key in KNOWN_DIFFERENCES:
        a, gw_want, ref_want = KNOWN_DIFFERENCES[key]
        n = x.FORMAT_BYTES[rec["result_fmt"]]
        if (rec["a"].hex(), gw[:n].hex(), ref[:n].hex(), err) != (a, gw_want, ref_want, gw_err):
            return (f"the known difference {rel} #{i} isn't as listed: A {rec['a'].hex()}, GW-BASIC {gw[:n].hex()} "
                    f"err {gw_err:02x}, ref {ref[:n].hex()} err {err:02x}")
        return ""
    if key in SIGN_UNDEFINED:
        if rec["a"].hex() != SIGN_UNDEFINED[key]:
            return f"{rel} #{i}: A is {rec['a'].hex()}, not the record whose sign is undefined"
        byte, bit = MBF32_SIGN
        gw[byte] &= ~bit
        ref[byte] &= ~bit
    extra, missing = err & ~gw_err, gw_err & ~err
    if ref != gw or rec["result2"] != bytes(8) or missing or extra & ~FLAG_ONLY:
        return (f"{rel} #{i}: op {rec['op']:#04x} A {rec['a'].hex()} B {rec['b'].hex()}: "
                f"GW-BASIC {rec['result'].hex()} err {gw_err:02x}, ref {out.hex()} err {err:02x}")
    return ""


class TheData(unittest.TestCase):
    """The files are contract (d)'s: the names, the sums, the headers."""

    def test_the_files_and_their_sums(self):
        want = sorted(f"{s}/{name(op, fmt)}" for s in SETS for op, fmt in FILES)
        have = sorted(p.relative_to(DATA).as_posix() for p in DATA.rglob("*.gwb"))
        self.assertEqual(have, want)
        sums = {}
        for line in (DATA / "SHA256SUMS").read_text().splitlines():
            digest, rel = line.split()
            sums[rel] = digest
        self.assertEqual(sorted(sums), want)
        for rel, digest in sums.items():
            self.assertEqual(hashlib.sha256((DATA / rel).read_bytes()).hexdigest(), digest, rel)

    def test_the_headers(self):
        for s in SETS:
            for op, fmt in FILES:
                rel = f"{s}/{name(op, fmt)}"
                with self.subTest(rel):
                    head, recs = read_gwb(DATA / rel)
                    self.assertEqual((head["version"], head["op"], head["mode"], head["fmt"]),
                                     ((0, 1), op, MODE, fmt))
                    self.assertEqual((head["source"], head["runner"], head["reserved"]),
                                     (SOURCE_GWBASIC, RUNNER_MODE, bytes(18)))
                    self.assertRegex(head["oodos"].decode("ascii"), "^[0-9a-f]{40}$")
                    self.assertEqual(head["build"].rstrip(b"\0"), b"GW-BASIC for the OO-1")
                    vec = VECTORS / s / f"{x.OP_NAMES[op]}-mbf-single-{x.FORMAT_NAMES[fmt]}.vec"
                    self.assertEqual(head["crc"], zlib.crc32(vec.read_bytes()), f"{rel} answers another {vec.name}")
                    for i, r in enumerate(recs):
                        self.assertEqual((r["op"], r["mode"], r["fmt"], r["exact"]), (op, MODE, fmt, 0), f"#{i}")

    def test_fld_keeps_cdbl_and_csng_alone(self):
        for s in SETS:
            for fmt, to in ((x.MBF32, x.MBF64), (x.MBF64, x.MBF32)):
                _, recs = read_gwb(DATA / s / name(x.FLD, fmt))
                self.assertTrue(recs)
                self.assertEqual({r["result_fmt"] for r in recs}, {to}, f"{s} {x.FORMAT_NAMES[fmt]}")


class RefAgainstGwBasic(unittest.TestCase):
    """ref.exact gives GW-BASIC's answers bit for bit, but for the contract's allowances."""

    def test_every_record(self):
        findings = []
        for s in SETS:
            for op, fmt in FILES:
                rel = f"{s}/{name(op, fmt)}"
                _, recs = read_gwb(DATA / rel)
                findings += [f for i, r in enumerate(recs) if (f := compare(rel, i, r))]
        self.assertEqual(findings, [], f"{len(findings)} findings in ref's MBF rule:\n" + "\n".join(findings[:40]))

    def test_the_allowances_are_for_records_that_exist(self):
        for rel, i in list(SIGN_UNDEFINED) + list(KNOWN_DIFFERENCES):
            _, recs = read_gwb(DATA / rel)
            self.assertLess(i, len(recs), f"{rel} #{i}")

    def test_the_comparison_catches_a_value_and_a_flag(self):
        # The comparison itself: a record with one bit of the result changed, or OVF dropped, is a finding.
        _, recs = read_gwb(DATA / "edge" / name(x.FMUL, x.MBF32))
        rec = next(r for r in recs if r["errcode"] & x.OVF)
        self.assertEqual(compare("edge/fmul-mbf32.gwb", -1, rec), "")
        flipped = dict(rec, result=bytes([rec["result"][0] ^ 1]) + rec["result"][1:])
        self.assertNotEqual(compare("edge/fmul-mbf32.gwb", -1, flipped), "")
        self.assertNotEqual(compare("edge/fmul-mbf32.gwb", -1, dict(rec, errcode=0)), "")


if __name__ == "__main__":
    unittest.main()
