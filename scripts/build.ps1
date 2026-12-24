$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw 'Install Visual Studio C++ x64 build tools first.' }
New-Item -ItemType Directory -Force "$repo\build" | Out-Null
$bat = "@echo off`r`ncall `"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul`r`ncl /nologo /std:c++17 /O2 /EHsc /MT /LD /utf-8 `"$repo\src\bridge.cpp`" /link /OUT:`"$repo\build\JianyingBlurBridge.dll`"`r`nexit /b %errorlevel%`r`n"
[IO.File]::WriteAllText("$repo\build\compile.cmd", $bat)
Push-Location "$repo\build"
try { & cmd.exe /d /c compile.cmd; if ($LASTEXITCODE) { throw 'C++ build failed' } } finally { Pop-Location }
