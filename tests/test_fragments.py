# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Composing the board from the definition's fragments.

``fixtures/sval.json`` is Svalboard QMK's own keyboard definition
(keyboards/svalboard/keymaps/sval/sval.json at github.com/svalboard/qmk 0e24e88,
GPL-2.0-or-later) — the same JSON the board serves over the wire. The expected
positions are where Svalboard's configurator draws each key of 白い熊's board, so the
composition here is checked against the drawing people already know.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from svalboard.protocol.fragments import compose, resolve

DEFINITION = json.loads((Path(__file__).parent / "fixtures" / "sval.json").read_text())

#: (row, col): (x, y, width) as Svalboard's configurator draws them.
EXPECTED = {
    (0, 0): (10.8, 6.5, 1.5), (0, 1): (10.8, 5.5, 1.5), (0, 2): (9.8, 6.5, 1),
    (0, 3): (8.3, 5.5, 1.5), (0, 4): (7.8, 6.5, 2), (0, 5): (9.8, 5.5, 1),
    (1, 0): (9.5, 3.5, 1), (1, 1): (10.5, 2.5, 1), (1, 2): (9.5, 2.5, 1),
    (1, 3): (9.5, 1.5, 1), (1, 4): (8.5, 2.5, 1),
    (2, 0): (7, 2, 1), (2, 1): (8, 1, 1), (2, 2): (7, 1, 1), (2, 3): (7, 0, 1),
    (2, 4): (6, 1, 1),
    (3, 0): (3.5, 2, 1), (3, 1): (4.5, 1, 1), (3, 2): (3.5, 1, 1), (3, 3): (3.5, 0, 1),
    (3, 4): (2.5, 1, 1),
    (4, 0): (1, 3.5, 1), (4, 1): (2, 2.5, 1), (4, 2): (1, 2.5, 1), (4, 3): (1, 1.5, 1),
    (4, 4): (0, 2.5, 1),
    (5, 0): (12.7, 6.5, 1.5), (5, 1): (12.7, 5.5, 1.5), (5, 2): (14.2, 6.5, 1),
    (5, 3): (15.2, 5.5, 1.5), (5, 4): (15.2, 6.5, 2), (5, 5): (14.2, 5.5, 1),
    (6, 0): (14.5, 3.5, 1), (6, 1): (15.5, 2.5, 1), (6, 2): (14.5, 2.5, 1),
    (6, 3): (14.5, 1.5, 1), (6, 4): (13.5, 2.5, 1),
    (7, 0): (17, 2, 1), (7, 1): (18, 1, 1), (7, 2): (17, 1, 1), (7, 3): (17, 0, 1),
    (7, 4): (16, 1, 1),
    (8, 0): (20.5, 2, 1), (8, 1): (21.5, 1, 1), (8, 2): (20.5, 1, 1),
    (8, 3): (20.5, 0, 1), (8, 4): (19.5, 1, 1),
    (9, 0): (23, 3.5, 1), (9, 1): (24, 2.5, 1), (9, 2): (23, 2.5, 1), (9, 3): (23, 1.5, 1),
    (9, 4): (22, 2.5, 1),
}

#: What 白い熊's board reports: every position stored as its first option, and the
#: pointing modules detected (none on the left, a PMW3389 trackball on the right).
SELECTIONS = [0] * 12
DETECTED = [0xFF] * 10 + [4, 6]


def test_the_composed_board_matches_the_configurator() -> None:
    layout = compose(DEFINITION, selections=SELECTIONS, detected=DETECTED)
    assert (layout.rows, layout.cols) == (10, 6)
    placed = {(key.row, key.col): key for key in layout.keys}
    assert set(placed) == set(EXPECTED)
    for position, (x, y, width) in EXPECTED.items():
        key = placed[position]
        assert key.x == pytest.approx(x), position
        assert key.y == pytest.approx(y), position
        assert key.width == pytest.approx(width), position


def test_pointing_modules_add_no_keys() -> None:
    layout = compose(DEFINITION, selections=SELECTIONS, detected=DETECTED)
    assert len(layout.keys) == 52


def test_a_six_key_finger_cluster_adds_its_double_south() -> None:
    """Selecting option 1 on the left index gives it the sixth key at column 5."""
    selections = list(SELECTIONS)
    selections[3] = 1  # left_index → finger_6
    layout = compose(DEFINITION, selections=selections, detected=DETECTED)
    placed = {(key.row, key.col): key for key in layout.keys}
    assert (1, 5) in placed
    assert placed[(1, 5)].y == pytest.approx(placed[(1, 0)].y + 1)


def test_no_stored_choice_falls_back_to_the_default_option() -> None:
    instances = DEFINITION["composition"]["instances"]
    left_pinky = instances[0]
    chosen = resolve(DEFINITION, 0, left_pinky, selections=[0xFF] * 12)
    assert chosen["fragment"] == "finger_5"
    # The thumbs mark no default, so the first option wins.
    chosen = resolve(DEFINITION, 8, instances[8], selections=[0xFF] * 12)
    assert chosen["fragment"] == "thumb_left"


def test_a_stored_choice_beats_detected_hardware_unless_overriding_is_forbidden() -> None:
    definition = json.loads(json.dumps(DEFINITION))
    instance = definition["composition"]["instances"][0]
    # Hardware reports a six-key cluster (fragment id 1); the stored choice says 0.
    assert resolve(definition, 0, instance, selections=[0], detected=[1])["fragment"] == "finger_5"
    instance["allow_override"] = False
    assert resolve(definition, 0, instance, selections=[0], detected=[1])["fragment"] == "finger_6"
    # With no stored choice, detection decides.
    instance.pop("allow_override")
    assert resolve(definition, 0, instance, selections=[0xFF], detected=[1])["fragment"] == "finger_6"
