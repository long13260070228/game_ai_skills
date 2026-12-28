"""Content-based task boundaries for a single Git-backed Unity project."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile


def git(root, *args):
    """Avoid Git index refresh writes while taking measurements."""
    result = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        raise ValueError(result.stderr.decode("utf8", "replace").strip())
    return result.stdout.decode("utf8").rstrip("\n")


def fingerprint(path):
    """Hash dirty content only. Do not dereference a symlink to another tree."""
    if path.is_symlink():
        return "link:" + os.readlink(path)
    if not path.exists():
        return "absent"
    if not path.is_file():
        raise ValueError(f"子模块或特殊文件需单独核对 {path}")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def capture(root):
    """Track index, unstaged and untracked content separately, including deletions."""
    if Path(git(root, "rev-parse", "--show-toplevel")).resolve() != root:
        raise ValueError("增量检查仅支持 Git 根目录与 Unity 工程根目录一致的项目")
    head = git(root, "rev-parse", "--verify", "HEAD")
    branch = git(root, "branch", "--show-current")
    dirty = {}
    for entry in git(root, "status", "--porcelain=v2", "--no-renames", "-z", "-uall").split("\0"):
        if not entry:
            continue
        if entry.startswith("? "):
            name, meta = entry[2:], "?"
        elif entry.startswith("1 "):
            # Preserve modes, status and index object ID even when working bytes match.
            *fields, name = entry.split(" ", 8)
            meta = " ".join(fields)
        else:
            raise ValueError("存在冲突或不支持的 Git 状态，请人工核对")
        dirty[name] = [meta, fingerprint(root / name)]
    return dict(schema=1, root=str(root), head=head, branch=branch, dirty=dirty)


def save(root, data):
    """Create a private temporary snapshot outside the project, without source text."""
    folder = Path(tempfile.gettempdir()).resolve()
    if folder == root or root in folder.parents:
        raise ValueError("临时目录位于工程内部，无法安全保存快照")
    with tempfile.NamedTemporaryFile(mode="w", prefix="unity-start-", suffix=".json",
                                     encoding="utf8", delete=False, dir=folder) as output:
        json.dump(data, output, ensure_ascii=False)
    return output.name


def compare(path, now):
    """A pre-existing dirty path is never automatically attributed to this task."""
    old = json.loads(Path(path).read_text(encoding="utf8"))
    if not isinstance(old, dict) or any(old.get(k) != now[k] for k in ("schema", "root", "head", "branch")):
        raise ValueError("工程、分支、HEAD 或快照格式变化，不能沿用原基线")
    if (not isinstance(old.get("dirty"), dict) or not isinstance(old.get("issues"), list)
            or any(not isinstance(row, list) or len(row) < 2 or not all(isinstance(v, str) for v in row)
                   for row in old["issues"])):
        raise ValueError("快照缺少工作区或编译项数据")
    before, after = old["dirty"], now["dirty"]
    changes = {p: "起点已有改动，归属待核" if p in before else "起点后变化"
               for p in sorted(before.keys() | after.keys()) if before.get(p) != after.get(p)}
    return old["issues"], changes
