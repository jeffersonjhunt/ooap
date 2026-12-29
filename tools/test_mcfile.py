"""mcfile.py's and make_fw.py's tests: the image round-trips through the loader with its checksums right, a bad file
is refused whole, and the constant ROM's values land where contract (b) says.

    python3 -m unittest discover -s tools

make_fw's tests take mpmath (tools/requirements.txt), as crom.py does.
"""

import pathlib
import re
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import mcfile  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
try:
    import mpmath  # noqa: F401
    HAVE_MPMATH = True
except ImportError:
    HAVE_MPMATH = False


def sample(bank=0):
    base = bank * mcfile.BANK_WORDS
    mapping = [(0x00, base + 2), (0x43, base + 1)] if bank == 0 else [(0x180, base), (0x1BF, base + 1)]
    return mcfile.MC(bank, 0x23, [0x3000320100000000AB, (1 << 72) - 1, 0], mapping,
                     bytes(range(10)) if bank == 0 else b"")


class Files(unittest.TestCase):
    def test_the_crc_is_the_common_one(self):
        self.assertEqual(mcfile.crc32(b"123456789"), 0xCBF43926)

    def test_a_mc_round_trips(self):
        for bank in (0, 1):
            mc = sample(bank)
            data = mcfile.pack_mc(mc)
            self.assertEqual(data[:8], b"OOAPMC\x02" + bytes([bank]))
            self.assertEqual(struct.unpack_from("<I", data, len(data) - 4)[0], zlib.crc32(data[:-4]))
            self.assertEqual(data[48:57], (0x3000320100000000AB).to_bytes(9, "big"))
            got = mcfile.parse_mc(data)
            self.assertEqual((got.bank, got.revision, got.words, got.mapping, got.crom),
                             (mc.bank, mc.revision, mc.words, [tuple(e) for e in mc.mapping], mc.crom))

    def test_an_image_round_trips(self):
        data = mcfile.pack_fw(sample(), (0, 1), 7)
        self.assertEqual(data[:4], b"OOFW")
        self.assertEqual(struct.unpack_from("<HHBBBBH", data, 4), (0x4F4F, 0x0051, 1, 0, 0, 1, 7))
        self.assertEqual(struct.unpack_from("<I", data, 16)[0], len(data) - 32)
        self.assertEqual(struct.unpack_from("<I", data, 28)[0], zlib.crc32(data[:28]))
        fw = mcfile.parse_fw(data)
        self.assertEqual((fw.version, fw.build, fw.mc.words), ((0, 1), 7, sample().words))

    def test_any_changed_byte_is_refused(self):
        for data, parse in ((mcfile.pack_fw(sample(), (0, 1), 7), mcfile.parse_fw),
                            (mcfile.pack_mc(sample(1)), mcfile.parse_mc)):
            for i in range(len(data)):
                bad = bytearray(data)
                bad[i] ^= 0x01
                with self.assertRaises(mcfile.LoadError, msg=f"byte {i}"):
                    parse(bytes(bad))
            with self.assertRaises(mcfile.LoadError):
                parse(data + b"\0")
            with self.assertRaises(mcfile.LoadError):
                parse(data[:-1])

    def test_the_rules_beyond_the_bytes(self):
        def refused(mc, has):
            with self.assertRaisesRegex(mcfile.LoadError, has):
                mcfile.pack_mc(mc)
        mc = sample()
        refused(mcfile.MC(0, 0, [], [], b""), "words")
        refused(mcfile.MC(0, 0, [0] * 4097, [], b""), "words")
        refused(mcfile.MC(0, 0, [0], [(0x180, 0)], b""), "bank 0's to name")
        refused(mcfile.MC(1, 0, [0], [(0x00, 0x1000)], b""), "bank 1's to name")
        refused(mcfile.MC(0, 0, [0], [(0x10, 0), (0x10, 1)], b""), "out of order or named twice")
        refused(mcfile.MC(0, 0, [0], [(0x10, 0x1000)], b""), "outside bank 0")
        refused(mcfile.MC(1, 0, [0], [(0x180, 0x1000)], b"\0" * 5), "no constant ROM")
        refused(mcfile.MC(0, 0, [0], [], b"\0" * 6), "5-byte words")
        refused(mcfile.MC(2, 0, [0], [], b""), "bank 2")
        with self.assertRaisesRegex(mcfile.LoadError, "bank 0, not 1"):
            mcfile.parse_mc(mcfile.pack_mc(mc), bank=1)
        with self.assertRaisesRegex(mcfile.LoadError, "holds bank 0"):
            mcfile.pack_fw(sample(1), (0, 1), 1)


class Loading(unittest.TestCase):
    def test_boot_fills_the_stores(self):
        s = mcfile.Store()
        s.boot(mcfile.parse_fw(mcfile.pack_fw(sample(), (0, 1), 1)))
        self.assertEqual(s.cstore[:3], sample().words)
        self.assertEqual(s.mapping[0x43], 1)
        self.assertEqual(s.mapping[0x44], mcfile.NO_ROUTINE)
        self.assertEqual(s.crom, [0x0403020100, 0x0908070605])
        self.assertEqual((s.revision, s.ucode), (0x23, True))

    def test_an_overlay_replaces_the_last_and_a_bad_one_leaves_bank_1_empty(self):
        s = mcfile.Store()
        s.boot(sample())
        s.overlay(mcfile.pack_mc(sample(1)))
        self.assertEqual(s.cstore[0x1000:0x1003], sample(1).words)
        self.assertEqual((s.mapping[0x180], s.mapping[0x1BF]), (0x1000, 0x1001))
        good = mcfile.MC(1, 0, [5], [(0x181, 0x1000)])
        s.overlay(mcfile.pack_mc(good))
        self.assertEqual((s.mapping[0x180], s.mapping[0x181]), (mcfile.NO_ROUTINE, 0x1000))
        self.assertEqual(s.cstore[0x1001], 0)
        bad = bytearray(mcfile.pack_mc(sample(1)))
        bad[-1] ^= 0xFF
        with self.assertRaises(mcfile.LoadError):
            s.overlay(bytes(bad))
        self.assertEqual(s.cstore[0x1000:], [0] * 4096)
        self.assertTrue(all(s.mapping[i] == mcfile.NO_ROUTINE for i in mcfile.OVERLAY_MAP))
        self.assertEqual(s.cstore[:3], sample().words)


# -- UCLOAD's loader (ooap issue 29): a bare .MC with bank 1, checked whole, the entries written last ----------------

def raw_mc(words=(0x3000320100000000AB,), mapping=((0x180, 0x1000),), *, version=2, bank=1, h=12, name=b"TEST    ",
           calls=0, needs=0, reserved=b"", attrs=0, crc_fix=True):
    """A .MC file's bytes as given, unchecked: the files a card must refuse, and ones with the fields a later
    writer may set."""
    out = bytearray(b"OOAPMC")
    out += struct.pack("<BBBBHHH", version, bank, 3, h, len(words), len(mapping), 0)
    out += name + struct.pack("<HHI", calls, 0, needs)
    out += bytes(4 * h - len(out))
    out[32:32 + len(reserved)] = reserved
    for w in words:
        out += w.to_bytes(9, "big")
    for index, addr in mapping:
        out += struct.pack("<HHI", index, addr, attrs)
    out += struct.pack("<I", zlib.crc32(out) if crc_fix else 0)
    return bytes(out)


def booted(calls=13):
    s = mcfile.Store()
    s.boot(mcfile.MC(0, 1, [0, 0, 0], [(0x00, 2)], b"", calls=calls))
    return s


def bank_1_empty(t, s):
    t.assertEqual(s.cstore[0x1000:], [0] * 4096)
    t.assertTrue(all(s.mapping[i] == mcfile.NO_ROUTINE and i not in s.named for i in mcfile.OVERLAY_MAP))
    t.assertEqual(s.ovinfo, bytes(8) + b" " * 8)


class UCLoad(unittest.TestCase):
    def refused(self, data, reason, status=mcfile.E_DATA, s=None):
        s = s or booted()
        s.overlay(raw_mc(mapping=((0x180, 0x1000), (0x181, 0x1000))))       # an old overlay first
        with self.assertRaises(mcfile.LoadError) as cm:
            s.overlay(data)
        self.assertEqual((cm.exception.status, cm.exception.reason), (status, reason))
        bank_1_empty(self, s)

    def test_ucload_refuses_a_wrong_version(self):
        v1 = bytearray(b"OOAPMC") + struct.pack("<BBBBHHH", 1, 1, 0, 0, 1, 1, 0)
        v1 += (0x3000320100000000AB).to_bytes(9, "big") + struct.pack("<HH", 0x180, 0x1000)
        v1 += struct.pack("<I", zlib.crc32(v1))
        self.refused(bytes(v1), mcfile.R_VERSION)
        self.refused(raw_mc(version=3), mcfile.R_VERSION)

    def test_ucload_refuses_a_bad_crc_and_leaves_bank_1_empty(self):
        good = raw_mc(words=[5, 6, 7], mapping=[(0x180, 0x1000), (0x190, 0x1002)])
        bad = bytearray(good)
        bad[50] ^= 0x10
        self.refused(bytes(bad), mcfile.R_CRC)

    def test_ucload_refuses_an_entry_past_the_last_word(self):
        self.refused(raw_mc(words=[5, 6], mapping=[(0x180, 0x1002)]), mcfile.R_ENTRIES)
        s = booted()
        s.overlay(raw_mc(words=[5, 6], mapping=[(0x180, 0x1001)]))       # the last word itself is one
        self.assertEqual(s.mapping[0x180], 0x1001)

    def test_ucload_refuses_an_entry_outside_the_overlay_ops(self):
        for index in (0x17F, 0x1C0, 0x043, 0x100):
            self.refused(raw_mc(mapping=[(index, 0x1000)]), mcfile.R_ENTRIES)
        self.refused(raw_mc(mapping=[(0x180, 0x0000)]), mcfile.R_ENTRIES)          # a microaddress in bank 0

    def test_ucload_refuses_more_calls_than_the_firmware_has(self):
        self.refused(raw_mc(calls=14), mcfile.R_CALLS, mcfile.E_UCNEED)
        s = booted()
        s.overlay(raw_mc(calls=13))
        self.assertEqual(s.ovinfo[2:4], struct.pack("<H", 13))

    def test_ucload_refuses_an_unknown_need_and_ignores_a_reserved_field(self):
        self.refused(raw_mc(needs=0x2), mcfile.R_NEEDS, mcfile.E_UCNEED)
        s = booted()
        s.known_needs = 0                                   # a card without D6's LDPTR
        self.refused(raw_mc(needs=mcfile.NEED_LDPTR), mcfile.R_NEEDS, mcfile.E_UCNEED, s)
        later = raw_mc(h=14, reserved=b"\xAA" * 16, attrs=0x12345678)  # a longer header, set reserved fields
        later = bytearray(later)
        later[26] = 0x55
        later[48:56] = b"\xEE" * 8
        later[-4:] = struct.pack("<I", zlib.crc32(later[:-4]))
        s = booted()
        mc = s.overlay(bytes(later))
        self.assertEqual((mc.words, s.mapping[0x180]), ([0x3000320100000000AB], 0x1000))
        self.assertEqual(s.cstore[0x1000], 0x3000320100000000AB)

    def test_ovinfo_names_the_loaded_overlay(self):
        s = booted()
        data = raw_mc(name=b"DOOM    ", calls=12)
        s.overlay(data)
        self.assertEqual(s.ovinfo, bytes([1, 3]) + struct.pack("<H", 12) + data[-4:] + b"DOOM    ")
        other = raw_mc(name=b"WOLF    ", words=[9])
        s.overlay(other)
        self.assertEqual(s.ovinfo[4:], other[-4:] + b"WOLF    ")
        self.assertNotEqual(data[-4:], other[-4:])
        s.boot(mcfile.MC(0, 1, [0], [], b"", calls=13))         # FWRESTART
        self.assertEqual(s.ovinfo, bytes(8) + b" " * 8)


@unittest.skipUnless(HAVE_MPMATH, "no mpmath")
class Firmware(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import crom
        import make_fw
        cls.crom = crom
        cls.image, cls.result, cls.version = make_fw.build(3)

    def test_the_image_loads_with_the_host_version_and_the_rom(self):
        fw = mcfile.parse_fw(self.image)
        versions = (ROOT / "contracts" / "VERSIONS").read_text()
        major, minor = re.search(r"^host\s+(\d+)\.(\d+)$", versions, re.M).groups()
        self.assertEqual((fw.version, fw.build), ((int(major), int(minor)), 3))
        self.assertEqual(fw.mc.crom, self.crom.to_bytes(self.crom.image()[0]))

    def test_the_roms_values_land_where_the_contract_says(self):
        rows = re.findall(r"^\| `(\w+)` \| `\$([0-9A-F]+)` \| (\d+) \| (\d+) \|",
                          (ROOT / "contracts" / "firmware.md").read_text(), re.M)
        layout = {name: (int(a, 16), int(n), int(k)) for name, a, n, k in rows}
        self.assertEqual(layout, self.crom.image()[1])
        store = mcfile.Store()
        store.boot(mcfile.parse_fw(self.image))
        for name, (addr, count, k) in layout.items():
            got = [sum(store.crom[addr + i * k + j] << (40 * j) for j in range(k)) for i in range(count)]
            self.assertEqual(got, self.crom.read(name), name)

    def test_the_command(self):
        import contextlib
        import io
        import make_fw
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = make_fw.main(["--build", "3", "--dev", "--mc", f"{tmp}/ap.mc", tmp])
            self.assertEqual(rc, 0)
            fw = pathlib.Path(tmp) / f"ap-{self.version[0]}.{self.version[1]}.3.fw"
            self.assertEqual(fw.read_bytes(), self.image)
            self.assertEqual(mcfile.parse_mc((pathlib.Path(tmp) / "ap.mc").read_bytes()).words,
                             self.result.mc.words)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = make_fw.main(["--build", "3", "--release", "ooap-no-such-tag", tmp])
            self.assertEqual(rc, 1)
            self.assertIn("no tag ooap-no-such-tag", err.getvalue())

    def test_make_fw_refuses_a_call_table_that_grows_past_the_frozen_one(self):
        import make_fw
        import uasm
        frozen = (ROOT / "contracts" / "calls.sym").read_text()
        self.assertEqual(uasm.check_frozen(self.result.calls, uasm.read_calls(ROOT / "contracts" / "calls.sym")),
                         [])                                       # today's build holds to the record
        last = frozen.splitlines()[-1]
        broken = {"deeper": frozen.replace("jnext = $0082 depth=3", "jnext = $0082 depth=2"),
                  "changes more": frozen.replace("norm = $0084 depth=0 changes=R9,flags",
                                                 "norm = $0084 depth=0 changes=flags"),
                  "renamed": frozen.replace("zero = $0087", "clear = $0087"),
                  "gone": frozen + "later = $00FF depth=0 changes=-\n",
                  "now returns": frozen.replace("mb noreturn", "mb")}
        held = {"shrinks": frozen.replace("toint = $008A depth=1", "toint = $008A depth=2"),
                "grows at its end": frozen.replace(last + "\n", "")}
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "calls.sym"
            for why, text in broken.items():
                with self.subTest(why):
                    path.write_text(text)
                    with self.assertRaisesRegex(ValueError, "breaks calls.sym, the frozen one"):
                        make_fw.build(3, frozen=path)
            for why, text in held.items():
                with self.subTest(why):
                    path.write_text(text)
                    self.assertEqual(make_fw.build(3, frozen=path)[0], self.image)

    def release_tree(self, tmp, calls_sym):
        """A tagged copy of this tree, ooap-9.9, whose contracts/calls.sym is calls_sym (None: no file)."""
        import shutil
        import subprocess
        tree = pathlib.Path(tmp) / "ooap"
        for d in ("tools", "ucode", "ref", "contracts"):
            shutil.copytree(ROOT / d, tree / d, ignore=shutil.ignore_patterns("__pycache__"))
        frozen = tree / "contracts" / "calls.sym"
        if calls_sym is None:
            frozen.unlink()
        else:
            frozen.write_text(calls_sym)
        for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "r"], ["tag", "-a", "-m", "r", "ooap-9.9"]):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c",
                            "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-C", str(tree), *args],
                           check=True, capture_output=True)
        return tree

    def make_fw_in(self, tree, *args):
        import subprocess
        r = subprocess.run([sys.executable, "-I", str(tree / "tools" / "make_fw.py"), "--build", "1", *args,
                            str(tree.parent / "out")], capture_output=True, text=True)
        return r.returncode, r.stderr

    def test_make_fw_release_refuses_a_frozen_table_unlike_the_built_one(self):
        # a release's tag must carry its own table as the frozen record, not the last release's or a hand-edited one
        frozen = (ROOT / "contracts" / "calls.sym").read_text()
        last = frozen.splitlines()[-1]
        # each holds as a frozen table (the build only shrinks or grows at its end against it), but isn't this one;
        # noreturn can't differ that way: the frozen check itself refuses it
        stale = {"an entry missing": (frozen.replace(last + "\n", ""), "isn't the table this release builds"),
                 "a depth": (frozen.replace("toint = $008A depth=1", "toint = $008A depth=2"),
                             "isn't the table this release builds"),
                 "the changes": (frozen.replace("norm = $0084 depth=0 changes=R9,flags",
                                                "norm = $0084 depth=0 changes=R9,R10,flags"),
                                 "isn't the table this release builds"),
                 "noreturn": (frozen.replace("mb noreturn", "mb"), "no longer returns")}
        for why, (text, has) in stale.items():
            with self.subTest(why), tempfile.TemporaryDirectory() as tmp:
                tree = self.release_tree(tmp, text)
                rc, err = self.make_fw_in(tree, "--release", "ooap-9.9")
                self.assertEqual(rc, 1, err)
                self.assertIn(has, err)
                self.assertEqual(self.make_fw_in(tree, "--dev")[0], 0 if has.startswith("isn't") else 1)
        with tempfile.TemporaryDirectory() as tmp:
            tree = self.release_tree(tmp, frozen)
            self.assertEqual(self.make_fw_in(tree, "--release", "ooap-9.9"), (0, ""))

    def test_make_fw_release_refuses_a_tree_with_a_call_table_but_no_frozen_one(self):
        # a missing contracts/calls.sym must not switch the frozen check off without a word
        with tempfile.TemporaryDirectory() as tmp:
            tree = self.release_tree(tmp, None)
            for how in (["--release", "ooap-9.9"], ["--dev"]):
                with self.subTest(how=how[0]):
                    rc, err = self.make_fw_in(tree, *how)
                    self.assertEqual(rc, 1, err)
                    self.assertIn("calls.sym is missing", err)


if __name__ == "__main__":
    unittest.main()
