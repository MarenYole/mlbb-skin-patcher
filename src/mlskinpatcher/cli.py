"""Worker CLI implementing the Celeslib GUI <-> worker JSON protocol."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import TextIO

from mlskinpatcher import __version__
from mlskinpatcher.adb import AdbClient, AdbError
from mlskinpatcher.glossary import SkinGlossary
from mlskinpatcher.ios_convert import convert_packs_to_ios
from mlskinpatcher.models import ROLE_GROUP_LABELS, WorkerResult, normalize_group_id
from mlskinpatcher.patcher import AndroidSkinPatcher, load_and_validate_pack
from mlskinpatcher.retarget import (
    GAMERES_ALT_MAP_FILENAME,
    detect_special_transform_models,
    extract_gameres_alt_map,
    prepare_retargeted_packs,
)

_WINE_DRIVE_Z_RE = re.compile(r"^[Zz]:[\\/](.*)$")
_LOG_FH: TextIO | None = None


def _normalize_wine_path(path: Path | None) -> Path | None:
    """Convert Wine Z:\\... paths into native POSIX /... paths when running on Linux."""
    if path is None:
        return None
    if os.name == "posix":
        raw = str(path)
        m = _WINE_DRIVE_Z_RE.match(raw)
        if m:
            posix_tail = m.group(1).replace("\\", "/")
            return Path("/" + posix_tail.lstrip("/"))
    return path


def _log(level: str, message: str) -> None:
    line = f"[{level}] {message}"
    print(line, flush=True)
    if _LOG_FH is not None:
        try:
            _LOG_FH.write(line + "\n")
            _LOG_FH.flush()
        except OSError:
            pass


def _write_result(result_path: Path | None, result: WorkerResult) -> None:
    payload = json.dumps(result.to_dict(), indent=2, ensure_ascii=False)
    if result_path is not None:
        result_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = result_path.with_suffix(result_path.suffix + ".tmp")
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, result_path)


class _WorkerHeartbeat:
    """Background daemon that periodically updates a heartbeat file while ml-worker is running."""

    def __init__(self, path: Path | None, interval_sec: float = 2.0) -> None:
        self.path = path
        self.interval_sec = interval_sec
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _beat(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(f"{os.getpid()} {int(time.time())}\n", encoding="utf-8")
        except OSError:
            pass

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_sec):
            self._beat()

    def start(self) -> None:
        if self.path is None:
            return
        self._beat()
        self._thread = threading.Thread(target=self._loop, name="ml-worker-heartbeat", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self.path is None:
            return
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ml-worker",
        description="Android MLBB Skin Patcher worker CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--work", type=Path, default=Path("work"), help="Working directory for backups, receipts & glossary")
        p.add_argument("--result", type=Path, default=None, help="Optional path to write structured result.json")
        p.add_argument("--log-file", type=Path, default=None, help="Optional path to mirror live worker logs (used by Wine GUI)")
        p.add_argument("--heartbeat-file", type=Path, default=None, help="Optional path periodically touched while worker is alive (used by Wine GUI)")

    p_scan = sub.add_parser("scan", help="Scan connected Android devices via ADB")
    add_common(p_scan)

    p_status = sub.add_parser("status", help="Inspect device and active patch status")
    add_common(p_status)
    p_status.add_argument("--device", default=None, help="Target ADB device serial")
    p_status.add_argument("--package", default=None, help="Override MLBB package name")

    p_val = sub.add_parser("validate-pack", help="Validate a skin pack folder and manifest.json")
    add_common(p_val)
    p_val.add_argument("--pack", type=Path, required=True, help="Path to skin pack directory")

    p_inst = sub.add_parser("install", help="Backup originals and install one or more skin packs to Android")
    add_common(p_inst)
    p_inst.add_argument("--pack", type=Path, action="append", default=[], help="Path to skin pack directory (repeatable for batch)")
    p_inst.add_argument("--pack-id", action="append", default=[], help="Saved pack_id from local skin glossary (repeatable for batch)")
    p_inst.add_argument("--group", action="append", default=[], help="Install all skins in an MLBB role group (jungle, mid_laner, gold_laner, exp_laner, roamer; repeatable)")
    p_inst.add_argument("--selected", action="store_true", help="Install all skins currently selected in the glossary batch queue")
    p_inst.add_argument("--allow-override", action="store_true", help="Allow later packs in a batch to override overlapping target files")
    p_inst.add_argument("--no-retarget", action="store_true", help="Disable automatic skinNN -> base-slot retargeting")
    p_inst.add_argument(
        "--form",
        choices=("normal", "special"),
        default="normal",
        help="Model form for dual-form skins (special promotes skin-exclusive transform model into base slot)",
    )
    p_inst.add_argument("--device", default=None, help="Target ADB device serial")
    p_inst.add_argument("--package", default=None, help="Override MLBB package name")
    p_inst.add_argument("--dry-run", action="store_true", help="Validate and simulate without modifying device")

    p_batch = sub.add_parser("install-batch", help="Batch install multiple selected skin packs in one backup/receipt")
    add_common(p_batch)
    p_batch.add_argument("--pack", type=Path, action="append", default=[], help="Path to skin pack directory (repeatable)")
    p_batch.add_argument("--pack-id", action="append", default=[], help="Saved pack_id from glossary (repeatable)")
    p_batch.add_argument("--group", action="append", default=[], help="Install all skins in an MLBB role group (jungle, mid_laner, gold_laner, exp_laner, roamer; repeatable)")
    p_batch.add_argument("--selected", action="store_true", help="Use skins selected in the glossary queue")
    p_batch.add_argument("--allow-override", action="store_true", help="Allow later packs in batch to override colliding targets")
    p_batch.add_argument("--no-retarget", action="store_true", help="Disable automatic skinNN -> base-slot retargeting")
    p_batch.add_argument(
        "--form",
        choices=("normal", "special"),
        default="normal",
        help="Model form for dual-form skins (special promotes skin-exclusive transform model into base slot)",
    )
    p_batch.add_argument("--device", default=None, help="Target ADB device serial")
    p_batch.add_argument("--package", default=None, help="Override MLBB package name")
    p_batch.add_argument("--dry-run", action="store_true", help="Validate and simulate without modifying device")

    p_rest = sub.add_parser("restore", help="Restore original MLBB assets from backup receipt")
    add_common(p_rest)
    p_rest.add_argument("--device", default=None, help="Target ADB device serial")
    p_rest.add_argument("--dry-run", action="store_true", help="Simulate restore without modifying device")

    p_ios = sub.add_parser(
        "convert-ios",
        help="Auto-convert Android skin pack(s), batch selection, or role group into an iPhone/iOS Metal ZIP pack",
    )
    add_common(p_ios)
    p_ios.add_argument("--pack", type=Path, action="append", default=[], help="Path to Android skin pack directory (repeatable)")
    p_ios.add_argument("--pack-id", action="append", default=[], help="Saved pack_id from local skin glossary (repeatable)")
    p_ios.add_argument("--group", action="append", default=[], help="Convert all skins in an MLBB role group (repeatable)")
    p_ios.add_argument("--selected", action="store_true", help="Convert all skins currently selected in the glossary batch queue")
    p_ios.add_argument("--out", type=Path, default=None, help="Output .zip path (defaults to work/ios_exports/<name>_ios.zip)")
    p_ios.add_argument("--out-dir", type=Path, default=None, help="Optional extracted iOS pack output directory")
    p_ios.add_argument("--allow-override", action="store_true", help="Allow later packs to override overlapping iOS target paths")
    p_ios.add_argument("--no-retarget", action="store_true", help="Skip automatic skinNN -> base-slot retargeting before iOS conversion")
    p_ios.add_argument(
        "--form",
        choices=("normal", "special"),
        default="normal",
        help="Model form for dual-form skins when retargeting",
    )
    p_ios.add_argument("--no-verify", action="store_true", help="Skip post-conversion strict iOS binary verification")

    p_self = sub.add_parser("self-test", help="Verify worker runtime and ADB availability")
    add_common(p_self)

    p_sync = sub.add_parser(
        "sync-resmap",
        help="Pull official Document/android/GameResAlternative.unity3d (read-only) to build exact skin->base lookup map",
    )
    add_common(p_sync)
    p_sync.add_argument("--device", default=None, help="Target ADB device serial")
    p_sync.add_argument("--package", default=None, help="Override MLBB package name")
    p_sync.add_argument(
        "--bundle",
        type=Path,
        default=None,
        help="Optional local GameResAlternative.unity3d path (skips ADB pull)",
    )

    # Skin Glossary subcommands
    p_gloss = sub.add_parser("glossary", help="Manage reusable user-uploaded skin glossary")
    g_sub = p_gloss.add_subparsers(dest="glossary_cmd", required=True)

    g_add = g_sub.add_parser("add", help="Upload/import a skin pack folder or .zip into the glossary")
    add_common(g_add)
    g_add.add_argument("--source", type=Path, required=True, help="Skin pack directory or .zip archive")
    g_add.add_argument("--pack-id", default=None, help="Custom pack_id slug")
    g_add.add_argument("--name", default=None, help="Display name for the skin pack")
    g_add.add_argument("--hero", default=None, help="Hero name (e.g. Alucard, Gusion)")
    g_add.add_argument("--skin", default=None, help="Skin name (e.g. Obsidian Blade)")
    g_add.add_argument("--version", default=None, help="Pack version (default: 1.0.0)")
    g_add.add_argument("--game-version", default=None, help="Target MLBB game version")
    g_add.add_argument("--author", default=None, help="Pack creator/uploader")
    g_add.add_argument("--notes", default=None, help="Optional notes")
    g_add.add_argument("--tag", action="append", default=[], help="Tag label (repeatable)")
    g_add.add_argument("--group", action="append", default=[], help="Assign to MLBB role group: jungle, mid_laner, gold_laner, exp_laner, roamer (repeatable)")
    g_add.add_argument("--no-auto-group", action="store_true", help="Disable automatic MLBB hero role group detection on upload")
    g_add.add_argument("--overwrite", action="store_true", help="Overwrite if pack_id already exists")

    g_list = g_sub.add_parser("list", help="List and search saved skins in the glossary")
    add_common(g_list)
    g_list.add_argument("--hero", default=None, help="Filter by hero name")
    g_list.add_argument("--search", default=None, help="Search across name, hero, skin, tags, groups, notes")
    g_list.add_argument("--tag", default=None, help="Filter by exact tag")
    g_list.add_argument("--group", default=None, help="Filter by MLBB role group (jungle, mid_laner, gold_laner, exp_laner, roamer)")

    g_get = g_sub.add_parser("get", help="Show details of a saved skin pack")
    add_common(g_get)
    g_get.add_argument("--pack-id", required=True, help="Pack ID to inspect")

    g_rm = g_sub.add_parser("remove", help="Delete a skin pack from the glossary")
    add_common(g_rm)
    g_rm.add_argument("--pack-id", required=True, help="Pack ID to remove")

    g_exp = g_sub.add_parser("export", help="Export a saved glossary pack to a portable .zip")
    add_common(g_exp)
    g_exp.add_argument("--pack-id", required=True, help="Pack ID to export")
    g_exp.add_argument("--out", type=Path, required=True, help="Output .zip file path")

    g_sel = g_sub.add_parser("select", help="Select skin pack(s) for batch patching")
    add_common(g_sel)
    g_sel.add_argument("--pack-id", action="append", default=[], help="Pack ID to select (repeatable)")
    g_sel.add_argument("--group", default=None, help="Select all skins in an MLBB role group")
    g_sel.add_argument("--all", action="store_true", help="Select all skins in the glossary")

    g_unsel = g_sub.add_parser("unselect", help="Unselect skin pack(s) from batch patching")
    add_common(g_unsel)
    g_unsel.add_argument("--pack-id", action="append", default=[], help="Pack ID to unselect (repeatable)")
    g_unsel.add_argument("--group", default=None, help="Unselect all skins in an MLBB role group")
    g_unsel.add_argument("--all", action="store_true", help="Clear all selected skins")

    g_tog = g_sub.add_parser("toggle", help="Toggle batch selection for a single skin pack")
    add_common(g_tog)
    g_tog.add_argument("--pack-id", required=True, help="Pack ID to toggle")

    g_queue = g_sub.add_parser("queue", help="List skins currently selected for batch patching")
    add_common(g_queue)

    g_prev = g_sub.add_parser("refresh-previews", help="Generate or refresh preview.png images for glossary packs")
    add_common(g_prev)
    g_prev.add_argument("--overwrite", action="store_true", help="Regenerate previews even if preview.png already exists")

    # Role group management subcommands
    g_grp = g_sub.add_parser("group", help="Manage MLBB hero role groups (jungle, mid_laner, gold_laner, exp_laner, roamer)")
    grp_sub = g_grp.add_subparsers(dest="group_cmd", required=True)

    grp_list = grp_sub.add_parser("list", help="List all 5 MLBB role groups and member counts")
    add_common(grp_list)

    grp_show = grp_sub.add_parser("show", help="Show all skins assigned to a role group")
    add_common(grp_show)
    grp_show.add_argument("--group", required=True, help="Role group: jungle, mid_laner, gold_laner, exp_laner, roamer")

    grp_add = grp_sub.add_parser("add", help="Add skin pack(s) to an MLBB role group")
    add_common(grp_add)
    grp_add.add_argument("--group", required=True, help="Target role group: jungle, mid_laner, gold_laner, exp_laner, roamer")
    grp_add.add_argument("--pack-id", action="append", default=[], help="Pack ID to add (repeatable)")
    grp_add.add_argument("--selected", action="store_true", help="Add all skins currently selected in the batch queue")

    grp_rm = grp_sub.add_parser("remove", help="Remove skin pack(s) from an MLBB role group")
    add_common(grp_rm)
    grp_rm.add_argument("--group", required=True, help="Target role group: jungle, mid_laner, gold_laner, exp_laner, roamer")
    grp_rm.add_argument("--pack-id", action="append", default=[], help="Pack ID to remove (repeatable)")
    grp_rm.add_argument("--selected", action="store_true", help="Remove all skins currently selected in the batch queue")

    grp_tog = grp_sub.add_parser("toggle", help="Toggle a skin pack in/out of an MLBB role group")
    add_common(grp_tog)
    grp_tog.add_argument("--group", required=True, help="Target role group: jungle, mid_laner, gold_laner, exp_laner, roamer")
    grp_tog.add_argument("--pack-id", required=True, help="Pack ID to toggle")

    grp_set = grp_sub.add_parser("set", help="Set exact role group(s) for a skin pack")
    add_common(grp_set)
    grp_set.add_argument("--pack-id", required=True, help="Pack ID to update")
    grp_set.add_argument("--group", action="append", default=[], help="Role group to assign (repeatable)")
    grp_set.add_argument("--clear", action="store_true", help="Remove the skin pack from all role groups")

    grp_clear = grp_sub.add_parser("clear", help="Remove all skins from an MLBB role group")
    add_common(grp_clear)
    grp_clear.add_argument("--group", required=True, help="Role group to clear")

    grp_auto = grp_sub.add_parser("auto", help="Auto-assign glossary skins to MLBB role groups by hero name/codename")
    add_common(grp_auto)
    grp_auto.add_argument("--pack-id", action="append", default=[], help="Limit auto-assign to specific pack_id(s) (repeatable)")
    grp_auto.add_argument("--selected", action="store_true", help="Limit auto-assign to skins currently selected in the batch queue")
    grp_auto.add_argument("--overwrite", action="store_true", help="Overwrite existing manual role group assignments")

    return parser


def run_cli(argv: list[str] | None = None, adb: AdbClient | None = None) -> int:
    global _LOG_FH
    parser = build_parser()
    args = parser.parse_args(argv)

    work_dir = _normalize_wine_path(args.work)
    assert work_dir is not None
    result_path = _normalize_wine_path(args.result)
    log_file_path = _normalize_wine_path(args.log_file)
    heartbeat_path = _normalize_wine_path(getattr(args, "heartbeat_file", None))

    if hasattr(args, "pack") and isinstance(args.pack, Path):
        args.pack = _normalize_wine_path(args.pack)
    elif hasattr(args, "pack") and isinstance(args.pack, list):
        args.pack = [_normalize_wine_path(p) for p in args.pack]
    if hasattr(args, "source") and isinstance(args.source, Path):
        args.source = _normalize_wine_path(args.source)
    if hasattr(args, "out") and isinstance(args.out, Path):
        args.out = _normalize_wine_path(args.out)
    if hasattr(args, "out_dir") and isinstance(args.out_dir, Path):
        args.out_dir = _normalize_wine_path(args.out_dir)
    if hasattr(args, "bundle") and isinstance(args.bundle, Path):
        args.bundle = _normalize_wine_path(args.bundle)

    client = adb or AdbClient()
    patcher = AndroidSkinPatcher(adb=client, work_dir=work_dir, log=_log)
    glossary = SkinGlossary(work_dir=work_dir)

    if log_file_path is not None:
        log_file_path.parent.mkdir(parents=True, exist_ok=True)
        _LOG_FH = log_file_path.open("a", encoding="utf-8")

    heartbeat = _WorkerHeartbeat(heartbeat_path)
    heartbeat.start()

    try:
        if args.command == "self-test":
            adb_ok = client.is_available()
            _log("INFO", f"ml-worker v{__version__} runtime OK")
            _log("OK" if adb_ok else "WARN", f"ADB available: {adb_ok}")
            res = WorkerResult(
                ok=True,
                action="self-test",
                message=f"ml-worker v{__version__} ready (adb_available={adb_ok})",
                data={"version": __version__, "adb_available": adb_ok},
            )
        elif args.command == "sync-resmap":
            import posixpath

            out_map = work_dir / GAMERES_ALT_MAP_FILENAME
            local_bundle: Path | None = args.bundle
            tmp_pulled: Path | None = None
            if local_bundle is None:
                device = patcher._select_device(device_serial=args.device, package_override=args.package)
                if not device.assets_dir:
                    raise AdbError(f"MLBB assets directory not found on {device.serial}.")
                remote_bundle = posixpath.join(device.assets_dir, "Document/android/GameResAlternative.unity3d")
                if not client.remote_exists(device.serial, remote_bundle):
                    raise FileNotFoundError(f"Remote bundle not found on device: {remote_bundle}")
                tmp_pulled = work_dir / "_tmp_GameResAlternative.unity3d"
                _log("INFO", f"Pulling official GameResAlternative.unity3d from {device.serial} (read-only)...")
                client.pull(device.serial, remote_bundle, tmp_pulled)
                local_bundle = tmp_pulled
            try:
                mapping = extract_gameres_alt_map(local_bundle, out_json=out_map)
            finally:
                if tmp_pulled is not None:
                    tmp_pulled.unlink(missing_ok=True)
            _log("OK", f"Synced {len(mapping):,} official MLBB skin->base asset mappings -> {out_map}")
            res = WorkerResult(
                ok=True,
                action="sync-resmap",
                message=f"Synced {len(mapping)} official MLBB asset mappings.",
                data={"entry_count": len(mapping), "output": str(out_map)},
            )
        elif args.command == "scan":
            devices = patcher.scan()
            for dev in devices:
                _log(
                    "OK" if dev.assets_dir else "INFO",
                    f"Device {dev.serial} [{dev.state}] model={dev.model or '-'} pkg={dev.package or '-'} assets={dev.assets_dir or '-'}",
                )
            res = WorkerResult(
                ok=True,
                action="scan",
                message=f"Discovered {len(devices)} Android device(s).",
                data={"devices": [d.to_dict() for d in devices]},
            )
        elif args.command == "status":
            res = patcher.status(device_serial=args.device, package_override=args.package)
            _log("OK", res.message)
        elif args.command == "validate-pack":
            manifest = load_and_validate_pack(args.pack)
            special_models = detect_special_transform_models(manifest)
            _log("OK", f"Skin pack valid: {manifest.name} v{manifest.version} ({len(manifest.assets)} asset(s))")
            if special_models:
                _log("INFO", f"Skin-exclusive transform model(s): {', '.join(special_models)}")
            res = WorkerResult(
                ok=True,
                action="validate-pack",
                message=f"Valid skin pack: {manifest.name} v{manifest.version}",
                data={
                    "manifest": manifest.to_dict(),
                    "special_transform_models": special_models,
                },
            )
        elif args.command in ("install", "install-batch"):
            pack_dirs: list[Path] = []
            seen_glossary_ids: set[str] = set()

            def _append_glossary_pack(pid: str) -> None:
                if pid not in seen_glossary_ids:
                    seen_glossary_ids.add(pid)
                    pack_dirs.append(glossary.resolve_pack_dir(pid))

            if args.selected:
                selected_entries = glossary.get_selected()
                if not selected_entries:
                    raise ValueError(
                        "Belum ada skin yang dipilih untuk batch patch. Centang skin di GUI atau jalankan 'glossary select'."
                    )
                for entry in selected_entries:
                    _append_glossary_pack(entry.pack_id)
            for grp_name in args.group:
                gid = normalize_group_id(grp_name)
                grp_entries = glossary.get_group_entries(gid)
                if not grp_entries:
                    raise ValueError(
                        f"Grup role {ROLE_GROUP_LABELS[gid]!r} masih kosong. Tambahkan skin terlebih dahulu."
                    )
                for entry in grp_entries:
                    _append_glossary_pack(entry.pack_id)
            for p in args.pack:
                pack_dirs.append(p)
            for pid in args.pack_id:
                _append_glossary_pack(pid)

            if not pack_dirs:
                raise ValueError("Tentukan --pack, --pack-id, --group, atau --selected untuk menjalankan install.")

            if not getattr(args, "no_retarget", False):
                retarget_cache = work_dir / "retargeted"
                retarget_form = getattr(args, "form", "normal")
                pack_dirs = prepare_retargeted_packs(
                    pack_dirs,
                    cache_root=retarget_cache,
                    log=_log,
                    form=retarget_form,
                )

            if len(pack_dirs) == 1 and args.command == "install":
                res = patcher.install(
                    pack_dir=pack_dirs[0],
                    device_serial=args.device,
                    package_override=args.package,
                    dry_run=args.dry_run,
                )
            else:
                res = patcher.install_batch(
                    pack_dirs=pack_dirs,
                    device_serial=args.device,
                    package_override=args.package,
                    dry_run=args.dry_run,
                    allow_override=args.allow_override,
                )
        elif args.command == "restore":
            res = patcher.restore(
                device_serial=args.device,
                dry_run=args.dry_run,
            )
        elif args.command == "convert-ios":
            pack_dirs = []
            seen_glossary_ids = set()

            def _append_ios_glossary_pack(pid: str) -> None:
                if pid not in seen_glossary_ids:
                    seen_glossary_ids.add(pid)
                    pack_dirs.append(glossary.resolve_pack_dir(pid))

            if args.selected:
                selected_entries = glossary.get_selected()
                if not selected_entries:
                    raise ValueError(
                        "Belum ada skin yang dipilih untuk konversi iOS. Centang skin di GUI atau jalankan 'glossary select'."
                    )
                for entry in selected_entries:
                    _append_ios_glossary_pack(entry.pack_id)
            for grp_name in args.group:
                gid = normalize_group_id(grp_name)
                grp_entries = glossary.get_group_entries(gid)
                if not grp_entries:
                    raise ValueError(
                        f"Grup role {ROLE_GROUP_LABELS[gid]!r} masih kosong. Tambahkan skin terlebih dahulu."
                    )
                for entry in grp_entries:
                    _append_ios_glossary_pack(entry.pack_id)
            for p in args.pack:
                pack_dirs.append(p)
            for pid in args.pack_id:
                _append_ios_glossary_pack(pid)

            if not pack_dirs:
                raise ValueError("Tentukan --pack, --pack-id, --group, atau --selected untuk menjalankan convert-ios.")

            conv = convert_packs_to_ios(
                pack_dirs=pack_dirs,
                out_zip=args.out,
                out_dir=args.out_dir,
                work_dir=work_dir,
                retarget=not args.no_retarget,
                form=args.form,
                allow_override=args.allow_override,
                verify=not args.no_verify,
                log=_log,
            )
            res = WorkerResult(
                ok=True,
                action="convert-ios",
                message=f"Converted {len(conv.pack_ids)} skin pack(s) to iOS ZIP: {conv.output_zip}",
                data=conv.to_dict(),
            )
        elif args.command == "glossary":
            if args.glossary_cmd == "add":
                entry = glossary.add(
                    source=args.source,
                    pack_id=args.pack_id,
                    name=args.name,
                    hero=args.hero,
                    skin=args.skin,
                    version=args.version,
                    game_version=args.game_version,
                    author=args.author,
                    notes=args.notes,
                    tags=args.tag,
                    groups=args.group,
                    auto_group=not args.no_auto_group,
                    overwrite=args.overwrite,
                )
                groups_str = (
                    f" groups={','.join(ROLE_GROUP_LABELS.get(g, g) for g in entry.groups)}"
                    if entry.groups
                    else ""
                )
                _log(
                    "OK",
                    f"Saved to glossary: [{entry.pack_id}] {entry.hero} - {entry.skin} ({entry.asset_count} asset(s), {entry.total_bytes:,} bytes){groups_str}",
                )
                res = WorkerResult(
                    ok=True,
                    action="glossary:add",
                    message=f"Saved skin pack {entry.pack_id!r} to glossary.",
                    data={"entry": entry.to_dict()},
                )
            elif args.glossary_cmd == "list":
                entries = glossary.list(hero=args.hero, search=args.search, tag=args.tag, group=args.group)
                if not entries:
                    _log("INFO", "Glossary kosong / tidak ada skin yang cocok.")
                for e in entries:
                    mark = "[x]" if e.selected else "[ ]"
                    prev_flag = " [IMG]" if e.preview_relpath else ""
                    groups_str = (
                        f" groups={','.join(ROLE_GROUP_LABELS.get(g, g) for g in e.groups)}"
                        if e.groups
                        else ""
                    )
                    tags_str = f" tags={','.join(e.tags)}" if e.tags else ""
                    _log(
                        "INFO",
                        f"{mark} [{e.pack_id}] {e.hero} - {e.skin} (v{e.version}, {e.asset_count} file(s)){prev_flag}{groups_str}{tags_str}",
                    )
                res = WorkerResult(
                    ok=True,
                    action="glossary:list",
                    message=f"Found {len(entries)} skin pack(s) in glossary.",
                    data={"entries": [e.to_dict() for e in entries]},
                )
            elif args.glossary_cmd == "get":
                entry = glossary.get(args.pack_id)
                _log("OK", f"[{entry.pack_id}] {entry.name} ({entry.hero} - {entry.skin})")
                res = WorkerResult(
                    ok=True,
                    action="glossary:get",
                    message=f"Glossary entry {entry.pack_id!r}.",
                    data={"entry": entry.to_dict()},
                )
            elif args.glossary_cmd == "remove":
                removed = glossary.remove(args.pack_id)
                _log("OK", f"Removed {removed.pack_id!r} from glossary.")
                res = WorkerResult(
                    ok=True,
                    action="glossary:remove",
                    message=f"Removed {removed.pack_id!r} from glossary.",
                    data={"removed": removed.to_dict()},
                )
            elif args.glossary_cmd == "export":
                out_path = glossary.export_zip(args.pack_id, args.out)
                _log("OK", f"Exported {args.pack_id!r} -> {out_path}")
                res = WorkerResult(
                    ok=True,
                    action="glossary:export",
                    message=f"Exported {args.pack_id!r} to {out_path}.",
                    data={"pack_id": args.pack_id, "output": str(out_path)},
                )
            elif args.glossary_cmd == "select":
                if args.all:
                    updated = glossary.select_all(True)
                    _log("OK", f"Selected all {len(updated)} skin pack(s) for batch patch.")
                elif args.group:
                    gid = normalize_group_id(args.group)
                    updated = glossary.select_group(gid, True)
                    _log("OK", f"Selected {len(updated)} skin pack(s) in group {ROLE_GROUP_LABELS[gid]} for batch patch.")
                else:
                    if not args.pack_id:
                        raise ValueError("Specify --pack-id <id>, --group <role>, or --all.")
                    updated = glossary.set_selected(args.pack_id, True)
                    _log("OK", f"Selected {len(updated)} skin pack(s) for batch patch.")
                res = WorkerResult(
                    ok=True,
                    action="glossary:select",
                    message=f"Selected {len(updated)} skin pack(s).",
                    data={"selected": [e.pack_id for e in glossary.get_selected()]},
                )
            elif args.glossary_cmd == "unselect":
                if args.all:
                    glossary.select_all(False)
                    _log("OK", "Cleared all batch patch selections.")
                elif args.group:
                    gid = normalize_group_id(args.group)
                    updated = glossary.select_group(gid, False)
                    _log("OK", f"Unselected {len(updated)} skin pack(s) in group {ROLE_GROUP_LABELS[gid]}.")
                else:
                    if not args.pack_id:
                        raise ValueError("Specify --pack-id <id>, --group <role>, or --all.")
                    updated = glossary.set_selected(args.pack_id, False)
                    _log("OK", f"Unselected {len(updated)} skin pack(s).")
                res = WorkerResult(
                    ok=True,
                    action="glossary:unselect",
                    message="Updated batch selection.",
                    data={"selected": [e.pack_id for e in glossary.get_selected()]},
                )
            elif args.glossary_cmd == "toggle":
                entry = glossary.toggle_selected(args.pack_id)
                state = "SELECTED" if entry.selected else "UNSELECTED"
                _log("OK", f"[{entry.pack_id}] {entry.hero} - {entry.skin} -> {state}")
                res = WorkerResult(
                    ok=True,
                    action="glossary:toggle",
                    message=f"Toggled {entry.pack_id!r} to {state}.",
                    data={"entry": entry.to_dict(), "selected": [e.pack_id for e in glossary.get_selected()]},
                )
            elif args.glossary_cmd == "queue":
                queued = glossary.get_selected()
                if not queued:
                    _log("INFO", "Antrean batch patch kosong.")
                for e in queued:
                    _log("INFO", f"[x] [{e.pack_id}] {e.hero} - {e.skin} ({e.asset_count} file(s))")
                res = WorkerResult(
                    ok=True,
                    action="glossary:queue",
                    message=f"{len(queued)} skin pack(s) queued for batch patch.",
                    data={"entries": [e.to_dict() for e in queued]},
                )
            elif args.glossary_cmd == "refresh-previews":
                count = glossary.refresh_previews(overwrite=args.overwrite)
                _log("OK", f"Generated/updated {count} skin preview image(s).")
                res = WorkerResult(
                    ok=True,
                    action="glossary:refresh-previews",
                    message=f"Refreshed {count} preview image(s).",
                    data={"refreshed": count},
                )
            elif args.glossary_cmd == "group":
                if args.group_cmd == "list":
                    groups_info = glossary.list_groups()
                    for ginfo in groups_info:
                        _log("INFO", f"[{ginfo['group_id']}] {ginfo['label']}: {ginfo['count']} skin")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:list",
                        message=f"Listed {len(groups_info)} MLBB role group(s).",
                        data={"groups": groups_info},
                    )
                elif args.group_cmd == "show":
                    gid = normalize_group_id(args.group)
                    entries = glossary.get_group_entries(gid)
                    if not entries:
                        _log("INFO", f"Grup {ROLE_GROUP_LABELS[gid]} masih kosong.")
                    for e in entries:
                        mark = "[x]" if e.selected else "[ ]"
                        _log("INFO", f"{mark} [{e.pack_id}] {e.hero} - {e.skin} ({e.asset_count} file(s))")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:show",
                        message=f"Group {ROLE_GROUP_LABELS[gid]} has {len(entries)} skin pack(s).",
                        data={
                            "group_id": gid,
                            "label": ROLE_GROUP_LABELS[gid],
                            "entries": [e.to_dict() for e in entries],
                        },
                    )
                elif args.group_cmd == "add":
                    gid = normalize_group_id(args.group)
                    target_ids = list(args.pack_id)
                    if args.selected:
                        target_ids.extend(e.pack_id for e in glossary.get_selected())
                    target_ids = list(dict.fromkeys(target_ids))
                    if not target_ids:
                        raise ValueError("Specify --pack-id <id> or --selected.")
                    updated = glossary.add_to_group(gid, target_ids)
                    _log("OK", f"Added {len(updated)} skin pack(s) to group {ROLE_GROUP_LABELS[gid]}.")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:add",
                        message=f"Added {len(updated)} skin pack(s) to {ROLE_GROUP_LABELS[gid]}.",
                        data={
                            "group_id": gid,
                            "label": ROLE_GROUP_LABELS[gid],
                            "entries": [e.to_dict() for e in updated],
                        },
                    )
                elif args.group_cmd == "remove":
                    gid = normalize_group_id(args.group)
                    target_ids = list(args.pack_id)
                    if args.selected:
                        target_ids.extend(e.pack_id for e in glossary.get_selected())
                    target_ids = list(dict.fromkeys(target_ids))
                    if not target_ids:
                        raise ValueError("Specify --pack-id <id> or --selected.")
                    updated = glossary.remove_from_group(gid, target_ids)
                    _log("OK", f"Removed {len(updated)} skin pack(s) from group {ROLE_GROUP_LABELS[gid]}.")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:remove",
                        message=f"Removed {len(updated)} skin pack(s) from {ROLE_GROUP_LABELS[gid]}.",
                        data={
                            "group_id": gid,
                            "label": ROLE_GROUP_LABELS[gid],
                            "entries": [e.to_dict() for e in updated],
                        },
                    )
                elif args.group_cmd == "toggle":
                    gid = normalize_group_id(args.group)
                    entry, is_member = glossary.toggle_group(gid, args.pack_id)
                    verb = "added to" if is_member else "removed from"
                    _log("OK", f"[{entry.pack_id}] {entry.hero} - {entry.skin} {verb} {ROLE_GROUP_LABELS[gid]}.")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:toggle",
                        message=f"{entry.pack_id!r} {verb} {ROLE_GROUP_LABELS[gid]}.",
                        data={
                            "group_id": gid,
                            "label": ROLE_GROUP_LABELS[gid],
                            "in_group": is_member,
                            "entry": entry.to_dict(),
                        },
                    )
                elif args.group_cmd == "set":
                    target_groups = [] if args.clear else list(args.group)
                    if not args.clear and not target_groups:
                        raise ValueError("Specify one or more --group <role> values, or pass --clear.")
                    entry = glossary.set_groups(args.pack_id, target_groups)
                    labels = ", ".join(ROLE_GROUP_LABELS[g] for g in entry.groups) or "none"
                    _log("OK", f"[{entry.pack_id}] role groups set to: {labels}")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:set",
                        message=f"Updated role groups for {entry.pack_id!r}.",
                        data={"entry": entry.to_dict()},
                    )
                elif args.group_cmd == "clear":
                    gid = normalize_group_id(args.group)
                    removed_count = glossary.clear_group(gid)
                    _log("OK", f"Cleared {removed_count} skin pack(s) from group {ROLE_GROUP_LABELS[gid]}.")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:clear",
                        message=f"Cleared group {ROLE_GROUP_LABELS[gid]} ({removed_count} removed).",
                        data={
                            "group_id": gid,
                            "label": ROLE_GROUP_LABELS[gid],
                            "removed_count": removed_count,
                        },
                    )
                elif args.group_cmd == "auto":
                    target_ids_opt: list[str] | None = None
                    if args.pack_id or args.selected:
                        collected = list(args.pack_id)
                        if args.selected:
                            collected.extend(e.pack_id for e in glossary.get_selected())
                        target_ids_opt = list(dict.fromkeys(collected))
                        if not target_ids_opt:
                            raise ValueError("Tidak ada skin yang dipilih untuk auto-grup.")
                    summary = glossary.auto_assign_groups(target_ids_opt, overwrite=args.overwrite)
                    _log(
                        "OK",
                        f"Auto-grup selesai: {summary['assigned']} skin dikelompokkan, "
                        f"{summary['skipped_existing']} dilewati (sudah punya grup), "
                        f"{summary['unmatched']} tidak dikenali.",
                    )
                    for ginfo in summary["groups"]:
                        _log("INFO", f"  - {ginfo['label']}: {ginfo['count']} skin")
                    res = WorkerResult(
                        ok=True,
                        action="glossary:group:auto",
                        message=f"Auto-assigned {summary['assigned']} skin pack(s) to MLBB role groups.",
                        data=summary,
                    )
                else:
                    raise ValueError(f"Unsupported glossary group command: {args.group_cmd}")
            else:
                raise ValueError(f"Unsupported glossary command: {args.glossary_cmd}")
        else:
            raise ValueError(f"Unsupported command: {args.command}")

        _write_result(result_path, res)
        return 0 if res.ok else 1

    except Exception as exc:
        _log("ERR", str(exc))
        if args.command == "glossary" and args.glossary_cmd == "group":
            action_name = f"glossary:group:{args.group_cmd}"
        elif args.command == "glossary":
            action_name = f"glossary:{args.glossary_cmd}"
        else:
            action_name = args.command
        err_res = WorkerResult(
            ok=False,
            action=action_name,
            message=str(exc),
            errors=[str(exc)],
        )
        _write_result(result_path, err_res)
        return 1
    finally:
        heartbeat.stop()
        if _LOG_FH is not None:
            try:
                _LOG_FH.close()
            except OSError:
                pass
            _LOG_FH = None


def main() -> None:
    multiprocessing.freeze_support()
    sys.exit(run_cli())


if __name__ == "__main__":
    main()
