"""Pair the two traces of a smooth UV seam and feather low-amplitude colour offsets."""

from PIL import Image, ImageDraw
import numpy as np
from scipy.ndimage import binary_dilation, gaussian_filter1d
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree


def _pairs(xyz, triangles, selected):
    # Physical vertices split by UVs can differ by several float ULPs.
    welds = cKDTree(xyz).query_pairs(max(np.ptp(xyz, axis=0).max() * 1e-6, 1e-12), output_type="ndarray")
    graph = coo_matrix((np.ones(len(welds), np.uint8), welds.T), shape=(len(xyz), len(xyz)))
    _, labels = connected_components(graph, directed=False)
    topology = labels[triangles]
    points = xyz[triangles]
    normals = np.cross(points[:, 1] - points[:, 0], points[:, 2] - points[:, 0])
    normals /= np.maximum(np.linalg.norm(normals, axis=1)[:, None], 1e-24)
    edge_ids, corners = [], []
    for a, b, tip in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        forward = topology[:, a] < topology[:, b]
        edge_ids.append(np.sort(topology[:, (a, b)], axis=1))
        corners.append(np.column_stack((np.arange(len(triangles)), forward,
                                        np.where(forward, a, b), np.where(forward, b, a),
                                        np.full(len(triangles), tip))))
    keys = np.concatenate(edge_ids)
    order = np.lexsort(keys.T[::-1])
    keys = keys[order]
    starts = np.r_[0, np.flatnonzero(np.any(np.diff(keys, axis=0), axis=1)) + 1]
    starts = starts[np.diff(np.r_[starts, len(keys)]) == 2]
    sides = np.concatenate(corners)[order[np.column_stack((starts, starts + 1))]]
    left, right = sides[:, 0, 0], sides[:, 1, 0]
    valid = selected[left] & selected[right] & (sides[:, 0, 1] != sides[:, 1, 1])
    valid &= np.sum(normals[left] * normals[right], axis=1) > np.cos(np.radians(15))
    return sides[valid]


def _sample(image, coords):
    origin = np.floor(coords).astype(int)
    fraction = coords - origin
    value = np.zeros((len(coords), 3))
    for x in (0, 1):
        for y in (0, 1):
            weight = np.where(x, fraction[:, 0], 1 - fraction[:, 0]) * np.where(y, fraction[:, 1], 1 - fraction[:, 1])
            px = np.clip(origin[:, 0] + x, 0, image.shape[1] - 1)
            py = np.clip(origin[:, 1] + y, 0, image.shape[0] - 1)
            value += image[py, px] * weight[:, None]
    return value


def _inset(line, point, opposite):
    vector = line[1] - line[0]
    normal = np.array([-vector[1], vector[0]]) / max(np.linalg.norm(vector), 1e-24)
    normal *= np.sign((opposite - line[0]) @ normal)
    return (point - line[0]) @ normal


def equalize(albedo, xyz, triangles, uv, selected, metallic=None, *, source_size=2048):
    """移动已选衣料和发束的接缝两侧底色，返回新 sRGB 图像与实际改动统计。"""
    image = np.asarray(albedo)
    xyz = np.asarray(xyz, dtype=np.float64)
    triangles = np.asarray(triangles)
    selected = np.asarray(selected, dtype=bool)
    height, width = image.shape[:2]
    if image.dtype != np.uint8 or image.shape != (height, width, 3) or width != height:
        raise ValueError("Seam correction expects a square uint8 sRGB atlas")
    if selected.shape != (len(triangles),) or np.shape(uv) != (len(triangles), 3, 2) or source_size <= 0:
        raise ValueError("Expected one UV triangle and selection flag per face and a positive source atlas size")
    atlas = np.asarray(uv) * [width, -height] + [-0.5, height - 0.5]
    if metallic is not None:
        metallic = np.asarray(metallic)
        if metallic.ndim != 2 or metallic.dtype != np.uint8:
            raise ValueError("Metallic protection expects a single uint8 channel")
    scale = width / source_size
    candidates = _pairs(xyz, triangles, selected)
    ownership_image = Image.new("I", (width, height), -1)
    protected_image = Image.new("1", (width, height))
    owners = ImageDraw.Draw(ownership_image)
    protection = ImageDraw.Draw(protected_image)
    for i, corners in enumerate(atlas):
        poly = [tuple(v) for v in np.rint(corners).astype(int)]
        owners.polygon(poly, fill=i)
        if not selected[i]:
            protection.polygon(poly, fill=1)
    owner = np.asarray(ownership_image)
    blocked = binary_dilation(np.asarray(protected_image), structure=np.ones((3, 3), bool))
    delta = np.zeros(image.shape, np.float32)
    weight = np.zeros((height, width), np.float32)
    corrected = 0
    probes = []
    for pair in candidates:
        faces = pair[:, 0]
        uv_pair = atlas[faces[:, None], pair[:, 2:]]
        a, b, tip = uv_pair[:, 0], uv_pair[:, 1], uv_pair[:, 2]
        vector = b - a
        lengths = np.linalg.norm(vector, axis=1)
        gap = np.linalg.norm(uv_pair[0, :2] - uv_pair[1, :2], axis=1)
        if lengths.min() < 4 * scale or gap.max() <= 2 * scale:
            continue
        normal = np.column_stack((-vector[:, 1], vector[:, 0])) / lengths[:, None]
        normal *= np.sign(np.sum((tip - a) * normal, axis=1))[:, None]
        t = np.linspace(0, 1, max(5, int(np.ceil(lengths.min() / scale)) + 1))
        traces, coords = [], []
        valid = np.ones(len(t), dtype=bool)
        for side in (0, 1):
            p = a[side] + t[:, None] * vector[side] + 1.5 * scale * normal[side]
            for u, v, w in ((1, 2, 0), (2, 0, 1)):
                valid &= _inset(uv_pair[side, [u, v]], p, uv_pair[side, w]) >= 0.65 * scale
            traces.append(_sample(image, p))
            coords.append(p)
        if np.count_nonzero(valid) < 2:
            continue
        t = t[valid]
        # Low-pass along the seam and cap each channel. Strong colour edges
        # (trim, dye and hardware) keep their original contrast.
        difference = gaussian_filter1d((traces[1] - traces[0])[valid], 1.2, axis=0, mode="nearest")
        peak = np.max(np.abs(difference), axis=1)
        strength = 0.46 * np.clip((38 - peak) / 15, 0, 1)
        offset = np.clip(difference * strength[:, None], -11, 11)
        if not np.any(np.abs(offset) > 0.5):
            continue
        corrected += 1
        probes.append(np.stack([side[valid] for side in coords], axis=1))
        # The same narrow band can also reach empty island padding. Interior
        # pixels must belong to this triangle; other occupied UVs are excluded.
        for side, sign in ((0, 1), (1, -1)):
            lo = np.maximum(0, np.floor(np.minimum(a[side], b[side]) - 5 * scale).astype(int))
            hi = np.minimum([width, height], np.ceil(np.maximum(a[side], b[side]) + 5 * scale + 1).astype(int))
            x0, y0 = lo
            x1, y1 = hi
            if x0 >= x1 or y0 >= y1:
                continue
            yy, xx = np.ogrid[y0:y1, x0:x1]
            dx, dy = xx - a[side, 0], yy - a[side, 1]
            fraction = (dx * vector[side, 0] + dy * vector[side, 1]) / lengths[side]**2
            distance = (dx * normal[side, 0] + dy * normal[side, 1]) / scale
            ownership = owner[y0:y1, x0:x1]
            allowed = ((ownership == faces[side]) & (distance >= -0.5)) | ((ownership == -1) & (distance < 0.5))
            allowed &= (blocked[y0:y1, x0:x1] == 0) & (fraction >= t[0]) & (fraction <= t[-1])
            allowed &= (distance > -1.5) & (distance < 4.75)
            rows, cols = np.nonzero(allowed)
            if not len(rows):
                continue
            d = distance[rows, cols]
            fade = np.clip((4.75 - d) / 2.5, 0, 1) * np.clip((d + 1.5) / 0.75, 0, 1)
            along = fraction[rows, cols]
            fade *= np.clip(np.minimum(along - t[0], t[-1] - along) * lengths[side] / scale + .5, 0, 1)
            rows += y0
            cols += x0
            if metallic is not None:
                metal = metallic[rows * metallic.shape[0] // height, cols * metallic.shape[1] // width]
                fade *= np.clip((105 - metal.astype(float)) / 55, 0, 1)
            correction = np.column_stack([np.interp(along, t, offset[:, c]) for c in range(3)])
            delta[rows, cols] += sign * fade[:, None] * correction
            weight[rows, cols] += fade
    active = weight > 0
    shift = np.rint(delta[active] / np.maximum(weight[active], 1)[:, None]).astype(np.int16)
    output = image.copy()
    output[active] = np.clip(image[active].astype(np.int16) + shift, 0, 255)
    changed = (image != output).any(axis=2)
    gap = {}
    if probes:
        sites = np.concatenate(probes)
        split = np.cumsum([len(p) for p in probes])[:-1]
        for name, rgb in (("before", image), ("after", output)):
            sampled = _sample(rgb, sites.reshape(-1, 2)).astype(np.float32).reshape(-1, 2, 3)
            srgb = sampled / 255
            linear = np.where(srgb < 0.04045, srgb / 12.92, ((srgb + 0.055) / 1.055)**2.4)
            xyz_d65 = linear @ np.array([[.4124564, .3575761, .1804375], [.2126729, .7151522, .0721750],
                                        [.0193339, .1191920, .9503041]]).T / [.95047, 1, 1.08883]
            f = np.where(xyz_d65 > (6/29)**3, np.cbrt(xyz_d65), xyz_d65 / (3*(6/29)**2) + 4/29)
            x, y, z = f.transpose(2, 0, 1)
            lab = np.stack((116*y - 16, 500*(x-y), 200*(y-z)), axis=-1)
            distances = np.linalg.norm(lab[:, 0] - lab[:, 1], axis=1)
            per_edge = [np.median(x) for x in np.split(distances, split)]
            gap[name] = np.quantile(per_edge, [0.5, 0.9]).round(4).tolist()
    return output, {"corrected_edge_candidates": corrected, "changed_pixels": int(changed.sum()),
                    "selected_seam_deltaE76_p50_p90": gap,
                    "max_channel_change_8bit": int(np.max(np.abs(shift), initial=0)),
                    "changed_outside_protected_mask": int((changed & (blocked == 0)).sum()),
                    "changed_inside_protected_mask": int((changed & (blocked > 0)).sum())}
