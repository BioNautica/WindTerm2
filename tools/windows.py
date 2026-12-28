"""Configure the Windows x64 toolchain and VS Code."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from packages import ROOT, SDK, TOOLS, VC, install, packages

MSVC_BIN = VC / 'bin/Hostx64/x64'
SDK_ROOT = TOOLS / 'sdk/c'
SDK_BIN = SDK_ROOT / 'bin' / SDK / 'x64'
CMAKE_BIN = TOOLS / 'cmake-3.29.8-windows-x86_64/bin'
NINJA_BIN = TOOLS / 'ninja'
BIN_DIRS = [MSVC_BIN, SDK_BIN, CMAKE_BIN, NINJA_BIN]
INCLUDE_DIRS = [VC / 'include'] + [
    SDK_ROOT / 'Include' / SDK / name
    for name in ('ucrt', 'um', 'shared', 'winrt')
]
LIB_DIRS = [VC / 'lib/x64', SDK_ROOT / 'um/x64', SDK_ROOT / 'ucrt/x64']


def enable_vt():
    """Enable virtual terminal output and return a mode reset function."""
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

    def __init__(self, total):
        self.total = total
        self.step = 0
        self.restore = enable_vt()
        self.last_update = 0
        self.size = None
        self.active = False

    def reset_margins(self, row):
        print(f'\0337\033[{row};1H\033[2K\033[r\0338', end='', flush=True)

    def layout(self):
        size = os.get_terminal_size(sys.stdout.fileno())
        if self.size != size:
            if self.size:
                self.reset_margins(min(self.size.lines, size.lines))
            self.size = size
            # The prompt may occupy the last row.
            print(f'\n\033[A\0337\033[1;{size.lines - 1}r\0338', end='')
        return size

    def footer(self, fraction):
        percent = int(100 * (self.step + fraction) / self.total)
        if self.step < self.total:
            percent = min(percent, 99)
        label = f'Progress: [{percent:3d}%]'
        width = self.size.columns - len(label) - 3
        if width > 0:
            if 'NO_COLOR' not in os.environ:
                label = f'\033[30;42m{label}\033[0m'
            bar = ('#' * (width * percent // 100)).ljust(width, '.')
            line = f'{label} [{bar}]'
        else:
            line = f'{percent}%'[:self.size.columns]
        output = f'\0337\033[{self.size.lines};1H\033[2K{line}\0338'
        print(output, end='', flush=True)

    def log(self, message, fraction=0):
        if self.restore:
            self.layout()
            if self.active:
                print()
                self.active = False
        print(f'[{self.step + 1:2d}/{self.total}] {message}', flush=True)
        if self.restore:
            self.footer(fraction)

    def item(self, action, name, detail, fraction, *, done=False):
        prefix = f'[{self.step + 1:2d}/{self.total}] {action}: '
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

    def close(self):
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

    def run(self, *args, cwd=ROOT):
        with subprocess.Popen(
            args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors='replace',
        ) as process:
            for line in process.stdout:
                if line.strip():
                    self.log(line.rstrip())
            if process.wait():
                raise subprocess.CalledProcessError(process.returncode, args)


def require_toolchain():
    executables = [
        MSVC_BIN / 'cl.exe', MSVC_BIN / 'link.exe', MSVC_BIN / 'nmake.exe',
        SDK_BIN / 'rc.exe', CMAKE_BIN / 'cmake.exe', NINJA_BIN / 'ninja.exe',
    ]
    for path in INCLUDE_DIRS + LIB_DIRS + BIN_DIRS + executables:
        if not path.exists():
            raise ValueError(
                f'Missing {path}. Run .\\make.cmd toolchain first.'
            )


def activate(progress):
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


def configure_vscode(progress):
    progress.log('Configuring VS Code C/C++ IntelliSense')
    folder = ROOT / '.vscode'
    folder.mkdir(exist_ok=True)
    file = folder / 'c_cpp_properties.json'

    def workspace(path):
        return '${workspaceFolder}/' + path.relative_to(ROOT).as_posix()

    includes = [ROOT / 'src', ROOT / 'src/Utility', *INCLUDE_DIRS]
    profile = {
        'name': 'WindTerm2 Portable x64',
        'compilerPath': workspace(MSVC_BIN / 'cl.exe'),
        'windowsSdkVersion': SDK,
        'intelliSenseMode': 'windows-msvc-x64',
        'cStandard': 'c17',
        'cppStandard': 'c++17',
        'includePath': [workspace(path) for path in includes],
        'defines': ['UNICODE', '_UNICODE', 'NOMINMAX', '_WIN32_WINNT=0x0A00'],
    }
    properties = {'version': 4, 'configurations': []}
    if file.exists():
        try:
            properties = json.loads(file.read_text(encoding='utf-8-sig'))
        except json.JSONDecodeError:
            alternative = folder / 'windterm2-portable.json'
            properties['configurations'].append(profile)
            alternative.write_text(
                json.dumps(properties, indent=4), encoding='utf-8'
            )
            raise ValueError(
                f'Existing JSONC preserved. Merge {alternative} manually.'
            ) from None
        backup = file.with_suffix('.json.bak')
        if not backup.exists():
            shutil.copy2(file, backup)
    others = [
        config for config in properties['configurations']
        if config['name'] != profile['name']
    ]
    properties['configurations'] = [profile, *others]
    file.write_text(json.dumps(properties, indent=4) + '\n', encoding='utf-8')
    extensions = folder / 'extensions.json'
    if not extensions.exists():
        extensions.write_text('{"recommendations": ["ms-vscode.cpptools"]}\n')
    progress.log('Configured: ' + profile['name'], 0.9)


def check_toolchain(progress):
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
            MSVC_BIN / 'cl.exe', '/nologo', '/EHsc', '/std:c++17', '/MD',
            'check.cpp', cwd=build,
        )
        progress.run(build / 'check.exe', cwd=build)
    progress.log('Passed: compiled, linked and ran check.exe', 0.95)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        'action', choices=['toolchain', 'setup', 'vscode', 'check', 'shell'],
        nargs='?', default='setup',
    )
    action = parser.parse_args().action
    if os.name != 'nt':
        raise SystemExit('Run this setup on Windows x64.')
    items = list(packages()) if action in ('setup', 'toolchain') else []
    jobs = {
        'setup': [activate, check_toolchain, configure_vscode],
        'toolchain': [activate],
        'check': [activate, check_toolchain],
        'vscode': [configure_vscode],
        'shell': [activate],
    }[action]
    if action == 'vscode':
        require_toolchain()
    progress = Progress(len(items) + len(jobs))
    try:
        for item in items:
            install(item, progress)
            progress.step += 1
        for job in jobs:
            job(progress)
            progress.step += 1
    finally:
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
