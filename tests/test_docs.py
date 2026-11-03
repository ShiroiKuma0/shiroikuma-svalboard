# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""The offline docs: turning a docs-site page and a GitHub file into Help pages.

The markup below is written for these tests in the shape the sites produce; none of
it is copied from the documentation itself.
"""

from __future__ import annotations

from pathlib import Path

from svalboard.docs.html import parse
from svalboard.docs.library import (
    Library,
    NavGroup,
    NavItem,
    PageInfo,
    RepoFile,
    convert_github_page,
    convert_site_page,
    github_key,
    plain_text,
    site_key,
    site_link,
    site_navigation,
    site_pages_from_sitemap,
)

BASE = "https://docs.example.org/"
KNOWN = {"site-index", "site-hardware", "site-start-cables"}

SITE_PAGE = """<!DOCTYPE html><html><head><title>Hardware | Example</title>
<meta name="description" content="Care and repairs."></head><body>
<header><a href="/">Home</a></header>
<main><h1 id="_top">Hardware</h1><div class="sl-markdown-content">
<div class="sl-heading-wrapper level-h2"><h2 id="care">Care</h2><a class="sl-anchor-link" href="#care"><svg><path d="M0"/></svg><span class="sr-only">Section titled</span></a></div>
<p>Wash the keys. See <a href="/start/cables/#plug">the cables</a> and <a href="/shop/">the shop</a>.</p>
<figure class="cad-fig"><img src="/_astro/a-line-light.webp" class="cad-v cad-line-light" width="800" height="400"><img src="/_astro/a-line-dark.webp" srcset="/_astro/a-line-dark.webp 1x, /_astro/a-line-dark2.webp 2x" class="cad-v cad-line-dark" width="800" height="400"><img src="/_astro/a-shaded-dark.webp" class="cad-v cad-shaded-dark" width="800" height="400"><figcaption>Right half shown.</figcaption></figure>
<p><img src="/_astro/big.webp" srcset="/_astro/s.webp 480w, /_astro/m.webp 1080w, /_astro/l.webp 2400w" width="2400" height="1200"></p>
<aside class="starlight-aside starlight-aside--caution"><p class="starlight-aside__title"><svg/>Caution</p><div class="starlight-aside__content"><p>Unplug first.</p></div></aside>
<figure class="clip"><video class="clip-video" poster="/video/p.webp" width="1200" height="600" aria-label="A clip of a drag."><source src="/video/c.webm" type="video/webm"><source src="/video/c.mp4" type="video/mp4"></video></figure><script>alert(1)</script>
</div></main><footer>Edit page</footer></body></html>"""


def test_site_page_keeps_the_article_and_the_dark_drawing() -> None:
    page = convert_site_page(SITE_PAGE, BASE + "hardware/", BASE, KNOWN)
    assert page.title == "Hardware"
    html = page.html
    assert '<p class="lead">Care and repairs.</p>' in html
    assert "Edit page" not in html and "alert" not in html and "<svg" not in html
    assert "Section titled" not in html
    assert '<a name="care"></a>Care' in html
    # Offline link for a downloaded page, the web for anything else.
    assert 'href="site-start-cables.html#plug"' in html
    assert 'href="https://docs.example.org/shop/"' in html
    # Only the dark line drawing of the four.
    assert "a-line-dark.webp" in html
    assert "line-light" not in html and "shaded" not in html
    # The 1080 w size of a picture offered in several, sized to match.
    assert 'src="../img/m.webp" alt="" width="1080" height="540"' in html
    assert page.files[BASE + "_astro/m.webp"] == "img/m.webp"
    assert '<table class="aside aside-caution" width="100%">' in html
    assert "<b>Caution</b>" in html and "Unplug first." in html
    # The clip is downloaded and opened locally; its poster stands in for it.
    assert page.files[BASE + "video/c.mp4"] == "media/c.mp4"
    assert 'href="../media/c.mp4"' in html and "../img/p.webp" in html
    assert '<p class="caption">Right half shown.</p>' in html


def test_site_keys_and_links() -> None:
    assert site_key("/") == "site-index"
    assert site_key("/keybard/touchpad/") == "site-keybard-touchpad"
    assert site_link("#x", BASE, BASE, KNOWN) == "#x"
    assert site_link("/", BASE + "hardware/", BASE, KNOWN) == "site-index.html"
    assert site_link("https://other.org/a", BASE, BASE, KNOWN) == "https://other.org/a"
    xml = "<urlset><url><loc>https://docs.example.org/</loc></url><url><loc> https://docs.example.org/hardware/ </loc></url></urlset>"
    assert site_pages_from_sitemap(xml) == [BASE, BASE + "hardware/"]


def test_the_sidebar_becomes_the_navigation() -> None:
    sidebar = """<sl-sidebar-state-persist><ul>
    <li><details open><summary><span>Start here</span></summary><ul>
    <li><a href="/start/cables/"><span>Cables</span></a></li></ul></details></li>
    <li><details><summary><span>Hardware</span></summary><ul>
    <li><a href="/hardware/"><span>Overview</span></a></li>
    <li><a href="/hardware/#care"><span>Care</span></a></li>
    <li><a href="https://elsewhere.org/"><span>Shop</span></a></li></ul></details></li>
    </ul></sl-sidebar-state-persist>"""
    groups = site_navigation(sidebar, BASE, KNOWN)
    assert [g.title for g in groups] == ["Start here", "Hardware"]
    assert [(i.title, i.page, i.anchor) for i in groups[1].items] == [
        ("Overview", "site-hardware", ""), ("Care", "site-hardware", "care"),
    ]


GITHUB = """<div id="file" class="md"><article class="markdown-body">
<div class="markdown-heading"><h1 class="heading-element">Pad notes</h1><a id="user-content-pad-notes" class="anchor" href="#pad-notes"><svg/></a></div>
<div class="markdown-heading"><h2 class="heading-element">Wiring</h2><a id="user-content-wiring" class="anchor" href="#wiring"><svg/></a></div>
<p>See <a href="protocol.md#pointing">the protocol</a>, <a href="../src/pad.c">the code</a> and <a href="#wiring">wiring</a>.</p>
<p><img src="pics/pad.png" width="300" height="200"></p>
<div class="markdown-alert markdown-alert-warning"><p class="markdown-alert-title">Warning</p><p>Hot.</p></div>
</article></div>"""


def test_a_github_file_links_to_its_neighbours() -> None:
    file = RepoFile("acme/fw", "main", "docs/pad.md")
    known = {("acme/fw", "docs/protocol.md"): github_key("acme/fw", "docs/protocol.md")}
    page = convert_github_page(GITHUB, file, known)
    assert page.title == "Pad notes"
    html = page.html
    assert html.count("Pad notes") == 2  # the title and the heading, not the h1 again
    assert '<a name="wiring"></a>' in html and 'href="#wiring"' in html
    assert 'href="gh-fw-docs-protocol.html#pointing"' in html
    assert 'href="https://github.com/acme/fw/blob/main/src/pad.c"' in html
    remote = "https://raw.githubusercontent.com/acme/fw/main/docs/pics/pad.png"
    assert page.files[remote].startswith("img/") and page.files[remote].endswith("-pad.png")
    assert '<table class="aside aside-caution" width="100%">' in html


def test_a_readme_without_a_heading_is_named_after_its_repository() -> None:
    page = convert_github_page('<article class="markdown-body"><p>Hi.</p></article>',
                               RepoFile("acme/open-ball", "", "README.md"), {})
    assert page.title == "Open ball"


def test_the_manifest_round_trips(tmp_path: Path) -> None:
    library = Library(tmp_path, updated="2026-11-03 12:00:00")
    library.groups = [NavGroup("Start", [NavItem("Home", "site-index", "")])]
    library.pages = {"site-index": PageInfo("Home", BASE, "site", "", "abc")}
    (tmp_path / "pages").mkdir()
    library.page_path("site-index").write_text("<body><p>Hello <b>there</b></p>")
    library.save()
    loaded = Library.load(tmp_path)
    assert loaded.updated == library.updated
    assert loaded.groups[0].items[0].page == "site-index"
    assert loaded.pages["site-index"].digest == "abc"
    assert plain_text(loaded.read_page("site-index")) == "Hello there"
    # A page whose file is missing is not offered.
    library.pages["site-gone"] = PageInfo("Gone", BASE, "site")
    library.save()
    assert "site-gone" not in Library.load(tmp_path).pages


def test_the_tree_survives_unclosed_markup() -> None:
    root = parse("<div><p>one<p>two</div><span>three")
    assert root.text() == "onetwothree"
