"""ref.jobs's tests: what a job could really get wrong (AP7; host 0.4's 44-byte JOB). The element order where it
changes the bits, strides over 4-byte elements, COMPLEX's arithmetic, the run check that refuses with E_RANGE and
writes nothing, and the integer rules (ooap issue 46).
(tools/test_vecgen.py holds the job vectors to this model; tools/check.sh's self-check makes them again.)

    python3 -m unittest discover -s ref -t .
"""

import unittest
from fractions import Fraction as F

from ref import exact as x
from ref import jobs as J

NE = x.ROUND


W4 = J.widths(J.W4, J.W4, J.W4)                    # every operand's elements 4 bytes: host 0.3's PACKED


def handle(fmt, values, slots, packed=False, fill=0xA5):
    unit = 4 if packed else 8
    b = bytearray([fill]) * (slots * 8)
    for i, v in enumerate(values):
        e = x.encode(fmt, v)[:x.FORMAT_BYTES[fmt]]
        b[i * unit:i * unit + len(e)] = e
    return b


def element(mem, fmt, index, packed=False):
    unit = 4 if packed else 8
    return x.decode(fmt, bytes(mem[index * unit:index * unit + x.FORMAT_BYTES[fmt]]))


REGS = [F(0)] * 8


class ElementOrder(unittest.TestCase):
    """A sum is the one its order makes: 1, then seven halves of its last bit, stays 1 (each a tie to even); the
    other way round the halves add up first and reach it."""

    def test_an_acc_sum_follows_the_stride(self):
        u = F(1, 2 ** 32)
        mem = {1: handle(x.MBF40, [F(1)] + [u] * 7, 8)}
        forward = J.Job(J.VSUM, J.ACC, count=8, a=1, scalar=2, fmt=x.MBF40)
        backward = J.Job(J.VSUM, J.ACC, count=8, a=1, aoff=7, stra=-1, scalar=2, fmt=x.MBF40)
        r1, regs1 = J.run(forward.pack(), NE, REGS, mem)
        r2, regs2 = J.run(backward.pack(), NE, REGS, mem)
        self.assertEqual((r1.status, r1.done, r1.first), (0, 8, J.JR_NONE))
        self.assertEqual(regs1[2], F(1))
        self.assertEqual(regs2[2], 1 + 8 * u)
        # each is the scalar FADD, element by element, in that order
        for order, got in ((range(8), regs1[2]), (range(7, -1, -1), regs2[2])):
            acc = F(0)
            for k in order:
                acc, _ = x.fadd(acc, element(mem[1], x.MBF40, k), NE)
            self.assertEqual(got, acc)

    def test_an_overlapping_result_is_read_by_the_next_element(self):
        # D one element past A: each element adds B to what the one before it wrote, a running sum
        mem = {1: handle(x.MBF40, [F(1), F(0), F(0), F(0)], 4), 2: handle(x.MBF40, [F(10), F(20), F(30)], 4)}
        J.run(J.Job(J.VADD, count=3, a=1, b=2, d=1, doff=1, fmt=x.MBF40).pack(), NE, REGS, mem)
        self.assertEqual([element(mem[1], x.MBF40, k) for k in range(4)], [1, 11, 31, 61])


class StridesAndPacked(unittest.TestCase):
    def test_halves_and_strides(self):
        # 4-byte elements: A from element 1, every other element; B backwards from element 7; D forwards from 2
        a = [F(k) for k in range(8)]
        b = [F(100 * k) for k in range(8)]
        mem = {1: handle(x.MBF32, a, 4, True), 2: handle(x.MBF32, b, 4, True), 3: handle(x.MBF32, [], 4, True)}
        job = J.Job(J.VADD, count=3, a=1, aoff=1, stra=2, b=2, boff=7, strb=-1, d=3, doff=2, strd=1, fmt=x.MBF32,
                    widths=W4)
        reply, _ = J.run(job.pack(), x.SINGLE, REGS, mem)
        self.assertEqual((reply.status, reply.done), (0, 3))
        self.assertEqual([element(mem[3], x.MBF32, i, True) for i in (2, 3, 4)], [1 + 700, 3 + 600, 5 + 500])
        # what wasn't an element's is as it was
        self.assertEqual(bytes(mem[3][0:8]) + bytes(mem[3][20:32]), b"\xa5" * 20)

    def test_packed_refuses_a_format_wider_than_a_half(self):
        mem = {1: handle(x.MBF40, [F(1)], 2), 3: handle(x.MBF40, [], 2)}
        job = J.Job(J.VCOPY, count=1, a=1, d=3, fmt=x.MBF40, widths=W4)
        self.assertEqual(J.run(job.pack(), 0, REGS, mem)[0].status, J.E_BADJOB)


class Complex(unittest.TestCase):
    def test_a_product_and_its_accumulated_sum(self):
        # (1 + 2i)(3 + 4i) = -5 + 10i, (2 - i)(1 + i) = 3 + i; ACC sums them into R6, R7
        mem = {1: handle(x.MBF40, [F(1), F(2), F(2), F(-1)], 4), 2: handle(x.MBF40, [F(3), F(4), F(1), F(1)], 4),
               3: handle(x.MBF40, [], 4)}
        job = J.Job(J.VMUL, J.COMPLEX | J.ACC, count=2, a=1, b=2, d=3, scalar=6, fmt=x.MBF40)
        reply, regs = J.run(job.pack(), 0, [F(0)] * 6 + [F(1), F(1)], mem)
        self.assertEqual((reply.status, reply.done), (0, 2))
        self.assertEqual([element(mem[3], x.MBF40, k) for k in range(4)], [-5, 10, 3, 1])
        self.assertEqual(regs[6:], [1 - 5 + 3, 1 + 10 + 1])

    def test_a_butterfly_pass(self):
        # one pass over two points: x0 + w x1, x0 - w x1, with w = i
        mem = {1: handle(x.MBF40, [F(1), F(2), F(3), F(4)], 4), 2: handle(x.MBF40, [F(0), F(1)], 2)}
        J.run(J.Job(J.FFTPASS, count=2, a=1, b=2, d=1, fmt=x.MBF40).pack(), NE, REGS, mem)
        self.assertEqual([element(mem[1], x.MBF40, k) for k in range(4)], [1 - 4, 2 + 3, 1 + 4, 2 - 3])

    def test_complex_where_the_operation_has_none_is_badjob(self):
        mem = {1: handle(x.MBF40, [F(1), F(1)], 2), 2: handle(x.MBF40, [F(1), F(1)], 2), 3: handle(x.MBF40, [], 2)}
        job = J.Job(J.VDIV, J.COMPLEX, count=1, a=1, b=2, d=3, fmt=x.MBF40)
        self.assertEqual(J.run(job.pack(), 0, REGS, mem)[0].status, J.E_BADJOB)


class TheRunCheck(unittest.TestCase):
    def test_a_run_one_past_its_handle_is_refused_and_nothing_is_written(self):
        mem = {1: handle(x.MBF40, [F(k) for k in range(4)], 4), 3: handle(x.MBF40, [], 4)}
        before = {h: bytes(b) for h, b in mem.items()}
        for job in (J.Job(J.VCOPY, count=5, a=1, d=3, fmt=x.MBF40),                    # past the end
                    J.Job(J.VCOPY, count=3, a=1, aoff=1, stra=-1, d=3, fmt=x.MBF40),    # before the start
                    J.Job(J.VCOPY, count=2, a=1, stra=1, d=3, doff=1, strd=3, fmt=x.MBF40)):
            reply, regs = J.run(job.pack(), 0, REGS, mem)
            self.assertEqual((reply.status, reply.done, reply.first), (J.E_RANGE, 0, J.JR_NONE))
            self.assertEqual({h: bytes(b) for h, b in mem.items()}, before)
        # the same runs one element shorter fit, and run
        for job in (J.Job(J.VCOPY, count=4, a=1, d=3, fmt=x.MBF40),
                    J.Job(J.VCOPY, count=2, a=1, aoff=1, stra=-1, d=3, fmt=x.MBF40)):
            self.assertEqual(J.run(job.pack(), 0, REGS, mem)[0].status, 0)

    def test_badjob_comes_before_a_missing_handle_and_that_before_the_range(self):
        mem = {1: handle(x.MBF40, [], 2)}
        self.assertEqual(J.run(J.Job(J.VCOPY, 0x01, count=9, a=7, d=1).pack(), 0, REGS, mem)[0].status, J.E_BADJOB)
        self.assertEqual(J.run(J.Job(J.VCOPY, count=9, a=7, d=1).pack(), 0, REGS, mem)[0].status, J.E_HANDLE)


class Exceptions(unittest.TestCase):
    def test_the_job_runs_on_and_the_reply_names_the_first(self):
        # 1/1, 1/0 (DZ), -2/4, 1/0 again: every element written; the first exception is element 1's
        mem = {1: handle(x.MBF40, [F(1), F(1), F(-2), F(1)], 4), 2: handle(x.MBF40, [F(1), F(0), F(4), F(0)], 4),
               3: handle(x.MBF40, [], 4)}
        reply, _ = J.run(J.Job(J.VDIV, count=4, a=1, b=2, d=3, fmt=x.MBF40).pack(), NE, REGS, mem)
        self.assertEqual((reply.status, reply.done, reply.first), (J.E_DZ, 4, 1))
        self.assertEqual([element(mem[3], x.MBF40, k) for k in range(4)],
                         [1, x.max_value(32), F(-1, 2), x.max_value(32)])


def ints(fmt, values, unsigned=False):
    """A handle of integer elements, each its format's width: their bytes, padded to whole slots with FILL."""
    n = x.FORMAT_BYTES[fmt]
    b = b"".join((v & ((1 << 8 * n) - 1)).to_bytes(n, "little") for v in values)
    return bytearray(b + b"\xa5" * (-len(b) % 8))


def read_ints(mem, fmt, count, unsigned=False):
    n = x.FORMAT_BYTES[fmt]
    return [int.from_bytes(mem[i * n:i * n + n], "little", signed=not unsigned) for i in range(count)]


WIDTH = {x.INT8: J.W1, x.INT16: J.W2, x.INT32: J.W4, x.FIXED: J.W4}


class IntegerRules(unittest.TestCase):
    """The integer formats' arithmetic (contracts/host.md, "Integer arithmetic"), each answer worked here from the
    true result by two's complement's own rule, independent of ref.jobs's code."""

    @staticmethod
    def limits(fmt, unsigned):
        bits = 8 * x.FORMAT_BYTES[fmt]
        return (0, 2 ** bits - 1) if unsigned else (-2 ** (bits - 1), 2 ** (bits - 1) - 1)

    def edges(self, fmt, unsigned):
        lo, hi = self.limits(fmt, unsigned)
        return sorted({0, 1, 2, lo, lo + 1, hi, hi - 1} | ({hi // 2, hi // 2 + 1} if unsigned else {-1}))

    def one(self, op, fmt, a, b, flags, param=0, bh=2):
        w = WIDTH[fmt]
        mem = {1: ints(fmt, [a]), 2: ints(fmt, [b]), 3: ints(fmt, [0])}
        job = J.Job(op, flags, count=1, a=1, b=bh, d=3, fmt=fmt, param=param, widths=J.widths(w, w, w))
        reply, _ = J.run(job.pack(), 0, REGS, mem)
        return read_ints(mem[3], fmt, 1, bool(flags & J.UNSIGNED))[0], reply.status

    def test_ref_int_wrap_and_sat(self):
        for fmt, unsigned in ((x.INT8, False), (x.INT8, True), (x.INT16, False), (x.INT16, True), (x.INT32, False),
                              (x.INT32, True), (x.FIXED, False)):
            lo, hi = self.limits(fmt, unsigned)
            span = hi - lo + 1
            for sat in (False, True):
                flags = (J.UNSIGNED if unsigned else 0) | (J.SAT if sat else 0)
                ops = ((J.VADD, lambda a, b: a + b), (J.VSUB, lambda a, b: a - b),
                       (J.VMUL, (lambda a, b: (a * b) >> 16) if fmt == x.FIXED else (lambda a, b: a * b)))
                if fmt != x.FIXED:                  # FIXED's divide is FixedDiv's, test_ref_fixeddiv_no_answer_cases
                    ops += ((J.VDIV, None),)
                for op, true in ops:
                    for a in self.edges(fmt, unsigned):
                        for b in self.edges(fmt, unsigned):
                            with self.subTest(fmt=fmt, unsigned=unsigned, sat=sat, op=op, a=a, b=b):
                                if op == J.VDIV and b == 0:
                                    want = (hi if a > 0 else lo if a < 0 else 0, J.E_DZ)
                                else:
                                    t = (abs(a) // abs(b) * (1 if (a < 0) == (b < 0) else -1)) if op == J.VDIV \
                                        else true(a, b)
                                    if lo <= t <= hi:
                                        want = (t, 0)
                                    elif sat:
                                        want = (lo if t < lo else hi, J.E_OVF)
                                    else:
                                        want = ((t - lo) % span + lo, 0)
                                self.assertEqual(self.one(op, fmt, a, b, flags), want)
                # the shifts, by PARAM and by B: VSHL's true result a x 2^n held as the others are; VSAR's and VSHR's
                # never overflow (VSHR shifts the bits unsigned)
                bits = 8 * x.FORMAT_BYTES[fmt]
                for op in (J.VSHL, J.VSAR, J.VSHR):
                    for a in self.edges(fmt, unsigned):
                        for n in (0, 1, bits // 2, bits - 1, bits, bits + 5):
                            for by_b in (False, True):
                                with self.subTest(fmt=fmt, unsigned=unsigned, sat=sat, op=op, a=a, n=n, by_b=by_b):
                                    if op == J.VSHL:
                                        t = a * 2 ** n
                                    elif op == J.VSAR:
                                        t = a // 2 ** n
                                    else:
                                        t = (a % 2 ** bits) // 2 ** n
                                    if lo <= t <= hi:
                                        want = (t, 0)
                                    elif sat and op == J.VSHL:
                                        want = (lo if t < lo else hi, J.E_OVF)
                                    else:
                                        want = ((t - lo) % span + lo, 0)
                                    got = self.one(op, fmt, a, n, flags, bh=2) if by_b else \
                                        self.one(op, fmt, a, 0, flags, param=n, bh=0)
                                    self.assertEqual(got, want)


class MultiplyAccumulate(unittest.TestCase):
    """VDOT and SAXPY with ACC on the integer formats: the products summed exactly (16 guard bits), then PARAM's
    shift, then one wrap or saturation at the end; FIXED's products each FixedMul's."""

    def vdot(self, fmt, a, b, flags=0, param=0, r0=0):
        w = WIDTH[fmt]
        mem = {1: ints(fmt, a), 2: ints(fmt, b)}
        job = J.Job(J.VDOT, flags, count=len(a), a=1, b=2, fmt=fmt, param=param, widths=J.widths(w, w))
        reply, regs = J.run(job.pack(), 0, [F(r0)] + REGS[1:], mem)
        return regs[0], reply.status

    def test_ref_mac_guard_and_shift(self):
        big = -2 ** 15                              # INT16's most negative: each product 2^30
        # eight products of 2^30 sum to 2^33, past 32 bits; shifted 20 it is 8,192, inside INT16
        self.assertEqual(self.vdot(x.INT16, [big] * 8, [big] * 8, param=20), (8192, 0))
        # INT32: four products of 2^62 sum to 2^64, past 64 bits (a 64-bit sum would be 0); shifted 31 it is 2^33,
        # which SAT holds to INT32's largest, with OVF; three are 3 x 2^31, which wraps to -2^31
        self.assertEqual(self.vdot(x.INT32, [-2 ** 31] * 4, [-2 ** 31] * 4, J.SAT, param=31), (2 ** 31 - 1, J.E_OVF))
        self.assertEqual(self.vdot(x.INT32, [-2 ** 31] * 3, [-2 ** 31] * 3, param=31), (-2 ** 31, 0))
        # the shift comes after the sum: 3 + 3 + 3 + 3 = 12, >> 2 = 3 (each 3 >> 2 would be 0); rounded half up
        self.assertEqual(self.vdot(x.INT16, [3] * 4, [1] * 4, param=2), (3, 0))
        self.assertEqual(self.vdot(x.INT16, [3] * 2, [1] * 2, param=2 | 0x20), (2, 0))       # (6 + 2) >> 2
        # one saturation, at the end: 32767 x 32767 twice and its negative twice cancel to 0, no OVF
        p = 2 ** 15 - 1
        self.assertEqual(self.vdot(x.INT16, [p, p, -p, -p], [p, p, p, p], J.SAT), (0, 0))
        self.assertEqual(self.vdot(x.INT16, [p, p, -p], [p, p, p], J.SAT), (p, J.E_OVF))
        # wrapped once: the exact sum's low 16 bits
        self.assertEqual(self.vdot(x.INT16, [p, p, -p], [p, p, p]), (((p * p) + 2 ** 15) % 2 ** 16 - 2 ** 15, 0))
        # with ACC, R[s] joins the sum after the shift, then the one rounding
        self.assertEqual(self.vdot(x.INT16, [3] * 4, [1] * 4, J.ACC, param=2, r0=-5), (-2, 0))
        self.assertEqual(self.vdot(x.INT16, [p], [p], J.ACC | J.SAT, param=15, r0=-p), (-1, 0))   # 32766 - 32767
        # FIXED: each product FixedMul's (>> 16), as C's sum += FixedMul(a, b): four halves of 1/65,536 give 0
        self.assertEqual(self.vdot(x.FIXED, [1] * 4, [0x8000] * 4), (0, 0))
        self.assertEqual(self.vdot(x.FIXED, [3 << 16, -(1 << 16)], [2 << 16, 5 << 16]), (1, 0))
        # SAXPY with ACC: B + (R[s] x A) >> PARAM, one rounding: 32767 x 32767 >> 15 = 32766, plus B -32767 = -1
        mem = {1: ints(x.INT16, [p, p]), 2: ints(x.INT16, [-p, 10]), 3: ints(x.INT16, [0, 0])}
        w = J.widths(J.W2, J.W2, J.W2)
        for flags, want in ((J.ACC | J.SAT, [-1, p]), (J.SAT, [-1, p])):
            job = J.Job(J.SAXPY, flags, count=2, a=1, b=2, d=3, fmt=x.INT16, param=15, widths=w)
            reply, _ = J.run(job.pack(), 0, [F(p)] + REGS[1:], mem)
            self.assertEqual((read_ints(mem[3], x.INT16, 2), reply.status), (want, J.E_OVF))
        # where the two differ: R[s] x A alone past INT16 (no shift), brought back inside by B
        mem = {1: ints(x.INT16, [300]), 2: ints(x.INT16, [-30000]), 3: ints(x.INT16, [0])}
        for flags, want in ((J.ACC | J.SAT, ([300 * 200 - 30000], 0)), (J.SAT, ([p - 30000], J.E_OVF))):
            job = J.Job(J.SAXPY, flags, count=1, a=1, b=2, d=3, fmt=x.INT16, widths=w)
            reply, _ = J.run(job.pack(), 0, [F(200)] + REGS[1:], mem)
            self.assertEqual((read_ints(mem[3], x.INT16, 1), reply.status), want)


if __name__ == "__main__":
    unittest.main()


class NewOperations(unittest.TestCase):
    """Host 0.4's new operations, each against a plain loop over the same elements in element order, written here."""

    def job(self, op, fmt, mem, count, flags=0, param=0, regs=None, b=2, d=3, a=1, **kw):
        w = WIDTH.get(fmt, J.W8)
        job = J.Job(op, flags, count=count, a=a, b=b, d=d, fmt=fmt, param=param,
                    widths=kw.pop("widths", J.widths(w, w, w)), **kw)
        reply, after = J.run(job.pack(), 0, regs or REGS, mem)
        return reply, after

    @staticmethod
    def wrap(v, lo, hi):
        return (v - lo) % (hi - lo + 1) + lo

    def test_ref_new_ops_against_loops(self):
        # guards: VSCAN, VHIST, VCOMPRESS, VEXPAND, VSCATTER, VRAMP, VRAND, VFIR, VBIQUAD or VCROSS differing from a
        # plain loop: empty masks, repeated indices, a filter's start on a circular A, a zero seed
        I8, I16, I32 = x.INT8, x.INT16, x.INT32
        # VSCAN: a running sum, INT16 wrapping, and INT8 saturating where the running sum is held at each element
        a = [30000, 5000, -20000, -30000, -1, 7]
        for flags, fmt, lo, hi in ((0, I16, -2 ** 15, 2 ** 15 - 1), (J.SAT, I16, -2 ** 15, 2 ** 15 - 1)):
            mem = {1: ints(fmt, a), 3: ints(fmt, [0] * 6)}
            reply, _ = self.job(J.VSCAN, fmt, mem, 6, flags, b=0)
            acc, want, ovf = 0, [], None
            for i, v in enumerate(a):
                t = acc + v
                if flags & J.SAT and not lo <= t <= hi:
                    t, ovf = (lo if t < lo else hi), ovf if ovf is not None else i
                acc = self.wrap(t, lo, hi)
                want.append(acc)
            self.assertEqual(read_ints(mem[3], fmt, 6), want)
            self.assertEqual(reply.first, J.JR_NONE if ovf is None else ovf)
        # VHIST: INT8 indices, repeated and out of range (-1, 9), into 8 INT16 counts; then with ACC, B's weights
        idx = [3, 3, 0, 7, -1, 3, 9, 7]
        weights = [5, -2, 100, 1, 50, 2, 9, 30000]
        for acc in (False, True):
            mem = {1: ints(I8, idx), 2: ints(I16, weights), 3: ints(I16, [10] * 8)}
            reply, _ = self.job(J.VHIST, I16, mem, 8, J.ACC if acc else 0, param=I8, b=2 if acc else 0,
                                widths=J.widths(J.W1, J.W2, J.W2))
            want, first = [10] * 8, None
            for k, i in enumerate(idx):
                if not 0 <= i < 8:
                    first = k if first is None else first
                    continue
                want[i] = self.wrap(want[i] + (weights[k] if acc else 1), -2 ** 15, 2 ** 15 - 1)
            self.assertEqual(read_ints(mem[3], I16, 8), want)
            self.assertEqual((reply.status, reply.first), (J.E_OPERR, first))
        # VSCATTER: the last write to a repeated index wins, an index outside writes nothing
        mem = {1: ints(I8, idx), 2: ints(I16, weights), 3: ints(I16, [0] * 8)}
        self.job(J.VSCATTER, I16, mem, 8, param=I8, widths=J.widths(J.W1, J.W2, J.W2))
        want = [0] * 8
        for k, i in enumerate(idx):
            if 0 <= i < 8:
                want[i] = weights[k]
        self.assertEqual(read_ints(mem[3], I16, 8), want)
        # VCOMPRESS and VEXPAND, with masks empty, full and mixed; the count to R[s]
        vals = [11, -12, 13, -14, 15, -16, 17, -18]
        for mask in ([0] * 8, [1] * 8, [0, -1, 0, 5, 0, 0, 1, 0]):
            mem = {1: ints(I32, vals), 2: ints(I32, mask), 3: ints(I32, [99] * 8)}
            _, regs = self.job(J.VCOMPRESS, I32, mem, 8, scalar=4)
            kept = [v for v, m in zip(vals, mask) if m]
            self.assertEqual((read_ints(mem[3], I32, 8), regs[4]), (kept + [99] * (8 - len(kept)), len(kept)))
            mem = {1: ints(I32, vals), 2: ints(I32, mask), 3: ints(I32, [99] * 8)}
            self.job(J.VEXPAND, I32, mem, 8)
            want, n = [], 0
            for m in mask:
                want.append(vals[n] if m else 99)
                n += bool(m)
            self.assertEqual(read_ints(mem[3], I32, 8), want)
        # VRAMP: INT16 wrapping past its top; FIXED, a step of 0.5
        mem = {3: ints(I16, [0] * 8)}
        self.job(J.VRAMP, I16, mem, 8, a=0, b=0, regs=[F(32760), F(3)] + REGS[2:])
        self.assertEqual(read_ints(mem[3], I16, 8), [self.wrap(32760 + 3 * i, -2 ** 15, 2 ** 15 - 1) for i in range(8)])
        mem = {3: ints(x.FIXED, [0] * 4)}
        self.job(J.VRAMP, x.FIXED, mem, 4, a=0, b=0, regs=[F(-1), F(1, 2)] + REGS[2:])
        self.assertEqual(read_ints(mem[3], x.FIXED, 4), [-65536 + 32768 * i for i in range(4)])
        # VRAND: xorshift32 (13, 17, 5) in element order, the state written back; a seed of 0 stays 0
        for seed in (2463534242, 1, 0):
            mem = {3: ints(I16, [7] * 8)}
            _, regs = self.job(J.VRAND, I16, mem, 8, J.UNSIGNED, a=0, b=0, scalar=2,
                               regs=REGS[:2] + [F(seed)] + REGS[3:])
            st, want = seed, []
            for _ in range(8):
                st ^= (st << 13) % 2 ** 32
                st ^= st >> 17
                st ^= (st << 5) % 2 ** 32
                want.append(st % 2 ** 16)
            self.assertEqual((read_ints(mem[3], I16, 8, True), regs[2]), (want, st))
        # VFIR: 3 taps over a circular A of 6, so the last results' taps wrap to A's start; INT16 wrapping, no shift
        a = [1000, -2000, 3000, 32767, -32768, 5]
        taps = [3, -1, 2]
        mem = {1: ints(I16, a), 2: ints(I16, taps), 3: ints(I16, [0] * 8)}
        n = len(mem[1]) // 2                        # the handle's elements: A's 6 and the slot's FILL after them
        full = read_ints(mem[1], I16, n)
        self.job(J.VFIR, I16, mem, 6, param=3, modes=J.modes(J.CIRCULAR))
        want = [self.wrap(sum(taps[t] * full[(k + t) % n] for t in range(3)), -2 ** 15, 2 ** 15 - 1) for k in range(6)]
        self.assertEqual(read_ints(mem[3], I16, 6), want)
        # VBIQUAD on MBF40: coefficients and inputs that keep every step exact, against the loop in Fractions
        coef = [F(1, 2), F(1, 4), F(1, 8), F(-1, 2), F(1, 4)]
        xs = [F(1), F(0), F(0), F(2), F(-3), F(0)]
        mem = {1: handle(x.MBF40, xs, 6), 2: handle(x.MBF40, coef, 5), 3: handle(x.MBF40, [], 6)}
        state = [F(0), F(1), F(-1, 2), F(0), F(1)]
        _, regs = self.job(J.VBIQUAD, x.MBF40, mem, 6, scalar=2, widths=0, regs=REGS[:2] + state[1:] + REGS[6:])
        x1, x2, y1, y2 = state[1:]
        want = []
        for v in xs:
            y = coef[0] * v + coef[1] * x1 + coef[2] * x2 - coef[3] * y1 - coef[4] * y2
            want.append(y)
            x1, x2, y1, y2 = v, x1, y, y1
        self.assertEqual([element(mem[3], x.MBF40, i) for i in range(6)], want)
        self.assertEqual(regs[2:6], [x1, x2, y1, y2])
        # VCROSS: the exact sign, where the products pass 2^61 and differ by 1
        big = 2 ** 31 - 1
        pa = [big, big - 1, 3, 4, 0, 0, -big, big]
        pb = [big - 1, big - 2, 6, 8, 5, 7, big, -big + 1]
        mem = {1: ints(I32, pa), 2: ints(I32, pb), 3: ints(I32, [9] * 4)}
        self.job(J.VCROSS, I32, mem, 4)
        want = []
        for k in range(4):
            c = pa[2 * k] * pb[2 * k + 1] - pa[2 * k + 1] * pb[2 * k]
            want.append((c > 0) - (c < 0))
        self.assertEqual(read_ints(mem[3], I32, 4), want)
