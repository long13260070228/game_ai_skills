"""Collect static activity evidence and generate a per-scenario acceptance matrix."""
import argparse
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from client_probe import locate
from csharp_scan import Project, Report, dispatched, reachable
from lifecycle_probe import inspect_owner, requests as inspect_request

SCENARIOS = (
    ("跨天·仅入口", "记录状态、详情、红点各自来源与次数。入口更新，不主动开窗"),
    ("跨天·窗口已开", "同一账号、期次、activeName、tab 对照。每日资格和红点一致，排除重复详情请求"),
    ("关闭·旧响应晚到", "让旧期成功响应最后抵达，核对数据、窗口、全部入口、红点和排队弹窗均未复活"),
    ("失败·重连", "模拟超时和断线，检查解锁、重同步、重试。不可将请求失败当作确认关闭"),
    ("关窗·重开", "请求途中关窗并重开，旧响应不得操作新实例，监听和计时器数量回到基线"),
    ("领奖·连续点击", "成功与推送交错、失败重试、回调前销毁。核对服务端流水、到账和弹奖各自次数"),
    ("日内到期·重登", "分别覆盖结算期和最终关闭，后台越界、切换账号后按服务端状态恢复"),
)


def sites(methods, pattern):
    """Collect line evidence only from the selected methods."""
    return [m.at(hit.start()) for m in methods for hit in re.finditer(pattern, m.code)]


def data_contract(project, window, explicit, report):
    """Follow generic activity data, its response key and the manager's registration."""
    name = next((t.arg for t in window if t.base == "WindowActivityBase"), "")
    if explicit and name and explicit != name:
        raise ValueError(f"指定数据 {explicit} 与窗口泛型 {name} 不符")
    if not name:
        report.add("待核", "活动窗", "未解析 WindowActivityBase<T>，核实窗口类型和真实数据所有者")
    data = project.chain(name or explicit or "")
    if not any(t.name == "DataActivityBase" for t in data):
        report.add("待核", "活动数据", "未解析 DataActivityBase 继承链")
    block = data[0].block
    match = re.search(r'\bResponseKey\s*=\s*("[^"]+"|\w+)', block.raw)
    key = match[1] if match else ""
    if key and not key.startswith('"'):
        const = re.search(r'\bconst\s+string\s+' + re.escape(key) + r'\s*=\s*("[^"]+")', block.raw)
        key = const[1] if const else ""
    manager = project.get("DataManager").block
    assigned = re.search(r"(\w+)\s*=\s*new\s+" + re.escape(data[0].name) + r"\s*\(", manager.code)
    reg = None
    if assigned:
        field = re.escape(assigned[1])
        reg = re.search(r"\bdataHashtable\.Add\(\s*" + field + r"\.ResponseKey\s*,\s*" + field + r"\s*\)", manager.code)
    evidence = ([block.at(match.start())] if match else []) + [
        manager.at(m.start()) for m in (assigned, reg) if m]
    report.add("证据" if reg and key else "待核", "数据归属",
               f"{window[0].name} → {data[0].name}，ResponseKey={key or '未解析'}，"
               f"DataManager {'有实例及注册' if reg else '未确认实例与注册'}", *evidence)
    if assigned:
        expected = r"\bDataManager\.Instance\." + re.escape(assigned[1]) + r"\b"
        access = sites(window[0].methods, expected)
        report.add("证据" if access else "待核", "窗口取数", assigned[1] + " 的直接访问位置", *access[:3])
    return data


def timing(project, report):
    """Distinguish dispatch order from asynchronous completion."""
    day = project.get("DataManager")
    load = sites([m for m in day.methods if m.name == "StartNextDayCountDown"], r"\.LoadStatus\s*\(")
    event = sites([m for m in day.methods if m.name == "StartNextDayCountDown"], r"\.SendMessage\s*\(\s*GMessageEventIds.NextDay")
    status = project.get("DataActivityStatus")
    callback = sites([m for m in status.methods if m.name == "LoadStatus"], r"SetResponseCallback\w+\(OnLoadStatusFinished")
    update = sites([m for m in status.methods if m.name == "OnLoadStatusFinished"], r"\bSetResponseDict\s*\(")
    report.add("证据" if load and event and callback and update else "待核", "跨天时序",
               "按行号核对状态发起与 NextDay 发送。状态写入依赖回包，不能假定广播时已完成",
               *load, *event, *callback, *update)
    callbacks = dispatched(project.chain("SocketRequestApp"), "OnResponseCallback")
    for m in callbacks:
        write = re.search(r"\.SetResponseDict\s*\(", m.code)
        notify = re.search(r"\bRaiseResponseCallback\s*\(", m.code)
        if write and notify and write.start() < notify.start():
            report.add("证据", "写入顺序", "满足数据更新条件时，分发在业务回调之前。检查旧期过滤和重复入账",
                       m.at(write.start()), m.at(notify.start()))
            return
    report.add("待核", "写入顺序", "核查响应更新开关、状态分发与业务回调顺序")


def next_day(chain, report):
    """Look for actual subscriptions and follow their named handlers, not unused base hooks."""
    startup = list(reachable(chain, ["OnCreate", "Awake", "Start", "OnEnable", "OnRefresh"]))
    name = chain[0].name
    found = []
    for method in startup:
        for hit in re.finditer(r"AddListener\s*\(\s*GMessageEventIds\.NextDay\s*,\s*(\w+)\s*\)", method.code):
            handlers = list(reachable(chain, [hit[1]]))
            direct = sites(handlers, r"CreateAppRequest\s*\(\s*GAppRequestType\.getSingleActive\b")
            forwarded = sites(handlers, r"\.\s*RequestData(?:Quiet)?\s*\(")
            if direct:
                found.append(("直发", direct[0]))
            if forwarded:
                found.append(("经对象请求", forwarded[0]))
            report.add("证据" if direct or forwarded else "待核", "跨天订阅",
                       f"{name} → {hit[1]}，直发详情 {len(direct)} 处，对象请求候选 {len(forwarded)} 处",
                       method.at(hit.start()), *direct, *forwarded)
    if not found:
        alternatives = sites(startup, r"\.OnUpdate\s*\+=|\.Schedule\s*\(|\.RequestData\s*\(")
        report.add("待核", "跨天覆盖", f"{name} 未追到跨天详情调用，核对数据通知、计时器或外部调度",
                   *alternatives)
    return found


def inspect_activity(project, window, entries, explicit, extra, report):
    """Compare the activity's dispatch paths and local guard scope, never actual counts."""
    win = project.chain(window)
    data = data_contract(project, win, explicit, report)
    timing(project, report)
    requests = dispatched(data, "RequestData")
    guards = []
    for method in requests:
        for guard in re.finditer(r"\bif\s*\(\s*(\w*[Rr]equest\w*)\s*!=\s*null\s*\)\s*\{?\s*return\s*;", method.code):
            if re.search(r"\b" + re.escape(guard[1]) + r"\s*=\s*request\w*\s*;", method.code[guard.end():]):
                guards.append(method.at(guard.start()))
    report.add("证据" if guards else "待核", "详情防重",
               "仅覆盖实际经过该入口的请求" if guards else "当前实现未识别请求对象防重，另查上游与网络层",
               *(guards or [m.at() for m in requests]))
    triggers = []
    if not entries:
        report.add("待核", "业务入口", "没有指定 --entry，未覆盖大厅、场内或合集入口")
    for chain in [win] + [project.chain(e) for e in dict.fromkeys(entries)]:
        triggers.extend(next_day(chain, report))
    for method in requests:
        if method.owner != data[0].name:
            inspect_request(method, [m for t in data for m in t.methods], data, report)
    if len(triggers) > 1 and any(k == "直发" for k, _ in triggers):
        report.add("风险", "跨天重复详情", "多处跨天触发，直发路径未经过数据对象的在途检查。核对订阅共存、参数及实际发包",
                   *(site for _, site in triggers))
    for name in dict.fromkeys([window, *entries, data[0].name, *extra]):
        inspect_owner(project, name, report, data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--configuration", choices=("Debug", "Release"), default="Debug")
    parser.add_argument("--window", required=True, help="已编译的活动窗口短类名")
    parser.add_argument("--entry", action="append", default=[], help="大厅或场内入口短类名，可重复")
    parser.add_argument("--data", help="核对预期活动数据类型")
    parser.add_argument("--also", action="append", default=[], help="附加检查子视图等资源所有者")
    parser.add_argument("--matrix", action="store_true", help="追加未运行的业务验收场景")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        project = Project(locate(args.root), args.configuration)
        report = Report()
        inspect_activity(project, args.window, args.entry, args.data, args.also, report)
        for note in sorted(set(project.notes)):
            report.add("边界", "分析范围", note)
        if args.matrix:
            for case, expectation in SCENARIOS:
                report.add("未运行", case, f"{args.window} · {expectation}")
        return report.emit(args.json)
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
