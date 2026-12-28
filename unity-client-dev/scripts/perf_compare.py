"""Compare local before/after performance captures with matched inputs. No synthetic measurements."""
import argparse
import json
import math
from pathlib import Path
from statistics import median
import sys

CONDITIONS = ("device", "os", "platform", "unity", "runtime", "build_mode", "resolution",
              "quality", "fps_cap", "scene", "operation", "dataset", "capture_window", "profiler")
METRICS = {"open_ms": "打开耗时 ms", "p95_ms": "P95 帧时 ms", "gc_bytes": "窗口总分配 B",
           "instances": "新建实例数", "peak_memory_bytes": "内存峰值 B", "draw_calls": "实测绘制调用数"}
PHASES = ("first", "repeat")


def template():
    """Nulls represent missing measurements. Each sample is a run, not a frame."""
    sample = {k: None for k in ("open_ms", "frame_ms", "gc_bytes", "instances")}
    return dict(version=1, build=None, evidence=None, conditions=dict.fromkeys(CONDITIONS),
                phases={p: [dict(sample)] for p in PHASES})


def number(value, label, integer=False):
    if (type(value) not in (int, float) or not math.isfinite(value) or value < 0 or
            (integer and type(value) is not int)):
        raise ValueError(f"{label} 需要有限非负{'整数' if integer else '数值'}")
    return value


def aggregate(samples, phase):
    """Summarize per-run measurements. Compute P95 by nearest rank for each run."""
    if not isinstance(samples, list) or not samples:
        raise ValueError(f"{phase} 需要至少一次采集，没有采集请保留模板中的 null")
    if not all(isinstance(row, dict) for row in samples):
        raise ValueError("样本应为对象")
    unknown = set().union(*(r.keys() for r in samples)) - (METRICS.keys() - {"p95_ms"}) - {"frame_ms"}
    if unknown:
        raise ValueError(f"不支持的指标 {sorted(unknown)}")
    result = {}
    for name in METRICS:
        raw = [r.get("frame_ms" if name == "p95_ms" else name) for r in samples]
        if all(v is None for v in raw):
            continue
        if any(v is None for v in raw):
            raise ValueError(f"{phase} 的 {name} 样本缺失，不能静默过滤")
        if name == "p95_ms":
            values = []
            for frames in raw:
                if not isinstance(frames, list) or not frames:
                    raise ValueError("frame_ms 需要非空逐帧耗时数组")
                ordered = sorted(number(v, "frame_ms") for v in frames)
                values.append(ordered[math.ceil(len(ordered) * 0.95) - 1])
        else:
            values = [number(v, name, name != "open_ms") for v in raw]
        result[name] = median(values)
    return result


def validate(data):
    """Require explicit capture context, not just identically empty templates."""
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("仅支持版本 1 的采集数据")
    for key in ("build", "evidence"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"缺少 {key} 采集标识")
    conditions = data.get("conditions")
    if not isinstance(conditions, dict):
        raise ValueError("缺少采集条件")
    missing = [key for key in CONDITIONS if not isinstance(conditions.get(key), str) or not conditions[key].strip()]
    if missing:
        raise ValueError(f"采集条件缺失 {missing}")
    if not isinstance(data.get("phases"), dict) or set(data["phases"]) != set(PHASES):
        raise ValueError("请分别提供 first 与 repeat，未采集的阶段填 null")


def compare(before, after):
    """Reject mismatched scenarios. Preserve unavailable metrics and zero baselines."""
    for data in (before, after):
        validate(data)
    a, b = before["conditions"], after["conditions"]
    different = [k for k in sorted(a.keys() | b.keys()) if k not in a or k not in b or a[k] != b[k]]
    if different:
        raise ValueError(f"采集条件不同，停止比较 {different}")
    output = dict(conditions=a, builds=[before["build"], after["build"]],
                  evidence=[before["evidence"], after["evidence"]], phases={})
    for phase in PHASES:
        left, right = before["phases"][phase], after["phases"][phase]
        x = aggregate(left, phase) if left is not None else {}
        y = aggregate(right, phase) if right is not None else {}
        values = {}
        for name in METRICS:
            if name in x and name in y:
                delta = y[name] - x[name]
                values[name] = dict(before=x[name], after=y[name], delta=delta,
                                    percent=100 * delta / x[name] if x[name] else None)
            else:
                values[name] = None
        output["phases"][phase] = dict(samples=[len(left or []), len(right or [])], metrics=values)
    return output


def render(result):
    print("采集版本", *result["builds"], "证据", *result["evidence"])
    for phase, block in result["phases"].items():
        print("首次打开" if phase == "first" else "重复打开", "前后样本数", *block["samples"])
        for name, entry in block["metrics"].items():
            if entry is None:
                print(" ", METRICS[name], "未测或无法配对")
                continue
            ratio = "基线为零" if entry["percent"] is None else f"{entry['percent']:+.2f}%"
            print(" ", METRICS[name], entry["before"], "→", entry["after"], f"差值 {entry['delta']:+g}", ratio)
    print("按提供的采集记录计算各次中位数，差值为后减前。未核验原始 Profiler 文件。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", action="store_true", help="输出空白 JSON 模板")
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.template:
        print(json.dumps(template(), indent=2))
        return 0
    if not args.before or not args.after:
        parser.error("请提供 --before 和 --after 或选择 --template")
    try:
        result = compare(*(json.loads(p.read_text(encoding="utf-8-sig")) for p in (args.before, args.after)))
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            render(result)
        return int(not any(v for p in result["phases"].values() for v in p["metrics"].values()))
    except (OSError, ValueError, OverflowError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
