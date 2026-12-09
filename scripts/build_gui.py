#!/usr/bin/env python3
"""Compile the Windows x86_64 Win32 GUI stub on Linux using MinGW-w64."""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = ROOT / "build"
SRC_CPP = ROOT / "src" / "gui" / "ml_patcher_gui.cpp"
OUT_EXE = BUILD_DIR / "ML-Android-Skin-Patcher.exe"


def compile_gui() -> Path:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        "x86_64-w64-mingw32-g++",
        "-O2",
        "-std=c++17",
        "-municode",
        "-mwindows",
        str(SRC_CPP),
        "-o",
        str(OUT_EXE),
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
    print(f"Compiled Windows GUI stub: {OUT_EXE} ({OUT_EXE.stat().st_size:,} bytes)")
    return OUT_EXE


if __name__ == "__main__":
    compile_gui()
