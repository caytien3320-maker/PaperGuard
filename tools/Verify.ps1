# Verify only files in a previously trusted extracted release.
[CmdletBinding()]param()
$ErrorActionPreference='Stop'
$dir=[IO.Path]::GetFullPath($PSScriptRoot)
$manifest=Get-Content -LiteralPath (Join-Path $dir 'manifest.json') -Raw -Encoding UTF8|ConvertFrom-Json
if($manifest.app -ne 'PaperGuard' -or $manifest.files.Count -lt 20){throw 'Invalid PaperGuard manifest.'}
foreach($file in $manifest.files){
    $p=[IO.Path]::GetFullPath([IO.Path]::Combine($dir,$file.path))
    if(!$p.StartsWith($dir+'\',[StringComparison]::OrdinalIgnoreCase) -or $file.path -match '(:|\.\.)'){throw 'Unexpected path.'}
    if(![IO.File]::Exists($p) -or ([IO.File]::GetAttributes($p) -band [IO.FileAttributes]::ReparsePoint)){throw ('Missing or redirected file: '+$file.path)}
    if((Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash -ne $file.sha256){throw ('Changed file: '+$file.path)}
}
Write-Output ("Verified PaperGuard {0} {1} / {2} files." -f $manifest.edition,$manifest.version,$manifest.files.Count)
