"""Windows x64 toolchain packages."""

import json
import os
import re
import urllib.request
import zipfile
from collections.abc import Iterator
from hashlib import file_digest
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeAlias, TypedDict

if TYPE_CHECKING:
    from windows import Progress

Package: TypeAlias = tuple[str, str, str, str]


class Archive(TypedDict):
    """A pinned archive in packages.json."""

    name: str
    version: str
    url: str
    sha256: str
    folder: str


class Catalog(TypedDict):
    """Tool locations and downloads grouped by build target."""

    paths: dict[str, str]
    windows: list[Archive]
    qt: list[Archive]
    winpty: list[Archive]


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / '.toolchain'
CATALOG: Catalog = json.loads(Path(__file__).with_suffix('.json').read_bytes())
PATHS: dict[str, str] = CATALOG['paths']
VC = TOOLS / PATHS['msvc']
QT_VC = TOOLS / PATHS['qt_msvc']
SDK = PATHS['sdk_version']
MIB = 1024 * 1024


def activate_msvc(
    vc: Path, bins: list[Path], includes: list[Path], libs: list[Path],
) -> None:
    """Use the selected MSVC and SDK without inheriting compiler flags."""
    for flag in ('CL', '_CL_', 'LINK', '_LINK_', 'LIBPATH', 'CFLAGS',
                 'CXXFLAGS', 'LDFLAGS', 'MAKEFLAGS', 'MFLAGS'):
        os.environ.pop(flag, None)
    os.environ.update(
        PATH=os.pathsep.join([*map(str, bins), os.environ['PATH']]),
        INCLUDE=os.pathsep.join(map(str, includes)),
        LIB=os.pathsep.join(map(str, libs)),
        VCToolsInstallDir=str(vc) + '\\',
    )


def packages(
    group: Literal['windows', 'qt', 'winpty'] = 'windows',
) -> Iterator[Package]:
    """Resolve archive URLs from the shared download catalog.

    Args:
        group: Toolchain whose archives should be installed.

    Returns:
        Archive name, URL, SHA-256 and extraction folder for each component.
    """
    for record in CATALOG[group]:
        name = record['name']
        digest = record['sha256']
        folder = record['folder']
        url = record['url'].format_map(record)
        if (not url.startswith('https://')
                or not re.fullmatch('[a-f0-9]{64}', digest)):
            raise ValueError(f'Invalid URL or SHA-256 for {name}')
        if (not name or Path(name).name != name or name == '..'
                or Path(folder).anchor or '..' in Path(folder).parts):
            raise ValueError(f'Invalid archive path for {name}')
        yield name, url, digest, folder


def download(
    url: str,
    name: str,
    partial: Path,
    progress: 'Progress',
) -> None:
    """Download one archive and report progress.

    Args:
        url: Source URL.
        name: Archive file name inside the cache.
        partial: Destination for the in-progress download.
        progress: Progress reporter receiving the byte count.

    Returns:
        None.
    """
    progress.item('Get', name, '', 0)
    # The v140 desktop CRT is one cabinet in the VS 2015 download.
    source, _, span = url.partition('#')
    request = urllib.request.Request(source)
    if span:
        if not re.fullmatch(r'bytes=\d+-\d+', span):
            raise ValueError(f'Invalid byte range for {name}')
        request.add_header('Range', span)
    with (
        urllib.request.urlopen(request, timeout=120) as response,
        partial.open('wb') as output,
    ):
        if span:
            expected = span.replace('=', ' ') + '/'
            actual = response.headers.get('Content-Range', '')
            if response.status != 206 or not actual.startswith(expected):
                raise ValueError(f'Unexpected byte range for {name}: {actual}')
        total = int(response.headers.get('Content-Length', 0))
        amount = '(0.0 MiB)'
        while chunk := response.read(256 * 1024):
            output.write(chunk)
            received = output.tell()
            amount = f'{received / MIB:.1f}'
            if total:
                amount += f' / {total / MIB:.1f}'
            amount = f'({amount} MiB)'
            fraction = 0.65 * received / total if total else 0
            progress.item('Get', name, amount, fraction)
        progress.item('Get', name, amount, 0.65, done=True)


def fetch(item: Package, progress: 'Progress') -> Path:
    """Cache a download and verify its SHA-256 before extraction."""
    name, url, digest, _ = item
    cache = TOOLS / 'cache'
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / name
    partial = cache / (name + '.part')
    if not archive.exists():
        download(url, name, partial, progress)
    source = archive if archive.exists() else partial
    progress.log(f'Verify: {name} (SHA-256)', 0.65)
    with source.open('rb') as data:
        if file_digest(data, 'sha256').hexdigest() != digest:
            raise ValueError(f'SHA-256 mismatch: {source}')
    if source == partial:
        partial.replace(archive)
    return archive


def install(item: Package, progress: 'Progress') -> None:
    """Unpack one verified ZIP or VSIX unless its marker exists."""
    name, _, digest, folder = item
    marker = TOOLS / 'cache' / (digest + '.done')
    if marker.exists():
        progress.log(f'Hit: {name}')
        return
    archive = fetch(item, progress)
    with zipfile.ZipFile(archive) as package:
        members: list[str] = package.namelist()
        if archive.suffix == '.vsix':
            members = [m for m in members if m.startswith('Contents/')]
        count = len(members)
        progress.item('Unpack', name, '', 0.7)
        for index, member in enumerate(members, 1):
            package.extract(member, TOOLS / folder)
            progress.item(
                'Unpack',
                name,
                f'{index}/{count} files',
                0.7 + 0.3 * index / count,
                done=index == count,
            )
    marker.touch()
