"""Build winpty 0.4.3 for x64 with MSVC v140."""

import ast
import hashlib
import os
import shutil
import string
import subprocess
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from zlib import crc32

import compare
import vdrive
from packages import ROOT, TOOLS, activate_msvc, fetch, packages

if TYPE_CHECKING:
    from windows import Progress

BUILD = Path('build/winpty')
SOURCE = ROOT / 'src/third_party/winpty'
TOOLCHAIN = TOOLS / 'winpty'
OUTPUTS = ('winpty.dll', 'winpty-agent.exe')


def prepare(progress: 'Progress') -> None:
    """Extract the compiler, CRT and SDK from the pinned cabinets."""
    items = list(packages('winpty'))
    marker = TOOLCHAIN / '.digest'
    digest = hashlib.sha256(''.join(i[2] for i in items).encode()).hexdigest()
    if marker.is_file() and marker.read_text() == digest:
        return
    TOOLCHAIN.mkdir(parents=True, exist_ok=True)
    tables = []
    with TemporaryDirectory(dir=TOOLCHAIN) as temp:
        for item in items:
            archive = fetch(item, progress)
            if archive.suffix == '.msi':
                tables.append(archive)
            else:
                subprocess.run(
                    ['expand.exe', archive, '-F:*', temp], cwd=TOOLCHAIN,
                    stdout=subprocess.DEVNULL, check=True,
                )
        progress.run(
            'powershell.exe', '-NoProfile', '-NonInteractive', '-File',
            Path(__file__).with_name('winpty-cabs.ps1'), temp, *tables,
            cwd=TOOLCHAIN,
        )
    marker.write_text(digest)


def source_root(work: Path) -> Path:
    """Match the PDB path length and the CRC used in anonymous symbols."""
    prefix = (str(work).lower() + '\\').encode('ascii')
    alphabet = (string.ascii_lowercase + string.digits).encode()
    # MSVC's symbol order determines the incremental linker's jump table.
    target = 0x6E34C1DF
    delta = target ^ crc32(prefix + b'00000000\\src')
    # Join three- and five-character CRC deltas over the same zero padding.
    heads = {
        crc32(prefix + head + b'00000\\src'): head
        for head in map(bytes, product(alphabet, repeat=3))
    }
    for tail in map(bytes, product(alphabet, repeat=5)):
        head = heads.get(crc32(prefix + b'000' + tail + b'\\src') ^ delta)
        if head:
            return work / (head + tail).decode() / 'src'
    raise ValueError('No matching winpty build path')


def build(progress: 'Progress') -> None:
    """Compile and link the sources in winpty.gyp order."""
    work = vdrive.root() / BUILD
    vc, sdk = TOOLCHAIN / 'vc', TOOLCHAIN / 'sdk'
    includes = [vc / 'include'] + [
        sdk / 'include' / d for d in ('ucrt', 'um', 'shared', 'winrt')
    ]
    activate_msvc(vc, [vc / 'bin', sdk / 'bin'], includes,
                  [vc / 'lib', sdk / 'lib'])
    src = source_root(work)
    if src.exists():
        shutil.rmtree(src)
    shutil.copytree(SOURCE / 'src', src)
    shutil.copyfile(SOURCE / 'VERSION.txt', src.parent / 'VERSION.txt')
    commit = subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'], cwd=SOURCE, text=True,
    ).strip()
    progress.run('cmd.exe', '/d', '/c', 'UpdateGenVersion.bat', commit,
                 cwd=src / 'shared')
    config = ast.literal_eval((src / 'winpty.gyp').read_text())
    targets = {t['target_name']: t for t in config['targets']}
    for output in OUTPUTS:
        name = Path(output).stem
        target = targets[name]
        obj = Path('Release/x64/obj') / name
        (src / obj).mkdir(parents=True)
        files = [Path(f) for f in target['sources'] if f.endswith('.cc')]
        defines = config['target_defaults']['defines'] + target['defines']
        dll = target['type'] == 'shared_library'
        if dll:
            defines.append('_WINDLL')
        progress.run(
            vc / 'bin/cl.exe', '/c', '/Igen', '/Iinclude', '/Zi', '/nologo',
            '/W1', '/O2', *('/D' + d for d in defines),
            '/Gm-', '/EHsc', '/MT', '/GS',
            '/fp:precise', '/Zc:wchar_t', '/Zc:forScope', '/Zc:inline',
            f'/Fo{obj}\\', f'/Fd{obj}/vc140.pdb', '/Gd', '/TP',
            *files, cwd=src,
        )
        binary = src / 'Release/x64' / output
        libraries = [lib.removeprefix('-l') + '.lib'
                     for lib in target['libraries']]
        objects = [obj / f.with_suffix('.obj').name for f in files]
        progress.run(
            vc / 'bin/link.exe', '/NOLOGO', f'/OUT:{binary}', *libraries,
            '/MANIFEST:EMBED', '/DEBUG', '/SUBSYSTEM:CONSOLE',
            '/TLBID:1', '/DYNAMICBASE', '/NXCOMPAT', '/MACHINE:X64',
            *(['/DLL'] if dll else []), *objects, cwd=src,
        )
        shutil.copyfile(binary, work / output)


def check(progress: 'Progress') -> None:
    """Compare both files with the unpacked WindTerm release."""
    reference = Path(os.environ.get(
        'WINPTY_REFERENCE', Path.home() / 'Desktop/New folder/WindTerm_2.7.0',
    ))
    for name in OUTPUTS:
        binary = vdrive.root() / BUILD / name
        result = compare.compare(reference / name, binary)
        if not result['masked_equal']:
            count = result['masked_differing']
            raise SystemExit(f'{name}: {count} differing bytes after masking')
        progress.log(f'{name}: masked identical ({result["size_left"]} bytes)')
