# PaperGuard Skills · 19 个本机论文工具

**工作台 `$paper-guard` 加上 18 个专项入口**。包含独立排版引擎，无需安装 PaperGuard 桌面版。文件在本机终端选取，启动命令不接收论文路径。

## 安装与试用

1. 在 Windows x64 本机完整解压到短路径，例如 `C:\PG\Skills`。请勿安装到网络或同步位置。
2. 包内有 `Setup.exe` 时先双击，确认安装程序从 Python.org 和 PyPI 文件站下载并校验依赖。无需把论文放进软件目录。离线版已带运行环境，可以跳过。
3. 在解压后的根目录打开 PowerShell。可以先用合成示例自检。

~~~powershell
& .\skills\paper-guard\scripts\engine\runtime\python.exe -I -B -X utf8 .\skills\paper-guard\scripts\engine\console.py --self-test
~~~

4. 选择其中一种用法。直接体验可运行 `& .\skills\paper-guard\scripts\run.ps1`。接入 Codex 可运行以下命令，再开启新的对话。

~~~powershell
.\Install-Skills.ps1
~~~

安装器检查包内文件，默认复制到当前 Codex 技能目录，遇到同名目录会停止，不覆盖旧版本。需要自选根目录时使用 `-Target` 加本机绝对路径。该目录还须由客户端配置为可发现的技能目录。19 个目录共用 `paper-guard` 下的引擎，请一起安装。若组织策略禁止脚本，请使用下方直接命令或联系管理员，勿降低全局保护。

~~~powershell
& .\skills\paper-guard\scripts\engine\runtime\python.exe -I -B -X utf8 .\skills\paper-guard\scripts\engine\console.py --skill paper-guard
~~~

## 可以这样说

- `$paper-guard 打开本地论文工作台。`
- `$paper-format 我有 Word 原稿和一篇双栏 PDF，准备生成单栏稿。`
- `$paper-figure 检查图片按排版尺寸计算的有效 DPI。`
- `$paper-compare 对比两个版本的文档结构。`

作者在独立可见的本机终端选择原稿、可选的样刊、目标期刊、离线指南与输出位置，核对后输入「执行」。菜单输入 q 退出。默认离线，凡需核对官网请自行保存公开指南后导入。只使用内置索引和本地文件，未使用远程模型或联网爬取论文。

样稿在 `skills/paper-guard/scripts/engine/examples`。可用「单栏原稿.docx」和「双栏样刊.pdf」验证。专项检查是本地规则提示，不能替代学术评审。请在 Word 中复核分页、文本、公式和动态域，所有副本与报告均按私稿管理。

## 数据边界

不要在聊天中上传论文或粘贴路径。请在普通本机控制台使用。不要通过共享终端、管道或重定向传输私稿。对话客户端独立处理你主动提交的消息。PaperGuard 无法隔离其他应用、屏幕采集、操作系统缓存或云同步。所有文件结果由作者管理。若需报告问题，只提供合成复现步骤。
