# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The VIA command identifiers are QMK's (quantum/via.h, GPL-2.0-or-later). The Svalboard
# command identifiers and layouts are Svalboard QMK's (modules/svalboard/core/sval.h and
# keyboards/svalboard/svalboard.c of github.com/svalboard/qmk, GPL-2.0-or-later). They
# are interface facts.
"""Command identifiers and wire layouts for VIA and the Svalboard protocol.

Every request travels inside the client-ID wrapper (:mod:`svalboard.hid.client`), with
``FE`` for VIA and ``DF`` for Svalboard commands. Things that repeatedly catch people
out, stated once here:

* **Endianness is inconsistent.** VIA keycodes and VIA buffer offsets are big-endian;
  every Svalboard field — indices, table entries, the definition size, macro offsets —
  is little-endian.
* **Chunk sizes follow the report, not a constant.** A 64-byte report leaves 58 bytes
  for the inner request; a VIA buffer transfer spends 4 of them on its header, and the
  definition is served 22 bytes at a time whatever the report.
* **Unwrapped Svalboard commands are ignored**, not echoed. A request that gets no
  answer at all was probably sent without the wrapper.
"""

from __future__ import annotations

from enum import IntEnum

#: Bytes the firmware returns per definition chunk, whatever the report size.
DEFINITION_CHUNK = 22

#: Header bytes in a VIA buffer transfer: command, offset (2), length.
VIA_BUFFER_HEADER = 4

#: Header bytes in a Svalboard macro-buffer transfer: command, offset (4), length.
SVAL_MACRO_HEADER = 6


class Via(IntEnum):
    """VIA commands, the first byte of a ``FE`` request."""

    GET_PROTOCOL_VERSION = 0x01
    GET_KEYBOARD_VALUE = 0x02
    SET_KEYBOARD_VALUE = 0x03
    GET_KEYCODE = 0x04
    SET_KEYCODE = 0x05
    CUSTOM_SET_VALUE = 0x07
    CUSTOM_GET_VALUE = 0x08
    CUSTOM_SAVE = 0x09
    MACRO_GET_COUNT = 0x0C
    MACRO_GET_BUFFER_SIZE = 0x0D
    MACRO_GET_BUFFER = 0x0E
    MACRO_SET_BUFFER = 0x0F
    GET_LAYER_COUNT = 0x11
    KEYMAP_GET_BUFFER = 0x12
    KEYMAP_SET_BUFFER = 0x13
    UNHANDLED = 0xFF


class ViaValue(IntEnum):
    """Sub-identifiers of :attr:`Via.GET_KEYBOARD_VALUE` / ``SET_KEYBOARD_VALUE``."""

    LAYOUT_OPTIONS = 0x02
    SWITCH_MATRIX_STATE = 0x03


#: The VIA custom-value channel the Svalboard's own settings live on.
CUSTOM_CHANNEL = 0x00

#: QMK's RGB-light channel and its brightness value: the layer lights' brightness,
#: one byte, shared by every layer.
RGBLIGHT_CHANNEL = 0x02
RGBLIGHT_BRIGHTNESS = 0x01

#: The board-identity channel (keyboards/svalboard/identity.c): the board's name, kept
#: in flash apart from the settings so firmware updates keep it, and a restart.
IDENTITY_CHANNEL = 0x49
IDENTITY_INFO, IDENTITY_NAME, IDENTITY_COMMIT, IDENTITY_REBOOT = 0, 1, 2, 3

#: The in-firmware updater's channel; only its read-only INFO is used here, for the
#: firmware version of the half plugged in.
UPDATE_CHANNEL = 0x55
UPDATE_INFO = 0x00
UPDATE_THIS_HAND = 0xFF

#: GET_INFO feature bit: LAYER_STATE_GET also reports the default-layer mask.
FEATURE_DEFAULT_LAYER_STATE = 0x40
#: GET_INFO second feature byte, bit 0: DEFAULT_LAYER_SET exists.
FEATURE2_DEFAULT_LAYER_SET = 0x01
#: GET_INFO second feature byte, bit 2: LAYER_STATE_GET also reports the modifiers.
FEATURE2_MODIFIER_STATE = 0x04

#: VIA custom value of layer 0's colour; layer ``n`` is this plus ``n``. Two bytes,
#: hue then saturation — the brightness is not stored per layer.
LAYER_COLOUR_VALUE = 32


class Sval(IntEnum):
    """Svalboard commands, the first byte of a ``DF`` request."""

    GET_INFO = 0x00
    TAP_DANCE_GET = 0x01
    TAP_DANCE_SET = 0x02
    COMBO_GET = 0x03
    COMBO_SET = 0x04
    KEY_OVERRIDE_GET = 0x05
    KEY_OVERRIDE_SET = 0x06
    ALT_REPEAT_KEY_GET = 0x07
    ALT_REPEAT_KEY_SET = 0x08
    ONE_SHOT_GET = 0x09
    ONE_SHOT_SET = 0x0A
    SAVE = 0x0B
    RESET = 0x0C
    DEFINITION_SIZE = 0x0D
    DEFINITION_CHUNK = 0x0E
    QMK_SETTINGS_QUERY = 0x10
    QMK_SETTINGS_GET = 0x11
    QMK_SETTINGS_SET = 0x12
    QMK_SETTINGS_RESET = 0x13
    LEADER_GET = 0x14
    LEADER_SET = 0x15
    LAYER_STATE_GET = 0x16
    LAYER_STATE_SET = 0x17
    FRAGMENT_GET_HARDWARE = 0x18
    FRAGMENT_GET_SELECTIONS = 0x19
    FRAGMENT_SET_SELECTIONS = 0x1A
    LABEL_GET = 0x1B
    LABEL_SET = 0x1C
    LABEL_CLEAR = 0x1D
    MACRO_BUFFER_SIZE = 0x1E
    MACRO_BUFFER_GET = 0x1F
    MACRO_BUFFER_SET = 0x20
    TABLE_SCAN = 0x21
    STORAGE_RESET_CLEAR = 0x2A
    DEFAULT_LAYER_SET = 0x2B
    POINTING_HARDWARE = 0x2C
    POINTING_MOTION = 0x2D
    POINTING_CONTACTS = 0x2F
    SIDE = 0x33
    MAIN_BOARD = 0x38
    TYPING_PAUSE = 0x3C
    FLICKER_LATCH = 0x3D
    DEBUG_CONSOLE = 0x3E
    ERROR = 0xFF


class Table(IntEnum):
    """Table numbers for :attr:`Sval.TABLE_SCAN`."""

    TAP_DANCE = 0
    COMBO = 1
    KEY_OVERRIDE = 2
    ALT_REPEAT_KEY = 3
    LEADER = 4


class Label(IntEnum):
    """Label types for the label commands."""

    LAYER = 0
    TAP_DANCE = 1
    MACRO = 2
    COMBO = 3


#: Bytes in one stored label, UTF-8, null-padded.
LABEL_SIZE = 16

#: A fragment selection or detection byte that means "none".
FRAGMENT_NONE = 0xFF

#: The Svalboard protocol version this program was written against.
SUPPORTED_SVAL_PROTOCOL = (3,)
