"""Verify native OpenSpec progress and scope handling without touching a live change."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import change_scope
import openspec_probe as probe


class OpenSpecIntegration(unittest.TestCase):
    """Exercise a complete change lifecycle in a temporary OpenSpec project."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.name = "verify-client-change"
        self.base = self.root / "openspec/changes" / self.name
        self.base.mkdir(parents=True)
        (self.root / "openspec/specs").mkdir()
        (self.base / ".openspec.yaml").write_text("schema: spec-driven\n", encoding="utf8")

    def test_document_scope_is_separate(self):
        self.assertEqual(change_scope.classify("openspec/changes/demo/tasks.md", "feature")[:2],
                         (change_scope.NO, change_scope.NO))
        self.assertEqual(change_scope.classify("Assets/ILR/Scripts/Registration.cs", "feature")[:2],
                         (change_scope.YES, change_scope.YES))
        self.assertEqual(change_scope.classify("openspec/changes/demo/setup.cs", "fix")[0], change_scope.CHECK)

    def test_project_and_change_selection(self):
        self.assertEqual(probe.locate(self.base), self.root)
        with patch.object(probe, "query", return_value={"changes": [{"name": self.name}]}) as cli:
            result, code = probe.inspect(self.root)
            self.assertEqual(code, 0)
            self.assertNotIn("apply", result)
            cli.assert_called_once_with(self.root, "list")
            for bad in ("../elsewhere", "archive", "unknown", "a&b"):
                with self.assertRaises(ValueError):
                    probe.inspect(self.root, bad)
            with self.assertRaises(ValueError):
                probe.inspect(self.root, validate=True)
            self.assertEqual(cli.call_count, 1)

    def test_reject_mismatched_progress_and_context(self):
        status = dict(changeName=self.name, schemaName="custom")
        apply = dict(status, changeDir=str(self.base), state="ready", tasks=[], contextFiles={},
                     progress=dict(complete=0, total=1, remaining=1))
        for item in (apply, dict(apply, changeName="other"),
                     dict(apply, contextFiles={"story": [str(self.root.parent / "outside.md")]})):
            with patch.object(probe, "query", side_effect=[status, item]), self.assertRaises(ValueError):
                probe.inspect(self.root, self.name)

    @unittest.skipUnless(shutil.which("openspec"), "OpenSpec CLI not installed")
    def test_native_blocked_ready_resume_and_done(self):
        """Exercise actual CLI responses, including non-contiguous completion and strict validation."""
        result, code = probe.inspect(self.root, self.name, True)
        self.assertEqual((code, result["apply"]["state"]), (1, "blocked"))
        self.assertFalse(result["validation"]["valid"])
        (self.base / "proposal.md").write_text("## Why\n\n保留进度\n\n## What Changes\n\n- 支持续做\n", encoding="utf8")
        (self.base / "design.md").write_text("## Context\n\n隔离测试\n", encoding="utf8")
        specs = self.base / "specs/window"
        specs.mkdir(parents=True)
        (specs / "spec.md").write_text(
            "## ADDED Requirements\n\n### Requirement: 保留任务状态\n"
            "客户端 SHALL 保留任务状态。\n\n#### Scenario: 重新打开\n"
            "- **WHEN** 用户重新打开\n- **THEN** 保留进度\n", encoding="utf8")
        tasks = self.base / "tasks.md"
        tasks.write_text("## 验收\n- [ ] 联调\n- [x] 核对范围\n- [ ] 回归\n", encoding="utf8")

        def contents():
            return {f: f.read_bytes() for f in self.base.rglob("*") if f.is_file()}

        before = contents()
        data, code = probe.inspect(self.root, self.name, True)
        self.assertEqual(code, 0, data.get("validation"))
        self.assertTrue(data["status"]["isComplete"])
        self.assertEqual(data["apply"]["state"], "ready")
        self.assertEqual(data["apply"]["progress"]["complete"], 1)
        self.assertEqual([t["done"] for t in data["apply"]["tasks"]], [False, True, False])
        self.assertEqual(data["clientReview"], "not_evaluated")
        self.assertEqual(before, contents())
        tasks.write_text("## 验收\n- [x] 联调\n- [x] 核对范围\n- [x] 回归\n", encoding="utf8")
        before = contents()
        done, code = probe.inspect(self.root, self.name)
        self.assertEqual((code, done["apply"]["state"]), (0, "all_done"))
        self.assertEqual(before, contents())
