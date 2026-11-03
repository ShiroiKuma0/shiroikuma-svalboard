# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The board's own settings — pointing devices, auto mouse, scanning, layer colours.

Nothing here is hard-coded: the page is built from the ``menus`` block of the keyboard's
definition, so a firmware that adds a setting gets a control for it unchanged. A group
the definition shows only under a condition — the auto-mouse timings only while auto
mouse is on, say — follows the values as they are edited, before anything is written.

Edits are pending like every other change and go to the keyboard with "Write to
keyboard", in one batch followed by a single save.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ...model.entries import SettingsChanges
from ...protocol.menus import (
    CHOICE,
    COLOUR,
    DROPDOWN,
    RANGE,
    TOGGLE,
    Control,
    Group,
    colour_value,
    hue_saturation,
    parse,
)
from ..theme import Theme
from ..widgets.house import Heading, Row, Swatch


def preview_colour(value: int) -> str:
    """The layer colour as the LEDs show it at full brightness, ``#AARRGGBB``."""
    hue, saturation = hue_saturation(value)
    colour = QColor.fromHsv(round(hue * 359 / 255), saturation, 255)
    return f"#FF{colour.red():02X}{colour.green():02X}{colour.blue():02X}"


class BoardSettingsPage(QWidget):
    """One scrolling page, a subgroup per group of the definition's menus."""

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._changes: SettingsChanges | None = None
        self._groups: list[Group] = []
        self._controls: list[Control] = []
        #: Keys that some condition reads; editing one of these redraws the page.
        self._watched: set[str] = set()

        self.heading = Heading("Board settings", theme, level=0)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setContentsMargins(int(theme["row.indent"]), 0, 16, 6)

        self.body = QWidget()
        self.rows = QVBoxLayout(self.body)
        self.rows.setContentsMargins(0, 0, 0, 16)
        self.rows.setSpacing(int(theme["row.spacing"]))
        self.rows.setAlignment(Qt.AlignmentFlag.AlignTop)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.body)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.heading)
        column.addWidget(self.summary)
        column.addWidget(scroll, 1)

        theme.changed.connect(self._restyle)
        self._restyle()

    def _restyle(self) -> None:
        self.summary.setStyleSheet(f"color: {self._theme.css('row.description.colour')};")
        self.rows.setSpacing(int(self._theme["row.spacing"]))

    def bind(self, changes: SettingsChanges, menus) -> None:
        self._changes = changes
        self._groups = parse(menus)
        self._controls = [c for group in self._groups for c in group.controls()]
        self._watched = {
            condition.key
            for control in self._controls
            for condition in control.conditions
        }
        self.rebuild()

    # -- values ------------------------------------------------------------------

    def _values_by_key(self) -> dict[str, int]:
        assert self._changes is not None
        return {control.key: self._changes.get(control.slot) for control in self._controls}

    def _set(self, control: Control, value: int) -> None:
        assert self._changes is not None
        self._changes.set(control.slot, value)
        if control.key in self._watched:
            self.rebuild()

    # -- building ----------------------------------------------------------------

    def rebuild(self) -> None:
        if self._changes is None:
            return
        while (item := self.rows.takeAt(0)) is not None:
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        if not self._controls:
            self.summary.setText("This keyboard's definition describes no settings of its own.")
            return
        self.summary.setText(
            f"{len(self._controls)} settings, as the keyboard’s definition lists them, "
            f"with the touchpad’s where the firmware has them. Changes apply when "
            f"written to the keyboard."
        )
        values = self._values_by_key()
        for group in self._groups:
            self._add_group(group, values, ())

    def _add_group(
        self,
        group: Group,
        values: dict[str, int],
        trail: tuple[str, ...],
        heading_shown: bool = False,
    ) -> bool:
        """Add a group's rows; returns whether its heading is on the page.

        A titled group opens its own subgroup heading, named by its path ("Pointing
        Device — Left Pointer"). An untitled one is a condition wrapper and continues
        under the heading already shown.
        """
        if not all(condition.holds(values) for condition in group.conditions):
            return heading_shown
        if group.label:
            trail = trail + (group.label,)
            heading_shown = False
        for item in group.items:
            if isinstance(item, Control):
                if not item.visible(values):
                    continue
                if not heading_shown and trail:
                    self.rows.addWidget(Heading(" — ".join(trail), self._theme, level=1))
                    if group.description:
                        self.rows.addWidget(self._note(group.description))
                    heading_shown = True
                self.rows.addWidget(self._row(item))
            elif item.label:
                self._add_group(item, values, trail)
            else:
                heading_shown = self._add_group(item, values, trail, heading_shown)
        return heading_shown

    def _row(self, control: Control) -> QWidget:
        assert self._changes is not None
        value = self._changes.get(control.slot)
        row = Row(control.label, self._theme, level=2, description=control.description)

        if control.kind == TOGGLE:
            box = QCheckBox()
            box.setChecked(bool(value))
            box.toggled.connect(lambda checked, c=control: self._set(c, int(checked)))
            row.add_control(box)
        elif control.kind == DROPDOWN:
            combo = QComboBox()
            combo.addItems([str(option) for option in control.options])
            combo.setCurrentIndex(max(0, min(value, combo.count() - 1)))
            combo.currentIndexChanged.connect(lambda index, c=control: self._set(c, index))
            row.add_control(combo)
        elif control.kind == RANGE:
            spin = QSpinBox()
            spin.setRange(control.minimum, control.maximum)
            spin.setSingleStep(control.step)
            spin.setValue(value)
            spin.setFixedWidth(120)
            spin.valueChanged.connect(lambda number, c=control: self._set(c, number))
            row.add_control(spin)
        elif control.kind == COLOUR:
            self._colour_controls(row, control, value)
        elif control.kind == CHOICE:
            row.add_control(self._choice_box(control, value))

        if self._changes.is_changed(control.slot):
            row.title.setStyleSheet(f"color: {self._theme.css('state.changed')};")
        return row

    def _note(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setContentsMargins(int(self._theme["row.indent"]), 0, 16, 4)
        label.setStyleSheet(f"color: {self._theme.css('row.description.colour')};")
        return label

    def _choice_box(self, control: Control, value: int) -> QComboBox:
        """A list of values. A value the list lacks — the firmware's own scroll
        distance, read back in mm — selects the “own” entry (value 0), naming the
        distance, or failing that is shown as it is."""
        choices = control.choices()
        combo = QComboBox()
        values = [number for number, _label in choices]
        for number, label in choices:
            if number == 0 and value not in values:
                label = f"{label} ({value / 100:g} mm)"
            combo.addItem(label, number)
        if value in values:
            current = values.index(value)
        elif 0 in values:
            current = values.index(0)
        else:
            combo.addItem(f"{value} (as stored)", value)
            current = combo.count() - 1
        combo.setCurrentIndex(current)
        combo.currentIndexChanged.connect(
            lambda index, c=control, box=combo: self._set(c, int(box.itemData(index)))
        )
        return combo

    def _colour_controls(self, row: Row, control: Control, value: int) -> None:
        """A swatch, then hue and saturation sliders — what the board stores."""
        hue, saturation = hue_saturation(value)
        swatch = Swatch(self._theme, preview_colour(value), size=32)
        swatch.setCursor(Qt.CursorShape.ArrowCursor)
        row.add_control(swatch)

        sliders: dict[str, QSlider] = {}
        for name, start in (("Hue", hue), ("Saturation", saturation)):
            box = QHBoxLayout()
            box.setSpacing(6)
            caption = QLabel(name)
            caption.setStyleSheet(f"color: {self._theme.css('row.description.colour')};")
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 255)
            slider.setSingleStep(1)
            slider.setValue(start)
            slider.setMinimumWidth(140)
            readout = QLabel(str(start))
            readout.setMinimumWidth(36)
            readout.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            slider.valueChanged.connect(lambda number, label=readout: label.setText(str(number)))
            sliders[name] = slider
            holder = QWidget()
            holder.setLayout(box)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(caption)
            box.addWidget(slider, 1)
            box.addWidget(readout)
            row.add_control(holder, 1)

        def changed(_number: int, c=control) -> None:
            new = colour_value(sliders["Hue"].value(), sliders["Saturation"].value())
            swatch.set_colour(preview_colour(new))
            self._set(c, new)

        for slider in sliders.values():
            slider.valueChanged.connect(changed)
