"""Compare exact hotfix IL dependencies against explicitly evidenced target packages."""
import argparse
from collections import Counter
from pathlib import Path
import subprocess
import sys

from build_verify import require
from client_probe import locate
from release_evidence import artifact, digest, index_hotfix, load, save, validate_artifact


def target_for(binary, version, platform, channel, defines):
    """Use artifact SHA-256, not version strings, as the build discriminator."""
    for value in (version, platform, channel):
        require(isinstance(value, str) and value.strip(), "版本、平台、渠道均不能为空")
    if defines is not None:
        require(isinstance(defines, list) and all(isinstance(x, str) and x.isidentifier() for x in defines),
                "宏名格式不支持")
    return dict(sha256=binary["sha256"], version=version, platform=platform, channel=channel,
                defines=None if defines is None else sorted(set(defines)))


def source_review(target, proof, claims):
    """Check the archived build export independently of the assertion file."""
    source = proof.get("source")
    if source is None:
        return "declared_only"
    validate_artifact(source)
    export = load(source["path"], "capability-source")
    require(export["target"] == target and isinstance(export["claims"], dict),
            "原始能力清单与主包身份不符")
    require(all(export["claims"].get(k) == v for k, v in claims.items()),
            "声明与构建原件的签名或证据内容不符")
    return "source_matched"


def verified_claims(target, proof, payload=None):
    """Ingest reviewed claims only. Lack of a generated registration never proves failure."""
    if proof is None:
        return {}
    validate_artifact(proof)
    data = load(proof["path"], "capability-evidence")
    require(target == data["target"] and target["defines"] is not None,
            "证据与产物、平台、版本、渠道或宏不一致，或目标宏未确认")
    claims = data["claims"]
    require(isinstance(claims, dict), "claims 应按完整依赖 ID 编制")
    review = source_review(target, data, claims)
    for key, item in claims.items():
        require(key.partition("|")[0] in ("member", "field", "type", "adapter", "delegate", "dynamic")
                and key.partition("|")[2], "能力证据需要精确 IL ID")
        require(item["state"] in ("supported", "unsupported"), "未确认项请省略，不要填猜测值")
        require(item["basis"] in ("registration", "builtin", "runtime") and
                isinstance(item["location"], str) and item["location"].strip(), "需给出证据类型和可复核定位")
        require(key.partition("|")[0] != "dynamic" or item["basis"] == "runtime",
                "反射或间接调用只能使用指定热更构建的运行证据")
        if key.startswith("dynamic|") and item["state"] == "supported":
            require(isinstance(item.get("sites"), list) and item["sites"] and
                    all(isinstance(s, str) for s in item["sites"]), "动态支持证据须列出覆盖位置")
        if item["basis"] == "runtime":
            digest = item["hotfix_sha256"]
            require(isinstance(digest, str) and len(digest) == 64 and
                    all(c in "0123456789abcdef" for c in digest), "运行证据缺少有效热更哈希")
    return {key: dict(item, review=review) for key, item in claims.items()
            if item["basis"] != "runtime" or payload is None or item["hotfix_sha256"] == payload}


def read_package(path, payload, root=None):
    record = load(path, "package")
    if root is not None:
        require(record.get("project", str(root)) == str(root), "主包记录来自另一工程")
    validate_artifact(record["binary"])
    target = record["target"]
    require(target == target_for(record["binary"], target["version"], target["platform"],
                                 target["channel"], target["defines"]), "产物身份不一致")
    return target, verified_claims(target, record["proof"], payload)


def read_index(path, root=None):
    result = load(path, "hotfix")
    checksum = result.pop("index_sha256", None)
    require(checksum == digest(result), "依赖索引被修改，请重新生成")
    validate_artifact(result["binary"])
    if root is not None:
        require(result.get("project", str(root)) == str(root), "热更索引来自另一工程")
    require(isinstance(result["rows"], dict) and result["rows"], "依赖索引为空")
    return result


def dynamic_kind(display):
    """Prioritize indirect invocation separately without weakening runtime requirements."""
    if display.startswith("System.Type::GetTypeFromHandle("):
        return "type_handle"
    if display == "calli":
        return "indirect"
    if any(name in display for name in ("::Invoke(", "::CreateInstance", "::MakeGenericMethod",
                                        "::GetValue(", "::SetValue(")):
        return "reflection_access"
    return "metadata_or_other"


def compare(current, previous, packages):
    """Classify every signature or only new ones. Retain changed call sites as separate leads."""
    require(packages, "至少指定一个主包")
    targets = [item[0] for item in packages]
    require(len(set(t["sha256"] for t in targets)) == len(targets), "不能重复使用同一主包产物")
    if previous:
        require(current["assembly"].split(",")[0] == previous["assembly"].split(",")[0],
                "基线程序集不匹配")
    before = previous["rows"] if previous else {}
    after = current["rows"]
    changes = {}
    results = {}
    full = Counter()
    dynamic_sites = Counter()
    unresolved = []
    blocked = []
    for key, row in sorted(after.items()):
        if key in before:
            # Ignore offsets: other instructions may move without changing this call.
            def callers(item):
                return Counter(s.rsplit(" IL_", 1)[0] for s in item["sites"])
            extra = callers(row) - callers(before[key])
            if extra:
                changes[key] = dict(extra)
        evidence = [claims.get(key) for _, claims in packages]
        if key.startswith("dynamic|"):
            dynamic_sites[dynamic_kind(row["display"])] += len(row["sites"])
            evidence = [item if not item or item["state"] == "unsupported" or
                        set(row["sites"]) <= set(item["sites"]) else None for item in evidence]
        states = [r["state"] if r else "unknown" for r in evidence]
        if "unsupported" in states:
            result = "partial" if "supported" in states else "blocked"
        elif "unknown" in states:
            result = "unknown"
        else:
            result = "common"
        full[result] += 1
        if "unsupported" in states:
            blocked.append(key)
        elif any(not r or r.get("review") != "source_matched" for r in evidence):
            unresolved.append(key)
        if key in before:
            continue
        results[key] = dict(category=result, evidence=evidence, states=states,
                            display=row["display"], sites=row["sites"], sourceCandidates=row["candidates"])
        if key.startswith("dynamic|"):
            results[key]["dynamicKind"] = dynamic_kind(row["display"])
    # Keep assembly and TypeRef changes distinct from individual executable use sites.
    metadata = {}
    if previous:
        for field in ("references", "metadataTypes"):
            old, new = set(previous[field]), set(current[field])
            metadata[field] = dict(added=sorted(new - old), removed=sorted(old - new))
    return dict(schema=1, kind="compatibility", scope="delta" if previous else "full",
                fullReview=dict(counts=dict(full), dynamicSites=dict(dynamic_sites), blocked=blocked, unconfirmed=unresolved,
                                status="blocked" if blocked else "unconfirmed" if unresolved else "source_matched"),
                metadataChanges=metadata,
                hotfix=current["binary"], mvid=current["mvid"], targets=targets,
                previous=previous["binary"] if previous else None,
                removed=sorted(before.keys() - after.keys()), addedUses=changes,
                counts=dict(Counter(row["category"] for row in results.values())),
                kinds=dict(Counter(k.partition("|")[0] for k in results)), results=results)


def run(args):
    root = locate(args.root)
    attention = False
    if args.action == "index":
        data = index_hotfix(root, args.dll, args.csi, args.cecil, not args.no_source)
        print("热更程序集", data["assembly"], data["mvid"])
        print("静态依赖", dict(Counter(r["kind"] for r in data["rows"].values())))
        if data["localSource"]:
            print("当前源码同形候选", sum(bool(r["candidates"]) for r in data["rows"].values()),
                  "无法解析项", len(data["localSource"]["issues"]), "不代表目标主包支持")
    elif args.action == "package":
        binary = artifact(args.artifact)
        target = target_for(binary, args.version, args.platform, args.channel,
                            [] if args.no_defines else args.define)
        proof = artifact(args.proof) if args.proof else None
        data = dict(schema=1, kind="package", project=str(root), binary=binary, target=target, proof=proof)
        print("主包", target, "已提供声明", len(verified_claims(target, proof)))
    else:
        current = read_index(args.current, root)
        previous = read_index(args.previous, root) if args.previous else None
        packages = [read_package(path, current["binary"]["sha256"], root) for path in args.package]
        data = compare(current, previous, packages)
        records = [load(path, "package") for path in args.package]
        data["inputs"] = dict(project=str(root), current=artifact(args.current),
                              previous=artifact(args.previous) if previous else None,
                              packages=[dict(record=artifact(path), proof=r["proof"],
                                             source=load(r["proof"]["path"], "capability-evidence").get("source")
                                             if r["proof"] else None) for path, r in zip(args.package, records)])
        review = data["fullReview"]
        review["legacyOrigin"] = any("project" not in r for r in [current, *records] + ([previous] if previous else []))
        if review["legacyOrigin"] and review["status"] == "source_matched":
            review["status"] = "unconfirmed"
        print("核对范围", data["scope"], "主包", len(packages), "声明统计", data["counts"])
        print("全量核对", review["status"], "明确阻断", len(review["blocked"]),
              "原件未确认", len(review["unconfirmed"]), "旧记录缺工程来源", review["legacyOrigin"])
        if previous:
            print("新增使用位置涉及签名", len(data["addedUses"]), "已移除", len(data["removed"]))
        else:
            print("未提供上版基线，仅核对当前全部依赖")
        for name, change in data["metadataChanges"].items():
            print(name, "新增", len(change["added"]), "移除", len(change["removed"]))
        attention = (bool(data["addedUses"]) or any(k != "common" for k in data["counts"]) or
                     any(row["added"] for row in data["metadataChanges"].values()))
        data["compatExit"] = args.compat
        if not args.compat:
            attention |= review["status"] != "source_matched"
    save(root, args.out, data)
    return int(attention)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    modes = parser.add_subparsers(required=True, dest="action")
    index = modes.add_parser("index", help="读取热更 DLL 或 GameData.bytes 的外部引用")
    index.add_argument("--dll", type=Path, required=True)
    index.add_argument("--cecil", type=Path)
    index.add_argument("--csi", type=Path)
    index.add_argument("--no-source", action="store_true")
    packages = modes.add_parser("package", help="固定主包身份，可附经核对的独立证据")
    packages.add_argument("--artifact", type=Path, required=True)
    for name in ("version", "platform", "channel"):
        packages.add_argument("--" + name, required=True)
    definitions = packages.add_mutually_exclusive_group()
    definitions.add_argument("--define", action="append", help="逐项传入已核实的构建宏，省略表示未知")
    definitions.add_argument("--no-defines", action="store_true", help="仅用于已确认没有构建宏的样本")
    packages.add_argument("--proof", type=Path)
    check = modes.add_parser("compare", help="核对全部或相对上一版新增的 IL 依赖")
    check.add_argument("--current", required=True, type=Path)
    check.add_argument("--previous", type=Path)
    check.add_argument("--compat", action="store_true", help="仅按旧版所选范围与声明返回退出码，不可用作全量判断")
    check.add_argument("--package", type=Path, action="append", required=True)
    for mode in (index, packages, check):
        mode.add_argument("--out", type=Path, required=True, help="Unity 工程外的新 JSON 文件")
    args = parser.parse_args()
    try:
        return run(args)
    except (KeyError, TypeError, ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
