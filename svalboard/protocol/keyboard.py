# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 白い熊
#
# The command sequences here follow Svalboard QMK (modules/svalboard/core and
# keyboards/svalboard of github.com/svalboard/qmk) and QMK's VIA (quantum/via.c), all
# GPL-2.0-or-later. They are interface facts.
"""One connected keyboard, and everything the interface asks of it.

This is the only place that speaks the protocol. Everything above it deals in Python
objects, so the interface never has to know that VIA keycodes go out big-endian while
every Svalboard field is little-endian, or how a buffer is chunked.

Reads are eager and happen once on connect: identity, definition, capacities, the whole
keymap, the macros and every behaviour table. The tables are read sparsely — the
keyboard is asked for the next entry in use, not for all 256 of each — and the macro
buffer only as far as its last macro, so connecting stays quick even though the board
has room for far more than it uses.
"""

from __future__ import annotations

import json
import lzma
import struct
from collections.abc import Callable
from dataclasses import dataclass, field

from ..hid.client import ClientSession
from ..hid.enumerate import HidInterface, find_raw_hid
from ..hid.transport import NOT_FOUND, RawHidTransport, TransportError
from .constants import FRAGMENT_NONE
from .constants import (
    FEATURE2_DEFAULT_LAYER_SET,
    FEATURE_DEFAULT_LAYER_STATE,
    FEATURE2_MODIFIER_STATE,
    IDENTITY_CHANNEL,
    IDENTITY_COMMIT,
    IDENTITY_INFO,
    IDENTITY_NAME,
    IDENTITY_REBOOT,
    RGBLIGHT_BRIGHTNESS,
    RGBLIGHT_CHANNEL,
    UPDATE_CHANNEL,
    UPDATE_INFO,
    UPDATE_THIS_HAND,
    CUSTOM_CHANNEL,
    DEFINITION_CHUNK,
    LABEL_SIZE,
    LAYER_COLOUR_VALUE,
    SUPPORTED_SVAL_PROTOCOL,
    SVAL_MACRO_HEADER,
    VIA_BUFFER_HEADER,
    Label,
    Sval,
    Table,
    Via,
    ViaValue,
)
from .dynamic import (
    AltRepeatKey,
    Combo,
    DynamicEntryError,
    KeyOverride,
    Leader,
    TapDance,
)
from .fragments import compose, has_fragments
from .keycodes import KeycodeSet
from .kle import Layout, from_definition
from .macros import Macro, deserialize_buffer, serialize_content
from .menus import Control
from .pointing import FEATURE2_POINTING_HARDWARE, PointingReport, touchpad_menu
from .pointing import decode as decode_pointing
from .menus import controls as menu_controls
from .qmk_settings import QmkSettings


class ProtocolError(Exception):
    """The keyboard answered, but not with something usable."""


@dataclass
class Capacities:
    layers: int = 0
    macros: int = 0
    macro_bytes: int = 0
    tap_dances: int = 0
    combos: int = 0
    key_overrides: int = 0
    alt_repeat_keys: int = 0
    leaders: int = 0


@dataclass
class LayerState:
    """The reply to LAYER_STATE_GET. A mask has one bit per layer."""

    active: int = 0
    #: ``None`` on firmware that does not report it.
    default: int | None = None
    #: Modifiers in HID order (bit 0 left Ctrl … bit 7 right GUI), held, one-shot
    #: or locked; ``None`` on firmware that does not report them.
    modifiers: int | None = None
    caps_word: bool = False
    caps_lock: bool = False

    @property
    def layers(self) -> list[int]:
        """The layers keys are read from, highest first; layer 0 when none is on."""
        mask = self.active | (self.default or 0)
        return [bit for bit in range(31, -1, -1) if mask & (1 << bit)] or [0]


@dataclass
class Identity:
    via_protocol: int = -1
    #: The Svalboard protocol version from ``GET_INFO``.
    sval_protocol: int = 0
    keyboard_id: int = 0
    #: The four feature bytes of ``GET_INFO`` (bytes 14, 19, 20 and 21 of the reply).
    features: tuple[int, int, int, int] = (0, 0, 0, 0)
    #: The QMK keycode numbering the firmware uses, e.g. ``(0, 0, 9)``.
    keycode_version: tuple[int, int, int] = (0, 0, 0)
    #: Bit 0: settings were reset because storage was unreadable; bit 1: a change
    #: could not be saved since boot; bit 2: reset to defaults by a different build.
    storage_flags: int = 0
    serial: str = ""

    @property
    def has_svalboard_extension(self) -> bool:
        """Layer colours and the other board settings are reachable."""
        return self.sval_protocol > 0

    @property
    def keyboard_id_hex(self) -> str:
        return " ".join(f"{b:02X}" for b in struct.pack("<Q", self.keyboard_id))

    @property
    def keycode_version_text(self) -> str:
        return ".".join(str(part) for part in self.keycode_version)


@dataclass
class KeyboardState:
    """Everything read from the keyboard, as plain data."""

    identity: Identity = field(default_factory=Identity)
    capacities: Capacities = field(default_factory=Capacities)
    definition: dict = field(default_factory=dict)
    layout: Layout = field(default_factory=Layout)
    keymap: list[int] = field(default_factory=list)
    #: Hue, saturation and value per layer. The firmware stores hue and saturation;
    #: value is always reported as full.
    layer_colours: list[tuple[int, int, int]] = field(default_factory=list)
    macros: list[Macro] = field(default_factory=list)
    tap_dances: list[TapDance] = field(default_factory=list)
    combos: list[Combo] = field(default_factory=list)
    key_overrides: list[KeyOverride] = field(default_factory=list)
    alt_repeat_keys: list[AltRepeatKey] = field(default_factory=list)
    leaders: list[Leader] = field(default_factory=list)
    qmk_supported: set[int] = field(default_factory=set)
    qmk_values: dict[int, int] = field(default_factory=dict)
    #: Per composition position: the stored choice (an option index) and what the
    #: hardware reports, ``0xFF`` meaning none.
    fragment_selections: list[int] = field(default_factory=list)
    fragment_detected: list[int] = field(default_factory=list)
    #: The board's own settings, by :attr:`Control.slot` (channel and value id).
    custom_values: dict[int, int] = field(default_factory=dict)
    #: Names stored on the board, keyed by (label type, index).
    labels: dict[tuple[int, int], str] = field(default_factory=dict)
    #: The layer the keyboard starts on, as it reports it; None if it cannot say.
    default_layer: int | None = None
    #: The board's own name (the USB product string), and how long it may be.
    board_name: str = ""
    board_name_max: int = 0
    #: The release tag of the firmware on the half plugged in, e.g. ``v4.3.4``.
    firmware_version: str = ""
    #: Which pointing module each half has; None on firmware that cannot say.
    pointing: PointingReport | None = None

    @property
    def menus(self) -> list:
        """The definition's menus, plus the layer lights' brightness.

        Brightness is QMK's own RGB-light setting rather than a Svalboard value, so the
        definition does not list it; it belongs beside the layer colours it scales.
        """
        menus = [dict(group) for group in (self.definition.get("menus") or [])]
        brightness = {
            "label": "Brightness (all layers)",
            "type": "range",
            "options": [0, 255],
            "content": ["id_qmk_rgblight_brightness", RGBLIGHT_CHANNEL, RGBLIGHT_BRIGHTNESS],
        }
        for group in menus:
            if str(group.get("label", "")).lower().startswith("layer colo"):
                group["content"] = [brightness, *(group.get("content") or [])]
                break
        # The touchpad's settings exist on firmware that says so, but the definition
        # does not list them; a definition that one day does wins.
        touchpad = touchpad_menu(self.identity.features)
        listed = {control.key for control in menu_controls(menus)}
        if touchpad is not None and "id_pad_tap" not in listed:
            menus.append(touchpad)
        return menus

    @property
    def menu_controls(self) -> list[Control]:
        return menu_controls(self.menus)

    @property
    def rows(self) -> int:
        return self.layout.rows

    @property
    def cols(self) -> int:
        return self.layout.cols

    @property
    def keys_per_layer(self) -> int:
        return self.rows * self.cols

    @property
    def name(self) -> str:
        return str(self.definition.get("name") or "Keyboard")

    def layer(self, index: int) -> list[int]:
        start = index * self.keys_per_layer
        return self.keymap[start : start + self.keys_per_layer]

    def keycode_set(self) -> KeycodeSet:
        return KeycodeSet(
            layers=self.capacities.layers,
            macros=self.capacities.macros,
            tap_dances=self.capacities.tap_dances,
            custom_keycodes=self.definition.get("customKeycodes") or [],
        )


#: Table number, entry class, getter and setter command, and the capacity field.
_TABLES = {
    TapDance: (Table.TAP_DANCE, Sval.TAP_DANCE_GET, Sval.TAP_DANCE_SET, "tap_dance"),
    Combo: (Table.COMBO, Sval.COMBO_GET, Sval.COMBO_SET, "combo"),
    KeyOverride: (
        Table.KEY_OVERRIDE, Sval.KEY_OVERRIDE_GET, Sval.KEY_OVERRIDE_SET, "key_override"
    ),
    AltRepeatKey: (
        Table.ALT_REPEAT_KEY,
        Sval.ALT_REPEAT_KEY_GET,
        Sval.ALT_REPEAT_KEY_SET,
        "alt_repeat_key",
    ),
    Leader: (Table.LEADER, Sval.LEADER_GET, Sval.LEADER_SET, "leader"),
}


def fit_label(text: str) -> str:
    """The longest prefix of ``text`` the board can store: 16 bytes of UTF-8, no control
    characters (tab aside), never a character cut in half."""
    clean = "".join(ch for ch in text if ch == "\t" or ord(ch) >= 0x20)
    out = ""
    for ch in clean:
        if len((out + ch).encode("utf-8")) > LABEL_SIZE:
            break
        out += ch
    return out


def encode_label(text: str) -> bytes:
    return fit_label(text).strip().encode("utf-8").ljust(LABEL_SIZE, b"\x00")


def _rest(payload: tuple[int | bytes, ...]) -> tuple[int | bytes, ...]:
    """Everything after the first byte of a payload given as ints and byte strings."""
    head, *tail = payload
    if isinstance(head, int):
        return tuple(tail)
    return (bytes(head[1:]), *tail)


class Keyboard:
    """Reads and writes one keyboard over raw HID."""

    def __init__(self, transport: RawHidTransport) -> None:
        self.transport = transport
        self.session = ClientSession(transport)
        self.state = KeyboardState()

    # -- connecting --------------------------------------------------------------

    @classmethod
    def open(cls, interface: HidInterface | None = None, **kwargs) -> Keyboard:
        if interface is None:
            found = find_raw_hid()
            if not found:
                raise TransportError(NOT_FOUND)
            interface = found[0]
        transport = RawHidTransport(interface, **kwargs)
        transport.open()
        return cls(transport)

    def close(self) -> None:
        self.transport.close()

    def __enter__(self) -> Keyboard:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- raw helpers -------------------------------------------------------------

    def _via(self, *payload: int | bytes, echo: bytes | None = None) -> bytes:
        """A VIA command; the reply as VIA wrote it, command byte first."""
        first = payload[0] if isinstance(payload[0], int) else payload[0][0]
        reply = self.session.via(first, *_rest(payload), echo=echo)
        if reply[0] == Via.UNHANDLED and first != Via.UNHANDLED:
            raise ProtocolError(f"The keyboard does not handle VIA command {first:#04x}.")
        return reply

    def _sval(self, command: int, *rest: int | bytes, echo: bytes | None = None) -> bytes:
        """A Svalboard command; the reply with the echoed command first."""
        reply = self.session.sval(command, *rest, echo=echo)
        if reply[0] == Sval.ERROR:
            raise ProtocolError(f"The keyboard rejected Svalboard command {command:#04x}.")
        return reply

    def _sval_request(self, command: int, payload: bytes) -> bytes:
        return self._sval(command, payload)

    # -- reading -----------------------------------------------------------------

    def load(self, progress: Callable[[str], None] | None = None) -> KeyboardState:
        """Read the whole keyboard. Call once on connect."""
        step = progress or (lambda _text: None)
        state = KeyboardState()
        step("Reading the keyboard's identity")
        state.identity = self.read_identity()
        state.identity.serial = self.transport.interface.serial
        step("Reading the keyboard definition")
        state.definition = self.read_definition()
        state.capacities = self.read_capacities(state.definition)
        if has_fragments(state.definition):
            state.fragment_detected = self.read_fragment_detection()
            state.fragment_selections = self.read_fragment_selections()
            state.layout = compose(
                state.definition,
                selections=state.fragment_selections,
                detected=state.fragment_detected,
            )
        else:
            state.layout = from_definition(state.definition)
        step("Reading the keymap")
        state.keymap = self.read_keymap(
            state.capacities.layers, state.layout.rows, state.layout.cols
        )
        step("Reading the macros")
        state.macros = self.read_macros(
            state.capacities.macros, state.capacities.macro_bytes
        )
        step("Reading tap dances, combos and overrides")
        state.tap_dances = self.read_table(TapDance, state.capacities.tap_dances)
        state.combos = self.read_table(Combo, state.capacities.combos)
        state.key_overrides = self.read_table(KeyOverride, state.capacities.key_overrides)
        state.alt_repeat_keys = self.read_table(
            AltRepeatKey, state.capacities.alt_repeat_keys
        )
        state.leaders = self.read_table(Leader, state.capacities.leaders)
        step("Reading QMK settings")
        settings = QmkSettings(self._sval_request)
        state.qmk_supported = settings.query_supported()
        state.qmk_values = settings.read_all()
        state.layer_colours = self.read_layer_colours(state.capacities.layers)
        step("Reading the board's settings and names")
        state.custom_values = self.read_custom_values(state.menu_controls)
        state.labels = self.read_all_labels(state.capacities)
        state.default_layer = self.read_default_layer(state.identity)
        state.board_name, state.board_name_max = self.read_board_name()
        state.firmware_version = self.read_firmware_version()
        state.pointing = self.read_pointing(state.identity)
        self.state = state
        return state

    def read_pointing(self, identity: Identity | None = None) -> PointingReport | None:
        """Which pointing module each half has, if the firmware can say."""
        identity = identity or self.state.identity
        if not identity.features[1] & FEATURE2_POINTING_HARDWARE:
            return None
        return decode_pointing(self._sval(Sval.POINTING_HARDWARE))

    def read_identity(self) -> Identity:
        identity = Identity()
        identity.via_protocol = struct.unpack(
            ">H", self._via(Via.GET_PROTOCOL_VERSION)[1:3]
        )[0]

        info = self._sval(Sval.GET_INFO)
        # Inner reply: command, version (4), UID (8), features, keycode version (3),
        # storage flags, features 2, 3 and 4.
        identity.sval_protocol = struct.unpack_from("<I", info, 1)[0]
        identity.keyboard_id = struct.unpack_from("<Q", info, 5)[0]
        identity.features = (info[13], info[18], info[19], info[20])
        identity.keycode_version = (info[14], info[15], info[16])
        identity.storage_flags = info[17]
        if identity.sval_protocol not in SUPPORTED_SVAL_PROTOCOL:
            raise ProtocolError(
                f"Svalboard protocol {identity.sval_protocol} is not supported; this "
                f"program understands {SUPPORTED_SVAL_PROTOCOL}. Update the firmware or "
                f"this program."
            )
        return identity

    def read_definition(self) -> dict:
        size = struct.unpack_from("<I", self._sval(Sval.DEFINITION_SIZE), 1)[0]
        if not 0 < size <= 1 << 20:
            raise ProtocolError(f"Implausible definition size: {size} bytes.")

        blob = bytearray()
        while len(blob) < size:
            offset = len(blob)
            reply = self._sval(
                Sval.DEFINITION_CHUNK,
                struct.pack("<HB", offset, DEFINITION_CHUNK),
                echo=bytes([Sval.DEFINITION_CHUNK]) + struct.pack("<H", offset),
            )
            count = reply[3]
            if count == 0:
                raise ProtocolError("The keyboard stopped sending its definition.")
            blob += reply[4 : 4 + count]
        try:
            return json.loads(lzma.decompress(bytes(blob[:size])))
        except (lzma.LZMAError, json.JSONDecodeError) as exc:
            raise ProtocolError(f"The keyboard definition is unreadable: {exc}") from exc

    def read_capacities(self, definition: dict) -> Capacities:
        capacities = Capacities()
        capacities.layers = self._via(Via.GET_LAYER_COUNT)[1]
        # Two bytes, little-endian: the Svalboard has 256 macros, which one byte cannot
        # hold — a reader taking only the first byte sees none at all.
        capacities.macros = struct.unpack_from("<H", self._via(Via.MACRO_GET_COUNT), 1)[0]
        capacities.macro_bytes = struct.unpack_from(
            "<I", self._sval(Sval.MACRO_BUFFER_SIZE), 1
        )[0]
        counts = definition.get("sval") or {}
        capacities.tap_dances = int(counts.get("tap_dance") or 0)
        capacities.combos = int(counts.get("combo") or 0)
        capacities.key_overrides = int(counts.get("key_override") or 0)
        capacities.alt_repeat_keys = int(counts.get("alt_repeat_key") or 0)
        capacities.leaders = int(counts.get("leader") or 0)
        return capacities

    # -- geometry ----------------------------------------------------------------

    def _fragment_bytes(self, command: int) -> list[int]:
        reply = self._sval(command)
        count = reply[1]
        return list(reply[2 : 2 + count])

    def read_fragment_detection(self) -> list[int]:
        return self._fragment_bytes(Sval.FRAGMENT_GET_HARDWARE)

    def read_fragment_selections(self) -> list[int]:
        return self._fragment_bytes(Sval.FRAGMENT_GET_SELECTIONS)

    # -- the keymap --------------------------------------------------------------

    @property
    def _via_chunk(self) -> int:
        return self.session.payload_room - VIA_BUFFER_HEADER

    def read_keymap(self, layers: int, rows: int, cols: int) -> list[int]:
        total = layers * rows * cols * 2
        buffer = bytearray()
        offset = 0
        while offset < total:
            length = min(self._via_chunk, total - offset)
            head = struct.pack(">BH", Via.KEYMAP_GET_BUFFER, offset)
            reply = self._via(head + bytes([length]), echo=head)
            buffer += reply[4 : 4 + length]
            offset += length
        if len(buffer) != total:
            raise ProtocolError(
                f"Short keymap: expected {total} bytes, received {len(buffer)}."
            )
        return list(struct.unpack(f">{layers * rows * cols}H", bytes(buffer)))

    def write_key(self, layer: int, row: int, col: int, code: int) -> None:
        """Set one key. The keycode goes out big-endian, unlike the Svalboard fields."""
        request = struct.pack(">BBBBH", Via.SET_KEYCODE, layer, row, col, code & 0xFFFF)
        self._via(request, echo=request[:4])

    def write_keys(self, changes: list[tuple[int, int, int, int]]) -> None:
        """Apply many single-key writes, in order."""
        for layer, row, col, code in changes:
            self.write_key(layer, row, col, code)

    # -- the switch matrix -------------------------------------------------------

    def read_matrix(self, rows: int, cols: int) -> list[list[bool]]:
        """Which switches are closed right now.

        The reply carries two bytes of VIA header and then one bit per column,
        packed into ceil(cols / 8) bytes per row. This is the only way to see a
        physical press without going through the operating system's input stack —
        which matters on Wayland, where a program cannot observe keys sent to
        another window, and matters here regardless because the key being pressed
        may currently be mapped to something unhelpful.
        """
        request = bytes([Via.GET_KEYBOARD_VALUE, ViaValue.SWITCH_MATRIX_STATE])
        reply = self._via(request, echo=request)
        stride = (cols + 7) // 8
        state: list[list[bool]] = []
        for row in range(rows):
            offset = 2 + row * stride
            chunk = reply[offset : offset + stride]
            state.append(
                [
                    bool(chunk[col // 8] & (1 << (col % 8))) if col // 8 < len(chunk) else False
                    for col in range(cols)
                ]
            )
        return state

    # -- macros ------------------------------------------------------------------

    @property
    def _macro_chunk(self) -> int:
        return self.session.payload_room - SVAL_MACRO_HEADER

    def read_macro_buffer(self, size: int, *, terminators: int | None = None) -> bytes:
        """The macro buffer from the start — all of it, or just its first macros.

        With ``terminators`` the read stops once that many macros have ended: the rest
        of the buffer is never consulted by the firmware, and on the Svalboard it is
        a hundred kilobytes of nothing.
        """
        buffer = bytearray()
        seen = 0
        while len(buffer) < size:
            offset = len(buffer)
            length = min(self._macro_chunk, size - offset)
            head = bytes([Sval.MACRO_BUFFER_GET]) + struct.pack("<I", offset)
            reply = self._sval(Sval.MACRO_BUFFER_GET, head[1:] + bytes([length]), echo=head)
            count = reply[5]
            if count == 0:
                raise ProtocolError(f"The keyboard refused the macro buffer at {offset}.")
            chunk = reply[6 : 6 + count]
            buffer += chunk
            if terminators is not None:
                seen += chunk.count(0)
                if seen >= terminators:
                    break
        return bytes(buffer)

    def read_macros(self, count: int, size: int) -> list[Macro]:
        if not count or not size:
            return []
        return deserialize_buffer(self.read_macro_buffer(size, terminators=count), count)

    def write_macro_bytes(self, offset: int, data: bytes) -> None:
        position = 0
        while position < len(data):
            piece = data[position : position + self._macro_chunk]
            reply = self._sval(
                Sval.MACRO_BUFFER_SET,
                struct.pack("<I", offset + position) + bytes([len(piece)]) + piece,
            )
            if reply[1] != 0:
                raise ProtocolError(
                    f"The keyboard refused macro bytes at {offset + position}."
                )
            position += len(piece)

    def write_macros(self, macros: list[Macro], size: int) -> None:
        """Rewrite the macros.

        There is no way to write one macro: they share a buffer, so a macro that grows
        moves every later one. Only the part of the buffer the macros occupy is sent,
        plus the buffer's last byte, which the firmware checks is a terminator before
        it will run any macro at all.
        """
        content = serialize_content(macros)
        if len(content) > size:
            raise ValueError(
                f"The macros need {len(content)} bytes but the keyboard has room for "
                f"{size}."
            )
        self.write_macro_bytes(0, content)
        if len(content) < size:
            last = self.read_macro_buffer_at(size - 1, 1)
            if last != b"\x00":
                self.write_macro_bytes(size - 1, b"\x00")

    def read_macro_buffer_at(self, offset: int, length: int) -> bytes:
        head = bytes([Sval.MACRO_BUFFER_GET]) + struct.pack("<I", offset)
        reply = self._sval(Sval.MACRO_BUFFER_GET, head[1:] + bytes([length]), echo=head)
        return bytes(reply[6 : 6 + reply[5]])

    # -- behaviour tables --------------------------------------------------------

    def read_table(self, kind: type, count: int) -> list:
        """Every entry of one table, asking only for the entries in use."""
        table = _TABLES[kind][0]
        entries = [kind() for _ in range(count)]
        start = 0
        while start < count:
            reply = self._sval(
                Sval.TABLE_SCAN,
                bytes([table]) + struct.pack("<H", start),
                echo=bytes([Sval.TABLE_SCAN, table]),
            )
            found = reply[2]
            index = struct.unpack_from("<H", reply, 3)[0]
            if not found or index >= count:
                break
            entries[index] = kind.unpack(reply[5 : 5 + kind.SIZE])
            start = index + 1
        return entries

    def read_entry(self, kind: type, index: int):
        getter = _TABLES[kind][1]
        reply = self._sval(
            getter, struct.pack("<H", index), echo=bytes([getter]) + struct.pack("<H", index)
        )
        return kind.unpack(reply[3 : 3 + kind.SIZE])

    def write_entry(self, kind: type, index: int, entry) -> None:
        setter = _TABLES[kind][2]
        reply = self._sval(setter, struct.pack("<H", index) + entry.pack())
        if reply[1] != 0:
            raise DynamicEntryError(
                f"The keyboard refused {kind.__name__} {index} (status {reply[1]})."
            )

    def read_tap_dances(self, count: int) -> list[TapDance]:
        return self.read_table(TapDance, count)

    def read_combos(self, count: int) -> list[Combo]:
        return self.read_table(Combo, count)

    def read_key_overrides(self, count: int) -> list[KeyOverride]:
        return self.read_table(KeyOverride, count)

    def write_tap_dance(self, index: int, entry: TapDance) -> None:
        self.write_entry(TapDance, index, entry)

    def write_combo(self, index: int, entry: Combo) -> None:
        self.write_entry(Combo, index, entry)

    def write_key_override(self, index: int, entry: KeyOverride) -> None:
        self.write_entry(KeyOverride, index, entry)

    def write_alt_repeat_key(self, index: int, entry: AltRepeatKey) -> None:
        self.write_entry(AltRepeatKey, index, entry)

    def write_leader(self, index: int, entry: Leader) -> None:
        self.write_entry(Leader, index, entry)

    # -- board settings ----------------------------------------------------------

    def read_custom_value(
        self, value_id: int, length: int, *, channel: int = CUSTOM_CHANNEL
    ) -> bytes:
        request = bytes([Via.CUSTOM_GET_VALUE, channel, value_id])
        reply = self._via(request, echo=request)
        return bytes(reply[3 : 3 + length])

    def write_custom_value(
        self, value_id: int, data: bytes, *, channel: int = CUSTOM_CHANNEL, save: bool = True
    ) -> None:
        """Set a board value. It applies at once; ``save`` also makes it survive a
        restart, which is one write of the whole settings block — so a batch of values
        is best written with ``save=False`` and then :meth:`save_custom_values`."""
        request = bytes([Via.CUSTOM_SET_VALUE, channel, value_id])
        self._via(request + data, echo=request)
        if save:
            self.save_custom_values(channel=channel)

    def save_custom_values(self, *, channel: int = CUSTOM_CHANNEL) -> None:
        request = bytes([Via.CUSTOM_SAVE, channel])
        self._via(request, echo=request)

    def read_custom_values(self, controls: list[Control]) -> dict[int, int]:
        """Every value the menus name, as one integer each, by :attr:`Control.slot`."""
        values: dict[int, int] = {}
        for control in controls:
            if control.slot in values:
                continue
            data = self.read_custom_value(
                control.value_id, control.width, channel=control.channel
            )
            values[control.slot] = control.decode(data)
        return values

    def write_menu_values(self, writes: list[tuple[Control, int]]) -> None:
        """Write several board values, then store them all with one save."""
        channels = set()
        for control, value in writes:
            self.write_custom_value(
                control.value_id, control.encode(value), channel=control.channel, save=False
            )
            channels.add(control.channel)
        for channel in sorted(channels):
            self.save_custom_values(channel=channel)

    # -- layers ------------------------------------------------------------------

    def read_default_layer(self, identity: Identity) -> int | None:
        """The layer the keyboard starts on: the highest bit of its default mask."""
        if not identity.features[0] & FEATURE_DEFAULT_LAYER_STATE:
            return None
        reply = self._sval(Sval.LAYER_STATE_GET)
        mask = struct.unpack_from("<I", reply, 5)[0]
        return mask.bit_length() - 1 if mask else 0

    def read_layer_state(self, identity: Identity) -> LayerState:
        """Which layers are on right now, and what the board holds beside them."""
        reply = self._sval(Sval.LAYER_STATE_GET)
        state = LayerState(active=struct.unpack_from("<I", reply, 1)[0])
        if identity.features[0] & FEATURE_DEFAULT_LAYER_STATE:
            state.default = struct.unpack_from("<I", reply, 5)[0]
        if identity.features[1] & FEATURE2_MODIFIER_STATE:
            state.modifiers = reply[9]
            state.caps_word = bool(reply[10] & 0x01)
            state.caps_lock = bool(reply[10] & 0x02)
        return state

    def clear_layers(self) -> None:
        """Switch every layer off, leaving the default layer: what TO(default) does.

        Nothing is saved — the layer state lives in memory only. A layer key that is
        held at this moment turns its layer on again when it is next pressed, and a
        switch that is stuck closed stays closed.
        """
        self._sval(Sval.LAYER_STATE_SET, struct.pack("<I", 0))

    def set_default_layer(self, layer: int) -> None:
        """Make ``layer`` the default now and after a restart, as PDF(layer) does."""
        if not self.state.identity.features[1] & FEATURE2_DEFAULT_LAYER_SET:
            raise ProtocolError("This firmware cannot set the default layer.")
        reply = self._sval(Sval.DEFAULT_LAYER_SET, layer)
        if reply[1] != 0:
            raise ProtocolError(f"The keyboard has no layer {layer}.")
        self.state.default_layer = layer

    # -- hardware ----------------------------------------------------------------

    def write_fragment_selections(self, selections: list[int]) -> None:
        """Store which fragment each position uses (an option index, 0xFF for none)."""
        padded = (list(selections) + [FRAGMENT_NONE] * 21)[:21]
        reply = self._sval(Sval.FRAGMENT_SET_SELECTIONS, len(selections), bytes(padded))
        if reply[1] != 0:
            raise ProtocolError(f"The keyboard refused the cluster choice (status {reply[1]}).")
        self.state.fragment_selections = list(selections)

    def _identity(self, command: int, op: int, data: bytes = b"") -> bytes:
        head = bytes([command, IDENTITY_CHANNEL, op])
        return self._via(head + data, echo=head)

    def read_board_name(self) -> tuple[str, int]:
        """The board's own name, and how many bytes it may take; ("", 0) if unsupported."""
        info = self._identity(Via.CUSTOM_GET_VALUE, IDENTITY_INFO)
        if info[0] == Via.UNHANDLED or info[3] != 1 or not info[4]:
            return "", 0
        length, maximum = info[5], info[6]
        name = bytearray()
        while len(name) < length:
            reply = self._identity(Via.CUSTOM_GET_VALUE, IDENTITY_NAME, bytes([len(name)]))
            count = reply[4]
            if reply[3] != 0 or count == 0:
                break
            name += reply[5 : 5 + count]
        return name.decode("utf-8", "replace"), maximum

    def write_board_name(self, name: str) -> None:
        """Store the board's name. The computer sees it after the keyboard restarts."""
        data = name.encode("utf-8")
        maximum = self.state.board_name_max or 32
        if len(data) > maximum:
            raise ProtocolError(f"The name is {len(data)} bytes; the keyboard takes {maximum}.")
        chunk = self.session.payload_room - 5
        for offset in range(0, len(data), chunk) or [0]:
            piece = data[offset : offset + chunk]
            reply = self._identity(
                Via.CUSTOM_SET_VALUE, IDENTITY_NAME, bytes([offset, len(piece)]) + piece
            )
            if reply[3] != 0:
                raise ProtocolError("The keyboard refused the name.")
        reply = self._identity(Via.CUSTOM_SET_VALUE, IDENTITY_COMMIT, bytes([len(data)]))
        if reply[3] != 0:
            raise ProtocolError(f"The keyboard could not save the name (status {reply[3]}).")
        self.state.board_name = name

    def restart(self) -> None:
        """Restart the keyboard about 0.1 s from now; it disconnects for a few seconds."""
        self._identity(Via.CUSTOM_SET_VALUE, IDENTITY_REBOOT)

    def read_firmware_version(self) -> str:
        """The release tag of the half plugged in, or "" if it does not say."""
        head = bytes([Via.CUSTOM_GET_VALUE, UPDATE_CHANNEL, UPDATE_INFO])
        try:
            reply = self._via(head + bytes([UPDATE_THIS_HAND, 1]), echo=head)
        except ProtocolError:
            return ""
        if reply[3] != 0 or reply[4] != 1:
            return ""
        return bytes(reply[9:25]).split(b"\x00", 1)[0].decode("ascii", "replace")

    # -- labels ------------------------------------------------------------------

    def read_labels(self, label_type: int, count: int) -> dict[int, str]:
        """The non-empty names of one kind, asking only for those that are set."""
        labels: dict[int, str] = {}
        start = 0
        while start < count:
            reply = self._sval(
                Sval.LABEL_GET,
                bytes([label_type]) + struct.pack("<H", start),
                echo=bytes([Sval.LABEL_GET, label_type]),
            )
            found = reply[2]
            index = struct.unpack_from("<H", reply, 3)[0]
            if not found or index >= count:
                break
            raw = bytes(reply[5 : 5 + LABEL_SIZE]).split(b"\x00", 1)[0]
            labels[index] = raw.decode("utf-8", "replace")
            start = index + 1
        return labels

    def read_all_labels(self, capacities: Capacities) -> dict[tuple[int, int], str]:
        labels: dict[tuple[int, int], str] = {}
        for label_type, count in (
            (Label.LAYER, capacities.layers),
            (Label.MACRO, capacities.macros),
        ):
            for index, text in self.read_labels(label_type, count).items():
                labels[(int(label_type), index)] = text
        return labels

    def write_label(self, label_type: int, index: int, text: str) -> None:
        """Store a name on the board; an empty one clears it."""
        if not text:
            reply = self._sval(
                Sval.LABEL_CLEAR, bytes([label_type]) + struct.pack("<H", index)
            )
        else:
            data = encode_label(text)
            reply = self._sval(
                Sval.LABEL_SET, bytes([label_type]) + struct.pack("<H", index) + data
            )
        if reply[1] != 0:
            raise ProtocolError(
                f"The keyboard refused the name for {Label(label_type).name.lower()} "
                f"{index} (status {reply[1]})."
            )

    def read_layer_colours(self, layers: int) -> list[tuple[int, int, int]]:
        colours = []
        for layer in range(min(layers, 16)):
            hue, saturation = self.read_custom_value(LAYER_COLOUR_VALUE + layer, 2)
            colours.append((hue, saturation, 255))
        return colours

    def write_layer_colour(self, layer: int, hue: int, saturation: int, value: int = 255) -> None:
        """Set a layer's colour. Brightness is not stored per layer, so ``value`` is
        accepted for symmetry and ignored."""
        self.write_custom_value(
            LAYER_COLOUR_VALUE + layer, bytes([hue & 0xFF, saturation & 0xFF])
        )

    def qmk_settings(self) -> QmkSettings:
        settings = QmkSettings(self._sval_request)
        settings.supported = set(self.state.qmk_supported)
        settings.values = dict(self.state.qmk_values)
        return settings

    # -- verification ------------------------------------------------------------

    def verify_round_trip(self) -> bool:
        """Read the keymap, write it back unchanged, and read it again.

        Run before anything destructive. It proves the write path addresses the same
        positions the read path does — a transposed row and column would corrupt a
        keymap silently, and this is the cheapest way to find that out.
        """
        state = self.state
        before = self.read_keymap(state.capacities.layers, state.rows, state.cols)
        for kmid, code in enumerate(before):
            layer, rest = divmod(kmid, state.keys_per_layer)
            row, col = divmod(rest, state.cols)
            self.write_key(layer, row, col, code)
        after = self.read_keymap(state.capacities.layers, state.rows, state.cols)
        return before == after
