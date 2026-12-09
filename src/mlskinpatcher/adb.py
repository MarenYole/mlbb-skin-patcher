"""ADB client abstraction for discovering devices and syncing Android game assets."""

from __future__ import annotations

import os
import posixpath
import shlex
import shutil
import subprocess
import tempfile
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from mlskinpatcher.models import DEFAULT_PACKAGES, AndroidDevice


class AdbError(RuntimeError):
    """Raised when an ADB command fails."""


@dataclass(slots=True)
class CommandOutput:
    returncode: int
    stdout: str
    stderr: str


CommandRunner = Callable[[list[str]], CommandOutput]

DEFAULT_SHELL_TIMEOUT_SEC = 120.0
DEFAULT_TRANSFER_TIMEOUT_SEC = 300.0


def _default_runner(args: list[str], *, timeout: float | None = DEFAULT_SHELL_TIMEOUT_SEC) -> CommandOutput:
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        preview = " ".join(args[:6]) + (" ..." if len(args) > 6 else "")
        raise AdbError(f"ADB command timed out after {timeout}s ({preview})") from exc
    return CommandOutput(
        returncode=proc.returncode,
        stdout=proc.stdout,
        stderr=proc.stderr,
    )


class AdbClient:
    """Thin, testable wrapper over the Android Debug Bridge (adb) CLI."""

    def __init__(
        self,
        adb_bin: str = "adb",
        runner: CommandRunner | None = None,
        *,
        supports_batch: bool | None = None,
    ) -> None:
        self.adb_bin = adb_bin
        self._runner = runner or _default_runner
        self._supports_batch = (self._runner is _default_runner) if supports_batch is None else supports_batch

    def is_available(self) -> bool:
        if self._runner is not _default_runner:
            return True
        return shutil.which(self.adb_bin) is not None

    def _run(
        self,
        *args: str,
        serial: str | None = None,
        check: bool = True,
        timeout: float | None = DEFAULT_SHELL_TIMEOUT_SEC,
    ) -> CommandOutput:
        cmd = [self.adb_bin]
        if serial:
            cmd.extend(["-s", serial])
        cmd.extend(args)
        if self._runner is _default_runner:
            out = _default_runner(cmd, timeout=timeout)
        else:
            out = self._runner(cmd)
        if check and out.returncode != 0:
            err_msg = (out.stderr or out.stdout).strip() or f"exit code {out.returncode}"
            preview = " ".join(cmd[:8]) + (" ..." if len(cmd) > 8 else "")
            raise AdbError(f"ADB command failed ({preview}): {err_msg}")
        return out

    def list_devices(self) -> list[AndroidDevice]:
        out = self._run("devices", "-l")
        devices: list[AndroidDevice] = []
        for raw_line in out.stdout.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("List of devices") or line.startswith("*"):
                continue
            parts = line.split()
            if len(parts) < 2:
                continue
            serial, state = parts[0], parts[1]
            meta: dict[str, str] = {}
            for token in parts[2:]:
                if ":" in token:
                    k, v = token.split(":", 1)
                    meta[k] = v
            devices.append(
                AndroidDevice(
                    serial=serial,
                    state=state,
                    model=meta.get("model", ""),
                    product=meta.get("product", ""),
                )
            )
        return devices

    def detect_package(
        self,
        serial: str,
        candidates: tuple[str, ...] = DEFAULT_PACKAGES,
    ) -> str | None:
        for pkg in candidates:
            out = self._run("shell", "pm", "path", pkg, serial=serial, check=False)
            if out.returncode == 0 and "package:" in out.stdout:
                return pkg
        return None

    def resolve_assets_dir(self, serial: str, package: str) -> str | None:
        candidates = (
            f"/sdcard/Android/data/{package}/files/dragon2017/assets",
            f"/storage/emulated/0/Android/data/{package}/files/dragon2017/assets",
        )
        for path in candidates:
            if self.remote_dir_exists(serial, path):
                return path
        return None

    def remote_dir_exists(self, serial: str, remote_dir: str) -> bool:
        quoted = shlex.quote(remote_dir)
        out = self._run("shell", f"[ -d {quoted} ] && echo YES || echo NO", serial=serial, check=False)
        return out.returncode == 0 and out.stdout.strip() == "YES"

    def remote_exists(self, serial: str, remote_path: str) -> bool:
        quoted = shlex.quote(remote_path)
        out = self._run("shell", f"[ -f {quoted} ] && echo YES || echo NO", serial=serial, check=False)
        return out.returncode == 0 and out.stdout.strip() == "YES"

    def remote_exists_batch(
        self,
        serial: str,
        remote_paths: list[str],
        *,
        chunk_size: int = 150,
    ) -> set[str]:
        """Check existence of many remote files using batched adb shell probes."""
        unique = list(dict.fromkeys(p for p in remote_paths if p))
        if not unique:
            return set()
        if not self._supports_batch or len(unique) == 1:
            return {p for p in unique if self.remote_exists(serial, p)}

        existing: set[str] = set()
        for start in range(0, len(unique), chunk_size):
            chunk = unique[start : start + chunk_size]
            quoted_list = " ".join(shlex.quote(p) for p in chunk)
            cmd = f'for p in {quoted_list}; do [ -f "$p" ] && echo "$p"; done'
            out = self._run("shell", cmd, serial=serial, check=False)
            if out.returncode != 0:
                for p in chunk:
                    if self.remote_exists(serial, p):
                        existing.add(p)
                continue
            chunk_set = set(chunk)
            for raw_line in out.stdout.splitlines():
                line = raw_line.strip()
                if line in chunk_set:
                    existing.add(line)
        return existing

    def mkdir_p_batch(
        self,
        serial: str,
        remote_dirs: list[str],
        *,
        chunk_size: int = 100,
    ) -> None:
        """Create multiple remote directories in batched mkdir -p calls."""
        unique = list(dict.fromkeys(d for d in remote_dirs if d))
        if not unique:
            return
        if not self._supports_batch or len(unique) == 1:
            for d in unique:
                self._run("shell", f"mkdir -p {shlex.quote(d)}", serial=serial)
            return
        for start in range(0, len(unique), chunk_size):
            chunk = unique[start : start + chunk_size]
            quoted_list = " ".join(shlex.quote(d) for d in chunk)
            out = self._run("shell", f"mkdir -p {quoted_list}", serial=serial, check=False)
            if out.returncode != 0:
                for d in chunk:
                    self._run("shell", f"mkdir -p {shlex.quote(d)}", serial=serial)

    def remote_sha256(self, serial: str, remote_path: str) -> str | None:
        quoted = shlex.quote(remote_path)
        out = self._run("shell", f"sha256sum {quoted}", serial=serial, check=False)
        if out.returncode != 0:
            return None
        first = out.stdout.strip().split()
        if first and len(first[0]) == 64:
            return first[0].lower()
        return None

    def pull(self, serial: str, remote_path: str, local_path: Path) -> None:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        self._run(
            "pull",
            remote_path,
            str(local_path),
            serial=serial,
            timeout=DEFAULT_TRANSFER_TIMEOUT_SEC,
        )

    def pull_batch(
        self,
        serial: str,
        pairs: list[tuple[str, Path]],
        *,
        chunk_size: int = 80,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> None:
        """Pull many remote files using multi-source adb pull grouped by local directory."""
        total = len(pairs)
        if total == 0:
            return
        done = 0
        if not self._supports_batch or total == 1:
            for remote_path, local_path in pairs:
                self.pull(serial, remote_path, local_path)
                done += 1
                if on_progress:
                    on_progress(done, total)
            return

        by_parent: dict[Path, list[tuple[str, Path]]] = defaultdict(list)
        for remote_path, local_path in pairs:
            by_parent[local_path.parent].append((remote_path, local_path))

        for local_parent, group in by_parent.items():
            local_parent.mkdir(parents=True, exist_ok=True)
            for start in range(0, len(group), chunk_size):
                chunk = group[start : start + chunk_size]
                can_multi = (
                    len(chunk) > 1
                    and all(posixpath.basename(r) == lp.name for r, lp in chunk)
                    and len({lp.name for _, lp in chunk}) == len(chunk)
                )
                if can_multi:
                    out = self._run(
                        "pull",
                        *[r for r, _ in chunk],
                        str(local_parent),
                        serial=serial,
                        check=False,
                        timeout=DEFAULT_TRANSFER_TIMEOUT_SEC,
                    )
                    if out.returncode == 0 and all(lp.is_file() for _, lp in chunk):
                        done += len(chunk)
                        if on_progress:
                            on_progress(done, total)
                        continue
                # Fallback to single-file pull for missing or failed items
                for remote_path, local_path in chunk:
                    if not local_path.is_file():
                        self.pull(serial, remote_path, local_path)
                    done += 1
                if on_progress:
                    on_progress(done, total)

    def push(
        self,
        serial: str,
        local_path: Path,
        remote_path: str,
        *,
        ensure_parent: bool = True,
    ) -> None:
        if ensure_parent:
            parent = posixpath.dirname(remote_path)
            if parent:
                self._run("shell", f"mkdir -p {shlex.quote(parent)}", serial=serial)
        self._run(
            "push",
            str(local_path),
            remote_path,
            serial=serial,
            timeout=DEFAULT_TRANSFER_TIMEOUT_SEC,
        )

    def push_batch(
        self,
        serial: str,
        pairs: list[tuple[Path, str]],
        *,
        chunk_size: int = 80,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> None:
        """Push many local files using batched mkdir -p and multi-source adb push."""
        total = len(pairs)
        if total == 0:
            return
        parents = [posixpath.dirname(remote_path) for _, remote_path in pairs]
        self.mkdir_p_batch(serial, parents)

        done = 0
        if not self._supports_batch or total == 1:
            for local_path, remote_path in pairs:
                self.push(serial, local_path, remote_path, ensure_parent=False)
                done += 1
                if on_progress:
                    on_progress(done, total)
            return

        by_remote_dir: dict[str, list[tuple[Path, str]]] = defaultdict(list)
        for local_path, remote_path in pairs:
            by_remote_dir[posixpath.dirname(remote_path)].append((local_path, remote_path))

        for remote_dir, group in by_remote_dir.items():
            remote_dest = remote_dir.rstrip("/") + "/" if remote_dir else "/"
            for start in range(0, len(group), chunk_size):
                chunk = group[start : start + chunk_size]
                names = [posixpath.basename(r) for _, r in chunk]
                unique_names = len(set(names)) == len(chunk)
                if len(chunk) > 1 and unique_names:
                    direct_match = all(lp.name == posixpath.basename(r) for lp, r in chunk)
                    if direct_match:
                        out = self._run(
                            "push",
                            *[str(lp) for lp, _ in chunk],
                            remote_dest,
                            serial=serial,
                            check=False,
                            timeout=DEFAULT_TRANSFER_TIMEOUT_SEC,
                        )
                        if out.returncode == 0:
                            done += len(chunk)
                            if on_progress:
                                on_progress(done, total)
                            continue
                    else:
                        with tempfile.TemporaryDirectory(prefix="mlskin_push_") as tmp_dir:
                            tmp_root = Path(tmp_dir)
                            staged: list[str] = []
                            for lp, r in chunk:
                                dst = tmp_root / posixpath.basename(r)
                                try:
                                    os.link(lp, dst)
                                except OSError:
                                    shutil.copy2(lp, dst)
                                staged.append(str(dst))
                            out = self._run(
                                "push",
                                *staged,
                                remote_dest,
                                serial=serial,
                                check=False,
                                timeout=DEFAULT_TRANSFER_TIMEOUT_SEC,
                            )
                        if out.returncode == 0:
                            done += len(chunk)
                            if on_progress:
                                on_progress(done, total)
                            continue
                # Fallback to per-file push
                for local_path, remote_path in chunk:
                    self.push(serial, local_path, remote_path, ensure_parent=False)
                    done += 1
                if on_progress:
                    on_progress(done, total)

    def remove(self, serial: str, remote_path: str) -> None:
        self._run("shell", f"rm -f {shlex.quote(remote_path)}", serial=serial)

    def remove_batch(
        self,
        serial: str,
        remote_paths: list[str],
        *,
        chunk_size: int = 150,
    ) -> None:
        """Delete many remote files in batched rm -f calls."""
        unique = list(dict.fromkeys(p for p in remote_paths if p))
        if not unique:
            return
        if not self._supports_batch or len(unique) == 1:
            for p in unique:
                self.remove(serial, p)
            return
        for start in range(0, len(unique), chunk_size):
            chunk = unique[start : start + chunk_size]
            quoted_list = " ".join(shlex.quote(p) for p in chunk)
            out = self._run("shell", f"rm -f {quoted_list}", serial=serial, check=False)
            if out.returncode != 0:
                for p in chunk:
                    self.remove(serial, p)
