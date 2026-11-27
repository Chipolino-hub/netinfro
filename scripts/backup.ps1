param([ValidateSet('netinfra_dev','netinfra_test','netinfra_demo')][string]$Database='netinfra_dev')
. "$PSScriptRoot\common.ps1"
Invoke-Checked $Python @('-m','scripts.archive','backup',$Database,'--docker',$Docker)
