# 构建、验证与边界

## 源码结构

| 目录 | 内容 |
|---|---|
| core | 本地排版、样刊识别、文献与图件检查、核验与隔离 |
| desktop | Windows WPF 窗口及本地进程桥接 |
| skills | 19 个 SKILL.md 和终端入口。所有技能共享 paper-guard 中的运行引擎 |
| setup | 首次启动依赖安装器，内嵌运行库清单 |
| tools | 打包、测试、指南索引与可选工具 |
| examples | 纯合成样稿、样刊、展示结果。不得在此目录加入私稿 |

## 发布构建

在干净的 Windows x64 检出目录操作。构建需要 .NET Framework 4.8 编译器、PowerShell 7 和 Python 3.12 或更高版本。源码归档不含运行库、安装器 EXE 或主程序 EXE。

~~~powershell
.\tools\Build.ps1
.\setup\BuildSetup.ps1
python -I -B -X utf8 .\tools\Package.py --out .\dist
~~~

输出目录须尚不存在。每个发行包都含独立清单。发布前请核实源码、运行依赖、示例文件和上游授权。使用可信来源获得的 SHA256SUMS.txt 验证 ZIP。不要在同一程序目录混装两个版本。

在两个新目录分别解压发布包。核实来源后各运行一次 Setup.exe，使用 [Python 3.14.11 Windows 嵌入包](https://www.python.org/downloads/release/python-31411/) 和 [固定的依赖列表](../runtime-lock.json)。仅安装程序需要下载依赖，不访问论文。桌面程序的 S1 公开指南查询另需单次授权。

## 运行测试

推送到 `main` 或打开拉取请求时，GitHub Actions 会在 Windows 上安装 [requirements.txt](../requirements.txt) 并运行 `tests` 里的核心自动化测试。本机也可以先安装同一份依赖，再运行：

~~~powershell
python -m pip install -r requirements.txt
python -I -B -X utf8 -m unittest discover -s tests -p 'test_*.py' -v
~~~

桌面包完成安装后，也可以在源码根目录用已初始化的运行环境测试。以下示例假定已解压并已初始化的桌面程序位于源码目录旁的 PaperGuard-Desktop。

~~~powershell
& ..\PaperGuard-Desktop\runtime\python.exe -I -B -X utf8 -m unittest discover -s tests -p 'test_*.py' -v
~~~

在已安装运行环境的 Skills 包根目录运行。

~~~powershell
Set-Location .\skills\paper-guard\scripts\engine
& .\runtime\python.exe -I -B -X utf8 .\console.py --self-test
& .\runtime\python.exe -I -B -X utf8 .\test_console.py -v
~~~

桌面控件回归使用 `PaperGuard.exe --render-test` 加一个已存在且为空的本机测试目录，写入合成示例的输出、截图和 desktop-test.txt。不要把测试目录放进 Git。命令行和终端历史可能保留路径，真实私稿请使用本机交互入口。

## 验证范围

1.2.0 在 Windows x64 验证。165 项核心与辅助工具测试、9 项交互测试，另有桌面控件和合成样稿自检。覆盖混合分节、单栏输出、刊名冲突、导入指南优先级、公式、域、图件、原稿指纹、错误输出隔离和快照恢复。合成 Word 副本曾由本机 Word 导出 PDF 逐页核对。不同字体、复杂排版、第三方管理器的动态可编辑性仍需用户复核。

测试集中的外部服务使用模拟数据。单次真实 PLOS ONE 指南查询曾因域名地址未通过公网保护检查而停止。不能保证所有期刊网站随时可访问，可用本地索引或导入保存的指南。不要关闭 TLS 或公网检查。

本机私用重建工具 BuildRuntime.ps1 使用另行提供且已配齐依赖的 CPython 3.12 x64。它不参加公开版的安装过程。公开版使用 runtime-lock.json 中的上游文件，不在本仓库重发这些运行库。
