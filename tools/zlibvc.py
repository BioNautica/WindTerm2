"""Rebuild the shipped zlib1.dll from the vendored zlib sources.

Recipe: vc14 zlibvc ReleaseWithoutAsm|x64, renamed from zlibwapi.dll.
"""

import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

import vdrive

if TYPE_CHECKING:
    from windows import Progress

SOURCE = Path('src/third_party/zlib')
PROJECT = SOURCE / 'contrib/vstudio/vc14'
BUILD = Path('build/zlib')
REFERENCE_PDB = (
    r'C:\Develop\Library\zlib-1.2.11\msvc_2019\ReleaseWithoutAsm\zlib1.pdb'
)
# The link input order of the original build.
UNITS: tuple[tuple[Path, str], ...] = (
    (Path(''), 'adler32.c'),
    (Path(''), 'compress.c'),
    (Path(''), 'crc32.c'),
    (Path(''), 'deflate.c'),
    (Path(''), 'gzclose.c'),
    (Path(''), 'gzlib.c'),
    (Path(''), 'gzread.c'),
    (Path(''), 'gzwrite.c'),
    (Path(''), 'infback.c'),
    (Path('contrib/masmx64'), 'inffas8664.c'),
    (Path(''), 'inffast.c'),
    (Path(''), 'inflate.c'),
    (Path(''), 'inftrees.c'),
    (Path('contrib/minizip'), 'ioapi.c'),
    (Path('contrib/minizip'), 'iowin32.c'),
    (Path(''), 'trees.c'),
    (Path(''), 'uncompr.c'),
    (Path('contrib/minizip'), 'unzip.c'),
    (Path('contrib/minizip'), 'zip.c'),
    (Path(''), 'zutil.c'),
)
CL_FLAGS: tuple[str, ...] = (
    '/c',
    '/Zi',
    '/nologo',
    '/W3',
    '/WX-',
    '/diagnostics:column',
    '/O2',
    '/Ob1',
    '/GL',
    '/GF',
    '/Gm-',
    '/MD',
    '/GS-',
    '/Gy',
    '/fp:precise',
    '/Zc:wchar_t',
    '/Zc:forScope',
    '/Zc:inline',
    '/external:W3',
    '/Gd',
    '/TC',
    '/FC',
    '/D',
    'WIN32',
    '/D',
    '_CRT_NONSTDC_NO_DEPRECATE',
    '/D',
    '_CRT_SECURE_NO_DEPRECATE',
    '/D',
    '_CRT_NONSTDC_NO_WARNINGS',
    '/D',
    'ZLIB_WINAPI',
    '/D',
    'WIN64',
    '/D',
    '_WINDLL',
)
IMPORT_LIBS: tuple[str, ...] = (
    'kernel32.lib',
    'user32.lib',
    'gdi32.lib',
    'winspool.lib',
    'comdlg32.lib',
    'advapi32.lib',
    'shell32.lib',
    'ole32.lib',
    'oleaut32.lib',
    'uuid.lib',
    'odbc32.lib',
    'odbccp32.lib',
)


def reference() -> Path:
    """Locate the shipped zlib1.dll used as the reproduction target.

    Returns:
        Path from ZLIB_REFERENCE or the unpacked WindTerm release.
    """
    return Path(os.environ.get(
        'ZLIB_REFERENCE',
        str(Path.home() / 'Desktop/New folder/WindTerm_2.7.0/zlib1.dll'),
    ))


def pdb_target(work: Path) -> Path:
    """Return a PDB path inside the work directory as long as the reference.

    The debug directory path is masked before comparison, but its length
    still decides the .rdata layout, so the link-time path must match the
    shipped binary's character count; a padded subdirectory absorbs the
    difference while the whole tree stays inside the build directory.

    Args:
        work: Drive-letter work directory that receives the PDB.

    Returns:
        A padded directory path inside work plus zlib1.pdb.

    Raises:
        SystemExit: Raised when the build runs without a drive mapping.
    """
    name = 'zlib1.pdb'
    padding = len(REFERENCE_PDB) - len(str(work)) - 2 - len(name)
    if padding < 1:
        raise SystemExit('zlib builds need the shared drive mapping.')
    return work / ('p' * padding) / name


def build(progress: 'Progress') -> None:
    """Compile, resource-compile and link the reproduction build.

    Args:
        progress: Command and log handler.

    Returns:
        None.
    """
    progress.log('Building zlib1.dll from src/third_party/zlib')
    root = vdrive.root()
    work = root / BUILD
    source = root / SOURCE
    project = root / PROJECT
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    objects: list[Path] = []
    for folder, name in UNITS:
        obj = work / (Path(name).stem + '.obj')
        progress.run(
            'cl.exe',
            f'/I{source}',
            f'/I{source / "contrib/masmx86"}',
            f'/Fd{work / "vc142.pdb"}',
            *CL_FLAGS,
            f'/Fo{obj}',
            str(source / folder / name),
            cwd=project,
        )
        objects.append(obj)
    resource = work / 'zlib.res'
    progress.run(
        'rc.exe',
        '/nologo',
        '/dNDEBUG',
        '/dWIN32',
        '/l',
        '0x40c',
        f'/fo{resource}',
        str(project / 'zlib.rc'),
        cwd=project,
    )
    pdb = pdb_target(work)
    pdb.parent.mkdir(parents=True)
    progress.run(
        'link.exe',
        '/NOLOGO',
        '/INCREMENTAL:NO',
        *IMPORT_LIBS,
        '/DEF:' + str(project / 'zlibvc.def'),
        '/MANIFEST:NO',
        '/DEBUG:FULL',
        '/PDB:' + str(pdb_target(work)),
        '/SUBSYSTEM:WINDOWS',
        '/LTCG:incremental',
        '/TLBID:1',
        '/DYNAMICBASE',
        '/NXCOMPAT',
        '/MACHINE:X64',
        '/DLL',
        '/OUT:' + str(work / 'zlib1.dll'),
        *map(str, objects),
        str(resource),
        cwd=project,
    )


def check(progress: 'Progress') -> None:
    """Compare the reproduction build with the shipped reference binary.

    Args:
        progress: Command and log handler.

    Returns:
        None.

    Raises:
        SystemExit: Raised on a masked difference or a missing input.
    """
    progress.log('Comparing the rebuilt zlib1.dll with the shipped one')
    import compare
    dll = vdrive.root() / BUILD / 'zlib1.dll'
    if not dll.is_file():
        raise SystemExit(f'Missing rebuild {dll}. Run .\\make.cmd zlib.')
    target = reference()
    if not target.is_file():
        raise SystemExit(f'Missing reference {target}. Set ZLIB_REFERENCE.')
    result = compare.compare(target, dll)
    if not result['masked_equal']:
        raise SystemExit(
            'zlib1.dll differs from the shipped binary in '
            f'{result["masked_differing"]} masked bytes: '
            f'{result["first_differences"]}',
        )
    progress.log(
        f'zlib1.dll is masked identical to {target} '
        f'({result["size_left"]} bytes).',
    )
