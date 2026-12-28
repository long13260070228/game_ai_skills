"""Exercise incremental checks against a disposable Git repository."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import change_scope
import client_probe
import worktree


class ScopeTests(unittest.TestCase):
    """Authorization and design are two independent decisions."""

    def test_nested_shared_and_case_pairs(self):
        for name in ("UtilsCommon", "UtilsMath", "UtilsCamera"):
            path = f"Game/Scripts/Plugins/FishGame/Utils/{name}.cs"
            self.assertEqual(client_probe.role(path), "shared")
            self.assertEqual(change_scope.classify(path, "fix")[:2], ("未触发", "需要"))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(change_scope.align_plan({"sign.cs"}, {"Sign.cs"}), {"Sign.cs"})
            self.assertEqual(change_scope.align_plan({"sign.cs"}, {"Sign.cs", "sign.cs"}), {"sign.cs"})

    def test_routes(self):
        for path, intent, expected in [
                ("Game/Scripts/Data/Sign.cs", "fix", ("未触发", "未触发")),
                ("Game/Scripts/Data/Sign.cs", "feature", ("未触发", "需要")),
                ("Game/Scripts/Behaviour/Common/Stepper.cs", "fix", ("未触发", "需要")),
                ("Game/Scripts/Data/DataManager.cs", "fix", ("未触发", "待核实")),
                ("Game/Scripts/Data/DataManager.cs", "registration", ("未触发", "未触发")),
                ("Game/Scripts/Data/DataBase.cs", "fix", ("未触发", "需要")),
                ("Game/Scripts/Window/WindowQueue.cs", "fix", ("未触发", "需要")),
                ("Game/GameEx_Project.csproj", "fix", ("待核实", "待核实")),
                ("Assets/Scripts/GameLauncher.cs", "fix", ("需要", "未触发")),
                ("Assets/ILR/Scripts/ILRRegister.cs", "fix", ("需要", "需要")),
                ("Assets/Plugins/MotionFramework/Window.cs", "fix", ("需要", "需要")),
                ("Other.cs", "fix", ("待核实", "待核实"))]:
            with self.subTest(path=path, intent=intent):
                self.assertEqual(change_scope.classify(path, intent)[:2], expected)


class WorkspaceTests(unittest.TestCase):
    """Preserve pre-existing edits while tracking subsequent changes."""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.scripts = self.root / "Game/Scripts"
        self.scripts.mkdir(parents=True)
        self.main = self.scripts / "Main.cs"
        self.main.write_text("namespace G { public class Main {} }", encoding="utf8")
        self.project = self.root / client_probe.PROJECT
        self.project.write_text('<Project><ItemGroup><Compile Include="Scripts/Main.cs"/>'
                                '</ItemGroup></Project>', encoding="utf8")
        self.git("init", "-q")
        self.git("add", "Game")
        self.git("-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                 "-c", "commit.gpgSign=false", "commit", "-qm", "base")

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.root), *args], check=True, stdout=subprocess.PIPE)

    def invoke(self, module, *args):
        with patch.object(sys, "argv", ["test", "--root", str(self.root), *args]):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                result = module.main()
        return result, output.getvalue()

    def snapshot(self):
        rc, output = self.invoke(client_probe, "--snapshot")
        self.assertEqual(rc, 0)
        snap = Path(output.splitlines()[-1])
        self.addCleanup(snap.unlink)
        return snap

    def test_history_new_duplicate_and_removed(self):
        stale = self.scripts / "Old.cs"
        stale.write_bytes(self.main.read_bytes())
        snap = self.snapshot()
        rc, output = self.invoke(client_probe, "--compare", str(snap))
        self.assertEqual(rc, 0)
        self.assertIn("G.Main", output)
        stale.write_text("class Different {}", encoding="utf8")
        self.main.rename(self.scripts / "Changed.cs")
        rc, output = self.invoke(client_probe, "--compare", str(snap))
        self.assertEqual(rc, 1)
        self.assertIn("触及历史项", output)
        self.assertIn("新增显式编译差异 2", output)
        self.assertIn("已消失", output)
        rc, output = self.invoke(change_scope, "--intent", "fix", "--plan",
                                 "Game/Scripts/Old.cs", "--compare", str(snap))
        self.assertEqual(rc, 1)
        self.assertIn("计划外", output)

    def test_index_and_worktree_with_same_status(self):
        path = self.scripts / "有 空格.cs"
        path.write_bytes(b"1")
        self.git("add", "Game")
        path.write_bytes(b"2")
        snap = self.snapshot()
        path.write_bytes(b"3")
        self.git("add", "Game")
        path.write_bytes(b"2")
        now = worktree.capture(self.root)
        self.assertIn("归属待核", worktree.compare(snap, now)[1]["Game/Scripts/有 空格.cs"])
        now["head"] = "another"
        with self.assertRaises(ValueError):
            worktree.compare(snap, now)

    def test_case_and_duplicate_xml(self):
        snap = self.snapshot()
        self.project.write_text('<Project><Compile Include="Scripts/main.cs"/>'
                                '<Compile Include="Scripts/main.cs"/></Project>', encoding="utf8")
        rc, output = self.invoke(client_probe, "--compare", str(snap))
        self.assertEqual(rc, 1)
        self.assertIn("大小写不一致", output)
        self.assertIn("重复引用", output)

    def test_only_relevant_history_and_unsupported_exclude(self):
        (self.scripts / "Old.cs").write_text("class Old {}", encoding="utf8")
        snap = self.snapshot()
        xml = self.project.read_text()
        self.project.write_text(xml.replace("<Project>", "<Project><!-- changed -->"))
        rc, output = self.invoke(client_probe, "--compare", str(snap))
        self.assertIn("存量 未列入 Compile", output)
        self.assertNotIn("触及历史项", output)
        self.project.write_text(xml.replace(" Include=", ' Exclude="Scripts/Main.cs" Include='))
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            self.invoke(client_probe, "--compare", str(snap))
        self.assertEqual(error.exception.code, 2)

    def test_partial_and_nested_types(self):
        for file in ("A.cs", "B.cs"):
            (self.scripts / file).write_text("namespace X { partial class P { class Q {} } }",
                                             encoding="utf8")
        self.assertFalse(list(client_probe.duplicate_types(
            self.root, client_probe.sources(self.root), {})))
