# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The offline copy of the Svalboard documentation: where it lives, and how a page
from the web becomes a page the Help tab can show.

Two kinds of source feed it, both listed in ``sources.json``:

* **The docs site** (docs.svalboard.com). Its sitemap names every page, so a page
  added on the web arrives with the next update without any change here. Each page is
  cut down to its article: the site's chrome, scripts and the light-theme and shaded
  variants of every drawing go; the dark line drawings, tables, notes and links stay.
* **Markdown on GitHub** (``svalboard/qmk`` and others). GitHub renders it to HTML;
  a directory in the list brings every ``.md`` file in it, again including new ones.

Nothing of the documentation ships with the program — the site has no licence that
would allow passing it on. The person's own copy is downloaded by the program, on
request, into “~/.local/share/shiroikuma-svalboard/docs/”.

The rewriting here is pure (text in, text out) so it is tested without a network;
:mod:`svalboard.docs.update` does the fetching.
"""

from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .html import Element, by_class, by_tag, parse

MANIFEST = "manifest.json"
PAGES = "pages"
IMAGES = "img"
MEDIA = "media"
#: Raised whenever the conversion changes, so the next update converts every page
#: again instead of keeping GitHub files whose hash has not moved.
FORMAT = 1

#: Attributes kept on any element; everything else is the site's styling or scripts.
KEEP_ATTRS = frozenset(
    {"href", "src", "alt", "title", "width", "height", "id", "name", "colspan",
     "rowspan", "class", "data-maxw", "start"}
)
#: Classes the Help tab's stylesheet styles; every other class is dropped.
KEEP_CLASSES = frozenset({"aside", "aside-caution", "aside-tip", "lead", "caption", "card"})

#: The width a picture is fetched at when the site offers several (its ``srcset``).
WANTED_WIDTH = 960


# -- where things are ------------------------------------------------------------------

def data_directory() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "shiroikuma-svalboard" / "docs"


def load_sources(directory: Path | None = None) -> dict:
    """The list of sources: the copy beside the docs when there is one, else ours.

    A ``sources.json`` in the docs directory overrides the built-in list, so a source
    can be added or moved without a new build of the program.
    """
    override = (directory or data_directory()) / "sources.json"
    for path in (override, Path(__file__).with_name("sources.json")):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
    return {"site": None, "github": []}


# -- the manifest ----------------------------------------------------------------------

@dataclass
class NavItem:
    title: str
    page: str
    anchor: str = ""


@dataclass
class NavGroup:
    title: str
    items: list[NavItem] = field(default_factory=list)


@dataclass
class PageInfo:
    title: str
    url: str
    source: str
    sha: str = ""
    digest: str = ""


@dataclass
class Library:
    """What is downloaded: the pages, the navigation, and when it was fetched."""

    directory: Path
    updated: str = ""
    groups: list[NavGroup] = field(default_factory=list)
    pages: dict[str, PageInfo] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not self.pages

    def page_path(self, key: str) -> Path:
        return self.directory / PAGES / f"{key}.html"

    def read_page(self, key: str) -> str:
        return self.page_path(key).read_text(encoding="utf-8")

    @classmethod
    def load(cls, directory: Path | None = None) -> Library:
        directory = directory or data_directory()
        library = cls(directory)
        try:
            raw = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return library
        if raw.get("format") != FORMAT:
            return library
        library.updated = str(raw.get("updated", ""))
        library.groups = [
            NavGroup(g["title"], [NavItem(**item) for item in g.get("items", [])])
            for g in raw.get("groups", [])
        ]
        library.pages = {
            key: PageInfo(**info) for key, info in raw.get("pages", {}).items()
            if library.page_path(key).is_file()
        }
        return library

    def save(self) -> None:
        payload = {
            "format": FORMAT,
            "updated": self.updated,
            "groups": [
                {"title": g.title, "items": [vars(item) for item in g.items]}
                for g in self.groups
            ],
            "pages": {key: vars(info) for key, info in self.pages.items()},
        }
        self.directory.mkdir(parents=True, exist_ok=True)
        target = self.directory / MANIFEST
        partial = target.with_suffix(".part")
        partial.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        partial.replace(target)


# -- a converted page ------------------------------------------------------------------

@dataclass
class Converted:
    title: str
    html: str
    #: Remote URL → path under the docs directory (“img/…”, “media/…”).
    files: dict[str, str] = field(default_factory=dict)

    @property
    def digest(self) -> str:
        return hashlib.sha1(self.html.encode("utf-8")).hexdigest()


def document(title: str, body: str, lead: str = "") -> str:
    """A whole page around a converted body."""
    from html import escape

    lead_html = f'<p class="lead">{escape(lead)}</p>' if lead else ""
    return (
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        f"<title>{escape(title)}</title></head><body>"
        f"<h1>{escape(title)}</h1>{lead_html}{body}</body></html>"
    )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "index"


def site_key(path: str) -> str:
    """``/keybard/touchpad/`` → ``site-keybard-touchpad``; the home page is ``site-index``."""
    return "site-" + _slug(path.strip("/") or "index")


def github_key(repo: str, path: str) -> str:
    name = repo.split("/")[-1]
    return "gh-" + _slug(f"{name}-{posixpath.splitext(path)[0]}")


def _local_name(url: str, directory: str) -> str:
    """A file name for a downloaded picture: the remote name, made unique by a hash
    when the name alone says nothing (GitHub's proxied pictures)."""
    base = posixpath.basename(urlsplit(url).path) or "file"
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base)
    if "." not in base or len(base) > 80 or "githubusercontent" in url:
        stem, ext = posixpath.splitext(base)
        digest = hashlib.sha1(url.encode()).hexdigest()[:12]
        base = f"{digest}-{stem[:40]}{ext}"
    return f"{directory}/{base}"


def _clean_attributes(root: Element) -> None:
    for element in root.iter():
        for name in list(element.attrs):
            if name not in KEEP_ATTRS:
                del element.attrs[name]
        if "class" in element.attrs:
            kept = " ".join(c for c in element.attrs["class"].split() if c in KEEP_CLASSES)
            if kept:
                element.attrs["class"] = kept
            else:
                del element.attrs["class"]


def _drop(root: Element, match) -> None:
    for element in root.find_all(match):
        element.remove()


def _box(element: Element, kind: str, title: str) -> None:
    """Turn a note into a one-cell table: a document in Qt draws borders and
    backgrounds on tables, not on divs or asides."""
    classes = "aside" + (f" aside-{kind}" if kind in ("caution", "tip") else "")
    table = Element("table", {"class": classes, "width": "100%"})
    row = Element("tr")
    cell = Element("td")
    table.append(row)
    row.append(cell)
    if title:
        heading = Element("p")
        strong = Element("b")
        strong.append(title)
        heading.append(strong)
        cell.append(heading)
    for child in element.children:
        cell.append(child)
    element.replace_with(table)


def _choose_source(img: Element) -> tuple[str, float]:
    """The picture to fetch and how much smaller than ``width`` it is drawn.

    ``srcset`` with widths (``480w``) offers sizes of one picture: take the smallest at
    least :data:`WANTED_WIDTH` wide. With densities (``2x``) the plain ``src`` is the
    one drawn at its stated size.
    """
    src = img.attrs.get("src", "")
    srcset = img.attrs.get("srcset", "")
    candidates = []
    for part in srcset.split(","):
        bits = part.split()
        if len(bits) == 2 and bits[1].endswith("w") and bits[1][:-1].isdigit():
            candidates.append((int(bits[1][:-1]), bits[0]))
    if not candidates:
        return src, 1.0
    candidates.sort()
    width, url = next(((w, u) for w, u in candidates if w >= WANTED_WIDTH), candidates[-1])
    return url, float(width)


def _size_image(img: Element, url: str, chosen_width: float, max_width: int = 0) -> None:
    try:
        width = int(img.attrs.get("width", "0"))
        height = int(img.attrs.get("height", "0"))
    except ValueError:
        width = height = 0
    if chosen_width > 1 and width:
        height = round(height * chosen_width / width) if height else 0
        width = int(chosen_width)
    img.attrs = {"src": url, "alt": img.attrs.get("alt", "")}
    if width and height:
        img.attrs["width"] = str(width)
        img.attrs["height"] = str(height)
    if max_width:
        img.attrs["data-maxw"] = str(max_width)


def _caption(text_or_children, href: str = "") -> Element:
    paragraph = Element("p", {"class": "caption"})
    if href:
        link = Element("a", {"href": href})
        link.append(text_or_children)
        paragraph.append(link)
    else:
        paragraph.append(text_or_children)
    return paragraph


# -- the docs site ---------------------------------------------------------------------

def site_pages_from_sitemap(xml: str) -> list[str]:
    """Every ``<loc>`` in a sitemap (or sitemap index)."""
    return [loc.strip() for loc in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", xml)]


def site_link(href: str, page_url: str, base: str, known: set[str]) -> str:
    """Where a link on a site page should go in the offline copy.

    A page that was downloaded opens offline (``site-x.html#anchor``); anything else —
    other sites, files, pages the sitemap does not list — opens on the web.
    """
    if not href or href.startswith(("#", "mailto:", "../")):
        return href  # an anchor, an address, or a file of the copy itself
    absolute = urljoin(page_url, href)
    parts = urlsplit(absolute)
    if absolute.startswith(base) or parts.netloc == urlsplit(base).netloc:
        key = site_key(parts.path)
        if key in known:
            return f"{key}.html" + (f"#{parts.fragment}" if parts.fragment else "")
    return absolute


def convert_site_page(text: str, url: str, base: str, known: set[str]) -> Converted:
    root = parse(text)
    h1 = root.find(lambda e: e.tag == "h1")
    title = h1.text().strip() if h1 else ""
    if not title:
        head = root.find(by_tag("title"))
        title = (head.text() if head else url).split(" | ")[0].strip()
    meta = root.find(lambda e: e.tag == "meta" and e.attrs.get("name") == "description")
    lead = meta.attrs.get("content", "") if meta else ""

    content = root.find(by_class("sl-markdown-content")) or Element("div")
    files: dict[str, str] = {}

    def fetch(src: str, directory: str = IMAGES) -> str:
        remote = urljoin(url, src)
        local = _local_name(remote, directory)
        files[remote] = local
        return "../" + local

    # The site's machinery: scripts, icons, screen-reader labels, copy buttons.
    _drop(content, by_tag("script", "style", "template", "svg"))
    _drop(content, lambda e: e.classes & {"sl-anchor-link", "sr-only", "copy", "yt-play"})
    # Every drawing comes four times (line or shaded, light or dark) and some pictures
    # twice (light or dark): keep the one made for a dark page.
    _drop(content, lambda e: e.has_class("cad-v") and not e.has_class("cad-line-dark"))
    _drop(content, lambda e: e.classes & {"pic-light", "shot-light"})

    for figure in content.find_all(by_class("yt")):
        caption = figure.find(by_tag("figcaption"))
        link = caption.find(by_tag("a")) if caption else None
        href = link.attrs.get("href", "") if link else ""
        img = figure.find(by_tag("img"))
        replacement = Element("p")
        if img is not None and href:
            anchor = Element("a", {"href": href})
            src, w = _choose_source(img)
            _size_image(img, fetch(src), w, 480)
            anchor.append(img)
            replacement.append(anchor)
        label = caption.text().replace(" · open on YouTube", "").strip() if caption else ""
        figure.replace_with(
            replacement, _caption(f"▶ {label or 'Video'} (opens on YouTube)", href)
        )

    for video in content.find_all(by_tag("video")):
        mp4 = next(
            (s for s in re.findall(r'src="([^"]+\.mp4)"', video.html())), ""
        )
        poster = video.attrs.get("poster", "")
        replacement = Element("p")
        target = fetch(mp4, MEDIA) if mp4 else ""
        if poster:
            img = Element("img", {"src": poster, "width": video.attrs.get("width", ""),
                                  "height": video.attrs.get("height", "")})
            _size_image(img, fetch(poster), 1.0)
            if target:
                anchor = Element("a", {"href": target})
                anchor.append(img)
                replacement.append(anchor)
            else:
                replacement.append(img)
        note = video.attrs.get("aria-label", "") or "A short clip"
        video.replace_with(replacement, _caption(f"▶ Play the clip: {note}", target))

    _drop(content, by_tag("source"))

    for img in content.find_all(by_tag("img")):
        if img.attrs.get("src", "").startswith("../"):
            continue  # a video's poster or a YouTube picture, already done
        src, w = _choose_source(img)
        if not src:
            img.remove()
            continue
        cap = 0
        ancestors = []
        node = img.parent
        while node is not None:
            ancestors.append(node)
            node = node.parent
        names = set().union(*(a.classes for a in ancestors)) if ancestors else set()
        if names & {"store-item-pic", "store-item"}:
            cap = 160
        elif names & {"section-card-pic", "section-card"}:
            cap = 240
        elif "opening-fig" in names:
            cap = 360
        _size_image(img, fetch(src), w, cap)

    # Cards (a picture beside a title and a line) become a two-cell table each.
    for card in content.find_all(by_class("section-card")):
        href = card.attrs.get("href", "")
        img = card.find(by_tag("img"))
        title_el = card.find(by_class("section-card-title"))
        desc_el = card.find(by_class("section-card-desc"))
        table = Element("table", {"class": "card"})
        row = Element("tr")
        table.append(row)
        left, right = Element("td"), Element("td")
        row.append(left)
        row.append(right)
        if img is not None:
            link = Element("a", {"href": href})
            link.append(img)
            left.append(link)
        link = Element("a", {"href": href})
        bold = Element("b")
        bold.append(title_el.text() if title_el else "")
        link.append(bold)
        right.append(link)
        if desc_el is not None:
            right.append(Element("br"))
            right.append(desc_el.text())
        card.replace_with(table)

    for aside in content.find_all(by_class("starlight-aside")):
        title_el = aside.find(by_class("starlight-aside__title"))
        title_text = title_el.text().strip() if title_el else ""
        if title_el is not None:
            title_el.remove()
        kind = next((c.split("--")[1] for c in aside.classes if c.startswith("starlight-aside--")), "note")
        body = aside.find(by_class("starlight-aside__content")) or aside
        _box_from(aside, body, kind, title_text)
    for aside in content.find_all(by_class("older-notes")):
        title_el = aside.find(by_class("older-notes-title"))
        title_text = title_el.text().strip() if title_el else "Older builds"
        if title_el is not None:
            title_el.remove()
        _box(aside, "note", title_text)

    for figcaption in content.find_all(by_tag("figcaption")):
        figcaption.tag = "p"
        figcaption.attrs = {"class": "caption"}
    for element in content.find_all(lambda e: e.tag in ("figure", "picture", "nav", "button")
                                    or e.classes & {"sl-heading-wrapper", "expressive-code", "frame"}):
        element.unwrap()
    for element in content.find_all(by_tag("a")):
        if "href" in element.attrs:
            element.attrs["href"] = site_link(element.attrs["href"], url, base, known)

    _name_anchors(content)
    _clean_attributes(content)
    return Converted(title, document(title, content.inner_html(), lead), files)


def _box_from(aside: Element, body: Element, kind: str, title: str) -> None:
    if body is not aside:
        aside.children = list(body.children)
    _box(aside, kind, title)


def _name_anchors(root: Element, prefix: str = "") -> None:
    """Give every ``id`` an ``<a name>`` too — Qt's document scrolls to names."""
    for element in root.find_all(lambda e: "id" in e.attrs):
        name = element.attrs["id"]
        if prefix and name.startswith(prefix):
            name = name[len(prefix):]
        if element.tag == "a" and "href" not in element.attrs:
            element.attrs = {"name": name}
            continue
        marker = Element("a", {"name": name})
        element.children.insert(0, marker)
        marker.parent = element


def site_navigation(text: str, base: str, known: set[str]) -> list[NavGroup]:
    """The site's sidebar: its groups, in order, with the pages and sections in each."""
    root = parse(text)
    holder = root.find(by_tag("sl-sidebar-state-persist"))
    if holder is None:
        return []
    groups: list[NavGroup] = []
    for details in holder.find_all(by_tag("details")):
        summary = details.find(by_tag("summary"))
        title = summary.text().strip() if summary else ""
        group = NavGroup(title)
        nested = details.find_all(by_tag("details"))[1:]
        for link in details.find_all(by_tag("a")):
            if any(link in n.iter() for n in nested):
                continue
            target = site_link(link.attrs.get("href", ""), base, base, known)
            if not target.endswith(".html") and ".html#" not in target:
                continue
            page, _, anchor = target.partition("#")
            group.items.append(NavItem(link.text().strip(), page[:-5], anchor))
        if group.items:
            groups.append(group)
    return groups


# -- Markdown on GitHub ------------------------------------------------------------

@dataclass(frozen=True)
class RepoFile:
    repo: str
    ref: str
    path: str

    @property
    def key(self) -> str:
        return github_key(self.repo, self.path)

    @property
    def web_url(self) -> str:
        return f"https://github.com/{self.repo}/blob/{self.ref or 'HEAD'}/{self.path}"

    @property
    def raw_base(self) -> str:
        directory = posixpath.dirname(self.path)
        return f"https://raw.githubusercontent.com/{self.repo}/{self.ref or 'HEAD'}/" + (
            f"{directory}/" if directory else ""
        )


def github_link(href: str, file: RepoFile, known: dict[tuple[str, str], str]) -> str:
    """A link in a rendered Markdown file: to another downloaded file offline, to a
    heading in the same file as an anchor, else to GitHub."""
    if not href or href.startswith(("#", "mailto:")):
        return href
    parts = urlsplit(href)
    if parts.scheme or parts.netloc:
        return href
    target = posixpath.normpath(posixpath.join(posixpath.dirname(file.path), parts.path))
    key = known.get((file.repo, target))
    if key:
        return f"{key}.html" + (f"#{parts.fragment}" if parts.fragment else "")
    url = f"https://github.com/{file.repo}/blob/{file.ref or 'HEAD'}/{target}"
    return url + (f"#{parts.fragment}" if parts.fragment else "")


def convert_github_page(text: str, file: RepoFile, known: dict[tuple[str, str], str]) -> Converted:
    root = parse(text)
    article = root.find(by_class("markdown-body")) or root
    files: dict[str, str] = {}

    _drop(article, by_tag("svg", "script", "style"))
    for anchor in article.find_all(by_class("anchor")):
        name = anchor.attrs.get("id", "").removeprefix("user-content-")
        anchor.replace_with(Element("a", {"name": name}) if name else "")
    for alert in article.find_all(by_class("markdown-alert")):
        title_el = alert.find(by_class("markdown-alert-title"))
        title = title_el.text().strip() if title_el else ""
        if title_el is not None:
            title_el.remove()
        kind = "caution" if alert.classes & {"markdown-alert-caution", "markdown-alert-warning"} else (
            "tip" if alert.has_class("markdown-alert-tip") else "note")
        _box(alert, kind, title)
    for img in article.find_all(by_tag("img")):
        src = img.attrs.get("data-canonical-src") or img.attrs.get("src", "")
        if not src:
            img.remove()
            continue
        remote = urljoin(file.raw_base, src)
        local = _local_name(remote, IMAGES)
        files[remote] = local
        _size_image(img, "../" + local, 1.0)
    for element in article.find_all(lambda e: e.classes & {"markdown-heading", "highlight"}):
        element.unwrap()
    for element in article.find_all(by_tag("a")):
        if "href" in element.attrs:
            element.attrs["href"] = github_link(element.attrs["href"], file, known)
    _name_anchors(article, prefix="user-content-")

    h1 = article.find(by_tag("h1"))
    title = h1.text().strip() if h1 else ""
    if not title:
        stem = posixpath.splitext(posixpath.basename(file.path))[0]
        name = file.repo.split("/")[-1] if stem.lower() == "readme" else stem
        title = name.replace("-", " ").replace("_", " ").capitalize()
    if h1 is not None:
        h1.remove()
    _clean_attributes(article)
    lead = f"From {file.repo}, “{file.path}”."
    return Converted(title, document(title, article.inner_html(), lead), files)


# -- searching -----------------------------------------------------------------------

def plain_text(page_html: str) -> str:
    """A page's words, for searching."""
    from html import unescape

    body = page_html.split("<body>", 1)[-1]
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", body))).strip()
