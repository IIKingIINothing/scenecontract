"""Runs inside Blender. Records where every visible part is while the scene plays. Saves nothing to it.

Usage: blender --background ... SCENE --python snapshot.py -- JOB.json MEASURED.json
"""
import json
from pathlib import Path
import sys

import bpy
import numpy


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


def main():
    job_path, out_path = sys.argv[sys.argv.index("--") + 1:]
    if not bpy.app.background:
        raise RuntimeError("Use a separate background process")
    job = json.loads(Path(job_path).read_text(encoding="utf8"))
    scene = bpy.context.scene
    first, last = scene.frame_start, scene.frame_end
    count = min(job["frames"], last - first + 1)
    frames = sorted({round(first + (last - first) * i / max(1, count - 1)) for i in range(count)})
    objects = [o for o in scene.objects if o.visible_get() and not o.hide_render
               and o.type in {"MESH", "CURVE", "SURFACE", "FONT", "META"}]
    parts, bounds, copies = {}, {}, 0
    for frame in frames:
        scene.frame_set(frame)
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
            if old is None or max(abs(a - b) for a, b in zip(old, outline)) > 1e-5 * size:
                part["boxes"].append(shape(evaluated, graph))
                bounds[obj.name] = outline
            else:
                part["boxes"].append(part["boxes"][-1])
            part["matrices"].append([list(row) for row in evaluated.matrix_world][:3])
    result = {"token": job["token"], "blender": bpy.app.version_string,
              "unit_scale": scene.unit_settings.scale_length,
              "fps": scene.render.fps / scene.render.fps_base, "frames": frames, "parts": parts,
              "instanced_copies": copies, "scripts_blocked": bool(bpy.app.autoexec_fail)}
    Path(out_path).write_text(json.dumps(result, allow_nan=False), encoding="utf8")


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
