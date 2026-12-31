# GNU Make and NMAKE share the same bootstrap as make.cmd without NMAKE.
setup: FORCE
	"tools\run-python.cmd" "tools\windows.py" setup

toolchain submodules qt zlib winpty vscode check shell: FORCE
	"tools\run-python.cmd" "tools\windows.py" $@

FORCE:
