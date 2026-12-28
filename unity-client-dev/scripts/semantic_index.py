"""Run the local VS Roslyn reader on validated GameEx compile inputs, outside Unity."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from build_verify import isolated_project, find_msbuild, build_environment


def inputs(root, owners, configuration):
    """Reuse V1.1 input checks and configuration selection. Never invoke project build hooks."""
    with redirect_stdout(io.StringIO()):
        tree = isolated_project(root, configuration)
    framework = tree.findtext(".//TargetFrameworkVersion")
    if not framework or not re.fullmatch(r"v[0-9.]+", framework):
        raise ValueError("无法识别 .NET Framework 版本")
    refs = Path(os.environ.get("ProgramFiles(x86)", "")) / "Reference Assemblies/Microsoft/Framework/.NETFramework" / framework
    if not refs.is_dir():
        raise ValueError(f"缺少 .NET Framework 引用目录 {refs}")
    libraries = {refs / "mscorlib.dll"}
    for node in tree.findall(".//Reference"):
        hint = node.findtext("HintPath")
        name = node.get("Include").split(",")[0].strip()
        path = Path(hint) if hint else refs / (name + ".dll")
        if not path.is_file():
            raise ValueError(f"未找到程序集 {path}")
        libraries.add(path)
    libraries.update((refs / "Facades").glob("*.dll"))
    symbols = re.findall(r"[A-Za-z_]\w*", tree.findtext(".//DefineConstants", ""))
    files = [Path(item.get("Include")).relative_to(root).as_posix() for item in tree.findall(".//Compile")]
    return dict(Root=str(root), Owners=owners, Sources=files, References=sorted(map(str, libraries)), Symbols=symbols)


def analyze(root, owners, configuration, csi=None, lookup=(), paths=()):
    """Run the bundled reader only. The host reads project code as syntax and metadata."""
    params = inputs(root, owners, configuration)
    params["Lookup"] = lookup
    params["Paths"] = list(paths)
    host = Path(csi).resolve() if csi else find_msbuild(None).parent / "Roslyn/csi.exe"
    if not host.is_file():
        raise ValueError("需要 Visual Studio 自带的 Roslyn/csi.exe，请用 --csi 指定")
    reader = Path(__file__).with_name("review_index.csx").resolve()
    tmp = Path(tempfile.gettempdir()).resolve()
    if root == tmp or root in tmp.parents:
        raise ValueError("临时目录不可位于目标工程中")
    with tempfile.TemporaryDirectory(dir=tmp, prefix="unity-index-") as folder:
        config = Path(folder) / "input.json"
        result = Path(folder) / "index.json"
        config.write_text(json.dumps(params), encoding="utf8")
        refs = ["Microsoft.CodeAnalysis", "Microsoft.CodeAnalysis.CSharp", "System.Collections.Immutable"]
        command = [str(host), "/r:System.Web.Extensions",
                   *["/r:" + str(host.parent / (r + ".dll")) for r in refs],
                   str(reader), str(config), str(result)]
        run = subprocess.run(command, cwd=folder, env=build_environment(folder), capture_output=True, timeout=180)
        if run.returncode or not result.is_file():
            output = (run.stdout + run.stderr).decode("utf8", errors="replace")
            raise ValueError(f"Roslyn 分析失败 {output[:2400]}")
        index = json.loads(result.read_text(encoding="utf-8-sig"))
    index.update(configuration=configuration, symbols=params["Symbols"], files=len(params["Sources"]))
    return index
