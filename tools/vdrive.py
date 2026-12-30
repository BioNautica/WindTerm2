"""Shared drive mapping so every build runs at one space-free root.

Qt 5's configure.bat expands unquoted paths, and MSVC CodeView records
grow with the path, so the whole tree is mapped to a fixed-length drive
letter once per command instead of per build.  The drive shows a custom
name through a per-user registry entry that only the labeller touches.
"""

import subprocess
import winreg
from pathlib import Path

from packages import ROOT

DRIVE_LETTERS = 'QWXYZVUTSRPONMLKJIHGFED'
LABEL = 'WindTerm2 Project'
LABEL_KEY = (
    'Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\DriveIcons\\{}'
)
letter: str | None = None
created: bool = False


def root() -> Path:
    """Return the mapped drive root, or the repository path when unmapped.

    Returns:
        The path every build should treat as the repository root.
    """
    return Path(letter + ':/') if letter else ROOT


def label(drive: str) -> None:
    """Publish the Explorer display name for one drive letter.

    Args:
        drive: Bare drive letter without a colon.

    Returns:
        None.
    """
    try:
        with winreg.CreateKey(
            winreg.HKEY_CURRENT_USER, LABEL_KEY.format(drive),
        ) as handle:
            winreg.SetValueEx(handle, 'DefaultLabel', 0, winreg.REG_SZ, LABEL)
    except OSError:
        pass


def unlabel(drive: str) -> None:
    """Remove the display name written for one drive letter.

    Args:
        drive: Bare drive letter without a colon.

    Returns:
        None.
    """
    key = LABEL_KEY.format(drive)
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE,
        ) as handle:
            winreg.DeleteValue(handle, 'DefaultLabel')
    except OSError:
        return
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
    except OSError:
        pass


def mount() -> Path:
    """Map the repository to a free drive letter for this command.

    An existing mapping of the repository is reused and left in place.

    Returns:
        The mapped drive root.

    Raises:
        ValueError: Raised when no drive letter is available.
        subprocess.CalledProcessError: Raised when subst refuses a letter.
    """
    global letter, created
    target = str(ROOT)
    for candidate in DRIVE_LETTERS:
        if Path(candidate + ':/').exists():
            mapped = subprocess.run(
                ['subst', candidate + ':'],
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            if target.lower() not in mapped.lower():
                continue
            created = False
        else:
            subprocess.run(['subst', candidate + ':', target], check=True)
            created = True
        letter = candidate
        label(candidate)
        return root()
    raise ValueError('Builds need a free drive letter for the tree.')


def unmount() -> None:
    """Remove only a mapping this command created.

    Returns:
        None.
    """
    global letter, created
    if letter and created:
        unlabel(letter)
        subprocess.run(
            ['subst', letter + ':', '/D'],
            capture_output=True,
            check=False,
        )
    letter, created = None, False
