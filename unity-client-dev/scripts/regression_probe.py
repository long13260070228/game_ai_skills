"""Check offline snippets and replay observations for Play Mode and each target ILRuntime."""
import argparse
from collections import Counter
from pathlib import Path
import subprocess
import sys

from build_verify import require
from client_probe import locate
from offline_checks import isolated
from release_evidence import artifact, digest, load, save, validate_artifact
from release_probe import read_index, read_package

SUITE = Path(__file__).resolve().parents[1] / "assets/regression-cases.json"
SAFETY = ("exceptions", "network_requests", "transactions")
REQUEST_COUNTS = ("requests", "detailRequests", "paidRequests")


def evaluate(expected, actual):
    """Missing observations or type mismatches fail the case, including 0 vs false."""
    require(isinstance(actual, dict), "用例必须记录观测值")
    differences = [k for k, v in expected.items()
                   if k not in actual or type(actual[k]) is not type(v) or actual[k] != v]
    differences.extend(sorted(actual.keys() - expected.keys() - set(SAFETY)))
    differences.extend(k for k in SAFETY if k in actual and
                       (type(actual[k]) is not int or actual[k] != 0))
    return dict(status="failed" if differences else "passed", differences=differences, actual=actual)


def log_cases(data, observed, intervals):
    """Link case observations to disjoint ranges in a mock runner's structured export."""
    batch = data.get("batch_id")
    if batch is None:
        return {}
    require(isinstance(batch, str) and batch.strip(), "缺少有效运行批次")
    log = load(data["log"]["path"], "runtime-log")
    for key in ("batch_id", "mode", "environment", "package_sha256", "hotfix_sha256", "suite_sha256"):
        require(log.get(key) == data.get(key), f"运行日志不匹配 {key}")
    cases = log["cases"]
    require(isinstance(cases, dict) and observed.keys() <= cases.keys(), "日志缺少场景")
    for name in observed:
        span = cases[name]
        start, end = span["start"], span["end"]
        require(type(start) is int and type(end) is int and 0 <= start < end, "日志事件区间无效")
        used = intervals.setdefault(data["log"]["sha256"], [])
        require(all(end < lo or start > hi for lo, hi in used), "场景日志区间重叠")
        used.append((start, end))
        ids = span["request_ids"]
        require(isinstance(ids, list) and all(isinstance(i, str) and i.strip() for i in ids)
                and len(ids) == len(set(ids)), "请求 ID 无效或重复")
        require(digest(span["observed"]) == digest(observed[name]), "日志观测与填报不一致")
        require(all(k in span for k in SAFETY), "日志缺少异常、外网或交易计数")
    return cases


def replay(hotfix, targets, evidence):
    """Require matching builds, samples and source logs. Never trust a supplied pass flag."""
    suite = load(SUITE, "business-suite")
    samples = artifact(SUITE)
    cases = suite["cases"]
    require(cases and all(c["expected"] and c["steps"] and c["samples"] and
                          set(c["samples"]) <= suite["protocol"].keys() for c in cases.values()),
            "场景缺少步骤、断言或数据样例")
    packages = {target["sha256"]: target for target in targets}
    require(packages and len(packages) == len(targets), "需提供不同的目标包")
    rows = {key: {case: dict(status="not_run") for case in cases} for key in ["playmode", *packages]}
    records = []
    groups, intervals, logs = {}, {}, {}
    for path in evidence:
        record = artifact(path)
        data = load(path, "runtime-run")
        require(data["suite_sha256"] == samples["sha256"] and data["hotfix_sha256"] == hotfix["sha256"],
                "运行证据不属于本样例或热更构建")
        mode = data["mode"]
        env = data["environment"]
        require(isinstance(env, dict) and all(isinstance(env.get(k), str) and env[k].strip()
                for k in ("unity", "platform", "device", "build")) and env.get("transport") == "mock",
                "缺少运行环境信息或不是模拟通信")
        if mode == "playmode":
            require(data.get("package_sha256") is None, "Play Mode 不可计入目标包实测")
            key = mode
        else:
            key = data["package_sha256"]
            require(mode == "ilruntime" and key in packages and env["platform"] == packages[key]["platform"],
                    "目标主包、运行模式或平台不一致")
        validate_artifact(data["log"])
        require(data["log"]["sha256"] != record["sha256"], "请提供独立原始日志")
        identity = (data.get("batch_id"), digest(env))
        require(groups.setdefault(key, identity) == identity, "同一目标不能混合环境、构建或运行批次")
        require(logs.setdefault(data["log"]["sha256"], key) == key, "不同目标不能共用同一份日志")
        observed = data["cases"]
        require(isinstance(observed, dict) and observed and observed.keys() <= cases.keys(), "未知或空用例集")
        spans = log_cases(data, observed, intervals)
        for name, values in observed.items():
            require(rows[key][name]["status"] == "not_run", f"重复执行结果，请单独出报告 {name}")
            result = dict(evaluate(cases[name]["expected"], values), record=len(records))
            if spans:
                span = spans[name]
                result["events"] = {k: span[k] for k in ("start", "end", "request_ids", *SAFETY)}
                result["differences"].extend(k for k in SAFETY if type(span[k]) is not int or span[k] != 0)
                for field in REQUEST_COUNTS:
                    if field in cases[name]["expected"] and values.get(field) != len(span["request_ids"]):
                        result["differences"].append("request_ids:" + field)
                if result["differences"]:
                    result["status"] = "failed"
            elif result["status"] == "passed":
                result["status"] = "reported_only"
            rows[key][name] = result
        records.append(dict(input=record, environment=env, log=data["log"], group=key,
                            batch_id=data.get("batch_id")))
    counts = {key: dict(Counter(row["status"] for row in group.values())) for key, group in rows.items()}
    pending = {key: [k for k, row in group.items() if row["status"] == "not_run"] for key, group in rows.items()}
    return dict(schema=1, kind="regression", hotfix=hotfix, targets=targets, suite=samples,
                scenarios=suite, records=records, runs=rows, counts=counts, not_run=pending)


def run(args):
    root = locate(args.root)
    index = read_index(args.current, root)
    hotfix = index["binary"]
    targets = [read_package(path, hotfix["sha256"], root)[0] for path in args.package]
    report = replay(hotfix, targets, args.evidence)
    report["project"] = str(root)
    report["legacyOrigin"] = "project" not in index or any(
        "project" not in load(p, "package") for p in args.package)
    checks = report["isolated"] = dict(scope="local_source_only", appliesToBinary=False,
                                        results={k: "not_run" for k in ("Sign", "Reward", "Action")})
    if args.isolated:
        try:
            checks.update(isolated(root))
        except (KeyError, ValueError, OSError, subprocess.TimeoutExpired) as error:
            checks["unavailable"] = str(error)
            print("隔离环境未完成", error)
    print("本机源码片段", checks["results"])
    compat = report["compatExit"] = getattr(args, "compat", False)
    print("旧记录缺工程来源", report["legacyOrigin"], "兼容退出码", compat)
    for group, counts in report["counts"].items():
        print(group, counts)
    save(root, args.out, report)
    accepted = {"passed", "reported_only"} if compat else {"passed"}
    return int((report["legacyOrigin"] and not compat) or any(s != "passed" for s in checks["results"].values()) or
               any(set(counts) - accepted for counts in report["counts"].values()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--package", type=Path, action="append", required=True)
    parser.add_argument("--isolated", action="store_true", help="使用受信工程本机 Editor ILRuntime 执行固定片段")
    parser.add_argument("--compat", action="store_true", help="仅兼容旧填报退出码，不改变未核验标记及错误")
    parser.add_argument("--evidence", type=Path, action="append", default=[], help="导入模拟通信环境的实测记录")
    parser.add_argument("--out", type=Path, required=True)
    try:
        return run(parser.parse_args())
    except (ValueError, OSError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
