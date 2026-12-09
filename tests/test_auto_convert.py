"""Unit tests for MLBB Hero Role Auto-Assign and Android -> iOS Auto-Converter."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from mlskinpatcher.cli import run_cli
from mlskinpatcher.glossary import SkinGlossary
from mlskinpatcher.hero_roles import canonical_hero_name, infer_hero_roles
from mlskinpatcher.ios_convert import (
    ANDROID_TO_IOS_CABS,
    android_target_to_ios,
    convert_packs_to_ios,
    convert_unity3d_to_ios,
    verify_ios_bundle,
)


def test_hero_role_classifier_official_and_codenames() -> None:
    assert infer_hero_roles("Ling") == ["jungle"]
    assert infer_hero_roles("zeo") == ["jungle"]
    assert infer_hero_roles("snow") == ["roamer"]
    assert canonical_hero_name("snow") == "Tigreal"
    assert infer_hero_roles("xinghunfashi") == ["mid_laner"]
    assert canonical_hero_name("xinghunfashi") == "Cyclops"
    assert infer_hero_roles("gregory") == ["roamer"]
    assert canonical_hero_name("gregory") == "Estes"
    assert infer_hero_roles("nextlolita") == ["roamer"]
    assert infer_hero_roles("Classickongfu") == ["exp_laner", "roamer"]
    assert infer_hero_roles("BlackDragon") == ["exp_laner"]
    assert infer_hero_roles("budika") == ["gold_laner"]
    assert infer_hero_roles("Obsidia") == ["gold_laner"]
    assert infer_hero_roles("Cirrus") == ["jungle", "exp_laner"]
    assert infer_hero_roles("Marcel") == ["roamer"]
    assert infer_hero_roles("Hirara") == ["jungle"]
    assert infer_hero_roles("Dori") == ["mid_laner", "roamer"]
    assert infer_hero_roles("Julian") == ["jungle", "mid_laner", "exp_laner"]
    # Fallback to pack_id / name when hero is generic
    assert infer_hero_roles("UnknownHero", pack_id="kagura_exorcist_v1") == ["mid_laner"]
    assert infer_hero_roles("Object003") == []


def test_glossary_auto_assign_groups_on_upload_and_cli(tmp_path: Path) -> None:
    def _make_raw_pack(name: str, rel: str) -> Path:
        d = tmp_path / name
        f = d / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"DUMMY_ASSET")
        return d

    work_dir = tmp_path / "work"
    glossary = SkinGlossary(work_dir)

    # Auto-group triggers automatically on upload when no explicit group is passed
    p_ling = _make_raw_pack("p_ling", "Art/android/h/hero_zeo.unity3d")
    e_ling = glossary.add(p_ling, pack_id="zeo_skin", hero="zeo", skin="Collector")
    assert e_ling.groups == ["jungle"]

    # --no-auto-group disables auto-group during upload
    p_kagura = _make_raw_pack("p_kagura", "Art/android/h/hero_kagura.unity3d")
    assert (
        run_cli(
            [
                "glossary",
                "add",
                "--work",
                str(work_dir),
                "--source",
                str(p_kagura),
                "--pack-id",
                "kagura_skin",
                "--hero",
                "Kagura",
                "--skin",
                "Exorcist",
                "--no-auto-group",
            ]
        )
        == 0
    )
    assert glossary.get("kagura_skin").groups == []

    # Manual custom group on a third skin should be preserved unless --overwrite
    p_tig = _make_raw_pack("p_tig", "Art/android/h/hero_snow.unity3d")
    glossary.add(p_tig, pack_id="snow_skin", hero="snow", skin="Lightborn", groups=["exp_laner"])
    assert glossary.get("snow_skin").groups == ["exp_laner"]

    # CLI `glossary group auto` fills ungrouped skins while preserving manual groups
    res_auto = tmp_path / "auto.json"
    assert run_cli(["glossary", "group", "auto", "--work", str(work_dir), "--result", str(res_auto)]) == 0
    auto_data = json.loads(res_auto.read_text(encoding="utf-8"))
    assert auto_data["ok"] is True
    assert auto_data["action"] == "glossary:group:auto"
    assert auto_data["data"]["assigned"] == 1
    assert auto_data["data"]["skipped_existing"] == 2
    assert glossary.get("kagura_skin").groups == ["mid_laner"]
    assert glossary.get("snow_skin").groups == ["exp_laner"]

    # `--overwrite` reassigns even previously grouped skins to canonical MLBB roles
    assert run_cli(["glossary", "group", "auto", "--work", str(work_dir), "--overwrite"]) == 0
    assert glossary.get("snow_skin").groups == ["roamer"]


def test_ios_target_path_mapping_and_cli_convert_pipeline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert android_target_to_ios("Art/android/h/hero_zeo_skin.unity3d") == "Art/ios/h/hero_zeo_skin.unity3d"
    assert android_target_to_ios("UI/android/Hero841_add.unity3d") == "UI/ios/Hero841_add.unity3d"
    assert android_target_to_ios("Audio/android/Hero_Zeo.2021.bnk") == "Audio/ios/Hero_Zeo.2021.bnk"
    assert android_target_to_ios("AstcInPack/UI/android/Astc_Hero841.unity3d") == "AstcInPack/UI/ios/Astc_Hero841.unity3d"

    # Create two synthetic packs with audio + unity3d assets and stub bundle converter for CI portability
    pack_a = tmp_path / "pack_a"
    (pack_a / "Art" / "android" / "h").mkdir(parents=True)
    (pack_a / "Audio" / "android").mkdir(parents=True)
    (pack_a / "Art" / "android" / "h" / "hero_zeo_skin.unity3d").write_bytes(b"ANDROID_BUNDLE_A")
    (pack_a / "Audio" / "android" / "Hero_Zeo.2021.bnk").write_bytes(b"WWISE_AUDIO_A")

    pack_b = tmp_path / "pack_b"
    (pack_b / "Art" / "android" / "h").mkdir(parents=True)
    (pack_b / "Art" / "android" / "h" / "hero_aamon_skin.unity3d").write_bytes(b"ANDROID_BUNDLE_B")

    work_dir = tmp_path / "work"
    glossary = SkinGlossary(work_dir)
    glossary.add(pack_a, pack_id="ling_test", hero="Ling", skin="TestA")
    glossary.add(pack_b, pack_id="aamon_test", hero="Aamon", skin="TestB")

    # Both Ling and Aamon auto-assigned to jungle
    assert [e.pack_id for e in glossary.list(group="jungle")] == ["aamon_test", "ling_test"]

    def _fake_convert_bundle(
        src_path: Path,
        dst_path: Path,
        *,
        cab_seed: str,
        verify: bool = True,
    ) -> dict[str, Any]:
        dst_path.parent.mkdir(parents=True, exist_ok=True)
        dst_path.write_bytes(b"IOS_CONVERTED:" + src_path.read_bytes())
        return {
            "remapped_externals": 1,
            "transcoded_textures": 0,
            "cab": f"CAB-fake-{abs(hash(cab_seed)) % 1000000:06d}",
        }

    monkeypatch.setattr("mlskinpatcher.ios_convert.convert_unity3d_to_ios", _fake_convert_bundle)

    out_zip = tmp_path / "jungle_ios.zip"
    res_json = tmp_path / "ios_result.json"
    rc = run_cli(
        [
            "convert-ios",
            "--work",
            str(work_dir),
            "--group",
            "jungle",
            "--no-retarget",
            "--out",
            str(out_zip),
            "--result",
            str(res_json),
        ]
    )
    assert rc == 0
    assert out_zip.is_file()

    payload = json.loads(res_json.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["action"] == "convert-ios"
    assert payload["data"]["bundle_count"] == 2
    assert payload["data"]["copied_count"] == 1
    assert payload["data"]["remapped_externals"] == 2

    with zipfile.ZipFile(out_zip, "r") as zf:
        names = set(zf.namelist())
        assert names == {
            "Art/ios/h/hero_aamon_skin.unity3d",
            "Art/ios/h/hero_zeo_skin.unity3d",
            "Audio/ios/Hero_Zeo.2021.bnk",
        }
        assert zf.read("Art/ios/h/hero_zeo_skin.unity3d") == b"IOS_CONVERTED:ANDROID_BUNDLE_A"
        assert zf.read("Audio/ios/Hero_Zeo.2021.bnk") == b"WWISE_AUDIO_A"


def test_real_unity3d_bundle_android_to_ios_conversion_when_present(tmp_path: Path) -> None:
    """When real local Android MLBB bundles exist, run full binary UnityPy conversion + strict verification."""
    sample_bundle = Path("skins/LingNEO/Art/android/h/hero_zeo_skin.unity3d")
    if not sample_bundle.is_file():
        pytest.skip("Local MLBB sample bundle not present (ignored in repo)")

    out_bundle = tmp_path / "hero_zeo_skin_ios.unity3d"
    stats = convert_unity3d_to_ios(sample_bundle, out_bundle, cab_seed="test_real_zeo", verify=True)
    assert out_bundle.is_file()
    assert stats["cab"].startswith("CAB-")

    # Double-check strict verifier independently
    verified_cab = verify_ios_bundle(out_bundle)
    assert verified_cab == stats["cab"]

    # Verify full pack conversion on a 1-asset pack wrapping the real bundle
    mini_pack = tmp_path / "mini_pack"
    (mini_pack / "Art" / "android" / "h").mkdir(parents=True)
    (mini_pack / "Art" / "android" / "h" / "hero_zeo_skin.unity3d").write_bytes(sample_bundle.read_bytes())
    manifest = {
        "pack_id": "mini_zeo",
        "name": "Ling Mini",
        "version": "1.0.0",
        "hero": "Ling",
        "skin": "Mini",
        "game_version": "unity-2019",
        "assets": [
            {
                "source": "Art/android/h/hero_zeo_skin.unity3d",
                "target": "Art/android/h/hero_zeo_skin.unity3d",
            }
        ],
    }
    (mini_pack / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    res = convert_packs_to_ios(
        [mini_pack],
        out_zip=tmp_path / "mini_zeo_ios.zip",
        work_dir=tmp_path / "work",
        retarget=False,
        verify=True,
    )
    assert res.bundle_count == 1
    assert Path(res.output_zip).is_file()
    assert len(ANDROID_TO_IOS_CABS) == 3
