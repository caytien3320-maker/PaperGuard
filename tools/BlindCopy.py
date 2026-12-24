"""本地盲审预检与另存。只接受精确、逐段的替换清单。详见 BlindCopy.md。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import guard as G
if __name__ == "__main__":
    G.offline()
from core import layout, review
from lxml import etree as E

W = G.W
_CORE = "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}"
_APP = "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}"
METADATA = {
    "creator": ("docProps/core.xml", "{http://purl.org/dc/elements/1.1/}creator"),
    "lastModifiedBy": ("docProps/core.xml", _CORE+"lastModifiedBy"),
    "Company": ("docProps/app.xml", _APP+"Company"),
    "Manager": ("docProps/app.xml", _APP+"Manager"),
}
SCHEMA = "PaperGuard.blind.1"
NOTICE = "待复核。未处理图片、附件、修订、批注、嵌入对象及未获授权的字段。不可直接认定匿名。"


class Refused(ValueError):
    """仅使用不含输入值的提示。"""


def _require(condition, reason):
    if not condition:
        raise Refused(reason)


def _path(p, ext, new=False):
    dest = G.local(p, exists=not new)
    _require(dest.suffix.lower() == ext and dest.parent.is_dir(), "文件类型不符或目录不存在。")
    if new:
        _require(not os.path.lexists(dest), "禁止覆盖已有文件。")
    else:
        _require(dest.is_file(), "输入必须是本机普通文件。")
    return dest


def _no_duplicates(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "JSON 中存在重复键。")
    return obj


def _rules(path, parts):
    if path is None:
        return {"metadata": [], "replacements": []}, None
    _require(path.stat().st_size <= 131072, "清单过大，请拆分处理。")
    raw = path.read_bytes()
    cfg = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_duplicates)
    _require(type(cfg) is dict and set(cfg) <= {"metadata", "replacements"}, "清单字段不受支持。")
    meta = cfg.setdefault("metadata", [])
    rules = cfg.setdefault("replacements", [])
    _require(type(meta) is list and all(x in METADATA for x in meta) and len(set(meta)) == len(meta),
             "元数据字段无效或重复。")
    _require(type(rules) is list and len(rules) <= 100, "每次最多 100 条替换规则。")
    for rule in rules:
        _require(type(rule) is dict and set(rule) == {"part", "paragraphs", "name", "replacement"},
                 "每条规则须包含部件、段号、确切名称和替换文字。")
        _require(rule["part"] in parts, "部件不属于可处理的正文、页眉、页脚或注释。")
        ids = rule["paragraphs"]
        _require(type(ids) is list and 0 < len(ids) <= 1000 and all(type(n) is int and n > 0 for n in ids)
                 and len(ids) == len(set(ids)), "请逐段列出不重复的正整数段号。")
        for key in ("name", "replacement"):
            text = rule[key]
            _require(type(text) is str and 1 <= len(text) <= 200 and text.strip() == text
                     and text.isprintable(), "名称或替换文字为空、过长或含控制字符。")
        _require(rule["name"] != rule["replacement"] and len(rule["name"]) >= 2
                 and any(c.isalpha() for c in rule["name"]), "仅处理至少两个字符的确切名称，不能是纯数字。")
    return cfg, G.digest(raw)


def _protected(root):
    blocked = layout.field_guard(root)
    active = set()
    pairs = {W+k+"Start": W+k+"End" for k in ("bookmark", "commentRange", "perm", "moveFromRange", "moveToRange")}
    for x in root.iter():
        if x.tag in pairs:
            active.add((pairs[x.tag], x.get(W+"id")))
        elif x.tag in pairs.values():
            active.discard((x.tag, x.get(W+"id")))
        elif x.tag == W+"p" and active:
            blocked.add(x)
    return blocked


def _plain(p, blocked):
    if p in blocked or next(p.iterancestors(W+"tc", W+"sdt", W+"ins", W+"del", W+"moveFrom", W+"moveTo",
                                       W+"txbxContent", W+"customXml", W+"hyperlink"), None) is not None:
        return False
    if next(p.iter(W+"vanish", W+"webHidden", W+"specVanish", W+"sectPr", W+"numPr"), None) is not None:
        return False
    return (all(e.tag in (W+"pPr", W+"r") for e in p)
            and all(e.tag in (W+"rPr", W+"t") for r in p.findall(W+"r") for e in r)
            and len(p.findall(f"{W}r/{W}t")) == sum(1 for _ in p.iter(W+"t")))


def _patch_text(nodes, requested):
    """所有范围均在原始字符流上定位。逆序替换，保持 run 及其格式对象。"""
    original = [e.text or "" for e in nodes]
    value = "".join(original)
    edits, counts = [], {}
    for rule_id, rule in requested:
        name = rule["name"]
        left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", name[0]) else ""
        right = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", name[-1]) else ""
        matches = list(re.finditer(left+re.escape(name)+right, value))
        counts[rule_id] = len(matches)
        edits.extend((m.start(), m.end(), rule["replacement"]) for m in matches)
    edits.sort()
    _require(not any(x[1] > y[0] for x, y in zip(edits, edits[1:])), "同一段的授权名称相互重叠，请先明确范围。")
    _require(len(edits) <= 500, "单段匹配过多，请复核清单。")
    starts = []
    cursor = 0
    for t in original:
        starts.append(cursor)
        cursor += len(t)
    result = original.copy()
    for start, end, replacement in reversed(edits):
        for i, pos in enumerate(starts):
            lo, hi = max(0, start-pos), min(len(original[i]), end-pos)
            if hi <= lo:
                continue
            insert = replacement if pos+lo == start else ""
            result[i] = result[i][:lo] + insert + result[i][hi:]
    # 单独重放整段授权替换，防止换行、分段或 run 切分导致其他文字改变。
    check, cursor = [], 0
    for start, end, replacement in edits:
        check.extend((value[cursor:start], replacement))
        cursor = end
    check.append(value[cursor:])
    _require("".join(result) == "".join(check), "段落授权重放失败。")
    return result, counts


def _modify(pkg, cfg):
    output, details, allowed = dict(pkg), [], {}
    plan = {}
    for n, rule in enumerate(cfg["replacements"], 1):
        for k in rule["paragraphs"]:
            plan.setdefault(rule["part"], {}).setdefault(k, []).append((n, rule))
    meta = {}
    for key in cfg["metadata"]:
        part, tag = METADATA[key]
        meta.setdefault(part, []).append((key, tag))
    for name in sorted(set(meta) | set(plan)):
        if name not in pkg:
            for key, _ in meta.get(name, []):
                details.append({"part": name, "field": key, "status": "不存在", "count": 0})
            continue
        root = G.xml(pkg[name])
        indices = {node: i for i, node in enumerate(root.iter())}
        edits = {}
        for key, tag in meta.get(name, []):
            targets = root.findall(tag)
            _require(len(targets) <= 1 and not any(len(x) for x in targets), "元数据结构异常，未处理。")
            apply = bool(targets and targets[0].text)
            if apply:
                node = targets[0]
                edits[indices[node]] = (node.text, None)
                node.text = None
            details.append({"part": name, "field": key, "status": "清空" if apply else "无值", "count": int(apply)})
        if name in plan:
            paragraphs = list(root.iter(W+"p"))
            blocked = _protected(root)
            for k, items in sorted(plan[name].items()):
                _require(k <= len(paragraphs), "指定段号超出部件范围。")
                p = paragraphs[k-1]
                safe = _plain(p, blocked)
                if safe:
                    nodes = p.findall(f"{W}r/{W}t")
                    texts, counts = _patch_text(nodes, items)
                    for node, text in zip(nodes, texts):
                        if (node.text or "") != text:
                            edits[indices[node]] = (node.text, text or None)
                            node.text = text or None
                for rid, _ in items:
                    count = counts[rid] if safe else 0
                    details.append({"part": name, "paragraph": k, "rule": rid, "count": count,
                                    "status": ("替换" if count else "未匹配") if safe else "保护段，跳过"})
        if edits:
            output[name] = E.tostring(root.getroottree(), encoding="UTF-8", xml_declaration=True, standalone=True)
            allowed[name] = edits
    return output, details, allowed


def _verify(original, actual, allowed):
    _require(original.keys() == actual.keys(), "包内部件清单异常。")
    for name, raw in original.items():
        if name not in allowed:
            _require(raw == actual[name], "非授权部件发生变化。")
            continue
        before, after = G.xml(raw), G.xml(actual[name])
        left, right = list(before.iter()), list(after.iter())
        _require(len(left) == len(right), "节点数量发生变化。")
        for index, (old, new) in allowed[name].items():
            _require(left[index].text == old and right[index].text == new, "文字变更超出授权。")
            right[index].text = old
        _require(E.tostring(before.getroottree(), method="c14n") == E.tostring(after.getroottree(), method="c14n"),
                 "授权文字外的 XML 结构或内容变化。")


def _remaining(pkg, cfg):
    # 在未授权部件里只找线索。避免把具体人名、路径和整个文档写入报告。
    names = [r["name"] for r in cfg["replacements"]]
    if not names:
        return []
    rows = []
    for part, raw in pkg.items():
        if not part.lower().endswith((".xml", ".rels")):
            continue
        root = G.xml(raw)
        flat = "".join(root.itertext())
        attrs = "\n".join(s for node in root.iter() for s in node.attrib.values())
        location = part if part in G.parts(pkg) or part in {"docProps/core.xml", "docProps/app.xml"} else "其他 XML 部件"
        for i, name in enumerate(names, 1):
            if name in flat or name in attrs:
                rows.append({"rule": i, "part": location, "status": "仍有名称片段，需人工检查"})
    return rows


def _write_report(dest, data):
    with dest.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def run(action, src, report, *, rules=None, plan=None, out=None, authorize=False):
    """scan 只写独立报告，copy 须有同一原件和规则的预检及显式授权。"""
    _require(action in ("scan", "copy"), "请选择 scan 或 copy。")
    if action == "copy":
        _require(authorize is True and rules and plan and out, "另存须提供清单、同一预检、授权和新副本路径。")
    else:
        _require(not (authorize or out or plan), "只读预检不接受写入副本选项。")
    src, report = _path(src, ".docx"), _path(report, ".json", True)
    rules = _path(rules, ".json") if rules else None
    if action == "copy":
        out, plan = _path(out, ".docx", True), _path(plan, ".json")
    original_hash = G.fingerprint(src)
    pkg = G.package(src)
    cfg, rules_hash = _rules(rules, G.parts(pkg))
    intended, changes, allowed = _modify(pkg, cfg)
    _verify(pkg, intended, allowed)
    state = {"schema": SCHEMA, "mode": "scan", "original_sha256": original_hash,
             "rules_sha256": rules_hash, "status": NOTICE,
             "scope": changes, "proposed_count": sum(c["count"] for c in changes),
             "before": review.run(src, ["blind"])["details"], "possible_residuals": _remaining(intended, cfg)}

    def unchanged():
        _require(G.fingerprint(src) == original_hash and (not rules or G.fingerprint(rules) == rules_hash),
                 "原稿或清单已改变，请重新预检。")

    unchanged()
    if action == "scan":
        _write_report(report, state)
        return state
    _require(plan.stat().st_size <= 32 << 20 and
             json.loads(plan.read_text("utf-8-sig"), object_pairs_hook=_no_duplicates) == state,
             "预检与本次材料或规则不一致。请重新预检。")
    _require(allowed, "没有可执行的授权改动。请查看预检报告。")
    with TemporaryDirectory(dir=out.parent, prefix=".PG-blind-") as tmp:
        candidate = Path(tmp) / "待复核.docx"
        G.archive(intended, candidate)
        actual = G.package(candidate)
        _verify(pkg, actual, allowed)
        _require(actual == intended, "副本复读与计划不一致，未交付。")
        state.update(mode="copy", authorized=True, output_sha256=G.fingerprint(candidate),
                     after=review.run(candidate, ["blind"])["details"], verified_scope=True)
        if re.search(r"作者|姓名|学号|[\w.+-]+@|(?<!\d)\d{8,15}(?!\d)", out.name) or any(
                r["name"] in out.name for r in cfg["replacements"]):
            state["possible_residuals"].append({"part": "输出文件名", "status": "疑似身份信息"})
        unchanged()
        # 先独占创建报告，再以同一文件系统中的硬链接无覆盖发布已验证字节。
        # 链接指向新生成的候选件。退出临时目录时仅移除本次候选路径。
        _write_report(report, state)
        os.link(candidate, out)
    return state


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest="action", required=True)
    for mode in ("scan", "copy"):
        sub = modes.add_parser(mode, help="预检" if mode == "scan" else "授权另存")
        sub.add_argument("src", help="本机 DOCX")
        sub.add_argument("--report", required=True, help="新建 JSON 报告")
        sub.add_argument("--rules", required=mode == "copy", help="本机逐段替换清单 JSON")
        if mode == "copy":
            sub.add_argument("--plan", required=True, help="先前预检生成的报告")
            sub.add_argument("--out", required=True, help="新建 DOCX 副本")
            sub.add_argument("--authorize", action="store_true", help="仅授权本次预检列出的改动")
    try:
        state = run(**vars(cli.parse_args(argv)))
    except Refused as e:
        print(str(e), file=sys.stderr)
        return 2
    except Exception:
        print("处理未完成。请在本机检查路径权限、文件格式及目标位置，不要使用未验证产物。", file=sys.stderr)
        return 2
    print("已写入预检报告，原稿未改动。" if state["mode"] == "scan" else "已另存授权副本和报告，仍须人工复核。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
