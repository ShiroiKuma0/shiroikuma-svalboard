# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The entry layouts here are Svalboard QMK's (modules/svalboard/core/sval.h of
# github.com/svalboard/qmk, GPL-2.0-or-later). They are interface facts.
"""Tap dances, combos, key overrides, alternate-repeat keys and leader sequences.

Each is a fixed-size table on the keyboard — 256 entries apiece on the Svalboard — read
and written one entry at a time, little-endian throughout. Each entry carries its own
"enabled" bit, and where that bit lives differs per table:

* tap dance: bit 15 of the tapping term;
* combo: bit 15 of the combo term;
* key override: bit 7 of the options byte;
* alternate-repeat key: bit 3 of the options byte;
* leader: bit 15 of the options word.

Tap dances, combos, alternate-repeat keys and leaders have no switch of their own in
this program: an entry that does something is written enabled and an emptied one
disabled. Key overrides keep their explicit switch, because "defined but off" is a
state people use there.

Everything on this side of the boundary is a keycode *number*. Naming is the keycode
module's job.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, replace

TAP_DANCE_FORMAT = "<HHHHH"
COMBO_FORMAT = "<HHHHHH"
KEY_OVERRIDE_FORMAT = "<HHIBBBB"
ALT_REPEAT_KEY_FORMAT = "<HHBB"
LEADER_FORMAT = "<HHHHHHH"

#: Bit 15 of a 16-bit term or option word: the entry is enabled.
WORD_ENABLED = 0x8000
TERM_MASK = 0x7FFF


class DynamicEntryError(Exception):
    """The keyboard refused to take or hand over an entry."""


@dataclass(frozen=True)
class TapDance:
    """What one key does when tapped, held, double-tapped, or tapped then held."""

    on_tap: int = 0
    on_hold: int = 0
    on_double_tap: int = 0
    on_tap_hold: int = 0
    tapping_term: int = 0
    #: As read from the keyboard. Writing derives it from whether the entry is empty.
    enabled: bool = False

    SIZE = 10

    @property
    def is_empty(self) -> bool:
        return not any(
            (self.on_tap, self.on_hold, self.on_double_tap, self.on_tap_hold)
        )

    def pack(self) -> bytes:
        term = (self.tapping_term & TERM_MASK) | (0 if self.is_empty else WORD_ENABLED)
        return struct.pack(
            TAP_DANCE_FORMAT,
            self.on_tap,
            self.on_hold,
            self.on_double_tap,
            self.on_tap_hold,
            term,
        )

    @classmethod
    def unpack(cls, data: bytes) -> TapDance:
        tap, hold, double, tap_hold, term = struct.unpack_from(TAP_DANCE_FORMAT, data)
        return cls(
            tap, hold, double, tap_hold, term & TERM_MASK, bool(term & WORD_ENABLED)
        )


@dataclass(frozen=True)
class Combo:
    """Up to four keys pressed together, producing one."""

    keys: tuple[int, int, int, int] = (0, 0, 0, 0)
    output: int = 0
    #: Milliseconds; 0 means the keyboard's own combo term.
    term: int = 0
    enabled: bool = False

    SIZE = 12

    @property
    def is_empty(self) -> bool:
        return not any(self.keys) and not self.output

    @property
    def trigger_count(self) -> int:
        return sum(1 for key in self.keys if key)

    def pack(self) -> bytes:
        term = (self.term & TERM_MASK) | (0 if self.is_empty else WORD_ENABLED)
        return struct.pack(COMBO_FORMAT, *self.keys, self.output, term)

    @classmethod
    def unpack(cls, data: bytes) -> Combo:
        values = struct.unpack_from(COMBO_FORMAT, data)
        return cls(
            keys=tuple(values[0:4]),
            output=values[4],
            term=values[5] & TERM_MASK,
            enabled=bool(values[5] & WORD_ENABLED),
        )


#: Bit positions in a key override's option byte.
OPTION_TRIGGER_DOWN = 1 << 0
OPTION_REQUIRED_MOD_DOWN = 1 << 1
OPTION_NEGATIVE_MOD_UP = 1 << 2
OPTION_ONE_MOD = 1 << 3
OPTION_NO_REREGISTER_TRIGGER = 1 << 4
OPTION_NO_UNREGISTER_ON_OTHER_KEY_DOWN = 1 << 5
#: Bit 6 is unused; enabled deliberately lives in the top bit.
OPTION_ENABLED = 1 << 7

OPTION_LABELS = (
    (OPTION_TRIGGER_DOWN, "Activate on trigger press"),
    (OPTION_REQUIRED_MOD_DOWN, "Activate on modifier press"),
    (OPTION_NEGATIVE_MOD_UP, "Activate on negative modifier release"),
    (OPTION_ONE_MOD, "Any one trigger modifier activates"),
    (OPTION_NO_REREGISTER_TRIGGER, "Do not re-register the trigger on release"),
    (OPTION_NO_UNREGISTER_ON_OTHER_KEY_DOWN, "Do not cancel when another key is pressed"),
)

#: Modifier bits, as used by trigger_mods, negative_mod_mask, suppressed_mods and an
#: alternate-repeat key's allowed_mods.
MOD_LABELS = (
    (0x01, "LCtrl"),
    (0x02, "LShift"),
    (0x04, "LAlt"),
    (0x08, "LGui"),
    (0x10, "RCtrl"),
    (0x20, "RShift"),
    (0x40, "RAlt"),
    (0x80, "RGui"),
)


@dataclass(frozen=True)
class KeyOverride:
    """One key, replaced by another while given modifiers and layers apply."""

    trigger: int = 0
    replacement: int = 0
    #: One bit per layer, 32 layers.
    layers: int = 0
    trigger_mods: int = 0
    negative_mod_mask: int = 0
    suppressed_mods: int = 0
    options: int = 0

    SIZE = 12

    @property
    def is_empty(self) -> bool:
        return not self.trigger and not self.replacement

    @property
    def enabled(self) -> bool:
        return bool(self.options & OPTION_ENABLED)

    def with_enabled(self, enabled: bool) -> KeyOverride:
        options = self.options | OPTION_ENABLED if enabled else self.options & ~OPTION_ENABLED
        return replace(self, options=options & 0xFF)

    def applies_to_layer(self, layer: int) -> bool:
        return bool(self.layers & (1 << layer))

    def pack(self) -> bytes:
        return struct.pack(
            KEY_OVERRIDE_FORMAT,
            self.trigger,
            self.replacement,
            self.layers & 0xFFFFFFFF,
            self.trigger_mods,
            self.negative_mod_mask,
            self.suppressed_mods,
            self.options,
        )

    @classmethod
    def unpack(cls, data: bytes) -> KeyOverride:
        return cls(*struct.unpack_from(KEY_OVERRIDE_FORMAT, data))


#: Bit positions in an alternate-repeat key's option byte.
ALT_REPEAT_DEFAULT_TO_ALT = 1 << 0
ALT_REPEAT_BIDIRECTIONAL = 1 << 1
ALT_REPEAT_IGNORE_MOD_HANDEDNESS = 1 << 2
ALT_REPEAT_ENABLED = 1 << 3

ALT_REPEAT_OPTION_LABELS = (
    (ALT_REPEAT_DEFAULT_TO_ALT, "Alternate repeat by default"),
    (ALT_REPEAT_BIDIRECTIONAL, "Both directions"),
    (ALT_REPEAT_IGNORE_MOD_HANDEDNESS, "Ignore which hand's modifier"),
)


@dataclass(frozen=True)
class AltRepeatKey:
    """What the Alternate Repeat key sends after a given key."""

    keycode: int = 0
    alt_keycode: int = 0
    allowed_mods: int = 0
    #: Option bits other than "enabled", which writing derives from emptiness.
    options: int = 0
    enabled: bool = False

    SIZE = 6

    @property
    def is_empty(self) -> bool:
        return not self.keycode and not self.alt_keycode

    def pack(self) -> bytes:
        options = (self.options & ~ALT_REPEAT_ENABLED) | (
            0 if self.is_empty else ALT_REPEAT_ENABLED
        )
        return struct.pack(
            ALT_REPEAT_KEY_FORMAT,
            self.keycode,
            self.alt_keycode,
            self.allowed_mods,
            options & 0xFF,
        )

    @classmethod
    def unpack(cls, data: bytes) -> AltRepeatKey:
        keycode, alt, mods, options = struct.unpack_from(ALT_REPEAT_KEY_FORMAT, data)
        return cls(
            keycode,
            alt,
            mods,
            options & ~ALT_REPEAT_ENABLED,
            bool(options & ALT_REPEAT_ENABLED),
        )


#: Keys in a leader sequence.
LEADER_LENGTH = 5


@dataclass(frozen=True)
class Leader:
    """A sequence typed after the Leader key, producing one keycode."""

    sequence: tuple[int, int, int, int, int] = (0, 0, 0, 0, 0)
    output: int = 0
    enabled: bool = False

    SIZE = 14

    @property
    def is_empty(self) -> bool:
        return not any(self.sequence) and not self.output

    @property
    def keys(self) -> tuple[int, ...]:
        """The sequence up to its first empty slot."""
        out: list[int] = []
        for key in self.sequence:
            if not key:
                break
            out.append(key)
        return tuple(out)

    def pack(self) -> bytes:
        options = 0 if self.is_empty else WORD_ENABLED
        return struct.pack(LEADER_FORMAT, *self.sequence, self.output, options)

    @classmethod
    def unpack(cls, data: bytes) -> Leader:
        values = struct.unpack_from(LEADER_FORMAT, data)
        return cls(
            sequence=tuple(values[0:5]),
            output=values[5],
            enabled=bool(values[6] & WORD_ENABLED),
        )


def describe_mods(mask: int) -> str:
    """``0x05`` becomes ``LCtrl+LAlt``; an empty mask becomes ``none``."""
    names = [label for bit, label in MOD_LABELS if mask & bit]
    return "+".join(names) if names else "none"
