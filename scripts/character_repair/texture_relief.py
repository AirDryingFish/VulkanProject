"""Bake a tangent-space fibre relief into the garment's connected normal texture."""

import json
from pathlib import Path
import subprocess

import bpy
import numpy as np

from weights import FIGURO, _coordinates, _loop_signature, _shell_labels


FIGURO_RELIEF = {
    "mesh": FIGURO["mesh"],
    "loops_sha256": FIGURO["loops_sha256"],
    "material": "GeneratedGarment_0_PBR",
    "hair_seeds": [3177, 9044, 9093, 9349, 3318, 3789, 3783],
    "strength": 1.0,
    "scale": 2,
}


def _source_image(material):
    bsdf, = [n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED"]
    if not bsdf.inputs["Normal"].is_linked:
        raise ValueError("Selected garment material has no connected normal map")
    normal = bsdf.inputs["Normal"].links[0].from_node
    if normal.type != "NORMAL_MAP" or normal.space != "TANGENT":
        raise ValueError("Expected a tangent-space Normal Map node")
    if not normal.inputs["Color"].is_linked:
        raise ValueError("No texture is connected to the normal map")
    tex = normal.inputs["Color"].links[0].from_node
    if tex.type != "TEX_IMAGE" or not tex.image.packed_file:
        raise ValueError("Expected an embedded tangent normal image")
    return tex.image


def repair_normal(work_dir, profile=None):
    """在权重和几何修改前，对已核对的独立发束烘焙切线空间细纹。"""
    from texture import worker_python

    cfg = FIGURO_RELIEF if profile is None else profile
    work_dir = Path(work_dir).resolve()
    obj = bpy.data.objects[cfg["mesh"]]
    mesh = obj.data
    if _loop_signature(obj) != cfg["loops_sha256"]:
        raise ValueError("Hair-shell topology differs from the relief profile")
    slots = [i for i, m in enumerate(mesh.materials) if m and m.name == cfg["material"]]
    if len(slots) != 1:
        raise ValueError("Missing or ambiguous relief material")
    image = _source_image(mesh.materials[slots[0]])
    xyz = _coordinates(obj)
    labels = _shell_labels(obj, xyz)
    seeds = cfg["hair_seeds"]
    if not seeds or any(type(i) is not int or not 0 <= i < len(labels) for i in seeds):
        raise ValueError("Invalid hair-shell vertex seeds")
    selected = np.unique(labels[seeds])

    mesh.calc_loop_triangles()
    faces = np.asarray([tuple(t.vertices) for t in mesh.loop_triangles], dtype=np.int32)
    loops = np.asarray([tuple(t.loops) for t in mesh.loop_triangles], dtype=np.int32)
    mats = np.asarray([t.material_index for t in mesh.loop_triangles])
    if mesh.uv_layers.active is None:
        raise ValueError("Hair relief requires UV coordinates")
    uv = np.empty((len(mesh.loops), 2), np.float32)
    mesh.uv_layers.active.uv.foreach_get("vector", uv.ravel())
    on_material = mats == slots[0]
    faces, uv = faces[on_material], uv[loops[on_material]]
    face_labels = labels[faces[:, 0]]
    hair = np.isin(face_labels, selected)
    if len(np.unique(face_labels[hair])) != len(selected):
        raise ValueError("Selected hair shells must use the configured material")
    np.savez(work_dir / "relief-mesh.npz", xyz=xyz, faces=faces[hair], labels=face_labels[hair],
             uv=uv[hair], other_uv=uv[~hair])
    (work_dir / "relief-source").write_bytes(image.packed_file.data)
    script = Path(__file__).with_name("texture_relief_worker.py")
    subprocess.run([str(worker_python()), str(script), str(work_dir), str(cfg.get("scale", 2)),
                    str(cfg.get("strength", 1.0))], check=True)
    result = json.loads((work_dir / "relief-report.json").read_text())
    result["replacements"] = {image.name: "garment-hair-normal.png"}
    return result
