"""PaperGuard 独立终端入口。只从当前本机终端接收材料，不接受文件参数。"""
import json
import math
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True

try:
    from core import guard as G
    G.offline()
    from core import main as engine
except ImportError as exc:
    print(f"缺少本地核心或依赖（{exc.name}）。请使用配有依赖的 Python 3.12。")
    raise SystemExit(2)

SKILLS = {
    "paper-guard": "本地工作台", "paper-format": "单栏投稿排版",
    "paper-template": "模板与样刊解析", "paper-reference": "仅整理文末文献",
    "paper-ref-check": "文献与引文核对", "paper-figure": "图件检查与导出",
    "paper-table": "表格检查与三线表", "paper-equation": "公式检查",
    "paper-language": "语言提示", "paper-data-check": "数据一致性线索",
    "paper-statistics": "统计表达", "paper-logic": "结构与论证",
    "paper-review": "规则初审", "paper-integrity": "诚信线索",
    "paper-blind": "盲审风险检查", "paper-compare": "版本对照",
    "paper-submission": "投稿前检查", "paper-privacy": "隐私自检",
    "paper-recovery": "从快照恢复",
}
CHECKS = {
    "paper-ref-check": ["references"], "paper-table": ["table"], "paper-equation": ["equation"],
    "paper-language": ["language"], "paper-data-check": ["data"], "paper-statistics": ["statistics"],
    "paper-logic": ["logic"], "paper-review": ["review", "logic", "statistics"],
    "paper-integrity": ["integrity"], "paper-blind": ["blind"],
    "paper-submission": ["submission", "headings", "captions", "links", "references", "figures"],
}
LABELS = {**engine.review.LABELS, "review": "规则初审", "references": "引文核对", "figures": "图件 DPI"}
DOC = (".docx",)
TEMPLATE = (".docx", ".pdf", ".json")
GUIDE = (".txt", ".html", ".htm", ".pdf")
IMAGES = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp")


class Cancelled(Exception):
    pass


def safe(text):
    """显示本机路径、规则和程序提示时去除可能干扰确认的终端控制字符。"""
    return "".join(ch if ch.isprintable() else " " for ch in str(text))[:1200]


def ask(label):
    value = input(label + "  ").strip()
    if value.casefold() in {"q", "退出", "取消"}:
        raise Cancelled
    return value


def yes(label):
    while True:
        answer = ask(label + " [y/N]").casefold()
        if answer in ("y", "yes", "是"):
            return True
        if answer in ("", "n", "no", "否"):
            return False
        print("输入 y 表示是，回车表示否。")


def number(label, low, high, default=None, integer=True):
    while True:
        raw = ask(label + (f" [默认 {default}]" if default is not None else ""))
        if not raw and default is not None:
            return default
        try:
            n = int(raw) if integer else float(raw)
            if math.isfinite(n) and low <= n <= high:
                return n
        except (ValueError, OverflowError):
            pass
        print(f"请输入 {low} 至 {high} 的有效数值。")


def unquote(value):
    """兼容 Windows 拖放的引号，不展开变量、通配符或命令。"""
    raw = value.strip()
    if raw.startswith("& ") and raw[2:3] in ("'", '"'):
        raw = raw[2:]
    for left, right in (('"', '"'), ("'", "'"), ("“", "”"), ("‘", "’")):
        if len(raw) >= 2 and raw[0] == left and raw[-1] == right:
            return raw[1:-1]
    return raw


def choose_file(label, extensions, optional=False):
    prompt = label + "（" + " / ".join(extensions) + ("，可留空" if optional else "") + "）"
    while True:
        raw = unquote(ask(prompt))
        if not raw and optional:
            return None
        try:
            path = G.local(raw)
            if path.is_file() and path.suffix.lower() in extensions:
                return str(path)
        except (OSError, ValueError):
            pass
        print("请确认是所列类型的本地普通文件，避开链接、网络和同步位置。")


def output_folder(source):
    default = Path(source).parent / "PaperGuard 结果"
    if default.is_relative_to(ROOT):
        default = None
    while True:
        hint = f" [回车使用 {safe(default)}]" if default else "（请指定程序目录外的位置）"
        raw = unquote(ask("结果根目录" + hint))
        try:
            path = G.local(raw or default, exists=False)
            if not path.is_relative_to(ROOT) and (not path.exists() or path.is_dir()):
                return str(path)
        except (OSError, ValueError):
            pass
        print("请选择程序目录外、非同步且可写的本机目录。")


def privacy_check():
    # 主动发出审计事件，不调用网络库或启动任何子进程。
    for event in ("socket.connect", "subprocess.Popen"):
        try:
            sys.audit(event, None, None, None, None)
        except PermissionError:
            continue
        raise ValueError("未能验证离线审计钩子，已停止。")
    print("S0 本地自检通过。Python 审计钩子已拦截模拟网络和外部进程事件。")
    print("未检测系统流量、其他应用、终端录制或所有同步软件。请使用私有的本地目录。")


def choose_skill():
    names = list(SKILLS)[1:]
    for i in range(0, len(names), 2):
        left, right = SKILLS[names[i]], SKILLS[names[i+1]]
        print(f"  {i+1:2}  {left}" + " " * max(2, 24 - 2*len(left)) + f"{i+2:2}  {right}")
    return names[number("选择任务编号", 1, len(names), 1) - 1]


def extra_checks():
    keys = list(LABELS)
    print("附加只读检查。按编号用空格或逗号分隔，回车跳过。")
    for start in range(0, len(keys), 4):
        print("    ".join(f"{i+1} {LABELS[keys[i]]}" for i in range(start, min(start+4, len(keys)))))
    while True:
        value = ask("检查项目")
        if not value:
            return []
        values = re.split(r"[\s,，、]+", value)
        if all(v.isdecimal() and len(v) <= 2 and 1 <= int(v) <= len(keys) for v in values):
            return list(dict.fromkeys(keys[int(v)-1] for v in values))
        print("请从上方选择有效编号。")


def fingerprint_inputs(req):
    paths = [Path(req[k]) for k in ("input", "template", "guide", "original") if req.get(k)]
    if req["action"] == "resume":
        paths += [paths[0].parent / name for name in ("原稿快照.docx", "模板规则.json")]
    return {path: G.fingerprint(G.local(path)) for path in paths}


def preview(req):
    """只读预览，不创建输出目录。"""
    if req["action"] not in ("format", "inspect"):
        return
    inspect = req["action"] == "inspect"
    while True:
        info = engine.process({**req, "action": "inspect" if inspect else "journal"})
        if not info.get("ok"):
            raise ValueError("无法确认模板或稿件要求。")
        print("\n" + safe(info["summary"]))
        for line in info.get("lines", [])[:100]:
            print("  " + safe(line))
        if inspect:
            return info["summary"]
        choices = info.get("choices", [])
        if choices:
            print("待核刊名候选    " + " / ".join(safe(c) for c in choices))
        if not yes("需要改填目标刊名或 ISSN 并重看方案吗？"):
            return
        req["journal"] = ask("目标期刊全名、简称或 ISSN，回车改为自动识别")


def settings(skill):
    """各入口只开放对应任务需要的输入，所有材料从交互终端获得。"""
    req = {"privacy": "S0", "checks": [], "refs": False}
    if skill == "paper-template":
        return dict(req, action="inspect", input=choose_file("模板、样刊或规则", TEMPLATE))
    if skill == "paper-compare":
        return dict(req, action="compare", input=choose_file("基准稿", DOC),
                    template=choose_file("待比较稿", DOC))
    if skill == "paper-recovery":
        print("仅恢复完整任务的版式快照。恢复时不复用历史文献修改、检查或联网许可。")
        return dict(req, action="resume", input=choose_file("选择恢复.json", (".json",)),
                    original=choose_file("当时使用的原稿", DOC),
                    template=choose_file("当时的模板或样刊，原任务没有时留空", TEMPLATE, True))
    if skill == "paper-figure":
        src = choose_file("原稿或单张图", DOC + IMAGES)
        mode = number("1 只查 DPI，2 导出原图，3 另存重采样图（不增加原始细节）", 1, 3, 1)
        dpi = number("检查阈值或重采样目标 DPI", 20, 2400, 300)
        width = None if Path(src).suffix.lower() in DOC else number("预计印刷宽度（毫米）", 0.1, 5000, integer=False)
        return dict(req, input=src, action="figures" if mode == 1 else "export",
                    dpi=dpi, width_mm=width, resample=(mode == 3))
    table = skill == "paper-table" and number("1 仅核查表格，2 单栏排版整稿并套三线表", 1, 2, 1) == 2
    if skill in CHECKS and not table:
        if skill == "paper-blind":
            print("只查身份暴露线索，不执行匿名化。")
        if skill == "paper-review":
            print("仅做本机规则初审，未调用模型或同行评议。")
        checks = CHECKS[skill].copy()
        exts = DOC if skill in ("paper-ref-check", "paper-table", "paper-equation") else DOC + (".pdf",)
        src = choose_file("核查材料", exts)
        if src.lower().endswith(".pdf"):
            checks = [k for k in checks if k not in ("references", "figures", "headings")]
        if skill == "paper-review" and yes("另查 CFD 方法线索吗？"):
            checks.append("cfd")
        return dict(req, action="check", input=src, checks=checks)
    if skill not in ("paper-format", "paper-reference") and not table:
        raise ValueError("未识别的任务。")
    only = skill == "paper-reference"
    req.update(action="format", input=choose_file("作者原稿", DOC),
               template=choose_file("可选双栏样刊、模板或规则", TEMPLATE, True),
               journal=ask("刊名、简称或 ISSN，可留空自动识别"),
               guide=choose_file("本地投稿指南", GUIDE, True), onlyrefs=only)
    req["refs"] = only or yes("允许按已识别规则整理文末显示格式（L1）吗？")
    req["square"] = req["refs"] and yes("手动指定文末编号为 [1] 加一个空格，并保留 DOI 显示吗？")
    if only:
        req["checks"] = ["references"]
    else:
        req["three"] = table or yes("同时处理三线表吗？")
        req["snapshot"] = yes("另存恢复快照吗？它会在结果目录保留一份完整原稿。")
        req["checks"] = ["table"] if table else extra_checks()
    return req


def confirm(req):
    action = req["action"]
    scope = {"compare": "仅比较两份 DOCX 的内容与对象", "profile": "另存本地模板规则",
             "resume": "依据快照生成新的单栏副本，重新核验原稿和原模板",
             "check": "只读检查并生成报告", "figures": "只查有效 DPI",
             "export": "另存插值图片，保留原图" if req.get("resample") else "另存原图",
             "format": "仅整理文末文献，保留原栏数" if req.get("onlyrefs") else "整稿排版，生成单栏副本"}
    print("\n执行前核对    S0    " + scope[action])
    for key, label in (("input", "输入"), ("original", "原稿"), ("template", "参照材料"),
                       ("guide", "投稿指南"), ("out", "结果根目录")):
        if req.get(key):
            print(f"  {label}    {safe(req[key])}")
    if action == "format":
        if req.get("square"):
            print("  文末编号    [1] 加一个空格，不改 DOI 显示。")
        elif req.get("refs"):
            print("  文献 L1    允许按模板调整样式、已有编号外观和 DOI 前缀，不补写文献。")
        else:
            print("  未授权文献整理。")
        if req.get("three"):
            print("  表格    套用三线表。")
        if req.get("snapshot"):
            print("  快照    额外保存完整原稿和规则。")
    if req.get("dpi"):
        print(f"  DPI    {req['dpi']}    宽度    {req.get('width_mm') or '取自文档'}")
    if req.get("checks"):
        print("  检查    " + "、".join(LABELS[k] for k in req["checks"]))
    if req.get("excel"):
        print("  另存专项检查工作簿。")
    print("结果单独存放，不覆盖原件。报告可能包含原文，仅供本机审阅。")
    if ask("输入“执行”继续，其他输入取消") != "执行":
        raise Cancelled


def session(skill):
    print("PaperGuard    S0 离线终端    输入 q 可退出")
    if skill == "paper-guard":
        skill = choose_skill()
    print("\n" + SKILLS[skill])
    if skill == "paper-privacy":
        privacy_check()
        return 0
    req = settings(skill)
    evidence = fingerprint_inputs(req)
    inspected = preview(req)
    if req["action"] == "inspect":
        if req["input"].lower().endswith(".json") or inspected == "期刊样刊分析":
            return 0
        if not yes("另存模板规则吗？"):
            return 0
        req["action"] = "profile"
    if req["checks"] or req["action"] in ("figures", "export"):
        req["excel"] = yes("另存专项检查工作簿吗？")
    req["out"] = output_folder(req.get("original") or req["input"])
    confirm(req)
    if fingerprint_inputs(req) != evidence:
        raise ValueError("核对期间材料已变化，未执行。请重新选择。")
    result = engine.process(req, signal=lambda msg: print("  · " + safe(msg), flush=True))
    print("\n" + safe(result["summary"]))
    if result.get("issues"):
        print("  问题与待复核项    " + str(result["issues"]))
    if result.get("folder"):
        print("  结果目录    " + safe(result["folder"]))
    if result.get("result"):
        print("  副本    " + safe(result["result"]))
        print("请在本机核对分页、字体、目录和对象可编辑性。")
    return 0 if result.get("ok") else 2


def self_test():
    privacy_check()
    src = ROOT / "examples" / "单栏原稿.docx"
    pdf = ROOT / "examples" / "双栏样刊.pdf"
    req = dict(privacy="S0", input=str(src), template=str(pdf), refs=False, checks=[], action="journal")
    before = fingerprint_inputs(req)
    preview_plan = engine.process(req)["submission"]
    if (preview_plan["source_columns"], preview_plan["sample_columns"], preview_plan["output_columns"]) != (1, 2, 1):
        raise ValueError("合成样稿栏数识别不符合预期。")
    base = G.local(tempfile.gettempdir())
    if base.is_relative_to(ROOT):
        raise ValueError("系统临时目录位于程序目录内，请更换本机临时目录。")
    with tempfile.TemporaryDirectory(prefix="PaperGuard-test-", dir=base) as tmp:
        result = engine.process({**req, "action": "format", "out": tmp})
        if not result["ok"] or not result.get("result") or before != fingerprint_inputs(req):
            raise ValueError("合成稿核验未通过。")
        job = Path(result["folder"])
        report = json.loads((job / "核验记录.json").read_text(encoding="utf-8"))
        if not report["validation"]["ok"] or G.fingerprint(result["result"]) != report["output_fp"]:
            raise ValueError("自检报告与副本不一致。")
    print("自检通过。单栏原稿和双栏样刊已识别，单栏副本与报告通过复核。临时结果已清理。")
    return 0


def interactive():
    return all(stream and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def main(argv=None):
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        if args == ["--self-test"]:
            return self_test()
        if args in (["--help"], ["-h"]):
            print("本机终端    python -I -B -X utf8 console.py --skill paper-guard")
            print("合成样稿自检    python -I -B -X utf8 console.py --self-test")
            for key, name in SKILLS.items():
                print(f"  {key:22} {name}")
            return 0
        if not args:
            args = ["--skill", "paper-guard"]
        if len(args) != 2 or args[0] != "--skill" or args[1] not in SKILLS:
            raise ValueError("只接受已知技能名或 --self-test，不接受稿件路径和额外参数。")
        if not interactive():
            raise ValueError("请在本机可见终端启动，不接受管道输入、重定向或后台采集。")
        return session(args[1])
    except (EOFError, Cancelled, KeyboardInterrupt):
        print("\n已取消。原件未覆盖。执行中断时请在本机核查未完成的输出。")
        return 1
    except ValueError as exc:
        print("未执行或未完成。", safe(exc))
    except (OSError, zipfile.BadZipFile):
        print("无法访问或解析本地文件，请检查权限、目录和文件格式。")
    except Exception as exc:
        print("未完成。请核查依赖、本地材料和可能的中间结果。", type(exc).__name__)
    return 2


if __name__ == "__main__":
    status = main()
    if (len(sys.argv) == 1 or sys.argv[1] == "--skill") and interactive():
        try:
            input("\n按回车键退出。")
        except (EOFError, KeyboardInterrupt):
            pass
    raise SystemExit(status)
