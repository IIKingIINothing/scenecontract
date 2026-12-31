"""Comparing an export with its scene, on small files and scenes made here."""
import contextlib
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest

from scenecontract.cli import CheckError, check_export, main
from scenecontract.compare import compare
from scenecontract.delivery import read_glb
from scenecontract.report import write_comparison
from tests.test_delivery import HALF, TURN, write

BLENDER = os.environ.get("SCENECONTRACT_BLENDER")
BOX = [[0, -.1, 0], [.2, 0, .1]]  # the box in test_delivery.write, in Blender axes


def place(x=0, y=0, z=0):
    return [[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z]]


def scene(door, pull, scale=1.0, box=BOX, **extra):
    """A door and a pull, one pose per second, like the files made by write()."""
    return {"unit_scale": scale, "fps": 1, "frames": list(range(len(door))), "instanced_copies": 0,
            "parts": {"Door": {"matrices": door, "boxes": [box] * len(door)},
                      "Pull": {"matrices": pull, "boxes": [box] * len(pull)}, **extra}}


SLIDE = [(0, "translation", [(0, 0, 0), (1, 0, 0)])]
MOVED = [place(), place(1)], [place(1), place(2)]


class CompareTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def run_compare(self, seen, tracks=SLIDE, clip=None, **options):
        write(self.tmp / "a.glb", tracks, **options)
        return compare(self.tmp / "a.glb", seen, clip=clip)

    def test_match(self):
        report = self.run_compare(scene(*MOVED), parented=True)
        self.assertEqual((report["verdict"], report["findings"], report["moving_parts"]), ("PASS", [], 2))

    def test_turn_uses_blender_axes(self):
        turned = [[0, -1, 0, 0], [1, 0, 0, 0], [0, 0, 1, 0]]
        pull = [[0, -1, 0, 0], [1, 0, 0, 1], [0, 0, 1, 0]]
        report = self.run_compare(scene([place(), turned], [place(1), pull]),
                                  [(0, "rotation", TURN)], parented=True)
        self.assertEqual(report["verdict"], "PASS", report["findings"])
        self.assertAlmostEqual(TURN[1][1], HALF)

    def test_part_left_behind(self):
        report = self.run_compare(scene(*MOVED))
        self.assertEqual(report["verdict"], "FAIL")
        self.assertEqual(report["parts"]["Door"]["verdict"], "PASS")
        self.assertIn("1 of 2 parts are out of place. Worst: Pull, 1000.00 mm at frame 1", report["findings"])

    def test_missing_part_and_part_without_shape(self):
        extra = {"matrices": [place()] * 2, "boxes": [BOX] * 2}
        report = self.run_compare(scene(*MOVED, Knob=extra, Frame=extra), parented=True)
        self.assertIn("1 of 4 parts are not in the file: Knob", report["findings"])
        self.assertIn("1 of 4 parts are in the file without any shape: Frame", report["findings"])

    def test_scene_part_without_faces_is_not_expected(self):
        extra = {"matrices": [place()] * 2, "boxes": [None] * 2}
        self.assertEqual(self.run_compare(scene(*MOVED, Path=extra), parented=True)["verdict"], "PASS")

    def test_different_shape_in_the_right_place(self):
        report = self.run_compare(scene(*MOVED, box=[[0, -.1, 0], [.25, 0, .1]]), parented=True)
        self.assertAlmostEqual(report["parts"]["Pull"]["shape_error_m"], .05)
        self.assertAlmostEqual(report["parts"]["Pull"]["place_error_m"], 0)
        self.assertTrue(any("different shape" in f and "50.00 mm" in f for f in report["findings"]))

    def test_wrong_size_is_reported_once(self):
        """A scene in millimetres, exported as if they were metres."""
        report = self.run_compare(scene(*MOVED, scale=.001), parented=True)
        self.assertEqual((report["verdict"], report["findings"]), ("FAIL", ["The file is 1000 times its real size"]))

    def test_no_animation(self):
        path = self.tmp / "a.glb"
        write(path, SLIDE, parented=True)
        data = path.read_bytes()
        path.write_bytes(data.replace(b'"animations"', b'"animationz"'))
        report = compare(path, scene(*MOVED))
        self.assertEqual(report["findings"][0], "The file has no animation. 2 parts move in the scene")

    def test_clips_that_only_work_together(self):
        """Door and pull each get a clip of their own, as Blender's default export does."""
        path = self.tmp / "a.glb"
        write(path, SLIDE + [(1, "translation", [(1, 0, 0), (2, 0, 0)])])
        doc, blob = read_glb(path)
        clip = doc["animations"][0]
        doc["animations"] = [{"name": str(i), "samplers": clip["samplers"], "channels": [c]}
                             for i, c in enumerate(clip["channels"])]
        text = json.dumps(doc).encode()
        text += b" " * (-len(text) % 4)
        path.write_bytes(struct.pack("<4sIIII", b"glTF", 2, 28 + len(text) + len(blob), len(text),
                                     0x4E4F534A) + text + struct.pack("<I4s", len(blob), b"BIN\0") + blob)
        report = compare(path, scene(*MOVED))
        self.assertEqual(report["verdict"], "FAIL")
        self.assertIn("split into 2 clips", report["findings"][0])
        self.assertIn("Played all together, the clips put every part in place", report["findings"])

    def test_clip_that_starts_at_zero_seconds(self):
        seen = scene(*MOVED)
        seen["frames"] = [1, 2]
        self.assertEqual(self.run_compare(seen, parented=True)["verdict"], "PASS")

    def test_instanced_copies_give_no_pass(self):
        self.assertEqual(self.run_compare({**scene(*MOVED), "instanced_copies": 2}, parented=True)["verdict"],
                         "INCONCLUSIVE")

    def test_report_page(self):
        report = {**self.run_compare(scene(*MOVED)), "export": "a&b.glb", "scene": "s.blend",
                  "tolerance_m": .001, "warnings": [], "tool": "t", "blender": "5", "frames": [0, 1],
                  "scene_sha256": "0", "export_sha256": "1"}
        write_comparison(report, self.tmp / "r.html")
        page = (self.tmp / "r.html").read_text(encoding="utf8")
        self.assertIn("a&amp;b.glb", page)
        self.assertIn("1 of 2 parts match", page)


SCRIPT = r"""
import bpy, sys
from math import radians
folder = sys.argv[-1]
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 11
def box(name, at):
    bpy.ops.mesh.primitive_cube_add(size=.2, location=at)
    bpy.context.object.name = name
    return bpy.context.object
def drive(obj, path, index):
    driver = obj.driver_add(path, index).driver
    var = driver.variables.new()
    var.name, var.type = "a", "TRANSFORMS"
    var.targets[0].id, var.targets[0].transform_type = arm, "ROT_Z"
    driver.expression = "a"
arm = box("\u81c2 Arm", (0, 0, 0))
arm.rotation_euler.z = 0
arm.keyframe_insert("rotation_euler", index=2, frame=1)
arm.rotation_euler.z = radians(80)
arm.keyframe_insert("rotation_euler", index=2, frame=11)
wheel = box("Wheel", (1, 0, 0))
drive(wheel, "rotation_euler", 1)
ring = box("Ring", (0, 1, 0))
ring.modifiers.new("Copies", "ARRAY").count = 3
bpy.ops.object.select_all(action="DESELECT")
rounded = box("Rounded", (0, 2, 0))  # rounding the edges leaves the bounds as they were
rounded.modifiers.new("Round", "BEVEL").width = .03
line = bpy.data.curves.new("Cable", "CURVE")
line.dimensions, line.bevel_depth = "3D", .01
spline = line.splines.new("POLY")
spline.points.add(1)
spline.points[0].co, spline.points[1].co = (0, 3, 0, 1), (.5, 3, 0, 1)
cable = bpy.data.objects.new("Cable", line)
scene.collection.objects.link(cable)
hook = cable.modifiers.new("Bend", "HOOK")
hook.object = arm
hook.vertex_indices_set([1])
hook.matrix_inverse = arm.matrix_world.inverted()
bpy.context.view_layer.update()
bpy.ops.wm.save_as_mainfile(filepath=folder + "/rig.blend")
bpy.ops.export_scene.gltf(filepath=folder + "/default.glb")
scene_mode = dict(export_animation_mode="SCENE", export_anim_scene_split_object=False)
bpy.ops.export_scene.gltf(filepath=folder + "/scene.glb", **scene_mode)
bpy.ops.export_scene.gltf(filepath=folder + "/right.glb", export_apply=True, **scene_mode)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 121  # more than 60, so some frames are not sampled
box("Falling", (0, 0, 5))
bpy.ops.rigidbody.object_add()
box("Still", (3, 0, 0))
bpy.ops.wm.save_as_mainfile(filepath=folder + "/physics.blend")
bpy.ops.export_scene.gltf(filepath=folder + "/physics.glb", **scene_mode)
bpy.ops.export_scene.gltf(filepath=folder + "/no_physics.glb", export_animations=False)
"""


@unittest.skipUnless(BLENDER, "SCENECONTRACT_BLENDER is not set")
class BlenderCompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        script = cls.tmp / "rig.py"
        script.write_text(SCRIPT, encoding="utf8")
        subprocess.run([BLENDER, "--background", "--factory-startup", "--python-exit-code", "2",
                        "--python", str(script), "--", cls.tmp.as_posix()], check=True, capture_output=True)

    def problems(self, name, scene="rig", **options):
        report = check_export(BLENDER, self.tmp / f"{scene}.blend", self.tmp / f"{name}.glb",
                              Path(tempfile.mkdtemp(dir=self.tmp)) / "out", **options)
        return report["verdict"], {n: r["problem"] for n, r in report["parts"].items() if r["problem"]}

    def test_default_export_loses_the_driven_part_and_the_modifier(self):
        self.assertEqual(self.problems("default"),
                         ("FAIL", {"Wheel": "out of place", "Ring": "different shape",
                                   "Rounded": "different shape", "Cable": "different shape"}))

    def test_scene_mode_keeps_motion_and_loses_the_modifier(self):
        lost = ["Ring", "Rounded", "Cable"]
        self.assertEqual(self.problems("scene"), ("FAIL", dict.fromkeys(lost, "different shape")))
        self.assertEqual(self.problems("scene", ignore=lost), ("PASS", {}))

    def test_right_settings_pass(self):
        self.assertEqual(self.problems("right", ignore=["Cable"]), ("PASS", {}))

    def test_cable_pulled_by_a_hook_is_seen(self):
        """glTF cannot store this bend, and Blender keeps reporting the cable's first bounds."""
        self.assertEqual(self.problems("right"), ("FAIL", {"Cable": "different shape"}))

    def test_physics_is_played_in_turn(self):
        self.assertEqual(self.problems("physics", "physics"), ("PASS", {}))
        self.assertEqual(self.problems("no_physics", "physics"), ("FAIL", {"Falling": "out of place"}))

    def test_command_line(self):
        with contextlib.redirect_stdout(io.StringIO()) as shown, contextlib.redirect_stderr(io.StringIO()):
            for name, code in (("right", 0), ("default", 1)):
                self.assertEqual(main([str(self.tmp / "rig.blend"), str(self.tmp / f"{name}.glb"), "--output",
                                       str(self.tmp / f"cli_{name}"), "--blender", BLENDER,
                                       "--ignore", "Cable"]), code)
            self.assertEqual(main([str(self.tmp / "rig.blend"), str(self.tmp / "right.glb"), "--output",
                                   str(self.tmp / "cli_none"), "--blender", BLENDER, "--ignore", "Nothing"]), 2)
        self.assertIn("4 of 4 parts match", shown.getvalue())
        self.assertEqual(len(json.loads((self.tmp / "cli_right/report.json").read_text("utf8"))["parts"]), 4)

    def test_wrong_files(self):
        with self.assertRaisesRegex(CheckError, "Expected a .glb"):
            check_export(BLENDER, self.tmp / "rig.blend", self.tmp / "none.glb", self.tmp / "x")


if __name__ == "__main__":
    unittest.main()
