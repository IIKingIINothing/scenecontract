"""End to end checks. Set SCENEPROOF_BLENDER to a Blender executable to run them."""
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from sceneproof import v1
from sceneproof.cli import CheckError, check, digest, main

ROOT = Path(__file__).resolve().parents[1]
BLENDER = os.environ.get("SCENEPROOF_BLENDER")


@unittest.skipUnless(BLENDER, "SCENEPROOF_BLENDER is not set")
class BlenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        cls.scenes = cls.tmp / "scenes"
        cls.blender("examples/faults.py", "--", str(cls.scenes))
        cls.cases = {c["name"]: c for c in json.loads((cls.scenes / "cases.json").read_text())}

    @classmethod
    def blender(cls, script, *extra):
        subprocess.run([BLENDER, "--background", "--factory-startup", "--python-exit-code", "2",
                        "--python", str(ROOT / script), *extra], check=True, capture_output=True)

    def run_case(self, name, change=None, **options):
        folder = Path(tempfile.mkdtemp(dir=self.tmp))
        contract = json.loads(json.dumps(self.cases[name]["contract"]))
        contract["behaviours"][0].update(change or {})
        (folder / "contract.json").write_text(json.dumps(contract))
        return check(BLENDER, self.scenes / f"{name}.blend", folder / "contract.json",
                     folder / "out", **options)

    def worst(self, report, name):
        return max(s["objects"][name]["error_m"] for s in report["behaviours"][0]["samples"])

    def test_sizes_match_hand_calculation(self):
        half_diagonal = math.hypot(.015, .015)
        for scene, part, metres in (
                ("slide_lag", "Pull", .4 * .1),
                ("slide_lag_mm_units", "Pull", .4 * .1),
                ("slide_stretches", "Pull", .125 * .4),
                ("slide_turns", "Pull", half_diagonal * 2 * math.sin(.4 * .5 / 2)),
                ("hinge_pull_not_turning", "Pull", half_diagonal * 2 * math.sin(math.pi / 4)),
                ("panel_blocked", "Panel", .1)):
            with self.subTest(scene=scene):
                report = self.run_case(scene)
                self.assertEqual(report["verdict"], "FAIL")
                self.assertAlmostEqual(self.worst(report, part), metres, delta=2e-6)

    def test_working_scenes_pass(self):
        for scene in ("slide_good", "slide_good_mm_units", "slide_good_parented", "hinge_good"):
            with self.subTest(scene=scene):
                self.assertEqual(self.run_case(scene)["verdict"], "PASS")

    def test_blocked_scripts_give_no_verdict_until_trusted(self):
        for scene, trusted in (("scripted_side", "FAIL"), ("scripted_good", "PASS")):
            with self.subTest(scene=scene):
                self.assertEqual(self.run_case(scene)["verdict"], "INCONCLUSIVE")
                self.assertEqual(self.run_case(scene, trust_scripts=True)["verdict"], trusted)

    def test_far_scene_needs_a_realistic_tolerance(self):
        self.assertEqual(self.run_case("far_good")["verdict"], "INCONCLUSIVE")
        self.assertEqual(self.run_case("far_good", {"tolerance_m": .005})["verdict"], "PASS")

    def test_known_blind_spots(self):
        """These scenes are broken. Passing here records what the method cannot see."""
        self.assertEqual(self.run_case("miss_narrow_dip")["verdict"], "PASS")
        self.assertEqual(self.run_case("miss_inner_shape")["verdict"], "PASS")

    def test_narrow_dip_is_real_and_seen_when_sampled(self):
        report = self.run_case("miss_narrow_dip", {"values": [0, .2, .31, .4]})
        self.assertEqual(report["verdict"], "FAIL")
        self.assertAlmostEqual(self.worst(report, "Pull"), .02, delta=2e-6)

    def test_baseline_catches_a_shifted_assembly(self):
        approved = self.tmp / "approved.json"
        approved.write_text(json.dumps(self.run_case("slide_good")))
        self.assertEqual(self.run_case("rest_shift")["verdict"], "PASS")
        report = self.run_case("rest_shift", baseline=approved)
        self.assertEqual(report["verdict"], "FAIL")
        self.assertAlmostEqual(report["changed_since_baseline"]["Pull"]["error_m"], .005, 6)

    def test_scene_file_is_untouched(self):
        before = digest(self.scenes / "slide_lag.blend")
        self.run_case("slide_lag")
        self.assertEqual(digest(self.scenes / "slide_lag.blend"), before)

    def test_missing_disabled_and_excluded_objects_are_errors(self):
        with self.assertRaisesRegex(CheckError, "found 0"):
            self.run_case("slide_good", {"follow": ["Handle"]})
        script = self.tmp / "hide.py"
        script.write_text(
            "import bpy, sys\n"
            "a, b = sys.argv[-2:]\n"
            "pull = bpy.data.objects['Pull']\n"
            "pull.hide_viewport = True\n"
            "bpy.ops.wm.save_as_mainfile(filepath=a, copy=True)\n"
            "pull.hide_viewport = False\n"
            "c = bpy.data.collections.new('Spare')\n"
            "bpy.context.scene.collection.children.link(c)\n"
            "c.objects.link(pull)\n"
            "bpy.context.scene.collection.objects.unlink(pull)\n"
            "bpy.context.view_layer.layer_collection.children['Spare'].exclude = True\n"
            "bpy.ops.wm.save_as_mainfile(filepath=b, copy=True)\n")
        subprocess.run([BLENDER, "--background", "--factory-startup",
                        str(self.scenes / "slide_good.blend"), "--python-exit-code", "2",
                        "--python", str(script), "--", str(self.scenes / "disabled.blend"),
                        str(self.scenes / "excluded.blend")], check=True, capture_output=True)
        for name in ("disabled", "excluded"):
            self.cases[name] = self.cases["slide_good"]
            with self.subTest(name=name), self.assertRaisesRegex(CheckError, "does not evaluate"):
                self.run_case(name)

    def test_command_line_exit_codes(self):
        contract = self.tmp / "cli.json"
        for scene, code in (("slide_good", 0), ("slide_lag", 1), ("far_good", 3)):
            contract.write_text(json.dumps(self.cases[scene]["contract"]))
            out = self.tmp / f"cli_{scene}"
            args = [str(self.scenes / f"{scene}.blend"), str(contract), "--output", str(out)]
            self.assertEqual(main([*args, "--blender", BLENDER]), code)
            self.assertTrue((out / "report.json").exists() and (out / "report.html").exists())
            self.assertEqual(main([*args, "--blender", BLENDER]), 2, "old reports are never reused")
        self.assertEqual(main([*args[:3], str(self.tmp / "none"), "--blender", "no-such-program"]), 2)

    def test_unusable_baseline_is_an_error_code(self):
        report = self.run_case("slide_good")
        report["rest_pose_m"]["Pull"].pop()
        baseline, contract = self.tmp / "short.json", self.tmp / "short_contract.json"
        baseline.write_text(json.dumps(report))
        contract.write_text(json.dumps(self.cases["slide_good"]["contract"]))
        self.assertEqual(main([str(self.scenes / "slide_good.blend"), str(contract), "--output",
                               str(self.tmp / "short"), "--baseline", str(baseline),
                               "--blender", BLENDER]), 2)

    def test_version_1_numbers_are_reproduced(self):
        folder = self.tmp / "cabinet"
        folder.mkdir()
        script = folder / "cabinet.py"
        script.write_bytes((ROOT / "examples/cabinet.py").read_bytes())
        subprocess.run([BLENDER, "--background", "--factory-startup", "--python-exit-code", "2",
                        "--python", str(script)], check=True, capture_output=True)
        path = ROOT / "examples/contract.json"
        for name, last in (("limited", .15), ("tracking", 0)):
            report = check(BLENDER, folder / f"{name}.blend", path, folder / name)
            contract = json.loads(path.read_text())
            samples = report["behaviours"][0]["samples"][:-1]
            for value, sample in zip(contract["edits_m"], samples, strict=True):
                goal = max(0, value - .05) if name == "limited" else 0
                self.assertAlmostEqual(sample["objects"]["Pull"]["error_m"], goal, delta=1e-6)
            self.assertEqual(report["verdict"], "FAIL" if last else "PASS")
            v1.validate(contract)


if __name__ == "__main__":
    unittest.main()
