# The microword trace

**Status: AP6 (2026-12-18).** The trace's format: one line a microcycle, written by `tools/usim.py`, ooe-6502's
microcode engine, the RTL's testbenches and a hardware build's on-chip logic analyzer, so that any two traces of the
same run diff line for line ([the spec, section 10](spec.md#10-debug-and-the-trace)). Two runs of the same image from
the same state give the same trace (spec, section 11).

## A trace

A text file, ASCII, lines ending in a line feed. It starts with the format's line, `# ooap trace 1`; any other line
that starts with `#` is a comment, and a reader skips it. Every other line is one microcycle, in the order they ran,
with its fields in fixed columns, separated by one space, hexadecimal in capitals:

| Column | Width | What |
| --- | --- | --- |
| cycle | 10, right-aligned, decimal | the microcycle's number, 0 at power-on or the trace's start |
| upc | 4 | the microaddress that ran, 13 bits (bit 12 the bank) |
| microword | 18 | the word, 72 bits |
| d | 10 | the D bus, 40 bits |
| ed | 3 | the exponent group's D, 12 bits |
| mf | 10 | the mantissa group's F, 40 bits |
| ef | 3 | the exponent group's F, 12 bits |
| flags | 8 | the flags at the cycle's end, as the next word's COND reads them: `ZNCVLEXS`, each its letter when set and `.` when clear |

The flags are Z, N, C and V; L, the normalized bit; E, the exponent negative; X, the exponent zero; S, sticky
([docs/microword.md](microword.md#host-the-hosts-side)). F is the ALU's output before the shifters, so a RAMA word's
F is still the function's result.

A halted card writes nothing: a cycle is traced when its word runs. A build with no D bus of its own at some cycle
(a value no unit drives) writes 0 there, as `usim.py` does for DSRC ZERO.

## Example

The kernel's skeleton (AP6) running a scalar NOP from power-on, CMD written before the first cycle:

```
# ooap trace 1
#    cycle upc  microword          d          ed  mf         ef  flags
         0 0000 300032010000000000 0000000000 000 0000000000 000 ........
         1 0003 1A0062010000000000 0000000000 000 0000000000 000 ........
         2 0006 600002010000000000 0000000000 000 0000000000 000 ........
         3 000A A00002010000000060 0000000000 000 0000000000 000 ........
```

`$0000` is the reset, a CJP to the idle loop; `$0003` the loop's CJS on "host command pending" to `serve`; `$0006`
CJV, to the mapping RAM's entry for CMD `$00`; `$000A` NOP's routine, CRTN with DONE. BUSY was 4 microcycles.

## Reading two traces against each other

Compare line by line after the comments; the first line that differs is where two builds part. A capture from
hardware that starts mid-run numbers its first cycle 0, so compare from a known microaddress, or by the columns
after the cycle.
