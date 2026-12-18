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
            self.assertEqual(data[:8], b"OOAPMC\x01" + bytes([bank]))
            self.assertEqual(struct.unpack_from("<I", data, len(data) - 4)[0], zlib.crc32(data[:-4]))
            self.assertEqual(data[16:25], (0x3000320100000000AB).to_bytes(9, "big"))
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
        refused(mcfile.MC(1, 0, [0], [], b"\0" * 5), "no constant ROM")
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


if __name__ == "__main__":
    unittest.main()
