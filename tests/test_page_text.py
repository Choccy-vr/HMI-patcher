import unittest

from hmi_patcher.hmi_file import Component
from hmi_patcher.page_text import (code_to_text, page_to_text, string_to_text, text_to_code,
                                   text_to_page, text_to_string)


class Escapes(unittest.TestCase):
    SAMPLES = [b"", b'say "hi"\\r', b"\\xE4", b"a\r\n\t\0b", b"\xe4\xf6", "中⟦E4⟧ é".encode(),
               b"\xe4\xb8", bytes(range(256))]

    def test_every_byte_survives(self):
        for codec in ("utf-8", "latin-1", "gb2312"):
            for raw in self.SAMPLES:
                text = code_to_text(raw, codec)
                self.assertNotIn("\n", text)
                self.assertEqual(text_to_code(text, codec), raw, (codec, raw))
                self.assertEqual(text_to_string(string_to_text(raw, codec)[1:-1], codec), raw)

    def test_blank_code_lines_survive(self):
        class AnySchema:
            layouts, widths = {121: []}, {}

            @staticmethod
            def complete(component):
                return component

        for code in ([b""], [b"", b""], [b"a", b"", b""], [b"", b"a"], [b"  ", b"\ta", b" "]):
            page = type("Page", (), {})()
            page.components = [Component({"type": b"\x79", "id": b"\0", "objname": b"p"},
                                         {"codesload": code, "codesup": code})]
            text = page_to_text(page, "utf-8")
            result = text_to_page(text, b"", AnySchema, "utf-8")
            self.assertEqual(result.components, page.components, text)


if __name__ == "__main__":
    unittest.main()
