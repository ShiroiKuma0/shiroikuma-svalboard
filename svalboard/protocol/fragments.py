# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The definition format read here — ``fragments`` and ``composition`` — is Svalboard
# QMK's (keyboards/svalboard/keymaps/sval/sval.json and sval_fragments.c of
# github.com/svalboard/qmk, GPL-2.0-or-later). It is an interface fact.
"""Building the board's geometry out of the definition's fragments.

Svalboard QMK does not describe the board as one Keyboard Layout Editor drawing. It
describes reusable pieces — a 5-key finger cluster, a 6-key one, each thumb cluster —
and a composition that places one piece at each position on the board:

* ``fragments`` maps a name to a small KLE drawing (and, for pointing modules, a widget
  with no keys);
* ``composition.instances`` lists the positions. Each offers one or more fragments,
  each with a ``placement`` (an offset in key units) and a ``matrix_map`` that gives the
  ``[row, col]`` of every key of that fragment, in the order the drawing emits them.

Which option a position uses is the keyboard's to say. The firmware stores a choice per
position — an index into that position's options, ``0xFF`` for none — and can report
hardware it detected; a position with neither uses its default option, or its first.

The pieces are drawn at their nominal placements, and then the two thumb clusters are
moved so they sit centred under the gap between the index clusters, a little apart and
one key below them. That is how Svalboard's own configurator draws the board, and it is
what keeps a thumb cluster from overlapping the fingers when the pieces change.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from .constants import FRAGMENT_NONE
from .kle import KeyPosition, Layout, deserialize

#: Horizontal gap between the two thumb clusters, in key units.
THUMB_GAP = 0.4

#: Vertical distance from the lowest index-finger key to the thumb clusters.
THUMB_DROP = 1.0


def has_fragments(definition: Mapping[str, Any]) -> bool:
    composition = definition.get("composition") or {}
    return bool(definition.get("fragments")) and bool(composition.get("instances"))


def instances(definition: Mapping[str, Any]) -> list[dict]:
    return list((definition.get("composition") or {}).get("instances") or [])


def is_widget_only(definition: Mapping[str, Any], instance: Mapping[str, Any]) -> bool:
    """A position that holds no keys at all — a pointing module."""
    fragments = definition.get("fragments") or {}
    if instance.get("fragment"):
        return bool((fragments.get(instance["fragment"]) or {}).get("widget"))
    options = instance.get("fragment_options") or []
    return bool(options) and all(
        (fragments.get(option.get("fragment")) or {}).get("widget") for option in options
    )


def _name_for_id(definition: Mapping[str, Any], fragment_id: int) -> str | None:
    for name, fragment in (definition.get("fragments") or {}).items():
        if fragment.get("id") == fragment_id:
            return name
    return None


def resolve(
    definition: Mapping[str, Any],
    index: int,
    instance: Mapping[str, Any],
    *,
    selections: Sequence[int] = (),
    detected: Sequence[int] = (),
) -> dict | None:
    """The option a position uses: the chosen fragment with its placement and map."""
    if instance.get("fragment"):
        return {
            "fragment": instance["fragment"],
            "placement": instance.get("placement") or {},
            "matrix_map": instance.get("matrix_map") or [],
        }
    options = list(instance.get("fragment_options") or [])
    if not options:
        return None

    def by_id(fragment_id: int) -> dict | None:
        name = _name_for_id(definition, fragment_id)
        return next((o for o in options if o.get("fragment") == name), None)

    found = detected[index] if index < len(detected) else FRAGMENT_NONE
    hardware = by_id(found) if found != FRAGMENT_NONE else None
    if hardware is not None and instance.get("allow_override") is False:
        return hardware

    stored = selections[index] if index < len(selections) else FRAGMENT_NONE
    if stored != FRAGMENT_NONE and stored < len(options):
        return options[stored]
    if hardware is not None:
        return hardware
    return next((o for o in options if o.get("default")), options[0])


def _place(fragment: Mapping[str, Any], option: Mapping[str, Any]) -> list[KeyPosition]:
    drawn = deserialize(list(fragment.get("kle") or [])).keys
    placement = option.get("placement") or {}
    dx, dy = float(placement.get("x", 0)), float(placement.get("y", 0))
    matrix_map = option.get("matrix_map") or []
    placed: list[KeyPosition] = []
    for key, position in zip(drawn, matrix_map):
        row, col = int(position[0]), int(position[1])
        placed.append(
            replace(
                key,
                x=key.x + dx,
                y=key.y + dy,
                rotation_x=key.rotation_x + dx,
                rotation_y=key.rotation_y + dy,
                row=row,
                col=col,
            )
        )
    return placed


def _shift(keys: list[KeyPosition], dx: float, dy: float) -> list[KeyPosition]:
    return [
        replace(
            key,
            x=key.x + dx,
            y=key.y + dy,
            rotation_x=key.rotation_x + dx,
            rotation_y=key.rotation_y + dy,
        )
        for key in keys
    ]


def _seat_thumbs(placed: dict[str, list[KeyPosition]]) -> None:
    """Move the thumb clusters under the gap between the index clusters."""
    left_index = placed.get("left_index") or []
    right_index = placed.get("right_index") or []
    left_thumb = placed.get("left_thumb") or []
    right_thumb = placed.get("right_thumb") or []
    if not (left_index and right_index and left_thumb and right_thumb):
        return

    midline = (
        max(key.x + key.width for key in left_index)
        + min(key.x for key in right_index)
    ) / 2
    left_dx = midline - THUMB_GAP / 2 - max(key.x + key.width for key in left_thumb)
    right_dx = midline + THUMB_GAP / 2 - min(key.x for key in right_thumb)

    index_bottom = max(key.y + key.height for key in left_index + right_index)
    thumb_top = min(key.y for key in left_thumb + right_thumb)
    dy = index_bottom + THUMB_DROP - thumb_top

    placed["left_thumb"] = _shift(left_thumb, left_dx, dy)
    placed["right_thumb"] = _shift(right_thumb, right_dx, dy)


def compose(
    definition: Mapping[str, Any],
    *,
    selections: Sequence[int] = (),
    detected: Sequence[int] = (),
) -> Layout:
    """The board's keys, from its fragments and the keyboard's choices among them."""
    fragments = definition.get("fragments") or {}
    placed: dict[str, list[KeyPosition]] = {}
    for index, instance in enumerate(instances(definition)):
        if is_widget_only(definition, instance):
            continue
        option = resolve(
            definition, index, instance, selections=selections, detected=detected
        )
        if option is None:
            continue
        fragment = fragments.get(option.get("fragment")) or {}
        placed[str(instance.get("id") or index)] = _place(fragment, option)

    _seat_thumbs(placed)
    keys = tuple(key for group in placed.values() for key in group)

    matrix = definition.get("matrix") or {}
    rows = int(matrix.get("rows") or (max((k.row for k in keys), default=-1) + 1))
    cols = int(matrix.get("cols") or (max((k.col for k in keys), default=-1) + 1))
    return Layout(keys=keys, rows=rows, cols=cols)
