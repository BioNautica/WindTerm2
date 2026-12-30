"""Windows x64 toolchain packages."""

import json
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


ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / '.toolchain'
CATALOG: Catalog = json.loads(Path(__file__).with_suffix('.json').read_bytes())
PATHS: dict[str, str] = CATALOG['paths']
VC = TOOLS / PATHS['msvc']
QT_VC = TOOLS / PATHS['qt_msvc']
SDK = PATHS['sdk_version']
MIB = 1024 * 1024


def packages(group: Literal['windows', 'qt'] = 'windows') -> Iterator[Package]:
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
    with (
        urllib.request.urlopen(url, timeout=120) as response,
        partial.open('wb') as output,
    ):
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


def install(item: Package, progress: 'Progress') -> None:
    """Install one archive item unless its marker exists.

    Args:
        item: A (name, url, sha256, folder) tuple.
        progress: Progress reporter used for log lines.

    Returns:
        None.
    """
    name, url, digest, folder = item
    cache = TOOLS / 'cache'
    cache.mkdir(parents=True, exist_ok=True)
    marker = cache / (digest + '.done')
    if marker.exists():
        progress.log(f'Hit: {name}')
        return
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
