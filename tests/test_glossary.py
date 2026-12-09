"""Unit tests for the reusable user-uploaded Skin Glossary."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from mlskinpatcher.adb import AdbClient
from mlskinpatcher.cli import run_cli
from mlskinpatcher.glossary import SkinGlossary
from test_patcher import FakeDeviceFS


def test_glossary_add_raw_zip_and_install_by_pack_id(tmp_path: Path) -> None:
    zip_path = tmp_path / "alucard_obsidian.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        # Nested layout typical of user-uploaded MLBB skin archives
        zf.writestr("Alucard_Obsidian/files/dragon2017/assets/Art/android/alu_model.unity3d", b"ALU_MODEL_DATA")
        zf.writestr("Alucard_Obsidian/files/dragon2017/assets/Audio/android/alu_sfx.bnk", b"ALU_AUDIO_DATA")
        zf.writestr("Alucard_Obsidian/README.txt", b"ignored extra file")

    work_dir = tmp_path / "work"
    result_add = tmp_path / "add_result.json"
    rc = run_cli(
        [
            "glossary",
            "add",
            "--work",
            str(work_dir),
            "--result",
            str(result_add),
            "--source",
            str(zip_path),
            "--hero",
            "Alucard",
            "--skin",
            "Obsidian Blade",
            "--tag",
            "legend",
            "--tag",
            "fighter",
        ]
    )
    assert rc == 0
    add_data = json.loads(result_add.read_text(encoding="utf-8"))
    assert add_data["ok"] is True
    entry = add_data["data"]["entry"]
    assert entry["pack_id"] == "alucard_obsidian_blade"
    assert entry["asset_count"] == 2
    assert entry["tags"] == ["fighter", "legend"]

    # Search & list
    glossary = SkinGlossary(work_dir)
    assert len(glossary.list(hero="alucard")) == 1
    assert len(glossary.list(tag="legend")) == 1
    assert len(glossary.list(search="obsidian")) == 1
    assert len(glossary.list(hero="fanny")) == 0

    # Reuse saved skin pack directly via --pack-id on a mocked Android device
    fs = FakeDeviceFS()
    orig_model = f"{fs.assets_dir}/Art/android/alu_model.unity3d"
    fs.files[orig_model] = b"ORIGINAL_ALU"

    rc_install = run_cli(
        [
            "install",
            "--work",
            str(work_dir),
            "--pack-id",
            "alucard_obsidian_blade",
        ],
        adb=AdbClient(runner=fs.runner),
    )
    assert rc_install == 0
    assert fs.files[orig_model] == b"ALU_MODEL_DATA"
    assert fs.files[f"{fs.assets_dir}/Audio/android/alu_sfx.bnk"] == b"ALU_AUDIO_DATA"


def test_glossary_rejects_zip_slip(tmp_path: Path) -> None:
    bad_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../outside.txt", b"EVIL")

    glossary = SkinGlossary(tmp_path / "work")
    with pytest.raises(ValueError, match="Unsafe zip member"):
        glossary.add(bad_zip, hero="Test", skin="Bad")


def test_glossary_export_and_remove(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw_skin"
    art_dir = raw_dir / "Art" / "android"
    art_dir.mkdir(parents=True)
    (art_dir / "gusion_k.unity3d").write_bytes(b"GUSION_K_DATA")

    work_dir = tmp_path / "work"
    glossary = SkinGlossary(work_dir)
    entry = glossary.add(
        raw_dir,
        pack_id="gusion_k",
        hero="Gusion",
        skin="K'",
        tags=["kof", "assassin"],
    )
    assert entry.pack_id == "gusion_k"

    exported = tmp_path / "exported_gusion.zip"
    glossary.export_zip("gusion_k", exported)
    assert exported.is_file()
    with zipfile.ZipFile(exported, "r") as zf:
        names = set(zf.namelist())
        assert "manifest.json" in names
        assert any(n.startswith("files/") for n in names)

    # Removing deletes both index entry and stored files
    removed = glossary.remove("gusion_k")
    assert removed.pack_id == "gusion_k"
    assert glossary.list() == []
    with pytest.raises(KeyError):
        glossary.get("gusion_k")


def test_glossary_preview_and_batch_queue_selection(tmp_path: Path) -> None:
    from PIL import Image

    pack_a = tmp_path / "pack_a"
    (pack_a / "Art" / "android" / "a").mkdir(parents=True)
    (pack_a / "Art" / "android" / "a" / "Aamon_attack01.unity3d").write_bytes(b"AAMON_VFX")
    Image.new("RGB", (256, 512), color=(40, 120, 220)).save(pack_a / "preview.png")

    pack_b = tmp_path / "pack_b"
    (pack_b / "Art" / "android" / "z").mkdir(parents=True)
    (pack_b / "Art" / "android" / "z" / "Zeo_attack01.unity3d").write_bytes(b"ZEO_VFX")
    Image.new("RGB", (128, 128), color=(220, 60, 80)).save(pack_b / "preview.png")

    work_dir = tmp_path / "work"
    glossary = SkinGlossary(work_dir)
    e_a = glossary.add(pack_a, pack_id="aamon_skin", hero="Aamon", skin="Soul Vessel")
    e_b = glossary.add(pack_b, pack_id="ling_neo", hero="Ling", skin="Neobeast")

    assert e_a.preview_relpath == "packs/aamon_skin/preview.png"
    assert (glossary.root_dir / e_a.preview_relpath).is_file()
    assert e_b.preview_relpath == "packs/ling_neo/preview.png"
    assert (glossary.root_dir / e_b.preview_relpath).is_file()

    # Toggle & select via CLI
    assert run_cli(["glossary", "select", "--work", str(work_dir), "--pack-id", "aamon_skin", "--pack-id", "ling_neo"]) == 0
    assert [e.pack_id for e in glossary.get_selected()] == ["aamon_skin", "ling_neo"]

    assert run_cli(["glossary", "toggle", "--work", str(work_dir), "--pack-id", "aamon_skin"]) == 0
    assert [e.pack_id for e in glossary.get_selected()] == ["ling_neo"]

    assert run_cli(["glossary", "unselect", "--work", str(work_dir), "--all"]) == 0
    assert glossary.get_selected() == []

    # Simulate GUI writing queue.json directly
    glossary.queue_path.write_text(json.dumps({"selected_pack_ids": ["aamon_skin", "ling_neo"]}), encoding="utf-8")
    assert [e.pack_id for e in glossary.get_selected()] == ["aamon_skin", "ling_neo"]
