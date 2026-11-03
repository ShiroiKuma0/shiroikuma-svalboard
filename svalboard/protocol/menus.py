# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The menu format is the one Svalboard QMK's definition carries (the ``menus`` block of
# keyboards/svalboard/keymaps/sval/sval.json), whose values are VIA custom values handled
# in keyboards/svalboard/svalboard.c of github.com/svalboard/qmk (GPL-2.0-or-later). The
# widths below are read from that handler. They are interface facts.
"""The board's own settings, as its definition describes them.

The definition carries a ``menus`` tree: groups with a ``label`` and ``content``, and
leaves that are controls —

    {"label": "DPI", "type": "dropdown", "options": [...], "content": [key, 0, 0]}

``content`` names the value (``key``), the VIA channel and the value id. A group may
carry ``showIf``, a condition such as ``{id_automouse_enable} == 1`` over other values,
and is shown only while it holds.

How many bytes a value occupies is not in the menu. It follows from the control: a
toggle or a dropdown is one byte, a colour is two (hue, saturation), and a range is two
little-endian bytes when its maximum does not fit in one.

Building the page from this rather than from a hard-coded list is what lets a firmware
that adds a setting get a control for it with no change here.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

TOGGLE = "toggle"
DROPDOWN = "dropdown"
RANGE = "range"
COLOUR = "color"
#: Ours, not the definition's: a value picked from a list of ``[value, label]`` pairs,
#: stored as the value itself (a dropdown stores the option's index). Used for the
#: touchpad settings, which the firmware takes in milliseconds and hundredths of a mm.
CHOICE = "choice"

KINDS = (TOGGLE, DROPDOWN, RANGE, COLOUR, CHOICE)


@dataclass(frozen=True)
class Condition:
    """``{key} == value`` (or ``!=``, ``>``, ``<``, ``>=``, ``<=``)."""

    key: str
    operator: str
    value: int

    def holds(self, values: Mapping[str, int]) -> bool:
        current = values.get(self.key, 0)
        return {
            "==": current == self.value,
            "!=": current != self.value,
            ">": current > self.value,
            "<": current < self.value,
            ">=": current >= self.value,
            "<=": current <= self.value,
        }[self.operator]


_CONDITION = re.compile(r"^\s*\{(\w+)\}\s*(==|!=|>=|<=|>|<)\s*(-?\d+)\s*$")


def parse_condition(text: str) -> Condition | None:
    match = _CONDITION.match(text or "")
    if match is None:
        return None
    return Condition(match.group(1), match.group(2), int(match.group(3)))


@dataclass(frozen=True)
class Control:
    """One setting."""

    label: str
    kind: str
    key: str
    channel: int
    value_id: int
    options: tuple = ()
    #: Group labels from the top of the tree down to this control.
    path: tuple[str, ...] = ()
    #: Every condition on the way down; the control shows when all of them hold.
    conditions: tuple[Condition, ...] = ()
    #: What the setting does; the definition carries none, our own entries do.
    description: str = ""
    #: Bytes the value takes when the menu says so; 0 means work it out.
    explicit_width: int = 0

    @property
    def slot(self) -> int:
        """A key unique across channels: the same value id means different settings on
        different channels (id 1 is left scroll mode on channel 0, brightness on 2)."""
        return (self.channel << 8) | self.value_id

    @property
    def width(self) -> int:
        if self.explicit_width:
            return self.explicit_width
        if self.kind == COLOUR:
            return 2
        if self.kind == RANGE and self.maximum > 0xFF:
            return 2
        return 1

    @property
    def minimum(self) -> int:
        if self.kind == RANGE and self.options:
            return int(self.options[0])
        return 0

    @property
    def maximum(self) -> int:
        if self.kind == RANGE and len(self.options) > 1:
            return int(self.options[1])
        if self.kind == DROPDOWN:
            return max(0, len(self.options) - 1)
        if self.kind == COLOUR:
            return 0xFFFF
        if self.kind == CHOICE:
            return max((int(option[0]) for option in self.options), default=0)
        return 1

    def choices(self) -> list[tuple[int, str]]:
        """A choice control's ``(value, label)`` pairs."""
        return [(int(option[0]), str(option[1])) for option in self.options]

    @property
    def step(self) -> int:
        if self.kind == RANGE and len(self.options) > 2:
            return max(1, int(self.options[2]))
        return 1

    def visible(self, values: Mapping[str, int]) -> bool:
        return all(condition.holds(values) for condition in self.conditions)

    def decode(self, data: bytes) -> int:
        """The value as one integer; a colour is hue + saturation × 256."""
        return int.from_bytes(data[: self.width], "little")

    def encode(self, value: int) -> bytes:
        return int(value).to_bytes(self.width, "little", signed=False)


def hue_saturation(value: int) -> tuple[int, int]:
    return value & 0xFF, (value >> 8) & 0xFF


def colour_value(hue: int, saturation: int) -> int:
    return (hue & 0xFF) | ((saturation & 0xFF) << 8)


@dataclass
class Group:
    """A titled group of controls and subgroups, in definition order."""

    label: str
    conditions: tuple[Condition, ...] = ()
    items: list[Group | Control] = field(default_factory=list)
    description: str = ""

    def controls(self) -> Iterator[Control]:
        for item in self.items:
            if isinstance(item, Control):
                yield item
            else:
                yield from item.controls()


def parse(menus: Any) -> list[Group]:
    """The definition's ``menus`` as groups; anything malformed is skipped."""
    top: list[Group] = []
    for entry in menus or []:
        if isinstance(entry, dict):
            group = _group(entry, (), ())
            if group is not None:
                top.append(group)
    return top


def _group(entry: dict, path: tuple[str, ...], conditions: tuple[Condition, ...]) -> Group | None:
    label = str(entry.get("label") or "")
    condition = parse_condition(str(entry.get("showIf") or ""))
    here = conditions + ((condition,) if condition else ())
    group = Group(label, here, description=str(entry.get("description") or ""))
    trail = path + ((label,) if label else ())
    for item in entry.get("content") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") in KINDS:
            control = _control(item, trail, here)
            if control is not None:
                group.items.append(control)
        elif isinstance(item.get("content"), list):
            child = _group(item, trail, here)
            if child is not None:
                group.items.append(child)
    return group


def _control(item: dict, path: tuple[str, ...], conditions: tuple[Condition, ...]) -> Control | None:
    content = item.get("content")
    if not isinstance(content, list) or len(content) < 3:
        return None
    try:
        key, channel, value_id = str(content[0]), int(content[1]), int(content[2])
    except (TypeError, ValueError):
        return None
    condition = parse_condition(str(item.get("showIf") or ""))
    return Control(
        label=str(item.get("label") or key),
        kind=str(item["type"]),
        key=key,
        channel=channel,
        value_id=value_id,
        options=tuple(item.get("options") or ()),
        path=path,
        conditions=conditions + ((condition,) if condition else ()),
        description=str(item.get("description") or ""),
        explicit_width=int(item.get("width") or 0),
    )


def controls(menus: Any) -> list[Control]:
    """Every control in the tree, in definition order."""
    return [control for group in parse(menus) for control in group.controls()]
