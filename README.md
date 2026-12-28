<div align="center">

<img src="resources/icons/shiroikuma-svalboard.svg" width="120" alt="白い熊 Svalboard">

# 白い熊 Svalboard

**A native GNU/Linux configurator for the [Svalboard](https://svalboard.com).**

It talks to the keyboard directly over `hidraw` — no browser, no WebHID, no Chrome window
open on another machine just to move a key. Built for KDE Plasma on Wayland.

**📥 Latest release: [`2.1.0+002`](https://github.com/ShiroiKuma0/shiroikuma-svalboard/releases/latest)** — [all releases »](https://github.com/ShiroiKuma0/shiroikuma-svalboard/releases)

</div>

---

The Svalboard is configured through [KeyBard](https://next.keybard.svalboard.com/), a WebHID
single-page app that runs only in Chromium-family browsers. This program replaces it with a
desktop application that speaks the same protocol to the same hardware — the board's own
[Svalboard QMK](https://github.com/svalboard/qmk) firmware — and adds the things a native program
can do that a web page cannot. It can stay open beside a KeyBard tab: every request carries the
firmware's client ID, so neither program takes the other's replies.

## ⌨️ The board draws itself

The layout comes from the keyboard's own definition, handed over on connect. Svalboard QMK
describes the board as pieces — a 5-key or 6-key finger cluster, each thumb cluster — and which
piece sits at each position; the program assembles them from the choices the keyboard stores and
seats the thumb clusters under the gap between the index fingers, exactly where KeyBard draws
them. Nothing about the eight finger clusters and two thumb clusters is hard-coded.

Keys are never filled with colour: every key stays black with a yellow label, and state lives in
the border and a corner marker. A composite keycode shows its held half above its tapped one, so
`LCTL_T(KC_ENTER)` reads as both facts rather than as a key called “Enter”.

The window opens at the size the board actually needs, measured from the geometry the keyboard
reported, so neither the board nor the keycode grid starts out scrolled and — where the screen
allows it — no scrollbars appear at all.

## 🔍 Search across every keycode

Over 1,500 keycodes sit in a dozen categories — every one KeyBard offers, steno and Leader
included, each with a description — even a plain letter, and a composed key such as
`LCTL_T(KC_A)` in words. Whatever key the pointer rests on, on the board, in the picker or in a
page's key field, is explained in a line under the search box, and each feature page opens with
what that feature is. Search ignores the selected category on
purpose — not knowing which one a keycode lives in is the entire reason to search. The keycode
table is generated from vial-gui rather than transcribed, because one wrong value silently writes
the wrong key.

## 🧱 Keycodes built from two clicks

Layer-taps, mod-taps and modifier wrappers are not keycodes but *templates* — `LT2(kc)`,
`LGUI(kc)` — each with a hole in it where a basic keycode goes. Fifty-two of them exist, and a
picker that only shows finished keycodes cannot show any of them: reaching Super+`1` means
already knowing it is spelled `LGUI(KC_1)`.

They are offered here regardless. Pick the outer half, and the picker asks for the inner one —
“`LT2` — now choose the key it types when tapped” — then completes it on your next click. It
refuses what cannot fit inside, rather than composing something wrong.

Modifiers can also be edited on a key already assigned: right-click, and Ctrl, Shift, Alt and
Super are checkboxes on the key as it stands, with a switch for the right-hand side. Vial names
only 18 of the 30 combinations; the other 12 are real QMK keycodes that other tools show as bare
hex, and here they are described from their bits.

## 🧩 Macros, tap dances, combos, key overrides, alternate repeat, leaders

All six, 256 slots of each, with the web configurator's best idea kept: “assign and edit” claims
the first free slot, binds it to the selected key, and opens its editor. Each page lists the
slots in use and a few spare ones rather than 256 rows, and the keyboard is asked only for the
entries it holds, so connecting stays quick.

Macros are accounted for honestly. They share one 100 KB buffer, so the editor shows how much of
it the whole set needs, any change counts as one write rather than many, and writing is **refused**
when the set no longer fits — silently truncating would drop the tail of a configuration. Only the
part of the buffer the macros occupy is ever read or written.

Every macro can carry a **name**, stored on the keyboard so it goes wherever the board goes, and
a longer **note**, kept on this computer. The list shows the name, or the note's first line — so
the macros that type “ and ” are listed as “ and ”, not as `201c` and `201d`.

## ⚙️ QMK settings that tell the truth

The keyboard is asked which settings it carries, and the answer is honoured. A firmware built
without a feature shows that setting greyed with the reason, instead of offering a control that
would do nothing.

## 🖱️ Board settings and the Svalboard panel

**Board settings** has everything the keyboard stores about itself: each pointer's DPI and scroll
mode, auto mouse and its timings, natural scroll and axis lock, scan timing and idle power, and
the sixteen layer colours. The page is built from the menus in the keyboard's own definition, so
a firmware that adds a setting gets a control for it unchanged, and groups that only apply under
a condition — the auto-mouse timings while auto mouse is on — follow the values as they are
edited.

The **Svalboard** panel lists each `SV_*` keycode with where it is bound, by cluster and
direction rather than matrix coordinates. It also reads what the firmware is doing right now:
the Output Status key *types* its report as keystrokes, so the panel opens a box for it to type
into and reads the report back — boost, the live mouse layer, scan timing.

**Layer names** are stored on the keyboard too, 16 bytes each, so they travel with the board,
and any layer can be made the **default** from its right-click menu.

The panel also holds the **board** itself — its name as the computer shows it, its serial, the
firmware version, Restart — and its **clusters**: which finger has a 5-key or a 6-key cluster,
with Svalboard's Default, 6-key and Fang presets, and which pointing module each hand detected.

## 🖲️ Touchpad and pointing modules

The Svalboard page shows what each half has on its pointing connector — trackball, touchpad,
TrackPoint, or nothing at all — and whether it runs, so a loose cable is told apart from a
software problem. Board settings gains the touchpad's own taps, press-and-hold, dead zone, tap
time and scroll distance, which the keyboard's definition does not list.

## 📖 The Svalboard docs, offline

A Help tab (F1) carries the whole of [docs.svalboard.com](https://docs.svalboard.com) — setup,
hardware care and repairs, the build guide, firmware, Keybard — and the firmware's own notes
from the Svalboard repositories on GitHub, laid out in the site's own sidebar and searchable.
**Update docs** brings the copy up to date from inside the app, new pages included; no new
build is needed when the docs change. The docs are downloaded on request, not shipped: about
18 MB into “`~/.local/share/shiroikuma-svalboard/docs/`”.

## ⬆️ Firmware updates without BOOTSEL

The app notices when Svalboard QMK publishes a newer release on GitHub, shows its notes, and
installs it on **both halves over the USB cable** with the keyboard's own updater — no RESET
double-tap, no dragging files onto a drive. The keyboard guards it: nothing is erased until you
hold a key chord on it, the image is staged and hashed before it replaces anything, and your
keymap and settings are kept. Test builds and firmware files on disk work too.

## 🔬 A key tester that works on Wayland

It reads the switch matrix directly rather than listening for key events. That matters twice
over: on Wayland a program cannot see keys sent to another window, and even where it could, the
key under test is mapped to whatever the keymap says — so a dead switch and a mis-mapped one
would look identical. The same reading powers “type to assign”.

## 🌍 Labelled for your own keyboard layout

A keycode names a *position*, not a character: on a Czech or German layout `KC_Y` types `z`. Keys
can be labelled by any layout installed on the computer, read from the system's own xkb data —
which is every layout the machine has, not a hand-picked dozen. Labels only; what gets written to
the keyboard is unchanged.

## 💾 Backups that survive

`.kbi` for whole-keyboard backups, `.vil` for Vial, and `keymap_all.h` for baking a layout into
firmware so it survives a chip erase. A `.kbi` holds everything: the keymap, all six kinds of
entry, QMK settings, board settings, and the names. Keycodes are stored as names, so a backup
survives firmware whose numbering has shifted — and a KeyBard file that names the Svalboard's
own keys by position (`USER09`) is read through the list it carries, so a key the new firmware
dropped comes back empty and named, never as whatever now holds its slot. QMK settings taken
from Vial firmware are not applied, since some of them changed units. Sections this version
does not model are carried through untouched rather than dropped. Layers can also be written to a printable sheet, drawn in the
same colours as the application — yellow on black by default — on screen and on paper alike.

## 🐻 白い熊 Svalboard UI

The house black-and-yellow style, with the family's settings page: 96 attributes across ten
groups, generated from a registry, styling itself from the theme it edits — move the indent
slider and the page's own indents follow. RGBA colour picker with recent swatches, external font
import with each face rendered in its own glyphs, and Export / Import in the family's
ZIP-of-JSON format.

---

## Installing

```
sudo dpkg -i shiroikuma-svalboard_1.0.1+005_all.deb
```

The package installs a `udev` rule and applies it, so the keyboard does not need replugging. It
matches any Svalboard by its `sval:` serial.

The rule is named `59-svalboard.rules`, and the prefix is load-bearing:
`/usr/lib/udev/rules.d/73-seat-late.rules` is what applies the `uaccess` ACL, so a rule sorting
after `73-` sets the tag too late and is silently ineffective — the keyboard then appears
connected but refuses to open.

To run from a checkout instead: `python3 -m svalboard.app`. To see what is attached and what it
supports, without writing anything: `python3 -m svalboard.probe`.

### When the keyboard misbehaves

A key that seems held, a layer that will not go away — from another keyboard, in a terminal:

```
shiroikuma-svalboard status           # closed switches, layers, modifiers, right now
shiroikuma-svalboard status --watch   # the same, printed again whenever it changes
shiroikuma-svalboard status --legend  # what North, Pad, Knuckle … mean
shiroikuma-svalboard base             # switch every layer off, back to the default layer
```

The package also installs two launchers, “Svalboard status” and “Svalboard reset”, for the
application menu or the desktop; each runs its command in a terminal window.

`status` only reads. `base` changes the layer state in the keyboard's memory and saves nothing.
A key that is stuck down physically stays down: `status` names it in words — “Right index
finger — North (pushed away from you)” — with what it types.

Requires Python 3.12 and PyQt6, both present in Tuxedo OS and Ubuntu 24.04.

## Firmware

This version talks to **Svalboard QMK** — Svalboard protocol 3, VIA protocol 13. Earlier Vial-based firmware (`vial-qmk`, serial `vial:…`) is no longer supported;
keep version `1.0.1+007` for a board still running it.

- **Output Status** is typed as keystrokes in US key positions, so on a computer set to another
  layout its digits and punctuation come out changed. The panel shows what arrived either way.

## Licence

GPL-3.0-or-later.

The protocol work derives from [Svalboard QMK](https://github.com/svalboard/qmk) and QMK, and the
keycode table from [vial-gui](https://github.com/vial-kb/vial-gui), all GPL-2.0-or-later;
`NOTICE` records what came from where. KeyBard carries no licence file, so no code from it is used here — it was read
as a description of observable behaviour and wire formats, which are facts about the hardware.
