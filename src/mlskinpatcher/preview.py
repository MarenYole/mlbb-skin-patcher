"""Automatic skin preview image extraction for MLBB Unity AssetBundles."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

HERO_CONTAINER_ID_RE = re.compile(r"assets/art/prefabs/hero/0*(\d+)_([a-z0-9_]+)/", re.IGNORECASE)
HERO_CARD_TEX_RE = re.compile(r"^hero\d+(?:_add)?$", re.IGNORECASE)
HERO_BUNDLE_ID_RE = re.compile(r"(?:^|_)hero0*(\d+)\d*(?:_add)?\.unity3d$", re.IGNORECASE)

PREVIEW_FILENAMES: tuple[str, ...] = (
    "preview.png",
    "preview.jpg",
    "preview.jpeg",
    "preview.bmp",
    "preview.webp",
    "cover.png",
    "cover.jpg",
    "thumbnail.png",
    "thumbnail.jpg",
)


def _try_import_unity_pillow() -> tuple[Any | None, Any | None]:
    try:
        import UnityPy  # type: ignore[import-untyped]
        from PIL import Image  # type: ignore[import-untyped]

        return UnityPy, Image
    except Exception:
        return None, None


def find_existing_preview_image(pack_dir: Path) -> Path | None:
    """Find a user-provided preview image inside pack_dir."""
    for name in PREVIEW_FILENAMES:
        candidate = pack_dir / name
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def extract_hero_id_from_bundles(pack_dir: Path) -> int | None:
    """Try to infer numeric MLBB hero ID from hero_*.unity3d AssetBundle container paths."""
    UnityPy, _ = _try_import_unity_pillow()
    if UnityPy is None:
        return None

    hero_bundles = sorted(
        p
        for p in pack_dir.rglob("*.unity3d")
        if "hero_" in p.name.lower() and "heroshow" not in p.name.lower()
    )
    for bpath in hero_bundles[:6]:
        try:
            env = UnityPy.load(str(bpath))
            for obj in env.objects:
                if obj.type.name == "AssetBundle":
                    data = obj.read()
                    for key, _ in getattr(data, "m_Container", []):
                        m = HERO_CONTAINER_ID_RE.search(str(key))
                        if m:
                            return int(m.group(1))
        except Exception:
            continue
    return None


def extract_preview_from_ui_bundle(
    bundle_path: Path,
    out_png: Path,
    hero_id: int | None = None,
) -> Path | None:
    """Extract a crisp portrait card or hero head icon from a MLBB UI .unity3d bundle."""
    UnityPy, _ = _try_import_unity_pillow()
    if UnityPy is None or not bundle_path.is_file():
        return None

    try:
        env = UnityPy.load(str(bundle_path))
    except Exception:
        return None

    best_score = -1
    best_img = None
    head_target = f"herohead{hero_id:03d}" if hero_id is not None else None

    for obj in env.objects:
        if obj.type.name != "Texture2D":
            continue
        try:
            d = obj.read()
            name = str(getattr(d, "m_Name", ""))
            low = name.lower()
            w = int(getattr(d, "m_Width", 0))
            h = int(getattr(d, "m_Height", 0))
            if w < 32 or h < 32:
                continue
            if any(bad in low for bad in ("mask", "_bg", "card_fx", "noise", "dot", "splits")):
                continue

            score = 0
            if head_target and low == head_target:
                score = 10000 + w * h
            elif HERO_CARD_TEX_RE.match(name):
                score = 5000 + (1000 if h > w else 0) + w * h
            elif low.startswith("herohead"):
                if head_target:
                    continue
                score = 1000 + w * h
            elif low.startswith("hero") and h >= w:
                score = 2000 + w * h
            else:
                continue

            if score > best_score:
                img = d.image
                if img is not None:
                    best_score = score
                    best_img = img
        except Exception:
            continue

    if best_img is None:
        return None

    out_png.parent.mkdir(parents=True, exist_ok=True)
    best_img.save(out_png, format="PNG")
    return out_png


def _extract_diffuse_from_hero_bundles(pack_dir: Path, out_png: Path) -> Path | None:
    """Fallback: extract the hero's main diffuse Texture2D if no UI portrait bundle exists."""
    UnityPy, _ = _try_import_unity_pillow()
    if UnityPy is None:
        return None

    bundles = sorted(
        p
        for p in pack_dir.rglob("*.unity3d")
        if "hero_" in p.name.lower() and "shadow" not in p.name.lower() and "heroshow" not in p.name.lower()
    )
    best_score = -1
    best_img = None
    for bpath in bundles[:4]:
        try:
            env = UnityPy.load(str(bpath))
            for obj in env.objects:
                if obj.type.name != "Texture2D":
                    continue
                d = obj.read()
                name = str(getattr(d, "m_Name", ""))
                low = name.lower()
                w = int(getattr(d, "m_Width", 0))
                h = int(getattr(d, "m_Height", 0))
                if w < 64 or h < 64:
                    continue
                if any(bad in low for bad in ("_n", "_m", "_s", "mask", "normal", "noise", "glow", "cube")):
                    continue
                score = w * h
                if low.endswith("_d") or "_pbs_d" in low or "body" in low or "face" in low:
                    score += 500_000
                if score > best_score:
                    img = d.image
                    if img is not None:
                        best_score = score
                        best_img = img
        except Exception:
            continue

    if best_img is None:
        return None

    out_png.parent.mkdir(parents=True, exist_ok=True)
    best_img.save(out_png, format="PNG")
    return out_png


def extract_pack_preview(
    pack_dir: Path,
    out_png: Path,
    *,
    hero_id: int | None = None,
) -> Path | None:
    """Resolve or extract a clean preview.png for a skin pack directory."""
    existing = find_existing_preview_image(pack_dir)
    if existing is not None:
        out_png.parent.mkdir(parents=True, exist_ok=True)
        if existing.resolve() == out_png.resolve():
            return out_png
        _, Image = _try_import_unity_pillow()
        if Image is not None:
            try:
                with Image.open(existing) as im:
                    im.save(out_png, format="PNG")
                return out_png
            except Exception:
                pass
        if existing.suffix.lower() == ".png":
            out_png.write_bytes(existing.read_bytes())
            return out_png

    resolved_hero_id = hero_id if hero_id is not None else extract_hero_id_from_bundles(pack_dir)

    all_bundles = sorted(pack_dir.rglob("*.unity3d"))

    # Priority 1: Dedicated UI hero portrait card bundle (Hero*.unity3d, excluding Atlas_Hero_Head)
    card_bundles = [
        p
        for p in all_bundles
        if HERO_BUNDLE_ID_RE.search(p.name) and "atlas" not in p.name.lower()
    ]
    if resolved_hero_id is not None:
        hid_prefix = f"hero{resolved_hero_id:02d}"
        card_bundles.sort(key=lambda p: (0 if hid_prefix in p.name.lower() else 1, p.name.lower()))
    for bpath in card_bundles:
        res = extract_preview_from_ui_bundle(bpath, out_png, hero_id=resolved_hero_id)
        if res is not None:
            return res

    # Priority 2: Atlas_Hero_Head.unity3d (if we know hero_id)
    if resolved_hero_id is not None:
        atlas_bundles = [p for p in all_bundles if "atlas_hero_head" in p.name.lower()]
        for bpath in atlas_bundles:
            res = extract_preview_from_ui_bundle(bpath, out_png, hero_id=resolved_hero_id)
            if res is not None:
                return res

    # Priority 3: Fallback hero diffuse texture
    return _extract_diffuse_from_hero_bundles(pack_dir, out_png)
