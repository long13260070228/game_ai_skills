"""Serialized hierarchy tests with temporary MCP cache, GUIDs and overrides."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from csharp_scan import Project, Report
from prefab_tree import Assets
from ui_probe import inspect_ui, expand_check


def node(uid, name, parent):
    return f"""--- !u!1 &{uid}
GameObject:
  m_Name: {name}
--- !u!224 &{uid + 1}
RectTransform:
  m_GameObject: {{fileID: {uid}}}
  m_Father: {{fileID: {parent}}}
"""


class PrefabCases(unittest.TestCase):
    """Exercise the same load-location and node contract code as the CLI."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.assets = self.root / "Assets"
        self.assets.mkdir()
        self.prefab = self.assets / "Test.prefab"
        self.base = node(1, "Test", 0) + node(4, "Panel", 2) + node(7, "Exit", 5)
        self.prefab.write_text(self.base, encoding="utf8")
        scripts = self.root / "Game/Scripts"
        scripts.mkdir(parents=True)
        (scripts.parent / "GameEx_Project.csproj").write_text(
            '<Project><Compile Include="Scripts/Main.cs"/></Project>', encoding="utf8")
        (scripts / "Main.cs").write_text("""class UI {
        void Open(){ UtilsWindow.OpenWindow(typeof(Win), "Assets/Test.prefab"); }
        }
        class Win {
        void OnCreate(){
           var group = Go.transform.Find("Panel");
           group.Find("Exit").GetComponent<RectTransform>();
           UtilsUI.BindBtn(Go.transform.Find("Panel/Exit"), Exit);
           Go.transform.Find("Row" + i);
           // Go.transform.Find("NotReal");
        }
        }""", encoding="utf8")
        self.project = Project(self.root)

    def tree(self):
        return Assets(self.root).tree(self.prefab)

    def test_parent_type_and_duplicate(self):
        tree = self.tree()
        self.assertEqual(tree.check("Exit", "")[0], "不符")
        self.assertEqual(tree.check("Panel/Exit", "Transform")[0], "匹配")
        self.assertEqual(tree.check("Panel/Exit", "Button")[0], "不符")
        self.prefab.write_text(self.base + node(10, "Exit", 5), encoding="utf8")
        self.assertEqual(self.tree().check("Panel/Exit", "")[0], "待核")

    def test_explicit_range(self):
        self.assertEqual(list(expand_check("Row{0..1}/Icon::Image")), ["Row0/Icon::Image", "Row1/Icon::Image"])
        with self.assertRaises(ValueError):
            list(expand_check("Row{3..1}"))

    def test_code_and_load_location(self):
        report = Report()
        inspect_ui(self.project, "Win", None, [], report)
        rows = report.rows
        self.assertTrue(any("UI.Open" in r["evidence"][0] for r in rows))
        self.assertTrue(any(r["status"] == "不符" and "Button" in r["message"] for r in rows))
        self.assertTrue(any(r["status"] == "匹配" and "RectTransform" in r["message"] for r in rows))
        self.assertEqual(sum(r["rule"] == "动态路径" for r in rows), 1)
        self.assertFalse(any("NotReal" in r["message"] for r in rows))

    def test_child_view_and_require(self):
        (self.root / "Game/Scripts/Main.cs").write_text("""class Popup {
          void OnCreate(){ view = new ChildView(Go); }
        }
        class ChildView {
          ChildView(GameObject root){
            _panel = Require(root.transform, "Panel");
            _item = Require(_panel, "Exit").GetComponent<RectTransform>();
            _panel.Find("Missing");
          }
          Transform Require(Transform root, string path){ return root.Find(path); }
        }""", encoding="utf8")
        project = Project(self.root)
        report = Report()
        inspect_ui(project, "Popup", "Assets/Test.prefab", [], report)
        self.assertTrue(any(r["rule"] == "子视图" for r in report.rows))
        inspect_ui(project, "ChildView", "Assets/Test.prefab", [], report,
                   {"root.transform": ".", "_panel": "Panel"})
        self.assertTrue(any(r["status"] == "匹配" and "Panel/Exit" in r["message"] for r in report.rows))
        self.assertTrue(any(r["status"] == "不符" and "Panel/Missing" in r["message"] for r in report.rows))

    def test_alias_and_external_open_site(self):
        path = self.root / "Game/Scripts/Main.cs"
        prefix = """class Entry {void Open(){UtilsWindow.OpenWindow(typeof(Win), "Assets/Test.prefab");}}
        class Win {void Start(){var quit=Go.transform.Find("Panel/Exit"); """
        for body, status, rule in (
            ("quit.GetComponent<Button>();", "不符", "节点"),
            ("UtilsUI.BindBtn(quit, Close);", "不符", "节点"),
            ("quit.GetComponent<Button>(); quit.gameObject.AddComponent<Button>();", "待核", "运行时组件"),
            ("quit=other; quit.GetComponent<Button>();", "待核", "变量重赋值")):
            path.write_text(prefix + body + "}}", encoding="utf8")
            report = Report()
            inspect_ui(Project(self.root), "Win", None, [], report)
            self.assertTrue(any(r["status"] == status and r["rule"] == rule for r in report.rows))

    def test_missing_and_unknown_component(self):
        report = Report()
        inspect_ui(self.project, "Win", "Assets/Missing.prefab", [], report)
        self.assertTrue(any(r["rule"] == "缺资源" and r["status"] == "待核" for r in report.rows))
        self.prefab.write_text(self.base + """--- !u!114 &19
MonoBehaviour:
  m_GameObject: {fileID: 7}
  m_Script: {fileID: 11500000, guid: 00000000000000000000000000000000}
""", encoding="utf8")
        self.assertEqual(self.tree().check("Panel/Exit", "Button")[0], "待核")

    def nested(self):
        a, b = "1" * 32, "2" * 32
        for file, key in (("Nested.prefab", a), ("ILRBehaviour.cs", b)):
            (self.assets / (file + ".meta")).write_text("guid: " + key, encoding="utf8")
        (self.assets / "ILRBehaviour.cs").touch()
        (self.assets / "Nested.prefab").write_text(node(10, "Stock", 0) + f"""--- !u!114 &12
MonoBehaviour:
  m_GameObject: {{fileID: 10}}
  m_Script: {{fileID: 11500000, guid: {b}}}
  ClassName: Original
""", encoding="utf8")
        cache = {"projectPath": str(self.root), "assets": {
            a: {"path": "Nested.prefab", "type": "Prefab"},
            b: {"path": "ILRBehaviour.cs", "type": "MonoScript"}}}
        (self.root / ".unity-mcp-cache.json").write_text(json.dumps(cache), encoding="utf8")
        text = self.base + f"""--- !u!1001 &30
PrefabInstance:
  m_Modification:
    m_TransformParent: {{fileID: 5}}
    m_Modifications:
    - target: {{fileID: 10, guid: {a}}}
      propertyPath: m_Name
      value: Changed
    - target: {{fileID: 12, guid: {a}}}
      propertyPath: ClassName
      value: GameEx.Custom
    m_RemovedComponents: []
  m_SourcePrefab: {{fileID: 100100000, guid: {a}}}
--- !u!224 &40 stripped
RectTransform:
  m_CorrespondingSourceObject: {{fileID: 11, guid: {a}}}
  m_PrefabInstance: {{fileID: 30}}
""" + node(50, "Extra", 40)
        self.prefab.write_text(text, encoding="utf8")

    def test_nested_name_script_and_added_node(self):
        self.nested()
        tree = self.tree()
        self.assertEqual(tree.check("Panel/Changed", "ILR=Custom")[0], "匹配")
        self.assertEqual(tree.check("Panel/Changed", "ILR=Original")[0], "不符")
        self.assertEqual(tree.check("Panel/Changed/Extra", "")[0], "匹配")
        self.assertEqual(tree.check("Panel/Stock", "")[0], "不符")

    def test_stale_guid_is_not_a_match(self):
        self.nested()
        (self.assets / "Nested.prefab.meta").write_text("guid: " + "3" * 32, encoding="utf8")
        report = Report()
        inspect_ui(self.project, None, "Assets/Test.prefab", ["Panel/Changed"], report)
        self.assertTrue(any(r["status"] == "待核" for r in report.rows))
        self.assertFalse(any(r["status"] == "匹配" for r in report.rows))
