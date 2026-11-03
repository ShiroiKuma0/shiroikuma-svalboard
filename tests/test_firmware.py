# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Firmware files, the release list, and the updater's session against a simulated board."""

from __future__ import annotations

import hashlib
import struct

import pytest

from svalboard.protocol import firmware as fw
from svalboard.protocol import releases as rel
from svalboard.protocol.updater import Cancelled, Updater, run

# -- building files the way make_update.py does ------------------------------------------


def manifest_bytes(image: bytes, *, hand: int = fw.HAND_EITHER, version: str = "v9.9.9", fw_version: int = 99) -> bytes:
    return struct.pack(
        fw.MANIFEST_FMT, fw.MANIFEST_MAGIC, 2, 0, hand, 5, 1, fw.FLAG_RELEASE, 0, 2, 4,
        len(image), fw_version, 0, version.encode().ljust(16, b"\0"), hashlib.sha512(image).digest(),
    )


def block(address: int, data: bytes, number: int, count: int) -> bytes:
    return (
        struct.pack("<8I", fw.UF2_MAGIC0, fw.UF2_MAGIC1, fw.UF2_FLAG_FAMILY, address, 256, number, count, fw.RP2040_FAMILY)
        + data.ljust(476, b"\0")
        + struct.pack("<I", fw.UF2_MAGIC_END)
    )


def pair_uf2(image: bytes, manifest: bytes, *, spoil_crc: bool = False) -> bytes:
    head = struct.pack(fw.PAIR_RECORD_FMT, fw.PAIR_MAGIC, 1, 128, 1, b"\0\0\0", 0, manifest)
    crc = fw.crc32_mpeg2(head) ^ (1 if spoil_crc else 0)
    record = (head + struct.pack("<I", crc)).ljust(fw.SECTOR, b"\xff")
    padded = image + b"\xff" * (-len(image) % fw.SECTOR)
    pages = [(fw.XIP_BASE + i, padded[i : i + 256]) for i in range(0, len(padded), 256)]
    pages += [(fw.XIP_BASE + fw.PAIR_RECORD_OFFSET + i, record[i : i + 256]) for i in range(0, fw.SECTOR, 256)]
    return b"".join(block(a, d, n, len(pages)) for n, (a, d) in enumerate(pages))


IMAGE = bytes((i * 7) & 0xFF for i in range(0x1300))


def test_a_pair_file_gives_its_manifest_and_image() -> None:
    firmware = fw.read_pair_uf2(pair_uf2(IMAGE, manifest_bytes(IMAGE)))
    assert firmware.image == IMAGE
    assert firmware.version == "v9.9.9" and firmware.fw_version == 99 and firmware.keymap == "sval"
    assert firmware.manifest.hash4 == hashlib.sha512(firmware.manifest.raw).digest()[:4]


def test_the_crc_is_mpeg2() -> None:
    assert fw.crc32_mpeg2(b"123456789") == 0x0376E6E7


@pytest.mark.parametrize(
    ("data", "kind"),
    [
        (b"not a uf2" * 100, "not-firmware"),
        (pair_uf2(IMAGE, manifest_bytes(IMAGE), spoil_crc=True), "damaged"),
        (pair_uf2(IMAGE, manifest_bytes(IMAGE, hand=fw.HAND_LEFT)), "one-side"),
        (pair_uf2(IMAGE, manifest_bytes(IMAGE[:-256] + b"\0" * 256)), "damaged"),
    ],
)
def test_files_the_updater_refuses(data: bytes, kind: str) -> None:
    with pytest.raises(fw.FirmwareFileError) as caught:
        fw.read_pair_uf2(data)
    assert caught.value.kind == kind


def test_a_one_half_file_is_sent_to_bootsel() -> None:
    padded = IMAGE + b"\xff" * (-len(IMAGE) % 256)
    pages = [(fw.XIP_BASE + i, padded[i : i + 256]) for i in range(0, len(padded), 256)]
    data = b"".join(block(a, d, n, len(pages)) for n, (a, d) in enumerate(pages))
    with pytest.raises(fw.FirmwareFileError) as caught:
        fw.read_pair_uf2(data)
    assert caught.value.kind == "no-pair" and "RPI-RP2" in str(caught.value)


# -- releases ----------------------------------------------------------------------------


def release(tag: str, prerelease: bool = False, files: bool = True) -> dict:
    assets = [{"name": f"svalboard_sval_{tag}.uf2", "browser_download_url": "u", "size": 1}] if files else []
    return {"tag_name": tag, "prerelease": prerelease, "assets": assets, "body": "notes"}


def test_versions_compare_by_number_then_stable_over_test() -> None:
    assert rel.version_tuple("v4.3.4") == (4, 3, 4)
    assert rel.is_newer("v4.4", "v4.3.4")
    assert not rel.is_newer("v4.3.4", "v4.3.4")
    assert rel.is_newer("v4.3.4", "x4.3.4")
    assert not rel.is_newer("x4.3.4", "v4.3.4")
    assert not rel.is_newer("v4.3.3", "v4.3.4")


def test_the_latest_release_with_a_pair_file() -> None:
    found = rel.parse_releases([
        release("x4.4", prerelease=True), release("v4.3.4"), release("v4.3.3"), release("x3.1", True, files=False),
    ])
    assert rel.latest(found).tag == "v4.3.4"
    assert rel.latest(found, test_builds=True).tag == "x4.4"
    assert found[1].pair_asset("sval").name == "svalboard_sval_v4.3.4.uf2"
    assert found[1].pair_asset("blank") is None


# -- the updater against a simulated board ------------------------------------------------


class FakeBoard:
    """Just enough of updater.c to walk the pair install: the right half has USB."""

    USB, OTHER = 1, 0

    def __init__(self, firmware: fw.Firmware, *, protocol: int = 4) -> None:
        self.fw = firmware
        self.protocol = protocol
        self.client_id = 1
        self.age = 0.0
        self.state = fw.ST_IDLE
        self.hand = None
        self.filled = 0
        self.nonce = 0
        self.staged = bytearray()
        self.chord = False
        self.held = False
        self.relay_polls = 0
        self.installed: list[int] = []
        self.aborted = False
        self.ops: list[int] = []

        class Transport:
            report_length = 64

        self.transport = Transport()

    def bootstrap(self) -> int:
        self.client_id += 1
        self.age = 0.0
        return self.client_id

    def _info(self, hand: int) -> bytes:
        r = bytearray(54)
        r[0], r[1] = fw.ST_IDLE, self.protocol
        struct.pack_into("<H", r, 6, 0x160)
        r[11] = 5
        r[12] = self.USB if hand in (0xFF, self.USB) else self.OTHER
        struct.pack_into("<I", r, 13, 17)
        r[17] = 2
        r[20] = 0x04
        r[22], r[23], r[24] = 50, 52, 64
        return bytes(r)

    def request(self, protocol, payload, *, echo=None, timeout=None, retries=None) -> bytes:
        op, hand, args = payload[2], payload[3], payload[4:]
        self.ops.append(op)
        status, r = self._handle(op, hand, args)
        return bytes(payload[:3]) + bytes([status]) + bytes(r).ljust(54, b"\0")

    def _handle(self, op, hand, args):
        f = self.fw
        if op == fw.OP_INFO:
            return fw.OK, self._info(hand)
        if op == fw.OP_STATUS:
            r = bytearray(54)
            r[0] = self.state
            struct.pack_into("<H", r, 18, f.body_crc & 0xFFFF if self.state == fw.ST_VERIFIED else 0)
            r[20] = 1 if self.chord else 0
            r[21] = fw.PRESENCE_MATCH
            r[22] = 1 if self.held else 0
            return fw.OK, r
        if op in (fw.OP_MANIFEST, fw.OP_PAIR_MANIFEST):
            if op == fw.OP_MANIFEST:
                self.hand = hand
                self.state = 1
            return fw.OK, bytes([args[0] + args[1]])
        if op == fw.OP_ARM:
            self.nonce += 1
            self.state = 2
            pair = args[0] == 1
            flags = fw.ARM_PAIR_FLAG if pair else 0
            if not pair and hand == self.USB and self.held:
                flags |= fw.ARM_PRE_APPROVED | fw.ARM_BY_PAIR
                self.held = False
            self.chord = True  # the person makes the chord at once
            hash4 = f.manifest.hash4
            return fw.OK, struct.pack("<I", self.nonce) + hash4 + (hash4 if pair else bytes(4)) + bytes([flags])
        if op == fw.OP_BEGIN:
            self.state = fw.ST_RECEIVING
            self.staged = bytearray()
            return fw.ACCEPTED, b""
        if op == fw.OP_CHUNK:
            offset = args[0] | args[1] << 8 | args[2] << 16
            n = args[3]
            assert offset == len(self.staged)
            self.staged += args[4 : 4 + n]
            return fw.OK, struct.pack("<I", len(self.staged))[:3]
        if op == fw.OP_END:
            assert bytes(self.staged) == f.image
            self.state = fw.ST_VERIFIED
            return fw.ACCEPTED, b""
        if op == fw.OP_COMMIT:
            assert struct.unpack_from("<H", args, 4)[0] == f.body_crc & 0xFFFF
            if hand == self.OTHER and self.state == fw.ST_VERIFIED:
                self.state = fw.ST_RELAYING
            elif hand == self.OTHER and self.state == fw.ST_RELAYED:
                self.installed.append(self.OTHER)
                self.state = fw.ST_IDLE
                self.held = self.protocol >= 4
                self.chord = False
            else:
                self.installed.append(self.USB)
            return fw.ACCEPTED, b""
        if op == fw.OP_RELAY:
            self.relay_polls += 1
            if self.relay_polls > 2:
                self.state = fw.ST_RELAYED
            r = bytearray(54)
            r[0] = 4
            r[21] = self.state
            return fw.OK, r
        if op == fw.OP_ABORT:
            self.aborted = True
            self.state = fw.ST_IDLE
            return fw.OK, b""
        if op == fw.OP_REBIND:
            return fw.OK, b""
        return fw.INVALID, b""


@pytest.fixture
def firmware() -> fw.Firmware:
    return fw.read_pair_uf2(pair_uf2(IMAGE, manifest_bytes(IMAGE)))


def test_both_halves_are_installed_with_one_chord(firmware: fw.Firmware) -> None:
    board = FakeBoard(firmware)
    events = []
    updater = Updater(board, lambda kind, **data: events.append(kind))
    plan = updater.plan(firmware)
    assert plan.one_chord and plan.usb.hand == 1 and plan.other.hand == 0
    run(board, plan, lambda kind, **data: events.append((kind, data)), __import__("threading").Event())
    # The other half first, then the one with USB.
    assert board.installed == [FakeBoard.OTHER, FakeBoard.USB]
    chords = [e for e in events if isinstance(e, tuple) and e[0] == "chord"]
    assert len(chords) == 1 and chords[0][1]["both"]


def test_protocol_three_asks_for_the_chord_twice(firmware: fw.Firmware) -> None:
    board = FakeBoard(firmware, protocol=3)
    events = []
    plan = Updater(board).plan(firmware)
    run(board, plan, lambda kind, **data: events.append(kind), __import__("threading").Event())
    assert events.count("chord") == 2
    assert board.installed == [FakeBoard.OTHER, FakeBoard.USB]


def test_cancelling_before_the_commit_aborts_and_installs_nothing(firmware: fw.Firmware) -> None:
    import threading

    board = FakeBoard(firmware)
    cancel = threading.Event()

    def report(kind, **data):
        if kind == "chord_done":
            cancel.set()

    plan = Updater(board).plan(firmware)
    with pytest.raises(Cancelled):
        run(board, plan, report, cancel)
    assert board.installed == [] and board.aborted
    assert fw.OP_COMMIT not in board.ops


def test_the_session_follows_a_renewed_client_id(firmware: fw.Firmware) -> None:
    import threading

    board = FakeBoard(firmware)
    plan = Updater(board).plan(firmware)
    original = board.request

    def ageing(*args, **kwargs):
        board.age += 10.0  # every request looks ten seconds later
        return original(*args, **kwargs)

    board.request = ageing
    run(board, plan, lambda *a, **k: None, threading.Event())
    assert fw.OP_REBIND in board.ops
    assert board.installed == [FakeBoard.OTHER, FakeBoard.USB]


def test_refusals_seen_before_anything_is_sent(firmware: fw.Firmware) -> None:
    info = fw.decode_info(0, FakeBoard(firmware)._info(1))
    assert fw.refusal(firmware.manifest, info, other=False) is None
    old = fw.UpdaterInfo(**{**info.__dict__, "storage_format": 3})
    assert "older format" in fw.refusal(firmware.manifest, old, other=False)
    assert fw.pointing_warning(firmware.manifest, info) is None
