"""Read a conservative subset of Unity text serialization alongside the Prefab Parser MCP."""
from dataclasses import dataclass, field
import json
from pathlib import Path
import re

DOC = re.compile(r"^--- !u!(\d+) &(-?\d+)( stripped)?\s*$", re.M)
ID = re.compile(r"\bfileID:\s*(-?\d+)")
GUID = re.compile(r"\bguid:\s*([a-fA-F0-9]{32})")
NATIVE = {"4": "Transform", "224": "RectTransform", "95": "Animator", "223": "Canvas",
          "222": "CanvasRenderer", "111": "Animation", "82": "AudioSource", "20": "Camera"}
BASES = {"RectTransform": {"Transform"}, "TextMeshProUGUI": {"TMP_Text", "Graphic", "MaskableGraphic"},
         "Image": {"Graphic", "MaskableGraphic"}, "RawImage": {"Graphic", "MaskableGraphic"},
         "Text": {"Graphic", "MaskableGraphic"}, "Button": {"Selectable"}, "Toggle": {"Selectable"},
         "Slider": {"Selectable"}, "TextMeshPro": {"TMP_Text"}}


def scalar(text):
    value = text.strip()
    if value.startswith('"'):
        return json.loads(value)
    if value.startswith("'"):
        return value[1:-1].replace("''", "'")
    return value


def prop(body, name):
    match = re.search(r"^ +"+name+r":[ \t]*(.*)$", body, re.M)
    return match[1] if match else ""


def ref(body, name):
    match = ID.search(prop(body, name))
    return match[1] if match else ""


def guid(body, name):
    match = GUID.search(prop(body, name))
    return match[1] if match else ""


@dataclass
class Node:
    """One instance, keeping sibling identity and uncertainty local to its subtree."""
    name: str
    origin: str
    components: set = field(default_factory=set)
    children: list = field(default_factory=list)
    behaviours: set = field(default_factory=set)
    incomplete: list = field(default_factory=list)
    unknown_scripts: bool = False

    def check(self, path, required):
        """Walk from the actual root. Never match a leaf globally or silently pick a sibling."""
        node = self
        for part in ([] if path == "." else path.split("/")):
            if node.incomplete:
                return "待核", "；".join(node.incomplete[:2]), node.origin
            choices = [child for child in node.children if child.name == part]
            if not choices:
                return "不符", f"{node.name} 下未找到 {part}，核对是否动态创建", node.origin
            if len(choices) != 1:
                return "待核", f"{node.name} 下同名节点 {part} ×{len(choices)}", node.origin
            node = choices[0]
        if node.incomplete:
            return "待核", "；".join(node.incomplete[:2]), node.origin
        if required.startswith("ILR="):
            actual = node.behaviours
            canonical = lambda s: s if "." in s else "GameEx." + s
            ok = canonical(required[4:]) in {canonical(n) for n in actual}
        else:
            actual = node.components
            ok = not required or required in actual or any(required in BASES.get(c, ()) for c in actual)
        if ok:
            return "匹配", "静态层级和指定类型匹配", node.origin
        unknown = node.unknown_scripts or (not required.startswith("ILR=") and
                   required not in set(NATIVE.values()) | set(BASES) |
                   {"TMP_Text", "Graphic", "Selectable", "MaskableGraphic", "ScrollRect", "ILRBehaviour"})
        return ("待核" if unknown else "不符"), "实际可识别 " + str(sorted(actual)), node.origin


class Assets:
    """Use MCP cache as a hint only. Confirm GUID against the local .meta before use."""

    def __init__(self, root):
        self.root = root
        self.paths = {}
        self.parsed = {}
        cache = root / ".unity-mcp-cache.json"
        if cache.is_file():
            try:
                data = json.loads(cache.read_text(encoding="utf-8-sig"))
                if Path(data["projectPath"]).resolve() == root:
                    for key, item in data["assets"].items():
                        if item.get("type") in ("Prefab", "MonoScript"):
                            self.paths[key] = root / "Assets" / item["path"].replace("\\", "/")
            except (KeyError, ValueError, TypeError, AttributeError):
                pass
        self.package_scripts = {}
        for pattern in ("com.unity.ugui@*", "com.unity.textmeshpro@*"):
            for package in (root / "Library/PackageCache").glob(pattern):
                for meta in package.rglob("*.cs.meta"):
                    match = GUID.search(meta.read_text(encoding="utf-8-sig", errors="replace"))
                    if match:
                        self.package_scripts[match[1]] = meta.with_suffix("").stem
        self.verified = {}

    def lookup(self, key):
        if key not in self.verified:
            path = self.paths.get(key)
            if path and self.root in path.resolve().parents and path.is_file():
                meta = Path(str(path) + ".meta")
                if meta.is_file():
                    match = GUID.search(meta.read_text(encoding="utf-8-sig", errors="replace"))
                    if match and match[1] == key:
                        self.verified[key] = path
            self.verified.setdefault(key, None)
        return self.verified[key]

    def records(self, path):
        """Cache unmodified records, never reuse mutable nodes between instances."""
        if path not in self.parsed:
            text = path.read_text(encoding="utf-8-sig")
            docs = list(DOC.finditer(text))
            if not docs:
                raise ValueError(f"不是可解析的 Unity 文本资源 {path}")
            records = []
            line = text.count("\n", 0, docs[0].start()) + 1
            for i, m in enumerate(docs):
                stop = docs[i+1].start() if i+1 < len(docs) else len(text)
                records.append((m[1], m[2], bool(m[3]), text[m.end():stop], line))
                line += text.count("\n", m.start(), stop)
            self.parsed[path] = records
        return self.parsed[path]

    def tree(self, path, stack=(), overrides=None, exported=None):
        """Expand nested instances with confirmed source IDs. Flag unsupported structural edits."""
        if path in stack or len(stack) > 12:
            raise ValueError("嵌套资源循环或深度超过 12")
        overrides = overrides or {}
        docs = self.records(path)
        nodes, transforms, parents, instances = {}, {}, {}, []
        origin = path.relative_to(self.root).as_posix()
        for kind, uid, stripped, body, line in docs:
            if stripped:
                continue
            if kind == "1":
                name = overrides.get((uid, "m_Name"), scalar(prop(body, "m_Name")))
                nodes[uid] = Node(name, f"{origin}:{line}")
            elif kind == "1001":
                instances.append((uid, body))
        for kind, uid, stripped, body, _ in docs:
            if stripped or kind == "1":
                continue
            node = nodes.get(ref(body, "m_GameObject"))
            if not node:
                continue
            if kind in ("4", "224"):
                transforms[uid] = node
                parents[uid] = ref(body, "m_Father")
            if kind == "114":
                key = guid(body, "m_Script")
                script = self.lookup(key)
                name = script.stem if script else self.package_scripts.get(key)
                if name == "ILRBehaviour":
                    node.behaviours.add(overrides.get((uid, "ClassName"), scalar(prop(body, "ClassName"))))
                if name:
                    node.components.add(name)
                else:
                    node.unknown_scripts = True
            else:
                node.components.add(NATIVE.get(kind, body.strip().split(":", 1)[0]))
        roots, pending = [], []
        for uid, node in transforms.items():
            if parents[uid] == "0":
                roots.append(node)
            elif parents[uid] in transforms:
                transforms[parents[uid]].children.append(node)
            else:
                pending.append((parents[uid], node))
        ids = {uid for _, uid, _, _, _ in docs}
        for instance, body in instances:
            parent = ref(body, "m_TransformParent")
            source_key = guid(body, "m_SourcePrefab")
            source = self.lookup(source_key)
            changes = {}
            try:
                if not source or source.suffix != ".prefab":
                    raise ValueError(f"嵌套源未确认 {source_key}，核对 MCP 缓存及 .meta")
                if re.search(r"^ +m_(?:Removed|Added)(?:Components|GameObjects):[ \t]*(?!\[\])$", body, re.M):
                    raise ValueError("含组件或节点增删覆盖")
                for edit in re.split(r"^ +-\s*target:", body, flags=re.M)[1:]:
                    key = prop(edit, "propertyPath")
                    if key in ("m_Name", "ClassName"):
                        target = ID.search(edit)
                        target_guid = GUID.search(edit)
                        if not target or not target_guid or target_guid[1] != source_key:
                            raise ValueError("跨层覆盖目标未确认")
                        changes[target[1], key] = scalar(prop(edit, "value"))
                    elif key in ("m_Father", "m_Script") or key.startswith("m_Component."):
                        raise ValueError(f"未支持结构覆盖 {key}")
                nested = {}
                child = self.tree(source, (*stack, path), changes, nested)
                for kind, uid, stripped, link, _ in docs:
                    if stripped and kind in ("4", "224") and ref(link, "m_PrefabInstance") == instance:
                        target = ref(link, "m_CorrespondingSourceObject")
                        if target in nested and guid(link, "m_CorrespondingSourceObject") == source_key:
                            transforms[uid] = nested[target]
                if parent == "0":
                    roots.append(child)
                else:
                    pending.append((parent, child))
            except (KeyError, ValueError, OSError) as exc:
                if parent not in transforms:
                    raise ValueError(f"{origin} 无法解析变体或嵌套父级 {exc}") from exc
                transforms[parent].incomplete.append(str(exc))
        for parent, child in pending:
            if parent not in transforms:
                raise ValueError(f"{origin} 未解析的嵌套父级 {parent}")
            transforms[parent].children.append(child)
        if exported is not None:
            exported.update(transforms)
        if len(roots) != 1 or any(uid not in ids for uid, _ in overrides):
            raise ValueError(f"{origin} 非唯一根或覆盖目标缺失")
        return roots[0]
