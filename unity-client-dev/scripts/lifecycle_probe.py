"""Static lifetime, request and reward evidence for explicitly selected C# owners."""
import argparse
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from client_probe import locate
from csharp_scan import Project, Report, dispatched, end_of, reachable

EVENT = re.compile(r"(?P<obj>[\w.]+)\.AddListener\s*\(\s*(?:(?P<key>[\w.]+)\s*,\s*)?"
                   r"(?P<handler>[\w.]+)\s*\)|(?P<signal>[\w.]+)\s*\+=\s*(?P<func>[\w.]+)\s*;")
ACQUIRE = re.compile(r"(?:(?P<field>\w+)\s*=\s*)?(?P<expr>[\w.]+)\."
                     r"(?P<op>Schedule|LoadPrefabAsync|LoadAssetAsync|Sequence|DO\w+)\s*\(")
LOCK = re.compile(r"\b(?P<name>_?\w+)\s*=\s*(?P<value>true|request\w*)\s*;", re.I)
SEND = re.compile(r"\b(?:CreateAppRequest|RequestData|RequestClaim|RequestDraw|SendQuiet|Send)\s*\(")


def first(methods, pattern):
    for method in methods:
        match = re.search(pattern, method.code)
        if match:
            return method.at(match.start())
    return None


def pair(report, tag, label, site, cleanup, methods, pattern):
    """A release outside a reachable teardown path is evidence to check, not a pass."""
    release = first(cleanup, pattern)
    other = release or first(methods, pattern)
    if release:
        report.add("证据", tag, f"{label} 可追到清理调用，仍需核对执行条件", site, release)
    elif other:
        report.add("待核", tag, f"{label} 存在释放，但未从销毁路径追到", site, other)
    else:
        report.add("风险", tag, f"{label} 未找到同一对象的清理。关窗重开、切场景后核对存活数量", site)


def resources(method, cleanup, all_methods, report):
    """Pair named callbacks, timers, handles and Tween references within one owner."""
    for hit in re.finditer(r"([\w.]+)\.RunAction\s*\(", method.code):
        receiver = hit[1]
        release = first(cleanup, r"(?<![\w.])" + re.escape(receiver) + r"\.StopAllActions\s*\(")
        report.add("证据" if release else "待核", "动作宿主",
                   receiver + (" 具备停止调用，核对取消时的状态恢复" if release else
                               " 未追到同宿主停止调用，核对自然结束、对象销毁及迟到回调"),
                   method.at(hit.start()), *([release] if release else []))
    for hit in EVENT.finditer(method.code):
        if hit["signal"]:
            event = hit["signal"]
            if "." not in event and "On" not in event:
                continue
            handler = hit["func"]
            pattern = re.escape(event) + r"\s*-=\s*" + re.escape(handler) + r"\s*;"
        else:
            event = hit["obj"]
            handler = hit["handler"]
            key = re.escape(hit["key"]) + r"\s*,\s*" if hit["key"] else ""
            pattern = re.escape(event) + r"\.RemoveListener\s*\(\s*" + key + re.escape(handler) + r"\s*\)"
        if not hit["signal"] and re.search(re.escape(event) + r"\.RemoveAllListeners\s*\(\s*\)",
                                           method.code[:hit.start()]):
            report.add("待核", "监听重绑", event + " 绑定前有全量移除，核对其他监听和控件寿命", method.at(hit.start()))
            continue
        pair(report, "监听", event + " / " + handler, method.at(hit.start()), cleanup, all_methods,
             r"(?<![\w.])" + pattern)
    for hit in re.finditer(r"\.AddListener\s*\([^;]*?=>", method.code):
        report.add("待核", "匿名监听", "核对订阅对象寿命、重绑前清理及委托实例", method.at(hit.start()))
    for hit in re.finditer(r"([\w.]+)\s*\+=\s*(?:async\s+)?(?:delegate\b|(?:\([^;]*?\)|\w+)\s*=>)", method.code):
        report.add("待核", "匿名监听", hit[1] + " 需要保存同一委托实例并核实解绑", method.at(hit.start()))
    for hit in ACQUIRE.finditer(method.code):
        field, obj, op = hit["field"], hit["expr"], hit["op"]
        site = method.at(hit.start())
        if op == "Sequence" and obj.split(".")[-1] != "DOTween":
            report.add("待核", "动作序列", f"{obj} 的完成回调、取消和宿主销毁路径需另查", site)
            continue
        if not field:
            report.add("待核", op, "未识别持有字段，核对自动结束、链式绑定或所有权转移", site)
            continue
        var = r"(?<![\w.])(?:this\.)?" + re.escape(field)
        if op == "Schedule":
            pattern = re.escape(obj) + r"\.Unschedule\s*\(\s*(?:this\.)?" + re.escape(field) + r"\s*\)"
        elif op.startswith("Load"):
            pattern = var + r"\??\.Release\s*\("
        else:
            pattern = var + r"\??\.(?:Kill|Complete)\s*\(|DOTween\.Kill\s*\(\s*" + re.escape(field) + r"\s*\)"
        pair(report, op, field, site, cleanup, all_methods, pattern)


def requests(method, methods, data, report):
    """Expose lock and callback evidence without assuming success means all branches reset."""
    text = method.code
    acquired = []
    if SEND.search(text):
        for lock in LOCK.finditer(text):
            key = lock["name"]
            test = r"(?:this\.)?" + re.escape(key)
            predicate = test + (r"(?:\s*==\s*true)?" if lock["value"].lower() == "true" else r"\s*!=\s*null")
            if not re.search(r"\bif\s*\(\s*" + predicate + r"\s*\)\s*\{?\s*return\s*;", text[:lock.start()]):
                continue
            resets = re.compile(r"\b" + re.escape(key) + r"\s*=\s*(?:false|null)\s*;")
            acquired.append((lock.end(), resets))
            sites = [m.at(h.start()) for m in methods for h in resets.finditer(m.code)]
            report.add("待核" if sites else "风险", "请求锁",
                       f"{key} 找到 {len(sites)} 处复位。逐条检查失败、超时、关窗跳过回调和重试",
                       method.at(lock.start()), *sites[:4])
    for send in re.finditer(r"CreateAppRequest\s*\(\s*(?:GAppRequestType\.)?(\w+)", text):
        report.add("证据", "请求来源", send[1], method.at(send.start()))
        if send[1] == "drawActiveReward" and not any(pos < send.start() and not reset.search(text, pos, send.start())
                                                      for pos, reset in acquired):
            report.add("待核", "直发领奖防重", "发起前未识别本方法的在途锁，检查按钮、共享锁及服务端幂等",
                       method.at(send.start()))
    for hit in re.finditer(r"\.SetResponseCallback(Safe|Unsafe)\s*\(", text):
        stop = end_of(text, hit.end() - 1, "(", ")")
        callback = text[hit.end():stop]
        safe = hit[1] == "Safe"
        guarded = re.search(r"\bIsDestroyed\s*\(", callback)
        report.add("证据" if safe or guarded else "待核", "异步回包",
                   "Safe 需确认有效宿主。宿主销毁可能跳过解锁" if safe else
                   "Unsafe 存在销毁检查，核对覆盖分支" if guarded else
                   "Unsafe 核对数据与窗口所有权、迟到回包和销毁保护", method.at(hit.start()))
    for hit in re.finditer(r"(?<!\w)RequestDraw\s*\(", text):
        if method.name == "RequestDraw":
            continue
        stop = end_of(text, hit.end() - 1, "(", ")")
        callback = text[hit.end():stop]
        draw = dispatched(data, "RequestDraw") if data else []
        framework = first(draw, r"\bShowGiftBoxWin\s*\(")
        local = first([method], r"\bShowGiftBoxWin\s*\(") if "ShowGiftBoxWin" in callback else None
        if not local:
            for candidate in methods:
                if re.search(r"\b" + re.escape(candidate.name) + r"\b", callback):
                    local = first([candidate], r"\bShowGiftBoxWin\s*\(")
                    if local:
                        break
        if framework and local:
            report.add("风险", "重复弹奖", "数据层和回调均有展示，核对实际接收者、成功分支及同笔奖励",
                       method.at(hit.start()), framework, local)
        elif framework:
            report.add("证据", "框架弹奖", "所选数据层已有展示。核实接收者和回调，不重复弹奖",
                       method.at(hit.start()), framework)
        else:
            report.add("待核", "领奖", "未确认接收者或框架展示，检查成功条件及奖励唯一来源",
                       method.at(hit.start()))
    for hit in re.finditer(r"\bShowGiftBoxWin\s*\(", text):
        report.add("证据", "奖励展示位置", "核对服务端确认与实际展示次数", method.at(hit.start()))


def inspect_owner(project, name, report, data=None):
    """Review declared methods and lifecycle-reachable base methods with virtual dispatch."""
    chain = project.chain(name)
    report.add("证据", "继承链", " → ".join(item.name for item in chain), chain[0].block.at())
    cleanup = list(reachable(chain, ["OnDestroy", "OnDisable", "Dispose"], strict=True))
    methods = list(chain[0].methods)
    for method in reachable(chain, ["OnCreate", "Awake", "Start", "OnEnable", "OnRefresh"]):
        if method not in methods:
            methods.append(method)
    all_methods = [m for item in chain for m in item.methods]
    for method in methods:
        resources(method, cleanup, all_methods, report)
        requests(method, all_methods, data, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--configuration", choices=("Debug", "Release"), default="Debug")
    parser.add_argument("--owner", nargs="+", required=True, help="窗口、数据、入口或子视图短类名")
    parser.add_argument("--data", help="明确 RequestDraw 所属数据类型")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        project, report = Project(locate(args.root), args.configuration), Report()
        data = project.chain(args.data) if args.data else None
        for name in args.owner:
            inspect_owner(project, name, report, data)
        for note in sorted(set(project.notes)):
            report.add("边界", "分析范围", note)
        return report.emit(args.json)
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
