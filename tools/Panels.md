# 多子图组合

在 PaperGuard 目录打开 PowerShell。按作者指定的输入顺序，从左到右、从上到下排列。输出新建一张白底组合图，不改动原图，也不把图片写回稿件。

~~~powershell
& .\runtime\python.exe -I -B -X utf8 .\tools\Panels.py .\A.png .\B.tif .\C.jpg .\D.png --columns 2 --width-mm 170 --dpi 600 --gap-mm 3 --label-pt 10 --output .\figure-1.tif
~~~

上例将四张子图排为两列，总宽 170 毫米，目标为 600 DPI。按整像素取整，实际印刷尺寸可能略有偏差。各行高度由本行最高的图片决定，末行不满时保留空位。黑色编号从 (a) 到 (z)，置于每张图上方的留白内，避免遮住坐标轴、图例或比例尺。

| 选项 | 作用 |
| --- | --- |
| --columns | 每行列数，至少一列，不超过图片数量 |
| --width-mm | 含边距的最终画布宽度，10 至 1000 毫米 |
| --dpi | 目标像素密度，36 至 2400 的整数 |
| --gap-mm | 画布边距和单元格间隔，默认 3 毫米 |
| --label-pt | 编号的名义字号，默认 11 磅 |
| --allow-upscale | 允许把小图插值放大至列宽。省略时保留小图原尺寸并居中 |
| --output | 已有本地目录中的新 .png、.tif 或 .tiff 文件 |

## 输出核查

运行成功返回 0 和 JSON 摘要。items 依次给出各图的原始指纹、按 EXIF 方向计算的像素、实际放置像素和左上角坐标。original_dpi_at_layout 为按原图像素和放置尺寸折算的有效 DPI，metadata_dpi 为组合图写入的 DPI。若 upscaled 为 true，放大仅增加采样点，无法恢复缺失细节。请核对文字可读性、单位与比例尺。

输入 1 至 26 张单帧 PNG、JPEG、TIFF、BMP、GIF 或 WebP。各图保持纵横比，缩放采用 Lanczos，透明处合成到白底。不同 ICC 配置、非 RGB 配置文件、高位深、CMYK 和多帧图片会被拒绝。相同的 RGB ICC 随输出保留，工具不进行色彩校准。原 EXIF 等元数据不会复制到组合图。

每份输入最多 128 MiB，合计最多 512 MiB 和 1.6 亿像素。每张原图和整张画布均须不超过 4000 万像素，单边最多 32768 像素。写出前复查原图指纹、目标像素与 DPI，通过同卷硬链接独占发布。目标已存在或文件系统不支持该方式时停止，返回 2。

~~~powershell
& .\runtime\python.exe -I -B -X utf8 .\tests\test_panels.py -v
~~~
