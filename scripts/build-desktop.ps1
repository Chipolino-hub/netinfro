. "$PSScriptRoot\common.ps1"
Invoke-Checked $Python @('-m','pip','install','-r','requirements-build.txt')
Invoke-Checked $Python @('-m','PyInstaller','--noconfirm','--windowed','--onedir','--name','NetInfra',
    '--icon','desktop/netinfra.ico','--add-data','desktop/theme.qss:desktop',
    '--add-data','desktop/chevron.svg:desktop','desktop/__main__.py')
