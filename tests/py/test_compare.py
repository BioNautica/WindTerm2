"""Check that PE metadata masking preserves ordinary file content."""

import struct
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self
from unittest.mock import patch

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    import compare


def image(key: int, padding: int = 0, signed: bool = False) -> bytearray:
    """Make a PE32+ fixture with a Rich header and one section.

    Args:
        key: Rich header XOR value.
        padding: Zero bytes after Rich.
        signed: Include a synthetic certificate table.

    Returns:
        The file bytes, including a small overlay.
    """
    data = bytearray(1024)
    data[:2] = b'MZ'
    pe = 160 + padding
    struct.pack_into('<I', data, 60, pe)
    for i, word in enumerate((0x536E6144, 0, 0, 0, 0x1057086, 4)):
        struct.pack_into('<I', data, 128 + i * 4, word ^ key)
    struct.pack_into('<4sI', data, 152, b'Rich', key)
    struct.pack_into('<4sHH', data, pe, b'PE\0\0', 0x8664, 1)
    struct.pack_into('<H', data, pe + 20, 240)
    opt = pe + 24
    struct.pack_into('<H', data, opt, 0x20B)
    struct.pack_into('<I', data, opt + 60, 512)
    struct.pack_into('<I', data, opt + 108, 16)
    struct.pack_into('<8sIIII', data, opt + 240, b'.text', 512, 4096, 512, 512)
    data[512:515] = b'ABC'
    if signed:
        struct.pack_into('<II', data, opt + 144, 1024, 16)
        data.extend(struct.pack('<IHH8s', 16, 0x200, 2, b'fixture'))
    return data + b'overlay'


def rtti_image(first: bytes, second: bytes) -> bytearray:
    """Build a fixture with two MSVC class type descriptors.

    Args:
        first: First class's anonymous namespace ID.
        second: Second class's anonymous namespace ID.

    Returns:
        PE bytes with a read-only vftable and writable type descriptors.
    """
    data = image(123)[:1024] + bytearray(512)
    struct.pack_into('<H', data, 166, 2)
    struct.pack_into('<Q', data, 208, 0x180000000)
    struct.pack_into('<8s', data, 424, b'.rdata')
    struct.pack_into('<8sIIII', data, 464, b'.data', 512, 8192, 512, 1024)
    for offset, value in ((1024, first), (1088, second)):
        struct.pack_into('<QQ', data, offset, 0x180001000, 0)
        name = b'.?AVTest@?A0x' + value + b'@@'
        struct.pack_into('<32s', data, offset + 16, name)
        # Each locator points to the type and a one-element base class array.
        pos = 608 + (offset - 1024) * 2
        rva = 4096 + pos - 512
        desc = 8192 + offset - 1024
        struct.pack_into('<Q', data, pos - 8, 0x180000000 + rva)
        fields: tuple[int, ...] = (1, 0, 0, desc, rva + 24, rva)
        struct.pack_into('<6I', data, pos, *fields)
        struct.pack_into('<4I', data, pos + 24, 0, 0, 1, rva + 40)
        struct.pack_into('<II', data, pos + 40, rva + 44, desc)
    return data


class CompareTests(unittest.TestCase):
    """Exercise the comparison API on temporary files."""

    def test_export_timestamp(self: Self) -> None:
        data = image(123)
        struct.pack_into('<II', data, 160 + 24 + 112, 4096 + 64, 40)
        struct.pack_into('<I', data, 580, 123)
        masked, _ = compare.mask_pe(data)
        self.assertEqual(masked[580:584], bytes(4))
        for i in (575, 579, 584, 615):
            altered = data.copy()
            altered[i] ^= 1
            self.assertNotEqual(masked, compare.mask_pe(altered)[0])

    def test_wide_header_paths(self: Self) -> None:
        def masked(path: str) -> bytearray:
            return compare.mask_paths((path + '\0').encode('utf-16le'))

        expected = masked(r'C:\one\src\shared\a.h')
        self.assertEqual(expected, masked(r'W:\two\src\shared\a.h'))
        self.assertNotEqual(expected, masked(r'C:\one\src\shared\b.h'))
        self.assertNotEqual(masked(r'C:\a\app.txt'), masked(r'W:\b\app.txt'))

    def test_rich_padding(self: Self) -> None:
        """Check variable Rich padding and preserve section offsets.

        Returns:
            None.
        """
        a, fields = compare.mask_pe(image(123))
        b, _ = compare.mask_pe(image(456, 16))
        self.assertIn('rich', fields)
        self.assertEqual(a, b)
        self.assertEqual(a[512:515], b'ABC')

    def test_signature_opt_in(self: Self) -> None:
        """Check opt-in certificate masking and retain unrelated changes.

        Returns:
            None.
        """
        with TemporaryDirectory() as folder:
            left = Path(folder) / 'left'
            right = Path(folder) / 'right'
            left.write_bytes(image(123))
            data = image(123, signed=True)
            right.write_bytes(data)
            self.assertFalse(compare.compare(left, right)['masked_equal'])
            result: compare.Comparison = compare.compare(
                left,
                right,
                ignore_signature=True,
            )
            self.assertTrue(result['masked_equal'])
            self.assertFalse(result['raw_equal'])
            for index in (70, 182, 512, 1024, -1):
                changed = data.copy()
                changed[index] ^= 1
                right.write_bytes(changed)
                result = compare.compare(left, right, ignore_signature=True)
                self.assertFalse(result['masked_equal'], index)

    def test_anonymous_rtti(self: Self) -> None:
        """Require an opt-in and preserve class names and ID relationships.

        Returns:
            None.
        """
        a = rtti_image(b'11223344', b'11223344')
        b = rtti_image(b'aabbccdd', b'aabbccdd')
        c = rtti_image(b'aabbccdd', b'12345678')
        self.assertNotEqual(compare.mask_pe(a)[0], compare.mask_pe(b)[0])
        expected, fields = compare.mask_pe(a, normalize_rtti=True)
        self.assertIn('anonymous-rtti', fields)
        self.assertEqual(expected, compare.mask_pe(b, normalize_rtti=True)[0])
        split, _ = compare.mask_pe(c, normalize_rtti=True)
        self.assertNotEqual(expected, split)
        for offset in (512, 1024, 1032, 1044, 1400):
            changed = b.copy()
            changed[offset] ^= 1
            masked, _ = compare.mask_pe(changed, normalize_rtti=True)
            self.assertNotEqual(expected, masked, offset)

    def test_unrelated_strings(self: Self) -> None:
        """Keep anonymous-looking strings outside valid RTTI unmodified.

        Returns:
            None.
        """
        data = rtti_image(b'11223344', b'11223344')
        for offset in (544, 1280):
            struct.pack_into('<32s', data, offset, b'.?AVTest@?A0x12345678@@')
        masked, _ = compare.mask_pe(data, normalize_rtti=True)
        self.assertEqual(masked[544:576], data[544:576])
        self.assertEqual(masked[1280:1312], data[1280:1312])

    def test_unreferenced_lookalike(self: Self) -> None:
        """Do not renumber a type-like string with no RTTI references.

        Returns:
            None.
        """
        data = rtti_image(b'11223344', b'11223344')
        struct.pack_into('<QQ', data, 1264, 0x180001100, 0)
        struct.pack_into('<32s', data, 1280, b'.?AVFake@?A0x12345678@@')
        masked, _ = compare.mask_pe(data, normalize_rtti=True)
        self.assertEqual(masked[1264:1312], data[1264:1312])

    def test_inconsistent_rtti_references(self: Self) -> None:
        """Leave IDs intact if the locator or base class link is broken.

        Returns:
            None.
        """
        for offset in (600, 608, 620, 624, 628, 648, 652):
            with self.subTest(offset=offset):
                data = rtti_image(b'11223344', b'55667788')
                data[offset] ^= 1
                masked, _ = compare.mask_pe(data, normalize_rtti=True)
                self.assertEqual(masked[1040:1072], data[1040:1072])
