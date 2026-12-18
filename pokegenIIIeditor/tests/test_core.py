"""Unit tests for the project-independent helpers.

Run with:  python3 -m unittest discover -s tests -v
"""

import struct
import unittest
import zlib
from unittest import mock

from pokegenIIIeditor import bps, cparse, pngtool
from pokegenIIIeditor import deps
from pokegenIIIeditor.creators import _cstr, _wrap_text
from pokegenIIIeditor.encounters import _json_spans, _set_json_field


SAMPLE_TABLE = """\
const int gTable[] =
{
    [A] = 1,
    [B] = { 2, 3 },
    [C] = MACRO(4, 5),
};
"""


class CParseTests(unittest.TestCase):
    def test_find_table_and_entries(self):
        start, end = cparse.find_table(SAMPLE_TABLE, "gTable[]")
        entries = list(cparse.iter_table_entries(SAMPLE_TABLE[start:end]))
        self.assertEqual([e.key for e in entries], ["A", "B", "C"])
        self.assertEqual(entries[1].value, "{ 2, 3 }")

    def test_struct_fields(self):
        value = "{ .baseHP = 45, .types = { TYPE_GRASS, TYPE_POISON }, .noFlip = FALSE }"
        fields = cparse.parse_struct_fields(value)
        self.assertEqual(fields["baseHP"], "45")
        self.assertEqual(fields["types"], "{ TYPE_GRASS, TYPE_POISON }")
        new = cparse.set_struct_field(value, "baseHP", "60")
        self.assertIn(".baseHP = 60", new)
        self.assertIn(".noFlip = FALSE", new)

    def test_insert_before_close_adds_comma(self):
        text = "const int t[] = {\n    [A] = 1\n};"
        close = text.rindex("}")
        out = cparse.insert_before_close(text, close, "    [B] = 2,")
        self.assertIn("[A] = 1,", out)
        self.assertIn("[B] = 2,", out)

    def test_comments_and_strings_are_ignored(self):
        text = "const int t[] = {\n    [A] = '{', // } not a brace\n    [B] = 2,\n};"
        start, end = cparse.find_table(text, "t[]")
        entries = list(cparse.iter_table_entries(text[start:end]))
        self.assertEqual([e.key for e in entries], ["A", "B"])


def _chunk(typ, payload):
    return (struct.pack(">I", len(payload)) + typ + payload
            + struct.pack(">I", zlib.crc32(typ + payload) & 0xFFFFFFFF))


def _rgba_png(w, h, pixels):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for x in range(w):
            raw += bytes(pixels[y * w + x])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (pngtool.PNG_SIG + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(raw))) + _chunk(b"IEND", b""))


class PngTests(unittest.TestCase):
    def test_convert_rgba_to_indexed(self):
        cols = [(255, 0, 0, 255), (0, 255, 0, 255), (0, 0, 255, 255), (0, 0, 0, 0)]
        px = [cols[(x // 4 + y // 4) % 4] for y in range(16) for x in range(16)]
        converted, notes = pngtool.ensure_indexed(_rgba_png(16, 16, px), 16)
        info = pngtool.parse_png(converted)
        self.assertTrue(info.is_indexed)
        self.assertLessEqual(len(info.palette), 16)
        self.assertTrue(notes)
        w, h, out = pngtool.read_rgba(converted)
        self.assertEqual((w, h), (16, 16))
        self.assertEqual(out[0], (255, 0, 0, 255))
        # (x=12, y=0) -> (12//4 + 0//4) % 4 == 3 -> transparent colour
        self.assertEqual(out[12], (0, 0, 0, 0))
        self.assertEqual(out[-1], (0, 0, 255, 255))

    def test_too_many_colors(self):
        px = [(i, 0, 0, 255) for i in range(20)]
        img = _rgba_png(5, 4, px)
        with self.assertRaises(pngtool.PngError):
            pngtool.ensure_indexed(img, 16)


class DependencyTests(unittest.TestCase):
    def test_detect_apt(self):
        with mock.patch.object(deps.shutil, "which", side_effect=lambda n: "/usr/bin/apt" if n == "apt" else None):
            manager = deps.detect_package_manager()
        self.assertEqual(manager.id, "apt")

    def test_missing_dependencies_have_packages(self):
        with mock.patch.object(deps.shutil, "which", return_value=None), \
             mock.patch.object(deps, "_has_libpng", return_value=False), \
             mock.patch.object(deps, "find_emulator", return_value=None):
            rows = deps.check_dependencies(None)
        keys = {r.key for r in rows}
        self.assertIn("host_cc", keys)
        self.assertIn("emulator", keys)
        cc = next(r for r in rows if r.key == "host_cc")
        self.assertEqual(cc.package_list("apt"), ["build-essential"])
        report = deps.format_report(rows, deps.MANAGERS["apt"])
        self.assertIn("apt-get install", report)

    def test_install_command_is_built(self):
        fake = [deps.Dependency("host_cc", "cc", False,
                               packages={"apt": ["build-essential"]})]
        with mock.patch.object(deps, "check_dependencies", return_value=fake), \
             mock.patch.object(deps, "detect_package_manager",
                               return_value=deps.MANAGERS["apt"]), \
             mock.patch.object(deps, "_run", return_value=0) as run:
            self.assertEqual(deps.install_dependencies(None), 0)
        cmds = [c.args[0] for c in run.call_args_list]
        self.assertIn(["apt-get", "install", "-y", "build-essential"], cmds)


class BpsTests(unittest.TestCase):
    def test_roundtrip(self):
        src = bytes(range(256)) * 20
        tgt = bytearray(src)
        tgt[10:20] = b"hello worl"
        tgt[1000:1004] = b"ABCD"
        tgt += b"tail"
        patch = bps.encode(src, bytes(tgt), b"meta")
        self.assertEqual(bps.apply(src, patch), bytes(tgt))
        self.assertLess(len(patch), len(tgt))

    def test_wrong_source_is_rejected(self):
        patch = bps.encode(b"aaaa", b"bbbb")
        with self.assertRaises(bps.BpsError):
            bps.apply(b"cccc", patch)


class FormattingTests(unittest.TestCase):
    def test_json_spans_and_field_edit(self):
        text = '{\n  "a": [1, 2, 3],\n  "b": [\n    {"x": 1}\n  ]\n}\n'
        spans = _json_spans(text)
        self.assertIn(("a",), spans)
        self.assertIn(("b", 0, "x"), spans)
        s, e = spans[("b", 0, "x")]
        self.assertEqual(text[s:e], "1")
        self.assertEqual(_set_json_field('{ "x": 1 }', "x", 5), '{ "x": 5 }')

    def test_wrap_and_cstr(self):
        self.assertEqual(_wrap_text("hello wonderful world", 11), "hello\nwonderful\nworld")
        self.assertEqual(_cstr('a"b\\c\nd'), 'a\\"b\\\\c\\nd')


if __name__ == "__main__":
    unittest.main()
