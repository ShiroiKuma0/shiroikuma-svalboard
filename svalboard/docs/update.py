# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Download the documentation, or bring the downloaded copy up to date.

Run from the Help tab, off the GUI thread. The docs site is fetched whole each time
(about fifteen pages); its pictures carry a content hash in their names, so only new
ones are downloaded. Markdown on GitHub is fetched only when a file's hash changed.

A failure part-way leaves the copy as it was: everything is fetched first, and only
then are the pages written and the manifest replaced. A GitHub source that cannot be
reached (offline, or GitHub's hourly limit for programs without an account) keeps its
pages from the last update and is reported.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .library import (
    IMAGES,
    MEDIA,
    PAGES,
    Converted,
    Library,
    NavGroup,
    NavItem,
    PageInfo,
    RepoFile,
    convert_github_page,
    convert_site_page,
    data_directory,
    load_sources,
    site_key,
    site_navigation,
    site_pages_from_sitemap,
)

TIMEOUT = 20
AGENT = "shiroikuma-svalboard"
GITHUB_API = "https://api.github.com"

Report = Callable[..., None]


class DocsError(OSError):
    """An update that could not be done; the downloaded copy is unchanged."""


@dataclass
class Outcome:
    added: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    unchanged: int = 0
    files: int = 0
    #: Pictures that could not be fetched; the page shows their description instead.
    missing: int = 0
    problems: list[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = []
        if self.added:
            parts.append(f"{len(self.added)} new")
        if self.changed:
            parts.append(f"{len(self.changed)} changed")
        if self.removed:
            parts.append(f"{len(self.removed)} removed")
        text = (", ".join(parts) + " — " if parts else "Nothing changed — ") + (
            f"{self.unchanged} page{'s' if self.unchanged != 1 else ''} as they were."
        )
        if self.files:
            text += f" {self.files} picture{'s' if self.files != 1 else ''} downloaded."
        if self.missing:
            text += (f" {self.missing} picture{'s' if self.missing != 1 else ''} could not "
                     f"be fetched; {'they show' if self.missing != 1 else 'it shows'} "
                     f"as text.")
        return text


def _get(url: str, accept: str = "*/*") -> bytes:
    request = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": AGENT})
    last: Exception | None = None
    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as reply:
                return reply.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 403 and exc.headers.get("X-RateLimit-Remaining") == "0":
                reset = exc.headers.get("X-RateLimit-Reset", "")
                when = (
                    datetime.fromtimestamp(int(reset)).strftime("%H:%M")
                    if reset.isdigit() else "an hour"
                )
                raise DocsError(
                    f"GitHub allows a program without an account sixty requests an "
                    f"hour; they are used up until {when}."
                ) from exc
            if exc.code in (404, 410):
                raise DocsError(f"{url} is gone ({exc.code}).") from exc
            last = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
        time.sleep(1 + attempt)
    reason = getattr(last, "reason", last)
    raise DocsError(f"Could not fetch {url}: {reason}.")


def _text(url: str, accept: str = "*/*") -> str:
    return _get(url, accept).decode("utf-8", errors="replace")


# -- gathering ------------------------------------------------------------------------

@dataclass
class _Fetched:
    pages: dict[str, tuple[PageInfo, Converted | None]] = field(default_factory=dict)
    groups: list[NavGroup] = field(default_factory=list)


def _fetch_site(site: dict, report: Report) -> _Fetched:
    base = site["base"].rstrip("/") + "/"
    report("step", text="Reading the docs site’s list of pages…")
    index = _text(base + site.get("sitemap", "sitemap-index.xml"))
    urls: list[str] = []
    for loc in site_pages_from_sitemap(index):
        if loc.endswith(".xml"):
            urls += site_pages_from_sitemap(_text(loc))
        else:
            urls.append(loc)
    if not urls:
        raise DocsError("The docs site listed no pages.")
    known = {site_key(url[len(base) - 1:]) for url in urls if url.startswith(base)}

    fetched = _Fetched()
    groups: list[NavGroup] = []
    for n, url in enumerate(urls, 1):
        report("step", text=f"Docs site: page {n} of {len(urls)}…")
        text = _text(url, "text/html")
        key = site_key(url[len(base) - 1:])
        if not groups:
            # The home page is a splash without the sidebar; any other page has it.
            groups = site_navigation(text, base, known)
        converted = convert_site_page(text, url, base, known)
        fetched.pages[key] = (
            PageInfo(converted.title, url, "site", digest=converted.digest), converted
        )

    listed = {item.page for group in groups for item in group.items}
    title = site.get("title", "Docs")
    if "site-index" in fetched.pages:
        groups.insert(0, NavGroup(title, [NavItem("Home", "site-index")]))
        listed.add("site-index")
    rest = [k for k in fetched.pages if k not in listed]
    if rest:
        groups.append(NavGroup(f"{title}: other pages",
                               [NavItem(fetched.pages[k][0].title, k) for k in rest]))
    fetched.groups = groups
    return fetched


def _list_repo(source: dict) -> list[tuple[RepoFile, str]]:
    """Every Markdown file a GitHub source names, with its blob hash."""
    repo, ref = source["repo"], source.get("ref", "")
    query = f"?ref={ref}" if ref else ""
    found: list[tuple[RepoFile, str]] = []
    for path in source.get("paths", []):
        listing = json.loads(_text(f"{GITHUB_API}/repos/{repo}/contents/{path.rstrip('/')}{query}",
                                   "application/vnd.github+json"))
        entries = listing if isinstance(listing, list) else [listing]
        for entry in entries:
            name = str(entry.get("name", ""))
            if entry.get("type") == "file" and name.lower().endswith((".md", ".markdown")):
                found.append((RepoFile(repo, ref, str(entry["path"])), str(entry.get("sha", ""))))
    return found


def _fetch_github(source: dict, old: Library, report: Report) -> _Fetched:
    report("step", text=f"Listing {source['repo']} on GitHub…")
    files = _list_repo(source)
    known = {(f.repo, f.path): f.key for f, _sha in files}
    fetched = _Fetched()
    group = NavGroup(source.get("group", source["repo"]))
    for n, (file, sha) in enumerate(files, 1):
        previous = old.pages.get(file.key)
        if previous is not None and previous.sha == sha and sha:
            fetched.pages[file.key] = (previous, None)
        else:
            report("step", text=f"{source['repo']}: file {n} of {len(files)}…")
            query = f"?ref={file.ref}" if file.ref else ""
            text = _text(f"{GITHUB_API}/repos/{file.repo}/contents/{file.path}{query}",
                         "application/vnd.github.html")
            converted = convert_github_page(text, file, known)
            fetched.pages[file.key] = (
                PageInfo(converted.title, file.web_url, f"github:{file.repo}", sha,
                         converted.digest),
                converted,
            )
        group.items.append(NavItem(fetched.pages[file.key][0].title, file.key))
    # A readme first, then the rest by title.
    group.items.sort(key=lambda item: (not item.page.endswith(("-readme")), item.title.lower()))
    fetched.groups = [group] if group.items else []
    return fetched


# -- writing -----------------------------------------------------------------------

def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_bytes(data)
    partial.replace(path)


def update(report: Report = lambda *a, **k: None, directory: Path | None = None) -> Outcome:
    """Bring the copy in ``directory`` up to date with the web. Raises
    :class:`DocsError` when the docs site cannot be read; nothing is changed then."""
    directory = directory or data_directory()
    old = Library.load(directory)
    sources = load_sources(directory)
    outcome = Outcome()

    parts: list[_Fetched] = []
    if sources.get("site"):
        parts.append(_fetch_site(sources["site"], report))
    for source in sources.get("github", []):
        try:
            parts.append(_fetch_github(source, old, report))
        except DocsError as exc:
            outcome.problems.append(f"{source.get('group', source['repo'])}: {exc}")
            kept = _Fetched()
            prefix = f"github:{source['repo']}"
            kept.pages = {k: (p, None) for k, p in old.pages.items() if p.source == prefix}
            kept.groups = [g for g in old.groups
                           if g.items and all(i.page in kept.pages for i in g.items)]
            parts.append(kept)

    # Pictures and clips the new pages need and the copy lacks.
    needed: dict[str, str] = {}
    for part in parts:
        for _info, converted in part.pages.values():
            if converted is not None:
                needed.update(converted.files)
    missing = {url: local for url, local in needed.items() if not (directory / local).is_file()}
    for n, (url, local) in enumerate(missing.items(), 1):
        report("step", text=f"Pictures: {n} of {len(missing)}…")
        try:
            _write(directory / local, _get(url))
            outcome.files += 1
        except DocsError:
            outcome.missing += 1

    # Now write: pages first, the manifest last.
    library = Library(directory, updated=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    for part in parts:
        library.groups += part.groups
        for key, (info, converted) in part.pages.items():
            before = old.pages.get(key)
            if converted is not None:
                if before is None:
                    outcome.added.append(info.title)
                elif before.digest != info.digest:
                    outcome.changed.append(info.title)
                else:
                    outcome.unchanged += 1
                _write(library.page_path(key), converted.html.encode("utf-8"))
            else:
                outcome.unchanged += 1
            library.pages[key] = info
    outcome.removed = [p.title for k, p in old.pages.items() if k not in library.pages]
    library.save()
    _tidy(library, needed)
    return outcome


def _tidy(library: Library, needed: dict[str, str]) -> None:
    """Remove pages and pictures nothing refers to any more."""
    directory = library.directory
    pages = directory / PAGES
    if pages.is_dir():
        for path in pages.glob("*.html"):
            if path.stem not in library.pages:
                path.unlink(missing_ok=True)
    referenced: set[str] = set(needed.values())
    for key in library.pages:
        try:
            text = library.read_page(key)
        except OSError:
            continue
        for sub in (IMAGES, MEDIA):
            marker = f"../{sub}/"
            start = 0
            while (start := text.find(marker, start)) >= 0:
                end = min((i for i in (text.find('"', start), text.find("'", start)) if i >= 0),
                          default=len(text))
                referenced.add(text[start + 3:end])
                start = end
    for sub in (IMAGES, MEDIA):
        subdir = directory / sub
        if subdir.is_dir():
            for path in subdir.iterdir():
                if f"{sub}/{path.name}" not in referenced:
                    path.unlink(missing_ok=True)
