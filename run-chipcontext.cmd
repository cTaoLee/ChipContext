@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "UV=uv"
where.exe /Q uv.exe && goto launch
set "UV=.tools\uv-0.12.14.exe"
if exist "%UV%" goto launch
echo ChipContext needs uv. See TRY.md for setup details.
choice /M "Download uv from PyPI into .tools and verify SHA-256"
if errorlevel 2 exit /b 1
if exist "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" (
  call bootstrap-uv.cmd
) else (
  python -I bootstrap_uv.py
)
if errorlevel 1 exit /b 1
:launch
echo Preparing Python 3.13 and project dependencies...
if /I "%~1"=="setup" goto setup
"%UV%" run --locked --python 3.13 --extra ocr chipcontext ui --open
exit /b %errorlevel%
:setup
"%UV%" run --locked --python 3.13 --extra ocr python -I -X utf8 -m chipcontext.setup
exit /b %errorlevel%
