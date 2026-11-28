"""Update current v2: four lower exhausts, upper SSD bays and rear fixing rails."""
import bpy, math, json
from pathlib import Path
from mathutils import Vector
assert Path(bpy.data.filepath).name=='data_center_lab_v2.blend'
root=bpy.data.objects['Server_Detailed'];rack=bpy.data.objects['Rack_01']
assert not bpy.data.objects.get('Rear_lower_fans_v2'),'Already applied'
dark=bpy.data.materials['Vent interior'];metal=bpy.data.materials['Brushed chassis'];trim=bpy.data.materials['Server graphite'];green=bpy.data.materials['Status green']
def group(name,parent):
    o=bpy.data.objects.new(name,None);bpy.context.scene.collection.objects.link(o);o.parent=parent;return o
def box(name,pos,size,mat,parent):
    bpy.ops.mesh.primitive_cube_add(size=1,location=pos);o=bpy.context.object;o.name=name;o.dimensions=size;bpy.ops.object.transform_apply(location=False,rotation=False,scale=True);o.parent=parent;o.data.materials.append(mat);return o
# Keep previous three-fan components hidden for comparison; retain the back panel.
for o in list(root.children_recursive):
    if o.name.startswith(('Rear_fan_','Rear_guard_spoke')):o.hide_set(True);o.hide_render=True
ch=bpy.data.objects['Server_chassis_v2'];x=ch.location.x;y=ch.location.y+ch.dimensions.y/2+.003;H=.15;base=.66
fans=group('Rear_lower_fans_v2',root);ssd=group('Rear_upper_SSD_bays',root)
box('Rear_mid_divider',(x,y+.01,base+H/2),(.45,.012,.003),metal,root)
for i in range(4):
    xx=x+(i-1.5)*.107;zz=base+H/4
    # 65 mm fan diameter fits within the lower 75 mm zone.
    bpy.ops.mesh.primitive_cylinder_add(vertices=48,radius=.0325,depth=.008,location=(xx,y+.008,zz),rotation=(math.pi/2,0,0));o=bpy.context.object;o.name='Rear_lower_fan_%02d'%i;o.parent=fans;o.data.materials.append(trim)
    for radius in [.014,.023,.0315]:
        bpy.ops.mesh.primitive_torus_add(major_radius=radius,minor_radius=.0012,major_segments=40,minor_segments=6,location=(xx,y+.014,zz),rotation=(math.pi/2,0,0));o=bpy.context.object;o.name='Lower_fan_guard';o.parent=fans;o.data.materials.append(metal)
    for angle in [0,math.pi/3,2*math.pi/3]:
        o=box('Lower_fan_spoke',(xx,y+.015,zz),(.064,.003,.002),metal,fans);o.rotation_euler.y=angle
    box('Lower_fan_hub',(xx,y+.017,zz),(.009,.005,.009),dark,fans)
    box('SSD_caddy_%02d'%i,(xx,y+.009,base+3*H/4),(.096,.014,.056),trim,ssd)
    box('SSD_latch_%02d'%i,(xx,y+.019,base+.095),(.073,.008,.009),metal,ssd)
    box('SSD_LED_%02d'%i,(xx+.036,y+.019,base+.129),(.004,.004,.004),green,ssd)
    for j in range(3):box('SSD_vent',(xx,y+.018,base+.109+j*.006),(.072,.002,.002),dark,ssd)
# Match existing front vertical mounting strips at both rear sides.
rails=group('Rear_mounting_rails',rack)
front=bpy.data.objects['Server_front_bezel'].location.y
for side in [-1,1]:
    xx=x+side*.245
    box('Rear_vertical_fixing_strip',(xx,y+.027,1.065),(.025,.025,1.87),metal,rails)
    # Fix the server to these rails at rear, matching front mounting ears.
    box('Rear_mounting_ear',(x+side*.249,y+.025,base+H/2),(.018,.018,H),metal,root)
    for yy,sgn in [(front-.021,-1),(y+.042,1)]:
        for zz in [base+.025,base+H-.025]:
            bpy.ops.mesh.primitive_cylinder_add(vertices=16,radius=.004,depth=.003,location=(xx,yy,zz),rotation=(math.pi/2,0,0));o=bpy.context.object;o.name='Mounting_screw';o.parent=root;o.data.materials.append(dark)
root['rear_layout']='Upper 75 mm: 4 provisional SSD caddies; lower 75 mm: 4 x 65 mm fan grilles'
bpy.ops.object.select_all(action='DESELECT')
for area in bpy.context.screen.areas:
    for s in area.spaces:
        if s.type=='VIEW_3D':
            s.region_3d.view_location=Vector((x,y-.08,base+.1));s.region_3d.view_distance=1.4;s.region_3d.view_rotation=Vector((.5,5,1)).to_track_quat('Z','Y');s.overlay.show_overlays=False
p=Path(bpy.data.filepath).with_name('refinement_v2.json');d=json.loads(p.read_text());d['rear_exhaust']='4 fans, diameter 0.065 m in lower 0.075 m zone';d['rear_upper']='4 provisional SSD bays in upper 0.075 m zone';d['mounting']='Existing front strips retained; paired rear vertical strips and ears added';p.write_text(json.dumps(d,indent=2))
bpy.context.area.type='VIEW_3D';bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
