# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# Values from QMK's quantum/keycodes.h (keycode version 0.0.9) as carried by Svalboard
# QMK (github.com/svalboard/qmk, GPL-2.0-or-later). They are interface facts; the test
# suite checks every one against the header.
"""Keycodes Svalboard QMK understands that the generated Vial table leaves unnamed.

The table in :mod:`.table` is generated from vial-gui, which lags QMK: steno, the
Leader key, the extra language and international keys, the key-override and one-shot
switches and a few others have numbers in QMK 0.0.9 but no name there, so a picker
built from it simply cannot offer them — and a keymap holding one shows bare hex.
Svalboard's own configurator offers them, so this does too.

Each entry is ``(name, code, label, tooltip, category, other names)``. The name is
QMK's documented short spelling; the other names (QMK's long form) parse to the same
code. ``FIRMWARE_OFF`` marks keys whose feature the Svalboard build leaves out — they
are offered, as KeyBard offers them, but say plainly that they do nothing on this
board.
"""

from __future__ import annotations

FIRMWARE_OFF = " The Svalboard firmware is built without this feature, so on this board the key does nothing."

STENO = "steno"

#: Steno keys, GeminiPR protocol (STENO_ENABLE with STENO_PROTOCOL = geminipr on the
#: Svalboard). Labels follow the steno chart: number bar, left bank with a trailing
#: dash, vowels between dashes, right bank with a leading dash.
_STENO = (
    ("STN_N1", 0x74C1, "#1", "Steno number bar 1"),
    ("STN_N2", 0x74C2, "#2", "Steno number bar 2"),
    ("STN_N3", 0x74C3, "#3", "Steno number bar 3"),
    ("STN_N4", 0x74C4, "#4", "Steno number bar 4"),
    ("STN_N5", 0x74C5, "#5", "Steno number bar 5"),
    ("STN_N6", 0x74C6, "#6", "Steno number bar 6"),
    ("STN_S1", 0x74C7, "S-₁", "Steno left S (upper)"),
    ("STN_S2", 0x74C8, "S-₂", "Steno left S (lower)"),
    ("STN_TL", 0x74C9, "T-", "Steno left T"),
    ("STN_KL", 0x74CA, "K-", "Steno left K"),
    ("STN_PL", 0x74CB, "P-", "Steno left P"),
    ("STN_WL", 0x74CC, "W-", "Steno left W"),
    ("STN_HL", 0x74CD, "H-", "Steno left H"),
    ("STN_RL", 0x74CE, "R-", "Steno left R"),
    ("STN_A", 0x74CF, "-A-", "Steno vowel A"),
    ("STN_O", 0x74D0, "-O-", "Steno vowel O"),
    ("STN_ST1", 0x74D1, "*₁", "Steno asterisk (upper left)"),
    ("STN_ST2", 0x74D2, "*₂", "Steno asterisk (lower left)"),
    ("STN_RES1", 0x74D3, "Res₁", "Steno reserved key 1"),
    ("STN_RES2", 0x74D4, "Res₂", "Steno reserved key 2"),
    ("STN_PWR", 0x74D5, "Pwr", "Steno power key"),
    ("STN_ST3", 0x74D6, "*₃", "Steno asterisk (upper right)"),
    ("STN_ST4", 0x74D7, "*₄", "Steno asterisk (lower right)"),
    ("STN_E", 0x74D8, "-E-", "Steno vowel E"),
    ("STN_U", 0x74D9, "-U-", "Steno vowel U"),
    ("STN_FR", 0x74DA, "-F", "Steno right F"),
    ("STN_RR", 0x74DB, "-R", "Steno right R"),
    ("STN_PR", 0x74DC, "-P", "Steno right P"),
    ("STN_BR", 0x74DD, "-B", "Steno right B"),
    ("STN_LR", 0x74DE, "-L", "Steno right L"),
    ("STN_GR", 0x74DF, "-G", "Steno right G"),
    ("STN_TR", 0x74E0, "-T", "Steno right T"),
    ("STN_SR", 0x74E1, "-S", "Steno right S"),
    ("STN_DR", 0x74E2, "-D", "Steno right D"),
    ("STN_N7", 0x74E3, "#7", "Steno number bar 7"),
    ("STN_N8", 0x74E4, "#8", "Steno number bar 8"),
    ("STN_N9", 0x74E5, "#9", "Steno number bar 9"),
    ("STN_NA", 0x74E6, "#10", "Steno number bar 10"),
    ("STN_NB", 0x74E7, "#11", "Steno number bar 11"),
    ("STN_NC", 0x74E8, "#12", "Steno number bar 12"),
    ("STN_ZR", 0x74E9, "-Z", "Steno right Z"),
    ("STN_FN", 0x74C0, "Fn", "Steno function key"),
    ("STN_S3", 0x750B, "SS-", "Steno left S, both rows at once"),
    ("STN_TKL", 0x750C, "TK-", "Steno left T and K together"),
    ("STN_PWL", 0x750D, "PW-", "Steno left P and W together"),
    ("STN_HRL", 0x750E, "HR-", "Steno left H and R together"),
    ("STN_FRR", 0x750F, "-FR", "Steno right F and R together"),
    ("STN_PBR", 0x7510, "-PB", "Steno right P and B together"),
    ("STN_LGR", 0x7511, "-LG", "Steno right L and G together"),
    ("STN_TSR", 0x7512, "-TS", "Steno right T and S together"),
    ("STN_DZR", 0x7513, "-DZ", "Steno right D and Z together"),
    ("STN_AO", 0x7514, "AO", "Steno vowels A and O together"),
    ("STN_EU", 0x7515, "EU", "Steno vowels E and U together"),
    ("QK_STENO_BOLT", 0x751C, "Steno\nTX Bolt", "Switch steno output to the TX Bolt protocol"),
    ("QK_STENO_GEMINI", 0x751D, "Steno\nGemini", "Switch steno output to the GeminiPR protocol"),
)

_STENO_LONG = {
    "STN_N1": "QK_STENO_N1", "STN_N2": "QK_STENO_N2", "STN_N3": "QK_STENO_N3",
    "STN_N4": "QK_STENO_N4", "STN_N5": "QK_STENO_N5", "STN_N6": "QK_STENO_N6",
    "STN_S1": "QK_STENO_S1", "STN_S2": "QK_STENO_S2", "STN_TL": "QK_STENO_TL",
    "STN_KL": "QK_STENO_KL", "STN_PL": "QK_STENO_PL", "STN_WL": "QK_STENO_WL",
    "STN_HL": "QK_STENO_HL", "STN_RL": "QK_STENO_RL", "STN_A": "QK_STENO_A",
    "STN_O": "QK_STENO_O", "STN_ST1": "QK_STENO_ST1", "STN_ST2": "QK_STENO_ST2",
    "STN_RES1": "QK_STENO_RESET1", "STN_RES2": "QK_STENO_RESET2",
    "STN_PWR": "QK_STENO_POWER", "STN_ST3": "QK_STENO_ST3", "STN_ST4": "QK_STENO_ST4",
    "STN_E": "QK_STENO_E", "STN_U": "QK_STENO_U", "STN_FR": "QK_STENO_FR",
    "STN_RR": "QK_STENO_RR", "STN_PR": "QK_STENO_PR", "STN_BR": "QK_STENO_BR",
    "STN_LR": "QK_STENO_LR", "STN_GR": "QK_STENO_GR", "STN_TR": "QK_STENO_TR",
    "STN_SR": "QK_STENO_SR", "STN_DR": "QK_STENO_DR", "STN_N7": "QK_STENO_N7",
    "STN_N8": "QK_STENO_N8", "STN_N9": "QK_STENO_N9", "STN_NA": "QK_STENO_NA",
    "STN_NB": "QK_STENO_NB", "STN_NC": "QK_STENO_NC", "STN_ZR": "QK_STENO_ZR",
    "STN_FN": "QK_STENO_FUNCTION", "STN_S3": "QK_STENO_S3", "STN_TKL": "QK_STENO_TKL",
    "STN_PWL": "QK_STENO_PWL", "STN_HRL": "QK_STENO_HRL", "STN_FRR": "QK_STENO_FRR",
    "STN_PBR": "QK_STENO_PBR", "STN_LGR": "QK_STENO_LGR", "STN_TSR": "QK_STENO_TSR",
    "STN_DZR": "QK_STENO_DZR", "STN_AO": "QK_STENO_AO", "STN_EU": "QK_STENO_EU",
    "QK_STENO_BOLT": "QK_STENO_MODE_BOLT", "QK_STENO_GEMINI": "QK_STENO_MODE_GEMINI",
}

EXTRA: tuple[tuple[str, int, str, str, str, tuple[str, ...]], ...] = (
    *(
        (name, code, label, tooltip + ".", STENO, (_STENO_LONG[name],))
        for name, code, label, tooltip in _STENO
    ),
    # -- Behaviour keys -------------------------------------------------------------
    ("QK_LEAD", 0x7C58, "Leader",
     "Leader: press it, then up to five keys; a sequence defined on the Leaders page "
     "sends its output.", "quantum", ("QK_LEADER",)),
    ("OS_ON", 0x7C5A, "One-shot\nOn",
     "Turn one-shot keys on, so one-shot modifiers and layers apply to the next key.",
     "quantum", ("QK_ONE_SHOT_ON",)),
    ("OS_OFF", 0x7C5B, "One-shot\nOff",
     "Turn one-shot keys off: one-shot modifiers and layers then act as ordinary held keys.",
     "quantum", ("QK_ONE_SHOT_OFF",)),
    ("OS_TOGG", 0x7C5C, "One-shot\nToggle", "Toggle one-shot keys on or off.",
     "quantum", ("QK_ONE_SHOT_TOGGLE",)),
    ("KO_TOGG", 0x7C5D, "Overrides\nToggle", "Toggle every key override on or off.",
     "quantum", ("QK_KEY_OVERRIDE_TOGGLE",)),
    ("KO_ON", 0x7C5E, "Overrides\nOn", "Turn key overrides on.",
     "quantum", ("QK_KEY_OVERRIDE_ON",)),
    ("KO_OFF", 0x7C5F, "Overrides\nOff", "Turn key overrides off.",
     "quantum", ("QK_KEY_OVERRIDE_OFF",)),
    ("DT_PRNT", 0x7C70, "Tapping\nTerm?",
     "Type the current tapping term." + FIRMWARE_OFF, "quantum",
     ("QK_DYNAMIC_TAPPING_TERM_PRINT",)),
    ("DT_UP", 0x7C71, "Tapping\nTerm +",
     "Lengthen the tapping term by 5 ms." + FIRMWARE_OFF, "quantum",
     ("QK_DYNAMIC_TAPPING_TERM_UP",)),
    ("DT_DOWN", 0x7C72, "Tapping\nTerm −",
     "Shorten the tapping term by 5 ms." + FIRMWARE_OFF, "quantum",
     ("QK_DYNAMIC_TAPPING_TERM_DOWN",)),
    ("AC_ON", 0x7C74, "Autocorrect\nOn", "Turn autocorrect on." + FIRMWARE_OFF,
     "quantum", ("QK_AUTOCORRECT_ON",)),
    ("AC_OFF", 0x7C75, "Autocorrect\nOff", "Turn autocorrect off." + FIRMWARE_OFF,
     "quantum", ("QK_AUTOCORRECT_OFF",)),
    ("AC_TOGG", 0x7C76, "Autocorrect\nToggle", "Toggle autocorrect." + FIRMWARE_OFF,
     "quantum", ("QK_AUTOCORRECT_TOGGLE",)),
    ("CL_TOGG", 0x7002, "Caps↔Ctrl\nToggle",
     "Toggle treating Caps Lock as Control.", "quantum",
     ("QK_MAGIC_TOGGLE_CONTROL_CAPS_LOCK",)),
    ("BS_TOGG", 0x7010, "\\↔Bksp\nToggle",
     "Toggle swapping Backslash and Backspace.", "quantum",
     ("QK_MAGIC_TOGGLE_BACKSLASH_BACKSPACE",)),
    ("EC_SWAP", 0x7020, "Esc↔Caps\nSwap", "Swap Escape and Caps Lock.", "quantum",
     ("QK_MAGIC_SWAP_ESCAPE_CAPS_LOCK",)),
    ("EC_NORM", 0x7021, "Esc↔Caps\nNormal", "Stop swapping Escape and Caps Lock.",
     "quantum", ("QK_MAGIC_UNSWAP_ESCAPE_CAPS_LOCK",)),
    ("EC_TOGG", 0x7022, "Esc↔Caps\nToggle", "Toggle swapping Escape and Caps Lock.",
     "quantum", ("QK_MAGIC_TOGGLE_ESCAPE_CAPS_LOCK",)),
    ("QK_DEBUG_TOGGLE", 0x7C02, "Debug\nToggle",
     "Toggle QMK's debug output on the console.", "quantum", ("DB_TOGG",)),
    # -- International and language ------------------------------------------------
    ("KC_INT6", 0x8C, "INT 6", "International 6 (PC9800 keypad comma).", "iso",
     ("KC_INTERNATIONAL_6",)),
    ("KC_INT7", 0x8D, "INT 7", "International 7.", "iso", ("KC_INTERNATIONAL_7",)),
    ("KC_INT8", 0x8E, "INT 8", "International 8.", "iso", ("KC_INTERNATIONAL_8",)),
    ("KC_INT9", 0x8F, "INT 9", "International 9.", "iso", ("KC_INTERNATIONAL_9",)),
    ("KC_LNG3", 0x92, "カタカナ", "Language 3: Katakana (Japanese).", "iso",
     ("KC_LANGUAGE_3",)),
    ("KC_LNG4", 0x93, "ひらがな", "Language 4: Hiragana (Japanese).", "iso",
     ("KC_LANGUAGE_4",)),
    ("KC_LNG5", 0x94, "全角\n半角", "Language 5: Zenkaku/Hankaku (Japanese).", "iso",
     ("KC_LANGUAGE_5",)),
    ("KC_LNG6", 0x95, "LANG 6", "Language 6.", "iso", ("KC_LANGUAGE_6",)),
    ("KC_LNG7", 0x96, "LANG 7", "Language 7.", "iso", ("KC_LANGUAGE_7",)),
    ("KC_LNG8", 0x97, "LANG 8", "Language 8.", "iso", ("KC_LANGUAGE_8",)),
    ("KC_LNG9", 0x98, "LANG 9", "Language 9.", "iso", ("KC_LANGUAGE_9",)),
    # -- System and media ----------------------------------------------------------
    ("KC_MENU", 0x76, "Menu", "Menu (USB keyboard page; Application is the usual menu key).",
     "media", ()),
    ("KC_KB_POWER", 0x66, "KB\nPower", "Keyboard-page Power (System Power is usually wanted).",
     "media", ()),
    ("KC_KB_MUTE", 0x7F, "KB\nMute", "Keyboard-page Mute (Audio Mute is usually wanted).",
     "media", ()),
    ("KC_ERAS", 0x99, "Alt\nErase", "Alternate Erase.", "media", ("KC_ALTERNATE_ERASE",)),
    ("KC_SYRQ", 0x9A, "SysRq", "System Request.", "media", ("KC_SYSTEM_REQUEST",)),
    ("KC_CNCL", 0x9B, "Cancel", "Cancel.", "media", ("KC_CANCEL",)),
    ("KC_CLR", 0x9C, "Clear", "Clear.", "media", ("KC_CLEAR",)),
    ("KC_PRIR", 0x9D, "Prior", "Prior.", "media", ("KC_PRIOR",)),
    ("KC_RETN", 0x9E, "Return", "Return (the keyboard-page key, distinct from Enter).",
     "media", ("KC_RETURN",)),
    ("KC_SEPR", 0x9F, "Sep", "Separator.", "media", ("KC_SEPARATOR",)),
    ("KC_OUT", 0xA0, "Out", "Out.", "media", ()),
    ("KC_OPER", 0xA1, "Oper", "Oper.", "media", ()),
    ("KC_CLAG", 0xA2, "Clear\nAgain", "Clear/Again.", "media", ("KC_CLEAR_AGAIN",)),
    ("KC_CRSL", 0xA3, "CrSel", "CrSel/Props.", "media", ("KC_CRSEL",)),
    ("KC_EXSL", 0xA4, "ExSel", "ExSel.", "media", ("KC_EXSEL",)),
    ("KC_PEQL", 0x86, "KP =\nAS/400", "Keypad equals, AS/400 variant.", "media",
     ("KC_KP_EQUAL_AS400",)),
    ("KC_CPNL", 0xBF, "Control\nPanel", "Open the control panel.", "media",
     ("KC_CONTROL_PANEL",)),
    ("KC_ASST", 0xC0, "Assist", "Open the voice assistant.", "media", ("KC_ASSISTANT",)),
    ("KC_MCTL", 0xC1, "Mission\nControl", "macOS Mission Control.", "media",
     ("KC_MISSION_CONTROL",)),
    ("KC_LPAD", 0xC2, "Launch\npad", "macOS Launchpad.", "media", ("KC_LAUNCHPAD",)),
    ("MS_BTN6", 0xD6, "Mouse\n6", "Mouse button 6.", "media", ("QK_MOUSE_BUTTON_6", "KC_BTN6")),
    ("MS_BTN7", 0xD7, "Mouse\n7", "Mouse button 7.", "media", ("QK_MOUSE_BUTTON_7", "KC_BTN7")),
    ("MS_BTN8", 0xD8, "Mouse\n8", "Mouse button 8.", "media", ("QK_MOUSE_BUTTON_8", "KC_BTN8")),
    # -- Lighting and audio --------------------------------------------------------
    ("RGB_M_TW", 0x7834, "RGB\nMode TW", "RGB mode: twinkle.", "backlight",
     ("RGB_MODE_TWINKLE", "UG_TWINKLE")),
    ("CK_ON", 0x748B, "Clicky\nOn", "Turn the clicky sound on." + FIRMWARE_OFF,
     "quantum", ("QK_AUDIO_CLICKY_ON",)),
    ("CK_OFF", 0x748C, "Clicky\nOff", "Turn the clicky sound off." + FIRMWARE_OFF,
     "quantum", ("QK_AUDIO_CLICKY_OFF",)),
    ("AU_NEXT", 0x7494, "Voice\nNext", "Next audio voice." + FIRMWARE_OFF,
     "quantum", ("QK_AUDIO_VOICE_NEXT",)),
    ("AU_PREV", 0x7495, "Voice\nPrev", "Previous audio voice." + FIRMWARE_OFF,
     "quantum", ("QK_AUDIO_VOICE_PREVIOUS",)),
)

#: Keys the generated table names but leaves out of every picker tab, or labels
#: poorly: (name, label, tooltip, category).
RELABEL: tuple[tuple[str, str, str, str], ...] = (
    ("QK_LAYER_LOCK", "Layer\nLock",
     "Layer Lock: keep the layer that is active now switched on after its layer key "
     "is released; press again to unlock.", "quantum"),
    ("QK_REPEAT_KEY", "Repeat", "Repeat the last key pressed, with its modifiers.",
     "quantum"),
    ("QK_ALT_REPEAT_KEY", "Alt\nRepeat",
     "Alternate Repeat: send the alternate of the last key — what the Alt repeat page "
     "defines for it, or QMK's built-in opposite (Left after Right, and so on).",
     "quantum"),
)

#: Tab order for categories added here.
NEW_CATEGORIES = (STENO,)


#: What Svalboard's documentation adds to a custom keycode's own title, by name. The
#: title from the keyboard's definition stays first; this follows it.
SVALBOARD_NOTES = {
    "SV_SCROLL_HOLD": "Svalboard calls this Drag Scroll: while it is held, moving the "
                      "pointer scrolls instead.",
    "SV_SCROLL_TOGGLE": "Both pointers switch between pointing and scrolling until "
                        "pressed again.",
    "SV_RECALIBRATE_POINTER": "Fix Drift: recalibrates a TrackPoint that creeps on its own.",
    "SV_SNIPER_2": "Works while held.",
    "SV_SNIPER_3": "Works while held.",
    "SV_SNIPER_5": "Works while held.",
    "SV_TOGGLE_23_67": "Hold for layers 2 and 3; with the MO 45 key also held, layers 6 "
                       "and 7 — a tri-layer pair.",
    "SV_TOGGLE_45_67": "Hold for layers 4 and 5; with the MO 23 key also held, layers 6 "
                       "and 7 — a tri-layer pair.",
    "SV_MH_CHANGE_TIMEOUTS": "The same setting as the Board settings page's auto-mouse "
                             "Layer Timeout.",
    "SV_TOGGLE_AUTOMOUSE": "With Auto Mouse on, moving a pointer switches to the mouse "
                           "layer until it times out.",
    "SV_OUTPUT_STATUS": "The keyboard types the report into the focused window; the "
                        "Svalboard page's Read catches it.",
    "SV_VELOCITY_SCROLL": "Speed does not depend on DPI, and there is a dead zone around "
                          "the start. Needs x3 firmware or later on both halves.",
    "SV_VELOCITY_SCROLL_TOGGLE": "Speed does not depend on DPI, and there is a dead zone "
                                 "around the start.",
    "SV_AXIS_SCROLL_LOCK": "Scrolling keeps to the axis it starts on, vertical or "
                          "horizontal.",
    "SV_CAPS_WORD": "Capitals until the end of the word, then back to lower case.",
}
