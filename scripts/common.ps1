$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path $PSScriptRoot -Parent
Set-Location -LiteralPath $ProjectRoot
$DockerCommand = Get-Command docker.exe -ErrorAction SilentlyContinue
$Docker = if ($DockerCommand) { $DockerCommand.Source } else { Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe' }
$Python = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$env:Path = (Split-Path $Docker -Parent) + ';' + $env:Path
function Invoke-Checked($Program, [string[]]$Arguments) {
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Command failed ($LASTEXITCODE): $Program" }
}
