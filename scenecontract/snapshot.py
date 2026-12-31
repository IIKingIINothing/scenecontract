"""Runs inside Blender. Records where every visible part is while the scene plays. Saves nothing to it.

Given an exported .glb it also compares surfaces, so a change inside a part's bounds is seen.

Usage: blender --background ... SCENE --python snapshot.py -- JOB.json MEASURED.json
"""
import json
from pathlib import Path
import sys

import bpy
import numpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenecontract.delivery import read_glb  # noqa: E402

HISTORY = {"CLOTH", "DYNAMIC_PAINT", "FLUID", "NODES", "PARTICLE_SYSTEM", "SOFT_BODY"}
SAMPLES = 200  # points taken from each side when two surfaces are compared

def shape(evaluated, graph):
    """Bounds of the faces a viewer would see, in the part's own space. None if it has no faces."""
    mesh = evaluated.to_mesh(preserve_all_data_layers=False, depsgraph=graph)
    try:
        if not mesh or not mesh.polygons:
            return None
        points = numpy.empty(3 * len(mesh.vertices), numpy.float32)
        mesh.vertices.foreach_get("co", points)
        used = numpy.empty(len(mesh.loops), numpy.int32)
        mesh.loops.foreach_get("vertex_index", used)
        points = points.reshape(-1, 3)[numpy.unique(used)]
        return [points.min(0).tolist(), points.max(0).tolist()]
    finally:
        evaluated.to_mesh_clear()


def scene_surface(evaluated, graph):
    mesh = evaluated.to_mesh(preserve_all_data_layers=False, depsgraph=graph)
    try:
        mesh.calc_loop_triangles()
        points = numpy.empty(3 * len(mesh.vertices), numpy.float32)
        mesh.vertices.foreach_get("co", points)
        faces = numpy.empty(3 * len(mesh.loop_triangles), numpy.int32)
        mesh.loop_triangles.foreach_get("vertices", faces)
        return points.reshape(-1, 3), faces.reshape(-1, 3)
    finally:
        evaluated.to_mesh_clear()


def file_surfaces(path):
    """Points and triangles of each plainly stored, rigid part of the file, in Blender's axes, by name."""
    doc, blob = read_glb(path)
    kinds = {5121: numpy.uint8, 5123: numpy.uint16, 5125: numpy.uint32, 5126: numpy.float32}

    def read(index, width):
        accessor = doc["accessors"][index]
        view = doc["bufferViews"][accessor["bufferView"]]
        kind = numpy.dtype(kinds[accessor["componentType"]])
        if "sparse" in accessor or view.get("extensions") or accessor.get("normalized"):
            raise KeyError("stored in a form that is not read here")
        return numpy.ndarray((accessor["count"], width), kind, blob,
                             view.get("byteOffset", 0) + accessor.get("byteOffset", 0),
                             (view.get("byteStride", width * kind.itemsize), kind.itemsize))

    def surface(mesh):
        points, faces, count = [], [], 0
        for part in mesh["primitives"]:
            if part.get("mode", 4) < 4:
                continue
            if part.get("mode", 4) != 4 or "targets" in part:
                raise KeyError("strips and morph targets are not read here")
            x, y, z = read(part["attributes"]["POSITION"], 3).T
            points.append(numpy.stack([x, -z, y], 1))
            index = read(part["indices"], 1) if "indices" in part else numpy.arange(len(x))
            faces.append(index.reshape(-1, 3).astype(numpy.int64) + count)
            count += len(x)
        return numpy.concatenate(points), numpy.concatenate(faces)

    result, known = {}, {}
    for node in doc.get("nodes", []):
        if "mesh" in node and "skin" not in node and node.get("name"):
            try:
                if node["mesh"] not in known:
                    known[node["mesh"]] = surface(doc["meshes"][node["mesh"]])
                result[node["name"]] = known[node["mesh"]]
            except (KeyError, ValueError):  # compare() still judges it by its bounds
                continue
    return result


def gap(a, b):
    """Largest distance from sampled corners of either surface to the other one."""
    worst = 0.0
    for (points, faces), (others, triangles) in ((a, b), (b, a)):
        tree = BVHTree.FromPolygons(others.tolist(), triangles.tolist())
        used = numpy.unique(faces)
        for i in used[numpy.linspace(0, len(used) - 1, min(SAMPLES, len(used))).astype(int)]:
            found = tree.find_nearest(points[i].tolist())
            if found[3] is not None:
                worst = max(worst, found[3])
    return worst


def main():
    job_path, out_path = sys.argv[sys.argv.index("--") + 1:]
    if not bpy.app.background:
        raise RuntimeError("Use a separate background process")
    job = json.loads(Path(job_path).read_text(encoding="utf8"))
    scene = bpy.context.scene
    first, last = scene.frame_start, scene.frame_end
    count = min(job["frames"], last - first + 1)
    frames = sorted({round(first + (last - first) * i / max(1, count - 1)) for i in range(count)})
    wanted = set(frames)
    objects = [o for o in scene.objects if o.visible_get() and not o.hide_render
               and o.type in {"MESH", "CURVE", "SURFACE", "FONT", "META"}]
    parts, bounds, copies = {}, {}, 0
    surfaces = file_surfaces(job["export"]) if job.get("export") else {}
    # Physics is only right when every frame is played in turn, which is also how the exporter plays it
    in_turn = scene.rigidbody_world or any(m.type in HISTORY for o in scene.objects for m in o.modifiers)
    for frame in range(first, last + 1) if in_turn else frames:
        scene.frame_set(frame)
        if frame not in wanted:
            continue
        graph = bpy.context.evaluated_depsgraph_get()
        if frame == frames[0]:
            copies = sum(i.is_instance and i.object.name != i.parent.name
                         for i in graph.object_instances)
        for obj in objects:
            evaluated = obj.evaluated_get(graph)
            outline = [c for corner in evaluated.bound_box for c in corner]
            if obj.name not in parts:
                parts[obj.name] = {"matrices": [], "boxes": []}
            part = parts[obj.name]
            old = bounds.get(obj.name)
            size = max(map(abs, outline))
            # Blender does not refresh the bounds of a bent curve, so only a mesh may skip measuring
            if old is None or obj.type != "MESH" or max(abs(a - b) for a, b in zip(old, outline)) > 1e-5 * size:
                part["boxes"].append(shape(evaluated, graph))
                bounds[obj.name] = outline
            else:
                part["boxes"].append(part["boxes"][-1])
            if frame == frames[0] and obj.name in surfaces and part["boxes"][0]:
                part["surface_gap"] = gap(scene_surface(evaluated, graph), surfaces[obj.name])
            part["matrices"].append([list(row) for row in evaluated.matrix_world][:3])
    result = {"token": job["token"], "blender": bpy.app.version_string,
              "unit_scale": scene.unit_settings.scale_length,
              "fps": scene.render.fps / scene.render.fps_base, "frames": frames, "parts": parts,
              "instanced_copies": copies, "scripts_blocked": bool(bpy.app.autoexec_fail)}
    Path(out_path).write_text(json.dumps(result, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
