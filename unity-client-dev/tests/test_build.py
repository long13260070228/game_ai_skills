"""Verify that unsupported MSBuild inputs stop before any build is launched."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_verify as build


class BuildTests(unittest.TestCase):
    """Construct a minimal project in a disposable tree, without using MSBuild."""

    def setUp(self):
        self.enterContext(redirect_stdout(StringIO()))
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.file = self.root / build.PROJECT
        self.file.parent.mkdir()
        (self.file.parent / "Source.cs").write_bytes(b"")
        self.xml = f"""<Project xmlns="{build.NS}">
<Import Project="{build.COMMON}"/>
<PropertyGroup><AssemblyName>GameEx_Project</AssemblyName><OutputType>Library</OutputType></PropertyGroup>
<PropertyGroup Condition="'$(Configuration)|$(Platform)'=='Debug|AnyCPU'">
<DefineConstants>DEBUG</DefineConstants><OutputPath>../Assets/</OutputPath></PropertyGroup>
<PropertyGroup Condition="'$(Configuration)|$(Platform)'=='Release|AnyCPU'">
<DefineConstants>TRACE</DefineConstants></PropertyGroup>
<ItemGroup><Compile Include="Source.cs"/></ItemGroup>
<Import Project="{build.C_SHARP}"/>
{{extra}}</Project>"""

    def write(self, extra):
        self.file.write_text(self.xml.replace("{extra}", extra), encoding="utf8")

    def test_skip_known_events_preserve_defines(self):
        self.write(r"""<PropertyGroup><PostBuildEvent>copy /Y "GameEx_Project.dll" "..\..\Assets\ILR\GameData\GameData.bytes"
copy /Y "GameEx_Project.pdb" "..\..\Assets\ILR\GameData\GameDataDebug.bytes"</PostBuildEvent></PropertyGroup>""")
        for cfg, symbol in (("Debug", "DEBUG"), ("Release", "TRACE")):
            project = build.isolated_project(self.root, cfg)
            xml = ET.tostring(project.getroot(), encoding="unicode")
            self.assertNotIn("Assets", xml)
            self.assertNotIn("PostBuildEvent", xml)
            self.assertEqual(project.findtext(".//DefineConstants"), symbol)

    @patch("build_verify.subprocess.run")
    def test_stop_before_launch(self, run):
        for extra in ('<Target Name="CopyHotFixGameData" AfterTargets="Build"><Exec Command="x"/></Target>',
                      '<Import Project="Other.targets"/>',
                      '<PropertyGroup><PostBuildEvent>custom</PostBuildEvent></PropertyGroup>',
                      '<ItemGroup><Compile Include="missing.cs"/></ItemGroup>',
                      '<ItemGroup><ProjectReference Include="Game.csproj"/></ItemGroup>',
                      '<PropertyGroup><PreBuildEvent>custom</PreBuildEvent></PropertyGroup>'):
            self.write(extra)
            with self.assertRaises(ValueError):
                build.verify(self.root, ["Debug"], None, False)
        run.assert_not_called()

    @patch("build_verify.subprocess.run")
    def test_dry_run_does_not_compile(self, run):
        self.write("")
        self.assertEqual(build.verify(self.root, ["Debug"], None, True), 0)
        run.assert_not_called()

    @patch("build_verify.os.environ", {"OutDir": "outside", "CustomAfterMicrosoftCommonTargets": "hook"})
    @patch("build_verify.subprocess.run")
    def test_changed_original_is_detected(self, run):
        self.write("")
        output = self.root / "Assets/ILR/GameData"
        output.mkdir(parents=True)
        def mutate(*args, **kwargs):
            self.assertIn("/p:OutDir=bin/", args[0])
            self.assertFalse({"OUTDIR", "CUSTOMAFTERMICROSOFTCOMMONTARGETS"} &
                             {key.upper() for key in kwargs["env"]})
            self.assertEqual(kwargs["env"]["TMP"], kwargs["cwd"])
            (output / "GameData.bytes").write_bytes(b"simulated concurrent writer")
            return type("Result", (), {"returncode": 0})()
        run.side_effect = mutate
        with self.assertRaisesRegex(ValueError, "原产物变化"):
            build.verify(self.root, ["Debug", "Release"], str(self.file), False)
        run.assert_called_once()
