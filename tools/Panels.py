"""按输入顺序等比组合独立位图，在图外标注 (a)、(b)…，仅另存 PNG 或 TIFF。"""
from __future__ import annotations

import argparse
import io
import json
import math
import os
from pathlib import Path
import string
import sys
import tempfile
import warnings

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import guard
from core.figures import FORMATS, image_info
from PIL import Image, ImageDraw, ImageFont, ImageOps

MAX_AREA = 40_000_000
MAX_FILE = 128 * 1024 * 1024


def _bound(n, low, high, label):
    if not isinstance(n, (int,float)) or isinstance(n,bool) or not math.isfinite(n) or not low <= n <= high:
        raise ValueError(f"{label}限 {low} 至 {high}")
    return n


def _safe_size(w,h):
    if min(w,h)<1 or max(w,h)>32768 or w*h>MAX_AREA:
        raise ValueError("图像尺寸须为每边 1 至 32768 像素且总面积不超过 4000 万像素")


def _data(path):
    if not path.is_file() or path.stat().st_size > MAX_FILE:
        raise ValueError("每个输入必须为不超过 128 MiB 的普通文件")
    with path.open("rb") as f:
        raw = f.read(MAX_FILE+1)
    if len(raw)>MAX_FILE:
        raise ValueError("图片超过 128 MiB")
    return raw


def _inspect(path):
    raw = _data(path)
    digest = guard.digest(raw)
    with Image.open(io.BytesIO(raw),formats=FORMATS) as im:
        info = image_info(im)
        if im.mode not in ("RGB","RGBA","L","LA","P","1"):
            raise ValueError("仅支持常规 RGB、灰度、调色板及透明图片，不自动转换高位深或 CMYK 图像")
        if ((im.format=="PNG" and raw[24:25]==b"\x10") or
                (im.format=="TIFF" and max(im.tag_v2.get(258,(1,)))>8)):
            raise ValueError("不对高位深科研图片做隐式降位转换")
        icc = im.info.get("icc_profile") or None
        if icc and im.mode not in ("RGB","RGBA"):
            raise ValueError("无法无损继承非 RGB 配置文件")
        w,h = im.size[::-1] if info["orientation"]>=5 else im.size
        _safe_size(w,h)
        return {"source_sha256":digest, "pixels":[w,h],
                "transparent":im.mode in ("RGBA","LA") or "transparency" in im.info},icc


def _position(items, columns, width, gap, dpi, label_pt, allow_upscale):
    cell = (width - (columns+1)*gap)//columns
    if cell<1:
        raise ValueError("列间距已占满画布，请增大总宽度或减少列数")
    font = ImageFont.load_default(size=max(6,round(label_pt*dpi/72)))
    labels = [f"({c})" for c in string.ascii_lowercase[:len(items)]]
    boxes = [font.getbbox(text) for text in labels]
    band = max(b[3]-b[1] for b in boxes) + max(1,round(dpi/25.4))
    if max(b[2]-b[0] for b in boxes)>cell:
        raise ValueError("标号无法容纳，请增大印刷宽度、减少列数或减小字号")
    y = gap
    for start in range(0,len(items),columns):
        row = items[start:start+columns]
        for item in row:
            w,h = item["pixels"]
            out_w = cell if allow_upscale else min(cell,w)
            out_h = max(1,round(h*out_w/w))
            _safe_size(out_w,out_h)
            item["placed_pixels"] = [out_w,out_h]
            item["upscaled"] = out_w>w
            item["original_dpi_at_layout"] = [round(w*dpi/out_w,3),round(h*dpi/out_h,3)]
        high = max(item["placed_pixels"][1] for item in row)
        for column,item in enumerate(row):
            i = start+column
            w,h = item["placed_pixels"]
            x = gap+column*(cell+gap)
            left,top,right,bottom = boxes[i]
            label_x = x + min((cell-w)//2,cell-right+left)
            item.update(label=labels[i],label_origin=[label_x-left,y-top],
                        label_box=[label_x,y,label_x+right-left,y+bottom-top],
                        origin=[x+(cell-w)//2,y+band+(high-h)//2])
        y += band + high + gap
    _safe_size(width,y)
    return font,y


def _paint(canvas, path, info):
    raw = _data(path)
    if guard.digest(raw)!=info["source_sha256"]:
        raise ValueError("排版期间输入图片发生变化，已停止")
    with Image.open(io.BytesIO(raw),formats=FORMATS) as img:
        placed = ImageOps.exif_transpose(img)
        mode = "RGBA" if info["transparent"] else "RGB"
        if placed.mode!=mode:
            placed = placed.convert(mode)
        if list(placed.size)!=info["pixels"]:
            raise ValueError("图片方向或像素尺寸不一致")
        if list(placed.size)!=info["placed_pixels"]:
            placed = placed.resize(tuple(info["placed_pixels"]),Image.Resampling.LANCZOS)
        canvas.paste(placed,tuple(info["origin"]),placed.getchannel("A") if mode=="RGBA" else None)


def _publish(canvas, path, fmt, dpi, icc, inputs, items):
    options = {"dpi":(dpi,dpi)}
    if icc:
        options["icc_profile"] = icc
    if fmt == "TIFF":
        options["compression"] = "tiff_deflate"
    tmp = tempfile.NamedTemporaryFile(mode="w+b",dir=path.parent,prefix="PG-panels-",
                                      suffix=".bin",delete=False)
    pending = Path(tmp.name)
    try:
        with tmp:
            canvas.save(tmp,format=fmt,**options)
            tmp.flush()
            os.fsync(tmp.fileno())
        with Image.open(pending,formats=(fmt,)) as proof:
            proof.load()
            actual = image_info(proof)["metadata_dpi"]
            if (proof.size!=canvas.size or not actual or max(abs(d-dpi) for d in actual)>.06
                    or (proof.info.get("icc_profile") or None)!=icc):
                raise ValueError("组合图写出后的尺寸、色彩配置或 DPI 核验失败")
        for src,item in zip(inputs,items):
            if guard.fingerprint(src)!=item["source_sha256"]:
                raise ValueError("原图指纹变化，拒绝写出")
        os.link(pending,path)
        return actual
    finally:
        pending.unlink(missing_ok=True)


def compose(inputs, output, *, columns, width_mm, dpi, gap_mm=3, label_pt=11, allow_upscale=False):
    """单张画布，白色背景，按行排列。默认不放大低像素图片。"""
    if not 1<=len(inputs)<=26:
        raise ValueError("请选择 1 至 26 张独立子图")
    if type(columns) is not int or not 1<=columns<=len(inputs):
        raise ValueError("列数须为 1 至图片数量之间的整数")
    if type(dpi) is not int or type(allow_upscale) is not bool:
        raise ValueError("DPI 须为整数，插值放大须明确选择")
    _bound(width_mm,10,1000,"印刷宽度（毫米）")
    _bound(dpi,36,2400,"目标 DPI")
    _bound(gap_mm,0,100,"间距（毫米）")
    _bound(label_pt,5,30,"标号字号（磅）")
    width = round(width_mm*dpi/25.4)
    _safe_size(width,1)
    gap = round(gap_mm*dpi/25.4)
    target = guard.local(output,False)
    fmt = {".png":"PNG",".tif":"TIFF",".tiff":"TIFF"}.get(target.suffix.lower())
    if not fmt or not target.parent.is_dir():
        raise ValueError("请选择已有本地目录中的新 PNG 或 TIFF 文件")
    if target.exists() or target.is_symlink():
        raise ValueError("目标已存在，拒绝覆盖")
    paths = [guard.local(p) for p in inputs]
    if sum(p.stat().st_size for p in paths)>512*1024**2:
        raise ValueError("单批输入不得超过 512 MiB")
    with warnings.catch_warnings():
        warnings.simplefilter("error",Image.DecompressionBombWarning)
        items = []
        total = 0
        icc = None
        for index,path in enumerate(paths):
            item,profile = _inspect(path)
            if index and profile!=icc:
                raise ValueError("子图的 ICC 配置不同，请先用可信工具统一色彩空间")
            icc = profile
            total += math.prod(item["pixels"])
            if total>160_000_000:
                raise ValueError("单批输入面积超过 1.6 亿像素")
            items.append(item)
        font,height = _position(items,columns,width,gap,dpi,label_pt,allow_upscale)
        canvas = Image.new("RGB",(width,height),"white")
        draw = ImageDraw.Draw(canvas)
        for path,item in zip(paths,items):
            draw.text(tuple(item["label_origin"]),item["label"],font=font,fill="black")
            _paint(canvas,path,item)
        actual = _publish(canvas,target,fmt,dpi,icc,paths,items)
    notes = []
    if any(i["upscaled"] for i in items):
        notes.append("已按授权使用 Lanczos 插值放大，无法恢复原始图像中缺失的细节。")
    if any(i["transparent"] for i in items):
        notes.append("透明区域已合成到白底。")
    return {"ok":True,"summary":f"已另存 {len(items)} 张子图的组合图，标号位于图外。",
            "format":fmt,"output":str(target),"pixels":[width,height],"metadata_dpi":actual,
            "print_mm":[round(n*25.4/dpi,3) for n in (width,height)],
            "columns":columns,"gap_pixels":gap,"items":items,"issues":notes}


def main():
    guard.offline()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs",nargs="+",help="按排版顺序输入的图片")
    p.add_argument("--output",required=True,help="新 PNG、TIF 或 TIFF 文件")
    p.add_argument("--columns",type=int,required=True,help="每行列数")
    p.add_argument("--width-mm",type=float,required=True,help="最终画布宽度（毫米）")
    p.add_argument("--dpi",type=int,required=True,help="目标 DPI")
    p.add_argument("--gap-mm",type=float,default=3,help="画布边距和格间距（默认 3 毫米）")
    p.add_argument("--label-pt",type=float,default=11,help="图外标号字号（默认 11 磅）")
    p.add_argument("--allow-upscale",action="store_true",help="允许等比插值放大到列宽")
    args = p.parse_args()
    try:
        result = compose(**vars(args))
    except (ValueError,OSError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning) as exc:
        reason = str(exc) if isinstance(exc,ValueError) else "无法安全读取图片或写入组合图，请检查格式、权限和文件系统。"
        result = {"ok":False,"summary":reason}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
