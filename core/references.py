"""PaperGuard 的离线文献核对。输入、输出都是 word/document.xml 的字节。

只改已有文末编号的外观、编号后的空格和明确的 DOI 前缀。正文引文只读。
所有 paragraph 均为 w:body 的直系 w:p 从 1 起计，空段也计数。位置按
段内可见字符串的 Unicode 字符从 0 起计，右端不包含。无文件和网络访问。
"""
from collections import Counter, defaultdict
import re

from lxml import etree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SPACE = "{http://www.w3.org/XML/1998/namespace}space"
OPTIONS = dict(number_style="square", number_space="one", doi_style="url")
HEADER = re.compile(
    r"(?:(?:第[一二三四五六七八九十百零\d]+章|\d+(?:\.\d+)*|[一二三四五六七八九十]+)[.、．]?)?"
    r"(?:参考文献(?:[（(]?references?[）)]?)?|主要参考文献|参考资料|参考书目|參考文獻|"
    r"references?(?:[（(]?参考文献[）)]?)?|bibliography|workscited|literaturecited|referencescited)")
STOP = re.compile(
    r"(?:附录|附表|补充材料|致谢|鸣谢|作者简介|作者贡献|利益冲突|资金来源|基金项目|数据可用性|"
    r"研究成果|攻读|声明|后记|appendix|appendices|supplement|acknowledg|authorcontribution|"
    r"competinginterest|declaration|conflictofinterest|dataavailability|funding|endnotes|"
    r"figurelegends|captions|abbreviations|listoffigures|additionalinformation|supportinginformation)")
NUMBER = re.compile(
    r"^[ \u3000\xa0]*(?P<left>[\[（(【［]?)(?P<n>[0-9]{1,7})(?P<right>[\])）】］.．、])"
    r"(?P<space>[ \u3000\xa0]*)(?=\S)")
PAIRS = {("[", "]"), ("［", "］"), ("【", "】"), ("(", ")"), ("（", "）"),
         ("", "."), ("", "．"), ("", "、")}
DOI = re.compile(r"(?<![\w.])10\.[0-9]{4,9}/[!-~]+")
PREFIX = re.compile(r"(?<![\w/])(?:doi\s*[:：]\s*(?:https?://(?:dx\.)?doi\.org/)?|"
                    r"https?://(?:dx\.)?doi\.org/)$", re.I)
CITE = re.compile(r"([\[【［])(\s*[0-9][0-9\s,;，；、~～\-–—−]*)([\]】］])")
UNIT = re.compile(r"([0-9]{1,7})(?:\s*[-~～–—−]\s*([0-9]{1,7}))?")
VISIBLE = {W + s for s in ("r", "hyperlink", "sdt", "sdtContent", "fldSimple",
                           "smartTag", "customXml", "ins", "moveTo", "dir", "bdo")}
UNSAFE = {W + s for s in ("pPrChange", "rPrChange", "ins", "del", "numPr", "sectPr",
                          "moveFrom", "moveTo", "vanish", "webHidden", "fldChar", "instrText")}


def _body(data):
    if not isinstance(data, bytes) or len(data) > 64 * 1024**2:
        raise ValueError("请提供不超过 64 MiB 的 word/document.xml 字节")
    parser = ET.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)
    try:
        root = ET.fromstring(data, parser)
    except ET.XMLSyntaxError as exc:
        raise ValueError("文档 XML 语法错误") from exc
    if root.getroottree().docinfo.doctype:
        raise ValueError("拒绝包含 DTD 的 XML")
    if root.tag != W + "document" or len(root.findall(W + "body")) != 1:
        raise ValueError("需要标准过渡型 WordprocessingML 主文档")
    return root.find(W + "body")


def _field_paragraphs(body):
    # 从整个 XML 而非单个段落累计域深度，表格、嵌套域也计算在内。
    depth, invalid, protected = 0, False, set()
    for node in body.iter(W + "p", W + "fldChar"):
        if node.tag == W + "p":
            if depth:
                protected.add(node)
        else:
            kind = node.get(W + "fldCharType")
            if kind == "begin":
                depth += 1
            elif kind == "end" and depth:
                depth -= 1
            elif kind != "separate" or not depth:
                invalid = True
    return protected, invalid or bool(depth)


def _plain(p):
    # 仅允许段落属性及普通文字 run。书签、链接、域、图表、制表符等均会拦截。
    for child in p:
        if child.tag == W + "r":
            if any(r.tag not in (W + "rPr", W + "t") for r in child):
                return False
        elif child.tag != W + "pPr":
            return False
    for e in p.iter():
        if e.tag in UNSAFE or (e.tag == W + "rStyle" and
                               e.get(W + "val", "").lower() in ("hyperlink", "followedhyperlink", "超链接")):
            return False
    return True


def _text(p):
    # 不读取文本框、已删除文字、域指令及图形备用表示。
    def parts(e):
        for n in e:
            if n.tag == W + "t":
                yield n.text or ""
            elif n.tag in (W + "tab", W + "br", W + "cr"):
                yield "\t" if n.tag == W + "tab" else "\n"
            elif n.tag in VISIBLE:
                yield from parts(n)
    return "".join(parts(p))


def _marker(text):
    m = NUMBER.match(text)
    if not m or (m["left"], m["right"]) not in PAIRS or not int(m["n"]):
        return None
    if (not m["left"] and (len(m["n"]) >= 4 or (not m["space"] and text[m.end()].isdigit()))
            or 1500 <= int(m["n"]) <= 2200):
        return None  # 疑似小数或年份。
    return m


def _dois(text):
    return [m.group().rstrip(".,;:") for m in DOI.finditer(text)]


def _doi_prefix(text):
    # 改写时比检测时保守。保留 DOI 的每一个字符，包括大小写和尾部标点。
    found = list(DOI.finditer(text))
    if len(found) != 1:
        return None
    hit = found[0]
    if (text[hit.end():].strip(" \t。；，") or
            not re.fullmatch(r"10\.[0-9]{4,9}/[A-Za-z0-9._;()/:\-]+", hit.group())):
        return None
    prefix = PREFIX.search(text[:hit.start()])
    m = _marker(text)
    if prefix and (not prefix.start() or text[prefix.start()-1] in " \t\u3000\xa0.,;。，；"
                   or (m and prefix.start() == m.end())):
        return prefix
    return None


def _citation_ids(text):
    result = []
    for part in re.split("[,;，；、]", text):
        m = UNIT.fullmatch(part.strip())
        if not m:
            return []
        a, b = int(m[1]), int(m[2] or m[1])
        if not (0 < a <= b and len(result) + b - a < 1000):
            return []
        result.extend(range(a, b + 1))
    return result


def _scan(body):
    fields, malformed = _field_paragraphs(body)
    headings, entries, outside, issues = [], [], [], []
    inside = unsafe_title = False
    if malformed:
        issues.append("复合域边界异常，整篇仅核对。")
    if any(c.tag not in (W + "p", W + "sectPr") for c in body):
        issues.append("表格、内容控件等非直系段落不纳入核对，可能漏检。")
    for i, p in enumerate(body.findall(W + "p"), 1):
        text = _text(p)
        if not text.strip():
            continue
        key = "".join(text.split()).casefold().rstrip("：:")
        style = p.find(W + "pPr/" + W + "pStyle")
        name = style.get(W + "val", "").casefold() if style is not None else ""
        if HEADER.fullmatch(key):
            headings.append(i)
            unsafe_title = (p in fields or any(k.tag in (W+"fldChar", W+"fldSimple", W+"hyperlink",
                                                          W+"ins", W+"del", W+"sdt") for k in p.iter()))
            inside = True
            continue
        if not inside:
            if not headings:
                outside.append((i, text))
            continue
        stop_key = re.sub(r"^(?:第[一二三四五六七八九十百零\d]+章|\d+[.、．]?)", "", key)
        if (STOP.match(stop_key) or re.fullmatch(r"(?:heading|标题)\s*\d+", name)
                or p.find(W + "pPr/" + W + "outlineLvl") is not None):
            inside = False
            continue
        m = _marker(text)
        reasons = []
        if unsafe_title:
            reasons.append("标题含动态或受保护内容")
        if malformed or p in fields:
            reasons.append("复合域")
        if not _plain(p):
            reasons.append("含链接、域、自动编号、修订或复杂对象")
        if not m:
            reasons.append("无可靠手工编号，疑似无编号条目或续段")
        if not reasons and _jobs(p, text, _edits(text, OPTIONS)) is None:
            reasons.append("拟修改的标点、空格或前缀跨文字节点")
        entries.append(dict(paragraph=i, text=text, number=int(m["n"]) if m else None,
                            dois=_dois(text), protected=reasons))
    if len(headings) != 1:
        reason = "检测到多处参考文献标题" if headings else "未识别到参考文献标题"
        issues.append(reason + "，不自动修改。")
        for row in entries:
            row["protected"].append(reason)
    elif not entries:
        issues.append("参考文献标题后没有可识别的直系段落。")
    numbers = Counter(r["number"] for r in entries if r["number"] is not None)
    identifiers = Counter(d.casefold() for r in entries for d in r["dois"])
    for row in entries:
        if numbers[row["number"]] > 1 or any(identifiers[d.casefold()] > 1 for d in row["dois"]):
            row["protected"].append("编号或 DOI 重复，条目身份待确认")
    return headings, entries, outside, issues


def analyze(doc_bytes):
    """输出 JSON 可序列化的原文、文献到引文及引文到文献的双向定位与预警。"""
    headings, entries, outside, issues = _scan(_body(doc_bytes))
    numbers, dois, cites = defaultdict(list), defaultdict(list), defaultdict(set)
    citations = []
    for row in entries:
        i, n = row["paragraph"], row["number"]
        if n is not None:
            numbers[n].append(i)
        for doi in row["dois"]:
            dois[doi.casefold()].append(i)
        if row["protected"]:
            issues.append(f"第 {i} 段只读，" + "、".join(row["protected"]) + "。")
        elif row["dois"] and not _doi_prefix(row["text"]):
            issues.append(f"第 {i} 段 DOI 前缀、位置或数量不明确，保留原显示。")
    for n, ids in numbers.items():
        if len(ids) > 1:
            issues.append(f"编号 {n} 重复，见第 {ids} 段。")
    prev = 0
    for n in sorted(numbers):
        if n > prev + 1:
            issues.append(f"编号不连续，未识别到 {prev + 1} 至 {n - 1}。")
        prev = n
    for doi, ids in dois.items():
        if len(ids) > 1:
            issues.append(f"疑似重复 DOI {doi}，见第 {ids} 段，需人工确认。")
    occurrences = Counter()
    count = 0
    for i, text in outside:
        for match in CITE.finditer(text):
            ns = _citation_ids(match[2]) if (match[1], match[3]) in PAIRS else []
            if not ns:
                issues.append(f"第 {i} 段方括号或引文范围异常，未展开。")
                continue
            count += sum(max(1, len(numbers.get(n, ()))) for n in ns)
            if count > 100000:
                raise ValueError("数字引文映射超过 100000 个，停止核对")
            if len(ns) != len(set(ns)):
                issues.append(f"第 {i} 段同一引文组内重复。")
            for n in ns:
                cites[n].add(i)
            occurrences.update(set(ns))
            citations.append(dict(paragraph=i, text=match.group(), start=match.start(), end=match.end(),
                                  numbers=ns, entries=[numbers.get(n, []) for n in ns]))
    for row in entries:
        ambiguous = row["number"] is None or len(numbers[row["number"]]) != 1 or len(headings) != 1
        row["cited_in"] = sorted(cites.get(row["number"], ())) if not ambiguous else []
        row["citation_count"] = None if ambiguous else occurrences[row["number"]]
    if numbers and len(headings) == 1:
        for n in sorted(cites.keys() - numbers.keys()):
            issues.append(f"引文 {n} 未找到对应手工编号，见第 {sorted(cites[n])} 段。")
        for n in sorted(numbers.keys() - cites.keys()):
            issues.append(f"编号 {n} 未发现正文方括号数字引文，请复核。")
    elif entries:
        issues.append("无法唯一确定数字文献表，仅列出候选，未判定漏引。")
    return dict(issues=issues, entries=entries, citations=citations, headings=headings,
                scope="仅主文档直系段落，正文仅查首个参考文献标题前的方括号数字引文。")


def infer_rules(template_xml_bytes):
    """按维度推断。仅使用明确且一致的可编辑样例，缺失或矛盾的维度保持不变。"""
    _, entries, _, _ = _scan(_body(template_xml_bytes))
    rules = dict.fromkeys(OPTIONS, "keep")
    examples = [r["text"] for r in entries if not r["protected"]]
    marks = [_marker(text) for text in examples]
    if marks and all(m["left"] == "[" and m["right"] == "]" for m in marks):
        rules["number_style"] = "square"
    if marks and all(m["space"] == " " for m in marks):
        rules["number_space"] = "one"
    prefixes = [_doi_prefix(text) for text in examples if _dois(text)]
    if prefixes and all(p and p.group() == "https://doi.org/" for p in prefixes):
        rules["doi_style"] = "url"
    return rules


def _edits(text, rules):
    m = _marker(text)
    spans = []
    if rules.get("number_style") == "square":
        spans.extend([(*m.span("left"), "["), (*m.span("right"), "]")])
    if rules.get("number_space") == "one":
        spans.append((*m.span("space"), " "))
    if rules.get("doi_style") == "url":
        prefix = _doi_prefix(text)
        if prefix:
            spans.append((*prefix.span(), "https://doi.org/"))
    return [(a, b, value) for a, b, value in spans if text[a:b] != value]


def _jobs(p, text, edits):
    # 先验证整段全部编辑的归属，再从后向前修改。跨 run 的替换整段跳过。
    nodes, jobs, pos = [], [], 0
    for t in p.iter(W + "t"):
        if t.text:
            nodes.append((pos, pos + len(t.text), t))
            pos += len(t.text)
    if pos != len(text):
        return None
    for a, b, new in edits:
        if a == b and new == " ":
            node = next(((x, t) for x, y, t in nodes if x < a <= y), None)
        else:
            node = next(((x, t) for x, y, t in nodes if x <= a < y and b <= y), None)
        if node is None:
            return None
        jobs.append((*node, a, b, new))
    return jobs


def _rewrite(p, text, edits):
    jobs = _jobs(p, text, edits)
    if jobs is None:
        return None
    result = text
    for start, node, a, b, new in reversed(jobs):
        result = result[:a] + new + result[b:]
        node.text = node.text[:a-start] + new + node.text[b-start:]
        if node.text and (node.text[0].isspace() or node.text[-1].isspace()):
            node.set(SPACE, "preserve")
    if (_text(p) != result or not _marker(result) or _marker(text)["n"] != _marker(result)["n"]
            or _dois(text) != _dois(result)):
        raise ValueError("修改后的编号、DOI 或文字映射与原稿不一致，已停止")
    return result


def format_refs(doc_bytes, rules):
    """返回 (XML 字节, 改动清单)。禁止通用替换、重排、改号或增删条目。"""
    if not isinstance(rules, dict) or any(k not in OPTIONS or v not in ("keep", OPTIONS[k])
                                          for k, v in rules.items()):
        raise ValueError("文献规则仅支持 number_style=square、number_space=one、doi_style=url 或 keep")
    body = _body(doc_bytes)
    _, entries, _, _ = _scan(body)
    paragraphs = body.findall(W + "p")
    changes = []
    for row in entries:
        if row["protected"]:
            continue
        i, before = row["paragraph"], row["text"]
        edits = _edits(before, rules)
        if edits:
            after = _rewrite(paragraphs[i-1], before, edits)
            if after is not None:
                changes.append(dict(paragraph=i, before=before, after=after))
    if not changes:
        return doc_bytes, []
    tree = body.getroottree()
    return (ET.tostring(tree, encoding="UTF-8", xml_declaration=True, standalone=tree.docinfo.standalone),
            changes)
