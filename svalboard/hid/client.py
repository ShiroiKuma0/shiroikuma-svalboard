# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The wrapper format is Svalboard QMK's client-ID protocol, as specified in
# modules/svalboard/core/docs/CLIENT_ID_PROTOCOL.md and implemented in client_wrapper.c
# of github.com/svalboard/qmk (GPL-2.0-or-later). It is an interface fact.
"""The client-ID session every Svalboard QMK request travels in.

The keyboard sends each reply to every program that has its raw-HID interface open, so
a reply has to say whom it is for. Svalboard QMK does that with a wrapper:

    request   DD <client id: u32 LE> <protocol> <payload…>
    reply     DD <client id: u32 LE> <protocol> <reply…>
    error     DD <client id: u32 LE> FF <code>

``protocol`` is ``DF`` for Svalboard commands and ``FE`` for VIA. An ID is obtained by
sending ID 0 with a 20-byte random nonce; the keyboard echoes the nonce with a fresh ID
and a lease in seconds (120 on the board this was written against). A lapsed ID earns
error 1, and the answer to that is simply to ask for a new one and send again.

This class hides all of it. :meth:`request` takes the protocol byte and the inner
payload and returns the inner reply — the command echo first — so callers see the same
shape as the unwrapped protocol had.
"""

from __future__ import annotations

import os
import struct
import threading
import time

from .transport import ExchangeTimeout, RawHidTransport, TransportError

WRAPPER = 0xDD
SVAL = 0xDF
VIA = 0xFE
ERROR = 0xFF

#: ``DD`` and the four ID bytes, then the protocol byte.
HEADER = 6

NONCE_LENGTH = 20
BOOTSTRAP_ID = 0x00000000
FAILED_ID = 0xFFFFFFFF

ERROR_INVALID_ID = 0x01
ERROR_NO_IDS = 0x02
ERROR_UNKNOWN_PROTOCOL = 0x03

#: Renew when this share of the lease has passed. The protocol suggests 66–75 %.
RENEW_AT = 0.7


class ClientError(TransportError):
    """The keyboard refused the wrapper itself — no ID, or a protocol it lacks."""


class ClientSession:
    """One client ID on one open transport."""

    def __init__(self, transport: RawHidTransport) -> None:
        self.transport = transport
        self.client_id: int | None = None
        self.lease = 0.0
        self._obtained = 0.0
        self._lock = threading.RLock()

    # -- the ID ------------------------------------------------------------------

    @property
    def payload_room(self) -> int:
        """Bytes of inner payload one report carries, after the wrapper header."""
        return self.transport.report_length - HEADER

    def bootstrap(self) -> int:
        """Obtain a fresh client ID."""
        with self._lock:
            nonce = os.urandom(NONCE_LENGTH)
            request = bytes([WRAPPER]) + struct.pack("<I", BOOTSTRAP_ID) + nonce
            reply = self.transport.exchange(
                request,
                validate=lambda data: data[0] == WRAPPER and data[5:25] == nonce,
            )
            client_id = struct.unpack_from("<I", reply, 25)[0]
            if client_id in (BOOTSTRAP_ID, FAILED_ID):
                code = reply[29] if client_id == FAILED_ID else 0
                raise ClientError(
                    f"The keyboard would not hand out a client ID (error {code})."
                )
            lease = struct.unpack_from("<H", reply, 29)[0]
            self.client_id = client_id
            self.lease = float(lease or 120)
            self._obtained = time.monotonic()
            return client_id

    @property
    def age(self) -> float:
        """Seconds since the current ID was obtained (infinite with none)."""
        if self.client_id is None:
            return float("inf")
        return time.monotonic() - self._obtained

    def _ensure_id(self) -> int:
        if self.client_id is None or (
            time.monotonic() - self._obtained > self.lease * RENEW_AT
        ):
            return self.bootstrap()
        return self.client_id

    # -- requests ----------------------------------------------------------------

    def request(
        self,
        protocol: int,
        payload: bytes,
        *,
        echo: bytes | None = None,
        timeout: float | None = None,
        retries: int | None = None,
    ) -> bytes:
        """Send one wrapped request and return the inner reply.

        ``echo`` is the prefix of the inner reply that marks it as the answer to this
        request — by default its first byte, the command. A longer echo (a command and
        an offset, say) keeps a late reply to an earlier request from being taken for
        this one.
        """
        if len(payload) > self.payload_room:
            raise ValueError(
                f"A wrapped request carries at most {self.payload_room} bytes; "
                f"got {len(payload)}."
            )
        expected = payload[:1] if echo is None else echo

        with self._lock:
            for attempt in range(2):
                client_id = self._ensure_id()
                header = bytes([WRAPPER]) + struct.pack("<I", client_id)
                packed_id = header[1:5]

                def ours(data: bytes) -> bool:
                    if data[0] != WRAPPER or data[1:5] != packed_id:
                        return False
                    if data[5] == ERROR:
                        return True
                    if data[5] != protocol:
                        return False
                    # Both protocols answer a command they cannot carry out by putting
                    # 0xFF where the command was; that is still the answer to this one.
                    return data[6] == ERROR or data[6 : 6 + len(expected)] == expected

                reply = self.transport.exchange(
                    header + bytes([protocol]) + payload,
                    validate=ours,
                    timeout=timeout,
                    retries=retries,
                )
                if reply[5] != ERROR:
                    return reply[HEADER:]
                code = reply[6]
                if code == ERROR_INVALID_ID and attempt == 0:
                    # The lease lapsed (or the keyboard restarted). Ask again and resend.
                    self.client_id = None
                    continue
                raise ClientError(_describe_error(code, protocol))
        raise ExchangeTimeout("The keyboard kept rejecting the client ID.")

    def sval(self, command: int, *rest: int | bytes, **kwargs) -> bytes:
        """A Svalboard (``DF``) command; returns the inner reply, command first."""
        return self.request(SVAL, bytes([command]) + _flatten(rest), **kwargs)

    def via(self, command: int, *rest: int | bytes, **kwargs) -> bytes:
        """A VIA command; returns VIA's reply, command first."""
        return self.request(VIA, bytes([command]) + _flatten(rest), **kwargs)


def _flatten(parts: tuple[int | bytes, ...]) -> bytes:
    out = bytearray()
    for part in parts:
        if isinstance(part, (bytes, bytearray)):
            out += part
        else:
            out.append(part & 0xFF)
    return bytes(out)


def _describe_error(code: int, protocol: int) -> str:
    if code == ERROR_INVALID_ID:
        return "The keyboard rejected our client ID twice in a row."
    if code == ERROR_NO_IDS:
        return "The keyboard has no client IDs left to hand out."
    if code == ERROR_UNKNOWN_PROTOCOL:
        return f"The keyboard does not speak protocol 0x{protocol:02X}."
    return f"The keyboard refused the request (wrapper error {code})."
