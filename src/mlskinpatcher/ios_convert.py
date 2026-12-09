"""Generic Android -> iPhone / iOS Metal MLBB Skin Pack Auto-Converter.

Converts any validated Android MLBB skin pack (or batch / role group of packs) into
native iPhone / iOS Metal Unity 2019.4.33f1 bundles and a ready-to-install ZIP archive:
  1. Optional automatic skinNN -> base-slot retargeting (reuses mlskinpatcher.retarget).
  2. Sets SerializedFile.target_platform = BuildTarget.iOS (9) on every .unity3d bundle.
  3. Remaps MLBB Android ShaderVariants CABs -> verified native MLBB iOS ShaderVariants CABs.
  4. Rewrites AssetBundle m_Name & m_AssetBundleName from /android/ -> /ios/.
  5. Auto-transcodes Android-only textures (ETC_RGB4 / DXT / Crunched) to Metal-native ETC2_RGBA8.
  6. Assigns deterministic unique iOS CAB hashes and syncs .resS stream references cleanly.
  7. Copies Wwise .bnk audio and other non-Unity3D assets into their /ios/ paths.
  8. Runs strict iOS binary verification and exports a ZIP extractable into Documents/dragon2017/assets/.
"""

from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import os
import posixpath
import re
import shutil
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import UnityPy
from PIL import Image
from UnityPy.enums import BuildTarget, TextureFormat
from UnityPy.export import Texture2DConverter

from mlskinpatcher.patcher import load_and_validate_pack, sha256_file
from mlskinpatcher.retarget import prepare_retargeted_packs

LogFn = Callable[[str, str], None]

# Verified 1:1 MLBB Android -> iOS ShaderVariants CAB table
ANDROID_TO_IOS_CABS: dict[str, str] = {
    "cab-f2f459222c9238e5954e6e42f2874ba6": "cab-c51a95c1f896c430e497cc777a3c7df1",  # VFX / UI / Shadow
    "cab-5f26fc3129a78f73abb063d831f1b182": "cab-1e47521cacd95ab7d22feb2afed22e90",  # Hero PBR / Lobby / Card
    "cab-7b2a9984cf339e2f66d7322b293afc6b": "cab-a587695b23aa646b1c0da24e6e8afd8c",  # Hero Secondary
}

# Formats NOT supported natively on iOS Metal -> auto-transcode cleanly to ETC2_RGBA8 (47)
IOS_UNSUPPORTED_TEX_FMTS: frozenset[int] = frozenset({10, 12, 28, 29, 34, 64, 65})

IOS_INSTALL_TARGET = "/var/mobile/Containers/Data/Application/<MLBB-UUID>/Documents/dragon2017/assets/"

_ANDROID_SEGMENT_RE = re.compile(r"/android/", re.IGNORECASE)


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "ios_pack"


def android_target_to_ios(target: str) -> str:
    """Convert an Android relative asset target path to its MLBB iOS equivalent."""
    norm = posixpath.normpath(target.replace("\\", "/")).lstrip("/")
    return _ANDROID_SEGMENT_RE.sub("/ios/", norm)


def _rewrite_ab_to_ios(name: str) -> str:
    s = name
    s = re.sub(r"assets/res_version/android/art/android/", "assets/res_version/ios/art/ios/", s, flags=re.IGNORECASE)
    s = re.sub(r"assets/res_version/android/ui/android/", "assets/res_version/ios/ui/ios/", s, flags=re.IGNORECASE)
    s = re.sub(r"assets/streamingassets/ui/android/", "assets/streamingassets/ui/ios/", s, flags=re.IGNORECASE)
    s = _ANDROID_SEGMENT_RE.sub("/ios/", s)
    return s


def build_unity2019_texture_tt(
    tmpl_tex_tt: dict[str, Any],
    name: str,
    pil_img: Image.Image,
    target_format: TextureFormat = TextureFormat.ETC2_RGBA8,
    color_space: int = 1,
    aniso: int = 4,
    generate_mipmaps: bool = False,
) -> dict[str, Any]:
    """Build a hardware-compressed ETC2 (or RGBA32 fallback) Unity 2019 Texture2D typetree."""
    tt = copy.deepcopy(tmpl_tex_tt)
    rgba = pil_img.convert("RGBA")
    w, h = rgba.size

    mip_count = 1
    filter_mode = 1
    if w <= 32 and h <= 32:
        raw = rgba.transpose(Image.FLIP_TOP_BOTTOM).tobytes()
        fmt_int = int(TextureFormat.RGBA32)
    else:
        try:
            if generate_mipmaps:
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
                filter_mode = 2
            else:
                raw, enc_fmt = Texture2DConverter.image_to_texture2d(rgba, target_format, flip=True)
                fmt_int = int(enc_fmt)
        except Exception:
            # Safe Metal-native fallback for non-standard dimensions
            raw = rgba.transpose(Image.FLIP_TOP_BOTTOM).tobytes()
            fmt_int = int(TextureFormat.RGBA32)
            mip_count = 1
            filter_mode = 1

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
    if isinstance(tt.get("m_TextureSettings"), dict):
        tt["m_TextureSettings"]["m_FilterMode"] = filter_mode
        tt["m_TextureSettings"]["m_Aniso"] = aniso
    tt["image data"] = raw
    tt["m_StreamData"] = {"offset": 0, "size": 0, "path": ""}
    return tt


def verify_ios_bundle(path: Path) -> str:
    """Strict iOS binary verification; returns the bundle's CAB name on success."""
    env = UnityPy.load(str(path))
    if not env.files:
        raise ValueError(f"{path.name}: failed to load UnityFS bundle.")
    bf = next(iter(env.files.values()))
    sfs = [f for f in bf.files.values() if hasattr(f, "objects")]
    if not sfs:
        raise ValueError(f"{path.name}: no SerializedFile found inside bundle.")
    sf = sfs[0]

    if sf.target_platform != BuildTarget.iOS:
        raise ValueError(f"{path.name}: expected BuildTarget.iOS (9), got {sf.target_platform}")

    for ex in sf.externals:
        low = ex.path.lower()
        for a_cab in ANDROID_TO_IOS_CABS:
            if a_cab in low:
                raise ValueError(f"{path.name}: unmapped Android ShaderVariants CAB {a_cab} in {ex.path}")

    pids = set(sf.objects.keys())
    for o in sf.objects.values():
        if o.type.name == "AssetBundle":
            ab = o.read_typetree()
            if "/android/" in str(ab.get("m_Name", "")).lower():
                raise ValueError(f"{path.name}: stale /android/ m_Name {ab.get('m_Name')!r}")
            if "/android/" in str(ab.get("m_AssetBundleName", "")).lower():
                raise ValueError(f"{path.name}: stale /android/ m_AssetBundleName {ab.get('m_AssetBundleName')!r}")
            for pp in ab.get("m_PreloadTable", []):
                if pp.get("m_FileID") == 0 and pp.get("m_PathID", 0) != 0:
                    if pp["m_PathID"] not in pids:
                        raise ValueError(f"{path.name}: dangling preload PathID {pp['m_PathID']}")
        elif o.type.name == "Texture2D":
            tt = o.read_typetree()
            fmt = int(tt.get("m_TextureFormat", 0))
            if fmt in IOS_UNSUPPORTED_TEX_FMTS:
                raise ValueError(f"{path.name}: iOS-unsupported TextureFormat {fmt} on {tt.get('m_Name')!r}")
            sd = tt.get("m_StreamData", {})
            if sd.get("size", 0) == 0:
                img_data = tt.get("image data", b"")
                comp_size = int(tt.get("m_CompleteImageSize", 0))
                if comp_size <= 0 or len(img_data) != comp_size:
                    raise ValueError(f"{path.name}: invalid inline Texture2D data on {tt.get('m_Name')!r}")
            else:
                ress = str(sd.get("path", "")).split("/")[-1]
                if ress and ress not in bf.files:
                    raise ValueError(f"{path.name}: missing .resS file {ress!r}")

    cab = next((k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS")), "")
    return cab


def convert_unity3d_to_ios(
    src_path: Path,
    dst_path: Path,
    *,
    cab_seed: str,
    verify: bool = True,
) -> dict[str, Any]:
    """Convert a single Android UnityFS .unity3d bundle into an iOS Metal .unity3d bundle."""
    env = UnityPy.load(str(src_path))
    if not env.files:
        raise ValueError(f"{src_path.name}: not a valid UnityFS bundle.")
    bf = next(iter(env.files.values()))
    sfs = [f for f in bf.files.values() if hasattr(f, "objects")]
    if not sfs:
        raise ValueError(f"{src_path.name}: bundle contains no SerializedFile.")
    sf = sfs[0]

    # 1. Target platform -> BuildTarget.iOS (9)
    sf.target_platform = BuildTarget.iOS
    sf._m_target_platform = int(BuildTarget.iOS)

    # 2. Remap Android ShaderVariants CABs -> verified native iOS ShaderVariants CABs
    remapped_exts = 0
    for ex in sf.externals:
        low = ex.path.lower()
        for a_cab, i_cab in ANDROID_TO_IOS_CABS.items():
            if a_cab in low:
                ex.path = re.sub(re.escape(a_cab), i_cab, ex.path, flags=re.IGNORECASE)
                remapped_exts += 1
                break

    # 3. Rewrite AssetBundle m_Name & m_AssetBundleName from /android/ -> /ios/
    for o in sf.objects.values():
        if o.type.name == "AssetBundle":
            tt = o.read_typetree()
            changed = False
            if tt.get("m_Name"):
                new_name = _rewrite_ab_to_ios(str(tt["m_Name"]))
                if new_name != tt["m_Name"]:
                    tt["m_Name"] = new_name
                    changed = True
            if tt.get("m_AssetBundleName"):
                new_ab = _rewrite_ab_to_ios(str(tt["m_AssetBundleName"]))
                if new_ab != tt["m_AssetBundleName"]:
                    tt["m_AssetBundleName"] = new_ab
                    changed = True
            if changed:
                o.save_typetree(tt)

    # 4. Auto-transcode Android-only Texture2D formats -> Metal-native ETC2_RGBA8
    transcoded_pids: set[int] = set()
    for pid, o in sf.objects.items():
        if o.type.name != "Texture2D":
            continue
        tt = o.read_typetree()
        fmt = int(tt.get("m_TextureFormat", 0))
        if fmt in IOS_UNSUPPORTED_TEX_FMTS:
            im = o.read().image.convert("RGBA")
            has_mips = int(tt.get("m_MipCount", 1)) > 1
            tex_settings = tt.get("m_TextureSettings") or {}
            new_tt = build_unity2019_texture_tt(
                tt,
                str(tt.get("m_Name", "")),
                im,
                TextureFormat.ETC2_RGBA8,
                color_space=int(tt.get("m_ColorSpace", 1)),
                aniso=int(tex_settings.get("m_Aniso", 2)),
                generate_mipmaps=has_mips,
            )
            o.save_typetree(new_tt)
            transcoded_pids.add(pid)

    # 5. Deterministic unique iOS CAB hash + .resS reference synchronization
    new_cab = "CAB-" + hashlib.md5(f"mlskinpatcher_ios_{cab_seed}".encode("utf-8")).hexdigest()
    old_cab = next((k for k in bf.files.keys() if k.startswith("CAB-") and not k.endswith(".resS")), None)
    if old_cab and old_cab != new_cab:
        bf.files[new_cab] = bf.files.pop(old_cab)
        for rk in list(bf.files.keys()):
            if rk.endswith(".resS") and old_cab in rk:
                still_needed = False
                for pid, o in sf.objects.items():
                    if pid in transcoded_pids or o.type.name != "Texture2D":
                        continue
                    sd = o.read_typetree().get("m_StreamData", {})
                    if sd.get("size", 0) > 0 and old_cab in str(sd.get("path", "")):
                        still_needed = True
                        break
                if still_needed:
                    new_ress = rk.replace(old_cab, new_cab)
                    bf.files[new_ress] = bf.files.pop(rk)
                    for pid, o in sf.objects.items():
                        if pid in transcoded_pids or o.type.name != "Texture2D":
                            continue
                        ttt = o.read_typetree()
                        sd = ttt.get("m_StreamData", {})
                        if sd.get("size", 0) > 0 and old_cab in str(sd.get("path", "")):
                            sd["path"] = str(sd["path"]).replace(old_cab, new_cab)
                            o.save_typetree(ttt)
                else:
                    del bf.files[rk]

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    dst_path.write_bytes(bf.save(packer="lz4"))

    verified_cab = verify_ios_bundle(dst_path) if verify else new_cab
    return {
        "remapped_externals": remapped_exts,
        "transcoded_textures": len(transcoded_pids),
        "cab": verified_cab,
    }


def _convert_bundle_job(task: tuple[str, str, str, bool]) -> tuple[str, dict[str, Any]]:
    src_s, dst_s, cab_seed, verify = task
    stats = convert_unity3d_to_ios(Path(src_s), Path(dst_s), cab_seed=cab_seed, verify=verify)
    return dst_s, stats


@dataclass(slots=True)
class IosConversionResult:
    """Summary of an Android -> iOS skin pack conversion."""

    pack_ids: list[str]
    pack_names: list[str]
    output_dir: str
    output_zip: str
    bundle_count: int
    copied_count: int
    remapped_externals: int
    transcoded_textures: int
    total_bytes: int
    zip_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def convert_packs_to_ios(
    pack_dirs: list[Path],
    *,
    out_zip: Path | None = None,
    out_dir: Path | None = None,
    work_dir: Path | None = None,
    retarget: bool = True,
    form: str = "normal",
    allow_override: bool = False,
    verify: bool = True,
    log: LogFn | None = None,
) -> IosConversionResult:
    """Auto-convert one or more Android MLBB skin packs into an iPhone / iOS pack + ready-to-install ZIP."""
    if not pack_dirs:
        raise ValueError("No skin packs specified for iOS conversion.")

    def _emit(level: str, msg: str) -> None:
        if log is not None:
            log(level, msg)

    base_work = (work_dir or Path("work")).resolve()
    resolved_dirs = [p.resolve() for p in pack_dirs]

    if retarget:
        retarget_cache = base_work / "retargeted"
        resolved_dirs = prepare_retargeted_packs(
            resolved_dirs,
            cache_root=retarget_cache,
            log=log,
            form=form,
        )

    manifests = [load_and_validate_pack(p) for p in resolved_dirs]
    pack_ids = [m.pack_id for m in manifests]
    pack_names = [m.name for m in manifests]

    if len(manifests) == 1:
        default_slug = _slugify(f"{manifests[0].pack_id}_ios")
    else:
        default_slug = _slugify(f"batch_{len(manifests)}_skins_ios")

    exports_root = base_work / "ios_exports"
    if out_zip is not None:
        final_zip = out_zip.resolve()
        if final_zip.suffix.lower() != ".zip":
            final_dir = final_zip
            final_zip = final_dir.parent / f"{final_dir.name}.zip"
        else:
            final_dir = out_dir.resolve() if out_dir is not None else (exports_root / final_zip.stem)
    else:
        final_dir = out_dir.resolve() if out_dir is not None else (exports_root / default_slug)
        final_zip = exports_root / f"{final_dir.name}.zip"

    # Build deduplicated Android -> iOS asset map
    # Skip Android-only Unity5Resource.ini masks if present
    planned: dict[str, tuple[Path, str, str]] = {}  # ios_target -> (src_file, pack_id, description)
    for pack_dir, manifest in zip(resolved_dirs, manifests):
        for asset in manifest.assets:
            if asset.target.lower().endswith("unity5resource.ini"):
                continue
            ios_target = android_target_to_ios(asset.target)
            src_file = (pack_dir / asset.source).resolve()
            if ios_target in planned and not allow_override:
                prev_pack = planned[ios_target][1]
                if prev_pack != manifest.pack_id:
                    raise ValueError(
                        f"Collision on iOS target {ios_target!r} between {prev_pack!r} and {manifest.pack_id!r}. "
                        "Use --allow-override to let later packs win."
                    )
            planned[ios_target] = (src_file, manifest.pack_id, asset.description)

    if not planned:
        raise ValueError("No convertible skin assets found in selected pack(s).")

    if final_dir.exists():
        shutil.rmtree(final_dir)
    final_dir.mkdir(parents=True, exist_ok=True)

    bundle_tasks: list[tuple[str, str, str, bool]] = []
    copied_count = 0
    for ios_target in sorted(planned):
        src_file, pid, _ = planned[ios_target]
        dst_file = final_dir / ios_target
        if src_file.suffix.lower() == ".unity3d":
            cab_seed = f"{pid}:{ios_target}"
            bundle_tasks.append((str(src_file), str(dst_file), cab_seed, verify))
        else:
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            copied_count += 1

    _emit(
        "INFO",
        f"Converting {len(bundle_tasks)} Unity3D bundle(s) + copying {copied_count} asset(s) -> iOS Metal...",
    )

    remapped_total = 0
    transcoded_total = 0
    seen_cabs: dict[str, str] = {}

    if len(bundle_tasks) >= 4:
        max_workers = min(os.cpu_count() or 2, 4, len(bundle_tasks))
        with concurrent.futures.ProcessPoolExecutor(max_workers=max_workers) as pool:
            for dst_s, stats in pool.map(_convert_bundle_job, bundle_tasks):
                remapped_total += stats["remapped_externals"]
                transcoded_total += stats["transcoded_textures"]
                cab = stats.get("cab", "")
                if cab:
                    if cab in seen_cabs:
                        raise ValueError(f"Duplicate iOS CAB {cab} between {seen_cabs[cab]} and {dst_s}")
                    seen_cabs[cab] = dst_s
    else:
        for task in bundle_tasks:
            dst_s, stats = _convert_bundle_job(task)
            remapped_total += stats["remapped_externals"]
            transcoded_total += stats["transcoded_textures"]
            cab = stats.get("cab", "")
            if cab:
                if cab in seen_cabs:
                    raise ValueError(f"Duplicate iOS CAB {cab} between {seen_cabs[cab]} and {dst_s}")
                seen_cabs[cab] = dst_s

    # Copy preview.png if single pack has one
    if len(resolved_dirs) == 1:
        preview_src = resolved_dirs[0] / "preview.png"
        if preview_src.is_file():
            shutil.copy2(preview_src, final_dir / "preview.png")

    # Write iOS manifest.json
    file_records: list[dict[str, Any]] = []
    total_bytes = 0
    for ios_target in sorted(planned):
        dst_file = final_dir / ios_target
        size = dst_file.stat().st_size
        total_bytes += size
        file_records.append(
            {
                "source": ios_target,
                "target": ios_target,
                "sha256": sha256_file(dst_file),
                "size": size,
            }
        )

    ios_manifest = {
        "pack_id": default_slug,
        "name": (
            f"{manifests[0].name} (iOS)"
            if len(manifests) == 1
            else f"Batch ({len(manifests)} skins) iOS Pack"
        ),
        "platform": "ios",
        "version": manifests[0].version if len(manifests) == 1 else "1.0.0",
        "source_pack_ids": pack_ids,
        "source_pack_names": pack_names,
        "converted_at": datetime.now(timezone.utc).isoformat(),
        "install_target": IOS_INSTALL_TARGET,
        "stats": {
            "bundle_count": len(bundle_tasks),
            "copied_count": copied_count,
            "remapped_externals": remapped_total,
            "transcoded_textures": transcoded_total,
        },
        "files": file_records,
    }
    (final_dir / "manifest.json").write_text(
        json.dumps(ios_manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # Export ready-to-install ZIP archive (Art/ios, UI/ios, Audio/ios at root)
    final_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = final_zip.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rec in file_records:
            rel = rec["source"]
            zf.write(final_dir / rel, arcname=rel)
    os.replace(tmp_zip, final_zip)
    zip_bytes = final_zip.stat().st_size

    _emit(
        "OK",
        f"iOS conversion complete: {len(bundle_tasks)} bundle(s), {copied_count} asset(s), "
        f"{remapped_total} shader CAB remap(s), {transcoded_total} texture transcode(s) -> {final_zip}",
    )

    return IosConversionResult(
        pack_ids=pack_ids,
        pack_names=pack_names,
        output_dir=str(final_dir),
        output_zip=str(final_zip),
        bundle_count=len(bundle_tasks),
        copied_count=copied_count,
        remapped_externals=remapped_total,
        transcoded_textures=transcoded_total,
        total_bytes=total_bytes,
        zip_bytes=zip_bytes,
    )
