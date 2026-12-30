"""ref.lanes: the lane unit (ooap issue 46, H1, D5), a 64-bit slot at a time.

The lane unit runs the "L" operations of contracts/host.md's "Job operations" on the integer formats and FIXED: one
slot of vector memory, 8 lanes of 8 bits, 4 of 16 or 2 of 32, in one step. Its results are ref.jobs', element by
element: a slot's lanes are a job's elements in index order, lane 0 the slot's low bytes. This module computes them
as the hardware does, on the whole 64-bit word: adds and subtracts with the carries cut at each lane's edge, each
lane's overflow and carry found from its top bits, saturation and selection by masks spread across a lane, shifts
by masks, and compares by a biased subtract's borrows. The multiplier's products are lane by lane (its DSP blocks
are), and so are the operations that read the registers (VRAMP, VRAND). `ref/test_lanes.py` holds each against
ref.jobs.

    slot, flags, first = run(op, width, a, b=0, flags=0, param=0, regs=(), fixed=False, index=0)

- op: the job operation (ref.jobs' numbers); width: the lane width in bits, 8, 16 or 32; a, b: the source slots as
  64-bit integers; flags: JOB's FLAGS (SAT, UNSIGNED, ACC); param: PARAM; regs: the integers R[s] onward give the
  operation (as ref.jobs reads them); fixed: 32-bit lanes hold FIXED; index: the slot's first element's number
  (VRAMP's i).
- It returns the result slot, the exceptions ORed, and the first lane with one (or None). VRAND returns its state
  in place of flags' second use: (slot, state, None). The reductions are reduce().
"""

from ref import exact as x
from ref import jobs as J

M64 = (1 << 64) - 1


def masks(w):
    """Each lane's top bit (H), its low bit (L) and its all-ones (ONES), for lanes of w bits."""
    lanes = 64 // w
    low = sum(1 << (w * i) for i in range(lanes))
    return low << (w - 1), low, low * ((1 << w) - 1)


def spread(bits, w):
    """A mask with each lane's top bit set or clear made into the whole lane set or clear."""
    h, low, ones = masks(w)
    return ((bits & h) >> (w - 1)) * ((1 << w) - 1)


def lanes_of(slot, w, signed=True):
    """The slot's lanes as integers, lane 0 first."""
    out = []
    for i in range(64 // w):
        v = slot >> (w * i) & ((1 << w) - 1)
        out.append(v - (1 << w) if signed and v >> (w - 1) else v)
    return out


def slot_of(vals, w):
    s = 0
    for i, v in enumerate(vals):
        s |= (v & ((1 << w) - 1)) << (w * i)
    return s


def _first(bits, w):
    """The first lane whose top bit is set in bits, or None."""
    h, _, _ = masks(w)
    bits &= h
    if not bits:
        return None
    return ((bits & -bits).bit_length() - 1) // w


def add(a, b, w):
    """A + B in every lane, the carries cut at each lane's edge: (sum, signed overflow, unsigned carry), the last
    two as each lane's top bit."""
    h, _, _ = masks(w)
    r = ((a & ~h) + (b & ~h)) & M64 ^ ((a ^ b) & h)
    ov = ~(a ^ b) & (a ^ r) & h
    carry = ((a & b) | ((a | b) & ~r)) & h
    return r, ov, carry


def sub(a, b, w):
    """A - B in every lane: (difference, signed overflow, unsigned borrow)."""
    h, _, _ = masks(w)
    r = ((a | h) - (b & ~h)) & M64 ^ ((a ^ ~b) & h)
    ov = (a ^ b) & (a ^ r) & h
    borrow = ((~a & b) | (~(a ^ b) & r)) & h
    return r, ov, borrow


def _sat_value(neg, w, unsigned):
    """Each lane's saturation, by the mask `neg` (a lane set: toward the bottom of the range)."""
    h, _, ones = masks(w)
    if unsigned:
        return ~neg & ones
    return (neg & h) | (~neg & ones & ~h)


def add_sat(a, b, w, unsigned, sat):
    """VADD: wrapped, or with SAT each overflowing lane held to its range. (slot, flags' lanes)."""
    r, ov, carry = add(a, b, w)
    bad = carry if unsigned else ov
    if not sat:
        return r, 0
    m = spread(bad, w)
    neg = 0 if unsigned else spread(a, w)         # a signed overflow has A's sign
    return (r & ~m | _sat_value(neg, w, unsigned) & m) & M64, bad


def sub_sat(a, b, w, unsigned, sat):
    r, ov, borrow = sub(a, b, w)
    bad = borrow if unsigned else ov
    if not sat:
        return r, 0
    m = spread(bad, w)
    neg = spread(borrow, w) if unsigned else spread(a, w)   # unsigned: a borrow goes to 0
    return (r & ~m | _sat_value(neg, w, unsigned) & m) & M64, bad


def less(a, b, w, unsigned):
    """Each lane's A < B, as its top bit: the borrow of A - B, signed lanes biased by their top bit first."""
    h, _, _ = masks(w)
    if not unsigned:
        a, b = a ^ h, b ^ h
    return sub(a, b, w)[2]


def zero(v, w):
    """Each lane that is 0, as its top bit."""
    h, _, _ = masks(w)
    t = (v & ~h & M64) + (~h & M64)                # a lane's low bits not all 0 carry into its top bit
    return ~(t | v) & h


def select(m, a, b):
    """A where the lane mask m is set, else B."""
    return (a & m | b & ~m) & M64


def avg(a, b, w, unsigned):
    """(A + B) >> 1 in each lane, which never overflows: (a & b) + ((a ^ b) >> 1), signed lanes biased."""
    h, low, _ = masks(w)
    if not unsigned:
        a, b = a ^ h, b ^ h
    t = ((a ^ b) >> 1) & ~h
    r = add(a & b, t, w)[0]
    return r ^ h if not unsigned else r


def shift(a, n, w, op, unsigned, sat):
    """VSHL, VSAR and VSHR by one amount n in every lane: by masks, the bits shifted out of a lane cut away. VSHL's
    saturation, per lane, where the bits shifted out aren't all the result's sign. (slot, flags' lanes)."""
    h, low, ones = masks(w)
    if n >= w:
        if op == J.VSAR and not unsigned:
            return spread(a, w), 0
        if op == J.VSHL and sat:
            nz = ~zero(a, w) & h
            m = spread(nz, w)
            neg = 0 if unsigned else spread(a, w)
            return _sat_value(neg, w, unsigned) & m, nz
        return 0, 0
    keep = (((1 << w) - 1) >> n) * low           # each lane's bits that survive a right shift
    if op == J.VSHR or (op == J.VSAR and unsigned):
        return (a >> n) & keep, 0
    if op == J.VSAR:
        fill = spread(a, w) & ~keep & ones
        return (a >> n) & keep | fill, 0
    r = (a << n) & (keep << n) & M64
    if not sat:
        return r, 0
    # the bits shifted out, with the result's top bit, must be all equal (signed) or all 0 (unsigned)
    bad = 0
    out = []
    for i, v in enumerate(lanes_of(a, w, not unsigned)):
        lo_, hi_ = (0, (1 << w) - 1) if unsigned else (-(1 << w - 1), (1 << w - 1) - 1)
        if not lo_ <= v << n <= hi_:
            bad |= 1 << (w * i + w - 1)
    m = spread(bad, w)
    neg = 0 if unsigned else spread(a, w)
    return select(m, _sat_value(neg, w, unsigned), r), bad


DOP_WIDTHS = {0: 8, 1: 16, 2: 32}                  # DOP's +1 bits 1-0; 3 is E_BADJOB
DOP_SAT, DOP_UNSIGNED, DOP_CONST, DOP_FIXED = 0x04, 0x08, 0x10, 0x20


def dop_badjob(mode):
    """True when DOP's +1 (contracts/host.md, "The direct mode") is E_BADJOB: a lane width code of 3, bits 7-6 set,
    or FIXED on lanes narrower than 32 bits or with UNSIGNED."""
    if mode & 0xC0 or (mode & 3) not in DOP_WIDTHS:
        return True
    return bool(mode & DOP_FIXED) and (DOP_WIDTHS[mode & 3] != 32 or bool(mode & DOP_UNSIGNED))


def run(op, width, a, b=0, flags=0, param=0, regs=(), fixed=False, index=0):
    """One slot through the lane unit (the module's docstring). FIXED lanes are 32 bits: on narrower ones a DOP is
    E_BADJOB (dop_badjob), and so is this call."""
    if fixed and width != 32:
        raise ValueError("FIXED lanes are 32 bits: E_BADJOB")
    w = width
    uns, sat = bool(flags & J.UNSIGNED), bool(flags & J.SAT)
    fmt = x.FIXED if fixed else {8: x.INT8, 16: x.INT16, 32: x.INT32}[w]
    h, low, ones = masks(w)
    bad = 0
    if op == J.VCOPY:
        r = a
    elif op == J.VFILL:
        r = (regs[0] & ((1 << w) - 1)) * low
    elif op == J.VADD:
        r, bad = add_sat(a, b, w, uns, sat)
    elif op == J.VSUB:
        r, bad = sub_sat(a, b, w, uns, sat)
    elif op == J.VNEG:
        r, bad = sub_sat(0, a, w, uns, sat)        # 0 - MIN overflows with 0's sign: MAX with SAT
    elif op == J.VABS:
        if uns:
            r = a
        else:
            neg = spread(a, w)
            n, nb = sub_sat(0, a, w, False, sat)
            r, bad = select(neg, n, a), nb & neg
    elif op in (J.VMIN2, J.VMAX2):
        lt = spread(less(a, b, w, uns), w)
        r = select(lt, a, b) if op == J.VMIN2 else select(lt, b, a)
    elif op == J.VAVG:
        r = avg(a, b, w, uns)
    elif op == J.VCMP:
        lt, gt = spread(less(a, b, w, uns), w), spread(less(b, a, w, uns), w)
        eq = spread(zero(a ^ b, w), w)
        low_p = param & 0xFF
        if low_p == 0 and fixed:                   # FIXED: -1.0 and 1.0, raw -65,536 and 65,536 (R58-2)
            r = (lt & (low * 0xFFFF0000)) | (gt & (low << 16))
        elif low_p == 0:
            r = lt | (gt & low)                    # -1 is all ones, 1 the low bit
        else:
            r = {1: lt, 2: lt | eq, 3: eq, 4: ~eq & ones}[low_p]
    elif op == J.VSEL:
        r = select(spread(~zero(b, w) & h, w), a, (regs[0] & ((1 << w) - 1)) * low)
    elif op in J.SHIFTS:
        if b:
            raise ValueError("a shift by B's lanes is lane by lane: run_elements")
        r, bad = shift(a, param & 0xFF, w, op, uns, sat)
    elif op in (J.VAND, J.VOR, J.VXOR):
        r = a & b if op == J.VAND else a | b if op == J.VOR else a ^ b
    else:
        return run_elements(op, w, a, b, flags, param, regs, fmt, index)
    flagged = bad & h
    return r & M64, (x.OVF if flagged else 0), _first(flagged, w)


def run_elements(op, w, a, b, flags, param, regs, fmt, index=0):
    """The lane unit's multiplier and its register-fed operations, lane by lane (each lane its own DSP block):
    VMUL, VSCALE, SAXPY, VLERP, VCLAMP, VRAMP, VRAND, and the shifts by B."""
    uns, sat = bool(flags & J.UNSIGNED), bool(flags & J.SAT)
    va, vb = lanes_of(a, w, not uns), lanes_of(b, w, not uns)
    out, flagged, first = [], 0, None
    state = regs[0] if op == J.VRAND else None
    for i, (p, q) in enumerate(zip(va, vb)):
        f = 0
        if op == J.VMUL:
            n, f = J.int_mul(p, q, fmt, uns, sat, param)
        elif op == J.VSCALE:
            n, f = J.int_mul(regs[0], p, fmt, uns, sat, param)
        elif op == J.SAXPY:
            if flags & J.ACC:
                n, f = J.fit_int(J.scale_product(regs[0] * p, fmt, param) + q, fmt, uns, sat)
            else:
                t, f = J.int_mul(regs[0], p, fmt, uns, sat, param)
                n, f2 = J.fit_int(t + q, fmt, uns, sat)
                f |= f2
        elif op == J.VLERP:
            n, f = J.fit_int(p + J.scale_product(regs[0] * (q - p), fmt, param), fmt, uns, sat)
        elif op == J.VCLAMP:
            n = regs[0] if p < regs[0] else regs[1] if p > regs[1] else p
        elif op == J.VRAMP:
            n, f = J.fit_int(regs[0] + (index + i) * regs[1], fmt, uns, sat)
        elif op == J.VRAND:
            state = J.xorshift32(state)
            n = state
        elif op in J.SHIFTS:
            r, bad = shift(p & ((1 << w) - 1), q & ((1 << w) - 1), w, op, uns, sat)
            n, f = r, (x.OVF if bad else 0)
        else:
            raise ValueError(f"the lane unit has no operation {op:#04x}")
        out.append(n)
        flagged |= f
        if f and first is None:
            first = i
    if op == J.VRAND:
        return slot_of(out, w), state, None
    return slot_of(out, w), flagged, first


def reduce(op, w, slots, flags=0, param=0, fixed=False, b_slots=()):
    """VSUM, VDOT, VMAX and VMIN over slots: lane by lane into each lane's own sum (or best), then across the lanes,
    as host.md's VSUM says. The sums are exact, so their order doesn't change them, then shifted (VDOT) and held to
    the format once; the best keeps the first element on a tie. (value, element number, flags)."""
    uns, sat = bool(flags & J.UNSIGNED), bool(flags & J.SAT)
    fmt = x.FIXED if fixed else {8: x.INT8, 16: x.INT16, 32: x.INT32}[w]
    n = 64 // w
    if op in (J.VSUM, J.VDOT):
        lane = [0] * n
        for si, s in enumerate(slots):
            vals = lanes_of(s, w, not uns)
            other = lanes_of(b_slots[si], w, not uns) if op == J.VDOT else [1] * n
            for i in range(n):
                p = vals[i] * other[i]
                lane[i] += (p >> 16) if (fixed and op == J.VDOT) else p
        t = sum(lane)
        if op == J.VDOT and not fixed:
            t = J.scale_product(t, x.INT32, param)
        v, f = J.fit_int(t, fmt, uns, sat)
        return v, None, f
    best = [None] * n
    for si, s in enumerate(slots):
        for i, v in enumerate(lanes_of(s, w, not uns)):
            e = si * n + i
            if best[i] is None or (v > best[i][0] if op == J.VMAX else v < best[i][0]):
                best[i] = (v, e)
    cands = [c for c in best if c is not None]
    if op == J.VMAX:
        v = max(c[0] for c in cands)
    else:
        v = min(c[0] for c in cands)
    return v, min(c[1] for c in cands if c[0] == v), 0
