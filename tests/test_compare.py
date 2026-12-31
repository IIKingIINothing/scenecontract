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
from scenecontract.compare import _unit_mistake, compare
from scenecontract.delivery import read_glb
from scenecontract.report import write_comparison
from tests.test_delivery import HALF, TURN, rewrite, write

BLENDER = os.environ.get("SCENECONTRACT_BLENDER")
BOX = [[0, -.1, 0], [.2, 0, .1]]  # the box in test_delivery.write, in Blender axes


def place(x=0, y=0, z=0):
    return [[1, 0, 0, x], [0, 1, 0, y], [0, 0, 1, z]]


def scene(door, pull, scale=1.0, box=BOX, **extra):
    """A door and a pull, one pose per second, like the files made by write()."""
    return {"unit_scale": scale, "fps": 1, "frames": list(range(len(door))), "instanced_copies": 0,
            "parts": {"Door": {"matrices": door, "boxes": [box] * len(door), "surface_gap": 0},
                      "Pull": {"matrices": pull, "boxes": [box] * len(pull), "surface_gap": 0}, **extra}}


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

    def test_far_parent_of_a_near_part(self):
        """The door is right where the scene shows it, but hangs under a node 1 km away."""
        def verdict(error, tolerance):
            write(self.tmp / "a.glb", [(0, "translation", [(-1000, 0, 0), (-999, 0, 0)])], parented=True)
            rewrite(self.tmp / "a.glb", lambda doc: doc["nodes"].append(
                {"name": "Site", "translation": [1000, 0, 0], "children": [0]}))
            seen = scene([place(error), place(1 + error)], [place(1 + error), place(2 + error)])
            return compare(self.tmp / "a.glb", seen, tolerance)["verdict"]
        self.assertEqual(verdict(3e-4, 1e-5), "INCONCLUSIVE")
        self.assertEqual(verdict(.01, 1e-5), "FAIL")
        self.assertEqual(verdict(3e-4, .01), "PASS")

    def test_positions_that_are_not_numbers_never_pass(self):
        for bad in ((float("nan"), 0, 0), (0, float("inf"), 0)):
            report = self.run_compare(scene(*MOVED), [(0, "translation", [(0, 0, 0), bad])], parented=True)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertEqual(report["findings"][0],
                             "2 of 2 parts are stored with positions that are not numbers: Door, Pull")
            json.dumps(report, allow_nan=False)
        report = self.run_compare(scene(*MOVED, Pull={**scene(*MOVED)["parts"]["Pull"], "surface_gap": None}),
                                  parented=True)
        self.assertEqual(report["parts"]["Pull"]["problem"], "not numbers")

    def test_surface_that_was_not_compared_gives_no_pass(self):
        for change in ({"surface_gap": None}, {"surface_whole": False}):
            seen = scene(*MOVED)
            seen["parts"]["Door"].update(change)
            if change.get("surface_gap", 0) is None:
                del seen["parts"]["Door"]["surface_gap"]
            report = self.run_compare(seen, parented=True)
            self.assertEqual((report["verdict"], report["parts"]["Door"]["verdict"]), ("INCONCLUSIVE",) * 2)

    def test_a_far_frame_too_noisy_to_judge_gives_no_pass(self):
        moves = [(0, "translation", [(.0008, 0, 0), (5000.0005, 0, 0)])]
        report = self.run_compare(scene([place(), place(5000)], [place(1)] * 2), moves)
        self.assertEqual(report["parts"]["Door"]["verdict"], "INCONCLUSIVE")

    def test_missing_part_and_part_without_shape(self):
        extra = {"matrices": [place()] * 2, "boxes": [BOX] * 2}
        report = self.run_compare(scene(*MOVED, Knob=extra, Frame=extra), parented=True)
        self.assertIn("1 of 4 parts are not in the file: Knob", report["findings"])
        self.assertIn("1 of 4 parts are in the file without any shape: Frame", report["findings"])

    def test_one_missing_or_empty_part_is_enough_to_fail(self):
        for name, problem in (("Knob", "missing"), ("Frame", "no shape")):
            extra = {name: {"matrices": [place()] * 2, "boxes": [BOX] * 2}}
            report = self.run_compare(scene(*MOVED, **extra), parented=True)
            self.assertEqual((report["verdict"], report["parts"][name]["problem"]), ("FAIL", problem))

    def test_parts_that_cannot_be_measured_give_no_pass(self):
        def twice(doc):
            doc["nodes"][2].update(name="Pull", mesh=0)

        def skeleton(doc):
            doc["nodes"][1]["skin"] = 0

        def morph(doc):
            primitive = doc["meshes"][0]["primitives"][0]
            doc["meshes"].append({"primitives": [{**primitive, "targets": [{}]}]})
            doc["nodes"][1]["mesh"] = 1
        for change, words in ((twice, "used twice"), (skeleton, "by a skeleton"), (morph, "morph targets")):
            write(self.tmp / "a.glb", SLIDE, parented=True)
            rewrite(self.tmp / "a.glb", change)
            report = compare(self.tmp / "a.glb", scene(*MOVED))
            self.assertEqual((report["verdict"], report["parts"]["Door"]["verdict"],
                              report["parts"]["Pull"]["verdict"]), ("INCONCLUSIVE", "PASS", "INCONCLUSIVE"))
            self.assertIn(words, report["parts"]["Pull"]["problem"])

    def test_part_wins_over_a_bone_of_the_same_name(self):
        write(self.tmp / "a.glb", SLIDE, parented=True)
        rewrite(self.tmp / "a.glb", lambda doc: doc["nodes"][2].update(name="Pull"))
        self.assertEqual(compare(self.tmp / "a.glb", scene(*MOVED))["verdict"], "PASS")

    def test_origin_is_measured_where_it_is(self):
        """A turn too small to matter at the part itself, though it would 1 m away."""
        turn = [[1, -.0005, 0, 0], [.0005, 1, 0, 0], [0, 0, 1, 0]]
        write(self.tmp / "a.glb", SLIDE)
        report = compare(self.tmp / "a.glb", scene([turn, place(1)], [place(1)] * 2), tolerance=.0003)
        self.assertEqual(report["parts"]["Door"]["verdict"], "PASS")

    def test_scene_in_other_units(self):
        """A scene in millimetres, exported at its real size, with errors below and above 1 mm."""
        def mm(x):
            return place(1000 * x)
        big = [[1000 * c for c in p] for p in BOX]
        write(self.tmp / "a.glb", SLIDE, parented=True)

        def run(tolerance=.001, box=big, gap=0, slide=1):
            seen = scene([mm(0), mm(slide)], [mm(1), mm(1 + slide)], scale=.001, box=box)
            seen["parts"]["Pull"]["surface_gap"] = gap
            return compare(self.tmp / "a.glb", seen, tolerance)["parts"]["Pull"]

        def metres(doc):
            doc["nodes"][0]["scale"] = [.001] * 3
            doc["nodes"][1]["translation"] = [1000, 0, 0]
            for a in doc["accessors"]:
                if "max" in a:
                    a["max"] = [1000 * c for c in a["max"]]
        rewrite(self.tmp / "a.glb", metres)
        self.assertEqual((run()["verdict"], run(gap=.5)["verdict"]), ("PASS", "PASS"))
        self.assertEqual(run(gap=2)["problem"], "different shape")
        self.assertAlmostEqual(run(gap=2)["shape_error_m"], .002)
        self.assertAlmostEqual(run(box=[big[0], [200, 0, 102]])["shape_error_m"], .002)
        self.assertEqual(run(tolerance=1e-7)["verdict"], "INCONCLUSIVE")
        still = scene([mm(0), mm(.0005)], [mm(1), mm(1.0005)], scale=.001, box=big)
        self.assertEqual(compare(self.tmp / "a.glb", still)["moving_parts"], 0)

    def test_surface_gap_grows_with_the_part(self):
        """The gap is measured in the part's own units, and this part is shown at three times its size."""
        large = [[3, 0, 0, 0], [0, 3, 0, 0], [0, 0, 3, 0]]
        seen = scene([large] * 2, [place(1)] * 2)
        seen["parts"]["Door"]["surface_gap"] = .0005
        write(self.tmp / "a.glb", [(0, "scale", [(3, 3, 3)] * 2)])
        door = compare(self.tmp / "a.glb", seen)["parts"]["Door"]
        self.assertEqual((door["problem"], round(door["shape_error_m"], 6)), ("different shape", .0015))

    def test_late_change_of_shape(self):
        for late, verdict in (([.0009, 1, True], "PASS"), ([.004, 1, True], "FAIL"),
                              ([0.0, 1, False], "INCONCLUSIVE")):
            seen = scene(*MOVED)
            seen["parts"]["Pull"]["late_gap"] = late
            report = self.run_compare(seen, parented=True)
            self.assertEqual(report["verdict"], verdict)
            if verdict == "FAIL":
                self.assertEqual(report["findings"], ["1 of 2 parts change shape in the scene and stay rigid in "
                                                      "the file. First seen: Pull, 4.00 mm at frame 1"])

    def test_unit_mistakes(self):
        for ratio, scale, found in ((1000, .001, 1000), (7, 1 / 7, 7), (39.37, 1, 1 / .0254), (.0254, 1, .0254),
                                    (3.28, 1, 1 / .3048), (100, 1, 100), (1.5, 1, 1), (18, 1, 1), (1.03, 1, 1)):
            self.assertAlmostEqual(_unit_mistake(ratio, scale), found, msg=str(ratio))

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
import bmesh, bpy, sys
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

bpy.ops.wm.read_factory_settings(use_empty=True)
grid = box("Grid", (0, 0, 0))
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.subdivide(number_cuts=3)
bpy.ops.object.mode_set(mode="OBJECT")
grid.data.vertices[8].co *= 1.1  # bends the squares around it
bpy.ops.wm.save_as_mainfile(filepath=folder + "/grid.blend")
bpy.ops.export_scene.gltf(filepath=folder + "/grid.glb")
bpy.ops.export_scene.gltf(filepath=folder + "/packed.glb", export_draco_mesh_compression_enable=True)
whole = grid.data.copy()
tidy = bmesh.new()
tidy.from_mesh(whole)
bmesh.ops.triangulate(tidy, faces=tidy.faces, quad_method="SHORT_EDGE")
tidy.to_mesh(grid.data)
bpy.ops.export_scene.gltf(filepath=folder + "/triangles.glb")
for count in (1, 2):  # every corner point stays, because the neighbours still use it
    cut = bmesh.new()
    cut.from_mesh(whole)
    inner = [f for f in cut.faces if max(abs(c) for c in f.calc_center_median()) > .09
             and sorted(abs(c) for c in f.calc_center_median())[1] < .06][:count]
    bmesh.ops.delete(cut, geom=inner, context="FACES_ONLY")
    cut.to_mesh(grid.data)
    bpy.ops.export_scene.gltf(filepath=folder + f"/hole{count}.glb")

# Plates that change after the first frame while their rim keeps the bounds the same
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.frame_start, scene.frame_end = 1, 11
def plate(name, x, change=None):
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=16, y_subdivisions=16, size=1, location=(x, 0, 0))
    obj = bpy.context.object
    obj.name = name
    for v in obj.data.vertices:
        v.co.z = -.03 if max(map(abs, v.co)) > .499 else 0
    if change:
        obj.shape_key_add(name="Basis")
        key = obj.shape_key_add(name="Late")
        for v, k in zip(obj.data.vertices, key.data):
            weight = max(0, 1 - (v.co.x ** 2 + v.co.y ** 2) / .09)
            k.co = [c + weight * d for c, d in zip(v.co, change)]
        for frame, value in ((1, 0), (6, 0), (11, 1)):
            key.value = value
            key.keyframe_insert("value", frame=frame)
    return obj
plate("Dented", 0, (0, 0, -.005))
plate("Shallow", 2, (0, 0, -.0008))
plate("Slid", 4, (.03, .01, 0))  # corners slide inside a flat face, so nothing looks different
plate("Squashed", 6, (0, 0, -.005)).scale.z = .1
plate("Stretched", 8, (0, 0, -.0005)).scale.z = 10
finer = plate("Finer", 10)
for v in finer.data.vertices:
    v.co.z = 0
finer = finer.modifiers.new("Finer", "SUBSURF")  # more corners on the same surface
finer.subdivision_type = "SIMPLE"
for frame, levels in ((1, 1), (11, 2)):
    finer.levels = levels
    finer.keyframe_insert("levels", frame=frame)
emptied = plate("Emptied", 12)  # one face goes and every corner stays
nodes = bpy.data.node_groups.new("Lose a face", "GeometryNodeTree")
nodes.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
nodes.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
start, end = nodes.nodes.new("NodeGroupInput"), nodes.nodes.new("NodeGroupOutput")
lose, index = nodes.nodes.new("GeometryNodeDeleteGeometry"), nodes.nodes.new("GeometryNodeInputIndex")
lose.domain, lose.mode = "FACE", "ONLY_FACE"
same = nodes.nodes.new("FunctionNodeCompare")
same.data_type, same.operation = "INT", "EQUAL"
nodes.links.new(index.outputs[0], next(s for s in same.inputs if s.enabled and s.name == "A"))
number = next(s for s in same.inputs if s.enabled and s.name == "B")
for frame, value in ((1, -1), (6, 120)):
    number.default_value = value
    number.keyframe_insert("default_value", frame=frame)
for curve in nodes.animation_data.action.layers[0].strips[0].channelbags[0].fcurves:
    for key in curve.keyframe_points:
        key.interpolation = "CONSTANT"
nodes.links.new(same.outputs[0], lose.inputs["Selection"])
nodes.links.new(start.outputs[0], lose.inputs["Geometry"])
nodes.links.new(lose.outputs[0], end.inputs[0])
emptied.modifiers.new("Lose", "NODES").node_group = nodes
growing = plate("Growing", 14)
for frame, size in ((1, 1), (6, 3), (11, 0)):
    growing.scale = (size, size, size)
    growing.keyframe_insert("scale", frame=frame)
scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=folder + "/late.blend")
bpy.ops.export_scene.gltf(filepath=folder + "/late.glb", export_apply=True, export_morph=False, **scene_mode)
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

    def test_physics_that_is_not_baked_is_mentioned(self):
        for scene, expected in (("physics", 1), ("rig", 0)):
            report = check_export(BLENDER, self.tmp / f"{scene}.blend", self.tmp / "right.glb",
                                  self.tmp / f"note_{scene}", ignore=[])
            self.assertEqual(sum("not baked" in w for w in report["warnings"]), expected)

    def test_missing_faces_are_seen_when_every_corner_is_there(self):
        self.assertEqual(self.problems("grid", "grid"), ("PASS", {}))
        for name in ("hole1", "hole2"):
            self.assertEqual(self.problems(name, "grid"), ("FAIL", {"Grid": "different shape"}))

    def test_changes_of_shape_after_the_first_frame(self):
        self.assertEqual(self.problems("late", "late"), (
            "FAIL", dict.fromkeys(("Dented", "Emptied", "Stretched"), "changes shape")))

    def test_compressed_surface_gives_no_pass(self):
        self.assertEqual(self.problems("packed", "grid"), (
            "INCONCLUSIVE", {"Grid": "its surface is stored in a form that is not read"}))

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
