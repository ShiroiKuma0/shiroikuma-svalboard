# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Checking for new Svalboard firmware and installing it on both halves.

The dialog lists Svalboard QMK's releases from GitHub (or takes a pair UF2 from disk),
shows the release notes, and installs over USB with the board's own updater. All
network and keyboard I/O runs on a worker thread; the dialog only shows what it
reports. While it runs, nothing else in the program talks to the keyboard: the dialog
is modal.

What the person sees, in order: the check against both halves, the key chord to
approve (the board's LED blinks blue), the transfer to the other half, then to this
one, and the restart. Cancel works until the first half starts writing.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtGui import QPalette, QTextCursor
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ...hid.transport import TransportError
from ...protocol import releases as rel
from ...protocol.firmware import Firmware, FirmwareFileError, read_pair_uf2
from ...protocol.updater import Cancelled, UpdateError, Updater, confirm_after_restart, run
from ..theme import Theme
from .house import PillButton

#: How long the board may take to come back after the commit.
RETURN_WAIT = 45.0

INTRO = (
    "The keyboard installs firmware itself, on both halves, over this USB cable — no "
    "BOOTSEL mode, no dragging files. Your keymap, macros and settings are kept. Before "
    "anything is erased the keyboard asks you to confirm with a key chord, so nothing "
    "can be installed without your hands on it. It takes about a minute; keep both "
    "halves connected until it says it is done."
)


class Job(QThread):
    """Runs one callable off the GUI thread; ``reported`` relays what it reports."""

    reported = pyqtSignal(str, dict)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, work: Callable[[Callable[..., None]], object], parent=None) -> None:
        super().__init__(parent)
        self._work = work

    def run(self) -> None:  # noqa: D102  (QThread)
        try:
            result = self._work(lambda kind, **data: self.reported.emit(kind, data))
        except Cancelled as exc:
            self.failed.emit(str(exc))
        except (UpdateError, FirmwareFileError) as exc:
            self.failed.emit(str(exc))
        except (TransportError, OSError) as exc:
            self.failed.emit(f"{exc}")
        except Exception as exc:  # noqa: BLE001 — anything else is still shown, not lost
            self.failed.emit(f"Unexpected error: {exc!r}")
        else:
            self.succeeded.emit(result)


class FirmwareDialog(QDialog):
    """Look up releases, choose one (or a file), and install it."""

    def __init__(
        self,
        theme: Theme,
        keyboard,
        installed: str,
        reopen: Callable[[], object],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Update the firmware")
        self.setModal(True)
        self.resize(760, 680)
        self._theme = theme
        self._keyboard = keyboard
        self._installed = installed
        self._reopen = reopen
        self._releases: list[rel.Release] = []
        self._file: Firmware | None = None
        self._job: Job | None = None
        self._cancel = threading.Event()
        #: True once the board took a commit: the program must reconnect.
        self.restarted = False
        self._busy = False

        dim = f"color: {theme.css('row.description.colour')};"

        intro = QLabel(INTRO)
        intro.setWordWrap(True)

        self.installed_label = QLabel(f"Installed: {installed or 'unknown'}.")
        self.verdict = QLabel("Looking up releases on GitHub…")
        self.verdict.setWordWrap(True)

        self.release_box = QComboBox()
        self.release_box.currentIndexChanged.connect(self._release_chosen)
        self.test_builds = QCheckBox("Show test builds")
        self.test_builds.setToolTip(
            "Releases tagged x… are test builds, published before the stable v… release "
            "of the same number. They may be unfinished."
        )
        self.test_builds.toggled.connect(self._fill_releases)
        self.file_button = PillButton("Choose a file…", theme, compact=True)
        self.file_button.clicked.connect(self._choose_file)
        self.file_button.setAutoDefault(False)

        source = QHBoxLayout()
        source.addWidget(QLabel("Release"))
        source.addWidget(self.release_box, 1)
        source.addWidget(self.test_builds)
        source.addWidget(self.file_button)

        self.keymap_box = QComboBox()
        for key, meaning in rel.KEYMAPS.items():
            self.keymap_box.addItem(f"{meaning} ({key})", key)
        self.keymap_box.setToolTip(
            "Which keymap the firmware file carries. It is only what a settings reset "
            "returns to; an update keeps the keymap you have."
        )
        keymap = QHBoxLayout()
        keymap.addWidget(QLabel("Defaults"))
        keymap.addWidget(self.keymap_box, 1)

        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.notes.setStyleSheet(
            f"QTextBrowser {{ background: {theme.css('window.background')};"
            f" color: {theme.css('window.text')};"
            f" border: 1.5px solid {theme.css('window.text')}; border-radius: 4px; }}"
        )
        palette = self.notes.palette()
        palette.setColor(QPalette.ColorRole.Link, theme.colour("window.text"))
        palette.setColor(QPalette.ColorRole.LinkVisited, theme.colour("window.dim"))
        self.notes.setPalette(palette)
        self.notes.document().setDefaultStyleSheet(
            f"a {{ color: {theme.css('window.text')}; }}"
        )

        self.step = QLabel("")
        self.step.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.chord = QLabel("")
        self.chord.setWordWrap(True)
        self.chord.setVisible(False)
        self.chord.setTextFormat(Qt.TextFormat.RichText)
        self.chord.setStyleSheet(
            f"border: 2px solid {theme.css('window.text')};"
            "border-radius: 10px; padding: 10px;"
        )

        self.close_button = PillButton("Close", theme)
        self.close_button.clicked.connect(self._close_or_cancel)
        self.install_button = PillButton("Install", theme)
        self.install_button.setEnabled(False)
        self.install_button.clicked.connect(self._install)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 14, 0, 0)
        buttons.addWidget(self.close_button)
        buttons.addStretch(1)
        buttons.addWidget(self.install_button)
        for button in (self.close_button, self.install_button):
            button.setAutoDefault(False)
            button.setDefault(False)

        column = QVBoxLayout(self)
        column.setSpacing(8)
        column.addWidget(intro)
        column.addWidget(self.installed_label)
        column.addLayout(source)
        column.addLayout(keymap)
        column.addWidget(self.verdict)
        column.addWidget(self.notes, 1)
        column.addWidget(self.chord)
        column.addWidget(self.step)
        column.addWidget(self.progress)
        column.addLayout(buttons)
        for label in (self.installed_label, self.step):
            label.setStyleSheet(dim)

        self.release_box.setFocus()
        self._start(lambda report: rel.fetch_releases(), self._releases_fetched, self._releases_failed)

    # -- jobs ----------------------------------------------------------------------

    def _start(self, work, done, failed, event=None) -> None:
        job = Job(work, self)
        job.succeeded.connect(done)
        job.failed.connect(failed)
        if event is not None:
            job.reported.connect(event)
        job.finished.connect(job.deleteLater)
        self._job = job
        job.start()

    # -- choosing ------------------------------------------------------------------

    def _releases_fetched(self, found: list) -> None:
        self._releases = found
        self._fill_releases()

    def _releases_failed(self, why: str) -> None:
        self.verdict.setText(
            f"GitHub cannot be reached ({why}). A firmware file downloaded earlier can "
            "still be installed with “Choose a file…”."
        )
        self._set_notes(f"Releases: [{rel.RELEASES_PAGE}]({rel.RELEASES_PAGE})")

    def _fill_releases(self) -> None:
        self.release_box.blockSignals(True)
        self.release_box.clear()
        shown = [
            r for r in self._releases
            if r.pair_asset() is not None and (self.test_builds.isChecked() or not r.prerelease)
        ]
        for release in shown:
            text = f"{release.tag} — {release.published}"
            if release.prerelease:
                text += " (test build)"
            if release.tag == self._installed:
                text += " (installed)"
            self.release_box.addItem(text, release)
        if self._file is not None:
            self.release_box.addItem(f"File: {Path(self._file.source).name} ({self._file.version})", self._file)
        best = rel.latest(self._releases, test_builds=self.test_builds.isChecked())
        index = next((i for i in range(self.release_box.count()) if self.release_box.itemData(i) is best), 0)
        self.release_box.blockSignals(False)
        if self.release_box.count():
            self.release_box.setCurrentIndex(index)
            self._release_chosen(index)
        best_text = best.tag if best else "none"
        if best is None:
            self.verdict.setText("No release with a two-half firmware file was found.")
        elif self._installed and rel.is_newer(best.tag, self._installed):
            self.verdict.setText(f"{best_text} is newer than the installed {self._installed}.")
        elif self._installed:
            self.verdict.setText(f"{self._installed} is the newest release. Nothing to update.")

    def _selected(self):
        return self.release_box.currentData()

    def _release_chosen(self, _index: int) -> None:
        chosen = self._selected()
        if isinstance(chosen, rel.Release):
            self.keymap_box.setEnabled(True)
            notes = chosen.notes or "No release notes."
            self._set_notes(f"# {chosen.name}\n\n{notes}\n\n[The release on GitHub]({chosen.page})")
            if chosen.tag == self._installed:
                self.install_button.setText("Reinstall")
            else:
                self.install_button.setText(f"Install {chosen.tag}")
            self.install_button.setEnabled(not self._busy)
        elif isinstance(chosen, Firmware):
            self.keymap_box.setEnabled(False)
            self._set_notes(
                f"# {Path(chosen.source).name}\n\nVersion **{chosen.version}** (release "
                f"number {chosen.fw_version}), keymap **{chosen.keymap}**, "
                f"{len(chosen.image):,} bytes for both halves."
            )
            self.install_button.setText(f"Install {chosen.version}")
            self.install_button.setEnabled(not self._busy)
        else:
            self.install_button.setEnabled(False)

    def _set_notes(self, markdown: str) -> None:
        """Release notes in the house colours: Qt's Markdown import paints links in
        the application's blue whatever the widget's palette says."""
        self.notes.setMarkdown(markdown)
        link = self._theme.colour("window.text")
        cursor = QTextCursor(self.notes.document())
        block = self.notes.document().begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.charFormat().isAnchor():
                    fmt = fragment.charFormat()
                    fmt.setForeground(link)
                    fmt.setFontUnderline(True)
                    cursor.setPosition(fragment.position())
                    cursor.setPosition(fragment.position() + fragment.length(), QTextCursor.MoveMode.KeepAnchor)
                    cursor.setCharFormat(fmt)
                it += 1
            block = block.next()

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose a firmware file", str(Path.home()), "Svalboard firmware (*.uf2)"
        )
        if not path:
            return
        try:
            firmware = read_pair_uf2(Path(path).read_bytes(), source=path)
        except FirmwareFileError as exc:
            QMessageBox.warning(self, "This file cannot be installed", str(exc))
            return
        except OSError as exc:
            QMessageBox.warning(self, "The file cannot be read", str(exc))
            return
        self._file = firmware
        self._fill_releases()
        self.release_box.setCurrentIndex(self.release_box.count() - 1)

    # -- installing ----------------------------------------------------------------

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (self.release_box, self.test_builds, self.file_button, self.keymap_box):
            widget.setEnabled(not busy)
        self.install_button.setEnabled(not busy)
        self.close_button.setText("Cancel" if busy else "Close")

    def _install(self) -> None:
        chosen = self._selected()
        keymap = self.keymap_box.currentData()
        keyboard = self._keyboard

        def prepare(report):
            if isinstance(chosen, rel.Release):
                asset = chosen.pair_asset(keymap)
                if asset is None:
                    raise OSError(f"{chosen.tag} has no {keymap} firmware file.")
                report("step", text=f"Downloading {asset.name}")
                firmware = read_pair_uf2(rel.download(chosen, asset), source=asset.name)
            else:
                firmware = chosen
            report("step", text="Checking the firmware against both halves")
            return Updater(keyboard.session).plan(firmware)

        self._set_busy(True)
        self.progress.setVisible(False)
        self._start(prepare, self._planned, self._failed, self._event)

    def _planned(self, plan) -> None:
        fw = plan.firmware
        halves = (
            f"left release {plan.usb.fw_version if plan.usb.hand == 0 else plan.other.fw_version}, "
            f"right release {plan.usb.fw_version if plan.usb.hand == 1 else plan.other.fw_version}"
        )
        text = (
            f"Install {fw.version} (release {fw.fw_version}) on both halves? They run "
            f"{halves} now.\n\nYou will be asked to hold {plan.chord_keys} for one "
            "second to approve it"
            + (" — once, for both halves." if plan.one_chord else ", once for each half.")
        )
        if plan.warnings:
            text += "\n\nWarning: " + " ".join(plan.warnings)
        box = QMessageBox(self)
        box.setWindowTitle("Install the firmware?")
        box.setText(f"Install {fw.version}?")
        box.setInformativeText(text)
        box.setIcon(QMessageBox.Icon.Warning if plan.warnings else QMessageBox.Icon.Question)
        yes = box.addButton("Install", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not yes:
            self._set_busy(False)
            self.step.setText("Nothing was sent to the keyboard.")
            return

        self._cancel.clear()
        keyboard = self._keyboard
        reopen = self._reopen

        def install(report):
            run(keyboard.session, plan, report, self._cancel)
            report("restarting")
            keyboard.close()
            deadline = time.monotonic() + RETURN_WAIT
            time.sleep(3.0)
            while True:
                try:
                    again = reopen()
                    break
                except (TransportError, OSError):
                    if time.monotonic() > deadline:
                        raise UpdateError(
                            "The firmware was installed, but the keyboard has not come "
                            "back. Unplug it and plug it in again."
                        ) from None
                    time.sleep(1.0)
            try:
                return plan.firmware, confirm_after_restart(again.session, plan.firmware, report)
            finally:
                again.close()

        self.progress.setVisible(True)
        self.progress.setRange(0, 0)
        self._start(install, self._installed_ok, self._failed, self._event)

    def _event(self, kind: str, data: dict) -> None:
        if kind == "step":
            self.step.setText(data["text"] + "…")
            self.progress.setRange(0, 0)
        elif kind == "progress":
            total = max(1, int(data["total"]))
            self.progress.setRange(0, total)
            self.progress.setValue(int(data["done"]))
            self.step.setText(f"{data['what']}: {100 * int(data['done']) // total} %")
        elif kind == "chord":
            hashes = " and ".join(f"<b>{h}</b>" for h in data["hashes"])
            self.chord.setText(
                f"<p style='font-size: 15pt'><b>Confirm on the keyboard:</b> hold "
                f"{data['keys']} for one second. The LED blinks blue while it waits.</p>"
                f"<p>{'This one chord approves both halves. ' if data['both'] else ''}"
                f"The keyboard checks manifest {hashes} — the file you chose. Nothing is "
                f"erased until you make the chord; Cancel stops here.</p>"
            )
            self.chord.setVisible(True)
            self.step.setText("Waiting for the key chord (about 30 s)…")
        elif kind == "chord_done":
            self.chord.setVisible(False)
        elif kind == "committing":
            self.close_button.setEnabled(False)
            self.close_button.setToolTip("The halves are being written; stopping now would leave them different.")
        elif kind == "restarting":
            self.restarted = True
            self.progress.setRange(0, 0)
            self.step.setText("The keyboard restarts with the new firmware. Waiting for it to come back…")

    def _installed_ok(self, result) -> None:
        firmware, (mine, theirs, presence) = result
        self._set_busy(False)
        self.close_button.setEnabled(True)
        self.progress.setVisible(False)
        self.chord.setVisible(False)
        self.install_button.setEnabled(False)
        ok = theirs is not None and mine == theirs == firmware.fw_version
        if ok:
            self.step.setText(
                f"✓ {firmware.version} is installed on both halves (release {mine}), and "
                "they recognise each other."
            )
        else:
            self.step.setText(
                f"The keyboard came back: this half reports release {mine}, the other "
                f"{theirs if theirs is not None else 'nothing'} (presence: {presence}). "
                f"{firmware.version} is release {firmware.fw_version}. If a half differs, "
                "run the update again."
            )
        self._installed = firmware.version
        self.installed_label.setText(f"Installed: {firmware.version}.")

    def _failed(self, why: str) -> None:
        self._set_busy(False)
        self.close_button.setEnabled(True)
        self.progress.setVisible(False)
        self.chord.setVisible(False)
        self.step.setText(why)
        if not self.restarted:
            self._release_chosen(self.release_box.currentIndex())

    # -- closing -------------------------------------------------------------------

    def _close_or_cancel(self) -> None:
        if self._busy:
            self._cancel.set()
            self.step.setText("Cancelling…")
            return
        self.accept()

    def reject(self) -> None:  # Esc and the window's close button
        if self._busy:
            self._cancel.set()
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._busy:
            self._cancel.set()
            event.ignore()
            return
        super().closeEvent(event)
