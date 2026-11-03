# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The query, get, set and reset commands are Svalboard QMK's (sval_qmk_settings.c of
# github.com/svalboard/qmk, GPL-2.0-or-later), which keep Vial's QSID numbering. They
# are interface facts.
"""QMK's own settings — tapping term, auto shift, mouse keys and the rest.

The keyboard is asked which settings it actually supports rather than assumed to
support all of them, because a firmware built without a feature simply does not carry
its QSID. The web configurator performs that query and then ignores the result,
fetching every QSID in its table regardless; here the answer is honoured, which is why
this can say "not built into this firmware" instead of showing a control that does
nothing.

A QSID holds either one integer or a set of booleans packed into its bits, and it is
one, two or four bytes wide depending on which. Writing the wrong width writes the
wrong bytes, so the width always comes from the schema.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from collections.abc import Callable

from .constants import Sval
from .qmk_settings_table import TABS
from .qmk_settings_table import WIDTHS as _TABLE_WIDTHS

# -- What Svalboard QMK adds to and changes in the generated (Vial) schema ----------
#
# From modules/svalboard/core/sval_qmk_settings.c and its README: the two Leader
# settings are new, and each setting is held to what the variable it feeds can take —
# QMK's mouse-key variables are 8-bit (delays are stored in ms and applied in 10 ms
# units, so up to 2550), QMK counts at most 15 taps, and a few settings cannot work at
# 0 and are clamped to a minimum.

#: Bytes each QSID occupies. Absent means one.
WIDTHS = {**_TABLE_WIDTHS, 28: 2, 29: 1}

SVALBOARD_TABS = (
    ('Leader', (
        {"type": 'integer', "title": 'Leader Timeout', "qsid": 28, "width": 2,
         "min": 50, "max": 5000},
        {"type": 'boolean', "title": 'Per-key timing', "qsid": 29},
    )),
)

#: (minimum, maximum) the firmware actually accepts, by QSID.
LIMITS = {
    2: (10, 10000), 4: (50, 1000), 5: (0, 15), 6: (0, 60000), 7: (50, 10000),
    9: (0, 2550), 10: (1, 255), 11: (0, 255), 12: (0, 255), 13: (0, 255),
    14: (0, 2550), 15: (1, 255), 16: (0, 255), 17: (0, 255), 18: (0, 1000),
    19: (0, 1000), 20: (0, 15), 25: (0, 10000), 27: (0, 10000), 28: (50, 5000),
}

#: What each setting does, by (QSID, bit) — bit None for a whole-value setting.
DESCRIPTIONS = {
    (21, 0): "Caps Lock sends Left Control and Left Control sends Caps Lock.",
    (21, 1): "Caps Lock sends Left Control; Left Control is unchanged.",
    (21, 2): "Left Alt and Left GUI (Super) trade places.",
    (21, 3): "Right Alt and Right GUI (Super) trade places.",
    (21, 4): "The GUI (Super) keys send nothing.",
    (21, 5): "` sends Escape and Escape sends `.",
    (21, 6): "\\ sends Backspace and Backspace sends \\.",
    (21, 7): "Report every held key to the computer, not just six at a time.",
    (21, 8): "Left Control and Left GUI (Super) trade places.",
    (21, 9): "Right Control and Right GUI (Super) trade places.",
    (1, 0): "Grave Escape (QK_GESC) sends Escape, not `, while Alt is held.",
    (1, 1): "Grave Escape sends Escape, not `, while Control is held.",
    (1, 2): "Grave Escape sends Escape, not `, while GUI is held.",
    (1, 3): "Grave Escape sends Escape, not ~, while Shift is held.",
    (7, None): "How long a tap-hold key may be held and still count as a tap (ms).",
    (8, 0): "Legacy Vial flag; Svalboard QMK uses the separate setting below.",
    (8, 1): "Legacy Vial flag, gone from current QMK.",
    (8, 2): "Legacy Vial flag, replaced by Quick Tap Term.",
    (8, 3): "Legacy Vial flag; Svalboard QMK uses the separate setting below.",
    (22, None): "A tap-hold key counts as held when another key is pressed and released "
                "inside it, even within the tapping term.",
    (23, None): "A tap-hold key counts as held as soon as another key is pressed.",
    (24, None): "A tap-hold key held past the tapping term with no other key still "
                "sends its tap when released.",
    (25, None): "Tapping a tap-hold key again within this time repeats the tap instead "
                "of holding (ms; 0 turns it off).",
    (18, None): "Pause between the press and release of a tapped keycode (ms).",
    (19, None): "Extra delay before releasing Caps Lock when tapped from a tap-hold key (ms).",
    (20, None): "Taps that make a tap-toggle (TT) key toggle its layer.",
    (26, None): "A tap-hold key pressed with another key on the same hand counts as a "
                "tap, so same-hand rolls do not trigger modifiers.",
    (27, None): "A tap-hold key pressed this soon after typing counts as a tap (ms; "
                "0 turns Flow Tap off).",
    (3, 0): "Holding a key past the timeout sends its shifted form.",
    (3, 1): "Auto Shift also applies to modifier keys.",
    (3, 2): "Leave special characters (-, =, [ and the like) unshifted.",
    (3, 3): "Leave the number keys unshifted.",
    (3, 4): "Leave the letters unshifted.",
    (3, 5): "Holding a key keeps repeating it, as without Auto Shift.",
    (3, 6): "Stop repeating once the Auto Shift timeout has passed.",
    (4, None): "How long a key must be held to send its shifted form (ms).",
    (2, None): "How close together the keys of a combo must be pressed (ms).",
    (5, None): "Tapping a one-shot key this many times locks it on until tapped again "
               "(0 turns locking off).",
    (6, None): "A one-shot modifier or layer is released after this long with no key "
               "pressed (ms; 0 means never).",
    (9, None): "Delay before a held mouse-movement key starts moving the cursor (ms).",
    (10, None): "Time between cursor movements while a movement key is held (ms).",
    (11, None): "Pixels per movement step. Fixed when the firmware is built; a change "
                "is accepted but has no effect.",
    (12, None): "Speed at which the cursor stops accelerating.",
    (13, None): "Steps until the cursor reaches its maximum speed.",
    (14, None): "Delay before a held wheel key starts scrolling (ms).",
    (15, None): "Time between scroll steps while a wheel key is held (ms).",
    (16, None): "Most scroll steps sent per scroll action.",
    (17, None): "Steps until scrolling reaches its maximum speed.",
    (28, None): "How long after the Leader key a sequence may take before it is given up "
                "(ms).",
    (29, None): "Restart the Leader timeout after every key of the sequence, rather than "
                "timing the whole sequence from the Leader key.",
}

#: The query returns QSIDs until this appears.
END_OF_LIST = 0xFFFF

#: Sends one Svalboard command — its id and the bytes after it — and returns the inner
#: reply, the echoed command id first.
Request = Callable[[int, bytes], bytes]


class SettingsError(Exception):
    """The keyboard refused a settings operation."""


@dataclass(frozen=True)
class Field:
    """One control on the settings page."""

    tab: str
    title: str
    qsid: int
    kind: str
    bit: int | None = None
    minimum: int = 0
    maximum: int = 0
    description: str = ""

    @property
    def is_boolean(self) -> bool:
        return self.kind == "boolean"

    @property
    def width(self) -> int:
        return WIDTHS.get(self.qsid, 1)


def fields() -> list[Field]:
    """Every field in the schema, in the order the tabs declare them."""
    out: list[Field] = []
    for tab, entries in (*TABS, *SVALBOARD_TABS):
        for entry in entries:
            low, high = LIMITS.get(
                entry["qsid"], (entry.get("min", 0), entry.get("max", 0))
            )
            out.append(
                Field(
                    tab=tab,
                    title=entry["title"],
                    qsid=entry["qsid"],
                    kind=entry["type"],
                    bit=entry.get("bit"),
                    minimum=low,
                    maximum=high,
                    description=DESCRIPTIONS.get((entry["qsid"], entry.get("bit")), ""),
                )
            )
    return out


def tabs() -> list[str]:
    return [tab for tab, _entries in (*TABS, *SVALBOARD_TABS)]


def pack(qsid: int, value: int) -> bytes:
    """The value, in the width this QSID actually occupies."""
    width = WIDTHS.get(qsid, 1)
    return int(value).to_bytes(width, "little", signed=False)


def unpack(qsid: int, data: bytes) -> int:
    width = WIDTHS.get(qsid, 1)
    return int.from_bytes(data[:width], "little", signed=False)


def read_bit(raw: int, bit: int) -> bool:
    return bool(raw & (1 << bit))


def write_bit(raw: int, bit: int, value: bool) -> int:
    return raw | (1 << bit) if value else raw & ~(1 << bit)


class QmkSettings:
    """Reads and writes QMK settings for one keyboard.

    Values are held per QSID rather than per field, because several booleans share
    one QSID and writing a field means rewriting the whole thing.
    """

    def __init__(self, request: Request) -> None:
        self._request = request
        self.supported: set[int] = set()
        self.values: dict[int, int] = {}

    # -- reading -----------------------------------------------------------------

    def query_supported(self) -> set[int]:
        """Ask the keyboard which QSIDs it carries."""
        found: set[int] = set()
        greater_than = 0
        # The keyboard answers with as many QSIDs above ``greater_than`` as fit in one
        # report and pads the rest with 0xFFFF — padding, not an end marker, when the
        # report was full. So ask again from the highest one seen until a reply brings
        # nothing new. Bounded, so a misbehaving firmware cannot spin this forever.
        for _round in range(64):
            body = self._request(
                Sval.QMK_SETTINGS_QUERY, struct.pack("<H", greater_than)
            )[1:]
            batch = struct.unpack_from(f"<{len(body) // 2}H", body, 0)
            fresh = [qsid for qsid in batch if qsid != END_OF_LIST and qsid > greater_than]
            if not fresh:
                break
            found.update(fresh)
            greater_than = max(fresh)
        self.supported = found
        return found

    def read_all(self) -> dict[int, int]:
        """Fetch every supported QSID. Unsupported ones are not asked for."""
        values: dict[int, int] = {}
        for qsid in sorted(self.supported):
            reply = self._request(Sval.QMK_SETTINGS_GET, struct.pack("<H", qsid))[1:]
            if reply[0] != 0:
                # The keyboard listed it but will not produce it; skip rather than
                # abort, so one odd setting does not cost the whole page.
                continue
            values[qsid] = unpack(qsid, reply[1:])
        self.values = values
        return values

    # -- writing -----------------------------------------------------------------

    def write(self, qsid: int, value: int) -> None:
        reply = self._request(
            Sval.QMK_SETTINGS_SET, struct.pack("<H", qsid) + pack(qsid, value)
        )[1:]
        if reply[0] != 0:
            raise SettingsError(f"The keyboard refused QMK setting {qsid}.")
        self.values[qsid] = value

    def reset(self) -> None:
        """Return every QMK setting to the firmware's defaults.

        Defined by the protocol but never wired up by the web configurator, which is
        why a board can end up with settings no interface offers to undo.
        """
        self._request(Sval.QMK_SETTINGS_RESET, b"")

    # -- field access ------------------------------------------------------------

    def available(self, field: Field) -> bool:
        return field.qsid in self.supported

    def get(self, field: Field) -> int | bool:
        raw = self.values.get(field.qsid, 0)
        if field.is_boolean and field.bit is not None:
            return read_bit(raw, field.bit)
        return raw

    def set(self, field: Field, value: int | bool) -> None:
        if field.is_boolean and field.bit is not None:
            raw = write_bit(self.values.get(field.qsid, 0), field.bit, bool(value))
        else:
            raw = int(value)
        self.write(field.qsid, raw)
