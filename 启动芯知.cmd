@echo off
setlocal
pushd "%~dp0" || exit /b 1
set "UV=uv"
where.exe /Q uv.exe && goto launch
set "UV=.tools\uv-0.12.14.exe"
if exist "%UV%" goto launch
echo ChipContext needs uv. See TRY.md for setup details.
choice /M "Download uv from PyPI into .tools and verify SHA-256"
if errorlevel 2 goto failed
call bootstrap-uv.cmd
if errorlevel 1 goto failed
:launch
echo Starting ChipContext. First launch downloads Python if needed and installs dependencies.
"%UV%" run --locked --python 3.13 --extra ocr chipcontext ui --open
if errorlevel 1 goto failed
popd
exit /b 0
:failed
echo Cannot start ChipContext. See TRY.md for manual setup.
popd
pause
exit /b 1
