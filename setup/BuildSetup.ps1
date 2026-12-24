# From the repository root, run .\setup\BuildSetup.ps1
$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath([IO.Path]::Combine($PSScriptRoot,'..'))
$source = [IO.Path]::Combine($PSScriptRoot, 'Setup.cs')
$lock = [IO.Path]::Combine($repo, 'runtime-lock.json')
$output = [IO.Path]::Combine($repo, 'Setup.exe')
$compiler = [IO.Path]::Combine($env:WINDIR, 'Microsoft.NET', 'Framework64', 'v4.0.30319', 'csc.exe')
foreach ($file in @($compiler,$source,$lock)) {
    if (-not [IO.File]::Exists($file)) { throw "Missing build input: $file" }
}
$flags = @(
    '/nologo','/target:winexe','/platform:x64','/langversion:5','/codepage:65001','/optimize+',
    '/r:System.dll','/r:System.Core.dll','/r:System.Drawing.dll','/r:System.Windows.Forms.dll',
    '/r:System.IO.Compression.dll','/r:System.Web.Extensions.dll',
    "/resource:$lock,runtime-lock.json", "/out:$output", $source
)
& $compiler @flags
if ($LASTEXITCODE -ne 0 -or -not [IO.File]::Exists($output)) { throw 'Setup.exe build failed.' }
Write-Output "Built $output"
