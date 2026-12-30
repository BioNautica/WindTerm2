"""Check per-file progress for clean and incremental Qt builds."""

import io
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self
from unittest.mock import patch

with patch.object(sys, 'path', sys.path.copy()):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools'))
    import qt
    import windows


class ProgressTests(unittest.TestCase):
    """Exercise build progress using a real subprocess and temporary files."""

    def test_counter_width_tracks_total(self: Self) -> None:
        """Right-align log and package counters when the estimate changes.

        Returns:
            None.
        """
        output = io.StringIO()
        with redirect_stdout(output):
            progress = windows.Progress(26)
            progress.step = 1
            progress.log('Preparing')
            progress.plan_compiles(7825)
            progress.log('Compiling')
            progress.item('Get', 'tools.zip', '', 0)
            progress.step = 7850
            progress.log('Done')
        self.assertEqual(
            output.getvalue().splitlines(),
            [
                '[ 2/26] Preparing',
                '[   2/7851] Compiling',
                '[   2/7851] Get: tools.zip',
                '[7851/7851] Done',
            ],
        )

    def test_counter_resizes_in_both_directions(self: Self) -> None:
        """Adjust padding when the total gains or loses digits.

        Returns:
            None.
        """
        with patch.object(windows, 'enable_vt', return_value=None):
            progress = windows.Progress(9)
        for total, expected in (
            (9, '2/9'),
            (10, ' 2/10'),
            (10000, '    2/10000'),
            (999, '  2/999'),
            (9, '2/9'),
        ):
            with self.subTest(total=total):
                progress.plan_compiles(total - 9)
                self.assertEqual(progress.counter(2), expected)

    def test_pending_objects(self: Self) -> None:
        """Deduct existing object files, including separate build modes.

        Returns:
            None.
        """
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'source/qtbase/src/corelib'
            source.mkdir(parents=True)
            (source / 'qfile.cpp').touch()
            (source / 'qfile.h').touch()
            (source / 'qdir.cpp').touch()
            work = root / 'build'
            self.assertEqual(qt.pending_files(work, root / 'source'), 4)
            module = work / 'qtbase/src/corelib'
            module.mkdir(parents=True)
            (module / 'Makefile').write_text('first: all\n')
            for mode in ('debug', 'release'):
                directory = module / '.obj' / mode
                directory.mkdir(parents=True)
                (directory / 'qfile.obj').touch()
                makefile = module / ('Makefile.' + mode.title())
                makefile.write_text(
                    f'.obj/{mode}/qfile.obj: qfile.cpp \\\n qfile.h\n'
                    f'.obj/{mode}/qdir.obj: qdir.cpp\n'
                )
            (work / 'unrelated.obj').touch()
            self.assertEqual(qt.pending_files(work, root / 'source'), 2)
            (module / 'Makefile').write_text('first: release\n')
            self.assertEqual(qt.pending_files(work, root / 'source'), 1)
            (module / 'qfile.h').touch()
            obj = module / '.obj/release/qfile.obj'
            os.utime(obj, (1, 1))
            self.assertEqual(qt.pending_files(work, root / 'source'), 2)

    def test_compile_lines(self: Self) -> None:
        """Count repeated compile units, excluding commands and diagnostics.

        Returns:
            None.
        """
        output = io.StringIO()
        with patch.object(windows, 'enable_vt', return_value=None):
            progress = windows.Progress(4, compile_files=6)
        self.assertEqual(progress.total, 10)
        progress.step = 1
        lines = (
            'file.cpp\nfile.cpp\ncl -c file.cpp\nfile.cpp(3): warning C1234\n'
            'moc generated.cpp\ncompiling[ssse3] image\\foo.c\nfoo.c\n'
            'bar.cc\nQtGuiDepends\nqt_pch.h\n'
            'copy foo.cpp dest.cpp\nlinking Qt5Gui.dll'
        )
        with redirect_stdout(output):
            progress.run(
                sys.executable,
                '-c',
                f'print({lines!r})',
                track_compiles=True,
            )
        self.assertEqual(progress.step, 7)
        self.assertEqual(progress.total, 10)
        self.assertIn('[ 2/10] file.cpp', output.getvalue())
        self.assertIn('[ 3/10] file.cpp', output.getvalue())

    def test_tools_and_examples(self: Self) -> None:
        """Count host tools once and skip example and test projects.

        Returns:
            None.
        """
        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'source/qtdeclarative'
            for part in ('tools', 'src', 'examples', 'tests'):
                (source / part).mkdir(parents=True)
                (source / part / 'unit.cpp').touch()
            work = root / 'build'
            self.assertEqual(qt.pending_files(work, source.parent), 3)
            (source / 'tools/another.cc').touch()
            self.assertEqual(qt.pending_files(work, source.parent), 4)

    def test_reconcile_estimate(self: Self) -> None:
        """Handle skipped files and unexpected rebuilds without early 100%.

        Returns:
            None.
        """
        for estimate in (0, 8):
            with (
                self.subTest(estimate=estimate),
                redirect_stdout(io.StringIO()),
            ):
                progress = windows.Progress(2, compile_files=estimate)
                progress.run(sys.executable, '-c', 'print("unrelated.cpp")')
                self.assertEqual(progress.step, 0)
                progress.run(
                    sys.executable,
                    '-c',
                    'print("file.cpp")',
                    track_compiles=True,
                )
                progress.plan_compiles(0)
                self.assertEqual((progress.step, progress.total), (1, 3))

    def test_failure(self: Self) -> None:
        """Keep unfinished work pending when compilation fails.

        Returns:
            None.
        """
        with redirect_stdout(io.StringIO()):
            progress = windows.Progress(1, compile_files=5)
            with self.assertRaises(subprocess.CalledProcessError):
                progress.run(
                    sys.executable,
                    '-c',
                    'print("one.cpp"); raise SystemExit(1)',
                    track_compiles=True,
                )
        self.assertEqual((progress.step, progress.total), (1, 6))

    def test_footer_advances_per_file(self: Self) -> None:
        """Show changing file counts even within a single percent.

        Returns:
            None.
        """
        output = io.StringIO()
        with patch.object(windows, 'enable_vt', return_value=None):
            progress = windows.Progress(2, compile_files=5000)
        progress.size = os.terminal_size((80, 24))
        with redirect_stdout(output):
            progress.footer(1)
            progress.step += 1
            progress.footer(1)
        self.assertIn(']    1/5002', output.getvalue())
        self.assertIn(']    2/5002', output.getvalue())
        self.assertNotIn('100.00%', output.getvalue())

    def test_interleaved_compiler_output(self: Self) -> None:
        """Recover a missing announcement without counting stale objects.

        Returns:
            None.
        """
        with TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / 'qtbase/src/.obj/release'
            output.mkdir(parents=True)
            (output / 'old.obj').touch()
            (output / 'rebuilt.obj').touch()
            os.utime(output / 'rebuilt.obj', (1, 1))
            previous: dict[Path, int] = qt.object_times(root)
            (output / 'rebuilt.obj').touch()
            (output / 'new.obj').touch()
            with redirect_stdout(io.StringIO()):
                progress = windows.Progress(2, compile_files=3)
                progress.run(
                    sys.executable,
                    '-c',
                    'print("rebuilt.cpp\\nWARNING: new.cpp")',
                    track_compiles=True,
                )
                self.assertEqual(progress.step, 1)
                qt.reconcile_files(root, previous, progress)
            self.assertEqual((progress.step, progress.total), (2, 4))
