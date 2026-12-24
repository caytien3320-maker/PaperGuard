"""Acceptance of author-provided instructions with a separate published example."""
import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import main, guard as G

W = G.W
DOC = ROOT/'examples'/'单栏原稿.docx'
SAMPLE = DOC.with_name('双栏样刊.pdf')

class GuideWorkflow(unittest.TestCase):
    def setUp(self):
        loc = TemporaryDirectory()
        self.addCleanup(loc.cleanup)
        self.dir=Path(loc.name)
        self.guide=self.dir/'guide.txt'
        self.guide.write_text("""Instructions for authors
Use single-column format.
Use 11-point Arial with 1.5 line spacing.
Set margins of 1 inch on all sides.
Use continuous line numbering.
""", encoding='utf-8')
        self.req={'input':DOC,'out':self.dir/'processed','guide':self.guide,'template':SAMPLE,
                  'action':'format','privacy':'S0','refs':False}

    def test_local_guide_precedes_sample_and_cached_defaults(self):
        original=G.fingerprint(self.guide)
        q=main.process(self.req)
        self.assertTrue(q['ok'])
        detail=json.loads((Path(q['folder'])/'核验记录.json').read_text('utf-8'))
        self.assertEqual(detail['guide_fp'],original)
        self.assertTrue(any('差异' in x for x in detail['issues']))
        doc=G.xml(G.package(q['result'])[G.DOC])
        par=next(p for p in doc.iter(W+'p') if 'We placed' in ''.join(p.itertext()))
        self.assertEqual(par.find(f"{W}pPr/{W}spacing").get(W+'line'),'360')
        self.assertEqual(par.find(f"{W}r/{W}rPr/{W}rFonts").get(W+'ascii'),'Arial')
        self.assertEqual(par.find(f"{W}r/{W}rPr/{W}sz").get(W+'val'),'22')
        self.assertEqual(G.fingerprint(self.guide),original)
        self.assertEqual(detail['validation']['layout']['columns'],1)

    def test_conflicting_columns_and_undocumented_journal(self):
        self.guide.write_text('Instructions for authors\nUse two-column format.\n',encoding='utf-8')
        q=main.process({**self.req,'journal':'Synthetic Journal','action':'journal'})
        self.assertEqual(q['official'],'')
        self.assertEqual(q['submission']['output_columns'],1)
        self.assertTrue(any('双栏要求' in x for x in q['lines']))
        self.assertFalse(self.req['out'].exists())

    def test_tampered_guide_stops_release(self):
        def change(stage):
            if '核对指纹' in stage:self.guide.write_text("changed",encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'输入在处理期间'):main.process(self.req,change)
        self.assertFalse(list(self.dir.rglob('排版副本*.docx')))

    def test_sample_font_when_unspecified(self):
        q=main.process({**self.req,'template':SAMPLE,'guide':None,'action':'journal'})
        self.assertTrue(any('西文字体参考样刊' in s for s in q['lines']))
        self.assertNotIn('font_ascii',q['submission']['guide_rules'])

    def test_unnamed_submission_checkpoint(self):
        q=main.process({**self.req,'template':None,'snapshot':True})
        s=Path(q['folder'])/'恢复.json'
        r=main.process(dict(input=s,original=DOC,action='resume',out=self.req['out']))
        self.assertTrue(r['ok'])
        before,after=[G.package(v['result'])[G.DOC] for v in (q,r)]
        self.assertEqual(before,after)
