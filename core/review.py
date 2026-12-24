"""PaperGuard 的本机只读核查。run 的返回值属于私密报告，不应进入运行日志。

只解析显式选择的文件，不解析文中路径指向的对象，不启动办公软件或模型。
调用方负责在进入本模块前按任务目录策略验证文件所在位置及授权范围。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import ZipFile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
O = "{urn:schemas-microsoft-com:office:office}"

LABELS = {
    "headings": "标题层级", "captions": "图表题注", "links": "内部链接",
    "blind": "双盲风险", "table": "表格", "equation": "公式",
    "language": "语言", "data": "数据", "statistics": "统计",
    "logic": "论证", "review": "模拟审稿", "integrity": "诚信线索",
    "submission": "投稿", "cfd": "CFD",
}


@dataclass
class Row:
    loc: str
    text: str
    style: str = ""


class Report:
    def __init__(self, tasks):
        self.tasks = tasks
        self.rows: list[Row] = []
        self.details = []
        self.notes = []
        self.counts = Counter()
        self.truncated = set()

    def add(self, task, loc, evidence, advice, level="P2", status="待核实", excerpt=""):
        if self.counts[task] >= 100:
            self.truncated.add(task)
            return
        self.counts[task] += 1
        self.details.append({
            "check": task, "location": loc, "evidence": evidence,
            "level": level, "status": status, "suggestion": advice,
            "excerpt": excerpt, "reviewed": False,
        })

    def note(self, task, description):
        self.notes.append(f"{LABELS[task]}　{description}")

    def result(self):
        for task in sorted(self.truncated):
            self.note(task, "仅列前 100 项，尚有未列出的项目。")
        self.notes.append("仅执行本地规则。未接入经验证的本地模型，涉及语义判断的能力"
                          "已停用。未联网、未运行宏或进行改稿。无提示不能证明检查对象合规。")
        self.details.sort(key=lambda d: d["level"])
        issues = [
            f'{d["level"]} {LABELS[d["check"]]} · {d["location"]} · '
            f'{d["status"]}　{d["evidence"]} {d["suggestion"]}'
            for d in self.details
        ]
        return {
            "issues": issues,
            "summary": f"已选 {len(self.tasks)} 项本地检查，列出 {len(issues)} 条提示。"
                       "适用情况及未验证项见检查范围。",
            "details": self.details,
            "coverage": " ".join(self.notes),
        }


class Package:
    """仅读取已知文件，不解压到文件系统，不处理外部实体。"""
    def __init__(self, z):
        self.z = z
        self.names = set(z.namelist())
        if len(self.names) != len(z.infolist()) or len(self.names) > 10000:
            raise ValueError("DOCX 部件重复或过多，检查已中止")
        self.remaining = 160 << 20

    def xml(self, name):
        from lxml import etree
        if name not in self.names:
            return None
        size = self.z.getinfo(name).file_size
        if size > 64 << 20 or size > self.remaining:
            raise ValueError("DOCX XML 超出检查上限")
        self.remaining -= size
        root = etree.fromstring(self.z.read(name), parser=etree.XMLParser(
            resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False))
        if root.getroottree().docinfo.doctype:
            raise ValueError("拒绝带 DTD 的文档")
        return root


def _val(node, path):
    el = node.find("/".join(W + part for part in path.split("/")))
    return el.get(W + "val", "") if el is not None else ""


def _level(p, sty, styles):
    level, seen = _val(p, "pPr/outlineLvl"), set()
    while not level and sty in styles and sty not in seen:
        seen.add(sty)
        style = styles[sty]
        level = _val(style, "pPr/outlineLvl")
        if not level:
            m = re.fullmatch(r"(?:heading|标题)\s*([1-9])", _val(style, "name"), re.I)
            if m:
                return int(m[1])
        sty = _val(style, "basedOn")
    return 1 + int(level) if re.fullmatch("[0-8]", level) else None


def _links(a, doc, pkg, positions):
    rels = pkg.xml("word/_rels/document.xml.rels")
    relids = {x.get("Id") for x in rels} if rels is not None else set()
    marks = {x.get(W + "name") for x in doc.iter(W+"bookmarkStart")}
    marks.add("_GoBack")
    missing = set()
    for x in doc.iter(W+"hyperlink"):
        rid, mark = x.get(R+"id"), x.get(W+"anchor")
        loc = positions.get(next(x.iterancestors(W+"p"), None), "主文档")
        if rid and rid not in relids:
            a.add("links", loc, "超链接关系 ID 未出现在主文档关系表中。", "检查链接目标。", "P1", "已核实")
        elif mark and not rid and mark not in marks:
            missing.add((loc, mark))
    for p, loc in positions.items():
        code = "".join((x.text or "") if x.tag == W+"instrText" else "\n"
                       for x in p.iter(W+"fldChar", W+"instrText"))
        code += "\n" + "\n".join(x.get(W+"instr", "") for x in p.iter(W+"fldSimple"))
        for m in re.finditer(r'(?im)^[ \t]*(?:REF|PAGEREF|NOTEREF)[ \t]+(?:"([^"]+)"|([^\s\\]+))', code):
            key = m[1] or m[2]
            if key not in marks:
                missing.add((loc, key))
    for loc, count in sorted(Counter(k for k, _ in missing).items()):
        a.add("links", loc, f"{count} 个内部链接或引用目标在主文档中未找到同名书签。",
              "核对目标所在部件及域代码。", "P1")
    for row in a.rows:
        if re.search(r"错误[!！]\s*(?:未找到引用源|未定义书签)|Error!\s*(?:Reference source not found|Bookmark not defined)", row.text, re.I):
            a.add("links", row.loc, "出现 Word 域错误提示文字。", "核对实际域结果。", "P1")
    a.note("links", "核对主文档超链接关系、内部书签、REF、PAGEREF、NOTEREF 与域错误文字。"
           "未刷新域、打开链接或验证动态更新。跨段及嵌套域需人工复核。")


def _tables(a, doc):
    tables = list(doc.iter(W+"tbl"))
    for i, table in enumerate(tables, 1):
        loc = f"表格对象 {i}"
        cols = len(table.findall(f"{W}tblGrid/{W}gridCol"))
        rows = table.findall(W+"tr")
        if not rows:
            a.add("table", loc, "未找到直接行节点。", "检查是否有结构化控件或嵌套表。")
            continue
        header = rows[0].find(f"{W}trPr/{W}tblHeader")
        if len(rows) >= 15 and (header is None or header.get(W+"val") in ("0", "false", "off")):
            a.add("table", loc, f"有 {len(rows)} 行，首行未启用跨页重复。",
                  "渲染后确认是否跨页及模板是否要求重复表头。", "P3", "建议")
        for j, row in enumerate(rows, 1):
            cells = row.findall(W+"tc")
            locrow = f"{loc} 第 {j} 行"
            if not cells:
                a.add("table", locrow, "未见直接单元格节点。", "检查行包装及表格结构。")
                continue
            widths = [_val(c, "tcPr/gridSpan") or "1" for c in cells]
            widths += [_val(row, f"trPr/grid{side}") or "0" for side in ("Before", "After")]
            if any(not re.fullmatch("[0-9]{1,6}", n) for n in widths):
                a.add("table", locrow, "列跨度属性无法解析。", "对照原表检查合并关系。")
            elif cols and sum(map(int, widths)) != cols:
                a.add("table", locrow, f"可见单元格的合并跨度及两侧留列合计为 {sum(map(int, widths))}，"
                      f"表格网格为 {cols} 列。", "核对行列对应、合并及隐藏单元格。", "P1")
    a.note("table", f"检查 {len(tables)} 张表的直接行、列跨度与长表重复表头标记。"
           "不判断数据正误、跨页位置或三线表合规性。")


def _equations(a, doc, positions):
    numbers = defaultdict(list)
    targets = defaultdict(list)
    omml = list(doc.iter(M+"oMath"))
    ole = sum("equation" in x.get("ProgID", "").lower() or "mathtype" in x.get("ProgID", "").lower()
              for x in doc.iter(O+"OLEObject"))
    for obj in omml:
        if not any((x.text or "").strip() for x in obj.iter(M+"t", W+"t")):
            loc = positions.get(next(obj.iterancestors(W+"p"), None), "主文档")
            a.add("equation", loc, "原生公式未提取到数学文字。", "检查占位符、特殊符号或对象损坏。", "P1")
    for p, row in zip(positions, a.rows):
        if next(p.iter(M+"oMath", O+"OLEObject"), None) is not None:
            n = re.search(r"[(（](\d{1,6}(?:[.-]\d{1,6})*)[）)]$", row.text)
            if n:
                numbers[n[1]].append(row.loc)
        for m in re.finditer(r"(?:公式|式|eq(?:uation)?\.?)\s*[（(](\d{1,6}(?:[.-]\d{1,6})*)[）)]", row.text, re.I):
            targets[m[1]].append(row.loc)
    for num, locs in numbers.items():
        if len(locs) > 1:
            a.add("equation", "、".join(locs[:4]), f"公式所在段的尾号 ({num}) 多次出现。",
                  "核对分章计数和编号是否属于同一公式。")
    for num, locs in targets.items():
        if num not in numbers:
            a.add("equation", locs[0], f"式 ({num}) 未匹配到同段可见尾号。", "核对表格内独立编号、浮动对象和公式域。")
    a.note("equation", f"发现 {len(omml)} 个原生公式和 {ole} 个可识别的嵌入公式对象。"
           "检查空载荷线索、同段括号编号及显式引用。未打开嵌入对象或验证数学含义、可编辑性及更新能力。")


CONTACT = re.compile(r"@[\w.-]{1,150}\.[a-z]{2,20}\b|\bORCID\b|通讯作者|通信作者|corresponding author|"
                     r"姓名\s*[：:]|导师\s*[：:]|学号\s*[：:]|身份证号|作者简介|个人简历|"
                     r"基金项目|致\s*谢|acknowledg(?:e)?ments?|author affiliation|"
                     r"本课题组|本实验室|our previous (?:study|work)", re.I)


def _word_blind(a, doc, pkg):
    core = pkg.xml("docProps/core.xml")
    if core is not None and any((x.text or "").strip() for x in core.iter()
                                if str(x.tag).endswith(("}creator", "}lastModifiedBy"))):
        a.add("blind", "文档属性", "作者或上次修改者字段非空。", "核对匿名投稿副本的属性。", "P1", "已核实")
    for prefix, label in [("word/comments", "批注"), ("word/people", "人员"),
                          ("docProps/custom.", "自定义属性"), ("word/embeddings/", "嵌入对象")]:
        if any(n.startswith(prefix) for n in pkg.names):
            a.add("blind", label, f"包中存在{label}部件。", "在本机核对是否含身份信息。")
    changes = sum(1 for _ in doc.iter(W+"ins", W+"del", W+"moveFrom", W+"moveTo"))
    if changes:
        a.add("blind", "主文档修订", f"发现 {changes} 个增删或移动修订节点。",
              "检查修订作者。原稿应保留修订。", "P1", "已核实")
    for name in sorted(pkg.names):
        part = re.fullmatch(r"word/(header|footer)([0-9]{1,6})\.xml", name)
        if part:
            root = pkg.xml(name)
            text = "".join(t.text or "" for t in root.iter(W+"t"))
            if CONTACT.search(text) or re.search(r"大学|学院|university|institute of", text, re.I):
                loc = ("页眉" if part[1] == "header" else "页脚") + part[2]
                a.add("blind", loc, "含联系信息或单位词线索。", "核对匿名稿页眉页脚。")
    a.note("blind", "核对 DOCX 属性、修订、人员及嵌入部件、页眉页脚与文本标记。")


def _word(a, z):
    pkg = Package(z)
    doc = pkg.xml("word/document.xml")
    if doc is None or doc.tag != W+"document":
        raise ValueError("不支持的主文档类型")
    style = pkg.xml("word/styles.xml")
    styles = {s.get(W+"styleId"): s for s in style.iter(W+"style")} if style is not None else {}
    positions, last, count = {}, None, 0
    for i, p in enumerate(doc.iter(W+"p"), 1):
        if next(p.iterancestors(W+"del", W+"moveFrom"), None) is not None:
            continue
        loc = positions[p] = f"第 {i} 段"
        text = "".join(t.text or "" for t in p.iter(W+"t")
                       if next(t.iterancestors(W+"p"), None) is p).strip()
        sty = _val(p, "pPr/pStyle")
        a.rows.append(Row(loc, text, _val(styles[sty], "name") if sty in styles else sty))
        if "headings" in a.tasks:
            lv = _level(p, sty, styles)
            if lv:
                count += 1
                if last and lv > last+1:
                    a.add("headings", loc, f"标题从 {last} 级跳至 {lv} 级。", "核对模板大纲层级。")
                if not text:
                    a.add("headings", loc, f"{lv} 级标题未提取到普通文字。", "核对是否为留白段或域。")
                last = lv
    a.notes.append(f"DOCX 已处理 {len(positions)} 段。主文档段号按 XML 顺序，含表格及空段。"
                   "隐藏文字、未决修订和兼容分支可能影响结果。")
    if "headings" in a.tasks:
        a.note("headings", f"按大纲级别和样式继承链识别 {count} 个标题，检查跳级及空标题。")
        if not count:
            a.add("headings", "全文", "未识别到标题层级。", "确认是否全为手工标题。")
    if "links" in a.tasks:
        _links(a, doc, pkg, positions)
    if "table" in a.tasks:
        _tables(a, doc)
    if "equation" in a.tasks:
        _equations(a, doc, positions)
    if "blind" in a.tasks:
        _word_blind(a, doc, pkg)
    if "integrity" in a.tasks:
        seen = {}
        for x in doc.iter(A+"blip"):
            rid = x.get(R+"embed")
            loc = positions.get(next(x.iterancestors(W+"p"), None), "主文档")
            if rid and rid in seen:
                a.add("integrity", f"{seen[rid]}、{loc}", "同一内嵌图像关系被多次使用。",
                      "核对是否为合理重复、不同裁切或版式复用。", "P3")
            elif rid:
                seen[rid] = loc
        a.note("integrity", "检查同一个内嵌图像关系的复用，未比较像素或不同图像关系。")


def _pdf(a, path):
    from pypdf import PdfReader
    unsupported = a.tasks & {"headings", "table", "equation"}
    for task in sorted(unsupported):
        a.note(task, "PDF 无可核验的 Word 原生结构，本项未验证。")
    with path.open("rb") as f:
        reader = PdfReader(f, strict=True)
        if reader.is_encrypted or not len(reader.pages):
            raise ValueError("无法读取受保护或空白的 PDF")
        if "blind" in a.tasks:
            if (reader.metadata or {}).get("/Author"):
                a.add("blind", "PDF 元数据", "作者字段非空。", "核对匿名副本。", "P1", "已核实")
            root = reader.trailer["/Root"]
            if "/Metadata" in root:
                a.add("blind", "PDF 元数据", "含 XMP 元数据流。", "另行核实署名及软件用户字段。", "P3")
            if "/Names" in root and "/EmbeddedFiles" in root["/Names"]:
                a.add("blind", "PDF 附件", "含内嵌文件目录。", "核对附件身份信息。")
            a.note("blind", "核对 PDF 作者字段、XMP 存在性、附件目录及批注署名。")
        empty, sizes = 0, []
        for i, page in enumerate(reader.pages, 1):
            loc = f"第 {i} 页"
            if "submission" in a.tasks:
                sizes.append(tuple(round(float(d)*float(page.user_unit)*25.4/72, 1)
                                   for d in (page.cropbox.width, page.cropbox.height)))
            if a.tasks & {"links", "blind"}:
                for ref in page["/Annots"] if "/Annots" in page else []:
                    obj = ref.get_object()
                    if "blind" in a.tasks and obj.get("/T") and obj.get("/Subtype") != "/Widget":
                        a.add("blind", loc, "批注标题或作者非空。", "核对批注身份信息。")
                    if "links" in a.tasks and obj.get("/Subtype") == "/Link" and not any(
                            name in obj for name in ("/Dest", "/A", "/AA")):
                        a.add("links", loc, "链接注释缺少目标或动作字段。", "核对跳转目标。")
            if not a.tasks - unsupported - {"links"}:
                continue
            lines = (page.extract_text() or "").splitlines()
            if not any(x.strip() for x in lines):
                empty += 1
                if "submission" in a.tasks:
                    a.add("submission", loc, "未提取到文字。", "查看是否为空白、插图页或扫描页。")
            for j, text in enumerate(lines, 1):
                if text.strip():
                    a.rows.append(Row(f"{loc} 提取行 {j}", text.strip()))
        if sizes:
            mode = Counter(sizes).most_common(1)[0][0]
            for i, wh in enumerate(sizes, 1):
                if any(abs(x-y) > 1 for x, y in zip(wh, mode)):
                    a.add("submission", f"第 {i} 页", f"裁切框 {wh[0]} × {wh[1]} mm 与常见尺寸不同。",
                          "核对是否为横向表格或特殊页面。")
        if "links" in a.tasks:
            a.note("links", "仅检查 PDF 链接注释是否声明目标或动作，未执行动作或访问目标。")
        a.notes.append(f"PDF 共 {len(reader.pages)} 页，未做 OCR。提取时有 {empty} 页未获得文字。"
                       "提取行序可能不同于实际阅读顺序，未检查实际渲染。")


_LABEL = re.compile(r"(?<![A-Za-z])(?P<type>图|表|fig(?:ure)?\.?|table)\s*"
                    r"(?P<n>[0-9]{1,6}(?:[.－–-][0-9]{1,6}){0,3})(?![0-9])", re.I)


def _captions(a):
    caps, refs = defaultdict(list), defaultdict(list)
    for row in a.rows:
        if re.match(r"^(?:toc|table of figures|图表目录|目录)", row.style, re.I):
            continue
        for m in _LABEL.finditer(row.text):
            key = ("图" if m["type"].lower().startswith(("图", "f")) else "表") + m["n"]
            tail = row.text[m.end():]
            tagged = re.search(r"caption|题注|图题|表题", row.style, re.I)
            possible = (not tail or re.match(r"^[\s:：.、]", tail)) and not re.match(
                r"^\s*(?:shows?\b|lists?\b|presents?\b|illustrates?\b|is\b|compares?\b|"
                r"所示|为|中|给出|展示|说明|位于|见第|列出|列示|表明|描述了|反映了|显示了)", tail, re.I)
            if m.start() == 0 and (tagged or possible):
                caps[key].append(row.loc)
            else:
                refs[key].append(row.loc)
    for key, locs in caps.items():
        if len(locs) > 1:
            a.add("captions", "、".join(locs[:4]), f"{key} 疑似重复编号。", "核对双语题注、续表及章节编号。")
        if key not in refs:
            a.add("captions", locs[0], f"未识别到对应 {key} 的单项文字引用。", "核对区间及图组引用。", "P3")
    for key, locs in refs.items():
        if key not in caps:
            a.add("captions", locs[0], f"出现 {key}，未匹配题注。", "核对题注、附录及交叉引用。")
    a.note("captions", f"识别 {sum(map(len, caps.values()))} 个题注候选。按中英文标签及数字匹配，"
           "范围、附录、目录、双语题注和分章编号可能造成误报或漏报。")


_NUM = r"[+−-]?(?:\d{1,18}(?:\.\d{1,16})?|\.\d{1,16})(?:[Ee][+−-]?\d{1,3})?"
_END = r"(?!\d|\.\d|[eE][+−-]?\d|\s*×)"
_MEASURE = re.compile(
    r"(?<![A-Za-z0-9_])([a-zA-Z][a-zA-Z_0-9]{0,16}|温度|压力|效率|流速|转速|准确率|误差率|样本量)"
    r"\s*(?:[=＝:：]|为)\s*(" + _NUM + r")\s*"
    r"(mm|cm|km|m/s|kg|g|Hz|kPa|MPa|Pa|°C|℃|K|W|s|ms|m|%|％)(?![a-zA-Z/²³])")
_RATIO = re.compile(r"(?<![\d.])(\d{1,9})\s*[/／]\s*(\d{1,9})\s*[（(]\s*(\d{1,4}(?:\.\d{1,5})?)\s*[%％]\s*[)）]")
_STAT = re.compile(r"(?<![a-zA-Z0-9_])(p(?:[- ]?value)?|r|n|SD|SE|标准差|标准误|样本量|相关系数|P值)"
                   r"\s*(?:[=＝:：]|为)\s*(" + _NUM + r")" + _END + r"(?!\s*[%％])", re.I)
_CI = re.compile(r"(?:\bCI|置信区间)\s*[=:：]?\s*[(（\[]\s*(" + _NUM + r")\s*[,，]\s*("
                 + _NUM + r")\s*[\]）)]", re.I)


def _decimal(s):
    try:
        return Decimal(s.replace("−", "-"))
    except InvalidOperation:
        raise ValueError("数值格式无法安全解析") from None


def _data(a):
    seen = {}
    for row in a.rows:
        for m in _RATIO.finditer(row.text):
            x, y, pct = map(_decimal, m.groups())
            if y == 0:
                a.add("data", row.loc, "疑似计数比例的分母为零。", "确认该写法是否表示计数。", "P1", excerpt=m[0])
            elif abs(x*100/y-pct) > Decimal("0.5").scaleb(pct.as_tuple().exponent):
                a.add("data", row.loc, "计数比与括号内百分比差异超出末位取整范围。",
                      "核实分母、人群、缺失值及舍入方式。", "P1", excerpt=m[0])
        for m in _MEASURE.finditer(row.text):
            key = (m[1], m[3])
            value = _decimal(m[2])
            if key in seen and seen[key][1] != value and row.loc != seen[key][0]:
                here = seen[key]
                a.add("data", f"{here[0]}、{row.loc}", "相同指标标记和单位下出现不同赋值，适用条件未知。",
                      "先核实工况、时间、样本、精度和误差范围。多组数据可合理不同。", "P3",
                      excerpt=f"{here[2]} / {m[0]}")
            else:
                seen[key] = (row.loc, value, m[0])
    a.note("data", "核对 n/N（百分比）取整与常见单位的显式同名赋值。"
           "未建立工况或图表语义映射，不能断言数值矛盾。")


def _stats(a):
    for row in a.rows:
        for m in _STAT.finditer(row.text):
            key, value = m[1].lower(), _decimal(m[2])
            issue = ""
            if key.startswith("p") and not 0 <= value <= 1:
                issue = "若该标记表示 p 值，则超出 [0, 1]。"
            elif key in ("r", "相关系数") and abs(value) > 1:
                issue = "若该标记表示相关系数，则绝对值超过 1。"
            elif key in ("sd", "se", "标准差", "标准误") and value < 0:
                issue = "疑似标准差或标准误为负数。"
            elif key in ("n", "样本量") and (value < 0 or value != value.to_integral_value()):
                issue = "若该标记表示原始样本计数，则不是非负整数。"
            if issue:
                a.add("statistics", row.loc, issue, "先排除同名物理量、加权值或不同单位，再核对原始记录。",
                      "P1", excerpt=m[0])
        for m in _CI.finditer(row.text):
            if _decimal(m[1]) > _decimal(m[2]):
                a.add("statistics", row.loc, "置信区间候选的第一端点大于第二端点。",
                      "核对区间顺序、负号和单位。", "P1", excerpt=m[0])
    a.note("statistics", "检查显式 p、r、SD、SE、n 及区间端点的取值线索。"
           "变量可同名。未读原始数据、复算模型或判断检验方法适用性。")


def _language(a):
    for row in a.rows:
        for pattern, evidence in (
            (r"([，。；：、,;])\1+", "有连续重复标点。"),
            (r"(?i)\b(the|a|an|is|are|was|were|of|in|to|and)\s+\1\b", "相邻英文功能词重复。"),
            (r"的的|进行进行|通过通过|表明表明|结果结果", "疑似叠字或重复词。"),
        ):
            m = re.search(pattern, row.text)
            if m:
                a.add("language", row.loc, evidence, "对照原稿确认是否为笔误。", excerpt=m[0])
        if any(row.text.count(x) != row.text.count(y) for x, y in [("（", "）"), ("【", "】")]):
            a.add("language", row.loc, "同段中文括号数量不成对。", "核对跨行、编号和中英文括号混排。", "P3")
    a.note("language", "检查常见重复标点、叠词和中文括号。未进行语法、术语或学术写作语义评估。")


_CFD = {
    "几何尺寸": r"几何|几何尺寸|计算域|geometry|geometrical|computational domain",
    "网格独立性": r"网格.{0,12}(?:无关|独立|收敛|敏感)|(?:mesh|grid)[ -](?:independen|sensitivit|convergence)|\bGCI\b",
    "控制方程": r"控制方程|连续性方程|纳维|动量方程|governing equation|navier.stokes",
    "边界条件": r"边界条件|入口条件|boundary condition|inlet condition",
    "流态与湍流模型": r"层流|湍流|紊流|laminar|turbulen|\b(?:RANS|LES|SST|DNS)\b",
    "收敛判据": r"残差|收敛标准|收敛条件|收敛判据|residual|convergence criter",
    "守恒检查": r"守恒|不平衡|质量平衡|conservation|(?:mass|energy) (?:im)?balance",
    "实验或基准验证": r"实验对比|实验验证|验证实验|实验数据|基准算例|validat|benchmark|experimental data",
    "无量纲数": r"无量纲|雷诺数|普朗特数|马赫数|reynolds|dimensionless|\b(?:Re|Ma|Pr|Nu)\s*[=:]",
    "复现参数": r"离散格式|求解设置|求解器|离散方法|solver|discretiz|discretis",
}


def _signals(a):
    signals = {
        "方法": r"研究方法|材料与方法|实验方法|试验方法|计算方法|数值方法|仿真方法|方法学|methods?\b|methodology|simulation setup",
        "结果": r"结果|发现|results?\b|findings?\b",
        "局限": r"局限|不足之处|适用范围|limitation|scope of applicability",
        "摘要": r"摘\s*要|\babstract\b",
        "关键词": r"关键[词字]|\bkey[ -]?words?\b",
        "利益冲突": r"利益冲突|竞争性利益|conflict[s]? of interest|competing interests",
        "数据可用性": r"数据可用性|数据获取|数据共享|data availability|availability of data",
        "结论": r"结论|结语|conclusions?\b",
        "研究目标": r"目标|旨在|目的|we aim|objective|purpose",
    }
    if "cfd" in a.tasks:
        signals.update(_CFD)
        signals["瞬态"] = r"瞬态|非稳态|非定常|transient|unsteady"
        signals["时间步独立性"] = r"时间步.{0,14}(无关|独立|收敛|敏感)|time[ -]?step.{0,15}(independen|sensitivity|convergence)"
    hits = {}
    for key, regex in signals.items():
        rule = re.compile(regex, re.I)
        for row in a.rows:
            if rule.search(row.text):
                hits[key] = row.loc
                break
    if "cfd" in a.tasks:
        candidates = list(_CFD)
        if "瞬态" in hits:
            candidates.append("时间步独立性")
        for key in candidates:
            if key not in hits:
                location = hits["瞬态"] if key == "时间步独立性" else "全文可提取文字"
                a.add("cfd", location, f"未命中“{key}”相关术语。", "确认是否适用，核实等价表述、公式和附录。",
                      "P3", "建议")
        a.note("cfd", f"在 {len(candidates)} 组术语中命中 {sum(k in hits for k in candidates)} 组。"
               "识别到瞬态线索才查时间步独立性。未检查流场、色标或量纲，未验证求解正确性。")
    if "review" in a.tasks:
        for role, marker, tip in [
            ("方法", "方法", "研究过程和复现条件是否交代充分？"),
            ("质疑", "局限", "最重要的适用条件和失效情形是什么？"),
            ("编辑", "研究目标", "读者能否定位研究问题和目标？"),
        ]:
            if marker not in hits:
                a.add("review", "全文可提取文字", f"{role}视角未识别到“{marker}”表述。", tip, "P3", "建议")
        a.note("review", "编辑、方法和质疑视角仅为关键词触发的复核问题。无独立评审，"
               "未评估创新性或生成录用预测。")
    if "logic" in a.tasks:
        if "结论" in hits and "结果" not in hits:
            a.add("logic", hits["结论"], "识别到结论词但未定位结果词。", "按稿件类型核对结论证据及其位置。", "P3")
        for row in a.rows:
            m = re.search(r"绝对证明|全球首创|世界首创|彻底解决|在所有情况下|无一例外|the first ever|universally valid", row.text, re.I)
            if m:
                a.add("logic", row.loc, "检测到强断言词。", "区分引文、否定和作者主张，核对证据及适用边界。", "P3", excerpt=m[0])
        a.note("logic", "只查强断言和结果、结论的文字线索。未评估因果关系或全球首创性。")
    if "submission" in a.tasks:
        for row in a.rows:
            if re.search(r"\b(?:TODO|TBD|AUTHOR NAME|INSERT TITLE HERE)\b|此处填写|点击此处输入|待补充|待填写", row.text, re.I):
                a.add("submission", row.loc, "出现疑似未填写的模板文字。", "请作者核对，避免提交占位内容。", "P1")
        missing = [k for k in ("摘要", "关键词", "利益冲突", "数据可用性") if k not in hits]
        if missing:
            a.add("submission", "全文可提取文字", "未定位关键词组“" + "、".join(missing) + "”。",
                  "按目标单位要求确定是否适用，核对单独提交的声明。", "P3", "建议")
        chars = sum(len(re.findall(r"[\u3400-\u9fff]", r.text)) for r in a.rows)
        words = sum(len(re.findall(r"[A-Za-z]+(?:[’-][A-Za-z]+)*", r.text)) for r in a.rows)
        a.note("submission", f"全文提取约 {chars} 个汉字及 {words} 个拉丁字母词，含表格等可提取文本。"
               "未载入期刊限额或投稿指南，未核对附件和正式计词口径。")


def _text(a, path):
    if "blind" in a.tasks:
        if re.search(r"作者|姓名|学号|[\w.+-]+@|(?<!\d)\d{8,15}(?!\d)", path.name):
            a.add("blind", "文件名", "文件名中含疑似身份或编号标记。", "核对提交文件命名，不在报告抄录文件名。")
        for i, row in enumerate(a.rows):
            if CONTACT.search(row.text) or (i < 20 and re.search(r"大学|学院|university|institute of", row.text, re.I)):
                a.add("blind", row.loc, "出现联络、机构、自引或署名相关词。", "按盲审要求核对。")
        a.note("blind", "仅提示文本和元数据线索。未识别图片内身份信息，未执行匿名化。")
    if not any(r.text for r in a.rows):
        for task in sorted(a.tasks - {"blind", "headings", "table", "equation", "links"}):
            a.note(task, "未提取到可分析文字，文本检查未验证。")
        return
    if "integrity" in a.tasks:
        seen = {}
        for row in a.rows:
            content = re.sub(r"\s+", " ", row.text)
            if len(content) < 40:
                continue
            if content in seen:
                a.add("integrity", f"{seen[content]}、{row.loc}", "稿内长段落在合并空白后相同。",
                      "核实是否为术语定义、合理复用或重复粘贴。")
            else:
                seen[content] = row.loc
        a.note("integrity", "仅比较本稿至少 40 字符的完整段落或 PDF 提取行。"
               "未查询外部语料或历史稿，不推断不端、重复率或生成来源。")
    for key, fn in [("captions", _captions), ("language", _language), ("data", _data), ("statistics", _stats)]:
        if key in a.tasks:
            fn(a)
    if a.tasks & {"logic", "review", "submission", "cfd"}:
        _signals(a)


def run(path: Path, checks: list[str]) -> dict:
    """按选定英文 ID 运行本地规则。不写文件，不读取同目录中的其他材料。"""
    if isinstance(checks, str):
        raise ValueError("检查项目须为 ID 列表")
    tasks = set(checks)
    if tasks - LABELS.keys():
        raise ValueError("含不支持的检查项目")
    a = Report(tasks)
    if not tasks:
        a.notes.append("未选择检查，未读取材料。")
        return a.result()
    path = Path(path)
    if str(path).startswith(("\\\\", "//")) or path.is_symlink() or not path.is_file():
        raise ValueError("仅检查已授权的本地普通文件")
    if path.suffix.lower() not in (".docx", ".pdf"):
        raise ValueError("只支持 DOCX 或 PDF")
    try:
        if path.suffix.lower() == ".docx":
            with ZipFile(path) as z:
                _word(a, z)
        else:
            _pdf(a, path)
        _text(a, path)
    except ImportError:
        missing = "lxml" if path.suffix.lower() == ".docx" else "pypdf"
        raise RuntimeError(f"本地缺少可用的 {missing}，检查未执行") from None
    except Exception:
        # 解析器异常可能含用户路径、文段或元数据，不将其写入日志。
        raise ValueError("检查未完成，请在本机核对格式、加密状态、文件大小或部件完整性") from None
    return a.result()
