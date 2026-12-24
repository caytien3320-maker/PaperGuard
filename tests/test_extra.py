"""Extra synthetic-only tests of PDF template declarations and actual offline output."""
from pathlib import Path
import sys,tempfile,unittest,json
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from core import pdfprofile,main,layout,guard

class Extra(unittest.TestCase):
    def test_conflict(self):
        p=pdfprofile.parse(['正文：宋体，小四','正文：黑体，三号','一级标题：黑体，16pt，居中'])
        self.assertNotIn('body',p['rules'])
        self.assertEqual(p['rules']['h1'][1]['sz']['val'],'32')
    def test_no_guess(self):
        with self.assertRaises(ValueError):pdfprofile.parse(['仅有无关样例文字。','正文：可选小四或五号'])
    def test_pdf_to_docx(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            pdfmetrics.registerFont(TTFont('PG-test','C:/Windows/Fonts/msyh.ttc',subfontIndex=0))
            c=canvas.Canvas(str(out/'style.pdf'))
            c.setFont('PG-test',12)
            c.drawString(70,760,'正文：宋体，小四，1.5 倍行距')
            c.drawString(70,734,'一级标题：黑体，三号，居中')
            c.save()
            x=main.process({'action':'format','input':ROOT/'examples/合成论文.docx','template':out/'style.pdf','out':out,'checks':[]})
            self.assertTrue(x['ok'])
            doc=layout.Paper(Path(x['result']))
            r=next(p for n,p,i,sid,role,b in doc.rows() if role=='body')
            self.assertEqual(r.find(guard.W+'r/'+guard.W+'rPr/'+guard.W+'sz').get(guard.W+'val'),'24')
            self.assertEqual(r.find(guard.W+'pPr/'+guard.W+'spacing').get(guard.W+'line'),'360')
            self.assertIn('PaperGuard',PdfReader(Path(x['folder'])/'核验报告.pdf').pages[0].extract_text())
    def test_local_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            res=main.process({'action':'profile','input':ROOT/'examples/示例模板.docx','out':tmp})
            path=Path(res['folder'])/'模板规则.json'
            raw=path.read_text(encoding='utf-8')
            self.assertNotIn('示例题目',raw)
            result=main.process({'input':ROOT/'examples/合成论文.docx','template':path,'out':tmp,'checks':[]})
            self.assertTrue(result['ok'])
    def test_privacy_s0(self):
        for x in ['preview','format','check','inspect']:
            with self.assertRaises(ValueError):main.process({'action':x,'privacy':'S1','input':'invalid'})
if __name__=='__main__':unittest.main(verbosity=2)
