"""A small artificial HMI file, so that the tests need no vendor files.

It copies the traits of real projects that are easy to get wrong: entry numbers differ from
ids, deleted entries are left in the directory, and one picture is a JPG.
"""

import struct

from hmi_patcher.hmi_file import (BACKUP_OFFSET, ENTRY, Component, Page, directory_checksum,
                                  manifest_checksum)
from hmi_patcher.picture import make_picture, write_png

DATA_OFFSET = 0x100000
UTF_8 = 0x18
PAGE_ENTRIES = ["4.pa", "0.pa", "1.pa"]      # the ids are 0, 1 and 2
PICTURE_ENTRIES = ["7.i", "3.i", "54.i", "0.i"]
JPG = b"\xff\xd8 not really a picture \xff\xd9"


def u8(value):
    return bytes([value])


def u16(value):
    return struct.pack("<H", value & 0xFFFF)


def u32(value):
    return struct.pack("<I", value & 0xFFFFFFFF)


def _area(x, y, w, h):
    return {"x": u16(x), "y": u16(y), "w": u16(w), "h": u16(h),
            "endx": u16(x + w - 1), "endy": u16(y + h - 1)}


def _page(name, *components, picture=0xFFFF, load=()):
    first = Component(
        {"type": u8(121), "id": u8(0), "objname": name, "vscope": u8(0), **_area(0, 0, 272, 480),
         "sta": u8(2), "bco": u16(0xFFFF), "pic": u16(picture)},
        {"codesload": list(load), "codesdown": [], "codesup": []})
    page = Page(bytes(0x15) + b"\x55\x21" + bytes(0x21), [first, *components])
    # datainformationaddr, which is the same in every known file
    page.header = page.header[:8] + u32(0x38) + page.header[12:]
    for index, component in enumerate(page.components):
        component.attrs["id"] = u8(index)
    return page.to_bytes()


def _timer(name, code):
    return Component({"type": u8(51), "id": u8(0), "objname": name, "tim": u16(80), "en": u8(1)},
                     {"codestimer": code})


def _variable(name, text):
    return Component({"type": u8(52), "id": u8(0), "objname": name, "vscope": u8(0),
                      "sta": u8(0), "txt": text, "txt_maxl": u16(10), "val": u32(-5)})


def _picture(name, area, picture):
    return Component({"type": u8(112), "id": u8(0), "objname": name, **_area(*area),
                      "pic": u16(picture)}, {"codesdown": [], "codesup": []})


def _text(name, text):
    return Component({"type": u8(116), "id": u8(0), "objname": name, **_area(10, 20, 100, 30),
                      "pco": u16(0xF800), "font": u8(0), "txt": text, "txt_maxl": u16(40)},
                     {"codesdown": [b"page 0"], "codesup": []})


def _pictures():
    """The background is 272x480; the second picture is transparent; the last is a JPG."""
    entries = {}
    for name, (width, height, pixel) in zip(PICTURE_ENTRIES, [
            (8, 8, (1, 2, 3, 255)), (8, 4, (255, 255, 255, 100)), (272, 480, (0, 0, 64, 255)),
            (8, 8, (9, 9, 9, 255))]):
        display, source = make_picture(write_png(width, height, bytes(pixel) * (width * height)))
        entries[name], entries[name + "s"] = display, source
    display, source = entries["0.i"], entries["0.is"]
    entries["0.is"] = source[:16] + u32(len(JPG)) + bytes(4) + b"jpg" + JPG
    return entries


def _manifest():
    refs = ([("i", name) for name in PICTURE_ENTRIES] + [("zi", "2.zi")]
            + [("pa", name) for name in PAGE_ENTRIES])
    header = bytearray(0x60)
    struct.pack_into("<I", header, 0x04, 0x60)
    header[0x08:0x10] = bytes([1, 0x41, 0x21, 4, 1, UTF_8, 0x55, 0])
    struct.pack_into("<II", header, 0x18, 0x60, len(refs))
    blob = bytes(header) + b"".join(
        struct.pack("<8s8s", kind.encode(), name.encode()) for kind, name in refs)
    return u32(manifest_checksum(blob)) + blob[4:]


def build():
    entries = {
        "Program.s": "//全局变量\r\nint sys0=0\r\npage 0\r\n".encode(),
        "4.pa": _page(
            b"boot", _timer(b"tm2", [b"va1.val=va1.val+1", b"", b"if(va1.val==9)", b"{",
                                     b"  va1.val=0", b"}"]),
            _variable(b"va1", b"newtxt"), _picture(b"p0", (99, 60, 8, 4), 1),
            picture=2, load=[b"printh 91", b"init_wait=0"]),
        "0.pa": _page(b"main", _text(b"t0", "确认".encode()), _picture(b"p1", (0, 0, 8, 8), 0)),
        "1.pa": _page(b"file1", _text(b"t0", b'say "hi"\\r')),
        "2.zi": b"\x04\xff\x00\x0b font",
        "main.HMI": _manifest(),
        **_pictures(),
    }
    records, data, offset = [], b"", DATA_OFFSET
    for name, blob in [("", b"old"), *entries.items()]:
        # The editor clears only the first byte of a deleted entry's name.
        raw = name.encode() or b"\0.pa"
        records.append(ENTRY.pack(raw, offset, len(blob), not name, b"\1\2\3"))
        data += blob
        offset += len(blob)
    directory = u32(len(records)) + b"".join(records)
    directory += u32(directory_checksum(directory))
    result = bytearray(DATA_OFFSET)
    result[:len(directory)] = directory
    result[BACKUP_OFFSET:BACKUP_OFFSET + len(directory)] = directory
    return bytes(result) + data
