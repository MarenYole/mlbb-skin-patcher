#!/usr/bin/env python3
"""Build a standalone portable Windows x64 release bundle (GUI .exe + PyInstaller ml-worker.exe)."""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build"
DIST_DIR = ROOT / "dist"
BUNDLE_NAME = "ML-Android-Skin-Patcher-win64"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_gui import compile_gui


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_worker_exe(out_dir: Path) -> Path:
    """Bundle ml-worker into a standalone executable via PyInstaller."""
    pyinst_work = BUILD_DIR / "pyinstaller_work"
    pyinst_spec = BUILD_DIR / "pyinstaller_spec"
    entry_script = BUILD_DIR / "_ml_worker_entry.py"

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    entry_script.write_text(
        "from mlskinpatcher.cli import main\n\nif __name__ == '__main__':\n    main()\n",
        encoding="utf-8",
    )

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--console",
        "--name",
        "ml-worker",
        "--paths",
        str(ROOT / "src"),
        "--distpath",
        str(out_dir),
        "--workpath",
        str(pyinst_work),
        "--specpath",
        str(pyinst_spec),
        "--collect-all",
        "UnityPy",
        "--collect-all",
        "texture2ddecoder",
        "--collect-all",
        "etcpak",
        "--collect-all",
        "astc_encoder",
        "--collect-all",
        "fmod_toolkit",
        "--collect-all",
        "PIL",
        "--hidden-import",
        "lz4.block",
        "--hidden-import",
        "brotli",
        str(entry_script),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    exe_name = "ml-worker.exe" if os.name == "nt" else "ml-worker"
    worker_bin = out_dir / exe_name
    if not worker_bin.is_file():
        raise FileNotFoundError(f"Expected PyInstaller binary not found: {worker_bin}")
    print(f"Built standalone worker binary: {worker_bin} ({worker_bin.stat().st_size:,} bytes)")
    return worker_bin


def stage_portable_release(*, skip_worker: bool = False) -> Path:
    """Compile GUI + worker, stage portable folder, package ZIP, and write SHA256SUMS.txt."""
    gui_exe = compile_gui(BUILD_DIR / "ML-Android-Skin-Patcher.exe")

    stage_dir = DIST_DIR / BUNDLE_NAME
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(gui_exe, stage_dir / gui_exe.name)

    worker_bin: Path | None = None
    if not skip_worker:
        worker_bin = build_worker_exe(BUILD_DIR / "worker_dist")
        shutil.copy2(worker_bin, stage_dir / worker_bin.name)

        # Quick smoke test of the frozen worker executable
        smoke_work = BUILD_DIR / "smoke_work"
        if smoke_work.exists():
            shutil.rmtree(smoke_work)
        subprocess.run([str(stage_dir / worker_bin.name), "self-test", "--work", str(smoke_work)], check=True)
        subprocess.run(
            [str(stage_dir / worker_bin.name), "glossary", "group", "list", "--work", str(smoke_work)],
            check=True,
        )
        shutil.rmtree(smoke_work, ignore_errors=True)

    example_pack = ROOT / "packs" / "example_skin_pack"
    if example_pack.is_dir():
        shutil.copytree(example_pack, stage_dir / "packs" / "example_skin_pack")
    if (ROOT / "README.md").is_file():
        shutil.copy2(ROOT / "README.md", stage_dir / "README.md")

    # Also place standalone artifacts directly inside dist/ for release attachment
    shutil.copy2(gui_exe, DIST_DIR / gui_exe.name)
    if worker_bin is not None:
        shutil.copy2(worker_bin, DIST_DIR / worker_bin.name)

    zip_path = DIST_DIR / f"{BUNDLE_NAME}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(stage_dir.rglob("*")):
            if file_path.is_file():
                arcname = f"{BUNDLE_NAME}/{file_path.relative_to(stage_dir).as_posix()}"
                zf.write(file_path, arcname=arcname)

    checksum_targets = [zip_path, DIST_DIR / gui_exe.name]
    if worker_bin is not None:
        checksum_targets.append(DIST_DIR / worker_bin.name)
    checksum_lines = [f"{_sha256_file(p)}  {p.name}" for p in checksum_targets]
    checksum_file = DIST_DIR / "SHA256SUMS.txt"
    checksum_file.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")

    print(f"Packaged release archive: {zip_path} ({zip_path.stat().st_size:,} bytes)")
    print("Checksums:\n" + "\n".join(checksum_lines))
    return zip_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build MLBB Android Skin Patcher release bundle")
    parser.add_argument(
        "--gui-only",
        action="store_true",
        help="Compile only the Windows GUI .exe and skip PyInstaller ml-worker bundling",
    )
    args = parser.parse_args()
    stage_portable_release(skip_worker=args.gui_only)


if __name__ == "__main__":
    main()
