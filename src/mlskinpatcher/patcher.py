"""Core Android MLBB skin asset patcher engine with backup and receipt tracking."""

from __future__ import annotations

import hashlib
import json
import posixpath
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from mlskinpatcher.adb import AdbClient, AdbError
from mlskinpatcher.models import (
    ALLOWED_ASSET_ROOTS,
    AndroidDevice,
    AssetEntry,
    PatchedFileRecord,
    PatchReceipt,
    SkinPackManifest,
    WorkerResult,
)

LogFn = Callable[[str, str], None]


def _noop_log(level: str, msg: str) -> None:
    return None


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


UNITY5_RESOURCE_INI_TARGET = "Art/android/Unity5Resource.ini"


def unmask_unity5_resource_ini(
    content: str,
    patched_targets: list[str],
) -> tuple[str, list[str]]:
    """Remove in-pack ArtResource.unity3d (value '2') entries for patched Art/android bundles.

    MLBB loads starter/in-pack heroes (e.g. hero_aurora_skin, newfrozen_*, hero_alucard_skin)
    from ArtResource.unity3d whenever they are mapped to '2' in Art/android/Unity5Resource.ini,
    ignoring external loose .unity3d files on disk. Removing ONLY those patched stems lets
    MLBB load the patched files from Art/android/<shard>/ while preserving all other entries.
    """
    stems_lower: set[str] = set()
    for target in patched_targets:
        norm = target.replace("\\", "/")
        if norm.startswith("Art/android/") and norm.lower().endswith(".unity3d"):
            fname = posixpath.basename(norm)
            stems_lower.add(fname[:-8].lower())

    if not stems_lower:
        return content, []

    eol = "\r\n" if "\r\n" in content else "\n"
    lines = content.splitlines()
    out_lines: list[str] = []
    removed: list[str] = []

    i = 0
    n = len(lines)
    while i < n:
        if i + 2 < n and lines[i].strip() == "_" and lines[i + 2].strip() == "2":
            stem = lines[i + 1].strip()
            if stem.lower() in stems_lower:
                removed.append(stem)
                i += 3
                continue
        out_lines.append(lines[i])
        i += 1

    if not removed:
        return content, []

    trailing = eol if content.endswith(("\r\n", "\n")) else ""
    return eol.join(out_lines) + trailing, removed


def validate_relative_target(target: str) -> str:
    """Validate and normalize a relative asset target path under dragon2017/assets/."""
    if not target or "\\" in target:
        raise ValueError(f"Invalid target asset path (use forward slashes): {target!r}")
    if target.startswith("/"):
        raise ValueError(f"Target asset path must be relative, not absolute: {target!r}")

    normalized = posixpath.normpath(target)
    if normalized in (".", "..") or normalized.startswith("../") or "/../" in normalized:
        raise ValueError(f"Path traversal is not allowed in target path: {target!r}")

    if not any(normalized.startswith(prefix) for prefix in ALLOWED_ASSET_ROOTS):
        allowed = ", ".join(ALLOWED_ASSET_ROOTS)
        raise ValueError(
            f"Target path {normalized!r} must start with one of: {allowed}"
        )
    return normalized


def load_and_validate_pack(pack_dir: Path, *, verify_hashes: bool = True) -> SkinPackManifest:
    """Load manifest.json from pack_dir and validate every referenced asset file."""
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"manifest.json not found in {pack_dir}")

    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    required_fields = ("pack_id", "name", "version", "hero", "skin", "game_version", "assets")
    missing = [k for k in required_fields if k not in raw or raw[k] in ("", None)]
    if missing:
        raise ValueError(f"manifest.json missing required fields: {', '.join(missing)}")

    raw_assets = raw["assets"]
    if not isinstance(raw_assets, list) or not raw_assets:
        raise ValueError("manifest.json 'assets' must be a non-empty list")

    pack_root = pack_dir.resolve()
    assets: list[AssetEntry] = []
    seen_targets: set[str] = set()

    for idx, item in enumerate(raw_assets):
        if not isinstance(item, dict) or "source" not in item or "target" not in item:
            raise ValueError(f"Asset entry #{idx} must contain 'source' and 'target'")

        src_rel = str(item["source"])
        src_path = (pack_dir / src_rel).resolve()
        if not src_path.is_relative_to(pack_root):
            raise ValueError(f"Asset source escapes pack directory: {src_rel!r}")
        if not src_path.is_file():
            raise FileNotFoundError(f"Asset source file missing: {src_path}")

        target_norm = validate_relative_target(str(item["target"]))
        if target_norm in seen_targets:
            raise ValueError(f"Duplicate target path in manifest: {target_norm!r}")
        seen_targets.add(target_norm)

        expected_sha = item.get("sha256")
        if verify_hashes or not expected_sha:
            actual_sha = sha256_file(src_path)
            if expected_sha and str(expected_sha).lower() != actual_sha:
                raise ValueError(
                    f"SHA-256 mismatch for {src_rel}: expected {expected_sha}, got {actual_sha}"
                )
        else:
            actual_sha = str(expected_sha).lower()

        assets.append(
            AssetEntry(
                source=src_rel,
                target=target_norm,
                sha256=actual_sha,
                description=str(item.get("description", "")),
            )
        )

    return SkinPackManifest(
        pack_id=str(raw["pack_id"]),
        name=str(raw["name"]),
        version=str(raw["version"]),
        hero=str(raw["hero"]),
        skin=str(raw["skin"]),
        game_version=str(raw["game_version"]),
        assets=assets,
        author=str(raw.get("author", "")),
        notes=str(raw.get("notes", "")),
        preview=str(raw.get("preview", "")),
    )


class AndroidSkinPatcher:
    """Coordinates Android device discovery, backup, patching, and restoration."""

    def __init__(
        self,
        adb: AdbClient,
        work_dir: Path,
        log: LogFn = _noop_log,
    ) -> None:
        self.adb = adb
        self.work_dir = work_dir
        self.log = log
        self.receipts_dir = self.work_dir / "receipts"
        self.backups_dir = self.work_dir / "backups"

    def _receipt_path(self, serial: str) -> Path:
        safe_serial = serial.replace(":", "_").replace("/", "_")
        return self.receipts_dir / f"{safe_serial}.json"

    def _load_receipt(self, serial: str) -> PatchReceipt | None:
        path = self._receipt_path(serial)
        if not path.is_file():
            return None
        return PatchReceipt.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def _save_receipt(self, receipt: PatchReceipt) -> Path:
        self.receipts_dir.mkdir(parents=True, exist_ok=True)
        path = self._receipt_path(receipt.device_serial)
        path.write_text(
            json.dumps(receipt.to_dict(), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        return path

    def scan(self) -> list[AndroidDevice]:
        if not self.adb.is_available():
            raise AdbError("adb binary not found on PATH")
        devices = self.adb.list_devices()
        for dev in devices:
            if dev.state != "device":
                continue
            pkg = self.adb.detect_package(dev.serial)
            dev.package = pkg
            if pkg:
                dev.assets_dir = self.adb.resolve_assets_dir(dev.serial, pkg)
        return devices

    def _select_device(
        self,
        device_serial: str | None = None,
        package_override: str | None = None,
    ) -> AndroidDevice:
        devices = self.scan()
        ready = [d for d in devices if d.state == "device"]
        if not ready:
            raise AdbError(
                "No authorized Android device found. Enable USB Debugging and authorize this PC."
            )

        selected: AndroidDevice | None = None
        if device_serial:
            for d in ready:
                if d.serial == device_serial:
                    selected = d
                    break
            if selected is None:
                raise AdbError(f"Requested device {device_serial!r} is not connected/authorized.")
        elif len(ready) == 1:
            selected = ready[0]
        else:
            serials = ", ".join(d.serial for d in ready)
            raise AdbError(
                f"Multiple Android devices connected ({serials}). Specify --device <serial>."
            )

        if package_override:
            selected.package = package_override
            selected.assets_dir = self.adb.resolve_assets_dir(selected.serial, package_override)

        return selected

    def status(
        self,
        device_serial: str | None = None,
        package_override: str | None = None,
    ) -> WorkerResult:
        devices = self.scan()
        receipts: list[dict[str, Any]] = []
        if self.receipts_dir.is_dir():
            for p in sorted(self.receipts_dir.glob("*.json")):
                try:
                    receipts.append(json.loads(p.read_text(encoding="utf-8")))
                except json.JSONDecodeError:
                    continue

        data: dict[str, Any] = {
            "devices": [d.to_dict() for d in devices],
            "active_receipts": receipts,
        }

        if device_serial:
            matched = [d for d in devices if d.serial == device_serial]
            if matched:
                data["selected_device"] = matched[0].to_dict()
        elif len(devices) == 1:
            data["selected_device"] = devices[0].to_dict()

        return WorkerResult(
            ok=True,
            action="status",
            message=f"Found {len(devices)} device(s), {len(receipts)} active receipt(s).",
            data=data,
        )

    def _patch_loading_portrait(
        self,
        device: AndroidDevice,
        manifest: SkinPackManifest,
        pack_dir: Path,
        backup_root: Path,
        records: list[PatchedFileRecord],
        dry_run: bool,
        *,
        precomputed_hero_id: int | None = None,
        hero_id_known: bool = False,
        existing_remote_set: set[str] | None = None,
        probed_remote_set: set[str] | None = None,
    ) -> None:
        """Swap the hero's battle loading-screen portrait (Hero<hid>1[_add].unity3d + AstcInPack mirror).

        Pulls the skin's own Hero<hid><slot>_add.unity3d directly from the device, retargets its
        AssetBundle name, m_Container, root GameObject, and CAB hash to the base portrait slot,
        backs up original portrait(s), and pushes the swapped bundle(s).
        """
        assert device.assets_dir is not None
        from mlskinpatcher.preview import extract_hero_id_from_bundles
        from mlskinpatcher.retarget import (
            SKIN_SLOT_RE,
            compute_portrait_candidates,
            retarget_portrait_bundle,
        )

        def _remote_exists(rpath: str) -> bool:
            if existing_remote_set is not None and probed_remote_set is not None and rpath in probed_remote_set:
                return rpath in existing_remote_set
            return self.adb.remote_exists(device.serial, rpath)

        recorded_targets = {r.target for r in records}

        # Case 1: Pack explicitly supplied a base UI/android/Hero<hid>1.unity3d (no _add);
        # mirror it onto AstcInPack/UI/android/Hero<hid>1.unity3d if present on device.
        for entry in manifest.assets:
            t = entry.target
            if (
                t.startswith("UI/android/Hero")
                and t.endswith("1.unity3d")
                and not t.endswith("_add.unity3d")
            ):
                mirror_rel = f"AstcInPack/{t}"
                if mirror_rel in recorded_targets:
                    continue
                remote_mirror = posixpath.join(device.assets_dir, mirror_rel)
                if not _remote_exists(remote_mirror):
                    continue
                backup_file = backup_root / mirror_rel
                backup_rel = str(backup_file.relative_to(self.work_dir))
                if dry_run:
                    orig_sha = self.adb.remote_sha256(device.serial, remote_mirror)
                    self.log("INFO", f"Planned ASTC loading portrait mirror: {t} -> {mirror_rel}")
                    records.append(
                        PatchedFileRecord(
                            target=mirror_rel,
                            remote_path=remote_mirror,
                            existed_before=True,
                            original_sha256=orig_sha,
                            patched_sha256="dry-run",
                            backup_relpath=backup_rel,
                        )
                    )
                    recorded_targets.add(mirror_rel)
                    continue
                local_src = (pack_dir / entry.source).resolve()
                portrait_stage = backup_root.parent / "portraits"
                portrait_stage.mkdir(parents=True, exist_ok=True)
                stem = posixpath.basename(t)[:-8]
                local_out = portrait_stage / mirror_rel.replace("/", "__")
                try:
                    retarget_portrait_bundle(local_src, local_out, stem, stem, mirror_rel)
                except Exception as exc:
                    self.log("WARN", f"Failed to mirror loading portrait {mirror_rel}: {exc}")
                    continue
                if not backup_file.exists():
                    self.log("INFO", f"Backing up original loading portrait: {mirror_rel}")
                    self.adb.pull(device.serial, remote_mirror, backup_file)
                orig_sha = sha256_file(backup_file) if backup_file.is_file() else None
                self.log("INFO", f"Pushing ASTC loading portrait mirror: {mirror_rel}")
                self.adb.push(device.serial, local_out, remote_mirror)
                records.append(
                    PatchedFileRecord(
                        target=mirror_rel,
                        remote_path=remote_mirror,
                        existed_before=True,
                        original_sha256=orig_sha,
                        patched_sha256=sha256_file(local_out),
                        backup_relpath=backup_rel,
                    )
                )
                recorded_targets.add(mirror_rel)

        # Case 2: Automatic loading portrait swap for skinNN packs from device's own skin portrait.
        if not SKIN_SLOT_RE.match(manifest.skin.strip()):
            return

        hero_id = precomputed_hero_id if hero_id_known else extract_hero_id_from_bundles(pack_dir)
        if hero_id is None:
            return

        sources, base_targets, astc_mirror = compute_portrait_candidates(hero_id, manifest.skin)
        if not sources or not base_targets:
            return

        # Skip if this hero's base portrait was already patched by explicit pack assets
        if any(bt in recorded_targets for bt in base_targets):
            return

        src_rel: str | None = None
        for cand in sources:
            if _remote_exists(posixpath.join(device.assets_dir, cand)):
                src_rel = cand
                break
        if src_rel is None:
            self.log(
                "INFO",
                f"Loading portrait source not on device for {manifest.hero} {manifest.skin} "
                f"(checked {', '.join(sources)}); skipping portrait swap.",
            )
            return

        targets_to_patch: list[str] = []
        for bt in base_targets:
            if _remote_exists(posixpath.join(device.assets_dir, bt)):
                targets_to_patch.append(bt)
                break
        if astc_mirror and _remote_exists(posixpath.join(device.assets_dir, astc_mirror)):
            targets_to_patch.append(astc_mirror)
        if not targets_to_patch:
            targets_to_patch.append(base_targets[0])

        targets_to_patch = [t for t in targets_to_patch if t not in recorded_targets]
        if not targets_to_patch:
            return

        remote_src = posixpath.join(device.assets_dir, src_rel)
        old_stem = posixpath.basename(src_rel)[:-8]

        if dry_run:
            for target_rel in targets_to_patch:
                remote_target = posixpath.join(device.assets_dir, target_rel)
                existed = _remote_exists(remote_target)
                orig_sha = self.adb.remote_sha256(device.serial, remote_target) if existed else None
                backup_file = backup_root / target_rel
                backup_rel = str(backup_file.relative_to(self.work_dir)) if existed else None
                self.log("INFO", f"Planned loading portrait swap: {src_rel} -> {target_rel}")
                records.append(
                    PatchedFileRecord(
                        target=target_rel,
                        remote_path=remote_target,
                        existed_before=existed,
                        original_sha256=orig_sha,
                        patched_sha256="dry-run",
                        backup_relpath=backup_rel,
                    )
                )
                recorded_targets.add(target_rel)
            return

        portrait_stage = backup_root.parent / "portraits"
        portrait_stage.mkdir(parents=True, exist_ok=True)
        local_src = portrait_stage / posixpath.basename(src_rel)
        try:
            self.adb.pull(device.serial, remote_src, local_src)
        except Exception as exc:
            self.log("WARN", f"Failed to pull loading portrait {src_rel}: {exc}")
            return

        for target_rel in targets_to_patch:
            new_stem = posixpath.basename(target_rel)[:-8]
            local_out = portrait_stage / target_rel.replace("/", "__")
            try:
                retarget_portrait_bundle(local_src, local_out, old_stem, new_stem, target_rel)
            except Exception as exc:
                self.log("WARN", f"Failed to retarget loading portrait {src_rel} -> {target_rel}: {exc}")
                continue

            remote_target = posixpath.join(device.assets_dir, target_rel)
            existed = _remote_exists(remote_target)
            orig_sha = None
            backup_rel = None
            if existed:
                backup_file = backup_root / target_rel
                backup_rel = str(backup_file.relative_to(self.work_dir))
                if not backup_file.exists():
                    self.log("INFO", f"Backing up original loading portrait: {target_rel}")
                    self.adb.pull(device.serial, remote_target, backup_file)
                orig_sha = sha256_file(backup_file) if backup_file.is_file() else None

            self.log("INFO", f"Pushing loading portrait: {posixpath.basename(src_rel)} -> {target_rel}")
            self.adb.push(device.serial, local_out, remote_target)
            records.append(
                PatchedFileRecord(
                    target=target_rel,
                    remote_path=remote_target,
                    existed_before=existed,
                    original_sha256=orig_sha,
                    patched_sha256=sha256_file(local_out),
                    backup_relpath=backup_rel,
                )
            )
            recorded_targets.add(target_rel)

    def _unmask_inpack_assets(
        self,
        device: AndroidDevice,
        patched_targets: list[str],
        backup_root: Path,
        records: list[PatchedFileRecord],
        dry_run: bool,
    ) -> None:
        """If any patched Art/android bundle is masked inside ArtResource.unity3d via
        Art/android/Unity5Resource.ini, back up the original INI and unmask those stems."""
        assert device.assets_dir is not None
        if any(r.target == UNITY5_RESOURCE_INI_TARGET for r in records):
            return

        remote_ini = posixpath.join(device.assets_dir, UNITY5_RESOURCE_INI_TARGET)
        if not self.adb.remote_exists(device.serial, remote_ini):
            return

        backup_ini = backup_root / UNITY5_RESOURCE_INI_TARGET
        if not backup_ini.is_file():
            self.adb.pull(device.serial, remote_ini, backup_ini)
        if not backup_ini.is_file():
            return

        raw_text = backup_ini.read_bytes().decode("utf-8", errors="replace")
        new_text, removed_stems = unmask_unity5_resource_ini(raw_text, patched_targets)
        if not removed_stems:
            if dry_run:
                backup_ini.unlink(missing_ok=True)
            return

        self.log(
            "INFO",
            f"Unmasking {len(removed_stems)} in-pack asset(s) in {UNITY5_RESOURCE_INI_TARGET} "
            f"({', '.join(removed_stems[:5])}{'...' if len(removed_stems) > 5 else ''})",
        )
        orig_sha = sha256_file(backup_ini)
        patched_ini = backup_root.parent / "patched_Unity5Resource.ini"
        patched_ini.parent.mkdir(parents=True, exist_ok=True)
        patched_ini.write_bytes(new_text.encode("utf-8"))
        patched_sha = sha256_file(patched_ini)

        if not dry_run:
            self.adb.push(device.serial, patched_ini, remote_ini)
        else:
            backup_ini.unlink(missing_ok=True)
            patched_ini.unlink(missing_ok=True)

        records.append(
            PatchedFileRecord(
                target=UNITY5_RESOURCE_INI_TARGET,
                remote_path=remote_ini,
                existed_before=True,
                original_sha256=orig_sha,
                patched_sha256=patched_sha,
                backup_relpath=str(backup_ini.relative_to(self.work_dir)),
            )
        )

    def _sync_assets_to_device(
        self,
        device: AndroidDevice,
        ordered_items: list[tuple[Path, SkinPackManifest, AssetEntry]],
        backup_root: Path,
        dry_run: bool,
    ) -> list[PatchedFileRecord]:
        """Probe existing targets, back up originals, and push patched files using batched ADB."""
        assert device.assets_dir is not None
        total_files = len(ordered_items)
        remote_paths = [posixpath.join(device.assets_dir, entry.target) for _, _, entry in ordered_items]
        existing_set = self.adb.remote_exists_batch(device.serial, remote_paths)

        if not dry_run:
            pull_pairs: list[tuple[str, Path]] = []
            for (_pdir, _manifest, entry), remote_path in zip(ordered_items, remote_paths):
                if remote_path in existing_set:
                    backup_file = backup_root / entry.target
                    if not backup_file.exists():
                        pull_pairs.append((remote_path, backup_file))

            if pull_pairs:
                self.log(
                    "INFO",
                    f"Backing up {len(pull_pairs)} original file(s) from {device.serial}...",
                )
                last_logged = 0

                def _on_pull(done: int, total: int) -> None:
                    nonlocal last_logged
                    if done == total or done - last_logged >= 50:
                        self.log("INFO", f"Backed up {done}/{total} original file(s)...")
                        last_logged = done

                self.adb.pull_batch(device.serial, pull_pairs, on_progress=_on_pull)

            push_pairs: list[tuple[Path, str]] = [
                ((pdir / entry.source).resolve(), remote_path)
                for (pdir, _manifest, entry), remote_path in zip(ordered_items, remote_paths)
            ]
            if push_pairs:
                self.log(
                    "INFO",
                    f"Pushing {len(push_pairs)} patched file(s) to {device.serial}...",
                )
                last_push_logged = 0

                def _on_push(done: int, total: int) -> None:
                    nonlocal last_push_logged
                    if done == total or done - last_push_logged >= 50:
                        self.log("INFO", f"Pushed {done}/{total} patched file(s)...")
                        last_push_logged = done

                self.adb.push_batch(device.serial, push_pairs, on_progress=_on_push)

        records: list[PatchedFileRecord] = []
        for (pdir, _manifest, entry), remote_path in zip(ordered_items, remote_paths):
            local_src = (pdir / entry.source).resolve()
            existed = remote_path in existing_set
            orig_sha: str | None = None
            backup_rel: str | None = None
            if existed:
                backup_file = backup_root / entry.target
                backup_rel = str(backup_file.relative_to(self.work_dir))
                if not dry_run and backup_file.is_file():
                    orig_sha = sha256_file(backup_file)
                else:
                    orig_sha = self.adb.remote_sha256(device.serial, remote_path)

            records.append(
                PatchedFileRecord(
                    target=entry.target,
                    remote_path=remote_path,
                    existed_before=existed,
                    original_sha256=orig_sha,
                    patched_sha256=entry.sha256 or sha256_file(local_src),
                    backup_relpath=backup_rel,
                )
            )
        return records

    def install(
        self,
        pack_dir: Path,
        device_serial: str | None = None,
        package_override: str | None = None,
        dry_run: bool = False,
    ) -> WorkerResult:
        manifest = load_and_validate_pack(pack_dir)
        self.log("INFO", f"Validated skin pack: {manifest.name} v{manifest.version} ({len(manifest.assets)} asset(s))")

        device = self._select_device(device_serial=device_serial, package_override=package_override)
        if not device.package:
            raise AdbError(f"Mobile Legends package not detected on device {device.serial}.")
        if not device.assets_dir:
            raise AdbError(
                f"MLBB assets directory not found on {device.serial} for {device.package}. "
                "Launch the game at least once to initialize dragon2017/assets."
            )

        # Auto-restore previous patch cleanly before installing (even for same pack_id reinstall)
        existing_receipt = self._load_receipt(device.serial)
        if existing_receipt is not None:
            self.log(
                "INFO",
                f"Active pack {existing_receipt.pack_id!r} detected; restoring originals before installing {manifest.pack_id!r}...",
            )
            self.restore(device_serial=device.serial, dry_run=dry_run)

        safe_serial = device.serial.replace(":", "_").replace("/", "_")
        backup_root = self.backups_dir / safe_serial / manifest.pack_id / "originals"

        records = self._sync_assets_to_device(
            device=device,
            ordered_items=[(pack_dir, manifest, entry) for entry in manifest.assets],
            backup_root=backup_root,
            dry_run=dry_run,
        )

        self._patch_loading_portrait(
            device=device,
            manifest=manifest,
            pack_dir=pack_dir,
            backup_root=backup_root,
            records=records,
            dry_run=dry_run,
        )

        self._unmask_inpack_assets(
            device=device,
            patched_targets=[r.target for r in records],
            backup_root=backup_root,
            records=records,
            dry_run=dry_run,
        )

        receipt = PatchReceipt(
            pack_id=manifest.pack_id,
            pack_name=manifest.name,
            pack_version=manifest.version,
            device_serial=device.serial,
            package=device.package,
            assets_dir=device.assets_dir,
            installed_at=datetime.now(timezone.utc).isoformat(),
            files=records,
            pack_ids=[manifest.pack_id],
            pack_names=[manifest.name],
        )

        if not dry_run:
            self._save_receipt(receipt)

        self.log("OK", f"Installed {manifest.name} ({len(records)} file(s)) on {device.serial}.")
        return WorkerResult(
            ok=True,
            action="install",
            message=f"Installed {manifest.name} v{manifest.version} on {device.serial}"
            + (" (dry-run)" if dry_run else ""),
            data={
                "dry_run": dry_run,
                "device": device.to_dict(),
                "receipt": receipt.to_dict(),
            },
        )

    def install_batch(
        self,
        pack_dirs: list[Path],
        device_serial: str | None = None,
        package_override: str | None = None,
        dry_run: bool = False,
        allow_override: bool = False,
    ) -> WorkerResult:
        """Validate, back up originals, and install multiple skin packs in one batch."""
        if not pack_dirs:
            raise ValueError("Batch install membutuhkan minimal satu skin pack.")

        if len(pack_dirs) == 1:
            return self.install(
                pack_dir=pack_dirs[0],
                device_serial=device_serial,
                package_override=package_override,
                dry_run=dry_run,
            )

        loaded: list[tuple[Path, SkinPackManifest]] = []
        seen_pack_ids: set[str] = set()
        for pdir in pack_dirs:
            manifest = load_and_validate_pack(pdir, verify_hashes=len(pack_dirs) <= 20)
            if manifest.pack_id in seen_pack_ids:
                raise ValueError(f"Duplicate pack_id in batch install: {manifest.pack_id!r}")
            seen_pack_ids.add(manifest.pack_id)
            loaded.append((pdir, manifest))
            if len(pack_dirs) <= 20:
                self.log(
                    "INFO",
                    f"Validated batch pack: [{manifest.pack_id}] {manifest.name} ({len(manifest.assets)} asset(s))",
                )
        if len(pack_dirs) > 20:
            total_assets_loaded = sum(len(m.assets) for _, m in loaded)
            self.log("INFO", f"Validated {len(loaded)} batch skin pack(s) ({total_assets_loaded} asset(s)).")

        # Resolve target collisions across packs
        target_owner: dict[str, tuple[Path, SkinPackManifest, AssetEntry]] = {}
        conflicts: list[str] = []
        for pdir, manifest in loaded:
            for entry in manifest.assets:
                if entry.target in target_owner:
                    prev_pack = target_owner[entry.target][1].pack_id
                    if not allow_override:
                        conflicts.append(f"{entry.target} ({prev_pack} vs {manifest.pack_id})")
                    else:
                        self.log(
                            "WARN",
                            f"Target overlap {entry.target}: {manifest.pack_id} overrides {prev_pack}",
                        )
                        target_owner[entry.target] = (pdir, manifest, entry)
                else:
                    target_owner[entry.target] = (pdir, manifest, entry)

        if conflicts:
            sample = "; ".join(conflicts[:5])
            more = f" (+{len(conflicts) - 5} lainnya)" if len(conflicts) > 5 else ""
            raise ValueError(
                f"Konflik target asset antar skin dalam batch ({len(conflicts)} file): {sample}{more}. "
                "Jangan pilih dua skin untuk hero/slot yang sama, atau gunakan --allow-override."
            )

        device = self._select_device(device_serial=device_serial, package_override=package_override)
        if not device.package:
            raise AdbError(f"Mobile Legends package not detected on device {device.serial}.")
        if not device.assets_dir:
            raise AdbError(
                f"MLBB assets directory not found on {device.serial} for {device.package}. "
                "Launch the game at least once to initialize dragon2017/assets."
            )

        # Auto-restore previous active receipt cleanly before applying a new batch
        existing_receipt = self._load_receipt(device.serial)
        if existing_receipt is not None:
            self.log(
                "INFO",
                f"Active patch {existing_receipt.pack_id!r} detected; restoring originals before batch install...",
            )
            self.restore(device_serial=device.serial, dry_run=dry_run)

        safe_serial = device.serial.replace(":", "_").replace("/", "_")
        batch_stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        backup_root = self.backups_dir / safe_serial / f"batch_{batch_stamp}" / "originals"

        ordered_items = list(target_owner.values())
        total_files = len(ordered_items)
        self.log(
            "INFO",
            f"Starting batch patch of {len(loaded)} skin pack(s) ({total_files} total file(s)) on {device.serial}...",
        )

        records = self._sync_assets_to_device(
            device=device,
            ordered_items=ordered_items,
            backup_root=backup_root,
            dry_run=dry_run,
        )

        # Pre-probe portrait candidate files across all packs in one batched ADB shell call
        from mlskinpatcher.preview import extract_hero_id_from_bundles
        from mlskinpatcher.retarget import SKIN_SLOT_RE, compute_portrait_candidates

        reversed_loaded = list(reversed(loaded))
        hero_ids: list[int | None] = []
        portrait_probe_paths: list[str] = []
        for pdir, manifest in reversed_loaded:
            for entry in manifest.assets:
                t = entry.target
                if t.startswith("UI/android/Hero") and t.endswith("1.unity3d") and not t.endswith("_add.unity3d"):
                    portrait_probe_paths.append(posixpath.join(device.assets_dir, f"AstcInPack/{t}"))
            if SKIN_SLOT_RE.match(manifest.skin.strip()):
                hid = extract_hero_id_from_bundles(pdir)
                hero_ids.append(hid)
                if hid is not None:
                    srcs, btargets, astc = compute_portrait_candidates(hid, manifest.skin)
                    for rel in srcs + btargets + ([astc] if astc else []):
                        portrait_probe_paths.append(posixpath.join(device.assets_dir, rel))
            else:
                hero_ids.append(None)

        probed_portrait_set = set(portrait_probe_paths)
        existing_portrait_set = (
            self.adb.remote_exists_batch(device.serial, portrait_probe_paths)
            if portrait_probe_paths
            else set()
        )

        # Swap loading-screen portraits (later packs win if allow_override was used for same hero)
        for (pdir, manifest), hid in zip(reversed_loaded, hero_ids):
            self._patch_loading_portrait(
                device=device,
                manifest=manifest,
                pack_dir=pdir,
                backup_root=backup_root,
                records=records,
                dry_run=dry_run,
                precomputed_hero_id=hid,
                hero_id_known=True,
                existing_remote_set=existing_portrait_set,
                probed_remote_set=probed_portrait_set,
            )

        self._unmask_inpack_assets(
            device=device,
            patched_targets=[r.target for r in records],
            backup_root=backup_root,
            records=records,
            dry_run=dry_run,
        )

        pack_ids = [m.pack_id for _, m in loaded]
        pack_names = [m.name for _, m in loaded]
        batch_id = f"batch:{'+'.join(pack_ids)}"
        batch_name = f"Batch ({len(loaded)} skins): " + ", ".join(pack_names)

        receipt = PatchReceipt(
            pack_id=batch_id,
            pack_name=batch_name,
            pack_version="batch",
            device_serial=device.serial,
            package=device.package,
            assets_dir=device.assets_dir,
            installed_at=datetime.now(timezone.utc).isoformat(),
            files=records,
            pack_ids=pack_ids,
            pack_names=pack_names,
        )

        if not dry_run:
            self._save_receipt(receipt)

        self.log(
            "OK",
            f"Batch installed {len(loaded)} skin pack(s) ({len(records)} file(s)) on {device.serial}.",
        )
        return WorkerResult(
            ok=True,
            action="install-batch",
            message=f"Batch installed {len(loaded)} skin pack(s) ({len(records)} file(s)) on {device.serial}"
            + (" (dry-run)" if dry_run else ""),
            data={
                "dry_run": dry_run,
                "device": device.to_dict(),
                "pack_ids": pack_ids,
                "receipt": receipt.to_dict(),
            },
        )

    def restore(
        self,
        device_serial: str | None = None,
        dry_run: bool = False,
    ) -> WorkerResult:
        device = self._select_device(device_serial=device_serial)
        receipt = self._load_receipt(device.serial)
        if receipt is None:
            return WorkerResult(
                ok=True,
                action="restore",
                message=f"No active patch receipt found for device {device.serial}. Nothing to restore.",
                data={"device": device.to_dict(), "restored_files": 0},
            )

        restore_pairs: list[tuple[Path, str]] = []
        remove_paths: list[str] = []
        for rec in receipt.files:
            if rec.existed_before:
                if not rec.backup_relpath:
                    raise RuntimeError(f"Missing backup reference for {rec.target}")
                backup_file = self.work_dir / rec.backup_relpath
                if not dry_run and not backup_file.is_file():
                    raise FileNotFoundError(f"Backup file missing: {backup_file}")
                restore_pairs.append((backup_file, rec.remote_path))
            else:
                remove_paths.append(rec.remote_path)

        restored_count = len(restore_pairs)
        removed_count = len(remove_paths)

        if not dry_run:
            if restore_pairs:
                self.log("INFO", f"Restoring {restored_count} original file(s) to {device.serial}...")
                last_rest_logged = 0

                def _on_restore(done: int, total: int) -> None:
                    nonlocal last_rest_logged
                    if done == total or done - last_rest_logged >= 50:
                        self.log("INFO", f"Restored {done}/{total} original file(s)...")
                        last_rest_logged = done

                self.adb.push_batch(device.serial, restore_pairs, on_progress=_on_restore)
            if remove_paths:
                self.log("INFO", f"Removing {removed_count} added file(s) from {device.serial}...")
                self.adb.remove_batch(device.serial, remove_paths)

        if not dry_run:
            receipt_path = self._receipt_path(device.serial)
            if receipt_path.exists():
                receipt_path.unlink()

        self.log(
            "OK",
            f"Restored {restored_count} original file(s) and removed {removed_count} added file(s) on {device.serial}.",
        )
        return WorkerResult(
            ok=True,
            action="restore",
            message=f"Restored device {device.serial} ({restored_count} restored, {removed_count} removed)"
            + (" (dry-run)" if dry_run else ""),
            data={
                "dry_run": dry_run,
                "device": device.to_dict(),
                "pack_id": receipt.pack_id,
                "restored_files": restored_count,
                "removed_files": removed_count,
            },
        )
