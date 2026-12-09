"""Build Single-Form Edras Light (TongShuai Golden Phoenix & Ink-Wash) Battle Bundles for MLBB Ling (zeo).

Produces:
  - skins/LingEdras/Art/android/h/hero_zeo_skin.unity3d         (HD Blender-remastered TongShuai + ETC2 HD textures)
  - skins/LingEdras/Art/android/h/hero_zeo_skin_extlow_add.unity3d (Lightweight _Mid TongShuai + ETC2 textures)

Architecture (Unity 2019.4.33f1 ARM64 byte-exact, v3.0.0 Single-Form):
  - Donor template: extracted_heroes/zeo_skin09/Art/android/h/hero_zeo_skin09_add.unity3d
  - Single-Rig Prefab under hero_zeo_skin (Animator + ObjectOption2):
      * Form_TongShuai (scale 0.89): full TongShuai rig + 4 SMRs (2 HD PBR + 2 _EF; KuangBao fully removed)
      * Genuine Generic Avatar (`fbx_zeo_edrasAvatar`) covering EVERY Transform under hero_zeo_skin
        with exact 0-byte-error `m_AvatarSize = 384 + 112*n + (0,4,-8,-4)[n%4]`
      * Exact `m_BoneNameHashes`, `m_RootBoneNameHash`, and per-bone `m_BonesAABB` on every Mesh
      * Only the 2 PBR hero GameObjects registered in ObjectOption2.renderObject[] (matching donor zeo_skin09)
  - Native Unity Mecanim 24-State Single-Form AnimatorController (param `int action`):
      * Clean 2-entry m_SelectorStateConstantArray (Entry -> 0, Exit -> 30000)
      * Exact 0-byte-error `m_ControllerSize = 612 + 296*S + 80*T + 32*C`
      * Ultimate (`skill3`, action=30): composite Spell3A (upright sword channel in mid-air) -> Spell3B (golden slam)
        synced to Ling's native vertical leap curve (`hero_zeo.unity3d`)
      * Automatic DenseClip / ConstantClip separation (strictly sorted [Pos,Rot,Scale,Float])
      * Exact 0-byte-error `m_MuscleClipSize = exact_serialized(m_MuscleClip) + 388`
  - Android-native ETC2_RGBA8 (diffuse) / ETC2_RGB (PBR) textures (fast, crisp, low VRAM)
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import struct
import zlib
from pathlib import Path
from typing import Any

import UnityPy
from UnityPy.enums import TextureFormat
from UnityPy.export import Texture2DConverter
from UnityPy.helpers import TypeTreeHelper
from UnityPy.streams import EndianBinaryWriter
from PIL import Image, ImageChops, ImageEnhance, ImageFilter

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT_DIR = BASE / "work/edras_extract"
DONOR_BATTLE = BASE / "extracted_heroes/zeo_skin09/Art/android/h/hero_zeo_skin09_add.unity3d"
ZEO_BASE_ANIMS = BASE / "extracted_heroes/zeo_base/Art/android/h/hero_zeo.unity3d"
OUT_H_DIR = BASE / "skins/LingEdras/Art/android/h"

CRC_ENABLED = zlib.crc32(b"m_Enabled") & 0xFFFFFFFF  # 3305885265
TYPE_TRANSFORM = 4
TYPE_SMR = 137

# All 24 MLBB Ling action codes (Single-Form TongShuai Light, v3.3.0 dynamic fluid animations)
# Tuple: (action_code, state_name, loop, target_duration_sec, ts_clip, vertical_src, t_start_frac, t_end_frac, vert_mode)
# vert_mode: "add" (add dy to clip Y), "abs" (set Y = 1.06 + dy for aerial clips), "bob" (add 0.35*dy for wall walk)
LING_ACTION_SPEC: list[tuple[int, str, bool, float, str, str | None, float, float, str]] = [
    (70,  "fight_idle", True,  1.667, "Idle",            None,       0.00, 1.00, "add"),
    (90,  "dead",       False, 2.400, "Dead",            None,       0.00, 1.00, "add"),
    (903, "recall",     False, 5.000, "Home",            None,       0.00, 1.00, "add"),
    (904, "landing",    False, 1.200, "Born",            None,       0.24, 0.98, "add"),
    (905, "birth",      False, 1.200, "Born",            None,       0.24, 0.98, "add"),
    (91,  "verigo",     True,  1.800, "Stun",            None,       0.00, 1.00, "add"),
    # Crisp Basic Attacks (trimmed dead recovery tails so combos & high Attack Speed feel razor-sharp)
    (61,  "attack1",    False, 1.250, "Atk1",            None,       0.02, 0.74, "add"),
    (62,  "attack2",    False, 1.250, "Atk2",            None,       0.03, 0.76, "add"),
    (63,  "attack3",    False, 1.200, "Atk3",            None,       0.06, 0.72, "add"),
    # Snappy Enhanced Strikes immediately after Skill 2 (instant frame-0 swing, zero sluggish recovery)
    (64,  "attack4",    False, 0.650, "Atk4",            None,       0.06, 0.50, "add"),
    (642, "attack4_2",  False, 0.650, "Spell3B",         None,       0.02, 0.48, "add"),
    # Dynamic Acrobatic Wall Jumps (high-energy spinning aerial vaults synced 1:1 to Ling's exact leap heights!)
    (10,  "skill1",     False, 1.150, "KRun_TRun_End",   "skill1",   0.00, 0.92, "abs"),
    (12,  "skill1_2",   False, 1.150, "KIdle_TIdle_End", "skill1_2", 0.00, 0.90, "abs"),
    (14,  "skill1_4",   False, 1.200, "Spell1B",         "skill1_4", 0.00, 0.95, "abs"),
    # Ultra-Responsive Skill 2 Spam & Wall-Dive Slam (single clean slash per cast, zero 3x-jitter!)
    (21,  "skill2_1",   False, 0.580, "Spell1B",         None,       0.02, 0.58, "add"),
    (22,  "skill2_2",   False, 0.580, "Spell2",          None,       0.05, 0.27, "add"),
    (23,  "skill2_3",   False, 0.400, "Spell1B_Run",     None,       0.00, 1.00, "add"),
    (24,  "skill2_4",   False, 0.780, "Spell3B",         "skill2_4", 0.02, 0.68, "add"),
    (25,  "skill2_5",   False, 0.580, "Spell2",          None,       0.35, 0.57, "add"),
    # Dynamic 3-Phase Choreographed Ultimate (Aerial Spin Launch -> Sweeping Phoenix Flourish -> Explosive Slam!)
    (30,  "skill3",     False, 2.000, "Spell3A",         "skill3",   0.00, 1.00, "abs"),
    # Smooth Locomotion & True Athletic Wall-Walk (Run_C real running stride instead of frozen RunJ statue!)
    (80,  "run",        True,  0.800, "Run",             None,       0.00, 1.00, "add"),
    (89,  "fastrun",    True,  0.633, "Run_C",           None,       0.00, 1.00, "add"),
    (81,  "run2",       True,  0.867, "Run_C",           "run2",     0.00, 1.00, "bob"),
    (82,  "run3",       True,  0.767, "Run_C",           None,       0.00, 1.00, "add"),
]


def crc32_u32(s: str) -> int:
    return zlib.crc32(s.encode("utf-8")) & 0xFFFFFFFF


def load_ling_vertical_curves() -> dict[str, list[float]]:
    """Extract Ling's Bip001.y delta curve (relative to rest y=0.95m) from zeo_base hero_zeo.unity3d."""
    env = UnityPy.load(str(ZEO_BASE_ANIMS))
    bip_hash = crc32_u32("Bip001")
    out: dict[str, list[float]] = {}
    for o in env.objects:
        if o.type.name != "AnimationClip":
            continue
        tt = o.read_typetree()
        name = tt["m_Name"]
        if name not in ("skill1", "skill1_2", "skill1_4", "skill2_4", "skill3", "run2"):
            continue
        bindings = tt["m_ClipBindingConstant"]["genericBindings"]
        sc = tt["m_MuscleClip"]["m_Clip"]["data"]["m_StreamedClip"]
        dc = tt["m_MuscleClip"]["m_Clip"]["data"]["m_DenseClip"]
        curve_idx = 0
        found = None
        for b in bindings:
            dim = 3 if b["attribute"] in (1, 3) else (4 if b["attribute"] == 2 else 1)
            if b["path"] == bip_hash and b["typeID"] == TYPE_TRANSFORM and b["attribute"] == 1:
                found = curve_idx
                break
            curve_idx += dim
        if found is None:
            continue
        sc_cnt = sc["curveCount"]
        dc_cnt = dc["m_CurveCount"]
        nf = dc["m_FrameCount"]
        arr = dc["m_SampleArray"]
        if sc_cnt <= found < sc_cnt + dc_cnt and nf > 0 and len(arr) >= nf * dc_cnt:
            di = found - sc_cnt
            ys = [arr[f * dc_cnt + di + 1] for f in range(nf)]
            base_y = 0.95
            deltas = [max(0.0, y - base_y) for y in ys]
            out[name] = deltas
    return out


def sample_curve_1d(arr: list[float], u: float) -> float:
    if not arr:
        return 0.0
    u = max(0.0, min(1.0, u))
    pos = u * (len(arr) - 1)
    i0 = int(math.floor(pos))
    i1 = min(len(arr) - 1, i0 + 1)
    a = pos - i0
    return arr[i0] + (arr[i1] - arr[i0]) * a


def compute_tangents_simple(verts, normals):
    """Generate clean orthogonal tangent vectors (x,y,z,1.0) per vertex."""
    out = []
    for n in normals:
        nx, ny, nz = n[0], n[1], n[2]
        if abs(nx) < 0.9:
            ax, ay, az = 1.0, 0.0, 0.0
        else:
            ax, ay, az = 0.0, 1.0, 0.0
        tx = ny * az - nz * ay
        ty = nz * ax - nx * az
        tz = nx * ay - ny * ax
        ln = math.sqrt(tx*tx + ty*ty + tz*tz)
        if ln > 1e-6:
            out.append((tx / ln, ty / ln, tz / ln, 1.0))
        else:
            out.append((1.0, 0.0, 0.0, 1.0))
    return out


def build_unity2019_mesh_tt(
    tmpl_mesh_tt: dict,
    mesh_name: str,
    mdata: dict,
    bone_names: list[str] | None = None,
    root_bone_name: str = "",
) -> dict:
    """Build a 100% native Unity 2019.4.33f1 Mesh typetree (with exact m_BoneNameHashes & m_BonesAABB)."""
    tt = copy.deepcopy(tmpl_mesh_tt)
    verts = mdata["vertices"]
    n_verts = len(verts)
    normals = mdata["normals"] if len(mdata["normals"]) == n_verts else [[0.0, 1.0, 0.0]] * n_verts
    tangents = mdata["tangents"] if len(mdata["tangents"]) == n_verts else compute_tangents_simple(verts, normals)
    uv0 = mdata["uv0"] if len(mdata["uv0"]) == n_verts else [[0.0, 0.0]] * n_verts
    weights = mdata["bone_weights"] if len(mdata["bone_weights"]) == n_verts else [[1.0, 0.0, 0.0, 0.0]] * n_verts
    indices = mdata["bone_indices"] if len(mdata["bone_indices"]) == n_verts else [[0, 0, 0, 0]] * n_verts
    tris = mdata["triangles"]
    bind_poses = mdata["bind_poses"]
    n_bones = len(bind_poses)

    # Normalize weights & clamp indices safely
    max_bone = max(0, n_bones - 1)
    clean_w = []
    clean_i = []
    # Also compute exact per-bone local AABB in bone space (bindPose * vertex)
    b_min = [[1e9, 1e9, 1e9] for _ in range(n_bones)]
    b_max = [[-1e9, -1e9, -1e9] for _ in range(n_bones)]
    b_has = [False] * n_bones

    for vi, (w, idx) in enumerate(zip(weights, indices)):
        ww = [max(0.0, float(x)) for x in (list(w) + [0.0]*4)[:4]]
        ii = [min(max_bone, max(0, int(x))) for x in (list(idx) + [0]*4)[:4]]
        s = sum(ww)
        if s > 1e-6:
            ww = [x / s for x in ww]
        else:
            ww = [1.0, 0.0, 0.0, 0.0]
            ii = [0, 0, 0, 0]
        clean_w.append(ww)
        clean_i.append(ii)

        vx, vy, vz = verts[vi]
        for k in range(4):
            if ww[k] > 0.05 and n_bones > 0:
                bi = ii[k]
                bp = bind_poses[bi]
                lx = bp[0]*vx + bp[1]*vy + bp[2]*vz + bp[3]
                ly = bp[4]*vx + bp[5]*vy + bp[6]*vz + bp[7]
                lz = bp[8]*vx + bp[9]*vy + bp[10]*vz + bp[11]
                mn = b_min[bi]
                mx = b_max[bi]
                if lx < mn[0]: mn[0] = lx
                if ly < mn[1]: mn[1] = ly
                if lz < mn[2]: mn[2] = lz
                if lx > mx[0]: mx[0] = lx
                if ly > mx[1]: mx[1] = ly
                if lz > mx[2]: mx[2] = lz
                b_has[bi] = True

    bones_aabb = []
    for bi in range(n_bones):
        if b_has[bi]:
            mn, mx = b_min[bi], b_max[bi]
            bones_aabb.append({
                "m_Min": {"x": float(mn[0]), "y": float(mn[1]), "z": float(mn[2])},
                "m_Max": {"x": float(mx[0]), "y": float(mx[1]), "z": float(mx[2])},
            })
        else:
            bones_aabb.append({
                "m_Min": {"x": -0.01, "y": -0.01, "z": -0.01},
                "m_Max": {"x": 0.01, "y": 0.01, "z": 0.01},
            })

    # Pack VertexData in 3 streams (exact Unity 2019.4.33f1 layout):
    # Stream 0 (stride 40): pos(f32x3 @0), norm(f32x3 @12), tan(f32x4 @24)
    # Stream 1 (stride 8):  uv0(f32x2 @0)
    # Stream 2 (stride 32): weight(f32x4 @0), boneIdx(u32x4 @16)
    s0 = bytearray(n_verts * 40)
    s1 = bytearray(n_verts * 8)
    s2 = bytearray(n_verts * 32)
    for i in range(n_verts):
        v = verts[i]
        n = normals[i]
        tg = tangents[i]
        struct.pack_into("<3f3f4f", s0, i * 40, v[0], v[1], v[2], n[0], n[1], n[2], tg[0], tg[1], tg[2], tg[3])
        u = uv0[i]
        struct.pack_into("<2f", s1, i * 8, u[0], u[1])
        w = clean_w[i]
        bi = clean_i[i]
        struct.pack_into("<4f4I", s2, i * 32, w[0], w[1], w[2], w[3], bi[0], bi[1], bi[2], bi[3])

    def pad16(b: bytearray) -> bytes:
        rem = len(b) % 16
        return bytes(b) if rem == 0 else bytes(b) + b"\x00" * (16 - rem)

    vdata_bytes = pad16(s0) + pad16(s1) + pad16(s2)

    channels = [
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 3},  # 0: Position
        {"stream": 0, "offset": 12, "format": 0, "dimension": 3},  # 1: Normal
        {"stream": 0, "offset": 24, "format": 0, "dimension": 4},  # 2: Tangent
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 3: Color
        {"stream": 1, "offset": 0,  "format": 0, "dimension": 2},  # 4: TexCoord0
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 5
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 6
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 7
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 8
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 9
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 10
        {"stream": 0, "offset": 0,  "format": 0, "dimension": 0},  # 11
        {"stream": 2, "offset": 0,  "format": 0, "dimension": 4},  # 12: BlendWeight
        {"stream": 2, "offset": 16, "format": 10,"dimension": 4},  # 13: BlendIndices (uint32x4)
    ]

    idx_bytes = bytearray(len(tris) * 6)
    for ti, t in enumerate(tris):
        struct.pack_into("<3H", idx_bytes, ti * 6, t[0], t[1], t[2])

    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    cx, cy, cz = (min(xs)+max(xs))*0.5, (min(ys)+max(ys))*0.5, (min(zs)+max(zs))*0.5
    ex, ey, ez = (max(xs)-min(xs))*0.5, (max(ys)-min(ys))*0.5, (max(zs)-min(zs))*0.5
    aabb = {
        "m_Center": {"x": cx, "y": cy, "z": cz},
        "m_Extent": {"x": max(0.01, ex), "y": max(0.01, ey), "z": max(0.01, ez)},
    }

    tt["m_Name"] = mesh_name
    tt["m_SubMeshes"] = [{
        "firstByte": 0,
        "indexCount": len(tris) * 3,
        "topology": 0,
        "baseVertex": 0,
        "firstVertex": 0,
        "vertexCount": n_verts,
        "localAABB": aabb,
    }]
    tt["m_Shapes"] = {"vertices": [], "shapes": [], "channels": [], "fullWeights": []}
    tt["m_BindPose"] = [
        {
            "e00": bp[0],  "e01": bp[1],  "e02": bp[2],  "e03": bp[3],
            "e10": bp[4],  "e11": bp[5],  "e12": bp[6],  "e13": bp[7],
            "e20": bp[8],  "e21": bp[9],  "e22": bp[10], "e23": bp[11],
            "e30": bp[12], "e31": bp[13], "e32": bp[14], "e33": bp[15],
        }
        for bp in bind_poses
    ]
    if bone_names and len(bone_names) == n_bones:
        tt["m_BoneNameHashes"] = [crc32_u32(bn) for bn in bone_names]
    else:
        tt["m_BoneNameHashes"] = [crc32_u32(f"Bone_{i}") for i in range(n_bones)]
    tt["m_RootBoneNameHash"] = crc32_u32(root_bone_name) if root_bone_name else (tt["m_BoneNameHashes"][0] if tt["m_BoneNameHashes"] else 0)
    tt["m_BonesAABB"] = bones_aabb
    tt["m_VariableBoneCountWeights"] = {"m_Data": []}
    tt["m_MeshCompression"] = 0
    tt["m_IsReadable"] = False
    tt["m_KeepVertices"] = False
    tt["m_KeepIndices"] = False
    tt["m_IndexFormat"] = 0  # UInt16
    tt["m_IndexBuffer"] = list(idx_bytes)
    tt["m_VertexData"] = {
        "m_VertexCount": n_verts,
        "m_Channels": channels,
        "m_DataSize": vdata_bytes,
    }
    cm = tt["m_CompressedMesh"]
    for k in cm:
        if isinstance(cm[k], dict):
            if "m_NumItems" in cm[k]:
                cm[k]["m_NumItems"] = 0
            if "m_Data" in cm[k]:
                cm[k]["m_Data"] = []
            if "m_BitSize" in cm[k]:
                cm[k]["m_BitSize"] = 0
        elif isinstance(cm[k], int):
            cm[k] = 0
    tt["m_LocalAABB"] = aabb
    tt["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    return tt


def build_unity2019_texture_tt(
    tmpl_tex_tt: dict,
    name: str,
    pil_img: Image.Image,
    target_format: TextureFormat = TextureFormat.ETC2_RGBA8,
    color_space: int = 1,
    aniso: int = 4,
    generate_mipmaps: bool = False,
) -> dict:
    """Create a hardware-compressed ETC2 (or RGBA32 for tiny <=32px) Unity 2019.4.33f1 Texture2D typetree.
    When generate_mipmaps=True, encodes a complete hardware mipmap pyramid down to 1x1 with Trilinear filtering
    for crisp, shimmer-free HD rendering at MLBB's isometric battle camera zoom.
    """
    tt = copy.deepcopy(tmpl_tex_tt)
    rgba = pil_img.convert("RGBA")
    w, h = rgba.size

    mip_count = 1
    filter_mode = 1
    if w <= 32 and h <= 32:
        raw = rgba.transpose(Image.FLIP_TOP_BOTTOM).tobytes()
        fmt_int = 4  # RGBA32 for tiny 16x16 neutral textures
    elif generate_mipmaps:
        mip_buf = bytearray()
        mw, mh = w, h
        cur = rgba
        enc_fmt = target_format
        mip_count = 0
        while True:
            mraw, enc_fmt = Texture2DConverter.image_to_texture2d(cur, target_format, flip=True)
            mip_buf.extend(mraw)
            mip_count += 1
            if mw == 1 and mh == 1:
                break
            mw = max(1, mw // 2)
            mh = max(1, mh // 2)
            cur = rgba.resize((mw, mh), Image.LANCZOS)
        raw = bytes(mip_buf)
        fmt_int = int(enc_fmt)
        filter_mode = 2  # Trilinear for smooth multi-mipmap sampling
    else:
        raw, enc_fmt = Texture2DConverter.image_to_texture2d(rgba, target_format, flip=True)
        fmt_int = int(enc_fmt)

    tt["m_Name"] = name
    tt["m_ForcedFallbackFormat"] = 4
    tt["m_DownscaleFallback"] = False
    tt["m_Width"] = w
    tt["m_Height"] = h
    tt["m_CompleteImageSize"] = len(raw)
    tt["m_TextureFormat"] = fmt_int
    tt["m_MipCount"] = mip_count
    tt["m_IsReadable"] = False
    tt["m_StreamingMipmaps"] = False
    tt["m_StreamingMipmapsPriority"] = 0
    tt["m_ImageCount"] = 1
    tt["m_TextureDimension"] = 2
    tt["m_LightmapFormat"] = 0
    tt["m_ColorSpace"] = color_space
    tt["m_TextureSettings"]["m_FilterMode"] = filter_mode
    tt["m_TextureSettings"]["m_Aniso"] = aniso
    tt["image data"] = raw
    tt["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    return tt


def upscale_battle_hd_texture(pil_img: Image.Image, target_size: tuple[int, int] = (1024, 1024)) -> Image.Image:
    """Crisp, zero-UV-drift Battle HD texture remastering tailored for MLBB's isometric camera:
      - NO pre-blur (preserves 100% of gold armor filigree, sword engravings, hair & ink trim)
      - Progressive 2x Lanczos super-sampling with dual-scale edge clarity sharpening
      - Rich battle contrast & luminosity boost so ivory robes, champagne-gold armor, & dark ink pop crisply
    """
    rgba = pil_img.convert("RGBA")
    r, g, b, a = rgba.split()
    rgb = Image.merge("RGB", (r, g, b))

    cur_w, cur_h = rgb.size
    tw, th = target_size
    while cur_w * 2 <= tw and cur_h * 2 <= th:
        cur_w *= 2
        cur_h *= 2
        rgb = rgb.resize((cur_w, cur_h), Image.LANCZOS)
        # Gentle intermediate clarity without ringing
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=0.95, percent=70, threshold=2))

    if rgb.size != (tw, th):
        rgb = rgb.resize((tw, th), Image.LANCZOS)

    # Dual-scale battle HD clarity: fine micro-detail + silhouette/armor definition
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=1.35, percent=115, threshold=2))
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=0.65, percent=65, threshold=1))
    rgb = ImageEnhance.Contrast(rgb).enhance(1.09)
    rgb = ImageEnhance.Color(rgb).enhance(1.07)
    rgb = ImageEnhance.Brightness(rgb).enhance(1.04)

    a_up = a.resize((tw, th), Image.LANCZOS) if a.size != (tw, th) else a
    nr, ng, nb = rgb.split()
    return Image.merge("RGBA", (nr, ng, nb, a_up))


def derive_specular_map(diffuse_hd: Image.Image, metal_smooth_path: str | None, size=(512, 512)) -> Image.Image:
    """Build a crisp 512px HD _SpecularTex from AoV _MetalSmoothTex + warm gold/silver specular detail."""
    w, h = size
    diff_s = diffuse_hd.convert("RGB").resize((w, h), Image.LANCZOS)
    if metal_smooth_path and Path(metal_smooth_path).exists():
        ms = Image.open(metal_smooth_path).convert("RGBA").resize((w, h), Image.LANCZOS)
        aov_rough, aov_metal, _, _ = ms.split()
    else:
        aov_rough = Image.new("L", (w, h), 180)
        aov_metal = Image.new("L", (w, h), 40)

    out = Image.new("RGBA", (w, h), (128, 128, 128, 255))
    dpx = diff_s.load()
    rpx = aov_rough.load()
    mpx = aov_metal.load()
    opx = out.load()
    for y in range(h):
        for x in range(w):
            dr, dg, db = dpx[x, y]
            smooth = 1.0 - (rpx[x, y] / 255.0)
            metal = mpx[x, y] / 255.0
            # Dielectric base ~0.35..0.55 neutral-ivory; metallic armor/sword blends bright warm diffuse specular
            base = 0.34 + 0.30 * smooth
            sr = base * (1.0 - metal) + (dr / 255.0) * (0.65 + 0.50 * smooth) * metal
            sg = base * (1.0 - metal) + (dg / 255.0) * (0.65 + 0.50 * smooth) * metal
            sb = base * (1.0 - metal) + (db / 255.0) * (0.65 + 0.50 * smooth) * metal
            opx[x, y] = (
                max(24, min(255, int(sr * 255))),
                max(24, min(255, int(sg * 255))),
                max(24, min(255, int(sb * 255))),
                255,
            )
    return out


def upscale_hd_texture(pil_img: Image.Image, target_size: tuple[int, int] = (512, 512), sharpen_percent: int = 80) -> Image.Image:
    """Pixel-exact smooth anime/PBR HD texture remastering (zero UV drift, zero grainy roughness!):
      - Removes 256x256 DXT/ASTC blockiness smoothly while preserving crisp edge silhouettes
      - Progressive 2x Lanczos upscaling with gentle edge-only clarity (no harsh halos on skin/robes)
      - Balanced natural color & contrast polish for MLBB studio lighting
    """
    rgba = pil_img.convert("RGBA")
    r, g, b, a = rgba.split()
    rgb = Image.merge("RGB", (r, g, b))

    # Smooth out 256x256 compression block noise on flat skin/cloth while preserving line-art edges
    if rgb.size[0] <= 256:
        sm = rgb.filter(ImageFilter.GaussianBlur(radius=0.85))
        edges = rgb.convert("L").filter(ImageFilter.FIND_EDGES).point(lambda p: min(255, int(p * 2.5)))
        rgb = Image.composite(rgb, sm, edges)

    cur_w, cur_h = rgb.size
    tw, th = target_size
    while cur_w * 2 < tw and cur_h * 2 < th:
        cur_w *= 2
        cur_h *= 2
        rgb = rgb.resize((cur_w, cur_h), Image.LANCZOS)
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=1.0, percent=40, threshold=4))

    if rgb.size != (tw, th):
        rgb = rgb.resize((tw, th), Image.LANCZOS)

    # Gentle edge-only polish (high threshold keeps skin & robes silky smooth, crisp on armor lines)
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=1.15, percent=sharpen_percent, threshold=4))
    rgb = ImageEnhance.Contrast(rgb).enhance(1.04)
    rgb = ImageEnhance.Color(rgb).enhance(1.05)

    a_up = a.resize((tw, th), Image.LANCZOS) if a.size != (tw, th) else a
    nr, ng, nb = rgb.split()
    return Image.merge("RGBA", (nr, ng, nb, a_up))


def synthesize_normal_map(diffuse_img: Image.Image, strength: float = 0.45) -> Image.Image:
    """Synthesize a smooth, subtle tangent-space RGB normal map (128,128,255 neutral) without grainy roughness."""
    gray = diffuse_img.convert("L")
    # Stronger blur suppresses pixel/brushstroke noise so skin & cloth stay silky smooth
    gray = gray.filter(ImageFilter.GaussianBlur(radius=1.25))
    w, h = gray.size
    px = gray.load()
    out = Image.new("RGBA", (w, h), (128, 128, 255, 255))
    opx = out.load()
    for y in range(h):
        ym = max(0, y - 1)
        yp = min(h - 1, y + 1)
        for x in range(w):
            xm = max(0, x - 1)
            xp = min(w - 1, x + 1)
            gx = (
                (px[xp, ym] + 2 * px[xp, y] + px[xp, yp])
                - (px[xm, ym] + 2 * px[xm, y] + px[xm, yp])
            ) / 1020.0
            gy = (
                (px[xm, yp] + 2 * px[x, yp] + px[xp, yp])
                - (px[xm, ym] + 2 * px[x, ym] + px[xp, ym])
            ) / 1020.0
            nx = -gx * strength
            ny = gy * strength
            nz = 1.0
            inv = 1.0 / math.sqrt(nx * nx + ny * ny + nz * nz)
            r = max(0, min(255, int((nx * inv * 0.5 + 0.5) * 255)))
            g = max(0, min(255, int((ny * inv * 0.5 + 0.5) * 255)))
            b = max(128, min(255, int((nz * inv * 0.5 + 0.5) * 255)))
            opx[x, y] = (r, g, b, 255)
    return out


def derive_rough_emissive_env(metal_smooth_path: str | None, light_path: str | None, size=(512, 512)) -> Image.Image:
    """Convert AoV _MetalSmoothTex (R=Roughness, G=Metallic!) + _LightTex into MLBB _RoughEmissiveEnv."""
    w, h = size
    if metal_smooth_path and Path(metal_smooth_path).exists():
        ms = Image.open(metal_smooth_path).convert("RGBA").resize((w, h), Image.LANCZOS)
        aov_rough, aov_metal, _, _ = ms.split()
        rough = aov_rough
        env_ch = aov_metal
    else:
        rough = Image.new("L", (w, h), 190)
        env_ch = Image.new("L", (w, h), 20)
    if light_path and Path(light_path).exists():
        lt = Image.open(light_path).convert("L").resize((w, h), Image.LANCZOS)
        emi = lt.point(lambda p: int(p * 0.30))
    else:
        emi = Image.new("L", (w, h), 10)
    return Image.merge("RGBA", (rough, emi, env_ch, Image.new("L", (w, h), 255)))


def measure_typetree_field(tmpl_obj, field_name: str, val) -> int:
    """Measure exact serialized byte size of a top-level field (e.g. m_MuscleClip)."""
    root_node = tmpl_obj.serialized_type.node
    sub = next(c for c in root_node.m_Children if c.m_Name == field_name)
    w = EndianBinaryWriter(endian=tmpl_obj.assets_file.header.endian)
    TypeTreeHelper.write_value(val, sub, w, {"assets_file": tmpl_obj.assets_file})
    return len(w.bytes)


def build_generic_avatar_tt(tmpl_avatar_tt: dict, sf, root_tr_pid: int, avatar_name: str, saved_tts: dict[int, dict]) -> dict:
    """Build a 100% genuine Unity 2019.4.33f1 Generic Avatar covering ALL Transforms under root_tr_pid.
    Uses `saved_tts` cache because UnityPy ObjectReader.read_typetree() ignores in-memory save_typetree()!
    Exact 0-byte-error m_AvatarSize = 384 + 112*n + (0, 4, -8, -4)[n % 4] (verified across 40 MLBB heroes!).
    """
    tt = copy.deepcopy(tmpl_avatar_tt)
    tt["m_Name"] = avatar_name

    def get_tt(pid: int) -> dict:
        if pid in saved_tts:
            return saved_tts[pid]
        return sf.objects[pid].read_typetree()

    nodes_list: list[dict] = []
    ids_list: list[int] = []
    sk_names_list: list[int] = []
    pose_x: list[dict] = []
    tos_map: dict[int, str] = {}

    # Index 0: root "" (Animator GameObject itself)
    nodes_list.append({"m_ParentId": -1, "m_AxesId": -1})
    ids_list.append(0)
    sk_names_list.append(0)
    pose_x.append({
        "t": {"x": 0.0, "y": 0.0, "z": 0.0},
        "q": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
        "s": {"x": 1.0, "y": 1.0, "z": 1.0},
    })
    tos_map[0] = ""

    def dfs(tr_pid: int, parent_idx: int, prefix: str):
        tr = get_tt(tr_pid)
        for ch in tr["m_Children"]:
            cpid = ch["m_PathID"]
            ctr = get_tt(cpid)
            cgo = get_tt(ctr["m_GameObject"]["m_PathID"])
            leaf = cgo["m_Name"]
            rp = f"{prefix}/{leaf}" if prefix else leaf
            h_path = crc32_u32(rp)
            h_leaf = crc32_u32(leaf)
            cur_idx = len(nodes_list)
            nodes_list.append({"m_ParentId": parent_idx, "m_AxesId": -1})
            ids_list.append(h_path)
            sk_names_list.append(h_leaf)
            lp = ctr["m_LocalPosition"]
            lr = ctr["m_LocalRotation"]
            ls = ctr["m_LocalScale"]
            pose_x.append({
                "t": {"x": float(lp["x"]), "y": float(lp["y"]), "z": float(lp["z"])},
                "q": {"x": float(lr["x"]), "y": float(lr["y"]), "z": float(lr["z"]), "w": float(lr["w"])},
                "s": {"x": float(ls["x"]), "y": float(ls["y"]), "z": float(ls["z"])},
            })
            tos_map[h_path] = rp
            dfs(cpid, cur_idx, rp)

    dfs(root_tr_pid, 0, "")

    n = len(nodes_list)
    av = tt["m_Avatar"]
    av["m_AvatarSkeleton"]["data"]["m_Node"] = nodes_list
    av["m_AvatarSkeleton"]["data"]["m_ID"] = ids_list
    av["m_AvatarSkeletonPose"]["data"]["m_X"] = copy.deepcopy(pose_x)
    av["m_DefaultPose"]["data"]["m_X"] = copy.deepcopy(pose_x)
    av["m_SkeletonNameIDArray"] = sk_names_list
    av["m_HumanSkeletonIndexArray"] = []
    av["m_HumanSkeletonReverseIndexArray"] = []
    av["m_RootMotionBoneIndex"] = -1
    av["m_RootMotionSkeleton"]["data"]["m_Node"] = []
    av["m_RootMotionSkeleton"]["data"]["m_ID"] = []
    av["m_RootMotionSkeletonPose"]["data"]["m_X"] = []
    av["m_RootMotionSkeletonIndexArray"] = []

    tt["m_TOS"] = sorted(tos_map.items(), key=lambda x: x[0])
    tt["m_AvatarSize"] = 384 + 112 * n + (0, 4, -8, -4)[n % 4]
    return tt


def build_unity2019_clip_tt(
    tmpl_clip_obj,
    tmpl_clip_tt: dict,
    clip_name: str,
    duration: float,
    loop: bool,
    fps: float,
    dense_bindings: list[tuple[str, int, int]],  # (rel_path, attr, typeID)
    dense_frames: list[list[float]],             # [frame][curve_idx]
    const_bindings: list[tuple[str, int, int, list[float] | float]],  # (rel_path, attr, typeID, const_vals)
) -> dict:
    """Build a 100% valid Unity 2019.4.33f1 AnimationClip using DenseClip + ConstantClip.
    Automatically promotes constant dense tracks (max-min < 1e-4) into ConstantClip to cut memory 65%!
    Strictly partitions genericBindings in BOTH sections as: [Pos, Rot, Scale, Float].
    """
    tt = copy.deepcopy(tmpl_clip_tt)
    tt["m_Name"] = clip_name
    tt["m_Legacy"] = False
    tt["m_Compressed"] = False
    tt["m_UseHighQualityCurve"] = False
    tt["m_RotationCurves"] = []
    tt["m_CompressedRotationCurves"] = []
    tt["m_EulerCurves"] = []
    tt["m_PositionCurves"] = []
    tt["m_ScaleCurves"] = []
    tt["m_FloatCurves"] = []
    tt["m_PPtrCurves"] = []
    tt["m_SampleRate"] = fps
    tt["m_WrapMode"] = 0  # Unity Mecanim clips use m_WrapMode=0 + mc.m_LoopTime=loop
    tt["m_Events"] = []

    n_frames = len(dense_frames)

    # Separate truly animated tracks (stay in DenseClip) from static tracks (promote to ConstantClip)
    kept_dense_items = []
    promoted_const_items: list[tuple[str, int, int, list[float]]] = []
    col = 0
    for rp, attr, tid in dense_bindings:
        dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
        is_const = True
        if n_frames > 1:
            for d in range(dim):
                v0 = dense_frames[0][col + d]
                for fi in range(1, n_frames):
                    if abs(dense_frames[fi][col + d] - v0) > 1e-4:
                        is_const = False
                        break
                if not is_const:
                    break
        if is_const and n_frames > 0:
            cvals = [float(dense_frames[0][col + d]) for d in range(dim)]
            promoted_const_items.append((rp, attr, tid, cvals))
        else:
            kept_dense_items.append((0 if tid == TYPE_TRANSFORM else 1, attr, tid, crc32_u32(rp), rp, col, dim))
        col += dim

    # Ensure at least 1 dense track if all tracks happened to be constant
    if not kept_dense_items and promoted_const_items:
        rp, attr, tid, cvals = promoted_const_items.pop(0)
        dim = len(cvals)
        # Re-find its col or synthesize frames
        kept_dense_items.append((0 if tid == TYPE_TRANSFORM else 1, attr, tid, crc32_u32(rp), rp, -1, dim, cvals))

    kept_dense_items.sort(key=lambda x: (x[0], x[1], x[2], x[3]))

    sorted_dense_bindings = [(x[4], x[1], x[2]) for x in kept_dense_items]
    sorted_dense_frames: list[list[float]] = []
    for row in dense_frames:
        new_row: list[float] = []
        for x in kept_dense_items:
            c0, dim = x[5], x[6]
            if c0 >= 0:
                new_row.extend(row[c0:c0 + dim])
            else:
                new_row.extend(x[7])
        sorted_dense_frames.append(new_row)

    # Combine explicit const_bindings + promoted constant tracks
    all_const: list[tuple[str, int, int, list[float]]] = list(promoted_const_items)
    for rp, attr, tid, cval in const_bindings:
        cvals = [float(v) for v in cval] if isinstance(cval, (list, tuple)) else [float(cval)]
        all_const.append((rp, attr, tid, cvals))

    # Deduplicate any overlapping (rp, attr, tid) in const (explicit wins)
    const_dedup: dict[tuple[str, int, int], list[float]] = {}
    for rp, attr, tid, cvals in all_const:
        const_dedup[(rp, attr, tid)] = cvals
    const_items = sorted(
        [(rp, attr, tid, cvals) for (rp, attr, tid), cvals in const_dedup.items()],
        key=lambda x: (0 if x[2] == TYPE_TRANSFORM else 1, x[1], x[2], crc32_u32(x[0])),
    )

    n_dense_curves = len(sorted_dense_frames[0]) if n_frames > 0 else 0
    flat_dense: list[float] = []
    for row in sorted_dense_frames:
        flat_dense.extend(row)

    gen_bindings = []
    val_deltas = []

    # 1. Dense bindings (strictly sorted [Pos, Rot, Scale, Float])
    cur = 0
    for rp, attr, tid in sorted_dense_bindings:
        dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
        gen_bindings.append({
            "path": crc32_u32(rp),
            "attribute": attr,
            "script": {"m_FileID": 0, "m_PathID": 0},
            "typeID": tid,
            "customType": 0,
            "isPPtrCurve": 0,
        })
        for d in range(dim):
            v0 = sorted_dense_frames[0][cur + d]
            v1 = sorted_dense_frames[-1][cur + d]
            val_deltas.append({"m_Start": float(v0), "m_Stop": float(v1)})
        cur += dim

    # 2. Constant bindings (strictly sorted [Pos, Rot, Scale, Float])
    const_data = []
    for rp, attr, tid, cvals in const_items:
        gen_bindings.append({
            "path": crc32_u32(rp),
            "attribute": attr,
            "script": {"m_FileID": 0, "m_PathID": 0},
            "typeID": tid,
            "customType": 0,
            "isPPtrCurve": 0,
        })
        for v in cvals:
            const_data.append(float(v))
            val_deltas.append({"m_Start": float(v), "m_Stop": float(v)})

    mc = tt["m_MuscleClip"]
    mc["m_StartTime"] = 0.0
    mc["m_StopTime"] = float(duration)
    mc["m_LoopTime"] = bool(loop)
    mc["m_LoopBlend"] = False
    mc["m_StartAtOrigin"] = True
    mc["m_KeepOriginalPositionY"] = True
    mc["m_ValueArrayDelta"] = val_deltas
    mc["m_ValueArrayReferencePose"] = []
    mc["m_IndexArray"] = [-1] * 200
    cd = mc["m_Clip"]["data"]
    cd["m_StreamedClip"] = {"data": [], "curveCount": 0}
    cd["m_DenseClip"] = {
        "m_FrameCount": n_frames,
        "m_CurveCount": n_dense_curves,
        "m_SampleRate": float(fps),
        "m_BeginTime": 0.0,
        "m_SampleArray": flat_dense,
    }
    cd["m_ConstantClip"] = {"data": const_data}

    tt["m_ClipBindingConstant"] = {
        "genericBindings": gen_bindings,
        "pptrCurveMapping": [],
    }
    exact_mc_bytes = measure_typetree_field(tmpl_clip_obj, "m_MuscleClip", tt["m_MuscleClip"])
    tt["m_MuscleClipSize"] = exact_mc_bytes + 388
    return tt


def resample_edras_clip(
    clip_data: dict,
    prefix: str,
    target_dur: float,
    fps: float = 30.0,
    vertical_delta_curve: list[float] | None = None,
    rig_scale: float = 0.89,
    t_start_frac: float = 0.0,
    t_end_frac: float = 1.0,
    vert_mode: str = "add",
) -> tuple[list[tuple[str, int, int]], list[list[float]]]:
    """Resample an extracted Edras clip to target_dur @ fps, prefixing bone paths with `prefix/`.
    Ensures hemisphere-consistent quaternions across all consecutive frames for smooth interpolation!
    """
    src_frames = clip_data["frames"]
    src_n = len(src_frames)
    src_bindings = clip_data["bindings"]

    kept_slices: list[tuple[str, int, int, int, int]] = []
    col = 0
    for b in src_bindings:
        attr = b["attribute"]
        dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
        rp = b.get("rel_path")
        if rp and b["typeID"] == TYPE_TRANSFORM and attr in (1, 2, 3):
            kept_slices.append((f"{prefix}/{rp}", attr, TYPE_TRANSFORM, col, dim))
        col += dim

    out_bindings = [(fp, attr, tid) for fp, attr, tid, _, _ in kept_slices]
    out_n = max(2, int(round(target_dur * fps)) + 1)
    out_frames: list[list[float]] = []

    bip_full = f"{prefix}/Bip001"
    prev_quats: dict[int, list[float]] = {}

    for fi in range(out_n):
        u = fi / (out_n - 1) if out_n > 1 else 0.0
        su = t_start_frac + u * (t_end_frac - t_start_frac)
        fpos = max(0.0, min(src_n - 1.0, su * (src_n - 1)))
        f0 = int(math.floor(fpos))
        f1 = min(src_n - 1, f0 + 1)
        a = fpos - f0
        r0 = src_frames[f0]
        r1 = src_frames[f1]

        row: list[float] = []
        for bi_idx, (fp, attr, tid, scol, dim) in enumerate(kept_slices):
            if attr == 2:
                q0 = r0[scol:scol + 4]
                q1 = r1[scol:scol + 4]
                if sum(x * y for x, y in zip(q0, q1)) < 0.0:
                    q1 = [-y for y in q1]
                q = [q0[k] + (q1[k] - q0[k]) * a for k in range(4)]
                ln = math.sqrt(sum(x * x for x in q))
                q = [x / ln for x in q] if ln > 1e-6 else [0.0, 0.0, 0.0, 1.0]
                # Enforce hemisphere continuity with previous output frame!
                if bi_idx in prev_quats and sum(x * y for x, y in zip(prev_quats[bi_idx], q)) < 0.0:
                    q = [-x for x in q]
                prev_quats[bi_idx] = q
                row.extend(q)
            else:
                vals = [r0[scol + k] + (r1[scol + k] - r0[scol + k]) * a for k in range(dim)]
                if vertical_delta_curve is not None and fp == bip_full and attr == 1:
                    dy = sample_curve_1d(vertical_delta_curve, u) / rig_scale
                    if vert_mode == "abs":
                        # Lock Bip001.y directly to Ling's exact vertical arc (prevents double-jump on elevated aerial clips!)
                        vals[1] = 1.06 + dy
                    elif vert_mode == "bob":
                        # Gentle wall-glide bob layered onto Run_C's real athletic stride
                        vals[1] += dy * 0.35
                    else:
                        vals[1] += dy
                row.extend(vals)
        out_frames.append(row)

    return out_bindings, out_frames


def build_light_ult_clip(
    launch_clip: dict,
    flourish_clip: dict,
    slam_clip: dict,
    prefix: str,
    rig_scale: float,
    vert_curve: list[float],
    target_dur: float = 2.0,
    blend_frames: int = 4,
    fps: float = 30.0,
) -> tuple[list[tuple[str, int, int]], list[list[float]]]:
    """Dynamic 3-Phase Light-Form Ultimate (skill3) synced 1:1 to Ling's 5.55m vertical leap curve (ZERO frozen statue!):
      - Phase 1 (0.00..0.52s): KIdle_TIdle_End[0.00..0.58] explosive 360-deg rising aerial sword spin!
      - Phase 2 (0.52..1.28s): Home[0.04..0.38] dramatic sweeping two-hand Golden Phoenix command flourish at peak altitude!
      - Phase 3 (1.28..2.00s): Spell3B[0.00..0.88] blazing downward greatsword slam hitting right on luodi impact!
    Normalizes Bip001.y = 1.06 + dy and centers Bip001.x across all 3 phases for seamless motion!
    """
    n_total = max(12, int(round(target_dur * fps)) + 1)
    n1 = max(5, int(round(0.52 * fps)) + 1)
    n2 = max(8, int(round((1.28 - 0.52) * fps)) + 1 + blend_frames)
    n3 = max(6, n_total - (n1 + n2 - blend_frames) + blend_frames)

    segs = [
        resample_edras_clip(launch_clip,   prefix, (n1 - 1) / fps, fps, None, rig_scale, 0.00, 0.58),
        resample_edras_clip(flourish_clip, prefix, (n2 - 1) / fps, fps, None, rig_scale, 0.04, 0.38),
        resample_edras_clip(slam_clip,     prefix, (n3 - 1) / fps, fps, None, rig_scale, 0.00, 0.88),
    ]

    # Use the largest binding set (full rig incl. hair/cape/sword)
    ref_seg = max(segs, key=lambda s: len(s[0]))
    ref_bindings = ref_seg[0]
    default_row = ref_seg[1][0]

    def _align(b_src, f_src, fallback_row):
        cmap = {}
        off = 0
        for key in b_src:
            dim = 4 if key[1] == 2 else 3
            cmap[key] = (off, dim)
            off += dim
        out = []
        for row in f_src:
            nr = []
            ro = 0
            for key in ref_bindings:
                dim = 4 if key[1] == 2 else 3
                if key in cmap:
                    bo, _ = cmap[key]
                    nr.extend(row[bo:bo + dim])
                else:
                    nr.extend(fallback_row[ro:ro + dim])
                ro += dim
            out.append(nr)
        return out

    raw_frames: list[list[float]] = []
    for si, (bs, fs) in enumerate(segs):
        if si == 0:
            raw_frames.extend(_align(bs, fs, default_row))
            continue
        al = _align(bs, fs, raw_frames[-1])
        ov = min(blend_frames, len(raw_frames), len(al))
        for k in range(ov):
            w = (k + 1) / (ov + 1)
            ra = raw_frames[-ov + k]
            rb = al[k]
            bl = []
            col = 0
            for _, attr, _ in ref_bindings:
                if attr == 2:
                    q0 = ra[col:col + 4]
                    q1 = rb[col:col + 4]
                    if sum(x * y for x, y in zip(q0, q1)) < 0.0:
                        q1 = [-y for y in q1]
                    q = [q0[m] + (q1[m] - q0[m]) * w for m in range(4)]
                    ln = math.sqrt(sum(x * x for x in q))
                    bl.extend([x / ln for x in q] if ln > 1e-6 else [0.0, 0.0, 0.0, 1.0])
                    col += 4
                else:
                    bl.extend([ra[col + m] + (rb[col + m] - ra[col + m]) * w for m in range(3)])
                    col += 3
            raw_frames[-ov + k] = bl
        raw_frames.extend(al[ov:])

    raw_frames = raw_frames[:n_total]
    while len(raw_frames) < n_total:
        raw_frames.append(list(raw_frames[-1]))

    bip_full = f"{prefix}/Bip001"
    out_frames: list[list[float]] = []
    prev_q: dict[int, list[float]] = {}
    for fi, row in enumerate(raw_frames):
        u = fi / (n_total - 1) if n_total > 1 else 0.0
        dy = sample_curve_1d(vert_curve, u) / rig_scale
        fixed: list[float] = []
        col = 0
        for bi_idx, (fp, attr, _) in enumerate(ref_bindings):
            if attr == 2:
                q = row[col:col + 4]
                if bi_idx in prev_q and sum(x * y for x, y in zip(prev_q[bi_idx], q)) < 0.0:
                    q = [-x for x in q]
                prev_q[bi_idx] = q
                fixed.extend(q)
                col += 4
            else:
                vals = list(row[col:col + 3])
                if fp == bip_full and attr == 1:
                    # Keep Edras centered over Ling's hitbox & locked 1:1 to Ling's 5.55m vertical leap arc!
                    vals[0] *= 0.22
                    vals[1] = 1.06 + dy
                fixed.extend(vals)
                col += 3
        out_frames.append(fixed)
    return ref_bindings, out_frames


def build_single_form_controller(
    tmpl_ctrl_tt: dict,
    clip_pids: list[int],
    state_specs: list[tuple[int, str, bool]],
) -> dict:
    """Construct clean 24-state Native Unity Mecanim AnimatorController (Single-Form TongShuai).
    Clean 2-entry m_SelectorStateConstantArray + exact 0-byte-error m_ControllerSize.
    """
    tt = copy.deepcopy(tmpl_ctrl_tt)
    tt["m_Name"] = "fbx_zeo_edras"
    n = len(state_specs)
    assert len(clip_pids) == n

    tt["m_AnimationClips"] = [{"m_FileID": 0, "m_PathID": pid} for pid in clip_pids]

    sm0 = tt["m_Controller"]["m_StateMachineArray"][0]["data"]
    tmpl_state = copy.deepcopy(sm0["m_StateConstantArray"][0]["data"])
    tmpl_trans = copy.deepcopy(tmpl_state["m_TransitionConstantArray"][0]["data"])

    action_hash = crc32_u32("action")
    layer_name = "Base Layer"
    layer_hash = crc32_u32(layer_name)
    tos: dict[int, str] = {
        0: "",
        action_hash: "action",
        layer_hash: layer_name,
        crc32_u32("fbx_zeo_edras"): "fbx_zeo_edras",
    }

    state_names: list[str] = [name for _, name, _ in state_specs]

    def make_transition(src_full: str, dst_idx: int, action_code: int) -> dict:
        tr = copy.deepcopy(tmpl_trans)
        dst_full = f"{layer_name}.{state_names[dst_idx]}"
        t_key = f"{src_full} -> {dst_full}"
        tid = crc32_u32(t_key)
        tos[tid] = t_key
        tr["m_ConditionConstantArray"] = [{
            "data": {
                "m_ConditionMode": 6,  # Equals
                "m_EventID": action_hash,
                "m_EventThreshold": float(action_code),
                "m_ExitTime": 0.0,
            }
        }]
        tr["m_DestinationState"] = dst_idx
        tr["m_FullPathID"] = tid
        tr["m_ID"] = tid
        tr["m_UserID"] = 0
        # Ultra-responsive transitions so spamming Skill 2 & weaving Basic Attacks has zero animation lag!
        dst_name = state_names[dst_idx]
        if dst_name.startswith("skill2_") or dst_name in ("attack4", "attack4_2"):
            tr["m_TransitionDuration"] = 0.025
        elif dst_name.startswith("attack") or dst_name in ("fight_idle", "run", "fastrun", "run2", "run3"):
            tr["m_TransitionDuration"] = 0.04
        else:
            tr["m_TransitionDuration"] = 0.05
        tr["m_TransitionOffset"] = 0.0
        tr["m_ExitTime"] = 0.0
        tr["m_HasExitTime"] = False
        tr["m_HasFixedDuration"] = True
        tr["m_InterruptionSource"] = 4
        tr["m_OrderedInterruption"] = True
        tr["m_CanTransitionToSelf"] = False
        return {"data": tr}

    new_states = []
    for idx in range(n):
        code, sname, is_loop = state_specs[idx]
        sfull = f"{layer_name}.{sname}"

        sid = crc32_u32(sname)
        sfid = crc32_u32(sfull)
        tos[sid] = sname
        tos[sfid] = sfull

        st = copy.deepcopy(tmpl_state)
        st["m_NameID"] = sid
        st["m_PathID"] = sfid
        st["m_FullPathID"] = sfid
        st["m_TagID"] = 0
        st["m_Speed"] = 1.0
        st["m_CycleOffset"] = 0.0
        st["m_WriteDefaultValues"] = True
        st["m_Loop"] = bool(is_loop)
        st["m_Mirror"] = False

        st["m_BlendTreeConstantIndexArray"] = [0]
        bt0 = st["m_BlendTreeConstantArray"][0]["data"]
        bt0["m_NodeArray"] = [bt0["m_NodeArray"][0]]
        bt0["m_NodeArray"][0]["data"]["m_ClipID"] = idx
        bt0["m_NodeArray"][0]["data"]["m_Duration"] = 1.0
        st["m_BlendTreeConstantArray"] = [{"data": bt0}]

        trans_list = []
        for j, (dcode, _, _) in enumerate(state_specs):
            if j == idx:
                continue
            trans_list.append(make_transition(sfull, j, dcode))

        st["m_TransitionConstantArray"] = trans_list
        new_states.append({"data": st})

    sm0["m_StateConstantArray"] = new_states
    sm0["m_AnyStateTransitionConstantArray"] = []
    sm0["m_SelectorStateConstantArray"] = [
        {
            "data": {
                "m_TransitionConstantArray": [{"data": {"m_Destination": 0, "m_ConditionConstantArray": []}}],
                "m_FullPathID": layer_hash,
                "m_IsEntry": True,
            }
        },
        {
            "data": {
                "m_TransitionConstantArray": [{"data": {"m_Destination": 30000, "m_ConditionConstantArray": []}}],
                "m_FullPathID": layer_hash,
                "m_IsEntry": False,
            }
        },
    ]
    sm0["m_DefaultState"] = 0
    sm0["m_SynchronizedLayerCount"] = 1
    tt["m_Controller"]["m_StateMachineArray"] = [{"data": sm0}]

    lay0 = tt["m_Controller"]["m_LayerArray"][0]["data"]
    lay0["m_StateMachineIndex"] = 0
    lay0["m_Binding"] = layer_hash
    tt["m_Controller"]["m_LayerArray"] = [{"data": lay0}]

    tt["m_Controller"]["m_Values"]["data"]["m_ValueArray"] = [
        {"m_ID": action_hash, "m_Type": 3, "m_Index": 0}
    ]
    tt["m_Controller"]["m_DefaultValues"]["data"]["m_PositionValues"] = []
    tt["m_Controller"]["m_DefaultValues"]["data"]["m_QuaternionValues"] = []
    tt["m_Controller"]["m_DefaultValues"]["data"]["m_ScaleValues"] = []
    tt["m_Controller"]["m_DefaultValues"]["data"]["m_IntValues"] = [70]
    tt["m_Controller"]["m_DefaultValues"]["data"]["m_FloatValues"] = []
    tt["m_Controller"]["m_DefaultValues"]["data"]["m_BoolValues"] = []

    tt["m_TOS"] = sorted(tos.items(), key=lambda x: x[0])
    tt["m_StateMachineBehaviourVectorDescription"] = {
        "m_StateMachineBehaviourRanges": [],
        "m_StateMachineBehaviourIndices": [],
    }
    tt["m_StateMachineBehaviours"] = []

    # Exact Unity 2019.4.33f1 ARM64 ControllerConstant AssetBlob allocation size (SS=2, ST=2, V=1 int, BN=S)
    num_states = len(new_states)
    num_trans = sum(len(s["data"]["m_TransitionConstantArray"]) for s in new_states)
    num_conds = sum(
        len(t["data"]["m_ConditionConstantArray"])
        for s in new_states
        for t in s["data"]["m_TransitionConstantArray"]
    )
    tt["m_ControllerSize"] = 612 + 296 * num_states + 80 * num_trans + 32 * num_conds
    return tt


def build_battle_bundle(
    out_path: Path,
    bundle_name: str,
    prefab_container_key: str,
    root_go_name: str,
    ling_vert_curves: dict[str, list[float]],
    rig_ts: dict,
    clips_ts: dict[str, dict],
    meshes_ts: dict[str, dict],
    tex_size: tuple[int, int] = (512, 512),
):
    print(f"\n=== Building {out_path.name} ({prefab_container_key}, tex={tex_size[0]}px) ===")
    env = UnityPy.load(str(DONOR_BATTLE))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]

    tmpl_go = next(o for o in sf.objects.values() if o.type.name == "GameObject")
    tmpl_tr = next(o for o in sf.objects.values() if o.type.name == "Transform")
    tmpl_mesh = next(o for o in sf.objects.values() if o.type.name == "Mesh")
    tmpl_smr = next(o for o in sf.objects.values() if o.type.name == "SkinnedMeshRenderer")
    tmpl_tex = next(o for o in sf.objects.values() if o.type.name == "Texture2D")
    tmpl_clip = next(o for o in sf.objects.values() if o.type.name == "AnimationClip")
    tmpl_mat_pbs = next(o for o in sf.objects.values() if o.type.name == "Material" and o.read().m_Name == "zeo_skin09_pbs")
    tmpl_mat_fx = next(o for o in sf.objects.values() if o.type.name == "Material" and o.read().m_Name == "FX_M_84_skin09_LC_181")

    # Record donor textures/materials so we can prune unused donor Ling textures after building
    donor_tex_pids = {pid for pid, o in sf.objects.items() if o.type.name == "Texture2D"}
    donor_mat_pids = {pid for pid, o in sf.objects.items() if o.type.name == "Material"}

    next_pid = [8000000000001]
    created_pids: set[int] = set()
    saved_tts: dict[int, dict] = {}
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
        saved_tts[pid] = tt
        return pid

    ab_obj = next(o for o in sf.objects.values() if o.type.name == "AssetBundle")
    ab_tt = ab_obj.read_typetree()
    # CRITICAL: Preserve ALL external (m_FileID != 0) shader/resource entries from donor m_PreloadTable!
    donor_ext_preloads = [copy.deepcopy(pp) for pp in ab_tt["m_PreloadTable"] if pp["m_FileID"] != 0]
    outer_go_pid = ab_tt["m_Container"][0][1]["asset"]["m_PathID"]
    outer_go_tt = sf.objects[outer_go_pid].read_typetree()
    outer_tr_pid = next(c["component"]["m_PathID"] for c in outer_go_tt["m_Component"] if sf.objects[c["component"]["m_PathID"]].type.name == "Transform")
    outer_tr_tt = sf.objects[outer_tr_pid].read_typetree()
    inner_tr_pid = outer_tr_tt["m_Children"][0]["m_PathID"]
    inner_tr_tt = sf.objects[inner_tr_pid].read_typetree()
    inner_go_pid = inner_tr_tt["m_GameObject"]["m_PathID"]
    inner_go_tt = sf.objects[inner_go_pid].read_typetree()

    outer_go_tt["m_Name"] = root_go_name
    inner_go_tt["m_Name"] = root_go_name
    sf.objects[outer_go_pid].save_typetree(outer_go_tt)
    sf.objects[inner_go_pid].save_typetree(inner_go_tt)

    kept_children = []
    removed_pids = set()
    for ch in inner_tr_tt["m_Children"]:
        ctp = ch["m_PathID"]
        ctt = sf.objects[ctp].read_typetree()
        cgp = ctt["m_GameObject"]["m_PathID"]
        cgo = sf.objects[cgp].read_typetree()
        if cgo["m_Name"] in ("zeo_skin09", "zeo_skin09_01"):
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

    white_tex_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_white_16", Image.new("RGBA", (16, 16), (255, 255, 255, 255))))
    spec_neutral_pid = add_obj(tmpl_tex, build_unity2019_texture_tt(tmpl_tex.read_typetree(), "edras_spec_neutral", Image.new("RGBA", (16, 16), (128, 128, 128, 255))))

    def create_material_for_smr(form_key: str, smr_name: str, mdata: dict) -> int:
        tex_dict = mdata["materials"][0]["textures"] if mdata["materials"] else {}
        is_ef = "_EF" in smr_name
        safe = f"{form_key}_{smr_name}".replace(" ", "_").replace("(", "").replace(")", "")

        if not is_ef:
            mtt = copy.deepcopy(tmpl_mat_pbs.read_typetree())
            mtt["m_Name"] = f"mat_{safe}"
            main_tex_pid = white_tex_pid
            diff_hd = None
            if "_MainTex" in tex_dict:
                diff_hd = upscale_battle_hd_texture(Image.open(tex_dict["_MainTex"]["file"]), tex_size)
                main_tex_pid = add_obj(
                    tmpl_tex,
                    build_unity2019_texture_tt(
                        tmpl_tex.read_typetree(), f"tex_{safe}_d", diff_hd,
                        TextureFormat.ETC2_RGBA8, color_space=1, aniso=8, generate_mipmaps=True,
                    ),
                )
            ms_file = tex_dict.get("_MetalSmoothTex", {}).get("file")
            lt_file = tex_dict.get("_LightTex", {}).get("file")
            aux_sz = (512, 512) if tex_size[0] >= 1024 else (256, 256)
            ree_im = derive_rough_emissive_env(ms_file, lt_file, aux_sz)
            ree_pid = add_obj(
                tmpl_tex,
                build_unity2019_texture_tt(
                    tmpl_tex.read_typetree(), f"tex_{safe}_ree", ree_im,
                    TextureFormat.ETC2_RGB, color_space=1, aniso=4, generate_mipmaps=True,
                ),
            )
            spec_pid = spec_neutral_pid
            if diff_hd is not None:
                spec_im = derive_specular_map(diff_hd, ms_file, aux_sz)
                spec_pid = add_obj(
                    tmpl_tex,
                    build_unity2019_texture_tt(
                        tmpl_tex.read_typetree(), f"tex_{safe}_spec", spec_im,
                        TextureFormat.ETC2_RGB, color_space=1, aniso=4, generate_mipmaps=True,
                    ),
                )

            new_tex_envs = []
            for tk, tv in mtt["m_SavedProperties"]["m_TexEnvs"]:
                tv = copy.deepcopy(tv)
                if tk == "_MainTex":
                    tv["m_Texture"] = {"m_FileID": 0, "m_PathID": main_tex_pid}
                elif tk == "_RoughEmissiveEnv":
                    tv["m_Texture"] = {"m_FileID": 0, "m_PathID": ree_pid}
                elif tk == "_SpecularTex":
                    tv["m_Texture"] = {"m_FileID": 0, "m_PathID": spec_pid}
                elif tk in ("_Flu_Mask", "_Flu_Tex", "_LaserTex"):
                    tv["m_Texture"] = {"m_FileID": 0, "m_PathID": 0}
                new_tex_envs.append((tk, tv))
            mtt["m_SavedProperties"]["m_TexEnvs"] = new_tex_envs

            float_overrides = {
                "_EFF_FLU_ON": 0.0,
                "_EFF_MAP_ON": 0.0,
                "_EFF_MAP_NEW_ON": 0.0,
                "_Flu_Intensity": 0.0,
                "_LaserIntensity": 0.0,
                "_LaserBlend": 0.0,
                "_Glint_Intensity": 0.45,
                "_MainTexBrightness": 1.08,
                "_EmiIntensity": 1.35,
                "_EnvSpecularIntensity": 2.0,
                "_RimIntensity": 0.72,
                "_RimPower": 1.6,
            }
            mtt["m_SavedProperties"]["m_Floats"] = [
                (fk, float_overrides.get(fk, fv)) for fk, fv in mtt["m_SavedProperties"]["m_Floats"]
            ]
            # Replace Neobeast's neon-green _RimColor & _Glint_Color with clean Champagne-Ivory studio battle lighting!
            color_overrides = {
                "_RimColor": {"r": 1.00, "g": 0.96, "b": 0.84, "a": 1.0},
                "_Glint_Color": {"r": 1.00, "g": 0.96, "b": 0.80, "a": 1.0},
                "_Flu_Color": {"r": 0.0, "g": 0.0, "b": 0.0, "a": 0.0},
                "_EnvDiffuseLighting": {"r": 0.34, "g": 0.34, "b": 0.36, "a": 1.0},
                "_LightColor": {"r": 1.06, "g": 1.04, "b": 1.00, "a": 1.0},
                "_ShadowColor": {"r": 0.22, "g": 0.23, "b": 0.28, "a": 1.0},
            }
            mtt["m_SavedProperties"]["m_Colors"] = [
                (ck, color_overrides.get(ck, cv)) for ck, cv in mtt["m_SavedProperties"]["m_Colors"]
            ]
            # Keep donor's verified precompiled High-Quality PBR keyword combo (with _Flu_Intensity=0 / _Flu_Color=0)
            mtt["m_ShaderKeywords"] = "_EFF_FLU_ON _ML_QUALITY_HIGH_ON"
            return add_obj(tmpl_mat_pbs, mtt)
        else:
            mtt = copy.deepcopy(tmpl_mat_fx.read_typetree())
            mtt["m_Name"] = f"mat_{safe}"
            diff_pid = white_tex_pid
            for key_cand in ("_MainTex", "_MainTex1"):
                if key_cand in tex_dict:
                    im = upscale_battle_hd_texture(Image.open(tex_dict[key_cand]["file"]), (256, 256))
                    diff_pid = add_obj(
                        tmpl_tex,
                        build_unity2019_texture_tt(
                            tmpl_tex.read_typetree(), f"tex_{safe}_fx", im,
                            TextureFormat.ETC2_RGBA8, color_space=1, aniso=4, generate_mipmaps=True,
                        ),
                    )
                    break
            mask_pid = white_tex_pid
            if "_MaskTex" in tex_dict:
                im = Image.open(tex_dict["_MaskTex"]["file"]).convert("RGBA").resize((256, 256), Image.LANCZOS)
                mask_pid = add_obj(
                    tmpl_tex,
                    build_unity2019_texture_tt(
                        tmpl_tex.read_typetree(), f"tex_{safe}_msk", im,
                        TextureFormat.ETC2_RGBA8, color_space=1, aniso=4, generate_mipmaps=True,
                    ),
                )

            new_tex_envs = []
            for tk, tv in mtt["m_SavedProperties"]["m_TexEnvs"]:
                tv = copy.deepcopy(tv)
                if tk == "_Diffuse":
                    tv["m_Texture"] = {"m_FileID": 0, "m_PathID": diff_pid}
                elif tk == "_Mask":
                    tv["m_Texture"] = {"m_FileID": 0, "m_PathID": mask_pid}
                elif tk == "_DissolveTex":
                    tv["m_Texture"] = {"m_FileID": 0, "m_PathID": white_tex_pid}
                new_tex_envs.append((tk, tv))
            mtt["m_SavedProperties"]["m_TexEnvs"] = new_tex_envs

            # Pure Pale Champagne-Gold on hero energy ribbons (zero red/orange skew in _GChannel!)
            ef_colors = {
                "_DiffuseColor": {"r": 1.00, "g": 0.94, "b": 0.62, "a": 0.85},
                "_LeftColor": {"r": 1.00, "g": 0.96, "b": 0.76, "a": 1.0},
                "_RightColor": {"r": 1.00, "g": 0.92, "b": 0.56, "a": 1.0},
                "_GChannel": {"r": 1.25, "g": 1.16, "b": 0.72, "a": 1.0},
                "_DissolveColor": {"r": 1.00, "g": 0.96, "b": 0.78, "a": 1.0},
            }
            mtt["m_SavedProperties"]["m_Colors"] = [
                (ck, ef_colors.get(ck, cv)) for ck, cv in mtt["m_SavedProperties"]["m_Colors"]
            ]
            return add_obj(tmpl_mat_fx, mtt)

    def build_form_subtree(form_key: str, form_root_name: str, rig: dict, meshes_map: dict[str, dict], scale_val: float, default_enabled: bool):
        nodes = rig["nodes"]
        old_root_pid = rig["root_t_pid"]

        old_to_new_tr: dict[int, int] = {}
        old_to_new_go: dict[int, int] = {}
        for old_pid_str in nodes:
            old_pid = int(old_pid_str)
            old_to_new_go[old_pid] = alloc_pid()
            old_to_new_tr[old_pid] = alloc_pid()

        smr_by_tpid = {md["smr_t_pid"]: md for md in meshes_map.values()}
        created_pbr_go_pids: list[int] = []
        created_smr_paths: list[str] = []

        for old_pid_str, nd in nodes.items():
            old_pid = int(old_pid_str)
            go_pid = old_to_new_go[old_pid]
            tr_pid = old_to_new_tr[old_pid]
            is_root = (old_pid == old_root_pid)

            comps = [{"component": {"m_FileID": 0, "m_PathID": tr_pid}}]

            if old_pid in smr_by_tpid:
                mdata = smr_by_tpid[old_pid]
                smr_name = mdata["smr_name"]
                safe_name = f"{form_key}_{smr_name}".replace(" ", "_").replace("(", "").replace(")", "")
                bnames = [nodes[str(btp)]["name"] for btp in mdata["bone_t_pids"]]
                rb = mdata["root_bone_t_pid"]
                rb_name = nodes[str(rb)]["name"] if str(rb) in nodes else (bnames[0] if bnames else "")
                mesh_tt = build_unity2019_mesh_tt(tmpl_mesh.read_typetree(), f"mesh_{safe_name}", mdata, bnames, rb_name)
                mesh_pid = add_obj(tmpl_mesh, mesh_tt)
                mat_pid = create_material_for_smr(form_key, smr_name, mdata)

                smr_tt = copy.deepcopy(tmpl_smr.read_typetree())
                smr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
                smr_tt["m_Enabled"] = 1 if default_enabled else 0
                smr_tt["m_Materials"] = [{"m_FileID": 0, "m_PathID": mat_pid}]
                smr_tt["m_Mesh"] = {"m_FileID": 0, "m_PathID": mesh_pid}
                smr_tt["m_Bones"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[btp]} for btp in mdata["bone_t_pids"]]
                smr_tt["m_RootBone"] = {"m_FileID": 0, "m_PathID": old_to_new_tr[rb]} if rb in old_to_new_tr else {"m_FileID": 0, "m_PathID": old_to_new_tr[old_root_pid]}
                smr_tt["m_AABB"] = {
                    "m_Center": {"x": 0.0, "y": 1.0, "z": 0.0},
                    "m_Extent": {"x": 5.0, "y": 8.0, "z": 5.0},
                }
                smr_tt["m_UpdateWhenOffscreen"] = False
                smr_pid = add_obj(tmpl_smr, smr_tt)
                comps.append({"component": {"m_FileID": 0, "m_PathID": smr_pid}})
                # ObjectOption2.renderObject holds GameObject PPtrs (NOT SkinnedMeshRenderer PPtrs!)
                # and matches DONOR_BTL by including PBR hero GameObjects only (excluding additive _EF FX meshes).
                if "_EF" not in smr_name:
                    created_pbr_go_pids.append(go_pid)
                created_smr_paths.append(f"{form_root_name}/{nd['rel_path']}")

            go_tt = copy.deepcopy(tmpl_go.read_typetree())
            go_tt["m_Name"] = form_root_name if is_root else nd["name"]
            go_tt["m_Component"] = comps
            go_tt["m_Layer"] = inner_go_tt["m_Layer"]
            go_tt["m_IsActive"] = True
            go_clone = copy.copy(tmpl_go)
            go_clone.path_id = go_pid
            go_clone.save_typetree(go_tt)
            sf.objects[go_pid] = go_clone
            saved_tts[go_pid] = go_tt

            if is_root:
                father_pid = inner_tr_pid
            else:
                father_old = next(int(p) for p, d in nodes.items() if old_pid in d["children"])
                father_pid = old_to_new_tr[father_old]

            tr_tt = copy.deepcopy(tmpl_tr.read_typetree())
            tr_tt["m_GameObject"] = {"m_FileID": 0, "m_PathID": go_pid}
            tr_tt["m_Father"] = {"m_FileID": 0, "m_PathID": father_pid}
            tr_tt["m_Children"] = [{"m_FileID": 0, "m_PathID": old_to_new_tr[c]} for c in nd["children"]]
            if is_root:
                s0 = scale_val if default_enabled else 0.0001
                tr_tt["m_LocalPosition"] = {"x": 0.0, "y": 0.0, "z": 0.0}
                tr_tt["m_LocalRotation"] = {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0}
                tr_tt["m_LocalScale"] = {"x": s0, "y": s0, "z": s0}
            else:
                p = [0.0, 0.0, 0.0] if old_pid in smr_by_tpid else nd["pos"]
                r = nd["rot"]
                s = nd["scale"]
                tr_tt["m_LocalPosition"] = {"x": p[0], "y": p[1], "z": p[2]}
                tr_tt["m_LocalRotation"] = {"x": r[0], "y": r[1], "z": r[2], "w": r[3]}
                tr_tt["m_LocalScale"] = {"x": s[0], "y": s[1], "z": s[2]}
            tr_clone = copy.copy(tmpl_tr)
            tr_clone.path_id = tr_pid
            tr_clone.save_typetree(tr_tt)
            sf.objects[tr_pid] = tr_clone
            saved_tts[tr_pid] = tr_tt

        return old_to_new_tr[old_root_pid], created_pbr_go_pids, created_smr_paths

    ts_root_tr, ts_pbr_go_pids, ts_smr_paths = build_form_subtree("tongshuai", "Form_TongShuai", rig_ts, meshes_ts, 0.89, default_enabled=True)

    kept_children.append({"m_FileID": 0, "m_PathID": ts_root_tr})
    inner_tr_tt["m_Children"] = kept_children
    sf.objects[inner_tr_pid].save_typetree(inner_tr_tt)
    saved_tts[inner_tr_pid] = inner_tr_tt

    # Update ObjectOption2.renderObject with PBR GameObject PathIDs (CRITICAL: MLBB types renderObject as GameObject[]!)
    for o in sf.objects.values():
        if o.type.name == "MonoBehaviour":
            tt = o.read_typetree()
            if "renderObject" in tt:
                tt["renderObject"] = [{"m_FileID": 0, "m_PathID": pid} for pid in ts_pbr_go_pids]
                o.save_typetree(tt)
                break

    # Build 100% genuine Generic Avatar covering EVERY node under inner_tr_pid (`hero_zeo_skin`)
    av_obj = next(o for o in sf.objects.values() if o.type.name == "Avatar")
    new_av_tt = build_generic_avatar_tt(av_obj.read_typetree(), sf, inner_tr_pid, "fbx_zeo_edrasAvatar", saved_tts)
    av_obj.save_typetree(new_av_tt)
    print(f"  Built Generic Avatar '{new_av_tt['m_Name']}' (nodes={len(new_av_tt['m_TOS'])}, m_AvatarSize={new_av_tt['m_AvatarSize']})")

    # Build all 24 Single-Form TongShuai AnimationClips
    tmpl_clip_tt = tmpl_clip.read_typetree()
    clip_pids: list[int] = []
    state_specs: list[tuple[int, str, bool]] = []
    const_ts = [("Form_TongShuai", 3, TYPE_TRANSFORM, [0.89, 0.89, 0.89])]

    for code, state_name, is_loop, target_dur, ts_cname, vert_key, ts_u0, ts_u1, vmode in LING_ACTION_SPEC:
        state_specs.append((code, state_name, is_loop))
        vcurve = ling_vert_curves.get(vert_key) if vert_key else None

        if code == 30:
            # DYNAMIC 3-PHASE ULTIMATE (skill3): KIdle_TIdle_End aerial spin -> Home Golden Phoenix flourish -> Spell3B slam!
            b_ult, f_ult = build_light_ult_clip(
                clips_ts["KIdle_TIdle_End"], clips_ts["Home"], clips_ts["Spell3B"],
                "Form_TongShuai", 0.89, vcurve or [0.0, 4.5, 0.0],
                target_dur=target_dur, blend_frames=4, fps=30.0,
            )
            cl_ult = build_unity2019_clip_tt(tmpl_clip, tmpl_clip_tt, "skill3", target_dur, False, 30.0, b_ult, f_ult, const_ts)
            clip_pids.append(add_obj(tmpl_clip, cl_ult))
        else:
            ba, fa = resample_edras_clip(clips_ts[ts_cname], "Form_TongShuai", target_dur, 30.0, vcurve, 0.89, ts_u0, ts_u1, vert_mode=vmode)
            cl = build_unity2019_clip_tt(tmpl_clip, tmpl_clip_tt, state_name, target_dur, is_loop, 30.0, ba, fa, const_ts)
            clip_pids.append(add_obj(tmpl_clip, cl))

    # Build 24-State Single-Form AnimatorController
    ctrl_obj = next(o for o in sf.objects.values() if o.type.name == "AnimatorController")
    new_ctrl_tt = build_single_form_controller(ctrl_obj.read_typetree(), clip_pids, state_specs)
    ctrl_obj.save_typetree(new_ctrl_tt)

    # Point Animator.m_Avatar to our new Generic Avatar (`fbx_zeo_edrasAvatar`)
    anim_obj = next(o for o in sf.objects.values() if o.type.name == "Animator")
    anim_tt = anim_obj.read_typetree()
    anim_tt["m_Avatar"] = {"m_FileID": 0, "m_PathID": av_obj.path_id}
    anim_tt["m_Controller"] = {"m_FileID": 0, "m_PathID": ctrl_obj.path_id}
    anim_tt["m_CullingMode"] = 0  # AlwaysAnimate
    anim_tt["m_HasTransformHierarchy"] = True
    anim_tt["m_AllowConstantClipSamplingOptimization"] = True
    anim_obj.save_typetree(anim_tt)

    # Prune unused donor AnimationClips, removed donor SMRs, AND unreferenced donor Materials/Textures
    keep_clip_pids = set(clip_pids)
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

    removed_count = 0
    for pid in list(sf.objects.keys()):
        o = sf.objects[pid]
        drop = False
        if o.type.name == "AnimationClip" and pid not in keep_clip_pids:
            drop = True
        elif pid in removed_pids:
            drop = True
        elif pid in donor_mat_pids and pid not in referenced_mat_pids:
            drop = True
        elif pid in donor_tex_pids and pid not in referenced_tex_pids:
            drop = True
        if drop:
            del sf.objects[pid]
            removed_count += 1

    # Update AssetBundle metadata (preserve ALL external m_FileID != 0 preload entries!)
    all_pids = sorted(pid for pid in sf.objects.keys() if pid != ab_obj.path_id)
    preload_table = [{"m_FileID": 0, "m_PathID": pid} for pid in all_pids] + donor_ext_preloads
    full_ab_name = f"assets/res_version/android/art/android/{bundle_name}"
    ab_tt["m_Name"] = full_ab_name
    ab_tt["m_AssetBundleName"] = full_ab_name
    ab_tt["m_PreloadTable"] = preload_table
    ab_tt["m_Container"] = [
        (prefab_container_key, {
            "preloadIndex": 0,
            "preloadSize": len(preload_table),
            "asset": {"m_FileID": 0, "m_PathID": outer_go_pid},
        })
    ]
    ab_obj.save_typetree(ab_tt)

    new_cab = "CAB-" + hashlib.md5(f"ling_edras_light_{bundle_name}_v3_3_hd".encode()).hexdigest()
    old_cab = next(k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS"))
    bf.files[new_cab] = bf.files.pop(old_cab)
    for rk in list(bf.files.keys()):
        if rk.endswith(".resS"):
            need_ress = False
            for pid, o in sf.objects.items():
                if pid in created_pids:
                    continue
                if o.type.name == "Texture2D":
                    t_sd = o.read_typetree().get("m_StreamData", {})
                    if t_sd.get("size", 0) > 0 and rk in t_sd.get("path", ""):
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

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = bf.save(packer="lz4")
    out_path.write_bytes(raw)
    print(f"  Saved {out_path} ({len(raw):,} bytes, CAB={new_cab}, pruned {removed_count} old objs)")


def verify_built_bundle(path: Path):
    env = UnityPy.load(str(path))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]
    all_pids = set(sf.objects.keys())
    ctrl_info = None
    av_info = None
    smr_count = 0
    clip_count = 0
    ab_keys = []
    dangling = []

    def check_pptr(ctx: str, p: dict):
        if isinstance(p, dict) and p.get("m_FileID", 0) == 0 and p.get("m_PathID", 0) != 0:
            if p["m_PathID"] not in all_pids:
                dangling.append((ctx, p["m_PathID"]))

    for o in sf.objects.values():
        tt = o.read_typetree()
        if o.type.name == "AssetBundle":
            ab_keys = [k for k, _ in tt["m_Container"]]
            for pp in tt["m_PreloadTable"]:
                check_pptr("AssetBundle.preload", pp)
        elif o.type.name == "GameObject":
            for c in tt["m_Component"]:
                check_pptr(f"GO({tt['m_Name']}).comp", c["component"])
        elif o.type.name == "Transform":
            check_pptr("TR.go", tt["m_GameObject"])
            check_pptr("TR.father", tt["m_Father"])
            for c in tt["m_Children"]:
                check_pptr("TR.child", c)
        elif o.type.name == "Mesh":
            nb = len(tt["m_BindPose"])
            if nb > 0:
                assert len(tt["m_BoneNameHashes"]) == nb, f"Mesh {tt['m_Name']} boneNameHashes mismatch"
                assert len(tt["m_BonesAABB"]) == nb, f"Mesh {tt['m_Name']} bonesAABB mismatch"
        elif o.type.name == "SkinnedMeshRenderer":
            smr_count += 1
            check_pptr("SMR.go", tt["m_GameObject"])
            check_pptr("SMR.mesh", tt["m_Mesh"])
            check_pptr("SMR.rootBone", tt["m_RootBone"])
            for b in tt["m_Bones"]:
                check_pptr("SMR.bone", b)
            for m in tt["m_Materials"]:
                check_pptr("SMR.mat", m)
        elif o.type.name == "Material":
            for tk, tv in tt["m_SavedProperties"]["m_TexEnvs"]:
                check_pptr(f"Mat({tt['m_Name']}).{tk}", tv["m_Texture"])
        elif o.type.name == "Texture2D":
            if 8000000000000 <= o.path_id < 8000001000000:
                assert tt["m_Name"].startswith(("tex_", "edras_")), f"Corrupted texture name: {tt['m_Name']}"
                assert len(tt["image data"]) == tt["m_CompleteImageSize"] > 0
                assert tt["m_StreamData"]["size"] == 0
        elif o.type.name == "Avatar":
            n = len(tt["m_Avatar"]["m_AvatarSkeleton"]["data"]["m_Node"])
            expected_as = 384 + 112 * n + (0, 4, -8, -4)[n % 4]
            assert tt["m_AvatarSize"] == expected_as, f"Bad m_AvatarSize: {tt['m_AvatarSize']} vs {expected_as}"
            av_paths = {v for _, v in tt["m_TOS"]}
            assert n >= 100, f"Avatar missing Edras bones! Only {n} nodes"
            assert "Form_TongShuai/Bip001" in av_paths, "Avatar missing Form_TongShuai/Bip001!"
            assert "Form_KuangBao/Bip001" not in av_paths, "Form_KuangBao must be fully removed!"
            av_info = f"{tt['m_Name']}(nodes={n}, sz={tt['m_AvatarSize']})"
        elif o.type.name == "Animator":
            assert tt["m_Avatar"]["m_PathID"] in all_pids and tt["m_Avatar"]["m_PathID"] != 0, "Animator.m_Avatar must be populated!"
            assert tt["m_Controller"]["m_PathID"] in all_pids
        elif o.type.name == "AnimationClip":
            clip_count += 1
            exact_mc = measure_typetree_field(o, "m_MuscleClip", tt["m_MuscleClip"])
            assert tt["m_MuscleClipSize"] == exact_mc + 388, f"Bad m_MuscleClipSize on {tt['m_Name']}"
            cd = tt["m_MuscleClip"]["m_Clip"]["data"]
            dc_cnt = cd["m_DenseClip"]["m_CurveCount"]
            cc_cnt = len(cd["m_ConstantClip"]["data"])
            gb = tt["m_ClipBindingConstant"]["genericBindings"]
            c_idx = 0
            dense_runs, const_runs = [], []
            for b in gb:
                dim = 3 if b["attribute"] in (1, 3) else (4 if b["attribute"] == 2 else 1)
                tag = (b["typeID"], b["attribute"])
                tgt = dense_runs if c_idx < dc_cnt else const_runs
                if not tgt or tgt[-1] != tag:
                    tgt.append(tag)
                c_idx += dim
            assert c_idx == dc_cnt + cc_cnt == len(tt["m_MuscleClip"]["m_ValueArrayDelta"]), f"Curve count mismatch in {tt['m_Name']}"
            assert len(dense_runs) <= 4, f"Non-contiguous dense bindings in {tt['m_Name']}: {dense_runs}"
            assert len(const_runs) <= 4, f"Non-contiguous const bindings in {tt['m_Name']}: {const_runs}"
        elif o.type.name == "AnimatorController":
            for c in tt["m_AnimationClips"]:
                check_pptr("Ctrl.clip", c)
            sm0 = tt["m_Controller"]["m_StateMachineArray"][0]["data"]
            states = sm0["m_StateConstantArray"]
            n_t = sum(len(s["data"]["m_TransitionConstantArray"]) for s in states)
            n_c = sum(len(t["data"]["m_ConditionConstantArray"]) for s in states for t in s["data"]["m_TransitionConstantArray"])
            expected_cs = 612 + 296 * len(states) + 80 * n_t + 32 * n_c
            assert tt["m_ControllerSize"] == expected_cs, f"Bad m_ControllerSize: {tt['m_ControllerSize']} vs {expected_cs}"
            assert len(sm0["m_SelectorStateConstantArray"]) == 2
            assert len(states) == 24, f"Expected 24 single-form states, got {len(states)}"
            tos = dict(tt["m_TOS"])
            s_names = [tos[s["data"]["m_NameID"]] for s in states]
            assert not any(x.startswith("B_") for x in s_names), "Unexpected dual-form B_ states!"
            assert "skill3" in s_names and "fight_idle" in s_names
            ctrl_info = f"states={len(states)}, ctrlSize={tt['m_ControllerSize']}, clips={len(tt['m_AnimationClips'])}"
        elif o.type.name == "MonoBehaviour" and "renderObject" in tt:
            for r in tt["renderObject"]:
                check_pptr("ObjectOption2.renderObject", r)
                assert sf.objects[r["m_PathID"]].type.name == "GameObject", f"renderObject MUST be GameObject, got {sf.objects[r['m_PathID']].type.name}"
    # Verify ALL external PPtrs referenced in bundle are included in AssetBundle.m_PreloadTable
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
    ab_tt2 = next(o.read_typetree() for o in sf.objects.values() if o.type.name == "AssetBundle")
    for o in sf.objects.values():
        if o.type.name != "AssetBundle":
            _walk_ext(o.read_typetree())
    ext_in_pt = {(pp["m_FileID"], pp["m_PathID"]) for pp in ab_tt2["m_PreloadTable"] if pp["m_FileID"] != 0}
    assert not (ext_used - ext_in_pt), f"Missing external PPtrs in m_PreloadTable: {ext_used - ext_in_pt}"
    assert not dangling, f"Dangling PPtrs found in {path.name}: {dangling[:10]}"
    assert smr_count == 4, f"Expected 4 TongShuai SMRs, got {smr_count}"
    assert clip_count == 24, f"Expected 24 clips, got {clip_count}"
    print(f"  VERIFIED {path.name}: 0 dangling, ext_preload={len(ext_in_pt)}, SMRs={smr_count}, Clips={clip_count}, Avatar={av_info}, Ctrl=({ctrl_info})")


def main():
    ling_vert = load_ling_vertical_curves()
    print("Loaded Ling vertical leap curves:", {k: (len(v), round(max(v), 2)) for k, v in ling_vert.items()})

    rig_ts = json.loads((EXTRACT_DIR / "tongshuai/rig.json").read_text())

    needed_ts = set(x[4] for x in LING_ACTION_SPEC) | {"KRun_TRun_End", "KIdle_TIdle_End", "Home", "Spell3A", "Spell3B"}
    clips_ts = {k: json.loads((EXTRACT_DIR / f"tongshuai/clips/{k}.json").read_text()) for k in needed_ts}

    # Load HD Blender-remastered meshes for main battle bundle, original _Mid for extlow
    meshes_ts_hd = {s["name"]: json.loads((EXTRACT_DIR / f"tongshuai/meshes_hd/{s['name']}.json").read_text()) for s in rig_ts["smrs"]}
    meshes_ts_low = {s["name"]: json.loads(Path(s["mesh_file"]).read_text()) for s in rig_ts["smrs"]}

    # 1. Primary Battle Bundle (Full 43k-tri Blender HD Meshes + 1024px Full-Mipmap ETC2 HD Textures + HQ PBR)
    p_main = OUT_H_DIR / "hero_zeo_skin.unity3d"
    build_battle_bundle(
        p_main,
        bundle_name="hero_zeo_skin.unity3d",
        prefab_container_key="assets/art/prefabs/hero/84_zeo/hero_zeo_skin.prefab",
        root_go_name="hero_zeo_skin",
        ling_vert_curves=ling_vert,
        rig_ts=rig_ts,
        clips_ts=clips_ts,
        meshes_ts=meshes_ts_hd,
        tex_size=(1024, 1024),
    )
    verify_built_bundle(p_main)

    # 2. Companion Battle Bundle (extlow: ALSO Full 43k-tri HD Meshes + 1024px Full-Mipmap HD Textures
    #    so in-game stays razor-sharp HD across Medium/High/Ultra & dynamic LOD settings!)
    p_low = OUT_H_DIR / "hero_zeo_skin_extlow_add.unity3d"
    build_battle_bundle(
        p_low,
        bundle_name="hero_zeo_skin_extlow_add.unity3d",
        prefab_container_key="assets/art/prefabs/hero/84_zeo/hero_zeo_skin_extlow_add.prefab",
        root_go_name="hero_zeo_skin_extlow_add",
        ling_vert_curves=ling_vert,
        rig_ts=rig_ts,
        clips_ts=clips_ts,
        meshes_ts=meshes_ts_hd,
        tex_size=(1024, 1024),
    )
    verify_built_bundle(p_low)


if __name__ == "__main__":
    main()
