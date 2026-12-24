"""PaperGuard 图件检查。仅读取排版尺寸，导出时从不修改文档或覆盖已有文件。

inspect(path, min_dpi=300, *, width_mm=None, height_mm=None)
export(path, outdir, dpi=600, resample=False, *, width_mm=None, height_mm=None)

独立图片可指定最终印刷宽度或高度。DOCX 以图片每次出现时的尺寸为准。
像素密度和文件元数据分开报告。报告仅含 JSON 兼容的对象。
"""
from __future__ import annotations

import io
import math
import posixpath
import re
import warnings
import zipfile
from pathlib import Path
from urllib.parse import unquote

from lxml import etree as ET
from PIL import Image, ImageOps

if __package__:
    from . import guard
else:
    import guard


MIB = 1024 * 1024
MAX_PIXELS = 64_000_000
FORMATS = ("PNG", "JPEG", "TIFF", "BMP", "GIF", "WEBP")
STORY = re.compile(r"word/(?:document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml")
TRANS = "http://schemas.openxmlformats.org/"
STRICT = "http://purl.oclc.org/ooxml/"
REL = (TRANS + "officeDocument/2006/relationships", STRICT + "officeDocument/relationships")


def tags(section, name):
    return {f"{{{TRANS}drawingml/2006/{section}}}{name}",
            f"{{{STRICT}drawingml/{section}}}{name}"}


BLIP = tags("main", "blip")
VML = "{urn:schemas-microsoft-com:vml}imagedata"
DRAWING = tags("wordprocessingDrawing", "inline") | tags("wordprocessingDrawing", "anchor")
PICTURE = tags("picture", "pic")
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def check_pixels(w, h):
    if min(w, h) < 1 or max(w, h) > 65535 or w * h > MAX_PIXELS:
        raise ValueError("尺寸超出范围，单边应为 1–65535 px，面积最多 6400 万像素")


def number(value):
    if isinstance(value, bool):
        raise ValueError("目标 DPI 或排版尺寸须为正数")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("目标 DPI 或排版尺寸须为正数") from exc
    if not 0.001 <= value <= 100000 or not math.isfinite(value):
        raise ValueError("请输入 0.001–100000 之间的有限数值")
    return value


def image_info(im):
    check_pixels(*im.size)
    if getattr(im, "is_animated", False) or getattr(im, "n_frames", 1) != 1:
        raise ValueError("不支持多帧或多页图片")
    orientation = im.getexif().get(274, 1)
    if orientation not in range(1, 9):
        raise ValueError("无效的 EXIF 方向")
    dpi = im.info.get("dpi")
    try:
        dpi = [round(float(v), 4) for v in dpi]
        if len(dpi) != 2 or not all(math.isfinite(v) and v > 0 for v in dpi):
            dpi = None
    except (TypeError, ValueError, OverflowError):
        dpi = None
    return {"format": im.format, "pixels": list(im.size), "metadata_dpi": dpi,
            "orientation": orientation, "mode": im.mode}


def dimensions(pixels, width_mm, height_mm):
    x, y = pixels
    if width_mm is not None:
        return [width_mm, width_mm * y / x]
    if height_mm is not None:
        return [height_mm * x / y, height_mm]
    return None


def assess(info, size_mm, threshold, pixels):
    info["max_width_mm"] = round(pixels[0] * 25.4 / threshold, 3)
    info["display_mm"] = [round(v, 6) for v in size_mm] if size_mm else None
    info["effective_dpi"] = None
    if not size_mm:
        info.update(status="unknown", note="未给定最终印刷尺寸，无法判断有效 DPI")
        return
    values = [px * 25.4 / mm for px, mm in zip(pixels, size_mm)]
    if not all(math.isfinite(v) and v > 0 for v in values):
        raise ValueError("有效 DPI 超出计算范围")
    info["effective_dpi"] = [round(v, 4) for v in values]
    info["status"] = "ok" if min(values) >= threshold * (1 - 1e-12) else "low"


def member_name(source, target):
    """仅在包内解析相对位置。永不解包、访问 URI 或打开磁盘上的关系目标。"""
    target = unquote(target, errors="strict")
    if (not target or target.startswith("//") or any(c in target for c in "\\:?#\x00")
            or any(ord(c) < 32 for c in target)):
        raise ValueError("关系目标不是安全的包内路径")
    parts = [] if target.startswith("/") else posixpath.dirname(source).split("/")
    for piece in target.split("/"):
        if piece == "..":
            if not parts:
                raise ValueError("关系目标超出文档包")
            parts.pop()
        elif piece not in ("", "."):
            parts.append(piece)
    if not parts:
        raise ValueError("缺少关系目标")
    return "/".join(parts)


class Package:
    def __init__(self, data):
        self.data = data
        self.cache = {}

    def xml(self, name):
        if len(self.data[name]) > 16 * MIB:
            raise ValueError("单个文档 XML 超过 16 MiB，请分章处理")
        return guard.xml(self.data[name])

    def relations(self, source):
        name = "word/_rels/" + posixpath.basename(source) + ".rels"
        result = {}
        if name in self.data:
            for item in self.xml(name):
                rid = item.get("Id")
                if not rid:
                    continue
                if rid in result:
                    raise ValueError("存在重复关系 ID")
                result[rid] = item
        return result

    def bitmap(self, name):
        if name not in self.cache:
            try:
                raw = self.data.get(name)
                if not raw or len(raw) > 128 * MIB:
                    raise ValueError("包内图件缺失、为空或超过 128 MiB")
                with Image.open(io.BytesIO(raw), formats=FORMATS) as im:
                    self.cache[name] = image_info(im)
            except Exception as exc:
                self.cache[name] = str(exc) if isinstance(exc, ValueError) else "矢量图、损坏的图片或不支持的位图"
        value = self.cache[name]
        if isinstance(value, str):
            raise ValueError(value)
        return value.copy()


def fraction(rect, name):
    s = rect.get(name, "0") if rect is not None else "0"
    value = float(s[:-1]) / 100 if s.endswith("%") else int(s) / 100000
    if not 0 <= value < 1:
        raise ValueError("不支持外扩或异常的裁剪范围")
    return value


def child(element, choices):
    return next((e for e in element if e.tag in choices), None)


def inspect_drawing(pkg, part, rels, node, row, threshold):
    if node.tag == VML:
        raise ValueError("旧式 VML 图像，需在 Word 核查")
    if any(node.get(f"{{{ns}}}link") for ns in REL):
        raise ValueError("外链图像，未访问链接")
    rid = next((node.get(f"{{{ns}}}embed") for ns in REL if node.get(f"{{{ns}}}embed")), None)
    row["relationship"] = rid
    rel = rels.get(rid)
    if rel is None or rel.get("Type") not in {ns + "/image" for ns in REL}:
        raise ValueError("未找到有效的图像关系")
    if rel.get("TargetMode", "Internal") != "Internal":
        raise ValueError("外部关系，未访问链接")
    media = member_name(part, rel.get("Target", ""))
    row["media"] = media
    if any(e.tag.endswith("}svgBlip") for e in node.iterdescendants() if isinstance(e.tag, str)):
        raise ValueError("SVG 的位图预览不能代表矢量原图")
    row.update(pkg.bitmap(media))
    if row["orientation"] != 1:
        raise ValueError("EXIF 方向可能影响 Word 排版，请人工核查")
    fill = node.getparent()
    if fill is None:
        raise ValueError("图片结构异常")
    picture = fill.getparent()
    if fill.tag not in tags("picture", "blipFill") or picture is None or picture.tag not in PICTURE:
        raise ValueError("不是普通的 DrawingML 图片")
    # 只接受 wp:inline|anchor / a:graphic / a:graphicData / pic:pic 结构。
    data = picture.getparent()
    graphic = data.getparent() if data is not None else None
    owner = graphic.getparent() if graphic is not None else None
    if (owner is None or owner.tag not in DRAWING or data.tag not in tags("main", "graphicData")
            or graphic.tag not in tags("main", "graphic")):
        raise ValueError("组合图形或非标准图片布局，需人工核查")
    extent = child(owner, tags("wordprocessingDrawing", "extent"))
    if extent is None:
        raise ValueError("缺少 Word 显示尺寸")
    size = [int(extent.get(k, "0")) / 36000 for k in ("cx", "cy")]
    if not all(0 < mm <= 100000 for mm in size):
        raise ValueError("异常的 Word 显示尺寸")
    row["display_mm"] = [round(v, 6) for v in size]
    if child(fill, tags("main", "tile")) is not None:
        raise ValueError("平铺图片不按单幅图计算")
    for e in picture.iterdescendants():
        if e.tag in tags("main", "xfrm"):
            if e.get("rot", "0") != "0" or any(e.get(k) in ("1", "true") for k in ("flipH", "flipV")):
                raise ValueError("旋转或翻转图形需人工核查")
        if e.tag in tags("main", "fillRect") and any(fraction(e, k) for k in "lrtb"):
            raise ValueError("带偏移的填充区域需人工核查")
    rect = child(fill, tags("main", "srcRect"))
    remain = [1 - fraction(rect, a) - fraction(rect, b) for a, b in ("lr", "tb")]
    if min(remain) <= 1e-9:
        raise ValueError("无有效可见区域")
    visible = [px * ratio for px, ratio in zip(row["pixels"], remain)]
    if rect is not None:
        w, h = row["pixels"]
        row["crop_box"] = [w * fraction(rect, "l"), h * fraction(rect, "t"),
                           w * (1 - fraction(rect, "r")), h * (1 - fraction(rect, "b"))]
    row["visible_pixels"] = [round(v, 4) for v in visible]
    assess(row, size, threshold, visible)


def docx_rows(data, threshold):
    rows = []
    pkg = Package(data)
    parts = sorted((p for p in pkg.data if STORY.fullmatch(p)), key=lambda p: (p != "word/document.xml", p))
    for part in parts:
        root = pkg.xml(part)
        rels = pkg.relations(part)
        number_in_part = 0
        for node in root.iter():
            if node.tag != VML and node.tag not in BLIP:
                continue
            if any(parent.tag == FALLBACK for parent in node.iterancestors()):
                continue
            if len(rows) >= 10000:
                raise ValueError("图像出现次数超过 10000")
            number_in_part += 1
            row = {"part": part, "index": number_in_part, "status": "unsupported", "effective_dpi": None}
            try:
                inspect_drawing(pkg, part, rels, node, row, threshold)
            except (ValueError, TypeError, ArithmeticError) as exc:
                row["note"] = str(exc)
            rows.append(row)
    return rows


def _label(row):
    if "part" not in row:
        return "独立图片"
    stem = Path(row["part"]).stem
    kind = stem.rstrip("0123456789")
    prefix = {"document": "正文", "header": "页眉", "footer": "页脚",
              "footnotes": "脚注", "endnotes": "尾注", "comments": "批注"}.get(kind, "文档")
    return f"{prefix}{stem[len(kind):]} 第 {row['index']} 处图片"


def _report(rows, threshold):
    issues = []
    for row in rows:
        row["label"] = label = _label(row)
        row["dpi_x"], row["dpi_y"] = row.get("effective_dpi") or (None, None)
        if row["status"] == "low":
            issues.append(f"{label}的有效 DPI 为 {row['dpi_x']:g} × {row['dpi_y']:g}，"
                          f"至少一个方向低于 {threshold:g}。优先使用更高分辨率原图或缩小印刷尺寸。")
        elif row.get("note"):
            issues.append(f"{label}需核查。{row['note']}。")
    measured = sum(r["dpi_x"] is not None for r in rows)
    low = sum(r["status"] == "low" for r in rows)
    summary = (f"共发现 {len(rows)} 处图片，按最终尺寸测得 {measured} 处，"
               f"其中 {low} 处低于 {threshold:g} DPI，另有 {len(rows)-measured} 处无法判断。"
               "元数据 DPI 仅供参考。")
    if len(rows) == 1 and rows[0]["status"] == "unknown":
        summary += f"按 {threshold:g} DPI 等比印刷时，建议宽度不超过 {rows[0]['max_width_mm']:g} 毫米。"
    return {"summary": summary, "images": rows, "issues": issues, "min_dpi": threshold}


def _load(path, threshold, width_mm, height_mm):
    path = guard.local(path)
    threshold = number(threshold)
    if not path.is_file() or path.stat().st_size > 256 * MIB:
        raise ValueError("输入须为不超过 256 MiB 的本地普通文件")
    if width_mm is not None and height_mm is not None:
        raise ValueError("等比印刷请仅指定宽度或高度")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        if path.suffix.lower() == ".docx":
            if width_mm is not None or height_mm is not None:
                raise ValueError("DOCX 从每处图片读取排版尺寸，无需另外指定宽高")
            try:
                data = guard.package(path)
                rows = docx_rows(data, threshold)
            except (ET.XMLSyntaxError, zipfile.BadZipFile) as exc:
                raise ValueError("DOCX 文件损坏或 XML 结构无效") from exc
        else:
            raw = path.read_bytes()
            try:
                with Image.open(io.BytesIO(raw), formats=FORMATS) as im:
                    row = image_info(im)
            except (Image.DecompressionBombWarning, Image.DecompressionBombError,
                    OSError, SyntaxError, OverflowError) as exc:
                raise ValueError("无法安全解析图片。请使用单页 PNG、JPEG、BMP、GIF、WebP 或 TIFF。") from exc
            oriented = row["pixels"][::-1] if row["orientation"] >= 5 else row["pixels"][:]
            row["oriented_pixels"] = oriented
            size = dimensions(oriented, number(width_mm) if width_mm is not None else None,
                              number(height_mm) if height_mm is not None else None)
            assess(row, size, threshold, oriented)
            rows, data = [row], {None: raw}
    return _report(rows, threshold), data


def inspect(path, min_dpi=300, *, width_mm=None, height_mm=None):
    """只读检查。两轴单独计算有效 DPI，不使用图片元数据推断最终印刷尺寸。"""
    return _load(path, min_dpi, width_mm, height_mm)[0]


EXT = {"PNG": "png", "JPEG": "jpg", "TIFF": "tif", "BMP": "bmp", "GIF": "gif", "WEBP": "webp"}


def _save_new(folder, prefix, suffix, content):
    # 全部名称均在此生成，绝不把文档中的路径、文件名或标识符拼接到磁盘路径。
    for i in range(10000):
        name = prefix + (f"-{i:03}" if i else "") + "." + suffix
        target = folder / name
        try:
            with target.open("xb") as f:
                f.write(content)
        except FileExistsError:
            continue
        return str(target)
    raise ValueError("输出目录中的同名文件过多，请选择其他目录")


def _encode(raw, row, pixels, dpi):
    with Image.open(io.BytesIO(raw), formats=FORMATS) as im:
        if im.mode not in ("L", "LA", "RGB", "RGBA", "CMYK", "P", "1"):
            raise ValueError("不支持此颜色模式的重采样，已保留原始位深")
        # Pillow 可能会把 16 位 RGB 解码为 8 位。遇到高位深原图只允许原始导出。
        if im.format == "PNG" and raw[24:25] == b"\x10":
            raise ValueError("16 位 PNG 只允许原始导出")
        if im.format == "TIFF" and max(im.tag_v2.get(258, (1,))) > 8:
            raise ValueError("高位深 TIFF 只允许原始导出")
        fmt = "TIFF" if im.mode == "CMYK" else "PNG"
        options = {"dpi": (dpi, dpi)}
        if im.info.get("icc_profile"):
            options["icc_profile"] = im.info["icc_profile"]
        if fmt == "TIFF":
            options["compression"] = "tiff_deflate"
        if im.mode == "P" or "transparency" in im.info:
            prepared = im.convert("RGBA" if "transparency" in im.info else "RGB")
        elif im.mode == "1":
            prepared = im.convert("L")
        else:
            prepared = im
        if row["orientation"] != 1:
            prepared = ImageOps.exif_transpose(prepared)
        scaled = prepared.resize(tuple(pixels), Image.Resampling.LANCZOS, box=row.get("crop_box"))
        scaled.info.clear()
        output = io.BytesIO()
        scaled.save(output, format=fmt, **options)
        output.seek(0)
        with Image.open(output, formats=(fmt,)) as check:
            if check.size != tuple(pixels):
                raise ValueError("编码后的像素尺寸不一致")
            row["output_metadata_dpi"] = image_info(check)["metadata_dpi"]
        return EXT[fmt], output.getvalue()


def export(path, outdir, dpi=600, resample=False, *, width_mm=None, height_mm=None):
    """默认按包内资源导出原始字节。显式重采样时按使用位置分别导出可见区域。"""
    if not isinstance(resample, bool):
        raise ValueError("需明确选择是否重采样")
    dpi = number(dpi)
    if dpi < 1:
        raise ValueError("导出 DPI 不得小于 1")
    folder = guard.local(outdir, exists=False)
    report, data = _load(path, dpi, width_mm, height_mm)
    files, originals = [], {}
    report["files"] = files
    pixel_budget = 256_000_000
    for index, row in enumerate(report["images"], 1):
        if "format" not in row or (resample and row["dpi_x"] is None):
            continue
        media = row.get("media")
        if not resample and media in originals:
            row["output"] = originals[media]
            continue
        if len(files) >= 1000:
            report["issues"].append("单次最多导出 1000 个文件，剩余项目未处理。")
            break
        raw = data[media]
        if resample:
            try:
                pixels = [math.floor(mm * dpi / 25.4 + 0.5) for mm in row["display_mm"]]
                check_pixels(*pixels)
                cost = math.prod(pixels) + math.prod(row["pixels"])
                if cost > pixel_budget:
                    raise ValueError("超出单批次的总像素上限，请按章节处理")
                pixel_budget -= cost
                suffix, content = _encode(raw, row, pixels, dpi)
                visible = row.get("visible_pixels") or row.get("oriented_pixels") or row["pixels"]
                row["upscaled"] = any(a > b for a, b in zip(pixels, visible))
                row["output_pixels"] = pixels
                prefix = f"figure-{index:04}-resampled"
            except (ValueError, OSError, SyntaxError, OverflowError) as exc:
                report["issues"].append(f"{row['label']}未重采样。{exc}")
                continue
        else:
            suffix, content = EXT[row["format"]], raw
            prefix = f"figure-{index:04}-original"
        folder.mkdir(parents=True, exist_ok=True)
        folder = guard.local(folder)
        row["output"] = _save_new(folder, prefix, suffix, content)
        files.append(row["output"])
        if not resample:
            originals[media] = row["output"]
    if resample:
        report["summary"] = (f"按最终印刷尺寸和 {dpi:g} DPI 另存 {len(files)} 张图。"
                             "Lanczos 插值无法恢复原图缺失的细节。报告中的有效 DPI 仍按原图计算。")
    else:
        report["summary"] = (f"已按原始字节另存 {len(files)} 张图，同一资源只导出一次。"
                             "原始文件保留全部元数据和未裁剪区域。")
    return report
