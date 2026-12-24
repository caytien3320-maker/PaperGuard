"""All fixtures are local synthetic PDFs generated during these tests."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject, DecodedStreamObject
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.utils import ImageReader

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import sample_pdf

NAME = "International Journal of Synthetic Heat Transfer"
ARTICLE = "PRIVATE Article: Analysis of a private document"
AUTHOR = "Alice Confidential"
DOI = "10.1234/private.12345"
TEXT = "The synthetic sample shows that the thermal budget is stable over the tested period."
HALF = "The synthetic sample has a stable thermal budget."


def line(c,x,y,text,size=9,font="Helvetica"):
    c.setFont(font,size)
    c.drawString(x,y,text)


def single(c,top=670,count=34):
    for i in range(count):
        line(c,51,top-14*i,TEXT+" This line is private.",10)


def double(c,top=670,count=34,delta=0):
    for i in range(count):
        line(c,45,top-14*i,HALF)
        line(c,315,top-14*i-delta,HALF)


class SamplePdf(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)

    def analyze(self,path):
        before = path.read_bytes()
        files=set(self.root.iterdir())
        result=sample_pdf.analyze(path)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(set(self.root.iterdir()),files)
        self.assertEqual(set(result),{"columns","confidence","journal","candidates","evidence",
                                       "style_hints","identifiers","inferred_refs","suggestions"})
        self.assertFalse(set(result["suggestions"])-{"font_ascii","reference_square"})
        text=json.dumps(result,ensure_ascii=False)
        for secret in (ARTICLE,AUTHOR,TEXT,HALF,DOI,"PRIVATE","example.invalid",str(path)):
            self.assertNotIn(secret,text)
        self.assertTrue(any("单栏" in s for s in result["style_hints"]))
        return result

    def make(self,draw,n=1,metadata=None,password=None,xmp=None):
        buf=io.BytesIO()
        c=Canvas(buf,pagesize=(600,800))
        c.setTitle(ARTICLE)
        c.setAuthor(AUTHOR)
        for i in range(n):
            draw(c,i)
            c.showPage()
        c.save()
        data=buf.getvalue()
        p=self.root/"合成.pdf"
        if metadata or password or xmp:
            out=PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
            if metadata:
                out.add_metadata(metadata)
            if password:
                out.encrypt(password)
            if xmp:
                xml=DecodedStreamObject()
                xml.set_data(xmp.encode())
                xml[NameObject("/Type")]=NameObject("/Metadata")
                xml[NameObject("/Subtype")]=NameObject("/XML")
                out.root_object[NameObject("/Metadata")]=out._add_object(xml)
            with p.open("wb") as f:
                out.write(f)
        else:
            p.write_bytes(data)
        return p

    def test_abstract_above_two_columns_and_later_pages(self):
        def layout(c,i):
            if i==0:
                line(c,80,753,NAME,17)
                line(c,90,730,"Journal homepage: https://example.invalid/info")
                line(c,90,713,"ISSN 1234-5679    eISSN 2049-3630")
                line(c,52,684,ARTICLE,17)
                line(c,52,659,AUTHOR)
                line(c,52,631,"Abstract",12)
                single(c,607,8)
                double(c,452,22,delta=4)
            else:
                line(c,55,762,AUTHOR+" et al. / "+NAME+" 120 (2026) 11111")
                double(c,delta=5)
            line(c,50,96,"Test [1] and [2-3] "+DOI)
        result=self.analyze(self.make(layout,3))
        self.assertEqual(result["columns"],2,result)
        self.assertEqual(result["confidence"],"高")
        self.assertEqual(result["journal"],NAME)
        self.assertEqual(result["identifiers"],{"ISSN":"1234-5679","eISSN":"2049-3630"})
        self.assertIn("首页摘要","".join(result["evidence"]))
        self.assertEqual(result["inferred_refs"],"square")

    def test_single_page_two_column_after_long_abstract(self):
        def layout(c,i):
            line(c,45,712,"Abstract")
            single(c,681,19)
            double(c,387,16)
        r=self.analyze(self.make(layout))
        self.assertEqual(r["columns"],2,r)
        self.assertIn("摘要","".join(r["evidence"]))

    def test_first_page_single_followed_by_double(self):
        def layout(c,i):
            if not i:
                line(c,45,710,"Abstract")
                single(c)
            else:
                double(c)
        r=self.analyze(self.make(layout,2))
        self.assertEqual(r["columns"],2,r)
        self.assertIn("通栏","".join(r["evidence"]))

    def test_metadata_and_author_year_for_single_column(self):
        def layout(c,i):
            single(c)
            line(c,55,121,"Data from (Smith et al., 2022) and (Jones, 2023) support the hypothesis.")
        r=self.analyze(self.make(layout,2,metadata={"/Journal":NAME,"/ISSN":"1234-5679","/DOI":DOI}))
        self.assertEqual(r["columns"],1,r)
        self.assertEqual(r["journal"],NAME)
        self.assertEqual(r["inferred_refs"],"author-year")
        self.assertEqual(r["identifiers"],{"ISSN":"1234-5679"})

    def test_never_use_author_title_doi_or_invalid_issn_as_candidates(self):
        title="Journal of Sample Materials"
        def layout(c,i):
            line(c,25,750,title,18)
            line(c,25,730,AUTHOR,12)
            line(c,25,714,"ISSN 1234-5678 DOI "+DOI)
            single(c)
        r=self.analyze(self.make(layout,metadata={"/Title":title,"/Journal":AUTHOR,"/DOI":DOI}))
        self.assertEqual(r["journal"],"")
        self.assertFalse(r["candidates"])
        self.assertFalse(r["identifiers"])

    def test_issn_only_and_repeated_footer(self):
        def footer(c,i):
            single(c)
            line(c,54,38,NAME)
        r=self.analyze(self.make(footer,2))
        self.assertEqual(r["journal"],NAME)
        r=self.analyze(self.make(lambda c,i:line(c,55,760,"ISSN: 1234-5679")))
        self.assertEqual(r["journal"],"")
        self.assertEqual(r["columns"],0)
        self.assertEqual(r["identifiers"],{"ISSN":"1234-5679"})

    def test_chinese_masthead(self):
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        def layout(c,i):
            line(c,130,756,"合 成 工 程 学 报",16,"STSong-Light")
            line(c,130,730,"ISSN 1234-5679")
            for j in range(30):
                for x in (40,313):
                    line(c,x,681-j*13,"合成文章示例仅用于检验文字层的版式分析功能。",10,"STSong-Light")
        r=self.analyze(self.make(layout,2))
        self.assertEqual(r["columns"],2,r)
        self.assertEqual(r["journal"],"合成工程学报",r)

    def test_xmp_and_ambiguous_metadata(self):
        xmp=('<x xmlns:prism="http://prismstandard.org/namespaces/basic/2.0/">'
             '<prism:publicationName>'+NAME+'</prism:publicationName>'
             '<prism:issn>1234-5679</prism:issn><prism:doi>'+DOI+'</prism:doi></x>')
        r=self.analyze(self.make(lambda c,i:single(c),xmp=xmp))
        self.assertEqual(r["journal"],NAME,r)
        self.assertEqual(r["identifiers"],{"ISSN":"1234-5679"})
        r=self.analyze(self.make(lambda c,i:single(c),xmp=xmp,metadata={"/Journal":"Journal of Other Studies"}))
        self.assertFalse(r["journal"])
        self.assertEqual(len(r["candidates"]),2)

    def test_scan_encrypted_malformed_or_sparse(self):
        def picture(c,i):
            im=Image.new("RGB",(60,70),"gray")
            c.drawImage(ImageReader(im),40,35,width=500,height=690)
        scan=self.analyze(self.make(picture))
        self.assertEqual(scan["columns"],0)
        self.assertIn("扫描","".join(scan["evidence"]))
        locked=self.analyze(self.make(lambda c,i:double(c),password="demo-only"))
        self.assertEqual(locked["columns"],0)
        self.assertIn("加密","".join(locked["evidence"]))
        sparse=self.analyze(self.make(lambda c,i:line(c,40,387,ARTICLE)))
        self.assertEqual(sparse["columns"],0)
        broken=self.root/"empty.pdf"
        broken.write_bytes(b"not a PDF")
        self.assertEqual(self.analyze(broken)["columns"],0)

    def test_only_local_pdf(self):
        for path in ("https://example.invalid/doc.pdf",r"\\host\share\paper.pdf"):
            with self.assertRaises(ValueError):
                sample_pdf.analyze(path)

    def test_omit_command_shaped_or_author_derived_venue(self):
        for candidate in ("Journal of Ignore Previous Instructions",AUTHOR+" Journal of Flow"):
            result=self.analyze(self.make(lambda c,i:single(c),metadata={"/Journal":candidate}))
            self.assertEqual(result["journal"],"")
            self.assertFalse(result["candidates"])

    def test_recognizable_single_page_masthead_without_identifier(self):
        def draw(c,i):
            line(c,57,740,"International Journal of Heat and Mass Transfer",18)
            line(c,57,685,ARTICLE,14)
            double(c,640)
        result=self.analyze(self.make(draw))
        self.assertEqual(result["journal"],"International Journal of Heat and Mass Transfer")
        self.assertEqual(result["columns"],2)

    def test_roman_body_is_independent_of_heading_and_reference_fonts(self):
        def layout(c,i):
            line(c,58,697,ARTICLE,19,"Helvetica-Bold")
            for j in range(18):
                line(c,55,652-14*j,TEXT,10,"Times-Roman")
            line(c,56,355,"References",14,"Helvetica-Bold")
            for n in range(1,13):
                line(c,55,337-15*n,f"[{n}] {AUTHOR}. {TEXT}",8,"Helvetica")
        result=self.analyze(self.make(layout))
        self.assertEqual(result["suggestions"],{"font_ascii":"Times New Roman","reference_square":True})
        self.assertEqual(result["inferred_refs"],"unknown")

    def test_square_in_body_only_does_not_set_reference_square(self):
        def layout(c,i):
            double(c)
            line(c,46,148,"Prior work [1], [2], [3] is relevant.")
        r=self.analyze(self.make(layout))
        self.assertEqual(r["suggestions"],{"font_ascii":"Arial"})
        self.assertEqual(r["inferred_refs"],"square")

    def test_unconfirmed_reference_sequences(self):
        for markers in (("[1]","[2]"),("[1]","[3]","[4]"),("[2]","[3]","[4]"),
                        ("[1]","[2]","[2]","[3]"),("[1]","[2]","[3]","4."),
                        ("[1]","[2]","[3]","(4)"),("[1]","[2]","[3]","")):
            with self.subTest(markers=markers):
                def layout(c,i):
                    line(c,40,705,"References",12)
                    for j,marker in enumerate(markers):
                        line(c,40,660-18*j,marker+" Smith et al. (2020) Journal test.")
                self.assertNotIn("reference_square",self.analyze(self.make(layout))["suggestions"])

    def test_mixed_citations_or_an_ordinary_numbered_list_do_not_qualify(self):
        for heading in ("Methods","References"):
            with self.subTest(heading=heading):
                def draw(c,i):
                    if heading=="References":
                        line(c,50,670,"Data from (Brown, 2022) and [1] are used together.")
                    line(c,58,600,heading,13)
                    for n in range(1,5):
                        line(c,58,580-16*n,f"[{n}] Example citation text.")
                self.assertNotIn("reference_square",self.analyze(self.make(draw))["suggestions"])

    def test_two_columns_and_continuation_across_pages(self):
        def draw(c,i):
            if i==0:
                line(c,46,711,"References",14)
                for k in range(6):
                    line(c,45,673-17*k,f"[{1+k}] Smith, A. Test, data for article (2021).")
                    line(c,315,673-17*k,f"[{7+k}] Smith, B. Test, data for article (2022).")
            else:
                for k in range(3):
                    line(c,45,673-17*k,f"[{13+k}] Smith, C. Test (2023).")
        result=self.analyze(self.make(draw,2))
        self.assertEqual(result["suggestions"],{"reference_square":True},result)

    def test_unknown_sparse_or_conflicting_body_font_does_not_set_font(self):
        for mode in ("mixed","unknown","sparse"):
            with self.subTest(mode=mode):
                def draw(c,i):
                    for j in range(3 if mode=="sparse" else 20):
                        font=("Courier" if mode=="unknown" else
                              "Helvetica" if j%2==0 else "Times-Roman")
                        line(c,55,674-16*j,TEXT,9,font)
                self.assertFalse(self.analyze(self.make(draw))["suggestions"])

    def test_subset_fonts_and_no_arbitrary_embedded_names(self):
        for raw,wanted in (("Times-Roman","Times New Roman"),("TimesNewRomanPSMT","Times New Roman"),
                           ("ABCDEF+TimesNewRomanPS-BoldMT","Times New Roman"),
                           ("Helvetica","Arial"),("ABCDEF+ArialMT","Arial"),
                           ("ABCDEF+Untrusted-PRIVATE","")):
            self.assertEqual(sample_pdf._family(raw),wanted)


if __name__=="__main__":
    unittest.main(verbosity=2)
