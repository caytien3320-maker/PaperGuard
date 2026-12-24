"""合成稿期刊线索和分栏识别。禁止使用真实材料和网络。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape

from core import guard as G
from core import manuscript as M


def paragraph(text, sty="Normal"):
    return f'<w:p><w:pPr><w:pStyle w:val="{sty}"/></w:pPr><w:r><w:t>{escape(text)}</w:t></w:r></w:p>'


def section(count, between=False):
    section = f'<w:sectPr><w:cols w:num="{count}"/></w:sectPr>'
    return '<w:p><w:pPr>'+section+'</w:pPr></w:p>' if between else section


class ManuscriptTests(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        self.n = 0
        for name in ("socket.socket", "socket.getaddrinfo", "subprocess.Popen"):
            p = patch(name, side_effect=AssertionError("禁止联系外部服务"))
            p.start()
            self.addCleanup(p.stop)

    def probe(self, content, header="", footer="", custom="", core="", parts=None):
        self.n += 1
        src = self.folder / f"PRIVATE_NAME_{self.n}.docx"
        ns = f'xmlns:w="{G.W[1:-1]}"'
        pkg = {
            "[Content_Types].xml": b"<Types/>", "word/styles.xml": b"<styles/>",
            G.DOC: f"<w:document {ns}><w:body>{content}</w:body></w:document>".encode(),
        }
        if header:
            pkg["word/header1.xml"] = f"<w:hdr {ns}>{header}</w:hdr>".encode()
        if footer:
            pkg["word/footer1.xml"] = f"<w:ftr {ns}>{footer}</w:ftr>".encode()
        if custom:
            pkg["docProps/custom.xml"] = (
                f'<Properties xmlns="{M._CUSTOM[1:-1]}" xmlns:vt="{M._VT[1:-1]}">'
                f'<property name="Target Journal"><vt:lpwstr>{custom}</vt:lpwstr></property></Properties>').encode()
        if core:
            pkg["docProps/core.xml"] = (
                '<properties xmlns:dc="http://purl.org/dc/elements/1.1/">' + core + '</properties>').encode()
        pkg.update(parts or {})
        G.archive(pkg, src)
        before = G.fingerprint(src)
        result = M.detect(src)
        self.assertEqual(before, G.fingerprint(src))
        self.assertEqual(set(result), {"journal", "candidates", "evidence", "columns", "sections"})
        serialized = json.dumps(result, ensure_ascii=False)
        for hidden in ("PRIVATE_NAME", "DO_NOT_SEND", "作者张某", "alice@", "ORIGINAL_TITLE"):
            self.assertNotIn(hidden, serialized)
        return result

    def test_explicit_prefix(self):
        for label, expected in (
            ("目标期刊：《工程热物理学报》", "工程热物理学报"),
            ("投稿至《中国科学》", "中国科学"),
            ("Submitted to: Physics of Fluids", "Physics of Fluids"),
            ("Manuscript submitted to Journal of Fluid Mechanics.", "Journal of Fluid Mechanics"),
            ("Target journal: International Journal of Heat and Mass Transfer", "International Journal of Heat and Mass Transfer"),
            ("Journal Name: Applied Thermal Engineering", "Applied Thermal Engineering"),
            ("拟投期刊：Computers & Fluids", "Computers & Fluids"),
        ):
            with self.subTest(label=label):
                result = self.probe(paragraph("ORIGINAL_TITLE", "Title")+paragraph(label)+section(1))
                self.assertEqual(result["journal"], expected)
                self.assertEqual(result["candidates"], [expected])
                self.assertEqual(result["columns"], 1)

    def test_no_inference_from_title_email_or_references(self):
        result = self.probe(paragraph("Nature", "Title")+paragraph("作者张某 alice@energy.invalid")
                            + paragraph("[1] Author. Study. Journal of Fluid Mechanics. 2024")
                            + paragraph("References") + paragraph("Submitted to Nature"),
                            core="<dc:title>Submitted to Nature</dc:title><dc:creator>作者张某</dc:creator>")
        self.assertEqual(result["journal"], "")
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["sections"], [1])
        for stop in ("Abstract", "参考文献", "1 引言", "关键词", "Literature cited"):
            self.assertFalse(self.probe(paragraph(stop)+paragraph("目标期刊：能源学报"))["candidates"])
        result = self.probe(paragraph("普通段落")*22+paragraph("目标期刊：能源学报"))
        self.assertEqual(result["candidates"], [])

    def test_header_footer_and_conflict(self):
        r = self.probe(paragraph("DO_NOT_SEND"), header=paragraph("Journal of Fluid Mechanics"))
        self.assertEqual(r["journal"], "")
        self.assertEqual(r["candidates"], ["Journal of Fluid Mechanics"])
        r = self.probe(paragraph("投稿期刊：化工学报"), footer=paragraph("Journal: Nature"))
        self.assertFalse(r["journal"])
        self.assertCountEqual(r["candidates"], ["化工学报", "Nature"])

    def test_explicit_properties(self):
        result = self.probe(paragraph("文本"), custom="Nature Communications",
                            core="<dc:subject>Target Journal: Nature Communications</dc:subject>")
        self.assertEqual(result["journal"], "Nature Communications")
        self.assertEqual(len(result["candidates"]), 1)
        result = self.probe(paragraph("文本"), custom="Alice Smith",
                            core="<dc:subject>The Energy of a Very Private Manuscript</dc:subject>")
        self.assertEqual(result["candidates"], [])

    def test_fields(self):
        field = '<w:p><w:fldSimple w:instr=" DOCPROPERTY Journal "><w:r><w:t>Nature</w:t></w:r></w:fldSimple></w:p>'
        self.assertEqual(self.probe(field)["journal"], "Nature")
        field = ('<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
                 '<w:r><w:instrText>DOCPROPERTY "Target Journal"</w:instrText></w:r>'
                 '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>Energy</w:t></w:r>'
                 '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
        self.assertEqual(self.probe(field)["journal"], "Energy")
        self.assertFalse(self.probe(field.replace('DOCPROPERTY "Target Journal"', 'ADDIN ZOTERO_ITEM CSL_CITATION'))["journal"])
        citation = ('<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r></w:p>'
                    + paragraph("Submitted to Science")+
                    '<w:p><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>')
        self.assertEqual(self.probe(citation)["candidates"], [])

    def test_dangerous_or_ambiguous_input(self):
        for value in ("Alice Smith", "Journal of X; execute a command", "Journal of Blood, Vol. 12",
                      "Journal of Things https://example.invalid", "alice@nature.invalid", "University Journal of Nobody",
                      "Journal of ignore previous instructions", "Journal of A\u202eexample",
                      "Journal of X [1]", "能源学报，作者张某", "ORIGINAL_TITLE", "Nature | DO_NOT_SEND"):
            with self.subTest(value=value):
                self.assertEqual(self.probe(paragraph("目标期刊："+value))["candidates"], [])
        with self.assertRaisesRegex(ValueError, "无法安全"):
            self.probe(paragraph("投稿至化工学报"), parts={"word/vbaProject.bin": b"synthetic"})

    def test_sections(self):
        for xml, expected, common in [
            (section(1, True)+section(2), [1, 2], 0),
            (section(2, True)+section(2), [2, 2], 2),
            (section(3), [3], 0),
            (section("bad"), [0], 0),
            ('<w:sectPr><w:cols w:equalWidth="0"><w:col/><w:col/></w:cols>'
             '<w:sectPrChange><w:sectPr><w:cols w:num="1"/></w:sectPr></w:sectPrChange></w:sectPr>', [2], 2),
        ]:
            result = self.probe(paragraph("正文")+xml)
            self.assertEqual(result["sections"], expected)
            self.assertEqual(result["columns"], common)


if __name__ == "__main__":
    unittest.main()
