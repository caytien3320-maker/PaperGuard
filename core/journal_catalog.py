"""本地期刊投稿指南索引。仅保存公开链接及已核实的简明提示，不访问网络。

single/rules 面向投稿阶段 Word 正文。刊后版面、文章类型专则以及修订时
编辑另行发出的要求不能据此推断。详见 tools/JournalSources.md。
"""
from copy import deepcopy
import re
import unicodedata


CHECKED = "2026-12-24"
_SCI = "https://www.sciencedirect.com/journal/"
_CAS = ("https://assets.ctfassets.net/o78em1y1w4i4/5uFmLZJTPDMAUjFnHRpjj8/"
        "6f19a979146eb93263763d87a894ab0d/els-cas-templates.zip")
_JFM = "https://www.cambridge.org/core/journals/journal-of-fluid-mechanics/information/"
_NATURE = "https://www.nature.com/nature/for-authors/"
_FINAL = "终稿与校样按编辑部通知核对，不能由投稿稿件的栏数推定出版版面。"

# 逐刊在 Reference formatting 和文末示例中交叉核实。初投稿允许沿用原格式。
# 使用显式刊号集合，避免新加入的同出版社期刊继承其他刊物的文献规则。
_REFERENCE_NOTES = {
    key: "初投可沿用任一一致格式。文末示例用 [1] 后加空格，录用后在校样阶段统一样式。"
    for key in ("1359-4311", "0016-2361", "2214-157X", "0306-2619", "2666-2027",
                "1290-0729", "0894-1777", "0301-9322", "0960-1481", "0196-8904")
}
_REFERENCE_NOTES.update({
    "0045-7930": "初投可沿用任一一致格式，校样阶段统一。未核到文末编号的括号样式。",
    "0735-1933": "正文引用与文末条目应双向对应。指南未明确展示文末编号外观。",
    "0022-1120": "正文采用作者与年份的引文形式，文末与正文须相互对应。勿自动转换为数字引文。",
    "1070-6631": "该刊建议期刊论文条目保留题名。专节示例未明确文末编号的括号样式。",
    "0028-0836": "每个文献编号只对应一项出版物，应列出论文或数据集的题名。保留编号外观。",
    "1932-6203": "文末采用 Vancouver 格式，按正文首次出现顺序编号。正文引文用方括号，文末括号样式未明确。",
})


def _record(name, publisher, issn, aliases, url, note, section, *, single=None,
            verified=True, mandatory=False, eissn="", template="", rules=None,
            final_note=_FINAL, final_url="", id_source="", evidence=None):
    rules = dict(rules or {})
    sources = dict(evidence or {})
    if single is not None:
        sources.setdefault("single", section)
    return {
        "name": name, "publisher": publisher, "issn": issn, "eissn": eissn,
        "aliases": list(aliases), "url": url, "note": note, "single": single,
        "mandatory": mandatory, "verified": verified, "rules": rules, "template": template,
        "reference_note": _REFERENCE_NOTES.get(issn, ""), "ref_rules": {},
        "template_kind": "LaTeX" if template else "", "checked": CHECKED,
        "source": url, "section": section, "id_source": id_source or url,
        "rule_sources": {k: {"url": url, "section": loc} for k, loc in sources.items()},
        "stage": "投稿阶段，Word 正文", "final_note": final_note, "final_url": final_url,
    }


def _sd(name, issn, aliases, slug, *, eissn="", keyword_limit=7, highlights=True,
        cas=False, flexible=False, url=None):
    """每一刊的 File format、Abstract、Keywords、Highlights 已分开查阅。"""
    link = url or _SCI + slug + "/publish/guide-for-authors"
    section = "Guide for authors → Writing and formatting → File format"
    if flexible:
        section += " ＋ Journal specific information: Writing and formatting"
        layout = "Word 文件指南建议单栏。期刊专节允许灵活排版，不宜据此判为不合格。"
    else:
        layout = "投稿用可编辑 Word 单栏稿。双栏仅适用于 LaTeX 稿件。"
    advice = "要求" if highlights else "鼓励"
    note = (layout + f"摘要不超过 250 词，英文关键词 1 至 {keyword_limit} 个。"
            f"期刊{advice}另交亮点文件。")
    return _record(name, "Elsevier", issn, aliases, link, note, section, single=True,
                   eissn=eissn, mandatory=not flexible, template=_CAS if cas else "",
                   id_source=(_SCI + slug) if eissn else link)


CATALOG = [
    _record("International Journal of Heat and Mass Transfer", "Elsevier", "0017-9310",
            ["IJHMT", "Int J Heat Mass Transf", "Int J Heat Mass Transfer", "国际传热传质学报",
             "国际传热与传质杂志", "国际传热传质杂志", "国际热质传递杂志"],
            _SCI + "international-journal-of-heat-and-mass-transfer/publish/guide-for-authors",
            "已从期刊首页确认指南链接和刊号。未取得指南正文，请对照当期要求后再设定版式。",
            "期刊主页 → Guide for authors", eissn="1879-2189", verified=False,
            id_source=_SCI + "international-journal-of-heat-and-mass-transfer",
            final_note="初投稿与终稿的具体要求均待核实。"),
    _sd("Applied Thermal Engineering", "1359-4311",
        ["ATE", "Appl Therm Eng", "应用热工程", "应用热能工程"],
        "applied-thermal-engineering", flexible=True),
    _sd("International Communications in Heat and Mass Transfer", "0735-1933",
        ["ICHMT", "Int Commun Heat Mass Transf", "Int Commun Heat Mass Transfer",
         "国际传热传质通讯", "国际传热与传质通讯", "国际传热传质交流"],
        "international-communications-in-heat-and-mass-transfer", eissn="1879-0178",
        highlights=False, cas=True),
    _sd("Energy", "0360-5442", ["能源"], "energy", cas=True),
    _sd("Fuel", "0016-2361", ["燃料"], "fuel", eissn="1873-7153", cas=True),
    _sd("Case Studies in Thermal Engineering", "2214-157X",
        ["CSTE", "Case Stud Therm Eng", "热工程案例研究", "热能工程案例研究"],
        "case-studies-in-thermal-engineering", highlights=False),
    _record("Journal of Fluid Mechanics", "Cambridge University Press", "0022-1120",
            ["JFM", "J Fluid Mech", "流体力学杂志"],
            _JFM + "author-instructions/preparing-your-materials",
            "常规稿可用 Word，公式须可编辑。推荐 LaTeX，Rapids 必用 jfm.cls。LaTeX 初审提交不超过 6 MB 的 PDF。",
            "Preparing your materials → Templates / Main document file type", eissn="1469-7645",
            template="https://www.cambridge.org/core/services/aop-file-manager/file/6336d49bb048e80011023dc6",
            id_source=_JFM + "about-this-journal",
            final_note="LaTeX 稿接收后交源文件、独立图件及最终 PDF。"),
    _record("Physics of Fluids", "AIP Publishing", "1070-6631",
            ["POF", "Phys Fluids", "流体物理", "流体物理学"],
            "https://pubs.aip.org/pages/author-instructions/",
            "初投稿不要附投稿信。返修及被拒后重投须附回复信。Letters 的篇幅限制只适用于该稿型。",
            "Author Instructions → Physics of Fluids (POF)", eissn="1089-7666",
            id_source="https://publishing.aip.org/publications/find-the-right-journal/",
            final_note="返修回复信要求与录用后生产要求分开核对。本文档未推断终稿栏数。"),
    _record("Nature", "Springer Nature", "0028-0836",
            ["自然", "自然主刊", "Nature 主刊", "自然杂志"],
            _NATURE + "initial-submission",
            "初投稿格式较灵活，建议图文合为一个 Word 或 PDF。不要把图宽示例当作正文栏数。",
            "Initial submission", eissn="1476-4687",
            id_source="https://www.nature.com/nature/journal-information",
            final_note="修订时按编辑通知核对。Article 正式格式指南建议双倍行距，未设为初投稿强制规则。",
            final_url=_NATURE + "formatting-guide"),
    _record("PLOS ONE", "Public Library of Science", "1932-6203",
            ["PLOS 1", "公共科学图书馆综合", "公共科学图书馆综合期刊"],
            "https://journals.plos.org/plosone/s/submission-guidelines",
            "投稿正文单栏、双倍行距，带页码和跨页连续行号。标题层级最多三级。",
            "Style and Format → Layout and spacing", single=True, mandatory=True,
            id_source="https://journals.plos.org/plosone/s/publishing-information",
            rules={"line_spacing": 2.0, "page_numbers": True, "line_numbers": "continuous"},
            evidence={"line_spacing": "Style and Format → Layout and spacing",
                      "page_numbers": "Style and Format → Page and line numbers",
                      "line_numbers": "Style and Format → Page and line numbers"}),
    _sd("Applied Energy", "0306-2619", ["Appl Energy", "应用能源", "APEN"],
        "applied-energy", url="https://www.sciencedirect.com/science/journal/03062619/publish/guide-for-authors"),
    _sd("International Journal of Thermofluids", "2666-2027",
        ["IJTF", "Int J Thermofluids", "国际热流体杂志"],
        "international-journal-of-thermofluids", cas=True),
    _sd("International Journal of Thermal Sciences", "1290-0729",
        ["IJTS", "Int J Therm Sci", "国际热科学杂志"],
        "international-journal-of-thermal-sciences", cas=True),
    _sd("Experimental Thermal and Fluid Science", "0894-1777",
        ["ETFS", "Exp Therm Fluid Sci", "实验热与流体科学"],
        "experimental-thermal-and-fluid-science", cas=True),
    _sd("Computers & Fluids", "0045-7930", ["CAF", "Comput Fluids", "计算机与流体"],
        "computers-and-fluids", cas=True),
    _sd("International Journal of Multiphase Flow", "0301-9322",
        ["IJMF", "Int J Multiph Flow", "国际多相流杂志"], "international-journal-of-multiphase-flow"),
    _sd("Renewable Energy", "0960-1481", ["Renew Energy", "可再生能源"],
        "renewable-energy", keyword_limit=6, cas=True),
    _sd("Energy Conversion and Management", "0196-8904",
        ["ECM", "Energy Convers Manag", "能源转换与管理", "能量转换与管理"],
        "energy-conversion-and-management", cas=True),
]


def _key(value):
    value = unicodedata.normalize("NFKC", value).casefold().replace("&", " and ")
    return "".join(ch for ch in value if ch.isalnum())


def find(name) -> list[dict]:
    """名称、缩写、刊号精确匹配优先。片段仅作候选，调用端确认期刊后再应用。"""
    if not isinstance(name, str) or not name.strip() or len(name) > 256:
        return []
    key = _key(name)
    if not key:
        return []
    issn = re.fullmatch(r"(?:issn|eissn|pissn)?(\d{7}[\dx])", key)
    exact, suggestions = [], []
    for row in CATALOG:
        if issn:
            if issn[1] in (_key(row["issn"]), _key(row["eissn"])):
                exact.append(row)
            continue
        names = [_key(v) for v in [row["name"], *row["aliases"]]]
        if key in names:
            exact.append(row)
        elif (len(key) >= (4 if key.isascii() else 2) and not key.isdigit()
              and any(key in n for n in names)):
            suggestions.append(row)
    return deepcopy(exact or suggestions)
