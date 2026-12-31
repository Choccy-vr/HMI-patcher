"""Make the two entries that hold a picture in an HMI file.

"<n>.is" is the picture as it was imported (PNG or JPG). "<n>.i" is a compressed copy for
the display, in a format that is not documented. Older editors stored plain RGB565 pixels
there. Current editors still accept that, and replace it with a compressed copy that they
make from the PNG. They do not do so when only the PNG changes.
"""

import struct
import zlib

from .hmi_file import HmiError

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}    # by PNG color type
HEADER = struct.Struct("<4s4xIHHI4x")


def read_png(data):
    """Return (width, height, pixels), with 4 bytes (RGBA) per pixel."""
    if not data.startswith(PNG_MAGIC):
        raise HmiError("this is not a PNG file")
    try:
        return _read_png(data)
    except (struct.error, zlib.error, IndexError, KeyError, ValueError, TypeError):
        raise HmiError("the PNG file is damaged") from None


def _read_png(data):
    position, packed, palette, transparent = len(PNG_MAGIC), b"", b"", None
    while position < len(data):
        size, kind = struct.unpack_from(">I4s", data, position)
        chunk = data[position + 8:position + 8 + size]
        position += 12 + size
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlaced = struct.unpack(">IIBBBBB", chunk)
        elif kind == b"PLTE":
            palette = chunk
        elif kind == b"tRNS":
            transparent = chunk
        elif kind == b"IDAT":
            packed += chunk
    if interlaced:
        raise HmiError("interlaced PNG files are not supported; save it without interlacing")

    channels = CHANNELS[color]
    line_size = (width * channels * depth + 7) // 8
    step = max(1, channels * depth // 8)
    raw = zlib.decompress(packed)
    if len(raw) < height * (line_size + 1):
        raise ValueError
    pixels, previous = bytearray(), bytes(line_size)
    for start in range(0, height * (line_size + 1), line_size + 1):
        line = bytearray(raw[start + 1:start + 1 + line_size])
        _unfilter(raw[start], line, previous, step)
        previous = line
        pixels += _to_rgba(_samples(line, depth, width * channels), depth, color, palette,
                           transparent)
    return width, height, bytes(pixels)


def _unfilter(method, line, previous, step):
    if method == 0:
        return
    for i in range(len(line)):
        left = line[i - step] if i >= step else 0
        up = previous[i]
        if method == 1:
            value = left
        elif method == 2:
            value = up
        elif method == 3:
            value = (left + up) // 2
        elif method == 4:
            corner = previous[i - step] if i >= step else 0
            guess = left + up - corner
            value = min((abs(guess - left), 0, left), (abs(guess - up), 1, up),
                        (abs(guess - corner), 2, corner))[2]
        else:
            raise ValueError
        line[i] = (line[i] + value) & 0xFF


def _samples(line, depth, count):
    if depth == 8:
        return line
    if depth == 16:
        return struct.unpack(f">{count}H", line)
    mask, per_byte = (1 << depth) - 1, 8 // depth
    return [line[i // per_byte] >> (8 - depth * (i % per_byte + 1)) & mask for i in range(count)]


def _to_rgba(samples, depth, color, palette, transparent):
    if color == 6 and depth == 8:
        return samples
    if color == 3:
        alpha = (transparent or b"").ljust(256, b"\xff")
        table = [palette[3 * i:3 * i + 3] + alpha[i:i + 1] for i in range(len(palette) // 3)]
        return b"".join([table[sample] for sample in samples])
    channels, top = CHANNELS[color], (1 << depth) - 1
    colors = channels - (color in (4, 6))
    # One color can be marked transparent in formats that have no alpha channel.
    hidden = struct.unpack(f">{colors}H", transparent) if transparent else None
    result = bytearray()
    for start in range(0, len(samples), channels):
        pixel = tuple(samples[start:start + colors])
        if color in (4, 6):
            alpha = samples[start + colors] * 255 // top
        else:
            alpha = 0 if pixel == hidden else 255
        values = [value * 255 // top for value in pixel]
        result += bytes(values * (3 // colors) + [alpha])
    return result


def write_png(width, height, pixels):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    line = width * 4
    rows = b"".join(b"\0" + pixels[start:start + line] for start in range(0, len(pixels), line))
    return (PNG_MAGIC + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def picture_size(display_entry):
    return struct.unpack_from("<HH", display_entry, 12)


def picture_source(source_entry):
    """Return (file extension, file contents) of the picture as it was imported."""
    start = struct.unpack_from("<I", source_entry, 8)[0]
    kind = source_entry[start - 3:start].decode("ascii", "replace")
    return kind if kind.isalnum() else "bin", source_entry[start:]


def make_picture(data):
    """Return the contents of the "<n>.i" and "<n>.is" entries for a PNG file."""
    width, height, pixels = read_png(data)
    if width > 0xFFFF or height > 0xFFFF:
        raise HmiError("the picture is too large")
    values = [(red * alpha // 255 >> 3) << 11 | (green * alpha // 255 >> 2) << 5
              | blue * alpha // 255 >> 3
              for red, green, blue, alpha in struct.iter_unpack("4B", pixels)]
    raw = struct.pack(f"<{len(values)}H", *values)
    # The editor itself stores every imported PNG as 8-bit RGBA, so do the same.
    png = write_png(width, height, pixels)
    return (HEADER.pack(b"\x0a\x64\x01\x00", 24, width, height, len(raw)) + raw,
            HEADER.pack(b"\x0a\x64\x01\x01", 27, width, height, len(png)) + b"png" + png)
