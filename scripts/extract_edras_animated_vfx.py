"""Extract REAL bone-rigged animated 3D VFX meshes & clips from AoV 595_LiXin (TongShuai Light Form):
  1. Golden Phoenix (`1314_guangxin_FengHuang_mid`, 102 bones) + wing-flapping swoop (`50704_LiXin_wq_skill2_niao_5_new`)
     and soaring ult animation (`50704_LiXin_wq_skill3_niao_5`).
  2. Giant Golden Phoenix Wings (`50704_LiXinchibang_Mid`, 45 bones) + graceful unfurling & beating animation
     (`50704_LiXin_wq_skill3_chibang_3`).

Outputs to work/edras_extract/tongshuai/vfx/animated/{phoenix,wings}/{rig.json,mesh.json,clips/*.json}.
"""
from __future__ import annotations

import json
import sys
import zlib
from pathlib import Path

from UnityPy.export.MeshExporter import MeshHandler

sys.path.insert(0, "/home/marenyole/.gemini/antigravity-cli/brain/dbb62905-ca64-4bc1-b22f-98290370ba3e/scratch")
from extract_edras import load_edras_env, resolve_pptr, sample_clip_to_dense

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
OUT_DIR = BASE / "work/edras_extract/tongshuai/vfx/animated"


def extract_animated_rig(
    env,
    main_sf,
    raw_h_sf,
    gos: dict[int, dict],
    trs: dict[int, dict],
    out_subdir: Path,
    mesh_pid: int,
    root_name: str,
    clip_names: dict[str, str],  # out_clip_key -> AoV clip m_Name
):
    out_subdir.mkdir(parents=True, exist_ok=True)
    (out_subdir / "clips").mkdir(parents=True, exist_ok=True)

    def gname(tp: int) -> str:
        return gos[trs[tp]["m_GameObject"]["m_PathID"]]["m_Name"]

    # Find SMR matching mesh_pid whose ancestor is root_name
    smr_obj = None
    smr_tp = 0
    root_t = 0
    for pid, o in main_sf.objects.items():
        if o.type.name != "SkinnedMeshRenderer":
            continue
        stt = o.read_typetree()
        if stt["m_Mesh"]["m_PathID"] != mesh_pid:
            continue
        gp = stt["m_GameObject"]["m_PathID"]
        # Find Transform of SMR GO
        tp = next(c["component"]["m_PathID"] for c in gos[gp]["m_Component"] if c["component"]["m_PathID"] in trs)
        # Walk up to root_name
        cur = tp
        found_root = 0
        while cur and cur in trs:
            if gname(cur) == root_name:
                found_root = cur
                break
            cur = trs[cur]["m_Father"]["m_PathID"]
        if found_root:
            smr_obj = o
            smr_tp = tp
            root_t = found_root
            break

    assert smr_obj is not None and root_t != 0, f"Could not find SMR mesh={mesh_pid} under {root_name}"
    stt = smr_obj.read_typetree()
    rb_tp = stt["m_RootBone"]["m_PathID"]
    bone_tps = [b["m_PathID"] for b in stt["m_Bones"]]

    # Collect all transforms needed (SMR, rootBone, all bones, and their ancestors up to root_t)
    needed: set[int] = {root_t}

    def add_anc(tp: int):
        cur = tp
        while cur and cur in trs and cur not in needed:
            needed.add(cur)
            if cur == root_t:
                break
            cur = trs[cur]["m_Father"]["m_PathID"]

    add_anc(smr_tp)
    if rb_tp:
        add_anc(rb_tp)
    for btp in bone_tps:
        add_anc(btp)

    # Also include entire bone subtree under root_t so clip bindings stay 100% intact
    def add_sub(tp: int):
        needed.add(tp)
        for ch in trs[tp]["m_Children"]:
            ctp = ch["m_PathID"]
            if ctp in trs:
                # Skip unrelated VFX particle sibling nodes (keep bone & SMR subtrees)
                cgo = gos[trs[ctp]["m_GameObject"]["m_PathID"]]
                has_ps = any(
                    main_sf.objects.get(c["component"]["m_PathID"]) is not None
                    and main_sf.objects[c["component"]["m_PathID"]].type.name == "ParticleSystem"
                    for c in cgo["m_Component"]
                )
                if not has_ps:
                    add_sub(ctp)

    for ch in trs[root_t]["m_Children"]:
        ctp = ch["m_PathID"]
        if ctp in needed:
            add_sub(ctp)

    # Decode skinned mesh with exact bind poses + weights + bone indices
    mobj = resolve_pptr(env, main_sf, stt["m_Mesh"])
    m = mobj.read()
    mh = MeshHandler(m)
    mh.process()
    tris = mh.get_triangles()
    bind_poses = [
        [
            bp.e00, bp.e01, bp.e02, bp.e03,
            bp.e10, bp.e11, bp.e12, bp.e13,
            bp.e20, bp.e21, bp.e22, bp.e23,
            bp.e30, bp.e31, bp.e32, bp.e33,
        ]
        for bp in m.m_BindPose
    ]
    weights = [list(w) for w in (mh.m_BoneWeights or [])]
    indices = [list(idx) for idx in (getattr(mh, "m_BoneIndices", None) or [])]
    if not indices and hasattr(mh, "m_Skin") and mh.m_Skin:
        weights = [list(s.weight) for s in mh.m_Skin]
        indices = [list(s.boneIndex) for s in mh.m_Skin]

    mesh_payload = {
        "smr_name": gname(smr_tp),
        "vertices": [list(v) for v in mh.m_Vertices],
        "normals": [list(n) for n in (mh.m_Normals or [])],
        "tangents": [list(tg) for tg in (mh.m_Tangents or [])],
        "uv0": [list(u) for u in (mh.m_UV0 or [])],
        "bone_weights": weights,
        "bone_indices": indices,
        "triangles": [list(t) for t in (tris[0] if tris else [])],
        "bind_poses": bind_poses,
        "bone_t_pids": bone_tps,
        "root_bone_t_pid": rb_tp,
        "smr_t_pid": smr_tp,
    }
    (out_subdir / "mesh.json").write_text(json.dumps(mesh_payload))

    # Serialize bone hierarchy + CRC32 -> rel_path map
    nodes = {}
    crc_to_relpath: dict[int, str] = {}

    def ser_node(tp: int, rel: str):
        tt = trs[tp]
        go = gos[tt["m_GameObject"]["m_PathID"]]
        children = [c["m_PathID"] for c in tt["m_Children"] if c["m_PathID"] in needed]
        nodes[str(tp)] = {
            "t_pid": tp,
            "name": go["m_Name"],
            "rel_path": rel,
            "pos": [tt["m_LocalPosition"]["x"], tt["m_LocalPosition"]["y"], tt["m_LocalPosition"]["z"]],
            "rot": [tt["m_LocalRotation"]["x"], tt["m_LocalRotation"]["y"], tt["m_LocalRotation"]["z"], tt["m_LocalRotation"]["w"]],
            "scale": [tt["m_LocalScale"]["x"], tt["m_LocalScale"]["y"], tt["m_LocalScale"]["z"]],
            "children": children,
        }
        if rel:
            crc_to_relpath[zlib.crc32(rel.encode("utf-8")) & 0xFFFFFFFF] = rel
        for ctp in children:
            cname = gname(ctp)
            ser_node(ctp, f"{rel}/{cname}" if rel else cname)

    ser_node(root_t, "")
    rig_payload = {
        "root_t_pid": root_t,
        "root_name": root_name,
        "smr_t_pid": smr_tp,
        "nodes": nodes,
    }
    (out_subdir / "rig.json").write_text(json.dumps(rig_payload))
    print(f"Extracted {out_subdir.name}: {len(nodes)} nodes, {len(mh.m_Vertices)} verts, {len(mesh_payload['triangles'])} tris, {len(bone_tps)} bones")

    # Decode requested AnimationClips from CAB-raw_h (or CAB-Sinon2077)
    clips_by_name = {}
    for sf_cand in (raw_h_sf, main_sf):
        for o in sf_cand.objects.values():
            if o.type.name == "AnimationClip":
                ctt = o.read_typetree()
                clips_by_name[ctt["m_Name"]] = ctt

    for out_key, aov_name in clip_names.items():
        ctt = clips_by_name.get(aov_name)
        assert ctt is not None, f"Clip {aov_name} not found!"
        dense = sample_clip_to_dense(ctt, fps=30.0)
        matched = 0
        for b in dense["bindings"]:
            rp = crc_to_relpath.get(b["path"])
            if rp:
                b["rel_path"] = rp
                matched += 1
        (out_subdir / "clips" / f"{out_key}.json").write_text(json.dumps(dense))
        print(f"  Clip {out_key:<16} ({aov_name}): dur={dense['duration']:.3f}s frames={dense['frame_count']} matched={matched}/{len(dense['bindings'])}")


def main():
    env = load_edras_env()
    main_sf = env.files["CAB-Sinon2077"]
    raw_h_sf = env.files["CAB-raw_h"]
    gos = {pid: o.read_typetree() for pid, o in main_sf.objects.items() if o.type.name == "GameObject"}
    trs = {pid: o.read_typetree() for pid, o in main_sf.objects.items() if o.type.name == "Transform"}

    extract_animated_rig(
        env, main_sf, raw_h_sf, gos, trs,
        OUT_DIR / "phoenix",
        mesh_pid=5572289340465976336,
        root_name="50704_LiXin_wq_skill2_niao_5_new",
        clip_names={
            "skill2_swoop": "50704_LiXin_wq_skill2_niao_5_new",
            "skill3_soar":  "50704_LiXin_wq_skill3_niao_5",
        },
    )
    extract_animated_rig(
        env, main_sf, raw_h_sf, gos, trs,
        OUT_DIR / "wings",
        mesh_pid=-4089967716976720488,
        root_name="50704_LiXin_wq_skill3_chibang_3",
        clip_names={
            "wings_unfurl": "50704_LiXin_wq_skill3_chibang_3",
        },
    )


if __name__ == "__main__":
    main()
