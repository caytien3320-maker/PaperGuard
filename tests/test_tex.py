"""Synthetic TeX tests. No compiler, plugin or model is invoked."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import TeXLayout as tex

FRONT = r"""\documentclass[12pt]{ctexart}
\usepackage{amsmath,graphicx}
\title{传热试验 50\%}
\date{\today}
\addbibresource{refs/local.bib}
% \begin{document}
"""
BODY = r"""\begin{document}
非模板文字，精度为 0.500，温度为 350 K。\cite{key:2025}
\begin{equation} Q = h A \Delta T \end{equation}
\includegraphics[width=0.75\linewidth]{fig/a.png}
\bibliography{refs/local}
\end{document}
% 原始结尾"""
SCHOOL = r"""\documentclass[11pt,a4paper]{article}
\usepackage{graphicx}
\title{模板秘密样文}
\usepackage[
margin=2cm, % 模板批注
headheight=9pt
]{geometry}
\geometry{
top=25mm, bottom=1in
}
\begin{document}
不可转入正文
\end{document}
"""


class TeXLayoutTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.src,self.tmpl,self.target = [self.folder/n for n in ("原稿.tex","模板.tex","排版稿.tex")]
        self.raw = b"\xef\xbb\xbf"+(FRONT+BODY).replace("\n","\r\n").encode()
        self.src.write_bytes(self.raw)
        self.tmpl.write_bytes(SCHOOL.encode())

    def run_case(self):
        return tex.apply_layout(self.src,self.tmpl,self.target)

    def test_preview_and_exact_content(self):
        p = tex.apply_layout(self.src,self.tmpl)
        self.assertFalse(p["written"])
        self.assertFalse(self.target.exists())
        self.assertIn("非白名单",str(p["issues"]))
        self.assertNotIn("模板秘密",str(p))
        result = self.run_case()
        self.assertFalse(result["compiled"])
        self.assertEqual(result["settings"],dict(paper="a4paper",left="2cm",right="2cm",top="25mm",bottom="1in"))
        expected = (FRONT+"\\usepackage{geometry}\n"
                    "\\geometry{a4paper,left=2cm,right=2cm,top=25mm,bottom=1in}\n"+BODY)
        self.assertEqual(self.target.read_bytes(),b"\xef\xbb\xbf"+expected.replace("\n","\r\n").encode())
        self.assertEqual(self.src.read_bytes(),self.raw)
        self.assertEqual(self.tmpl.read_bytes(),SCHOOL.encode())
        self.assertEqual(result["body_sha256"],tex.guard.digest(BODY.replace("\n","\r\n").encode()))
        self.assertEqual(result["output_sha256"],tex.guard.fingerprint(self.target))
        again = tex.apply_layout(self.target,self.tmpl)
        self.assertFalse(again["inserted"])

    def test_reuses_existing_geometry(self):
        self.src.write_bytes((FRONT+r"\usepackage[left=1cm]{geometry}"+"\n"+BODY).encode())
        self.assertEqual(len(self.run_case()["inserted"]),1)
        self.assertEqual(self.target.read_text(encoding="utf-8").count(r"{geometry}"),1)

    def test_no_overwrite_even_with_hardlink(self):
        os.link(self.src,self.target)
        with self.assertRaises(ValueError):
            self.run_case()
        self.assertEqual(self.target.read_bytes(),self.raw)
        for path in (self.src,self.tmpl,self.folder/"copy.txt"):
            with self.assertRaises(ValueError):
                tex.apply_layout(self.src,self.tmpl,path)
        elsewhere=self.folder/"different"
        elsewhere.mkdir()
        with self.assertRaises(ValueError):
            tex.apply_layout(self.src,self.tmpl,elsewhere/"copy.tex")
        with self.assertRaises(ValueError):
            tex.apply_layout(self.src,self.target)
        self.assertEqual(self.src.read_bytes(),self.raw)

    def test_reject_untrusted_or_ambiguous_templates(self):
        for bad in (r"\immediate\write18{blocked}",r"\newcommand{\demo}{x}",
                    r"\catcode37=12",r"\input{not-read}",r"\geometry{margin=\bad}",
                    r"\geometry{margin=2cm}\input{bad}",r"\geometry{margin=100cm}",
                    r"\geometry{left=110mm,right=110mm}",r"\geometry{top=nan}",
                    r"\geometry{landscape}",r"\geometry{top=2cm" ):
            with self.subTest(case=bad):
                self.tmpl.write_bytes(SCHOOL.replace(r"\begin{document}",bad+"\n"+r"\begin{document}").encode())
                with self.assertRaises(ValueError):
                    self.run_case()
                self.assertFalse(self.target.exists())

    def test_unsupported_source_structure(self):
        for text in (FRONT,FRONT+BODY+BODY,FRONT+BODY.replace(r"\end{document}",""),
                     FRONT+BODY.replace("非模板",r"\input{secret}"),
                     FRONT+BODY.replace("非模板",r"\newgeometry{left=9cm}"),
                     FRONT+BODY.replace("非模板",r"\write18{blocked}"),
                     FRONT+BODY.replace("非模板","^^41"), FRONT+r"\usepackage[scale=0.8]{geometry}"+"\n"+BODY):
            with self.subTest(text=text[-30:]):
                self.src.write_bytes(text.encode())
                with self.assertRaises(ValueError):
                    self.run_case()
                self.assertFalse(self.target.exists())
        self.src.write_bytes(b"\xff\xfe\x00")
        with self.assertRaises(ValueError):
            self.run_case()

    def test_no_settings_and_publish_fail_closed(self):
        self.tmpl.write_bytes((FRONT+BODY).encode())
        with self.assertRaises(ValueError):
            self.run_case()
        self.tmpl.write_bytes(SCHOOL.encode())
        with patch.object(tex.guard,"fingerprint",return_value="changed"):
            with self.assertRaises(ValueError):
                self.run_case()
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.folder.glob("*.bin")))
        self.assertEqual(self.src.read_bytes(),self.raw)


if __name__ == "__main__":
    unittest.main(verbosity=2)
