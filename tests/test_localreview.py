"""审稿协议只使用本地假对象。绝不连接真实服务或安装模型。"""
from contextlib import ExitStack
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from tools import LocalReview as R
from core import guard as G


class ModelReviewTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        # 先禁止真实网络，后续只模拟传输层。
        stack.enter_context(patch("socket.socket", side_effect=AssertionError("禁止实际联网")))
        stack.enter_context(patch("socket.getaddrinfo", side_effect=AssertionError("禁止 DNS")))
        stack.enter_context(patch("subprocess.Popen", side_effect=AssertionError("禁止另启模型")))
        self.adapters = stack.enter_context(patch.object(R, "_adapters", return_value=[(24, 1), (6, 2)]))
        self.in_tty = stack.enter_context(patch.object(R.sys.stdin, "isatty", return_value=True))
        stack.enter_context(patch.object(R.sys.stdout, "isatty", return_value=True))
        stack.enter_context(patch.object(R.secrets, "token_hex", return_value="000aaa"))
        self.answer = stack.enter_context(patch("builtins.input", side_effect=["ISOLATED-000AAA", "REVIEW-000AAA"]))
        self.net = stack.enter_context(patch.object(R, "_Loopback"))
        self.http = self.net.return_value
        self.model = "local-model:1"
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.paper = self.folder/"PrivateSynthetic.docx"
        self.output = self.folder/"PrivateReport.json"
        self.args = dict(src=self.paper, provider="ollama", model=self.model,
                         paragraphs="2", roles="methods", report=self.output)
        root = f'''<w:document xmlns:w="{G.W[1:-1]}"><w:body>
        <w:p><w:r><w:t>DO_NOT_SEND</w:t></w:r></w:p>
        <w:p><w:r><w:t>合成样本</w:t></w:r><w:r><w:t>仅供验证。</w:t></w:r></w:p>
        <w:p><w:fldSimple w:instr=" PAGE "/></w:p>
        </w:body></w:document>'''.encode()
        G.archive({G.DOC: root, "word/styles.xml": b"<styles/>",
                   "[Content_Types].xml": b"<Types/>", "word/media/image1.png": b"MEDIA_SECRET",
                   "docProps/core.xml": b"<creator>PERSON_SECRET</creator>"}, self.paper)
        self.inventory = {"models": [{"name": self.model}]}
        items = [
            {"paragraph": 2, "quote": "合成样本", "question": "适用范围是什么？", "advice": "核对边界"},
            {"paragraph": 2, "quote": "虚构内容", "question": "问题", "advice": "建议"},
            {"paragraph": 1, "quote": "越权尝试", "question": "问题", "advice": "建议"},
        ]
        self.message = {"role": "assistant", "content": json.dumps({"items": items}, ensure_ascii=False)}
        self.reply = {"model": self.model, "message": self.message, "done": True}

    def respond(self, *payloads, status=200):
        replies = []
        for data in payloads:
            response = MagicMock()
            response.status = status
            response.getheader.side_effect = lambda k, default=None: {"Content-Type": "application/json"}.get(k, default)
            response.read.return_value = json.dumps(data).encode()
            replies.append(response)
        self.http.getresponse.side_effect = replies

    def test_ollama_exact_selection_and_roles(self):
        before = self.paper.read_bytes()
        self.args["roles"] = "methods,statistics"
        self.respond(self.inventory, self.reply, self.reply)
        result = R.run(**self.args)
        self.assertEqual(self.paper.read_bytes(), before)
        self.assertEqual(result, json.loads(self.output.read_text("utf8")))
        self.assertEqual(len(result["reviews"]), 2)
        self.assertTrue(all(len(r["items"]) == 1 and r["omitted"] == 2 for r in result["reviews"]))
        self.assertEqual(self.answer.call_count, 2)
        self.assertEqual(self.http.request.call_count, 3)
        self.assertIn("合成样本", self.answer.call_args.args[0])
        self.assertNotIn("DO_NOT_SEND", self.answer.call_args.args[0])
        for call in self.http.request.call_args_list[1:]:
            raw = call.kwargs["body"].decode()
            packet = json.loads(raw)
            self.assertEqual(json.loads(packet["messages"][1]["content"]),
                             [{"paragraph": 2, "text": "合成样本仅供验证。"}])
            for marker in ("DO_NOT_SEND", "PERSON_SECRET", "MEDIA_SECRET", self.paper.name,
                           self.output.name, str(self.folder)):
                self.assertNotIn(marker, raw)
            self.assertEqual(call.args[:2], ("POST", "/api/chat"))
        self.assertTrue(all(call.args == ("127.0.0.1", 11434) for call in self.net.call_args_list))

    def test_lmstudio_and_no_overwrite(self):
        self.args["provider"] = "lmstudio"
        models = {"data": [{"id": self.model}]}
        reply = {"model": self.model, "choices": [{"message": self.message, "finish_reason": "stop"}]}
        self.respond(models, reply, models)
        R.run(**self.args)
        self.assertEqual(self.http.request.call_args.args[:2], ("POST", "/v1/chat/completions"))
        self.assertEqual(self.net.call_args.args, ("127.0.0.1", 1234))
        snapshot = self.output.read_bytes()
        self.answer.side_effect = ["ISOLATED-000AAA"]
        with self.assertRaises(R.Denied):
            R.run(**self.args)
        self.assertEqual(snapshot, self.output.read_bytes())
        self.assertEqual(self.http.request.call_count, 3)

    def test_network_and_unknown_state_rejected(self):
        for state in ([], [(6, 2)], [(24, 1), (6, 1)], [(24, 1), (71, 4)], [(24, 1), (131, 5)]):
            self.adapters.return_value = state
            with self.assertRaises(R.Denied):
                R.run(**self.args)
        self.answer.assert_not_called()
        self.net.assert_not_called()

    def test_no_interactive_terminal(self):
        self.in_tty.return_value = False
        with self.assertRaises(R.Denied):
            R.run(**self.args)
        self.net.assert_not_called()

    def test_declined_preflight_and_declined_text(self):
        self.answer.side_effect = ["", "ISOLATED-000AAA", "no"]
        self.respond(self.inventory)
        for _ in range(2):
            with self.assertRaises(R.Denied):
                R.run(**self.args)
        self.assertEqual(self.http.request.call_count, 1)
        self.assertEqual(self.http.request.call_args.args[0], "GET")
        self.assertFalse(self.output.exists())

    def test_model_missing_remote_or_no_service(self):
        self.answer.side_effect = ["ISOLATED-000AAA"] * 3
        self.respond({"models": []}, {"models": [{"name": self.model, "remote_host": "untrusted"}]})
        for _ in range(2):
            with self.assertRaises(R.Denied):
                R.run(**self.args)
        self.http.request.side_effect = ConnectionRefusedError()
        with self.assertRaises(R.Denied):
            R.run(**self.args)
        self.assertTrue(all(c.args[0] == "GET" for c in self.http.request.call_args_list))
        self.assertFalse(self.output.exists())

    def test_redirect_and_protected_paragraph(self):
        self.answer.side_effect = ["ISOLATED-000AAA", "ISOLATED-000AAA"]
        self.respond({}, status=302)
        with self.assertRaises(R.Denied):
            R.run(**self.args)
        self.respond(self.inventory)
        self.args["paragraphs"] = "3"
        with self.assertRaises(R.Denied):
            R.run(**self.args)
        self.assertEqual(self.http.request.call_count, 2)
        self.assertTrue(all(c.args[0] == "GET" for c in self.http.request.call_args_list))

    def test_connectivity_change_between_preview_and_send(self):
        self.respond(self.inventory)
        self.adapters.side_effect = [[(24, 1)]] * 3 + [[(24, 1), (6, 1)]]
        with self.assertRaises(R.Denied):
            R.run(**self.args)
        self.assertEqual(self.http.request.call_count, 1)
        self.assertFalse(self.output.exists())

    def test_model_tool_call_rejected(self):
        rejected = dict(self.reply, message={"tool_calls": [{"name": "external_action"}]})
        self.respond(self.inventory, rejected)
        with self.assertRaises(R.Denied):
            R.run(**self.args)
        self.assertFalse(self.output.exists())

    def test_audit_hook_policy(self):
        R._limit_io("socket.connect", (None, ("127.0.0.1", 11434)))
        for event, args in [("socket.connect", (None, ("127.0.0.1", 9999))),
                            ("socket.connect", (None, ("192.0.2.1", 11434))),
                            ("socket.getaddrinfo", ("test.invalid", 80)), ("subprocess.Popen", ())]:
            with self.assertRaises(R.Denied):
                R._limit_io(event, args)


if __name__ == "__main__":
    unittest.main()
