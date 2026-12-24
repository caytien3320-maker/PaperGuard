"""本地文件边界、受控输入和原文校验。检测到未知变更时阻止发布。"""
import re,sys,os,json,io,ctypes,zipfile,hashlib
from pathlib import Path
from lxml import etree as E
from collections import Counter
W='{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
M='{http://schemas.openxmlformats.org/officeDocument/2006/math}'
DOC='word/document.xml'

def offline():
    def audit(event,args):
        if event.startswith(('socket.','subprocess.','os.spawn','os.exec','os.system','os.startfile','webbrowser.')):
            raise PermissionError('S0 已阻止外部连接或进程')
    sys.addaudithook(audit)

def local(raw,exists=True):
    if not raw: raise ValueError('需要选择本地文件或目录。')
    s=os.fspath(raw)
    if s.startswith(('\\\\','//')) or '://' in s or ':' in os.path.splitdrive(s)[1]:
        raise ValueError('仅允许本地路径。')
    p=Path(os.path.abspath(s))
    if os.name=='nt':
        if ctypes.windll.kernel32.GetDriveTypeW(p.anchor) not in (2,3,6):
            raise ValueError('请使用本地磁盘。')
        for a in [*reversed(p.parents),p]:
            if re.search(r'(?i)^(OneDrive|Dropbox|iCloudDrive|Google Drive|百度网盘同步空间)(?:$| - )',a.name):
                raise ValueError('请将材料移到非同步目录。')
            if a.name.rstrip(' .')!=a.name:raise ValueError('不接受尾部句点或空格。')
            if a.exists() and a.lstat().st_file_attributes & 0x400:
                raise ValueError('请使用非链接目录和本地实体文件。')
        for k in ['OneDrive','OneDriveConsumer','OneDriveCommercial']:
            if os.getenv(k) and p.is_relative_to(Path(os.getenv(k))):raise ValueError('不可使用云同步目录。')
    if any(a.is_symlink() for a in [p,*p.parents]):raise ValueError('不接受链接路径。')
    if exists and not p.exists():raise ValueError('找不到所选文件或目录。')
    return p

def digest(data):
    return hashlib.sha256(data).hexdigest()

def fingerprint(path):
    with open(path,'rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def xml(data):
    el=E.fromstring(data,parser=E.XMLParser(resolve_entities=False,no_network=True,load_dtd=False))
    if el.getroottree().docinfo.doctype:raise ValueError('不接受带 DTD 的文档')
    return el

def package(src):
    with zipfile.ZipFile(src) as z:
        items=z.infolist()
        if len(items)>12000 or sum(f.file_size for f in items)>512*1024**2:
            raise ValueError('解压超过 512 MiB 或部件过多，请先分章。')
        data={}
        seen=set()
        for f in items:
            name=f.filename
            if name.casefold() in seen or name.startswith(('/','\\')) or '\\' in name or '..' in name.split('/') or ':' in name or f.flag_bits&1:
                raise ValueError('存在异常归档路径、重复部件或加密项。')
            seen.add(name.casefold())
            if re.search('vbaproject|_xmlsignatures|activex|vbaData',name,re.I):raise ValueError('请提供未签名、无宏、无活动控件的独立副本。')
            buf=z.read(f)
            if name=='[Content_Types].xml' and re.search(b'macroEnabled|vbaProject',buf,re.I):raise ValueError('不接收含宏文件。')
            if name.endswith('.rels'):
                for rel in xml(buf):
                    if rel.get('TargetMode')=='External' and not rel.get('Type','').endswith('/hyperlink'):
                        raise ValueError('有外部模板、外链图片等活动资源，需先在本地将其解除。')
            if name.startswith('word/') and name.endswith('.xml'):
                x=xml(buf)
                if re.search(r'\b(?:DDEAUTO|DDE|INCLUDETEXT|INCLUDEPICTURE|DATABASE|LINK)\s', ''.join(i.text or '' for i in x.iter(W+'instrText'))+' '+' '.join(i.get(W+'instr','') for i in x.iter(W+'fldSimple')),re.I):raise ValueError('文档含可能加载外部数据的域。')
            data[name]=buf
    if {DOC,'word/styles.xml','[Content_Types].xml'}-data.keys():raise ValueError('需要标准 DOCX 文件。')
    return data

def archive(pkg,path):
    with zipfile.ZipFile(path,'x',zipfile.ZIP_DEFLATED,compresslevel=4) as z:
        for k,v in pkg.items():z.writestr(k,v)

def parts(pkg):
    return sorted(n for n in pkg if re.fullmatch(r'word/(document|header\d*|footer\d*|footnotes|endnotes)\.xml',n))

def census(root):
    tags={'段落':W+'p','表格':W+'tbl','单元格':W+'tc','原生公式':M+'oMath','书签':W+'bookmarkStart','动态域':W+'fldChar','简单域':W+'fldSimple','图形':W+'drawing','嵌入对象':W+'object','链接':W+'hyperlink','插入修订':W+'ins','删除修订':W+'del','脚注引用':W+'footnoteReference','批注引用':W+'commentReference'}
    counts=Counter(el.tag for el in root.iter())
    return {k:counts[v] for k,v in tags.items()}

def mask(root):
    # Ignore only explicit, author-approved layout nodes. Never erase a subtree containing text.
    ok={'pPr':('jc','spacing','ind','keepNext','keepLines','widowControl','contextualSpacing','snapToGrid'),
        'rPr':('rFonts','sz','szCs','b','bCs','i','iCs','color'),
        'sectPr':('pgSz','pgMar','cols')}
    for kind,tags in ok.items():
        for q in list(root.iter(W+kind)):
            par=q.getparent()
            if par is None or (kind=='pPr' and par.tag!=W+'p') or (kind=='rPr' and par.tag!=W+'r'):continue
            for el in list(q):
                if el.tag in [W+t for t in tags] and not len(el) and not el.text:q.remove(el)
            if not len(q) and not q.attrib and not q.text and kind!='sectPr':par.remove(q)
    return E.tostring(root,method='c14n')

def obj_checks(a,b):
    diffs=[]
    for tag,label in [(W+'tc','表格单元格'),(M+'oMath','公式'),(W+'fldChar','动态域'),(W+'instrText','域代码'),(W+'bookmarkStart','书签'),(W+'drawing','图片'),(W+'object','嵌入对象'),(W+'p','段落')]:
        left=list(a.iter(tag));right=list(b.iter(tag))
        if len(left)!=len(right):diffs.append(label+'数量改变')
        for i,(x,y) in enumerate(zip(left,right),1):
            if E.tostring(x,method='c14n')!=E.tostring(y,method='c14n'):
                diffs.append(f'{label} {i} 发生变化')
                if len(diffs)>=10:return diffs
    return diffs

def compare(before,after,refxml=None,expected=None):
    # An independent replay of L1 and a second exact output check guard against forged exemptions.
    diffs=[];before_counts=Counter();after_counts=Counter()
    for k in sorted(set(before)|set(after)):
        if k not in before or k not in after:
            diffs.append('部件缺失或增加 '+k);continue
        if k not in parts(before):
            if before[k]!=after[k]:diffs.append('非排版资源变化 '+k)
            continue
        a=xml(refxml if k==DOC and refxml is not None else before[k]);b=xml(after[k])
        before_counts.update(census(a));after_counts.update(census(b))
        if mask(a)!=mask(b):
            findings=obj_checks(a,b)
            diffs.extend(k+' '+s for s in (findings or ['结构或非授权内容改变']))
    if expected is not None:
        for k in expected:
            if expected[k]!=after.get(k):diffs.append('写出结果与授权变更不一致 '+k)
    return {'ok':not diffs,'issues':diffs[:80],'before':dict(before_counts),'after':dict(after_counts),'parts':len(before)}
