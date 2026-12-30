"""Offline tests for resolving the download catalog."""

import sys
import unittest
from pathlib import Path
from typing import Self
from unittest.mock import patch

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    from packages import CATALOG, Archive, packages


class CatalogTests(unittest.TestCase):
    """Check the manifest independently of any installed toolchain."""

    def test_archive_fields(self: Self) -> None:
        """Expand package placeholders and keep installation paths separate.

        Returns:
            None.
        """
        record: Archive = {
            'name': 'fixture.zip',
            'version': '1.2',
            'url': 'https://example.org/{version}/{sha256}/{name}',
            'sha256': 'a' * 64,
            'folder': 'fixture',
        }
        with patch.dict(CATALOG, {'qt': [record]}):
            name, url, digest, folder = next(packages('qt'))
            self.assertEqual(name, 'fixture.zip')
            expected = f'https://example.org/1.2/{"a" * 64}/fixture.zip'
            self.assertEqual(url, expected)
            self.assertEqual(digest, 'a' * 64)
            self.assertEqual(folder, 'fixture')

    def test_reject_bad_records(self: Self) -> None:
        """Reject an invalid checksum or a destination outside the cache.

        Returns:
            None.
        """
        invalid: dict[str, str] = {
            'sha256': 'incomplete',
            'folder': '../other',
            'name': '../other.zip',
            'url': 'http://example.org/other.zip',
        }
        for field, value in invalid.items():
            with self.subTest(field=field), patch.dict(
                CATALOG['windows'][0],
                {field: value},
            ), self.assertRaises(ValueError):
                next(packages())
