#!/usr/bin/env python3
"""usim.py: the OO-AP's microcode simulator, slow and exact, with the trace (AP6; the plan's question 15).

    tools/usim.py IMAGE [--overlay FILE.MC] [--cmd $00] [--regsel $10] [--fmt 6] [--opbuf HEX]
                        [--job OP --count N] [--trace FILE] [--cycles N]
    tools/usim.py IMAGE --vectors VEC...

IMAGE is an OOFW firmware image or a bank-0 `.MC` file, loaded as contracts/firmware.md says (mcfile.py). It powers
the card on, gives it the scalar command or the job, runs until the command's DONE or the job's REPLY, and prints
what the host would see; with --overlay it first loads an overlay into bank 1 as UCLOAD would, so an overlay's
author can run its operations over bank 0's image. The trace (docs/trace.md) is one line a microcycle. With
--vectors it runs contract (c)'s records instead, each as contracts/vectors.md says a build runs it, and reports
those that differ.

It runs the datapath of docs/spec.md, section 8, with the codes of docs/microword.md: the Am2910's sequencer and its
5-deep stack, 13 Am2901 slices as a 40-bit mantissa group and a 12-bit exponent group, the sign unit, the aligner,
the leading-zero counter, the multiplier, the constant ROM, the crossbar, vector memory and its address units, and
the host's side (the scalar unit's registers, and a job's arguments as the front end hands them over). A small model
of the front end stands beside it (ooap issue 29): handles, a command ring with JOB and UCLOAD, UCLOAD's transfer and
its checks, and an overlay operation's checks (contracts/host.md); a built-in operation's own checks are ref.jobs'.
The address units are bounded (LDPTR, docs/microword.md, "VMEM"), and take ooap issue 46's widths, rows and modes
(H2-H5) through submit_job; the ring's JOB and the vectors' job records are still 0.3's 24 bytes until ref/ and the
vectors take the 44 (that issue's step 5), so the front end reads their PACKED as four-byte elements. It is written
from those documents, never from a datasheet, and is independent of ooe-6502's engine: two engines that agree are a
check. The standard library only.
"""

import argparse
import pathlib
import struct
import sys
from dataclasses import dataclass, field

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import mcfile  # noqa: E402
import microword as uw  # noqa: E402

M_BITS, E_BITS = 40, 12
M_MASK, E_MASK = (1 << M_BITS) - 1, (1 << E_BITS) - 1
STACK_DEPTH = 5
VMEM_SLOTS = 131072     # 1 MB (ooap issue 46)
TEXT_BYTES = 32
FMT_INT32HI = uw.FMT_LATCH["INT32HI"]   # the crossbar's own: OPBUF's bytes 4-7 as an INT32 (the fixed-point commands)
FMT_ARGS = uw.FMT_LATCH["ARGS"]         # the argument latch: the command's or the job's arguments (docs/microword.md)
FMT_BYTE = uw.FMT_LATCH["BYTE"]         # one byte of TEXT or of a slot, at the text pointer (docs/microword.md)
FMT_RAWS = uw.FMT_LATCH["RAWS"]         # an element's raw two's complement bits, sign-extended (ooap issue 46, U4)
FMT_RAWU = uw.FMT_LATCH["RAWU"]         # the same, zero-extended
FMT_ARGS2 = uw.FMT_LATCH["ARGS2"]       # the job's second argument latch: PARAM, ROWS, MODES (U6)
RAW_FORMATS = (FMT_RAWS, FMT_RAWU)
WIDTH_BYTES = (8, 4, 2, 1)              # JOB's WIDTHS codes: a slot, four bytes, two, one (contracts/host.md)
LINEAR, CIRCULAR, BITREV = 0, 1, 2      # JOB's MODES codes
OLD_PACKED = 0x10                       # the 24-byte JOB's PACKED flag, until ref/ and the vectors take the 44 bytes
MODE_BITS = 0x90        # CONTROL's ROUND (bit 4) and SINGLE (bit 7): the mode
TRACE_HEADER = "# ooap trace 1\n#    cycle upc  microword          d          ed  mf         ef  flags\n"
FLAG_LETTERS = "ZNCVLEXS"

# STATUS's and ERRCODE's bits (contracts/host.md)
ST_BUSY, ST_DONE, ST_ERR, ST_IRQ, ST_JOBS, ST_IDLE, ST_HALTED, ST_UCODE = (1 << b for b in (7, 6, 5, 4, 3, 2, 1, 0))
JOB_ERRORS = ((0, 0x40), (1, 0x41), (2, 0x42), (3, 0x43))      # ERRCODE bit -> the job's class error
NO_EXCEPTION = 0xFFFF
JOB_CMD, UCLOAD_CMD = 0x20, 0x30
OVERLAY_OPS = range(0x80, 0xC0)
E_BADJOB, E_NOUCODE = 0x44, 0x45
FORMAT_BYTES = {0: 5, 1: 4, 2: 1, 3: 2, 4: 4, 5: 4, 6: 4, 7: 8}
# what a VMEM write changes, by the format latch: (the first byte, the bytes), in a slot; in an element narrower than
# a slot, at most its width from the element's start. Format 8 (INT32HI) is bytes 4-7; 10 (BYTE) is the text
# pointer's byte, apart; RAWS and RAWU the element's low bytes; 9 and 13-15 write nothing (docs/microword.md)
WRITE_BYTES = {**{f: (0, n) for f, n in FORMAT_BYTES.items()}, FMT_INT32HI: (4, 4), FMT_RAWS: (0, 4),
               FMT_RAWU: (0, 4)}


def _code_names(table):
    return {v: k for k, v in table.items()}


SEQ_NAMES, COND_NAMES, DSRC_NAMES = _code_names(uw.SEQ), _code_names(uw.COND), _code_names(uw.DSRC)
ALIGN_NAMES, VMEM_NAMES, HOST_NAMES = _code_names(uw.ALIGN), _code_names(uw.VMEM), _code_names(uw.HOST)
SGN_NAMES = _code_names(uw.SGN)
CARRY_CODES = {v[0]: (v[1], v[2]) for v in uw.CARRY.values()}


def sext(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v >> (bits - 1) else v


def lzc(v):
    """Leading zeros of a 40-bit value: 0-40."""
    return M_BITS - (v & M_MASK).bit_length()


# -- the crossbar: memory's byte lanes to and from the sign, the exponent and the mantissa (docs/microword.md) ------

def unpack(fmt, b, width=4):
    """A value's bytes in a format (FMT's codes, FMT_INT32HI and the raw formats) to (mantissa, exponent, sign): the
    mantissa 40 bits with its leading 1 at bit 39 for a float, the exponent 12 bits two's complement, so the value is
    -1^sign x mantissa x 2^(exponent - 40). A raw format (RAWS, RAWU) gives the element's `width` bytes (1, 2 or 4;
    a slot's first 4) as two's complement, sign- or zero-extended to 32 bits, at mantissa bits 39-8, with the
    exponent and the sign 0: the crossbar only places the bits (ooap issue 46, U4)."""
    b = bytes(b) + bytes(8 - len(b))
    if fmt in RAW_FORMATS:
        v = int.from_bytes(b[:min(width, 4)], "little", signed=fmt == FMT_RAWS)
        return (v & 0xFFFFFFFF) << 8, 0, 0
    if fmt == 0:        # MBF40
        if b[0] == 0:
            return 0, 0, 0
        m = ((b[1] | 0x80) << 24) | (b[2] << 16) | (b[3] << 8) | b[4]
        return m << 8, (b[0] - 128) & E_MASK, b[1] >> 7
    if fmt == 1:        # IEEE32
        v = int.from_bytes(b[:4], "little")
        e = (v >> 23) & 0xFF
        if e == 0:
            return 0, 0, 0
        return (((1 << 23) | (v & 0x7FFFFF)) << 16), (e - 126) & E_MASK, v >> 31
    if fmt in (2, 3, 4, 5, FMT_INT32HI):
        n, lo = {2: (1, 0), 3: (2, 0), 4: (4, 0), 5: (4, 0), FMT_INT32HI: (4, 4)}[fmt]
        v = int.from_bytes(b[lo:lo + n], "little", signed=True)
        return abs(v), (24 if fmt == 5 else 40), int(v < 0)
    if fmt == 6:        # MBF32
        if b[3] == 0:
            return 0, 0, 0
        m = ((b[2] | 0x80) << 16) | (b[1] << 8) | b[0]
        return m << 16, (b[3] - 128) & E_MASK, b[2] >> 7
    if fmt == 7:        # MBF64: the 56 bits' top 40, the rest ORed into bit 0
        if b[7] == 0:
            return 0, 0, 0
        m = ((b[6] | 0x80) << 48) | int.from_bytes(b[:6], "little")
        return (m >> 16) | int(bool(m & 0xFFFF)), (b[7] - 128) & E_MASK, b[6] >> 7
    return 0, 0, 0


def pack(fmt, mant, exp, sign, buf):
    """The Y bus (mantissa, exponent) and a sign into buf's bytes by the format: only the format's bytes change.
    The microcode has rounded and ranged the value; the crossbar only places bits."""
    e = sext(exp, E_BITS)
    zero = mant & M_MASK == 0
    if fmt == 0:
        m = (mant >> 8) & 0xFFFFFFFF
        buf[0:5] = bytes(5) if zero else bytes([(e + 128) & 0xFF, (sign << 7) | ((m >> 24) & 0x7F), (m >> 16) & 0xFF,
                                                (m >> 8) & 0xFF, m & 0xFF])
    elif fmt == 1:
        v = 0 if zero else (sign << 31) | (((e + 126) & 0xFF) << 23) | ((mant >> 16) & 0x7FFFFF)
        buf[0:4] = v.to_bytes(4, "little")
    elif fmt in (2, 3, 4, 5, FMT_INT32HI):
        n, lo = {2: (1, 0), 3: (2, 0), 4: (4, 0), 5: (4, 0), FMT_INT32HI: (4, 4)}[fmt]
        v = mant & 0xFFFFFFFF
        v = -v if sign else v
        buf[lo:lo + n] = (v & ((1 << (8 * n)) - 1)).to_bytes(n, "little")
    elif fmt == 6:
        m = (mant >> 16) & 0xFFFFFF
        buf[0:4] = bytes(4) if zero else bytes([m & 0xFF, (m >> 8) & 0xFF, (sign << 7) | ((m >> 16) & 0x7F),
                                                (e + 128) & 0xFF])
    elif fmt == 7:
        m = ((mant >> 8) & 0xFFFFFFFF) << 24
        buf[0:8] = bytes(8) if zero else (m & ((1 << 48) - 1)).to_bytes(6, "little") + bytes(
            [(sign << 7) | ((m >> 48) & 0x7F), (e + 128) & 0xFF])
    elif fmt in RAW_FORMATS:            # mantissa bits 39-8 as they are, unrounded: the write keeps the low bytes
        buf[0:4] = ((mant >> 8) & 0xFFFFFFFF).to_bytes(4, "little")


# -- the Am2901 group ------------------------------------------------------------------------------------------------

class Slices:
    """A group of Am2901 slices as one ALU, `bits` wide: a 16-word two-port register file, Q, the source and function
    selects, and the destinations with the RAM and Q shifters (spec, section 8; docs/microword.md)."""

    def __init__(self, bits):
        self.bits, self.mask = bits, (1 << bits) - 1
        self.ram = [0] * 16
        self.q = 0

    def compute(self, i, a, b, d, cin, fill_of):
        """One microcycle's combinational work. fill_of(cout, f_msb) gives the shift fill. Returns the result and
        the writes to commit at the cycle's end; nothing is changed yet."""
        dest, func, src = (i >> 6) & 7, (i >> 3) & 7, i & 7
        av, bv, q, m = self.ram[a], self.ram[b], self.q, self.mask
        r, s = ((av, q), (av, bv), (0, q), (0, bv), (0, av), (d, av), (d, q), (d, 0))[src]
        r, s = r & m, s & m
        top = 1 << (self.bits - 1)
        if func <= 2:
            x, y = {0: (r, s), 1: (~r & m, s), 2: (r, ~s & m)}[func]
            total = x + y + cin
            f = total & m
            cout = total >> self.bits
            carry_in_msb = ((x & (m >> 1)) + (y & (m >> 1)) + cin) >> (self.bits - 1)
            ovr = cout ^ carry_in_msb
        else:
            f = (r | s, r & s, ~r & s, r ^ s, ~(r ^ s))[func - 3] & m
            cout = ovr = 0      # docs/microword.md: a logic function gives C and V 0
        fill = fill_of(cout, f >> (self.bits - 1))
        y = av if dest == 2 else f
        ram = qn = None
        out_bit = None
        if dest == 0:                       # QREG
            qn = f
        elif dest in (2, 3):                # RAMA, RAMF
            ram = f
        elif dest == 4:                     # RAMQD: RAM and Q one double-length register, shifted down
            ram = (fill << (self.bits - 1)) | (f >> 1)
            qn = ((f & 1) << (self.bits - 1)) | (q >> 1)
        elif dest == 5:                     # RAMD
            ram = (fill << (self.bits - 1)) | (f >> 1)
            out_bit = f & 1
        elif dest == 6:                     # RAMQU: shifted up, Q's top into RAM's bottom
            ram = ((f << 1) & m) | (q >> (self.bits - 1))
            qn = ((q << 1) & m) | fill
        elif dest == 7:                     # RAMU
            ram = ((f << 1) & m) | fill
        return {"f": f, "y": y, "cout": cout, "ovr": ovr, "ram": ram, "q": qn, "b": b, "out_bit": out_bit,
                "written": ram if ram is not None else f, "top": top}

    def commit(self, r):
        if r["ram"] is not None:
            self.ram[r["b"]] = r["ram"]
        if r["q"] is not None:
            self.q = r["q"]


# -- the Am2910 ------------------------------------------------------------------------------------------------------

class Sequencer:
    """The Am2910's sixteen instructions: the microprogram counter, the register/counter, the 5-deep stack with its
    full and empty behaviour, and beside it the bank bit for each address it holds (spec, section 8)."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.stack = []          # [(bank, address)], the top last
        self.r = 0               # the register/counter, 12 bits
        self.r_bank = 0

    def push(self, entry):
        if len(self.stack) == STACK_DEPTH:
            self.stack[-1] = entry          # full: the top is written over, and the pointer stays
        else:
            self.stack.append(entry)

    def pop(self):
        if self.stack:
            self.stack.pop()

    def top(self):
        return self.stack[-1] if self.stack else (0, 0)     # empty: reads address 0 in bank 0 (docs/microword.md)

    def next(self, seq, cc, d, upc, mapped, vector):
        """The next (bank, address). d is (bank, NEXT); upc is (bank, the address + 1); mapped and vector are the
        mapping RAM's (bank, address) for JMAP and CJV. cc: the condition passes."""
        name = SEQ_NAMES[seq]
        r_zero = self.r == 0
        if name == "JZ":
            self.stack = []
            return (0, 0)
        if name == "CJS":
            if cc:
                self.push(upc)
                return d
            return upc
        if name == "JMAP":
            return mapped
        if name == "CJP":
            return d if cc else upc
        if name == "PUSH":
            self.push(upc)
            if cc:
                self.r, self.r_bank = d[1], d[0]
            return upc
        if name == "JSRP":
            self.push(upc)
            return d if cc else (self.r_bank, self.r)
        if name == "CJV":
            return vector if cc else upc
        if name == "JRP":
            return d if cc else (self.r_bank, self.r)
        if name == "RFCT":
            if not r_zero:
                self.r = (self.r - 1) & 0xFFF
                return self.top()
            self.pop()
            return upc
        if name == "RPCT":
            if not r_zero:
                self.r = (self.r - 1) & 0xFFF
                return d
            return upc
        if name == "CRTN":
            if cc:
                t = self.top()
                self.pop()
                return t
            return upc
        if name == "CJPP":
            if cc:
                self.pop()
                return d
            return upc
        if name == "LDCT":
            self.r, self.r_bank = d[1], d[0]
            return upc
        if name == "LOOP":
            if cc:
                self.pop()
                return upc
            return self.top()
        if name == "CONT":
            return upc
        # TWB
        if cc:
            self.pop()
            if not r_zero:
                self.r = (self.r - 1) & 0xFFF
            return upc
        if not r_zero:
            self.r = (self.r - 1) & 0xFFF
            return self.top()
        self.pop()
        return d


# -- vector memory's address units -----------------------------------------------------------------------------------

def bitrev(i, bits):
    """i with its low `bits` bits reversed and the bits above them as they are (a bit-reversed unit, H5)."""
    low = i & ((1 << bits) - 1)
    return (i >> bits << bits) | int(format(low, f"0{bits}b")[::-1], 2) if bits else i


@dataclass
class Pointer:
    """An address unit (docs/microword.md, "VMEM"; ooap issue 46, H2-H5): the element's index, in elements of the
    unit's width (1, 2, 4 or 8 bytes: element i is vector memory's bytes i x width on), its stride (16 bits,
    signed), its bounds: its handle's first element (lo) and its elements (size), with the job's start, the
    operand's first element; its row's start and its pitch; and its mode: linear, circular (every index taken
    modulo the handle's elements) or bit-reversed (a row's element n at the row's start plus n with its low `bits`
    bits reversed, times the stride). A unit outside its handle, by LDPTR or a step, or from the job's start (a
    handle of 0), is `outside`: a read through it gives 0 and a write is dropped, each with OPERR, until an LDPTR
    or a row's start inside the handle."""
    index: int = 0
    stride: int = 0
    lo: int = 0
    size: int = VMEM_SLOTS
    start: int = 0
    outside: bool = False
    width: int = 8
    mode: int = LINEAR
    bits: int = 0
    pitch: int = 0
    row: int = 0            # the row's start, an index
    n: int = 0              # the element's number in its row (the bit-reversed mode's)

    def __post_init__(self):
        self.row = self.start

    @property
    def address(self):
        return self.index * self.width

    def _place(self, index):
        """The index, if it is inside the handle (a circular unit's taken modulo it); else outside, the index kept."""
        rel = index - self.lo
        if self.mode == CIRCULAR and self.size:
            rel %= self.size
        if 0 <= rel < self.size:
            self.index, self.outside = self.lo + rel, False
        else:
            self.outside = True

    def step(self):
        if self.mode == BITREV:
            self.n += 1
            target = self.row + bitrev(self.n, self.bits) * self.stride
        else:
            target = self.index + self.stride
        was = self.outside
        self._place(target)
        self.outside |= was         # a step never brings a unit back inside: only LDPTR and a row's start do

    def next_row(self):
        """At a row's end (H4): the row's start plus its pitch."""
        self.row += self.pitch
        if self.mode == CIRCULAR and self.size:
            self.row = self.lo + (self.row - self.lo) % self.size
        self.n = 0
        self._place(self.row)

    def ldptr(self, y):
        """The index <- the job's start + y, y the mantissa's 40-bit two's complement, checked as the unit's
        20-bit indices are (H3): y's top bits all its sign (21 bits signed), the start less the handle's first
        element (20 bits unsigned), their sum (22 bits signed) against 0 and the handle's elements. No wrap, no
        truncation, and no modulo, in any mode."""
        if -(1 << 20) <= y < 1 << 20:
            rel = self.start - self.lo + y
            if 0 <= rel < self.size:
                self.index, self.outside = self.lo + rel, False
                return
        self.outside = True


@dataclass
class Job:
    op: int
    count: int
    flags: int = 0
    scalar: int = 0
    param: int = 0
    fmt: int = 0
    mode: int = 0           # CONTROL's ROUND and SINGLE at the job's start
    widths: int = 0         # JOB's WIDTHS, MODES and ROWS (ooap issue 46, U6): ARGS and ARGS2 give them
    modes: int = 0
    rows: int = 0
    done: int = 0
    first: int = NO_EXCEPTION
    status: int = 0


@dataclass
class Card:
    """The card: the store an image loads, the datapath, and the host's side of the scalar unit and the jobs."""
    image: object = None
    trace: object = None            # a file to write the trace to, or None
    store: mcfile.Store = field(default_factory=mcfile.Store)

    def __post_init__(self):
        self.vmem = bytearray(8 * VMEM_SLOTS)
        self.replies = []
        self.events = []            # the front end's other events: ("REPLY", cmd, status), ("XFERDONE", status,
                                    # bytes moved, reason)
        self.cycle = 0
        self.handles, self.next_slot = {}, 0
        self.ring, self.xfer = [], None
        if self.image is not None:
            self.power_on(self.image)

    # -- the host's side ---------------------------------------------------------------------------------------------

    def power_on(self, image):
        """Power-on and FWRESTART: the image marked to boot loaded, vector memory emptied, everything reset."""
        if isinstance(image, (bytes, bytearray)):
            image = mcfile.parse_fw(image) if bytes(image[:4]) == mcfile.FW_MAGIC else mcfile.parse_mc(image, 0)
        self.booted = image
        self.store.boot(image)
        self.vmem[:] = bytes(len(self.vmem))
        self.handles, self.next_slot = {}, 0
        self.ring, self.xfer = [], None
        self.mant, self.exp = Slices(M_BITS), Slices(E_BITS)
        self.signs = [0] * 16
        self.seq = Sequencer()
        self.control = 0x02
        self.ubrk = 0
        self.opbuf = bytearray(8)
        self.text = bytearray(TEXT_BYTES)
        self.cycle = 0                  # the trace's cycle: 0 at power-on (docs/trace.md; ooap issue 42)
        self.reset()
        if self.trace:
            self.trace.write(TRACE_HEADER)

    def reset(self):
        """CONTROL's RESET, as /RESET and DP_CTRL's RESET reset the scalar unit: STATUS, ERRCODE, any command, the
        pipeline and the sequencer; the registers, vector memory and the stores are kept."""
        self.status = ST_UCODE | ST_IDLE if self.store.ucode else ST_IDLE
        self.errcode = 0
        self.cmd = self.regsel = self.fmt = 0
        self.cmd_fmt = self.cmd_mode = 0
        self.host_pending = self.halted = self.halt_request = self.serving = False
        self.job, self.job_pending = None, False
        self.flags = dict.fromkeys(("Z", "N", "C", "V", "NORM", "ENEG", "EZERO"), 0)
        self.sticky = 0
        self.y_latch = self.e_latch = 0
        self.ma = self.mb = 0
        self.vm_latch = bytes(8)
        self.vm_width = 8                   # the width of the unit the latch was read through: the raw formats'
        self.rom_index = 0
        self.fmt_latch = 0
        self.text_ptr = 0
        self.count = 0
        self.row_count = self.rows_left = 0
        self.ptr = {"A": Pointer(), "B": Pointer(), "D": Pointer()}
        self.seq.reset()
        self.upc = 0
        self.cmd_cycle = None

    def command(self, cmd, regsel=None, fmt=None, opbuf=None):
        """The host writes OPBUF, FMT and REGSEL, then CMD: BUSY at once, ERRCODE and DONE cleared."""
        if opbuf is not None:
            self.opbuf[:len(opbuf)] = opbuf
        if regsel is not None:
            self.regsel = regsel & 0xFF
        if fmt is not None:
            self.fmt = fmt & 0xFF
        self.cmd = cmd & 0xFF
        self.cmd_fmt, self.cmd_mode = self.fmt & 0xF, self.control & MODE_BITS
        self.errcode = 0
        self.status = (self.status | ST_BUSY) & ~(ST_DONE | ST_ERR)
        self.host_pending = True
        # the command's RSEL and argument selection, its format latch and its text pointer take effect when CJV
        # serves it (`serving`), not at this write: a job mid-element keeps its own until the card serves the
        # command between elements, from the idle loop or at the job's jnext (ooap issue 37)
        self.cmd_cycle = self.cycle

    def submit_job(self, op, count, a=(0, 1), b=(0, 1), d=(0, 1), flags=0, scalar=0, param=0, fmt=0, bounds=None,
                   widths=0, modes=0, rows=0, pitches=(0, 0, 0)):
        """A JOB the front end has taken and checked: its pointers (the operands' first elements, as indices into
        vector memory in elements of each unit's width, and their strides, 16 bits signed), its count (a row's
        elements) and its arguments; bounds, each pointer's handle as (its first element, its elements), else all
        of vector memory; WIDTHS, MODES, ROWS and the pitches as JOB's 44 bytes give them (contracts/host.md).
        Returns False, with the REPLY queued, where the routine isn't loaded (E_NOUCODE)."""
        if 0x100 + op not in self.store.named:
            self.replies.append((op, 0x45, 0, NO_EXCEPTION))
            return False
        self.job = Job(op, count, flags, scalar, param, fmt, self.control & MODE_BITS, widths & 0x3F, modes & 0x3F,
                       rows & 0xFFFF)
        for k, (name, (index, stride)) in enumerate(zip("ABD", (a, b, d))):
            width = WIDTH_BYTES[widths >> 2 * k & 3]
            lo, size = bounds[k] if bounds else (0, 8 * VMEM_SLOTS // width)
            # A unit starts outside unless its first element is in its handle: so one with handle 0 (no
            # elements) reads 0 and writes nothing, each with OPERR, until an LDPTR inside a handle (R30-1).
            p = Pointer(index, sext(stride, 16), lo, size, index, False, width, modes >> 2 * k & 3,
                        (param >> 8) & 0xFF, sext(pitches[k], 24))
            p._place(index)
            if p.mode == CIRCULAR:      # a circular unit's start is its first element as placed, modulo its handle,
                p.start = p.index       # so LDPTR counts from that element (R51-1)
            p.row = p.index
            self.ptr[name] = p
        self.text_ptr = self.ptr["A"].address % 8
        self.count = self.row_count = count & 0xFFFF
        self.rows_left = max(rows & 0xFFFF, 1) - 1
        self.job_pending = True
        self.status = (self.status | ST_JOBS) & ~ST_IDLE
        return True

    def job_exception(self, bit):
        """A job's exception at the element it is on (ERRCODE's bit: OVF 0, UNF 1, DZ 2, OPERR 3): the first is
        kept for the REPLY, and the job runs on."""
        if self.job and self.job.first == NO_EXCEPTION:
            self.job.first, self.job.status = self.job.done, dict(JOB_ERRORS)[bit]

    # -- the front end: handles, the ring, UCLOAD's transfer (contracts/host.md) -----------------------------------

    def mem_alloc(self, handle, slots):
        """MEM_ALLOC, as the model needs it: the handle's slots, one after another from slot 0."""
        self.handles[handle] = (self.next_slot, slots)
        self.next_slot += slots
        return self.next_slot - slots

    def mem_write(self, handle, data, offset=0):
        slot, _ = self.handles[handle]
        self.vmem[8 * slot + offset:8 * slot + offset + len(data)] = data

    def mem_read(self, handle, length=None, offset=0):
        slot, slots = self.handles[handle]
        return bytes(self.vmem[8 * slot + offset:8 * slot + offset + (8 * slots if length is None else length)])

    def post(self, cmd, args):
        """A command into the ring: JOB ($20) with its 24 bytes, or UCLOAD ($30) with its 8."""
        self.ring.append((cmd, bytes(args)))

    def service(self, max_cycles=1 << 24):
        """The front end takes the ring's commands in order, running each JOB to its REPLY. A JOB waits while a
        class transfer (UCLOAD's) is open, until its XFERDONE (RD29-1), and so does a command that opens one."""
        while self.ring:
            cmd, args = self.ring[0]
            if self.xfer is not None:
                return
            self.ring.pop(0)
            if cmd == JOB_CMD:
                self.ring_job(args, max_cycles)
            elif cmd == UCLOAD_CMD:
                self.ucload(args)
            else:
                self.events.append(("REPLY", cmd, mcfile.E_UNKNOWN))

    def ucload(self, args):
        """UCLOAD: its own checks (an E_PARAM changes nothing), then EMPTY, or the transfer opened with bank 1
        emptied at once."""
        try:
            kind, length = mcfile.ucload_command(args)
        except mcfile.LoadError as e:
            self.events.append(("REPLY", UCLOAD_CMD, e.status))
            return
        if kind == "EMPTY":
            self.store.empty()
        else:
            self.store.ucload_open(length)
            self.xfer = [length, 0]
        self.events.append(("REPLY", UCLOAD_CMD, 0))

    def write_data(self, data):
        """The host's bytes through DP_DATA into the open transfer; at its length, XFERDONE."""
        length, moved = self.xfer
        data = bytes(data)[:length - moved]
        self.store.ucload_data(data)
        self.xfer[1] += len(data)
        if self.xfer[1] == length:
            status, reason = self.store.ucload_close()
            self.xfer = None
            self.events.append(("XFERDONE", status, length, reason))

    def xabort(self):
        """DP_CTRL's XABORT: the open transfer ends at once, and bank 1 is left empty."""
        if self.xfer is not None:
            self.store.ucload_abort()
            self.events.append(("XFERDONE", mcfile.E_ABORTED, self.xfer[1], 0))
            self.xfer = None

    def dp_reset(self):
        """DP_CTRL's RESET (and /RESET): the scalar unit reset, the open transfer abandoned (a load leaves bank 1
        empty), the rings emptied, a running job stopped with no REPLY; vector memory, the handles and a loaded
        overlay kept."""
        self.store.ucload_abort()
        self.xfer = None
        self.ring = []
        self.reset()

    def fwrestart(self):
        """FWRESTART: the image booted again, vector memory emptied and every handle freed, bank 1 empty."""
        self.power_on(self.booted)

    def overlay_job_check(self, j):
        """An overlay operation's checks before it runs (contracts/host.md, "JOB" on an overlay op): the status of
        its refusal, or None, and the pointers' (index, stride) and bounds."""
        op, flags, count, ha, aoff, hb, boff, hd, doff, stra, strb, strd, scalar, param, fmt, rsvd = j
        packed = bool(flags & 0x10)
        if 0x100 + op not in self.store.named:
            return E_NOUCODE, None
        if rsvd or count == 0 or scalar > 7 or fmt > 7 or (packed and FORMAT_BYTES[fmt] > 4):
            return E_BADJOB, None
        if not packed and any(off & 0x8000 for h, off in ((ha, aoff), (hb, boff), (hd, doff)) if h):
            return E_BADJOB, None
        if any(h and h not in self.handles for h in (ha, hb, hd)):
            return mcfile.E_HANDLE, None
        ptrs, bounds = self.job_addresses(j)
        for h, (index, stride), (lo, size) in zip((ha, hb, hd), ptrs, bounds):
            first, last = index - lo, index - lo + (count - 1) * stride
            if h and not (0 <= first < size and 0 <= last < size):
                return mcfile.E_RANGE, None
        return None, (ptrs, bounds)

    def job_addresses(self, j):
        """Each operand's first element as an index into vector memory, its stride and its handle's bounds (handle
        0: none, so its unit starts outside), from the 24-byte JOB that ref/ and the vectors still write: PACKED's
        halves are 4-byte elements (slot x 2 + half), as the 44-byte JOB's WIDTHS gives them."""
        flags, ha, aoff, hb, boff, hd, doff, stra, strb, strd = j[1], *j[3:12]
        packed = bool(flags & 0x10)
        per = 2 if packed else 1
        ptrs, bounds = [], []
        for h, off, stride in ((ha, aoff, stra), (hb, boff, strb), (hd, doff, strd)):
            slot, slots = self.handles.get(h, (0, 0)) if h else (0, 0)
            first = (off & 0x7FFF) * per + (off >> 15 if packed else 0)
            ptrs.append((slot * per + first if h else 0, sext(stride, 8)))
            bounds.append((slot * per, slots * per))
        return ptrs, bounds

    def builtin_job_check(self, args):
        """A built-in operation's checks before it runs, in docs/spec.md's order ("Running a job"): ref/jobs.py's
        `E_BADJOB`, then `E_NOUCODE` (its routine isn't loaded), then ref/jobs.py's `E_HANDLE` and `E_RANGE` (each
        operand's whole run inside its handle), over the handles' sizes. The status of its refusal, or None, and
        the pointers and bounds."""
        from ref import jobs as J
        jj = J.Job.unpack(args)
        if jj.op not in J.SHAPES or J.badjob(jj):
            return E_BADJOB, None
        if 0x100 + jj.op not in self.store.named:
            return E_NOUCODE, None
        memory = {h: bytes(8 * slots) for h, (slot, slots) in self.handles.items()}
        status = J.check(jj, memory)
        if status is not None:
            return status, None
        return None, self.job_addresses(struct.unpack("<BBHHHHHHHbbbBBBH", args))

    def ring_job(self, args, max_cycles):
        j = struct.unpack("<BBHHHHHHHbbbBBBH", args)
        op, flags, count, scalar, param, fmt = j[0], j[1], j[2], j[12], j[13], j[14]
        if op in OVERLAY_OPS:
            status, setup = self.overlay_job_check(j)
            if status is not None:
                self.replies.append((op, status, 0, NO_EXCEPTION))
                return
            (a, b, d), bounds = setup
        else:
            status, setup = self.builtin_job_check(args)
            if status is not None:
                self.replies.append((op, status, 0, NO_EXCEPTION))
                return
            (a, b, d), bounds = setup
        flags, widths = old_flags(flags)
        if self.submit_job(op, count, a, b, d, flags, scalar, param, fmt, bounds, widths=widths):
            self.run(lambda c: c.job is None, max_cycles)

    # -- one microcycle ----------------------------------------------------------------------------------------------

    def cond(self, code):
        name = COND_NAMES[code]
        if name == "ALWAYS":
            return True
        if name == "NEVER":
            return False
        if name in self.flags:
            return bool(self.flags[name])
        return bool({"STICKY": self.sticky, "CZERO": self.count == 0, "HOST": self.host_pending,
                     "JOB": self.job_pending, "Q0": self.mant.q & 1, "AODD": self.ptr["A"].index & 1,
                     "HALT": self.halt_request}[name])

    def regs(self, f):
        """The A and B addresses: the microword's, or REGSEL's s and d while a scalar command is served (from its
        CJV to its DONE), and the job's scalar register otherwise (RSEL)."""
        if self.serving:
            s, d = self.regsel & 7, (self.regsel >> 4) & 7      # 0-7 each: bit 3 of a nibble isn't used
        else:
            s = d = self.job.scalar if self.job else 0
        return (s if f["RSEL"] & 1 else f["A"]), (d if f["RSEL"] & 2 else f["B"])

    def args(self, second=False):
        """The argument latches, format 9 (ARGS) and 13 (ARGS2) (docs/microword.md; ooap issue 46, U6): (mantissa
        D, exponent D). ARGS's mantissa is the job's FLAGS, WIDTHS, SCALAR, FMT and OP in bytes 0-4, ARGS2's its
        PARAM in bytes 0-1, ROWS in 2-3 and MODES in 4. While a scalar command is served, ARGS is its REGSEL (byte
        2) and CMD (byte 4) and ARGS2 0: RSEL's rule picks the command's or the job's. Both exponents are FMT and
        the mode (ROUND, SINGLE), as at CMD's write or the job's start."""
        if self.serving:
            return (0 if second else (self.regsel << 16) | (self.cmd << 32)), self.cmd_fmt | self.cmd_mode
        if self.job:
            j = self.job
            if second:
                m = (j.param & 0xFFFF) | (j.rows << 16) | (j.modes << 32)
            else:
                m = j.flags | (j.widths << 8) | (j.scalar << 16) | ((j.fmt & 0xFF) << 24) | (j.op << 32)
            return m, (j.fmt & 0xF) | j.mode
        return 0, 0

    def product(self, part):
        """The multiplier (ooap issue 46, U1): MA's and MB's bits 39-8, 32 bits each, multiplied whole in one cycle,
        and the part MSEL names on D, with the bits HI40 drops for sticky: (D, lost)."""
        a, b = (self.ma >> 8) & 0xFFFFFFFF, (self.mb >> 8) & 0xFFFFFFFF
        if part == uw.PROD["HI40"]:
            p = a * b                                           # unsigned: a mantissa's
            return p >> 24, int(bool(p & 0xFFFFFF))
        p = (sext(a, 32) * sext(b, 32)) & ((1 << 64) - 1)       # signed, as two's complement's 64 bits
        shift = {uw.PROD["FIX"]: 16, uw.PROD["LO32"]: 0, uw.PROD["HI32"]: 32}.get(part)
        if shift is None:
            return 0, 0                                         # a reserved code gives 0
        return ((p >> shift) & 0xFFFFFFFF) << 8, 0

    def dbus(self, f, imm):
        """(mantissa D, exponent D, the crossbar's sign, the aligner's sticky bits)."""
        src = DSRC_NAMES[f["DSRC"]]
        if src in ("VMEM", "OPBUF") and self.fmt_latch == FMT_BYTE:
            b = self.text[self.text_ptr] if src == "OPBUF" else self.vm_latch[self.text_ptr % 8]
            return b, 40, 0, 0
        if src == "OPBUF" and self.fmt_latch in (FMT_ARGS, FMT_ARGS2):
            return (*self.args(self.fmt_latch == FMT_ARGS2), 0, 0)
        if src == "VMEM":
            return (*unpack(self.fmt_latch, self.vm_latch, self.vm_width), 0)
        if src == "OPBUF":
            return (*unpack(self.fmt_latch, self.opbuf), 0)
        if src == "ZERO":
            v = 0
        elif src == "CROM":
            a = (imm + self.rom_index) & 0x1FFF
            v = self.store.crom[a] if a < len(self.store.crom) else 0
        elif src == "PROD":
            v, lost = self.product(f["MSEL"])
            return v, v & E_MASK, 0, lost
        elif src == "ALIGN":
            v, lost = self.aligner(ALIGN_NAMES.get(f["ALIGN"], "PASS"), imm)
            return v, v & E_MASK, 0, lost
        elif src == "IMM":
            v = imm
        else:   # LZC
            v = lzc(self.y_latch)
        return v, v & E_MASK, 0, 0

    def aligner(self, mode, imm):
        """The barrel shifter (ooap issue 46, U2): the Y latch shifted by 0-40 bits, from IMM, the E latch (the
        exponent difference; 0 if it isn't positive) or the leading-zero count; past 40, everything goes. A right
        shift's bits out are ORed into sticky; a left shift's are lost."""
        y = self.y_latch
        if mode == "RIMM":
            n = imm
        elif mode == "REXP":
            n = max(sext(self.e_latch, E_BITS), 0)
        elif mode == "LIMM":
            return (y << min(imm, M_BITS)) & M_MASK, 0
        elif mode == "LLZC":
            return (y << lzc(y)) & M_MASK, 0
        else:
            return y, 0
        n = min(n, M_BITS)
        return y >> n, int(bool(y & ((1 << n) - 1)))

    def step(self):
        """Run one microword. Returns False when the card is halted and nothing ran."""
        if self.halted:
            return False
        upc = self.upc
        word = self.store.cstore[upc]
        f = uw.decode(word)
        if f["BRK"] or (self.ubrk & 0x8000 and (self.ubrk & 0x1FFF) == upc):
            self.halted = True
            self.status |= ST_HALTED
            return False
        imm = f["NEXT"]
        a, b = self.regs(f)
        d, ed, xsign, lost = self.dbus(f, imm)

        # the slices: the carry-in and the fills from CARRY
        cin_src, fill_src = CARRY_CODES[f["CARRY"]]
        cin = {"0": 0, "1": 1, "C": self.flags["C"]}[cin_src]

        def fill_of(cout, msb):
            return {"0": 0, "1": 1, "STICKY": self.sticky, "COUT": cout, "SIGN": msb}[fill_src]

        # the sign unit (MSEL, when D isn't the product)
        sgn = SGN_NAMES.get(f["MSEL"]) if DSRC_NAMES[f["DSRC"]] != "PROD" else None

        if sgn == "DSTEP":
            # a divide step (ooap issue 46, U3), the mantissa group's: add (R + S) when the latched N is set, else
            # subtract (S - R), the carry-in to match; the shift's fill is the quotient bit, not this cycle's sign
            neg = self.flags["N"]
            mi = (f["MI"] & ~0o070) | (uw.FUNC["ADD" if neg else "SUBR"] << 3)
            mr = self.mant.compute(mi, a, b, d, 0 if neg else 1, lambda cout, msb: msb ^ 1)
        else:
            mr = self.mant.compute(f["MI"], a, b, d, cin, fill_of)
        er = self.exp.compute(f["EI"], a, b, ed, cin, fill_of)

        sa, sb = self.signs[a], self.signs[b]
        new_sign = {"COPY": sa, "NEG": sa ^ 1, "CLR": 0, "SET": 1, "XOR": sa ^ sb, "XBAR": xsign, "INV": sb ^ 1,
                    "N": mr["f"] >> (M_BITS - 1)}.get(sgn)

        # the host's side
        host = f["HOST"] & 7
        hname = HOST_NAMES[host]
        text_steps = int(DSRC_NAMES[f["DSRC"]] in ("VMEM", "OPBUF") and self.fmt_latch == FMT_BYTE)
        if hname == "OPBUF":
            pack(self.fmt_latch, mr["y"], er["y"], sa, self.opbuf)
        elif hname == "TEXT":
            self.text[self.text_ptr] = mr["y"] & 0xFF
            text_steps += 1
        elif hname == "ERR":
            bits = mr["y"] & 0xFF
            if self.serving:
                self.errcode |= bits
                if bits:
                    self.status |= ST_ERR | ST_IRQ      # as DONE does (host.md, STATUS; ooap issue 42)
            else:
                for bit, code in JOB_ERRORS:
                    if bits >> bit & 1:
                        self.job_exception(bit)
                        break

        # vector memory and the address units
        vname = VMEM_NAMES.get(f["VMEM"], "NONE")
        vm_latch = vm_width = None
        if vname[:2] in ("RD", "WR"):
            p = self.ptr[vname[2]]
            at = p.address % (8 * VMEM_SLOTS)       # the element's first byte, by the unit's width (H2)
            base = at & ~7                          # its slot's
            w = p.width
            if p.outside:                   # outside its handle: a read gives 0, a write is dropped; OPERR
                self.job_exception(3)
                if vname.startswith("RD"):
                    vm_latch, vm_width = bytes(8), w
            elif vname.startswith("RD"):
                elem = bytes(self.vmem[at:at + w])
                vm_width = w
                if w == 8 or self.fmt_latch == FMT_BYTE:    # a slot, and a byte read, latch the whole slot
                    vm_latch = bytes(self.vmem[base:base + 8])
                elif self.fmt_latch == FMT_INT32HI:     # format 8 reads bytes 4-7: the element goes there
                    vm_latch = bytes(4) + (elem + bytes(4))[:4]
                else:                                   # else at the latch's start, the rest 0
                    vm_latch = elem + bytes(8 - w)
            elif self.fmt_latch == FMT_BYTE:
                self.vmem[base + self.text_ptr % 8] = mr["y"] & 0xFF
                text_steps += 1
            else:
                buf = bytearray(8)
                pack(self.fmt_latch, mr["y"], er["y"], sa, buf)
                # only the format's bytes change (docs/microword.md, "The crossbar"): its own offset and length in
                # a slot, or, in a narrower element, at most its width from the element's start; formats 9 and
                # 13-15 write nothing
                lo, n = WRITE_BYTES.get(self.fmt_latch, (0, 0))
                if n:
                    if w == 8:
                        self.vmem[base + lo:base + lo + n] = buf[lo:lo + n]
                    else:
                        n = min(n, w)
                        self.vmem[at:at + n] = buf[lo:lo + n]
            if vname.endswith("+"):
                p.step()

        # the sequencer, on the conditions as the last cycle left them
        cc = self.cond(f["COND"])
        bank = upc >> 12
        upc_next = (bank, ((upc & 0xFFF) + 1) & 0xFFF)
        mapped = self.store.mapping[0x100 + self.job.op] if self.job else mcfile.NO_ROUTINE
        vector = self.store.mapping[self.cmd]
        seq_name = SEQ_NAMES[f["SEQ"]]
        fmt_start = None
        nb, na = self.seq.next(f["SEQ"], cc, (f["BANK"], imm), upc_next, (mapped >> 12, mapped & 0xFFF),
                               (vector >> 12, vector & 0xFFF))
        serve = seq_name == "CJV" and cc and self.host_pending
        if seq_name == "JMAP":
            self.job_pending = False
            if self.job:
                fmt_start = self.job.fmt
        if seq_name == "CJV" and cc:
            self.host_pending = False

        # the cycle's end: the registers, the flags and the latches
        self.mant.commit(mr)
        self.exp.commit(er)
        if new_sign is not None:
            self.signs[b] = new_sign
        if f["HOST"] & uw.HOST_FLAGS:
            n = mr["f"] >> (M_BITS - 1)
            if sgn == "TSTA":
                n = sa
            elif sgn == "TSTX":
                n = sa ^ sb
            elif sgn == "TSTLT":
                n = n ^ mr["ovr"]               # signed "less than" (ooap issue 46, U5)
            self.flags.update(Z=int(mr["f"] == 0), N=n, C=mr["cout"], V=mr["ovr"],
                              NORM=mr["written"] >> (M_BITS - 1), ENEG=er["f"] >> (E_BITS - 1),
                              EZERO=int(er["f"] == 0))
        sticky = 0 if hname == "CLRSTK" else self.sticky
        sticky |= lost | (mr["out_bit"] or 0)
        self.sticky = sticky
        aname = ALIGN_NAMES.get(f["ALIGN"])
        if aname == "LDMA":
            self.ma = mr["y"]
        elif aname == "LDMB":
            self.mb = mr["y"]
        if vm_latch is not None:
            self.vm_latch, self.vm_width = vm_latch, vm_width
        if vname == "LDROM":
            self.rom_index = mr["y"] & 0x1FFF
        elif vname == "LDFMT":
            self.fmt_latch = mr["y"] & 0xF
        elif vname == "LDPTR" and f["NEXT"] & 3:
            self.ptr["?ABD"[f["NEXT"] & 3]].ldptr(sext(mr["y"], M_BITS))
        if fmt_start is not None:
            self.fmt_latch = fmt_start
        if hname == "ENDEL":
            self.count = (self.count - 1) & 0xFFFF
            if self.job:
                self.job.done += 1
            if self.count == 0 and self.rows_left:      # a row's end (H4): every unit to its next row's start,
                self.rows_left -= 1                     # and "element count zero" only at the last row's end
                self.count = self.row_count
                for q in self.ptr.values():
                    q.next_row()
        self.y_latch, self.e_latch = mr["y"], er["y"]
        self.text_ptr = (self.text_ptr + text_steps) % TEXT_BYTES
        if serve:                           # CJV took the command's vector: from here on it is the command's
            self.serving = True
            self.fmt_latch = self.cmd_fmt
            self.text_ptr = 0

        if self.trace:
            fl = [self.flags["Z"], self.flags["N"], self.flags["C"], self.flags["V"], self.flags["NORM"],
                  self.flags["ENEG"], self.flags["EZERO"], self.sticky]
            flags = "".join(c if v else "." for c, v in zip(FLAG_LETTERS, fl))
            self.trace.write(f"{self.cycle:>10} {upc:04X} {word:018X} {d:010X} {ed:03X} {mr['f']:010X} "
                             f"{er['f']:03X} {flags}\n")
        self.cycle += 1
        self.upc = (nb << 12) | na

        # DONE and a job's end come at this cycle's end
        if hname == "DONE" and self.serving:
            self.serving = False
            self.status = (self.status & ~ST_BUSY) | ST_DONE | ST_IRQ
            self.busy_cycles = self.cycle - self.cmd_cycle
        elif hname == "JOBEND" and self.job:
            j = self.job
            self.replies.append((j.op, j.status, j.count if j.status < 0x44 else 0, j.first))
            self.job = None
            self.status = (self.status & ~ST_JOBS) | ST_IDLE
        return True

    def run(self, until, max_cycles=100000):
        """Run until until(card) is true, the card halts, or max_cycles pass. Returns the cycles run."""
        start = self.cycle
        while not until(self) and self.cycle - start < max_cycles:
            if not self.step():
                break
        return self.cycle - start

    def scalar(self, cmd, regsel=None, fmt=None, opbuf=None, max_cycles=100000):
        """Write a scalar command and run until its DONE. Returns BUSY's length in microcycles, or None."""
        self.command(cmd, regsel, fmt, opbuf)
        self.run(lambda c: not c.status & ST_BUSY, max_cycles)
        return None if self.status & ST_BUSY else self.busy_cycles


# -- the test vectors (contracts/vectors.md), run as a host runs them ------------------------------------------------

VEC_MAGIC = b"OOAPVEC\0"
VEC_HEADER = 128
FLD, FST, FCMP, FATAN2, FTOA, ATOF = 0x01, 0x02, 0x0C, 0x1C, 0x30, 0x31
FIXED_OPS = (0x20, 0x21, 0x22)
FMT_MBF40 = 0
FRONT_END_REFUSALS = (0x03, 0x0D, 0x44)     # E_HANDLE, E_RANGE, E_BADJOB: the front end's checks, not the microcode's


class VectorError(Exception):
    pass


def old_flags(flags):
    """The 24-byte JOB's FLAGS (ref/ and the vectors' until ooap issue 46's step 5) as (FLAGS, WIDTHS): its PACKED
    is four-byte elements for all three operands, and its bit is the 44-byte JOB's UNSIGNED, so it goes."""
    if flags & OLD_PACKED:
        return flags & ~OLD_PACKED, 0b010101
    return flags, 0


def read_vectors(path):
    """A vectors file's records: dicts of the fields a run needs, scalar or job (contracts/vectors.md)."""
    data = pathlib.Path(path).read_bytes()
    if data[:8] != VEC_MAGIC or len(data) < VEC_HEADER:
        raise VectorError(f"{path}: not a vectors file")
    hlen, rlen = struct.unpack_from("<HH", data, 10)
    count = struct.unpack_from("<I", data, 20)[0]
    recs, at = [], hlen
    for _ in range(count):
        if rlen == 0:
            n = struct.unpack_from("<I", data, at + 4)[0]
            r = data[at:at + n]
            rec = {"job": True, "op": struct.unpack_from("<H", r, 0)[0], "mode": r[2], "args": r[8:32],
                   "regs": [r[32 + 5 * i:37 + 5 * i] for i in range(8)],
                   "regs_after": [r[72 + 5 * i:77 + 5 * i] for i in range(8)], "status": r[112],
                   "done": struct.unpack_from("<H", r, 114)[0], "first": struct.unpack_from("<H", r, 116)[0],
                   "handles": []}
            h = 128
            for _ in range(r[113]):
                name, slots = struct.unpack_from("<HH", r, h)
                rec["handles"].append((name, r[h + 8:h + 8 + 8 * slots], r[h + 8 + 8 * slots:h + 8 + 16 * slots]))
                h += 8 + 16 * slots
        else:
            n = rlen
            r = data[at:at + n]
            rec = {"job": False, "op": struct.unpack_from("<H", r, 0)[0], "mode": r[2], "fmt": r[3], "a": r[4:12],
                   "b": r[12:20], "result": r[20:28], "result2": r[28:36], "errcode": r[36], "exact": r[37],
                   "result_fmt": r[38], "text": r[48:80]}
        recs.append(rec)
        at += n
    if at != len(data):
        raise VectorError(f"{path}: its lengths don't agree")
    return recs


def _scalar(card, cmd, **kw):
    if card.scalar(cmd, **kw) is None:
        raise VectorError(f"CMD ${cmd:02X}: no DONE")
    return card.errcode


def run_scalar_record(card, rec):
    """A scalar record as contracts/vectors.md says a build runs it: A into R[d] by FLD, B in OPBUF by FMT, CONTROL
    the mode, CMD, then the result stored by FST. Returns (result, second result, ERRCODE, TEXT) as the card gave
    them, in the record's shapes."""
    card.control = 0x02 | rec["mode"]
    op, fmt, d = rec["op"], rec["fmt"], 0
    none = bytes(8)
    if op in FIXED_OPS:
        err = _scalar(card, op, opbuf=rec["a"])
        return bytes(card.opbuf[:4]) + bytes(4), none, err, bytes(32)
    if op == FLD:
        err = _scalar(card, FLD, regsel=d << 4, fmt=fmt, opbuf=rec["a"])
    elif op == ATOF:
        card.text[:] = rec["text"]
        err = _scalar(card, ATOF, regsel=d << 4)
    else:
        _scalar(card, FLD, regsel=d << 4, fmt=fmt, opbuf=rec["a"])
        err = _scalar(card, op, regsel=(d << 4) | d, fmt=fmt, opbuf=rec["b"])
        if op == FCMP:
            return bytes(card.opbuf[:1]) + bytes(7), none, err, bytes(32)
        if op == FTOA:
            return none, none, err, bytes(card.text)
    err |= _scalar(card, FST, regsel=d, fmt=rec["result_fmt"], opbuf=bytes(8))
    out, out2 = bytes(card.opbuf), none
    if op == FATAN2:
        err |= _scalar(card, FST, regsel=d + 1, fmt=rec["result_fmt"], opbuf=bytes(8))
        out2 = bytes(card.opbuf)
    return out, out2, err, bytes(card.text) if op == ATOF else bytes(32)


def run_job_record(card, rec):
    """A job record: its handles placed in vector memory one after another from slot 0, R0-R7 loaded by FLD from
    MBF40 in the record's mode, the JOB run to its REPLY, then R0-R7 stored by FST to MBF40. Returns (the REPLY's
    status, done, first, R0-R7's bytes, the handles' bytes)."""
    card.control = 0x02 | rec["mode"]
    (op, flags, count, ha, aoff, hb, boff, hd, doff, stra, strb, strd, scalar, param, fmt,
     _) = struct.unpack("<BBHHHHHHHbbbBBBH", rec["args"])
    base, slot = {}, 0
    for name, before, _after in rec["handles"]:
        base[name] = slot
        card.vmem[8 * slot:8 * slot + len(before)] = before
        slot += len(before) // 8
    for i, r in enumerate(rec["regs"]):
        _scalar(card, FLD, regsel=i << 4, fmt=FMT_MBF40, opbuf=bytes(r) + bytes(3))
    packed = bool(flags & OLD_PACKED)

    def index(handle, off):
        s = base.get(handle, 0) + (off & 0x7FFF)
        return 2 * s + (off >> 15) if packed else s

    card.replies.clear()
    flags, widths = old_flags(flags)
    if card.submit_job(op, count, (index(ha, aoff), stra), (index(hb, boff), strb), (index(hd, doff), strd),
                       flags, scalar, param, fmt, widths=widths):
        card.run(lambda c: c.job is None, 1 << 24)
    if card.job is not None or len(card.replies) != 1:
        raise VectorError(f"job ${op:02X}: no REPLY")
    _, status, done, first = card.replies[0]
    regs = []
    for i in range(8):
        _scalar(card, FST, regsel=i, fmt=FMT_MBF40, opbuf=bytes(8))
        regs.append(bytes(card.opbuf[:5]))
    mem = [bytes(card.vmem[8 * base[n]:8 * base[n] + len(b)]) for n, b, _ in rec["handles"]]
    return status, done, first, regs, mem


def run_vectors(image, path):
    """Run a vectors file's records on a card booted from image, each on a fresh card. Returns (records run, the
    failures as (record number, what differed), records skipped): a record within n ulps (exactness n) and a job
    refused by the front end's own checks are skipped, as neither is the microcode's to answer bit for bit."""
    recs, failures, skipped = read_vectors(path), [], 0
    for k, rec in enumerate(recs):
        if (rec["job"] and rec["status"] in FRONT_END_REFUSALS) or (not rec["job"] and rec["exact"]):
            skipped += 1
            continue
        card = Card(image)
        try:
            if rec["job"]:
                got = run_job_record(card, rec)
                want = (rec["status"], rec["done"], rec["first"], [bytes(r) for r in rec["regs_after"]],
                        [bytes(a) for _, _, a in rec["handles"]])
            else:
                got = run_scalar_record(card, rec)
                want = (rec["result"], rec["result2"], rec["errcode"], bytes(rec["text"]))
                if rec["op"] not in (FTOA, ATOF):
                    got, want = got[:3], want[:3]
        except VectorError as e:
            failures.append((k, str(e)))
            continue
        if got != want:
            failures.append((k, f"got {_show(got)}, want {_show(want)}"))
    return len(recs) - skipped, failures, skipped


def _show(t):
    return "(" + ", ".join(v.hex() if isinstance(v, (bytes, bytearray)) else
                           ("[" + " ".join(x.hex() for x in v) + "]" if isinstance(v, list) else f"{v:#x}")
                           for v in t) + ")"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("image", type=pathlib.Path)
    ap.add_argument("--overlay", type=pathlib.Path, help="an overlay (a bank-1 .MC) to load first, as UCLOAD would")
    ap.add_argument("--cmd", help="a scalar command, CMD's byte")
    ap.add_argument("--regsel", default="0")
    ap.add_argument("--fmt", default="0")
    ap.add_argument("--opbuf", default="", help="OPBUF's bytes in hex")
    ap.add_argument("--job", help="a job operation")
    ap.add_argument("--count", default="1")
    ap.add_argument("--trace", type=pathlib.Path)
    ap.add_argument("--cycles", type=int, default=100000, help="give up after this many microcycles")
    ap.add_argument("--vectors", type=pathlib.Path, nargs="+", metavar="VEC",
                    help="run these vectors files' records instead, each against its expected result")
    args = ap.parse_args(argv)
    if args.vectors:
        try:
            image = args.image.read_bytes()
            Card(image)
        except (OSError, mcfile.LoadError) as e:
            print(f"usim.py: {args.image}: {e}", file=sys.stderr)
            return 1
        total = bad = 0
        for path in args.vectors:
            try:
                n, failures, skipped = run_vectors(image, path)
            except (OSError, VectorError) as e:
                print(f"usim.py: {path}: {e}", file=sys.stderr)
                return 1
            total, bad = total + n, bad + len(failures)
            print(f"{path}: {n - len(failures)} of {n} records bit for bit" + (f", {skipped} skipped" if skipped else ""))
            for k, what in failures[:5]:
                print(f"  record {k}: {what}")
        print(f"usim.py: {total - bad} of {total} records passed")
        return 1 if bad else 0

    def num(s):
        return int(s[1:], 16) if s.startswith("$") else int(s, 0)

    try:
        image = args.image.read_bytes()
        trace = open(args.trace, "w") if args.trace else None
        card = Card(image, trace)
    except (OSError, mcfile.LoadError) as e:
        print(f"usim.py: {args.image}: {e}", file=sys.stderr)
        return 1
    if args.overlay:
        try:
            card.store.overlay(args.overlay.read_bytes())
        except (OSError, mcfile.LoadError) as e:
            print(f"usim.py: {args.overlay}: {e}", file=sys.stderr)
            return 1
    rc = 0
    if args.cmd is not None:
        cycles = card.scalar(num(args.cmd), num(args.regsel), num(args.fmt), bytes.fromhex(args.opbuf),
                             args.cycles)
        if cycles is None:
            print(f"usim.py: no DONE in {args.cycles} microcycles", file=sys.stderr)
            rc = 1
        print(f"STATUS ${card.status:02X}  ERRCODE ${card.errcode:02X}  OPBUF {card.opbuf.hex()}  "
              f"BUSY {cycles} microcycles")
    if args.job is not None:
        if card.submit_job(num(args.job), num(args.count)):
            card.run(lambda c: c.job is None, args.cycles)
        if card.job is not None:
            print(f"usim.py: no REPLY in {args.cycles} microcycles", file=sys.stderr)
            rc = 1
        for op, status, done, first in card.replies:
            print(f"REPLY op ${op:02X} status ${status:02X} done {done} first ${first:04X}")
    if trace:
        trace.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
