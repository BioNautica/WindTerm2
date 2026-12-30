"""Configure the Windows x64 toolchain and VS Code."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Self, TypeAlias, TypedDict

import qt
import vdrive
import zlibvc
from packages import (
    PATHS,
    QT_VC,
    ROOT,
    SDK,
    TOOLS,
    VC,
    Package,
    install,
    packages,
)

MSVC_BIN = VC / 'bin/Hostx64/x64'
SDK_ROOT = TOOLS / 'sdk/c'
SDK_BIN = SDK_ROOT / 'bin' / SDK / 'x64'
CMAKE_BIN = TOOLS / PATHS['cmake']
NINJA_BIN = TOOLS / PATHS['ninja']
BIN_DIRS: list[Path] = [MSVC_BIN, SDK_BIN, CMAKE_BIN, NINJA_BIN]
INCLUDE_DIRS: list[Path] = [VC / 'include'] + [
    SDK_ROOT / 'Include' / SDK / name
    for name in ('ucrt', 'um', 'shared', 'winrt')
]
LIB_DIRS: list[Path] = [
    VC / 'lib/x64', SDK_ROOT / 'um/x64', SDK_ROOT / 'ucrt/x64',
]
RestoreMode: TypeAlias = Callable[[], int]
# MSVC prints a bare source name for each unit, including batch builds.
COMPILE_LINE: re.Pattern[str] = re.compile(
    r'(?:[\w.+-]+\.(?:c|cc|cpp|cxx|asm)|[\w.-]+_pch\.h|Qt\w+Depends)',
    re.IGNORECASE,
)


class IntelliSenseProfile(TypedDict):
    """Fields supplied for a portable VS Code C++ configuration."""

    name: str
    compilerPath: str
    windowsSdkVersion: str
    intelliSenseMode: str
    cStandard: str
    cppStandard: str
    includePath: list[str]
    defines: list[str]


class CppProperties(TypedDict):
    """Managed fields in c_cpp_properties.json."""

    version: int
    configurations: list[IntelliSenseProfile]


def enable_vt() -> RestoreMode | None:
    """Enable virtual terminal output when supported.

    Returns:
        A mode reset function, or None for a plain stream.
    """
    if not sys.stdout.isatty() or os.environ.get('TERM') == 'dumb':
        return None
    import ctypes
    import msvcrt

    handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdout.fileno()))
    kernel = ctypes.windll.kernel32
    mode = ctypes.c_ulong()
    if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        return None
    # ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING
    if kernel.SetConsoleMode(handle, mode.value | 0x0005):
        return lambda: kernel.SetConsoleMode(handle, mode.value)
    return None


class Progress:
    """Reserve the last console row for overall progress."""

    total: int
    step: int
    restore: RestoreMode | None
    last_update: float
    size: os.terminal_size | None
    active: bool
    pending: int
    compiled: int

    def __init__(self: Self, total: int, *, compile_files: int = 0) -> None:
        """Store the step count and prepare terminal output.

        Args:
            total: Number of package and job steps.
            compile_files: Estimated number of additional compilation steps.

        Returns:
            None.
        """
        self.total = total + compile_files
        self.pending = compile_files
        self.compiled = 0
        self.step = 0
        self.restore = enable_vt()
        self.last_update = 0
        self.size = None
        self.active = False

    def reset_margins(self: Self, row: int) -> None:
        """Clear the footer row and reset the scroll margins.

        Args:
            row: Terminal row used for the footer.

        Returns:
            None.
        """
        print(f'\0337\033[{row};1H\033[2K\033[r\0338', end='', flush=True)

    def layout(self: Self) -> os.terminal_size:
        """Reserve the last terminal row for the footer.

        Returns:
            The current terminal size.
        """
        size = os.get_terminal_size(sys.stdout.fileno())
        if self.size != size:
            if self.size:
                self.reset_margins(min(self.size.lines, size.lines))
            self.size = size
            # The prompt may occupy the last row.
            print(f'\n\033[A\0337\033[1;{size.lines - 1}r\0338', end='')
        return size

    def counter(self: Self, current: int) -> str:
        """Format a progress counter using the current total's width.

        Args:
            current: Step number to display.

        Returns:
            Right-aligned step number followed by the total.
        """
        return f'{current:{len(str(self.total))}d}/{self.total}'

    def footer(self: Self, fraction: float) -> None:
        """Draw the overall progress bar.

        Args:
            fraction: Completed part of the current step.

        Returns:
            None.
        """
        completed = self.step + fraction
        percent = 100 * completed / self.total
        if self.step < self.total:
            percent = min(percent, 99.99)
        label = f'Progress: [{percent:6.2f}%] {self.counter(int(completed))}'
        size = self.size
        if size is None:
            return
        width = size.columns - len(label) - 3
        if width > 0:
            if 'NO_COLOR' not in os.environ:
                label = f'\033[30;42m{label}\033[0m'
            bar = ('#' * int(width * completed / self.total)).ljust(width, '.')
            line = f'{label} [{bar}]'
        else:
            line = f'{percent:.2f}%'[:size.columns]
        output = f'\0337\033[{size.lines};1H\033[2K{line}\0338'
        print(output, end='', flush=True)

    def log(self: Self, message: str, fraction: float = 0) -> None:
        """Print one log line above the footer.

        Args:
            message: Text to print.
            fraction: Completed part of the current step.

        Returns:
            None.
        """
        if self.restore:
            self.layout()
            if self.active:
                print()
                self.active = False
        print(f'[{self.counter(self.step + 1)}] {message}', flush=True)
        if self.restore:
            self.footer(fraction)

    def item(
        self: Self,
        action: str,
        name: str,
        detail: str,
        fraction: float,
        *,
        done: bool = False,
    ) -> None:
        """Update one package line and redraw the footer.

        Args:
            action: Verb such as Get or Unpack.
            name: Package name.
            detail: Byte or file counter shown next to the name.
            fraction: Completed part of the current step.
            done: Whether the line is final.

        Returns:
            None.
        """
        prefix = f'[{self.counter(self.step + 1)}] {action}: '
        if not self.restore:
            if done or not detail:
                print(f'{prefix}{name} {detail}'.rstrip(), flush=True)
            return
        now = time.monotonic()
        if self.active and not done and now - self.last_update < 0.08:
            return
        self.last_update = now
        width = self.layout().columns - 1
        room = width - len(prefix) - len(detail) - 1
        if room < 12:
            prefix = ''
            room = max(0, width - len(detail) - 1)
        if len(name) > room:
            name = name[:room - 3] + '...' if room >= 4 else ''
        text = f'{prefix}{name} {detail}'.strip()
        print('\r\033[2K' + text[:width], end='\n' if done else '')
        self.active = not done
        self.footer(fraction)

    def close(self: Self) -> None:
        """Restore the terminal and keep the final progress line.

        Returns:
            None.
        """
        if not self.restore:
            return
        try:
            if self.active:
                print()
            if self.size:
                if self.step == self.total:
                    self.footer(0)
                self.reset_margins(self.size.lines)
        finally:
            self.restore()

    def plan_compiles(self: Self, remaining: int) -> None:
        """Reconcile the outstanding estimate with available build inputs.

        Args:
            remaining: Number of compilation units still expected.

        Returns:
            None.
        """
        self.total += remaining - self.pending
        self.pending = remaining

    def run(
        self: Self,
        *args: str | Path,
        cwd: str | Path = ROOT,
        track_compiles: bool = False,
    ) -> None:
        """Run a command and forward its output to the log.

        Args:
            args: Command and arguments.
            cwd: Working directory for the command.
            track_compiles: Count MSVC source announcements as separate steps.

        Returns:
            None.
        """
        with subprocess.Popen(
            args,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors='replace',
        ) as process:
            assert process.stdout is not None
            for line in process.stdout:
                if track_compiles and COMPILE_LINE.fullmatch(line.strip()):
                    if self.pending:
                        self.pending -= 1
                    else:
                        # Header changes can rebuild already existing objects.
                        self.total += 1
                    self.log(line.rstrip(), 1)
                    self.step += 1
                    self.compiled += 1
                elif line.strip():
                    self.log(line.rstrip())
            if process.wait():
                raise subprocess.CalledProcessError(process.returncode, args)


Job: TypeAlias = Callable[[Progress], None]


def require_toolchain() -> None:
    """Check that every toolchain component exists.

    Returns:
        None.
    """
    executables: list[Path] = [
        MSVC_BIN / 'cl.exe', MSVC_BIN / 'link.exe', MSVC_BIN / 'nmake.exe',
        MSVC_BIN / 'lib.exe', SDK_BIN / 'fxc.exe', SDK_BIN / 'mt.exe',
        SDK_BIN / 'rc.exe', CMAKE_BIN / 'cmake.exe', NINJA_BIN / 'ninja.exe',
    ]
    for path in INCLUDE_DIRS + LIB_DIRS + BIN_DIRS + executables:
        if not path.exists():
            raise ValueError(
                f'Missing {path}. Run .\\make.cmd toolchain first.'
            )


def activate(progress: Progress) -> None:
    """Put the portable toolchain on PATH, INCLUDE and LIB.

    Args:
        progress: Progress reporter used for log lines.

    Returns:
        None.
    """
    progress.log('Setting up MSVC x64 and Windows SDK ' + SDK)
    require_toolchain()
    for flag in (
        'CL', '_CL_', 'LINK', '_LINK_', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS',
        'MAKEFLAGS', 'MFLAGS',
    ):
        os.environ.pop(flag, None)
    os.environ.update(
        PATH=os.pathsep.join(map(str, BIN_DIRS + [os.environ['PATH']])),
        INCLUDE=os.pathsep.join(map(str, INCLUDE_DIRS)),
        LIB=os.pathsep.join(map(str, LIB_DIRS)),
        VCToolsInstallDir=str(VC) + '\\',
    )
    progress.run(MSVC_BIN / 'cl.exe')
    progress.run(CMAKE_BIN / 'cmake.exe', '--version')
    progress.run(NINJA_BIN / 'ninja.exe', '--version')


def activate_shell(progress: Progress) -> None:
    """Activate the toolchain and the built Qt prefix.

    Args:
        progress: Progress reporter used for log lines.

    Returns:
        None.
    """
    activate(progress)
    qt.require_sdk(ROOT / qt.PREFIX)
    qt.activate()
    progress.run(ROOT / qt.PREFIX / 'bin/qmake.exe', '-v')


def configure_vscode(progress: Progress) -> None:
    """Write the IntelliSense profile for the portable tools.

    Args:
        progress: Progress reporter used for log lines.

    Returns:
        None.
    """
    progress.log('Configuring VS Code C/C++ IntelliSense')
    folder = ROOT / '.vscode'
    folder.mkdir(exist_ok=True)
    file = folder / 'c_cpp_properties.json'

    def workspace(path: Path) -> str:
        """Return a path as a VS Code workspace variable.

        Args:
            path: Absolute path inside the repository.

        Returns:
            The path written with ${workspaceFolder}.
        """
        return '${workspaceFolder}/' + path.relative_to(ROOT).as_posix()

    defines: list[str] = [
        'UNICODE', '_UNICODE', 'NOMINMAX', '_WIN32_WINNT=0x0A00',
    ]
    prefix = ROOT / qt.PREFIX
    qt.require_sdk(prefix)
    qt_includes: list[Path] = [
        prefix / 'include', prefix / 'mkspecs/win32-msvc',
    ]
    defines.append('QT_NO_DEBUG')
    for name in qt.LIBRARIES:
        module = prefix / 'include' / ('Qt' + name)
        qt_includes.append(module)
        defines.append(f'QT_{name.upper()}_LIB')
        private = module / '5.15.2'
        if (private / module.name).is_dir():
            qt_includes.extend([private, private / module.name])
    profiles: list[IntelliSenseProfile] = []
    for name, vc in (('WindTerm2 Portable x64', VC),
                     ('Qt 5.15.2 Portable x64', QT_VC)):
        compiler = vc / 'bin/Hostx64/x64/cl.exe'
        if not compiler.is_file():
            raise ValueError(f'Missing {compiler}. Run .\\make.cmd setup.')
        paths: list[Path]
        if vc == QT_VC:
            paths = [
                ROOT / qt.SOURCE / module / 'src' for module in qt.MODULES
            ]
            paths.extend([
                TOOLS / PATHS['openssl'] / 'include',
                TOOLS / PATHS['vulkan'] / 'include',
            ])
        else:
            paths = [ROOT / 'src', ROOT / 'src/Utility']
        paths.extend([vc / 'include', *INCLUDE_DIRS[1:], *qt_includes])
        profiles.append({
            'name': name,
            'compilerPath': workspace(compiler),
            'windowsSdkVersion': SDK,
            'intelliSenseMode': 'windows-msvc-x64',
            'cStandard': 'c17',
            'cppStandard': 'c++17',
            'includePath': [workspace(path) for path in paths],
            'defines': defines,
        })
    properties: CppProperties = {
        'version': 4,
        'configurations': [],
    }
    if file.exists():
        try:
            properties = json.loads(file.read_text(encoding='utf-8-sig'))
        except json.JSONDecodeError:
            alternative = folder / 'windterm2-portable.json'
            properties['configurations'].extend(profiles)
            alternative.write_text(
                json.dumps(properties, indent=4),
                encoding='utf-8',
            )
            raise ValueError(
                f'Existing JSONC preserved. Merge {alternative} manually.'
            ) from None
        backup = file.with_suffix('.json.bak')
        if not backup.exists():
            shutil.copy2(file, backup)
    managed: set[str] = {profile['name'] for profile in profiles}
    others: list[IntelliSenseProfile] = [
        config for config in properties['configurations']
        if config['name'] not in managed
    ]
    properties['configurations'] = [*profiles, *others]
    file.write_text(json.dumps(properties, indent=4) + '\n', encoding='utf-8')
    extensions = folder / 'extensions.json'
    if not extensions.exists():
        extensions.write_text('{"recommendations": ["ms-vscode.cpptools"]}\n')
    for profile in profiles:
        progress.log('Configured: ' + profile['name'], 0.9)


def check_toolchain(progress: Progress) -> None:
    """Compile, link and run a C++17 check.

    Args:
        progress: Progress reporter used for log lines.

    Returns:
        None.
    """
    progress.log('Checking C++17, Windows headers and x64 linking')
    with TemporaryDirectory(prefix='windterm2-check-') as directory:
        build = Path(directory)
        (build / 'check.cpp').write_text(
            '#include <windows.h>\n#include <vector>\n'
            'static_assert(sizeof(void*) == 8);\n'
            'int main() {\n'
            '    std::vector<DWORD> ids{GetCurrentProcessId()};\n'
            '    return ids.front() == 0;\n'
            '}\n'
        )
        progress.run(
            MSVC_BIN / 'cl.exe',
            '/nologo',
            '/EHsc',
            '/std:c++17',
            '/MD',
            'check.cpp',
            cwd=build,
        )
        progress.run(build / 'check.exe', cwd=build)
    progress.log('Passed: compiled, linked and ran check.exe', 0.95)


def checkout(
    progress: Progress,
    repo: Path,
    paths: Sequence[str],
    *,
    recursive: bool = False,
) -> None:
    """Check out the pinned submodule paths of one repository.

    Args:
        progress: Progress reporter used for log lines.
        repo: Repository containing the submodules.
        paths: Submodule paths to check out.
        recursive: Whether nested submodules are included.

    Returns:
        None.
    """
    git: list[str] = [
        'git', '-c', 'core.autocrlf=false', '-c', 'core.longpaths=true',
        '-c', 'submodule.recurse=false', '-c', 'fetch.recurseSubmodules=false',
        'submodule',
    ]
    selection: list[str] = ['--recursive'] if recursive else []
    selection.extend(['--', *paths])
    progress.run(
        *git,
        'update',
        '--init',
        '--checkout',
        '--depth',
        '1',
        '--jobs',
        '6',
        *selection,
        cwd=repo,
    )
    status: list[str] = subprocess.check_output(
        [*git, 'status', *selection],
        cwd=repo,
        text=True,
    ).splitlines()
    for line in status:
        if not line.startswith(' '):
            raise ValueError(f'Submodule revision mismatch: {line}')
        progress.log(line.strip())
    if len(status) < len(paths):
        raise ValueError(f'Missing submodule in {repo}')


def checkout_qt(progress: Progress) -> None:
    """Check out the Qt supermodule and its five modules.

    Args:
        progress: Progress reporter used for log lines.

    Returns:
        None.
    """
    progress.log('Checking out Qt 5.15.2')
    checkout(progress, ROOT, [qt.SOURCE.as_posix()])
    checkout(progress, ROOT / qt.SOURCE, qt.MODULES)


def checkout_submodules(progress: Progress) -> None:
    """Check out every pinned dependency except Qt.

    Args:
        progress: Progress reporter used for log lines.

    Returns:
        None.
    """
    progress.log('Checking out pinned dependencies')
    entries = subprocess.check_output(
        ['git', 'ls-files', '--stage', '-z'],
        cwd=ROOT,
        encoding='utf-8',
    )
    paths: list[str] = [
        entry.split('\t', 1)[1] for entry in entries.split('\0')
        if entry.startswith('160000 ')
    ]
    paths.remove(qt.SOURCE.as_posix())
    if paths:
        checkout(progress, ROOT, paths, recursive=True)
    checkout_qt(progress)


def main() -> None:
    """Run the requested action.

    Returns:
        None.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        'action',
        choices=['toolchain', 'setup', 'vscode', 'check', 'shell', 'qt',
                 'submodules', 'zlib'],
        nargs='?',
        default='setup',
    )
    action = parser.parse_args().action
    if os.name != 'nt':
        raise SystemExit('Run this setup on Windows x64.')
    items: list[Package] = []
    if action in ('setup', 'toolchain'):
        items.extend(packages())
    if action in ('setup', 'toolchain', 'qt'):
        items += qt.BUILD_TOOLS
    if action == 'qt':
        require_toolchain()
    qt_jobs: list[Job] = [
        qt.check_tools, qt.build, qt.check, configure_vscode,
    ]
    actions: dict[str, list[Job]] = {
        'setup': [activate, check_toolchain, *qt_jobs,
                  zlibvc.build, zlibvc.check],
        'toolchain': [activate],
        'submodules': [checkout_submodules],
        'qt': [activate, *qt_jobs],
        'zlib': [activate, zlibvc.build, zlibvc.check],
        'check': [activate, check_toolchain, qt.check_tools, qt.check,
                  zlibvc.check],
        'vscode': [configure_vscode],
        'shell': [activate_shell],
    }
    jobs: list[Job] = actions[action]
    if action == 'vscode':
        require_toolchain()
    building = qt.build in jobs
    progress = Progress(len(items) + len(jobs) + int(building))
    try:
        vdrive.mount()
        if building:
            checkout_qt(progress)
            progress.plan_compiles(qt.pending_files(ROOT / qt.BUILD))
            progress.step += 1
            progress.log(f'Estimated compilation units: {progress.pending}')
        for item in items:
            install(item, progress)
            progress.step += 1
        for job in jobs:
            job(progress)
            progress.step += 1
    finally:
        vdrive.unmount()
        progress.close()
    print('Ready: WindTerm2 Windows x64 (100%)', flush=True)
    if action == 'shell':
        sys.exit(subprocess.call(['cmd.exe', '/D', '/K'], cwd=ROOT))


if __name__ == '__main__':
    try:
        main()
    except (
        OSError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile
    ) as error:
        raise SystemExit(f'Error: {error}') from None
