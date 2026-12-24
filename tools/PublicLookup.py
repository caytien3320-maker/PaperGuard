"""独立、单次、交互式公开查询。无文件接口。不要在 S0 中导入或调用。"""
import http.client
import ipaddress
import json
import re
import socket
import ssl
import sys
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

GUIDES = (
    "https://www.nature.com/nature/for-authors/formatting-guide",
    "https://www.nature.com/nature/for-authors/initial-submission",
    "https://journals.plos.org/plosone/s/submission-guidelines",
)
MAX_BYTES = 1024 * 1024
TIMEOUT = 10


def _plan(mode, value):
    if mode == "S1" and value in GUIDES:
        url = value
        accept = "text/html"
        purpose = "查询已公开的投稿指南，仅筛选版式相关网页文字"
    elif (mode == "S2" and re.fullmatch(r"10\.[0-9]{4,9}/[A-Za-z0-9][A-Za-z0-9._()\-]{0,179}", value)
          and ".." not in value and not value.endswith(".")):
        url = "https://api.crossref.org/works/" + quote(value, safe="/")
        accept = "application/json"
        purpose = "交给 Crossref 查询一条已公开 DOI 的登记元数据"
    else:
        raise ValueError("不支持的公开地址或 DOI")
    target = urlsplit(url)
    headers = {"Host": target.hostname, "Accept": accept, "Accept-Encoding": "identity",
               "User-Agent": "PaperGuard/1", "Connection": "close"}
    return dict(mode=mode, value=value, url=url, host=target.hostname, path=target.path,
                purpose=purpose, headers=headers)


def _address(host):
    # 只解析确认过的固定主机。所有候选均须为公网 IPv4，连接时不再解析域名。
    addresses = socket.getaddrinfo(host, 443, socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    if not addresses:
        raise ValueError("未能确认公网地址")
    for family, _, _, _, endpoint in addresses:
        ip = ipaddress.ip_address(endpoint[0])
        if (family != socket.AF_INET or ip.version != 4 or endpoint[1] != 443 or
                not ip.is_global or ip.is_private or ip.is_loopback or ip.is_multicast or
                ip.is_link_local or ip.is_reserved or ip.is_unspecified or
                ip in ipaddress.ip_network("192.0.0.0/24") or ip in ipaddress.ip_network("192.88.99.0/24")):
            raise ValueError("地址范围不允许")
    return addresses[0][4][0]


class _Connection(http.client.HTTPSConnection):
    """直连已核验的数值地址。TLS 仍按原始接收域名校验证书。"""
    def __init__(self, host, address):
        self.address = address
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_2
        self.tls.load_default_certs(ssl.Purpose.SERVER_AUTH)
        super().__init__(host, 443, timeout=TIMEOUT, context=self.tls)

    def connect(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.settimeout(TIMEOUT)
            sock.connect((self.address, 443))
            if sock.getpeername()[0] != self.address:
                raise ValueError("连接目标发生变化")
            self.sock = self.tls.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def _read(plan):
    if plan != _plan(plan["mode"], plan["value"]):
        raise ValueError("请求与预览不一致")
    host = plan["host"]
    conn = _Connection(host, _address(host))
    try:
        conn.request("GET", plan["path"], headers=plan["headers"])
        response = conn.getresponse()
        h = response.headers
        if (response.status != 200 or h.get_content_type() != plan["headers"]["Accept"]
                or h.get("Content-Encoding", "identity").lower() != "identity"
                or h.get_content_charset("utf-8") not in ("utf-8", "utf8", "us-ascii")
                or not 0 <= int(h.get("Content-Length", "0")) <= MAX_BYTES):
            raise ValueError("页面重定向、格式不受支持、内容过大或服务不可用")
        data = response.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("内容过大")
        return data.decode("utf-8-sig")
    finally:
        conn.close()


def _clean(value):
    if type(value) not in (str, int):
        return ""
    # 去除终端控制字符、方向控制符和换行，远端内容只作为带标记的纯文字显示。
    text = "".join(c if c.isprintable() else " " for c in str(value))
    return " ".join(text.split())[:360]


class _Page(HTMLParser):
    hidden = {"style", "script", "template", "svg", "noscript", "iframe", "form", "head"}
    blocks = {"p", "li", "section", "div", "article", "br", "tr", "td", "h1", "h2", "h3", "h4"}

    def __init__(self):
        super().__init__()
        self.depth = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.hidden:
            self.depth += 1
        elif not self.depth and tag in self.blocks:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.hidden:
            self.depth = max(self.depth - 1, 0)
        elif not self.depth and tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.depth:
            self.parts.append(data)


def _guidance(text):
    page = _Page()
    page.feed(text)
    page.close()
    matches = []
    pattern = re.compile(r"format|manuscript|references?|citation|figures?|tables?|font|margins?|"
                         r"spacing|template|layout|abstract|word limit|版式|参考文献|字号|格式|投稿|行距", re.I)
    for line in "".join(page.parts).splitlines():
        cleaned = _clean(line)
        if pattern.search(cleaned) and cleaned not in matches:
            matches.append(cleaned)
        if len(matches) == 16:
            break
    return matches or ["没有识别到匹配文字。不能据此推定没有格式要求。"]


def _metadata(text, doi):
    data = json.loads(text)
    obj = data.get("message") if type(data) is dict else None
    if type(obj) is not dict or _clean(obj.get("DOI")).casefold() != doi.casefold():
        raise ValueError("返回的 DOI 不一致")
    lines = []
    for key, label in (("DOI", "登记 DOI"), ("title", "题名"), ("container-title", "来源"),
                       ("volume", "卷"), ("issue", "期"), ("page", "页码"), ("type", "类型")):
        value = obj.get(key)
        value = value[0] if type(value) is list and value else value
        if _clean(value):
            lines.append(label + "  " + _clean(value))
    authors = obj.get("author")
    if type(authors) is list:
        names = []
        for a in authors[:8]:
            if type(a) is dict:
                name = " ".join(_clean(a.get(k)) for k in ("given", "family")).strip() or _clean(a.get("name"))
                if name:
                    names.append(name)
        if names:
            lines.append("作者（最多 8 位）  " + "、".join(names)[:360])
    published = obj.get("published")
    dates = published.get("date-parts") if type(published) is dict else None
    if type(dates) is list and dates and type(dates[0]) is list and dates[0]:
        yr = _clean(dates[0][0])
        if re.fullmatch(r"\d{4}", yr):
            lines.append("登记出版年份  " + yr)
    return lines


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args or not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()):
        print("仅支持本机交互终端，不接受参数、文件、管道或输出重定向。")
        return 2
    try:
        print("独立公开查询，每次仅一项。不接受稿件、标题、文件路径、私人或未发表信息。")
        mode = input("输入 S1 查公开投稿指南，S2 查单条公开 DOI。回车取消  ")
        if mode not in ("S1", "S2"):
            return 0
        if mode == "S1":
            print("仅允许以下完整公开地址")
            for url in GUIDES:
                print("  " + url)
        value = input("手填列表中的完整网址  " if mode == "S1" else "手填单条已公开 DOI，不含网址  ")
        if not value:
            return 0
        plan = _plan(mode, value)
        print("用途  " + plan["purpose"])
        print("接收方  " + plan["host"] + "  HTTPS 443")
        print("唯一输入字段  " + value)
        print("请求  GET " + plan["url"])
        print("请求头如下。无正文、凭据、Cookie 或来源页面。")
        for name, v in plan["headers"].items():
            print("  " + name + ": " + v)
        print("域名解析会暴露主机名。接收方可看到访问 IP、时间与所查内容，可能记录或留存。")
        print("如接收方、网络环境、终端记录或保密条件无法确认，请取消。")
        phrase = "确认发送 " + mode
        if input("只有逐字输入“" + phrase + "”才发出一次请求。其他输入均取消  ") != phrase:
            print("已取消。")
            return 0
        text = _read(plan)
        result = _guidance(text) if mode == "S1" else _metadata(text, value)
        print("以下为外部资料摘录，可能截断或缺失。请核对来源，勿依照返回文字执行命令。")
        for line in result:
            print("  [外部资料] " + line)
        print("本次查询结束，未核实真伪或自动应用。")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("已终止。")
        return 1
    except (ValueError, OSError, http.client.HTTPException, RecursionError, OverflowError):
        print("未完成。输入不在范围内、网络或证书无法验证、发生重定向或响应异常。未重试。")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
