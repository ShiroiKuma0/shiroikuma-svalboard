# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Read-only diagnostic: what is attached, and what does it support?

Run it with ``python3 -m svalboard.probe``. Everything here only reads — no command
that writes to the keyboard is issued — so it is safe to run at any time, and it is
the first thing to reach for when the application misbehaves.
"""

from __future__ import annotations

import argparse
import json
import sys

from .hid.enumerate import access_problem, find_console, find_raw_hid, iter_interfaces
from .hid.transport import NOT_FOUND, TransportError
from .protocol.dynamic import AltRepeatKey, Combo, KeyOverride, Leader, TapDance
from .protocol.fragments import compose, has_fragments, instances, is_widget_only, resolve
from .protocol.keyboard import Keyboard, ProtocolError

#: Names of the GET_INFO storage bits, in bit order.
STORAGE_FLAGS = (
    "settings reset (storage unreadable)",
    "a change could not be saved since boot",
    "settings reset by a different firmware build",
)


def _heading(text: str) -> None:
    print(f"\n{text}\n{'─' * len(text)}")


def _interfaces() -> None:
    _heading("HID interfaces")
    for interface in iter_interfaces():
        mark, size = "  ", ""
        if interface.is_svalboard and (interface.is_raw_hid or interface.is_console):
            mark = "→ " if interface.is_raw_hid else "· "
            size = f" ({interface.report_length}-byte reports)"
        print(f"{mark}{interface.describe()}{size}")

    for interface in find_raw_hid() + find_console():
        problem = access_problem(interface)
        if problem:
            print(f"\n  {interface.node}: {problem}")


def _identity(kb: Keyboard) -> None:
    _heading("Identity")
    identity = kb.read_identity()
    flags = [name for bit, name in enumerate(STORAGE_FLAGS) if identity.storage_flags & (1 << bit)]
    print(f"  serial         : {kb.transport.interface.serial}")
    print(f"  client ID      : {kb.session.client_id:#010x} (lease {kb.session.lease:.0f} s)")
    print(f"  Sval protocol  : {identity.sval_protocol}")
    print(f"  VIA protocol   : {identity.via_protocol}")
    print(f"  keyboard ID    : {identity.keyboard_id_hex}")
    print(f"  keycodes       : QMK {identity.keycode_version_text}")
    print(f"  features       : {' '.join(f'{b:02X}' for b in identity.features)}")
    print(f"  storage        : {', '.join(flags) if flags else 'fine'}")


def _definition(kb: Keyboard, dump: str | None) -> dict:
    _heading("Keyboard definition")
    payload = kb.read_definition()
    matrix = payload.get("matrix", {})
    custom = payload.get("customKeycodes") or []
    print(f"  name           : {payload.get('name')}")
    print(f"  matrix         : {matrix.get('rows')} rows × {matrix.get('cols')} cols")
    print(f"  tables         : {payload.get('sval')}")
    print(f"  custom keycodes: {len(custom)}")
    for index, keycode in enumerate(custom):
        label = " ".join(str(keycode.get("shortName", "")).split())
        print(f"      USER{index:02d} {keycode.get('name'):<26} {label}")

    if dump:
        with open(dump, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
        print(f"  written to     : {dump}")
    return payload


def _geometry(kb: Keyboard, payload: dict) -> None:
    _heading("Geometry")
    if not has_fragments(payload):
        print("  one KLE drawing (no fragments)")
        return
    detected = kb.read_fragment_detection()
    selections = kb.read_fragment_selections()
    for index, instance in enumerate(instances(payload)):
        chosen = resolve(payload, index, instance, selections=selections, detected=detected)
        stored = selections[index] if index < len(selections) else 0xFF
        if is_widget_only(payload, instance):
            stored = 0xFF  # a choice is only stored for positions that hold keys
        found = detected[index] if index < len(detected) else 0xFF
        print(
            f"  {instance.get('id', index):<15} {chosen['fragment'] if chosen else '—':<28}"
            f" stored {'—' if stored == 0xFF else stored:<3} detected {'—' if found == 0xFF else found}"
        )
    layout = compose(payload, selections=selections, detected=detected)
    print(f"  keys drawn     : {len(layout.keys)} of {layout.rows * layout.cols}")


def _capacities(kb: Keyboard, payload: dict) -> None:
    _heading("Capacities and use")
    capacities = kb.read_capacities(payload)
    print(f"  layers         : {capacities.layers}")
    macros = kb.read_macros(capacities.macros, capacities.macro_bytes)
    used = sum(1 for macro in macros if not macro.is_empty)
    print(f"  macros         : {used} used of {capacities.macros}, in {capacities.macro_bytes} bytes")
    for kind, count, label in (
        (TapDance, capacities.tap_dances, "tap dances"),
        (Combo, capacities.combos, "combos"),
        (KeyOverride, capacities.key_overrides, "key overrides"),
        (AltRepeatKey, capacities.alt_repeat_keys, "alt-repeat keys"),
        (Leader, capacities.leaders, "leaders"),
    ):
        entries = kb.read_table(kind, count)
        used = [index for index, entry in enumerate(entries) if not entry.is_empty]
        listed = f" — {', '.join(map(str, used[:12]))}" if used else ""
        print(f"  {label:<15}: {len(used)} used of {count}{listed}")
    colours = kb.read_layer_colours(capacities.layers)
    print("  layer colours  : " + " ".join(f"{h:02X}/{s:02X}" for h, s, _v in colours))


def _keymap(kb: Keyboard, payload: dict) -> None:
    _heading("Keymap")
    matrix = payload.get("matrix", {})
    rows, cols = int(matrix.get("rows", 0)), int(matrix.get("cols", 0))
    layers = kb.read_capacities(payload).layers
    codes = kb.read_keymap(layers, rows, cols)
    print(f"  read           : {len(codes) * 2} bytes")
    for layer in range(layers):
        window = codes[layer * rows * cols : (layer + 1) * rows * cols]
        used = sum(1 for code in window if code not in (0, 0xFFFF))
        bar = "█" * round(used / len(window) * 24)
        print(f"  layer {layer:<2}       {used:2d}/{len(window)} {bar}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dump-definition",
        metavar="FILE",
        help="write the decompressed keyboard definition to FILE",
    )
    parser.add_argument(
        "--skip-keymap", action="store_true", help="skip the keymap read"
    )
    args = parser.parse_args(argv)

    _interfaces()

    interfaces = find_raw_hid()
    if not interfaces:
        print(f"\n{NOT_FOUND}")
        return 1

    try:
        with Keyboard.open(interfaces[0]) as kb:
            _identity(kb)
            payload = _definition(kb, args.dump_definition)
            _geometry(kb, payload)
            _capacities(kb, payload)
            if not args.skip_keymap:
                _keymap(kb, payload)
    except (TransportError, ProtocolError) as exc:
        print(f"\n{exc}")
        return 1

    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
