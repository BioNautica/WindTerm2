"""Regression tests for the local Qt build configuration."""

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self
from unittest.mock import Mock, patch

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    import qt
    import windows
    from packages import QT_VC, ROOT, VC, Package


class QtBuildTests(unittest.TestCase):
    """Exercise the toolchain boundary and incremental build guard."""

    def test_compilers_stay_separate(self: Self) -> None:
        """Ensure the Qt and application toolsets install separately.

        Returns:
            None.
        """
        packages: list[Package] = [
            item for item in qt.BUILD_TOOLS if item[0].endswith('.vsix')
        ]
        self.assertEqual(len(packages), 5)
        self.assertNotEqual(QT_VC, VC)
        for name, url, digest, dest in packages:
            self.assertTrue(url.endswith(f'/{digest}/{name}'))
            self.assertIn(dest, QT_VC.parts)
            self.assertNotIn(dest, VC.parts)

    def test_reject_stale_config(self: Self) -> None:
        """Prevent reusing Makefiles made with obsolete Qt options.

        Returns:
            None.
        """
        with TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / qt.BUILD
            work.mkdir(parents=True)
            (work / 'Makefile').touch()
            (work / 'config.opt').write_text('-release\n-no-dbus\n')
            ssl = root / '.toolchain/qt-deps/openssl-OpenSSL_1_1_1g'
            header = ssl / 'include/openssl/opensslconf.h'
            header.parent.mkdir(parents=True)
            header.touch()
            with self.assertRaises(ValueError):
                qt.configure(root, Mock(spec=windows.Progress))

    def test_invalid_jobs_do_not_change_path(self: Self) -> None:
        """Reject an invalid job count before changing the build environment.

        Returns:
            None.
        """
        saved = os.environ.get('QT_JOBS')
        path = os.environ['PATH']
        try:
            os.environ['QT_JOBS'] = '0'
            with self.assertRaises(ValueError):
                qt.build(Mock(spec=windows.Progress))
            self.assertEqual(os.environ['PATH'], path)
        finally:
            if saved is None:
                os.environ.pop('QT_JOBS')
            else:
                os.environ['QT_JOBS'] = saved

    def test_missing_qt_component(self: Self) -> None:
        """Reject a partial install even when qmake exists.

        Returns:
            None.
        """
        with TemporaryDirectory() as folder:
            prefix = Path(folder)
            (prefix / 'bin').mkdir()
            (prefix / 'bin/qmake.exe').touch()
            with self.assertRaisesRegex(ValueError, 'Qt5Core.dll'):
                qt.require_sdk(prefix)

    def test_configured_intellisense(self: Self) -> None:
        """Generate both profiles twice in an isolated project.

        Returns:
            None.
        """
        temp: TemporaryDirectory[str] = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        prefix = root / qt.PREFIX
        for module in qt.LIBRARIES:
            folder = prefix / 'include' / ('Qt' + module)
            (folder / '5.15.2' / folder.name).mkdir(parents=True)
        config = root / '.vscode/c_cpp_properties.json'
        config.parent.mkdir()
        config.write_text('{"configurations":[{"name":"Local"}]}')
        vc = root / VC.relative_to(ROOT)
        qt_vc = root / QT_VC.relative_to(ROOT)
        for compiler in (vc, qt_vc):
            exe = compiler / 'bin/Hostx64/x64/cl.exe'
            exe.parent.mkdir(parents=True)
            exe.touch()
        sdk: list[Path] = [root / 'vc/include', root / 'sdk/include']
        with (
            patch.multiple(
                windows,
                ROOT=root,
                VC=vc,
                QT_VC=qt_vc,
                TOOLS=root / '.toolchain',
                INCLUDE_DIRS=sdk,
            ),
            patch.object(qt, 'require_sdk'),
        ):
            windows.configure_vscode(Mock())
            first = config.read_bytes()
            windows.configure_vscode(Mock())
        self.assertEqual(config.read_bytes(), first)
        profiles: list[windows.IntelliSenseProfile] = json.loads(first)[
            'configurations'
        ]
        self.assertIn({'name': 'Local'}, profiles)
        for name, compiler in (('WindTerm2 Portable x64', VC),
                               ('Qt 5.15.2 Portable x64', QT_VC)):
            selected: list[windows.IntelliSenseProfile] = [
                c for c in profiles if c['name'] == name
            ]
            self.assertEqual(len(selected), 1)
            profile = selected[0]
            binary = profile['compilerPath'].replace(
                '${workspaceFolder}',
                str(ROOT),
            )
            self.assertEqual(Path(binary), compiler / 'bin/Hostx64/x64/cl.exe')
            includes: set[Path] = {
                Path(path.replace('${workspaceFolder}', str(ROOT)))
                for path in profile['includePath']
            }
            for module in qt.LIBRARIES:
                folder = ROOT / qt.PREFIX / 'include' / ('Qt' + module)
                self.assertIn(folder, includes)
                self.assertIn(folder / '5.15.2' / folder.name, includes)
                self.assertIn(f'QT_{module.upper()}_LIB', profile['defines'])
