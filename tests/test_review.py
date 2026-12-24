"""仅用合成材料运行。测试不使用模型、网络或桌面自动化。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from core import review


def _paragraph(text, style="Normal"):
    return (f'<w:p><w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
            f'<w:r><w:t>{text}</w:t></w:r></w:p>')


def _docx(path, body, dtd=""):
    # 构造最小 OOXML 部件，包含域、修订、署名和页眉标记。
    ns = ' '.join(f'xmlns:{k}="{v[1:-1]}"' for k, v in
                  [('w', review.W), ('a', review.A), ('m', review.M), ('r', review.R)])
    with ZipFile(path, "x") as z:
        z.writestr("word/document.xml", f'{dtd}<w:document {ns}><w:body>{body}</w:body></w:document>')
        z.writestr("word/styles.xml", f"""<w:styles {ns}>
          <w:style w:styleId="L1"><w:name w:val="heading 1"/></w:style>
          <w:style w:styleId="L3"><w:pPr><w:outlineLvl w:val="2"/></w:pPr></w:style>
          <w:style w:styleId="Child"><w:basedOn w:val="L3"/></w:style></w:styles>""")
        z.writestr("word/header1.xml", f'<w:hdr {ns}>{_paragraph("测试大学")}</w:hdr>')
        z.writestr("docProps/core.xml", '<p xmlns="urn:test"><creator>Fake_Person</creator></p>')
        z.writestr("word/_rels/document.xml.rels", '''<Relationships>
          <Relationship Id="rId1" TargetMode="External" Target="https://example.invalid/fake"/>
          </Relationships>''')


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / '20261224.docx'

    def test_all_word_checks_read_only(self):
        repeated = _paragraph("可重复的长段落。" * 10)
        _docx(self.path, ''.join([
            _paragraph("研究目标", "L1"), _paragraph("结论", "Child"),
            _paragraph("如图1与图2所示。"), _paragraph("图1 结果", "Caption"),
            _paragraph("Figure 1. Results", "Caption"), _paragraph("温度为350 K。"),
            _paragraph("温度为530 K。"), _paragraph("此次，，统计 P = 1.4. 3/4 (35%)"),
            _paragraph("该瞬态方法是全球首创。 TODO"), repeated, repeated,
            '<w:p><w:hyperlink r:id="rId1"/><w:hyperlink w:anchor="absent"/>'
            '<w:ins w:author="Fake_Person"/><a:blip r:embed="rId3"/></w:p>'
            '<w:p><w:hyperlink r:id="rId2"/><a:blip r:embed="rId3"/></w:p>'
            '<w:tbl><w:tblGrid><w:gridCol/><w:gridCol/></w:tblGrid>'
            '<w:tr><w:tc><w:p/></w:tc></w:tr></w:tbl>',
            '<w:p><m:oMath/><w:r><w:t>(1)</w:t></w:r></w:p>' * 2,
        ]))
        before = self.path.read_bytes()
        with patch("socket.socket", side_effect=AssertionError("禁止联网")), \
             patch("subprocess.Popen", side_effect=AssertionError("禁止外部模型")):
            report = review.run(self.path, list(review.LABELS))
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual({self.path}, set(self.path.parent.iterdir()))
        self.assertEqual(set(review.LABELS), {i["check"] for i in report["details"]})
        self.assertEqual(len(report["issues"]), len(report["details"]))
        self.assertTrue(all(d["location"] and d["evidence"] and d["suggestion"] and
                            d["level"] in {"P1", "P2", "P3"} and not d["reviewed"]
                            for d in report["details"]))
        self.assertTrue(all(len(x.splitlines()) == 1 for x in report["issues"]))
        result = json.dumps(report, ensure_ascii=False)
        for term in ("时间步独立性", "跳至 3", "重复编号", "同名书签", "末位取整", "图像关系",
                     "作者或上次修改者", "页眉1", "同一公式", "超出 [0, 1]", "已停用"):
            self.assertIn(term, result)
        for term in ("Fake_Person", "测试大学", "https://", "20261224.docx", str(self.path.parent)):
            self.assertNotIn(term, result)

    def test_opt_in_and_unambiguous_valid_values(self):
        _docx(self.path, _paragraph("p=0.05, SD=0, r=-1, n=12. 1/3 (33.3%)。")
               + _paragraph("CI [−3.4, 1]。T = 350 K。") + _paragraph("T = 350.0 K。")
               + '<w:p><w:bookmarkStart w:name="Valid"/><w:fldSimple w:instr=" REF Valid "/>'
               + '<w:hyperlink r:id="rId1"/></w:p>')
        result = review.run(self.path, ["links", "data", "statistics"])
        self.assertEqual(result["details"], [])
        self.assertNotIn("双盲", result["coverage"])
        self.assertEqual(review.run(self.path.with_name("missing.docx"), [])["issues"], [])
        with self.assertRaises(ValueError):
            review.run(self.path, ["unknown"])

    def test_dtd_rejected_without_disclosing_input(self):
        _docx(self.path, _paragraph("SECRET"), '<!DOCTYPE w:document [<!ENTITY ex "private">]>')
        with self.assertRaises(ValueError) as exc:
            review.run(self.path, ["blind"])
        self.assertNotIn("private", str(exc.exception))
        self.assertNotIn("20261224.docx", str(exc.exception))

    def test_statistics_and_steady_cfd(self):
        _docx(self.path, _paragraph("p = 1.2e-3, SD=-0.01, 95% CI [2,1], r=2, n=-1.")
               + _paragraph("稳态计算中执行了网格无关性检查。"))
        report = review.run(self.path, ["statistics", "cfd"])
        self.assertEqual(sum(d["check"] == "statistics" for d in report["details"]), 4)
        self.assertFalse(any("时间步" in x or "网格独立" in x for x in report["issues"]))

    def test_sentence_start_is_not_caption(self):
        _docx(self.path, _paragraph("图 1 位于正文第 2 页。")
              + _paragraph("图 1  通栏图示例", "Caption")
              + _paragraph("Table 1 lists the measured values.")
              + _paragraph("Table 1. Measurements", "Caption"))
        self.assertEqual(review.run(self.path, ["captions"])["details"], [])

    def test_pdf_metadata_blank_and_text(self):
        try:
            from pypdf import PdfWriter
            from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
        except ImportError:
            self.skipTest("pypdf 不可用")
        pdf = self.path.with_suffix(".pdf")
        writer = PdfWriter()
        writer.add_metadata({"/Author": "Hidden_Author"})
        page = writer.add_blank_page(width=400, height=300)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica"),
                                 NameObject("/Subtype"): NameObject("/Type1")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 50 50 Td (p=1.4. TODO) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        writer.add_blank_page(width=500, height=300)
        with pdf.open("xb") as f:
            writer.write(f)
        before = pdf.read_bytes()
        report = review.run(pdf, ["blind", "submission", "statistics", "equation", "headings"])
        self.assertEqual(before, pdf.read_bytes())
        result = json.dumps(report, ensure_ascii=False)
        for term in ("作者字段非空", "未验证", "第 2 页", "未提取到文字", "超出 [0, 1]", "裁切框"):
            self.assertIn(term, result)
        self.assertNotIn("Hidden_Author", result)


if __name__ == "__main__":
    unittest.main()
