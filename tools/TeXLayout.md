# LaTeX 页面参数工具

本工具从一份 UTF-8 模板中提取纸型和页边距。它只处理明确的静态语法，不启动 TeX、脚本、模型或外部程序。遇到无法辨认的导言结构会停止，避免把正文误当作设置。

## 先预览，再另存

在 PaperGuard 根目录打开 PowerShell。示例中的文件名需换成自己的本地文件。第一条命令输出 JSON 预览，不写文件。第二条命令仅在原稿同目录创建一个新文件，以保留相对图片和文献路径。

~~~powershell
& .\runtime\python.exe -I -B -X utf8 .\tools\TeXLayout.py .\main.tex --template .\school.tex
& .\runtime\python.exe -I -B -X utf8 .\tools\TeXLayout.py .\main.tex --template .\school.tex --output .\main-review.tex
~~~

核对返回的 settings、inserted 与 issues。成功返回码为 0。拒绝输入或写入失败返回 2。若原稿没有 geometry 声明，预览会明确列出新增声明。写出时仅在原导言末尾追加已生成的设置，不复制模板中的命令、宏包列表或文字。已有同值设置时，副本保持原字节。

## 支持范围

- UTF-8 或 UTF-8 BOM，LF 或 CRLF 行尾，单份文件最大 8 MiB。原稿与模板均需独立成文，document 起止标记各占一行。已支持 article、report、book 及 ctexart、ctexrep、ctexbook。
- 纵向纸型可选 a4paper、a5paper、b5paper、letterpaper、legalpaper。读取文档类中的纸型、单独加载 geometry 时的选项和显式 geometry 命令。例如以下两行可得到左右各 25 毫米、上下各 22 毫米。

~~~tex
\documentclass[a4paper]{article}
\usepackage[hmargin=25mm,vmargin=22mm]{geometry}
~~~

- 允许 margin、hmargin、vmargin、left、right、top、bottom。数值为带 mm、cm、in、pt 或 bp 单位的十进制常量，换算后每边为 1 至 120 毫米。后出现的明确值优先。模板中的非白名单参数会报告并跳过。对已知会冲突的方向、无效长度、动态表达式及原稿中的未知 geometry 参数直接停止。
- 允许单行常规宏包声明和简单的标题、作者、日期、文献库声明。常规 geometry 参数列表可跨行。自定义宏、条件分支、多文件输入、正文重设版式和非标准命令不在支持范围内。不会跟随资源路径、读取文献库或复制图片。

## 核验和限制

暂存稿采用独立的随机文件名。发布前重新读取并检查文件，核对原稿和模板指纹，并验证从原稿 document 开始行直至文件末尾的全部字节完全一致。新文件通过同卷硬链接独占创建，完成后移除本次自建的暂存名。文件系统不支持硬链接时停止。已有目标、目录链接、原稿和模板不会被覆盖。

这项检查仅验证源码没有被意外改写。它没有审计所有可能的 TeX 语义，也未核实所用宏包、字体、版面或参考文献编译结果。不要编译不可信源码。更改主文件名也可能影响依赖作业名的宏或辅助文件。请在自己的可信环境复核。

~~~powershell
& .\runtime\python.exe -I -B -X utf8 .\tests\test_tex.py -v
~~~
