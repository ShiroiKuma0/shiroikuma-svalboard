# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Reading the QMK console, which is how the Svalboard's live state can be seen.

On firmware before Svalboard QMK, the pointing-device settings — DPI, which side
scrolls, the auto-mouse layer and its timer — were not on the wire at all. Svalboard QMK
exposes them as VIA custom values, but ``SV_OUTPUT_STATUS`` still prints the live state
to QMK's debug console on a separate HID interface, and that remains the one view of
what the firmware is actually doing rather than what it has stored.

So this reads that interface. It is passive: the host cannot make the firmware print,
because only a physical key press executes a keycode. The application finds where
``SV_OUTPUT_STATUS`` is bound and asks for it to be pressed.

Nothing else reads this today — neither the web configurator nor Vial — which makes it
the one place a Svalboard's live pointing state can be seen at all.
"""

from __future__ import annotations

import errno
import os
import re
import select
from dataclasses import dataclass, field

from .enumerate import HidInterface, find_console

#: The console reports a line at a time, zero-padded; 32 bytes unless the interface's
#: descriptor says otherwise.
REPORT_LENGTH = 32


@dataclass
class Status:
    """Whatever could be parsed out of a status dump."""

    #: The firmware's own identity line, e.g.
    #: ``svalboard/trackball/pmw3389/right:vial @ v24.10.24``.
    board: str | None = None
    firmware: str | None = None

    #: The firmware calls these CPI, though the keycodes that change them are named
    #: SV_LEFT_DPI_INC and so on. Its wording wins here.
    left_cpi: int | None = None
    right_cpi: int | None = None
    left_scroll: bool | None = None
    right_scroll: bool | None = None
    achordion: bool | None = None
    mh_timer: int | None = None

    # Svalboard QMK's status (it dropped Achordion and the MH timer).
    axis_scroll_lock: bool | None = None
    natural_scroll: bool | None = None
    mouse_layer: bool | None = None
    #: Milliseconds; -1 means the mouse layer never times out.
    mouse_layer_timeout: int | None = None
    boost: int | None = None
    hw_revision: str | None = None
    scan_pre_us: int | None = None
    scan_post_us: int | None = None
    optical_debounce: bool | None = None
    #: The firmware's own warnings, e.g. that its settings were reset.
    warnings: list[str] = field(default_factory=list)

    #: Console lines that are not key-logger chatter. A live keyboard produces a
    #: great deal of that, and showing it back as "what was read" is useless.
    raw: list[str] = field(default_factory=list)
    #: How many key-logger lines were discarded, which is worth reporting: it shows
    #: the console is alive even when no status arrived.
    keylog_lines: int = 0

    @property
    def is_empty(self) -> bool:
        return not self.raw

    @property
    def recognised(self) -> bool:
        """Whether anything beyond raw text was understood."""
        return any(
            value is not None
            for value in (
                self.board, self.firmware, self.left_cpi, self.right_cpi,
                self.left_scroll, self.right_scroll, self.achordion, self.mh_timer,
                self.axis_scroll_lock, self.mouse_layer, self.hw_revision,
            )
        )

    def summary(self) -> str:
        parts = []
        if self.firmware:
            parts.append(f"firmware {self.firmware}")
        for cpi, scroll, side in (
            (self.left_cpi, self.left_scroll, "left"),
            (self.right_cpi, self.right_scroll, "right"),
        ):
            bits = []
            if cpi is not None:
                bits.append(f"{cpi} CPI")
            if scroll is not None:
                bits.append("scrolling" if scroll else "pointing")
            if bits:
                parts.append(f"{side} {', '.join(bits)}")
        if self.achordion is not None:
            parts.append(f"achordion {'on' if self.achordion else 'off'}")
        if self.mh_timer is not None:
            parts.append(f"mouse-key timer {self.mh_timer} ms")
        if self.mouse_layer is not None:
            text = f"mouse layer {'on' if self.mouse_layer else 'off'}"
            if self.mouse_layer and self.mouse_layer_timeout is not None:
                timeout = self.mouse_layer_timeout
                text += ", no timeout" if timeout < 0 else f", {timeout} ms"
            parts.append(text)
        if self.axis_scroll_lock is not None:
            parts.append(f"axis scroll lock {'on' if self.axis_scroll_lock else 'off'}")
        if self.natural_scroll is not None:
            parts.append(f"natural scroll {'on' if self.natural_scroll else 'off'}")
        if self.boost and self.boost > 1:
            parts.append(f"boost ×{self.boost}")
        if self.scan_pre_us is not None and self.scan_post_us is not None:
            parts.append(f"scan {self.scan_pre_us}/{self.scan_post_us} µs")
        if self.hw_revision:
            parts.append(f"hardware rev {self.hw_revision}")
        parts.extend(self.warnings)
        return " · ".join(parts)


#: QMK's key logger shares the console and chatters whenever a key moves. It is not
#: part of a status dump and would otherwise be mistaken for one arriving.
_KEYLOG = re.compile(r"^KL:\s", re.I)

_IDENTITY = re.compile(r"^(\S+)\s+@\s+(\S+)\s*$")
_SCROLL = re.compile(r"scroll\s*:?\s*(yes|no|on|off|true|false|[01])", re.I)
_CPI = re.compile(r"cpi\s*:?\s*(\d+)", re.I)
_ACHORDION = re.compile(r"achordion\s*:?\s*(yes|no|on|off|true|false|[01])", re.I)
_MH_TIMER = re.compile(r"m[hH]\s*keys?\s*timer\s*:?\s*(\d+)", re.I)
_YES_NO = r"(yes|no|on|off|true|false|[01])"
_AXIS = re.compile(r"axis\s+scroll\s+lock\s*:\s*" + _YES_NO, re.I)
_NATURAL = re.compile(r"natural\s+scroll\s*:\s*" + _YES_NO, re.I)
_MOUSE_LAYER = re.compile(r"mouse\s+layer\s*:\s*" + _YES_NO, re.I)
_MOUSE_TIMEOUT = re.compile(r"mouse\s+layer\s+timeout\s*:\s*(-?\d+)", re.I)
_BOOST = re.compile(r"boost\s*:.*\bmult\s*=\s*(\d+)", re.I)
_HW = re.compile(r"hw\s+rev\s*:\s*([^,]+)", re.I)
_SCAN = re.compile(r"scan\s+timing\s*:\s*pre\s+(\d+)\s*us\s*,\s*post\s+(\d+)", re.I)
_DEBOUNCE = re.compile(r"optical\s+debounce\s*:\s*" + _YES_NO, re.I)
_FIRMWARE_WARNINGS = ("settings were reset", "settings can't be saved")


def _truthy(text: str) -> bool:
    return text.strip().lower() in ("1", "true", "on", "yes")


def is_keylog(line: str) -> bool:
    return bool(_KEYLOG.match(line.strip()))


def parse(lines: list[str]) -> Status:
    """Read a status dump.

    The wording is the firmware's, taken from a real dump rather than guessed. Vial
    firmware printed this to the console::

        svalboard/trackball/pmw3389/right:vial @ v24.10.24
        Left Ptr: Scroll yes, cpi: 2400, Right Ptr: Scroll no, cpi: 1600
        Achordion: no, MH Keys Timer: 500

    Svalboard QMK types it instead (``output_keyboard_info`` in svalboard.c), keeping
    the first two lines and adding, among others::

        Axis Scroll Lock: yes (is Mac: 0), Natural Scroll: no, Mouse Layer: yes
            (left: yes, right: yes), Mouse Layer Timeout: 500 ms (-1 = none)
        BOOST: hold[2,3,5]=0,0,0  tg[2,3,5]=0,0,0  mult=1
        HW rev: A, Scan timing: pre 90 us, post 90 us, Optical debounce: on

    Both pointers share a line, so it is split on "Right Ptr" before the scroll and
    CPI values are read — otherwise the first match would claim both.
    """
    kept = [line for line in lines if not is_keylog(line)]
    status = Status(raw=kept, keylog_lines=len(lines) - len(kept))
    for line in kept:

        identity = _IDENTITY.match(line.strip())
        if identity and "/" in identity.group(1):
            status.board = identity.group(1)
            status.firmware = identity.group(2)
            continue

        if re.search(r"ptr", line, re.I):
            left, _, right = line.partition("Right Ptr")
            for segment, cpi_name, scroll_name in (
                (left, "left_cpi", "left_scroll"),
                (right, "right_cpi", "right_scroll"),
            ):
                if not segment:
                    continue
                cpi = _CPI.search(segment)
                if cpi:
                    setattr(status, cpi_name, int(cpi.group(1)))
                scroll = _SCROLL.search(segment)
                if scroll:
                    setattr(status, scroll_name, _truthy(scroll.group(1)))

        achordion = _ACHORDION.search(line)
        if achordion:
            status.achordion = _truthy(achordion.group(1))
        timer = _MH_TIMER.search(line)
        if timer:
            status.mh_timer = int(timer.group(1))

        for pattern, name in (
            (_AXIS, "axis_scroll_lock"),
            (_NATURAL, "natural_scroll"),
            (_MOUSE_LAYER, "mouse_layer"),
            (_DEBOUNCE, "optical_debounce"),
        ):
            found = pattern.search(line)
            if found:
                setattr(status, name, _truthy(found.group(1)))
        if (found := _MOUSE_TIMEOUT.search(line)):
            status.mouse_layer_timeout = int(found.group(1))
        if (found := _BOOST.search(line)):
            status.boost = int(found.group(1))
        if (found := _HW.search(line)):
            status.hw_revision = found.group(1).strip()
        if (found := _SCAN.search(line)):
            status.scan_pre_us, status.scan_post_us = int(found.group(1)), int(found.group(2))
        if any(line.strip().lower().startswith(w) for w in _FIRMWARE_WARNINGS):
            status.warnings.append(line.strip())

    return status


class ConsoleReader:
    """Collects console output for a while, then parses it."""

    def __init__(self, interface: HidInterface | None = None) -> None:
        if interface is None:
            found = find_console()
            interface = found[0] if found else None
        self.interface = interface
        self._fd: int | None = None

    @property
    def available(self) -> bool:
        return self.interface is not None

    def open(self) -> None:
        if self.interface is None:
            raise OSError("This keyboard exposes no QMK console interface.")
        if self._fd is None:
            self._fd = os.open(self.interface.node, os.O_RDONLY | os.O_NONBLOCK)

    def close(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            finally:
                self._fd = None

    def __enter__(self) -> ConsoleReader:
        self.open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def drain(self) -> None:
        """Discard anything already buffered, so a read reflects this moment."""
        while self._read_report(0.0) is not None:
            pass

    def _read_report(self, timeout: float) -> bytes | None:
        if self._fd is None:
            return None
        poller = select.poll()
        poller.register(self._fd, select.POLLIN)
        if not poller.poll(timeout * 1000.0):
            return None
        try:
            length = self.interface.report_length if self.interface else REPORT_LENGTH
            return os.read(self._fd, max(length, REPORT_LENGTH))
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return None
            raise

    def collect(self, *, seconds: float = 20.0, quiet: float = 1.0) -> list[str]:
        """Gather console text until a status dump arrives or the window closes.

        Stopping at the first quiet gap does not work here: QMK's key logger shares
        this console and chatters as soon as a key moves, so the first thing to
        arrive is the press itself. Waiting for quiet after *that* ended the capture
        before the status had been printed. So the window only closes early once
        something recognisable has actually been read.
        """
        import time

        text = ""
        deadline = time.monotonic() + seconds
        settled = None
        while time.monotonic() < deadline:
            report = self._read_report(0.1)
            if report:
                text += report.split(b"\x00")[0].decode("utf-8", "replace")
                settled = None
                continue
            lines = [line for line in text.splitlines() if line.strip()]
            if parse(lines).recognised:
                if settled is None:
                    settled = time.monotonic()
                elif time.monotonic() - settled > quiet:
                    break
        return [line for line in text.splitlines() if line.strip()]

    def read_status(self, *, seconds: float = 20.0) -> Status:
        return parse(self.collect(seconds=seconds))
