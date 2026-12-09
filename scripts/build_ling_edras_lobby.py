"""Build HD Single-Form Edras Light (TongShuai Golden Phoenix) Lobby Showcase (`hero_zeo_skin_high_add.unity3d`).

Donor: extracted_heroes/zeo_base/Art/android/h/hero_zeo_skin_high_add.unity3d (Unity 2019.4.33f1)
Upgrades (v3.0.0 Single-Form Light):
  - KuangBao fully removed: ONLY 2 HD Blender-remastered TongShuai SMRs (~25k tris + ~18k tris alpha),
    smooth weighted normals + MikkTSpace tangents, exact m_BoneNameHashes & m_BonesAABB.
  - Smooth porcelain-clean 1024px ETC2_RGBA8 diffuse + gentle normal map (_BumpScale=0.28) + neutralized
    warm ivory-gold studio lighting.
  - Fluid 30fps Legacy AnimationClips with Catmull-Rom tangents & hemisphere-aligned quaternions:
      * city_idle: serene 2.60s cyclic breathing loop with subtle chest/head sway.
      * city_action: pure Light-Form showcase (Born -> Spell3A sword raise -> Spell3B golden flourish -> Atk1 -> Idle)
        with smooth 5-frame crossfades between segments.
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
    build_unity2019_mesh_tt,
    build_unity2019_texture_tt,
    resample_edras_clip,
    synthesize_normal_map,
    upscale_hd_texture,
)

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT_DIR = BASE / "work/edras_extract"
DONOR_HIGH = BASE / "extracted_heroes/zeo_base/Art/android/h/hero_zeo_skin_high_add.unity3d"
DONOR_SHADOW = BASE / "extracted_heroes/zeo_base/Art/android/h/hero_zeo_skin_shadow_high_add.unity3d"
OUT_H_DIR = BASE / "skins/LingEdras/Art/android/h"


def _compute_catmull_slopes(times: list[float], vals: list[list[float]], cyclic: bool = False) -> list[list[float]]:
    """Compute smooth finite Catmull-Rom tangents (slopes) for each keyframe so Legacy motion is silky smooth."""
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


def dense_to_legacy_curves(
    bindings: list[tuple[str, int, int]],
    frames: list[list[float]],
    fps: float = 30.0,
    t_offset: float = 0.0,
    cyclic: bool = False,
) -> tuple[list[dict], list[dict], list[dict]]:
    """Convert dense sampled bone frames into smooth 30fps Legacy curves with Catmull-Rom tangents."""
    pos_curves = []
    rot_curves = []
    scl_curves = []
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
        # Skip completely constant scale=[1,1,1] tracks to keep clip compact & fast
        if attr == 3:
            if all(abs(v[0] - 1.0) < 1e-4 and abs(v[1] - 1.0) < 1e-4 and abs(v[2] - 1.0) < 1e-4 for v in seq):
                col += dim
                continue

        # Check if track is static (needs only 2 endpoints instead of 100 keyframes)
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
            # Ensure hemisphere continuity for quaternions (including cyclic seam!)
            if attr == 2:
                for fi in range(1, n_frames):
                    if sum(a * b for a, b in zip(seq[fi - 1], seq[fi])) < 0.0:
                        seq[fi] = [-x for x in seq[fi]]
                if cyclic and n_frames >= 2:
                    # Force exact loop closure so frame N-1 matches frame 0 seamlessly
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


def merge_legacy_curves(curve_lists: list[list[dict]], is_quat: bool = False) -> list[dict]:
    """Merge legacy curves with identical `path`, enforcing quaternion hemisphere continuity across segments."""
    by_path: dict[str, dict] = {}
    for clist in curve_lists:
        for entry in clist:
            p = entry["path"]
            if p not in by_path:
                by_path[p] = copy.deepcopy(entry)
            else:
                by_path[p]["curve"]["m_Curve"].extend(copy.deepcopy(entry["curve"]["m_Curve"]))
    for entry in by_path.values():
        kfs = sorted(entry["curve"]["m_Curve"], key=lambda k: k["time"])
        dedup = []
        for k in kfs:
            if not dedup or abs(k["time"] - dedup[-1]["time"]) > 1e-4:
                if is_quat and dedup:
                    prev = dedup[-1]["value"]
                    cur = k["value"]
                    dot = prev["x"]*cur["x"] + prev["y"]*cur["y"] + prev["z"]*cur["z"] + prev["w"]*cur["w"]
                    if dot < 0.0:
                        for f in ("x", "y", "z", "w"):
                            cur[f] = -cur[f]
                            k["inSlope"][f] = -k["inSlope"][f]
                            k["outSlope"][f] = -k["outSlope"][f]
                dedup.append(k)
        entry["curve"]["m_Curve"] = dedup
    return list(by_path.values())


def make_scale_toggle_curve(path: str, keyframes: list[tuple[float, float]]) -> dict:
    """Create a pure finite-slope Transform scale curve to toggle a form cleanly (zero `inf` slopes!)."""
    kfs = []
    z = [0.0, 0.0, 0.0]
    for t, sc in keyframes:
        kfs.append(make_kf_vec3(t, [sc, sc, sc], z, z))
    return {
        "curve": {
            "m_Curve": kfs,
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
    """Concatenate multiple resampled TongShuai clips with smooth quaternion SLERP crossfades.
    Uses the largest segment's binding set (full rig incl. hair/cape/sword) so no bones are ever dropped.
    """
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
            aligned0 = align_frames(b_seg, f_seg, default_pose)
            out_frames.extend(aligned0)
            continue
        aligned = align_frames(b_seg, f_seg, out_frames[-1])
        ov = min(blend_frames, len(out_frames), len(aligned))
        # Blend last `ov` frames of out_frames with first `ov` frames of aligned
        for k in range(ov):
            w = (k + 1) / (ov + 1)
            ra = out_frames[-ov + k]
            rb = aligned[k]
            blended = []
            col = 0
            for _, attr, _ in ref_bindings:
                if attr == 2:
                    q0 = ra[col:col + 4]
                    q1 = rb[col:col + 4]
                    if sum(x * y for x, y in zip(q0, q1)) < 0.0:
                        q1 = [-y for y in q1]
                    q = [q0[i] + (q1[i] - q0[i]) * w for i in range(4)]
                    ln = math.sqrt(sum(x * x for x in q))
                    blended.extend([x / ln for x in q] if ln > 1e-6 else [0.0, 0.0, 0.0, 1.0])
                    col += 4
                else:
                    blended.extend([ra[col + i] + (rb[col + i] - ra[col + i]) * w for i in range(3)])
                    col += 3
            out_frames[-ov + k] = blended
        out_frames.extend(aligned[ov:])

    return ref_bindings, out_frames


def build_lobby_showcase():
    print("\n=== Building HD Single-Form Light Lobby Showcase hero_zeo_skin_high_add.unity3d ===")
    rig_ts = json.loads((EXTRACT_DIR / "tongshuai/rig.json").read_text())
    meshes_ts = {
        s["name"]: json.loads((EXTRACT_DIR / f"tongshuai/meshes_hd/{s['name']}.json").read_text())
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
    # CRITICAL: Preserve ALL external (m_FileID != 0) shader preload entries from donor m_PreloadTable!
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

    # 2. Remove ALL 7 donor DynamicBone MonoBehaviours on unused donor Bip001 (eliminates idle physics/crash risk!)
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
    print(f"  Removed {db_removed} orphaned donor DynamicBone MonoBehaviours")

    # Neutral fallback maps + preserve MLBB's genuine `3S` skin SSS LUT texture embedded cleanly (no .resS needed!)
    flat_normal_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_lobby_flat_n", Image.new("RGBA", (16, 16), (128, 128, 255, 255)), color_space=0))
    black_tex_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_lobby_black", Image.new("RGBA", (16, 16), (0, 0, 0, 255)), color_space=1))
    lut_src = next((o for o in sf.objects.values() if o.type.name == "Texture2D" and o.read().m_Name == "3S"), None)
    if lut_src is not None:
        lut_tex_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_lobby_3s_lut", lut_src.read().image.convert("RGBA"), TextureFormat.ETC2_RGB, color_space=1, aniso=1))
    else:
        lut_tex_pid = black_tex_pid

    def make_lobby_mat(form_key: str, smr_name: str, mdata: dict) -> int:
        tex_dict = mdata["materials"][0]["textures"] if mdata["materials"] else {}
        safe = f"lobby_{form_key}_{smr_name}".replace(" ", "_").replace("(", "").replace(")", "")
        mtt = copy.deepcopy(tmpl_mat_body.read_typetree())
        mtt["m_Name"] = f"mat_{safe}"

        main_pid = black_tex_pid
        norm_pid = flat_normal_pid
        if "_MainTex" in tex_dict:
            src_im = Image.open(tex_dict["_MainTex"]["file"]).convert("RGBA")
            # Smooth porcelain-clean HD remaster (256 -> 1024) + hardware ETC2_RGBA8 (zero grainy roughness!)
            hd_im = upscale_hd_texture(src_im, (1024, 1024), sharpen_percent=78)
            main_tt = build_unity2019_texture_tt(
                tmpl_tex.read_typetree(), f"tex_{safe}_d", hd_im,
                target_format=TextureFormat.ETC2_RGBA8, color_space=1, aniso=4,
            )
            main_pid = add_obj(tmpl_tex, main_tt)

            # Gentle smooth 512x512 tangent-space normal map (Linear color_space=0, strength=0.45 -> no orange peel!)
            norm_im = synthesize_normal_map(hd_im.resize((512, 512), Image.LANCZOS), strength=0.45)
            norm_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_n", norm_im,
                    target_format=TextureFormat.ETC2_RGB, color_space=0, aniso=2,
                ),
            )

        # _Metal_Rough_Skin: MLBB expects (R=Metallic, G=Roughness, B=Skin SSS); AoV has R=Roughness, G=Metallic
        ms_file = tex_dict.get("_MetalSmoothTex", {}).get("file")
        if ms_file and Path(ms_file).exists():
            ms = Image.open(ms_file).convert("RGBA").resize((512, 512), Image.LANCZOS)
            aov_rough, aov_metal, _, _ = ms.split()
            ml_metal = aov_metal.point(lambda p: int(p * 0.70))
            ml_rough = aov_rough.point(lambda p: max(85, min(245, p)))
            ml_skin = Image.new("L", (512, 512), 20)
            mrs = Image.merge("RGBA", (ml_metal, ml_rough, ml_skin, Image.new("L", (512, 512), 255)))
            mrs_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_mrs", mrs,
                    target_format=TextureFormat.ETC2_RGB, color_space=1, aniso=2,
                ),
            )
        else:
            mrs_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(tmpl_tex.read_typetree(), f"tex_{safe}_mrs", Image.new("RGBA", (16, 16), (20, 195, 20, 255))),
            )

        # _AO_Em_Sanshe (R=AO 255, G=subtle emissive, B=Sanshe/ambient fill 242)
        lt_file = tex_dict.get("_LightTex", {}).get("file")
        if lt_file and Path(lt_file).exists():
            lt = Image.open(lt_file).convert("L").resize((512, 512), Image.LANCZOS)
            aoe = Image.merge("RGBA", (Image.new("L", (512, 512), 255), lt.point(lambda p: int(p * 0.32)), Image.new("L", (512, 512), 242), Image.new("L", (512, 512), 255)))
            aoe_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_aoe", aoe,
                    target_format=TextureFormat.ETC2_RGB, color_space=1, aniso=2,
                ),
            )
        else:
            aoe_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(tmpl_tex.read_typetree(), f"tex_{safe}_aoe", Image.new("RGBA", (16, 16), (255, 16, 242, 255))),
            )

        new_tex_envs = []
        for tk, tv in mtt["m_SavedProperties"]["m_TexEnvs"]:
            tv = copy.deepcopy(tv)
            if tk == "_MainTex":
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": main_pid}
            elif tk == "_Normal":
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": norm_pid}
            elif tk == "_Metal_Rough_Skin":
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": mrs_pid}
            elif tk == "_AO_Em_Sanshe":
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": aoe_pid}
            elif tk in ("_EmissionTex", "_Laser_Mask", "_LaserRamp"):
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": black_tex_pid}
            elif tk == "_LutTex":
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": lut_tex_pid}
            new_tex_envs.append((tk, tv))
        mtt["m_SavedProperties"]["m_TexEnvs"] = new_tex_envs

        # Balanced studio Lobby PBR lighting (neutralizes donor Ling's cyan/blue/purple color tints!)
        float_overrides = {
            "_ShadowIntensity": 0.68,
            "_Metal_Intensity": 0.80,
            "_Rough_Intensity": 1.0,
            "_Cube_Intensity": 0.78,
            "_Skin_Intensity": 0.78,
            "_Intensity": 1.06,
            "_BumpScale": 0.28,
            "_AO_Intensity": 0.85,
            "_Anti3S_Intensity": 0.35,
            "_LaserRamp_Intensity": 0.0,
            "_LG_ON": 0.0,
        }
        mtt["m_SavedProperties"]["m_Floats"] = [
            (fk, float_overrides.get(fk, fv)) for fk, fv in mtt["m_SavedProperties"]["m_Floats"]
        ]
        is_ts = (form_key == "tongshuai")
        color_overrides = {
            "_Shadow_Color": {"r": 0.50, "g": 0.43, "b": 0.41, "a": 1.0},
            "_Ambient_Color": {"r": 0.96, "g": 0.95, "b": 0.94, "a": 1.0},
            "_DirectionalLight_Color": {"r": 1.0, "g": 0.97, "b": 0.92, "a": 1.0},
            "_Anti3S_Color": {"r": 0.96, "g": 0.90, "b": 0.82, "a": 1.0} if is_ts else {"r": 0.88, "g": 0.72, "b": 0.75, "a": 1.0},
            "_SilkSpecColor": {"r": 0.96, "g": 0.88, "b": 0.70, "a": 1.0} if is_ts else {"r": 0.90, "g": 0.48, "b": 0.50, "a": 1.0},
            "_Sanshe_color": {"r": 0.36, "g": 0.34, "b": 0.32, "a": 1.0},
            "_Sanshe2_color": {"r": 0.95, "g": 0.84, "b": 0.70, "a": 1.0} if is_ts else {"r": 0.88, "g": 0.65, "b": 0.68, "a": 1.0},
            "_ScatterCol": {"r": 0.82, "g": 0.45, "b": 0.36, "a": 1.0},
        }
        mtt["m_SavedProperties"]["m_Colors"] = [
            (ck, color_overrides.get(ck, cv)) for ck, cv in mtt["m_SavedProperties"]["m_Colors"]
        ]
        return add_obj(tmpl_mat_body, mtt)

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
                mesh_pid = add_obj(tmpl_mesh, build_unity2019_mesh_tt(tmpl_mesh.read_typetree(), f"mesh_{safe_name}", mdata, bnames, rb_name))
                mat_pid = make_lobby_mat(form_key, smr_name, mdata)

                smr_tt = copy.deepcopy(tmpl_smr.read_typetree())
                smr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
                # Keep ALL SMRs enabled=1 so MLBB Hero Viewer ObjectOption.renderObject never hits a disabled SMR!
                smr_tt["m_Enabled"] = 1
                smr_tt["m_Materials"] = [{"m_FileID": 0, "m_PathID": mat_pid}]
                smr_tt["m_Mesh"] = {"m_FileID": 0, "m_PathID": mesh_pid}
                smr_tt["m_Bones"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[btp]} for btp in mdata["bone_t_pids"]]
                smr_tt["m_RootBone"] = {"m_FileID": 0, "m_PathID": old_to_new_tr[rb]} if rb in old_to_new_tr else {"m_FileID": 0, "m_PathID": old_to_new_tr[old_root_pid]}
                smr_tt["m_AABB"] = {"m_Center": {"x": 0.0, "y": 1.0, "z": 0.0}, "m_Extent": {"x": 8.0, "y": 8.0, "z": 8.0}}
                smr_tt["m_UpdateWhenOffscreen"] = True
                smr_pid = add_obj(tmpl_smr, smr_tt)
                comps.append({"component": {"m_FileID": 0, "m_PathID": smr_pid}})
                # CRITICAL: MLBB ObjectOption.renderObject expects GameObject PathIDs (NOT SkinnedMeshRenderer)!
                created_go_pids.append(go_pid)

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

        return old_to_new_tr[old_root_pid], created_go_pids

    ts_tr, ts_go_pids = build_lobby_form("tongshuai", "Form_TongShuai", rig_ts, meshes_ts, init_scale=0.94)

    kept_children.append({"m_FileID": 0, "m_PathID": ts_tr})
    inner_tr_tt["m_Children"] = kept_children
    sf.objects[inner_tr_pid].save_typetree(inner_tr_tt)

    # Update ObjectOption.renderObject with GameObject PathIDs (fixes Hero Viewer & Char Selection SEGV_ACCERR!)
    for o in sf.objects.values():
        if o.type.name == "MonoBehaviour":
            tt = o.read_typetree()
            if "renderObject" in tt:
                tt["renderObject"] = [{"m_FileID": 0, "m_PathID": pid} for pid in ts_go_pids]
                o.save_typetree(tt)
                break

    # Build Fluid 30fps Catmull-Rom Legacy AnimationClips (`city_action` & `city_idle`)
    fps_lobby = 30.0
    for o in sf.objects.values():
        if o.type.name != "AnimationClip":
            continue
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
            # Serene 2.60s breathing cadence @ 30fps with subtle organic chest/spine/head breathing sway
            dur = 2.600
            b_idle, f_idle = resample_edras_clip(clips_ts["Idle"], "Form_TongShuai", dur, fps_lobby)
            # Apply gentle sinusoidal breathing lift on Spine1 & slight head counter-balance for natural Lobby feel
            def _qmul(a, b):
                ax, ay, az, aw = a
                bx, by, bz, bw = b
                return [
                    aw*bx + ax*bw + ay*bz - az*by,
                    aw*by - ax*bz + ay*bw + az*bx,
                    aw*bz + ax*by - ay*bx + az*bw,
                    aw*bw - ax*bx - ay*by - az*bz,
                ]
            n_f = len(f_idle)
            col_c = 0
            breath_targets = {}
            for rp, attr, tid in b_idle:
                dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
                if tid == 4 and attr == 2:
                    if rp.endswith("Bip001 Spine1"):
                        breath_targets[col_c] = (0.022, 0.0)   # subtle chest expansion pitch
                    elif rp.endswith("Bip001 Head"):
                        breath_targets[col_c] = (-0.014, 0.25) # gentle stabilizing head sway
                col_c += dim
            for fi in range(n_f):
                u = fi / (n_f - 1) if n_f > 1 else 0.0
                for c0, (amp, phase) in breath_targets.items():
                    ang = amp * math.sin(2.0 * math.pi * (u + phase))
                    dq = [0.0, 0.0, math.sin(ang * 0.5), math.cos(ang * 0.5)]
                    q_new = _qmul(f_idle[fi][c0:c0 + 4], dq)
                    ln = math.sqrt(sum(v*v for v in q_new))
                    if ln > 1e-6:
                        q_new = [v / ln for v in q_new]
                    f_idle[fi][c0:c0 + 4] = q_new

            p_c, r_c, s_c = dense_to_legacy_curves(b_idle, f_idle, fps_lobby, 0.0, cyclic=True)

            s_const = [
                make_scale_toggle_curve("Form_TongShuai", [(0.0, 0.94), (dur, 0.94)]),
            ]
            tt["m_PositionCurves"] = cam_pos + p_c
            tt["m_RotationCurves"] = cam_rot + r_c
            tt["m_ScaleCurves"] = cam_scl + s_c + s_const
            tt["m_FloatCurves"] = cam_flt
            tt["m_SampleRate"] = fps_lobby
            tt["m_WrapMode"] = 2
            tt["m_Bounds"] = {"m_Center": {"x": 0.0, "y": 1.0, "z": 0.0}, "m_Extent": {"x": 2.5, "y": 2.5, "z": 2.5}}
            o.save_typetree(tt)
            print(f"  Built Fluid 30fps Lobby breathing clip 'city_idle' (dur={dur:.2f}s, curves={len(r_c)})")

        elif cname == "city_action":
            # Synchronized 3-Act Lobby Entrance @ 30fps aligned 1:1 with MLBB's entrance camera & cliff/sky stage!
            # Read donor Ling Bip001 world trajectory from city_action so Edras stays framed on the cliff/sky stage
            # (X≈113..108, Y≈5.5..33) for 0.00..5.333s and snaps cleanly onto the Hero Viewer pedestal (0,0,0) on the
            # exact 5.333s -> 5.367s camera cut!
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
                    k0 = donor_bip_kfs[ki]
                    k1 = donor_bip_kfs[ki + 1]
                    if k0["time"] <= t_sec <= k1["time"]:
                        dt = max(1e-5, k1["time"] - k0["time"])
                        a = (t_sec - k0["time"]) / dt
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
            cut_frame = int(round(5.367 * fps_lobby))  # Exact 5.333s -> 5.367s camera cut!

            # Act 1 + Act 2 (frames 0..cut_frame-1, cliff & sky flight): Authentic Edras Home showcase -> KIdle_TIdle_End spin -> Spell3B descent!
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

            # Act 3 (frames cut_frame..n_total-1, Hero Viewer pedestal): Authentic Edras Born sky-landing -> Rest levitating sword poise -> Idle[0] handoff!
            n_ped = max(12, n_total - cut_frame)
            dur_ped = (n_ped - 1) / fps_lobby
            dur_land = min(1.05, dur_ped * 0.40)
            dur_flr = min(1.15, dur_ped * 0.44)
            dur_hand = max(0.45, dur_ped - dur_land - dur_flr + 10.0 / fps_lobby)
            # Final segment ends strictly on Idle frame 0 so handoff to city_idle has 0 snap!
            b_ped, f_ped = concat_blended_segments([
                resample_edras_clip(clips_ts["Born"], "Form_TongShuai", dur_land, fps_lobby, None, 0.94, 0.29, 0.78),
                resample_edras_clip(clips_ts["Rest"], "Form_TongShuai", dur_flr,  fps_lobby, None, 0.94, 0.04, 0.48),
                resample_edras_clip(clips_ts["Idle"], "Form_TongShuai", dur_hand, fps_lobby, None, 0.94, 0.00, 0.02),
            ], blend_frames=5)
            # Align pedestal frames to sky binding order (zero crossfade across the hard camera cut!)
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
            # Smoothly converge final 6 frames onto exact Idle frame 0 pose for seamless city_idle loop start!
            b_i0, f_i0 = resample_edras_clip(clips_ts["Idle"], "Form_TongShuai", 0.1, fps_lobby, None, 0.94, 0.0, 0.001)
            idle0_row = _align_to(b_i0, [f_i0[0]], b_act, f_ped_al[-1])[0]
            tail_n = min(6, len(f_ped_al))
            for k in range(tail_n):
                w = (k + 1) / tail_n
                ra = f_ped_al[-tail_n + k]
                bl = []
                col = 0
                for _, attr, _ in b_act:
                    if attr == 2:
                        q0 = ra[col:col + 4]
                        q1 = idle0_row[col:col + 4]
                        if sum(x * y for x, y in zip(q0, q1)) < 0.0:
                            q1 = [-y for y in q1]
                        q = [q0[m] + (q1[m] - q0[m]) * w for m in range(4)]
                        ln = math.sqrt(sum(x * x for x in q))
                        bl.extend([x / ln for x in q] if ln > 1e-6 else [0.0, 0.0, 0.0, 1.0])
                        col += 4
                    else:
                        bl.extend([ra[col + m] + (idle0_row[col + m] - ra[col + m]) * w for m in range(3)])
                        col += 3
                f_ped_al[-tail_n + k] = bl

            f_act = f_sky_al + f_ped_al
            act_dur = (len(f_act) - 1) / fps_lobby
            p_a, r_a, s_a = dense_to_legacy_curves(b_act, f_act, fps_lobby, 0.0, cyclic=False)

            # Build Form_TongShuai root position curve tracking donor Ling's cliff/sky entrance path
            # with clean zero-slope 1-frame step on the exact 5.333s -> 5.367s camera cut!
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
            # Zero tangent slopes right across the hard camera cut (frames cut_frame-1 & cut_frame) to prevent 108m overshoot!
            for idx_cut in (max(0, cut_frame - 2), max(0, cut_frame - 1), min(len(root_slopes) - 1, cut_frame), min(len(root_slopes) - 1, cut_frame + 1)):
                root_slopes[idx_cut] = z_slp
            root_pos_curve = {
                "curve": {
                    "m_Curve": [make_kf_vec3(t, v, s, s) for t, v, s in zip(root_times, root_vals, root_slopes)],
                    "m_PreInfinity": 2,
                    "m_PostInfinity": 2,
                    "m_RotationOrder": 4,
                },
                "path": "Form_TongShuai",
            }
            s_const = [make_scale_toggle_curve("Form_TongShuai", [(0.0, 0.94), (max(total_t, act_dur), 0.94)])]

            tt["m_PositionCurves"] = cam_pos + [root_pos_curve] + p_a
            tt["m_RotationCurves"] = cam_rot + r_a
            tt["m_ScaleCurves"] = cam_scl + s_a + s_const
            tt["m_FloatCurves"] = cam_flt  # Only donor camera FOV/nearClip curves
            tt["m_SampleRate"] = fps_lobby
            tt["m_Bounds"] = {"m_Center": {"x": 56.0, "y": 18.0, "z": -8.0}, "m_Extent": {"x": 65.0, "y": 30.0, "z": 25.0}}
            o.save_typetree(tt)
            print(f"  Built Camera-Synced 3-Act Lobby clip 'city_action' (dur={act_dur:.2f}s, cut={cut_frame/fps_lobby:.2f}s, curves={len(r_a)})")

    # 3. Prune orphaned donor high SMRs, DynamicBones, AND unreferenced donor Materials & Textures!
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
    print(f"  Pruned {len(removed_pids)} donor SMR/DB objs + {pruned_extra} unused donor Materials/Textures")

    # Update AssetBundle preload table (preserve ALL donor external m_FileID != 0 entries!) & unique CAB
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

    new_cab = "CAB-" + hashlib.md5(b"ling_edras_light_hero_zeo_skin_high_add_v3_3").hexdigest()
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

    # Verify reload + 0 dangling PPtrs + ALL ASTC/RGBA32 textures intact!
    env2 = UnityPy.load(str(out_high))
    bf2 = next(iter(env2.files.values()))
    sf2 = [f for f in bf2.files.values() if hasattr(f, "objects")][0]
    pids2 = set(sf2.objects.keys())
    smrs2 = [o for o in sf2.objects.values() if o.type.name == "SkinnedMeshRenderer"]
    dangling = []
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
            assert "m_Damping" not in tt, "DynamicBone should be removed!"
            if "renderObject" in tt:
                for r in tt["renderObject"]:
                    assert r["m_PathID"] in pids2
                    assert sf2.objects[r["m_PathID"]].type.name == "GameObject", f"Lobby renderObject MUST be GameObject, got {sf2.objects[r['m_PathID']].type.name}"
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
    assert len(smrs2) == 2, f"Expected 2 single-form TongShuai SMRs, got {len(smrs2)}"
    assert not (ext_used - ext_in_pt), f"Missing external PPtrs in lobby m_PreloadTable: {ext_used - ext_in_pt}"
    assert not dangling, f"Dangling PPtrs in lobby bundle: {dangling[:10]}"
    print(f"  VERIFIED {out_high.name}: 0 dangling, ext_preload={len(ext_in_pt)}, SMRs={len(smrs2)}, total_objs={len(pids2)}, size={len(raw)/1048576:.2f} MB")

    out_shadow = OUT_H_DIR / "hero_zeo_skin_shadow_high_add.unity3d"
    shutil.copy2(DONOR_SHADOW, out_shadow)
    print(f"  Copied {out_shadow.name} ({out_shadow.stat().st_size:,} bytes)")


if __name__ == "__main__":
    build_lobby_showcase()
