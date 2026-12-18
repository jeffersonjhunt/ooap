"""mcfile.py: the `.MC` file and the `OOFW` firmware image, written and loaded (contract (b), contracts/firmware.md).

The writer is make_fw.py's and uasm.py's; the loader is what a consumer does with an image, written once here so
usim.py loads exactly as the contract says, and so the emulator's and the card's loaders have a reference. The
standard library only.
"""

import struct
import zlib
from dataclasses import dataclass, field

MC_MAGIC = b"OOAPMC"
MC_VERSION = 1
MC_HEADER = 16
BANK_WORDS = 4096
WORD_BYTES = 9
MAP_ENTRIES = 512
OVERLAY_MAP = range(0x180, 0x1C0)     # job operations $80-$BF: an overlay's, and only an overlay's
CROM_WORD_BYTES = 5                   # a 40-bit word, little-endian
CROM_MAX = 40960                      # bytes: 8,192 words, the discrete build's five 8K x 8 parts
NO_ROUTINE = 0x0001                   # where an entry not named points: the kernel's no-routine trap

FW_MAGIC = b"OOFW"
FW_HEADER = 32
FW_HEADER_VERSION = 1
VENDOR = 0x4F4F
DEVICE = 0x0051


class LoadError(Exception):
    """An image the card refuses: the protocol's E_FIRMWARE for an OOFW image, E_DATA for an overlay."""


def crc32(data):
    """The common CRC-32: polynomial $04C11DB7 reflected, started at $FFFFFFFF, inverted at the end."""
    return zlib.crc32(data) & 0xFFFFFFFF


@dataclass
class MC:
    bank: int
    revision: int
    words: list                             # 72-bit ints, from the bank's first address
    mapping: list                           # [(index, microaddress)], ascending by index
    crom: bytes = b""

    def crom_words(self):
        b = self.crom
        return [int.from_bytes(b[i:i + CROM_WORD_BYTES], "little") for i in range(0, len(b), CROM_WORD_BYTES)]


@dataclass
class FW:
    version: tuple                          # the host contract's (major, minor)
    build: int
    mc: MC
    body: bytes = field(repr=False, default=b"")


def check_mc(mc):
    """The rules a loader holds a `.MC` to, beyond its bytes. Raises LoadError."""
    if mc.bank not in (0, 1):
        raise LoadError(f"bank {mc.bank}: only 0 (resident) and 1 (an overlay)")
    if not 0 <= mc.revision <= 0xFF:
        raise LoadError("the revision is a byte")
    if not 1 <= len(mc.words) <= BANK_WORDS:
        raise LoadError(f"{len(mc.words)} words: 1-{BANK_WORDS}")
    if any(not 0 <= w < 1 << 72 for w in mc.words):
        raise LoadError("a word isn't 72 bits")
    last = -1
    lo, hi = mc.bank * BANK_WORDS, (mc.bank + 1) * BANK_WORDS
    for index, addr in mc.mapping:
        if not 0 <= index < MAP_ENTRIES:
            raise LoadError(f"mapping index ${index:X} past ${MAP_ENTRIES - 1:X}")
        if index <= last:
            raise LoadError(f"mapping index ${index:03X} out of order or named twice")
        last = index
        if (index in OVERLAY_MAP) != (mc.bank == 1):
            raise LoadError(f"mapping index ${index:03X} isn't bank {mc.bank}'s to name")
        if not lo <= addr < hi:
            raise LoadError(f"mapping index ${index:03X} points to ${addr:04X}, outside bank {mc.bank}")
    if mc.bank == 1 and mc.crom:
        raise LoadError("an overlay carries no constant ROM")
    if len(mc.crom) > CROM_MAX or len(mc.crom) % CROM_WORD_BYTES:
        raise LoadError(f"the constant ROM is {len(mc.crom)} bytes: whole 5-byte words, at most {CROM_MAX}")


def pack_mc(mc):
    check_mc(mc)
    out = bytearray(MC_MAGIC)
    out += struct.pack("<BBBBHHH", MC_VERSION, mc.bank, mc.revision, 0, len(mc.words), len(mc.mapping),
                       len(mc.crom))
    for w in mc.words:
        out += w.to_bytes(WORD_BYTES, "big")
    for index, addr in mc.mapping:
        out += struct.pack("<HH", index, addr)
    out += mc.crom
    out += struct.pack("<I", crc32(out))
    return bytes(out)


def parse_mc(data, bank=None):
    """A `.MC` file's bytes to an MC, checked whole; with bank, it must be that bank's. Raises LoadError."""
    data = bytes(data)
    if len(data) < MC_HEADER + 4:
        raise LoadError("too short for a .MC file")
    if data[:6] != MC_MAGIC:
        raise LoadError("no OOAPMC magic")
    version, b, revision, reserved, n, m, c = struct.unpack_from("<BBBBHHH", data, 6)
    if version != MC_VERSION:
        raise LoadError(f"format version {version}, not {MC_VERSION}")
    if bank is not None and b != bank:
        raise LoadError(f"bank {b}, not {bank}")
    if reserved:
        raise LoadError("byte 9 isn't 0")
    size = MC_HEADER + WORD_BYTES * n + 4 * m + c + 4
    if len(data) != size:
        raise LoadError(f"{len(data)} bytes where its lengths give {size}")
    if crc32(data[:-4]) != struct.unpack_from("<I", data, size - 4)[0]:
        raise LoadError("the CRC-32 is wrong")
    p = MC_HEADER
    words = [int.from_bytes(data[p + WORD_BYTES * i:p + WORD_BYTES * (i + 1)], "big") for i in range(n)]
    p += WORD_BYTES * n
    mapping = [struct.unpack_from("<HH", data, p + 4 * i) for i in range(m)]
    p += 4 * m
    if any(addr >> 13 for _, addr in mapping):
        raise LoadError("a mapping entry's microaddress is past 13 bits")
    mc = MC(b, revision, words, mapping, data[p:p + c])
    check_mc(mc)
    return mc


def pack_fw(mc, version, build):
    """An OOFW image: the protocol's 32-byte header, then the bank-0 `.MC` as its body."""
    if mc.bank != 0:
        raise LoadError("a firmware image holds bank 0")
    major, minor = version
    body = pack_mc(mc)
    if not (0 <= major <= 0xFF and 0 <= minor <= 0xFF and 0 <= build <= 0xFFFF):
        raise LoadError(f"version {major}.{minor} build {build}: bytes, and a 16-bit build")
    head = bytearray(FW_MAGIC)
    head += struct.pack("<HHBBBBHHIII", VENDOR, DEVICE, FW_HEADER_VERSION, 0, major, minor, build, 0,
                        len(body), crc32(body), 0)
    head += struct.pack("<I", crc32(head))
    return bytes(head) + body


def parse_fw(data):
    """An OOFW image's bytes to an FW, checked as FW_COMMIT checks it. Raises LoadError."""
    data = bytes(data)
    if len(data) < FW_HEADER:
        raise LoadError("too short for an OOFW image")
    if data[:4] != FW_MAGIC:
        raise LoadError("no OOFW magic")
    if crc32(data[:28]) != struct.unpack_from("<I", data, 28)[0]:
        raise LoadError("the header's CRC-32 is wrong")
    vendor, device, hver, r9, major, minor, build, r14, length, body_crc, r24 = struct.unpack_from(
        "<HHBBBBHHIII", data, 4)
    if (vendor, device) != (VENDOR, DEVICE):
        raise LoadError(f"vendor ${vendor:04X} device ${device:04X}: not the OO-AP's")
    if hver != FW_HEADER_VERSION:
        raise LoadError(f"header version {hver}, not {FW_HEADER_VERSION}")
    if r9 or r14 or r24:
        raise LoadError("a reserved header field isn't 0")
    body = data[FW_HEADER:]
    if len(body) != length:
        raise LoadError(f"the body is {len(body)} bytes, the header says {length}")
    if crc32(body) != body_crc:
        raise LoadError("the body's CRC-32 is wrong")
    return FW((major, minor), build, parse_mc(body, bank=0), body)


@dataclass
class Store:
    """What a loaded card holds: the control store, the mapping RAM, the constant ROM and VER's revision."""
    cstore: list = field(default_factory=lambda: [0] * (2 * BANK_WORDS))
    mapping: list = field(default_factory=lambda: [NO_ROUTINE] * MAP_ENTRIES)
    named: set = field(default_factory=set)     # the entries an image named: the front end's E_NOUCODE check
    crom: list = field(default_factory=list)
    revision: int = 0
    ucode: bool = False                         # STATUS's UCODE

    def boot(self, fw):
        """Power-on and FWRESTART, from the image marked to boot: bank 0, the mapping RAM, the constant ROM. Bank
        1 is left empty, and every entry the image doesn't name points to the no-routine trap."""
        mc = fw.mc if isinstance(fw, FW) else fw
        check_mc(mc)
        if mc.bank != 0:
            raise LoadError("boot takes bank 0")
        self.cstore = [0] * (2 * BANK_WORDS)
        self.cstore[:len(mc.words)] = mc.words
        self.mapping = [NO_ROUTINE] * MAP_ENTRIES
        self.named = set()
        for index, addr in mc.mapping:
            self.mapping[index] = addr
            self.named.add(index)
        self.crom = mc.crom_words()
        self.revision = mc.revision
        self.ucode = True

    def overlay(self, data):
        """UCLOAD: a bare `.MC` with bank 1, checked whole first; a refused one leaves bank 1 empty."""
        self.cstore[BANK_WORDS:] = [0] * BANK_WORDS
        for index in OVERLAY_MAP:
            self.mapping[index] = NO_ROUTINE
            self.named.discard(index)
        mc = parse_mc(data, bank=1)
        self.cstore[BANK_WORDS:BANK_WORDS + len(mc.words)] = mc.words
        for index, addr in mc.mapping:
            self.mapping[index] = addr
            self.named.add(index)
        return mc
