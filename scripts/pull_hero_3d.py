#!/usr/bin/env python3
"""Pull MLBB hero 3D data bundles from a connected Android phone via ADB.

Preserves the exact MLBB Android sharded layout & manifest.json index schema
used by skins/LingNEO (Art/android/{h,<letter>,zzp1_<letter>,zzp2_<letter>},
UI/android, Audio/android) so pulled packs work directly with ml-worker.

Supports single-hero, multi-hero, --all-heroes, and --skin per-skin (splitting
every hero into individual skin packs with high-speed streaming tar transfer,
on-the-fly SHA-256, bulk UI preview extraction, and hardlink glossary import).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow running directly via `python scripts/pull_hero_3d.py` or `uv run python scripts/pull_hero_3d.py`
REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from mlskinpatcher.adb import AdbClient, AdbError
from mlskinpatcher.glossary import GlossaryEntry, SkinGlossary
from mlskinpatcher.models import AndroidDevice
from mlskinpatcher.patcher import load_and_validate_pack, sha256_file
from mlskinpatcher.preview import (
    extract_hero_id_from_bundles,
    extract_pack_preview,
    extract_preview_from_ui_bundle,
)

HERO_ID_CODENAME_RE = re.compile(r"^hero_(\d+)_([A-Za-z][A-Za-z0-9]*)(?:_|\.)", re.IGNORECASE)
HERO_CODENAME_RE = re.compile(r"^hero_([A-Za-z][A-Za-z0-9]*)(?:_|\.)", re.IGNORECASE)
SKIN_TAG_RE = re.compile(r"_skin(\d+)(?:_|\.)", re.IGNORECASE)
ASSET_111_HERO_RE = re.compile(r"^0*(\d+)_([A-Za-z][A-Za-z0-9]*)", re.IGNORECASE)
UI_HERO_CARD_RE = re.compile(r"^Hero\d+(?:_add)?\.unity3d$", re.IGNORECASE)

# Verified MLBB primary hero codename -> separate secondary 3D entity codenames in Art/android/h/
# (transforms, summons, pets, vehicles, clones, weapons that share the same numeric HeroID).
HERO_SECONDARY_ENTITIES: dict[str, tuple[str, ...]] = {
    "nana": ("nanabianshen", "longmao2", "longmao3"),
    "johnson": ("car",),
    "werewolf": ("wolf",),
    "zhask": ("nextzhask", "zhasknext"),
    "fasha": ("bird", "dabird", "birdnext", "dabirdnext"),
    "angela": ("nextxiaorenou", "xiaorenou", "nextxiaorenounext"),
    "selena": ("evilgirl", "evilgirlnext"),
    "claude": ("nextclaude", "claudenext"),
    "leomord": ("leomordhores", "leomordhoresnext"),
    "badninja": ("nextsuperninja", "superninja", "nextbadninja", "nextbadninjakuijia"),
    "kyanzittha": ("nextkyanzittha", "minsitthar"),
    "munaiyi": ("munaiyiball", "munaiyiballnext"),
    "guinevere": ("nextguinevere",),
    "baozhafashi": ("hulu", "xiezi"),
    "xuanwu": ("dun",),
    "nvqishi": ("ying", "silvanna"),
    "atelasi": ("haiyuan",),
    "bbsheshou": ("kuba", "bbsheshounext"),
    "blackdragon": ("dragon", "superdragon", "dragonnext", "superdragonnext", "chong"),
    "aamon": ("aamoncloak",),
    "yin": ("lie",),
    "jufa": ("novaria",),
    "ixia": ("monixia",),
    "kaijiacike": ("kaijiashoubi",),
    "marcel": ("clemar",),
    "shikongjianhao": ("war2shikongjianhao", "nextwar2shikongjianhao", "war2shikongjianhaonext", "saber"),
    "kagura": ("kaguranext",),
    "nextlolita": ("lolita", "newlolita"),
    "nextninjagirl": ("ninjagirl",),
    "qiuyuan": ("nextqiuyuan",),
    "xiongmao": ("newxiongmao",),
    "minotaur": ("minotaurnext",),
    "shooter": ("nextshooter", "layla"),
    "rider": ("ridernext", "irithel"),
    "idun": ("edith",),
    "mike": ("granger",),
    "gusin": ("gusion",),
    "melissa": ("meilisha",),
    "xinghunfashi": ("estes",),
    "mage": ("gord",),
    "asura": ("martis",),
    "alice": ("xixuegui",),
    "fuwang": ("kuangzhanshi",),
    "feiden": ("feideng",),
    "birdman": ("birdmanweapon01", "birdmanweapon02", "birdmanwing"),
}

SECONDARY_TO_PRIMARY_HERO: dict[str, str] = {
    sec: primary
    for primary, secs in HERO_SECONDARY_ENTITIES.items()
    for sec in secs
}

# Verified MLBB hero codename -> additional VFX / secondary-weapon file prefixes
# (derived directly from AssetBundle m_Container HeroIDs across all 131 MLBB heroes)
HERO_VFX_ALIASES: dict[str, tuple[str, ...]] = {
    "gongjianshou": ("miya", "war2gongjianshou", "war2gongjiashou", "next_gongjianshou", "nextgongjianshou", "nextwar2gongjianshou", "nextnextwar2gongjianshou"),
    "fuwang": ("kuangzhanshi", "nextkuangzhanshi"),
    "shikongjianhao": ("war2shikongjianhao", "nextshikongjianhao", "nextwar2shikongjianhao", "jianfeng"),
    "alice": ("nextalice", "nextnextalice", "nextalicenext", "xixuegui", "war2xixuegui", "ailisi"),
    "nana": ("nextnana",),
    "snow": ("newsnow", "war2eudora", "nextwar2eudora", "nextnextwar2eudora"),
    "eudora": ("war2eudora", "nexteudora", "eudoranext", "nextwar2eudora", "nextnextwar2eudora"),
    "alucard": ("war2alucard", "nextalucard", "next_alucard", "nextwar2alucard", "next_war2alucard"),
    "pofa": ("nextpofa", "next8", "pafa"),
    "xiongmao": ("newxiongmao", "next_xiongmao", "nextnext_xiongmao", "nextakai"),
    "franco": ("gouzi", "nextfranco", "nextgouzi"),
    "bane": ("newchuanzhang", "nextbane", "zhangyuchuanzhang"),
    "qiuyuan": ("nextqiuyuan", "next_qiuyuan", "nextnext_qiuyuan"),
    "cowboy": ("clint", "nextclint", "nextcowboy"),
    "angel": ("nextangel", "angelnext", "war2angel"),
    "zhaoyun": ("war2zhaoyun", "nextzhaoyun", "next_zhaoyun", "nextwar2zhaoyun", "zilong", "zilongnext", "zhanyun"),
    "fanny": ("nextfanny", "fannynext", "war2fanny"),
    "shooter": ("war2shooter", "nextshooter", "nextwar2shooter"),
    "minotaur": ("nextminotaur", "next_minotaur", "nextnext_minotaur", "next_mt", "nextnext_mt"),
    "nextlolita": ("lolita", "next_lolita", "luolita", "loli"),
    "ninja": ("nextninja", "nextnextninja"),
    "freya": ("nextfreya", "next_freya"),
    "mage": ("nextmage", "magenext", "gord"),
    "kagura": ("nextkagura", "nextnextkagura", "nextkaguranext"),
    "kongfu": ("nextkongfu", "war2kongfu"),
    "wukong": ("monkeyking", "next_27"),
    "warrior": ("nextwarrior", "nextnextwarrior", "alpha", "warriuor"),
    "lee": ("nextlee", "next_newlee", "nextnext_newlee"),
    "moskov": ("nextmoskov", "next_moskov", "nextnext_moskov", "moskovnext", "moskvo"),
    "johnson": ("nextjohnson", "oddshold1", "oddsmove1", "qiangseng"),
    "xinghunfashi": ("xinghun", "nextxinghun", "xinhunfashi"),
    "gregory": ("nextgregory",),
    "hilda": ("hlida", "nexthilda", "nexthlida", "hildanext"),
    "aurora": ("frozen", "newfrozen", "nextnewfrozen", "nextaurora", "nextfrozen"),
    "lapulapu": ("lapu",),
    "vexana": ("next_vexana",),
    "werewolf": ("nextwerewolf", "nexwerewolf", "war2werewolf"),
    "feilun": ("nextfeilun", "fdn", "skill3", "nextskill3"),
    "gatot": ("next41",),
    "moshushi": ("next_moshushi", "mofashi"),
    "rider": ("nextrider", "ridernext", "next43"),
    "greckon": ("stoneman",),
    "argus": ("nextargus", "next45"),
    "odette": ("nextodette", "odettenext", "next_46", "nextnext_46"),
    "lancelot": ("nextlancelot", "nextnextlancelot", "lancelotnext", "nextlancelotnext"),
    "digger": ("egg",),
    "hylos": ("nexthylos",),
    "zhask": ("nextzhask",),
    "sdhunter": ("nextsdhunter", "next_sdhunter"),
    "fasha": ("nextfasha", "fashanext"),
    "sniper": ("nextsniper", "next_sniper", "nextnext_sniper", "snipernext"),
    "mechwarrior": ("next54",),
    "angela": ("nextangela", "renou", "nextrenou"),
    "gusin": ("facinan", "gusinnext", "next_gusion", "nextnext_gusion"),
    "newfiremagic": ("firemagic", "nextnewfiremagic"),
    "asura": ("nextasura",),
    "fashutanke": ("next_fashutanke", "tank", "nexttank"),
    "nextninjagirl": ("ninjagirl", "nextnextninjagirl"),
    "change": ("nextchange", "next61"),
    "birdman": ("nextbirdman", "next_birdman"),
    "selena": ("nextselena",),
    "jubi": ("nextjubi",),
    "claude": ("nextclaude",),
    "windmagic": ("next_windmagic",),
    "leomord": ("next_leomord", "nextnext_leomord", "nextleomordhores", "lemord"),
    "balancemagic": ("nextbalancemagic",),
    "badninja": ("nextbadninja", "next_badninja"),
    "newshuren": ("shuren",),
    "jimmy": ("jimi",),
    "thalmuz": ("thalmuzi", "next72"),
    "kyanzittha": ("nextkyanzittha", "next_kyanzittha", "minsitthar"),
    "kadita": ("next_kadita",),
    "alchemist": ("nextalchemist", "falamisi"),
    "badang": ("nextbadang", "next_badang", "badangnext"),
    "munaiyi": ("nextmunaiyi", "munayi"),
    "mike": ("next_mike", "next_79", "granger"),
    "guinevere": ("nextguinevere",),
    "esmeralda": ("nextesmeralda",),
    "fireman": ("nextfireman",),
    "zeo": ("nextzeo",),
    "diyasi": ("nextdiyasi", "diyasinext"),
    "baozhafashi": ("nextbaozhafashi",),
    "xuanwu": ("nextxuanwu",),
    "xiongnv": ("nextxiongnv", "masha"),
    "kamila": ("war2kamila",),
    "bbsheshou": ("next_bbsheshou",),
    "blackdragon": ("nextblackdragon", "superdragon", "nextsuperdragon"),
    "magneticmage": ("next_magneticmage",),
    "chargingshooter": ("nextchargingshooter",),
    "madierda": ("nextmadierda",),
    "pakuite": ("next_pakuite", "paquite"),
    "gloo": ("possesstank",),
    "entropy": ("landing",),
    "aulus": ("nextaulus", "next_aulus"),
    "aamon": ("nextaamon",),
    "walundina": ("nextwalundina", "walindina"),
    "julian": ("yulian",),
    "feiden": ("feideng",),
    "feideng": ("feiden",),
    "jufa": ("novaria",),
    "nolanosborne": ("nolan", "astar"),
    "kaijiacike": ("kaijiacikeshoubi", "kaijaicike"),
    "marcel": ("clemar",),
}


def art_shard_dir(filename: str) -> str:
    """Return MLBB Android Art/android shard directory for a .unity3d filename."""
    low = filename.lower()
    if low.startswith("zzp1_"):
        ch = low[5:6]
        return f"zzp1_{ch}" if "a" <= ch <= "z" else "zzp1_111"
    if low.startswith("zzp2_"):
        ch = low[5:6]
        return f"zzp2_{ch}" if "a" <= ch <= "z" else "zzp2_111"
    ch = low[:1]
    return ch if "a" <= ch <= "z" else "111"


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "hero_pack"


def normalize_skin_filter(skin: str) -> str:
    s = skin.strip().lower()
    if s in ("base", "default", "all", "per-skin", "perskin"):
        return "per-skin" if s in ("per-skin", "perskin") else s
    m = re.fullmatch(r"(?:skin)?(\d+)", s)
    if m:
        return f"skin{int(m.group(1)):02d}"
    return s


def matches_skin_slot(filename: str, skin_filter: str) -> bool:
    if skin_filter == "all":
        return True
    tags = [f"skin{int(m):02d}" for m in SKIN_TAG_RE.findall(filename)]
    if skin_filter in ("base", "default"):
        return len(tags) == 0
    return skin_filter in tags


def link_or_copy(src: Path, dst: Path) -> None:
    """Hardlink src to dst when on same filesystem to avoid doubling disk usage."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


@dataclass(slots=True)
class HeroCatalogEntry:
    codename: str
    display_codename: str
    hero_ids: set[int] = field(default_factory=set)
    model_files: list[str] = field(default_factory=list)
    skin_slots: set[str] = field(default_factory=set)

    def to_dict(self) -> dict[str, Any]:
        return {
            "codename": self.codename,
            "display_codename": self.display_codename,
            "hero_ids": sorted(self.hero_ids),
            "model_count": len(self.model_files),
            "skin_slots": sorted(self.skin_slots),
        }


def select_device(
    adb: AdbClient,
    device_serial: str | None = None,
    package_override: str | None = None,
) -> AndroidDevice:
    if not adb.is_available():
        raise AdbError("adb binary not found on PATH")

    devices = [d for d in adb.list_devices() if d.state == "device"]
    if not devices:
        raise AdbError("Tidak ada perangkat Android terhubung/terotorisasi via ADB.")

    selected: AndroidDevice | None = None
    if device_serial:
        for d in devices:
            if d.serial == device_serial:
                selected = d
                break
        if selected is None:
            raise AdbError(f"Perangkat {device_serial!r} tidak ditemukan / belum authorized.")
    elif len(devices) == 1:
        selected = devices[0]
    else:
        serials = ", ".join(d.serial for d in devices)
        raise AdbError(f"Ada beberapa perangkat terhubung ({serials}). Gunakan --device <serial>.")

    pkg = package_override or adb.detect_package(selected.serial)
    if not pkg:
        raise AdbError(f"Paket Mobile Legends tidak ditemukan di perangkat {selected.serial}.")
    assets_dir = adb.resolve_assets_dir(selected.serial, pkg)
    if not assets_dir:
        raise AdbError(f"Folder dragon2017/assets tidak ditemukan untuk paket {pkg}.")

    selected.package = pkg
    selected.assets_dir = assets_dir
    return selected


def remote_list_dir(adb: AdbClient, serial: str, remote_dir: str) -> list[str]:
    """List filenames in a remote directory (empty list if directory does not exist)."""
    cmd = f"[ -d {shlex.quote(remote_dir)} ] && ls -1 {shlex.quote(remote_dir)} || true"
    out = adb._run("shell", cmd, serial=serial, check=False)
    if out.returncode != 0:
        return []
    return [line.strip() for line in out.stdout.splitlines() if line.strip()]


def prefetch_all_art_dirs(adb: AdbClient, device: AndroidDevice) -> dict[str, list[str]]:
    """List every Art/android shard directory + UI/android in ONE fast adb shell call."""
    assert device.assets_dir is not None
    quoted_assets = shlex.quote(device.assets_dir)
    shell_script = (
        f"cd {quoted_assets}/Art/android && "
        "for d in h [a-z] 111 zzp1_[a-z] zzp1_111 zzp2_[a-z] zzp2_111; do "
        '[ -d "$d" ] && printf "DIR:Art/android/%s\\n" "$d" && ls -1 "$d"; '
        "done; "
        f'if [ -d {quoted_assets}/UI/android ]; then '
        'printf "DIR:UI/android\\n"; '
        f"ls -1 {quoted_assets}/UI/android; "
        "fi"
    )
    out = adb._run("shell", shell_script, serial=device.serial, check=False)
    cache: dict[str, list[str]] = {}
    cur: str | None = None
    for line in out.stdout.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("DIR:"):
            cur = s[4:]
            cache[cur] = []
        elif cur is not None:
            cache[cur].append(s)
    return cache


def discover_heroes(
    adb: AdbClient,
    device: AndroidDevice,
    dir_cache: dict[str, list[str]] | None = None,
) -> dict[str, HeroCatalogEntry]:
    """Scan Art/android/h on the phone and build a catalog of all MLBB hero codenames."""
    assert device.assets_dir is not None
    if dir_cache is not None and "Art/android/h" in dir_cache:
        files = dir_cache["Art/android/h"]
    else:
        h_dir = posixpath.join(device.assets_dir, "Art/android/h")
        files = remote_list_dir(adb, device.serial, h_dir)

    catalog: dict[str, HeroCatalogEntry] = {}
    for fname in sorted(files):
        if not fname.lower().endswith(".unity3d"):
            continue
        if not fname.lower().startswith("hero_"):
            continue

        hero_id: int | None = None
        m_id = HERO_ID_CODENAME_RE.match(fname)
        if m_id:
            hero_id = int(m_id.group(1))
            raw_codename = m_id.group(2)
        else:
            m_plain = HERO_CODENAME_RE.match(fname)
            if not m_plain:
                continue
            raw_codename = m_plain.group(1)

        key = raw_codename.lower()
        # Fold separate secondary 3D entities (umbrella/wolf/car/dragon/clone/etc.) into primary hero
        key = SECONDARY_TO_PRIMARY_HERO.get(key, key)
        if key not in catalog:
            display = key if key != raw_codename.lower() else raw_codename
            catalog[key] = HeroCatalogEntry(codename=key, display_codename=display)
        entry = catalog[key]
        if hero_id is not None:
            entry.hero_ids.add(hero_id)
        entry.model_files.append(fname)

        tags = [f"skin{int(m):02d}" for m in SKIN_TAG_RE.findall(fname)]
        if tags:
            entry.skin_slots.update(tags)
        else:
            entry.skin_slots.add("base")

    return catalog


def collect_hero_targets(
    adb: AdbClient,
    device: AndroidDevice,
    entry: HeroCatalogEntry,
    *,
    skin_filter: str = "base",
    include_vfx: bool = True,
    include_111: bool = False,
    include_ui: bool = False,
    include_audio: bool = False,
    hero_id_override: int | None = None,
    heroshow_patterns: list[str] | None = None,
    extra_vfx_prefixes: list[str] | None = None,
    dir_cache: dict[str, list[str]] | None = None,
) -> list[tuple[str, str]]:
    """Collect (rel_target, description) pairs matching LingNEO's MLBB Android index."""
    assert device.assets_dir is not None
    cache = dir_cache if dir_cache is not None else {}

    def list_cached(rel_dir: str) -> list[str]:
        if rel_dir not in cache:
            cache[rel_dir] = remote_list_dir(adb, device.serial, posixpath.join(device.assets_dir, rel_dir))
        return cache[rel_dir]

    codename_low = entry.codename
    vfx_prefixes: list[str] = [codename_low]
    for alias in HERO_VFX_ALIASES.get(codename_low, ()):
        if alias not in vfx_prefixes:
            vfx_prefixes.append(alias)
    for extra in extra_vfx_prefixes or []:
        ex = extra.strip().lower()
        if ex and ex not in vfx_prefixes:
            vfx_prefixes.append(ex)

    targets: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add_target(rel_path: str, desc: str) -> None:
        if rel_path not in seen:
            seen.add(rel_path)
            targets.append((rel_path, desc))

    # 1. Hero 3D models in Art/android/h/
    for fname in entry.model_files:
        if matches_skin_slot(fname, skin_filter):
            add_target(f"Art/android/h/{fname}", f"Hero 3D model bundle ({entry.display_codename})")

    # Optional heroshow showcase stages in Art/android/h/
    if heroshow_patterns:
        h_files = list_cached("Art/android/h")
        for pat in heroshow_patterns:
            pat_low = pat.strip().lower()
            for fname in h_files:
                if fname.lower().startswith("heroshow_") and pat_low in fname.lower():
                    add_target(f"Art/android/h/{fname}", f"Hero showcase 3D stage ({pat})")

    # 2. Skill / Attack 3D VFX bundles in Art/android/{<letter>,zzp1_<letter>,zzp2_<letter>}/
    if include_vfx:
        for vpref in vfx_prefixes:
            letter = vpref[0] if ("a" <= vpref[0] <= "z") else "111"
            vfx_specs = [
                (f"Art/android/{letter}", f"{vpref}_", "High VFX 3D bundle"),
                (f"Art/android/zzp1_{letter}", f"zzp1_{vpref}_", "Low VFX 3D bundle (zzp1)"),
                (f"Art/android/zzp2_{letter}", f"zzp2_{vpref}_", "Medium VFX 3D bundle (zzp2)"),
            ]
            for rel_dir, prefix, label in vfx_specs:
                for fname in list_cached(rel_dir):
                    low = fname.lower()
                    if not low.endswith(".unity3d"):
                        continue
                    if low.startswith(prefix) and matches_skin_slot(fname, skin_filter):
                        add_target(f"{rel_dir}/{fname}", f"{label} ({entry.display_codename})")

    # 3. Optional lobby / cityaction 3D bundles in Art/android/111/
    if include_111:
        for fname in list_cached("Art/android/111"):
            low = fname.lower()
            if not low.endswith(".unity3d"):
                continue
            m = ASSET_111_HERO_RE.match(fname)
            if m and m.group(2).lower().startswith(codename_low):
                if matches_skin_slot(fname, skin_filter):
                    add_target(f"Art/android/111/{fname}", f"Hero lobby/action 3D bundle ({entry.display_codename})")

    # Determine numeric hero ID (from --hero-id or discovered hero_<id>_<codename>)
    resolved_ids: set[int] = set(entry.hero_ids)
    if hero_id_override is not None:
        resolved_ids.add(hero_id_override)

    # 4. Optional UI icon/card bundles in UI/android/
    if include_ui and resolved_ids:
        ui_files = list_cached("UI/android")
        slot_m = re.fullmatch(r"skin(\d+)", skin_filter.lower())
        for hid in sorted(resolved_ids):
            hid_prefix = f"{hid:02d}"
            if skin_filter in ("base", "default"):
                hid_pat = re.compile(rf"^Hero{hid_prefix}1(?:_add)?\.unity3d$", re.IGNORECASE)
            elif slot_m:
                slot_num = int(slot_m.group(1)) + 1
                hid_pat = re.compile(rf"^Hero{hid_prefix}{slot_num}(?:_add)?\.unity3d$", re.IGNORECASE)
            else:
                hid_pat = re.compile(rf"^Hero{hid_prefix}\d+(?:_add)?\.unity3d$", re.IGNORECASE)
            for fname in ui_files:
                if hid_pat.match(fname):
                    add_target(f"UI/android/{fname}", f"Hero UI portrait/card bundle (hero_id={hid})")

    # 5. Optional Wwise audio soundbanks in Audio/android/
    if include_audio and resolved_ids:
        audio_files = list_cached("Audio/android")
        slot_m = re.fullmatch(r"skin(\d+)", skin_filter.lower())
        for hid in sorted(resolved_ids):
            hid_prefix = f"{hid:02d}"
            if skin_filter in ("base", "default"):
                bnk_pat = re.compile(
                    rf"^(?:sfx|vo|show|show_vo|BattleAni)_(?:1{hid_prefix}1|{hid_prefix}1)(?:_|\.)",
                    re.IGNORECASE,
                )
            elif slot_m:
                slot_num = int(slot_m.group(1)) + 1
                bnk_pat = re.compile(
                    rf"^(?:sfx|vo|show|show_vo|BattleAni)_(?:1{hid_prefix}{slot_num}|{hid_prefix}{slot_num})(?:_|\.)",
                    re.IGNORECASE,
                )
            else:
                bnk_pat = re.compile(
                    rf"^(?:sfx|vo|show|show_vo|BattleAni)_(?:1{hid_prefix}\d+|{hid_prefix}\d+)(?:_|\.)",
                    re.IGNORECASE,
                )
            for fname in audio_files:
                if fname.lower().endswith(".bnk") and bnk_pat.match(fname):
                    add_target(f"Audio/android/{fname}", f"Wwise SoundBank (hero_id={hid})")

    targets.sort(key=lambda item: item[0])
    return targets


def stream_tar_file_list(
    adb: AdbClient,
    device: AndroidDevice,
    rel_paths: list[str],
    out_dir: Path,
    *,
    compute_sha: bool = True,
    chunk_size: int = 2500,
    label: str = "assets",
) -> tuple[dict[str, tuple[int, str]], list[str]]:
    """Ultra-fast streaming pull using Toybox `tar -cf - -C <assets_dir> -T <remote_list>`.

    Computes file sizes and SHA-256 on the fly during extraction!
    Returns ({rel_path: (size_bytes, sha256_hex)}, failed_paths).
    """
    assert device.assets_dir is not None
    out_root = out_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    results: dict[str, tuple[int, str]] = {}
    failed: list[str] = []
    total = len(rel_paths)
    done_count = 0
    total_bytes = 0

    for offset in range(0, total, chunk_size):
        batch = rel_paths[offset : offset + chunk_size]
        remote_list = f"/data/local/tmp/ml_pull_{os.getpid()}_{offset}.txt"
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, suffix=".txt") as tf_list:
            tf_list.write("\n".join(batch) + "\n")
            local_list = Path(tf_list.name)

        batch_seen: set[str] = set()
        try:
            adb._run("push", str(local_list), remote_list, serial=device.serial)
            quoted_assets = shlex.quote(device.assets_dir)
            quoted_list = shlex.quote(remote_list)
            remote_cmd = f"tar -cf - -C {quoted_assets} -T {quoted_list} 2>/dev/null"
            cmd = [adb.adb_bin, "-s", device.serial, "exec-out", remote_cmd]

            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            assert proc.stdout is not None
            try:
                with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
                    for member in tf:
                        if not member.isfile():
                            continue
                        norm = posixpath.normpath(member.name.replace("\\", "/")).lstrip("/")
                        if norm.startswith("../") or "/../" in norm or norm in (".", ".."):
                            continue
                        dst = (out_root / norm).resolve()
                        if not dst.is_relative_to(out_root):
                            continue
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        src_stream = tf.extractfile(member)
                        if src_stream is None:
                            continue
                        hasher = hashlib.sha256() if compute_sha else None
                        fsize = 0
                        with dst.open("wb") as f_out:
                            while True:
                                chunk = src_stream.read(256 * 1024)
                                if not chunk:
                                    break
                                f_out.write(chunk)
                                fsize += len(chunk)
                                if hasher is not None:
                                    hasher.update(chunk)
                        results[norm] = (fsize, hasher.hexdigest() if hasher is not None else "")
                        batch_seen.add(norm)
                        done_count += 1
                        total_bytes += fsize
                        if done_count % 2500 == 0 or done_count == total:
                            print(
                                f"  [STREAM:{label}] {done_count}/{total} file(s) "
                                f"({total_bytes / (1024 * 1024):.1f} MB)...",
                                flush=True,
                            )
            except (tarfile.TarError, OSError) as exc:
                print(f"  [WARN] tar stream chunk {offset} interrupted: {exc}", flush=True)
            finally:
                proc.stdout.close()
                proc.wait()
        finally:
            local_list.unlink(missing_ok=True)
            adb._run("shell", f"rm -f {shlex.quote(remote_list)}", serial=device.serial, check=False)

        for p in batch:
            if p not in batch_seen:
                failed.append(p)

    return results, failed


def pull_targets(
    adb: AdbClient,
    device: AndroidDevice,
    rel_paths: list[str],
    out_dir: Path,
    *,
    skip_existing: bool = False,
    use_tar: bool = True,
) -> tuple[list[str], list[str]]:
    """Pull a list of relative asset paths from device into out_dir."""
    assert device.assets_dir is not None
    to_fetch: list[str] = []
    ready: list[str] = []

    for rel in rel_paths:
        local_file = out_dir / rel
        if skip_existing and local_file.is_file() and local_file.stat().st_size > 0:
            ready.append(rel)
        else:
            to_fetch.append(rel)

    if not to_fetch:
        return ready, []

    fallback_list = list(to_fetch)
    if use_tar:
        streamed, failed = stream_tar_file_list(
            adb, device, to_fetch, out_dir, compute_sha=False, chunk_size=1500
        )
        ready.extend(sorted(streamed.keys()))
        fallback_list = failed

    missing: list[str] = []
    for rel in fallback_list:
        remote_path = posixpath.join(device.assets_dir, rel)
        local_file = out_dir / rel
        try:
            adb.pull(device.serial, remote_path, local_file)
            if local_file.is_file():
                ready.append(rel)
            else:
                missing.append(rel)
        except AdbError:
            missing.append(rel)

    return sorted(set(ready)), sorted(set(missing))


def write_pack_manifest(
    pack_dir: Path,
    *,
    pack_id: str,
    name: str,
    hero: str,
    skin: str,
    targets_with_desc: list[tuple[str, str]],
    device: AndroidDevice,
    notes: str,
    preview_rel: str = "",
    precomputed_sha: dict[str, str] | None = None,
    validate: bool = True,
) -> tuple[Path, list[dict[str, Any]], int]:
    """Write a LingNEO-compatible manifest.json and return (path, assets_list, total_bytes)."""
    assets_list: list[dict[str, Any]] = []
    total_bytes = 0
    for rel_target, desc in sorted(targets_with_desc, key=lambda x: x[0]):
        local_file = pack_dir / rel_target
        if not local_file.is_file():
            continue
        fsize = local_file.stat().st_size
        total_bytes += fsize
        digest = (precomputed_sha or {}).get(rel_target) or sha256_file(local_file)
        assets_list.append(
            {
                "source": rel_target,
                "target": rel_target,
                "sha256": digest,
                "description": desc,
            }
        )

    manifest: dict[str, Any] = {
        "pack_id": pack_id,
        "name": name,
        "version": "1.0.0",
        "hero": hero,
        "skin": skin,
        "game_version": "android-pulled",
        "author": f"ADB Pull ({device.model or device.serial})",
        "notes": notes,
        "assets": assets_list,
    }
    if preview_rel:
        manifest["preview"] = preview_rel
    manifest_path = pack_dir / "manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    if validate and assets_list:
        load_and_validate_pack(pack_dir)
    return manifest_path, assets_list, total_bytes


def resolve_ui_card_from_cache(
    ui_cache_dir: Path,
    ui_name_map: dict[str, str],
    hero_id: int | None,
    skin_filter: str,
    out_png: Path,
) -> bool:
    """Extract a crisp portrait card preview.png from a locally cached UI/android directory."""
    if hero_id is None:
        return False
    slot_num = 1
    m = re.fullmatch(r"skin(\d+)", skin_filter.lower())
    if m:
        slot_num = int(m.group(1)) + 1
    hid_prefix = f"{hero_id:02d}"
    candidates = [
        f"Hero{hid_prefix}{slot_num}_add.unity3d",
        f"Hero{hid_prefix}{slot_num}.unity3d",
        f"Hero{hid_prefix}1_add.unity3d",
        f"Hero{hid_prefix}1.unity3d",
    ]
    for cand in candidates:
        real_name = ui_name_map.get(cand.lower())
        if real_name:
            bpath = ui_cache_dir / "UI/android" / real_name
            if bpath.is_file() and extract_preview_from_ui_bundle(bpath, out_png, hero_id=hero_id):
                return True
    atlas_name = ui_name_map.get("atlas_hero_head.unity3d")
    if atlas_name:
        atlas_path = ui_cache_dir / "UI/android" / atlas_name
        if atlas_path.is_file() and extract_preview_from_ui_bundle(atlas_path, out_png, hero_id=hero_id):
            return True
    return False


def populate_pack_preview(
    adb: AdbClient,
    device: AndroidDevice,
    pack_dir: Path,
    *,
    skin_filter: str = "base",
    hero_id_hint: int | None = None,
    ui_files_cache: list[str] | None = None,
) -> str:
    """Ensure pack_dir/preview.png exists, pulling hero UI card from phone if needed."""
    out_png = pack_dir / "preview.png"
    res = extract_pack_preview(pack_dir, out_png, hero_id=hero_id_hint)
    if res is not None and out_png.is_file():
        return "preview.png"

    assert device.assets_dir is not None
    hero_id = hero_id_hint if hero_id_hint is not None else extract_hero_id_from_bundles(pack_dir)
    if hero_id is not None:
        ui_files = (
            ui_files_cache
            if ui_files_cache is not None
            else remote_list_dir(adb, device.serial, posixpath.join(device.assets_dir, "UI/android"))
        )
        slot_num = 1
        m = re.fullmatch(r"skin(\d+)", skin_filter.lower())
        if m:
            slot_num = int(m.group(1)) + 1
        hid_prefix = f"{hero_id:02d}"
        candidates = [
            f"Hero{hid_prefix}{slot_num}_add.unity3d",
            f"Hero{hid_prefix}{slot_num}.unity3d",
            f"Hero{hid_prefix}1_add.unity3d",
            f"Hero{hid_prefix}1.unity3d",
        ]
        ui_map = {f.lower(): f for f in ui_files}
        chosen_ui: str | None = None
        for cand in candidates:
            if cand.lower() in ui_map:
                chosen_ui = ui_map[cand.lower()]
                break
        if chosen_ui is None and "atlas_hero_head.unity3d" in ui_map:
            chosen_ui = ui_map["atlas_hero_head.unity3d"]

        if chosen_ui is not None:
            tmp_bundle = pack_dir / f"._tmp_{chosen_ui}"
            try:
                remote_ui = posixpath.join(device.assets_dir, "UI/android", chosen_ui)
                adb.pull(device.serial, remote_ui, tmp_bundle)
                if extract_preview_from_ui_bundle(tmp_bundle, out_png, hero_id=hero_id):
                    return "preview.png"
            except AdbError:
                pass
            finally:
                if tmp_bundle.exists():
                    tmp_bundle.unlink(missing_ok=True)

    return "preview.png" if out_png.is_file() else ""


def register_pack_fast_to_glossary(
    glossary: SkinGlossary,
    entries_map: dict[str, GlossaryEntry],
    pack_dir: Path,
    *,
    pack_id: str,
    name: str,
    hero: str,
    skin: str,
    assets_list: list[dict[str, Any]],
    total_bytes: int,
    notes: str,
    author: str,
) -> GlossaryEntry:
    """Register a pulled pack into SkinGlossary using hardlinks (0 extra disk space)."""
    final_dir = glossary.packs_dir / pack_id
    if final_dir.exists():
        shutil.rmtree(final_dir)
    files_dir = final_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    normalized_assets: list[dict[str, Any]] = []
    for idx, item in enumerate(assets_list):
        src_file = pack_dir / item["source"]
        leaf = posixpath.basename(item["target"])
        rel_dst = f"files/{idx:04d}_{leaf}"
        dst_file = final_dir / rel_dst
        link_or_copy(src_file, dst_file)
        normalized_assets.append(
            {
                "source": rel_dst,
                "target": item["target"],
                "sha256": item["sha256"],
                "description": item["description"],
            }
        )

    out_manifest = {
        "pack_id": pack_id,
        "name": name,
        "version": "1.0.0",
        "hero": hero,
        "skin": skin,
        "game_version": "android-pulled",
        "author": author,
        "notes": notes,
        "assets": normalized_assets,
    }
    (final_dir / "manifest.json").write_text(
        json.dumps(out_manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    preview_rel = ""
    src_preview = pack_dir / "preview.png"
    if src_preview.is_file():
        dst_preview = final_dir / "preview.png"
        link_or_copy(src_preview, dst_preview)
        preview_rel = dst_preview.relative_to(glossary.root_dir).as_posix()

    prev_selected = entries_map[pack_id].selected if pack_id in entries_map else False
    entry = GlossaryEntry(
        pack_id=pack_id,
        name=name,
        version="1.0.0",
        hero=hero,
        skin=skin,
        game_version="android-pulled",
        author=author,
        notes=notes,
        tags=["android-3d", skin.lower()],
        asset_count=len(normalized_assets),
        total_bytes=total_bytes,
        uploaded_at=datetime.now(timezone.utc).isoformat(),
        source_type="folder",
        pack_relpath=final_dir.relative_to(glossary.root_dir).as_posix(),
        preview_relpath=preview_rel,
        selected=prev_selected,
    )
    entries_map[pack_id] = entry
    return entry


def cmd_list(args: argparse.Namespace) -> int:
    adb = AdbClient()
    device = select_device(adb, device_serial=args.device, package_override=args.package)
    print(f"[OK] Connected: {device.serial} ({device.model}) | {device.package}")
    catalog = discover_heroes(adb, device)

    entries = list(catalog.values())
    if args.search:
        q = args.search.strip().lower()
        entries = [e for e in entries if q in e.codename or any(q == str(i) for i in e.hero_ids)]
    entries.sort(key=lambda e: e.codename)

    print(f"[INFO] Ditemukan {len(entries)} hero codename di Art/android/h/:")
    for e in entries:
        ids_str = f" id={','.join(str(i) for i in sorted(e.hero_ids))}" if e.hero_ids else ""
        slots_preview = ",".join(sorted(e.skin_slots)[:6])
        if len(e.skin_slots) > 6:
            slots_preview += f",...(+{len(e.skin_slots) - 6})"
        print(f"  - {e.display_codename:<24} models={len(e.model_files):<4}{ids_str:<10} slots=[{slots_preview}]")

    if args.out_catalog:
        out_path = Path(args.out_catalog)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "device": device.to_dict(),
            "hero_count": len(entries),
            "heroes": [e.to_dict() for e in entries],
        }
        out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[OK] Katalog hero disimpan ke: {out_path}")

    return 0


def _run_bulk_pull(
    adb: AdbClient,
    device: AndroidDevice,
    pack_plans: list[tuple[HeroCatalogEntry, str, list[tuple[str, str]]]],
    dir_cache: dict[str, list[str]],
    args: argparse.Namespace,
) -> int:
    """High-speed bulk pull pipeline for many hero/skin packs (e.g. --all-heroes --skin per-skin)."""
    out_root = Path(args.out).resolve()
    mirror_dir = out_root / "_raw_mirror"
    ui_cache_dir = out_root / "_ui_cache"

    # 1. Deduplicate all 3D asset paths across all planned packs
    unique_paths: list[str] = sorted({rel for _, _, targets in pack_plans for rel, _ in targets})
    print(
        f"[INFO] Bulk pull: {len(pack_plans)} skin pack(s), {len(unique_paths)} file 3D unik -> {out_root}",
        flush=True,
    )

    to_stream: list[str] = []
    file_meta: dict[str, tuple[int, str]] = {}
    for rel in unique_paths:
        existing = mirror_dir / rel
        if args.skip_existing and existing.is_file() and existing.stat().st_size > 0:
            file_meta[rel] = (existing.stat().st_size, sha256_file(existing))
        else:
            to_stream.append(rel)

    if to_stream:
        print(f"[INFO] Streaming {len(to_stream)} file 3D dari HP via tar...", flush=True)
        streamed, failed = stream_tar_file_list(
            adb, device, to_stream, mirror_dir, compute_sha=True, chunk_size=2500, label="3D"
        )
        file_meta.update(streamed)
        if failed:
            print(f"[WARN] Fallback adb pull untuk {len(failed)} file...", flush=True)
            for rel in failed:
                local_f = mirror_dir / rel
                try:
                    adb.pull(device.serial, posixpath.join(device.assets_dir or "", rel), local_f)
                    if local_f.is_file():
                        file_meta[rel] = (local_f.stat().st_size, sha256_file(local_f))
                except AdbError:
                    pass

    # 2. Bulk-stream all UI/android/Hero*.unity3d + Atlas_Hero_Head.unity3d for previews
    ui_files = dir_cache.get("UI/android", [])
    ui_name_map = {f.lower(): f for f in ui_files}
    ui_preview_targets = [
        f"UI/android/{f}"
        for f in ui_files
        if UI_HERO_CARD_RE.match(f) or f.lower() == "atlas_hero_head.unity3d"
    ]
    ui_to_fetch = [
        rel
        for rel in ui_preview_targets
        if not (ui_cache_dir / rel).is_file() or (ui_cache_dir / rel).stat().st_size == 0
    ]
    if ui_to_fetch:
        print(f"[INFO] Streaming {len(ui_to_fetch)} kartu preview UI/android dari HP...", flush=True)
        stream_tar_file_list(
            adb, device, ui_to_fetch, ui_cache_dir, compute_sha=False, chunk_size=1500, label="UI"
        )

    # 3. Resolve numeric hero_id once per codename (from hero_*.unity3d container path)
    codename_hero_id: dict[str, int | None] = {}
    unique_entries: dict[str, HeroCatalogEntry] = {e.codename: e for e, _, _ in pack_plans}
    print(f"[INFO] Mendeteksi hero_id untuk {len(unique_entries)} codename...", flush=True)
    for cname, entry in unique_entries.items():
        if entry.hero_ids:
            codename_hero_id[cname] = min(entry.hero_ids)
            continue
        found_id: int | None = None
        for fname in entry.model_files[:4]:
            local_b = mirror_dir / "Art/android/h" / fname
            if local_b.is_file():
                # Inspect single file via extract_hero_id helper
                tmp_parent = local_b.parent
                try:
                    import UnityPy  # type: ignore[import-untyped]
                    from mlskinpatcher.preview import HERO_CONTAINER_ID_RE

                    env = UnityPy.load(str(local_b))
                    for obj in env.objects:
                        if obj.type.name == "AssetBundle":
                            data = obj.read()
                            for key, _ in getattr(data, "m_Container", []):
                                m = HERO_CONTAINER_ID_RE.search(str(key))
                                if m:
                                    found_id = int(m.group(1))
                                    break
                        if found_id is not None:
                            break
                except Exception:
                    pass
            if found_id is not None:
                break
        codename_hero_id[cname] = found_id

    # 4. Assemble each skin pack via hardlinks + extract previews in parallel
    print(f"[INFO] Menyusun {len(pack_plans)} folder skin pack & mengekstrak preview...", flush=True)
    sha_lookup = {k: v[1] for k, v in file_meta.items()}

    def build_one_pack(plan: tuple[HeroCatalogEntry, str, list[tuple[str, str]]]) -> dict[str, Any] | None:
        entry, slot, targets = plan
        available = [(r, d) for r, d in targets if r in file_meta and (mirror_dir / r).is_file()]
        if not available:
            return None

        folder_name = f"{entry.display_codename}_{slot}"
        pack_dir = out_root / folder_name
        pack_id = slugify(f"{entry.codename}_{slot}_android_3d")

        for rel, _ in available:
            link_or_copy(mirror_dir / rel, pack_dir / rel)

        out_png = pack_dir / "preview.png"
        hid = codename_hero_id.get(entry.codename)
        has_prev = resolve_ui_card_from_cache(ui_cache_dir, ui_name_map, hid, slot, out_png)
        if not has_prev:
            has_prev = extract_pack_preview(pack_dir, out_png, hero_id=hid) is not None

        preview_rel = "preview.png" if (has_prev and out_png.is_file()) else ""
        notes = (
            f"Pulled directly from Android MLBB ({device.package}) on {device.model or device.serial}. "
            f"Indexed with LingNEO-compatible sharded layout (Art/android/{{h,<letter>,zzp1_<letter>,zzp2_<letter>}})."
        )
        manifest_path, assets_list, total_bytes = write_pack_manifest(
            pack_dir,
            pack_id=pack_id,
            name=f"{entry.display_codename} - {slot} (Android 3D)",
            hero=entry.display_codename,
            skin=slot,
            targets_with_desc=available,
            device=device,
            notes=notes,
            preview_rel=preview_rel,
            precomputed_sha=sha_lookup,
            validate=False,
        )
        return {
            "pack_id": pack_id,
            "pack_dir": pack_dir,
            "folder_name": folder_name,
            "name": f"{entry.display_codename} - {slot} (Android 3D)",
            "hero": entry.display_codename,
            "codename": entry.codename,
            "skin": slot,
            "assets_list": assets_list,
            "total_bytes": total_bytes,
            "notes": notes,
            "has_preview": bool(preview_rel),
            "manifest": f"{folder_name}/manifest.json",
        }

    built_packs: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4))) as pool:
        futs = [pool.submit(build_one_pack, p) for p in pack_plans]
        for idx, fut in enumerate(as_completed(futs), start=1):
            res = fut.result()
            if res is not None:
                built_packs.append(res)
            if idx % 200 == 0 or idx == len(pack_plans):
                print(f"  [PACK] {idx}/{len(pack_plans)} selesai diproses...", flush=True)

    built_packs.sort(key=lambda x: x["pack_id"])
    with_prev = sum(1 for p in built_packs if p["has_preview"])
    print(f"[OK] Selesai menyusun {len(built_packs)} skin pack ({with_prev} memiliki preview.png).", flush=True)

    # 5. Update master heroes_index.json (merge with existing entries)
    index_path = out_root / "heroes_index.json"
    existing_master: dict[str, dict[str, Any]] = {}
    if index_path.is_file():
        try:
            old = json.loads(index_path.read_text(encoding="utf-8"))
            for item in old.get("entries", []):
                existing_master[item["pack_id"]] = item
        except (json.JSONDecodeError, KeyError):
            pass
    for p in built_packs:
        existing_master[p["pack_id"]] = {
            "pack_id": p["pack_id"],
            "hero": p["hero"],
            "codename": p["codename"],
            "skin": p["skin"],
            "asset_count": len(p["assets_list"]),
            "total_bytes": p["total_bytes"],
            "has_preview": p["has_preview"],
            "pack_relpath": p["folder_name"],
            "manifest": p["manifest"],
        }
    index_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "device": device.to_dict(),
                "entries": [existing_master[k] for k in sorted(existing_master)],
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"[OK] Master index disimpan: {index_path}", flush=True)

    # 6. Register all packs into SkinGlossary in ONE atomic batch commit via hardlinks
    if args.add_to_glossary:
        glossary = SkinGlossary(work_dir=Path(args.work))
        entries_map = glossary._load_index()
        author = f"ADB Pull ({device.model or device.serial})"
        for idx, p in enumerate(built_packs, start=1):
            register_pack_fast_to_glossary(
                glossary,
                entries_map,
                p["pack_dir"],
                pack_id=p["pack_id"],
                name=p["name"],
                hero=p["hero"],
                skin=p["skin"],
                assets_list=p["assets_list"],
                total_bytes=p["total_bytes"],
                notes=p["notes"],
                author=author,
            )
            if idx % 300 == 0 or idx == len(built_packs):
                print(f"  [GLOSSARY] {idx}/{len(built_packs)} pack diregistrasi...", flush=True)
        glossary._save_index(entries_map)
        print(
            f"[OK] Skin Glossary diperbarui: total {len(entries_map)} skin pack tersimpan di {glossary.index_path}",
            flush=True,
        )

    # Remove temporary caches (_ui_cache is temporary; _raw_mirror is kept only if needed -> remove both since packs & glossary have hardlinks!)
    if ui_cache_dir.exists():
        shutil.rmtree(ui_cache_dir, ignore_errors=True)
    if mirror_dir.exists():
        shutil.rmtree(mirror_dir, ignore_errors=True)

    return 0


def cmd_pull(args: argparse.Namespace) -> int:
    if not args.hero and not args.all_heroes:
        print("[ERR] Tentukan minimal satu --hero <codename> atau gunakan --all-heroes.", file=sys.stderr)
        return 1

    adb = AdbClient()
    device = select_device(adb, device_serial=args.device, package_override=args.package)
    print(f"[OK] Connected: {device.serial} ({device.model}) | {device.assets_dir}", flush=True)

    skin_filter = normalize_skin_filter(args.skin)
    bulk_mode = bool(args.all_heroes or skin_filter == "per-skin" or len(args.hero) > 3)

    if bulk_mode:
        print("[INFO] Memindai seluruh direktori shard Art/android & UI/android di HP...", flush=True)
        dir_cache = prefetch_all_art_dirs(adb, device)
    else:
        dir_cache = {}

    catalog = discover_heroes(adb, device, dir_cache=dir_cache if dir_cache else None)

    selected_entries: list[HeroCatalogEntry] = []
    if args.all_heroes:
        selected_entries = sorted(catalog.values(), key=lambda e: e.codename)
    else:
        for req in args.hero:
            key = req.strip().lower()
            if key in catalog:
                selected_entries.append(catalog[key])
            else:
                matches = [e for k, e in catalog.items() if key in k]
                if len(matches) == 1:
                    selected_entries.append(matches[0])
                elif matches:
                    cands = ", ".join(m.display_codename for m in matches[:10])
                    print(f"[ERR] Hero {req!r} ambigu. Kandidat: {cands}", file=sys.stderr)
                    return 1
                else:
                    print(f"[ERR] Hero {req!r} tidak ditemukan di Art/android/h/. Jalankan subcommand 'list' dulu.", file=sys.stderr)
                    return 1

    pack_plans: list[tuple[HeroCatalogEntry, str, list[tuple[str, str]]]] = []
    for entry in selected_entries:
        slots = sorted(entry.skin_slots) if skin_filter == "per-skin" else [skin_filter]
        for slot in slots:
            targets = collect_hero_targets(
                adb,
                device,
                entry,
                skin_filter=slot,
                include_vfx=not args.models_only,
                include_111=args.include_111,
                include_ui=args.include_ui,
                include_audio=args.include_audio,
                hero_id_override=args.hero_id if len(selected_entries) == 1 else None,
                heroshow_patterns=args.heroshow,
                extra_vfx_prefixes=args.extra_vfx_prefix,
                dir_cache=dir_cache,
            )
            if targets:
                pack_plans.append((entry, slot, targets))

    if args.dry_run:
        total_files = sum(len(t) for _, _, t in pack_plans)
        unique_files = len({r for _, _, t in pack_plans for r, _ in t})
        print(f"[DRY-RUN] {len(pack_plans)} skin pack(s), {total_files} total file ({unique_files} unik):")
        for entry, slot, targets in pack_plans[:20]:
            print(f"    {entry.display_codename}_{slot}: {len(targets)} file(s)")
        if len(pack_plans) > 20:
            print(f"    ... (+{len(pack_plans) - 20} skin pack lainnya)")
        return 0

    if bulk_mode and not args.no_tar:
        return _run_bulk_pull(adb, device, pack_plans, dir_cache, args)

    out_root = Path(args.out)
    master_index: list[dict[str, Any]] = []

    for entry, slot, targets in pack_plans:
        folder_name = f"{entry.display_codename}_{slot}"
        pack_dir = out_root / folder_name
        pack_id = slugify(f"{entry.codename}_{slot}_android_3d")

        print(f"[INFO] Menarik {len(targets)} file 3D untuk {entry.display_codename} ({slot}) -> {pack_dir} ...")
        rel_paths = [t[0] for t in targets]
        pulled, missing = pull_targets(
            adb,
            device,
            rel_paths,
            pack_dir,
            skip_existing=args.skip_existing,
            use_tar=not args.no_tar,
        )
        pulled_set = set(pulled)
        pulled_targets = [(r, d) for r, d in targets if r in pulled_set]

        if not pulled_targets:
            print(f"[ERR] Gagal menarik semua file untuk {entry.display_codename}.", file=sys.stderr)
            continue

        if "UI/android" not in dir_cache:
            dir_cache["UI/android"] = remote_list_dir(
                adb, device.serial, posixpath.join(device.assets_dir or "", "UI/android")
            )
        hid_hint = (
            args.hero_id
            if (len(selected_entries) == 1 and args.hero_id is not None)
            else (min(entry.hero_ids) if entry.hero_ids else None)
        )
        preview_rel = populate_pack_preview(
            adb,
            device,
            pack_dir,
            skin_filter=slot,
            hero_id_hint=hid_hint,
            ui_files_cache=dir_cache["UI/android"],
        )

        manifest_path, _, total_bytes = write_pack_manifest(
            pack_dir,
            pack_id=pack_id,
            name=f"{entry.display_codename} - {slot} (Android 3D Dump)",
            hero=entry.display_codename,
            skin=slot,
            targets_with_desc=pulled_targets,
            device=device,
            notes=(
                f"Pulled directly from Android MLBB ({device.package}) on {device.model or device.serial}. "
                f"Indexed with LingNEO-compatible sharded layout (Art/android/{{h,<letter>,zzp1_<letter>,zzp2_<letter>}})."
            ),
            preview_rel=preview_rel,
        )
        prev_msg = " | preview: preview.png" if preview_rel else ""
        print(
            f"[OK] {entry.display_codename} ({slot}): {len(pulled_targets)} file(s) "
            f"({total_bytes / (1024 * 1024):.2f} MB){prev_msg} | manifest: {manifest_path}"
        )
        if missing:
            print(f"[WARN] {len(missing)} file gagal ditarik: {missing[:5]}")

        if args.add_to_glossary:
            glossary = SkinGlossary(work_dir=Path(args.work))
            g_entry = glossary.add(pack_dir, overwrite=True)
            print(f"[OK] Ditambahkan ke Glossary: [{g_entry.pack_id}] {g_entry.hero} - {g_entry.skin}")

        master_index.append(
            {
                "pack_id": pack_id,
                "hero": entry.display_codename,
                "codename": entry.codename,
                "skin": slot,
                "asset_count": len(pulled_targets),
                "total_bytes": total_bytes,
                "pack_relpath": folder_name,
                "manifest": f"{folder_name}/manifest.json",
            }
        )

    if master_index:
        out_root.mkdir(parents=True, exist_ok=True)
        index_path = out_root / "heroes_index.json"
        existing_entries: dict[str, dict[str, Any]] = {}
        if index_path.is_file():
            try:
                old = json.loads(index_path.read_text(encoding="utf-8"))
                for item in old.get("entries", []):
                    existing_entries[item["pack_id"]] = item
            except (json.JSONDecodeError, KeyError):
                pass
        for item in master_index:
            existing_entries[item["pack_id"]] = item
        index_payload = {
            "schema_version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "device": device.to_dict(),
            "entries": [existing_entries[k] for k in sorted(existing_entries)],
        }
        index_path.write_text(
            json.dumps(index_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        print(f"[OK] Master index diperbarui: {index_path} ({len(existing_entries)} pack)")

    return 0


def cmd_pull_from_manifest(args: argparse.Namespace) -> int:
    """Pull the exact original Android files matching an existing skin manifest.json."""
    src_manifest_path = Path(args.manifest).resolve()
    if not src_manifest_path.is_file():
        print(f"[ERR] Manifest tidak ditemukan: {src_manifest_path}", file=sys.stderr)
        return 1

    raw = json.loads(src_manifest_path.read_text(encoding="utf-8"))
    raw_assets = raw.get("assets", [])
    if not raw_assets:
        print("[ERR] Manifest tidak berisi daftar assets.", file=sys.stderr)
        return 1

    adb = AdbClient()
    device = select_device(adb, device_serial=args.device, package_override=args.package)
    print(f"[OK] Connected: {device.serial} ({device.model}) | {device.assets_dir}")

    targets: list[tuple[str, str]] = []
    for item in raw_assets:
        t = str(item["target"]).replace("\\", "/")
        if args.only_3d and not t.startswith("Art/android/"):
            continue
        targets.append((t, f"Original Android asset matching {src_manifest_path.name} ({t})"))

    out_dir = Path(args.out)
    if args.dry_run:
        print(f"[DRY-RUN] Akan menarik {len(targets)} file sesuai {src_manifest_path.name} -> {out_dir}")
        for rel, _ in targets[:20]:
            print(f"    {rel}")
        if len(targets) > 20:
            print(f"    ... (+{len(targets) - 20} file lainnya)")
        return 0

    print(f"[INFO] Menarik {len(targets)} file original sesuai {src_manifest_path.name} -> {out_dir} ...")
    pulled, missing = pull_targets(
        adb,
        device,
        [t[0] for t in targets],
        out_dir,
        skip_existing=args.skip_existing,
        use_tar=not args.no_tar,
    )
    pulled_set = set(pulled)
    pulled_targets = [(r, d) for r, d in targets if r in pulled_set]

    hero = str(raw.get("hero", "UnknownHero"))
    skin = f"{raw.get('skin', 'Base')}_Original"
    pack_id = slugify(f"{raw.get('pack_id', hero)}_original_from_phone")
    preview_rel = populate_pack_preview(adb, device, out_dir, skin_filter="base")
    manifest_path, _, total_bytes = write_pack_manifest(
        out_dir,
        pack_id=pack_id,
        name=f"{hero} - Original Android Assets (mirrored from {src_manifest_path.parent.name})",
        hero=hero,
        skin=skin,
        targets_with_desc=pulled_targets,
        device=device,
        notes=f"Original Android assets pulled from {device.model or device.serial} mirroring {src_manifest_path.name}.",
        preview_rel=preview_rel,
    )
    print(
        f"[OK] Berhasil menarik {len(pulled_targets)}/{len(targets)} file "
        f"({total_bytes / (1024 * 1024):.2f} MB) | manifest: {manifest_path}"
    )
    if args.add_to_glossary:
        glossary = SkinGlossary(work_dir=Path(args.work))
        g_entry = glossary.add(out_dir, overwrite=True)
        print(f"[OK] Ditambahkan ke Glossary: [{g_entry.pack_id}] {g_entry.hero} - {g_entry.skin}")
    if missing:
        print(f"[WARN] {len(missing)} file tidak ada di HP / gagal ditarik:")
        for m in missing[:15]:
            print(f"    - {m}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pull_hero_3d.py",
        description="Tarik file 3D data hero Mobile Legends dari HP Android via ADB dengan index sama seperti LingNEO.",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_adb_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--device", default=None, help="Serial perangkat ADB (opsional jika hanya 1 HP terhubung)")
        p.add_argument("--package", default=None, help="Override nama paket MLBB (default auto-detect)")

    p_list = sub.add_parser("list", help="Daftar semua codename hero dan slot skin yang tersedia di HP")
    add_adb_args(p_list)
    p_list.add_argument("--search", default=None, help="Filter codename / hero ID (contoh: zeo, aamon, fanny)")
    p_list.add_argument("--out-catalog", default=None, help="Simpan daftar lengkap hero ke file JSON")

    p_pull = sub.add_parser("pull", help="Tarik file 3D hero (model + VFX) dari HP dan buat manifest.json")
    add_adb_args(p_pull)
    p_pull.add_argument("--hero", action="append", default=[], help="Codename hero di MLBB (bisa diulang, mis: --hero zeo --hero aamon)")
    p_pull.add_argument("--all-heroes", action="store_true", help="Tarik semua hero yang ditemukan di Art/android/h/")
    p_pull.add_argument(
        "--skin",
        default="base",
        help="Slot skin: base (default), skin01..skin99, all (gabung per hero), atau per-skin (pisah tiap skin jadi pack sendiri)",
    )
    p_pull.add_argument("--out", default="extracted_heroes", help="Folder output lokal (default: extracted_heroes)")
    p_pull.add_argument("--models-only", action="store_true", help="Hanya tarik model 3D di Art/android/h/ tanpa VFX")
    p_pull.add_argument("--include-111", action="store_true", help="Sertakan aset lobby/cityaction di Art/android/111/")
    p_pull.add_argument("--include-ui", action="store_true", help="Sertakan UI/android/Hero<id>*.unity3d (butuh hero ID)")
    p_pull.add_argument("--include-audio", action="store_true", help="Sertakan Audio/android/*.bnk (butuh hero ID)")
    p_pull.add_argument("--hero-id", type=int, default=None, help="Hero ID numerik untuk --include-ui / --include-audio (mis: 84 untuk Ling/zeo)")
    p_pull.add_argument("--heroshow", action="append", default=[], help="Sertakan stage heroshow_* tertentu (mis: --heroshow ip05)")
    p_pull.add_argument("--extra-vfx-prefix", action="append", default=[], help="Prefix VFX tambahan (mis: --extra-vfx-prefix newfrozen)")
    p_pull.add_argument("--skip-existing", action="store_true", help="Lewati file yang sudah ada di folder output")
    p_pull.add_argument("--no-tar", action="store_true", help="Paksa gunakan adb pull satu per satu tanpa streaming tar")
    p_pull.add_argument("--dry-run", action="store_true", help="Simulasi: tampilkan file yang akan ditarik tanpa mengunduh")
    p_pull.add_argument("--add-to-glossary", action="store_true", help="Langsung masukkan skin yang ditarik ke Skin Glossary mlpatcher")
    p_pull.add_argument("--work", default="work", help="Folder work mlpatcher untuk --add-to-glossary (default: work)")

    p_mir = sub.add_parser(
        "pull-from-manifest",
        help="Tarik file original dari HP dengan daftar target persis sama seperti manifest.json kustom (mis: skins/LingNEO/manifest.json)",
    )
    add_adb_args(p_mir)
    p_mir.add_argument("--manifest", required=True, help="Path ke manifest.json referensi (mis: skins/LingNEO/manifest.json)")
    p_mir.add_argument("--out", required=True, help="Folder output lokal")
    p_mir.add_argument("--only-3d", action="store_true", help="Hanya tarik file Art/android/ (.unity3d 3D & VFX)")
    p_mir.add_argument("--skip-existing", action="store_true", help="Lewati file yang sudah ada di folder output")
    p_mir.add_argument("--no-tar", action="store_true", help="Paksa gunakan adb pull satu per satu")
    p_mir.add_argument("--dry-run", action="store_true", help="Simulasi tanpa mengunduh")
    p_mir.add_argument("--add-to-glossary", action="store_true", help="Langsung masukkan hasil pull ke Skin Glossary mlpatcher")
    p_mir.add_argument("--work", default="work", help="Folder work mlpatcher untuk --add-to-glossary (default: work)")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.cmd == "list":
            return cmd_list(args)
        if args.cmd == "pull":
            return cmd_pull(args)
        if args.cmd == "pull-from-manifest":
            return cmd_pull_from_manifest(args)
        parser.error(f"Unknown command: {args.cmd}")
        return 2
    except AdbError as exc:
        print(f"[ERR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
