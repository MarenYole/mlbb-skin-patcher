"""Build Complete Edras Light-Form (Official Dual-Art Splash & Moving Loading Card) UI Suite for MLBB Ling (zeo).

Produces Android UI bundles in skins/LingEdras/UI/android/:
  1. Hero841_add.unity3d                 - ANIMATED MOVING Loading Screen Card (MLBB native _ANIMA_ON shader!
                                           Uses restored watermark-free Official Splash Art + custom _AniMask
                                           [R=breathing sway, G=gold armor/blade glint, B=flowing hair/ribbon wind]
                                           + _Liuguang_Mask [luminous golden-ink aura outside both faces])
  2. Atlas_ShareBackground45_add.unity3d - Full 1640x1020 Widescreen Official Splash Art (Share84, preserves Share89)
  3. Atlas_Hero_Head.unity3d             - Tight 128x128 Yellow/Light-Form Edras Hero Head Portrait (HeroHead084)

Note: Custom skill button icons (Atlas_SkillIconAdd17_add.unity3d) are intentionally omitted per user request
so MLBB displays default Ling skill icons cleanly.

Also exposes build_ios_hero841_animated_card(out_path) and crop_edras_hero_head() for iPhone iOS parity!
"""
from __future__ import annotations

import copy
import hashlib
import math
import sys
from pathlib import Path

import UnityPy
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter
from UnityPy.enums import BuildTarget, TextureFormat

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_ling_edras_battle import build_unity2019_texture_tt

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
BRAIN_DIR = Path("/home/marenyole/.gemini/antigravity-cli/brain/dbb62905-ca64-4bc1-b22f-98290370ba3e")
VFX_TEX_DIR = BASE / "work/edras_extract/tongshuai/vfx/textures"

SRC_SPLASH_WIDE = BRAIN_DIR / "edras_splash_art_16x9_1796773836303.jpg"
SRC_LOADING_CARD = BRAIN_DIR / "edras_loading_card_9x16_1796773810177.jpg"

BACKUP_UI_ORIG = BASE / "work/backups/e3b7ef5/ling_neobeast_android/originals/UI/android"
TMPL_HERO841_ANDROID = BASE / "work/backups/e3b7ef5/zeo_skin11_android_3d/portraits/UI__android__Hero841_add.unity3d"
TMPL_HERO841_IOS = BASE / "skins/LingNEO/UI/android/Hero841_add.unity3d"

OUT_UI_ANDROID = BASE / "skins/LingEdras/UI/android"
OUT_PREVIEW_WIDE = BASE / "skins/LingEdras/preview.png"


def _fit_cover(im: Image.Image, tw: int, th: int, focus_x: float = 0.5, focus_y: float = 0.5) -> Image.Image:
    """Aspect-preserving cover crop centered around (focus_x, focus_y) and Lanczos-resized to (tw, th)."""
    sw, sh = im.size
    target_ar = tw / th
    src_ar = sw / sh
    if src_ar > target_ar:
        # Source wider -> crop horizontally
        cw = int(round(sh * target_ar))
        cx = int(round((sw - cw) * focus_x))
        cx = max(0, min(sw - cw, cx))
        box = (cx, 0, cx + cw, sh)
    else:
        # Source taller -> crop vertically
        ch = int(round(sw / target_ar))
        cy = int(round((sh - ch) * focus_y))
        cy = max(0, min(sh - ch, cy))
        box = (0, cy, sw, cy + ch)
    return im.crop(box).resize((tw, th), Image.Resampling.LANCZOS)


def generate_animated_card_assets(card_src_path: Path, size: tuple[int, int] = (512, 1024)) -> tuple[Image.Image, Image.Image, Image.Image]:
    """Generate (MainTex, _AniMask RGB, _Liuguang_Mask Grayscale) tailored pixel-accurately to the Official
    watermark-free Edras Dual-Art Loading Card (`edras_loading_card_9x16_1796773810177.jpg`):
      - _AniMask R: Alive torso/shoulder breathing sway (BOTH faces strictly protected so features stay razor-sharp!)
      - _AniMask G: Sharp metallic gold shimmer along Light-Form pauldrons, armor filigree, crown, & weapons (_Saoguang)
      - _AniMask B: Flowing wind ripple on Light-Form long blonde hair, Dark-Form crimson hair/ribbons, & silk cloak
      - _Liuguang_Mask: Luminous golden-ink energy flow across sky & diagonal slash arcs strictly OUTSIDE both faces!
    """
    w, h = size
    raw = Image.open(card_src_path).convert("RGBA")
    # 756x1344 (9:16) -> 512x1024 (1:2): focus_x=0.62 keeps Yellow-Form Edras's full face & crown cleanly inside
    # the right margin while preserving the upper figure completely on the left!
    main_im = _fit_cover(raw, w, h, focus_x=0.62, focus_y=0.50)
    rgb = ImageEnhance.Contrast(main_im.convert("RGB")).enhance(1.05)
    rgb = ImageEnhance.Color(rgb).enhance(1.04)
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=0.8, percent=50, threshold=2))
    main_rgba = rgb.convert("RGBA")

    # Verified landmarks in the cropped 512x1024 frame:
    #   - Upper figure face:       (nx=0.260, ny=0.220)
    #   - Lower-right Yellow face: (nx=0.810, ny=0.455)
    #   - Yellow torso/armor:      (nx=0.680, ny=0.720)
    #   - Upper torso/arm:         (nx=0.380, ny=0.280)
    #   - Flowing blonde hair:     (nx=0.900, ny=0.600)
    #   - Upper flowing hair/mane: (nx=0.320, ny=0.110)
    px = main_rgba.load()
    gray = rgb.convert("L")
    edges = gray.filter(ImageFilter.FIND_EDGES)
    epx = edges.load()

    r_img = Image.new("L", (w, h), 0)
    g_img = Image.new("L", (w, h), 0)
    b_img = Image.new("L", (w, h), 0)
    lg_img = Image.new("L", (w, h), 0)
    rpx, gpx, bpx, lpx = r_img.load(), g_img.load(), b_img.load(), lg_img.load()

    for y in range(h):
        ny = y / h
        for x in range(w):
            nx = x / w
            cr, cg, cb, _ = px[x, y]
            lum = (0.30 * cr + 0.59 * cg + 0.11 * cb) / 255.0
            warm_gold = max(0.0, (cr - cb) / 255.0) * lum

            # Distance to both faces (strictly keep faces steady & free of heavy distortion/glow!)
            d_face_light = math.hypot((nx - 0.810) / 0.16, (ny - 0.455) / 0.10)
            d_face_dark  = math.hypot((nx - 0.260) / 0.15, (ny - 0.220) / 0.09)
            d_face_min   = min(d_face_light, d_face_dark)
            face_protect = max(0.0, min(1.0, (d_face_min - 0.68) / 0.42))

            # Torso silhouettes for gentle breathing parallax
            d_torso_light = math.hypot((nx - 0.680) / 0.36, (ny - 0.720) / 0.28)
            d_torso_dark  = math.hypot((nx - 0.400) / 0.36, (ny - 0.270) / 0.20)
            hero_sil = max(
                max(0.0, 1.0 - max(0.0, d_torso_light - 0.50) / 0.50),
                max(0.0, 1.0 - max(0.0, d_torso_dark  - 0.50) / 0.50),
            )
            border_fade = min(1.0, min(nx, 1.0 - nx) / 0.05, min(ny, 1.0 - ny) / 0.035)

            # R channel: Smooth alive breathing sway on torsos/shoulders; faces stay locked steady!
            r_val = hero_sil * (0.20 + 0.80 * face_protect) * border_fade
            rpx[x, y] = min(255, int(r_val * 215))

            # G channel: Crisp metallic gold gleam on Yellow-Form armor, pauldrons, sword hilt, & edge highlights
            ev = epx[x, y] / 255.0
            g_val = min(1.0, (ev * 2.1 * (0.45 + 2.3 * warm_gold) + max(0.0, lum - 0.85) * 1.5) * face_protect) * border_fade
            gpx[x, y] = min(255, int(g_val * 255))

            # B channel: Wind ripple on long golden hair, upper mane/ribbons, & flowing robes
            hair_light  = math.exp(-(((nx - 0.91) / 0.16) ** 2 + ((ny - 0.62) / 0.22) ** 2))
            hair_dark   = math.exp(-(((nx - 0.30) / 0.28) ** 2 + ((ny - 0.10) / 0.13) ** 2))
            ribbon_zone = math.exp(-(((nx - 0.78) / 0.24) ** 2 + ((ny - 0.22) / 0.14) ** 2))
            cloak_low   = math.exp(-(((nx - 0.26) / 0.26) ** 2 + ((ny - 0.84) / 0.16) ** 2))
            b_val = min(1.0, (hair_light * 0.95 + hair_dark * 0.88 + ribbon_zone * 0.85 + cloak_low * 0.80) * face_protect * border_fade)
            bpx[x, y] = min(255, int(b_val * 235))

            # _Liuguang_Mask: Luminous ink-sky & golden slash flow across background / weapons, ZERO over faces!
            diag_sky = math.exp(-(((nx - 0.30) / 0.36) ** 2 + ((ny - 0.62) / 0.20) ** 2))
            top_right_sky = math.exp(-(((nx - 0.86) / 0.22) ** 2 + ((ny - 0.28) / 0.16) ** 2))
            weapon_glow = max(0.0, lum - 0.78) * 1.15 if (ny > 0.50 or nx < 0.28) else 0.0
            lg_val = min(1.0, (diag_sky * 0.85 + top_right_sky * 0.78 + weapon_glow) * face_protect * border_fade)
            lpx[x, y] = min(255, int(lg_val * 255))

    r_img = r_img.filter(ImageFilter.GaussianBlur(radius=4.5))
    b_img = b_img.filter(ImageFilter.GaussianBlur(radius=3.2))
    lg_img = lg_img.filter(ImageFilter.GaussianBlur(radius=4.0))
    ani_mask = Image.merge("RGBA", (r_img, g_img, b_img, Image.new("L", (w, h), 255)))
    liuguang_mask = Image.merge("RGBA", (lg_img, lg_img, lg_img, Image.new("L", (w, h), 255)))
    return main_rgba, ani_mask, liuguang_mask


def crop_edras_hero_head() -> Image.Image:
    """Tight 128x128 portrait centered squarely on Yellow/Gold Light-Form Edras's face & crown
    from the restored watermark-free 16:9 Official Splash Art (abundant margin around all 4 sides!).
    """
    wide = Image.open(SRC_SPLASH_WIDE).convert("RGBA")
    ww, wh = wide.size
    # Yellow/Light-Form Edras's face sits cleanly in open right-center: (cx=0.638*ww, cy=0.455*wh)
    side = int(round(wh * 0.295))
    cx = int(round(ww * 0.638))
    cy = int(round(wh * 0.455))
    x0 = max(0, min(ww - side, cx - side // 2))
    y0 = max(0, min(wh - side, cy - side // 2))
    head_im = wide.crop((x0, y0, x0 + side, y0 + side)).resize((128, 128), Image.Resampling.LANCZOS)
    head_im = ImageEnhance.Contrast(head_im.convert("RGB")).enhance(1.06).filter(ImageFilter.UnsharpMask(radius=0.7, percent=55, threshold=2)).convert("RGBA")
    return head_im


def _recolor_fx_tex_to_gold(im: Image.Image) -> Image.Image:
    """Convert any cyan/red/purple card FX texture to pure neutral/champagne-gold luminosity (zero red/cyan)."""
    rgba = im.convert("RGBA")
    px = rgba.load()
    for y in range(rgba.height):
        for x in range(rgba.width):
            r, g, b, a = px[x, y]
            hi = max(r, g, b)
            px[x, y] = (hi, min(255, int(hi * 0.94)), min(255, int(hi * 0.62)), a)
    return rgba


def _patch_animated_hero841(tmpl_path: Path, out_path: Path, is_ios: bool = False):
    """Build animated moving Hero841_add.unity3d (works natively for BOTH Android & iOS!)."""
    env = UnityPy.load(str(tmpl_path))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]

    # Generate bespoke Edras animated card artwork & masks (512x1024 HD or 256x512 exact?
    # Note: 512x1024 ETC2_RGB is only 256 KB and looks 4x sharper on modern Android & iPhone Retina displays!)
    main_im, ani_mask_im, lg_mask_im = generate_animated_card_assets(SRC_LOADING_CARD, size=(512, 1024))
    if not is_ios:
        dbg_dir = BASE / "work/edras_extract"
        dbg_dir.mkdir(parents=True, exist_ok=True)
        main_im.convert("RGB").save(dbg_dir / "verify_loading_card.png")
        ani_mask_im.convert("RGB").save(dbg_dir / "verify_loading_animask.png")

    mat_obj = next(o for o in sf.objects.values() if o.type.name == "Material")
    mat_tt = mat_obj.read_typetree()
    tex_pids = {k: v["m_Texture"]["m_PathID"] for k, v in mat_tt["m_SavedProperties"]["m_TexEnvs"] if v["m_Texture"]["m_PathID"] != 0}

    main_pid = tex_pids.get("_MainTex", 0)
    ani_pid = tex_pids.get("_AniMask", 0)
    lg_pid = tex_pids.get("_Liuguang_Mask", 0)
    fx_pids = {pid for k, pid in tex_pids.items() if k not in ("_MainTex", "_AniMask", "_Liuguang_Mask") and pid != 0}

    # Replace card textures with embedded ETC2_RGB / ETC2_RGBA8 (native on BOTH Android GLES3/Vulkan AND iPhone Metal!)
    for pid, o in sf.objects.items():
        if o.type.name != "Texture2D":
            continue
        tt = o.read_typetree()
        if pid == main_pid:
            new_tt = build_unity2019_texture_tt(tt, tt["m_Name"], main_im, TextureFormat.ETC2_RGB, color_space=1, aniso=4, generate_mipmaps=False)
            o.save_typetree(new_tt)
        elif pid == ani_pid:
            new_tt = build_unity2019_texture_tt(tt, tt["m_Name"], ani_mask_im, TextureFormat.ETC2_RGB, color_space=1, aniso=2, generate_mipmaps=False)
            o.save_typetree(new_tt)
        elif pid == lg_pid:
            new_tt = build_unity2019_texture_tt(tt, tt["m_Name"], lg_mask_im, TextureFormat.ETC2_RGB, color_space=1, aniso=2, generate_mipmaps=False)
            o.save_typetree(new_tt)
        elif pid in fx_pids:
            fx_im = _recolor_fx_tex_to_gold(o.read().image)
            new_tt = build_unity2019_texture_tt(tt, tt["m_Name"], fx_im, TextureFormat.ETC2_RGB, color_space=1, aniso=2, generate_mipmaps=False)
            o.save_typetree(new_tt)

    # Tune animated shader colors strictly to Pale Champagne-Gold & Luminous Ivory-Gold (ZERO red/cyan/purple!)
    gold_colors = {
        "_BG_Color":        {"r": 1.00, "g": 1.00, "b": 1.00, "a": 1.0},
        "_Color":           {"r": 1.00, "g": 1.00, "b": 1.00, "a": 1.0},
        "_Liuguang_Color":  {"r": 1.00, "g": 0.96, "b": 0.72, "a": 1.0},
        "_Liuguang2_Color": {"r": 1.00, "g": 0.93, "b": 0.58, "a": 1.0},
        "_Liuguang3_Color": {"r": 1.00, "g": 0.95, "b": 0.66, "a": 1.0},
        "_Liuguang3_Color1":{"r": 1.00, "g": 0.98, "b": 0.80, "a": 1.0},
        "_Liuguang4_Color": {"r": 0.98, "g": 0.91, "b": 0.56, "a": 1.0},
        "_Liuguang5_Color": {"r": 1.00, "g": 0.96, "b": 0.74, "a": 1.0},
        "_Noise_Color1":    {"r": 1.00, "g": 0.95, "b": 0.68, "a": 1.0},
        "_Noise_Color2":    {"r": 0.96, "g": 0.88, "b": 0.48, "a": 1.0},
        "_Saoguang_Color":  {"r": 1.00, "g": 0.97, "b": 0.76, "a": 1.0},
    }
    mat_tt["m_SavedProperties"]["m_Colors"] = [
        (k, gold_colors.get(k, v)) for k, v in mat_tt["m_SavedProperties"]["m_Colors"]
    ]
    anim_floats = {
        "_Anima": 1.0,
        "_AnimaSpeed": 1.45,
        "_AnimaStr": 1.0,
        "_AniLength_Intensity": 0.011,
        "_AniLength_Speed": 4.2,
        "_Liuguang2_Intensity": 1.8,
        "_Liuguang3_Intensity": 2.4,
        "_Liuguang3_Intensity1": 3.0,
        "_Saoguang_Intensity": 2.2,
    }
    mat_tt["m_SavedProperties"]["m_Floats"] = [
        (k, anim_floats.get(k, v)) for k, v in mat_tt["m_SavedProperties"]["m_Floats"]
    ]
    mat_obj.save_typetree(mat_tt)

    # Set platform target & AssetBundle name cleanly
    ab_obj = next(o for o in sf.objects.values() if o.type.name == "AssetBundle")
    ab_tt = ab_obj.read_typetree()
    plat = "ios" if is_ios else "android"
    ab_name = f"assets/res_version/{plat}/ui/{plat}/hero841_add.unity3d"
    ab_tt["m_Name"] = ab_name
    ab_tt["m_AssetBundleName"] = ab_name
    ab_obj.save_typetree(ab_tt)

    if is_ios:
        sf.target_platform = BuildTarget.iOS
        sf._m_target_platform = int(BuildTarget.iOS)
        for ex in sf.externals:
            ex.path = ex.path.replace("cab-f2f459222c9238e5954e6e42f2874ba6", "cab-c51a95c1f896c430e497cc777a3c7df1")
            ex.path = ex.path.replace("cab-5f26fc3129a78f73abb063d831f1b182", "cab-1e47521cacd95ab7d22feb2afed22e90")
    else:
        sf.target_platform = BuildTarget.Android
        sf._m_target_platform = int(BuildTarget.Android)

    # Unique CAB & remove any stale .resS (all textures are embedded inline cleanly!)
    new_cab = "CAB-" + hashlib.md5(f"ling_edras_hero841_anim_{plat}_v3_3".encode()).hexdigest()
    old_cab = next(k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS"))
    bf.files[new_cab] = bf.files.pop(old_cab)
    for rk in [k for k in list(bf.files.keys()) if k.endswith(".resS")]:
        del bf.files[rk]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = bf.save(packer="lz4")
    out_path.write_bytes(raw)
    print(f"  [ANIM LOADING CARD] {out_path} ({len(raw)//1024} KB, tp={sf.target_platform}, 512x1024 _ANIMA_ON)")


def build_ios_hero841_animated_card(out_path: Path):
    _patch_animated_hero841(TMPL_HERO841_IOS, out_path, is_ios=True)


def build_share_background_splash(out_path: Path):
    """Patch Share84 (0, 1028, 1640x1020) inside real device Atlas_ShareBackground45_add.unity3d with Edras Widescreen Splash Art!"""
    env = UnityPy.load(str(BACKUP_UI_ORIG / "Atlas_ShareBackground45_add.unity3d"))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]

    tex_obj = next(o for o in sf.objects.values() if o.type.name == "Texture2D")
    atlas_im = tex_obj.read().image.convert("RGBA")
    splash_src = Image.open(SRC_SPLASH_WIDE).convert("RGBA")
    share84_im = _fit_cover(splash_src, 1640, 1020, focus_x=0.50, focus_y=0.48)

    # Also save crisp 1280x796 pack preview.png
    OUT_PREVIEW_WIDE.parent.mkdir(parents=True, exist_ok=True)
    share84_im.resize((1280, 796), Image.Resampling.LANCZOS).convert("RGB").save(OUT_PREVIEW_WIDE)

    # Paste Share84 cleanly onto bottom slot (x=0, y=1028, w=1640, h=1020), preserving Share89 (Wanwan) at top!
    atlas_im.paste(share84_im, (0, 1028))

    tt = tex_obj.read_typetree()
    new_tt = build_unity2019_texture_tt(tt, tt["m_Name"], atlas_im, TextureFormat.ETC2_RGB, color_space=1, aniso=2, generate_mipmaps=False)
    tex_obj.save_typetree(new_tt)

    new_cab = "CAB-" + hashlib.md5(b"ling_edras_sharebg45_android_v3_3").hexdigest()
    old_cab = next(k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS"))
    bf.files[new_cab] = bf.files.pop(old_cab)
    for rk in [k for k in list(bf.files.keys()) if k.endswith(".resS")]:
        del bf.files[rk]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = bf.save(packer="lz4")
    out_path.write_bytes(raw)
    print(f"  [SPLASH ART 1640x1020] {out_path} ({len(raw)//1024} KB, Share84 replaced, Share89 preserved)")


def build_hero_head_icon(out_path: Path):
    """Patch ONLY HeroHead084 (128x128) inside real device Atlas_Hero_Head.unity3d (preserving all 136 other heroes!)."""
    env = UnityPy.load(str(BACKUP_UI_ORIG / "Atlas_Hero_Head.unity3d"))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]

    # Tight face close-up centered squarely on Yellow/Gold Light-Form Edras's face & crown
    head_im = crop_edras_hero_head()
    head_im.convert("RGB").save(BASE / "work/edras_extract/verify_herohead084.png")

    replaced_pid = None
    for pid, o in sf.objects.items():
        if o.type.name == "Texture2D":
            tt = o.read_typetree()
            if tt["m_Name"] == "HeroHead084":
                new_tt = build_unity2019_texture_tt(tt, "HeroHead084", head_im, TextureFormat.ETC2_RGB, color_space=1, aniso=2, generate_mipmaps=False)
                o.save_typetree(new_tt)
                replaced_pid = pid
                break
    assert replaced_pid is not None, "HeroHead084 not found in Atlas_Hero_Head.unity3d!"

    # Deterministic CAB rename while cleanly keeping .resS valid for the other 136 untouched heroes!
    new_cab = "CAB-" + hashlib.md5(b"ling_edras_hero_head_android_v3_3").hexdigest()
    old_cab = next(k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS"))
    bf.files[new_cab] = bf.files.pop(old_cab)
    for rk in list(bf.files.keys()):
        if rk.endswith(".resS") and old_cab in rk:
            new_ress = rk.replace(old_cab, new_cab)
            bf.files[new_ress] = bf.files.pop(rk)
            for pid, o in sf.objects.items():
                if pid == replaced_pid or o.type.name != "Texture2D":
                    continue
                ttt = o.read_typetree()
                sd = ttt.get("m_StreamData", {})
                if sd.get("size", 0) > 0 and old_cab in sd.get("path", ""):
                    sd["path"] = sd["path"].replace(old_cab, new_cab)
                    o.save_typetree(ttt)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = bf.save(packer="lz4")
    out_path.write_bytes(raw)
    print(f"  [HERO HEAD 128x128] {out_path} ({len(raw)//1024} KB, HeroHead084 replaced, 136 other heroes preserved)")


def _make_edras_skill_icon(tex_file: Path, bg_tint: tuple[int, int, int], gold_boost: float = 1.15, rotate: float = 0.0, zoom: float = 1.0) -> Image.Image:
    """Compose a crisp 100x100 Golden Phoenix & Sumi-e Ink skill icon from real AoV Edras VFX artwork."""
    size = 100
    # Dark Sumi-e charcoal-gold radial vignette backdrop
    bg = Image.new("RGBA", (size, size), (*bg_tint, 255))
    bpx = bg.load()
    for y in range(size):
        for x in range(size):
            d = math.hypot((x - 50) / 52.0, (y - 50) / 52.0)
            glow = max(0.0, 1.0 - d) ** 1.6
            bpx[x, y] = (
                min(255, int(bg_tint[0] + 150 * glow)),
                min(255, int(bg_tint[1] + 132 * glow)),
                min(255, int(bg_tint[2] + 68 * glow)),
                255,
            )

    fg = Image.open(tex_file).convert("RGBA")
    if rotate:
        fg = fg.rotate(rotate, resample=Image.Resampling.BICUBIC, expand=True)
    # Remap any non-gold tint (e.g. phoenix blue gem) cleanly into luminous Champagne-Gold
    fpx = fg.load()
    for y in range(fg.height):
        for x in range(fg.width):
            r, g, b, a = fpx[x, y]
            if a <= 8:
                continue
            lum = 0.30 * r + 0.59 * g + 0.11 * b
            if b > r + 15 or (r - g) > 35:
                v = max(r, g, b)
                fpx[x, y] = (min(255, int(v * 1.05)), min(255, int(v * 0.95)), min(255, int(v * 0.60)), a)
            else:
                fpx[x, y] = (
                    min(255, int(r * gold_boost)),
                    min(255, int(g * gold_boost * 0.98)),
                    min(255, int(b * gold_boost * 0.88)),
                    a,
                )

    fg_sz = int(round(size * zoom))
    fg_r = fg.resize((fg_sz, fg_sz), Image.Resampling.LANCZOS)
    ox = (size - fg_sz) // 2
    oy = (size - fg_sz) // 2
    bg.alpha_composite(fg_r, (ox, oy))

    # Crisp subtle Champagne-Gold inner border frame
    draw = ImageDraw.Draw(bg)
    draw.rectangle([1, 1, size - 2, size - 2], outline=(245, 224, 145, 220), width=2)
    return bg


def build_skill_icons(out_path: Path):
    """Patch Ling's 5 skill icons (S8410/S8420/S8425/S8430/S8440) inside real device Atlas_SkillIconAdd17_add.unity3d
    using crisp AAA crops from our Golden Phoenix & Chinese Ink-Wash Edras splash illustrations!
    """
    env = UnityPy.load(str(BACKUP_UI_ORIG / "Atlas_SkillIconAdd17_add.unity3d"))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]

    main_obj = next(o for o in sf.objects.values() if o.type.name == "Texture2D" and o.read_typetree()["m_Name"].endswith("_main"))
    mask_obj = next(o for o in sf.objects.values() if o.type.name == "Texture2D" and o.read_typetree()["m_Name"].endswith("_mask"))
    mb_obj = next(o for o in sf.objects.values() if o.type.name == "MonoBehaviour" and "mSprites" in o.read_typetree())
    sprites = {s["name"]: (s["x"], s["y"], s["width"], s["height"]) for s in mb_obj.read_typetree()["mSprites"]}

    atlas_im = main_obj.read().image.convert("RGBA")
    mask_im = mask_obj.read().image.convert("RGBA")

    wide = Image.open(SRC_SPLASH_WIDE).convert("RGBA")
    ww, wh = wide.size
    card = Image.open(SRC_LOADING_CARD).convert("RGBA")
    cw, ch = card.size

    def _crop_icon(src_im: Image.Image, fx0: float, fy0: float, fx1: float, fy1: float, w: int, h: int, boost_c: float = 1.12) -> Image.Image:
        sw, sh = src_im.size
        crop = src_im.crop((int(sw * fx0), int(sh * fy0), int(sw * fx1), int(sh * fy1)))
        ic = _fit_cover(crop, w, h, 0.5, 0.5).convert("RGB")
        ic = ImageEnhance.Contrast(ic).enhance(boost_c)
        ic = ImageEnhance.Color(ic).enhance(1.12)
        ic = ic.filter(ImageFilter.UnsharpMask(radius=0.8, percent=70, threshold=2)).convert("RGBA")
        # Subtle dark corner vignette + crisp Champagne-Gold inner frame so icons pop cleanly on MLBB HUD
        px = ic.load()
        for yy in range(h):
            for xx in range(w):
                d = math.hypot((xx - w * 0.5) / (w * 0.62), (yy - h * 0.5) / (h * 0.62))
                vig = max(0.58, min(1.0, 1.15 - 0.45 * (d ** 1.8)))
                r, g, b, a = px[xx, yy]
                px[xx, yy] = (int(r * vig), int(g * vig), int(b * vig), 255)
        draw = ImageDraw.Draw(ic)
        draw.rectangle([1, 1, w - 2, h - 2], outline=(245, 224, 145, 235), width=2)
        return ic

    # Curated painterly focal crops for all 5 Ling skills:
    icon_crops = {
        "S8410": (wide, 0.14, 0.04, 0.48, 0.48, 1.15),  # Passive: Golden Phoenix soaring head & wings
        "S8420": (card, 0.04, 0.00, 0.96, 0.42, 1.16),  # Skill 1 (Wall Leap): Outstretched Golden Phoenix Wings
        "S8425": (wide, 0.14, 0.50, 0.56, 0.98, 1.18),  # Skill 2 (Ground Dash): Gleaming Golden Greatsword thrust
        "S8430": (card, 0.10, 0.56, 0.98, 0.98, 1.16),  # Skill 2 (Wall Dive): Blazing Diagonal Golden Sword Cleave
        "S8440": (wide, 0.00, 0.02, 0.58, 0.96, 1.14),  # Ultimate: Golden Phoenix & Misty Sumi-e Ink Mountains
    }
    for sname, (sim, x0, y0, x1, y1, bc) in icon_crops.items():
        if sname not in sprites:
            continue
        x, y, w, h = sprites[sname]
        ic = _crop_icon(sim, x0, y0, x1, y1, w, h, boost_c=bc)
        atlas_im.paste(ic, (x, y))
        mask_im.paste(Image.new("RGBA", (w, h), (255, 255, 255, 255)), (x, y))

    tt_m = main_obj.read_typetree()
    main_obj.save_typetree(build_unity2019_texture_tt(tt_m, tt_m["m_Name"], atlas_im, TextureFormat.ETC2_RGB, color_space=1, aniso=2, generate_mipmaps=False))
    tt_k = mask_obj.read_typetree()
    mask_obj.save_typetree(build_unity2019_texture_tt(tt_k, tt_k["m_Name"], mask_im, TextureFormat.ETC2_RGB, color_space=1, aniso=2, generate_mipmaps=False))

    new_cab = "CAB-" + hashlib.md5(b"ling_edras_skillicon17_android_v3_2b").hexdigest()
    old_cab = next(k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS"))
    bf.files[new_cab] = bf.files.pop(old_cab)
    for rk in [k for k in list(bf.files.keys()) if k.endswith(".resS")]:
        del bf.files[rk]

    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = bf.save(packer="lz4")
    out_path.write_bytes(raw)
    print(f"  [5 SKILL ICONS] {out_path} ({len(raw)//1024} KB, S8410/S8420/S8425/S8430/S8440 painterly splash crops)")


def verify_ui_bundle(path: Path, expect_tp: BuildTarget = BuildTarget.Android):
    env = UnityPy.load(str(path))
    bf = next(iter(env.files.values()))
    sf = [f for f in bf.files.values() if hasattr(f, "objects")][0]
    assert sf.target_platform == expect_tp, f"Wrong target_platform {sf.target_platform} in {path.name}"
    pids = set(sf.objects.keys())
    ab = next(o.read_typetree() for o in sf.objects.values() if o.type.name == "AssetBundle")
    for pp in ab["m_PreloadTable"]:
        if pp["m_FileID"] == 0 and pp["m_PathID"] != 0:
            assert pp["m_PathID"] in pids, f"Dangling preload {pp['m_PathID']} in {path.name}"
    for o in sf.objects.values():
        if o.type.name == "Texture2D":
            tt = o.read_typetree()
            if tt["m_StreamData"]["size"] == 0:
                assert len(tt["image data"]) == tt["m_CompleteImageSize"] > 0, f"Empty image data on {tt['m_Name']} in {path.name}"
            else:
                ress = tt["m_StreamData"]["path"].split("/")[-1]
                assert ress in bf.files, f"Missing .resS {ress} in {path.name}"


def main():
    print("=== Building Official Edras Splash Art, Animated Loading Card & Hero Head (Android v3.3.0) ===")
    p_card = OUT_UI_ANDROID / "Hero841_add.unity3d"
    p_share = OUT_UI_ANDROID / "Atlas_ShareBackground45_add.unity3d"
    p_head = OUT_UI_ANDROID / "Atlas_Hero_Head.unity3d"
    p_skill = OUT_UI_ANDROID / "Atlas_SkillIconAdd17_add.unity3d"

    # Remove custom skill button icons per user request so MLBB keeps original Ling skill buttons!
    if p_skill.exists():
        p_skill.unlink()
        print(f"  [REMOVED] {p_skill} (restoring original Ling skill icons)")

    _patch_animated_hero841(TMPL_HERO841_ANDROID, p_card, is_ios=False)
    build_share_background_splash(p_share)
    build_hero_head_icon(p_head)

    for p in (p_card, p_share, p_head):
        verify_ui_bundle(p, BuildTarget.Android)
    print("\nVERIFIED ALL 3 Edras UI bundles (Official Animated Loading Card + Splash Art + Hero Head; original skill icons preserved, 0 errors).")


if __name__ == "__main__":
    main()
