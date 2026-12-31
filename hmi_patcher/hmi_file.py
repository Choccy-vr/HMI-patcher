"""Read and write the binary TJC / Nextion .HMI project format.

An HMI file is a small file system:

    0x000000  directory: u32 count, count * 28-byte entries, u32 checksum
    0x080000  backup copy of the directory
    ...       file contents, in directory order

Each entry is (16s name, u32 offset, u32 size, u8 deleted, 3 unknown bytes). The
names that matter here are "<n>.pa" (a page), "Program.s" (startup code) and "main.HMI"
(the project manifest, which lists every page, picture and font).

The number in an entry name is internal. The id that code uses, as in "page 0" or
"p0.pic=2", is the position among the entries of that kind in the manifest.

The editor saves by marking the old entry deleted and appending a new one, and
HmiFile.replace() does the same. Deleting also clears the first byte of the name. That
matters: the editor finds entries by name and may otherwise use the deleted one.

The page layout and the checksum algorithms were worked out by Evan Severson in
https://github.com/eseverson/nextion-hmi (MIT License, Copyright (c) 2026 Evan
Severson); crc_bytes, crc_words and the checksum recipes below are ported from it.
"""

import struct
from dataclasses import dataclass, field

ENTRY = struct.Struct("<16sIIB3s")
COMPONENT_SPAN = struct.Struct("<III")
BACKUP_OFFSET = 0x80000
PAGE_HEADER_SIZE = 0x38
MANIFEST_HEADER_SIZE = 0x60
MANIFEST_REF_SIZE = 16
PAGE_TYPE = 121


class HmiError(Exception):
    """The HMI file or the edited text is not valid."""


# --- checksums ---------------------------------------------------------------

def _crc_tables():
    """The format's CRC advances 32 bits (polynomial 0x04C11DB7) for every value it reads.
    One table per byte of the running CRC does that in a single step."""
    def advance(crc):
        for _ in range(32):
            crc = (crc << 1) ^ (0x104C11DB7 if crc & 0x80000000 else 0)
        return crc
    return [[advance(byte << shift) for byte in range(256)] for shift in (0, 8, 16, 24)]


_TABLES = _crc_tables()


def _crc(values, crc):
    table0, table1, table2, table3 = _TABLES
    for value in values:
        crc ^= value
        crc = (table0[crc & 0xFF] ^ table1[crc >> 8 & 0xFF]
               ^ table2[crc >> 16 & 0xFF] ^ table3[crc >> 24])
    return crc


def crc_bytes(*chunks):
    """CRC over single bytes, used for pages and the manifest."""
    crc = 0xFFFFFFFF
    for chunk in chunks:
        crc = _crc(chunk, crc)
    return crc


def crc_words(data):
    """CRC over little-endian 32-bit words, used for the directory."""
    return _crc(struct.unpack(f"<{len(data) // 4}I", data), 0xFFFFFFFF)


def page_checksum(blob):
    return crc_bytes(blob[4:], blob[4:8], blob[0x0C:0x10], blob[0x14:0x16])


def manifest_checksum(blob):
    return crc_bytes(blob[4:], blob[0x10:0x14], blob[4:8], blob[0x0A:0x0B], blob[0x0E:0x0F])


def directory_checksum(directory):
    return crc_words(directory + b"ADEC")


def _seal(blob, checksum):
    return struct.pack("<I", checksum(blob)) + blob[4:]


# --- pages -------------------------------------------------------------------

@dataclass
class Component:
    attrs: dict                                  # name -> raw value bytes, in file order
    events: dict = field(default_factory=dict)   # name -> list of code lines (bytes)

    @property
    def type(self):
        return self.attrs["type"][0]


@dataclass
class Page:
    header: bytes
    components: list

    @classmethod
    def from_bytes(cls, blob):
        count = struct.unpack_from("<I", blob, 0x0C)[0]
        components = []
        for index in range(count):
            start, size, _ = COMPONENT_SPAN.unpack_from(
                blob, PAGE_HEADER_SIZE + index * COMPONENT_SPAN.size)
            start += PAGE_HEADER_SIZE
            components.append(_read_component(blob[start:start + size]))
        return cls(blob[:PAGE_HEADER_SIZE], components)

    def to_bytes(self):
        records = [_write_component(component) for component in self.components]
        spans, offset = [], len(records) * COMPONENT_SPAN.size
        for record in records:
            spans.append(COMPONENT_SPAN.pack(offset, len(record), 0))
            offset += len(record)
        header = bytearray(self.header)
        struct.pack_into("<I", header, 0x04, PAGE_HEADER_SIZE + offset)
        struct.pack_into("<I", header, 0x0C, len(records))
        struct.pack_into("<16s", header, 0x18, self.components[0].attrs["objname"])
        return _seal(bytes(header) + b"".join(spans + records), page_checksum)

    def new_header(self):
        """This page's header without its lock, password and page kind, for a new page."""
        header = bytearray(self.header)
        header[0x10:0x15] = bytes(5)
        header[0x17] = 0
        return bytes(header)


def _read_component(record):
    """A component is a list of length-prefixed chunks: "att-<n>" and n attributes, then
    "codes<event>-<n>" and n code lines for each event, then one empty chunk."""
    chunks, position = [], 0
    while position < len(record):
        size = struct.unpack_from("<I", record, position)[0]
        position += 4
        if position + size > len(record):
            raise HmiError("damaged component record")
        chunks.append(record[position:position + size])
        position += size
    if not chunks or chunks.pop() != b"":
        raise HmiError("component record has no end marker")

    component, index = Component({}), 0
    while index < len(chunks):
        section, _, count = chunks[index].rpartition(b"-")
        body = chunks[index + 1:index + 1 + int(count)]
        index += 1 + int(count)
        if section == b"att":
            for item in body:
                component.attrs[item[:16].rstrip(b"\0").decode("ascii")] = item[16:]
        else:
            component.events[section.decode("ascii")] = body
    return component


def _write_component(component):
    chunks = [b"att-%d" % len(component.attrs)]
    chunks += [name.encode("ascii").ljust(16, b"\0") + value
               for name, value in component.attrs.items()]
    for name, lines in component.events.items():
        chunks.append(b"%s-%d" % (name.encode("ascii"), len(lines)))
        chunks += lines
    chunks.append(b"")
    return b"".join(struct.pack("<I", len(chunk)) + chunk for chunk in chunks)


# --- the file ----------------------------------------------------------------

@dataclass
class Entry:
    name: str
    offset: int
    size: int


class HmiFile:
    def __init__(self, data):
        self.data = bytearray(data)
        self.count = struct.unpack_from("<I", data)[0] if len(data) >= 4 else 0
        if not self.count or len(data) < BACKUP_OFFSET + self._directory_size() + 4:
            raise HmiError("not an HMI file (or one from a very old editor)")
        self.entries = {}
        for index in range(self.count):
            name, offset, size, deleted, _ = ENTRY.unpack_from(data, 4 + index * ENTRY.size)
            if not deleted:
                self.entries[name.split(b"\0")[0].decode("latin-1")] = Entry(
                    name.split(b"\0")[0].decode("latin-1"), offset, size)
        if "main.HMI" not in self.entries:
            raise HmiError("not an HMI file: it has no main.HMI entry")

    def _directory_size(self):
        return 4 + self.count * ENTRY.size

    def read(self, name):
        entry = self.entries[name]
        return bytes(self.data[entry.offset:entry.offset + entry.size])

    def listed(self, kind=None):
        """Entry names from the manifest. With a kind such as "pa" (page), "i" (picture)
        or "zi" (font), the index of a name in the result is the id of that resource."""
        manifest = self.read("main.HMI")
        names = []
        for index in range(struct.unpack_from("<I", manifest, 0x1C)[0]):
            extension, name = (part.rstrip(b"\0").decode("latin-1") for part in struct.unpack_from(
                "<8s8s", manifest, MANIFEST_HEADER_SIZE + index * MANIFEST_REF_SIZE))
            if kind in (None, extension):
                names.append(name)
        return names

    def pages(self):
        """All pages, in the order of their ids."""
        result = []
        for number, name in enumerate(self.listed("pa")):
            try:
                result.append(Page.from_bytes(self.read(name)))
            except (HmiError, KeyError, ValueError, struct.error) as error:
                raise HmiError(f"page {number} ({name}): {error}") from error
        return result

    @property
    def codec(self):
        """Python codec for the project's text encoding setting."""
        return {2: "gb2312", 3: "latin-1"}.get(self.read("main.HMI")[0x0D], "utf-8")

    def replace(self, name, blob):
        """Store new contents for an entry, or add the entry if it does not exist."""
        for index in range(self.count):
            position = 4 + index * ENTRY.size
            raw, _, _, deleted, _ = ENTRY.unpack_from(self.data, position)
            if not deleted and raw.split(b"\0")[0] == name.encode("ascii"):
                self.data[position] = 0
                self.data[position + 24] = 1
        if self._directory_size() + ENTRY.size + 4 > BACKUP_OFFSET:
            raise HmiError("the HMI directory is full; save the project once in the editor")
        position, offset = self._directory_size(), len(self.data)
        ENTRY.pack_into(self.data, position, name.encode("ascii"), offset, len(blob), 0, bytes(3))
        self.data += blob
        self.count += 1
        self.entries[name] = Entry(name, offset, len(blob))

        struct.pack_into("<I", self.data, 0, self.count)
        size = self._directory_size()
        struct.pack_into("<I", self.data, size, directory_checksum(bytes(self.data[:size])))
        self.data[BACKUP_OFFSET:BACKUP_OFFSET + size + 4] = self.data[:size + 4]

    def add_page(self, blob):
        """Add a page after the existing ones and list it in the project manifest."""
        number = 0
        while f"{number}.pa" in self.entries:
            number += 1
        manifest = bytearray(self.read("main.HMI"))
        count = struct.unpack_from("<I", manifest, 0x1C)[0]
        struct.pack_into("<I", manifest, 0x1C, count + 1)
        end = MANIFEST_HEADER_SIZE + count * MANIFEST_REF_SIZE
        manifest[end:end] = struct.pack("<8s8s", b"pa", b"%d.pa" % number)
        self.replace(f"{number}.pa", blob)
        self.replace("main.HMI", _seal(bytes(manifest), manifest_checksum))

    def problems(self):
        """Check everything that is known to make the editor call a file damaged."""
        found = []
        size = self._directory_size()
        stored = struct.unpack_from("<I", self.data, size)[0]
        if stored != directory_checksum(bytes(self.data[:size])):
            found.append("directory checksum is wrong")
        if self.data[:size + 4] != self.data[BACKUP_OFFSET:BACKUP_OFFSET + size + 4]:
            found.append("backup directory differs from the main directory")
        names = [ENTRY.unpack_from(self.data, 4 + index * ENTRY.size)[0].split(b"\0")[0]
                 for index in range(self.count)]
        for name in sorted({name for name in names if name and names.count(name) > 1}):
            found.append(f"there is more than one {name.decode('latin-1')}, and the editor "
                         "may use the wrong one")
        for entry in self.entries.values():
            if entry.offset + entry.size > len(self.data):
                found.append(f"{entry.name} runs past the end of the file")

        manifest = self.read("main.HMI")
        if struct.unpack_from("<I", manifest)[0] != manifest_checksum(manifest):
            found.append("main.HMI checksum is wrong")
        listed = self.listed()
        found += [f"main.HMI lists {name}, which is missing"
                  for name in listed if name not in self.entries]
        for name in self.entries:
            if not name.endswith(".pa"):
                continue
            blob = self.read(name)
            if struct.unpack_from("<I", blob)[0] != page_checksum(blob):
                found.append(f"{name} checksum is wrong")
            if name not in listed:
                found.append(f"{name} is not listed in main.HMI")
        return found
