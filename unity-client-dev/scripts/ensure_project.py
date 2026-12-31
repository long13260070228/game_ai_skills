"""Inspect dependencies before checking or marking the nearest Unity project."""
import argparse
from pathlib import Path
import sys

import dependency_check

MARKER = "<!-- unity-client-dev -->"
ILR_RULE = "涉及 ILRuntime 热更时，写代码前先按 Skill 的绑定预检规范核对目标主包的跨域调用、委托和适配器。缺少必要注册或无法确认时，不写入该依赖，优先复用已确认的等价实现。交付前按实际改动复核。"
RULE = "本工程所有涉及代码实现的任务都必须先读取并使用 `$unity-client-dev`，无需用户点名。包括新功能、Bug 修复、优化、重构、迁移、代码片段、补丁和测试，也适用于 OpenSpec 等其他流程。写代码前核对设计审核和手动授权要求，交付前按该 Skill 自审并验证。"


def locate(start):
    """Select one enclosing Unity root, never sibling or reference projects."""
    path = start.expanduser().resolve(strict=True)
    for root in (path, *path.parents):
        if (root / "Assets").is_dir() and (root / "ProjectSettings/ProjectVersion.txt").is_file():
            return root
    raise ValueError("未找到 Unity 工程，请用 --root 指向目标工程或其内部路径")


def instruction_file(root):
    """Use an existing nonempty override when present. Avoid writing through links."""
    for name in ("AGENTS.override.md", "AGENTS.md"):
        path = root / name
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError(f"指令路径不是普通文件，请人工核对 {path}")
        if name == "AGENTS.md" or (path.exists() and path.stat().st_size):
            return path


def ensure_binding(path, check):
    """Keep existing UTF-8 content and line endings intact, including any BOM."""
    exists = path.exists()
    original = path.read_bytes() if exists else b""
    text = original.decode("utf-8-sig")
    if "\x00" in text:
        raise ValueError(f"无法确认指令文件编码 {path}")
    lines = text.splitlines()
    missing = [line for line in (MARKER, RULE, ILR_RULE) if line not in lines]
    if not missing:
        print(f"已标记，未写入 {path}")
        return 0
    if check:
        print(f"待标记 {path}")
        return 1
    newline = "\r\n" if b"\r\n" in original else "\n"
    prefix = "" if not text else (newline if text.endswith("\n") else newline * 2)
    addition = (prefix + newline.join(missing) + newline).encode("utf-8")
    if exists:
        if path.stat().st_nlink != 1:
            raise ValueError(f"指令文件存在硬链接，请人工核对 {path}")
        with path.open("r+b") as stream:
            if stream.read() != original:
                raise ValueError(f"指令文件已变化，请重新检查 {path}")
            stream.write(addition)
    else:
        with path.open("xb") as stream:
            stream.write(addition)
    if path.read_bytes() != original + addition:
        raise ValueError(f"标记后校验失败 {path}")
    print(f"已写入工程标记 {path}")
    return 0


def main():
    """Keep the marker exit code independent of optional workflow availability."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Unity 工程或其内部路径")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="仅检查，不写入")
    mode.add_argument("--install-missing", action="store_true",
                      help="首次使用时补齐缺失的用户级 Skill 和 OpenSpec CLI，复查后登记工程")
    args = parser.parse_args()
    try:
        root = locate(args.root)
        if args.install_missing:
            import dependency_install
            dependency_install.install_missing(root)
        dependency_check.report(root)
        return ensure_binding(instruction_file(root), args.check)
    except (ValueError, OSError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
