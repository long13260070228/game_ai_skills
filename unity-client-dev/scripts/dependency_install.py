"""Install missing first-use dependencies, keeping the Unity project out of setup commands."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

import dependency_check as check

REPO = "touchatoms/game_ai_skills"
PACKAGE = "@fission-ai/openspec@1.3.1"
INSTALLER = Path(".system/skill-installer/scripts/install-skill-from-github.py")


def run(command, work, **settings):
    """Use a bounded, noninteractive process. Never echo credentials from command output."""
    env = dict(os.environ, CI="true", OPENSPEC_TELEMETRY="0", GIT_TERMINAL_PROMPT="0",
               GCM_INTERACTIVE="never", **settings)
    try:
        result = subprocess.run(command, cwd=work, env=env, timeout=120, stdin=subprocess.DEVNULL,
                                capture_output=True, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired as error:
        raise ValueError("执行超时") from error
    if result.returncode:
        if "Skill path not found" in result.stderr or "SKILL.md not found" in result.stderr:
            raise ValueError("main 中找不到对应的 Skill 目录或 SKILL.md")
        raise ValueError(f"命令退出码 {result.returncode}，请核对工具、网络及权限")
    return result.stdout.strip()


def outside_project(executable, root):
    """Reject a command shadowed by the project being opened."""
    path = Path(executable).resolve()
    if root == path or root in path.parents:
        raise ValueError("跳过工程内的命令或安装目录")
    return str(path)


def install_entry(name, source, target):
    """Stage a complete named skill on the destination volume and never merge existing files."""
    valid, reason = check.skill_entry(name, (source,))
    if not valid:
        raise ValueError(reason)
    folder = source / name
    if folder.is_symlink() or any(p.is_symlink() for p in folder.rglob("*")):
        raise ValueError("安装目录含符号链接")
    target.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=target, prefix=".ucd-") as temp:
        staged = Path(temp) / name
        shutil.copytree(folder, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
        if os.path.lexists(target / name):
            raise ValueError("本地目录已存在，保留原文件")
        staged.rename(target / name)
    print(f"[已补齐] {name}  {target / name}，下一轮核对会话加载情况")


def install_unity(root, target, names):
    """Fetch each fixed path independently so one unpublished dependency cannot block the others."""
    helper = target / INSTALLER
    if not helper.is_file():
        helper = Path(__file__).resolve().parents[2] / INSTALLER
    git = shutil.which("git")
    if not helper.is_file() or not git:
        print("[未补齐]", ", ".join(names), "需要 Codex skill-installer 和 Git")
        return
    outside_project(git, root)
    outside_project(helper, root)
    for name in names:
        path = check.UNITY_PATHS[name]
        try:
            with TemporaryDirectory(prefix="ucd-github-") as temp:
                run([sys.executable, "-B", "-X", "utf8", str(helper), "--method", "git",
                     "--repo", REPO, "--ref", "main", "--path", path, "--dest", temp], temp)
                install_entry(name, Path(temp), target)
        except (ValueError, OSError) as error:
            print(f"[未补齐] {name}  https://github.com/{REPO}/tree/main/{path}  {error}")


def install_openspec(root, target, names):
    """Use the existing CLI or install the team's version, then generate missing core skills in isolation."""
    cli = shutil.which("openspec")
    if cli and not names:
        return
    with TemporaryDirectory(prefix="ucd-openspec-") as temp:
        if not cli:
            npm = shutil.which("npm")
            if not npm:
                raise ValueError("请先安装 Node.js 和 npm 并检查 PATH")
            npm = outside_project(npm, root)
            location = Path(run([npm, "root", "-g"], temp))
            if not location.is_absolute():
                raise ValueError("无法确认 npm 全局目录")
            outside_project(location, root)
            if os.path.lexists(location / "@fission-ai/openspec"):
                raise ValueError("全局包已存在，请检查 openspec 的 PATH，不覆盖已有安装")
            run([npm, "install", "-g", PACKAGE, "--no-audit", "--no-fund"], temp)
            cli = shutil.which("openspec")
            if not cli:
                raise ValueError("npm 已完成，PATH 尚未找到 openspec")
        if not names:
            return
        executable = outside_project(cli, root)
        work = Path(temp)
        run([executable, "init", "--tools", "codex", "--profile", "core"], work,
            CODEX_HOME=str(work / "codex-home"))
        for name in names:
            try:
                source = next((work / sub for sub in (".codex/skills", ".agents/skills", "codex-home/skills")
                               if (work / sub / name / "SKILL.md").is_file()), None)
                if not source:
                    raise ValueError("本机 CLI 未生成该 Skill")
                install_entry(name, source, target)
            except (ValueError, OSError) as error:
                print(f"[未补齐] {name}  {error}")


def install_missing(root):
    """Only fill absent items. Keep damaged or customized entries available for manual review."""
    directories = check.skill_directories(root)
    target = check.codex_home() / "skills"
    missing = []
    for name in check.SKILLS:
        if check.skill_entry(name, directories)[0]:
            continue
        if any(os.path.lexists(directory / name) for directory in directories):
            print(f"[保留] {name}  已有目录，请核对 SKILL.md")
        else:
            missing.append(name)
    for label, group, install in (("Unity", check.UNITY_PATHS, install_unity),
                                  ("OpenSpec", check.OPENSPEC_SKILLS, install_openspec)):
        names = [name for name in missing if name in group]
        if names or (label == "OpenSpec" and not shutil.which("openspec")):
            try:
                outside_project(target, root)
                install(root, target, names)
            except (ValueError, OSError) as error:
                print(f"[未补齐] {label}  {error}")
