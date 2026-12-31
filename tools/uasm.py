#!/usr/bin/env python3
"""uasm.py: the OO-AP's microassembler, from microcode source to a `.MC` file (AP6).

    tools/uasm.py SOURCE -o OUT.mc [--listing FILE] [--sym FILE] [--calls FILE] [--import SYMFILE]... [--no-crom]
                  [--header NAME.h] [--inc NAME.inc]

It writes a `.MC` file at format version 2 (contracts/firmware.md). A bank-0 file gets the constant ROM
(tools/crom.py) unless --no-crom, and --calls writes its call table's symbols, calls.sym: each entry's address, its
stack depth and what it changes. An overlay (bank 1) never has a ROM; it takes bank 0's call table by --import of
calls.sym, and calls bank 0 through the table only. --header and --inc write, for C and ca65, an overlay's
operations by their labels' names, its name and its CRC. Errors are "file:line: what", every one found, and the exit
status is 1. The encodings are microword.py's; what they do is docs/microword.md.

The source, a line at a time (`;` starts a comment):

    .bank 1                     the bank: 0, the resident microcode (the default), or 1, an overlay
    .revision 3                 the microcode's revision, the .MC's byte 8 (VER's low nibble reads its low nibble;
                                an overlay's shows in OVREV)
    .name DOOM                  the file's name, 1-8 letters, digits or _, a letter first: OVNAME's, and the
                                prefix of --header's and --inc's names
    .call label                 bank 0's call table: the next entry, a word at $080 + its index that jumps to label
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
    msel=HI40                   with dsrc=PROD, the product's part (HI40, FIX, LO32, HI32); sgn= otherwise, the
                                sign unit (DSTEP and TSTLT among its operations)
    flags                       HOST's FLAGS bit: latch the slice flags at the end of this word
    brk                         BRK

The checks beyond the fields' own: IMM and a branch target never share NEXT; a COND test of what the same word
changes (a flag it latches, sticky, Q0 or the element count) is refused, since COND reads the last cycle's (the
pipeline register's delay); the register file's split; bank 0 never branches into bank 1; the mapping entries each
bank may name, and none at or past the last word (contracts/firmware.md).

The stack (contracts/firmware.md, "The call table"): the Am2910's is 5 deep, and a push when it is full silently
writes over the top. So uasm works out, from the words, each routine's depth: the most its calls push. A call-table
entry's depth and what it changes go in calls.sym; a scalar routine deeper than SCALAR_DEPTH_CAP is refused, so that
jnext, which serves one, has a fixed depth; no call-table entry may end or write a scalar command (HOST DONE, TEXT
or OPBUF). An overlay is refused for a call or a branch into bank 0 that isn't a call-table entry, for JMAP and
CJV (both take their address from the mapping RAM), and for any operation whose deepest call path, through the
table's depths, is more than 5. Bank 0's job operations, which JMAP reaches with the stack empty, are held to the
same 5, a command served at jnext counted in, and call jnext only at their top level (docs/microword.md, "The
kernel and the primitives"). Its header's k is the highest entry it uses + 1, and `needs` bit 0 is set when a
word uses VMEM's LDPTR.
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
STACK_DEPTH = 5                 # the Am2910's (docs/microword.md, "SEQ")
SCALAR_DEPTH_CAP = 2            # the deepest a scalar routine may go, so that jnext's depth is fixed
NAME_CHARS = re.compile(r"^[A-Z][A-Z0-9_]{0,7}$")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")      # a name both C and ca65 take
# what a scalar routine served at jnext (CJV) may change: the scalar unit's scratch, the host's registers, the
# latches (docs/microword.md, "A job's arguments...", 2)
SERVED_CHANGES = {"R0-R7", "R8", "R9", "R10", "R11", "Q", "sticky", "flags", "fmt", "rom", "ma", "mb"}
CHANGE_ORDER = ["R0-R7"] + [f"R{i}" for i in range(16)] + ["Q", "sticky", "flags", "fmt", "rom", "ma", "mb",
                                                            "ct", "ptrA", "ptrB", "ptrD"]
FOLLOWED = {"CONT", "CJP", "CJS", "CRTN", "JZ", "CJV", "JMAP", "LDCT", "RPCT"}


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
    def __init__(self, mc, listing, symbols, calls=None, ops=None, jobs=None):
        self.mc, self.listing, self.symbols = mc, listing, symbols
        self.calls = calls or []        # bank 0: [CallEntry], the call table in order
        self.ops = ops or {}            # an overlay: {job operation: its label}
        self.jobs = jobs or {}          # bank 0: {job operation: (its label, its depth, its deepest path)}


class CallEntry:
    """A call-table entry: its name (its routine's label), index, address ($0080 + index), stack depth, what it
    changes, and whether it returns (jend doesn't: it ends the job)."""

    def __init__(self, name, index, depth, changes, returns=True):
        self.name, self.index, self.depth = name, index, depth
        self.changes, self.returns = set(changes), returns

    @property
    def addr(self):
        return mcfile.CALL_TABLE + self.index


class Summary:
    """What uasm knows of a routine from its words: its depth, what it changes, the words reached that end or write
    a scalar command, whether it can return (a CRTN reached), whether it can end the job instead, and whether it
    can reach JZ or an empty word (the reset, which never replies: `resets`, the first such word). path is its
    deepest call path, the routines called in turn; calls, its own level's calls, (the CJS word, its target); jnext,
    a word at its own level or below that calls jnext (bank 0), or None."""

    def __init__(self):
        self.depth, self.changes, self.scalar_words = 0, set(), set()
        self.returns = self.ends = False
        self.resets = None
        self.path, self.calls, self.jnext = [], [], None


def strip_comment(text):
    i = text.find(";")
    return (text if i < 0 else text[:i]).strip()


class Assembler:
    def __init__(self, imports=None, crom=True, calls=None):
        self.errors = []
        self.calls_in = {c.addr: c for c in (calls or {}).values()}    # bank 0's call table, for an overlay
        self.imports = dict(imports or {})
        self.imports.update({c.name: c.addr for c in (calls or {}).values()})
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
        self.name = mcfile.BLANK_NAME
        self.symbols = dict(self.imports)
        self.labels = {}
        self.maps = []
        self.call_words = []            # [(Line, label, address)], bank 0's .call entries in order
        self.used_calls = set()         # an overlay: the call-table indices it names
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
                elif d == ".name":
                    nm = rest.strip().upper()
                    if not NAME_CHARS.match(nm):
                        self.err(ln, ".name is 1-8 letters, digits or _, a letter first")
                    else:
                        self.name = nm.encode().ljust(mcfile.NAME_BYTES)
                elif d == ".call":
                    label = rest.strip()
                    want = mcfile.CALL_TABLE + len(self.call_words)
                    if self.bank != 0:
                        self.err(ln, ".call is bank 0's: the call table is the resident microcode's")
                    elif not NAME_RE.match(label):
                        self.err(ln, ".call takes a label")
                    elif pc != want or len(self.call_words) >= mcfile.CALL_TABLE_MAX:
                        self.err(ln, f".call entry {len(self.call_words)} goes at ${want:03X}, the table's next "
                                     "word ($080-$0FF, no gaps)")
                    else:
                        self.call_words.append((ln, label, pc))
                        words.append((ln, f"seq=CJP next={label}", pc, context))
                        pc += 1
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
                 "msel", "sgn", "vmem", "host", "unit"}
        for k in seen:
            if k not in known:
                self.err(ln, f"no field {k}; the fields are {', '.join(sorted(known))}")
        seq = "CONT"
        if "seq" in seen:
            c = self.field_name(ln, uw.SEQ, seen["seq"], "SEQ instruction")
            if c is not None:
                seq, f["SEQ"] = seen["seq"].upper(), c
        if self.bank == 1 and seq in ("JMAP", "CJV"):
            self.err(ln, f"an overlay never uses {seq}: it takes its address from the mapping RAM (JMAP would "
                         "dispatch a job again, CJV serve a scalar command outside jnext)")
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
        if self.bank == 1 and (f["HOST"] & 7) == uw.HOST["JOBEND"]:
            self.err(ln, "an overlay never uses HOST JOBEND: it queues the REPLY but leaves the sequencer in bank 1, "
                         "which can't reach idle; end the operation with seq=CJP next=jend")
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
        if align in uw.ALIGN_SHIFTS and dsrc != "ALIGN":
            self.err(ln, f"align={align} shifts what only dsrc=ALIGN reads")
        if "msel" in seen:
            if dsrc != "PROD":
                self.err(ln, "msel= takes dsrc=PROD; without it the field is the sign unit's, sgn=")
            c = self.field_name(ln, uw.PROD, seen["msel"], "product part")
            if c is not None:
                f["MSEL"] = c
        if "sgn" in seen:
            if dsrc == "PROD":
                self.err(ln, "sgn= and dsrc=PROD share MSEL: the sign unit can't work in a product's word")
            c = self.field_name(ln, uw.SGN, seen["sgn"], "SGN operation")
            if c is not None:
                f["MSEL"] = c
        sgn = next((k for k, c in uw.SGN.items() if c == f["MSEL"]), None) if dsrc != "PROD" else None
        if sgn == "DSTEP" and not f["HOST"] & uw.HOST_FLAGS:
            self.err(ln, "sgn=DSTEP adds or subtracts by the latched N, which only a word with flags latches: "
                         "give flags (ooap issue 52)")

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
                    if to_bank == 0 and self.bank == 1:
                        entry = self.calls_in.get(n)
                        if entry is None:
                            self.err(ln, f"{head} isn't a call-table entry: an overlay calls bank 0 through the "
                                         "table only (--import calls.sym)")
                        else:
                            self.used_calls.add(entry.index)
                    f["BANK"] = to_bank
                    n &= BANK_WORDS - 1
            if not 0 <= n < 1 << 12:
                self.err(ln, f"{k}={v} is {n}: NEXT/IMM is 12 bits")
                continue
            if k in ("imm", "crom") and align in uw.ALIGN_USES_IMM and dsrc not in uw.DSRC_USES_IMM \
                    and n > uw.ALIGN_MAX_BITS:
                self.err(ln, f"align={align} shifts 0-{uw.ALIGN_MAX_BITS} bits, not {n}")
            f["NEXT"] = n

        # LDPTR: the address unit it loads is NEXT's low 2 bits (docs/microword.md, "VMEM"), so its word neither
        # branches nor reads IMM
        if f["VMEM"] == uw.VMEM["LDPTR"]:
            if seq in uw.SEQ_USES_NEXT or uses_imm or given:
                self.err(ln, "vmem=LDPTR names its unit in NEXT: its word can't branch (seq=" + seq + ") or read "
                             "IMM, and takes unit= alone")
            u = seen.get("unit", "").upper()
            if u not in uw.LDPTR_UNITS:
                self.err(ln, "vmem=LDPTR takes unit=A, B or D")
            elif not (seq in uw.SEQ_USES_NEXT or uses_imm or given):
                f["NEXT"] = uw.LDPTR_UNITS[u]
        elif "unit" in seen:
            self.err(ln, "unit= is vmem=LDPTR's")

        # the pipeline: COND reads the last cycle's, so a word can't test what it changes itself
        if seq in uw.SEQ_TESTS and cond not in ("ALWAYS", "NEVER"):
            mdest = uw.slice_parts(f["MI"])[0]
            changes = set()
            if f["HOST"] & uw.HOST_FLAGS:
                changes |= uw.COND_FLAGS
            if sgn in uw.SGN_FLAG and f["HOST"] & uw.HOST_FLAGS:
                changes.add("N")
            if (dsrc == "ALIGN" and align in ("RIMM", "REXP")) or mdest == "RAMD" \
                    or (f["HOST"] & 7) == uw.HOST["CLRSTK"] or (dsrc == "PROD" and f["MSEL"] == uw.PROD["HI40"]):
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
        self.map_labels = {}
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
                    self.map_labels[index] = (ln, label)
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
        base = self.bank << 12
        for index, addr in maps:
            if addr - base >= n:
                ln, label = self.map_labels[index]
                self.err(ln, f"mapping entry ${index:03X}: {label} is at or past the last word (${base + n - 1:04X}): "
                             "a job would run an empty word, JZ, the reset")
        self.fields = {base | a: uw.decode(w) for a, w in image.items()}
        self.src = src
        self.memo, self.walking = {}, set()
        self.names = {a: n for n, a in reversed(list(self.labels.items()))}     # an address's first label
        self.jnext = self.labels.get("jnext") if self.bank == 0 else None
        self.jobs = {}
        calls = self.check_stack(maps)
        if self.errors:
            raise AsmError(self.errors)
        crom = b""
        if self.bank == 0 and self.with_crom:
            import crom as crom_mod
            crom = crom_mod.to_bytes(crom_mod.image()[0])
        needs = mcfile.NEED_LDPTR if any(f["VMEM"] == uw.VMEM["LDPTR"] for f in self.fields.values()) else 0
        k = len(self.call_words) if self.bank == 0 else (max(self.used_calls) + 1 if self.used_calls else 0)
        mc = mcfile.MC(self.bank, self.revision, [image.get(a, 0) for a in range(n)], maps, crom, self.name, k,
                       needs)
        ops = {index - 0x100: self.map_labels[index][1] for index, _ in maps if index in mcfile.OVERLAY_MAP}
        return Result(mc, self.make_listing(image, src, maps), dict(sorted(self.labels.items(),
                                                                            key=lambda kv: kv[1])), calls, ops,
                      self.jobs)

    # -- the stack: each routine's depth, and what it changes, from its words ------------------------------------

    def word_changes(self, f):
        """What one word changes, of what a call-table entry's callers must know."""
        out = set()
        mdest, edest = uw.slice_parts(f["MI"])[0], uw.slice_parts(f["EI"])[0]
        dsrc = DSRC_NAME[f["DSRC"]]
        sgn = SGN_NAME.get(f["MSEL"]) if dsrc != "PROD" else None
        if mdest in uw.DEST_WRITES_RAM or edest in uw.DEST_WRITES_RAM or sgn in uw.SGN_WRITES:
            out.add("R0-R7" if f["RSEL"] & 2 else f"R{f['B']}")
        if mdest in uw.DEST_WRITES_Q or edest in uw.DEST_WRITES_Q:
            out.add("Q")
        align = ALIGN_NAME.get(f["ALIGN"])
        host = f["HOST"] & 7
        if host == uw.HOST["CLRSTK"] or mdest == "RAMD" or (dsrc == "ALIGN" and align in ("RIMM", "REXP")) \
                or (dsrc == "PROD" and f["MSEL"] == uw.PROD["HI40"]):
            out.add("sticky")       # an aligner's right shift, RAMD and the product's HI40 OR bits into it
        if f["HOST"] & uw.HOST_FLAGS:
            out.add("flags")
        vmem = VMEM_NAME.get(f["VMEM"], "")
        if vmem == "LDFMT":
            out.add("fmt")
        elif vmem == "LDROM":
            out.add("rom")
        elif vmem.endswith("+"):
            out.add("ptr" + vmem[2])
        elif vmem == "LDPTR":
            out.add("ptr" + "?ABD"[f["NEXT"] & 3])
        if SEQ_NAME[f["SEQ"]] in ("LDCT", "RPCT"):
            out.add("ct")                   # the Am2910's counter: loaded, or counted down
        if align == "LDMA":
            out.add("ma")
        elif align == "LDMB":
            out.add("mb")
        return out

    def summary(self, start):
        """The routine at start (an absolute microaddress), followed through its branches; a call (CJS) adds the
        callee's depth + 1, CJV a served scalar routine's capped depth. Memoized; a call that recurses is refused."""
        if start in self.calls_in:
            c = self.calls_in[start]
            s = Summary()
            s.depth, s.changes, s.returns, s.ends = c.depth, set(c.changes), c.returns, not c.returns
            return s
        if start in self.memo:
            return self.memo[start]
        if start in self.walking:
            self.stack_err(start, "a routine that calls itself: its depth has no bound")
            return Summary()
        self.walking.add(start)
        s = Summary()
        seen, todo = set(), [start]
        while todo:
            a = todo.pop()
            if a in seen:
                continue
            seen.add(a)
            if a == self.jnext and a != start and s.jnext is None:
                s.jnext = a                 # a branch into jnext: its CRTN returns to this routine's caller
            if a in self.calls_in:          # a branch (a tail call) into the call table
                t = self.summary(a)
                if t.depth > s.depth:
                    s.depth, s.path = t.depth, t.path
                s.changes |= t.changes
                s.returns, s.ends = s.returns or t.returns, s.ends or t.ends
                continue
            f = self.fields.get(a)
            if f is None:                   # an empty word: JZ, the reset
                s.ends = True
                s.resets = s.resets if s.resets is not None else a
                continue
            s.changes |= self.word_changes(f)
            if (f["HOST"] & 7) in (uw.HOST["DONE"], uw.HOST["TEXT"], uw.HOST["OPBUF"]):
                s.scalar_words.add(a)
            if (f["HOST"] & 7) == uw.HOST["JOBEND"]:
                s.ends = True               # the job's REPLY: what jend does, written out
            seq, cond = SEQ_NAME[f["SEQ"]], COND_NAME[f["COND"]]
            nxt = a & ~0xFFF | ((a + 1) & 0xFFF)
            target = (f["BANK"] << 12) | f["NEXT"]
            maybe = cond != "ALWAYS"
            if seq not in FOLLOWED:
                self.stack_err(a, f"uasm can't follow {seq} for the stack's depth")
                continue
            if seq in ("CONT", "LDCT"):
                todo.append(nxt)
            elif seq in ("CJP", "RPCT"):
                if cond != "NEVER" or seq == "RPCT":
                    todo.append(target)
                if maybe or seq == "RPCT":
                    todo.append(nxt)
            elif seq == "CJS":
                if cond != "NEVER":
                    looping = target in self.walking
                    t = self.summary(target)
                    if not looping and not t.ends and not t.returns:
                        self.stack_err(a, "a call to a routine that neither returns nor ends: it loops for ever, "
                                          "and this never goes on")
                    if t.ends:
                        self.stack_err(a, "a call to a routine that can end the job: the stack would keep this "
                                          "call's return; branch to it (CJP) instead")
                    if 1 + t.depth > s.depth:
                        s.depth, s.path = 1 + t.depth, [self.names.get(target, f"${target:04X}")] + t.path
                    s.changes |= t.changes
                    s.scalar_words |= t.scalar_words
                    s.calls.append((a, target))
                    if s.jnext is None:
                        s.jnext = a if target == self.jnext else t.jnext
                todo.append(nxt)
            elif seq == "CRTN":
                if cond != "NEVER":
                    s.returns = True
                if maybe:
                    todo.append(nxt)
            elif seq == "CJV":              # serve: a scalar command's routine, which returns to our caller
                if cond != "NEVER":
                    if SCALAR_DEPTH_CAP > s.depth:
                        s.depth, s.path = SCALAR_DEPTH_CAP, [f"a served command's routine, {SCALAR_DEPTH_CAP} deep"]
                    s.changes |= SERVED_CHANGES
                    s.returns = True
                if maybe:
                    todo.append(nxt)
            else:                           # JZ and JMAP: the reset, or a job's dispatch, never back here
                s.ends = True
                if seq == "JZ" and s.resets is None:
                    s.resets = a
        self.walking.discard(start)
        self.memo[start] = s
        return s

    def check_job(self, index, addr):
        """A bank 0 job operation: JMAP reaches it with the stack empty, so its depth, a command served at jnext
        counted in, is what the stack holds at its deepest; and it calls jnext only at its top level, so the served
        command runs at a fixed depth below it, whatever the routine's own helpers do."""
        s = self.summary(addr)
        ln, label = self.map_labels[index]
        self.jobs[index - 0x100] = (label, s.depth, [label] + s.path)
        if s.depth > STACK_DEPTH:
            self.err(ln, f"job operation ${index - 0x100:02X}'s {label} goes {s.depth} deep through its calls "
                         f"({' > '.join([label] + s.path)}): the Am2910's stack holds {STACK_DEPTH}, and a push "
                         "past it writes over the top")
        for a, target in s.calls:
            t = self.summary(target)
            if target != self.jnext and t.jnext is not None:
                name = self.names.get(target, f"${target:04X}")
                self.stack_err(a, f"job operation ${index - 0x100:02X}'s {label} calls {name}, which calls jnext "
                                  f"(at ${t.jnext:04X}): a job calls jnext only at its top level, so a command "
                                  "served there runs at a fixed depth")

    def stack_err(self, addr, msg):
        ln = self.src.get(addr & 0xFFF, (Line("?", 0, ""), ""))[0]
        self.err(ln, msg)

    def check_stack(self, maps):
        """Bank 0: every call-table entry's depth and changes worked out, none ending or writing a scalar command,
        every scalar routine within the cap, and every job operation within the stack, calling jnext only at its
        top level. An overlay: every operation's deepest path within the stack."""
        calls = []
        if self.bank == 0:
            for index, addr in maps:
                if index >= 0x100 and addr != mcfile.NO_ROUTINE:
                    self.check_job(index, addr)
                if index < 0x100 and addr != mcfile.NO_ROUTINE:
                    s = self.summary(addr)
                    ln, label = self.map_labels[index]
                    if s.depth > SCALAR_DEPTH_CAP:
                        self.err(ln, f"scalar command ${index:02X}'s {label} goes {s.depth} deep: a scalar routine "
                                     f"goes at most {SCALAR_DEPTH_CAP}, so jnext, which serves one, has a fixed depth")
                    extra = s.changes - SERVED_CHANGES
                    if extra:
                        ch = ", ".join(x for x in CHANGE_ORDER if x in extra)
                        self.err(ln, f"scalar command ${index:02X}'s {label} changes {ch}, which jnext doesn't list "
                                     "as what a served command changes: an overlay's job keeps those across jnext")
            for i, (ln, label, pc) in enumerate(self.call_words):
                s = self.summary(pc)
                if s.scalar_words:
                    a = min(s.scalar_words)
                    self.err(ln, f"call-table entry {i} ({label}) reaches ${a:04X}, which ends or writes a scalar "
                                 "command (HOST DONE, TEXT or OPBUF): an overlay's op is a job")
                calls.append(CallEntry(label, i, s.depth, s.changes, s.returns))
        else:
            for index, addr in maps:
                s = self.summary(addr)
                d = s.depth
                ln, label = self.map_labels[index]
                op = f"job operation ${index - 0x100:02X}'s {label}"
                if s.returns:
                    self.err(ln, f"{op} can return (a CRTN at its top level): an operation is dispatched, not "
                                 "called, so it has nothing to return to and never replies; end it with "
                                 "seq=CJP next=jend")
                if s.resets is not None:
                    self.err(ln, f"{op} can reach ${s.resets:04X}, JZ or an empty word: the reset, so the job "
                                 "never replies and holds the ring")
                elif not s.ends and not s.returns:
                    self.err(ln, f"{op} has no way to end: no path reaches jend, so it loops for ever, never "
                                 "replies, and holds the ring")
                if d > STACK_DEPTH:
                    self.err(ln, f"job operation ${index - 0x100:02X}'s {label} goes {d} deep through its calls: "
                                 f"the Am2910's stack holds {STACK_DEPTH}, and a push past it writes over the top")
        return calls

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


SEQ_NAME, COND_NAME = {v: k for k, v in uw.SEQ.items()}, {v: k for k, v in uw.COND.items()}
DSRC_NAME, ALIGN_NAME = {v: k for k, v in uw.DSRC.items()}, {v: k for k, v in uw.ALIGN.items()}
SGN_NAME, VMEM_NAME = {v: k for k, v in uw.SGN.items()}, {v: k for k, v in uw.VMEM.items()}


def read_symbols(path):
    """A symbol file, `name = $addr` lines, as --sym writes (calls.sym's lines are read as plain symbols too)."""
    return {name: c.addr if isinstance(c, CallEntry) else c for name, c in _read(path).items()}


def read_calls(path):
    """calls.sym: {name: CallEntry}. Raises ValueError if the file has no call-table entries."""
    out = {name: c for name, c in _read(path).items() if isinstance(c, CallEntry)}
    if not out:
        raise ValueError("no call-table entries (a calls.sym line has depth=)")
    return out


def _read(path):
    out = {}
    for line in pathlib.Path(path).read_text().splitlines():
        line = strip_comment(line)
        if not line:
            continue
        name, _, rest = line.partition("=")
        parts = rest.split()
        addr = int(parts[0].lstrip("$"), 16)
        kv = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
        if "depth" in kv:
            changes = [c for c in kv.get("changes", "").split(",") if c and c != "-"]
            out[name.strip()] = CallEntry(name.strip(), addr - mcfile.CALL_TABLE, int(kv["depth"]), changes,
                                          "noreturn" not in parts[1:])
        else:
            out[name.strip()] = addr
    return out


def write_symbols(symbols):
    return "; uasm symbols: label = microaddress\n" + "".join(f"{k} = ${v:04X}\n" for k, v in symbols.items())


def write_calls(calls, revision=None):
    """calls.sym: the call table, an entry a line, `name = $addr depth=N changes=...` (and `noreturn` for an
    entry that ends the job). An overlay takes it by --import. depth is what the entry pushes on the Am2910's
    stack, below the caller's own call into it; changes is what it may change, which an overlay keeps nothing in
    across the call. Both only shrink in a later firmware (contracts/firmware.md, "The call table")."""
    out = ["; calls.sym: bank 0's call table, made by ooap's tools/uasm.py: name = address depth changes",
           f"; {len(calls)} entries" + (f", bank 0 revision {revision}" if revision is not None else "")]
    for c in calls:
        ch = ",".join(x for x in CHANGE_ORDER if x in c.changes) or "-"
        out.append(f"{c.name} = ${c.addr:04X} depth={c.depth} changes={ch}" + ("" if c.returns else " noreturn"))
    return "\n".join(out) + "\n"


def check_frozen(calls, frozen):
    """What breaks the frozen call table (contracts/calls.sym, the last release's): a list of reasons, empty when
    the new table only shrinks or grows at its end. An entry keeps its number and name, its depth and what it
    changes may only shrink, and one that returns keeps returning (contracts/firmware.md, "The call table")."""
    new = {c.addr: c for c in calls}
    out = []
    for f in sorted(frozen.values(), key=lambda c: c.addr):
        c = new.get(f.addr)
        if c is None or c.name != f.name:
            out.append(f"entry {f.addr} was {f.name}, and is now " + (c.name if c else "gone"))
            continue
        if c.depth > f.depth:
            out.append(f"entry {f.addr} ({f.name}) goes {c.depth} deep, past its frozen {f.depth}")
        more = set(c.changes) - set(f.changes)
        if more:
            out.append(f"entry {f.addr} ({f.name}) now changes "
                       + ", ".join(x for x in CHANGE_ORDER if x in more) + ", which its frozen line doesn't list")
        if c.returns != f.returns:
            out.append(f"entry {f.addr} ({f.name}) " + ("now returns" if c.returns else "no longer returns"))
    return out


def make_headers(r, data):
    """(NAME.h, NAME.inc): an overlay's operations by their labels' names, its name, revision, calls and CRC."""
    name = r.mc.name.decode().strip()
    if not name:
        raise ValueError("--header and --inc take the overlay's .name")
    crc = int.from_bytes(data[-4:], "little")
    items, seen = [], {}
    for op, label in sorted(r.ops.items()):
        # a label may hold `.`, which neither C nor ca65 takes in a name: a leading one is dropped (a `__` would
        # be a name C++ reserves) and any other becomes `_`
        ident = f"{name}_OP_{label.lstrip('.').upper().replace('.', '_')}"
        if not IDENT_RE.match(ident):
            raise ValueError(f"job operation ${op:02X}'s label {label} makes {ident}, not a C or ca65 name")
        if ident in seen:
            raise ValueError(f"job operations ${seen[ident][0]:02X} ({seen[ident][1]}) and ${op:02X} ({label}) "
                             f"both make {ident}: rename one")
        seen[ident] = (op, label)
        items.append((ident, op, 2, f"job operation ${op:02X}: {label}"))
    items += [(f"{name}_REVISION", r.mc.revision, 2, "the overlay's revision: OVREV"),
              (f"{name}_CALLS", r.mc.calls, 4, "the call-table entries it uses: OVCALLS"),
              (f"{name}_CRC", crc, 8, "the CRC-32 of its .MC file: OVCRC reads it while this overlay is loaded")]
    head = f"{name}.MC, made by ooap's tools/uasm.py from its source. Don't edit it."
    h = [f"/* {head} */", f"#ifndef {name}_MC_H", f"#define {name}_MC_H", "",
         f'#define {name}_NAME "{r.mc.name.decode()}" /* OVNAME, 8 bytes, padded with spaces */']
    h += [f"#define {n} 0x{v:0{w}X}{'u' if w == 8 else ''} /* {doc} */" for n, v, w, doc in items]
    h += ["", "#endif", ""]
    inc = [f"; {head}", f'.define {name}_NAME "{r.mc.name.decode()}" ; OVNAME, 8 bytes, padded with spaces']
    inc += [f"{n} = ${v:0{w}X} ; {doc}" for n, v, w, doc in items]
    return "\n".join(h), "\n".join(inc) + "\n"


def assemble(path, imports=None, crom=True, calls=None):
    """Assemble a source file. Returns a Result (mc, listing, symbols, calls, ops); raises AsmError. calls is
    bank 0's call table, {name: CallEntry}, as read_calls reads calls.sym."""
    return Assembler(imports, crom, calls).assemble(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("source", type=pathlib.Path)
    ap.add_argument("-o", "--output", type=pathlib.Path, required=True, help="the .MC file")
    ap.add_argument("--listing", type=pathlib.Path)
    ap.add_argument("--sym", type=pathlib.Path, help="write the labels, for an overlay's --import")
    ap.add_argument("--calls", type=pathlib.Path, help="bank 0: write its call table, calls.sym")
    ap.add_argument("--import", dest="imports", type=pathlib.Path, action="append", default=[],
                    help="an overlay: bank 0's calls.sym (its call table); or another symbol file")
    ap.add_argument("--no-crom", action="store_true", help="leave the constant ROM out of a bank-0 file")
    ap.add_argument("--header", type=pathlib.Path, help="an overlay: its ops, name and CRC for C")
    ap.add_argument("--inc", type=pathlib.Path, help="the same for ca65")
    args = ap.parse_args(argv)
    imports, calls = {}, {}
    for p in args.imports:
        try:
            got = _read(p)
        except (OSError, ValueError) as e:
            print(f"uasm.py: {p}: {e}", file=sys.stderr)
            return 1
        calls.update({n: c for n, c in got.items() if isinstance(c, CallEntry)})
        imports.update({n: c for n, c in got.items() if not isinstance(c, CallEntry)})
    try:
        r = assemble(args.source, imports, crom=not args.no_crom, calls=calls)
    except AsmError as e:
        for msg in e.errors:
            print(msg, file=sys.stderr)
        return 1
    data = mcfile.pack_mc(r.mc)
    if (args.header or args.inc) and r.mc.bank != 1:
        print("uasm.py: --header and --inc are an overlay's", file=sys.stderr)
        return 1
    if args.calls and r.mc.bank != 0:
        print("uasm.py: --calls is bank 0's", file=sys.stderr)
        return 1
    try:
        headers = make_headers(r, data) if args.header or args.inc else None
    except ValueError as e:
        print(f"uasm.py: {e}", file=sys.stderr)
        return 1
    args.output.write_bytes(data)
    if args.listing:
        args.listing.write_text(r.listing)
    if args.sym:
        args.sym.write_text(write_symbols(r.symbols))
    if args.calls:
        args.calls.write_text(write_calls(r.calls, r.mc.revision))
    if args.header:
        args.header.write_text(headers[0])
    if args.inc:
        args.inc.write_text(headers[1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
