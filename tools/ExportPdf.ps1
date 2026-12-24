#requires -Version 7.0
<#
.SYNOPSIS
仅在隔离会话内，将经授权的本地 DOCX 副本只读导出为新的 PDF。
.DESCRIPTION
独立的可选 Word 适配器。默认不启动 Word。真实材料只应在已由用户确认禁止网络、
云同步、剪贴板共享、外部加载项及日志回传的一次性本地环境内使用。网络接口检查不能
证明隔离，无法确认时不要传入 IsolatedSessionConfirmed。Word 可能在本地保留临时文件。
SyntheticTest 只接受发布时固定指纹的合成样例，用于无私稿的独立验证。此例外不能处理其他材料。
.EXAMPLE
pwsh -NoProfile -STA -File ./tools/ExportPdf.ps1 -InputPath ./examples/合成论文.docx -OutputPath ./预览.pdf -SyntheticTest
#>
[CmdletBinding(DefaultParameterSetName = 'Isolated')]
param(
    [Parameter(Mandatory)][string]$InputPath,
    [Parameter(Mandatory)][string]$OutputPath,
    [Parameter(ParameterSetName = 'Synthetic')][switch]$SyntheticTest,
    [Parameter(ParameterSetName = 'Isolated')][switch]$IsolatedSessionConfirmed
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$syntheticHash = 'B3EEB78BF0DB276AFC0D48A105B7407B978523AE89B03CC9C59FEABF0B9E7FF6'
if (!$IsWindows -or [Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') {
    throw '需要 Windows 及 PowerShell 7 的 -STA 会话。'
}
if (!$SyntheticTest -and !$IsolatedSessionConfirmed) {
    throw '默认停用 Word。须先在独立的无网络、无同步、无回传环境内确认隔离。'
}

function Assert-PaperGuardNetwork {
    if ($SyntheticTest) { return }
    $interfaces = [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()
    foreach ($item in $interfaces) {
        if ($item.NetworkInterfaceType -ne 'Loopback' -and $item.OperationalStatus -eq 'Up') {
            throw '检测到活动网络接口，已停用真实材料导出。'
        }
    }
    if ([Net.NetworkInformation.NetworkInterface]::GetIsNetworkAvailable()) {
        throw '无法确认离线状态。'
    }
}

function Get-PaperGuardLocalPath([string]$Name) {
    if ($Name -match '^[\\/]{2}|^[A-Za-z]+::' -or $Name -match ':(?![\\/])') {
        throw '拒绝远程路径或非普通文件。'
    }
    $absolute = [IO.Path]::GetFullPath($Name, $PWD.ProviderPath)
    if ($absolute -notmatch '^[A-Za-z]:\\' -or [IO.DriveInfo]::new($absolute.Substring(0, 3)).DriveType -ne 'Fixed') {
        throw '仅允许本机固定磁盘。'
    }
    if ($absolute -match '(?i)\\(onedrive[^\\]*|dropbox|google drive|icloud[^\\]*|坚果云)(\\|$)') {
        throw '拒绝已知同步目录。'
    }
    $cursor = [IO.Path]::GetPathRoot($absolute)
    foreach ($part in $absolute.Substring($cursor.Length).Split('\')) {
        $cursor = [IO.Path]::Combine($cursor, $part)
        if (([IO.Directory]::Exists($cursor) -or [IO.File]::Exists($cursor)) -and
            ([IO.File]::GetAttributes($cursor) -band [IO.FileAttributes]::ReparsePoint)) {
            throw '拒绝目录联接、符号链接或云占位对象。'
        }
    }
    return $absolute
}

function Assert-PaperGuardDocument([IO.Stream]$Stream) {
    $Stream.Position = 0
    $archive = [IO.Compression.ZipArchive]::new($Stream, [IO.Compression.ZipArchiveMode]::Read, $true)
    try {
        if ($archive.Entries.Count -gt 10000 -or !$archive.GetEntry('word/document.xml')) {
            throw 'DOCX 结构不适用。'
        }
        $settings = [Xml.XmlReaderSettings]::new()
        $settings.DtdProcessing = [Xml.DtdProcessing]::Prohibit
        $settings.XmlResolver = $null
        $settings.MaxCharactersInDocument = 33554432
        $seen = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
        $total = 0L
        foreach ($entry in $archive.Entries) {
            $name = $entry.FullName
            $total += $entry.Length
            if ($total -gt 536870912 -or !$seen.Add($name) -or
                $name -match '(?i)(^/|\.\./|\\|vba|activex|embeddings|webextensions|customUI|\.bin$)') {
                throw '包含重复部件、主动内容或体积过大。'
            }
            if ($name -notmatch '\.(xml|rels)$') { continue }
            $streamPart = $entry.Open()
            $reader = $null
            try {
                $reader = [Xml.XmlReader]::Create($streamPart, $settings)
                $codes = [Text.StringBuilder]::new()
                $insideCode = $false
                while ($reader.Read()) {
                    if ($reader.NodeType -eq 'Element') {
                        $tag = $reader.LocalName
                        if ($tag -eq 'Relationship' -and
                            ($reader.GetAttribute('TargetMode') -eq 'External' -or
                             $reader.GetAttribute('Target') -match '^(?:[a-z]+:|[/\\]{2})')) {
                            throw '不允许外部关系。'
                        }
                        if ($tag -in 'altChunk','object','OLEObject','attachedTemplate','updateFields' -or
                            $reader.GetAttribute('ContentType') -match 'macroEnabled|vbaProject') {
                            throw '存在嵌入对象、动态模板或打开时刷新域设置。'
                        }
                        if ($tag -in 'instrText','delInstrText') { $insideCode = !$reader.IsEmptyElement }
                        if ($tag -eq 'fldSimple') {
                            [void]$codes.Append($reader.GetAttribute('instr', 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'))
                        }
                        if ($tag -in 'fldSimple','fldChar') { [void]$codes.Append(' ') }
                    } elseif ($reader.NodeType -eq 'EndElement' -and $reader.LocalName -in 'instrText','delInstrText') {
                        $insideCode = $false
                    } elseif ($insideCode -and $reader.HasValue) {
                        [void]$codes.Append($reader.Value)
                    }
                }
                if ($codes.ToString() -match '(?i)\b(DDEAUTO|DDE|INCLUDETEXT|INCLUDEPICTURE|LINK|IMPORT|DATABASE|MACROBUTTON|HYPERLINK)\b') {
                    throw '存在外链域或主动域。'
                }
            } finally {
                if ($reader) { $reader.Dispose() }
                $streamPart.Dispose()
            }
        }
    } finally {
        $archive.Dispose()
        $Stream.Position = 0
    }
}

Assert-PaperGuardNetwork
$source = Get-PaperGuardLocalPath $InputPath
$dest = Get-PaperGuardLocalPath $OutputPath
if ([IO.Path]::GetExtension($source) -ne '.docx' -or [IO.Path]::GetExtension($dest) -ne '.pdf' -or
    ![IO.File]::Exists($source) -or ![IO.Directory]::Exists([IO.Path]::GetDirectoryName($dest)) -or
    [IO.File]::Exists($dest) -or [IO.Directory]::Exists($dest)) {
    throw '必须使用已有 DOCX 和已有本地目录中的新 PDF 路径。'
}
$stage = [IO.Path]::Combine([IO.Path]::GetDirectoryName($dest), ([guid]::NewGuid().ToString('N') + '.pdf'))
$word = $doc = $documents = $options = $locked = $null
$saved = @{}
$phase = '锁定并核验输入'
$ready = $false
try {
    $locked = [IO.File]::Open($source, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $hash = (Get-FileHash -InputStream $locked -Algorithm SHA256).Hash
    if ($SyntheticTest -and $hash -ne $syntheticHash) { throw '非固定合成样例。' }
    $phase = '筛查外链、主动内容和外部对象'
    Assert-PaperGuardDocument $locked
    $phase = '确认系统没有其他 Word 实例'
    if ([Diagnostics.Process]::GetProcessesByName('WINWORD').Length -ne 0) { throw 'Word 正在运行。' }
    Assert-PaperGuardNetwork
    $phase = '创建专用 Word 实例'
    # 只请求新的 COM 自动化服务器。禁止 GetActiveObject 和附着用户会话。
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $word.AutomationSecurity = 3
    $documents = $word.Documents
    $options = $word.Options
    $phase = '确认独占 Word 会话、宏策略及加载项'
    if ($documents.Count -ne 0 -or [Diagnostics.Process]::GetProcessesByName('WINWORD').Length -ne 1 -or
        $word.AutomationSecurity -ne 3) { throw 'Word 会话状态不可用。' }
    if (!$SyntheticTest) {
        foreach ($addin in $word.COMAddIns) { if ($addin.Connect) { throw '检测到活动 COM 加载项。' } }
        foreach ($addin in $word.AddIns) { if ($addin.Installed) { throw '检测到活动 Word 加载项。' } }
    }
    $phase = '停用链接及打印时域刷新'
    foreach ($key in 'UpdateLinksAtOpen','UpdateLinksAtPrint','UpdateFieldsAtPrint') {
        $saved[$key] = $options.$key
        $options.$key = $false
        if ($options.$key) { throw 'Word 无法关闭刷新。' }
    }
    Assert-PaperGuardNetwork
    $phase = '只读打开 DOCX'
    # ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False
    $doc = $documents.Open($source, $false, $true, $false)
    if (!$doc.ReadOnly -or $documents.Count -ne 1) { throw '无法确认文档只读状态。' }
    $phase = '生成本地 PDF'
    if ([IO.File]::Exists($stage)) { throw '临时文件已存在。' }
    # wdExportFormatPDF, wdExportOptimizeForPrint, wdExportAllDocument, wdExportDocumentContent,
    # IncludeDocProps=False, KeepIRM=True, wdExportCreateHeadingBookmarks, DocStructureTags=True.
    $doc.ExportAsFixedFormat($stage, 17, $false, 0, 0, 1, 1, 0, $false, $true, 1, $true, $true, $false)
    $phase = '确认 PDF 文件头及输入指纹'
    $header = [IO.File]::OpenRead($stage)
    try {
        $bytes = [byte[]]::new(5)
        if ($header.Read($bytes, 0, 5) -ne 5 -or [Text.Encoding]::ASCII.GetString($bytes) -ne '%PDF-') {
            throw '导出物格式不正确。'
        }
    } finally { $header.Dispose() }
    $locked.Position = 0
    if ((Get-FileHash -InputStream $locked -Algorithm SHA256).Hash -ne $hash) { throw '输入指纹变化。' }
    Assert-PaperGuardNetwork
    $ready = $true
} catch {
    throw "导出已停止，未交付 PDF。请核对步骤「$phase」。"
} finally {
    $closeFailed = $false
    if ($null -ne $doc) {
        try { $doc.Close(0) } catch { $closeFailed = $true }
    }
    foreach ($key in $saved.Keys) {
        try { $options.$key = $saved[$key] } catch { $closeFailed = $true }
    }
    if ($null -ne $word) {
        try {
            if ($null -ne $documents -and $documents.Count -gt 0) {
                $closeFailed = $true  # 不关闭任何未经本脚本打开的文档。
            } else {
                $word.Quit(0)
            }
        } catch { $closeFailed = $true }
    }
    foreach ($obj in $doc,$documents,$options,$word) {
        if ($null -ne $obj -and [Runtime.InteropServices.Marshal]::IsComObject($obj)) {
            [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($obj)
        }
    }
    if ($locked) { $locked.Dispose() }
    if ((!$ready -or $closeFailed) -and [IO.File]::Exists($stage)) { [IO.File]::Delete($stage) }
    if ($closeFailed) { throw 'Word 关闭或选项恢复异常，未交付。请在本机复核。' }
}
try {
    [IO.File]::Move($stage, $dest)
} catch {
    if ([IO.File]::Exists($stage)) { [IO.File]::Delete($stage) }
    throw '目标位置不可用，未覆盖已有文件。'
}
Write-Output 'Word 已生成新 PDF，输入指纹保持一致。尚需核对分页、字体和可见内容。'
