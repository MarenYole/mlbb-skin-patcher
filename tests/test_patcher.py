"""Unit tests for the Android MLBB skin patcher backend and worker CLI."""

from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

from mlskinpatcher.adb import AdbClient, CommandOutput
from mlskinpatcher.cli import run_cli
from mlskinpatcher.patcher import (
    AndroidSkinPatcher,
    load_and_validate_pack,
    sha256_file,
    validate_relative_target,
)


class FakeDeviceFS:
    """In-memory Android device filesystem for deterministic ADB testing."""

    def __init__(self, serial: str = "emulator-5554", package: str = "com.mobile.legends") -> None:
        self.serial = serial
        self.package = package
        self.assets_dir = f"/sdcard/Android/data/{package}/files/dragon2017/assets"
        self.files: dict[str, bytes] = {}

    def runner(self, cmd: list[str]) -> CommandOutput:
        # Strip leading ['adb'] and optional ['-s', serial]
        args = cmd[1:]
        if len(args) >= 2 and args[0] == "-s":
            if args[1] != self.serial:
                return CommandOutput(1, "", f"device {args[1]} not found")
            args = args[2:]

        if args == ["devices", "-l"]:
            return CommandOutput(
                0,
                f"List of devices attached\n{self.serial} device product:sdk_gphone model:Pixel_7\n",
                "",
            )

        if args[:3] == ["shell", "pm", "path"]:
            pkg = args[3]
            if pkg == self.package:
                return CommandOutput(0, f"package:/data/app/{pkg}/base.apk\n", "")
            return CommandOutput(1, "", "")

        if args[0] == "shell":
            shell_cmd = args[1]
            if shell_cmd.startswith("[ -d "):
                path = shlex.split(shell_cmd)[2]
                exists = path == self.assets_dir
                return CommandOutput(0, "YES\n" if exists else "NO\n", "")
            if shell_cmd.startswith("[ -f "):
                path = shlex.split(shell_cmd)[2]
                exists = path in self.files
                return CommandOutput(0, "YES\n" if exists else "NO\n", "")
            if shell_cmd.startswith("sha256sum "):
                path = shlex.split(shell_cmd)[1]
                if path not in self.files:
                    return CommandOutput(1, "", "No such file")
                import hashlib

                digest = hashlib.sha256(self.files[path]).hexdigest()
                return CommandOutput(0, f"{digest}  {path}\n", "")
            if shell_cmd.startswith("mkdir -p "):
                return CommandOutput(0, "", "")
            if shell_cmd.startswith("rm -f "):
                path = shlex.split(shell_cmd)[2]
                self.files.pop(path, None)
                return CommandOutput(0, "", "")
            return CommandOutput(1, "", f"Unsupported shell cmd: {shell_cmd}")

        if args[0] == "pull":
            remote_path, local_path = args[1], Path(args[2])
            if remote_path not in self.files:
                return CommandOutput(1, "", "remote object does not exist")
            local_path.parent.mkdir(parents=True, exist_ok=True)
            local_path.write_bytes(self.files[remote_path])
            return CommandOutput(0, "1 file pulled\n", "")

        if args[0] == "push":
            local_path, remote_path = Path(args[1]), args[2]
            self.files[remote_path] = local_path.read_bytes()
            return CommandOutput(0, "1 file pushed\n", "")

        return CommandOutput(1, "", f"Unsupported adb args: {args}")


def _make_pack(
    root: Path,
    pack_id: str,
    files: dict[str, bytes],
    with_sha: bool = True,
) -> Path:
    pack_dir = root / pack_id
    (pack_dir / "files").mkdir(parents=True, exist_ok=True)
    assets = []
    for idx, (target, data) in enumerate(files.items()):
        rel_src = f"files/asset_{idx}.unity3d"
        src_path = pack_dir / rel_src
        src_path.write_bytes(data)
        entry = {"source": rel_src, "target": target}
        if with_sha:
            entry["sha256"] = sha256_file(src_path)
        assets.append(entry)

    manifest = {
        "pack_id": pack_id,
        "name": f"Pack {pack_id}",
        "version": "1.0.0",
        "hero": "Alucard",
        "skin": "Legend",
        "game_version": "1.9.32",
        "assets": assets,
    }
    (pack_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return pack_dir


def test_validate_relative_target_guards() -> None:
    assert validate_relative_target("Art/android/hero.unity3d") == "Art/android/hero.unity3d"
    with pytest.raises(ValueError):
        validate_relative_target("/sdcard/Art/android/hero.unity3d")
    with pytest.raises(ValueError):
        validate_relative_target("Art/android/../../evil.bin")
    with pytest.raises(ValueError):
        validate_relative_target("UnknownRoot/file.unity3d")


def test_install_backup_and_restore_roundtrip(tmp_path: Path) -> None:
    fs = FakeDeviceFS()
    orig_remote = f"{fs.assets_dir}/Art/android/hero_101.unity3d"
    new_remote = f"{fs.assets_dir}/Audio/android/hero_101.bnk"
    fs.files[orig_remote] = b"ORIGINAL_BUNDLE_BYTES"

    pack_dir = _make_pack(
        tmp_path / "packs",
        "pack_a",
        {
            "Art/android/hero_101.unity3d": b"MODDED_SKIN_BYTES",
            "Audio/android/hero_101.bnk": b"EXTRA_AUDIO_BYTES",
        },
    )
    adb = AdbClient(runner=fs.runner)
    work_dir = tmp_path / "work"
    patcher = AndroidSkinPatcher(adb=adb, work_dir=work_dir)

    res = patcher.install(pack_dir)
    assert res.ok
    assert fs.files[orig_remote] == b"MODDED_SKIN_BYTES"
    assert fs.files[new_remote] == b"EXTRA_AUDIO_BYTES"

    # Original backup must exist and hold untouched bytes
    backup_file = work_dir / "backups" / "emulator-5554" / "pack_a" / "originals" / "Art/android/hero_101.unity3d"
    assert backup_file.read_bytes() == b"ORIGINAL_BUNDLE_BYTES"

    # Restore brings back original and deletes newly added file
    rest = patcher.restore()
    assert rest.ok
    assert fs.files[orig_remote] == b"ORIGINAL_BUNDLE_BYTES"
    assert new_remote not in fs.files


def test_switching_packs_auto_restores_previous_pack(tmp_path: Path) -> None:
    fs = FakeDeviceFS()
    file_a = f"{fs.assets_dir}/Art/android/a.unity3d"
    file_b = f"{fs.assets_dir}/Art/android/b.unity3d"
    fs.files[file_a] = b"ORIG_A"
    fs.files[file_b] = b"ORIG_B"

    pack_a = _make_pack(tmp_path / "packs", "pack_a", {"Art/android/a.unity3d": b"SKIN_A"})
    pack_b = _make_pack(tmp_path / "packs", "pack_b", {"Art/android/b.unity3d": b"SKIN_B"})

    patcher = AndroidSkinPatcher(adb=AdbClient(runner=fs.runner), work_dir=tmp_path / "work")
    patcher.install(pack_a)
    assert fs.files[file_a] == b"SKIN_A"

    patcher.install(pack_b)
    assert fs.files[file_a] == b"ORIG_A"
    assert fs.files[file_b] == b"SKIN_B"


def test_cli_protocol_writes_result_json(tmp_path: Path) -> None:
    fs = FakeDeviceFS()
    pack_dir = _make_pack(tmp_path / "packs", "pack_cli", {"UI/android/icon.unity3d": b"UI_BYTES"})
    result_file = tmp_path / "out" / "result.json"
    work_dir = tmp_path / "work"

    rc = run_cli(
        ["install", "--work", str(work_dir), "--result", str(result_file), "--pack", str(pack_dir)],
        adb=AdbClient(runner=fs.runner),
    )
    assert rc == 0
    payload = json.loads(result_file.read_text(encoding="utf-8"))
    assert payload["ok"] is True
    assert payload["action"] == "install"


def test_manifest_sha256_mismatch_rejected(tmp_path: Path) -> None:
    pack_dir = _make_pack(tmp_path / "packs", "bad_pack", {"Art/android/x.unity3d": b"DATA"})
    (pack_dir / "files" / "asset_0.unity3d").write_bytes(b"TAMPERED")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_and_validate_pack(pack_dir)


def test_batch_install_restore_and_conflict_guard(tmp_path: Path) -> None:
    fs = FakeDeviceFS()
    remote_a = f"{fs.assets_dir}/Art/android/a/aamon.unity3d"
    remote_b = f"{fs.assets_dir}/Art/android/z/zeo.unity3d"
    remote_new = f"{fs.assets_dir}/Audio/android/extra.bnk"
    fs.files[remote_a] = b"ORIG_AAMON"
    fs.files[remote_b] = b"ORIG_ZEO"

    pack_a = _make_pack(tmp_path / "packs", "pack_a", {"Art/android/a/aamon.unity3d": b"MOD_AAMON"})
    pack_b = _make_pack(
        tmp_path / "packs",
        "pack_b",
        {
            "Art/android/z/zeo.unity3d": b"MOD_ZEO",
            "Audio/android/extra.bnk": b"NEW_AUDIO",
        },
    )
    pack_conflict = _make_pack(tmp_path / "packs", "pack_conflict", {"Art/android/z/zeo.unity3d": b"CONFLICT_ZEO"})

    work_dir = tmp_path / "work"
    patcher = AndroidSkinPatcher(adb=AdbClient(runner=fs.runner), work_dir=work_dir)

    # Conflicting targets in batch must fail cleanly by default
    with pytest.raises(ValueError, match="Konflik target asset"):
        patcher.install_batch([pack_b, pack_conflict])

    # Disjoint packs install cleanly together in one batch receipt
    res = patcher.install_batch([pack_a, pack_b])
    assert res.ok
    assert res.action == "install-batch"
    assert res.data["pack_ids"] == ["pack_a", "pack_b"]
    assert fs.files[remote_a] == b"MOD_AAMON"
    assert fs.files[remote_b] == b"MOD_ZEO"
    assert fs.files[remote_new] == b"NEW_AUDIO"

    # Single restore reverts every file from the batch cleanly
    rest = patcher.restore()
    assert rest.ok
    assert fs.files[remote_a] == b"ORIG_AAMON"
    assert fs.files[remote_b] == b"ORIG_ZEO"
    assert remote_new not in fs.files

    # CLI install-batch --selected end-to-end
    from mlskinpatcher.glossary import SkinGlossary

    glossary = SkinGlossary(work_dir)
    glossary.add(pack_a, overwrite=True)
    glossary.add(pack_b, overwrite=True)
    glossary.set_selected(["pack_a", "pack_b"], True)
    rc = run_cli(
        ["install-batch", "--work", str(work_dir), "--selected"],
        adb=AdbClient(runner=fs.runner),
    )
    assert rc == 0
    assert fs.files[remote_a] == b"MOD_AAMON"
    assert fs.files[remote_b] == b"MOD_ZEO"


def test_wine_path_normalization_and_log_file(tmp_path: Path) -> None:
    from mlskinpatcher.cli import _normalize_wine_path

    wine_p = Path(r"Z:\home\marenyole\Projects\mlskinpatcher\work")
    assert _normalize_wine_path(wine_p) == Path("/home/marenyole/Projects/mlskinpatcher/work")

    log_file = tmp_path / "worker.log"
    res_file = tmp_path / "res.json"
    rc = run_cli(
        [
            "self-test",
            "--work",
            str(tmp_path / "work"),
            "--result",
            str(res_file),
            "--log-file",
            str(log_file),
        ]
    )
    assert rc == 0
    assert log_file.is_file()
    assert "ml-worker" in log_file.read_text(encoding="utf-8")


def test_compute_base_target_retargeting() -> None:
    from mlskinpatcher.retarget import compute_base_target

    assert compute_base_target("Art/android/h/hero_aurora_skin08_add.unity3d") == (
        "Art/android/h/hero_aurora_skin.unity3d",
        "hero_aurora_skin08_add",
        "hero_aurora_skin",
    )
    assert compute_base_target("Art/android/h/hero_aurora_skin08_high_add.unity3d") == (
        "Art/android/h/hero_aurora_skin_high_add.unity3d",
        "hero_aurora_skin08_high_add",
        "hero_aurora_skin_high_add",
    )
    assert compute_base_target("Art/android/h/hero_aurora_skin08_shadow_high_add.unity3d") == (
        "Art/android/h/hero_aurora_skin_shadow_high_add.unity3d",
        "hero_aurora_skin08_shadow_high_add",
        "hero_aurora_skin_shadow_high_add",
    )
    assert compute_base_target("Art/android/z/Zeo_attack01_skin09_add.unity3d") == (
        "Art/android/z/Zeo_attack01.unity3d",
        "Zeo_attack01_skin09_add",
        "Zeo_attack01",
    )
    assert compute_base_target("Art/android/n/nextnewfrozen_attack_1_skin05_add.unity3d") == (
        "Art/android/n/newfrozen_attack_1.unity3d",
        "nextnewfrozen_attack_1_skin05_add",
        "newfrozen_attack_1",
    )
    # Already-base custom skins (like LingNEO) must remain untouched
    assert compute_base_target("Art/android/h/hero_zeo_skin.unity3d") is None
    assert compute_base_target("Art/android/z/Zeo_attack01.unity3d") is None

    from mlskinpatcher.retarget import compute_companion_extlow_target

    assert compute_companion_extlow_target("Art/android/h/hero_aurora_skin07_add.unity3d") == (
        "Art/android/h/hero_aurora_skin_extlow_add.unity3d",
        "hero_aurora_skin07_add",
        "hero_aurora_skin_extlow_add",
    )

    # Secondary entities (Kagura umbrella/special/afterimage, Johnson car, Kupa, Selena, Baxia, Nana, Zhask, Gloo, Hanzo, Vexana)
    assert compute_base_target("Art/android/n/nextkagura_shan_skin11_add.unity3d") == (
        "Art/android/n/nextkagura_shan.unity3d",
        "nextkagura_shan_skin11_add",
        "nextkagura_shan",
    )
    assert compute_base_target("Art/android/n/nextkagura_shan_skin11_extlow_add.unity3d") == (
        "Art/android/n/nextkagura_shan_extlow_add.unity3d",
        "nextkagura_shan_skin11_extlow_add",
        "nextkagura_shan_extlow_add",
    )
    assert compute_base_target("Art/android/v/vexana_skill3_diyuhuo_skin02_extlow_add.unity3d") == (
        "Art/android/v/vexana_skill3_diyuhuo_extlow_add.unity3d",
        "vexana_skill3_diyuhuo_skin02_extlow_add",
        "vexana_skill3_diyuhuo_extlow_add",
    )
    assert compute_base_target("Art/android/h/hero_car_skin08_add.unity3d") == (
        "Art/android/h/hero_car_skin.unity3d",
        "hero_car_skin08_add",
        "hero_car_skin",
    )
    assert compute_base_target("Art/android/h/hero_dun_skin_skin01_add.unity3d") == (
        "Art/android/h/hero_dun_skin.unity3d",
        "hero_dun_skin_skin01_add",
        "hero_dun_skin",
    )
    assert compute_base_target("Art/android/h/hero_Novaria_bianshen_skin_skin02_add.unity3d") == (
        "Art/android/h/hero_Novaria_bianshen_skin.unity3d",
        "hero_Novaria_bianshen_skin_skin02_add",
        "hero_Novaria_bianshen_skin",
    )
    assert compute_base_target("Art/android/h/hero_longmao2_skin11_add.unity3d") == (
        "Art/android/h/hero_longmao2.unity3d",
        "hero_longmao2_skin11_add",
        "hero_longmao2",
    )
    assert compute_base_target("Art/android/h/hero_zhask_dapaotai_skin04_add.unity3d") == (
        "Art/android/h/hero_zhask_dapaotai.unity3d",
        "hero_zhask_dapaotai_skin04_add",
        "hero_zhask_dapaotai",
    )
    assert compute_base_target("Art/android/h/hero_gloo_monster1_skin02_add.unity3d") == (
        "Art/android/h/hero_gloo_monster1.unity3d",
        "hero_gloo_monster1_skin02_add",
        "hero_gloo_monster1",
    )
    assert compute_companion_extlow_target("Art/android/h/hero_gloo_monster1_skin02_add.unity3d") == (
        "Art/android/h/hero_gloo_monster1_extlow_add.unity3d",
        "hero_gloo_monster1_skin02_add",
        "hero_gloo_monster1_extlow_add",
    )
    assert compute_base_target("Art/android/h/hero_nextsuperninja_next_extlow_add_skin02_add.unity3d") == (
        "Art/android/h/hero_nextsuperninja_next_extlow_add.unity3d",
        "hero_nextsuperninja_next_extlow_add_skin02_add",
        "hero_nextsuperninja_next_extlow_add",
    )

    # ParticleSysMgr / ParticleSysMgrExpand binary string rewriter (zzp1, zzp2, main, _exthigh)
    import struct
    from mlskinpatcher.retarget import _rewrite_monobehaviour_vfx_strings

    def _u_str(s: str) -> bytes:
        b = s.encode("ascii")
        pad = (4 - (len(b) % 4)) % 4
        return struct.pack("<i", len(b)) + b + b"\x00" * pad

    fake_mb = (
        b"\x00" * 32
        + _u_str("zzp1_nextkagura_shan_skin11_add")
        + _u_str("zzp2_nextkagura_shan_skin11_add")
        + _u_str("nextkagura_shan_skin11_add_exthigh")
        + _u_str("nextkagura_shan_skin11_add")
    )
    rewritten, changed = _rewrite_monobehaviour_vfx_strings(
        fake_mb, "nextkagura_shan_skin11_add", "nextkagura_shan"
    )
    assert changed
    assert b"skin11" not in rewritten
    expected_mb = (
        b"\x00" * 32
        + _u_str("zzp1_nextkagura_shan")
        + _u_str("zzp2_nextkagura_shan")
        + _u_str("nextkagura_shan_exthigh")
        + _u_str("nextkagura_shan")
    )
    assert rewritten == expected_mb


def test_unity5_resource_ini_unmask_and_restore(tmp_path: Path) -> None:
    from mlskinpatcher.patcher import unmask_unity5_resource_ini

    orig_ini = (
        "_\r\n"
        "hero_aurora_skin\r\n"
        "2\r\n"
        "_\r\n"
        "newfrozen_attack_1\r\n"
        "2\r\n"
        "_\r\n"
        "hero_aurora\r\n"
        "2\r\n"
        "_\r\n"
        "Hero_Pbr_AN.shader\r\n"
        "9\r\n"
    )
    patched_ini, removed = unmask_unity5_resource_ini(
        orig_ini,
        [
            "Art/android/h/hero_aurora_skin.unity3d",
            "Art/android/n/newfrozen_attack_1.unity3d",
            "Art/android/h/Hero_Pbr_AN.shader.unity3d",
        ],
    )
    assert removed == ["hero_aurora_skin", "newfrozen_attack_1"]
    assert "hero_aurora_skin\r\n" not in patched_ini
    assert "newfrozen_attack_1\r\n" not in patched_ini
    assert "hero_aurora\r\n2\r\n" in patched_ini
    assert "Hero_Pbr_AN.shader\r\n9\r\n" in patched_ini

    # End-to-end install + restore unmasks and restores Unity5Resource.ini byte-for-byte
    fs = FakeDeviceFS()
    ini_remote = f"{fs.assets_dir}/Art/android/Unity5Resource.ini"
    fs.files[ini_remote] = orig_ini.encode("utf-8")

    pack_dir = _make_pack(
        tmp_path / "packs",
        "aurora_test",
        {
            "Art/android/h/hero_aurora_skin.unity3d": b"AURORA_SKIN_MODEL",
            "Art/android/n/newfrozen_attack_1.unity3d": b"AURORA_VFX",
        },
    )
    patcher = AndroidSkinPatcher(adb=AdbClient(runner=fs.runner), work_dir=tmp_path / "work")
    res = patcher.install(pack_dir)
    assert res.ok
    assert b"hero_aurora_skin" not in fs.files[ini_remote]
    assert b"newfrozen_attack_1" not in fs.files[ini_remote]
    assert b"hero_aurora\r\n2" in fs.files[ini_remote]

    rest = patcher.restore()
    assert rest.ok
    assert fs.files[ini_remote] == orig_ini.encode("utf-8")


def test_compute_portrait_candidates_and_base_target() -> None:
    from mlskinpatcher.retarget import compute_base_target, compute_portrait_candidates

    # Starter hero (Aurora = 36, skin07 -> slot 8 -> Hero368_add -> Hero361 + AstcInPack)
    srcs, targets, astc = compute_portrait_candidates(36, "skin07")
    assert srcs == ["UI/android/Hero368_add.unity3d"]
    assert targets == ["UI/android/Hero361.unity3d", "UI/android/Hero361_add.unity3d"]
    assert astc == "AstcInPack/UI/android/Hero361.unity3d"

    # Non-starter hero (Benedetta = 97, skin07 -> Hero978_add -> Hero971_add)
    srcs, targets, _ = compute_portrait_candidates(97, "skin07")
    assert srcs == ["UI/android/Hero978_add.unity3d"]
    assert targets[0] == "UI/android/Hero971_add.unity3d"

    # High-slot skin (Ling = 84, skin09 -> slot 10 -> Hero108410_add with Hero8410_add fallback)
    srcs, targets, _ = compute_portrait_candidates(84, "skin09")
    assert srcs[0] == "UI/android/Hero108410_add.unity3d"
    assert "UI/android/Hero8410_add.unity3d" in srcs
    assert targets[0] == "UI/android/Hero841_add.unity3d"

    # 3-digit hero ID (121, skin02 -> slot 3 -> Hero1213_add -> Hero1211_add)
    srcs, targets, _ = compute_portrait_candidates(121, "skin02")
    assert srcs == ["UI/android/Hero1213_add.unity3d"]
    assert targets[0] == "UI/android/Hero1211_add.unity3d"

    # compute_base_target for bundled UI portraits
    assert compute_base_target("UI/android/Hero368_add.unity3d") == (
        "UI/android/Hero361.unity3d",
        "Hero368_add",
        "Hero361",
    )
    assert compute_base_target("UI/android/Hero978_add.unity3d") == (
        "UI/android/Hero971_add.unity3d",
        "Hero978_add",
        "Hero971_add",
    )
    assert compute_base_target("UI/android/Hero108410_add.unity3d") == (
        "UI/android/Hero841_add.unity3d",
        "Hero108410_add",
        "Hero841_add",
    )
    assert compute_base_target("UI/android/Hero361.unity3d") is None
    assert compute_base_target("UI/android/Hero841_add.unity3d") is None


def test_retarget_v3_child_go_vfx_and_portrait_bundle(tmp_path: Path) -> None:
    import UnityPy

    from mlskinpatcher.retarget import _rewrite_bundle_prefab_names, retarget_portrait_bundle

    # Verify v3 fixes on real Aurora skin07 bundles when present in workspace
    aurora_hero = Path("work/glossary/packs/aurora_skin07_android_3d/files/0003_hero_aurora_skin07_add.unity3d")
    aurora_vfx = Path("work/glossary/packs/aurora_skin07_android_3d/files/0006_newfrozen_attack_1_skin07_add.unity3d")
    if aurora_hero.is_file():
        out_hero = tmp_path / "hero_aurora_skin.unity3d"
        changed = _rewrite_bundle_prefab_names(
            aurora_hero,
            out_hero,
            "hero_aurora_skin07_add",
            "hero_aurora_skin",
            "Art/android/h/hero_aurora_skin.unity3d",
        )
        assert changed
        env = UnityPy.load(str(out_hero))
        assert env.file.dataflags == 0x43
        go_names = [o.read().m_Name for o in env.objects if o.type.name == "GameObject"]
        assert go_names.count("hero_aurora_skin") >= 2
        assert not any("hero_aurora_skin07" in name.lower() for name in go_names)

    if aurora_vfx.is_file():
        out_vfx = tmp_path / "newfrozen_attack_1.unity3d"
        changed = _rewrite_bundle_prefab_names(
            aurora_vfx,
            out_vfx,
            "newfrozen_attack_1_skin07_add",
            "newfrozen_attack_1",
            "Art/android/n/newfrozen_attack_1.unity3d",
        )
        assert changed
        env = UnityPy.load(str(out_vfx))
        assert env.file.dataflags == 0x43
        found_mb = False
        for o in env.objects:
            if o.type.name == "AssetBundle":
                ab = o.read()
                keys = [str(k) for k, _ in ab.m_Container]
                assert keys == ["assets/art/prefabs/effect/hero/36_frozen/newfrozen_attack_1.prefab"]
            elif o.type.name == "MonoBehaviour":
                found_mb = True
                raw_mb = o.get_raw_data()
                assert b"skin07" not in raw_mb.lower()
                assert b"newfrozen_attack_1" in raw_mb
                assert b"zzp1_newfrozen_attack_1" in raw_mb
                assert b"zzp2_newfrozen_attack_1" in raw_mb
                # Header must remain readable by UnityPy after raw data rewrite
                mb = o.read()
                assert mb.m_Script.path_id != 0
                assert mb.m_GameObject.path_id != 0
        assert found_mb

    # Verify portrait bundle retargeting on real Hero841_add.unity3d when present
    sample_portrait = Path("skins/LingNEO/UI/android/Hero841_add.unity3d")
    if sample_portrait.is_file():
        out_ui = tmp_path / "Hero361.unity3d"
        out_astc = tmp_path / "Astc_Hero361.unity3d"
        assert retarget_portrait_bundle(
            sample_portrait, out_ui, "Hero841_add", "Hero361", "UI/android/Hero361.unity3d"
        )
        assert retarget_portrait_bundle(
            sample_portrait, out_astc, "Hero841_add", "Hero361", "AstcInPack/UI/android/Hero361.unity3d"
        )
        env_ui = UnityPy.load(str(out_ui))
        env_astc = UnityPy.load(str(out_astc))
        cabs_ui = {k for k in env_ui.file.files if k.startswith("CAB-") and not k.endswith(".resS")}
        cabs_astc = {k for k in env_astc.file.files if k.startswith("CAB-") and not k.endswith(".resS")}
        assert cabs_ui and cabs_astc and cabs_ui != cabs_astc
        for o in env_ui.objects:
            if o.type.name == "AssetBundle":
                ab = o.read()
                assert ab.m_Name == "assets/streamingassets/ui/android/hero361.unity3d"
                assert [str(k) for k, _ in ab.m_Container] == ["assets/ui/prefabs/img/hero361.prefab"]
            elif o.type.name == "GameObject":
                assert o.read().m_Name in ("Hero361", "Texture")


def test_auto_loading_portrait_swap_and_restore(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fs = FakeDeviceFS()
    ui_base = f"{fs.assets_dir}/UI/android/Hero361.unity3d"
    astc_base = f"{fs.assets_dir}/AstcInPack/UI/android/Hero361.unity3d"
    ui_skin07 = f"{fs.assets_dir}/UI/android/Hero368_add.unity3d"
    fs.files[ui_base] = b"ORIG_UI_HERO361"
    fs.files[astc_base] = b"ORIG_ASTC_HERO361"
    fs.files[ui_skin07] = b"SKIN07_PORTRAIT_BUNDLE"

    pack_dir = _make_pack(
        tmp_path / "packs",
        "aurora_skin07_test",
        {"Art/android/h/hero_aurora_skin.unity3d": b"AURORA_SKIN07_MODEL"},
    )
    # Mark manifest skin as skin07 so automatic loading portrait swap triggers
    m_path = pack_dir / "manifest.json"
    m_data = json.loads(m_path.read_text(encoding="utf-8"))
    m_data["hero"] = "aurora"
    m_data["skin"] = "skin07"
    m_path.write_text(json.dumps(m_data), encoding="utf-8")

    import mlskinpatcher.preview as preview_mod
    import mlskinpatcher.retarget as retarget_mod

    monkeypatch.setattr(preview_mod, "extract_hero_id_from_bundles", lambda _p: 36)

    def _fake_retarget_portrait(src: Path, dst: Path, old_stem: str, new_stem: str, target_rel: str) -> bool:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(f"RETARGETED:{old_stem}->{new_stem}@{target_rel}:".encode() + src.read_bytes())
        return True

    monkeypatch.setattr(retarget_mod, "retarget_portrait_bundle", _fake_retarget_portrait)

    work_dir = tmp_path / "work"
    patcher = AndroidSkinPatcher(adb=AdbClient(runner=fs.runner), work_dir=work_dir)

    # Dry-run must not modify device files while still recording planned portrait swaps
    dry = patcher.install(pack_dir, dry_run=True)
    assert dry.ok
    assert fs.files[ui_base] == b"ORIG_UI_HERO361"
    assert fs.files[astc_base] == b"ORIG_ASTC_HERO361"
    dry_targets = {f["target"] for f in dry.data["receipt"]["files"]}
    assert "UI/android/Hero361.unity3d" in dry_targets
    assert "AstcInPack/UI/android/Hero361.unity3d" in dry_targets

    # Real install swaps both UI/android/Hero361.unity3d and AstcInPack/UI/android/Hero361.unity3d
    res = patcher.install(pack_dir)
    assert res.ok
    assert fs.files[ui_base].startswith(b"RETARGETED:Hero368_add->Hero361@UI/android/Hero361.unity3d:")
    assert fs.files[astc_base].startswith(b"RETARGETED:Hero368_add->Hero361@AstcInPack/UI/android/Hero361.unity3d:")

    # Reinstalling the same pack_id auto-restores cleanly so added files remain existed_before=False
    res2 = patcher.install(pack_dir)
    assert res2.ok
    rec_map = {f["target"]: f for f in res2.data["receipt"]["files"]}
    assert rec_map["Art/android/h/hero_aurora_skin.unity3d"]["existed_before"] is False
    assert rec_map["UI/android/Hero361.unity3d"]["existed_before"] is True
    assert rec_map["AstcInPack/UI/android/Hero361.unity3d"]["existed_before"] is True

    # Restore reverts both portraits and removes added hero model
    rest = patcher.restore()
    assert rest.ok
    assert fs.files[ui_base] == b"ORIG_UI_HERO361"
    assert fs.files[astc_base] == b"ORIG_ASTC_HERO361"
    assert f"{fs.assets_dir}/Art/android/h/hero_aurora_skin.unity3d" not in fs.files


def test_transform_models_secondary_aliases_and_vfx_fixes() -> None:
    import struct

    from mlskinpatcher.retarget import (
        _rewrite_monobehaviour_vfx_strings,
        compute_base_target,
        compute_companion_extlow_target,
    )

    # Edith (Idun) Ult transformation models
    assert compute_base_target("Art/android/h/hero_Idun_skin04_3_add.unity3d") == (
        "Art/android/h/hero_Idun_skin_3.unity3d",
        "hero_Idun_skin04_3_add",
        "hero_Idun_skin_3",
    )
    assert compute_companion_extlow_target("Art/android/h/hero_Idun_skin04_3_add.unity3d") == (
        "Art/android/h/hero_Idun_skin_3_extlow_add.unity3d",
        "hero_Idun_skin04_3_add",
        "hero_Idun_skin_3_extlow_add",
    )
    assert compute_base_target("Art/android/h/hero_Idun_skin_2_skin04_add.unity3d") == (
        "Art/android/h/hero_Idun_skin_2.unity3d",
        "hero_Idun_skin_2_skin04_add",
        "hero_Idun_skin_2",
    )

    # Revamped/next secondary & transform models
    assert compute_base_target("Art/android/h/hero_Dragonnext_skin03_add.unity3d") == (
        "Art/android/h/hero_Dragon_skin.unity3d",
        "hero_Dragonnext_skin03_add",
        "hero_Dragon_skin",
    )
    assert compute_base_target("Art/android/h/hero_superDragonnext_skin03_add.unity3d") == (
        "Art/android/h/hero_SuperDragon_skin.unity3d",
        "hero_superDragonnext_skin03_add",
        "hero_SuperDragon_skin",
    )
    assert compute_base_target("Art/android/h/hero_evilgirlnext_skin02_add.unity3d") == (
        "Art/android/h/hero_evilgirl_skin.unity3d",
        "hero_evilgirlnext_skin02_add",
        "hero_evilgirl_skin",
    )
    assert compute_base_target("Art/android/h/hero_birdnext_skin05_add.unity3d") == (
        "Art/android/h/hero_bird_skin.unity3d",
        "hero_birdnext_skin05_add",
        "hero_bird_skin",
    )
    assert compute_base_target("Art/android/h/hero_leomordhoresnext_Effmod5_skin04_add.unity3d") == (
        "Art/android/h/hero_leomordhores_Effmod5_skin.unity3d",
        "hero_leomordhoresnext_Effmod5_skin04_add",
        "hero_leomordhores_Effmod5_skin",
    )
    assert compute_base_target("Art/android/h/hero_munaiyiballnext_skin04_add.unity3d") == (
        "Art/android/h/hero_munaiyiball_skin.unity3d",
        "hero_munaiyiballnext_skin04_add",
        "hero_munaiyiball_skin",
    )
    assert compute_base_target("Art/android/h/hero_nextxiaorenounext_skin06_add.unity3d") == (
        "Art/android/h/hero_nextxiaorenou_skin.unity3d",
        "hero_nextxiaorenounext_skin06_add",
        "hero_nextxiaorenou_skin",
    )
    assert compute_base_target("Art/android/h/hero_claude_monkey_skin11_add.unity3d") == (
        "Art/android/h/hero_claude_monkey.unity3d",
        "hero_claude_monkey_skin11_add",
        "hero_claude_monkey",
    )
    assert compute_base_target("Art/android/h/hero_claudenext_monkey_skin04_add.unity3d") == (
        "Art/android/h/hero_claude_monkey.unity3d",
        "hero_claudenext_monkey_skin04_add",
        "hero_claude_monkey",
    )
    assert compute_base_target("Art/android/h/hero_digger_egg_skin05_add.unity3d") == (
        "Art/android/h/hero_digger_egg.unity3d",
        "hero_digger_egg_skin05_add",
        "hero_digger_egg",
    )
    assert compute_base_target("Art/android/h/hero_gloo_possess_skin03_add.unity3d") == (
        "Art/android/h/hero_gloo_possess.unity3d",
        "hero_gloo_possess_skin03_add",
        "hero_gloo_possess",
    )
    assert compute_base_target("Art/android/h/hero_gloo_possess_skin03_extlow_add.unity3d") == (
        "Art/android/h/hero_gloo_possess_extlow_add.unity3d",
        "hero_gloo_possess_skin03_extlow_add",
        "hero_gloo_possess_extlow_add",
    )
    assert compute_base_target("Art/android/h/hero_nextkyanzittha_guarder_skin07_add.unity3d") == (
        "Art/android/h/hero_nextkyanzittha_guarder.unity3d",
        "hero_nextkyanzittha_guarder_skin07_add",
        "hero_nextkyanzittha_guarder",
    )
    assert compute_base_target("Art/android/h/hero_zhasknext_dapaotai_skin03_add.unity3d") == (
        "Art/android/h/hero_zhask_dapaotai.unity3d",
        "hero_zhasknext_dapaotai_skin03_add",
        "hero_zhask_dapaotai",
    )
    assert compute_companion_extlow_target("Art/android/h/hero_zhasknext_dapaotai_skin03_add.unity3d") == (
        "Art/android/h/hero_zhask_dapaotai_skin_extlow_add.unity3d",
        "hero_zhasknext_dapaotai_skin03_add",
        "hero_zhask_dapaotai_skin_extlow_add",
    )
    assert compute_base_target("Art/android/h/hero_nextbadninjakuijia_next_skin01_add.unity3d") == (
        "Art/android/h/hero_nextbadninja_kuijia_next.unity3d",
        "hero_nextbadninjakuijia_next_skin01_add",
        "hero_nextbadninja_kuijia_next",
    )
    assert compute_base_target("Art/android/h/hero_nextwar2shikongjianhao_afterimage_skin05_add.unity3d") == (
        "Art/android/h/hero_war2shikongjianhao_afterimage_skin.unity3d",
        "hero_nextwar2shikongjianhao_afterimage_skin05_add",
        "hero_war2shikongjianhao_afterimage_skin",
    )
    assert compute_base_target("Art/android/h/hero_Obsidia_weapon01_skin03_add.unity3d") == (
        "Art/android/h/hero_Obsidia_weapon01_skin.unity3d",
        "hero_Obsidia_weapon01_skin03_add",
        "hero_Obsidia_weapon01_skin",
    )
    assert compute_base_target("Art/android/h/hero_asura_afterimage_skin08_add.unity3d") == (
        "Art/android/h/hero_asura_afterimage.unity3d",
        "hero_asura_afterimage_skin08_add",
        "hero_asura_afterimage",
    )
    assert compute_base_target("Art/android/h/hero_Clemar_zhaoxiangji_skin01_add.unity3d") == (
        "Art/android/h/hero_Clemar_zhaoxiangji.unity3d",
        "hero_Clemar_zhaoxiangji_skin01_add",
        "hero_Clemar_zhaoxiangji",
    )
    assert compute_base_target("Art/android/h/hero_selena_skill02_eye_skin04_add.unity3d") == (
        "Art/android/h/hero_selena_skill02_eye.unity3d",
        "hero_selena_skill02_eye_skin04_add",
        "hero_selena_skill02_eye",
    )
    assert compute_base_target("Art/android/h/hero_warrior_special_skin08_add.unity3d") == (
        "Art/android/h/hero_warrior_special.unity3d",
        "hero_warrior_special_skin08_add",
        "hero_warrior_special",
    )
    assert compute_base_target("Art/android/n/next43_rider_attack_qishou_skin04_add.unity3d") == (
        "Art/android/111/43_rider_attack_qishou.unity3d",
        "next43_rider_attack_qishou_skin04_add",
        "43_rider_attack_qishou",
    )
    assert compute_base_target("Art/android/n/next72_thalmuz_attack_range_skin05_add.unity3d") == (
        "Art/android/111/72_thalmuz_attack_range.unity3d",
        "next72_thalmuz_attack_range_skin05_add",
        "72_thalmuz_attack_range",
    )
    assert compute_base_target("Art/android/n/nextpofa_Attack_01_skin05_add.unity3d") == (
        "Art/android/111/8_pofa_Attack_01.unity3d",
        "nextpofa_Attack_01_skin05_add",
        "8_pofa_Attack_01",
    )
    assert compute_base_target("Art/android/a/arlott_attack01_revamp_skin03_add.unity3d") == (
        "Art/android/a/arlott_attack01.unity3d",
        "arlott_attack01_revamp_skin03_add",
        "arlott_attack01",
    )

    # Official GameResAlternative lookup map integration (including zzp1_/zzp2_ tiers)
    fake_res_map = {
        "feilun_attact_hit_skin04_add": "feilun_skill1_hit",
        "franco_prop1_skin04_add": "franco_Prop1_add",
        "hero_beilanita_attack4_skin05_add": "hero_beilanita_attack4",
    }
    assert compute_base_target("Art/android/f/feilun_attact_hit_skin04_add.unity3d", res_map=fake_res_map) == (
        "Art/android/f/feilun_skill1_hit.unity3d",
        "feilun_attact_hit_skin04_add",
        "feilun_skill1_hit",
    )
    assert compute_base_target("Art/android/zzp1_f/zzp1_feilun_attact_hit_skin04_add.unity3d", res_map=fake_res_map) == (
        "Art/android/zzp1_f/zzp1_feilun_skill1_hit.unity3d",
        "zzp1_feilun_attact_hit_skin04_add",
        "zzp1_feilun_skill1_hit",
    )
    assert compute_base_target("Art/android/f/franco_Prop1_skin04_add.unity3d", res_map=fake_res_map) == (
        "Art/android/f/franco_Prop1_add.unity3d",
        "franco_Prop1_skin04_add",
        "franco_Prop1_add",
    )
    assert compute_base_target("Art/android/h/hero_beilanita_attack4_skin05_add.unity3d", res_map=fake_res_map) == (
        "Art/android/h/hero_beilanita_attack4.unity3d",
        "hero_beilanita_attack4_skin05_add",
        "hero_beilanita_attack4",
    )

    # Skin-exclusive special transform form promotion (--form special)
    assert compute_base_target("Art/android/h/hero_warrior_special_skin08_add.unity3d", form="special") == (
        "Art/android/h/hero_warrior_skin.unity3d",
        "hero_warrior_special_skin08_add",
        "hero_warrior_skin",
    )
    assert compute_companion_extlow_target("Art/android/h/hero_warrior_special_skin08_add.unity3d", form="special") == (
        "Art/android/h/hero_warrior_skin_extlow_add.unity3d",
        "hero_warrior_special_skin08_add",
        "hero_warrior_skin_extlow_add",
    )
    assert compute_base_target("Art/android/h/hero_gongjianshou_nvshen_skin14_add.unity3d", form="special") == (
        "Art/android/h/hero_gongjianshou_skin.unity3d",
        "hero_gongjianshou_nvshen_skin14_add",
        "hero_gongjianshou_skin",
    )
    assert compute_base_target("Art/android/n/nextwarrior_ji_skill1_new_skin08_02_add.unity3d", form="special") == (
        "Art/android/n/nextwarrior_ji_skill1_new.unity3d",
        "nextwarrior_ji_skill1_new_skin08_02_add",
        "nextwarrior_ji_skill1_new",
    )
    # Single-clip ult-only prop (Aldous truck) must NOT overwrite Aldous playable body in special form
    assert compute_base_target("Art/android/h/hero_fireman_car_skin05_add.unity3d", form="special") == (
        "Art/android/h/hero_fireman_car_skin.unity3d",
        "hero_fireman_car_skin05_add",
        "hero_fireman_car_skin",
    )

    # VFX prefix fixes (Eudora keeps nextwar2eudora_, Yu Zhong / Estes / Uranus / Lancelot / Harley / Bruno)
    assert compute_base_target("Art/android/n/nextwar2eudora_attack01_skin07_add.unity3d") == (
        "Art/android/n/nextwar2eudora_attack01.unity3d",
        "nextwar2eudora_attack01_skin07_add",
        "nextwar2eudora_attack01",
    )
    assert compute_base_target("Art/android/n/nextblackdragon_Attack1_Fire_skin03_add.unity3d") == (
        "Art/android/b/BlackDragon_Attack1_Fire.unity3d",
        "nextblackdragon_Attack1_Fire_skin03_add",
        "BlackDragon_Attack1_Fire",
    )
    assert compute_base_target("Art/android/n/nextxinghun_attack_skin03_add.unity3d") == (
        "Art/android/x/xinghun_attack.unity3d",
        "nextxinghun_attack_skin03_add",
        "xinghun_attack",
    )
    assert compute_base_target("Art/android/n/nexttank_attack01_skin02_add.unity3d") == (
        "Art/android/t/tank_attack01.unity3d",
        "nexttank_attack01_skin02_add",
        "tank_attack01",
    )
    assert compute_base_target("Art/android/n/nextnextlancelot_attack01_skin05_add.unity3d") == (
        "Art/android/n/nextlancelot_attack01.unity3d",
        "nextnextlancelot_attack01_skin05_add",
        "nextlancelot_attack01",
    )
    assert compute_base_target("Art/android/n/next_moshushi_hat_skin04_add.unity3d") == (
        "Art/android/m/moshushi_hat.unity3d",
        "next_moshushi_hat_skin04_add",
        "moshushi_hat",
    )
    assert compute_base_target("Art/android/q/qiuyuan_attack_bullet_skin05_add.unity3d") == (
        "Art/android/n/next_qiuyuan_attack_bullet.unity3d",
        "qiuyuan_attack_bullet_skin05_add",
        "next_qiuyuan_attack_bullet",
    )

    # ParticleSysMgrExpand zzp1/2/3 _exthigh & _extlow binary rewriter
    def _u_str(s: str) -> bytes:
        b = s.encode("ascii")
        pad = (4 - (len(b) % 4)) % 4
        return struct.pack("<i", len(b)) + b + b"\x00" * pad

    fake_expand = (
        b"\x00" * 32
        + _u_str("zzp1_nextkagura_attack01_skin11_add_exthigh")
        + _u_str("zzp2_nextkagura_attack01_skin11_add_exthigh")
        + _u_str("zzp3_nextkagura_attack01_skin11_add_exthigh")
        + _u_str("zzp3_nextkagura_attack01_skin11_add")
    )
    rewritten, changed = _rewrite_monobehaviour_vfx_strings(
        fake_expand, "nextkagura_attack01_skin11_add", "nextkagura_attack01"
    )
    assert changed
    assert b"skin11" not in rewritten
    expected_expand = (
        b"\x00" * 32
        + _u_str("zzp1_nextkagura_attack01_exthigh")
        + _u_str("zzp2_nextkagura_attack01_exthigh")
        + _u_str("zzp3_nextkagura_attack01_exthigh")
        + _u_str("zzp3_nextkagura_attack01")
    )
    assert rewritten == expected_expand


def test_retarget_v7_preserves_animator_clip_bindings_and_special_form(tmp_path: Path) -> None:
    import zlib
    import UnityPy

    from mlskinpatcher.retarget import (
        _rewrite_bundle_prefab_names,
        detect_special_transform_models,
        prepare_retargeted_pack,
    )

    # 1. Verify Freya Legend (freya_skin09) preserves Animator-descendant wing/mesh names & AnimationClip CRC32 hashes
    freya_hero = Path("extracted_heroes/freya_skin09/Art/android/h/hero_freya_skin09_add.unity3d")
    if freya_hero.is_file():
        out_freya = tmp_path / "hero_freya_skin.unity3d"
        assert _rewrite_bundle_prefab_names(
            freya_hero,
            out_freya,
            "hero_freya_skin09_add",
            "hero_freya_skin",
            "Art/android/h/hero_freya_skin.unity3d",
        )
        env = UnityPy.load(str(out_freya))
        go_names = [o.read().m_Name for o in env.objects if o.type.name == "GameObject"]
        # Level 0 root + Level 1 Animator GO renamed to hero_freya_skin
        assert go_names.count("hero_freya_skin") == 2
        # Level 2 mesh & wings under Animator MUST keep original names so AnimationClip bindings stay valid
        assert "hero_freya_skin09_add_chibang" in go_names
        assert "hero_freya_skin09_add" in go_names
        chibang_crc = zlib.crc32(b"hero_freya_skin09_add_chibang") & 0xFFFFFFFF
        found_chibang_binding = any(
            b.path == chibang_crc
            for o in env.objects
            if o.type.name == "AnimationClip"
            for b in getattr(getattr(o.read(), "m_ClipBindingConstant", None), "genericBindings", [])
        )
        assert found_chibang_binding

    # 2. Verify Kagura skin11 ParticleSysMgrExpand zzp1/2/3 _exthigh rewrite on real bundle
    kagura_vfx = Path("extracted_heroes/kagura_skin11/Art/android/n/nextkagura_attack01_skin11_add.unity3d")
    if kagura_vfx.is_file():
        out_kag = tmp_path / "nextkagura_attack01.unity3d"
        assert _rewrite_bundle_prefab_names(
            kagura_vfx,
            out_kag,
            "nextkagura_attack01_skin11_add",
            "nextkagura_attack01",
            "Art/android/n/nextkagura_attack01.unity3d",
        )
        env = UnityPy.load(str(out_kag))
        mbs = [o.get_raw_data() for o in env.objects if o.type.name == "MonoBehaviour"]
        assert mbs
        for raw in mbs:
            assert b"skin11" not in raw.lower()
            assert b"zzp1_nextkagura_attack01_exthigh" in raw
            assert b"zzp2_nextkagura_attack01_exthigh" in raw
            assert b"zzp3_nextkagura_attack01_exthigh" in raw

    # 3. Verify Alpha Legend (warrior_skin08) special transform detection & --form special promotion
    warrior_pack = Path("extracted_heroes/warrior_skin08")
    if (warrior_pack / "manifest.json").is_file():
        m = load_and_validate_pack(warrior_pack)
        assert detect_special_transform_models(m) == ["hero_warrior_special_skin08_add.unity3d"]
        subset_targets = {
            "Art/android/h/hero_warrior_skin08_add.unity3d",
            "Art/android/h/hero_warrior_special_skin08_add.unity3d",
            "Art/android/n/nextwarrior_ji_skill1_new_skin08_add.unity3d",
            "Art/android/n/nextwarrior_ji_skill1_new_skin08_02_add.unity3d",
        }
        mini_dir = tmp_path / "mini_warrior_skin08"
        (mini_dir / "files").mkdir(parents=True, exist_ok=True)
        mini_assets = []
        for idx, asset in enumerate(a for a in m.assets if a.target in subset_targets):
            rel = f"files/{idx}_{Path(asset.target).name}"
            dst = mini_dir / rel
            dst.write_bytes((warrior_pack / asset.source).read_bytes())
            mini_assets.append({"source": rel, "target": asset.target, "sha256": asset.sha256})
        (mini_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "pack_id": "warrior_skin08_mini",
                    "name": "Alpha Legend Mini",
                    "version": "1.0.0",
                    "hero": "warrior",
                    "skin": "skin08",
                    "game_version": "android-pulled",
                    "assets": mini_assets,
                }
            ),
            encoding="utf-8",
        )
        special_out = prepare_retargeted_pack(mini_dir, tmp_path / "cache", form="special")
        sm = load_and_validate_pack(special_out)
        by_target = {a.target: a for a in sm.assets}
        assert "hero_warrior_special_skin08_add" in by_target["Art/android/h/hero_warrior_skin.unity3d"].description
        assert "hero_warrior_special_skin08_add" in by_target["Art/android/h/hero_warrior_skin_extlow_add.unity3d"].description
        assert "nextwarrior_ji_skill1_new_skin08_02_add" in by_target["Art/android/n/nextwarrior_ji_skill1_new.unity3d"].description

    # 4. Verify Edith (Idun_skin04) Ult transform models retarget to hero_Idun_skin_3 + extlow and hero_Idun_skin_2
    idun_pack = Path("extracted_heroes/Idun_skin04")
    if (idun_pack / "manifest.json").is_file():
        im = load_and_validate_pack(idun_pack)
        idun_subset = {
            "Art/android/h/hero_Idun_skin04_add.unity3d",
            "Art/android/h/hero_Idun_skin04_3_add.unity3d",
            "Art/android/h/hero_Idun_skin_2_skin04_add.unity3d",
        }
        mini_idun = tmp_path / "mini_idun_skin04"
        (mini_idun / "files").mkdir(parents=True, exist_ok=True)
        idun_assets = []
        for idx, asset in enumerate(a for a in im.assets if a.target in idun_subset):
            rel = f"files/{idx}_{Path(asset.target).name}"
            dst = mini_idun / rel
            dst.write_bytes((idun_pack / asset.source).read_bytes())
            idun_assets.append({"source": rel, "target": asset.target, "sha256": asset.sha256})
        (mini_idun / "manifest.json").write_text(
            json.dumps(
                {
                    "pack_id": "idun_skin04_mini",
                    "name": "Edith Skin04 Mini",
                    "version": "1.0.0",
                    "hero": "Idun",
                    "skin": "skin04",
                    "game_version": "android-pulled",
                    "assets": idun_assets,
                }
            ),
            encoding="utf-8",
        )
        idun_out = prepare_retargeted_pack(mini_idun, tmp_path / "cache")
        idun_res = load_and_validate_pack(idun_out)
        idun_targets = {a.target for a in idun_res.assets}
        assert "Art/android/h/hero_Idun_skin.unity3d" in idun_targets
        assert "Art/android/h/hero_Idun_skin_3.unity3d" in idun_targets
        assert "Art/android/h/hero_Idun_skin_3_extlow_add.unity3d" in idun_targets
        assert "Art/android/h/hero_Idun_skin_2.unity3d" in idun_targets
        assert "Art/android/h/hero_Idun_skin04_3_add.unity3d" not in idun_targets


class BatchFakeDeviceFS(FakeDeviceFS):
    """FakeDeviceFS extended to support real multi-file ADB batch push/pull/exists/rm."""

    def __init__(self, serial: str = "emulator-5554", package: str = "com.mobile.legends") -> None:
        super().__init__(serial=serial, package=package)
        self.call_count = 0

    def runner(self, cmd: list[str]) -> CommandOutput:
        self.call_count += 1
        args = cmd[1:]
        if len(args) >= 2 and args[0] == "-s":
            if args[1] != self.serial:
                return CommandOutput(1, "", f"device {args[1]} not found")
            args = args[2:]

        if args and args[0] == "shell":
            shell_cmd = args[1]
            if shell_cmd.startswith("for p in "):
                tokens = shlex.split(shell_cmd)
                # for p in <paths...> ; do ...
                semi_idx = next(i for i, t in enumerate(tokens) if t.endswith(";"))
                raw_paths = tokens[3:semi_idx]
                if tokens[semi_idx] != ";":
                    raw_paths.append(tokens[semi_idx].rstrip(";"))
                found = [p for p in raw_paths if p in self.files]
                return CommandOutput(0, "\n".join(found) + ("\n" if found else ""), "")
            if shell_cmd.startswith("rm -f "):
                for p in shlex.split(shell_cmd)[2:]:
                    self.files.pop(p, None)
                return CommandOutput(0, "", "")

        if args and args[0] == "pull" and len(args) > 3:
            local_dir = Path(args[-1])
            local_dir.mkdir(parents=True, exist_ok=True)
            for rpath in args[1:-1]:
                if rpath not in self.files:
                    return CommandOutput(1, "", f"missing {rpath}")
                (local_dir / Path(rpath).name).write_bytes(self.files[rpath])
            return CommandOutput(0, f"{len(args) - 2} files pulled\n", "")

        if args and args[0] == "push" and len(args) > 3:
            remote_dir = args[-1].rstrip("/")
            for lpath_str in args[1:-1]:
                lpath = Path(lpath_str)
                self.files[f"{remote_dir}/{lpath.name}"] = lpath.read_bytes()
            return CommandOutput(0, f"{len(args) - 2} files pushed\n", "")

        return super().runner(cmd)


def test_large_batch_150_skins_uses_batched_adb_and_restores_cleanly(tmp_path: Path) -> None:
    fs = BatchFakeDeviceFS()
    packs_root = tmp_path / "packs"
    pack_dirs: list[Path] = []

    # 150 skins x 2 assets each = 300 files (half pre-existing originals, half newly added)
    for i in range(150):
        shard = chr(ord("a") + (i % 5))
        t_exist = f"Art/android/{shard}/hero_batch_{i:03d}.unity3d"
        t_new = f"Art/android/{shard}/vfx_batch_{i:03d}.unity3d"
        fs.files[f"{fs.assets_dir}/{t_exist}"] = f"ORIG_{i:03d}".encode()
        pack_dirs.append(
            _make_pack(
                packs_root,
                f"skin_{i:03d}",
                {
                    t_exist: f"MOD_{i:03d}".encode(),
                    t_new: f"NEW_{i:03d}".encode(),
                },
            )
        )

    adb = AdbClient(runner=fs.runner, supports_batch=True)
    patcher = AndroidSkinPatcher(adb=adb, work_dir=tmp_path / "work")

    res = patcher.install_batch(pack_dirs)
    assert res.ok
    assert len(res.data["pack_ids"]) == 150
    install_calls = fs.call_count
    # Without batching, 300 files would require 1000+ ADB calls; batched should stay well under 60
    assert install_calls < 60

    for i in range(150):
        shard = chr(ord("a") + (i % 5))
        assert fs.files[f"{fs.assets_dir}/Art/android/{shard}/hero_batch_{i:03d}.unity3d"] == f"MOD_{i:03d}".encode()
        assert fs.files[f"{fs.assets_dir}/Art/android/{shard}/vfx_batch_{i:03d}.unity3d"] == f"NEW_{i:03d}".encode()

    fs.call_count = 0
    rest = patcher.restore()
    assert rest.ok
    assert rest.data["restored_files"] == 150
    assert rest.data["removed_files"] == 150
    assert fs.call_count < 40

    for i in range(150):
        shard = chr(ord("a") + (i % 5))
        assert fs.files[f"{fs.assets_dir}/Art/android/{shard}/hero_batch_{i:03d}.unity3d"] == f"ORIG_{i:03d}".encode()
        assert f"{fs.assets_dir}/Art/android/{shard}/vfx_batch_{i:03d}.unity3d" not in fs.files


def test_cli_heartbeat_and_unexpected_exception_writes_result_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hb_file = tmp_path / "worker.heartbeat"
    res_file = tmp_path / "result.json"
    observed_hb: list[bool] = []

    orig_scan = AndroidSkinPatcher.scan

    def _boom_scan(self: AndroidSkinPatcher) -> list:
        observed_hb.append(hb_file.is_file())
        raise OSError("Simulated unexpected crash")

    monkeypatch.setattr(AndroidSkinPatcher, "scan", _boom_scan)
    rc = run_cli(
        [
            "scan",
            "--work",
            str(tmp_path / "work"),
            "--result",
            str(res_file),
            "--heartbeat-file",
            str(hb_file),
        ]
    )
    monkeypatch.setattr(AndroidSkinPatcher, "scan", orig_scan)

    assert rc == 1
    assert observed_hb == [True]
    # Heartbeat file must be removed on exit, and result.json must still be written atomically
    assert not hb_file.exists()
    payload = json.loads(res_file.read_text(encoding="utf-8"))
    assert payload["ok"] is False
    assert "Simulated unexpected crash" in payload["message"]


def test_adb_default_runner_timeout_raises_adb_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    from mlskinpatcher.adb import AdbError, _default_runner

    def _timeout_run(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=kwargs.get("timeout", 1))

    monkeypatch.setattr(subprocess, "run", _timeout_run)
    with pytest.raises(AdbError, match="timed out"):
        _default_runner(["adb", "push", "a", "b"], timeout=5.0)


def test_prepare_retargeted_packs_parallel_preserves_order_and_caches(tmp_path: Path) -> None:
    from mlskinpatcher.retarget import prepare_retargeted_packs

    packs_root = tmp_path / "packs"
    p_base = _make_pack(packs_root, "p_base", {"Art/android/h/hero_foo_skin.unity3d": b"BASE1"})

    skin_packs: list[Path] = []
    for name in ("alpha", "beta", "gamma"):
        p = _make_pack(
            packs_root,
            f"p_{name}",
            {f"Art/android/h/hero_{name}_skin01_add.unity3d": f"RAW_{name}".encode()},
        )
        mp = p / "manifest.json"
        m = json.loads(mp.read_text(encoding="utf-8"))
        m["hero"] = name
        m["skin"] = "skin01"
        mp.write_text(json.dumps(m), encoding="utf-8")
        skin_packs.append(p)

    all_packs = [skin_packs[0], p_base, skin_packs[1], skin_packs[2]]
    cache_root = tmp_path / "work" / "retargeted"

    # First run: parallel retarget of 3 uncached skinNN packs + 1 passthrough base pack
    out1 = prepare_retargeted_packs(all_packs, cache_root=cache_root, max_workers=2)
    assert len(out1) == 4
    assert out1[1] == p_base
    assert [p.name for p in out1] == ["p_alpha", "p_base", "p_beta", "p_gamma"]
    for idx, name in ((0, "alpha"), (2, "beta"), (3, "gamma")):
        rm = load_and_validate_pack(out1[idx])
        targets = {a.target for a in rm.assets}
        assert f"Art/android/h/hero_{name}_skin.unity3d" in targets
        assert f"Art/android/h/hero_{name}_skin_extlow_add.unity3d" in targets

    # Second run: all 3 retargeted packs hit cache
    logs: list[str] = []
    out2 = prepare_retargeted_packs(
        all_packs,
        cache_root=cache_root,
        log=lambda _lvl, msg: logs.append(msg),
        max_workers=2,
    )
    assert out2 == out1
    assert any("Using cached base-slot retarget" in line for line in logs)
