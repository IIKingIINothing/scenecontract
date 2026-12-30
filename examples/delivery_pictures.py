"""Render the constrained scene, or the same clip played from an exported file.

Usage: blender --background --factory-startup --python examples/delivery_pictures.py -- \
    REVISION_A.blend SOURCE.blend|FILE.glb NEW_FOLDER [WIDTH SAMPLES FRAMES THREADS]
Lights come from revision A. Both sources play the same keyframes: Door opens, frames 1 to 19.
"""
from math import radians
from pathlib import Path
import sys

import bpy
from mathutils import Vector

stage, source, folder, *rest = sys.argv[sys.argv.index("--") + 1:]
width, samples, frames, threads = map(int, rest or (1280, 128, 1, 8))
folder = Path(folder).resolve()
folder.mkdir(parents=True, exist_ok=False)
glb = source.endswith(".glb")
bpy.ops.wm.open_mainfile(filepath=str(Path(stage if glb else source).resolve()))
scene = bpy.context.scene
if glb:
    for obj in [o for o in scene.objects if o.type not in ("CAMERA", "LIGHT")]:
        bpy.data.objects.remove(obj)
    scene.render.fps = 24
    bpy.ops.import_scene.gltf(filepath=str(Path(source).resolve()))
    for obj in scene.objects:
        if obj.animation_data:
            obj.animation_data.action = None
            for track in list(obj.animation_data.nla_tracks):
                if track.name != "Door opens":
                    obj.animation_data.nla_tracks.remove(track)
                else:
                    track.mute = False
else:
    door = scene.objects["Hinged door"]
    for frame, value in ((1, 0), (25, radians(90))):
        door.rotation_euler.z = value
        door.keyframe_insert("rotation_euler", index=2, frame=frame)
camera = scene.camera
camera.location = (1.95, -2.75, 1.6)
camera.rotation_euler = (Vector((.8, -.1, .45)) - camera.location).to_track_quat("-Z", "Y").to_euler()
camera.data.lens = 48
scene.world.color = (.5, .5, .52)
scene.render.resolution_x, scene.render.resolution_y = width, width * 9 // 16
scene.cycles.samples, scene.render.threads = samples, threads
for i in range(frames):
    scene.frame_set(19 if frames == 1 else 1 + round(18 * i / (frames - 1)))
    scene.render.filepath = str(folder / f"{i:02}.png")
    bpy.ops.render.render(write_still=True)
