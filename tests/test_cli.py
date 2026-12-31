import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from hmi_patcher import cli
from hmi_patcher.hmi_file import HmiFile
from hmi_patcher.picture import picture_size, picture_source, read_png, write_png
from tests import sample


def run(*args):
    """Run a command and return (output, error message or None)."""
    output = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="\n")
    error = None
    with contextlib.redirect_stdout(output):
        try:
            cli.main([str(arg) for arg in args])
        except SystemExit as exit_:
            error = str(exit_.code)
    output.flush()
    return output.buffer.getvalue().decode(), error


class Project(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "screen.HMI"
        self.source.write_bytes(sample.build())
        self.folder = self.source.with_name("screen")
        self.resources = self.folder / "resources"
        self.output = self.source.with_name("new.HMI")
        self.assertIsNone(run("unpack", self.source, "--resources")[1])

    def file(self, number):
        return next((self.folder / "pages").glob(f"{number:03d}_*.txt"))

    def edit(self, number, old, new):
        path = self.file(number)
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_bytes(text.replace(old, new, 1).encode())

    def pack(self):
        output, error = run("pack", self.folder, "-o", self.output)
        self.assertIsNone(error)
        hmi = HmiFile(self.output.read_bytes())
        self.assertEqual(hmi.problems(), [])
        return hmi, output

    def pack_error(self):
        error = run("pack", self.folder, "-o", self.output)[1]
        self.assertIsNotNone(error)
        self.assertFalse(self.output.exists())
        return error


class Unpack(Project):
    def test_files(self):
        names = sorted(path.relative_to(self.folder).as_posix()
                       for path in self.folder.rglob("*") if path.is_file())
        self.assertEqual(names, [
            "Program.s.txt", "pages/000_boot.txt", "pages/001_main.txt", "pages/002_file1.txt",
            "project.json", "resources/font_0.zi", "resources/picture_0.png",
            "resources/picture_1.png", "resources/picture_2.png", "resources/picture_3.jpg"])
        self.assertEqual((self.resources / "picture_3.jpg").read_bytes(), sample.JPG)

    def test_page_text(self):
        text = self.file(0).read_text(encoding="utf-8")
        self.assertTrue(text.startswith("Page boot  // id 0\n    Attributes\n        vscope : 0\n"))
        self.assertIn("        bco    : 65535  // #FFFFFF\n", text)
        self.assertIn('        txt      : "newtxt"\n', text)
        self.assertIn("        val      : -5\n", text)
        self.assertNotIn("endx", text)
        self.assertIn("    Events\n        Timer Event\n            va1.val=va1.val+1\n\n"
                      "            if(va1.val==9)\n", text)
        self.assertIn(r'"say \"hi\"\\r"', self.file(2).read_text(encoding="utf-8"))
        self.assertIn('"确认"', self.file(1).read_text(encoding="utf-8"))

    def test_existing_folder_is_protected(self):
        self.edit(0, "newtxt", "edited")
        (self.resources / "picture_2.png").write_bytes(b"old edit")
        self.assertIn("--force", run("unpack", self.source)[1])
        self.assertIn("edited", self.file(0).read_text(encoding="utf-8"))
        # --force replaces everything, also pictures that would otherwise be packed again.
        self.assertIsNone(run("unpack", self.source, "--force")[1])
        self.pack()
        self.assertEqual(self.output.read_bytes(), self.source.read_bytes())

    def test_other_folders_are_not_touched(self):
        other = self.source.with_name("other")
        other.mkdir()
        (other / "notes.txt").write_text("mine")
        self.assertIn("not made by this tool", run("unpack", self.source, "-o", other, "--force")[1])


class Pack(Project):
    def test_unedited_project_is_identical(self):
        self.pack()
        self.assertEqual(self.output.read_bytes(), self.source.read_bytes())

    def test_crlf_and_bom_from_windows_editors_change_nothing(self):
        for path in [*(self.folder / "pages").glob("*.txt"), self.folder / "Program.s.txt"]:
            path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes().replace(b"\n", b"\r\n"))
        self.pack()
        self.assertEqual(self.output.read_bytes(), self.source.read_bytes())

    def test_attributes_and_code(self):
        self.edit(0, "bco    : 65535  // #FFFFFF", "bco    : #FF0000")
        self.edit(0, "x   : 99", "x   : -10")
        self.edit(0, "            printh 91\n", '            printh 91\n\n            t0.txt="é中"\n')
        hmi, output = self.pack()
        self.assertIn("Changed page 0 (boot)\n", output)
        page = hmi.pages()[0]
        self.assertEqual(page.components[0].attrs["bco"], sample.u16(0xF800))
        self.assertEqual(page.components[0].events["codesload"],
                         [b"printh 91", b"", 't0.txt="é中"'.encode(), b"init_wait=0"])
        self.assertEqual(page.components[3].attrs["x"], sample.u16(-10))
        self.assertEqual(page.components[3].attrs["endx"], sample.u16(-3))
        original = HmiFile(self.source.read_bytes())
        self.assertEqual([name for name in original.entries
                          if hmi.read(name) != original.read(name)], ["4.pa"])

    def test_program(self):
        path = self.folder / "Program.s.txt"
        path.write_bytes(b"int added=1\n" + path.read_bytes())
        self.assertEqual(self.pack()[0].read("Program.s"), b"int added=1\r\n"
                         + HmiFile(self.source.read_bytes()).read("Program.s"))

    def test_components_can_be_added_and_removed(self):
        path = self.file(0)
        blocks = path.read_text(encoding="utf-8").rstrip("\n").split("\n\n")
        variable = next(block for block in blocks if block.startswith("Variable va1"))
        copy = variable.replace("Variable va1", "Variable va2")
        path.write_bytes(("\n\n".join(blocks) + "\n\n" + copy + "\n").encode())
        components = self.pack()[0].pages()[0].components
        self.assertEqual([c.attrs["objname"] for c in components],
                         [b"boot", b"tm2", b"va1", b"p0", b"va2"])
        self.assertEqual([c.attrs["id"][0] for c in components], [0, 1, 2, 3, 4])

        self.edit(0, variable + "\n\n", "")
        hmi, output = self.pack()
        self.assertEqual([c.attrs["id"][0] for c in hmi.pages()[0].components], [0, 1, 2, 3])
        self.assertIn("the id of boot.p0 changed from 3 to 2", output)

    def test_pages_can_be_renamed_and_added(self):
        text = self.file(0).read_text(encoding="utf-8")
        (self.folder / "pages" / "003_mine.txt").write_bytes(
            text.replace("Page boot", "Page mine", 1).encode())
        self.edit(0, "Page boot", "Page start")
        hmi, output = self.pack()
        self.assertIn("Added page 3 (mine)", output)
        names = [hmi.read(name)[0x18:0x28].rstrip(b"\0") for name in hmi.listed("pa")]
        self.assertEqual(names, [b"start", b"main", b"file1", b"mine"])
        # The result must work as the start of the next round of edits.
        self.assertIsNone(run("unpack", self.output, "-o", self.source.with_name("again"))[1])

    def test_missing_picture_is_reported(self):
        self.edit(0, "pic    : 2", "pic    : 4")
        self.assertIn("boot.boot.pic uses picture 4, which does not exist", self.pack()[1])


class PackPictures(Project):
    def test_replacing(self):
        red, clear = bytes((255, 0, 0, 255)), bytes(4)
        (self.resources / "picture_2.png").write_bytes(write_png(272, 480, red * (272 * 480)))
        (self.resources / "picture_3.png").write_bytes(write_png(2, 1, red + clear))
        hmi, output = self.pack()
        self.assertIn("Changed picture 2\n", output)
        self.assertIn("Changed picture 3\n  warning: its size changed from 8x8 to 2x1", output)

        # The same bytes were accepted by the TJC editor.
        display = hmi.read("54.i")
        self.assertEqual(display[:24].hex(), "0a64010000000000180000001001e00100fc030000000000")
        self.assertEqual(display[24:], b"\x00\xf8" * (272 * 480))
        kind, png = picture_source(hmi.read("54.is"))
        self.assertEqual((kind, read_png(png)), ("png", (272, 480, red * (272 * 480))))
        kind, png = picture_source(hmi.read("0.is"))
        self.assertEqual((kind, read_png(png)), ("png", (2, 1, red + clear)))
        self.assertEqual(picture_size(hmi.read("0.i")), (2, 1))

    def test_mistakes(self):
        for name, message in (("picture_2.png", "not a PNG"), ("picture_3.jpg", "only PNG files"),
                              ("font_0.zi", "only pictures"),
                              ("picture_4.png", "does not belong to an existing picture")):
            path = self.resources / name
            before = path.read_bytes() if path.exists() else None
            path.write_bytes(b"wrong")
            self.assertIn(message, self.pack_error())
            path.unlink() if before is None else path.write_bytes(before)


class Mistakes(Project):
    def test_messages(self):
        path = self.file(0)
        text = path.read_text(encoding="utf-8")
        for old, new, message in (
                ("w      : 272", "w      : 99999", "does not fit in 2 byte(s)"),
                ("w      : 272", "w      : wide", "line 6: boot: cannot read the value of w"),
                ("        w      : 272\n", "", "w is missing"),
                ("w      : 272", "wat    : 272", "wat is not an attribute"),
                ("Variable va1", "Variable tm2", "already used"),
                ("Variable va1", "Variable a_very_long_name", "1 to 14"),
                ('"newtxt"', '"much too long"', "txt_maxl"),
                ('"newtxt"', "5", 'in "quotes"'),
                ("Timer Event", "Touch Press Event", "cannot have a Touch Press Event"),
                ("Timer tm2", "Tmier tm2", "expected a component"),
                ("Timer tm2", "Waveform tm2", "no component of this type"),
                ("            printh 91", "          printh 91", "wrong indentation"),
                ("Page boot", "Page main", "already called main")):
            with self.subTest(new):
                self.edit(0, old, new)
                self.assertIn(message, self.pack_error())
                path.write_bytes(text.encode())

    def test_missing_and_misnamed_pages(self):
        path = self.file(1)
        path.rename(path.with_name("main.txt"))
        self.assertIn("must start with the page number", self.pack_error())
        path.with_name("main.txt").unlink()
        self.assertIn("no text file for page 1", self.pack_error())

    def test_original_must_be_the_same_and_is_never_overwritten(self):
        before = self.source.read_bytes()
        self.assertIn("overwrite the original",
                      run("pack", self.folder, "-o", self.source)[1])
        self.assertEqual(self.source.read_bytes(), before)
        self.source.write_bytes(before + b"x")
        self.assertIn("not the file this text came from", self.pack_error())
        self.source.unlink()
        self.assertIn("--base", self.pack_error())

    def test_old_projects_are_refused(self):
        project = self.folder / "project.json"
        project.write_text(project.read_text().replace('"version": 2', '"version": 1'))
        self.assertIn("different version", self.pack_error())


class OtherCommands(Project):
    def test_patch(self):
        output, error = run("patch", self.source, "-o", self.output, "--set", "boot.va1.txt=a \\ b",
                            "--set", "0.p0.x=20", "--set", "main.main.bco=#00FF00")
        self.assertIsNone(error)
        hmi = HmiFile(self.output.read_bytes())
        self.assertEqual(hmi.problems(), [])
        boot, main, _ = hmi.pages()
        self.assertEqual(boot.components[2].attrs["txt"], b"a \\ b")
        self.assertEqual(boot.components[3].attrs["endx"], sample.u16(27))
        self.assertEqual(main.components[0].attrs["bco"], sample.u16(0x07E0))

    def test_patch_mistakes(self):
        for wrong in ("boot.nope.val=1", "nope.va1.val=1", "9.va1.val=1", "boot.va1.nope=1",
                      "boot.va1.val=abc", "boot.va1.txt=much too long", "nonsense"):
            with self.subTest(wrong):
                self.assertIsNotNone(
                    run("patch", self.source, "-o", self.output, "--set", wrong)[1])
                self.assertFalse(self.output.exists())

    def test_check(self):
        output, error = run("check", self.source)
        self.assertIsNone(error)
        self.assertIn("   0 boot               4 components\n", output)
        self.assertIn("All checksums are correct", output)
        data = bytearray(self.source.read_bytes())
        data[20] ^= 1
        self.source.write_bytes(data)
        self.assertIn("is damaged", run("check", self.source)[1])
        self.assertIn("not an HMI", run("check", self.folder / "project.json")[1])


if __name__ == "__main__":
    unittest.main()
