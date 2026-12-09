"""Automatic MLBB skinNN -> base slot UnityFS AssetBundle retargeter.

Pulled non-base skins (e.g. hero_aurora_skin07_add.unity3d, newfrozen_attack_1_skin07_add.unity3d)
reference their original skinNN target path, prefab name, AssetBundleName, and CAB hash.
Retargeting rewrites:
  1. Target filename -> hero base slot (including companion extlow in-battle model)
  2. AssetBundle m_Name & m_AssetBundleName -> base bundle name
  3. AssetBundle m_Container key & root GameObject m_Name -> base prefab name
  4. Internal CAB-<32hex> & m_StreamData.path -> unique deterministic CAB (avoids Unity CAB collision)
so the skin visibly replaces the hero's default 3D model and skill VFX across all graphics tiers,
while original files are safely backed up by AndroidSkinPatcher for clean Restore.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import posixpath
import re
import shutil
import struct
from pathlib import Path
from typing import Callable

from mlskinpatcher.models import SkinPackManifest
from mlskinpatcher.patcher import load_and_validate_pack, sha256_file

LogFn = Callable[[str, str], None]

CACHE_SCHEMA_VERSION = "v8"
GAMERES_ALT_MAP_FILENAME = "gameres_alt_map.json"
MULONG_TABLE_MAGIC = b"$mulonggame_table_1\x00"

_RES_MAP_CACHE: dict[tuple[str, int, int], tuple[dict[str, str], str]] = {}

# Global shared non-hero base targets excluded from per-hero GameResAlternative swaps
# so batch-installing multiple heroes never collides on shared recall/tower/minion effects.
GLOBAL_SHARED_BASE_PREFIXES: tuple[str, ...] = (
    "jianglin_",
    "yingxiong_",
    "renwu_",
    "ta_",
    "tower_",
    "bluetower_",
    "redtower_",
    "blue_",
    "red_",
    "mon_",
    "newfallenrider_",
    "recall_effect_",
    "landing_effect_",
    "birth_effect_",
    "uieff_",
    "ml_",
    "2026next_",
    "show_",
    "sfx_",
    "vo_",
    "play_",
    "stop_",
    "hero_pumpkin",
)

SKIN_SLOT_RE = re.compile(r"^skin(\d+)$", re.IGNORECASE)
SKIN_SUBDIR_RE = re.compile(r"/(?:skin\d+|skinonly_\d+)/", re.IGNORECASE)
HERO_IDUN_FORM3_RE = re.compile(
    r"^(hero_idun)_skin\d+_3_add(\.unity3d)$",
    re.IGNORECASE,
)
HERO_EXTLOW_ADD_SKIN_RE = re.compile(
    r"^(hero_[A-Za-z0-9_]+?_extlow_add)_skin\d+_add(\.unity3d)$",
    re.IGNORECASE,
)
HERO_SKIN_MAIN_RE = re.compile(
    r"^(hero_[A-Za-z0-9_]+?)_skin\d+_add(\.unity3d)$",
    re.IGNORECASE,
)
HERO_SKIN_VARIANT_RE = re.compile(
    r"^(hero_[A-Za-z0-9_]+?)_skin\d+_(high|shadow_high|extlow)_add(\.unity3d)$",
    re.IGNORECASE,
)
SPECIAL_TRANSFORM_HERO_RE = re.compile(
    r"^(hero_[A-Za-z0-9]+?)_(special|nvshen|car)_skin\d+(?:_(extlow))?_add(\.unity3d)$",
    re.IGNORECASE,
)
VFX_EXTLOW_SKIN_RE = re.compile(
    r"^([A-Za-z0-9_]+?)_skin\d+_extlow_add(\.unity3d)$",
    re.IGNORECASE,
)
VFX_FORM2_SKIN_RE = re.compile(
    r"^([A-Za-z0-9_]+?)_skin\d+_(01|02)_add(\.unity3d)$",
    re.IGNORECASE,
)
VFX_SKIN_RE = re.compile(
    r"^([A-Za-z0-9_]+?)_skin\d+(?:_add)?(\.unity3d)$",
    re.IGNORECASE,
)
UI_PORTRAIT_SKIN_RE = re.compile(
    r"^Hero(?:10*(\d{2,3})(\d{2})|0*(\d{1,3})(\d))_add(\.unity3d)$",
    re.IGNORECASE,
)

# Revamped/variant secondary & transform hero model prefixes -> exact base hero model prefix
# (verified against extracted_heroes/*_base/ and Art/android/Unity5Resource.ini)
HERO_PREFIX_ALIASES: dict[str, str] = {
    "hero_dragonnext": "hero_Dragon",
    "hero_superdragonnext": "hero_SuperDragon",
    "hero_evilgirlnext": "hero_evilgirl",
    "hero_birdnext": "hero_bird",
    "hero_dabirdnext": "hero_dabird",
    "hero_leomordhoresnext_effmod5": "hero_leomordhores_Effmod5",
    "hero_munaiyiballnext": "hero_munaiyiball",
    "hero_nextxiaorenounext": "hero_nextxiaorenou",
    "hero_xiaorenou": "hero_nextxiaorenou",
    "hero_nextclaude_monkey": "hero_claude_monkey",
    "hero_claudenext_monkey": "hero_claude_monkey",
    "hero_nextzhask_dapaotai": "hero_zhask_dapaotai",
    "hero_zhasknext_dapaotai": "hero_zhask_dapaotai",
    "hero_nextzhask_xiaopaotai": "hero_zhask_xiaopaotai",
    "hero_zhasknext_xiaopaotai": "hero_zhask_xiaopaotai",
    "hero_nextguinevere_afterimage": "hero_Guinevere_afterimage",
    "hero_nextbadninjakuijia_next": "hero_nextbadninja_kuijia_next",
    "hero_nextwar2shikongjianhao_afterimage": "hero_war2shikongjianhao_afterimage",
    "hero_war2shikongjianhaonext_afterimage": "hero_war2shikongjianhao_afterimage",
    "hero_kagura_afterimage_2": "hero_kagura_afterimage",
}

# Form-2 secondary models promoted into the base secondary slot when --form special is active
SPECIAL_FORM2_SECONDARY_ALIASES: dict[str, str] = {
    "hero_obsidia_weapon02": "hero_Obsidia_weapon01",
    "hero_claude_monkey_1": "hero_claude_monkey",
    "hero_kagura_afterimage_2": "hero_kagura_afterimage",
    "hero_hulu_1": "hero_hulu",
}

# Secondary hero_* 3D entities whose base filename has NO "_skin" suffix (e.g. hero_longmao2.unity3d)
NO_SKIN_BASE_HERO_PREFIXES: frozenset[str] = frozenset(
    {
        "hero_idun_skin_2",
        "hero_idun_skin_3",
        "hero_claude_monkey",
        "hero_claude_monkey_1",
        "hero_digger_egg",
        "hero_digger_clock",
        "hero_longmao2",
        "hero_longmao3",
        "hero_zhask_dapaotai",
        "hero_zhask_xiaopaotai",
        "hero_gloo_monster",
        "hero_gloo_monster1",
        "hero_gloo_monster2",
        "hero_gloo_monster3",
        "hero_gloo_possess",
        "hero_nextkyanzittha_guarder",
        "hero_nextsuperninja_next",
        "hero_nextbadninja_kuijia_next",
        "hero_nextbadninjakuijia_next",
        "hero_asura_afterimage",
        "hero_clemar_zhaoxiangji",
        "hero_beilanita_attack4",
        "hero_selena_skill02_eye",
        "hero_novaria_bianshen_skin_extlow",
        "hero_warrior_special",
        "hero_alucard_special",
        "hero_alucard_specia",
        "hero_argus_specia",
        "hero_fanny_special",
        "hero_kagura_special",
        "hero_claude_special",
        "hero_lukas_special",
        "hero_obsidia_special",
        "hero_obsidia_weapon_special",
        "hero_mike_special",
        "hero_sniper_special",
        "hero_shikongjianhao_special",
        "hero_gongjianshou_nvshen",
        "hero_lanbote_specia",
        "hero_rider_special",
        "hero_gusion_special",
    }
)

# Secondary hero_* entities whose extlow base is <prefix>_extlow_add.unity3d (without "_skin_")
NO_SKIN_EXTLOW_HERO_PREFIXES: frozenset[str] = frozenset(
    {
        "hero_idun_skin_2",
        "hero_idun_skin_3",
        "hero_claude_monkey",
        "hero_digger_egg",
        "hero_digger_clock",
        "hero_gloo_monster",
        "hero_gloo_monster1",
        "hero_gloo_monster2",
        "hero_gloo_monster3",
        "hero_gloo_possess",
        "hero_nextkyanzittha_guarder",
        "hero_nextsuperninja_next",
    }
)

# Single-clip ult-only props that should NOT replace the hero's main playable body in --form special
NON_PLAYABLE_SPECIAL_PREFIXES: frozenset[str] = frozenset(
    {
        "hero_fireman_car",
        "hero_monixia_weapon_special",
    }
)

# Starter heroes whose base loading portrait is Hero<hid>1.unity3d (no _add) + AstcInPack mirror
INPACK_PORTRAIT_HERO_IDS: frozenset[int] = frozenset(
    {1, 2, 3, 7, 16, 18, 35, 36, 38, 60, 85}
)

# Revamped skin-specific VFX prefixes -> base VFX prefix when swapping onto default slot
# (Only prefixes whose base files on device do NOT carry the extra "next" layer)
NEXT_VFX_PREFIX_MAP: tuple[tuple[str, str], ...] = (
    ("nextnewfrozen_", "newfrozen_"),
    ("nextnextwar2gongjianshou_", "war2gongjianshou_"),
    ("nextwar2gongjianshou_", "war2gongjianshou_"),
    ("nextnextwar2eudora_", "nextwar2eudora_"),
    ("nextwar2shikongjianhao_", "war2shikongjianhao_"),
    ("nextwar2alucard_", "war2alucard_"),
    ("next_war2alucard_", "war2alucard_"),
    ("nextwar2shooter_", "war2shooter_"),
    ("nextwar2zhaoyun_", "war2zhaoyun_"),
    ("nextnextalice_", "nextalice_"),
    ("nextnextkagura_", "nextkagura_"),
    ("nextnextlancelot_", "nextlancelot_"),
    ("nextnextninja_", "nextninja_"),
    ("nextnextwarrior_", "nextwarrior_"),
    ("nextnext_sniper_", "next_sniper_"),
    ("nextnext_moskov_", "next_moskov_"),
    ("nextnext_gusion_", "next_gusion_"),
    ("nextnext_leomord_", "next_leomord_"),
    ("nextnext_newlee_", "next_newlee_"),
    ("nextnext_xiongmao_", "next_xiongmao_"),
    ("nextnext_qiuyuan_", "next_qiuyuan_"),
    ("nextnext_46_", "next_46_"),
    ("nextnext_mt_", "next_mt_"),
    ("nextnext_minotaur_", "next_minotaur_"),
    ("nextblackdragon_", "BlackDragon_"),
    ("nextxinghun_", "xinghun_"),
    ("nexttank_", "tank_"),
    ("next_moshushi_", "moshushi_"),
    ("qiuyuan_", "next_qiuyuan_"),
    ("nextzeo_", "zeo_"),
    ("nextfanny_", "fanny_"),
    ("nexthlida_", "hlida_"),
    ("nextguinevere_", "guinevere_"),
    ("nextzhask_", "zhask_"),
    ("nextangela_", "angela_"),
    ("nextrenou_", "renou_"),
    ("nextangel_", "angel_"),
    ("nextbane_", "bane_"),
    ("nextclint_", "clint_"),
    ("nextfireman_", "fireman_"),
    ("nextsuperdragon_", "superdragon_"),
    ("nextnana_", "nana_"),
    ("nextselena_", "selena_"),
    ("nextwerewolf_", "werewolf_"),
    ("nextjohnson_", "johnson_"),
    ("nextfasha_", "fasha_"),
    ("nextclaude_", "claude_"),
    ("nextmunaiyi_", "munaiyi_"),
    ("nextaamon_", "aamon_"),
    ("nextesmeralda_", "esmeralda_"),
    ("nextbalancemagic_", "balancemagic_"),
    ("nextkongfu_", "kongfu_"),
    ("nextasura_", "asura_"),
    ("nextpofa_", "8_pofa_"),
    ("next8_", "8_"),
    ("next41_", "41_"),
    ("next43_", "43_"),
    ("next45_", "45_"),
    ("next54_", "54_"),
    ("next72_", "72_"),
    ("nextmage_", "mage_"),
    ("nextfeilun_", "feilun_"),
    ("nextjubi_", "jubi_"),
    ("nextbaozhafashi_", "baozhafashi_"),
    ("nextmadierda_", "madierda_"),
    ("nextwalundina_", "walundina_"),
    ("nextxuanwu_", "xuanwu_"),
    ("nextnewfiremagic_", "newfiremagic_"),
    ("nextargus_", "argus_"),
    ("nextchange_", "change_"),
    ("nexthylos_", "hylos_"),
    ("nextfranco_", "franco_"),
    ("nextgouzi_", "gouzi_"),
    ("nextgregory_", "gregory_"),
    ("nextkuangzhanshi_", "kuangzhanshi_"),
    ("nextnextninjagirl_", "nextninjagirl_"),
)


def _art_shard_for_filename(filename: str) -> str:
    low = filename.lower()
    if low.startswith("zzp1_"):
        ch = low[5:6]
        return f"zzp1_{ch}" if "a" <= ch <= "z" else "zzp1_111"
    if low.startswith("zzp2_"):
        ch = low[5:6]
        return f"zzp2_{ch}" if "a" <= ch <= "z" else "zzp2_111"
    ch = low[:1]
    return ch if "a" <= ch <= "z" else "111"


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        val |= (b & 0x7F) << shift
        if not (b & 0x80):
            return val, pos
        shift += 7


def _parse_mulong_gameres_alt_table(raw: bytes) -> list[tuple[str, int, str]]:
    """Parse one `$mulonggame_table_1` TextAsset from GameResAlternative.unity3d."""
    if not raw.startswith(MULONG_TABLE_MAGIC) or len(raw) < 29:
        return []
    pos = len(MULONG_TABLE_MAGIC) + 1  # skip format flag byte (0x30)
    rows, cols = struct.unpack_from("<II", raw, pos)
    pos += 8
    if cols != 3:
        return []
    out: list[tuple[str, int, str]] = []
    n = len(raw)
    for _ in range(rows):
        if pos >= n:
            break
        l1, pos = _read_varint(raw, pos)
        if pos + l1 + 4 > n:
            break
        base_name = raw[pos : pos + l1].decode("utf-8", errors="replace")
        pos += l1
        skin_id = struct.unpack_from("<I", raw, pos)[0]
        pos += 4
        l2, pos = _read_varint(raw, pos)
        if pos + l2 > n:
            break
        skin_name = raw[pos : pos + l2].decode("utf-8", errors="replace")
        pos += l2
        out.append((base_name, skin_id, skin_name))
    return out


def extract_gameres_alt_map(
    bundle_path: Path,
    out_json: Path | None = None,
) -> dict[str, str]:
    """Extract official MLBB skin_stem -> base_stem lookup table from GameResAlternative.unity3d.

    Filters out audio events, UI atlases, painted skin _Colour overrides, and global shared
    map/recall/minion targets so per-hero retargeting and batch patching stay collision-free.
    """
    import UnityPy  # type: ignore[import-untyped]

    env = UnityPy.load(str(bundle_path))
    mapping: dict[str, str] = {}

    for obj in env.objects:
        if obj.type.name != "TextAsset":
            continue
        ta = obj.read()
        raw = (
            ta.m_Script.encode("utf-8", "surrogateescape")
            if isinstance(ta.m_Script, str)
            else bytes(ta.m_Script)
        )
        for base_name, _skin_id, skin_name in _parse_mulong_gameres_alt_table(raw):
            if not base_name or not skin_name or base_name.lower() == skin_name.lower():
                continue
            if "/" in base_name or "/" in skin_name:
                continue
            skin_low = skin_name.lower()
            base_low = base_name.lower()
            if skin_low.startswith(("play_", "stop_", "sfx_", "vo_", "show_", "atlas_", "herohead")):
                continue
            if re.match(r"^hero\d+", skin_low):
                continue
            if any(k in skin_low for k in ("_colour", "_color", "colour0", "color0")):
                continue
            if any(base_low.startswith(pref) for pref in GLOBAL_SHARED_BASE_PREFIXES):
                continue
            # Prefer non-empty hero-specific mapping; first official entry wins
            if skin_low not in mapping:
                mapping[skin_low] = base_name

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "source_bundle": bundle_path.name,
            "entry_count": len(mapping),
            "mappings": dict(sorted(mapping.items())),
        }
        out_json.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return mapping


def load_gameres_alt_map(map_path: Path) -> dict[str, str]:
    """Load cached official GameResAlternative lookup map if present."""
    mapping, _ = _load_cached_gameres_alt_map(map_path)
    return mapping


def _load_cached_gameres_alt_map(map_path: Path) -> tuple[dict[str, str], str]:
    """Load official GameResAlternative map and its 12-char SHA-256 fingerprint, cached in-process."""
    if not map_path.is_file():
        return {}, "nomap"
    try:
        st = map_path.stat()
        key = (str(map_path.resolve()), st.st_mtime_ns, st.st_size)
        cached = _RES_MAP_CACHE.get(key)
        if cached is not None:
            return cached
        raw_bytes = map_path.read_bytes()
        map_fp = hashlib.sha256(raw_bytes).hexdigest()[:12]
        raw = json.loads(raw_bytes.decode("utf-8"))
        m = raw.get("mappings", {})
        if isinstance(m, dict):
            mapping = {str(k).lower(): str(v) for k, v in m.items() if k and v}
            _RES_MAP_CACHE[key] = (mapping, map_fp)
            return mapping, map_fp
    except Exception:
        pass
    return {}, "nomap"


def _lookup_gameres_alt(
    old_stem: str,
    res_map: dict[str, str] | None,
) -> str | None:
    """Resolve official MLBB base stem for a skinNN bundle stem (including zzp1_/zzp2_ tiers)."""
    if not res_map:
        return None
    low = old_stem.lower()
    if low in res_map:
        return res_map[low]
    if low.startswith(("zzp1_", "zzp2_")):
        tier = old_stem[:5]
        body_low = low[5:]
        if body_low in res_map:
            return f"{tier}{res_map[body_low]}"
    return None


def _normalize_next_vfx_stem(stem: str) -> str:
    """Normalize revamped next* VFX prefix (and _revamp suffix) to its base VFX prefix where known."""
    tier_prefix = ""
    body = stem
    low = stem.lower()
    if low.startswith("zzp1_"):
        tier_prefix = stem[:5]
        body = stem[5:]
    elif low.startswith("zzp2_"):
        tier_prefix = stem[:5]
        body = stem[5:]

    if body.lower().endswith("_revamp"):
        body = body[:-7]

    body_low = body.lower()
    for src_pref, dst_pref in NEXT_VFX_PREFIX_MAP:
        if body_low.startswith(src_pref):
            return tier_prefix + dst_pref + body[len(src_pref) :]
    return tier_prefix + body


def compute_portrait_candidates(hero_id: int, skin: str) -> tuple[list[str], list[str], str | None]:
    """Return (skin_source_candidates, base_target_candidates, astc_mirror_target) for loading portraits.

    MLBB loading screen portrait naming (verified against LoadResModule_high.unity3d):
      - Base (slot 1): UI/android/Hero{hid:02d}1_add.unity3d, or for the 11 starter heroes:
        UI/android/Hero{hid:02d}1.unity3d + AstcInPack/UI/android/Hero{hid:02d}1.unity3d
      - skin01..skin08 (slot 2..9): UI/android/Hero{hid:02d}{slot}_add.unity3d
      - skin09+ (slot 10+): UI/android/Hero1{hid:03d}{slot}_add.unity3d (fallback Hero{hid:02d}{slot}_add.unity3d)
    """
    m = SKIN_SLOT_RE.match(skin.strip())
    if not m or hero_id <= 0:
        return [], [], None
    skin_num = int(m.group(1))
    if skin_num <= 0:
        return [], [], None
    slot = skin_num + 1
    hid_str = f"{hero_id:02d}"

    sources: list[str] = []
    if slot <= 9:
        sources.append(f"UI/android/Hero{hid_str}{slot}_add.unity3d")
    else:
        sources.append(f"UI/android/Hero1{hero_id:03d}{slot}_add.unity3d")
        sources.append(f"UI/android/Hero{hid_str}{slot}_add.unity3d")
        if hero_id < 100:
            sources.append(f"UI/android/Hero1{hid_str}{slot}_add.unity3d")

    if hero_id in INPACK_PORTRAIT_HERO_IDS:
        base_targets = [
            f"UI/android/Hero{hid_str}1.unity3d",
            f"UI/android/Hero{hid_str}1_add.unity3d",
        ]
        astc_mirror = f"AstcInPack/UI/android/Hero{hid_str}1.unity3d"
    else:
        base_targets = [
            f"UI/android/Hero{hid_str}1_add.unity3d",
            f"UI/android/Hero{hid_str}1.unity3d",
        ]
        astc_mirror = f"AstcInPack/UI/android/Hero{hid_str}1.unity3d"

    return sources, base_targets, astc_mirror


def _normalize_hero_prefix(base_pref: str, *, form: str = "normal") -> str:
    """Normalize revamped/secondary hero_* model prefix to its exact base-slot prefix."""
    low = base_pref.lower()
    if form == "special" and low in SPECIAL_FORM2_SECONDARY_ALIASES:
        return SPECIAL_FORM2_SECONDARY_ALIASES[low]
    return HERO_PREFIX_ALIASES.get(low, base_pref)


def is_playable_special_transform_target(target_rel: str) -> bool:
    """Return True if target_rel is a full playable skin-exclusive transform model."""
    if not target_rel.startswith("Art/android/h/") or not target_rel.lower().endswith(".unity3d"):
        return False
    fname = posixpath.basename(target_rel)
    if "_colour" in fname.lower() or "_color" in fname.lower():
        return False
    m = SPECIAL_TRANSFORM_HERO_RE.match(fname)
    if not m:
        return False
    prefix_full = f"{m.group(1)}_{m.group(2)}".lower()
    return prefix_full not in NON_PLAYABLE_SPECIAL_PREFIXES


def detect_special_transform_models(manifest: SkinPackManifest) -> list[str]:
    """Return filenames of skin-exclusive transform models present in a skin pack.

    These are alternate 3D models (e.g. hero_warrior_special_skin08_add.unity3d,
    hero_gongjianshou_nvshen_skin14_add.unity3d, hero_mike_car_skin07_add.unity3d)
    that MLBB triggers on skill/ult only for the corresponding expensive skin via
    Document/android/ skin configs (base skins do not trigger them automatically).
    """
    found: list[str] = []
    for asset in manifest.assets:
        if not asset.target.startswith("Art/android/h/") or not asset.target.lower().endswith(".unity3d"):
            continue
        fname = posixpath.basename(asset.target)
        low = fname.lower()
        if "_extlow" in low or "_high" in low or "_shadow" in low or "_colour" in low or "_color" in low:
            continue
        if SPECIAL_TRANSFORM_HERO_RE.match(fname):
            found.append(fname)
    return found


def compute_base_target(
    target_rel: str,
    *,
    form: str = "normal",
    res_map: dict[str, str] | None = None,
) -> tuple[str, str, str] | None:
    """Map a skinNN relative target path to its base-slot target path.

    Returns (new_target_rel, old_stem, new_stem) if retargetable, else None.
    When res_map (parsed from MLBB's official GameResAlternative.unity3d) is provided,
    official mappings take precedence for exact 1:1 accuracy across all 1,250+ skins.
    When form="special", skin-exclusive playable transform models (e.g.
    hero_warrior_special_skin08_add, hero_gongjianshou_nvshen_skin14_add),
    Form-2 secondary models, and Form-2 VFX (_skinNN_01_add / _skinNN_02_add)
    are promoted directly into the hero's primary base slot.
    """
    if target_rel.startswith("UI/android/") and target_rel.lower().endswith(".unity3d"):
        fname = posixpath.basename(target_rel)
        if "_colour" in fname.lower() or "_color" in fname.lower():
            return None
        m_ui = UI_PORTRAIT_SKIN_RE.match(fname)
        if m_ui:
            if m_ui.group(1) is not None:
                hid = int(m_ui.group(1))
                slot = int(m_ui.group(2))
            else:
                hid = int(m_ui.group(3))
                slot = int(m_ui.group(4))
            if slot > 1:
                hid_str = f"{hid:02d}"
                old_stem = fname[:-8]
                new_stem = f"Hero{hid_str}1" if hid in INPACK_PORTRAIT_HERO_IDS else f"Hero{hid_str}1_add"
                return f"UI/android/{new_stem}.unity3d", old_stem, new_stem
        return None

    if not target_rel.startswith("Art/android/") or not target_rel.lower().endswith(".unity3d"):
        return None

    parent = posixpath.dirname(target_rel)
    fname = posixpath.basename(target_rel)
    old_stem = fname[:-8]  # strip .unity3d

    if "_colour" in fname.lower() or "_color" in fname.lower():
        return None

    # Edith (Idun) transformed ult model: hero_Idun_skinNN_3_add.unity3d -> hero_Idun_skin_3.unity3d
    m_idun3 = HERO_IDUN_FORM3_RE.match(fname)
    if m_idun3:
        new_fname = f"{m_idun3.group(1)}_skin_3{m_idun3.group(2)}"
        return posixpath.join(parent, new_fname), old_stem, new_fname[:-8]

    # When --form special is active, promote playable skin-exclusive transform models to primary hero slot
    if form == "special" and is_playable_special_transform_target(target_rel):
        m_sp = SPECIAL_TRANSFORM_HERO_RE.match(fname)
        if m_sp:
            hero_base_pref = m_sp.group(1)
            extlow_tag = m_sp.group(3)
            ext = m_sp.group(4)
            if extlow_tag:
                new_fname = f"{hero_base_pref}_skin_extlow_add{ext}"
            else:
                new_fname = f"{hero_base_pref}_skin{ext}"
            return posixpath.join(parent, new_fname), old_stem, new_fname[:-8]

    # Official MLBB GameResAlternative lookup (skipped for Form-2 overrides when --form special is active)
    use_official_lookup = True
    if form == "special":
        m_main_chk = HERO_SKIN_MAIN_RE.match(fname)
        if m_main_chk and m_main_chk.group(1).lower() in SPECIAL_FORM2_SECONDARY_ALIASES:
            use_official_lookup = False
        elif not fname.lower().startswith("hero_") and VFX_FORM2_SKIN_RE.match(fname):
            use_official_lookup = False

    if use_official_lookup:
        official_stem = _lookup_gameres_alt(old_stem, res_map)
        if official_stem is not None and official_stem.lower() != old_stem.lower():
            new_fname = f"{official_stem}.unity3d"
            if official_stem.lower().startswith("hero_"):
                return f"Art/android/h/{new_fname}", old_stem, official_stem
            new_shard = _art_shard_for_filename(new_fname)
            return f"Art/android/{new_shard}/{new_fname}", old_stem, official_stem

    m_ext_add = HERO_EXTLOW_ADD_SKIN_RE.match(fname)
    if m_ext_add:
        new_fname = f"{m_ext_add.group(1)}{m_ext_add.group(2)}"
        return posixpath.join(parent, new_fname), old_stem, new_fname[:-8]

    m_var = HERO_SKIN_VARIANT_RE.match(fname)
    if m_var:
        base_pref = _normalize_hero_prefix(m_var.group(1), form=form)
        variant = m_var.group(2)
        if base_pref.lower().endswith("_skin"):
            new_fname = f"{base_pref}_{variant}_add{m_var.group(3)}"
        elif variant.lower() == "extlow" and base_pref.lower() in NO_SKIN_EXTLOW_HERO_PREFIXES:
            new_fname = f"{base_pref}_extlow_add{m_var.group(3)}"
        else:
            new_fname = f"{base_pref}_skin_{variant}_add{m_var.group(3)}"
        return posixpath.join(parent, new_fname), old_stem, new_fname[:-8]

    m_main = HERO_SKIN_MAIN_RE.match(fname)
    if m_main:
        base_pref = _normalize_hero_prefix(m_main.group(1), form=form)
        if base_pref.lower().endswith("_skin") or base_pref.lower() in NO_SKIN_BASE_HERO_PREFIXES:
            new_fname = f"{base_pref}{m_main.group(2)}"
        else:
            new_fname = f"{base_pref}_skin{m_main.group(2)}"
        return posixpath.join(parent, new_fname), old_stem, new_fname[:-8]

    if not fname.lower().startswith("hero_"):
        m_vfx_ext = VFX_EXTLOW_SKIN_RE.match(fname)
        if m_vfx_ext:
            raw_new_stem = f"{_normalize_next_vfx_stem(m_vfx_ext.group(1))}_extlow_add"
            new_fname = f"{raw_new_stem}{m_vfx_ext.group(2)}"
            new_shard = _art_shard_for_filename(new_fname)
            return f"Art/android/{new_shard}/{new_fname}", old_stem, raw_new_stem

        if form == "special":
            m_vfx_f2 = VFX_FORM2_SKIN_RE.match(fname)
            if m_vfx_f2:
                raw_new_stem = _normalize_next_vfx_stem(m_vfx_f2.group(1))
                new_fname = f"{raw_new_stem}{m_vfx_f2.group(3)}"
                new_shard = _art_shard_for_filename(new_fname)
                return f"Art/android/{new_shard}/{new_fname}", old_stem, raw_new_stem

        m_vfx = VFX_SKIN_RE.match(fname)
        if m_vfx:
            raw_new_stem = _normalize_next_vfx_stem(m_vfx.group(1))
            new_fname = f"{raw_new_stem}{m_vfx.group(2)}"
            new_shard = _art_shard_for_filename(new_fname)
            return f"Art/android/{new_shard}/{new_fname}", old_stem, raw_new_stem

    return None


def compute_companion_extlow_target(target_rel: str, *, form: str = "normal") -> tuple[str, str, str] | None:
    """For hero_<name>_skin<NN>_add.unity3d (and Edith skinNN_3), also compute its extlow in-battle target."""
    if not target_rel.startswith("Art/android/h/") or not target_rel.lower().endswith(".unity3d"):
        return None
    fname = posixpath.basename(target_rel)
    if "_colour" in fname.lower() or "_color" in fname.lower():
        return None
    old_stem = fname[:-8]

    m_idun3 = HERO_IDUN_FORM3_RE.match(fname)
    if m_idun3:
        new_stem = f"{m_idun3.group(1)}_skin_3_extlow_add"
        new_fname = f"{new_stem}{m_idun3.group(2)}"
        return f"Art/android/h/{new_fname}", old_stem, new_stem

    if form == "special" and is_playable_special_transform_target(target_rel):
        m_sp = SPECIAL_TRANSFORM_HERO_RE.match(fname)
        if m_sp and not m_sp.group(3):
            new_stem = f"{m_sp.group(1)}_skin_extlow_add"
            new_fname = f"{new_stem}{m_sp.group(4)}"
            return f"Art/android/h/{new_fname}", old_stem, new_stem

    m_main = HERO_SKIN_MAIN_RE.match(fname)
    if not m_main:
        return None
    base_pref = _normalize_hero_prefix(m_main.group(1), form=form)
    if base_pref.lower().endswith("_skin") or base_pref.lower() in NO_SKIN_EXTLOW_HERO_PREFIXES:
        new_stem = f"{base_pref}_extlow_add"
    else:
        new_stem = f"{base_pref}_skin_extlow_add"
    new_fname = f"{new_stem}{m_main.group(2)}"
    return f"Art/android/h/{new_fname}", old_stem, new_stem


def needs_base_retarget(manifest: SkinPackManifest) -> bool:
    """Return True if this pack represents a raw pulled skinNN pack targeting skinNN files."""
    if not SKIN_SLOT_RE.match(manifest.skin.strip()):
        return False
    return any(compute_base_target(a.target) is not None for a in manifest.assets)


def _rewrite_monobehaviour_vfx_strings(
    raw: bytes,
    old_stem: str,
    new_stem: str,
) -> tuple[bytes, bool]:
    """Rewrite 4-byte-aligned Unity length-prefixed effect strings in ParticleSysMgr/Expand MonoBehaviour.

    MLBB battle VFX and secondary transform prefabs carry EffComponent.ParticleSysMgr or
    EffComponent.ParticleSysMgrExpand MonoBehaviours referencing tier/quality variants:
      - <old_stem>, <old_stem>_exthigh, <old_stem>_extlow
      - zzp{1,2,3}_<old_stem>, zzp{1,2,3}_<old_stem>_exthigh, zzp{1,2,3}_<old_stem>_extlow
    Leaving the old skinNN_add strings prevents MLBB's EffectManager/ParticleSysMgr from
    binding or spawning the retargeted skill VFX in-game (especially on newer Collector/Collab/Legend skins).
    """
    if not raw or len(raw) < 32:
        return raw, False
    needle = old_stem.lower().encode("ascii", errors="ignore")
    if not needle or needle not in raw.lower():
        return raw, False
    replacements: dict[str, bytes] = {
        old_stem.lower(): new_stem.encode("utf-8"),
        f"{old_stem}_exthigh".lower(): f"{new_stem}_exthigh".encode("utf-8"),
        f"{old_stem}_extlow".lower(): f"{new_stem}_extlow".encode("utf-8"),
    }
    for tier in ("zzp1_", "zzp2_", "zzp3_"):
        replacements[f"{tier}{old_stem}".lower()] = f"{tier}{new_stem}".encode("utf-8")
        replacements[f"{tier}{old_stem}_exthigh".lower()] = f"{tier}{new_stem}_exthigh".encode("utf-8")
        replacements[f"{tier}{old_stem}_extlow".lower()] = f"{tier}{new_stem}_extlow".encode("utf-8")

    out = bytearray()
    changed = False
    i = 0
    n = len(raw)
    while i + 4 <= n:
        slen = struct.unpack_from("<i", raw, i)[0]
        if 3 <= slen <= 256 and i + 4 + slen <= n:
            pad = (4 - (slen % 4)) % 4
            end = i + 4 + slen + pad
            if end <= n and all(b == 0 for b in raw[i + 4 + slen : end]):
                chunk = raw[i + 4 : i + 4 + slen]
                if all(32 <= b < 127 for b in chunk):
                    rep = replacements.get(chunk.decode("ascii").lower())
                    if rep is not None and rep != chunk:
                        rep_pad = (4 - (len(rep) % 4)) % 4
                        out.extend(struct.pack("<i", len(rep)))
                        out.extend(rep)
                        out.extend(b"\x00" * rep_pad)
                        i = end
                        changed = True
                        continue
        out.extend(raw[i : i + 4])
        i += 4
    if i < n:
        out.extend(raw[i:])
    return bytes(out), changed


def _rewrite_bundle_prefab_names(
    src_bundle: Path,
    dst_bundle: Path,
    old_stem: str,
    new_stem: str,
    target_rel: str,
) -> bool:
    """Rewrite AssetBundle names, container prefab, root+Animator GO names, and unique CAB hash."""
    try:
        import UnityPy  # type: ignore[import-untyped]
    except Exception:
        dst_bundle.parent.mkdir(parents=True, exist_ok=True)
        dst_bundle.write_bytes(src_bundle.read_bytes())
        return False

    try:
        env = UnityPy.load(str(src_bundle))
    except Exception:
        dst_bundle.parent.mkdir(parents=True, exist_ok=True)
        dst_bundle.write_bytes(src_bundle.read_bytes())
        return False

    bundle_files = getattr(getattr(env, "file", None), "files", None)
    if not isinstance(bundle_files, dict):
        dst_bundle.parent.mkdir(parents=True, exist_ok=True)
        dst_bundle.write_bytes(src_bundle.read_bytes())
        return False

    old_low = old_stem.lower()
    new_low = new_stem.lower()
    is_ui_bundle = target_rel.startswith(("UI/android/", "AstcInPack/UI/android/"))
    is_vfx_bundle = target_rel.startswith("Art/android/") and not new_low.startswith("hero_")

    # Locate primary CAB identifier inside the UnityFS bundle
    old_cab: str | None = None
    for k in bundle_files.keys():
        if k.startswith("CAB-") and not k.endswith(".resS"):
            old_cab = k
            break

    new_cab = (
        "CAB-" + hashlib.md5(f"{target_rel}:{new_stem}:{CACHE_SCHEMA_VERSION}".encode("utf-8")).hexdigest()
        if old_cab is not None
        else None
    )

    changed = False
    container_root_pids: set[int] = set()
    transforms_by_pid: dict[int, tuple[int, int]] = {}
    animator_go_pids: set[int] = set()

    for obj in env.objects:
        tname = obj.type.name
        if tname == "AssetBundle":
            ab = obj.read()
            if is_ui_bundle:
                if new_low.endswith("_add"):
                    new_bundle_name = f"assets/res_version/android/ui/android/{new_low}.unity3d"
                else:
                    new_bundle_name = f"assets/streamingassets/ui/android/{new_low}.unity3d"
            else:
                new_bundle_name = f"assets/res_version/android/art/android/{new_low}.unity3d"

            if hasattr(ab, "m_Name") and ab.m_Name != new_bundle_name:
                ab.m_Name = new_bundle_name
                changed = True
            if hasattr(ab, "m_AssetBundleName") and ab.m_AssetBundleName != new_bundle_name:
                ab.m_AssetBundleName = new_bundle_name
                changed = True

            new_container = []
            container_changed = False
            for key, val in getattr(ab, "m_Container", []):
                key_str = str(key)
                if is_ui_bundle and key_str.lower().endswith(".prefab"):
                    new_key = posixpath.join(posixpath.dirname(key_str), f"{new_low}.prefab")
                elif old_low in key_str.lower():
                    new_key = re.sub(re.escape(old_low), new_low, key_str, flags=re.IGNORECASE)
                else:
                    # Fallback: replace prefab basename if directory/alias differs
                    new_key = (
                        posixpath.join(posixpath.dirname(key_str), f"{new_low}.prefab")
                        if key_str.lower().endswith(".prefab")
                        else key_str
                    )
                if (is_vfx_bundle or "/effect/" in new_key.lower()) and "/skin" in new_key.lower():
                    new_key = SKIN_SUBDIR_RE.sub("/", new_key)
                if new_key != key_str:
                    container_changed = True
                    changed = True
                new_container.append((new_key, val))
                try:
                    if val.asset and val.asset.path_id:
                        container_root_pids.add(int(val.asset.path_id))
                except Exception:
                    pass
            if container_changed or changed:
                ab.m_Container = new_container
                ab.save()
        elif tname == "Transform":
            try:
                tr = obj.read()
                go_pid = int(tr.m_GameObject.path_id) if getattr(tr, "m_GameObject", None) else 0
                father_pid = int(tr.m_Father.path_id) if getattr(tr, "m_Father", None) else 0
                if go_pid:
                    transforms_by_pid[int(obj.path_id)] = (go_pid, father_pid)
            except Exception:
                pass
        elif tname == "Animator":
            try:
                an = obj.read()
                if getattr(an, "m_GameObject", None) and an.m_GameObject.path_id:
                    animator_go_pids.add(int(an.m_GameObject.path_id))
            except Exception:
                pass
        elif not is_ui_bundle and tname == "MonoBehaviour":
            try:
                raw_mb = obj.get_raw_data()
                new_raw_mb, mb_changed = _rewrite_monobehaviour_vfx_strings(raw_mb, old_stem, new_stem)
                if mb_changed:
                    obj.set_raw_data(new_raw_mb)
                    changed = True
            except Exception:
                pass
        elif old_cab and new_cab and tname in ("Texture2D", "Cubemap", "Mesh", "AudioClip"):
            try:
                d = obj.read()
                sd = getattr(d, "m_StreamData", None)
                if sd is not None and getattr(sd, "path", ""):
                    if old_cab.lower() in sd.path.lower():
                        sd.path = re.sub(re.escape(old_cab), new_cab, sd.path, flags=re.IGNORECASE)
                        d.save()
                        changed = True
            except Exception:
                pass

    # Rename ONLY:
    #   1. The root container GameObject(s) (depth 0), AND
    #   2. Direct children of Root carrying an Animator (depth 1 wrapper -> inner hero model GO).
    # NEVER rename depth 2+ descendants under an Animator (e.g. hero_freya_skin09_add_chibang,
    # wing/mesh/weapon/transform parts, or VFX CustomMeshFudge children): Unity AnimationClip
    # genericBindings hash child paths via CRC32 relative to the Animator, so renaming
    # Animator descendants breaks skill/transform/wing visibility animations!
    root_tids = {tid for tid, (_gpid, ftid) in transforms_by_pid.items() if ftid == 0}
    root_go_pids = set(container_root_pids) | {
        gpid for tid, (gpid, ftid) in transforms_by_pid.items() if ftid == 0
    }
    level1_animator_go_pids = {
        gpid
        for tid, (gpid, ftid) in transforms_by_pid.items()
        if ftid in root_tids and gpid in animator_go_pids
    }
    renameable_go_pids = root_go_pids | level1_animator_go_pids

    for obj in env.objects:
        if obj.type.name != "GameObject":
            continue
        pid = int(obj.path_id)
        if pid not in renameable_go_pids:
            continue
        try:
            go = obj.read()
            go_name = getattr(go, "m_Name", None)
            if not isinstance(go_name, str):
                continue
            new_go_name = go_name
            if old_low in go_name.lower():
                new_go_name = re.sub(re.escape(old_stem), new_stem, go_name, flags=re.IGNORECASE)
            elif pid in container_root_pids or pid in level1_animator_go_pids:
                new_go_name = new_stem
            if new_go_name != go_name:
                go.m_Name = new_go_name
                go.save()
                changed = True
        except Exception:
            pass

    # Rename CAB keys inside BundleFile to eliminate Unity duplicate-CAB load conflicts
    if old_cab and new_cab and old_cab.lower() != new_cab.lower():
        new_files = {}
        for k, v in env.file.files.items():
            nk = re.sub(re.escape(old_cab), new_cab, k, flags=re.IGNORECASE)
            if hasattr(v, "name"):
                v.name = nk
            new_files[nk] = v
        env.file.files = new_files
        changed = True

    dst_bundle.parent.mkdir(parents=True, exist_ok=True)
    if changed:
        try:
            # Preserve native MLBB UnityFS flags (0x43 LZ4HC, BlocksInfo at start)
            out_bytes = env.file.save(packer="original")
        except Exception:
            out_bytes = env.file.save(packer="lz4")
        dst_bundle.write_bytes(out_bytes)
    else:
        dst_bundle.write_bytes(src_bundle.read_bytes())
    return changed


def retarget_portrait_bundle(
    src_bundle: Path,
    dst_bundle: Path,
    old_stem: str,
    new_stem: str,
    target_rel: str,
) -> bool:
    """Retarget a MLBB UI loading-screen portrait bundle (e.g. Hero368_add -> Hero361)."""
    return _rewrite_bundle_prefab_names(src_bundle, dst_bundle, old_stem, new_stem, target_rel)


def _asset_retarget_priority(target_rel: str, form: str) -> tuple[int, str]:
    """Order assets so preferred form/canonical bundles win target slots deterministically."""
    fname = posixpath.basename(target_rel)
    low = fname.lower()
    if form == "special":
        if is_playable_special_transform_target(target_rel):
            # Explicit special extlow/main promoted first before normal hero model
            return (0, target_rel)
        m_main = HERO_SKIN_MAIN_RE.match(fname)
        if m_main and m_main.group(1).lower() in SPECIAL_FORM2_SECONDARY_ALIASES:
            return (1, target_rel)
        if not low.startswith("hero_") and VFX_FORM2_SKIN_RE.match(fname):
            return (1, target_rel)
    # Canonical direct hero models precede alias fallbacks (e.g. hero_nextxiaorenou before hero_xiaorenou)
    m_main = HERO_SKIN_MAIN_RE.match(fname)
    if m_main and m_main.group(1).lower() in HERO_PREFIX_ALIASES:
        return (3, target_rel)
    return (2, target_rel)


def prepare_retargeted_pack(
    pack_dir: Path,
    cache_root: Path,
    log: LogFn | None = None,
    *,
    form: str = "normal",
    res_map: dict[str, str] | None = None,
) -> Path:
    """Return a cached base-retargeted pack dir if pack_dir is a raw skinNN dump.

    If pack_dir is already a base/custom pack (e.g. LingNEO), returns pack_dir unchanged.
    Set form="special" to promote playable skin-exclusive transform models (e.g.
    hero_warrior_special_skin08_add, hero_gongjianshou_nvshen_skin14_add) into the
    hero's primary base slot.
    """
    form_norm = form.strip().lower()
    if form_norm not in ("normal", "special"):
        raise ValueError(f"Unsupported retarget form {form!r} (expected 'normal' or 'special').")

    manifest = load_and_validate_pack(pack_dir)
    if not needs_base_retarget(manifest):
        return pack_dir

    map_file = cache_root.parent / GAMERES_ALT_MAP_FILENAME
    if res_map is None:
        res_map, map_fp = _load_cached_gameres_alt_map(map_file)
    elif map_file.is_file():
        _, map_fp = _load_cached_gameres_alt_map(map_file)
    else:
        map_fp = "custom" if res_map else "nomap"

    special_models = detect_special_transform_models(manifest)
    fp_parts = [CACHE_SCHEMA_VERSION, f"form={form_norm}", f"resmap={map_fp}"] + [
        f"{a.target}:{a.sha256}" for a in manifest.assets
    ]
    fp_key = "|".join(fp_parts)
    cache_folder = manifest.pack_id if form_norm == "normal" else f"{manifest.pack_id}__special"
    out_dir = cache_root / cache_folder
    fp_file = out_dir / ".retarget_fingerprint"
    if (out_dir / "manifest.json").is_file() and fp_file.is_file():
        if fp_file.read_text(encoding="utf-8").strip() == fp_key:
            try:
                load_and_validate_pack(out_dir, verify_hashes=False)
                if log:
                    log(
                        "INFO",
                        f"Using cached base-slot retarget ({CACHE_SCHEMA_VERSION}, form={form_norm}) "
                        f"for {manifest.pack_id} ({manifest.skin} -> base).",
                    )
                    if form_norm == "normal" and special_models:
                        log(
                            "WARN",
                            f"  Skin-exclusive transform model(s) detected: {', '.join(special_models)}. "
                            "MLBB gates skin-exclusive skill transforms via BattleConfig Trigger_extra CheckSkinId (0x33) "
                            "(unsafe to modify online due to ResCheckConf/lockstep desync); use --form special to equip the transformed form directly.",
                        )
                return out_dir
            except Exception:
                pass

    if log:
        map_note = f", official GameResAlternative ({len(res_map)} entries)" if res_map else ""
        log(
            "INFO",
            f"Retargeting {manifest.pack_id} ({manifest.hero} {manifest.skin} -> base slot, form={form_norm}{map_note})...",
        )
        if special_models:
            if form_norm == "special":
                log("INFO", f"  Special transform form enabled for: {', '.join(special_models)}")
            else:
                log(
                    "WARN",
                    f"  Skin-exclusive transform model(s) detected: {', '.join(special_models)}. "
                    "MLBB gates skin-exclusive skill transforms via BattleConfig Trigger_extra CheckSkinId (0x33) "
                    "(unsafe to modify online due to ResCheckConf/lockstep desync); use --form special to equip the transformed form directly.",
                )

    files_dir = out_dir / "files"
    if files_dir.exists():
        shutil.rmtree(files_dir)
    files_dir.mkdir(parents=True, exist_ok=True)

    new_assets: list[dict[str, str]] = []
    seen_targets: set[str] = set()
    retargeted_count = 0
    file_counter = 0

    ordered_assets = sorted(manifest.assets, key=lambda a: _asset_retarget_priority(a.target, form_norm))

    for asset in ordered_assets:
        src_path = (pack_dir / asset.source).resolve()
        mapped = compute_base_target(asset.target, form=form_norm, res_map=res_map)
        if mapped is not None:
            new_target, old_stem, new_stem = mapped
            if new_target not in seen_targets:
                seen_targets.add(new_target)
                rel_dst = f"files/{file_counter:04d}_{posixpath.basename(new_target)}"
                file_counter += 1
                dst_path = out_dir / rel_dst
                _rewrite_bundle_prefab_names(src_path, dst_path, old_stem, new_stem, new_target)
                retargeted_count += 1
                if log:
                    log("INFO", f"  Retarget: {posixpath.basename(asset.target)} -> {posixpath.basename(new_target)}")
                new_assets.append(
                    {
                        "source": rel_dst,
                        "target": new_target,
                        "sha256": sha256_file(dst_path),
                        "description": f"Retargeted {asset.target} -> {new_target}",
                    }
                )

            # Also emit companion extlow in-battle model so Smooth/Low/Med graphics show the skin too
            extlow = compute_companion_extlow_target(asset.target, form=form_norm)
            if extlow is not None:
                ext_target, ext_old_stem, ext_new_stem = extlow
                if ext_target not in seen_targets:
                    seen_targets.add(ext_target)
                    rel_ext = f"files/{file_counter:04d}_{posixpath.basename(ext_target)}"
                    file_counter += 1
                    dst_ext = out_dir / rel_ext
                    _rewrite_bundle_prefab_names(src_path, dst_ext, ext_old_stem, ext_new_stem, ext_target)
                    retargeted_count += 1
                    if log:
                        log("INFO", f"  Retarget (extlow): {posixpath.basename(asset.target)} -> {posixpath.basename(ext_target)}")
                    new_assets.append(
                        {
                            "source": rel_ext,
                            "target": ext_target,
                            "sha256": sha256_file(dst_ext),
                            "description": f"Retargeted extlow {asset.target} -> {ext_target}",
                        }
                    )
        else:
            new_target = asset.target
            if new_target in seen_targets:
                continue
            seen_targets.add(new_target)
            rel_dst = f"files/{file_counter:04d}_{posixpath.basename(new_target)}"
            file_counter += 1
            dst_path = out_dir / rel_dst
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(src_path, dst_path)
            except OSError:
                shutil.copy2(src_path, dst_path)
            new_assets.append(
                {
                    "source": rel_dst,
                    "target": new_target,
                    "sha256": asset.sha256 or sha256_file(dst_path),
                    "description": asset.description,
                }
            )

    out_manifest = {
        "pack_id": manifest.pack_id,
        "name": f"{manifest.name} [Base-Swap{'/Special' if form_norm == 'special' else ''}]",
        "version": manifest.version,
        "hero": manifest.hero,
        "skin": manifest.skin,
        "game_version": manifest.game_version,
        "author": manifest.author,
        "notes": manifest.notes,
        "assets": new_assets,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(out_manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    fp_file.write_text(fp_key, encoding="utf-8")
    if log:
        log("OK", f"Retargeted {retargeted_count} bundle(s) for {manifest.pack_id} -> base slot (form={form_norm}).")
    return out_dir


def _retarget_pack_worker(
    idx: int,
    pack_dir: Path,
    cache_root: Path,
    form: str,
) -> tuple[int, Path, list[tuple[str, str]]]:
    """Top-level picklable worker for parallel batch retargeting."""
    captured: list[tuple[str, str]] = []

    def _capture(level: str, msg: str) -> None:
        if level in ("OK", "WARN"):
            captured.append((level, msg))

    out_dir = prepare_retargeted_pack(pack_dir, cache_root=cache_root, log=_capture, form=form)
    return idx, out_dir, captured


def prepare_retargeted_packs(
    pack_dirs: list[Path],
    cache_root: Path,
    log: LogFn | None = None,
    *,
    form: str = "normal",
    res_map: dict[str, str] | None = None,
    max_workers: int | None = None,
) -> list[Path]:
    """Retarget a batch of skin packs, parallelizing uncached packs across CPU cores."""
    if len(pack_dirs) <= 1:
        return [
            prepare_retargeted_pack(pdir, cache_root=cache_root, log=log, form=form, res_map=res_map)
            for pdir in pack_dirs
        ]

    form_norm = form.strip().lower()
    if form_norm not in ("normal", "special"):
        raise ValueError(f"Unsupported retarget form {form!r} (expected 'normal' or 'special').")

    map_file = cache_root.parent / GAMERES_ALT_MAP_FILENAME
    if res_map is None:
        loaded_map, map_fp = _load_cached_gameres_alt_map(map_file)
    elif map_file.is_file():
        loaded_map = res_map
        _, map_fp = _load_cached_gameres_alt_map(map_file)
    else:
        loaded_map = res_map
        map_fp = "custom" if res_map else "nomap"

    results: list[Path | None] = [None] * len(pack_dirs)
    pending: list[tuple[int, Path]] = []
    cached_hits = 0

    for idx, pdir in enumerate(pack_dirs):
        manifest = load_and_validate_pack(pdir)
        if not needs_base_retarget(manifest):
            results[idx] = pdir
            continue
        fp_parts = [CACHE_SCHEMA_VERSION, f"form={form_norm}", f"resmap={map_fp}"] + [
            f"{a.target}:{a.sha256}" for a in manifest.assets
        ]
        fp_key = "|".join(fp_parts)
        cache_folder = manifest.pack_id if form_norm == "normal" else f"{manifest.pack_id}__special"
        out_dir = cache_root / cache_folder
        fp_file = out_dir / ".retarget_fingerprint"
        if (out_dir / "manifest.json").is_file() and fp_file.is_file():
            if fp_file.read_text(encoding="utf-8").strip() == fp_key:
                try:
                    load_and_validate_pack(out_dir, verify_hashes=False)
                    results[idx] = out_dir
                    cached_hits += 1
                    continue
                except Exception:
                    pass
        pending.append((idx, pdir))

    if log and cached_hits:
        log(
            "INFO",
            f"Using cached base-slot retarget ({CACHE_SCHEMA_VERSION}, form={form_norm}) for {cached_hits}/{len(pack_dirs)} skin pack(s).",
        )

    if pending:
        cpu_count = os.cpu_count() or 2
        workers = max_workers if max_workers is not None else min(len(pending), max(1, cpu_count))
        workers = max(1, min(workers, len(pending)))

        # Only use ProcessPoolExecutor when no custom in-memory res_map override was passed
        use_pool = workers > 1 and res_map is None
        if log:
            mode = f"parallel ({workers} workers)" if use_pool else "sequential"
            log("INFO", f"Retargeting {len(pending)} uncached skin pack(s) ({mode})...")

        if use_pool:
            try:
                completed = 0
                with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
                    fut_map = {
                        pool.submit(_retarget_pack_worker, idx, pdir, cache_root, form_norm): (idx, pdir)
                        for idx, pdir in pending
                    }
                    for fut in concurrent.futures.as_completed(fut_map):
                        idx, out_dir, captured = fut.result()
                        results[idx] = out_dir
                        completed += 1
                        if log:
                            summary = next((m for lvl, m in captured if lvl == "OK"), f"Retargeted {out_dir.name}")
                            log("INFO", f"[{completed}/{len(pending)}] {summary}")
                            for lvl, msg in captured:
                                if lvl == "WARN":
                                    log(lvl, msg)
                pending = []
            except (PermissionError, OSError):
                # Restricted environment fallback
                pending = [(idx, pdir) for idx, pdir in pending if results[idx] is None]

        for step, (idx, pdir) in enumerate(pending, start=1):
            out_dir = prepare_retargeted_pack(
                pdir,
                cache_root=cache_root,
                log=log if len(pending) <= 5 else None,
                form=form_norm,
                res_map=loaded_map,
            )
            results[idx] = out_dir
            if log and len(pending) > 5:
                log("INFO", f"[{step}/{len(pending)}] Retargeted {out_dir.name} -> base slot.")

    return [p for p in results if p is not None]
