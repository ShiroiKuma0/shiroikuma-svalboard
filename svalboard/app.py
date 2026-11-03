# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""白い熊 Svalboard — the application."""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .hid.transport import DeviceNotPermitted, TransportError
from .model.changes import KeymapChanges
from .model.entries import EntryChanges, MacroChanges, SettingsChanges
from .protocol.pointing import FEATURE2_POINTING_HARDWARE
from .model.notes import MacroNotes
from .model.exports import from_vil, to_keymap_header, to_vil
from .model.printable import to_html
from .model.files import (
    FileFormatError,
    VilNeedsShape,
    build_backup,
    check_fits,
    load,
    save_kbi,
)
from .protocol.constants import Label
from .protocol.dynamic import AltRepeatKey, Combo, KeyOverride, Leader, TapDance
from .protocol.keyboard import Keyboard, ProtocolError, fit_label
from .protocol.keycodes import (
    MODIFIER_RIGHT,
    MODIFIERS,
    modifiable,
    modifier_mask,
    with_modifiers,
)
from .ui.pages.board import BoardSettingsPage
from .ui.pages.entries import (
    AltRepeatPage,
    ComboPage,
    KeyOverridePage,
    LeaderPage,
    TapDancePage,
)
from .ui.pages.help import HelpPage
from .ui.pages.macros import MacroPage
from .ui.pages.qmk import QmkSettingsPage
from .ui.pages.svalboard import SvalboardPage
from .ui.pages.tester import TesterPage
from .ui.theme import Theme
from .ui.widgets.keyboard_canvas import KeyboardCanvas
from .ui.widgets.keycode_picker import KeycodePicker
from .ui.widgets.layer_strip import LayerStrip
from .ui.widgets.settings_button import SettingsButton

APPLICATION_NAME = "白い熊 Svalboard"


def version() -> str:
    """The release, plus the build number if this copy came from a package."""
    from importlib.metadata import PackageNotFoundError, version as installed

    try:
        return installed("shiroikuma-svalboard")
    except PackageNotFoundError:
        return "0.1.0 (from a checkout)"


def _from_vial_firmware(backup) -> bool:
    """Whether a backup was taken from Vial firmware rather than Svalboard QMK."""
    extra = backup.passthrough
    return bool(extra.get("vial_proto")) and int(extra.get("sval_proto") or 0) < 3


class _BoardNames:
    """One kind of board-stored name, as the macro page edits it."""

    def __init__(self, labels: SettingsChanges, kind: int) -> None:
        self._labels = labels
        self._kind = int(kind)

    def get(self, index: int) -> str:
        return str(self._labels.get_value((self._kind, index), ""))

    def set(self, index: int, text: str) -> None:
        self._labels.set((self._kind, index), text)

    def is_changed(self, index: int) -> bool:
        return self._labels.is_changed((self._kind, index))

    @staticmethod
    def fit(text: str) -> str:
        return fit_label(text)


class MainWindow(QMainWindow):
    def __init__(self, theme: Theme) -> None:
        super().__init__()
        self._theme = theme
        self._keyboard: Keyboard | None = None
        self._changes: KeymapChanges | None = None
        self._macros: MacroChanges | None = None
        self._macro_notes: MacroNotes | None = None
        self._tapdances: EntryChanges | None = None
        self._combos: EntryChanges | None = None
        self._overrides: EntryChanges | None = None
        self._alt_repeats: EntryChanges | None = None
        self._leaders: EntryChanges | None = None
        self._qmk: SettingsChanges | None = None
        #: The board's own settings, keyed by Control.slot (channel and value id).
        self._board: SettingsChanges | None = None
        #: Names stored on the board, keyed by (label type, index).
        self._labels: SettingsChanges | None = None
        #: Layer names while no keyboard is connected (from a loaded backup).
        self._offline_layer_names: dict[int, str] = {}
        self._armed = None
        self._keycodes = None
        self._sized_to_content = False
        self._absorbed = False

        self.setWindowTitle(APPLICATION_NAME)
        self.resize(1500, 900)

        self.canvas = KeyboardCanvas(theme)
        self.canvas.keySelected.connect(self._on_key_selected)
        self.canvas.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._board_menu)

        self.layers = LayerStrip(theme)
        self.layers.layerSelected.connect(self._on_layer_selected)
        self.layers.renameRequested.connect(self._rename_layer)
        self.layers.defaultRequested.connect(self._make_default_layer)

        self.picker = KeycodePicker(theme)
        self.picker.keycodeChosen.connect(self._assign)
        self.picker.zoomChanged.connect(self._on_picker_zoom)
        self.picker.layoutChanged.connect(self._set_input_layout)

        # The board lives in a scroll area so that zooming past the window can pan
        # rather than clip. In fit mode the canvas stays small and no bars appear.
        self.board_scroll = QScrollArea()
        self.board_scroll.setWidgetResizable(True)
        self.board_scroll.setWidget(self.canvas)
        self.board_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.canvas.zoomChanged.connect(self._on_board_zoom)

        board = QWidget()
        column = QVBoxLayout(board)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self.layers)
        column.addWidget(self.board_scroll, 1)

        # One picker at the bottom serves the board and every entry editor: whatever
        # is armed receives the next keycode chosen.
        self.macro_page = MacroPage(theme)
        self.tapdance_page = TapDancePage(theme)
        self.combo_page = ComboPage(theme)
        self.override_page = KeyOverridePage(theme)
        self.alt_repeat_page = AltRepeatPage(theme)
        self.leader_page = LeaderPage(theme)
        for page in self._slot_pages():
            page.slotArmed.connect(self._arm_slot)
        self.qmk_page = QmkSettingsPage(theme)
        self.board_page = BoardSettingsPage(theme)
        self.sval_page = SvalboardPage(theme)
        self.sval_page.statusRequested.connect(self._read_status)
        self.sval_page.pointingRefreshRequested.connect(self._refresh_pointing)
        self.sval_page.nameSaveRequested.connect(self._save_board_name)
        self.sval_page.restartRequested.connect(self._restart_keyboard)
        self.sval_page.firmwareRequested.connect(self._update_firmware)
        self.sval_page.clusterChosen.connect(self._choose_cluster)
        self.sval_page.presetRequested.connect(self._apply_cluster_preset)
        self.tester_page = TesterPage(theme)
        self.tester_page.keyPressed.connect(self._on_physical_press)

        self.tabs = QTabWidget()
        self.tabs.addTab(board, "Keymap")
        self.tabs.addTab(self.macro_page, "Macros")
        self.tabs.addTab(self.tapdance_page, "Tap dances")
        self.tabs.addTab(self.combo_page, "Combos")
        self.tabs.addTab(self.override_page, "Key overrides")
        self.tabs.addTab(self.alt_repeat_page, "Alt repeat")
        self.tabs.addTab(self.leader_page, "Leaders")
        self.tabs.addTab(self.qmk_page, "QMK settings")
        self.tabs.addTab(self.board_page, "Board settings")
        self.tabs.addTab(self.sval_page, "Svalboard")
        self.tabs.addTab(self.tester_page, "Key tester")
        self.help_page = HelpPage(theme)
        self.tabs.addTab(self.help_page, "Help")
        self.tabs.currentChanged.connect(lambda _i: self._disarm())
        # The picker has nothing to do while reading the docs; the page takes its room.
        self.tabs.currentChanged.connect(
            lambda i: self.picker.setVisible(self.tabs.widget(i) is not self.help_page)
        )
        help_key = QShortcut(QKeySequence(QKeySequence.StandardKey.HelpContents), self)
        help_key.activated.connect(lambda: self.tabs.setCurrentWidget(self.help_page))
        self._board_tab = board

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.addWidget(self.tabs)
        self.splitter.addWidget(self.picker)
        self.splitter.setSizes([520, 380])
        self.setCentralWidget(self.splitter)

        self._build_toolbar()
        self.statusBar().showMessage("Not connected.")
        theme.changed.connect(lambda: self.setStyleSheet(theme.stylesheet()))
        self.setStyleSheet(theme.stylesheet())

        self._restore_zooms()
        QTimer.singleShot(0, self.connect_keyboard)

    # -- chrome ------------------------------------------------------------------

    def _build_toolbar(self) -> None:
        bar = QToolBar("Main")
        bar.setMovable(False)
        self.addToolBar(bar)

        self.action_connect = QAction("Connect", self)
        self.action_connect.triggered.connect(self.connect_keyboard)
        bar.addAction(self.action_connect)
        bar.addSeparator()

        self.action_undo = QAction("Undo", self)
        self.action_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.action_undo.triggered.connect(self._undo)
        bar.addAction(self.action_undo)

        self.action_redo = QAction("Redo", self)
        self.action_redo.setShortcut(QKeySequence.StandardKey.Redo)
        self.action_redo.triggered.connect(self._redo)
        bar.addAction(self.action_redo)

        self.action_revert = QAction("Revert all", self)
        self.action_revert.triggered.connect(self._revert_all)
        bar.addAction(self.action_revert)

        self.action_commit = QAction("Write to keyboard", self)
        self.action_commit.triggered.connect(self._commit)
        bar.addAction(self.action_commit)
        bar.addSeparator()

        self.action_save = QAction("Save backup…", self)
        self.action_save.setShortcut(QKeySequence.StandardKey.Save)
        self.action_save.triggered.connect(self._save_backup)
        bar.addAction(self.action_save)

        self.action_print = QAction("Printable layers…", self)
        self.action_print.setToolTip(
            "Write every layer in use to an HTML sheet, for printing."
        )
        self.action_print.triggered.connect(self._print_layers)
        bar.addAction(self.action_print)

        self.action_load = QAction("Load backup…", self)
        self.action_load.setShortcut(QKeySequence.StandardKey.Open)
        self.action_load.triggered.connect(self._load_backup)
        bar.addAction(self.action_load)
        bar.addSeparator()

        search = QAction("Find keycode", self)
        search.setShortcut(QKeySequence.StandardKey.Find)
        search.triggered.connect(self.picker.focus_search)
        bar.addAction(search)
        bar.addSeparator()

        self.action_typebind = QAction("Type to assign", self)
        self.action_typebind.setCheckable(True)
        self.action_typebind.setToolTip(
            "Press a key on the Svalboard itself to assign it to the selected "
            "position. Reads the switch matrix, so it works on Wayland."
        )
        self.action_typebind.toggled.connect(self._set_typebind)
        bar.addAction(self.action_typebind)

        self.action_serial = QAction("Advance after assigning", self)
        self.action_serial.setCheckable(True)
        self.action_serial.setToolTip(
            "After assigning a key, select the next one automatically."
        )
        bar.addAction(self.action_serial)
        bar.addSeparator()

        fit = QAction("Fit board", self)
        fit.setShortcut(QKeySequence("Ctrl+0"))
        fit.setToolTip("Fit the board to the window (Ctrl+0). Ctrl+wheel zooms.")
        fit.triggered.connect(self._fit_board)
        bar.addAction(fit)

        spacer = QWidget()
        spacer.setSizePolicy(spacer.sizePolicy().horizontalPolicy().Expanding,
                             spacer.sizePolicy().verticalPolicy().Preferred)
        bar.addWidget(spacer)

        self.settings_button = SettingsButton(self._theme)
        self.settings_button.clicked.connect(self._open_settings)
        self.settings_button.uiPageRequested.connect(self._open_ui_settings)
        bar.addWidget(self.settings_button)

        self._update_actions()

    # -- zoom --------------------------------------------------------------------

    #: Where the two zooms are remembered. Kept out of the theme: how close you are
    #: looking is a property of this window, not of the appearance.
    BOARD_ZOOM_KEY = "view/board_zoom"
    PICKER_ZOOM_KEY = "view/picker_zoom"

    def _restore_zooms(self) -> None:
        settings = self._theme.settings
        board = settings.value(self.BOARD_ZOOM_KEY, "", type=str)
        if board:
            try:
                self.canvas.set_zoom(float(board))
            except ValueError:
                pass
        picker = settings.value(self.PICKER_ZOOM_KEY, 1.0, type=float)
        self.picker.set_zoom(float(picker))

    # -- opening at a size that fits ----------------------------------------------

    def _size_to_content(self) -> None:
        """Open large enough that neither the board nor the picker starts scrolled.

        The board's size is not known until the keyboard hands over its own KLE, so
        this cannot happen in the constructor; it happens the first time a board
        loads, and only then. Everything is clamped to the screen — on a monitor too
        small for the board the scroll areas are still there and still work, which is
        what "if the screen allows" comes down to.
        """
        if self._sized_to_content:
            return
        board_w, board_h = self.canvas.natural_size()
        if not board_w or not board_h:
            return
        self._sized_to_content = True

        # Measured rather than guessed: the toolbar, tab bar, status bar and window
        # frame differ between themes and between Wayland compositors.
        central = self.centralWidget()
        chrome_w = max(0, self.width() - central.width())
        chrome_h = max(0, self.height() - central.height())
        # Everything the board pane spends on something other than the board — the
        # tab bar, the layer strip, the frames. Measured, because the layer strip's
        # own sizeHint reports 12 px for a row that is nearer 43, and estimating from
        # it leaves the board a scrollbar short.
        overhead = max(0, self.tabs.height() - self.board_scroll.viewport().height())
        handle = self.splitter.handleWidth()

        # Room for a scrollbar that then turns out not to be needed. Sized to the
        # exact pixel, a board one bar short grows a vertical bar, which narrows the
        # viewport, which grows a horizontal bar, which shortens it again.
        slack = self.board_scroll.verticalScrollBar().sizeHint().width()

        board_pane = board_h + overhead + slack
        width = board_w + chrome_w + slack

        screen = self.screen() or QApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        if available is not None:
            width = min(width, available.width())

        # Asked for at the width the window is about to have, not the one it has:
        # a wider grid needs fewer rows, and measuring before the resize would ask
        # for rows that turn out to be empty.
        picker_h = self.picker.ideal_height(width=width)
        height = board_pane + handle + picker_h + chrome_h
        if available is not None:
            height = min(height, available.height())

        self._target = (width, height, board_pane, chrome_h, handle)
        self._settle_size(self.SIZE_ATTEMPTS)

    #: How many times the target size is applied before giving up on it.
    SIZE_ATTEMPTS = 4

    def _settle_size(self, attempts: int) -> None:
        """Apply the target size, then check that it actually stuck.

        Loading the keyboard blocks the GUI thread for a couple of seconds, and the
        compositor's configure events queue up behind it. Applied once, the new size
        is overwritten by a stale one the instant the event loop starts turning
        again — the window snaps back to what it was before. So it is applied,
        verified a beat later, and applied again if it did not take.
        """
        width, height, board_pane, chrome_h, handle = self._target
        if (self.width(), self.height()) != (width, height):
            self.resize(width, height)

        # Give the board exactly what it asked for and the picker the remainder, so
        # a window clamped by the screen takes the shortfall out of the picker —
        # which scrolls gracefully — rather than out of the board, which does not.
        remaining = max(1, height - chrome_h - board_pane - handle)
        self.splitter.setSizes([board_pane, remaining])

        # Checked on a later turn, never here: resize() updates the widget's own
        # geometry at once, so asking now would always say it worked.
        if attempts > 1:
            QTimer.singleShot(150, lambda: self._verify_size(attempts - 1))
            return
        QTimer.singleShot(0, self._absorb_board_scrollbar)

    def _verify_size(self, attempts: int) -> None:
        width, height, *_ = self._target
        if (self.width(), self.height()) == (width, height):
            QTimer.singleShot(0, self._absorb_board_scrollbar)
            return
        self._settle_size(attempts)

    def _absorb_board_scrollbar(self) -> None:
        """Take back whatever the board still cannot show.

        The last word, once the layout has settled: any remaining shortfall comes out
        of the screen if there is room left, and out of the picker if there is not —
        the picker scrolls gracefully and the board does not.
        """
        if self._absorbed:
            return
        shortfall = self.board_scroll.verticalScrollBar().maximum()
        if shortfall <= 0:
            return
        self._absorbed = True

        screen = self.screen()
        room = (
            max(0, screen.availableGeometry().height() - self.height())
            if screen is not None
            else 0
        )
        grow = min(shortfall, room)
        if grow:
            self.resize(self.width(), self.height() + grow)
        board, picker = self.splitter.sizes()
        self.splitter.setSizes(
            [board + shortfall, max(1, picker + grow - shortfall)]
        )

    def _fit_board(self) -> None:
        self.canvas.zoom_to_fit()
        self._theme.settings.remove(self.BOARD_ZOOM_KEY)
        self.statusBar().showMessage("Board fitted to the window.", 2000)

    def _on_board_zoom(self, scale: float) -> None:
        if self.canvas.zoom() is None:
            return
        self._theme.settings.setValue(self.BOARD_ZOOM_KEY, f"{scale:.4f}")
        self.statusBar().showMessage(f"Board {scale * 100:.0f}%", 1500)

    def _on_picker_zoom(self, zoom: float) -> None:
        self._theme.settings.setValue(self.PICKER_ZOOM_KEY, zoom)
        self.statusBar().showMessage(f"Keycodes {zoom * 100:.0f}%", 1500)

    def _slot_pages(self) -> tuple:
        """The pages whose fields are filled from the keycode picker."""
        return (self.macro_page, self.tapdance_page, self.combo_page,
                self.override_page, self.alt_repeat_page, self.leader_page)

    def _entry_buffers(self) -> tuple:
        return (self._tapdances, self._combos, self._overrides,
                self._alt_repeats, self._leaders)

    def _buffers(self) -> list:
        """Every edit buffer, so undo and commit treat them uniformly."""
        return [
            buffer
            for buffer in (
                self._changes, self._macros, *self._entry_buffers(),
                self._qmk, self._board, self._labels,
            )
            if buffer is not None
        ]

    # -- names stored on the board -------------------------------------------------

    @property
    def _layer_names(self) -> dict[int, str]:
        if self._labels is None:
            return dict(self._offline_layer_names)
        return {
            index: text
            for (kind, index), text in self._labels.working_items()
            if kind == Label.LAYER and text
        }

    def _set_layer_name(self, index: int, name: str) -> None:
        name = fit_label(name).strip()
        if self._labels is None:
            if name:
                self._offline_layer_names[index] = name
            else:
                self._offline_layer_names.pop(index, None)
            return
        self._labels.set((int(Label.LAYER), index), name)

    def _pending_count(self) -> int:
        total = len(self._changes.pending()) if self._changes else 0
        for buffer in (*self._entry_buffers(), self._board, self._labels):
            if buffer is not None:
                total += len(buffer.pending())
        if self._macros is not None and self._macros.is_dirty:
            # The macro buffer is written whole, so it counts as one change however
            # many macros were touched.
            total += 1
        if self._qmk is not None:
            total += len(self._qmk.pending())
        return total

    def _update_actions(self) -> None:
        buffers = self._buffers()
        dirty = any(buffer.is_dirty for buffer in buffers)
        self.action_undo.setEnabled(any(buffer.can_undo for buffer in buffers))
        self.action_redo.setEnabled(any(buffer.can_redo for buffer in buffers))
        self.action_revert.setEnabled(dirty)

        blocked = self._macros is not None and not self._macros.fits()
        self.action_commit.setEnabled(dirty and not blocked)
        if blocked:
            self.action_commit.setText("Macros do not fit — cannot write")
        elif dirty:
            count = self._pending_count()
            self.action_commit.setText(
                f"Write {count} change{'' if count == 1 else 's'} to keyboard"
            )
        else:
            self.action_commit.setText("Write to keyboard")

    # -- connecting --------------------------------------------------------------

    def connect_keyboard(self) -> None:
        if self._keyboard is not None:
            self._keyboard.close()
            self._keyboard = None
        try:
            keyboard = Keyboard.open()
            state = keyboard.load()
        except DeviceNotPermitted as exc:
            self._problem("Cannot open the keyboard", str(exc))
            return
        except (TransportError, ProtocolError) as exc:
            self._problem("Cannot talk to the keyboard", str(exc))
            return

        self._keyboard = keyboard
        self._keycodes = state.keycode_set()
        self._changes = KeymapChanges(
            rows=state.rows, cols=state.cols, layers=state.capacities.layers
        )
        self._changes.load(state.keymap)
        self._changes.subscribe(self._on_changes)

        self._macros = MacroChanges()
        self._macros.load(state.macros, size=state.capacities.macro_bytes)
        self._macros.subscribe(self._on_changes)
        self._tapdances = EntryChanges(empty=TapDance)
        self._tapdances.load(state.tap_dances)
        self._tapdances.subscribe(self._on_changes)
        self._combos = EntryChanges(empty=Combo)
        self._combos.load(state.combos)
        self._combos.subscribe(self._on_changes)
        self._overrides = EntryChanges(empty=KeyOverride)
        self._overrides.load(state.key_overrides)
        self._overrides.subscribe(self._on_changes)
        self._alt_repeats = EntryChanges(empty=AltRepeatKey)
        self._alt_repeats.load(state.alt_repeat_keys)
        self._alt_repeats.subscribe(self._on_changes)
        self._leaders = EntryChanges(empty=Leader)
        self._leaders.load(state.leaders)
        self._leaders.subscribe(self._on_changes)

        self._board = SettingsChanges()
        self._board.load(state.custom_values, set(state.custom_values))
        self._board.subscribe(self._on_changes)
        self._labels = SettingsChanges(default="")
        self._labels.load(dict(state.labels), set())
        self._labels.subscribe(self._on_changes)
        if self._offline_layer_names:
            # Names from a backup loaded before connecting become pending board names.
            for index, name in self._offline_layer_names.items():
                self._set_layer_name(index, name)
            self._offline_layer_names.clear()

        self._qmk = SettingsChanges()
        self._qmk.load(state.qmk_values, state.qmk_supported)
        self._qmk.subscribe(self._on_changes)

        self._macro_notes = MacroNotes(self._theme.settings, state.identity.keyboard_id)
        self.macro_page.bind(
            self._macros, self._keycodes, self._macro_notes, _BoardNames(self._labels, Label.MACRO)
        )
        self.qmk_page.bind(self._qmk)
        self.board_page.bind(self._board, state.menus)
        self._bind_svalboard_page(state)
        self.tester_page.bind(
            state.layout, self._keyboard.read_matrix, rows=state.rows, cols=state.cols
        )
        self.tapdance_page.bind(self._tapdances, self._keycodes)
        self.combo_page.bind(self._combos, self._keycodes)
        self.override_page.bind(
            self._overrides, self._keycodes, layers=state.capacities.layers
        )
        self.alt_repeat_page.bind(self._alt_repeats, self._keycodes)
        self.leader_page.bind(self._leaders, self._keycodes)

        self.canvas.set_board(state.layout, self._keycodes)
        self.layers.build(state.capacities.layers)
        self.layers.set_current(0)
        self.picker.set_keycodes(
            self._keycodes,
            [entry.get("name", "") for entry in state.definition.get("customKeycodes") or []],
        )
        stored = self._theme.settings.value(self.LAYOUT_KEY, "", type=str)
        self.picker.populate_layouts(str(stored))
        self._set_input_layout(str(stored), persist=False)
        self._show_layer(0)
        # Last, and on the next turn of the event loop: the layer strip has just
        # gained its buttons and the picker its controls, and measuring either
        # before Qt has laid them out reports them far smaller than they end up.
        QTimer.singleShot(0, self._size_to_content)

        identity = state.identity
        message = (
            f"{state.name} — Svalboard protocol {identity.sval_protocol}, "
            f"VIA {identity.via_protocol}, keycodes {identity.keycode_version_text}, "
            f"{state.capacities.layers} layers, {state.capacities.macros} macros."
        )
        if identity.storage_flags & 0b101:
            message += (
                " The keyboard reset its settings after a firmware change or a storage "
                "fault — reload a backup if it lost your layout."
            )
        self.statusBar().showMessage(message)

    def _problem(self, title: str, detail: str) -> None:
        self.statusBar().showMessage(detail)
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(detail)
        box.setIcon(QMessageBox.Icon.Warning)
        box.exec()

    # -- editing -----------------------------------------------------------------

    def _current_layer(self) -> int:
        return self.layers.current()

    def _show_layer(self, index: int) -> None:
        if self._changes is None:
            return
        self.canvas.set_layer(
            self._changes.layer(index), baseline=self._changes.baseline_layer(index)
        )
        self.picker.set_resting(self.canvas.info_at(self.canvas.selected()))
        self._refresh_layer_strip()

    def _refresh_layer_strip(self) -> None:
        if self._changes is None:
            return
        used = {
            index
            for index in range(self._changes.layers)
            if any(code for code in self._changes.layer(index))
        }
        self.layers.refresh(
            used=used,
            changed=self._changes.changed_layers(),
            names=self._layer_names,
            default=self._keyboard.state.default_layer if self._keyboard else None,
        )

    def _on_layer_selected(self, index: int) -> None:
        self._show_layer(index)

    def _on_key_selected(self, kmid: int) -> None:
        # Choosing a key on the board disarms any editor field, so the picker
        # cannot fill something the user has stopped looking at.
        self._disarm()
        self.picker.set_resting(self.canvas.info_at(kmid))

    def _board_menu(self, position) -> None:
        if self._changes is None or self.canvas.selected() < 0:
            return
        menu = QMenu(self)
        menu.addAction("Clear (disable)").triggered.connect(
            lambda: self._set_selected("KC_NO")
        )
        menu.addAction("Make transparent").triggered.connect(
            lambda: self._set_selected("KC_TRNS")
        )
        menu.addSeparator()
        self._add_modifier_menu(menu)
        menu.addSeparator()
        menu.addAction("Assign and edit a macro").triggered.connect(
            self._assign_macro_here
        )
        menu.addAction("Assign and edit a tap dance").triggered.connect(
            self._assign_tapdance_here
        )
        menu.addSeparator()
        revert = menu.addAction("Revert this key")
        revert.setEnabled(
            self._changes.is_changed(self._current_layer(), self.canvas.selected())
        )
        revert.triggered.connect(
            lambda: self._changes.revert_key(
                self._current_layer(), self.canvas.selected()
            )
        )
        menu.exec(self.canvas.mapToGlobal(position))

    def _set_selected(self, name: str) -> None:
        if self._changes is None or self._keycodes is None:
            return
        kmid = self.canvas.selected()
        if kmid >= 0:
            self._changes.set_key(
                self._current_layer(), kmid, self._keycodes.parse(name)
            )

    def _set_selected_code(self, code: int) -> None:
        if self._changes is None:
            return
        kmid = self.canvas.selected()
        if kmid >= 0:
            self._changes.set_key(self._current_layer(), kmid, code)

    # -- editing the modifiers on a key already assigned --------------------------

    def _add_modifier_menu(self, menu: QMenu) -> None:
        """A submenu that adds Ctrl, Shift, Alt or Super to the key as it stands.

        Editing rather than replacing: the whole point is to take the key already
        under the cursor and put a modifier on it, without having to know that the
        result is spelled ``LGUI(KC_1)`` or having to find it in the picker.
        """
        if self._changes is None or self._keycodes is None:
            return
        code = self._changes.code(self._current_layer(), self.canvas.selected())
        submenu = menu.addMenu("Modifiers")

        if not modifiable(code):
            # Layer operations, macros, tap dances and the Svalboard's own keycodes
            # have no room: the bits a modifier would use mean something else there.
            submenu.setEnabled(False)
            submenu.setTitle("Modifiers — not available for this key")
            return

        mask = modifier_mask(code)
        for bit, title in MODIFIERS:
            action = submenu.addAction(title)
            action.setCheckable(True)
            action.setChecked(bool(mask & bit))
            action.triggered.connect(
                lambda checked, bit=bit: self._toggle_modifier(bit, checked)
            )

        submenu.addSeparator()
        right = submenu.addAction("Use the right-hand modifiers")
        right.setCheckable(True)
        right.setChecked(bool(mask & MODIFIER_RIGHT))
        right.setToolTip(
            "QMK stores one side for the whole key, so this moves every modifier on "
            "it from left to right together."
        )
        right.triggered.connect(
            lambda checked: self._toggle_modifier(MODIFIER_RIGHT, checked)
        )

        submenu.addSeparator()
        clear = submenu.addAction("Remove all modifiers")
        clear.setEnabled(bool(mask))
        clear.triggered.connect(lambda: self._set_selected_code(with_modifiers(code, 0)))

    def _toggle_modifier(self, bit: int, on: bool) -> None:
        if self._changes is None or self._keycodes is None:
            return
        kmid = self.canvas.selected()
        if kmid < 0:
            return
        code = self._changes.code(self._current_layer(), kmid)
        if not modifiable(code):
            return
        mask = modifier_mask(code)
        mask = (mask | bit) if on else (mask & ~bit)
        # Left or right is only meaningful while something is held; dropping the last
        # modifier drops the side with it rather than leaving a bit behind.
        if not mask & ~MODIFIER_RIGHT:
            mask = 0
        updated = with_modifiers(code, mask)
        self._changes.set_key(self._current_layer(), kmid, updated)
        self.statusBar().showMessage(f"Now {self._keycodes.name(updated)}.", 4000)

    # -- binding a keycode into whatever is armed ---------------------------------

    def _arm_slot(self, slot, setter) -> None:
        """A field in an entry editor asked for the next keycode chosen."""
        self._disarm()
        self._armed = (slot, setter)
        slot.set_active(True)
        if self._keycodes is not None:
            self.picker.set_resting(self._keycodes.info(slot.code()))
        self.statusBar().showMessage("Now choose a keycode below.", 4000)

    def _disarm(self) -> None:
        armed = getattr(self, "_armed", None)
        if armed is not None:
            armed[0].set_active(False)
        self._armed = None
        for page in self._slot_pages():
            page.clear_arming()

    def _assign(self, info) -> None:
        armed = getattr(self, "_armed", None)
        if armed is not None:
            _slot, setter = armed
            self._armed = None
            setter(info.code)
            self._disarm()
            self.picker.set_resting(info)
            return

        if self._changes is None:
            return
        if self.tabs.currentWidget() is not self._board_tab:
            self.statusBar().showMessage("Choose a field to fill first.", 4000)
            return
        kmid = self.canvas.selected()
        if kmid < 0:
            self.statusBar().showMessage("Choose a key on the board first.")
            return
        self._changes.set_key(self._current_layer(), kmid, info.code)
        self.picker.set_resting(info)
        self._advance()

    # -- assign and edit ---------------------------------------------------------

    def _assign_macro_here(self) -> None:
        self._assign_into_first_empty("macro")

    def _assign_tapdance_here(self) -> None:
        self._assign_into_first_empty("tapdance")

    def _assign_into_first_empty(self, kind: str) -> None:
        """Bind the first unused macro or tap dance to the selected key, then edit it.

        Claiming a slot and jumping straight to its editor is the one interaction the
        web configurator gets conspicuously right, and it is worth keeping.
        """
        if self._changes is None or self._keycodes is None:
            return
        kmid = self.canvas.selected()
        if kmid < 0:
            self.statusBar().showMessage("Choose a key on the board first.")
            return

        if kind == "macro":
            index = self._macros.first_empty() if self._macros else None
            what, page = "macro", self.macro_page
        else:
            index = (
                self._tapdances.first_empty(lambda entry: entry.is_empty)
                if self._tapdances
                else None
            )
            what, page = "tap dance", self.tapdance_page

        if index is None:
            self._problem(
                f"No free {what}",
                f"Every {what} slot on this keyboard is in use. Clear one first.",
            )
            return

        name = f"M{index}" if kind == "macro" else f"TD({index})"
        self._changes.set_key(self._current_layer(), kmid, self._keycodes.parse(name))
        self.tabs.setCurrentWidget(page)
        if kind == "macro":
            self.macro_page.show_macro(index)
        self.statusBar().showMessage(f"Bound {name} to the selected key.", 4000)

    def _on_changes(self) -> None:
        self._show_layer(self._current_layer())
        self._update_actions()

    def _undo(self) -> None:
        # Undo applies to the buffer belonging to the visible tab, so it never
        # rewinds something the user cannot see.
        buffer = self._buffer_for_tab()
        if buffer is None or not buffer.can_undo:
            return
        edit = buffer.undo()
        if buffer is self._changes and edit is not None:
            self.layers.set_current(edit.layer)
            self._show_layer(edit.layer)
        self._rebuild_pages()

    def _redo(self) -> None:
        buffer = self._buffer_for_tab()
        if buffer is None or not buffer.can_redo:
            return
        edit = buffer.redo()
        if buffer is self._changes and edit is not None:
            self.layers.set_current(edit.layer)
            self._show_layer(edit.layer)
        self._rebuild_pages()

    def _buffer_for_tab(self):
        current = self.tabs.currentWidget()
        for page, buffer in (
            (self._board_tab, self._changes),
            (self.macro_page, self._macros),
            (self.tapdance_page, self._tapdances),
            (self.combo_page, self._combos),
            (self.override_page, self._overrides),
            (self.alt_repeat_page, self._alt_repeats),
            (self.leader_page, self._leaders),
            (self.qmk_page, self._qmk),
            (self.board_page, self._board),
        ):
            if page is current:
                return buffer
        return None

    def _rebuild_pages(self) -> None:
        for page in (*self._slot_pages(), self.qmk_page, self.board_page):
            page.rebuild()
        self._refresh_layer_strip()

    def _revert_all(self) -> None:
        buffers = [buffer for buffer in self._buffers() if buffer.is_dirty]
        if not buffers:
            return
        if self._confirm(
            "Discard every change?",
            f"{self._pending_count()} unwritten changes will be discarded, across "
            "the keymap and every editor. The keyboard itself is untouched.",
            "Discard",
        ):
            for buffer in buffers:
                buffer.revert_all()
            self._rebuild_pages()

    def _commit(self) -> None:
        if self._keyboard is None:
            return
        count = self._pending_count()
        if not count:
            return
        if self._macros is not None and not self._macros.fits():
            self._problem(
                "The macros do not fit",
                "The macro set needs more room than the keyboard has. Shorten or "
                "clear a macro before writing.",
            )
            return
        if not self._confirm(
            "Write to the keyboard?",
            f"{count} change{'' if count == 1 else 's'} will be written to the "
            "keyboard. This takes effect immediately.",
            "Write",
        ):
            return

        written = 0
        try:
            if self._changes is not None:
                done = []
                for write in self._changes.pending():
                    self._keyboard.write_key(
                        write.layer, write.row, write.col, write.code
                    )
                    done.append(write)
                    written += 1
                self._changes.mark_written()

            for buffer, writer in (
                (self._tapdances, self._keyboard.write_tap_dance),
                (self._combos, self._keyboard.write_combo),
                (self._overrides, self._keyboard.write_key_override),
                (self._alt_repeats, self._keyboard.write_alt_repeat_key),
                (self._leaders, self._keyboard.write_leader),
            ):
                if buffer is None:
                    continue
                applied = []
                for index, entry in buffer.pending():
                    writer(index, entry)
                    applied.append(index)
                    written += 1
                if applied:
                    buffer.mark_written(applied)

            if self._qmk is not None:
                applied = []
                for qsid, value in self._qmk.pending():
                    self._keyboard.qmk_settings().write(qsid, value)
                    applied.append(qsid)
                    written += 1
                if applied:
                    self._qmk.mark_written(applied)

            if self._board is not None and self._board.pending():
                by_id = {
                    control.slot: control
                    for control in self._keyboard.state.menu_controls
                }
                writes = [
                    (by_id[value_id], value)
                    for value_id, value in self._board.pending()
                    if value_id in by_id
                ]
                self._keyboard.write_menu_values(writes)
                self._board.mark_written([value_id for value_id, _ in writes])
                written += len(writes)

            if self._labels is not None:
                applied = []
                for (kind, index), text in self._labels.pending():
                    self._keyboard.write_label(kind, index, text)
                    applied.append((kind, index))
                    written += 1
                if applied:
                    self._labels.mark_written(applied)

            # Macros go last and go whole: they share one buffer, so there is no
            # partial state to leave behind if this is the step that fails.
            if self._macros is not None and self._macros.is_dirty:
                self._keyboard.write_macros(self._macros.working, self._macros.size)
                self._macros.mark_written()
                written += 1
        except (TransportError, ProtocolError) as exc:
            self._rebuild_pages()
            self._problem(
                "The write was interrupted",
                f"{written} of {count} changes were written before the keyboard "
                f"stopped answering. The rest are still pending.\n\n{exc}",
            )
            return

        self._rebuild_pages()
        self.statusBar().showMessage(
            f"Wrote {written} change{'' if written == 1 else 's'}."
        )

    def _confirm(self, title: str, detail: str, accept: str) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(title)
        box.setInformativeText(detail)
        yes = box.addButton(accept, QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        return box.clickedButton() is yes

    def _rename_layer(self, index: int) -> None:
        name, accepted = QInputDialog.getText(
            self,
            "Rename layer",
            f"Name for layer {index} (leave empty to clear):",
            text=self._layer_names.get(index, ""),
        )
        if not accepted:
            return
        fitted = fit_label(name).strip()
        self._set_layer_name(index, fitted)
        self._refresh_layer_strip()
        if fitted != name.strip():
            self.statusBar().showMessage(
                f"Layer names are stored on the keyboard in 16 bytes; kept “{fitted}”.", 6000
            )

    #: The computer's keyboard layout, remembered beside the zooms: it describes
    #: this machine rather than the keyboard, and has no place in an export.
    LAYOUT_KEY = "view/input_layout"

    def _set_input_layout(self, code: str, *, persist: bool = True) -> None:
        """Relabel keys by what they type on the chosen layout.

        This changes labels only. The keycode written to the keyboard is a position,
        not a character, so a Czech layout does not change what gets written — it
        changes what the position is called on this computer.
        """
        from .protocol.layouts import load

        if self._keycodes is None:
            return
        glyphs = None
        name = "US labels"
        if code:
            layout = load(code)
            if layout is None:
                self.statusBar().showMessage(f"Could not read the {code} layout.", 4000)
                return
            glyphs, name = layout.glyphs, layout.name

        self._keycodes.apply_layout(glyphs)
        if persist:
            if code:
                self._theme.settings.setValue(self.LAYOUT_KEY, code)
            else:
                self._theme.settings.remove(self.LAYOUT_KEY)
        self.picker.refresh_labels()
        self._show_layer(self._current_layer())
        self._rebuild_pages()
        self.statusBar().showMessage(f"Keys labelled for {name}.", 4000)

    # -- typing to assign, and advancing ------------------------------------------

    def _set_typebind(self, enabled: bool) -> None:
        """Bind by pressing the key itself, read from the switch matrix.

        Listening for key events would be the obvious approach and does not work:
        Wayland does not let a program see keys sent elsewhere, and the key being
        pressed is mapped to whatever the keymap currently says, which may be the
        very thing being changed. Reading the matrix avoids both problems.
        """
        self.tester_page.set_polling(enabled)
        if enabled:
            self.statusBar().showMessage(
                "Press a key on the Svalboard to assign it to the selected position.",
                6000,
            )

    def _on_physical_press(self, row: int, col: int) -> None:
        if self._changes is None or self._keycodes is None:
            return
        if not self.action_typebind.isChecked():
            return
        target = self.canvas.selected()
        if target < 0:
            self.statusBar().showMessage("Choose a position on the board first.", 4000)
            return

        source = row * self._changes.cols + col
        if source == target:
            return
        code = self._changes.code(self._current_layer(), source)
        self._changes.set_key(self._current_layer(), target, code)
        self.statusBar().showMessage(
            f"Assigned {self._keycodes.name(code)} from the key you pressed.", 4000
        )
        self._advance()

    #: Traversal orders for advancing after an assignment. Down the clusters is the
    #: Svalboard's natural reading order; across is the ordinary one.
    def _advance(self) -> None:
        if not self.action_serial.isChecked() or self._changes is None:
            return
        current = self.canvas.selected()
        if current < 0:
            return
        drawn = sorted(
            key.kmid(self._changes.cols)
            for key in self.canvas._layout.keys
            if key.is_key
        ) if self.canvas._layout else []
        if current not in drawn:
            return
        position = drawn.index(current)
        if position + 1 < len(drawn):
            self.canvas.select(drawn[position + 1])

    # -- the Svalboard panel -----------------------------------------------------

    def _bind_svalboard_page(self, state) -> None:
        names = [
            str(entry.get("name") or "")
            for entry in state.definition.get("customKeycodes") or []
        ]
        bindings: dict[str, list[tuple[int, int, int]]] = {}
        per_layer = state.keys_per_layer
        for index, code in enumerate(state.keymap):
            name = self._keycodes.name(code)
            if name in names:
                layer, rest = divmod(index, per_layer)
                row, col = divmod(rest, state.cols)
                bindings.setdefault(name, []).append((layer, row, col))

        self.sval_page.bind(
            self._keycodes,
            custom_names=names,
            bindings=bindings,
            has_extension=state.identity.has_svalboard_extension,
            console_available=True,
            hardware=self._hardware_view(state),
        )
        self._look_for_firmware(state.firmware_version)

    # -- firmware ----------------------------------------------------------------

    def _refresh_pointing(self) -> None:
        """Read the pointing report again, off the GUI thread."""
        from .ui.widgets.firmware_dialog import Job

        keyboard = self._keyboard
        if keyboard is None or getattr(self, "_pointing_job", None) is not None:
            return

        def read(_report):
            return keyboard.read_pointing()

        def done(report) -> None:
            self._pointing_job = None
            keyboard.state.pointing = report
            self.sval_page.show_pointing(report)
            self.statusBar().showMessage("Pointing modules read again.", 3000)

        def failed(why: str) -> None:
            self._pointing_job = None
            self.sval_page.show_pointing(None, error=f"Could not read the report: {why}")

        job = Job(read, self)
        job.succeeded.connect(done)
        job.failed.connect(failed)
        job.finished.connect(job.deleteLater)
        self._pointing_job = job
        job.start()

    def _look_for_firmware(self, installed: str) -> None:
        """Ask GitHub, off the GUI thread, whether a newer release exists; say so on
        the Svalboard page. Silent when offline."""
        from .protocol import releases
        from .ui.widgets.firmware_dialog import Job

        if not installed:
            return

        def show(best) -> None:
            if best is not None and releases.is_newer(best.tag, installed):
                self.sval_page.show_firmware_news(f"{best.tag} is available")
                self.statusBar().showMessage(
                    f"Svalboard firmware {best.tag} is available: Svalboard page → Firmware.", 8000
                )

        # Once a session is enough; a reconnect reuses the answer.
        if hasattr(self, "_latest_release"):
            show(self._latest_release)
            return
        if getattr(self, "_firmware_lookup", None) is not None:
            return

        def look(_report):
            return releases.latest(releases.fetch_releases())

        def found(best) -> None:
            self._firmware_lookup = None
            self._latest_release = best
            show(best)

        def failed(_why: str) -> None:
            self._firmware_lookup = None

        job = Job(look, self)
        job.succeeded.connect(found)
        job.failed.connect(failed)
        job.finished.connect(job.deleteLater)
        self._firmware_lookup = job
        job.start()

    def _update_firmware(self) -> None:
        from .ui.widgets.firmware_dialog import FirmwareDialog

        if self._keyboard is None:
            return
        pending = self._pending_count()
        if pending and not self._confirm(
            "Update with unwritten changes?",
            f"{pending} change{'' if pending == 1 else 's'} not yet written will be "
            "discarded: the keyboard restarts after an update and is read afresh. "
            "Write them first to keep them.",
            "Continue",
        ):
            return
        self.tester_page.set_polling(False)
        dialog = FirmwareDialog(
            self._theme,
            self._keyboard,
            self._keyboard.state.firmware_version,
            reopen=Keyboard.open,
            parent=self,
        )
        dialog.exec()
        if dialog.restarted:
            self._keyboard = None  # the dialog closed it; the board restarted
            self.connect_keyboard()

    # -- the board itself: name, clusters, default layer, restart ----------------

    def _hardware_view(self, state):
        from .protocol.fragments import instances, is_widget_only, resolve
        from .ui.pages.svalboard import Hardware, Position, set_cluster_names

        fragments = state.definition.get("fragments") or {}
        positions = []
        rows: dict[int, str] = {}
        for index, instance in enumerate(instances(state.definition)):
            title = str(instance.get("id") or index).replace("_", " ")
            options = list(instance.get("fragment_options") or [])
            chosen = resolve(
                state.definition, index, instance,
                selections=state.fragment_selections, detected=state.fragment_detected,
            )
            describe = lambda name: str((fragments.get(name) or {}).get("description") or name)  # noqa: E731
            for option in options:
                for pair in option.get("matrix_map") or []:
                    rows.setdefault(int(pair[0]), title)
            if is_widget_only(state.definition, instance):
                found = state.fragment_detected[index] if index < len(state.fragment_detected) else 0xFF
                positions.append(Position(
                    index=index, title=title.capitalize(), detected_only=True,
                    detected=describe(chosen["fragment"]) if chosen and found != 0xFF else "",
                ))
                continue
            positions.append(Position(
                index=index,
                title=title.capitalize(),
                options=[describe(option.get("fragment")) for option in options],
                chosen=options.index(chosen) if chosen in options else 0,
            ))
        if rows:
            set_cluster_names(rows)
        return Hardware(
            name=state.board_name,
            name_max=state.board_name_max,
            serial=state.identity.serial,
            firmware=state.firmware_version,
            positions=positions,
            pointing=state.pointing,
            pointing_supported=bool(
                state.identity.features[1] & FEATURE2_POINTING_HARDWARE
            ),
        )

    def _write_clusters(self, selections: list[int]) -> None:
        from .protocol.fragments import compose

        state = self._keyboard.state
        try:
            self._keyboard.write_fragment_selections(selections)
        except (TransportError, ProtocolError) as exc:
            self._problem("The cluster choice was not saved", str(exc))
            return
        state.layout = compose(
            state.definition,
            selections=state.fragment_selections,
            detected=state.fragment_detected,
        )
        self.canvas.set_board(state.layout, self._keycodes)
        self.tester_page.bind(
            state.layout, self._keyboard.read_matrix, rows=state.rows, cols=state.cols
        )
        self._show_layer(self._current_layer())
        self._bind_svalboard_page(state)
        self.statusBar().showMessage("Cluster choice saved on the keyboard.", 4000)

    def _choose_cluster(self, position: int, option: int) -> None:
        if self._keyboard is None:
            return
        selections = list(self._keyboard.state.fragment_selections)
        while len(selections) <= position:
            selections.append(0xFF)
        if selections[position] == option:
            return
        selections[position] = option
        self._write_clusters(selections)

    def _apply_cluster_preset(self, preset: str) -> None:
        """Default: every finger 5-key; 6-key: every finger 6-key; Fang: 6-key on the
        index and pinky fingers. The thumbs and pointing modules are left alone."""
        from .protocol.fragments import instances, is_widget_only

        if self._keyboard is None:
            return
        state = self._keyboard.state
        selections = list(state.fragment_selections)
        for index, instance in enumerate(instances(state.definition)):
            name = str(instance.get("id") or "")
            if is_widget_only(state.definition, instance) or "thumb" in name:
                continue
            six = preset == "6-key" or (
                preset == "Fang" and name.endswith(("index", "pinky"))
            )
            wanted = "finger_6" if six else "finger_5"
            options = [o.get("fragment") for o in instance.get("fragment_options") or []]
            if wanted in options:
                while len(selections) <= index:
                    selections.append(0xFF)
                selections[index] = options.index(wanted)
        if selections != state.fragment_selections:
            self._write_clusters(selections)

    def _make_default_layer(self, layer: int) -> None:
        if self._keyboard is None:
            return
        if not self._confirm(
            f"Make layer {layer} the default?",
            f"The keyboard will start on layer {layer}, now and after it loses power. "
            "This is written at once.",
            "Make default",
        ):
            return
        try:
            self._keyboard.set_default_layer(layer)
        except (TransportError, ProtocolError) as exc:
            self._problem("The default layer was not set", str(exc))
            return
        self._refresh_layer_strip()
        self.statusBar().showMessage(f"Layer {layer} is now the default.", 4000)

    def _save_board_name(self, name: str) -> None:
        from .protocol.keyboard import ProtocolError as _ProtocolError

        if self._keyboard is None:
            return
        if name == self._keyboard.state.board_name:
            self.statusBar().showMessage("The name is unchanged.", 3000)
            return
        if not self._confirm(
            "Save the keyboard's name?",
            f"“{name or 'Svalboard'}” is written to the keyboard at once. The computer "
            "shows it after the keyboard restarts.",
            "Save",
        ):
            return
        try:
            self._keyboard.write_board_name(name)
        except (TransportError, _ProtocolError) as exc:
            self._problem("The name was not saved", str(exc))
            return
        self.statusBar().showMessage(
            "Name saved. Restart the keyboard for the computer to see it.", 6000
        )

    def _restart_keyboard(self) -> None:
        if self._keyboard is None:
            return
        pending = self._pending_count()
        if pending and not self._confirm(
            "Restart with unwritten changes?",
            f"{pending} change{'' if pending == 1 else 's'} not yet written will be "
            "discarded: the keyboard is read afresh when it comes back. Write them "
            "first to keep them.",
            "Restart and discard",
        ):
            return
        try:
            self._keyboard.restart()
        except TransportError:
            pass  # It may already be going.
        self.statusBar().showMessage("The keyboard is restarting…")
        QTimer.singleShot(4000, self._reconnect_after_restart)

    def _reconnect_after_restart(self) -> None:
        self.connect_keyboard()

    def _read_status(self) -> None:
        """Catch the status the keyboard types when its Output Status key is pressed.

        Svalboard QMK types the report as keystrokes into the focused window rather
        than printing it to the debug console, so this opens a focused box for it to
        land in. The host cannot press the key itself — only a physical press runs a
        keycode — so the dialog says which key to press.
        """
        from .hid.console import parse
        from .ui.pages.svalboard import describe_position
        from .ui.widgets.status_capture import StatusCapture

        if self._keyboard is None or self._keycodes is None:
            return
        state = self._keyboard.state
        try:
            target = self._keycodes.parse("SV_OUTPUT_STATUS")
        except ValueError:
            self.sval_page.show_status(
                "This keyboard has no Output Status keycode.", warning=True
            )
            return

        where = []
        per_layer = state.keys_per_layer
        for index, code in enumerate(self._changes.baseline if self._changes else state.keymap):
            if code == target:
                layer, rest = divmod(index, per_layer)
                row, col = divmod(rest, state.cols)
                where.append(describe_position(layer, row, col))

        if not where:
            self.sval_page.show_status(
                "Output Status is not bound to any key on the keyboard. Bind it from "
                "the picker, write, and then read again.",
                warning=True,
            )
            return

        capture = StatusCapture(self._theme, where[0], self)
        if not capture.exec() and not capture.lines():
            self.sval_page.show_status("Not read.")
            return
        lines = capture.lines()
        status = parse(lines)
        if status.recognised:
            self.sval_page.show_status(status.summary())
        elif lines:
            shown = "\n".join(lines[:6])
            self.sval_page.show_status(
                "Text arrived but was not recognised — if this computer is not set to a "
                f"US keyboard layout, the keyboard's typing comes out changed:\n{shown}",
                warning=True,
            )
        else:
            self.sval_page.show_status(
                "Nothing was typed. Was the Output Status key the one pressed?",
                warning=True,
            )

    # -- backups -----------------------------------------------------------------

    def _current_backup(self):
        assert self._keyboard is not None and self._changes is not None
        state = self._keyboard.state
        return build_backup(
            keyboard_id=state.identity.keyboard_id,
            layers=state.capacities.layers,
            rows=state.rows,
            cols=state.cols,
            codes=self._changes.working,
            keycodes=self._keycodes,
            layer_names=self._layer_names,
            macro_notes=self._macro_notes.all() if self._macro_notes else None,
            macros=self._macros.working if self._macros else None,
            tap_dances=self._tapdances.working if self._tapdances else None,
            combos=self._combos.working if self._combos else None,
            key_overrides=self._overrides.working if self._overrides else None,
            alt_repeat_keys=self._alt_repeats.working if self._alt_repeats else None,
            leaders=self._leaders.working if self._leaders else None,
            qmk_settings=self._qmk_settings_now(),
            board_settings=self._board_settings_by_key(),
            macro_names=self._macro_names(),
        )

    # -- the parts of a backup that are not keycodes ------------------------------

    def _qmk_settings_now(self) -> dict[int, int]:
        if self._qmk is None:
            return {}
        return {qsid: self._qmk.get(qsid) for qsid in sorted(self._qmk.supported)}

    def _menu_controls(self) -> list:
        return self._keyboard.state.menu_controls if self._keyboard is not None else []

    def _board_settings_by_key(self) -> dict:
        """The board's settings by definition name; a colour as [hue, saturation]."""
        from .protocol.menus import COLOUR, hue_saturation

        if self._board is None:
            return {}
        out: dict = {}
        for control in self._menu_controls():
            value = self._board.get(control.slot)
            out[control.key] = list(hue_saturation(value)) if control.kind == COLOUR else value
        return out

    def _apply_board_settings(self, settings: dict) -> int:
        """Stage settings from a backup; names this firmware does not have are skipped."""
        from .protocol.menus import COLOUR, colour_value

        if self._board is None:
            return 0
        applied = 0
        for control in self._menu_controls():
            if control.key not in settings:
                continue
            value = settings[control.key]
            try:
                if control.kind == COLOUR:
                    hue, saturation = value
                    number = colour_value(int(hue), int(saturation))
                else:
                    number = max(control.minimum, min(int(value), control.maximum))
            except (TypeError, ValueError):
                continue
            self._board.set(control.slot, number)
            applied += 1
        return applied

    def _macro_names(self) -> dict[int, str]:
        if self._labels is None:
            return {}
        return {
            index: text
            for (kind, index), text in self._labels.working_items()
            if kind == Label.MACRO and text
        }

    def _set_macro_name(self, index: int, name: str) -> None:
        if self._labels is not None:
            self._labels.set((int(Label.MACRO), index), fit_label(name).strip())

    def _save_backup(self) -> None:
        if self._keyboard is None or self._changes is None:
            return
        default = str(Path.home() / "svalboard.kbi")
        chosen, _filter = QFileDialog.getSaveFileName(
            self,
            "Save a backup",
            default,
            "Keyboard backup (*.kbi);;Vial layout (*.vil);;"
            "QMK keymap header (*.h);;All files (*)",
        )
        if not chosen:
            return
        path = Path(chosen)
        if not path.suffix:
            path = path.with_suffix(".kbi")

        # The format follows the name rather than a separate control: three
        # extensions, three formats, and no way to pick a mismatched pair.
        state = self._keyboard.state
        try:
            backup = self._current_backup()
            if path.suffix.lower() == ".vil":
                path.write_text(
                    to_vil(
                        keyboard_id=state.identity.keyboard_id,
                        layers=state.capacities.layers,
                        rows=state.rows,
                        cols=state.cols,
                        codes=self._changes.working,
                        keycodes=self._keycodes,
                        macros=self._macros.working if self._macros else None,
                        tap_dances=self._tapdances.working if self._tapdances else None,
                        combos=self._combos.working if self._combos else None,
                        key_overrides=self._overrides.working if self._overrides else None,
                        qmk_settings={
                            qsid: self._qmk.get(qsid) for qsid in sorted(self._qmk.supported)
                        } if self._qmk else None,
                    ),
                    encoding="utf-8",
                )
            elif path.suffix.lower() in (".h", ".c"):
                path.write_text(
                    to_keymap_header(
                        layers=state.capacities.layers,
                        rows=state.rows,
                        cols=state.cols,
                        codes=self._changes.working,
                        keycodes=self._keycodes,
                        board=state.name,
                    ),
                    encoding="utf-8",
                )
            else:
                save_kbi(path, backup)
        except OSError as exc:
            self._problem("Could not save", str(exc))
            return
        # What is saved is the working copy, unwritten edits included, which is worth
        # saying rather than leaving to be discovered.
        pending = self._pending_count()
        note = f" (including {pending} unwritten change{'' if pending == 1 else 's'})" if pending else ""
        self.statusBar().showMessage(f"Saved {path.name}{note}: {backup.describe()}.")

    def _load_backup(self) -> None:
        if self._keyboard is None or self._changes is None:
            self._problem("Not connected", "Connect a keyboard before loading a backup.")
            return
        chosen, _filter = QFileDialog.getOpenFileName(
            self, "Load a backup", str(Path.home()),
            "Keyboard backups (*.kbi *.vil *.json);;All files (*)",
        )
        if not chosen:
            return
        try:
            backup = load(Path(chosen))
        except VilNeedsShape as exc:
            # The keyboard is attached — this is exactly the case its shape solves.
            from .model.files import Backup

            state = self._keyboard.state
            fields = from_vil(exc.document, rows=state.rows, cols=state.cols)
            backup = Backup(rows=state.rows, cols=state.cols, source="vial", **fields)
        except FileFormatError as exc:
            self._problem("Could not load", str(exc))
            return

        state = self._keyboard.state
        warnings = check_fits(
            backup, layers=state.capacities.layers, rows=state.rows, cols=state.cols
        )
        detail = backup.describe()
        if warnings:
            detail += "\n\n" + "\n".join(warnings)
        if not self._confirm(
            "Load this backup?",
            f"{detail}\n\nIt is loaded as unwritten changes, so nothing reaches the "
            "keyboard until you write.",
            "Load",
        ):
            return

        self._apply_backup(backup)

    def _apply_backup(self, backup) -> None:
        assert self._changes is not None and self._keycodes is not None
        codes = backup.codes(self._keycodes)
        working = list(self._changes.working)
        for index, code in enumerate(codes[: len(working)]):
            layer, kmid = divmod(index, self._changes.keys_per_layer)
            self._changes.set_key(layer, kmid, code)

        if backup.macros and self._macros is not None:
            for index, macro in enumerate(backup.macro_objects(self._keycodes)):
                if index < len(self._macros):
                    self._macros.set(index, macro)
        for entries, buffer in (
            (backup.tap_dance_objects(self._keycodes) if backup.tap_dances else [], self._tapdances),
            (backup.combo_objects(self._keycodes) if backup.combos else [], self._combos),
            (backup.key_override_objects(self._keycodes) if backup.key_overrides else [], self._overrides),
            (backup.alt_repeat_objects(self._keycodes) if backup.alt_repeat_keys else [], self._alt_repeats),
            (backup.leader_objects(self._keycodes) if backup.leaders else [], self._leaders),
        ):
            if buffer is None:
                continue
            for index, entry in enumerate(entries):
                if index < len(buffer):
                    buffer.set(index, entry)

        if backup.layer_names:
            for index, name in backup.layer_names.items():
                self._set_layer_name(index, name)
        for index, name in backup.macro_names.items():
            self._set_macro_name(index, name)
        if backup.board_settings:
            self._apply_board_settings(backup.board_settings)
        skipped_qmk = ""
        if backup.qmk_settings and self._qmk is not None:
            if _from_vial_firmware(backup):
                # Vial firmware stored some of these in other units; applying them
                # here would quietly change behaviour. Svalboard QMK files are fine.
                skipped_qmk = " Its QMK settings come from Vial firmware and were not applied."
            else:
                for qsid, value in backup.qmk_settings.items():
                    if qsid in self._qmk.supported:
                        self._qmk.set(qsid, value)
        if backup.macro_notes and self._macro_notes is not None:
            self._macro_notes.update(backup.macro_notes)
        self._rebuild_pages()
        self._show_layer(self._current_layer())
        unknown = backup.unknown_names(self._keycodes)
        missing = (
            f" Not on this keyboard, left empty: {', '.join(unknown)}." if unknown else ""
        )
        self.statusBar().showMessage(
            f"Loaded {backup.describe()}. Nothing has been written yet."
            f"{skipped_qmk}{missing}"
        )

    def _print_layers(self) -> None:
        if self._keyboard is None or self._changes is None:
            return
        state = self._keyboard.state
        chosen, _filter = QFileDialog.getSaveFileName(
            self,
            "Write a printable sheet",
            str(Path.home() / "svalboard-layers.html"),
            "HTML (*.html);;All files (*)",
        )
        if not chosen:
            return
        path = Path(chosen)
        if not path.suffix:
            path = path.with_suffix(".html")
        try:
            path.write_text(
                to_html(
                    layout=state.layout,
                    codes=self._changes.working,
                    keycodes=self._keycodes,
                    layers=state.capacities.layers,
                    layer_names=self._layer_names,
                    board=state.name,
                    colours=self._sheet_colours(),
                ),
                encoding="utf-8",
            )
        except OSError as exc:
            self._problem("Could not write the sheet", str(exc))
            return
        self.statusBar().showMessage(f"Wrote {path.name}. Open it and print.")

    def _sheet_colours(self):
        from .model.printable import SheetColours

        css = self._theme.css
        return SheetColours(
            background=css("window.background"),
            text=css("window.text"),
            dim=css("window.dim"),
            key_background=css("key.background"),
            key_border=css("key.border"),
            key_text=css("key.label.colour"),
        )

    # -- export and import -------------------------------------------------------

    def export_categories(self) -> list:
        """The categories the Export / Import panel offers, given what is connected."""
        from .model.eximport import Category, tag_all, untag_all

        categories = [
            Category(
                "ui",
                "白い熊 Svalboard UI (colours · fonts · sizes)",
                collect=lambda: tag_all(self._theme.to_payload()),
                apply=lambda payload: self._theme.from_payload(untag_all(payload)),
            )
        ]
        if self._keyboard is None or self._changes is None:
            for key, title in (
                ("keymap", "Keymap and layers"), ("macros", "Macros"),
                ("macronames", "Macro names"), ("macronotes", "Macro notes"),
                ("tapdances", "Tap dances"), ("combos", "Combos"),
                ("overrides", "Key overrides"), ("altrepeat", "Alternate repeat"),
                ("leaders", "Leader sequences"), ("qmk", "QMK settings"),
                ("board", "Board settings and layer colours"),
            ):
                categories.append(
                    Category(key, title, unavailable="no keyboard connected")
                )
        else:
            categories += [
                Category(
                    "keymap", "Keymap and layers",
                    collect=lambda: {
                        "keymap": self._current_backup().keymap,
                        "cosmetic": {str(k): v for k, v in self._layer_names.items()},
                    },
                    apply=self._apply_keymap_payload,
                ),
                Category("macros", "Macros",
                         collect=lambda: self._current_backup().macros,
                         apply=self._apply_macros_payload),
                Category("macronotes", "Macro notes",
                         collect=lambda: {str(k): v for k, v in self._macro_notes.all().items()},
                         apply=self._apply_macro_notes_payload),
                Category("tapdances", "Tap dances",
                         collect=lambda: self._current_backup().tap_dances,
                         apply=self._apply_tapdances_payload),
                Category("combos", "Combos",
                         collect=lambda: self._current_backup().combos,
                         apply=self._apply_combos_payload),
                Category("overrides", "Key overrides",
                         collect=lambda: self._current_backup().key_overrides,
                         apply=self._apply_overrides_payload),
                Category("altrepeat", "Alternate repeat",
                         collect=lambda: self._current_backup().alt_repeat_keys,
                         apply=lambda payload: self._restore(alt_repeat_keys=list(payload))),
                Category("leaders", "Leader sequences",
                         collect=lambda: self._current_backup().leaders,
                         apply=lambda payload: self._restore(leaders=list(payload))),
                Category("qmk", "QMK settings",
                         collect=lambda: {str(k): v for k, v in self._qmk_settings_now().items()},
                         apply=self._apply_qmk_payload),
                Category("board", "Board settings and layer colours",
                         collect=self._board_settings_by_key,
                         apply=self._apply_board_payload),
                Category("macronames", "Macro names",
                         collect=lambda: {str(k): v for k, v in self._macro_names().items()},
                         apply=self._apply_macro_names_payload),
            ]
        return categories

    def _apply_qmk_payload(self, payload) -> int:
        if self._qmk is None:
            return 0
        count = 0
        for key, value in dict(payload).items():
            try:
                qsid, number = int(key), int(value)
            except (TypeError, ValueError):
                continue
            if qsid in self._qmk.supported:
                self._qmk.set(qsid, number)
                count += 1
        self._rebuild_pages()
        return count

    def _apply_board_payload(self, payload) -> int:
        count = self._apply_board_settings(dict(payload))
        self._rebuild_pages()
        return count

    def _apply_macro_names_payload(self, payload) -> int:
        from .model.files import indexed

        names = indexed(payload)
        for index, name in names.items():
            self._set_macro_name(index, name)
        self._rebuild_pages()
        return len(names)

    def _restore(self, **fields) -> int:
        from .model.files import Backup

        backup = Backup(rows=self._changes.rows, cols=self._changes.cols, **fields)
        self._apply_backup(backup)
        # Only the collections are worth counting; `layers` is a number, not a
        # payload, and taking its length is what this used to do.
        return sum(
            len(value) for value in fields.values() if isinstance(value, (list, dict))
        )

    def _apply_keymap_payload(self, payload) -> int:
        keymap = payload.get("keymap") or []
        names = {int(k): v for k, v in (payload.get("cosmetic") or {}).items() if str(k).isdigit()}
        self._restore(keymap=keymap, layer_names=names, layers=len(keymap))
        return len(keymap)

    def _apply_macros_payload(self, payload) -> int:
        return self._restore(macros=list(payload))

    def _apply_macro_notes_payload(self, payload) -> int:
        from .model.files import indexed

        count = self._macro_notes.update(indexed(payload))
        self.macro_page.rebuild()
        return count

    def _apply_tapdances_payload(self, payload) -> int:
        return self._restore(tap_dances=list(payload))

    def _apply_combos_payload(self, payload) -> int:
        return self._restore(combos=list(payload))

    def _apply_overrides_payload(self, payload) -> int:
        return self._restore(key_overrides=list(payload))

    # -- settings ----------------------------------------------------------------

    def _open_settings(self) -> None:
        self._open_ui_settings()

    def _open_ui_settings(self) -> None:
        from .ui.settings.ui_page import UiSettingsWindow

        window = UiSettingsWindow(self._theme, self, categories=self.export_categories)
        window.show()

    def closeEvent(self, event) -> None:  # noqa: N802  (Qt naming)
        if self._changes is not None and self._changes.is_dirty:
            if not self._confirm(
                "Quit with unwritten changes?",
                f"{len(self._changes.pending())} changes have not been written to the "
                "keyboard and will be lost.",
                "Quit anyway",
            ):
                event.ignore()
                return
        if self._keyboard is not None:
            self._keyboard.close()
        super().closeEvent(event)


def main(argv: list[str] | None = None) -> int:
    application = QApplication(argv if argv is not None else sys.argv)
    application.setApplicationName(APPLICATION_NAME)
    application.setApplicationDisplayName(APPLICATION_NAME)
    application.setDesktopFileName("shiroikuma-svalboard")
    application.setWindowIcon(QIcon.fromTheme("shiroikuma-svalboard"))

    theme = Theme()
    window = MainWindow(theme)
    window.show()
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
