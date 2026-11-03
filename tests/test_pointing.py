# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The pointing report and the touchpad's settings."""

from __future__ import annotations

from svalboard.protocol.keyboard import Identity, KeyboardState
from svalboard.protocol.menus import CHOICE, controls
from svalboard.protocol.pointing import decode, touchpad_menu

#: 白い熊's board on 2026-11-02: a PMW3389 trackball on the right (USB) half, and a
#: touchpad on the left half that nothing answered for.
REPLY = bytes.fromhex("2c 01 0d 02 02 47 b8 0b 00 03 00 00 00".replace(" ", ""))
#: GET_INFO's four feature bytes on the same board (v4.3.4).
FEATURES = (0x6B, 0xEF, 0x7D, 0x00)


def test_the_real_reply_reads_as_the_board_is() -> None:
    report = decode(REPLY)
    assert report is not None
    (left_side, left), (right_side, right) = report.by_side()
    assert (left_side, right_side) == ("Left", "Right")

    assert right.usb and right.working
    assert right.module == "PMW3389 trackball"
    assert right.describe() == "PMW3389 trackball, working."
    assert right.advice() == ""

    assert not left.usb and not left.working
    assert left.describe() == "Nothing answered on the pointing connector."
    assert "replug" in left.advice()
    assert not report.has_touchpad


def test_a_board_with_nothing_to_report() -> None:
    assert decode(bytes([0x2C, 0x00] + [0] * 10)) is None
    absent = decode(bytes([0x2C, 0x01, 0x0D, 2, 2, 0x47, 0xB8, 0, 0, 0, 0, 0]))
    assert absent is not None
    assert absent.other.describe().startswith("No report")


def test_a_working_touchpad_says_who_has_it() -> None:
    reply = bytes([0x2C, 0x01, 0x0D, 2, 2, 0x47, 0xB8, 0x1F, 5, 5, 0, 0x50])
    report = decode(reply)
    assert report is not None and report.has_touchpad
    left = report.by_side()[0][1]
    assert left.describe() == (
        "Azoteq touchpad, working. The computer has it as a touchpad."
    )


def test_touchpad_settings_follow_the_feature_bits() -> None:
    assert touchpad_menu((0, 0, 0, 0)) is None
    group = touchpad_menu(FEATURES)
    assert group is not None
    found = {control.key: control for control in controls([group])}
    # v4.3.4 has taps and tuning, not the touchpad-mode switch.
    assert "id_pad_touchpad_mode" not in found
    assert [found[k].value_id for k in ("id_pad_tap", "id_pad_hold_ms", "id_pad_scroll_start")] == [51, 54, 57]
    hold = found["id_pad_hold_ms"]
    assert hold.kind == CHOICE and hold.width == 2
    assert hold.decode(bytes([0x2C, 0x01])) == 300
    assert hold.encode(1500) == bytes([0xDC, 0x05])
    assert (0, "The firmware’s own") in found["id_pad_scroll_start"].choices()
    assert found["id_pad_hold_ms"].conditions[0].key == "id_pad_hold"

    with_mode = touchpad_menu((0, 0, 0x30, 0x02))
    assert "id_pad_touchpad_mode" in {c.key for c in controls([with_mode])}


def test_the_board_menus_gain_the_touchpad_only_once() -> None:
    state = KeyboardState(identity=Identity(features=FEATURES))
    state.definition = {"menus": [{"label": "Pointing", "content": []}]}
    labels = [group["label"] for group in state.menus]
    assert labels == ["Pointing", "Touchpad"]

    state.definition = {"menus": [{"label": "Pad", "content": [
        {"label": "Tap", "type": "toggle", "content": ["id_pad_tap", 0, 51]},
    ]}]}
    assert [group["label"] for group in state.menus] == ["Pad"]
