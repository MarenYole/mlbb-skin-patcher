"""Fase 1 PBR Baking & Material Map Generator for Ling Edras (TongShuai Light Form).

Self-contained Blender headless script (pure bpy + numpy, zero external deps):
  1. Bakes true 3D Cycles Ambient Occlusion for 50704_LiXinTongShuai_Mid & 50704_LiXinTongShuai_Alpha_Mid
     in Idle pose (armor/hair/robes/weapon mutually occlude realistically).
  2. Rasterizes exact triangle-level bone-group UV masks directly in numpy (zero guesswork boxes).
  3. Generates clean 512x512 Fase 1 PBR maps for MLBB Lobby (zeo_Skin_high_body, zeo_Skin_high_hair,
     zeo_Skin_high_eyeshadow) & Battle (zeo_skin09_pbs, Blended_ML):
       - Real 3D AO (_AO_Em_Sanshe.R) replacing flat 255
       - Clean RGB Emissive (_EmissionTex) & Battle Emissive (_RoughEmissiveEnv.G):
           ZERO self-glow on robes/skin/hair; subtle imperial gold glow on gold filigree
           + luminous ruby glow ONLY on the sword's red orb!
       - High-contrast Metallic/Roughness + Face Skin SSS (_Metal_Rough_Skin, _RoughEmissiveEnv, _SpecularTex)
         including a full 512x512 map for Alpha_Mid (replacing the old 16x16 flat plastic constant!)
       - Per-zone Multi-Scale Normal Maps (silky smooth on face, crisp bevels on armor/sword, folds on robes,
         flow-aligned strands on hair)
       - UV-flow-aligned Kajiya-Kay Anisotropic Hair Shift _MaskTex for zeo_Skin_high_hair!
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT = BASE / "work/edras_extract/tongshuai"
OUT_DIR = EXTRACT / "pbr_fase1"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def load_png_rgba(path: Path, target_size: int = 512) -> np.ndarray:
    """Load a PNG via Blender as top-down float32 [H, W, 4] in [0..1], resized cleanly."""
    img = bpy.data.images.load(str(path), check_existing=False)
    if img.size[0] != target_size or img.size[1] != target_size:
        img.scale(target_size, target_size)
    w, h = img.size[0], img.size[1]
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    bpy.data.images.remove(img)
    # Blender image pixels are bottom-up (row 0 = bottom); flip to top-down (row 0 = top, V=1)
    arr = arr.reshape((h, w, 4))[::-1, :, :].copy()
    return np.clip(arr, 0.0, 1.0)


def save_png_rgb(arr_u8: np.ndarray, out_path: Path):
    """Save top-down uint8 [H, W, 3] RGB image cleanly via Blender."""
    h, w, _ = arr_u8.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[:, :, :3] = arr_u8[::-1, :, :].astype(np.float32) / 255.0  # flip back to Blender bottom-up
    img = bpy.data.images.new(out_path.stem, width=w, height=h, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = str(out_path)
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def gaussian_blur_2d(arr: np.ndarray, sigma: float) -> np.ndarray:
    """Fast separable Gaussian blur in pure numpy (edge-padded)."""
    if sigma <= 0.15:
        return arr.copy()
    rad = max(1, int(math.ceil(sigma * 3.0)))
    xs = np.arange(-rad, rad + 1, dtype=np.float32)
    kern = np.exp(-0.5 * (xs / sigma) ** 2)
    kern /= kern.sum()
    # Horizontal
    pad_x = np.pad(arr, ((0, 0), (rad, rad)), mode="edge")
    tmp = np.zeros_like(arr, dtype=np.float32)
    for k, kv in enumerate(kern):
        tmp += pad_x[:, k:k + arr.shape[1]] * kv
    # Vertical
    pad_y = np.pad(tmp, ((rad, rad), (0, 0)), mode="edge")
    out = np.zeros_like(arr, dtype=np.float32)
    for k, kv in enumerate(kern):
        out += pad_y[k:k + arr.shape[0], :] * kv
    return out


def max_dilate_2d(arr: np.ndarray, radius: int = 2) -> np.ndarray:
    """Fast separable 2D max-filter dilation in pure numpy."""
    if radius <= 0:
        return arr.copy()
    pad_x = np.pad(arr, ((0, 0), (radius, radius)), mode="edge")
    tmp = pad_x[:, :arr.shape[1]].copy()
    for k in range(1, 2 * radius + 1):
        np.maximum(tmp, pad_x[:, k:k + arr.shape[1]], out=tmp)
    pad_y = np.pad(tmp, ((radius, radius), (0, 0)), mode="edge")
    out = pad_y[:arr.shape[0], :].copy()
    for k in range(1, 2 * radius + 1):
        np.maximum(out, pad_y[k:k + arr.shape[0], :], out=out)
    return out


def u_quat_to_mat(q):
    x, y, z, w = q
    return Matrix((
        (1 - 2*(y*y + z*z), 2*(x*y - z*w),     2*(x*z + y*w),     0),
        (2*(x*y + z*w),     1 - 2*(x*x + z*z), 2*(y*z - x*w),     0),
        (2*(x*z - y*w),     2*(y*z + x*w),     1 - 2*(x*x + y*y), 0),
        (0,                 0,                 0,                 1),
    ))


def compute_idle_world_mats(rig: dict) -> dict[int, Matrix]:
    nodes = rig["nodes"]
    clip = json.loads((EXTRACT / "clips/Idle.json").read_text())
    f0 = clip["frames"][0]
    anim_pose: dict[str, dict[int, list[float]]] = {}
    col = 0
    for b in clip["bindings"]:
        attr = b["attribute"]
        dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
        rp = b.get("rel_path")
        if rp and b["typeID"] == 4:
            anim_pose.setdefault(rp, {})[attr] = f0[col:col + dim]
        col += dim

    world_m: dict[int, Matrix] = {}
    def walk(pid: int, parent_m: Matrix):
        nd = nodes[str(pid)]
        rp = nd["rel_path"]
        ap = anim_pose.get(rp, {})
        p = ap.get(1, nd["pos"])
        r = ap.get(2, nd["rot"])
        s = ap.get(3, nd["scale"])
        lm = Matrix.Translation(Vector(p)) @ u_quat_to_mat(r) @ Matrix.Diagonal((s[0], s[1], s[2], 1.0))
        wm = parent_m @ lm
        world_m[pid] = wm
        for c in nd["children"]:
            walk(c, wm)
    walk(rig["root_t_pid"], Matrix.Identity(4))
    return world_m


def skin_verts_to_blender(md: dict, world_m: dict[int, Matrix]) -> list[tuple[float, float, float]]:
    bmats = [
        world_m[btp] @ Matrix((bp[0:4], bp[4:8], bp[8:12], bp[12:16]))
        for btp, bp in zip(md["bone_t_pids"], md["bind_poses"])
    ]
    out = []
    for v, ws, bs in zip(md["vertices"], md["bone_weights"], md["bone_indices"]):
        vp = Vector((v[0], v[1], v[2], 1.0))
        acc = Vector((0.0, 0.0, 0.0))
        for w, bi in zip(ws, bs):
            if w > 1e-5:
                tv = bmats[bi] @ vp
                acc += Vector((tv.x, tv.y, tv.z)) * w
        out.append((acc.x, acc.z, acc.y))
    return out


def bake_3d_ao_cycles(md_mid: dict, md_alpha: dict, world_m: dict[int, Matrix], bake_size: int = 512) -> tuple[np.ndarray, np.ndarray]:
    """Bake true 3D Cycles Ambient Occlusion for Mid & Alpha_Mid simultaneously.
    Deduplicates overlapping double-sided UV shells (keeping the outward-facing face for baking while
    retaining full double-sided occluder geometry) so mirrored/paired UV islands have ZERO bake speckles!
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 24
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.use_denoising = False
    scene.world = bpy.data.worlds.new("AO_World")

    # Compute character torso center in Blender coords (X, Z, Y) for outward-normal preference
    body_center = Vector((0.0, 0.0, 1.05))

    def filter_unique_uv_faces(verts_bl: list[tuple[float, float, float]], md: dict) -> list[tuple[int, int, int]]:
        """When two triangles share nearly identical UV centroids (paired front/back or mirrored halves),
        keep ONLY the triangle facing most outward from body_center so Cycles never z-fights in UV bake space!"""
        uvs = md["uv0"]
        buckets: dict[tuple[int, int], list[tuple[float, tuple[int, int, int]]]] = {}
        for t in md["triangles"]:
            a, b, c = t[0], t[2], t[1]
            u0, v0 = uvs[a]; u1, v1 = uvs[b]; u2, v2 = uvs[c]
            key = (int(((u0 + u1 + u2) / 3.0) * 180), int(((v0 + v1 + v2) / 3.0) * 180))
            va, vb, vc = Vector(verts_bl[a]), Vector(verts_bl[b]), Vector(verts_bl[c])
            n = (vb - va).cross(vc - va)
            nlen = n.length
            if nlen > 1e-8:
                n /= nlen
            ctr = (va + vb + vc) / 3.0
            outward = (ctr - body_center).normalized()
            # Prefer faces pointing outward & slightly upward (exposed side of paired double-sided cloth/hair!)
            score = n.dot(outward) + 0.25 * n.z
            buckets.setdefault(key, []).append((score, (a, b, c)))
        kept = []
        for items in buckets.values():
            if len(items) == 1:
                kept.append(items[0][1])
            else:
                items.sort(key=lambda x: x[0], reverse=True)
                # Keep best outward face; keep additional faces only if their 3D centers are >3cm apart (non-paired)
                chosen = [items[0][1]]
                c0 = (Vector(verts_bl[items[0][1][0]]) + Vector(verts_bl[items[0][1][1]]) + Vector(verts_bl[items[0][1][2]])) / 3.0
                for sc, tri in items[1:]:
                    ci = (Vector(verts_bl[tri[0]]) + Vector(verts_bl[tri[1]]) + Vector(verts_bl[tri[2]])) / 3.0
                    if (ci - c0).length > 0.04 and sc > -0.1:
                        chosen.append(tri)
                        break
                kept.extend(chosen)
        return kept

    objs = {}
    imgs = {}
    for key, md in [("mid", md_mid), ("alpha", md_alpha)]:
        verts = skin_verts_to_blender(md, world_m)
        bake_tris = filter_unique_uv_faces(verts, md)
        me = bpy.data.meshes.new(f"ao_{key}")
        me.from_pydata(verts, [], bake_tris)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        uv_layer = me.uv_layers.new(name="UVMap")
        for poly in me.polygons:
            for li in poly.loop_indices:
                vi = me.loops[li].vertex_index
                uv_layer.data[li].uv = tuple(md["uv0"][vi])
        me.update()
        obj = bpy.data.objects.new(f"ao_{key}", me)
        bpy.context.collection.objects.link(obj)

        mat = bpy.data.materials.new(f"mat_ao_{key}")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out_n = nt.nodes.new("ShaderNodeOutputMaterial")
        ao_n = nt.nodes.new("ShaderNodeAmbientOcclusion")
        ao_n.samples = 16
        ao_n.inputs["Distance"].default_value = 0.38
        ao_n.only_local = False
        emi_n = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(ao_n.outputs["AO"], emi_n.inputs["Color"])
        nt.links.new(emi_n.outputs["Emission"], out_n.inputs["Surface"])

        img_node = nt.nodes.new("ShaderNodeTexImage")
        b_img = bpy.data.images.new(f"bake_ao_{key}", width=bake_size, height=bake_size, alpha=False)
        img_node.image = b_img
        nt.nodes.active = img_node
        obj.data.materials.append(mat)
        objs[key] = obj
        imgs[key] = b_img
        print(f"  Prepared AO bake mesh ({key}): {len(md['triangles'])} -> {len(bake_tris)} unique-UV outward tris")

    scene.render.bake.margin = 12
    scene.render.bake.margin_type = "EXTEND"

    ao_arrays = {}
    for key in ("mid", "alpha"):
        for o in bpy.context.scene.objects:
            o.select_set(False)
        objs[key].select_set(True)
        bpy.context.view_layer.objects.active = objs[key]
        bpy.ops.object.bake(type="EMIT")
        out_p = OUT_DIR / f"raw_cycles_ao_{key}.png"
        imgs[key].filepath_raw = str(out_p)
        imgs[key].file_format = "PNG"
        imgs[key].save()
        arr = np.empty(bake_size * bake_size * 4, dtype=np.float32)
        imgs[key].pixels.foreach_get(arr)
        ao_arrays[key] = np.clip(arr.reshape((bake_size, bake_size, 4))[::-1, :, 0].copy(), 0.0, 1.0)
        print(f"  Baked Cycles 3D AO ({key}): mean={ao_arrays[key].mean():.3f}, min={ao_arrays[key].min():.3f}, p10={np.percentile(ao_arrays[key], 10):.3f}")

    return ao_arrays["mid"], ao_arrays["alpha"]


def rasterize_zone_masks(md: dict, rig: dict, classifier, size: int = 512) -> dict[str, np.ndarray]:
    """Exact triangle-level UV zone rasterization in pure numpy (dilated 2px across seams)."""
    nodes = rig["nodes"]
    bnames = [nodes[str(p)]["name"] for p in md["bone_t_pids"]]
    uvs = md["uv0"]
    bidx = md["bone_indices"]

    zones: dict[str, np.ndarray] = {}
    for t in md["triangles"]:
        bn = bnames[bidx[t[0]][0]]
        u0, v0 = uvs[t[0]]
        u1, v1 = uvs[t[1]]
        u2, v2 = uvs[t[2]]
        z = classifier(bn, (u0 + u1 + u2) / 3.0, (v0 + v1 + v2) / 3.0)
        if z not in zones:
            zones[z] = np.zeros((size, size), dtype=np.float32)
        mask = zones[z]

        x0, y0 = u0 * (size - 1), (1.0 - v0) * (size - 1)
        x1, y1 = u1 * (size - 1), (1.0 - v1) * (size - 1)
        x2, y2 = u2 * (size - 1), (1.0 - v2) * (size - 1)

        min_x = max(0, int(math.floor(min(x0, x1, x2))))
        max_x = min(size - 1, int(math.ceil(max(x0, x1, x2))))
        min_y = max(0, int(math.floor(min(y0, y1, y2))))
        max_y = min(size - 1, int(math.ceil(max(y0, y1, y2))))
        if min_x > max_x or min_y > max_y:
            continue

        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-8:
            mask[min_y:max_y + 1, min_x:max_x + 1] = 1.0
            continue

        yy, xx = np.mgrid[min_y:max_y + 1, min_x:max_x + 1]
        w0 = ((y1 - y2) * (xx - x2) + (x2 - x1) * (yy - y2)) / denom
        w1 = ((y2 - y0) * (xx - x2) + (x0 - x2) * (yy - y2)) / denom
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -0.02) & (w1 >= -0.02) & (w2 >= -0.02)
        sub = mask[min_y:max_y + 1, min_x:max_x + 1]
        sub[inside] = 1.0

    for z in list(zones.keys()):
        zones[z] = max_dilate_2d(zones[z], radius=2)
    return zones


def compute_sobel_normal(height_01: np.ndarray, strength_map: np.ndarray) -> np.ndarray:
    """Compute crisp tangent-space RGB normal map [0..255] with spatially varying strength."""
    h, w = height_01.shape
    pad = np.pad(height_01, 1, mode="edge")
    gx = (
        (pad[0:h, 2:w+2] + 2.0 * pad[1:h+1, 2:w+2] + pad[2:h+2, 2:w+2])
        - (pad[0:h, 0:w] + 2.0 * pad[1:h+1, 0:w] + pad[2:h+2, 0:w])
    ) * 0.25
    gy = (
        (pad[2:h+2, 0:w] + 2.0 * pad[2:h+2, 1:w+1] + pad[2:h+2, 2:w+2])
        - (pad[0:h, 0:w] + 2.0 * pad[0:h, 1:w+1] + pad[0:h, 2:w+2])
    ) * 0.25

    nx = -gx * strength_map
    ny = gy * strength_map
    nz = np.ones_like(nx)
    inv = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-8)
    r = np.clip((nx * inv * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    g = np.clip((ny * inv * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
    b = np.clip((nz * inv * 0.5 + 0.5) * 255.0, 128, 255).astype(np.uint8)
    return np.stack([r, g, b], axis=-1)


def build_mid_pbr(md_mid: dict, rig: dict, ao_3d: np.ndarray, size: int = 512):
    print("\n--- Building Mid (Body / Armor / Robes / Face) 512px PBR Maps ---")
    diff_rgba = load_png_rgba(EXTRACT / "textures/50704_LiXinTongShuai_Mid_m0__MainTex.png", size)
    ms_rgba = load_png_rgba(EXTRACT / "textures/50704_LiXinTongShuai_Mid_m0__MetalSmoothTex.png", size)
    diff = diff_rgba[:, :, :3]
    aov_rough = ms_rgba[:, :, 0]
    aov_metal = ms_rgba[:, :, 1]
    r, g, b = diff[:, :, 0], diff[:, :, 1], diff[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    def classify_mid(bn: str, cu: float, cv: float) -> str:
        if "Head" in bn or "Neck" in bn:
            if cu < 0.30 and cv > 0.50:
                return "face"
            return "head_acc"
        if "Hand" in bn or "Finger" in bn:
            return "skin"
        if "Cloth" in bn:
            return "cloth"
        if "Thigh" in bn or "Calf" in bn or "Foot" in bn or "Toe" in bn:
            return "legs"
        if "Shoulder" in bn or "Clavicle" in bn or "Arm" in bn:
            return "armor_arm"
        return "torso"

    zm = rasterize_zone_masks(md_mid, rig, classify_mid, size)
    m_face = zm.get("face", np.zeros((size, size), dtype=np.float32))
    m_skin = np.clip(m_face + zm.get("skin", 0.0), 0.0, 1.0)
    m_cloth = zm.get("cloth", np.zeros((size, size), dtype=np.float32))
    m_armor_zone = np.clip(zm.get("armor_arm", 0.0) + zm.get("torso", 0.0) + zm.get("head_acc", 0.0), 0.0, 1.0)
    m_legs = zm.get("legs", np.zeros((size, size), dtype=np.float32))

    # Warm gold detector (armor filigree + golden robe lines, strictly excluding face/skin)
    gold_hue = np.clip((r - b - 0.08) / 0.16, 0.0, 1.0) * np.clip((g - b - 0.04) / 0.14, 0.0, 1.0) * np.clip((r - 0.30) / 0.25, 0.0, 1.0)
    gold_mask = np.clip(np.maximum(aov_metal * np.clip((r - b) / 0.12, 0.0, 1.0), gold_hue * 0.90), 0.0, 1.0) * (1.0 - m_skin)

    # Silver-blue metallic armor plates: trust AoV's genuine _MetalSmoothTex.G channel (aov_metal)
    # so white silk chest sash & left cloth sleeve (where aov_metal ≈ 0) NEVER turn chrome!
    silver_armor = np.clip(aov_metal * 1.15 * (1.0 - gold_mask * 0.7), 0.0, 1.0)
    # Only boost cool metallic plate luster where AoV ALREADY flags metal (>0.16) or bluish armor trim (b > r + 0.06 in shoulder)
    blue_armor_trim = zm.get("armor_arm", 0.0) * np.clip((b - r - 0.05) / 0.12, 0.0, 1.0) * np.clip((0.42 - aov_rough) / 0.20, 0.0, 1.0) * np.clip((luma - 0.35) / 0.30, 0.0, 1.0)
    silver_metal = np.clip(np.maximum(silver_armor, blue_armor_trim * 0.65), 0.0, 1.0) * (1.0 - gold_mask * 0.5)

    # 1. Metallic (0..1): Full gleaming imperial gold (0.94..0.98) & silver-steel (0.78..0.90), STRICT 0 on skin & white silk robes!
    metallic = np.clip(np.maximum(gold_mask * 0.98, silver_metal * 0.90), 0.0, 1.0) * (1.0 - m_skin)
    # Protect pure white/ivory silk robes & sleeves (where aov_metal < 0.12 and not gold) from accidental chrome
    white_silk = (aov_metal < 0.12) & (gold_mask < 0.25) & (blue_armor_trim < 0.25)
    metallic = np.where(white_silk, 0.0, metallic)
    metallic = np.where((m_cloth > 0.5) & (gold_mask < 0.28), metallic * 0.08, metallic)

    # 2. Roughness (0..1): Glossy gold/silver (0.16..0.30), crisp porcelain satin silk (0.56..0.72) on white robes/sleeves, smooth skin (0.76)
    roughness = np.clip(aov_rough, 0.18, 0.90)
    roughness = np.where(white_silk, np.clip(0.56 + 0.16 * aov_rough, 0.56, 0.74), roughness)
    roughness = roughness * (1.0 - gold_mask) + np.clip(0.17 + 0.11 * (1.0 - luma), 0.16, 0.28) * gold_mask
    roughness = roughness * (1.0 - silver_metal * 0.85) + np.clip(0.20 + 0.12 * (1.0 - luma), 0.18, 0.32) * (silver_metal * 0.85)
    cloth_only = np.clip(m_cloth + white_silk.astype(np.float32), 0.0, 1.0) * (1.0 - gold_mask) * (1.0 - m_skin)
    roughness = roughness * (1.0 - cloth_only * 0.7) + np.clip(0.56 + 0.16 * aov_rough, 0.56, 0.74) * (cloth_only * 0.7)
    roughness = roughness * (1.0 - m_skin) + 0.76 * m_skin
    roughness = np.clip(roughness, 0.16, 0.88)

    # 3. Skin SSS (g.B): ONLY on face/neck/hands (feathered for MLBB 3S LUT!)
    skin_sss = np.clip(gaussian_blur_2d(m_skin, 3.0) * 0.88, 0.0, 0.92)

    # 4. Real 3D Cycles Baked AO + subtle micro-cavity (velvety smooth, zero speckles!)
    ao_sm = gaussian_blur_2d(ao_3d, 2.0)
    luma_blur = gaussian_blur_2d(luma, 6.0)
    cavity = np.clip(1.0 + (luma - luma_blur) * 1.15, 0.68, 1.05)
    ao_final = np.clip(np.power(np.clip(ao_sm, 0.08, 1.0), 1.15) * (0.82 + 0.18 * cavity), 0.34, 1.0)
    # Keep face clean & luminous while preserving chin/collar depth
    ao_final = np.where(m_face > 0.5, np.clip(ao_final * 0.50 + 0.50, 0.74, 1.0), ao_final)

    # 5. Lobby _AO_Em_Sanshe: R=Real 3D AO, G=Silk/Cloth/Gold mask, B=Rim/Sanshe mask
    silk_mask = np.clip(0.88 * cloth_only + 0.92 * m_skin + 0.78 * gold_mask + 0.45 * silver_metal + 0.30 * m_legs, 0.25, 0.96)
    sanshe_mask = np.clip(0.92 * np.power(ao_final, 0.5), 0.35, 0.96)

    # 6. Lobby _EmissionTex (RGB) & Battle Emissive: STRICT ZERO on robes/skin/boots; subtle warm gold glow ONLY on gold trim!
    gold_shine = np.clip((gold_mask - 0.38) / 0.48, 0.0, 1.0) * np.clip((luma - 0.34) / 0.40, 0.0, 1.0)
    gold_robe_line = m_cloth * np.clip((gold_mask - 0.26) / 0.40, 0.0, 1.0) * np.clip((luma - 0.30) / 0.35, 0.0, 1.0)
    emi_strength = np.clip(np.maximum(gold_shine * 0.72, gold_robe_line * 0.90), 0.0, 0.90) * (1.0 - m_skin)
    emi_rgb = np.stack([
        np.clip(emi_strength * 215.0, 0, 255),
        np.clip(emi_strength * 162.0, 0, 255),
        np.clip(emi_strength * 44.0,  0, 255),
    ], axis=-1).astype(np.uint8)

    # 7. Per-Zone Multi-Scale Normal Map (linear cs=0)
    h_fine = gaussian_blur_2d(luma, 0.6)
    h_med = gaussian_blur_2d(luma, 2.2)
    height_comb = np.clip(0.55 * h_fine + 0.45 * h_med + 0.14 * gold_mask, 0.0, 1.0)
    n_strength = 0.18 * m_skin + (1.0 - m_skin) * (0.76 + 0.85 * np.maximum(gold_mask, silver_metal))
    normal_rgb = compute_sobel_normal(height_comb, n_strength)

    # 8. Battle _RoughEmissiveEnv & _SpecularTex (calibrated to donor zeo_skin08_pbs_s!)
    btl_emi = np.clip(emi_strength * 165.0, 0, 175).astype(np.uint8)
    btl_env = np.clip(metallic * 255.0, 0, 255).astype(np.uint8)
    ree_rgb = np.stack([(roughness * 255.0).astype(np.uint8), btl_emi, btl_env], axis=-1)

    diel_val = 0.12 + 0.05 * (1.0 - roughness)
    spec_r = diel_val * (1.0 - metallic) + np.clip(r * 0.55 + 0.45, 0.55, 1.0) * (0.82 + 0.18 * (1.0 - roughness)) * metallic
    spec_g = diel_val * (1.0 - metallic) + np.clip(g * 0.55 + 0.40, 0.48, 0.96) * (0.82 + 0.18 * (1.0 - roughness)) * metallic
    spec_b = diel_val * (1.0 - metallic) + np.clip(b * 0.60 + 0.35, 0.30, 0.98) * (0.82 + 0.18 * (1.0 - roughness)) * metallic
    spec_r = spec_r * (1.0 - gold_mask * 0.5) + 0.96 * (gold_mask * 0.5)
    spec_g = spec_g * (1.0 - gold_mask * 0.5) + 0.82 * (gold_mask * 0.5)
    spec_b = spec_b * (1.0 - gold_mask * 0.5) + 0.44 * (gold_mask * 0.5)
    spec_rgb = np.clip(np.stack([spec_r, spec_g, spec_b], axis=-1) * 255.0, 18, 255).astype(np.uint8)

    mrs_rgb = np.stack([(metallic * 255.0).astype(np.uint8), (roughness * 255.0).astype(np.uint8), (skin_sss * 255.0).astype(np.uint8)], axis=-1)
    aoe_rgb = np.stack([(ao_final * 255.0).astype(np.uint8), (silk_mask * 255.0).astype(np.uint8), (sanshe_mask * 255.0).astype(np.uint8)], axis=-1)

    for fname, arr in [
        ("mid_normal.png", normal_rgb),
        ("mid_mrs.png", mrs_rgb),
        ("mid_aoe.png", aoe_rgb),
        ("mid_emissive.png", emi_rgb),
        ("mid_ree.png", ree_rgb),
        ("mid_spec.png", spec_rgb),
    ]:
        save_png_rgb(arr, OUT_DIR / fname)
    print(f"  Mid stats: metal>0.5={((metallic>0.5).mean()*100):.1f}%, rough_mean={roughness.mean():.2f}, ao_mean={ao_final.mean():.2f} (min={ao_final.min():.2f}), emi>0.1={((emi_strength>0.1).mean()*100):.1f}%")


def build_alpha_pbr(md_alpha: dict, rig: dict, ao_3d: np.ndarray, size: int = 512):
    print("\n--- Building Alpha_Mid (Hair / Sword+RedOrb / BackCloak / InkWings / Tassel) 512px PBR Maps ---")
    diff_rgba = load_png_rgba(EXTRACT / "textures/50704_LiXinTongShuai_Alpha_Mid_m0__MainTex.png", size)
    diff = diff_rgba[:, :, :3]
    r, g, b = diff[:, :, 0], diff[:, :, 1], diff[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    def classify_alpha(bn: str, cu: float, cv: float) -> str:
        if "Cloak" in bn:
            return "cloak"
        if bn in ("Bone_Weapon_07", "Bone_Weapon_08"):
            return "ink_wing"
        if bn in ("Bone_Weapon_03", "Bone_Weapon_04", "Bone_Weapon_05"):
            return "tassel"
        if "Weapon" in bn:
            return "weapon"
        if "Hair" in bn:
            if 0.37 <= cu <= 0.53 and 0.12 <= cv <= 0.70:
                return "hair_braid"
            return "hair_flow_u"
        if "Head" in bn:
            if (cv > 0.74 and cu > 0.28) or (cv < 0.14 and cu > 0.35):
                return "hair_flow_u"
            return "head_orn"
        return "head_orn"

    zm = rasterize_zone_masks(md_alpha, rig, classify_alpha, size)
    m_weapon = zm.get("weapon", np.zeros((size, size), dtype=np.float32))
    m_tassel = zm.get("tassel", np.zeros((size, size), dtype=np.float32))
    m_head_orn = zm.get("head_orn", np.zeros((size, size), dtype=np.float32))
    m_hair_u = zm.get("hair_flow_u", np.zeros((size, size), dtype=np.float32))
    m_hair_v = zm.get("hair_braid", np.zeros((size, size), dtype=np.float32))
    m_hair = np.clip(m_hair_u + m_hair_v, 0.0, 1.0)
    m_cloak = zm.get("cloak", np.zeros((size, size), dtype=np.float32))
    m_ink = zm.get("ink_wing", np.zeros((size, size), dtype=np.float32))

    # 1. RED ORB ON SWORD HILT (strictly pure ruby crimson — zero orange/gold sword bleed!):
    #    True crimson has high R, very low G (<0.34) and low B (<0.32), R-G > 0.24!
    red_orb = (
        np.clip((r - g - 0.24) / 0.16, 0.0, 1.0)
        * np.clip((r - b - 0.24) / 0.16, 0.0, 1.0)
        * np.clip((0.36 - g) / 0.14, 0.0, 1.0)
        * np.clip((r - 0.38) / 0.20, 0.0, 1.0)
    )
    red_orb *= np.clip(m_weapon + m_tassel, 0.0, 1.0)
    red_orb_glow = gaussian_blur_2d(max_dilate_2d(red_orb, radius=2), 1.4)

    # 2. Gold Sword / Phoenix Guard / Gold Hair Ornaments / Gold Braid Clasp
    gold_hue = np.clip((r - b - 0.10) / 0.18, 0.0, 1.0) * np.clip((g - b - 0.05) / 0.15, 0.0, 1.0) * np.clip((r - 0.32) / 0.25, 0.0, 1.0)
    gold_metal = gold_hue * np.clip(m_weapon + m_head_orn + m_hair_v * 0.65, 0.0, 1.0) * (1.0 - red_orb)
    # 3. Dark Steel / Silver Sword Blade
    steel_metal = np.clip(m_weapon + m_head_orn * 0.7, 0.0, 1.0) * (1.0 - gold_metal) * (1.0 - red_orb) * np.clip((luma - 0.08) / 0.15, 0.0, 1.0)
    # 4. Jade Ring on Weapon_03 (teal-cyan)
    jade_ring = np.clip(m_tassel * np.clip((g + b) * 0.5 - r + 0.04, 0.0, 0.3) / 0.15, 0.0, 1.0)

    # Metallic (0..1) — REAL 512px map replacing old 16x16 constant 0.08!
    metallic = np.zeros((size, size), dtype=np.float32)
    metallic = np.maximum(metallic, gold_metal * 0.96)
    metallic = np.maximum(metallic, steel_metal * 0.84)
    metallic = np.maximum(metallic, m_ink * 0.42 * np.clip((luma - 0.20) / 0.30, 0.0, 1.0))
    metallic = np.maximum(metallic, red_orb * 0.20)
    metallic = np.maximum(metallic, jade_ring * 0.18)
    metallic = np.where((m_hair > 0.5) & (gold_metal < 0.35), 0.02, metallic)
    metallic = np.where(m_cloak > 0.5, 0.05, metallic)
    metallic = np.clip(metallic, 0.0, 0.98)

    # Roughness (0..1)
    roughness = np.full((size, size), 0.58, dtype=np.float32)
    roughness = roughness * (1.0 - m_hair) + np.clip(0.44 + 0.12 * (1.0 - luma), 0.42, 0.56) * m_hair
    roughness = roughness * (1.0 - m_cloak) + 0.58 * m_cloak
    roughness = roughness * (1.0 - m_ink) + 0.34 * m_ink
    roughness = roughness * (1.0 - steel_metal) + np.clip(0.24 + 0.10 * (1.0 - luma), 0.22, 0.34) * steel_metal
    roughness = roughness * (1.0 - gold_metal) + np.clip(0.16 + 0.10 * (1.0 - luma), 0.16, 0.26) * gold_metal
    roughness = roughness * (1.0 - jade_ring) + 0.18 * jade_ring
    roughness = roughness * (1.0 - red_orb) + 0.10 * red_orb
    roughness = np.clip(roughness, 0.10, 0.85)

    skin_sss = np.zeros((size, size), dtype=np.float32)

    # Real 3D Cycles Baked AO (velvety smooth, zero overlapping-UV speckles!)
    ao_sm = gaussian_blur_2d(ao_3d, 2.0)
    ao_final = np.clip(np.power(np.clip(ao_sm, 0.10, 1.0), 1.12), 0.36, 1.0)
    ao_final = np.where(red_orb_glow > 0.2, 1.0, ao_final)
    ao_final = np.where(m_cloak > 0.5, np.clip(ao_final * 0.50 + 0.50, 0.68, 1.0), ao_final)

    # Lobby _AO_Em_Sanshe: R=AO, G=Silk/Gold/Orb (0 on hair!), B=Rim
    silk_mask = np.clip(0.85 * gold_metal + 1.0 * red_orb_glow + 0.72 * m_cloak + 0.65 * m_tassel + 0.45 * steel_metal, 0.0, 1.0)
    silk_mask = np.where((m_hair > 0.5) & (gold_metal < 0.35), 0.0, silk_mask)
    sanshe_mask = np.clip(0.85 * np.power(ao_final, 0.5), 0.30, 0.96)
    sanshe_mask = np.where((m_hair > 0.5) & (gold_metal < 0.35), 0.72, sanshe_mask)

    # Lobby _EmissionTex (RGB): LUMINOUS RUBY INNER GLOW ON SWORD RED ORB + subtle warm gold gleam on carved gold sword ridges!
    gold_ridge = np.clip((gold_metal - 0.42) / 0.45, 0.0, 1.0) * np.clip((luma - 0.45) / 0.35, 0.0, 1.0) * m_weapon
    er = np.clip(red_orb_glow * 255.0 + gold_ridge * 175.0, 0, 255)
    eg = np.clip(red_orb_glow * 46.0  + gold_ridge * 128.0, 0, 255)
    eb = np.clip(red_orb_glow * 22.0  + gold_ridge * 34.0,  0, 255)
    emi_rgb = np.stack([er, eg, eb], axis=-1).astype(np.uint8)

    # UV-flow-aligned Kajiya-Kay Anisotropic Hair Shift _MaskTex (for MLBB zeo_Skin_high_hair!)
    rng = np.random.default_rng(50704)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    noise_y = rng.normal(0.0, 1.0, size).astype(np.float32)
    noise_x = rng.normal(0.0, 1.0, size).astype(np.float32)
    strand_h = (
        0.45 * np.sin(yy * 0.55 + np.sin(xx * 0.03) * 2.0)
        + 0.30 * np.sin(yy * 1.35 + xx * 0.02)
        + 0.25 * noise_y[:, None]
    )
    strand_v = (
        0.45 * np.sin(xx * 0.65 + np.sin(yy * 0.04) * 2.5)
        + 0.30 * np.sin(xx * 1.50)
        + 0.25 * noise_x[None, :]
    )
    shift_h = np.clip(64.0 + strand_h * 34.0, 18.0, 125.0)
    shift_v = np.clip(64.0 + strand_v * 34.0, 18.0, 125.0)
    shift_g = shift_h * (1.0 - m_hair_v) + shift_v * m_hair_v
    hair_r = np.clip((0.35 + 0.65 * ao_final) * (0.45 + 0.55 * luma) * 245.0, 20.0, 245.0)
    hair_mask_rgb = np.stack([hair_r.astype(np.uint8), shift_g.astype(np.uint8), np.zeros((size, size), dtype=np.uint8)], axis=-1)

    # Per-Zone Multi-Scale Normal Map (linear cs=0)
    h_fine = gaussian_blur_2d(luma, 0.5)
    h_med = gaussian_blur_2d(luma, 2.0)
    strand_height = ((shift_g - 64.0) / 64.0) * 0.12 * m_hair
    height_comb = np.clip(0.55 * h_fine + 0.45 * h_med + strand_height, 0.0, 1.0)
    n_strength = np.clip(
        1.50 * np.maximum(gold_metal, steel_metal)
        + 0.90 * m_hair * (1.0 - gold_metal)
        + 0.72 * np.maximum(m_cloak, m_ink)
        + 0.75 * m_tassel * (1.0 - red_orb)
        + 0.20 * red_orb,
        0.20, 1.65,
    )
    normal_rgb = compute_sobel_normal(height_comb, n_strength)

    # Battle _RoughEmissiveEnv & _SpecularTex
    btl_emi = np.clip(red_orb_glow * 248.0 + gold_ridge * 125.0, 0, 250).astype(np.uint8)
    btl_env = np.clip(np.maximum(metallic, red_orb_glow * 0.92) * 255.0, 0, 255).astype(np.uint8)
    ree_rgb = np.stack([(roughness * 255.0).astype(np.uint8), btl_emi, btl_env], axis=-1)

    diel = 0.14 + 0.06 * (1.0 - roughness)
    sr = diel * (1.0 - metallic) + 0.96 * gold_metal + 0.78 * steel_metal + 0.42 * m_hair * (1.0 - metallic) + 1.00 * red_orb
    sg = diel * (1.0 - metallic) + 0.82 * gold_metal + 0.84 * steel_metal + 0.38 * m_hair * (1.0 - metallic) + 0.48 * red_orb
    sb = diel * (1.0 - metallic) + 0.44 * gold_metal + 0.92 * steel_metal + 0.28 * m_hair * (1.0 - metallic) + 0.42 * red_orb
    spec_rgb = np.clip(np.stack([sr, sg, sb], axis=-1) * 255.0, 18, 255).astype(np.uint8)

    mrs_rgb = np.stack([(metallic * 255.0).astype(np.uint8), (roughness * 255.0).astype(np.uint8), (skin_sss * 255.0).astype(np.uint8)], axis=-1)
    aoe_rgb = np.stack([(ao_final * 255.0).astype(np.uint8), (silk_mask * 255.0).astype(np.uint8), (sanshe_mask * 255.0).astype(np.uint8)], axis=-1)

    for fname, arr in [
        ("alpha_normal.png", normal_rgb),
        ("alpha_mrs.png", mrs_rgb),
        ("alpha_aoe.png", aoe_rgb),
        ("alpha_emissive.png", emi_rgb),
        ("alpha_hair_mask.png", hair_mask_rgb),
        ("alpha_ree.png", ree_rgb),
        ("alpha_spec.png", spec_rgb),
    ]:
        save_png_rgb(arr, OUT_DIR / fname)
    print(f"  Alpha_Mid stats: metal>0.5={((metallic>0.5).mean()*100):.1f}%, red_orb={((red_orb>0.2).mean()*100):.2f}%, rough_mean={roughness.mean():.2f}, ao_mean={ao_final.mean():.2f}")


def main():
    import sys
    reuse_ao = "--reuse-ao" in sys.argv
    print("=== FASE 1: BAKING 3D CYCLES AO & PRECISION PBR MAPS FOR LING EDRAS ===")
    rig = json.loads((EXTRACT / "rig.json").read_text())
    md_mid = json.loads((EXTRACT / "meshes_hd/50704_LiXinTongShuai_Mid.json").read_text())
    md_alpha = json.loads((EXTRACT / "meshes_hd/50704_LiXinTongShuai_Alpha_Mid.json").read_text())

    if reuse_ao and (OUT_DIR / "raw_cycles_ao_mid.png").exists() and (OUT_DIR / "raw_cycles_ao_alpha.png").exists():
        ao_mid = load_png_rgba(OUT_DIR / "raw_cycles_ao_mid.png", 512)[:, :, 0]
        ao_alpha = load_png_rgba(OUT_DIR / "raw_cycles_ao_alpha.png", 512)[:, :, 0]
        print("  Reused existing speckle-free Cycles 3D AO bakes")
    else:
        world_m = compute_idle_world_mats(rig)
        ao_mid, ao_alpha = bake_3d_ao_cycles(md_mid, md_alpha, world_m, bake_size=512)
    build_mid_pbr(md_mid, rig, ao_mid, size=512)
    build_alpha_pbr(md_alpha, rig, ao_alpha, size=512)
    print("=== FASE 1 PBR BAKING COMPLETE ===")


if __name__ == "__main__":
    main()
