# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The Svalboard panel: its own keycodes and its live state.

* The ``SV_*`` keycodes are ordinary bindable keys, and the panel says where each one
  is currently bound so a setting can be found rather than hunted for.
* The stored settings — DPI, scroll mode, auto mouse, layer colours — live on the
  Board settings page. What the firmware is doing right now is what its
  ``SV_OUTPUT_STATUS`` key reports, which it types as keystrokes; reading that is here.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QLabel,
    QLineEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ...protocol.keycodes import KeycodeSet
from ..theme import Theme
from ..widgets.house import Heading, PillButton, Row

#: Cluster and direction names, so a binding can be described the way the keyboard is
#: physically laid out rather than as a matrix position. The cluster names are replaced
#: by the ones the keyboard's own definition gives (``left_index`` → "left index")
#: once it is connected.
CLUSTERS = {0: "left thumb", 5: "right thumb"}
DIRECTIONS = ("south", "east", "centre", "north", "west", "super-south")


def set_cluster_names(names: dict[int, str]) -> None:
    CLUSTERS.clear()
    CLUSTERS.update(names)


def describe_position(layer: int, row: int, col: int) -> str:
    cluster = CLUSTERS.get(row, f"cluster {row}")
    direction = DIRECTIONS[col] if col < len(DIRECTIONS) else str(col)
    return f"layer {layer}, {cluster} {direction}"


@dataclass
class Position:
    """One place a cluster or pointing module sits, as the Clusters section shows it."""

    index: int
    title: str
    #: Each option's description, in the definition's order.
    options: list[str] = field(default_factory=list)
    chosen: int = 0
    #: A pointing-module position: shown, not chosen — the keyboard detects it.
    detected_only: bool = False
    detected: str = ""


@dataclass
class Hardware:
    name: str = ""
    name_max: int = 0
    serial: str = ""
    firmware: str = ""
    positions: list[Position] = field(default_factory=list)
    #: What each half's pointing connector has (a PointingReport), if known.
    pointing: object | None = None
    #: Whether the firmware can report it at all.
    pointing_supported: bool = False


#: Cluster presets, as Svalboard names them: every finger 5-key, every finger 6-key,
#: and "Fang" — 6-key on the index and pinky fingers only.
PRESETS = (
    ("Default", "Every finger cluster 5-key."),
    ("6-key", "Every finger cluster 6-key, with its double-south key."),
    ("Fang", "6-key on the index and pinky fingers, 5-key on the others."),
)


class SvalboardPage(QWidget):
    """Svalboard keycodes, layer colours and live status."""

    statusRequested = pyqtSignal()
    nameSaveRequested = pyqtSignal(str)
    restartRequested = pyqtSignal()
    firmwareRequested = pyqtSignal()
    pointingRefreshRequested = pyqtSignal()
    clusterChosen = pyqtSignal(int, int)  # (position index, option index)
    presetRequested = pyqtSignal(str)

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._keycodes: KeycodeSet | None = None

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
        column.addWidget(Heading("Svalboard", theme, level=0))
        column.addWidget(scroll, 1)

        self._status_label: QLabel | None = None

    def bind(
        self,
        keycodes: KeycodeSet,
        *,
        custom_names: list[str],
        bindings: dict[str, list[tuple[int, int, int]]],
        has_extension: bool,
        console_available: bool,
        hardware: Hardware | None = None,
    ) -> None:
        self._keycodes = keycodes
        while (item := self.rows.takeAt(0)) is not None:
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        self._pointing_box = None
        if hardware is not None:
            self._add_board(hardware)
            self._add_pointing(hardware)
            self._add_clusters(hardware)
        self._add_status(console_available)
        self._add_colours(has_extension)
        self._add_keycodes(custom_names, bindings)

    # -- sections ----------------------------------------------------------------

    def _note(self, text: str, *, warning: bool = False) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setContentsMargins(int(self._theme["row.indent"]), 0, 16, 4)
        colour = "window.warning" if warning else "row.description.colour"
        label.setStyleSheet(f"color: {self._theme.css(colour)};")
        return label

    def _add_board(self, hardware: Hardware) -> None:
        self.rows.addWidget(Heading("Board", self._theme, level=1))

        if hardware.name_max:
            row = Row(
                "Name",
                self._theme,
                level=2,
                description=(
                    "What the computer calls the keyboard. Kept on the keyboard, apart "
                    "from its settings, so firmware updates keep it; the computer sees "
                    f"a new name after a restart. Up to {hardware.name_max} bytes; "
                    "empty for the firmware's own name."
                ),
            )
            edit = QLineEdit(hardware.name)
            edit.setPlaceholderText("Svalboard")
            edit.setFixedWidth(220)
            save = PillButton("Save", self._theme)
            save.clicked.connect(lambda: self.nameSaveRequested.emit(edit.text().strip()))
            row.add_control(edit)
            row.add_control(save)
            self.rows.addWidget(row)

        if hardware.serial:
            row = Row("Serial", self._theme, level=2)
            text = QLabel(hardware.serial)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row.add_control(text)
            self.rows.addWidget(row)

        self.firmware_row = Row(
            "Firmware",
            self._theme,
            level=2,
            description=(
                f"{hardware.firmware or 'Version unknown'}. Svalboard QMK, from "
                "github.com/svalboard/qmk. Updating installs a release on both halves "
                "over USB and keeps every setting."
            ),
        )
        update = PillButton("Update…", self._theme)
        update.clicked.connect(self.firmwareRequested)
        self.firmware_row.add_control(update)
        self.rows.addWidget(self.firmware_row)

        row = Row(
            "Restart the keyboard",
            self._theme,
            level=2,
            description="It disconnects for a few seconds and this reconnects.",
        )
        restart = PillButton("Restart", self._theme)
        restart.clicked.connect(self.restartRequested)
        row.add_control(restart)
        self.rows.addWidget(row)

    def show_firmware_news(self, text: str) -> None:
        """Say on the Firmware row that a newer release exists."""
        row = getattr(self, "firmware_row", None)
        if row is None:
            return
        try:
            row.title.setText(f"Firmware — {text}" if text else "Firmware")
        except RuntimeError:
            pass  # the page was rebuilt meanwhile

    def _add_clusters(self, hardware: Hardware) -> None:
        if not hardware.positions:
            return
        self.rows.addWidget(Heading("Clusters", self._theme, level=1))
        self.rows.addWidget(
            self._note(
                "Which clusters are fitted, so the board is drawn as it is built. This "
                "changes the drawing, not the wiring; the keyboard stores it, and a "
                "change is saved at once. A 6-key cluster adds the double-south key."
            )
        )
        row = Row("Preset", self._theme, level=2)
        for name, description in PRESETS:
            button = PillButton(name, self._theme)
            button.setToolTip(description)
            button.clicked.connect(lambda _c=False, n=name: self.presetRequested.emit(n))
            row.add_control(button)
        self.rows.addWidget(row)

        for position in hardware.positions:
            if position.detected_only and hardware.pointing_supported:
                continue  # the Pointing modules section says it better
            if position.detected_only:
                row = Row(
                    position.title,
                    self._theme,
                    level=2,
                    description="Detected by the keyboard.",
                )
                row.add_control(QLabel(position.detected or "Not detected yet"))
            else:
                row = Row(position.title, self._theme, level=2)
                combo = QComboBox()
                combo.addItems(position.options)
                combo.setCurrentIndex(max(0, min(position.chosen, combo.count() - 1)))
                combo.currentIndexChanged.connect(
                    lambda option, p=position.index: self.clusterChosen.emit(p, option)
                )
                row.add_control(combo)
            self.rows.addWidget(row)

    def _add_pointing(self, hardware: Hardware) -> None:
        if not hardware.pointing_supported:
            return
        self.rows.addWidget(Heading("Pointing modules", self._theme, level=1))
        self.rows.addWidget(
            self._note(
                "What each half finds on its pointing connector — a trackball, a "
                "touchpad or a TrackPoint — as the keyboard reports it. The touchpad’s "
                "settings are on the Board settings page."
            )
        )
        self._pointing_box = QWidget()
        box = QVBoxLayout(self._pointing_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(int(self._theme["row.spacing"]))
        self.rows.addWidget(self._pointing_box)
        self.show_pointing(hardware.pointing)

    def show_pointing(self, report, *, error: str = "") -> None:
        """Fill the Pointing modules section from a fresh report."""
        holder = getattr(self, "_pointing_box", None)
        if holder is None:
            return
        try:
            box = holder.layout()
        except RuntimeError:
            return  # the page was rebuilt meanwhile
        while (item := box.takeAt(0)) is not None:
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

        if error:
            box.addWidget(self._note(error, warning=True))
        elif report is None:
            box.addWidget(self._note("The keyboard has nothing to report yet."))
        else:
            for side, half in report.by_side():
                usb = " (USB)" if half.usb else ""
                row = Row(f"{side} half{usb}", self._theme, level=2,
                          description=half.describe())
                box.addWidget(row)
                advice = half.advice()
                if advice:
                    box.addWidget(self._note(advice, warning=True))

        row = Row(
            "Check again",
            self._theme,
            level=2,
            description=(
                "Read the report again — after replugging the keyboard, say. A half "
                "keeps searching for 30 seconds after it starts."
            ),
        )
        again = PillButton("Look again", self._theme)
        again.clicked.connect(self.pointingRefreshRequested)
        row.add_control(again)
        box.addWidget(row)

    def _add_status(self, console_available: bool) -> None:
        self.rows.addWidget(Heading("Live state", self._theme, level=1))
        self.rows.addWidget(
            self._note(
                "The stored pointer settings are on the Board settings page. What "
                "the firmware is doing right now — boost, the live mouse layer, scan "
                "timing — is what its Output Status key reports. The keyboard types "
                "that report, so reading it opens a box for it to type into."
            )
        )
        if not console_available:
            self.rows.addWidget(
                self._note("No console interface on this keyboard.", warning=True)
            )
            return

        row = Row("Read the current state", self._theme, level=2,
                  description="Opens a box and asks you to press the Output Status key.")
        button = PillButton("Read", self._theme)
        button.clicked.connect(self.statusRequested)
        row.add_control(button)
        self.rows.addWidget(row)

        self._status_label = self._note("Not read yet.")
        self.rows.addWidget(self._status_label)

    def _add_colours(self, has_extension: bool) -> None:
        self.rows.addWidget(Heading("Layer colours", self._theme, level=1))
        self.rows.addWidget(
            self._note(
                "Set on the Board settings page, with the other settings the "
                "keyboard stores."
                if has_extension
                else "This firmware does not answer the Svalboard protocol, so layer "
                "colours cannot be read or set.",
                warning=not has_extension,
            )
        )

    def _add_keycodes(
        self, custom_names: list[str], bindings: dict[str, list[tuple[int, int, int]]]
    ) -> None:
        assert self._keycodes is not None
        self.rows.addWidget(Heading("Svalboard keys", self._theme, level=1))
        self.rows.addWidget(
            self._note(
                "These are ordinary keycodes: bind them from the picker like any "
                "other. Where each is already bound is shown beside it."
            )
        )
        for name in custom_names:
            try:
                info = self._keycodes.info(self._keycodes.parse(name))
            except ValueError:
                continue
            where = bindings.get(name) or []
            if where:
                description = "; ".join(
                    describe_position(*position) for position in where[:3]
                )
                if len(where) > 3:
                    description += f"; and {len(where) - 3} more"
            else:
                description = "not bound anywhere"
            # The title stays short; the explanation wraps underneath.
            title = " ".join(info.label.split()) or info.name
            explanation = info.tooltip if info.tooltip != info.name else ""
            row = Row(
                title,
                self._theme,
                level=2,
                description=(
                    f"{explanation}\n" if explanation else ""
                ) + f"{info.name} — {description}",
            )
            self.rows.addWidget(row)

    # -- status ------------------------------------------------------------------

    def show_status(self, text: str, *, warning: bool = False) -> None:
        if self._status_label is None:
            return
        self._status_label.setText(text)
        colour = "window.warning" if warning else "window.text"
        self._status_label.setStyleSheet(f"color: {self._theme.css(colour)};")
