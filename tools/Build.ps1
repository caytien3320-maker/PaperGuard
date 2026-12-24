[CmdletBinding()]
param()
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$fx=Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$compile=Join-Path $fx csc.exe
$refs=@('System.dll','System.Core.dll','System.Web.Extensions.dll','System.Xaml.dll','System.Windows.Forms.dll','System.Drawing.dll')
$refs+=@("$fx\WPF\PresentationCore.dll","$fx\WPF\PresentationFramework.dll","$fx\WPF\WindowsBase.dll")
$source=Get-ChildItem -LiteralPath (Join-Path $root 'desktop') -Filter '*.cs' -File
$argsC=@('/nologo','/codepage:65001','/target:winexe','/platform:x64','/optimize+',"/out:$root\PaperGuard.exe")
$ico=Join-Path $root 'desktop\PaperGuard.ico'
if(Test-Path -LiteralPath $ico){$argsC+="/win32icon:$ico"}
foreach($r in $refs){$argsC+="/r:$r"}
& $compile @argsC @($source.FullName)
if($LASTEXITCODE -ne 0){throw 'Compile failed'}
