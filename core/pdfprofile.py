"""Extract explicit (not guessed) Chinese typography declarations from a local PDF."""
from collections import defaultdict
from pypdf import PdfReader
import re,logging
from . import guard
def read(path):
    path=guard.local(path)
    if path.stat().st_size>32*1024*1024:raise ValueError('PDF 规范超过 32 MiB，请另选精简的格式规范。')
    log=logging.getLogger('pypdf');prev=log.disabled;log.disabled=True
    try:
        with path.open('rb') as handle:
            book=PdfReader(handle,strict=True)
            if book.is_encrypted or len(book.pages)>150:raise ValueError('仅支持未加密的 150 页以内文本型 PDF 规范。')
            rows=[line for page in book.pages for line in (page.extract_text() or '').splitlines()]
    finally:log.disabled=prev
    return parse(rows)
def parse(rows):
    styles={'中文正文':'body','正文':'body','一级标题':'h1','二级标题':'h2','三级标题':'h3','四级标题':'h4','图题':'figure_caption','表题':'table_caption','参考文献条目':'reference','论文标题':'title','表格文字':'table_cell','摘要正文':'abstract'}
    sizes={'小二':18,'二号':22,'小三':15,'三号':16,'小四':12,'四号':14,'小五':9,'五号':10.5,'小六':6.5,'六号':7.5}
    rules={};samples={};warnings=['PDF 仅提取以样式名开头的明确文字规则。请核对原规范，未识别项保留原样。不推测扫描图中的字体或边距。']
    groups=defaultdict(list)
    for line in rows:
        line=re.sub(r'\s+','',line).rstrip('。')
        m=re.fullmatch('('+'|'.join(styles)+r')[：:](.{2,95})',line)
        if not m:continue
        key,value=m.groups();role=styles[key]
        if re.search('除|不得|例如|示例|建议|或|不采用|不使用|不加|可选|不要|其它|其余|禁止|仅限|避免|不得|如需|不适用',value):
            warnings.append(key+' 含条件，已跳过。');continue
        p={};r={}
        cn=set(re.findall('仿宋|黑体|宋体|楷体|微软雅黑|等线',value))
        sz={sizes[x] for x in re.findall('|'.join(sizes),value)}
        sz.update(float(q) for q in re.findall(r'(?<![\d.])(\d{1,2}(?:\.5)?)pt',value,re.I))
        if len(cn)>1 or len(sz)>1:
            warnings.append(key+' 有多组字体或字号，已跳过。');continue
        fonts={}
        if cn:fonts['eastAsia']=cn.pop()
        en=re.search('TimesNewRoman|Arial|Calibri',value,re.I)
        if en:
            ff={'timesnewroman':'Times New Roman','arial':'Arial','calibri':'Calibri'}[en[0].lower()]
            fonts.update(ascii=ff,hAnsi=ff)
        if fonts:r['rFonts']=fonts
        if sz:
            size=sz.pop()
            if 7<=size<=34:r['sz']={'val':str(round(size*2))}
        if '加粗' in value and role in ('title','h1','h2','h3','h4'):r['b']={'val':'1'}
        for k,v in {'两端对齐':'both','左对齐':'left','居中':'center','右对齐':'right'}.items():
            if k in value:p['jc']={'val':v}
        spacing=re.search(r'(\d+(?:\.\d+)?)倍行距',value)
        if spacing and 1<=float(spacing[1])<=3:p['spacing']={'line':str(round(240*float(spacing[1]))),'lineRule':'auto'}
        if re.search(r'首行缩进[两二2](个)?字',value):p['ind']={'firstLineChars':'200'}
        if r or p:groups[role].append([p,r])
    for role,pairs in groups.items():
        if all(el==pairs[0] for el in pairs):rules[role]=pairs[0];samples[role]=len(pairs)
        else:warnings.append('重复规则冲突，保留原样 '+role)
    if not rules:raise ValueError('未找到明确格式规则。请选择 DOCX 模板或包含“正文：宋体，小四，1.5 倍行距”等单行规则的 PDF。')
    return {'schema':1,'rules':rules,'page':{},'samples':samples,'ref_rules':{},'warnings':warnings}
