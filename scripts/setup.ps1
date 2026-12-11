param([string]$PythonPath = 'python', [ValidateSet('netinfra_dev','netinfra_demo','netinfra_test')][string]$Database = 'netinfra_dev')
. "$PSScriptRoot\common.ps1"
if (-not (Test-Path $Python)) { Invoke-Checked $PythonPath @('-m','venv','.venv') }
Invoke-Checked $Python @('-m','pip','install','-r','requirements.txt')
Invoke-Checked $Python @('scripts/configure.py')
Invoke-Checked $Docker @('compose','up','-d','--wait','db')
Invoke-Checked $Python @('-m','scripts.manage','prepare',$Database)
if ($Database -eq 'netinfra_dev') { Invoke-Checked $Python @('-m','scripts.manage','prepare','netinfra_demo') }
