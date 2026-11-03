# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""One place every keycode on screen reports to when the pointer rests on it.

The board drawing, the picker's keys and every key field on the entry pages each
have a tooltip, but a tooltip has to be waited for and vanishes again. The picker
shows the same explanation as a line of text that stays; each widget that draws a
keycode tells the :func:`explainer` what is under the pointer, and the picker listens.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class Explainer(QObject):
    #: The KeycodeInfo under the pointer, or None when the pointer left it.
    hovered = pyqtSignal(object)


_INSTANCE: Explainer | None = None


def explainer() -> Explainer:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = Explainer()
    return _INSTANCE
