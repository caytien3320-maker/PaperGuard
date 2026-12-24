"""只构造内存 XML 样本，不打开用户文档。"""
import json
import sys
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.references import analyze, format_refs, infer_rules

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
RULES = dict(number_style="square", number_space="one", doi_style="url")
KEEP = dict.fromkeys(RULES, "keep")


def doc(*parts):
    return (f'<w:document xmlns:w="{W[1:-1]}"><w:body>' + "".join(parts)
            + "</w:body></w:document>").encode("utf-8")


def run(text, props=""):
    return f"<w:r>{props}<w:t>{escape(text)}</w:t></w:r>"


def p(text):
    return f"<w:p>{run(text)}</w:p>"


def ps(xml):
    return ET.fromstring(xml).find(W + "body").findall(W + "p")


def contents(xml):
    return ["".join(t.text or "" for t in para.iter(W + "t")) for para in ps(xml)]


def field(kind):
    return f'<w:p><w:r><w:fldChar w:fldCharType="{kind}"/></w:r></w:p>'


class ReferencesTest(unittest.TestCase):
    def test_correspondence_and_warnings(self):
        xml = doc(p("见 [1, 3–5] 及［ 1；3 ］与【3、3】。"), p("5. 参 考 文 献（References）"),
                  p("(1) A. doi: 10.1234/XyZ."), p("2. B. https://doi.org/10.1234/xyz"),
                  p("【3】C."), p("［4］D."), p("[4] E."), p("附录 A"), p("[8] Other."))
        result = analyze(xml)
        json.dumps(result, ensure_ascii=False)
        self.assertEqual([1, 2, 3, 4, 4], [r["number"] for r in result["entries"]])
        self.assertEqual([1, 3, 4, 5], result["citations"][0]["numbers"])
        self.assertEqual([1, 3], result["citations"][1]["numbers"])
        self.assertEqual(["10.1234/XyZ"], result["entries"][0]["dois"])
        self.assertEqual([1], result["entries"][0]["cited_in"])
        self.assertEqual(2, result["entries"][0]["citation_count"])
        self.assertIsNone(result["entries"][3]["citation_count"])
        self.assertEqual([], result["entries"][1]["cited_in"])
        issues = "\n".join(result["issues"])
        for expected in ("编号 4 重复", "重复 DOI", "引文 5", "编号 2 未发现", "组内重复"):
            self.assertIn(expected, issues)

    def test_safe_changes_and_idempotence(self):
        xml = doc(p("见 [1]。"), "<w:tbl><w:tr><w:tc>" + p("(5)Table") + "</w:tc></w:tr></w:tbl>",
                  p("REFERENCES"), p("(01)Paper. DOI：10.1234/Ex-01."), p("2.   Text"),
                  p("Acknowledgements"), p("3.  Not a reference"))
        new, changes = format_refs(xml, RULES)
        expected = ["[01] Paper. https://doi.org/10.1234/Ex-01.", "[2] Text"]
        self.assertEqual([dict(paragraph=i, before=contents(xml)[i-1], after=s)
                          for i, s in enumerate(expected, 3)], changes)
        self.assertEqual(contents(xml)[:2] + expected + contents(xml)[4:], contents(new))
        self.assertEqual((new, []), format_refs(new, RULES))
        self.assertEqual((xml, []), format_refs(xml, {}))
        self.assertEqual((xml, []), format_refs(xml, KEEP))

    def test_styles_and_space(self):
        para = ("<w:p>" + run("(") + run("1", "<w:rPr><w:b/></w:rPr>") + run(")") +
                run("Original", "<w:rPr><w:i/></w:rPr>") + run(". doi: ") + run("10.1111/a")
                + "</w:p>")
        xml = doc(p("文献 [1]。"), p("参考文献"), para)
        new, changes = format_refs(xml, RULES)
        self.assertEqual("[1] Original. https://doi.org/10.1111/a", changes[0]["after"])
        texts = list(ps(new)[-1].iter(W + "t"))
        self.assertEqual(["[", "1", "] ", "Original", ". https://doi.org/", "10.1111/a"],
                         [t.text for t in texts])
        self.assertEqual("preserve", texts[2].get("{http://www.w3.org/XML/1998/namespace}space"))
        for data in (xml, new):
            self.assertEqual(2, len(list(ps(data)[-1].iter(W + "rPr"))))
        self.assertIsNotNone(texts[1].getparent().find(W + "rPr/" + W + "b"))
        self.assertIsNotNone(texts[3].getparent().find(W + "rPr/" + W + "i"))

    def test_field_across_paragraphs_and_protected_objects(self):
        wrapped = ["<w:hyperlink>" + run("(2)Link") + "</w:hyperlink>",
                   "<w:fldSimple>" + run("(3)Field") + "</w:fldSimple>",
                   run("(4)Object") + "<w:r><w:drawing/></w:r>",
                   "<w:ins>" + run("(5)Tracked") + "</w:ins>",
                   run("(6)Anchor") + '<w:bookmarkStart w:id="2"/>',
                   "<w:pPr><w:numPr/></w:pPr>" + run("(7)Auto"),
                   run("(8)Text. do") + run("i: 10.5555/xyz")]
        xml = doc(p("References"), field("begin"), field("separate"), p("(1)Field result"),
                  field("end"), *["<w:p>" + s + "</w:p>" for s in wrapped], p("(9)Safe"))
        new, changes = format_refs(xml, RULES)
        self.assertEqual([{"paragraph": 13, "before": "(9)Safe", "after": "[9] Safe"}], changes)
        self.assertEqual([ET.tostring(t) for t in ps(xml)[:-1]], [ET.tostring(t) for t in ps(new)[:-1]])
        self.assertTrue(analyze(xml)["entries"][0]["protected"])

    def test_fail_closed(self):
        for xml in (doc(p("(1)List")), doc(p("References"), field("begin"), p("(1)Field")),
                    doc(p("References"), p("(1)A"), p("参考文献"), p("(2)B")),
                    doc(p("References"), p("2020. Author."), p("1.2 Ratio"), p("Unnumbered")),
                    doc(p("References"), p("(2020) Authors."), p("1. A."), p("1. B.")),
                    doc(p("References"), p("(1) A doi: 10.1234/a"), p("2. B doi: 10.1234/A")),
                    doc("<w:p><w:hyperlink>" + run("References") + "</w:hyperlink></w:p>", p("(1)List")),
                    doc(p("References"), p("(1)Title"), field("end"))):
            self.assertEqual((xml, []), format_refs(xml, RULES))
        for bad in ({"number_style": "circle"}, {"delete": True}, {"doi_style": None}, []):
            with self.assertRaises(ValueError):
                format_refs(doc(p("References")), bad)
        with self.assertRaises(ValueError):
            analyze(b'<!DOCTYPE x [<!ENTITY boom "abc">]>' + doc(p("References")))

    def test_no_gap_and_unambiguous_occurrences(self):
        xml = doc(p("See [1,2] and [1]."), p("参考文献"), p("1、示例。"), p("(2)doi:10.5555/ex"))
        new, changes = format_refs(xml, RULES)
        self.assertEqual(["[1] 示例。", "[2] https://doi.org/10.5555/ex"], [r["after"] for r in changes])
        self.assertEqual([2, 1], [r["citation_count"] for r in analyze(new)["entries"]])
        self.assertEqual((new, []), format_refs(new, RULES))

    def test_doi_safety(self):
        xml = doc(p("References"), p("[1] Bare 10.1234/abc"), p("[2] doi: 10.1234/a in title"),
                  p("[3] doi: 10.1234/a doi: 10.1234/b"), p("[4] http://dx.doi.org/10.1000/ABC(x)."),
                  p("[5] No DOI"), p("[6] doi: 10.1234/a?tracking=1"))
        new, changes = format_refs(xml, {"doi_style": "url"})
        self.assertEqual([5], [c["paragraph"] for c in changes])
        self.assertEqual("[4] https://doi.org/10.1000/ABC(x).", contents(new)[4])
        self.assertEqual(contents(xml)[1:4], contents(new)[1:4])

    def test_inference(self):
        xml = doc(p("见 [2]。"), p("Bibliography"), p("[1] A. https://doi.org/10.1234/a"), p("[2] B."))
        self.assertEqual(RULES, infer_rules(xml))
        self.assertEqual(KEEP, infer_rules(doc(p("[1] Main body only"))))
        mixed = doc(p("References"), p("[1] A. https://doi.org/10.1234/a"), p("(2)B. doi: 10.1234/b"))
        self.assertEqual(KEEP, infer_rules(mixed))

    def test_invalid_ranges_and_unnumbered_entries(self):
        data = analyze(doc(p("见 [9-2]、[1–9999999] 和 [3]。"), p("References"),
                           p("Surname A. 2012. Example. doi: 10.1111/a")))
        self.assertEqual(["10.1111/a"], data["entries"][0]["dois"])
        self.assertIsNone(data["entries"][0]["number"])
        self.assertIn("范围", "".join(data["issues"]))
        self.assertNotIn("引文 3 未找到", "".join(data["issues"]))


if __name__ == "__main__":
    unittest.main()
