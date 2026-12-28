"""Read OpenSpec's active change, native apply instructions and optional validation. Never write tasks."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


def locate(start):
    """Use the nearest project, never a sibling or a different enclosing Unity project."""
    here = start.resolve(strict=True)
    for root in (here, *here.parents):
        if (root / "openspec/changes").is_dir():
            return root
        if (root / "ProjectSettings/ProjectVersion.txt").is_file():
            break
    raise ValueError("未找到 openspec/changes，请在已使用 OpenSpec 的项目中运行")


def query(root, *args):
    """Invoke the installed CLI with fixed read-only commands and JSON output."""
    cli = shutil.which("openspec")
    if not cli:
        raise ValueError("找不到 OpenSpec CLI，请先核对本机 PATH")
    env = dict(os.environ, OPENSPEC_TELEMETRY="0")
    proc = subprocess.run([cli, *args, "--json"], cwd=root, env=env, timeout=60,
                          capture_output=True, encoding="utf-8", errors="replace")
    if proc.returncode and not (args[0] == "validate" and proc.returncode == 1):
        raise ValueError((proc.stderr or proc.stdout or "OpenSpec 执行失败")[:800])
    data = json.loads(proc.stdout.lstrip("\ufeff"))
    if not isinstance(data, dict):
        raise ValueError("OpenSpec 返回格式不支持，请检查 CLI 版本")
    return data


def inspect(root, name=None, validate=False):
    """Preserve native task IDs and context files. Artifact readiness is not implementation approval."""
    if not name:
        if validate:
            raise ValueError("--validate 需要明确 --change")
        return query(root, "list"), 0
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name) or name.casefold() == "archive":
        raise ValueError("请指定有效的活动变更名")
    base = root / "openspec/changes" / name
    if not base.is_dir() or base.resolve() != base:
        raise ValueError("未找到活动变更或目录为链接，请核对项目与变更名")
    status = query(root, "status", "--change", name)
    apply = query(root, "instructions", "apply", "--change", name)
    if (status["changeName"] != name or apply["changeName"] != name or
            status["schemaName"] != apply["schemaName"] or Path(apply["changeDir"]).resolve() != base):
        raise ValueError("变更目录、名称或 schema 不一致，请刷新 OpenSpec")
    for files in apply["contextFiles"].values():
        for file in files:
            path = (root / file).resolve()
            if root not in path.parents or not path.is_file():
                raise ValueError(f"上下文文件不存在或超出项目 {file}")
    state = apply["state"]
    tasks, progress = apply["tasks"], apply["progress"]
    if state not in ("blocked", "ready", "all_done"):
        raise ValueError(f"无法识别 OpenSpec 实施状态 {state}")
    if (not all(type(t["done"]) is bool for t in tasks) or len({t["id"] for t in tasks}) != len(tasks)
            or progress["total"] != len(tasks) or progress["complete"] != sum(t["done"] for t in tasks)
            or progress["remaining"] != len(tasks) - progress["complete"]
            or (state == "all_done" and progress["remaining"])):
        raise ValueError("任务与 OpenSpec 进度不一致，请重新读取")
    result = dict(status=status, apply=apply, clientReview="not_evaluated")
    attention = state == "blocked"
    if validate:
        data = query(root, "validate", name, "--type", "change", "--strict", "--no-interactive")
        matches = [r for r in data["items"] if r["id"] == name and r["type"] == "change"]
        if len(matches) != 1:
            raise ValueError("未收到对应变更的校验结果")
        result["validation"] = matches[0]
        attention |= matches[0]["valid"] is not True
    return result, int(attention)


def render(data):
    """Display a short handoff. JSON retains the original, complete OpenSpec instructions."""
    if "changes" in data:
        print("活动变更", len(data["changes"]))
        for change in data["changes"]:
            print(change["name"], change["status"], change["completedTasks"], "/", change["totalTasks"])
        return
    status, apply = data["status"], data["apply"]
    p = apply["progress"]
    print(status["changeName"], status["schemaName"], "文档齐备", status["isComplete"])
    print("实施状态", apply["state"], "已完成", p["complete"], "/", p["total"], "剩余", p["remaining"])
    for kind, files in apply["contextFiles"].items():
        for file in files:
            print(kind, file)
    if apply["state"] == "blocked":
        print("待补材料", *apply.get("missingArtifacts", []))
    elif apply["state"] == "all_done":
        print("请复核验收证据和规格差异。未执行归档。")
    else:
        for task in apply["tasks"]:
            if not task["done"]:
                print("待办", task["id"], task["description"])
    if "validation" in data:
        print("规格严格校验", data["validation"]["valid"])
        for issue in data["validation"]["issues"]:
            print(issue["level"], issue["message"])
    print("未核定第 1 项手动授权、第 6 项两图审核或客户端验证。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--change", help="活动变更名，省略时只列出变更")
    parser.add_argument("--validate", action="store_true", help="同时执行 OpenSpec 严格校验")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        data, code = inspect(locate(args.root), args.change, args.validate)
        if args.json:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            render(data)
        return code
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
