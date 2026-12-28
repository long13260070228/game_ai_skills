"""Exercise Roslyn with a disposable compile list and compare two independent snapshots."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from architecture_probe import attention, read_baseline, report_for
from semantic_index import analyze
from build_verify import COMMON, C_SHARP, NS, find_msbuild


class ArchitectureTests(unittest.TestCase):
    """Use real symbols, overloaded methods, a method group and a new two-type cycle."""

    @classmethod
    def setUpClass(cls):
        try:
            binary = find_msbuild(None).parent / "Roslyn/csi.exe"
        except ValueError as exc:
            raise unittest.SkipTest(str(exc))
        if not binary.is_file():
            raise unittest.SkipTest("Visual Studio Roslyn host unavailable")
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name).resolve()
        code = cls.root / "Game/Scripts"
        (code / "Utils").mkdir(parents=True)
        (code / "Window/Windows").mkdir(parents=True)
        (cls.root / "Game/GameEx_Project.csproj").write_text(f"""<Project xmlns="{NS}">
          <Import Project="{COMMON}"/>
          <PropertyGroup><TargetFrameworkVersion>v4.7.1</TargetFrameworkVersion>
          <AssemblyName>GameEx_Project</AssemblyName><OutputType>Library</OutputType></PropertyGroup>
          <PropertyGroup Condition="'$(Configuration)|$(Platform)'=='Debug|AnyCPU'">
          <DefineConstants>DEBUG;UNITY_EDITOR</DefineConstants></PropertyGroup>
          <ItemGroup><Compile Include="Scripts/Main.cs"/>
          <Compile Include="Scripts/Utils/Shared.cs"/>
          <Compile Include="Scripts/Window/Windows/Panel.cs"/>
          <Reference Include="System"/><Reference Include="System.Core"/></ItemGroup>
          <Import Project="{C_SHARP}"/></Project>""", encoding="utf8")
        (code / "Excluded.cs").write_text("class Shared { public static void Wrong(){} }", encoding="utf8")
        (code / "Main.cs").write_text("""class Other { public static void Bind(int a) {} }
        class Main {
            void Run() { Other.Bind(1); /* Shared.Bind(2); */ }
        }""", encoding="utf8")
        shared = code / "Utils/Shared.cs"
        panel = code / "Window/Windows/Panel.cs"
        original = """namespace Sample {
        /// <summary>Shared UI helpers.</summary>
        public class Shared {
            public Shared(int value) {}
            public int SerializedValue;
            public static void Bind(int id, bool sound = true){ Bind("text"); }
            public static void Bind(string key){ RemoveAllListeners(); }
            private static void RemoveAllListeners(){}
            public static void Old(){}
            public static void Later(){ System.Action ready = () => Bind("later"); }
            public void Update(){ Refresh(); }
            private void Refresh(){ var bad = new object(); }
            private void Elsewhere(){ var slow = new object(); }
            #if !UNITY_EDITOR
            public void OnlyRelease(){}
            #endif
        }}"""
        shared.write_text(original, encoding="utf8")
        callsite = """namespace Sample {
            public class Panel {
                public static void Use(){
                    Shared.Bind(1);
                    var instance = new Shared(3);
                    System.Action<string> select = Shared.Bind;
                    Shared.Old();
                }
            }
        }"""
        panel.write_text(callsite, encoding="utf8")
        cls.args = SimpleNamespace(owner=["Shared"], member=[], shared=[], design=None, quality=True)
        cls.before = analyze(cls.root, cls.args.owner, "Debug", binary)
        cls.discovered = analyze(cls.root, [], "Debug", binary, ["Bind"])
        shared.write_text(original.replace("sound = true", "sound = false")
                          .replace("public static void Old(){}", "public static void Added(){ Panel.Use(); }")
                          .replace("SerializedValue", "RenamedValue"), encoding="utf8")
        panel.write_text(callsite.replace("Shared.Old();", "Shared.Added();")
                         .replace("var instance = new Shared(3);", ""), encoding="utf8")
        cls.after = analyze(cls.root, cls.args.owner, "Debug", binary)
        cls.report = report_for(cls.after, cls.before, cls.args)

    def test_real_overload_and_method_group(self):
        self.assertEqual({t["owner"] for t in self.discovered["types"]}, {"Sample.Shared", "Other"})
        self.assertEqual(self.before["errorCount"], 0, self.before["errors"])
        self.assertEqual(self.after["errorCount"], 0, self.after["errors"])
        rows = {r["id"]: r for r in self.report["api"]}
        integer = rows["Sample.Shared.Bind(int, bool)"]
        self.assertEqual(integer["change"], "声明变化")
        self.assertIn("sound = false", integer["declaration"]["signature"])
        self.assertEqual(len(integer["callers"]), 1)
        self.assertTrue(any(e["action"] == "Shared.RemoveAllListeners" for e in integer["effects"]))
        self.assertEqual({c["kind"] for c in rows["Sample.Shared.Bind(string)"]["callers"]}, {"call", "reference"})
        self.assertFalse(any("Wrong" in k or "OnlyRelease" in k for k in rows))

    def test_scope_by_path(self):
        result = analyze(self.root, [], "Debug", paths=["Game/Scripts/Utils/Shared.cs"])
        self.assertEqual({v["owner"] for v in result["types"]}, {"Sample.Shared"})
        self.assertTrue(any(c["target"] == "Sample.Shared.Added()" for c in result["calls"]))

    def test_property_event_and_constant_contracts(self):
        shared = self.root / "Game/Scripts/Utils/Shared.cs"
        panel = self.root / "Game/Scripts/Window/Windows/Panel.cs"
        for path in (shared, panel):
            self.addCleanup(path.write_bytes, path.read_bytes())
        args = SimpleNamespace(owner=["Shared", "Panel"], member=[], shared=[], design=None, quality=True)
        def sample(names, caller):
            shared.write_text("""namespace Sample {public class Shared {
             public static object Price => new object();
             public static event System.Action Changed;
             public const int Max = 5;
             public static object Make(){return new object();}
            }}""".replace("Price", names[0]).replace("Changed", names[1]).replace("Max", names[2]))
            panel.write_text("""namespace Sample {class Panel {
             public object Holder => Shared.Make();
             void Update(){ var a=Shared.Price; var b=Shared.Make(); }
            }}""".replace("Price", names[0]).replace("Holder", caller))
            return analyze(self.root, args.owner, "Debug")
        before = sample(("Price","Changed","Max"), "A")
        after = sample(("Cost","Updated","Cap"), "B")
        result = report_for(after, before, args)
        self.assertEqual(result["errorCount"], 0)
        removed = {r["declaration"]["name"] for r in result["api"] if r["change"] == "已移除"}
        self.assertTrue({"Price", "Changed", "Max", "A"} <= removed)
        make = next(r for r in result["api"] if r["declaration"]["name"] == "Make")
        self.assertTrue(any("Panel.A.get" in r["method"] for r in make["missingCallers"]))
        self.assertTrue(any("Panel.B.get" in r["method"] for r in make["addedCallers"]))
        high = result["quality"]["高频与循环候选"]
        self.assertTrue(any("Cost.get" in row["method"] for row in high))
        self.assertTrue(any("Make()" in row["method"] for row in high))

    def test_previous_caller_preserved(self):
        old = next(r for r in self.report["api"] if r["id"].endswith(".Old()"))
        self.assertEqual(old["change"], "已移除")
        self.assertEqual(old["missingCallers"][0]["owner"], "Sample.Panel")
        constructor = next(r for r in self.report["api"] if r["id"].endswith(".Shared(int)"))
        self.assertEqual(len(constructor["missingCallers"]), 1)
        later = next(r for r in self.report["api"] if r["id"].endswith(".Later()"))
        self.assertTrue(any(e["action"] == "Shared.RemoveAllListeners" and e["deferred"]
                            for e in later["effects"]))

    def test_cleanup_same_arity_overloads(self):
        from csharp_scan import Project, reachable
        path = self.root / "Game/Scripts/Main.cs"
        self.addCleanup(path.write_bytes, path.read_bytes())
        path.write_text("""namespace Sample {
            // 非 BMP 字符 \U0001f4cc
            class Cleanup {
                void OnDestroy(){ Clean(1); }
                void Clean(string s){ Wrong(); }
                void Clean(int i){ Right(); }
                void Wrong(){}
                void Right(){}
            }
        }""", encoding="utf8")
        chain = Project(self.root).chain("Cleanup")
        reached = [m.name for m in reachable(chain, ["OnDestroy"], strict=True)]
        self.assertEqual(reached, ["OnDestroy", "Clean", "Right"])

    def test_dependency_and_cycle(self):
        edge = next(r for r in self.report["dependencies"] if r["dest"] == "Sample.Panel")
        self.assertTrue(edge["reverse"] and edge["added"] and edge["newCycle"])
        self.assertEqual(edge["cycle"], ["Sample.Shared", "Sample.Panel", "Sample.Shared"])
        self.assertTrue(attention(self.report))
        baseline = report_for(self.after, self.after, self.args)
        self.assertFalse(attention(baseline))

    def test_declared_design_and_scope(self):
        design = self.root / "edges.json"
        design.write_text('{"Sample.Shared":[]}', encoding="utf8")
        args = SimpleNamespace(**{**vars(self.args), "design": design})
        result = report_for(self.after, self.after, args)
        self.assertTrue(any(r["outsideDesign"] for r in result["dependencies"]))
        self.assertTrue(attention(result))
        design.write_text('{"Sample.Other":[]}', encoding="utf8")
        with self.assertRaises(ValueError):
            report_for(self.after, {}, args)

    def test_separate_categories(self):
        groups = self.report["quality"]
        self.assertTrue(any("Refresh" in row["method"] for row in groups["高频与循环候选"]))
        self.assertTrue(any("Elsewhere" in row["method"] for row in groups["其他性能线索"]))
        self.assertTrue(any("SerializedValue" == row["detail"] and "消失" in row["context"]
                            for row in groups["序列化与改名待核"]))
        self.assertTrue(groups["关键方法说明"])
        self.assertFalse(groups["类说明"])

    def test_baseline_configuration(self):
        path = self.root / "base.json"
        path.write_text(json.dumps({"scope": {"configuration": "Debug"}, "index": self.before}), encoding="utf8")
        with self.assertRaises(ValueError):
            read_baseline(path, {"configuration": "Release"})
