#!/usr/bin/env python3
"""uasm.py: the OO-AP's microassembler, from microcode source to a `.MC` file (AP6).

    tools/uasm.py SOURCE -o OUT.mc [--listing FILE] [--sym FILE] [--import SYMFILE]... [--no-crom]

A bank-0 file gets the constant ROM (tools/crom.py) unless --no-crom; an overlay (bank 1) never does, and takes bank
0's labels by --import of the symbol file bank 0's assembly wrote. Errors are "file:line: what", every one found, and
the exit status is 1. The encodings are microword.py's; what they do is docs/microword.md.

The source, a line at a time (`;` starts a comment):

    .bank 1                     the bank: 0, the resident microcode (the default), or 1, an overlay
    .revision 3                 the microcode's revision, the .MC's byte 8 (VER's low nibble reads its low nibble)
    .org $100                   the next word's address in the bank, $000-$FFF
    .context scalar             what the words after it may write (the register file's split, spec section 8):
                                scalar (not R12-R15), job (any: it keeps nothing in R8-R11 across an element's
                                end, which no assembler can see), common (neither), any (the default)
    .equ NAME expr              a constant
    .include "file"             another source file, by its path from this one
    .map $43 label              the mapping RAM's entry for scalar CMD $43; `.map $80-$FF label` names a range
    .mapjob $7F label           the entry for job operation $7F, the mapping RAM's $17F
    .macro NAME p q ... .endm   a macro; its body names its parameters {p} and {q}, and {@} is a label suffix
                                of its own at each use. A line `NAME a b` uses it.
    label:  fields...           a label, and on the same line or the next a microword

A microword is `key=value` fields and bare words, in any order; a field not given is the default (docs/microword.md:
CONT, both slice groups NOP, everything else 0):

    seq=CJP cond=Z next=label   the sequencer; next= is a branch target or, for LDCT and PUSH, the count (count=)
    imm=expr  crom=ATAN+3       IMM, the same 12 bits as NEXT; crom= is a constant ROM table's address
    mi=RAMF,ADD,AB  ei=...      the mantissa and exponent slices: destination, function, source
    a=R8 b=9  a=s b=d           the register addresses; s and d are REGSEL's nibbles (RSEL)
    dsrc= align= carry= vmem= host=   by name
    msel=i,j                    with dsrc=PROD, the multiplier's bytes; sgn= otherwise, the sign unit
    flags                       HOST's FLAGS bit: latch the slice flags at the end of this word
    brk                         BRK

The checks beyond the fields' own: IMM and a branch target never share NEXT; a COND test of what the same word
changes (a flag it latches, sticky, Q0 or the element count) is refused, since COND reads the last cycle's (the
pipeline register's delay); the register file's split; bank 0 never branches into bank 1; the mapping entries each
bank may name (contracts/firmware.md).
"""

import argparse
import itertools
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import mcfile  # noqa: E402
import microword as uw  # noqa: E402

BANK_WORDS = mcfile.BANK_WORDS
LABEL_RE = re.compile(r"^([A-Za-z_.][A-Za-z0-9_.]*):")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*$")
CONTEXTS = ("any", "scalar", "job", "common")


class AsmError(Exception):
    def __init__(self, errors):
        super().__init__("\n".join(errors))
        self.errors = errors


class Line:
    """A source line: where it is, and for a macro's line, the macro's own line (via)."""
    __slots__ = ("file", "num", "text", "via")

    def __init__(self, file, num, text, via=None):
        self.file, self.num, self.text, self.via = file, num, text, via

    def where(self):
        return f"{self.file}:{self.num}"


class Result:
    def __init__(self, mc, listing, symbols):
        self.mc, self.listing, self.symbols = mc, listing, symbols


def strip_comment(text):
    i = text.find(";")
    return (text if i < 0 else text[:i]).strip()


class Assembler:
    def __init__(self, imports=None, crom=True):
        self.errors = []
        self.imports = dict(imports or {})
        self.with_crom = crom
        self._crom = None
        self.uniq = itertools.count()

    # -- errors and values ----------------------------------------------------------------------------------------

    def err(self, line, msg):
        self.errors.append(f"{line.where()}: {msg}" + (f" (in {line.via})" if line.via else ""))

    def crom_symbols(self):
        if self._crom is None:
            import crom
            self._crom = crom.image()[1]
        return self._crom

    def number(self, tok):
        t = tok.lower()
        if t.startswith("$"):
            return int(t[1:], 16)
        if t.startswith("%"):
            return int(t[1:], 2)
        return int(t, 0)

    def value(self, expr, line, symbols, what="value"):
        """expr: terms joined by + and -; a term is a number ($hex, 0x, %bin, decimal), a label, an .equ or
        CROM.NAME. Returns an int, or None after an error."""
        expr = expr.strip()
        if not expr:
            self.err(line, f"no {what}")
            return None
        total, sign, pos = 0, 1, 0
        for m in re.finditer(r"\s*([+-])?\s*([^+\-\s]+)", expr):
            if m.start() != pos:
                break
            pos = m.end()
            op, term = m.group(1), m.group(2)
            if op is None and m.start() != 0:
                self.err(line, f"can't read {what} {expr!r}")
                return None
            sign = -1 if op == "-" else 1
            if term[0].isdigit() or term[0] in "$%":
                try:
                    v = self.number(term)
                except ValueError:
                    self.err(line, f"bad number {term!r}")
                    return None
            elif term.startswith("CROM."):
                rom = self.crom_symbols()
                if term[5:] not in rom:
                    self.err(line, f"the constant ROM has no table {term[5:]}")
                    return None
                v = rom[term[5:]][0]
            elif term in symbols:
                v = symbols[term]
            else:
                self.err(line, f"{term} isn't defined")
                return None
            total += sign * v
        if pos != len(expr):
            self.err(line, f"can't read {what} {expr!r}")
            return None
        return total

    # -- pass 1: files, macros, addresses -----------------------------------------------------------------------

    def read_file(self, path, line=None, depth=0):
        path = pathlib.Path(path)
        if depth > 16:
            self.err(line, "includes nest too deep")
            return []
        try:
            text = path.read_text()
        except OSError as e:
            if line is None:
                raise AsmError([f"{path}: {e.strerror}"]) from None
            self.err(line, f"can't read {path}: {e.strerror}")
            return []
        out = []
        for num, raw in enumerate(text.splitlines(), start=1):
            ln = Line(str(path), num, raw)
            s = strip_comment(raw)
            if s.startswith(".include"):
                m = re.match(r'^\.include\s+"([^"]+)"$', s)
                if not m:
                    self.err(ln, '.include takes "file"')
                    continue
                out += self.read_file(path.parent / m.group(1), ln, depth + 1)
            else:
                out.append(ln)
        return out

    def expand(self, lines):
        """Collect macros and expand their uses: [(Line, text)]."""
        macros, out, i = {}, [], 0
        while i < len(lines):
            ln = lines[i]
            s = strip_comment(ln.text)
            if s.startswith(".macro"):
                parts = s.split()
                if len(parts) < 2 or not NAME_RE.match(parts[1]):
                    self.err(ln, ".macro takes a name and its parameters")
                body, i = [], i + 1
                while i < len(lines) and strip_comment(lines[i].text) != ".endm":
                    if strip_comment(lines[i].text).startswith(".macro"):
                        self.err(lines[i], "a macro inside a macro")
                    body.append(lines[i])
                    i += 1
                if i == len(lines):
                    self.err(ln, ".macro with no .endm")
                elif len(parts) >= 2:
                    macros[parts[1].upper()] = (parts[2:], body)
                i += 1
                continue
            if s == ".endm":
                self.err(ln, ".endm with no .macro")
                i += 1
                continue
            label = LABEL_RE.match(s)
            rest = s[label.end():].strip() if label else s
            head = rest.split()[0].upper() if rest else ""
            if head in macros:
                if label:
                    out.append((ln, label.group(0)))
                params, body = macros[head]
                args = rest.split()[1:]
                if len(args) != len(params):
                    self.err(ln, f"{head} takes {len(params)} arguments, not {len(args)}")
                else:
                    suffix = f"_m{next(self.uniq)}"
                    for b in body:
                        t = strip_comment(b.text).replace("{@}", suffix)
                        for p, a in zip(params, args):
                            t = t.replace("{" + p + "}", a)
                        if t.split() and t.split()[0].upper() in macros:
                            self.err(b, "a macro used inside a macro")
                            continue
                        out.append((Line(ln.file, ln.num, t, f"{head}, {b.where()}"), t))
                i += 1
                continue
            out.append((ln, s))
            i += 1
        return out

    def pass1(self, items):
        """Directives, labels and addresses. Returns the words [(Line, text, address, context)]."""
        self.bank, self.revision, self.bank_set = 0, 0, False
        self.symbols = dict(self.imports)
        self.labels = {}
        self.maps = []
        words, pc, context = [], 0, "any"
        for ln, s in items:
            if not s:
                continue
            m = LABEL_RE.match(s)
            if m:
                name = m.group(1)
                if name in self.symbols:
                    self.err(ln, f"{name} is defined twice")
                else:
                    self.symbols[name] = (self.bank << 12) | pc
                    self.labels[name] = (self.bank << 12) | pc
                s = s[m.end():].strip()
                if not s:
                    continue
            if s.startswith("."):
                parts = s.split(None, 1)
                d, rest = parts[0].lower(), (parts[1] if len(parts) > 1 else "")
                if d == ".bank":
                    if words or self.bank_set:
                        self.err(ln, ".bank comes once, before any word")
                    v = self.value(rest, ln, self.symbols, "bank")
                    if v not in (0, 1, None):
                        self.err(ln, f"bank {v}: 0 or 1")
                    elif v is not None:
                        self.bank, self.bank_set = v, True
                elif d == ".revision":
                    v = self.value(rest, ln, self.symbols, "revision")
                    if v is not None and not 0 <= v <= 0xFF:
                        self.err(ln, "the revision is a byte, 0-255")
                    elif v is not None:
                        self.revision = v
                elif d == ".org":
                    v = self.value(rest, ln, self.symbols, "address")
                    if v is not None and not 0 <= v < BANK_WORDS:
                        self.err(ln, f".org ${v:X} is outside the bank, $000-$FFF")
                    elif v is not None:
                        pc = v
                elif d == ".context":
                    if rest.strip().lower() not in CONTEXTS:
                        self.err(ln, f".context is one of {', '.join(CONTEXTS)}")
                    else:
                        context = rest.strip().lower()
                elif d == ".equ":
                    p = rest.split(None, 1)
                    if len(p) != 2 or not NAME_RE.match(p[0]):
                        self.err(ln, ".equ takes a name and a value")
                    elif p[0] in self.symbols:
                        self.err(ln, f"{p[0]} is defined twice")
                    else:
                        v = self.value(p[1], ln, self.symbols)
                        if v is not None:
                            self.symbols[p[0]] = v
                elif d in (".map", ".mapjob"):
                    self.maps.append((ln, d, rest))
                else:
                    self.err(ln, f"no directive {d}")
                continue
            if pc >= BANK_WORDS:
                self.err(ln, "past the bank's last word, $FFF")
                continue
            words.append((ln, s, pc, context))
            pc += 1
        return words

    # -- pass 2: the words ------------------------------------------------------------------------------------------

    def field_name(self, ln, table, name, what):
        key = name.upper()
        if key not in table:
            self.err(ln, f"no {what} {name}; the {what}s are {', '.join(table)}")
            return None
        return table[key]

    def register(self, ln, val, indirect, key):
        v = val.strip()
        if v.lower() == indirect:
            return "ind"
        if v.upper().startswith("R") and v[1:].isdigit():
            v = v[1:]
        n = self.value(v, ln, self.symbols, f"register {key}")
        if n is not None and not 0 <= n <= 15:
            self.err(ln, f"{key}={val}: a register is R0-R15")
            return None
        return n

    def encode_word(self, ln, text, addr, context):
        f = dict(uw.DEFAULTS)
        seen, bare = {}, set()
        for tok in text.split():
            if "=" not in tok:
                b = tok.lower()
                if b not in ("flags", "brk", "cont"):
                    self.err(ln, f"what is {tok!r}? a field is key=value; the bare words are flags, brk, cont")
                elif b in bare:
                    self.err(ln, f"{b} given twice")
                bare.add(b)
                continue
            k, v = tok.split("=", 1)
            k = k.lower()
            if k in seen:
                self.err(ln, f"{k} given twice")
            seen[k] = v
        known = {"seq", "cond", "next", "count", "imm", "crom", "mi", "ei", "a", "b", "dsrc", "align", "carry",
                 "msel", "sgn", "vmem", "host"}
        for k in seen:
            if k not in known:
                self.err(ln, f"no field {k}; the fields are {', '.join(sorted(known))}")
        seq = "CONT"
        if "seq" in seen:
            c = self.field_name(ln, uw.SEQ, seen["seq"], "SEQ instruction")
            if c is not None:
                seq, f["SEQ"] = seen["seq"].upper(), c
        cond = "ALWAYS"
        if "cond" in seen:
            c = self.field_name(ln, uw.COND, seen["cond"], "COND")
            if c is not None:
                cond, f["COND"] = seen["cond"].upper(), c
        for k, fld in (("mi", "MI"), ("ei", "EI")):
            if k in seen:
                p = seen[k].split(",")
                if len(p) != 3:
                    self.err(ln, f"{k}= is destination,function,source")
                    continue
                parts = [self.field_name(ln, t, n, w) for t, n, w in
                         ((uw.DEST, p[0], "destination"), (uw.FUNC, p[1], "function"), (uw.SRC, p[2], "source"))]
                if None not in parts:
                    f[fld] = (parts[0] << 6) | (parts[1] << 3) | parts[2]
        for k, fld, table in (("dsrc", "DSRC", uw.DSRC), ("align", "ALIGN", uw.ALIGN), ("vmem", "VMEM", uw.VMEM),
                              ("host", "HOST", uw.HOST)):
            if k in seen:
                c = self.field_name(ln, table, seen[k], fld)
                if c is not None:
                    f[fld] = c
        if "carry" in seen:
            c = self.field_name(ln, uw.CARRY, seen["carry"], "CARRY")
            if c is not None:
                f["CARRY"] = c[0]
        if "flags" in bare:
            f["HOST"] |= uw.HOST_FLAGS
        if "brk" in bare:
            f["BRK"] = 1
        rsel = 0
        for k, fld, ind, bit in (("a", "A", "s", 1), ("b", "B", "d", 2)):
            if k in seen:
                r = self.register(ln, seen[k], ind, k)
                if r == "ind":
                    rsel |= bit
                elif r is not None:
                    f[fld] = r
        f["RSEL"] = rsel
        dsrc = next(k for k, c in uw.DSRC.items() if c == f["DSRC"])
        align = next(k for k, c in uw.ALIGN.items() if c == f["ALIGN"])
        if align in ("RIMM", "LIMM", "REXP", "LLZC") and dsrc != "ALIGN":
            self.err(ln, f"align={align} shifts what only dsrc=ALIGN reads")
        if "msel" in seen:
            if dsrc != "PROD":
                self.err(ln, "msel= takes dsrc=PROD; without it the field is the sign unit's, sgn=")
            p = seen["msel"].split(",")
            try:
                i, j = (int(x, 0) for x in p)
                if not (0 <= i < uw.MSEL_BYTES and 0 <= j < uw.MSEL_BYTES):
                    raise ValueError
                f["MSEL"] = i * uw.MSEL_BYTES + j
            except ValueError:
                self.err(ln, f"msel= is i,j, bytes 0-{uw.MSEL_BYTES - 1}")
        if "sgn" in seen:
            if dsrc == "PROD":
                self.err(ln, "sgn= and dsrc=PROD share MSEL: the sign unit can't work in a product's word")
            c = self.field_name(ln, uw.SGN, seen["sgn"], "SGN operation")
            if c is not None:
                f["MSEL"] = c
        sgn = next((k for k, c in uw.SGN.items() if c == f["MSEL"]), None) if dsrc != "PROD" else None

        # NEXT: a branch target or a count (next=, count=), or IMM (imm=, crom=)
        uses_imm = dsrc in uw.DSRC_USES_IMM or align in uw.ALIGN_USES_IMM
        given = [k for k in ("next", "count", "imm", "crom") if k in seen]
        if len(given) > 1:
            self.err(ln, f"{' and '.join(given)} share NEXT/IMM: give one")
        f["BANK"] = self.bank       # a target's own bank, below, where next= names a label
        if seq in uw.SEQ_USES_NEXT:
            if uses_imm:
                self.err(ln, f"{seq} takes NEXT as an address or a count, so dsrc={dsrc} align={align} can't "
                             "have IMM")
            if not set(given) & {"next", "count"}:
                self.err(ln, f"{seq} needs next= (or count=)")
        elif set(given) & {"next", "count"}:
            self.err(ln, f"{seq} doesn't read NEXT: next= does nothing here")
        if uses_imm and not set(given) & {"imm", "crom"}:
            self.err(ln, f"dsrc={dsrc} align={align} reads IMM: give imm= or crom=")
        if set(given) & {"imm", "crom"} and not uses_imm:
            self.err(ln, "imm= with nothing that reads IMM (dsrc IMM or CROM, align RIMM or LIMM)")
        for k in given:
            v = seen[k]
            if k == "crom":
                m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)(.*)$", v)
                v = f"CROM.{m.group(1)}{m.group(2)}" if m else v
            n = self.value(v, ln, self.symbols, k)
            if n is None:
                continue
            if k == "next":
                head = v.strip().split("+")[0].split("-")[0]
                if head in self.labels or head in self.imports:
                    to_bank = n >> 12
                    if to_bank == 1 and self.bank == 0:
                        self.err(ln, f"bank 0 never branches into bank 1 ({head})")
                    f["BANK"] = to_bank
                    n &= BANK_WORDS - 1
            if not 0 <= n < 1 << 12:
                self.err(ln, f"{k}={v} is {n}: NEXT/IMM is 12 bits")
                continue
            if k in ("imm", "crom") and align in uw.ALIGN_USES_IMM and dsrc not in uw.DSRC_USES_IMM \
                    and n > uw.ALIGN_MAX_BYTES:
                self.err(ln, f"align={align} shifts 0-{uw.ALIGN_MAX_BYTES} bytes, not {n}")
            f["NEXT"] = n

        # the pipeline: COND reads the last cycle's, so a word can't test what it changes itself
        if seq in uw.SEQ_TESTS and cond not in ("ALWAYS", "NEVER"):
            mdest = uw.slice_parts(f["MI"])[0]
            changes = set()
            if f["HOST"] & uw.HOST_FLAGS:
                changes |= uw.COND_FLAGS
            if sgn in uw.SGN_FLAG and f["HOST"] & uw.HOST_FLAGS:
                changes.add("N")
            if align in ("RIMM", "REXP") or mdest == "RAMD" or (f["HOST"] & 7) == uw.HOST["CLRSTK"]:
                changes.add("STICKY")
            if mdest in uw.DEST_WRITES_Q:
                changes.add("Q0")
            if (f["HOST"] & 7) == uw.HOST["ENDEL"]:
                changes.add("CZERO")
            if cond in changes:
                self.err(ln, f"cond={cond} reads the last cycle's, and this word changes it: test it in the next "
                             "word (the pipeline register's delay)")

        # the register file's split
        # a job's routine may use R8-R11 within an element, as the shared primitives do (the owner, 2026-12-19)
        forbidden = {"scalar": uw.JOB_SCRATCH, "common": range(8, 16)}.get(context, range(0))
        if not rsel & 2 and f["B"] in forbidden:
            writes = [g for g in ("MI", "EI") if uw.slice_parts(f[g])[0] in uw.DEST_WRITES_RAM]
            if sgn in uw.SGN_WRITES:
                writes.append("SGN")
            if writes:
                self.err(ln, f"a {context} routine never writes R{f['B']} ({', '.join(writes)}; the register "
                             "file's split, spec section 8)")
        return uw.encode(f)

    def mapping(self):
        out = {}
        for ln, d, rest in self.maps:
            p = rest.split()
            if len(p) != 2:
                self.err(ln, f"{d} takes an index (or a range, lo-hi) and a label")
                continue
            rng, label = p
            if label not in self.labels and label not in self.imports:
                self.err(ln, f"{label} isn't a label")
                continue
            addr = self.symbols[label]
            lo_s, _, hi_s = rng.partition("-")
            lo = self.value(lo_s, ln, self.symbols, "index")
            hi = self.value(hi_s, ln, self.symbols, "index") if hi_s else lo
            if lo is None or hi is None:
                continue
            if not 0 <= lo <= hi <= 0xFF:
                self.err(ln, f"{d} {rng}: {'CMD' if d == '.map' else 'a job operation'} is $00-$FF")
                continue
            for n in range(lo, hi + 1):
                index = n if d == ".map" else 0x100 + n
                if index in out:
                    self.err(ln, f"mapping entry ${index:03X} named twice")
                elif (index in mcfile.OVERLAY_MAP) != (self.bank == 1):
                    self.err(ln, f"mapping entry ${index:03X} isn't bank {self.bank}'s to name (bank 0 names "
                                 "all but job operations $80-$BF; an overlay only those)")
                elif addr >> 12 != self.bank:
                    self.err(ln, f"mapping entry ${index:03X}: {label} is in bank {addr >> 12}, not this one")
                else:
                    out[index] = addr
        return sorted(out.items())

    def assemble(self, path):
        lines = self.read_file(path)
        words = self.pass1(self.expand(lines))
        image, src = {}, {}
        for ln, text, addr, context in words:
            if addr in image:
                self.err(ln, f"${addr:03X} already holds a word, from {src[addr][0].where()}")
                continue
            image[addr] = self.encode_word(ln, text, addr, context)
            src[addr] = (ln, text)
        maps = self.mapping()
        if not image:
            self.err(Line(str(path), 0, ""), "no microwords")
        if self.errors:
            raise AsmError(self.errors)
        n = max(image) + 1
        crom = b""
        if self.bank == 0 and self.with_crom:
            import crom as crom_mod
            crom = crom_mod.to_bytes(crom_mod.image()[0])
        mc = mcfile.MC(self.bank, self.revision, [image.get(a, 0) for a in range(n)], maps, crom)
        return Result(mc, self.make_listing(image, src, maps), dict(sorted(self.labels.items(),
                                                                            key=lambda kv: kv[1])))

    def make_listing(self, image, src, maps):
        base = self.bank << 12
        out = [f"; uasm listing: bank {self.bank}, revision {self.revision}, {max(image) + 1} words",
               "; address  microword            source"]
        names = {}
        for name, a in self.labels.items():
            names.setdefault(a, []).append(name)
        for a in sorted(image):
            ln, text = src[a]
            for name in names.get(base | a, []):
                out.append(f"{name}:")
            out.append(f"${base | a:04X}    {image[a]:018X}   {ln.where()}: {text}")
        out.append("; mapping RAM")
        out += [f"${i:03X} -> ${a:04X}" for i, a in maps]
        return "\n".join(out) + "\n"


def read_symbols(path):
    """A symbol file, `name = $addr` lines, as --sym writes."""
    out = {}
    for line in pathlib.Path(path).read_text().splitlines():
        line = strip_comment(line)
        if line:
            name, _, v = line.partition("=")
            out[name.strip()] = int(v.strip().lstrip("$"), 16)
    return out


def write_symbols(symbols):
    return "; uasm symbols: label = microaddress\n" + "".join(f"{k} = ${v:04X}\n" for k, v in symbols.items())


def assemble(path, imports=None, crom=True):
    """Assemble a source file. Returns a Result (mc, listing, symbols); raises AsmError."""
    return Assembler(imports, crom).assemble(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("source", type=pathlib.Path)
    ap.add_argument("-o", "--output", type=pathlib.Path, required=True, help="the .MC file")
    ap.add_argument("--listing", type=pathlib.Path)
    ap.add_argument("--sym", type=pathlib.Path, help="write the labels, for an overlay's --import")
    ap.add_argument("--import", dest="imports", type=pathlib.Path, action="append", default=[],
                    help="bank 0's symbol file, for an overlay")
    ap.add_argument("--no-crom", action="store_true", help="leave the constant ROM out of a bank-0 file")
    args = ap.parse_args(argv)
    imports = {}
    for p in args.imports:
        try:
            imports.update(read_symbols(p))
        except (OSError, ValueError) as e:
            print(f"uasm.py: {p}: {e}", file=sys.stderr)
            return 1
    try:
        r = assemble(args.source, imports, crom=not args.no_crom)
    except AsmError as e:
        for msg in e.errors:
            print(msg, file=sys.stderr)
        return 1
    args.output.write_bytes(mcfile.pack_mc(r.mc))
    if args.listing:
        args.listing.write_text(r.listing)
    if args.sym:
        args.sym.write_text(write_symbols(r.symbols))
    return 0


if __name__ == "__main__":
    sys.exit(main())
