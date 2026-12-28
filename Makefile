# Works with GNU Make and NMAKE. With neither installed: python tools/windows.py setup
setup: FORCE
	python -B tools/windows.py setup

toolchain: FORCE
	python -B tools/windows.py toolchain

vscode: FORCE
	python -B tools/windows.py vscode

check: FORCE
	python -B tools/windows.py check

shell: FORCE
	python -B tools/windows.py shell

FORCE:
