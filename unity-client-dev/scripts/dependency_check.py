"""Inspect local Unity skill dependencies without installing, initializing or scanning assets."""
import os
from pathlib import Path
import re
import shutil
import subprocess

try:
    import tomllib
except ImportError:  # Keep project marking usable on Python < 3.11.
    tomllib = None


OPENSPEC_SKILLS = ("openspec-explore", "openspec-propose", "openspec-apply-change",
                   "openspec-archive-change")
UNITY_PATHS = {
    "unity-resource-audit": "game_ai_unity_resource_audit/unity-resource-audit",
    "ugui-static-performance": "ugui-static-performance",
    "unity-prefab-parser-mcp": "unity-prefab-parser-mcp",
}
SKILLS = OPENSPEC_SKILLS + tuple(UNITY_PATHS)
OPTIONAL = ("openspec-continue-change", "openspec-sync-specs")
SERVER = "unity-prefab-parser"
SERVER_REPO = "https://github.com/luckynee/unity-prefab-parser-mcp.git"
TOOLS = ("init_unity_project", "browse_unity_project", "list_unity_assets", "parse_unity_file")


def codex_home():
    """Resolve the current user's Codex settings and installation root."""
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()


def skill_directories(root):
    """Use the same search order for reporting and installation."""
    return (root / ".codex/skills", root / ".agents/skills",
            codex_home() / "skills", Path.home() / ".agents/skills")


def skill_entry(name, directories):
    """Prefer a project entry and distinguish a broken SKILL.md from an absent one."""
    for directory in directories:
        path = directory / name / "SKILL.md"
        try:
            text = path.read_text(encoding="utf-8-sig")
        except FileNotFoundError:
            continue
        except (OSError, UnicodeError):
            return False, f"无法读取 {path}"
        parts = re.split(r"^---[ \t]*$", text, maxsplit=2, flags=re.M)
        if len(parts) != 3 or parts[0].strip() or not re.search(
                rf"""^name:[ \t]*(['"]?){re.escape(name)}\1[ \t]*$""", parts[1], re.M):
            return False, f"入口元数据待核对 {path}"
        return True, f"已找到 {directory}"
    return False, "未找到 SKILL.md"


def openspec_status(root):
    """Run only a version query from outside the selected project, with telemetry disabled."""
    cli = shutil.which("openspec")
    if not cli:
        return "PATH 未找到 openspec，请检查安装与 PATH"
    try:
        executable = Path(cli).resolve()
        if executable == root or root in executable.parents:
            return "工程内的命令未执行，请确认可信 CLI"
        run = subprocess.run([str(executable), "--version"], cwd=executable.parent,
                             env=dict(os.environ, OPENSPEC_TELEMETRY="0"), timeout=8,
                             capture_output=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return "已找到命令，版本查询超时"
    except (OSError, RuntimeError):
        return "已找到命令，启动失败"
    version = re.search(r"\b\d+\.\d+\.\d+(?:[-+][\w.-]+)?", run.stdout)
    if run.returncode or not version:
        return "已找到命令，版本未确认"
    return f"可执行 {version.group()} ({cli})"


def mcp_status(configs):
    """Inspect only parser settings. Never start configured commands or print credentials."""
    if tomllib is None:
        return "配置未核实，请用 Python 3.11+ 或核对会话工具"
    server = {}
    for path in configs:
        try:
            config = tomllib.loads(path.read_text(encoding="utf-8-sig"))
            server.update(config.get("mcp_servers", {}).get(SERVER, {}))
        except FileNotFoundError:
            continue
        except (OSError, ValueError, TypeError, AttributeError):
            return f"配置无法解析，请核对 {path}"
    if not server:
        return f"配置文件未找到该服务，请核对会话工具。服务源码 {SERVER_REPO}"
    if server.get("enabled") is False:
        return "配置已禁用"
    allowed = server.get("enabled_tools", TOOLS)
    disabled = server.get("disabled_tools", [])
    if not isinstance(allowed, (list, tuple)) or not isinstance(disabled, list):
        return "工具列表配置异常"
    excluded = [tool for tool in TOOLS if tool not in allowed or tool in disabled]
    if excluded:
        return "配置限制接口 " + ", ".join(excluded)
    if server.get("url"):
        return "已配置远程服务，连接待会话确认"
    command = server.get("command")
    if not isinstance(command, str) or not command:
        return "未指定启动命令"
    if not shutil.which(command):
        return "找不到启动程序，请核对 command 和 PATH"
    if Path(command).stem.lower() == "node":
        args = server.get("args", [])
        if not isinstance(args, list) or not args or not isinstance(args[0], str):
            return "Node 入口参数缺失"
        entry = Path(args[0])
        if not entry.is_absolute():
            return "已配置，需核对 Node 入口及启动目录"
        if not entry.is_file():
            return f"Node 服务入口文件不存在，请核对 args 和 dist/index.js 构建结果。服务源码 {SERVER_REPO}"
        return "已找到 Node 和服务入口，连接待会话确认"
    return "已找到启动程序，连接待会话确认"


def report(root):
    """Report independent checks even for projects already marked on a different machine."""
    directories = skill_directories(root)
    for name in SKILLS + OPTIONAL:
        group = "可选 Skill" if name in OPTIONAL else "Skill"
        print(f"[{group}] {name}  {skill_entry(name, directories)[1]}")
    print("[OpenSpec CLI]", openspec_status(root))
    project = root / "openspec"
    if (project / "changes").is_dir():
        print("[OpenSpec 工程] 已找到 openspec/changes")
    elif project.is_dir():
        print("[OpenSpec 工程] 已有 openspec，未找到 changes，需核对项目结构")
    else:
        print("[OpenSpec 工程] 未找到 openspec 目录")
    configs = (codex_home() / "config.toml", root / ".codex/config.toml")
    print(f"[MCP] {SERVER}  {mcp_status(configs)}")
    print("[会话核对] " + ", ".join(TOOLS))
