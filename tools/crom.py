#!/usr/bin/env python3
"""crom.py: the OO-AP's constant ROM, the tables the card's routines read (AP5).

    tools/crom.py [--bin FILE] [--listing FILE]

Without options it prints the listing. The ROM is the design's 5 x 8K x 8: words of 40 bits, read onto the D bus at
IMM. A value wider than a word takes several, its 40-bit limbs least significant first. Every value is unsigned but
$FOTB's, which are GW-BASIC's own signed bytes.

What it holds (docs/ref.md, "ref.card"; the owner's decisions of 2026-12-18):

- the circular CORDIC's atan(2^-i), i = 0-33, and its gain's inverse, at 2^-61;
- the hyperbolic CORDIC's atanh(2^-i), i = 1-34, and its gain's inverse over the steps with 4 and 13 taken twice;
- pi/2 and ln 2 to 96 fraction bits, for the range reductions;
- the divide and square-root seeds: 256 entries each, 16 bits;
- the powers of ten 10^0-10^19, exact; and GW-BASIC's tables for STR$ and VAL (MDPTEN's doubles, $FOTB, $FOSTB,
  $FOITB and .1), as `ref.gwtext` holds them.

Every entry is its value rounded to nearest. `ref.card` reads its constants from this image, so the image is what it
computes with. The layout is contract (b)'s since AP6 (contracts/firmware.md, "The constant ROM's layout"): a new
table goes after these, never between them, and the bytes (`to_bytes`) are the `.MC` file's.
"""

import argparse
import functools
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from ref import exact as x  # noqa: E402
from ref import gwtext  # noqa: E402

WORD_BITS = 40
DEPTH = 8192                # words, the design's 8K
F = 61                      # the CORDIC's fraction bits: angles up to pi and values up to 2.4 in a signed 64-bit word
CIRC_STEPS = 34             # circular steps, i = 0 .. 33
HYP_STEPS = 34              # hyperbolic steps, i = 1 .. 34, with 4 and 13 repeated
PI_BITS = 96                # pi/2's and ln 2's fraction bits: 82 suffice for |x| <= 2^20 (docs/ref.md)
SEED_BITS = 16


def hyp_sequence():
    """The hyperbolic CORDIC's shifts: 1 .. HYP_STEPS, with 4, 13 and 40 taken twice (each 3i + 1 after the last),
    which it needs to converge."""
    out, repeat = [], 4
    for i in range(1, HYP_STEPS + 1):
        out.append(i)
        if i == repeat:
            out.append(i)
            repeat = 3 * repeat + 1
    return out


def _round(v, bits):
    """mpf v times 2^bits, to the nearest integer."""
    import mpmath
    return int(mpmath.nint(v * mpmath.mpf(2) ** bits))


@functools.lru_cache(maxsize=None)
def tables():
    """[(name, [values], bits of each)], in the ROM's order."""
    import mpmath
    with mpmath.workprec(256):
        atan = [_round(mpmath.atan(mpmath.mpf(2) ** -i), F) for i in range(CIRC_STEPS)]
        kc = mpmath.fprod(mpmath.sqrt(1 + mpmath.mpf(2) ** (-2 * i)) for i in range(CIRC_STEPS))
        atanh = [_round(mpmath.atanh(mpmath.mpf(2) ** -i), F) for i in range(1, HYP_STEPS + 1)]
        kh = mpmath.fprod(mpmath.sqrt(1 - mpmath.mpf(2) ** (-2 * i)) for i in hyp_sequence())
        pio2 = _round(mpmath.pi / 2, PI_BITS)
        ln2 = _round(mpmath.ln(2), PI_BITS)
        # 1/m for m in [1, 2) and 1/sqrt(m) for m in [1, 4), each at the middle of its 1/256 of the range
        recip = [_round(1 / (1 + (mpmath.mpf(i) + 0.5) / 256), SEED_BITS) for i in range(256)]
        rsqrt = [_round(1 / mpmath.sqrt(1 + (mpmath.mpf(i) + 0.5) / 128 if i < 128
                                        else 2 + (mpmath.mpf(i - 128) + 0.5) / 64), SEED_BITS) for i in range(256)]
        kinv_c = _round(1 / kc, F)
        kinv_h = _round(1 / kh, F)
    mbf64 = [int.from_bytes(x.encode(x.MBF64, v)[:8], "little") for v in gwtext.POW10]
    return [
        ("ATAN", atan, 64), ("KINV", [kinv_c], 64), ("ATANH", atanh, 64), ("KHINV", [kinv_h], 64),
        ("PIO2", [pio2], PI_BITS + 1), ("LN2", [ln2], PI_BITS + 1),
        ("RECIP_SEED", recip, SEED_BITS), ("RSQRT_SEED", rsqrt, SEED_BITS),
        ("POW10", [10 ** k for k in range(20)], 64),
        ("GW_MDPTEN", mbf64, 64), ("GW_TENTH", [int.from_bytes(x.encode(x.MBF64, gwtext.TENTH)[:8], "little")], 64),
        ("GW_FOTB", [t & 0xFF for t in gwtext.FOTB], 8), ("GW_FOSTB", list(gwtext.FOSTB), 24), ("GW_FOITB", list(gwtext.FOITB), 16),
    ]


def limbs(bits):
    return -(-bits // WORD_BITS)


@functools.lru_cache(maxsize=None)
def image():
    """(words, symbols): the ROM's words, and name -> (address, entries, words per entry)."""
    words, symbols = [], {}
    for name, values, bits in tables():
        n = limbs(bits)
        symbols[name] = (len(words), len(values), n)
        for v in values:
            if not 0 <= v < 1 << bits:
                raise ValueError(f"{name}: {v} isn't {bits} bits")
            words += [(v >> (WORD_BITS * j)) & ((1 << WORD_BITS) - 1) for j in range(n)]
    if len(words) > DEPTH:
        raise ValueError(f"the ROM holds {DEPTH} words, not {len(words)}")
    return words, symbols


def read(name):
    """A table's values as the card reads them: from the image's words."""
    words, symbols = image()
    addr, count, n = symbols[name]
    return [sum(words[addr + i * n + j] << (WORD_BITS * j) for j in range(n)) for i in range(count)]


def to_bytes(words):
    return b"".join(w.to_bytes(WORD_BITS // 8, "little") for w in words)


def listing():
    words, symbols = image()
    lines = [f"; the OO-AP's constant ROM: {len(words)} of {DEPTH} words of {WORD_BITS} bits",
             "; name          address  entries  words each"]
    lines += [f"{name:<15} ${addr:04X}    {count:>6}  {n:>3}" for name, (addr, count, n) in symbols.items()]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--bin", type=pathlib.Path, help="write the image, five bytes a word, little-endian")
    ap.add_argument("--listing", type=pathlib.Path, help="write the listing here instead of printing it")
    args = ap.parse_args(argv)
    if args.bin:
        args.bin.write_bytes(to_bytes(image()[0]))
    if args.listing:
        args.listing.write_text(listing())
    elif not args.bin:
        sys.stdout.write(listing())
    return 0


if __name__ == "__main__":
    sys.exit(main())
