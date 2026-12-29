"""Windows x64 toolchain packages."""

import urllib.request
import zipfile
from collections.abc import Iterator
from hashlib import file_digest
from pathlib import Path
from typing import TYPE_CHECKING, TypeAlias

if TYPE_CHECKING:
    from windows import Progress

Package: TypeAlias = tuple[str, str, str, str]

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / '.toolchain'
VC = TOOLS / 'Contents/VC/Tools/MSVC/14.29.30133'
QT_VC = TOOLS / 'qt-msvc/Contents/VC/Tools/MSVC/14.26.28801'
SDK = '10.0.19041.0'
MIB = 1024 * 1024


def packages() -> Iterator[Package]:
    # Visual Studio Build Tools 16.11.21 catalog.
    """Yield one pinned archive per download.

    Returns:
        Each item is (name, url, sha256, extraction folder).
    """
    base = 'https://download.visualstudio.microsoft.com/download/pr'
    components: dict[str, str] = {
        'Tools.HostX64.TargetX64.base':
            '5072e23cb0c296b72255d02b5f41f1e469c768a24ba59b4e7207e3462f13d4b6',
        'Tools.HostX64.TargetX64.Res.base.enu':
            '4cb11ece92f53e09f67293afe2592e209c5f7b4e66fbf5c1b86312f6d3d8f344',
        'CRT.Headers.base':
            '1e712a94953ed46fa8074972ed72a1c789724e801e2a6a7dca534505377208f6',
        'CRT.x64.Store.base':
            '9cdbf7ecbaebd9117677cdcd48d709aba52fb6fdae19e4b4ad72e033189f1e36',
        'CRT.x64.Desktop.base':
            '0a291f9b706fa535d3720510374658027b6e9ca7082b021f3ce91cd1b8a3cae7',
    }
    for component, digest in components.items():
        if component.startswith('Tools'):
            group = '4c0a12de-27f6-470d-9373-c1092a062320'
        else:
            group = '6bd9aa8c-916b-47c0-a30d-7f8d3e7d7423'
        name = f'Microsoft.VC.14.29.16.11.{component}.vsix'
        yield name, f'{base}/{group}/{digest}/{name}', digest, '.'

    base = 'https://api.nuget.org/v3-flatcontainer'
    version = '10.0.19041.5'
    sdk_packages: dict[str, str] = {
        'microsoft.windows.sdk.cpp':
            '35074cafacc99a47e87c25641f98e0952576487fe29607103f83d61540ad0523',
        'microsoft.windows.sdk.cpp.x64':
            'ee8b7bc43ed58d17be795c8062ad32e355847aadad7dc8096cc04ccd1f2fdc2e',
    }
    for name, digest in sdk_packages.items():
        url = f'{base}/{name}/{version}/{name}.{version}.nupkg'
        yield name + '.zip', url, digest, 'sdk'

    yield (
        'cmake.zip',
        ('https://github.com/Kitware/CMake/releases/download/v3.29.8/'
         'cmake-3.29.8-windows-x86_64.zip'),
        '47cdaf2cd1cec4aa8af830a17ae2c498fc96054276c7de8f19bc7048816daf2a',
        '.',
    )
    yield (
        'ninja.zip',
        ('https://github.com/ninja-build/ninja/releases/download/'
         'v1.12.1/ninja-win.zip'),
        'f550fec705b6d6ff58f2db3c374c2277a37691678d6aba463adcbb129108467a',
        'ninja',
    )


def qt_packages() -> Iterator[Package]:
    """Yield the Qt compiler and build dependencies from pinned archives.

    Returns:
        Archive name, URL, SHA-256 and extraction folder for each component.
    """
    # VS 2019 16.6.5 ships tools 28806, headers 28808 and libraries 28803.
    base = 'https://download.visualstudio.microsoft.com/download/pr'
    tools = '240d831b-b929-4afb-b18c-6686e94aa6ef'
    headers = '85548386-c6dd-4ed4-893e-e8801542b629'
    libs = 'c40359a8-681e-41f7-bfcd-0a7b4ebbb22b'
    components: dict[str, tuple[str, str]] = {
        'Tools.HostX64.TargetX64': (
            tools,
            '93970c0c588c46dc1f5d943456eb33e384b25e699a10af1e664fa2238389a097',
        ),
        'Tools.HostX64.TargetX64.Resources.enu': (
            tools,
            'e1f1e78656e12f1b5b3170d49c56d8dda23e3352e2ef36c2df446414b344e1b0',
        ),
        'CRT.Headers': (
            headers,
            '9d66625bbbddd8549da7f318c74cbe54e21a960b0ee99cb03401d8464cd3a1bb',
        ),
        'CRT.x64.Store': (
            libs,
            'b451fd20ef020ea7b61223f0a88edcf53d07d27138f0dedc9191f35ec29c8292',
        ),
        'CRT.x64.Desktop': (
            libs,
            '3188f7e6b2fa5391db3c3142e76fd084a8a5ca2c872434dea018efb9e90ad881',
        ),
    }
    for component, (group, digest) in components.items():
        name = f'Microsoft.VisualCpp.{component}.vsix'
        yield name, f'{base}/{group}/{digest}/{name}', digest, 'qt-msvc'
    yield (
        'python2.2.7.18.nupkg',
        ('https://api.nuget.org/v3-flatcontainer/python2/2.7.18/'
         'python2.2.7.18.nupkg'),
        'c8df5bd4c103f37a946e94f942a5625cdd84665ee160bbcc57af93857c892e22',
        'qt-python',
    )
    yield (
        'openssl-1.1.1g.zip',
        ('https://codeload.github.com/openssl/openssl/zip/refs/tags/'
         'OpenSSL_1_1_1g'),
        '41bac751d85f89a7d821324b7ffb35526a310db014ab6a4fe17fddaa011b7024',
        'qt-deps',
    )
    yield (
        'vulkan-headers-1.2.189.zip',
        ('https://codeload.github.com/KhronosGroup/Vulkan-Headers/zip/'
         'refs/tags/v1.2.189'),
        'daa1a127f209a79fec4d55ee9cdef7a9590e5c58fe568329b87037388a473deb',
        'qt-deps',
    )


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
