"""Which glTF export settings keep a constrained door pull on its door? Runs inside Blender.

Usage: blender --background --factory-startup --python experiments/export_settings.py -- CONSTRAINED.blend NEW_FOLDER
One scene, one clip, every animation mode with and without Bake All Objects Animations. Each file
is judged on its clip that moves the door, whatever name the exporter gave it.
"""
import csv
import json
from math import radians
from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
from scenecontract.contract import normalize  # noqa: E402
from scenecontract.delivery import Delivery, measure  # noqa: E402
from scenecontract.scoring import score_clip  # noqa: E402

source, folder = sys.argv[sys.argv.index("--") + 1:]
folder = Path(folder).resolve()
folder.mkdir(parents=True, exist_ok=False)
contract = normalize(json.loads((ROOT / "examples/delivery_contract.json").read_text()))
door = next(b for b in contract["behaviours"] if b["name"] == "Door opens")
rows = []
for mode in ("ACTIONS", "ACTIVE_ACTIONS", "NLA_TRACKS", "SCENE"):
    for bake in (False, True):
        bpy.ops.wm.open_mainfile(filepath=str(Path(source).resolve()))
        scene, obj = bpy.context.scene, bpy.data.objects["Hinged door"]
        scene.frame_start, scene.frame_end = 1, 25
        for frame, value in ((1, 0), (25, radians(90))):
            obj.rotation_euler.z = value
            obj.keyframe_insert("rotation_euler", index=2, frame=frame)
        data = obj.animation_data
        action, slot = data.action, data.action_slot
        action.name = "Door opens"
        if mode == "NLA_TRACKS":
            data.action = None
            track = data.nla_tracks.new()
            track.name = "Door opens"
            track.strips.new("Door opens", 1, action).action_slot = slot
        scene.frame_set(1)
        path = folder / f"{mode.lower()}{'_bake_all' if bake else ''}.glb"
        bpy.ops.export_scene.gltf(filepath=str(path), export_animation_mode=mode, export_apply=True,
                                  export_bake_animation=bake, export_anim_scene_split_object=False)
        file = Delivery(path)
        node = file.node("Hinged door")
        clips = {c: {n for n, _ in file.tracks(c)} for c in file.clips}
        clip = next(c for c, parts in clips.items() if node in parts)
        m = measure(path, [{**door, "clip": clip}])[0]
        result = score_clip(door, m["initial"], m["values"], m["poses"])
        rows.append({"animation_mode": mode, "bake_all_objects": bake, "clips_in_file": len(clips),
                     "clip_checked": clip, "pull_in_that_clip": file.node("Door pull") in clips[clip],
                     "verdict": result["verdict"], "worst_pull_error_mm": round(1000 * max(
                         s["objects"]["Door pull"]["error_m"] for s in result["samples"]), 3)})
with (folder / "export_settings.csv").open("x", newline="") as out:
    writer = csv.DictWriter(out, rows[0])
    writer.writeheader()
    writer.writerows(rows)
