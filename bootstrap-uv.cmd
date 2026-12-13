@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "ARCH=%PROCESSOR_ARCHITECTURE%"
if defined PROCESSOR_ARCHITEW6432 set "ARCH=%PROCESSOR_ARCHITEW6432%"
echo [bootstrap] Starting Windows PowerShell. For a Python-only alternative see TRY.md.
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -Command ^
  "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue';" ^
  "$pin=(Get-Content -Raw -LiteralPath 'uv-bootstrap.json' | ConvertFrom-Json).($env:ARCH);" ^
  "if (!$pin) {throw 'Unsupported CPU'};" ^
  "$tmp=[IO.Path]::GetTempFileName(); try {" ^
  "Invoke-WebRequest -UseBasicParsing ('https://files.pythonhosted.org/packages/'+$pin.file) -OutFile $tmp;" ^
  "$hash=[Security.Cryptography.SHA256]::Create().ComputeHash([IO.File]::ReadAllBytes($tmp));" ^
  "if ([BitConverter]::ToString($hash).Replace('-','') -ne $pin.sha) {throw 'uv SHA-256 mismatch'};" ^
  "Add-Type -AssemblyName System.IO.Compression.FileSystem;" ^
  "$zip=[IO.Compression.ZipFile]::OpenRead($tmp); try {" ^
  "$dest=New-Item -ItemType Directory -Path '.tools' -Force;" ^
  "$entry=$zip.GetEntry('uv-0.12.14.data/scripts/uv.exe');" ^
  "[IO.Compression.ZipFileExtensions]::ExtractToFile($entry,(Join-Path $dest.FullName 'uv-0.12.14.exe'))" ^
  "} finally {$zip.Dispose()}" ^
  "} finally {Remove-Item -LiteralPath $tmp}"
set "RESULT=%errorlevel%"
echo [bootstrap] PowerShell exit code %RESULT%
exit /b %RESULT%
