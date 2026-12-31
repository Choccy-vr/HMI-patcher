import unittest

from hmi_patcher.hmi_file import ENTRY, HmiError, HmiFile, crc_bytes, crc_words
from tests import sample


def deleted_names(hmi):
    entries = (ENTRY.unpack_from(hmi.data, 4 + index * ENTRY.size) for index in range(hmi.count))
    return [name for name, _, _, deleted, _ in entries if deleted]


class Checksums(unittest.TestCase):
    def test_known_values(self):
        # Component name hashes from compiled TFT files, documented by nextion-hmi.
        for name, value in ((b"page0", 0xAC967926), (b"xixr", 0xFF6DDC1F), (b"x1", 0x08C28C7B)):
            self.assertEqual(crc_bytes(name.ljust(14, b"\0")), value)

    def test_words_and_bytes_agree_on_the_algorithm(self):
        self.assertEqual(crc_words(b"\x12\0\0\0\x34\0\0\0"), crc_bytes(b"\x12\x34"))


class Files(unittest.TestCase):
    def setUp(self):
        self.hmi = HmiFile(sample.build())

    def test_sample_is_sound(self):
        self.assertEqual(self.hmi.problems(), [])
        self.assertEqual(self.hmi.codec, "utf-8")

    def test_ids_are_positions_in_the_manifest(self):
        self.assertEqual(self.hmi.listed("pa"), sample.PAGE_ENTRIES)
        self.assertEqual(self.hmi.listed("i"), sample.PICTURE_ENTRIES)
        self.assertEqual([page.components[0].attrs["objname"] for page in self.hmi.pages()],
                         [b"boot", b"main", b"file1"])

    def test_pages_are_rebuilt_exactly(self):
        for name, page in zip(self.hmi.listed("pa"), self.hmi.pages()):
            self.assertEqual(page.to_bytes(), self.hmi.read(name))

    def test_replacing_blanks_the_old_name(self):
        """The editor finds entries by name, so a deleted one must not keep its name."""
        for name in ("4.pa", "54.i", "Program.s", "4.pa"):
            self.hmi.replace(name, self.hmi.read(name) + b"")
        names = deleted_names(self.hmi)
        self.assertEqual(len(names), 5)
        self.assertTrue(all(name[0] == 0 for name in names))
        self.assertEqual(self.hmi.problems(), [])
        self.assertEqual(HmiFile(self.hmi.data).entries, self.hmi.entries)

    def test_adding_a_page(self):
        original = HmiFile(sample.build())
        self.hmi.add_page(self.hmi.read("1.pa"))
        self.assertEqual(self.hmi.listed("pa"), sample.PAGE_ENTRIES + ["2.pa"])
        self.assertEqual(self.hmi.listed("i"), original.listed("i"))
        self.assertEqual(self.hmi.problems(), [])

    def test_damage_is_found(self):
        def problems(position, value):
            data = bytearray(sample.build())
            data[position:position + len(value)] = value
            return " / ".join(HmiFile(data).problems())
        self.assertIn("directory checksum", problems(4 + 17, b"\x01"))
        self.assertIn("backup directory", problems(0x80000 + 4 + 25, b"\x99"))
        self.assertIn("4.pa checksum", problems(self.hmi.entries["4.pa"].offset + 100, b"\x99"))
        self.assertIn("main.HMI checksum", problems(self.hmi.entries["main.HMI"].offset + 60, b"!"))
        # Entry 0 is a deleted one.
        self.assertIn("more than one 4.pa", problems(4, b"4.pa\0"))

    def test_other_files_are_rejected(self):
        for data in (b"", b"not an HMI", bytes(0x100000)):
            with self.assertRaises(HmiError):
                HmiFile(data)


if __name__ == "__main__":
    unittest.main()
