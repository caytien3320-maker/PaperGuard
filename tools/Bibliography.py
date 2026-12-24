"""PaperGuard 本地文献库转换与建议清单。只读输入，不回写论文或文献库。"""
import argparse
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import guard as G
from core.references import analyze


TYPES = {
    "article-journal": ("article", "JOUR"), "book": ("book", "BOOK"),
    "chapter": ("incollection", "CHAP"), "paper-conference": ("inproceedings", "CONF"),
    "report": ("techreport", "RPRT"), "thesis": ("misc", "THES"),
    "document": ("misc", "GEN"),
}
FIELDS = ("title", "authors", "year", "journal", "volume", "issue", "pages", "doi")
LABELS = dict(zip(FIELDS, ("标题", "作者", "年份", "期刊或载体", "卷", "期", "页码", "DOI")))
DOI = re.compile(r"10\.[0-9]{4,9}/[A-Za-z0-9._;()/:\-]+")
MAX_ROWS = 10000
MIB = 1024**2


def _clean(value):
    if type(value) not in (str, int):
        raise ValueError("文献库字段类型不受支持。")
    text = str(value)
    if len(text) > 32000 or re.search(r"[\\\x00-\x08\x0b\x0c\x0e-\x1f\u202a-\u202e\u2066-\u2069]", text):
        raise ValueError("字段过长或含不支持的控制字符或命令。")
    return " ".join(text.split())


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("文献库中出现重复字段。")
        result[key] = value
    return result


def _bib_records(text):
    """严格子集。扫描嵌套花括号和引号，不运行宏、字符串拼接或外部指令。"""
    pos, size = 0, len(text)

    def skip():
        nonlocal pos
        while pos < size:
            if text[pos].isspace():
                pos += 1
            elif text[pos] == "%":
                end = text.find("\n", pos)
                pos = end if end >= 0 else size
            else:
                break

    def token(regex):
        nonlocal pos
        skip()
        m = re.compile(regex).match(text, pos)
        if not m:
            raise ValueError("BibTeX 结构、字段或值不在支持范围。")
        pos = m.end()
        return m.group()

    def value():
        nonlocal pos
        opener = token(r'[0-9]+|[{"]')
        if opener.isdigit():
            return opener
        start, depth = pos, 0
        while pos < size:
            ch = text[pos]
            pos += 1
            if ch == "\\":
                if pos >= size or text[pos] not in "{}&%#_$":
                    raise ValueError("BibTeX 含不支持的 TeX 命令。")
                pos += 1
            elif ch == "{":
                depth += 1
            elif depth == 0 and ch == ("}" if opener == "{" else '"'):
                return text[start:pos-1]
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    raise ValueError("BibTeX 括号不匹配。")
        raise ValueError("BibTeX 字段未闭合。")

    def plain(s):
        return re.sub(r"\\([{}&%#_$])|[{}]", lambda m: m[1] or "", s)

    def authors(s):
        start, depth = 0, 0
        for m in re.finditer(r"\\.|[{}]|\s+and\s+", s, re.I):
            if m.group() == "{":
                depth += 1
            elif m.group() == "}":
                depth -= 1
            elif m.group().strip().casefold() == "and" and depth == 0:
                yield plain(s[start:m.start()])
                start = m.end()
        if s:
            yield plain(s[start:])

    skip()
    while pos < size:
        kind = token(r"@[A-Za-z]+")[1:].lower()
        if kind in ("preamble", "string", "comment"):
            raise ValueError("请移除 BibTeX 宏、前导指令或块注释。")
        close = "}" if token(r"[{(]") == "{" else ")"
        key = token(r"[^,{}()\s]{1,256}")
        token(",")
        fields = {}
        skip()
        while pos < size and text[pos] != close:
            field = token(r"[A-Za-z][A-Za-z0-9_\-]*").lower()
            if field in fields:
                raise ValueError("BibTeX 条目中出现重复字段。")
            token("=")
            fields[field] = value()
            skip()
            if pos < size and text[pos] == close:
                break
            token(",")
            skip()
        token(re.escape(close))
        get = lambda k: plain(fields.get(k, ""))
        yield (kind, key, get("title"), list(authors(fields.get("author", ""))), get("year"),
               get("journal") or get("booktitle"), get("volume"), get("number"), get("pages"), get("doi"))
        skip()


def _ris_records(text):
    fields = defaultdict(list)
    previous = None
    for line in text.splitlines():
        if not line.strip():
            continue
        m = re.fullmatch(r"([A-Z][A-Z0-9])  -[ \t]?(.*)", line)
        if not m:
            if previous and line[0].isspace():
                fields[previous][-1] += " " + line.strip()
                continue
            raise ValueError("RIS 需要标准两位标签和分隔符。")
        tag, value = m.groups()
        if (tag == "TY") == bool(fields):
            raise ValueError("RIS 条目缺少起点或结束标记。")
        if tag != "ER":
            fields[tag].append(value)
            previous = tag
            continue

        def get(*keys):
            for k in keys:
                if k in fields:
                    if len(set(fields[k])) > 1:
                        raise ValueError("RIS 同一字段存在冲突。")
                    return fields[k][0]
            return ""

        pages = get("SP")
        if get("EP") and pages:
            pages += "-" + get("EP")
        yield (get("TY"), get("ID"), get("TI", "T1"), fields.get("AU") or fields.get("A1", []),
               get("PY", "Y1"), get("JO", "JF", "T2", "JA"), get("VL"), get("IS"), pages, get("DO"))
        fields.clear()
        previous = None
    if fields:
        raise ValueError("RIS 条目缺少 ER 结束标记。")


def _csl_records(text):
    rows = json.loads(text, object_pairs_hook=_unique)
    if type(rows) is not list:
        raise ValueError("CSL-JSON 须为条目数组。")
    for r in rows:
        if type(r) is not dict or type(r.get("author", [])) is not list:
            raise ValueError("CSL-JSON 条目或作者结构不受支持。")
        names = []
        for a in r.get("author", []):
            if type(a) is not dict:
                raise ValueError("CSL-JSON 作者须为对象。")
            family = " ".join(_clean(a[k]) for k in ("non-dropping-particle", "family") if a.get(k))
            given = " ".join(_clean(a[k]) for k in ("given", "dropping-particle") if a.get(k))
            full = ", ".join(x for x in (family, given, _clean(a.get("suffix", ""))) if x)
            names.append(a.get("literal") or full)
        issued = r.get("issued") or {}
        if type(issued) is not dict:
            raise ValueError("CSL-JSON 的 issued 应为对象。")
        parts = issued.get("date-parts")
        if parts and (type(parts) is not list or type(parts[0]) is not list or not parts[0]):
            raise ValueError("CSL-JSON 日期结构不受支持。")
        year = parts[0][0] if parts else issued.get("raw", "")
        yield (r.get("type", "document"), r.get("id", ""), r.get("title", ""), names, year,
               r.get("container-title", ""), r.get("volume", ""), r.get("issue", ""),
               r.get("page", ""), r.get("DOI", ""))


def parse_library(text, suffix, library_id):
    """导入可核对的字段，保留来源序号及原始键。所有条目均为未核实的本地材料。"""
    suffix = suffix.lower()
    parser = {".bib": _bib_records, ".bibtex": _bib_records, ".ris": _ris_records,
              ".json": _csl_records}.get(suffix)
    if not parser:
        raise ValueError("仅支持 .bib、.bibtex、.ris 和 CSL-JSON 的 .json。")
    records = []
    for index, (kind, key, *values) in enumerate(parser(text.lstrip("\ufeff")), 1):
        if index > MAX_ROWS:
            raise ValueError("文献条目超过 10000 条。")
        kind = _clean(kind)
        mapped = "document" if kind == "misc" else next((c for c, v in TYPES.items() if kind in (*v, c)), "document")
        row = dict(id=f"pg{library_id}_{index}", source_key=_clean(key), source_type=kind,
                   library=library_id, source_index=index, type=mapped, warnings=[])
        for k, v in zip(FIELDS, values):
            row[k] = [_clean(s) for s in v if s] if k == "authors" else _clean(v)
        if not any(row[k] for k in FIELDS):
            raise ValueError("条目没有可识别字段。")
        if mapped == "document" and kind not in ("document", "GEN", "misc"):
            row["warnings"].append("类型不在转换表内，以通用条目存储。")
        if mapped == "thesis":
            row["warnings"].append("未指定学位等级，BibTeX 中以通用条目存储。")
        if row["year"] and not re.fullmatch(r"[1-9]\d{3}", row["year"]):
            match = re.match(r"([1-9]\d{3})(?:[-/]|$)", row["year"])
            row["source_date"] = row["year"]
            row["year"] = match[1] if match else ""
            row["warnings"].append("仅转换可确定的四位年份。")
        row["doi"] = re.sub(r"^(?:doi\s*[:：]\s*)?(?:https?://(?:dx\.)?doi\.org/)?", "", row["doi"], flags=re.I)
        if row["doi"] and not DOI.fullmatch(row["doi"]):
            row["warnings"].append("DOI 结构待核，未参与匹配。")
        records.append(row)
    if not records:
        raise ValueError("文献库为空。")
    return records


def _escape(text):
    return re.sub(r"([{}&%#_$])", r"\\\1", text)


def exports(rows):
    """仅导出兼容子集。保留每次导入的顺序，不合并相似条目。"""
    bib, ris, csl = [], [], []
    for r in rows:
        kind, ty = TYPES[r["type"]]
        authors = r["authors"]
        item = {"id": r["id"], "type": r["type"]}
        if authors:
            item["author"] = [{"literal": a} for a in authors]
        if r["year"]:
            item["issued"] = {"date-parts": [[int(r["year"])]]}
        for field, tag in (("title", "title"), ("doi", "DOI"), ("journal", "container-title"),
                           ("issue", "issue"), ("pages", "page"), ("volume", "volume")):
            if r[field]:
                item[tag] = r[field]
        csl.append(item)
        ris.extend([f"TY  - {ty}", "ID  - " + r["id"]])
        ris.extend("AU  - " + a for a in authors)
        for field, tag in (("title", "TI"), ("year", "PY"), ("journal", "T2"), ("volume", "VL"),
                           ("issue", "IS"), ("pages", "SP"), ("doi", "DO")):
            if field == "pages" and re.fullmatch(r"[0-9]+-[0-9]+", r[field]):
                first, last = r[field].split("-")
                ris.extend(["SP  - " + first, "EP  - " + last])
            elif r[field]:
                ris.append(tag + "  - " + r[field])
        ris.append("ER  -\n")
        bib.append(f"@{kind}" + "{" + r["id"] + ",")
        if authors:
            bib.append("  author = {" + " and ".join("{" + _escape(a) + "}" for a in authors) + "},")
        for field in ("title", "year", "journal", "volume", "issue", "pages", "doi"):
            tag = {"issue": "number", "journal": "booktitle" if ty in ("CONF", "CHAP") else "journal"}.get(field, field)
            if r[field]:
                bib.append("  " + tag + " = {" + _escape(r[field]) + "},")
        bib.append("}\n")
    return {"library.csl.json": json.dumps(csl, ensure_ascii=False, indent=2),
            "library.ris": "\n".join(ris), "library.bib": "\n".join(bib)}


def _suggest(entry, record):
    """只提取有明确界标的现有值。未知字段不给出替换范围。"""
    text = entry["text"]
    if entry["number"] is not None:
        text = re.sub(r"^\s*(?:[\[【［(（]?[0-9]{1,7}[\]】］)）.．、])\s*", "", text)
    text = re.sub(r"(?:doi\s*[:：]\s*)?(?:https?://(?:dx\.)?doi\.org/)?" +
                  re.escape(entry["dois"][0]), "", text, flags=re.I)
    compact = lambda s: re.sub(r"[\W_]+", "", s.casefold())
    plain = compact(text)
    slots = {}
    classic = list(re.finditer(
        r"(?<!\d)(?P<volume>\d{1,5})\s*[（(](?P<issue>\d{1,4})[）)]\s*[:：]\s*"
        r"(?P<pages>\d{1,6}\s*[-–—]{1,2}\s*\d{1,6})(?!\d)", text))
    if len(classic) == 1:
        slots.update(classic[0].groupdict())
        text = text[:classic[0].start()] + " " + text[classic[0].end():]
    years = re.findall(r"(?<![\d\-–])(?:1[5-9]|20|21)[0-9]{2}(?![\d\-–])", text)
    if len(years) == 1:
        slots["year"] = years[0]
    result = []
    for field in FIELDS[:-1]:
        wanted = record[field]
        if not wanted:
            continue
        before = slots.get(field)
        if before is not None:
            if re.sub(r"\s*[-–—]+\s*", "-", before) == re.sub(r"\s*[-–—]+\s*", "-", wanted):
                continue
            level, reason = "L3", "识别到的原值与本地库不同，先核对文献版本和字段边界。"
        elif field in ("title", "journal") and compact(wanted) in plain:
            continue
        elif field == "authors" and all(compact(a) in plain for a in wanted):
            continue
        elif not plain or (field == "year" and not years):
            level, reason = "L2", "未识别到该项，确认原文确实缺失后再考虑补全。"
        else:
            level, reason = "复核", "无法可靠截取旧值，可能是缩写、其他写法或缺项。"
        result.append(dict(field=field, before=before, after=wanted, level=level, reason=reason))
    return result


def compare(doc_bytes, rows):
    audit = analyze(doc_bytes)
    lookup = defaultdict(list)
    for row in rows:
        if DOI.fullmatch(row["doi"]):
            lookup[row["doi"].casefold()].append(row)
    counts = Counter(d.casefold() for e in audit["entries"] for d in e["dois"])
    comparisons = []
    for e in audit["entries"]:
        item = {k: e[k] for k in ("paragraph", "text", "number", "dois", "citation_count", "protected")}
        item.update(record=None, suggestions=[])
        key = e["dois"][0].casefold() if len(e["dois"]) == 1 else ""
        if not key or not DOI.fullmatch(key):
            status = "DOI 缺失、多个或结构不明确，跳过。"
        elif counts[key] != 1 or len(lookup[key]) > 1:
            status = "稿内或库内 DOI 重复，跳过。"
        elif not lookup[key]:
            status = "本地库未匹配，真实性未知。"
        elif e["protected"] and e["protected"] != ["无可靠手工编号，疑似无编号条目或续段"]:
            status = "动态、复杂或有歧义条目，跳过。"
        else:
            record = lookup[key][0]
            item["record"] = record["id"]
            item["suggestions"] = _suggest(e, record)
            status = "唯一 DOI 匹配，仅供人工复核。"
        item["status"] = status
        comparisons.append(item)
    return dict(comparisons=comparisons, issues=audit["issues"], scope=audit["scope"])


def _report(data):
    lines = ["PaperGuard  本地文献核对", data["time"], data["notice"], "",
             "导入条目（通用展示格式）"]
    for r in data["records"]:
        values = ["；".join(r["authors"]), r["title"], r["journal"], r["year"]]
        values.extend(LABELS[f] + " " + r[f] for f in ("volume", "issue", "pages", "doi") if r[f])
        lines.append("[" + r["id"] + "] " + " · ".join(v for v in values if v))
        lines.extend("  提示  " + w for w in r["warnings"])
    lines.extend(["", "核对范围", data["scope"], *data["issues"]])
    for item in data["comparisons"]:
        lines.extend(["", f"第 {item['paragraph']} 段    {item['status']}    {item['record'] or ''}",
                      item["text"]])
        for s in item["suggestions"]:
            new = "；".join(s["after"]) if isinstance(s["after"], list) else s["after"]
            lines.append(f"  {s['level']}  {LABELS[s['field']]}  {s['before'] or '未可靠识别'} → {new}。{s['reason']}")
    return "\n".join(lines) + "\n"


def run(libraries, out, docx=None):
    target = G.local(out, exists=False)
    if target.exists() or not target.parent.is_dir() or not 1 <= len(libraries) <= 32:
        raise ValueError("请选择 1 至 32 个文献库，以及现有本地目录下尚不存在的新目录。")
    records, sources = [], []
    total = 0
    for i, raw in enumerate(libraries, 1):
        path = G.local(raw)
        total += path.stat().st_size
        if not path.is_file() or total > 16 * MIB:
            raise ValueError("需要本地普通文件，文献库合计不超过 16 MiB。")
        buf = path.read_bytes()
        sources.append(dict(library=i, sha256=G.digest(buf), format=path.suffix.lower()))
        records.extend(parse_library(buf.decode("utf-8-sig"), path.suffix, i))
        if len(records) > MAX_ROWS:
            raise ValueError("文献库合计超过 10000 条。")
    counts = Counter(r["doi"].casefold() for r in records if r["doi"])
    for r in records:
        if r["doi"] and counts[r["doi"].casefold()] > 1:
            r["warnings"].append("库内 DOI 重复，不参与自动匹配。")
    data = dict(time=datetime.now().astimezone().isoformat(timespec="seconds"),
                notice="仅本地库对照，未查证事实或撤稿状态。转换仅保留兼容字段。所有建议均未写入原稿。",
                records=records, sources=sources, comparisons=[], issues=[], scope="仅文献库格式转换，未选择论文。")
    if docx:
        path = G.local(docx)
        if not path.is_file() or path.suffix.lower() != ".docx":
            raise ValueError("仅支持 DOCX。")
        data["docx_sha256"] = G.fingerprint(path)
        data.update(compare(G.package(path)[G.DOC], records))
        if G.fingerprint(path) != data["docx_sha256"]:
            raise ValueError("核对期间原件已变化，停止输出。")
    outputs = exports(records)
    outputs["review.txt"] = _report(data)
    outputs["review.json"] = json.dumps(data, ensure_ascii=False, indent=2)
    target.mkdir(exist_ok=False)
    for name, text in outputs.items():
        with G.local(target / name, exists=False).open("x", encoding="utf-8", newline="\n") as f:
            f.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description="本地转换文献库，按 DOI 核对 DOCX。不会修改论文。")
    parser.add_argument("--library", action="append", required=True, help="BibTeX、RIS 或 CSL-JSON，可重复")
    parser.add_argument("--docx", help="可选，需要核对的本机 DOCX")
    parser.add_argument("--out", required=True, help="尚不存在的新输出目录")
    args = parser.parse_args(argv)
    try:
        run(args.library, args.out, args.docx)
    except (OSError, zipfile.BadZipFile, ValueError, RecursionError, RuntimeError, SyntaxError, KeyError):
        print("未完成。请检查本机输入文件、编码、支持的格式、目录权限及输出名称是否已存在。", file=sys.stderr)
        return 1
    print("已生成本地核对清单及转换副本。未回写原稿或文献库。")
    return 0


if __name__ == "__main__":
    G.offline()
    raise SystemExit(main())
