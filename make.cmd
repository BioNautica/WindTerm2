@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "NMAKE_BIN=.toolchain\Contents\VC\Tools\MSVC\14.29.30133\bin\Hostx64\x64\nmake.exe"
if exist "%NMAKE_BIN%" goto ready
call tools\run-python.cmd tools\windows.py %*
exit /b %errorlevel%
:ready
"%NMAKE_BIN%" /nologo %*
exit /b %errorlevel%
