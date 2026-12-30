"""Generate an original demonstration scene using Blender's bundled Python."""
from pathlib import Path
import sys
import bpy
from mathutils import Vector

if not bpy.app.background:
    raise RuntimeError("Run from a fresh background process.")
options = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
folder = Path(__file__).resolve().parent
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1
scene.world = bpy.data.worlds.new('Studio')
scene.world.color = (0.16, 0.19, 0.22)

def surface(name, color, roughness=.4, metal=0):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*color, 1)
    shader.inputs["Metallic"].default_value = metal
    shader.inputs["Roughness"].default_value = roughness
    return material

oak = surface('Smoked oak', (.23,.093,.038))
paint = surface('Petrol', (.018,.116,.124), .35)
recess = surface('Lining', (.055,.021,.01))
brass = surface('Brass', (.82,.46,.142), .25, .78)
ground = surface('Limestone', (.43,.43,.39), .62)
ink = surface('Shadow', (.01,.017,.019))
paper = surface('Page', (.57,.48,.31))

def box(name, position, size, material, radius=.004, parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1)
    ob = bpy.context.object
    ob.name = name
    ob.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    ob.parent = parent
    ob.location = position
    ob.data.materials.append(material)
    bevel = ob.modifiers.new('Edge', 'BEVEL')
    bevel.width = radius
    bevel.segments = 3
    ob.modifiers.new('Normal', 'WEIGHTED_NORMAL')
    return ob

def point_at(obj, position):
    obj.rotation_euler = (Vector(position) - obj.location).to_track_quat('-Z', 'Y').to_euler()

box('Floor',(0,0,-.04),(200,200,.08),ground)
box('Plinth',(0,.25,.09),(1.84,.4,.18),ink)
for z in [.2,1.12]:
    box('Frame',(0,.22,z),(2.1,.57,.056),oak,.009)
for x in [-1.014,1.014]:
    box('Side',(x,.245,.66),(.043,.49,.88),oak)
box('Inside',(0,.47,.66),(2,.025,.88),recess)
box('Shelf',(0,.23,.63),(2,.42,.025),oak)
for i in range(5):
    box('Book',(.035+i*.04,.23,.7+.105),(.033,.19,.32),paper if i%2 else oak)
left = box('Fixed',(-.494,.013,.66),(.975,.045,.858),paint)
for i in range(46):
    box('Flute',(-.468+i*.0208,-.023,0),(.012,.013,.845),paint,.005,left)
door = box('Slide',(.5,-.05,.66),(.99,.047,.858),paint,.006)
box('Inlay',(0,-.025,.391),(.93,.003,.003),brass,.001,door)
box('Inlay',(0,-.025,-.391),(.93,.003,.003),brass,.001,door)
handle = box('Pull',(.075,-.137,.66),(.035,.033,.286),brass,.009)
for z in [-.106,.106]:
    box('Mount',(0,.033,z),(.02,.061,.022),brass,.004,handle)
for x in [-.95,.95]:
    box('Foot',(x,.10,.083),(.055,.16,.166),brass)
bpy.ops.object.camera_add(location=(1.25,-5.5,2.05))
scene.camera=bpy.context.object
scene.camera.data.type='ORTHO'
scene.camera.data.ortho_scale=2.92
point_at(scene.camera,(.08,0,.65))
for pos,power,size in [((-2,-2,3.8),300,3),((3,-2,2),145,2),((0,2,3),240,2)]:
    bpy.ops.object.light_add(type='AREA',location=pos)
    lamp=bpy.context.object
    lamp.data.energy=power
    lamp.data.shape='DISK'
    lamp.data.size=size
    point_at(lamp,(0,0,.6))
scene.render.engine='CYCLES'
scene.cycles.samples=64
scene.cycles.max_bounces=3
scene.cycles.use_denoising=False
scene.render.resolution_x=960
scene.render.resolution_y=570
scene.render.resolution_percentage=100
for name, rule in [('limited','min(x, 0.55) - 0.425'), ('tracking','x - 0.425')]:
    door.location.x=.5
    handle.driver_remove('location',0)
    driver=handle.driver_add('location',0).driver
    var=driver.variables.new()
    var.name='x'
    var.type='TRANSFORMS'
    target=var.targets[0]
    target.id=door
    target.transform_type='LOC_X'
    target.transform_space='LOCAL_SPACE'
    driver.expression=rule
    bpy.context.view_layer.update()
    path=folder/(name+'.blend')
    if path.exists():
        raise FileExistsError('Use an empty examples directory for generated files: '+str(path))
    bpy.ops.wm.save_as_mainfile(filepath=str(path),check_existing=False)
    if 'render' in options:
        door.location.x=.7
        bpy.context.view_layer.update()
        scene.render.filepath=str(folder.parent/'docs'/(name+'.png'))
        bpy.ops.render.render(write_still=True)
