"""Run inside the open Blender scene. Preserve original objects hidden for comparison."""
import bpy, math, json
from pathlib import Path
from mathutils import Vector
ROOT=Path(__file__).resolve().parents[2]
C=json.loads((ROOT/'blender/config/scene.json').read_text(encoding='utf-8'))
assert bpy.data.objects.get('Rack_01') and bpy.data.objects.get('Air_Conditioner_01'), 'Open lab scene first'
assert not bpy.data.objects.get('AC_Detailed'), 'Refinement already applied'

def mat(name,color,metal=0):
    m=bpy.data.materials.new(name);m.diffuse_color=(*color,1);m.use_nodes=True
    p=m.node_tree.nodes.get('Principled BSDF');p.inputs['Base Color'].default_value=(*color,1);p.inputs['Metallic'].default_value=metal;p.inputs['Roughness'].default_value=.32
    return m
ivory=mat('AC warm white',(.85,.83,.77));dark=mat('Vent interior',(.012,.018,.022));steel=mat('Brushed chassis',(.36,.4,.44),.7);trim=mat('Server graphite',(.055,.065,.075),.4);green=mat('Status green',(.08,.8,.16))
def group(name,parent):
    o=bpy.data.objects.new(name,None);bpy.context.scene.collection.objects.link(o);o.parent=parent;return o
def box(name,pos,size,m,parent,bevel=0):
    bpy.ops.mesh.primitive_cube_add(size=1,location=pos);o=bpy.context.object;o.name=name;o.dimensions=size;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);o.parent=parent;o.data.materials.append(m)
    if bevel:
        mod=o.modifiers.new('Manufactured rounded edges','BEVEL');mod.width=bevel;mod.segments=4
        o.modifiers.new('Weighted surface normals','WEIGHTED_NORMAL')
    return o
for name in ['Server_01','Air_Conditioner_01']:
    for o in bpy.data.objects[name].children_recursive:
        o.hide_set(True);o.hide_render=True;o['superseded_by']='equipment refinement v2'
r=C['rack'];s=C['server'];x=r['right_clearance']+r['width']/2;y=r['door_clearance']+.045;z=s['bottom'];w=s['width'];h=s['height'];depth=s['depth']
server=group('Server_Detailed',bpy.data.objects['Server_01'])
server['dimensions_source']='Height 0.075 and bottom 0.66 measured; width/depth provisional'
box('Server_chassis_v2',(x,y+depth/2,z+h/2),(w-.025,depth,h-.004),steel,server,.003)
box('Server_front_bezel',(x,y,z+h/2),(w,.012,h),trim,server,.002)
for side in [-1,1]:
    box('Rack_mount_ear',(x+side*(w/2+.009),y,z+h/2),(.018,.014,h),steel,server,.002)
    box('Rack_handle',(x+side*(w/2-.012),y-.021,z+h/2),(.008,.022,h*.65),steel,server,.003)
for i in range(6):
    xx=x-.18+i*.066
    box('Drive_caddy_%02d'%i,(xx,y-.009,z+h/2),(.061,.012,h*.77),dark,server,.002)
    box('Drive_latch_%02d'%i,(xx,y-.017,z+.015),(.049,.008,.009),steel,server,.001)
    for j in range(4):
        box('Drive_vent',(xx,y-.016,z+.029+j*.006),(.045,.002,.002),steel,server)
    box('Drive_LED',(xx+.023,y-.019,z+h-.014),(.003,.003,.003),green,server)
box('Power_button',(x+w/2-.034,y-.011,z+h/2),(.009,.008,.009),green,server,.003)
a=C['ac'];ac=group('AC_Detailed',bpy.data.objects['Air_Conditioner_01']);D=a['depth'];L=a['length'];H=a['height'];Y=a['center_y'];Z=a['bottom']
# The front is +X; length runs along Y. Separate upper shell leaves an actual lower outlet recess.
box('AC_upper_shell',(D/2,Y,Z+.1875),(D,L-.072,.225),ivory,ac,.022)
box('AC_bottom_shell',(D/2,Y,Z+.021),(D,L-.072,.042),ivory,ac,.014)
for side in [-1,1]:box('AC_end_cheek',(D/2,Y+side*(L/2-.018),Z+H/2),(D,.036,H-.012),ivory,ac,.015)
box('AC_outlet_dark_recess',(D-.045,Y,Z+.061),(.015,L-.075,.064),dark,ac,.006)
for i in range(11):box('AC_vertical_vane_%02d'%i,(D-.018,Y-(L-.1)/2+i*(L-.1)/10,Z+.06),(.046,.005,.043),ivory,ac,.001)
for zz in [.044,.071]:
    blade=box('AC_front_louver',(D-.004,Y,Z+zz),(.034,L-.075,.008),ivory,ac,.002);blade.rotation_euler.y=math.radians(-20)
box('AC_top_return_dark',(D*.48,Y,Z+H+.001),(D*.64,L-.1,.003),dark,ac,.004)
for i in range(29):box('AC_top_return_grille_%02d'%i,(D*.48,Y-(L-.12)/2+i*(L-.12)/28,Z+H+.004),(D*.66,.007,.006),ivory,ac,.002)
box('AC_display',(D+.001,Y+.25,Z+.205),(.002,.045,.023),dark,ac,.002)
ac['detail_status']='Front outlet and top return grille visually inferred, not measured'
# Hide enclosure only in the viewport for an unobstructed equipment demonstration.
for o in bpy.data.objects['Building'].children_recursive:o.hide_set(True)
for o in bpy.context.scene.objects:
    if o.type in {'LIGHT','CAMERA'}:o.hide_set(True)
bpy.ops.object.select_all(action='DESELECT')
for o in server.children_recursive:o.select_set(True)
bpy.context.view_layer.objects.active=bpy.data.objects['Server_front_bezel']
for area in bpy.context.screen.areas:
    for space in area.spaces:
        if space.type=='VIEW_3D':
            space.shading.color_type='MATERIAL';space.overlay.show_extras=False
            space.region_3d.view_location=Vector((x,y+.2,1.2));space.region_3d.view_distance=3.5
            space.region_3d.view_rotation=Vector((2,-5,2)).to_track_quat('Z','Y')
out=ROOT/'blender/scenes/data_center_lab_v2.blend'
bpy.ops.wm.save_as_mainfile(filepath=str(out))
report={'server_dimensions_m':[w,depth,h],'server_bottom_m':z,'ac_dimensions_m':[L,D,H],'note':'Original equipment retained hidden. Building temporarily hidden in viewport only.'}
(ROOT/'blender/scenes/refinement_v2.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
print('Refinement saved:',out)

