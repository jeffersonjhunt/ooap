"""ref.jobs's tests: what a job could really get wrong (AP7). The element order where it changes the bits, strides
with PACKED's halves, COMPLEX's arithmetic, and the run check that refuses with E_RANGE and writes nothing.
(tools/test_vecgen.py holds the job vectors to this model; tools/check.sh's self-check makes them again.)

    python3 -m unittest discover -s ref -t .
"""

import unittest
from fractions import Fraction as F

from ref import exact as x
from ref import jobs as J

NE = x.ROUND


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
        # A from half 1 of slot 0 (index 1), every other element; B backwards from index 7; D forwards from index 2
        a = [F(k) for k in range(8)]
        b = [F(100 * k) for k in range(8)]
        mem = {1: handle(x.MBF32, a, 4, True), 2: handle(x.MBF32, b, 4, True), 3: handle(x.MBF32, [], 4, True)}
        job = J.Job(J.VADD, J.PACKED, count=3, a=1, aoff=J.OFF_HALF, stra=2, b=2, boff=3 | J.OFF_HALF, strb=-1, d=3,
                    doff=1, strd=1, fmt=x.MBF32)
        reply, _ = J.run(job.pack(), x.SINGLE, REGS, mem)
        self.assertEqual((reply.status, reply.done), (0, 3))
        self.assertEqual([element(mem[3], x.MBF32, i, True) for i in (2, 3, 4)], [1 + 700, 3 + 600, 5 + 500])
        # what wasn't an element's is as it was
        self.assertEqual(bytes(mem[3][0:8]) + bytes(mem[3][20:32]), b"\xa5" * 20)

    def test_a_half_offset_without_packed_is_badjob(self):
        mem = {1: handle(x.MBF40, [F(1)], 2), 3: handle(x.MBF40, [], 2)}
        job = J.Job(J.VCOPY, count=1, a=1, aoff=J.OFF_HALF, d=3, fmt=x.MBF40)
        self.assertEqual(J.run(job.pack(), 0, REGS, mem)[0].status, J.E_BADJOB)

    def test_packed_refuses_a_format_wider_than_a_half(self):
        mem = {1: handle(x.MBF40, [F(1)], 2), 3: handle(x.MBF40, [], 2)}
        job = J.Job(J.VCOPY, J.PACKED, count=1, a=1, d=3, fmt=x.MBF40)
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


if __name__ == "__main__":
    unittest.main()
