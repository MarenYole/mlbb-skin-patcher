"""Port Original Edras Yellow/Light Form (AoV 595_LiXin TongShuai / GuangMing) Wwise Audio into MLBB Ling (.2021.bnk).

v3.3.0 Upgrades:
  1. 100% Pure Yellow/Light-Form VO ONLY:
     Dynamically parses Hero_Lixin_Skin_C_VO.bnk's 34 SwitchCntr objects (FNV1("Light") vs FNV1("Dark")) and
     exclusively extracts the 48 pure Yellow/Light-Form WEMs (ZERO Dark/Red-Form voice lines!).
     Replaces show_vo_1841* with pure Light-Form signature line 128839363 (6.97s).
  2. Loud, Clear Wwise 2021 (ver=140) HIRC Volume Gain:
     Eliminates MLBB's negative attenuation (-7.0 / -7.5 / -3.0 / -8.0 dB on show_1841, -3/-4 dB on sfx_1841)
     and sets CAkSound AkPropID=0 (Volume) cleanly to +4.5 dB (show), +7.5 dB (sfx), and +9.0 dB (vo / show_vo).
  3. Bird & Golden Phoenix SFX Suite:
     Maps Ult, Skill 2 Dash, Wall-Dive, & Recall directly to AoV Edras's verified Golden Phoenix bird cries &
     wing swoops (141510370, 721081989, 265957443, 1610000043, 1610000031, 93743797, 117458111, 832142851, 3385586)
     AND preserves original Base Ling Cyan Finch bird-chirp SFX (from originals/Audio/android/sfx_1841.2021.bnk)
     on the exact Skill 1 wall-jump & perch events (793121943, 1110510111, 4266928384)!

Output Wwise .2021.bnk files are platform-identical for both Android (Audio/android/) and iOS (Audio/ios/).
"""
from __future__ import annotations

import struct
from pathlib import Path

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
AOV_SND_DIR = BASE / "source/files/Resources/1.64.1/Sound/Android"
MLBB_TMPL_DIR = BASE / "skins/LingNEO/Audio/android"
ORIG_LING_SFX = BASE / "work/backups/e3b7ef5/ling_neobeast_android/originals/Audio/android/sfx_1841.2021.bnk"
OUT_AUDIO_DIR = BASE / "skins/LingEdras/Audio/android"

# Verified Hero Show (Entrance / Hero Selection / Hero Viewer) mapping:
SHOW_SFX_MAP = {
    913345345: 248843027,   # 60.09s Lobby/Show BGM <- 129.87s Edras Shan Hai Hero Show Theme
    593144969: 1050357539,  # 5.50s Entrance Climax SFX <- 13.29s Edras Entrance Climax SFX
    743980514: 827593762,   # 4.41s Hero Select Entry SFX <- 23.14s Edras Hero Show Intro Soundscape
    176449887: 190016475,   # 4.10s Show Transition SFX <- 15.21s Edras Show Transition SFX
}

# Verified PURE YELLOW/LIGHT-FORM Entrance Voice Line (6.97s, confirmed inside FNV1("Light") switch, NOT Dark!)
SHOW_VO_WEM_ID = 128839363

# Explicit Event-Matched Golden Phoenix + Cyan Finch Bird SFX mapping for MLBB sfx_1841.2021.bnk
# Tuple: mlbb_wem_id -> ("aov" | "finch", source_wem_id)
EXPLICIT_SFX_MAP: dict[int, tuple[str, int]] = {
    # 1. Basic Attacks (Event 3678909971 Play_1841_Atk) -> AoV GuangMing Sword Slashes
    356352944: ("aov", 237180044),    # 1.11s GuangMing Basic Attack 1
    397465803: ("aov", 243657889),    # 1.06s GuangMing Basic Attack 2
    534129970: ("aov", 687870100),    # 1.03s GuangMing Basic Attack 3

    # 2. Long Recall / Aura / Ultimate -> AoV Golden Phoenix Bird Cries & Wings!
    260405855:  ("aov", 1610000031),  # 5.60s Recall -> 7.01s Golden Phoenix Recall Song & Cry
    1065420266: ("aov", 141510370),   # 4.69s Long Skill/Aura -> 3.65s Giant Golden Phoenix Wings & Cry
    759151714:  ("aov", 141510370),   # 3.46s Ev 4188005743 Ult Field -> 3.65s Golden Phoenix Ult Cry
    758501416:  ("aov", 265957443),   # 3.06s Ev 1717944134 Ult Slam -> 2.32s Golden Phoenix Slam Screech
    1055080113: ("aov", 721081989),   # 2.57s Ev 3615181368 Ult Launch -> 2.45s Soaring Golden Phoenix Cry

    # 3. Skill 2 Wall-Dive / Heavy Leap (Ev 401705581) -> 3 Distinct Golden Phoenix Bird Cries!
    270623463:  ("aov", 721081989),   # 2.45s Soaring Golden Phoenix Spirit Cry
    558497183:  ("aov", 265957443),   # 2.32s Golden Phoenix Screech Release
    1057857551: ("aov", 1610000043),  # 2.50s Golden Phoenix Takeoff Bird Cry

    # 4. Skill 1 Wall Jump (Ev 793121943) -> Authentic Base Ling Cyan Finch Bird Chirps!
    360956660:  ("finch", 75683127),  # 1.01s Base Ling Cyan Finch Bird-Chirp Wall Jump 1
    728295826:  ("finch", 422093294), # 0.87s Base Ling Cyan Finch Bird-Chirp Wall Jump 2
    933759238:  ("finch", 693930721), # 0.92s Base Ling Cyan Finch Bird-Chirp Wall Jump 3

    # 5. Skill 2 Ground Dash (Ev 1459300638) -> AoV GuangMing Phoenix Swoop Sword Waves!
    440167747:  ("aov", 93743797),    # 1.77s GuangMing Skill B Phoenix Swoop 1
    683075489:  ("aov", 117458111),   # 1.77s GuangMing Skill B Phoenix Swoop 2
    699377150:  ("aov", 832142851),   # 1.77s GuangMing Skill B Phoenix Swoop 3

    # 6. Ult Sword Land / Pickup / Charge / Perch -> Phoenix Takeoff & Finch Chimes!
    333028872:  ("aov", 1610000043),  # Ev 953304639  -> 2.50s Golden Phoenix Takeoff Cry
    619972259:  ("aov", 3385586),     # Ev 2828742701 -> 1.92s Golden Phoenix Wing Burst Release
    75829839:   ("aov", 256594008),   # Ev 3659906875 -> 2.17s Golden Phoenix Ult Impact
    743002687:  ("aov", 1610000052),  # Ev 2756652058 -> 1.33s Golden Phoenix Flourish
    265664472:  ("finch", 449661879), # Ev 1110510111 -> 1.42s Base Ling Cyan Finch Bird Resonance

    # 7. Quick Perch / Crit / Step (Ev 4266928384) -> Crisp Cyan Finch Bird Chirps!
    204938452:  ("finch", 196784431), # 0.52s Cyan Finch Chirp 1
    315296249:  ("finch", 677967519), # 0.43s Cyan Finch Chirp 2
    816687733:  ("finch", 897486254), # 0.44s Cyan Finch Chirp 3

    # 8. Skill & Attack Hit Impacts -> Crisp GuangMing Light-Form Hits!
    66805740:   ("aov", 498628378),   # Ev 287949595 Atk Hit 1
    1053011720: ("aov", 503079170),   # Ev 287949595 Atk Hit 2
    1053401512: ("aov", 505812483),   # Ev 287949595 Atk Hit 3
    185173857:  ("aov", 688153543),   # Ev 2755366024 Skill Hit 1
    727600900:  ("aov", 684564098),   # Ev 2755366024 Skill Hit 2
    971178528:  ("aov", 1048123676),  # Ev 2755366024 Skill Hit 3
    451730727:  ("aov", 430431729),   # Ev 3205367457 Crit/Heavy Hit 1
    560079782:  ("aov", 437879488),   # Ev 3205367457 Crit/Heavy Hit 2
    746512221:  ("aov", 447818299),   # Ev 3205367457 Crit/Heavy Hit 3
}

# Fallback Light SFX pool (only used if a template ever has an unlisted WEM ID)
FALLBACK_LIGHT_SFX = [141510370, 721081989, 265957443, 1610000043, 93743797, 3385586, 688153543, 540567082]


def fnv1_32(s: str) -> int:
    h = 2166136261
    for b in s.lower().encode("utf-8"):
        h = ((h * 16777619) ^ b) & 0xFFFFFFFF
    return h


def read_wem_duration(wb: bytes) -> float:
    fi = wb.find(b"fmt ")
    if fi != -1 and fi + 20 <= len(wb):
        _, _, _, abps = struct.unpack_from("<HHII", wb, fi + 8)
        if abps > 0:
            return len(wb) / abps
    return 0.0


def extract_bnk_wems(path: Path) -> dict[int, tuple[bytes, float]]:
    """Extract {wem_id: (raw_wem_bytes, approx_duration_sec)} from a Wwise .bnk."""
    data = path.read_bytes()
    off = 0
    didx: list[tuple[int, int, int]] = []
    blob = b""
    while off + 8 <= len(data):
        tag = data[off:off + 4]
        sz = struct.unpack_from("<I", data, off + 4)[0]
        body = data[off + 8:off + 8 + sz]
        if tag == b"DIDX":
            for i in range(0, len(body), 12):
                didx.append(struct.unpack_from("<III", body, i))
        elif tag == b"DATA":
            blob = body
        off += 8 + sz
    out: dict[int, tuple[bytes, float]] = {}
    for wid, woff, wsz in didx:
        if wsz > 0:
            wb = blob[woff:woff + wsz]
            out[wid] = (wb, read_wem_duration(wb))
    return out


def _skip_node_base_to_cprops(ob: bytes, start_off: int, ver: int) -> int:
    """Walk Wwise NodeBaseParams (ver 128..140) from bIsOverrideParentFX to cProps offset."""
    off = start_off
    off += 1  # bIsOverrideParentFX
    u_num_fx = ob[off]
    off += 1
    if u_num_fx > 0:
        off += 1 + 7 * u_num_fx  # bitsFXBypass(1) + uNumFx*(uFXIndex+fxID+bIsShareSet+bIsRendered)
    if ver >= 136:
        off += 1  # bIsOverrideParentMetadata
        u_num_meta = ob[off]
        off += 1
        if u_num_meta > 0:
            off += 7 * u_num_meta
    off += 1 + 4 + 4 + 1  # bOverrideAttachmentParams + OverrideBusId + DirectParentID + byBitVector
    return off


def extract_pure_light_vo_wems(vo_bnk_path: Path) -> set[int]:
    """Decode Hero_Lixin_Skin_C_VO.bnk SwitchCntr graph and return ONLY pure Yellow/Light-Form WEM IDs
    (FNV1('Light') subtree minus FNV1('Dark') subtree — strictly ZERO Dark/Red-Form voice lines!).
    """
    data = vo_bnk_path.read_bytes()
    ver = struct.unpack_from("<I", data, 8)[0]
    off = 0
    hirc = b""
    while off + 8 <= len(data):
        tag = data[off:off + 4]
        sz = struct.unpack_from("<I", data, off + 4)[0]
        if tag == b"HIRC":
            hirc = data[off + 8:off + 8 + sz]
            break
        off += 8 + sz
    assert hirc, f"No HIRC in {vo_bnk_path}"

    objs: dict[int, tuple[int, bytes]] = {}
    cnt = struct.unpack_from("<I", hirc, 0)[0]
    hp = 4
    for _ in range(cnt):
        ht = hirc[hp]
        hsz = struct.unpack_from("<I", hirc, hp + 1)[0]
        ob = hirc[hp + 5:hp + 5 + hsz]
        oid = struct.unpack_from("<I", ob, 0)[0]
        objs[oid] = (ht, ob)
        hp += 5 + hsz

    sound_to_wem: dict[int, int] = {}
    parent_to_children: dict[int, list[int]] = {}
    for oid, (ht, ob) in objs.items():
        if ht == 2 and len(ob) >= 17:
            sound_to_wem[oid] = struct.unpack_from("<I", ob, 9)[0]
        if ht in (2, 5, 6, 7, 9):
            c_off = _skip_node_base_to_cprops(ob, 18 if ht == 2 else 4, ver)
            dpid = struct.unpack_from("<I", ob, c_off - 5)[0]
            parent_to_children.setdefault(dpid, []).append(oid)

    h_light = fnv1_32("Light")
    h_dark = fnv1_32("Dark")
    light_roots: set[int] = set()
    dark_roots: set[int] = set()
    for oid, (ht, ob) in objs.items():
        if ht != 6:
            continue
        for sw_id, target in ((h_light, light_roots), (h_dark, dark_roots)):
            needle = struct.pack("<I", sw_id)
            pos = 0
            while True:
                idx = ob.find(needle, pos)
                if idx == -1 or idx + 8 > len(ob):
                    break
                n_items = struct.unpack_from("<I", ob, idx + 4)[0]
                if 1 <= n_items <= 32 and idx + 8 + 4 * n_items <= len(ob):
                    cand = [struct.unpack_from("<I", ob, idx + 8 + 4 * k)[0] for k in range(n_items)]
                    if all(c in objs for c in cand):
                        target.update(cand)
                pos = idx + 4

    def _collect_down(roots: set[int]) -> set[int]:
        wems: set[int] = set()
        seen: set[int] = set()
        stack = list(roots)
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            if n in sound_to_wem:
                wems.add(sound_to_wem[n])
            stack.extend(parent_to_children.get(n, []))
        return wems

    light_wems = _collect_down(light_roots)
    dark_wems = _collect_down(dark_roots)
    pure_light = light_wems - dark_wems
    assert len(pure_light) >= 45, f"Expected >=45 pure Light VO WEMs, got {len(pure_light)}"
    assert SHOW_VO_WEM_ID in pure_light, f"SHOW_VO_WEM_ID {SHOW_VO_WEM_ID} is NOT in pure Light VO set!"
    assert 595097 not in pure_light, "Dark-Form WEM 595097 must never appear in Light VO set!"
    return pure_light


def _set_sound_volume_db(ob: bytes, gain_db: float) -> bytes:
    """Set or insert Wwise 140 AkPropID=0 (Volume dB) on a CAkSound (ht=2) HIRC body cleanly."""
    c_off = _skip_node_base_to_cprops(ob, 18, 140)
    c_props = ob[c_off]
    pids = list(ob[c_off + 1:c_off + 1 + c_props])
    vals_off = c_off + 1 + c_props
    tail_off = vals_off + 4 * c_props
    pvals = [struct.unpack_from("<f", ob, vals_off + 4 * i)[0] for i in range(c_props)]

    if 0 in pids:
        idx = pids.index(0)
        pvals[idx] = float(gain_db)
    else:
        # Insert prop_id=0 at index 0 so pID[] remains strictly sorted ascending!
        pids.insert(0, 0)
        pvals.insert(0, float(gain_db))

    new_bundle = bytearray([len(pids)])
    new_bundle.extend(pids)
    for v in pvals:
        new_bundle.extend(struct.pack("<f", v))
    return ob[:c_off] + bytes(new_bundle) + ob[tail_off:]


def patch_mlbb_bnk(
    tmpl_path: Path,
    out_path: Path,
    wid_to_new_bytes: dict[int, bytes],
    volume_db: float | None = None,
) -> int:
    """Surgically replace WEM payloads & apply clean Wwise 2021 CAkSound Volume gain while preserving BKHD & HIRC graph 100%."""
    data = tmpl_path.read_bytes()
    sections: list[tuple[bytes, bytes]] = []
    off = 0
    while off + 8 <= len(data):
        tag = data[off:off + 4]
        sz = struct.unpack_from("<I", data, off + 4)[0]
        body = data[off + 8:off + 8 + sz]
        sections.append((tag, body))
        off += 8 + sz

    didx_raw = next(b for t, b in sections if t == b"DIDX")
    data_raw = next(b for t, b in sections if t == b"DATA")
    didx_entries = [struct.unpack_from("<III", didx_raw, i) for i in range(0, len(didx_raw), 12)]

    # Rebuild 16-byte aligned DATA + updated DIDX (preserving wsz==0 sentinel entries verbatim!)
    new_didx = bytearray()
    new_data = bytearray()
    new_sizes: dict[int, int] = {}
    replaced_cnt = 0

    for wid, woff, wsz in didx_entries:
        if wsz == 0:
            new_didx.extend(struct.pack("<III", wid, woff, 0))
            new_sizes[wid] = 0
            continue
        if wid in wid_to_new_bytes:
            wb = wid_to_new_bytes[wid]
            replaced_cnt += 1
        else:
            wb = data_raw[woff:woff + wsz]
        rem = len(new_data) % 16
        if rem != 0:
            new_data.extend(b"\x00" * (16 - rem))
        cur_off = len(new_data)
        new_data.extend(wb)
        new_didx.extend(struct.pack("<III", wid, cur_off, len(wb)))
        new_sizes[wid] = len(wb)

    # Rebuild HIRC: update CAkSound (type 2) uInMemoryMediaSize AND apply clean Volume gain_db!
    out_sections: list[tuple[bytes, bytes]] = []
    for tag, body in sections:
        if tag == b"DIDX":
            out_sections.append((tag, bytes(new_didx)))
        elif tag == b"DATA":
            out_sections.append((tag, bytes(new_data)))
        elif tag == b"HIRC":
            cnt = struct.unpack_from("<I", body, 0)[0]
            new_hirc = bytearray(struct.pack("<I", cnt))
            hp = 4
            for _ in range(cnt):
                ht = body[hp]
                hsz = struct.unpack_from("<I", body, hp + 1)[0]
                ob = bytearray(body[hp + 5:hp + 5 + hsz])
                if ht == 2 and hsz >= 17:
                    wid = struct.unpack_from("<I", ob, 9)[0]
                    if wid in new_sizes and new_sizes[wid] > 0:
                        struct.pack_into("<I", ob, 13, new_sizes[wid])
                    if volume_db is not None:
                        ob = bytearray(_set_sound_volume_db(bytes(ob), volume_db))
                new_hirc.append(ht)
                new_hirc.extend(struct.pack("<I", len(ob)))
                new_hirc.extend(ob)
                hp += 5 + hsz
            out_sections.append((tag, bytes(new_hirc)))
        else:
            out_sections.append((tag, body))

    out_buf = bytearray()
    for tag, body in out_sections:
        out_buf.extend(tag)
        out_buf.extend(struct.pack("<I", len(body)))
        out_buf.extend(body)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(bytes(out_buf))
    return replaced_cnt


def verify_bnk(path: Path, expected_vol_db: float | None = None) -> tuple[int, int]:
    """Strict binary verification of rebuilt MLBB Wwise 2021 .bnk (headers, WEM codecs, HIRC sizes & Volume)."""
    data = path.read_bytes()
    off = 0
    ver = 0
    didx: dict[int, tuple[int, int]] = {}
    blob = b""
    hirc = b""
    while off + 8 <= len(data):
        tag = data[off:off + 4]
        sz = struct.unpack_from("<I", data, off + 4)[0]
        assert off + 8 + sz <= len(data), f"Truncated section {tag} in {path.name}"
        body = data[off + 8:off + 8 + sz]
        if tag == b"BKHD":
            ver = struct.unpack_from("<I", body, 0)[0]
        elif tag == b"DIDX":
            for i in range(0, len(body), 12):
                wid, woff, wsz = struct.unpack_from("<III", body, i)
                didx[wid] = (woff, wsz)
        elif tag == b"DATA":
            blob = body
        elif tag == b"HIRC":
            hirc = body
        off += 8 + sz
    assert off == len(data), f"Trailing bytes in {path.name}"
    assert ver == 140, f"Wrong BKHD version {ver} in {path.name} (expected 140)"

    active_wems = 0
    for wid, (woff, wsz) in didx.items():
        if wsz == 0:
            continue
        active_wems += 1
        assert woff % 16 == 0, f"Unaligned WEM {wid} offset {woff} in {path.name}"
        assert woff + wsz <= len(blob), f"WEM {wid} out of DATA bounds in {path.name}"
        wb = blob[woff:woff + wsz]
        assert wb[:4] == b"RIFF" and wb[8:12] == b"WAVE", f"Invalid RIFF/WAVE on WEM {wid} in {path.name}"
        fi = wb.find(b"fmt ")
        assert fi != -1, f"Missing fmt chunk on WEM {wid} in {path.name}"
        fmt_tag = struct.unpack_from("<H", wb, fi + 8)[0]
        assert fmt_tag == 0xFFFF, f"Unexpected codec 0x{fmt_tag:04X} on WEM {wid} in {path.name}"

    cnt = struct.unpack_from("<I", hirc, 0)[0]
    hp = 4
    sound_cnt = 0
    for _ in range(cnt):
        ht = hirc[hp]
        hsz = struct.unpack_from("<I", hirc, hp + 1)[0]
        ob = hirc[hp + 5:hp + 5 + hsz]
        if ht == 2:
            wid = struct.unpack_from("<I", ob, 9)[0]
            wsz = struct.unpack_from("<I", ob, 13)[0]
            assert wid in didx and didx[wid][1] == wsz, f"HIRC CAkSound {wid} size mismatch ({wsz} vs {didx.get(wid)}) in {path.name}"
            if expected_vol_db is not None:
                c_off = _skip_node_base_to_cprops(ob, 18, 140)
                c_props = ob[c_off]
                pids = list(ob[c_off + 1:c_off + 1 + c_props])
                assert 0 in pids, f"Missing Volume prop 0 on CAkSound in {path.name}"
                idx0 = pids.index(0)
                v0 = struct.unpack_from("<f", ob, c_off + 1 + c_props + 4 * idx0)[0]
                assert abs(v0 - expected_vol_db) < 1e-3, f"Wrong Volume {v0} vs {expected_vol_db} in {path.name}"
            sound_cnt += 1
        hp += 5 + hsz
    assert hp == len(hirc), f"HIRC walk ended at {hp} != {len(hirc)} in {path.name}"
    return active_wems, sound_cnt


def main():
    print("=== Porting Pure Yellow/Light-Form Edras VO + Bird/Phoenix SFX + Volume Boost (v3.3.0) ===")
    aov_show = extract_bnk_wems(AOV_SND_DIR / "Hero_Lixin_Skin_C_Show.bnk")
    aov_sfx = extract_bnk_wems(AOV_SND_DIR / "Hero_Lixin_Skin_C_SFX.bnk")
    aov_vo = extract_bnk_wems(AOV_SND_DIR / "Hero_Lixin_Skin_C_VO.bnk")
    finch_sfx = extract_bnk_wems(ORIG_LING_SFX)
    pure_light_vo_ids = extract_pure_light_vo_wems(AOV_SND_DIR / "Hero_Lixin_Skin_C_VO.bnk")
    print(f"  Loaded AoV WEMs: Show={len(aov_show)}, SFX={len(aov_sfx)}, Pure Light VO={len(pure_light_vo_ids)} (0 Dark!), Cyan Finch SFX={len(finch_sfx)}")

    # Pure Yellow/Light-Form VO pool sorted descending by duration (strictly 0 Dark Form lines!)
    light_vo_pool = sorted(
        [wid for wid in pure_light_vo_ids if wid in aov_vo and 0.9 <= aov_vo[wid][1] <= 7.5],
        key=lambda w: -aov_vo[w][1],
    )
    print(f"  Curated Pure Light VO pool: {len(light_vo_pool)} lines (Show VO={SHOW_VO_WEM_ID}, {aov_vo[SHOW_VO_WEM_ID][1]:.2f}s)")

    total_banks = 0
    total_replaced = 0

    for src in sorted(MLBB_TMPL_DIR.glob("*.bnk")):
        dst = OUT_AUDIO_DIR / src.name
        ml_wems = extract_bnk_wems(src)
        replace_map: dict[int, bytes] = {}
        gain_db: float = 7.5

        if src.name == "show_1841.2021.bnk":
            gain_db = 4.5  # Replaces -7/-7.5/-3/-8 dB attenuation -> +7.5 to +12.5 dB louder!
            for ml_wid, aov_wid in SHOW_SFX_MAP.items():
                if ml_wid in ml_wems and aov_wid in aov_show:
                    replace_map[ml_wid] = aov_show[aov_wid][0]

        elif src.name.startswith("show_vo_1841"):
            gain_db = 9.0  # Pure Light-Form Hero Viewer & Hero Select entrance voice (+9.0 dB!)
            for ml_wid in ml_wems:
                replace_map[ml_wid] = aov_vo[SHOW_VO_WEM_ID][0]

        elif src.name == "sfx_1841.2021.bnk":
            gain_db = 7.5  # Golden Phoenix Cries + Cyan Finch Wall-Jump Bird Chirps (+7.5 dB!)
            fb_idx = 0
            for ml_wid in ml_wems:
                if ml_wid in EXPLICIT_SFX_MAP:
                    src_kind, src_wid = EXPLICIT_SFX_MAP[ml_wid]
                    if src_kind == "finch" and src_wid in finch_sfx:
                        replace_map[ml_wid] = finch_sfx[src_wid][0]
                    elif src_wid in aov_sfx:
                        replace_map[ml_wid] = aov_sfx[src_wid][0]
                else:
                    fwid = FALLBACK_LIGHT_SFX[fb_idx % len(FALLBACK_LIGHT_SFX)]
                    replace_map[ml_wid] = aov_sfx[fwid][0]
                    fb_idx += 1

        elif src.name.startswith("vo_1841"):
            gain_db = 9.0  # 100% Pure Yellow/Light-Form Battle VO across ALL 9 languages (+9.0 dB!)
            ml_sorted = sorted(ml_wems.keys(), key=lambda w: -ml_wems[w][1])
            for idx, ml_wid in enumerate(ml_sorted):
                src_idx = min(len(light_vo_pool) - 1, int(round(idx * (len(light_vo_pool) - 1) / max(1, len(ml_sorted) - 1))))
                replace_map[ml_wid] = aov_vo[light_vo_pool[src_idx]][0]

        rep = patch_mlbb_bnk(src, dst, replace_map, volume_db=gain_db)
        act, snds = verify_bnk(dst, expected_vol_db=gain_db)
        total_banks += 1
        total_replaced += rep
        print(f"  [PORTED BNK] {dst.name:<28} ({dst.stat().st_size//1024:>4} KB, rep={rep:>2}/{act:>2}, vol=+{gain_db:.1f}dB, HIRC={snds:>2}, OK)")

    print(f"\nVERIFIED ALL {total_banks} Pure Light-Form Edras Wwise 2021 audio banks ({total_replaced} WEM payloads, 0 Dark VO, 0 errors).")


if __name__ == "__main__":
    main()
