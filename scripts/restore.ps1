param([Parameter(Mandatory=$true)][string]$Dump)
. "$PSScriptRoot\common.ps1"
Invoke-Checked $Python @('-m','scripts.archive','restore',$Dump,'--docker',$Docker)
