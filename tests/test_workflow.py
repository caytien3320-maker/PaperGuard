"""Offline PaperGuard workflows on synthetic fixtures. No user files are read.

Run with the application Python using -I -B -X utf8. PG_WORKFLOW_ROOT may
specify a trusted local parent for the generated evidence directories. The
unique run directory is retained. No cleanup is performed on adjacent files.
"""
from __future__ import annotations

import ctypes
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid
import zipfile

from docx import Document
from docx.shared import Mm
from lxml import etree
from PIL import Image
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from core import main as app, guard as G, review
from demo import example
from test_guard import corrupt

CLI = [sys.executable, "-I", "-B", "-X", "utf8"]
ENTRY = str(ROOT / "core" / "main.py")
CORRUPTIONS = ("350 K", "0.500", "math", "field", "image", "bookmark")
ALL = ",".join(["references", "figures", *review.LABELS])


def obj(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def peak_mb(proc):
    """OS peak working set of the CLI child while it still has a live handle."""
    if os.name != "nt":
        return None
    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_uint32), ("faults", ctypes.c_uint32),
                    ("peak", ctypes.c_size_t), ("tail", ctypes.c_size_t * 7)]
    counter = Counters()
    counter.cb = ctypes.sizeof(counter)
    ok = ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(int(proc._handle)), ctypes.byref(counter), counter.cb)
    return round(counter.peak / 1048576, 2) if ok else None


def altered_xml(pkg, name, change):
    part = G.xml(pkg[name])
    change(part)
    pkg[name] = etree.tostring(part)
    return pkg


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parent = Path(os.environ.get("PG_WORKFLOW_ROOT", tempfile.gettempdir()))
        parent.mkdir(exist_ok=True, parents=True)
        cls.stage = Path(tempfile.mkdtemp(prefix="PG-test-", dir=parent)).resolve()
        cls.source, cls.template = example(cls.stage / "合成输入")
        cls.pair = {p: (G.fingerprint(p), p.stat().st_mtime_ns) for p in [cls.source, cls.template]}
        cls.env = {k: v for k,v in os.environ.items()
                   if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PATH"}}
        cls.env.update({"TMP": str(cls.stage), "TEMP": str(cls.stage)})
        if os.name == "nt":
            cls.env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        print("Synthetic test directory:", cls.stage, flush=True)

    def setUp(self):
        self.out = self.stage / self._testMethodName
        self.out.mkdir()

    def tearDown(self):
        for path, previous in self.pair.items():
            self.assertEqual((G.fingerprint(path), path.stat().st_mtime_ns), previous)

    def req(self, **options):
        settings = {"input": str(self.source), "template": str(self.template),
                    "out": str(self.out), "action": "format", "checks": []}
        settings.update(options)
        return settings

    def cli(self, *args, ok=True, low=False, lines=None, dest=None):
        cmd = [*CLI, ENTRY, *map(str,args)]
        if args[0] != "bridge":
            cmd += ["--out", str(dest or self.out)]
        start = time.perf_counter()
        flags = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if low else 0
        peak = 0
        with subprocess.Popen(cmd, cwd=self.out, env=self.env, creationflags=flags,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              text=True, encoding="utf-8") as child:
            while True:
                peak = max(peak, peak_mb(child) or 0)
                try:
                    stdout, stderr = child.communicate(input=lines, timeout=.05)
                    break
                except subprocess.TimeoutExpired:
                    lines = None
                    if time.perf_counter() - start > 240:
                        child.kill()
                        child.communicate()
                        self.fail("Synthetic CLI task timed out")
        self.last_cli = {"seconds": round(time.perf_counter()-start, 3),
                         "peak_working_set_mib": peak or None, "exit": child.returncode}
        self.assertEqual(child.returncode, 0 if ok else 2, (stdout[-900:], stderr[-500:]))
        self.assertNotIn("Traceback", stderr)
        messages = [json.loads(line) for line in stdout.splitlines() if line.strip()]
        self.assertEqual(messages[-1]["ok"], ok)
        self.transcript = stdout + stderr
        return messages[-1]

    def helper(self, code, *args, expected=0):
        p = subprocess.run([*CLI, "-c", code, str(ROOT), *map(str,args)],
                           cwd=self.out, env=self.env, capture_output=True,
                           timeout=90, encoding="utf-8")
        self.assertEqual(p.returncode, expected, p.stderr[-600:])
        return p.stdout.strip()

    def test_T16_serial_scale_and_failure_isolation(self):
        """Serial, below-normal-priority CLI launches. Explicit breaks are not rendered pages."""
        jobs = self.out / "jobs"
        measured, previous = [], []
        for level, (sections, additions) in enumerate(((0,0), (75,16), (300,64))):
            source, template = example(self.out / f"scale{level}", large=sections)
            doc = Document(source)
            for i in range(additions):
                doc.add_page_break()
                buf = io.BytesIO()
                Image.new("RGB",(600,160),(i,77,141)).save(buf, format="PNG")
                buf.seek(0)
                doc.add_picture(buf, width=Mm(50.8))
            expanded = source.with_name("扩充稿.docx")
            with expanded.open("xb") as f:
                doc.save(f)
            initial = G.fingerprint(expanded)
            pkg = G.package(expanded)
            root = G.xml(pkg[G.DOC])
            if level == 1:
                bad = self.out / "故意无效.docx"
                bad.write_bytes(b"synthetic invalid archive")
                self.cli("format",bad,"--template",template,ok=False,low=True,dest=jobs)
                measured.append({"case":"invalid",**self.last_cli})
            result = self.cli("format", expanded, "--template", template, "--no-refs",
                              "--checks","figures", low=True,dest=jobs)
            folder, saved = Path(result["folder"]), Path(result["result"])
            detail = obj(folder / "核验记录.json")
            self.assertTrue(detail["validation"]["ok"])
            self.assertTrue(G.compare(pkg, G.package(saved))["ok"])
            self.assertEqual(len(detail["images"]), additions+2)
            self.assertEqual(G.fingerprint(expanded),initial)
            self.assertNotIn(folder, [p.parent for p,v in previous])
            for path,fp in previous:
                self.assertEqual(G.fingerprint(path),fp)
            previous.append((saved,G.fingerprint(saved)))
            measured.append({"case":level, "paragraphs":len(list(root.iter(G.W+"p"))),
                             "text_characters":sum(len(e.text or "") for e in root.iter(G.W+"t")),
                             "page_breaks":sum(e.get(G.W+"type")=="page" for e in root.iter(G.W+"br")),
                             "placements":len(detail["images"]),
                             "resources":sum(n.startswith("word/media/") for n in pkg),
                             "input_bytes":expanded.stat().st_size, **self.last_cli})
        self.assertEqual(len(list(jobs.glob("*/排版副本*.docx"))),3)
        (self.out/"scale.json").write_text(json.dumps(measured,indent=2),encoding="utf-8")
        print(json.dumps(measured),flush=True)

    def test_T17_interrupt_during_write_and_validated_resume(self):
        # A real disposable child exits halfway through writing its own synthetic candidate.
        self.helper("""
import sys, os, io, zipfile, json
sys.path.insert(0,sys.argv[1])
from core import main, guard
guard.offline()
def cut(pkg,path):
    b=io.BytesIO()
    with zipfile.ZipFile(b,'w') as z:
        for key, value in pkg.items():
            z.writestr(key,value)
    with path.open('xb') as f:
        f.write(b.getvalue()[:len(b.getvalue())//2])
        f.flush()
        os.fsync(f.fileno())
        os._exit(73)
guard.archive=cut
main.process(json.loads(sys.argv[2]))
""",json.dumps(self.req(snapshot=True,three=True,square=True)),expected=73)
        original_job, = self.out.glob("PG-*")
        self.assertFalse(list(original_job.glob("排版副本*.docx")))
        self.assertFalse(list(original_job.glob("待核验*.docx")))
        partial, = original_job.glob("*.bin")
        self.assertFalse(zipfile.is_zipfile(partial))
        snap = original_job/"恢复.json"
        self.assertTrue(snap.is_file())
        before = {p:G.fingerprint(p) for p in original_job.iterdir() if p.is_file()}
        result = self.cli("resume",snap,"--original",self.source,"--template",self.template)
        self.assertNotEqual(Path(result["folder"]),original_job)
        record = obj(Path(result["folder"])/"核验记录.json")
        self.assertEqual(record["privacy"],"S0")
        self.assertFalse(record["authorization"]["L1"])
        self.assertFalse(record["authorization"]["tables"])
        self.assertFalse(record["changes"])
        self.assertTrue(G.compare(G.package(self.source),G.package(result["result"]))["ok"])
        self.assertEqual({p:G.fingerprint(p) for p in original_job.iterdir() if p.is_file()},before)
        for key in ("原稿快照.docx","模板规则.json"):
            other = self.out/("damage-"+key)
            other.mkdir()
            for name in ("恢复.json","原稿快照.docx","模板规则.json"):
                shutil.copyfile(original_job/name,other/name)
            with (other/key).open("ab") as f:
                f.write(b"broken")
            self.cli("resume",other/"恢复.json","--original",self.source,
                     "--template",self.template,ok=False)
        for orig,tmpl in ((self.template,self.template),(self.source,self.source)):
            self.cli("resume",snap,"--original",orig,"--template",tmpl,ok=False)
        self.assertEqual(len(list(self.out.glob("PG-*/排版副本*.docx"))),1)

    def test_T17_restricted_resume_and_bridge_cancel(self):
        out = app.process(self.req(onlyrefs=True,snapshot=True))
        snap = Path(out["folder"])/"恢复.json"
        self.cli("resume",snap,"--original",self.source,"--template",self.template,ok=False)
        task = self.req(out=str(self.out/"cancel"))
        result = self.cli("bridge",ok=False,lines=json.dumps(task)+"\n"+"run\n"*4+"stop\n")
        self.assertIn("取消",result["summary"])
        self.assertFalse(list((self.out/"cancel").rglob("*.docx")))

    def test_T17_detect_source_template_or_candidate_replacement(self):
        for role in ("source","template","candidate"):
            with self.subTest(role=role):
                where = self.out/role
                where.mkdir()
                paper,template = example(where/"pair")
                def alter(label):
                    if "核对指纹" in label:
                        target = {"source":paper,"template":template}.get(role)
                        if target is None:
                            target, = where.glob("PG-*/待核验*.bin")
                        with target.open("ab") as f:
                            f.write(b"unexpected change in test fixture")
                with self.assertRaises(ValueError):
                    app.process(self.req(input=str(paper),template=str(template),out=str(where)),alter)
                self.assertFalse(list(where.glob("PG-*/*.docx")))

    def test_T18_S0_hooks_only_and_no_external_or_plugin_loading(self):
        # The socket constructor never connects. Other events are synthetic audit events;
        # they do not execute commands, resolve names, open a URL or contact a model.
        output = self.helper("""
import sys, socket, json
sys.path.insert(0,sys.argv[1])
from core import guard
guard.offline()
denied=[]
for event in ('socket.__new__','socket.connect','socket.getaddrinfo','subprocess.Popen',
              'os.system','os.startfile','webbrowser.open','os.exec','os.spawn'):
    try:
        if event=='socket.__new__':
            socket.socket().close()
        else:
            sys.audit(event,'synthetic')
    except PermissionError:
        denied.append(event)
print(json.dumps(denied))
""")
        self.assertEqual(len(json.loads(output)),9)
        for action in ("inspect","preview","format","check","export"):
            with self.assertRaisesRegex(ValueError,"S0"):
                app.process(self.req(action=action,privacy="S1"))
        for i,kind in enumerate(("external","plugin","macro","field")):
            pkg = G.package(self.source)
            if kind == "external":
                def add_external(root):
                    etree.SubElement(root,root.tag.replace("Relationships","Relationship"),
                                     Id="unsafe",Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
                                     TargetMode="External",Target="https://example.invalid/test-image")
                altered_xml(pkg,"word/_rels/document.xml.rels",add_external)
            elif kind == "field":
                pkg["word/footer1.xml"] = pkg["word/footer1.xml"].replace(b" PAGE ",b" INCLUDEPICTURE blocked ")
            else:
                pkg["word/activeX/control.xml" if kind=="plugin" else "word/vbaProject.bin"] = b"fixture"
            testfile = self.out/f"untrusted{i}.docx"
            G.archive(pkg,testfile)
            self.cli("format",testfile,"--template",self.template,ok=False)
        self.assertFalse(list(self.out.glob("PG-*/*.docx")))

    def test_T18_T19_marker_all_checks_no_model(self):
        marker = "PRIVATE_" + uuid.uuid4().hex
        pkg = G.package(self.source)
        def mark(root):
            node=next(root.iter(G.W+"t"))
            node.text = marker + " " + (node.text or "")
        altered_xml(pkg,G.DOC,mark)
        marked = self.out/"离线标记.docx"
        G.archive(pkg,marked)
        initial = G.fingerprint(marked)
        result = self.cli("format",marked,"--template",self.template,"--no-refs",
                          "--checks",ALL,"--excel")
        folder = Path(result["folder"])
        detail = obj(folder/"核验记录.json")
        self.assertEqual(detail["privacy"],"S0")
        self.assertTrue(detail["validation"]["ok"])
        self.assertEqual(len(detail["images"]),2)
        self.assertIn("本地模型",detail["review"]["coverage"])
        self.assertIn("停用",detail["review"]["coverage"])
        self.assertFalse(any(detail["authorization"].values()))
        self.assertFalse(detail["changes"])
        self.assertIn(marker.encode(),G.package(result["result"])[G.DOC])
        self.assertNotIn(marker,self.transcript)
        self.assertNotIn(marker,(folder/"核验报告.txt").read_text(encoding="utf-8-sig"))
        self.assertNotIn(marker,json.dumps(detail,ensure_ascii=False))
        report = PdfReader(folder/"核验报告.pdf")
        self.assertGreater(len(report.pages),0)
        self.assertNotIn(marker,"".join(p.extract_text() for p in report.pages))
        with zipfile.ZipFile(folder/"专项检查.xlsx") as workbook:
            self.assertIn("xl/workbook.xml",workbook.namelist())
            self.assertFalse(any(marker.encode() in workbook.read(n) for n in workbook.namelist()))
        self.assertFalse(list(self.out.rglob("*.log")))
        self.assertFalse(list(self.out.rglob("*.pyc")))
        checked = self.cli("check",marked,"--checks",ALL)
        self.assertFalse(checked["result"])
        self.assertFalse(list(Path(checked["folder"]).glob("*.docx")))
        original = self.cli("export",marked)
        images = list((Path(original["folder"])/"图件").glob("*"))
        self.assertEqual(len(images),1)
        self.assertEqual(images[0].read_bytes(),next(v for n,v in pkg.items() if n.startswith("word/media/")))
        scaled = self.cli("export",marked,"--resample","--dpi","300")
        folder = Path(scaled["folder"])
        images = sorted((folder/"图件").glob("*.png"))
        self.assertEqual(len(images),2)
        self.assertIn("插值",scaled["summary"])
        for target,width in zip(images,(1200,600)):
            with Image.open(target) as im:
                self.assertEqual(im.width,width)
        self.assertEqual(G.fingerprint(marked),initial)

    def test_T20_adjacent_files_existing_output_and_directory_link(self):
        endpoint = self.out/"other-owner"
        endpoint.mkdir()
        neighbor = self.out/"PG-20250101-000000-abcdef"
        neighbor.mkdir()
        sentinels = []
        for folder in (self.out,neighbor,endpoint):
            for name in ("核验报告.pdf","排版副本-请复核.docx","待核验-1.bin","恢复.json"):
                p = folder/name
                p.write_bytes(uuid.uuid4().bytes)
                sentinels.append((p,G.fingerprint(p)))
        link = self.out/"linked"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(endpoint),str(link))
        else:
            link.symlink_to(endpoint,target_is_directory=True)
        self.assertTrue(link.is_dir())
        self.cli("format",self.source,"--template",self.template,dest=link,ok=False)
        self.assertFalse(list(endpoint.glob("PG-*")))
        first = self.cli("format",self.source,"--template",self.template)
        prior = G.fingerprint(first["result"])
        second = self.cli("format",self.source,"--template",self.template)
        self.assertNotEqual(first["folder"],second["folder"])
        self.assertEqual(G.fingerprint(first["result"]),prior)
        self.assertTrue(link.is_dir())
        for p,fp in sentinels:
            self.assertEqual(G.fingerprint(p),fp)

    def test_original_alias_permission_failure_and_limited_scope(self):
        alias = self.out/"同文件别名.docx"
        os.link(self.source,alias)
        self.cli("format",self.source,"--template",alias,ok=False)
        self.cli("format",self.source,"--template",self.source,ok=False)
        with patch.object(G,"archive",side_effect=PermissionError("synthetic denied write")):
            with self.assertRaises(PermissionError):
                app.process(self.req())
        self.assertFalse(list(self.out.glob("PG-*/排版副本*.docx")))
        plain = self.cli("format",self.source,"--template",self.template,"--no-refs","--checks",ALL)
        original = G.package(self.source)
        self.assertTrue(G.compare(original,G.package(plain["result"]))["ok"])
        formatted = self.cli("format",self.source,"--template",self.template,"--square")
        record = obj(Path(formatted["folder"])/"核验记录.json")
        self.assertTrue(record["authorization"]["L1"])
        self.assertEqual(len(record["changes"]),2)
        for change in record["changes"]:
            self.assertIn("Test Author.",change["before"])
            self.assertIn("Test Author.",change["after"])
            self.assertIn("2025",change["after"])

    def test_T24_persistent_corruptions_three_attempts_blocked(self):
        original_archive = G.archive
        for kind in CORRUPTIONS:
            with self.subTest(kind=kind):
                def damaged(pkg, target):
                    original_archive(corrupt(pkg,kind),target)
                with patch.object(G,"archive",side_effect=damaged) as writer:
                    result = app.process(self.req(three=True,square=True))
                self.assertFalse(result["ok"])
                self.assertEqual(writer.call_count,3)
                folder = Path(result["folder"])
                bins = list(folder.glob("隔离-禁止使用-*.bin"))
                self.assertEqual(len(bins),3)
                self.assertFalse(list(folder.glob("*.docx")))
                self.assertFalse((folder/"核验记录.json").exists())
                failure = obj(folder/"未通过.json")
                self.assertEqual(failure["status"],"阻断")
                self.assertTrue(any("word/" in item for item in failure["issues"]))
                self.assertNotIn("result",result)
                for target in bins:
                    self.assertFalse(G.compare(G.package(self.source),G.package(target))["ok"])
        self.assertEqual(len(list(self.out.glob("PG-*/未通过.json"))),6)

    def test_T24_single_corruption_retries_from_original(self):
        original_archive = G.archive
        for kind in CORRUPTIONS:
            with self.subTest(kind=kind):
                saved = []
                def damaged_once(pkg, target):
                    original_archive(corrupt(pkg,kind) if not saved else pkg,target)
                    saved.append(target)
                with patch.object(G,"archive",side_effect=damaged_once):
                    result = app.process(self.req(three=True,square=True))
                self.assertTrue(result["ok"])
                self.assertEqual(len(saved),2)
                folder = Path(result["folder"])
                self.assertEqual(len(list(folder.glob("隔离-禁止使用-*.bin"))),1)
                self.assertEqual(len(list(folder.glob("*.docx"))),1)
                record = obj(folder/"核验记录.json")
                self.assertFalse(record["changes"])
                self.assertTrue(record["validation"]["ok"])
                self.assertTrue(any("隔离" in item for item in record["actions"]))
                self.assertTrue(G.compare(G.package(self.source),G.package(result["result"]))["ok"])
                self.assertEqual(G.fingerprint(result["result"]),record["output_fp"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
