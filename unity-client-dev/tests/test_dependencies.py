"""Exercise first-use checks with disposable Unity projects and isolated tool discovery."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dependency_check as deps
import dependency_install as setup
import ensure_project


class DependencyTests(unittest.TestCase):
    """Verify local discovery and preserve the existing project marker contract."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.codex = self.home / "自定义 Codex"
        self.root = self.home / "Unity"
        (self.root / "Assets").mkdir(parents=True)
        (self.root / "ProjectSettings").mkdir()
        (self.root / "ProjectSettings/ProjectVersion.txt").touch()
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.enterContext(patch.object(deps.os, "environ", {"CODEX_HOME": str(self.codex)}))
        self.which = self.enterContext(patch.object(deps.shutil, "which", return_value=None))
        self.run_cli = self.enterContext(patch.object(deps.subprocess, "run"))

    def invoke(self, *args):
        """Run the real entry point from a subdirectory without touching user configuration."""
        argv = ["ensure_project.py", "--root", str(self.root / "Assets"), *args]
        with patch.object(sys, "argv", argv), redirect_stdout(StringIO()) as output:
            code = ensure_project.main()
        return code, output.getvalue()

    def test_read_only_then_mark_and_recheck(self):
        marker = self.root / "AGENTS.md"
        code, report = self.invoke("--check")
        self.assertEqual(code, 1)
        self.assertFalse(marker.exists())
        self.assertFalse((self.root / "openspec").exists())
        self.assertFalse(self.codex.exists())
        for name in deps.SKILLS + deps.OPTIONAL + deps.TOOLS:
            self.assertIn(name, report)
        self.assertIn("PATH 未找到", report)
        self.assertEqual(self.invoke()[0], 0)
        original = marker.read_bytes()
        self.assertIn(ensure_project.ILR_RULE.encode(), original)
        code, report = self.invoke("--check")
        self.assertEqual(code, 0)
        self.assertIn("未找到 SKILL.md", report)
        self.assertEqual(self.invoke()[0], 0)
        self.assertEqual(marker.read_bytes(), original)
        self.run_cli.assert_not_called()

    def test_project_priority_custom_home_and_broken_entry(self):
        name = "openspec-explore"
        user = self.codex / "skills" / name / "SKILL.md"
        local = self.root / ".codex/skills" / name / "SKILL.md"
        user.parent.mkdir(parents=True)
        user.write_text(f"---\nname: '{name}'\n---\n", encoding="utf-8-sig")
        self.assertIn(str(self.codex / "skills"), self.invoke("--check")[1])
        local.parent.mkdir(parents=True)
        local.write_bytes(b"---\nname: other\n---\n")
        self.assertIn(str(local), self.invoke("--check")[1])
        local.write_bytes(user.read_bytes())
        report = self.invoke("--check")[1]
        self.assertIn(str(self.root / ".codex/skills"), report)
        self.assertNotIn(str(self.codex / "skills"), report)

    def test_openspec_version_and_project_are_independent(self):
        self.which.return_value = str(self.home / "openspec")
        self.run_cli.return_value = subprocess.CompletedProcess([], 0, "1.3.1\n")
        report = self.invoke("--check")[1]
        self.assertIn("1.3.1", report)
        self.assertIn("未找到 openspec 目录", report)
        self.assertEqual(self.run_cli.call_args.args[0][1:], ["--version"])
        self.assertEqual(self.run_cli.call_args.kwargs["env"]["OPENSPEC_TELEMETRY"], "0")
        (self.root / "openspec/changes").mkdir(parents=True)
        self.run_cli.side_effect = subprocess.TimeoutExpired("openspec", 8)
        report = self.invoke("--check")[1]
        self.assertIn("超时", report)
        self.assertIn("已找到 openspec/changes", report)
        self.assertIn("[MCP]", report)

    def test_no_project_command_execution(self):
        self.which.return_value = str(self.root / "openspec.cmd")
        self.assertIn("未执行", deps.openspec_status(self.root))
        self.run_cli.assert_not_called()

    @unittest.skipIf(deps.tomllib is None, "TOML reader unavailable")
    def test_parser_source_is_independent_of_the_skill(self):
        """Report the service repository even if the wrapper Skill is already present."""
        self.make_entry(self.codex / "skills", "unity-prefab-parser-mcp")
        url = "https://github.com/luckynee/unity-prefab-parser-mcp.git"
        _, report = self.invoke("--check")
        self.assertIn(url, report)
        self.assertFalse((self.codex / "config.toml").exists())
        self.run_cli.assert_not_called()
        config = self.codex / "config.toml"
        config.write_text("[mcp_servers.unity-prefab-parser]\nurl='https://example.invalid/mcp'\n",
                          encoding="utf-8")
        self.assertNotIn(url, self.invoke("--check")[1])
        self.run_cli.assert_not_called()

    @unittest.skipIf(deps.tomllib is None, "TOML reader unavailable")
    def test_parser_config_paths_and_overrides(self):
        config = self.home / "config.toml"
        override = self.root / "config.toml"
        entry = self.home / "入口.js"
        header = "[mcp_servers.unity-prefab-parser]\n"
        config.write_text(header + f"command='node'\nargs=['{entry}']\n", encoding="utf-8")
        self.assertIn("找不到启动程序", deps.mcp_status([config]))
        self.which.return_value = "node"
        self.assertIn("入口文件不存在", deps.mcp_status([config]))
        self.assertIn(deps.SERVER_REPO, deps.mcp_status([config]))
        entry.touch()
        self.assertIn("连接待会话确认", deps.mcp_status([config]))
        self.assertNotIn(deps.SERVER_REPO, deps.mcp_status([config]))
        override.write_text(header + "enabled=false\n", encoding="utf-8")
        self.assertIn("禁用", deps.mcp_status([config, override]))
        override.write_text(header + "disabled_tools=['parse_unity_file']\n", encoding="utf-8")
        self.assertIn("parse_unity_file", deps.mcp_status([config, override]))
        override.write_bytes(b"[broken\nsecret='sensitive'")
        status = deps.mcp_status([config, override])
        self.assertIn("无法解析", status)
        self.assertNotIn("sensitive", status)
        self.run_cli.assert_not_called()

    def test_no_toml_reader_keeps_marker_check_usable(self):
        with patch.object(deps, "tomllib", None):
            code, report = self.invoke("--check")
        self.assertEqual(code, 1)
        self.assertIn("配置未核实", report)

    @staticmethod
    def make_entry(directory, name):
        """Create an inert Skill for the offline installer fixtures."""
        entry = directory / name / "SKILL.md"
        entry.parent.mkdir(parents=True)
        entry.write_text(f"---\nname: {name}\ndescription: fixture\n---\n", encoding="utf-8")
        return entry

    def test_install_missing_until_complete_then_no_changes(self):
        """Simulate GitHub, npm and CLI generation without any network or user writes."""
        target = self.codex / "skills"
        installer = target / setup.INSTALLER
        installer.parent.mkdir(parents=True)
        installer.touch()
        tools = {name: str(self.home / name) for name in ("git", "npm")}
        self.which.side_effect = tools.get
        project_skill = self.make_entry(self.root / ".codex/skills", "openspec-explore")
        paths = []

        def simulate(command, cwd, env, **kwargs):
            self.assertNotIn(self.root, Path(cwd).resolve().parents)
            self.assertNotEqual(self.root, Path(cwd).resolve())
            result = ""
            if "--repo" in command:
                self.assertEqual(command[command.index("--repo") + 1], "touchatoms/game_ai_skills")
                self.assertEqual(command[command.index("--ref") + 1], "main")
                path = command[command.index("--path") + 1]
                paths.append(path)
                self.make_entry(Path(command[command.index("--dest") + 1]), Path(path).name)
            elif command[1] == "root":
                result = str(self.home / "global")
            elif command[1] == "install":
                self.assertIn("@fission-ai/openspec@1.3.1", command)
                tools["openspec"] = str(self.home / "openspec")
            elif command[1] == "init":
                self.assertEqual(Path(env["CODEX_HOME"]).parent, Path(cwd))
                for name in deps.OPENSPEC_SKILLS:
                    self.make_entry(Path(cwd) / ".codex/skills", name)
            else:
                self.assertEqual(command[1:], ["--version"])
                result = "1.3.1"
            return subprocess.CompletedProcess(command, 0, result, "")

        self.run_cli.side_effect = simulate
        self.invoke("--check")
        self.run_cli.assert_not_called()
        code, report = self.invoke("--install-missing")
        self.assertEqual(code, 0)
        self.assertIn("可执行 1.3.1", report)
        self.assertCountEqual(paths, ["game_ai_unity_resource_audit/unity-resource-audit",
                                      "ugui-static-performance", "unity-prefab-parser-mcp"])
        self.assertFalse((self.root / "openspec").exists())
        self.assertTrue(project_skill.exists())
        self.assertFalse((target / "openspec-explore").exists())
        self.assertTrue(all(deps.skill_entry(n, deps.skill_directories(self.root))[0] for n in deps.SKILLS))
        self.assertFalse(any((target / n).exists() for n in deps.OPTIONAL))
        self.run_cli.reset_mock()
        self.invoke("--install-missing")
        self.run_cli.assert_called_once()
        self.assertEqual(self.run_cli.call_args.args[0][1:], ["--version"])

    def test_partial_failure_and_local_entries_are_preserved(self):
        target = self.codex / "skills"
        installer = target / setup.INSTALLER
        installer.parent.mkdir(parents=True)
        installer.touch()
        broken = self.make_entry(target, "unity-prefab-parser-mcp")
        broken.write_bytes(b"local custom file")
        self.which.side_effect = {"git": str(self.home / "git")}.get

        def simulate(command, **kwargs):
            path = command[command.index("--path") + 1]
            if path == "game_ai_unity_resource_audit/unity-resource-audit":
                return subprocess.CompletedProcess(command, 1, "", "Error: Skill path not found: secret")
            self.assertEqual(path, "ugui-static-performance")
            self.make_entry(Path(command[-1]), path)
            return subprocess.CompletedProcess(command, 0, "", "")

        self.run_cli.side_effect = simulate
        _, report = self.invoke("--install-missing")
        self.assertIn("main 中找不到", report)
        self.assertNotIn("secret", report)
        self.assertIn("Node.js 和 npm", report)
        self.assertEqual(broken.read_bytes(), b"local custom file")
        self.assertFalse((target / "unity-resource-audit").exists())
        self.assertTrue((target / "ugui-static-performance/SKILL.md").exists())

    def test_do_not_overwrite_global_package_or_project_command(self):
        existing = self.home / "global/@fission-ai/openspec"
        existing.mkdir(parents=True)
        self.which.side_effect = {"npm": str(self.home / "npm")}.get
        self.run_cli.return_value = subprocess.CompletedProcess([], 0, str(self.home / "global"), "")
        with self.assertRaisesRegex(ValueError, "全局包已存在"):
            setup.install_openspec(self.root, self.codex / "skills", [])
        self.run_cli.assert_called_once()
        self.which.side_effect = {"openspec": str(self.root / "openspec.cmd")}.get
        with self.assertRaisesRegex(ValueError, "工程内"):
            setup.install_openspec(self.root, self.codex / "skills", ["openspec-propose"])
        self.run_cli.assert_called_once()

    def test_reject_unexpected_skill_name_before_copy(self):
        source = self.home / "source"
        entry = self.make_entry(source, "unity-resource-audit")
        entry.write_bytes(b"---\nname: other\n---\n")
        with self.assertRaises(ValueError):
            setup.install_entry("unity-resource-audit", source, self.codex / "skills")
        self.assertFalse(self.codex.exists())
