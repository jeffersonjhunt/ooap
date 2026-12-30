"""ref.jobs: the job operations (JOB, `$20`), element by element in the card's order (AP7; host 0.4's 44-byte record
and typed integers, ooap issue 46).

Every build runs a job as this does: its checks first, then its elements one at a time, row by row and in index order
within a row, each element's result written to vector memory before the next element is read. On the MBF and IEEE
formats an element's result is made by the scalar reference's own steps (`ref.exact`, with GW-BASIC's in MBF mode,
and `ref.card`'s transcendentals); on INT8, INT16, INT32 and FIXED it is exact integer arithmetic, by contract (a)'s
"Integer arithmetic" (this module's "The integer rules"). So an element's bits are what the card gives, a float
reduction's sum is the one its order makes, and a job whose result overlaps its operands reads what the elements
before it wrote. The rules are docs/ref.md's, "Jobs"; the interface is contracts/host.md's, "JOB".

    reply, regs = run(job, mode, regs, memory)

- job: JOB's 44 bytes, as the command ring holds them after the protocol's header (Job.pack makes them).
- mode: CONTROL's ROUND and SINGLE as they are when the job starts.
- regs: R0-R7 as Fractions, values of the mode's width (a register holds what a load in that mode gives).
- memory: {handle: bytearray}, each handle's bytes, a whole number of 8-byte slots. A handle the job names and
  memory lacks doesn't exist. A job that runs writes into it; one refused leaves it as it was.

It returns the REPLY (status, the elements done, the first exception's element) and R0-R7 after the job.
"""

import math
import struct
from dataclasses import dataclass
from fractions import Fraction

from ref import card, gwtext
from ref import exact as x

# JOB's operations (contracts/host.md, "Job operations"); 0.4 renumbered VFXRECIP and dropped VFXMUL and VFXDIV
VCOPY, VFILL, VCONV = 0x01, 0x02, 0x03
VADD, VSUB, VMUL, VDIV, VSCALE, SAXPY, VLERP, VCLAMP = range(0x10, 0x18)
VFXRECIP = 0x18
VSUM, VDOT, VMAX, VMIN, VGATHER = range(0x20, 0x25)
VSQRT, VSIN, VCOS, VEXP, VLN, VATAN2 = range(0x30, 0x36)
VPOLY = 0x40
MATMUL, MAT4 = 0x50, 0x51
FFTPASS, BITREV = 0x60, 0x61
FTOA, ATOF = 0x70, 0x71
SYNC = 0x7F
OVERLAY = range(0x80, 0xC0)

NAMES = {VCOPY: "vcopy", VFILL: "vfill", VCONV: "vconv", VADD: "vadd", VSUB: "vsub", VMUL: "vmul", VDIV: "vdiv",
         VSCALE: "vscale", SAXPY: "saxpy", VLERP: "vlerp", VCLAMP: "vclamp", VFXRECIP: "vfxrecip", VSUM: "vsum",
         VDOT: "vdot", VMAX: "vmax", VMIN: "vmin", VGATHER: "vgather", VSQRT: "vsqrt", VSIN: "vsin", VCOS: "vcos",
         VEXP: "vexp", VLN: "vln", VATAN2: "vatan2", VPOLY: "vpoly", MATMUL: "matmul", MAT4: "mat4",
         FFTPASS: "fftpass", BITREV: "bitrev", FTOA: "ftoa", ATOF: "atof", SYNC: "sync"}

# FLAGS, WIDTHS, MODES (contracts/host.md, "JOB"), the REPLY
ACC, COMPLEX, SAT, UNSIGNED = 0x02, 0x04, 0x08, 0x10
FLAG_BITS = ACC | COMPLEX | SAT | UNSIGNED
W8, W4, W2, W1 = range(4)                          # a width's two bits: a slot, 4, 2 or 1 bytes
WIDTH_BYTES = (8, 4, 2, 1)
LINEAR, CIRCULAR, BITREVERSED = range(3)           # a mode's two bits; 3 is E_BADJOB
JOB_LEN = 44
MAX_ELEMENTS = 65535                               # COUNT x ROWS: the REPLY's 2-byte counts hold them (PROPOSED)
JR_NONE = 0xFFFF
E_HANDLE, E_RANGE = 3, 13                          # the device protocol's (oo-2's hw/design.md)
E_OVF, E_UNF, E_DZ, E_OPERR, E_BADJOB, E_NOUCODE = range(0x40, 0x46)
EXCEPTIONS = ((x.OVF, E_OVF), (x.UNF, E_UNF), (x.DZ, E_DZ), (x.OPERR, E_OPERR))   # the class's order of bits
EXC = x.OVF | x.UNF | x.DZ | x.OPERR
TEXT_BYTES = 32                                    # TEXT's size: a job's FTOA and ATOF take as much vector memory

INTS = (x.INT8, x.INT16, x.INT32)                  # UNSIGNED's formats
INTEGER = INTS + (x.FIXED,)                        # exact integer arithmetic's, and SAT's


def widths(a=W8, b=W8, d=W8):
    """WIDTHS's byte from each operand's width code."""
    return a | b << 2 | d << 4


def modes(a=LINEAR, b=LINEAR, d=LINEAR):
    """MODES's byte from each operand's mode."""
    return a | b << 2 | d << 4


# What each operation takes: the operands it reads or writes, the registers from R[s] it uses (with COMPLEX, and
# with ACC), whether it takes COMPLEX and ACC, whether FMT is its elements' format, and whether it is float alone.
@dataclass(frozen=True)
class Shape:
    operands: str                  # of "ABD"
    regs: int = 0                  # R[s] .. R[s + regs - 1]
    complex: bool = False
    acc: bool = False
    fmt: bool = True               # FMT names its elements' format
    floats: bool = False           # the integer formats are E_BADJOB: an operation with no integer rule


SHAPES = {
    VCOPY: Shape("AD", complex=True, acc=True), VFILL: Shape("D", 1, complex=True),
    VCONV: Shape("AD", complex=True, acc=True, fmt=False),
    VADD: Shape("ABD", complex=True, acc=True), VSUB: Shape("ABD", complex=True, acc=True),
    VMUL: Shape("ABD", complex=True, acc=True), VDIV: Shape("ABD", acc=True),
    VSCALE: Shape("AD", 1, complex=True), SAXPY: Shape("ABD", 1, complex=True), VLERP: Shape("ABD", 1, complex=True),
    VCLAMP: Shape("AD", 2), VFXRECIP: Shape("AD", fmt=False),
    VSUM: Shape("A", 1, complex=True, acc=True), VDOT: Shape("AB", 1, complex=True, acc=True),
    VMAX: Shape("A", 2), VMIN: Shape("A", 2), VGATHER: Shape("ABD"),
    VSQRT: Shape("AD", acc=True, floats=True), VSIN: Shape("AD", acc=True, floats=True),
    VCOS: Shape("AD", acc=True, floats=True), VEXP: Shape("AD", acc=True, floats=True),
    VLN: Shape("AD", acc=True, floats=True), VATAN2: Shape("ABD", floats=True),
    VPOLY: Shape("ABD", acc=True, floats=True), MATMUL: Shape("ABD"), MAT4: Shape("ABD"),
    FFTPASS: Shape("ABD", complex=True, floats=True), BITREV: Shape("AD", complex=True),
    FTOA: Shape("D", 1, fmt=False), ATOF: Shape("A", 1, fmt=False), SYNC: Shape("", fmt=False),
}
TRANS = {VSIN: x.FSIN, VCOS: x.FCOS, VEXP: x.FEXP, VLN: x.FLN}
WHOLE_PARAM = (MATMUL, VPOLY)                      # PARAM is all 16 bits: no bit-reversed operand
BITREV_NO_B = (VGATHER, FFTPASS, MAT4)             # B's run isn't COUNT elements: no bit-reversed B (R57-1)
INT_MULTIPLY = (VMUL, VSCALE, SAXPY, VLERP, VDOT)  # PARAM's low byte the product's shift, on the integer formats
INT_NO_COMPLEX = (VMUL, VDOT)                      # a complex product has no integer rule here


class ModelError(Exception):
    """A record the model can't answer: a register value wider than the mode's, or text VAL's model lacks."""


@dataclass
class Job:
    """JOB's 44 bytes (contracts/host.md, "JOB", host 0.4). Each operand: its handle, its first element (in
    elements), its stride (elements, signed) and its row pitch (elements, signed)."""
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
    widths: int = 0
    modes: int = 0
    rows: int = 0
    apitch: int = 0
    bpitch: int = 0
    dpitch: int = 0
    reserved: int = 0              # +42-43

    def operand(self, o):
        """(handle, first, stride, pitch) of operand o, one of "ABD"."""
        k = o.lower()
        return getattr(self, k), getattr(self, k + "off"), getattr(self, "str" + k), getattr(self, k + "pitch")

    def width(self, o):
        return WIDTH_BYTES[self.widths >> 2 * "ABD".index(o) & 3]

    def mode(self, o):
        return self.modes >> 2 * "ABD".index(o) & 3

    def pack(self):
        out = struct.pack("<BBBBHHBBH", self.op, self.flags, self.widths, self.fmt, self.count, self.rows,
                          self.scalar, self.modes, self.param)
        for o in "ABD":
            h, off, stride, pitch = self.operand(o)
            out += struct.pack("<H", h) + (off & 0xFFFFFF).to_bytes(3, "little") + struct.pack("<h", stride) \
                + (pitch & 0xFFFFFF).to_bytes(3, "little")
        return out + struct.pack("<H", self.reserved)

    @classmethod
    def unpack(cls, data):
        data = bytes(data)
        if len(data) != JOB_LEN:
            raise ModelError(f"JOB is {JOB_LEN} bytes, not {len(data)}")
        op, flags, w, fmt, count, rows, scalar, m, param = struct.unpack_from("<BBBBHHBBH", data, 0)
        ops = []
        for k in range(3):
            at = 12 + 10 * k
            h = struct.unpack_from("<H", data, at)[0]
            off = int.from_bytes(data[at + 2:at + 5], "little")
            stride = struct.unpack_from("<h", data, at + 5)[0]
            pitch = int.from_bytes(data[at + 7:at + 10], "little", signed=True)
            ops.append((h, off, stride, pitch))
        (a, aoff, stra, ap), (b, boff, strb, bp), (d, doff, strd, dp) = ops
        return cls(op, flags, count, a, aoff, b, boff, d, doff, stra, strb, strd, scalar, param, fmt, w, m, rows,
                   ap, bp, dp, struct.unpack_from("<H", data, 42)[0])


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


def reverse_bits(k, bits):
    """k with its low `bits` bits reversed, the bits above them as they are."""
    if not bits:
        return k
    low = k & ((1 << bits) - 1)
    return (k >> bits << bits) | int(format(low, f"0{bits}b")[::-1], 2)


# --- The integer rules (contracts/host.md, "Integer arithmetic"; ref.lanes runs the same rules a slot at a time) ---

def int_range(fmt, unsigned=False):
    """An integer format's range: two's complement, or unsigned with UNSIGNED (INT8, INT16, INT32; FIXED is signed)."""
    n = 8 * x.FORMAT_BYTES[fmt]
    if unsigned and fmt in INTS:
        return 0, (1 << n) - 1
    return -(1 << n - 1), (1 << n - 1) - 1


def fit_int(n, fmt, unsigned=False, sat=False):
    """An exact result held to the format: wrapped (its low bits, as C), or with SAT clamped with OVF. (value,
    flags)."""
    lo, hi = int_range(fmt, unsigned)
    if lo <= n <= hi:
        return n, 0
    if sat:
        return (lo if n < lo else hi), x.OVF
    bits = 8 * x.FORMAT_BYTES[fmt]
    n &= (1 << bits) - 1
    return (n - (1 << bits) if n > hi else n), 0


def scale_product(p, fmt, param=0):
    """A product's exact scaling: FIXED's FixedMul shift of 16; otherwise PARAM's low 5 bits, an arithmetic shift
    right, rounded half up first with PARAM's bit 5."""
    if fmt == x.FIXED:
        return p >> 16
    sh = param & 0x1F
    if sh:
        if param & 0x20:
            p += 1 << (sh - 1)
        p >>= sh
    return p


def int_mul(a, b, fmt, unsigned=False, sat=False, param=0):
    """VMUL's element: the product scaled, then wrapped or saturated once (on FIXED, FixedMul)."""
    return fit_int(scale_product(a * b, fmt, param), fmt, unsigned, sat)


def int_div(a, b, fmt, unsigned=False, sat=False):
    """VDIV's element: truncated toward zero; by 0 the largest or smallest by a's sign (0 for 0) with DZ; the most
    negative / -1 wraps to itself, or with SAT gives the largest with OVF. FIXED is FixedDiv (D1)."""
    if fmt == x.FIXED:
        return x.fixed_div(a, b)
    lo, hi = int_range(fmt, unsigned)
    if b == 0:
        return (hi if a > 0 else lo if a < 0 else 0), x.DZ
    return fit_int(x._cdiv(a, b), fmt, unsigned, sat)


def raw_int(fmt, data, unsigned=False):
    """An integer element's bits as its integer (FIXED's in 1/65,536ths)."""
    return int.from_bytes(bytes(data)[:x.FORMAT_BYTES[fmt]], "little", signed=not (unsigned and fmt in INTS))


def int_bytes(fmt, n):
    return (n & ((1 << 8 * x.FORMAT_BYTES[fmt]) - 1)).to_bytes(x.FORMAT_BYTES[fmt], "little")


def int_value(fmt, n):
    """An integer element's value: FIXED's raw over 65,536."""
    return Fraction(n, 65536) if fmt == x.FIXED else Fraction(n)


def to_int(v, fmt, unsigned=False):
    """A register's value as an integer job reads it: as FST stores it, truncated toward zero, and saturated to the
    format's range (unsigned with UNSIGNED) with OPERR. (raw, flags)."""
    n = math.trunc(v * 65536 if fmt == x.FIXED else v)
    lo, hi = int_range(fmt, unsigned)
    if n < lo or n > hi:
        return (lo if n < lo else hi), x.OPERR
    return n, 0


def from_int(n, fmt, mode):
    """An integer result into a register, as FLD loads it: exact in 32 bits, rounded to 24 under SINGLE. (value,
    flags)."""
    return x.fit(int_value(fmt, n), x.prec(mode), x.conversion_rule(mode))


# --- The checks: before anything is written -------------------------------------------------------------------------

@dataclass
class Unit:
    """An address unit as a job sets it: an operand's handle, its first element, stride and pitch, its elements'
    width in bytes, its mode (and a bit-reversed unit's bits), and an element's width in indices (2 for a pair, 4
    for MAT4's vector). size is its handle's elements."""
    handle: int
    start: int
    stride: int
    pitch: int = 0
    width: int = 8
    mode: int = LINEAR
    bits: int = 0
    w: int = 1
    size: int = 0

    def index(self, row, k, part=0):
        """Element k of row `row` (a pair's or a vector's `part`): the row's start plus k by the stride, k bit-
        reversed in a bit-reversed unit, taken modulo the handle in a circular one."""
        if self.mode == BITREVERSED:
            k = reverse_bits(k, self.bits)
        i = self.start + row * self.pitch + k * self.stride * self.w + part
        return i % self.size if self.mode == CIRCULAR and self.size else i

    def linear(self, row, k):
        return self.start + row * self.pitch + k * self.stride * self.w


def element_formats(j):
    """{operand: the format its elements hold}, for the operands the operation uses."""
    shape = SHAPES[j.op]
    f = {o: j.fmt for o in shape.operands}
    if j.op == VCONV:
        f.update(A=j.param & 0x0F, D=j.param >> 4 & 0x0F)
    elif j.op == VGATHER:
        f["A"] = j.param & 0x0F
    elif j.op == VFXRECIP:
        f = {"A": x.FIXED, "D": x.FIXED}
    elif not shape.fmt:
        f = {}
    return f


def is_integer(j):
    """The job's arithmetic is the integer rules': FMT names its elements' format and that is an integer one. (VCONV
    takes each format's rule as it converts.)"""
    return SHAPES[j.op].fmt and j.fmt in INTEGER


def bitrev_bits(j):
    return j.param >> 8 & 0xFF


def badjob(j):
    """True when JOB's arguments are E_BADJOB's (contracts/host.md, "JOB"; docs/ref.md, "Jobs")."""
    shape = SHAPES[j.op]
    cplx, acc, sat, uns = (bool(j.flags & f) for f in (COMPLEX, ACC, SAT, UNSIGNED))
    if j.flags & ~FLAG_BITS or j.widths >> 6 or j.modes >> 6 or j.reserved or j.count == 0:
        return True
    if j.count * max(j.rows, 1) > MAX_ELEMENTS:
        return True
    used = shape.operands
    if any(j.mode(o) == 3 for o in used):
        return True
    fmts = element_formats(j)
    if any(f not in x.FORMAT_BYTES or x.FORMAT_BYTES[f] > j.width(o) for o, f in fmts.items()):
        return True
    integer = is_integer(j)
    if (cplx and not shape.complex) or (cplx and integer and j.op in INT_NO_COMPLEX):
        return True
    if acc and not (shape.acc or (j.op == SAXPY and integer)):
        return True
    if integer and shape.floats:
        return True
    vals = set(fmts.values())
    if (sat and not vals & set(INTEGER)) or (uns and not vals & set(INTS)):
        return True
    regs = shape.regs or (1 if acc else 0)
    if cplx and (j.op in (VFILL, VSUM, VDOT) or (acc and j.op != SAXPY)):
        regs = 2                                    # a pair in R[s] and R[s+1]
    if regs and j.scalar + regs > 8:
        return True
    # PARAM's high byte: a bit-reversed unit's bits where MODES names one, else 0, but where PARAM is all 16 bits
    rev = [o for o in used if j.mode(o) == BITREVERSED]
    if rev:
        b = bitrev_bits(j)
        if j.op in WHOLE_PARAM or j.op in (FTOA, ATOF) or (j.op in BITREV_NO_B and "B" in rev):
            return True
        if not 1 <= b <= 20 or j.count % (1 << b):
            return True
    elif j.op not in WHOLE_PARAM and j.param >> 8:
        return True
    low = j.param & 0xFF
    if integer and j.op in INT_MULTIPLY and (low if j.fmt == x.FIXED else low >> 6):
        return True
    if j.op == VGATHER and low >> 4:
        return True
    if j.op in (FFTPASS, BITREV):
        n = log2_exact(j.count)
        if n is None or (j.op == FFTPASS and (n == 0 or low >= n)):
            return True
    if j.op == MATMUL and j.param == 0:
        return True
    if j.op in (FTOA, ATOF) and (j.count != 1 or j.rows > 1 or any(j.mode(o) for o in used)):
        return True
    return False


def units(j, memory=None):
    """Each operand's Unit and the part of it the range check covers: {operand: (unit, rows, elements a row)}. With
    memory, each unit's size is its handle's elements."""
    shape = SHAPES[j.op]
    rows = max(j.rows, 1)
    w = 2 if j.flags & COMPLEX or j.op == FFTPASS else 1
    out = {}
    for o in shape.operands:
        h, off, stride, pitch = j.operand(o)
        u = Unit(h, off, stride, pitch, j.width(o), j.mode(o), bitrev_bits(j), w)
        if memory is not None and h in memory:
            u.size = len(memory[h]) // u.width
        out[o] = [u, rows, j.count]
    if j.op == VATAN2:
        out["A"][0].w = out["B"][0].w = 1
        out["D"][0].w = 2
    elif j.op == FFTPASS:
        out["B"][2] = j.count // 2
    elif j.op == VPOLY:
        out["B"][2] = j.param + 1
    elif j.op == VGATHER:
        out["B"][2] = 1                             # each lookup is checked as it is made
    elif j.op == MATMUL:                            # A m x n, B n x p, D m x p: ROWS m, PARAM n, COUNT p
        m, n, p = rows, j.param, j.count
        out["A"][1:] = [m, n]
        out["B"][1:] = [n, p]
        out["D"][1:] = [m, p]
    elif j.op == MAT4:
        out["A"][0].w = out["D"][0].w = 4
        out["B"][0].w = 1
        out["B"][2] = 16
    return {o: tuple(v) for o, v in out.items()}


def check(j, memory):
    """The REPLY's status if the job is refused before it runs, else None."""
    if j.op in OVERLAY:
        return E_NOUCODE                            # the reference has no overlay loaded
    if j.op not in SHAPES or badjob(j):
        return E_BADJOB
    ops = units(j, memory)
    if any(u.handle not in memory for u, _, _ in ops.values()):
        return E_HANDLE
    for u, rows, n in ops.values():
        if j.op in (FTOA, ATOF):
            if u.start * u.width + TEXT_BYTES > len(memory[u.handle]):
                return E_RANGE
            continue
        if u.mode == CIRCULAR:
            if u.size == 0:
                return E_RANGE
            continue                                # it never runs past its handle
        ends = [u.linear(r, k) for r in (0, rows - 1) for k in (0, n - 1)]
        if min(ends) < 0 or max(ends) + u.w > u.size:
            return E_RANGE
    return None


# --- Running it -----------------------------------------------------------------------------------------------------

class _Machine:
    """A running job: vector memory, the registers, the mode taken at its start, and its integer flags."""

    def __init__(self, j, mode, regs, memory):
        self.j, self.mode, self.r, self.mem = j, mode, list(regs), memory
        self.first, self.status = JR_NONE, 0
        self.uns, self.sat = bool(j.flags & UNSIGNED), bool(j.flags & SAT)

    def raw(self, u, i, n):
        o = i * u.width
        return bytes(self.mem[u.handle][o:o + n])

    def put(self, u, i, data):
        o = i * u.width
        self.mem[u.handle][o:o + len(data)] = data

    # an element through the crossbar's rules: a float load as FLD's, a store as FST's; an integer's bits exact
    def load(self, fmt, u, row, k, part=0):
        data = self.raw(u, u.index(row, k, part), x.FORMAT_BYTES[fmt])
        return x.load(fmt, data + bytes(8), self.mode)

    def store(self, fmt, u, row, k, v, part=0):
        out, flags = x.store(fmt, v, self.mode)
        self.put(u, u.index(row, k, part), out[:x.FORMAT_BYTES[fmt]])
        return flags

    def iload(self, fmt, u, row, k, part=0):
        return raw_int(fmt, self.raw(u, u.index(row, k, part), x.FORMAT_BYTES[fmt]), self.uns)

    def istore(self, fmt, u, row, k, n, part=0):
        self.put(u, u.index(row, k, part), int_bytes(fmt, n))

    def ireg(self, s, fmt):
        return to_int(self.r[s], fmt, self.uns)

    def note(self, element, flags):
        """An element's exceptions: the first one, and its class, are the REPLY's."""
        if self.first == JR_NONE and flags & EXC:
            self.first = element
            self.status = next(e for bit, e in EXCEPTIONS if flags & bit)

    def last(self):
        """The job's last element, where an exception of a sum's one rounding at the end is noted."""
        return self.j.count * max(self.j.rows, 1) - 1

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

    def elements(self):
        """(row, k, the element's number across rows), in the card's order."""
        j = self.j
        for r in range(max(j.rows, 1)):
            for k in range(j.count):
                yield r, k, r * j.count + k


def run(job, mode, regs, memory):
    """Run JOB's 44 bytes in mode over memory and R0-R7: (Reply, R0-R7 after)."""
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
    ops = {o: u for o, (u, _, _) in units(j, memory).items()}
    m = _Machine(j, mode, regs, memory)
    if is_integer(j) and j.op in _INT_OPS:
        _INT_OPS[j.op](m, j, ops)
    else:
        _OPS[_family(j.op)](m, j, ops)
    return Reply(m.status, j.count * max(j.rows, 1), m.first), m.r


def _family(op):
    if op in (VCOPY, VADD, VSUB, VMUL, VDIV, VSCALE, SAXPY, VLERP, VCLAMP, VFILL) or op in TRANS or op == VSQRT:
        return "map"
    return op


# --- Element-wise operations on the float formats: D = f(A, B, R[s]), one element at a time -------------------------

def _map(m, j, ops):
    cplx, acc, s = bool(j.flags & COMPLEX), bool(j.flags & ACC), j.scalar
    parts = 2 if cplx else 1
    a, b, d = (ops.get(o) for o in "ABD")
    for r, k, e in m.elements():
        f = 0

        def ld(u, part):
            nonlocal f
            v, fl = m.load(j.fmt, u, r, k, part)
            f |= fl
            return v

        def op1(fn, *args):
            nonlocal f
            v, fl = fn(*args)
            f |= fl
            return v

        va = [ld(a, p) for p in range(parts)] if a else None
        vb = [ld(b, p) for p in range(parts)] if b else None
        rs = m.r[s]
        if j.op == VCOPY:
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
            f |= m.store(j.fmt, d, r, k, out[p], p)
        if acc:
            for p in range(parts):
                m.r[s + p] = op1(m.add, m.r[s + p], out[p])
        m.note(e, f)


# --- VCONV: a load in one format and a store in another, each by its format's rules ---------------------------------

def _conv(m, j, ops):
    """D = A, loaded in PARAM's low nibble's format and stored in its high nibble's: between the floats as FLD loads
    and FST stores; from an integer to a float as FLD loads; from a float to an integer as FST stores (truncated,
    saturated with OPERR, unsigned with UNSIGNED); between the integer formats and FIXED by value, truncated toward
    zero, a narrowing wrapped or with SAT saturated with OVF. ACC adds each result, as stored, into R[s]."""
    fin, fout = j.param & 0x0F, j.param >> 4 & 0x0F
    cplx, acc, s = bool(j.flags & COMPLEX), bool(j.flags & ACC), j.scalar
    parts = 2 if cplx else 1
    a, d = ops["A"], ops["D"]
    sums = [0] * parts
    for r, k, e in m.elements():
        f = 0
        for p in range(parts):
            if fin in INTEGER:
                v = int_value(fin, m.iload(fin, a, r, k, p))
                if fout not in INTEGER:
                    v, fl = x.fit(v, x.prec(m.mode), x.conversion_rule(m.mode))
                    f |= fl
            else:
                v, fl = m.load(fin, a, r, k, p)
                f |= fl
            if fout in INTEGER:
                if fin in INTEGER:
                    n, fl = fit_int(math.trunc(v * 65536 if fout == x.FIXED else v), fout, m.uns, m.sat)
                else:
                    n, fl = to_int(v, fout, m.uns)
                f |= fl
                m.istore(fout, d, r, k, n, p)
                if acc:
                    sums[p] += n
            else:
                f |= m.store(fout, d, r, k, v, p)
                if acc:
                    m.r[s + p], fl = m.add(m.r[s + p], v)
                    f |= fl
        m.note(e, f)
    if acc and fout in INTEGER:
        _int_acc_end(m, j, fout, sums)


def _int_acc_end(m, j, fmt, sums):
    """ACC on the integer formats: the results summed exactly from R[s], wrapped or saturated once at the end, into
    R[s] (and im into R[s+1]) as FLD loads; the end's flags are the last element's."""
    f = 0
    for p, total in enumerate(sums):
        start, fl = to_int(m.r[j.scalar + p], fmt, m.uns)
        n, fl2 = fit_int(start + total, fmt, m.uns, m.sat)
        m.r[j.scalar + p], fl3 = from_int(n, fmt, m.mode)
        f |= fl | fl2 | fl3
    m.note(m.last(), f)


# --- Element-wise operations on the integer formats (contracts/host.md, "Integer arithmetic") ----------------------

def _imap(m, j, ops):
    fmt, uns, sat, param = j.fmt, m.uns, m.sat, j.param
    cplx, acc, s = bool(j.flags & COMPLEX), bool(j.flags & ACC), j.scalar
    parts = 2 if cplx else 1
    a, b, d = (ops.get(o) for o in "ABD")
    sums = [0] * parts
    for r, k, e in m.elements():
        f = 0
        for p in range(parts):
            va = m.iload(fmt, a, r, k, p) if a else None
            vb = m.iload(fmt, b, r, k, p) if b else None
            fl = 0
            if j.op in (VFILL, VSCALE, SAXPY, VLERP, VCLAMP):
                rs, fl = m.ireg(s + p if j.op == VFILL else s, fmt)
            if j.op == VCOPY:
                n = va
            elif j.op == VFILL:
                n = rs
            elif j.op == VADD:
                n, fl = fit_int(va + vb, fmt, uns, sat)
            elif j.op == VSUB:
                n, fl = fit_int(va - vb, fmt, uns, sat)
            elif j.op == VMUL:
                n, fl = int_mul(va, vb, fmt, uns, sat, param)
            elif j.op == VDIV:
                n, fl = int_div(va, vb, fmt, uns, sat)
            elif j.op == VSCALE:
                n, fl2 = int_mul(rs, va, fmt, uns, sat, param)
                fl |= fl2
            elif j.op == SAXPY:
                if acc:                             # one multiply-accumulate: B the accumulator, one rounding
                    n, fl2 = fit_int(scale_product(rs * va, fmt, param) + vb, fmt, uns, sat)
                else:                               # the multiply's rounding, then the add's
                    t, fl2 = int_mul(rs, va, fmt, uns, sat, param)
                    n, fl3 = fit_int(t + vb, fmt, uns, sat)
                    fl2 |= fl3
                fl |= fl2
            elif j.op == VLERP:                     # fused: B - A and the product exact, one rounding
                n, fl2 = fit_int(va + scale_product(rs * (vb - va), fmt, param), fmt, uns, sat)
                fl |= fl2
            else:                                   # VCLAMP
                hi, fl2 = m.ireg(s + 1, fmt)
                n = rs if va < rs else (hi if va > hi else va)
                fl |= fl2
            f |= fl
            m.istore(fmt, d, r, k, n, p)
            if acc and j.op != SAXPY:
                sums[p] += n
        m.note(e, f)
    if acc and j.op != SAXPY:
        _int_acc_end(m, j, fmt, sums)


# --- Reductions: into R[s], in element order -----------------------------------------------------------------------

def _reduce(m, j, ops):
    cplx, s = bool(j.flags & COMPLEX), j.scalar
    parts = 2 if cplx else 1
    a = ops["A"]
    acc = [m.r[s + p] if j.flags & ACC else Fraction(0) for p in range(parts)]
    for r, k, e in m.elements():
        f = 0
        va = []
        for p in range(parts):
            v, fl = m.load(j.fmt, a, r, k, p)
            va.append(v)
            f |= fl
        if j.op == VDOT:
            vb = []
            for p in range(parts):
                v, fl = m.load(j.fmt, ops["B"], r, k, p)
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
        m.note(e, f)
    for p in range(parts):
        m.r[s + p] = acc[p]


def _ireduce(m, j, ops):
    """VSUM and VDOT on the integer formats: the sum exact, in an accumulator with 16 guard bits (Python's ints hold
    it exactly: 65,535 elements never pass them); VDOT's products FIXED's FixedMul shift each, or summed whole and
    then shifted by PARAM; with ACC R[s] added after the shift; then wrapped or saturated once, into R[s]."""
    cplx, s, fmt = bool(j.flags & COMPLEX), j.scalar, j.fmt
    parts = 2 if cplx else 1
    a = ops["A"]
    total = [0] * parts
    for r, k, e in m.elements():
        for p in range(parts):
            va = m.iload(fmt, a, r, k, p)
            if j.op == VDOT:
                vb = m.iload(fmt, ops["B"], r, k, p)
                total[p] += (va * vb) >> 16 if fmt == x.FIXED else va * vb
            else:
                total[p] += va
    f = 0
    for p in range(parts):
        t = scale_product(total[p], x.INT32, j.param) if j.op == VDOT and fmt != x.FIXED else total[p]
        if j.flags & ACC:
            start, fl = to_int(m.r[s + p], fmt, m.uns)
            t, f = t + start, f | fl
        n, fl = fit_int(t, fmt, m.uns, m.sat)
        m.r[s + p], fl2 = from_int(n, fmt, m.mode)
        f |= fl | fl2
    m.note(m.last(), f)


def _extreme(m, j, ops):
    a, s = ops["A"], j.scalar
    integer = is_integer(j)
    best, at = None, 0
    for r, k, e in m.elements():
        if integer:
            v, f = m.iload(j.fmt, a, r, k), 0
        else:
            v, f = m.load(j.fmt, a, r, k)
        if best is None or (v > best if j.op == VMAX else v < best):
            best, at = v, e
        m.note(e, f)
    if integer:
        best, f = from_int(best, j.fmt, m.mode)
        m.note(m.last(), f)
    m.r[s], m.r[s + 1] = best, Fraction(at)


# --- Fixed point: FixedRecip on 4-byte FIXED elements, no flags -----------------------------------------------------

def _recip(m, j, ops):
    a, d = ops["A"], ops["D"]
    for r, k, e in m.elements():
        m.istore(x.FIXED, d, r, k, x.fixed_recip(raw_int(x.FIXED, m.raw(a, a.index(r, k), 4))))


# --- Gather, two-operand transcendentals, polynomials, matrices --------------------------------------------------------

def _gather(m, j, ops):
    """D = B's element i (B's first plus i by its stride, in the row), i the index at A in PARAM's low nibble's
    format, truncated toward 0; an i outside B's handle gives the format's 0 and OPERR. An integer table's element
    is copied exactly."""
    a, b, d = ops["A"], ops["B"], ops["D"]
    fi = j.param & 0x0F
    for r, k, e in m.elements():
        if fi in INTEGER:
            iv, f = int_value(fi, m.iload(fi, a, r, k)), 0
        else:
            iv, f = m.load(fi, a, r, k)
        i = int(iv)                                 # toward zero
        pos = b.index(r, i)
        inside = 0 <= pos < b.size
        if j.fmt in INTEGER:
            m.istore(j.fmt, d, r, k, m.iload(j.fmt, b, r, i) if inside else 0)
            f |= 0 if inside else x.OPERR
        else:
            if inside:
                v, fl = m.load(j.fmt, b, r, i)
                f |= fl
            else:
                v, f = Fraction(0), f | x.OPERR
            f |= m.store(j.fmt, d, r, k, v)
        m.note(e, f)


def _atan2(m, j, ops):
    a, b, d = ops["A"], ops["B"], ops["D"]
    for r, k, e in m.elements():
        y, f1 = m.load(j.fmt, a, r, k)
        xv, f2 = m.load(j.fmt, b, r, k)
        ang, mag, f3 = card.transcendental(x.FATAN2, xv, m.mode, y)
        f = f1 | f2 | f3 | m.store(j.fmt, d, r, k, ang, 0) | m.store(j.fmt, d, r, k, mag, 1)
        m.note(e, f)


def _poly(m, j, ops):
    a, b, d, s = ops["A"], ops["B"], ops["D"], j.scalar
    for r, k, e in m.elements():
        v, f = m.load(j.fmt, a, r, k)
        res, fl = m.load(j.fmt, b, r, 0)
        f |= fl
        for c in range(1, j.param + 1):
            res, fl = m.mul(res, v)
            f |= fl
            coef, fl2 = m.load(j.fmt, b, r, c)
            res, fl3 = m.add(res, coef)
            f |= fl2 | fl3
        f |= m.store(j.fmt, d, r, k, res)
        if j.flags & ACC:
            m.r[s], fl = m.add(m.r[s], res)
            f |= fl
        m.note(e, f)


def _dot(m, terms):
    """A sum of products from 0, in order: what MATMUL and MAT4 make each result element by."""
    acc, f = Fraction(0), 0
    for u, v in terms:
        p, f1 = m.mul(u, v)
        acc, f2 = m.add(acc, p)
        f |= f1 | f2
    return acc, f


def _idot(m, terms):
    """MATMUL's and MAT4's sum on the integer formats: exact (FIXED's products each FixedMul's), wrapped or
    saturated once."""
    fmt = m.j.fmt
    t = sum((u * v) >> 16 if fmt == x.FIXED else u * v for u, v in terms)
    return fit_int(t, fmt, m.uns, m.sat)


def _matmul(m, j, ops):
    """D (m x p) = A (m x n) x B (n x p): ROWS m, PARAM n, COUNT p; each matrix's row i its unit's row i (each its
    own stride and pitch); results in row order, then column order; an element of the REPLY is D's."""
    a, b, d = ops["A"], ops["B"], ops["D"]
    rows, n, p = max(j.rows, 1), j.param, j.count
    integer = is_integer(j)
    for i in range(rows):
        for c in range(p):
            f = 0
            terms = []
            for t in range(n):
                if integer:
                    terms.append((m.iload(j.fmt, a, i, t), m.iload(j.fmt, b, t, c)))
                else:
                    u, f1 = m.load(j.fmt, a, i, t)
                    v, f2 = m.load(j.fmt, b, t, c)
                    terms.append((u, v))
                    f |= f1 | f2
            if integer:
                res, fl = _idot(m, terms)
                m.istore(j.fmt, d, i, c, res)
                f |= fl
            else:
                res, fl = _dot(m, terms)
                f |= fl | m.store(j.fmt, d, i, c, res)
            m.note(i * p + c, f)


def _mat4(m, j, ops):
    a, b, d = ops["A"], ops["B"], ops["D"]
    integer = is_integer(j)
    for r, k, e in m.elements():
        f = 0
        if integer:
            vec = [m.iload(j.fmt, a, r, k, c) for c in range(4)]
        else:
            vec = []
            for c in range(4):
                v, fl = m.load(j.fmt, a, r, k, c)
                vec.append(v)
                f |= fl
        out = []
        for row in range(4):
            if integer:
                v, fl = _idot(m, [(m.iload(j.fmt, b, r, 4 * row + c), vec[c]) for c in range(4)])
            else:
                terms = []
                for c in range(4):
                    w, fl = m.load(j.fmt, b, r, 4 * row + c)
                    terms.append((w, vec[c]))
                    f |= fl
                v, fl = _dot(m, terms)
            out.append(v)
            f |= fl
        for row in range(4):
            if integer:
                m.istore(j.fmt, d, r, k, out[row], row)
            else:
                f |= m.store(j.fmt, d, r, k, out[row], row)
        m.note(e, f)


# --- The FFT's pass and reorder ---------------------------------------------------------------------------------------

def _fftpass(m, j, ops):
    a, b, d = ops["A"], ops["B"], ops["D"]
    n, h = j.count, 1 << (j.param & 0xFF)
    step = n // (2 * h)
    for r in range(max(j.rows, 1)):
        def ld(u, k):
            f = 0
            out = []
            for p in range(2):
                v, fl = m.load(j.fmt, u, r, k, p)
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
                    f |= m.store(j.fmt, d, r, i0, y0[p], p)
                m.note(r * n + i0, f)
                for p in range(2):
                    g1 |= m.store(j.fmt, d, r, i1, y1[p], p)
                m.note(r * n + i1, g1)


def _bitrev(m, j, ops):
    a, d = ops["A"], ops["D"]
    bits = log2_exact(j.count)
    parts = 2 if j.flags & COMPLEX else 1
    nbytes = x.FORMAT_BYTES[j.fmt]
    for r, k, e in m.elements():
        dk = reverse_bits(k, bits)
        f = 0
        for p in range(parts):
            if j.fmt in INTEGER:                    # an integer element moves exactly
                m.put(d, d.index(r, dk, p), m.raw(a, a.index(r, k, p), nbytes))
            else:
                v, fl = m.load(j.fmt, a, r, k, p)
                f |= fl | m.store(j.fmt, d, r, dk, v, p)
        m.note(e, f)


# --- Text in vector memory ------------------------------------------------------------------------------------------

def _ftoa(m, j, ops):
    d = ops["D"]
    v = m.r[j.scalar]
    t = (gwtext.str_single(v) if m.mode == x.SINGLE else x.ftoa(v, m.mode)).encode("ascii") + b"\0"
    o = d.start * d.width
    m.mem[d.handle][o:o + len(t)] = t


def _atof(m, j, ops):
    a = ops["A"]
    o = a.start * a.width
    raw = bytes(m.mem[a.handle][o:o + TEXT_BYTES]).split(b"\0")[0]
    try:
        s = raw.decode("ascii")
        v, f = gwtext.val_single(s) if m.mode == x.SINGLE else x.atof(s, m.mode)
    except (UnicodeDecodeError, gwtext.ModelError) as e:
        raise ModelError(str(e)) from e
    m.r[j.scalar] = v
    m.note(0, f)


_OPS = {"map": _map, VCONV: _conv, VFXRECIP: _recip, VSUM: _reduce, VDOT: _reduce, VMAX: _extreme, VMIN: _extreme,
        VGATHER: _gather, VATAN2: _atan2, VPOLY: _poly, MATMUL: _matmul, MAT4: _mat4, FFTPASS: _fftpass,
        BITREV: _bitrev, FTOA: _ftoa, ATOF: _atof, SYNC: lambda m, j, ops: None}
_INT_OPS = {op: _imap for op in (VCOPY, VFILL, VADD, VSUB, VMUL, VDIV, VSCALE, SAXPY, VLERP, VCLAMP)}
_INT_OPS.update({VSUM: _ireduce, VDOT: _ireduce})
