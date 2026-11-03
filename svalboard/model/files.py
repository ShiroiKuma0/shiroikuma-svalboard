# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Reading and writing keyboard backups.

The ``.kbi`` format is the web configurator's, and is a fact about files 白い熊 may
already have rather than anything invented here — a JSON object holding the whole
keyboard, with the keymap stored as keycode *names* per layer rather than numbers, so
a backup survives a firmware whose numbering has shifted.

A file is identified by its contents, not its extension: ``kbid`` means ``.kbi`` and
``uid`` means Vial's own ``.vil``. That is what the web configurator does, and files
in the wild are named inconsistently.

What is written: the keymap, macros, tap dances, combos, key overrides,
alternate-repeat keys and leader sequences; QMK settings under ``settings`` (keyed by
QSID, as the web configurator does); the board's own settings under
``board_settings``, keyed by the name the keyboard's definition gives each one
(``id_left_dpi``), so a backup reads plainly and survives a firmware that renumbers
them; and the names stored on the board — layers under ``cosmetic.layer``, macros
under ``cosmetic.macros``. Macro notes, which live on this computer, go under
``cosmetic.macro``.

Anything else in a loaded file is carried through unchanged when it is re-saved, so a
complete backup is never silently trimmed to what this program understands. A backup
that uses none of a feature omits its section rather than writing an empty one.

Files from the web configurator differ in shape in a few places — macros as
``{"mid": n, "actions": [...]}`` objects, combos as objects — and both shapes are read.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..protocol.dynamic import AltRepeatKey, Combo, KeyOverride, Leader, TapDance
from ..protocol.keycodes import KeycodeSet
from ..protocol.macros import Action, Macro

#: What this program writes into a file so a later version knows what made it.
WRITER = "shiroikuma-svalboard"
KBI_VERSION = 1


class FileFormatError(Exception):
    """The file is not a keyboard backup this program can read."""


class VilNeedsShape(Exception):
    """A Vial .vil was recognised but needs the keyboard's matrix shape to read.

    Raised rather than returned because the caller has to do something about it —
    a .vil loaded without a keyboard attached cannot be interpreted at all.
    """

    def __init__(self, document: dict) -> None:
        super().__init__(
            "This is a Vial .vil file, which does not describe the keyboard it came "
            "from. Connect the keyboard so its shape can be used."
        )
        self.document = document


@dataclass
class Backup:
    """A keyboard backup, as far as this program understands it."""

    keyboard_id: int = 0
    layers: int = 0
    rows: int = 0
    cols: int = 0

    #: One list of keycode names per layer.
    keymap: list[list[str]] = field(default_factory=list)

    layer_names: dict[int, str] = field(default_factory=dict)
    macro_notes: dict[int, str] = field(default_factory=dict)

    #: Keycodes in these are names, exactly as in the keymap.
    macros: list[list[list]] = field(default_factory=list)
    tap_dances: list[dict] = field(default_factory=list)
    combos: list[list[str]] = field(default_factory=list)
    key_overrides: list[dict] = field(default_factory=list)
    alt_repeat_keys: list[dict] = field(default_factory=list)
    leaders: list[dict] = field(default_factory=list)

    #: QMK settings by QSID.
    qmk_settings: dict[int, int] = field(default_factory=dict)
    #: The board's own settings by definition name. A colour is ``[hue, saturation]``,
    #: everything else an integer.
    board_settings: dict[str, Any] = field(default_factory=dict)
    #: Macro names stored on the board (16 bytes each), as opposed to the notes.
    macro_names: dict[int, str] = field(default_factory=dict)

    #: Everything from the source file this version does not model, kept verbatim so
    #: re-saving does not throw it away.
    passthrough: dict[str, Any] = field(default_factory=dict)

    source: str = ""

    @property
    def keys_per_layer(self) -> int:
        return self.rows * self.cols

    def codes(self, keycodes: KeycodeSet) -> list[int]:
        """The keymap as a flat list of numbers, ready for the edit buffer."""
        flat: list[int] = []
        for layer in self.keymap:
            for name in layer:
                try:
                    flat.append(keycodes.parse(name))
                except ValueError:
                    # An unreadable name becomes "disabled" rather than aborting the
                    # whole restore; the position is visible as empty afterwards.
                    flat.append(0x0000)
        return flat

    def describe(self) -> str:
        parts = [f"{len(self.keymap)} layers × {self.keys_per_layer} positions"]
        # Only the keycode fields decide whether an entry is used: an index or a
        # tapping term is present in every slot, used or not.
        for count, name in (
            (sum(1 for macro in self.macros if macro), "macros"),
            (sum(1 for e in self.tap_dances if _any_key(_fields(e, TAP_DANCE_KEYS))), "tap dances"),
            (sum(1 for e in self.combos if _any_key(_combo_names(e))), "combos"),
            (sum(1 for e in self.key_overrides if _any_key(_fields(e, OVERRIDE_KEYS))), "overrides"),
            (sum(1 for e in self.alt_repeat_keys if _any_key(_fields(e, ALT_REPEAT_KEYS))),
             "alternate-repeat keys"),
            (sum(1 for e in self.leaders if _any_key(_leader_names(e))), "leader sequences"),
        ):
            if count:
                parts.append(f"{count} {name}")
        if self.layer_names:
            parts.append(f"{len(self.layer_names)} named layers")
        if self.macro_names:
            parts.append(f"{len(self.macro_names)} macro names")
        if self.macro_notes:
            parts.append(f"{len(self.macro_notes)} macro notes")
        if self.board_settings:
            parts.append(f"{len(self.board_settings)} board settings")
        if self.qmk_settings:
            parts.append(f"{len(self.qmk_settings)} QMK settings")
        return ", ".join(parts)

    def unknown_names(self, keycodes: KeycodeSet) -> list[str]:
        """Keycode names in this backup that the attached keyboard does not have."""
        unknown: set[str] = set()

        def check(name: Any) -> None:
            if isinstance(name, str) and name:
                try:
                    keycodes.parse(name)
                except ValueError:
                    unknown.add(name)

        for layer in self.keymap:
            for name in layer:
                check(name)
        for macro in self.macros:
            for action in macro:
                if isinstance(action, list) and len(action) > 1 and action[0] in ("tap", "down", "up"):
                    check(action[1])
        for entry in self.tap_dances:
            for name in _fields(entry, TAP_DANCE_KEYS):
                check(name)
        for entry in self.combos:
            for name in _combo_names(entry):
                check(name)
        for entry in self.key_overrides:
            for name in _fields(entry, OVERRIDE_KEYS):
                check(name)
        for entry in self.alt_repeat_keys:
            for name in _fields(entry, ALT_REPEAT_KEYS):
                check(name)
        for entry in self.leaders:
            for name in _leader_names(entry):
                check(name)
        return sorted(unknown)

    def macro_objects(self, keycodes: KeycodeSet) -> list[Macro]:
        """Rebuild macros, resolving keycode names."""
        macros: list[Macro] = []
        for entry in self.macros:
            actions: list[Action] = []
            for item in entry:
                if not isinstance(item, list) or not item:
                    continue
                kind = str(item[0])
                value = item[1] if len(item) > 1 else ""
                if kind == "text":
                    actions.append(Action("text", text=str(value)))
                elif kind == "delay":
                    actions.append(Action("delay", delay=int(value or 0)))
                elif kind in ("tap", "down", "up"):
                    actions.append(Action(kind, keycode=_parse(keycodes, value)))
            macros.append(Macro(actions))
        return macros

    def tap_dance_objects(self, keycodes: KeycodeSet) -> list[TapDance]:
        return [
            TapDance(
                on_tap=_parse(keycodes, entry.get("tap")),
                on_hold=_parse(keycodes, entry.get("hold")),
                on_double_tap=_parse(keycodes, entry.get("doubletap")),
                on_tap_hold=_parse(keycodes, entry.get("taphold")),
                tapping_term=int(entry.get("tapms", entry.get("tapping_term")) or 0) & 0x7FFF,
            )
            for entry in self.tap_dances
        ]

    def combo_objects(self, keycodes: KeycodeSet) -> list[Combo]:
        out = []
        for entry in self.combos:
            names = _combo_names(entry)
            term = int(entry.get("combo_term") or 0) if isinstance(entry, dict) else 0
            out.append(
                Combo(
                    keys=tuple(_parse(keycodes, name) for name in names[:4]),
                    output=_parse(keycodes, names[4]),
                    term=term & 0x7FFF,
                )
            )
        return out

    def alt_repeat_objects(self, keycodes: KeycodeSet) -> list[AltRepeatKey]:
        return [
            AltRepeatKey(
                keycode=_parse(keycodes, entry.get("keycode")),
                alt_keycode=_parse(keycodes, entry.get("alt_keycode")),
                allowed_mods=int(entry.get("allowed_mods") or 0) & 0xFF,
                options=int(entry.get("options") or 0) & 0xF7,
            )
            for entry in self.alt_repeat_keys
        ]

    def leader_objects(self, keycodes: KeycodeSet) -> list[Leader]:
        out = []
        for entry in self.leaders:
            names = _leader_names(entry)
            out.append(
                Leader(
                    sequence=tuple(_parse(keycodes, name) for name in names[:5]),
                    output=_parse(keycodes, names[5]),
                )
            )
        return out

    def key_override_objects(self, keycodes: KeycodeSet) -> list[KeyOverride]:
        # An unused slot is stored however the writer liked — the web configurator
        # gives every empty one all layers and options 7 — but it is still unused, and
        # restoring it should not count as a change.
        return [
            KeyOverride()
            if not _any_key(_fields(entry, OVERRIDE_KEYS))
            else KeyOverride(
                trigger=_parse(keycodes, entry.get("trigger")),
                replacement=_parse(keycodes, entry.get("replacement")),
                layers=int(entry.get("layers") or 0),
                trigger_mods=int(entry.get("trigger_mods") or 0),
                negative_mod_mask=int(entry.get("negative_mod_mask") or 0),
                suppressed_mods=int(entry.get("suppressed_mods") or 0),
                options=int(entry.get("options") or 0),
            )
            for entry in self.key_overrides
        ]


def _any_key(values) -> bool:
    return any(value not in ("", "KC_NO", 0, None) for value in values)


TAP_DANCE_KEYS = ("tap", "hold", "doubletap", "taphold")
OVERRIDE_KEYS = ("trigger", "replacement")
ALT_REPEAT_KEYS = ("keycode", "alt_keycode")


def _fields(entry: Any, keys: tuple[str, ...]) -> list:
    return [entry.get(key) for key in keys] if isinstance(entry, dict) else []


def _combo_names(entry: Any) -> list:
    """Four trigger names and the output, from either combo shape."""
    if isinstance(entry, dict):
        names = list(entry.get("keys") or [])[:4]
        names += [""] * (4 - len(names))
        return names + [entry.get("output") or ""]
    names = list(entry or [])
    return names + [""] * (5 - len(names))


def _leader_names(entry: Any) -> list:
    """Five sequence names and the output."""
    if not isinstance(entry, dict):
        return [""] * 6
    names = list(entry.get("sequence") or [])[:5]
    return names + [""] * (5 - len(names)) + [entry.get("output") or ""]


def _by_index(entries: Any, index_key: str) -> list:
    """Entries in slot order: by their own index field when they carry one."""
    entries = list(entries or [])
    if not entries or not all(isinstance(e, dict) and index_key in e for e in entries):
        return entries
    size = max(int(e[index_key]) for e in entries) + 1
    slots: list = [None] * size
    for entry in entries:
        slots[int(entry[index_key])] = entry
    return [entry for entry in slots if entry is not None] if None in slots else slots


def _macros_in_order(entries: Any) -> list[list]:
    """Macros as action lists, from either our shape or ``{"mid", "actions"}``."""
    entries = list(entries or [])
    if not any(isinstance(entry, dict) for entry in entries):
        return [list(entry or []) for entry in entries]
    size = max(
        (int(e.get("mid", i)) for i, e in enumerate(entries) if isinstance(e, dict)),
        default=-1,
    ) + 1
    macros: list[list] = [[] for _ in range(max(size, len(entries)))]
    for position, entry in enumerate(entries):
        if isinstance(entry, dict):
            macros[int(entry.get("mid", position))] = [
                list(action) for action in entry.get("actions") or []
            ]
        else:
            macros[position] = list(entry or [])
    return macros


def _parse(keycodes: KeycodeSet, name) -> int:
    """Resolve a stored keycode name, treating anything unreadable as disabled."""
    if name in (None, ""):
        return 0
    try:
        return keycodes.parse(name)
    except ValueError:
        return 0


def build_backup(
    *,
    keyboard_id: int,
    layers: int,
    rows: int,
    cols: int,
    codes: list[int],
    keycodes: KeycodeSet,
    layer_names: dict[int, str] | None = None,
    macro_notes: dict[int, str] | None = None,
    passthrough: dict[str, Any] | None = None,
    macros: list[Macro] | None = None,
    tap_dances: list[TapDance] | None = None,
    combos: list[Combo] | None = None,
    key_overrides: list[KeyOverride] | None = None,
    alt_repeat_keys: list[AltRepeatKey] | None = None,
    leaders: list[Leader] | None = None,
    qmk_settings: dict[int, int] | None = None,
    board_settings: dict[str, Any] | None = None,
    macro_names: dict[int, str] | None = None,
) -> Backup:
    per_layer = rows * cols
    name = keycodes.name
    return Backup(
        keyboard_id=keyboard_id,
        layers=layers,
        rows=rows,
        cols=cols,
        keymap=[
            [keycodes.name(code) for code in codes[index * per_layer : (index + 1) * per_layer]]
            for index in range(layers)
        ],
        layer_names=dict(layer_names or {}),
        macro_notes=dict(macro_notes or {}),
        passthrough=dict(passthrough or {}),
        macros=[
            [
                ["text", action.text]
                if action.is_text
                else ["delay", action.delay]
                if action.is_delay
                else [action.kind, name(action.keycode)]
                for action in macro.actions
            ]
            for macro in (macros or [])
        ],
        tap_dances=[
            {
                "tdid": index,
                "tap": name(entry.on_tap),
                "hold": name(entry.on_hold),
                "doubletap": name(entry.on_double_tap),
                "taphold": name(entry.on_tap_hold),
                "tapms": entry.tapping_term,
            }
            for index, entry in enumerate(tap_dances or [])
        ],
        combos=[
            [name(key) for key in entry.keys] + [name(entry.output)]
            for entry in (combos or [])
        ],
        key_overrides=[
            {
                "koid": index,
                "trigger": name(entry.trigger),
                "replacement": name(entry.replacement),
                "layers": entry.layers,
                "trigger_mods": entry.trigger_mods,
                "negative_mod_mask": entry.negative_mod_mask,
                "suppressed_mods": entry.suppressed_mods,
                "options": entry.options,
            }
            for index, entry in enumerate(key_overrides or [])
        ],
        alt_repeat_keys=[
            {
                "keycode": name(entry.keycode),
                "alt_keycode": name(entry.alt_keycode),
                "allowed_mods": entry.allowed_mods,
                "options": entry.options,
            }
            for entry in (alt_repeat_keys or [])
        ],
        leaders=[
            {
                "sequence": [name(key) for key in entry.keys],
                "output": name(entry.output),
            }
            for entry in (leaders or [])
        ],
        qmk_settings=dict(qmk_settings or {}),
        board_settings=dict(board_settings or {}),
        macro_names=dict(macro_names or {}),
    )


# -- writing ---------------------------------------------------------------------


def to_kbi(backup: Backup) -> dict[str, Any]:
    """Render a backup as ``.kbi``, preserving anything carried through."""
    payload: dict[str, Any] = dict(backup.passthrough)
    payload.update(
        {
            # The web configurator stores this as a decimal string, because
            # JavaScript cannot hold a 64-bit integer without losing digits.
            "kbid": str(backup.keyboard_id),
            "layers": backup.layers,
            "rows": backup.rows,
            "cols": backup.cols,
            "keymap": backup.keymap,
        }
    )
    if any(backup.macros):
        # The web configurator's shape, so a backup made here opens there too.
        payload["macros"] = [
            {"mid": index, "actions": actions} for index, actions in enumerate(backup.macros)
        ]
    for key, value in (
        ("tapdances", backup.tap_dances),
        ("combos", backup.combos),
        ("key_overrides", backup.key_overrides),
        ("alt_repeat_keys", backup.alt_repeat_keys),
        ("leaders", backup.leaders),
        ("board_settings", backup.board_settings),
    ):
        # Written only when present, so a keymap-only backup stays a keymap-only
        # file rather than gaining four empty sections.
        if value:
            payload[key] = value
    if backup.qmk_settings:
        payload["settings"] = {str(k): v for k, v in sorted(backup.qmk_settings.items())}
    cosmetic = dict(payload.get("cosmetic") or {})
    if backup.layer_names:
        cosmetic["layer"] = {str(k): v for k, v in sorted(backup.layer_names.items())}
    elif "layer" in cosmetic:
        cosmetic.pop("layer")
    if backup.macro_notes:
        cosmetic["macro"] = {str(k): v for k, v in sorted(backup.macro_notes.items())}
    elif "macro" in cosmetic:
        cosmetic.pop("macro")
    if backup.macro_names:
        cosmetic["macros"] = {str(k): v for k, v in sorted(backup.macro_names.items())}
    elif "macros" in cosmetic:
        cosmetic.pop("macros")
    if cosmetic:
        payload["cosmetic"] = cosmetic

    payload["writer"] = WRITER
    payload["writer_version"] = KBI_VERSION
    return payload


def save_kbi(path: Path, backup: Backup) -> None:
    path.write_text(
        json.dumps(to_kbi(backup), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


# -- reading ---------------------------------------------------------------------


def load(path: Path) -> Backup:
    """Read a backup, choosing the format by content rather than by name."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FileFormatError(f"{path.name} could not be read: {exc}") from exc
    if not isinstance(payload, dict):
        raise FileFormatError(f"{path.name} is not a keyboard backup.")

    if "kbid" in payload:
        return from_kbi(payload)
    if "uid" in payload:
        # A .vil carries no keyboard definition, so it cannot say how wide its own
        # rows are; the caller supplies the shape from the attached keyboard.
        raise VilNeedsShape(payload)
    raise FileFormatError(
        f"{path.name} carries neither kbid nor uid, so it is not a keyboard backup."
    )


def indexed(section: Any) -> dict[int, str]:
    """A ``{"0": "…"}`` cosmetic section as numbered strings, skipping junk."""
    result: dict[int, str] = {}
    if not isinstance(section, dict):
        return result
    for key, value in section.items():
        try:
            result[int(key)] = str(value)
        except ValueError:
            continue
    return result


_POSITIONAL = __import__("re").compile(r"^USER(\d{2})$")


def _named_by_file(custom: list, name: Any) -> Any:
    """``USER09`` in a file means whatever that file's own custom list calls slot 9.

    The web configurator writes custom keys by position and keeps, in the same file,
    the list that gives the positions meaning. Positions are not stable across
    firmware — Svalboard QMK dropped the Achordion toggle and put Axis Scroll Lock in
    its slot — so a position is translated through the file's list into a name, and
    the name is what is looked up on the keyboard. A name the keyboard no longer has
    then reads as unknown, rather than as whichever key now holds that slot.
    """
    if not isinstance(name, str):
        return name
    match = _POSITIONAL.match(name)
    if match is None:
        return name
    index = int(match.group(1))
    if index < len(custom) and isinstance(custom[index], dict) and custom[index].get("name"):
        return str(custom[index]["name"])
    return name


def _rename_all(value: Any, rename) -> Any:
    """Apply ``rename`` to every string inside nested lists and dicts."""
    if isinstance(value, str):
        return rename(value)
    if isinstance(value, list):
        return [_rename_all(item, rename) for item in value]
    if isinstance(value, dict):
        return {key: _rename_all(item, rename) for key, item in value.items()}
    return value


def from_kbi(payload: dict[str, Any]) -> Backup:
    try:
        keyboard_id = int(str(payload.get("kbid") or 0))
    except ValueError:
        keyboard_id = 0

    keymap = payload.get("keymap") or []
    if not isinstance(keymap, list) or not all(isinstance(row, list) for row in keymap):
        raise FileFormatError("The keymap in this file is not a list of layers.")

    custom = payload.get("custom_keycodes")
    if isinstance(custom, list) and custom:
        payload = dict(payload)
        rename = lambda name: _named_by_file(custom, name)  # noqa: E731
        for section in ("keymap", "macros", "tapdances", "combos", "key_overrides",
                        "alt_repeat_keys", "leaders"):
            if section in payload:
                payload[section] = _rename_all(payload[section], rename)
        keymap = payload["keymap"]

    rows = int(payload.get("rows") or 0)
    cols = int(payload.get("cols") or 0)
    layers = int(payload.get("layers") or len(keymap))
    if rows and cols and keymap and len(keymap[0]) != rows * cols:
        raise FileFormatError(
            f"This file says {rows}×{cols} but stores {len(keymap[0])} positions "
            f"per layer."
        )

    cosmetic = payload.get("cosmetic") or {}
    names = {k: v for k, v in indexed(cosmetic.get("layer")).items() if v}
    notes = indexed(cosmetic.get("macro"))
    macro_names = {k: v for k, v in indexed(cosmetic.get("macros")).items() if v}

    qmk: dict[int, int] = {}
    for key, value in (payload.get("settings") or {}).items():
        try:
            qmk[int(key)] = int(value)
        except (TypeError, ValueError):
            continue
    board = payload.get("board_settings")
    board = dict(board) if isinstance(board, dict) else {}

    known = {
        "kbid", "layers", "rows", "cols", "keymap", "writer", "writer_version",
        "macros", "tapdances", "combos", "key_overrides", "alt_repeat_keys",
        "leaders", "settings", "board_settings",
    }
    passthrough = {k: v for k, v in payload.items() if k not in known}

    return Backup(
        keyboard_id=keyboard_id,
        layers=layers,
        rows=rows,
        cols=cols,
        keymap=[[str(name) for name in layer] for layer in keymap],
        layer_names=names,
        macro_notes=notes,
        passthrough=passthrough,
        source=str(payload.get("writer") or "keybard"),
        macros=_macros_in_order(payload.get("macros")),
        tap_dances=_by_index(payload.get("tapdances"), "tdid"),
        combos=_by_index(payload.get("combos"), "cmbid"),
        key_overrides=_by_index(payload.get("key_overrides"), "koid"),
        alt_repeat_keys=list(payload.get("alt_repeat_keys") or []),
        leaders=list(payload.get("leaders") or []),
        qmk_settings=qmk,
        board_settings=board,
        macro_names=macro_names,
    )


def check_fits(backup: Backup, *, layers: int, rows: int, cols: int) -> list[str]:
    """Warnings about restoring this backup onto the attached keyboard.

    Returned rather than raised: a mismatch is usually still worth restoring, and
    refusing outright would make a backup from a differently-configured board
    useless. The caller decides.
    """
    warnings: list[str] = []
    if backup.rows and backup.cols and (backup.rows, backup.cols) != (rows, cols):
        warnings.append(
            f"The file is for a {backup.rows}×{backup.cols} matrix; this keyboard is "
            f"{rows}×{cols}. Positions will not line up."
        )
    if backup.layers > layers:
        warnings.append(
            f"The file has {backup.layers} layers; this keyboard has {layers}. "
            f"The extra layers will be ignored."
        )
    elif backup.layers and backup.layers < layers:
        warnings.append(
            f"The file has only {backup.layers} of this keyboard's {layers} layers. "
            f"The rest are left alone."
        )
    return warnings
