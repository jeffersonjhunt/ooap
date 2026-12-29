"""make_vendor.py's and check_pin.py's tests, on a small ooap repository made for each test class.

    python3 -m unittest discover -s tools

Each of check_pin.py's three checks has its must-fail cases: a wrong commit, a contract below the pin or of
another major, and a vendored file changed after its MANIFEST.
"""

import contextlib
import hashlib
import importlib.util
import io
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_pin  # noqa: E402
import make_vendor  # noqa: E402

ROOT = HERE.parent
VERSIONS = "host      0.1\nfirmware  -\nvectors   0.1\ngwbasic   -\n# a comment\n"


def git(repo, *args):
    r = subprocess.run(["git", "-c", "safe.directory=*", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-c", "init.defaultBranch=main",
                        "-C", str(repo), *args], capture_output=True, text=True, check=True)
    return r.stdout.strip()


def make_repo(path, versions=VERSIONS, tag="ooap-0.1"):
    """A repository with what make_vendor.py reads: VERSIONS, host.toml and a vectors folder; tagged (annotated,
    so a tag object has to be peeled to its commit)."""
    (path / "contracts").mkdir(parents=True, exist_ok=True)
    (path / "contracts" / "VERSIONS").write_text(versions)
    shutil.copy(ROOT / "contracts" / "host.toml", path / "contracts" / "host.toml")
    (path / "vectors" / "edge").mkdir(parents=True)
    (path / "vectors" / "edge" / "fadd-mbf-mbf32.vec").write_bytes(b"OOAPVEC\0" + bytes(120))
    (path / "vectors" / "README.md").write_text("vectors\n")
    git(path, "init", "-q")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "release")
    git(path, "tag", "-a", "-m", tag, tag)
    return git(path, "rev-parse", "HEAD")


def pin_text(commit, release="ooap-0.1", host="0.1", vectors="0.1", firmware="-", gwbasic="-"):
    return (f"{commit}\nrelease   {release}\nhost      {host}\nfirmware  {firmware}\nvectors   {vectors}\n"
            f"gwbasic   {gwbasic}\n# the ooap release this repository uses\n")


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = pathlib.Path(cls.tmp.name)
        cls.repo = cls.root / "ooap"
        cls.commit = make_repo(cls.repo)
        cls.vendor = cls.root / "vendor"
        make_vendor.make(cls.repo, "ooap-0.1", None, cls.vendor)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def copy_vendor(self):
        d = tempfile.mkdtemp(dir=self.root)
        shutil.copytree(self.vendor, pathlib.Path(d) / "v")
        return pathlib.Path(d) / "v"

    def check(self, pin, tree=None, vendored=None):
        """check_pin.py's exit code, and what it printed."""
        p = pathlib.Path(tempfile.mkdtemp(dir=self.root)) / "ooap.pin"
        p.write_text(pin)
        args = [str(p), str(tree or self.repo)] + ([str(vendored)] if vendored else [])
        out = io.StringIO()
        with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
            rc = check_pin.main(args)
        return rc, out.getvalue()

    def fails(self, which, *args, **kw):
        """check_pin.py fails, by the named check and no other."""
        rc, text = self.check(*args, **kw)
        self.assertEqual(rc, 1, text)
        checks = set(re.findall(r"check (\d):", text))
        self.assertEqual(checks, {which}, text)
        return text

    def passes(self, *args, **kw):
        rc, text = self.check(*args, **kw)
        self.assertEqual(rc, 0, text)


class MakeVendor(Fixture):
    def test_the_manifest_names_the_release_and_sums_every_file(self):
        man = check_pin.parse_manifest((self.vendor / "MANIFEST").read_text())
        self.assertEqual((man["commit"], man["release"]), (self.commit, "ooap-0.1"))
        self.assertEqual(man["versions"], {"host": (0, 1), "firmware": None, "vectors": (0, 1), "gwbasic": None})
        self.assertEqual(sorted(man["files"]),
                         ["ooap.h", "ooap.inc", "vectors/README.md", "vectors/edge/fadd-mbf-mbf32.vec"])

    def test_a_part_alone(self):
        out = self.root / "headers-only"
        make_vendor.make(self.repo, "ooap-0.1", ["headers"], out)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["MANIFEST", "ooap.h", "ooap.inc"])
        self.passes(pin_text(self.commit), vendored=out)

    def test_the_microword_header(self):
        repo = self.root / "with-microword"
        (repo / "tools").mkdir(parents=True)
        shutil.copy(ROOT / "tools" / "microword.py", repo / "tools" / "microword.py")
        commit = make_repo(repo)
        out = self.root / "microword-only"
        make_vendor.make(repo, "ooap-0.1", ["microword"], out)
        h = (out / "microword.h").read_text()
        self.assertIn(f"ooap commit {commit}", h)
        self.assertIn("#define OOAP_UW_SEQ_SHIFT 68", h)
        man = check_pin.parse_manifest((out / "MANIFEST").read_text())
        self.assertEqual(sorted(man["files"]), ["microword.h"])

    @unittest.skipUnless(importlib.util.find_spec("mpmath"), "no mpmath: crom.py needs it")
    def test_make_vendor_vendors_the_firmware_part(self):
        # what ooe-6502's engine and the SDK take: bank 0 as the release's tree builds it, its call table, and the
        # constant ROM, the same bytes ap.mc carries
        import crom
        import make_fw
        import mcfile
        import uasm
        repo = self.root / "with-firmware"
        repo.mkdir()
        for d in ("tools", "ucode", "ref"):
            shutil.copytree(ROOT / d, repo / d, ignore=shutil.ignore_patterns("__pycache__", "test_*.py"))
        (repo / "contracts").mkdir()
        shutil.copy(ROOT / "contracts" / "calls.sym", repo / "contracts" / "calls.sym")
        make_repo(repo)
        out = self.root / "firmware-only"
        make_vendor.make(repo, "ooap-0.1", ["firmware"], out)
        _, r, _ = make_fw.build(0)
        self.assertEqual((out / "ap.mc").read_bytes(), mcfile.pack_mc(r.mc))
        self.assertEqual((out / "calls.sym").read_text(), uasm.write_calls(r.calls, r.mc.revision))
        self.assertEqual((out / "crom.bin").read_bytes(), crom.to_bytes(crom.image()[0]))
        self.assertEqual(mcfile.parse_mc((out / "ap.mc").read_bytes()).crom, (out / "crom.bin").read_bytes())
        man = check_pin.parse_manifest((out / "MANIFEST").read_text())
        self.assertEqual(sorted(man["files"]), ["ap.mc", "calls.sym", "crom.bin"])
        self.passes(pin_text(git(repo, "rev-parse", "HEAD")), tree=repo, vendored=out)

    def test_refuses_a_tree_away_from_its_tag(self):
        repo = self.root / "moved"
        make_repo(repo)
        (repo / "contracts" / "VERSIONS").write_text(VERSIONS + "# later\n")
        with self.assertRaisesRegex(make_vendor.VendorError, "changes to tracked files"):
            make_vendor.make(repo, "ooap-0.1", None, self.root / "out-dirty")
        git(repo, "commit", "-q", "-am", "after the release")
        with self.assertRaisesRegex(make_vendor.VendorError, "not ooap-0.1"):
            make_vendor.make(repo, "ooap-0.1", None, self.root / "out-moved")
        with self.assertRaisesRegex(make_vendor.VendorError, "no tag ooap-9.9"):
            make_vendor.make(repo, "ooap-9.9", None, self.root / "out-untagged")

    def test_a_vendored_readme_keeps_no_link_that_does_not_resolve(self):
        """The copy has no contracts/, so a README's ../contracts/ link would lead nowhere in it (ooap issue 11).
        The repository's own READMEs, and one with every kind of link, vendored; then every relative link in the
        copy's Markdown resolves in the copy."""
        repo = self.root / "with-links"
        (repo / "gwbasic").mkdir(parents=True)
        (repo / "vectors").mkdir(parents=True)
        shutil.copy(ROOT / "gwbasic" / "README.md", repo / "gwbasic" / "README.md")
        (repo / "vectors" / "notes.md").write_text(
            "[a contract](../contracts/host.toml#section), ![a picture](../gone.png), [ours](README.md),\n"
            "[here](#top), [the web](https://example.invalid/x) and [a reference][v].\n\n[v]: ../contracts/VERSIONS\n")
        make_repo(repo)
        shutil.copy(ROOT / "vectors" / "README.md", repo / "vectors" / "README.md")
        for c in ("vectors.md", "gwbasic.md"):
            shutil.copy(ROOT / "contracts" / c, repo / "contracts" / c)
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "the READMEs")
        git(repo, "tag", "-f", "-a", "-m", "ooap-0.1", "ooap-0.1")
        commit = git(repo, "rev-parse", "HEAD")
        out = self.root / "links"
        make_vendor.make(repo, "ooap-0.1", ["vectors", "gwbasic"], out)
        mds = sorted(out.rglob("*.md"))
        self.assertEqual([m.relative_to(out).as_posix() for m in mds],
                         ["gwbasic/README.md", "vectors/README.md", "vectors/notes.md"])
        for md in mds:
            for m in make_vendor.LINK.finditer(md.read_text()):
                target = m.group("target") or m.group("ref")
                if make_vendor.is_relative(target):
                    self.assertTrue((md.parent / target.partition("#")[0]).exists(), f"{md}: {target}")
        url = f"{make_vendor.PUBLIC}/{commit}/contracts"
        self.assertEqual((out / "vectors" / "notes.md").read_text(),
                         f"[a contract]({url}/host.toml#section), a picture, [ours](README.md),\n"
                         "[here](#top), [the web](https://example.invalid/x) and [a reference][v].\n\n"
                         f"[v]: {url}/VERSIONS\n")
        self.passes(pin_text(commit), tree=repo, vendored=out)

    def test_refuses_a_folder_already_full(self):
        with self.assertRaisesRegex(make_vendor.VendorError, "isn't empty"):
            make_vendor.make(self.repo, "ooap-0.1", None, self.vendor)
        with self.assertRaisesRegex(make_vendor.VendorError, "has no gwbasic"):
            make_vendor.make(self.repo, "ooap-0.1", ["gwbasic"], self.root / "out-gw")


class CheckPin(Fixture):
    def test_a_good_pin_and_folder_pass(self):
        self.passes(pin_text(self.commit), vendored=self.vendor)

    def test_check_1_a_wrong_commit_fails(self):
        self.assertIn("names " + self.commit, self.fails("1", pin_text("0" * 40)))
        self.assertIn("no tag ooap-0.2", self.fails("1", pin_text(self.commit, release="ooap-0.2")))

    def test_check_1_a_tree_not_at_the_pin_fails(self):
        repo = self.root / "ahead"
        commit = make_repo(repo)
        (repo / "README").write_text("later\n")
        git(repo, "add", "README")
        git(repo, "commit", "-q", "-m", "after")
        self.assertIn("not the pin's commit", self.fails("1", pin_text(commit), tree=repo))

    def test_check_2_a_contract_below_the_pin_fails(self):
        self.assertIn("below", self.fails("2", pin_text(self.commit, host="0.2")))
        self.passes(pin_text(self.commit, vectors="0.0"))                             # at least: older is fine
        self.assertIn("no firmware", self.fails("2", pin_text(self.commit, firmware="0.1")))  # not released

    def test_check_2_another_major_fails(self):
        self.assertIn("different major", self.fails("2", pin_text(self.commit, host="1.0")))
        repo = self.root / "one"
        commit = make_repo(repo, versions=VERSIONS.replace("host      0.1", "host      1.1"), tag="ooap-1.1")
        self.passes(pin_text(commit, release="ooap-1.1", host="1.0"), tree=repo)
        self.assertIn("different major", self.fails("2", pin_text(commit, release="ooap-1.1", host="0.1"), tree=repo))

    def test_check_3_a_file_changed_after_its_manifest_fails(self):
        v = self.copy_vendor()
        with open(v / "vectors" / "edge" / "fadd-mbf-mbf32.vec", "r+b") as f:
            f.seek(100)
            f.write(b"\x01")
        self.assertIn("changed since its MANIFEST", self.fails("3", pin_text(self.commit), vendored=v))

    def test_check_3_missing_extra_and_wrongly_named_fail(self):
        v = self.copy_vendor()
        (v / "ooap.inc").unlink()
        self.assertIn("ooap.inc is missing", self.fails("3", pin_text(self.commit), vendored=v))
        v = self.copy_vendor()
        (v / "vectors" / "extra.vec").write_bytes(b"")
        self.assertIn("isn't in the MANIFEST", self.fails("3", pin_text(self.commit), vendored=v))
        v = self.copy_vendor()
        man = (v / "MANIFEST").read_text().replace("release   ooap-0.1", "release   ooap-0.2")
        (v / "MANIFEST").write_text(man)
        self.assertIn("names release ooap-0.2", self.fails("3", pin_text(self.commit), vendored=v))

    def test_check_3_a_header_stamped_with_another_commit_fails(self):
        # The sums hold (the MANIFEST was remade), but ooap.h was made for another commit.
        v = self.copy_vendor()
        h = (v / "ooap.h").read_text().replace(self.commit, "f" * 40)
        (v / "ooap.h").write_text(h)
        man = check_pin.parse_manifest((v / "MANIFEST").read_text())
        text = (v / "MANIFEST").read_text().replace(man["files"]["ooap.h"],
                                                    hashlib.sha256(h.encode()).hexdigest())
        (v / "MANIFEST").write_text(text)
        problems = check_pin.check_vendored(check_pin.parse_pin(pin_text(self.commit)), v)
        self.assertEqual(problems, ["check 3: ooap.h's header doesn't name the pin's commit"])

    def test_the_pin_files_form(self):
        self.assertEqual(check_pin.parse_pin(pin_text(self.commit))["contracts"],
                         {"host": (0, 1), "firmware": None, "vectors": (0, 1), "gwbasic": None})
        for bad in (pin_text(self.commit)[1:], "release ooap-0.1\n", pin_text(self.commit) + "colour blue\n",
                    pin_text(self.commit).replace("release   ooap-0.1\n", ""),
                    pin_text(self.commit, host="0.1.2")):
            with self.assertRaises(check_pin.PinError):
                check_pin.parse_pin(bad)

    def test_runs_on_the_standard_library_alone(self):
        # -I -S: no site-packages, so an import of mpmath (or anything outside the standard library) fails.
        r = subprocess.run([sys.executable, "-I", "-S", str(HERE / "check_pin.py"), "--help"], capture_output=True,
                           text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        pin = self.root / "cli.pin"
        pin.write_text(pin_text(self.commit))
        r = subprocess.run([sys.executable, "-I", "-S", str(HERE / "check_pin.py"), str(pin), str(self.repo),
                            str(self.vendor)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
