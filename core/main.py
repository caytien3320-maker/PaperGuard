"""PaperGuard offline CLI and native desktop bridge. Paths enter the desktop process locally."""
import argparse,io,os,re,json,sys,threading,time,traceback,uuid,zipfile
from datetime import datetime
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import guard as G
if __name__=='__main__':G.offline()
from core import layout as L,references,figures,review,submission as S
DOC=G.DOC
W=G.W
class StopJob(Exception):pass

def dump(path,obj):
    with path.open('x',encoding='utf-8') as f:json.dump(obj,f,ensure_ascii=False,indent=2,default=str)

def lines_preview(p):
    out=[]
    for n,par,i,sid,role,protected in p.rows():
        if n!=DOC:continue
        content=L.string(par).strip()
        if not content:
            if par.find('.//'+W+'drawing') is not None:content='〔保留原始图件〕'
            elif par.find('.//'+G.M+'oMath') is not None:content='〔原生公式〕'
            else:continue
        if len(out)>=400:
            out.append({'text':'仅显示前 400 段。','label':'…'});break
        run=par.find(W+'r')
        rd=p.inherited(sid,'rPr')
        if run is not None:L.merge(rd,L.props(run.find(W+'rPr'),'rPr'))
        pd=L.merge(p.inherited(sid,'pPr'),L.props(par.find(W+'pPr'),'pPr'))
        try:sz=float(rd['sz']['val'])/2
        except Exception:sz=11
        if not 5<=sz<=60:sz=11
        font=rd.get('rFonts',{}).get('eastAsia','')
        out.append({'id':i,'text':content[:1600],'label':L.LABELS.get(role,role),'role':role,'font':font,'size':sz,'center':pd.get('jc',{}).get('val')=='center','bold':role in ('title','h1','h2','h3','abstract_head','references_head')})
    return out

def report_lines(d):
    yield d['summary']
    yield 'S0 本地处理   /   '+d['time']+'   /   '+d['id']
    yield '文件指纹及操作范围详见同目录核验记录。'
    if d.get('submission'):
        yield '#投稿版式与依据'
        yield from d['submission']['notes']
    if d.get('count'):
        yield '#版式变化'
        yield '    '.join(k+' '+str(n) for k,n in d['count'].items())
    if d.get('validation'):
        v=d['validation']
        yield '#原件与对象'
        yield '原件复核通过。白名单外的文档结构、字符和资源未检出变化。'
        yield '    '.join(k+' '+str(n) for k,n in v['after'].items() if n)
    for k,header in [('rules','模板规则'),('actions','执行记录'),('issues','建议与待核实事项'),('limits','检查范围和限制')]:
        if d.get(k):
            yield '#'+header
            for item in d[k]:yield str(item).replace('\n','  ')
    if d.get('changes'):
        yield '#文献变更明细'
        for c in d['changes']:yield '正文第 '+str(c['paragraph'])+' 段    '+c['before']+'  →  '+c['after']

def report_pdf(d,out):
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfbase import pdfmetrics
    from reportlab.lib.colors import HexColor
    from reportlab.lib.utils import simpleSplit
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.textsplit import wordSplit
    font=Path(os.getenv('WINDIR','C:/Windows'))/'Fonts'
    for name,file in [('Main','msyh.ttc'),('Bold','msyhbd.ttc')]:
        pdfmetrics.registerFont(TTFont(name,str(font/file),subfontIndex=0))
    with (out/'核验报告.pdf').open('xb') as f:
        c=Canvas(f,pagesize=A4)
        c.setTitle('PaperGuard 本地核验报告')
        c.setAuthor('PaperGuard')
        def start():
            c.setFillColor(HexColor('#302e2b'));c.setFont('Bold',16)
            c.drawString(44,793,'PaperGuard    本地核验报告')
            c.setFont('Main',9);c.setFillColor(HexColor('#74695f'));c.drawRightString(550,794,'私人文件    /    '+str(c.getPageNumber()))
            c.setStrokeColor(HexColor('#d8d4cf'));c.line(44,778,550,778)
            c.drawString(44,33,'仅限本地审阅。未经验证的环节请另行复核。')
            return 750
        y=start()
        for line in report_lines(d):
            title=line.startswith('#')
            size=12 if title else 10.4;face='Bold' if title else 'Main'
            if title:y-=10
            for _,row in wordSplit(line.lstrip('#'),[503],face,size):
                if y<(98 if title else 64):c.showPage();y=start()
                c.setFillColor(HexColor('#2D675E' if title else '#373532'));c.setFont(face,size)
                c.drawString(44,y,row);y-=20 if title else 17
            y-=4
        c.save()

def checks_xlsx(d,out):
    import xlsxwriter
    cfg={'strings_to_formulas':False,'strings_to_urls':False,'in_memory':True}
    with (out/'专项检查.xlsx').open('xb') as fh,xlsxwriter.Workbook(fh,cfg) as book:
        head=book.add_format({'bold':True,'bg_color':'#394c49','font_color':'white','valign':'vcenter'})
        wrap=book.add_format({'text_wrap':True,'valign':'vcenter','font_name':'Microsoft YaHei','font_size':10})
        for name,titles,rows,widths in [
          ('问题清单',['序号','问题与建议'],[(i,v) for i,v in enumerate(d['issues'],1)],[9,105]),
          ('文献调整',['位置','原始','调整后'],[(x['paragraph'],x['before'],x['after']) for x in d.get('changes',[])],[10,56,56]),
          ('图件检查',['序号','图件','横向 DPI','纵向 DPI'],[(i,x['label'],x.get('dpi_x'),x.get('dpi_y')) for i,x in enumerate(d.get('images',[]),1)],[9,75,16,16])]:
            ws=book.add_worksheet(name);ws.freeze_panes(1,0);ws.write_row(0,0,titles,head);ws.set_row(0,25)
            for j,width in enumerate(widths):ws.set_column(j,j,width)
            for i,row in enumerate(rows,1):ws.write_row(i,0,row,wrap);ws.set_row(i,48)

def verify_candidate(path,pkg,replayed,expected):
    return G.compare(pkg,G.package(path),replayed,expected)

def task_dir(root):
    d=G.local(root,False)
    d.mkdir(exist_ok=True,parents=True)
    job=d/('PG-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6])
    job.mkdir(mode=0o700)
    return job

def process(req,signal=lambda m:None):
    signal('读取本地材料')
    if req.get('privacy','S0')!='S0':raise ValueError('此离线执行入口仅接受 S0。')
    src=G.local(req['input']);ext=src.suffix.lower()
    action=req.get('action','format')
    if not src.is_file():raise ValueError('请选择文件。')
    if action=='journal':
        template=G.local(req['template']) if req.get('template') else None
        guide=G.local(req['guide']) if req.get('guide') else None
        if ext!='.docx':raise ValueError('请选择作者的 DOCX 原稿。')
        signal('识别刊名、样刊版型和投稿要求')
        profile,plan,choices=S.plan(src,template,req.get('journal'),guide,read_profile,req.get('onlyrefs'))
        if req.get('body_pt'):
            profile['rules'].setdefault('body',[{},{}])[1]['sz']={'val':str(round(float(req['body_pt'])*2))}
        return {'ok':True,'summary':plan['journal'] or '单栏投稿方案','journal':plan['journal'],
                'official':plan['official'],'catalog_id':plan['catalog_id'],'choices':choices,'submission':plan,
                'lines':[*plan['notes'],*profile['warnings'],'#拟采用的规则',*S.summary(profile)]}
    if action=='inspect':
        if ext=='.pdf':
            sample=S.analyze_pdf(src)
            if sample['columns']!=2:
                try:
                    profile=read_profile(src)
                    return {'ok':True,'summary':'PDF 排版规范','lines':L.summary(profile)+profile['warnings']}
                except ValueError:pass
            return {'ok':True,'summary':'期刊样刊分析','lines':S.sample_lines(sample)+['刊名    '+(sample['journal'] or '待确认'),'请在工作台选择原稿匹配投稿规则。']}
        if ext=='.json':
            profile=read_profile(src);return {'ok':True,'summary':'本地规则方案','lines':L.summary(profile)+profile['warnings']}
        p=L.Paper(src);prof=L.collect(p)
        return {'ok':True,'summary':'已识别模板的可用规则','lines':L.summary(prof)+prof['warnings'],'preview':lines_preview(p)}
    if action=='preview':
        return {'ok':True,'summary':'内容预览','preview':lines_preview(L.Paper(src))}
    if action not in ['format','check','compare','figures','export','profile','resume']:raise ValueError('未知操作。')
    if req.get('privacy','S0')!='S0':raise ValueError('此离线执行入口仅接受 S0。')
    if action=='resume':
        snap=json.loads(src.read_text('utf-8'))
        if snap.get('version')!=1:raise ValueError('不兼容的恢复记录。')
        copy=G.local(src.parent/'原稿快照.docx')
        if G.fingerprint(copy)!=snap['fingerprint']:raise ValueError('原稿快照校验失败，无法恢复。')
        prof=G.local(src.parent/'模板规则.json')
        if G.fingerprint(prof)!=snap['rules_fp']:raise ValueError('规则快照发生改变，无法恢复。')
        if snap.get('restricted'):raise ValueError('特殊范围任务需要重新选择原件及排版区域。')
        for key in (['original','template'] if snap['template_fp'] else ['original']):
            if key not in req or not req[key]:raise ValueError('恢复需在原稿与原模板均可复核的情况下继续。')
            if G.fingerprint(G.local(req[key]))!=snap[key+'_fp']:raise ValueError('所选原稿或原模板指纹不符，已拒绝恢复。')
        return process({'input':str(copy),'template':str(prof),'action':'format','out':req['out'],'refs':False,'checks':[],'frozen':True},signal)
    before=G.fingerprint(src)
    profile=None;template=None;paper=None;guide=None
    if ext=='.docx':paper=L.Paper(src)
    if action in ['format','profile','compare'] and paper is None and not (action=='profile' and ext=='.pdf'):raise ValueError('此功能需要可编辑 DOCX。PDF 可选只读检查。')
    job=task_dir(req['out'])
    d={'summary':'已完成本地检查','time':datetime.now().isoformat(timespec='seconds'),'id':job.name,'source_fp':before,'action':action,
       'privacy':'S0','issues':[],'actions':[],'limits':['核心进程阻止 Python 联网和外部命令。未对操作系统、其他程序或网络流量进行全面监测。'],
       'status':'待核实','changes':[]}
    target=src
    candidate=None
    if ext=='.pdf' and action=='check' and 'references' in req.get('checks',[]):
        d['limits'].append('PDF 引用域及文献条目身份未验证，请选用 DOCX。')
    if action=='profile':
        profile=read_profile(src) if ext=='.pdf' else L.collect(paper);dump(job/'模板规则.json',profile)
        d['rules']=L.summary(profile);d['issues']+=profile['warnings'];d['summary']='已另存仅含格式参数的模板规则'
    if action=='compare':
        other=G.local(req.get('template'))
        if other.suffix.lower()!='.docx':raise ValueError('请选择第二篇 DOCX。')
        v=G.compare(paper.pkg,G.package(other));d['comparison']=v
        d['summary']='未检出白名单外变化' if v['ok'] else '发现内容、结构或资源差异'
        d['issues']+=v['issues']
        d['limits'].append('此比较忽略基础版式属性。未映射的样式部件、元数据与授权文献展示变化也会列为差异。')
    if action=='format':
        signal('识别作者原稿、期刊样刊和投稿规则')
        one=not req.get('onlyrefs')
        if not one:req={**req,'three':False,'body_pt':None}
        template=G.local(req['template']) if req.get('template') else None
        if template and template.samefile(src):raise ValueError('原稿和模板应分别选取。')
        tf=G.fingerprint(template) if template else None
        guide=G.local(req['guide']) if req.get('guide') else None
        gf=G.fingerprint(guide) if guide else None
        profile,plan,_=S.plan(src,template,req.get('journal'),guide,read_profile,not one,bool(req.get('frozen')))
        d['submission']=plan
        d['template_fp']=tf
        if guide:d['guide_fp']=gf
        if req.get('square'):profile['ref_rules']={'number_style':'square','number_space':'one','doi_style':'keep'}
        if req.get('body_pt'):
            size=float(req['body_pt'])
            if not 7<=size<=22:raise ValueError('字号限 7–22 磅。')
            profile['rules'].setdefault('body',[{},{}])[1]['sz']={'val':str(round(size*2))}
        d['rules']=S.summary(profile);d['profile']=profile
        d['authorization']={'L1':bool(req.get('refs',True)),'tables':bool(req.get('three')),'square':bool(req.get('square'))}
        if req.get('snapshot'):
            with (job/'原稿快照.docx').open('xb') as f:f.write(src.read_bytes())
            dump(job/'模板规则.json',profile)
            dump(job/'恢复.json',{'version':1,'fingerprint':before,'rules_fp':G.fingerprint(job/'模板规则.json'),'original_fp':before,'template_fp':tf,'restricted':bool(req.get('onlyrefs') or req.get('roles') or req.get('skip'))})
        signal('在副本套用版式')
        if req.get('onlyrefs'):
            profile['rules']={k:v for k,v in profile['rules'].items() if k in ['reference','references_head']};profile['page']={}
        skipped=req.get('skip',[])
        if not req.get('refs',True):skipped=[*skipped,'reference']
        result,expected,stats,changes,edits,ignored,warnings=S.apply(paper,profile,req.get('refs',True),one=one,mapping=req.get('roles'),skip=skipped,three=bool(req.get('three')))
        d.update(count=stats,changes=changes,edits=edits,skipped=ignored)
        d['issues']+=warnings
        d['actions']+=['保留原样    '+k+'  '+str(n)+' 处' for k,n in ignored.items()]
        if not stats:d['issues'].append('未发现可直接套用的差异，请核对模板样式和段落类型。')
        signal('重新读取副本，逐对象核验')
        for attempt in range(1,4):
            candidate=job/('待核验-'+str(attempt)+'.bin')
            G.archive(result,candidate)
            try:
                v=verify_candidate(candidate,paper.pkg,expected,result)
                if one and v['ok']:v['layout']=S.check(G.package(candidate)[DOC])
            except Exception:v={'ok':False,'issues':['无法复读写出的候选稿']}
            if v['ok']:break
            candidate.rename(job/('隔离-禁止使用-'+str(attempt)+'.bin'))
            d['issues']+=v['issues'];d['actions'].append('隔离异常候选稿，第 '+str(attempt)+' 轮。回到只读原件。')
            if attempt==3:
                d['summary']='核验失败，回退到原始文件';d['status']='阻断'
                dump(job/'未通过.json',d)
                return {'ok':False,'summary':d['summary'],'lines':d['issues'],'folder':str(job)}
            # Retry from a clean original, with less invasive operations.
            result,expected,stats,changes,edits,ignored,warnings=S.apply(L.Paper(src),profile,False,one=one,skip=[*skipped,'reference','table_cell']+(['page'] if attempt==2 else []))
            d.update(count=stats,changes=changes,edits=edits,skipped=ignored)
        d['validation']=v
        if one:
            layout=v['layout']
            d['actions'].append('输出已复读    单栏    ·    '+str(layout['explicit_sections'])+' 个显式分节，未设置分节时采用默认单栏。')
            if layout['breaks']:d['issues'].append('原稿含手动分栏符，已保留。请核对分页与留白。')
        d['summary']='已生成单栏投稿副本，内容结构核对通过' if one else '文献整理完成，保留原稿栏数'
        d['limits'].append('视觉分页、真实字体、目录页码刷新和第三方对象动态可编辑性未验证。复核前请勿作为定稿提交。')
        d['output_fp']=G.fingerprint(candidate)
        target=candidate
    signal('执行所选专项检查')
    checks=list(req.get('checks',[]))
    if 'references' in checks and paper is not None:
        ref=references.analyze(G.package(target)[DOC])
        d['references']=ref;d['issues']+=ref['issues']
        d['actions'].append('参考文献   识别 '+str(len(ref['entries']))+' 条。只做本地检查。')
    if 'figures' in checks or action in ['figures','export']:
        if ext=='.pdf':d['issues'].append('PDF 内图件 DPI 未验证。')
        else:
            width=None if ext=='.docx' else (req.get('width_mm') or None)
            dpi=int(req.get('dpi',300))
            if not 20<=dpi<=2400:raise ValueError('请选择 20–2400 DPI。')
            info=figures.inspect(src,dpi,width_mm=width)
            d['actions']+=[info['summary']];d['images']=info['images']
            d['actions']+=[x['label'] for x in info['images']];d['issues']+=info['issues']
            if action=='export':
                dest=job/'图件';dest.mkdir()
                saved=figures.export(target,dest,dpi=dpi,resample=bool(req.get('resample')),width_mm=width)
                d['actions'].append(saved['summary']);d['issues']+=saved['issues']
                d['summary']=saved['summary']
    modules=[x for x in checks if x not in ['figures','references']]
    if modules and ext in ['.docx','.pdf']:
        rv=review.run(src,modules)
        d['review']=rv;d['actions'].append('正文规则检查对象为原稿。');d['actions'].append(rv['summary']);d['issues']+=rv['issues'];d['limits'].append(str(rv['coverage']))
    if action=='check' and not d['actions']:raise ValueError('请至少选择一个与材料匹配的检查项目。')
    signal('核对指纹，写入本地报告')
    if before!=G.fingerprint(src) or (template and G.fingerprint(template)!=tf) or (guide and G.fingerprint(guide)!=gf):
        raise ValueError('输入在处理期间发生变化，禁止使用候选稿。')
    if candidate:
        if G.fingerprint(candidate)!=d['output_fp']:raise ValueError('候选稿在核验后发生变化。')
        target=job/'排版副本-请复核.docx'
        if target.exists():raise ValueError('输出位置冲突。')
        candidate.rename(target)
    d['status']='结构通过，视觉待复核' if candidate else '检查完成，查看明细'
    if req.get('excel'):
        try:checks_xlsx(d,job)
        except Exception:d['limits'].append('未能创建专项工作簿。')
    try:report_pdf(d,job)
    except Exception:d['limits'].append('未能生成 PDF 报告，请查看文本报告。')
    with (job/'核验报告.txt').open('x',encoding='utf-8-sig') as f:f.write('\n\n'.join(report_lines(d)))
    dump(job/'核验记录.json',d)
    return {'ok':True,'summary':d['summary'],'folder':str(job),'result':str(target) if candidate else '',
            'catalog_id':d.get('submission',{}).get('catalog_id',-1),'submission':d.get('submission',{}),
            'journal':d.get('submission',{}).get('journal',''),'official':d.get('submission',{}).get('official',''),
            'lines':list(report_lines(d))[:350],'issues':len(d['issues']),'count':sum(d.get('count',{}).values())}

def read_profile(path):
    if path.suffix.lower()=='.pdf':
        from core import pdfprofile
        return pdfprofile.read(path)
    if path.stat().st_size>1000000:raise ValueError('规则文件过大')
    p=json.loads(path.read_text('utf-8-sig'))
    if p.get('schema')!=1:raise ValueError('规则文件版本不兼容。')
    if set(p)-{'rules','ref_rules','page','samples','schema','warnings'}:raise ValueError('格式方案含未支持项目。')
    if set(p['rules'])-L.ROLES:raise ValueError('存在未知的样式类型。')
    return p

def main():
    p=argparse.ArgumentParser(description='PaperGuard · 个人离线排版。命令行仅在本机终端使用，注意命令行历史会保留本地路径。')
    p.add_argument('action',choices=['format','journal','inspect','preview','check','compare','figures','export','profile','resume','bridge'])
    p.add_argument('input',nargs='?');p.add_argument('--original');p.add_argument('--template');p.add_argument('--out',default='PaperGuard-results')
    p.add_argument('--journal');p.add_argument('--guide')
    p.add_argument('--checks',default='headings,captions,links,references,figures')
    p.add_argument('--dpi',type=int,default=300);p.add_argument('--width-mm',type=float)
    p.add_argument('--body-pt',type=float)
    for flag in ['three','square','snapshot','resample','excel','onlyrefs']:p.add_argument('--'+flag,action='store_true')
    p.add_argument('--no-refs',dest='refs',action='store_false')
    a=p.parse_args()
    def emit(data):print(json.dumps(data,ensure_ascii=False,default=str),flush=True)
    def signal(label):pass
    try:
        if a.action=='bridge':
            req=json.loads(sys.stdin.readline())
            def signal(label):
                emit({'stage':label})
                if sys.stdin.readline().strip()!='run':raise StopJob()
        else:
            req=vars(a);req['checks']=[c for c in a.checks.split(',') if c]
            if a.action in ('figures','export','profile','compare'):req['checks']=[]
        ans=process(req,signal)
    except StopJob:ans={'ok':False,'summary':'已取消。原件未改动，已写入的中间件请在目标目录核查。'}
    except (ValueError,FileNotFoundError,PermissionError,zipfile.BadZipFile) as exc:
        msg='无法访问指定位置。' if isinstance(exc,OSError) else str(exc)[:210]
        ans={'ok':False,'summary':msg}
    except Exception as exc:
        if os.getenv('PG_SYNTHETIC_DEBUG')=='1':traceback.print_exc()
        ans={'ok':False,'summary':'请检查文件类型、依赖和权限。('+type(exc).__name__+')'}
    emit(ans)
    return 0 if ans['ok'] else 2
if __name__=='__main__':sys.exit(main())
