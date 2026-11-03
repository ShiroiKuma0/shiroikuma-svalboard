# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Catching the status the keyboard types.

Svalboard QMK's Output Status key does not print to the debug console as Vial firmware
did: it *types* its report, as keystrokes, into whatever window has the focus. So the
way to read it is to give it somewhere harmless to type — this box, focused and modal —
and to read the text back once the typing stops.

The keyboard types US key positions. On a computer set to another layout, digits and
punctuation can come out as other characters; the box shows what arrived either way,
so a garbled report is visible as such rather than silently misread.
"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QDialog,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..theme import Theme
from .house import button_row

#: The report is typed a line at a time; this long without a keystroke ends it.
QUIET_MS = 1500

#: Give up waiting for the first keystroke after this long.
WAIT_MS = 20000


class StatusCapture(QDialog):
    """A focused box the keyboard types its status into."""

    def __init__(self, theme: Theme, where: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Read the keyboard's status")
        self.setModal(True)
        self.resize(720, 360)

        prompt = QLabel(
            f"Press the Output Status key now — {where}. The keyboard types its "
            f"report into the box below; this closes by itself when it stops."
        )
        prompt.setWordWrap(True)

        self.box = QPlainTextEdit()
        self.box.setPlaceholderText("Waiting for the keyboard to type…")
        self.box.textChanged.connect(self._typed)

        self.note = QLabel("")
        self.note.setStyleSheet(f"color: {theme.css('row.description.colour')};")

        column = QVBoxLayout(self)
        column.setSpacing(8)
        column.addWidget(prompt)
        column.addWidget(self.box, 1)
        column.addWidget(self.note)
        buttons = button_row(theme, ("Cancel", self.reject), [("Done", self.accept)])
        # The report ends its lines with Enter; no button may take that as "default".
        for button in buttons.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        column.addWidget(buttons)

        self._quiet = QTimer(self)
        self._quiet.setSingleShot(True)
        self._quiet.timeout.connect(self.accept)
        self._waiting = QTimer(self)
        self._waiting.setSingleShot(True)
        self._waiting.timeout.connect(self._gave_up)
        self._waiting.start(WAIT_MS)

    def showEvent(self, event) -> None:  # noqa: N802  (Qt naming)
        super().showEvent(event)
        self.box.setFocus(Qt.FocusReason.OtherFocusReason)

    def _typed(self) -> None:
        self._waiting.stop()
        self.note.setText("Receiving…")
        self._quiet.start(QUIET_MS)

    def _gave_up(self) -> None:
        self.note.setText(
            "Nothing has arrived yet. Press the key, or close this with Cancel."
        )

    def lines(self) -> list[str]:
        return [line for line in self.box.toPlainText().splitlines() if line.strip()]
