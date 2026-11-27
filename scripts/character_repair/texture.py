"""Prepare a component-masked diffuse bake from the embedded garment atlas."""
import os
from pathlib import Path
import shutil
import subprocess
import json

import bpy
import numpy as np

from weights import FIGURO, _coordinates, _loop_signature, _shell_labels


FIGURO_TEXTURE = {
    "mesh": FIGURO["mesh"], "loops_sha256": FIGURO["loops_sha256"], "material": "GeneratedGarment_0_PBR",
    "hair_seeds": [3177, 3789, 3318, 3783, 9093, 9044, 9349],
    "cloth_seeds": [0, 1029, 7350, 2485, 4781, 2957, 3230], "scale": 2,
}


def worker_python():
    return os.environ.get("CHARACTER_REPAIR_PYTHON") or shutil.which("python3") or "python3"


def repair_textures(work_dir, profile=None):
    profile = FIGURO_TEXTURE if profile is None else profile
    work = Path(work_dir)
    obj = bpy.data.objects[profile["mesh"]]
    if obj.type != 'MESH' or _loop_signature(obj) != profile["loops_sha256"]:
        raise ValueError("Diffuse shell profile does not match the garment topology")
    mesh = obj.data
    slot = mesh.materials.find(profile["material"])
    if slot < 0:
        raise ValueError("Garment does not have the selected diffuse material")
    material = mesh.materials[slot]
    bsdf, = (node for node in material.node_tree.nodes if node.type == "BSDF_PRINCIPLED")
    link, = bsdf.inputs['Base Color'].links
    if link.from_node.type != 'TEX_IMAGE' or not link.from_node.image.packed_file:
        raise ValueError("Expected a directly connected, embedded diffuse atlas")
    image = link.from_node.image
    # Use the material's own metalness to protect hardware inside a predominantly fabric shell.
    metallic = bsdf.inputs['Metallic']
    if metallic.is_linked:
        metal_node = metallic.links[0].from_node
        if metal_node.type != 'TEX_IMAGE' or not metal_node.image or not metal_node.image.packed_file:
            raise ValueError("Expected an embedded metalness map or a scalar material metalness")
        (work / 'diffuse-metal').write_bytes(metal_node.image.packed_file.data)
    if mesh.uv_layers.active is None:
        raise ValueError("Diffuse bake requires an active UV map")
    mesh.calc_loop_triangles()
    xyz = _coordinates(obj)
    labels = _shell_labels(obj, xyz)
    triangles = np.array([tuple(t.vertices) for t in mesh.loop_triangles if t.material_index == slot], dtype=np.int32)
    loops = np.array([tuple(t.loops) for t in mesh.loop_triangles if t.material_index == slot], dtype=np.int32)
    uv = np.array([item.uv[:] for item in mesh.uv_layers.active.data])[loops]
    if not np.isfinite(uv).all() or uv.min() < 0 or uv.max() > 1:
        raise ValueError("Diffuse bake requires an untiled [0,1] UV atlas")
    region = np.zeros(len(triangles), np.int32)
    for kind, seeds in enumerate((profile["cloth_seeds"], profile["hair_seeds"]), start=1):
        if any(type(i) is not int or not 0 <= i < len(xyz) for i in seeds):
            raise ValueError("Invalid diffuse shell seed")
        group = np.isin(labels[triangles[:, 0]], labels[seeds])
        if (region[group] != 0).any():
            raise ValueError("Hair and cloth profiles overlap")
        region[group] = kind
    if not region.any():
        raise ValueError("Diffuse selection has no triangles in the chosen material")
    (work / "diffuse-source").write_bytes(image.packed_file.data)
    np.savez(work / "diffuse-mesh.npz", xyz=xyz, faces=triangles, uv=uv, region=region, labels=labels,
             metallic_value=metallic.default_value)
    worker = Path(__file__).with_name('texture_worker.py')
    subprocess.run([worker_python(), str(worker), str(work), str(profile["scale"])], check=True)
    report = json.loads((work / 'diffuse-result.json').read_text())
    report["material"] = material.name
    report["replacements"] = {image.name: "garment-albedo.png"}
    return report
