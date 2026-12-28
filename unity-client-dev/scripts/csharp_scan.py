"""Bounded C# source evidence for GameEx. Unsupported constructs require manual review."""
from collections import defaultdict
from dataclasses import dataclass
import json
import re
import subprocess
import xml.etree.ElementTree as ET

from client_probe import PROJECT, includes
from conditional_source import active_source

LEX = re.compile(r'//[^\n]*|/\*.*?\*/|(?:\$?@|@\$)"(?:""|[^"])*"|'
                 r'\$?"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)
CLASS = re.compile(r"\bclass\s+(\w+)(?:\s*<[^>{}]*>)?\s*(?::\s*([\w.]+)(?:\s*<\s*([\w.]+)\s*>)?)?[^;{}]*\{")
METHOD = re.compile(r"(?<![\w.])(?:[\w.]+(?:\s*<[^;{}()]+>)?(?:\[\])?\??\s+)*"
                    r"(\w+)(?:<[^;{}()]+>)?\s*\([^;{}()]*\)\s*(?:where\s+[^;{}]+)?\s*(\{|=>)")


def blank(text):
    return re.sub(r"[^\n]", " ", text)


def clean(text, literals=False):
    """Remove comments and optionally strings without changing offsets."""
    return LEX.sub(lambda m: blank(m[0]) if not literals or m[0].startswith("/") else m[0], text)


def end_of(text, start, left="{", right="}"):
    depth = 0
    for match in re.finditer("[" + re.escape(left + right) + "]", text[start:]):
        depth += 1 if match[0] == left else -1
        if depth == 0:
            return start + match.start()
    raise ValueError("无法配对源码中的括号，请核对条件编译或生成语法")


@dataclass
class Block:
    """One source span. raw retains string literals, code omits them for matching."""
    owner: str
    name: str
    path: str
    line: int
    raw: str
    code: str
    arity: int = 0
    offset: int = 0

    def at(self, offset=0):
        return f"{self.path}:{self.line + self.code.count(chr(10), 0, offset)} {self.owner}.{self.name}"


class TypeInfo:
    """Index only methods declared directly in this type, keeping overloads separate."""

    def __init__(self, path, raw, code, match):
        self.name = match[1]
        namespaces = re.findall(r"\bnamespace\s+([\w.]+)\s*[;{]", code[:match.start()])
        self.full_name = namespaces[0] + "." + self.name if len(namespaces) == 1 else None
        self.base = (match[2] or "").split(".")[-1]
        self.arg = (match[3] or "").split(".")[-1]
        start = match.end()
        stop = end_of(code, start - 1)
        line = code.count("\n", 0, start) + 1
        self.block = Block(self.name, "<type>", path, line, raw[start:stop], code[start:stop])
        self.methods = []
        pos = start
        while pos < stop:
            token = re.search(r"[;{]", code[pos:stop])
            if not token:
                break
            edge = pos + token.start()
            head = code[pos:edge + 1]
            declaration = METHOD.search(head)
            if declaration and declaration[1] not in ("if", "new", "base", "this"):
                body = pos + declaration.end()
                finish = end_of(code, edge) if code[edge] == "{" else edge
                params = declaration[0].split("(", 1)[1].split(")", 1)[0]
                self.methods.append(Block(self.name, declaration[1], path, code.count("\n", 0, body) + 1,
                                          raw[body:finish], code[body:finish], arity(params), body))
            pos = end_of(code, edge) + 1 if code[edge] == "{" else edge + 1


class Project:
    """Index explicitly compiled classes. Do not guess between duplicate or partial types."""

    def __init__(self, root, configuration="Debug"):
        self.root = root
        self.index = defaultdict(list)
        self.open_calls = []
        self.resolutions = {}
        self.utf16 = {}
        self.notes = []
        tree = ET.parse(root / PROJECT)
        self.configuration = configuration
        flags = None
        for group in tree.findall("{*}PropertyGroup"):
            cond = re.sub(r"\s+", "", group.get("Condition", ""))
            if not cond or cond == f"'$(Configuration)|$(Platform)'=='{configuration}|AnyCPU'":
                for prop in group.findall("{*}DefineConstants"):
                    if not prop.attrib and "$" not in (prop.text or ""):
                        flags = re.findall(r"[A-Za-z_]\w*", prop.text or "")
        for rel in sorted(includes(tree)):
            path = root / rel
            if not path.is_file():
                self.notes.append(f"编译源缺失 {rel}")
                continue
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            self.utf16[rel] = [m.start() for m in re.finditer(r"[\U00010000-\U0010ffff]", text)]
            text = active_source(text, flags, self.notes, rel)
            code = clean(text)
            if "OpenWindow" in code:
                self.open_calls.append(Block("", "", rel, 1, clean(text, True), code))
            for match in CLASS.finditer(code):
                self.index[match[1]].append((rel, text, code, match))
        self.types = {}

    def get(self, name):
        if name not in self.types:
            entries = self.index.get(name, [])
            if len(entries) != 1:
                raise ValueError(f"{name} 编译声明数量 {len(entries)}，请核对实际类型和命名空间")
            rel, text, code, match = entries[0]
            self.types[name] = TypeInfo(rel, clean(text, True), code, match)
            self.types[name].project = self
        return self.types[name]

    def overload(self, chain, caller, position, candidates):
        """Ask Roslyn for the invoked symbol, matching UTF-16 positions in normalized text."""
        from semantic_index import analyze
        owners = tuple(t.full_name or t.name for t in chain)
        if owners not in self.resolutions:
            try:
                index = analyze(self.root, owners, self.configuration)
                declarations = {m["id"]: (m["site"].rsplit(":", 1)[0], m["bodyOffset"])
                                for m in index["methods"] if "bodyOffset" in m}
                self.resolutions[owners] = {
                    (c["site"].rsplit(":", 1)[0], c["offset"]): declarations[c["target"]]
                    for c in index["calls"] if c["kind"] == "call" and "offset" in c
                    and not c["deferred"] and c["target"] in declarations}
            except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
                self.notes.append("无法验证重载 " + str(exc)[:180])
                self.resolutions[owners] = {}
        def key(block, extra=0):
            pos = block.offset + extra
            return block.path, pos + sum(i < pos for i in self.utf16[block.path])
        selected = self.resolutions[owners].get(key(caller, position))
        return [m for m in candidates if key(m) == selected]

    def chain(self, name):
        """Resolve the local inheritance chain, excluding external framework implementations."""
        parents = []
        while name:
            if name in [t.name for t in parents]:
                raise ValueError(f"继承链无法解析 {name}")
            item = self.get(name)
            parents.append(item)
            name = item.base
            if name and name not in self.index:
                self.notes.append(f"{item.name} 的外部基类 {name} 未展开")
                break
        return parents


def arity(arguments):
    """Count top-level arguments when semantic information is unavailable."""
    if not arguments.strip():
        return 0
    depth, count = 0, 1
    for char in arguments:
        if char in "(<[{":
            depth += 1
        elif char in ")>]}":
            depth = max(0, depth - 1)
        elif char == "," and not depth:
            count += 1
    return count


def dispatched(chain, name, after=None):
    """Resolve the nearest declaration, including explicit base calls."""
    start = 0 if after is None else [t.name for t in chain].index(after) + 1
    for item in chain[start:]:
        methods = [m for m in item.methods if m.name == name]
        if methods:
            return methods
    return []


def reachable(chain, names, strict=False):
    """Trace named local and base calls. Multiple overloads remain candidates."""
    todo = [m for name in names for m in dispatched(chain, name) if not strict or m.arity == 0]
    seen = set()
    calls = re.compile(r"(?<![\w.])(?:(base|this)\s*\.\s*)?(\w+)\s*\(")
    while todo:
        method = todo.pop(0)
        if id(method) in seen:
            continue
        seen.add(id(method))
        yield method
        for call in calls.finditer(method.code):
            candidates = dispatched(chain, call[2], method.owner if call[1] == "base" else None)
            if strict and candidates:
                end = end_of(method.code, call.end() - 1, "(", ")")
                count = arity(method.raw[call.end():end])
                matches = [m for m in candidates if m.arity == count]
                if len(candidates) > 1:
                    candidates = chain[0].project.overload(chain, method, call.start(2), candidates)
                else:
                    candidates = matches
                if len(candidates) != 1:
                    continue
            todo.extend(candidates)


class Report:
    """Every finding carries evidence or an explicit reason that it needs confirmation."""

    def __init__(self):
        self.rows = []

    def add(self, kind, rule, message, *sites):
        row = dict(status=kind, rule=rule, message=message, evidence=list(sites))
        if row not in self.rows:
            self.rows.append(row)

    def emit(self, as_json=False):
        if as_json:
            print(json.dumps(self.rows, ensure_ascii=False, indent=2))
        else:
            for item in self.rows:
                print(f"[{item['status']}] {item['rule']}  {item['message']}")
                for site in item["evidence"]:
                    print("  ", site)
        return int(any(r["status"] in ("风险", "待核", "不符") for r in self.rows))
