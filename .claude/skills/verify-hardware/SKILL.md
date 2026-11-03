---
name: verify-hardware
description: Check shiroikuma-svalboard against the real Svalboard (Svalboard QMK firmware) safely — read-only diagnostics first, then prove each write path on an unused layer or slot before anything destructive. Use before trusting any protocol change, after touching svalboard/protocol or svalboard/hid, and whenever a keyboard problem needs telling apart from an application problem.
---

# Verify against the actual keyboard

This program writes to hardware 白い熊 types on every day. A wrong keycode is annoying; a wrong
*address* silently rewrites the wrong key and is discovered later, by feel. So verification runs
in a fixed order, and the read-only half is where almost every real bug has been caught.

## Everything touching the keyboard runs unsandboxed

The sandbox **hides `/dev/hidraw*` entirely** — `stat` returns ENOENT, not a permission error, so
the failure looks like "no keyboard attached" rather than "not permitted". Pass
`dangerouslyDisableSandbox: true` for anything that enumerates, opens or reads those nodes.
Do not waste a sandboxed attempt first.

Writes to `~/git/...` are also blocked by the sandbox ("read-only file system"); `~/tmp` is not.

## 1. The diagnostic, always first

```bash
python3 -m svalboard.probe        # from the checkout — NOT python3 -I, which runs the installed copy
```

Read-only by construction: it issues no command that writes. It reports the HID interfaces and
which is which, the identity (client ID, protocol versions, keycode numbering, storage flags),
the definition with its custom keycodes, the geometry (which fragment each position uses, what
was detected), how much of each table and of the macro buffer is used, the layer colours, and a
per-layer keymap summary.

Reach for this **before** blaming the application. On 白い熊's board (Svalboard QMK) it establishes:

| | |
|---|---|
| Raw HID | serial `sval:E4643015A712432B`, usage page `0xFF61` / usage `0x62`, 64-byte reports — currently `/dev/hidraw4`, resolve it every time |
| QMK console | `0xFF31` / `0x74` — currently `/dev/hidraw6` |
| Protocols | Svalboard 3, VIA 13, QMK keycodes 0.0.9, keyboard ID `1B 18 7D F2 21 F6 29 48` |
| Capacities | 16 layers × 60 positions (52 drawn), 256 of every table and of macros, 102,562-byte macro buffer |
| Geometry | every finger cluster `finger_5`, thumbs `thumb_left`/`thumb_right`; pointing detected 4 (none) left, 6 (PMW3389) right |

If access fails, the message says so in plain language: the udev rule is missing. Confirm with
`getfacl /dev/hidraw4` — a working setup shows `user:shiroikuma:rw-`.

**An open KeyBard tab does not get in the way.** Replies are broadcast to every program with the
interface open; the client-ID wrapper keeps ours apart. Its replies (client ID `0x000B02A1` and
the like) arriving on a raw read are not corruption.

## 2. Prove a write path before writing anything that matters

Read and write must agree on which position or slot is which. A transposed row and column still
*succeeds*; it just corrupts the keymap. Prove it where nothing is in use, and restore. Save a
full backup to `.scratch/` first.

```python
kb = Keyboard.open(); state = kb.load()
backup = list(state.keymap)                  # keep this
LAYER, ROW, COL = 6, 1, 0                    # layer 6 is empty on this board
assert all(c in (0, 0xFFFF) for c in state.layer(LAYER)), "not empty — pick another layer"
index = LAYER * state.keys_per_layer + ROW * state.cols + COL

kb.write_key(LAYER, ROW, COL, 0x0004)        # KC_A as a marker
after = kb.read_keymap(state.capacities.layers, state.rows, state.cols)
assert [i for i, (a, b) in enumerate(zip(backup, after)) if a != b] == [index]

kb.write_key(LAYER, ROW, COL, backup[index]) # restore
assert kb.read_keymap(state.capacities.layers, state.rows, state.cols) == backup
```

**Exactly one position must differ, and it must be the expected one.** Anything else means the
addressing is wrong — stop and fix it before touching a used layer.

The same pattern for the rest, all verified on 2026-11-02:

- **Tables**: write slot 255 with `kb.write_entry(Kind, 255, entry)`, check `read_table` finds
  exactly `[255]`, write `Kind()` back and compare `pack()` with what was there.
- **Macros**: `write_macros(state.macros, size)` with the macros unchanged; the buffer read back
  (`read_macro_buffer(size, terminators=count)`) must be byte-identical.
- **Names**: write a label on empty layer 6 or an unused macro, read it, clear it.
- **Board settings**: write a value's current value back with `write_menu_values`.

## 3. Things that look like faults and are not

- **`0xFFFF` in the keymap** is erased flash — a position never written. On this board that is
  the double-south slot (column 5) of each finger row, which the 5-key clusters do not draw.
- **Sixty matrix positions, fifty-two drawn.** The same eight.
- **VIA's macro count reading 0** with a one-byte read: it is 256, two bytes little-endian.
- **`0xFF` in place of the command byte** is the firmware saying it has no handler for that
  command — not a malformed request.

## 4. Reading Output Status

`SV_OUTPUT_STATUS` **types** its report as keystrokes into the focused window (`send_string`);
it no longer prints to the console as Vial firmware did. The Svalboard page's "Read" opens a
focused box for it. **The host cannot trigger it** — only a physical press runs a keycode — so
ask 白い熊 to press it; the box names the key (“layer 3, cluster 1 centre” — the left index — on
this board).

The board types US key positions, so on another keyboard layout the digits and punctuation
change. Its wording, from `output_keyboard_info` in `keyboards/svalboard/svalboard.c`, is what
`tests/test_console.py` checks the parser against. Note `cpi`, not `dpi`.

## 5. Never write on 白い熊's behalf without asking

The application asks for confirmation before writing, and so should any script. Reading is free;
writing is not. When a check needs a write, use an unused layer or slot, restore it, and say what
was done.
