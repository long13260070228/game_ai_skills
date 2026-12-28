"""Artifact identity, static ILR candidates and evidence I/O for V2.0 checks."""
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from build_verify import build_environment, find_msbuild, require
import ilr_probe as ilr
from worktree import fingerprint


def unique_keys(pairs):
    require(len(dict(pairs)) == len(pairs), "JSON 含重复字段，无法唯一判定")
    return dict(pairs)


def digest(data):
    """Detect accidental editing of a generated index. This is not a signature."""
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def load(path, kind):
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    require(isinstance(data, dict) and data.get("schema") == 1 and data.get("kind") == kind,
            f"文件类型或版本不符，应为 {kind} v1，实际路径 {path}")
    return data


def save(root, output, result):
    """Write only a new local report, refusing paths within any Unity project."""
    path = Path(output).resolve()
    require(path.suffix.lower() == ".json" and root not in path.parents and
            not any((p / "ProjectSettings/ProjectVersion.txt").is_file() for p in path.parents),
            "请将 JSON 保存到 Unity 工程外的新路径")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
    print("报告", path)


def artifact(path):
    path = Path(path).resolve(strict=True)
    require(path.is_file() and path.stat().st_size > 0, f"产物为空或不是文件 {path}")
    return dict(path=str(path), sha256=fingerprint(path), size=path.stat().st_size)


def validate_artifact(record):
    require(artifact(record["path"]) == record, f"产物与记录不符，请重新建立基线 {record['path']}")


def host_paths(root, csi=None, cecil=None):
    """Read the copy of Cecil shipped with the matching Editor, never a game plugin."""
    host = Path(csi).resolve() if csi else find_msbuild(None).parent / "Roslyn/csi.exe"
    require(host.is_file(), "请用 --csi 指定已安装的 Visual Studio Roslyn/csi.exe")
    if cecil:
        dll = Path(cecil).resolve()
    else:
        version = (root / "ProjectSettings/ProjectVersion.txt").read_text(encoding="utf-8-sig")
        match = re.search(r"(?m)^m_EditorVersion:\s*([\w.]+)", version)
        require(match, "未定位 Unity 版本，请指定 --cecil")
        candidates = [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Unity/Hub/Editor",
                      Path("D:/Unity"), Path("D:/Unity/Hub/Editor")]
        dll = next((p / match[1] / "Editor/Data/Managed/Unity.Cecil.dll" for p in candidates
                    if (p / match[1] / "Editor/Data/Managed/Unity.Cecil.dll").is_file()), None)
    require(dll and dll.is_file() and root not in dll.parents, "请用 --cecil 指定可信 Unity 安装目录的 Unity.Cecil.dll")
    return host, dll


def read_il(root, binary, csi=None, cecil=None):
    """Parse a DLL or GameData.bytes in a separate process without loading the game."""
    host, dll = host_paths(root, csi, cecil)
    tmp = Path(tempfile.gettempdir()).resolve()
    require(tmp != root and root not in tmp.parents, "临时目录不能位于项目内")
    with tempfile.TemporaryDirectory(prefix="unity-refs-", dir=tmp) as folder:
        result = Path(folder) / "result.json"
        cmd = [str(host), "/r:System.Web.Extensions", "/r:" + str(dll),
               str(Path(__file__).resolve().with_name("hotfix_index.csx")), str(binary), str(result)]
        run = subprocess.run(cmd, cwd=folder, env=build_environment(folder), capture_output=True, timeout=180)
        require(run.returncode == 0 and result.is_file(),
                "无法解析程序集 " + (run.stdout + run.stderr).decode("utf8", "replace")[:1200])
        return json.loads(result.read_text(encoding="utf8"))


def candidates(root):
    """Current source evidence is never automatically attributed to any target package."""
    base = root / ilr.SCRIPTS
    notes = []
    register = ilr.method_body(ilr.source(base / "ILRCore/ILRRegister.cs", notes=notes), "Register")
    manager = ilr.method_body(ilr.source(base / "ILRCore/ILRManager.cs", notes=notes), "InitGameProgram")
    require("ILRRegister.Register(ILRDomain);" in ilr.compact(manager) and
            all(s in ilr.compact(register) for s in (
                'Type.GetType("ILRuntime.Runtime.Generated.CLRBindings")',
                'classCLRBinding.GetMethod("Initialize")', 'method.Invoke(null,newobject[]{appdomain})')),
            "当前初始化链未识别，请手查或使用 --no-source")
    folder = base / "ILRBinding"
    entries = ilr.method_body(ilr.source(folder / "CLRBindings.cs", notes=notes), "Initialize")
    linked, issues, unused = ilr.binding_index(folder, entries, notes=notes)
    matches = defaultdict(list)
    groups = defaultdict(list)
    for line, path, code, _ in linked:
        body = ilr.method_body(code, "Register")
        decl = ilr.TYPE.search(body)
        if not decl:
            issues.append(path.name)
            continue
        unsupported = []
        for n, key in ilr.methods(body, unsupported):
            matches[ilr.compact(decl[1]) + "::" + key].append(f"CLRBindings.cs:{line} → {path.name}:{n}")
        if unsupported:
            issues.append(f"{path.name} {unsupported}")
    for match in ilr.REGISTRATION.finditer(register):
        key = ilr.compact(match[1] or match[2])
        category = ("adapter" if "CrossBinding" in key else "valueType" if "ValueType" in key
                    else "converter" if "Convertor" in key else "delegate")
        groups[category].append(dict(key=key, line=register.count("\n", 0, match.start()) + 1))
    core = ilr.source(base / "ILRCore/ILRRegister.cs")
    if "CLRMethodRedirection(appdomain);" in ilr.compact(register):
        redirection = ilr.method_body(core, "CLRMethodRedirection")
        for item in re.finditer(r"\bRegisterCLRMethodRedirection\s*\((.*?)\);", redirection, re.S):
            groups["handwritten"].append(dict(key=ilr.compact(item[1]),
                                                line=redirection.count("\n", 0, item.start()) + 1))
    for match in re.finditer(r"[\w.]+\.RegisterILRuntimeCLRRedirection\(", register):
        groups["handwritten"].append(dict(key=match[0][:-1], line=register.count("\n", 0, match.start()) + 1))
    return matches, dict(provenance="当前源码候选，未关联发布包", root=str(root), bindings=len(linked),
                         issues=issues, conditions=notes, unused=unused, registrations=dict(groups))


def index_hotfix(root, path, csi=None, cecil=None, source=True):
    """Keep direct IL uses, metadata identity and optional source candidates separate."""
    binary = artifact(path)
    data = read_il(root, binary["path"], csi, cecil)
    validate_artifact(binary)
    require(data["assembly"].split(",")[0] == "GameEx_Project", "仅支持 GameEx_Project 热更程序集")
    source_rows, catalog = candidates(root) if source else ({}, None)
    for row in data["rows"].values():
        row["candidates"] = source_rows.get(row["lookup"], [])
    result = dict(schema=1, kind="hotfix", project=str(root), binary=binary, localSource=catalog, **data)
    return dict(result, index_sha256=digest(result))
