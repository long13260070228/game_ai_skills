"""Exercise the release tools on disposable builds, reviewed claims and recorded observations."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_verify import build_environment
from offline_checks import prepare
from regression_probe import replay, SUITE
from release_evidence import artifact, digest, host_paths, index_hotfix, load, save
from release_probe import compare, read_index, read_package, target_for, verified_claims


class EvidenceTests(unittest.TestCase):
    """Distinguish unsupported, unknown, stale evidence and unexecuted scenarios."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.hotfix = self.file("hotfix", "test")
        self.targets = [target_for(self.file(v, v), v, "Android", "mock", ["TEST"]) for v in ("1", "2")]
        self.index = dict(assembly="GameEx_Project", mvid="sample", binary=self.hotfix,
                          rows={k: dict(display=k, sites=["Caller IL_0001"], candidates=["local"])
                                for k in ("member|abs", "member|new", "delegate|fn", "adapter|base")})
        self.claim = dict(state="supported", location="synthetic test:1", basis="registration")
        self.denied = dict(self.claim, state="unsupported")

    def file(self, name, body):
        path = self.tmp / name
        path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf8")
        return artifact(path)

    def package(self, i, claims):
        target = self.targets[i]
        proof = self.file("proof" + str(i), dict(schema=1, kind="capability-evidence", target=target, claims=claims))
        return self.file("package" + str(i), dict(schema=1, kind="package", proof=proof, target=target,
                         binary=artifact(self.tmp / target["version"])))["path"]

    def test_two_builds(self):
        one = self.package(0, {"member|abs": self.claim, "member|new": self.denied, "adapter|base": self.denied})
        two = self.package(1, {"member|abs": self.claim, "member|new": self.claim, "delegate|fn": self.claim})
        packages = [read_package(p, self.hotfix["sha256"]) for p in (one, two)]
        result = compare(self.index, None, packages)
        self.assertEqual(result["counts"], dict(common=1, partial=1, unknown=1, blocked=1))
        self.assertEqual(result["results"]["member|new"]["states"], ["unsupported", "supported"])
        self.assertEqual(result["results"]["delegate|fn"]["states"], ["unknown", "supported"])
        with self.assertRaises(ValueError):
            compare(self.index, None, packages * 2)
        self.file("proof0", "changed")
        with self.assertRaises(ValueError):
            read_package(one, self.hotfix["sha256"])

    def test_wrong_target_or_unknown_defines(self):
        for defs in (None, ["OTHER"]):
            proof = self.file("sample", dict(schema=1, kind="capability-evidence",
                              claims={}, target=dict(self.targets[0], defines=defs)))
            with self.assertRaises(ValueError):
                verified_claims(dict(self.targets[0], defines=None) if defs is None else self.targets[0], proof)

    def test_runtime_requires_matching_payload_and_coverage(self):
        key = "dynamic|invoke"
        path = self.package(0, {key: self.claim})
        with self.assertRaises(ValueError):
            read_package(path, self.hotfix["sha256"])
        active = dict(self.claim, basis="runtime", hotfix_sha256=self.hotfix["sha256"], sites=["A"])
        path = self.package(0, {key: active})
        self.assertEqual({}, read_package(path, "0" * 64)[1])
        package = read_package(path, self.hotfix["sha256"])
        row = dict(display=key, candidates=[], sites=["A", "B"])
        self.index["rows"] = {key: row}
        self.assertEqual(compare(self.index, None, [package])["counts"], {"unknown": 1})
        row["sites"].pop()
        self.assertEqual(compare(self.index, None, [package])["counts"], {"common": 1})
        row["display"] = "System.Type::GetTypeFromHandle(System.RuntimeTypeHandle)"
        result = compare(self.index, None, [package])
        self.assertEqual(result["fullReview"]["dynamicSites"], {"type_handle": 1})
        self.assertEqual(result["fullReview"]["status"], "unconfirmed")

    def test_index_and_artifact_drift(self):
        index = dict(self.index, schema=1, kind="hotfix")
        index["index_sha256"] = digest(index)
        path = self.file("index", index)["path"]
        self.assertEqual(read_index(path)["rows"], index["rows"])
        self.file("index", dict(index, rows={"changed": {}}))
        with self.assertRaises(ValueError):
            read_index(path)
        self.file("index", index)
        self.file("hotfix", "modified")
        with self.assertRaises(ValueError):
            read_index(path)

    def test_no_overwrite_or_project_write(self):
        root = self.tmp / "Unity"
        with self.assertRaises(ValueError):
            save(root, root / "nested/dump.json", {})
        self.assertFalse(root.exists())
        path = self.file("dump.json", "existing")["path"]
        with self.assertRaises(FileExistsError):
            save(root, path, {})
        with self.assertRaises(ValueError):
            load(self.file("duplicate", '{"kind":"foo","schema":1,"schema":1}')["path"], "foo")

    def run_data(self):
        """Build a synthetic observation, never a real execution record."""
        return dict(schema=1, kind="runtime-run", mode="ilruntime", hotfix_sha256=self.hotfix["sha256"],
                    package_sha256=self.targets[0]["sha256"], suite_sha256=artifact(SUITE)["sha256"],
                    environment=dict(unity="test", platform="Android", device="dummy", build="fixture", transport="mock"),
                    log=self.file("log", "synthetic"), cases={"reward.day": dict(tab="signDay", requests=1,
                                                                              mergedBeforeCallback=True, popups=1)})

    def test_partial_results_and_failed_assertions(self):
        data = self.run_data()
        data["cases"]["slot.reconnect"] = {"restored": True}
        data["cases"]["reward.retry"] = dict(retryEnabled=1, failurePopups=0, requests=2, popups=1)
        path = self.file("run", data)["path"]
        report = replay(self.hotfix, self.targets, [path])
        key = self.targets[0]["sha256"]
        self.assertEqual(report["counts"][key], dict(reported_only=1, failed=2, not_run=6))
        self.assertEqual(report["runs"][key]["reward.retry"]["differences"], ["retryEnabled"])
        self.assertEqual(len(report["not_run"]["playmode"]), 9)
        self.assertEqual(len(report["not_run"][self.targets[1]["sha256"]]), 9)
        with self.assertRaises(ValueError):
            replay(self.hotfix, self.targets, [path, path])

    def test_reject_unrelated_reports(self):
        data = self.run_data()
        for change in (dict(suite_sha256="old"), dict(hotfix_sha256="old"), dict(package_sha256="other"),
                       dict(mode="playmode"), dict(cases={"unknown": {}}),
                       dict(environment=dict(data["environment"], transport="real"))):
            with self.assertRaises(ValueError):
                replay(self.hotfix, self.targets, [self.file("run", dict(data, **change))["path"]])
        self.file("log", "changed")
        with self.assertRaises(ValueError):
            replay(self.hotfix, self.targets, [self.file("run", data)["path"]])

    def structured(self, data, name, **overrides):
        """Use distinct mock event logs bound to each target and run."""
        run = dict(data, batch_id="suite-001")
        log = {k: v for k, v in run.items() if k not in ("cases", "log")}
        log.update(kind="runtime-log", cases={})
        for i, (case, values) in enumerate(data["cases"].items()):
            entry = dict(start=i*10, end=i*10+9, exceptions=0, network_requests=0, transactions=0,
                         request_ids=[str(n) for n in range(values.get("requests", values.get("detailRequests", 0)))],
                         observed=values)
            entry.update(overrides)
            log["cases"][case] = entry
        return dict(run, log=self.file(name, log))

    def test_all_modes_separate(self):
        data = self.run_data()
        data["cases"] = {k: row["expected"] for k, row in load(SUITE, "business-suite")["cases"].items()}
        paths = [self.file("run" + str(i), self.structured(dict(data, package_sha256=t["sha256"]), "log"+str(i)))["path"]
                 for i, t in enumerate(self.targets)]
        paths.append(self.file("editor", self.structured(dict(data, mode="playmode", package_sha256=None), "playlog"))["path"])
        report = replay(self.hotfix, self.targets, paths)
        self.assertEqual(list(report["counts"].values()), [{"passed": 9}] * 3)

    def test_log_identity_and_anomalies(self):
        data = self.run_data()
        for k in ("exceptions", "network_requests", "transactions"):
            bad = self.structured(data, "unsafe", **{k: 1})
            report = replay(self.hotfix, self.targets, [self.file("run", bad)["path"]])
            self.assertEqual(report["counts"][data["package_sha256"]]["failed"], 1)
        first = self.file("first", data)["path"]
        for change in (dict(package_sha256=self.targets[1]["sha256"]),
                       dict(environment=dict(data["environment"], build="different"), cases={"sign.entry": {}})):
            with self.assertRaises(ValueError):
                replay(self.hotfix, self.targets, [first, self.file("second", dict(data, **change))["path"]])
        for key in ("exceptions", "popupTypo"):
            item = dict(data, cases={"reward.day": dict(data["cases"]["reward.day"], **{key: 1})})
            result = replay(self.hotfix, self.targets, [self.file("run", item)["path"]])
            self.assertEqual(result["counts"][data["package_sha256"]]["failed"], 1)

    def test_log_shards_and_overlap(self):
        data = self.run_data()
        data["cases"]["sign.entry"] = load(SUITE, "business-suite")["cases"]["sign.entry"]["expected"]
        def split(**kw):
            run = self.structured(data, "export", **kw)
            return [self.file(k, dict(run, cases={k: v}))["path"] for k, v in data["cases"].items()]
        report = replay(self.hotfix, self.targets, split())
        self.assertEqual(report["counts"][data["package_sha256"]]["passed"], 2)
        with self.assertRaises(ValueError):
            replay(self.hotfix, self.targets, split(start=0))
        with self.assertRaises(ValueError):
            replay(self.hotfix, self.targets, split(observed={}))

    def test_case_specific_request_counts(self):
        for name, ids in (("sign.entry", []), ("sign.open", []), ("slot.reconnect", ["paid-1"])):
            data = self.run_data()
            data["cases"] = {name: load(SUITE, "business-suite")["cases"][name]["expected"]}
            run = self.structured(data, "source", request_ids=ids)
            report = replay(self.hotfix, self.targets, [self.file("run", run)["path"]])
            self.assertEqual(report["counts"][data["package_sha256"]]["failed"], 1)

    def test_declaration_and_full_review(self):
        index = dict(self.index, references=[], metadataTypes=[])
        claim = dict(self.claim, location="no-such-file:1")
        path = self.package(0, {"member|abs": self.denied, "member|new": claim})
        pkg = read_package(path, self.hotfix["sha256"])
        review = compare(index, index, [pkg])["fullReview"]
        self.assertEqual(review["blocked"], ["member|abs"])
        self.assertIn("member|new", review["unconfirmed"])
        self.assertEqual(review["status"], "blocked")
        with self.assertRaises(ValueError):
            read_package(self.file("alien", dict(load(path, "package"), project="other"))["path"],
                         self.hotfix["sha256"], self.tmp)

    def test_linked_source_is_rechecked(self):
        target = self.targets[0]
        claims = {k: self.claim for k in self.index["rows"]}
        data = dict(schema=1, kind="capability-source", target=target, claims=claims)
        proof = self.file("manifest", dict(data, kind="capability-evidence", source=self.file("export", data)))
        pkg = (target, verified_claims(target, proof))
        self.assertEqual(compare(self.index, None, [pkg])["fullReview"]["status"], "source_matched")
        self.file("export", "changed")
        with self.assertRaises(ValueError):
            verified_claims(target, proof)

    def test_unreviewed_code_not_compiled(self):
        from types import SimpleNamespace
        method = SimpleNamespace(name="CalculateTotalSignProgress", raw="Unreviewed();")
        with self.assertRaises(ValueError):
            prepare({"UISignWin": SimpleNamespace(methods=[method])})


class ManagedDeltaTests(unittest.TestCase):
    """Compile two distinct tiny DLLs, inspect real IL and keep overloads separate."""

    def test_il_index(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "ProjectSettings").mkdir()
            (root / "ProjectSettings/ProjectVersion.txt").write_text("m_EditorVersion: 2021.3.23f1")
            try:
                csi, cecil = host_paths(root)
            except ValueError as exc:
                self.skipTest(str(exc))
            def build(version, body):
                work = root / version
                work.mkdir()
                declaration = "public Uri Field { get; set; }" if version == "v2" else ""
                (work / "Sample.cs").write_text("using System; class Sample : IDisposable {" + declaration +
                    " public void Dispose(){} public int Run(int x) { " + body + " } }")
                binary = work / "GameEx_Project.dll"
                subprocess.run([csi.with_name("csc.exe"), "/nologo", "/target:library", "/out:" + binary.name,
                                "Sample.cs"], cwd=work, env=build_environment(str(work)), check=True, timeout=60)
                return index_hotfix(root, binary, csi, cecil, source=False)

            old = build("v1", "return Math.Abs(x);")
            new = build("v2", "Action a = Dispose; a(); Type.GetType(\"x\");"
                        "return Math.Abs(x) + Math.Abs(x) + (int)Math.Abs((long)x);")
            self.assertIn("adapter", {r["kind"] for r in new["rows"].values()})
            result = compare(new, old, [(new["binary"], {})])
            self.assertEqual(result["scope"], "delta")
            self.assertTrue(any("System.Uri" in item for item in result["metadataChanges"]["metadataTypes"]["added"]))
            self.assertEqual(len(result["addedUses"]), 1)
            self.assertEqual(list(next(iter(result["addedUses"].values())).values()), [1])
            self.assertTrue({"delegate", "dynamic"} <= result["kinds"].keys())
            displays = [row["display"] for row in result["results"].values()]
            self.assertIn("System.Math::Abs(System.Int64)", displays)
            self.assertNotIn("System.Math::Abs(System.Int32)", displays)
            self.assertEqual(compare(old, old, [(old["binary"], {})])["counts"], {})
