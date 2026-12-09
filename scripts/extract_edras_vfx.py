"""Extract real Edras Light-Form (TongShuai) 3D VFX meshes & textures from AoV bundles.

Extracts from 595_lixin_battle_base.assetbundle + 595_lixin_battle_base_raw_mat.assetbundle:
  - Golden Vortex & Ink Mountains (LiXinTongshuai_fly_spell03A_02_LOD1)
  - Golden Phoenix & Wings (LiXinTongshuai_buff_031_LOD1, attack_03_1a_LOD1, attack_spell01C_LOD1)
  - Ink-Lotus Shockwave & Ground Pool (LiXinTongshuai_buff_011_LOD1, buff_031_end_LOD1)
  - Sword Slash Arcs & Feathers (LiXinTongshuai_attack_01_LOD1)
  - Ink Hit Sparks & Wutong Leaves (LiXin_Tongshuai_hurt01B_LOD1, yezi, mozhi)

Outputs to work/edras_extract/tongshuai/vfx/{meshes,textures}/ + visual contact sheet.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw
from UnityPy.export.MeshExporter import MeshHandler

sys.path.insert(0, "/home/marenyole/.gemini/antigravity-cli/brain/dbb62905-ca64-4bc1-b22f-98290370ba3e/scratch")
from aov_unpacker import load_aov_env

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
AOV_DIR = BASE / "source/files/Resources/1.64.1/assetbundle/battle/hero"
OUT_DIR = BASE / "work/edras_extract/tongshuai/vfx"
MESH_DIR = OUT_DIR / "meshes"
TEX_DIR = OUT_DIR / "textures"

# Curated map of semantic name -> AoV CAB-Sinon2077 Mesh PathID
CURATED_MESHES: dict[str, int] = {
    # Golden Vortex + Ink Mountain (Circled Green in ref image)
    "vortex_cone":         4438260131352035844,   # feng / feng_wai (528v, 768t)
    "vortex_swirl":       -2353710687420602636,   # xuanzhuan (66v, 64t)
    "vortex_ring_line":   -2975200085617658773,   # xuanzhuan_xian (99v, 128t)
    "vortex_airflow":     -1278890938449455296,   # 06_qiliu_ren_bian (84v, 120t)
    "ink_mountain":       -7375767093696392640,   # shan / obj02 (266v, 460t)
    "ink_ground_ring":    -1684129145496803127,   # line1_andi (240v, 240t)
    "ink_water_ripple":   -9062237525945216123,   # water01 (90v, 120t)
    # Golden Phoenix + Wings (Ref Videos 1, 2, 3)
    "phoenix_body":        5572289340465976336,   # 1314_guangxin_FengHuang_mid (2319v, 2155t)
    "phoenix_wing_ef":    -783121618971214225,    # EF_Wing_01 (140v, 216t)
    "phoenix_tail_ef":    -5668452074824154156,   # EF_WeiBa_01 (150v, 216t)
    "phoenix_wings_big":  -4089967716976720488,   # 50704_LiXinchibang_Mid (1308v, 1682t)
    "phoenix_wing_glow1": -1358196958733570293,   # EF_niao_chibang01 (336v, 540t)
    "phoenix_wing_glow3":  3834396731787454023,   # EF_niao_chibang03 (336v, 540t)
    "phoenix_wing_burst":  8941083681730384637,   # Ef_chibang_01 (77v, 120t)
    "phoenix_wing_glow_a":-4481855237735181533,   # chibang_glow_a (85v, 128t)
    "wutong_branch":       2242200274210554348,   # shumu (553v, 502t)
    # Dash Path & Ribbons (Ref Video 1 & 3)
    "dash_path_ribbon":   -8316799411233479936,   # lujing_1..4 (255v, 400t)
    "feather_trail":      -9146035140451985534,   # tuowei_07 (25v, 32t)
    "wing_trail":          4036367935385182227,   # tuowei (buff_031)
    # Ink Lotus Shockwave & Ground Pool (Ref Video 2 & 3)
    "ink_lotus_ring":      868417942386121016,    # kuosan01 (800v, 400t)
    "ink_burst_wave":     -4425677504299068843,   # kuosan_moshui (126v, 180t)
    "ink_ground_pool":    -2750506555380813214,   # dimian_shuimo (229v, 120t)
    # Sword Slash Arcs & Feathers/Leaves (Basic Atk / Skill 2)
    "slash_ink_outer":    -7815675774851129315,   # dg01_1_he (200v, 196t)
    "slash_gold_arc":     -8429929988282353663,   # dg03/04/05 (82v, 80t)
    "slash_gold_line":    -4805634700096833615,   # xian (279v, 219t)
    "slash_feathers":      8278904868695724212,   # dg_yumao02 (186v, 244t)
    "wutong_leaf":         3224313281107280520,   # yezi (81v, 128t)
    "feather_mesh":       -5963940125218395549,   # yumao (139v, 236t)
    "feather_absorb":      498073880137142045,    # yumao_p_xishou (155v, 240t)
    "ink_splash_mesh":    -6958824490957700608,   # mozhi (1) (65v, 96t)
}

# Curated map of semantic name -> AoV CAB-raw_mat Texture2D PathID
CURATED_TEXS: dict[str, int] = {
    # Vortex & Wind
    "vortex_main":         4514699358611895151,   # feng _MainTex (128x128)
    "vortex_noise":       -8222725528458457045,   # feng _DistortionTex/_DissolveTex (256x256)
    "vortex_swirl_line":   1181284156113288258,   # xuanzhuan_xian _MainTex2 (256x256)
    "vortex_swirl_band":   320846847030734607,    # xuanzhuan _MainTex2 (256x128)
    "vortex_airflow_tex":  7068606444894522386,   # 06_qiliu_ren_bian _MainTex (128x128)
    "vortex_glow":        -4269796450149536658,   # glow_ad _MainTex (128x128)
    # Ink Mountains & Ink Pools
    "ink_mountain_tex":    6520646126400717110,   # obj02 _MainTex1 (256x256)
    "ink_mountain_mask":  -6764691901711098493,   # obj02 _MainTex2 (128x128)
    "ink_ground_pool":     7245194307101425129,   # dimian_shuimo _MainTex2 (256x256)
    "ink_ground_ring":     5736600888028897613,   # line1_andi_23he _MainTex2 (512x512)
    "ink_ground_ring2":   -2312780583827305489,   # line1_andi_14he _MainTex2 (256x256)
    "ink_lotus_wave":     -2182608569747455824,   # kuosan01 _MainTex2 (256x256)
    "ink_lotus_mask":     -1401792511081788988,   # kuosan01 _MainTex1 (128x128)
    "ink_burst_glow":     -2874202207782960621,   # kuosan_moshui _GlowTex (128x128)
    "ink_smoke_dark":     -7547362155950515580,   # shuimo_andi _MainTex (256x256)
    "ink_smoke_he":       -3979716916410461868,   # shuimo_andi_he _MainTex (256x256)
    "ink_splash_1":        592830680980704845,    # mozhi _MainTex1 (128x128)
    "ink_splash_2":       -6223469221051979030,   # mozhi _MainTex2 (128x128)
    "ink_splash_dissolve": 6801493365975497676,   # mozhi _DissolveTex (128x128)
    "ink_particle_dot":   -7679938629417160846,   # lizi01_shuimo (64x64)
    "ink_droplet":        -3645832835840441336,   # shuidi (64x64)
    # Phoenix & Wings
    "phoenix_diffuse":     3749596363246052593,   # 1314_guangxin_FengHuang_mid _MainTex (256x256)
    "phoenix_mask":        4369223326909491109,   # 1314_guangxin_FengHuang_mid _MaskTex (256x256)
    "phoenix_wing_ef":     7356572604625456872,   # EF_Wing_01 / EF_WeiBa_01 _MainTex1 (256x256)
    "phoenix_wing_ef2":    5801226255786950203,   # EF_Wing_01 _MainTex2 (128x128)
    "wings_big_diffuse":   807310758849102122,    # 50704_LiXinchibang_Mid _MainTex (256x256)
    "wings_big_glow":      1489931663471531902,   # 50704_LiXinchibang_Mid _GlowTex (128x128)
    "wings_big_streak":    133491643622444244,    # EF_niao_chibang01 _MainTex2 (512x512)
    "wings_burst_tex":    -4210972020544379273,   # Ef_chibang_01 _MainTex (128x128)
    "wings_glow_a":        4121162402001062909,   # chibang_glow_a _MainTex (128x128)
    "wutong_branch_tex":  -2953732280427891039,   # shumu _MainTex (256x256)
    # Dash Path, Slash Arcs, Feathers, Leaves
    "dash_gold_path":      3484346015388014230,   # lujing_1 _MainTex2 (128x128)
    "dash_ink_path":      -995874963464726432,    # lujing_2 _MainTex2 (128x128)
    "dash_gold_streak":    6614539083224725779,   # lujing_3 _MainTex2 (128x128)
    "feather_trail_tex":  -5238777532064311837,   # tuowei_07 _MainTex2 (256x256)
    "slash_ink_tex":      -7348666590858174933,   # dg01_1_he _MainTex2 (128x64)
    "slash_gold_tex":      4526110070664532960,   # dg04 _MainTex2 (256x128)
    "slash_gold_edge":    -6447502977444554299,   # xian _MainTex2 (256x256)
    "slash_feather_gold": -7630152110701789423,   # dg_yumao02 (1) _MainTex2 (256x128)
    "slash_feather_ink":  -1551559597056231386,   # dg_yumao02 (2) _MainTex2 (128x64)
    "feather_3d_tex":      3418965999106498048,   # yumao _MainTex (256x256)
    "feather_part_tex":    2697596936995705470,   # yumao (3) _MainTex2 (256x256)
    "wutong_leaf_tex":     6549865451299718630,   # yezi _MainTex2 (128x128)
    "gold_spark_flare":    1714060650214632610,   # glow_add (3) (128x128)
    "gold_glow_soft":     -8103921764003429433,   # glow (2) (128x128)
    "gold_sparkle":        4784532583343428833,   # lizi 1 (3) (256x256)
    "ink_halo_soft":       8965180389232732209,   # glow_alp_he (128x128)
}


def decode_mesh_obj(mo) -> dict:
    mh = MeshHandler(mo.read())
    mh.process()
    vs = mh.m_Vertices
    if vs and isinstance(vs[0], (list, tuple)):
        verts = [[float(v[0]), float(v[1]), float(v[2])] for v in vs]
    else:
        verts = [[float(vs[i]), float(vs[i+1]), float(vs[i+2])] for i in range(0, len(vs), 3)]

    ns = mh.m_Normals or []
    if ns and isinstance(ns[0], (list, tuple)):
        norms = [[float(n[0]), float(n[1]), float(n[2])] for n in ns]
    elif ns:
        norms = [[float(ns[i]), float(ns[i+1]), float(ns[i+2])] for i in range(0, len(ns), 3)]
    else:
        norms = [[0.0, 1.0, 0.0]] * len(verts)

    u0 = mh.m_UV0 or []
    if u0 and isinstance(u0[0], (list, tuple)):
        uvs = [[float(u[0]), float(u[1])] for u in u0]
    elif u0:
        uvs = [[float(u0[i]), float(u0[i+1])] for i in range(0, len(u0), 2)]
    else:
        uvs = [[0.0, 0.0]] * len(verts)

    cols_raw = getattr(mh, "m_Colors", None) or []
    colors = []
    if cols_raw:
        if isinstance(cols_raw[0], (list, tuple)):
            for c in cols_raw:
                colors.append([float(c[0]), float(c[1]), float(c[2]), float(c[3] if len(c) > 3 else 1.0)])
        elif len(cols_raw) == len(verts) * 4:
            for i in range(0, len(cols_raw), 4):
                colors.append([float(cols_raw[i]), float(cols_raw[i+1]), float(cols_raw[i+2]), float(cols_raw[i+3])])

    tris_nested = mh.get_triangles()
    indices = []
    for sub in tris_nested:
        for tri in sub:
            indices.extend([int(tri[0]), int(tri[1]), int(tri[2])])

    xs = [v[0] for v in verts]; ys = [v[1] for v in verts]; zs = [v[2] for v in verts]
    bmin = [min(xs), min(ys), min(zs)] if verts else [0.0, 0.0, 0.0]
    bmax = [max(xs), max(ys), max(zs)] if verts else [0.0, 0.0, 0.0]
    return {
        "vertices": verts,
        "normals": norms[:len(verts)] if len(norms) >= len(verts) else norms + [[0.0, 1.0, 0.0]] * (len(verts) - len(norms)),
        "uv0": uvs[:len(verts)] if len(uvs) >= len(verts) else uvs + [[0.0, 0.0]] * (len(verts) - len(uvs)),
        "colors": colors[:len(verts)] if len(colors) >= len(verts) else [],
        "indices": indices,
        "bounds_min": bmin,
        "bounds_max": bmax,
    }


def main():
    MESH_DIR.mkdir(parents=True, exist_ok=True)
    TEX_DIR.mkdir(parents=True, exist_ok=True)

    env = load_aov_env([
        AOV_DIR / "595_lixin_battle_base.assetbundle",
        AOV_DIR / "595_lixin_battle_base_raw_h.assetbundle",
        AOV_DIR / "595_lixin_battle_base_raw_mat.assetbundle",
    ])
    main_sf = env.files["CAB-Sinon2077"]
    raw_mat = env.files["CAB-raw_mat"]

    # 1. Extract Meshes
    mesh_summary = {}
    for name, pid in CURATED_MESHES.items():
        if pid not in main_sf.objects:
            print(f"[WARN] Missing mesh {name} pid={pid}")
            continue
        mdata = decode_mesh_obj(main_sf.objects[pid])
        mdata["name"] = name
        (MESH_DIR / f"{name}.json").write_text(json.dumps(mdata))
        bmin, bmax = mdata["bounds_min"], mdata["bounds_max"]
        ext = [round(bmax[i] - bmin[i], 2) for i in range(3)]
        mesh_summary[name] = {
            "verts": len(mdata["vertices"]),
            "tris": len(mdata["indices"]) // 3,
            "has_colors": bool(mdata["colors"]),
            "extent": ext,
        }
        print(f"  [MESH] {name:<22} {len(mdata['vertices']):>4}v {len(mdata['indices'])//3:>4}t colors={bool(mdata['colors'])} ext={ext}")

    # 2. Extract Textures + Contact Sheet
    tiles = []
    for name, pid in CURATED_TEXS.items():
        if pid not in raw_mat.objects:
            print(f"[WARN] Missing tex {name} pid={pid}")
            continue
        img = raw_mat.objects[pid].read().image.convert("RGBA")
        img.save(TEX_DIR / f"{name}.png")
        tiles.append((name, img))
        print(f"  [TEX]  {name:<22} {img.size[0]}x{img.size[1]}")

    # Build contact sheet (6 cols x N rows) over dark charcoal checkerboard so BOTH gold & black ink are visible!
    cols = 6
    rows = (len(tiles) + cols - 1) // cols
    cell = 160
    sheet = Image.new("RGB", (cols * cell, rows * cell), (72, 78, 86))
    draw = ImageDraw.Draw(sheet)
    for idx, (name, img) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x0, y0 = c * cell, r * cell
        # subtle mid-gray background so black ink AND white/gold glow both pop clearly
        draw.rectangle([x0 + 2, y0 + 2, x0 + cell - 2, y0 + cell - 2], fill=(96, 102, 110), outline=(50, 54, 60))
        thumb = img.resize((cell - 16, cell - 28), Image.Resampling.LANCZOS)
        sheet.paste(thumb, (x0 + 8, y0 + 4), thumb)
        draw.text((x0 + 6, y0 + cell - 18), name[:22], fill=(255, 240, 180))
    sheet.save(OUT_DIR / "vfx_textures_sheet.png")
    (OUT_DIR / "manifest.json").write_text(json.dumps({"meshes": mesh_summary, "textures": [t[0] for t in tiles]}, indent=2))
    print(f"\nExtracted {len(mesh_summary)} meshes + {len(tiles)} textures -> {OUT_DIR}")


if __name__ == "__main__":
    main()
