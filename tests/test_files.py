# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Keyboard backups: writing, reading, and refusing what cannot be read."""

from __future__ import annotations

import json

import pytest

from svalboard.model.files import (
    Backup,
    FileFormatError,
    build_backup,
    check_fits,
    load,
    save_kbi,
    to_kbi,
)
from svalboard.protocol.keycodes import KeycodeSet

ROWS, COLS, LAYERS = 10, 6, 4
PER_LAYER = ROWS * COLS


@pytest.fixture
def keycodes() -> KeycodeSet:
    return KeycodeSet(layers=16, macros=50, tap_dances=50)


@pytest.fixture
def backup(keycodes: KeycodeSet) -> Backup:
    codes = [0x0000] * (PER_LAYER * LAYERS)
    codes[0] = keycodes.parse("KC_A")
    codes[1] = keycodes.parse("LCTL_T(KC_ENTER)")
    codes[PER_LAYER] = keycodes.parse("TO(3)")
    return build_backup(
        keyboard_id=0x4829F621F27D181B,
        layers=LAYERS,
        rows=ROWS,
        cols=COLS,
        codes=codes,
        keycodes=keycodes,
        layer_names={0: "base", 3: "settings"},
    )


def test_keymap_is_stored_as_names(backup: Backup) -> None:
    """Names rather than numbers, so a backup survives renumbered firmware."""
    assert backup.keymap[0][0] == "KC_A"
    assert backup.keymap[0][1] == "LCTL_T(KC_ENTER)"
    assert backup.keymap[1][0] == "TO(3)"


def test_keyboard_id_is_written_as_a_string(backup: Backup) -> None:
    """A 64-bit identifier loses digits as a JSON number."""
    payload = to_kbi(backup)
    assert payload["kbid"] == str(0x4829F621F27D181B)
    assert isinstance(payload["kbid"], str)


def test_layer_names_land_in_cosmetic(backup: Backup) -> None:
    payload = to_kbi(backup)
    assert payload["cosmetic"]["layer"] == {"0": "base", "3": "settings"}


def test_round_trip_through_a_file(tmp_path, backup: Backup, keycodes: KeycodeSet) -> None:
    path = tmp_path / "board.kbi"
    save_kbi(path, backup)
    loaded = load(path)

    assert loaded.keyboard_id == backup.keyboard_id
    assert loaded.keymap == backup.keymap
    assert loaded.layer_names == backup.layer_names
    assert loaded.codes(keycodes)[:2] == [
        keycodes.parse("KC_A"),
        keycodes.parse("LCTL_T(KC_ENTER)"),
    ]


def test_unmodelled_sections_survive_a_round_trip(tmp_path, keycodes: KeycodeSet) -> None:
    """Re-saving a web-configurator file keeps every section it had."""
    original = {
        "kbid": "12345",
        "layers": 1,
        "rows": 1,
        "cols": 2,
        "keymap": [["KC_A", "KC_B"]],
        "macros": [{"mid": 0, "actions": [["text", "hello"]]}],
        "combos": [["KC_A", "KC_B", "KC_NO", "KC_NO", "KC_C"]],
        "settings": {"7": 200},
    }
    path = tmp_path / "full.kbi"
    path.write_text(json.dumps(original), encoding="utf-8")

    loaded = load(path)
    again = tmp_path / "again.kbi"
    save_kbi(again, loaded)
    rewritten = json.loads(again.read_text(encoding="utf-8"))

    # The web configurator's macro objects are understood now, not just carried:
    # they load as macros and are written back in the same shape.
    assert loaded.macros == [[["text", "hello"]]]
    assert rewritten["macros"] == original["macros"]
    assert rewritten["combos"] == original["combos"]
    assert rewritten["settings"] == original["settings"]


def test_format_is_chosen_by_content_not_extension(tmp_path) -> None:
    path = tmp_path / "misnamed.json"
    path.write_text(
        json.dumps({"kbid": "1", "layers": 1, "rows": 1, "cols": 1, "keymap": [["KC_A"]]}),
        encoding="utf-8",
    )
    assert load(path).keyboard_id == 1


def test_a_vil_file_asks_for_the_keyboard_shape(tmp_path) -> None:
    """A .vil describes no keyboard, so it cannot be read without one attached."""
    from svalboard.model.files import VilNeedsShape

    path = tmp_path / "layout.vil"
    path.write_text(json.dumps({"uid": 1, "layout": []}), encoding="utf-8")
    with pytest.raises(VilNeedsShape) as raised:
        load(path)
    assert raised.value.document["uid"] == 1
    assert "does not describe the keyboard" in str(raised.value)


def test_something_else_entirely_is_refused(tmp_path) -> None:
    path = tmp_path / "notes.json"
    path.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
    with pytest.raises(FileFormatError, match="neither kbid nor uid"):
        load(path)


def test_a_broken_keymap_shape_is_refused(tmp_path) -> None:
    path = tmp_path / "wrong.kbi"
    path.write_text(
        json.dumps({"kbid": "1", "rows": 10, "cols": 6, "keymap": [["KC_A"]]}),
        encoding="utf-8",
    )
    with pytest.raises(FileFormatError, match="stores 1 positions"):
        load(path)


def test_unknown_keycode_names_do_not_abort_a_restore(keycodes: KeycodeSet) -> None:
    backup = Backup(layers=1, rows=1, cols=2, keymap=[["KC_A", "KC_NONSENSE"]])
    assert backup.codes(keycodes) == [keycodes.parse("KC_A"), 0x0000]


def test_fit_warnings_are_advice_not_refusal() -> None:
    backup = Backup(layers=8, rows=5, cols=4)
    warnings = check_fits(backup, layers=16, rows=10, cols=6)
    assert any("5×4" in warning for warning in warnings)
    assert any("only 8" in warning for warning in warnings)
    assert check_fits(Backup(layers=16, rows=10, cols=6), layers=16, rows=10, cols=6) == []


# -- macros, tap dances, combos and key overrides ---------------------------------


def test_all_four_features_round_trip(tmp_path, keycodes: KeycodeSet) -> None:
    """Everything M2 added must survive a save and a load."""
    from svalboard.protocol.dynamic import Combo, KeyOverride, TapDance
    from svalboard.protocol.macros import Action, Macro

    macros = [
        Macro([Action("down", keycode=keycodes.parse("KC_LCTRL")),
               Action("text", text="201c"),
               Action("delay", delay=120),
               Action("up", keycode=keycodes.parse("KC_LCTRL"))]),
        Macro([]),
    ]
    tap_dances = [TapDance(on_tap=keycodes.parse("KC_A"), on_hold=keycodes.parse("KC_LCTRL"),
                           tapping_term=180)]
    combos = [Combo(keys=(keycodes.parse("KC_A"), keycodes.parse("KC_S"), 0, 0),
                    output=keycodes.parse("KC_ESCAPE"))]
    overrides = [KeyOverride(trigger=keycodes.parse("KC_A"),
                             replacement=keycodes.parse("KC_B"),
                             layers=0xFFFF, trigger_mods=0x22, suppressed_mods=0x22,
                             options=0x87)]

    backup = build_backup(
        keyboard_id=1, layers=1, rows=1, cols=2,
        codes=[keycodes.parse("KC_A"), 0], keycodes=keycodes,
        macros=macros, tap_dances=tap_dances, combos=combos, key_overrides=overrides,
    )
    path = tmp_path / "full.kbi"
    save_kbi(path, backup)
    loaded = load(path)

    assert loaded.macro_objects(keycodes) == macros
    assert loaded.tap_dance_objects(keycodes) == tap_dances
    assert loaded.combo_objects(keycodes) == combos
    assert loaded.key_override_objects(keycodes) == overrides


def test_keycodes_in_the_four_are_stored_as_names(tmp_path, keycodes: KeycodeSet) -> None:
    from svalboard.protocol.dynamic import TapDance

    backup = build_backup(
        keyboard_id=1, layers=1, rows=1, cols=1, codes=[0], keycodes=keycodes,
        tap_dances=[TapDance(on_tap=keycodes.parse("LCTL_T(KC_ENTER)"))],
    )
    assert to_kbi(backup)["tapdances"][0]["tap"] == "LCTL_T(KC_ENTER)"


def test_a_keymap_only_backup_gains_no_empty_sections(keycodes: KeycodeSet) -> None:
    """Absent features must not appear as empty lists in the file."""
    backup = build_backup(
        keyboard_id=1, layers=1, rows=1, cols=1, codes=[0], keycodes=keycodes
    )
    payload = to_kbi(backup)
    for section in ("macros", "tapdances", "combos", "key_overrides"):
        assert section not in payload


def test_an_unreadable_keycode_name_does_not_abort_a_feature(keycodes: KeycodeSet) -> None:
    backup = Backup(tap_dances=[{"tap": "KC_NONSENSE", "hold": "KC_A", "tapms": 0}])
    entry = backup.tap_dance_objects(keycodes)[0]
    assert entry.on_tap == 0
    assert entry.on_hold == keycodes.parse("KC_A")


def test_macro_notes_round_trip(keycodes: KeycodeSet) -> None:
    """Notes ride in the cosmetic section, beside the layer names."""
    original = build_backup(
        keyboard_id=1, layers=1, rows=ROWS, cols=COLS,
        codes=[0x0000] * PER_LAYER, keycodes=keycodes,
        macro_notes={0: "“", 1: "”\nright double quote"},
    )
    payload = to_kbi(original)
    assert payload["cosmetic"]["macro"] == {"0": "“", "1": "”\nright double quote"}
    from svalboard.model.files import from_kbi

    assert from_kbi(json.loads(json.dumps(payload))).macro_notes == original.macro_notes


def test_every_new_section_round_trips(tmp_path, keycodes: KeycodeSet) -> None:
    from svalboard.protocol.dynamic import AltRepeatKey, Leader
    from svalboard.protocol.macros import Action, Macro

    original = build_backup(
        keyboard_id=7,
        layers=1,
        rows=1,
        cols=2,
        codes=[4, 5],
        keycodes=keycodes,
        macros=[Macro([Action("text", text="hi")]), Macro([])],
        alt_repeat_keys=[AltRepeatKey(keycode=4, alt_keycode=5, allowed_mods=2, options=1),
                         AltRepeatKey()],
        leaders=[Leader(sequence=(4, 5, 0, 0, 0), output=6)],
        qmk_settings={7: 180, 2: 50},
        board_settings={"id_left_dpi": 3, "id_layer0_color": [85, 255]},
        macro_names={0: "greeting"},
        layer_names={0: "base"},
    )
    path = tmp_path / "all.kbi"
    save_kbi(path, original)
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["macros"] == [{"mid": 0, "actions": [["text", "hi"]]},
                                 {"mid": 1, "actions": []}]
    assert written["settings"] == {"2": 50, "7": 180}
    assert written["cosmetic"]["macros"] == {"0": "greeting"}

    again = load(path)
    assert again.macros == original.macros
    assert again.qmk_settings == {7: 180, 2: 50}
    assert again.board_settings == {"id_left_dpi": 3, "id_layer0_color": [85, 255]}
    assert again.macro_names == {0: "greeting"}
    assert again.alt_repeat_objects(keycodes)[0] == AltRepeatKey(
        keycode=4, alt_keycode=5, allowed_mods=2, options=1
    )
    assert again.leader_objects(keycodes)[0].keys == (4, 5)
    assert again.leader_objects(keycodes)[0].output == 6
    summary = again.describe()
    assert "1 macros" in summary
    assert "1 alternate-repeat keys" in summary
    assert "1 leader sequences" in summary
    assert "1 macro names" in summary


def test_web_configurator_files_count_only_used_slots(tmp_path) -> None:
    """Every tap dance carries an index and a term; neither makes it used."""
    original = {
        "kbid": "1",
        "layers": 1, "rows": 1, "cols": 1, "keymap": [["KC_A"]],
        "tapdances": [{"tdid": i, "tap": "KC_NO", "hold": "KC_NO", "doubletap": "KC_NO",
                       "taphold": "KC_NO", "tapms": 200} for i in range(50)],
        "combos": [["KC_NO"] * 5 for _ in range(50)],
        "macros": [{"mid": 3, "actions": [["tap", "KC_A"]]}, {"mid": 0, "actions": []}],
    }
    path = tmp_path / "web.kbi"
    path.write_text(json.dumps(original), encoding="utf-8")
    loaded = load(path)
    assert loaded.describe() == "1 layers × 1 positions, 1 macros"
    # A macro object is placed by its own index, not by its position in the list.
    assert loaded.macros[3] == [["tap", "KC_A"]]
    assert loaded.macros[0] == []


def test_positional_custom_keys_are_read_through_the_files_own_list(tmp_path) -> None:
    """USER09 meant the Achordion toggle on the firmware that wrote the file; on a
    board that has moved Axis Scroll Lock into slot 9 it must not become that."""
    from svalboard.protocol.keycodes import KeycodeSet

    original = {
        "kbid": "1", "layers": 1, "rows": 1, "cols": 2,
        "keymap": [["USER09", "USER00"]],
        "custom_keycodes": [{"name": "SV_LEFT_DPI_INC"}] + [{"name": f"X{i}"} for i in range(1, 9)]
        + [{"name": "SV_TOGGLE_ACHORDION"}],
        "key_overrides": [{"koid": 0, "trigger": "KC_NO", "replacement": "KC_NO",
                           "layers": 65535, "options": 7}],
    }
    path = tmp_path / "old.kbi"
    path.write_text(json.dumps(original), encoding="utf-8")
    loaded = load(path)
    assert loaded.keymap == [["SV_TOGGLE_ACHORDION", "SV_LEFT_DPI_INC"]]

    board = KeycodeSet(custom_keycodes=[{"name": "SV_LEFT_DPI_INC"}] + [
        {"name": f"X{i}"} for i in range(1, 9)] + [{"name": "SV_AXIS_SCROLL_LOCK"}])
    assert loaded.codes(board) == [0x0000, 0x7E40]
    assert loaded.unknown_names(board) == ["SV_TOGGLE_ACHORDION"]
    # An empty override slot is empty, however the writer filled its other fields.
    assert loaded.key_override_objects(board)[0].is_empty
    assert loaded.key_override_objects(board)[0].layers == 0
