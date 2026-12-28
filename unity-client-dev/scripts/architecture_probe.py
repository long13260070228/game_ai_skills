"""Review APIs, callers, reverse dependencies and quality in an explicit GameEx scope."""
import argparse
from collections import defaultdict, deque, Counter
import json
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from client_probe import locate, role
from quality_review import quality, specialist_routes
from semantic_index import analyze
from worktree import save


def resolve(index, names, allow_missing=False):
    """Reject ambiguous short names instead of merging unrelated types."""
    result = {}
    for key in names:
        matched = {t["owner"] for t in index["types"] if key in (t["owner"], t["name"])}
        if len(matched) > 1 or (not matched and not allow_missing):
            raise ValueError(f"类型 {key} 未唯一定位 {sorted(matched)}，检查宏、编译项或完整类型名")
        if matched:
            result[key] = matched.pop()
    return result


def effects(index, method):
    """Follow only resolved same-owner forwarding calls, preserving every overload."""
    calls = defaultdict(list)
    for call in index["calls"]:
        if call["kind"] == "call" and call["owner"] == call["dest"]:
            calls[call["method"]].append(call)
    seen = {(method + suffix, False) for suffix in ("", ".get", ".set", ".init", ".add", ".remove")}
    sites = []
    todo = deque(sorted(seen))
    while todo:
        current, deferred = todo.popleft()
        for row in index["findings"]:
            if row["group"] == "effect" and row["method"] == current:
                sites.append(dict(site=row["site"], action=row["detail"], via=current,
                                  deferred=deferred or row.get("deferred", False)))
        for call in calls[current]:
            state = (call["target"], deferred or call["deferred"])
            if state not in seen:
                seen.add(state)
                todo.append(state)
    return sites


def caller_diff(current, before):
    """Match caller signatures, not moving line numbers. Preserve counts of repeated calls."""
    def key(c):
        return c["owner"], c["method"], c["kind"]

    counts = Counter(map(key, current))
    lost = []
    for row in before:
        if counts[key(row)]:
            counts[key(row)] -= 1
        else:
            lost.append(row)
    return lost


def api_rows(index, old, members):
    """Keep old signatures and callers even if the member no longer resolves."""
    def methods(data):
        return {m["id"]: m for m in data.get("methods", [])
                if (m["name"] in members if members else m["visibility"] != "Private")}

    now, then = methods(index), methods(old)
    absent = set(members) - {m["name"] for m in [*now.values(), *then.values()]}
    if absent:
        raise ValueError(f"未找到指定方法 {sorted(absent)}，检查目标类型与宏")
    rows = []
    for key in sorted(now.keys() | then.keys()):
        previous = [c for c in old.get("calls", []) if c["target"] == key]
        callers = [c for c in index["calls"] if c["target"] == key]
        change = "当前"
        if old:
            if key not in now:
                change = "已移除"
            elif key not in then:
                change = "新增"
            elif now[key]["signature"] != then[key]["signature"]:
                change = "声明变化"
            elif now[key]["digest"] != then[key]["digest"]:
                change = "实现或注释变化"
            else:
                change = "未变"
        rows.append(dict(id=key, change=change, declaration=now.get(key) or then[key],
                         previous=then.get(key), callers=callers, oldCallers=previous,
                         missingCallers=caller_diff(callers, previous),
                         addedCallers=caller_diff(previous, callers) if old else [], effects=effects(index, key),
                         previousEffects=effects(old, key) if old else []))
    return rows


def path_back(graph, start, target):
    """Find one shortest return path without claiming all cycles were enumerated."""
    seen = {start}
    todo = deque([(start, [start])])
    while todo:
        current, path = todo.popleft()
        if current == target:
            return path
        for nxt in sorted(graph[current] - seen):
            seen.add(nxt)
            todo.append((nxt, path + [nxt]))
    return []


def dependencies(index, old, owners, shared, design):
    """Compare direct type edges, explicit design constraints and new cycle witnesses."""
    def graph_of(items):
        result = defaultdict(set)
        for edge in items:
            result[edge["owner"]].add(edge["dest"])
        return result

    current = graph_of(index["edges"])
    baseline = graph_of(old.get("edges", []))
    rows = []
    for edge in index["edges"]:
        src, dst = edge["owner"], edge["dest"]
        if src not in owners:
            continue
        paths = index.get("declarationPaths", {})
        is_shared = src in shared or any(role(p) == "shared" for p in paths.get(src, [index["filesByType"].get(src, "")]))
        reverse = is_shared and any(role(p) == "business" for p in paths.get(dst, [index["filesByType"].get(dst, "")]))
        new = bool(old) and dst not in baseline[src]
        cycle = path_back(current, dst, src)
        prior = old and dst in baseline[src] and path_back(baseline, dst, src)
        rows.append(dict(**edge, added=new, reverse=reverse,
                         outsideDesign=src in design and dst not in design[src],
                         cycle=[src, *cycle] if cycle else [], newCycle=bool(old and cycle and not prior)))
    removed = [{"owner": src, "dest": dst} for src in sorted(owners)
               for dst in sorted(baseline[src] - current[src])]
    missing = [{"owner": src, "dest": dst} for src, allowed in design.items()
               for dst in sorted(set(allowed) - current[src])]
    return rows, removed, missing


def read_baseline(path, scope):
    """Reject snapshots from another root, owner set or build configuration."""
    if not path:
        return {}
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict) or raw.get("scope") != scope or not isinstance(raw.get("index"), dict):
        raise ValueError("快照的工程、版本、类型或配置不一致")
    return raw["index"]


def report_for(index, old, args):
    current = resolve(index, args.owner, bool(old))
    prior = resolve(old, args.owner) if old else {}
    mapping = {**prior, **current}
    if any(prior[k] != current[k] for k in prior.keys() & current.keys()):
        raise ValueError("短名指向不同类型，请按完整类型名分别核对")
    shared = {mapping.get(n, n) for n in args.shared}
    if not shared <= set(mapping.values()):
        raise ValueError("--shared 仅可指定当前 --owner 范围内的类型")
    design = json.loads(args.design.read_text(encoding="utf-8-sig")) if args.design else {}
    if not isinstance(design, dict) or (args.design and not design) or any(
            owner not in mapping.values() or not isinstance(targets, list) or
            not all(isinstance(n, str) and n for n in targets) for owner, targets in design.items()):
        raise ValueError("设计应为完整目标类型名到允许依赖的完整类型名数组的映射")
    edges, removed, missing = dependencies(index, old, set(mapping.values()), shared, design)
    api = api_rows(index, old, args.member)
    report = dict(configuration=index["configuration"], files=index["files"], symbols=index["symbols"],
                  owners=mapping, errors=index["errors"], errorCount=index["errorCount"],
                  unresolved=index["unresolved"], api=api, dependencies=edges,
                  removedDependencies=removed, designOnly=missing, compared=bool(old),
                  unknownOwners=sorted(set(prior) - set(current)))
    if args.quality:
        report["quality"] = quality(index, old)
        report["specialists"] = specialist_routes(index)
    return report


def attention(report):
    """Report follow-up items, never infer that a human has approved a change."""
    return bool(report["errorCount"] or report["unresolved"] or report["unknownOwners"] or
                any(e["outsideDesign"] or e["newCycle"] or (e["reverse"] and (e["added"] or not report["compared"]))
                    for e in report["dependencies"]) or
                any(m["change"] in ("已移除", "声明变化", "新增") or m["missingCallers"] or
                    m["addedCallers"] for m in report["api"]))


def render(report, limit):
    print("Roslyn", report["configuration"], report["files"], "个编译项", *report["symbols"])
    print("诊断错误", report["errorCount"], "同名未解析", len(report["unresolved"]),
          "未定位的旧类型", report["unknownOwners"])
    for text in report["errors"] + report["unresolved"][:limit]:
        print("待核", text)
    for entry in report["api"]:
        item = entry["declaration"]
        print(entry["change"], item["site"], " ".join(item["signature"].split()))
        if entry["change"] == "声明变化":
            print("  旧声明", " ".join(entry["previous"]["signature"].split()))
        print("  当前引用", len(entry["callers"]), "旧引用", len(entry["oldCallers"]) if report["compared"] else "未比较")
        for effect in entry["effects"]:
            print("  行为", effect["action"], effect["site"], "回调内" if effect["deferred"] else "")
        for title, rows in (("引用", entry["callers"]), ("旧引用未匹配", entry["missingCallers"]),
                            ("新增引用", entry["addedCallers"])):
            for call in rows[:limit]:
                print(" ", title, call["site"], call["method"] or call["owner"])
            if len(rows) > limit:
                print("  其余", len(rows)-limit, "处见 --json")
    edges = report["dependencies"]
    print("直接依赖", len(edges), "移除", len(report["removedDependencies"]),
          "设计允许但未观察", len(report["designOnly"]))
    groups = (("设计外", "outsideDesign"), ("新增环", "newCycle"), ("新增依赖", "added"), ("反向依赖候选", "reverse"))
    for label, key in groups:
        matches = [e for e in edges if e[key]]
        if matches:
            print(label, len(matches))
            for edge in matches[:limit]:
                print(" ", edge["site"], " → ".join(edge["cycle"] if key == "newCycle" else [edge["owner"], edge["dest"]]))
    if "quality" in report:
        for title, rows in report["quality"].items():
            print(title, len(rows))
            for row in rows[:limit]:
                print(" ", row["site"], row["detail"], row["context"])
        print("性能未测。仅静态候选，量化比较使用 perf_compare.py。")
        for route in report["specialists"]:
            print("专项建议（未执行）", route["skill"], route["evidence"][0], route["reason"])
    print("仅当前配置的源码符号。反射、Prefab、动态分发和运行频率另核对。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--owner", nargs="+", default=[], help="类型短名或完整名")
    parser.add_argument("--member", nargs="+", default=[], help="精确成员名，省略 --owner 时查非私有方法、字段、属性和事件")
    parser.add_argument("--shared", nargs="+", default=[], help="显式指定公共类型")
    parser.add_argument("--design", type=Path, help="已确认的直接依赖映射 JSON")
    parser.add_argument("--configuration", choices=("Debug", "Release"), default="Debug")
    parser.add_argument("--csi", help="Visual Studio Roslyn/csi.exe 路径")
    parser.add_argument("--quality", action="store_true", help="分列性能、命名、说明、改名风险")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--snapshot", action="store_true", help="保存比较起点到系统临时目录")
    mode.add_argument("--compare", type=Path)
    args = parser.parse_args()
    try:
        if args.limit < 1:
            parser.error("--limit 至少为 1")
        root = locate(args.root)
        discover = not args.owner
        if discover and (not args.member or args.snapshot or args.compare or args.design or args.shared or args.quality):
            parser.error("查询可仅给 --member，增量、依赖设计和质量检查需固定 --owner")
        scope = dict(schema=2, root=str(root), configuration=args.configuration, owners=sorted(set(args.owner)))
        old = read_baseline(args.compare, scope)
        index = analyze(root, args.owner, args.configuration, args.csi, args.member if discover else ())
        if discover:
            args.owner = sorted({t["owner"] for t in index["types"]})
            index["methods"] = [m for m in index["methods"] if m["visibility"] != "Private"]
        report = report_for(index, old, args)
        if args.snapshot:
            if index["errorCount"]:
                raise ValueError("存在语义错误，不建立基线。先检查不带 --snapshot 的诊断")
            report["snapshot"] = save(root, dict(scope=scope, index=index))
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            render(report, args.limit)
            if args.snapshot:
                print(report["snapshot"])
        return int(attention(report))
    except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
