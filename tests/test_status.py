# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The terminal status report: naming, layer resolution and the printed lines."""

from svalboard import cli
from svalboard.protocol.keyboard import Identity, LayerState
from svalboard.protocol.keycodes import KeycodeSet
from svalboard.status import (
    FINGER_KEYS,
    THUMB_KEYS,
    TRANSPARENT,
    Board,
    describe,
    legend,
    position_name,
    resolve,
)

ROWS, COLS, LAYERS = 10, 6, 4


def _board(keymap: list[int]) -> Board:
    return Board(
        identity=Identity(),
        rows=ROWS,
        cols=COLS,
        layers=LAYERS,
        keymap=keymap,
        keycodes=KeycodeSet(layers=LAYERS, macros=0, tap_dances=0, custom_keycodes=[]),
        layer_names={1: "Arrows"},
    )


def _keymap(**keys: int) -> list[int]:
    """A keymap of transparent keys with ``l<layer>_r<row>_c<col>=code`` set."""
    keymap = [TRANSPARENT] * (LAYERS * ROWS * COLS)
    for place, code in keys.items():
        layer, row, col = (int(part[1:]) for part in place.split("_"))
        keymap[(layer * ROWS + row) * COLS + col] = code
    return keymap


def test_positions_are_named_by_hand_cluster_and_movement():
    assert position_name(0, 0, ROWS) == (
        "Left thumb — Knuckle (pushed outwards with the knuckle, the lower outer key)"
    )
    assert position_name(5, 3, ROWS) == (
        "Right thumb — Pad (pushed inwards with the pad of the thumb)"
    )
    assert position_name(1, 2, ROWS) == "Left index finger — Centre (pressed straight down)"
    assert position_name(6, 3, ROWS) == "Right index finger — North (pushed away from you)"
    assert position_name(9, 5, ROWS).startswith("Right pinky finger — Double south")


def test_the_legend_explains_every_key_name():
    text = "\n".join(legend())
    for name, _movement in FINGER_KEYS + THUMB_KEYS:
        assert name in text


def test_layers_are_listed_highest_first_and_fall_back_to_layer_zero():
    assert LayerState(active=0b0110, default=0b0001).layers == [2, 1, 0]
    assert LayerState(active=0, default=None).layers == [0]
    assert LayerState(active=1 << 31).layers == [31]


def test_a_transparent_key_is_read_from_the_layer_below():
    keymap = _keymap(l0_r6_c3=0x0009, l2_r6_c3=0x0052)
    assert resolve(keymap, ROWS, COLS, [2, 1, 0], 6, 3) == (2, 0x0052)
    assert resolve(keymap, ROWS, COLS, [1, 0], 6, 3) == (0, 0x0009)
    assert resolve(keymap, ROWS, COLS, [1, 0], 7, 0) == (0, TRANSPARENT)


def test_the_report_names_the_held_key_in_words():
    board = _board(_keymap(l0_r6_c3=0x0009, l1_r6_c3=0x0052))
    state = LayerState(active=0b10, default=0b01, modifiers=0b0010_0001, caps_word=True)
    lines = describe(board, (((6, 3),), state))
    assert lines == [
        "Layer in use   : 1 “Arrows”   (the base layer is 0)",
        "Modifiers held : left Ctrl, right Shift",
        "Locks          : Caps Word",
        "Keys held down :",
        "  Right index finger — North (pushed away from you)",
        "      Arrow up (KC_UP), read from layer 1 “Arrows”",
    ]
    assert describe(board, (((6, 3),), state), matrix=True)[-1] == (
        "      firmware address: matrix row 6, column 3"
    )


def test_a_transparent_key_names_the_layer_it_is_read_from():
    board = _board(_keymap(l0_r5_c3=0x002C))
    lines = describe(board, (((5, 3),), LayerState(active=0b1010, default=0b01)))
    assert lines[0] == "Layer in use   : 3   (the base layer is 0)"
    assert lines[1] == "Also on        : 1 “Arrows”"
    assert lines[-1] == "      Space bar (KC_SPACE), read from layer 0"


def test_the_base_layer_alone_is_said_so():
    lines = describe(_board(_keymap()), ((), LayerState(active=0, default=0b01)))
    assert lines == ["Layer in use   : 0   (the base layer)", "Keys held down : none"]


def test_old_firmware_reports_only_what_it_knows():
    lines = describe(_board(_keymap()), ((), LayerState(active=0)))
    assert lines == ["Layer in use   : 0", "Keys held down : none"]


def test_a_terminal_command_never_opens_the_window(monkeypatch):
    seen = []
    monkeypatch.setattr("svalboard.status.main", lambda argv: seen.append(argv) or 0)
    assert cli.main(["shiroikuma-svalboard", "status", "--watch"]) == 0
    assert seen == [["status", "--watch"]]
