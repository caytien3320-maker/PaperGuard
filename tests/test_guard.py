"""Functional regression suite on synthetic fixtures only."""
import sys,unittest,io,zipfile,tempfile
from pathlib import Path
from lxml import etree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import guard as G, layout as L
from docx import Document
EX=Path(__file__).resolve().parents[1]/'examples'
paper=EX/'合成论文.docx'; template=EX/'示例模板.docx'
W=G.W
def corrupt(pkg,kind):
    d=pkg.copy()
    x=G.xml(d[G.DOC])
    if kind=='image':
        n=next(k for k in d if k.startswith('word/media/'));d[n]=b'DAMAGED'
    elif kind in ('350 K','0.500'):
        el=next(el for el in x.iter(W+'t') if kind in (el.text or '') and (kind=='350 K' or list(el.iterancestors(W+'tc'))))
        el.text=el.text.replace(kind,'530 K' if kind=='350 K' else '0.5')
    elif kind=='field':
        d['word/footer1.xml']=d['word/footer1.xml'].replace(b' PAGE ',b' NUMPAGES ')
    else:
        el=next(x.iter(G.M+'oMath' if kind=='math' else W+'bookmarkStart'))
        el.getparent().remove(el)
    d[G.DOC]=ET.tostring(x)
    return d

class Safety(unittest.TestCase):
    def setUp(self):
        self.p=L.Paper(paper)
        self.profile=L.collect(L.Paper(template))
        self.after,self.ref,self.count,self.ch,self.edits,_,_=L.apply(self.p,self.profile,True,three=True)
    def test_T01_T02_T03_T04(self):
        a=G.fingerprint(paper)
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'copy.docx'
            G.archive(self.after,out)
            with self.assertRaises(FileExistsError):G.archive(self.after,out)
            obj=Document(out)
            self.assertNotIn('不可复制',''.join(p.text for p in obj.paragraphs))
            self.assertAlmostEqual(obj.sections[0].left_margin.mm,24,places=1)
            self.assertEqual(obj.paragraphs[0].runs[0].font.size.pt,20)
            self.assertTrue(any(r.italic for p in obj.paragraphs for r in p.runs))
            self.assertTrue(any(r.font.subscript for p in obj.paragraphs for r in p.runs))
            self.assertTrue(G.compare(self.p.pkg,G.package(out),self.ref,self.after)['ok'])
        self.assertEqual(a,G.fingerprint(paper))
    def test_T05_T24_six_corruptions(self):
        for kind in ['350 K','0.500','field','math','image','bookmark']:
            with self.subTest(kind=kind):
                self.assertFalse(G.compare(self.p.pkg,corrupt(self.after,kind),self.ref)['ok'])
    def test_T06_T07_T11(self):
        report=G.compare(self.p.pkg,self.after,self.ref)
        self.assertEqual(report['before'],report['after'])
        self.assertEqual(self.count['三线表'],1)
        self.assertEqual(len(self.ch),2)
        self.assertEqual(report['after']['原生公式'],1)
        self.assertIn(b'0.500',self.after[G.DOC])
    def test_T12(self):
        self.assertIn('1 级标题',self.count)
        self.assertIn('2 级标题',self.count)
        self.assertEqual(self.count['正文'],1)
    def test_private_paths(self):
        for s in ['//srv/docx','https://server','\\\\server\\share','C:\\OneDrive\\paper.docx']:
            with self.assertRaises(ValueError):G.local(s,False)
    def test_block_active(self):
        for tag in ['../oops','word/vbaProject.bin','word/activeX/active.xml']:
            raw=io.BytesIO()
            with zipfile.ZipFile(raw,'w') as z:z.writestr(tag,b'no')
            with self.assertRaises(ValueError):G.package(raw)
if __name__=='__main__':unittest.main(verbosity=2)
