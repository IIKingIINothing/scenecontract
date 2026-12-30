"""glTF export, NLA Tracks mode: a constrained object plays the wrong clip.

Usage: blender --background --factory-startup --python overlapping_nla_tracks.py
Needs nothing else. An empty moves along X, Y or Z in three NLA tracks that share frames 1 to 11.
A cube follows it with Copy Location and has matching tracks, keyed on scale only. Each exported
clip should match the empty. The script writes a .glb to a temporary folder and reads it directly.
"""
import json
from pathlib import Path
import struct
import sys
import tempfile

import bpy

names = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "XYZ"
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 11
control = bpy.data.objects.new("Control", None)
bpy.context.collection.objects.link(control)
bpy.ops.mesh.primitive_cube_add(size=.1)
follower = bpy.context.object
follower.name = "Follower"
follower.constraints.new("COPY_LOCATION").target = control


def add_track(obj, name, path, end):
    data = obj.animation_data_create()
    data.action = action = bpy.data.actions.new(f"{obj.name} {name}")
    rest = getattr(obj, path).copy()
    for frame, value in ((1, rest), (11, end)):
        setattr(obj, path, value)
        obj.keyframe_insert(path, frame=frame)
    setattr(obj, path, rest)
    slot, data.action = data.action_slot, None
    track = data.nla_tracks.new()
    track.name = name
    track.strips.new(name, 1, action).action_slot = slot


for name in names:
    add_track(control, name, "location", [1.0 if axis == name else 0.0 for axis in "XYZ"])
    add_track(follower, name, "scale", (1, 1, 1))
bpy.context.scene.frame_set(1)
path = Path(tempfile.mkdtemp(), "clips.glb")
bpy.ops.export_scene.gltf(filepath=str(path), export_animation_mode="NLA_TRACKS", export_yup=False,
                          export_optimize_animation_size=False)

data = path.read_bytes()
size = struct.unpack_from("<I", data, 12)[0]
doc = json.loads(data[20:20 + size])
print(f"\nBlender {bpy.app.version_string}, {doc['asset']['generator']}, tracks bottom to top: {names}")
wrong = 0
for clip in doc["animations"]:
    last = {}
    for channel in clip["channels"]:
        if channel["target"]["path"] == "translation":
            acc = doc["accessors"][clip["samplers"][channel["sampler"]]["output"]]
            start = doc["bufferViews"][acc["bufferView"]].get("byteOffset", 0) + acc.get("byteOffset", 0)
            at = 28 + size + start + 12 * (acc["count"] - 1)
            node = doc["nodes"][channel["target"]["node"]]["name"]
            last[node] = [round(v, 3) for v in struct.unpack_from("<3f", data, at)]
    ok = last.get("Control") == last.get("Follower")
    wrong += not ok
    print(f"clip {clip['name']}: last frame Control {last.get('Control')}, Follower "
          f"{last.get('Follower')} {'ok' if ok else 'WRONG'}")
print(f"{wrong} of {len(doc['animations'])} clips are wrong")
