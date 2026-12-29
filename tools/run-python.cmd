@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
set "PYTHONHOME="
set "PYTHONPATH="
set "VIRTUAL_ENV=%CD%\.toolchain\.venv"
set "PY=%VIRTUAL_ENV%\Scripts\python.exe"
if exist "%PY%" goto install
echo Creating .toolchain\.venv
python -I -m venv "%VIRTUAL_ENV%" || exit /b 1
:install
set "PATH=%VIRTUAL_ENV%\Scripts;%PATH%"
"%PY%" -I -m pip --disable-pip-version-check --no-input install --quiet -r requirements.txt || exit /b 1
"%PY%" -B %*
exit /b %errorlevel%
