"""Reading OpenUSD files. Skipped without usd-core; the last group also needs Blender."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from scenecontract.cli import check_export
from scenecontract.compare import compare
from tests.test_compare import BLENDER, MOVED, SCRIPT, place, scene

try:
    from pxr import Gf, Sdf, Usd, UsdGeom, UsdSkel, Vt
except ImportError:
    Usd = None

FACES = [0, 1, 3, 2, 4, 6, 7, 5, 0, 4, 5, 1, 2, 3, 7, 6, 0, 2, 6, 4, 1, 5, 7, 3]
POINTS = [(x, y, z) for x in (0, .2) for y in (-.1, 0) for z in (0, .1)]


@unittest.skipIf(Usd is None, "usd-core is not installed")
class UsdTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name, "a.usda")

    def write(self, door=(0, 1), pull=(1, 2), points=POINTS, change=lambda stage: None):
        stage = Usd.Stage.CreateNew(str(self.path))
        stage.SetTimeCodesPerSecond(1)
        UsdGeom.SetStageUpAxis(stage, "Z")
        UsdGeom.SetStageMetersPerUnit(stage, 1)
        for name, xs in (("Door", door), ("Pull", pull)):
            mesh = UsdGeom.Mesh.Define(stage, f"/{name}")
            mesh.CreatePointsAttr(Vt.Vec3fArray([Gf.Vec3f(*p) for p in points]))
            mesh.CreateFaceVertexCountsAttr([4] * 6)
            mesh.CreateFaceVertexIndicesAttr(FACES)
            mesh.CreateSubdivisionSchemeAttr("none")
            move = mesh.AddTranslateOp()
            for t, x in enumerate(xs):
                move.Set(Gf.Vec3d(x, 0, 0), t)
        change(stage)
        stage.Save()
        return compare(self.path, scene(*MOVED))

    def test_match(self):
        self.assertEqual((r := self.write())["verdict"], "PASS", r["findings"])

    def test_part_left_behind(self):
        report = self.write(pull=(1, 1))
        self.assertEqual(report["verdict"], "FAIL")
        self.assertIn("1 of 2 parts are out of place. Worst: Pull, 1000.00 mm at frame 1", report["findings"])

    def test_small_drift_above_and_below_the_limit(self):
        self.assertEqual(self.write(pull=(1, 2.002))["verdict"], "FAIL")
        self.assertEqual(self.write(pull=(1, 2.0002))["verdict"], "PASS")

    def test_wrong_unit(self):
        report = self.write(change=lambda s: UsdGeom.SetStageMetersPerUnit(s, .01))
        self.assertIn("The file is 100 times smaller than its real size", report["findings"])

    def test_missing_hidden_and_reshaped(self):
        report = self.write(change=lambda s: s.RemovePrim("/Pull"))
        self.assertEqual(report["parts"]["Pull"]["problem"], "missing")
        report = self.write(change=lambda s: UsdGeom.Mesh.Get(s, "/Pull").MakeInvisible())
        self.assertEqual(report["parts"]["Pull"]["problem"], "no shape")
        report = self.write(points=[(x * 2, y, z) for x, y, z in POINTS])
        self.assertEqual(report["parts"]["Pull"]["problem"], "different shape")

    def test_shape_that_changes_over_time_is_not_judged(self):
        def bend(stage):
            attr = UsdGeom.Mesh.Get(stage, "/Pull").GetPointsAttr()
            for t in (0, 1):
                attr.Set(Vt.Vec3fArray([Gf.Vec3f(x * (1 + t), y, z) for x, y, z in POINTS]), t)
        self.assertEqual(self.write(change=bend)["verdict"], "INCONCLUSIVE")

    def test_no_animation(self):
        report = self.write(change=lambda s: [UsdGeom.Mesh.Get(s, p).GetPrim().GetAttribute("xformOp:translate").Clear()
                                              for p in ("/Door", "/Pull")])
        self.assertEqual(report["findings"][0], "The file has no animation. 2 parts move in the scene")

    def pull(self, stage):
        return UsdGeom.Mesh.Get(stage, "/Pull")

    def test_smoothed_shown_and_hidden_or_moved_inside(self):
        """Each of these draws something other than the stored faces standing still in the part."""
        def smooth(stage):
            self.pull(stage).GetSubdivisionSchemeAttr().Clear()  # the standard then says Catmull-Clark

        def blink(stage):
            for t, state in enumerate(("inherited", "invisible")):
                self.pull(stage).CreateVisibilityAttr().Set(state, t)

        def skin(stage):
            UsdSkel.BindingAPI(self.pull(stage)).CreateJointIndicesPrimvar(False, 1).Set([0] * 8)

        def corners(stage):
            self.pull(stage).GetFaceVertexIndicesAttr().Set([99, *FACES[1:]])
        for change, text in ((smooth, "smooth"), (blink, "hidden"), (skin, "skeleton"), (corners, "fit its points")):
            with self.subTest(change=change.__name__):
                report = self.write(change=change)
                self.assertEqual(report["verdict"], "INCONCLUSIVE")
                self.assertIn(text, report["parts"]["Pull"]["problem"])

    def test_shape_that_ignores_its_part_is_not_judged(self):
        """The part moves in the file, but its shape is told to ignore every transform above it."""
        def detach(stage):
            part = UsdGeom.Xform.Define(stage, "/Part")
            part.GetPrim().CreateAttribute("userProperties:blender:object_name", Sdf.ValueTypeNames.String).Set("Pull")
            move = part.AddTranslateOp()
            for t, x in enumerate((1, 2)):
                move.Set(Gf.Vec3d(x, 0, 0), t)
            Sdf.CopySpec(stage.GetRootLayer(), "/Pull", stage.GetRootLayer(), "/Part/Shape")
            stage.RemovePrim("/Pull")
            shape = UsdGeom.Mesh.Get(stage, "/Part/Shape")
            shape.GetPrim().RemoveProperty("xformOp:translate")
            shape.ClearXformOpOrder()
            if ignore:
                shape.AddTranslateOp().Set(Gf.Vec3d(1, 0, 0))
                shape.SetResetXformStack(True)
        for ignore, verdict in ((False, "PASS"), (True, "INCONCLUSIVE")):
            self.assertEqual(self.write(change=detach)["parts"]["Pull"]["verdict"], verdict)

    def test_key_times_rounded_to_32_bits(self):
        """A far part on a turning parent, read a hair before the last key."""
        from scenecontract.usd import UsdDelivery
        end = float(Gf.Vec3f(250 / 24)[0])
        self.assertGreater(end, 250 / 24)

        def orbit(stage):
            hub = UsdGeom.Xform.Define(stage, "/Hub").AddOrientOp()
            hub.Set(Gf.Quatf(0.99355990, 0, 0, -0.11330817), 10.375)
            hub.Set(Gf.Quatf(1, 0, 0, 7.15e-8), end)
            UsdGeom.Xform.Define(stage, "/Hub/Far").AddTranslateOp().Set(Gf.Vec3d(50, 0, 0))
        self.write(change=orbit)
        file = UsdDelivery(self.path)
        at = file.worlds({}, 250 / 24)(file.stage.GetPrimAtPath("/Hub/Far"))
        self.assertLess(abs(at[1][3]), 1e-4)

    def test_positions_that_are_not_numbers(self):
        report = self.write(pull=(1, float("nan")))
        self.assertEqual(report["parts"]["Pull"]["problem"], "not numbers")
        report = self.write(change=lambda s: self.pull(s).GetPointsAttr().Set([(float("nan"),) * 3, *POINTS[1:]]))
        self.assertEqual(report["parts"]["Pull"]["problem"], "not numbers")

    def test_name_used_twice(self):
        def twin(stage):
            UsdGeom.Xform.Define(stage, "/Room")
            Sdf.CopySpec(stage.GetRootLayer(), "/Pull", stage.GetRootLayer(), "/Room/Pull")
        report = self.write(change=twin)
        self.assertIn("twice", report["parts"]["Pull"]["problem"])

    def write_y_up(self, pull=(1, 2), wrong=False, path="/World/{}/mesh".format, shared=False):
        """As glTF converters write: Y up stage, Y up parts, shapes in a group that has the part's name."""
        stage = Usd.Stage.CreateNew(str(self.path))
        stage.SetTimeCodesPerSecond(1)
        UsdGeom.SetStageUpAxis(stage, "Y")
        UsdGeom.SetStageMetersPerUnit(stage, 1)
        for name, xs in (("Door", (0, 1)), ("Pull", pull)):
            group = UsdGeom.Xform.Define(stage, f"/World/{name}")
            mesh = UsdGeom.Mesh.Define(stage, path(name))
            mesh.CreatePointsAttr([Gf.Vec3f(x, z, -y) for x, y, z in POINTS])
            mesh.CreateFaceVertexCountsAttr([4] * 6)
            mesh.CreateFaceVertexIndicesAttr(FACES)
            mesh.CreateSubdivisionSchemeAttr("none")
            if shared:  # only prims that refer to something can be instances
                holder = UsdGeom.Xform.Define(stage, f"/Shapes/of_{name}")
                Sdf.CopySpec(stage.GetRootLayer(), mesh.GetPath(), stage.GetRootLayer(),
                             holder.GetPath().AppendChild(mesh.GetPrim().GetName()))
                stage.RemovePrim(f"/World/{name}/Shared")
                place = UsdGeom.Xform.Define(stage, f"/World/{name}/Shared").GetPrim()
                place.GetReferences().AddInternalReference(holder.GetPath())
                place.SetInstanceable(True)
            move = group.AddTranslateOp()
            for t, x in enumerate(xs):
                move.Set(Gf.Vec3d(x, 0, 0), t)
            if wrong and name == "Pull":
                group.AddRotateXOp().Set(90)
        stage.Save()
        return compare(self.path, scene(*MOVED))

    def test_y_up_parts_from_other_programs(self):
        report = self.write_y_up()
        self.assertEqual(report["verdict"], "PASS", report["findings"])
        self.assertEqual(self.write_y_up(pull=(1, 1))["parts"]["Pull"]["problem"], "out of place")
        report = self.write_y_up(wrong=True)
        self.assertEqual((report["parts"]["Door"]["problem"], report["parts"]["Pull"]["problem"]), (None, "out of place"))

    def test_shared_shapes_and_mesh_names_that_belong_to_other_parts(self):
        def path(name):  # each mesh carries the name of the other part, inside a holder that may be shared
            return f"/World/{name}/Shared/{'Pull' if name == 'Door' else 'Door'}"
        self.assertEqual(self.write_y_up(path=path, shared=True)["verdict"], "PASS")
        self.assertEqual(self.write_y_up(path=path, shared=True, pull=(1, 1))["parts"]["Pull"]["problem"], "out of place")

    def test_missing_reference_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "could not be loaded"):
            self.write(change=lambda s: s.GetPrimAtPath("/Pull").GetReferences().AddReference("./gone.usda"))


EXPORT = """
e = bpy.ops.wm.usd_export
e(filepath=folder + "/default.usdc")
for name, more in (("right.usdc", {}), ("right.usda", {}), ("right.usdz", {}),
                   ("cm.usda", {"convert_scene_units": "CENTIMETERS"}),
                   ("names.usda", {"export_custom_properties": False}),
                   ("merged.usda", {"merge_parent_xform": True}),
                   ("yup.usda", {"convert_orientation": True, "export_global_up_selection": "Y",
                                 "export_global_forward_selection": "NEGATIVE_Z"})):
    e(filepath=folder + "/" + name, export_animation=True, **more)
"""

GRID = """
import bmesh
bpy.ops.wm.read_factory_settings(use_empty=True)
grid = box("Grid", (0, 0, 0))
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.subdivide(number_cuts=3)
bpy.ops.object.mode_set(mode="OBJECT")
grid.data.vertices[8].co *= 1.1  # bends the squares around it
bpy.ops.wm.save_as_mainfile(filepath=folder + "/grid.blend")
e(filepath=folder + "/grid.usdc")
cut = bmesh.new()
cut.from_mesh(grid.data)
inner = [f for f in cut.faces if max(abs(c) for c in f.calc_center_median()) > .09
         and sorted(abs(c) for c in f.calc_center_median())[1] < .06][:1]
bmesh.ops.delete(cut, geom=inner, context="FACES_ONLY")
cut.to_mesh(grid.data)
e(filepath=folder + "/hole.usdc")
"""

LATE = """
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 11
for name, x, depth in (("Dented", 0, .005), ("Shallow", 2, .0008), ("Still", 4, 0)):
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=8, size=1, location=(x, 0, 0))
    plate = bpy.context.object
    plate.name = name
    for v in plate.data.vertices:
        v.co.z = -.03 if max(map(abs, v.co)) > .49 else 0  # the rim keeps the bounds the same
    if depth:
        plate.shape_key_add(name="Basis")
        key = plate.shape_key_add(name="Late")
        for v, k in zip(plate.data.vertices, key.data):
            k.co.z = v.co.z - depth * (max(map(abs, v.co)) < .2)
        for frame, value in ((1, 0), (6, 0), (11, 1)):
            key.value = value
            key.keyframe_insert("value", frame=frame)
bpy.context.scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=folder + "/late.blend")
e(filepath=folder + "/late.usda", export_shapekeys=False)
"""


@unittest.skipUnless(BLENDER and Usd, "needs usd-core and SCENECONTRACT_BLENDER")
class BlenderUsdTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.tmp = Path(tmp.name).resolve()
        script = cls.tmp / "rig.py"
        rig = SCRIPT.split("\n\nbpy.ops.wm.read_factory_settings", 1)[0]  # the first of its scenes
        script.write_text(rig + EXPORT + GRID + LATE, encoding="utf8")
        subprocess.run([BLENDER, "--background", "--factory-startup", "--python-exit-code", "2",
                        "--python", str(script), "--", cls.tmp.as_posix()], check=True, capture_output=True)

    def problems(self, name, scene="rig", **options):
        report = check_export(BLENDER, self.tmp / f"{scene}.blend", self.tmp / name,
                              Path(tempfile.mkdtemp(dir=self.tmp)) / "out", **options)
        return report["verdict"], {n: r["problem"] for n, r in report["parts"].items() if r["problem"]}

    def test_exports_with_animation_pass(self):
        for name in ("right.usdc", "right.usda", "right.usdz", "cm.usda", "names.usda", "yup.usda"):
            with self.subTest(name=name):
                self.assertEqual(self.problems(name, ignore=["Cable"]), ("PASS", {}))
        # Blender writes the bent cable twice, as curves, so it is not judged
        self.assertEqual(self.problems("right.usdc")[0], "INCONCLUSIVE")

    def test_missing_faces_are_seen_when_every_corner_is_there(self):
        self.assertEqual(self.problems("grid.usdc", "grid"), ("PASS", {}))
        self.assertEqual(self.problems("hole.usdc", "grid"), ("FAIL", {"Grid": "different shape"}))

    def test_changes_of_shape_after_the_first_frame(self):
        self.assertEqual(self.problems("late.usda", "late"), ("FAIL", {"Dented": "changes shape"}))
        stage = Usd.Stage.Open(str(self.tmp / "late.usda"))
        for prim in stage.Traverse():  # now each part has Y up axes of its own, as glTF converters write
            if prim.IsA(UsdGeom.Mesh):
                points = UsdGeom.Mesh(prim).GetPointsAttr()
                points.Set([Gf.Vec3f(x, z, -y) for x, y, z in points.Get()])
                UsdGeom.Xformable(prim.GetParent()).AddRotateXOp(opSuffix="axes").Set(90)
        stage.Export(str(self.tmp / "late_turned.usda"))
        self.assertEqual(self.problems("late_turned.usda", "late"), ("FAIL", {"Dented": "changes shape"}))

    def test_default_export_has_no_animation(self):
        verdict, problems = self.problems("default.usdc", ignore=["Cable"])
        self.assertEqual((verdict, problems["Wheel"]), ("FAIL", "out of place"))

    def test_merged_export_loses_the_shape_of_moving_parts(self):
        """Blender 5.2.6 writes them as Xform prims that hold mesh data, so no viewer draws them."""
        self.assertEqual(self.problems("merged.usda", ignore=["Cable"]), ("FAIL", {"\u81c2 Arm": "no shape", "Wheel": "no shape"}))


if __name__ == "__main__":
    unittest.main()
