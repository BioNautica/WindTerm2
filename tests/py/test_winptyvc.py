"""Check the paths embedded by MSVC in winpty."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from zlib import crc32

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    import winptyvc


class WinptyTests(unittest.TestCase):
    def test_source_root(self) -> None:
        for drive in ('Q', 'W'):
            work = Path(drive + ':/build/winpty')
            source = winptyvc.source_root(work)
            self.assertTrue(source.is_relative_to(work))
            for name, length in [('winpty.pdb', 51), ('winpty-agent.pdb', 57)]:
                pdb = source / 'Release/x64' / name
                self.assertEqual(len(str(pdb)), length)
            self.assertEqual(crc32(str(source).lower().encode()), 0x6E34C1DF)
