. "$PSScriptRoot\common.ps1"
Invoke-Checked $Docker @('compose','up','-d','--wait','db')
Invoke-Checked $Python @('-m','scripts.manage','prepare','netinfra_test')
Invoke-Checked $Python @('-m','unittest','discover','-s','tests','-v')
