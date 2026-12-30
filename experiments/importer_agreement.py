"""Compare this project's .glb reader with Blender's own importer. Runs inside Blender.

Usage: blender --background --factory-startup --python experiments/importer_agreement.py -- NEW.csv FILE.glb ...
Compares part origins at every fourth keyframe, with one clip loaded at a time.
"""
import csv
import json
import math
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from scenecontract.delivery import Delivery  # noqa: E402

out, *files = sys.argv[sys.argv.index("--") + 1:]
behaviours = json.loads((ROOT / "examples/delivery_contract.json").read_text())["behaviours"]
rows = []
for path in files:
    file = Delivery(path)
    for b in behaviours:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.scene.render.fps = 24
        bpy.ops.import_scene.gltf(filepath=str(Path(path).resolve()))
        for obj in bpy.data.objects:
            if obj.animation_data:
                obj.animation_data.action = None
                for track in list(obj.animation_data.nla_tracks):
                    if track.name == b["clip"]:
                        track.mute = False
                    else:
                        obj.animation_data.nla_tracks.remove(track)
        tracks = file.tracks(b["clip"])
        for i, node in enumerate(file.nodes):  # parts outside this clip belong at their rest pose
            obj = bpy.data.objects.get(node.get("name", ""))
            if obj and not (obj.animation_data and obj.animation_data.nla_tracks):
                x, y, z = node.get("translation", (0, 0, 0))
                obj.location = x, -z, y
                x, y, z, w = node.get("rotation", (0, 0, 0, 1))
                obj.rotation_mode, obj.rotation_quaternion = "QUATERNION", (w, x, -z, y)
        worst, count = 0, 0
        for time in sorted({t for times, _, _ in tracks.values() for t in times})[::4]:
            bpy.context.scene.frame_set(round(time * 24))
            graph = bpy.context.evaluated_depsgraph_get()
            for name in (b["control"], *b["follow"], *b["fixed"]):
                theirs = bpy.data.objects[name].evaluated_get(graph).matrix_world.translation
                worst = max(worst, math.dist(theirs, file.points(file.node(name), tracks, time)[0]))
                count += 1
        rows.append({"file": Path(path).name, "clip": b["clip"], "comparisons": count,
                     "worst_difference_mm": round(worst * 1000, 6)})
with open(out, "x", newline="") as f:
    writer = csv.DictWriter(f, rows[0])
    writer.writeheader()
    writer.writerows(rows)
