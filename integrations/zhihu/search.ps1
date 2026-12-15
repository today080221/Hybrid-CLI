#Requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Adapter,
    [Parameter(Mandatory)][ValidateSet('zhihu_search')][string]$Server,
    [Parameter(Mandatory)][string]$Query,
    [Parameter(Mandatory)][ValidateRange(1,20)][int]$Count
)

# A hidden Windows console can default to a legacy codepage. Match the UTF-8 reader.
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
& $Adapter -Server $Server -Query $Query -Count $Count
