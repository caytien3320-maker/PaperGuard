"""Resolve local submission intent separately from the publisher's printed layout."""
from . import guard as G, layout as L, manuscript, journal_catalog
from lxml import etree as E
import re, unicodedata

W = G.W
COLUMNS = {1:'单栏', 2:'双栏', 0:'混合或未判定'}
def key(s):
    return re.sub(r'[\s.\-‐–]+', '', unicodedata.normalize('NFKC', str(s)).casefold())

def exact(s):
    if not s: return None
    s=re.sub(r'(?i)^\s*[ep]?issn\s*[:：]?\s*(?=\d{4}[- ]?\d{3}[\dx]\s*$)','',s)
    matches = [j for j in journal_catalog.CATALOG if key(s) in {
        key(n) for n in [j['name'], j['issn'], j.get('eissn'), *j['aliases']] if n}]
    return matches[0] if len(matches)==1 else None

def choose(typed, doc, sample, warnings):
    """Avoid partial-name matches. Manuscript and sample disagreement is visible."""
    known = {}
    def nominate(name, origin):
        if not name:return
        rec = exact(name)
        name = rec['name'] if rec else name
        known.setdefault(key(name),(name,origin,rec))
    nominate(doc.get('journal'),'原稿标记')
    if sample:
        for issn in sample.get('identifiers',{}).values():
            if exact(issn):nominate(issn,'样刊 ISSN')
        nominate(sample.get('journal'),'样刊刊名')
    if typed:
        rec = exact(typed)
        name = rec['name'] if rec else typed
        if any(k!=key(name) for k in known):
            warnings.append('文件中的期刊线索与指定值不同。本次以手填期刊为准，请核对。')
        return name,'手动指定',rec
    if len(known)==1 and not (len(doc.get('candidates',[]))>1 and not doc['journal']):
        return next(iter(known.values()))
    if len(known)>1 or len(doc.get('candidates',[]))>1:
        warnings.append('检测到相互冲突的刊名，未自动选择。请在工作台填写目标刊名或 ISSN。')
    return '', '尚未确认', None

def defaults(rules):
    line = str(round(240*rules.get('line_spacing',1.5)))
    body = float(rules.get('body_pt',12))
    latin = rules.get('font_ascii','Times New Roman')
    margin = str(round(1440*rules.get('margin_mm',25.4)/25.4))
    spec = {}
    for role in ('body','abstract','keywords','reference','caption','title','h1','h2','h3','h4'):
        heading = role.startswith('h') or role=='title'
        size = max(body,16) if role=='title' else max(body,14) if role=='h1' else body
        p = {'spacing':{'line':line,'lineRule':'auto','before':'120' if heading else '0','after':'80' if heading else '0'}}
        r = {'rFonts':{'ascii':latin,'hAnsi':latin,'eastAsia':'宋体'},'sz':{'val':str(round(2*size))}}
        if heading:
            p['keepNext']={'val':'1'}
            r['b']={'val':'1'}
        if role=='title': p['jc']={'val':'center'}
        spec[role]=[p,r]
    page = {'pgMar':{k:margin for k in ['left','right','top','bottom']}}
    return {'schema':1,'rules':spec,'page':page,'samples':{},'warnings':[],'ref_rules':{}}

def title_rules(rules):
    msgs=[]
    for k,display in [('line_spacing',' 倍行距'),('body_pt',' pt 正文'),('font_ascii',' 西文字体'),('margin_mm',' mm 页边距')]:
        if k in rules:msgs.append(str(rules[k])+display)
    if rules.get('line_numbers'):msgs.append('连续行号' if rules['line_numbers']=='continuous' else '分页面行号')
    if rules.get('page_numbers'):msgs.append('页码需核对')
    return '、'.join(msgs)

def analyze_pdf(path):
    from . import sample_pdf
    sample = sample_pdf.analyze(path)
    if not sample['columns'] and not sample['journal']:
        # Unreadable documents must not be silently treated as instructions.
        sample['inferred_refs']='unknown'
    return sample

def sample_lines(sample):
    return [f"样刊 PDF    {COLUMNS[sample['columns']]}    ·    置信度 {sample['confidence']}",
            *sample.get('evidence',[]),*sample.get('style_hints',[])]

def plan(src, template, typed, guide, read_profile, onlyrefs=False, frozen=False):
    doc=manuscript.detect(src)
    typed=(typed or '').strip()
    if len(typed)>145 or re.search(r'[\x00-\x1f<>\\/@]',typed):
        raise ValueError('请仅填写期刊全名、简称或 ISSN。')
    sample=None
    profile=None
    warnings=[]
    observations=[]
    if template:
        kind=template.suffix.lower()
        if kind=='.pdf':
            sample=analyze_pdf(template)
            if sample['columns']!=2:
                try:profile=read_profile(template)
                except (PermissionError,OSError):raise
                except Exception:pass
            if profile:
                observations.append('已识别 PDF 中的显式排版规范，未指定项保留。')
                sample=None
            else:
                observations+=sample_lines(sample)
                if not sample['columns']:
                    warnings.append('样刊正文栏数无法可靠识别，未按样刊复制版心。扫描件请补填刊名或提供文字版指南。')
                observations.append('样刊仅供识别，不照搬出版字号、栏宽、页眉或刊标。')
        elif kind in ('.docx','.json'):
            profile=read_profile(template) if kind=='.json' else L.collect(L.Paper(template))
            observations.append('使用所选本地模板的明确样式。')
        else:raise ValueError('请提供 DOCX 模板、PDF 样刊或 JSON 规则。')
    if frozen:
        if not template or template.suffix.lower()!='.json' or guide:raise ValueError('请重新选择完整的快照。')
        name,source,rec='','恢复快照',None
        observations.append('采用已保存的版式参数，未按当前期刊目录重新推断。')
    else:
        name,source,rec=choose(typed,doc,sample,warnings)
    instructions={}
    official=[]
    url=''
    if rec:
        url=rec['url']
        official.append(rec['publisher']+'    ·    '+('内置指南核对日期' if rec['verified'] else '已收录官网入口，正文待核实')+'    ·    '+rec.get('checked',''))
        official.append(rec['note'])
        if rec.get('reference_note'):official.append('参考文献    '+rec['reference_note'])
        if rec['verified']:
            if rec.get('single') is False:warnings.append('该刊要求双栏，本次仍按作者要求生成单栏。请在提交前复核。')
            instructions.update(rec.get('rules',{}))
        official.append(url)
    elif not profile and not guide:
        warnings.append('尚无可核实的官网规则。可核对期刊全名，或导入从期刊官网保存的作者指南。')
    if guide:
        from . import guide_text
        loaded=guide_text.read(guide)
        warnings+=[w.replace('已保留原稿设置','未采用该项，按其他依据或预设处理') for w in loaded['warnings']]
        if loaded['single'] is False:warnings.append('导入指南提到双栏要求。本次仍输出单栏，请核对适用稿件阶段。')
        if loaded['rules'] or loaded['single'] is not None:
            different=[k for k,v in loaded['rules'].items() if k in instructions and instructions[k]!=v]
            if different:warnings.append('导入指南与内置规则有差异。重叠项采用导入指南，请核实版本与稿件类型。')
            instructions.update(loaded['rules'])
            official.append('已解析本机选择的指南，来源和时效需作者确认。'+('指南明确单栏。' if loaded['single'] else '')+title_rules(loaded['rules']))
        else:warnings.append('导入的指南未找到可安全套用的明确要求。')
    explicit=profile is not None
    if not explicit:
        suggestions=(sample or {}).get('suggestions',{})
        if warnings and any('刊名' in msg and '冲突' in msg or '指定值不同' in msg for msg in warnings):suggestions={}
        options=dict(instructions)
        family=suggestions.get('font_ascii')
        if 'font_ascii' not in options and family in ('Times New Roman','Arial','Calibri','Cambria','Georgia'):
            options['font_ascii']=family
            observations.append('西文字体参考样刊正文，采用 '+family+'。这项设置未列为官网要求。')
        profile=defaults(options)
        if rec and rec.get('ref_rules'):
            profile['ref_rules']=dict(rec['ref_rules'])
        elif suggestions.get('reference_square') and not (rec and rec.get('reference_note')):
            profile['ref_rules']={'number_style':'square','number_space':'one','doi_style':'keep'}
            observations.append('样刊文末有连续方括号编号。启用文献整理时，仅调整已有编号的外观与空格。')
        observations.append('未明确的版式项目采用通用投稿预设。保留原稿纸张尺寸。')
        if sample and sample.get('inferred_refs')=='square' and not rec and not profile['ref_rules']:
            observations.append('样刊发现方括号序号线索。文末编号只在明确要求或手动选中后调整。')
        if not instructions and not onlyrefs:
            observations.append('通用预设    正文 12 pt，1.5 倍行距，四边 25.4 mm。')
    elif instructions:
        patch=defaults(instructions)
        for role,pair in patch['rules'].items():
            p,r=profile['rules'].setdefault(role,[{},{}])
            if 'line_spacing' in instructions:p.setdefault('spacing',{}).update(line=pair[0]['spacing']['line'],lineRule='auto')
            if 'body_pt' in instructions and role=='body':r['sz']=pair[1]['sz']
            if 'font_ascii' in instructions:
                fam=instructions['font_ascii']
                r.setdefault('rFonts',{}).update(ascii=fam,hAnsi=fam)
        if 'margin_mm' in instructions:profile['page'].setdefault('pgMar',{}).update(patch['page']['pgMar'])
    if explicit and instructions:
        for k in profile['rules']:profile['samples'].setdefault(k,0)
    if instructions:
        observations.append('已识别投稿要求    '+title_rules(instructions))
    if instructions.get('page_numbers') and not onlyrefs:
        warnings.append('指南要求页码。已保护原有页眉页脚及页码域，未插入新域，请核对页码。')
    if profile['page'].pop('cols',{}).get('num','1')!='1' and not onlyrefs:
        observations.append('已排除模板分栏设置。')
    if not onlyrefs and instructions.get('line_numbers') in ('continuous','restart'):
        profile['page']['lnNumType']={'countBy':'1','restart':'continuous' if instructions['line_numbers']=='continuous' else 'newPage'}
    if not explicit:
        profile['samples']={k:0 for k in profile['rules']}
    if onlyrefs:
        profile['page']={}
        profile['rules']={k:v for k,v in profile['rules'].items() if k in ('reference','references_head')}
    choices=[]
    for n in [*doc.get('candidates',[]),*(sample or {}).get('candidates',[])]:
        if n and n!=name and n not in choices:choices.append(n)
    if typed and not rec:
        for x in journal_catalog.find(typed)[:4]:
            if x['name'] not in choices:choices.append(x['name'])
    summary=[f"作者原稿    {COLUMNS[doc['columns']]}    ·    {'仅处理参考文献，保留原稿栏数' if onlyrefs else '投稿副本    单栏'}",
             '目标期刊    '+(name or '未指定')+'    ·    '+source]
    if frozen:choices=[]
    if choices and not typed:summary+=['待核实候选    '+'  /  '.join(choices[:4])]
    summary+=official
    summary+=observations
    details={'journal':name,'origin':source,'official':url,'confirmed':bool(rec and rec['verified']),
        'catalog_id':journal_catalog.CATALOG.index(rec) if rec else -1,'source_columns':doc['columns'],'sample_columns':(sample or {}).get('columns'),
        'output_columns':None if onlyrefs else 1,'guide_rules':instructions,'notes':summary}
    profile['warnings']+=warnings
    return profile,details,choices[:5]

def summary(profile):
    return [x.replace('  /  0 段    ','    ') for x in L.summary(profile)]

def sections(root):
    changes={W+'sectPrChange',W+'pPrChange',W+'del',W+'moveFrom'}
    return [s for s in root.iter(W+'sectPr') if not any(n.tag in changes for n in s.iterancestors())]

def enforce(raw, lines):
    """Replay only the authorised changes on an independent copy of the original XML."""
    root=G.xml(raw)
    edits=[]
    for i,sect in enumerate(sections(root),1):
        cols=sect.findall(W+'cols')
        if len(cols)>1:raise ValueError('同一节含多组栏设置，请先修复文档。')
        c=L.place(sect,'sectPr','cols')
        if (c.text or '').strip() or any(ch.tag!=W+'col' or len(ch) or (ch.text or '').strip() or (ch.tail or '').strip() for ch in c):
            raise ValueError('分栏设置中含未知内容，无法安全处理。')
        if len(c) or c.get(W+'num','1')!='1' or c.get(W+'equalWidth') in ('0','false','off'):
            edits.append({'rule':'one-column','section':i,'before':c.get(W+'num') or len(c),'after':1})
        for child in list(c):c.remove(child)
        c.set(W+'num','1')
        c.set(W+'equalWidth','1')
        c.attrib.pop(W+'sep',None)
        if lines:
            node=L.place(sect,'sectPr','lnNumType')
            if len(node) or (node.text or '').strip():raise ValueError('不支持的行号结构。')
            if node.get(W+'countBy')!='1' or node.get(W+'restart')!=lines['restart']:
                edits.append({'rule':'line-numbers','section':i,'after':lines['restart']})
            node.set(W+'countBy','1')
            node.set(W+'restart',lines['restart'])
    return E.tostring(root,encoding='UTF-8',xml_declaration=True,standalone=True),edits

def check(raw):
    root=G.xml(raw)
    current=sections(root)
    for sect in current:
        cols=sect.findall(W+'cols')
        if len(cols)!=1 or len(cols[0]) or cols[0].get(W+'num')!='1' or cols[0].get(W+'equalWidth')!='1':
            raise ValueError('复读发现未按单栏设置的节。')
    return {'columns':1,'explicit_sections':len(current),
            'breaks':sum(b.get(W+'type')=='column' for b in root.iter(W+'br'))}

def apply(paper,profile,refs,*,one=True,**opts):
    copied={**profile,'page':dict(profile['page'])}
    lines=copied['page'].pop('lnNumType',None)
    if lines and lines not in ({'countBy':'1','restart':'continuous'},{'countBy':'1','restart':'newPage'}):
        raise ValueError('行号参数不支持。')
    result,expected,count,changes,edits,ignored,warnings=L.apply(paper,copied,refs,**opts)
    if one:
        warnings=[w.replace('多节原稿保留各节尺寸与栏数，只同步公共页边距。','多节稿件各节统一为单栏，保留原有页面尺寸。') for w in warnings]
        result[G.DOC],added=enforce(result[G.DOC],lines)
        expected,baseline=enforce(expected,lines)
        if added!=baseline:raise ValueError('原稿与副本的节设置不一致。')
        edits+=added
        for item in added:
            key='单栏转换' if item['rule']=='one-column' else '行号'
            count[key]=count.get(key,0)+1
    return result,expected,count,changes,edits,ignored,warnings
