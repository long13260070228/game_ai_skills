"""Regression scenarios for cross-day ordering, callbacks and lifecycle ownership."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from activity_probe import inspect_activity
from csharp_scan import Project, Report
from lifecycle_probe import inspect_owner

FLOW = """
class DataManager {
 void Init(){ dataA = new DataA(); dataHashtable.Add(dataA.ResponseKey, dataA); }
 void StartNextDayCountDown(){
    status.LoadStatus();
    bus.SendMessage(GMessageEventIds.NextDay, msg);
 }
}
class DataActivityStatus {
 void LoadStatus(){ req.SetResponseCallbackUnsafe(OnLoadStatusFinished); }
 void OnLoadStatusFinished(){ if(ok) SetResponseDict(data); }
}
class SocketRequestApp {
 void OnResponseCallback(){ if(ok) manager.SetResponseDict(data); RaiseResponseCallback(data); }
}
class DataActivityBase {
 public virtual void RequestData(){
    if(_dataRequest != null) return;
    var req = net.CreateAppRequest(GAppRequestType.getSingleActive);
 }
 public virtual void RequestDraw(){ if(ok) UI.ShowGiftBoxWin(rewards); }
}
class DataA : DataActivityBase {
 const string ServerKey = "sample";
 public DataA(){ ResponseKey = ServerKey; }
}
class WindowActivityBase<T> {
 public virtual void OnDestroy(){ RemoveListeners(); }
 protected virtual void RemoveListeners(){ bus.RemoveListener(GMessageEventIds.NextDay, OnNextDay); }
 protected virtual void OnNextDay(){ GetActivityData().RequestData(); }
}
class Win : WindowActivityBase<DataA> {
 void OnCreate(){
    SetActivityData(DataManager.Instance.dataA);
    bus.AddListener(GMessageEventIds.NextDay, OnNextDay);
 }
 public override void OnDestroy(){ base.OnDestroy(); }
}
class Entry {
 void Start(){ bus.AddListener(GMessageEventIds.NextDay, OnNextDay); }
 void OnNextDay(){ Reload(); }
 void Reload(){ net.CreateAppRequest(GAppRequestType.getSingleActive, args); }
}
"""


class ReviewCases(unittest.TestCase):
    """Keep each source sample outside Unity and index only explicit Compile items."""

    def project(self, source):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        folder = root / "Game/Scripts"
        folder.mkdir(parents=True)
        (folder / "Main.cs").write_text(source, encoding="utf8")
        (folder / "Excluded.cs").write_text("class Win {}", encoding="utf8")
        (root / "Game/GameEx_Project.csproj").write_text(
            '<Project><ItemGroup><Compile Include="Scripts/Main.cs"/></ItemGroup></Project>', encoding="utf8")
        return Project(root)

    def activity(self, source=FLOW):
        report = Report()
        inspect_activity(self.project(source), "Win", ["Entry"], "DataA", [], report)
        return report.rows

    def owner(self, source, name="Case", data=None):
        report = Report()
        project = self.project(source)
        inspect_owner(project, name, report, project.chain(data) if data else None)
        return report.rows

    def test_concurrent_paths_and_base_cleanup(self):
        rows = self.activity()
        self.assertTrue(any(r["rule"] == "跨天重复详情" and len(r["evidence"]) == 2 for r in rows))
        self.assertTrue(any(r["rule"] == "数据归属" and '"sample"' in r["message"] for r in rows))
        self.assertTrue(any(r["rule"] == "写入顺序" and r["status"] == "证据" for r in rows))
        matched = [r for r in rows if r["rule"] == "监听" and r["status"] == "证据"]
        self.assertEqual(len(matched), 1)
        self.assertIn("WindowActivityBase.RemoveListeners", matched[0]["evidence"][1])
        self.assertTrue(any(r["rule"] == "监听" and r["status"] == "风险"
                            and "Entry.Start" in r["evidence"][0] for r in rows))

    def test_unused_base_and_reverse_order(self):
        source = FLOW.replace("base.OnDestroy();", "").replace(
            "if(ok) manager.SetResponseDict(data); RaiseResponseCallback(data);",
            "RaiseResponseCallback(data); manager.SetResponseDict(data);")
        rows = self.activity(source)
        self.assertFalse(any(r["rule"] in ("监听", "写入顺序") and r["status"] == "证据" for r in rows))

    def test_only_reachable_cleanup(self):
        for code in ("void OnDestroy(){\n#if false\nbus.RemoveListener(day, Refresh);\n#endif\n}",
                     "void OnDestroy(){Clean();} void Clean(){} void Clean(int n){bus.RemoveListener(day,Refresh);}",
                     "void OnDestroy(int n){bus.RemoveListener(day,Refresh);}"):
            rows = self.owner("class Case { void Start(){bus.AddListener(day,Refresh);} " + code + "}")
            self.assertTrue(any(r["rule"] == "监听" and r["status"] != "证据" for r in rows))

    def test_anonymous_event_and_unrelated_flags(self):
        rows = self.owner("""class Case {
          void Start(){ bus.Day += () => Refresh(); }
          void SendDaily(){ if(!seen) seen=true; net.CreateAppRequest(GAppRequestType.drawActiveReward); }
          void SendTotal(){ if(busy)return; busy=true; busy=false; net.CreateAppRequest(GAppRequestType.drawActiveReward); }
        }""")
        self.assertIn("匿名监听", {r["rule"] for r in rows})
        self.assertEqual(sum(r["rule"] == "直发领奖防重" for r in rows), 2)

    def test_override_and_unsubscribed_handler(self):
        source = FLOW.replace("class DataA : DataActivityBase {",
                              "class DataA : DataActivityBase { public override void RequestData(){}")
        source = source.replace("void Start(){ bus.AddListener", "void Unused(){ bus.AddListener")
        rows = self.activity(source)
        self.assertFalse(any(r["rule"] == "跨天重复详情" for r in rows))
        self.assertTrue(any(r["rule"] == "详情防重" and r["status"] == "待核" for r in rows))

    def test_framework_awards_and_callback(self):
        source = FLOW + """class Case {
        void Claim(){ data.RequestDraw(null, Success); }
        void Success(){ /* UI.ShowGiftBoxWin(); */ Log("UI.ShowGiftBoxWin()"); }
        }"""
        rows = self.owner(source, data="DataA")
        self.assertTrue(any(r["rule"] == "框架弹奖" for r in rows))
        self.assertFalse(any(r["rule"] == "重复弹奖" for r in rows))
        rows = self.owner(source.replace("/* UI.ShowGiftBoxWin(); */", "UI.ShowGiftBoxWin();"), data="DataA")
        self.assertTrue(any(r["rule"] == "重复弹奖" and r["status"] == "风险" for r in rows))

    def test_missing_unlock_and_safe_callback(self):
        source = """class Case {
        void SendClaim(){
          if (_busy) return;
          _busy = true;
          req.SetResponseCallbackSafe(Go, response => { Refresh(); });
          req.Send();
        }
        }"""
        rows = self.owner(source)
        self.assertTrue(any(r["rule"] == "请求锁" and r["status"] == "风险" for r in rows))
        rows = self.owner(source.replace("Refresh();", "_busy = false;"), "Case")
        self.assertTrue(any(r["rule"] == "请求锁" and r["status"] == "待核" for r in rows))

    def test_timer_event_tween_and_handle(self):
        source = """class Case {
        void Start(){
          data.OnUpdate += Refresh;
          _tick = Main.TimerMgr.Schedule(Refresh, 0, 1f);
          _anim = transform.DOMove(end, 1f);
          _handle = UtilsRes.LoadPrefabAsync(path, root);
        }
        void OnDestroy(){ ReleaseAll(); }
        void ReleaseAll(){
          data.OnUpdate -= Refresh;
          Main.TimerMgr.Unschedule(_tick);
          _anim?.Kill();
          _handle.Release();
        }
        }"""
        matched = {r["rule"] for r in self.owner(source) if r["status"] == "证据"}
        self.assertTrue({"监听", "Schedule", "DOMove", "LoadPrefabAsync"} <= matched)
        broken = source.replace("-= Refresh", "-= Other").replace("Unschedule(_tick)", "Unschedule(other)")
        risks = {r["rule"] for r in self.owner(broken) if r["status"] == "风险"}
        self.assertEqual(risks, {"监听", "Schedule"})

    def test_each_claim_and_action_owner_is_independent(self):
        rows = self.owner("""class Case {
          void Daily(){
            if(_busy) return;
            _busy = true;
            net.CreateAppRequest(GAppRequestType.drawActiveReward);
          }
          void Total(){ net.CreateAppRequest(GAppRequestType.drawActiveReward); }
          void Play(){
            parent.RunAction(GAction.CallFunc(() => { child.RunAction(anim); }));
          }
          void Dispose(){ parent.StopAllActions(); }
        }""")
        direct = [r for r in rows if r["rule"] == "直发领奖防重"]
        self.assertEqual(len(direct), 1)
        self.assertIn("Case.Total", direct[0]["evidence"][0])
        actions = [r for r in rows if r["rule"] == "动作宿主"]
        self.assertEqual([r["status"] for r in actions], ["证据", "待核"])
