"""Export the energy lab and its indoor telemetry markers for the web viewer."""

import json
from pathlib import Path
import re

import bpy
from mathutils import Vector


ROOT = Path(__file__).resolve().parents[2]
SCENE = ROOT / "blender" / "scenes" / "data_center_lab_energy.blend"
OUTPUT = ROOT / "web" / "public" / "models" / "data_center_lab.glb"


def bounds(objects):
    points = [obj.matrix_world @ Vector(corner)
              for obj in objects if obj.type == "MESH" and not obj.hide_render
              for corner in obj.bound_box]
    return tuple(Vector(fn(point[axis] for point in points) for axis in range(3))
                 for fn in (min, max))


def add_empty(name, parent):
    obj = bpy.data.objects.new(name, None)
    bpy.context.scene.collection.objects.link(obj)
    obj.parent = parent
    return obj


def group_objects(name, parent, objects, device_id=None):
    group = add_empty(name, parent)
    if device_id:
        group["device_id"] = device_id
    bpy.context.view_layer.update()
    for obj in objects:
        world = obj.matrix_world.copy()
        obj.parent = group
        obj.matrix_world = world


def group_device_instances(name, device_id, parent, collection):
    def part_name(obj):
        return re.sub(r"\.\d{3,}$", "", obj.name)

    def center_x(obj):
        low, high = bounds([obj])
        return (low.x + high.x) / 2

    originals = [obj for obj in collection.objects if not obj.parent]
    group_objects(f"{name}_01", parent, originals, f"{device_id}_01")

    # Blender duplicates the later units as individual meshes. Order copies of
    # each part by their world-space center to recover the two separate units.
    counts = {}
    for obj in originals:
        key = part_name(obj)
        counts[key] = counts.get(key, 0) + 1
    candidates = {key: [] for key in counts}
    for obj in bpy.context.scene.objects:
        if obj.type == "MESH" and not obj.parent and part_name(obj) in candidates:
            candidates[part_name(obj)].append(obj)

    second, third = [], []
    for key, count in counts.items():
        matching = sorted(candidates[key], key=center_x)
        if len(matching) != 2 * count:
            raise ValueError(f"{name}: expected {2 * count} copies of {key}, found {len(matching)}")
        second.extend(matching[:count])
        third.extend(matching[count:])
    group_objects(f"{name}_02", parent, second, f"{device_id}_02")
    group_objects(f"{name}_03", parent, third, f"{device_id}_03")


def anchor_locations(objects):
    # The energy floor extends beyond the room. Use the glazing footprint
    # for the indoor XY bounds and the floor surface for the base height.
    room_min, room_max = bounds([objects["Roof_glass"]])
    room_max.z = room_min.z
    _, floor_max = bounds([objects["Floor"]])
    room_min.z = floor_max.z

    front = objects["Server front • 12 hot-swap bays"]
    rear = objects["Server rear • expansion and power"]
    front_min, front_max = bounds(front.children_recursive)
    rear_min, rear_max = bounds(rear.children_recursive)
    outlet_min, outlet_max = bounds([objects["AC_front_louver"], objects["AC_front_louver.001"]])
    return_min, return_max = bounds([objects["AC_top_return_dark"]])
    return_grille = [obj for obj in objects["AC_Detailed"].children if obj.name.startswith("AC_top_return_grille_")]
    _, grille_max = bounds(return_grille)
    outlet_center = (outlet_min + outlet_max) * .5
    return_center = (return_min + return_max) * .5
    left_min, left_max = bounds(objects["Glass_Wall_Left"].children_recursive)
    right_min, right_max = bounds(objects["Glass_Wall_Right"].children_recursive)

    def mix(low, high, fraction):
        return low + (high - low) * fraction

    points = {
        "ac_outlet": (outlet_max.x + .035, outlet_center.y, outlet_center.z),
        "ac_return": (return_center.x, return_center.y, grille_max.z + .025),
        "PT_11": (mix(room_min.x, room_max.x, .3), (room_min.y + room_max.y) * .5, room_min.z + .015),
        "PT_12": (mix(room_min.x, room_max.x, .7), (room_min.y + room_max.y) * .5, room_min.z + .015),
    }
    for key, x, y in (("room_center", .5, .5), ("DEV_21", .5, .1), ("DEV_22", .5, .9),
                      ("DEV_23", .1, .5), ("DEV_24", .9, .5)):
        points[key] = (mix(room_min.x, room_max.x, x), mix(room_min.y, room_max.y, y),
                       mix(room_min.z, room_max.z, .55))

    for key, fraction in (("left", .25), ("right", .75)):
        points[f"server_inlet_{key}"] = (mix(front_min.x, front_max.x, fraction),
                                         front_min.y - .04, (front_min.z + front_max.z) * .5)
    # Outlet labels are read from the rear, facing the exhaust.
    for key, fraction in (("left", .9), ("left_mid", .63), ("right_mid", .37), ("right", .1)):
        points[f"server_outlet_{key}"] = (mix(rear_min.x, rear_max.x, fraction),
                                          rear_max.y + .04, (rear_min.z + rear_max.z) * .5)

    for offset, y in enumerate((.7, .3)):
        points[f"PT_{13 + offset}"] = (left_max.x + .015, mix(left_min.y, left_max.y, y),
                                        (left_min.z + left_max.z) * .5)
        points[f"PT_{15 + offset}"] = (right_min.x - .015, mix(right_min.y, right_max.y, y),
                                        (right_min.z + right_max.z) * .5)
        points[f"PT_{17 + offset}"] = ((room_min.x + room_max.x) * .5,
                                        mix(room_min.y, room_max.y, y), room_max.z - .015)

    for name, point in points.items():
        if not all(low < value < high for low, value, high in zip(room_min, point, room_max)):
            raise ValueError(f"{name} is outside the glass room: {point}")
    return points


def main():
    if Path(bpy.data.filepath).resolve() != SCENE:
        bpy.ops.wm.open_mainfile(filepath=str(SCENE))
    objects = bpy.data.objects
    if objects.get("Floor") is None:
        # Keep the existing telemetry parent name in the exported model.
        objects["Energy bay floor"].name = "Floor"
    points = anchor_locations(objects)
    registry = json.loads((ROOT / "configs" / "devices.json").read_text(encoding="utf-8"))
    bindings = {}
    for entry in [*registry["devices"], *registry["probes"]]:
        if twin := entry.get("twin"):
            key = twin.get("group") or entry["id"]
            parent = twin["objectName"]
            if bindings.setdefault(key, parent) != parent:
                raise ValueError(f"Inconsistent scene parents for {key}")
    if bindings.keys() != points.keys():
        raise ValueError(f"Unmatched telemetry anchors: {bindings.keys() ^ points.keys()}")

    for key, parent_name in bindings.items():
        parent = objects[parent_name]
        anchor = add_empty(f"SensorAnchor__{key}", parent)
        anchor.location = parent.matrix_world.inverted() @ Vector(points[key])

    outer = next(col for col in bpy.data.collections if col.name.startswith("01 •"))
    walls = [obj for obj in outer.objects
             if obj.name.startswith(("Outside side wall", "Side wall", "Rear window",
                                     "Rear wall", "Rear glass", "Interior stone sill"))]
    group_objects("Lab_Walls", None, walls)
    equipment = objects["Equipment"]
    for number, name, device_id in (("02", "Solar_Panel", "PV"),
                                    ("03", "Generator_Bike", "BIKE")):
        collection = next(col for col in bpy.data.collections if col.name.startswith(f"{number} •"))
        group_device_instances(name, device_id, equipment, collection)
    battery = next(col for col in bpy.data.collections if col.name.startswith("04 •"))
    group_objects("Battery_01", equipment, [obj for obj in battery.objects if not obj.parent], "BATTERY_01")

    cable_runs = next(col for col in bpy.data.collections if col.name.startswith("06 •"))
    cable_clips = [obj for obj in objects if obj.name.startswith("Rack output cable clip") and not obj.parent]
    group_objects("Equipment_Cables", objects["Equipment"],
                  [obj for obj in cable_runs.objects if not obj.parent] + cable_clips)

    # Keep the indoor equipment visible through the glass in the monitoring view.
    for name, alpha in (("Roof glass • clear laminated", .11), ("Clean lab glazing • low glare", .15)):
        material = bpy.data.materials[name]
        material.surface_render_method = "BLENDED"
        shader = next(node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
        shader.inputs["Alpha"].default_value = alpha
        shader.inputs["Metallic"].default_value = 0
        shader.inputs["Roughness"].default_value = .32
        shader.inputs["Coat Weight"].default_value = 0

    bpy.ops.export_scene.gltf(filepath=str(OUTPUT), export_format="GLB", use_renderable=True,
                              export_extras=True, export_cameras=False, export_lights=False)
    print(f"Exported {len(points)} indoor telemetry anchors to {OUTPUT.name}")


if __name__ == "__main__":
    main()
