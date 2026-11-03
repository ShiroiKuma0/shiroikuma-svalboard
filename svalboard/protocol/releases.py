# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""Svalboard QMK's releases on GitHub, and the firmware files they carry.

Releases are tagged ``v4.3.4`` (stable) or ``x4.3.4`` (test builds, marked
pre-release). Each carries one **pair UF2** per keymap — ``svalboard_sval_<tag>.uf2``
with Svalboard's default keymap and ``svalboard_blank_<tag>.uf2`` with every key empty —
plus per-half files that install only by hand. The updater takes the pair file.

The keymap in the file matters only as the defaults a settings reset returns to: an
update keeps the keymap and every setting stored on the board.

Downloads are kept in “~/.cache/shiroikuma-svalboard/firmware/<tag>/”, so a release
fetched once installs again without the network.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

REPOSITORY = "svalboard/qmk"
API = f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=30"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases"
TIMEOUT = 20

#: The keymaps a release builds pair files for, and what each means.
KEYMAPS = {
    "sval": "Svalboard’s default keymap",
    "blank": "every key empty",
}


@dataclass(frozen=True)
class Asset:
    name: str
    url: str
    size: int


@dataclass(frozen=True)
class Release:
    tag: str
    name: str
    prerelease: bool
    published: str
    notes: str
    page: str
    assets: tuple[Asset, ...] = field(default_factory=tuple)

    def pair_asset(self, keymap: str = "sval") -> Asset | None:
        """The pair UF2 for a keymap — the one file that updates both halves."""
        wanted = f"svalboard_{keymap}_{self.tag}.uf2"
        return next((a for a in self.assets if a.name == wanted), None)

    @property
    def version(self) -> tuple[int, ...]:
        return version_tuple(self.tag)


_VERSION = re.compile(r"^[vx]?(\d+(?:\.\d+)*)")


def version_tuple(tag: str) -> tuple[int, ...]:
    """``v4.3.4`` → (4, 3, 4); a tag without numbers → ()."""
    match = _VERSION.match(tag.strip())
    if not match:
        return ()
    return tuple(int(part) for part in match.group(1).split("."))


def is_newer(candidate: str, installed: str) -> bool:
    """Whether release ``candidate`` is later than the ``installed`` tag. A stable
    release equal in number to an installed test build (``v4.3.4`` over ``x4.3.4``)
    counts as newer: the test build came first."""
    a, b = version_tuple(candidate), version_tuple(installed)
    if not a or not b:
        return False
    width = max(len(a), len(b))
    a += (0,) * (width - len(a))
    b += (0,) * (width - len(b))
    if a != b:
        return a > b
    return candidate.startswith("v") and installed.startswith("x")


def _request(url: str, accept: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={"Accept": accept, "User-Agent": "shiroikuma-svalboard"},
    )


def parse_releases(payload: list) -> list[Release]:
    releases = []
    for entry in payload:
        if not isinstance(entry, dict) or entry.get("draft"):
            continue
        assets = tuple(
            Asset(str(a.get("name", "")), str(a.get("browser_download_url", "")), int(a.get("size") or 0))
            for a in entry.get("assets") or []
            if isinstance(a, dict)
        )
        releases.append(
            Release(
                tag=str(entry.get("tag_name", "")),
                name=str(entry.get("name") or entry.get("tag_name") or ""),
                prerelease=bool(entry.get("prerelease")),
                published=str(entry.get("published_at") or "")[:10],
                notes=str(entry.get("body") or ""),
                page=str(entry.get("html_url") or RELEASES_PAGE),
                assets=assets,
            )
        )
    return releases


def fetch_releases() -> list[Release]:
    """Every published release, newest first. Raises ``OSError`` without a network."""
    with urllib.request.urlopen(_request(API, "application/vnd.github+json"), timeout=TIMEOUT) as reply:
        return parse_releases(json.load(reply))


def latest(releases: list[Release], *, test_builds: bool = False) -> Release | None:
    """The newest release with a pair file, stable only unless ``test_builds``."""
    usable = [
        r for r in releases
        if (test_builds or not r.prerelease) and r.pair_asset() is not None and r.version
    ]
    return max(usable, key=lambda r: (r.version, r.tag.startswith("v")), default=None)


def cache_directory() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "shiroikuma-svalboard" / "firmware"


def download(release: Release, asset: Asset) -> bytes:
    """The asset's bytes, from the cache when it holds a copy of the right size."""
    target = cache_directory() / release.tag / asset.name
    if target.is_file() and (not asset.size or target.stat().st_size == asset.size):
        return target.read_bytes()
    with urllib.request.urlopen(_request(asset.url, "application/octet-stream"), timeout=TIMEOUT) as reply:
        data = reply.read()
    if asset.size and len(data) != asset.size:
        raise OSError(f"The download stopped at {len(data)} of {asset.size} bytes.")
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(target)
    return data
