"""Independent OOXML checks using only in-memory, synthetic DOCX packages."""
import copy
import io
import sys
from pathlib import Path
import unittest

from docx import Document
from docx.enum.section import WD_ORIENT, WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH as Align
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import OxmlElement
from docx.shared import Mm
from lxml import etree
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import guard as G, layout as L, references

W = G.W
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
CHART = "http://schemas.openxmlformats.org/drawingml/2006/chart"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def picture(p, align=Align.RIGHT, color=(40,110,95)):
    stream = io.BytesIO()
    Image.new("RGB",(140,80),color).save(stream,format="PNG")
    stream.seek(0)
    run = p.add_run()
    run.add_picture(stream, width=Mm(38))
    p.alignment = align
    return run


def template():
    doc = Document()
    picture(doc.add_paragraph(),Align.CENTER,(200,40,25))
    doc.sections[0].left_margin=Mm(19)
    doc.sections[0].right_margin=Mm(21)
    return doc


def paper(doc):
    stream = io.BytesIO()
    doc.save(stream)
    stream.seek(0)
    return L.Paper(stream)


def xml(node):
    return etree.tostring(node,method="c14n",exclusive=True)


def paras(root):
    return root.findall(W+"body/"+W+"p")


def set_field(doc, kind):
    p = doc.add_paragraph()
    marker = OxmlElement("w:fldChar")
    marker.set(W+"fldCharType",kind)
    p.add_run()._r.append(marker)
    if kind=="begin":
        code = OxmlElement("w:instrText")
        code.text=" REF FigureOne "
        p.add_run()._r.append(code)
        mid = OxmlElement("w:fldChar")
        mid.set(W+"fldCharType","separate")
        p.add_run()._r.append(mid)


def chart(doc):
    run = picture(doc.add_paragraph())
    data = run._r.find(".//"+A+"graphicData")
    for node in list(data):
        data.remove(node)
    data.set("uri", CHART)
    part = Part(PackURI("/word/charts/chart1.xml"),
                "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
                f'<c:chartSpace xmlns:c="{CHART}"><c:chart/></c:chartSpace>'.encode(),
                doc.part.package)
    rid = doc.part.relate_to(part,REL+"/chart")
    etree.SubElement(data,"{"+CHART+"}chart",{"{"+REL+"}id":rid})


def revision(p,run,kind):
    prop = p._p.get_or_add_pPr() if kind=="pPr" else run._r.get_or_add_rPr()
    change = OxmlElement("w:"+kind+"Change")
    change.set(W+"id","31")
    change.set(W+"author","Synthetic reviewer")
    change.append(OxmlElement("w:"+kind))
    prop.append(change)


class InlineTests(unittest.TestCase):
    def transfer(self,source,model=None,**options):
        model = template() if model is None else model
        src, tmpl = paper(source),paper(model)
        original = dict(src.pkg)
        profile = L.collect(tmpl)
        result,replay,counts,changes,edits,ignored,warnings = L.apply(src,profile,**options)
        self.assertTrue(G.compare(original,result,replay,result)["ok"])
        self.assertEqual({k:v for k,v in original.items() if k.startswith("word/media/")},
                         {k:v for k,v in result.items() if k.startswith("word/media/")})
        for k,data in original.items():
            if k.endswith(".rels") or k.startswith("word/charts/"):
                self.assertEqual(result[k],data)
        old,new = G.xml(original[G.DOC]),G.xml(result[G.DOC])
        self.assertEqual([xml(e) for e in old.iter(W+"drawing")],
                         [xml(e) for e in new.iter(W+"drawing")])
        if not changes:
            self.assertEqual([e.text for e in old.iter(W+"t")],[e.text for e in new.iter(W+"t")])
        self.profile,self.counts,self.changes,self.edits = profile,counts,changes,edits
        self.warnings,self.before,self.after = warnings,original,result
        return old,new

    def test_center_only_isolated_picture_preserving_mixed_anchor_table_header(self):
        src = Document()
        picture(src.add_paragraph())
        mixed = src.add_paragraph()
        picture(mixed)
        mixed.add_run("图后说明，350 K，0.500。")
        two = src.add_paragraph()
        picture(two)
        picture(two)
        anchor = picture(src.add_paragraph())._r.find(".//"+WP+"inline")
        anchor.tag = WP+"anchor"
        bookmarked = src.add_paragraph()
        start = OxmlElement("w:bookmarkStart")
        start.set(W+"name","FigureOne")
        start.set(W+"id","23")
        bookmarked._p.append(start)
        picture(bookmarked)
        end = OxmlElement("w:bookmarkEnd")
        end.set(W+"id","23")
        bookmarked._p.append(end)
        picture(src.add_table(rows=1,cols=1).cell(0,0).paragraphs[0])
        picture(src.sections[0].header.paragraphs[0])
        old,new = self.transfer(src)
        self.assertEqual(self.profile["rules"]["inline_picture"][0]["jc"],{"val":"center"})
        self.assertEqual(self.counts["独立图片对齐"],1)
        edits = [e for e in self.edits if e.get("rule")=="inline_picture"]
        self.assertEqual([e["paragraph"] for e in edits],[1])
        expected = copy.deepcopy(paras(old)[0])
        expected.find(W+"pPr/"+W+"jc").set(W+"val","center")
        self.assertEqual(xml(expected),xml(paras(new)[0]))
        self.assertEqual([xml(p) for p in paras(old)[1:]],[xml(p) for p in paras(new)[1:]])
        self.assertEqual(xml(old.find(".//"+W+"tbl")),xml(new.find(".//"+W+"tbl")))
        self.assertEqual(xml(G.xml(self.before["word/header1.xml"])),
                         xml(G.xml(self.after["word/header1.xml"])))

    def test_no_alignment_guess_and_explicit_skip(self):
        for mode in ("conflict","no_explicit","skip"):
            with self.subTest(case=mode):
                src,model = Document(),template()
                picture(src.add_paragraph())
                if mode=="conflict":
                    picture(model.add_paragraph(),Align.LEFT)
                if mode=="no_explicit":
                    model.paragraphs[0].alignment=None
                old,new = self.transfer(src,model,skip=["inline_picture"] if mode=="skip" else [])
                self.assertEqual(xml(paras(old)[0]),xml(paras(new)[0]))
                self.assertNotIn("独立图片对齐",self.counts)

    def test_dynamic_field_chart_and_revised_picture_are_not_ordinary_images(self):
        for case in ("complex_field","chart","rPr","pPr"):
            with self.subTest(case=case):
                src = Document()
                if case=="complex_field":
                    set_field(src,"begin")
                    picture(src.add_paragraph())
                    set_field(src,"end")
                elif case=="chart":
                    chart(src)
                else:
                    p = src.add_paragraph()
                    revision(p,picture(p),case)
                old,new = self.transfer(src)
                self.assertEqual([xml(p) for p in paras(old)],[xml(p) for p in paras(new)])
                self.assertNotIn("独立图片对齐",self.counts)

    def test_protected_template_does_not_teach_picture_alignment(self):
        for case in ("complex_field","chart","revision"):
            with self.subTest(case=case):
                model = Document()
                if case=="complex_field":
                    set_field(model,"begin")
                    picture(model.add_paragraph(),Align.CENTER)
                    set_field(model,"end")
                elif case=="chart":
                    chart(model)
                    model.paragraphs[0].alignment=Align.CENTER
                else:
                    p = model.add_paragraph()
                    revision(p,picture(p,Align.CENTER),"rPr")
                src = Document()
                picture(src.add_paragraph())
                old,new = self.transfer(src,model)
                self.assertEqual(xml(paras(old)[0]),xml(paras(new)[0]))
                self.assertNotIn("独立图片对齐",self.counts)

    def test_multi_section_preserves_orientation_columns_and_changed_history(self):
        src = Document()
        src.add_paragraph("第一节")
        src.sections[0].left_margin=Mm(41)
        section = src.add_section(WD_SECTION.NEW_PAGE)
        section.orientation=WD_ORIENT.LANDSCAPE
        section.page_width=Mm(297)
        section.page_height=Mm(210)
        section._sectPr.find(W+"cols").set(W+"num","2")
        src.add_paragraph("第二节")
        final = src.add_section(WD_SECTION.NEW_PAGE)
        src.add_paragraph("第三节")
        history = OxmlElement("w:sectPrChange")
        history.set(W+"id","30")
        history.set(W+"author","Synthetic")
        history.append(copy.deepcopy(final._sectPr))
        final._sectPr.append(history)
        old,new = self.transfer(src)
        before = [s for s in old.iter(W+"sectPr") if s.getparent().tag!=W+"sectPrChange"]
        after = [s for s in new.iter(W+"sectPr") if s.getparent().tag!=W+"sectPrChange"]
        self.assertEqual(len(after),3)
        for left,right in zip(before,after):
            for prop in ("pgSz","cols"):
                self.assertEqual(xml(left.find(W+prop)),xml(right.find(W+prop)))
        for s in after[:2]:
            self.assertEqual(s.find(W+"pgMar").get(W+"left"),str(Mm(19).twips))
        self.assertEqual(xml(before[2]),xml(after[2]))
        self.assertEqual(self.counts["页面设置"],2)
        self.assertTrue(any("多节" in w for w in self.warnings))

    def test_conflicting_template_margins_and_page_skip(self):
        for mode in ("conflict","skip"):
            with self.subTest(case=mode):
                src,model=Document(),template()
                src.sections[0].left_margin=Mm(42)
                if mode=="conflict":
                    model.add_section(WD_SECTION.NEW_PAGE).left_margin=Mm(34)
                old,new=self.transfer(src,model,skip=["page"] if mode=="skip" else [])
                self.assertEqual(xml(old.find(".//"+W+"pgMar")),xml(new.find(".//"+W+"pgMar")))
                if mode=="conflict":
                    self.assertNotIn("pgMar",self.profile["page"])
                else:
                    self.assertNotIn("页面设置",self.counts)

    def test_L1_preserves_identity_bidirectional_links_and_reference_skip(self):
        for mode in ("apply","skip","off"):
            with self.subTest(case=mode):
                src,model=Document(),template()
                src.add_paragraph("引用 [1]，复用 [1–2]，编号冲突 [3]。")
                src.add_heading("参考文献",1)
                src.add_paragraph("1. Alpha, 2021. doi:10.1234/Aa1")
                src.add_paragraph("2. Beta, 2022. doi:10.1234/Bb2")
                src.add_paragraph("3. Gamma, 2023.")
                src.add_paragraph("3. Delta, 2024.")
                model.add_heading("参考文献",1)
                model.add_paragraph("[1] Sample, 2020. https://doi.org/10.2234/X")
                self.transfer(src,model,refs=mode!="off",skip=["reference"] if mode=="skip" else [])
                before = references.analyze(self.before[G.DOC])
                after = references.analyze(self.after[G.DOC])
                self.assertEqual(before["citations"],after["citations"])
                self.assertEqual([row["entries"] for row in after["citations"]],[[[3]],[[3],[4]],[[5,6]]])
                for a,b in zip(before["entries"],after["entries"],strict=True):
                    for key in ("paragraph","number","dois","cited_in","citation_count"):
                        self.assertEqual(a[key],b[key])
                self.assertEqual([r["citation_count"] for r in after["entries"]],[2,1,None,None])
                if mode=="apply":
                    self.assertEqual([c["paragraph"] for c in self.changes],[3,4])
                    self.assertEqual(after["entries"][0]["text"],"[1] Alpha, 2021. https://doi.org/10.1234/Aa1")
                else:
                    self.assertFalse(self.changes)
                    self.assertEqual(before["entries"],after["entries"])


if __name__=="__main__":
    unittest.main(verbosity=2)
