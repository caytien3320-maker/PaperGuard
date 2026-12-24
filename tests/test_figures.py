"""Synthetic, local-only fixtures for the figure inspection and export API."""

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import figures


IMAGE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = '''xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
 xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
 xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
 xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'''


def picture(width=101.6, height=50.8, crop="", rid="rId1", anchor="inline"):
    return f'''<w:p><w:r><w:drawing><wp:{anchor}>
    <wp:extent cx="{round(width * 36000)}" cy="{round(height * 36000)}"/>
    <a:graphic><a:graphicData><pic:pic>
      <pic:blipFill><a:blip r:embed="{rid}"/>{crop}<a:stretch><a:fillRect/></a:stretch></pic:blipFill>
      <pic:spPr><a:xfrm rot="0"/></pic:spPr>
    </pic:pic></a:graphicData></a:graphic></wp:{anchor}></w:drawing></w:r></w:p>'''


class TestFigures(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.temp = Path(work.name)
        self.src = self.temp / "图.png"
        self.out = self.temp / "导出"
        Image.new("RGBA", (1200, 600), (30, 80, 90, 177)).save(self.src, dpi=(72, 72))
        self.original = self.src.read_bytes()

    def document(self, body=None, *, target="media/img.png", mode="Internal",
                 header=False, document_xml=None, raw=None):
        path = self.temp / "稿件.docx"
        body = picture() if body is None else body
        rels = (f'<Relationships xmlns="{RELS}"><Relationship Id="rId1" '
                f'Type="{IMAGE_REL}" Target="{target}" TargetMode="{mode}"/></Relationships>')
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("[Content_Types].xml", "<Types/>")
            z.writestr("word/styles.xml", f'<w:styles {NS}/>')
            z.writestr("word/document.xml", document_xml or f'<w:document {NS}><w:body>{body}</w:body></w:document>')
            z.writestr("word/_rels/document.xml.rels", rels)
            z.writestr("word/media/img.png", self.original if raw is None else raw)
            if header:
                z.writestr("word/header1.xml", f'<w:hdr {NS}>{picture(50.8,25.4)}</w:hdr>')
                z.writestr("word/_rels/header1.xml.rels", rels)
        return path

    def test_no_size_never_substitutes_metadata(self):
        report = figures.inspect(self.src)
        self.assertTrue(report["summary"])
        self.assertTrue(report["issues"])
        item = report["images"][0]
        self.assertTrue(item["label"])
        self.assertIsNone(item["dpi_x"])
        self.assertIsNone(item["dpi_y"])
        self.assertAlmostEqual(item["metadata_dpi"][0], 72, delta=.05)
        self.assertAlmostEqual(item["max_width_mm"], 101.6)
        result = figures.export(self.src, self.out, resample=True)
        self.assertTrue(result["issues"])
        self.assertEqual(result["files"], [])

    def test_one_image_multiple_extents_crop_and_header(self):
        crop = '<a:srcRect l="12500" r="12500" t="25%" b="25%"/>'
        doc = self.document(picture() + picture(203.2,101.6,anchor="anchor") + picture(crop=crop), header=True)
        before = doc.read_bytes()
        report = figures.inspect(doc)
        self.assertEqual([(r["dpi_x"],r["dpi_y"]) for r in report["images"]],
                         [(300,300),(150,150),(225,150),(600,600)])
        self.assertEqual([r["status"] for r in report["images"]], ["ok","low","low","ok"])
        self.assertEqual(len(report["issues"]), 2)
        self.assertEqual(len({r["label"] for r in report["images"]}), 4)
        self.assertEqual(doc.read_bytes(), before)

    def test_original_export_dedup_and_no_overwrite(self):
        doc = self.document(picture() + picture(203.2,101.6), header=True)
        before = doc.read_bytes()
        first = figures.export(doc, self.out)
        second = figures.export(doc, self.out)
        self.assertEqual(len(first["files"]), 1)
        self.assertEqual(len(second["files"]), 1)
        self.assertNotEqual(first["files"],second["files"])
        for name in first["files"] + second["files"]:
            self.assertEqual(Path(name).read_bytes(), self.original)
            self.assertEqual(Path(name).parent.resolve(),self.out.resolve())
        self.assertEqual(doc.read_bytes(), before)
        self.assertEqual(Path(figures.export(self.src,self.out)["files"][0]).read_bytes(),self.original)
        self.assertEqual(self.src.read_bytes(), self.original)

    def test_interpolation_by_placement_and_crop(self):
        crop = '<a:srcRect l="25000" r="25000"/>'
        doc = self.document(picture() + picture(50.8,25.4) + picture(50.8,50.8,crop))
        before = doc.read_bytes()
        result = figures.export(doc, self.out, dpi=600, resample=True)
        self.assertEqual(len(result["files"]),3)
        self.assertIn("细节",result["summary"])
        for file,expected in zip(result["files"],[(2400,1200),(1200,600),(1200,1200)]):
            with Image.open(file) as im:
                im.load()
                self.assertEqual(im.size,expected)
                self.assertEqual(im.mode,"RGBA")
                self.assertAlmostEqual(im.info["dpi"][0],600,delta=.05)
        self.assertEqual(doc.read_bytes(), before)

    def test_standalone_size_height_and_width(self):
        self.assertEqual(figures.inspect(self.src,width_mm=101.6)["images"][0]["dpi_x"],300)
        self.assertEqual(figures.inspect(self.src,height_mm=101.6)["images"][0]["dpi_y"],150)
        result=figures.export(self.src,self.out,300,True,width_mm=50.8)
        with Image.open(result["files"][0]) as im:
            self.assertEqual(im.size,(600,300))
        self.assertEqual(self.src.read_bytes(),self.original)

    def test_invalid_scale(self):
        for params in ({"width_mm":100,"height_mm":50},{"width_mm":float("nan")},{"width_mm":-1}):
            with self.assertRaises(ValueError):
                figures.inspect(self.src,**params)
        for n in (0,-1,float("nan"),float("inf")):
            with self.assertRaises(ValueError):
                figures.inspect(self.src,n)
        result=figures.export(self.document(picture(9000,9000)),self.out,dpi=600,resample=True)
        self.assertEqual(result["files"],[])
        self.assertTrue(result["issues"])

    def test_no_external_or_escaping_relationships(self):
        for target,mode in [("media/img.png","External"),("https://example.invalid/a","Internal"),
                            ("../../a.png","Internal"),("%2E%2E/%2E%2E/no.png","Internal"),
                            ("file:///C:/bad.png","Internal"),("media/missing.png","Internal")]:
            doc=self.document(target=target,mode=mode)
            if mode == "External":
                with self.assertRaises(ValueError):
                    figures.inspect(doc)
                with self.assertRaises(ValueError):
                    figures.export(doc,self.out)
                continue
            report=figures.inspect(doc)
            self.assertIsNone(report["images"][0]["dpi_x"])
            self.assertTrue(report["issues"])
            self.assertFalse(figures.export(doc,self.out)["files"])
        self.assertFalse(figures.export(self.document(raw=b"bad"),self.out)["files"])

    def test_xml_entities_and_malformed_input(self):
        for xml in ('<!DOCTYPE x [<!ENTITY t SYSTEM "file:///C:/fake">]><x>&t;</x>', '<x>'):
            doc=self.document(document_xml=xml)
            with self.assertRaises(ValueError):
                figures.inspect(doc)

    def test_missing_extent_and_no_picture(self):
        doc=self.document(picture(width=0))
        self.assertIsNone(figures.inspect(doc)["images"][0]["dpi_y"])
        self.assertFalse(figures.export(doc,self.out,resample=True)["files"])
        self.assertEqual(len(figures.export(doc,self.out)["files"]),1)
        self.assertEqual(figures.inspect(self.document(""))["images"],[])

    def test_exif_orientation_and_common_formats(self):
        img=Image.new("RGB",(300,150),(5,10,15))
        for fmt in ("BMP","GIF","JPEG","TIFF","WEBP"):
            p=self.temp/("input."+fmt.lower())
            img.save(p,format=fmt)
            self.assertEqual(figures.inspect(p,width_mm=25.4)["images"][0]["dpi_x"],300)
        p=self.temp/"vertical.jpg"
        exif=Image.Exif()
        exif[274]=6
        img.save(p,exif=exif)
        self.assertEqual(figures.inspect(p,width_mm=25.4)["images"][0]["dpi_x"],150)
        result=figures.export(p,self.out,300,True,width_mm=25.4)
        with Image.open(result["files"][0]) as im:
            self.assertEqual(im.size,(300,600))


if __name__ == "__main__":
    unittest.main()
