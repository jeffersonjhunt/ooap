"""mcfile.py: the `.MC` file and the `OOFW` firmware image, written and loaded (contract (b), contracts/firmware.md).

The writer is make_fw.py's and uasm.py's; the loader is what a consumer does with an image, written once here so
usim.py loads exactly as the contract says, and so the emulator's and the card's loaders have a reference. The
standard library only.
"""

import struct
import zlib
from dataclasses import dataclass, field

MC_MAGIC = b"OOAPMC"
MC_VERSION = 2
MC_H = 12                             # the header's length in 4-byte units at v2: 48 bytes
MC_HEADER = 4 * MC_H
MC_FIXED = 16                         # the bytes every version's reader needs to find the rest (h, n, m, c)
BANK_WORDS = 4096
WORD_BYTES = 9
ENTRY_BYTES = 8                       # an index (2), a microaddress (2), the attributes (4, reserved)
MAP_ENTRIES = 512
OVERLAY_MAP = range(0x180, 0x1C0)     # job operations $80-$BF: an overlay's, and only an overlay's
OVERLAY_ENTRIES = 64
CROM_WORD_BYTES = 5                   # a 40-bit word, little-endian
CROM_MAX = 40960                      # bytes: 8,192 words, the discrete build's five 8K x 8 parts
NO_ROUTINE = 0x0001                   # where an entry not named points: the kernel's no-routine trap
NAME_BYTES = 8
BLANK_NAME = b" " * NAME_BYTES
NEED_LDPTR = 0x1                      # needs bit 0: a word uses VMEM code 15 (LDPTR, with bounded address units)
KNOWN_NEEDS = NEED_LDPTR              # the `needs` bits the model (usim.py) understands; a card states its own
CALL_TABLE = 0x080                    # bank 0's call table: entry i at $0080 + i, up to $00FF
CALL_TABLE_MAX = 128

# UCLOAD's limits (contracts/host.md): the smallest valid overlay, n = m = 1 at v2's header; and the cap, the
# longest header h can name with the most words and entries, so a later, longer header still loads
UCLOAD_MIN = MC_HEADER + WORD_BYTES + ENTRY_BYTES + 4
UCLOAD_MAX = 4 * 255 + WORD_BYTES * BANK_WORDS + ENTRY_BYTES * OVERLAY_ENTRIES + 4

# the device protocol's errors (oo-2's hw/design.md), and the class's
E_UNKNOWN, E_PARAM, E_HANDLE, E_DATA, E_FIRMWARE, E_RANGE, E_ABORTED = 1, 2, 3, 6, 11, 13, 16
E_UCNEED = 0x46
U_EMPTY = 0x01                        # UCLOAD's +1 bit 0: empty bank 1, open no transfer

# UCLOAD's reasons: XFERDONE's first class result, at +4 (contracts/host.md)
R_MAGIC, R_VERSION, R_BANK, R_LENGTHS, R_CRC, R_ENTRIES, R_NEEDS, R_CALLS = range(1, 9)

FW_MAGIC = b"OOFW"
FW_HEADER = 32
FW_HEADER_VERSION = 1
VENDOR = 0x4F4F
DEVICE = 0x0051


class LoadError(Exception):
    """An image the card refuses: the protocol's E_FIRMWARE for an OOFW image; for an overlay, XFERDONE's status
    (E_DATA or E_UCNEED) and its reason (R_*), the order of contracts/host.md's UCLOAD table."""

    def __init__(self, msg, reason=0, status=E_DATA):
        super().__init__(msg)
        self.reason, self.status = reason, status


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
    name: bytes = BLANK_NAME                # ASCII, upper case, padded with spaces
    calls: int = 0                          # k: bank 0, the entries its call table holds; bank 1, those it uses
    needs: int = 0                          # what the card must understand to run this file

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
    """The rules a writer holds a `.MC` to, beyond its bytes. Raises LoadError."""
    if mc.bank not in (0, 1):
        raise LoadError(f"bank {mc.bank}: only 0 (resident) and 1 (an overlay)", R_BANK)
    if not 0 <= mc.revision <= 0xFF:
        raise LoadError("the revision is a byte", R_LENGTHS)
    if len(mc.name) != NAME_BYTES:
        raise LoadError(f"the name is {NAME_BYTES} bytes, padded with spaces", R_LENGTHS)
    if not 0 <= mc.calls <= 0xFFFF or not 0 <= mc.needs <= 0xFFFFFFFF:
        raise LoadError("k is 2 bytes and needs 4", R_LENGTHS)
    if not 1 <= len(mc.words) <= BANK_WORDS:
        raise LoadError(f"{len(mc.words)} words: 1-{BANK_WORDS}", R_LENGTHS)
    if any(not 0 <= w < 1 << 72 for w in mc.words):
        raise LoadError("a word isn't 72 bits", R_LENGTHS)
    if mc.bank == 1 and not 1 <= len(mc.mapping) <= OVERLAY_ENTRIES:
        raise LoadError(f"an overlay names 1-{OVERLAY_ENTRIES} entries, not {len(mc.mapping)}", R_LENGTHS)
    if mc.bank == 1 and mc.crom:
        raise LoadError("an overlay carries no constant ROM", R_LENGTHS)
    if len(mc.crom) > CROM_MAX or len(mc.crom) % CROM_WORD_BYTES:
        raise LoadError(f"the constant ROM is {len(mc.crom)} bytes: whole 5-byte words, at most {CROM_MAX}",
                        R_LENGTHS)
    check_entries(mc.bank, len(mc.words), mc.mapping)


def check_entries(bank, n, mapping):
    """The mapping entries: in order, each index once and the bank's to name, each microaddress in the bank and
    before word n (an entry into empty words would run JZ, the reset, in the middle of a job)."""
    last = -1
    lo = bank * BANK_WORDS
    for index, addr in mapping:
        if not 0 <= index < MAP_ENTRIES:
            raise LoadError(f"mapping index ${index:X} past ${MAP_ENTRIES - 1:X}", R_ENTRIES)
        if index <= last:
            raise LoadError(f"mapping index ${index:03X} out of order or named twice", R_ENTRIES)
        last = index
        if (index in OVERLAY_MAP) != (bank == 1):
            raise LoadError(f"mapping index ${index:03X} isn't bank {bank}'s to name", R_ENTRIES)
        if not lo <= addr < lo + BANK_WORDS:
            raise LoadError(f"mapping index ${index:03X} points to ${addr:04X}, outside bank {bank}", R_ENTRIES)
        if addr - lo >= n:
            raise LoadError(f"mapping index ${index:03X} points to ${addr:04X}, at or past the last word", R_ENTRIES)


def pack_mc(mc):
    """A `.MC` file at format version 2 (contracts/firmware.md)."""
    check_mc(mc)
    out = bytearray(MC_MAGIC)
    out += struct.pack("<BBBBHHH", MC_VERSION, mc.bank, mc.revision, MC_H, len(mc.words), len(mc.mapping),
                       len(mc.crom))
    out += mc.name
    out += struct.pack("<HHI", mc.calls, 0, mc.needs)
    out += bytes(MC_HEADER - len(out))
    for w in mc.words:
        out += w.to_bytes(WORD_BYTES, "big")
    for index, addr in mc.mapping:
        out += struct.pack("<HHI", index, addr, 0)
    out += mc.crom
    out += struct.pack("<I", crc32(out))
    return bytes(out)


def parse_mc(data, bank=None, calls=None, known_needs=KNOWN_NEEDS):
    """A `.MC` file's bytes to an MC, checked whole, in the order of contracts/host.md's UCLOAD table: the magic,
    the version, the bank (with bank, it must be that bank's), the lengths, the CRC, the entries, then what the card
    must have: the `needs` bits it knows, and (with calls, bank 0's call table's length) the calls the file uses.
    A reserved field is ignored, and the header is skipped to 4h, whatever this reader knows of it. Raises
    LoadError, with the reason and E_DATA or E_UCNEED."""
    data = bytes(data)
    if data[:6] != MC_MAGIC:
        raise LoadError("no OOAPMC magic", R_MAGIC)
    if len(data) < 7 or data[6] != MC_VERSION:
        raise LoadError(f"format version {data[6] if len(data) > 6 else None}, not {MC_VERSION}", R_VERSION)
    if len(data) < 8 or (bank is not None and data[7] != bank) or data[7] not in (0, 1):
        raise LoadError(f"bank {data[7] if len(data) > 7 else None}, not {bank if bank is not None else '0 or 1'}",
                        R_BANK)
    if len(data) < MC_HEADER + 4:
        raise LoadError("too short for a .MC file", R_LENGTHS)
    b = data[7]
    revision, h, n, m, c = struct.unpack_from("<BBHHH", data, 8)
    if h < MC_H:
        raise LoadError(f"a header of {4 * h} bytes, under v2's {MC_HEADER}", R_LENGTHS)
    if not 1 <= n <= BANK_WORDS:
        raise LoadError(f"{n} words: 1-{BANK_WORDS}", R_LENGTHS)
    if b == 1 and not 1 <= m <= OVERLAY_ENTRIES:
        raise LoadError(f"an overlay names 1-{OVERLAY_ENTRIES} entries, not {m}", R_LENGTHS)
    if b == 1 and c:
        raise LoadError("an overlay carries no constant ROM", R_LENGTHS)
    if b == 0 and (m > MAP_ENTRIES or c > CROM_MAX or c % CROM_WORD_BYTES):
        raise LoadError(f"{m} entries and {c} bytes of constant ROM", R_LENGTHS)
    size = 4 * h + WORD_BYTES * n + ENTRY_BYTES * m + c + 4
    if len(data) != size:
        raise LoadError(f"{len(data)} bytes where its lengths give {size}", R_LENGTHS)
    if crc32(data[:-4]) != struct.unpack_from("<I", data, size - 4)[0]:
        raise LoadError("the CRC-32 is wrong", R_CRC)
    name = data[16:24]
    k, _reserved, needs = struct.unpack_from("<HHI", data, 24)
    p = 4 * h
    words = [int.from_bytes(data[p + WORD_BYTES * i:p + WORD_BYTES * (i + 1)], "big") for i in range(n)]
    p += WORD_BYTES * n
    mapping = [struct.unpack_from("<HH", data, p + ENTRY_BYTES * i) for i in range(m)]
    p += ENTRY_BYTES * m
    check_entries(b, n, mapping)
    if needs & ~known_needs:
        raise LoadError(f"needs ${needs:08X}: a bit this firmware doesn't know", R_NEEDS, E_UCNEED)
    if calls is not None and b == 1 and k > calls:
        raise LoadError(f"it calls {k} entries of the call table; this firmware's has {calls}", R_CALLS, E_UCNEED)
    return MC(b, revision, words, mapping, data[p:p + c], name, k, needs)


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


def ucload_command(args):
    """UCLOAD's own checks, at the command (contracts/host.md): ("EMPTY", 0) or ("LOAD", length). Raises LoadError
    with E_PARAM: +0 isn't 1, a reserved bit is set (+1's bits 1-7, +2-3), or the length is under UCLOAD_MIN or
    over UCLOAD_MAX, or isn't 0 with EMPTY. Such a refusal changes nothing."""
    args = bytes(args)
    if len(args) != 8:
        raise LoadError("UCLOAD's LEN is 8", status=E_PARAM)
    bank, flags, reserved, length = struct.unpack("<BBHI", args)
    if bank != 1 or flags & ~U_EMPTY or reserved:
        raise LoadError("UCLOAD: +0 is 1, and +1's bits 1-7 and +2-3 are reserved", status=E_PARAM)
    if flags & U_EMPTY:
        if length:
            raise LoadError("UCLOAD's EMPTY takes a length of 0", status=E_PARAM)
        return "EMPTY", 0
    if not UCLOAD_MIN <= length <= UCLOAD_MAX:
        raise LoadError(f"a length of {length}: {UCLOAD_MIN}-{UCLOAD_MAX}", status=E_PARAM)
    return "LOAD", length


@dataclass
class Store:
    """What a loaded card holds: the control store, the mapping RAM, the constant ROM, VER's revision, bank 0's
    call table's length and OVINFO; and UCLOAD's transfer while one is open (contracts/host.md, firmware.md)."""
    cstore: list = field(default_factory=lambda: [0] * (2 * BANK_WORDS))
    mapping: list = field(default_factory=lambda: [NO_ROUTINE] * MAP_ENTRIES)
    named: set = field(default_factory=set)     # the entries an image named: the front end's E_NOUCODE check
    crom: list = field(default_factory=list)
    revision: int = 0
    ucode: bool = False                         # STATUS's UCODE
    calls: int = 0                              # bank 0's call table's entries (its header's k)
    loaded: object = None                       # the overlay in bank 1: (MC, its CRC), or None
    loading: object = None                      # an open UCLOAD: the bytes so far and the length, or None
    known_needs: int = KNOWN_NEEDS              # the `needs` bits this card understands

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
        self.calls = mc.calls
        self.ucode = True
        self.loaded = self.loading = None

    def empty(self):
        """Bank 1 emptied: its words 0, the entries $180-$1BF the trap, OVINFO none (OOAP_U_EMPTY; and the first
        step of every UCLOAD)."""
        self.cstore[BANK_WORDS:] = [0] * BANK_WORDS
        for index in OVERLAY_MAP:
            self.mapping[index] = NO_ROUTINE
            self.named.discard(index)
        self.loaded = None

    def ucload_open(self, length):
        """UCLOAD's transfer opens: bank 1 is emptied at once, before a byte arrives."""
        self.empty()
        self.loading = (bytearray(), length)

    def ucload_data(self, chunk):
        """The transfer's bytes. Each word goes into bank 1 as it is complete; no entry points at it yet, so no
        job can reach it."""
        buf, length = self.loading
        start = len(buf)
        buf += bytes(chunk)[:length - start]
        if len(buf) < MC_FIXED:
            return
        h, n = buf[9], struct.unpack_from("<H", buf, 10)[0]
        for i in range(min(n, BANK_WORDS)):
            lo = 4 * h + WORD_BYTES * i
            if lo + WORD_BYTES > len(buf):
                break
            if lo + WORD_BYTES > start:
                self.cstore[BANK_WORDS + i] = int.from_bytes(buf[lo:lo + WORD_BYTES], "big")

    def ucload_close(self):
        """XFERDONE: (status, reason). The file is checked whole; only if every check passes are the entries
        written, and OVINFO set at the same moment. A refusal leaves bank 1 empty."""
        buf, _ = self.loading
        self.loading = None
        try:
            mc = parse_mc(buf, bank=1, calls=self.calls, known_needs=self.known_needs)
        except LoadError as e:
            self.empty()
            return e.status, e.reason
        for index, addr in mc.mapping:
            self.mapping[index] = addr
            self.named.add(index)
        self.loaded = (mc, struct.unpack_from("<I", buf, len(buf) - 4)[0])
        return 0, 0

    def ucload_abort(self):
        """XABORT, or any reset, while the transfer is open: bank 1 is left empty."""
        if self.loading is not None:
            self.loading = None
            self.empty()

    def overlay(self, data):
        """UCLOAD's whole path at once, for a model that takes a file from disk: the state is what the protocol's
        gives. Raises LoadError (with its status and reason) for a refused file, leaving bank 1 empty."""
        data = bytes(data)
        self.ucload_open(len(data))
        self.ucload_data(data)
        status, reason = self.ucload_close()
        if status:
            parse_mc(data, bank=1, calls=self.calls, known_needs=self.known_needs)    # the same error, raised
        return self.loaded[0]

    @property
    def ovinfo(self):
        """OVINFO, the card's registers $20-$2F: OVSTAT, OVREV, OVCALLS, OVCRC, OVNAME (contracts/host.md)."""
        if self.loaded is None:
            return bytes(8) + BLANK_NAME
        mc, crc = self.loaded
        return struct.pack("<BBHI", 1, mc.revision, mc.calls, crc) + mc.name
