"""Runs inside Blender. Moves the controls, records world points, saves nothing to the scene.

Usage: blender --background ... SCENE --python probe.py -- JOB.json MEASURED.json
"""
import json
from math import radians
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenecontract.scoring import direction  # noqa: E402

ARM = 0.1  # metres. Objects without geometry are measured at the origin and three arm tips


def points(obj, scale):
    box = [Vector(c) for c in obj.bound_box]
    if obj.type in {"CURVE", "SURFACE", "FONT"}:  # Blender does not refresh the bounds of a bent curve
        mesh = obj.to_mesh()
        if mesh and mesh.vertices:
            low, high = ([pick(v.co[k] for v in mesh.vertices) for k in range(3)] for pick in (min, max))
            box = [Vector((x, y, z)) for x in (low[0], high[0]) for y in (low[1], high[1])
                   for z in (low[2], high[2])]
        obj.to_mesh_clear()
    if obj.type == "EMPTY" or all(c == box[0] for c in box):
        box = [Vector(v) * ARM / scale for v in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
    return [[c * scale for c in obj.matrix_world @ p] for p in [Vector(), *box]]


def parents(obj, graph):
    """For each parent: its position, and its matrix joined with the stored parent inverse."""
    found = []
    while obj.parent:
        above = obj.parent.evaluated_get(graph).matrix_world
        found.append((above.translation.copy(), above @ obj.matrix_parent_inverse))
        obj = obj.parent
    return found


def chain(seen, scale):
    """The largest coordinate that adds rounding to a part from its parents, and how many do so.

    Blender places a child with the joined matrix. While that is the same in every pose, rounding
    from the parents above it shifts all poses alike and does no harm.
    """
    far, links = 0.0, 0
    for link in zip(*seen):
        still = all(joined == link[0][1] for _, joined in link)
        spots = [joined.translation for _, joined in link] + [at for at, _ in link if not still]
        far, links = max(far, *(abs(c) * scale for spot in spots for c in spot)), links + 1
        if still:
            break
    return far, links


def measure(b, scale):
    scene, layer = bpy.context.scene, bpy.context.view_layer
    names = [b["control"], *b["follow"], *b["fixed"]]
    objects = {}
    for name in names:
        found = [o for o in scene.objects if o.name == name]
        if len(found) != 1:
            raise ValueError(f"{b['name']}: expected one object named {name!r}, found {len(found)}")
        objects[name] = found[0]
    control = objects[b["control"]]
    if control.library:
        raise ValueError(f"{b['name']}: control {control.name!r} is linked from another file")

    above = {name: [] for name in names}

    def snapshot():
        layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        result = {}
        for name, obj in objects.items():
            evaluated = obj.evaluated_get(graph)
            if not evaluated.is_evaluated:
                raise ValueError(f"{b['name']}: Blender does not evaluate {name!r}. "
                                 "It may be disabled or in an excluded collection")
            result[name] = points(evaluated, scale)
            above[name].append(parents(obj, graph))
        return result

    initial = snapshot()
    start = control.matrix_world.copy()
    keep = {k: getattr(control, k).copy() for k in
            ("location", "rotation_euler", "rotation_quaternion", "scale")}
    angle = tuple(control.rotation_axis_angle)
    axis = Vector(direction(b["axis"]))

    def restore():
        for k, v in keep.items():
            setattr(control, k, v)
        control.rotation_axis_angle = angle

    poses = []
    for value in b["values"]:
        restore()
        if value and b["edit"] == "translate" and not control.parent:
            control.location += axis * (value / scale)
        elif value:
            if b["edit"] == "translate":
                step = Matrix.Translation(axis * (value / scale))
            else:
                here = Matrix.Translation(start.translation)
                step = here @ Matrix.Rotation(radians(value), 4, axis) @ here.inverted()
            control.matrix_world = step @ start
        poses.append(snapshot())
    restore()
    returned = snapshot()
    return {"name": b["name"], "initial": initial, "poses": poses, "returned": returned,
            "chains": {name: chain(seen, scale) for name, seen in above.items()}}


def main():
    job_path, out_path = sys.argv[sys.argv.index("--") + 1:]
    if not bpy.app.background:
        raise RuntimeError("Use a separate background process")
    job = json.loads(Path(job_path).read_text(encoding="utf8"))
    scale = bpy.context.scene.unit_settings.scale_length
    result = {"token": job["token"], "blender": bpy.app.version_string, "unit_scale": scale,
              "behaviours": [measure(b, scale) for b in job["contract"]["behaviours"]],
              "scripts_blocked": bool(bpy.app.autoexec_fail)}
    Path(out_path).write_text(json.dumps(result, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
