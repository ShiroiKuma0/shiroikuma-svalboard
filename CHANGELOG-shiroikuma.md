# Changelog

## 2.1.0+002 — 2026-12-28

### 白い熊 Svalboard

#### In the terminal

- `shiroikuma-svalboard status` prints what the keyboard holds right now, in words: the layer
  in use and the base layer, the modifiers the board holds, Caps Word and Caps Lock, and every
  key that is held down — the hand and finger, the key of the cluster with the movement that
  presses it (“Right index finger — North (pushed away from you)”, “Right thumb — Pad”), and
  what it types on the layer it is read from. It only reads.
- `--watch` keeps printing whenever something changes, with how long the previous state
  lasted, so a key that stays down is seen at once. `--legend` explains the names of the keys
  of a finger and a thumb cluster. `--matrix` adds each key's address in the firmware's matrix.
- `shiroikuma-svalboard base` switches every layer off, back to the default layer, for when
  a layer will not go away and the keyboard's own keys are the problem. Nothing is saved.
- Both are typed on another keyboard and open no window.
- Two launchers come with the package, “Svalboard status” and “Svalboard reset”, each with
  its own icon: they run `status` and `base` in a terminal window that stays open until Enter
  is pressed, so they can be put on the desktop and double-clicked when the keyboard
  misbehaves.

## 2.0.0+010 — 2026-12-19

### 白い熊 Svalboard

A packaging release: the program is the same as in 2.0.0+009.

#### Packaging

- The build counter starts again at `+000` when the version in `pyproject.toml` is raised;
  `packaging/build-release` records the version the counter belongs to.
- `packaging/build-deb.sh` refuses to overwrite a package that exists already.
- The git remote is named `origin` now, and the repository's own Claude skills are gone: sync,
  commit and release follow the family's global ones.
- This file was `CHANGELOG.md`; it is `CHANGELOG-shiroikuma.md` now, as in the rest of the family.

## 2.0.0+009 — 2026-11-03

### 白い熊 Svalboard

A major version: the board now runs Svalboard QMK, which is not Vial, and the program speaks
only its protocol. A board still on Vial firmware needs 1.0.1+007.

#### Svalboard QMK firmware

The board was reflashed with Svalboard QMK, which is not Vial: a different USB serial, raw-HID
usage page, report size and protocol, and a different numbering for its own keys. Version
1.0.1+007 could not find the board at all. Everything below the interface was rebuilt for it;
Vial support is gone.

- **Finding the board**: by the `sval:` serial and usage page `0xFF61`/`0x62`, with the report
  size (now 64 bytes) read from the HID descriptor. The `udev` rule matches the `sval:` serial.
- **The client-ID wrapper** every request now travels in: an ID obtained with a random nonce,
  renewed before its two-minute lease runs out, re-requested if the keyboard forgets it. Replies
  go to every program with the keyboard open, so the app keeps only its own — it can run beside
  an open KeyBard tab.
- **The Svalboard protocol** for identity, the definition, QMK settings, the behaviour tables,
  the macro buffer and names; VIA, wrapped, for the keymap and the board's settings.
- **The board's own keys moved** to `0x7E40`, and macros 128–255 to `0x7680`. A key written
  with the old numbering would have done nothing.
- **The geometry is assembled** from the definition's fragments — finger and thumb clusters and
  the choice stored for each position — with the thumb clusters seated as KeyBard draws them;
  all 52 keys land where KeyBard puts them.
- **256 of everything**: tap dances, combos, key overrides, alternate-repeat keys and leaders,
  each read by asking the keyboard for the next entry in use rather than all 256, and each with
  its enable bit honoured. Key-override layer masks are 32 bits. Macros are read only as far as
  the last one ends and written only as far as they reach, out of a 100 KB buffer.
- Connecting reads the whole board in under a second.

#### New pages

- **Alternate repeat**: what the Alternate Repeat key sends after a given key, with the allowed
  modifiers and options.
- **Leaders**: sequences of up to five keys typed after Leader, each producing one keycode.
- **Board settings**: each pointer's DPI and scroll mode, auto mouse with its timeout,
  threshold and decay, natural scroll, axis lock, scan timing, idle power, and the sixteen layer
  colours as hue and saturation with a preview swatch. Built from the menus in the keyboard's
  definition; groups that apply only under a condition appear and disappear as values change.
  Written with everything else, then saved once.
- The entry pages list the slots in use and three spare ones instead of every empty slot.

#### Names on the board

- **Layer names are stored on the keyboard** (16 bytes of UTF-8 each) and written with the other
  changes; a longer name is trimmed without splitting a character, and the status bar says so.
- **Macros have a name field**, stored on the keyboard, above the note that stays on this
  computer. The macro list shows the name, or the note's first line.

#### Backups

- **Macros in KeyBard `.kbi` files were silently dropped on load** — every one. KeyBard stores
  them as `{"mid": n, "actions": [...]}` objects and only bare action lists were read. Both
  shapes are read now, placed by their own index, and `.kbi` files are written in KeyBard's
  shape so they open there too.
- **Positional custom keys are read through the file's own list.** KeyBard writes `USER09` and
  keeps the list that says what slot 9 was; on the new firmware slot 9 is Axis Scroll Lock, so the
  Achordion toggle in an old backup would have turned into it. It now comes back empty, and the
  status bar names every key the keyboard no longer has.
- **Backups carry everything**: alternate-repeat keys and leaders, QMK settings (under
  `settings`, as KeyBard writes them), board settings by name (`id_left_dpi`, colours as
  `[hue, saturation]`), and macro names (`cosmetic.macros`). QMK settings from a Vial-firmware
  backup are not applied, because some changed units.
- **The summary counted every slot as used** — "50 tap dances, 50 combos" for a backup with
  none — because an index or a tapping term was taken for a keycode. It counts keycodes now.
- Empty key-override slots from KeyBard, which carry all layers and options 7, no longer count
  as changes when restored.
- **Export / Import** gains categories for alternate repeat, leaders, QMK settings, board settings
  and layer colours, and macro names.

#### Output Status

- The new firmware **types** its status report as keystrokes rather than printing it to the
  console, so “Read” on the Svalboard page now opens a focused box for it to type into and
  closes once the typing stops. The parser reads the new report — axis scroll lock, natural
  scroll, the mouse layer and its timeout, boost, hardware revision, scan timing, debounce, and the
  firmware's own warnings — as well as the old one.

#### Everything KeyBard offers

Checked against Svalboard's KeyBard and its documentation, key by key and setting by setting.

- **Keys that had no name**: steno (55 keys, in a new **steno** tab — the firmware speaks
  GeminiPR), **Leader**, the language and international keys LANG 3–9 and INT 6–9, RGB
  twinkle, mouse buttons 6–8, the one-shot and key-override switches, the Magic toggles,
  and the remaining system keys. Keys whose feature the Svalboard firmware leaves out (audio,
  autocorrect, dynamic tapping term) are offered as KeyBard offers them, and say so.
- **PDF — persistent default layer** — joins the layer keys: it makes a layer the default and
  saves it.
- **Layer Lock, Repeat and Alt Repeat** are in the quantum tab with descriptions; Layer Lock was
  in no tab at all.
- **Make the default layer** from the layer strip's right-click menu, written to the keyboard;
  the default layer is marked ⌂.
- **QMK settings**: Leader Timeout and Per-key timing; every setting carries a description and
  the range the firmware actually accepts (tapping toggle 0–15, mouse-key delays up to 2550,
  intervals up to 255…).
- **Layer-light brightness** on the Board settings page, beside the colours.
- **The Svalboard page** gains **Board** — the keyboard's own name (kept in flash apart from
  its settings, so firmware updates keep it), its serial, the firmware version with **Update…**,
  and Restart — and **Clusters** — which cluster is fitted at each finger, with
  the Default, 6-key and Fang presets, and the pointing module each hand detected. A change is
  saved at once and the board is redrawn.
- The Svalboard keys' descriptions add what Svalboard's documentation says — that Scroll Toggle
  Hold is Drag Scroll, that Fix Drift recalibrates a TrackPoint, how the tri-layer keys pair.
- Key positions are described by finger — "layer 3, left index centre" — not "cluster 1".

#### Firmware updates, from the app

The Svalboard page's **Firmware** row says when a newer Svalboard QMK release is out, and
**Update…** installs one — on both halves, over the USB cable, with no BOOTSEL mode and no
dragging files. It uses the keyboard's own updater, as KeyBard does, following the host tool the
firmware ships (`keyboards/svalboard/tools/sval_update.py`).

- **Releases come from GitHub** (`svalboard/qmk`), newest stable first, with their notes shown
  and a link to the release page; **Show test builds** adds the `x…` pre-releases. A release is
  downloaded once and kept in “~/.cache/shiroikuma-svalboard/firmware/”. A firmware file on disk
  can be installed instead.
- **Only the two-half file is taken.** The per-half files say why they install only by hand.
  The file's manifest, SHA-512 and layout are checked before anything is sent, and both halves
  are asked whether they would accept it — storage format, size, release floor — so a refusal
  comes before the first byte, not between the halves.
- **Nothing is erased without the key chord.** The keyboard shows the manifest it was given and
  waits for Index South + Middle South held for a second on the half with USB; the dialog says
  which keys those are and shows the manifest hash. On updater protocol 4 one chord approves both
  halves; on protocol 3 it is asked twice.
- The half without USB goes first, relayed over the split cable and checked again by that half;
  then the half with USB. Progress is shown throughout. **Cancel** works until the first half
  starts writing, and aborts the board's session cleanly.
- The client ID is renewed every 50 s and the update moved to it, so a long transfer never
  outlives its lease.
- After the restart the program waits for the board, confirms that both halves report the new
  release and recognise each other, and reads the board afresh. The keymap and every setting are
  kept: an update does not touch them.

Checked on the board with a dry run — manifest, second manifest, ARM, the hashes compared, then
ABORT without the chord — and in full against a simulated board.

#### The Svalboard docs, offline, in a Help tab

- **A Help tab** (also F1) with the whole of docs.svalboard.com — quickstart, hardware care,
  cleaning and repairs, the build guide, firmware, Keybard and Vial — and the firmware's own
  Markdown notes from GitHub (`svalboard/qmk`: the native touchpad, the TPS43 on glass, settings
  storage, the protocol; and the open trackball). The site's sidebar is the navigation; links
  between pages work offline, links elsewhere open in the browser.
- **Pictures for a black page**: of the four renderings of every drawing, the dark line one;
  of the light and dark screenshots, the dark. Each is drawn at its own size or the page's
  width, whichever is smaller. The one clip is downloaded and plays in the system's player.
- **Search** lists the pages that mention every word, most mentions first; Enter steps through
  them on the open page. Back and forward (also Alt+arrows and the mouse's side buttons).
- **Update docs** fetches what changed, from the app: the site's sitemap brings pages added on
  the web, a GitHub directory brings new files, and a file whose hash has not moved is not
  fetched again. A failure leaves the copy as it was. A `sources.json` beside the copy can add
  or move a source without a new build.
- Nothing of the docs ships in the package — the site carries no licence to pass it on. The
  first **Download docs** fetches about 18 MB into “~/.local/share/shiroikuma-svalboard/docs/”.

#### Touchpad settings, and what each half has fitted

- **A Touchpad section on Board settings**, on firmware that has it (v4.3.4 does): tap to
  click, two-finger tap to right-click, press and hold to drag with its hold time, the dead
  zone, the tap time and the two-finger scroll distance — each picked from the values the
  firmware accepts, and the touchpad mode switch on firmware that offers it. They apply while
  the pads act as a mouse; in touchpad mode the computer's own settings decide.
- **Pointing modules on the Svalboard page**: what each half finds on its pointing connector —
  which trackball sensor, a touchpad, a TrackPoint, or nothing — whether its driver runs, and
  whether the computer has the pad as a touchpad. A half that finds nothing says how it
  searches and what to check; **Look again** reads the report anew after a replug.

#### Every key explains itself

- **A line under the search box says what the key under the pointer does** — on the board, in
  the picker, or in any page's key field — and, with the pointer elsewhere, what the key being
  edited does. Tooltips still appear, but nothing has to be waited for any more.
- **Every keycode the picker offers has a description.** Letters, digits, punctuation (with
  what Shift gives), the modifiers, F13–F24, the editing keys, None and Transparent had only
  their names.
- **Composed keycodes are described from their bits**: `LCTL_T(KC_A)` reads “Mod-tap: tap it
  for A; hold it for Left Ctrl…”, `LT2(KC_SPACE)` as a layer-tap, `MEH(KC_A)` names Meh as
  Left Ctrl+Shift+Alt, and every one-shot modifier says what one-shot means. The layer keys,
  macros and tap dances say what they do and where they are defined.
- **Each feature page opens with what the feature is**: macros, tap dances, combos, key
  overrides, alternate repeat and leaders.
- Search no longer offers layers the board does not have (`MO(16)`–`MO(31)` on a 16-layer
  board).

#### Fixed along the way

- **One QMK setting was always missing.** The firmware lists its settings 27 at a time and pads
  a full reply with `0xFFFF`; that padding was taken for the end of the list, so Per-key timing
  read as "not built into this firmware" and was left out of backups.
- **Keys lost their labels after a keyboard layout was chosen** — the Svalboard keys showed
  `SV_SNIPER_2` instead of "Sniper 2x". Relabelling started from the static table and threw
  away every label added at runtime.
- Board values are keyed by channel as well as id: layer-light brightness (channel 2, id 1)
  was read as left scroll mode (channel 0, id 1).
- The Svalboard page could be wider than the window: each key's row used its whole description as
  an unwrapped title. The title is the key's short name now, with the description wrapped below.
- **The picker's key-type and layout boxes were too narrow to read.** They gave way to the search
  box and showed only the first few letters. The key-type box now fits its longest entry, the
  layout box shows two dozen letters, and both lists open as wide as their longest entry.

#### Diagnostics

- `python3 -m svalboard.probe` speaks the new protocol and also reports the geometry, the client
  ID, storage warnings, and how much of every table and of the macro buffer is used.

## 1.0.1+007 — 2026-10-03

### 白い熊 Svalboard

#### Macros have notes

The keyboard stores a macro's actions and nothing else, so a macro that types U+201C used to show
in the list as `201c` at best — what it was *for* had to be remembered.

- **Each macro has a note**, edited in a box above its actions. The box grows to fit the whole
  note, one line upwards, rather than scrolling inside a fixed height.
- **The note's first line is what the macro list shows** after the macro number, so the macros
  that type “ and ” are listed as `M0 “` and `M1 ”`. A long first line is elided; hovering the
  entry shows the whole note. A macro without a note still shows its text preview.
- **Notes live on this computer, not the keyboard** — the firmware has no room for them. They are
  kept per keyboard under its Vial ID, saved as they are typed, and never count as unwritten
  changes: writing to the keyboard neither needs nor touches them.
- **They travel with the configuration**: `.kbi` backups carry them as `cosmetic.macro`, beside
  the layer names, and the Export / Import panel has a **Macro notes** category of its own.
- **Clearing a macro keeps its note.** The clear can be reverted until it is written; a deleted
  note could not be, so removing it stays a deliberate edit.

#### The printable sheet in the house colours

- **Printable layers… now writes the sheet in the theme's colours** — yellow on black by default,
  and following whatever the window, key, border and label colours have been set to — instead of
  ink-light black on white.
- **The colours survive printing.** Browsers drop backgrounds when printing unless told not to; the
  sheet asks for exact colours, gives the page no margins of its own so the edges print black
  rather than white, and repeats its padding at the top of every page so a layer that starts a new
  page does not sit against the edge.

## 1.0.1+005 — 2026-08-16

### 白い熊 Svalboard

#### Composed keycodes are reachable at last

Fifty-two keycodes existed in the table but appeared in no tab: every layer-tap, every mod-tap
and every modifier wrapper. Each is a *template* — `LT2(kc)`, `LGUI(kc)` — with a hole in it
where a basic keycode goes, and the tabs dropped anything with a hole. The only way to reach
`LGUI(KC_1)` was to know it was spelled that way and type it into the search box.

- **`LT0`–`LT15` now appear in the Layers tab**, after the plain operations.
- **The modifier wrappers and mod-taps appear in the modifiers tab**, in the table's own order.
- Picking one starts a **two-step compose**: a banner names the half already chosen, the tab
  switches to `basic`, and the next click completes the keycode. Escape or Cancel abandons it,
  and either way the picker returns to the tab and search you started from.
- A template refuses what cannot fit inside it — a layer operation, a macro, a second template —
  and says so rather than composing something wrong.

#### Modifiers on a key already assigned

- **Right-click → Modifiers** adds or removes Ctrl, Shift, Alt and Super on the key as it
  stands, with a switch for the right-hand side and "Remove all modifiers". Adding Super to `1`
  no longer means knowing the result is called `LGUI(KC_1)` and finding it in the picker.
- Disabled, with the reason in the title, for keys that have no room for the bits: layer
  operations, layer-taps, macros, tap dances and the Svalboard's own keycodes.
- Vial names only 18 of the 30 modifier combinations. The other 12 — most of the right-hand
  pairs, and two left triples — are valid QMK keycodes that used to read as bare hex. They are
  now described from their bits (`RCtl+RSft+RAlt held down together with KC_1`) and tinted as
  what they are. The stored name stays hex, because that is what round-trips through a `.vil`.

#### Presentation

- The keycode picker draws the held half of a composed keycode in a corner strip, as the board
  has always done. `LGUI(KC_1)` and a plain `1` were previously the same button to look at.
- A label that already opens with its own outer name — `OSM(MOD_LSFT)` is labelled `OSM\nLSft` —
  no longer says it twice, once in the strip and once in the body.
- The category list is sorted without regard to case. The four tabs built from the keyboard are
  capitalised, and capitals used to herd them to the top of the list ahead of every other tab;
  they now take their alphabetical place. `basic` remains what the picker opens on.

#### The window opens at a size that fits

- The window now sizes itself to the board the keyboard actually reports, so neither the board
  nor the picker opens scrolled, and no scrollbars appear at all where the screen allows it.
  Clamped to the screen; on a monitor too small, the shortfall comes out of the picker, which
  scrolls gracefully, rather than out of the board, which does not.
- The picker asks for as many rows as the tab it opens on needs, up to eight.
- Loading the keyboard blocks the GUI thread for a couple of seconds and the compositor's
  configure events queue up behind it, so the new size is applied, verified a beat later, and
  applied again if a stale configure overwrote it.

## 1.0.0+003 — 2026-08-09

### 白い熊 Svalboard

The first release: a complete native configurator, built and verified against 白い熊's Svalboard
throughout. Every capability below was exercised against the real hardware rather than assumed.

#### The keyboard

- Talks to the board directly over `hidraw`, with no browser and no WebHID. The raw-HID
  interface is found by usage page (`0xFF60`/`0x61`) rather than by device node, because the
  node number is not stable across replugs.
- One request in flight at a time, with correlated replies, a read timeout and bounded retries.
  The protocol carries no sequence numbers, and the RP2040 stalls while committing EEPROM.
- A missing udev rule is reported as such rather than as a bare permission error. The packaged
  rule is named `59-` deliberately: `73-seat-late.rules` applies the `uaccess` ACL, so anything
  sorting after it is silently ineffective.
- `python3 -m svalboard.probe` — a read-only diagnostic that issues no command that writes.

#### Editing

- Keymap editor drawn from the keyboard's own KLE geometry, so the cluster shape is never
  hard-coded and a different firmware simply draws differently.
- Keycode search across roughly 1,600 codes, ignoring the selected category — not knowing which
  category a keycode lives in is the whole reason to search.
- Macros, tap dances, combos and key overrides, with "assign and edit into the first free slot".
- QMK settings, honouring the keyboard's supported-QSID answer instead of offering every setting
  regardless.
- Undo and redo per editor, and nothing reaches the keyboard until an explicit, confirmed write.
- Ctrl and the mouse wheel zoom the board and the keycode picker independently.
- Keys can be labelled by any keyboard layout installed on the computer, read from the system's
  own xkb data — 99 layouts here rather than a hand-written dozen. Labels only: a keycode names a
  position, not a character.

#### Testing and files

- Key tester reading the switch matrix directly, so a key is tested whatever it is mapped to —
  and so it works on Wayland, where key events cannot be observed.
- Type-to-assign, built on the same reading for the same reasons.
- `.kbi` backups covering keymap, macros, tap dances, combos and key overrides, with keycodes
  stored as names so a backup survives renumbered firmware. Sections this version does not model
  are carried through untouched.
- `.vil` for Vial, and `keymap_all.h` for baking a layout into firmware.
- Printable layer sheets — deliberately black on white, not the house style.

#### Appearance

- The 白い熊 house style: black, `#FFFF00`, text-wide underlined headings, the 36/54/72/90 indent
  ladder, tight rows.
- 白い熊 Svalboard UI page generated from a settings registry of 96 attributes, styling itself
  from the theme it edits, with the family's RGBA colour picker and font importer.
- Export / Import in the family's ZIP-of-JSON format, with the dismissal cascade and the
  red-when-unset directory.

#### Limited by firmware, not unfinished

- **Layer colours** need a vial-qmk build carrying the Svalboard `0xEE` extension. 白い熊's board
  runs `v24.10.24`, which predates it; every `0xEE` command is answered the way a junk command is.
- **Writing** DPI, scroll side and auto-mouse would need a firmware patch — they live in the
  firmware's persisted structure and are not exposed on the wire. They can be *read* by pressing
  `SV_OUTPUT_STATUS` and parsing the QMK console, which nothing else does.
