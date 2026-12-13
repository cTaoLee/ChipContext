@echo off
setlocal
pushd "%~dp0" || exit /b 1
call run-chipcontext.cmd ui
set "RESULT=%ERRORLEVEL%"
popd
if not "%RESULT%"=="0" pause
exit /b %RESULT%
