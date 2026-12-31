"""Convert pages to readable text and back without losing anything.

The layout follows Nextion2Text (https://github.com/MMMZZZZ/Nextion2Text), which only
converts one way. See docs/text-format.md for a description of the format.
"""

import re

from .hmi_file import PAGE_TYPE, Component, HmiError, Page

TYPE_NAMES = {
    0: "Waveform", 1: "Slider", 2: "Gmov", 3: "Video", 4: "Audio", 5: "TouchCap",
    51: "Timer", 52: "Variable", 53: "Dual-state Button", 54: "Number",
    55: "Scrolling Text", 56: "Checkbox", 57: "Radio", 58: "QR Code", 59: "XFloat",
    60: "External Picture", 61: "Combo Box", 62: "SLText", 63: "File Stream",
    65: "File Browser", 66: "Data Record", 67: "Switch", 68: "Text Select",
    98: "Button", 106: "Progress Bar", 109: "Hotspot", 112: "Picture",
    113: "Crop Picture", 116: "Text", PAGE_TYPE: "Page", 122: "Gauge",
}
TYPE_NUMBERS = {name: number for number, name in TYPE_NAMES.items()}

EVENT_NAMES = {
    "codesload": "Preinitialize Event",
    "codesloadend": "Postinitialize Event",
    "codesunload": "Page Exit Event",
    "codesdown": "Touch Press Event",
    "codesup": "Touch Release Event",
    "codesslide": "Touch Move Event",
    "codestimer": "Timer Event",
    "codesplayend": "Play Complete Event",
}
EVENT_KEYS = {name: key for key, name in EVENT_NAMES.items()}

SIGNED_16BIT = {"x", "y", "movex", "movey", "endx", "endy"}
COLOR = re.compile(r"(bco|pco|borderc|gdc)\d*")
MAX_NAME_BYTES = 14
CODE_INDENT = " " * 12

HEADER_LINE = re.compile(r"(\S.*?)\s+(\S+)\s*(?://.*)?")
SIMPLE_NAME = re.compile(r'[^\s"/?]+')
ATTRIBUTE_LINE = re.compile(r"(\w+)\s*:\s*(.*)")
VALUE = re.compile(r'(?:"((?:[^"\\]|\\.)*)"|hex\(([0-9A-Fa-f ]*)\)|(#[0-9A-Fa-f]{6})'
                   r"|(0[xX][0-9A-Fa-f]+|-?\d+))\s*(?://.*)?")


# --- text and raw bytes --------------------------------------------------------
# Bytes that the project's encoding cannot represent become lone surrogates in Python
# ("surrogateescape"). They are written as \xE4 in strings and as ⟦E4⟧ in code, where a
# backslash already has a meaning of its own.

def _raw_byte(char):
    code = ord(char)
    return code - 0xDC00 if code >= 0xDC80 else code


def _from_byte(digits):
    value = int(digits, 16)
    return chr(value + 0xDC00 if value >= 0x80 else value)


def code_to_text(raw, codec):
    text = raw.decode(codec, "surrogateescape")
    text = text.replace("⟦", "".join(chr(0xDC00 + byte) for byte in "⟦".encode()))
    return re.sub("[\0\r\n\udc80-\udcff]", lambda m: f"⟦{_raw_byte(m[0]):02X}⟧", text)


def text_to_code(text, codec):
    text = re.sub("⟦([0-9A-Fa-f]{2})⟧", lambda m: _from_byte(m[1]), text)
    return text.encode(codec, "surrogateescape")


_ESCAPES = {"\\": "\\\\", '"': '\\"', "\r": "\\r", "\n": "\\n", "\t": "\\t"}
_UNESCAPES = {escape[1]: char for char, escape in _ESCAPES.items()}


def string_to_text(raw, codec):
    text = raw.decode(codec, "surrogateescape")
    return '"' + re.sub(
        '[\\\\"\0-\x1f\x7f\udc80-\udcff]',
        lambda m: _ESCAPES.get(m[0]) or f"\\x{_raw_byte(m[0]):02X}", text) + '"'


def text_to_string(text, codec):
    def unescape(match):
        if match[1]:
            return _from_byte(match[1])
        if match[2] not in _UNESCAPES:
            raise HmiError(f'unknown escape \\{match[2]} (write a backslash as \\\\)')
        return _UNESCAPES[match[2]]
    return re.sub(r"\\(?:x([0-9A-Fa-f]{2})|(.))", unescape, text).encode(codec, "surrogateescape")


# --- attribute values ------------------------------------------------------------

def is_string(component_type, name):
    return (name in ("objname", "txt", "path", "filter")
            or name == "dir" and component_type != 55       # scroll direction
            or name == "format" and component_type == 66)   # Data Record columns


def value_to_text(component_type, name, raw, codec):
    if is_string(component_type, name):
        return string_to_text(raw, codec)
    if len(raw) not in (1, 2, 4):
        return f"hex({raw.hex()})"
    signed = len(raw) == 4 or (len(raw) == 2 and name in SIGNED_16BIT)
    value = int.from_bytes(raw, "little", signed=signed)
    if len(raw) == 2 and COLOR.fullmatch(name):
        red, green, blue = value >> 11, value >> 5 & 63, value & 31
        rgb = (red << 3 | red >> 2, green << 2 | green >> 4, blue << 3 | blue >> 2)
        return "%-6d // #%02X%02X%02X" % (value, *rgb)
    return str(value)


def text_to_value(component_type, name, text, width, codec):
    """width is the size of a number in bytes; strings may have any length."""
    match = VALUE.fullmatch(text.strip())
    if not match:
        raise HmiError(f"cannot read the value of {name}: {text.strip()}")
    string, raw, color, number = match.groups()
    if is_string(component_type, name):
        if string is None:
            raise HmiError(f'{name} must be text in "quotes"')
        return text_to_string(string, codec)
    if string is not None:
        raise HmiError(f"{name} must be a number, not text")
    if raw is not None:
        value = bytes.fromhex(raw)
        if len(value) != width:
            raise HmiError(f"{name} must be {width} bytes long")
        return value
    if color:
        if not COLOR.fullmatch(name):
            raise HmiError(f"{name} is not a color")
        red, green, blue = bytes.fromhex(color[1:])
        value = red >> 3 << 11 | green >> 2 << 5 | blue >> 3
    else:
        value = int(number, 0) if number[:2] in ("0x", "0X") else int(number)
    bits = width * 8
    if width not in (1, 2, 4) or not -(1 << bits - 1) <= value < 1 << bits:
        raise HmiError(f"{name}: {value} does not fit in {width} byte(s)")
    return (value & (1 << bits) - 1).to_bytes(width, "little")


def _derived_ends(attrs):
    """endx and endy as the editor calculates them, or None if they do not apply."""
    try:
        x, y, w, h = (int.from_bytes(attrs[name], "little") for name in "xywh")
    except KeyError:
        return None
    return {"endx": (x + w - 1 & 0xFFFF).to_bytes(2, "little"),
            "endy": (y + h - 1 & 0xFFFF).to_bytes(2, "little")}


# --- pages -------------------------------------------------------------------------

class Schema:
    """What each component type looks like, learned from the project itself: the order of
    its attributes, the size of each number and which events it has."""

    def __init__(self, pages):
        self.layouts, self.widths, self.events = {}, {}, {}
        for page in pages:
            for component in page.components:
                kind = component.type
                layouts = self.layouts.setdefault(kind, [])
                if list(component.attrs) not in layouts:
                    layouts.append(list(component.attrs))
                for name, value in component.attrs.items():
                    self.widths.setdefault((kind, name), len(value))
                self.events.setdefault(kind, list(component.events))

    def complete(self, component):
        """Put attributes in the editor's order and add events that have no code."""
        kind, names = component.type, set(component.attrs)
        layout = min(self.layouts[kind], key=lambda layout: len(names ^ set(layout)))
        problems = [f"{name} is missing" for name in layout if name not in names]
        problems += [f"{name} does not belong here" for name in component.attrs
                     if name not in layout]
        if problems:
            raise HmiError(", ".join(problems))
        for event in component.events:
            if event not in self.events[kind]:
                raise HmiError(f"it cannot have a {EVENT_NAMES.get(event, event)}")
        return Component({name: component.attrs[name] for name in layout},
                         {event: component.events.get(event, []) for event in self.events[kind]})


def page_to_text(page, codec):
    return "\n".join(_component_to_text(index, component, codec)
                     for index, component in enumerate(page.components))


def _component_to_text(index, component, codec):
    kind = component.type
    name = code_to_text(component.attrs["objname"], codec)
    hidden = {"type", "id"}
    if SIMPLE_NAME.fullmatch(name):
        hidden.add("objname")
    else:
        name = "?"
    ends = _derived_ends(component.attrs)
    if ends and all(component.attrs.get(key) == value for key, value in ends.items()):
        hidden.update(ends)

    lines = [f"{TYPE_NAMES.get(kind, f'Type{kind}')} {name}  // id {index}", "    Attributes"]
    shown = [key for key in component.attrs if key not in hidden]
    width = max(map(len, shown), default=0)
    for key in shown:
        value = value_to_text(kind, key, component.attrs[key], codec)
        lines.append(f"        {key:<{width}} : {value}")
    if any(component.events.values()):
        lines.append("    Events")
        for event, code in component.events.items():
            if code:
                lines.append(f"        {EVENT_NAMES.get(event, event)}")
                lines += [CODE_INDENT + text if text else ""
                          for text in (code_to_text(line, codec) for line in code)]
    return "\n".join(lines) + "\n"


class _Block:
    """The lines of one component, before they are turned into bytes."""

    def __init__(self, kind, name, line):
        self.kind, self.name, self.line = kind, name, line
        self.attrs, self.events = {}, {}   # key -> (text, line number), event -> code


def _split_blocks(text, codec):
    blocks, section, code, blanks = [], None, None, 0
    for number, line in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if code is not None and line.startswith(CODE_INDENT):
            code += [b""] * blanks
            blanks = 0
            code.append(text_to_code(line[len(CODE_INDENT):], codec))
            continue
        if not line.strip():
            blanks += 1
            continue
        stripped, indent = line.strip(), len(line) - len(line.lstrip(" "))
        if code is not None and blanks:
            # One blank line separates components; any others belong to the code above.
            code += [b""] * (blanks if indent else blanks - 1)
        code, blanks = None, 0
        try:
            if stripped.startswith("//"):
                continue
            if indent == 0:
                match = HEADER_LINE.fullmatch(stripped)
                kind = match and TYPE_NUMBERS.get(match[1])
                if match and kind is None and re.fullmatch(r"Type\d+", match[1]):
                    kind = int(match[1][4:])
                if kind is None:
                    raise HmiError(f"expected a component such as 'Button b0', got '{stripped}'")
                blocks.append(_Block(kind, match[2], number))
                section = None
            elif not blocks:
                raise HmiError("the file must start with 'Page <name>'")
            elif indent == 4 and stripped in ("Attributes", "Events"):
                section = stripped
            elif indent == 8 and section == "Attributes":
                match = ATTRIBUTE_LINE.fullmatch(stripped)
                if not match:
                    raise HmiError(f"expected 'name : value', got '{stripped}'")
                if match[1] in blocks[-1].attrs:
                    raise HmiError(f"{match[1]} is set twice")
                blocks[-1].attrs[match[1]] = match[2], number
            elif indent == 8 and section == "Events":
                event = EVENT_KEYS.get(stripped, stripped)
                if event in blocks[-1].events:
                    raise HmiError(f"{stripped} appears twice")
                code = blocks[-1].events[event] = []
            else:
                raise HmiError("wrong indentation (components 0, Attributes/Events 4, "
                               "attributes and event names 8, code 12 spaces)")
        except HmiError as error:
            raise HmiError(f"line {number}: {error}") from None
    if code is not None and blanks > 1:
        code += [b""] * (blanks - 1)
    return blocks


def text_to_page(text, header, schema, codec):
    """Build a page from its text. Raises HmiError naming the line that is wrong."""
    try:
        blocks = _split_blocks(text, codec)
    except UnicodeEncodeError as error:
        raise HmiError(f"{error.object[error.start]!r} does not exist in the project's "
                       f"text encoding ({codec})") from None
    components, names = [], set()
    for index, block in enumerate(blocks):
        line = block.line
        try:
            if (block.kind == PAGE_TYPE) != (index == 0):
                raise HmiError("a file must contain one Page, and it must come first")
            if block.kind not in schema.layouts:
                raise HmiError("the project has no component of this type to use as a model; "
                               "add one with the editor first")
            if index > 255:
                raise HmiError("a page cannot have more than 255 components")
            attrs = {"type": bytes([block.kind]), "id": bytes([index])}
            if "objname" not in block.attrs:
                attrs["objname"] = text_to_code(block.name, codec)
            for key, (value, line) in block.attrs.items():
                width = schema.widths.get((block.kind, key))
                if width is None or key in ("type", "id"):
                    raise HmiError(f"{key} is not an attribute that can be set here")
                attrs[key] = text_to_value(block.kind, key, value, width, codec)
            line = block.line
            for key, value in (_derived_ends(attrs) or {}).items():
                attrs.setdefault(key, value)

            name = attrs["objname"]
            if not 1 <= len(name) <= MAX_NAME_BYTES:
                raise HmiError(f"names must be 1 to {MAX_NAME_BYTES} characters long")
            if name in names:
                raise HmiError("this name is already used on the page")
            names.add(name)
            if "txt_maxl" in attrs and len(attrs["txt"]) > int.from_bytes(attrs["txt_maxl"], "little"):
                raise HmiError(f"txt is {len(attrs['txt'])} bytes long, more than txt_maxl allows")
            components.append(schema.complete(Component(attrs, block.events)))
        except UnicodeEncodeError as error:
            raise HmiError(f"line {line}: {error.object[error.start]!r} does not exist in the "
                           f"project's text encoding ({codec})") from None
        except (HmiError, KeyError) as error:
            raise HmiError(f"line {line}: {block.name}: {error}") from None
    if not components:
        raise HmiError("the file has no components")
    return Page(header, components)
