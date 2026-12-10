"""Procedural mesh, material, section, lighting, and camera helpers."""

import math

from .geometry import box_parameters, cylinder_rotation

try:
    import bpy
    from mathutils import Vector
except ModuleNotFoundError:
    bpy = None


def require_blender():
    if bpy is None:
        raise RuntimeError("This operation requires Blender's Python runtime")
    return bpy


def mat(name, color, metallic=0.0, rough=0.4, emit=None, strength=0.0, coat=0.0):
    material = require_blender().data.materials.new(name)
    material.diffuse_color = (*color, 1)
    material.use_nodes = True
    inputs = material.node_tree.nodes["Principled BSDF"].inputs
    inputs["Base Color"].default_value = (*color, 1)
    inputs["Metallic"].default_value = metallic
    inputs["Roughness"].default_value = rough
    inputs["Coat Weight"].default_value = coat
    if emit is not None:
        inputs["Emission Color"].default_value = (*emit, 1)
        inputs["Emission Strength"].default_value = strength
    return material


def set_alpha(material, alpha):
    """Set material opacity using the transparency setting available in Blender."""
    material.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = alpha
    if hasattr(material, "surface_render_method"):
        material.surface_render_method = "BLENDED"
    else:
        material.blend_method = "BLEND"


def link(obj, material):
    obj.data.materials.clear()
    obj.data.materials.append(material)
    return obj


def _activate(obj):
    view_layer = require_blender().context.view_layer
    view_layer.objects.active = obj
    for candidate in view_layer.objects:
        candidate.select_set(candidate == obj)


def apply_mods(obj):
    _activate(obj)
    for modifier in list(obj.modifiers):
        bpy.ops.object.modifier_apply(modifier=modifier.name)


def boolean(obj, other, op="DIFFERENCE", keep=False, transfer=False, solver="EXACT"):
    """Apply a boolean and remove its operand, or keep it live."""
    modifier = obj.modifiers.new("Boolean", "BOOLEAN")
    modifier.operation = op
    try:
        modifier.solver = solver
    except (TypeError, ValueError):
        # Blender 4.x uses 'FAST' whereas Blender 5.x renamed that solver to 'FLOAT'.
        fallback = {"FLOAT": "FAST", "FAST": "FLOAT"}.get(solver)
        if fallback is None:
            raise
        modifier.solver = fallback
    modifier.object = other
    if transfer:
        modifier.material_mode = "TRANSFER"
    if not keep:
        apply_mods(obj)
        require_blender().data.objects.remove(other, do_unlink=True)
        return None
    return modifier


def cyl(radius, depth, loc, axis="Z", verts=32, name="Cylinder"):
    require_blender().ops.mesh.primitive_cylinder_add(
        vertices=verts, radius=radius, depth=depth, location=loc,
        rotation=cylinder_rotation(axis),
    )
    obj = bpy.context.active_object
    obj.name = name
    return obj


def box(x0, x1, y0, y1, z0, z1, name="Box"):
    center, dimensions = box_parameters(x0, x1, y0, y1, z0, z1)
    require_blender().ops.mesh.primitive_cube_add(size=1, location=center)
    obj = bpy.context.active_object
    obj.scale = dimensions
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    obj.name = name
    return obj


def bevel(obj, width, seg=2, angle=40):
    modifier = obj.modifiers.new("Bevel", "BEVEL")
    modifier.width = width
    modifier.segments = seg
    modifier.limit_method = "ANGLE"
    modifier.angle_limit = math.radians(angle)
    return modifier


def smooth(obj, angle=None):
    for polygon in obj.data.polygons:
        polygon.use_smooth = True
    if angle is not None and hasattr(require_blender().ops.object, "shade_smooth_by_angle"):
        _activate(obj)
        bpy.ops.object.shade_smooth_by_angle(angle=math.radians(angle))


def empty(name, parent=None, loc=(0, 0, 0)):
    obj = require_blender().data.objects.new(name, None)
    bpy.context.collection.objects.link(obj)
    obj.parent = parent
    obj.location = loc
    return obj


def section_cutter(name, bounds, material, parent=None):
    """Build a render-hidden solid with a planar face for a live boolean cut."""
    cutter = link(box(*bounds, name=name), material)
    cutter.hide_render = True
    cutter.display_type = "WIRE"
    cutter.parent = parent
    return cutter


def section_plane(name, location, width, height, material, parent=None):
    """Build a visible XZ plane to mark the moving section boundary."""
    require_blender().ops.mesh.primitive_plane_add(
        size=1, location=location, rotation=(math.pi / 2, 0, 0),
    )
    plane = bpy.context.active_object
    plane.name = name
    plane.scale = (width, height, 1)
    plane.parent = parent
    plane.visible_shadow = False
    return link(plane, material)


def grid_backdrop(scene, location, size, frequency=0.25, threshold=0.97):
    """Create an emissive grid and match the world to its base color."""
    bpy = require_blender()
    base = (0.010, 0.016, 0.030, 1)
    material = bpy.data.materials.new("Grid backdrop")
    material.use_nodes = True
    nodes, links = material.node_tree.nodes, material.node_tree.links
    nodes.clear()
    output = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    coordinates = nodes.new("ShaderNodeTexCoord")
    separate = nodes.new("ShaderNodeSeparateXYZ")
    merge = nodes.new("ShaderNodeMath")
    merge.operation = "MAXIMUM"
    links.new(coordinates.outputs["Object"], separate.inputs[0])
    for index, axis in enumerate(("X", "Y")):
        scale = nodes.new("ShaderNodeMath")
        scale.operation = "MULTIPLY"
        scale.inputs[1].default_value = frequency
        fraction = nodes.new("ShaderNodeMath")
        fraction.operation = "FRACT"
        line = nodes.new("ShaderNodeMath")
        line.operation = "GREATER_THAN"
        line.inputs[1].default_value = threshold
        links.new(separate.outputs[axis], scale.inputs[0])
        links.new(scale.outputs[0], fraction.inputs[0])
        links.new(fraction.outputs[0], line.inputs[0])
        links.new(line.outputs[0], merge.inputs[index])
    colors = nodes.new("ShaderNodeMix")
    colors.data_type = "RGBA"
    colors.inputs[6].default_value = base
    colors.inputs[7].default_value = (0.020, 0.060, 0.095, 1)
    links.new(merge.outputs[0], colors.inputs[0])
    links.new(colors.outputs[2], emission.inputs["Color"])
    links.new(emission.outputs[0], output.inputs[0])
    bpy.ops.mesh.primitive_plane_add(size=size, location=location, rotation=(math.pi / 2, 0, 0))
    plane = bpy.context.active_object
    plane.name = "Backdrop"
    plane.visible_shadow = False
    link(plane, material)

    world = bpy.data.worlds.new("World")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs[0].default_value = base
    scene.world = world


def area(name, loc, energy, size, color, target=(0, 0, 0)):
    lamp = require_blender().data.lights.new(name, "AREA")
    lamp.energy, lamp.size, lamp.color = energy, size, color
    obj = bpy.data.objects.new(name, lamp)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    obj.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    return obj


def camera_rig(scene, *, clip_start=0.05):
    data = require_blender().data.cameras.new("Camera")
    data.sensor_fit, data.sensor_width, data.lens = "HORIZONTAL", 36, 50
    data.clip_start = clip_start
    camera = bpy.data.objects.new("Camera", data)
    bpy.context.collection.objects.link(camera)
    scene.camera = camera
    target = empty("Camera target")
    track = camera.constraints.new("TRACK_TO")
    track.target, track.track_axis, track.up_axis = target, "TRACK_NEGATIVE_Z", "UP_Y"
    return camera, target


def kf(obj, path, frame, index=-1):
    obj.keyframe_insert(data_path=path, frame=frame, index=index)


def socket_kf(material, name, frame, value):
    socket = material.node_tree.nodes["Principled BSDF"].inputs[name]
    socket.default_value = value
    socket.keyframe_insert("default_value", frame=frame)


def camera_keyframe(camera, target, frame, location, point, lens=None):
    camera.location, target.location = location, point
    kf(camera, "location", frame)
    kf(target, "location", frame)
    if lens is not None:
        camera.data.lens = lens
        kf(camera.data, "lens", frame)


def linearize_keyframes():
    """Set interpolation for baked samples in legacy and layered Blender actions."""
    data = require_blender().data
    for block in [*data.objects, *data.materials, *data.cameras]:
        for animated in (block, getattr(block, "node_tree", None)):
            animation = getattr(animated, "animation_data", None)
            if not animation or not animation.action:
                continue
            action = animation.action
            if hasattr(action, "fcurves"):
                curves = action.fcurves
            else:
                curves = [
                    curve for layer in action.layers for strip in layer.strips
                    for bag in strip.channelbags for curve in bag.fcurves
                ]
            for curve in curves:
                mode = "CONSTANT" if curve.data_path == "hide_render" else "LINEAR"
                for key in curve.keyframe_points:
                    key.interpolation = mode
