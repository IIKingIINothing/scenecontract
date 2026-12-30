"""Build small scenes with one designed fault each, plus working twins.

Usage: blender --background --factory-startup --python examples/faults.py -- NEW_FOLDER
Also writes cases.json: the contract for each scene and the truth known from its construction.
"""
import json
from pathlib import Path
import sys

import bpy

CASES = []


def empty_scene(scale=1.0):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = scale


def box(name, at, size, parent=None, scale=1.0):
    """A box in metres, converted to the scene's own units."""
    x, y, z = (s / 2 / scale for s in size)
    corners = [(i, j, k) for i in (-x, x) for j in (-y, y) for k in (-z, z)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6),
                                   (0, 2, 6, 4), (1, 5, 7, 3)])
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = [c / scale for c in at]
    bpy.context.view_layer.update()
    if parent:
        attach(obj, parent)
    return obj


def attach(obj, parent):
    bpy.context.view_layer.update()
    obj.parent = parent
    obj.matrix_parent_inverse = parent.matrix_world.inverted()


def drive(obj, path, index, source, expression):
    """Drive one channel from the world X position of another object, called x."""
    driver = obj.driver_add(path, index).driver
    var = driver.variables.new()
    var.name, var.type = "x", "TRANSFORMS"
    var.targets[0].id, var.targets[0].transform_type = source, "LOC_X"
    driver.expression = expression


def parts(scale=1.0, offset=0.0, pull_parented=True):
    panel = box("Panel", (offset, 0, 1), (.8, .04, 1), scale=scale)
    pull = box("Pull", (offset + .3, -.05, 1), (.03, .03, .25),
               panel if pull_parented else None, scale)
    side = box("Side", (offset - 1, 0, 1), (.04, .5, 1), scale=scale)
    return panel, pull, side


def save(folder, name, broken, reason, follow=("Pull",), fixed=("Side",), control="Panel",
         edit="translate", axis="X", values=(0, .1, .2, .4), note=""):
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / f"{name}.blend"), check_existing=False)
    CASES.append({"name": name, "broken": broken, "reason": reason, "note": note, "contract": {
        "schema": "scenecontract/2", "behaviours": [{
            "name": name, "control": control, "edit": edit, "axis": axis, "values": list(values),
            "follow": list(follow), "fixed": list(fixed), "tolerance_m": 1e-5}]}})


def build(folder):
    empty_scene(); parts()
    save(folder, "slide_good", False, "Pull is parented to the panel")

    empty_scene(); panel, pull, side = parts(pull_parented=False)
    lag = pull.constraints.new("COPY_LOCATION")
    lag.target, lag.use_offset, lag.influence = panel, True, .9
    save(folder, "slide_lag", True, "A copy location constraint at 90 percent influence")

    empty_scene(); panel, pull, side = parts()
    drive(pull, "rotation_euler", 2, panel, "0.5 * x")
    save(folder, "slide_turns", True, "Pull keeps its place but turns as the panel slides")

    empty_scene(); panel, pull, side = parts()
    drive(pull, "scale", 2, panel, "1 + x")
    save(folder, "slide_stretches", True, "Pull keeps its place but grows as the panel slides")

    empty_scene(); panel, pull, side = parts()
    second = box("Pull B", (.3, -.05, .6), (.03, .03, .1))
    save(folder, "slide_second_pull", True, "A second pull was never attached",
         follow=("Pull", "Pull B"))

    empty_scene(); panel, pull, side = parts()
    attach(side, panel)
    save(folder, "side_dragged", True, "The fixed side is parented to the panel")

    empty_scene(); panel, pull, side = parts()
    stop = panel.constraints.new("LIMIT_LOCATION")
    stop.use_max_x, stop.max_x = True, .3
    save(folder, "panel_blocked", True, "A location limit stops the panel at 300 mm")

    for scale, tag in ((.001, "mm"), (.01, "cm")):
        empty_scene(scale); parts(scale)
        save(folder, f"slide_good_{tag}_units", False, f"Working scene, unit scale {scale}")
        empty_scene(scale); panel, pull, side = parts(scale, pull_parented=False)
        lag = pull.constraints.new("COPY_LOCATION")
        lag.target, lag.use_offset, lag.influence = panel, True, .9
        save(folder, f"slide_lag_{tag}_units", True, f"90 percent influence, unit scale {scale}")

    empty_scene(); panel, pull, side = parts()
    room = bpy.data.objects.new("Room", None)
    bpy.context.collection.objects.link(room)
    room.location, room.rotation_euler = (3, 2, 0), (0, 0, .5)
    bpy.context.view_layer.update()
    for obj in (panel, side):
        attach(obj, room)
    save(folder, "slide_good_parented", False, "The whole cabinet is parented to a turned room")

    for name, broken, how in (("hinge_good", False, "Pull is parented to the hinged door"),
                              ("hinge_pull_not_turning", True,
                               "Pull copies the position of a door marker and ignores its turn")):
        empty_scene()
        door = box("Panel", (0, 0, 1), (.8, .04, 1))
        door.data.transform(__import__("mathutils").Matrix.Translation((.4, 0, 0)))
        pull = box("Pull", (.7, -.05, 1), (.03, .03, .25), None if broken else door)
        box("Side", (-.05, .25, 1), (.04, .5, 1))
        if broken:
            marker = bpy.data.objects.new("Marker", None)
            bpy.context.collection.objects.link(marker)
            marker.location = pull.location
            attach(marker, door)
            pull.constraints.new("COPY_LOCATION").target = marker
        save(folder, name, broken, how, edit="rotate", axis="Z", values=(0, -15, -45, -90))

    # Simple arithmetic drivers run even with scripts off. A generator expression needs scripts.
    empty_scene(); panel, pull, side = parts()
    drive(side, "location", 0, panel, "-1 + sum(v for v in (x,)) * 0.5")
    save(folder, "scripted_side", True, "A scripted driver drags the fixed side",
         note="needs --trust-scripts")
    empty_scene(); panel, pull, side = parts(pull_parented=False)
    drive(pull, "location", 0, panel, "sum(v for v in (x, 0.3))")
    save(folder, "scripted_good", False, "A scripted driver keeps the pull attached",
         note="needs --trust-scripts")

    empty_scene(); parts(offset=2000)
    save(folder, "far_good", False, "Working scene placed 2 km from the origin")
    empty_scene(); panel, pull, side = parts(offset=2000, pull_parented=False)
    lag = pull.constraints.new("COPY_LOCATION")
    lag.target, lag.use_offset, lag.influence = panel, True, .9
    save(folder, "far_lag", True, "90 percent influence, 2 km from the origin")

    # Limits. These are broken, and this kind of check is expected to miss them.
    empty_scene(); panel, pull, side = parts()
    drive(pull, "delta_location", 1, panel, "-0.02 * max(0, 1 - abs(x - 0.31) / 0.005)")
    save(folder, "miss_narrow_dip", True, "Pull jumps 20 mm only between 305 and 315 mm",
         note="expected miss")
    empty_scene(); panel, pull, side = parts()
    pull.shape_key_add(name="Basis")
    grid = bpy.data.meshes.new("Dent")
    cube = [tuple(v.co) for v in pull.data.vertices]
    grid.from_pydata([*cube, (0, 0, 0)], [], [tuple(p.vertices) for p in pull.data.polygons])
    pull.shape_key_clear()
    pull.data = grid
    pull.shape_key_add(name="Basis")
    key = pull.shape_key_add(name="Dent")
    key.data[8].co = (.01, .01, .1)
    curve = key.driver_add("value").driver
    var = curve.variables.new()
    var.name, var.type = "x", "TRANSFORMS"
    var.targets[0].id, var.targets[0].transform_type = panel, "LOC_X"
    curve.expression = "x"
    save(folder, "miss_inner_shape", True, "An inner point moves without changing the bounds",
         note="expected miss")

    # Revision check: every part follows, yet the assembly moved between two saved versions.
    empty_scene(); panel, pull, side = parts()
    for obj in (panel, side):
        obj.location.z += .005
    save(folder, "rest_shift", True, "The whole assembly sits 5 mm higher than approved",
         note="needs --baseline from slide_good")


if __name__ == "__main__":
    target = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    target.mkdir(parents=True, exist_ok=False)
    build(target)
    (target / "cases.json").write_text(json.dumps(CASES, indent=1), encoding="utf8")
