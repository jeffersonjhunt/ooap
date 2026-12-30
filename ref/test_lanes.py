"""ref.lanes against ref.jobs: the lane unit's slot at a time against the same job's elements one at a time."""

import random
import unittest
from fractions import Fraction

from ref import exact as x
from ref import jobs as J
from ref import lanes as L

FMTS = ((8, x.INT8, J.W1, False), (16, x.INT16, J.W2, False), (32, x.INT32, J.W4, False), (32, x.FIXED, J.W4, True))


def edges(w, unsigned):
    if unsigned:
        return [0, 1, 2, (1 << w) - 1, (1 << w) - 2, 1 << (w - 1), (1 << (w - 1)) - 1, 3]
    lo, hi = -(1 << (w - 1)), (1 << (w - 1)) - 1
    return [0, 1, -1, lo, lo + 1, hi, hi - 1, 2]


def slots(rng, w, unsigned):
    """Slots of edges (every lane pairing an edge with another) and random lanes."""
    e = edges(w, unsigned)
    n = 64 // w
    out = []
    for shift in range(len(e)):
        out.append(L.slot_of([e[(i + shift) % len(e)] for i in range(n)], w))
    for _ in range(6):
        out.append(rng.getrandbits(64))
    return out


def by_job(op, fmt, code, flags, a, b, regs, param, b_handle=2):
    """The same operation as a job over one slot of each operand: (D's slot, status, first, R0-R7)."""
    n = 64 // {J.W1: 8, J.W2: 16, J.W4: 32}[code]
    mem = {1: bytearray(a.to_bytes(8, "little")), 2: bytearray(b.to_bytes(8, "little")), 3: bytearray(8)}
    job = J.Job(op, flags, count=n, a=1, b=b_handle, d=3, scalar=0, param=param, fmt=fmt,
                widths=J.widths(code, code, code))
    reply, after = J.run(job.pack(), 0, regs, mem)
    return int.from_bytes(mem[3], "little"), reply.status, reply.first, after


class Lanes(unittest.TestCase):
    """ref_lanes_match_elements. What it really cross-checks is the word-level operations, where ref.lanes works on
    the whole packed slot with masks and carries of its own: VCOPY, VFILL, VADD, VSUB, VNEG, VABS, VMIN2, VMAX2, VAVG,
    VCMP, VSEL, the shifts by PARAM, and VAND, VOR and VXOR. The rest share ref.jobs' helpers lane by lane
    (run_elements: VMUL, VSCALE, SAXPY, VLERP, VCLAMP, VRAMP and VRAND by int_mul, fit_int, scale_product and
    xorshift32; the shifts by B by ref.lanes' shift, one lane at a time; the reductions' sums by fit_int), so for them
    it checks the packing, the lanes' order and the first lane flagged, not the arithmetic (R58-4)."""

    BINARY = (J.VADD, J.VSUB, J.VMUL, J.VMIN2, J.VMAX2, J.VAVG, J.VCMP, J.VAND, J.VOR, J.VXOR, J.VSEL)
    UNARY = (J.VCOPY, J.VABS, J.VNEG)
    REGS = (J.VFILL, J.VSCALE, J.SAXPY, J.VLERP, J.VCLAMP, J.VRAMP)

    def cases(self):
        rng = random.Random(46)
        for w, fmt, code, fixed in FMTS:
            for uns in ((False,) if fixed else (False, True)):
                for sat in (False, True):
                    flags = (J.UNSIGNED if uns else 0) | (J.SAT if sat else 0)
                    yield rng, w, fmt, code, fixed, uns, flags

    def test_ref_lanes_match_elements(self):
        # guards: a lane operation on a packed slot differing from the same operation done one element at a time:
        # a carry or a saturation crossing a lane's edge, a mask spread to the wrong lanes, a shift's bits leaking
        # into the next lane
        for rng, w, fmt, code, fixed, uns, flags in self.cases():
            ss = slots(rng, w, uns)
            pairs = [(a, b) for a in ss for b in ss[::3]]
            e = edges(w, uns)
            regs_sets = [(e[0], e[3]), (e[2], e[5]), (e[3], e[1]), (rng.choice(e), rng.choice(e))]
            for op in self.BINARY + self.UNARY + self.REGS + J.SHIFTS + (J.VRAND,):
                if fixed and op in (J.VDIV,):
                    continue
                params = [0]
                if op == J.VCMP:
                    params = [0, 1, 2, 3, 4]
                elif op in (J.VMUL, J.VSCALE, J.SAXPY, J.VLERP) and not fixed:
                    params = [0, 3, w - 1 | 0x20]
                elif op in J.SHIFTS:
                    params = [0, 1, w // 2, w - 1, w, w + 3]
                flag_sets = [flags | J.ACC] if op == J.SAXPY else []
                flag_sets.append(flags)
                for fl in flag_sets:
                    for param in params:
                        for ra, rb in regs_sets if op in self.REGS + (J.VSEL, J.VRAND) else [(0, 0)]:
                            if op == J.VCLAMP and ra > rb:
                                ra, rb = rb, ra
                            if op == J.VRAND:
                                ra = rng.getrandbits(32) if ra else 0
                            regs = [Fraction(ra, 65536 if fixed and op != J.VRAND else 1),
                                    Fraction(rb, 65536 if fixed else 1)] + [Fraction(0)] * 6
                            for a, b in (pairs if op in self.BINARY else [(a, 0) for a in ss]):
                                with self.subTest(op=op, w=w, fixed=fixed, flags=fl, param=param, a=hex(a),
                                                  b=hex(b), regs=(ra, rb)):
                                    want = by_job(op, fmt, code, fl, a, b, regs, param,
                                                  0 if op in J.SHIFTS else 2)
                                    if op == J.VRAND:
                                        got, state, _ = L.run(op, w, a, b, fl, param, (ra,), fixed)
                                        self.assertEqual((got, Fraction(state)), (want[0], want[3][0]))
                                        continue
                                    got, f, first = L.run(op, w, a, b, fl, param, (ra, rb), fixed)
                                    status = J.E_OVF if f & x.OVF else 0
                                    self.assertEqual((got, status, J.JR_NONE if first is None else first),
                                                     want[:3])
            # the shifts by B's lanes, and the reductions across lanes then slots
            for op in J.SHIFTS:
                for a, b in pairs[:40]:
                    b = L.slot_of([v % (w + 3) for v in L.lanes_of(b, w, False)], w)
                    with self.subTest(op=op, w=w, by="B", a=hex(a), b=hex(b)):
                        got, f, first = L.run_elements(op, w, a, b, flags, 0, (), fmt)
                        want = by_job(op, fmt, code, flags, a, b, [Fraction(0)] * 8, 0)
                        self.assertEqual((got, J.E_OVF if f else 0, J.JR_NONE if first is None else first),
                                         want[:3])
            for op in (J.VSUM, J.VDOT, J.VMAX, J.VMIN):
                run = ss[:4]
                bs = ss[4:8]
                n = 64 // w
                mem = {1: bytearray(b"".join(s.to_bytes(8, "little") for s in run)),
                       2: bytearray(b"".join(s.to_bytes(8, "little") for s in bs))}
                job = J.Job(op, flags, count=4 * n, a=1, b=2 if op == J.VDOT else 0, scalar=0, fmt=fmt,
                            widths=J.widths(code, code))
                with self.subTest(op=op, w=w, fixed=fixed, flags=flags):
                    reply, after = J.run(job.pack(), 0, [Fraction(0)] * 8, mem)
                    v, at, f = L.reduce(op, w, run, flags, 0, fixed, bs)
                    self.assertEqual((J.int_value(fmt, v), J.E_OVF if f else 0), (after[0], reply.status))
                    if at is not None:
                        self.assertEqual(Fraction(at), after[1])


if __name__ == "__main__":
    unittest.main()
