"""gen_host.py's tests: the headers agree with contracts/host.toml.

    python3 -m unittest discover -s tools
"""

import pathlib
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import gen_host  # noqa: E402

OOAP = 0xF85000     # the value a test gives OOAP, the module's block
INC_DEF = re.compile(r"^(OOAP_[A-Z0-9_]+)\s*=\s*([^;]+?)\s*(?:;.*)?$")
H_DEF = re.compile(r"^#define\s+(OOAP_[A-Z0-9_]+)\s+(.+?)\s*(?:/\*.*\*/)?$")


def value_of(expr):
    """Evaluate a header's expression: OOAP + n, a $ or 0x hex number, or a decimal."""
    expr = expr.strip().strip("()").replace("$", "0x")
    total = 0
    for term in expr.split("+"):
        term = term.strip()
        total += OOAP if term == "OOAP" else int(term, 0)
    return total


def expected(contract, groups):
    """name -> (value with OOAP given, machine?) from the table."""
    p = contract["prefix"]
    out = {f"{p}HOST_MAJOR": (contract["major"], False), f"{p}HOST_MINOR": (contract["minor"], False)}
    for g in groups:
        for it in g.get("item", []):
            v = it["value"] + (OOAP if "base" in g else 0)
            out[p + it["name"]] = (v, bool(it.get("machine")))
    return out


class Headers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.contract, cls.groups = gen_host.load(gen_host.TABLE)
        cls.want = expected(cls.contract, cls.groups)
        cls.tmp = tempfile.TemporaryDirectory()
        rc = gen_host.main(["--commit", "0" * 40, cls.tmp.name])
        assert rc == 0
        d = pathlib.Path(cls.tmp.name)
        cls.inc = (d / "ooap.inc").read_text()
        cls.h = (d / "ooap.h").read_text()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def defs(self, text, pattern):
        got = {}
        for line in text.splitlines():
            m = pattern.match(line)
            if m:
                self.assertNotIn(m.group(1), got, f"{m.group(1)} defined twice")
                got[m.group(1)] = value_of(m.group(2))
        return got

    def test_inc_agrees_with_the_table(self):
        got = self.defs(self.inc, INC_DEF)
        for name, (value, machine) in self.want.items():
            if machine:
                self.assertNotIn(name, got, f"{name} is the machine's: ooap.inc must not define it")
                self.assertIn(f"; {name} = ", self.inc)
            else:
                self.assertEqual(got.get(name), value, name)
        self.assertEqual(set(got) - set(self.want) - {"OOAP_INC_"}, set(), "names not in the table")

    def test_h_agrees_with_the_table(self):
        got = self.defs(self.h, H_DEF)
        self.assertEqual(set(got) - {"OOAP_H_"}, set(self.want), "the names differ")
        for name, (value, machine) in self.want.items():
            self.assertEqual(got[name], value, name)
            if machine:
                self.assertIn(f"#ifndef {name}\n#define {name}", self.h)

    def test_headers_name_the_version_and_commit(self):
        v = f"host contract {self.contract['major']}.{self.contract['minor']}, ooap commit {'0' * 40}"
        self.assertIn(v, self.inc)
        self.assertIn(v, self.h)

    def test_version_matches_versions_file(self):
        versions = {}
        for line in (gen_host.ROOT / "contracts" / "VERSIONS").read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                key, ver = line.split()
                versions[key] = ver
        self.assertEqual(versions["host"], f"{self.contract['major']}.{self.contract['minor']}")

    # Host 0.4's new names (ooap issue 46): the direct mode's registers and bits, PRECMD, JOB's LEN-44 record,
    # PROG_DEF and PROG_FREE, and the new operations. host.toml is edited by hand, and the two headers are written
    # by different code (make_inc, make_h), so each name is held to being in both, with one value.
    NEW_IN_0_4 = (
        "PRECMD", "DWIN", "DIN", "DWPTR", "DRPTR", "DOP", "DRUN", "DSTAT", "DERR", "VL", "DSEEK", "DELEM", "DPSTEP",
        "DCTL", "DS_BUSY", "DS_DONE", "DS_ERR", "DS_IRQ", "DS_CLASS", "DC_IEN", "DC_IACK", "DP_NONE",
        "DOP_OP", "DOP_MODE", "DOP_REGS", "DOP_SRC2", "DOP_LEN", "DM_W8", "DM_W16", "DM_W32", "DM_SAT",
        "DM_UNSIGNED", "DM_CONST", "DM_FIXED", "VREGS", "VREG_SIZE", "VL_INIT", "VL_MAX", "VREG_HANDLE",
        "J_WIDTHS", "J_ROWS", "J_MODES", "JO_HANDLE", "JO_OFF", "JO_STRIDE", "JO_PITCH", "JO_LEN", "JF_SAT",
        "JF_UNSIGNED", "JW_A", "JW_B", "JW_D", "JW_SLOT", "JW_4", "JW_2", "JW_1", "JM_LINEAR", "JM_CIRCULAR",
        "JM_BITREV", "PROG_DEF", "PROG_FREE", "PD_PROG", "PD_IN", "PD_OUT", "PD_FLAGS", "PD_STEPS", "PD_NOOUT",
        "PD_AUTO", "PD_APPEND", "PS_DOP", "PS_JOB", "PROG_MAX", "PROG_STEPS", "PF_PROG", "PF_FLAGS", "PF_LEN",
        "PF_CLEAR", "OP_VLD", "OP_VST", "OP_VSHUF", "OP_VLUT", "OP_VABS", "OP_VNEG", "OP_VMIN2", "OP_VMAX2",
        "OP_VAVG", "OP_VSCATTER", "OP_VSCAN", "OP_VHIST", "OP_VCMP", "OP_VSEL", "OP_VCOMPRESS", "OP_VEXPAND",
        "OP_VCOUNT", "OP_VSHL", "OP_VSAR", "OP_VSHR", "OP_VAND", "OP_VOR", "OP_VXOR", "OP_VRAMP", "OP_VFIR",
        "OP_VBIQUAD", "OP_VCROSS", "OP_VRAND", "OP_VSORT",
    )

    def test_gen_host_new_names(self):
        inc, h = self.defs(self.inc, INC_DEF), self.defs(self.h, H_DEF)
        for short in self.NEW_IN_0_4:
            name = self.contract["prefix"] + short
            self.assertIn(name, self.want, f"{name} isn't in host.toml")
            self.assertTrue(name in inc, f"{name} isn't in ooap.inc")
            self.assertTrue(name in h, f"{name} isn't in ooap.h")
            self.assertEqual(inc[name], h[name], f"{name} differs between ooap.inc and ooap.h")

    def test_registers_are_the_cards_own(self):
        for g in self.groups:
            if "base" in g:
                for it in g["item"]:
                    self.assertLessEqual(it["value"], 0x7F, it["name"])


class BadTables(unittest.TestCase):
    HEAD = '[contract]\nname = "host"\nmajor = 0\nminor = 1\nprefix = "OOAP_"\n'

    def load(self, body):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write(self.HEAD + body)
            path = f.name
        try:
            return gen_host.load(path)
        finally:
            pathlib.Path(path).unlink()

    def item(self, name, value, extra=""):
        return f'[[group.item]]\nname = "{name}"\nvalue = {value}\ndoc = "d"\n{extra}'

    def test_a_good_table_loads(self):
        self.load('[[group]]\nid = "a"\ntitle = "t"\n' + self.item("X", 1))

    def test_a_name_twice_is_refused(self):
        with self.assertRaises(gen_host.TableError):
            self.load('[[group]]\nid = "a"\ntitle = "t"\n' + self.item("X", 1)
                      + '[[group]]\nid = "b"\ntitle = "t"\n' + self.item("X", 2))

    def test_a_bad_name_is_refused(self):
        with self.assertRaises(gen_host.TableError):
            self.load('[[group]]\nid = "a"\ntitle = "t"\n' + self.item("x-y", 1))

    def test_a_register_past_the_cards_bytes_is_refused(self):
        with self.assertRaises(gen_host.TableError):
            self.load('[[group]]\nid = "a"\ntitle = "t"\nbase = "OOAP"\n' + self.item("R", 0x80))


if __name__ == "__main__":
    unittest.main()
