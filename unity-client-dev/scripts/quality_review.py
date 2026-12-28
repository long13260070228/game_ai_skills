"""Separate high-frequency code leads, declaration advice and persisted-name risks."""
from collections import Counter, defaultdict, deque


def specialist_routes(index):
    """Recommend targeted follow-up only. Never start a resource scan or select its scope."""
    rules = (
        ("ugui-static-performance", ("Graphic.", "Image.", "TMP_Text.", "Text.", "RectTransform.",
                                     "LayoutRebuilder.", "ScrollRect.", "Canvas.", "UnityEvent."),
         "从实际加载的 Prefab 查布局、重建、透明填充与合批。静态结果不提供实测 Draw Call"),
        ("unity-resource-audit", (".LoadSprite", ".LoadStuffSprite", ".LoadAsset", ".LoadPrefab", ".sprite="),
         "先明确目标和 local/global 引用范围，按真实资源映射核查绑定与加载"),
    )
    routes = []
    for name, tokens, hint in rules:
        sites = [r["site"] for r in index["findings"] if r["group"] in ("cost", "effect")
                 and any(token in r["detail"] for token in tokens)]
        if sites:
            routes.append(dict(skill=name, reason=hint, evidence=sorted(set(sites)), ran=False))
    return routes


def frequency(index):
    """Propagate loop or Update contexts through direct, selected, non-callback calls."""
    contexts, queue, outgoing = {}, deque(), defaultdict(list)
    for method in index["methods"]:
        if method["name"] in ("Update", "OnUpdate", "FixedUpdate", "LateUpdate", "Tick", "OnGUI"):
            contexts[method["id"]] = method["name"] + " 入口候选"
            queue.append(method["id"])
    for call in index["calls"]:
        if call["deferred"] or call["kind"] != "call":
            continue
        outgoing[call["method"]].append(call)
        if call["loop"] and call["target"] not in contexts:
            contexts[call["target"]] = "循环调用 " + call["site"]
            queue.append(call["target"])
    while queue:
        current = queue.popleft()
        for call in outgoing[current]:
            target = call["target"]
            if target not in contexts:
                contexts[target] = contexts[current] + " → " + call["site"]
                queue.append(target)
    return contexts


def quality(index, old):
    """Retain original evidence and separate changed hand-written declarations from history."""
    groups = {name: [] for name in ("高频与循环候选", "其他性能线索", "类说明", "关键方法说明",
                                    "命名建议", "序列化与改名待核", "存量规范线索")}
    contexts = frequency(index)
    prior = {row["id"]: row["digest"] for row in old.get("methods", [])}
    current = {row["id"]: row["digest"] for row in index["methods"]}
    changed = {key for key, digest in current.items() if prior.get(key) != digest}
    prior_types = {(t["owner"], t["digest"]) for t in old.get("types", [])}
    changed_types = {t["owner"] for t in index["types"] if (t["owner"], t["digest"]) not in prior_types}
    def identity(f):
        return (f["owner"], f["method"], f["group"], f["detail"], f["label"], f["loop"], f["deferred"])

    previous = Counter(identity(f) for f in old.get("findings", []))
    categories = {"class-comment": "类说明", "method-comment": "关键方法说明", "naming": "命名建议",
                  "rename": "序列化与改名待核"}
    sensitive = set()
    for row in index["findings"]:
        tag = row["group"]
        if tag == "effect":
            continue
        key = identity(row)
        existing = previous[key] > 0
        if existing:
            previous[key] -= 1
        state = "当前" if not old else ("存量" if existing else "新增")
        if tag == "cost":
            context = "回调或局部函数，核对频率" if row["deferred"] else contexts.get(row["method"], "")
            if row["loop"]:
                context = "循环体 " + context
            group = "高频与循环候选" if row["loop"] or (context and not row["deferred"]) else "其他性能线索"
            if not context:
                context = "频率未确认"
        else:
            group = categories[tag]
            context = row["label"] or "核对说明是否包含职责、约束及副作用"
            if tag == "rename":
                sensitive.add((row["owner"], row["detail"]))
                context += " 核对 Prefab、协议、反射和旧存档后再改名"
            touched = row["method"] in changed if row["method"] else row["owner"] in changed_types
            if tag == "naming" and not row["method"] and existing:
                touched = False
            if old and not touched and tag != "rename":
                group = "存量规范线索"
        groups[group].append(dict(row, context=state + " · " + context))
    for row in old.get("findings", []):
        if row["group"] == "rename" and (row["owner"], row["detail"]) not in sensitive:
            groups["序列化与改名待核"].append(dict(row, context="旧声明消失或序列化条件变化，核对迁移和外部引用"))
    return groups
