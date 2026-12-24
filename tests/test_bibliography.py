"""合成文献库、纯内存 DOCX 构件及本地临时输出。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import guard as G
from tools import Bibliography as B

BIB = r"""
% Synthetic records
@article{k1,
    title = {{CFD} tests \& notes},
    author = {Doe, Jane and {Flow and Heat Group}},
    year = 2023, journal = "Example Journal", volume = {4}, number = {2},
    pages = {10--20}, doi = {https://doi.org/10.5555/X01}
}
"""
RIS = """TY  - JOUR
TI  - 合成文献
AU  - 作者一
AU  - 作者二
JO  - 合成期刊
PY  - 2021/02/01
SP  - 1
EP  - 4
DO  - 10.5555/Z03
ER  -
"""
CSL = [{"type": "book", "id": "example", "title": "Synthetic",
        "author": [{"family": "Lee", "given": "Y."}], "DOI": "10.5555/Z02",
        "issued": {"date-parts": [[2020, 1, 2]]}}]


def document(*texts):
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = "".join(f"<w:p><w:r><w:t>{v}</w:t></w:r></w:p>" for v in texts)
    return f'<w:document xmlns:w="{w}"><w:body>{body}</w:body></w:document>'.encode()


class LibraryTest(unittest.TestCase):
    def test_parse_and_convert(self):
        bib = B.parse_library(BIB, ".bib", 1)
        ris = B.parse_library(RIS, ".ris", 2)
        csl = B.parse_library(json.dumps(CSL), ".json", 3)
        self.assertEqual("CFD tests & notes", bib[0]["title"])
        self.assertEqual(["Doe, Jane", "Flow and Heat Group"], bib[0]["authors"])
        self.assertEqual("10.5555/X01", bib[0]["doi"])
        self.assertEqual("1-4", ris[0]["pages"])
        self.assertEqual(["Lee, Y."], csl[0]["authors"])
        rows = bib + ris + csl
        for name, text in B.exports(rows).items():
            parsed = B.parse_library(text, Path(name).suffix, 1)
            for key in ("title", "authors", "doi", "year", "journal", "volume", "issue", "pages"):
                self.assertEqual([r[key] for r in rows], [r[key] for r in parsed], name + key)

    def test_compare_and_ambiguity(self):
        rows = B.parse_library(BIB, ".bib", 1) + B.parse_library(RIS, ".ris", 2)
        xml = document("See [1,2] and [1].", "References",
                       "[1] Doe. (2022). Old. 5(2):10-12. doi: 10.5555/x01",
                       "[2] doi: 10.5555/Z03", "[3] No DOI", "[4] doi: 10.5555/unknown")
        result = B.compare(xml, rows)
        items = result["comparisons"]
        self.assertEqual(2, items[0]["citation_count"])
        changes = {s["field"]: s for s in items[0]["suggestions"]}
        self.assertEqual("2022", changes["year"]["before"])
        self.assertEqual("2023", changes["year"]["after"])
        self.assertEqual("L3", changes["volume"]["level"])
        self.assertEqual("L2", items[1]["suggestions"][0]["level"])
        self.assertFalse(items[2]["suggestions"] or items[3]["suggestions"])
        self.assertEqual([], B.compare(xml, rows + rows)["comparisons"][0]["suggestions"])
        same = document("References", "[1] doi: 10.5555/x01", "[2] doi: 10.5555/X01")
        self.assertTrue(all(not r["suggestions"] for r in B.compare(same, rows)["comparisons"]))

    def test_reject_unsafe_input(self):
        for kind, payload in ((".bib", "@preamble{42}"), (".bib", r"@article{k,title={\input{a}}}"),
                              (".bib", "@article{a,title=s # x}"), (".bib", "@article{x,title={x}"),
                              (".ris", "TY  - JOUR\nTI  - broken"), (".json", '[{"id":1,"id":2}]'),
                              (".json", '[{"title":"x\\\\input{z}"}]'), (".json", '{"title":"n"}')):
            with self.subTest(kind=kind, payload=payload):
                with self.assertRaises(ValueError):
                    B.parse_library(payload, kind, 1)

    def test_full_run_and_existing_output(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            bib = base / "synthetic.bib"
            bib.write_text(BIB, encoding="utf-8")
            source = base / "synthetic.docx"
            G.archive({G.DOC: document("References", "[1] doi: 10.5555/X01"),
                       "[Content_Types].xml": b"<Types/>", "word/styles.xml": b"<styles/>"}, source)
            initial = source.read_bytes()
            result = base / "fresh"
            B.run([bib], result, source)
            report = json.loads((result / "review.json").read_text(encoding="utf-8"))
            self.assertEqual("L2", report["comparisons"][0]["suggestions"][0]["level"])
            self.assertEqual(5, len(list(result.iterdir())))
            self.assertEqual(initial, source.read_bytes())
            self.assertEqual(BIB, bib.read_text(encoding="utf-8"))
            with self.assertRaises(ValueError):
                B.run([bib], result, source)
            self.assertEqual(initial, source.read_bytes())


if __name__ == "__main__":
    unittest.main()
