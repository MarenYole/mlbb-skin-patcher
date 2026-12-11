"""Fase 3B (Lobby Hero Viewer AAA Upgrade) Face/Hand Diffuse Enhancement + High-to-Low Normal,
Fresh 24.6k Cycles 3D AO, & Glossy-Eye/SSS/Glove MRS Baker for Ling Edras (TongShuai).

Outputs self-contained Lobby textures & PBR maps in:
  work/edras_extract/tongshuai/pbr_fase3_lobby/
    - mid_diffuse_1024.png   (enhanced porcelain face, jewel golden-amber eyes, natural sculpted lips,
                              clean cheek shading, warm bare L-hand & sleek R-hand fingerless warrior glove!)
    - alpha_diffuse_1024.png (clean Fase 2 1024px copy for self-contained Lobby suite)
    - mid_normal.png / alpha_normal.png (43k->24.6k High-to-Low + RNM + crisp sculpted face/glove relief)
    - mid_mrs.png / alpha_mrs.png (wet glossy eyes R=0.08, satin lips R=0.28, 3S porcelain skin, armored R-glove!)
    - mid_aoe.png / alpha_aoe.png (fresh 24.6k Cycles 3D AO incl. inter-finger & orbital socket AO!)
    - mid_emissive.png / alpha_emissive.png / alpha_hair_mask.png
"""
from __future__ import annotations

import json
import math
import shutil
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT = BASE / "work/edras_extract/tongshuai"
TEX2_DIR = EXTRACT / "tex_fase2"
PBR2_DIR = EXTRACT / "pbr_fase2"
MESH_HP_DIR = EXTRACT / "meshes_hd_uv2"
MESH_LP_DIR = EXTRACT / "meshes_lobby_v3"
OUT_DIR = EXTRACT / "pbr_fase3_lobby"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def load_png_rgba(path: Path, target_size: int) -> np.ndarray:
    img = bpy.data.images.load(str(path), check_existing=False)
    if img.size[0] != target_size or img.size[1] != target_size:
        img.scale(target_size, target_size)
    w, h = img.size[0], img.size[1]
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    bpy.data.images.remove(img)
    return np.clip(arr.reshape((h, w, 4))[::-1, :, :].copy(), 0.0, 1.0)


def save_png_rgb(arr_u8: np.ndarray, out_path: Path):
    h, w, _ = arr_u8.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[:, :, :3] = arr_u8[::-1, :, :].astype(np.float32) / 255.0
    img = bpy.data.images.new(out_path.stem, width=w, height=h, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(rgba.ravel())
    img.filepath_raw = str(out_path)
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


def save_png_rgba(arr_u8: np.ndarray, out_path: Path):
    h, w, c = arr_u8.shape
    rgba = np.ones((h, w, 4), dtype=np.float32)
    rgba[:, :, :min(c, 4)] = arr_u8[::-1, :, :min(c, 4)].astype(np.float32) / 255.0
    img = bpy.data.images.new(out_path.stem, width=w, height=h, alpha=True)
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
        p, r, s = ap.get(1, nd["pos"]), ap.get(2, nd["rot"]), ap.get(3, nd["scale"])
        wm = parent_m @ (Matrix.Translation(Vector(p)) @ u_quat_to_mat(r) @ Matrix.Diagonal((s[0], s[1], s[2], 1.0)))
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


def rasterize_zone_masks(md: dict, rig: dict, classifier, size: int = 1024) -> dict[str, np.ndarray]:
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
        zones[z] = max_dilate_2d(zones[z], radius=3)
    return zones


# ==============================================================================
# LOBBY FACE & HAND HIGH-DETAIL DIFFUSE + MICRO-NORMAL + MRS ENHANCEMENT
# ==============================================================================

def enhance_lobby_face_and_hands(
    mid_diff_rgba: np.ndarray,
    mid_norm_rgb: np.ndarray,
    mid_mrs_512: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Surgical 1024px Lobby Portrait & Hand enhancement:
      1. Face Diffuse (U in [0..0.28], V in [0.58..0.99]):
           - Removes harsh cheek/jaw line artifacts & smooths porcelain skin micro-gradients
           - Repaints overly harsh dark-red upturned lip corners into natural, sculpted warm rose lips
             with crisp lip-parting line, soft Cupid's bow highlight, and subtle lower-lip gloss!
           - Enriches golden-amber eyes: crisp radial iris fibers, deep dark limbal ring, luminous
             warm amber lower crescent, clean ivory sclera, crisp dual catchlights & defined lashes!
           - Adds subtle warm peach subsurface blush on cheeks, nose tip, and upper eyelid crease!
      2. Hands Diffuse:
           - L Hand bare skin (U=[0.125..0.205], V=[0.550..0.600]): removes dark blotches -> clean
             warm porcelain skin with soft rose knuckle/fingertip subsurface tint!
           - R Hand fingerless warrior glove (U=[0.498..0.588], V=[0.610..0.668]): sleek satin-slate
             armor palm + crisp imperial crimson & gold knuckle cuff + clean warm bare-skin fingers!
      3. Sculpted Micro-Normal Detail (Face brow/eyelid/nose/philtrum/lips + R-hand glove cuff ridge).
      4. MRS (512px): Glossy wet eyes (rough=0.08), satin lips (rough=0.28), 3S porcelain skin
         (rough=0.50, SSS=0.90), satin-metallic R-hand glove (metal=0.42, rough=0.34).
    """
    print("\n--- Enhancing 1024px Lobby Face & Hand Diffuse / Micro-Normal / MRS ---")
    H, W, _ = mid_diff_rgba.shape
    diff = mid_diff_rgba.copy()
    rgb = diff[:, :, :3].copy()

    # Coordinate grids in UV space (U in [0..1], V in [0..1] where y=0 -> V=1, y=H-1 -> V=0)
    uu = np.linspace(0.0, 1.0, W, dtype=np.float32)[None, :]
    vv = np.linspace(1.0, 0.0, H, dtype=np.float32)[:, None]

    def g2(u0, su, v0, sv):
        return np.exp(-0.5 * (((uu - u0) / su) ** 2 + ((vv - v0) / sv) ** 2))

    # Sample Edras's authentic clean warm porcelain cheek skin color (U~0.11..0.16, V~0.76..0.80)
    skin_patch = rgb[int((1-0.80)*H):int((1-0.75)*H), int(0.10*W):int(0.16*W)]
    skin_base = np.median(skin_patch.reshape(-1, 3), axis=0).astype(np.float32)
    # Slightly luminous warm porcelain tone matching Edras's portrait!
    skin_warm = np.clip(skin_base * np.array([1.03, 1.01, 0.99], dtype=np.float32), 0.0, 1.0)
    print(f"  Sampled authentic Edras porcelain skin RGB: {[round(float(x)*255) for x in skin_base]}")

    # ------------------------------------------------------------------
    # 1A. SOFTEN HARSH CHEEK / JAW SLASH & ADD NATURAL PORCELAIN BLUSH
    # ------------------------------------------------------------------
    # Clean skin mask strictly avoiding eyes (V 0.828..0.870), brows (V 0.870..0.905), nostrils (U<0.055, V 0.71..0.74), lips (U<0.072, V 0.65..0.70)
    face_skin_zone = (uu < 0.255) & (vv > 0.590) & (vv < 0.960)
    keep_features = (
        g2(0.120, 0.062, 0.850, 0.022) +   # eye & lashes
        g2(0.112, 0.068, 0.886, 0.017) +   # eyebrow
        g2(0.024, 0.026, 0.725, 0.016) +   # nostrils
        g2(0.024, 0.044, 0.676, 0.022)     # lips
    )
    clean_skin_w = np.clip(face_skin_zone.astype(np.float32) * (1.0 - np.clip(keep_features * 1.4, 0.0, 1.0)), 0.0, 1.0)
    # Soften harsh dark contour streaks on outer cheek & jaw (U in [0.14..0.24], V in [0.65..0.82])
    cheek_slash = g2(0.195, 0.048, 0.735, 0.075) * clean_skin_w
    rgb_sm = gaussian_blur_rgb(rgb, 5.5)
    # Gently lift overly dark streaks toward smooth local skin + porcelain base
    dark_dip = np.clip((skin_base.mean() - rgb.mean(axis=2)) * 2.2, 0.0, 1.0)
    fix_w = np.clip(cheek_slash * (0.45 + 0.55 * dark_dip), 0.0, 0.85)[:, :, None]
    rgb = rgb * (1.0 - fix_w) + (0.65 * rgb_sm + 0.35 * skin_warm[None, None, :]) * fix_w

    # Add delicate warm peach-rose porcelain skin life:
    # - Subtle cheekbone warmth, gentle nose-tip/bridge warmth, soft upper eyelid crease warm shadow
    blush_col = np.array([0.92, 0.64, 0.56], dtype=np.float32)
    blush_m = (
        0.13 * g2(0.145, 0.048, 0.785, 0.032) +   # cheekbone peach blush
        0.10 * g2(0.016, 0.024, 0.742, 0.018) +   # warm nose tip
        0.12 * g2(0.118, 0.045, 0.822, 0.010)     # delicate lower-lid peach warmth
    ) * clean_skin_w
    rgb = rgb * (1.0 - blush_m[:, :, None]) + blush_col[None, None, :] * blush_m[:, :, None]

    # Soft porcelain highlight along nose bridge, center forehead, and cheekbone crest!
    hi_col = np.array([0.99, 0.96, 0.93], dtype=np.float32)
    hi_m = (
        0.14 * g2(0.004, 0.012, 0.790, 0.045) +   # nose bridge highlight
        0.12 * g2(0.005, 0.014, 0.744, 0.012) +   # nose tip catchlight
        0.09 * g2(0.140, 0.032, 0.804, 0.015) +   # upper cheek / aegyosal glow
        0.07 * g2(0.045, 0.055, 0.925, 0.022)     # forehead porcelain glow
    ) * clean_skin_w
    rgb = rgb * (1.0 - hi_m[:, :, None]) + hi_col[None, None, :] * hi_m[:, :, None]

    # ------------------------------------------------------------------
    # 1B. REPAINT NATURAL SCULPTED NOBLE LIPS (FIX HARSH RED CORNERS!)
    # ------------------------------------------------------------------
    # First neutralize the overly saturated dark-red streak at mouth corners (U in [0.035..0.072], V in [0.665..0.692])
    corner_fix = g2(0.052, 0.020, 0.678, 0.015) * (uu < 0.085)
    rgb = rgb * (1.0 - 0.82 * corner_fix[:, :, None]) + skin_warm[None, None, :] * (0.82 * corner_fix[:, :, None])

    # Paint clean, refined sculpted Xuanhuan noble lips (U in [0..0.048], V in [0.654..0.696])
    # Natural lip shape: soft Cupid's bow upper lip + fuller rose-peach lower lip + crisp soft mouth line
    lip_u = np.clip(uu / 0.046, 0.0, 2.0)
    # Gentle natural smile/poise curve along lip seam V(u)
    v_seam = 0.6775 - 0.0020 * np.cos(np.minimum(np.pi, lip_u * np.pi)) + 0.0025 * (lip_u ** 2)
    upper_h = 0.0105 * np.maximum(0.0, 1.0 - (np.maximum(0.0, lip_u) ** 1.6)) * (0.88 + 0.12 * np.sin(np.minimum(1.0, lip_u) * np.pi))
    lower_h = 0.0145 * np.maximum(0.0, 1.0 - (np.maximum(0.0, lip_u) ** 1.5))

    in_upper = np.clip(1.0 - np.abs(vv - (v_seam + upper_h * 0.50)) / np.maximum(0.002, upper_h * 0.65), 0.0, 1.0)
    in_lower = np.clip(1.0 - np.abs(vv - (v_seam - lower_h * 0.52)) / np.maximum(0.002, lower_h * 0.68), 0.0, 1.0)
    lip_mask = np.clip(np.maximum(in_upper, in_lower) * (1.0 - np.clip((lip_u - 0.85) / 0.25, 0.0, 1.0)), 0.0, 1.0)
    lip_mask = gaussian_blur_2d(lip_mask, 1.5)

    upper_col = np.array([0.80, 0.50, 0.46], dtype=np.float32)   # refined muted rose-terracotta upper lip
    lower_col = np.array([0.87, 0.58, 0.53], dtype=np.float32)   # soft warm peach-rose lower lip
    lip_col = np.where((vv >= v_seam)[:, :, None], upper_col[None, None, :], lower_col[None, None, :])
    rgb = rgb * (1.0 - 0.72 * lip_mask[:, :, None]) + lip_col * (0.72 * lip_mask[:, :, None])

    # Crisp delicate mouth parting crease + soft natural corner dimple (ZERO cartoon red streaks!)
    seam_line = np.exp(-0.5 * ((vv - v_seam) / 0.0021) ** 2) * np.clip(1.0 - (lip_u ** 2.2), 0.0, 1.0)
    seam_col = np.array([0.42, 0.21, 0.19], dtype=np.float32)
    rgb = rgb * (1.0 - 0.78 * seam_line[:, :, None]) + seam_col[None, None, :] * (0.78 * seam_line[:, :, None])
    # Subtle soft lower-lip specular sheen & Cupid's bow highlight
    lip_hi = (
        0.22 * g2(0.011, 0.013, 0.668, 0.0045) +   # lower lip glossy highlight
        0.12 * g2(0.014, 0.010, 0.688, 0.0035)     # Cupid's bow rim light
    )
    rgb = rgb * (1.0 - lip_hi[:, :, None]) + np.array([0.99, 0.90, 0.86], dtype=np.float32)[None, None, :] * lip_hi[:, :, None]

    # ------------------------------------------------------------------
    # 1C. JEWEL-LIKE GOLDEN-AMBER IRIS, CRISP CATCHLIGHTS & EYEBROW DETAIL
    # ------------------------------------------------------------------
    # Iris center measured earlier: U=0.114, V=0.849, radius ~ dU=0.024, dV=0.0125
    # Enhance iris warmth, radial fiber sparkle, dark limbal ring, & crisp dual specular catchlights!
    du_i = (uu - 0.114) / 0.0235
    dv_i = (vv - 0.849) / 0.0122
    r_i = np.sqrt(du_i * du_i + dv_i * dv_i)
    ang_i = np.arctan2(dv_i, du_i)

    # Strictly mask inside existing eye opening (where original isn't bright forehead skin above V=0.862)
    orig_lum = mid_diff_rgba[:, :, :3].mean(axis=2)
    iris_zone = (r_i < 1.08) & (vv > 0.834) & (vv < 0.860) & (uu > 0.086) & (uu < 0.145)
    # Radial golden-amber iris fibers!
    radial = 0.5 + 0.5 * np.sin(ang_i * 18.0 + 1.2 * np.sin(ang_i * 5.0))
    amber_ring = np.clip(1.0 - np.abs(r_i - 0.60) / 0.34, 0.0, 1.0) * iris_zone.astype(np.float32)
    # Radiant lower golden crescent (catches studio light like Honkai/MLBB anime eyes!)
    lower_glow = np.clip((0.848 - vv) / 0.011, 0.0, 1.0) * np.clip(1.0 - np.abs(r_i - 0.58) / 0.30, 0.0, 1.0) * iris_zone.astype(np.float32)
    gold_iris = np.array([0.98, 0.68, 0.22], dtype=np.float32)
    deep_amber = np.array([0.74, 0.36, 0.10], dtype=np.float32)
    iris_tint = deep_amber[None, None, :] * (1.0 - 0.55 * radial[:, :, None]) + gold_iris[None, None, :] * (0.55 * radial[:, :, None])
    rgb = rgb * (1.0 - 0.52 * amber_ring[:, :, None]) + iris_tint * (0.52 * amber_ring[:, :, None])
    rgb = np.clip(rgb + np.array([0.28, 0.18, 0.04], dtype=np.float32)[None, None, :] * lower_glow[:, :, None], 0.0, 1.0)

    # Crisp dark limbal outer ring (r_i ~ 0.90..1.05) + crisp deep pupil (r_i < 0.34)
    limbal = np.exp(-0.5 * ((r_i - 0.93) / 0.09) ** 2) * iris_zone.astype(np.float32)
    pupil = np.clip(1.0 - (r_i / 0.35) ** 3, 0.0, 1.0) * iris_zone.astype(np.float32)
    rgb = rgb * (1.0 - 0.62 * limbal[:, :, None]) + np.array([0.07, 0.04, 0.03], dtype=np.float32)[None, None, :] * (0.62 * limbal[:, :, None])
    rgb = rgb * (1.0 - 0.78 * pupil[:, :, None]) + np.array([0.04, 0.02, 0.02], dtype=np.float32)[None, None, :] * (0.78 * pupil[:, :, None])

    # Crisp dual specular catchlights (primary crisp white upper-left + warm golden sparkle lower-right!)
    catch1 = g2(0.106, 0.0042, 0.8545, 0.0026) * (vv < 0.860)
    catch2 = g2(0.123, 0.0028, 0.8435, 0.0018) * (vv > 0.836)
    rgb = rgb * (1.0 - 0.92 * catch1[:, :, None]) + np.array([1.0, 0.99, 0.96], dtype=np.float32)[None, None, :] * (0.92 * catch1[:, :, None])
    rgb = rgb * (1.0 - 0.70 * catch2[:, :, None]) + np.array([1.0, 0.92, 0.72], dtype=np.float32)[None, None, :] * (0.70 * catch2[:, :, None])

    # Gentle crisp eyebrow sharpening (U in [0.05..0.18], V in [0.872..0.902])
    brow_m = g2(0.112, 0.062, 0.885, 0.013)
    brow_hi = rgb - gaussian_blur_rgb(rgb, 1.6)
    rgb = np.clip(rgb + brow_hi * (0.55 * brow_m[:, :, None]), 0.0, 1.0)

    # ------------------------------------------------------------------
    # 2. CLEAN HANDS DIFFUSE (L BARE SKIN + R ARMORED FINGERLESS GLOVE!)
    # ------------------------------------------------------------------
    # Left Hand skin patch: U in [0.132..0.194], V in [0.554..0.598]
    # Replace blotchy low-res pixels with clean silky porcelain skin matching Edras's face + subtle knuckle warmth!
    lhand_box = (
        np.clip(1.0 - np.maximum(0.0, np.abs(uu - 0.163) - 0.025) / 0.008, 0.0, 1.0) *
        np.clip(1.0 - np.maximum(0.0, np.abs(vv - 0.576) - 0.017) / 0.006, 0.0, 1.0)
    )
    # Subtle natural skin gradient from wrist (V=0.558) -> warm peach knuckles/fingertips (V=0.592)
    t_lh = np.clip((vv - 0.558) / 0.034, 0.0, 1.0)
    lh_col = (
        skin_warm[None, None, :] * (1.0 - 0.14 * t_lh[:, :, None]) +
        np.array([0.93, 0.72, 0.65], dtype=np.float32)[None, None, :] * (0.14 * t_lh[:, :, None])
    )
    # Keep subtle shading variation (15% smoothed original) so fingers aren't flat plastic
    lh_final = 0.85 * lh_col + 0.15 * gaussian_blur_rgb(rgb, 4.0)
    rgb = rgb * (1.0 - lhand_box[:, :, None]) + lh_final * lhand_box[:, :, None]

    # Right Hand fingerless warrior glove island: U in [0.504..0.580], V in [0.610..0.668]
    rhand_u = np.clip(1.0 - np.maximum(0.0, np.abs(uu - 0.542) - 0.032) / 0.008, 0.0, 1.0)
    rhand_v = np.clip(1.0 - np.maximum(0.0, np.abs(vv - 0.639) - 0.025) / 0.006, 0.0, 1.0)
    rhand_box = rhand_u * rhand_v

    # Glove palm (V < 0.635): sleek cool slate-silver armored leather/silk
    glove_col = np.array([0.27, 0.30, 0.36], dtype=np.float32)
    # Subtle armor seam highlight along center of dorsal hand (U~0.542)
    glove_hi = 0.12 * np.exp(-0.5 * ((uu - 0.542) / 0.018) ** 2)
    c_glove = np.clip(glove_col[None, None, :] + glove_hi[:, :, None], 0.0, 1.0)
    # Imperial crimson-gold knuckle trim cuff right at V in [0.635..0.643]!
    c_trim = np.array([0.70, 0.24, 0.22], dtype=np.float32)
    c_gold_piping = np.array([0.88, 0.72, 0.36], dtype=np.float32)
    gold_line = np.exp(-0.5 * ((vv - 0.6355) / 0.0014) ** 2)
    trim_w = np.clip(1.0 - np.abs(vv - 0.6395) / 0.0045, 0.0, 1.0)
    # Exposed bare-skin fingers (V > 0.643): exact same warm porcelain skin as Left Hand!
    skin_r_w = np.clip((vv - 0.6415) / 0.0035, 0.0, 1.0)
    t_rf = np.clip((vv - 0.643) / 0.022, 0.0, 1.0)
    c_rskin = (
        skin_warm[None, None, :] * (1.0 - 0.14 * t_rf[:, :, None]) +
        np.array([0.93, 0.72, 0.65], dtype=np.float32)[None, None, :] * (0.14 * t_rf[:, :, None])
    )
    rh_col = c_glove * (1.0 - trim_w[:, :, None]) + c_trim[None, None, :] * trim_w[:, :, None]
    rh_col = rh_col * (1.0 - 0.75 * gold_line[:, :, None]) + c_gold_piping[None, None, :] * (0.75 * gold_line[:, :, None])
    rh_col = rh_col * (1.0 - skin_r_w[:, :, None]) + c_rskin * skin_r_w[:, :, None]
    rgb = rgb * (1.0 - rhand_box[:, :, None]) + rh_col * rhand_box[:, :, None]

    diff[:, :, :3] = np.clip(rgb, 0.0, 1.0)

    # ------------------------------------------------------------------
    # 3. CRISP SCULPTED FACE & GLOVE MICRO-NORMAL RELIEF (1024px)
    # ------------------------------------------------------------------
    # Synthesize gentle tangent-space heightfield for brow/eyelid crease, nostrils, lip seam & glove cuff!
    h_detail = (
        0.55 * g2(0.112, 0.055, 0.886, 0.010)     # brow arch relief
        - 0.45 * g2(0.118, 0.044, 0.867, 0.004)   # upper eyelid crease groove
        + 0.35 * g2(0.118, 0.036, 0.828, 0.006)   # delicate lower lid contour
        + 0.50 * g2(0.000, 0.014, 0.790, 0.045)   # refined nose bridge
        + 0.65 * g2(0.000, 0.018, 0.744, 0.016)   # nose tip
        - 0.50 * g2(0.024, 0.010, 0.720, 0.006)   # nostril indentation
        - 0.30 * g2(0.000, 0.010, 0.703, 0.008)   # philtrum groove
        + 0.50 * in_upper * lip_mask              # sculpted upper lip
        - 0.75 * seam_line                        # crisp mouth parting seam
        + 0.58 * in_lower * lip_mask              # fuller lower lip cushion
        + 0.55 * gold_line * rhand_box            # crisp gold piping ridge on R-hand glove cuff!
        + 0.35 * trim_w * rhand_box               # crimson glove cuff lip step
    )
    h_detail = gaussian_blur_2d(h_detail, 1.3)
    dh_du = np.gradient(h_detail, axis=1)
    dh_dv = -np.gradient(h_detail, axis=0)  # V increases upward -> -d/dy
    # Blend micro-normal gently onto mid_norm_rgb via RNM!
    nx_m = np.clip(-dh_du * 2.8, -0.45, 0.45)
    ny_m = np.clip(-dh_dv * 2.8, -0.45, 0.45)
    nz_m = np.sqrt(np.maximum(0.50, 1.0 - nx_m * nx_m - ny_m * ny_m))

    n1x = mid_norm_rgb[:, :, 0] * 2.0 - 1.0
    n1y = mid_norm_rgb[:, :, 1] * 2.0 - 1.0
    n1z = np.maximum(0.20, mid_norm_rgb[:, :, 2] * 2.0 - 1.0)
    tx, ty, tz = n1x, n1y, n1z + 1.0
    ux, uy, uz = -nx_m, -ny_m, nz_m
    dot_tu = (tx * ux + ty * uy + tz * uz) / np.maximum(1e-5, tz)
    rx = tx * dot_tu - ux
    ry = ty * dot_tu - uy
    rz = np.maximum(0.20, tz * dot_tu - uz)
    inv = 1.0 / np.sqrt(rx * rx + ry * ry + rz * rz + 1e-8)
    norm_out = np.stack([
        np.clip(rx * inv * 0.5 + 0.5, 0.0, 1.0),
        np.clip(ry * inv * 0.5 + 0.5, 0.0, 1.0),
        np.clip(rz * inv * 0.5 + 0.5, 0.5, 1.0),
    ], axis=-1)

    # ------------------------------------------------------------------
    # 4. UPGRADE 512px MRS: GLOSSY WET EYES, SATIN LIPS, 3S SKIN & R-GLOVE!
    # ------------------------------------------------------------------
    mrs = mid_mrs_512.copy()  # R=Metallic, G=Roughness, B=Skin SSS
    H5, W5, _ = mrs.shape
    u5 = np.linspace(0.0, 1.0, W5, dtype=np.float32)[None, :]
    v5 = np.linspace(1.0, 0.0, H5, dtype=np.float32)[:, None]

    # Wet glossy eyeballs (iris + sclera: U in [0.072..0.172], V in [0.834..0.861]) -> Roughness = 0.08!
    eye5 = np.exp(-0.5 * (((u5 - 0.118) / 0.036) ** 2 + ((v5 - 0.848) / 0.011) ** 2))
    eye5 = np.clip((eye5 - 0.25) / 0.50, 0.0, 1.0)
    mrs[:, :, 0] = mrs[:, :, 0] * (1.0 - eye5)
    mrs[:, :, 1] = mrs[:, :, 1] * (1.0 - eye5) + 0.08 * eye5
    mrs[:, :, 2] = mrs[:, :, 2] * (1.0 - eye5)

    # Satin sculpted lips (U < 0.052, V in [0.656..0.694]) -> Roughness = 0.28, SSS = 0.72!
    lip5 = np.exp(-0.5 * (((u5 - 0.014) / 0.028) ** 2 + ((v5 - 0.674) / 0.012) ** 2))
    lip5 = np.clip((lip5 - 0.25) / 0.45, 0.0, 1.0)
    mrs[:, :, 1] = mrs[:, :, 1] * (1.0 - lip5) + 0.28 * lip5
    mrs[:, :, 2] = mrs[:, :, 2] * (1.0 - lip5) + 0.72 * lip5

    # L Hand bare skin (U in [0.132..0.194], V in [0.554..0.598]) -> silky 3S skin!
    lh5 = (
        np.clip(1.0 - np.maximum(0.0, np.abs(u5 - 0.163) - 0.025) / 0.008, 0.0, 1.0) *
        np.clip(1.0 - np.maximum(0.0, np.abs(v5 - 0.576) - 0.017) / 0.006, 0.0, 1.0)
    )
    mrs[:, :, 0] = mrs[:, :, 0] * (1.0 - lh5)
    mrs[:, :, 1] = mrs[:, :, 1] * (1.0 - lh5) + 0.50 * lh5
    mrs[:, :, 2] = mrs[:, :, 2] * (1.0 - lh5) + 0.88 * lh5

    # R Hand fingerless armored glove vs exposed bare fingers!
    rh5_u = np.clip(1.0 - np.maximum(0.0, np.abs(u5 - 0.542) - 0.032) / 0.008, 0.0, 1.0)
    rh5_glove = rh5_u * np.clip(1.0 - np.maximum(0.0, np.abs(v5 - 0.626) - 0.012) / 0.005, 0.0, 1.0)
    rh5_skin = rh5_u * np.clip(1.0 - np.maximum(0.0, np.abs(v5 - 0.655) - 0.011) / 0.005, 0.0, 1.0)
    # Armored glove: sleek satin-metallic (M=0.42, R=0.34, SSS=0.0)
    mrs[:, :, 0] = mrs[:, :, 0] * (1.0 - rh5_glove) + 0.42 * rh5_glove
    mrs[:, :, 1] = mrs[:, :, 1] * (1.0 - rh5_glove) + 0.34 * rh5_glove
    mrs[:, :, 2] = mrs[:, :, 2] * (1.0 - rh5_glove)
    # Exposed R fingers: silky 3S skin (M=0.0, R=0.50, SSS=0.88)
    mrs[:, :, 0] = mrs[:, :, 0] * (1.0 - rh5_skin)
    mrs[:, :, 1] = mrs[:, :, 1] * (1.0 - rh5_skin) + 0.50 * rh5_skin
    mrs[:, :, 2] = mrs[:, :, 2] * (1.0 - rh5_skin) + 0.88 * rh5_skin

    print("  Enhanced Lobby Face (porcelain skin, jewel amber eyes, natural sculpted lips) + L/R 5-finger Hands!")
    return diff, norm_out, np.clip(mrs, 0.0, 1.0)


def bake_hp_to_lp_normal(
    key: str,
    md_hp: dict,
    md_lp: dict,
    world_m_hp: dict[int, Matrix],
    world_m_lp: dict[int, Matrix],
    hp_detail_norm_path: Path,
    sculpted_fallback_mask: np.ndarray | None = None,
    size: int = 1024,
) -> np.ndarray:
    print(f"\n--- High-to-Low Geometric Normal + RNM Detail Bake ({key}: {len(md_hp['triangles'])}t -> {len(md_lp['triangles'])}t, {size}px) ---")
    detail_norm = load_png_rgba(hp_detail_norm_path, size)[:, :, :3]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 4
    scene.cycles.use_denoising = False

    v_hp = skin_verts_to_blender(md_hp, world_m_hp)
    me_hp = bpy.data.meshes.new(f"hp_{key}")
    me_hp.from_pydata(v_hp, [], [(t[0], t[2], t[1]) for t in md_hp["triangles"]])
    me_hp.polygons.foreach_set("use_smooth", [True] * len(me_hp.polygons))
    me_hp.update()
    ob_hp = bpy.data.objects.new(f"hp_{key}", me_hp)
    bpy.context.collection.objects.link(ob_hp)

    v_lp = skin_verts_to_blender(md_lp, world_m_lp)
    lp_tris = filter_unique_uv_faces(v_lp, md_lp)
    me_lp = bpy.data.meshes.new(f"lp_{key}")
    me_lp.from_pydata(v_lp, [], lp_tris)
    me_lp.polygons.foreach_set("use_smooth", [True] * len(me_lp.polygons))
    uv_lp = me_lp.uv_layers.new(name="UVMap")
    for poly in me_lp.polygons:
        for li in poly.loop_indices:
            uv_lp.data[li].uv = tuple(md_lp["uv0"][me_lp.loops[li].vertex_index])
    me_lp.update()
    ob_lp = bpy.data.objects.new(f"lp_{key}", me_lp)
    bpy.context.collection.objects.link(ob_lp)

    mat_lp = bpy.data.materials.new(f"mat_lp_{key}")
    mat_lp.use_nodes = True
    nt_lp = mat_lp.node_tree
    dst_node = nt_lp.nodes.new("ShaderNodeTexImage")
    dst_img = bpy.data.images.new(f"bake_gn_{key}", width=size, height=size, alpha=False)
    dst_img.colorspace_settings.name = "Non-Color"
    dst_node.image = dst_img
    nt_lp.nodes.active = dst_node
    ob_lp.data.materials.append(mat_lp)

    ob_hp.select_set(True)
    ob_lp.select_set(True)
    bpy.context.view_layer.objects.active = ob_lp

    bake = scene.render.bake
    bake.use_selected_to_active = True
    bake.cage_extrusion = 0.0055
    bake.max_ray_distance = 0.014
    bake.margin = 16
    bake.margin_type = "EXTEND"
    bake.normal_space = "TANGENT"
    bake.normal_r = "POS_X"
    bake.normal_g = "POS_Y"
    bake.normal_b = "POS_Z"
    bpy.ops.object.bake(type="NORMAL")

    buf = np.empty(size * size * 4, dtype=np.float32)
    dst_img.pixels.foreach_get(buf)
    geo = np.clip(buf.reshape((size, size, 4))[::-1, :, :3].copy(), 0.0, 1.0)

    gx = geo[:, :, 0] * 2.0 - 1.0
    gy = geo[:, :, 1] * 2.0 - 1.0
    gz = geo[:, :, 2] * 2.0 - 1.0

    tilt_mag = np.sqrt(gx * gx + gy * gy)
    bad_hit = np.clip(np.maximum((0.88 - gz) / 0.08, (tilt_mag - 0.34) / 0.14), 0.0, 1.0)
    if sculpted_fallback_mask is not None:
        bad_hit = np.clip(np.maximum(bad_hit, sculpted_fallback_mask), 0.0, 1.0)
    gx_sm = gaussian_blur_2d(gx, 1.8)
    gy_sm = gaussian_blur_2d(gy, 1.8)
    seam_jump = np.clip((np.hypot(gx - gx_sm, gy - gy_sm) - 0.14) / 0.10, 0.0, 1.0)
    bad_hit = gaussian_blur_2d(max_dilate_2d(np.clip(np.maximum(bad_hit, seam_jump), 0.0, 1.0), radius=2), 2.0)

    keep = np.clip(1.0 - bad_hit, 0.0, 1.0)
    n1x = gaussian_blur_2d(gx * keep, 1.0) * 0.72
    n1y = gaussian_blur_2d(gy * keep, 1.0) * 0.72
    n1z = np.sqrt(np.maximum(0.20, 1.0 - np.minimum(0.80, n1x * n1x + n1y * n1y)))

    n2x = detail_norm[:, :, 0] * 2.0 - 1.0
    n2y = detail_norm[:, :, 1] * 2.0 - 1.0
    n2z = np.maximum(0.15, detail_norm[:, :, 2] * 2.0 - 1.0)

    tx, ty, tz = n1x, n1y, n1z + 1.0
    ux, uy, uz = -n2x, -n2y, n2z
    dot_tu = (tx * ux + ty * uy + tz * uz) / np.maximum(1e-5, tz)
    rx = tx * dot_tu - ux
    ry = ty * dot_tu - uy
    rz = np.maximum(0.15, tz * dot_tu - uz)
    inv = 1.0 / np.sqrt(rx * rx + ry * ry + rz * rz + 1e-8)

    out_f32 = np.stack([
        np.clip(rx * inv * 0.5 + 0.5, 0.0, 1.0),
        np.clip(ry * inv * 0.5 + 0.5, 0.0, 1.0),
        np.clip(rz * inv * 0.5 + 0.5, 0.5, 1.0),
    ], axis=-1)
    print(f"  Baked {key} High->Low + RNM normal: clean geo coverage={keep.mean()*100:.1f}%")
    return out_f32


def bake_3d_ao_v3(md_mid: dict, md_alpha: dict, world_m: dict[int, Matrix], bake_size: int = 512) -> tuple[np.ndarray, np.ndarray]:
    print("\n--- Baking Fresh Cycles 3D AO on New 24.6k Sculpted Lobby Meshes ---")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 24
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.use_denoising = False
    scene.world = bpy.data.worlds.new("AO3_World")

    objs, imgs = {}, {}
    for key, md in [("mid", md_mid), ("alpha", md_alpha)]:
        verts = skin_verts_to_blender(md, world_m)
        bake_tris = filter_unique_uv_faces(verts, md)
        me = bpy.data.meshes.new(f"ao3_{key}")
        me.from_pydata(verts, [], bake_tris)
        me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
        uv_layer = me.uv_layers.new(name="UVMap")
        for poly in me.polygons:
            for li in poly.loop_indices:
                uv_layer.data[li].uv = tuple(md["uv0"][me.loops[li].vertex_index])
        me.update()
        obj = bpy.data.objects.new(f"ao3_{key}", me)
        bpy.context.collection.objects.link(obj)

        mat = bpy.data.materials.new(f"mat_ao3_{key}")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        out_n = nt.nodes.new("ShaderNodeOutputMaterial")
        ao_n = nt.nodes.new("ShaderNodeAmbientOcclusion")
        ao_n.samples = 16
        ao_n.inputs["Distance"].default_value = 0.36
        ao_n.only_local = False
        emi_n = nt.nodes.new("ShaderNodeEmission")
        nt.links.new(ao_n.outputs["AO"], emi_n.inputs["Color"])
        nt.links.new(emi_n.outputs["Emission"], out_n.inputs["Surface"])

        img_node = nt.nodes.new("ShaderNodeTexImage")
        b_img = bpy.data.images.new(f"bake_ao3_{key}", width=bake_size, height=bake_size, alpha=False)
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
        out_p = OUT_DIR / f"raw_cycles_ao_{key}.png"
        imgs[key].filepath_raw = str(out_p)
        imgs[key].file_format = "PNG"
        imgs[key].save()
        arr = np.empty(bake_size * bake_size * 4, dtype=np.float32)
        imgs[key].pixels.foreach_get(arr)
        ao_arrays[key] = np.clip(arr.reshape((bake_size, bake_size, 4))[::-1, :, 0].copy(), 0.0, 1.0)
        print(f"  Baked v3 3D AO ({key}): mean={ao_arrays[key].mean():.3f}, p10={np.percentile(ao_arrays[key], 10):.3f}")
    return ao_arrays["mid"], ao_arrays["alpha"]


def main():
    rig_hp = json.loads((EXTRACT / "rig.json").read_text())
    rig_lp = json.loads((MESH_LP_DIR / "rig_lobby.json").read_text())
    wm_hp = compute_idle_world_mats(rig_hp)
    wm_lp = compute_idle_world_mats(rig_lp)

    md_mid_hp = json.loads((MESH_HP_DIR / "50704_LiXinTongShuai_Mid.json").read_text())
    md_alpha_hp = json.loads((MESH_HP_DIR / "50704_LiXinTongShuai_Alpha_Mid.json").read_text())
    md_mid_lp = json.loads((MESH_LP_DIR / "50704_LiXinTongShuai_Mid.json").read_text())
    md_alpha_lp = json.loads((MESH_LP_DIR / "50704_LiXinTongShuai_Alpha_Mid.json").read_text())

    # Mask newly sculpted/transplanted parts (Face, Eyelids, 5-Finger Hands on Mid; InkWings & Tassel on Alpha)
    # so High->Low normal bake cleanly uses fresh sculpted geometry normals + RNM detail without cross-shell misses!
    def classify_mid_sculpt(bn: str, cu: float, cv: float) -> str:
        if any(k in bn for k in ("Hand", "Thumb", "Index", "Middle", "Ring", "Pinky", "Eye", "Eyelid", "Brow", "Lip", "Jaw")):
            return "sculpted"
        if bn == "Bip001 Head" and cu < 0.28 and cv > 0.56:
            return "sculpted"
        return "other"

    def classify_alpha_sculpt(bn: str, cu: float, cv: float) -> str:
        if bn in ("Bone_Weapon_07", "Bone_Weapon_08", "Bone_Weapon_03", "Bone_Weapon_04", "Bone_Weapon_05"):
            return "sculpted"
        return "other"

    zm_m = rasterize_zone_masks(md_mid_lp, rig_lp, classify_mid_sculpt, size=1024)
    zm_a = rasterize_zone_masks(md_alpha_lp, rig_lp, classify_alpha_sculpt, size=1024)
    sculpt_mask_m = zm_m.get("sculpted", np.zeros((1024, 1024), dtype=np.float32))
    sculpt_mask_a = zm_a.get("sculpted", np.zeros((1024, 1024), dtype=np.float32))

    # 1. High-Poly (43k) -> New 24.6k Lobby Tangent-Space Normal Bake
    mid_norm_f32 = bake_hp_to_lp_normal("mid", md_mid_hp, md_mid_lp, wm_hp, wm_lp, PBR2_DIR / "mid_normal.png", sculpt_mask_m, size=1024)
    alpha_norm_f32 = bake_hp_to_lp_normal("alpha", md_alpha_hp, md_alpha_lp, wm_hp, wm_lp, PBR2_DIR / "alpha_normal.png", sculpt_mask_a, size=1024)

    # 2. Enhance 1024px Lobby Face & Hand Diffuse + Sculpted Face/Glove Micro-Normal + Glossy-Eye/SSS MRS!
    mid_diff_in = load_png_rgba(TEX2_DIR / "mid_diffuse_1024.png", 1024)
    mid_mrs_in = load_png_rgba(PBR2_DIR / "mid_mrs.png", 512)[:, :, :3]
    mid_diff_enh, mid_norm_enh, mid_mrs_enh = enhance_lobby_face_and_hands(mid_diff_in, mid_norm_f32, mid_mrs_in)

    save_png_rgba(np.clip(mid_diff_enh * 255.0, 0, 255).astype(np.uint8), OUT_DIR / "mid_diffuse_1024.png")
    shutil.copy2(TEX2_DIR / "alpha_diffuse_1024.png", OUT_DIR / "alpha_diffuse_1024.png")
    save_png_rgb(np.clip(mid_norm_enh * 255.0, 0, 255).astype(np.uint8), OUT_DIR / "mid_normal.png")
    save_png_rgb(np.clip(alpha_norm_f32 * 255.0, 0, 255).astype(np.uint8), OUT_DIR / "alpha_normal.png")
    save_png_rgb(np.clip(mid_mrs_enh * 255.0, 0, 255).astype(np.uint8), OUT_DIR / "mid_mrs.png")

    # 3. Fresh 3D Cycles AO on new 24.6k sculpted meshes (with separated 5 fingers & 3D eye sockets!)
    if "--reuse-ao" in sys.argv and (OUT_DIR / "raw_cycles_ao_mid.png").exists() and (OUT_DIR / "raw_cycles_ao_alpha.png").exists():
        ao_mid = load_png_rgba(OUT_DIR / "raw_cycles_ao_mid.png", 512)[:, :, 0]
        ao_alpha = load_png_rgba(OUT_DIR / "raw_cycles_ao_alpha.png", 512)[:, :, 0]
        print("  Reused existing v3 Cycles 3D AO bakes")
    else:
        ao_mid, ao_alpha = bake_3d_ao_v3(md_mid_lp, md_alpha_lp, wm_lp, bake_size=512)

    # Keep clean luminous AO floor on Face (avoid dark blotches around sculpted 3D eyelids!)
    H5, W5 = ao_mid.shape
    u5 = np.linspace(0.0, 1.0, W5, dtype=np.float32)[None, :]
    v5 = np.linspace(1.0, 0.0, H5, dtype=np.float32)[:, None]
    face5 = ((u5 < 0.27) & (v5 > 0.58)).astype(np.float32)
    face5 = gaussian_blur_2d(face5, 3.0)

    for key, ao_512 in [("mid", ao_mid), ("alpha", ao_alpha)]:
        aoe_v2 = load_png_rgba(PBR2_DIR / f"{key}_aoe.png", 512)[:, :, :3]
        ao_sm = gaussian_blur_2d(ao_512, 2.0)
        ao_new = np.clip(np.power(np.clip(ao_sm, 0.08, 1.0), 1.15), 0.34, 1.0)
        if key == "mid":
            ao_comb = np.clip(0.65 * ao_new + 0.35 * aoe_v2[:, :, 0], 0.32, 1.0)
            # Clean radiant porcelain AO floor on face (gentle socket depth, never muddy!)
            ao_comb = ao_comb * (1.0 - face5) + np.clip(ao_comb, 0.78, 1.0) * face5
        else:
            ao_comb = np.maximum(ao_new, aoe_v2[:, :, 0] * 0.72)
        aoe_v3 = np.stack([
            np.clip(ao_comb * 255.0, 0, 255),
            np.clip(aoe_v2[:, :, 1] * 255.0, 0, 255),
            np.clip(aoe_v2[:, :, 2] * 255.0, 0, 255),
        ], axis=-1).astype(np.uint8)
        save_png_rgb(aoe_v3, OUT_DIR / f"{key}_aoe.png")

        for suf in ("emissive", "hair_mask"):
            src = PBR2_DIR / f"{key}_{suf}.png"
            if src.exists():
                shutil.copy2(src, OUT_DIR / f"{key}_{suf}.png")
        if key == "alpha":
            shutil.copy2(PBR2_DIR / "alpha_mrs.png", OUT_DIR / "alpha_mrs.png")

    print("\n=== FASE 3B LOBBY DIFFUSE + HIGH->LOW NORMAL + PBR BAKING COMPLETE ===")


if __name__ == "__main__":
    main()
