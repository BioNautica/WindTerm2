"""Build the Qt submodules."""

import os
import shutil
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from packages import QT_VC, ROOT, SDK, TOOLS, Package, qt_packages

if TYPE_CHECKING:
    from windows import Progress

SOURCE = Path('src/third_party/qt')
BUILD = Path('build/qt5-5.15.2')
PREFIX = Path('build/qt')
MODULES: tuple[str, ...] = (
    'qtbase', 'qtsvg', 'qtserialport', 'qtdeclarative', 'qtmultimedia',
)
LIBRARIES: tuple[str, ...] = (
    'Core', 'Gui', 'Widgets', 'Network', 'Svg', 'Qml', 'Multimedia',
    'SerialPort',
)
BUILD_TOOLS: list[Package] = [
    *qt_packages(),
    (
        'jom_1_1_3.zip',
        'https://download.qt.io/official_releases/jom/jom_1_1_3.zip',
        '128fdd846fe24f8594eed37d1d8929a0ea78df563537c0c1b1861a635013fff8',
        'jom',
    ),
    (
        'perl.zip',
        ('https://strawberryperl.com/download/5.32.1.1/'
         'strawberry-perl-5.32.1.1-64bit-portable.zip'),
        '692646105b0f5e058198a852dc52a48f1cebcaf676d63bbdeae12f4eaee9bf5c',
        'strawberry',
    ),
]


@contextmanager
def short_path() -> Generator[Path, None, None]:
    # Qt 5 configure.bat expands unquoted paths into Makefiles.
    """Yield a path to the repository root without spaces.

    Returns:
        A context manager yielding the usable root path.
    """
    target = str(ROOT)
    # Use a stable drive length so CodeView records have predictable sizes.
    for letter in 'QWXYZVUTSRPONMLKJIHGFED':
        drive = letter + ':'
        if Path(drive + '/').exists():
            mapped = subprocess.run(
                ['subst', drive],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            if target.lower() in mapped.lower():
                yield Path(drive + '/')
                return
            continue
        subprocess.run(['subst', drive, target], check=True)
        try:
            yield Path(drive + '/')
        finally:
            subprocess.run(['subst', drive, '/D'], check=True)
        return
    raise ValueError('Qt needs a free drive letter for the build tree.')


def stage_sources(work: Path, progress: 'Progress') -> None:
    """Export the pinned sources for an in-tree build with Windows endings.

    Args:
        work: New local build tree on the short drive.
        progress: Command and log handler.

    Returns:
        None.
    """
    source = ROOT / SOURCE
    work.mkdir(parents=True, exist_ok=True)
    for name in ('.gitmodules', 'qt.pro', 'configure', 'configure.json',
                 'configure.bat'):
        shutil.copyfile(source / name, work / name)
    # syncqt uses these directories to recognize a source checkout.
    (work / '.git').mkdir(exist_ok=True)
    for module in MODULES:
        dest = work / module
        progress.run('git', 'diff', '--cached', '--quiet', cwd=source / module)
        progress.run(
            'git',
            '-c',
            'core.autocrlf=true',
            '-c',
            'core.longpaths=true',
            'checkout-index',
            '--all',
            '--force',
            f'--prefix={dest.as_posix()}/',
            cwd=source / module,
        )
        (dest / '.git').mkdir(exist_ok=True)
    # rcc embeds the modification time of each input, but not directories.
    for module in ('gui', 'widgets'):
        for path in (work / 'qtbase/src' / module).rglob('*'):
            if path.is_file():
                os.utime(path, (1603785731, 1603785731))
    profile = work / 'qtbase/src/3rdparty/icc/sRGB2014.icc'
    os.utime(profile, (1603785731, 1603785731))


def configure(root: Path, progress: 'Progress') -> None:
    """Generate the OpenSSL header and configure the local Qt source tree.

    Args:
        root: Short repository path.
        progress: Command and log handler.

    Returns:
        None.
    """
    work = root / BUILD
    prefix = root / PREFIX
    ssl = root / '.toolchain/qt-deps/openssl-OpenSSL_1_1_1g'
    options: list[str] = [
        '-opensource', '-confirm-license', '-platform', 'win32-msvc',
        '-debug-and-release', '-shared', '-prefix', prefix.as_posix(),
        '-nomake', 'examples', '-nomake', 'tests', '-silent',
        '-opengl', 'dynamic', '-openssl-runtime', '-vulkan', '-no-icu',
        '-dbus-runtime', '-make-tool', 'jom', '-I', str(ssl / 'include'),
        '-force-debug-info',
    ]
    if (work / 'Makefile').is_file():
        config = work / 'config.opt'
        if not config.is_file() or config.read_text().splitlines() != options:
            raise ValueError(
                f'Qt configuration changed. Move {BUILD} and {PREFIX} aside '
                'before rebuilding.'
            )
        return
    if not (ssl / 'include/openssl/opensslconf.h').exists():
        progress.run('perl', 'Configure', 'VC-WIN64A', 'no-asm', cwd=ssl)
        progress.run('nmake', r'include\openssl\opensslconf.h', cwd=ssl)
    stage_sources(work, progress)
    spec = work / 'qtbase/mkspecs/common/msvc-version.conf'
    # qmake reads these settings before it generates the module Makefiles.
    with spec.open('a', encoding='utf-8') as stream:
        stream.write(
            '\ncontains(_PRO_FILE_PWD_, .*/qtbase/src/gui) {\n'
            f'    QMAKE_CXXFLAGS += /d1trimfile:{work}\n'
            '}\n'
            'contains(_PRO_FILE_PWD_, .*/qtdeclarative/src/qml)|'
            'contains(_PRO_FILE_PWD_, .*/qtmultimedia/src/multimedia) {\n'
            f'    qt_headers = {prefix.as_posix()}/include\n'
            '    INCLUDEPATH += $$qt_headers $$qt_headers/QtCore '
            '$$qt_headers/QtNetwork $$qt_headers/QtCore/5.15.2 '
            '$$qt_headers/QtCore/5.15.2/QtCore\n'
            '    contains(_PRO_FILE_PWD_, .*/multimedia) {\n'
            '        INCLUDEPATH += $$qt_headers/QtGui '
            '$$qt_headers/QtGui/5.15.2 $$qt_headers/QtGui/5.15.2/QtGui\n'
            '    }\n'
            '}\n'
        )
    progress.run(
        'cmd.exe',
        '/D',
        '/C',
        work / 'configure.bat',
        *options,
        cwd=work,
    )


def check_tools(progress: 'Progress') -> None:
    """Verify the tools and build inputs needed by Qt.

    Args:
        progress: Command and log handler.

    Returns:
        None.
    """
    progress.log('Checking Qt build tools and MSVC 19.26.28806')
    compiler = QT_VC / 'bin/Hostx64/x64'
    gnu = ROOT / SOURCE / 'gnuwin32/bin'
    deps = TOOLS / 'qt-deps'
    required: list[Path] = [
        compiler / 'cl.exe', compiler / 'link.exe', compiler / 'lib.exe',
        compiler / 'nmake.exe', compiler / 'c1xx.dll', compiler / 'c2.dll',
        QT_VC / 'include/atomic', QT_VC / 'lib/x64/msvcrt.lib',
        QT_VC / 'lib/x64/vcruntime.lib', QT_VC / 'lib/x64/msvcprt.lib',
        TOOLS / 'jom/jom.exe', TOOLS / 'strawberry/perl/bin/perl.exe',
        TOOLS / 'qt-python/tools/python.exe',
        deps / 'openssl-OpenSSL_1_1_1g/Configure',
        deps / 'openssl-OpenSSL_1_1_1g/include/openssl/opensslv.h',
        deps / 'Vulkan-Headers-1.2.189/include/vulkan/vulkan.h',
        gnu / 'flex.exe', gnu / 'bison.exe', gnu / 'm4.exe',
    ]
    required.extend(ROOT / SOURCE / mod / (mod + '.pro') for mod in MODULES)
    for path in required:
        if not path.is_file():
            raise ValueError(f'Missing {path}. Run .\\make.cmd setup.')
    progress.run('git', '--version')
    progress.run(TOOLS / 'qt-python/tools/python.exe', '--version')
    progress.run(TOOLS / 'strawberry/perl/bin/perl.exe', '-e', 'print $^V')
    progress.run(gnu / 'flex.exe', '--version')
    progress.run(gnu / 'bison.exe', '--version')
    progress.run(TOOLS / 'jom/jom.exe', '-version')
    with environment(), TemporaryDirectory(prefix='qt-msvc-') as folder:
        source = Path(folder) / 'compiler.cpp'
        source.write_text(
            '#include <atomic>\n'
            '#include <windows.h>\n'
            'static_assert(_MSC_FULL_VER == 192628806);\n'
            'int main() { return sizeof(void*) != 8; }\n'
        )
        progress.run('cl.exe', '/std:c++17', '/MD', source, cwd=folder)
        progress.run(source.with_suffix('.exe'), cwd=folder)


@contextmanager
def environment() -> Generator[Path, None, None]:
    """Activate Qt's compiler and restore the calling environment on exit.

    Returns:
        A context manager yielding the short repository path.
    """
    original: dict[str, str] = os.environ.copy()
    try:
        with short_path() as root:
            tools = root / '.toolchain'
            vc = root / QT_VC.relative_to(ROOT)
            sdk = tools / 'sdk/c'
            for key in ('QTDIR', 'QMAKESPEC', 'XQMAKESPEC', 'QMAKEPATH',
                        'QMAKEFEATURES', 'QT_PLUGIN_PATH', 'QML2_IMPORT_PATH',
                        'SOURCE_DATE_EPOCH', 'QT_RCC_SOURCE_DATE_OVERRIDE',
                        'PYTHONHOME', 'PYTHONPATH'):
                os.environ.pop(key, None)
            paths: list[Path | str] = [
                vc / 'bin/Hostx64/x64',
                tools / 'jom',
                tools / 'strawberry/perl/bin',
                tools / 'qt-python/tools',
                root / SOURCE / 'gnuwin32/bin',
                original['PATH'],
            ]
            includes: list[Path] = [vc / 'include'] + [
                sdk / 'Include' / SDK / name
                for name in ('ucrt', 'shared', 'um', 'winrt', 'cppwinrt')
            ]
            libs: list[Path] = [
                vc / 'lib/x64', sdk / 'um/x64', sdk / 'ucrt/x64',
            ]
            os.environ.update(
                PATH=os.pathsep.join(map(str, paths)),
                INCLUDE=os.pathsep.join(map(str, includes)),
                LIB=os.pathsep.join(map(str, libs)),
                VCToolsInstallDir=str(vc) + '\\',
                VULKAN_SDK=str(tools / 'qt-deps/Vulkan-Headers-1.2.189'),
            )
            yield root
    finally:
        os.environ.clear()
        os.environ.update(original)


def build(progress: 'Progress') -> None:
    """Build QtBase before its dependents consume the installed headers.

    Args:
        progress: Command and log handler.

    Returns:
        None.
    """
    jobs = int(os.environ.get('QT_JOBS', min(16, os.cpu_count() or 1)))
    if jobs < 1:
        raise ValueError('QT_JOBS must be positive.')
    with environment() as root:
        work = root / BUILD
        configure(root, progress)
        jom: list[Path | str] = [
            root / '.toolchain/jom/jom.exe', '-j', str(jobs),
        ]
        progress.run(*jom, 'module-qtbase-make_first', cwd=work)
        progress.run(*jom, 'install', cwd=work / 'qtbase')
        progress.run(*jom, cwd=work)
        progress.run(*jom, 'install', cwd=work)
    (ROOT / PREFIX / 'bin/qt.conf').write_text('[Paths]\nPrefix=..\n')


def activate() -> None:
    """Expose the built Qt prefix to child processes.

    Returns:
        None.
    """
    prefix = ROOT / PREFIX
    os.environ['QTDIR'] = str(prefix)
    os.environ['PATH'] = str(prefix / 'bin') + os.pathsep + os.environ['PATH']
    paths = os.environ.get('CMAKE_PREFIX_PATH')
    os.environ['CMAKE_PREFIX_PATH'] = (
        str(prefix) + os.pathsep + paths if paths else str(prefix)
    )


def require_sdk(prefix: Path) -> None:
    """Reject a missing or partial Qt installation.

    Args:
        prefix: Installation root containing Qt libraries and tools.

    Returns:
        None.
    """
    for module in LIBRARIES:
        for path in (prefix / f'bin/Qt5{module}.dll',
                     prefix / f'lib/Qt5{module}.lib',
                     prefix / f'include/Qt{module}/Qt{module}'):
            if not path.is_file():
                raise ValueError(f'Missing {path}. Run .\\make.cmd qt.')
    for name in ('bin/qmake.exe', 'bin/moc.exe', 'bin/rcc.exe', 'bin/uic.exe',
                 'plugins/platforms/qwindows.dll',
                 'plugins/platforms/qminimal.dll',
                 'plugins/imageformats/qsvg.dll',
                 'plugins/iconengines/qsvgicon.dll',
                 'plugins/mediaservice/dsengine.dll'):
        if not (prefix / name).is_file():
            raise ValueError(f'Missing {prefix / name}. Run .\\make.cmd qt.')


def check(progress: 'Progress') -> None:
    """Verify the installed libraries using the application compiler.

    Args:
        progress: Command and log handler.

    Returns:
        None.
    """
    progress.log('Checking the installed Qt SDK')
    prefix = ROOT / PREFIX
    require_sdk(prefix)
    activate()
    progress.run(prefix / 'bin/qmake.exe', '-v')
    with TemporaryDirectory(prefix='windterm2-qt-') as directory:
        work = Path(directory)
        (work / 'check.cpp').write_text(
            '#include <QtWidgets/QApplication>\n'
            '#include <QtWidgets/QWidget>\n'
            '#include <cstring>\n'
            'static_assert(QT_VERSION == QT_VERSION_CHECK(5, 15, 2));\n'
            'int main(int argc, char **argv) {\n'
            '    QApplication app(argc, argv);\n'
            '    QWidget widget;\n'
            '    return std::strcmp(qVersion(), QT_VERSION_STR);\n'
            '}\n'
        )
        progress.run(
            'cl.exe',
            '/nologo',
            '/EHsc',
            '/std:c++17',
            '/MD',
            '/DQT_NO_DEBUG',
            '/I' + str(prefix / 'include'),
            'check.cpp',
            '/link',
            '/LIBPATH:' + str(prefix / 'lib'),
            'Qt5Widgets.lib',
            'Qt5Gui.lib',
            'Qt5Core.lib',
            cwd=work,
        )
        progress.run(
            work / 'check.exe',
            '-platform',
            'minimal',
            '-platformpluginpath',
            prefix / 'plugins/platforms',
            cwd=work,
        )
    progress.log('Qt 5.15.2 Widgets check passed', 0.95)
