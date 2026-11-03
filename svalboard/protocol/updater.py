# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The session follows the host side of Svalboard QMK's in-firmware updater, as
# documented at the top of keyboards/svalboard/updater/updater.c and carried out by
# keyboards/svalboard/tools/sval_update.py ("pair") of github.com/svalboard/qmk
# (GPL-2.0-or-later).
"""Installing firmware on both halves over USB, with the board's own updater.

The board does the dangerous part itself, and guards it:

1. The manifest goes first. The board checks it and shows nothing has changed yet.
2. **ARM** binds the session to this program's client ID and a fresh nonce, and the
   board waits for a physical **key chord** — Index South + Middle South held for a
   second on the half with USB. Nothing is erased before that chord; a program alone
   cannot install anything.
3. The image streams into a *staging slot*, away from the running firmware, and the
   board hashes it against the manifest's SHA-512.
4. Only a **COMMIT** carrying the image's CRC copies the staged image over the running
   one, and the board restarts into it.

Both halves are updated, the one without USB first: its image is staged on the half
with USB and relayed over the split cable, and that half checks it again itself. On
updater protocol 4 one chord approves both halves; on protocol 3 the chord is made
twice.

The other half goes first because a new release may not talk to an old one: once the
half with USB restarts, the other might no longer be reachable through it.

Everything runs on the caller's thread and reports through ``report``; the GUI runs it
on a worker thread. ``cancel`` is honoured until the first commit — after it the halves
are already changing and stopping would leave them on different releases.
"""

from __future__ import annotations

import struct
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ..hid.client import VIA, ClientSession
from ..hid.transport import TransportError
from .constants import UPDATE_CHANNEL, Via
from .firmware import (
    ACCEPTED,
    ARM_BY_PAIR,
    ARM_PAIR,
    ARM_PAIR_FLAG,
    ARM_PRE_APPROVED,
    ARM_SINGLE,
    HANDS,
    OK,
    OP_ABORT,
    OP_ARM,
    OP_BEGIN,
    OP_CHUNK,
    OP_COMMIT,
    OP_END,
    OP_INFO,
    OP_MANIFEST,
    OP_PAIR_MANIFEST,
    OP_REBIND,
    OP_RELAY,
    OP_STATUS,
    OTHER_CLIENT,
    OUT_OF_ORDER,
    PRESENCE_MATCH,
    PRESENCE_NAMES,
    PRESENCE_VERSION,
    ST_ERROR,
    ST_IDLE,
    ST_RECEIVING,
    ST_RELAYED,
    ST_RELAYING,
    ST_VERIFIED,
    USB_HALF_PROTOCOLS,
    Firmware,
    Manifest,
    UpdaterInfo,
    UpdaterStatus,
    decode_info,
    decode_relay,
    decode_status,
    pointing_warning,
    refusal,
    state_name,
    status_name,
    status_text,
)

HAND_SELF = 0xFF

#: Renew the client ID (and REBIND the session to it) this often, as KeyBard does;
#: well inside the 120 s lease, so the wrapper never renews it behind our back.
REBIND_EVERY = 50.0

#: Chord: the board waits about 30 s for it.
CHORD_WAIT = 35.0

#: How the person confirms, per half with USB.
CHORD_KEYS = {
    0: "Index South + Middle South on the left half (C and V on a QWERTY layer)",
    1: "Index South + Middle South on the right half (M and , on a QWERTY layer)",
}


class UpdateError(RuntimeError):
    """The update stopped; ``str()`` says why and what state the board is in."""


class Cancelled(UpdateError):
    pass


@dataclass
class Plan:
    """What an install will do, checked before anything is sent."""

    firmware: Firmware
    usb: UpdaterInfo
    other: UpdaterInfo
    warnings: list[str] = field(default_factory=list)

    @property
    def one_chord(self) -> bool:
        return self.usb.protocol >= 4

    @property
    def chord_keys(self) -> str:
        return CHORD_KEYS.get(self.usb.hand, "Index South + Middle South on the half with USB")


Report = Callable[..., None]


class Updater:
    """One update over one open client session."""

    def __init__(
        self,
        session: ClientSession,
        report: Report | None = None,
        cancel: threading.Event | None = None,
    ) -> None:
        self.session = session
        self.report = report or (lambda *_a, **_k: None)
        self.cancel = cancel or threading.Event()
        self._nonce: int | None = None
        self._hand = HAND_SELF
        self._bound_id: int | None = None
        self._rebind_allowed = True
        self._committed = False

    # -- one op --------------------------------------------------------------------

    def _raw(self, op: int, args: bytes, hand: int, *, careful: bool) -> tuple[int, bytes]:
        body = bytes([Via.CUSTOM_SET_VALUE, UPDATE_CHANNEL, op, hand]) + bytes(args)
        # A lost reply to ARM, BEGIN, END or COMMIT must not be answered by sending the
        # op again: the second would be refused, or arm a second session. Those wait
        # longer and are not retried.
        kwargs = {"timeout": 2.0, "retries": 0} if careful else {"timeout": 1.0, "retries": 3}
        reply = self.session.request(VIA, body, echo=body[:3], **kwargs)
        if reply[0] == Via.UNHANDLED:
            raise UpdateError("This firmware has no updater; install by hand in BOOTSEL mode.")
        return reply[3], reply[4:]

    def _op(self, op: int, args: bytes = b"", hand: int | None = None, *, careful: bool = False):
        hand = self._hand if hand is None else hand
        self._keep_bound()
        status, reply = self._raw(op, args, hand, careful=careful)
        if (
            status == OTHER_CLIENT
            and self._nonce is not None
            and self.session.client_id != self._bound_id
        ):
            # The wrapper renewed the ID by itself (the lease lapsed): move the session.
            self._rebind()
            status, reply = self._raw(op, args, hand, careful=careful)
        return status, reply

    def _need(self, what: str, got: tuple[int, bytes], *want: int) -> bytes:
        status, reply = got
        if status not in want:
            extra = ""
            if status != OK:
                try:
                    s = self.status()
                    extra = f" The board is in {state_name(s.state)}, last error {status_name(s.last_error)}."
                except TransportError:
                    pass
            raise UpdateError(f"{what}: {status_text(status)} ({status_name(status)}).{extra}")
        return reply

    def _keep_bound(self) -> None:
        if (
            self._nonce is not None
            and self._rebind_allowed
            and self.session.age >= REBIND_EVERY
        ):
            self.session.bootstrap()
            self._rebind()

    def _rebind(self) -> None:
        assert self._nonce is not None
        status, _ = self._raw(OP_REBIND, struct.pack("<I", self._nonce), self._hand, careful=False)
        if status != OK:
            raise UpdateError(f"Moving the update to a new client ID failed: {status_text(status)}.")
        self._bound_id = self.session.client_id

    def _check_cancel(self) -> None:
        if self.cancel.is_set() and not self._committed:
            raise Cancelled("Cancelled. Nothing was installed.")

    # -- reading -------------------------------------------------------------------

    def info(self, hand: int = HAND_SELF) -> UpdaterInfo:
        return decode_info(*self._op(OP_INFO, b"", hand))

    def firmware_tag(self) -> str:
        """This half's release tag (INFO page 1), e.g. ``v4.3.4``; "" if not reported."""
        status, reply = self._op(OP_INFO, b"\x01", HAND_SELF)
        if status != OK or reply[0] != 1:
            return ""
        return reply[5:21].rstrip(b"\0").decode("ascii", "replace")

    def status(self, hand: int | None = None) -> UpdaterStatus:
        return decode_status(*self._op(OP_STATUS, b"", hand))

    def _presence(self, hand: int, timeout: float) -> UpdaterStatus:
        deadline = time.monotonic() + timeout
        while True:
            s = self.status(hand)
            if s.other_half in (PRESENCE_MATCH, PRESENCE_VERSION) or time.monotonic() >= deadline:
                return s
            time.sleep(0.25)

    # -- planning ------------------------------------------------------------------

    def plan(self, firmware: Firmware) -> Plan:
        """Check the firmware against both halves; nothing is sent but questions."""
        usb = self.info()
        if usb.protocol not in USB_HALF_PROTOCOLS:
            raise UpdateError(
                f"This half speaks updater protocol {usb.protocol}; this program speaks "
                f"{' and '.join(map(str, USB_HALF_PROTOCOLS))}. Install by hand in BOOTSEL mode."
            )
        if usb.report_bytes != self.session.transport.report_length:
            raise UpdateError(
                f"The board reports {usb.report_bytes}-byte reports, the interface "
                f"{self.session.transport.report_length}."
            )
        if usb.hand not in HANDS:
            raise UpdateError("This half has no side set, so the updater cannot tell the halves apart.")
        other = usb.hand ^ 1
        self._hand = usb.hand
        presence = self._presence(usb.hand, 5.0)
        if presence.other_half not in (PRESENCE_MATCH, PRESENCE_VERSION):
            raise UpdateError(
                "The other half does not answer "
                f"({PRESENCE_NAMES[presence.other_half] if presence.other_half < len(PRESENCE_NAMES) else presence.other_half}). "
                "Connect the split cable and try again."
            )
        other_info = self.info(other)
        if not other_info.answered:
            raise UpdateError("The other half does not answer its updater. Connect the split cable and try again.")
        for info, is_other in ((other_info, True), (usb, False)):
            why = refusal(firmware.manifest, info, other=is_other)
            if why:
                raise UpdateError(f"The {info.hand_name} half would refuse this firmware: {why}.")
        warnings = [
            w for w in (pointing_warning(firmware.manifest, i) for i in (usb, other_info)) if w
        ]
        return Plan(firmware, usb, other_info, warnings)

    # -- installing ----------------------------------------------------------------

    def install(self, plan: Plan) -> None:
        """Both halves: the other one through this one, then this one. Returns once the
        half with USB has taken its COMMIT and is restarting."""
        fw = plan.firmware
        usb_hand, other_hand = plan.usb.hand, plan.usb.hand ^ 1
        pieces = (plan.usb.manifest_max, plan.usb.chunk_max)

        self.report("step", text=f"The {HANDS[other_hand]} half (through the split cable)")
        self._session(
            fw, other_hand, pieces, plan,
            pair_with=fw.manifest if plan.one_chord else None, usb_hand=usb_hand,
        )
        self._relay_and_commit(fw)

        if plan.one_chord:
            s = self.status(usb_hand)
            if not s.approval_held:
                raise UpdateError(
                    f"The {HANDS[other_hand]} half is updated, but the approval for the "
                    f"{HANDS[usb_hand]} half has lapsed: the halves now differ. Run the "
                    "update again to finish it (one chord)."
                )

        self.report("step", text=f"The {HANDS[usb_hand]} half (the one with USB)")
        self._session(fw, usb_hand, pieces, plan, by_pair=plan.one_chord, usb_hand=usb_hand)
        status, reply = self._op(OP_COMMIT, struct.pack("<IH", self._nonce, fw.body_crc & 0xFFFF), careful=True)
        self._need("Committing", (status, reply), ACCEPTED)
        self._nonce = None
        self.report("step", text="The keyboard writes the new firmware and restarts")

    def _session(
        self,
        fw: Firmware,
        hand: int,
        pieces: tuple[int, int],
        plan: Plan,
        *,
        pair_with: Manifest | None = None,
        by_pair: bool = False,
        usb_hand: int,
    ) -> None:
        manifest_piece, chunk_piece = pieces
        self._hand = hand
        self._check_cancel()

        raw = fw.manifest.raw
        for offset in range(0, len(raw), manifest_piece):
            piece = raw[offset : offset + manifest_piece]
            r = self._need("Sending the manifest", self._op(OP_MANIFEST, bytes([offset, len(piece)]) + piece), OK)
            if r[0] != offset + len(piece):
                raise UpdateError(f"The board holds {r[0]} bytes of the manifest, not {offset + len(piece)}.")
        if pair_with is not None:
            raw = pair_with.raw
            for offset in range(0, len(raw), manifest_piece):
                piece = raw[offset : offset + manifest_piece]
                r = self._need(
                    "Sending the second manifest",
                    self._op(OP_PAIR_MANIFEST, bytes([offset, len(piece)]) + piece, usb_hand),
                    OK,
                )

        mode = ARM_PAIR if pair_with is not None else ARM_SINGLE
        r = self._need("Arming", self._op(OP_ARM, bytes([mode]), careful=True), OK)
        self._nonce = struct.unpack_from("<I", r, 0)[0]
        self._bound_id = self.session.client_id
        if r[4:8] != fw.manifest.hash4:
            raise UpdateError("The board’s manifest hash differs from the file’s. Nothing was installed.")
        flags = r[12] if plan.usb.protocol >= 4 else 0
        hashes = [fw.manifest.hash4.hex()]
        if pair_with is not None:
            if r[8:12] != pair_with.hash4 or not flags & ARM_PAIR_FLAG:
                raise UpdateError("The board’s second manifest hash differs from the file’s. Nothing was installed.")
            hashes.append(pair_with.hash4.hex())
        if by_pair and not flags & ARM_PRE_APPROVED:
            raise UpdateError(
                f"The {HANDS[hand]} half was not pre-approved by the first chord (the "
                "approval lapsed). Run the update again to finish this half."
            )

        if not (flags & (ARM_PRE_APPROVED | ARM_BY_PAIR)) and not plan.usb.no_chord:
            self.report("chord", hashes=hashes, keys=plan.chord_keys, both=pair_with is not None)
            self._poll(lambda s: s.chord_made, "Waiting for the key chord", CHORD_WAIT, cancellable=True)
            self.report("chord_done")
        else:
            self._poll(lambda s: s.chord_made, "Waiting for the approval", CHORD_WAIT)

        self._check_cancel()
        self._need("Starting", self._op(OP_BEGIN, struct.pack("<I", self._nonce), careful=True), ACCEPTED)

        def erasing(s: UpdaterStatus) -> None:
            if s.sectors_to_erase:
                self.report("progress", what="Erasing the staging area", done=s.sectors_erased, total=s.sectors_to_erase)

        self._poll(lambda s: s.state == ST_RECEIVING, "Checking the manifest and erasing", 120, each=erasing)

        image = fw.image
        offset = 0
        last_shown = -1
        while offset < len(image):
            self._check_cancel()
            n = min(chunk_piece, len(image) - offset)
            status, r = self._op(OP_CHUNK, struct.pack("<I", offset)[:3] + bytes([n]) + image[offset : offset + n])
            following = r[0] | r[1] << 8 | r[2] << 16
            if status == OK or (status == OUT_OF_ORDER and following <= len(image)):
                offset = following
            else:
                self._need(f"Sending the image at byte {offset}", (status, r), OK)
            shown = offset * 100 // len(image)
            if shown != last_shown:
                self.report("progress", what="Sending the image", done=offset, total=len(image))
                last_shown = shown

        self._need("Finishing the transfer", self._op(OP_END, struct.pack("<I", self._nonce), careful=True), ACCEPTED)
        s = self._poll(lambda s: s.state == ST_VERIFIED, "Verifying the image", 60)
        if s.crc_lo16 != fw.body_crc & 0xFFFF:
            raise UpdateError("The image the board holds differs from the file. Nothing was installed.")

    def _relay_and_commit(self, fw: Firmware) -> None:
        crc = struct.pack("<H", fw.body_crc & 0xFFFF)
        self._check_cancel()
        self._need(
            "Sending to the other half",
            self._op(OP_COMMIT, struct.pack("<I", self._nonce) + crc, careful=True),
            ACCEPTED,
        )
        deadline = time.monotonic() + 180
        while True:
            status, r = self._op(OP_RELAY)
            relay = decode_relay(r)
            if relay.state == ST_ERROR:
                s = self.status()
                raise UpdateError(
                    f"Sending to the other half failed: {status_text(s.last_error)} "
                    f"(the other half: {status_name(relay.other_error)}). Nothing was installed."
                )
            if relay.state == ST_RELAYED:
                break
            if relay.state != ST_RELAYING:
                raise UpdateError(f"Sending to the other half: unexpected state {state_name(relay.state)}.")
            if relay.phase == 4 and relay.image_len:
                self.report("progress", what="Sending to the other half", done=relay.acked, total=relay.image_len)
            elif relay.phase == 3 and relay.other_to_erase:
                self.report("progress", what="The other half erases", done=relay.other_erased, total=relay.other_to_erase)
            if time.monotonic() > deadline:
                raise UpdateError("Sending to the other half did not finish in 3 minutes.")
            if self.cancel.is_set():
                self._abort()
                raise Cancelled("Cancelled. Nothing was installed.")
            time.sleep(0.2)

        # From here the other half changes: no cancelling, and no REBIND (in
        # SUBSIDE_COMMITTING the board answers only INFO, STATUS and RELAY).
        self._committed = True
        self._rebind_allowed = False
        self.report("committing")
        self._need(
            "Committing the other half",
            self._op(OP_COMMIT, struct.pack("<I", self._nonce) + crc, careful=True),
            ACCEPTED,
        )
        self.report("step", text="The other half writes its new firmware and restarts")
        deadline = time.monotonic() + 30
        while True:
            s = self.status()
            if s.state == ST_ERROR:
                raise UpdateError(f"The other half’s commit failed: {status_text(s.last_error)}.")
            if s.state == ST_IDLE:
                break
            if time.monotonic() > deadline:
                raise UpdateError(f"The other half’s commit did not finish in 30 s ({state_name(s.state)}).")
            time.sleep(0.2)
        self._rebind_allowed = True

    def _poll(
        self,
        until: Callable[[UpdaterStatus], bool],
        what: str,
        timeout: float,
        *,
        cancellable: bool = False,
        each: Callable[[UpdaterStatus], None] | None = None,
    ) -> UpdaterStatus:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if cancellable:
                self._check_cancel()
            s = self.status()
            if s.state == ST_ERROR:
                raise UpdateError(f"{what}: {status_text(s.last_error)}. Nothing was installed on this half.")
            if until(s):
                return s
            if each is not None:
                each(s)
            time.sleep(0.2)
        raise UpdateError(f"{what}: no progress in {int(timeout)} s. Nothing was installed on this half.")

    def _abort(self) -> None:
        if self._nonce is None:
            return
        try:
            self._raw(OP_ABORT, struct.pack("<I", self._nonce), self._hand, careful=False)
        except TransportError:
            pass
        self._nonce = None

    def abort(self) -> None:
        """Clear a session left behind by a failure; never erases anything."""
        self._abort()


def run(
    session: ClientSession,
    plan: Plan,
    report: Report,
    cancel: threading.Event,
) -> None:
    """Install, aborting the board's session if anything goes wrong before a commit."""
    updater = Updater(session, report, cancel)
    try:
        updater.install(plan)
    except BaseException:
        if not updater._committed:
            updater.abort()
        raise


def confirm_after_restart(
    session: ClientSession, firmware: Firmware, report: Report, timeout: float = 15.0
) -> tuple[int, int | None, str]:
    """After the board came back: (this half's fw, the other's or None, presence)."""
    updater = Updater(session, report)
    deadline = time.monotonic() + timeout
    info = updater.info()
    hand = info.hand
    updater._hand = hand
    s = updater.status(hand)
    while s.other_half != PRESENCE_MATCH and time.monotonic() < deadline:
        time.sleep(0.5)
        s = updater.status(hand)
    mine = info.fw_version
    other = updater.info(hand ^ 1) if hand in HANDS else None
    theirs = other.fw_version if other is not None and other.answered else None
    presence = PRESENCE_NAMES[s.other_half] if s.other_half < len(PRESENCE_NAMES) else str(s.other_half)
    return mine, theirs, presence
