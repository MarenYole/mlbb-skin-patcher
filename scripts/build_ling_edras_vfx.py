"""Build Complete Single-Form Edras Light (Golden Phoenix & Chinese Ink-Wash) VFX Suite for MLBB Ling (zeo).

Ports REAL Edras 3D VFX meshes & textures (from 595_lixin_battle_base + CAB-raw_mat) onto MLBB's
native VFX runtime (ParticleSystem Billboard/Mesh + native shadervariants Additive & AlphaBlend shaders):
  - Ult 4 Ground Tempest Blades (Zeo_skill03_zhaohuan / xishou): Real Edras Golden Vortex Cone (feng) +
    Spinning Spiral Rings (xuanzhuan) + 3D Ink Mountain Base (shan/obj02) + Ink Pool + Golden Feathers!
  - Ult Channel / Mid-Air / Slam (Zeo_skill03_yujingkuang / daozhen / luodi): Black-White Ink Lotus Ring
    (kuosan01) + 3D Golden Phoenix Wings (50704_LiXinchibang_Mid) & Golden Phoenix (1314_guangxin_FengHuang_mid)
    + Explosive Ink-Lotus & Wing Burst Slam (kuosan_moshui + Ef_chibang)!
  - Skill 2 Dash & Crit Thrust (Zeo_skill02_weiyi01 / ci / hit, Zeo_attack_ci): Straight-Line Golden-Ink
    Energy Corridor (lujing) + Soaring 3D Golden Phoenix (1314_guangxin_FengHuang_mid) + Ink Splatter!
  - Skill 1 Wall Leap & Skill 2 Wall Dive (Zeo_skill01_*, Zeo_skill02_luodi*): Ink-Lotus Takeoff + Perched
    Phoenix Afterimage + Golden Feather Trail + Sweeping Phoenix-Wing Arc & Ink-Lotus Wall Slam!
  - Basic Attacks, Passive, Aura, & Lobby VFX (Zeo_attack01-03, Zeo_beidong_*, Zeo_chagnzhu, zeo_cityaction_*):
    Real Edras Black-Ink + Gold Sword Crescents (dg01_1_he, dg04, dg_yumao02) & Floating Wutong Leaves (yezi)!
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path

import UnityPy
from PIL import Image
from UnityPy.enums import TextureFormat

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_ling_edras_battle import build_unity2019_mesh_tt, build_unity2019_texture_tt, resample_edras_clip
from build_ling_edras_lobby import dense_to_legacy_curves

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
SRC_SKIN09 = BASE / "extracted_heroes/zeo_skin09/Art/android"
SRC_BASE = BASE / "extracted_heroes/zeo_base/Art/android"
VFX_EXTRACT = BASE / "work/edras_extract/tongshuai/vfx"
OUT_ROOT = BASE / "skins/LingEdras/Art/android"

# Exact Reference Video Palette: Pale Champagne-Gold, Luminous Ivory-Gold, & Chinese Sumi-e Ink (ZERO Red/Orange/Pink/Cyan!)
GOLD_CORE     = (1.00, 0.98, 0.88)  # Luminous Ivory-Gold Core
GOLD_BRIGHT   = (1.00, 0.93, 0.58)  # Signature Pale Champagne-Gold (from Videos 1/2/3 & Ref Image)
GOLD_IMPERIAL = (0.96, 0.86, 0.46)  # Warm Sun-Gold Accent (high G/R=0.90 -> never orange-red!)
GOLD_WHITE    = (1.00, 0.99, 0.92)  # Crisp Warm White-Gold
INK_BLACK     = (0.04, 0.05, 0.08)  # Deep Calligraphic Sumi-e Ink
INK_CHARCOAL  = (0.14, 0.16, 0.22)  # Cool Chinese Ink-Wash Slate (mountain shadows & mist)

MLBB_VFX_SHADER_CAB = "archive:/cab-f2f459222c9238e5954e6e42f2874ba6/cab-f2f459222c9238e5954e6e42f2874ba6"
# Verified directly from device ShaderVariants.unity3d (CAB-f2f459222c9238e5954e6e42f2874ba6):
#   - 5461057299024174181   = <effect>_ML/Additive_ML   (kw='', Cull Off, ZWrite Off, Blend One One)
#   - -3385657282414560816  = <effect>_ML/Blended_ML    (kw='', Cull Off, ZWrite Off, Blend SrcAlpha OneMinusSrcAlpha)
#   - -9168885531825958790  = <effect>_ML/AdditiveUV_ML (kw='', Cull Off, ZWrite Off, Blend SrcAlpha One, GPU _Uspeed/_Vspeed!)
#   - -8431992632463891829  = <effect>_ML/BlendedUV_ML  (kw='', Cull Off, ZWrite Off, Blend SrcAlpha OneMinusSrcAlpha, GPU _Uspeed/_Vspeed!)
# Zero dissolve NaN traps, zero CustomData vertex stream dependencies, 100% precompiled in ShaderVariants!
MLBB_SHADER_ADDITIVE_PID    = 5461057299024174181
MLBB_SHADER_BLENDED_PID     = -3385657282414560816
MLBB_SHADER_ADDITIVE_UV_PID = -9168885531825958790
MLBB_SHADER_BLENDED_UV_PID  = -8431992632463891829
ALLOWED_INJECTED_SHADERS = {
    MLBB_SHADER_ADDITIVE_PID,
    MLBB_SHADER_BLENDED_PID,
    MLBB_SHADER_ADDITIVE_UV_PID,
    MLBB_SHADER_BLENDED_UV_PID,
}
SRC_SKIN06 = BASE / "extracted_heroes/zeo_skin06/Art/android"

SKIN09_SUFFIX_RE = re.compile(r"_skin09(?:_add)?(\.unity3d)$", re.IGNORECASE)
SKIN09_NAME_RE = re.compile(r"_skin09(?:_add)?$", re.IGNORECASE)


def map_vfx_target_name(filename: str) -> str:
    return SKIN09_SUFFIX_RE.sub(r"\1", filename)


# ---------------------------------------------------------------------------
# Load reusable Unity 2019.4.33f1 VFX templates once from zeo_skin09
# ---------------------------------------------------------------------------
class VfxTemplates:
    def __init__(self):
        env_luodi = UnityPy.load(str(SRC_SKIN09 / "z/Zeo_skill02_luodi_skin09_add.unity3d"))
        sf_l = [f for f in next(iter(env_luodi.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_go = next(o for o in sf_l.objects.values() if o.type.name == "GameObject")
        self.tmpl_tr = next(o for o in sf_l.objects.values() if o.type.name == "Transform")
        self.tmpl_tex = next(o for o in sf_l.objects.values() if o.type.name == "Texture2D")
        self.tmpl_tex_tt = self.tmpl_tex.read_typetree()
        self.tmpl_go_tt = self.tmpl_go.read_typetree()
        self.tmpl_tr_tt = self.tmpl_tr.read_typetree()

        # Pure compiled <effect>_ML/Additive_ML (kw='', 1-tex _Diffuse, double-sided, Blend One One) from zeo_base!
        env_add = UnityPy.load(str(SRC_BASE / "z/Zeo_skill03_zhaohuan.unity3d"))
        sf_add = [f for f in next(iter(env_add.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_mat_add = next(
            o for o in sf_add.objects.values()
            if o.type.name == "Material" and o.read_typetree()["m_Name"] == "FX_M_84_cjp_14"
        )
        self.tmpl_mat_add_tt = self.tmpl_mat_add.read_typetree()

        # Pure compiled <effect>_ML/Blended_ML (kw='', 1-tex _Diffuse, double-sided, Blend SrcAlpha OneMinusSrcAlpha) from zeo_skin06!
        env_bld = UnityPy.load(str(SRC_SKIN06 / "z/Zeo_attack_hit_skin06_add.unity3d"))
        sf_bld = [f for f in next(iter(env_bld.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_mat_bld = next(
            o for o in sf_bld.objects.values()
            if o.type.name == "Material" and o.read_typetree()["m_Name"] == "FX_M_84_skin06_KYM_2"
        )
        self.tmpl_mat_bld_tt = self.tmpl_mat_bld.read_typetree()

        # Real GPU UV-scrolling <effect>_ML/AdditiveUV_ML (kw='', _diffuse + _mask + _Uspeed/_Vspeed) from zeo_base!
        env_auv = UnityPy.load(str(SRC_BASE / "z/zeo_cityaction_body_add.unity3d"))
        sf_auv = [f for f in next(iter(env_auv.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_mat_adduv = next(
            o for o in sf_auv.objects.values()
            if o.type.name == "Material" and o.read_typetree()["m_Name"] == "FX_M_CA_Zeo_34"
        )
        self.tmpl_mat_adduv_tt = self.tmpl_mat_adduv.read_typetree()

        # Real GPU UV-scrolling <effect>_ML/BlendedUV_ML (kw='', _Diffuse + _Mask + _Uspeed/_Vspeed) from zeo_base!
        env_buv = UnityPy.load(str(SRC_BASE / "z/Zeo_skill03_yujingkuang.unity3d"))
        sf_buv = [f for f in next(iter(env_buv.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_mat_blduv = next(
            o for o in sf_buv.objects.values()
            if o.type.name == "Material" and o.read_typetree()["m_Name"] == "FX_M_84_cjp_16"
        )
        self.tmpl_mat_blduv_tt = self.tmpl_mat_blduv.read_typetree()

        # Native MLBB VFX SkinnedMeshRenderer + Legacy Animation templates from Zeo_skill01_tiao02_skin09_add!
        env_t2 = UnityPy.load(str(SRC_SKIN09 / "z/Zeo_skill01_tiao02_skin09_add.unity3d"))
        sf_t2 = [f for f in next(iter(env_t2.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_smr = next(o for o in sf_t2.objects.values() if o.type.name == "SkinnedMeshRenderer")
        self.tmpl_smr_tt = self.tmpl_smr.read_typetree()
        self.tmpl_anim = next(o for o in sf_t2.objects.values() if o.type.name == "Animation")
        self.tmpl_anim_tt = self.tmpl_anim.read_typetree()
        self.tmpl_anim_clip = next(o for o in sf_t2.objects.values() if o.type.name == "AnimationClip")
        self.tmpl_anim_clip_tt = self.tmpl_anim_clip.read_typetree()
        self.tmpl_smr_mesh = next(
            o for o in sf_t2.objects.values()
            if o.type.name == "Mesh" and o.read_typetree()["m_Name"] == "84_skin08_mesh_01"
        )
        self.tmpl_smr_mesh_tt = self.tmpl_smr_mesh.read_typetree()

        env_s3 = UnityPy.load(str(SRC_SKIN09 / "z/Zeo_skill03_luodi_skin09_add.unity3d"))
        sf_s3 = [f for f in next(iter(env_s3.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_mesh = next(
            o for o in sf_s3.objects.values()
            if o.type.name == "Mesh" and o.read_typetree()["m_Name"] == "Cylinder001"
        )
        self.tmpl_mesh_tt = self.tmpl_mesh.read_typetree()

        env_xs = UnityPy.load(str(SRC_SKIN09 / "z/Zeo_skill03_xishou_skin09_add.unity3d"))
        sf_xs = [f for f in next(iter(env_xs.files.values())).files.values() if hasattr(f, "objects")][0]
        self.tmpl_ps = next(o for o in sf_xs.objects.values() if o.type.name == "ParticleSystem")
        self.tmpl_psr = next(o for o in sf_xs.objects.values() if o.type.name == "ParticleSystemRenderer")
        self.tmpl_ps_tt = self.tmpl_ps.read_typetree()
        self.tmpl_psr_tt = self.tmpl_psr.read_typetree()

        # Preload extracted Edras VFX meshes, PNG images, & animated 3D Phoenix/Wings rigs
        self.meshes: dict[str, dict] = {}
        for p in (VFX_EXTRACT / "meshes").glob("*.json"):
            self.meshes[p.stem] = json.loads(p.read_text())
        self.images: dict[str, Image.Image] = {}
        for p in (VFX_EXTRACT / "textures").glob("*.png"):
            self.images[p.stem] = Image.open(p).convert("RGBA")
        self.animated_rigs: dict[str, dict] = {}
        anim_root = VFX_EXTRACT / "animated"
        for key in ("phoenix", "wings"):
            ad = anim_root / key
            if (ad / "rig.json").exists():
                self.animated_rigs[key] = {
                    "rig": json.loads((ad / "rig.json").read_text()),
                    "mesh": json.loads((ad / "mesh.json").read_text()),
                    "clips": {cp.stem: json.loads(cp.read_text()) for cp in (ad / "clips").glob("*.json")},
                }


# ---------------------------------------------------------------------------
# Mesh / Material / ParticleSystem Builders (Unity 2019.4.33f1 Exact)
# ---------------------------------------------------------------------------
def _euler_rot_vec3(v: list[float], rx_deg: float, ry_deg: float, rz_deg: float) -> tuple[float, float, float]:
    x, y, z = v[0], v[1], v[2]
    if rx_deg:
        a = math.radians(rx_deg)
        c, s = math.cos(a), math.sin(a)
        y, z = y * c - z * s, y * s + z * c
    if ry_deg:
        a = math.radians(ry_deg)
        c, s = math.cos(a), math.sin(a)
        x, z = x * c + z * s, -x * s + z * c
    if rz_deg:
        a = math.radians(rz_deg)
        c, s = math.cos(a), math.sin(a)
        x, y = x * c - y * s, x * s + y * c
    return x, y, z


def build_vfx_mesh_tt(
    tmpl_mesh_tt: dict,
    mesh_name: str,
    mdata: dict,
    rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
    center_xz: bool = False,
    ground_y0: bool = False,
    flip_winding: bool = False,
) -> dict:
    """Build a Unity 2019.4.33f1 non-skinned VFX Mesh (24 bytes/vert: Pos float3 + Color32 + UV0 float2)."""
    rx, ry, rz = rot_deg
    sx, sy, sz = scale
    ox, oy, oz = offset

    raw_verts = mdata["vertices"]
    uv0 = mdata["uv0"]
    cols = mdata.get("colors", [])
    indices = list(mdata["indices"])

    t_verts: list[tuple[float, float, float]] = []
    for v in raw_verts:
        x, y, z = _euler_rot_vec3(v, rx, ry, rz)
        t_verts.append((x * sx, y * sy, z * sz))

    if t_verts:
        xs = [p[0] for p in t_verts]
        ys = [p[1] for p in t_verts]
        zs = [p[2] for p in t_verts]
        cx = 0.5 * (min(xs) + max(xs)) if center_xz else 0.0
        cz = 0.5 * (min(zs) + max(zs)) if center_xz else 0.0
        by = min(ys) if ground_y0 else 0.0
        t_verts = [(p[0] - cx + ox, p[1] - by + oy, p[2] - cz + oz) for p in t_verts]

    nv = len(t_verts)
    vbuf = bytearray(nv * 24)
    for i in range(nv):
        x, y, z = t_verts[i]
        u, vv = uv0[i] if i < len(uv0) else (0.0, 0.0)
        if cols and i < len(cols):
            # Keep alpha from vertex color (soft edge fade), keep RGB bright so Material _DiffuseColor tints cleanly
            a = max(0, min(255, int(round(cols[i][3] * 255.0))))
            r = g = b = 255
        else:
            r = g = b = a = 255
        struct.pack_into("<fffBBBBff", vbuf, i * 24, x, y, z, r, g, b, a, u, vv)

    if flip_winding:
        for i in range(0, len(indices) - 2, 3):
            indices[i + 1], indices[i + 2] = indices[i + 2], indices[i + 1]

    ibuf = struct.pack(f"<{len(indices)}H", *indices)

    if t_verts:
        xs = [p[0] for p in t_verts]
        ys = [p[1] for p in t_verts]
        zs = [p[2] for p in t_verts]
        bmin = (min(xs), min(ys), min(zs))
        bmax = (max(xs), max(ys), max(zs))
    else:
        bmin = bmax = (0.0, 0.0, 0.0)
    center = {"x": 0.5 * (bmin[0] + bmax[0]), "y": 0.5 * (bmin[1] + bmax[1]), "z": 0.5 * (bmin[2] + bmax[2])}
    extent = {"x": max(0.05, 0.5 * (bmax[0] - bmin[0])), "y": max(0.05, 0.5 * (bmax[1] - bmin[1])), "z": max(0.05, 0.5 * (bmax[2] - bmin[2]))}

    tt = copy.deepcopy(tmpl_mesh_tt)
    tt["m_Name"] = mesh_name
    tt["m_SubMeshes"] = [{
        "firstByte": 0,
        "indexCount": len(indices),
        "topology": 0,
        "baseVertex": 0,
        "firstVertex": 0,
        "vertexCount": nv,
        "localAABB": {"m_Center": center, "m_Extent": extent},
    }]
    tt["m_IndexFormat"] = 0
    tt["m_IndexBuffer"] = bytes(ibuf)
    tt["m_VertexData"]["m_VertexCount"] = nv
    tt["m_VertexData"]["m_DataSize"] = bytes(vbuf)
    tt["m_LocalAABB"] = {"m_Center": center, "m_Extent": extent}
    tt["m_BindPose"] = []
    tt["m_BoneNameHashes"] = []
    tt["m_BonesAABB"] = []
    tt["m_Skin"] = []
    return tt


def _rgba32(r: float, g: float, b: float, a: float) -> int:
    ri = max(0, min(255, int(round(r * 255))))
    gi = max(0, min(255, int(round(g * 255))))
    bi = max(0, min(255, int(round(b * 255))))
    ai = max(0, min(255, int(round(a * 255))))
    return ri | (gi << 8) | (bi << 16) | (ai << 24)


def _kf1(t: float, v: float) -> dict:
    return {
        "time": float(t), "value": float(v), "inSlope": 0.0, "outSlope": 0.0,
        "weightedMode": 0, "inWeight": 0.33333334, "outWeight": 0.33333334,
    }


def _minmax_const(val: float) -> dict:
    return {
        "minMaxState": 0, "scalar": float(val), "minScalar": float(val),
        "maxCurve": {"m_Curve": [], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4},
        "minCurve": {"m_Curve": [], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4},
    }


def _minmax_between(lo: float, hi: float) -> dict:
    return {
        "minMaxState": 3, "scalar": float(hi), "minScalar": float(lo),
        "maxCurve": {"m_Curve": [], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4},
        "minCurve": {"m_Curve": [], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4},
    }


def _minmax_curve(points: list[tuple[float, float]], scalar: float = 1.0) -> dict:
    return {
        "minMaxState": 1, "scalar": float(scalar), "minScalar": float(scalar),
        "maxCurve": {"m_Curve": [_kf1(t, v) for t, v in points], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4},
        "minCurve": {"m_Curve": [_kf1(t, v) for t, v in points], "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4},
    }


def _make_alpha_gradient(rgb_stops: list[tuple[float, tuple[float, float, float]]], alpha_stops: list[tuple[float, float]]) -> dict:
    g = {
        "ctime0": 0, "ctime1": 65535, "ctime2": 65535, "ctime3": 65535, "ctime4": 65535, "ctime5": 65535, "ctime6": 65535, "ctime7": 65535,
        "atime0": 0, "atime1": 65535, "atime2": 65535, "atime3": 65535, "atime4": 65535, "atime5": 65535, "atime6": 65535, "atime7": 65535,
        "m_Mode": 0,
        "m_NumColorKeys": len(rgb_stops),
        "m_NumAlphaKeys": len(alpha_stops),
    }
    for i in range(8):
        rgb = rgb_stops[min(i, len(rgb_stops) - 1)][1]
        a = alpha_stops[min(i, len(alpha_stops) - 1)][1]
        g[f"key{i}"] = {"r": float(rgb[0]), "g": float(rgb[1]), "b": float(rgb[2]), "a": float(a)}
        if i < len(rgb_stops):
            g[f"ctime{i}"] = max(0, min(65535, int(round(rgb_stops[i][0] * 65535))))
        if i < len(alpha_stops):
            g[f"atime{i}"] = max(0, min(65535, int(round(alpha_stops[i][0] * 65535))))
    return {
        "minMaxState": 1,
        "minColor": {"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0},
        "maxColor": {"r": 1.0, "g": 1.0, "b": 1.0, "a": 1.0},
        "maxGradient": g,
        "minGradient": copy.deepcopy(g),
    }


# ---------------------------------------------------------------------------
# Per-Bundle Injector Context
# ---------------------------------------------------------------------------
class VfxBundleBuilder:
    def __init__(self, sf, tmpl: VfxTemplates, start_pid: int = 9100000000001, default_layer: int = 11):
        self.sf = sf
        self.tmpl = tmpl
        self.default_layer = int(default_layer)
        self.next_pid = start_pid
        self.created_pids: set[int] = set()
        self.created_ps_entries: list[tuple[str, int, int]] = []  # (go_name, ps_pid, max_particles)
        self.created_anim_pids: list[int] = []
        self.used_shader_pids: set[int] = set()
        self.saved_tts: dict[int, dict] = {}
        self.tex_cache: dict[str, int] = {}
        self.mesh_cache: dict[str, int] = {}
        self.shader_file_id = self._ensure_shader_external()

    def _ensure_shader_external(self) -> int:
        for i, ext in enumerate(self.sf.externals):
            if ext.path.lower() == MLBB_VFX_SHADER_CAB.lower():
                return i + 1
        # Append external reference matching UnityPy FileIdentifier
        if self.sf.externals:
            new_ext = copy.deepcopy(self.sf.externals[0])
            new_ext.path = MLBB_VFX_SHADER_CAB
            new_ext.temp_empty = ""
            self.sf.externals.append(new_ext)
            return len(self.sf.externals)
        # Fallback: copy from template bundle
        env_l = UnityPy.load(str(SRC_SKIN09 / "z/Zeo_skill02_luodi_skin09_add.unity3d"))
        sf_l = [f for f in next(iter(env_l.files.values())).files.values() if hasattr(f, "objects")][0]
        src_ext = next(e for e in sf_l.externals if e.path.lower() == MLBB_VFX_SHADER_CAB.lower())
        self.sf.externals.append(copy.deepcopy(src_ext))
        return len(self.sf.externals)

    def alloc_pid(self) -> int:
        p = self.next_pid
        self.next_pid += 1
        self.created_pids.add(p)
        return p

    def _ensure_type_id(self, tmpl_obj) -> tuple[int, object]:
        """Find or register tmpl_obj's SerializedType inside self.sf.types so type_id is 100% valid."""
        cid = tmpl_obj.serialized_type.class_id
        for idx, st in enumerate(self.sf.types):
            if st.class_id == cid and st.script_type_index == tmpl_obj.serialized_type.script_type_index:
                return idx, st
        new_st = copy.copy(tmpl_obj.serialized_type)
        self.sf.types.append(new_st)
        return len(self.sf.types) - 1, new_st

    def _clone_for_sf(self, tmpl_obj, pid: int, tt: dict):
        tid, st = self._ensure_type_id(tmpl_obj)
        cl = copy.copy(tmpl_obj)
        cl.assets_file = self.sf
        cl.path_id = pid
        cl.type_id = tid
        cl.serialized_type = st
        cl.save_typetree(tt)
        self.sf.objects[pid] = cl
        self.saved_tts[pid] = tt
        return cl

    def add_obj(self, tmpl_obj, tt: dict) -> int:
        pid = self.alloc_pid()
        self._clone_for_sf(tmpl_obj, pid, tt)
        return pid

    def get_or_create_solid_tex(self, name: str, rgba: tuple[int, int, int, int]) -> int:
        if name in self.tex_cache:
            return self.tex_cache[name]
        im = Image.new("RGBA", (16, 16), rgba)
        tt = build_unity2019_texture_tt(self.tmpl.tmpl_tex_tt, name, im, TextureFormat.ETC2_RGBA8, color_space=1, aniso=1)
        pid = self.add_obj(self.tmpl.tmpl_tex, tt)
        self.tex_cache[name] = pid
        return pid

    def get_texture(
        self,
        tex_key: str,
        max_dim: int = 256,
        force_lum_alpha: bool = False,
        premul_additive: bool = False,
        palette_unify: bool = False,
    ) -> int:
        cache_k = f"{tex_key}_{max_dim}_{int(force_lum_alpha)}_{int(premul_additive)}_{int(palette_unify)}"
        if cache_k in self.tex_cache:
            return self.tex_cache[cache_k]
        im = self.tmpl.images[tex_key].copy()
        w, h = im.size
        if max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            nw = max(16, int(round(w * scale / 4)) * 4)
            nh = max(16, int(round(h * scale / 4)) * 4)
            im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        if force_lum_alpha:
            r, g, b, _ = im.split()
            lum = im.convert("L")
            im = Image.merge("RGBA", (r, g, b, lum))
        # Sanitize any warm-red/pink fringe pixels (and if palette_unify=True, unify blue/indigo/red pixels on Phoenix
        # cleanly into pure Champagne-Gold, Luminous Ivory-Gold, & Chinese Sumi-e Black Ink!)
        px_s = im.load()
        for y in range(im.height):
            for x in range(im.width):
                r, g, b, a = px_s[x, y]
                if a <= 12:
                    continue
                if palette_unify:
                    # Remap blue/cyan/indigo gems & tail -> deep ink-charcoal or pale gold; red eye -> radiant white-gold!
                    if b > r + 14 and b > g + 8:
                        lum = int(0.30 * r + 0.59 * g + 0.11 * b)
                        if lum > 95:
                            # Bright blue crystal -> luminous champagne-gold accent
                            px_s[x, y] = (min(255, int(lum * 1.45)), min(255, int(lum * 1.34)), min(255, int(lum * 0.86)), a)
                        else:
                            # Dark indigo tail feathers -> deep calligraphic sumi-e ink charcoal with subtle gold sheen
                            px_s[x, y] = (int(lum * 0.65), int(lum * 0.64), int(lum * 0.62), a)
                    elif (r > 70 and (r - g) > 25 and (g / max(r, 1)) < 0.80) or (r > 70 and b > 65 and (r - g) > 25):
                        v = max(r, g, b)
                        px_s[x, y] = (min(255, int(v * 1.05)), min(255, int(v * 0.96)), min(255, int(v * 0.68)), a)
                    else:
                        # Subtle ivory-champagne warmth boost so Phoenix feathers match Wings & Hero gold 100%!
                        lum = 0.30 * r + 0.59 * g + 0.11 * b
                        if lum > 110:
                            px_s[x, y] = (min(255, int(r * 1.04)), min(255, int(g * 1.02)), min(255, int(b * 0.94)), a)
                elif (r > 70 and (r - g) > 32 and (g / max(r, 1)) < 0.76) or (r > 70 and b > 65 and (r - g) > 32):
                    v = max(r, g, b)
                    px_s[x, y] = (v, min(255, int(v * 0.93)), min(255, int(v * 0.58)), a)
        if premul_additive:
            # <effect>_ML/Additive_ML uses Blend One One: premultiply RGB by Alpha so transparent borders are pure black (0,0,0)
            px = im.load()
            for y in range(im.height):
                for x in range(im.width):
                    r, g, b, a = px[x, y]
                    if a < 255:
                        af = a / 255.0
                        px[x, y] = (int(r * af), int(g * af), int(b * af), a)
        tt = build_unity2019_texture_tt(self.tmpl.tmpl_tex_tt, f"edras_tx_{tex_key}", im, TextureFormat.ETC2_RGBA8, color_space=1, aniso=2)
        pid = self.add_obj(self.tmpl.tmpl_tex, tt)
        self.tex_cache[cache_k] = pid
        return pid

    def get_mesh(
        self,
        cache_name: str,
        mesh_key: str,
        rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        offset: tuple[float, float, float] = (0.0, 0.0, 0.0),
        center_xz: bool = False,
        ground_y0: bool = False,
        flip_winding: bool = False,
    ) -> int:
        if cache_name in self.mesh_cache:
            return self.mesh_cache[cache_name]
        tt = build_vfx_mesh_tt(
            self.tmpl.tmpl_mesh_tt, cache_name, self.tmpl.meshes[mesh_key],
            rot_deg=rot_deg, scale=scale, offset=offset, center_xz=center_xz, ground_y0=ground_y0,
            flip_winding=flip_winding,
        )
        pid = self.add_obj(self.tmpl.tmpl_mesh, tt)
        self.mesh_cache[cache_name] = pid
        return pid

    def make_material(
        self,
        mat_name: str,
        tex_pid: int,
        blend: str = "additive",
        color: tuple[float, float, float, float] = (1.0, 0.93, 0.58, 1.0),
        uv_speed: tuple[float, float] = (0.0, 0.0),
        uv_scale: tuple[float, float] = (1.0, 1.0),
        intensity: float = 1.25,
        mask_pid: int | None = None,
        cull: float = 0.0,
    ) -> int:
        """Build 100% precompiled, zero-dissolve, zero-CustomData native MLBB VFX Material:
          - Real GPU UV scrolling when uv_speed != (0, 0):
              * additive   -> <effect>_ML/AdditiveUV_ML (-9168885531825958790, kw='', Cull Off, Blend SrcAlpha One)
              * alphablend -> <effect>_ML/BlendedUV_ML  (-8431992632463891829, kw='', Cull Off, Blend SrcAlpha OneMinusSrcAlpha)
          - Static UVs when uv_speed == (0, 0):
              * additive   -> <effect>_ML/Additive_ML   (5461057299024174181, kw='', Cull Off, Blend One One)
              * alphablend -> <effect>_ML/Blended_ML    (-3385657282414560816, kw='', Cull Off, Blend SrcAlpha OneMinusSrcAlpha)
        """
        is_add = (blend == "additive")
        has_uv = (abs(uv_speed[0]) > 1e-4 or abs(uv_speed[1]) > 1e-4)
        if has_uv:
            tmpl_obj = self.tmpl.tmpl_mat_adduv if is_add else self.tmpl.tmpl_mat_blduv
            mtt = copy.deepcopy(self.tmpl.tmpl_mat_adduv_tt if is_add else self.tmpl.tmpl_mat_blduv_tt)
            sh_pid = MLBB_SHADER_ADDITIVE_UV_PID if is_add else MLBB_SHADER_BLENDED_UV_PID
            eff_mask_pid = mask_pid if mask_pid is not None else self.get_or_create_solid_tex("edras_white_mask_16", (255, 255, 255, 255))
        else:
            tmpl_obj = self.tmpl.tmpl_mat_add if is_add else self.tmpl.tmpl_mat_bld
            mtt = copy.deepcopy(self.tmpl.tmpl_mat_add_tt if is_add else self.tmpl.tmpl_mat_bld_tt)
            sh_pid = MLBB_SHADER_ADDITIVE_PID if is_add else MLBB_SHADER_BLENDED_PID
            eff_mask_pid = 0
        self.used_shader_pids.add(sh_pid)

        mtt["m_Name"] = mat_name
        mtt["m_Shader"] = {"m_FileID": self.shader_file_id, "m_PathID": sh_pid}
        mtt["m_ShaderKeywords"] = ""
        mtt["m_CustomRenderQueue"] = -1

        fl_overrides = {
            "_Intensity": float(intensity),
            "_intensity": float(intensity),
            "_COLOUR_ON": 0.0,
            "_HEIGHTGRADIENT_ON": 0.0,
            "_Hue": 0.0,
            "_Height": 0.0,
            "_Saturation": 1.0,
            "_Contrast": 1.0,
            "_IsGray": 0.0,
            "_IsInvertGray": 0.0,
            "_TransparentStrong": 1.0,
            "_Uspeed": float(uv_speed[0]),
            "_Vspeed": float(uv_speed[1]),
        }
        mtt["m_SavedProperties"]["m_Floats"] = [
            (k, fl_overrides.get(k, v)) for k, v in mtt["m_SavedProperties"]["m_Floats"]
        ]
        col_d = {"r": float(color[0]), "g": float(color[1]), "b": float(color[2]), "a": float(color[3])}
        mtt["m_SavedProperties"]["m_Colors"] = [
            (k, col_d if k in ("_Color", "_TintColor") else v)
            for k, v in mtt["m_SavedProperties"]["m_Colors"]
        ]
        new_texs = []
        for tk, tv in mtt["m_SavedProperties"]["m_TexEnvs"]:
            tv = copy.deepcopy(tv)
            if tk in ("_Diffuse", "_diffuse"):
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": tex_pid}
                tv["m_Scale"] = {"x": float(uv_scale[0]), "y": float(uv_scale[1])}
                tv["m_Offset"] = {"x": 0.0, "y": 0.0}
            elif tk in ("_Mask", "_mask") and eff_mask_pid:
                tv["m_Texture"] = {"m_FileID": 0, "m_PathID": eff_mask_pid}
                tv["m_Scale"] = {"x": 1.0, "y": 1.0}
                tv["m_Offset"] = {"x": 0.0, "y": 0.0}
            new_texs.append((tk, tv))
        mtt["m_SavedProperties"]["m_TexEnvs"] = new_texs
        return self.add_obj(tmpl_obj, mtt)

    def add_animated_rig_node(
        self,
        parent_tr_pid: int,
        name: str,
        rig_key: str,
        clip_key: str,
        mat_pid: int,
        pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        target_dur: float = 1.0,
        t_start_frac: float = 0.0,
        t_end_frac: float = 1.0,
        loop: bool = False,
        fade_in_frac: float = 0.08,
        fade_out_frac: float = 0.14,
        hide_at_end: bool = True,
    ) -> int:
        """Inject a REAL bone-skinned animated 3D VFX rig (Phoenix or Giant Wings) using MLBB's native
        SkinnedMeshRenderer + Legacy Animation (ZERO Animator, 100% crash-free & pooled-replay safe!).
        """
        bundle_data = self.tmpl.animated_rigs[rig_key]
        rig = bundle_data["rig"]
        mdata = bundle_data["mesh"]
        clip_data = bundle_data["clips"][clip_key]
        nodes = rig["nodes"]
        old_root_pid = rig["root_t_pid"]

        # Wrapper GO holding the Legacy Animation component + inner rig root scaled smoothly over time
        wrap_go_pid = self.alloc_pid()
        wrap_tr_pid = self.alloc_pid()
        anim_pid = self.alloc_pid()
        clip_pid = self.alloc_pid()

        # Allocate GameObject & Transform PIDs for every rig node
        old_to_new_go: dict[int, int] = {}
        old_to_new_tr: dict[int, int] = {}
        for old_pid_str in nodes:
            op = int(old_pid_str)
            old_to_new_go[op] = self.alloc_pid()
            old_to_new_tr[op] = self.alloc_pid()

        smr_old_tp = mdata["smr_t_pid"]
        bnames = [nodes[str(btp)]["name"] for btp in mdata["bone_t_pids"]]
        rb_old = mdata["root_bone_t_pid"]
        rb_name = nodes[str(rb_old)]["name"] if str(rb_old) in nodes else (bnames[0] if bnames else "")

        # Build native Unity 2019.4.33f1 skinned Mesh with exact m_BoneNameHashes & m_BonesAABB
        mesh_tt = build_unity2019_mesh_tt(self.tmpl.tmpl_smr_mesh_tt, f"edras_skmesh_{name}", mdata, bnames, rb_name)
        mesh_pid = self.add_obj(self.tmpl.tmpl_smr_mesh, mesh_tt)

        rig_prefix = "RigRoot"
        for old_pid_str, nd in nodes.items():
            op = int(old_pid_str)
            gpid = old_to_new_go[op]
            tpid = old_to_new_tr[op]
            is_r = (op == old_root_pid)

            comps = [{"component": {"m_FileID": 0, "m_PathID": tpid}}]
            if op == smr_old_tp:
                smr_tt = copy.deepcopy(self.tmpl.tmpl_smr_tt)
                smr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": gpid}
                smr_tt["m_Enabled"] = True
                smr_tt["m_Materials"] = [{"m_FileID": 0, "m_PathID": mat_pid}]
                smr_tt["m_Mesh"] = {"m_FileID": 0, "m_PathID": mesh_pid}
                smr_tt["m_Bones"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[btp]} for btp in mdata["bone_t_pids"]]
                smr_tt["m_RootBone"] = {"m_FileID": 0, "m_PathID": old_to_new_tr[rb_old]} if rb_old in old_to_new_tr else {"m_FileID": 0, "m_PathID": old_to_new_tr[old_root_pid]}
                smr_tt["m_AABB"] = {
                    "m_Center": {"x": 0.0, "y": 1.0, "z": 0.0},
                    "m_Extent": {"x": 12.0, "y": 12.0, "z": 16.0},
                }
                smr_tt["m_UpdateWhenOffscreen"] = True
                smr_pid = self.add_obj(self.tmpl.tmpl_smr, smr_tt)
                comps.append({"component": {"m_FileID": 0, "m_PathID": smr_pid}})

            go_tt = copy.deepcopy(self.tmpl.tmpl_go_tt)
            go_tt["m_Name"] = rig_prefix if is_r else nd["name"]
            go_tt["m_Layer"] = self.default_layer
            go_tt["m_IsActive"] = True
            go_tt["m_Component"] = comps
            self._clone_for_sf(self.tmpl.tmpl_go, gpid, go_tt)

            if is_r:
                father_pid = wrap_tr_pid
            else:
                father_old = next(int(p) for p, d in nodes.items() if op in d["children"])
                father_pid = old_to_new_tr[father_old]

            tr_tt = copy.deepcopy(self.tmpl.tmpl_tr_tt)
            tr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": gpid}
            tr_tt["m_Father"] = {"m_FileID": 0, "m_PathID": father_pid}
            tr_tt["m_Children"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[c]} for c in nd["children"]]
            if is_r:
                tr_tt["m_LocalPosition"] = {"x": 0.0, "y": 0.0, "z": 0.0}
                tr_tt["m_LocalRotation"] = {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}
                tr_tt["m_LocalScale"] = {"x": 1.0, "y": 1.0, "z": 1.0}
            else:
                p0, r0, s0 = nd["pos"], nd["rot"], nd["scale"]
                tr_tt["m_LocalPosition"] = {"x": float(p0[0]), "y": float(p0[1]), "z": float(p0[2])}
                tr_tt["m_LocalRotation"] = {"x": float(r0[0]), "y": float(r0[1]), "z": float(r0[2]), "w": float(r0[3])}
                tr_tt["m_LocalScale"] = {"x": float(s0[0]), "y": float(s0[1]), "z": float(s0[2])}
            self._clone_for_sf(self.tmpl.tmpl_tr, tpid, tr_tt)

        # Build Legacy AnimationClip for the entire bone rig + smooth RigRoot scale fade-in/fade-out!
        fps = 30.0
        bindings, frames = resample_edras_clip(
            clip_data, rig_prefix, target_dur, fps=fps,
            vertical_delta_curve=None, rig_scale=1.0,
            t_start_frac=t_start_frac, t_end_frac=t_end_frac,
        )
        pos_c, rot_c, scl_c = dense_to_legacy_curves(bindings, frames, fps=fps, cyclic=loop)

        # Add smooth RigRoot scale envelope (grow-in on spawn, shrink cleanly to 0 at end so never freezes!)
        if not loop:
            t_in = max(0.02, target_dur * fade_in_frac)
            t_out = max(t_in + 0.02, target_dur * (1.0 - fade_out_frac))
            s_end = 0.0001 if hide_at_end else 1.0
            w0 = {"x": 0.33333334, "y": 0.33333334, "z": 0.33333334}
            z0 = {"x": 0.0, "y": 0.0, "z": 0.0}
            def _skf(t, s):
                return {"time": float(t), "value": {"x": s, "y": s, "z": s}, "inSlope": z0, "outSlope": z0, "weightedMode": 0, "inWeight": w0, "outWeight": w0}
            scl_c = [c for c in scl_c if c["path"] != rig_prefix]
            scl_c.append({
                "curve": {
                    "m_Curve": [_skf(0.0, 0.08), _skf(t_in, 1.0), _skf(t_out, 1.0), _skf(target_dur, s_end)],
                    "m_PreInfinity": 2, "m_PostInfinity": 2, "m_RotationOrder": 4,
                },
                "path": rig_prefix,
            })

        clip_tt = copy.deepcopy(self.tmpl.tmpl_anim_clip_tt)
        clip_tt["m_Name"] = f"edras_clip_{name}"
        clip_tt["m_Legacy"] = True
        clip_tt["m_Compressed"] = False
        clip_tt["m_UseHighQualityCurve"] = True
        clip_tt["m_RotationCurves"] = rot_c
        clip_tt["m_CompressedRotationCurves"] = []
        clip_tt["m_EulerCurves"] = []
        clip_tt["m_PositionCurves"] = pos_c
        clip_tt["m_ScaleCurves"] = scl_c
        clip_tt["m_FloatCurves"] = []
        clip_tt["m_PPtrCurves"] = []
        clip_tt["m_SampleRate"] = fps
        clip_tt["m_WrapMode"] = 2 if loop else 1  # 2=Loop, 1=Once (clamp)
        clip_tt["m_Events"] = []
        clip_tt["m_Bounds"] = {"m_Center": {"x": 0.0, "y": 1.0, "z": 0.0}, "m_Extent": {"x": 12.0, "y": 12.0, "z": 16.0}}
        mc = clip_tt["m_MuscleClip"]
        mc["m_StartTime"] = 0.0
        mc["m_StopTime"] = float(target_dur)
        mc["m_LoopTime"] = bool(loop)
        mc["m_ValueArrayDelta"] = []
        mc["m_ValueArrayReferencePose"] = []
        cd = mc["m_Clip"]["data"]
        cd["m_StreamedClip"] = {"data": [], "curveCount": 0}
        cd["m_DenseClip"] = {"m_FrameCount": 0, "m_CurveCount": 0, "m_SampleRate": fps, "m_BeginTime": 0.0, "m_SampleArray": []}
        cd["m_ConstantClip"] = {"data": []}
        clip_tt["m_ClipBindingConstant"] = {"genericBindings": [], "pptrCurveMapping": []}
        self._clone_for_sf(self.tmpl.tmpl_anim_clip, clip_pid, clip_tt)

        # Wrapper Animation component (PlayAutomatically=True, CullingType=0 AlwaysAnimate)
        anim_tt = copy.deepcopy(self.tmpl.tmpl_anim_tt)
        anim_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": wrap_go_pid}
        anim_tt["m_Enabled"] = 1
        anim_tt["m_Animation"] = {"m_FileID": 0, "m_PathID": clip_pid}
        anim_tt["m_Animations"] = [{"m_FileID": 0, "m_PathID": clip_pid}]
        anim_tt["m_WrapMode"] = 2 if loop else 1
        anim_tt["m_PlayAutomatically"] = True
        anim_tt["m_AnimatePhysics"] = False
        anim_tt["m_CullingType"] = 0
        self._clone_for_sf(self.tmpl.tmpl_anim, anim_pid, anim_tt)
        self.created_anim_pids.append(anim_pid)

        # Wrapper Transform (apply pos, rot_deg, scale cleanly in Unity ZXY order!)
        rx, ry, rz = [math.radians(a) * 0.5 for a in rot_deg]
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        qx = sx * cy * cz + cx * sy * sz
        qy = cx * sy * cz - sx * cy * sz
        qz = cx * cy * sz - sx * sy * cz
        qw = cx * cy * cz + sx * sy * sz

        wtr_tt = copy.deepcopy(self.tmpl.tmpl_tr_tt)
        wtr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": wrap_go_pid}
        wtr_tt["m_Father"] = {"m_FileID": 0, "m_PathID": parent_tr_pid}
        wtr_tt["m_Children"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[old_root_pid]}]
        wtr_tt["m_LocalPosition"] = {"x": float(pos[0]), "y": float(pos[1]), "z": float(pos[2])}
        wtr_tt["m_LocalRotation"] = {"x": qx, "y": qy, "z": qz, "w": qw}
        wtr_tt["m_LocalScale"] = {"x": float(scale[0]), "y": float(scale[1]), "z": float(scale[2])}
        self._clone_for_sf(self.tmpl.tmpl_tr, wrap_tr_pid, wtr_tt)

        wgo_tt = copy.deepcopy(self.tmpl.tmpl_go_tt)
        wgo_tt["m_Name"] = name
        wgo_tt["m_Layer"] = self.default_layer
        wgo_tt["m_IsActive"] = True
        wgo_tt["m_Component"] = [
            {"component": {"m_FileID": 0, "m_PathID": wrap_tr_pid}},
            {"component": {"m_FileID": 0, "m_PathID": anim_pid}},
        ]
        self._clone_for_sf(self.tmpl.tmpl_go, wrap_go_pid, wgo_tt)

        # Attach wrapper Transform to parent Transform
        p_tt = self.saved_tts.get(parent_tr_pid) or self.sf.objects[parent_tr_pid].read_typetree()
        p_tt["m_Children"].append({"m_FileID": 0, "m_PathID": wrap_tr_pid})
        self.sf.objects[parent_tr_pid].save_typetree(p_tt)
        self.saved_tts[parent_tr_pid] = p_tt
        return wrap_go_pid

    def add_ps_node(
        self,
        parent_tr_pid: int,
        name: str,
        mat_pid: int,
        pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
        rot_deg: tuple[float, float, float] = (0.0, 0.0, 0.0),
        scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        mesh_pid: int = 0,
        render_mode: int = 4,          # 4=Mesh, 0=Billboard, 1=StretchedBillboard
        render_alignment: int = 2,     # 2=Local (mesh respects transform!), 0=View (billboard)
        duration: float = 1.0,
        looping: bool = False,
        start_delay: float = 0.0,
        start_life: float | tuple[float, float] = 1.0,
        start_size: float | tuple[float, float] = 1.0,
        start_speed: float | tuple[float, float] = 0.0,
        start_color: tuple[float, float, float, float] = (1.0, 1.0, 1.0, 1.0),
        rate_over_time: float = 0.0,
        burst_count: int = 1,
        max_particles: int = 32,
        shape_type: int = 4,           # 4=Cone, 0=Sphere, 10=Circle, 5=Box
        shape_radius: float = 0.01,
        shape_angle: float = 0.0,
        shape_scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
        size_curve: list[tuple[float, float]] | None = None,
        rot_vel_deg: tuple[float, float, float] | None = None,
        vel_xyz: tuple[float, float, float] | None = None,
        alpha_stops: list[tuple[float, float]] | None = None,
        rgb_stops: list[tuple[float, tuple[float, float, float]]] | None = None,
        sorting_order: int = 0,
        move_with_transform: int = 0,  # 0=Local, 1=World
        gravity: float = 0.0,
        start_rot_z_deg: tuple[float, float] | None = None,
    ) -> int:
        go_pid = self.alloc_pid()
        tr_pid = self.alloc_pid()
        ps_pid = self.alloc_pid()
        psr_pid = self.alloc_pid()

        # Convert euler degrees -> quaternion (ZXY Unity order)
        rx, ry, rz = [math.radians(a) * 0.5 for a in rot_deg]
        cx, sx = math.cos(rx), math.sin(rx)
        cy, sy = math.cos(ry), math.sin(ry)
        cz, sz = math.cos(rz), math.sin(rz)
        qx = sx * cy * cz + cx * sy * sz
        qy = cx * sy * cz - sx * cy * sz
        qz = cx * cy * sz - sx * sy * cz
        qw = cx * cy * cz + sx * sy * sz

        # 1. Transform
        tr_tt = copy.deepcopy(self.tmpl.tmpl_tr_tt)
        tr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
        tr_tt["m_Father"] = {"m_FileID": 0, "m_PathID": parent_tr_pid}
        tr_tt["m_Children"] = []
        tr_tt["m_LocalPosition"] = {"x": float(pos[0]), "y": float(pos[1]), "z": float(pos[2])}
        tr_tt["m_LocalRotation"] = {"x": qx, "y": qy, "z": qz, "w": qw}
        tr_tt["m_LocalScale"] = {"x": float(scale[0]), "y": float(scale[1]), "z": float(scale[2])}

        # 2. ParticleSystem
        ps_tt = copy.deepcopy(self.tmpl.tmpl_ps_tt)
        ps_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
        ps_tt["lengthInSec"] = float(duration)
        ps_tt["simulationSpeed"] = 1.0
        ps_tt["looping"] = bool(looping)
        ps_tt["prewarm"] = False  # CRITICAL: prewarm=False ensures pooled MLBB EffectObject.Play() fires burst on frame 0!
        ps_tt["playOnAwake"] = True
        ps_tt["startDelay"] = _minmax_const(start_delay)
        ps_tt["moveWithTransform"] = int(move_with_transform)
        ps_tt["scalingMode"] = 1  # Local

        im = ps_tt["InitialModule"]
        im["enabled"] = True
        im["startLifetime"] = _minmax_between(*start_life) if isinstance(start_life, tuple) else _minmax_const(start_life)
        im["startSpeed"] = _minmax_between(*start_speed) if isinstance(start_speed, tuple) else _minmax_const(start_speed)
        im["startSize"] = _minmax_between(*start_size) if isinstance(start_size, tuple) else _minmax_const(start_size)
        im["size3D"] = False
        im["rotation3D"] = False
        if start_rot_z_deg is not None:
            im["startRotation"] = _minmax_between(math.radians(start_rot_z_deg[0]), math.radians(start_rot_z_deg[1]))
        else:
            im["startRotation"] = _minmax_const(0.0)
        im["gravityModifier"] = _minmax_const(gravity)
        im["maxNumParticles"] = int(max_particles)
        sc_rgba = {"r": float(start_color[0]), "g": float(start_color[1]), "b": float(start_color[2]), "a": float(start_color[3])}
        im["startColor"] = {
            "minMaxState": 0,
            "minColor": sc_rgba,
            "maxColor": dict(sc_rgba),
            "maxGradient": im["startColor"]["maxGradient"],
            "minGradient": im["startColor"]["minGradient"],
        }

        sh = ps_tt["ShapeModule"]
        sh["enabled"] = True
        sh["type"] = int(shape_type)
        sh["angle"] = float(shape_angle)
        sh["radius"]["value"] = float(shape_radius)
        sh["radiusThickness"] = 1.0
        sh["m_Position"] = {"x": 0.0, "y": 0.0, "z": 0.0}
        sh["m_Rotation"] = {"x": 0.0, "y": 0.0, "z": 0.0}
        sh["m_Scale"] = {"x": float(shape_scale[0]), "y": float(shape_scale[1]), "z": float(shape_scale[2])}

        em = ps_tt["EmissionModule"]
        em["enabled"] = True
        em["rateOverTime"] = _minmax_const(rate_over_time)
        em["rateOverDistance"] = _minmax_const(0.0)
        if burst_count > 0:
            em["m_BurstCount"] = 1
            em["m_Bursts"] = [{
                "time": 0.0,
                "countCurve": _minmax_const(burst_count),
                "cycleCount": 1,
                "repeatInterval": 0.01,
                "probability": 1.0,
            }]
        else:
            em["m_BurstCount"] = 0
            em["m_Bursts"] = []

        if size_curve:
            ps_tt["SizeModule"]["enabled"] = True
            ps_tt["SizeModule"]["separateAxes"] = False
            ps_tt["SizeModule"]["curve"] = _minmax_curve(size_curve, 1.0)
        else:
            ps_tt["SizeModule"]["enabled"] = False

        if rot_vel_deg:
            ps_tt["RotationModule"]["enabled"] = True
            ps_tt["RotationModule"]["separateAxes"] = True
            ps_tt["RotationModule"]["x"] = _minmax_const(math.radians(rot_vel_deg[0]))
            ps_tt["RotationModule"]["y"] = _minmax_const(math.radians(rot_vel_deg[1]))
            ps_tt["RotationModule"]["curve"] = _minmax_const(math.radians(rot_vel_deg[2]))
        else:
            ps_tt["RotationModule"]["enabled"] = False

        if vel_xyz:
            ps_tt["VelocityModule"]["enabled"] = True
            ps_tt["VelocityModule"]["inWorldSpace"] = False
            ps_tt["VelocityModule"]["x"] = _minmax_const(vel_xyz[0])
            ps_tt["VelocityModule"]["y"] = _minmax_const(vel_xyz[1])
            ps_tt["VelocityModule"]["z"] = _minmax_const(vel_xyz[2])
        else:
            ps_tt["VelocityModule"]["enabled"] = False

        if alpha_stops or rgb_stops:
            ps_tt["ColorModule"]["enabled"] = True
            ps_tt["ColorModule"]["gradient"] = _make_alpha_gradient(
                rgb_stops or [(0.0, (1.0, 1.0, 1.0)), (1.0, (1.0, 1.0, 1.0))],
                alpha_stops or [(0.0, 1.0), (1.0, 1.0)],
            )
        else:
            ps_tt["ColorModule"]["enabled"] = False

        # Disable unused complex modules cleanly
        for mod_off in ("UVModule", "NoiseModule", "ForceModule", "TrailModule", "CustomDataModule"):
            if mod_off in ps_tt and isinstance(ps_tt[mod_off], dict) and "enabled" in ps_tt[mod_off]:
                ps_tt[mod_off]["enabled"] = False

        # 3. ParticleSystemRenderer (match zeo_base: non-instanced, zero pivot, standard streams)
        psr_tt = copy.deepcopy(self.tmpl.tmpl_psr_tt)
        psr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
        psr_tt["m_Enabled"] = True
        psr_tt["m_Materials"] = [{"m_FileID": 0, "m_PathID": mat_pid}]
        psr_tt["m_RenderMode"] = int(render_mode)
        psr_tt["m_RenderAlignment"] = int(render_alignment)
        psr_tt["m_SortingOrder"] = int(sorting_order)
        psr_tt["m_Mesh"] = {"m_FileID": 0, "m_PathID": int(mesh_pid)} if render_mode == 4 else {"m_FileID": 0, "m_PathID": 0}
        psr_tt["m_NormalDirection"] = 1.0
        psr_tt["m_LengthScale"] = 1.8 if render_mode == 1 else 1.0
        psr_tt["m_VelocityScale"] = 0.08 if render_mode == 1 else 0.0
        psr_tt["m_EnableGPUInstancing"] = False
        psr_tt["m_UseCustomVertexStreams"] = False
        psr_tt["m_VertexStreams"] = [0, 1, 3, 4, 5]
        psr_tt["m_Pivot"] = {"x": 0.0, "y": 0.0, "z": 0.0}

        # 4. GameObject (match bundle's MLBB VFX layer: 11 battle / 9 hero aura / 8 UI)
        go_tt = copy.deepcopy(self.tmpl.tmpl_go_tt)
        go_tt["m_Name"] = name
        go_tt["m_Layer"] = self.default_layer
        go_tt["m_IsActive"] = True
        go_tt["m_Component"] = [
            {"component": {"m_FileID": 0, "m_PathID": tr_pid}},
            {"component": {"m_FileID": 0, "m_PathID": ps_pid}},
            {"component": {"m_FileID": 0, "m_PathID": psr_pid}},
        ]

        # Save all 4 objects bound cleanly to self.sf.types
        for tmpl_o, pid, tt in (
            (self.tmpl.tmpl_go, go_pid, go_tt),
            (self.tmpl.tmpl_tr, tr_pid, tr_tt),
            (self.tmpl.tmpl_ps, ps_pid, ps_tt),
            (self.tmpl.tmpl_psr, psr_pid, psr_tt),
        ):
            self._clone_for_sf(tmpl_o, pid, tt)

        self.created_ps_entries.append((name, ps_pid, max(1, int(max_particles))))

        # Attach to parent Transform children list
        p_tt = self.saved_tts.get(parent_tr_pid) or self.sf.objects[parent_tr_pid].read_typetree()
        p_tt["m_Children"].append({"m_FileID": 0, "m_PathID": tr_pid})
        self.sf.objects[parent_tr_pid].save_typetree(p_tt)
        self.saved_tts[parent_tr_pid] = p_tt
        return go_pid


# ---------------------------------------------------------------------------
# Zero-Red Video-Exact Golden-Ink Re-theming for Preserved Donor Nodes
# ---------------------------------------------------------------------------
_NON_COLOR_MAT_PROPS = (
    "_controltex", "tilingspeed", "uvspeed", "speed", "tiling", "offset",
    "distortion", "param", "scale", "dir", "pos", "rect", "clip", "hsv",
)


def _is_color_prop_name(key: str) -> bool:
    kl = key.lower()
    if any(tok in kl for tok in _NON_COLOR_MAT_PROPS):
        return False
    return any(tok in kl for tok in ("color", "col", "tint", "channel", "rim", "edge", "dissolve", "glow"))


def _is_red_or_pink_rgb(r: float, g: float, b: float) -> bool:
    """Return True if float RGB looks reddish, orange-red, pink, or magenta."""
    if r > 0.28 and (r - g) > 0.16 and (r - b) > 0.18 and (g / max(r, 1e-4)) < 0.72:
        return True
    if r > 0.28 and b > 0.24 and (r - g) > 0.16:
        return True
    return False


def tint_color_dict(c: dict, rgb: tuple[float, float, float]) -> dict:
    lum = max(0.35, min(1.5, (c.get("r", 1.0) * 0.3 + c.get("g", 1.0) * 0.59 + c.get("b", 1.0) * 0.11) * 1.10))
    return {
        "r": min(1.6, rgb[0] * lum),
        "g": min(1.6, rgb[1] * lum),
        "b": min(1.6, rgb[2] * lum),
        "a": c.get("a", 1.0),
    }


def tint_rgba32_int(rgba_int: int, rgb: tuple[float, float, float]) -> int:
    r = rgba_int & 0xFF
    g = (rgba_int >> 8) & 0xFF
    b = (rgba_int >> 16) & 0xFF
    a = (rgba_int >> 24) & 0xFF
    lum = max(0.4, (r * 0.3 + g * 0.59 + b * 0.11) / 255.0)
    nr = min(255, int(rgb[0] * lum * 255))
    ng = min(255, int(rgb[1] * lum * 255))
    nb = min(255, int(rgb[2] * lum * 255))
    return nr | (ng << 8) | (nb << 16) | (a << 24)


def _retheme_minmax_gradient(grad_dict: dict, rgb1: tuple[float, float, float], rgb2: tuple[float, float, float]) -> bool:
    if not isinstance(grad_dict, dict):
        return False
    changed = False
    for key in ("maxColor", "minColor"):
        col = grad_dict.get(key)
        if isinstance(col, dict):
            if "rgba" in col:
                col["rgba"] = tint_rgba32_int(col["rgba"], rgb1 if key == "maxColor" else rgb2)
                changed = True
            elif "r" in col:
                grad_dict[key] = tint_color_dict(col, rgb1 if key == "maxColor" else rgb2)
                changed = True
    for gkey in ("maxGradient", "minGradient"):
        gr = grad_dict.get(gkey)
        if isinstance(gr, dict):
            for k_i in range(8):
                ck = f"key{k_i}"
                if ck in gr and isinstance(gr[ck], dict) and "r" in gr[ck]:
                    gr[ck] = tint_color_dict(gr[ck], rgb1 if k_i % 2 == 0 else rgb2)
                    changed = True
    return changed


def _recolor_donor_texture_if_chromatic(tex_obj, tmpl_tex_tt: dict) -> bool:
    """Remap ANY red/pink/magenta/cyan/purple donor Texture2D to pure Champagne-Gold/White-Gold (preserving R-mask strength & Alpha)."""
    try:
        im = tex_obj.read().image.convert("RGBA")
    except Exception:
        return False
    px = im.load()
    w, h = im.size
    has_bad_chroma = False
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if a <= 12:
                continue
            hi = max(r, g, b)
            lo = min(r, g, b)
            if hi - lo <= 18:
                continue
            # Flag red, orange-red, pink, magenta, purple, blue, cyan, or neon green
            is_clean_gold = (r >= g >= b) and (g >= r * 0.78)
            if not is_clean_gold:
                has_bad_chroma = True
                break
        if has_bad_chroma:
            break
    if not has_bad_chroma:
        return False

    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            hi = max(r, g, b)
            lo = min(r, g, b)
            if hi - lo <= 14:
                continue
            # Preserve max channel value (so R-channel masks stay full strength!) and map hue -> Champagne-Gold / Ivory-Gold
            v = hi / 255.0
            if v > 0.82:
                t = (v - 0.82) / 0.18
                cr = 1.00
                cg = 0.93 + 0.05 * t
                cb = 0.58 + 0.30 * t
            else:
                cr, cg, cb = 1.00, 0.93, 0.58
            px[x, y] = (
                min(255, int(round(hi * cr))),
                min(255, int(round(hi * cg))),
                min(255, int(round(hi * cb))),
                a,
            )

    tt = tex_obj.read_typetree()
    new_tt = build_unity2019_texture_tt(
        tmpl_tex_tt,
        tt["m_Name"],
        im,
        TextureFormat.ETC2_RGBA8,
        color_space=tt.get("m_ColorSpace", 1),
        aniso=tt.get("m_TextureSettings", {}).get("m_Aniso", 2),
    )
    tex_obj.save_typetree(new_tt)
    return True


def retheme_existing_to_gold_ink(sf, skip_pids: set[int], tmpl_tex_tt: dict, disabled_go_pids: set[int]) -> set[int]:
    """Re-theme 100% of remaining donor Materials, ParticleSystems (Start + ColorOverLifetime + ColorBySpeed),
    and chromatic donor Texture2Ds strictly to the Reference Video Champagne-Gold & Chinese Ink palette (ZERO RED!).
    Returns set of recolored donor Texture2D PathIDs so Step 5 never overwrites them from .resS.
    """
    mat_i = 0
    ps_i = 0
    active_donor_tex_pids: set[int] = set()

    # Collect donor Materials/Textures referenced by active non-disabled renderers
    active_mat_pids: set[int] = set()
    for pid, o in sf.objects.items():
        if pid in skip_pids:
            continue
        if o.type.name in ("ParticleSystemRenderer", "MeshRenderer", "SkinnedMeshRenderer"):
            tt = o.read_typetree()
            gpid = tt["m_GameObject"]["m_PathID"]
            if gpid in disabled_go_pids:
                continue
            for m in tt.get("m_Materials", []):
                if m["m_FileID"] == 0 and m["m_PathID"] and m["m_PathID"] not in skip_pids:
                    active_mat_pids.add(m["m_PathID"])

    for pid, o in sf.objects.items():
        if pid in skip_pids:
            continue
        if o.type.name == "Material":
            tt = o.read_typetree()
            fl = dict(tt.get("m_SavedProperties", {}).get("m_Floats", []))
            is_alphablend = (fl.get("_DstBlend") == 10.0)
            rgb1 = INK_CHARCOAL if (is_alphablend and mat_i % 3 == 2) else GOLD_BRIGHT
            rgb2 = GOLD_CORE if (mat_i % 2 == 0) else GOLD_IMPERIAL
            mat_i += 1
            colors = tt.get("m_SavedProperties", {}).get("m_Colors", [])
            new_colors = []
            changed = False
            for ck, cv in colors:
                if _is_color_prop_name(ck):
                    target_rgb = rgb1 if ck in ("_DiffuseColor", "_Color", "_TintColor", "_MainColor", "_LeftColor", "_DissolveColor", "_SaturLeftColor") else rgb2
                    new_colors.append((ck, tint_color_dict(cv, target_rgb)))
                    changed = True
                else:
                    new_colors.append((ck, cv))
            if changed:
                tt["m_SavedProperties"]["m_Colors"] = new_colors
                o.save_typetree(tt)
            if pid in active_mat_pids:
                for _, tv in tt.get("m_SavedProperties", {}).get("m_TexEnvs", []):
                    tref = tv["m_Texture"]
                    if tref["m_FileID"] == 0 and tref["m_PathID"] and tref["m_PathID"] not in skip_pids:
                        active_donor_tex_pids.add(tref["m_PathID"])
        elif o.type.name == "ParticleSystem":
            tt = o.read_typetree()
            rgb1 = GOLD_BRIGHT if (ps_i % 2 == 0) else GOLD_IMPERIAL
            rgb2 = GOLD_CORE if (ps_i % 2 == 0) else GOLD_WHITE
            ps_i += 1
            changed = False
            im = tt.get("InitialModule", {})
            if _retheme_minmax_gradient(im.get("startColor"), rgb1, rgb2):
                changed = True
            cm = tt.get("ColorModule", {})
            if isinstance(cm, dict) and _retheme_minmax_gradient(cm.get("gradient"), rgb1, rgb2):
                changed = True
            cbs = tt.get("ColorBySpeedModule", {})
            if isinstance(cbs, dict) and _retheme_minmax_gradient(cbs.get("gradient"), rgb1, rgb2):
                changed = True
            if changed:
                o.save_typetree(tt)

    recolored_tex_pids: set[int] = set()
    for tpid in active_donor_tex_pids:
        to = sf.objects.get(tpid)
        if to is not None and to.type.name == "Texture2D":
            if _recolor_donor_texture_if_chromatic(to, tmpl_tex_tt):
                recolored_tex_pids.add(tpid)
    return recolored_tex_pids


def disable_donor_renderers(sf, root_go_pid: int, keep_names: set[str] | None = None, skip_pids: set[int] | None = None) -> set[int]:
    """Disable unwanted donor visual child GameObjects AND their Renderer components directly
    (returns set of disabled GO PathIDs so later passes never re-enable them!).
    """
    keep = {k.lower() for k in (keep_names or set())}
    skip = skip_pids or set()
    disabled: set[int] = set()
    for pid, o in sf.objects.items():
        if pid in skip:
            continue
        if o.type.name == "GameObject" and pid != root_go_pid:
            tt = o.read_typetree()
            nm = tt["m_Name"].lower()
            if nm in keep or any(k in nm for k in ("teamcolor", "friend")):
                continue
            vis_comp_pids = [
                c["component"]["m_PathID"]
                for c in tt["m_Component"]
                if c["component"]["m_PathID"] in sf.objects
                and c["component"]["m_PathID"] not in skip
                and sf.objects[c["component"]["m_PathID"]].type.name in ("MeshRenderer", "SkinnedMeshRenderer", "ParticleSystemRenderer")
            ]
            if vis_comp_pids:
                tt["m_IsActive"] = False
                o.save_typetree(tt)
                disabled.add(pid)
                for cpid in vis_comp_pids:
                    co = sf.objects[cpid]
                    ctt = co.read_typetree()
                    if "m_Enabled" in ctt:
                        ctt["m_Enabled"] = False if isinstance(ctt["m_Enabled"], bool) else 0
                        co.save_typetree(ctt)
    return disabled


def disable_donor_animations(sf, skip_pids: set[int] | None = None) -> int:
    """Disable ALL donor Legacy Animation components (e.g. Neobeast parachute/tiger/dragon `Ani` & `Temp_FX_Mesh_*`)
    so Unity never flips disabled donor GameObjects back to `m_IsActive = True` on frame 1 at runtime!
    """
    skip = skip_pids or set()
    count = 0
    for pid, o in sf.objects.items():
        if pid in skip or o.type.name != "Animation":
            continue
        att = o.read_typetree()
        att["m_Enabled"] = 0
        att["m_PlayAutomatically"] = False
        att["m_Animation"] = {"m_FileID": 0, "m_PathID": 0}
        att["m_Animations"] = []
        o.save_typetree(att)
        count += 1
    return count


# ---------------------------------------------------------------------------
# Signature Edras Light-Form VFX Builders (Matching ALL 4 Reference Media!)
# ---------------------------------------------------------------------------
def inject_ult_vortex_sword(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Image Green Circle] 4 Ult Ground Tempest Blades -> High-Contrast Rich Yellow-Gold & Calligraphic Black-Ink Tornado!
    CRITICAL: Preserves REAL alpha channels (force_lum_alpha=False) on vortex_main/swirl_band/swirl_line/airflow_tex
    so the tornado never blows out to white, layering saturated Golden-Yellow + Jet-Black Sumi-e Ink cleanly!
    """
    disabled = disable_donor_renderers(b.sf, root_go)

    # 1. Saturated Golden-Yellow Base Funnel (BlendedUV_ML -> rich yellow body visible even on bright daytime grass!)
    m_cone_y = b.get_mesh("edras_vortex_cone_y", "vortex_cone", rot_deg=(-90, 0, 0), scale=(0.43, 0.50, 0.43), center_xz=True, ground_y0=True)
    t_vmain_ab = b.get_texture("vortex_main", 256, force_lum_alpha=False, premul_additive=False)
    mat_cone_yel = b.make_material("edras_mat_vortex_yel", t_vmain_ab, blend="alphablend", color=(1.00, 0.86, 0.10, 0.94), uv_speed=(1.8, -1.6), intensity=1.18)
    b.add_ps_node(
        root_tr, "Edras_Vortex_ConeYellow", mat_cone_yel,
        pos=(0.0, 0.06, 0.0), mesh_pid=m_cone_y, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.15), (0.04, 1.08), (0.08, 1.0), (1.0, 1.0)],
        rot_vel_deg=(0.0, 310.0, 0.0),
        alpha_stops=[(0.0, 0.0), (0.03, 0.96), (0.95, 0.96), (1.0, 0.85)],
        sorting_order=3,
    )

    # 2. Bold Outer Calligraphic Jet-Black Sumi-e Ink Funnel (wider cone counter-spinning ABOVE the yellow base!)
    m_cone_blk = b.get_mesh("edras_vortex_cone_blk", "vortex_cone", rot_deg=(-90, 0, 0), scale=(0.49, 0.53, 0.49), center_xz=True, ground_y0=True)
    mat_cone_ink = b.make_material("edras_mat_vortex_ink", t_vmain_ab, blend="alphablend", color=(0.02, 0.02, 0.03, 0.94), uv_speed=(-1.6, -1.3), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Vortex_ConeInk", mat_cone_ink,
        pos=(0.0, 0.08, 0.0), mesh_pid=m_cone_blk, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.15), (0.05, 1.05), (0.10, 1.0), (1.0, 1.0)],
        rot_vel_deg=(0.0, -240.0, 0.0),
        alpha_stops=[(0.0, 0.0), (0.03, 0.95), (0.95, 0.95), (1.0, 0.85)],
        sorting_order=4,
    )

    # 3. Vibrant Golden-Yellow Additive Wind Core (low B=0.12 + controlled intensity=1.22 -> rich yellow glow, zero whiteout!)
    m_cone_g = b.get_mesh("edras_vortex_cone_g", "vortex_cone", rot_deg=(-90, 0, 0), scale=(0.46, 0.51, 0.46), center_xz=True, ground_y0=True)
    t_vmain_add = b.get_texture("vortex_main", 256, force_lum_alpha=False, premul_additive=True)
    mat_cone_gold = b.make_material("edras_mat_vortex_gold", t_vmain_add, blend="additive", color=(1.00, 0.87, 0.12, 0.92), uv_speed=(2.2, -1.8), intensity=1.22)
    b.add_ps_node(
        root_tr, "Edras_Vortex_ConeGold", mat_cone_gold,
        pos=(0.0, 0.08, 0.0), mesh_pid=m_cone_g, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.15), (0.04, 1.08), (0.08, 1.0), (1.0, 1.0)],
        rot_vel_deg=(0.0, 360.0, 0.0),
        alpha_stops=[(0.0, 0.0), (0.03, 0.94), (0.95, 0.94), (1.0, 0.85)],
        sorting_order=5,
    )

    # 4. Bold Black-Ink Calligraphic Outer Swirl Ribbon wrapping visibly around the golden tornado!
    m_swirl_blk = b.get_mesh("edras_vortex_swirl_blk", "vortex_swirl", rot_deg=(-90, 0, 0), scale=(1.56, 1.62, 1.56), center_xz=True, ground_y0=True)
    t_sband_ab = b.get_texture("vortex_swirl_band", 256, force_lum_alpha=False, premul_additive=False)
    mat_swirl_blk = b.make_material("edras_mat_vortex_swirl_blk", t_sband_ab, blend="alphablend", color=(0.02, 0.02, 0.03, 0.96), uv_speed=(-2.4, -0.5), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Vortex_BlackSwirl", mat_swirl_blk,
        pos=(0.0, 0.36, 0.0), mesh_pid=m_swirl_blk, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.20), (0.05, 1.05), (1.0, 1.0)],
        rot_vel_deg=(0.0, -390.0, 0.0),
        sorting_order=6,
    )

    # 5. Vibrant Golden-Yellow Mid-Funnel Wind Band (real alpha + rich yellow-gold!)
    m_swirl = b.get_mesh("edras_vortex_swirl", "vortex_swirl", rot_deg=(-90, 0, 0), scale=(1.44, 1.52, 1.44), center_xz=True, ground_y0=True)
    t_sband = b.get_texture("vortex_swirl_band", 256, force_lum_alpha=False, premul_additive=True)
    mat_swirl = b.make_material("edras_mat_vortex_swirl", t_sband, blend="additive", color=(1.00, 0.86, 0.12, 1.0), uv_speed=(2.8, -0.6), intensity=1.26)
    b.add_ps_node(
        root_tr, "Edras_Vortex_MidSwirl", mat_swirl,
        pos=(0.0, 0.44, 0.0), mesh_pid=m_swirl, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.20), (0.05, 1.05), (1.0, 1.0)],
        rot_vel_deg=(0.0, 460.0, 0.0),
        sorting_order=7,
    )

    # 6. Crisp Golden-Yellow Spiral Ribbon Lines (force_lum_alpha=False fixes white-fog bug!)
    m_ring = b.get_mesh("edras_vortex_ring", "vortex_ring_line", rot_deg=(-90, 0, 0), scale=(1.60, 1.55, 1.60), center_xz=True, ground_y0=True)
    t_swirl = b.get_texture("vortex_swirl_line", 256, force_lum_alpha=False, premul_additive=True)
    mat_ring = b.make_material("edras_mat_vortex_ring", t_swirl, blend="additive", color=(1.00, 0.88, 0.16, 1.0), uv_speed=(3.2, 0.0), intensity=1.28)
    b.add_ps_node(
        root_tr, "Edras_Vortex_SwirlLines", mat_ring,
        pos=(0.0, 0.72, 0.0), mesh_pid=m_ring, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.20), (0.05, 1.02), (1.0, 1.0)],
        rot_vel_deg=(0.0, 540.0, 0.0),
        sorting_order=8,
    )

    # 7. Ground Suction Airflow Ring pulling rich yellow-gold wind inward into the tornado base
    m_air = b.get_mesh("edras_vortex_air", "vortex_airflow", rot_deg=(-90, 0, 0), scale=(0.98, 1.0, 0.98), center_xz=True)
    t_air = b.get_texture("vortex_airflow_tex", 256, force_lum_alpha=False, premul_additive=True)
    mat_air = b.make_material("edras_mat_vortex_air", t_air, blend="additive", color=(1.00, 0.85, 0.12, 0.96), uv_speed=(-2.2, 0.0), intensity=1.25)
    b.add_ps_node(
        root_tr, "Edras_Vortex_GroundAirflow", mat_air,
        pos=(0.0, 0.07, 0.0), mesh_pid=m_air, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        rot_vel_deg=(0.0, -340.0, 0.0),
        sorting_order=4,
    )

    # 8. 3D Chinese Ink-Wash Mountain Silhouette Base + Deep Jet-Black Ink Ground Pool
    m_mtn = b.get_mesh("edras_ink_mtn", "ink_mountain", rot_deg=(-90, 0, 0), scale=(1.18, 0.98, 1.18), center_xz=True, ground_y0=True)
    t_mtn = b.get_texture("ink_mountain_tex", 256)
    mat_mtn = b.make_material("edras_mat_ink_mtn", t_mtn, blend="alphablend", color=(0.82, 0.84, 0.88, 0.96), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Vortex_InkMountain", mat_mtn,
        pos=(0.0, 0.02, 0.0), mesh_pid=m_mtn, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        sorting_order=2,
    )

    m_pool = b.get_mesh("edras_vortex_pool", "ink_ground_pool", rot_deg=(-90, 0, 0), scale=(1.48, 1.0, 1.48), center_xz=True)
    t_smoke = b.get_texture("ink_smoke_dark", 256, force_lum_alpha=True)
    mat_pool = b.make_material("edras_mat_vortex_pool", t_smoke, blend="alphablend", color=(0.02, 0.02, 0.04, 0.94), uv_speed=(0.55, 0.0), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Vortex_InkPool", mat_pool,
        pos=(0.0, 0.03, 0.0), mesh_pid=m_pool, render_mode=4, render_alignment=2,
        duration=10.0, looping=True, start_life=10.0, start_size=1.0, burst_count=1,
        rot_vel_deg=(0.0, 75.0, 0.0),
        sorting_order=1,
    )

    # 9. Rising Jet-Black Ink Splashes + Bright Yellow-Gold Feathers & Wutong Leaves whipped upward around the Funnel!
    t_inkp = b.get_texture("ink_splash_2", 128, force_lum_alpha=True)
    mat_inkp = b.make_material("edras_mat_vortex_inkp", t_inkp, blend="alphablend", color=(0.02, 0.02, 0.04, 0.94), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Vortex_InkSplashes", mat_inkp,
        pos=(0.0, 0.25, 0.0), render_mode=0, render_alignment=0,
        duration=1.5, looping=True, start_life=(0.45, 0.85), start_size=(0.30, 0.56), start_speed=(1.0, 2.2),
        rate_over_time=12.0, burst_count=0, max_particles=22,
        shape_type=4, shape_radius=0.58, shape_angle=22.0,
        vel_xyz=(0.0, 1.6, 0.0), start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 0.0), (0.15, 0.96), (0.75, 0.88), (1.0, 0.0)],
        sorting_order=8,
    )

    t_fth = b.get_texture("feather_part_tex", 256)
    mat_fth = b.make_material("edras_mat_vortex_fth", t_fth, blend="alphablend", color=(1.00, 0.88, 0.22, 0.98), intensity=1.30)
    b.add_ps_node(
        root_tr, "Edras_Vortex_Feathers", mat_fth,
        pos=(0.0, 0.25, 0.0), render_mode=0, render_alignment=0,
        duration=1.5, looping=True, start_life=(0.55, 0.95), start_size=(0.24, 0.42), start_speed=(1.0, 2.0),
        rate_over_time=11.0, burst_count=0, max_particles=22,
        shape_type=4, shape_radius=0.60, shape_angle=22.0,
        vel_xyz=(0.0, 1.5, 0.0), start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 0.0), (0.18, 1.0), (0.80, 0.9), (1.0, 0.0)],
        sorting_order=9,
    )

    t_leaf = b.get_texture("wutong_leaf_tex", 128)
    mat_leaf = b.make_material("edras_mat_vortex_leaf", t_leaf, blend="alphablend", color=(1.00, 0.86, 0.18, 0.96), intensity=1.25)
    b.add_ps_node(
        root_tr, "Edras_Vortex_Leaves", mat_leaf,
        pos=(0.0, 0.20, 0.0), render_mode=0, render_alignment=0,
        duration=1.5, looping=True, start_life=(0.60, 1.05), start_size=(0.18, 0.34), start_speed=(0.8, 1.8),
        rate_over_time=8.0, burst_count=0, max_particles=16,
        shape_type=4, shape_radius=0.68, shape_angle=25.0,
        vel_xyz=(0.0, 1.35, 0.0), start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 0.0), (0.20, 0.95), (0.80, 0.85), (1.0, 0.0)],
        sorting_order=10,
    )
    return disabled


def inject_ult_xishou_absorb(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Image] Tempest Blade vortex pickup -> Rich Yellow-Gold & Black-Ink Spiral Pillar Absorb Burst."""
    disabled = disable_donor_renderers(b.sf, root_go)

    # Bold Jet-Black Ink Spiral Band + Rich Golden-Yellow Spiral Band (real alpha channels!)
    m_sw_blk = b.get_mesh("edras_xs_swirl_blk", "vortex_swirl", rot_deg=(-90, 0, 0), scale=(1.22, 1.32, 1.22), center_xz=True, ground_y0=True)
    t_sb_ab = b.get_texture("vortex_swirl_band", 256, force_lum_alpha=False, premul_additive=False)
    mat_sw_blk = b.make_material("edras_mat_xs_swirl_blk", t_sb_ab, blend="alphablend", color=(0.02, 0.02, 0.03, 0.95), uv_speed=(-2.8, -1.2), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Absorb_BlackSwirl", mat_sw_blk,
        pos=(0.0, 0.14, 0.0), mesh_pid=m_sw_blk, render_mode=4, render_alignment=2,
        duration=0.65, looping=False, start_life=0.55, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 1.12), (0.35, 0.96), (1.0, 0.25)],
        rot_vel_deg=(0.0, -480.0, 0.0),
        alpha_stops=[(0.0, 0.96), (0.6, 0.9), (1.0, 0.0)],
        sorting_order=4,
    )

    m_sw = b.get_mesh("edras_xs_swirl", "vortex_swirl", rot_deg=(-90, 0, 0), scale=(1.12, 1.25, 1.12), center_xz=True, ground_y0=True)
    t_sb = b.get_texture("vortex_swirl_band", 256, force_lum_alpha=False, premul_additive=True)
    mat_sw = b.make_material("edras_mat_xs_swirl", t_sb, blend="additive", color=(1.00, 0.86, 0.12, 0.98), uv_speed=(3.0, -1.4), intensity=1.28)
    b.add_ps_node(
        root_tr, "Edras_Absorb_SwirlBand", mat_sw,
        pos=(0.0, 0.16, 0.0), mesh_pid=m_sw, render_mode=4, render_alignment=2,
        duration=0.65, looping=False, start_life=0.55, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 1.10), (0.35, 0.95), (1.0, 0.25)],
        rot_vel_deg=(0.0, 560.0, 0.0),
        alpha_stops=[(0.0, 1.0), (0.6, 0.9), (1.0, 0.0)],
        sorting_order=5,
    )

    m_ring = b.get_mesh("edras_xs_ring", "vortex_ring_line", rot_deg=(-90, 0, 0), scale=(1.22, 1.20, 1.22), center_xz=True, ground_y0=True)
    t_swirl = b.get_texture("vortex_swirl_line", 256, force_lum_alpha=False, premul_additive=True)
    mat_ring = b.make_material("edras_mat_xs_ring", t_swirl, blend="additive", color=(1.00, 0.88, 0.16, 1.0), uv_speed=(3.4, 0.0), intensity=1.30)
    b.add_ps_node(
        root_tr, "Edras_Absorb_Swirl", mat_ring,
        pos=(0.0, 0.28, 0.0), mesh_pid=m_ring, render_mode=4, render_alignment=2,
        duration=0.60, looping=False, start_life=0.50, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 1.05), (0.4, 0.85), (1.0, 0.20)],
        rot_vel_deg=(0.0, 620.0, 0.0),
        alpha_stops=[(0.0, 1.0), (0.55, 0.9), (1.0, 0.0)],
        sorting_order=6,
    )

    t_fth = b.get_texture("feather_part_tex", 256)
    mat_fth = b.make_material("edras_mat_xs_fth", t_fth, blend="alphablend", color=(1.00, 0.88, 0.20, 1.0), intensity=1.30)
    b.add_ps_node(
        root_tr, "Edras_Absorb_Feathers", mat_fth,
        pos=(0.0, 0.50, 0.0), render_mode=0, render_alignment=0,
        duration=0.7, looping=False, start_life=(0.35, 0.60), start_size=(0.30, 0.52), start_speed=(2.0, 4.2),
        burst_count=12, max_particles=18, shape_type=0, shape_radius=0.3,
        start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 1.0), (0.7, 0.9), (1.0, 0.0)],
        sorting_order=7,
    )

    t_ink = b.get_texture("ink_splash_2", 128, force_lum_alpha=True)
    mat_ink = b.make_material("edras_mat_xs_ink", t_ink, blend="alphablend", color=(0.02, 0.02, 0.04, 0.96), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Absorb_Ink", mat_ink,
        pos=(0.0, 0.45, 0.0), render_mode=0, render_alignment=0,
        duration=0.55, looping=False, start_life=(0.25, 0.48), start_size=(0.35, 0.65), start_speed=(1.8, 3.8),
        burst_count=10, max_particles=16, shape_type=0, shape_radius=0.25,
        start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 0.96), (0.65, 0.85), (1.0, 0.0)],
        sorting_order=5,
    )
    return disabled


def inject_ult_yujingkuang(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Video 2] Ultimate Ground Channel Circle -> Black-White Ink Lotus Ring + Swirling Ink Pool!"""
    m_pool = b.get_mesh("edras_ult_pool", "ink_ground_pool", rot_deg=(-90, 0, 0), scale=(2.8, 1.0, 2.8), center_xz=True)
    t_he = b.get_texture("ink_smoke_he", 256, force_lum_alpha=True)
    mat_pool = b.make_material("edras_mat_ult_pool", t_he, blend="alphablend", color=(0.04, 0.05, 0.08, 0.72), uv_speed=(0.4, 0.0), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Ult_InkPool", mat_pool,
        pos=(0.0, 0.04, 0.0), mesh_pid=m_pool, render_mode=4, render_alignment=2,
        duration=1.6, looping=False, start_life=1.55, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.35), (0.18, 1.05), (0.85, 1.0), (1.0, 0.85)],
        rot_vel_deg=(0.0, 42.0, 0.0),
        alpha_stops=[(0.0, 0.0), (0.12, 0.82), (0.82, 0.75), (1.0, 0.0)],
        sorting_order=1,
    )

    # Expanding Black-White Ink Lotus Shockwave Ring (kuosan01 — Video 2 f2-f3!)
    m_lotus = b.get_mesh("edras_ult_lotus", "ink_lotus_ring", rot_deg=(-90, 0, 0), scale=(1.15, 0.85, 1.15), center_xz=True, ground_y0=True)
    t_lotus = b.get_texture("ink_lotus_wave", 256, force_lum_alpha=True, premul_additive=True)
    mat_lotus_w = b.make_material("edras_mat_ult_lotus_w", t_lotus, blend="additive", color=(1.0, 0.96, 0.78, 0.95), uv_speed=(0.6, 0.0), intensity=1.5)
    b.add_ps_node(
        root_tr, "Edras_Ult_InkLotusRing", mat_lotus_w,
        pos=(0.0, 0.06, 0.0), mesh_pid=m_lotus, render_mode=4, render_alignment=2,
        duration=0.95, looping=False, start_life=0.85, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.25), (0.35, 1.05), (1.0, 1.25)],
        rot_vel_deg=(0.0, 90.0, 0.0),
        alpha_stops=[(0.0, 0.9), (0.45, 1.0), (1.0, 0.0)],
        sorting_order=3,
    )

    # Swirling Champagne-Gold Perimeter Band (ink_ground_ring2)
    m_ring = b.get_mesh("edras_ult_ring2", "ink_ground_ring", rot_deg=(0, 0, 0), scale=(5.8, 1.0, 5.8), center_xz=True)
    t_r2 = b.get_texture("ink_ground_ring2", 256, force_lum_alpha=True, premul_additive=True)
    mat_r2 = b.make_material("edras_mat_ult_ring2", t_r2, blend="additive", color=(1.0, 0.93, 0.56, 0.85), uv_speed=(0.8, 0.0), intensity=1.35)
    b.add_ps_node(
        root_tr, "Edras_Ult_GoldPerimeter", mat_r2,
        pos=(0.0, 0.08, 0.0), mesh_pid=m_ring, render_mode=4, render_alignment=2,
        duration=1.6, looping=False, start_life=1.5, start_size=1.0, burst_count=1,
        rot_vel_deg=(0.0, -35.0, 0.0),
        alpha_stops=[(0.0, 0.0), (0.15, 0.9), (0.85, 0.8), (1.0, 0.0)],
        sorting_order=4,
    )
    return set()


def inject_ult_daozhen_wings(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Video 2] Ultimate Mid-Air Cast -> REAL Bone-Animated Giant Golden Phoenix Wings + Real Flapping Palette-Unified Golden Phoenix!"""
    disabled = disable_donor_renderers(b.sf, root_go)

    # 1. REAL Bone-Animated Giant Unfurling 3D Champagne-Gold Phoenix Wings (starts at 0.08 -> BURSTS WIDE OPEN on frame 0!)
    t_wings = b.get_texture("wings_big_diffuse", 256, palette_unify=True)
    mat_wings = b.make_material("edras_mat_ult_wings", t_wings, blend="alphablend", color=(1.0, 0.97, 0.84, 0.98), intensity=1.40)
    b.add_animated_rig_node(
        root_tr, "Edras_Ult_AnimWings", "wings", "wings_unfurl", mat_wings,
        pos=(0.0, -0.75, -0.95), rot_deg=(0.0, 180.0, 0.0), scale=(1.32, 1.32, 1.32),
        target_dur=1.45, t_start_frac=0.08, t_end_frac=0.38, loop=False,
        fade_in_frac=0.04, fade_out_frac=0.14, hide_at_end=True,
    )

    # 2. GPU UV-Scrolling Blazing Champagne-Gold Wing Streaks overlaid on BOTH Left & Right Giant Wings
    m_wg1 = b.get_mesh("edras_ult_wg1", "phoenix_wing_glow1", rot_deg=(0, 180, 0), scale=(1.35, 1.35, 1.35))
    m_wg3 = b.get_mesh("edras_ult_wg3", "phoenix_wing_glow3", rot_deg=(0, 180, 0), scale=(1.35, 1.35, 1.35))
    t_wstr = b.get_texture("wings_big_streak", 256, force_lum_alpha=True, premul_additive=True)
    mat_wg = b.make_material("edras_mat_ult_wg", t_wstr, blend="additive", color=(1.0, 0.94, 0.62, 0.96), uv_speed=(2.0, 0.0), intensity=1.65)
    for idx, mp in enumerate((m_wg1, m_wg3)):
        b.add_ps_node(
            root_tr, f"Edras_Ult_WingGlow_{idx}", mat_wg,
            pos=(0.0, 1.45, -0.35), mesh_pid=mp, render_mode=4, render_alignment=2,
            duration=1.45, looping=False, start_life=1.38, start_size=1.0, burst_count=1,
            size_curve=[(0.0, 0.35), (0.14, 1.10), (0.78, 1.15), (1.0, 0.45)],
            alpha_stops=[(0.0, 0.2), (0.08, 0.96), (0.78, 0.88), (1.0, 0.0)],
            sorting_order=6,
        )

    # 2b. Sweeping Golden Wing-Trail Ribbon framing the Ultimate Wings (unmistakable silhouette!)
    m_wt = b.get_mesh("edras_ult_wtrail", "wing_trail", rot_deg=(0, 180, 0), scale=(0.76, 0.62, 0.76), center_xz=True)
    t_ft = b.get_texture("feather_trail_tex", 256, force_lum_alpha=True, premul_additive=True)
    mat_wt = b.make_material("edras_mat_ult_wtrail", t_ft, blend="additive", color=(1.0, 0.95, 0.66, 0.92), uv_speed=(0.0, -2.4), intensity=1.55)
    b.add_ps_node(
        root_tr, "Edras_Ult_WingTrail", mat_wt,
        pos=(0.0, 1.35, -0.30), mesh_pid=m_wt, render_mode=4, render_alignment=2,
        duration=1.40, looping=False, start_life=1.32, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.40), (0.16, 1.05), (0.78, 1.08), (1.0, 0.45)],
        alpha_stops=[(0.0, 0.0), (0.10, 0.92), (0.78, 0.80), (1.0, 0.0)],
        sorting_order=5,
    )

    # 3. REAL Bone-Animated Flapping Golden Phoenix Spirit (prominent scale & elevated above Ling!)
    t_phx = b.get_texture("phoenix_diffuse", 256, palette_unify=True)
    mat_phx = b.make_material("edras_mat_ult_phx", t_phx, blend="alphablend", color=(1.0, 0.97, 0.86, 0.98), intensity=1.45)
    b.add_animated_rig_node(
        root_tr, "Edras_Ult_AnimPhoenix", "phoenix", "skill3_soar", mat_phx,
        pos=(0.0, 1.25, 0.20), rot_deg=(0.0, 0.0, 0.0), scale=(0.82, 0.82, 0.82),
        target_dur=1.40, t_start_frac=0.0, t_end_frac=0.92, loop=False,
        fade_in_frac=0.05, fade_out_frac=0.14, hide_at_end=True,
    )

    # 4. Champagne-Gold Feathers Burst
    t_fth = b.get_texture("feather_part_tex", 256)
    mat_fth = b.make_material("edras_mat_ult_fth", t_fth, blend="alphablend", color=(1.0, 0.96, 0.80, 0.98), intensity=1.3)
    b.add_ps_node(
        root_tr, "Edras_Ult_Feathers", mat_fth,
        pos=(0.0, 1.5, 0.0), render_mode=0, render_alignment=0,
        duration=1.2, looping=False, start_life=(0.6, 1.1), start_size=(0.32, 0.58), start_speed=(1.8, 4.2),
        rate_over_time=18.0, burst_count=14, max_particles=38,
        shape_type=0, shape_radius=0.8, start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 0.0), (0.15, 1.0), (0.75, 0.9), (1.0, 0.0)],
        sorting_order=8,
    )
    return disabled


def inject_ult_luodi_slam(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Video 2] Ultimate Landing Slam -> Ink-Lotus Explosion + Wing Flare + Ink Mountains + Feathers!"""
    # Disable ALL donor Neobeast rings (`011`/`011_3` red rings + `longtou1_mllow`) -> 100% pure Edras slam!
    disabled = disable_donor_renderers(b.sf, root_go)

    # 1. Black-White Ink Lotus Shockwave Explosion (kuosan_moshui)
    m_burst = b.get_mesh("edras_luodi_burst", "ink_burst_wave", rot_deg=(-90, 0, 0), scale=(1.55, 1.2, 1.55), center_xz=True, ground_y0=True)
    t_lotus = b.get_texture("ink_lotus_wave", 256, force_lum_alpha=True)
    mat_blk = b.make_material("edras_mat_luodi_ink", t_lotus, blend="alphablend", color=(0.04, 0.05, 0.08, 0.92), uv_speed=(0.8, 0.0), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Luodi_InkBurst", mat_blk,
        pos=(0.0, 0.06, 0.0), mesh_pid=m_burst, render_mode=4, render_alignment=2,
        duration=0.85, looping=False, start_life=0.75, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.20), (0.28, 1.35), (1.0, 1.75)],
        alpha_stops=[(0.0, 0.95), (0.45, 0.85), (1.0, 0.0)],
        sorting_order=3,
    )

    # 2. Blazing Champagne-Gold Wing-Wave Burst (Ef_chibang_01)
    m_wb = b.get_mesh("edras_luodi_wb", "phoenix_wing_burst", rot_deg=(-90, 0, 0), scale=(0.85, 0.85, 0.85), center_xz=True)
    t_wb = b.get_texture("wings_burst_tex", 128, force_lum_alpha=True, premul_additive=True)
    mat_wb = b.make_material("edras_mat_luodi_wb", t_wb, blend="additive", color=(1.0, 0.94, 0.58, 1.0), intensity=1.6)
    b.add_ps_node(
        root_tr, "Edras_Luodi_GoldBurst", mat_wb,
        pos=(0.0, 0.14, 0.0), mesh_pid=m_wb, render_mode=4, render_alignment=2,
        duration=0.75, looping=False, start_life=0.65, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.25), (0.25, 1.25), (1.0, 1.55)],
        rot_vel_deg=(0.0, 110.0, 0.0),
        alpha_stops=[(0.0, 1.0), (0.4, 0.9), (1.0, 0.0)],
        sorting_order=5,
    )

    # 3. Impact Ink Mountain Ring Silhouette (shan/obj02)
    m_mtn = b.get_mesh("edras_luodi_mtn", "ink_mountain", rot_deg=(-90, 0, 0), scale=(2.2, 1.45, 2.2), center_xz=True, ground_y0=True)
    t_mtn = b.get_texture("ink_mountain_tex", 256)
    mat_mtn = b.make_material("edras_mat_luodi_mtn", t_mtn, blend="alphablend", color=(0.90, 0.92, 0.96, 0.88), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Luodi_InkMountain", mat_mtn,
        pos=(0.0, 0.02, 0.0), mesh_pid=m_mtn, render_mode=4, render_alignment=2,
        duration=1.1, looping=False, start_life=1.05, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.45), (0.18, 1.05), (0.75, 1.0), (1.0, 0.70)],
        alpha_stops=[(0.0, 0.0), (0.12, 0.92), (0.68, 0.85), (1.0, 0.0)],
        sorting_order=2,
    )

    # 4. Radial Pale Gold Wutong Leaves
    t_leaf = b.get_texture("wutong_leaf_tex", 128)
    mat_leaf = b.make_material("edras_mat_luodi_leaf", t_leaf, blend="alphablend", color=(1.0, 0.96, 0.80, 1.0), intensity=1.2)
    b.add_ps_node(
        root_tr, "Edras_Luodi_Leaves", mat_leaf,
        pos=(0.0, 0.35, 0.0), render_mode=0, render_alignment=0,
        duration=1.0, looping=False, start_life=(0.55, 0.95), start_size=(0.28, 0.50), start_speed=(3.0, 6.2),
        burst_count=18, max_particles=24, shape_type=10, shape_radius=0.8,
        start_rot_z_deg=(-180.0, 180.0), gravity=0.25,
        alpha_stops=[(0.0, 1.0), (0.7, 0.95), (1.0, 0.0)],
        sorting_order=7,
    )
    return disabled


def inject_skill2_phoenix_dash(b: VfxBundleBuilder, root_tr: int, root_go: int, length_scale: float = 0.36) -> set[int]:
    """[Ref Video 1] Skill 2 Ground Dash & Crit Thrust -> Crisp GPU UV-Scrolling Gold-Ink Corridor + Real Bone-Animated Flapping Golden Phoenix!"""
    disabled = disable_donor_renderers(b.sf, root_go)
    ratio = length_scale / 0.36

    # 1. Straight-Line Champagne-Gold Energy Path (GPU AdditiveUV_ML scrolling swiftly forward!)
    m_path = b.get_mesh("edras_dash_path", "dash_path_ribbon", rot_deg=(-90, 0, 0), scale=(0.38, 0.38, length_scale), center_xz=False)
    t_gp = b.get_texture("dash_gold_path", 128, force_lum_alpha=True, premul_additive=True)
    mat_gp = b.make_material("edras_mat_dash_gold", t_gp, blend="additive", color=(1.0, 0.94, 0.60, 1.0), uv_speed=(0.0, -3.2), intensity=1.65)
    b.add_ps_node(
        root_tr, "Edras_Dash_GoldBeam", mat_gp,
        pos=(0.0, 0.35, 0.0), mesh_pid=m_path, render_mode=4, render_alignment=2,
        duration=0.40, looping=False, start_life=0.38, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.65), (0.18, 1.05), (1.0, 0.70)],
        alpha_stops=[(0.0, 0.95), (0.55, 0.90), (1.0, 0.0)],
        sorting_order=5,
    )

    # 2. Framing Calligraphic Black Ink Corridor (GPU BlendedUV_ML!)
    t_ip = b.get_texture("dash_ink_path", 128, force_lum_alpha=True)
    mat_ip = b.make_material("edras_mat_dash_ink", t_ip, blend="alphablend", color=(0.04, 0.05, 0.08, 0.90), uv_speed=(0.0, -2.6), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Dash_InkCorridor", mat_ip,
        pos=(0.0, 0.30, 0.0), scale=(1.15, 1.10, 1.02), mesh_pid=m_path, render_mode=4, render_alignment=2,
        duration=0.42, looping=False, start_life=0.40, start_size=1.0, burst_count=1,
        alpha_stops=[(0.0, 0.92), (0.55, 0.82), (1.0, 0.0)],
        sorting_order=3,
    )

    # 3. REAL Bone-Animated Flapping Golden Phoenix (102 bones, 100% Champagne-Gold & Sumi-e Ink palette!)
    t_phx = b.get_texture("phoenix_diffuse", 256, palette_unify=True)
    mat_phx = b.make_material("edras_mat_dash_phx", t_phx, blend="alphablend", color=(1.0, 0.97, 0.86, 0.98), intensity=1.45)
    sc_phx = 0.42 * ratio
    b.add_animated_rig_node(
        root_tr, "Edras_Dash_AnimPhoenix", "phoenix", "skill2_swoop", mat_phx,
        pos=(0.0, 0.10, 0.25), rot_deg=(0.0, 0.0, 0.0), scale=(sc_phx, 0.42, sc_phx),
        target_dur=0.46, t_start_frac=0.0, t_end_frac=0.62, loop=False,
        fade_in_frac=0.06, fade_out_frac=0.18, hide_at_end=True,
    )

    # 4. Calligraphic Black Ink Splatter & Pale Gold Feathers along the thrust (snappy for Skill 2 spam!)
    t_ink = b.get_texture("ink_splash_2", 128, force_lum_alpha=True)
    mat_ink = b.make_material("edras_mat_dash_splat", t_ink, blend="alphablend", color=(0.04, 0.05, 0.08, 0.92), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Dash_InkSplatter", mat_ink,
        pos=(0.0, 0.90, 1.6), render_mode=0, render_alignment=0,
        duration=0.38, looping=False, start_life=(0.22, 0.38), start_size=(0.35, 0.72), start_speed=(1.5, 4.0),
        burst_count=9, max_particles=16, shape_type=5, shape_scale=(0.45, 0.45, 2.2),
        start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 0.95), (0.65, 0.80), (1.0, 0.0)],
        sorting_order=4,
    )

    t_fth = b.get_texture("feather_part_tex", 256)
    mat_fth = b.make_material("edras_mat_dash_fth", t_fth, blend="alphablend", color=(1.0, 0.96, 0.80, 1.0), intensity=1.35)
    b.add_ps_node(
        root_tr, "Edras_Dash_Feathers", mat_fth,
        pos=(0.0, 0.95, 1.4), render_mode=0, render_alignment=0,
        duration=0.42, looping=False, start_life=(0.28, 0.48), start_size=(0.26, 0.48), start_speed=(1.2, 3.5),
        burst_count=10, max_particles=18, shape_type=5, shape_scale=(0.5, 0.4, 2.5),
        start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 1.0), (0.7, 0.9), (1.0, 0.0)],
        sorting_order=8,
    )
    return disabled


def inject_skill2_wall_dive(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Video 3 f12-f13] Skill 2 Wall-Dive Slam -> Sweeping Phoenix-Wing Arc Slash + Black-White Ink Lotus!"""
    disabled = disable_donor_renderers(b.sf, root_go)

    # 1. Wide Black-Ink Outer Sword Arc (slash_ink_outer + black brushstroke slash_gold_tex!)
    m_arc_ink = b.get_mesh("edras_dive_arc_ink", "slash_ink_outer", rot_deg=(-90, 0, 0), scale=(0.44, 0.44, 0.44), center_xz=True)
    t_blk = b.get_texture("slash_gold_tex", 256)  # Visually verified black calligraphic brush stroke!
    mat_blk = b.make_material("edras_mat_dive_blk", t_blk, blend="alphablend", color=(0.04, 0.05, 0.08, 0.94), uv_speed=(1.5, 0.0), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Dive_InkArc", mat_blk,
        pos=(0.0, 0.55, 0.0), mesh_pid=m_arc_ink, render_mode=4, render_alignment=2,
        duration=0.55, looping=False, start_life=0.50, start_size=1.0, burst_count=1,
        rot_vel_deg=(0.0, 260.0, 0.0),
        size_curve=[(0.0, 0.55), (0.25, 1.08), (1.0, 1.18)],
        alpha_stops=[(0.0, 0.95), (0.55, 0.85), (1.0, 0.0)],
        sorting_order=3,
    )

    # 2. Radiant Champagne-Gold Crescent Slash (slash_gold_arc + golden brushstroke slash_ink_tex!)
    m_arc_g = b.get_mesh("edras_dive_arc_g", "slash_gold_arc", rot_deg=(-90, 0, 0), scale=(0.66, 0.66, 0.66), center_xz=True)
    t_gld = b.get_texture("slash_ink_tex", 128, premul_additive=True)  # Visually verified bright gold brush stroke!
    mat_gld = b.make_material("edras_mat_dive_gld", t_gld, blend="additive", color=(1.0, 0.94, 0.58, 1.0), uv_speed=(1.8, 0.0), intensity=1.6)
    b.add_ps_node(
        root_tr, "Edras_Dive_GoldArc", mat_gld,
        pos=(0.0, 0.62, 0.0), mesh_pid=m_arc_g, render_mode=4, render_alignment=2,
        duration=0.50, looping=False, start_life=0.45, start_size=1.0, burst_count=1,
        rot_vel_deg=(0.0, 320.0, 0.0),
        size_curve=[(0.0, 0.60), (0.25, 1.10), (1.0, 1.20)],
        alpha_stops=[(0.0, 1.0), (0.50, 0.92), (1.0, 0.0)],
        sorting_order=5,
    )

    # 3. Stylized Golden-Ink Phoenix Feathers sweeping around the Slash (slash_feathers + slash_feather_gold!)
    m_sf = b.get_mesh("edras_dive_fth", "slash_feathers", rot_deg=(-90, 0, 0), scale=(0.62, 0.62, 0.62), center_xz=True)
    t_sf = b.get_texture("slash_feather_gold", 256)
    mat_sf = b.make_material("edras_mat_dive_sf", t_sf, blend="alphablend", color=(1.0, 0.97, 0.84, 0.96), intensity=1.35)
    b.add_ps_node(
        root_tr, "Edras_Dive_PhoenixFeathersArc", mat_sf,
        pos=(0.0, 0.68, 0.0), mesh_pid=m_sf, render_mode=4, render_alignment=2,
        duration=0.60, looping=False, start_life=0.55, start_size=1.0, burst_count=1,
        rot_vel_deg=(0.0, 290.0, 0.0),
        alpha_stops=[(0.0, 0.95), (0.60, 0.90), (1.0, 0.0)],
        sorting_order=6,
    )

    # 4. Black-White Ink Lotus Ground Ripple (kuosan_moshui)
    m_wave = b.get_mesh("edras_dive_wave", "ink_burst_wave", rot_deg=(-90, 0, 0), scale=(1.15, 0.85, 1.15), center_xz=True, ground_y0=True)
    t_lotus = b.get_texture("ink_lotus_wave", 256, force_lum_alpha=True, premul_additive=True)
    mat_wave = b.make_material("edras_mat_dive_wave", t_lotus, blend="additive", color=(1.0, 0.96, 0.78, 0.95), intensity=1.45)
    b.add_ps_node(
        root_tr, "Edras_Dive_InkLotusWave", mat_wave,
        pos=(0.0, 0.05, 0.0), mesh_pid=m_wave, render_mode=4, render_alignment=2,
        duration=0.65, looping=False, start_life=0.60, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.25), (0.30, 1.15), (1.0, 1.45)],
        alpha_stops=[(0.0, 0.95), (0.45, 0.85), (1.0, 0.0)],
        sorting_order=4,
    )
    return disabled


def inject_skill1_takeoff_phoenix(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Video 3 f11] Skill 1 Wall-Jump Takeoff -> Ink Lotus Ripple + Palette-Unified Golden Phoenix Afterimage!"""
    m_phx = b.get_mesh("edras_s1_phx", "phoenix_body", rot_deg=(0, 0, 0), scale=(0.48, 0.48, 0.48), center_xz=True)
    t_phx = b.get_texture("phoenix_diffuse", 256, palette_unify=True)
    mat_phx = b.make_material("edras_mat_s1_phx", t_phx, blend="alphablend", color=(1.0, 0.96, 0.82, 0.92), intensity=1.35)
    b.add_ps_node(
        root_tr, "Edras_S1_PhoenixAfterimage", mat_phx,
        pos=(0.0, 0.65, 0.0), mesh_pid=m_phx, render_mode=4, render_alignment=2,
        duration=0.55, looping=False, start_life=0.50, start_size=1.0, burst_count=1,
        vel_xyz=(0.0, 0.6, 0.0),
        size_curve=[(0.0, 0.65), (0.25, 1.05), (1.0, 0.45)],
        alpha_stops=[(0.0, 0.92), (0.45, 0.75), (1.0, 0.0)],
        sorting_order=5,
    )

    m_lotus = b.get_mesh("edras_s1_lotus", "ink_lotus_ring", rot_deg=(-90, 0, 0), scale=(0.48, 0.48, 0.48), center_xz=True, ground_y0=True)
    t_lotus = b.get_texture("ink_lotus_wave", 256, force_lum_alpha=True)
    mat_ink = b.make_material("edras_mat_s1_ink", t_lotus, blend="alphablend", color=(0.05, 0.06, 0.09, 0.85), uv_speed=(0.8, 0.0), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_S1_InkRipple", mat_ink,
        pos=(0.0, 0.04, 0.0), mesh_pid=m_lotus, render_mode=4, render_alignment=2,
        duration=0.50, looping=False, start_life=0.45, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.30), (0.35, 1.05), (1.0, 1.35)],
        alpha_stops=[(0.0, 0.90), (0.50, 0.75), (1.0, 0.0)],
        sorting_order=3,
    )
    return set()


def inject_skill1_jump_feathers(b: VfxBundleBuilder, root_tr: int, root_go: int) -> set[int]:
    """[Ref Video 3] Skill 1 Airborne Wall-Leap -> ZERO Parachute! Replaced by REAL Unfurling Golden Phoenix Wings + Feathers + Wutong Leaves + Ink Wind!"""
    # Completely kill Neobeast parachute (`84_skin08_mesh_01`) and all donor renderers!
    disabled = disable_donor_renderers(b.sf, root_go)

    # 1. REAL Bone-Animated Golden Phoenix Wings bursting WIDE OPEN immediately on frame 0 (t_start=0.08 skips folded intro!)
    t_wings = b.get_texture("wings_big_diffuse", 256, palette_unify=True)
    mat_wings = b.make_material("edras_mat_tiao_wings", t_wings, blend="alphablend", color=(1.0, 0.97, 0.84, 0.98), intensity=1.42)
    b.add_animated_rig_node(
        root_tr, "Edras_Tiao_PhoenixWings", "wings", "wings_unfurl", mat_wings,
        pos=(0.0, -0.42, -0.58), rot_deg=(0.0, 180.0, 0.0), scale=(0.98, 0.98, 0.98),
        target_dur=0.68, t_start_frac=0.08, t_end_frac=0.32, loop=False,
        fade_in_frac=0.04, fade_out_frac=0.16, hide_at_end=True,
    )

    # 2. Symmetrical Left + Right GPU UV-Scrolling Golden Wing-Streak Aura around BOTH Phoenix Wings!
    m_wg1 = b.get_mesh("edras_tiao_wg1", "phoenix_wing_glow1", rot_deg=(0, 180, 0), scale=(0.96, 0.96, 0.96))
    m_wg3 = b.get_mesh("edras_tiao_wg3", "phoenix_wing_glow3", rot_deg=(0, 180, 0), scale=(0.96, 0.96, 0.96))
    t_wstr = b.get_texture("wings_big_streak", 256, force_lum_alpha=True, premul_additive=True)
    mat_wg = b.make_material("edras_mat_tiao_wg", t_wstr, blend="additive", color=(1.0, 0.94, 0.62, 0.95), uv_speed=(2.2, 0.0), intensity=1.60)
    for idx, mp in enumerate((m_wg1, m_wg3)):
        b.add_ps_node(
            root_tr, f"Edras_Tiao_WingGlow_{idx}", mat_wg,
            pos=(0.0, 1.05, -0.25), mesh_pid=mp, render_mode=4, render_alignment=2,
            duration=0.72, looping=False, start_life=0.66, start_size=1.0, burst_count=1,
            size_curve=[(0.0, 0.45), (0.14, 1.08), (0.76, 1.04), (1.0, 0.35)],
            alpha_stops=[(0.0, 0.3), (0.08, 0.95), (0.75, 0.85), (1.0, 0.0)],
            sorting_order=5,
        )

    # 2b. Unmistakable GPU UV-Scrolling Golden Phoenix Wing-Trail streaming behind the aerial leap!
    m_wt = b.get_mesh("edras_tiao_wtrail", "wing_trail", rot_deg=(0, 180, 0), scale=(0.52, 0.42, 0.52), center_xz=True)
    t_ft = b.get_texture("feather_trail_tex", 256, force_lum_alpha=True, premul_additive=True)
    mat_wt = b.make_material("edras_mat_tiao_wtrail", t_ft, blend="additive", color=(1.0, 0.95, 0.66, 0.95), uv_speed=(0.0, -2.8), intensity=1.60)
    b.add_ps_node(
        root_tr, "Edras_Tiao_WingTrail", mat_wt,
        pos=(0.0, 1.02, -0.35), mesh_pid=m_wt, render_mode=4, render_alignment=2,
        duration=0.70, looping=False, start_life=0.64, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.45), (0.15, 1.06), (0.75, 1.02), (1.0, 0.40)],
        alpha_stops=[(0.0, 0.2), (0.10, 0.92), (0.75, 0.80), (1.0, 0.0)],
        sorting_order=4,
    )

    # 3. Pale Gold Phoenix Feathers trailing behind Edras in world space
    t_fth = b.get_texture("feather_part_tex", 256)
    mat_fth = b.make_material("edras_mat_tiao_fth", t_fth, blend="alphablend", color=(1.0, 0.96, 0.80, 0.96), intensity=1.32)
    b.add_ps_node(
        root_tr, "Edras_Tiao_Feathers", mat_fth,
        pos=(0.0, 0.95, -0.15), render_mode=0, render_alignment=0,
        duration=0.80, looping=False, start_life=(0.40, 0.72), start_size=(0.24, 0.44), start_speed=(0.8, 2.2),
        rate_over_time=24.0, burst_count=8, max_particles=28,
        shape_type=0, shape_radius=0.45, start_rot_z_deg=(-180.0, 180.0), move_with_transform=1,
        alpha_stops=[(0.0, 1.0), (0.7, 0.9), (1.0, 0.0)],
        sorting_order=6,
    )

    # 4. Golden Wutong Leaves drifting off the wings
    t_leaf = b.get_texture("wutong_leaf_tex", 128)
    mat_leaf = b.make_material("edras_mat_tiao_leaf", t_leaf, blend="alphablend", color=(1.0, 0.96, 0.80, 0.96), intensity=1.22)
    b.add_ps_node(
        root_tr, "Edras_Tiao_Leaves", mat_leaf,
        pos=(0.0, 0.85, -0.15), render_mode=0, render_alignment=0,
        duration=0.80, looping=False, start_life=(0.45, 0.80), start_size=(0.22, 0.38), start_speed=(0.6, 1.8),
        rate_over_time=14.0, burst_count=5, max_particles=20,
        shape_type=0, shape_radius=0.50, start_rot_z_deg=(-180.0, 180.0), move_with_transform=1, gravity=0.15,
        alpha_stops=[(0.0, 1.0), (0.75, 0.85), (1.0, 0.0)],
        sorting_order=7,
    )

    # 5. Subtle Sumi-e Ink Wind Wisps framing the aerial leap
    t_ink = b.get_texture("ink_splash_2", 128, force_lum_alpha=True)
    mat_ink = b.make_material("edras_mat_tiao_ink", t_ink, blend="alphablend", color=(0.05, 0.06, 0.09, 0.78), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Tiao_InkWind", mat_ink,
        pos=(0.0, 0.90, -0.20), render_mode=0, render_alignment=0,
        duration=0.70, looping=False, start_life=(0.30, 0.55), start_size=(0.30, 0.58), start_speed=(0.8, 2.0),
        rate_over_time=10.0, burst_count=4, max_particles=14,
        shape_type=0, shape_radius=0.40, start_rot_z_deg=(-180.0, 180.0), move_with_transform=1,
        alpha_stops=[(0.0, 0.85), (0.65, 0.65), (1.0, 0.0)],
        sorting_order=4,
    )
    return disabled


def inject_basic_attack_slash(b: VfxBundleBuilder, root_tr: int, root_go: int, variant: int) -> set[int]:
    """Basic Attack 1/2/3 -> Black-Ink & Yellow-Gold Sword Crescent Arcs synchronized 1:1 to Edras's FK sword-tip swings!
    Verified directly via Forward Kinematics on Bone_Weapon_06 (sword tip) in Atk1/Atk2/Atk3:
      - variant 1 (attack1): Right-to-Left downward cleave (peak 0.200..0.233s, yaw +84 -> -10 deg, Y=1.49..0.91m)
        -> start_delay=0.155s, X-mirrored mesh (leading edge on left), ry=+75 deg, rot_vel=-340 deg/s!
      - variant 2 (attack2): Left-to-Right upward backhand slash (peak 0.200..0.233s, yaw +46 -> +115 deg, Y=0.67..1.20m)
        -> start_delay=0.165s, standard mesh (leading edge on right), ry=-48 deg, rot_vel=+350 deg/s!
      - variant 3 (attack3): Explosive Left-to-Right horizontal 360 spin (peak 0.133..0.200s, yaw -64 -> +102 deg, Y=0.92..1.38m)
        -> start_delay=0.110s, standard mesh, ry=-72 deg, rot_vel=+460 deg/s!
    Uses static UVs (uv_speed=(0,0)) so the sharp blade leading edge stays 100% locked to the sword tip with zero UV wrap drift!
    """
    disabled = disable_donor_renderers(b.sf, root_go)

    if variant == 1:
        # Right-to-Left downward diagonal slash (mirrors mesh on X so sharp U=0 leading edge leads toward -X!)
        delay = 0.155
        life = 0.24
        pos = (0.0, 1.18, 0.28)
        tilt = (10.0, 75.0, 26.0)
        sc = 0.35
        sx_sign = -1.0
        flip_w = True
        spin = -340.0
    elif variant == 2:
        # Left-to-Right upward backhand slash
        delay = 0.165
        life = 0.25
        pos = (0.0, 0.94, 0.26)
        tilt = (-14.0, -48.0, 22.0)
        sc = 0.36
        sx_sign = 1.0
        flip_w = False
        spin = 350.0
    else:
        # Huge Left-to-Right horizontal spin finisher
        delay = 0.110
        life = 0.28
        pos = (0.0, 1.12, 0.30)
        tilt = (-6.0, -72.0, 10.0)
        sc = 0.42
        sx_sign = 1.0
        flip_w = False
        spin = 460.0

    # 1. Deep Calligraphic Jet-Black Ink Outer Rim (locked UVs -> blade tip hugs Edras's sword!)
    m_ink = b.get_mesh(
        f"edras_atk{variant}_ink", "slash_ink_outer",
        rot_deg=(-90, 0, 0), scale=(sx_sign * sc, sc, sc), center_xz=True, flip_winding=flip_w,
    )
    t_blk = b.get_texture("slash_gold_tex", 256)
    mat_blk = b.make_material(f"edras_mat_atk{variant}_blk", t_blk, blend="alphablend", color=(0.02, 0.02, 0.03, 0.96), uv_speed=(0.0, 0.0), intensity=1.0)
    b.add_ps_node(
        root_tr, f"Edras_Atk{variant}_InkArc", mat_blk,
        pos=pos, rot_deg=tilt, mesh_pid=m_ink, render_mode=4, render_alignment=2,
        duration=life + 0.10, looping=False, start_delay=delay, start_life=life, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.72), (0.28, 1.06), (1.0, 1.14)],
        rot_vel_deg=(0.0, spin, 0.0),
        alpha_stops=[(0.0, 0.96), (0.55, 0.90), (1.0, 0.0)],
        sorting_order=3,
    )

    # 2. Vibrant Yellow-Gold Inner Slash Crescent (synced identically in delay, tilt, & angular speed!)
    m_gld = b.get_mesh(
        f"edras_atk{variant}_gld", "slash_gold_arc",
        rot_deg=(-90, 0, 0), scale=(sx_sign * sc * 1.48, sc * 1.48, sc * 1.48), center_xz=True, flip_winding=flip_w,
    )
    t_gld = b.get_texture("slash_ink_tex", 128, premul_additive=True)
    mat_gld = b.make_material(f"edras_mat_atk{variant}_gld", t_gld, blend="additive", color=(1.00, 0.87, 0.16, 1.0), uv_speed=(0.0, 0.0), intensity=1.35)
    b.add_ps_node(
        root_tr, f"Edras_Atk{variant}_GoldArc", mat_gld,
        pos=(pos[0], pos[1] + 0.02, pos[2]), rot_deg=tilt, mesh_pid=m_gld, render_mode=4, render_alignment=2,
        duration=life + 0.08, looping=False, start_delay=delay, start_life=life * 0.94, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.74), (0.28, 1.06), (1.0, 1.14)],
        rot_vel_deg=(0.0, spin, 0.0),
        alpha_stops=[(0.0, 1.0), (0.52, 0.92), (1.0, 0.0)],
        sorting_order=5,
    )

    # 3. Stylized Black-and-Gold Phoenix Feather Accent trailing cleanly along the exact same sword arc!
    m_sf = b.get_mesh(
        f"edras_atk{variant}_sf", "slash_feathers",
        rot_deg=(-90, 0, 0), scale=(sx_sign * sc * 1.42, sc * 1.42, sc * 1.42), center_xz=True, flip_winding=flip_w,
    )
    t_sf = b.get_texture("slash_feather_gold", 256)
    mat_sf = b.make_material(f"edras_mat_atk{variant}_sf", t_sf, blend="alphablend", color=(1.00, 0.92, 0.42, 0.96), uv_speed=(0.0, 0.0), intensity=1.25)
    b.add_ps_node(
        root_tr, f"Edras_Atk{variant}_Feathers", mat_sf,
        pos=(pos[0], pos[1] + 0.04, pos[2]), rot_deg=tilt, mesh_pid=m_sf, render_mode=4, render_alignment=2,
        duration=life + 0.12, looping=False, start_delay=delay + 0.015, start_life=life * 1.05, start_size=1.0, burst_count=1,
        size_curve=[(0.0, 0.72), (0.30, 1.06), (1.0, 1.16)],
        rot_vel_deg=(0.0, spin, 0.0),
        alpha_stops=[(0.0, 0.95), (0.55, 0.86), (1.0, 0.0)],
        sorting_order=6,
    )
    return disabled


def inject_ink_gold_hit_spark(b: VfxBundleBuilder, root_tr: int, strong: bool = False) -> set[int]:
    """Crisp Calligraphic Black Ink Splatter + Radiant Pale Gold Feather Hit Spark!"""
    t_ink = b.get_texture("ink_splash_2", 128, force_lum_alpha=True)
    mat_ink = b.make_material("edras_mat_hit_ink", t_ink, blend="alphablend", color=(0.04, 0.05, 0.08, 0.92), intensity=1.0)
    b.add_ps_node(
        root_tr, "Edras_Hit_InkSplat", mat_ink,
        pos=(0.0, 0.0, 0.0), render_mode=0, render_alignment=0,
        duration=0.4, looping=False, start_life=(0.22, 0.38), start_size=(0.45, 0.85) if strong else (0.30, 0.58),
        start_speed=(1.5, 3.6), burst_count=7 if strong else 4, max_particles=12,
        shape_type=0, shape_radius=0.12, start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 0.95), (0.60, 0.85), (1.0, 0.0)],
        sorting_order=4,
    )

    t_fth = b.get_texture("feather_part_tex", 256)
    mat_fth = b.make_material("edras_mat_hit_fth", t_fth, blend="alphablend", color=(1.0, 0.96, 0.80, 1.0), intensity=1.35)
    b.add_ps_node(
        root_tr, "Edras_Hit_Feathers", mat_fth,
        pos=(0.0, 0.0, 0.0), render_mode=0, render_alignment=0,
        duration=0.45, looping=False, start_life=(0.28, 0.48), start_size=(0.26, 0.46) if strong else (0.20, 0.35),
        start_speed=(1.8, 4.0), burst_count=5 if strong else 3, max_particles=10,
        shape_type=0, shape_radius=0.10, start_rot_z_deg=(-180.0, 180.0),
        alpha_stops=[(0.0, 1.0), (0.65, 0.9), (1.0, 0.0)],
        sorting_order=6,
    )
    return set()


def inject_body_wutong_leaves(b: VfxBundleBuilder, root_tr: int) -> set[int]:
    """Floating Pale Gold Wutong Leaves around Ling (EF_body_yezi from TongShuai HomeFx)."""
    t_leaf = b.get_texture("wutong_leaf_tex", 128)
    mat_leaf = b.make_material("edras_mat_body_leaf", t_leaf, blend="alphablend", color=(1.0, 0.96, 0.82, 0.95), intensity=1.2)
    b.add_ps_node(
        root_tr, "Edras_Body_WutongLeaves", mat_leaf,
        pos=(0.0, 1.15, 0.0), render_mode=0, render_alignment=0,
        duration=3.0, looping=True, start_life=(1.2, 2.0), start_size=(0.16, 0.28), start_speed=(0.15, 0.45),
        rate_over_time=3.5, burst_count=0, max_particles=10,
        shape_type=0, shape_radius=0.65, start_rot_z_deg=(-180.0, 180.0), move_with_transform=1,
        vel_xyz=(0.0, -0.25, 0.0),
        alpha_stops=[(0.0, 0.0), (0.20, 0.95), (0.75, 0.85), (1.0, 0.0)],
        sorting_order=5,
    )
    return set()


# ---------------------------------------------------------------------------
# Bundle Builder & Strict Binary Verifier
# ---------------------------------------------------------------------------
def build_single_vfx_bundle(src_path: Path, dst_path: Path, tmpl: VfxTemplates, is_lobby_vfx: bool = False):
    target_filename = dst_path.name
    target_stem = dst_path.stem.lower()
    sub = dst_path.parent.name

    env = UnityPy.load(str(src_path))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]

    ab_obj = next((o for o in sf.objects.values() if o.type.name == "AssetBundle"), None)
    assert ab_obj is not None, f"No AssetBundle object in {src_path}"
    ab_tt = ab_obj.read_typetree()
    donor_ext_preloads = [copy.deepcopy(pp) for pp in ab_tt["m_PreloadTable"] if pp["m_FileID"] != 0]

    # 1. Retarget AssetBundle names, container prefab, & root GameObject to base Ling slot
    root_go_pid = 0
    eff_layer = 11
    if not is_lobby_vfx:
        full_ab_name = f"assets/res_version/android/art/android/{target_filename.lower()}"
        ab_tt["m_Name"] = full_ab_name
        ab_tt["m_AssetBundleName"] = full_ab_name
        # Determine target MLBB VFX layer (preserve 8=UI, 9=HeroAura, fix 0 -> 11=BattleVFX!)
        if target_stem.endswith("zeo_skill03_ui"):
            eff_layer = 8
        elif target_stem.endswith("zeo_chagnzhu"):
            eff_layer = 9
        else:
            eff_layer = 11
        new_container = []
        for k, v in ab_tt["m_Container"]:
            new_k = re.sub(r"_skin09(?:_add)?(\.prefab)$", r"\1", k, flags=re.IGNORECASE)
            new_k = re.sub(r"/skin09/", "/", new_k, flags=re.IGNORECASE)
            new_container.append((new_k, v))
            pid = v["asset"]["m_PathID"]
            if pid in sf.objects and sf.objects[pid].type.name == "GameObject":
                root_go_pid = pid
                rgo = sf.objects[pid].read_typetree()
                rgo["m_Name"] = re.sub(r"_skin09(?:_add)?$", "", rgo["m_Name"], flags=re.IGNORECASE)
                if rgo.get("m_Layer", 0) == 0:
                    rgo["m_Layer"] = eff_layer
                sf.objects[pid].save_typetree(rgo)
        ab_tt["m_Container"] = new_container
    else:
        if ab_tt["m_Container"]:
            root_go_pid = ab_tt["m_Container"][0][1]["asset"]["m_PathID"]

    # Locate root Transform
    root_tr_pid = 0
    if root_go_pid and root_go_pid in sf.objects:
        rgo = sf.objects[root_go_pid].read_typetree()
        for c in rgo["m_Component"]:
            cp = c["component"]["m_PathID"]
            if cp in sf.objects and sf.objects[cp].type.name == "Transform":
                root_tr_pid = cp
                break

    # 2. Inject real ported Edras 3D VFX into primary `z/` signature bundles!
    injected = False
    created_pids: set[int] = set()
    created_ps_entries: list[tuple[str, int, int]] = []
    disabled_go_pids: set[int] = set()
    # Skills whose donor renderers are fully replaced by ported Edras 3D VFX in z/
    # (their zzp1_z/zzp2_z donor Neobeast meshes are also silenced so zero Neobeast overlap appears on High/Ultra!)
    REPLACED_DONOR_SKILLS = {
        "zeo_skill03_zhaohuan", "zeo_skill03_xishou", "zeo_skill03_daozhen", "zeo_skill03_luodi",
        "zeo_skill02_ci", "zeo_skill02_weiyi01", "zeo_attack_ci", "zeo_skill02_luodi",
        "zeo_skill01_tiao01", "zeo_skill01_tiao02", "zeo_skill01_tiao03",
        "zeo_attack01", "zeo_attack02", "zeo_attack03",
    }
    INJECT_TARGETS = REPLACED_DONOR_SKILLS | {
        "zeo_skill03_yujingkuang",
        "zeo_skill01_jiaodi",
        "zeo_attack_hit", "zeo_skill02_hit", "zeo_beidong_hit", "zeo_skill02_luodi_hit", "zeo_skill03_hit",
        "zeo_chagnzhu", "zeo_skill01_paqiang",
    }
    if sub == "z" and root_tr_pid and not is_lobby_vfx and target_stem in INJECT_TARGETS:
        b = VfxBundleBuilder(sf, tmpl, default_layer=eff_layer)
        if target_stem == "zeo_skill03_zhaohuan":
            disabled_go_pids |= inject_ult_vortex_sword(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem == "zeo_skill03_xishou":
            disabled_go_pids |= inject_ult_xishou_absorb(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem == "zeo_skill03_yujingkuang":
            disabled_go_pids |= inject_ult_yujingkuang(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem == "zeo_skill03_daozhen":
            disabled_go_pids |= inject_ult_daozhen_wings(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem == "zeo_skill03_luodi":
            disabled_go_pids |= inject_ult_luodi_slam(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem in ("zeo_skill02_ci", "zeo_skill02_weiyi01"):
            disabled_go_pids |= inject_skill2_phoenix_dash(b, root_tr_pid, root_go_pid, length_scale=0.36 if target_stem == "zeo_skill02_ci" else 0.30)
            injected = True
        elif target_stem == "zeo_attack_ci":
            disabled_go_pids |= inject_skill2_phoenix_dash(b, root_tr_pid, root_go_pid, length_scale=0.25)
            injected = True
        elif target_stem == "zeo_skill02_luodi":
            disabled_go_pids |= inject_skill2_wall_dive(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem == "zeo_skill01_jiaodi":
            disabled_go_pids |= inject_skill1_takeoff_phoenix(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem in ("zeo_skill01_tiao01", "zeo_skill01_tiao02", "zeo_skill01_tiao03"):
            disabled_go_pids |= inject_skill1_jump_feathers(b, root_tr_pid, root_go_pid)
            injected = True
        elif target_stem == "zeo_attack01":
            disabled_go_pids |= inject_basic_attack_slash(b, root_tr_pid, root_go_pid, 1)
            injected = True
        elif target_stem == "zeo_attack02":
            disabled_go_pids |= inject_basic_attack_slash(b, root_tr_pid, root_go_pid, 2)
            injected = True
        elif target_stem == "zeo_attack03":
            disabled_go_pids |= inject_basic_attack_slash(b, root_tr_pid, root_go_pid, 3)
            injected = True
        elif target_stem in ("zeo_attack_hit", "zeo_skill02_hit", "zeo_beidong_hit"):
            disabled_go_pids |= inject_ink_gold_hit_spark(b, root_tr_pid, strong=False)
            injected = True
        elif target_stem in ("zeo_skill02_luodi_hit", "zeo_skill03_hit"):
            disabled_go_pids |= inject_ink_gold_hit_spark(b, root_tr_pid, strong=True)
            injected = True
        elif target_stem in ("zeo_chagnzhu", "zeo_skill01_paqiang"):
            disabled_go_pids |= inject_body_wutong_leaves(b, root_tr_pid)
            injected = True

        if injected:
            created_pids = b.created_pids
            created_ps_entries = list(b.created_ps_entries)
            for sh_pid in sorted(b.used_shader_pids):
                ext_key = (b.shader_file_id, sh_pid)
                if not any((pp["m_FileID"], pp["m_PathID"]) == ext_key for pp in donor_ext_preloads):
                    donor_ext_preloads.append({"m_FileID": b.shader_file_id, "m_PathID": sh_pid})
        else:
            for p in list(b.created_pids):
                sf.objects.pop(p, None)

    # 2a. For ALL replaced signature skills (in z/, zzp1_z/, & zzp2_z/), kill donor Legacy Animations
    #     (prevents Neobeast parachute/tiger/dragon `Ani` & `Temp_FX_Mesh_*` from re-enabling disabled GOs at runtime!)
    #     and silence ALL donor Neobeast meshes on zzp1_z / zzp2_z High/Ultra companions!
    if not is_lobby_vfx and root_go_pid:
        base_stem = re.sub(r"^zzp[12]_", "", target_stem)
        if base_stem in REPLACED_DONOR_SKILLS:
            disable_donor_animations(sf, skip_pids=created_pids)
            if sub in ("zzp1_z", "zzp2_z"):
                disabled_go_pids |= disable_donor_renderers(sf, root_go_pid, skip_pids=created_pids)

    # 2b. Strip Neobeast-specific props & normalize Layer=0 -> eff_layer (CRITICAL: skip disabled_go_pids so UnityPy read_typetree never re-enables them!)
    NEOBEAST_PROP_TOKENS = ("chengshi", "mianju", "baozhi", "longtou", "zhua33", "zhua2_33", "hutou2", "011_3")
    if not is_lobby_vfx:
        for pid, o in sf.objects.items():
            if pid in created_pids or pid == root_go_pid or pid in disabled_go_pids or o.type.name != "GameObject":
                continue
            gtt = o.read_typetree()
            gn = gtt["m_Name"].lower()
            dirty = False
            if gtt.get("m_Layer", 0) == 0:
                gtt["m_Layer"] = eff_layer
                dirty = True
            if any(tok in gn for tok in NEOBEAST_PROP_TOKENS):
                gtt["m_IsActive"] = False
                disabled_go_pids.add(pid)
                dirty = True
            elif target_stem == "zeo_skill03_yujingkuang" and "hutou" in gn:
                gtt["m_IsActive"] = False
                disabled_go_pids.add(pid)
                dirty = True
            if dirty:
                o.save_typetree(gtt)

    # 2c. Patch EffComponent.ParticleSysMgr MonoBehaviour (CRITICAL for MLBB EffectManager binding!)
    if not is_lobby_vfx:
        for pid, o in sf.objects.items():
            if o.type.name != "MonoBehaviour":
                continue
            mb = o.read_typetree()
            if "ParSysInfo" not in mb or "FilterInfo" not in mb:
                continue
            mb["m_strName"] = dst_path.stem
            mb["m_iDefaultLayer"] = eff_layer
            # Fast VFX recycling & pooling for rapid Skill 2 spam (zero dropped/stalled dash Phoenix VFX!)
            base_stem_psm = re.sub(r"^zzp[12]_", "", target_stem)
            if base_stem_psm in ("zeo_skill02_ci", "zeo_skill02_weiyi01", "zeo_attack_ci"):
                mb["DelayTime"] = 0.55
                if isinstance(mb.get("m_LimitInfo"), dict):
                    mb["m_LimitInfo"]["m_iMaxPrePoolNum"] = max(4, int(mb["m_LimitInfo"].get("m_iMaxPrePoolNum", 0)))
                    mb["m_LimitInfo"]["m_IMAXPoolNum"] = max(8, int(mb["m_LimitInfo"].get("m_IMAXPoolNum", 0)))
            fi = mb["FilterInfo"]
            for fk in ("strSpliteNode1", "strSpliteNode2"):
                if fi.get(fk):
                    fi[fk] = SKIN09_NAME_RE.sub("", fi[fk])
            if created_ps_entries:
                existing_pids = {entry["parSys"]["m_PathID"] for entry in mb["ParSysInfo"]}
                for ps_name, ps_pid, max_p in created_ps_entries:
                    if ps_pid not in existing_pids:
                        mb["ParSysInfo"].append({
                            "strParName": ps_name,
                            "parSys": {"m_FileID": 0, "m_PathID": ps_pid},
                            "fDefaultNum": float(max_p),
                            "fGatherNum": float(max_p),
                        })
                if "m_Pars" in mb and isinstance(mb["m_Pars"], list):
                    while len(mb["m_Pars"]) < len(mb["ParSysInfo"]):
                        mb["m_Pars"].append({"m_FileID": 0, "m_PathID": 0})
            o.save_typetree(mb)

    # 3. Re-theme 100% of remaining donor Materials, ParticleSystems (Start + ColorOverLifetime + ColorBySpeed),
    #    AND chromatic donor Texture2Ds strictly to the Reference Video Champagne-Gold & Chinese Ink palette!
    recolored_tex_pids = retheme_existing_to_gold_ink(sf, skip_pids=created_pids, tmpl_tex_tt=tmpl.tmpl_tex_tt, disabled_go_pids=disabled_go_pids)

    # 4. Update AssetBundle m_PreloadTable cleanly (all local objects + all external shader preloads!)
    all_local = sorted(pid for pid in sf.objects.keys() if pid != ab_obj.path_id)
    preload_table = [{"m_FileID": 0, "m_PathID": pid} for pid in all_local] + donor_ext_preloads
    ab_tt["m_PreloadTable"] = preload_table
    if ab_tt["m_Container"]:
        c0_k, c0_v = ab_tt["m_Container"][0]
        c0_v["preloadIndex"] = 0
        c0_v["preloadSize"] = len(preload_table)
        ab_tt["m_Container"][0] = (c0_k, c0_v)
    ab_obj.save_typetree(ab_tt)

    # 5. Deterministic unique v3.5 CAB name (busts any cached Unity bundle on device!)
    rel_key = f"ling_edras_light_vfx_{sub}_{target_filename}_v3_5"
    new_cab = "CAB-" + hashlib.md5(rel_key.encode()).hexdigest()
    old_cab = next((k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS")), None)
    if old_cab and old_cab != new_cab:
        bf.files[new_cab] = bf.files.pop(old_cab)
        for rk in list(bf.files.keys()):
            if rk.endswith(".resS") and old_cab in rk:
                new_ress = rk.replace(old_cab, new_cab)
                bf.files[new_ress] = bf.files.pop(rk)
                for pid, o in sf.objects.items():
                    if pid in created_pids or pid in recolored_tex_pids:
                        continue
                    if o.type.name == "Texture2D":
                        ttt = o.read_typetree()
                        sd = ttt.get("m_StreamData", {})
                        if sd.get("size", 0) > 0 and old_cab in sd.get("path", ""):
                            sd["path"] = sd["path"].replace(old_cab, new_cab)
                            o.save_typetree(ttt)

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(bf.save(packer="lz4"))
    return injected


def verify_vfx_bundle(path: Path, allow_animator: bool = False) -> tuple[int, int]:
    env = UnityPy.load(str(path))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]
    pids = set(sf.objects.keys())
    ab_tt = next(o.read_typetree() for o in sf.objects.values() if o.type.name == "AssetBundle")

    ext_used = set()
    dangling = []

    def walk_pptr(ctx, x):
        if isinstance(x, dict):
            if "m_FileID" in x and "m_PathID" in x and len(x) == 2:
                fid, pid = x["m_FileID"], x["m_PathID"]
                if fid == 0 and pid != 0 and pid not in pids:
                    dangling.append((ctx, pid))
                elif fid != 0 and pid != 0:
                    ext_used.add((fid, pid))
                return
            for v in x.values():
                walk_pptr(ctx, v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk_pptr(ctx, v)

    mesh_cnt = 0
    ps_cnt = 0
    injected_ps_pids: set[int] = set()
    psm_registered_pids: set[int] = set()
    has_psm = False

    if not allow_animator:
        expected_ab = f"assets/res_version/android/art/android/{path.name.lower()}"
        assert ab_tt["m_Name"] == expected_ab, f"Wrong m_Name in {path.name}: {ab_tt['m_Name']}"
        assert ab_tt["m_AssetBundleName"] == expected_ab, f"Wrong m_AssetBundleName in {path.name}: {ab_tt['m_AssetBundleName']}"

    for o in sf.objects.values():
        if not allow_animator:
            assert o.type.name != "Animator", f"Forbidden Animator in VFX bundle {path.name}!"
        tt = o.read_typetree()
        if o.type.name != "AssetBundle":
            walk_pptr(o.type.name, tt)
        if o.type.name == "Mesh":
            mesh_cnt += 1
            if 9100000000000 <= o.path_id < 9100001000000:
                assert tt["m_VertexData"]["m_VertexCount"] > 0
                assert len(tt["m_IndexBuffer"]) > 0
                nb = len(tt.get("m_BindPose", []))
                if nb > 0:
                    assert len(tt["m_BoneNameHashes"]) == nb, f"Skinned VFX mesh {tt['m_Name']} boneNameHashes mismatch"
                    assert len(tt["m_BonesAABB"]) == nb, f"Skinned VFX mesh {tt['m_Name']} bonesAABB mismatch"
                else:
                    assert len(tt["m_VertexData"]["m_DataSize"]) == tt["m_VertexData"]["m_VertexCount"] * 24
        elif o.type.name == "ParticleSystem":
            ps_cnt += 1
            if 9100000000000 <= o.path_id < 9100001000000:
                injected_ps_pids.add(o.path_id)
                assert tt.get("prewarm") is False, f"Injected PS {o.path_id} in {path.name} has prewarm=True!"
        elif o.type.name == "Material":
            if 9100000000000 <= o.path_id < 9100001000000:
                assert tt["m_Shader"]["m_PathID"] in ALLOWED_INJECTED_SHADERS, (
                    f"Unexpected shader PID {tt['m_Shader']['m_PathID']} on injected material in {path.name}"
                )
                assert tt["m_ShaderKeywords"] == "", f"Non-empty keywords on injected material in {path.name}"
        elif o.type.name == "SkinnedMeshRenderer" and not allow_animator:
            if o.path_id < 9100000000000:
                gobj = sf.objects.get(tt["m_GameObject"]["m_PathID"])
                gnm = gobj.read_typetree()["m_Name"] if gobj else ""
                if gnm in ("84_skin08_mesh_01", "84_skin08_mesh_04", "xialuo_003"):
                    assert not tt.get("m_Enabled", False), f"Donor Neobeast SMR {gnm} still enabled in {path.name}!"
                    assert not gobj.read_typetree().get("m_IsActive", False), f"Donor Neobeast GO {gnm} still active in {path.name}!"
        elif o.type.name == "Animation" and not allow_animator:
            if o.path_id < 9100000000000:
                assert tt.get("m_Enabled", 0) == 0 and not tt.get("m_PlayAutomatically", False), (
                    f"Active donor Animation still enabled in {path.name}!"
                )
        elif o.type.name == "MonoBehaviour" and not allow_animator:
            if "ParSysInfo" in tt and "FilterInfo" in tt:
                has_psm = True
                assert "skin09" not in tt.get("m_strName", "").lower(), f"Stale skin09 m_strName in {path.name}: {tt.get('m_strName')}"
                fi = tt["FilterInfo"]
                for fk in ("strSpliteNode1", "strSpliteNode2"):
                    assert "skin09" not in str(fi.get(fk, "")).lower(), f"Stale skin09 {fk} in {path.name}: {fi.get(fk)}"
                assert tt.get("m_iDefaultLayer", 0) in (8, 9, 11), f"Invalid m_iDefaultLayer in {path.name}: {tt.get('m_iDefaultLayer')}"
                for entry in tt["ParSysInfo"]:
                    psm_registered_pids.add(entry["parSys"]["m_PathID"])
        elif o.type.name == "Texture2D":
            if 9100000000000 <= o.path_id < 9100001000000:
                assert len(tt["image data"]) == tt["m_CompleteImageSize"] > 0
                assert tt["m_StreamData"]["size"] == 0

    if has_psm and injected_ps_pids:
        missing_psm = injected_ps_pids - psm_registered_pids
        assert not missing_psm, f"Injected PSes missing from ParticleSysMgr.ParSysInfo in {path.name}: {missing_psm}"

    # Strict ZERO-RED / ZERO-PINK verification on ALL active renderers, materials, PSes, & textures!
    active_gos = {
        o.path_id for o in sf.objects.values()
        if o.type.name == "GameObject" and o.read_typetree().get("m_IsActive", True)
    }
    active_mats = set()
    for o in sf.objects.values():
        if o.type.name in ("ParticleSystemRenderer", "MeshRenderer", "SkinnedMeshRenderer"):
            rt = o.read_typetree()
            if rt["m_GameObject"]["m_PathID"] in active_gos and rt.get("m_Enabled", True):
                for m in rt.get("m_Materials", []):
                    if m["m_FileID"] == 0 and m["m_PathID"]:
                        active_mats.add(m["m_PathID"])
    for mpid in active_mats:
        mo = sf.objects.get(mpid)
        if not mo:
            continue
        mtt = mo.read_typetree()
        for ck, cv in mtt["m_SavedProperties"]["m_Colors"]:
            if _is_color_prop_name(ck) and _is_red_or_pink_rgb(cv.get("r", 0), cv.get("g", 0), cv.get("b", 0)):
                raise AssertionError(f"Red/pink material color in {path.name}: {mtt['m_Name']}.{ck}={cv}")
    for o in sf.objects.values():
        if o.type.name == "ParticleSystem":
            ptt = o.read_typetree()
            if ptt["m_GameObject"]["m_PathID"] not in active_gos:
                continue
            for mod_key, sub_key in (("InitialModule", "startColor"), ("ColorModule", "gradient"), ("ColorBySpeedModule", "gradient")):
                mod = ptt.get(mod_key, {})
                if mod_key != "InitialModule" and not mod.get("enabled", False):
                    continue
                gd = mod.get(sub_key, {})
                if not isinstance(gd, dict):
                    continue
                for ck in ("maxColor", "minColor"):
                    c = gd.get(ck, {})
                    if isinstance(c, dict) and "r" in c and _is_red_or_pink_rgb(c["r"], c["g"], c["b"]):
                        raise AssertionError(f"Red/pink PS {mod_key}.{ck} in {path.name}: {c}")
                for gk in ("maxGradient", "minGradient"):
                    gr = gd.get(gk, {})
                    if isinstance(gr, dict):
                        for ki in range(gr.get("m_NumColorKeys", 0)):
                            c = gr.get(f"key{ki}", {})
                            if isinstance(c, dict) and "r" in c and _is_red_or_pink_rgb(c["r"], c["g"], c["b"]):
                                raise AssertionError(f"Red/pink PS {mod_key}.{gk}.key{ki} in {path.name}: {c}")

    ext_pt = {(pp["m_FileID"], pp["m_PathID"]) for pp in ab_tt["m_PreloadTable"] if pp["m_FileID"] != 0}
    assert not dangling, f"Dangling PPtrs in {path.name}: {dangling[:8]}"
    assert not (ext_used - ext_pt), f"Missing external PPtrs in {path.name}: {ext_used - ext_pt}"
    return ps_cnt, mesh_cnt


def main():
    tmpl = VfxTemplates()
    total = 0
    injected_cnt = 0

    # 1. Clean old VFX output directories first so zero stale files remain
    for sub in ("z", "zzp1_z", "zzp2_z"):
        d = OUT_ROOT / sub
        if d.exists():
            for old in d.glob("*.unity3d"):
                old.unlink()

    # 2. Build all 63 Battle VFX bundles (z/, zzp1_z/, zzp2_z/) from zeo_skin09 + ported Edras 3D VFX
    for sub in ("z", "zzp1_z", "zzp2_z"):
        sdir = SRC_SKIN09 / sub
        if not sdir.exists():
            continue
        for src in sorted(sdir.glob("*.unity3d")):
            dst_name = map_vfx_target_name(src.name)
            dst = OUT_ROOT / sub / dst_name
            inj = build_single_vfx_bundle(src, dst, tmpl, is_lobby_vfx=False)
            ps_c, m_c = verify_vfx_bundle(dst)
            total += 1
            if inj:
                injected_cnt += 1
                print(f"  [PORTED 3D] {sub}/{dst_name:<36} ({dst.stat().st_size//1024:>4} KB, PS={ps_c:>2}, Mesh={m_c:>2})")

    # 3. Also re-theme base Ling Lobby Hero Viewer VFX (zeo_cityaction_*) into Golden Phoenix & Ink!
    lobby_vfx_cnt = 0
    for name in (
        "zeo_cityaction_body_add.unity3d",
        "zeo_cityaction_lf_add.unity3d",
        "zeo_cityaction_rf_add.unity3d",
        "zeo_cityaction_prop_add.unity3d",
        "zeo_cityaction_scene_add.unity3d",
    ):
        src = SRC_BASE / "z" / name
        if src.exists():
            dst = OUT_ROOT / "z" / name
            build_single_vfx_bundle(src, dst, tmpl, is_lobby_vfx=True)
            verify_vfx_bundle(dst, allow_animator=True)
            lobby_vfx_cnt += 1
            total += 1

    print(f"\nVERIFIED ALL {total} Golden Phoenix & Ink-Wash VFX bundles ({injected_cnt} ported 3D Edras skills + {lobby_vfx_cnt} Lobby VFX, 0 dangling, 0 Animators).")


if __name__ == "__main__":
    main()
