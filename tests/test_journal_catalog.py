"""离线回归。检查目录内部一致性，不连接期刊站点。"""
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.journal_catalog import CATALOG, find


class JournalCatalogTest(unittest.TestCase):
    def test_records_and_dated_sources(self):
        json.dumps(CATALOG, ensure_ascii=False)
        names = set()
        for row in CATALOG:
            with self.subTest(name=row["name"]):
                self.assertNotIn(row["name"], names)
                names.add(row["name"])
                for field in ("name", "publisher", "url", "note", "checked", "section", "id_source", "final_note"):
                    self.assertTrue(row[field])
                for field in ("url", "template", "id_source", "final_url"):
                    if row[field]:
                        parsed = urlsplit(row[field])
                        self.assertEqual("https", parsed.scheme)
                        self.assertFalse(parsed.username or parsed.password)
                self.assertIn(row["single"], (True, False, None))
                self.assertEqual(set(row["rule_sources"]), set(row["rules"]) |
                                 ({"single"} if row["single"] is not None else set()))
                for source in row["rule_sources"].values():
                    self.assertEqual(source["url"], row["url"])
                    self.assertTrue(source["section"])
                if not row["verified"]:
                    self.assertFalse(row["rules"] or row["mandatory"])
                    self.assertIsNone(row["single"])
                self.assertEqual(row["name"], find(row["name"])[0]["name"])
        self.assertGreaterEqual(len(names), 18)

    def test_issn_checksum_and_lookup(self):
        for row in CATALOG:
            for key in filter(None, [row["issn"], row["eissn"]]):
                with self.subTest(issn=key):
                    self.assertRegex(key, r"^\d{4}-\d{3}[\dX]$")
                    digits = [10 if x == "X" else int(x) for x in key.replace("-", "")]
                    self.assertEqual(0, sum((8 - i) * n for i, n in enumerate(digits)) % 11)
                    for query in ("ISSN " + key, key.replace("-", "").lower()):
                        self.assertEqual([row["name"]], [r["name"] for r in find(query)])
        self.assertEqual("Nature", find("e-ISSN: 1476-4687")[0]["name"])
        self.assertEqual("Case Studies in Thermal Engineering", find("２２１４－１５７ｘ")[0]["name"])

    def test_aliases_and_ambiguity(self):
        for query, expected in (("Int. J. Heat Mass Transf.", "IJHMT"),
                                ("Applied thermal engineering", "ATE"),
                                ("热工程案例研究", "CSTE"),
                                ("Int Commun Heat Mass Transfer", "ICHMT"),
                                ("J. Fluid Mech.", "JFM"), ("p.o.f.", "POF")):
            self.assertEqual(expected, find(query)[0]["aliases"][0])
        self.assertEqual(["Energy"], [r["name"] for r in find("energy")])
        self.assertEqual("Computers & Fluids", find("Computers and Fluids")[0]["name"])
        self.assertEqual(2, len(find("heat and mass transfer")))
        self.assertGreaterEqual(len(find("thermal")), 3)
        for value in (None, "", "  ", "unknown journal", "Nature Medicine", "0017", "0017-9300"):
            self.assertEqual([], find(value))

    def test_stage_boundaries(self):
        self.assertIsNone(find("IJHMT")[0]["single"])
        self.assertFalse(find("IJHMT")[0]["verified"])
        self.assertFalse(find("ATE")[0]["mandatory"])
        self.assertTrue(find("ATE")[0]["single"])
        self.assertTrue(find("PLOS ONE")[0]["single"])
        self.assertEqual({"line_spacing": 2.0, "line_numbers": "continuous", "page_numbers": True},
                         find("PLOS One")[0]["rules"])
        self.assertEqual({}, find("Nature")[0]["rules"])
        self.assertIn("双倍行距", find("Nature")[0]["final_note"])
        self.assertIn("jfm.cls", find("JFM")[0]["note"])
        for key in ("JFM", "POF", "Nature"):
            self.assertIsNone(find(key)[0]["single"])
        for item in CATALOG:
            if item["template"]:
                self.assertEqual("LaTeX", item["template_kind"])

    def test_results_are_independent(self):
        result = find("PLOS ONE")[0]
        result["rules"].clear()
        result["aliases"].append("changed")
        self.assertEqual("continuous", find("PLOS ONE")[0]["rules"]["line_numbers"])
        self.assertFalse(find("changed"))

    def test_reference_examples_are_not_submission_mandates(self):
        example_only = ("ATE", "Fuel", "CSTE", "APEN", "IJTF", "IJTS", "ETFS",
                        "IJMF", "Renewable Energy", "ECM")
        for key in example_only:
            row = find(key)[0]
            self.assertIn("[1]", row["reference_note"])
            self.assertIn("初投可沿用", row["reference_note"])
            self.assertEqual({}, row["ref_rules"])
        for row in CATALOG:
            self.assertIsInstance(row["reference_note"], str)
            self.assertEqual({}, row["ref_rules"], row["name"])
        self.assertIn("正文引文用方括号", find("PLOS ONE")[0]["reference_note"])
        self.assertIn("作者与年份", find("JFM")[0]["reference_note"])
        self.assertIn("双向对应", find("ICHMT")[0]["reference_note"])
        self.assertEqual("", find("IJHMT")[0]["reference_note"])
        self.assertEqual("", find("Energy")[0]["reference_note"])


if __name__ == "__main__":
    unittest.main()
