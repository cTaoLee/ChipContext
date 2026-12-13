@echo off
setlocal
pushd "%~dp0" || exit /b 1
call run-chipcontext.cmd setup
set "RESULT=%ERRORLEVEL%"
popd
pause
exit /b %RESULT%
