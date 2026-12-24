"""单栏投稿端到端回归。只使用项目自带合成样本，在独立临时目录运行。"""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from lxml import etree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import guard as G, main, manuscript

W = G.W
EXAMPLES = ROOT/"examples"
PAPER = EXAMPLES/"单栏原稿.docx"
SAMPLE = EXAMPLES/"双栏样刊.pdf"
UNKNOWN = EXAMPLES/"合成论文.docx"
TEMPLATE = EXAMPLES/"示例模板.docx"
WORK = ROOT.parent.parent/"work"


def current(root):
    """独立枚举有效节，不把历史快照当作正文的当前栏。"""
    body = root.find(W+"body")
    return body.findall(f"{W}p/{W}pPr/{W}sectPr") + body.findall(W+"sectPr")


def visible(pkg):
    return {name: ["".join(x.text or "" for x in p.iter(W+"t", G.M+"t"))
                   for p in G.xml(pkg[name]).iter(W+"p")] for name in G.parts(pkg)}


def canonical(node):
    return ET.tostring(node, method="c14n")


class SubmissionIntegration(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        place = WORK if WORK.is_dir() else None
        self.work = Path(stack.enter_context(TemporaryDirectory(prefix="pg-submission-", dir=place)))
        self.out = self.work/"results"
        for name in ("socket.socket", "socket.getaddrinfo", "subprocess.Popen"):
            stack.enter_context(patch(name, side_effect=AssertionError("不可联网或执行外部程序")))
        self.fps = {p: G.fingerprint(p) for p in (PAPER, SAMPLE, UNKNOWN, TEMPLATE)}
        self.addCleanup(self.compare_inputs)

    def compare_inputs(self):
        for p, digest in self.fps.items():
            self.assertEqual(G.fingerprint(p), digest)

    def execute(self, action, src=PAPER, **options):
        return main.process({"action": action, "input": str(src), "out": str(self.out),
                             "privacy": "S0", **options})

    def formatted(self, src=PAPER, **options):
        result = self.execute("format", src, **options)
        self.assertTrue(result["ok"], result.get("summary"))
        target, folder = Path(result["result"]), Path(result["folder"])
        self.assertEqual(target.parent, folder)
        self.assertTrue(folder.is_relative_to(self.out))
        record = json.loads((folder/"核验记录.json").read_text("utf8"))
        self.assertEqual(record["source_fp"], G.fingerprint(src))
        self.assertEqual(record["output_fp"], G.fingerprint(target))
        self.assertEqual(result["journal"], record["submission"]["journal"])
        self.assertEqual(result["official"], record["submission"]["official"])
        self.assertTrue(record["validation"]["ok"])
        if not options.get("onlyrefs"):
            self.assertEqual(record["validation"]["layout"]["columns"], 1)
            self.assertEqual(manuscript.detect(target)["columns"], 1)
        return G.package(target), record

    def fixture(self, source, name, edit):
        pkg = G.package(source)
        x = G.xml(pkg[G.DOC])
        edit(x)
        pkg[G.DOC] = ET.tostring(x, encoding="UTF-8", xml_declaration=True, standalone=True)
        dest = self.work/name
        G.archive(pkg, dest)
        self.fps[dest] = G.fingerprint(dest)
        return dest

    def multiple(self):
        def edit(root):
            body = root.find(W+"body")
            boundary = ET.Element(W+"p")
            sec = ET.SubElement(ET.SubElement(boundary, W+"pPr"), W+"sectPr")
            ET.SubElement(sec, W+"cols", {W+"num": "2", W+"space": "360"})
            body.insert(4, boundary)
            section = body.find(W+"sectPr")
            cols = section.find(W+"cols")
            cols.attrib.update({W+"num": "2", W+"equalWidth": "0", W+"sep": "1"})
            ET.SubElement(cols, W+"col", {W+"w": "3700", W+"space": "440"})
            ET.SubElement(cols, W+"col", {W+"w": "4700"})
            change = ET.SubElement(section, W+"sectPrChange", {W+"id": "1", W+"author": "Demo"})
            old = ET.SubElement(change, W+"sectPr")
            ET.SubElement(old, W+"cols", {W+"num": "3", W+"space": "480"})
            ET.SubElement(ET.SubElement(body.findall(W+"p")[6], W+"r"), W+"br", {W+"type": "column"})
        return self.fixture(PAPER, "mixed.docx", edit)

    def test_journal_preview_no_files(self):
        preview = self.execute("journal", template=str(SAMPLE))
        self.assertFalse(self.out.exists())
        self.assertEqual(preview["journal"], "PLOS ONE")
        self.assertTrue(preview["official"].startswith("https://journals.plos.org/"))
        plan = preview["submission"]
        self.assertEqual((plan["source_columns"], plan["sample_columns"], plan["output_columns"]), (1, 2, 1))
        self.assertEqual(plan["guide_rules"]["line_numbers"], "continuous")
        self.assertTrue(plan["confirmed"])
        self.assertIn("单栏", "\n".join(preview["lines"]))
        self.assertIn("双栏", "\n".join(preview["lines"]))
        serialized = json.dumps(preview, ensure_ascii=False)
        for phrase in ("Temperature along a simulated", "Mira Vale", "Avery Fen", "Sampling a light signal"):
            self.assertNotIn(phrase, serialized)

    def test_pdf_never_converts_author_copy_to_two_columns(self):
        after, entry = self.formatted(template=str(SAMPLE), refs=False)
        before = G.package(PAPER)
        self.assertEqual(visible(before), visible(after))
        self.assertEqual({k: v for k,v in before.items() if k.startswith("word/media/")},
                         {k: v for k,v in after.items() if k.startswith("word/media/")})
        self.assertNotIn(b"Sampling a light signal", after[G.DOC])
        self.assertIn(b"0.500", after[G.DOC])
        self.assertIn(b"350 K", after[G.DOC])
        self.assertEqual(entry["submission"]["sample_columns"], 2)
        self.assertEqual(entry["template_fp"], G.fingerprint(SAMPLE))
        root = G.xml(after[G.DOC])
        sec = current(root)[0]
        self.assertEqual(sec.find(W+"lnNumType").get(W+"restart"), "continuous")
        self.assertEqual(sec.find(W+"cols").get(W+"num"), "1")
        method = next(p for p in root.iter(W+"p") if "We placed five" in "".join(p.itertext()))
        self.assertEqual(method.find(f"{W}pPr/{W}spacing").get(W+"line"), "480")

    def test_detect_from_manuscript_only(self):
        preview = self.execute("journal")
        self.assertEqual(preview["journal"], "PLOS ONE")
        self.assertIsNone(preview["submission"]["sample_columns"])
        result, record = self.formatted(refs=False)
        self.assertIsNone(record["template_fp"])
        self.assertEqual(record["submission"]["guide_rules"]["line_spacing"], 2.0)
        self.assertEqual(visible(result), visible(G.package(PAPER)))

    def test_no_journal_no_template_preserves_original(self):
        preview = self.execute("journal", UNKNOWN)
        self.assertFalse(preview["journal"])
        self.assertFalse(preview["official"])
        after, record = self.formatted(UNKNOWN, refs=False)
        self.assertFalse(record["submission"]["confirmed"])
        self.assertFalse(record["submission"]["guide_rules"])
        self.assertEqual(visible(after), visible(G.package(UNKNOWN)))
        self.assertEqual(record["validation"]["before"], record["validation"]["after"])

    def test_sample_is_only_available_target(self):
        preview = self.execute("journal", UNKNOWN, template=str(SAMPLE))
        self.assertEqual(preview["journal"], "PLOS ONE")
        self.assertTrue(preview["submission"]["confirmed"])
        self.assertEqual(preview["submission"]["source_columns"], 1)
        self.assertEqual(preview["submission"]["sample_columns"], 2)

    def test_typed_issn_and_unconfirmed_catalog_entry(self):
        for value in ("1932-6203", "19326203", "ISSN 1932-6203", "ISSN:1932-6203"):
            with self.subTest(value=value):
                result = self.execute("journal", UNKNOWN, journal=value)
                self.assertEqual(result["journal"], "PLOS ONE")
                self.assertTrue(result["submission"]["confirmed"])
                self.assertEqual(result["submission"]["guide_rules"]["line_spacing"], 2.0)
        electronic = self.execute("journal", UNKNOWN, journal="eISSN 1476-4687")
        self.assertEqual(electronic["journal"], "Nature")
        result = self.execute("journal", UNKNOWN, journal="0017-9310")
        self.assertIn("Heat and Mass Transfer", result["journal"])
        self.assertFalse(result["submission"]["confirmed"])
        self.assertFalse(result["submission"]["guide_rules"])
        self.assertTrue(result["official"].startswith("https://"))

    def test_conflicting_candidates_and_explicit_override(self):
        def conflict(x):
            marker = next(n for n in x.iter(W+"t") if n.text == "Submitted to: PLOS ONE")
            marker.text = "Submitted to: Nature"
        source = self.fixture(PAPER, "conflict.docx", conflict)
        ambiguous = self.execute("journal", source, template=str(SAMPLE))
        self.assertFalse(ambiguous["journal"])
        self.assertFalse(ambiguous["official"])
        self.assertCountEqual(ambiguous["choices"], ["Nature", "PLOS ONE"])
        self.assertFalse(ambiguous["submission"]["guide_rules"])
        selected = self.execute("journal", source, template=str(SAMPLE), journal="0028-0836")
        self.assertEqual(selected["journal"], "Nature")
        self.assertNotIn("line_numbers", selected["submission"]["guide_rules"])
        after, record = self.formatted(source, template=str(SAMPLE), journal="1932-6203", refs=False)
        self.assertEqual(record["submission"]["journal"], "PLOS ONE")
        self.assertEqual(visible(after), visible(G.package(source)))

    def test_multisection_preserves_revision_history_and_breaks(self):
        source = self.multiple()
        before = G.package(source)
        self.assertEqual(manuscript.detect(source)["sections"], [2, 2])
        after, record = self.formatted(source, refs=False)
        history = W+"sectPrChange"
        old, new = G.xml(before[G.DOC]), G.xml(after[G.DOC])
        self.assertEqual(visible(before), visible(after))
        self.assertEqual(canonical(next(old.iter(history))), canonical(next(new.iter(history))))
        self.assertEqual(len(current(new)), 2)
        for sec in current(new):
            cols = sec.find(W+"cols")
            self.assertEqual((cols.get(W+"num"), cols.get(W+"equalWidth"), len(cols)), ("1", "1", 0))
            self.assertNotIn(W+"sep", cols.attrib)
            self.assertEqual(sec.find(W+"lnNumType").get(W+"restart"), "continuous")
        self.assertEqual(record["validation"]["layout"]["explicit_sections"], 2)
        self.assertEqual(record["validation"]["layout"]["breaks"], 1)
        self.assertTrue(any("分栏符" in x for x in record["issues"]))

    def test_docx_template_columns_are_not_author_instructions(self):
        def double(x):
            current(x)[0].find(W+"cols").set(W+"num", "2")
        template = self.fixture(TEMPLATE, "double-template.docx", double)
        after, record = self.formatted(UNKNOWN, template=str(template), refs=False)
        self.assertEqual(visible(G.package(UNKNOWN)), visible(after))
        self.assertNotIn("cols", record["profile"]["page"])
        self.assertEqual(record["submission"]["output_columns"], 1)

    def test_mixed_source_sections_are_reported_without_overwriting_history(self):
        def first_single(root):
            current(root)[0].find(W+"cols").set(W+"num", "1")
        source = self.fixture(self.multiple(), "one-and-two.docx", first_single)
        self.assertEqual(manuscript.detect(source)["sections"], [1, 2])
        after, record = self.formatted(source, template=str(SAMPLE), refs=False)
        self.assertEqual(record["submission"]["source_columns"], 0)
        self.assertEqual([s.find(W+"cols").get(W+"num") for s in current(G.xml(after[G.DOC]))], ["1", "1"])
        self.assertEqual(visible(G.package(source)), visible(after))

    def test_only_references_preserves_sections(self):
        source = self.multiple()
        before = G.xml(G.package(source)[G.DOC])
        # 单独整理文献的范围优先于工作台中此前勾选的三线表选项。
        after, record = self.formatted(source, onlyrefs=True, square=True, three=True)
        edited = G.xml(after[G.DOC])
        self.assertIsNone(record["submission"]["output_columns"])
        self.assertEqual([canonical(s) for s in current(before)], [canonical(s) for s in current(edited)])
        self.assertEqual(canonical(next(before.iter(W+"tbl"))), canonical(next(edited.iter(W+"tbl"))))
        self.assertNotIn("layout", record["validation"])
        self.assertIn("[1] Vale", "".join(edited.itertext()))

    def test_corrupted_columns_blocked_on_reread(self):
        write = G.archive
        def wrong_columns(pkg, path):
            changed = dict(pkg)
            root = G.xml(changed[G.DOC])
            current(root)[0].find(W+"cols").set(W+"num", "2")
            changed[G.DOC] = ET.tostring(root)
            write(changed, path)
        with patch.object(G, "archive", side_effect=wrong_columns):
            result = self.execute("format", template=str(SAMPLE))
        self.assertFalse(result["ok"])
        folder = Path(result["folder"])
        self.assertFalse(list(folder.glob("*.docx")))
        self.assertEqual(len(list(folder.glob("隔离-*.bin"))), 3)
        self.assertEqual(json.loads((folder/"未通过.json").read_text("utf8"))["status"], "阻断")

    def test_layout_is_checked_even_when_package_verification_succeeds(self):
        apply = main.S.apply
        def wrong_plan(*args, **kwargs):
            result = apply(*args, **kwargs)
            pkg = result[0]
            root = G.xml(pkg[G.DOC])
            current(root)[0].find(W+"cols").set(W+"num", "2")
            pkg[G.DOC] = ET.tostring(root)
            return result
        with patch.object(main.S, "apply", side_effect=wrong_plan):
            result = self.execute("format")
        self.assertFalse(result["ok"])
        self.assertFalse(list(Path(result["folder"]).glob("*.docx")))

    def test_fail_closed_on_bad_column_payload(self):
        def invalid(x):
            col = current(x)[0].find(W+"cols")
            ET.SubElement(col, W+"t").text = "synthetic unexpected content"
        path = self.fixture(PAPER, "bad-section.docx", invalid)
        with self.assertRaises(ValueError):
            self.execute("format", path)
        self.assertFalse(list(self.out.rglob("*.docx")))

    def test_private_mode_blocks_remote_inputs(self):
        for args in ({"journal": "https://example.invalid/private"},
                     {"template": "//remote.invalid/sample.pdf"}, {"privacy": "S1"}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.execute("journal", **args)


if __name__ == "__main__":
    unittest.main(verbosity=2)
