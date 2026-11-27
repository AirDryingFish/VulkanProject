"""Bake surface-guided colour recovery and material detail into the original UV layout."""
import json
from pathlib import Path
import sys

import numpy as np
from PIL import Image
from scipy import ndimage
from scipy.sparse import coo_matrix
from texture_seams import equalize
from texture_relief_worker import curl_field, fibre_height, protection_mask


def low_frequency_colour(xyz, faces, uv, image):
    # Sample the inside of each UV corner. A sewn vertex receives colour from both
    # charts, while disconnected layers remain independent even where they intersect.
    points, weld = np.unique(xyz.round(6), axis=0, return_inverse=True)
    welded = weld.reshape(-1)[faces]
    near = .84 * uv + .16 * uv.mean(1, keepdims=True)
    h, w = image.shape[:2]
    x = np.clip((near[..., 0]*w).astype(int), 0, w-1)
    y = np.clip(((1-near[..., 1])*h).astype(int), 0, h-1)
    acc = np.zeros((len(points), 3))
    np.add.at(acc, welded.ravel(), image[y, x].reshape(-1, 3))
    n = np.bincount(welded.ravel(), minlength=len(points)).clip(1)
    colour = acc / n[:, None]
    edges = np.unique(np.sort(np.concatenate((welded[:, [0, 1]], welded[:, [1, 2]], welded[:, [0, 2]])), axis=1), axis=0)
    edges = np.concatenate((edges, edges[:, ::-1]))
    length = np.linalg.norm(points[edges[:, 0]]-points[edges[:, 1]], axis=1)
    weight = np.exp(-.5 * (length/.019)**2)
    graph = coo_matrix((weight, edges.T), shape=(len(points), len(points))).tocsr()
    normalizer = np.maximum(np.asarray(graph.sum(axis=1)), 1.e-8)
    for _ in range(5):
        colour = .45*colour + .55*(graph @ colour)/normalizer
    return colour[weld.reshape(-1)]


def weave(xyz):
    # Physical-space phases run across UV cuts and follow an upright garment.
    x, y, z = xyz.T
    warp = 2*np.pi * ((x+.48*y)/.0028 + .20*np.sin(28*z + 7*x))
    weft = 2*np.pi * ((z+.21*y)/.0023 + .15*np.sin(22*x-30*y))
    return 3.0*np.sin(warp) + 2.6*np.sin(weft) + 1.2*np.cos(warp)*np.cos(weft)


def bake(work, scale):
    if scale not in (1, 2):
        raise ValueError('Diffuse atlas scale must be 1 or 2')
    with np.load(work / 'diffuse-mesh.npz') as m:
        xyz, faces, uv, regions, labels = (m[k] for k in ('xyz','faces','uv','region','labels'))
        metal_value = float(m['metallic_value'])
    if (work / 'diffuse-metal').exists():
        with Image.open(work / 'diffuse-metal') as source_metal:
            metallic = np.array(source_metal.convert('L'))
    else:
        metallic = np.array([[round(255 * metal_value)]], dtype=np.uint8)
    with Image.open(work / 'diffuse-source') as source:
        if source.mode != 'RGB':
            raise ValueError('Expected an opaque RGB diffuse atlas')
        w, h = source.size
        base = np.asarray(source)
        size = (w*scale, h*scale)
        output = np.array(source.resize(size, Image.Resampling.BICUBIC))
    width, height = size
    lookup = np.zeros_like(xyz)
    filtered = np.zeros_like(xyz)
    for label in np.unique(labels[faces[regions != 0, 0]]):
        match = (labels[faces[:, 0]] == label) & (regions != 0)
        vertices, remap = np.unique(faces[match], return_inverse=True)
        local_faces = remap.reshape(-1, 3)
        filtered[vertices] = low_frequency_colour(xyz[vertices], local_faces, uv[match], base)
        if regions[match][0] == 2:
            lookup[vertices] = curl_field(xyz[vertices], local_faces)
    protected = protection_mask(uv[regions == 0], size)
    coverage = np.zeros((height, width), np.uint8)
    change = np.zeros((height, width, 3), np.int8)
    tri_uv = uv * [width, -height] + [0, height]
    for i in np.flatnonzero(regions):
        pixels = tri_uv[i]
        lo = np.maximum(0, np.floor(pixels.min(0)).astype(int))
        hi = np.minimum(size, np.ceil(pixels.max(0)).astype(int))
        (x0, y0), (x1, y1) = lo, hi
        ab, ac = pixels[1:] - pixels[0]
        det = ab[0]*ac[1]-ab[1]*ac[0]
        if min(hi-lo) <= 0 or abs(det) < 1e-9:
            continue
        yy, xx = np.ogrid[y0:y1, x0:x1]
        dx, dy = xx+.5-pixels[0, 0], yy+.5-pixels[0, 1]
        u, v = (dx*ac[1]-dy*ac[0])/det, (ab[0]*dy-ab[1]*dx)/det
        mask = (u >= 0) & (v >= 0) & (u+v <= 1) & ~protected[y0:y1, x0:x1]
        if not mask.any():
            continue
        bary = np.column_stack((1-u[mask]-v[mask], u[mask], v[mask]))
        tri = faces[i]
        old = output[y0:y1, x0:x1][mask].astype(float)
        smooth = bary @ filtered[tri]
        gap = np.max(abs(smooth-old), axis=1)
        if regions[i] == 2:
            phase = bary @ lookup[tri]
            detail = 1.6 * fibre_height(np.arctan2(phase[:, 1], phase[:, 0]), phase[:, 2])
            mix = .70
        else:
            detail = weave(bary @ xyz[tri])
            # Leave sharp contrast such as embroidery, panel borders and clasps.
            mix = (.46 / (1+(gap/24.)**2))[:, None]
        delta = np.clip((smooth-old)*mix + detail[:, None], -90, 90)
        if regions[i] == 1:
            ys, xs = np.nonzero(mask)
            metal = metallic[(ys + y0) * metallic.shape[0] // height,
                             (xs + x0) * metallic.shape[1] // width].astype(float)
            fabric = 1 - np.clip((metal - 32) / 64, 0, 1)
            delta *= fabric[:, None]
        change[y0:y1, x0:x1][mask] = np.rint(delta).astype(np.int8)
        coverage[y0:y1, x0:x1][mask] = regions[i]
    # Extend the correction into gutters only. A protected chart always wins.
    for y0 in range(0, height, 128):
        y1 = min(height, y0+128)
        a, b = max(0, y0-4), min(height, y1+4)
        region = coverage[a:b] != 0
        if not region.any():
            continue
        distance, idx = ndimage.distance_transform_edt(~region, return_indices=True)
        sel = slice(y0-a, y1-a)
        valid = (distance[sel] <= 3) & ~protected[y0:y1]
        dy, dx = idx[:, sel, :]
        delta = change[dy+a, dx].astype(np.int16)
        output[y0:y1][valid] = np.clip(output[y0:y1][valid]+delta[valid], 0, 255).astype('u1')
    output, seams = equalize(output, xyz, faces, uv, regions != 0, metallic, source_size=w)
    Image.fromarray(output).save(work / 'garment-albedo.png')
    result = {"smooth_uv_seams": seams, "source_px": [w,h], "output_px": list(size), "regions": {}}
    for i, name in [(1, "cloth"), (2, "hair")]:
        selected = coverage == i
        if selected.any():
            result["regions"][name] = {"triangles": int(np.count_nonzero(regions == i)),
                "texels": int(selected.sum()), "mean_abs_rgb_change_8bit": round(float(np.abs(change[selected]).mean()), 3)}
    (work / 'diffuse-result.json').write_text(json.dumps(result))


if __name__ == "__main__":
    bake(Path(sys.argv[1]), int(sys.argv[2]))
