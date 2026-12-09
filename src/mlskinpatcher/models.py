"""Data models for skin packs, Android devices, patch receipts, and worker results."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

DEFAULT_PACKAGES: tuple[str, ...] = (
    "com.mobile.legends",
    "com.mobile.legends.hwag",
    "com.mobile.legends.vn",
)

ALLOWED_ASSET_ROOTS: tuple[str, ...] = (
    "Art/android/",
    "UI/android/",
    "AstcInPack/UI/android/",
    "Audio/android/",
    "Document/android/",
    "Etc/android/",
)

ROLE_GROUPS: tuple[tuple[str, str], ...] = (
    ("jungle", "Jungle"),
    ("mid_laner", "Mid Laner"),
    ("gold_laner", "Gold Laner"),
    ("exp_laner", "EXP Laner"),
    ("roamer", "Roamer"),
)

ROLE_GROUP_IDS: tuple[str, ...] = tuple(gid for gid, _ in ROLE_GROUPS)
ROLE_GROUP_LABELS: dict[str, str] = dict(ROLE_GROUPS)

_ROLE_GROUP_ALIASES: dict[str, str] = {
    "jungle": "jungle",
    "jungler": "jungle",
    "jgl": "jungle",
    "mid": "mid_laner",
    "midlaner": "mid_laner",
    "mid_laner": "mid_laner",
    "gold": "gold_laner",
    "goldlaner": "gold_laner",
    "gold_laner": "gold_laner",
    "exp": "exp_laner",
    "explaner": "exp_laner",
    "exp_laner": "exp_laner",
    "roam": "roamer",
    "roamer": "roamer",
}


def normalize_group_id(value: str) -> str:
    """Normalize a user-supplied MLBB role group name into a canonical group ID."""
    cleaned = "_".join(value.strip().lower().replace("-", " ").replace("_", " ").split())
    if cleaned in _ROLE_GROUP_ALIASES:
        return _ROLE_GROUP_ALIASES[cleaned]
    compact = cleaned.replace("_", "")
    if compact in _ROLE_GROUP_ALIASES:
        return _ROLE_GROUP_ALIASES[compact]
    valid = ", ".join(f"{gid} ({label})" for gid, label in ROLE_GROUPS)
    raise ValueError(f"Grup role tidak dikenal: {value!r}. Pilihan grup valid: {valid}.")


@dataclass(slots=True)
class AssetEntry:
    """Single Unity AssetBundle / asset file inside a skin pack."""

    source: str
    target: str
    sha256: str | None = None
    description: str = ""


@dataclass(slots=True)
class SkinPackManifest:
    """Validated skin pack manifest loaded from manifest.json."""

    pack_id: str
    name: str
    version: str
    hero: str
    skin: str
    game_version: str
    assets: list[AssetEntry]
    author: str = ""
    notes: str = ""
    preview: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class AndroidDevice:
    """Connected Android device discovered via ADB."""

    serial: str
    state: str
    model: str = ""
    product: str = ""
    package: str | None = None
    assets_dir: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class PatchedFileRecord:
    """Per-file backup and patch record stored inside a receipt."""

    target: str
    remote_path: str
    existed_before: bool
    original_sha256: str | None
    patched_sha256: str
    backup_relpath: str | None = None


@dataclass(slots=True)
class PatchReceipt:
    """Persistent receipt tracking what was patched on a device."""

    pack_id: str
    pack_name: str
    pack_version: str
    device_serial: str
    package: str
    assets_dir: str
    installed_at: str
    files: list[PatchedFileRecord]
    pack_ids: list[str] = field(default_factory=list)
    pack_names: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PatchReceipt:
        files = [PatchedFileRecord(**item) for item in raw.get("files", [])]
        pack_id = str(raw["pack_id"])
        pack_name = str(raw["pack_name"])
        pack_ids = [str(p) for p in raw.get("pack_ids", [])] or [pack_id]
        pack_names = [str(p) for p in raw.get("pack_names", [])] or [pack_name]
        return cls(
            pack_id=pack_id,
            pack_name=pack_name,
            pack_version=str(raw["pack_version"]),
            device_serial=str(raw["device_serial"]),
            package=str(raw["package"]),
            assets_dir=str(raw["assets_dir"]),
            installed_at=str(raw["installed_at"]),
            files=files,
            pack_ids=pack_ids,
            pack_names=pack_names,
        )


@dataclass(slots=True)
class WorkerResult:
    """Structured result emitted to result.json for the GUI stub or CLI caller."""

    ok: bool
    action: str
    message: str
    data: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
