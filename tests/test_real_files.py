"""Optional checks on real projects, which cannot be part of this repository.

Set HMI_PATCHER_TEST_FILES to one or more .HMI files, separated by ; on Windows and : elsewhere.
"""

import os
import tempfile
import unittest
from pathlib import Path

from hmi_patcher.hmi_file import ENTRY, HmiFile
from tests.test_cli import run

FILES = [Path(name) for name in os.environ.get("HMI_PATCHER_TEST_FILES", "").split(os.pathsep) if name]


@unittest.skipUnless(FILES, "HMI_PATCHER_TEST_FILES is not set")
class RealFiles(unittest.TestCase):
    def test_round_trip(self):
        for path in FILES:
            with self.subTest(path.name), tempfile.TemporaryDirectory() as folder:
                unpacked, output = Path(folder) / "screen", Path(folder) / "new.HMI"
                self.assertIsNone(run("unpack", path, "-o", unpacked, "--resources")[1])
                self.assertIsNone(run("pack", unpacked, "-o", output)[1])
                self.assertEqual(output.read_bytes(), path.read_bytes())

    def test_format_assumptions(self):
        for path in FILES:
            with self.subTest(path.name):
                hmi = HmiFile(path.read_bytes())
                self.assertEqual(hmi.problems(), [])
                for index in range(hmi.count):
                    name, _, _, deleted, _ = ENTRY.unpack_from(hmi.data, 4 + index * ENTRY.size)
                    self.assertEqual(bool(deleted), name[0] == 0)


if __name__ == "__main__":
    unittest.main()
