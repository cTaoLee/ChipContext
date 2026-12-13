@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "ARCH=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "ARCH=%PROCESSOR_ARCHITEW6432%"
if /I "%ARCH%"=="AMD64" (
  set "FILE=a1/ef/a75902b853204678521a62439fe041d549a8fa2fc3e59b1875c78463fc8a/uv-0.12.14-py3-none-win_amd64.whl"
  set "SHA=0a2f922544d045164422274ac2b15946b4d3d5435c02c6c8803d6d9eed0850cb"
) else if /I "%ARCH%"=="ARM64" (
  set "FILE=df/0f/7cf61c956b30bad60cf76b979ff4ac56f823e3044aed25619f7670c59f05/uv-0.12.14-py3-none-win_arm64.whl"
  set "SHA=fa5fdbf3b7a613e45182c92c0c213cf26f2e25319cc3d1b4df7970752a5fbbe9"
) else (
  echo Install uv manually for %ARCH%.
  exit /b 1
)
powershell.exe -NoProfile -Command ^
  "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue';" ^
  "$tmp=[IO.Path]::GetTempFileName(); try {" ^
  "Invoke-WebRequest -UseBasicParsing ('https://files.pythonhosted.org/packages/'+$env:FILE) -OutFile $tmp;" ^
  "$hash=[Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($tmp));" ^
  "if ([BitConverter]::ToString($hash).Replace('-','') -ne $env:SHA) {throw 'uv SHA-256 mismatch'};" ^
  "Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
  "$zip=[IO.Compression.ZipFile]::OpenRead($tmp); try {" ^
  "$dest=New-Item -ItemType Directory -Path '.tools' -Force;" ^
  "$entry=$zip.GetEntry('uv-0.12.14.data/scripts/uv.exe');" ^
  "[IO.Compression.ZipFileExtensions]::ExtractToFile($entry,(Join-Path $dest.FullName 'uv-0.12.14.exe'))" ^
  "} finally {$zip.Dispose()}" ^
  "} finally {Remove-Item -LiteralPath $tmp}"
exit /b %errorlevel%
