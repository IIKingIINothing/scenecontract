"""Runs inside Blender. Records where every visible part is while the scene plays. Saves nothing to it.

Given an exported .glb or USD file it also compares surfaces, so a change inside a part's bounds is seen.

Usage: blender --background ... SCENE --python snapshot.py -- JOB.json MEASURED.json
"""
import itertools
import json
from pathlib import Path
import sys

import bpy
import numpy
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scenecontract.compare import find_parts  # noqa: E402
from scenecontract.delivery import read_glb  # noqa: E402
from scenecontract.usd import ENDINGS, UsdDelivery  # noqa: E402

HISTORY = {"CLOTH", "DYNAMIC_PAINT", "FLUID", "NODES", "PARTICLE_SYSTEM", "SOFT_BODY"}
DENSE = 20000  # most triangles searched one by one on each side when two surfaces differ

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
            except (KeyError, ValueError):  # compare() then gives the part no PASS
                continue
    return result


def usd_surfaces(path, names):
    """The same for a USD file, read with the library Blender brings along."""
    file, result = UsdDelivery(path), {}
    index, _ = find_parts(file, names)
    for name in names:
        try:
            if name not in index or file.unmeasured(index[name]):
                continue
            points, faces = file.surface(index[name])
            points = numpy.array(points, numpy.float32).reshape(-1, 3)
            if not numpy.isfinite(points).all():
                result[name] = points, numpy.empty((0, 3), numpy.int64)
                continue
            mesh = bpy.data.meshes.new("")  # Blender cuts the faces into triangles as it does for the scene
            mesh.from_pydata(points.tolist(), [], faces)
            mesh.calc_loop_triangles()
            cut = numpy.empty(3 * len(mesh.loop_triangles), numpy.int32)
            mesh.loop_triangles.foreach_get("vertices", cut)
            bpy.data.meshes.remove(mesh)
            result[name] = points, cut.reshape(-1, 3).astype(numpy.int64)
        except ValueError:  # compare() then gives the part no PASS
            continue
    return result


def gap(a, b, enough):
    """Largest distance found from either surface to the other, and whether every triangle was looked at.

    Triangles that both sides store exactly alike need no search, which is nearly all of a good export.
    Every other one is searched from its corners, its centre and the middle of its longest edge, so a
    missing face is found even when its corner points are still there. The search stops once a gap of
    `enough` is found, because the part has then failed. None if a position is no number.
    """
    if not all(numpy.isfinite(points).all() for points, _ in (a, b)):
        return None, True
    corners = numpy.concatenate([points[faces].reshape(-1, 3) for points, faces in (a, b)]) + 0.0
    ids = numpy.unique(numpy.ascontiguousarray(corners).view("V12").ravel(), return_inverse=True)[1]
    keys = numpy.sort(ids.reshape(-1, 3).astype(numpy.int64), 1)
    keys = numpy.unique(numpy.ascontiguousarray(keys).view("V24").ravel(), return_inverse=True)[1]
    sides, worst, whole = (keys[:len(a[1])], keys[len(a[1]):]), 0.0, True
    for (points, faces), (others, triangles), mine, theirs in ((a, b, *sides), (b, a, *sides[::-1])):
        alone = faces[~numpy.isin(mine, theirs)]
        if len(alone) > DENSE:
            alone, whole = alone[numpy.linspace(0, len(alone) - 1, DENSE).astype(int)], False
        if not len(alone):
            continue
        at = points[alone].astype(float)
        edges = numpy.linalg.norm(at[:, [1, 2, 0]] - at[:, [2, 0, 1]], axis=2)  # each faces its corner
        around = numpy.maximum(edges.sum(1), 1e-300)[:, None]
        centre = (at * edges[:, :, None]).sum(1) / around
        middle = (at.sum(1) - at[numpy.arange(len(at)), edges.argmax(1)]) / 2
        tree = BVHTree.FromPolygons(others.tolist(), triangles.tolist())
        search = numpy.stack([*at.transpose(1, 0, 2), centre, middle], 1)
        first = numpy.linspace(0, len(search) - 1, min(100, len(search))).astype(int)  # finds most faults
        for point in itertools.chain(search[first].reshape(-1, 3).tolist(), search.reshape(-1, 3).tolist()):
            distance = tree.find_nearest(point)[3]
            distance = enough if distance is None else distance  # nothing there to find
            if distance > worst:
                worst = distance
                if worst >= enough:
                    return worst, True
    return worst, whole


def positions(evaluated, graph):
    """Corners and the number of faces, without the cost of cutting the faces into triangles."""
    if evaluated.type != "MESH":
        points, faces = scene_surface(evaluated, graph)
        return points, len(faces)
    points = numpy.empty(3 * len(evaluated.data.vertices), numpy.float32)
    evaluated.data.vertices.foreach_get("co", points)
    return points.reshape(-1, 3), len(evaluated.data.polygons)


class Later:
    """Watches one part, whose shape in the file never changes, for a change of shape in the scene.

    A corner that has moved by some distance can change the gap between the surfaces by no more than
    that. So most frames need one subtraction, and only the others need the full search.
    """

    def __init__(self, points, gap_there, stored, tolerance):
        self.points, self.count = points
        self.gap, self.stored, self.tolerance = gap_there, stored, tolerance
        self.known = None  # whether the verdict on the shape can no longer change

    def look(self, evaluated, graph, unit_scale):
        """The first gap over the allowed error, in metres, and whether every triangle was looked at."""
        size = numpy.abs(evaluated.matrix_world.to_scale()) * unit_scale
        if self.known is None:
            self.known = self.gap * size.max() >= self.tolerance  # wrong from the start
        if self.known:
            return None
        points, count = positions(evaluated, graph)
        if (len(points), count) == (len(self.points), self.count):
            moved = 0.0 if numpy.array_equal(points, self.points) else \
                float(numpy.linalg.norm((points - self.points) * size, axis=1).max())
            if self.gap * size.max() + moved < self.tolerance:
                return None
        here, faces = scene_surface(evaluated, graph)
        stored, triangles = self.stored
        if not len(faces) or numpy.linalg.norm(numpy.ptp(here, 0) * size) < self.tolerance:
            return None  # nothing to see
        found, whole = gap((here * size, faces), (stored * size, triangles), 10 * self.tolerance)
        if found is None or not whole or found >= self.tolerance:
            self.known = True
            return found or 0.0, whole and found is not None
        self.points, self.count, self.gap = points, count, found / max(size.min(), 1e-30)
        return None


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
    export = job.get("export") or ""
    usd = export.lower().endswith(ENDINGS)
    surfaces = usd_surfaces(export, [o.name for o in objects]) if usd else file_surfaces(export) if export else {}
    # Physics is only right when every frame is played in turn, which is also how the exporter plays it
    in_turn = scene.rigidbody_world or any(m.type in HISTORY for o in scene.objects for m in o.modifiers)
    watched = {}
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
            if obj.name in surfaces and "surface_gap" not in part and part["boxes"][-1]:
                unit = max(evaluated.matrix_world.to_scale().to_tuple(), key=abs) * scene.unit_settings.scale_length
                own, (points, faces), enough = scene_surface(evaluated, graph), surfaces[obj.name], \
                    10 * job["tolerance"] / (abs(unit) or 1)
                stored = {"surface": (points, faces)}
                if usd:  # the same part, if its own axes turn out to be Y up
                    x, y, z = points.T
                    stored["turned"] = numpy.stack([x, -z, y], 1), faces
                for name, there in stored.items():
                    part[name + "_gap"], part[name + "_whole"] = found, whole = gap(own, there, enough)
                    if whole and found is not None:
                        watched[obj.name, name] = Later(positions(evaluated, graph), found, there, job["tolerance"])
            part["matrices"].append([list(row) for row in evaluated.matrix_world][:3])
            for name, late in (("surface", "late_gap"), ("turned", "turned_late_gap")):
                if part["boxes"][-1] and (obj.name, name) in watched:
                    seen = watched[obj.name, name].look(evaluated, graph, scene.unit_settings.scale_length)
                    if seen:
                        part[late] = [seen[0], frame, seen[1]]
    physics = scene.rigidbody_world
    result = {"token": job["token"], "blender": bpy.app.version_string,
              "unbaked_physics": bool(physics and physics.enabled and physics.collection
                                      and physics.collection.objects and not physics.point_cache.is_baked),
              "unit_scale": scene.unit_settings.scale_length,
              "fps": scene.render.fps / scene.render.fps_base, "frames": frames, "parts": parts,
              "instanced_copies": copies, "scripts_blocked": bool(bpy.app.autoexec_fail)}
    Path(out_path).write_text(json.dumps(result, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
