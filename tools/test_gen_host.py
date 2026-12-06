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
