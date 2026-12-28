"""Read-only source lookup for GameEx ILRuntime registration evidence."""
import argparse
from collections import defaultdict
from pathlib import Path
import re
import sys
from conditional_source import active_source

SCRIPTS = Path("Assets/ILR/Scripts")
TYPE = re.compile(r"Type type = typeof\((.+?)\);")
ARGS = re.compile(r"args\s*=\s*new Type\[\]\s*{(.*?)};")
REGISTRATION = re.compile(
    r"(?m)^[ \t]*appdomain\.DelegateManager\s*\.(Register(?:MethodDelegate|FunctionDelegate|DelegateConvertor)<[^;{}()]+>)\s*\("
    r"|^[ \t]*appdomain\.(Register(?:CrossBindingAdaptor|ValueTypeBinder)\([^;{}]+\))\s*;"
)


def source(path, defines=None, notes=None):
    """Ignore comments while retaining source line numbers."""
    raw = active_source(path.read_text(encoding="utf-8-sig"), defines, notes, path.name)
    return re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/',
                  lambda m: m[0] if m[0][0] == '"' else "\n" * m[0].count("\n"),
                  raw, flags=re.S)


def compact(value):
    return re.sub(r"\s+", "", value)


def method_body(code, name):
    """Limit the lookup to a known entry method and preserve original line numbers."""
    header = re.search(r"\bvoid\s+" + name + r"\s*\([^)]*\)\s*\{", code)
    if not header:
        return ""
    return brace_body(code, header.end())


def brace_body(code, start):
    """Keep line offsets when narrowing to a class and then its Register method."""
    depth = 1
    for token in re.compile(r'"(?:\\.|[^"\\])*"|[{}]').finditer(code, start):
        depth += (token[0] == "{") - (token[0] == "}")
        if not depth:
            return "\n" * code.count("\n", 0, start) + code[start:token.start()]
    return ""


def types(value):
    """Parse generated typeof lists. '&' denotes ByRef, not a particular direction."""
    value = compact(value)
    names = []
    while value:
        match = re.match(r"typeof\(([^()]+)\)(\.MakeByRefType\(\))?(,|$)", value)
        if not match:
            return None
        names.append(match[1] + ("&" if match[2] else ""))
        value = value[match.end():]
    return names


def methods(body, unsupported):
    """Yield supported generated redirects, including closed generic methods."""
    lines = body.splitlines()
    for index, line in enumerate(lines):
        args = ARGS.search(line)
        if not args:
            if re.match(r"^\s*args\s*=", line):
                unsupported.append(index + 1)
            continue
        names = types(args[1])
        if names is None:
            unsupported.append(index + 1)
            continue
        # Each generated overload starts with its own args assignment.
        block = []
        for n in range(index + 1, len(lines)):
            following = lines[n]
            if ARGS.search(following) or "type.GetField(" in following:
                break
            block.append(following.strip())
            if "RegisterCLRMethodRedirection(" in following:
                break
        text = " ".join(block)
        if not re.search(r"app\.RegisterCLRMethodRedirection\(method,\s*\w+\);", text):
            unsupported.append(index + 1)
            continue
        method = re.match(r'method = type.GetMethod\("(\w+)", flag, null, args, null\);', text)
        filtered = re.match(
            r'method = methods\.Where\(t => t\.Name\.Equals\("(\w+)"\) && '
            r'(?:t\.ReturnType == typeof\(([^()]+)\) && )?t\.CheckMethodParams\(args\)\)\.Single\(\);', text)
        result = ""
        generic = re.match(r'if \(genericMethods.TryGetValue\("(\w+)", out lst\)\)', text)
        if method:
            name = method[1]
        elif filtered:
            name = filtered[1]
            if filtered[2]:
                result = "->" + compact(filtered[2])
        elif text.startswith("method = type.GetConstructor(flag, null, args, null);"):
            name = ".ctor"
        elif generic and "method = m.MakeGenericMethod(args);" in text:
            match = re.search(r"m\.MatchGenericParameters\(args,\s*(.*?)\)\)\s*\{", text)
            signature = types(match[1]) if match else None
            if not signature:
                unsupported.append(index + 1)
                continue
            name = generic[1] + "<" + ",".join(names) + ">"
            names = signature[1:]  # Generated matcher lists return type first.
        else:
            unsupported.append(index + 1)
            continue
        yield index + 1, name + "(" + ",".join(names) + ")" + result


def binding_index(folder, entries, defines=None, notes=None):
    """Follow Initialize only. Never infer registration from a generated filename."""
    index = defaultdict(list)
    entries = active_source(entries, defines, notes, "CLRBindings.cs")
    for path in sorted(folder.glob("*.cs")):
        code = source(path, defines, notes)
        masked = re.sub(r'"(?:\\.|[^"\\])*"', lambda m: " " * len(m[0]), code)
        spaces = re.findall(r"\bnamespace\s+([\w.]+)", masked)
        if spaces != ["ILRuntime.Runtime.Generated"]:
            continue
        for match in re.finditer(r"\bclass\s+(\w+_Binding)\s*\{", masked):
            index[match[1]].append((path, brace_body(code, match.end()),
                                    code.count("\n", 0, match.start()) + 1))
    linked, issues, registered = [], [], set()
    for call in re.finditer(r"(?m)^[ \t]*(\w+)\s*\.\s*Register\s*\(\s*app\s*\)\s*;", entries):
        line = entries.count("\n", 0, call.start()) + 1
        registered.add(call[1])
        choices = index.get(call[1], [])
        if len(choices) != 1:
            reason = "无唯一可解析声明" if not choices else "重复声明"
            issues.append(f"CLRBindings.cs:{line} {call[1]} {reason} " +
                          " ".join(p.name for p, _, _ in choices))
            continue
        path, code, decl_line = choices[0]
        if len(re.findall(r"\bvoid\s+Register\s*\(", code)) != 1:
            issues.append(f"{path.name}:{decl_line} Register 方法无法唯一定位")
            continue
        linked.append((line, path, code, decl_line))
    if not linked and not issues and not registered and not entries.strip():
        issues.append("当前条件下未定位生效注册")
    elif not linked and not issues:
        raise ValueError("未识别 Initialize 中的注册调用")
    return linked, issues, sorted(set(index) - registered)


def inspect(root, requested, registrations, audit=False, defines=None):
    """Trace the project entry point and list exact static candidates only."""
    base = root / SCRIPTS
    notes = []
    manager = method_body(source(base / "ILRCore/ILRManager.cs", defines, notes), "InitGameProgram")
    register = method_body(source(base / "ILRCore/ILRRegister.cs", defines, notes), "Register")
    if not register or not re.search(r"(?m)^\s*ILRRegister\.Register\(ILRDomain\);", manager):
        raise ValueError("未识别 ILRManager 的注册入口，请追踪目标分支实际初始化链")
    print(root, "静态候选，仍须核对条件编译、目标主包和执行路径")
    found = set()
    for m in REGISTRATION.finditer(register):
        key = compact(m[1] or m[2])
        if key in registrations:
            line = register.count("\n", 0, m.start()) + 1
            print(f"ILRCore/ILRRegister.cs:{line}  {key}")
            found.add(key)
    issues = []
    if requested or audit:
        if not all(s in compact(register) for s in (
            'Type.GetType("ILRuntime.Runtime.Generated.CLRBindings")',
            'classCLRBinding.GetMethod("Initialize")', 'method.Invoke(null,newobject[]{appdomain})')):
            raise ValueError("未识别 CLRBindings.Initialize 的调用链，请手动核实")
        folder = base / "ILRBinding"
        entries = method_body(source(folder / "CLRBindings.cs", defines, notes), "Initialize")
        if not entries:
            raise ValueError("未找到 CLRBindings.Initialize")
        owners = {key.partition("::")[0] for key in requested}
        linked, issues, unused = binding_index(folder, entries, defines, notes)
        if audit:
            print(f"已定位注册类 {len(linked)}，定位异常 {len(issues)}，未接入声明 {len(unused)}")
            for name in unused:
                print("未在 Initialize 发现直接注册", name)
        for regline, path, code, decl_line in linked:
            body = method_body(code, "Register")
            decl = TYPE.search(body)
            if not decl:
                issues.append(f"{path.name}:{decl_line} 无法解析 Register 声明类型")
                continue
            if not audit and compact(decl[1]) not in owners:
                continue
            unsupported = []
            for line, method in methods(body, unsupported):
                key = compact(decl[1]) + "::" + method
                if key in requested:
                    print(f"ILRBinding/CLRBindings.cs:{regline} -> {path.name}:{line}  {key}  类声明行 {decl_line}")
                    found.add(key)
            if unsupported:
                issues.append(f"{path.name} 无法解析参数或重定向，行 {unsupported}")
        for issue in issues:
            print("解析范围受限", issue)
    grouped = defaultdict(list)
    for note in notes:
        grouped[note.partition("跳过未确定分支 ")[2]].append(note)
    for rows in grouped.values():
        print("条件边界", rows[0], "共", len(rows), "处")
    missing = (requested | registrations) - found
    for key in sorted(missing):
        print("未确认，请追查手写注册、内置支持或换用已确认实现", key)
    return int(bool(missing or (audit and issues)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--audit", action="store_true", help="核对初始化清单与绑定类声明，报告解析限制")
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--define", action="append", help="逐项提供目标主包完整宏集，未提供表示未知")
    flags.add_argument("--no-defines", action="store_true", help="仅用于明确无宏的样本")
    parser.add_argument("--member", action="append", default=[],
                        help="完整声明类型::方法名(参数类型列表)，可重复")
    parser.add_argument("--registration", action="append", default=[],
                        help="ILRRegister 中的委托、适配器或值类型注册，保留源码拼写，可重复")
    args = parser.parse_args()
    if not (args.member or args.registration or args.audit):
        parser.error("请提供 --member、--registration 或 --audit")
    try:
        start = args.root.resolve(strict=True)
        root = next((p for p in (start, *start.parents)
                     if (p / "ProjectSettings/ProjectVersion.txt").is_file()), None)
        if root is None or not (root / SCRIPTS).is_dir():
            raise ValueError("当前 Unity 工程未找到 Assets/ILR/Scripts")
        if args.define and not all(v.isidentifier() for v in args.define):
            parser.error("宏名应为标识符")
        return inspect(root, set(map(compact, args.member)), set(map(compact, args.registration)), args.audit,
                       [] if args.no_defines else args.define)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
