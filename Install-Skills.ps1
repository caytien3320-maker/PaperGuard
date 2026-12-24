# Install all 19 skill directories as a set without replacing existing directories.
[CmdletBinding()]
param([string]$Target)
$ErrorActionPreference='Stop'
if(!$Target){
    $base=if($env:CODEX_HOME){$env:CODEX_HOME}else{Join-Path $HOME '.codex'}
    $Target=Join-Path $base 'skills'
}
if($Target -notmatch '^[A-Za-z]:[\\/]' -or $Target -match ':[^\\/]|:.+:'){throw 'Choose a local absolute path for the skills root.'}
$Target=[IO.Path]::GetFullPath($Target)
if($Target -eq [IO.Path]::GetPathRoot($Target) -or [IO.DriveInfo]::new([IO.Path]::GetPathRoot($Target)).DriveType -ne 'Fixed'){throw 'Choose a folder on a local fixed drive.'}
function Assert-PaperGuardLocal([string]$path){
    for($p=$path;$p;$p=[IO.Path]::GetDirectoryName($p)){
        if(([IO.Directory]::Exists($p) -or [IO.File]::Exists($p)) -and ([IO.File]::GetAttributes($p) -band [IO.FileAttributes]::ReparsePoint)){throw 'Redirected folders are not supported.'}
    }
}
Assert-PaperGuardLocal $Target
Assert-PaperGuardLocal $PSScriptRoot
if(!(Test-Path -LiteralPath "$PSScriptRoot\manifest.json")){throw 'Install from the Skills release ZIP, not the repository source archive.'}
& "$PSScriptRoot\Verify.ps1"
$m=Get-Content -LiteralPath "$PSScriptRoot\manifest.json" -Raw -Encoding UTF8|ConvertFrom-Json
if($m.edition -ne 'Skills'){throw 'Expected a Skills release.'}
$prefix='skills/paper-guard/scripts/engine/runtime/'
$runtimeFiles=@()
if($m.mode -eq 'setup'){
    $receipt=Join-Path $PSScriptRoot ($prefix+'installed.json')
    if(![IO.File]::Exists($receipt)){throw 'Run Setup.exe once to prepare the local engine first.'}
    $runtimeMap=Get-Content -LiteralPath $receipt -Encoding UTF8 -Raw|ConvertFrom-Json
    foreach($item in $runtimeMap.files){
        $rel=$item.path.Replace('\','/')
        if($rel -match '(^/|:|\.\.)'){throw 'Invalid runtime file path.'}
        $runtimeFiles+=[pscustomobject]@{path=$prefix+$rel;sha256=$item.sha256}
    }
    if($runtimeFiles.Count -lt 100 -or ($prefix+'python.exe') -notin $runtimeFiles.path){throw 'Incomplete runtime.'}
    $runtimeFiles+=[pscustomobject]@{path=$prefix+'installed.json';sha256=(Get-FileHash -LiteralPath $receipt).Hash}
}
$names=@($m.files|Where-Object {$_.path -match '^skills/paper-[a-z-]+/SKILL\.md$'}|ForEach-Object {$_.path.Split('/')[1]}|Sort-Object -Unique)
if($names.Count -ne 19 -or 'paper-guard' -notin $names){throw 'Incomplete Skills archive.'}
foreach($name in $names){
    if(Test-Path -LiteralPath (Join-Path $Target $name)){throw ('Existing skill preserved: '+$name+'. No changes made. Use a different -Target or run the portable console.')}
}
$pending=Join-Path $Target ('.pg-'+[guid]::NewGuid().ToString('N').Substring(0,10))
[void][IO.Directory]::CreateDirectory($pending)
$committed=@()
try {
    foreach($f in @($m.files)+$runtimeFiles){
        if(!$f.path.StartsWith('skills/')){continue}
        $n=$f.path.Split('/')[1]
        if($n -notin $names){throw 'Unexpected skill path.'}
        $rel=$f.path.Substring(7)
        $dest=[IO.Path]::GetFullPath([IO.Path]::Combine($pending,$rel))
        if(!$dest.StartsWith($pending+'\',[StringComparison]::OrdinalIgnoreCase)){throw 'Path outside stage.'}
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($dest))
        [IO.File]::Copy((Join-Path $PSScriptRoot $f.path),$dest,$false)
        if((Get-FileHash -LiteralPath $dest).Hash -ne $f.sha256){throw 'Staging verification failed.'}
    }
    foreach($name in $names){
        $src=Join-Path $pending $name
        $dest=Join-Path $Target $name
        Assert-PaperGuardLocal $src
        Assert-PaperGuardLocal $Target
        [IO.Directory]::Move($src,$dest)
        $committed+=$name
    }
} catch {
    foreach($name in $committed){
        $src=Join-Path $Target $name
        Assert-PaperGuardLocal $src
        [IO.Directory]::Move($src,(Join-Path $pending $name))
    }
    throw
}
[IO.Directory]::Delete($pending,$false)
Write-Output 'Installed 19 local skills. Open a new Codex conversation and invoke $paper-guard.'
