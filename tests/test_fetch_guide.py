"""仅模拟 S1 管道、DNS 和 HTTP，任何真实连接都导致用例失败。"""
import io
import json
import socket
import sys
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import FetchGuide as F


def index(name):
    return next(i for i, item in enumerate(F.CATALOG) if item["name"] == name)


def command(name):
    return f"S1 {index(name)}\n".encode("ascii")


def response(text, status=200, kind="text/html"):
    fake = Mock(status=status, headers=Message())
    fake.headers["Content-Type"] = kind + "; charset=utf-8"
    fake.read.return_value = text.encode("utf-8")
    return fake


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch.object(socket, "getaddrinfo", side_effect=AssertionError("No DNS")))
        self.sock = self.enterContext(patch.object(socket, "socket", side_effect=AssertionError("No network")))

    def tearDown(self):
        self.sock.assert_not_called()

    def test_no_arbitrary_arguments_or_urls(self):
        for raw in (b"", b"S0 0", b"S1 01", b"S1 -1", b"S1 0 ", b"s1 0", b"S1 0\nS1 1",
                    b"S1 https://www.nature.com/nature/for-authors/initial-submission",
                    b"S1 C:\\draft.docx", b"S1 0\n\n", b"S1 2\x00", b"S1 1234567", b"S2 1",
                    f"S1 {len(F.CATALOG)}".encode()):
            with self.subTest(raw=raw):
                result = F.handle(raw)
                self.assertEqual({"ok", "text", "summary"}, set(result))
                self.assertFalse(result["ok"])
                self.assertEqual("", result["text"])
        with patch.object(sys, "stdout", io.StringIO()) as output:
            F.main(["--yes"])
            self.assertFalse(json.loads(output.getvalue())["ok"])
        self.dns.assert_not_called()

    def test_catalog_and_tampering(self):
        for i, record in enumerate(F.CATALOG):
            host, path = F._endpoint(i)
            self.assertEqual("https://" + host + path, record["url"])
        for value in ("http://127.0.0.1", "file:///tmp/secret", "https://www.nature.com:444/private",
                      "https://me:pwd@www.nature.com/secret", F.CATALOG[0]["url"] + "?data=x"):
            with patch.dict(F.CATALOG[0], url=value):
                self.assertFalse(F.handle(b"S1 0")["ok"])
        self.dns.assert_not_called()

    def test_isolated_pipe_request(self):
        payload = ("<nav>Double-spaced menus</nav><script>Page numbers secret</script>"
                   "<p hidden>Use single-spaced text.</p><div style='display: none'>Set font size 8 pt.</div>"
                   "<p>Manuscript text should be\n<b>double-spaced</b>.</p>"
                   "<p>Include page numbers and line numbers in the manuscript file.</p>"
                   "<p>Other page contents</p><p>Use 8pt font in figure panels.</p>")
        stdin = Mock(buffer=io.BytesIO(command("PLOS ONE")))
        with patch.object(F.P, "_address", return_value="93.184.216.34"), patch.object(F.P, "_Connection") as cls:
            c = cls.return_value
            c.getresponse.return_value = response(payload)
            with patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", io.StringIO()) as out:
                F.main([])
            self.assertEqual(len(out.getvalue().splitlines()), 1)
            data = json.loads(out.getvalue())
            self.assertTrue(data["ok"])
            self.assertEqual("Manuscript text should be double-spaced.\n"
                             "Include page numbers and line numbers in the manuscript file.", data["text"])
            self.assertNotIn("<", data["text"])
            cls.assert_called_once_with("journals.plos.org", "93.184.216.34")
            c.request.assert_called_once()
            self.assertEqual(("GET", "/plosone/s/submission-guidelines"), c.request.call_args.args)
            self.assertEqual({"Accept", "Host", "Connection", "User-Agent", "Accept-Encoding"},
                             set(c.request.call_args.kwargs["headers"]))
            c.close.assert_called_once()

    def test_other_journal_sections_excluded(self):
        text = ("<p>Format Word files in a single-column layout.</p>"
                "<h2>Physics of Fluids (POF)</h2><p>Cover letters are not accepted with submissions.</p>"
                "<h2>Physics of Plasmas (POP)</h2><p>All manuscripts must be double-spaced.</p>")
        with patch.object(F, "_get_html", return_value=text):
            result = F.handle(command("Physics of Fluids"))
        self.assertTrue(result["ok"])
        self.assertEqual("Cover letters are not accepted with submissions.", result["text"])

    def test_rejections_and_timeouts(self):
        compressed = response("x")
        compressed.headers["Content-Encoding"] = "gzip"
        redirect = response("redirect", status=302)
        redirect.headers["Location"] = "https://127.0.0.1/"
        for reply in (redirect, compressed, response("x"*(F.P.MAX_BYTES+1)), response("x", kind="text/plain"),
                      response("<p>unrelated text</p>")):
            with patch.object(F.P, "_address", return_value="93.184.216.34"), patch.object(F.P, "_Connection") as cls:
                c = cls.return_value
                c.getresponse.return_value = reply
                result = F.handle(command("Energy"))
                self.assertFalse(result["ok"])
                self.assertEqual("", result["text"])
                c.request.assert_called_once()
                c.close.assert_called_once()
        with patch.object(F.P, "_address", side_effect=TimeoutError()):
            self.assertIn("超时", F.handle(command("Nature"))["summary"])

    def test_private_address_blocked(self):
        self.dns.side_effect = None
        self.dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
        result = F.handle(b"S1 0\r\n")
        self.assertFalse(result["ok"])
        self.assertIn("地址", result["summary"])

    def test_explicit_limit_and_safe_error(self):
        lines = "".join(f"<p>Manuscript font size is {i} pt.</p>" for i in range(1, 30))
        with patch.object(F, "_get_html", return_value=lines):
            result = F.handle(command("Energy"))
            self.assertEqual(16, len(result["text"].splitlines()))
        with patch.object(F, "_get_html", side_effect=OSError("PRIVATE_MOCK_LOCATION")):
            result = F.handle(command("Energy"))
            self.assertFalse(result["ok"])
            self.assertNotIn("PRIVATE_MOCK_LOCATION", str(result))


if __name__ == "__main__":
    unittest.main()
