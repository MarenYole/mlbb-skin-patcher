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


def test_glossary_mlbb_role_groups_cli_and_gui_interop(tmp_path: Path) -> None:
    def _make_pack(dirname: str, asset_rel: str, payload: bytes) -> Path:
        p = tmp_path / dirname
        target = p / asset_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        return p

    ling_dir = _make_pack("ling", "Art/android/h/hero_ling.unity3d", b"LING_DATA")
    kagura_dir = _make_pack("kagura", "Art/android/h/hero_kagura.unity3d", b"KAGURA_DATA")
    beatrix_dir = _make_pack("beatrix", "Art/android/h/hero_beatrix.unity3d", b"BEATRIX_DATA")
    joy_dir = _make_pack("joy", "Art/android/h/hero_joy.unity3d", b"JOY_DATA")
    tigreal_dir = _make_pack("tigreal", "Art/android/h/hero_tigreal.unity3d", b"TIGREAL_DATA")

    work_dir = tmp_path / "work"
    glossary = SkinGlossary(work_dir)

    # All 5 MLBB role groups exist out of the box
    initial_groups = glossary.list_groups()
    assert [g["group_id"] for g in initial_groups] == [
        "jungle",
        "mid_laner",
        "gold_laner",
        "exp_laner",
        "roamer",
    ]
    assert [g["label"] for g in initial_groups] == [
        "Jungle",
        "Mid Laner",
        "Gold Laner",
        "EXP Laner",
        "Roamer",
    ]
    assert all(g["count"] == 0 for g in initial_groups)

    # Upload with --group aliases & multi-role flex assignment
    assert (
        run_cli(
            [
                "glossary",
                "add",
                "--work",
                str(work_dir),
                "--source",
                str(ling_dir),
                "--pack-id",
                "ling_edras",
                "--hero",
                "Ling",
                "--skin",
                "Edras",
                "--group",
                "jungle",
            ]
        )
        == 0
    )
    assert (
        run_cli(
            [
                "glossary",
                "add",
                "--work",
                str(work_dir),
                "--source",
                str(kagura_dir),
                "--pack-id",
                "kagura_exorcist",
                "--hero",
                "Kagura",
                "--skin",
                "Exorcist",
                "--group",
                "Mid Laner",
            ]
        )
        == 0
    )
    assert (
        run_cli(
            [
                "glossary",
                "add",
                "--work",
                str(work_dir),
                "--source",
                str(beatrix_dir),
                "--pack-id",
                "beatrix_m4",
                "--hero",
                "Beatrix",
                "--skin",
                "Prime",
                "--group",
                "gold laner",
            ]
        )
        == 0
    )
    assert (
        run_cli(
            [
                "glossary",
                "add",
                "--work",
                str(work_dir),
                "--source",
                str(joy_dir),
                "--pack-id",
                "joy_royal",
                "--hero",
                "Joy",
                "--skin",
                "Royal",
                "--group",
                "Jungle",
                "--group",
                "exp laner",
            ]
        )
        == 0
    )
    assert (
        run_cli(
            [
                "glossary",
                "add",
                "--work",
                str(work_dir),
                "--source",
                str(tigreal_dir),
                "--pack-id",
                "tigreal_lightborn",
                "--hero",
                "Tigreal",
                "--skin",
                "Lightborn",
            ]
        )
        == 0
    )

    # Reject unknown role group
    with pytest.raises(ValueError, match="Grup role tidak dikenal"):
        glossary.add_to_group("support_invalid", ["tigreal_lightborn"])

    # Group CLI add / toggle / set / list / show
    assert (
        run_cli(
            [
                "glossary",
                "group",
                "add",
                "--work",
                str(work_dir),
                "--group",
                "roam",
                "--pack-id",
                "tigreal_lightborn",
            ]
        )
        == 0
    )
    assert glossary.get("tigreal_lightborn").groups == ["roamer"]
    assert glossary.get("joy_royal").groups == ["jungle", "exp_laner"]

    # Overwriting a skin preserves existing role groups
    glossary.add(joy_dir, pack_id="joy_royal", hero="Joy", skin="Royal v2", overwrite=True)
    assert glossary.get("joy_royal").groups == ["jungle", "exp_laner"]

    # Filter list by group & search by group label
    assert [e.pack_id for e in glossary.list(group="jungle")] == ["joy_royal", "ling_edras"]
    assert [e.pack_id for e in glossary.list(group="mid")] == ["kagura_exorcist"]
    assert [e.pack_id for e in glossary.list(group="gold")] == ["beatrix_m4"]
    assert [e.pack_id for e in glossary.list(group="exp")] == ["joy_royal"]
    assert [e.pack_id for e in glossary.list(group="roamer")] == ["tigreal_lightborn"]
    assert [e.pack_id for e in glossary.list(search="gold laner")] == ["beatrix_m4"]

    # Select & unselect all skins in a group for batch patching
    assert run_cli(["glossary", "select", "--work", str(work_dir), "--group", "jungle"]) == 0
    assert [e.pack_id for e in glossary.get_selected()] == ["joy_royal", "ling_edras"]

    # Add batch-selected skins to another group via --selected
    assert (
        run_cli(
            [
                "glossary",
                "group",
                "add",
                "--work",
                str(work_dir),
                "--group",
                "exp_laner",
                "--selected",
            ]
        )
        == 0
    )
    assert glossary.get("ling_edras").groups == ["jungle", "exp_laner"]

    # Toggle removes membership
    assert (
        run_cli(
            [
                "glossary",
                "group",
                "toggle",
                "--work",
                str(work_dir),
                "--group",
                "exp_laner",
                "--pack-id",
                "ling_edras",
            ]
        )
        == 0
    )
    assert glossary.get("ling_edras").groups == ["jungle"]

    # Install directly by --group (deduplicates flex-pick joy_royal across jungle + exp_laner)
    fs = FakeDeviceFS()
    rc_install = run_cli(
        [
            "install",
            "--work",
            str(work_dir),
            "--group",
            "jungle",
            "--group",
            "exp_laner",
            "--no-retarget",
        ],
        adb=AdbClient(runner=fs.runner),
    )
    assert rc_install == 0
    assert fs.files[f"{fs.assets_dir}/Art/android/h/hero_ling.unity3d"] == b"LING_DATA"
    assert fs.files[f"{fs.assets_dir}/Art/android/h/hero_joy.unity3d"] == b"JOY_DATA"

    # CLI group list writes structured JSON result
    res_groups = tmp_path / "groups_list.json"
    assert run_cli(["glossary", "group", "list", "--work", str(work_dir), "--result", str(res_groups)]) == 0
    payload = json.loads(res_groups.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["action"] == "glossary:group:list"
    counts = {g["group_id"]: g["count"] for g in payload["data"]["groups"]}
    assert counts == {
        "jungle": 2,
        "mid_laner": 1,
        "gold_laner": 1,
        "exp_laner": 1,
        "roamer": 1,
    }

    # Simulate GUI writing groups.json directly
    glossary.groups_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "groups": {
                    "jungle": ["ling_edras"],
                    "mid_laner": ["kagura_exorcist", "joy_royal"],
                    "gold_laner": [],
                    "exp_laner": [],
                    "roamer": ["tigreal_lightborn"],
                },
            }
        ),
        encoding="utf-8",
    )
    assert glossary.get("joy_royal").groups == ["mid_laner"]
    assert glossary.get("beatrix_m4").groups == []
    assert [e.pack_id for e in glossary.list(group="mid_laner")] == ["joy_royal", "kagura_exorcist"]

    # Clear group & set --clear
    assert run_cli(["glossary", "group", "clear", "--work", str(work_dir), "--group", "mid_laner"]) == 0
    assert glossary.list(group="mid_laner") == []
    assert run_cli(["glossary", "group", "set", "--work", str(work_dir), "--pack-id", "tigreal_lightborn", "--clear"]) == 0
    assert glossary.get("tigreal_lightborn").groups == []

    # Removing a skin cleans up groups.json too
    glossary.remove("ling_edras")
    saved_groups = json.loads(glossary.groups_path.read_text(encoding="utf-8"))["groups"]
    assert "ling_edras" not in saved_groups["jungle"]
