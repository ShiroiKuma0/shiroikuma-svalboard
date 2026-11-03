# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
"""What a keycode does, in words, for every keycode the generated table leaves bare.

The table from vial-gui describes the unusual keys and leaves the ordinary ones — the
letters, digits, punctuation, Enter, the modifiers — with nothing but their name.
Those still deserve a line: “KC_SCOLON” says little to someone who has not read
QMK's sources. The composed keycodes (mod-tap, layer-tap, a key held with modifiers,
one-shot modifiers) are described from their bits, so every combination reads as a
sentence and not as ``LCTL_T(KC_A)``.

The behaviour described is QMK's, as documented at docs.qmk.fm and implemented in
``quantum/`` of github.com/svalboard/qmk (GPL-2.0-or-later).
"""

from __future__ import annotations

#: The four modifier bits of a modified or mod-tap keycode, and the right-hand flag.
_MOD_BITS = ((0x0100, "Ctrl"), (0x0200, "Shift"), (0x0400, "Alt"), (0x0800, "Super"))
_MOD_RIGHT = 0x1000

#: The five bits of a one-shot modifier: Ctrl, Shift, Alt, GUI, right-hand.
_OSM_BITS = ((0x01, "Ctrl"), (0x02, "Shift"), (0x04, "Alt"), (0x08, "Super"))
_OSM_RIGHT = 0x10

QK_MOD_TAP = 0x2000
QK_LAYER_TAP = 0x4000
QK_LAYER_TAP_MAX = 0x4FFF
QK_ONE_SHOT_MOD = 0x52A0
QK_ONE_SHOT_MOD_MAX = 0x52BF


def modifiers_text(bits: int, *, right: bool) -> str:
    """``Left Ctrl+Shift``, naming Meh and Hyper where the combination is one."""
    names = [name for bit, name in _MOD_BITS if bits & bit]
    text = f"{'Right' if right else 'Left'} {'+'.join(names)}"
    if names == ["Ctrl", "Shift", "Alt"]:
        return f"Meh ({text})"
    if names == ["Ctrl", "Shift", "Alt", "Super"]:
        return f"Hyper ({text})"
    return text


def _mask_text(code: int) -> str:
    return modifiers_text(code & 0x0F00, right=bool(code & _MOD_RIGHT))


def held_with(code: int, inner: str) -> str:
    """A basic key sent with modifiers held: ``LCTL(KC_C)``."""
    mods = _mask_text(code)
    return f"{mods} + {inner}: one press sends {inner} with {mods} held down."


def mod_tap(code: int, inner: str) -> str:
    mods = _mask_text(code)
    return (
        f"Mod-tap: tap it for {inner}; hold it for {mods}. Held longer than the "
        f"tapping term, it acts as the modifier; QMK settings → Tap-Hold decide "
        f"what happens when another key is pressed meanwhile."
    )


def layer_tap(layer: int, inner: str) -> str:
    return (
        f"Layer-tap: tap it for {inner}; hold it and layer {layer} is on while it is "
        f"held. Held longer than the tapping term, it counts as a hold; QMK "
        f"settings → Tap-Hold decide what happens when another key is pressed "
        f"meanwhile."
    )


def one_shot_mod(code: int) -> str:
    bits = code & 0x1F
    names = [name for bit, name in _OSM_BITS if bits & bit]
    side = "Right" if bits & _OSM_RIGHT else "Left"
    mods = f"{side} {'+'.join(names)}" if names else "no modifier"
    if names == ["Ctrl", "Shift", "Alt"]:
        mods = f"Meh ({mods})"
    elif names == ["Ctrl", "Shift", "Alt", "Super"]:
        mods = f"Hyper ({mods})"
    return (
        f"One-shot {mods}: tap it, and {mods} applies to the next key only — no "
        f"need to hold it. Held down, it works as an ordinary modifier."
    )


def template(code: int) -> str:
    """The outer half of a composed keycode, before its inner key is chosen."""
    if QK_LAYER_TAP <= code <= QK_LAYER_TAP_MAX:
        layer = (code >> 8) & 0x0F
        return (
            f"Layer-tap: tap for one key, hold for layer {layer}. Click it, then "
            f"pick the key it types when tapped."
        )
    if code & QK_MOD_TAP:
        mods = _mask_text(code)
        return (
            f"Mod-tap: tap for one key, hold for {mods}. Click it, then pick the key "
            f"it types when tapped."
        )
    mods = _mask_text(code)
    return (
        f"{mods} held down with one key, sent by a single press. Click it, then pick "
        f"the key."
    )


#: Layer operations: prefix → description, ``{n}`` the layer.
LAYER_TEXT = {
    "MO": "Momentary layer {n}: on while this key is held, off again when it is "
          "released.",
    "TO": "Go to layer {n}: turn it on and every other layer off, apart from the "
          "default layer.",
    "DF": "Make layer {n} the default (base) layer, until the keyboard restarts.",
    "TG": "Toggle layer {n}: each press turns it on or off.",
    "OSL": "One-shot layer {n}: it applies to the next key pressed only, then turns "
           "off. Held down, it works as a momentary layer.",
    "TT": "Tap-toggle layer {n}: held, it is a momentary layer; tapped several "
          "times in a row (QMK settings → Tap-Hold → Tapping Toggle, five by "
          "default), it toggles the layer on, and the same again turns it off.",
    "PDF": "Make layer {n} the default and save it, so it is still the default after "
           "the keyboard loses power.",
}

MACRO_TEXT = (
    "Macro {n}: plays the sequence of keys, text and delays set for it on the "
    "Macros page."
)
TAP_DANCE_TEXT = (
    "Tap dance {n}: one key that sends something different for a tap, a hold, a "
    "double tap or a tap then hold — set on the Tap dances page."
)


_PUNCTUATION = {
    "KC_ENTER": "Enter (Return).",
    "KC_ESCAPE": "Escape.",
    "KC_BSPACE": "Backspace: delete the character before the cursor.",
    "KC_TAB": "Tab.",
    "KC_SPACE": "Space bar.",
    "KC_MINUS": "- (minus); with Shift, _ (underscore).",
    "KC_EQUAL": "= (equals); with Shift, + (plus).",
    "KC_LBRACKET": "[ (left square bracket); with Shift, { (left brace).",
    "KC_RBRACKET": "] (right square bracket); with Shift, } (right brace).",
    "KC_BSLASH": "\\ (backslash); with Shift, | (vertical bar).",
    "KC_SCOLON": "; (semicolon); with Shift, : (colon).",
    "KC_QUOTE": "' (apostrophe); with Shift, \" (double quote).",
    "KC_GRAVE": "` (grave accent, backtick); with Shift, ~ (tilde).",
    "KC_COMMA": ", (comma); with Shift, < (less than).",
    "KC_DOT": ". (full stop); with Shift, > (greater than).",
    "KC_SLASH": "/ (slash); with Shift, ? (question mark).",
    "KC_CAPSLOCK": "Caps Lock: each press turns capitals on or off.",
    "KC_APPLICATION": "Menu (the Application key): opens the context menu.",
    "KC_NUMLOCK": "Num Lock: switches the keypad between digits and movement keys.",
    "KC_PSCREEN": "Print Screen: on this desktop, takes a screenshot.",
    "KC_SCROLLLOCK": "Scroll Lock.",
    "KC_PAUSE": "Pause (Break).",
    "KC_INSERT": "Insert: switches between inserting and overwriting text.",
    "KC_HOME": "Home: to the start of the line.",
    "KC_END": "End: to the end of the line.",
    "KC_PGUP": "Page Up.",
    "KC_PGDOWN": "Page Down.",
    "KC_DELETE": "Delete: delete the character after the cursor.",
    "KC_RIGHT": "Arrow right.",
    "KC_LEFT": "Arrow left.",
    "KC_DOWN": "Arrow down.",
    "KC_UP": "Arrow up.",
    "KC_KP_SLASH": "Keypad /.",
    "KC_KP_ASTERISK": "Keypad *.",
    "KC_KP_MINUS": "Keypad −.",
    "KC_KP_PLUS": "Keypad +.",
    "KC_KP_ENTER": "Keypad Enter.",
    "KC_KP_DOT": "Keypad . (with Num Lock off, Delete).",
    "KC_KP_EQUAL": "Keypad =.",
    "KC_KP_COMMA": "Keypad , (used on Brazilian and some other keyboards).",
    "KC_LCTRL": "Left Ctrl, a modifier: held while another key is pressed.",
    "KC_LSHIFT": "Left Shift, a modifier: held while another key is pressed.",
    "KC_LALT": "Left Alt, a modifier: held while another key is pressed.",
    "KC_LGUI": "Left Super (the Windows or Command key), a modifier.",
    "KC_RCTRL": "Right Ctrl, a modifier: held while another key is pressed.",
    "KC_RSHIFT": "Right Shift, a modifier: held while another key is pressed.",
    "KC_RALT": "Right Alt, a modifier; on many layouts AltGr, for the third symbol "
               "on a key.",
    "KC_RGUI": "Right Super (the Windows or Command key), a modifier.",
    "KC_JYEN": "¥ (yen), on Japanese keyboards; elsewhere usually \\.",
    "KC_HELP": "Help.",
    "KC_SLCT": "Select.",
    "KC_STOP": "Stop: cancel the current operation.",
    "KC_AGIN": "Again: redo.",
    "KC_UNDO": "Undo.",
    "KC_CUT": "Cut.",
    "KC_COPY": "Copy.",
    "KC_PSTE": "Paste.",
    "KC_FIND": "Find.",
    "KC_MSTP": "Media stop.",
    "KC_WH_U": "Mouse wheel up: scroll up.",
    "KC_WH_D": "Mouse wheel down: scroll down.",
    "KC_WH_L": "Mouse wheel left: scroll left.",
    "KC_WH_R": "Mouse wheel right: scroll right.",
    "KC_NO": "None: the key does nothing. Unlike Transparent, it also stops the "
             "layers below from showing through.",
    "KC_TRNS": "Transparent (▽): the key does whatever the next active layer below "
               "has at this position.",
}

#: Each shifted symbol, and the key it is Shift plus.
_SHIFTED = {
    "KC_TILD": ("~", "tilde", "`"),
    "KC_EXLM": ("!", "exclamation mark", "1"),
    "KC_AT": ("@", "at sign", "2"),
    "KC_HASH": ("#", "hash", "3"),
    "KC_DLR": ("$", "dollar", "4"),
    "KC_PERC": ("%", "percent", "5"),
    "KC_CIRC": ("^", "caret", "6"),
    "KC_AMPR": ("&", "ampersand", "7"),
    "KC_ASTR": ("*", "asterisk", "8"),
    "KC_LPRN": ("(", "left parenthesis", "9"),
    "KC_RPRN": (")", "right parenthesis", "0"),
    "KC_UNDS": ("_", "underscore", "-"),
    "KC_PLUS": ("+", "plus", "="),
    "KC_LCBR": ("{", "left brace", "["),
    "KC_RCBR": ("}", "right brace", "]"),
    "KC_LT": ("<", "less than", ","),
    "KC_GT": (">", "greater than", "."),
    "KC_COLN": (":", "colon", ";"),
    "KC_PIPE": ("|", "vertical bar", "\\"),
    "KC_QUES": ("?", "question mark", "/"),
    "KC_DQUO": ('"', "double quote", "'"),
}

_DIGIT_SHIFT = dict(zip("1234567890", "!@#$%^&*()"))


def _build() -> dict[str, str]:
    table = dict(_PUNCTUATION)
    for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        table[f"KC_{letter}"] = f"The letter {letter}."
    for digit, shifted in _DIGIT_SHIFT.items():
        table[f"KC_{digit}"] = f"The digit {digit}; with Shift, {shifted}."
    for number in range(1, 25):
        table[f"KC_F{number}"] = f"Function key F{number}."
    for digit in "1234567890":
        table[f"KC_KP_{digit}"] = f"Keypad {digit}."
    for name, (symbol, word, base) in _SHIFTED.items():
        table[name] = (
            f"{symbol} ({word}): Shift + {base}, sent by one key. On a layout other "
            f"than US, the shifted symbol of that key."
        )
    return table


#: Descriptions by keycode name, for names the generated table leaves bare.
BASIC = _build()
