<#
.SYNOPSIS
Activates the project's Python virtual environment and starts the
workflow_scriber interactive shell (record / review / approve / replay).

USAGE
    .\run-workflow-scriber.ps1
    . .\run-workflow-scriber.ps1   # dot-source to keep the venv active in this session
#>

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

# Resolve everything relative to this script so it works from any directory.
Set-Location -LiteralPath $PSScriptRoot

$venvDir    = Join-Path -Path $PSScriptRoot -ChildPath '.venv'
$venvPython = Join-Path -Path $venvDir -ChildPath 'Scripts\python.exe'
$activate   = Join-Path -Path $venvDir -ChildPath 'Scripts\Activate.ps1'

if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    throw "Virtual environment not found: $venvPython`nCreate it with: python -m venv .venv"
}

$pythonCmd = $venvPython

# Try real activation first (dot-source so it sticks when this file is dot-sourced).
if (Test-Path -LiteralPath $activate -PathType Leaf) {
    try {
        . $activate
        $activated = (Get-Command -Name python -ErrorAction SilentlyContinue).Source
        if ($activated -and $activated.StartsWith($venvDir, [System.StringComparison]::OrdinalIgnoreCase)) {
            $pythonCmd = $activated
        }
    }
    catch {
        Write-Warning "Could not dot-source Activate.ps1 ($($_.Exception.Message)). Using $venvPython directly."
        $pythonCmd = $venvPython
    }
}
else {
    Write-Warning "Activate.ps1 not found. Using $venvPython directly."
}

Write-Host "Starting workflow_scriber with $pythonCmd ..."
& $pythonCmd -m workflow_scriber.shell

if ($LASTEXITCODE -ne 0) {
    Write-Warning "workflow_scriber exited with code $LASTEXITCODE."
}

# Intentionally no `exit`: dot-sourcing this file must not close the caller's session.
