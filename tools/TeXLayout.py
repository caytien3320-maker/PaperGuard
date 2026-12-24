"""PaperGuard 的单文件 LaTeX 页面参数预览与另存工具。只读源码，不调用 TeX。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import guard

PAPER = {"a4paper": (210, 297), "a5paper": (148, 210), "b5paper": (176, 250),
         "letterpaper": (215.9, 279.4), "legalpaper": (215.9, 355.6)}
SIDES = ("left", "right", "top", "bottom")
GROUPS = {"margin": SIDES, "hmargin": SIDES[:2], "vmargin": SIDES[2:],
          **{k:(k,) for k in SIDES}}
UNITS = {"mm": 1, "cm": 10, "in": 25.4, "pt": 25.4/72.27, "bp": 25.4/72}
CLASS = re.compile(r"\\documentclass\s*(?:\[([^\[\]{}\\]*)\])?\s*\{([a-zA-Z0-9-]+)\}")
PACK = re.compile(r"\\usepackage\s*(?:\[([^\[\]{}\\]*)\])?\s*\{([a-zA-Z0-9, -]+)\}")
GEOM = re.compile(r"\\geometry\s*\{([^{}\\]*)\}")
DIM = re.compile(r"([0-9]{1,4}(?:\.[0-9]{1,6})?)\s*(mm|cm|in|pt|bp)")
OTHER = re.compile(r"\\(?:title|author|date|addbibresource|bibliographystyle|hypersetup)"
                   r"\s*\{(?:[^{}\\]|\\today|\\[%$&#_])*\}")
MARK = re.compile(r"\\(begin|end)\s*\{document\}")
RISK = re.compile(r"\\(?:input|include|includeonly|subfile|write|immediate|openout|openin|read|"
                  r"directlua|catcode|csname|special|newgeometry|restoregeometry|loadgeometry|geometry)"
                  r"(?![a-zA-Z@])")
LIMIT = 8 * 1024 * 1024


def _source(raw):
    path = guard.local(raw)
    if path.suffix.lower() != ".tex" or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError("请选择不超过 8 MiB 的本地 .tex 普通文件")
    with path.open("rb") as f:
        data = f.read(LIMIT + 1)
    if len(data) > LIMIT or b"\0" in data or b"\r" in data.replace(b"\r\n", b""):
        raise ValueError("源码过大，或含不支持的控制字符或行尾")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("仅支持 UTF-8 源码，可带 BOM") from exc
    return path, data


def _active(line):
    # Only ordinary percent comments. Category-code changes are outside this subset.
    previous = ""
    for index, c in enumerate(line):
        if c == "%" and previous != "\\":
            return line[:index].strip()
        previous = c if previous != "\\" else ""
    return line.strip()


def _split(data, role):
    active, started, closed = [], False, False
    pos = 0
    for lineno,line in enumerate(data.split(b"\n"),1):
        text = line.decode("utf-8")
        if lineno == 1:
            text = text.removeprefix("\ufeff")
        code = _active(text)
        if code:
            if "^^" in code or len(line)>65536:
                raise ValueError(f"{role}第 {lineno} 行出现不支持的编码或超长行")
            if closed:
                raise ValueError(f"{role}的 document 结束后仍有活动源码")
            mark = MARK.fullmatch(code)
            if mark:
                if mark[1]=="begin" and not started:
                    started, start = True, pos
                elif mark[1]=="end" and started:
                    closed = True
                else:
                    raise ValueError(f"{role}的 document 边界重复或缺失")
            elif MARK.search(code):
                raise ValueError(f"{role}的 document 起止标记须分别独占一行")
            elif not started:
                if pos>262144 or len(active)>=4000:
                    raise ValueError(f"{role}的导言区过大")
                active.append((lineno,code))
            elif RISK.search(code):
                raise ValueError(f"{role}第 {lineno} 行含多文件、活动命令或正文版式重设，已停止")
        pos += len(line)+1
    if not closed:
        raise ValueError(f"{role}缺少完整且独占行的 document 环境")
    return data[:start], data[start:], active


def _statements(lines):
    it = iter(lines)
    for n,s in it:
        terminal = None
        if re.match(r"\\(?:usepackage|documentclass)\s*\[",s) and "]" not in s:
            terminal = "]"
        elif re.match(r"\\geometry\s*\{",s) and "}" not in s:
            terminal = "}"
        if terminal:
            for _, fragment in it:
                s += " "+fragment
                if terminal in fragment or len(s)>4096:
                    break
        if len(s)>4096:
            raise ValueError(f"第 {n} 行的导言命令过长")
        yield n,s


def _millimetres(value):
    num,unit = DIM.fullmatch(value).groups()
    return float(num) * UNITS[unit]


def _settings(active, role, notes):
    values = {}
    docclass, loaded = False, False
    template = role == "模板"

    def put(k,v):
        if template and k in values and values[k]!=v:
            notes.append(f"模板重复指定 {k}，以后一个明确值为准。")
        values[k] = v

    for n,statement in _statements(active):
        cls, pkg, geo = (pat.fullmatch(statement) for pat in (CLASS, PACK, GEOM))
        if cls:
            if docclass or cls[2] not in {"article","report","book","ctexart","ctexrep","ctexbook"}:
                raise ValueError(f"{role}第 {n} 行的文档类不受支持或重复")
            docclass = True
            for token in (cls[1] or "").split(","):
                token = token.strip()
                if token in PAPER:
                    put("paper",token)
                elif token in ("landscape","portrait"):
                    raise ValueError(f"{role}第 {n} 行含方向选项，仅支持常规纵向页面")
                elif token and template:
                    notes.append(f"模板第 {n} 行的非纸型类选项已跳过。")
            continue
        if not docclass:
            raise ValueError(f"{role}须以独立的 documentclass 声明开始")
        if pkg:
            names = [x.strip() for x in pkg[2].split(",")]
            if not all(re.fullmatch("[a-zA-Z0-9-]+",x) for x in names):
                raise ValueError(f"{role}第 {n} 行宏包声明不完整")
            if "geometry" not in names:
                if template:
                    notes.append(f"模板第 {n} 行的其他宏包已跳过。")
                continue
            if loaded or len(names)!=1:
                raise ValueError(f"{role}第 {n} 行须单独且仅一次加载 geometry")
            loaded = True
            options = pkg[1] or ""
        elif geo:
            if not loaded:
                raise ValueError(f"{role}第 {n} 行须先明确加载 geometry")
            options = geo[1]
        elif OTHER.fullmatch(statement):
            if template:
                notes.append(f"模板第 {n} 行的元数据或文献声明已跳过。")
            continue
        else:
            raise ValueError(f"{role}第 {n} 行超出可安全识别的导言语法，未应用模板")
        for token in options.split(","):
            token = token.strip()
            if not token:
                continue
            if token in PAPER:
                put("paper",token)
                continue
            key,_,value = token.partition("=")
            key = key.strip()
            dim = DIM.fullmatch(value.strip())
            if key in GROUPS and dim:
                value = dim[1]+dim[2]
                if not 1 <= _millimetres(value) <= 120:
                    raise ValueError(f"{role}第 {n} 行的页边距超出 1–120 毫米")
                for k in GROUPS[key]:
                    put(k,value)
            elif key in GROUPS or key in ("landscape","portrait","paper","papersize"):
                raise ValueError(f"{role}第 {n} 行的尺寸、纸型或方向不受支持")
            elif template:
                notes.append(f"模板第 {n} 行的非白名单 geometry 参数已跳过。")
            else:
                raise ValueError(f"原稿第 {n} 行已有无法安全合并的 geometry 参数")
    if not docclass:
        raise ValueError(f"{role}未找到文档类")
    return values,loaded


def _publish(target, content, original_body, originals):
    # A same-volume hard link permits publication only if the target does not exist.
    # The transient file is always local, uniquely named, and never has .tex suffix.
    temp = tempfile.NamedTemporaryFile(mode="wb",dir=target.parent,delete=False,
                                       prefix="PG-layout-",suffix=".bin")
    path = Path(temp.name)
    try:
        with temp:
            temp.write(content)
            temp.flush()
            os.fsync(temp.fileno())
        saved = path.read_bytes()
        if saved != content or _split(saved,"待核验副本")[1] != original_body:
            raise ValueError("副本或正文的字节核对失败，未交付")
        if any(guard.fingerprint(p)!=digest for p,digest in originals):
            raise ValueError("原稿或模板处理期间发生变化，未交付")
        os.link(path,target)
    finally:
        path.unlink(missing_ok=True)


def apply_layout(source, template, output=None):
    """仅处理已明确定义的静态子集。省略 output 时只预览。"""
    src, original = _source(source)
    tmpl, example = _source(template)
    if src.samefile(tmpl):
        raise ValueError("原稿与模板必须是不同文件")
    target = None
    if output is not None:
        target = guard.local(output,False)
        if target.suffix.lower() != ".tex" or not target.parent.samefile(src.parent):
            raise ValueError("副本必须是与原稿同目录的新 .tex 文件，以保留相对资源关系")
        if target.exists() or target.is_symlink():
            raise ValueError("目标已存在，拒绝覆盖")
    header,body,active = _split(original,"原稿")
    notes = []
    existing,loaded = _settings(active,"原稿",notes)
    values,_ = _settings(_split(example,"模板")[2],"模板",notes)
    if not values:
        raise ValueError("模板未提供受支持的纸型或页边距，没有修改源码")
    combined = {**existing,**values}
    width,height = PAPER.get(combined.get("paper"),(148,210))
    for pair,side in ((SIDES[:2],width),(SIDES[2:],height)):
        if sum(_millimetres(combined[k]) for k in pair if k in combined) > side-20:
            raise ValueError("指定页边距所留空间不足，未应用模板")
    lines = []
    if any(existing.get(k)!=v for k,v in values.items()):
        if not loaded:
            lines.append(r"\usepackage{geometry}")
            notes.append("将新增 geometry 宏包声明，未检查本机宏包安装或兼容性。")
        args = ([values["paper"]] if "paper" in values else []) + [
            k+"="+values[k] for k in SIDES if k in values]
        lines.append(r"\geometry{"+",".join(args)+"}")
    else:
        notes.append("受支持参数与原稿一致，无需追加设置。")
    newline = b"\r\n" if header.endswith(b"\r\n") else b"\n"
    addition = b"".join(s.encode("ascii")+newline for s in lines)
    changed = header+addition+body
    verified_header,verified_body,_ = _split(changed,"副本")
    if verified_body != body or verified_header != header+addition:
        raise ValueError("核验失败，未生成输出")
    source_fp,template_fp = guard.digest(original),guard.digest(example)
    if target is not None:
        _publish(target,changed,body,((src,source_fp),(tmpl,template_fp)))
    return {"ok":True, "written":target is not None, "compiled":False,
            "summary":("已另存并逐字节核对正文。" if target is not None else "仅预览，未写入文件。")
                       +"未编译，未验证实际分页或宏包行为。",
            "settings":values, "inserted":lines, "issues":list(dict.fromkeys(notes)),
            "source_sha256":source_fp, "template_sha256":template_fp,
            "body_bytes":len(body), "body_sha256":guard.digest(body),
            "output_sha256":guard.digest(changed) if target else None,
            "output":str(target) if target else None}


def main():
    guard.offline()
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source",help="原稿 .tex")
    cli.add_argument("--template",required=True,help="模板 .tex")
    cli.add_argument("--output",help="原稿同目录的新 .tex 文件名或路径。省略时仅预览。")
    args = cli.parse_args()
    try:
        result = apply_layout(args.source,args.template,args.output)
    except (ValueError,OSError) as exc:
        text = str(exc) if isinstance(exc,ValueError) else "无法安全读写本地文件，请检查权限、文件名和硬链接支持。"
        result = {"ok":False,"summary":text,"compiled":False}
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
