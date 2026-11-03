# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The file formats and the updater protocol are Svalboard QMK's, as documented at the
# top of keyboards/svalboard/updater/updater.c and implemented by the host tools
# keyboards/svalboard/tools/make_update.py and sval_update.py of
# github.com/svalboard/qmk (GPL-2.0-or-later). This module follows those tools; the
# layouts and status names are interface facts.
"""Svalboard firmware files and the in-firmware updater's wire format.

A release ships **pair UF2s**: one file that installs both halves. It is the firmware
image from flash offset 0, whole 4 KiB sectors, then one sector holding the *pair
record* at ``0x270000`` — a 128-byte header that carries the image's 108-byte
**manifest** (its length, version, flags and SHA-512). The updater is sent the manifest
and the image, never the UF2 framing.

The per-half files (``…_left_…uf2``, ``…_right_…uf2``) have no pair record: they
install by hand, in BOOTSEL mode, and are refused here with the message KeyBard and the
firmware's own tool give.

Nothing is signed. The manifest's SHA-512 ties it to the image, and the person holding
the keyboard confirms the manifest with a key chord before anything is erased.
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

# -- UF2 and the image (make_update.py, update_image.c) ----------------------------------

UF2_MAGIC0, UF2_MAGIC1, UF2_MAGIC_END = 0x0A324655, 0x9E5D5157, 0x0AB16F30
UF2_FLAG_FAMILY = 0x00002000
RP2040_FAMILY = 0xE48BFF56
XIP_BASE = 0x10000000
SECTOR, PAGE = 4096, 256
PAGES_PER_SECTOR = SECTOR // PAGE
MAX_IMAGE = 0x160000
IMAGE_MIN, IMAGE_ALIGN = 0x200, 0x100

# -- the pair record ---------------------------------------------------------------------

PAIR_RECORD_OFFSET = 0x270000
PAIR_MAGIC = 0x55505653  # "SVPU"
PAIR_RECORD_VERSION = 1
PAIR_KIND_RELAY_SELF = 1
PAIR_RECORD_FMT = "<IHHB3sI108s"  # then a CRC u32
PAIR_RECORD_BYTES = 128

# -- the manifest (update_manifest.h) ----------------------------------------------------

MANIFEST_MAGIC = 0x50555653  # "SVUP"
MANIFEST_FMT = "<IHBBBBHHBBIII16s64s"
MANIFEST_BYTES = 108
MANIFEST_FIELDS = (
    "magic", "manifest_ver", "reserved0", "hand", "pointing_id", "keymap_id", "flags",
    "security_epoch", "storage_format", "updater_proto", "image_len", "fw_version",
    "reserved", "version", "sha512",
)
FLAG_RELEASE, FLAG_DIAGNOSTIC = 0x0001, 0x0002

HAND_LEFT, HAND_RIGHT, HAND_EITHER = 0, 1, 2
HANDS = {HAND_LEFT: "left", HAND_RIGHT: "right"}
POINTING = {0: "none", 1: "TrackPoint", 2: "PMW3360", 3: "PMW3389", 4: "Azoteq touchpad", 5: "any module"}
POINTING_AUTO = 5
KEYMAPS = {1: "sval", 2: "blank"}

# -- why a file is refused, worded as KeyBard and sval_update.py word it ------------------

FILE_MESSAGES = {
    "not-firmware": "This isn’t a Svalboard firmware file (.uf2).",
    "no-pair": (
        "This file updates one half only. The updater installs only files that update "
        "both halves (x4 on). To install it by hand, plug in the half it is for, press "
        "its RESET button twice, then drag the file onto the RPI-RP2 drive."
    ),
    "damaged": "This firmware file is damaged. Download it again, then choose it.",
    "newer": "This firmware file is newer than this program knows.",
    "one-side": (
        "This firmware file is for one half only. The updater installs only files "
        "that update both halves (x4 on)."
    ),
}


class FirmwareFileError(ValueError):
    """A firmware file that cannot be installed; ``str()`` is the sentence to show."""

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(FILE_MESSAGES[kind])
        self.kind = kind
        self.detail = detail


def _crc_table() -> list[int]:
    table = []
    for byte in range(256):
        crc = byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) if crc & 0x80000000 else (crc << 1)
            crc &= 0xFFFFFFFF
        table.append(crc)
    return table


_CRC_TABLE = _crc_table()


def crc32_mpeg2(data: bytes) -> int:
    """CRC-32/MPEG-2, the updater's image and record checksum."""
    crc = 0xFFFFFFFF
    table = _CRC_TABLE
    for byte in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ table[(crc >> 24) ^ byte]
    return crc


@dataclass(frozen=True)
class Manifest:
    """The 108-byte update manifest, raw and parsed."""

    raw: bytes

    def __post_init__(self) -> None:
        if len(self.raw) != MANIFEST_BYTES:
            raise ValueError(f"A manifest is {MANIFEST_BYTES} bytes, not {len(self.raw)}.")

    @property
    def fields(self) -> dict:
        return dict(zip(MANIFEST_FIELDS, struct.unpack(MANIFEST_FMT, self.raw)))

    def __getattr__(self, name: str):
        if name in MANIFEST_FIELDS:
            return self.fields[name]
        raise AttributeError(name)

    @property
    def version_string(self) -> str:
        return self.fields["version"].rstrip(b"\0").decode("ascii", "replace")

    @property
    def hash4(self) -> bytes:
        """The first four bytes of the manifest's own SHA-512: what ARM echoes and the
        person compares."""
        return hashlib.sha512(self.raw).digest()[:4]


@dataclass(frozen=True)
class Firmware:
    """An installable firmware: its manifest and the image it describes."""

    manifest: Manifest
    image: bytes
    #: Where it came from, for messages: a file name or a release asset.
    source: str = ""

    @property
    def version(self) -> str:
        return self.manifest.version_string

    @property
    def fw_version(self) -> int:
        return self.manifest.fw_version

    @property
    def keymap(self) -> str:
        return KEYMAPS.get(self.manifest.keymap_id, f"keymap {self.manifest.keymap_id}")

    @property
    def body_crc(self) -> int:
        """CRC-32/MPEG-2 over image bytes 0x100 onwards: what COMMIT carries."""
        return crc32_mpeg2(self.image[0x100:])


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def read_pair_uf2(data: bytes, source: str = "") -> Firmware:
    """The firmware in a release's pair UF2, refusing anything else as the firmware's
    own tool does."""
    if len(data) < 512 or _u32(data, 0) != UF2_MAGIC0 or _u32(data, 4) != UF2_MAGIC1:
        raise FirmwareFileError("not-firmware")
    if len(data) % 512:
        raise FirmwareFileError("damaged", "the length is not whole 512-byte blocks")
    count = len(data) // 512
    addresses = []
    for index in range(count):
        o = index * 512
        if (_u32(data, o), _u32(data, o + 4), _u32(data, o + 508)) != (
            UF2_MAGIC0, UF2_MAGIC1, UF2_MAGIC_END,
        ):
            raise FirmwareFileError("damaged", f"block {index}: bad magic")
        if (
            _u32(data, o + 8) != UF2_FLAG_FAMILY
            or _u32(data, o + 28) != RP2040_FAMILY
            or _u32(data, o + 16) != PAGE
        ):
            raise FirmwareFileError("no-pair", f"block {index}: not an RP2040 flash block")
        if _u32(data, o + 20) != index or _u32(data, o + 24) != count:
            raise FirmwareFileError("damaged", f"block {index}: misnumbered")
        addresses.append(_u32(data, o + 12) - XIP_BASE)

    record_at = count - PAGES_PER_SECTOR
    expected = [i * PAGE for i in range(record_at)] + [
        PAIR_RECORD_OFFSET + i * PAGE for i in range(PAGES_PER_SECTOR)
    ]
    if count % PAGES_PER_SECTOR or count < 2 * PAGES_PER_SECTOR or addresses != expected:
        raise FirmwareFileError("no-pair", "not an image followed by a pair-record sector")

    def page(index: int) -> bytes:
        return data[index * 512 + 32 : index * 512 + 32 + PAGE]

    sector = b"".join(page(record_at + i) for i in range(PAGES_PER_SECTOR))
    if _u32(sector, 0) != PAIR_MAGIC:
        raise FirmwareFileError("no-pair", "no pair record")
    if crc32_mpeg2(sector[: PAIR_RECORD_BYTES - 4]) != _u32(sector, PAIR_RECORD_BYTES - 4):
        raise FirmwareFileError("damaged", "the pair record's CRC does not match")
    magic, version, length, kind, reserved, image_offset, raw = struct.unpack_from(
        PAIR_RECORD_FMT, sector
    )
    if version != PAIR_RECORD_VERSION:
        raise FirmwareFileError("newer", f"pair record version {version}")
    if (
        length != PAIR_RECORD_BYTES
        or kind != PAIR_KIND_RELAY_SELF
        or image_offset != 0
        or reserved != b"\0\0\0"
        or sector[PAIR_RECORD_BYTES:] != b"\xff" * (SECTOR - PAIR_RECORD_BYTES)
    ):
        raise FirmwareFileError("damaged", "the pair record's fields are wrong")

    manifest = Manifest(bytes(raw))
    fields = manifest.fields
    if fields["magic"] != MANIFEST_MAGIC:
        raise FirmwareFileError("damaged", "the manifest's magic is wrong")
    area = b"".join(page(i) for i in range(record_at))
    length = fields["image_len"]
    if (
        not IMAGE_MIN <= length <= len(area)
        or len(area) - length >= SECTOR
        or length % IMAGE_ALIGN
        or length > MAX_IMAGE
        or area[length:] != b"\xff" * (len(area) - length)
    ):
        raise FirmwareFileError("damaged", "the image does not match its manifest")
    image = area[:length]
    if hashlib.sha512(image).digest() != fields["sha512"]:
        raise FirmwareFileError("damaged", "the image's SHA-512 does not match its manifest")
    if fields["hand"] != HAND_EITHER:
        raise FirmwareFileError("one-side")
    return Firmware(manifest, image, source)


# -- the updater's wire format (updater.c) -----------------------------------------------

OP_INFO, OP_MANIFEST, OP_ARM, OP_BEGIN, OP_CHUNK, OP_END, OP_STATUS = range(7)
OP_COMMIT, OP_ABORT, OP_REBIND = 7, 8, 9
OP_RELAY, OP_PAIR_MANIFEST = 0x0C, 0x0D

ARM_SINGLE, ARM_PAIR = 0, 1
ARM_PRE_APPROVED, ARM_BY_PAIR, ARM_NO_CHORD, ARM_PAIR_FLAG = 0x01, 0x02, 0x04, 0x08

STATUS_NAMES = (
    "OK", "INVALID", "UNAVAILABLE", "FLASH_ERR", "ACCEPTED", "BUSY", "NOT_CONFIRMED",
    "WRONG_HW", "BAD_SIG", "BAD_HASH", "BAD_IMAGE", "EPOCH", "OUT_OF_ORDER", "OVERRUN",
    "TOO_LARGE", "TIMEOUT", "OTHER_CLIENT", "UNSUPPORTED", "STORAGE",
)
OK, INVALID, UNAVAILABLE, ACCEPTED, BUSY, NOT_CONFIRMED = 0, 1, 2, 4, 5, 6
OUT_OF_ORDER, OTHER_CLIENT, UNSUPPORTED = 12, 16, 17

#: What a status means, for the person.
STATUS_TEXT = {
    "INVALID": "the keyboard did not understand the request",
    "UNAVAILABLE": "that half cannot be updated just now (is the split cable connected?)",
    "FLASH_ERR": "the keyboard could not write its flash",
    "BUSY": "the keyboard is busy with another update",
    "NOT_CONFIRMED": "the key chord was not made in time",
    "BAD_HASH": "the image arrived damaged",
    "BAD_IMAGE": "the keyboard refused the image",
    "EPOCH": "the keyboard refuses firmware this old",
    "STORAGE": "this firmware stores settings in an older format than the keyboard",
    "OUT_OF_ORDER": "a piece of the image arrived out of order",
    "OVERRUN": "more data arrived than the manifest announced",
    "TOO_LARGE": "the image is larger than the keyboard can take",
    "TIMEOUT": "the keyboard gave up waiting (30 s without a request)",
    "OTHER_CLIENT": "another program has taken over the update",
    "UNSUPPORTED": "this firmware has no updater",
}

STATE_NAMES = (
    "IDLE", "MANIFEST_LOADING", "CONFIRM_WAIT", "VERIFYING_MANIFEST", "ERASING",
    "RECEIVING", "VERIFYING_IMAGE", "VERIFIED", "COMMITTING", "ERROR", "RELAYING",
    "RELAYED", "SUBSIDE_COMMITTING",
)
ST_IDLE, ST_RECEIVING, ST_VERIFIED, ST_ERROR = 0, 5, 7, 9
ST_RELAYING, ST_RELAYED = 10, 11

RELAY_PHASES = (
    "idle", "start", "manifest", "checking and erasing", "sending", "end", "verifying",
    "verified", "commit", "committing", "probe", "done", "failed", "aborting",
)
PRESENCE_NONE, PRESENCE_MATCH, PRESENCE_VERSION = 0, 1, 2
PRESENCE_NAMES = ("none", "match", "version differs", "same hand", "invalid answer")

#: Updater protocols the half with USB may speak; the other half's relay is the same
#: from protocol 2 on.
USB_HALF_PROTOCOLS = (3, 4)
OTHER_HALF_PROTOCOLS = (2, 3, 4)


def status_name(code: int) -> str:
    return STATUS_NAMES[code] if code < len(STATUS_NAMES) else f"status {code}"


def status_text(code: int) -> str:
    name = status_name(code)
    return STATUS_TEXT.get(name, name)


def state_name(code: int) -> str:
    return STATE_NAMES[code] if code < len(STATE_NAMES) else f"state {code}"


@dataclass(frozen=True)
class UpdaterInfo:
    """INFO page 0 for one half."""

    status: int
    state: int
    protocol: int
    max_image: int
    pointing_id: int
    hand: int
    fw_version: int
    storage_format: int
    security_epoch: int
    flags: int
    chunk_max: int
    manifest_max: int
    report_bytes: int

    @property
    def answered(self) -> bool:
        return self.state != 0xFF

    @property
    def release_build(self) -> bool:
        return bool(self.flags & 0x04)

    @property
    def no_chord(self) -> bool:
        return bool(self.flags & 0x80)

    @property
    def hand_name(self) -> str:
        return HANDS.get(self.hand, f"hand {self.hand}")


def decode_info(status: int, r: bytes) -> UpdaterInfo:
    return UpdaterInfo(
        status=status,
        state=r[0],
        protocol=r[1],
        max_image=struct.unpack_from("<H", r, 6)[0] * 4096,
        pointing_id=r[11],
        hand=r[12],
        fw_version=struct.unpack_from("<I", r, 13)[0],
        storage_format=r[17],
        security_epoch=struct.unpack_from("<H", r, 18)[0],
        flags=r[20],
        chunk_max=r[22],
        manifest_max=r[23],
        report_bytes=r[24],
    )


@dataclass(frozen=True)
class UpdaterStatus:
    status: int
    state: int
    staged: int
    image_len: int
    sectors_erased: int
    sectors_to_erase: int
    last_error: int
    crc_lo16: int
    chord_made: bool
    other_half: int
    approval_held: bool


def decode_status(status: int, r: bytes) -> UpdaterStatus:
    return UpdaterStatus(
        status=status,
        state=r[0],
        staged=r[1] | r[2] << 8 | r[3] << 16,
        image_len=r[4] | r[5] << 8 | r[6] << 16,
        sectors_erased=struct.unpack_from("<H", r, 7)[0],
        sectors_to_erase=struct.unpack_from("<H", r, 9)[0],
        last_error=r[11],
        crc_lo16=struct.unpack_from("<H", r, 18)[0],
        chord_made=bool(r[20] & 1),
        other_half=r[21],
        approval_held=bool(r[22] & 1),
    )


@dataclass(frozen=True)
class RelayStatus:
    phase: int
    other_state: int
    other_error: int
    acked: int
    image_len: int
    other_erased: int
    other_to_erase: int
    unconfirmed: bool
    error: int
    state: int


def decode_relay(r: bytes) -> RelayStatus:
    return RelayStatus(
        phase=r[0],
        other_state=r[1],
        other_error=r[2],
        acked=r[3] | r[4] << 8 | r[5] << 16,
        image_len=r[6] | r[7] << 8 | r[8] << 16,
        other_erased=struct.unpack_from("<H", r, 9)[0],
        other_to_erase=struct.unpack_from("<H", r, 11)[0],
        unconfirmed=bool(r[19] & 2),
        error=r[20],
        state=r[21],
    )


def refusal(manifest: Manifest, info: UpdaterInfo, *, other: bool) -> str | None:
    """Why a half would refuse this manifest, as far as its INFO shows; None if no
    reason is seen. The firmware checks integrity and structure, never the hand or the
    pointing device."""
    protocols = OTHER_HALF_PROTOCOLS if other else USB_HALF_PROTOCOLS
    if info.protocol not in protocols:
        return (
            f"the half speaks updater protocol {info.protocol}; this program speaks "
            f"{', '.join(map(str, protocols))}. Install by hand in BOOTSEL mode."
        )
    if info.release_build and manifest.flags & FLAG_DIAGNOSTIC:
        return "it is a diagnostic build, which a release build refuses"
    if manifest.security_epoch < info.security_epoch:
        return "the keyboard refuses firmware this old"
    if manifest.storage_format < info.storage_format:
        return "it stores settings in an older format than the keyboard runs"
    if manifest.image_len > info.max_image:
        return "the image is larger than the half can take"
    return None


def pointing_warning(manifest: Manifest, info: UpdaterInfo) -> str | None:
    """A warning when the image drives another pointing device than the half's build."""
    if manifest.pointing_id == info.pointing_id:
        return None
    want = POINTING.get(manifest.pointing_id, f"pointing {manifest.pointing_id}")
    have = POINTING.get(info.pointing_id, f"pointing {info.pointing_id}")
    note = ""
    if manifest.pointing_id != POINTING_AUTO:
        note = f" Only a {want} module will work on it afterwards."
    return f"The image drives {want}; the {info.hand_name} half’s firmware drives {have}.{note}"
