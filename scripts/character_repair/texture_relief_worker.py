"""External NumPy/SciPy/Pillow worker for the 3D hair relief bake."""

import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra


def unit(v):
    return v / np.maximum(1e-12, np.linalg.norm(v, axis=-1, keepdims=True))


def neighborhoods(graph, radius):
    # Limit peak Dijkstra memory on longer locks while retaining surface distance.
    for start in range(0, graph.shape[0], 32):
        indices = np.arange(start, min(start + 32, graph.shape[0]))
        distances = dijkstra(graph, directed=False, indices=indices, limit=radius)
        for i, row in zip(indices, distances):
            near = np.flatnonzero(row < radius)
            yield i, near, row[near]


def curl_field(xyz, faces):
    """Use each lock's local radial angle and length to transport detail across UV seams."""
    points, remap = np.unique(np.round(xyz, 5), axis=0, return_inverse=True)
    tris = remap.reshape(-1)[faces]
    edges = np.unique(np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1), axis=0)
    distances = np.linalg.norm(points[edges[:, 0]] - points[edges[:, 1]], axis=1)
    graph = coo_matrix((distances, edges.T), shape=(len(points), len(points))).tocsr()
    tangents = np.empty_like(points)
    phase = np.empty_like(points)
    for i, near, dist in neighborhoods(graph, .085):
        samples = points[near]
        weight = np.exp(-0.5 * (dist / .027) ** 2)
        centered = samples - np.average(samples, axis=0, weights=weight)
        covariance = (centered.T * weight) @ centered
        tangent = np.linalg.eigh(covariance)[1][:, -1]
        tangents[i] = tangent if tangent[2] >= 0 else -tangent
    for i, near, dist in neighborhoods(graph, .05):
        weight = np.exp(-0.5 * (dist / .014) ** 2)
        tangent = unit(np.sum(tangents[near] * weight[:, None], axis=0))
        longitudinal = (points[near] - points[i]) @ tangent
        weight *= np.exp(-0.5 * (longitudinal / .008) ** 2)
        center = np.average(points[near], axis=0, weights=weight)
        radial = points[i] - center
        side = unit(np.cross(tangent, [0, -1, 0]))
        depth = np.cross(tangent, side)
        phase[i, :2] = unit(np.array([radial @ side, radial @ depth]))
        phase[i, 2] = points[i, 2]
    return phase[remap.reshape(-1)]


def fibre_height(angle, z):
    # Three fibre widths with slowly varying phase break up perfectly parallel bands.
    t = angle + .07 * np.sin(75*z + 1.6*np.sin(4*angle)) + .035*np.sin(2*angle - 25*z)
    return (4.5*np.sin(7*t + .7*np.sin(3*t + 43*z)) + 5.2*np.sin(13*t + .55*np.sin(6*t - 20*z))
            + 3.6*np.sin(22*t + .9*np.sin(4*t + 60*z)))


def bake_triangle(xyz, uv, phase, slopes, covered, amplitude):
    h, w = covered.shape
    pixels = uv * [w, -h] + [0, h]
    lo = np.maximum(0, np.floor(pixels.min(0)).astype(int))
    hi = np.minimum([w, h], np.ceil(pixels.max(0)).astype(int) + 1)
    (x0, y0), (x1, y1) = lo, hi
    ab, ac = pixels[1:] - pixels[0]
    det = ab[0]*ac[1] - ab[1]*ac[0]
    if min(hi - lo) <= 0 or abs(det) < 1e-8:
        return
    yy, xx = np.ogrid[y0:y1, x0:x1]
    dx = xx + .5 - pixels[0, 0]
    dy = yy + .5 - pixels[0, 1]
    u = (dx*ac[1] - dy*ac[0]) / det
    v = (ab[0]*dy - ab[1]*dx) / det
    mask = (u >= 0) & (v >= 0) & (u + v <= 1)
    if not mask.any():
        return
    dpos = xyz[1:] - xyz[0]
    dpdu, dpdv = np.linalg.solve(uv[1:] - uv[0], dpos)
    tangent = unit(dpdu)
    bitangent = unit(dpdv - tangent * (tangent @ dpdv))
    jacobian = dpos @ np.stack([tangent, bitangent]).T
    if abs(np.linalg.det(jacobian)) < 1e-14:
        return
    dphase = phase[1:] - phase[0]
    field = phase[0] + u[mask, None]*dphase[0] + v[mask, None]*dphase[1]
    along = np.linalg.solve(jacobian, dphase)
    x, y, z = field.T
    angle = np.arctan2(y, x)
    da = (x[:, None]*along[:, 1] - y[:, None]*along[:, 0]) / np.maximum(.30, x*x+y*y)[:, None]
    ha = (fibre_height(angle+.0001, z) - fibre_height(angle-.0001, z)) / .0002
    hz = (fibre_height(angle, z+.000001) - fibre_height(angle, z-.000001)) / .000002
    slope = -amplitude * (da*ha[:, None] + along[:, 2]*hz[:, None])
    slope *= np.minimum(1, .30 / np.maximum(np.linalg.norm(slope, axis=1, keepdims=True), 1e-12))
    slopes[y0:y1, x0:x1][mask] = slope
    covered[y0:y1, x0:x1][mask] = True


def protection_mask(other_uv, size):
    w, h = size
    protected = Image.new("1", size)
    brush = ImageDraw.Draw(protected)
    for tri in other_uv * [w, -h] + [0, h]:
        brush.polygon([tuple(p) for p in tri], fill=1)
    return np.asarray(protected, dtype=bool)


def bake(work, scale, strength):
    if scale not in (1, 2) or not 0 < strength <= 3:
        raise ValueError("Relief scale must be 1 or 2, and strength must be in (0, 3]")
    with np.load(work / "relief-mesh.npz") as data:
        xyz, faces, labels, uv, other = (data[k] for k in ("xyz", "faces", "labels", "uv", "other_uv"))
    if not np.isfinite(uv).all() or uv.min() < 0 or uv.max() > 1:
        raise ValueError("Expected one non-tiled UV atlas for hair relief")
    with Image.open(work / "relief-source") as source:
        if source.mode != "RGB":
            raise ValueError("Expected an embedded RGB tangent normal map")
        size = tuple(n*scale for n in source.size)
        pixels = np.array(source.resize(size, Image.Resampling.BILINEAR))
    h, w = pixels.shape[:2]
    slopes = np.zeros((h, w, 2), dtype=np.float16)
    covered = np.zeros((h, w), dtype=bool)
    for label in np.unique(labels):
        fs = faces[labels == label]
        indices, local = np.unique(fs, return_inverse=True)
        local = local.reshape(fs.shape)
        phase = curl_field(xyz[indices], local)
        for tri, uv_face in zip(local, uv[labels == label]):
            bake_triangle(xyz[indices[tri]], uv_face, phase[tri], slopes, covered, strength * .000018)

    protected = protection_mask(other, size)
    covered &= ~protected
    if not covered.any():
        raise ValueError("Hair has no exclusive texels on the selected normal atlas")
    # Fill linear-filter gutters, protecting every texel claimed by another garment surface.
    fill = ndimage.binary_dilation(covered, iterations=scale) & ~protected
    nearest = ndimage.distance_transform_edt(~covered, return_distances=False, return_indices=True)
    slopes_used = slopes[nearest[0][fill], nearest[1][fill]].astype(np.float32)
    normal = unit(pixels[fill].astype(np.float32) / 127.5 - 1)
    normal[:, :2] += slopes_used * np.maximum(0.0, normal[:, 2:3])
    pixels[fill] = np.rint(127.5 * (unit(normal) + 1)).clip(0, 255).astype(np.uint8)
    Image.fromarray(pixels).save(work / "garment-hair-normal.png")
    return {"size": size, "hair_shells": len(np.unique(labels)), "hair_triangles": len(faces),
            "hair_texels": int(covered.sum()), "gutter_texels": int(fill.sum() - covered.sum()),
            "strength": strength, "median_tangent_slope": float(np.median(np.linalg.norm(slopes_used, axis=1)))}


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    stats = bake(directory, int(sys.argv[2]), float(sys.argv[3]))
    (directory / "relief-report.json").write_text(json.dumps(stats, allow_nan=False))
