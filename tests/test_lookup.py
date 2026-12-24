"""只用合成 HTTP 响应，禁止实际 DNS 与套接字连接。"""
import io
import json
import socket
import sys
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import PublicLookup as P


class Console(io.StringIO):
    def isatty(self):
        return True


class PublicLookupTest(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch.object(socket, "getaddrinfo", side_effect=AssertionError("No DNS")))
        self.socket = self.enterContext(patch.object(socket, "socket", side_effect=AssertionError("No socket")))
        self.enterContext(patch("sys.stdin", Console()))
        self.terminal = self.enterContext(patch("sys.stdout", Console()))

    def test_no_consent_no_request(self):
        for answers in ([""], ["S2", "10.5555/Test", ""], ["S1", P.GUIDES[0], "yes"],
                        ["S2", "10.5555/Test", "确认发送 S1"]):
            with patch("builtins.input", side_effect=answers):
                self.assertEqual(0, P.main([]))
        self.assertNotEqual(0, P.main(["--yes"]))
        with patch("sys.stdin", io.StringIO("S2\n10.5555/test\n确认发送 S2\n")):
            self.assertNotEqual(0, P.main([]))
        self.assertIn("https://api.crossref.org/works/10.5555/Test", self.terminal.getvalue())
        self.dns.assert_not_called()
        self.socket.assert_not_called()

    def test_rejected_input(self):
        for value in ("file:///C:/secret", "http://127.0.0.1", "https://127.0.0.1/private",
                      P.GUIDES[0] + "?token=secret", P.GUIDES[0] + "#hidden", "https://x:y@www.nature.com",
                      "https://www.nature.com.evil.example", "c:/draft.docx"):
            with self.assertRaises(ValueError):
                P._plan("S1", value)
        for value in ("10.5555/foo?data=bar", "10.5555/raw title", "10.5555/../../private",
                      "10.5555/id\r\nToken: value", "10.5555/" + "x"*256, "10.5555/one,10.5555/two"):
            with self.assertRaises(ValueError):
                P._plan("S2", value)

    def test_non_public_or_mixed_ip_blocked(self):
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.0.1", "100.64.0.1", "224.0.0.1",
                   "0.0.0.0", "192.0.2.1", "192.168.1.2", "198.18.0.1", "::1"):
            self.dns.side_effect = None
            self.dns.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 443))
                                     for a in ("93.184.216.34", ip)]
            with self.assertRaises(ValueError):
                P._address("api.crossref.org")
        self.socket.assert_not_called()

    def test_positive_consent_and_request(self):
        message = {"DOI": "10.5555/test", "title": ["Synthetic\u001b[31m"],
                   "author": [{"family": "A", "given": "B"}], "published": {"date-parts": [[2020]]}}
        result = self._reply(json.dumps({"message": message}).encode(), "application/json")
        with patch.object(P, "_address", return_value="93.184.216.34"), patch.object(P, "_Connection") as client:
            inst = client.return_value
            inst.getresponse.return_value = result
            with patch("builtins.input", side_effect=["S2", "10.5555/Test", "确认发送 S2"]):
                self.assertEqual(0, P.main([]))
            inst.request.assert_called_once()
            method, endpoint = inst.request.call_args.args
            self.assertEqual(("GET", "/works/10.5555/Test"), (method, endpoint))
            headers = inst.request.call_args.kwargs["headers"]
            self.assertEqual({"Host", "Accept", "Connection", "Accept-Encoding", "User-Agent"}, set(headers))
            self.assertIn("Synthetic", self.terminal.getvalue())
            self.assertNotIn("\u001b", self.terminal.getvalue())
            inst.close.assert_called_once()

    @staticmethod
    def _reply(data, typ):
        r = Mock(status=200, headers=Message())
        r.headers["Content-Type"] = typ
        r.read.return_value = data
        return r

    def test_redirect_and_limits(self):
        for status, payload, encoding in ((302, b"", "identity"), (200, b"x"*(P.MAX_BYTES+1), "identity"),
                                          (200, b"", "gzip")):
            reply = self._reply(payload, "text/html")
            reply.status = status
            reply.headers["Content-Encoding"] = encoding
            reply.headers["Location"] = "https://127.0.0.1"
            with patch.object(P, "_address", return_value="93.184.216.34"), patch.object(P, "_Connection") as client:
                client.return_value.getresponse.return_value = reply
                with self.assertRaises(ValueError):
                    P._read(P._plan("S1", P.GUIDES[0]))
                client.return_value.request.assert_called_once()
                client.return_value.close.assert_called_once()

    def test_text_and_mismatch(self):
        content = "<script>format secret</script><p>无关</p><div>Manuscript <b>format</b></div>"
        result = P._guidance(content)
        self.assertIn("Manuscript", str(result))
        self.assertNotIn("secret", str(result))
        self.assertNotIn("无关", str(result))
        with self.assertRaises(ValueError):
            P._metadata('{"message":{"DOI":"10.5555/other"}}', "10.5555/test")

    def test_pinned_connection_and_tls_name(self):
        # 模拟完整连接过程，既不创建网络套接字，也不读取系统证书。
        self.socket.side_effect = None
        sock = self.socket.return_value
        client = object.__new__(P._Connection)
        client.address = "93.184.216.34"
        client.host = "api.crossref.org"
        client.tls = Mock()
        sock.getpeername.return_value = (client.address, 443)
        client.connect()
        sock.connect.assert_called_once_with((client.address, 443))
        client.tls.wrap_socket.assert_called_once_with(sock, server_hostname=client.host)
        sock.getpeername.return_value = ("127.0.0.1", 443)
        with self.assertRaises(ValueError):
            client.connect()
        sock.close.assert_called_once()
        self.dns.assert_not_called()

    def test_confirmed_guide_and_tampered_plan(self):
        with patch.object(P, "_read", return_value="<p>Formatting guide</p>") as read:
            with patch("builtins.input", side_effect=["S1", P.GUIDES[0], "确认发送 S1"]):
                self.assertEqual(0, P.main([]))
            read.assert_called_once_with(P._plan("S1", P.GUIDES[0]))
        request = P._plan("S1", P.GUIDES[0])
        request["headers"]["Cookie"] = "not-allowed"
        with self.assertRaises(ValueError):
            P._read(request)
        self.dns.assert_not_called()
        self.socket.assert_not_called()


if __name__ == "__main__":
    unittest.main()
