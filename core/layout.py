#!/usr/bin/env python3
"""Template-only OOXML layout transfer and independent comparison. No Word macros or network."""

import copy

import io
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from lxml import etree as E

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
DOC = 'word/document.xml'
PORDER = "pStyle keepNext keepLines pageBreakBefore framePr widowControl numPr suppressLineNumbers pBdr shd tabs suppressAutoHyphens kinsoku wordWrap overflowPunct topLinePunct autoSpaceDE autoSpaceDN bidi adjustRightInd snapToGrid spacing ind contextualSpacing mirrorIndents suppressOverlap jc textDirection textAlignment textboxTightWrap outlineLvl divId cnfStyle rPr sectPr pPrChange".split()
RORDER = "rStyle rFonts b bCs i iCs caps smallCaps strike dstrike outline shadow emboss imprint noProof snapToGrid vanish webHidden color spacing w kern position sz szCs highlight u effect bdr shd fitText vertAlign rtl cs em lang eastAsianLayout specVanish oMath rPrChange".split()
SORDER = "headerReference footerReference footnotePr endnotePr type pgSz pgMar paperSrc pgBorders lnNumType pgNumType cols formProt vAlign noEndnote titlePg textDirection bidi rtlGutter docGrid printerSettings sectPrChange".split()
PROP = {
'pPr':{'jc':'val', 'spacing':'before after beforeLines afterLines beforeAutospacing afterAutospacing line lineRule',
       'ind':'left leftChars right rightChars firstLine firstLineChars hanging hangingChars start end startChars endChars',
       'keepNext':'val','keepLines':'val','widowControl':'val','contextualSpacing':'val','snapToGrid':'val'},
'rPr':{'rFonts':'ascii hAnsi eastAsia cs', 'sz':'val','szCs':'val','b':'val','bCs':'val','i':'val','iCs':'val','color':'val'},
'sectPr':{'pgSz':'w h orient','pgMar':'top right bottom left header footer gutter','cols':'num space equalWidth sep'}}
ROLES = set("title subtitle abstract_head abstract keywords caption figure_caption table_caption table_cell references_head reference body heading footer header footnote endnote skip inline_picture".split()) | {'h'+str(i) for i in range(1,10)}
ORDER={'rPr':RORDER,'pPr':PORDER,'sectPr':SORDER}
TOGGLES={'b','i','bCs','iCs','keepNext','keepLines','widowControl','contextualSpacing','snapToGrid'}
FONT_THEME={'ascii':'asciiTheme','hAnsi':'hAnsiTheme','eastAsia':'eastAsiaTheme','cs':'cstheme'}
from . import guard
xml=guard.xml
files=guard.package
partnames=guard.parts
def require(condition,reason):
    if not condition:raise ValueError(reason)
def string(p):
    return ''.join(t.text or '' for t in p.iter(W+'t'))

def childval(e,tag,default=''):
    if e is None: return default
    n=e.find(W+tag)
    return n.get(W+'val',default) if n is not None else default

def merge(dst,src):
    for k,d in src.items():
        a=dst.setdefault(k,{})
        if k=='ind':
            for group in [('hanging','hangingChars','firstLine','firstLineChars'),('left','leftChars','start','startChars'),('right','rightChars','end','endChars')]:
                if set(d).intersection(group):
                    for item in group:a.pop(item,None)
        if k=='spacing':
            for s in ['before','after']:
                if s in d or s+'Lines' in d:
                    for key in [s,s+'Lines',s+'Autospacing']:a.pop(key,None)
        a.update(d)
    return dst

def props(parent,kind):
    data={}
    if parent is None:return data
    for name,attrs in PROP[kind].items():
        el=parent.find(W+name)
        if el is None:continue
        if name=='cols' and (len(el) or el.get(W+'equalWidth') in ['0','false']):continue
        d={a:el.get(W+a) for a in attrs.split() if el.get(W+a) is not None}
        if name in TOGGLES and not d:d['val']='1'
        if name=='pgSz' and d:d.setdefault('orient','portrait')
        if name=='cols' and d:d.setdefault('num','1')
        if d:data[name]=d
    return data

def consensus(items):
    if not items:return {}
    return {k:v for k,v in items[0].items() if all(x.get(k)==v for x in items[1:])}

def field_guard(root,allow_draw=False):
    # A complex field may span paragraphs. Skip the whole paragraph, including unbalanced fields.
    marked=set()
    depth=0
    for ev,el in E.iterwalk(root,events=('start','end')):
        if el.tag==W+'p' and depth:marked.add(el)
        if ev!='start':continue
        if el.tag in (W+'fldSimple',W+'instrText',W+'fldChar',W+'drawing',W+'object',W+'pict',M+'oMath',
                     W+'sdt',W+'ins',W+'del',W+'moveFrom',W+'moveTo',W+'pPrChange',W+'rPrChange'):
            if not (allow_draw and el.tag==W+'drawing'):
                marked.update(el.iterancestors(W+'p'))
        if el.tag==W+'fldChar':
            typ=el.get(W+'fldCharType')
            if typ=='begin':depth+=1
            if typ=='end':depth=max(0,depth-1)
    return marked

def readconfig(path):
    obj=json.loads(Path(path).read_text(encoding='utf-8-sig')) if path else {}
    require(isinstance(obj,dict) and not set(obj)-{'roles','template_roles','styles','page_mm','sections','skip'},'规则文件含未知键')
    for key in ('roles','template_roles'):
        for i,r in obj.get(key,{}).items():
            require(i.isdigit() and int(i)>0 and r in ROLES,'无效的段落编号或类型')
    return obj

class Paper:
    def __init__(self,src):
        self.pkg=files(src)
        self.trees={name:xml(self.pkg[name]) for name in partnames(self.pkg)}
        self.main=self.trees[DOC]
        self.body=self.main.find(W+'body')
        require(self.body is not None,'需要标准 WordprocessingML 文档，严格型文档请先转换副本')
        self.secs=[s for s in self.main.iter(W+'sectPr') if not any(n.tag==W+'sectPrChange' for n in s.iterancestors())]
        st=xml(self.pkg['word/styles.xml'])
        self.styles={s.get(W+'styleId'):s for s in st.findall(W+'style') if s.get(W+'type')=='paragraph'}
        self.default=next((k for k,s in self.styles.items() if s.get(W+'default') in ('1','true')),'Normal')
        self.labels={k:childval(s,'name',k) for k,s in self.styles.items()}
        self.paras={p:i for i,p in enumerate(self.body.findall(W+'p'),1)}
        self.guard=set()
        self.field_only=field_guard(self.main,True)
        for root in self.trees.values():self.guard.update(field_guard(root))

    def inherited(self,sid,kind):
        chain=[]
        while sid in self.styles and sid not in chain:
            chain.append(sid)
            sid=childval(self.styles[sid],'basedOn')
        data={}
        for k in reversed(chain):merge(data,props(self.styles[k].find(W+kind),kind))
        return data

    def rows(self,mapping=None):
        mapping=mapping or {}
        require(all(int(i)<=len(self.paras) for i in mapping),'规则中指定的段落不存在')
        ref=abstract=False
        for name,root in self.trees.items():
            for p in root.iter(W+'p'):
                i=self.paras.get(p)
                val=string(p).strip()
                pr=p.find(W+'pPr')
                sid=childval(pr,'pStyle',self.default)
                label=re.sub(r'[\s_-]','',self.labels.get(sid,sid)).lower()
                outline=childval(pr,'outlineLvl')
                if not outline and sid in self.styles:outline=childval(self.styles[sid].find(W+'pPr'),'outlineLvl')
                blocked=p in self.guard or any(x.tag not in (W+'tc',W+'tr',W+'tbl',W+'body',W+'document',W+'hdr',W+'ftr',W+'footnotes',W+'footnote',W+'endnotes',W+'endnote') for x in p.iterancestors())
                head=re.fullmatch(r'(?:heading|标题)([1-9])',label)
                t=re.sub(r'\s+','',val).rstrip('：:').lower()
                if not val or blocked:role='skip'
                elif name!=DOC:role=re.sub(r'[0-9]','',Path(name).stem).rstrip('s')
                elif i is None:role='table_cell' if any(x.tag==W+'tc' for x in p.iterancestors()) else 'skip'
                elif str(i) in mapping:role=mapping[str(i)]
                elif t in {'参考文献','references','bibliography','参考资料','文献列表','workscited'}:role='references_head'
                elif t in {'摘要','中文摘要','英文摘要','abstract'}:role='abstract_head'
                elif re.match(r'^(?:关键\s*词|key\s*words?)\s*[:：]',val,re.I):role='keywords'
                elif label.startswith(('toc','目录','index','图表目录')) or t in ('目录','contents','tableofcontents'):role='skip'
                elif re.match(r'^(?:图|fig\.?|figure)\s*[A-Z]?\d+(?:[.－–-]\d+)*(?:\s|[.：:])',val,re.I):role='figure_caption'
                elif re.match(r'^(?:表|table)\s*[A-Z]?\d+(?:[.－–-]\d+)*(?:\s|[.：:])',val,re.I):role='table_caption'
                elif label in ('caption','题注','图题','表题'):role='caption'
                elif label in ('title','标题','论文标题','论文题目'):role='title'
                elif label in ('subtitle','副标题'):role='subtitle'
                elif head:role='h'+head.group(1)
                elif outline in list('012345678'):role='h'+str(int(outline)+1)
                elif t in ('致谢','acknowledgments','acknowledgements','附录','appendix','appendices','引言','绪论','结论','introduction','conclusion','conclusions') or re.match(r'^第[一二三四五六七八九十百〇\d]+章',val) and len(val)<90:role='h1'
                elif ref or label in ('bibliography','参考文献','reference'):role='reference'
                elif abstract:role='abstract'
                elif pr is not None and pr.find(W+'numPr') is not None:role='skip'
                elif label in ('normal','正文','bodytext','body','正文文本','普通','normalweb') or sid==self.default:role='body'
                else:role='skip'
                if i:
                    if role in {'references_head','abstract_head','keywords','title','heading'} or re.fullmatch(r'h\d',role):
                        ref=role=='references_head'
                        abstract=role=='abstract_head'
                yield name,p,i,sid,role,blocked

    def learn(self,mapping):
        grouped=defaultdict(list)
        for p in self.paras:
            if is_picture(p) and p not in self.field_only and plain_picture(p):
                align=props(p.find(W+'pPr'),'pPr').get('jc')
                if align:grouped['inline_picture'].append(({'jc':align},{}))
                else:grouped['inline_picture'].append(({},{}))
        for name,p,i,sid,role,blocked in self.rows(mapping):
            if role=='skip':continue
            pd=merge(self.inherited(sid,'pPr'),props(p.find(W+'pPr'),'pPr'))
            runs=[r for r in p.findall(W+'r') if string(r).strip() and r.find(W+'rPr/'+W+'rStyle') is None and r.find(W+'rPr/'+W+'vertAlign') is None]
            char=consensus([props(r.find(W+'rPr'),'rPr') for r in runs])
            rd=merge(self.inherited(sid,'rPr'),char)
            grouped[role].append((pd,rd))
        data={role:[consensus([pair[j] for pair in items]) for j in (0,1)] for role,items in grouped.items()}
        for sid,label in self.labels.items():
            s=re.sub(r'[\s_-]','',label).lower()
            head=re.fullmatch(r'(?:heading|标题)([1-9])',s)
            role='h'+head.group(1) if head else {'normal':'body','正文':'body','title':'title','标题':'title','caption':'caption','题注':'caption','bibliography':'reference'}.get(s)
            if role and role not in data:data[role]=[self.inherited(sid,k) for k in ('pPr','rPr')]
        return data,{k:len(v) for k,v in grouped.items()}

    def dump(self,mapping):
        rules,counts=self.learn(mapping)
        return {'format':'OOXML. Lengths in twips, sz in half-points. Body paragraph numbers start at 1.',
                'page':[props(s,'sectPr') for s in self.secs], 'rules':rules,'samples':counts,
                'paragraphs':[{'paragraph':i,'style':sid,'role':r,'protected':b,'preview':string(p)[:70]}
                    for n,p,i,sid,r,b in self.rows(mapping) if i]}

LABELS={'body':'正文','title':'论文标题','subtitle':'副标题','abstract_head':'摘要标题','abstract':'摘要','keywords':'关键词','reference':'文献条目','references_head':'文献标题','figure_caption':'图题','caption':'题注','table_caption':'表题','table_cell':'表格','header':'页眉','footer':'页脚','footnote':'脚注','endnote':'尾注','skip':'保护 / 未识别',**{f'h{i}':f'{i} 级标题' for i in range(1,10)}}

def place(parent,kind,name):
    el=parent.find(W+name)
    if el is None:
        el=E.Element(W+name)
        order=ORDER[kind]
        idx=order.index(name)
        for i,old in enumerate(parent):
            if not isinstance(old.tag,str):continue
            key=old.tag[len(W):]
            if key in order and order.index(key)>idx:
                parent.insert(i,el);break
        else:parent.append(el)
    return el

def setprops(obj,kind,d,heading=False):
    if not d:return 0
    el=obj if kind=='sectPr' else obj.find(W+kind)
    if el is None:
        el=E.Element(W+kind)
        obj.insert(0,el)
    old=E.tostring(el)
    for name,values in d.items():
        if name not in PROP[kind]:raise ValueError('模板属性超出许可范围')
        if name in ('b','i','bCs','iCs','color') and not heading:continue
        if name=='color' and not re.fullmatch('[a-fA-F0-9]{6}|auto',values.get('val','')):continue
        node=el.find(W+name)
        if node is not None and len(node):continue
        if name=='cols' and node is not None and node.get(W+'equalWidth') in ('0','false'):continue
        node=place(el,kind,name)
        if name in ['spacing','ind']:
            fin=merge({name:props(el,kind).get(name,{})},{name:values})[name]
            for key in PROP[kind][name].split():
                if key not in fin:node.attrib.pop(W+key,None)
        if name=='color':
            for a in ('themeColor','themeTint','themeShade'):node.attrib.pop(W+a,None)
        for key,v in values.items():
            require(key in PROP[kind][name].split() and isinstance(v,str) and len(v)<160,'模板参数不受支持')
            if name=='rFonts':node.attrib.pop(W+FONT_THEME[key],None)
            node.set(W+key,v)
    if len(el)==0 and kind!='sectPr':obj.remove(el);return 0
    return int(old!=E.tostring(el))

def is_picture(p):
    return p.find(W+'r/'+W+'drawing/{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}inline') is not None

def plain_picture(p):
    return (len(list(p.iter(W+'drawing')))==1 and not string(p).strip() and
            p.find('.//{http://schemas.openxmlformats.org/drawingml/2006/picture}pic') is not None and
            p.find('.//'+W+'rPrChange') is None and
            all(x.tag in (W+'r',W+'pPr') for x in p) and
            all(y.tag in (W+'rPr',W+'drawing') for x in p.findall(W+'r') for y in x)
            and p.find('.//'+W+'pPrChange') is None)

LABELS['inline_picture']='独立图片对齐'

def collect(template,mapping=None):
    rules,samples=template.learn(mapping or {})
    pages=[props(s,'sectPr') for s in template.secs]
    common=consensus(pages)
    from . import references
    return {'schema':1,'rules':rules,'page':common,'samples':samples,'ref_rules':references.infer_rules(template.pkg[DOC]),
            'warnings':(['模板各节页面参数不同，只使用一致项。'] if any(s!=common for s in pages) else [])}

def summary(profile):
    def mm(v):return str(round(int(v)*25.4/1440,1))
    page=profile['page'];dim=page.get('pgSz',{});mar=page.get('pgMar',{})
    lines=[]
    if 'w' in dim and 'h' in dim:lines.append('纸张   '+mm(dim['w'])+' × '+mm(dim['h'])+' mm')
    if mar:lines.append('页边距   '+'   '.join(t+' '+mm(mar[k]) for t,k in zip('上下左右',['top','bottom','left','right']) if k in mar)+' mm')
    for role,(p,r) in profile['rules'].items():
        vals=[]
        for k in ('eastAsia','ascii'):
            v=r.get('rFonts',{}).get(k)
            if v and v not in vals:vals.append(v)
        if 'sz' in r:vals.append(str(int(r['sz']['val'])/2)+' pt')
        if 'jc' in p:vals.append({'both':'两端对齐','center':'居中','left':'左对齐','right':'右对齐'}.get(p['jc']['val'],p['jc']['val']))
        if 'spacing' in p and 'line' in p['spacing']:
            sp=p['spacing'];v=int(sp['line'])
            vals.append(str(round(v/240,2))+' 倍行距' if sp.get('lineRule','auto')=='auto' else str(v/20)+' pt 行距')
        if role in profile['samples'] and (p or r):
            lines.append(f"{LABELS.get(role,role)}  /  {profile['samples'][role]} 段    "+('   '.join(vals) or '段落格式'))
    return lines

def apply(paper,profile,refs=False,mapping=None,skip=(),three=False):
    result=paper.pkg.copy();count=Counter();edits=[];warnings=list(profile.get('warnings',[]))
    spec=profile['rules']
    page=profile['page']
    if 'page' not in skip:
        if len(paper.secs)>1:
            warnings.append('多节原稿保留各节尺寸与栏数，只同步公共页边距。')
            page={k:v for k,v in page.items() if k=='pgMar'}
        for idx,s in enumerate(paper.secs,1):
            if s.find(W+'sectPrChange') is not None:continue
            before=props(s,'sectPr')
            if setprops(s,'sectPr',page):
                edits.append({'section':idx,'before':before,'after':props(s,'sectPr')});count['页面设置']+=1
    skipped=Counter();indices=Counter()
    for n,p,i,sid,r,blocked in paper.rows(mapping):
        indices[n]+=1
        if r in skip:continue
        if i and 'inline_picture' in spec and 'inline_picture' not in skip and p not in paper.field_only and is_picture(p) and plain_picture(p):
            align=spec['inline_picture'][0].get('jc')
            if align and align.get('val') in ('center','left','right'):
                old=props(p.find(W+'pPr'),'pPr').get('jc')
                if setprops(p,'pPr',{'jc':align}):
                    edits.append({'part':n,'position':indices[n],'paragraph':i,'rule':'inline_picture','before':old,'after':align})
                    count['独立图片对齐']+=1
                continue
        target=r
        if r.endswith('_caption') and r not in spec:target='caption'
        if r in ('abstract_head','references_head') and r not in spec:target='h1'
        if blocked or target not in spec or r=='skip':
            if blocked:skipped['受保护的域、公式、图片或修订段落']+=1
            elif string(p).strip():skipped[LABELS.get(r,r)] += 1
            continue
        pd,rd=spec[target]
        before=guard.digest(E.tostring(p))
        change=setprops(p,'pPr',pd)
        for run in p.findall(W+'r'):
            if not string(run).strip() or run.find(W+'rPr/'+W+'rStyle') is not None or run.find(W+'rPr/'+W+'vertAlign') is not None:continue
            change+=setprops(run,'rPr',rd,r in ('title','subtitle','abstract_head','references_head') or bool(re.fullmatch('h[1-9]',r)))
        if change:
            edits.append({'part':n,'position':indices[n],'paragraph':i,'rule':target,'source_style':sid,'before':before,'after':guard.digest(E.tostring(p))})
            count[LABELS.get(r,r)]+=1
    for n,tree in paper.trees.items():result[n]=E.tostring(tree,encoding='UTF-8',xml_declaration=True,standalone=True)
    changes=[];original=paper.pkg[DOC]
    if refs and 'reference' not in skip:
        from . import references
        rr=profile.get('ref_rules',{})
        original,c0=references.format_refs(original,rr)
        result[DOC],changes=references.format_refs(result[DOC],rr)
        require(changes==c0,'文献变更映射不一致')
        if changes:count['文献展示格式']=len(changes)
        if not rr or all(x=='keep' for x in rr.values()):warnings.append('模板缺少明确文献著录样例，保留原有著录。')
    if three:
        # explicitly authorised table-only transform, replay from the unformatted original
        result[DOC],ids=table_borders(result[DOC])
        original,oldids=table_borders(original)
        require(oldids==ids,'表格映射不一致')
        if ids:
            count['三线表']=len(ids);edits.append({'rule':'three-line','tables':ids})
    return result,original,dict(count),changes,edits,dict(skipped),warnings

def table_borders(data):
    root=xml(data);updated=[]
    for index,t in enumerate(root.findall(W+'body/'+W+'tbl'),1):
        if any(t.find('.//'+W+x) is not None for x in ['tblPrChange','ins','del','tcPrChange','vMerge','tbl','tblPrEx']):continue
        rows=t.findall(W+'tr');tp=t.find(W+'tblPr')
        if len(rows)<2 or tp is None:continue
        if any(n.find(W+'tcPr') is None for n in t.iter(W+'tc')):continue
        def edges(parent,kind,bold):
            old=parent.find(W+kind)
            if old is not None:parent.remove(old)
            node=E.Element(W+kind)
            after=('shd','noWrap','tcMar','textDirection','tcFitText','vAlign','hideMark','tblLayout','tblCellMar','tblLook','tblCaption','tblDescription')
            position=next((i for i,n in enumerate(parent) if n.tag in [W+x for x in after]),len(parent))
            parent.insert(position,node)
            for side in ('top','left','bottom','right','insideH','insideV'):
                edge=E.SubElement(node,W+side)
                edge.set(W+'val','single' if side in bold else 'nil')
                if side in bold:edge.set(W+'sz',str(bold[side]));edge.set(W+'color','auto')
        edges(tp,'tblBorders',{'top':12,'bottom':12})
        for j,row in enumerate(rows):
            for tc in row.findall(W+'tc'):
                edges(tc.find(W+'tcPr'),'tcBorders',{'top':12,'bottom':6} if j==0 else {'bottom':12} if j==len(rows)-1 else {})
        updated.append(index)
    return E.tostring(root,encoding='UTF-8',xml_declaration=True,standalone=True),updated
