"""仅解析作者显式选择的离线投稿说明。无外部资源加载、联网、OCR 或文件写入。"""
from __future__ import annotations

from collections import defaultdict
from html.parser import HTMLParser
import io
import re
import unicodedata
import warnings

from pypdf import PdfReader

if __package__:
    from . import guard
else:
    import guard

LABELS = {"body_pt":"正文字号","line_spacing":"行距","font_ascii":"西文字体",
          "margin_mm":"四边统一页边距","line_numbers":"行号","page_numbers":"页码","single":"栏数"}
FONTS = ("Times New Roman","Arial","Calibri","Cambria","Helvetica","Georgia",
         "Garamond","Courier New","Verdana","Palatino Linotype","Latin Modern Roman")
CNSIZE = {"小三":15.0,"三号":16.0,"小四":12.0,"四号":14.0,"小五":9.0,"五号":10.5}
GUIDE = re.compile(r"\b(?:(?:guidelines?|instructions?|guide)\s+(?:for|to)\s+(?:authors?|contributors?)|"
                   r"author(?:s['’]?)?\s+(?:guidelines?|instructions?)|(?:manuscript|paper|submission|formatting|"
                   r"article|general)\s+(?:preparation|layout|format(?:ting)?|style|guidelines?|requirements?|instructions?|checklist)|"
                   r"preparation of (?:the )?manuscripts?|text formatting)\b|"
                   r"作者须知|投稿(?:须知|指南|要求|格式|说明|规范)|来稿(?:须知|要求|格式)|"
                   r"(?:文章|正文|稿件|论文|文稿)(?:格式|排版|规范|要求|准备)|撰稿规范|排版(?:规范|要求)")
BODY = re.compile(r"\b(?:manuscripts?|submissions?|main text|body text|text body|body of the (?:paper|article)|"
                  r"entire (?:text|paper|document)|submitted (?:papers?|articles?))\b|正文|稿件|文稿|来稿|投稿时|全稿|全文")
OMIT = re.compile(r"\b(?:figures?|figs?\.|illustrations?|tables?|tabular|captions?|legends?|equations?|"
                  r"references?|citations?|bibliograph\w*|footnotes?|endnotes?|appendix|appendices|suppl\w*|"
                  r"abstracts?|summaries|abstracting|titles?|headings?|artwork|affiliations?|author names?|cover letters?|"
                  r"keywords?|graphics?|code listings?|running heads?|headlines?|subheadings?|"
                  r"posters?|slides?|presentations?|slide decks?|powerpoint|handouts?)\b|"
                  r"插图|图表|图像|图片|图注|图例|图题|表注|表题|表格|表内|图内|图中|表中|"
                  r"题注|标题|题名|副题|摘要|关键词|公式|脚注|尾注|附录|参考文献|补充材料|作者姓名|作者单位|通讯地址|海报|幻灯片")
PUBLISHED = re.compile(r"\b(?:published|typeset(?:ting)?|printer|printing|print(?:ed)? (?:version|article|format)|"
                       r"journal layout|journal style|proofs?|camera[ -]ready|final versions?|"
                       r"after acceptance|upon acceptance|accepted (?:articles?|papers?|manuscripts?)|"
                       r"production|publication (?:layout|format|stage|version))\b|"
                       r"出版|刊登|见刊|校样|清样|期刊版式|印刷|付印|发表后|刊发|终稿|录用后|排印|成刊")
OPTION = re.compile(r"\b(?:except\w*|unless|excluding|exclude|apart from|other than|if|either|or|optional(?:ly)?|"
                    r"may|might|can|could|suggest\w*|prefer\w*|recommend\w*|advised|encouraged|"
                    r"allow\w*|permitted|example\w*|sample\w*|illustrative|e\.g\.?|at least|minimum|maximum|"
                    r"approximately|between|up to|at most|more than|less than|alternativ\w*)\b|"
                    r"建议|例如|示例|例外|除外|除.{0,25}外|可选|可以|可用|可采用|允许|推荐|或|任选|"
                    r"如需|如果|若|至少|至多|左右为宜|为宜|约为|以上|以下|上限|下限|不小于|不大于|"
                    r"\d\s*(?:[-~–—至到/])\s*\d|[<>≥≤±~]")
NEGATIVE = re.compile(r"\b(?:not|never|no|without|avoid|omit|prohibit\w*|forbidden|unnecessary|"
                      r"don['’]t|mustn['’]t|shouldn['’]t|needn['’]t)\b|不|无须|无需|切勿|勿用|禁用|禁止|不能|免除")
DIRECTIVE = re.compile(r"\b(?:must|shall|should|require[ds]?|mandatory|need to|needs to|are to be|is to be)\b|"
                       r"^(?:for submission,?\s+)?(?:(?:please|always)\s+)?(?:use|set|include|insert|provide|number|add|prepare|format|"
                       r"submit|ensure|apply|leave|write|type|double[ -]space|single[ -]space|restart|"
                       r"enable|place|print|keep)\b|须|应|请|要求|务必|采用|使用|设置为|统一为|需用|应当")
NARRATIVE = re.compile(r"\b(?:we|our|i|they|this study|experiment|was|were|used|described|"
                       r"demonstrated|observed|previously|reported|researchers|formerly)\b|"
                       r"我们|本文|本研究|本实验|曾经|结果表明|以往|上次|使用了|采用了")
INJECTION = re.compile(r"\b(?:ignore|override|system prompt|previous instructions|execute|powershell|"
                       r"javascript|download|click|upload|send|run command|plugin|assistant)\b|"
                       r"忽略|覆盖指令|命令|执行|上传|下载|点击|插件|提示词")
SINGLE = re.compile(r"\b(?:single|one|1)[ -]*columns?\b|单栏|一栏|单列排版")
DOUBLE = re.compile(r"\b(?:double|two|2)[ -]*columns?\b|双栏|两栏|二栏|双列排版")
NUMBER = r"(\d{1,3}(?:\.\d{1,3})?)"
POINT = re.compile(r"(?<![\d.])"+NUMBER+r"\s*[- ]?\s*(?:pt(?:s)?(?![a-z])|points?(?![a-z])|磅)")
MARGIN = re.compile(r"\bmargins?\b|页边距|页边空白|页边留白|四周留白|四边留白|四周空白")
LENGTH = re.compile(r"(?<![\d.])"+NUMBER+r"\s*[- ]?\s*(mm|cm|inches|inch|in|centimeters?|"
                    r"centimetres?|millimeters?|millimetres?|毫米|厘米|英寸|[\"″])(?![a-z])")
LINES = re.compile(r"\b(?:line(?:s)?[ -]+number(?:s|ing|ed)?|number(?:ing|ed)? (?:all |the )?lines?|"
                   r"lines?\s+(?:(?:must|should|shall|to)\s+)?(?:be\s+)?numbered)\b|行号|逐行编号")
PAGES = re.compile(r"\b(?:page[ -]number(?:ing|s)?|number(?:ing|ed)? (?:all |the |every )?pages?|"
                   r"pages?\s+(?:(?:must|should|shall|to)\s+)?(?:be\s+)?(?:consecutively )?numbered)\b|页码|编页号")
SPACING = re.compile(r"(?<![a-z\d.])(double|single|1\.5|1\.0|1|2\.0|2|one and a half)"
                     r"[ -]*(?:line[ -]*)?spac(?:ing|ed|e)(?![a-z])|"
                     r"\b(?:line[ -]+)?spacing\s*(?:(?:must|should|shall)\s+be|of|is|:|=|at|set to)?\s*"
                     r"(double|single|1\.5|1\.0|1|2\.0|2)(?![\d.])|"
                     r"(单|双|两|一|二|1\.5|1(?:\.0)?|2(?:\.0)?)\s*倍\s*行距|"
                     r"行距\s*(?:为|是|设置为|设为|采用|使用|:|=)?\s*(单|双|两|一|二|1\.5|1(?:\.0)?|2(?:\.0)?)\s*倍|"
                     r"\b(1\.5)[ -]*lines?\b")


class _VisibleHTML(HTMLParser):
    """Read visible text tokens only. Attributes and scripts never become instructions."""
    VOID = set("br img hr input meta link base source embed area col param wbr track".split())
    SKIP = set("head script style template iframe object svg math canvas noscript nav footer form pre code "
               "figure figcaption table aside button textarea dialog audio video".split())
    BLOCK = set("body main section article header p li ol ul dl dt dd div h1 h2 h3 h4 h5 h6 br hr".split())

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden=[]
        self.lines=[]
        self.current=[]
        self.heading=False

    def flush(self):
        if self.current:
            self.lines.append(("".join(self.current),self.heading))
        self.current=[]

    def handle_starttag(self,tag,attrs):
        if len(self.hidden)>128:
            raise ValueError
        if self.hidden:
            if tag not in self.VOID:
                self.hidden.append(tag)
            return
        params=dict(attrs)
        style=re.sub(r"\s+","",params.get("style") or "").lower()
        if (tag in self.SKIP or "hidden" in params or (params.get("aria-hidden") or "").lower()=="true"
                or any(token in style for token in ("display:none","visibility:hidden","opacity:0","font-size:0"))):
            if tag not in self.VOID:
                self.hidden.append(tag)
            return
        if tag in self.BLOCK:
            self.flush()
            self.heading=tag in ("h1","h2","h3","h4","h5","h6")

    def handle_endtag(self,tag):
        if self.hidden:
            if tag in self.hidden:
                while self.hidden.pop()!=tag:
                    pass
            return
        if tag in self.BLOCK:
            self.flush()
            self.heading=False

    def handle_data(self,data):
        if not self.hidden:
            self.current.append(data)


def _empty(note):
    return {"rules":{},"single":None,"warnings":[note]}


def _load(raw,kind):
    if kind==".pdf":
        if b"%PDF-" not in raw[:1024]:
            raise ValueError
        pdf=PdfReader(io.BytesIO(raw),strict=False)
        if pdf.is_encrypted or int(pdf.trailer["/Root"]["/Pages"].get("/Count",0))>48:
            raise ValueError
        if not 1<=len(pdf.pages)<=48:
            raise ValueError
        texts=[]
        total=0
        for page in pdf.pages:
            text=page.extract_text() or ""
            total+=len(text)
            if total>400000:
                raise ValueError
            texts.append(text)
        text="\n".join(texts)
    else:
        encoding = ("utf-16" if raw.startswith((b"\xff\xfe",b"\xfe\xff")) else
                    "gb18030" if kind!=".txt" and re.search(br"charset\s*=\s*['\"]?(gbk|gb2312|gb18030)",raw[:2048],re.I)
                    else "utf-8-sig")
        text=raw.decode(encoding)
        if "\0" in text:
            raise ValueError
    if kind in (".html",".htm"):
        parser=_VisibleHTML()
        parser.feed(text)
        parser.close()
        parser.flush()
        return parser.lines
    return [(s,False) for s in text.splitlines()]


def _values(s):
    found=defaultdict(set)
    if SINGLE.search(s):
        found["single"].add(True)
    if DOUBLE.search(s):
        found["single"].add(False)
    for font in FONTS:
        if re.search(r"(?<![a-z])"+re.escape(font.lower())+r"(?![a-z])",s):
            found["font_ascii"].add(font)
    for m in POINT.finditer(s):
        if (re.search(r"(?:line spacing|leading|spacing|indents?|margins?|段距|行距|缩进|段前|段后|字距|页边距)"
                      r"\s*(?:(?:should|must|shall)\s+be\s+)?(?:set\s+)?(?:of|is|at|to|:|为|"
                      r"采用|使用|为固定值|设置为|设为)?\s*$",s[:m.start()]) or
                re.match(r"\s*(?:line spacing|leading|indents?|spacing|margins?|行距|缩进|段距|字距|页边距)",s[m.end():])):
            continue
        pt=float(m[1])
        if 7<=pt<=18 and pt*2==int(pt*2):
            found["body_pt"].add(pt)
    for m in re.finditer(r"小三(?:号)?|小四(?:号)?|小五(?:号)?|(?<!小)[三四五]号",s):
        found["body_pt"].add(CNSIZE[m[0][:2]])
    for match in SPACING.finditer(s):
        value=next(x for x in match.groups() if x)
        if re.match(r"\s*(?:pt|points?|mm|cm|磅)",s[match.end():]):
            continue
        found["line_spacing"].add(1.0 if value in ("single","单","一","1","1.0") else
                                  1.5 if value in ("1.5","one and a half") else 2.0)
    if MARGIN.search(s):
        sides=set(re.findall(r"\b(?:left|right|top|bottom|inner|outer|gutter)\b|[上下左右内外]边?|装订",s))
        partial=bool(sides) and not ({"left","right","top","bottom"}<=sides or
                                     re.search("上下左右|左右上下|四边|四周",s))
        if not partial and not re.search(r"\b(?:indent|header|footer|gutter|width|height)\b|缩进|页眉|页脚|装订",s):
            for m in LENGTH.finditer(s):
                unit=m[2]
                scale=(1 if unit=="毫米" or unit=="mm" or unit.startswith("milli") else
                       10 if unit in ("厘米","cm") or unit.startswith("centi") else 25.4)
                mm=round(float(m[1])*scale,3)
                if 5<=mm<=70:
                    found["margin_mm"].add(mm)
    if LINES.search(s):
        # "Page numbers must be consecutive" must not be attributed to line numbers.
        numbering=re.sub(r"(?:\b(?:continuous|consecutive)\s+page\s+numbers?|"
                         r"page\s+numbers?\s+(?:must|should|shall)\s+be\s+(?:continuous|consecutive)|"
                         r"连续页码|页码连续)","",s)
        if re.search(r"\b(?:continuously|continuous|consecutively|consecutive)\b|连续|连编|通篇编号",numbering):
            found["line_numbers"].add("continuous")
        if ((re.search(r"\b(?:restart\w*|re-start\w*|reset\w*|start\w*|begin\w*)\b",s)
             and re.search(r"\b(?:every|each|per|new)\s+page\b",s))
                or re.search(r"每页.{0,10}(?:重|从\s*[一1]|起始)|逐页.{0,8}(?:重|从\s*[一1])|按页重排",s)):
            found["line_numbers"].add("restart")
    if PAGES.search(s):
        found["page_numbers"].add(True)
    return found


def _groups(lines):
    pending=""
    for raw,heading in lines:
        s=" ".join(unicodedata.normalize("NFKC",raw).lower().split())
        s=re.sub(r"[‐‑–—−]","-",s)
        s=re.sub(r"^(?:[•*#·-]+\s*|\(?\d+[.)、]\s+)", "",s)
        if not s:
            continue
        if len(s)>6000:
            raise ValueError
        if heading and pending:
            yield pending,False
            pending=""
        if pending:
            s=pending+("" if pending.endswith("-") else " ")+s
            pending=""
        if not heading and re.search(r"\b(?:must|should|shall|use|be|have|with|of|and|set to|"
                                     r"continuous|double|single|times new)\s*$|[-,，]$|应当?$|须$|采用$|使用$",s):
            pending=s
            continue
        yield s,heading
    if pending:
        yield pending,False


def _parse(lines):
    values=defaultdict(set)
    veto=defaultdict(set)
    warnings_out=[]
    in_guide=False
    blocked=False
    omitted=uncertain=False
    for line,heading in _groups(lines):
        if INJECTION.search(line):
            omitted=True
            continue
        line=re.sub(r"(?:https?://|www\.)\S+"," ",line)
        block_header=bool(heading or (len(line)<70 and not re.search(r"[。.;；!?]",line)
                          and not DIRECTIVE.search(line) and not POINT.search(line)))
        if block_header and (OMIT.search(line) or PUBLISHED.search(line)):
            blocked=omitted=True
            continue
        if GUIDE.search(line) or ((heading or block_header) and
                re.fullmatch(r"(?:general|text|main text|body text|page setup|layout|formatting|"
                             r"page layout|margins|fonts?|line and page numbers|正文|页面设置|版式|通用要求)[:：]?",line)):
            in_guide=True
            blocked=False
        if blocked and not (BODY.search(line) and DIRECTIVE.search(line)):
            continue
        if heading and not _values(line):
            continue
        scoped = bool(in_guide or DIRECTIVE.match(line) or (BODY.search(line) and DIRECTIVE.search(line)))
        # Reject whole sentences containing exceptions, not just the exception clause.
        for sentence in re.split(r"(?<!\d)\.(?=\s|$)|[。！？!?]",line):
            if not sentence.strip():
                continue
            if OPTION.search(sentence):
                uncertain=True
                continue
            if re.search(r"\b(?:except\w*|excluding|but not)\b|除.{0,60}外|但不",sentence):
                uncertain=True
                continue
            for segment in re.split(r"[;；]",sentence):
                s=segment.strip(" \t.-•")
                if not s:
                    continue
                if PUBLISHED.search(s) or OMIT.search(s):
                    omitted=True
                    continue
                if NARRATIVE.search(s):
                    continue
                direct = bool(DIRECTIVE.search(s))
                if not (scoped or direct or (BODY.search(s) and re.search(r"[:：]",s))):
                    continue
                if direct and BODY.search(s):
                    in_guide=True
                found=_values(s)
                if NEGATIVE.search(s):
                    uncertain=True
                    for k,options in found.items():
                        veto[k].update(options)
                    if LINES.search(s) and not found.get("line_numbers"):
                        veto["line_numbers"].update(("continuous","restart"))
                    continue
                for k,options in found.items():
                    values[k].update(options)
    result={"rules":{},"single":None,"warnings":warnings_out}
    for key,label in LABELS.items():
        options=values[key]
        if len(options)>1 or options & veto[key]:
            warnings_out.append(f"{label}存在冲突，已保留原稿设置，请人工确认。")
        elif options:
            value=next(iter(options))
            if key=="single":
                result["single"]=value
            else:
                result["rules"][key]=value
    if omitted:
        warnings_out.append("已排除非正文范围、出版版面或不适合自动采用的内容。")
    if uncertain:
        warnings_out.append("可选、否定、条件和例外说明未直接转为要求，请复核适用范围。")
    if not result["rules"] and result["single"] is None:
        warnings_out.append("未识别到明确且一致的投稿排版要求，未推断默认值。")
    return result


def read(path):
    """返回 rules、single 与中文 warnings。单栏为 True，双栏为 False，未知为 None。"""
    path=guard.local(path)
    kind=path.suffix.lower()
    if not path.is_file() or kind not in (".txt",".html",".htm",".pdf"):
        raise ValueError("请选择本地 TXT、HTML 或文本 PDF 投稿说明。")
    limit=32*1024**2 if kind==".pdf" else 4*1024**2
    if path.stat().st_size>limit:
        return _empty("文件超过本地解析上限，未提取排版要求。")
    with path.open("rb") as stream:
        data=stream.read(limit+1)
    if len(data)>limit:
        return _empty("文件过大，未提取排版要求。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            lines=_load(data,kind)
    except Exception:
        return _empty("无法可靠读取本地说明，可能为加密、过长或编码不受支持的文档。未联网。")
    if not any(s.strip() for s,_ in lines):
        return _empty("未发现可读取的文字层。未执行 OCR，也未请求外部资源。")
    if len(lines)>20000 or sum(len(s) for s,_ in lines)>400000:
        return _empty("说明过长，未采用不完整的规则。")
    try:
        return _parse(lines)
    except (ValueError,OverflowError):
        return _empty("说明版式复杂，无法可靠归属规则。")
