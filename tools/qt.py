"""Build the Qt submodules."""

import os
import re
import shutil
import subprocess
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from packages import PATHS, QT_VC, ROOT, SDK, TOOLS, Package, packages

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
BUILD_TOOLS: list[Package] = list(packages('qt'))
SOURCE_EXTENSIONS: tuple[str, ...] = ('.c', '.cc', '.cpp', '.cxx', '.asm')
OBJECT_RULE: re.Pattern[str] = re.compile(
    r'^([^\s:{}]+\.obj): (.*)$',
    re.MULTILINE,
)


def pending_objects(makefile: Path) -> int:
    """Count missing and outdated objects in an active qmake configuration.

    Args:
        makefile: Generated Debug or Release Makefile.

    Returns:
        Number of object targets with missing output or newer inputs.
    """
    parent = makefile.with_suffix('')
    if parent.is_file():
        default = parent.read_text(errors='replace')
        first = re.search(r'^first: (\w+)', default, re.MULTILINE)
        if first and first[1] not in ('all', makefile.suffix[1:].lower()):
            return 0
    text = makefile.read_text(errors='replace').replace('\\\n', ' ')
    stamps: dict[str, float] = {}
    pending = 0
    for match in OBJECT_RULE.finditer(text):
        target, inputs = match.groups()
        obj = makefile.parent / target
        if not obj.is_file():
            pending += 1
            continue
        built = obj.stat().st_mtime
        for name in inputs.split():
            if name not in stamps:
                path = makefile.parent / name
                stamps[name] = path.stat().st_mtime if path.is_file() else 0
            if stamps[name] > built:
                pending += 1
                break
    return pending


def pending_files(work: Path, source: Path = ROOT / SOURCE) -> int:
    """Estimate work from qmake rules or sources for unconfigured modules.

    Args:
        work: Qt build tree, possibly absent or partially built.
        source: Qt checkout supplying the sources for the initial estimate.

    Returns:
        Estimated number of remaining compilation units.
    """
    pending = 0
    for module in MODULES:
        generated: list[Path] = [
            Path(folder) / name
            for part in ('src', 'tools')
            for folder, _, files in os.walk(work / module / part)
            for name in files
            if name.startswith('Makefile')
            and name.endswith(('.Debug', '.Release'))
        ]
        if generated:
            pending += sum(pending_objects(path) for path in generated)
            continue
        # Before configure, libraries build twice and host tools once.
        for part in ('src', 'tools', 'qmake'):
            if part == 'qmake' and (work / 'Makefile').is_file():
                continue
            pending += (2 if part == 'src' else 1) * sum(
                name.lower().endswith(SOURCE_EXTENSIONS)
                for _, _, files in os.walk(source / module / part)
                for name in files
            )
    return pending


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
    ssl = root / '.toolchain' / PATHS['openssl']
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
        track_compiles=True,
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
    perl = TOOLS / PATHS['perl'] / 'perl.exe'
    python = TOOLS / PATHS['python'] / 'python.exe'
    jom = TOOLS / PATHS['jom'] / 'jom.exe'
    ssl = TOOLS / PATHS['openssl']
    required: list[Path] = [
        compiler / 'cl.exe', compiler / 'link.exe', compiler / 'lib.exe',
        compiler / 'nmake.exe', compiler / 'c1xx.dll', compiler / 'c2.dll',
        QT_VC / 'include/atomic', QT_VC / 'lib/x64/msvcrt.lib',
        QT_VC / 'lib/x64/vcruntime.lib', QT_VC / 'lib/x64/msvcprt.lib',
        jom, perl, python,
        ssl / 'Configure', ssl / 'include/openssl/opensslv.h',
        TOOLS / PATHS['vulkan'] / 'include/vulkan/vulkan.h',
        gnu / 'flex.exe', gnu / 'bison.exe', gnu / 'm4.exe',
    ]
    required.extend(ROOT / SOURCE / mod / (mod + '.pro') for mod in MODULES)
    for path in required:
        if not path.is_file():
            raise ValueError(f'Missing {path}. Run .\\make.cmd setup.')
    progress.run('git', '--version')
    progress.run(python, '--version')
    progress.run(perl, '-e', 'print $^V')
    progress.run(gnu / 'flex.exe', '--version')
    progress.run(gnu / 'bison.exe', '--version')
    progress.run(jom, '-version')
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
                tools / PATHS['jom'],
                tools / PATHS['perl'],
                tools / PATHS['python'],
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
                VULKAN_SDK=str(tools / PATHS['vulkan']),
            )
            yield root
    finally:
        os.environ.clear()
        os.environ.update(original)


def object_times(work: Path) -> dict[Path, int]:
    """Snapshot object outputs, excluding qmake's example and test trees.

    Args:
        work: Qt build tree.

    Returns:
        Object paths mapped to their modification times in nanoseconds.
    """
    return {
        path: path.stat().st_mtime_ns
        for module in MODULES
        for part in ('src', 'tools', 'qmake')
        for folder, _, files in os.walk(work / module / part)
        for name in files if name.lower().endswith('.obj')
        for path in (Path(folder) / name,)
    }


def reconcile_files(
    work: Path,
    previous: dict[Path, int],
    progress: 'Progress',
) -> None:
    """Account for compiler lines merged with other parallel jom output.

    Args:
        work: Qt build tree.
        previous: Object timestamps before invoking configure and jom.
        progress: Progress reporter tracking compilation steps.

    Returns:
        None.
    """
    written = sum(
        previous.get(path) != stamp
        for path, stamp in object_times(work).items()
    )
    missing = max(0, written - progress.compiled)
    progress.plan_compiles(missing)
    progress.step += missing
    progress.compiled += missing
    progress.pending = 0
    progress.log(f'Compiled {progress.compiled} files')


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
        previous: dict[Path, int] = object_times(work)
        configure(root, progress)
        jom: list[Path | str] = [
            root / '.toolchain' / PATHS['jom'] / 'jom.exe', '-j', str(jobs),
        ]
        progress.run(
            *jom,
            'module-qtbase-make_first',
            cwd=work,
            track_compiles=True,
        )
        progress.run(
            *jom,
            'install',
            cwd=work / 'qtbase',
            track_compiles=True,
        )
        # Read only Makefiles created by the normal dependency order. QML
        # registration rules require the tools built earlier in that order.
        progress.plan_compiles(pending_files(work))
        progress.log(f'Remaining compilation units: {progress.pending}')
        progress.run(*jom, cwd=work, track_compiles=True)
        reconcile_files(work, previous, progress)
        progress.run(*jom, 'install', cwd=work, track_compiles=True)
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
