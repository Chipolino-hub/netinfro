param([ValidateSet('netinfra_dev','netinfra_demo','netinfra_test')][string]$Database='netinfra_dev')
. "$PSScriptRoot\common.ps1"
Invoke-Checked $Docker @('compose','up','-d','--wait','db')
$env:DB_NAME = $Database
Invoke-Checked $Python @('-m','waitress','--listen=127.0.0.1:8000','--call','app:create_app')
