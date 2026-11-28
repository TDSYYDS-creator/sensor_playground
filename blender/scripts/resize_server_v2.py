"""Apply to the open v2; height is a provisional visual revision, not a measurement."""
import bpy, math, json
from pathlib import Path
from mathutils import Vector
assert Path(bpy.data.filepath).name=='data_center_lab_v2.blend'
root=bpy.data.objects['Server_Detailed'];base=.66;H=.15
# Set absolute dimensions: previous manual per-object scaling must not compound.
for o in root.children_recursive:
    n=o.name
    if n.startswith('Rear_'):continue
    if n=='Server_chassis_v2':o.dimensions.z=H-.004;o.location.z=base+H/2
    elif n=='Server_front_bezel' or n.startswith('Rack_mount_ear'):o.dimensions.z=H;o.location.z=base+H/2
    elif n.startswith('Rack_handle'):o.dimensions.z=H*.65;o.location.z=base+H/2
    elif n.startswith('Drive_caddy'):o.dimensions.z=H*.77;o.location.z=base+H/2
    elif n.startswith('Drive_latch'):o.dimensions.z=.012;o.location.z=base+.025
    elif n.startswith('Drive_LED'):o.dimensions.z=.003;o.location.z=base+H-.02
    elif n=='Power_button':o.dimensions.z=.009;o.location.z=base+H/2
    elif n.startswith('Drive_vent'):o.location.z=base+2*(o.location.z-base);o.dimensions.z=.003
dark=bpy.data.materials['Vent interior'];metal=bpy.data.materials['Brushed chassis'];trim=bpy.data.materials['Server graphite']
def box(name,pos,size,mat):
    bpy.ops.mesh.primitive_cube_add(size=1,location=pos);o=bpy.context.object;o.name=name;o.dimensions=size;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);o.parent=root;o.data.materials.append(mat);return o
ch=bpy.data.objects['Server_chassis_v2'];x=ch.location.x;y=ch.location.y+ch.dimensions.y/2+.003;z=base+H/2
assert not bpy.data.objects.get('Rear_exhaust_panel'),'Rear exhaust already added'
box('Rear_exhaust_panel',(x,y,z),(.45,.008,H-.012),dark)
for i in range(3):
    xx=x+(i-1)*.135
    # Fan axis points out of rear (+Y). Dark recess, circular guard and radial spokes.
    bpy.ops.mesh.primitive_cylinder_add(vertices=48,radius=.052,depth=.009,location=(xx,y+.007,z),rotation=(math.pi/2,0,0));o=bpy.context.object;o.name='Rear_fan_recess';o.parent=root;o.data.materials.append(trim)
    for rad in [.025,.038,.051]:
        bpy.ops.mesh.primitive_torus_add(major_radius=rad,minor_radius=.0016,major_segments=40,minor_segments=6,location=(xx,y+.015,z),rotation=(math.pi/2,0,0));o=bpy.context.object;o.name='Rear_fan_guard';o.parent=root;o.data.materials.append(metal)
    for angle in [0,math.pi/3,2*math.pi/3]:
        o=box('Rear_guard_spoke',(xx,y+.017,z),(.103,.003,.003),metal);o.rotation_euler.y=angle
    box('Rear_fan_hub',(xx,y+.019,z),(.016,.006,.016),trim)
root['height_m']=H;root['height_status']='Provisional visual enlargement requested by user; original annotation 0.075 m'
bpy.ops.object.select_all(action='DESELECT')
for area in bpy.context.screen.areas:
    for s in area.spaces:
        if s.type=='VIEW_3D':
            s.region_3d.view_location=Vector((x,y-.15,z+.05));s.region_3d.view_distance=1.65;s.region_3d.view_rotation=Vector((1,5,1.8)).to_track_quat('Z','Y');s.overlay.show_overlays=False
report=Path(bpy.data.filepath).with_name('refinement_v2.json');d=json.loads(report.read_text());d['server_dimensions_m'][2]=H;d['server_height_status']='provisional visual adjustment';d['rear_exhaust']='3 fan grilles, approximate geometry';report.write_text(json.dumps(d,indent=2))
bpy.context.area.type='VIEW_3D'
bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
