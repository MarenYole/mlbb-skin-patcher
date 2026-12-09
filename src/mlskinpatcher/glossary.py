"""Reusable local Skin Glossary (user-uploaded skin pack library)."""

from __future__ import annotations

import json
import posixpath
import re
import shutil
import zipfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mlskinpatcher.models import ALLOWED_ASSET_ROOTS, SkinPackManifest
from mlskinpatcher.patcher import load_and_validate_pack, sha256_file, validate_relative_target
from mlskinpatcher.preview import extract_pack_preview, find_existing_preview_image


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return slug or "skin_pack"


def _extract_allowed_target(rel_posix: str) -> str | None:
    """Find an allowed Android asset root anywhere inside a relative POSIX path.

    Handles both direct layouts (`Art/android/foo.unity3d`) and nested archive
    layouts (`MySkinPack/files/dragon2017/assets/Art/android/foo.unity3d`).
    """
    norm = posixpath.normpath(rel_posix.replace("\\", "/")).lstrip("/")
    if norm.startswith("../") or "/../" in norm or norm in (".", ".."):
        return None
    for root in ALLOWED_ASSET_ROOTS:
        if norm.startswith(root):
            return validate_relative_target(norm)
        marker = f"/{root}"
        idx = norm.find(marker)
        if idx != -1:
            candidate = norm[idx + 1 :]
            return validate_relative_target(candidate)
    return None


@dataclass(slots=True)
class GlossaryEntry:
    """Metadata record for a skin pack stored in the user's local glossary."""

    pack_id: str
    name: str
    version: str
    hero: str
    skin: str
    game_version: str
    author: str = ""
    notes: str = ""
    tags: list[str] = field(default_factory=list)
    asset_count: int = 0
    total_bytes: int = 0
    uploaded_at: str = ""
    source_type: str = "folder"
    pack_relpath: str = ""
    preview_relpath: str = ""
    selected: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> GlossaryEntry:
        return cls(
            pack_id=str(raw["pack_id"]),
            name=str(raw["name"]),
            version=str(raw["version"]),
            hero=str(raw["hero"]),
            skin=str(raw["skin"]),
            game_version=str(raw["game_version"]),
            author=str(raw.get("author", "")),
            notes=str(raw.get("notes", "")),
            tags=[str(t) for t in raw.get("tags", [])],
            asset_count=int(raw.get("asset_count", 0)),
            total_bytes=int(raw.get("total_bytes", 0)),
            uploaded_at=str(raw.get("uploaded_at", "")),
            source_type=str(raw.get("source_type", "folder")),
            pack_relpath=str(raw.get("pack_relpath", "")),
            preview_relpath=str(raw.get("preview_relpath", "")),
            selected=bool(raw.get("selected", False)),
        )


class SkinGlossary:
    """Manages user-uploaded skin packs so they can be searched and reused anytime."""

    def __init__(self, work_dir: Path) -> None:
        self.work_dir = work_dir
        self.root_dir = self.work_dir / "glossary"
        self.packs_dir = self.root_dir / "packs"
        self.index_path = self.root_dir / "index.json"
        self.queue_path = self.root_dir / "queue.json"

    def _load_queue(self) -> set[str] | None:
        if not self.queue_path.is_file():
            return None
        try:
            raw = json.loads(self.queue_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        if isinstance(raw, list):
            return {str(x) for x in raw if str(x).strip()}
        if isinstance(raw, dict):
            return {str(x) for x in raw.get("selected_pack_ids", []) if str(x).strip()}
        return None

    def _save_queue(self, selected_ids: set[str]) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "selected_pack_ids": sorted(selected_ids),
        }
        self.queue_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def _load_index(self) -> dict[str, GlossaryEntry]:
        if not self.index_path.is_file():
            return {}
        raw = json.loads(self.index_path.read_text(encoding="utf-8"))
        queue_ids = self._load_queue()
        entries: dict[str, GlossaryEntry] = {}
        for item in raw.get("entries", []):
            entry = GlossaryEntry.from_dict(item)
            if queue_ids is not None:
                entry.selected = entry.pack_id in queue_ids
            entries[entry.pack_id] = entry
        return entries

    def _save_index(self, entries: dict[str, GlossaryEntry]) -> None:
        self.root_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "entries": [entries[k].to_dict() for k in sorted(entries)],
        }
        self.index_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        self._save_queue({k for k, e in entries.items() if e.selected})

    def resolve_pack_dir(self, pack_id: str) -> Path:
        entries = self._load_index()
        if pack_id not in entries:
            raise KeyError(f"Skin pack {pack_id!r} not found in glossary.")
        pack_dir = self.root_dir / entries[pack_id].pack_relpath
        if not pack_dir.is_dir():
            raise FileNotFoundError(f"Stored glossary pack directory missing: {pack_dir}")
        return pack_dir

    def get(self, pack_id: str) -> GlossaryEntry:
        entries = self._load_index()
        if pack_id not in entries:
            raise KeyError(f"Skin pack {pack_id!r} not found in glossary.")
        return entries[pack_id]

    def list(
        self,
        hero: str | None = None,
        search: str | None = None,
        tag: str | None = None,
    ) -> list[GlossaryEntry]:
        entries = list(self._load_index().values())
        if hero:
            hero_q = hero.strip().lower()
            entries = [e for e in entries if hero_q in e.hero.lower()]
        if tag:
            tag_q = tag.strip().lower()
            entries = [e for e in entries if any(tag_q == t.lower() for t in e.tags)]
        if search:
            q = search.strip().lower()
            entries = [
                e
                for e in entries
                if q in e.pack_id.lower()
                or q in e.name.lower()
                or q in e.hero.lower()
                or q in e.skin.lower()
                or q in e.notes.lower()
                or any(q in t.lower() for t in e.tags)
            ]
        return sorted(entries, key=lambda e: (e.hero.lower(), e.skin.lower(), e.pack_id))

    def _stage_from_manifest_dir(
        self,
        source_dir: Path,
        dest_dir: Path,
        override_pack_id: str | None,
        override_name: str | None,
        override_hero: str | None,
        override_skin: str | None,
        override_version: str | None,
        override_game_version: str | None,
        override_author: str | None,
        override_notes: str | None,
    ) -> tuple[SkinPackManifest, int]:
        manifest = load_and_validate_pack(source_dir)
        final_pack_id = _slugify(override_pack_id) if override_pack_id else manifest.pack_id
        files_dir = dest_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)

        total_bytes = 0
        normalized_assets: list[dict[str, Any]] = []
        for idx, asset in enumerate(manifest.assets):
            src_file = (source_dir / asset.source).resolve()
            rel_dst = f"files/{idx:04d}_{src_file.name}"
            dst_file = dest_dir / rel_dst
            shutil.copy2(src_file, dst_file)
            total_bytes += dst_file.stat().st_size
            normalized_assets.append(
                {
                    "source": rel_dst,
                    "target": asset.target,
                    "sha256": sha256_file(dst_file),
                    "description": asset.description,
                }
            )

        out_manifest = {
            "pack_id": final_pack_id,
            "name": override_name or manifest.name,
            "version": override_version or manifest.version,
            "hero": override_hero or manifest.hero,
            "skin": override_skin or manifest.skin,
            "game_version": override_game_version or manifest.game_version,
            "author": override_author if override_author is not None else manifest.author,
            "notes": override_notes if override_notes is not None else manifest.notes,
            "assets": normalized_assets,
        }
        (dest_dir / "manifest.json").write_text(
            json.dumps(out_manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return load_and_validate_pack(dest_dir), total_bytes

    def _stage_from_raw_files(
        self,
        discovered: list[tuple[str, bytes]],
        dest_dir: Path,
        pack_id: str,
        name: str,
        hero: str,
        skin: str,
        version: str,
        game_version: str,
        author: str,
        notes: str,
    ) -> tuple[SkinPackManifest, int]:
        if not discovered:
            allowed = ", ".join(ALLOWED_ASSET_ROOTS)
            raise ValueError(
                f"No valid Android MLBB asset files found under allowed roots ({allowed})."
            )

        files_dir = dest_dir / "files"
        files_dir.mkdir(parents=True, exist_ok=True)

        seen_targets: set[str] = set()
        assets_json: list[dict[str, Any]] = []
        total_bytes = 0

        for idx, (target, payload) in enumerate(sorted(discovered, key=lambda x: x[0])):
            if target in seen_targets:
                raise ValueError(f"Duplicate asset target detected during import: {target!r}")
            seen_targets.add(target)

            leaf = posixpath.basename(target)
            rel_dst = f"files/{idx:04d}_{leaf}"
            dst_file = dest_dir / rel_dst
            dst_file.write_bytes(payload)
            total_bytes += len(payload)
            assets_json.append(
                {
                    "source": rel_dst,
                    "target": target,
                    "sha256": sha256_file(dst_file),
                    "description": f"Imported {target}",
                }
            )

        out_manifest = {
            "pack_id": pack_id,
            "name": name,
            "version": version,
            "hero": hero,
            "skin": skin,
            "game_version": game_version,
            "author": author,
            "notes": notes,
            "assets": assets_json,
        }
        (dest_dir / "manifest.json").write_text(
            json.dumps(out_manifest, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return load_and_validate_pack(dest_dir), total_bytes

    def add(
        self,
        source: Path,
        *,
        pack_id: str | None = None,
        name: str | None = None,
        hero: str | None = None,
        skin: str | None = None,
        version: str | None = None,
        game_version: str | None = None,
        author: str | None = None,
        notes: str | None = None,
        tags: list[str] | None = None,
        overwrite: bool = False,
    ) -> GlossaryEntry:
        """Import a skin pack folder or .zip archive into the local reusable glossary."""
        src = source.resolve()
        if not src.exists():
            raise FileNotFoundError(f"Upload source does not exist: {src}")

        is_zip = src.is_file() and src.suffix.lower() == ".zip"
        if not src.is_dir() and not is_zip:
            raise ValueError(f"Source must be a skin pack folder or .zip archive: {src}")

        staging_dir = self.root_dir / "_staging" / f"import_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S%f')}"
        staging_dir.mkdir(parents=True, exist_ok=True)
        try:
            source_type = "zip" if is_zip else "folder"
            preview_source_dir: Path = src
            if is_zip:
                extracted_dir = staging_dir / "extracted"
                extracted_dir.mkdir(parents=True, exist_ok=True)
                with zipfile.ZipFile(src, "r") as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        norm_member = posixpath.normpath(info.filename.replace("\\", "/"))
                        if norm_member.startswith("/") or norm_member.startswith("../") or "/../" in norm_member:
                            raise ValueError(f"Unsafe zip member path rejected: {info.filename!r}")
                        out_file = (extracted_dir / norm_member).resolve()
                        if not out_file.is_relative_to(extracted_dir.resolve()):
                            raise ValueError(f"Zip slip path rejected: {info.filename!r}")
                        out_file.parent.mkdir(parents=True, exist_ok=True)
                        out_file.write_bytes(zf.read(info))

                manifest_candidates = list(extracted_dir.rglob("manifest.json"))
                pack_stage = staging_dir / "pack"
                if len(manifest_candidates) == 1:
                    preview_source_dir = manifest_candidates[0].parent
                    manifest, total_bytes = self._stage_from_manifest_dir(
                        source_dir=manifest_candidates[0].parent,
                        dest_dir=pack_stage,
                        override_pack_id=pack_id,
                        override_name=name,
                        override_hero=hero,
                        override_skin=skin,
                        override_version=version,
                        override_game_version=game_version,
                        override_author=author,
                        override_notes=notes,
                    )
                else:
                    preview_source_dir = extracted_dir
                    discovered: list[tuple[str, bytes]] = []
                    for f in extracted_dir.rglob("*"):
                        if not f.is_file():
                            continue
                        rel_posix = f.relative_to(extracted_dir).as_posix()
                        target = _extract_allowed_target(rel_posix)
                        if target:
                            discovered.append((target, f.read_bytes()))
                    inferred_hero = hero or "UnknownHero"
                    inferred_skin = skin or src.stem
                    inferred_id = _slugify(pack_id or f"{inferred_hero}_{inferred_skin}")
                    manifest, total_bytes = self._stage_from_raw_files(
                        discovered=discovered,
                        dest_dir=pack_stage,
                        pack_id=inferred_id,
                        name=name or f"{inferred_hero} - {inferred_skin}",
                        hero=inferred_hero,
                        skin=inferred_skin,
                        version=version or "1.0.0",
                        game_version=game_version or "unknown",
                        author=author or "",
                        notes=notes or "",
                    )
            else:
                pack_stage = staging_dir / "pack"
                if (src / "manifest.json").is_file():
                    manifest, total_bytes = self._stage_from_manifest_dir(
                        source_dir=src,
                        dest_dir=pack_stage,
                        override_pack_id=pack_id,
                        override_name=name,
                        override_hero=hero,
                        override_skin=skin,
                        override_version=version,
                        override_game_version=game_version,
                        override_author=author,
                        override_notes=notes,
                    )
                else:
                    discovered = []
                    for f in src.rglob("*"):
                        if not f.is_file():
                            continue
                        rel_posix = f.relative_to(src).as_posix()
                        target = _extract_allowed_target(rel_posix)
                        if target:
                            discovered.append((target, f.read_bytes()))
                    inferred_hero = hero or "UnknownHero"
                    inferred_skin = skin or src.name
                    inferred_id = _slugify(pack_id or f"{inferred_hero}_{inferred_skin}")
                    manifest, total_bytes = self._stage_from_raw_files(
                        discovered=discovered,
                        dest_dir=pack_stage,
                        pack_id=inferred_id,
                        name=name or f"{inferred_hero} - {inferred_skin}",
                        hero=inferred_hero,
                        skin=inferred_skin,
                        version=version or "1.0.0",
                        game_version=game_version or "unknown",
                        author=author or "",
                        notes=notes or "",
                    )

            entries = self._load_index()
            prev_selected = False
            if manifest.pack_id in entries:
                if not overwrite:
                    raise FileExistsError(
                        f"Skin pack {manifest.pack_id!r} already exists in glossary. Use --overwrite to replace."
                    )
                prev_selected = entries[manifest.pack_id].selected

            # Stage preview.png if source contains one or extract automatically from bundles
            staged_preview = pack_stage / "preview.png"
            existing_prev = find_existing_preview_image(preview_source_dir)
            if existing_prev is not None:
                extract_pack_preview(preview_source_dir, staged_preview)
            if not staged_preview.is_file():
                extract_pack_preview(pack_stage, staged_preview)

            final_dir = self.packs_dir / manifest.pack_id
            if final_dir.exists():
                shutil.rmtree(final_dir)
            final_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(pack_stage), str(final_dir))

            final_preview = final_dir / "preview.png"
            preview_rel = (
                final_preview.relative_to(self.root_dir).as_posix()
                if final_preview.is_file()
                else ""
            )

            clean_tags = sorted({t.strip().lower() for t in (tags or []) if t.strip()})
            entry = GlossaryEntry(
                pack_id=manifest.pack_id,
                name=manifest.name,
                version=manifest.version,
                hero=manifest.hero,
                skin=manifest.skin,
                game_version=manifest.game_version,
                author=manifest.author,
                notes=manifest.notes,
                tags=clean_tags,
                asset_count=len(manifest.assets),
                total_bytes=total_bytes,
                uploaded_at=datetime.now(timezone.utc).isoformat(),
                source_type=source_type,
                pack_relpath=final_dir.relative_to(self.root_dir).as_posix(),
                preview_relpath=preview_rel,
                selected=prev_selected,
            )
            entries[entry.pack_id] = entry
            self._save_index(entries)
            return entry
        finally:
            if staging_dir.exists():
                shutil.rmtree(staging_dir, ignore_errors=True)

    def remove(self, pack_id: str) -> GlossaryEntry:
        entries = self._load_index()
        if pack_id not in entries:
            raise KeyError(f"Skin pack {pack_id!r} not found in glossary.")
        removed = entries.pop(pack_id)
        pack_dir = self.root_dir / removed.pack_relpath
        if pack_dir.exists():
            shutil.rmtree(pack_dir)
        self._save_index(entries)
        return removed

    def export_zip(self, pack_id: str, out_zip: Path) -> Path:
        pack_dir = self.resolve_pack_dir(pack_id)
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for f in sorted(pack_dir.rglob("*")):
                if f.is_file():
                    zf.write(f, arcname=f.relative_to(pack_dir).as_posix())
        return out_zip

    def set_selected(self, pack_ids: list[str], selected: bool) -> list[GlossaryEntry]:
        """Select or unselect one or more glossary skin packs for batch patching."""
        entries = self._load_index()
        updated: list[GlossaryEntry] = []
        for pid in pack_ids:
            if pid not in entries:
                raise KeyError(f"Skin pack {pid!r} not found in glossary.")
            entries[pid].selected = selected
            updated.append(entries[pid])
        self._save_index(entries)
        return updated

    def toggle_selected(self, pack_id: str) -> GlossaryEntry:
        """Toggle batch patch selection state for a single skin pack."""
        entries = self._load_index()
        if pack_id not in entries:
            raise KeyError(f"Skin pack {pack_id!r} not found in glossary.")
        entries[pack_id].selected = not entries[pack_id].selected
        self._save_index(entries)
        return entries[pack_id]

    def select_all(self, selected: bool = True) -> list[GlossaryEntry]:
        """Select or clear all skin packs in the glossary for batch patching."""
        entries = self._load_index()
        for entry in entries.values():
            entry.selected = selected
        self._save_index(entries)
        return sorted(entries.values(), key=lambda e: (e.hero.lower(), e.skin.lower(), e.pack_id))

    def get_selected(self) -> list[GlossaryEntry]:
        """Return all skin packs currently queued for batch patching."""
        return [e for e in self.list() if e.selected]

    def refresh_previews(self, overwrite: bool = False) -> int:
        """Extract/update preview.png for glossary packs and sync index.json."""
        entries = self._load_index()
        generated = 0
        for entry in entries.values():
            pack_dir = self.root_dir / entry.pack_relpath
            if not pack_dir.is_dir():
                continue
            out_png = pack_dir / "preview.png"
            if overwrite or not out_png.is_file():
                res = extract_pack_preview(pack_dir, out_png)
                if res is not None and out_png.is_file():
                    entry.preview_relpath = out_png.relative_to(self.root_dir).as_posix()
                    generated += 1
            elif not entry.preview_relpath:
                entry.preview_relpath = out_png.relative_to(self.root_dir).as_posix()
                generated += 1
        self._save_index(entries)
        return generated
