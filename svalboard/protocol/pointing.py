# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The report format and the touchpad values are Svalboard QMK's, as documented in
# keyboards/svalboard/docs/protocol.md (“Pointing hardware”, “Touchpad taps”,
# “Touchpad tuning”, “Touchpad mode”) of github.com/svalboard/qmk
# (GPL-2.0-or-later). They are interface facts.
"""Which pointing module each half has, and the touchpad's own settings.

``POINTING_HARDWARE`` (Sval ``0x2C``) answers, per half, which side it thinks it is,
which module its firmware drives, which module actually answered on the connector, and
whether the computer has the pad as a touchpad. A half whose module never answered says
so — which tells a loose cable from a software problem.

The touchpad settings are VIA custom values on channel 0 that the definition's menus
do not list. :func:`touchpad_menu` describes them in the menus' own format, so the
Board settings page shows them and they are read and written like every other value.
"""

from __future__ import annotations

from dataclasses import dataclass

# GET_INFO feature bits (Identity.features index, bit).
FEATURE2_POINTING_HARDWARE = 0x02  # features[1]
FEATURE3_PAD_GESTURES = 0x10  # features[2]
FEATURE3_PAD_TUNING = 0x20  # features[2]
FEATURE4_PAD_PALM = 0x01  # features[3]
FEATURE4_PAD_MODE = 0x02  # features[3]

FLAG_REPORT = 0x01
FLAG_LEFT = 0x02
FLAG_DRIVER = 0x04
FLAG_AUTO = 0x08
FLAG_OS_TOUCHPAD = 0x10
FLAG_NO_SIDE = 0x20
FLAG_OS_ASKS = 0x40

#: ``detected``: what answered on the connector.
DETECTED = {
    0: "not checked yet",
    1: "PMW3360 trackball",
    2: "PMW3389 trackball",
    3: "nothing",
    4: "an unknown trackball sensor",
    5: "Azoteq touchpad",
    6: "TrackPoint",
}

#: ``built_for``: the module the firmware drives.
BUILT_FOR = {
    0: "no module",
    1: "PMW3360 trackball",
    2: "PMW3389 trackball",
    5: "Azoteq touchpad",
    6: "TrackPoint",
}

TOUCHPAD = 5
NOTHING = 3


@dataclass(frozen=True)
class Half:
    """One half's block of the report."""

    flags: int
    built_for: int
    detected: int
    id0: int
    id1: int
    #: True for the half plugged into USB.
    usb: bool

    @property
    def present(self) -> bool:
        return bool(self.flags & FLAG_REPORT)

    @property
    def side(self) -> str:
        if self.flags & FLAG_NO_SIDE:
            return "no side yet"
        return "left" if self.flags & FLAG_LEFT else "right"

    @property
    def working(self) -> bool:
        return bool(self.flags & FLAG_DRIVER)

    @property
    def is_touchpad(self) -> bool:
        return self.detected == TOUCHPAD

    @property
    def module(self) -> str:
        return DETECTED.get(self.detected, f"module {self.detected}")

    def describe(self) -> str:
        """One line: what is fitted and whether it works."""
        if not self.present:
            return "No report — the other half is not connected, or runs older firmware."
        if self.detected == 0:
            return "Not checked yet — the half is still starting."
        if self.detected == NOTHING:
            return "Nothing answered on the pointing connector."
        text = self.module[0].upper() + self.module[1:]
        if self.detected == 4:
            text += f" (ID {self.id0:02X} {self.id1:02X})"
        text += ", working." if self.working else ", found but not running."
        if self.is_touchpad and self.working:
            if self.flags & FLAG_OS_TOUCHPAD:
                text += " The computer has it as a touchpad."
            elif self.flags & FLAG_OS_ASKS:
                text += " The computer asked for a touchpad; built-in gestures are on."
            else:
                text += " Working as a mouse with the pad’s built-in gestures."
        return text

    def advice(self) -> str:
        """What to do when nothing answered, or empty."""
        if self.present and self.detected == NOTHING:
            return (
                "The half looks for a module when it starts and again 3, 6, 12 and 30 "
                "seconds later, then stops. If the module was connected after that, "
                "unplug and replug the keyboard. If it still finds nothing, the fault "
                "is in the connection: a flat cable not fully seated or the wrong way "
                "round, a damaged cable, or the module itself."
            )
        if self.present and self.detected and not self.working:
            return (
                "The module answered but its driver did not start. Replug the keyboard; "
                "if it persists, the module may need different firmware."
            )
        return ""


@dataclass(frozen=True)
class PointingReport:
    usb: Half
    other: Half

    def by_side(self) -> list[tuple[str, Half]]:
        """Both halves, left first, each named by its side."""
        halves = [self.usb, self.other]
        halves.sort(key=lambda half: 0 if half.side == "left" else 1)
        return [(half.side.capitalize(), half) for half in halves]

    @property
    def has_touchpad(self) -> bool:
        return self.usb.is_touchpad or self.other.is_touchpad


def decode(reply: bytes) -> PointingReport | None:
    """``DF 2C`` reply, command first; None when the board has nothing to report."""
    if len(reply) < 12 or reply[1] == 0:
        return None
    blocks = reply[2:7], reply[7:12]
    usb, other = (
        Half(block[0], block[1], block[2], block[3], block[4], usb=(n == 0))
        for n, block in enumerate(blocks)
    )
    return PointingReport(usb, other)


# -- the touchpad's settings, as menu entries --------------------------------------

def _mm(hundredths: int) -> str:
    return f"{hundredths / 100:g} mm"


HOLD_MS = (20, 50, 100, 150, 200, 250, 300, 350, 400, 500, 600, 700, 800, 1000, 1200, 1500)
DEAD_ZONE = (20, 30, 40, 50, 60, 70, 80, 90, 100, 120, 140, 160, 200, 250, 300, 400)
TAP_MS = (50, 75, 100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 500, 600, 800, 1000)
SCROLL_START = (30, 50, 75, 100, 125, 150, 175, 200, 250, 300, 400, 500, 600, 800, 1000)


def _choice(label: str, key: str, value_id: int, values, unit, description: str,
            *, own: str = "", show_if: str = "") -> dict:
    options = [[0, own]] if own else []
    options += [[value, unit(value)] for value in values]
    entry = {
        "label": label,
        "type": "choice",
        "options": options,
        "width": 2,
        "description": description,
        "content": [key, 0, value_id],
    }
    if show_if:
        entry["showIf"] = show_if
    return entry


def touchpad_menu(features: tuple[int, int, int, int]) -> dict | None:
    """The touchpad's settings as a menu group, or None on firmware without them.

    Every value applies to both pads at once, and only while a pad is a mouse — on a
    Mac, in a BIOS, or with built-in gestures chosen. In touchpad mode the computer's
    own touchpad settings decide taps and scrolling instead.
    """
    if not features[2] & FEATURE3_PAD_GESTURES:
        return None
    content: list[dict] = []
    if features[3] & FEATURE4_PAD_MODE:
        content.append({
            "label": "Touchpad mode",
            "type": "dropdown",
            "options": ["Automatic", "Built-in gestures"],
            "description": (
                "Automatic: when Windows or Linux asks for a touchpad, the pads become "
                "one, and the computer’s own touchpad settings apply. Built-in "
                "gestures: the pads stay a mouse with the settings below, everywhere."
            ),
            "content": ["id_pad_touchpad_mode", 0, 59],
        })
    content += [
        {
            "label": "Tap to click",
            "type": "toggle",
            "description": "A short tap clicks the left button.",
            "content": ["id_pad_tap", 0, 51],
        },
        {
            "label": "Two-finger tap to right-click",
            "type": "toggle",
            "description": "Tapping with two fingers at once clicks the right button.",
            "content": ["id_pad_two_finger", 0, 52],
        },
        {
            "label": "Press and hold to drag",
            "type": "toggle",
            "description": (
                "A finger held still presses the left button until it lifts, so "
                "moving it then drags."
            ),
            "content": ["id_pad_hold", 0, 53],
        },
        _choice(
            "Hold time", "id_pad_hold_ms", 54, HOLD_MS, lambda v: f"{v} ms",
            "How long a finger must stay still, after the tap time, before press "
            "and hold presses the button.",
            show_if="{id_pad_hold} == 1",
        ),
    ]
    if features[2] & FEATURE3_PAD_TUNING:
        content += [
            _choice(
                "Dead zone", "id_pad_dead_zone", 55, DEAD_ZONE, _mm,
                "A tap or press and hold is cancelled once the finger moves farther "
                "than this from where it touched down.",
            ),
            _choice(
                "Tap time", "id_pad_tap_ms", 56, TAP_MS, lambda v: f"{v} ms",
                "A tap must lift within this time to count as a click.",
            ),
            _choice(
                "Scroll start", "id_pad_scroll_start", 57, SCROLL_START, _mm,
                "How far two fingers must move together before they scroll.",
                own="The firmware’s own",
            ),
        ]
    return {
        "label": "Touchpad",
        "description": (
            "These apply to both pads while they act as a mouse: on a Mac, in a BIOS, "
            "or with built-in gestures. When the computer has the pads as a touchpad, "
            "its own touchpad settings decide taps and scrolling."
        ),
        "content": content,
    }
