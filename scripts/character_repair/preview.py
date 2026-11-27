"""Matched material renders for the supplied character or another upright, front -Y A-pose."""

import bpy
from mathutils import Vector


def _aim(obj, target):
    obj.rotation_euler = (target - obj.location).to_track_quat('-Z', 'Y').to_euler()


def _light(center, height, offset, power, size, color):
    bpy.ops.object.light_add(type='AREA', location=center + Vector(offset) * height)
    light = bpy.context.object
    light.data.shape = 'DISK'
    light.data.size = size * height
    light.data.energy = power * height ** 2
    light.data.color = color
    _aim(light, center)


def framing(meshes):
    shape = [obj.matrix_world @ Vector(vertex) for obj in meshes for vertex in obj.bound_box]
    low = Vector([min(v[i] for v in shape) for i in range(3)])
    high = Vector([max(v[i] for v in shape) for i in range(3)])
    height = high.z - low.z
    return (low + high) / 2, height


def render(frame, output, prefix):
    center, height = frame
    scene = bpy.context.scene
    scene.world = bpy.data.worlds.new('Inspection studio')
    scene.world.use_nodes = True
    background = scene.world.node_tree.nodes.get('Background')
    background.inputs[0].default_value = (.40, .42, .47, 1)
    background.inputs[1].default_value = .7
    scene.render.engine = 'CYCLES'
    scene.cycles.samples = 32
    scene.cycles.seed = 16
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    scene.render.film_transparent = True
    scene.view_settings.view_transform = 'AgX'
    # Fall back to the factory CPU device on systems without OptiX.
    prefs = bpy.context.preferences.addons['cycles'].preferences
    try:
        prefs.compute_device_type = 'OPTIX'
        prefs.get_devices()
        if any(device.type == 'OPTIX' for device in prefs.devices):
            for device in prefs.devices:
                device.use = device.type == 'OPTIX'
            scene.cycles.device = 'GPU'
    except (TypeError, RuntimeError):
        scene.cycles.device = 'CPU'
    upper = center + Vector((0, 0, .22)) * height
    _light(upper, height, (-.82, -1.54, 1.10), 60, 1.32, (1, .94, .87))
    _light(upper, height, (1.1, -.77, .39), 30, 1.26, (.86, .92, 1))
    _light(upper, height, (.33, .71, .71), 36, .93, (1, .93, .83))
    bpy.ops.object.camera_add()
    camera = bpy.context.object
    scene.camera = camera
    camera.data.type = 'ORTHO'
    output.mkdir(exist_ok=True)
    # Targets are relative to the standing character. Keep both views at the same scale across reruns.
    for tag, shift, scale, width, pixels_y in (
        ('front', (0, 0, 0), 1.09, 690, 1050),
        ('hair', (0, -.02, .39), .185, 900, 640),
        ('cloth', (.09, 0, .255), .225, 900, 640),
    ):
        target = center + Vector(shift) * height
        camera.location = target + Vector((-.06 if tag != 'front' else 0, -1.65, .04)) * height
        _aim(camera, target)
        camera.data.ortho_scale = scale * height
        scene.render.resolution_x = width
        scene.render.resolution_y = pixels_y
        scene.render.resolution_percentage = 100
        scene.render.filepath = str(output / f'{prefix}-{tag}.png')
        bpy.ops.render.render(write_still=True)
