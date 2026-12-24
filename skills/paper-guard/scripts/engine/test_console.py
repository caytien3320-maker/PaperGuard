"""在包含 console.py、core/ 和 examples/ 的独立副本运行。只用合成样稿。"""
import io
import json
import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import console as C


class Terminal(io.StringIO):
    def isatty(self):
        return True


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(folder)
        self.doc = self.root / "单栏 原稿.docx"
        self.pdf = self.root / "双栏 样刊.pdf"
        self.other = self.root / "另一份.docx"
        self.out = self.root / "测试输出"
        for path, example in ((self.doc, "单栏原稿.docx"), (self.pdf, "双栏样刊.pdf"),
                              (self.other, "示例模板.docx")):
            shutil.copyfile(C.ROOT / "examples" / example, path)

    def invoke(self, skill, answers):
        with (patch("sys.stdin", Terminal()), patch("sys.stdout", Terminal()) as out,
              patch("sys.stderr", Terminal()), patch("builtins.input", side_effect=answers)):
            code = C.main(["--skill", skill])
        return code, out.getvalue()

    def report(self, folder):
        reports = list(folder.glob("PG-*/核验记录.json"))
        self.assertEqual(1, len(reports))
        return reports[0].parent, json.loads(reports[0].read_text(encoding="utf-8"))

    def test_all_skills_are_routed(self):
        self.assertEqual(19, len(C.SKILLS))
        for i, key in enumerate(list(C.SKILLS)[1:], 1):
            with patch("builtins.input", return_value=str(i)), patch("sys.stdout", Terminal()):
                self.assertEqual(key, C.choose_skill())
        for name, checks in C.CHECKS.items():
            with self.subTest(name=name):
                inputs = (["1"] if name == "paper-table" else []) + [str(self.doc)]
                if name == "paper-review":
                    inputs += [""]
                with patch("console.engine.process", return_value={"ok": True, "summary": "ok"}) as process:
                    code, output = self.invoke(name, inputs + ["", str(self.out), "执行"])
                    self.assertEqual(0, code, output)
                    req = process.call_args.args[0]
                    self.assertEqual(("check", "S0", checks), (req["action"], req["privacy"], req["checks"]))
                    self.assertFalse(req["refs"])
        self.assertEqual(0, self.invoke("paper-privacy", [])[0])

    def test_quoted_chinese_format_and_resume(self):
        guide = self.root / "本地 指南.txt"
        guide.write_text("Manuscript formatting\nManuscript text should be double-spaced.", encoding="utf-8")
        source = self.doc.read_bytes()
        args = ["1", f'“{self.doc}”', f'"{self.pdf}"', "PLOS ONE", f"'{guide}'",
                "", "", "y", "", "", str(self.out), "执行"]
        status, output = self.invoke("paper-guard", args)
        self.assertEqual(0, status, output)
        folder, record = self.report(self.out)
        self.assertEqual(2, record["submission"]["sample_columns"])
        self.assertEqual(1, record["submission"]["output_columns"])
        self.assertEqual("PLOS ONE", record["submission"]["journal"])
        self.assertTrue(record["validation"]["ok"])
        self.assertEqual("S0", record["privacy"])
        self.assertFalse(record["authorization"]["L1"])
        self.assertEqual(source, self.doc.read_bytes())
        recovered = self.root / "恢复结果"
        status, output = self.invoke("paper-recovery", [str(folder / "恢复.json"), str(self.doc),
                                                        str(self.pdf), str(recovered), "执行"])
        self.assertEqual(0, status, output)
        self.assertTrue(self.report(recovered)[1]["validation"]["ok"])
        self.assertEqual(source, self.doc.read_bytes())

    def test_template_pdf_readonly_and_docx_profile(self):
        code, text = self.invoke("paper-template", [str(self.pdf)])
        self.assertEqual(0, code, text)
        self.assertIn("双栏", text)
        self.assertFalse(self.out.exists())
        code, text = self.invoke("paper-template", [str(self.other), "y", str(self.out), "执行"])
        self.assertEqual(0, code, text)
        self.assertTrue((self.report(self.out)[0] / "模板规则.json").is_file())

    def test_compare_document(self):
        code, text = self.invoke("paper-compare", [str(self.doc), str(self.other), str(self.out), "执行"])
        self.assertEqual(0, code, text)
        self.assertEqual("compare", self.report(self.out)[1]["action"])

    def test_reference_scope_and_table_scope(self):
        for name, args, opts in (
                ("paper-reference", [str(self.doc), "", "", "", "y", "", "", str(self.out), "执行"],
                 dict(onlyrefs=True, refs=True, square=True, checks=["references"])),
                ("paper-table", ["2", str(self.doc), "", "", "", "", "", "", "", str(self.out), "执行"],
                 dict(onlyrefs=False, refs=False, three=True, checks=["table"]))):
            with patch("console.engine.process", return_value={"summary": "ok", "ok": True}) as process:
                code, output = self.invoke(name, args)
                self.assertEqual(0, code, output)
                self.assertEqual(["journal", "format"], [x.args[0]["action"] for x in process.call_args_list])
                self.assertTrue(opts.items() <= process.call_args.args[0].items())

    def test_figure_selection(self):
        with patch("console.engine.process", return_value={"summary": "ok", "ok": True}) as process:
            for select, action, resample in (("1", "figures", False), ("2", "export", False), ("3", "export", True)):
                code, text = self.invoke("paper-figure", [str(self.doc), select, "600", "", str(self.out), "执行"])
                self.assertEqual(0, code, text)
                req = process.call_args.args[0]
                self.assertEqual((action, resample, 600), (req["action"], req["resample"], req["dpi"]))

    def test_cancel_and_recheck_changed_source(self):
        args = [str(self.doc), "", "", "", "", "", "", "", "", str(self.out)]
        status, text = self.invoke("paper-format", args + [""])
        self.assertEqual(1, status, text)
        self.assertFalse(self.out.exists())
        def changed():
            yield from args
            self.doc.write_bytes(b"TEST CHANGED")
            yield "执行"
        status, text = self.invoke("paper-format", changed())
        self.assertEqual(2, status, text)
        self.assertIn("材料已变化", text)
        self.assertFalse(self.out.exists())

    def test_program_output_and_unsafe_arguments_refused(self):
        with patch("builtins.input", side_effect=[str(C.ROOT), str(self.out)]), patch("sys.stdout", Terminal()):
            self.assertEqual(str(self.out), C.output_folder(str(self.doc)))
        with patch("sys.stdin", io.StringIO()), patch("sys.stdout", io.StringIO()) as stdout:
            self.assertEqual(2, C.main(["--skill", "paper-format"]))
            self.assertEqual(2, C.main(["--skill", "paper-format", "SYNTHETIC.docx"]))
            self.assertNotIn("SYNTHETIC.docx", stdout.getvalue())
        self.assertEqual(str(self.doc), C.unquote(f"& '{self.doc}'"))

    def test_interactive_pause_only(self):
        script = str(C.ROOT / "console.py")
        for args, expected in ((["--skill", "paper-privacy"], 1), (["--help"], 0), (["--self-test"], 0)):
            with (patch.object(sys, "argv", [script, *args]), patch("sys.stdin", Terminal()),
                  patch("sys.stderr", Terminal()), patch("sys.stdout", Terminal()),
                  patch("builtins.input", return_value="") as prompt, self.assertRaises(SystemExit) as result):
                runpy.run_path(script, run_name="__main__")
            self.assertEqual(0, result.exception.code)
            self.assertEqual(expected, prompt.call_count)
            if expected:
                self.assertIn("回车", prompt.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
