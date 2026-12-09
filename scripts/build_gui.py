#!/usr/bin/env python3
"""Compile the Windows x86_64 Win32 GUI stub on Linux or Windows using MinGW-w64."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build"
SRC_CPP = ROOT / "src" / "gui" / "ml_patcher_gui.cpp"
OUT_EXE = BUILD_DIR / "ML-Android-Skin-Patcher.exe"


def _find_mingw_gxx() -> str:
    candidates = [
        os.environ.get("MINGW_GXX", ""),
        "x86_64-w64-mingw32-g++",
    ]
    if os.name == "nt":
        candidates.extend(
            [
                r"C:\msys64\mingw64\bin\g++.exe",
                r"C:\msys64\ucrt64\bin\g++.exe",
                r"C:\ProgramData\mingw64\mingw64\bin\g++.exe",
                "g++",
            ]
        )
    for cand in candidates:
        if not cand:
            continue
        found = shutil.which(cand)
        if found:
            return found
        if Path(cand).is_file():
            return cand
    raise FileNotFoundError(
        "MinGW-w64 C++ compiler not found (checked x86_64-w64-mingw32-g++ / g++). "
        "Install mingw-w64 or set MINGW_GXX."
    )


def compile_gui(out_exe: Path = OUT_EXE) -> Path:
    out_exe.parent.mkdir(parents=True, exist_ok=True)
    compiler = _find_mingw_gxx()
    cmd = [
        compiler,
        "-O2",
        "-std=c++17",
        "-municode",
        "-mwindows",
        str(SRC_CPP),
        "-o",
        str(out_exe),
        "-lgdiplus",
        "-ldwmapi",
        "-lshlwapi",
        "-lcomdlg32",
        "-lshell32",
        "-lole32",
        "-luuid",
        "-static-libgcc",
        "-static-libstdc++",
        "-Wl,-Bstatic",
        "-lstdc++",
        "-lpthread",
        "-Wl,-Bdynamic",
        "-s",
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    print(f"Compiled Windows GUI stub: {out_exe} ({out_exe.stat().st_size:,} bytes)")
    return out_exe


if __name__ == "__main__":
    compile_gui()
