"""Repair a rigged Figuro FBX and publish the embedded-texture copy after a fresh import.

The default profile selects the supplied Figuro A-pose's garment and curl shells.
Choose a Python with NumPy, SciPy and Pillow for the texture workers:
  export CHARACTER_REPAIR_PYTHON=/path/to/python
Run from the project root:
  blender -b --factory-startup --python-exit-code 1 -P scripts/character_repair/run.py -- input.fbx new-output-dir --previews
For another upright character on a compatible rig, first inventory its meshes,
UV maps and component seeds with --inspect input.fbx new-inventory.json.
Use the inventory's example profile as a template for --profile your-profile.json.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

import bpy
import numpy as np

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fbx_asset
import geometry


def import_asset(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=str(path), use_image_search=False)
    return sorted((obj for obj in bpy.context.scene.objects if obj.type == 'MESH'), key=lambda obj: obj.name)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def array_hash(collection, attribute, size, dtype):
    data = np.empty(len(collection) * size, dtype)
    collection.foreach_get(attribute, data)
    return sha256(data.tobytes())


def mesh_contracts(meshes):
    results = {}
    for obj in meshes:
        mesh = obj.data
        results[obj.name] = {
            'vertices': len(mesh.vertices), 'polygons': len(mesh.polygons),
            'corners': array_hash(mesh.loops, 'vertex_index', 1, np.int32),
            'face_sizes': array_hash(mesh.polygons, 'loop_total', 1, np.int32),
            'uv': {uv.name: array_hash(uv.uv, 'vector', 2, np.float32) for uv in mesh.uv_layers},
            'materials': [m.name for m in mesh.materials],
            'face_materials': array_hash(mesh.polygons, 'material_index', 1, np.int32),
            'transform': np.asarray(obj.matrix_world).tolist(),
        }
    return results


def bind_contract():
    signature = hashlib.sha256()
    bones = 0
    for armature in sorted(bpy.data.armatures, key=lambda arm: arm.name):
        for bone in sorted(armature.bones, key=lambda b: b.name):
            signature.update(json.dumps([armature.name, bone.name, bone.parent.name if bone.parent else None]).encode())
            signature.update(np.asarray(bone.matrix_local).tobytes())
            bones += 1
    return {'bones': bones, 'sha256': signature.hexdigest()}


def verify_weights(obj, weights):
    actual = fbx_asset.scene_weights(obj)
    for i, (a, b) in enumerate(zip(weights, actual, strict=True)):
        if a.keys() != b.keys() or any(abs(a[key] - b[key]) > 1e-6 for key in a):
            raise ValueError(f"Imported weights differ on {obj.name}, control point {i}")


def packed_hashes():
    return {img.name: sha256(img.packed_file.data) for img in bpy.data.images if img.packed_file}


def repair(source, destination, profile, previews=False):
    from weights import FIGURO, pose_vertices, repair as repair_weights
    from texture import repair_textures
    from texture_relief import FIGURO_RELIEF, repair_normal

    if destination.exists():
        raise FileExistsError(f"Use a new output directory: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".character-repair-", dir=destination.parent) as scratch:
        work = Path(scratch)
        deliver = work / 'verified'
        deliver.mkdir()
        meshes = import_asset(source)
        if previews:
            from preview import framing, render
            frame = framing(meshes)
        contracts = mesh_contracts(meshes)
        bind = bind_contract()
        packed = packed_hashes()
        before = {o.name: (fbx_asset.scene_positions(o.data), fbx_asset.scene_weights(o)) for o in meshes}
        report = {'source': source.name, 'source_sha256': sha256(source.read_bytes()), 'blender': bpy.app.version_string}
        weight_profile = profile.get('weights', FIGURO)
        if weight_profile['mesh'] not in contracts or contracts[weight_profile['mesh']]['corners'] != weight_profile['loops_sha256']:
            raise ValueError("Garment topology differs from the weight profile. Use --inspect to locate the target shells.")

        def posed_crossings(objects):
            return {pose: geometry.pose_audit(objects, lambda obj: pose_vertices(obj, pose))
                    for pose in ('wrists', 'wrists_reverse', 'fingers', 'arms')}

        posed_before = posed_crossings(meshes)
        report['texture'] = repair_textures(work, profile=profile.get('texture'))
        report['hair_normal'] = repair_normal(work, profile=profile.get('hair_normal', FIGURO_RELIEF))
        replacements = {}
        for stage in ('texture', 'hair_normal'):
            files = report[stage].pop('replacements')
            if files.keys() & replacements.keys():
                raise ValueError('Two stages target the same original texture')
            report[stage]['embedded_replacements'] = {key: Path(filename).name for key, filename in files.items()}
            replacements.update({key: work / filename for key, filename in files.items()})
        if not replacements or replacements.keys() - packed.keys():
            raise ValueError("Repaired textures must match the original embedded media names")
        for key, path in replacements.items():
            packed[key] = sha256(path.read_bytes())
        report['weights'] = repair_weights(meshes, weight_profile)
        report['geometry'] = geometry.repair(meshes, garment_names=[weight_profile['mesh']])
        target = deliver / (source.stem + '-repaired.fbx')
        report['fbx_edits'] = fbx_asset.write_repaired(source, target, meshes, before, replacements)
        expected = {o.name: (fbx_asset.scene_positions(o.data), fbx_asset.scene_weights(o)) for o in meshes}
        del before
        reopened = import_asset(target)
        if mesh_contracts(reopened) != contracts or bind_contract() != bind:
            raise ValueError('FBX topology, UV, material assignment, object transform or bone bind changed on reimport')
        if packed_hashes() != packed:
            raise ValueError('Unexpected embedded texture bytes after reimport')
        for obj in reopened:
            xyz, weights = expected[obj.name]
            if not np.array_equal(xyz, fbx_asset.scene_positions(obj.data)):
                raise ValueError(f'FBX position mismatch on {obj.name}')
            verify_weights(obj, weights)
        actual_crossings = geometry.audit(reopened)
        if actual_crossings != report['geometry']['after']:
            raise ValueError(f'Crossing counts differ after serialization: {actual_crossings}')
        report['remaining_contacts'] = geometry.remaining_contacts(reopened, weight_profile['mesh'])
        report['posed_intersections'] = {'before': posed_before, 'after_reimport': posed_crossings(reopened)}
        report['round_trip'] = {
            'mesh_contracts': contracts, 'skeleton': bind, 'packed_blender_images': len(packed),
            'verified': ['topology', 'UVs', 'material slots and face assignment', 'skeleton hierarchy and bind matrices',
                         'object transforms', 'control points', 'skin weights', 'embedded image bytes', 'rest intersections'],
            'output_sha256': sha256(target.read_bytes()),
        }
        (deliver / 'repair-report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + '\n')
        if previews:
            render(frame, deliver / 'previews', 'repaired')
            import_asset(source)
            render(frame, deliver / 'previews', 'original')
        deliver.rename(destination)
        print(f'Verified FBX: {destination / target.name}', flush=True)


def inspect_asset(source, destination):
    from weights import FIGURO, inventory
    from texture import FIGURO_TEXTURE
    from texture_relief import FIGURO_RELIEF

    meshes = import_asset(source)
    result = {
        'source': source.name, 'mesh_shells': inventory(meshes), 'rest_intersections': geometry.audit(meshes),
        'materials': {m.name: [node.image.name for node in m.node_tree.nodes if node.type == 'TEX_IMAGE' and node.image]
                      for m in bpy.data.materials if m.node_tree},
        'embedded_images': {i.name: list(i.size) for i in bpy.data.images if i.packed_file},
        'example_profile_for_supplied_figuro': {'weights': FIGURO, 'texture': FIGURO_TEXTURE, 'hair_normal': FIGURO_RELIEF},
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('x') as output:
        json.dump(result, output, indent=2, ensure_ascii=False, allow_nan=False)
        output.write('\n')
    print(f'Wrote inspection: {destination}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path, help='New directory for repair, or a new JSON file with --inspect')
    parser.add_argument('--previews', action='store_true', help='Render matched full character, hair and clothing PNGs')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--inspect', action='store_true', help='Inventory materials, garment shell seeds and rest intersections')
    mode.add_argument('--profile', type=Path, help='JSON selectors for a compatible rig: weights, texture and hair_normal')
    args = parser.parse_args(sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else [])
    source = args.source.resolve(strict=True)
    if args.inspect:
        if args.previews:
            parser.error('--previews belongs to repair mode')
        inspect_asset(source, args.output.resolve())
    else:
        profile = json.loads(args.profile.read_text()) if args.profile else {}
        if profile.keys() - {'weights', 'texture', 'hair_normal'}:
            parser.error('Unknown profile field. Use weights, texture and/or hair_normal.')
        repair(source, args.output.resolve(), profile, args.previews)
