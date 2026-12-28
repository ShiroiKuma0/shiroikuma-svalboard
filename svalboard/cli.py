# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The program's entry point: the window, or one of the terminal commands."""

from __future__ import annotations

import sys

#: Commands answered in the terminal, without Qt and without a window.
TERMINAL_COMMANDS = ("status", "base")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if len(argv) > 1 and argv[1] in TERMINAL_COMMANDS:
        from .status import main as status_main

        return status_main(argv[1:])
    from .app import main as app_main

    return app_main(argv)


if __name__ == "__main__":
    sys.exit(main())
