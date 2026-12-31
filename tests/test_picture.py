import struct
import unittest
import zlib

from hmi_patcher.hmi_file import HmiError
from hmi_patcher.picture import make_picture, picture_source, read_png, write_png


class Png(unittest.TestCase):
    @staticmethod
    def png(width, height, depth, color, rows, extra=b"", interlaced=0):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + bytes(4)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
            ">IIBBBBB", width, height, depth, color, 0, 0, interlaced)) + extra
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))

    def test_color_types(self):
        def pixels(*args, **kwargs):
            return list(read_png(self.png(*args, **kwargs))[2])
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + bytes(4)
        self.assertEqual(pixels(2, 1, 8, 0, b"\0\x10\x20"),
                         [16, 16, 16, 255, 32, 32, 32, 255])
        self.assertEqual(pixels(3, 1, 1, 0, b"\0\xa0"),
                         [255] * 4 + [0, 0, 0, 255] + [255] * 4)
        self.assertEqual(pixels(1, 1, 8, 4, b"\0\x10\x80"), [16, 16, 16, 128])
        self.assertEqual(pixels(1, 1, 16, 2, b"\0\xff\xff\x00\x00\x80\x80"), [255, 0, 128, 255])
        self.assertEqual(pixels(2, 1, 8, 2, b"\0\1\2\3\4\5\6",
                                chunk(b"tRNS", b"\0\4\0\5\0\6")), [1, 2, 3, 255, 4, 5, 6, 0])
        self.assertEqual(pixels(2, 1, 4, 3, b"\0\x10", chunk(b"PLTE", b"\1\2\3\4\5\6")
                                + chunk(b"tRNS", b"\x07")), [4, 5, 6, 255, 1, 2, 3, 7])

    def test_filters(self):
        # The same row five times, once with each filter.
        row = [10, 20, 30, 255, 40, 60, 80, 255]
        left = row[:4] + [row[i] - row[i - 4] & 255 for i in range(4, 8)]
        average = [row[i] - ((row[i - 4] if i > 3 else 0) + row[i]) // 2 & 255 for i in range(8)]
        rows = bytes([0, *row, 1, *left, 2, *bytes(8), 3, *average, 4, *bytes(8)])
        self.assertEqual(read_png(self.png(2, 5, 8, 6, rows)), (2, 5, bytes(row * 5)))

    def test_bad_files(self):
        with self.assertRaisesRegex(HmiError, "interlac"):
            read_png(self.png(1, 1, 8, 0, b"\0\0", interlaced=1))
        with self.assertRaisesRegex(HmiError, "damaged"):
            read_png(self.png(1, 9, 8, 0, b"\0\0"))

    def test_transparent_pixels(self):
        display, source = make_picture(write_png(2, 1, bytes((255, 255, 255, 0, 0, 255, 0, 255))))
        self.assertEqual(display[24:], b"\x00\x00\xe0\x07")
        self.assertEqual(read_png(picture_source(source)[1])[2],
                         bytes((255, 255, 255, 0, 0, 255, 0, 255)))


if __name__ == "__main__":
    unittest.main()
