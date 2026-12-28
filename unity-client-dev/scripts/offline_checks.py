"""Run three reviewed fragments under the local Editor ILRuntime in a disposable directory."""
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from build_verify import build_environment, find_msbuild, require
from csharp_scan import Project
from release_evidence import artifact, host_paths

HERE = Path(__file__).resolve().parent
FRAGMENTS = (
    ("PROGRESS", "UISignWin", "CalculateTotalSignProgress",
     "c09ad10e3587bf3f55f8915c8a891caeb6f0fce6e709a168d7a4ef992415f111"),
    ("ELIGIBLE", "UISignWin", "ClickTotalSign", None),
    ("ACTION", "GodSlotStepResult", "TryGetAction",
     "66c84d484392e572e8fcd3a84a719880034b8d511fa7ffdb6b3203661f5cb8e6"),
)


def prepare(project):
    """Reject arbitrary source changes until the isolated snippet is reviewed again."""
    template = (HERE / "offline_cases.cs.in").read_text(encoding="utf8")
    inputs = []
    for token, owner, name, expected in FRAGMENTS:
        cls = project.get(owner)
        methods = [m for m in cls.methods if m.name == name] if cls else []
        require(len(methods) == 1, f"无法唯一定位 {owner}.{name}")
        method = methods[0]
        body = method.raw.strip()
        if token == "ELIGIBLE":
            condition = re.search(r"\bif\s*\(([^()]+)\)", body)
            require(condition and condition[1] == "signTotalDays < info.count && signDays >= info.count",
                    "累计领奖条件已变化，请复核样本")
            body = condition[1]
        digest = hashlib.sha256(body.encode()).hexdigest()
        require(expected is None or expected == digest, f"{owner}.{name} 已改变，请先人工复核隔离片段")
        inputs.append(dict(source=method.at(), fragment=token, sha256=digest))
        template = template.replace("@" + token + "@", body)
    return template, inputs


def isolated(root):
    """Compile only the pinned snippets and host. Never run the indexed game or start Unity."""
    source, inputs = prepare(Project(root))
    csc = find_msbuild(None).parent / "Roslyn/csc.exe"
    refs = Path(os.environ["ProgramFiles(x86)"]) / "Reference Assemblies/Microsoft/Framework/.NETFramework"
    facade = next(iter(sorted(refs.glob("*/Facades/netstandard.dll"), reverse=True)), None)
    require(csc.is_file() and facade, "需 VS Roslyn 和 .NET Framework netstandard 门面")
    ilr = root / "Library/ScriptAssemblies/ILRuntime.dll"
    plugins = root / "Library/PackageCache/com.ourpalm.ilruntime@2.1.0/Plugins"
    core = host_paths(root)[1].parent / "UnityEngine/UnityEngine.CoreModule.dll"
    libs = [ilr, core] + [plugins / ("ILRuntime.Mono.Cecil" + ext + ".dll") for ext in ("", ".Mdb", ".Pdb")]
    tmp = Path(tempfile.gettempdir()).resolve()
    require(root not in tmp.parents and tmp != root, "临时目录不能在工程内")
    with tempfile.TemporaryDirectory(prefix="unity-cases-", dir=tmp) as folder:
        work = Path(folder)
        def execute(*args):
            run = subprocess.run(args, cwd=folder, env=build_environment(folder),
                                 capture_output=True, timeout=60)
            output = (run.stdout + run.stderr).decode("utf8", "replace")
            require(run.returncode == 0, output[:1600] or f"退出码 {run.returncode}")
            return output.splitlines()

        for lib in libs:
            shutil.copyfile(lib, work / lib.name)
        (work / "Cases.cs").write_text(source, encoding="utf8")
        execute(csc, "/nologo", "/target:library", "/optimize+", "/deterministic", "Cases.cs")
        execute(csc, "/nologo", "/target:exe", "/out:Test.exe", "/r:ILRuntime.dll", "/r:" + str(facade),
                HERE / "offline_host.cs")
        mono = core.parents[2] / "MonoBleedingEdge/bin/mono.exe"
        lines = execute(mono, work / "Test.exe")
        results = {}
        for name in ("Sign", "Reward", "Action"):
            values = [line for line in lines if line.startswith(name + "=")]
            require(values in ([name + "=True"], [name + "=False"]), f"缺少唯一执行结果 {name}")
            results[name] = "passed" if values[0].endswith("=True") else "failed"
        return dict(inputs=inputs, runtime=[artifact(lib) for lib in libs], compiler=artifact(csc),
                    mono=artifact(mono), host=artifact(HERE / "offline_host.cs"),
                    template=artifact(HERE / "offline_cases.cs.in"),
                    fixture=artifact(work / "Cases.dll")["sha256"], results=results)
