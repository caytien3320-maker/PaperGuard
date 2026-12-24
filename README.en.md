<p align="center"><img src="assets/cover.svg" width="100%" alt="PaperGuard. Format your manuscript. Keep it local."></p>

<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong>　 /　<a href="https://github.com/caytien3320-maker/PaperGuard/releases/latest">Releases</a>　 /　<a href="tools/JournalSources.md">Journal index</a>　 /　<a href="https://github.com/caytien3320-maker/PaperGuard/issues/new?template=journal.md">Suggest a journal</a></p>

# A two-column sample. A single-column Word draft.

**Give PaperGuard your DOCX and an example from the journal. Get back an editable submission copy.** You can also enter a journal name or ISSN without supplying a PDF. The manuscript stays on your computer.

<p align="center"><a href="https://github.com/caytien3320-maker/PaperGuard/releases/download/v1.2.0/PaperGuard-Desktop-v1.2.0-Windows-x64.zip"><strong>↓ Windows desktop</strong></a>　　 <a href="https://github.com/caytien3320-maker/PaperGuard/releases/download/v1.2.0/PaperGuard-Skills-v1.2.0-Windows-x64.zip"><strong>↓ 19 Codex Skills</strong></a>　　 <a href="examples/submission.pdf"><strong>Preview the result ↗</strong></a></p>

| Reference PDF | Author's Word submission |
| :---: | :---: |
| [![Synthetic journal article](assets/journal.png)](examples/双栏样刊.pdf) | [![Single-column Word output](assets/submission.png)](examples/submission.pdf) |

The two synthetic articles deliberately cover different subjects. Compare the [original manuscript](examples/单栏原稿.docx) with the [editable result](examples/submission.docx). The PDF provides layout clues. Its prose and data stay out of the manuscript.

## Try it

Both editions run on Windows x64 and currently have a Chinese interface. Extract one ZIP into a short local path. Run **Setup.exe** once to download pinned dependencies from Python.org and PyPI's file host. The installer checks SHA-256 digests before extraction. Formatting works offline after setup.

**Desktop.** Open `PaperGuard.exe`. Choose **试用双栏样刊** (load demo), **核对投稿要求** (review requirements), then **生成单栏稿** (create a single-column copy). Open the output folder to inspect the DOCX and verification report.

**Skills.** In the extracted folder, run `.\Install-Skills.ps1` in PowerShell. Open a new Codex conversation and ask `$paper-guard Open the local paper workspace`. Select your files in the separate local terminal. An existing skill with the same name stops installation. You can also use the [portable console](docs/Skills.md) without installing the skills.

![Journal identification and layout review](assets/journal-check.png)

## What happens to your manuscript?

- The engine reads explicit journal signals and checks a local index with 18 publisher links. Selected guidance has been reviewed for 17 journals. You can import a saved text, HTML or PDF guide. The [catalog](tools/JournalSources.md) distinguishes verified requirements and unverified entries.
- Full formatting produces a new single-column DOCX. If the guide requires multiple columns, the report flags the conflict. Official requirements, sample hints and generic defaults are distinguished. Protected fields and complex objects may be skipped.
- The output is read back to compare content, structure and resources. Turn off L1 reference styling to retain the original bibliography text. Review page breaks, page numbers and live citation fields in Word.
- Optional checks cover references, equations, captions, tables, blind-review risks and effective image DPI. Upsampling is opt-in and cannot recover lost detail. Checks are heuristics, not a guarantee of acceptance.

**Privacy.** Select files locally. Keep drafts, filenames, verification reports and screenshots out of chat and public issues. The desktop's optional public guide lookup requires separate consent. The tools do not control system-wide network access, other applications or cloud sync.

[Build and verification](docs/Development.md) · [Distribution notes](NOTICE.md) · [Report a bug using a synthetic example](https://github.com/caytien3320-maker/PaperGuard/issues/new?template=bug.md)

If this saves you a formatting pass, **star the repository** to find it again. A link to a journal's public author instructions is also a welcome contribution.

[Share card](assets/share-card.png) · [Desktop preview](assets/filled.png) · [Sample verification screen](assets/result.png)
