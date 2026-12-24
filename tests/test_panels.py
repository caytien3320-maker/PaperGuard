"""Synthetic fixtures. No existing images are read."""
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools import Panels


class PanelsTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = Path(t.name)
        self.paths = []
        self.colors = [(208,11,11),(15,151,42),(18,26,208)]
        for i,(size,color) in enumerate(zip(((800,400),(700,700),(190,95)), self.colors)):
            p = self.base / f"测试{i}.png"
            Image.new("RGB",size,color).save(p)
            self.paths.append(p)
        self.keep = {p:p.read_bytes() for p in self.paths}

    def tearDown(self):
        for p,data in self.keep.items():
            self.assertEqual(p.read_bytes(),data)
        self.assertFalse(list(self.base.glob("*.bin")))

    def test_order_aspect_ratio_spacing_and_labels(self):
        order = [2,0,1]
        path = self.base/"图.png"
        result = Panels.compose([self.paths[i] for i in order],path,columns=2,width_mm=101.6,
                                dpi=300,gap_mm=2.54)
        self.assertEqual(result["gap_pixels"],30)
        self.assertEqual(result["pixels"][0],1200)
        self.assertEqual([i["label"] for i in result["items"]],["(a)","(b)","(c)"])
        self.assertFalse(any(i["upscaled"] for i in result["items"]))
        self.assertEqual(result["items"][0]["placed_pixels"],[190,95])
        with Image.open(path) as im:
            self.assertEqual(im.getpixel((0,0)),(255,255,255))
            self.assertAlmostEqual(im.info["dpi"][0],300,delta=.05)
            for index,item in zip(order,result["items"]):
                x,y = item["origin"]
                w,h = item["placed_pixels"]
                self.assertEqual(im.getpixel((x+w//2,y+h//2)),self.colors[index])
                self.assertLessEqual(abs(h-w*item["pixels"][1]/item["pixels"][0]),.5)
                self.assertLess(item["label_box"][3],y)
                label = im.crop(item["label_box"]).convert("L")
                self.assertLess(label.getextrema()[0],90)

    def test_explicit_upscale_tiff(self):
        out = self.base/"两列.tiff"
        r = Panels.compose(self.paths,out,columns=2,width_mm=101.6,dpi=300,
                           gap_mm=2.54,allow_upscale=True)
        self.assertTrue(r["items"][2]["upscaled"])
        self.assertIn("细节",str(r["issues"]))
        self.assertEqual(r["items"][0]["placed_pixels"][0],555)
        self.assertEqual(r["items"][1]["origin"][0]-r["items"][0]["origin"][0],585)
        with Image.open(out) as im:
            self.assertEqual(im.format,"TIFF")
            self.assertEqual(im.width,1200)
            self.assertAlmostEqual(im.info["dpi"][1],300,delta=.05)

    def test_alpha_and_exif(self):
        pic = self.base/"透明.png"
        Image.new("RGBA",(50,50),(0,0,0,0)).save(pic)
        rotated = self.base/"旋转.jpg"
        exif=Image.Exif()
        exif[274]=6
        Image.new("RGB",(120,50),(10,27,15)).save(rotated,exif=exif)
        dst = self.base/"out.png"
        r = Panels.compose([pic,rotated],dst,columns=2,width_mm=100,dpi=300)
        self.assertEqual(r["items"][1]["pixels"],[50,120])
        self.assertIn("白底",str(r["issues"]))
        with Image.open(dst) as im:
            self.assertEqual(im.getpixel(tuple(r["items"][0]["origin"])),(255,255,255))

    def test_new_files_only_and_limits(self):
        for path in (self.paths[0],self.base/"out.jpg"):
            with self.assertRaises(ValueError):
                Panels.compose(self.paths,path,columns=2,width_mm=100,dpi=300)
        dst = self.base/"out.png"
        for changes in (dict(columns=4),dict(columns=0),dict(gap_mm=70),
                        dict(width_mm=1000,dpi=2400),dict(dpi=-300),
                        dict(width_mm=float("nan")),dict(allow_upscale="yes")):
            options = dict(columns=2,width_mm=100,dpi=300)
            options.update(changes)
            with self.assertRaises(ValueError):
                Panels.compose(self.paths,dst,**options)
            self.assertFalse(dst.exists())
        with self.assertRaises(ValueError):
            Panels.compose(["https://example.invalid/a.png"],dst,columns=1,width_mm=100,dpi=300)
        self.assertFalse(dst.exists())

    def test_reject_high_depth_and_mismatched_profiles(self):
        deep = self.base/"16bit.png"
        Image.new("I;16",(30,30),4097).save(deep)
        profile = self.base/"tagged.png"
        Image.new("RGB",(50,50),"blue").save(profile,icc_profile=b"synthetic-profile")
        dst = self.base/"refused.png"
        for path in (deep,profile):
            with self.assertRaises(ValueError):
                Panels.compose([self.paths[0],path],dst,columns=2,width_mm=100,dpi=300)
            self.assertFalse(dst.exists())


if __name__=="__main__":
    unittest.main(verbosity=2)
