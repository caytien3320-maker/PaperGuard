"""本地合成 DOCX 盲审副本测试。只使用临时目录。"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from core import guard as G
from tools import BlindCopy as B


class BlindCopyTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = self.root = Path(work.name)
        self.src, self.out = root/"synthetic.docx", root/"review.docx"
        self.config, self.plan, self.report = root/"rules.json", root/"plan.json", root/"result.json"
        self.cfg = {
            "metadata": ["creator", "lastModifiedBy", "Company"],
            "replacements": [
                {"name": "蓝舟", "replacement": "匿名作者", "part": G.DOC, "paragraphs": list(range(1, 10))},
                {"name": "Alex Doe", "replacement": "Anonymous", "part": "word/header1.xml", "paragraphs": [1]},
            ],
        }
        self.save_rules()
        ns = f'xmlns:w="{G.W[1:-1]}" xmlns:m="{G.M[1:-1]}"'
        self.parts = {
            "[Content_Types].xml": b"<Types/>",
            "word/styles.xml": f'<w:styles {ns}/>'.encode(),
            "word/media/test.png": b"preserve-bytes",
            "docProps/core.xml": (
                f'<cp:coreProperties xmlns:cp="{B._CORE[1:-1]}" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                '<dc:creator>蓝舟</dc:creator><cp:lastModifiedBy>Alex Doe</cp:lastModifiedBy>'
                '<dc:title>测试稿件</dc:title></cp:coreProperties>').encode(),
            "docProps/app.xml": (
                f'<Properties xmlns="{B._APP[1:-1]}"><Company>测试大学</Company><Manager>保留</Manager></Properties>').encode(),
            "word/header1.xml": (f'<w:hdr {ns}><w:p><w:r><w:t>Alex Doe and Alex Does.</w:t></w:r></w:p></w:hdr>').encode(),
            G.DOC: f'''<w:document {ns}><w:body>
            <w:p><w:r><w:t>作者蓝</w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>舟与蓝舟。</w:t></w:r></w:p>
            <w:p><w:hyperlink w:anchor="anchor"><w:r><w:t>蓝舟</w:t></w:r></w:hyperlink></w:p>
            <w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r></w:p>
            <w:p><w:r><w:t>蓝舟</w:t></w:r></w:p>
            <w:p><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>
            <w:p><w:r><w:t>蓝舟</w:t></w:r><m:oMath><m:r><m:t>0.500</m:t></m:r></m:oMath></w:p>
            <w:p><w:ins w:author="蓝舟"><w:r><w:t>蓝舟</w:t></w:r></w:ins></w:p>
            <w:tbl><w:tr><w:tc><w:p><w:r><w:t>蓝舟</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
            <w:p><w:r><w:t>350 K，0.500</w:t></w:r></w:p>
            <w:p><w:r><w:t>未授权段落蓝舟</w:t></w:r></w:p></w:body></w:document>'''.encode(),
        }
        G.archive(self.parts, self.src)

    def save_rules(self):
        self.config.write_text(json.dumps(self.cfg, ensure_ascii=False), encoding="utf-8")

    def scan(self):
        return B.run("scan", self.src, self.plan, rules=self.config)

    def copy(self, authorize=True):
        return B.run("copy", self.src, self.report, rules=self.config, plan=self.plan, out=self.out, authorize=authorize)

    def test_scan_copy_protected_and_fingerprint(self):
        original = self.src.read_bytes()
        with patch("socket.socket", side_effect=AssertionError("不允许联网")):
            scan = self.scan()
            self.assertFalse(self.out.exists())
            self.assertEqual(scan["proposed_count"], 6)
            self.assertEqual(sum("跳过" in x["status"] for x in scan["scope"]), 7)
            result = self.copy()
        self.assertTrue(result["verified_scope"])
        self.assertTrue(result["possible_residuals"])
        self.assertEqual(self.src.read_bytes(), original)
        self.assertEqual(G.fingerprint(self.out), result["output_sha256"])
        out = G.package(self.out)
        self.assertEqual(out["word/media/test.png"], b"preserve-bytes")
        self.assertIn("Anonymous and Alex Does.", out["word/header1.xml"].decode())
        self.assertIn("保留", out["docProps/app.xml"].decode())
        self.assertNotIn("测试大学", out["docProps/app.xml"].decode())
        self.assertNotIn("蓝舟", out["docProps/core.xml"].decode())
        self.assertIn("测试稿件", out["docProps/core.xml"].decode())
        root = G.xml(out[G.DOC])
        orig = G.xml(self.parts[G.DOC])
        self.assertEqual("".join(t.text or "" for t in next(root.iter(G.W+"p")).iter(G.W+"t")), "作者匿名作者与匿名作者。")
        self.assertIsNotNone(next(root.iter(G.W+"b"), None))
        self.assertEqual([B.E.tostring(x) for x in list(root.iter(G.W+"p"))[1:]],
                         [B.E.tostring(x) for x in list(orig.iter(G.W+"p"))[1:]])
        for report in (self.report, self.plan):
            content = report.read_text("utf8")
            for value in ("蓝舟", "Alex Doe", "测试大学", self.src.name):
                self.assertNotIn(value, content)

    def test_no_authorization_no_copy(self):
        self.scan()
        with self.assertRaises(B.Refused):
            self.copy(False)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.report.exists())

    def test_new_plan_required_after_source_changes(self):
        self.scan()
        with ZipFile(self.src, "a") as z:
            z.writestr("docProps/item.xml", "<meta/>")
        with self.assertRaises(B.Refused):
            self.copy()
        self.assertFalse(self.out.exists())

    def test_changed_rules_rejected(self):
        self.scan()
        self.cfg["metadata"].append("Manager")
        self.save_rules()
        with self.assertRaises(B.Refused):
            self.copy()
        self.assertFalse(self.out.exists())

    def test_no_overwrite_or_report_collision(self):
        self.scan()
        self.out.write_bytes(b"keep")
        with self.assertRaises(B.Refused):
            self.copy()
        self.assertEqual(self.out.read_bytes(), b"keep")
        with self.assertRaises(B.Refused):
            self.scan()
        with self.assertRaises(B.Refused):
            B.run("copy", self.src, self.report, rules=self.config, plan=self.plan, out=self.src, authorize=True)

    def test_unapproved_diff_detected(self):
        self.scan()
        real = G.archive

        def changed(pkg, where):
            other = dict(pkg)
            other[G.DOC] = pkg[G.DOC].replace(b"350 K", b"530 K")
            real(other, where)

        with patch.object(G, "archive", side_effect=changed), self.assertRaises(B.Refused):
            self.copy()
        self.assertFalse(self.out.exists())
        self.assertFalse(self.report.exists())

    def test_plain_scan_no_config(self):
        result = B.run("scan", self.src, self.plan)
        self.assertFalse(result["scope"])
        self.assertTrue(result["before"])

    def test_cli_with_offline_guard(self):
        command = [sys.executable, "-X", "utf8", "-B", str(Path(B.__file__).resolve())]
        for args, expected in [
            (["scan", self.src, "--rules", self.config, "--report", self.plan], 0),
            (["copy", self.src, "--rules", self.config, "--plan", self.plan,
              "--out", self.out, "--report", self.report], 2),
            (["copy", self.src, "--rules", self.config, "--plan", self.plan,
              "--out", self.out, "--report", self.report, "--authorize"], 0),
        ]:
            proc = subprocess.run(command+args, capture_output=True, encoding="utf8", timeout=12)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            self.assertNotIn("蓝舟", proc.stdout+proc.stderr)
        self.assertEqual(json.loads(self.report.read_text("utf8"))["output_sha256"], G.fingerprint(self.out))


if __name__ == "__main__":
    unittest.main()
