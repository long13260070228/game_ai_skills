"""Exercise generated registration chains without loading any game code."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ilr_probe as probe


class BindingTests(unittest.TestCase):
    """Model truncated, stale and ambiguous generated binding files."""

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.code = """namespace ILRuntime.Runtime.Generated {
unsafe class Long_Binding {
public static void Register(App app) {
    Type type = typeof(Example);
    args = new Type[]{typeof(System.Int32), typeof(List<Pair<A, B>>).MakeByRefType()};
    method = type.GetMethod("TryGetValue", flag, null, args, null);
    app.RegisterCLRMethodRedirection(method, TryGetValue_0);
    args = new Type[]{typeof(Vector), typeof(Space)};
    method = type.GetMethod("Translate", flag, null, args, null);
    app.RegisterCLRMethodRedirection(method, Translate_1);
    args = new Type[]{typeof(Vector)};
    method = methods.Where(t => t.Name.Equals("op_Implicit") && t.ReturnType == typeof(Color) && t.CheckMethodParams(args)).Single();
    app.RegisterCLRMethodRedirection(method, Convert_2);
}
}}"""
        (self.folder / "Lon.cs").write_text(self.code, encoding="utf8")

    def test_signature_and_overload(self):
        linked, issues, unused = probe.binding_index(self.folder, "Long_Binding.Register(app);")
        self.assertEqual((issues, unused), ([], []))
        self.assertEqual(linked[0][1].name, "Lon.cs")
        methods = dict(probe.methods(probe.method_body(linked[0][2], "Register"), issues))
        self.assertEqual(list(methods.values()), [
            "TryGetValue(System.Int32,List<Pair<A,B>>&)", "Translate(Vector,Space)",
            "op_Implicit(Vector)->Color"])
        self.assertFalse(issues)

    def test_inactive_and_conditional_registration(self):
        call = "Long_Binding.Register(app);"
        self.assertFalse(probe.binding_index(self.folder, "#if false\n" + call + "\n#endif")[0])
        text = "#if ANDROID && !EDITOR\n#if DEBUG\n#else\n" + call + "\n#endif\n#elif IOS\n#endif"
        notes = []
        self.assertFalse(probe.binding_index(self.folder, text, notes=notes)[0])
        self.assertTrue(notes)
        self.assertEqual(len(probe.binding_index(self.folder, text, ["ANDROID"])[0]), 1)
        for defines in (["IOS"], ["ANDROID", "EDITOR"], ["ANDROID", "DEBUG"]):
            self.assertFalse(probe.binding_index(self.folder, text, defines)[0])
        with self.assertRaises(ValueError):
            probe.active_source("#if false\n" + call)

    def test_unused_missing_duplicate_wrong_namespace(self):
        (self.folder / "wrong.cs").write_text(self.code.replace("Runtime.Generated", "Other"), encoding="utf8")
        linked, issues, unused = probe.binding_index(self.folder, "Missing_Binding.Register(app);")
        self.assertFalse(linked)
        self.assertEqual(len(issues), 1)
        self.assertEqual(unused, ["Long_Binding"])
        (self.folder / "duplicate.cs").write_text(self.code, encoding="utf8")
        linked, issues, _ = probe.binding_index(self.folder, "Long_Binding.Register(app);")
        self.assertFalse(linked)
        self.assertTrue(issues)

    def test_register_belongs_to_declared_class(self):
        helper = "class Helper { public static void Register(App app) { Type type = typeof(Wrong); } }"
        code = self.code.replace("unsafe class", helper + "\nunsafe class")
        (self.folder / "Lon.cs").write_text(code, encoding="utf8")
        linked, issues, _ = probe.binding_index(self.folder, "Long_Binding.Register(app);")
        self.assertFalse(issues)
        body = probe.method_body(linked[0][2], "Register")
        self.assertEqual(probe.TYPE.search(body)[1], "Example")
        self.assertEqual(list(probe.methods(body, []))[0][0], 6)

    def test_unsupported_is_not_a_match(self):
        issues = []
        body = probe.method_body(self.code.replace(".MakeByRefType()", ".Unknown()"), "Register")
        matches = list(probe.methods(body, issues))
        self.assertEqual(len(matches), 2)
        self.assertEqual(issues, [5])

    def test_generic_return_is_not_an_argument(self):
        body = """args = new Type[]{typeof(Image)};
        if (genericMethods.TryGetValue("Get", out lst)) {
            if(m.MatchGenericParameters(args, typeof(Image[]), typeof(System.Boolean))) {
                method = m.MakeGenericMethod(args);
                app.RegisterCLRMethodRedirection(method, Get_0);
            }
        }"""
        self.assertEqual(list(probe.methods(body, [])), [(1, "Get<Image>(System.Boolean)")])
