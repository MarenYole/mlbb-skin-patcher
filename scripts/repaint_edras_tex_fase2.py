"""Fase 2 UV Transfer + Per-UV-Island 1024x1024 Texture Repaint & Enhancement for Ling Edras (TongShuai).

Runs cleanly in headless Blender (`bpy` + `numpy`, zero external deps):
  1. Bakes speckle-free Cycles 3D Ambient Occlusion on the relaxed UV_Fixed meshes (`meshes_hd_uv2/`).
  2. Transfers Real-ESRGAN 4x AI-upscaled 1024x1024 textures from UV_Orig -> UV_Fixed via Cycles
     supersampled bake ONLY on moved/relaxed UV islands, while preserving 100% bit-exact Real-ESRGAN
     pixels on all untouched islands (Face, Armor, Brocade, Greatsword, Ruby Orb).
  3. Performs surgical per-UV-island 1024x1024 repaint & enhancement:
       - Face & Head Ornaments: crisp eyes/iris catchlight/eyelashes/eyebrows, silky natural porcelain skin
       - Chest Brocade, Shoulder Armor & Gold Lines: sharpened/thickened imperial gold filigree with crisp
         recessed dark outlines, crisp cloud brocade & cool silver-blue armor contrast
       - Front White Robe: porcelain-white -> silver -> ice-blue lower hem gradient, 16% 3D Cycles AO folds
         integrated so creases stay readable without overexposure, muddy olive patch neutralized
       - Back Cloak Panel: completely regraded from dull grey-green to match the front white-silver robe,
         transitioning cleanly into jet-black Sumi-e ink-wash at the wispy alpha trailing hem
       - Hair: removes reddish/peach cast -> neutral silver-blonde / moonlight platinum with multi-scale
         UV-flow-aligned individual hair strands, clean anti-aliased alpha edges, and RGB edge-bleed
         dilation into transparent regions (eliminates dark mipmap fringes!)
       - Greatsword + Ruby Orb: razor-sharp phoenix gold carvings, cool ink-steel bevels, luminous faceted
         ruby orb (orb glow strictly isolated to hilt gem)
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
TEX_DIR = EXTRACT / "tex_fase2"
PBR2_DIR = EXTRACT / "pbr_fase2"
TEX_DIR.mkdir(parents=True, exist_ok=True)
PBR2_DIR.mkdir(parents=True, exist_ok=True)


def load_png_rgba(path: Path, target_size: int = 1024) -> np.ndarray:
    img = bpy.data.images.load(str(path), check_existing=False)
    if img.size[0] != target_size or img.size[1] != target_size:
        img.scale(target_size, target_size)
    w, h = img.size[0], img.size[1]
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    bpy.data.images.remove(img)
    return np.clip(arr.reshape((h, w, 4))[::-1, :, :].copy(), 0.0, 1.0)


def save_png_rgba(arr_u8: np.ndarray, out_path: Path, has_alpha: bool = True):
    h, w, c = arr_u8.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[:, :, :min(c, 4)] = arr_u8[::-1, :, :min(c, 4)].astype(np.float32) / 255.0
    img = bpy.data.images.new(out_path.stem, width=w, height=h, alpha=has_alpha)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = str(out_path)
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def gaussian_blur_2d(arr: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0.15:
        return arr.copy()
    rad = max(1, int(math.ceil(sigma * 3.0)))
    xs = np.arange(-rad, rad + 1, dtype=np.float32)
    kern = np.exp(-0.5 * (xs / sigma) ** 2)
    kern /= kern.sum()
    pad_x = np.pad(arr, ((0, 0), (rad, rad)), mode="edge")
    tmp = np.zeros_like(arr, dtype=np.float32)
    for k, kv in enumerate(kern):
        tmp += pad_x[:, k:k + arr.shape[1]] * kv
    pad_y = np.pad(tmp, ((rad, rad), (0, 0)), mode="edge")
    out = np.zeros_like(arr, dtype=np.float32)
    for k, kv in enumerate(kern):
        out += pad_y[k:k + arr.shape[0], :] * kv
    return out


def gaussian_blur_rgb(rgb: np.ndarray, sigma: float) -> np.ndarray:
    return np.stack([gaussian_blur_2d(rgb[:, :, i], sigma) for i in range(3)], axis=-1)


def max_dilate_2d(arr: np.ndarray, radius: int = 2) -> np.ndarray:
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
        ap = anim_pose.get(nd["rel_path"], {})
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


def filter_unique_uv_faces(verts_bl: list[tuple[float, float, float]], md: dict) -> list[tuple[int, int, int]]:
    body_center = Vector((0.0, 0.0, 1.05))
    uvs = md["uv0"]
    buckets: dict[tuple[int, int], list[tuple[float, tuple[int, int, int]]]] = {}
    for t in md["triangles"]:
        a, b, c = t[0], t[2], t[1]
        u0, v0 = uvs[a]; u1, v1 = uvs[b]; u2, v2 = uvs[c]
        key = (int(((u0 + u1 + u2) / 3.0) * 180), int(((v0 + v1 + v2) / 3.0) * 180))
        va, vb, vc = Vector(verts_bl[a]), Vector(verts_bl[b]), Vector(verts_bl[c])
        n = (vb - va).cross(vc - va)
        if n.length > 1e-8:
            n.normalize()
        ctr = (va + vb + vc) / 3.0
        outward = (ctr - body_center).normalized()
        score = n.dot(outward) + 0.25 * n.z
        buckets.setdefault(key, []).append((score, (a, b, c)))
    kept = []
    for items in buckets.values():
        if len(items) == 1:
            kept.append(items[0][1])
        else:
            items.sort(key=lambda x: x[0], reverse=True)
            chosen = [items[0][1]]
            c0 = (Vector(verts_bl[items[0][1][0]]) + Vector(verts_bl[items[0][1][1]]) + Vector(verts_bl[items[0][1][2]])) / 3.0
            for sc, tri in items[1:]:
                ci = (Vector(verts_bl[tri[0]]) + Vector(verts_bl[tri[1]]) + Vector(verts_bl[tri[2]])) / 3.0
                if (ci - c0).length > 0.04 and sc > -0.1:
                    chosen.append(tri)
                    break
            kept.extend(chosen)
    return kept


def rasterize_zone_masks(md: dict, rig: dict, classifier, size: int = 1024, dilate_px: int = 3) -> dict[str, np.ndarray]:
    nodes = rig["nodes"]
    bnames = [nodes[str(p)]["name"] for p in md["bone_t_pids"]]
    uvs = md["uv0"]
    bidx = md["bone_indices"]
    zones: dict[str, np.ndarray] = {}
    for t in md["triangles"]:
        bn = bnames[bidx[t[0]][0]]
        u0, v0 = uvs[t[0]]; u1, v1 = uvs[t[1]]; u2, v2 = uvs[t[2]]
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
        zones[z] = max_dilate_2d(zones[z], radius=dilate_px)
    return zones


def rasterize_moved_mask(md_orig: dict, md_fixed: dict, size: int = 1024, dilate_px: int = 5) -> np.ndarray:
    """Rasterize exact UV_Fixed footprint of triangles whose UV coordinates changed during relaxation."""
    uv0 = md_orig["uv0"]
    uv1 = md_fixed["uv0"]
    mask = np.zeros((size, size), dtype=np.float32)
    moved_tris = 0
    for t in md_fixed["triangles"]:
        delta = max(
            abs(uv1[vi][0] - uv0[vi][0]) + abs(uv1[vi][1] - uv0[vi][1])
            for vi in t
        )
        if delta < 1e-4:
            continue
        moved_tris += 1
        u0, v0 = uv1[t[0]]; u1, v1 = uv1[t[1]]; u2, v2 = uv1[t[2]]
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
    print(f"  Rasterized {moved_tris} UV-relaxed triangles onto {size}x{size} transfer mask")
    return max_dilate_2d(mask, radius=dilate_px)


def transfer_texture_uv_orig_to_fixed(
    md_orig: dict,
    md_fixed: dict,
    verts_bl: list[tuple[float, float, float]],
    src_path: Path,
    size: int = 1024,
    bake_alpha: bool = False,
) -> np.ndarray:
    """Transfer 1024px Real-ESRGAN texture from UV_Orig -> UV_Fixed on relaxed islands via Cycles
    while keeping 100% bit-exact untouched pixels on stationary islands!"""
    orig_arr = load_png_rgba(src_path, size)
    moved_mask = rasterize_moved_mask(md_orig, md_fixed, size=size, dilate_px=5)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False
    scene.render.bake.margin = 16
    scene.render.bake.margin_type = "EXTEND"

    bake_tris = filter_unique_uv_faces(verts_bl, md_fixed)
    me = bpy.data.meshes.new("uv_xfer")
    me.from_pydata(verts_bl, [], bake_tris)
    uv_orig_l = me.uv_layers.new(name="UV_Orig")
    uv_fix_l = me.uv_layers.new(name="UV_Fixed")
    for poly in me.polygons:
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            uv_orig_l.data[li].uv = tuple(md_orig["uv0"][vi])
            uv_fix_l.data[li].uv = tuple(md_fixed["uv0"][vi])
    me.uv_layers.active = uv_fix_l
    uv_fix_l.active_render = True
    me.update()

    obj = bpy.data.objects.new("uv_xfer", me)
    bpy.context.collection.objects.link(obj)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    src_img = bpy.data.images.load(str(src_path), check_existing=False)
    src_img.colorspace_settings.name = "Non-Color"

    def run_bake(use_alpha_ch: bool) -> np.ndarray:
        mat = bpy.data.materials.new("mat_xfer")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out_n = nt.nodes.new("ShaderNodeOutputMaterial")
        uv_n = nt.nodes.new("ShaderNodeUVMap")
        uv_n.uv_map = "UV_Orig"
        tex_n = nt.nodes.new("ShaderNodeTexImage")
        tex_n.image = src_img
        tex_n.interpolation = "Cubic"
        emi_n = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(uv_n.outputs["UV"], tex_n.inputs["Vector"])
        if use_alpha_ch:
            nt.links.new(tex_n.outputs["Alpha"], emi_n.inputs["Color"])
        else:
            nt.links.new(tex_n.outputs["Color"], emi_n.inputs["Color"])
        nt.links.new(emi_n.outputs["Emission"], out_n.inputs["Surface"])

        dst_n = nt.nodes.new("ShaderNodeTexImage")
        dst_img = bpy.data.images.new("dst_bake", width=size, height=size, alpha=False)
        dst_img.colorspace_settings.name = "Non-Color"
        dst_n.image = dst_img
        nt.nodes.active = dst_n

        obj.data.materials.clear()
        obj.data.materials.append(mat)
        bpy.ops.object.bake(type="EMIT")

        buf = np.empty(size * size * 4, dtype=np.float32)
        dst_img.pixels.foreach_get(buf)
        arr = np.clip(buf.reshape((size, size, 4))[::-1, :, :].copy(), 0.0, 1.0)
        bpy.data.images.remove(dst_img)
        return arr

    baked_rgb = run_bake(use_alpha_ch=False)[:, :, :3]
    out = orig_arr.copy()
    m3 = moved_mask[:, :, None]
    out[:, :, :3] = baked_rgb * m3 + orig_arr[:, :, :3] * (1.0 - m3)

    if bake_alpha:
        baked_a = run_bake(use_alpha_ch=True)[:, :, 0]
        out[:, :, 3] = baked_a * moved_mask + orig_arr[:, :, 3] * (1.0 - moved_mask)

    bpy.data.images.remove(src_img)
    return np.clip(out, 0.0, 1.0)


def bake_3d_ao_uv2(md_mid: dict, md_alpha: dict, world_m: dict[int, Matrix], bake_size: int = 512) -> tuple[np.ndarray, np.ndarray]:
    """Bake speckle-free Cycles 3D Ambient Occlusion directly onto UV_Fixed (`meshes_hd_uv2/`)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 24
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.use_denoising = False
    scene.world = bpy.data.worlds.new("AO2_World")

    objs, imgs = {}, {}
    for key, md in [("mid", md_mid), ("alpha", md_alpha)]:
        verts = skin_verts_to_blender(md, world_m)
        bake_tris = filter_unique_uv_faces(verts, md)
        me = bpy.data.meshes.new(f"ao2_{key}")
        me.from_pydata(verts, [], bake_tris)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        uv_layer = me.uv_layers.new(name="UVMap")
        for poly in me.polygons:
            for li in poly.loop_indices:
                uv_layer.data[li].uv = tuple(md["uv0"][me.loops[li].vertex_index])
        me.update()
        obj = bpy.data.objects.new(f"ao2_{key}", me)
        bpy.context.collection.objects.link(obj)

        mat = bpy.data.materials.new(f"mat_ao2_{key}")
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
        b_img = bpy.data.images.new(f"bake_ao2_{key}", width=bake_size, height=bake_size, alpha=False)
        img_node.image = b_img
        nt.nodes.active = img_node
        obj.data.materials.append(mat)
        objs[key] = obj
        imgs[key] = b_img

    scene.render.bake.margin = 12
    scene.render.bake.margin_type = "EXTEND"
    ao_arrays = {}
    for key in ("mid", "alpha"):
        for o in bpy.context.scene.objects:
            o.select_set(False)
        objs[key].select_set(True)
        bpy.context.view_layer.objects.active = objs[key]
        bpy.ops.object.bake(type="EMIT")
        out_p = PBR2_DIR / f"raw_cycles_ao_{key}.png"
        imgs[key].filepath_raw = str(out_p)
        imgs[key].file_format = "PNG"
        imgs[key].save()
        arr = np.empty(bake_size * bake_size * 4, dtype=np.float32)
        imgs[key].pixels.foreach_get(arr)
        ao_arrays[key] = np.clip(arr.reshape((bake_size, bake_size, 4))[::-1, :, 0].copy(), 0.0, 1.0)
        print(f"  Baked UV_Fixed Cycles 3D AO ({key}): mean={ao_arrays[key].mean():.3f}, p10={np.percentile(ao_arrays[key], 10):.3f}")
    return ao_arrays["mid"], ao_arrays["alpha"]


def upsample_2x(arr: np.ndarray) -> np.ndarray:
    """Clean bilinear 2x upsample (512 -> 1024) in pure numpy."""
    h, w = arr.shape
    out = np.repeat(np.repeat(arr, 2, axis=0), 2, axis=1)
    return gaussian_blur_2d(out, 1.0)


def unsharp_rgb(rgb: np.ndarray, sigma: float, amount: float, mask: np.ndarray | None = None) -> np.ndarray:
    blur = gaussian_blur_rgb(rgb, sigma)
    sharp = np.clip(rgb + (rgb - blur) * amount, 0.0, 1.0)
    if mask is None:
        return sharp
    m = mask[:, :, None]
    return sharp * m + rgb * (1.0 - m)


def dilate_rgb_into_transparent(rgb: np.ndarray, alpha: np.ndarray, iters: int = 12) -> np.ndarray:
    """Push crisp foreground RGB outward into alpha<=0.04 empty margins so GPU trilinear mipmaps
    NEVER bleed black borders onto hair strands or wispy cloak edges!"""
    out = rgb.copy()
    valid = alpha > 0.06
    for _ in range(iters):
        if valid.all():
            break
        # 4-neighbor average from currently valid pixels
        acc = np.zeros_like(out)
        cnt = np.zeros(alpha.shape, dtype=np.float32)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            sv = np.roll(np.roll(valid, dy, axis=0), dx, axis=1)
            sc = np.roll(np.roll(out, dy, axis=0), dx, axis=1)
            if dy == -1: sv[-1, :] = False
            elif dy == 1: sv[0, :] = False
            if dx == -1: sv[:, -1] = False
            elif dx == 1: sv[:, 0] = False
            acc += sc * sv[:, :, None]
            cnt += sv.astype(np.float32)
        fill = (~valid) & (cnt > 0.0)
        if not fill.any():
            break
        out[fill] = acc[fill] / cnt[fill, None]
        valid[fill] = True
    return out


def repaint_mid_1024(md_mid: dict, rig: dict, mid_rgba: np.ndarray, ms_rgba: np.ndarray, ao_512: np.ndarray) -> np.ndarray:
    print("\n--- Repainting Mid 1024x1024 (Face, Armor, Brocade, Gold Filigree, White-Silver-Blue Robe) ---")
    S = 1024
    rgb = mid_rgba[:, :, :3].copy()
    aov_rough = ms_rgba[:, :, 0]
    aov_metal = ms_rgba[:, :, 1]
    ao_1024 = gaussian_blur_2d(upsample_2x(ao_512), 2.5)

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

    zm = rasterize_zone_masks(md_mid, rig, classify_mid, size=S, dilate_px=3)
    m_face = zm.get("face", np.zeros((S, S), dtype=np.float32))
    m_skin = np.clip(m_face + zm.get("skin", 0.0), 0.0, 1.0)
    m_cloth = zm.get("cloth", np.zeros((S, S), dtype=np.float32))
    m_armor = np.clip(zm.get("armor_arm", 0.0) + zm.get("head_acc", 0.0), 0.0, 1.0)
    m_torso = zm.get("torso", np.zeros((S, S), dtype=np.float32))
    m_legs = zm.get("legs", np.zeros((S, S), dtype=np.float32))

    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    # 1. FACE & HEAD ORNAMENTS: Crisp eyes, eyelashes, iris catchlight, eyebrows; silky smooth porcelain skin!
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    u_g = xx / (S - 1.0)
    v_g = 1.0 - yy / (S - 1.0)

    # Dark/high-contrast facial features (eyes, lashes, brows, lip crease)
    luma_grad = np.abs(luma - gaussian_blur_2d(luma, 2.2))
    face_features = m_face * np.clip(
        np.maximum(
            np.clip((0.55 - luma) / 0.28, 0.0, 1.0),
            np.clip((luma_grad - 0.03) / 0.06, 0.0, 1.0),
        ),
        0.0, 1.0,
    )
    # Smooth cheeks/skin slightly away from features so skin stays porcelain-smooth
    skin_smooth_mask = np.clip(m_skin * (1.0 - max_dilate_2d(face_features, radius=3)), 0.0, 1.0)
    rgb = gaussian_blur_rgb(rgb, 0.9) * skin_smooth_mask[:, :, None] + rgb * (1.0 - skin_smooth_mask[:, :, None])
    # Sharpen eyes, eyebrows, eyelashes & lip definition crisply!
    rgb = unsharp_rgb(rgb, sigma=1.0, amount=1.25, mask=face_features)
    # Deepen dark lashes/brows slightly for ultra-crisp close-up readability
    dark_lash = m_face * np.clip((0.32 - luma) / 0.20, 0.0, 1.0) * ((v_g > 0.78) & (u_g < 0.22)).astype(np.float32)
    rgb = rgb * (1.0 - 0.22 * dark_lash[:, :, None])
    # Enrich warm amber-gold iris luminosity & crisp pinpoint catchlight inside the eye ONLY (smooth elliptical mask — zero box edge!)
    eye_dist2 = ((u_g - 0.120) / 0.042) ** 2 + ((v_g - 0.855) / 0.018) ** 2
    eye_roi = m_face * np.exp(-1.5 * eye_dist2) * (eye_dist2 < 1.35).astype(np.float32)
    iris_amber = eye_roi * np.clip((r - b - 0.12) / 0.16, 0.0, 1.0) * np.clip((luma - 0.18) / 0.35, 0.0, 1.0)
    rgb[:, :, 0] = np.clip(rgb[:, :, 0] + iris_amber * 0.12, 0.0, 1.0)
    rgb[:, :, 1] = np.clip(rgb[:, :, 1] + iris_amber * 0.06, 0.0, 1.0)
    rgb[:, :, 2] = np.clip(rgb[:, :, 2] - iris_amber * 0.02, 0.0, 1.0)
    # Sharpen tiny specular eye catchlight strictly inside iris opening (zero spill onto under-eye skin!)
    iris_dist2 = ((u_g - 0.118) / 0.024) ** 2 + ((v_g - 0.854) / 0.011) ** 2
    iris_core = m_face * np.exp(-2.0 * iris_dist2) * (iris_dist2 < 1.1).astype(np.float32)
    eye_bright = iris_core * np.clip((luma - 0.66) / 0.22, 0.0, 1.0)
    rgb = np.clip(rgb + eye_bright[:, :, None] * 0.22, 0.0, 1.0)

    # 2. GOLD FILIGREE & ORNAMENT LINES (armor, chest brocade, robe gold hems — thicker, richer, razor-crisp!)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    gold_hue = (
        np.clip((r - b - 0.09) / 0.16, 0.0, 1.0)
        * np.clip((g - b - 0.04) / 0.13, 0.0, 1.0)
        * np.clip((r - 0.28) / 0.22, 0.0, 1.0)
    )
    gold_mask = np.clip(np.maximum(aov_metal * np.clip((r - b) / 0.12, 0.0, 1.0), gold_hue * 0.92), 0.0, 1.0) * (1.0 - m_skin)
    # Subtle 1px thickening of thin gold lines (especially on chest brocade & robes!) + crisp recessed dark border
    gold_dil = max_dilate_2d(gold_mask, radius=1)
    gold_outer_ring = np.clip(max_dilate_2d(gold_dil, radius=2) - gold_dil, 0.0, 1.0) * (1.0 - m_skin)
    # Deepen dark recessed engraving outline immediately bordering gold filigree so gold leaps out cleanly!
    rgb = rgb * (1.0 - 0.20 * gold_outer_ring[:, :, None])
    # Thicken thin gold pixels into immediate 1px neighbor with luminous imperial gold
    gold_expand = np.clip(gold_dil - gold_mask, 0.0, 1.0) * (1.0 - m_skin) * np.clip(m_cloth + m_torso + m_armor, 0.0, 1.0)
    gold_tone = np.stack([
        np.clip(r * 0.45 + 0.50, 0.45, 0.96),
        np.clip(g * 0.45 + 0.39, 0.34, 0.80),
        np.clip(b * 0.35 + 0.12, 0.08, 0.36),
    ], axis=-1)
    rgb = rgb * (1.0 - 0.42 * gold_expand[:, :, None]) + gold_tone * (0.42 * gold_expand[:, :, None])
    # Enrich imperial gold metallic clarity & highlights
    rgb = unsharp_rgb(rgb, sigma=1.1, amount=1.35, mask=gold_dil)
    gold_hi = gold_dil * np.clip((luma - 0.36) / 0.40, 0.0, 1.0)
    rgb[:, :, 0] = np.clip(rgb[:, :, 0] + gold_hi * 0.08, 0.0, 1.0)
    rgb[:, :, 1] = np.clip(rgb[:, :, 1] + gold_hi * 0.05, 0.0, 1.0)
    rgb[:, :, 2] = np.clip(rgb[:, :, 2] - gold_hi * 0.03, 0.0, 1.0)

    # 3. CHEST BROCADE & ARMOR ENGRAVINGS (crisp dark ink brocade, luminous sapphire motif, sharp silver plates!)
    non_skin_armor = np.clip(m_torso + m_armor + m_legs, 0.0, 1.0) * (1.0 - m_skin) * (1.0 - gold_dil)
    # Dual-scale detail sharpening for brocade & carved armor engravings
    rgb = unsharp_rgb(rgb, sigma=2.2, amount=0.55, mask=non_skin_armor)
    rgb = unsharp_rgb(rgb, sigma=0.85, amount=0.95, mask=non_skin_armor)
    # Boost sapphire-blue trim/brocade richness cleanly
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    blue_accent = np.clip((b - r - 0.05) / 0.14, 0.0, 1.0) * (1.0 - m_skin)
    rgb[:, :, 0] = np.clip(rgb[:, :, 0] - blue_accent * 0.04, 0.0, 1.0)
    rgb[:, :, 1] = np.clip(rgb[:, :, 1] + blue_accent * 0.02, 0.0, 1.0)
    rgb[:, :, 2] = np.clip(rgb[:, :, 2] + blue_accent * 0.10, 0.0, 1.0)

    # 4. FRONT & SIDE WHITE ROBE (`m_cloth` + white silk sleeves/sashes):
    #    Porcelain-white -> silver -> ice-blue lower hem gradient, crisp folds from 3D Cycles AO, ZERO blow-out!
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    cloth_non_gold = m_cloth * (1.0 - gold_dil) * (1.0 - m_skin)
    white_silk_zone = np.clip(cloth_non_gold + (aov_metal < 0.12).astype(np.float32) * (luma > 0.58).astype(np.float32) * (1.0 - m_skin) * (1.0 - gold_dil), 0.0, 1.0)

    # Neutralize muddy yellow/olive cast on white/light-grey cloth -> crisp cool porcelain-white/silver!
    sat = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    light_cloth = white_silk_zone * np.clip((luma - 0.42) / 0.25, 0.0, 1.0) * np.clip((0.22 - sat) / 0.16, 0.0, 1.0)
    # Shift light neutral/warm-grey cloth slightly toward refined porcelain white-silver (B slightly > R in shadows!)
    porc_r = np.clip(luma * 0.965, 0.0, 0.91)
    porc_g = np.clip(luma * 0.985, 0.0, 0.93)
    porc_b = np.clip(luma * 1.025 + 0.015, 0.0, 0.96)
    porc_rgb = np.stack([porc_r, porc_g, porc_b], axis=-1)
    rgb = rgb * (1.0 - 0.52 * light_cloth[:, :, None]) + porc_rgb * (0.52 * light_cloth[:, :, None])

    # Lower skirt hem cool ice-blue silk gradient (bottom of Mid cloth island: U > 0.65, V < 0.24)
    lower_hem = cloth_non_gold * np.clip((0.26 - v_g) / 0.20, 0.0, 1.0) * np.clip((u_g - 0.68) / 0.10, 0.0, 1.0)
    rgb[:, :, 0] = np.clip(rgb[:, :, 0] * (1.0 - 0.14 * lower_hem), 0.0, 1.0)
    rgb[:, :, 1] = np.clip(rgb[:, :, 1] * (1.0 - 0.04 * lower_hem), 0.0, 1.0)
    rgb[:, :, 2] = np.clip(rgb[:, :, 2] + 0.08 * lower_hem * np.clip(1.0 - rgb[:, :, 2], 0.0, 1.0), 0.0, 1.0)

    # Integrate gentle 18% real 3D Cycles AO + cool slate-blue crevice shading into white silk folds so
    # creases NEVER wash out on the sides/bottom under Hero Viewer light!
    ao_fold = np.clip(np.power(np.clip(ao_1024, 0.10, 1.0), 1.20), 0.35, 1.0)
    fold_mul_r = 0.80 + 0.20 * ao_fold
    fold_mul_g = 0.82 + 0.18 * ao_fold
    fold_mul_b = 0.87 + 0.13 * ao_fold
    fold_mul = np.stack([fold_mul_r, fold_mul_g, fold_mul_b], axis=-1)
    rgb = rgb * (1.0 - white_silk_zone[:, :, None]) + (rgb * fold_mul) * white_silk_zone[:, :, None]

    # Enhance medium cloth fold readability (local contrast on cloth folds) & cap white silk at 0.92 (anti-overexposure!)
    rgb = unsharp_rgb(rgb, sigma=3.0, amount=0.45, mask=white_silk_zone)
    rgb = unsharp_rgb(rgb, sigma=0.9, amount=0.55, mask=cloth_non_gold)
    rgb = np.where(white_silk_zone[:, :, None] > 0.5, np.minimum(rgb, 0.92), rgb)

    out = np.ones((S, S, 4), dtype=np.float32)
    out[:, :, :3] = np.clip(rgb, 0.0, 1.0)
    out[:, :, 3] = 1.0
    print(f"  Mid 1024px repainted: cloth_mean={rgb[m_cloth > 0.5].mean(0).round(3)}, face_mean={rgb[m_face > 0.5].mean(0).round(3)}")
    return out


def repaint_alpha_1024(md_alpha: dict, rig: dict, alpha_rgba: np.ndarray, ao_512: np.ndarray) -> np.ndarray:
    print("\n--- Repainting Alpha_Mid 1024x1024 (Silver-Blonde Hair + Strands, White-Silver->Ink Back Cloak, Sword + Ruby Orb) ---")
    S = 1024
    rgb = alpha_rgba[:, :, :3].copy()
    alp = alpha_rgba[:, :, 3].copy()
    ao_1024 = gaussian_blur_2d(upsample_2x(ao_512), 2.5)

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

    zm = rasterize_zone_masks(md_alpha, rig, classify_alpha, size=S, dilate_px=3)
    m_weapon = zm.get("weapon", np.zeros((S, S), dtype=np.float32))
    m_tassel = zm.get("tassel", np.zeros((S, S), dtype=np.float32))
    m_head_orn = zm.get("head_orn", np.zeros((S, S), dtype=np.float32))
    m_hair_u = zm.get("hair_flow_u", np.zeros((S, S), dtype=np.float32))
    m_hair_v = zm.get("hair_braid", np.zeros((S, S), dtype=np.float32))
    m_hair = np.clip(m_hair_u + m_hair_v, 0.0, 1.0)
    m_cloak = zm.get("cloak", np.zeros((S, S), dtype=np.float32))
    m_ink = zm.get("ink_wing", np.zeros((S, S), dtype=np.float32))

    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    u_g = xx / (S - 1.0)
    v_g = 1.0 - yy / (S - 1.0)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b

    # 1. HAIR: Neutralize reddish/rosy/peach tint -> luminous moonlight SILVER-BLONDE + crisp 1024px UV-flow strands!
    #    Strictly exclude sapphire-blue upper braid ribbon, golden braid clasp, AND golden hairpin ornament (U < 0.285, V > 0.62)!
    blue_ribbon = max_dilate_2d(np.clip((b - r - 0.07) / 0.13, 0.0, 1.0) * m_hair, radius=2)
    gold_orn_on_hair = max_dilate_2d(
        np.clip((r - b - 0.13) / 0.12, 0.0, 1.0)
        * np.clip((g - b - 0.06) / 0.10, 0.0, 1.0)
        * np.clip((r - 0.30) / 0.18, 0.0, 1.0)
        * m_hair,
        radius=4,
    )
    hairpin_protect = ((u_g < 0.288) & (v_g > 0.61)).astype(np.float32)
    # Also protect the entire horizontal band of the gold braid clasp (U=[0.39..0.51], V=[0.49..0.56])!
    clasp_band = ((u_g >= 0.385) & (u_g <= 0.515) & (v_g >= 0.492) & (v_g <= 0.560)).astype(np.float32)
    m_hair_protect = np.clip(blue_ribbon + gold_orn_on_hair + hairpin_protect + clasp_band, 0.0, 1.0)
    m_blonde_hair = m_hair * (1.0 - m_hair_protect) * (alp > 0.04).astype(np.float32)

    # Remap luminance cleanly to luminous xianxia SILVER-BLONDE (cool ash-silver shadows B>R, pale champagne-platinum highlights!)
    h_lum = np.clip((luma - 0.12) / 0.72, 0.0, 1.0)
    rng = np.random.default_rng(202602)
    ny_fine = gaussian_blur_2d(rng.normal(0.0, 1.0, (S, 1)).astype(np.float32), 0.7)[:, 0]
    ny_med = gaussian_blur_2d(rng.normal(0.0, 1.0, (S, 1)).astype(np.float32), 2.4)[:, 0]
    nx_fine = gaussian_blur_2d(rng.normal(0.0, 1.0, (1, S)).astype(np.float32), 0.7)[0, :]
    nx_med = gaussian_blur_2d(rng.normal(0.0, 1.0, (1, S)).astype(np.float32), 2.4)[0, :]

    wave_y = yy + 6.0 * np.sin(xx * 0.018) + 2.5 * np.cos(xx * 0.045)
    wy_idx = np.clip(np.round(wave_y).astype(np.int32), 0, S - 1)
    strand_u = (
        0.38 * np.sin(wave_y * 0.85 + np.sin(xx * 0.025) * 1.6)
        + 0.28 * np.sin(wave_y * 1.95 - xx * 0.015)
        + 0.22 * ny_fine[wy_idx]
        + 0.16 * ny_med[wy_idx]
    )
    s_u_pos = np.clip(np.sin(wave_y * 0.72 + np.cos(xx * 0.02) * 1.8) * 0.5 + 0.5, 1e-4, 1.0)
    hi_strand_u = np.power(s_u_pos, 5.0) * np.clip(0.55 + 0.45 * np.sin(xx * 0.022 + yy * 0.01), 0.0, 1.0)

    wave_x = xx + 4.5 * np.sin(yy * 0.055)
    wx_idx = np.clip(np.round(wave_x).astype(np.int32), 0, S - 1)
    strand_v = (
        0.38 * np.sin(wave_x * 1.05 + yy * 0.08)
        + 0.28 * np.sin(wave_x * 2.15 - yy * 0.06)
        + 0.22 * nx_fine[wx_idx]
        + 0.16 * nx_med[wx_idx]
    )
    s_v_pos = np.clip(np.sin(wave_x * 0.90 + yy * 0.07) * 0.5 + 0.5, 1e-4, 1.0)
    hi_strand_v = np.power(s_v_pos, 5.0)

    strand_val = strand_u * (1.0 - m_hair_v) + strand_v * m_hair_v
    hi_strand = hi_strand_u * (1.0 - m_hair_v) + hi_strand_v * m_hair_v

    ao_hair = np.clip(0.84 + 0.16 * np.power(np.clip(ao_1024, 0.10, 1.0), 1.1), 0.78, 1.0)
    h_lum_str = np.clip((h_lum * 0.94 + 0.06) * ao_hair + strand_val * 0.085 + hi_strand * 0.13, 0.08, 0.98)

    # Luminous neutral SILVER-BLONDE ramp: cool ash-silver roots (B>R, zero red!) -> silky champagne-silver highlights!
    hb_r = np.clip(0.28 + 0.66 * np.power(h_lum_str, 0.90), 0.24, 0.95)
    hb_g = np.clip(0.29 + 0.63 * np.power(h_lum_str, 0.93), 0.25, 0.92)
    hb_b = np.clip(0.34 + 0.52 * np.power(h_lum_str, 1.02), 0.28, 0.87)
    hair_recolor = np.stack([hb_r, hb_g, hb_b], axis=-1)

    m_bh3 = m_blonde_hair[:, :, None]
    rgb = rgb * (1.0 - m_bh3) + (hair_recolor * 0.88 + rgb * 0.12) * m_bh3
    # Sharpen sapphire braid ribbon, gold braid clasp & golden hairpin ornament crisply!
    rgb = unsharp_rgb(rgb, sigma=1.1, amount=1.20, mask=m_hair_protect * m_hair)
    rgb[:, :, 2] = np.clip(rgb[:, :, 2] + blue_ribbon * 0.08, 0.0, 1.0)

    # 2. BACK CLOAK PANEL (`m_cloak`, Bone_Cloak_01..04):
    #    Completely regrade from dull muddy grey-green to MATCH front white-silver robe -> ice-silver -> jet-black Sumi-e ink hem!
    #    V runs from ~0.755 (top waist attachment) down to ~0.156 (bottom wispy alpha hem)
    t_raw = np.clip((0.755 - v_g) / (0.755 - 0.165), 0.0, 1.0)
    # Organic Sumi-e brushstroke waviness in the ink transition zone so the white->ink fade looks hand-painted!
    ink_wave = (
        0.055 * np.sin(u_g * 26.0 + 0.8)
        + 0.030 * np.cos(u_g * 58.0 - v_g * 12.0)
        + 0.020 * np.sin(u_g * 115.0 + v_g * 25.0)
    )
    t_cloak = np.clip(t_raw + ink_wave * np.clip((t_raw - 0.35) / 0.45, 0.0, 1.0), 0.0, 1.0)

    # Extract original fold & cloud texture detail from the cloak's luminance (preserves authentic fold lines!)
    c_luma = 0.299 * alpha_rgba[:, :, 0] + 0.587 * alpha_rgba[:, :, 1] + 0.114 * alpha_rgba[:, :, 2]
    c_fold = c_luma - gaussian_blur_2d(c_luma, 16.0)
    c_fine = c_luma - gaussian_blur_2d(c_luma, 2.5)
    # Add subtle vertical draped silk fold shading along U so panel has rich flowing pleats
    pleat = 0.045 * np.sin(u_g * 48.0 + t_raw * 2.4) + 0.025 * np.cos(u_g * 92.0 - t_raw * 1.5)
    fold_detail = np.clip(1.0 + c_fold * 2.1 + c_fine * 1.3 + pleat, 0.62, 1.18)

    # Smooth 4-stop xianxia gradient matching front robe -> jet-black ink fade:
    #   Stop 0 (t=0.00): Porcelain White-Silver  (0.84, 0.86, 0.90)  <- matches front white robe!
    #   Stop 1 (t=0.45): Cool Silver-Ice         (0.70, 0.76, 0.85)
    #   Stop 2 (t=0.72): Deep Sumi-e Slate-Ink   (0.18, 0.21, 0.27)
    #   Stop 3 (t=0.90..1.0): Jet-Black Ink      (0.04, 0.05, 0.07)
    def lerp_stops(t: np.ndarray, stops: list[tuple[float, float]]) -> np.ndarray:
        res = np.full_like(t, stops[0][1])
        for (t0, v0), (t1, v1) in zip(stops[:-1], stops[1:]):
            w = np.clip((t - t0) / max(1e-5, t1 - t0), 0.0, 1.0)
            w_sm = w * w * (3.0 - 2.0 * w)
            sel = (t >= t0) & (t <= t1)
            res = np.where(sel, v0 + (v1 - v0) * w_sm, res)
        res = np.where(t > stops[-1][0], stops[-1][1], res)
        return res

    cl_r = lerp_stops(t_cloak, [(0.00, 0.84), (0.44, 0.69), (0.70, 0.16), (0.88, 0.045)])
    cl_g = lerp_stops(t_cloak, [(0.00, 0.86), (0.44, 0.75), (0.70, 0.19), (0.88, 0.052)])
    cl_b = lerp_stops(t_cloak, [(0.00, 0.90), (0.44, 0.84), (0.70, 0.25), (0.88, 0.070)])

    # Modulate with crisp folds + real 3D Cycles AO (keep top bright & clean, creases readable!)
    ao_cl = np.clip(0.80 + 0.20 * np.power(np.clip(ao_1024, 0.10, 1.0), 1.15), 0.74, 1.0)
    cloak_rgb = np.stack([
        np.clip(cl_r * fold_detail * ao_cl, 0.02, 0.91),
        np.clip(cl_g * fold_detail * ao_cl, 0.025, 0.92),
        np.clip(cl_b * fold_detail * ao_cl, 0.035, 0.95),
    ], axis=-1)

    # Also add a crisp delicate silver-gold filigree mist accent along the upper-middle cloud folds (where original had bright veins!)
    bright_vein = m_cloak * np.clip((c_fold - 0.055) / 0.08, 0.0, 1.0) * np.clip((0.75 - t_cloak) / 0.25, 0.0, 1.0)
    cloak_rgb[:, :, 0] = np.clip(cloak_rgb[:, :, 0] + bright_vein * 0.10, 0.0, 0.93)
    cloak_rgb[:, :, 1] = np.clip(cloak_rgb[:, :, 1] + bright_vein * 0.11, 0.0, 0.94)
    cloak_rgb[:, :, 2] = np.clip(cloak_rgb[:, :, 2] + bright_vein * 0.13, 0.0, 0.96)

    m_cl3 = m_cloak[:, :, None]
    rgb = rgb * (1.0 - m_cl3) + cloak_rgb * m_cl3

    # 3. FLOATING INK SWORD WINGS (`m_ink`): remove muddy green tint -> cool silver-ice core + jet-black ink edge!
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    i_lum = 0.299 * r + 0.587 * g + 0.114 * b
    ink_cool = np.stack([
        np.clip(i_lum * 0.92, 0.0, 0.92),
        np.clip(i_lum * 0.98, 0.0, 0.94),
        np.clip(i_lum * 1.10 + 0.02, 0.0, 0.98),
    ], axis=-1)
    m_ink3 = (m_ink * (1.0 - m_cloak))[:, :, None]
    rgb = rgb * (1.0 - 0.65 * m_ink3) + ink_cool * (0.65 * m_ink3)
    rgb = unsharp_rgb(rgb, sigma=1.1, amount=0.90, mask=m_ink)

    # 4. GREATSWORD + RUBY RED ORB + HEAD ORNAMENTS + TASSEL:
    #    Crisp phoenix gold engravings, cool ink-steel bevels, luminous faceted ruby orb!
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    luma = 0.299 * r + 0.587 * g + 0.114 * b
    red_orb = (
        np.clip((r - g - 0.24) / 0.16, 0.0, 1.0)
        * np.clip((r - b - 0.24) / 0.16, 0.0, 1.0)
        * np.clip((0.36 - g) / 0.14, 0.0, 1.0)
        * np.clip((r - 0.38) / 0.20, 0.0, 1.0)
        * np.clip(m_weapon + m_tassel, 0.0, 1.0)
    )
    solid_metal_zone = np.clip(m_weapon + m_head_orn + m_tassel, 0.0, 1.0) * (1.0 - m_hair) * (1.0 - m_cloak) * (1.0 - red_orb)
    # Dual-scale razor clarity on sword carvings & ornaments
    rgb = unsharp_rgb(rgb, sigma=2.0, amount=0.55, mask=solid_metal_zone)
    rgb = unsharp_rgb(rgb, sigma=0.85, amount=1.15, mask=solid_metal_zone)

    # Enrich gold sword/ornament metallic warmth & dark engraved crevices
    w_gold = (
        np.clip((r - b - 0.10) / 0.16, 0.0, 1.0)
        * np.clip((g - b - 0.05) / 0.14, 0.0, 1.0)
        * np.clip((r - 0.30) / 0.22, 0.0, 1.0)
        * solid_metal_zone
    )
    w_gold_hi = w_gold * np.clip((luma - 0.42) / 0.38, 0.0, 1.0)
    rgb[:, :, 0] = np.clip(rgb[:, :, 0] + w_gold_hi * 0.08, 0.0, 1.0)
    rgb[:, :, 1] = np.clip(rgb[:, :, 1] + w_gold_hi * 0.05, 0.0, 1.0)
    rgb[:, :, 2] = np.clip(rgb[:, :, 2] - w_gold_hi * 0.03, 0.0, 1.0)

    # Luminous faceted ruby red orb (core highlight + deep crimson jewel richness!)
    orb_core = red_orb * np.clip((r - 0.55) / 0.35, 0.0, 1.0)
    rgb[:, :, 0] = np.clip(rgb[:, :, 0] + red_orb * 0.20 + orb_core * 0.15, 0.0, 1.0)
    rgb[:, :, 1] = np.clip(rgb[:, :, 1] * (1.0 - 0.35 * red_orb) + orb_core * 0.24, 0.0, 1.0)
    rgb[:, :, 2] = np.clip(rgb[:, :, 2] * (1.0 - 0.40 * red_orb) + orb_core * 0.18, 0.0, 1.0)

    # 5. ANTI-ALIASED ALPHA REFINEMENT + RGB EDGE-BLEED DILATION (ZERO dark mipmap fringes on hair/cloak!)
    # Smoothly refine hair/ornament alpha edges without eroding delicate wispy cloak fade
    hair_a_blur = gaussian_blur_2d(alp, 0.65)
    hair_a_crisp = np.clip((hair_a_blur - 0.12) / 0.76, 0.0, 1.0)
    # Keep cloak's delicate wispy ink fade 100% smooth; refine hair tip alpha cleanly!
    alp_clean = alp * (1.0 - m_hair) + (alp * 0.45 + hair_a_crisp * 0.55) * m_hair
    alp_clean = np.clip(alp_clean, 0.0, 1.0)

    # Push crisp foreground hair/cloak/weapon RGB outward 14px into transparent background so trilinear mipmaps
    # NEVER sample black (0,0,0) across hair strands or wispy cloak hems!
    rgb_bled = dilate_rgb_into_transparent(rgb, alp_clean, iters=14)

    out = np.empty((S, S, 4), dtype=np.float32)
    out[:, :, :3] = np.clip(rgb_bled, 0.0, 1.0)
    out[:, :, 3] = alp_clean
    print(f"  Alpha_Mid 1024px repainted:")
    print(f"    Hair  mean RGB = {rgb[m_blonde_hair > 0.5].mean(0).round(3)} (neutral silver-blonde!)")
    print(f"    Cloak top RGB  = {rgb[(m_cloak > 0.5) & (t_cloak < 0.35)].mean(0).round(3)} (porcelain white-silver!)")
    print(f"    Cloak hem RGB  = {rgb[(m_cloak > 0.5) & (t_cloak > 0.80) & (alp_clean > 0.1)].mean(0).round(3)} (Sumi-e black ink!)")
    return out


def main():
    import sys
    reuse_ao = "--reuse-ao" in sys.argv
    print("=== FASE 2: UV TRANSFER + PER-UV-ISLAND 1024x1024 REPAINT ===")
    rig = json.loads((EXTRACT / "rig.json").read_text())
    md_mid_orig = json.loads((EXTRACT / "meshes_hd/50704_LiXinTongShuai_Mid.json").read_text())
    md_alpha_orig = json.loads((EXTRACT / "meshes_hd/50704_LiXinTongShuai_Alpha_Mid.json").read_text())
    md_mid_uv2 = json.loads((EXTRACT / "meshes_hd_uv2/50704_LiXinTongShuai_Mid.json").read_text())
    md_alpha_uv2 = json.loads((EXTRACT / "meshes_hd_uv2/50704_LiXinTongShuai_Alpha_Mid.json").read_text())

    world_m = compute_idle_world_mats(rig)

    # 1. Bake fresh speckle-free Cycles 3D AO on relaxed UV_Fixed meshes (or reuse existing)
    if reuse_ao and (PBR2_DIR / "raw_cycles_ao_mid.png").exists() and (PBR2_DIR / "raw_cycles_ao_alpha.png").exists():
        ao_mid_512 = load_png_rgba(PBR2_DIR / "raw_cycles_ao_mid.png", 512)[:, :, 0]
        ao_alpha_512 = load_png_rgba(PBR2_DIR / "raw_cycles_ao_alpha.png", 512)[:, :, 0]
        print("  Reused existing UV_Fixed Cycles 3D AO bakes")
    else:
        ao_mid_512, ao_alpha_512 = bake_3d_ao_uv2(md_mid_uv2, md_alpha_uv2, world_m, bake_size=512)

    # 2. Transfer Real-ESRGAN 1024x1024 textures from UV_Orig -> UV_Fixed on moved islands (cache for fast re-runs!)
    if reuse_ao and (TEX_DIR / "mid_xfer_1024.png").exists() and (TEX_DIR / "alpha_xfer_1024.png").exists() and (TEX_DIR / "mid_ms_uv2_1024.png").exists():
        mid_xfer = load_png_rgba(TEX_DIR / "mid_xfer_1024.png", 1024)
        ms_xfer = load_png_rgba(TEX_DIR / "mid_ms_uv2_1024.png", 1024)
        alpha_xfer = load_png_rgba(TEX_DIR / "alpha_xfer_1024.png", 1024)
        print("  Reused existing UV_Fixed transferred 1024px textures")
    else:
        verts_mid = skin_verts_to_blender(md_mid_uv2, world_m)
        verts_alpha = skin_verts_to_blender(md_alpha_uv2, world_m)
        print("\n--- Transferring Real-ESRGAN 1024px textures (UV_Orig -> UV_Fixed) ---")
        mid_xfer = transfer_texture_uv_orig_to_fixed(md_mid_orig, md_mid_uv2, verts_mid, TEX_DIR / "esrgan_mid_rgb.png", size=1024, bake_alpha=False)
        ms_xfer = transfer_texture_uv_orig_to_fixed(md_mid_orig, md_mid_uv2, verts_mid, TEX_DIR / "esrgan_mid_ms.png", size=1024, bake_alpha=False)
        alpha_xfer = transfer_texture_uv_orig_to_fixed(md_alpha_orig, md_alpha_uv2, verts_alpha, TEX_DIR / "esrgan_alpha_rgba.png", size=1024, bake_alpha=True)
        save_png_rgba((mid_xfer * 255.0).astype(np.uint8), TEX_DIR / "mid_xfer_1024.png", has_alpha=False)
        save_png_rgba((ms_xfer * 255.0).astype(np.uint8), TEX_DIR / "mid_ms_uv2_1024.png", has_alpha=False)
        save_png_rgba((alpha_xfer * 255.0).astype(np.uint8), TEX_DIR / "alpha_xfer_1024.png", has_alpha=True)

    # 3. Surgical Per-UV-Island 1024x1024 Repaint & Enhancement
    mid_final = repaint_mid_1024(md_mid_uv2, rig, mid_xfer, ms_xfer, ao_mid_512)
    alpha_final = repaint_alpha_1024(md_alpha_uv2, rig, alpha_xfer, ao_alpha_512)

    save_png_rgba((mid_final * 255.0).astype(np.uint8), TEX_DIR / "mid_diffuse_1024.png", has_alpha=False)
    save_png_rgba((alpha_final * 255.0).astype(np.uint8), TEX_DIR / "alpha_diffuse_1024.png", has_alpha=True)
    print("\nSaved final Fase 2 1024x1024 textures to work/edras_extract/tongshuai/tex_fase2/!")


if __name__ == "__main__":
    main()
