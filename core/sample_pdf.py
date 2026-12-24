"""只读识别已出版 PDF 样刊的正文栏数和期刊线索。不得直接将结果作为投稿模板。"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import io
import math
from pathlib import Path
import re
import unicodedata
import warnings

import pdfplumber
from pypdf import PdfReader

if __package__:
    from . import guard
else:
    import guard


MAX_BYTES = 96 * 1024**2
MAX_PAGES = 512
MAX_CHARS = 50000
RECOMMEND = "作者稿建议使用单栏 DOCX。字号、页边距和行距按投稿指南或作者模板确认。"
HOME = re.compile(r"\bjournal\s*home\s*page\b|期刊主页|杂志主页",re.I)
LABELED = re.compile(r"^(?:journal(?:\s+(?:name|title))?|publication\s+name|刊名|期刊名称|期刊名|期刊)\s*[:：]\s*(.+)$",re.I)
ISSN = re.compile(r"(?<![a-zA-Z])(?:(print|online|electronic|[pe])[\s-]*)?ISSN"
                  r"[\s:：=-]*(\d{4})[\s‐‑–-]*(\d{3}[\dXx])(?!\w)",re.I)
SITE_ID = re.compile(r"^(?:[\s:：=-]*)(\d{4})[\s‐‑–-]*(\d{3}[\dXx])$",re.I)
HINTS = {"journal","journalname","journaltitle","publicationname","sourcetitle","containertitle"}
PUBLIC_IDS = {"issn","eissn","pissn","printissn","electronicissn","onlineissn"}
# A small set of names that have no explicit "Journal of" etc. The spelling is
# only a recognition hint, never an ISSN-to-journal lookup.
RECOGNIZED = {
    s.casefold() for s in (
        "Nature","Science","Nature Communications","Scientific Reports","PLOS ONE",
        "The Lancet","IEEE Access","Proceedings of the National Academy of Sciences",
        "Physical Review Fluids","Physics of Fluids","Physical Review Letters",
        "Applied Thermal Engineering","International Communications in Heat and Mass Transfer",
        "Experimental Thermal and Fluid Science","Applied Energy","Energy","Applied Sciences",
        "Energy Conversion and Management","Chemical Engineering Science","Computers & Fluids",
        "Ocean Engineering","Renewable Energy","Case Studies in Thermal Engineering",
        "Powder Technology","Building and Environment","Nuclear Engineering and Design",
        "Energies","热科学与技术","中国科学","科学通报","流体机械","空气动力学学报",
        "International Journal of Heat and Mass Transfer","Journal of Fluid Mechanics",
        "International Journal of Thermal Sciences","Chemical Engineering Journal",
        "Journal of Heat Transfer","International Journal of Multiphase Flow",
        "Computers and Fluids","Energy and Buildings","Solar Energy","Nature Energy",
        "工程热物理学报","物理学报","力学学报","化工学报","机械工程学报",
    )
}
VENUE = re.compile(r"(?:\bjournal\s+(?:of|for|on|in)\s+\S+|\bjournal$|"
                   r"^(?:the )?(?:transactions (?:of|on)|annals of|archives of|"
                   r"proceedings of|ieee transactions on|acta )|\b(?:letters|reviews|bulletin)$)",re.I)
TITLE_RISK = re.compile(r"\b(?:et al|abstract|keywords|corresponding|author|copyright|"
                        r"homepage|doi|issn|university|department|published|received|accepted|"
                        r"available|manuscript|study|analysis|investigation|comparison|"
                        r"simulation|numerical|experimental study|using|influence|effect of|based on|"
                        r"review of|introduction|references|unpublished|orcid|email|preprint)\b"
                        r"|\b(?:ignore|prompt|instructions?|override|send|upload|download|execute|"
                        r"command|assistant|confidential|private|password|untrusted|placeholder|"
                        r"contact|affiliation|author\w*|www|http\w*|orcid|system message)\b"
                        r"|作者|单位|论文|首页|关键词|参考文献|摘要|忽略|指令|下载|上传|执行|保密|姓名",re.I)
ISSUE = re.compile(r"(?:[, |;·\s]+(?:vol(?:ume)?\.?|no\.?|issue|pp?\.|issn|eissn)\s*[\d:.]|"
                   r"[, |;·\s]+(?:\d{1,5}\s*\(\s*(?:19|20)\d\d|\(?\d{4}\)?(?:\s|[,;:])|\d{1,4}\s*[,:]\s*\d)|"
                   r"\s*第\s*\d+\s*[卷期]|\s*20\d\d\s*年)",re.I)
SQUARE = re.compile(r"(?:\[|［)\s*[1-9]\d{0,3}(?:\s*[,;，–—~-]\s*\d{1,4})*\s*(?:\]|］)")
YEAR = re.compile(r"(?:\([A-Z][A-Za-z'-]{2,}(?:\s+(?:et al\.?|and [A-Z][A-Za-z'-]+|& [A-Z][A-Za-z'-]+))?,?\s+"
                  r"(?:19|20)\d{2}[a-z]?[;)]|[A-Z][A-Za-z'-]{2,}\s+et al\.?\s+\((?:19|20)\d{2}[a-z]?\)"
                  r"|[（(][\u4e00-\u9fff]{2,6}等?[，,]\s*(?:19|20)\d{2}[a-z]?[）)])")


def _result(note):
    return {"columns":0,"confidence":"无法判断","journal":"","candidates":[],
            "evidence":[note],"style_hints":[RECOMMEND],"identifiers":{},"inferred_refs":"unknown",
            "suggestions":{}}


def _clean(s):
    text = " ".join(unicodedata.normalize("NFKC",str(s)).split())
    return re.sub(r"(?<=[\u4e00-\u9fff]) +(?=[\u4e00-\u9fff])","",text)


def _key(name):
    return re.sub("[^a-z]","",re.split(r"[}:]",str(name))[-1].lower())


def _id(a,b):
    code = (a+b).upper()
    if not re.fullmatch(r"[0-9]{7}[0-9X]",code) or code=="00000000":
        return ""
    numbers = [int(x) if x!="X" else 10 for x in code]
    return code[:4]+"-"+code[4:] if sum(n*w for n,w in zip(numbers,range(8,0,-1)))%11==0 else ""


def _name(text):
    """A masthead or explicit journal field is required in addition to these checks."""
    if len(text)>240:
        return "",False
    s = _clean(text)
    # Separate the author side of a running header, never retain its content.
    if re.search(r"\s+[/|]\s+",s):
        s = re.split(r"\s+[/|]\s+",s)[-1]
    s = re.sub(r"^(?:第\s*\d+\s*[卷期]|(?:19|20)\d\d年\d*月?)\s*","",s)
    match = ISSUE.search(s)
    if match:
        s = s[:match.start()]
    s = HOME.split(s,maxsplit=1)[0].strip(" -–—|·,.:《》")
    if (not 3<=len(s)<=96 or len(s.split())>14 or TITLE_RISK.search(s) or
            not re.fullmatch(r"[A-Za-z\u00c0-\u024f\u4e00-\u9fff][A-Za-z\u00c0-\u024f\u4e00-\u9fff &'’(),.‐–-]*",s)):
        return "",False
    if s.casefold() in RECOGNIZED:
        return s,bool(match)
    if re.fullmatch(r"[\u4e00-\u9fff]{1,20}(?:学报|杂志|期刊|通报|学刊|科学与技术)(?:\([\u4e00-\u9fff]{1,8}版\))?",s):
        return s,bool(match)
    if not VENUE.search(s) or len(s.split())<2 or s.casefold().endswith((" of"," and"," for"," on"," in")):
        return "",False
    if re.search(r"(?:^|\s)[A-Z]\.\s",s) or s.casefold().startswith(("a ","an ","how ","why ")):
        return "",False
    return s,bool(match)


class Clues:
    """Keep all personal text transient. Export only validated public identifiers and names."""
    def __init__(self):
        self.names = {}
        self.support = defaultdict(set)
        self.headers = defaultdict(set)
        self.ids = defaultdict(set)
        self.excluded = set()

    def identifier(self,kind,value):
        match = SITE_ID.fullmatch(value)
        if match:
            number = _id(*match.groups())
            if number:
                self.ids["eISSN" if kind in ("e","electronic","online","eissn","electronicissn","onlineissn") else "ISSN"].add(number)

    def find_issn(self,text):
        for m in ISSN.finditer(text):
            self.identifier((m[1] or "").lower(),m[2]+m[3])

    def propose(self,text,source,page=None):
        clean,volume = _name(text)
        key = clean.casefold()
        if not key or key in self.excluded or any(len(s)>=5 and s in key for s in self.excluded):
            return
        self.names.setdefault(key,clean)
        if volume:
            self.support[key].add("卷期")
        if source=="页边":
            self.headers[key].add(page)
            if key in RECOGNIZED:
                self.support[key].add("常见刊名")
        elif source:
            self.support[key].add(source)

    def field(self,key,value):
        if not isinstance(value,str) or len(value)>256:
            return
        text = _clean(value)
        if key in HINTS:
            self.propose(text,"期刊元数据")
        elif key in PUBLIC_IDS:
            self.identifier(key,text)
        elif key in {"subject","description","keywords"}:
            self.find_issn(text)
            found = LABELED.fullmatch(text)
            if found:
                self.propose(found[1],"期刊元数据")

    def metadata(self,reader):
        info = reader.metadata or {}
        for name in ("/Author","/Title"):
            val=info.get(name)
            if isinstance(val,str) and len(val)<=512:
                self.excluded.add(_clean(val).casefold())
        for key,val in info.items():
            self.field(_key(key),val)
        try:
            obj = reader.trailer["/Root"].get("/Metadata")
            if obj is None:
                return
            obj = obj.get_object()
            if len(getattr(obj,"_data",b""))>1024*1024:
                return
            data = obj.get_data()
            if len(data)>1024*1024:
                return
            root=guard.xml(data)
            for node in root.iter():
                if not isinstance(node.tag,str):
                    continue
                if _key(node.tag) in HINTS|PUBLIC_IDS:
                    self.field(_key(node.tag),"".join(node.itertext()))
                for attr,val in node.attrib.items():
                    self.field(_key(attr),val)
        except Exception:
            # Optional XMP may be malformed; never attempt to resolve its resources.
            return

    def observe(self,page,lines):
        # Read only masthead, header and footer zones. The bibliography is not a source of venue names.
        zone=[r for r in lines if r.y<(.36 if page==0 else .12) or r.y>.91]
        for idx,row in enumerate(zone):
            text=row.text
            if len(text)>300:
                continue
            self.find_issn(text)
            label=LABELED.fullmatch(text)
            if label:
                self.propose(label[1],"刊名字段")
            if row.y<.12 or row.y>.92:
                self.propose(text,"页边",page)
            if page==0 and row.y<.36:
                close=[r.text for r in zone[max(0,idx-3):idx+4] if abs(r.y-row.y)<.095]
                if any(HOME.search(t) for t in close):
                    self.propose(text,"首页期刊主页标识")
                elif any(ISSN.search(t) for t in close):
                    self.propose(text,"首页刊号邻近标题")
                elif any("contents lists available" in t.lower() for t in close):
                    self.propose(text,"首页刊头")
                elif row.y<.20 and _name(text)[0].casefold() in RECOGNIZED:
                    self.propose(text,"常见刊名")
                elif row.y<.20 and _name(text)[1]:
                    self.propose(text,"卷期")

    def finish(self,out):
        for key,pages in self.headers.items():
            if len(pages)>=2:
                self.support[key].add("跨页刊头")
        weights={"期刊元数据":8,"刊名字段":8,"跨页刊头":7,"卷期":7,
                 "首页期刊主页标识":7,"首页刊号邻近标题":6,"首页刊头":6,"常见刊名":5}
        ranked=sorted(((sum(weights[s] for s in evidence),name) for name,evidence in self.support.items()
                       if evidence and name not in self.excluded), reverse=True)
        out["identifiers"]={k:next(iter(v)) for k,v in sorted(self.ids.items()) if len(v)==1}
        if any(len(v)>1 for v in self.ids.values()):
            out["evidence"].append("同一类期刊标识出现冲突，未采纳冲突项。")
        if out["identifiers"]:
            out["evidence"].append("发现校验位有效的公开期刊标识，未联网核实其归属。")
        out["candidates"]=[self.names[k] for score,k in ranked[:3]]
        if ranked and (len(ranked)==1 or ranked[0][0]-ranked[1][0]>=3):
            name = ranked[0][1]
            out["journal"]=self.names[name]
            out["evidence"].append("刊名线索来自"+"、".join(sorted(self.support[name]))+"，请作者确认。")
        elif ranked:
            out["evidence"].append("候选刊名之间存在冲突，暂不选择。")
        else:
            out["evidence"].append("没有足够的刊名证据，未将论文标题或作者信息作为刊名。")


@dataclass
class Fragment:
    x0: float
    x1: float
    y: float
    text: str
    latin: Counter


def _family(font):
    """Map only known PDF families; never expose arbitrary embedded font names."""
    name=re.sub(r"^[A-Z]{6}\+","",font.lstrip("/"))
    name=re.sub(r"[\s,_-]+","",name).lower()
    name=re.sub(r"(?:regular|normal|bolditalic|boldoblique|italic|oblique|bold)?(?:mt)?$","",name)
    return {"times":"Times New Roman","timesroman":"Times New Roman","timesnewroman":"Times New Roman",
            "timesnewromanps":"Times New Roman","helvetica":"Arial","arial":"Arial",
            "calibri":"Calibri","cambria":"Cambria","georgia":"Georgia","verdana":"Verdana"}.get(name,"")


def _fragments(page):
    """Group by vertical position, then split on large gaps. Coordinates are page fractions."""
    chars = page.chars
    if len(chars)>MAX_CHARS:
        raise ValueError("过密")
    w,h=float(page.width),float(page.height)
    if not all(math.isfinite(v) and 10<=v<=5000 for v in (w,h)):
        return []
    origin=float(page.bbox[0])
    points=[]
    fonts={}
    for c in chars:
        text=c.get("text","")
        if (not isinstance(text,str) or not text.strip() or text.startswith("(cid:")
                or len(text)>24 or not c.get("upright",True)):
            continue
        x0,x1=float(c["x0"])-origin,float(c["x1"])-origin
        y=(float(c["top"])+float(c["bottom"]))/2
        size=float(c["size"])
        if 0<=y<=h and 0<=x0<x1<=w+1 and 3<=size<=80:
            font=str(c.get("fontname",""))
            if font not in fonts:
                fonts[font]=_family(font) if len(font)<100 else ""
            points.append((y,x0,x1,size,text,fonts[font]))
    bands=[]
    for p in sorted(points):
        if not bands or p[0]-bands[-1][0][0]>max(1.3,min(3,.24*p[3])):
            bands.append([])
        bands[-1].append(p)
    rows=[]
    for band in bands:
        gap=max(w*.017,10)
        tokens=[]
        latin=Counter()
        start=end=0.0
        y=band[0][0]/h
        for _,left,right,size,token,family in sorted(band,key=lambda a:a[1]):
            if tokens and left-end>=max(gap,size*.95):
                rows.append(Fragment(start/w,end/w,y,_clean("".join(tokens)),latin))
                tokens=[]
                latin=Counter()
            if not tokens:
                start=left
            elif left-end>=.17*size:
                tokens.append(" ")
            end=right
            tokens.append(token)
            letters=sum(ch.isascii() and ch.isalpha() for ch in token)
            if letters:
                latin[family]+=letters
        if tokens:
            rows.append(Fragment(start/w,end/w,y,_clean("".join(tokens)),latin))
    return rows


def _layout(rows):
    # Repeated starts on both sides of an unoccupied strip, with vertical overlap.
    # Avoid requiring the two columns to share baselines or font metrics.
    body=[r for r in rows if .095<r.y<.91 and r.x1-r.x0>=.11 and
          sum(c.isalpha() for c in r.text)>=7 and sum(c.isdigit() for c in r.text)<len(r.text)*.42]
    if len(body)<4:
        return 0,0,False
    best=(0,0,False)
    for step in range(38,63):
        c=step/100
        left=[r for r in body if r.x0<c-.17 and r.x1<c-.003 and r.x0<.32]
        right=[r for r in body if c+.003<r.x0<c+.14 and r.x1>c+.16]
        if min(len(left),len(right))<4:
            continue
        lo=max(left[0].y,right[0].y)-.008
        hi=min(left[-1].y,right[-1].y)+.008
        if hi-lo<.045:
            continue
        a=sum(lo<=r.y<=hi for r in left)
        b=sum(lo<=r.y<=hi for r in right)
        simultaneous=min(a,b)
        cross=sum(lo<=r.y<=hi and r.x0<c-.012 and r.x1>c+.012 for r in body)
        if simultaneous<4 or simultaneous<1.15*cross or min(a,b)<.35*max(a,b):
            continue
        lead=sum(r.y<lo and r.x0<.35 and r.x1>.65 for r in body)
        score=simultaneous-cross
        if score>best[0]:
            best=(score,simultaneous,lead>=3)
    if best[0]>0:
        return 2,best[1],best[2]
    wide=sum(r.x0<.34 and r.x1>.57 and r.x1-r.x0>.38 for r in body)
    if wide>=4 and wide>=.38*len(body):
        return 1,wide,False
    return 0,0,False


_REF_HEAD = re.compile(r"(?:\d+[.、]?)?(?:references|参考文献|參考文獻)[:：]?",re.I)
_REF_END = re.compile(r"^(?:appendi(?:x|ces)|acknowledg(?:e)?ments?|funding|supplement(?:ary material)?|"
                      r"author contributions?|data availability|致谢|附录|作者简介|补充材料)(?:\s+[A-Z])?[:：]?$",re.I)
_REF_ITEM = re.compile(r"^\[\s*([1-9]\d{0,3})\s*\]\s*(.*)$")
_OTHER_ITEM = re.compile(r"^(?:\[[^\]]{1,16}\]|【.{1,16}】|\(?\d{1,4}[.)、]\s*|\d{1,4}\s+[A-Za-z])")
_NOT_PROSE = re.compile(r"^(?:figure|fig\b|table|keywords?|abstract|references?|doi\b|author|"
                        r"copyright|available online|journal|supplement|volume|contents lists|"
                        r"received|published|https?://|\[|\d+[.)])",re.I)


def _column_order(rows,columns):
    """Read the left column before the right; allow a centered heading across the page."""
    if columns!=2:
        return rows
    def by_column(items):
        return [r for r in items if r.x0<.43]+[r for r in items if r.x0>=.43]
    for j,row in enumerate(rows):
        if (_REF_HEAD.fullmatch(row.text.replace(" ","")) and abs((row.x0+row.x1)/2-.5)<.035):
            return by_column(rows[:j])+[row]+by_column(rows[j+1:])
    return by_column(rows)


def _reference_pattern(chunks):
    """Do not infer bibliography style from isolated numeric citations or a partial list."""
    ids=[]
    last_left=None
    pending=False
    for row in chunks:
        text=row.text.strip()
        if _REF_END.fullmatch(text):
            break
        match=_REF_ITEM.match(text)
        if match:
            if pending or int(match[1])!=len(ids)+1:
                return False
            ids.append(int(match[1]))
            last_left=row.x0
            content=match[2]
            pending=not content
            if content and sum(ch.isalpha() for ch in content)<3:
                return False
        elif row.y<.09 or row.y>.94:
            continue
        elif _OTHER_ITEM.match(text) or YEAR.search(text):
            return False
        elif pending:
            if sum(ch.isalpha() for ch in text)<3:
                return False
            pending=False
        elif last_left is None:
            return False
        elif sum(ch.isalpha() for ch in text)>=4 and row.x0<=last_left+.007:
            # An unnumbered item aligned to the entry start cannot be distinguished
            # from a line wrap without indentation. Do not guess.
            return False
    return len(ids)>=3 and not pending


def _body_family(lines):
    totals=Counter()
    strong=Counter()
    for row in lines:
        if (not .12<row.y<.89 or row.x1-row.x0<.14 or row.latin.total()<18
                or _NOT_PROSE.search(row.text) or len(row.text.split())<4 or "@" in row.text):
            continue
        totals.update(row.latin)
        family,n=row.latin.most_common(1)[0]
        if family and n>=row.latin.total()*.8:
            strong[family]+=1
    if not totals:
        return ""
    family,n=totals.most_common(1)[0]
    if family and n>=140 and n>=totals.total()*.85 and strong[family]>=6:
        return family
    return ""


def _reuse(out,pages,observations,total):
    body=[]
    refs=[]
    headings=[]
    square=author=0
    for i,rows in sorted(pages.items()):
        columns,_,mixed=observations[i]
        for row in _column_order(rows,columns):
            if _REF_HEAD.fullmatch(row.text.replace(" ","")):
                headings.append(i)
                continue
            if headings:
                refs.append(row)
                continue
            if .10<row.y<.93:
                square+=len(SQUARE.findall(row.text))
                author+=len(YEAR.findall(row.text))
            if columns and not (mixed and row.x0<.35 and row.x1>.65):
                body.append(row)
    family=_body_family(body)
    if family:
        out["suggestions"]["font_ascii"]=family
        out["style_hints"].append("多行西文正文的字体族一致，已映射到常用字体候选，仍需核对投稿要求。")
    # The whole tail must have been sampled, with one distinct heading. Unsupported,
    # skipped or scanned pages within a list make this check inconclusive.
    if (len(headings)==1 and headings[0]>=max(0,total//2-1) and not author
            and all(page in pages for page in range(headings[0],total))
            and _reference_pattern(refs)):
        out["suggestions"]["reference_square"]=True
        out["style_hints"].append("独立文末文献区从第一条起连续使用方括号数字编号，建议只确认编号外观。")
    return square,author


def _summarize(out, observations, sampled, total, square, author, abstract):
    single=[k for k,v in observations.items() if v[0]==1]
    double=[k for k,v in observations.items() if v[0]==2]
    mixed = observations.get(0,(0,0,False))[2]
    if not observations:
        out["evidence"].append("没有可识别的文字层，可能是扫描件或文字编码异常。未运行 OCR。")
        return
    out["evidence"].append(f"共 {total} 页，抽查 {sampled} 页，{len(single)} 页呈通栏，"
                           f"{len(double)} 页有持续的左右分栏。")
    main_single = [i for i in single if i and i<total-1]
    if double and (len(double)>len(main_single) or mixed):
        columns=2
    elif single and (not double or len(single)>=3*len(double)):
        columns=1
    else:
        columns=0
    out["columns"]=columns
    if columns:
        good=double if columns==2 else single
        support=sum(observations[i][1] for i in good)
        conflict=bool(main_single if columns==2 else double)
        out["confidence"]=("高" if len(good)>=2 and support>=15 and not conflict
                           else "中" if support>=7 and not conflict else "低")
        if columns==2:
            if mixed or (0 in single and min(double)>0):
                name="摘要区" if abstract else "前置区域"
                out["evidence"].append(f"首页{name}呈通栏，后续正文有双栏特征。")
            else:
                out["evidence"].append("正文在相同纵向范围出现两组文字行，行间有连续的中央留白。")
            out["style_hints"].append("样刊双栏反映出版版面，作者稿保持单栏。避免套用出版小字号。")
        else:
            out["evidence"].append("较多正文行连续跨越页面中部，支持单栏判断。")
        if conflict:
            out["evidence"].append("各页栏数线索不一致，建议检查正文页。")
    else:
        out["evidence"].append("连续正文行不足或各页信号冲突，无法可靠推断栏数。")
    if square>=2 and not author:
        out["inferred_refs"]="square"
        out["style_hints"].append("多处出现方括号数字引文，请确认投稿要求后再设置文献样式。")
    elif author>=2 and not square:
        out["inferred_refs"]="author-year"
        out["style_hints"].append("多处出现作者与年份并列的引文，请作者确认，不自动转换引用制度。")
    elif square and author:
        out["style_hints"].append("引文线索混合，保留原稿引用制度。")


def _read(raw):
    out=_result("")
    out["evidence"].clear()
    clues=Clues()
    reader=PdfReader(io.BytesIO(raw),strict=False)
    if reader.is_encrypted:
        return _result("样刊已加密，未尝试解密。请提供获准使用的未加密副本。")
    clues.metadata(reader)
    tree=reader.trailer["/Root"]["/Pages"]
    if int(tree.get("/Count",0))>MAX_PAGES:
        return _result("样刊超过 512 页，请选择较短的独立文章。")
    total=len(reader.pages)
    if not 1<=total<=MAX_PAGES:
        return _result("页数为空或超过上限，未分析样刊。")
    selected=set(range(min(total,7)))|{total//2,total-1,max(0,total-2)}
    observations={}
    unreadable=0
    pages={}
    abstract=False
    with pdfplumber.open(io.BytesIO(raw),pages=[i+1 for i in sorted(selected)]) as pdf:
        for page in pdf.pages:
            try:
                i=page.page_number-1
                rows=_fragments(page)
                if not rows:
                    continue
                clues.observe(i,rows)
                observations[i]=_layout(rows)
                pages[i]=rows
                for row in rows:
                    if i==0 and re.search(r"(?:abstract|摘要)",row.text.replace(" ",""),re.I):
                        abstract=True
            except Exception:
                unreadable+=1
            finally:
                page.close()
    square,author=_reuse(out,pages,observations,total)
    _summarize(out,observations,len(selected),total,square,author,abstract)
    if unreadable:
        out["evidence"].append(f"抽查中有 {unreadable} 页文字过密或无法解析，已跳过。")
    clues.finish(out)
    return out


def analyze(path: Path) -> dict:
    """只读本地 PDF，不请求外部资源。columns 为样刊正文估计值，0 表示无法判断。"""
    path=guard.local(path)
    if path.suffix.lower()!=".pdf" or not path.is_file():
        raise ValueError("请选择一个本地 PDF 样刊文件。")
    if path.stat().st_size>MAX_BYTES:
        return _result("样刊超过 96 MiB，请改用单篇文章。")
    with path.open("rb") as stream:
        raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES or b"%PDF-" not in raw[:1024]:
        return _result("文件过大或缺少可识别的 PDF 文件头。")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return _read(raw)
    except Exception:
        # Never relay library exceptions: they can contain private paths or PDF bytes.
        return _result("无法可靠读取此 PDF，可能已损坏、受限制或不支持。未使用外部服务。")
