$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) { throw 'Visual Studio C++ build tools required' }
New-Item -ItemType Directory -Force "$repo\build" | Out-Null
$bat = "@echo off`r`ncall `"$vs\VC\Auxiliary\Build\vcvars64.bat`" >nul`r`ncl /nologo /std:c++17 /O2 /EHsc /MT /utf-8 `"$repo\tests\native_smoke.cpp`" /link /OUT:`"$repo\build\native_smoke.exe`"`r`nexit /b %errorlevel%`r`n"
[IO.File]::WriteAllText("$repo\build\compile-test.cmd",$bat)
Push-Location "$repo\build"
try {
    & cmd.exe /d /c compile-test.cmd
    if ($LASTEXITCODE) { throw 'Native smoke test compilation failed' }
    $config = [IO.File]::ReadAllText("$repo\blur_config.ini").Replace('blur_bridge/worker.py', "$repo/scripts/worker.py")
    [IO.File]::WriteAllText("$repo\build\blur_config.ini", $config)
    $ffmpeg = 'E:\Program Files (x86)\blur\lib\ffmpeg\ffmpeg.exe'
    & $ffmpeg -v error -f lavfi -i 'testsrc2=size=320x180:rate=60:duration=2' -an -c:v libx264 -pix_fmt yuv420p -y smoke-input.mp4
    if ($LASTEXITCODE) { throw 'Test video generation failed' }
    foreach ($variant in @(0,1)) {
        & .\native_smoke.exe "$repo\build\smoke-input.mp4" "$repo\build\native-output-$variant.mp4" "$variant"
        if ($LASTEXITCODE) { throw "Native variant $variant failed: $LASTEXITCODE" }
        $status = [IO.File]::ReadAllText("$repo\build\blur_status.ini")
        if ($status -notmatch 'phase=completed' -or $status -notmatch 'progress=100') { throw 'Successful task status missing' }
    }
    $mock = "import time`nprint('P 0', flush=True)`nprint('P 50', flush=True)`ntime.sleep(120)`n"
    [IO.File]::WriteAllText("$repo\build\cancel-worker.py",$mock)
    [IO.File]::WriteAllText("$repo\build\blur_config.ini",$config.Replace("$repo/scripts/worker.py","$repo/build/cancel-worker.py"))
    try {
        foreach ($variant in @(0,1)) {
            & .\native_smoke.exe "$repo\build\smoke-input.mp4" "$repo\build\cancel-output-$variant.mp4" "$variant" cancel
            if ($LASTEXITCODE) { throw "Cancellation variant $variant failed" }
            if ([IO.File]::ReadAllText("$repo\build\blur_status.ini") -notmatch 'phase=cancelled') { throw 'Cancelled task status missing' }
        }
    } finally { [IO.File]::WriteAllText("$repo\build\blur_config.ini",$config) }
} finally { Pop-Location }
