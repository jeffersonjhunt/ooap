"""ref.jobs: the job operations (JOB, `$20`), element by element in the card's order (AP7).

Every build runs a job as this does: its checks first, then its elements one at a time, in index order, each
element's result made by the scalar reference's own steps (`ref.exact`, with GW-BASIC's in MBF mode, and `ref.card`'s
transcendentals) and written to vector memory before the next element is read. So an element's bits are what the
card gives, a reduction's sum is the one its order makes, and a job whose result overlaps its operands reads what the
elements before it wrote. The rules are docs/ref.md's, "Jobs"; the interface is contracts/host.md's, "JOB".

    reply, regs = run(job, mode, regs, memory)

- job: JOB's 24 bytes, as the command ring holds them after the protocol's header (Job.pack makes them).
- mode: CONTROL's ROUND and SINGLE as they are when the job starts.
- regs: R0-R7 as Fractions, values of the mode's width (a register holds what a load in that mode gives).
- memory: {handle: bytearray}, each handle's bytes, a whole number of 8-byte slots. A handle the job names and
  memory lacks doesn't exist. A job that runs writes into it; one refused leaves it as it was.

It returns the REPLY (status, the elements done, the first exception's element) and R0-R7 after the job.
"""

import struct
from dataclasses import dataclass
from fractions import Fraction

from ref import card, gwtext
from ref import exact as x

# JOB's operations (contracts/host.md, "Job operations")
VCOPY, VFILL, VCONV = 0x01, 0x02, 0x03
VADD, VSUB, VMUL, VDIV, VSCALE, SAXPY, VLERP, VCLAMP = range(0x10, 0x18)
VFXMUL, VFXDIV, VFXRECIP = 0x18, 0x19, 0x1A
VSUM, VDOT, VMAX, VMIN, VGATHER = range(0x20, 0x25)
VSQRT, VSIN, VCOS, VEXP, VLN, VATAN2 = range(0x30, 0x36)
VPOLY = 0x40
MATMUL, MAT4 = 0x50, 0x51
FFTPASS, BITREV = 0x60, 0x61
FTOA, ATOF = 0x70, 0x71
SYNC = 0x7F
OVERLAY = range(0x80, 0xC0)

NAMES = {VCOPY: "vcopy", VFILL: "vfill", VCONV: "vconv", VADD: "vadd", VSUB: "vsub", VMUL: "vmul", VDIV: "vdiv",
         VSCALE: "vscale", SAXPY: "saxpy", VLERP: "vlerp", VCLAMP: "vclamp", VFXMUL: "vfxmul", VFXDIV: "vfxdiv",
         VFXRECIP: "vfxrecip", VSUM: "vsum", VDOT: "vdot", VMAX: "vmax", VMIN: "vmin", VGATHER: "vgather",
         VSQRT: "vsqrt", VSIN: "vsin", VCOS: "vcos", VEXP: "vexp", VLN: "vln", VATAN2: "vatan2", VPOLY: "vpoly",
         MATMUL: "matmul", MAT4: "mat4", FFTPASS: "fftpass", BITREV: "bitrev", FTOA: "ftoa", ATOF: "atof",
         SYNC: "sync"}

# FLAGS, the offsets' half bit, the REPLY
ACC, COMPLEX, PACKED = 0x02, 0x04, 0x10
OFF_HALF = 0x8000
JR_NONE = 0xFFFF
E_HANDLE, E_RANGE = 3, 13                          # the device protocol's (oo-2's hw/design.md)
E_OVF, E_UNF, E_DZ, E_OPERR, E_BADJOB, E_NOUCODE = range(0x40, 0x46)
EXCEPTIONS = ((x.OVF, E_OVF), (x.UNF, E_UNF), (x.DZ, E_DZ), (x.OPERR, E_OPERR))   # the class's order of bits
EXC = x.OVF | x.UNF | x.DZ | x.OPERR
TEXT_BYTES = 32                                    # TEXT's size: a job's FTOA and ATOF take as much vector memory


# What each operation takes: the operands it reads or writes, the registers from R[s] it uses (with COMPLEX, and
# with ACC), whether it takes COMPLEX and ACC, and whether FMT is its elements' format.
@dataclass(frozen=True)
class Shape:
    operands: str                  # of "ABD"
    regs: int = 0                  # R[s] .. R[s + regs - 1]
    complex: bool = False
    acc: bool = False
    fmt: bool = True               # FMT names its elements' format


SHAPES = {
    VCOPY: Shape("AD", complex=True, acc=True), VFILL: Shape("D", 1, complex=True),
    VCONV: Shape("AD", complex=True, acc=True, fmt=False),
    VADD: Shape("ABD", complex=True, acc=True), VSUB: Shape("ABD", complex=True, acc=True),
    VMUL: Shape("ABD", complex=True, acc=True), VDIV: Shape("ABD", acc=True),
    VSCALE: Shape("AD", 1, complex=True), SAXPY: Shape("ABD", 1, complex=True), VLERP: Shape("ABD", 1, complex=True),
    VCLAMP: Shape("AD", 2),
    VFXMUL: Shape("ABD", fmt=False), VFXDIV: Shape("ABD", fmt=False), VFXRECIP: Shape("AD", fmt=False),
    VSUM: Shape("A", 1, complex=True, acc=True), VDOT: Shape("AB", 1, complex=True, acc=True),
    VMAX: Shape("A", 2), VMIN: Shape("A", 2), VGATHER: Shape("ABD"),
    VSQRT: Shape("AD", acc=True), VSIN: Shape("AD", acc=True), VCOS: Shape("AD", acc=True),
    VEXP: Shape("AD", acc=True), VLN: Shape("AD", acc=True), VATAN2: Shape("ABD"),
    VPOLY: Shape("ABD", acc=True), MATMUL: Shape("ABD"), MAT4: Shape("ABD"),
    FFTPASS: Shape("ABD", complex=True), BITREV: Shape("AD", complex=True),
    FTOA: Shape("D", 1, fmt=False), ATOF: Shape("A", 1, fmt=False), SYNC: Shape("", fmt=False),
}
TRANS = {VSIN: x.FSIN, VCOS: x.FCOS, VEXP: x.FEXP, VLN: x.FLN}


class ModelError(Exception):
    """A record the model can't answer: a register value wider than the mode's, or text VAL's model lacks."""


@dataclass
class Job:
    """JOB's 24 bytes (contracts/host.md, "JOB"); +21 FMT came with AP7 (host 0.2)."""
    op: int
    flags: int = 0
    count: int = 1
    a: int = 0
    aoff: int = 0
    b: int = 0
    boff: int = 0
    d: int = 0
    doff: int = 0
    stra: int = 1
    strb: int = 1
    strd: int = 1
    scalar: int = 0
    param: int = 0
    fmt: int = x.MBF40
    reserved: int = 0              # +22-23

    def pack(self):
        return struct.pack("<BBHHHHHHHbbbBBBH", self.op, self.flags, self.count, self.a, self.aoff, self.b,
                           self.boff, self.d, self.doff, self.stra, self.strb, self.strd, self.scalar, self.param,
                           self.fmt, self.reserved)

    @classmethod
    def unpack(cls, data):
        return cls(*struct.unpack("<BBHHHHHHHbbbBBBH", bytes(data)))


@dataclass
class Reply:
    status: int
    done: int = 0
    first: int = JR_NONE

    def results(self):
        return struct.pack("<HH", self.done, self.first)


def log2_exact(n):
    """log2(n) when n is a power of 2, else None."""
    return n.bit_length() - 1 if n > 0 and n & (n - 1) == 0 else None


# --- The checks: before anything is written -------------------------------------------------------------------------

@dataclass
class Run:
    """An operand's elements: the handle, the first element's index (a slot, or with PACKED slot x 2 + half), the
    stride in elements, and an element's width in indices (2 for a pair, 4 for MAT4's vector)."""
    handle: int
    start: int
    stride: int
    width: int = 1

    def index(self, k, part=0):
        return self.start + k * self.stride * self.width + part


def _start(off, packed):
    return (off & 0x7FFF) * 2 + (off >> 15) if packed else off & 0x7FFF


def badjob(j):
    """True when JOB's arguments are E_BADJOB's (contracts/host.md, "JOB"; docs/ref.md, "Jobs")."""
    shape = SHAPES[j.op]
    packed, cplx, acc = j.flags & PACKED, j.flags & COMPLEX, j.flags & ACC
    if j.flags & ~(ACC | COMPLEX | PACKED) or j.reserved or j.count == 0:
        return True
    if (cplx and not shape.complex) or (acc and not shape.acc):
        return True
    regs = shape.regs or (1 if acc else 0)
    if cplx and (j.op in (VFILL, VSUM, VDOT) or acc):
        regs = 2                                    # a pair in R[s] and R[s+1]
    if regs and j.scalar + regs > 8:
        return True
    offs = {"A": j.aoff, "B": j.boff, "D": j.doff}
    if not packed and any(offs[o] & OFF_HALF for o in shape.operands):
        return True
    formats = [j.fmt] if shape.fmt else []
    if j.op == VCONV:
        formats = [j.param & 0x0F, j.param >> 4]
    if j.op == VGATHER:
        if j.param >> 4:
            return True
        formats.append(j.param & 0x0F)
    if any(f not in x.FORMAT_BYTES or (packed and x.FORMAT_BYTES[f] > 4) for f in formats):
        return True
    if j.op in (FFTPASS, BITREV):
        n = log2_exact(j.count)
        if n is None or (j.op == FFTPASS and (n == 0 or j.param >= n)):
            return True
    if j.op == MATMUL and not (1 <= j.stra and 1 <= j.strb):
        return True
    if j.op in (FTOA, ATOF) and j.count != 1:
        return True
    return False


def runs(j):
    """Each operand's Run and the elements it covers (first, count), as the range check sees them."""
    packed = bool(j.flags & PACKED)
    w = 2 if j.flags & COMPLEX or j.op == FFTPASS else 1
    unit = 4 if packed else 8
    text = TEXT_BYTES // unit
    a = Run(j.a, _start(j.aoff, packed), j.stra, w)
    b = Run(j.b, _start(j.boff, packed), j.strb, w)
    d = Run(j.d, _start(j.doff, packed), j.strd, w)
    out = {"A": (a, j.count), "B": (b, j.count), "D": (d, j.count)}
    if j.op == VATAN2:
        a.width = b.width = 1
        d.width = 2
    elif j.op == FFTPASS:
        out["B"] = (b, j.count // 2)
    elif j.op == VPOLY:
        out["B"] = (b, j.param + 1)
    elif j.op == VGATHER:
        out["B"] = (b, 1)
    elif j.op == MATMUL:
        m, n, p = j.count, j.stra, j.strb
        out = {"A": (Run(j.a, a.start, 1), m * n), "B": (Run(j.b, b.start, 1), n * p), "D": (Run(j.d, d.start, 1),
                                                                                           m * p)}
    elif j.op == MAT4:
        a.width = d.width = 4
        out["B"] = (Run(j.b, b.start, 1), 16)
    elif j.op in (FTOA, ATOF):
        out = {"A": (Run(j.a, a.start, 0, text), 1), "D": (Run(j.d, d.start, 0, text), 1)}
    return {o: out[o] for o in SHAPES[j.op].operands}


def check(j, memory):
    """The REPLY's status if the job is refused before it runs, else None."""
    if j.op in OVERLAY:
        return E_NOUCODE                            # the reference has no overlay loaded
    if j.op not in SHAPES or badjob(j):
        return E_BADJOB
    unit = 4 if j.flags & PACKED else 8
    operands = runs(j)
    if any(r.handle not in memory for r, _ in operands.values()):
        return E_HANDLE
    for r, n in operands.values():
        size = len(memory[r.handle]) // unit
        ends = (r.index(0), r.index(n - 1))
        if min(ends) < 0 or max(ends) + r.width > size:
            return E_RANGE
    return None


# --- Running it -----------------------------------------------------------------------------------------------------

class _Machine:
    """A running job: vector memory, the registers, and the mode taken at its start."""

    def __init__(self, j, mode, regs, memory):
        self.j, self.mode, self.r, self.mem = j, mode, list(regs), memory
        self.unit = 4 if j.flags & PACKED else 8
        self.first, self.status = JR_NONE, 0

    # an element's bytes, through the crossbar's rules: a load as FLD's, a store as FST's
    def _bytes(self, handle, index, n):
        o = index * self.unit
        return bytes(self.mem[handle][o:o + n])

    def load(self, fmt, run, k, part=0):
        data = self._bytes(run.handle, run.index(k, part), x.FORMAT_BYTES[fmt])
        return x.load(fmt, data + bytes(8), self.mode)

    def store(self, fmt, run, k, v, part=0):
        out, flags = x.store(fmt, v, self.mode)
        o = run.index(k, part) * self.unit
        self.mem[run.handle][o:o + x.FORMAT_BYTES[fmt]] = out[:x.FORMAT_BYTES[fmt]]
        return flags

    def load_fixed(self, run, k):
        return int.from_bytes(self._bytes(run.handle, run.index(k), 4), "little", signed=True)

    def store_fixed(self, run, k, n):
        o = run.index(k) * self.unit
        self.mem[run.handle][o:o + 4] = (n & 0xFFFFFFFF).to_bytes(4, "little")

    def note(self, element, flags):
        """An element's exceptions: the first one, and its class, are the REPLY's."""
        if self.first == JR_NONE and flags & EXC:
            self.first = element
            self.status = next(e for bit, e in EXCEPTIONS if flags & bit)

    # the scalar unit's arithmetic, in the job's mode
    def add(self, a, b):
        return x.fadd(a, b, self.mode)

    def sub(self, a, b):
        return x.fsub(a, b, self.mode)

    def mul(self, a, b):
        return x.fmul(a, b, self.mode)

    def div(self, a, b):
        return x.fdiv(a, b, self.mode)

    def cmul(self, a, b):
        """A complex product by four products and two sums: (ar br - ai bi, ar bi + ai br)."""
        (ar, ai), (br, bi) = a, b
        p1, f1 = self.mul(ar, br)
        p2, f2 = self.mul(ai, bi)
        p3, f3 = self.mul(ar, bi)
        p4, f4 = self.mul(ai, br)
        re, f5 = self.sub(p1, p2)
        im, f6 = self.add(p3, p4)
        return (re, im), f1 | f2 | f3 | f4 | f5 | f6


def run(job, mode, regs, memory):
    """Run JOB's 24 bytes in mode over memory and R0-R7: (Reply, R0-R7 after)."""
    j = Job.unpack(job)
    regs = [Fraction(v) for v in regs]
    if len(regs) != 8:
        raise ModelError("R0-R7: eight registers")
    bits = x.prec(mode)
    for v in regs:
        if v != x.round_bits(v, bits, "trunc"):
            raise ModelError(f"a register value wider than the mode's {bits} bits")
    status = check(j, memory)
    if status is not None:
        return Reply(status), regs
    m = _Machine(j, mode, regs, memory)
    _OPS[_family(j.op)](m, j, runs(j))
    return Reply(m.status, j.count, m.first), m.r


def _family(op):
    if op in (VCOPY, VCONV, VADD, VSUB, VMUL, VDIV, VSCALE, SAXPY, VLERP, VCLAMP, VFILL) or op in TRANS \
            or op == VSQRT:
        return "map"
    return op


# --- Element-wise operations: D = f(A, B, R[s]), one element at a time ------------------------------------------

def _map(m, j, ops):
    cplx, acc, s = bool(j.flags & COMPLEX), bool(j.flags & ACC), j.scalar
    parts = 2 if cplx else 1
    fin = j.param & 0x0F if j.op == VCONV else j.fmt
    fout = j.param >> 4 if j.op == VCONV else j.fmt
    a, b, d = (ops.get(o, (None, 0))[0] for o in "ABD")
    for k in range(j.count):
        f = 0

        def ld(run, part):
            nonlocal f
            v, fl = m.load(fin, run, k, part)
            f |= fl
            return v

        def op1(fn, *args):
            nonlocal f
            v, fl = fn(*args)
            f |= fl
            return v

        va = [ld(a, p) for p in range(parts)] if a else None
        vb = [ld(b, p) for p in range(parts)] if "B" in SHAPES[j.op].operands else None
        rs = m.r[s]
        if j.op in (VCOPY, VCONV):
            out = va
        elif j.op == VFILL:
            out = [m.r[s], m.r[s + 1]] if cplx else [rs]
        elif j.op == VADD:
            out = [op1(m.add, va[p], vb[p]) for p in range(parts)]
        elif j.op == VSUB:
            out = [op1(m.sub, va[p], vb[p]) for p in range(parts)]
        elif j.op == VMUL:
            out = list(op1(m.cmul, va, vb)) if cplx else [op1(m.mul, va[0], vb[0])]
        elif j.op == VDIV:
            out = [op1(m.div, va[0], vb[0])]
        elif j.op == VSCALE:
            out = [op1(m.mul, rs, va[p]) for p in range(parts)]
        elif j.op == SAXPY:
            out = [op1(m.add, op1(m.mul, rs, va[p]), vb[p]) for p in range(parts)]
        elif j.op == VLERP:
            out = [op1(m.add, va[p], op1(m.mul, rs, op1(m.sub, vb[p], va[p]))) for p in range(parts)]
        elif j.op == VCLAMP:
            v = va[0]
            out = [m.r[s] if v < m.r[s] else (m.r[s + 1] if v > m.r[s + 1] else v)]
        elif j.op == VSQRT:
            out = [op1(x.fsqrt, va[0], m.mode)]
        else:
            out = [op1(card.transcendental, TRANS[j.op], va[0], m.mode)]
        for p in range(parts):
            f |= m.store(fout, d, k, out[p], p)
        if acc:
            for p in range(parts):
                m.r[s + p] = op1(m.add, m.r[s + p], out[p])
        m.note(k, f)


# --- Fixed point: the spec's C definitions on 4-byte elements, no flags ---------------------------------------------

def _fixed(m, j, ops):
    a, d = ops["A"][0], ops["D"][0]
    for k in range(j.count):
        va = m.load_fixed(a, k)
        if j.op == VFXRECIP:
            r = x.fixed_recip(va)
        else:
            vb = m.load_fixed(ops["B"][0], k)
            r = (x.fixed_mul if j.op == VFXMUL else x.fixed_div)(va, vb)
        m.store_fixed(d, k, r)


# --- Reductions: into R[s], in element order -----------------------------------------------------------------------

def _reduce(m, j, ops):
    cplx, s = bool(j.flags & COMPLEX), j.scalar
    parts = 2 if cplx else 1
    a = ops["A"][0]
    acc = [m.r[s + p] if j.flags & ACC else Fraction(0) for p in range(parts)]
    for k in range(j.count):
        f = 0
        va = []
        for p in range(parts):
            v, fl = m.load(j.fmt, a, k, p)
            va.append(v)
            f |= fl
        if j.op == VDOT:
            vb = []
            for p in range(parts):
                v, fl = m.load(j.fmt, ops["B"][0], k, p)
                vb.append(v)
                f |= fl
            if cplx:
                term, fl = m.cmul(va, vb)
                f |= fl
            else:
                t, fl = m.mul(va[0], vb[0])
                term, f = [t], f | fl
        else:
            term = va
        for p in range(parts):
            acc[p], fl = m.add(acc[p], term[p])
            f |= fl
        m.note(k, f)
    for p in range(parts):
        m.r[s + p] = acc[p]


def _extreme(m, j, ops):
    a, s = ops["A"][0], j.scalar
    best, at = None, 0
    for k in range(j.count):
        v, f = m.load(j.fmt, a, k)
        if best is None or (v > best if j.op == VMAX else v < best):
            best, at = v, k
        m.note(k, f)
    m.r[s], m.r[s + 1] = best, Fraction(at)


# --- Gather, two-operand transcendentals, polynomials, matrices --------------------------------------------------------

def _gather(m, j, ops):
    a, b, d = ops["A"][0], ops["B"][0], ops["D"][0]
    size = len(m.mem[b.handle]) // m.unit
    for k in range(j.count):
        iv, f = m.load(j.param & 0x0F, a, k)
        i = int(iv)                                 # toward zero
        pos = b.index(i)
        if 0 <= pos < size:
            v, fl = m.load(j.fmt, Run(b.handle, pos, 0), 0)
            f |= fl
        else:
            v, f = Fraction(0), f | x.OPERR
        f |= m.store(j.fmt, d, k, v)
        m.note(k, f)


def _atan2(m, j, ops):
    a, b, d = ops["A"][0], ops["B"][0], ops["D"][0]
    for k in range(j.count):
        y, f1 = m.load(j.fmt, a, k)
        xv, f2 = m.load(j.fmt, b, k)
        ang, mag, f3 = card.transcendental(x.FATAN2, xv, m.mode, y)
        f = f1 | f2 | f3 | m.store(j.fmt, d, k, ang, 0) | m.store(j.fmt, d, k, mag, 1)
        m.note(k, f)


def _poly(m, j, ops):
    a, b, d, s = ops["A"][0], ops["B"][0], ops["D"][0], j.scalar
    for k in range(j.count):
        v, f = m.load(j.fmt, a, k)
        r, fl = m.load(j.fmt, b, 0)
        f |= fl
        for c in range(1, j.param + 1):
            r, fl = m.mul(r, v)
            f |= fl
            coef, fl2 = m.load(j.fmt, b, c)
            r, fl3 = m.add(r, coef)
            f |= fl2 | fl3
        f |= m.store(j.fmt, d, k, r)
        if j.flags & ACC:
            m.r[s], fl = m.add(m.r[s], r)
            f |= fl
        m.note(k, f)


def _dot(m, terms):
    """A sum of products from 0, in order: what MATMUL and MAT4 make each result element by."""
    acc, f = Fraction(0), 0
    for u, v in terms:
        p, f1 = m.mul(u, v)
        acc, f2 = m.add(acc, p)
        f |= f1 | f2
    return acc, f


def _matmul(m, j, ops):
    a, b, d = ops["A"][0], ops["B"][0], ops["D"][0]
    rows, n, p = j.count, j.stra, j.strb
    for i in range(rows):
        f = 0
        for c in range(p):
            terms = []
            for t in range(n):
                u, f1 = m.load(j.fmt, a, i * n + t)
                v, f2 = m.load(j.fmt, b, t * p + c)
                terms.append((u, v))
                f |= f1 | f2
            r, fl = _dot(m, terms)
            f |= fl | m.store(j.fmt, d, i * p + c, r)
        m.note(i, f)


def _mat4(m, j, ops):
    a, b, d = ops["A"][0], ops["B"][0], ops["D"][0]
    for k in range(j.count):
        f = 0
        vec = []
        for c in range(4):
            v, fl = m.load(j.fmt, a, k, c)
            vec.append(v)
            f |= fl
        out = []
        for r in range(4):
            terms = []
            for c in range(4):
                w, fl = m.load(j.fmt, b, 4 * r + c)
                terms.append((w, vec[c]))
                f |= fl
            v, fl = _dot(m, terms)
            out.append(v)
            f |= fl
        for r in range(4):
            f |= m.store(j.fmt, d, k, out[r], r)
        m.note(k, f)


# --- The FFT's pass and reorder ---------------------------------------------------------------------------------------

def _fftpass(m, j, ops):
    a, b, d = ops["A"][0], ops["B"][0], ops["D"][0]
    n, h = j.count, 1 << j.param
    step = n // (2 * h)

    def ld(run, k):
        f = 0
        out = []
        for p in range(2):
            v, fl = m.load(j.fmt, run, k, p)
            out.append(v)
            f |= fl
        return out, f

    for g in range(0, n, 2 * h):
        for t in range(h):
            i0, i1 = g + t, g + t + h
            x0, f0 = ld(a, i0)
            x1, f1 = ld(a, i1)
            w, fw = ld(b, t * step)
            prod, fp = m.cmul(x1, w)
            f = f0 | f1 | fw | fp
            y0 = []
            for p in range(2):
                v, fl = m.add(x0[p], prod[p])
                y0.append(v)
                f |= fl
            y1, g1 = [], 0
            for p in range(2):
                v, fl = m.sub(x0[p], prod[p])
                y1.append(v)
                g1 |= fl
            for p in range(2):
                f |= m.store(j.fmt, d, i0, y0[p], p)
            m.note(i0, f)
            for p in range(2):
                g1 |= m.store(j.fmt, d, i1, y1[p], p)
            m.note(i1, g1)


def _bitrev(m, j, ops):
    a, d = ops["A"][0], ops["D"][0]
    bits = log2_exact(j.count)
    parts = 2 if j.flags & COMPLEX else 1
    for k in range(j.count):
        r = int(format(k, f"0{bits}b")[::-1], 2) if bits else 0
        f = 0
        for p in range(parts):
            v, fl = m.load(j.fmt, a, k, p)
            f |= fl | m.store(j.fmt, d, r, v, p)
        m.note(k, f)


# --- Text in vector memory ------------------------------------------------------------------------------------------

def _ftoa(m, j, ops):
    d = ops["D"][0]
    v = m.r[j.scalar]
    t = (gwtext.str_single(v) if m.mode == x.SINGLE else x.ftoa(v, m.mode)).encode("ascii") + b"\0"
    o = d.index(0) * m.unit
    m.mem[d.handle][o:o + len(t)] = t


def _atof(m, j, ops):
    a = ops["A"][0]
    o = a.index(0) * m.unit
    raw = bytes(m.mem[a.handle][o:o + TEXT_BYTES]).split(b"\0")[0]
    try:
        s = raw.decode("ascii")
        v, f = gwtext.val_single(s) if m.mode == x.SINGLE else x.atof(s, m.mode)
    except (UnicodeDecodeError, gwtext.ModelError) as e:
        raise ModelError(str(e)) from e
    m.r[j.scalar] = v
    m.note(0, f)


_OPS = {"map": _map, VFXMUL: _fixed, VFXDIV: _fixed, VFXRECIP: _fixed, VSUM: _reduce, VDOT: _reduce,
        VMAX: _extreme, VMIN: _extreme, VGATHER: _gather, VATAN2: _atan2, VPOLY: _poly, MATMUL: _matmul,
        MAT4: _mat4, FFTPASS: _fftpass, BITREV: _bitrev, FTOA: _ftoa, ATOF: _atof, SYNC: lambda m, j, ops: None}
