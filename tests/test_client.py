# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The client-ID wrapper and the HID descriptor reading, with no keyboard attached."""

from __future__ import annotations

import struct

import pytest

from svalboard.hid.client import ClientError, ClientSession
from svalboard.hid.enumerate import _describe
from svalboard.hid.transport import ExchangeTimeout


class FakeTransport:
    """Plays the keyboard's side of the wrapper, broadcasting like the real thing."""

    report_length = 64

    def __init__(self, *, lease: int = 120, stray: bytes | None = None) -> None:
        self.lease = lease
        self.stray = stray
        self.next_id = 0x00010001
        self.valid: set[int] = set()
        self.sent: list[bytes] = []
        self.expire_next = False

    def exchange(self, payload, *, validate=None, timeout=None, retries=None) -> bytes:
        request = bytes(payload).ljust(64, b"\x00")
        self.sent.append(request)
        replies = []
        if self.stray is not None:
            # Another program's reply arrives first; the validator must skip it.
            replies.append(self.stray.ljust(64, b"\x00"))
        replies.append(self._answer(request))
        for reply in replies:
            if validate is None or validate(reply):
                return reply
        raise ExchangeTimeout("no matching reply")

    def _answer(self, request: bytes) -> bytes:
        client = struct.unpack_from("<I", request, 1)[0]
        if client == 0:
            new = self.next_id
            self.next_id += 1
            self.valid.add(new)
            return request[:25] + struct.pack("<IH", new, self.lease)
        if self.expire_next:
            self.expire_next = False
            self.valid.discard(client)
        if client not in self.valid:
            return request[:5] + bytes([0xFF, 0x01])
        # Echo the command and answer with a recognisable byte after it.
        return request[:7] + b"\x2A"


def test_a_session_bootstraps_and_wraps() -> None:
    transport = FakeTransport()
    session = ClientSession(transport)
    reply = session.sval(0x00)
    assert reply[:2] == b"\x00\x2A"
    bootstrap, wrapped = transport.sent
    assert bootstrap[0] == 0xDD and bootstrap[1:5] == b"\x00\x00\x00\x00"
    assert wrapped[0] == 0xDD
    assert struct.unpack_from("<I", wrapped, 1)[0] == session.client_id
    assert wrapped[5] == 0xDF and wrapped[6] == 0x00
    assert session.payload_room == 58


def test_someone_elses_reply_is_ignored() -> None:
    stray = bytes([0xDD]) + struct.pack("<I", 0x0B02A1) + bytes([0xDF, 0x00, 0x99])
    transport = FakeTransport(stray=stray)
    session = ClientSession(transport)
    assert session.via(0x01)[:2] == b"\x01\x2A"


def test_a_lapsed_id_is_renewed_and_the_request_resent() -> None:
    transport = FakeTransport()
    session = ClientSession(transport)
    session.sval(0x00)
    first = session.client_id
    transport.expire_next = True
    assert session.sval(0x0D)[:2] == b"\x0D\x2A"
    assert session.client_id != first


def test_an_unknown_protocol_is_reported() -> None:
    transport = FakeTransport()
    session = ClientSession(transport)
    session.bootstrap()
    original = transport._answer
    transport._answer = lambda request: request[:5] + bytes([0xFF, 0x03])
    with pytest.raises(ClientError):
        session.request(0x01, b"\x00")
    transport._answer = original


def test_oversized_requests_are_refused() -> None:
    session = ClientSession(FakeTransport())
    with pytest.raises(ValueError):
        session.request(0xDF, bytes(59))


def test_the_report_size_comes_from_the_descriptor() -> None:
    # The raw-HID report descriptor 白い熊's board serves: usage page 0xFF61, usage
    # 0x62, and 64 eight-bit fields in each direction.
    descriptor = bytes.fromhex(
        "0661ff0962a1010962150026ff009540750881020963150026ff00954075089102c0"
    )
    assert _describe(descriptor) == (0xFF61, 0x62, 64)
