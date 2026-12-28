# shiroikuma-svalboard — working notes

A native GNU/Linux (KDE Plasma 6 / Wayland) configurator for the Svalboard, replacing the KeyBard
web app. Python 3.12 + PyQt6 (Qt Widgets). Packaged as a `.deb` for Tuxedo OS.

The board runs **Svalboard QMK** (`github.com/svalboard/qmk`, branch `svalboard`, GPL-2.0-or-later)
since 白い熊 reflashed it on 2026-11-02. It is **not Vial**: its own protocol, client-ID wrapper,
usage page and keycode numbering. The program speaks only that; Vial support was removed. The
firmware's own docs are the reference: `keyboards/svalboard/docs/protocol.md` and
`modules/svalboard/core/{sval.h,sval.c,client_wrapper.c,docs/}`.

## Hard rules

- **No KeyBard code, ever.** `captdeaf/keybard` and `svalboard/keybard-ng` have no LICENSE file and
  are therefore all-rights-reserved. They may be read as a description of behaviour and wire
  formats; nothing may be copied. Protocol code derives from `svalboard/qmk` and QMK (both
  GPL-2.0-or-later), and the keycode table from `vial-kb/vial-gui`.
- **The project is GPL-3.0-or-later.** Adapted files keep their original SPDX headers.
- **Never material yellow `#FFEB3B`.** The house yellow is pure `#FFFF00`.
- **Never hard-code the keyboard geometry.** It comes from the device's own definition — its
  fragments and composition, or a KLE drawing on firmware that sends one.
- **Never hard-code `/dev/hidraw4`.** Resolve the node by serial prefix `sval:` and usage page
  `0xFF61` / usage `0x62`; the number is not stable across replugs.

## Hardware facts (verified on 白い熊's board, Svalboard QMK, 2026-11-02)

- USB VID `0x303A`, PID `0x4044`, iProduct `lightly`, iSerial **`sval:E4643015A712432B`** (`sval:`
  + 16 hex digits of the board's own ID; the old Vial serial `vial:f64c2b3c` is gone).
- Five HID interfaces: boot keyboard, **raw HID (`0xFF61`/`0x62`)**, mouse, **QMK console
  (`0xFF31`/`0x74`)**, and a digitizer (`0x0D`/`0x05`, the native touchpad).
- Raw HID: **64-byte** reports (read the size from the descriptor), no report IDs. On Linux write
  65 bytes (`0x00` report-ID prefix + 64) and read 64.
- Matrix `10 rows × 6 cols` = 60 positions, 52 drawn. Rows 0 and 5 are the thumbs; rows 1–4 are
  left index, middle, ring, pinky; rows 6–9 the right. Column 5 of a finger row is the
  double-south, absent on 5-key clusters (it reads `0xFFFF`, erased flash, until written).
- 16 layers. **256** each of macros, tap dances, combos, key overrides, alt-repeat keys, leaders.
  Macro buffer 102,562 bytes.
- `SVAL_KEYBOARD_UID` = `1B 18 7D F2 21 F6 29 48`. Svalboard protocol **3**, VIA protocol **13**,
  QMK keycodes **0.0.9**.
- **Custom keycodes start at `QK_USER` `0x7E40`** (Vial used `0x7E00`). 32 of them; the list
  differs from the old firmware (the Achordion toggle is gone, slot 9 is now
  `SV_AXIS_SCROLL_LOCK`). **Macros 128–255 are `0x7680`–`0x76FF`**; 0–127 are QMK's `0x7700`+.
- No unlock: there is no Vial security layer.

## Protocol

Every request travels in the **client-ID wrapper** (`svalboard/hid/client.py`):

    request  DD <client id u32 LE> <protocol> <payload…>      protocol DF = Svalboard, FE = VIA
    reply    DD <client id u32 LE> <protocol> <reply…>
    error    DD <client id u32 LE> FF <code>                   1 bad ID, 2 none left, 3 bad protocol

An ID comes from sending ID 0 plus a 20-byte random nonce (reply: nonce echoed, then ID u32 and
lease u16 at bytes 25–30; the lease is 120 s). **Replies are broadcast to every program with the
interface open** — KeyBard's traffic shows up too — so a reply is ours only if the ID matches.
Unwrapped `DF` packets are ignored, not echoed. A command the firmware cannot carry out comes
back with `0xFF` where the command byte was.

- **VIA** (inside `FE`, big-endian keycodes and offsets): `0x01` protocol · `0x02`/`0x03`
  keyboard value (`0x03` switch matrix) · `0x04`/`0x05` keycode · `0x07`/`0x08`/`0x09` custom
  value set/get/save · `0x0C` macro count (**u16 LE** — 256 does not fit a byte) · `0x11` layers ·
  `0x12` keymap buffer (54-byte chunks in a 64-byte report).
- **Svalboard** (`DF`, little-endian throughout): `0x00` GET_INFO (version, UID, four feature
  bytes, keycode version, storage flags) · `0x01`–`0x08`, `0x14`/`0x15` table get/set ·
  `0x0D`/`0x0E` definition size/chunk (22 bytes, LZMA JSON) · `0x10`–`0x13` QMK settings ·
  `0x18`/`0x19`/`0x1A` fragment detection/selection · `0x1B`–`0x1D` labels (16-byte UTF-8 names
  for layers, tap dances, macros, combos) · `0x1E`–`0x20` macro buffer (32-bit offsets) · `0x21`
  table scan (next used entry — read tables with this, not 256 gets) · and more in `constants.py`.
- **Table entries**: tap dance 10 bytes (term bit 15 = enabled), combo 12 (term bit 15), key
  override 12 (32-bit layer mask, options bit 7), alt-repeat 6 (options bit 3), leader 14
  (options bit 15). See `protocol/dynamic.py`.
- **Board settings are VIA custom values** on channel 0 — DPI, scroll mode, auto mouse, axis lock,
  scan timing, idle power, layer colours (ids 32–47, hue + saturation). The definition's `menus`
  names them and the Board settings page is built from it. A write applies at once; `0x09` saves.
- **Geometry** is not one KLE drawing: the definition has `fragments` and a `composition`, each
  position choosing a fragment by a stored option index. `protocol/fragments.py` assembles them
  and seats the thumb clusters as KeyBard draws them (tested against its positions).
- **Other VIA channels**: `0x02` QMK RGB light (value 1 = layer-light brightness, 1 byte);
  `0x49` board identity (op 0 info, 1 name read/stage, 2 commit, 3 restart — the name lives in
  flash apart from settings); `0x55` the in-firmware **updater** (`protocol/updater.py`, after
  the firmware's own `tools/sval_update.py`): MANIFEST → (PAIR_MANIFEST) → ARM → the person's
  key chord → BEGIN → CHUNKs → END → COMMIT; the half without USB first, relayed. STATUS and
  every session op take a real hand (0/1), only INFO takes `0xFF`. Releases ship a **pair UF2**
  (image + pair record carrying the 108-byte manifest); per-half UF2s are BOOTSEL-only. Key board values by **channel and id**
  (`Control.slot`): the same id means different settings on different channels.
- **QMK settings query pads with `0xFFFF`.** A full reply (27 QSIDs) is padded, not ended; ask
  again from the highest QSID until a reply brings nothing new. Svalboard QMK has 28: 1–7, 9–29.
- **Keycodes the Vial table lacks** (steno, Leader, LANG/INT extras, …) are in
  `protocol/keycodes/extra.py`, hand-written from QMK's `keycodes.h`; the generated table is
  never edited by hand.
- **Backups name custom keys by position.** KeyBard's `.kbi` writes `USER09` and keeps its own
  `custom_keycodes` list beside it; positions moved between firmwares, so `files.py` translates
  each `USERnn` through the file's own list before looking the name up. Never parse a file's
  `USERnn` against the board's list directly.
- **Firmware updates are tested dry on the board**: MANIFEST, PAIR_MANIFEST, ARM, compare the
  hashes, ABORT — never BEGIN. Without the chord nothing can be erased; a real install is
  白い熊's to start, from the app, with their hands on the keyboard.
- **Pointing and touchpad.** `0x2C` POINTING_HARDWARE (`protocol/pointing.py`): per half
  flags, built-for, detected (3 = nothing answered), IDs; the USB half first. The touchpad's
  settings are channel-0 values 51–57 (59 = mode, only with feature byte 4 bit 1), absent from
  the definition's menus, so `KeyboardState.menus` appends a Touchpad group of our own
  `choice` controls (value lists, 16-bit) when GET_INFO feature byte 3 bit 4 is set. On
  2026-11-02 the left half reported nothing on its connector although a touchpad was fitted.
- **Offline docs** (`svalboard/docs/`, the Help tab). Sources are listed in
  `docs/sources.json` (a copy in the data directory overrides it): docs.svalboard.com via its
  sitemap — an Astro Starlight site built from `svalboard/docs`, **no licence**, so never
  bundled or committed, only downloaded by the app into `~/.local/share/shiroikuma-svalboard/docs/`
  — and Markdown on GitHub rendered by the contents API (`application/vnd.github.html`,
  60 unauthenticated requests an hour; unchanged blob hashes are not refetched). The
  conversion keeps `.sl-markdown-content`, the `cad-line-dark` drawing of four, `pic-dark` /
  `shot-dark`; turns asides into one-cell tables (Qt draws borders only on tables). Raise
  `library.FORMAT` whenever the conversion changes. Tests use invented markup, never copied
  docs text.
- **Terminal commands** (`svalboard/cli.py` is the entry point; `status` and `base` go to
  `svalboard/status.py` without importing Qt). `status` reads the switch matrix and
  `0x16` LAYER_STATE_GET — active mask, default mask (feature byte 1 bit 6), then modifiers
  and a Caps Word / Caps Lock byte (feature byte 2 bit 2). `base` sends `0x17` with mask 0.
- **Output Status types, it does not print.** `SV_OUTPUT_STATUS` calls `send_string`, so the
  report arrives as keystrokes in the focused window; the app catches it in a focused box.

## Transport discipline

One request in flight at a time, matched by client ID and command echo (a longer echo — command
plus offset — for buffer reads), 500 ms read timeout, bounded retries (the RP2040 stalls during
flash writes), the client ID renewed at 70 % of its lease and re-requested on error 1, explicit
`EACCES` detection reporting "udev rule missing". All protocol I/O off the GUI thread.

## The shiroikuma house style

Documented across the family as "the kxkb settings house style". There is **no shared library** —
every app re-implements it. Closest references: `~/git/shiroikuma-mahojutan`
(`Flying Carpet/src/customize.{js,css}` — the only complete *desktop* port),
`~/git/shiroikuma-nekokan` (`SkUiActivity.kt`, `SkColorPickerDialog.kt` — Views, maps 1:1 to Qt),
`~/git/shiroikuma-yosuga` (the family's only Qt app; `res/memento.svg` is the icon template).

### Palette

| Role | Value |
|---|---|
| Background | `#000000` |
| Text / accent / border | `#FFFF00` |
| Dim / secondary | `#C8C800` |
| Warning, "not set" | `#FF5252` |
| Disabled (ours — the family defines none) | `#66FFFF00` |
| Pressed | accent at ~20 % alpha |

### Structure

| | Indent | Size | Rule |
|---|---|---|---|
| Section heading | 36 px | 20 pt bold | **2.5 px text-wide** underline, preceded by a **1 px full-width hairline** (omitted on the first group) |
| Subgroup heading | 54 px | 17 pt bold | **1.5 px text-wide** underline, no hairline |
| Row under a section | 72 px | title 16 pt, description 13 pt dim | — |
| Row under a subgroup | 90 px | same | — |

An 18 px ladder. Rows are **5 px vertical padding** (4 px for sliders) and — the load-bearing part —
**no minimum row height**. Breathing space exists only above headings.

**Text-wide underline in Qt**: heading `QLabel` + a `QFrame` rule in a `QVBoxLayout` inside a
container followed by `addStretch(1)`, the rule's width fixed to
`QFontMetrics.horizontalAdvance(text)`.

### Controls

- **Colour**: 38 px swatch chip (1.5 px yellow stroke, 4 px radius) + `#AARRGGBB` summary. Dialog is
  **swatch row → preview → four A/R/G/B sliders** (0–255, step 1). Preview shows the hex, text white
  when `0.299R+0.587G+0.114B < 128` or `A < 128`, else black. **Applies live on every drag**; Cancel
  reverts to the opening colour; OK commits and remembers. Swatches 32 px square, 6 px gap, 1.5 px
  yellow stroke, 4 px radius, **one global MRU of 8**, newest first, seeded with black / yellow /
  white / dim-yellow. Stored in a `QSettings` group that is never exported.
- **Font**: System, Monospace, then imported faces sorted case-insensitively, **each rendered in its
  own typeface**, current prefixed `✓`. Import copies `.ttf`/`.otf` into
  `~/.local/share/shiroikuma-svalboard/fonts/`. Weight is a **separate 100–900 slider**, never a
  bold checkbox.
- **Sliders** for every size, weight, thickness and roundness. Integer step 1, readout right-aligned
  at ~44 px, unit named in the title not the readout, continuous update. **Border width, corner
  radius and separator thickness all start at 0.**

Family font sample string:
`AaIiMmOoQqWw 012 白い熊相撲道 áÁčČďĎéÉěĚíÍňŇóÓřŘšŠťŤúÚůŮýÝžŽ`

### The repeating idiom

Every visual element gets **Font · Weight · Size · Colour** under its own subgroup, plus
Background / Border / Corner where it has a body.

### Entry points

The page is titled **`白い熊 Svalboard UI`**. Reachable three ways, matching the family's
redundancy: a row in ordinary Settings; **long-press on the Settings cog** (`QToolButton` subclass,
~500 ms timer from `mousePressEvent`, cancelled on release or move, suppressing the following
`clicked`); and a right-click context action on the same cog.

### Export / Import

First section of the UI page. Kōjiki's panel with **Arcanechat's dialog behaviour**.

- Directory box bordered 2 px yellow, 10 px radius. Unset → `#FF5252`.
- **Last-export probe on page open**, off the GUI thread: newest `shiroikuma-svalboard_*.zip` by
  mtime → "Last export: yyyy-MM-dd HH:mm:ss".
- Flat checkbox list with a bold "Select all" master.
- One ZIP of plain JSON: `manifest.json` + one file per category + `fonts/`. Filename
  **`shiroikuma-svalboard_yyyy-MM-dd_HH-mm-ss.zip`** — family convention. Settings round-trip per
  key with a type tag `{"t":"b|i|l|f|s|ss","v":…}`.
- Button row: `QHBoxLayout` → Cancel, `addStretch(1)`, Import, Export. Pills: black fill, 1.5 px
  yellow border, radius = half the height, 20 px horizontal padding, 8 px gap, **sentence case**.
- Dialogs: black fill, **2 px yellow border**, 16 px radius, title 19 pt bold, body 14 pt, not
  cancelable. `✓ Export complete` / `✓ Import complete`.
- **Dismissal cascade**: success → OK closes info dialog → panel → UI settings page. Import "Later"
  and "Restart now" both close the chain. **Failures leave the panel open.** Mechanism: give the
  panel's buttons a null handler and re-bind after `show()` so they do not auto-dismiss.
- Wording is the family's: **"Select at least one category."**

## The icon

Black field, one motif traced as a `#FFFF00` outline, `stroke-linecap`/`stroke-linejoin` round,
glyph at ~60–65 % of the canvas, **no frame ring**, fill black or transparent — never yellow.
`viewBox="0 0 512 512"`, `<rect width="512" height="512" rx="96" fill="#000000"/>`,
`stroke-width="21"` (≈4 % of width; 17 vanishes at 16 px, 26 closes the counters).

## Sync, commit, release

Sync, commit and release are the global skills “up”, “c” and “p”, with this repository's sheet
`~/.claude/skills/up/repos/shiroikuma-svalboard.md`. This is not a fork: there is no upstream,
no `custom` branch, and the only branch is `main`. The sheet also holds how to check against
the real keyboard.

## Building

`packaging/build-deb.sh` writes the `.deb` to **`~/tmp`**, never into the repository.
There is deliberately no `dist/` directory: build output is not source, and keeping it
inside the tree only invites it being committed or shipped by accident. Pass a
directory argument to override. Every delivered build takes the next
`packaging/build-number`, zero-padded to three digits, so artefacts accumulate in `~/tmp`
and sort in build order; the counter is committed, because it records what has been
delivered. The counter starts again at `+000` when the version in `pyproject.toml` is raised
(`packaging/build-release` records the version it belongs to). The script refuses to overwrite
an existing package. `SVALBOARD_NO_BUMP=1` rebuilds without consuming a number, into another
directory.

## Style

- Prose in commits, comments and UI strings follows 白い熊's typographic conventions: curly quotes
  and apostrophes, en dashes for ranges, em dashes for breaks, terminal punctuation on every
  sentence. Code, paths and machine-parsed text stay literal.
- **No `Co-Authored-By: Claude` trailer and no Anthropic attribution line in commits or PR bodies.**
