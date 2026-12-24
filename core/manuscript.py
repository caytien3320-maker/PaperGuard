"""只读识别本地 DOCX 中明确的期刊目标和分节栏数，不向外部服务发送材料。"""
from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict

from . import guard as G

W = G.W
_CUSTOM = "{http://schemas.openxmlformats.org/officeDocument/2006/custom-properties}"
_VT = "{http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes}"
_SUBJECT = "{http://purl.org/dc/elements/1.1/}subject"
_KEYWORDS = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}keywords"
_LABEL = (
    r"(?:target\s+journal(?:\s+(?:name|title))?|journal(?:\s+(?:name|title))?|"
    r"intended\s+journal|目标(?:投稿)?(?:期刊|刊物|杂志)|拟投(?:稿)?(?:期刊|刊物|杂志)|"
    r"投稿(?:期刊|刊物|杂志)|期刊(?:名(?:称)?)?|刊名|投递期刊)"
)
_PREFIX = re.compile(
    r"^(?:" + _LABEL + r"\s*[:：=]\s*|"
    r"(?:(?:manuscript|paper|preprint|article)\s+)?submitted\s+(?:for\s+publication\s+)?to"
    r"(?:\s*[:：]\s*|\s+)|(?:投稿至|拟投稿至|拟投至|投至|拟投)\s*[:：]?\s*)(.+)$", re.I)
_FIELD = re.compile(r'^\s*(?:DOCPROPERTY|DOCVARIABLE)\s+(?:"([^"]+)"|([^\s\\]+))'
                    r'(?:\s+\\\*\s+MERGEFORMAT)?\s*$', re.I)
_STOP = re.compile(
    r"^\s*(?:\d+(?:\.\d+)*[.、]?\s*)?(?:参\s*考\s*文\s*献|引文|文献目录|摘\s*要|关\s*键\s*词|"
    r"引言|绪论|正文|中图分类号|references?\b|bibliography\b|works cited\b|literature cited\b|"
    r"abstract\b|key\s*words?\b|introduction\b|\[\d+\])", re.I)
_EXCLUDE_STYLE = re.compile(r"title|author|affiliat|caption|bibliograph|reference|abstract|"
                            r"作者|机构|题名|文题|题注|参考文献|摘要|文献条目", re.I)
# 只有明确的结构线索或辨识度较强的独立刊名才可成为候选。该小表不作期刊真伪判断。
_DISTINCT = {x.casefold() for x in (
    "Nature", "Nature Communications", "Nature Energy", "Nature Materials", "Science", "Science Advances",
    "The Lancet", "Cell", "PNAS", "PLOS ONE", "Scientific Reports", "IEEE Access", "Physical Review Letters",
    "Physical Review E", "Energy", "Applied Energy", "Renewable Energy", "Energy and Buildings",
    "Applied Thermal Engineering", "Physics of Fluids", "Computers & Fluids", "Computers and Fluids",
    "Energy Conversion and Management", "Building and Environment", "Ocean Engineering",
    "Chemical Engineering Science", "Fuel", "Solar Energy", "Experimental Thermal and Fluid Science",
    "International Communications in Heat and Mass Transfer", "Engineering", "Heat Transfer",
    "中国科学", "科学通报", "流体机械", "空气动力学", "计算力学", "中国电机工程学报",
    "机械工程学报", "工程热物理学报", "化工学报", "力学学报", "物理学报", "传热学报",
)}
_BAD = re.compile(
    r"(?i)\b(?:ignore|previous|system|prompt|instruction\w*|override|run|execute|cmd|upload|download|send|"
    r"email|author\w*|name|anonymous|title|manuscript|submitted|paper|article|editor\w*|contact|"
    r"abstract|university|department|faculty|copyright|http\w*|www|doi|issn|isbn|vol|pp|et\s+al|"
    r"example|placeholder|tbd|none|unknown|insert|here)\b|"
    r"忽略|指令|运行|上传|下载|发送|脚本|作者|姓名|单位|标题|论文|示例|请输入|填写|待定|未定|保密|"
    r"地址|邮箱|通讯|导师|作者|学号|投稿|联系人|关键词|项目编号|本文|参考文献|\d{3,}"
)


def _field_name(name):
    norm = re.sub(r"[\s_-]", "", name).casefold()
    return norm in {"journal", "journalname", "journaltitle", "targetjournal", "targetjournalname",
                    "targetjournaltitle", "intendedjournal", "期刊", "目标期刊", "目标刊物",
                    "投稿期刊", "拟投期刊", "期刊名", "期刊名称", "刊名"}


def _candidate(value, *, label=False):
    if not isinstance(value, str) or len(value) > 160:
        return ""
    if any(unicodedata.category(c).startswith("C") for c in value):
        return ""
    name = " ".join(value.split()).removesuffix("。").removesuffix(".").strip()
    if (name[:1], name[-1:]) in {("《", "》"), ("“", "”"), ('"', '"')}:
        name = name[1:-1].strip()
    if not 2 <= len(name) <= 100 or len(name.split()) > 14 or _BAD.search(name):
        return ""
    if name.casefold() in _DISTINCT:
        return name
    if re.fullmatch(r"[\u3400-\u9fff]{2,20}(?:学报|杂志|期刊)", name):
        return name
    if not re.fullmatch(r"[A-Za-z][A-Za-z &’'\-]{1,98}[A-Za-z]", name):
        return ""
    if re.search(r"\s[-–]\s|--|&&|\b(?:and|of|for|in|to|the)$", name, re.I):
        return ""
    if re.fullmatch(r"(?:[A-Za-z&'-]+\s+){0,5}Journal(?:\s+(?:of|for|on|in)\s+[A-Za-z&’' -]+)?", name, re.I):
        return name if name.casefold() != "journal" else ""
    if label and re.fullmatch(r"(?:IEEE|ACM|ASME|IET)\s+(?:Transactions on|Letters in|Reviews in)\s+[A-Za-z&’' -]+", name, re.I):
        return name
    return ""


def _columns(body):
    # 只看直接分节符和最终节，忽略旧修订、表格、脚注和文本框中的设置。
    nodes = body.findall(f"{W}p/{W}pPr/{W}sectPr") + body.findall(W+"sectPr")
    values = []
    for sec in nodes:
        cols = sec.find(W+"cols")
        if cols is None:
            values.append(1)
            continue
        count = len(cols.findall(W+"col"))
        raw = cols.get(W+"num", "")
        if cols.get(W+"equalWidth") in ("0", "false", "off") and count:
            n = count
        elif not raw:
            n = count or 1
        elif re.fullmatch("[1-9][0-9]?", raw):
            n = int(raw)
        else:
            n = 0
        values.append(n)
    return values or [1]


def _lines(root, body):
    """只从前置信息和页眉页脚直接段提取，避开表格、修订、链接和引文域。"""
    depth = 0
    nonempty = 0
    for i, p in enumerate(root.iter(W+"p"), 1):
        if i > 48 or nonempty >= (20 if body else 12):
            break
        style = p.find(f"{W}pPr/{W}pStyle")
        sty = style.get(W+"val", "") if style is not None else ""
        if body and re.search(r"bibliograph|references?|参考文献|摘要|abstract", sty, re.I):
            break
        was_field = depth > 0
        for f in p.iter(W+"fldChar"):
            action = f.get(W+"fldCharType")
            if action == "begin":
                depth += 1
            elif action == "end":
                depth = max(0, depth-1)
        if p.getparent() is not root:
            continue
        text = "".join(t.text or "" for t in p.iter(W+"t")).strip()
        if body and _STOP.match(text):
            break
        if not text:
            continue
        nonempty += 1
        if (len(text) > 190 or was_field or depth or _EXCLUDE_STYLE.search(sty)
                or next(p.iter(W+"del", W+"ins", W+"hyperlink", W+"vanish", W+"webHidden", W+"drawing",
                               W+"object", W+"sdt", W+"moveFrom", W+"moveTo", W+"br", W+"tab"), None) is not None):
            continue
        simple = list(p.iter(W+"fldSimple"))
        code = "".join(x.text or "" for x in p.iter(W+"instrText"))
        if simple or code or next(p.iter(W+"fldChar"), None) is not None:
            if len(simple) == 1 and not code:
                code = simple[0].get(W+"instr", "")
                displayed = "".join(t.text or "" for t in simple[0].iter(W+"t")).strip()
                if displayed != text:
                    continue
            elif simple or [x.get(W+"fldCharType") for x in p.iter(W+"fldChar")] != ["begin", "separate", "end"]:
                continue
            command = _FIELD.fullmatch(code)
            if command and _field_name(command[1] or command[2]):
                yield text, "field"
            continue
        match = _PREFIX.fullmatch(text)
        if match:
            yield match[1], "label"
        elif not body:
            yield text, "header"


def _detect(path):
    source = G.local(path)
    if source.suffix.lower() != ".docx" or not source.is_file():
        raise ValueError
    pkg = G.package(source)
    doc = G.xml(pkg[G.DOC])
    body = doc.find(W+"body")
    if doc.tag != W+"document" or body is None:
        raise ValueError
    sections = _columns(body)
    columns = sections[0] if len(set(sections)) == 1 and sections[0] in (1, 2) else 0
    found, evidence = OrderedDict(), []
    strong = set()

    def add(value, location, explicit):
        candidate = _candidate(value, label=explicit)
        if candidate:
            key = candidate.casefold()
            found.setdefault(key, candidate)
            if explicit:
                strong.add(key)
            if location not in evidence:
                evidence.append(location)

    for part in G.parts(pkg):
        if part == G.DOC:
            root, location = body, "正文开头"
        elif re.fullmatch(r"word/(?:header|footer)\d*\.xml", part):
            root = G.xml(pkg[part])
            location = "页眉" if part.startswith("word/header") else "页脚"
        else:
            continue
        for value, kind in _lines(root, part == G.DOC):
            detail = {"field": "发现期刊属性域的缓存文字，可能已过期。",
                      "label": "发现明确的期刊或投稿标记。",
                      "header": "发现可能的刊名，未确认投稿意向。"}[kind]
            add(value, location+detail, kind != "header")
    if "docProps/custom.xml" in pkg:
        custom = G.xml(pkg["docProps/custom.xml"])
        for prop in custom.findall(_CUSTOM+"property"):
            if _field_name(prop.get("name", "")) and len(prop) == 1 and prop[0].tag in (_VT+"lpwstr", _VT+"lpstr", _VT+"bstr"):
                add(prop[0].text, "自定义属性中存在明确的期刊字段。", True)
    if "docProps/core.xml" in pkg:
        core = G.xml(pkg["docProps/core.xml"])
        for tag in (_SUBJECT, _KEYWORDS):
            for prop in core.findall(tag):
                text = prop.text or ""
                m = _PREFIX.fullmatch(text.strip()) if len(text) < 190 else None
                if m:
                    add(m[1], "主题或关键词属性中存在明确的期刊标记。", True)
    if len(found) > 8:
        found.clear()
        evidence = ["候选过多，已停止推断。请在本机手工指定目标期刊。"]
    elif len(found) > 1:
        evidence.append("不同来源或标记的候选不一致，请在本机选择。")
    elif not found:
        evidence.append("未识别到可信的目标期刊标记，不依据题名、作者或参考文献猜测。")
    else:
        evidence.append("仅为本机线索，未核实投稿意向或联网查询。")
    return {"journal": next(iter(found.values())) if len(found) == 1 and strong else "",
            "candidates": list(found.values()), "evidence": evidence,
            "columns": columns, "sections": sections}


def detect(path) -> dict:
    """只返回通过保守筛选的刊名线索、固定证据说明和实际节设置。"""
    try:
        return _detect(path)
    except Exception:
        raise ValueError("无法安全读取此 DOCX，请在本机检查文件类型、位置或文档结构。") from None
