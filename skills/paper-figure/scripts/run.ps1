# Launch a separate visible console. No document path enters the host conversation.
[CmdletBinding()] param()
$ErrorActionPreference='Stop'
$skillDir=Split-Path -Parent $PSScriptRoot
$name=Split-Path -Leaf $skillDir
if($name -notmatch '^paper-[a-z-]+$'){throw 'Unexpected skill directory.'}
$engine=Join-Path (Split-Path -Parent $skillDir) 'paper-guard\scripts\engine'
$python=Join-Path $engine 'runtime\python.exe'
if(!(Test-Path -LiteralPath $python -PathType Leaf) -or !(Test-Path -LiteralPath (Join-Path $engine 'core\main.py') -PathType Leaf)){
    throw 'Use the complete PaperGuard Skills release from GitHub, including the shared paper-guard engine.'
}
Start-Process -FilePath $python -WorkingDirectory $engine -WindowStyle Normal -ArgumentList @('-I','-B','-X','utf8','console.py','--skill',$name)
