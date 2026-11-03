# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The board's settings menus, names stored on the board, and their edit buffers."""

from __future__ import annotations

import json
from pathlib import Path

from svalboard.model.entries import SettingsChanges
from svalboard.protocol.keyboard import encode_label, fit_label
from svalboard.protocol.menus import (
    COLOUR,
    DROPDOWN,
    RANGE,
    TOGGLE,
    colour_value,
    controls,
    hue_saturation,
    parse,
    parse_condition,
)

DEFINITION = json.loads((Path(__file__).parent / "fixtures" / "sval.json").read_text())


def by_key() -> dict:
    return {control.key: control for control in controls(DEFINITION["menus"])}


def test_every_menu_control_is_found() -> None:
    found = by_key()
    assert len(found) == 42
    assert found["id_left_dpi"].kind == DROPDOWN
    assert found["id_left_dpi"].value_id == 0
    assert found["id_left_dpi"].options[3] == "800"
    assert found["id_left_scroll"].kind == TOGGLE
    assert found["id_layer15_color"].kind == COLOUR
    assert found["id_layer15_color"].value_id == 47
    assert found["id_left_dpi"].path == ("Pointing Device", "Left Pointer")


def test_widths_follow_the_firmware() -> None:
    found = by_key()
    # Ranges past 255 are two bytes, little-endian; the rest one.
    assert found["id_automouse_threshold"].width == 2
    assert found["id_automouse_timeout_ms"].width == 2
    assert found["id_automouse_decay"].width == 1
    assert found["id_left_dpi"].width == 1
    assert found["id_layer0_color"].width == 2
    threshold = found["id_automouse_threshold"]
    assert threshold.encode(1000) == b"\xe8\x03"
    assert threshold.decode(b"\xe8\x03\x00") == 1000


def test_range_limits_and_step() -> None:
    timeout = by_key()["id_automouse_timeout_ms"]
    assert timeout.kind == RANGE
    assert (timeout.minimum, timeout.maximum, timeout.step) == (100, 2000, 10)


def test_conditions_nest() -> None:
    found = by_key()
    timeout = found["id_automouse_timeout_ms"]
    assert [c.key for c in timeout.conditions] == ["id_automouse_enable", "id_automouse_no_timeout"]
    assert timeout.visible({"id_automouse_enable": 1, "id_automouse_no_timeout": 0})
    assert not timeout.visible({"id_automouse_enable": 1, "id_automouse_no_timeout": 1})
    assert not timeout.visible({"id_automouse_enable": 0, "id_automouse_no_timeout": 0})
    assert found["id_left_dpi"].visible({})


def test_condition_parsing() -> None:
    condition = parse_condition("{id_x} != 3")
    assert condition is not None and condition.holds({"id_x": 2})
    assert parse_condition("nonsense") is None


def test_colour_packing() -> None:
    assert hue_saturation(colour_value(85, 255)) == (85, 255)
    assert colour_value(11, 176) == 11 + 176 * 256


def test_top_groups() -> None:
    groups = parse(DEFINITION["menus"])
    assert [group.label for group in groups] == ["Pointing Device", "Layer Colors"]


def test_names_fit_sixteen_bytes_without_splitting_a_character() -> None:
    assert fit_label("short") == "short"
    fitted = fit_label("Test ěšč “x” and more")
    assert len(fitted.encode("utf-8")) <= 16
    assert fitted == "Test ěšč “x"
    assert fit_label("tab\there\x01") == "tab\there"
    assert encode_label("  ab  ") == b"ab" + b"\x00" * 14


def test_a_names_buffer_ignores_untouched_names() -> None:
    names = SettingsChanges(default="")
    names.load({(0, 1): "Nav"}, set())
    assert names.get_value((0, 5)) == ""
    names.set((0, 5), "")
    assert not names.is_dirty
    names.set((0, 5), "Mouse")
    names.set((0, 1), "")
    assert names.pending() == [((0, 1), ""), ((0, 5), "Mouse")]
    names.mark_written()
    assert not names.is_dirty


def test_a_value_is_keyed_by_channel_and_id() -> None:
    """Left scroll mode is id 1 on channel 0; brightness is id 1 on channel 2."""
    from svalboard.protocol.menus import Control

    scroll = Control("Scroll", TOGGLE, "id_left_scroll", 0, 1)
    brightness = Control("Brightness", RANGE, "id_qmk_rgblight_brightness", 2, 1, (0, 255))
    assert scroll.slot != brightness.slot
    assert brightness.width == 1


def test_the_settings_query_reads_past_a_full_reply() -> None:
    """A full reply is padded with 0xFFFF; that is not the end of the list."""
    import struct

    from svalboard.protocol.qmk_settings import QmkSettings

    every = [q for q in range(1, 30) if q != 8]

    def request(command: int, payload: bytes) -> bytes:
        after = struct.unpack("<H", payload[:2])[0]
        batch = [q for q in every if q > after][:27]
        body = b"".join(struct.pack("<H", q) for q in batch)
        return bytes([command]) + body.ljust(57, b"\xff")

    assert QmkSettings(request).query_supported() == set(every)


def test_the_leader_settings_and_firmware_limits() -> None:
    from svalboard.protocol.qmk_settings import WIDTHS, fields

    by_qsid = {(f.qsid, f.bit): f for f in fields()}
    leader = by_qsid[(28, None)]
    assert (leader.minimum, leader.maximum) == (50, 5000) and WIDTHS[28] == 2
    assert by_qsid[(29, None)].is_boolean
    assert by_qsid[(20, None)].maximum == 15  # QMK counts at most 15 taps
    assert by_qsid[(9, None)].maximum == 2550  # stored in ms, applied in 10 ms units
    assert by_qsid[(7, None)].description
