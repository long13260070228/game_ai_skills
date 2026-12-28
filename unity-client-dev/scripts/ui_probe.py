"""Match literal GameEx UI bindings against a verified, serialized prefab hierarchy."""
import argparse
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from client_probe import locate
from csharp_scan import Project, Report, end_of
from prefab_tree import Assets


def locations(project, owner):
    """Only associate direct UI.OpenWindow calls and typed PrefabPath constants."""
    paths = {}
    name = re.escape(owner.name)
    const = re.search(r'\bconst\s+string\s+PrefabPath\s*=\s*"([^"]+\.prefab)"', owner.block.raw)
    methods = project.get("UI").methods if len(project.index.get("UI", [])) == 1 else []
    for method in [*methods, *project.open_calls]:
        for hit in re.finditer(r"\bOpenWindow\s*(?:<\s*" + name + r"\s*>\s*\(|"
                               r"\(\s*typeof\s*\(\s*" + name + r"\s*\)\s*,)", method.code):
            arg = method.raw[hit.end():].lstrip()
            literal = re.match(r'"([^"]+\.prefab)"', arg)
            if literal:
                paths.setdefault(literal[1], method.at(hit.start()))
            elif const and re.match(name + r"\.PrefabPath\b", arg):
                paths.setdefault(const[1], method.at(hit.start()) + " / " + owner.block.at(const.start()))
    return paths


def contracts(owner, report, anchors=None):
    """Track unambiguous method-local Transform aliases. Unresolved paths stay visible."""
    wrappers = {m.name for m in owner.methods if m.name in ("Require", "FindText")
                and re.search(r"\broot\.Find\(\s*path\s*\)", m.code)}
    for method in owner.methods:
        aliases = {"Go.transform": ".", "transform": ".", "gameObject.transform": ".",
                   "this.transform": ".", "this.Go.transform": "."}
        aliases.update(anchors or {})
        for hit in re.finditer(r"\bnew\s+(\w+View)\s*\(", method.code):
            report.add("待核", "子视图", hit[1] + " 需以真实宿主单独检查构造和模板路径", method.at(hit.start()))
        for hit in re.finditer(r"(?<![\w.])(Require|FindText)\s*\(\s*([\w.]+)\s*,", method.code):
            if hit[1] not in wrappers:
                continue
            stop = end_of(method.code, method.code.index("(", hit.start()), "(", ")")
            value = re.fullmatch(r'\s*"([^"\\]+)"\s*', method.raw[hit.end():stop])
            host = aliases.get(hit[2])
            if not host or not value:
                report.add("待核", "包装路径", method.raw[hit.start():stop+1], method.at(hit.start()))
                continue
            path = value[1] if host == "." else host + "/" + value[1]
            component = re.match(r"\s*\.GetComponent\s*<(\w+)>", method.code[stop+1:])
            required = component[1] if component else ""
            if hit[1] == "FindText" and any(m.name == "FindText" and "GetComponent<TMP_Text>" in m.code
                                           for m in owner.methods):
                required = "TMP_Text"
            yield path, required, method.at(hit.start())
        for hit in re.finditer(r"(?<![\w.])([\w.]+)\??\.Find\s*\(", method.code):
            end = end_of(method.code, hit.end() - 1, "(", ")")
            raw = method.raw[hit.end():end].strip()
            path = re.fullmatch(r'"([^"\\]+)"', raw)
            parent = aliases.get(hit[1])
            site = method.at(hit.start())
            if not parent or not path:
                report.add("待核", "动态路径", f"{hit[1]}.Find({raw[:90]}) 核对宿主、拼接和运行时实例", site)
                continue
            full = path[1] if parent == "." else parent + "/" + path[1]
            prefix = method.code[:hit.start()]
            suffix = method.code[end+1:]
            component = re.match(r"\s*\??\.GetComponent\s*<\s*([\w.]+)\s*>\s*\(", suffix)
            required = component[1].split(".")[-1] if component else ""
            if re.search(r"\bUtilsUI\.BindBtn\s*\(\s*$", prefix):
                required = "Button"
            if re.search(r"\bUtilsRedPoint\.SetRedPoint\s*\(\s*$", prefix):
                required = "ILR=RedPoint"
            var = re.search(r"\b(?:var|Transform|GameObject|RectTransform)\s+(\w+)\s*=\s*$", prefix)
            if var and len(re.findall(r"\b" + re.escape(var[1]) + r"\s*=(?!=|>)", method.code)) != 1:
                report.add("待核", "变量重赋值", var[1] + " 宿主可能变化，核对每次访问", site)
            elif var:
                alias = var[1]
                aliases[alias + ".transform"] = full
                if not component and not re.match(r"\s*\.gameObject", suffix):
                    aliases[alias] = full
                # Only follow the same local, not identically named fields or another receiver.
                if not component:
                    receiver = r"(?<![\w.])" + re.escape(alias) + r"(?:\.gameObject)?"
                    for use in re.finditer(receiver + r"\??\.GetComponent\s*<\s*([\w.]+)\s*>\s*\(", suffix):
                        kind = use[1].split(".")[-1]
                        at = method.at(end + 1 + use.start())
                        if re.search(receiver + r"\.AddComponent\s*<\s*" + re.escape(use[1]) + r"\s*>", suffix):
                            report.add("待核", "运行时组件", full + " " + kind + " 存在动态添加路径", at)
                        else:
                            yield full, kind, at
                    for bind in re.finditer(r"\bUtilsUI\.BindBtn\s*\(\s*" + re.escape(alias) + r"\s*,", suffix):
                        yield full, "Button", method.at(end + 1 + bind.start())
                hot = re.search(r"\bBhvManager\.GetBehaviour<(\w+)>\(\s*" +
                                re.escape(alias) + r"(?:\.gameObject)?\s*\)", suffix)
                if hot:
                    yield full, "ILR=" + hot[1], site
            yield full, required, site


def expand_check(query):
    """Expand one explicit inclusive range. Never infer server counts from asset names."""
    parts = list(re.finditer(r"\{(\d+)\.\.(\d+)\}", query))
    if not parts:
        yield query
        return
    part = parts[0]
    lo, hi = int(part[1]), int(part[2])
    if len(parts) != 1 or hi < lo or hi - lo >= 256:
        raise ValueError("仅支持一个递增的 {起始..结束} 范围，最多 256 项")
    for i in range(lo, hi + 1):
        yield query[:part.start()] + str(i) + query[part.end():]


def inspect_ui(project, name, selected, manual, report, anchors=None):
    """Check only an unambiguous load location or an explicitly supplied asset."""
    owner = project.get(name) if name else None
    paths = locations(project, owner) if owner else {}
    if not selected:
        if len(paths) != 1:
            report.add("待核", "加载位置", "未定位唯一开窗路径，核实实际加载入口后指定 --prefab", *paths)
            return
        selected = next(iter(paths))
    selected = selected.replace("\\", "/")
    path = (project.root / selected).resolve()
    if project.root / "Assets" not in path.parents or path.suffix != ".prefab":
        raise ValueError("仅支持目标工程 Assets 下的 .prefab")
    rel = path.relative_to(project.root).as_posix()
    if not path.is_file():
        report.add("待核", "缺资源", rel + " 未找到，核对资源包、路由和大小写")
        return
    if paths and rel not in paths:
        report.add("待核", "加载位置", "指定资源与自动定位的窗口引用不一致", rel, *paths)
    if Path(selected).as_posix() != rel and not Path(selected).is_absolute():
        report.add("待核", "资源大小写", selected, rel)
    report.add("证据", "加载位置", rel, paths.get(rel, "显式指定。需另核对实际加载或实例化位置"))
    try:
        root = Assets(project.root).tree(path)
    except (ValueError, OSError) as error:
        report.add("待核", "资源结构", str(error), rel)
        return
    for alias, target in (anchors or {}).items():
        report.add("边界", "指定宿主", f"{alias} → {target}，需由调用方确认")
    checks = list(contracts(owner, report, anchors)) if owner else []
    for query in (q for expression in manual for q in expand_check(expression)):
        node, _, expected = query.partition("::")
        if not node:
            raise ValueError("请用 . 表示根节点，或提供节点路径")
        checks.append((node, expected, "显式契约"))
    if not checks:
        report.add("待核", "覆盖范围", "未提取到静态绑定。用 --check 明确路径和组件")
    for node, expected, site in checks:
        status, description, origin = root.check(node, expected)
        if expected.startswith("ILR="):
            hot = expected[4:].split(".")[-1]
            if len(project.index.get(hot, [])) != 1:
                if status == "匹配":
                    status, description = "待核", f"{hot} 未找到唯一编译声明，核实命名空间及反射创建"
            elif status == "匹配":
                chain = project.chain(hot)
                full = expected[4:] if "." in expected else "GameEx." + hot
                if chain[0].full_name != full or not any(t.name == "HotBehaviour" for t in chain):
                    status, description = "待核", f"核实 {full} 的命名空间、HotBehaviour 继承与反射创建"
        report.add(status, "节点", f"{node}  {expected or '层级'} · {description}", site, origin)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--configuration", choices=("Debug", "Release"), default="Debug")
    parser.add_argument("--owner", help="已编译窗口或行为短类名")
    parser.add_argument("--prefab", help="明确实际加载的 Assets/...prefab，默认反查 UI.OpenWindow")
    parser.add_argument("--anchor", action="append", default=[], help="已核实的子视图宿主，如 _window=UIWindow")
    parser.add_argument("--check", action="append", default=[], help="相对路径::Button、.::ILR=SignBtn 或 Row{0..5}/Icon::Image，可重复")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if not args.owner and not (args.prefab and args.check):
        parser.error("请提供 --owner 或 --prefab 与 --check")
    try:
        project, report = Project(locate(args.root), args.configuration), Report()
        anchors = {}
        for raw in args.anchor:
            alias, sep, path = raw.partition("=")
            if not args.owner or not sep or not path or not re.fullmatch(r"\w+(?:\.\w+)*", alias):
                parser.error("--anchor 需要 --owner 及 变量=路径")
            anchors[alias] = path
        inspect_ui(project, args.owner, args.prefab, args.check, report, anchors)
        for note in project.notes:
            report.add("边界", "分析范围", note)
        return report.emit(args.json)
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
