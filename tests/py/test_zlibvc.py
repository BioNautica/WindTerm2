"""Regression tests for the zlib1.dll reproduction recipe."""

import os
import sys
import unittest
from pathlib import Path
from typing import Self
from unittest.mock import patch

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    import zlibvc
    from packages import ROOT


class ZlibvcRecipeTests(unittest.TestCase):
    """Guard the build inputs that make the binary byte-reproducible."""

    def test_units_match_project(self: Self) -> None:
        """Ensure the link order mirrors the vc14 zlibvc project.

        Returns:
            None.
        """
        project = ROOT / zlibvc.SOURCE / 'contrib/vstudio/vc14/zlibvc.vcxproj'
        text = project.read_text(errors='ignore')
        listed = [
            Path(part).name.lower()
            for part in [
                item.split('"')[1]
                for item in text.splitlines()
                if item.strip().startswith('<ClCompile Include=')
            ]
        ]
        self.assertEqual(len(zlibvc.UNITS), 20)
        self.assertEqual(sorted(name for _, name in zlibvc.UNITS), sorted(listed))
        stems = [Path(name).stem for _, name in zlibvc.UNITS]
        self.assertEqual(len(stems), len(set(stems)), 'duplicate object names')

    def test_units_paths_resolve(self: Self) -> None:
        """Ensure every listed source exists under the vendored submodule.

        Returns:
            None.
        """
        for folder, name in zlibvc.UNITS:
            source = ROOT / zlibvc.SOURCE / folder / name
            self.assertTrue(source.is_file(), str(source))

    def test_codegen_flags_are_pinned(self: Self) -> None:
        """Ensure the flags that decide the .text bytes stay unchanged.

        Returns:
            None.
        """
        for flag in ('/GL', '/O2', '/Ob1', '/GF', '/GS-', '/Gy', '/MD', '/TC'):
            self.assertIn(flag, zlibvc.CL_FLAGS)
        self.assertIn('ZLIB_WINAPI', zlibvc.CL_FLAGS)
        self.assertNotIn('/Oy-', zlibvc.CL_FLAGS)

    def test_link_recipe_matches_project(self: Self) -> None:
        """Ensure the linker consumes the project def, libs and PDB path.

        Returns:
            None.
        """
        self.assertEqual(len(zlibvc.IMPORT_LIBS), 12)
        module_def = ROOT / zlibvc.PROJECT / 'zlibvc.def'
        self.assertTrue(module_def.is_file())
        rc = (ROOT / zlibvc.PROJECT / 'zlib.rc').read_text(errors='ignore')
        self.assertIn('zlib data compression and ZIP file I/O library', rc)

    def test_pdb_target_keeps_reference_length(self: Self) -> None:
        """Ensure the padded PDB path matches the shipped layout length.

        Returns:
            None.
        """
        target = zlibvc.pdb_target(Path('W:/build/zlib'))
        self.assertEqual(len(str(target)), len(zlibvc.REFERENCE_PDB))
        self.assertEqual(target.name, 'zlib1.pdb')

    def test_pdb_target_rejects_deep_roots(self: Self) -> None:
        """Ensure an unmapped deep path fails before linking.

        Returns:
            None.
        """
        with self.assertRaises(SystemExit):
            zlibvc.pdb_target(ROOT / zlibvc.BUILD)

    def test_reference_honors_environment(self: Self) -> None:
        """Ensure ZLIB_REFERENCE overrides the unpacked release path.

        Returns:
            None.
        """
        with patch.dict(os.environ, {'ZLIB_REFERENCE': 'X:/somewhere/zlib1.dll'}):
            self.assertEqual(
                zlibvc.reference(), Path('X:/somewhere/zlib1.dll'),
            )

    def test_check_requires_rebuild(self: Self) -> None:
        """Ensure check fails with a clear message before any build.

        Returns:
            None.
        """

        class Recorder:
            """Collect log lines the same way Progress does."""

            def __init__(self: Self) -> None:
                """Initialize an empty log.

                Returns:
                    None.
                """
                self.messages: list[str] = []

            def log(self: Self, message: str, *args: object) -> None:
                """Store one message.

                Args:
                    message: Text to log.
                    args: Unused formatting extras.

                Returns:
                    None.
                """
                self.messages.append(message)

        progress = Recorder()
        with patch.object(Path, 'is_file', lambda self: False), \
                self.assertRaises(SystemExit) as caught:
            zlibvc.check(progress)  # type: ignore[arg-type]
        self.assertIn('make.cmd zlib', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
