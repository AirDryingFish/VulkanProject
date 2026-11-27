"""CurvAI A-pose cape/cuff skin repair and reversible pose probes (Blender Python)."""

import hashlib
import math

import bpy
import numpy as np
from mathutils import Quaternion, Vector


# 经材质预览核对的连通衣片。FBX 在 UV 或法线接缝处会拆分顶点。
FIGURO = {
    "mesh": "GeneratedGarment_0",
    "loops_sha256": "a9713178f66d5570bf1d41ee5a3139af0daf93378414e08630be5640f391b345",
    "cuff_wrist_caps": [0.20, 0.70],
    "shell_seeds": {
        "rear_cape": [4781],
        "mantle": [2485],
        "cuffs_l": [7350, 8853, 8628],
        "cuffs_r": [1029, 1832, 1881],
        "jacket_and_gloves": [0],
    },
}


def _coordinates(mesh):
    co = np.empty(len(mesh.data.vertices) * 3, dtype=np.float32)
    mesh.data.vertices.foreach_get("co", co)
    mat = np.asarray(mesh.matrix_world)
    return co.reshape(-1, 3) @ mat[:3, :3].T + mat[:3, 3]


def _loop_signature(mesh):
    loops = np.empty(len(mesh.data.loops), dtype="<i4")
    mesh.data.loops.foreach_get("vertex_index", loops)
    return hashlib.sha256(loops.tobytes()).hexdigest()


def _shell_labels(mesh, xyz):
    _, welded = np.unique(np.round(xyz, 6), axis=0, return_inverse=True)
    welded = welded.reshape(-1)
    adjacent = [set() for _ in range(int(welded.max()) + 1)]
    for edge in mesh.data.edges:
        a, b = welded[list(edge.vertices)]
        adjacent[a].add(b)
        adjacent[b].add(a)
    labels = np.full(len(adjacent), -1, dtype=np.int32)
    for first in range(len(adjacent)):
        if labels[first] >= 0:
            continue
        pending = [first]
        labels[first] = first
        while pending:
            for neighbor in adjacent[pending.pop()]:
                if labels[neighbor] == -1:
                    labels[neighbor] = first
                    pending.append(neighbor)
    return labels[welded]


def inventory(meshes):
    """列出可供新配置选取的衣片种子、顶点数、世界空间包围盒与拓扑签名。"""
    result = {}
    for mesh in meshes:
        if mesh.type != "MESH" or not mesh.data.vertices:
            continue
        xyz = _coordinates(mesh)
        labels = _shell_labels(mesh, xyz)
        groups = np.argsort(labels, kind="stable")
        splits = np.flatnonzero(np.diff(labels[groups])) + 1
        shells = []
        for indices in np.split(groups, splits):
            coords = xyz[indices]
            shells.append({"seed": int(indices[0]), "vertices": len(indices),
                           "bounds_world": [coords.min(axis=0).tolist(), coords.max(axis=0).tolist()]})
        result[mesh.name] = {"loops_sha256": _loop_signature(mesh),
                             "shells": sorted(shells, key=lambda item: -item["vertices"])}
    return result


def _shells(mesh, xyz, profile):
    if _loop_signature(mesh) != profile["loops_sha256"]:
        raise ValueError(f"Garment topology differs from weight profile for {mesh.name}; supply matching shell seeds.")
    labels = _shell_labels(mesh, xyz)
    owners = {}
    result = {}
    selection = profile["shell_seeds"]
    expected = FIGURO["shell_seeds"].keys()
    if selection.keys() - expected or not any(selection.get(k) for k in expected if k != "jacket_and_gloves"):
        raise ValueError("Select at least one cape or cuff shell using a supported region name")
    for name in expected:
        seeds = selection.get(name, [])
        if any(type(i) is not int or not 0 <= i < len(labels) for i in seeds):
            raise ValueError(f"Invalid vertex seeds for {name}")
        targets = np.unique(labels[seeds])
        for label in targets:
            if label in owners:
                raise ValueError(f"{name} and {owners[label]} select the same shell")
            owners[label] = name
        result[name] = np.flatnonzero(np.isin(labels, targets))
    return result


def _descendant_groups(mesh, rig, root_name):
    root = rig.data.bones[root_name]
    names = {root.name, *(bone.name for bone in root.children_recursive)}
    return {g.index for g in mesh.vertex_groups if g.name in names}


def _smooth(start, end, value):
    t = min(1.0, max(0.0, (value - start) / (end - start)))
    return t * t * (3 - 2 * t)


def _transfer(mesh, index, assignments, sources):
    # 仅转移选定的权重质量，避免改动未涉及的骨骼或全模型重新归一化。
    for group, weight in sources.items():
        if weight == 0:
            mesh.vertex_groups[group].remove([index])
        else:
            mesh.vertex_groups[group].add([index], weight, "REPLACE")
    for group, weight in assignments.items():
        if weight:
            mesh.vertex_groups[group].add([index], weight, "ADD")


def _spine_shares(mesh, rig, height):
    # 下摆跟随骨盆，肩部跟随胸椎。按网格所在高度在相邻关节之间插值。
    anchors = [(float((rig.matrix_world @ rig.data.bones[name].head_local).z), mesh.vertex_groups[name].index)
               for name in ("pelvis", "spine_01", "spine_02", "spine_03", "spine_04")]
    if height <= anchors[0][0]:
        return {anchors[0][1]: 1.0}
    for (low, a), (high, b) in zip(anchors, anchors[1:]):
        if height < high:
            t = _smooth(low, high, height)
            return {a: 1 - t, b: t}
    return {anchors[-1][1]: 1.0}


def _fix_cape(mesh, rig, xyz, shells, upper, forearms):
    shoulder = rig.matrix_world @ rig.data.bones["upperarm_l"].head_local
    elbow = rig.matrix_world @ rig.data.bones["lowerarm_l"].head_local
    reach = shoulder.z - elbow.z
    changed = 0
    for name in ("rear_cape", "mantle"):
        for i in shells[name].tolist():
            _, depth, z = xyz[i]
            # 肩上的短披层可随抬臂，背部垂片逐渐过渡到躯干。
            rear = 1.0 if name == "rear_cape" else _smooth(0.10, 0.48, (depth - shoulder.y) / reach)
            arm_share = 1 - rear * (1 - _smooth(elbow.z, shoulder.z + 0.12 * reach, z))
            groups = mesh.data.vertices[i].groups
            proximal = sum(g.weight for g in groups if g.group in upper and g.group not in forearms)
            # 对总权重设上限，同一网格重跑时保持第一次修正的结果。
            keep = arm_share / proximal if proximal > arm_share + 1e-7 else 1.0
            remove = {}
            moved = 0.0
            for g in groups:
                if g.group in upper:
                    remaining = 0.0 if g.group in forearms else g.weight * keep
                    if remaining < g.weight:
                        moved += g.weight - remaining
                        remove[g.group] = remaining
            if moved:
                to = {g: moved * share for g, share in _spine_shares(mesh, rig, z).items()}
                _transfer(mesh, i, to, remove)
                changed += 1
    return changed


def _fix_cuffs(mesh, rig, xyz, shells, caps):
    count = 0
    for side in ("l", "r"):
        if not len(shells["cuffs_" + side]):
            continue
        hand = _descendant_groups(mesh, rig, "hand_" + side)
        forearm = mesh.vertex_groups["lowerarm_twist_01_" + side].index
        wrist = mesh.vertex_groups["hand_" + side].index
        wrist_head = rig.matrix_world @ rig.data.bones["hand_" + side].head_local
        fingertip = rig.matrix_world @ rig.data.bones["middle_03_" + side].head_local
        hand_length = (fingertip - wrist_head).length
        for i in shells["cuffs_" + side].tolist():
            # 袖口开口两侧的间隙不同。近手掌的高处在反向转腕时需要更多跟随。
            _, depth, z = xyz[i]
            front = _smooth(-.07, .24, (wrist_head.y - depth) / hand_length)
            upper = _smooth(-.17, .03, (z - wrist_head.z) / hand_length)
            wrist_cap = caps[0] + (caps[1] - caps[0]) * front * upper
            take = {g.group: g.weight for g in mesh.data.vertices[i].groups if g.group in hand and g.weight > 0}
            total = sum(take.values())
            if take.keys() - {wrist} or total > wrist_cap + 1e-7:
                # 少量整体手腕跟随给小指留下活动空间，指骨弯曲不再牵扯布边。
                follow = min(total, wrist_cap)
                _transfer(mesh, i, {forearm: total - follow, wrist: follow}, dict.fromkeys(take, 0.0))
                count += 1
    return count


def pose_vertices(mesh, pose):
    """在当前姿势上施加双侧测试旋转，采样世界坐标（米），随后还原姿势。"""
    turns = {"wrists": [("hand", (1, 0, 0), 55, False)],
             "wrists_reverse": [("hand", (1, 0, 0), -55, False)],
             "fingers": [(f"{digit}_01", (0, 1, 0), 40, True) for digit in ("index", "middle", "ring", "pinky")],
             "arms": [("upperarm", (0, 1, 0), -38, True), ("lowerarm", (1, 0, 0), -50, False)],
             "rest": []}[pose]
    rig = mesh.find_armature()
    saved = []
    try:
        for name, axis, angle, mirrored in turns:
            for side in ("l", "r"):
                bone = rig.pose.bones[f"{name}_{side}"]
                mode = bone.rotation_mode
                channels = ("rotation_quaternion" if mode == "QUATERNION" else
                            "rotation_axis_angle" if mode == "AXIS_ANGLE" else "rotation_euler")
                rotation_value = tuple(getattr(bone, channels))
                saved.append((bone, mode, channels, rotation_value, tuple(bone.rotation_quaternion)))
                base_rotation = bone.matrix_basis.to_quaternion()
                axes = (rig.matrix_world @ bone.matrix).to_quaternion()
                rotation = Quaternion(Vector(axis), math.radians(-angle if mirrored and side == "r" else angle))
                local = axes.inverted() @ rotation @ axes
                bone.rotation_mode = "QUATERNION"
                bone.rotation_quaternion = base_rotation @ local
            bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        return _coordinates(mesh.evaluated_get(graph))
    finally:
        for bone, mode, channels, rotation_value, quaternion in reversed(saved):
            bone.rotation_quaternion = quaternion
            bone.rotation_mode = mode
            setattr(bone, channels, rotation_value)
        bpy.context.view_layer.update()


def _pose_distances(mesh, shells, glove_mask):
    rest = pose_vertices(mesh, "rest")
    probes = {"cape_rear_panel": shells["rear_cape"], "upper_mantle": shells["mantle"],
              "loose_cuffs_and_bracelets": np.concatenate([shells["cuffs_l"], shells["cuffs_r"]]),
              "gloves_control": glove_mask}
    result = {}
    for pose in ("wrists", "wrists_reverse", "fingers", "arms"):
        delta = 1000 * np.linalg.norm(pose_vertices(mesh, pose) - rest, axis=1)
        result[pose] = {}
        for key, indices in probes.items():
            if not len(indices):
                continue
            d = delta[indices]
            result[pose][key] = {"vertices": len(indices), "p95_mm": round(float(np.percentile(d, 95)), 4),
                                 "max_mm": round(float(d.max()), 4)}
    return result


def _influence(mesh, indices, groups):
    values = [sum(g.weight for g in mesh.data.vertices[int(i)].groups if g.group in groups) for i in indices]
    return {"vertices_over_0.001": int(np.count_nonzero(np.asarray(values) > 0.001)),
            "peak": round(max(values, default=0), 6)}


def repair(meshes, profile=FIGURO):
    """按衣片修正已有绑定，并以相同抬臂和转腕姿势复测；在几何处理前运行。"""
    mesh = next((o for o in meshes if o.name == profile["mesh"]), None)
    if mesh is None or mesh.find_armature() is None:
        raise ValueError(f'Missing skinned garment {profile["mesh"]} for weight profile')
    rig = mesh.find_armature()
    xyz = _coordinates(mesh)
    shells = _shells(mesh, xyz, profile)
    upper, forearms, hands = [
        _descendant_groups(mesh, rig, name + "_l") | _descendant_groups(mesh, rig, name + "_r")
        for name in ("upperarm", "lowerarm", "hand")
    ]
    jacket = shells["jacket_and_gloves"]
    gloves = [int(i) for i in jacket if any(g.group in hands and g.weight > .25 for g in mesh.data.vertices[int(i)].groups)]
    cape = np.concatenate([shells["rear_cape"], shells["mantle"]])
    cuffs = np.concatenate([shells["cuffs_l"], shells["cuffs_r"]])

    fingers = hands - {mesh.vertex_groups[f"hand_{side}"].index for side in ("l", "r")}
    caps = profile.get("cuff_wrist_caps", FIGURO["cuff_wrist_caps"])
    if len(caps) != 2 or not 0 <= caps[0] <= caps[1] <= 1:
        raise ValueError("cuff_wrist_caps needs two increasing weights in [0, 1]")

    def measure():
        return {"cuff_hand_descendants": _influence(mesh, cuffs, fingers), "cape_forearm_chain": _influence(mesh, cape, forearms), "cuff_hand_chain": _influence(mesh, cuffs, hands),
                "poses": _pose_distances(mesh, shells, gloves)}

    before = measure()
    cape_count = _fix_cape(mesh, rig, xyz, shells, upper, forearms)
    cuff_count = _fix_cuffs(mesh, rig, xyz, shells, caps)
    bpy.context.view_layer.update()
    after = measure()
    return {"changed_cape_vertices": cape_count, "changed_cuff_vertices": cuff_count,
            "before": before, "after": after}
