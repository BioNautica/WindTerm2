"""Regression tests for the shared build drive mapping."""

import sys
import unittest
import winreg
from pathlib import Path
from typing import Self
from unittest.mock import patch

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    import vdrive


class VdriveTests(unittest.TestCase):
    """Exercise the drive name label written for mapped drives."""

    def test_root_falls_back_without_mapping(self: Self) -> None:
        """Ensure the repository path is used until a drive is mounted.

        Returns:
            None.
        """
        with patch.object(vdrive, 'letter', None):
            self.assertEqual(vdrive.root(), vdrive.ROOT)

    def test_label_round_trip(self: Self) -> None:
        """Ensure labeling writes and removes only its own registry value.

        Returns:
            None.
        """
        key = vdrive.LABEL_KEY.format('Y')
        try:
            vdrive.label('Y')
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                self.assertEqual(
                    winreg.QueryValueEx(handle, 'DefaultLabel')[0],
                    vdrive.LABEL,
                )
        finally:
            vdrive.unlabel('Y')
        with self.assertRaises(FileNotFoundError):
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, key).Close()


if __name__ == '__main__':
    unittest.main()
