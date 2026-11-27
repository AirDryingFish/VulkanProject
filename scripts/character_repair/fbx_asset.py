"""Patch the source FBX tree so its skeleton, bind poses and material connections survive."""

from collections import defaultdict
from pathlib import PureWindowsPath

import numpy as np
from io_scene_fbx import encode_bin, parse_fbx


def child(node, name):
    return next(item for item in node.elems if item.id == name)


def name_of(node):
    return node.props[1].split(b"\0\1")[0].decode("utf-8")


def scene_positions(mesh):
    xyz = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    mesh.vertices.foreach_get("co", xyz.ravel())
    return xyz


def scene_weights(obj):
    names = [g.name for g in obj.vertex_groups]
    return [{names[g.group]: g.weight for g in v.groups if g.weight > 0} for v in obj.data.vertices]


def normalized(rows):
    length = np.linalg.norm(rows, axis=1, keepdims=True)
    return rows / np.maximum(length, 1e-20)


def transport_normals(layer, triangles, original, repaired):
    """Transport split custom normals using the local change of area-weighted surface direction."""
    if (child(layer, b'MappingInformationType').props[0] != b'ByPolygonVertex' or
            child(layer, b'ReferenceInformationType').props[0] != b'Direct'):
        raise ValueError("This profile expects direct FBX polygon-corner normals")
    field = child(layer, b'Normals')
    corners = triangles.ravel()
    normals = np.asarray(field.props[0]).reshape(-1, 3).copy()
    keys = np.column_stack((original[corners], normals.round(5)))
    _, groups = np.unique(keys, axis=0, return_inverse=True)

    def directions(positions):
        xyz = positions[triangles]
        area = np.cross(xyz[:, 1] - xyz[:, 0], xyz[:, 2] - xyz[:, 0])
        sums = np.zeros((int(groups.max()) + 1, 3))
        for n in range(3):
            np.add.at(sums, groups[n::3], area)
        return normalized(sums)[groups]

    old, new = directions(original), directions(repaired)
    changed = np.linalg.norm(old - new, axis=1) > 1e-9
    old, new = old[changed], new[changed]
    turn = np.cross(old, new)
    dot = np.sum(old * new, axis=1, keepdims=True)
    # Minimal rotation leaves authored normal splits intact on rigidly moving patches.
    initial = normals[changed]
    first = np.cross(turn, initial)
    result = initial + first + np.cross(turn, first) / np.maximum(1 + dot, 1e-12)
    reversed_rows = dot[:, 0] < -0.999999
    if reversed_rows.any():
        axis = old[reversed_rows]
        basis = np.eye(3)[np.argmin(np.abs(axis), axis=1)]
        tangent = normalized(np.cross(axis, basis))
        vector = initial[reversed_rows]
        result[reversed_rows] = 2 * tangent * np.sum(tangent * vector, axis=1, keepdims=True) - vector
    normals[changed] = normalized(result)
    field.props[0] = normals.ravel()
    return int(changed.sum())


def patch_positions(geom, mesh, baseline):
    field = child(geom, b'Vertices')
    original = np.asarray(field.props[0]).reshape(-1, 3)
    if not np.array_equal(original.astype(np.float32), baseline):
        raise ValueError("Blender and FBX control-point coordinates or order differ")
    updated = scene_positions(mesh)
    changed = np.any(updated != baseline, axis=1)
    if not changed.any():
        return 0, 0
    indices = np.asarray(child(geom, b'PolygonVertexIndex').props[0]).reshape(-1, 3)
    if not ((indices[:, :2] >= 0).all() and (indices[:, 2] < 0).all()):
        raise ValueError("This geometry profile expects triangles")
    triangles = np.where(indices < 0, ~indices, indices)
    loops = np.empty(len(mesh.loops), np.int32)
    mesh.loops.foreach_get('vertex_index', loops)
    if not np.array_equal(loops, triangles.ravel()):
        raise ValueError("Blender and FBX polygon-corner order differ")
    repaired = original.copy()
    repaired[changed] = updated[changed]
    count = sum(transport_normals(layer, triangles, original, repaired)
                for layer in geom.elems if layer.id == b'LayerElementNormal')
    field.props[0] = repaired.ravel()
    return int(changed.sum()), count


def patch_weights(clusters, original, updated):
    edits = defaultdict(dict)
    for idx, (old, new) in enumerate(zip(original, updated, strict=True)):
        if old == new:
            continue
        for bone in old.keys() | new.keys():
            if old.get(bone) != new.get(bone):
                edits[bone][idx] = new.get(bone, 0)
    for bone, changes in edits.items():
        if bone not in clusters:
            raise ValueError(f"Missing FBX bind cluster for {bone}")
        node = clusters[bone]
        ids, values = child(node, b'Indexes'), child(node, b'Weights')
        pairs = dict(zip(ids.props[0], values.props[0], strict=True))
        for idx, weight in changes.items():
            if weight > 0:
                pairs[idx] = weight
            else:
                pairs.pop(idx, None)
        ids.props[0] = np.fromiter(pairs, dtype=np.int32)
        values.props[0] = np.fromiter(pairs.values(), dtype=np.float64)
    return len(edits)


def patch_images(objects, dest, replacements):
    for label, path in replacements.items():
        video, = [n for n in objects if n.id == b'Video' and name_of(n) == label]
        old_name = PureWindowsPath(child(video, b'RelativeFilename').props[0].decode()).name.encode()
        new_name = path.name.encode()
        targets = [video, *[n for n in dest[video.props[0]] if n.id == b'Texture']]
        for target in targets:
            for item in target.elems:
                fields = item.elems if item.id == b'Properties70' else [item]
                for field in fields:
                    if field.id in (b'Filename', b'FileName', b'RelativeFilename', b'P'):
                        for i, value in enumerate(field.props):
                            if isinstance(value, bytes) and value.endswith(old_name):
                                field.props[i] = value[:-len(old_name)] + new_name
        child(video, b'Content').props[0] = path.read_bytes()


_PROPERTY_TYPES = {
    'B': 'bool', 'C': 'char', 'Z': 'int8', 'Y': 'int16', 'I': 'int32', 'L': 'int64',
    'F': 'float32', 'D': 'float64', 'R': 'bytes', 'S': 'string', 'f': 'float32_array',
    'd': 'float64_array', 'i': 'int32_array', 'l': 'int64_array', 'b': 'bool_array', 'c': 'byte_array'
}


def encode(node):
    result = encode_bin.FBXElem(node.id)
    for key, value in zip(node.props_type, node.props, strict=True):
        getattr(result, 'add_' + _PROPERTY_TYPES[chr(key)])(value)
    result.elems.extend(encode(item) for item in node.elems)
    return result


def write_repaired(source, target, meshes, before, replacements):
    root, version = parse_fbx.parse(str(source))
    objects = child(root, b'Objects').elems
    by_id = {item.props[0]: item for item in objects}
    src, dest = defaultdict(list), defaultdict(list)
    for conn in child(root, b'Connections').elems:
        _, a, b = conn.props[:3]
        if a in by_id and b in by_id:
            src[b].append(by_id[a])
            dest[a].append(by_id[b])
    models = {name_of(item): item for item in objects if item.id == b'Model' and item.props[2] == b'Mesh'}
    changes = {}
    for obj in meshes:
        geom, = [item for item in src[models[obj.name].props[0]] if item.id == b'Geometry']
        pos, weights = before[obj.name]
        vertices, normals = patch_positions(geom, obj.data, pos)
        skins = [n for n in src[geom.props[0]] if n.id == b'Deformer' and n.props[2] == b'Skin']
        clusters = {}
        for skin in skins:
            for cluster in src[skin.props[0]]:
                bone, = [n for n in src[cluster.props[0]] if n.id == b'Model']
                clusters[name_of(bone)] = cluster
        changes[obj.name] = {'control_points': vertices, 'corner_normals': normals,
                             'skin_clusters': patch_weights(clusters, weights, scene_weights(obj))}
    patch_images(objects, dest, replacements)
    with encode_bin.FBXElem.enable_multithreading_cm():
        encoded = encode(root)
    encode_bin.write(str(target), encoded, version)
    return changes
