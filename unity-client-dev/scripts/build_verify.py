"""Compile the known GameEx project shape outside Unity, with no deployment hooks."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from client_probe import PROJECT, compile_path, locate
from worktree import fingerprint

NS = "http://schemas.microsoft.com/developer/msbuild/2003"
C_SHARP = r"$(MSBuildToolsPath)\Microsoft.CSharp.targets"
COMMON = r"$(MSBuildExtensionsPath)\$(MSBuildToolsVersion)\Microsoft.Common.props"
PROPERTIES = set("""Configuration Platform ProjectGuid OutputType AppDesignerFolder RootNamespace
AssemblyName TargetFrameworkVersion FileAlignment TargetFrameworkProfile DebugSymbols DebugType
Optimize DefineConstants ErrorReport WarningLevel Prefer32Bit TreatWarningsAsErrors WarningsAsErrors
AllowUnsafeBlocks LangVersion NoWarn PlatformTarget CheckForOverflowUnderflow""".split())


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def hook(node):
    """Only recognize the two deployment patterns in the supported projects."""
    if node.tag == "PostBuildEvent":
        lines = [s.strip() for s in (node.text or "").splitlines() if s.strip()]
        for prefix in ("cp", "copy /Y"):
            expected = [prefix + f' "GameEx_Project.{ext}" "..\\..\\Assets\\ILR\\GameData\\{name}.bytes"'
                        for ext, name in (("dll", "GameData"), ("pdb", "GameDataDebug"))]
            if lines == expected:
                return
        raise ValueError("未知 PostBuildEvent，停止编译")
    require(node.attrib == {"Name": "CopyHotFixGameData", "AfterTargets": "Build"} and
            [n.tag for n in node] == ["Error", "Error", "MakeDir", "Copy"] and
            not any(len(n) for n in node) and
            node[2].attrib == {"Directories": "$(HotFixGameDataOutputDir)"} and
            node[3].attrib == {"SourceFiles": "$(TargetPath);$(TargetDir)$(TargetName).pdb",
                               "DestinationFiles": "$(HotFixGameDataOutputDir)/GameData.bytes;"
                                                   "$(HotFixGameDataOutputDir)/GameDataDebug.bytes"},
            f"未知 Target 或写入 {node.get('Name')}")


def literal(value):
    require(not any(c in value for c in "$@%*?"), f"不支持动态输入 {value}")
    return value


def input_path(root, name):
    """Resolve local explicit sources and references without following outside-tree paths."""
    path = (root / "Game" / literal(name).replace("\\", "/")).resolve()
    require(root in path.parents and path.is_file() and ";" not in str(path),
            f"依赖缺失或位于工程外 {path}")
    return literal(str(path))


def isolated_project(root, config):
    """Reconstruct compile inputs only. Never pass the original project to MSBuild."""
    for parent in (root / "Game", root, *root.parents):
        for name in ("Directory.Build.props", "Directory.Build.targets", "Directory.Build.rsp"):
            require(not (parent / name).exists(), f"需单独审查外部构建配置 {parent / name}")
    original = root / PROJECT
    require(not original.with_suffix(".csproj.user").exists(), "需核对 csproj.user")
    tree = ET.parse(original)
    for n in tree.iter():
        require(n.tag.startswith("{" + NS + "}"), "仅支持传统 MSBuild 项目")
        n.tag = n.tag.split("}")[-1]
    project = tree.getroot()
    require(project.tag == "Project" and set(project.attrib) <= {"ToolsVersion", "DefaultTargets"},
            "未知工程结构")
    copy = ET.Element("Project", xmlns=NS, DefaultTargets="Build", ToolsVersion="Current")
    ET.SubElement(copy, "Import", Project=COMMON)
    props = ET.SubElement(copy, "PropertyGroup")
    items = ET.SubElement(copy, "ItemGroup")
    seen_config = False
    hooks = set()
    imports = []
    for node in project:
        if node.tag == "Import":
            imports.append(node.get("Project"))
        elif node.tag == "Target":
            hook(node)
            hooks.add(node.get("Name"))
        elif node.tag == "PropertyGroup":
            cond = re.sub(r"\s+", "", node.get("Condition", ""))
            active = not cond or cond == f"'$(Configuration)|$(Platform)'=='{config}|AnyCPU'"
            require(not cond or cond in {f"'$(Configuration)|$(Platform)'=='{c}|AnyCPU'"
                                         for c in ("Debug", "Release")}, f"未知配置 {cond}")
            seen_config |= bool(cond and active)
            for prop in node:
                name = prop.tag
                require(not len(prop), f"不支持嵌套属性 {name}")
                if name == "PostBuildEvent":
                    hook(prop)
                    hooks.add(name)
                elif name in ("HotFixGameDataOutputDir", "OutputPath", "Configuration", "Platform"):
                    continue
                else:
                    require(name in PROPERTIES and not prop.attrib, f"未审查的构建属性 {name}")
                    if active:
                        ET.SubElement(props, name).text = literal(prop.text or "")
        elif node.tag == "ItemGroup":
            require(not node.attrib, "不支持条件项目组")
            for item in node:
                require(set(item.attrib) == {"Include"}, f"不支持动态项目项 {item.tag}")
                value = item.get("Include")
                if item.tag in ("None", "Folder") and not len(item):
                    continue
                if item.tag == "Compile" and not len(item):
                    ET.SubElement(items, "Compile", Include=input_path(root, compile_path(item)))
                elif item.tag == "Reference":
                    ref = ET.SubElement(items, "Reference", Include=literal(value))
                    for meta in item:
                        require(meta.tag in ("HintPath", "SpecificVersion", "Private")
                                and not meta.attrib and not len(meta), f"未知引用属性 {meta.tag}")
                        ET.SubElement(ref, meta.tag).text = (input_path(root, meta.text or "")
                            if meta.tag == "HintPath" else literal(meta.text or ""))
                else:
                    raise ValueError(f"未知项目项 {item.tag}")
        else:
            raise ValueError(f"未知构建节点 {node.tag}")
    require(imports == [COMMON, C_SHARP], f"未知导入链 {imports}")
    require(seen_config and items.find("Compile") is not None, f"缺少 {config} 配置或编译项")
    require([p.text for p in props.findall("AssemblyName")] == ["GameEx_Project"] and
            [p.text for p in props.findall("OutputType")] == ["Library"], "程序集或输出类型不符合预期")
    ET.SubElement(copy, "Import", Project=C_SHARP)
    print(config, "编译项", len(items.findall("Compile")), "跳过发布步骤", sorted(hooks), flush=True)
    return ET.ElementTree(copy)


def find_msbuild(value):
    """Prefer a supplied executable, PATH, then installed Visual Studio builds."""
    if value:
        path = Path(value).resolve()
        require(path.is_file(), f"未找到 {path}")
        return path
    found = shutil.which("MSBuild.exe")
    if found:
        return Path(found)
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        if os.getenv(key):
            matches = sorted(Path(os.environ[key]).glob(
                "Microsoft Visual Studio/*/*/MSBuild/Current/Bin/MSBuild.exe"))
            if matches:
                return matches[-1]
    raise ValueError("找不到 MSBuild.exe，请用 --msbuild 指定路径")


def products(root):
    """Check the original hotfix bytes, metadata and normal Game output files."""
    return {str(p.relative_to(root)): fingerprint(p) for folder in
            ("Assets/ILR/GameData", "Game/Output") for p in (root / folder).glob("*")
            if p.is_file()}


def build_environment(folder):
    """MSBuild imports environment variables as properties. Drop output and hook overrides."""
    allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATH", "PATHEXT",
               "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
               "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
               "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "NUMBER_OF_PROCESSORS",
               "USERPROFILE", "LOCALAPPDATA", "APPDATA", "HOMEDRIVE", "HOMEPATH", "OS"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    env.update(TEMP=folder, TMP=folder)
    return env


def verify(root, configs, msbuild, dry_run):
    """Fail closed on unknown hooks. Each configuration uses a separate temporary tree."""
    projects = [(c, isolated_project(root, c)) for c in configs]
    if dry_run:
        print("仅核对输入，未启动编译")
        return 0
    exe = find_msbuild(msbuild)
    tmp = Path(tempfile.gettempdir()).resolve()
    require(tmp != root and root not in tmp.parents, "临时目录不可位于工程内")
    before = products(root)
    failed = False
    try:
        for config, project in projects:
            with tempfile.TemporaryDirectory(dir=tmp, prefix="gameex-") as folder:
                target = Path(folder) / PROJECT.name
                project.write(target, encoding="utf-8", xml_declaration=True)
                command = [str(exe), target.name, "/nologo", "/noAutoResponse", "/nodeReuse:false",
                           "/t:Build", "/v:minimal", f"/p:Configuration={config}", "/p:Platform=AnyCPU",
                           "/p:OutputPath=bin/", "/p:OutDir=bin/", "/p:IntermediateOutputPath=obj/",
                           "/p:BaseIntermediateOutputPath=obj/", "/p:ImportDirectoryBuildProps=false",
                           "/p:ImportDirectoryBuildTargets=false", "/p:UseSharedCompilation=false",
                           "/p:PreBuildEvent=", "/p:PostBuildEvent="]
                result = subprocess.run(command, cwd=folder, env=build_environment(folder))
                outputs = [Path(folder) / "bin" / ("GameEx_Project." + ext) for ext in ("dll", "pdb")]
                ok = result.returncode == 0 and all(p.is_file() and p.stat().st_size for p in outputs)
                print(config, "DLL/PDB 隔离编译通过" if ok else "编译失败或产物不完整", flush=True)
                failed |= not ok
                if products(root) != before:
                    break
    finally:
        after = products(root)
        changed = [p for p in before.keys() | after.keys() if before.get(p) != after.get(p)]
        require(not changed, f"发现原产物变化，请核对并发构建与写入 {changed}")
        print("原产物哈希一致，文件数", len(before))
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--configuration", choices=("Debug", "Release", "both"), default="both")
    parser.add_argument("--msbuild")
    parser.add_argument("--dry-run", action="store_true", help="只预检输入和写入风险")
    args = parser.parse_args()
    configs = ("Debug", "Release") if args.configuration == "both" else (args.configuration,)
    try:
        return verify(locate(args.root), configs, args.msbuild, args.dry_run)
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
