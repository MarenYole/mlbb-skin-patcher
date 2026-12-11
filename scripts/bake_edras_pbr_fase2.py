"""Fase 2 PBR Map Re-Baking on Relaxed UV_Fixed Meshes & 1024x1024 Repainted Textures.

Reads:
  - work/edras_extract/tongshuai/meshes_hd_uv2/{Mid,Alpha_Mid}.json  (relaxed UVs, 100% rig-invariant)
  - work/edras_extract/tongshuai/tex_fase2/mid_diffuse_1024.png
  - work/edras_extract/tongshuai/tex_fase2/alpha_diffuse_1024.png
  - work/edras_extract/tongshuai/tex_fase2/mid_ms_uv2_1024.png
  - work/edras_extract/tongshuai/pbr_fase2/raw_cycles_ao_{mid,alpha}.png (Cycles 3D AO on UV_Fixed)

Writes crisp Fase 2 PBR maps to work/edras_extract/tongshuai/pbr_fase2/:
  - mid_normal.png (1024x1024 linear) & alpha_normal.png (1024x1024 linear) capturing every 1024px
    armor engraving, thickened gold line, brocade swirl, sword relief, and hair strand!
  - mid_mrs.png, mid_aoe.png, mid_emissive.png, mid_ree.png, mid_spec.png (512x512 anti-aliased)
    with balanced white-cloth silk_mask (0.48 vs old 0.88) & deeper cloth AO so side/bottom robes NEVER overexpose!
  - alpha_mrs.png, alpha_aoe.png, alpha_emissive.png, alpha_hair_mask.png, alpha_ree.png, alpha_spec.png
    with phase-matched Kajiya-Kay hair strands, neutral silver-blonde Battle hair spec, balanced cloak mask,
    and ruby orb glow strictly isolated to the sword hilt gem.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import bpy
import numpy as np

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT = BASE / "work/edras_extract/tongshuai"
TEX_DIR = EXTRACT / "tex_fase2"
OUT_DIR = EXTRACT / "pbr_fase2"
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


def downsample_2x_rgb(arr_u8: np.ndarray) -> np.ndarray:
    """Box-filter 2x downsample (1024 -> 512) for silky anti-aliased 512px PBR maps."""
    a = arr_u8.astype(np.float32)
    out = 0.25 * (a[0::2, 0::2] + a[0::2, 1::2] + a[1::2, 0::2] + a[1::2, 1::2])
    return np.clip(np.round(out), 0, 255).astype(np.uint8)


def upsample_2x(arr: np.ndarray) -> np.ndarray:
    out = np.repeat(np.repeat(arr, 2, axis=0), 2, axis=1)
    return gaussian_blur_2d(out, 1.0)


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


def compute_sobel_normal(height_01: np.ndarray, strength_map: np.ndarray) -> np.ndarray:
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


def build_mid_pbr_v2(md_mid: dict, rig: dict, ao_512: np.ndarray):
    print("\n--- Re-baking Mid Fase 2 PBR Maps (1024px Normal + 512px MRS/AOE/Emissive/REE/Spec) ---")
    S = 1024
    diff_rgba = load_png_rgba(TEX_DIR / "mid_diffuse_1024.png", S)
    ms_rgba = load_png_rgba(TEX_DIR / "mid_ms_uv2_1024.png", S)
    ao_3d = upsample_2x(ao_512)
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

    zm = rasterize_zone_masks(md_mid, rig, classify_mid, size=S)
    m_face = zm.get("face", np.zeros((S, S), dtype=np.float32))
    m_skin = np.clip(m_face + zm.get("skin", 0.0), 0.0, 1.0)
    m_cloth = zm.get("cloth", np.zeros((S, S), dtype=np.float32))
    m_legs = zm.get("legs", np.zeros((S, S), dtype=np.float32))

    # Gold filigree detector (captures newly sharpened/thickened gold lines cleanly!)
    gold_hue = (
        np.clip((r - b - 0.09) / 0.16, 0.0, 1.0)
        * np.clip((g - b - 0.04) / 0.14, 0.0, 1.0)
        * np.clip((r - 0.30) / 0.24, 0.0, 1.0)
    )
    gold_mask = np.clip(np.maximum(aov_metal * np.clip((r - b) / 0.12, 0.0, 1.0), gold_hue * 0.92), 0.0, 1.0) * (1.0 - m_skin)

    # Cool silver-blue armor plates (trust aov_metal so white silk NEVER turns chrome)
    silver_armor = np.clip(aov_metal * 1.15 * (1.0 - gold_mask * 0.7), 0.0, 1.0)
    blue_armor_trim = zm.get("armor_arm", 0.0) * np.clip((b - r - 0.05) / 0.12, 0.0, 1.0) * np.clip((0.42 - aov_rough) / 0.20, 0.0, 1.0) * np.clip((luma - 0.35) / 0.30, 0.0, 1.0)
    silver_metal = np.clip(np.maximum(silver_armor, blue_armor_trim * 0.65), 0.0, 1.0) * (1.0 - gold_mask * 0.5)

    metallic = np.clip(np.maximum(gold_mask * 0.98, silver_metal * 0.90), 0.0, 1.0) * (1.0 - m_skin)
    white_silk = (aov_metal < 0.12) & (gold_mask < 0.25) & (blue_armor_trim < 0.25)
    metallic = np.where(white_silk, 0.0, metallic)
    metallic = np.where((m_cloth > 0.5) & (gold_mask < 0.28), metallic * 0.06, metallic)

    # Roughness: slightly more matte satin on white cloth (0.60..0.76) to eliminate overexposure glare!
    roughness = np.clip(aov_rough, 0.18, 0.90)
    roughness = np.where(white_silk, np.clip(0.60 + 0.16 * aov_rough, 0.60, 0.76), roughness)
    roughness = roughness * (1.0 - gold_mask) + np.clip(0.16 + 0.11 * (1.0 - luma), 0.15, 0.27) * gold_mask
    roughness = roughness * (1.0 - silver_metal * 0.85) + np.clip(0.19 + 0.12 * (1.0 - luma), 0.18, 0.31) * (silver_metal * 0.85)
    cloth_only = np.clip(m_cloth + white_silk.astype(np.float32), 0.0, 1.0) * (1.0 - gold_mask) * (1.0 - m_skin)
    roughness = roughness * (1.0 - cloth_only * 0.75) + np.clip(0.60 + 0.16 * aov_rough, 0.60, 0.76) * (cloth_only * 0.75)
    roughness = roughness * (1.0 - m_skin) + 0.76 * m_skin
    roughness = np.clip(roughness, 0.15, 0.88)

    # Face/Hands Skin SSS (feathered for MLBB 3S LUT)
    skin_sss = np.clip(gaussian_blur_2d(m_skin, 5.5) * 0.88, 0.0, 0.92)

    # Real 3D Cycles AO (UV_Fixed) + richer cloth fold cavity contrast!
    ao_sm = gaussian_blur_2d(ao_3d, 3.5)
    luma_blur = gaussian_blur_2d(luma, 10.0)
    cavity = np.clip(1.0 + (luma - luma_blur) * 1.25, 0.62, 1.05)
    ao_final = np.clip(np.power(np.clip(ao_sm, 0.08, 1.0), 1.24) * (0.78 + 0.22 * cavity), 0.30, 1.0)
    ao_final = np.where(m_face > 0.5, np.clip(ao_final * 0.50 + 0.50, 0.74, 1.0), ao_final)

    # FASE 1 FOLLOW-UP TWEAK #1: Lower silk_mask on white cloth (0.88 -> 0.48) & gentler rim on cloth (0.70 vs 0.92)
    # so side/bottom white robes NEVER blow out to flat white while keeping crisp silk folds!
    silk_mask = np.clip(
        0.48 * cloth_only + 0.88 * m_skin + 0.82 * gold_mask + 0.48 * silver_metal + 0.30 * m_legs,
        0.22, 0.94,
    )
    sanshe_mask = np.clip((0.70 * cloth_only + 0.90 * (1.0 - cloth_only)) * np.power(ao_final, 0.55), 0.28, 0.94)

    # Clean RGB Emissive: STRICT ZERO on white robes/skin; crisp subtle gold glow ONLY on gold filigree!
    gold_shine = np.clip((gold_mask - 0.36) / 0.48, 0.0, 1.0) * np.clip((luma - 0.34) / 0.40, 0.0, 1.0)
    gold_robe_line = m_cloth * np.clip((gold_mask - 0.24) / 0.38, 0.0, 1.0) * np.clip((luma - 0.30) / 0.35, 0.0, 1.0)
    emi_strength = np.clip(np.maximum(gold_shine * 0.72, gold_robe_line * 0.88), 0.0, 0.88) * (1.0 - m_skin)
    emi_rgb = np.stack([
        np.clip(emi_strength * 215.0, 0, 255),
        np.clip(emi_strength * 165.0, 0, 255),
        np.clip(emi_strength * 46.0,  0, 255),
    ], axis=-1).astype(np.uint8)

    # Crisp 1024x1024 Multi-Scale Normal Map (silky smooth on face, raised gold filigree, crisp brocade & robe folds!)
    h_fine = gaussian_blur_2d(luma, 0.85)
    h_med = gaussian_blur_2d(luma, 3.6)
    height_comb = np.clip(0.54 * h_fine + 0.46 * h_med + 0.16 * gold_mask, 0.0, 1.0)
    n_strength = 0.16 * m_skin + (1.0 - m_skin) * (0.95 + 1.05 * np.maximum(gold_mask, silver_metal) + 0.20 * cloth_only)
    normal_1024 = compute_sobel_normal(height_comb, n_strength)

    # Battle _RoughEmissiveEnv & _SpecularTex
    btl_emi = np.clip(emi_strength * 165.0, 0, 175).astype(np.uint8)
    btl_env = np.clip(metallic * 255.0, 0, 255).astype(np.uint8)
    ree_1024 = np.stack([(roughness * 255.0).astype(np.uint8), btl_emi, btl_env], axis=-1)

    diel_val = 0.12 + 0.05 * (1.0 - roughness)
    spec_r = diel_val * (1.0 - metallic) + np.clip(r * 0.55 + 0.45, 0.55, 1.0) * (0.82 + 0.18 * (1.0 - roughness)) * metallic
    spec_g = diel_val * (1.0 - metallic) + np.clip(g * 0.55 + 0.40, 0.48, 0.96) * (0.82 + 0.18 * (1.0 - roughness)) * metallic
    spec_b = diel_val * (1.0 - metallic) + np.clip(b * 0.60 + 0.35, 0.30, 0.98) * (0.82 + 0.18 * (1.0 - roughness)) * metallic
    spec_r = spec_r * (1.0 - gold_mask * 0.5) + 0.96 * (gold_mask * 0.5)
    spec_g = spec_g * (1.0 - gold_mask * 0.5) + 0.82 * (gold_mask * 0.5)
    spec_b = spec_b * (1.0 - gold_mask * 0.5) + 0.44 * (gold_mask * 0.5)
    spec_1024 = np.clip(np.stack([spec_r, spec_g, spec_b], axis=-1) * 255.0, 18, 255).astype(np.uint8)

    mrs_1024 = np.stack([(metallic * 255.0).astype(np.uint8), (roughness * 255.0).astype(np.uint8), (skin_sss * 255.0).astype(np.uint8)], axis=-1)
    aoe_1024 = np.stack([(ao_final * 255.0).astype(np.uint8), (silk_mask * 255.0).astype(np.uint8), (sanshe_mask * 255.0).astype(np.uint8)], axis=-1)

    # Save 1024px Normal (for crisp Lobby 1024px bump detail) + anti-aliased 512px PBR maps!
    save_png_rgb(normal_1024, OUT_DIR / "mid_normal.png")
    for fname, arr in [
        ("mid_mrs.png", mrs_1024),
        ("mid_aoe.png", aoe_1024),
        ("mid_emissive.png", emi_rgb),
        ("mid_ree.png", ree_1024),
        ("mid_spec.png", spec_1024),
    ]:
        save_png_rgb(downsample_2x_rgb(arr), OUT_DIR / fname)
    print(f"  Mid v2 stats: metal>0.5={((metallic>0.5).mean()*100):.1f}%, rough_mean={roughness.mean():.2f}, cloth_silk_mean={silk_mask[cloth_only>0.5].mean():.2f}, ao_mean={ao_final.mean():.2f}")


def build_alpha_pbr_v2(md_alpha: dict, rig: dict, ao_512: np.ndarray):
    print("\n--- Re-baking Alpha_Mid Fase 2 PBR Maps (1024px Normal + 512px MRS/AOE/Emissive/HairMask/REE/Spec) ---")
    S = 1024
    diff_rgba = load_png_rgba(TEX_DIR / "alpha_diffuse_1024.png", S)
    ao_3d = upsample_2x(ao_512)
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

    zm = rasterize_zone_masks(md_alpha, rig, classify_alpha, size=S)
    m_weapon = zm.get("weapon", np.zeros((S, S), dtype=np.float32))
    m_tassel = zm.get("tassel", np.zeros((S, S), dtype=np.float32))
    m_head_orn = zm.get("head_orn", np.zeros((S, S), dtype=np.float32))
    m_hair_u = zm.get("hair_flow_u", np.zeros((S, S), dtype=np.float32))
    m_hair_v = zm.get("hair_braid", np.zeros((S, S), dtype=np.float32))
    m_hair = np.clip(m_hair_u + m_hair_v, 0.0, 1.0)
    m_cloak = zm.get("cloak", np.zeros((S, S), dtype=np.float32))
    m_ink = zm.get("ink_wing", np.zeros((S, S), dtype=np.float32))

    # 1. Pure Crimson Ruby Orb (strictly isolated to the 2 crimson orb islands on sword hilt — zero warm-bronze blade bleed!)
    red_orb = (
        np.clip((r - g - 0.34) / 0.16, 0.0, 1.0)
        * np.clip((r - b - 0.34) / 0.16, 0.0, 1.0)
        * np.clip((0.26 - g) / 0.12, 0.0, 1.0)
        * np.clip((r - 0.42) / 0.20, 0.0, 1.0)
        * np.clip(m_weapon + m_tassel, 0.0, 1.0)
    )
    red_orb_glow = gaussian_blur_2d(max_dilate_2d(red_orb, radius=4), 2.6)

    # 2. Gold Sword / Phoenix Guard / Ornaments / Braid Clasp
    gold_hue = (
        np.clip((r - b - 0.10) / 0.18, 0.0, 1.0)
        * np.clip((g - b - 0.05) / 0.15, 0.0, 1.0)
        * np.clip((r - 0.32) / 0.25, 0.0, 1.0)
    )
    gold_metal = gold_hue * np.clip(m_weapon + m_head_orn + m_hair_v * 0.65, 0.0, 1.0) * (1.0 - red_orb)
    steel_metal = np.clip(m_weapon + m_head_orn * 0.7, 0.0, 1.0) * (1.0 - gold_metal) * (1.0 - red_orb) * np.clip((luma - 0.08) / 0.15, 0.0, 1.0)
    jade_ring = np.clip(m_tassel * np.clip((g + b) * 0.5 - r + 0.04, 0.0, 0.3) / 0.15, 0.0, 1.0)

    metallic = np.zeros((S, S), dtype=np.float32)
    metallic = np.maximum(metallic, gold_metal * 0.96)
    metallic = np.maximum(metallic, steel_metal * 0.84)
    metallic = np.maximum(metallic, m_ink * 0.38 * np.clip((luma - 0.20) / 0.30, 0.0, 1.0))
    metallic = np.maximum(metallic, red_orb * 0.20)
    metallic = np.maximum(metallic, jade_ring * 0.18)
    metallic = np.where((m_hair > 0.5) & (gold_metal < 0.35), 0.02, metallic)
    metallic = np.where(m_cloak > 0.5, 0.02, metallic)
    metallic = np.clip(metallic, 0.0, 0.98)

    roughness = np.full((S, S), 0.58, dtype=np.float32)
    roughness = roughness * (1.0 - m_hair) + np.clip(0.42 + 0.12 * (1.0 - luma), 0.40, 0.54) * m_hair
    roughness = roughness * (1.0 - m_cloak) + 0.62 * m_cloak
    roughness = roughness * (1.0 - m_ink) + 0.36 * m_ink
    roughness = roughness * (1.0 - steel_metal) + np.clip(0.24 + 0.10 * (1.0 - luma), 0.22, 0.34) * steel_metal
    roughness = roughness * (1.0 - gold_metal) + np.clip(0.16 + 0.10 * (1.0 - luma), 0.15, 0.26) * gold_metal
    roughness = roughness * (1.0 - jade_ring) + 0.18 * jade_ring
    roughness = roughness * (1.0 - red_orb) + 0.10 * red_orb
    roughness = np.clip(roughness, 0.10, 0.85)

    skin_sss = np.zeros((S, S), dtype=np.float32)

    ao_sm = gaussian_blur_2d(ao_3d, 3.5)
    ao_final = np.clip(np.power(np.clip(ao_sm, 0.10, 1.0), 1.15), 0.34, 1.0)
    ao_final = np.where(red_orb_glow > 0.2, 1.0, ao_final)
    ao_final = np.where(m_cloak > 0.5, np.clip(ao_final * 0.55 + 0.45, 0.65, 1.0), ao_final)

    # Balanced silk_mask (cloak lowered 0.72 -> 0.48 so white-silver back cloak never overexposes!)
    silk_mask = np.clip(0.85 * gold_metal + 1.0 * red_orb_glow + 0.48 * m_cloak + 0.65 * m_tassel + 0.45 * steel_metal, 0.0, 1.0)
    silk_mask = np.where((m_hair > 0.5) & (gold_metal < 0.35), 0.0, silk_mask)
    sanshe_mask = np.clip(0.80 * np.power(ao_final, 0.5), 0.28, 0.94)
    sanshe_mask = np.where((m_hair > 0.5) & (gold_metal < 0.35), 0.68, sanshe_mask)

    # Emissive: Ruby Red Orb + subtle gold sword ridges ONLY!
    gold_ridge = np.clip((gold_metal - 0.42) / 0.45, 0.0, 1.0) * np.clip((luma - 0.45) / 0.35, 0.0, 1.0) * m_weapon
    er = np.clip(red_orb_glow * 255.0 + gold_ridge * 175.0, 0, 255)
    eg = np.clip(red_orb_glow * 46.0  + gold_ridge * 128.0, 0, 255)
    eb = np.clip(red_orb_glow * 22.0  + gold_ridge * 34.0,  0, 255)
    emi_1024 = np.stack([er, eg, eb], axis=-1).astype(np.uint8)

    # Phase-matched UV-flow Kajiya-Kay Anisotropic Hair Shift _MaskTex (exact same wave as 1024px painted strands!)
    rng = np.random.default_rng(202602)
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    ny_f = gaussian_blur_2d(rng.normal(0.0, 1.0, (S, 1)).astype(np.float32), 0.7)[:, 0]
    nx_f = gaussian_blur_2d(rng.normal(0.0, 1.0, (1, S)).astype(np.float32), 0.7)[0, :]
    wave_y = yy + 6.0 * np.sin(xx * 0.018) + 2.5 * np.cos(xx * 0.045)
    wy_idx = np.clip(np.round(wave_y).astype(np.int32), 0, S - 1)
    strand_h = 0.45 * np.sin(wave_y * 0.85 + np.sin(xx * 0.025) * 1.6) + 0.30 * np.sin(wave_y * 1.95 - xx * 0.015) + 0.25 * ny_f[wy_idx]
    wave_x = xx + 4.5 * np.sin(yy * 0.055)
    wx_idx = np.clip(np.round(wave_x).astype(np.int32), 0, S - 1)
    strand_v = 0.45 * np.sin(wave_x * 1.05 + yy * 0.08) + 0.30 * np.sin(wave_x * 2.15 - yy * 0.06) + 0.25 * nx_f[wx_idx]
    shift_h = np.clip(64.0 + strand_h * 34.0, 18.0, 125.0)
    shift_v = np.clip(64.0 + strand_v * 34.0, 18.0, 125.0)
    shift_g = shift_h * (1.0 - m_hair_v) + shift_v * m_hair_v
    hair_r = np.clip((0.35 + 0.65 * ao_final) * (0.45 + 0.55 * luma) * 245.0, 20.0, 245.0)
    hair_mask_1024 = np.stack([hair_r.astype(np.uint8), shift_g.astype(np.uint8), np.zeros((S, S), dtype=np.uint8)], axis=-1)

    # Crisp 1024x1024 Multi-Scale Normal Map (sword carvings, individual hair strands, draped cloak pleats!)
    h_fine = gaussian_blur_2d(luma, 0.75)
    h_med = gaussian_blur_2d(luma, 3.2)
    strand_height = ((shift_g - 64.0) / 64.0) * 0.14 * m_hair
    height_comb = np.clip(0.55 * h_fine + 0.45 * h_med + strand_height, 0.0, 1.0)
    n_strength = np.clip(
        1.75 * np.maximum(gold_metal, steel_metal)
        + 1.15 * m_hair * (1.0 - gold_metal)
        + 0.85 * np.maximum(m_cloak, m_ink)
        + 0.90 * m_tassel * (1.0 - red_orb)
        + 0.20 * red_orb,
        0.20, 1.85,
    )
    normal_1024 = compute_sobel_normal(height_comb, n_strength)

    # Battle _RoughEmissiveEnv & _SpecularTex (neutral silver-blonde hair spec, zero reddish tint!)
    btl_emi = np.clip(red_orb_glow * 248.0 + gold_ridge * 125.0, 0, 250).astype(np.uint8)
    btl_env = np.clip(np.maximum(metallic, red_orb_glow * 0.92) * 255.0, 0, 255).astype(np.uint8)
    ree_1024 = np.stack([(roughness * 255.0).astype(np.uint8), btl_emi, btl_env], axis=-1)

    diel = 0.14 + 0.06 * (1.0 - roughness)
    sr = diel * (1.0 - metallic) + 0.96 * gold_metal + 0.78 * steel_metal + 0.40 * m_hair * (1.0 - metallic) + 1.00 * red_orb
    sg = diel * (1.0 - metallic) + 0.82 * gold_metal + 0.84 * steel_metal + 0.41 * m_hair * (1.0 - metallic) + 0.48 * red_orb
    sb = diel * (1.0 - metallic) + 0.44 * gold_metal + 0.92 * steel_metal + 0.43 * m_hair * (1.0 - metallic) + 0.42 * red_orb
    spec_1024 = np.clip(np.stack([sr, sg, sb], axis=-1) * 255.0, 18, 255).astype(np.uint8)

    mrs_1024 = np.stack([(metallic * 255.0).astype(np.uint8), (roughness * 255.0).astype(np.uint8), (skin_sss * 255.0).astype(np.uint8)], axis=-1)
    aoe_1024 = np.stack([(ao_final * 255.0).astype(np.uint8), (silk_mask * 255.0).astype(np.uint8), (sanshe_mask * 255.0).astype(np.uint8)], axis=-1)

    save_png_rgb(normal_1024, OUT_DIR / "alpha_normal.png")
    for fname, arr in [
        ("alpha_mrs.png", mrs_1024),
        ("alpha_aoe.png", aoe_1024),
        ("alpha_emissive.png", emi_1024),
        ("alpha_hair_mask.png", hair_mask_1024),
        ("alpha_ree.png", ree_1024),
        ("alpha_spec.png", spec_1024),
    ]:
        save_png_rgb(downsample_2x_rgb(arr), OUT_DIR / fname)
    print(f"  Alpha_Mid v2 stats: metal>0.5={((metallic>0.5).mean()*100):.1f}%, red_orb={((red_orb>0.2).mean()*100):.2f}%, rough_mean={roughness.mean():.2f}, ao_mean={ao_final.mean():.2f}")


def main():
    print("=== FASE 2: RE-BAKING PBR MAPS ON UV_FIXED & 1024px REPAINTED TEXTURES ===")
    rig = json.loads((EXTRACT / "rig.json").read_text())
    md_mid = json.loads((EXTRACT / "meshes_hd_uv2/50704_LiXinTongShuai_Mid.json").read_text())
    md_alpha = json.loads((EXTRACT / "meshes_hd_uv2/50704_LiXinTongShuai_Alpha_Mid.json").read_text())

    ao_mid = load_png_rgba(OUT_DIR / "raw_cycles_ao_mid.png", 512)[:, :, 0]
    ao_alpha = load_png_rgba(OUT_DIR / "raw_cycles_ao_alpha.png", 512)[:, :, 0]
    build_mid_pbr_v2(md_mid, rig, ao_mid)
    build_alpha_pbr_v2(md_alpha, rig, ao_alpha)
    print("=== FASE 2 PBR RE-BAKING COMPLETE ===")


if __name__ == "__main__":
    main()
