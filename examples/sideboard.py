"""One original scene with three behaviours, saved as two revisions.

Usage: blender --background --factory-startup --python examples/sideboard.py -- NEW_FOLDER [render]
Revision A is correct. In revision B the hinged door's pull was rebuilt with a copy location
constraint. Both files look the same until the door is opened.
"""
from math import radians
from pathlib import Path
import sys

import bpy
from mathutils import Matrix, Vector

folder, *options = sys.argv[sys.argv.index("--") + 1:]
folder = Path(folder).resolve()
folder.mkdir(parents=True, exist_ok=False)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"


def surface(name, color, roughness=.45, metal=0.0):
    material = bpy.data.materials.new(name)
    if material.node_tree is None:
        material.use_nodes = True
    shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metal
    shader.inputs["Roughness"].default_value = roughness
    return material


wood = surface("Ash", (.42, .27, .15))
front = surface("Clay", (.36, .115, .07), .5)
inside = surface("Lining", (.1, .065, .04), .7)
metal = surface("Dark bronze", (.055, .045, .04), .3, .85)
plaster = surface("Plaster", (.62, .59, .54), .9)
stone = surface("Floor", (.34, .33, .31), .7)


def box(name, at, size, material, parent=None, bevel=.003):
    """Position is in world space. The mesh is built at its real size, so scale stays 1."""
    x, y, z = (s / 2 for s in size)
    corners = [(i, j, k) for i in (-x, x) for j in (-y, y) for k in (-z, z)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(corners, [], [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6),
                                   (0, 2, 6, 4), (1, 5, 7, 3)])
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    obj.location = at
    if bevel:
        edge = obj.modifiers.new("Edge", "BEVEL")
        edge.width, edge.segments = bevel, 3
    if parent:
        attach(obj, parent)
    return obj


def attach(obj, parent):
    bpy.context.view_layer.update()
    obj.parent = parent
    obj.matrix_parent_inverse = parent.matrix_world.inverted()


def bar_pull(name, at, parent):
    pull = box(name, at, (.3, .014, .014), metal, parent, .004)
    for side in (-.12, .12):
        box(name + " mount", (at[0] + side, at[1] + .02, at[2]), (.012, .032, .012), metal, pull, .002)
    return pull


box("Ground", (0, 0, -.02), (12, 12, .04), stone, bevel=0)
box("Wall", (0, .5, 1.5), (12, .04, 3), plaster, bevel=0)
box("Top", (0, .2, .815), (2.16, .5, .03), wood)
box("Base", (0, .2, .115), (2.16, .5, .03), wood)
for x in (-1.065, -.355, .355, 1.065):
    box("Upright", (x, .21, .465), (.03, .48, .67), wood)
box("Back", (0, .44, .465), (2.1, .015, .67), inside, bevel=0)
box("Niche shelf", (0, .21, .46), (.68, .44, .02), wood)
box("Door shelf", (.71, .21, .46), (.68, .44, .02), wood)
for x in (-.95, .95):
    for y in (.03, .37):
        box("Foot", (x, y, .05), (.04, .04, .1), metal)

drawers = []
for i, z in enumerate((.24, .465, .69)):
    d = box(f"Drawer {i + 1}", (-.71, -.05, z), (.675, .02, .215), front)
    for x in (-1.03, -.39):
        box("Drawer side", (x, .15, z), (.012, .38, .15), wood, d, .001)
    box("Drawer base", (-.71, .15, z - .07), (.63, .38, .01), wood, d, .001)
    bar_pull(f"Drawer pull {i + 1}", (-.71, -.1, z + .05), d)
    drawers.append(d)

slide = box("Sliding panel", (0, -.085, .465), (.7, .02, .68), front)
bar_pull("Sliding pull", (0, -.135, .565), slide)

door = box("Hinged door", (1.05, -.05, .465), (.675, .02, .67), front)
door.data.transform(Matrix.Translation((-.3375, 0, 0)))  # the origin is the hinge line
door_pull = bar_pull("Door pull", (.62, -.1, .565), door)
for z in (.25, .68):
    box("Hinge", (1.06, -.035, z), (.02, .02, .06), metal)

camera = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
bpy.context.collection.objects.link(camera)
camera.location = (-.75, -4.1, 1.75)
camera.rotation_euler = (Vector((.05, 0, .42)) - camera.location).to_track_quat("-Z", "Y").to_euler()
camera.data.lens = 50
scene.camera = camera
for at, watts, size in (((-2.4, -2.2, 2.7), 120, 1.6), ((2.6, -2.6, 1.8), 40, 2.0)):
    light = bpy.data.objects.new("Light", bpy.data.lights.new("Light", "AREA"))
    bpy.context.collection.objects.link(light)
    light.location, light.data.energy, light.data.size = at, watts, size
    light.rotation_euler = (Vector((0, 0, .4)) - light.location).to_track_quat("-Z", "Y").to_euler()
scene.world = bpy.data.worlds.new("Soft fill")
scene.world.color = (.25, .26, .28)
scene.render.engine = "CYCLES"
scene.cycles.device, scene.cycles.samples = "CPU", 128
scene.cycles.use_denoising = True
scene.render.threads_mode, scene.render.threads = "FIXED", 8
scene.render.resolution_x, scene.render.resolution_y = 1280, 720


def picture(name, opened):
    if "render" not in options:
        return
    drawers[1].location.y = -.05 - (.28 if opened else 0)
    door.rotation_euler.z = radians(70 if opened else 0)
    scene.render.filepath = str(folder / f"{name}.png")
    bpy.ops.render.render(write_still=True)
    drawers[1].location.y, door.rotation_euler.z = -.05, 0
    bpy.context.view_layer.update()


def save(name):
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / f"{name}.blend"), check_existing=False)


save("revision_a")
picture("revision_a_closed", False)
picture("revision_a_open", True)

place = door_pull.matrix_world.copy()
marker = bpy.data.objects.new("Pull position", None)
bpy.context.collection.objects.link(marker)
marker.empty_display_size = .02
marker.location = place.translation
attach(marker, door)
door_pull.parent = None
door_pull.matrix_world = place
door_pull.constraints.new("COPY_LOCATION").target = marker

save("revision_b")
picture("revision_b_closed", False)
picture("revision_b_open", True)
