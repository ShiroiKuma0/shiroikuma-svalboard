# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The Help tab: the Svalboard documentation, downloaded, read offline.

The left column is the docs site's own sidebar followed by the Markdown pulled from
GitHub; the right is the page. **Update docs** fetches whatever changed on the web
(:mod:`svalboard.docs.update`), so the copy follows the docs without a new build of the
program. Typing in the search box lists the pages that mention the words, most
mentions first; Enter steps through them on the open page.

Pages are shown by Qt's own rich-text browser — no web engine. Pictures are drawn at
their own size or the width of the page, whichever is smaller, and redrawn when the
window is resized.
"""

from __future__ import annotations

import re
from pathlib import Path

from PyQt6.QtCore import QTimer, QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QFont, QKeySequence, QShortcut, QTextDocument
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSplitter,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ...docs.library import IMAGES, MEDIA, Library, plain_text
from ...docs.update import update
from ..theme import Theme
from ..widgets.firmware_dialog import Job
from ..widgets.house import PillButton

ROLE = Qt.ItemDataRole.UserRole
_IMG = re.compile(r"<img\b([^>]*)>")
_ATTR = re.compile(r'(\w[\w-]*)="([^"]*)"')


class DocBrowser(QTextBrowser):
    """A text browser that leaves link handling to the page and knows the mouse's
    back and forward buttons."""

    back = pyqtSignal()
    forward = pyqtSignal()

    def mousePressEvent(self, event) -> None:  # noqa: N802  (Qt naming)
        if event.button() == Qt.MouseButton.BackButton:
            self.back.emit()
        elif event.button() == Qt.MouseButton.ForwardButton:
            self.forward.emit()
        else:
            super().mousePressEvent(event)


class HelpPage(QWidget):
    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._library = Library.load()
        self._texts: dict[str, str] = {}
        self._history: list[tuple[str, str]] = []
        self._position = -1
        self._current = ""
        self._shown_width = 0
        self._job: Job | None = None

        self.back_button = PillButton("Back", theme, compact=True)
        self.forward_button = PillButton("Forward", theme, compact=True)
        self.back_button.clicked.connect(self.go_back)
        self.forward_button.clicked.connect(self.go_forward)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search the docs")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(360)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        self.search.returnPressed.connect(self._next_match)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.update_button = PillButton("Update docs", theme, compact=True)
        self.update_button.setToolTip(
            "Fetch the pages that changed on docs.svalboard.com and the Svalboard "
            "repositories on GitHub."
        )
        self.update_button.clicked.connect(self.start_update)

        bar = QHBoxLayout()
        bar.setContentsMargins(8, 6, 8, 6)
        bar.setSpacing(8)
        bar.addWidget(self.back_button)
        bar.addWidget(self.forward_button)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.status, 2)
        bar.addWidget(self.update_button)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.itemClicked.connect(self._on_item)
        self.tree.itemActivated.connect(self._on_item)

        self.browser = DocBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._on_link)
        self.browser.back.connect(self.go_back)
        self.browser.forward.connect(self.go_forward)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.tree)
        self.splitter.addWidget(self.browser)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([280, 900])

        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addLayout(bar)
        column.addWidget(self.splitter, 1)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(250)
        self._search_timer.timeout.connect(self._run_search)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(200)
        self._resize_timer.timeout.connect(self._refit)

        for keys, slot in (("Alt+Left", self.go_back), ("Alt+Right", self.go_forward)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(slot)

        theme.changed.connect(self._restyle)
        self._restyle()
        self._fill_tree()
        self._show_status()
        self._open_first()

    # -- the library -----------------------------------------------------------------

    def _fill_tree(self) -> None:
        self.tree.clear()
        bold = QFont(self.tree.font())
        bold.setBold(True)
        for group in self._library.groups:
            parent = QTreeWidgetItem([group.title])
            parent.setFont(0, bold)
            parent.setFlags(parent.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.tree.addTopLevelItem(parent)
            for item in group.items:
                if item.page not in self._library.pages:
                    continue
                child = QTreeWidgetItem([item.title])
                child.setData(0, ROLE, (item.page, item.anchor))
                parent.addChild(child)
            parent.setExpanded(not group.title.endswith("(GitHub)"))

    def _show_status(self, text: str = "") -> None:
        if text:
            self.status.setText(text)
        elif self._library.empty:
            self.status.setText("Not downloaded yet.")
        else:
            self.status.setText(
                f"{len(self._library.pages)} pages, downloaded {self._library.updated}."
            )
        self.update_button.setText("Download docs" if self._library.empty else "Update docs")
        self._update_history_buttons()

    def _open_first(self) -> None:
        if self._library.empty:
            self._show_empty()
            return
        first = "site-index" if "site-index" in self._library.pages else next(iter(self._library.pages))
        self.open_page(first)

    def _show_empty(self) -> None:
        self._current = ""
        self.browser.setHtml(
            "<h1>Svalboard documentation</h1>"
            "<p>The Svalboard docs — the user guide, hardware care and repairs, the build "
            "guide, firmware, and the firmware’s own notes on GitHub — can be read here "
            "without a network once they are downloaded.</p>"
            "<p>Press <b>Download docs</b> above. It fetches about 20 MB from "
            "docs.svalboard.com and github.com/svalboard into "
            f"“{self._library.directory}”. <b>Update docs</b> later fetches only what "
            "changed.</p>"
        )

    # -- showing a page --------------------------------------------------------------

    def open_page(self, key: str, anchor: str = "", *, record: bool = True) -> None:
        if key not in self._library.pages:
            return
        if record:
            del self._history[self._position + 1:]
            self._history.append((key, anchor))
            self._position = len(self._history) - 1
        if key != self._current:
            self._current = key
            self._render()
        if anchor:
            # The layout must exist before Qt can find where an anchor is.
            QTimer.singleShot(0, lambda: self.browser.scrollToAnchor(anchor))
        else:
            self.browser.verticalScrollBar().setValue(0)
        self._select_in_tree(key, anchor)
        self._update_history_buttons()

    def _render(self) -> None:
        try:
            text = self._library.read_page(self._current)
        except OSError as exc:
            self.browser.setHtml(f"<p>The page could not be read: {exc}</p>")
            return
        self._shown_width = self.browser.viewport().width()
        self.browser.setHtml(self._fit_pictures(text, self._shown_width))

    def _fit_pictures(self, text: str, width: int) -> str:
        """Point pictures at the copy on disk and size them to the page."""
        room = max(160, width - 64)
        base = self._library.directory.as_uri() + "/"

        def fit(match: re.Match) -> str:
            attrs = dict(_ATTR.findall(match.group(1)))
            src = attrs.get("src", "")
            if src.startswith("../"):
                if not (self._library.directory / src[3:]).is_file():
                    alt = attrs.get("alt", "") or "picture"
                    return f'<span class="missing">[{alt}]</span>'
                src = base + src[3:]
            try:
                w, h = int(attrs.get("width", 0)), int(attrs.get("height", 0))
            except ValueError:
                w = h = 0
            limit = min(room, int(attrs.get("data-maxw", 0) or room))
            size = ""
            if w and h:
                shown = min(w, limit)
                size = f' width="{shown}" height="{round(h * shown / w)}"'
            elif w:
                size = f' width="{min(w, limit)}"'
            return f'<img src="{src}"{size}>'

        return _IMG.sub(fit, text)

    def resizeEvent(self, event) -> None:  # noqa: N802  (Qt naming)
        super().resizeEvent(event)
        self._resize_timer.start()

    def _refit(self) -> None:
        if not self._current:
            return
        if abs(self.browser.viewport().width() - self._shown_width) < 24:
            return
        bar = self.browser.verticalScrollBar()
        fraction = bar.value() / bar.maximum() if bar.maximum() else 0.0
        self._render()
        QTimer.singleShot(0, lambda: bar.setValue(round(fraction * bar.maximum())))

    def _select_in_tree(self, key: str, anchor: str) -> None:
        best = None
        for n in range(self.tree.topLevelItemCount()):
            group = self.tree.topLevelItem(n)
            for m in range(group.childCount()):
                item = group.child(m)
                data = item.data(0, ROLE)
                if not data or data[0] != key:
                    continue
                if data[1] == anchor:
                    best = item
                    break
                if best is None and not data[1]:
                    best = item
            if best is not None and best.data(0, ROLE)[1] == anchor:
                break
        if best is not None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(best)
            self.tree.blockSignals(False)

    # -- moving about ----------------------------------------------------------------

    def _on_item(self, item: QTreeWidgetItem, _column: int = 0) -> None:
        data = item.data(0, ROLE)
        if not data:
            item.setExpanded(not item.isExpanded())
            return
        key, anchor = data
        self.open_page(key, anchor)
        term = self.search.text().strip()
        if term and not anchor:
            QTimer.singleShot(0, lambda: self.browser.find(term))

    def _on_link(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return
        path = url.path()
        fragment = url.fragment()
        if not path:
            if fragment:
                self.open_page(self._current, fragment)
            return
        if path.startswith(("../" + IMAGES + "/", "../" + MEDIA + "/")):
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._library.directory / path[3:])))
            return
        name = Path(path).name
        if name.endswith(".html"):
            self.open_page(name[:-5], fragment)

    def go_back(self) -> None:
        if self._position > 0:
            self._position -= 1
            self.open_page(*self._history[self._position], record=False)

    def go_forward(self) -> None:
        if self._position < len(self._history) - 1:
            self._position += 1
            self.open_page(*self._history[self._position], record=False)

    def _update_history_buttons(self) -> None:
        self.back_button.setEnabled(self._position > 0)
        self.forward_button.setEnabled(self._position < len(self._history) - 1)

    # -- searching -------------------------------------------------------------------

    def _text_of(self, key: str) -> str:
        if key not in self._texts:
            try:
                self._texts[key] = plain_text(self._library.read_page(key)).lower()
            except OSError:
                self._texts[key] = ""
        return self._texts[key]

    def _run_search(self) -> None:
        term = self.search.text().strip().lower()
        if len(term) < 2:
            self._fill_tree()
            self._select_in_tree(self._current, "")
            return
        words = term.split()
        hits = []
        for key, info in self._library.pages.items():
            text = self._text_of(key)
            if all(word in text for word in words):
                hits.append((sum(text.count(word) for word in words), info.title, key))
        hits.sort(key=lambda hit: (-hit[0], hit[1].lower()))
        self.tree.clear()
        group = QTreeWidgetItem([f"{len(hits)} page{'s' if len(hits) != 1 else ''} found"])
        bold = QFont(self.tree.font())
        bold.setBold(True)
        group.setFont(0, bold)
        group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
        self.tree.addTopLevelItem(group)
        for count, title, key in hits:
            item = QTreeWidgetItem([f"{title} ({count})"])
            item.setData(0, ROLE, (key, ""))
            group.addChild(item)
        group.setExpanded(True)

    def _next_match(self) -> None:
        term = self.search.text().strip()
        if not term or not self._current:
            return
        if not self.browser.find(term):
            # Wrap round to the top of the page.
            cursor = self.browser.textCursor()
            cursor.movePosition(cursor.MoveOperation.Start)
            self.browser.setTextCursor(cursor)
            self.browser.find(term)

    def find_shortcut(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    # -- updating --------------------------------------------------------------------

    def start_update(self) -> None:
        if self._job is not None:
            return
        self.update_button.setEnabled(False)
        self._show_status("Starting…")
        job = Job(lambda report: update(report), self)
        job.reported.connect(lambda _kind, data: self.status.setText(str(data.get("text", ""))))
        job.succeeded.connect(self._update_done)
        job.failed.connect(self._update_failed)
        job.finished.connect(self._job_finished)
        self._job = job
        job.start()

    def _job_finished(self) -> None:
        self._job = None
        self.update_button.setEnabled(True)

    def _update_done(self, outcome) -> None:
        current, anchor = self._current, ""
        self._library = Library.load()
        self._texts.clear()
        self._history = [h for h in self._history if h[0] in self._library.pages]
        self._position = len(self._history) - 1
        self._fill_tree()
        self._current = ""
        if current in self._library.pages:
            self.open_page(current, anchor, record=False)
        else:
            self._open_first()
        text = outcome.summary()
        if outcome.problems:
            text += " Not everything could be fetched: " + " ".join(outcome.problems)
        self._show_status(text)

    def _update_failed(self, message: str) -> None:
        self._show_status(f"The update failed; the copy is as it was. {message}")

    # -- looks -----------------------------------------------------------------------

    def _restyle(self) -> None:
        theme = self._theme

        def hex_of(key: str) -> str:
            return QColor(str(theme[key])).name()

        text, dim, back = hex_of("window.text"), hex_of("window.dim"), hex_of("window.background")
        warn, heading = hex_of("window.warning"), hex_of("heading.section.colour")
        self.status.setStyleSheet(f"color: {theme.css('window.dim')};")
        self.browser.setStyleSheet(
            f"QTextBrowser {{ background: {theme.css('window.background')};"
            f" color: {theme.css('window.text')}; border: none; padding: 8px 16px; }}"
        )
        css = f"""
            body {{ color: {text}; background-color: {back}; }}
            a {{ color: {text}; text-decoration: underline; }}
            h1 {{ color: {heading}; font-size: 22pt; font-weight: bold; }}
            h2 {{ color: {heading}; font-size: 18pt; font-weight: bold; margin-top: 18px; }}
            h3 {{ color: {heading}; font-size: 15pt; font-weight: bold; margin-top: 12px; }}
            h4 {{ color: {heading}; font-size: 13pt; font-weight: bold; }}
            p.lead {{ color: {dim}; font-size: 13pt; }}
            p.caption {{ color: {dim}; }}
            span.missing {{ color: {dim}; }}
            code {{ font-family: monospace; }}
            pre {{ font-family: monospace; background-color: #1a1a00; }}
            table {{ border-collapse: collapse; }}
            th {{ border: 1px solid {dim}; padding: 4px; font-weight: bold; }}
            td {{ border: 1px solid {dim}; padding: 4px; }}
            table.aside td {{ border: 2px solid {text}; padding: 8px; }}
            table.aside-tip td {{ border: 2px solid {dim}; padding: 8px; }}
            table.aside-caution td {{ border: 2px solid {warn}; padding: 8px; }}
            table.card td {{ border: none; padding: 4px; }}
        """
        document: QTextDocument = self.browser.document()
        document.setDefaultStyleSheet(css)
        if self._current:
            self._render()
