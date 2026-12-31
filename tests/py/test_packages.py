"""Offline tests for resolving the download catalog."""

import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self
from unittest.mock import Mock, patch

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    from packages import CATALOG, Archive, download, packages


class CatalogTests(unittest.TestCase):
    """Check the manifest independently of any installed toolchain."""

    def test_winpty_payloads(self: Self) -> None:
        items = list(packages('winpty'))
        self.assertEqual(len({name for name, *_ in items}), len(items))
        self.assertTrue(any(name.endswith('.cab') for name, *_ in items))
        for name, url, _, _ in items:
            self.assertIn(Path(name).suffix, {'.cab', '.msi'})
            if '.iso' in url:
                self.assertRegex(url, r'\.iso#bytes=\d+-\d+$')

    def test_crt_range(self: Self) -> None:
        url = 'https://example.org/disk#bytes=4-7'
        with (
            TemporaryDirectory() as temp,
            patch('urllib.request.urlopen') as request,
        ):
            dest = Path(temp) / 'crt.cab'
            response = request.return_value.__enter__.return_value
            response.read.side_effect = [b'MSCF', b'']
            for status, span in ((200, ''), (206, 'bytes 0-3/10')):
                response.status = status
                response.headers = {'Content-Range': span}
                with self.assertRaises(ValueError):
                    download(url, 'crt', dest, Mock())
            response.status = 206
            response.headers = {'Content-Range': 'bytes 4-7/10'}
            download(url, 'crt', dest, Mock())
            self.assertEqual(dest.read_bytes(), b'MSCF')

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
