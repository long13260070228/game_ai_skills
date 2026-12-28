"""Compare intended paths and actual edits. Classification cannot grant approval."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import client_probe
import worktree

INTENTS = ("fix", "feature", "major", "framework", "shared", "registration", "unknown")
NO, CHECK, YES = "未触发", "待核实", "需要"
CORE = {"windowbase", "windowactivitybase", "dataactivitybase", "database", "hotbehaviour",
        "bhvmanager", "socketrequestbase", "tabpanelbase", "tabpanelactivitybase", "windowqueue"}
MIXED = {"datamanager", "datawindow", "datamenubtn", "datawindowqueue", "ui", "main",
         "activityrequestmanager", "featureswitcher", "gapprequesttype", "gglobalevent", "gredpoint"}


def classify(path, intent):
    """Keep main-project authorization independent of the design review decision."""
    p = path.casefold()
    parts = p.split("/")
    stem = Path(p).stem
    if p.startswith(("openspec/changes/", "openspec/specs/")) and p.endswith(".md"):
        return NO, NO, "OpenSpec 文档或任务勾选，仅判断此文件，代码与资源另行核对"
    design = YES if intent in ("feature", "major", "shared", "framework") else (
        CHECK if intent == "unknown" else NO)
    if any("motionframework" in part or "ilruntime" in part or part == "ilr" for part in parts):
        return YES, YES, "ILRuntime / MotionFramework 或其产物，核对具体范围"
    if parts[0] in ("assets", "packages", "packageslocal", "projectsettings", "platforms"):
        if "common" in parts or "framework" in parts or stem.endswith("base"):
            design = YES if design == YES else CHECK
        return YES, design, "Unity 主工程，含脚本、资源、生成文件"
    if p == "game/gameex_project.csproj":
        return CHECK, design if design == YES else CHECK, "仅维护 Compile 无需额外授权，另查构建目标和写入范围"
    if not p.startswith("game/scripts/"):
        return CHECK, design if design == YES else CHECK, "未映射路径，核对实际职责和写入范围"
    if stem in CORE or "framework" in parts:
        return NO, YES, "热更框架或基类实现"
    if stem in MIXED:
        if intent != "registration" and design != YES:
            design = CHECK
        return NO, design, "核对是否仅按现有机制登记，通用行为变化须审图"
    if client_probe.role(p) == "shared":
        return NO, YES, "公共目录，核对是否为共享实现"
    if stem.endswith(("base", "manager", "helper", "utils")) and design != YES:
        design = CHECK
    return NO, design, "热更业务候选，核实职责、调用方和契约"


def normalize(root, raw):
    """Keep lexical file names for comparison, rejecting escapes and linked targets."""
    name = Path(raw.replace("\\", "/"))
    if name.is_absolute() or name.drive or ".." in name.parts or not name.parts:
        raise ValueError(f"请使用工程根相对文件路径 {raw}")
    path = root / name
    if path.resolve() != path or path.is_dir():
        raise ValueError(f"链接或目录需逐文件核对 {raw}")
    return name.as_posix()


def align_plan(plan, changes):
    """Pair unique case-only differences without swallowing either half of a rename."""
    adjusted = set(plan)
    for item in plan - changes:
        candidates = [p for p in changes if p.casefold() == item.casefold()]
        if len(candidates) == 1 and candidates[0] not in adjusted:
            print("计划路径大小写待核", item, "→", candidates[0])
            adjusted.remove(item)
            adjusted.add(candidates[0])
    return adjusted


def semantic_scope(root, paths, configuration):
    """Resolve declared owners, partial files and real callers before classifying edits."""
    from semantic_index import analyze
    files = {p for p in paths if p.casefold().startswith("game/scripts/") and
             p.casefold().endswith(".cs") and (root / p).is_file()}
    if not files:
        return set(), set()
    try:
        index = analyze(root, [], configuration, paths=files)
    except (OSError, ValueError, ET.ParseError, subprocess.TimeoutExpired) as error:
        print("语义分析不可用，职责待核", error)
        return set(), files
    unresolved = set(files)
    shared = set()
    declarations, methods, callers = defaultdict(list), defaultdict(list), defaultdict(list)
    names = {p.casefold(): p for p in files}
    for item in index["types"]:
        declarations[item["owner"]].append(item["site"].rsplit(":", 1)[0])
    for method in index["methods"]:
        if method["site"].rsplit(":", 1)[0].casefold() in names:
            methods[method["owner"]].append(method)
    for call in index["calls"]:
        callers[call["target"]].append(call["site"])
    for owner, parts in sorted(declarations.items()):
        selected = {names[p.casefold()] for p in parts if p.casefold() in names}
        if not index["errorCount"] and not index["unresolved"]:
            unresolved -= selected
        if any(client_probe.role(p) == "shared" for p in parts):
            shared.update(selected)
        print("声明", owner, *parts)
        for method in methods[owner]:
            sites = callers[method["id"]]
            if sites:
                print("调用位置", method["id"], len(sites), *sites[:5])
    if unresolved:
        print("未完整解析类型、调用方或编译配置", *sorted(unresolved))
    return shared, unresolved


def references(root, paths):
    """Give caller leads, not a claim of complete symbol or reflection analysis."""
    targets = {Path(p).stem for p in paths if p.casefold().endswith(".cs")}
    if not targets:
        return
    pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, sorted(targets))) + r")\b")
    hits = {t: [] for t in targets}
    for p in sorted(client_probe.sources(root)):
        text = (root / p).read_text(encoding="utf-8-sig", errors="replace")
        for name in set(pattern.findall(text)):
            if Path(p).stem != name:
                hits[name].append(p)
    for name, files in sorted(hits.items()):
        print("热更词干引用候选", name, len(files), *files[:3])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--intent", choices=INTENTS, default="unknown")
    parser.add_argument("--configuration", choices=("Debug", "Release"), default="Debug")
    parser.add_argument("--plan", nargs="+", metavar="FILE", help="计划修改的根相对文件路径")
    parser.add_argument("--compare", type=Path, help="client_probe 任务快照，按实际变化复核")
    args = parser.parse_args()
    if not args.plan and not args.compare:
        parser.error("请提供 --plan 或 --compare")
    try:
        root = client_probe.locate(args.root, comparing=bool(args.compare))
        plan = {normalize(root, p) for p in args.plan or []}
        changes = {}
        if args.compare:
            _, changes = worktree.compare(args.compare, worktree.capture(root))
        paths = set(changes) if args.compare else plan
        attention = False
        if args.compare and sys.platform == "win32":
            adjusted = align_plan(plan, paths)
            attention = adjusted != plan
            plan = adjusted
        shared, unresolved = semantic_scope(root, paths, args.configuration)
        if args.compare:
            unresolved.update(p for p in paths if p.casefold().startswith("game/scripts/")
                              and p.casefold().endswith(".cs") and not (root / p).is_file())
        attention |= bool(unresolved)
        print("只做范围提示。人工审核和手动授权各自核实，脚本不批准任何修改。")
        for p in sorted(paths):
            scope = ""
            if args.compare:
                scope = ("计划内" if p in plan else "计划外" if plan else "未提供计划") + " " + changes[p]
                attention |= p not in plan or "待核" in changes[p]
            auth, design, reason = classify(p, args.intent)
            if p in shared and not (args.intent == "registration" and Path(p).stem.casefold() in MIXED):
                design, reason = YES, "声明涉及公共目录，按共享行为审图"
            elif p in unresolved and design == NO:
                design, reason = CHECK, "未能核实声明与调用范围"
            print(f"{p} {scope} | 第1项手动授权 {auth} | 第6项设计审核 {design} | {reason}")
            attention |= auth != NO or design != NO
        if args.compare:
            for p in sorted(plan - paths):
                print("计划中未检测到变化", p)
            print("实际变化路径", len(paths))
        references(root, unresolved | {p for p in paths if not (root / p).is_file()})
        return int(attention)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
