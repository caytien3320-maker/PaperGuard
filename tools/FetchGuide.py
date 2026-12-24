"""桌面端在作者逐次授权后单独启动的 S1 子进程。禁止导入 S0 任务。

stdin 仅接受 ASCII 的 S1、一个空格和目录序号，随后须关闭管道。
不接收网址、稿件、关键词、文件参数或路径。stdout 只写一行 JSON。
"""
import http.client
from pathlib import Path
import queue
import re
import socket
import ssl
import sys
import threading
from urllib.parse import urlsplit
import json

if __package__ in ("", None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.journal_catalog import CATALOG
from tools import PublicLookup as P


TIME_LIMIT = 15
_URLS = tuple(row["url"] for row in CATALOG)
_PATHS = {
    "www.sciencedirect.com": r"/(?:journal/[a-z0-9-]+|science/journal/03062619)/publish/guide-for-authors",
    "www.cambridge.org": r"/core/journals/journal-of-fluid-mechanics/information/author-instructions/preparing-your-materials",
    "pubs.aip.org": r"/pages/author-instructions/",
    "www.nature.com": r"/nature/for-authors/initial-submission",
    "journals.plos.org": r"/plosone/s/submission-guidelines",
}


def _result(ok, summary, text=""):
    return {"ok": ok, "summary": summary, "text": text}


def _endpoint(index):
    if type(index) is not int or not 0 <= index < len(_URLS):
        raise ValueError("无效的期刊序号。")
    url = _URLS[index]
    parts = urlsplit(url)
    host = parts.hostname
    if (url != CATALOG[index]["url"] or host not in _PATHS or
            url != f"https://{host}{parts.path}" or not re.fullmatch(_PATHS[host], parts.path)):
        raise ValueError("目录地址不在许可范围内。")
    return host, parts.path


def _get_html(index):
    host, path = _endpoint(index)
    # 复用公开查询向导的全地址核验、数值 IP 直连及按域名验证证书的传输实现。
    client = P._Connection(host, P._address(host))
    try:
        client.request("GET", path, headers={"Host": host, "Accept": "text/html",
                       "Accept-Encoding": "identity", "User-Agent": "PaperGuard/1", "Connection": "close"})
        response = client.getresponse()
        if 300 <= response.status < 400:
            raise ValueError("官网返回重定向，已停止。请人工核对期刊入口。")
        if response.status != 200:
            raise ValueError("官网未返回可用页面，请稍后人工核对。")
        h = response.headers
        if (h.get_content_type() != "text/html" or h.get("Content-Encoding", "identity").lower() != "identity"
                or h.get_content_charset("utf-8") not in ("utf-8", "utf8", "us-ascii")):
            raise ValueError("网页格式或编码不支持，已停止。")
        if not 0 <= int(h.get("Content-Length", "0")) <= P.MAX_BYTES:
            raise ValueError("网页超过大小限制。")
        raw = response.read(P.MAX_BYTES + 1)
        if len(raw) > P.MAX_BYTES:
            raise ValueError("网页超过大小限制。")
        return raw.decode("utf-8-sig")
    finally:
        client.close()


class _Guidance(P._Page):
    hidden = P._Page.hidden | {"header", "footer", "nav", "aside", "dialog", "button",
                               "object", "code", "pre", "math", "textarea", "canvas",
                               "figure", "figcaption", "audio", "video"}
    blocks = P._Page.blocks | {"article", "h5", "h6", "dl", "dd", "dt", "th", "blockquote"}
    void = set("br img hr input meta link base source embed area col param wbr track".split())

    def __init__(self):
        super().__init__()
        self.omitted = []

    def handle_starttag(self, tag, attrs):
        params = dict(attrs)
        css = re.sub(r"\s", "", (params.get("style") or "").casefold())
        if (self.omitted or tag in self.hidden or "hidden" in params or
                (params.get("aria-hidden") or "").casefold() == "true" or
                any(v in css for v in ("display:none", "visibility:hidden", "opacity:0", "font-size:0"))):
            if tag not in self.void:
                if len(self.omitted) >= 128:
                    raise ValueError("网页嵌套层级过深。")
                self.omitted.append(tag)
        elif tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.omitted:
            if tag == self.omitted[-1]:
                self.omitted.pop()
        elif tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.omitted:
            self.parts.append(re.sub(r"\s+", " ", data))


_FORMAT = re.compile(
    r"(?:single|double|two|one|multiple)[ -]columns?|(?:single|double|1\.5)[ -]spac(?:e|ed|ing)|"
    r"line (?:number|spacing)|page (?:numbers?|size|margins?)|number (?:the )?(?:pages|lines)|"
    r"(?:numbered|continuous) lines?|font (?:size|style|type)|\b(?:Times New Roman|Arial|Calibri|A4)\b|"
    r"\b\d+(?:\.\d+)?[ -]?(?:pt|point)\b|\bmargin[s]?\b|"
    r"abstract.{0,105}?(?:words?|characters?)|(?:provide|include).{0,55}?(?:keywords|highlights)|"
    r"heading levels?|(?:manuscript|word|editable|source) files?|(?:submit|upload).{0,65}?(?:PDF|Word|LaTeX)|"
    r"(?:formatting requirements|format of initial submissions|reference formatting|cover letters?|response letter)|"
    r"页边距|字号|行距|页码|行号|单栏|双栏|摘要.{0,35}字|参考文献格式", re.I)
_EXCLUDE = re.compile(
    r"\b(?:figures?|artwork|illustrations?|panels?|diagrams?|tables?|captions?|pixels?)\b|"
    r"\bdpi\b|copyright|privacy|cookies?|advertis|javascript|password|sign in|"
    r"ignore (?:the |all )?(?:previous|prior)|\b(?:system prompt|powershell|cmd\.exe)\b|"
    r"www\.|https?://|[<>@]", re.I)


def _extract(index, html):
    page = _Guidance()
    page.feed(html)
    page.close()
    text = "".join(page.parts)
    if _URLS[index].startswith("https://pubs.aip.org/"):
        # AIP 同页有多种期刊，只采用 POF 专节。边界不清时不返回其他刊物要求。
        sections = re.findall(
            r"Physics\s+of\s+Fluids\s*\(POF\)(.*?)Physics\s+of\s+Plasmas\s*\(POP\)", text, re.S | re.I)
        if len(sections) != 1:
            return []
        text = sections[0]
    selected = []
    for raw in text.splitlines():
        if not 8 <= len(raw.strip()) <= 2500:
            continue
        # 只保留完整短句，避免截掉例外、否定或单位。排除图表尺寸示例。
        for sentence in re.split(r"(?<=[.!?。！？])\s+(?=[A-Z\u4e00-\u9fff])", raw):
            line = " ".join(sentence.split())
            if (not 12 <= len(line) <= 350 or _EXCLUDE.search(line)
                    or not _FORMAT.search(line) or line in selected or P._clean(line) != line):
                continue
            selected.append(line)
            if len(selected) >= 16:
                return selected
    return selected


def _run(index):
    try:
        _endpoint(index)
        lines = _extract(index, _get_html(index))
        if not lines:
            return _result(False, "官网未提取到可靠的格式文字，请核对指南原页。")
        return _result(True, f"已筛选 {len(lines)} 条公开指南文字，请核对稿型和投稿阶段。", "\n".join(lines))
    except (socket.timeout, TimeoutError):
        return _result(False, "官网查询超时，未重试。")
    except ssl.SSLError:
        return _result(False, "无法验证官网安全连接或证书，已停止。")
    except socket.gaierror:
        return _result(False, "无法解析期刊官网地址，请检查网络可用性。")
    except PermissionError:
        return _result(False, "当前环境禁止访问网络，已停止。")
    except (OSError, http.client.HTTPException):
        return _result(False, "无法连接期刊官网或响应异常，请检查网络。")
    except ValueError:
        # 不直接打印远端提供的报错、头部、地址或本机异常。
        return _result(False, "官网地址或响应未通过校验。重定向、超限及不支持的页面均已拒绝。")
    except Exception:
        return _result(False, "查询未完成，未使用其他来源。")


def handle(raw):
    match = re.fullmatch(rb"S1 (0|[1-9][0-9]{0,3})(?:\r?\n)?", raw) if type(raw) is bytes else None
    if not match or int(match[1]) >= len(_URLS):
        return _result(False, "只接受本次已授权的 S1 期刊序号。")
    index = int(match[1])
    # 单次独立进程中覆盖 DNS 等不服从套接字超时的阶段。超时后进程随主线程结束。
    result = queue.Queue(maxsize=1)
    worker = threading.Thread(target=lambda: result.put(_run(index)), daemon=True)
    worker.start()
    try:
        return result.get(timeout=TIME_LIMIT)
    except queue.Empty:
        return _result(False, "本次官网查询已超时，未重试。")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        data = (_result(False, "不接收命令行参数。") if argv else handle(sys.stdin.buffer.read(16)))
    except (AttributeError, OSError, ValueError, RuntimeError):
        data = _result(False, "未收到有效的单次授权请求。")
    print(json.dumps(data, ensure_ascii=True, separators=(",", ":")), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
