# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""A small HTML tree: enough to cut a page down to its article and rewrite it.

The standard library parses HTML but builds no tree, and the pages are rewritten in
ways a regex cannot do safely — dropping one of four images in a figure, turning an
aside into a box, following a link to see where it points. This module builds a plain
element tree from :class:`html.parser.HTMLParser` and writes it back out. It is not a
browser's parser: it closes what the page opens, which a generated site does.
"""

from __future__ import annotations

import html
from collections.abc import Callable, Iterator
from html.parser import HTMLParser

#: Elements that never have content or a closing tag.
VOID = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)
#: Elements whose content is text, never markup.
RAW = frozenset({"script", "style"})


class Element:
    """One element; ``children`` holds elements and strings."""

    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict[str, str] | None = None) -> None:
        self.tag = tag
        self.attrs: dict[str, str] = dict(attrs or {})
        self.children: list[Element | str] = []
        self.parent: Element | None = None

    # -- reading --------------------------------------------------------------------

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def has_class(self, name: str) -> bool:
        return name in self.classes

    def iter(self) -> Iterator[Element]:
        """This element and every element below it, in document order."""
        yield self
        for child in list(self.children):
            if isinstance(child, Element):
                yield from child.iter()

    def find(self, match: Callable[[Element], bool]) -> Element | None:
        return next((e for e in self.iter() if match(e)), None)

    def find_all(self, match: Callable[[Element], bool]) -> list[Element]:
        return [e for e in self.iter() if match(e)]

    def text(self) -> str:
        parts: list[str] = []
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag not in RAW:
                parts.append(child.text())
        return "".join(parts)

    # -- changing -------------------------------------------------------------------

    def append(self, child: Element | str) -> None:
        if isinstance(child, Element):
            child.parent = self
        self.children.append(child)

    def remove(self) -> None:
        """Take this element out of its parent."""
        if self.parent is not None:
            self.parent.children = [c for c in self.parent.children if c is not self]
            self.parent = None

    def replace_with(self, *items: Element | str) -> None:
        parent = self.parent
        if parent is None:
            return
        index = next(i for i, c in enumerate(parent.children) if c is self)
        for item in items:
            if isinstance(item, Element):
                item.parent = parent
        parent.children[index:index + 1] = list(items)
        self.parent = None

    def unwrap(self) -> None:
        """Put this element's children where it stood."""
        self.replace_with(*self.children)

    # -- writing --------------------------------------------------------------------

    def html(self) -> str:
        return "".join(_serialise(self))

    def inner_html(self) -> str:
        return "".join(
            html.escape(c, quote=False) if isinstance(c, str) else c.html()
            for c in self.children
        )


def _serialise(element: Element) -> Iterator[str]:
    attrs = "".join(
        f' {name}="{html.escape(value, quote=True)}"' if value is not None else f" {name}"
        for name, value in element.attrs.items()
    )
    yield f"<{element.tag}{attrs}>"
    if element.tag in VOID:
        return
    for child in element.children:
        if isinstance(child, str):
            yield child if element.tag in RAW else html.escape(child, quote=False)
        else:
            yield from _serialise(child)
    yield f"</{element.tag}>"


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("#root")
        self._stack = [self.root]

    def handle_starttag(self, tag, attrs) -> None:  # noqa: D102
        element = Element(tag, {k: (v if v is not None else "") for k, v in attrs})
        self._stack[-1].append(element)
        if tag not in VOID:
            self._stack.append(element)

    def handle_startendtag(self, tag, attrs) -> None:  # noqa: D102
        element = Element(tag, {k: (v if v is not None else "") for k, v in attrs})
        self._stack[-1].append(element)

    def handle_endtag(self, tag) -> None:  # noqa: D102
        # Close up to the matching element; an end tag with no open match is ignored.
        for depth in range(len(self._stack) - 1, 0, -1):
            if self._stack[depth].tag == tag:
                del self._stack[depth:]
                return

    def handle_data(self, data) -> None:  # noqa: D102
        self._stack[-1].append(data)


def parse(text: str) -> Element:
    """The document as a tree under a ``#root`` element."""
    builder = _Builder()
    builder.feed(text)
    builder.close()
    return builder.root


def by_class(name: str) -> Callable[[Element], bool]:
    return lambda e: name in e.classes


def by_tag(*tags: str) -> Callable[[Element], bool]:
    return lambda e: e.tag in tags
