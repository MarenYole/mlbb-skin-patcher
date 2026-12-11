"""Build AAA HD Single-Form Edras Light (TongShuai Golden Phoenix) Lobby Showcase (`hero_zeo_skin_high_add.unity3d`).

Donor: extracted_heroes/zeo_base/Art/android/h/hero_zeo_skin_high_add.unity3d (Unity 2019.4.33f1)
Upgrades (v3.6.0-f3b — Hero Viewer AAA Overhaul):
  1. Official Moonton AAA 5-Finger Hands (transplanted from donor zeo_base, 462v/902t/15 finger bones per hand):
       - Completely separated, anatomically sculpted fingers (Thumb, Index, Middle, Ring, Pinky) with
         watertight Forearm wrist bridges, preserved L-hand gold bracer & R-hand fingerless warrior glove.
       - Driven smoothly across 30 articulated finger bones in both `city_idle` and `city_action`.
  2. High-Detail 3D Sculpted Face + Conformal 3D Upper Eyelid Hoods + 13-Bone Lifelike Facial Animation:
       - Enhanced 1024px porcelain portrait diffuse, jewel-like golden-amber eyes, sculpted natural lips,
         glossy wet eye roughness (0.08), satin lips (0.28), genuine 3S skin SSS, & micro-normal relief.
       - 13 facial bones (Eye_L/R, Eyelid_Up_L/R, Eyelid_Low_L/R, Brow_In/Out_L/R, Lip_L/R, Jaw) animating
         natural blinks, subtle eye-gaze micro-saccades, breathing brows, and serene heroic expressions.
  3. Real-Time MLBB `DynamicBonesV2_New` Physics Reacting to Player Swipe/Drag (14 Tuned Chains):
       - 4 Hair chains + Back Cloak + 6 Robe Skirt panels + 2 Sleeve Streamers + Sword Golden Tassel!
       - Ultra-low `m_Inert` (0.01..0.03) + progressive root->tip `m_ElasticityDistrib` & `m_DampingDistrib`
         so hair, cloak, sleeves, robes, and tassel dynamically trail, billow, and settle smoothly whenever
         the player swipes/rotates Edras in the Hero Viewer!
       - Safely disabled via `FloatCurve` during `city_action`'s 108m cliff jump (0.0..5.40s) and enabled
         immediately upon landing on the pedestal (5.45s+) and throughout `city_idle`.
  4. Fluid Traveling-Wave Wind Cascade + 100% Seamless Cyclic `city_idle` Breathing Loop (4.800s):
       - Fixes donor `Dummy001` 4.033s duration mismatch that previously caused a 1.43s dead freeze!
       - Every curve in `city_idle` aligns strictly to `4.800s` (2 exact 2.400s organic breathing cycles)
         with periodic C1 loop closure (0.0000 seam delta, 0.0000 velocity jump) + multi-joint chest/clavicle/arm
         breathing + phase-cascaded traveling silk breeze waves on all 14 hair/cloak/robe/tassel chains!
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import shutil
import sys
from pathlib import Path

import UnityPy
from UnityPy.enums import TextureFormat
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_ling_edras_battle import (
    PBR_FASE1_DIR,
    PBR_FASE2_DIR,
    TEX_FASE2_DIR,
    build_unity2019_mesh_tt,
    build_unity2019_texture_tt,
    partition_alpha_mid_triangles,
    resample_edras_clip,
    synthesize_normal_map,
    upscale_hd_texture,
)

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT_DIR = BASE / "work/edras_extract"
LOBBY_MESH_DIR = EXTRACT_DIR / "tongshuai/meshes_lobby_v3"
PBR_FASE3_LOBBY_DIR = EXTRACT_DIR / "tongshuai/pbr_fase3_lobby"
DONOR_HIGH = BASE / "extracted_heroes/zeo_base/Art/android/h/hero_zeo_skin_high_add.unity3d"
DONOR_SHADOW = BASE / "extracted_heroes/zeo_base/Art/android/h/hero_zeo_skin_shadow_high_add.unity3d"
OUT_H_DIR = BASE / "skins/LingEdras/Art/android/h"


# ==============================================================================
# QUATERNION & CURVE MATH HELPERS
# ==============================================================================

def _qmul(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [
        aw*bx + ax*bw + ay*bz - az*by,
        aw*by - ax*bz + ay*bw + az*bx,
        aw*bz + ax*by - ay*bx + az*bw,
        aw*bw - ax*bx - ay*by - az*bz,
    ]


def _qconj(q: list[float]) -> list[float]:
    return [-q[0], -q[1], -q[2], q[3]]


def _qnorm(q: list[float]) -> list[float]:
    ln = math.sqrt(q[0]*q[0] + q[1]*q[1] + q[2]*q[2] + q[3]*q[3])
    return [x / ln for x in q] if ln > 1e-6 else [0.0, 0.0, 0.0, 1.0]


def _qaxis(ax: float, ay: float, az: float, deg: float) -> list[float]:
    ln = math.sqrt(ax*ax + ay*ay + az*az)
    if ln < 1e-8 or abs(deg) < 1e-6:
        return [0.0, 0.0, 0.0, 1.0]
    rad = math.radians(deg) * 0.5
    s = math.sin(rad) / ln
    return [ax * s, ay * s, az * s, math.cos(rad)]


def _qslerp(q0: list[float], q1: list[float], t: float) -> list[float]:
    d = q0[0]*q1[0] + q0[1]*q1[1] + q0[2]*q1[2] + q0[3]*q1[3]
    if d < 0.0:
        q1 = [-x for x in q1]
        d = -d
    if d > 0.9995:
        return _qnorm([q0[i] + (q1[i] - q0[i]) * t for i in range(4)])
    th0 = math.acos(min(1.0, max(-1.0, d)))
    s0 = math.sin((1.0 - t) * th0) / math.sin(th0)
    s1 = math.sin(t * th0) / math.sin(th0)
    return _qnorm([q0[i] * s0 + q1[i] * s1 for i in range(4)])


def _smoothstep(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)


def _compute_catmull_slopes(times: list[float], vals: list[list[float]], cyclic: bool = False) -> list[list[float]]:
    n = len(times)
    dim = len(vals[0])
    if n <= 1:
        return [[0.0] * dim for _ in range(n)]
    slopes: list[list[float]] = []
    for i in range(n):
        if i == 0:
            if cyclic and n >= 3:
                dt = (times[1] - times[0]) + (times[-1] - times[-2])
                s = [(vals[1][k] - vals[-2][k]) / max(1e-4, dt) for k in range(dim)]
            else:
                dt = max(1e-4, times[1] - times[0])
                s = [(vals[1][k] - vals[0][k]) / dt for k in range(dim)]
        elif i == n - 1:
            if cyclic and n >= 3:
                dt = (times[1] - times[0]) + (times[-1] - times[-2])
                s = [(vals[1][k] - vals[-2][k]) / max(1e-4, dt) for k in range(dim)]
            else:
                dt = max(1e-4, times[-1] - times[-2])
                s = [(vals[-1][k] - vals[-2][k]) / dt for k in range(dim)]
        else:
            dt = max(1e-4, times[i + 1] - times[i - 1])
            s = [(vals[i + 1][k] - vals[i - 1][k]) / dt for k in range(dim)]
        slopes.append(s)
    return slopes


def make_kf_vec3(t: float, v: list[float], s_in: list[float], s_out: list[float]) -> dict:
    w0 = {"x": 0.33333334, "y": 0.33333334, "z": 0.33333334}
    return {
        "time": float(t),
        "value": {"x": float(v[0]), "y": float(v[1]), "z": float(v[2])},
        "inSlope": {"x": float(s_in[0]), "y": float(s_in[1]), "z": float(s_in[2])},
        "outSlope": {"x": float(s_out[0]), "y": float(s_out[1]), "z": float(s_out[2])},
        "weightedMode": 0, "inWeight": w0, "outWeight": w0,
    }


def make_kf_quat(t: float, v: list[float], s_in: list[float], s_out: list[float]) -> dict:
    w0 = {"x": 0.33333334, "y": 0.33333334, "z": 0.33333334, "w": 0.33333334}
    return {
        "time": float(t),
        "value": {"x": float(v[0]), "y": float(v[1]), "z": float(v[2]), "w": float(v[3])},
        "inSlope": {"x": float(s_in[0]), "y": float(s_in[1]), "z": float(s_in[2]), "w": float(s_in[3])},
        "outSlope": {"x": float(s_out[0]), "y": float(s_out[1]), "z": float(s_out[2]), "w": float(s_out[3])},
        "weightedMode": 0, "inWeight": w0, "outWeight": w0,
    }


def make_distrib_curve(v0: float, v1: float) -> dict:
    """Create a clean 2-keyframe smooth DynamicBone distribution AnimationCurve (t=0 -> v0, t=1 -> v1)."""
    sl = float(v1 - v0)
    return {
        "m_Curve": [
            {
                "time": 0.0, "value": float(v0),
                "inSlope": sl, "outSlope": sl,
                "weightedMode": 0, "inWeight": 0.0, "outWeight": 0.33333334,
            },
            {
                "time": 1.0, "value": float(v1),
                "inSlope": sl, "outSlope": sl,
                "weightedMode": 0, "inWeight": 0.33333334, "outWeight": 0.0,
            },
        ],
        "m_PreInfinity": 2,
        "m_PostInfinity": 2,
        "m_RotationOrder": 4,
    }


def make_db_enable_float_curve(path: str, script_pptr: dict, keyframes: list[tuple[float, float]]) -> dict:
    """Create a genuine Unity 2019.4 Legacy FloatCurve toggling `DynamicBonesV2_New.m_Enabled` (stepped constant!)."""
    inf = float("inf")
    return {
        "curve": {
            "m_Curve": [
                {
                    "time": float(t),
                    "value": float(v),
                    "inSlope": inf,
                    "outSlope": inf,
                    "weightedMode": 0,
                    "inWeight": 0.0,
                    "outWeight": 0.0,
                }
                for t, v in keyframes
            ],
            "m_PreInfinity": 2,
            "m_PostInfinity": 2,
            "m_RotationOrder": 4,
        },
        "attribute": "m_Enabled",
        "path": path,
        "classID": 114,
        "script": copy.deepcopy(script_pptr),
    }


def rescale_legacy_curves_duration(curves: list[dict], new_dur: float, is_quat: bool = False) -> list[dict]:
    """Proportionally rescale donor camera/Dummy001 curve timestamps from [0..old_dur] -> [0..new_dur]
    so EVERY curve in `city_idle` ends at the EXACT same duration (eliminating the 1.43s freeze bug!)."""
    out = []
    for entry in curves:
        e = copy.deepcopy(entry)
        kfs = e["curve"]["m_Curve"]
        if len(kfs) >= 2:
            old_dur = max(1e-4, float(kfs[-1]["time"]))
            ratio = new_dur / old_dur
            inv_ratio = 1.0 / ratio
            for k in kfs:
                k["time"] = float(k["time"]) * ratio
                for f in ("inSlope", "outSlope"):
                    if isinstance(k[f], dict):
                        for ax in k[f]:
                            k[f][ax] = float(k[f][ax]) * inv_ratio
                    else:
                        if math.isfinite(float(k[f])):
                            k[f] = float(k[f]) * inv_ratio
            kfs[0]["time"] = 0.0
            kfs[-1]["time"] = float(new_dur)
            # Enforce exact loop closure on Dummy001
            kfs[-1]["value"] = copy.deepcopy(kfs[0]["value"])
            if is_quat and isinstance(kfs[0]["inSlope"], dict):
                kfs[-1]["inSlope"] = copy.deepcopy(kfs[0]["outSlope"])
        out.append(e)
    return out


def make_smooth_cyclic_idle_frames(
    clip_idle: dict,
    prefix: str,
    total_dur: float,
    fps: float,
    cycles: int = 2,
) -> tuple[list[tuple[str, int, int]], list[list[float]]]:
    """Sample `Idle.json` into `cycles` exact C1-continuous periodic cycles spanning `[0 .. total_dur]`!
    Distributes any tiny source frame[0] vs frame[-1] mismatch smoothly via raised-cosine correction
    so there is ZERO position/rotation snap AND ZERO velocity jerk at every cycle wrap!
    """
    n_total = int(round(total_dur * fps)) + 1
    single_dur = total_dur / cycles
    b_one, f_one = resample_edras_clip(clip_idle, prefix, single_dur, fps)
    n1 = len(f_one)

    # Periodic loop-closure on the single cycle: smoothly distribute seam delta across [0..1]
    col = 0
    for _, attr, tid in b_one:
        dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
        if tid == 4 and n1 >= 4:
            if attr == 2:
                # Align hemisphere continuously along cycle
                for fi in range(1, n1):
                    if sum(a * b for a, b in zip(f_one[fi - 1][col:col+4], f_one[fi][col:col+4])) < 0.0:
                        f_one[fi][col:col+4] = [-x for x in f_one[fi][col:col+4]]
                q0 = f_one[0][col:col+4]
                ql = f_one[-1][col:col+4]
                if sum(a * b for a, b in zip(q0, ql)) < 0.0:
                    ql = [-x for x in ql]
                # Delta needed at end: q_corr = inv(ql) * q0 -> apply slerp(I, q_corr, w(u))!
                dq_seam = _qmul(_qconj(ql), q0)
                for fi in range(n1):
                    u = fi / (n1 - 1)
                    # Smooth ramp 0 at start -> 1 at end with zero derivative at both ends!
                    w = 0.5 - 0.5 * math.cos(math.pi * u)
                    dq_u = _qslerp([0.0, 0.0, 0.0, 1.0], dq_seam, w)
                    f_one[fi][col:col+4] = _qnorm(_qmul(f_one[fi][col:col+4], dq_u))
                f_one[-1][col:col+4] = list(f_one[0][col:col+4])
            elif attr in (1, 3):
                p0 = f_one[0][col:col+3]
                pl = f_one[-1][col:col+3]
                dp = [p0[k] - pl[k] for k in range(3)]
                for fi in range(n1):
                    u = fi / (n1 - 1)
                    w = 0.5 - 0.5 * math.cos(math.pi * u)
                    for k in range(3):
                        f_one[fi][col + k] += dp[k] * w
                f_one[-1][col:col+3] = list(f_one[0][col:col+3])
        col += dim

    # Resample smoothly across `cycles` exact wraps onto `n_total` frames (0 .. n_total-1)!
    out_frames: list[list[float]] = []
    for fi in range(n_total):
        u_glob = fi / (n_total - 1) if n_total > 1 else 0.0
        u_cyc = (u_glob * cycles) % 1.0
        if fi == n_total - 1:
            out_frames.append(list(f_one[0]))
            continue
        pos = u_cyc * (n1 - 1)
        i0 = int(math.floor(pos))
        i1 = min(n1 - 1, i0 + 1)
        a = pos - i0
        row = []
        col = 0
        for _, attr, tid in b_one:
            dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
            if tid == 4 and attr == 2:
                row.extend(_qslerp(f_one[i0][col:col+4], f_one[i1][col:col+4], a))
            else:
                row.extend([f_one[i0][col+k] + (f_one[i1][col+k] - f_one[i0][col+k]) * a for k in range(dim)])
            col += dim
        out_frames.append(row)

    return b_one, out_frames


def dense_to_legacy_curves(
    bindings: list[tuple[str, int, int]],
    frames: list[list[float]],
    fps: float = 30.0,
    t_offset: float = 0.0,
    cyclic: bool = False,
) -> tuple[list[dict], list[dict], list[dict]]:
    pos_curves, rot_curves, scl_curves = [], [], []
    n_frames = len(frames)
    if n_frames == 0:
        return pos_curves, rot_curves, scl_curves

    times = [t_offset + fi / fps for fi in range(n_frames)]

    col = 0
    for rp, attr, tid in bindings:
        dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
        if tid != 4:
            col += dim
            continue

        seq = [list(frames[fi][col:col + dim]) for fi in range(n_frames)]
        if attr == 3:
            if all(abs(v[0] - 1.0) < 1e-4 and abs(v[1] - 1.0) < 1e-4 and abs(v[2] - 1.0) < 1e-4 for v in seq):
                col += dim
                continue

        is_static = all(
            abs(seq[fi][k] - seq[0][k]) < 1e-4
            for fi in range(1, n_frames)
            for k in range(dim)
        )
        if is_static and n_frames > 2:
            t_use = [times[0], times[-1]]
            v_use = [seq[0], seq[-1]]
            s_use = [[0.0] * dim, [0.0] * dim]
        else:
            if attr == 2:
                for fi in range(1, n_frames):
                    if sum(a * b for a, b in zip(seq[fi - 1], seq[fi])) < 0.0:
                        seq[fi] = [-x for x in seq[fi]]
                if cyclic and n_frames >= 2:
                    seq[-1] = list(seq[0])
            elif cyclic and n_frames >= 2:
                seq[-1] = list(seq[0])
            t_use = times
            v_use = seq
            s_use = _compute_catmull_slopes(t_use, v_use, cyclic=cyclic)

        kfs = []
        for t, v, s in zip(t_use, v_use, s_use):
            if attr == 1 or attr == 3:
                kfs.append(make_kf_vec3(t, v, s, s))
            elif attr == 2:
                kfs.append(make_kf_quat(t, v, s, s))

        entry = {
            "curve": {
                "m_Curve": kfs,
                "m_PreInfinity": 2,
                "m_PostInfinity": 2,
                "m_RotationOrder": 4,
            },
            "path": rp,
        }
        if attr == 1:
            pos_curves.append(entry)
        elif attr == 2:
            rot_curves.append(entry)
        elif attr == 3:
            scl_curves.append(entry)
        col += dim

    return pos_curves, rot_curves, scl_curves


def make_scale_toggle_curve(path: str, keyframes: list[tuple[float, float]]) -> dict:
    z = [0.0, 0.0, 0.0]
    return {
        "curve": {
            "m_Curve": [make_kf_vec3(t, [sc, sc, sc], z, z) for t, sc in keyframes],
            "m_PreInfinity": 2,
            "m_PostInfinity": 2,
            "m_RotationOrder": 4,
        },
        "path": path,
    }


def concat_blended_segments(
    segments: list[tuple[list[tuple[str, int, int]], list[list[float]]]],
    blend_frames: int = 5,
) -> tuple[list[tuple[str, int, int]], list[list[float]]]:
    ref_seg = max(segments, key=lambda s: len(s[0]))
    ref_bindings = ref_seg[0]
    default_pose = ref_seg[1][0]
    out_frames: list[list[float]] = []

    def align_frames(b_src, f_src, fallback_row):
        col_map = {}
        off = 0
        for key in b_src:
            dim = 4 if key[1] == 2 else 3
            col_map[key] = (off, dim)
            off += dim
        aligned = []
        for row in f_src:
            new_r = []
            r_off = 0
            for key in ref_bindings:
                dim = 4 if key[1] == 2 else 3
                if key in col_map:
                    bo, _ = col_map[key]
                    new_r.extend(row[bo:bo + dim])
                else:
                    new_r.extend(fallback_row[r_off:r_off + dim])
                r_off += dim
            aligned.append(new_r)
        return aligned

    for seg_idx, (b_seg, f_seg) in enumerate(segments):
        if seg_idx == 0:
            out_frames.extend(align_frames(b_seg, f_seg, default_pose))
            continue
        aligned = align_frames(b_seg, f_seg, out_frames[-1])
        ov = min(blend_frames, len(out_frames), len(aligned))
        for k in range(ov):
            w = (k + 1) / (ov + 1)
            ra = out_frames[-ov + k]
            rb = aligned[k]
            blended = []
            col = 0
            for _, attr, _ in ref_bindings:
                if attr == 2:
                    blended.extend(_qslerp(ra[col:col + 4], rb[col:col + 4], w))
                    col += 4
                else:
                    blended.extend([ra[col + i] + (rb[col + i] - ra[col + i]) * w for i in range(3)])
                    col += 3
            out_frames[-ov + k] = blended
        out_frames.extend(aligned[ov:])

    return ref_bindings, out_frames


# ==============================================================================
# PROCEDURAL LAYER GENERATORS: FLUID WIND WAVES, 5-FINGER ARTICULATION, FACIAL ANIM
# ==============================================================================

# 14 Real-Time DynamicBonesV2_New chains tuned for silky swipe/drag responsiveness + zero leg clipping!
# (root_bone, damping, elasticity, stiffness, inert, end_length, grav_y, damp_tip_mul, elas_root_mul)
EDRAS_DYNAMIC_BONES = [
    # HAIR (4 chains: silky light responsiveness to player swipe/rotation!)
    ("Bone_Hair_16",   0.13, 0.030, 0.08, 0.02, 0.36, -0.011, 1.85, 3.2),
    ("Bone_Hair_05",   0.14, 0.038, 0.11, 0.02, 0.24, -0.010, 1.65, 2.8),
    ("Bone_Hair_08",   0.13, 0.028, 0.08, 0.02, 0.34, -0.011, 1.85, 3.0),
    ("Bone_Hair_13",   0.13, 0.028, 0.08, 0.02, 0.36, -0.011, 1.85, 3.2),
    # BACK CLOAK (majestic royal silk sweep!)
    ("Bone_Cloak_02",  0.14, 0.026, 0.10, 0.02, 0.42, -0.014, 1.90, 3.5),
    # 6 ROBE / SKIRT PANELS (silky swinging hems + gentle hip stiffness against leg clipping!)
    ("Bone_Cloth_02",  0.16, 0.040, 0.14, 0.03, 0.30, -0.013, 1.90, 3.8),
    ("Bone_Cloth_06",  0.16, 0.042, 0.15, 0.03, 0.28, -0.013, 1.90, 3.8),
    ("Bone_Cloth_09",  0.15, 0.040, 0.14, 0.02, 0.28, -0.013, 1.90, 3.6),
    ("Bone_Cloth_12",  0.15, 0.036, 0.13, 0.02, 0.32, -0.014, 1.90, 3.6),
    ("Bone_Cloth_16",  0.15, 0.036, 0.13, 0.02, 0.32, -0.014, 1.90, 3.6),
    ("Bone_Cloth_20",  0.15, 0.038, 0.13, 0.02, 0.30, -0.013, 1.90, 3.6),
    # LEFT SLEEVE SILK STREAMERS (ultra-light fluttering ribbons!)
    ("Bone_Cloth_24",  0.11, 0.026, 0.08, 0.01, 0.32, -0.010, 1.75, 2.8),
    ("Bone_Cloth_27",  0.11, 0.026, 0.08, 0.01, 0.32, -0.010, 1.75, 2.8),
    # SWORD GOLDEN TASSEL (delicate swinging pendant!)
    ("Bone_Weapon_04", 0.10, 0.032, 0.07, 0.01, 0.26, -0.018, 1.60, 2.4),
]

# Phase-cascaded traveling silk wind wave chains for `city_idle`
# (chain_bone_names, base_amp_deg, tip_amp_deg, phase_offset_cycles, side_ratio)
TRAVELING_WIND_CHAINS = [
    (["Bone_Hair_01", "Bone_Hair_16", "Bone_Hair_02", "Bone_Hair_03", "Bone_Hair_04"], 1.4, 7.5, 0.00, 0.55),
    (["Bone_Hair_05", "Bone_Hair_06"],                                                 2.2, 6.2, 0.18, 0.50),
    (["Bone_Hair_07", "Bone_Hair_08", "Bone_Hair_09"],                                 2.0, 8.0, 0.32, 0.60),
    (["Bone_Hair_10", "Bone_Hair_13", "Bone_Hair_14", "Bone_Hair_11", "Bone_Hair_15", "Bone_Hair_12"], 1.5, 8.2, 0.58, 0.55),
    (["Bone_Cloak_01", "Bone_Cloak_02", "Bone_Cloak_03", "Bone_Cloak_04", "Bone_Cloak_05"], 1.4, 8.5, 0.10, 0.45),
    (["Bone_Cloth_01", "Bone_Cloth_02", "Bone_Cloth_03", "Bone_Cloth_04"],             1.2, 5.8, 0.05, 0.40),
    (["Bone_Cloth_05", "Bone_Cloth_06", "Bone_Cloth_07"],                              1.2, 5.2, 0.22, 0.40),
    (["Bone_Cloth_08", "Bone_Cloth_09", "Bone_Cloth_10"],                              1.3, 5.6, 0.40, 0.42),
    (["Bone_Cloth_11", "Bone_Cloth_12", "Bone_Cloth_13", "Bone_Cloth_14"],             1.3, 6.4, 0.55, 0.45),
    (["Bone_Cloth_15", "Bone_Cloth_16", "Bone_Cloth_17", "Bone_Cloth_18"],             1.3, 6.4, 0.72, 0.45),
    (["Bone_Cloth_19", "Bone_Cloth_20", "Bone_Cloth_21", "Bone_Cloth_22"],             1.3, 5.8, 0.85, 0.42),
    (["Bone_Cloth_23", "Bone_Cloth_24", "Bone_Cloth_25"],                              2.4, 9.5, 0.28, 0.60),
    (["Bone_Cloth_26", "Bone_Cloth_27", "Bone_Cloth_28"],                              2.6, 10.2, 0.64, 0.60),
    (["Bone_Weapon_03", "Bone_Weapon_04", "Bone_Weapon_05", "Bone_Weapon_06"],         2.0, 8.5, 0.46, 0.55),
]


def build_facial_and_finger_curves(
    rig: dict,
    prefix: str,
    n_frames: int,
    fps: float,
    mode: str,
    base_bindings: list[tuple[str, int, int]] | None = None,
    base_frames: list[list[float]] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Build smooth 30fps Legacy position & rotation curves for all 13 facial bones + all 30 5-finger bones!
    - `mode == "idle"`  : 100% cyclic 4.80s calm noble breathing poise + natural blink + subtle eye glance +
                          breathing brows/lips/jaw + staggered gentle finger breathing curl.
    - `mode == "action"`: Dramatic heroic focus during sky descent + landing blink + confident half-smile
                          during flourish + live 5-finger grip synced to AoV's Finger1/Finger11 motion ->
                          converges smoothly to exact `idle` frame 0 at the end!
    """
    nodes = rig["nodes"]
    by_name = {d["name"]: d for d in nodes.values()}
    times = [fi / fps for fi in range(n_frames)]
    dur = times[-1] if n_frames > 1 else 1.0
    cyclic = (mode == "idle")

    pos_curves: list[dict] = []
    rot_curves: list[dict] = []

    def add_rot_track(bname: str, q_seq: list[list[float]]):
        nd = by_name[bname]
        rp = f"{prefix}/{nd['rel_path']}"
        seq = [_qnorm(q) for q in q_seq]
        for fi in range(1, len(seq)):
            if sum(a * b for a, b in zip(seq[fi - 1], seq[fi])) < 0.0:
                seq[fi] = [-x for x in seq[fi]]
        if cyclic and len(seq) >= 2:
            seq[-1] = list(seq[0])
        slopes = _compute_catmull_slopes(times, seq, cyclic=cyclic)
        rot_curves.append({
            "curve": {
                "m_Curve": [make_kf_quat(t, v, s, s) for t, v, s in zip(times, seq, slopes)],
                "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4,
            },
            "path": rp,
        })

    def add_pos_track(bname: str, p_seq: list[list[float]]):
        nd = by_name[bname]
        rp = f"{prefix}/{nd['rel_path']}"
        seq = [list(p) for p in p_seq]
        if cyclic and len(seq) >= 2:
            seq[-1] = list(seq[0])
        slopes = _compute_catmull_slopes(times, seq, cyclic=cyclic)
        pos_curves.append({
            "curve": {
                "m_Curve": [make_kf_vec3(t, v, s, s) for t, v, s in zip(times, seq, slopes)],
                "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4,
            },
            "path": rp,
        })

    def blink_pulse(t_sec: float, t_start: float, t_close: float = 0.08, t_hold: float = 0.035, t_open: float = 0.155) -> float:
        """Asymmetric biological blink curve [0..1]: fast close -> brief gentle hold -> smooth natural open!"""
        dt = t_sec - t_start
        if dt <= 0.0 or dt >= (t_close + t_hold + t_open):
            return 0.0
        if dt < t_close:
            return _smoothstep(dt / t_close)
        if dt < t_close + t_hold:
            return 1.0
        return 1.0 - _smoothstep((dt - t_close - t_hold) / t_open)

    # ------------------------------------------------------------------
    # 1. 13 FACIAL BONES ANIMATION
    # ------------------------------------------------------------------
    eye_r_q, eye_l_q = [], []
    lid_ur_q, lid_ul_q = [], []
    lid_lr_q, lid_ll_q = [], []
    brow_ir_p, brow_il_p = [], []
    brow_or_p, brow_ol_p = [], []
    lip_r_p, lip_l_p = [], []
    jaw_q = []

    q_rest_eye_r = by_name["Bone_Eye_R"]["rot"]
    q_rest_eye_l = by_name["Bone_Eye_L"]["rot"]
    q_rest_lid_ur = by_name["Bone_Eyelid_Up_R"]["rot"]
    q_rest_lid_ul = by_name["Bone_Eyelid_Up_L"]["rot"]
    q_rest_lid_lr = by_name["Bone_Eyelid_Low_R"]["rot"]
    q_rest_lid_ll = by_name["Bone_Eyelid_Low_L"]["rot"]
    p_rest_bir = by_name["Bone_Brow_In_R"]["pos"]
    p_rest_bil = by_name["Bone_Brow_In_L"]["pos"]
    p_rest_bor = by_name["Bone_Brow_Out_R"]["pos"]
    p_rest_bol = by_name["Bone_Brow_Out_L"]["pos"]
    p_rest_lipr = by_name["Bone_Lip_R"]["pos"]
    p_rest_lipl = by_name["Bone_Lip_L"]["pos"]
    q_rest_jaw = by_name["Bone_Jaw"]["rot"]

    for fi in range(n_frames):
        t = times[fi]
        u = fi / (n_frames - 1) if n_frames > 1 else 0.0
        breath2 = math.sin(2.0 * math.pi * 2.0 * u)  # 2 smooth breath cycles over 4.8s!

        if mode == "idle":
            # Crisp natural blink at t=1.95s (exact human cadence ~12.5/min)
            bl = blink_pulse(t, 1.95, t_close=0.075, t_hold=0.035, t_open=0.155)
            # Subtle alive eye-gaze micro-saccade: slight glance right/up at t=0.95..2.05s,
            # returning to direct regal player gaze right across the blink!
            if 0.85 <= t < 1.15:
                gaze_w = _smoothstep((t - 0.85) / 0.30)
            elif 1.15 <= t < 1.98:
                gaze_w = 1.0
            elif 1.98 <= t < 2.22:
                gaze_w = 1.0 - _smoothstep((t - 1.98) / 0.24)
            else:
                gaze_w = 0.0
            # Gentle warm noble half-smile & subtle eye-warmth swell at t=3.1..4.3s!
            smile_w = 0.35 + 0.15 * breath2
            if 3.05 <= t <= 4.35:
                smile_w += 0.45 * math.sin(((t - 3.05) / 1.30) * math.pi)
            gaze_yaw = 5.2 * gaze_w        # degrees around eye-local X (+ = look right)
            gaze_pitch = 2.0 * gaze_w + 1.2 * breath2  # subtle vertical breathing eye balance
            brow_lift = 0.0014 * breath2 - 0.0012 * bl + 0.0008 * gaze_w
            brow_furrow = 0.0
            jaw_deg = 0.9 * (0.5 + 0.5 * breath2)
        else:
            # city_action: Act 1-2 heroic focused furrow -> pedestal landing blink (5.92s) ->
            # confident sword flourish poise & subtle smile -> converge smoothly to idle[0] over final 0.35s!
            tail_fade = 1.0 - _smoothstep((t - (dur - 0.35)) / 0.35) if t > (dur - 0.35) else 1.0
            bl = blink_pulse(t, 5.92, t_close=0.075, t_hold=0.035, t_open=0.155)
            # Early sky blink too for realism
            bl = max(bl, blink_pulse(t, 2.35, t_close=0.075, t_hold=0.030, t_open=0.150))
            in_sky = 1.0 - _smoothstep((t - 5.30) / 0.15)
            flourish_w = math.sin(max(0.0, min(1.0, (t - 6.15) / 1.30)) * math.pi) if 6.15 <= t <= 7.45 else 0.0
            gaze_yaw = (-4.0 * in_sky + 3.5 * flourish_w) * tail_fade
            gaze_pitch = (-2.0 * in_sky + 1.5 * flourish_w) * tail_fade
            brow_furrow = 0.0022 * in_sky * tail_fade
            brow_lift = (0.0018 * flourish_w - 0.0014 * bl) * tail_fade
            smile_w = 0.35 + (0.65 * flourish_w - 0.30 * in_sky) * tail_fade
            jaw_deg = (1.6 * flourish_w + 0.45) * tail_fade + 0.45 * (1.0 - tail_fade)

        # Eye gaze rotations (eye-local X = yaw left/right, eye-local Z = pitch up/down)
        dq_eye = _qmul(_qaxis(1, 0, 0, gaze_yaw), _qaxis(0, 0, 1, gaze_pitch))
        eye_r_q.append(_qmul(q_rest_eye_r, dq_eye))
        eye_l_q.append(_qmul(q_rest_eye_l, dq_eye))

        # Upper eyelid: -42 deg around eye-local Z sweeps cleanly across full eye!
        # Also subtly tracks vertical eye gaze (real human physiology: upper lid follows eye pitch!)
        lid_up_deg = -42.0 * bl + 0.45 * gaze_pitch - 2.2 * max(0.0, smile_w - 0.5)
        lid_ur_q.append(_qmul(q_rest_lid_ur, _qaxis(0, 0, 1, lid_up_deg)))
        lid_ul_q.append(_qmul(q_rest_lid_ul, _qaxis(0, 0, 1, lid_up_deg)))

        # Lower eyelid: subtle upward lift (+7 deg during blink, +3.5 deg warm smile squint!)
        lid_low_deg = 7.0 * bl + 3.8 * max(0.0, smile_w - 0.35)
        lid_lr_q.append(_qmul(q_rest_lid_lr, _qaxis(0, 0, 1, lid_low_deg)))
        lid_ll_q.append(_qmul(q_rest_lid_ll, _qaxis(0, 0, 1, lid_low_deg)))

        # Eyebrows (Head-local -X = UP, +X = DOWN!)
        brow_ir_p.append([p_rest_bir[0] - brow_lift + brow_furrow, p_rest_bir[1], p_rest_bir[2]])
        brow_il_p.append([p_rest_bil[0] - brow_lift + brow_furrow, p_rest_bil[1], p_rest_bil[2]])
        brow_or_p.append([p_rest_bor[0] - brow_lift * 1.15 - brow_furrow * 0.4, p_rest_bor[1], p_rest_bor[2]])
        brow_ol_p.append([p_rest_bol[0] - brow_lift * 1.15 - brow_furrow * 0.4, p_rest_bol[1], p_rest_bol[2]])

        # Mouth corners (-X = UP smile lift, -Y = slight retract into cheek!)
        lip_up = 0.0024 * smile_w
        lip_back = -0.0012 * smile_w
        lip_r_p.append([p_rest_lipr[0] - lip_up, p_rest_lipr[1] + lip_back, p_rest_lipr[2] + 0.0008 * smile_w])
        lip_l_p.append([p_rest_lipl[0] - lip_up, p_rest_lipl[1] + lip_back, p_rest_lipl[2] - 0.0008 * smile_w])

        # Jaw gentle breath micro-opening (negative Z rotation pitches chin slightly down)
        jaw_q.append(_qmul(q_rest_jaw, _qaxis(0, 0, 1, -jaw_deg)))

    add_rot_track("Bone_Eye_R",        eye_r_q)
    add_rot_track("Bone_Eye_L",        eye_l_q)
    add_rot_track("Bone_Eyelid_Up_R",  lid_ur_q)
    add_rot_track("Bone_Eyelid_Up_L",  lid_ul_q)
    add_rot_track("Bone_Eyelid_Low_R", lid_lr_q)
    add_rot_track("Bone_Eyelid_Low_L", lid_ll_q)
    add_pos_track("Bone_Brow_In_R",    brow_ir_p)
    add_pos_track("Bone_Brow_In_L",    brow_il_p)
    add_pos_track("Bone_Brow_Out_R",   brow_or_p)
    add_pos_track("Bone_Brow_Out_L",   brow_ol_p)
    add_pos_track("Bone_Lip_R",        lip_r_p)
    add_pos_track("Bone_Lip_L",        lip_l_p)
    add_rot_track("Bone_Jaw",          jaw_q)

    # ------------------------------------------------------------------
    # 2. 30 ARTICULATED 5-FINGER BONES (NATURAL STAGGERED CURL & BREATH)
    # ------------------------------------------------------------------
    # Extract AoV live grip intensity from old Finger11 Z-rotation during `city_action`
    grip_curve = {"L": [0.0] * n_frames, "R": [0.0] * n_frames}
    if mode == "action" and base_bindings and base_frames:
        col = 0
        for rp, attr, tid in base_bindings:
            dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
            if tid == 4 and attr == 2:
                for side in ("L", "R"):
                    if rp.endswith(f"Bip001 {side} Finger11"):
                        for fi in range(min(n_frames, len(base_frames))):
                            qz_val = base_frames[fi][col + 2]
                            # Map AoV curl (qz ~ -0.15 relaxed .. -0.75 fist) -> [0..1] grip!
                            grip_curve[side][fi] = max(0.0, min(1.0, (-qz_val - 0.25) / 0.50))
            col += dim

    # Note: Donor zeo_base fingers ALREADY sit in Moonton's natural relaxed heroic cascade at rest!
    # Adding small staggered curl deltas around local Z makes every finger breathe & gesture organically!
    finger_stagger = [
        # (name, seg1_mul, seg2_mul, seg3_mul, phase_lag, idle_breath_deg)
        ("Thumb",  0.35, 0.55, 0.45, 0.00, 3.2),
        ("Index",  0.75, 0.85, 0.70, 0.05, 4.5),
        ("Middle", 0.90, 1.00, 0.85, 0.11, 5.2),
        ("Ring",   1.02, 1.12, 0.95, 0.17, 5.8),
        ("Pinky",  1.12, 1.22, 1.05, 0.23, 6.4),
    ]
    for side in ("L", "R"):
        # Right hand rests slightly more poised/curled than relaxed Left hand (matching Edras's silhouette!)
        base_bias = 5.0 if side == "R" else 0.0
        for fname, m1, m2, m3, ph, amp_b in finger_stagger:
            for seg, mul in (("01", m1), ("02", m2), ("03", m3)):
                bn = f"Bone_{side}_{fname}_{seg}"
                q_rest = by_name[bn]["rot"]
                seq = []
                for fi in range(n_frames):
                    u = fi / (n_frames - 1) if n_frames > 1 else 0.0
                    t = times[fi]
                    if mode == "idle":
                        # Smooth 2-cycle harmonic finger breathing wave (exact 0-seam loop!)
                        wave = math.sin(2.0 * math.pi * (2.0 * u - ph))
                        curl_deg = -(base_bias * 0.55 + amp_b * (0.5 + 0.5 * wave)) * mul
                    else:
                        tail_fade = 1.0 - _smoothstep((t - (dur - 0.35)) / 0.35) if t > (dur - 0.35) else 1.0
                        # Match idle[0] exact pose at end of city_action!
                        idle0_curl = -(base_bias * 0.55 + amp_b * (0.5 + 0.5 * math.sin(-2.0 * math.pi * ph))) * mul
                        act_curl = -(base_bias + 26.0 * grip_curve[side][fi]) * mul
                        curl_deg = act_curl * tail_fade + idle0_curl * (1.0 - tail_fade)
                    seq.append(_qmul(q_rest, _qaxis(0, 0, 1, curl_deg)))
                add_rot_track(bn, seq)

    return pos_curves, rot_curves


def build_lobby_showcase():
    print("\n=== Building AAA v3.6.0-f3b Lobby Showcase hero_zeo_skin_high_add.unity3d ===")
    rig_ts = json.loads((LOBBY_MESH_DIR / "rig_lobby.json").read_text())
    meshes_ts = {
        s["name"]: json.loads((LOBBY_MESH_DIR / f"{s['name']}.json").read_text())
        for s in rig_ts["smrs"] if "_EF" not in s["name"]
    }

    clips_ts = {
        k: json.loads((EXTRACT_DIR / f"tongshuai/clips/{k}.json").read_text())
        for k in ("Idle", "Born", "Home", "Rest", "KIdle_TIdle_End", "Spell3A", "Spell3B")
    }

    env = UnityPy.load(str(DONOR_HIGH))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]

    tmpl_go = next(o for o in sf.objects.values() if o.type.name == "GameObject")
    tmpl_tr = next(o for o in sf.objects.values() if o.type.name == "Transform")
    tmpl_mesh = next(o for o in sf.objects.values() if o.type.name == "Mesh")
    tmpl_smr = next(o for o in sf.objects.values() if o.type.name == "SkinnedMeshRenderer")
    tmpl_tex = next(o for o in sf.objects.values() if o.type.name == "Texture2D")
    tmpl_mat_body = next(o for o in sf.objects.values() if o.type.name == "Material" and o.read().m_Name == "zeo_Skin_high_body")
    tmpl_mat_hair = next(o for o in sf.objects.values() if o.type.name == "Material" and o.read().m_Name == "zeo_Skin_high_hair")
    tmpl_mat_alpha = next(o for o in sf.objects.values() if o.type.name == "Material" and o.read().m_Name == "zeo_Skin_high_eyeshadow")
    cube_body_pid = next((o.path_id for o in sf.objects.values() if o.type.name == "Cubemap" and o.read().m_Name == "Reflect_cube_02"), 0)
    cube_hair_pid = next((o.path_id for o in sf.objects.values() if o.type.name == "Cubemap" and o.read().m_Name == "heroshow_025_cube"), cube_body_pid)

    # Capture genuine MLBB `DynamicBonesV2_New` MonoBehaviour template BEFORE pruning donor DynamicBones!
    tmpl_db = None
    tmpl_db_tt = None
    for o in sf.objects.values():
        if o.type.name == "MonoBehaviour":
            tt = o.read_typetree()
            if "m_Root" in tt and "m_Damping" in tt:
                tmpl_db = copy.copy(o)
                tmpl_db_tt = copy.deepcopy(tt)
                break
    assert tmpl_db is not None and tmpl_db_tt is not None, "Donor DynamicBonesV2_New template not found!"
    db_script_pptr = copy.deepcopy(tmpl_db_tt["m_Script"])

    donor_tex_pids = {pid for pid, o in sf.objects.items() if o.type.name == "Texture2D"}
    donor_mat_pids = {pid for pid, o in sf.objects.items() if o.type.name == "Material"}

    next_pid = [8500000000001]
    created_pids: set[int] = set()
    def alloc_pid() -> int:
        p = next_pid[0]
        next_pid[0] += 1
        created_pids.add(p)
        return p

    def add_obj(tmpl_obj, tt: dict) -> int:
        pid = alloc_pid()
        clone = copy.copy(tmpl_obj)
        clone.path_id = pid
        clone.save_typetree(tt)
        sf.objects[pid] = clone
        return pid

    ab_obj = next(o for o in sf.objects.values() if o.type.name == "AssetBundle")
    ab_tt = ab_obj.read_typetree()
    donor_ext_preloads = [copy.deepcopy(pp) for pp in ab_tt["m_PreloadTable"] if pp["m_FileID"] != 0]
    outer_go_pid = ab_tt["m_Container"][0][1]["asset"]["m_PathID"]
    outer_go_tt = sf.objects[outer_go_pid].read_typetree()
    outer_tr_pid = next(c["component"]["m_PathID"] for c in outer_go_tt["m_Component"] if sf.objects[c["component"]["m_PathID"]].type.name == "Transform")
    outer_tr_tt = sf.objects[outer_tr_pid].read_typetree()

    inner_tr_pid = None
    for ch in outer_tr_tt["m_Children"]:
        ctp = ch["m_PathID"]
        cgp = sf.objects[ctp].read_typetree()["m_GameObject"]["m_PathID"]
        if sf.objects[cgp].read_typetree()["m_Name"] == "hero_zeo_skin_high_add":
            inner_tr_pid = ctp
            break
    assert inner_tr_pid is not None
    inner_tr_tt = sf.objects[inner_tr_pid].read_typetree()
    inner_go_pid = inner_tr_tt["m_GameObject"]["m_PathID"]
    inner_go_tt = sf.objects[inner_go_pid].read_typetree()

    # 1. Remove donor Ling high SMRs cleanly (084_zeo_skin_high, _face, _weapon01)
    kept_children = []
    removed_pids = set()
    for ch in inner_tr_tt["m_Children"]:
        ctp = ch["m_PathID"]
        cgp = sf.objects[ctp].read_typetree()["m_GameObject"]["m_PathID"]
        cgo = sf.objects[cgp].read_typetree()
        if cgo["m_Name"].startswith("084_zeo_skin_high"):
            removed_pids.add(cgp)
            for comp in cgo["m_Component"]:
                cpid = comp["component"]["m_PathID"]
                removed_pids.add(cpid)
                if cpid in sf.objects and sf.objects[cpid].type.name == "SkinnedMeshRenderer":
                    mpid = sf.objects[cpid].read_typetree()["m_Mesh"]["m_PathID"]
                    if mpid:
                        removed_pids.add(mpid)
            continue
        kept_children.append(ch)

    # 2. Remove the 7 old orphaned donor DynamicBones on unused donor Bip001
    #    (we attach 14 brand-new tuned DynamicBonesV2_New directly onto Edras's skeleton below!)
    db_removed = 0
    for pid, o in list(sf.objects.items()):
        if o.type.name == "MonoBehaviour":
            tt = o.read_typetree()
            if "m_Root" in tt and "m_Damping" in tt:
                go_pid = tt["m_GameObject"]["m_PathID"]
                if go_pid in sf.objects:
                    gtt = sf.objects[go_pid].read_typetree()
                    gtt["m_Component"] = [c for c in gtt["m_Component"] if c["component"]["m_PathID"] != pid]
                    sf.objects[go_pid].save_typetree(gtt)
                removed_pids.add(pid)
                db_removed += 1
    print(f"  Removed {db_removed} orphaned donor DynamicBones (replacing with 14 tuned Edras DynamicBonesV2_New!)")

    flat_normal_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_lobby_flat_n", Image.new("RGBA", (16, 16), (128, 128, 255, 255)), color_space=0))
    black_tex_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_lobby_black", Image.new("RGBA", (16, 16), (0, 0, 0, 255)), color_space=1))
    lut_src = next((o for o in sf.objects.values() if o.type.name == "Texture2D" and o.read().m_Name == "3S"), None)
    if lut_src is not None:
        lut_tex_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_lobby_3s_lut", lut_src.read().image.convert("RGBA"), TextureFormat.ETC2_RGB, color_space=1, aniso=1))
    else:
        lut_tex_pid = black_tex_pid

    def make_lobby_mats(form_key: str, smr_name: str, mdata: dict, submesh_tags: list[str]) -> list[int]:
        tex_dict = mdata["materials"][0]["textures"] if mdata["materials"] else {}
        is_alpha_smr = ("Alpha" in smr_name)
        pbr_prefix = "alpha" if is_alpha_smr else "mid"
        safe = f"lobby_{form_key}_{smr_name}".replace(" ", "_").replace("(", "").replace(")", "")

        main_pid = black_tex_pid
        norm_pid = flat_normal_pid
        # Prioritize Fase 3B Lobby enhanced 1024px Diffuse (upgraded porcelain face, jewel eyes, sculpted lips, hands!)
        p_diff_v3 = PBR_FASE3_LOBBY_DIR / f"{pbr_prefix}_diffuse_1024.png"
        p_diff_v2 = TEX_FASE2_DIR / f"{pbr_prefix}_diffuse_1024.png"
        p_diff = p_diff_v3 if p_diff_v3.exists() else p_diff_v2
        if p_diff.exists():
            hd_im = Image.open(p_diff).convert("RGBA")
            main_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_d", hd_im,
                    target_format=TextureFormat.ETC2_RGBA8, color_space=1, aniso=8, generate_mipmaps=True,
                ),
            )
            p_norm = PBR_FASE3_LOBBY_DIR / f"{pbr_prefix}_normal.png"
            if not p_norm.exists():
                p_norm = PBR_FASE2_DIR / f"{pbr_prefix}_normal.png"
            if not p_norm.exists():
                p_norm = PBR_FASE1_DIR / f"{pbr_prefix}_normal.png"
            norm_im = Image.open(p_norm).convert("RGBA") if p_norm.exists() else synthesize_normal_map(hd_im.resize((512, 512), Image.LANCZOS), strength=0.45)
            norm_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_n", norm_im,
                    target_format=TextureFormat.ETC2_RGB, color_space=0, aniso=4, generate_mipmaps=True,
                ),
            )
        elif "_MainTex" in tex_dict:
            src_im = Image.open(tex_dict["_MainTex"]["file"]).convert("RGBA")
            hd_im = upscale_hd_texture(src_im, (1024, 1024), sharpen_percent=78)
            main_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_d", hd_im,
                    target_format=TextureFormat.ETC2_RGBA8, color_space=1, aniso=8, generate_mipmaps=True,
                ),
            )

        p_mrs = PBR_FASE3_LOBBY_DIR / f"{pbr_prefix}_mrs.png"
        if not p_mrs.exists():
            p_mrs = PBR_FASE2_DIR / f"{pbr_prefix}_mrs.png"
        if not p_mrs.exists():
            p_mrs = PBR_FASE1_DIR / f"{pbr_prefix}_mrs.png"
        if p_mrs.exists():
            mrs_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_mrs", Image.open(p_mrs).convert("RGBA"),
                    target_format=TextureFormat.ETC2_RGB, color_space=1, aniso=4, generate_mipmaps=True,
                ),
            )
        else:
            mrs_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), f"tex_{safe}_mrs", Image.new("RGBA", (16, 16), (20, 195, 20, 255))))

        p_aoe = PBR_FASE3_LOBBY_DIR / f"{pbr_prefix}_aoe.png"
        if not p_aoe.exists():
            p_aoe = PBR_FASE2_DIR / f"{pbr_prefix}_aoe.png"
        if not p_aoe.exists():
            p_aoe = PBR_FASE1_DIR / f"{pbr_prefix}_aoe.png"
        if p_aoe.exists():
            aoe_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_aoe", Image.open(p_aoe).convert("RGBA"),
                    target_format=TextureFormat.ETC2_RGB, color_space=1, aniso=4, generate_mipmaps=True,
                ),
            )
        else:
            aoe_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), f"tex_{safe}_aoe", Image.new("RGBA", (16, 16), (220, 180, 220, 255))))

        p_em = PBR_FASE3_LOBBY_DIR / f"{pbr_prefix}_emissive.png"
        if not p_em.exists():
            p_em = PBR_FASE2_DIR / f"{pbr_prefix}_emissive.png"
        if not p_em.exists():
            p_em = PBR_FASE1_DIR / f"{pbr_prefix}_emissive.png"
        if p_em.exists():
            em_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_em", Image.open(p_em).convert("RGBA"),
                    target_format=TextureFormat.ETC2_RGB, color_space=1, aniso=4, generate_mipmaps=True,
                ),
            )
        else:
            em_pid = black_tex_pid

        hair_mask_pid = black_tex_pid
        if "hair" in submesh_tags:
            p_hm = PBR_FASE3_LOBBY_DIR / "alpha_hair_mask.png"
            if not p_hm.exists():
                p_hm = PBR_FASE2_DIR / "alpha_hair_mask.png"
            if not p_hm.exists():
                p_hm = PBR_FASE1_DIR / "alpha_hair_mask.png"
            if p_hm.exists():
                hair_mask_pid = add_obj(
                    tmpl_tex,
                    build_unity2019_texture_tt(
                        tmpl_tex.read_typetree(), f"tex_{safe}_hairmask", Image.open(p_hm).convert("RGBA"),
                        target_format=TextureFormat.ETC2_RGB, color_space=1, aniso=4, generate_mipmaps=True,
                    ),
                )

        mat_pids: list[int] = []
        for tag in submesh_tags:
            if tag == "hair":
                htt = copy.deepcopy(tmpl_mat_hair.read_typetree())
                htt["m_Name"] = f"mat_{safe}_hair"
                new_te = []
                for tk, tv in htt["m_SavedProperties"]["m_TexEnvs"]:
                    tv = copy.deepcopy(tv)
                    if tk == "_MainTex": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": main_pid}
                    elif tk == "_Normal": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": norm_pid}
                    elif tk == "_Metal_Rough_Skin": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": mrs_pid}
                    elif tk == "_AO_Em_Sanshe": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": aoe_pid}
                    elif tk == "_MaskTex": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": hair_mask_pid}
                    elif tk == "_Cubemap" and cube_hair_pid: tv["m_Texture"] = {"m_FileID": 0, "m_PathID": cube_hair_pid}
                    elif tk in ("_EmissionTex", "_HairMap"): tv["m_Texture"] = {"m_FileID": 0, "m_PathID": 0}
                    new_te.append((tk, tv))
                htt["m_SavedProperties"]["m_TexEnvs"] = new_te
                hair_floats = {
                    "_AO_Intensity": 1.42, "_BumpScale": 0.90, "_Cube_Intensity": 0.92,
                    "_EMISSION_ON": 0.0, "_Intensity": 0.98, "_Metal_Intensity": 0.80,
                    "_Rough_Intensity": 1.0, "_ShadowIntensity": 1.15, "_Specular": 0.90,
                    "_SpecularMultiplier": 180.0, "_SpecularMultiplier2": 42.0,
                    "_PrimaryShift": -0.10, "_SecondaryShift": 0.14,
                    "_Sanshe_Power": 1.25, "_Sanshe_Fw": 7.0, "_Sanshe2_Power": 1.55, "_Sanshe2_Fw": 4.8,
                }
                htt["m_SavedProperties"]["m_Floats"] = [(fk, hair_floats.get(fk, fv)) for fk, fv in htt["m_SavedProperties"]["m_Floats"]]
                hair_colors = {
                    "_Ambient_Color": {"r": 0.62, "g": 0.64, "b": 0.69, "a": 1.0},
                    "_DirectionalLight_Color": {"r": 0.98, "g": 0.99, "b": 1.00, "a": 1.0},
                    "_Shadow_Color": {"r": 0.26, "g": 0.29, "b": 0.37, "a": 1.0},
                    "_SpecularColor": {"r": 0.96, "g": 0.97, "b": 1.00, "a": 1.0},
                    "_SpecularColor2": {"r": 0.84, "g": 0.86, "b": 0.90, "a": 1.0},
                    "_Sanshe_color": {"r": 0.76, "g": 0.86, "b": 1.00, "a": 1.0},
                    "_Sanshe2_color": {"r": 0.92, "g": 0.94, "b": 0.97, "a": 1.0},
                    "_FG_Color": {"r": 0.46, "g": 0.48, "b": 0.52, "a": 1.0},
                }
                htt["m_SavedProperties"]["m_Colors"] = [(ck, hair_colors.get(ck, cv)) for ck, cv in htt["m_SavedProperties"]["m_Colors"]]
                mat_pids.append(add_obj(tmpl_mat_hair, htt))

            elif tag == "alpha":
                att = copy.deepcopy(tmpl_mat_alpha.read_typetree())
                att["m_Name"] = f"mat_{safe}_alpha"
                att["m_CustomRenderQueue"] = 3000
                new_te = []
                for tk, tv in att["m_SavedProperties"]["m_TexEnvs"]:
                    tv = copy.deepcopy(tv)
                    if tk == "_MainTex": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": main_pid}
                    elif tk == "_Normal": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": norm_pid}
                    elif tk == "_Metal_Rough_Skin": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": mrs_pid}
                    elif tk == "_AO_Em_Sanshe": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": aoe_pid}
                    elif tk == "_Cubemap" and cube_body_pid: tv["m_Texture"] = {"m_FileID": 0, "m_PathID": cube_body_pid}
                    elif tk == "_LutTex": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": lut_tex_pid}
                    elif tk == "_Noise": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": 0}
                    new_te.append((tk, tv))
                att["m_SavedProperties"]["m_TexEnvs"] = new_te
                alpha_floats = {
                    "_Alpha": 1.0, "_BumpScale": 0.80, "_Cube_Intensity": 0.95, "_Em_Intensity": 0.15,
                    "_Intensity": 0.94, "_ShadowIntensity": 1.35, "_Sanshe_Power": 0.55, "_Sanshe_Fw": 4.8, "_Sanshe_Y": 0.45,
                }
                att["m_SavedProperties"]["m_Floats"] = [(fk, alpha_floats.get(fk, fv)) for fk, fv in att["m_SavedProperties"]["m_Floats"]]
                alpha_colors = {
                    "_Ambient_Color": {"r": 0.56, "g": 0.58, "b": 0.64, "a": 1.0},
                    "_DirectionalLight_Color": {"r": 0.99, "g": 0.98, "b": 0.96, "a": 1.0},
                    "_Shadow_Color": {"r": 0.20, "g": 0.24, "b": 0.34, "a": 1.0},
                    "_Sanshe_color": {"r": 0.84, "g": 0.90, "b": 0.98, "a": 1.0},
                }
                att["m_SavedProperties"]["m_Colors"] = [(ck, alpha_colors.get(ck, cv)) for ck, cv in att["m_SavedProperties"]["m_Colors"]]
                mat_pids.append(add_obj(tmpl_mat_alpha, att))

            else:
                mtt = copy.deepcopy(tmpl_mat_body.read_typetree())
                mtt["m_Name"] = f"mat_{safe}" if not is_alpha_smr else f"mat_{safe}_solid"
                new_te = []
                for tk, tv in mtt["m_SavedProperties"]["m_TexEnvs"]:
                    tv = copy.deepcopy(tv)
                    if tk == "_MainTex": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": main_pid}
                    elif tk == "_Normal": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": norm_pid}
                    elif tk == "_Metal_Rough_Skin": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": mrs_pid}
                    elif tk == "_AO_Em_Sanshe": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": aoe_pid}
                    elif tk == "_EmissionTex": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": em_pid}
                    elif tk in ("_Laser_Mask", "_LaserRamp"): tv["m_Texture"] = {"m_FileID": 0, "m_PathID": black_tex_pid}
                    elif tk == "_LutTex": tv["m_Texture"] = {"m_FileID": 0, "m_PathID": lut_tex_pid}
                    elif tk == "_Cubemap" and cube_body_pid: tv["m_Texture"] = {"m_FileID": 0, "m_PathID": cube_body_pid}
                    new_te.append((tk, tv))
                mtt["m_SavedProperties"]["m_TexEnvs"] = new_te
                float_overrides = {
                    "_ShadowIntensity": 1.48 if is_alpha_smr else 1.54,
                    "_Metal_Intensity": 1.12 if is_alpha_smr else 1.06,
                    "_Rough_Intensity": 1.0,
                    "_Cube_Intensity": 1.45 if is_alpha_smr else 1.06,
                    "_Skin_Intensity": 0.98,
                    "_Intensity": 1.00 if is_alpha_smr else 0.95,
                    "_BumpScale": 0.92 if is_alpha_smr else 0.90,
                    "_AO_Intensity": 1.25 if is_alpha_smr else 1.36,
                    "_Em_Intensity": 2.15 if is_alpha_smr else 1.25,
                    "_SilkSpeMul": 0.95 if is_alpha_smr else 0.65,
                    "_SilkIndirectMul": 0.58 if is_alpha_smr else 0.42,
                    "_SeoncdSlikSpeMul": 0.12 if is_alpha_smr else 0.08,
                    "_SilkRoughness": 0.36,
                    "_Anti3S_Intensity": 0.28 if is_alpha_smr else 0.24,
                    "_Sanshe_Power": 0.50 if is_alpha_smr else 0.42,
                    "_Sanshe_Fw": 6.5,
                    "_Sanshe2_Power": 1.15 if is_alpha_smr else 0.72,
                    "_Sanshe2_Fw": 3.5,
                    "_LaserRamp_Intensity": 0.0,
                    "_LG_ON": 0.0,
                }
                mtt["m_SavedProperties"]["m_Floats"] = [(fk, float_overrides.get(fk, fv)) for fk, fv in mtt["m_SavedProperties"]["m_Floats"]]
                color_overrides = {
                    "_Shadow_Color": {"r": 0.24, "g": 0.28, "b": 0.38, "a": 1.0} if is_alpha_smr else {"r": 0.22, "g": 0.26, "b": 0.38, "a": 1.0},
                    "_Ambient_Color": {"r": 0.58, "g": 0.60, "b": 0.66, "a": 1.0} if is_alpha_smr else {"r": 0.56, "g": 0.58, "b": 0.64, "a": 1.0},
                    "_DirectionalLight_Color": {"r": 0.99, "g": 0.98, "b": 0.95, "a": 1.0},
                    "_Anti3S_Color": {"r": 0.96, "g": 0.89, "b": 0.82, "a": 1.0},
                    "_SilkSpecColor": {"r": 0.86, "g": 0.91, "b": 0.98, "a": 1.0},
                    "_Sanshe_color": {"r": 0.68, "g": 0.84, "b": 1.00, "a": 1.0},
                    "_Sanshe2_color": {"r": 0.98, "g": 0.88, "b": 0.58, "a": 1.0},
                    "_ScatterCol": {"r": 0.85, "g": 0.46, "b": 0.36, "a": 1.0},
                }
                mtt["m_SavedProperties"]["m_Colors"] = [(ck, color_overrides.get(ck, cv)) for ck, cv in mtt["m_SavedProperties"]["m_Colors"]]
                mat_pids.append(add_obj(tmpl_mat_body, mtt))

        return mat_pids

    def build_lobby_form(form_key: str, form_root_name: str, rig: dict, meshes_map: dict[str, dict], init_scale: float):
        nodes = rig["nodes"]
        old_root_pid = rig["root_t_pid"]
        smr_by_tpid = {md["smr_t_pid"]: md for md in meshes_map.values()}
        all_old_pids = set(int(k) for k in nodes.keys())
        ef_tpids = {int(k) for k, d in nodes.items() if "_EF" in d["name"]}
        valid_pids = all_old_pids - ef_tpids

        old_to_new_tr = {p: alloc_pid() for p in valid_pids}
        old_to_new_go = {p: alloc_pid() for p in valid_pids}
        created_go_pids = []
        db_by_name = {row[0]: row for row in EDRAS_DYNAMIC_BONES}
        attached_db_paths: list[str] = []

        for old_pid in valid_pids:
            nd = nodes[str(old_pid)]
            go_pid = old_to_new_go[old_pid]
            tr_pid = old_to_new_tr[old_pid]
            is_root = (old_pid == old_root_pid)
            comps = [{"component": {"m_FileID": 0, "m_PathID": tr_pid}}]

            if old_pid in smr_by_tpid:
                mdata = smr_by_tpid[old_pid]
                smr_name = mdata["smr_name"]
                safe_name = f"lobby_{form_key}_{smr_name}".replace(" ", "_").replace("(", "").replace(")", "")
                bnames = [nodes[str(btp)]["name"] for btp in mdata["bone_t_pids"]]
                rb = mdata["root_bone_t_pid"]
                rb_name = nodes[str(rb)]["name"] if str(rb) in nodes else (bnames[0] if bnames else "")
                if "Alpha" in smr_name:
                    parts = partition_alpha_mid_triangles(mdata, bnames, split_hair=True)
                    submesh_tags = [p[0] for p in parts]
                    submesh_tris = [p[1] for p in parts]
                    print(f"  Lobby multi-submesh {smr_name}: {[(t, len(tr)) for t, tr in parts]}")
                else:
                    submesh_tags = ["solid"]
                    submesh_tris = None
                mesh_tt = build_unity2019_mesh_tt(tmpl_mesh.read_typetree(), f"mesh_{safe_name}", mdata, bnames, rb_name, submesh_tris=submesh_tris)
                mesh_pid = add_obj(tmpl_mesh, mesh_tt)
                mat_pids = make_lobby_mats(form_key, smr_name, mdata, submesh_tags)
                assert len(mat_pids) == len(mesh_tt["m_SubMeshes"])

                smr_tt = copy.deepcopy(tmpl_smr.read_typetree())
                smr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
                smr_tt["m_Enabled"] = 1
                smr_tt["m_Materials"] = [{"m_FileID": 0, "m_PathID": mp} for mp in mat_pids]
                smr_tt["m_Mesh"] = {"m_FileID": 0, "m_PathID": mesh_pid}
                smr_tt["m_Bones"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[btp]} for btp in mdata["bone_t_pids"]]
                smr_tt["m_RootBone"] = {"m_FileID": 0, "m_PathID": old_to_new_tr[rb]} if rb in old_to_new_tr else {"m_FileID": 0, "m_PathID": old_to_new_tr[old_root_pid]}
                smr_tt["m_AABB"] = {"m_Center": {"x": 0.0, "y": 1.0, "z": 0.0}, "m_Extent": {"x": 8.0, "y": 8.0, "z": 8.0}}
                smr_tt["m_UpdateWhenOffscreen"] = True
                smr_pid = add_obj(tmpl_smr, smr_tt)
                comps.append({"component": {"m_FileID": 0, "m_PathID": smr_pid}})
                created_go_pids.append(go_pid)

            # Attach real-time MLBB `DynamicBonesV2_New` onto Edras's 14 flowing Hair/Cloak/Robe/Sleeve/Tassel chains!
            if nd["name"] in db_by_name:
                _, damp, elas, stiff, inert, end_len, grav_y, damp_tip, elas_root = db_by_name[nd["name"]]
                db_tt = copy.deepcopy(tmpl_db_tt)
                db_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
                db_tt["m_Enabled"] = 0  # Safely enabled via AnimationClip FloatCurve after landing & in city_idle!
                db_tt["m_Script"] = copy.deepcopy(db_script_pptr)
                db_tt["m_Root"] = {"m_FileID": 0, "m_PathID": tr_pid}
                db_tt["m_UpdateRate"] = 60.0
                db_tt["m_UpdateMode"] = 0
                db_tt["m_Damping"] = float(damp)
                db_tt["m_DampingDistrib"] = make_distrib_curve(1.0, damp_tip)
                db_tt["m_Elasticity"] = float(elas)
                db_tt["m_ElasticityDistrib"] = make_distrib_curve(elas_root, 0.85)
                db_tt["m_Stiffness"] = float(stiff)
                db_tt["m_StiffnessDistrib"] = make_distrib_curve(1.25, 0.65)
                db_tt["m_Inert"] = float(inert)
                db_tt["m_InertDistrib"] = {"m_Curve": [], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4}
                db_tt["m_Radius"] = 0.0
                db_tt["m_RadiusDistrib"] = {"m_Curve": [], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4}
                db_tt["m_EndLength"] = float(end_len)
                db_tt["m_EndOffset"] = {"x": 0.0, "y": 0.0, "z": 0.0}
                db_tt["m_Gravity"] = {"x": 0.0, "y": float(grav_y), "z": 0.0}
                db_tt["m_GravityDistrib"] = {"m_Curve": [], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4}
                db_tt["m_Force"] = {"x": 0.0, "y": 0.0, "z": 0.0}
                db_tt["m_Colliders"] = []
                db_tt["m_Exclusions"] = []
                db_tt["m_FreezeAxis"] = 0
                db_tt["m_DistantDisable"] = 0
                db_tt["m_ReferenceObject"] = {"m_FileID": 0, "m_PathID": 0}
                db_tt["m_DistanceToObject"] = 20.0
                db_pid = add_obj(tmpl_db, db_tt)
                comps.append({"component": {"m_FileID": 0, "m_PathID": db_pid}})
                attached_db_paths.append(f"{form_root_name}/{nd['rel_path']}")

            go_tt = copy.deepcopy(tmpl_go.read_typetree())
            go_tt["m_Name"] = form_root_name if is_root else nd["name"]
            go_tt["m_Component"] = comps
            go_tt["m_Layer"] = inner_go_tt["m_Layer"]
            go_tt["m_IsActive"] = True
            go_clone = copy.copy(tmpl_go)
            go_clone.path_id = go_pid
            go_clone.save_typetree(go_tt)
            sf.objects[go_pid] = go_clone

            if is_root:
                father_pid = inner_tr_pid
            else:
                father_old = next(int(p) for p, d in nodes.items() if old_pid in d["children"])
                father_pid = old_to_new_tr[father_old]

            tr_tt = copy.deepcopy(tmpl_tr.read_typetree())
            tr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
            tr_tt["m_Father"] = {"m_FileID": 0, "m_PathID": father_pid}
            tr_tt["m_Children"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[c]} for c in nd["children"] if c in valid_pids]
            if is_root:
                tr_tt["m_LocalPosition"] = {"x": 0.0, "y": 0.0, "z": 0.0}
                tr_tt["m_LocalRotation"] = {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}
                tr_tt["m_LocalScale"] = {"x": init_scale, "y": init_scale, "z": init_scale}
            else:
                p = [0.0, 0.0, 0.0] if old_pid in smr_by_tpid else nd["pos"]
                r, s = nd["rot"], nd["scale"]
                tr_tt["m_LocalPosition"] = {"x": p[0], "y": p[1], "z": p[2]}
                tr_tt["m_LocalRotation"] = {"x": r[0], "y": r[1], "z": r[2], "w": r[3]}
                tr_tt["m_LocalScale"] = {"x": s[0], "y": s[1], "z": s[2]}
            tr_clone = copy.copy(tmpl_tr)
            tr_clone.path_id = tr_pid
            tr_clone.save_typetree(tr_tt)
            sf.objects[tr_pid] = tr_clone

        print(f"  Attached {len(attached_db_paths)} tuned MLBB DynamicBonesV2_New chains (Hair x4, Cloak x1, Robe x6, Sleeves x2, Tassel x1)!")
        return old_to_new_tr[old_root_pid], created_go_pids, attached_db_paths

    ts_tr, ts_go_pids, db_anim_paths = build_lobby_form("tongshuai", "Form_TongShuai", rig_ts, meshes_ts, init_scale=0.94)

    kept_children.append({"m_FileID": 0, "m_PathID": ts_tr})
    inner_tr_tt["m_Children"] = kept_children
    sf.objects[inner_tr_pid].save_typetree(inner_tr_tt)

    for o in sf.objects.values():
        if o.type.name == "MonoBehaviour":
            tt = o.read_typetree()
            if "renderObject" in tt:
                tt["renderObject"] = [{"m_FileID": 0, "m_PathID": pid} for pid in ts_go_pids]
                o.save_typetree(tt)
                break

    # Build Fluid 30fps Catmull-Rom Legacy AnimationClips (`city_idle` & `city_action`)
    fps_lobby = 30.0
    idle_first_frame_cache: tuple[list[tuple[str, int, int]], list[float]] | None = None

    # Process `city_idle` FIRST so `city_action` converges onto exact `city_idle[0]` pose!
    clip_objs = [o for o in sf.objects.values() if o.type.name == "AnimationClip"]
    clip_objs.sort(key=lambda o: 0 if o.read_typetree()["m_Name"] == "city_idle" else 1)

    for o in clip_objs:
        tt = o.read_typetree()
        cname = tt["m_Name"]
        cam_pos = [c for c in tt["m_PositionCurves"] if c["path"].startswith(("cam", "Dummy001"))]
        cam_rot = [c for c in tt["m_RotationCurves"] if c["path"].startswith(("cam", "Dummy001"))]
        cam_scl = [c for c in tt["m_ScaleCurves"]    if c["path"].startswith(("cam", "Dummy001"))]
        cam_flt = [c for c in tt["m_FloatCurves"]    if c["path"].startswith(("cam", "Dummy001"))]

        max_t = 0.0
        for clist in (cam_pos, cam_rot, cam_flt):
            for c in clist:
                if c["curve"]["m_Curve"]:
                    max_t = max(max_t, c["curve"]["m_Curve"][-1]["time"])

        if cname == "city_idle":
            # 100% SEAMLESS 4.800s CYCLIC BREATHING + WIND + FACIAL + FINGER LOOP!
            # (2 exact 2.400s organic breaths + 1 crisp biological blink + subtle eye glance +
            #  phase-cascaded traveling silk wind wave on all 14 Hair/Cloak/Robe/Sleeve/Tassel chains!)
            dur = 4.800
            b_idle, f_idle = make_smooth_cyclic_idle_frames(clips_ts["Idle"], "Form_TongShuai", dur, fps_lobby, cycles=2)
            n_f = len(f_idle)

            # Build bone-name -> column lookup for rotation tracks
            rot_col_by_leaf: dict[str, int] = {}
            col_c = 0
            for rp, attr, tid in b_idle:
                dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
                if tid == 4 and attr == 2:
                    rot_col_by_leaf[rp.split("/")[-1]] = col_c
                col_c += dim

            # Layer A: Multi-joint organic 2-cycle breathing (Spine, Spine1, Clavicles, UpperArms, Neck, Head, Weapon!)
            breath_specs = [
                # (bone_leaf, axis, amp_deg, freq_mult, phase_cycles)
                ("Bip001 Spine",      (0, 0, 1),  1.10, 2.0, 0.00),
                ("Bip001 Spine1",     (0, 0, 1),  1.95, 2.0, 0.04),
                ("Bip001 L Clavicle", (0, 0, 1), -1.35, 2.0, 0.12),
                ("Bip001 R Clavicle", (0, 0, 1), -1.35, 2.0, 0.12),
                ("Bip001 L UpperArm", (0, 1, 0),  1.15, 2.0, 0.18),
                ("Bip001 R UpperArm", (0, 1, 0), -1.15, 2.0, 0.18),
                ("Bip001 Neck",       (0, 0, 1), -0.85, 2.0, 0.15),
                ("Bip001 Head",       (0, 0, 1), -1.05, 2.0, 0.22),
                ("Bip001 Head",       (1, 0, 0),  1.65, 1.0, 0.10),  # calm subtle 1-cycle noble gaze poise
                ("Bone_Weapon_01",    (0, 0, 1),  1.20, 2.0, 0.28),  # subtle floating sword breath
                ("Bone_Weapon_07",    (0, 1, 0),  2.40, 2.0, 0.15),  # gentle ink wing feather hover
                ("Bone_Weapon_08",    (0, 1, 0), -2.40, 2.0, 0.35),
            ]
            for fi in range(n_f):
                u = fi / (n_f - 1) if n_f > 1 else 0.0
                for bn, (ax, ay, az), amp_deg, freq, ph in breath_specs:
                    c0 = rot_col_by_leaf.get(bn)
                    if c0 is not None:
                        ang = amp_deg * math.sin(2.0 * math.pi * (freq * u - ph))
                        f_idle[fi][c0:c0+4] = _qnorm(_qmul(f_idle[fi][c0:c0+4], _qaxis(ax, ay, az, ang)))

            # Layer B: Fluid phase-cascaded traveling silk wind wave across ALL 14 Hair/Cloak/Robe/Sleeve/Tassel chains!
            for chain, a_root, a_tip, ph0, side_ratio in TRAVELING_WIND_CHAINS:
                n_c = max(1, len(chain) - 1)
                for idx_c, bn in enumerate(chain):
                    c0 = rot_col_by_leaf.get(bn)
                    if c0 is None:
                        continue
                    frac = idx_c / n_c
                    amp = a_root + (a_tip - a_root) * (frac ** 1.15)
                    lag = idx_c * 0.135
                    for fi in range(n_f):
                        u = fi / (n_f - 1) if n_f > 1 else 0.0
                        # Compound 2-harmonic breeze (strictly integer frequencies 1x & 2x -> exact 0-seam loop!)
                        w_main = 0.65 * math.sin(2.0 * math.pi * (2.0 * u - lag + ph0)) + 0.35 * math.sin(2.0 * math.pi * (1.0 * u - lag * 0.75 + ph0 * 1.3))
                        w_side = 0.60 * math.cos(2.0 * math.pi * (2.0 * u - lag + ph0 + 0.18)) + 0.40 * math.sin(2.0 * math.pi * (1.0 * u - lag * 0.6 + ph0 + 0.42))
                        dq = _qmul(_qaxis(0, 0, 1, amp * w_main), _qaxis(0, 1, 0, amp * side_ratio * w_side))
                        f_idle[fi][c0:c0+4] = _qnorm(_qmul(f_idle[fi][c0:c0+4], dq))

            # Guarantee exact frame[N-1] == frame[0] closure after all layered sine waves!
            f_idle[-1] = list(f_idle[0])
            idle_first_frame_cache = (b_idle, list(f_idle[0]))

            p_c, r_c, s_c = dense_to_legacy_curves(b_idle, f_idle, fps_lobby, 0.0, cyclic=True)

            # Layer C: 13 Facial Bones + 30 5-Finger Bones (100% cyclic 4.800s!)
            ff_pos, ff_rot = build_facial_and_finger_curves(rig_ts, "Form_TongShuai", n_f, fps_lobby, mode="idle")

            # CRITICAL FIX: Rescale donor Dummy001 curves to EXACT `dur = 4.800s` (eliminates 1.43s dead freeze!)
            cam_pos_s = rescale_legacy_curves_duration(cam_pos, dur, is_quat=False)
            cam_rot_s = rescale_legacy_curves_duration(cam_rot, dur, is_quat=True)
            cam_scl_s = rescale_legacy_curves_duration(cam_scl, dur, is_quat=False)

            # Layer D: Enable ALL 14 DynamicBonesV2_New physics chains in `city_idle`!
            db_flts = [
                make_db_enable_float_curve(p, db_script_pptr, [(0.0, 1.0)])
                for p in db_anim_paths
            ]
            s_const = [make_scale_toggle_curve("Form_TongShuai", [(0.0, 0.94), (dur, 0.94)])]

            tt["m_PositionCurves"] = cam_pos_s + p_c + ff_pos
            tt["m_RotationCurves"] = cam_rot_s + r_c + ff_rot
            tt["m_ScaleCurves"] = cam_scl_s + s_c + s_const
            tt["m_FloatCurves"] = cam_flt + db_flts
            tt["m_SampleRate"] = fps_lobby
            tt["m_WrapMode"] = 2
            tt["m_Bounds"] = {"m_Center": {"x": 0.0, "y": 1.0, "z": 0.0}, "m_Extent": {"x": 2.5, "y": 2.5, "z": 2.5}}
            o.save_typetree(tt)
            print(f"  Built 100% Seamless 30fps 'city_idle' (dur={dur:.3f}s, rot_curves={len(r_c)+len(ff_rot)}, db_enabled={len(db_flts)})")

        elif cname == "city_action":
            donor_bip_kfs = []
            for c in tt["m_PositionCurves"]:
                if c["path"] == "Bip001":
                    donor_bip_kfs = c["curve"]["m_Curve"]
                    break

            def _sample_donor_bip(t_sec: float) -> tuple[float, float, float]:
                if not donor_bip_kfs:
                    return (0.0, 1.06, 0.0)
                if t_sec <= donor_bip_kfs[0]["time"]:
                    v = donor_bip_kfs[0]["value"]
                    return (float(v["x"]), float(v["y"]), float(v["z"]))
                if t_sec >= donor_bip_kfs[-1]["time"]:
                    v = donor_bip_kfs[-1]["value"]
                    return (float(v["x"]), float(v["y"]), float(v["z"]))
                for ki in range(len(donor_bip_kfs) - 1):
                    k0, k1 = donor_bip_kfs[ki], donor_bip_kfs[ki + 1]
                    if k0["time"] <= t_sec <= k1["time"]:
                        a = (t_sec - k0["time"]) / max(1e-5, k1["time"] - k0["time"])
                        v0, v1 = k0["value"], k1["value"]
                        return (
                            float(v0["x"]) + (float(v1["x"]) - float(v0["x"])) * a,
                            float(v0["y"]) + (float(v1["y"]) - float(v0["y"])) * a,
                            float(v0["z"]) + (float(v1["z"]) - float(v0["z"])) * a,
                        )
                v = donor_bip_kfs[-1]["value"]
                return (float(v["x"]), float(v["y"]), float(v["z"]))

            total_t = max(7.967, max_t)
            n_total = int(round(total_t * fps_lobby)) + 1
            cut_frame = int(round(5.367 * fps_lobby))

            dur_act1 = 2.400
            dur_act2a = 1.900
            dur_act2b = max(0.8, (cut_frame - 1) / fps_lobby - (dur_act1 + dur_act2a) + 10.0 / fps_lobby)
            b_sky, f_sky = concat_blended_segments([
                resample_edras_clip(clips_ts["Home"],            "Form_TongShuai", dur_act1,  fps_lobby, None, 0.94, 0.00, 0.36),
                resample_edras_clip(clips_ts["KIdle_TIdle_End"], "Form_TongShuai", dur_act2a, fps_lobby, None, 0.94, 0.00, 0.85),
                resample_edras_clip(clips_ts["Spell3B"],         "Form_TongShuai", dur_act2b, fps_lobby, None, 0.94, 0.00, 0.48),
            ], blend_frames=5)
            f_sky = f_sky[:cut_frame]
            while len(f_sky) < cut_frame:
                f_sky.append(list(f_sky[-1]))

            n_ped = max(12, n_total - cut_frame)
            dur_ped = (n_ped - 1) / fps_lobby
            dur_land = min(1.05, dur_ped * 0.40)
            dur_flr = min(1.15, dur_ped * 0.44)
            dur_hand = max(0.45, dur_ped - dur_land - dur_flr + 10.0 / fps_lobby)
            b_ped, f_ped = concat_blended_segments([
                resample_edras_clip(clips_ts["Born"], "Form_TongShuai", dur_land, fps_lobby, None, 0.94, 0.29, 0.78),
                resample_edras_clip(clips_ts["Rest"], "Form_TongShuai", dur_flr,  fps_lobby, None, 0.94, 0.04, 0.48),
                resample_edras_clip(clips_ts["Idle"], "Form_TongShuai", dur_hand, fps_lobby, None, 0.94, 0.00, 0.02),
            ], blend_frames=5)

            b_act = b_sky if len(b_sky) >= len(b_ped) else b_ped
            def _align_to(b_src, f_src, b_ref, fallback):
                cm = {}
                o0 = 0
                for key in b_src:
                    dm = 4 if key[1] == 2 else 3
                    cm[key] = (o0, dm)
                    o0 += dm
                out_r = []
                for row in f_src:
                    nr = []
                    ro = 0
                    for key in b_ref:
                        dm = 4 if key[1] == 2 else 3
                        if key in cm:
                            bo, _ = cm[key]
                            nr.extend(row[bo:bo + dm])
                        else:
                            nr.extend(fallback[ro:ro + dm])
                        ro += dm
                    out_r.append(nr)
                return out_r

            f_sky_al = _align_to(b_sky, f_sky, b_act, f_sky[0] if b_act is b_sky else f_ped[0])
            f_ped_al = _align_to(b_ped, f_ped[:n_ped], b_act, f_sky_al[-1])
            while len(f_ped_al) < n_ped:
                f_ped_al.append(list(f_ped_al[-1]))

            # Converge final 8 frames strictly onto exact `city_idle[0]` (incl. layered wind/breathing pose!) for 0-snap handoff!
            assert idle_first_frame_cache is not None
            b_i0, f_i0_row = idle_first_frame_cache
            idle0_row = _align_to(b_i0, [f_i0_row], b_act, f_ped_al[-1])[0]
            tail_n = min(8, len(f_ped_al))
            for k in range(tail_n):
                w = _smoothstep((k + 1) / tail_n)
                ra = f_ped_al[-tail_n + k]
                bl = []
                col = 0
                for _, attr, _ in b_act:
                    if attr == 2:
                        bl.extend(_qslerp(ra[col:col + 4], idle0_row[col:col + 4], w))
                        col += 4
                    else:
                        bl.extend([ra[col + m] + (idle0_row[col + m] - ra[col + m]) * w for m in range(3)])
                        col += 3
                f_ped_al[-tail_n + k] = bl

            f_act = f_sky_al + f_ped_al
            act_dur = (len(f_act) - 1) / fps_lobby
            p_a, r_a, s_a = dense_to_legacy_curves(b_act, f_act, fps_lobby, 0.0, cyclic=False)

            # Add Facial Animation & 5-Finger Articulation for `city_action`!
            ff_pos_a, ff_rot_a = build_facial_and_finger_curves(
                rig_ts, "Form_TongShuai", len(f_act), fps_lobby, mode="action",
                base_bindings=b_act, base_frames=f_act,
            )

            # Safely disable DynamicBones during 108m cliff jump (0.0..5.40s), then turn ON smoothly on pedestal (5.45s+)!
            db_flts_a = [
                make_db_enable_float_curve(p, db_script_pptr, [(0.0, 0.0), (5.467, 1.0)])
                for p in db_anim_paths
            ]

            root_pos_kfs = []
            z_slp = [0.0, 0.0, 0.0]
            for fi in range(len(f_act)):
                t_fi = fi / fps_lobby
                if fi < cut_frame:
                    dx, dy, dz = _sample_donor_bip(t_fi)
                    pos_v = [dx, max(0.0, dy - 1.06), dz]
                else:
                    pos_v = [0.0, 0.0, 0.0]
                root_pos_kfs.append((t_fi, pos_v))
            root_times = [x[0] for x in root_pos_kfs]
            root_vals = [x[1] for x in root_pos_kfs]
            root_slopes = _compute_catmull_slopes(root_times, root_vals, cyclic=False)
            for idx_cut in (max(0, cut_frame - 2), max(0, cut_frame - 1), min(len(root_slopes) - 1, cut_frame), min(len(root_slopes) - 1, cut_frame + 1)):
                root_slopes[idx_cut] = z_slp
            root_pos_curve = {
                "curve": {
                    "m_Curve": [make_kf_vec3(t, v, s, s) for t, v, s in zip(root_times, root_vals, root_slopes)],
                    "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4,
                },
                "path": "Form_TongShuai",
            }
            s_const = [make_scale_toggle_curve("Form_TongShuai", [(0.0, 0.94), (max(total_t, act_dur), 0.94)])]

            tt["m_PositionCurves"] = cam_pos + [root_pos_curve] + p_a + ff_pos_a
            tt["m_RotationCurves"] = cam_rot + r_a + ff_rot_a
            tt["m_ScaleCurves"] = cam_scl + s_a + s_const
            tt["m_FloatCurves"] = cam_flt + db_flts_a
            tt["m_SampleRate"] = fps_lobby
            tt["m_Bounds"] = {"m_Center": {"x": 56.0, "y": 18.0, "z": -8.0}, "m_Extent": {"x": 65.0, "y": 30.0, "z": 25.0}}
            o.save_typetree(tt)
            print(f"  Built Camera-Synced 3-Act 'city_action' (dur={act_dur:.2f}s, rot_curves={len(r_a)+len(ff_rot_a)}, db_auto_enable=5.47s)")

    # 3. Prune orphaned donor high SMRs, old DynamicBones, and unreferenced donor Materials & Textures
    referenced_mat_pids: set[int] = set()
    referenced_tex_pids: set[int] = set()
    for pid, o in sf.objects.items():
        if pid in removed_pids or pid in created_pids:
            continue
        if o.type.name in ("MeshRenderer", "SkinnedMeshRenderer", "ParticleSystemRenderer"):
            tt = o.read_typetree()
            for m in tt.get("m_Materials", []):
                if m["m_FileID"] == 0 and m["m_PathID"] != 0:
                    referenced_mat_pids.add(m["m_PathID"])
    for mpid in list(referenced_mat_pids):
        if mpid in sf.objects and mpid not in created_pids:
            mtt = sf.objects[mpid].read_typetree()
            for _, tv in mtt["m_SavedProperties"]["m_TexEnvs"]:
                tp = tv["m_Texture"]
                if tp["m_FileID"] == 0 and tp["m_PathID"] != 0:
                    referenced_tex_pids.add(tp["m_PathID"])

    pruned_extra = 0
    for pid in list(sf.objects.keys()):
        if pid in removed_pids:
            sf.objects.pop(pid, None)
        elif pid in donor_mat_pids and pid not in referenced_mat_pids:
            sf.objects.pop(pid, None)
            pruned_extra += 1
        elif pid in donor_tex_pids and pid not in referenced_tex_pids:
            sf.objects.pop(pid, None)
            pruned_extra += 1
    print(f"  Pruned {len(removed_pids)} old donor SMR/DB objs + {pruned_extra} unused donor Materials/Textures")

    # Update AssetBundle preload table & unique CAB hash
    all_pids = sorted(pid for pid in sf.objects.keys() if pid != ab_obj.path_id)
    preload_table = [{"m_FileID": 0, "m_PathID": pid} for pid in all_pids] + donor_ext_preloads
    ab_tt["m_PreloadTable"] = preload_table
    ab_tt["m_Container"] = [
        ("assets/art/prefabs/hero/84_zeo/hero_zeo_skin_high_add.prefab", {
            "preloadIndex": 0,
            "preloadSize": len(preload_table),
            "asset": {"m_FileID": 0, "m_PathID": outer_go_pid},
        })
    ]
    ab_obj.save_typetree(ab_tt)

    new_cab = "CAB-" + hashlib.md5(b"ling_edras_light_hero_zeo_skin_high_add_v3_6_f3b").hexdigest()
    old_cab = next(k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS"))
    bf.files[new_cab] = bf.files.pop(old_cab)
    for rk in list(bf.files.keys()):
        if rk.endswith(".resS"):
            need_ress = False
            for pid, o in sf.objects.items():
                if pid in created_pids:
                    continue
                if o.type.name == "Texture2D":
                    sd = o.read_typetree().get("m_StreamData", {})
                    if sd.get("size", 0) > 0 and rk in sd.get("path", ""):
                        need_ress = True
                        break
            if need_ress:
                new_ress = f"{new_cab}.resS"
                bf.files[new_ress] = bf.files.pop(rk)
                for pid, o in sf.objects.items():
                    if pid in created_pids:
                        continue
                    if o.type.name == "Texture2D":
                        ttt = o.read_typetree()
                        sd = ttt.get("m_StreamData", {})
                        if sd.get("size", 0) > 0 and old_cab in sd.get("path", ""):
                            sd["path"] = sd["path"].replace(old_cab, new_cab)
                            o.save_typetree(ttt)
            else:
                del bf.files[rk]

    OUT_H_DIR.mkdir(parents=True, exist_ok=True)
    out_high = OUT_H_DIR / "hero_zeo_skin_high_add.unity3d"
    raw = bf.save(packer="lz4")
    out_high.write_bytes(raw)
    print(f"  Saved {out_high} ({len(raw):,} bytes, CAB={new_cab})")

    # ==========================================================================
    # RIGOROUS POST-BUILD VERIFICATION (0 dangling, 14 DynamicBones, 0 seam error!)
    # ==========================================================================
    env2 = UnityPy.load(str(out_high))
    bf2 = next(iter(env2.files.values()))
    sf2 = [f for f in bf2.files.values() if hasattr(f, "objects")][0]
    pids2 = set(sf2.objects.keys())
    smrs2 = [o for o in sf2.objects.values() if o.type.name == "SkinnedMeshRenderer"]
    go_tt2 = {pid: o.read_typetree() for pid, o in sf2.objects.items() if o.type.name == "GameObject"}
    tr_tt2 = {pid: o.read_typetree() for pid, o in sf2.objects.items() if o.type.name == "Transform"}

    # Build exact path map from Animation component root GO
    anim_go_pid = next(o.read_typetree()["m_GameObject"]["m_PathID"] for o in sf2.objects.values() if o.type.name == "Animation")
    anim_tr_pid = next(c["component"]["m_PathID"] for c in go_tt2[anim_go_pid]["m_Component"] if c["component"]["m_PathID"] in tr_tt2)
    valid_rel_paths: set[str] = set()
    go_by_rel_path: dict[str, int] = {}
    def walk_verify(tpid: int, pfx: str = ""):
        for ch in tr_tt2[tpid]["m_Children"]:
            cp = ch["m_PathID"]
            gp = tr_tt2[cp]["m_GameObject"]["m_PathID"]
            nm = go_tt2[gp]["m_Name"]
            rp = f"{pfx}/{nm}" if pfx else nm
            valid_rel_paths.add(rp)
            go_by_rel_path[rp] = gp
            walk_verify(cp, rp)
    walk_verify(anim_tr_pid)

    dangling = []
    db_count = 0
    for o in sf2.objects.values():
        tt = o.read_typetree()
        if o.type.name == "GameObject":
            for c in tt["m_Component"]:
                cp = c["component"]["m_PathID"]
                if cp != 0 and cp not in pids2:
                    dangling.append(("GO.comp", tt["m_Name"], cp))
        elif o.type.name == "SkinnedMeshRenderer":
            assert tt["m_Mesh"]["m_PathID"] in pids2
            assert tt["m_Enabled"] == 1
            for b in tt["m_Bones"]:
                assert b["m_PathID"] in pids2
            for m in tt["m_Materials"]:
                assert m["m_PathID"] in pids2
            m_sm = len(sf2.objects[tt["m_Mesh"]["m_PathID"]].read_typetree()["m_SubMeshes"])
            assert len(tt["m_Materials"]) == m_sm
        elif o.type.name == "Material":
            for tk, tv in tt["m_SavedProperties"]["m_TexEnvs"]:
                tp = tv["m_Texture"]
                if tp["m_FileID"] == 0 and tp["m_PathID"] != 0 and tp["m_PathID"] not in pids2:
                    dangling.append(("Mat.tex", tt["m_Name"], tk, tp["m_PathID"]))
        elif o.type.name == "Texture2D":
            assert len(tt["image data"]) == tt["m_CompleteImageSize"] > 0
            assert tt["m_StreamData"]["size"] == 0
        elif o.type.name == "Mesh":
            nb = len(tt["m_BindPose"])
            if nb > 0:
                assert len(tt["m_BoneNameHashes"]) == nb
                assert len(tt["m_BonesAABB"]) == nb
        elif o.type.name == "MonoBehaviour":
            if "m_Damping" in tt and "m_Root" in tt:
                assert tt["m_Root"]["m_PathID"] in pids2, "DynamicBone dangling m_Root!"
                assert tt["m_GameObject"]["m_PathID"] in pids2, "DynamicBone dangling m_GameObject!"
                assert tt["m_Script"]["m_PathID"] in pids2, "DynamicBone dangling m_Script!"
                db_count += 1
            if "renderObject" in tt:
                for r in tt["renderObject"]:
                    assert r["m_PathID"] in pids2
                    assert sf2.objects[r["m_PathID"]].type.name == "GameObject"
        elif o.type.name == "AnimationClip":
            # Verify EVERY prefab curve path resolves cleanly & verify city_idle 100% uniform duration + 0 seam error!
            for k_list in ("m_PositionCurves", "m_RotationCurves", "m_ScaleCurves", "m_FloatCurves"):
                for c in tt[k_list]:
                    if not c["path"].startswith("cam/"):
                        assert c["path"] in valid_rel_paths, f"Missing AnimationClip path in {tt['m_Name']}: {c['path']}"
                    if tt["m_Name"] == "city_idle" and k_list != "m_FloatCurves":
                        kfs = c["curve"]["m_Curve"]
                        assert abs(kfs[-1]["time"] - 4.800) < 1e-3, f"city_idle duration mismatch on {c['path']}: {kfs[-1]['time']}"
                        v0, v1 = kfs[0]["value"], kfs[-1]["value"]
                        dv = max(abs(v0[ax] - v1[ax]) for ax in v0)
                        assert dv < 1e-3, f"city_idle seam value mismatch on {c['path']}: {dv}"
                        if len(kfs) >= 3:
                            s0, s1 = kfs[0]["outSlope"], kfs[-1]["inSlope"]
                            ds = max(abs(s0[ax] - s1[ax]) for ax in s0)
                            assert ds < 1e-2, f"city_idle seam slope mismatch on {c['path']}: {ds}"

    ext_used = set()
    def _walk_ext(x):
        if isinstance(x, dict):
            if "m_FileID" in x and "m_PathID" in x and len(x) == 2:
                if x["m_FileID"] != 0:
                    ext_used.add((x["m_FileID"], x["m_PathID"]))
                return
            for v in x.values():
                _walk_ext(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                _walk_ext(v)
    ab_tt2 = next(o.read_typetree() for o in sf2.objects.values() if o.type.name == "AssetBundle")
    for o in sf2.objects.values():
        if o.type.name != "AssetBundle":
            _walk_ext(o.read_typetree())
    ext_in_pt = {(pp["m_FileID"], pp["m_PathID"]) for pp in ab_tt2["m_PreloadTable"] if pp["m_FileID"] != 0}
    assert db_count == len(EDRAS_DYNAMIC_BONES), f"Expected {len(EDRAS_DYNAMIC_BONES)} DynamicBones, got {db_count}"
    assert len(smrs2) == 2, f"Expected 2 single-form TongShuai SMRs, got {len(smrs2)}"
    assert not (ext_used - ext_in_pt), f"Missing external PPtrs in lobby m_PreloadTable: {ext_used - ext_in_pt}"
    assert not dangling, f"Dangling PPtrs in lobby bundle: {dangling[:10]}"
    print(f"  VERIFIED {out_high.name}: 0 dangling, {db_count} DynamicBonesV2_New, 0 missing anim paths, 0.0000 city_idle seam error, size={len(raw)/1048576:.2f} MB")

    out_shadow = OUT_H_DIR / "hero_zeo_skin_shadow_high_add.unity3d"
    shutil.copy2(DONOR_SHADOW, out_shadow)
    print(f"  Copied {out_shadow.name} ({out_shadow.stat().st_size:,} bytes)")


if __name__ == "__main__":
    build_lobby_showcase()
