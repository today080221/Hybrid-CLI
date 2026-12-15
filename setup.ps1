#Requires -Version 7.0
$ErrorActionPreference='Stop'
$previousCache = $env:UV_CACHE_DIR
$previousDownload = $env:UV_PYTHON_DOWNLOADS
try {
    $env:UV_CACHE_DIR=Join-Path $PSScriptRoot '.runtime/uv-cache'
    $env:UV_PYTHON_DOWNLOADS='never'
    $script=Join-Path $PSScriptRoot 'scripts/setup.py'
    $bootstrap = & uv --no-config python find 3.13
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.13 and uv before running setup.' }
    & $bootstrap -B -I -X utf8 $script @args
    if ($LASTEXITCODE -ne 0) { throw "Setup failed ($LASTEXITCODE)" }
} finally {
    $env:UV_CACHE_DIR = $previousCache
    $env:UV_PYTHON_DOWNLOADS = $previousDownload
}
