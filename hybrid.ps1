# Keep query strings (especially '&') out of cmd.exe's second argument parse.
$pythonPath = Join-Path $PSScriptRoot '.runtime\envs\core\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    Write-Error 'Run .\setup.ps1 with PowerShell 7 first.'
    exit 2
}
# PowerShell parses unquoted comma lists for --at and --sites as arrays.
$cliArguments = foreach ($value in $args) {
    if ($value -is [array]) { $value -join ',' } else { $value }
}
& $pythonPath -I -B -X utf8 -m hybrid @cliArguments
exit $LASTEXITCODE
