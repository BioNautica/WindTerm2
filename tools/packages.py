"""Windows x64 toolchain packages."""

import urllib.request
import zipfile
from hashlib import file_digest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / '.toolchain'
VC = TOOLS / 'Contents/VC/Tools/MSVC/14.29.30133'
SDK = '10.0.19041.0'
MIB = 1024 * 1024


def packages():
    # Visual Studio Build Tools 16.11.21 catalog.
    base = 'https://download.visualstudio.microsoft.com/download/pr'
    components = {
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
    sdk_packages = {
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
        'https://github.com/Kitware/CMake/releases/download/v3.29.8/'
        'cmake-3.29.8-windows-x86_64.zip',
        '47cdaf2cd1cec4aa8af830a17ae2c498fc96054276c7de8f19bc7048816daf2a',
        '.',
    )
    yield (
        'ninja.zip',
        'https://github.com/ninja-build/ninja/releases/download/'
        'v1.12.1/ninja-win.zip',
        'f550fec705b6d6ff58f2db3c374c2277a37691678d6aba463adcbb129108467a',
        'ninja',
    )


def download(url, name, partial, progress):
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


def install(item, progress):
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
        members = package.namelist()
        if archive.suffix == '.vsix':
            members = [m for m in members if m.startswith('Contents/')]
        count = len(members)
        progress.item('Unpack', name, '', 0.7)
        for index, member in enumerate(members, 1):
            package.extract(member, TOOLS / folder)
            progress.item(
                'Unpack', name, f'{index}/{count} files',
                0.7 + 0.3 * index / count, done=index == count,
            )
    marker.touch()
