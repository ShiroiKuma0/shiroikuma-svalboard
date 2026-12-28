# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""What the keyboard holds right now, in the terminal.

``shiroikuma-svalboard status`` prints the keys that are held down, the layer in
use and the modifiers the board holds; ``--watch`` keeps printing as they
change. ``shiroikuma-svalboard base`` switches every layer off again.

They are for the moment the keyboard misbehaves — a key that seems held, a layer
that will not go away — and are typed on another keyboard. ``status`` only reads;
``base`` changes the layer state in memory and saves nothing.
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass, field

from .hid.enumerate import find_raw_hid
from .hid.transport import NOT_FOUND, TransportError
from .protocol.constants import Label
from .protocol.keyboard import Identity, Keyboard, LayerState, ProtocolError
from .protocol.keycodes import KeycodeSet

TRANSPARENT = 0x0001
FINGERS = ("index", "middle", "ring", "pinky")
#: The keys of a finger cluster in the firmware's column order, each with the
#: movement that presses it.
FINGER_KEYS = (
    ("South", "pulled towards you"),
    ("East", "flicked to the right"),
    ("Centre", "pressed straight down"),
    ("North", "pushed away from you"),
    ("West", "flicked to the left"),
    ("Double south", "the second key beyond South, on 6-key clusters"),
)
#: The same for a thumb cluster, whose keys have names of their own.
THUMB_KEYS = (
    ("Knuckle", "pushed outwards with the knuckle, the lower outer key"),
    ("Nail", "pushed outwards with the nail, the upper outer key"),
    ("Down", "pressed straight down"),
    ("Pad", "pushed inwards with the pad of the thumb"),
    ("Up", "the thumb lifted upwards"),
    ("Double down", "pressed further down, past Down"),
)
MODIFIERS = (
    "left Ctrl", "left Shift", "left Alt", "left GUI",
    "right Ctrl", "right Shift", "right Alt", "right GUI",
)


def position_name(row: int, col: int, rows: int) -> str:
    """A key by hand, cluster and movement rather than by matrix numbers.

    The matrix gives each hand half the rows: the thumb first, then the fingers
    from the index outwards. A column is one key of the cluster.
    """
    half = rows // 2
    hand = "Left" if row < half else "Right"
    place = row % half if half else row
    if place == 0:
        cluster, keys = f"{hand} thumb", THUMB_KEYS
    else:
        finger = FINGERS[place - 1] if place - 1 < len(FINGERS) else f"cluster {place}"
        cluster, keys = f"{hand} {finger} finger", FINGER_KEYS
    if col >= len(keys):
        return f"{cluster} — key {col + 1}"
    name, movement = keys[col]
    return f"{cluster} — {name} ({movement})"


def legend() -> list[str]:
    """What the names in the report mean."""
    lines = ["A finger cluster"]
    lines += [f"  {name:<14}{movement}" for name, movement in FINGER_KEYS]
    lines += ["", "A thumb cluster"]
    lines += [f"  {name:<14}{movement}" for name, movement in THUMB_KEYS]
    lines += [
        "",
        "East and West are the same directions on both hands.",
        "“Layer in use” is the highest layer that is on; a key that is transparent",
        "there is read from the next layer below, down to the base layer.",
    ]
    return lines


def resolve(
    keymap: list[int], rows: int, cols: int, layers: list[int], row: int, col: int
) -> tuple[int, int]:
    """The layer and keycode a press at ``row``, ``col`` is read from.

    ``layers`` are the layers that are on, highest first; a transparent key hands
    the press down to the next one.
    """
    code = TRANSPARENT
    for layer in layers:
        code = keymap[(layer * rows + row) * cols + col]
        if code != TRANSPARENT:
            return layer, code
    return layers[-1], code


@dataclass
class Board:
    """What is read once, so that every later sample is two short requests."""

    identity: Identity
    rows: int
    cols: int
    layers: int
    keymap: list[int]
    keycodes: KeycodeSet
    layer_names: dict[int, str] = field(default_factory=dict)

    @classmethod
    def read(cls, kb: Keyboard) -> Board:
        identity = kb.read_identity()
        definition = kb.read_definition()
        capacities = kb.read_capacities(definition)
        matrix = definition.get("matrix", {})
        rows, cols = int(matrix.get("rows", 0)), int(matrix.get("cols", 0))
        return cls(
            identity=identity,
            rows=rows,
            cols=cols,
            layers=capacities.layers,
            keymap=kb.read_keymap(capacities.layers, rows, cols),
            keycodes=KeycodeSet(
                layers=capacities.layers,
                macros=capacities.macros,
                tap_dances=capacities.tap_dances,
                custom_keycodes=definition.get("customKeycodes") or [],
            ),
            layer_names=kb.read_labels(Label.LAYER, capacities.layers),
        )

    def layer_text(self, layer: int) -> str:
        name = self.layer_names.get(layer)
        return f"{layer} “{name}”" if name else str(layer)

    def mask_text(self, mask: int) -> str:
        on = [bit for bit in range(32) if mask & (1 << bit)]
        return ", ".join(self.layer_text(layer) for layer in on) if on else "none"


Sample = tuple[tuple[tuple[int, int], ...], LayerState]


def sample(kb: Keyboard, board: Board) -> Sample:
    matrix = kb.read_matrix(board.rows, board.cols)
    closed = tuple(
        (row, col) for row in range(board.rows) for col in range(board.cols) if matrix[row][col]
    )
    return closed, kb.read_layer_state(board.identity)


def key_text(board: Board, code: int) -> str:
    """The key in plain words, with its QMK name."""
    info = board.keycodes.info(code)
    explained = info.tooltip.split(". ")[0].rstrip(".")
    if not explained or explained == info.name:
        return info.name
    return f"{explained} ({info.name})"


def describe(board: Board, taken: Sample, *, matrix: bool = False) -> list[str]:
    """The lines of one report."""
    closed, state = taken
    in_use = state.layers[0]
    line = f"Layer in use   : {board.layer_text(in_use)}"
    if state.default is not None:
        base = board.mask_text(state.default)
        line += "   (the base layer)" if state.layers == [in_use] and state.default & (
            1 << in_use
        ) else f"   (the base layer is {base})"
    lines = [line]
    also = [layer for layer in state.layers[1:] if state.active & (1 << layer)]
    if also:
        lines.append(
            "Also on        : " + ", ".join(board.layer_text(layer) for layer in also)
        )
    if state.modifiers is not None:
        held = [name for bit, name in enumerate(MODIFIERS) if state.modifiers & (1 << bit)]
        lines.append(f"Modifiers held : {', '.join(held) if held else 'none'}")
        locks = [
            name
            for name, on in (("Caps Word", state.caps_word), ("Caps Lock", state.caps_lock))
            if on
        ]
        lines.append(f"Locks          : {', '.join(locks) if locks else 'none'}")
    if not closed:
        lines.append("Keys held down : none")
        return lines
    lines.append("Keys held down :")
    for row, col in closed:
        layer, code = resolve(board.keymap, board.rows, board.cols, state.layers, row, col)
        lines.append(f"  {position_name(row, col, board.rows)}")
        lines.append(f"      {key_text(board, code)}, read from layer {board.layer_text(layer)}")
        if matrix:
            lines.append(f"      firmware address: matrix row {row}, column {col}")
    return lines


def _key(taken: Sample) -> tuple:
    closed, state = taken
    return closed, state.active, state.default, state.modifiers, state.caps_word, state.caps_lock


def _watch(kb: Keyboard, board: Board, interval: float, matrix: bool) -> None:
    print("Watching; Ctrl+C ends. A line is printed when something changes.\n")
    last, since = None, time.monotonic()
    try:
        while True:
            taken = sample(kb, board)
            if _key(taken) != last:
                now = time.monotonic()
                if last is not None:
                    print(f"  … held for {now - since:.2f} s\n")
                print(time.strftime("%H:%M:%S"))
                print("\n".join(describe(board, taken, matrix=matrix)))
                last, since = _key(taken), now
            time.sleep(interval)
    except KeyboardInterrupt:
        print()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="shiroikuma-svalboard", description=__doc__.split("\n\n")[1]
    )
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser(
        "status", help="show the closed switches, the layers and the modifiers"
    )
    status.add_argument(
        "-w", "--watch", action="store_true", help="keep printing as the state changes"
    )
    status.add_argument(
        "--interval", type=float, default=0.03, metavar="SECONDS",
        help="pause between two samples while watching (default 0.03)",
    )
    status.add_argument(
        "--matrix", action="store_true",
        help="add each key's address in the firmware's matrix (row and column)",
    )
    status.add_argument(
        "--legend", action="store_true",
        help="explain the names of the keys and end, without the keyboard",
    )
    commands.add_parser("base", help="switch every layer off, back to the default layer")
    args = parser.parse_args(argv)

    if args.command == "status" and args.legend:
        print("\n".join(legend()))
        return 0

    interfaces = find_raw_hid()
    if not interfaces:
        print(NOT_FOUND)
        return 1
    try:
        with Keyboard.open(interfaces[0]) as kb:
            board = Board.read(kb)
            if args.command == "base":
                before = kb.read_layer_state(board.identity)
                kb.clear_layers()
                after = sample(kb, board)
                print(f"Layer in use before: {board.layer_text(before.layers[0])}\n")
                print("\n".join(describe(board, after)))
            elif args.watch:
                _watch(kb, board, args.interval, args.matrix)
            else:
                print("\n".join(describe(board, sample(kb, board), matrix=args.matrix)))
    except (TransportError, ProtocolError) as exc:
        print(exc)
        return 1
    return 0
