"""Exercise Windows make bootstrapping in a temporary repository."""

import os
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self


@unittest.skipUnless(os.name == 'nt', 'Requires cmd.exe')
class MakeTests(unittest.TestCase):
    """Verify dependency installation before dispatch without a network."""

    root: Path
    requirements: Path

    def setUp(self: Self) -> None:
        """Prepare an offline package and a build script that imports it.

        Returns:
            None.
        """
        folder: TemporaryDirectory[str] = TemporaryDirectory(
            prefix='make tests ',
        )
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        source = Path(__file__).resolve().parents[2]
        shutil.copyfile(source / 'make.cmd', self.root / 'make.cmd')
        tools = self.root / 'tools'
        tools.mkdir()
        for script in (source / 'tools').glob('*.cmd'):
            shutil.copy(script, tools)
        (tools / 'windows.py').write_text(
            'import os, sys, dependency\n'
            'from pathlib import Path\n'
            'prefix = Path.cwd() / ".toolchain/.venv"\n'
            'assert Path(sys.prefix) == prefix\n'
            'assert Path(os.environ["VIRTUAL_ENV"]) == prefix\n'
            'assert Path(dependency.__file__).is_relative_to(prefix)\n'
            'Path("ran").write_text(sys.argv[1])\n'
            'sys.exit(int(sys.argv[2]))\n'
        )
        wheel = self.root / 'dependency-1.0-py3-none-any.whl'
        info = 'dependency-1.0.dist-info/'
        with zipfile.ZipFile(wheel, 'w') as archive:
            archive.writestr('dependency.py', 'VERSION = 1\n')
            archive.writestr(
                info + 'METADATA',
                'Metadata-Version: 2.1\nName: dependency\nVersion: 1.0\n',
            )
            archive.writestr(
                info + 'WHEEL',
                'Wheel-Version: 1.0\nRoot-Is-Purelib: true\n'
                'Tag: py3-none-any\n',
            )
            archive.writestr(info + 'RECORD', '')
        self.requirements = self.root / 'requirements.txt'
        self.requirements.write_text('--no-index\n./' + wheel.name + '\n')

    def invoke(self: Self, code: int) -> subprocess.CompletedProcess[str]:
        """Run make.cmd without an installed NMAKE.

        Args:
            code: Exit code for the test script.

        Returns:
            The completed command, including diagnostic output.
        """
        env: dict[str, str] = os.environ.copy()
        env['PATH'] = str(Path(sys.executable).parent) + ';' + env['PATH']
        return subprocess.run(
            ['cmd.exe', '/d', '/c', 'make.cmd', 'two words', str(code)],
            cwd=self.root,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )

    def test_bootstrap_and_dependency_failure(self: Self) -> None:
        """Check creation, reuse, argument forwarding and fail-fast behavior.

        Returns:
            None.
        """
        result: subprocess.CompletedProcess[str] = self.invoke(0)
        self.assertEqual(result.returncode, 0, result.stdout)
        ran = self.root / 'ran'
        self.assertEqual(ran.read_text(), 'two words')
        config = self.root / '.toolchain/.venv/pyvenv.cfg'
        created = config.stat().st_mtime_ns
        self.assertEqual(self.invoke(7).returncode, 7)
        self.assertEqual(config.stat().st_mtime_ns, created)
        ran.unlink()
        self.requirements.write_text('--no-index\nmissing-package==1\n')
        self.assertNotEqual(self.invoke(0).returncode, 0)
        self.assertFalse(ran.exists())

    def test_winpty_without_nmake(self: Self) -> None:
        """The portable build needs only the Python standard library."""
        (self.root / 'tools/windows.py').write_text(
            'import sys\nprint(sys.argv[1:])\n'
        )
        result = subprocess.run(
            ['cmd.exe', '/d', '/c', 'make.cmd', 'winpty', 'two words'],
            cwd=self.root, capture_output=True, text=True, check=True,
        )
        self.assertEqual(result.stdout.strip(), "['winpty', 'two words']")
        self.assertFalse((self.root / '.toolchain').exists())
