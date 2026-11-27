"""Blender rest-mesh crossing audit and bounded garment separation (world units)."""

import itertools

import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree


def _vectors(collection, name, dtype):
    values = np.empty(3 * len(collection), dtype=dtype)
    collection.foreach_get(name, values)
    return values.reshape(-1, 3)


def _weld_groups(points, epsilon):
    # Skin/UV splits may differ by a few float ULPs. Give coincident copies
    # one displacement without actually welding or rewriting any FBX vertices.
    unique, inverse = np.unique(points, axis=0, return_inverse=True)
    tree = KDTree(len(unique))
    for i, point in enumerate(unique):
        tree.insert(point, i)
    tree.balance()
    parent = np.arange(len(unique))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, point in enumerate(unique):
        for _, j, _ in tree.find_range(point, epsilon):
            if j < i:
                parent[root(i)] = root(j)
    _, groups = np.unique([root(i) for i in range(len(unique))], return_inverse=True)
    return groups[inverse]


class _Surface:
    def __init__(self, obj):
        self.obj = obj
        mesh = obj.data
        matrix = np.asarray(obj.matrix_world)
        local = _vectors(mesh.vertices, "co", np.float32)
        self.rest = local @ matrix[:3, :3].T + matrix[:3, 3]
        mesh.calc_loop_triangles()
        self.faces = _vectors(mesh.loop_triangles, "vertices", np.int32)
        span = np.ptp(self.rest, axis=0).max()
        self.groups = _weld_groups(self.rest, max(span * 1e-6, 1e-12))
        self.logical_faces = self.groups[self.faces]
        self.offsets = np.zeros((int(self.groups.max()) + 1, 3))
        self.update()

    def update(self):
        self.points = self.rest + self.offsets[self.groups]
        self.tree = BVHTree.FromPolygons(self.points.tolist(), self.faces.tolist(), all_triangles=True)

    def apply(self):
        local_delta = self.offsets[self.groups] @ np.linalg.inv(np.asarray(self.obj.matrix_world)[:3, :3]).T
        mesh = self.obj.data
        blocks = [mesh.vertices]
        if mesh.shape_keys:
            blocks.extend(key.data for key in mesh.shape_keys.key_blocks)
        for block in blocks:
            local = _vectors(block, "co", np.float32)
            block.foreach_set("co", (local + local_delta).astype(np.float32).ravel())
        mesh.update()


def _normals(tris):
    normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    return normals / np.maximum(np.linalg.norm(normals, axis=1)[:, None], 1e-30)


def _distances(tris, plane, normals):
    return np.einsum("nvi,ni->nv", tris - plane[:, :1], normals)


def _crossings(a, b, epsilon):
    pairs = np.asarray(a.tree.overlap(b.tree), dtype=np.int32).reshape(-1, 2)
    if a is b:
        pairs = pairs[pairs[:, 0] < pairs[:, 1]]
        same = a.logical_faces[pairs[:, 0], :, None] == a.logical_faces[pairs[:, 1], None, :]
        pairs = pairs[~same.any(axis=(1, 2))]
    # BVH supplies intersecting pairs. Require both triangles to straddle the
    # opposite plane to exclude tangencies, edge contacts and coplanar shells.
    x = a.points[a.faces[pairs[:, 0]]]
    y = b.points[b.faces[pairs[:, 1]]]
    dx = _distances(x, y, _normals(y))
    dy = _distances(y, x, _normals(x))
    valid = (dx.min(axis=1) < -epsilon) & (dx.max(axis=1) > epsilon)
    valid &= (dy.min(axis=1) < -epsilon) & (dy.max(axis=1) > epsilon)
    return pairs[valid]


def _surfaces(meshes):
    surfaces = [_Surface(o) for o in sorted(meshes, key=lambda o: o.name) if o.type == "MESH" and o.data.polygons]
    if not surfaces:
        raise ValueError("No nonempty mesh to audit")
    extent = np.ptp(np.concatenate([s.rest for s in surfaces]), axis=0).max()
    return surfaces, extent


def _pairs(surfaces, epsilon):
    return {(a, b): _crossings(a, b, epsilon) for a, b in itertools.combinations_with_replacement(surfaces, 2)}


def _counts(pairs):
    return {f"{a.obj.name} / {b.obj.name}": len(indices) for (a, b), indices in pairs.items()}


def audit(meshes):
    surfaces, extent = _surfaces(meshes)
    return _counts(_pairs(surfaces, extent * 1e-7))


def pose_audit(meshes, sampler):
    """在相同骨骼姿势下获取各网格的世界坐标，以绑定姿势确定的接缝邻接关系复测。"""
    surfaces, extent = _surfaces(meshes)
    for surface in surfaces:
        points = np.asarray(sampler(surface.obj))
        if points.shape != surface.rest.shape or not np.isfinite(points).all():
            raise ValueError(f"Invalid evaluated control points on {surface.obj.name}")
        surface.rest = points
        surface.update()
    return _counts(_pairs(surfaces, extent * 1e-7))


def _clip_vectors(vectors, limit):
    lengths = np.linalg.norm(vectors, axis=1)
    return vectors * np.minimum(1, limit / np.maximum(lengths, 1e-30))[:, None]


def _propose(surf, pairs, clearance, limit, skin_zone):
    delta = np.zeros_like(surf.offsets)
    count = np.zeros(len(delta))
    for (a, b), indices in pairs.items():
        if surf not in (a, b) or not len(indices):
            continue
        other = b if a is surf else a
        i, j = indices.T if a is surf else indices.T[::-1]
        f = surf.faces[i]
        g = other.faces[j]
        x = surf.points[f]
        y = other.points[g]
        normal = _normals(y)
        dx = _distances(x, y, normal)
        if surf is other:
            # Choose the least translation that puts these triangles on
            # opposite sides of one face plane. Share it between both sides.
            nx = _normals(x)
            dy = _distances(y, x, nx)
            depths = np.column_stack([-dx.min(1), dx.max(1), -dy.min(1), dy.max(1)])
            side = depths.argmin(1)
            axis = np.where((side < 2)[:, None], normal, -nx)
            axis *= np.where((side % 2) == 0, 1.0, -1.0)[:, None]
            amount = depths[np.arange(len(side)), side] + clearance
            impulse = axis * np.minimum(amount, limit)[:, None] * 0.5
            for face, shift in [(f, impulse), (g, -impulse)]:
                ids = surf.groups[face].ravel()
                np.add.at(delta, ids, np.repeat(shift, 3, axis=0) * ~skin_zone[ids, None])
                np.add.at(count, ids, 1)
        else:
            # Skin normals point out. Only penetrating garment vertices get
            # pushed, leaving the underlying expression and body rig intact.
            depth = np.clip(clearance - dx, 0.0, limit)
            ids = surf.groups[f].ravel()
            np.add.at(delta, ids, (depth[:, :, None] * normal[:, None, :]).reshape(-1, 3) * 3.0)
            np.add.at(count, ids, (depth > 0).ravel() * 3.0)
    return delta / np.maximum(count, 1)[:, None]


def _limit_deformation(surf, trial, original_normals, area2):
    # Reduce only the implicated moves when a small existing triangle would
    # turn over or collapse. Use signed projected area relative to the input.
    for iteration in range(30):
        x = surf.rest[surf.faces] + trial[surf.logical_faces]
        n = np.cross(x[:, 1] - x[:, 0], x[:, 2] - x[:, 0])
        bad = (np.einsum("ni,ni->n", n, original_normals) < 0.20 * area2) & (area2 > area2.max() * 1e-12)
        if not bad.any():
            return trial
        ids = np.unique(surf.logical_faces[bad])
        if iteration < 8:
            trial[ids] = (surf.offsets[ids] + trial[ids]) * 0.5
        else:
            trial[ids] = surf.offsets[ids]
    return surf.offsets.copy()


def _edges(faces):
    edges = np.concatenate([faces[:, (0, 1)], faces[:, (1, 2)], faces[:, (2, 0)]])
    return np.unique(np.sort(edges, axis=1), axis=0)


def _piece_labels(edges, vertex_count):
    parent = np.arange(vertex_count)

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in edges:
        parent[root(a)] = root(b)
    return np.array([root(i) for i in range(vertex_count)])


class _Garment:
    """服装的求解邻域，UV/法线接缝两侧共用位移。"""

    def __init__(self, surface, surfaces, extent, limit):
        self.surface = surface
        self.limit = limit
        self.epsilon = extent * 1e-7
        _, representatives = np.unique(surface.groups, return_index=True)
        self.points = surface.rest[representatives]
        faces = surface.logical_faces
        edges = _edges(faces)
        self.source, self.target = np.concatenate([edges, edges[:, ::-1]]).T
        lengths = np.linalg.norm(self.points[self.target] - self.points[self.source], axis=1)
        weights = 1 / np.maximum(lengths, extent * 1e-5)
        totals = np.bincount(self.source, weights=weights, minlength=len(self.points))
        self.weights = weights / totals[self.source]
        self.pieces = _piece_labels(edges, len(self.points))
        self.skin_zone = np.zeros(len(self.points), dtype=bool)
        for other in surfaces:
            if other is not surface:
                self.skin_zone |= np.array([other.tree.find_nearest(p, limit * 1.5)[0] is not None for p in self.points])
        triangles = surface.rest[surface.faces]
        normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        self.area2 = np.linalg.norm(normals, axis=1)
        self.normals = normals / np.maximum(self.area2[:, None], 1e-30)

    def trial(self, offsets, near):
        s = self.surface
        limited = _clip_vectors(offsets, self.limit)
        s.offsets = _limit_deformation(s, limited, self.normals, self.area2)
        s.update()
        return {key: _crossings(*key, self.epsilon) for key in near}

    def relax(self, near, iterations):
        # Smooth only crossing vertices, weighted by inverse edge length to
        # preserve small folds. Within reach of the skin use outward pushes.
        s = self.surface
        baseline = {key: len(v) for key, v in near.items()}
        best, best_counts, best_iteration = s.offsets.copy(), near, 0
        for iteration in range(1, iterations + 1):
            delta = _propose(s, near, self.limit * 0.04, self.limit * 0.5, self.skin_zone)
            active = np.zeros(len(self.points), dtype=bool)
            active[s.logical_faces[near[s, s].ravel()]] = True
            active &= ~self.skin_zone
            points = self.points + s.offsets
            smooth = np.zeros_like(points)
            np.add.at(smooth, self.source, (points[self.target] - points[self.source]) * self.weights[:, None])
            delta[active] += _clip_vectors(smooth, self.limit * 0.4)[active] * 0.8
            previous = s.offsets.copy()
            for step in (1.0, 0.5, 0.25):
                updated = self.trial(previous + delta * step, near)
                if sum(map(len, updated.values())) < sum(map(len, near.values())):
                    near = updated
                    if all(len(v) <= baseline[key] for key, v in near.items()):
                        best, best_counts, best_iteration = s.offsets.copy(), near, iteration
                    break
                s.offsets = previous
            else:
                break
        s.offsets = best
        s.update()
        return best_counts, best_iteration

    def separate_pieces(self, near):
        # For crossing layers belonging to different connected pieces, vote
        # on one separating axis per pair of pieces to keep a coherent order.
        s = self.surface
        pieces = self.pieces[s.logical_faces[:, 0]]
        centroids = {i: self.points[self.pieces == i].mean(0) for i in np.unique(pieces)}
        steps = 0
        for _ in range(8):
            pairs = near[s, s]
            order = np.argsort(pieces[pairs], axis=1)
            sorted_faces = np.take_along_axis(pairs, order, axis=1)
            labels = pieces[sorted_faces]
            delta = np.zeros_like(self.points)
            votes = np.zeros(len(self.points))
            for left, right in np.unique(labels[labels[:, 0] != labels[:, 1]], axis=0):
                a, b = sorted_faces[(labels[:, 0] == left) & (labels[:, 1] == right)].T
                normals = np.concatenate([_normals(s.points[s.faces[a]]), _normals(s.points[s.faces[b]])])
                axis = np.linalg.eigh(normals.T @ normals)[1][:, -1]
                if (centroids[left] - centroids[right]) @ axis < 0:
                    axis *= -1
                for faces, sign in ((a, 1), (b, -1)):
                    vertices = np.unique(s.logical_faces[faces])
                    delta[vertices] += axis * sign * self.limit * 0.2
                    votes[vertices] += 1
            delta[self.skin_zone] = 0
            previous = s.offsets.copy()
            trial = previous + delta / np.maximum(votes, 1)[:, None]
            updated = self.trial(trial, near)
            if len(updated[s, s]) < len(near[s, s]) and all(len(v) <= len(near[key]) for key, v in updated.items()):
                near = updated
                steps += 1
            else:
                s.offsets = previous
                s.update()
                break
        return near, steps

    def separate_contact(self, near, key):
        # At a small residual contact (e.g. stacked eyelash cards) normals may
        # disagree. Test coherent translations of a small patch plus its rings.
        s = self.surface
        other = key[1] if key[0] is s else key[0]
        for _ in range(3):
            pairs = near[key]
            if not len(pairs):
                break
            i = pairs[:, 0 if key[0] is s else 1]
            vertices = np.unique(s.logical_faces[i])
            patch = self.points[vertices]
            span = np.ptp(patch, axis=0).max()
            if span > self.limit * 6:
                break
            mask = np.zeros(len(self.points))
            mask[vertices] = 1
            for gain in (0.75, 0.4, 0.15):
                neighbors = self.target[mask[self.source] > 0]
                mask[neighbors] = np.maximum(mask[neighbors], gain)
            radial = patch.mean(0) - other.points.mean(0)
            normals = _normals(s.points[s.faces[i]])
            axis = np.linalg.eigh(normals.T @ normals)[1][:, -1]
            if axis @ radial < 0:
                axis *= -1
            radial /= max(np.linalg.norm(radial), 1e-30)
            previous = s.offsets.copy()
            best = previous
            best_pairs = near
            for vector in (radial, axis, axis + radial):
                direction = vector / max(np.linalg.norm(vector), 1e-30)
                s.offsets = previous
                offsets = previous * (1 - mask[:, None]) + direction * self.limit * mask[:, None]
                updated = self.trial(offsets, near)
                if (len(updated[key]) < len(best_pairs[key])
                        and all(len(v) <= len(near[k]) for k, v in updated.items() if k[0] is not k[1])
                        and sum(map(len, updated.values())) <= sum(map(len, near.values()))):
                    best, best_pairs = s.offsets.copy(), updated
            s.offsets = best
            s.update()
            if best_pairs is near:
                break
            near = best_pairs
        return near


def repair(meshes, garment_names=None, *, iterations=24, max_displacement_ratio=0.0025):
    """修复静置服装，其他网格是碰撞体。最大位移按整个人物的最长边计算。"""
    meshes = list(meshes)
    if not (0 < max_displacement_ratio <= 0.01) or iterations < 1:
        raise ValueError("Expected a positive displacement ratio up to 1% and at least one iteration")
    surfaces, extent = _surfaces(meshes)
    if garment_names is None:
        garment_names = [s.obj.name for s in surfaces if s.obj.name.startswith("GeneratedGarment")]
    targets = set(garment_names)
    movable = [s for s in surfaces if s.obj.name in targets]
    if not movable or len(movable) != len(targets):
        raise ValueError("Specify the exact imported garment mesh names")
    for s in movable:
        if s.obj.data.users != 1:
            raise ValueError(f"{s.obj.name} shares mesh data with another object")
    epsilon = extent * 1e-7
    limit = extent * max_displacement_ratio
    pairs = _pairs(surfaces, epsilon)
    result = {"before": _counts(pairs), "max_allowed_world_units": float(limit), "garments": {}}
    for s in movable:
        solver = _Garment(s, surfaces, extent, limit)
        near = {key: indices for key, indices in pairs.items() if s in key}
        near, relaxation_steps = solver.relax(near, iterations)
        near, layer_steps = solver.separate_pieces(near)
        for key in near:
            if key[0] is not key[1]:
                near = solver.separate_contact(near, key)
        pairs.update(near)
        s.apply()
        moves = np.linalg.norm(s.offsets[s.groups], axis=1)
        normals = np.cross(s.points[s.faces[:, 1]] - s.points[s.faces[:, 0]],
                           s.points[s.faces[:, 2]] - s.points[s.faces[:, 0]])
        valid = solver.area2 > solver.area2.max() * 1e-12
        projected = np.einsum("ni,ni->n", normals[valid], solver.normals[valid]) / solver.area2[valid]
        result["garments"][s.obj.name] = {
            "relaxation_steps": relaxation_steps,
            "layer_steps": layer_steps,
            "moved_vertices": int((moves > epsilon).sum()),
            "max_displacement_world_units": float(moves.max()),
            "rms_displacement_world_units": float(np.sqrt(np.mean(moves**2))),
            "checked_nondegenerate_triangles": int(valid.sum()),
            "flipped_triangles": int(np.count_nonzero(projected <= 0)),
            "min_projected_area_fraction": float(projected.min()) if len(projected) else None,
        }
    # Blender stores float32 coordinates; rebuild the BVHs and UV-seam groups
    # from those stored values using exactly the same audit as a fresh import.
    result["after"] = audit(meshes)
    return result


def remaining_contacts(meshes, garment_name):
    """按虚拟焊接后的连通衣片汇总相交面；返回可在原网格选择的顶点及面索引。"""
    surfaces, extent = _surfaces(meshes)
    garment = next((s for s in surfaces if s.obj.name == garment_name), None)
    if garment is None:
        raise ValueError(f"Unknown garment mesh: {garment_name}")
    epsilon = extent * 1e-7
    labels = _piece_labels(_edges(garment.logical_faces), len(garment.offsets))
    triangle_labels = labels[garment.logical_faces[:, 0]]
    vertex_labels = labels[garment.groups]
    triangles = garment.obj.data.loop_triangles
    polygon_ids = np.array([t.polygon_index for t in triangles], dtype=np.int32)
    self_pairs = _crossings(garment, garment, epsilon)
    same_piece = triangle_labels[self_pairs[:, 0]] == triangle_labels[self_pairs[:, 1]]
    affected = np.zeros(len(triangles), dtype=bool)
    affected[self_pairs.ravel()] = True
    material_counts = {}
    for other in surfaces:
        if other is garment:
            continue
        pairs = _crossings(garment, other, epsilon)
        affected[pairs[:, 0]] = True
        if len(pairs):
            mesh = other.obj.data
            slots = np.array([t.material_index for t in mesh.loop_triangles])[pairs[:, 1]]
            counts = {}
            for slot, count in zip(*np.unique(slots, return_counts=True), strict=True):
                material = mesh.materials[int(slot)] if slot < len(mesh.materials) else None
                name = material.name if material else "(unassigned)"
                counts[name] = counts.get(name, 0) + int(count)
            material_counts[other.obj.name] = counts

    shells = []
    for label in np.unique(triangle_labels[affected]):
        faces = np.flatnonzero(affected & (triangle_labels == label))
        vertices = np.flatnonzero(vertex_labels == label)
        bounds = garment.points[vertices]
        shells.append({
            "representative_control_point": int(vertices[0]),
            "sample_affected_polygon": int(polygon_ids[faces[0]]),
            "affected_polygons": int(len(np.unique(polygon_ids[faces]))),
            "shell_world_bounds": [bounds.min(axis=0).round(6).tolist(), bounds.max(axis=0).round(6).tolist()],
        })
    shells.sort(key=lambda item: (-item["affected_polygons"], item["representative_control_point"]))
    return {
        "garment": garment_name,
        "affected_shells": len(shells),
        "affected_polygons": int(len(np.unique(polygon_ids[affected]))),
        "within_shell_triangle_pairs": int(same_piece.sum()),
        "between_shell_triangle_pairs": int((~same_piece).sum()),
        "cross_mesh_pairs_by_material": material_counts,
        "top_shells": shells[:12],
    }
