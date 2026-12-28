"""Read-only navigation and explicit Compile item checks for GameEx clients."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

PROJECT = Path("Game/GameEx_Project.csproj")
SCRIPTS = Path("Game/Scripts")
REGISTRIES = {"DataManager", "DataWindow", "DataMenuBtn", "DataWindowQueue",
              "UI", "FeatureSwitcher", "ActivityRequestManager", "GRedPoint",
              "GAppRequestType", "GGlobalEvent", "SocketGameAppNotify"}


def locate(start, comparing=False):
    here = start.resolve()
    for root in (here, *here.parents):
        if (root / PROJECT).is_file() and (comparing or (root / SCRIPTS / "Main.cs").is_file()):
            return root
    raise ValueError("找不到 Game/GameEx_Project.csproj 和 Game/Scripts/Main.cs，请指定 --root")


def sources(root):
    return {p.relative_to(root).as_posix() for p in (root / SCRIPTS).rglob("*.cs") if p.is_file()}


def compile_path(node):
    """Accept only literal, unconditional Compile inputs shared by navigation and builds."""
    raw = node.get("Include", "").replace("\\", "/")
    if (set(node.attrib) != {"Include"} or len(node) or not raw or raw.startswith("/") or
            any(s in raw for s in ("*", "?", "$", "@", ";", "..", "%", ":"))):
        raise ValueError("不支持动态、条件或含额外属性的 Compile 项，请用 MSBuild 核对")
    return raw


def role(path):
    """Use the same directory roles for review routing and dependency analysis."""
    parts = set(path.replace("\\", "/").casefold().split("/")[:-1])
    if parts & {"utils", "utility", "ui", "common", "shared", "components"}:
        return "shared"
    if parts & {"windows", "menubtn", "activity", "plugins", "scenemain"}:
        return "business"
    return "unknown"


def includes(tree):
    items = Counter()
    root = tree.getroot()
    supported = set(root.findall("{*}Compile"))
    for group in root.findall("{*}ItemGroup"):
        if not group.attrib:
            supported.update(group.findall("{*}Compile"))
    for node in tree.findall(".//{*}Compile"):
        if node not in supported:
            raise ValueError("不支持条件或嵌套编译组，请用 MSBuild 核对")
        raw = compile_path(node)
        name = (Path("Game") / raw).as_posix()
        if name.casefold().startswith("game/scripts/"):
            items[name] += 1
    if not items:
        raise ValueError("没有找到 Scripts 下的显式 Compile 项")
    return items


def compile_issues(files, items):
    """Stable issue identity includes both spellings, not source line numbers."""
    disk = {p.casefold(): p for p in files}
    project = {p.casefold(): p for p in items}
    counts = Counter(p.casefold() for p in items.elements())
    if len(disk) != len(files):
        raise ValueError("检测到仅大小写不同的多个源文件，请人工检查")
    for key in sorted(disk.keys() | project.keys()):
        if key not in disk:
            yield ["引用的源文件不存在", project[key]]
        elif key not in project:
            yield ["未列入 Compile", disk[key]]
        elif disk[key] != project[key]:
            yield ["大小写不一致", disk[key], project[key]]
        if counts[key] > 1:
            yield [f"重复引用 {counts[key]} 次", project[key]]


def duplicate_types(root, files, items):
    """Report likely top-level collisions separately from deterministic XML errors."""
    names = defaultdict(list)
    pattern = re.compile(r"\bnamespace\s+([\w.]+)\s*([;{])|[{}]|"
                         r"\b(partial\s+)?(?:class|struct|enum|interface)\s+(\w+)(?:\s*<([^>{}]+)>)?")
    for path in sorted(files):
        text = (root / path).read_text(encoding="utf-8-sig", errors="replace")
        text = re.sub(r'//[^\n]*|/\*.*?\*/|@"(?:""|[^"])*"|"(?:\\.|[^"\\])*"|'
                      r"'(?:\\.|[^'\\])'", " ", text, flags=re.S)
        depth, outer, namespace = 0, 0, ""
        for m in pattern.finditer(text):
            if m[1]:
                namespace = m[1] + "."
                depth += int(m[2] == "{")
                outer = depth
            elif m[0] in ("{", "}"):
                depth += 1 if m[0] == "{" else -1
                if depth < outer:
                    outer, namespace = 0, ""
            elif depth == outer:
                suffix = f"<{m[5].count(',') + 1}>" if m[5] else ""
                names[namespace + m[4] + suffix].append((path, bool(m[3])))
    compiled = {p.casefold() for p in items}
    for name, locations in sorted(names.items()):
        if len(locations) > 1 and not all(partial for _, partial in locations):
            count = sum(p.casefold() in compiled for p, _ in locations)
            yield [f"同名类型候选 {name} 已编译 {count}/{len(locations)}，核对宏与排除项",
                   *(p for p, _ in locations)]


def incremental(root, args, files, items):
    """Compare findings with the pre-task state. Never rewrite the csproj."""
    import worktree
    state = worktree.capture(root)
    print("Git", state["branch"], state["head"][:12], "当前非干净路径", len(state["dirty"]))
    issues = list(compile_issues(files, items)) + list(duplicate_types(root, files, items))
    if args.snapshot:
        for row in issues:
            print("起点", *row)
        state["issues"] = issues
        print(worktree.save(root, state))
        return 0
    previous, changed = worktree.compare(args.compare, state)
    for name, reason in changed.items():
        print(reason, name)
    new = 0
    for row in issues:
        if row not in previous:
            warning = row[0].startswith("同名类型候选")
            new += int(not warning)
            print("新增待核" if warning else "新增差异", *row)
        elif any(name in changed for name in row[1:]):
            print("触及历史项", *row)
        else:
            print("存量", *row)
    for row in previous:
        if row not in issues:
            print("已消失", *row)
    print(f"变化路径 {len(changed)}，新增显式编译差异 {new}")
    return int(bool(new))


def check(root, paths, files, items):
    selected = set()
    for arg in paths:
        rel = (root / arg.replace("\\", "/")).resolve().relative_to(root)
        if SCRIPTS not in rel.parents or rel.suffix != ".cs":
            raise ValueError(f"仅支持 Game/Scripts 下的 .cs 路径: {arg}")
        selected.add(rel.as_posix())
    selected = {p.casefold() for p in selected or (files | set(items))}
    known = {p.casefold() for p in files | set(items)}
    errors = [f"路径不存在且未引用，请核对拼写或已删除状态  {key}" for key in sorted(selected - known)]
    errors.extend("  ".join(row) for row in compile_issues(files, items) if row[1].casefold() in selected)
    print(f"显式编译项核对 {len(selected)} 个路径，发现 {len(errors)} 项差异")
    for error in errors[:30]:
        print(error)
    if len(errors) > 30:
        print(f"另有 {len(errors)-30} 项，请指定路径缩小范围")
    return int(bool(errors))


def find(root, files, terms, limit, items):
    # Match literal fragments, including dataXxx fields and UIXxxWin. Rank likely
    # declarations and framework wiring above repeated calls in business classes.
    keys = [t.casefold() for t in terms]
    hits = [[] for _ in terms]
    decl = re.compile(r"^(public|internal|protected|private|static|abstract|sealed)\s+")
    type_decl = re.compile(r"\b(class|struct|enum|interface)\s+")
    for name in sorted(files):
        body = (root / name).read_text(encoding="utf-8-sig", errors="replace")
        folded = body.casefold()
        lines = None
        stem = Path(name).stem
        for index, key in enumerate(keys):
            if key not in folded:
                continue
            sample = None
            if lines is None:
                lines = body.splitlines()
            for i, raw in enumerate(lines, 1):
                line = raw.strip()
                if line.startswith(("//", "*", "/*")) or key not in line.casefold():
                    continue
                head = line.split("(", 1)[0].split("=", 1)[0]
                if decl.match(head) and key in head.casefold():
                    method = "(" in line and key in head.split()[-1].casefold()
                    rank = 0 if type_decl.search(head) or method else 2
                    hits[index].append((rank, name, i, line))
                elif sample is None:
                    sample = (1 if stem in REGISTRIES else 3, name, i, line)
            if sample:
                hits[index].append(sample)
    for term, group in zip(terms, hits):
        print(f"\n[{term}] 候选声明与每文件首处引用，共 {len(group)} 条，显示前 {limit} 条")
        for rank, name, i, line in sorted(group)[:limit]:
            flag = "" if name in items else " [需核对编译项]"
            print(f"{('声明', '接入', '成员', '引用')[rank]} {name}:{i}{flag}  {line[:170]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="工程根或其子目录")
    parser.add_argument("--find", nargs="+", metavar="TEXT", help="查业务词干或方法名，忽略大小写")
    parser.add_argument("--limit", type=int, default=14, help="每个词的显示上限")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", nargs="*", metavar="PATH", help="核对指定路径，省略路径则核对全部热更脚本")
    mode.add_argument("--snapshot", action="store_true", help="项目外保存任务起点，最后一行为快照路径")
    mode.add_argument("--compare", type=Path, help="对照起点快照，区分新增与历史问题")
    args = parser.parse_args()
    if args.limit < 1 or any(not term.strip() for term in args.find or []):
        parser.error("请提供非空关键词并将 --limit 设为正数")
    try:
        root = locate(args.root, comparing=bool(args.compare))
        tree = ET.parse(root / PROJECT)
        version = root / "ProjectSettings/ProjectVersion.txt"
        print(root, "".join(version.read_text(encoding="utf-8-sig").splitlines()[:1]) if version.is_file() else "")
        targets = {n.get("Name") or "PostBuildEvent" for n in tree.iter()
                   if n.tag.split("}")[-1] in ("PostBuildEvent", "Target")}
        if targets:
            print("请检查构建写入", ", ".join(sorted(targets)))
        files = sources(root)
        print(f"Game/Scripts 下 {len(files)} 个 C# 文件")
        if args.find:
            find(root, files, args.find, args.limit, includes(tree))
        if args.check is not None:
            return check(root, args.check, files, includes(tree))
        if args.snapshot or args.compare:
            return incremental(root, args, files, includes(tree))
        return 0
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
