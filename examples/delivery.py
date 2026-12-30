"""Export the sideboard as animated .glb files, to test what survives the handoff.

Usage: blender --background --factory-startup --python examples/delivery.py -- REVISION_A.blend NEW_FOLDER
The parented scene is a working control. In the constrained scene the two pulls are held by Child Of
constraints, which work correctly inside Blender. Every file holds the same three clips.
"""
from math import radians
from pathlib import Path
import sys

import bpy

source, folder = sys.argv[sys.argv.index("--") + 1:]
folder = Path(folder).resolve()
folder.mkdir(parents=True, exist_ok=False)
HELD = {"Sliding pull": "Sliding panel", "Door pull": "Hinged door"}
CLIPS = (("Panel slides left", "Sliding panel", "location", 0, -.7),
         ("Panel slides right", "Sliding panel", "location", 0, .7),
         ("Door opens", "Hinged door", "rotation_euler", 2, radians(90)))
LAST = 25


def strip(obj, clip, path, index, change):
    """Add one clip as an NLA track. All clips start from the rest pose at frame 1."""
    data = obj.animation_data or obj.animation_data_create()
    rest = getattr(obj, path)[index]
    data.action = action = bpy.data.actions.new(clip)
    for frame, value in ((1, rest), (LAST, rest + change)):
        getattr(obj, path)[index] = value
        obj.keyframe_insert(path, index=index, frame=frame)
    slot, data.action = data.action_slot, None
    getattr(obj, path)[index] = rest
    track = data.nla_tracks.new()
    track.name = clip
    placed = track.strips.new(clip, 1, action)
    placed.action_slot = slot


def scene(constrained, placeholders=False):
    bpy.ops.wm.open_mainfile(filepath=str(Path(source).resolve()))
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, LAST
    if constrained:
        for pull, panel in HELD.items():
            pull, panel = bpy.data.objects[pull], bpy.data.objects[panel]
            place = pull.matrix_world.copy()
            pull.parent = None
            pull.matrix_world = place
            hold = pull.constraints.new("CHILD_OF")
            hold.target, hold.inverse_matrix = panel, panel.matrix_world.inverted()
        bpy.context.view_layer.update()
        bpy.ops.wm.save_as_mainfile(filepath=str(folder / "constrained.blend"), copy=True,
                                    check_existing=False)
    for clip, control, path, index, change in CLIPS:
        strip(bpy.data.objects[control], clip, path, index, change)
        if placeholders:  # the workaround described in glTF-Blender-IO issue 2588
            for pull, panel in HELD.items():
                if panel == control:
                    strip(bpy.data.objects[pull], clip, path, index, 0)
    bpy.context.scene.frame_set(1)
    bpy.context.view_layer.update()


def export(name, **options):
    bpy.ops.export_scene.gltf(filepath=str(folder / f"{name}.glb"), export_apply=True, **options)


NLA = {"export_animation_mode": "NLA_TRACKS"}
scene(False)
export("parented_nla", **NLA)
scene(True)
export("constrained_default")
export("constrained_nla", **NLA)
export("constrained_nla_bake_all", **NLA, export_bake_animation=True)
export("constrained_default_bake_all", export_bake_animation=True)
scene(True, placeholders=True)
export("constrained_nla_placeholders", **NLA)
