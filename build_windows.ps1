param(
    [string]$QtPrefix = "C:\Qt\6.10.1\msvc2022_64",
    [switch]$SkipBridgeBuild
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$QgcDir = Join-Path $Root "qgroundcontrol"
$BuildDir = Join-Path $QgcDir "build-win"
$DistDir = Join-Path $Root "dist\GD-GCS-Windows"

Write-Host "=== GD-GCS Windows Build ===" -ForegroundColor Cyan
Write-Host "QtPrefix : $QtPrefix"
Write-Host "QgcDir   : $QgcDir"
Write-Host "DistDir  : $DistDir"

if (-not (Test-Path $QtPrefix)) {
    throw "Qt MSVC kit not found at '$QtPrefix'. Pass -QtPrefix C:\Qt\<ver>\msvc2022_64"
}

# 1. Configure & build GD-GCS.exe (QGC v5.1 + GD-GCS custom overlay)
if (-not (Test-Path (Join-Path $QgcDir "CMakeLists.txt"))) {
    Write-Host "Cloning QGroundControl Stable_V5.1..." -ForegroundColor Yellow
    git clone --depth 1 --branch Stable_V5.1 https://github.com/mavlink/qgroundcontrol.git $QgcDir
}

$OverlayDir = Join-Path $Root "qgc-overlay"
if (Test-Path $OverlayDir) {
    Write-Host "Applying qgc-overlay to qgroundcontrol/..." -ForegroundColor Yellow
    Copy-Item -Path (Join-Path $OverlayDir "*") -Destination $QgcDir -Recurse -Force
}

$CmakeArgs = @(
    "-B", $BuildDir,
    "-S", $QgcDir,
    "-G", "Ninja",
    "-DCMAKE_BUILD_TYPE=Release",
    "-DCMAKE_PREFIX_PATH=$QtPrefix",
    "-DQGC_CUSTOM_DIR=custom",
    "-DQGC_QT_MINIMUM_VERSION=6.10.0"
)
if ($env:CPM_SOURCE_CACHE) {
    $CmakeArgs += "-DCPM_SOURCE_CACHE=$env:CPM_SOURCE_CACHE"
}
# CMake 4.1+ sets CMP0194 NEW (rejecting cl.exe as ASM compiler), which breaks zstd 1.5.7
# even though zstd defines ZSTD_DISABLE_ASM on MSVC. Pass cl.exe explicitly if present.
$ClCmd = Get-Command cl.exe -ErrorAction SilentlyContinue
if ($ClCmd) {
    $CmakeArgs += "-DCMAKE_ASM_COMPILER=$($ClCmd.Source.Replace('\','/'))"
}

cmake @CmakeArgs

cmake --build $BuildDir --parallel

# 2. Prepare distributable folder
if (Test-Path $DistDir) { Remove-Item -Recurse -Force $DistDir }
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

$Exe = Get-ChildItem -Path $BuildDir -Filter "GD-GCS.exe" -Recurse | Select-Object -First 1
if (-not $Exe) { throw "GD-GCS.exe not found under $BuildDir" }
Copy-Item $Exe.FullName -Destination (Join-Path $DistDir "GD-GCS.exe")

# 3. Deploy Qt runtime DLLs and QML imports
$WinDeployQt = Join-Path $QtPrefix "bin\windeployqt.exe"
if (Test-Path $WinDeployQt) {
    & $WinDeployQt --release --qmldir (Join-Path $QgcDir "src") (Join-Path $DistDir "GD-GCS.exe")
} else {
    Write-Warning "windeployqt.exe not found at $WinDeployQt - copy Qt DLLs manually."
}

# 3b. Deploy GStreamer runtime DLLs & plugins (required by GD-GCS.exe on Windows)
$CacheFile = Join-Path $BuildDir "CMakeCache.txt"
$GstRoot = $null
if (Test-Path $CacheFile) {
    $GstLine = Select-String -Path $CacheFile -Pattern "^GStreamer_ROOT_DIR:(?:PATH|STRING)=(.+)$" | Select-Object -First 1
    if ($GstLine) { $GstRoot = $GstLine.Matches[0].Groups[1].Value.Trim() }
}
if ($GstRoot -and (Test-Path (Join-Path $GstRoot "bin"))) {
    Write-Host "Deploying GStreamer DLLs from $GstRoot..." -ForegroundColor Yellow
    Copy-Item -Path (Join-Path $GstRoot "bin\*.dll") -Destination $DistDir -Force
    $GstPlugins = Join-Path $GstRoot "lib\gstreamer-1.0"
    if (Test-Path $GstPlugins) {
        $GstPluginDest = Join-Path $DistDir "lib\gstreamer-1.0"
        New-Item -ItemType Directory -Force -Path $GstPluginDest | Out-Null
        Copy-Item -Path (Join-Path $GstPlugins "*.dll") -Destination $GstPluginDest -Force
    }
} else {
    Write-Warning "GStreamer_ROOT_DIR not found in CMakeCache.txt - GD-GCS.exe may fail to launch if GStreamer DLLs are missing."
}

# 4. Build & copy ND401 bridge
$BridgeDist = Join-Path $DistDir "bridge"
if (-not $SkipBridgeBuild) {
    Push-Location (Join-Path $Root "bridge")
    cmd /c build_bridge_windows.bat
    Pop-Location
    $BuiltBridge = Join-Path $Root "bridge\dist\bridge"
    Copy-Item -Recurse -Force $BuiltBridge $BridgeDist
} else {
    New-Item -ItemType Directory -Force -Path $BridgeDist | Out-Null
    Copy-Item (Join-Path $Root "bridge\bridge.py") $BridgeDist
    $CfgSrc = if (Test-Path (Join-Path $Root "bridge\config.json")) { Join-Path $Root "bridge\config.json" } else { Join-Path $Root "bridge\config.example.json" }
    if (Test-Path $CfgSrc) { Copy-Item $CfgSrc (Join-Path $BridgeDist "config.json") }
}

# 5. Copy DEM terrain tiles (35 Korean 1x1 deg .tdm + index.json)
Copy-Item -Recurse -Force (Join-Path $Root "terrain") (Join-Path $DistDir "terrain")

Write-Host "`n=== Build complete: $DistDir ===" -ForegroundColor Green
Write-Host "Run: $DistDir\GD-GCS.exe"
