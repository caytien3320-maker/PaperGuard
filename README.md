<p align="center"><img src="assets/cover.svg" width="100%" alt="PaperGuard · 期刊投稿排版工具，Windows 桌面版与 19 个 Codex Skills"></p>

<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a>　 /　<a href="https://github.com/caytien3320-maker/PaperGuard/releases/latest">最新发布</a>　 /　<a href="tools/JournalSources.md">期刊目录</a>　 /　<a href="https://github.com/caytien3320-maker/PaperGuard/issues/new?template=journal.md">申请收录期刊</a></p>

# 双栏样刊，单栏投稿

**把你的 Word 原稿和一篇已发表的期刊 PDF 放进 PaperGuard，拿回一份可编辑的单栏投稿副本。** 没有样刊？填刊名、简称或 ISSN 也可以。未发表的原稿留在本机。

<p align="center"><a href="https://github.com/caytien3320-maker/PaperGuard/releases/download/v1.2.0/PaperGuard-Desktop-v1.2.0-Windows-x64.zip"><strong>↓ 下载 Windows 桌面版</strong></a>　　 <a href="https://github.com/caytien3320-maker/PaperGuard/releases/download/v1.2.0/PaperGuard-Skills-v1.2.0-Windows-x64.zip"><strong>↓ 下载 19 个 Codex Skills</strong></a>　　 <a href="examples/submission.pdf"><strong>预览排版结果 ↗</strong></a></p>

| 期刊给你的样刊 · PDF | 作者要交的副本 · DOCX |
| :---: | :---: |
| [![双栏模拟样刊](assets/journal.png)](examples/双栏样刊.pdf) | [![单栏 Word 投稿稿预览](assets/submission.png)](examples/submission.pdf) |
| 两栏正文，提供刊名和版式线索 | 单栏正文，保留作者自己的文字、图和表 |

两篇合成文章故意采用不同的题目。左边只提供线索，右边的文字和数据来自[这份 Word 原稿](examples/单栏原稿.docx)。可下载[排版后的 DOCX](examples/submission.docx) 自己对照。

## 选一个入口

| | [Windows 桌面版](https://github.com/caytien3320-maker/PaperGuard/releases/download/v1.2.0/PaperGuard-Desktop-v1.2.0-Windows-x64.zip) | [Codex Skills 版](https://github.com/caytien3320-maker/PaperGuard/releases/download/v1.2.0/PaperGuard-Skills-v1.2.0-Windows-x64.zip) |
|---|---|---|
| 适合 | 习惯拖放文件、在窗口中核对格式的作者 | 想从 Codex 快速启动排版或某一项检查的作者 |
| 第一次使用 | 解压，运行 `Setup.exe`，再打开 `PaperGuard.exe` | 解压，运行 `Setup.exe`，再执行 `.\Install-Skills.ps1` |
| 最快试用 | 点击 **试用双栏样刊** → **核对投稿要求** → **生成单栏稿** | 新对话输入 `$paper-guard 打开本地论文工作台` |
| 网络 | 排版离线，公开指南查询需另行确认 | 选稿和排版在本地终端进行，使用离线索引 |
| 详细操作 | [桌面说明](docs/Desktop.md) | [安装、免安装试用和自检](docs/Skills.md) |

两个版本独立运行，均面向 Windows x64，当前交互界面为中文。首次安装从 Python.org 和 PyPI 文件站下载[锁定的运行依赖](runtime-lock.json)，逐项核对 SHA-256。无需预装 Python 或提供 API Key。请使用 [Releases](https://github.com/caytien3320-maker/PaperGuard/releases/latest) 中的版本包，GitHub 生成的 Source code 压缩包用于开发。

## 为什么不直接照抄样刊？

读者看到的出版版面和编辑部接收的 Word 稿常有差异。例如 [PLOS ONE 的投稿指南](https://journals.plos.org/plosone/s/submission-guidelines)要求正文双倍行距、避免多栏。PaperGuard 把**原稿、样刊、投稿要求**分开显示，标出哪些参数来自指南，哪些来自本地模板或通用预设。

![本地识别样刊、期刊和单栏投稿要求](assets/journal-check.png)

- **先看依据。** 按原稿中的明确标记、样刊刊头或 ISSN 查本地目录。18 个官网入口中有 17 个核实了部分规则。刊名冲突时请选定目标。还可导入保存的 TXT、HTML 或文字版 PDF 指南。
- **只动授权范围。** 输出新文件，按节确认单栏，重新读取副本检查正文、表格、公式和嵌入资源。复杂域或受保护段落可能原样保留。关闭 L1 文献整理可保留文末条目文字。
- **看得见的检查。** 按实际排版尺寸算有效 DPI，检查引用编号、图表题注和交叉引用。重采样需明确选择，另存图件，不增加真实细节。
- **失败有记录。** 核验失败的候选文件会隔离，最多三轮重试。仍未通过时不发布正式副本。分页、目录、页码和插件可编辑性需在本机 Word 复核。

<details>
<summary><b>展开查看全部 19 个 Skills</b></summary>

| 任务 | 可用入口 |
|---|---|
| 工作台与排版 | `$paper-guard` · `$paper-template` · `$paper-format` |
| 引文与参考文献 | `$paper-reference` · `$paper-ref-check` |
| 图表与公式 | `$paper-figure` · `$paper-table` · `$paper-equation` |
| 论文检查 | `$paper-language` · `$paper-data-check` · `$paper-statistics` · `$paper-logic` |
| 投稿准备 | `$paper-review` · `$paper-integrity` · `$paper-blind` · `$paper-submission` |
| 版本与隐私 | `$paper-compare` · `$paper-privacy` · `$paper-recovery` |

只想查图，试试 `$paper-figure 帮我在本机检查每张图的有效 DPI`。在新开的本机终端选择文件。无需把文档路径发给聊天助手。

</details>

## 把私稿留在本机

> **请勿把未发表的论文、真实文件路径、日志或核验报告贴到聊天或 GitHub Issue。** 遇到问题时，请先用仓库中的合成稿复现。

排版引擎拒绝 Python 网络和外部命令，屏蔽常见同步路径、活动外链和宏。它不能替你隔离操作系统、其他应用或云同步。报告和快照也可能含论文信息。选择可信的本机目录，投稿前核对期刊要求。若指南明确要求双栏，程序会标出冲突，整稿输出仍按单栏处理。

[验证与构建方法](docs/Development.md) · [已核对的投稿要求](tools/JournalSources.md) · [使用与分发说明](NOTICE.md)

## 让下一位作者少翻几页指南

如果 PaperGuard 帮你省下了一次手工排版，欢迎点右上角的 **Star**，方便下次投稿时找回来。你也可以[提交一本期刊的公开作者指南](https://github.com/caytien3320-maker/PaperGuard/issues/new?template=journal.md)，或用[合成示例反馈问题](https://github.com/caytien3320-maker/PaperGuard/issues/new?template=bug.md)。

[下载分享卡片](assets/share-card.png) · [打开桌面界面预览](assets/filled.png) · [查看核验结果示例](assets/result.png)
