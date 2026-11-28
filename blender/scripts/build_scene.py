"""Run with Blender --background --python this_file, or Python with bpy installed."""
import json
import math
from pathlib import Path
import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[2]
C = json.loads((ROOT / 'blender/config/scene.json').read_text(encoding='utf-8'))
OUT = ROOT / 'blender/scenes'
OUT.mkdir(parents=True, exist_ok=True)
RENDERS = ROOT / 'blender/renders'
RENDERS.mkdir(parents=True, exist_ok=True)
bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
scene = bpy.context.scene
scene.unit_settings.system = 'METRIC'
scene.unit_settings.scale_length = 1

def group(name, parent=None):
    o = bpy.data.objects.new(name, None)
    scene.collection.objects.link(o)
    o.parent = parent
    return o

def material(name, color, metallic=0, alpha=1):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, alpha)
    m.use_nodes = True
    p = m.node_tree.nodes.get('Principled BSDF')
    p.inputs['Base Color'].default_value = (*color, alpha)
    p.inputs['Metallic'].default_value = metallic
    p.inputs['Roughness'].default_value = 0.32
    p.inputs['Alpha'].default_value = alpha
    if alpha < 1:
        if hasattr(m, 'surface_render_method'): m.surface_render_method = 'DITHERED'
    return m

frame = material('Charcoal aluminum', (0.075, 0.09, 0.11), .65)
glass = material('Glass visual approximation', (.43, .66, .72), alpha=.13)
black = material('Rack steel', (.025, .031, .04), .45)
silver = material('Equipment metal', (.42, .46, .5), .7)
white = material('AC ivory', (.84, .82, .73))
floor = material('Gray floor', (.33, .36, .38))
screen = material('Monitor screen', (.025, .035, .13))

def box(name, pos, size, mat, parent):
    bpy.ops.mesh.primitive_cube_add(size=1, location=pos)
    o = bpy.context.object
    o.name = name
    o.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(mat)
    o.parent = parent
    return o

root = group('DataCenterLab')
root['engineering_axes'] = 'X right; Y entrance to interior; Z up; meters'
building = group('Building', root)
equipment = group('Equipment', root)
frames = group('Metal_Frame', building)
r = C['room']; W, L, H = r['width'], r['length'], r['height']
box('Floor', (W/2,L/2,-.025), (W,L,.05), floor, building)
for side, x in [('Left',0),('Right',W)]:
    wall = group('Glass_Wall_'+side, building)
    gap = (L-4*r['glass_width'])/5
    for i in range(4):
        y = gap + r['glass_width']/2 + i*(gap+r['glass_width'])
        box('Pane_'+side+str(i), (x,y,H/2), (r['glass_thickness'],r['glass_width'],r['glass_height']),glass,wall)
    for i in range(5):
        y = gap/2+i*(gap+r['glass_width'])
        box('Mullion_'+side+str(i),(x,y,H/2),(r['frame_depth'],gap,H),frame,frames)
    for z in [.0375,H-.0375]:
        box('Rail_'+side+str(z),(x,L/2,z),(r['frame_depth'],L,.075),frame,frames)
back=group('Glass_Wall_Back',building)
box('Back_glass',(W/2,L,H/2),(W-.12,.012,H-.15),glass,back)
for z in [.0375,H-.0375]:
    box('Back_rail'+str(z),(W/2,L,z),(W,.06,.075),frame,frames)
ceiling=group('Ceiling',building)
box('Roof_glass',(W/2,L/2,H),(W,L,.012),glass,ceiling)
for y in [0,L/2,L]:
    box('Roof_beam'+str(y),(W/2,y,H-.03),(W,.06,.06),frame,ceiling)
d=C['door']; door=group('Glass_Door',building)
for x,width in [(d['left']/2,d['left']), (d['left']+d['width']/2,d['width']), ((d['left']+d['width']+W)/2,W-d['left']-d['width'])]:
    box('Entrance_glass'+str(x),(x,0,H/2),(max(.01,width-.06),.012,H-.15),glass,door)
for x in [0,d['left'],d['left']+d['width'],W]:
    box('Door_post'+str(x),(x,0,H/2),(.06,.06,H),frame,door)
for z in [d['bottom'],d['bottom']+d['height']]:
    box('Door_rail'+str(z),(d['left']+d['width']/2,0,z),(d['width'],.06,.04),frame,door)
box('Door_handle',(d['left']+.12,-.065,1),(.18,.04,.035),black,door)
k=C['rack']; rack=group('Rack_01',equipment); rack['device_id']='RACK_01'
x0=k['right_clearance']; y0=k['door_clearance']; w=k['width']; depth=k['depth']; h=k['height']; base=k['wheel_height']
for x in [x0+.025,x0+w-.025]:
    for y in [y0+.025,y0+depth-.025]:
        box('Rack_post',(x,y,(h+base)/2),(.05,.05,h-base),black,rack)
        box('Wheel',(x,y,base/2),(.045,.06,base),black,rack)
for z in [base+.02,h-.02]:
    box('Rack_cap'+str(z),(x0+w/2,y0+depth/2,z),(w,depth,.04),black,rack)
for x in [x0,x0+w]:
    box('Rack_side'+str(x),(x,y0+depth/2,(h+base)/2),(.014,depth,h-base),black,rack)
for x in [x0+.055,x0+w-.055]:
    box('Mounting_rail'+str(x),(x,y0+.04,(h+base)/2),(.025,.025,h-base-.1),silver,rack)
s=C['server']; server=group('Server_01',rack); server['device_id']='SERVER_01'
box('Server_chassis',(x0+w/2,y0+s['depth']/2+.06,s['bottom']+s['height']/2),(s['width'],s['depth'],s['height']),silver,server)
box('Server_face',(x0+w/2,y0+.045,s['bottom']+s['height']/2),(s['width'],.025,s['height']),black,server)
for i in range(6):
    box('Drive_'+str(i),(x0+.1+i*.08,y0+.028,s['bottom']+s['height']/2),(.065,.008,.045),silver,server)
box('Monitor',(x0+w/2,y0+.12,1.18),(.46,.035,.28),black,rack)
box('Display',(x0+w/2,y0+.097,1.18),(.41,.008,.23),screen,rack)
ac=group('Air_Conditioner_01',equipment); ac['device_id']='AC_01'
a=C['ac']; box('AC_case',(a['depth']/2,a['center_y'],a['bottom']+a['height']/2),(a['depth'],a['length'],a['height']),white,ac)
box('AC_outlet',(a['depth']+.002,a['center_y'],a['bottom']+.055),(.012,a['length']-.08,.075),black,ac)
for z in [a['bottom']+.035,a['bottom']+.065]:
    box('AC_louver'+str(z),(a['depth']+.012,a['center_y'],z),(.018,a['length']-.08,.009),white,ac)
anchors=group('Sensor_Anchors',root)
for name in ['Temperature','Humidity','WindSpeed','Power','CO2']: group(name+'_Anchors',anchors)
energy=group('Energy_System_Anchors',root)
for name in ['PV_Panel','Battery','Illuminance']:
    o=group(name+'_Anchor',energy); o['status']='unplaced'
scene.world.color=(.65,.65,.65)
for pos in [(2,-2,5),(-3,2,4),(2,6,5)]:
    bpy.ops.object.light_add(type='AREA',location=pos)
    light=bpy.context.object; light.data.energy=450; light.data.shape='DISK'; light.data.size=5
    light.rotation_euler=(Vector((W/2,L/2,1))-light.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.object.camera_add()
camera=bpy.context.object; scene.camera=camera; camera.data.type='ORTHO'; camera.data.ortho_scale=5.5
scene.render.engine='CYCLES'; scene.cycles.samples=24
scene.render.resolution_x=1000; scene.render.resolution_y=1000; scene.render.resolution_percentage=100
views={'perspective':(5,-5,4),'front':(W/2,-6,H/2),'rear':(W/2,8,H/2),'left':(-6,L/2,H/2),'right':(7,L/2,H/2)}
camera.location=views['perspective']; camera.rotation_euler=(Vector((W/2,L/2,H/2))-camera.location).to_track_quat('-Z','Y').to_euler()
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'data_center_lab.blend'))
model_dir=ROOT/'web/public/models'; model_dir.mkdir(parents=True,exist_ok=True)
bpy.ops.export_scene.gltf(filepath=str(model_dir/'data_center_lab.glb'),export_format='GLB',export_extras=True,export_cameras=False,export_lights=False)
for name,pos in views.items():
    camera.location=pos; camera.rotation_euler=(Vector((W/2,L/2,H/2))-camera.location).to_track_quat('-Z','Y').to_euler()
    scene.render.filepath=str(RENDERS/(name+'.png')); bpy.ops.render.render(write_still=True)
