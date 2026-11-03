# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The row of layer buttons above the board."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMenu, QWidget

from ..theme import Theme
from .house import themed_font


#: Marks the layer the keyboard starts on.
DEFAULT_MARK = "⌂ "


class LayerButton(QLabel):
    clicked = pyqtSignal(int)
    renameRequested = pyqtSignal(int)
    defaultRequested = pyqtSignal(int)

    def __init__(self, index: int, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.index = index
        self._theme = theme
        self._active = False
        self._used = True
        self._changed = False
        self._name = ""
        self._default = False
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        theme.changed.connect(self.restyle)
        self.restyle()

    def set_state(
        self, *, active: bool, used: bool, changed: bool, name: str = "", default: bool = False
    ) -> None:
        self._active, self._used, self._changed, self._name = active, used, changed, name
        self._default = default
        self.setToolTip(
            "The layer the keyboard starts on." if default else ""
        )
        self.restyle()

    def _menu(self, position) -> None:
        menu = QMenu(self)
        rename = menu.addAction("Rename…")
        rename.triggered.connect(lambda: self.renameRequested.emit(self.index))
        make_default = menu.addAction(
            "The default layer" if self._default else "Make the default layer"
        )
        make_default.setEnabled(not self._default)
        make_default.setToolTip(
            "The keyboard starts on this layer, now and after it loses power."
        )
        make_default.triggered.connect(lambda: self.defaultRequested.emit(self.index))
        menu.exec(self.mapToGlobal(position))

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802  (Qt naming)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.index)
        super().mouseReleaseEvent(event)

    def restyle(self) -> None:
        theme = self._theme
        label = (DEFAULT_MARK if self._default else "") + (self._name or str(self.index))
        # An edited layer is marked in the strip so a pending change on a layer you
        # are not looking at is still visible.
        self.setText(f"{label} •" if self._changed else label)

        if self._active:
            colour = theme.css("layer.active")
        elif not self._used:
            colour = theme.css("layer.empty")
        else:
            colour = theme.css("layer.inactive")

        self.setFont(
            themed_font(
                str(theme["layer.label.font"]),
                int(theme["layer.label.weight"]),
                int(theme["layer.label.size"]),
            )
        )
        width = 2 if self._active else 1
        self.setStyleSheet(
            f"color: {colour};"
            f"border: {width}px solid {colour};"
            f"border-radius: 4px;"
            f"padding: 3px 10px;"
        )


class LayerStrip(QWidget):
    """Click to switch layer; right-click to rename it or make it the default."""

    layerSelected = pyqtSignal(int)
    renameRequested = pyqtSignal(int)
    defaultRequested = pyqtSignal(int)

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._buttons: list[LayerButton] = []
        self._current = 0

        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(8, 6, 8, 6)
        self._row.addStretch(1)
        theme.changed.connect(self._respace)
        self._respace()

    def _respace(self) -> None:
        self._row.setSpacing(int(self._theme["layer.spacing"]))

    def build(self, layers: int) -> None:
        for button in self._buttons:
            button.deleteLater()
        self._buttons.clear()
        while self._row.count():
            self._row.takeAt(0)

        for index in range(layers):
            button = LayerButton(index, self._theme)
            button.clicked.connect(self._on_click)
            button.renameRequested.connect(self.renameRequested)
            button.defaultRequested.connect(self.defaultRequested)
            self._buttons.append(button)
            self._row.addWidget(button)
        self._row.addStretch(1)
        self._respace()

    def _on_click(self, index: int) -> None:
        self._current = index
        self.layerSelected.emit(index)

    def current(self) -> int:
        return self._current

    def set_current(self, index: int) -> None:
        self._current = index

    def refresh(
        self,
        *,
        used: set[int],
        changed: set[int],
        names: dict[int, str] | None = None,
        default: int | None = None,
    ) -> None:
        names = names or {}
        for button in self._buttons:
            button.set_state(
                active=button.index == self._current,
                used=button.index in used,
                changed=button.index in changed,
                name=names.get(button.index, ""),
                default=button.index == default,
            )
