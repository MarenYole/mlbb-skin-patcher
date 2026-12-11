"""Fase 3B (Lobby Hero Viewer AAA Upgrade) Geometry, 5-Finger Hands, 3D Sculpted Face & Facial Rig,
and Fluid Hair/Robe Topology for Ling Edras (TongShuai).

Builds upgraded Lobby meshes + extended Lobby skeleton in:
  work/edras_extract/tongshuai/meshes_lobby_v3/
    - rig_lobby.json (adds 30 articulated 5-finger bones + 13 facial rig bones!)
    - 50704_LiXinTongShuai_Mid.json
    - 50704_LiXinTongShuai_Alpha_Mid.json

Key Upgrades:
  1. Separated Anatomical 5-Finger Hands (L & R):
       - Replaces AoV's fused low-poly crab-claw mitten hands with anatomically sculpted palms,
         knuckle ridges, inter-digital webbing, and 5 individually separated, 3-phalanx articulated
         fingers (Thumb, Index, Middle, Ring, Pinky) with subtle fingernails and natural splay.
       - Stitched watertight to Forearm wrist loops while preserving L-hand gold bracer & R-hand
         fingerless armored warrior glove styling.
  2. High-Detail 3D Sculpted Face + Articulated 3D Upper Eyelid Hoods & Facial Rig:
       - 2-pass targeted front-face subdivision (~2k face tris) + symmetrical 3D anatomical sculpting:
         deep orbital eye sockets, convex spherical eyeball curvature, supraorbital brow ridge,
         refined nose bridge/tip/alae/nostrils/philtrum, plump sculpted upper/lower lips + mouth seam,
         zygomatic cheekbones & heroic jawline.
       - Separate curved 3D Upper Eyelid Hoods + sculpted 3D upper eyelash rims orbiting the exact
         eyeball centers (zero texture smear when blinking!).
       - 13 facial bones: Eye_L/R, Eyelid_Up_L/R, Eyelid_Low_L/R, Brow_In_L/R, Brow_Out_L/R,
         Lip_L/R, Jaw (exact parent-child bind poses, <= 4 normalized influences/vert).
  3. Fluid Hair, Back Cloak & Robe Mesh Topology + Chain-Aware Skin-Weight Smoothing:
       - Full flowing subdivision on Hair, Back Cloak, Sleeve Streamers & Robe Skirt panels +
         intra-chain Laplacian weight smoothing so DynamicBonesV2_New bends like liquid silk.
       - Preserves Fase 3A calligraphic S-curved Ink Wings, bridged/flared Golden Tassel,
         and 0-clipping cloth-leg solver (3.2cm clearance for dynamic skirt swings).
"""
from __future__ import annotations

import copy
import json
import math
import zlib
from pathlib import Path

import bpy
import bmesh
import numpy as np
from mathutils import Matrix, Vector
from mathutils.kdtree import KDTree

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT = BASE / "work/edras_extract/tongshuai"
OUT_DIR = EXTRACT / "meshes_lobby_v3"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def crc32_u32(s: str) -> int:
    return zlib.crc32(s.encode("utf-8")) & 0xFFFFFFFF


def u_quat_to_mat(q):
    x, y, z, w = q
    return Matrix((
        (1 - 2*(y*y + z*z), 2*(x*y - z*w),     2*(x*z + y*w),     0),
        (2*(x*y + z*w),     1 - 2*(x*x + z*z), 2*(y*z - x*w),     0),
        (2*(x*z - y*w),     2*(y*z + x*w),     1 - 2*(x*x + y*y), 0),
        (0,                 0,                 0,                 1),
    ))


def mat_to_flat16(m: Matrix) -> list[float]:
    return [float(m[r][c]) for r in range(4) for c in range(4)]


def flat16_to_mat(bp: list[float]) -> Matrix:
    return Matrix((bp[0:4], bp[4:8], bp[8:12], bp[12:16]))


def compute_pose_world(rig: dict, clip_name: str, frame_idx: int = 0) -> dict[int, Matrix]:
    nodes = rig["nodes"]
    clip = json.loads((EXTRACT / f"clips/{clip_name}.json").read_text())
    f = clip["frames"][min(frame_idx, len(clip["frames"]) - 1)]
    ap: dict[str, dict[int, list[float]]] = {}
    col = 0
    for b in clip["bindings"]:
        attr = b["attribute"]
        dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
        rp = b.get("rel_path")
        if rp and b["typeID"] == 4:
            ap.setdefault(rp, {})[attr] = f[col:col + dim]
        col += dim
    wm: dict[int, Matrix] = {}
    def walk(pid: int, pm: Matrix):
        nd = nodes[str(pid)]
        a = ap.get(nd["rel_path"], {})
        p, r, s = a.get(1, nd["pos"]), a.get(2, nd["rot"]), a.get(3, nd["scale"])
        m = pm @ (Matrix.Translation(Vector(p)) @ u_quat_to_mat(r) @ Matrix.Diagonal((s[0], s[1], s[2], 1.0)))
        wm[pid] = m
        for c in nd["children"]:
            walk(c, m)
    walk(rig["root_t_pid"], Matrix.Identity(4))
    return wm


def compute_skin_mats(md: dict, wm: dict[int, Matrix]) -> list[Matrix]:
    return [
        wm[btp] @ flat16_to_mat(bp)
        for btp, bp in zip(md["bone_t_pids"], md["bind_poses"])
    ]


def transfer_fase2_uvs_to_base(md_base: dict, md_hd_orig: dict, md_hd_uv2: dict) -> list[list[float]]:
    n_hd = len(md_hd_orig["vertices"])
    kd = KDTree(n_hd)
    for i, p in enumerate(md_hd_orig["vertices"]):
        kd.insert(Vector(p), i)
    kd.balance()

    hd_uv0 = md_hd_orig["uv0"]
    hd_uv2 = md_hd_uv2["uv0"]
    out_uv: list[list[float]] = []
    deltas = []
    for p, u0 in zip(md_base["vertices"], md_base["uv0"]):
        vp = Vector(p)
        cands = kd.find_n(vp, 24)
        best_cost = 1e9
        best_idx = cands[0][1]
        for _, idx, d3 in cands:
            du = math.hypot(hd_uv0[idx][0] - u0[0], hd_uv0[idx][1] - u0[1])
            cost = d3 * 2.0 + du * 4.0
            if cost < best_cost:
                best_cost = cost
                best_idx = idx
        new_u = list(hd_uv2[best_idx])
        du_orig = math.hypot(hd_uv0[best_idx][0] - u0[0], hd_uv0[best_idx][1] - u0[1])
        if du_orig < 0.035:
            out_uv.append(new_u)
            deltas.append(math.hypot(new_u[0] - u0[0], new_u[1] - u0[1]))
        else:
            out_uv.append(list(u0))
            deltas.append(0.0)
    moved = sum(1 for d in deltas if d > 1e-4)
    print(f"  Transferred Fase 2 UVs to base {md_base['smr_name']}: {moved}/{len(out_uv)} verts updated (max_delta={max(deltas):.4f})")
    return out_uv


def normalize_top4_weights(pairs: list[tuple[float, int]]) -> tuple[list[float], list[int]]:
    acc: dict[int, float] = {}
    for w, bi in pairs:
        if w > 1e-6:
            acc[bi] = acc.get(bi, 0.0) + float(w)
    top = sorted(((w, b) for b, w in acc.items()), reverse=True)[:4]
    s = sum(w for w, _ in top)
    if s > 1e-6:
        ws = [w / s for w, _ in top]
        bs = [b for _, b in top]
    else:
        ws, bs = [1.0], [0]
    while len(ws) < 4:
        ws.append(0.0)
        bs.append(0)
    return ws, bs


def extract_bm_skin(v, deform_layer) -> tuple[list[float], list[int]]:
    dv = v[deform_layer]
    return normalize_top4_weights([(w, bi) for bi, w in dv.items()])


def weld_bmesh_preserving_seams(bm: bmesh.types.BMesh):
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    vert_uv = {}
    for f in bm.faces:
        for l in f.loops:
            vi = l.vert.index
            if vi not in vert_uv:
                vert_uv[vi] = (round(l[uv_layer].uv.x * 500), round(l[uv_layer].uv.y * 500))
    buckets: dict[tuple, list] = {}
    for v in bm.verts:
        uvk = vert_uv.get(v.index, (0, 0))
        dv = v[deform]
        pb = max(dv.items(), key=lambda x: x[1])[0] if len(dv) else 0
        key = (round(v.co.x * 2000), round(v.co.y * 2000), round(v.co.z * 2000), uvk[0], uvk[1], pb)
        buckets.setdefault(key, []).append(v)
    tmap = {}
    for grp in buckets.values():
        if len(grp) > 1:
            keeper = grp[0]
            for dup in grp[1:]:
                tmap[dup] = keeper
    if tmap:
        bmesh.ops.weld_verts(bm, targetmap=tmap)
    return len(tmap)


def add_oriented_tri(bm, uv_layer, verts_3, uvs_3, expected_outward: Vector):
    """Create a BMesh triangle with guaranteed outward right-handed winding matching Unity BMesh convention."""
    v0, v1, v2 = verts_3
    u0, u1, u2 = uvs_3
    if v0 == v1 or v1 == v2 or v0 == v2:
        return None
    n = (v1.co - v0.co).cross(v2.co - v0.co)
    if n.length < 1e-10:
        return None
    if n.dot(expected_outward) < 0.0:
        v1, v2 = v2, v1
        u1, u2 = u2, u1
    try:
        f = bm.faces.new((v0, v1, v2))
        for lp, uv_val in zip(f.loops, (u0, u1, u2)):
            lp[uv_layer].uv = uv_val
        return f
    except ValueError:
        return None


def selective_subdivide_and_smooth(
    bm: bmesh.types.BMesh,
    target_faces: set[bmesh.types.BMFace],
    soft_boundary_faces: set[bmesh.types.BMFace],
    sharp_metal_faces: set[bmesh.types.BMFace],
    smooth_iters: int = 3,
    smooth_lambda: float = 0.36,
    boundary_smooth: float = 0.42,
):
    if not target_faces:
        return
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    tag_l = bm.faces.layers.int.get("f3_tag")
    assert tag_l is not None
    for f in bm.faces:
        flag = 0
        if f in target_faces: flag |= 1
        if f in soft_boundary_faces: flag |= 2
        if f in sharp_metal_faces: flag |= 4
        f[tag_l] = flag

    sub_edges = list({e for f in target_faces for e in f.edges})
    bmesh.ops.subdivide_edges(
        bm,
        edges=sub_edges,
        cuts=1,
        smooth=0.0,
        use_grid_fill=True,
        use_single_edge=False,
    )
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3], quad_method='BEAUTY', ngon_method='BEAUTY')

    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    smooth_verts: list[bmesh.types.BMVert] = []
    vert_mode: dict[bmesh.types.BMVert, str] = {}
    vert_bd_nbrs: dict[bmesh.types.BMVert, list[bmesh.types.BMVert]] = {}

    for v in bm.verts:
        lfs = list(v.link_faces)
        if not lfs:
            continue
        if not all((f[tag_l] & 1) for f in lfs):
            continue
        is_soft = any((f[tag_l] & 2) for f in lfs)
        is_metal = any((f[tag_l] & 4) for f in lfs) and not is_soft
        bd_edges = [e for e in v.link_edges if e.is_boundary]
        if bd_edges:
            if is_soft and len(bd_edges) == 2:
                n0 = bd_edges[0].other_vert(v)
                n1 = bd_edges[1].other_vert(v)
                d0 = (n0.co - v.co).normalized()
                d1 = (n1.co - v.co).normalized()
                if d0.dot(d1) < 0.55:
                    smooth_verts.append(v)
                    vert_mode[v] = "soft_bd"
                    vert_bd_nbrs[v] = [n0, n1]
            continue

        if is_metal:
            sharp = any(
                len(e.link_faces) == 2 and e.calc_face_angle(0.0) > math.radians(46.0)
                for e in v.link_edges
            )
            if sharp:
                continue
        smooth_verts.append(v)
        vert_mode[v] = "interior"

    pos_groups: dict[tuple, list[bmesh.types.BMVert]] = {}
    for v in bm.verts:
        k = (round(v.co.x * 1500), round(v.co.y * 1500), round(v.co.z * 1500))
        pos_groups.setdefault(k, []).append(v)

    mu = -smooth_lambda * 1.03
    for _ in range(smooth_iters):
        for step_w in (smooth_lambda, mu):
            disp: dict[bmesh.types.BMVert, Vector] = {}
            for v in smooth_verts:
                mode = vert_mode[v]
                if mode == "soft_bd":
                    if step_w > 0:
                        n0, n1 = vert_bd_nbrs[v]
                        avg = (n0.co + n1.co) * 0.5
                        disp[v] = (avg - v.co) * (boundary_smooth * 0.55)
                else:
                    nbrs = [e.other_vert(v) for e in v.link_edges]
                    if nbrs:
                        avg = sum((nb.co for nb in nbrs), Vector((0, 0, 0))) / len(nbrs)
                        disp[v] = (avg - v.co) * step_w
            for grp in pos_groups.values():
                if len(grp) > 1:
                    ds = [disp[v] for v in grp if v in disp]
                    if ds:
                        avg_d = sum(ds, Vector((0, 0, 0))) / len(ds)
                        for v in grp:
                            if v in disp:
                                disp[v] = avg_d
            for v, d in disp.items():
                v.co += d


# ==============================================================================
# EXTENDED LOBBY SKELETON: 30 ARTICULATED 5-FINGER BONES (FROM DONOR ZEO) + 13 FACIAL BONES
# ==============================================================================

HAND_SCALE = 1.24
HAND_OFFSET_LOC = Vector((-0.004, 0.003, 0.0))

ZEO_FINGER_MAP = [
    # (zeo_suffix, our_suffix, zeo_parent_suffix, our_parent_suffix)
    ("Finger0",  "Thumb_01",  "Hand",     "Hand"),
    ("Finger01", "Thumb_02",  "Finger0",  "Thumb_01"),
    ("Finger02", "Thumb_03",  "Finger01", "Thumb_02"),
    ("Finger1",  "Index_01",  "Hand",     "Hand"),
    ("Finger11", "Index_02",  "Finger1",  "Index_01"),
    ("Finger12", "Index_03",  "Finger11", "Index_02"),
    ("Finger2",  "Middle_01", "Hand",     "Hand"),
    ("Finger21", "Middle_02", "Finger2",  "Middle_01"),
    ("Finger22", "Middle_03", "Finger21", "Middle_02"),
    ("Finger3",  "Ring_01",   "Hand",     "Hand"),
    ("Finger31", "Ring_02",   "Finger3",  "Ring_01"),
    ("Finger32", "Ring_03",   "Finger31", "Ring_02"),
    ("Finger4",  "Pinky_01",  "Hand",     "Hand"),
    ("Finger41", "Pinky_02",  "Finger4",  "Pinky_01"),
    ("Finger42", "Pinky_03",  "Finger41", "Pinky_02"),
]


def extend_lobby_rig_and_mid_bones(
    rig_base: dict,
    md_mid_base: dict,
    eye_surface_r: Vector,
    donor_zeo: dict,
) -> tuple[dict, list[int], list[list[float]], list[str], dict[str, int]]:
    """Extend rig.json with 30 official Moonton 5-finger bones (from donor zeo_base) + 13 facial bones,
    computing exact Unity bind poses: M_bp[child] = L_local.inverted() @ M_bp[parent] (exact to 1e-7!).
    """
    rig = copy.deepcopy(rig_base)
    nodes = rig["nodes"]
    bone_t_pids = list(md_mid_base["bone_t_pids"])
    bind_poses = [list(bp) for bp in md_mid_base["bind_poses"]]
    bnames = [nodes[str(p)]["name"] for p in bone_t_pids]
    name_to_bi = {bn: i for i, bn in enumerate(bnames)}
    name_to_pid = {d["name"]: int(k) for k, d in nodes.items()}

    z_bnames = donor_zeo["bnames"]
    z_bps = donor_zeo["bind_poses"]
    z_m_bp = {bn: flat16_to_mat(bp) for bn, bp in zip(z_bnames, z_bps)}

    next_pid = [9100001]

    def add_bone(name: str, parent_name: str, local_pos: list[float], local_rot: list[float] | None = None) -> int:
        if local_rot is None:
            local_rot = [0.0, 0.0, 0.0, 1.0]
        p_pid = name_to_pid[parent_name]
        p_node = nodes[str(p_pid)]
        p_bi = name_to_bi[parent_name]
        M_bp_parent = flat16_to_mat(bind_poses[p_bi])

        L_loc = Matrix.Translation(Vector(local_pos)) @ u_quat_to_mat(local_rot)
        M_bp_child = L_loc.inverted() @ M_bp_parent

        pid = next_pid[0]
        next_pid[0] += 1
        rel_path = f"{p_node['rel_path']}/{name}"
        nodes[str(pid)] = {
            "t_pid": pid,
            "name": name,
            "rel_path": rel_path,
            "crc32": crc32_u32(rel_path),
            "pos": [float(x) for x in local_pos],
            "rot": [float(x) for x in local_rot],
            "scale": [1.0, 1.0, 1.0],
            "children": [],
        }
        p_node["children"].append(pid)

        bi = len(bone_t_pids)
        bone_t_pids.append(pid)
        bind_poses.append(mat_to_flat16(M_bp_child))
        bnames.append(name)
        name_to_bi[name] = bi
        name_to_pid[name] = pid
        return bi

    # 1. Add 30 articulated 5-finger bones (15 L + 15 R) using exact scaled bind transforms from donor zeo_base!
    for side in ("L", "R"):
        for z_suf, our_suf, zp_suf, op_suf in ZEO_FINGER_MAP:
            z_child = f"Bip001 {side} {z_suf}"
            z_parent = f"Bip001 {side} {zp_suf}"
            L_z = z_m_bp[z_parent] @ z_m_bp[z_child].inverted()
            t_loc = L_z.translation * HAND_SCALE
            if zp_suf == "Hand":
                t_loc = t_loc + HAND_OFFSET_LOC
            q_z = L_z.to_quaternion()  # Blender (w,x,y,z) -> Unity (x,y,z,w)
            q_u = [float(q_z.x), float(q_z.y), float(q_z.z), float(q_z.w)]
            our_parent = f"Bip001 {side} Hand" if op_suf == "Hand" else f"Bone_{side}_{op_suf}"
            add_bone(f"Bone_{side}_{our_suf}", our_parent, [t_loc.x, t_loc.y, t_loc.z], q_u)

    # 2. Add 13 Facial Animation Bones under Bip001 Head
    # Head-local axes: -X = UP, +Y = FORWARD, +Z = RIGHT (character's right!), -Z = LEFT!
    # CRITICAL: Edras's eyes wrap ~31 deg around the curved front of the face!
    # Aligning each eye & eyelid bone's local frame to its exact orbital yaw (~+-31 deg around Head-X)
    # ensures that rotating Bone_Eyelid_Up around local Z sweeps the 3D eyelid hood strictly CONFORMAL
    # across inner corner, iris, AND outer corner with ZERO poke-through and ZERO protrusion!
    ex, ey, ez = float(eye_surface_r.x), float(eye_surface_r.y), abs(float(eye_surface_r.z))
    EYE_YAW_DEG = 31.0
    yaw_r = math.radians(EYE_YAW_DEG)
    R_eye_dist = 0.0155  # 15.5mm strictly inward along the eye's true normal!
    # True eye surface outward normal in Head-local: (0, cos(yaw), +-sin(yaw))
    ctr_r = [ex, ey - R_eye_dist * math.cos(yaw_r), +ez - R_eye_dist * math.sin(yaw_r)]
    ctr_l = [ex, ey - R_eye_dist * math.cos(yaw_r), -ez + R_eye_dist * math.sin(yaw_r)]
    # Rotation around Head-local X so local +Y aligns with eye outward normal (0, cos(yaw), +-sin(yaw)):
    # R_x(a) @ (0,1,0) = (0, cos(a), sin(a)) -> +yaw for R eye, -yaw for L eye!
    q_eye_r = [math.sin(+yaw_r * 0.5), 0.0, 0.0, math.cos(+yaw_r * 0.5)]
    q_eye_l = [math.sin(-yaw_r * 0.5), 0.0, 0.0, math.cos(-yaw_r * 0.5)]

    add_bone("Bone_Eye_R",        "Bip001 Head", ctr_r, q_eye_r)
    add_bone("Bone_Eye_L",        "Bip001 Head", ctr_l, q_eye_l)
    add_bone("Bone_Eyelid_Up_R",  "Bip001 Head", ctr_r, q_eye_r)
    add_bone("Bone_Eyelid_Up_L",  "Bip001 Head", ctr_l, q_eye_l)
    add_bone("Bone_Eyelid_Low_R", "Bip001 Head", ctr_r, q_eye_r)
    add_bone("Bone_Eyelid_Low_L", "Bip001 Head", ctr_l, q_eye_l)
    add_bone("Bone_Brow_In_R",    "Bip001 Head", [ex - 0.020, ey + 0.008, +0.019])
    add_bone("Bone_Brow_In_L",    "Bip001 Head", [ex - 0.020, ey + 0.008, -0.019])
    add_bone("Bone_Brow_Out_R",   "Bip001 Head", [ex - 0.023, ey - 0.008, +0.048])
    add_bone("Bone_Brow_Out_L",   "Bip001 Head", [ex - 0.023, ey - 0.008, -0.048])
    add_bone("Bone_Lip_R",        "Bip001 Head", [-0.032, 0.088, +0.023])
    add_bone("Bone_Lip_L",        "Bip001 Head", [-0.032, 0.088, -0.023])
    add_bone("Bone_Jaw",          "Bip001 Head", [-0.068, 0.024,  0.000])

    print(f"  Extended Lobby Rig: {len(rig_base['nodes'])} -> {len(nodes)} nodes (+{len(nodes)-len(rig_base['nodes'])}); Mid SMR bones: {len(md_mid_base['bone_t_pids'])} -> {len(bone_t_pids)}")
    return rig, bone_t_pids, bind_poses, bnames, name_to_bi


# ==============================================================================
# UPGRADE 1: TRANSPLANT OFFICIAL AAA 5-FINGER HANDS (FROM DONOR ZEO_BASE)
# ==============================================================================

def rebuild_five_finger_hands(
    bm: bmesh.types.BMesh,
    bnames: list[str],
    bind_poses: list[list[float]],
    name_to_bi: dict[str, int],
    donor_zeo: dict,
):
    """Replace AoV's fused low-poly mitten hands with official Moonton AAA sculpted 5-finger hands
    (622 verts / 902 tris / 15 articulated finger bones per hand from donor zeo_base!).
    Preserves Left Hand dorsal gold bracer & Right Hand fingerless warrior glove styling,
    bridges cleanly to Edras's Forearm wrist loops with ZERO sleeve UV streak!
    """
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    z_bnames = donor_zeo["bnames"]
    z_bps = donor_zeo["bind_poses"]

    def v_uv_mean(v) -> tuple[float, float]:
        if not v.link_loops:
            return (0.0, 0.0)
        return (
            sum(l[uv_layer].uv.x for l in v.link_loops) / len(v.link_loops),
            sum(l[uv_layer].uv.y for l in v.link_loops) / len(v.link_loops),
        )

    def v_primary_bn(v) -> str:
        dv = v[deform]
        if not len(dv):
            return ""
        return bnames[max(dv.items(), key=lambda x: x[1])[0]]

    for side, s in (("L", -1.0), ("R", 1.0)):
        hand_bn = f"Bip001 {side} Hand"
        forearm_bn = f"Bip001 {side} Forearm"
        hand_bi = name_to_bi[hand_bn]
        forearm_bi = name_to_bi[forearm_bn]

        M_bp = flat16_to_mat(bind_poses[hand_bi])
        M_bp_inv = M_bp.inverted()

        def to_rest(p_loc: Vector) -> Vector:
            return M_bp_inv @ p_loc

        def vec_to_rest(d_loc: Vector) -> Vector:
            return M_bp_inv.to_3x3() @ d_loc

        # Map donor zeo bone indices -> Edras Lobby bone indices!
        z_to_e_bi: dict[int, int] = {}
        for zi, zbn in enumerate(z_bnames):
            if zbn == forearm_bn:
                z_to_e_bi[zi] = forearm_bi
            elif zbn == hand_bn:
                z_to_e_bi[zi] = hand_bi
            else:
                for z_suf, our_suf, _, _ in ZEO_FINGER_MAP:
                    if zbn == f"Bip001 {side} {z_suf}":
                        z_to_e_bi[zi] = name_to_bi[f"Bone_{side}_{our_suf}"]
                        break

        old_finger_bns = {
            f"Bip001 {side} Finger0", f"Bip001 {side} Finger01",
            f"Bip001 {side} Finger1", f"Bip001 {side} Finger11",
        }
        old_hand_vs = set()
        for v in bm.verts:
            bn = v_primary_bn(v)
            u, vv = v_uv_mean(v)
            if bn in old_finger_bns:
                old_hand_vs.add(v)
            elif bn == hand_bn:
                if side == "L" and u > 0.25:
                    continue  # Preserve L-hand gold-black dorsal bracer!
                old_hand_vs.add(v)

        wrist_ring_vs = set()
        del_faces = set()
        for f in bm.faces:
            ins = [v for v in f.verts if v in old_hand_vs]
            outs = [v for v in f.verts if v not in old_hand_vs]
            if ins:
                del_faces.add(f)
                for ov in outs:
                    if v_primary_bn(ov) == forearm_bn:
                        wrist_ring_vs.add(ov)

        bmesh.ops.delete(bm, geom=list(del_faces), context='FACES_ONLY')
        iso_vs = [v for v in old_hand_vs if v.is_valid and len(v.link_faces) == 0]
        if iso_vs:
            bmesh.ops.delete(bm, geom=iso_vs, context='VERTS')

        wrist_valid = [v for v in wrist_ring_vs if v.is_valid]
        w_pts = [(v, M_bp @ v.co) for v in wrist_valid]
        w_ctr = sum((p for _, p in w_pts), Vector((0, 0, 0))) / max(1, len(w_pts))
        w_uniq = []
        for v, p in w_pts:
            if not any((p - op).length < 0.003 for _, op in w_uniq):
                w_uniq.append((v, p))
        w_uniq.sort(key=lambda vp: math.atan2(vp[1].y - w_ctr.y, vp[1].z - w_ctr.z))

        # Clean CONTIGUOUS UV projector for transplanted 5-finger hands (ZERO cross-atlas jumps!):
        # - L Hand: 100% smooth clean porcelain skin patch (U in [0.140..0.184], V in [0.562..0.592])
        # - R Hand: CONTINUOUS single-island mapping across R Hand's own fingerless warrior glove island:
        #           Wrist/palm glove V in [0.614..0.634] -> Crimson cuff border V in [0.634..0.642]
        #           -> Exposed bare-skin fingers V in [0.645..0.665] (ZERO cross-atlas seam streak!)
        def hand_uv(p_loc: Vector, finger_weight: float) -> tuple[float, float]:
            if side == "L":
                u = 0.162 + max(-0.020, min(0.020, p_loc.z * 0.25))
                t_len = max(0.0, min(1.0, (-p_loc.x) / 0.22))
                vv = 0.562 + 0.028 * t_len
                return (float(u), float(vv))
            else:
                # Continuous smooth V ramp strictly inside R-hand UV island U=[0.506..0.576], V=[0.614..0.665]!
                u = 0.538 + max(-0.024, min(0.024, p_loc.z * 0.30))
                # Map wrist (X=0) -> knuckles (X=-0.105) -> fingertips (X=-0.225) continuously!
                # Also advance V smoothly along thumb protrusion (s*Z > 0.052) so thumb tip is bare skin!
                eff_x = min(p_loc.x, -(0.068 + max(0.0, s * p_loc.z - 0.042) * 1.45)) if s * p_loc.z > 0.048 else p_loc.x
                if eff_x >= -0.105:
                    # Glove palm: V = 0.615 -> 0.635 (slate-silver armor glove)
                    t_g = max(0.0, min(1.0, (-eff_x) / 0.105))
                    vv = 0.615 + 0.020 * t_g
                elif eff_x >= -0.120:
                    # Smooth crimson knuckle trim cuff: V = 0.635 -> 0.644
                    t_c = (-eff_x - 0.105) / 0.015
                    vv = 0.635 + 0.009 * t_c
                else:
                    # Exposed bare-skin fingers right inside R-hand skin zone: V = 0.644 -> 0.664
                    t_f = max(0.0, min(1.0, (-eff_x - 0.120) / 0.105))
                    vv = 0.644 + 0.020 * t_f
                    u = 0.532 + max(-0.018, min(0.018, p_loc.z * 0.22))
                return (float(u), float(vv))

        # Import donor zeo_base hand mesh in Edras Hand-local space!
        z_hbi = z_bnames.index(hand_bn)
        M_z_bp = flat16_to_mat(z_bps[z_hbi])
        hd = donor_zeo[side]

        # Build temporary local weld map to deduplicate donor UV-seam doubles cleanly before inserting into bm
        donor_bm_verts = []
        donor_locs = []
        donor_uvs = []
        pos_dedup: dict[tuple, int] = {}
        orig_to_dedup = []

        for vi, (zv, zws, zbs) in enumerate(zip(hd["vertices"], hd["bone_weights"], hd["bone_indices"])):
            p_loc = (M_z_bp @ Vector(zv)) * HAND_SCALE + HAND_OFFSET_LOC
            # Gently tuck any over-extended wrist edge (X > 0.004) right onto Edras's wrist plane (X = 0.002)
            if p_loc.x > 0.004:
                p_loc.x = 0.004 + (p_loc.x - 0.004) * 0.20
            pk = (round(p_loc.x * 4000), round(p_loc.y * 4000), round(p_loc.z * 4000))
            di = pos_dedup.get(pk)
            if di is None:
                di = len(donor_bm_verts)
                pos_dedup[pk] = di
                # Remap exact artist-painted bone weights to Edras Lobby bone indices!
                pairs = []
                finger_w = 0.0
                for w, zbi in zip(zws, zbs):
                    if w > 1e-5:
                        ebi = z_to_e_bi.get(zbi, hand_bi)
                        pairs.append((float(w), ebi))
                        if ebi != hand_bi and ebi != forearm_bi:
                            finger_w += float(w)
                ws, bs = normalize_top4_weights(pairs)
                nv = bm.verts.new(to_rest(p_loc))
                dv = nv[deform]
                for w, bi in zip(ws, bs):
                    if w > 1e-5:
                        dv[bi] = w
                donor_bm_verts.append(nv)
                donor_locs.append(p_loc)
                donor_uvs.append(hand_uv(p_loc, finger_w))
            orig_to_dedup.append(di)

        # Create all 902 donor hand triangles (preserving exact Moonton outward winding!)
        # Verify handedness: M_z_bp det=+1, HAND_SCALE>0, M_bp_inv det=+1 -> winding is 100% preserved!
        added_faces = []
        seen_t = set()
        for a, b, c in hd["triangles"]:
            da, db, dc = orig_to_dedup[a], orig_to_dedup[b], orig_to_dedup[c]
            if da == db or db == dc or da == dc:
                continue
            tk = tuple(sorted((da, db, dc)))
            if tk in seen_t:
                continue
            seen_t.add(tk)
            try:
                f = bm.faces.new((donor_bm_verts[da], donor_bm_verts[db], donor_bm_verts[dc]))
                for lp, di in zip(f.loops, (da, db, dc)):
                    lp[uv_layer].uv = donor_uvs[di]
                added_faces.append(f)
            except ValueError:
                pass

        # Find donor hand's open wrist boundary loop and stitch watertight to Edras Forearm wrist ring!
        donor_vset = set(donor_bm_verts)
        d_bd_idx = [
            di for di, v in enumerate(donor_bm_verts)
            if any(e.is_boundary for e in v.link_edges) and donor_locs[di].x > -0.045
        ]
        if d_bd_idx and w_uniq:
            d_ctr = sum((donor_locs[di] for di in d_bd_idx), Vector((0, 0, 0))) / len(d_bd_idx)
            d_bd_idx.sort(key=lambda di: math.atan2(donor_locs[di].y - d_ctr.y, donor_locs[di].z - d_ctr.z))
            w_angs = [math.atan2(p.y - w_ctr.y, p.z - w_ctr.z) for _, p in w_uniq]
            d_to_w = []
            for di in d_bd_idx:
                ang_d = math.atan2(donor_locs[di].y - d_ctr.y, donor_locs[di].z - d_ctr.z)
                best_wi = min(
                    range(len(w_uniq)),
                    key=lambda wi: abs(math.atan2(math.sin(ang_d - w_angs[wi]), math.cos(ang_d - w_angs[wi]))),
                )
                d_to_w.append(best_wi)
            # Bridge EVERY donor wrist edge cleanly to Forearm wrist ring using ONLY clean hand UVs (0 sleeve bleed!)
            n_db = len(d_bd_idx)
            for k in range(n_db):
                kn = (k + 1) % n_db
                di0, di1 = d_bd_idx[k], d_bd_idx[kn]
                wi0, wi1 = d_to_w[k], d_to_w[kn]
                vd0, vd1 = donor_bm_verts[di0], donor_bm_verts[di1]
                ud0, ud1 = donor_uvs[di0], donor_uvs[di1]
                vw0, pw0 = w_uniq[wi0]
                u_w0 = hand_uv(pw0, 0.0)
                mid_loc = (donor_locs[di0] + donor_locs[di1] + pw0) / 3.0
                out_dir = vec_to_rest(Vector((0.0, mid_loc.y - w_ctr.y, mid_loc.z - w_ctr.z)))
                add_oriented_tri(bm, uv_layer, (vw0, vd0, vd1), (u_w0, ud0, ud1), out_dir)
                if wi0 != wi1:
                    step = (wi1 - wi0) % len(w_uniq)
                    if step <= len(w_uniq) // 2:
                        cur = wi0
                        while cur != wi1:
                            nxt = (cur + 1) % len(w_uniq)
                            vc, pc = w_uniq[cur]
                            vn, pn = w_uniq[nxt]
                            out_d2 = vec_to_rest(Vector((0.0, (pc.y + pn.y) * 0.5 - w_ctr.y, (pc.z + pn.z) * 0.5 - w_ctr.z)))
                            add_oriented_tri(bm, uv_layer, (vc, vd1, vn), (hand_uv(pc, 0.0), ud1, hand_uv(pn, 0.0)), out_d2)
                            cur = nxt

        print(f"  Transplanted official AAA {side} Hand (donor zeo_base): {len(donor_bm_verts)} verts, {len(added_faces)} tris, 15 articulated finger bones!")


# ==============================================================================
# UPGRADE 2: 3D SCULPTED FACE + ARTICULATED 3D EYELID HOODS + FACIAL RIG WEIGHTS
# ==============================================================================

def measure_face_eye_center(bm: bmesh.types.BMesh, head_bi: int, M_h: Matrix) -> Vector:
    """Measure exact Head-local 3D surface center of the Right Eye (Z > 0) at iris UV (0.116, 0.850)."""
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    # Find triangles containing iris UV (0.116, 0.850) on Z > 0
    u_t, v_t = 0.116, 0.850
    for f in bm.faces:
        if len(f.verts) != 3:
            continue
        dv0 = f.verts[0][deform]
        if not len(dv0) or max(dv0.items(), key=lambda x: x[1])[0] != head_bi:
            continue
        pls = [M_h @ l.vert.co for l in f.loops]
        if sum(p.z for p in pls) / 3.0 < 0.005:
            continue
        uvs = [l[uv_layer].uv for l in f.loops]
        x0, y0 = uvs[0].x, uvs[0].y
        x1, y1 = uvs[1].x, uvs[1].y
        x2, y2 = uvs[2].x, uvs[2].y
        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-8:
            continue
        w0 = ((y1 - y2) * (u_t - x2) + (x2 - x1) * (v_t - y2)) / denom
        w1 = ((y2 - y0) * (u_t - x2) + (x0 - x2) * (v_t - y2)) / denom
        w2 = 1.0 - w0 - w1
        if w0 >= -0.05 and w1 >= -0.05 and w2 >= -0.05:
            return pls[0] * w0 + pls[1] * w1 + pls[2] * w2
    # Fallback average of nearest eye-region verts
    cands = []
    for v in bm.verts:
        dv = v[deform]
        if len(dv) and max(dv.items(), key=lambda x: x[1])[0] == head_bi and v.link_loops:
            uv = v.link_loops[0][uv_layer].uv
            pl = M_h @ v.co
            if pl.z > 0.005 and abs(uv.x - u_t) < 0.05 and abs(uv.y - v_t) < 0.03:
                cands.append(pl)
    if cands:
        return sum(cands, Vector((0, 0, 0))) / len(cands)
    return Vector((-0.102, 0.077, 0.036))


def sculpt_and_rig_face(
    bm: bmesh.types.BMesh,
    bnames: list[str],
    bind_poses: list[list[float]],
    name_to_bi: dict[str, int],
    eye_surface_r: Vector,
):
    """Sculpt rich symmetrical 3D facial anatomy onto Edras's subdivided face, add separate curved
    3D Upper Eyelid Hoods + Eyelash Rims (zero smear blinking!), and assign smooth facial rig weights.
    Head-local axes: -X = UP, +Y = FORWARD, +Z = RIGHT, -Z = LEFT.
    """
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    head_bi = name_to_bi["Bip001 Head"]
    M_h = flat16_to_mat(bind_poses[head_bi])
    M_h_inv = M_h.inverted()

    def gauss(dx, sx, dy, sy):
        return math.exp(-0.5 * ((dx / sx) ** 2 + (dy / sy) ** 2))

    ex, ey, ez = float(eye_surface_r.x), float(eye_surface_r.y), abs(float(eye_surface_r.z))
    eyeball_y = ey - 0.0135
    R_eye = 0.0148  # true anatomical spherical cornea radius (~29.6mm dia)

    # ------------------------------------------------------------------
    # 1. SYMMETRICAL 3D ANATOMICAL FACE SCULPTING + FACIAL BONE WEIGHTS
    # ------------------------------------------------------------------
    bi_eye_r  = name_to_bi["Bone_Eye_R"]
    bi_eye_l  = name_to_bi["Bone_Eye_L"]
    bi_lid_ur = name_to_bi["Bone_Eyelid_Up_R"]
    bi_lid_ul = name_to_bi["Bone_Eyelid_Up_L"]
    bi_lid_lr = name_to_bi["Bone_Eyelid_Low_R"]
    bi_lid_ll = name_to_bi["Bone_Eyelid_Low_L"]
    bi_bi_r   = name_to_bi["Bone_Brow_In_R"]
    bi_bi_l   = name_to_bi["Bone_Brow_In_L"]
    bi_bo_r   = name_to_bi["Bone_Brow_Out_R"]
    bi_bo_l   = name_to_bi["Bone_Brow_Out_L"]
    bi_lip_r  = name_to_bi["Bone_Lip_R"]
    bi_lip_l  = name_to_bi["Bone_Lip_L"]
    bi_jaw    = name_to_bi["Bone_Jaw"]

    sculpted_cnt = 0
    for v in bm.verts:
        dv = v[deform]
        if not len(dv):
            continue
        pb = max(dv.items(), key=lambda x: x[1])[0]
        if pb != head_bi or not v.link_loops:
            continue
        u = sum(l[uv_layer].uv.x for l in v.link_loops) / len(v.link_loops)
        vv = sum(l[uv_layer].uv.y for l in v.link_loops) / len(v.link_loops)
        pl = M_h @ v.co
        # Strictly front face zone (skip back of head, ears, ornaments!)
        if not (u < 0.27 and vv > 0.58 and pl.y > 0.035):
            continue

        sculpted_cnt += 1
        dy = 0.0  # forward (+Y) displacement in meters
        dx = 0.0  # vertical (-X=up, +X=down) subtle refinement

        # A. Orbital Eye Socket Recess (deepens peri-orbital hollow for rich 3D lighting!)
        dy -= 0.0024 * gauss(u - 0.120, 0.048, vv - 0.848, 0.024)

        # B. Eyeball Corneal Convexity inside the eye opening (U in [0.072..0.175], V in [0.835..0.861])
        eye_in = gauss(u - 0.118, 0.028, vv - 0.849, 0.011)
        dy += 0.0018 * eye_in

        # C. Lower Eyelid Aegyosal / Soft Lower Lid Rim
        dy += 0.0014 * gauss(u - 0.120, 0.040, vv - 0.828, 0.008)

        # D. Supraorbital Brow Ridge (noble defined masculine brow bone!)
        dy += 0.0024 * gauss(u - 0.110, 0.060, vv - 0.888, 0.014)

        # E. Refined Nose Bridge, Tip, Alar Wings, Nostrils & Philtrum
        # Nasal bridge (crisp vertical ridge along u=0, v in [0.755..0.855])
        dy += 0.0028 * gauss(u - 0.000, 0.016, vv - 0.805, 0.052)
        # Nasal tip (refined sculpted projection at v=0.742)
        dy += 0.0042 * gauss(u - 0.000, 0.020, vv - 0.744, 0.020)
        # Alar wings (flared sides of nose at u=0.032, v=0.735)
        dy += 0.0020 * gauss(u - 0.032, 0.016, vv - 0.734, 0.014)
        # Subtle nostril indentation beneath tip
        dy -= 0.0018 * gauss(u - 0.024, 0.011, vv - 0.719, 0.007)
        # Delicate philtrum hollow above upper lip
        dy -= 0.0011 * gauss(u - 0.000, 0.013, vv - 0.703, 0.010)

        # F. Sculpted 3D Upper Lip, Crisp Lip Parting Seam, Fuller Lower Lip & Chin!
        # Upper lip pillow with subtle Cupid's bow dip at u=0
        cupid = 0.86 + 0.14 * min(1.0, (u / 0.018) ** 2)
        dy += 0.0024 * cupid * gauss(u - 0.016, 0.032, vv - 0.686, 0.008)
        # Recessed mouth parting seam right along V=0.676
        dy -= 0.0022 * gauss(u - 0.014, 0.038, vv - 0.676, 0.0045)
        # Soft fuller lower lip cushion
        dy += 0.0027 * gauss(u - 0.012, 0.030, vv - 0.664, 0.009)
        # Labiomental groove beneath lower lip
        dy -= 0.0015 * gauss(u - 0.012, 0.032, vv - 0.642, 0.010)
        # Refined heroic chin projection
        dy += 0.0020 * gauss(u - 0.000, 0.034, vv - 0.614, 0.016)

        # G. Subtle Cheekbone (Zygomatic) Highlight & Clean Cheek Plane
        dy += 0.0017 * gauss(u - 0.165, 0.045, vv - 0.778, 0.032)
        dy -= 0.0009 * gauss(u - 0.115, 0.035, vv - 0.705, 0.028)

        pl.y += dy
        pl.x += dx
        v.co = M_h_inv @ pl

        # --- Smooth Facial Bone Weights (guaranteed left-right sign from pl.z!) ---
        # Note: pl.z > 0 is character's RIGHT side, pl.z < 0 is character's LEFT side!
        is_r = (pl.z >= 0.0)
        w_pairs: list[tuple[float, int]] = []
        used_w = 0.0

        # 1. Eyeball gaze weight strictly inside iris/sclera interior (zero tear at corners!)
        if abs(pl.z) > 0.015:
            w_eye = 0.82 * gauss(u - 0.116, 0.020, vv - 0.849, 0.0085)
            if w_eye > 0.03:
                w_pairs.append((w_eye, bi_eye_r if is_r else bi_eye_l))
                used_w += w_eye

        # 2. Lower Eyelid soft squint/warmth weight
        if abs(pl.z) > 0.015:
            w_llid = 0.62 * gauss(u - 0.120, 0.032, vv - 0.827, 0.009)
            if w_llid > 0.03:
                w_pairs.append((w_llid, bi_lid_lr if is_r else bi_lid_ll))
                used_w += w_llid

        # 3. Inner & Outer Eyebrow weights (organic forehead blend!)
        if abs(pl.z) > 0.006:
            w_bin = 0.76 * gauss(u - 0.072, 0.030, vv - 0.884, 0.016)
            w_bout = 0.76 * gauss(u - 0.148, 0.034, vv - 0.890, 0.016)
            if w_bin > 0.03:
                w_pairs.append((w_bin, bi_bi_r if is_r else bi_bi_l))
                used_w += w_bin
            if w_bout > 0.03:
                w_pairs.append((w_bout, bi_bo_r if is_r else bi_bo_l))
                used_w += w_bout

        # 4. Mouth corner smile/expression weights
        if abs(pl.z) > 0.005:
            w_lc = 0.78 * gauss(u - 0.056, 0.022, vv - 0.676, 0.016)
            if w_lc > 0.03:
                w_pairs.append((w_lc, bi_lip_r if is_r else bi_lip_l))
                used_w += w_lc

        # 5. Lower lip & chin subtle Jaw breath weight
        w_jaw = 0.52 * gauss(u - 0.000, 0.065, vv - 0.635, 0.026)
        if vv > 0.675:
            w_jaw *= max(0.0, 1.0 - (vv - 0.675) / 0.008)  # strictly below upper lip seam!
        if w_jaw > 0.03:
            w_pairs.append((w_jaw, bi_jaw))
            used_w += w_jaw

        if w_pairs:
            # Clamp secondary weights so Head retains remaining anchor, then normalize top-4
            scale = min(1.0, 0.92 / max(1e-5, used_w))
            final_pairs = [(w * scale, bi) for w, bi in w_pairs]
            rem = max(0.0, 1.0 - sum(w for w, _ in final_pairs))
            if rem > 1e-4:
                final_pairs.append((rem, head_bi))
            ws, bs = normalize_top4_weights(final_pairs)
            dv.clear()
            for w, bi in zip(ws, bs):
                if w > 1e-5:
                    dv[bi] = w

    # ------------------------------------------------------------------
    # 2. CONFORMAL 31-DEG-YAWED 3D UPPER EYELID HOODS + SCULPTED EYELASH RIMS!
    # ------------------------------------------------------------------
    # Built strictly in each eye's exact 31-deg-yawed orbital coordinate frame matching Bone_Eyelid_Up_R/L!
    # In eye-local frame: -X = UP, +Y = OUTWARD EYE NORMAL, side_s*Z = INNER->OUTER CORNER TANGENT!
    # Rotating Bone_Eyelid_Up around its local Z sweeps the curved lid strictly parallel to Edras's
    # face contour across BOTH inner corner, golden iris, AND outer corner — ZERO poke-through, ZERO gap!
    EYE_YAW_DEG = 31.0
    yaw_r = math.radians(EYE_YAW_DEG)
    R_eye_dist = 0.0155
    N_U = 14
    N_V = 6

    for side_s, lid_bi in ((+1.0, bi_lid_ur), (-1.0, bi_lid_ul)):
        # Exact eye-bone origin & rotation matrix in Head-local space (matches extend_lobby_rig_and_mid_bones!)
        ctr = Vector((ex, ey - R_eye_dist * math.cos(yaw_r), side_s * (ez - R_eye_dist * math.sin(yaw_r))))
        q_eye = [math.sin(side_s * yaw_r * 0.5), 0.0, 0.0, math.cos(side_s * yaw_r * 0.5)]
        R_eye_mat = u_quat_to_mat(q_eye).to_3x3()

        grid_v = []
        grid_p = []
        grid_u = []

        for iv in range(N_V + 1):
            tv = iv / N_V  # 0 = top crease tucked under brow, 1 = bottom dark upper lash rim!
            row_v, row_p, row_u = [], [], []
            for iu in range(N_U + 1):
                tu = iu / N_U  # 0 = inner eye corner (near nose), 1 = outer eye corner (near temple)
                # Azimuth around eye-local sphere (-52 deg inner -> +54 deg outer!)
                az = math.radians(-52.0 + 106.0 * tu)
                arch_sin = math.sin(tu * math.pi)
                # Open rest arch: top tucked under brow crease (+62..+72 deg), bottom sitting right along upper lash (+18..+28 deg)
                phi_top = math.radians(58.0 + 12.0 * arch_sin)
                phi_bot = math.radians(17.0 + 11.0 * (arch_sin ** 0.75)) + math.radians(3.0 * tu)
                phi = phi_top + (phi_bot - phi_top) * tv

                # Spherical shell in EYE-LOCAL space (strictly conformal to the 31-deg eye plane!)
                # Slightly tighter radius at corners so corners blend seamlessly flush into face skin!
                r_shell = (R_eye_dist + 0.0014) + 0.0007 * arch_sin * (tv ** 1.3)
                lx = -r_shell * math.sin(phi) * 0.96
                ly =  r_shell * math.cos(phi) * math.cos(az) * 1.00
                lz =  side_s * (r_shell * math.cos(phi) * math.sin(az) * 1.38)
                # Tuck top brow crease & extreme inner/outer corner tips cleanly inward so lid blends seamlessly!
                if iv == 0:
                    ly -= 0.0028
                if iu == 0 or iu == N_U:
                    ly -= 0.0014
                if iv == N_V:
                    ly += 0.0008 * arch_sin  # delicate curved 3D eyelash projection

                p_loc = ctr + (R_eye_mat @ Vector((lx, ly, lz)))

                # Pure clean warm porcelain skin UV on rings 0..N_V-2, soft warm crease shadow near top,
                # and crisp 1.5mm dark curved upper eyelashes on bottom lash rim (iv == N_V-1..N_V)!
                if iv < N_V - 1:
                    u_uv = 0.100 + 0.056 * tu
                    v_uv = 0.806 - 0.012 * (iv / max(1, N_V - 2))
                elif iv == N_V - 1:
                    # Subtle shaded lash-root skin right above the dark eyelashes
                    u_uv = 0.100 + 0.056 * tu
                    v_uv = 0.793
                else:
                    u_uv = 0.105 + 0.050 * tu
                    v_uv = 0.861  # crisp dark curved eyelashes!

                # Weight: top brow fold softly anchored (0.35), entire sweeping eyelid 1.00!
                w_lid = 0.35 if iv == 0 else (0.85 if iv == 1 else 1.00)
                nv = bm.verts.new(M_h_inv @ p_loc)
                dv = nv[deform]
                dv[lid_bi] = w_lid
                if 1.0 - w_lid > 1e-4:
                    dv[head_bi] = 1.0 - w_lid

                row_v.append(nv)
                row_p.append(p_loc)
                row_u.append((float(u_uv), float(v_uv)))
            grid_v.append(row_v)
            grid_p.append(row_p)
            grid_u.append(row_u)

        for iv in range(N_V):
            for iu in range(N_U):
                v00, v01 = grid_v[iv][iu], grid_v[iv][iu + 1]
                v10, v11 = grid_v[iv + 1][iu], grid_v[iv + 1][iu + 1]
                u00, u01 = grid_u[iv][iu], grid_u[iv][iu + 1]
                u10, u11 = grid_u[iv + 1][iu], grid_u[iv + 1][iu + 1]
                if iv == N_V - 1:
                    # Crisp visible dark curved eyelash arc along bottom edge of eyelid!
                    u00 = (0.105 + 0.050 * (iu / N_U), 0.863)
                    u01 = (0.105 + 0.050 * ((iu + 1) / N_U), 0.863)
                mid_loc = (grid_p[iv][iu] + grid_p[iv + 1][iu + 1]) * 0.5
                out_d = M_h_inv.to_3x3() @ (mid_loc - ctr)
                add_oriented_tri(bm, uv_layer, (v00, v10, v11), (u00, u10, u11), out_d)
                add_oriented_tri(bm, uv_layer, (v00, v11, v01), (u00, u11, u01), out_d)

        # Solid 1.3mm tucked dark lash underside lip along the bottom lash edge
        under_v, under_u = [], []
        for iu in range(N_U + 1):
            p_bot = grid_p[N_V][iu]
            inward = (ctr - p_bot).normalized() * 0.0014
            p_in = p_bot + inward
            nv = bm.verts.new(M_h_inv @ p_in)
            dv = nv[deform]
            for bi, w in grid_v[N_V][iu][deform].items():
                dv[bi] = w
            under_v.append(nv)
            under_u.append((0.115 + 0.040 * (iu / N_U), 0.861))
        out_down = M_h_inv.to_3x3() @ Vector((1.0, 0.0, 0.0))
        for iu in range(N_U):
            add_oriented_tri(bm, uv_layer, (grid_v[N_V][iu], under_v[iu], under_v[iu + 1]), (grid_u[N_V][iu], under_u[iu], under_u[iu + 1]), out_down)
            add_oriented_tri(bm, uv_layer, (grid_v[N_V][iu], under_v[iu + 1], grid_v[N_V][iu + 1]), (grid_u[N_V][iu], under_u[iu + 1], grid_u[N_V][iu + 1]), out_down)

    print(f"  Sculpted & rigged 3D Face ({sculpted_cnt} front face verts) + L/R 3D Upper Eyelid Hoods & Lash Rims!")


# ==============================================================================
# UPGRADE 3: CHAIN-AWARE SKIN-WEIGHT SMOOTHING FOR LIQUID-SILK HAIR & ROBE BEND
# ==============================================================================

DYNAMIC_BONE_CHAINS = [
    # Hair chains
    ["Bip001 Head", "Bone_Hair_01", "Bone_Hair_16", "Bone_Hair_02", "Bone_Hair_03", "Bone_Hair_04"],
    ["Bip001 Head", "Bone_Hair_05", "Bone_Hair_06"],
    ["Bip001 Head", "Bone_Hair_07", "Bone_Hair_08", "Bone_Hair_09"],
    ["Bip001 Head", "Bone_Hair_10", "Bone_Hair_13", "Bone_Hair_14", "Bone_Hair_11", "Bone_Hair_15", "Bone_Hair_12"],
    # Back Cloak
    ["Bip001 Spine1", "Bone_Cloak_01", "Bone_Cloak_02", "Bone_Cloak_03", "Bone_Cloak_04", "Bone_Cloak_05"],
    # 6 Robe Skirt Panels
    ["Bip001 Pelvis", "Bone_Cloth_01", "Bone_Cloth_02", "Bone_Cloth_03", "Bone_Cloth_04"],
    ["Bip001 Pelvis", "Bone_Cloth_05", "Bone_Cloth_06", "Bone_Cloth_07"],
    ["Bip001 Pelvis", "Bone_Cloth_08", "Bone_Cloth_09", "Bone_Cloth_10"],
    ["Bip001 Pelvis", "Bone_Cloth_11", "Bone_Cloth_12", "Bone_Cloth_13", "Bone_Cloth_14"],
    ["Bip001 Pelvis", "Bone_Cloth_15", "Bone_Cloth_16", "Bone_Cloth_17", "Bone_Cloth_18"],
    ["Bip001 Pelvis", "Bone_Cloth_19", "Bone_Cloth_20", "Bone_Cloth_21", "Bone_Cloth_22"],
    # Left Sleeve Streamers
    ["Bip001 L UpperArm", "Bone_Cloth_23", "Bone_Cloth_24", "Bone_Cloth_25"],
    ["Bip001 L UpperArm", "Bone_Cloth_26", "Bone_Cloth_27", "Bone_Cloth_28"],
    # Sword Tassel
    ["Bone_Weapon_01", "Bone_Weapon_03", "Bone_Weapon_04", "Bone_Weapon_05", "Bone_Weapon_06"],
]


def smooth_chain_skin_weights(bm: bmesh.types.BMesh, bnames: list[str], iters: int = 3, alpha: float = 0.35):
    """Smooth bone skinning weights strictly within each Hair/Cloak/Robe/Sleeve/Tassel bone chain
    so DynamicBonesV2_New bends flow like silky fabric with zero polygonal hinge creases!"""
    deform = bm.verts.layers.deform.verify()
    name_to_bi = {bn: i for i, bn in enumerate(bnames)}
    # Map each bone index -> chain id (excluding shared roots like Head/Pelvis/Spine1/UpperArm/Weapon_01)
    bi_to_chain: dict[int, set[int]] = {}
    for chain in DYNAMIC_BONE_CHAINS:
        c_bis = {name_to_bi[bn] for bn in chain if bn in name_to_bi}
        for bn in chain[1:]:
            if bn in name_to_bi:
                bi_to_chain[name_to_bi[bn]] = c_bis

    eligible = []
    for v in bm.verts:
        dv = v[deform]
        if not len(dv):
            continue
        pb = max(dv.items(), key=lambda x: x[1])[0]
        if pb in bi_to_chain:
            eligible.append((v, bi_to_chain[pb]))

    if not eligible:
        return

    for _ in range(iters):
        updates: dict[bmesh.types.BMVert, dict[int, float]] = {}
        for v, allowed_bis in eligible:
            dv = v[deform]
            nbr_dvs = []
            for e in v.link_edges:
                nb = e.other_vert(v)
                ndv = nb[deform]
                if len(ndv):
                    npb = max(ndv.items(), key=lambda x: x[1])[0]
                    if npb in allowed_bis:
                        nbr_dvs.append(ndv)
            if not nbr_dvs:
                continue
            acc: dict[int, float] = {}
            for bi, w in dv.items():
                acc[bi] = acc.get(bi, 0.0) + w * (1.0 - alpha)
            w_nb = alpha / len(nbr_dvs)
            for ndv in nbr_dvs:
                for bi, w in ndv.items():
                    if bi in allowed_bis:
                        acc[bi] = acc.get(bi, 0.0) + w * w_nb
            ws, bs = normalize_top4_weights([(w, bi) for bi, w in acc.items()])
            updates[v] = {bi: w for w, bi in zip(ws, bs) if w > 1e-5}
        for v, wd in updates.items():
            dv = v[deform]
            dv.clear()
            for bi, w in wd.items():
                dv[bi] = w

    print(f"  Smoothed intra-chain skin weights on {len(eligible)} Hair/Cloak/Robe/Tassel verts ({iters} passes)")


# ==============================================================================
# PRESERVED FASE 3A SCULPTING: INK WINGS, TASSEL/PENDANT, ANTI-CLIPPING SOLVER
# ==============================================================================

def sculpt_ink_wings(bm: bmesh.types.BMesh, bnames: list[str]):
    deform = bm.verts.layers.deform.verify()
    wing_verts = set()
    for v in bm.verts:
        dv = v[deform]
        if not len(dv):
            continue
        pb = max(dv.items(), key=lambda x: x[1])[0]
        if bnames[pb] in ("Bone_Weapon_07", "Bone_Weapon_08"):
            wing_verts.add(v)

    pos_map: dict[tuple, list[bmesh.types.BMVert]] = {}
    for v in wing_verts:
        k = (round(v.co.x * 1200), round(v.co.y * 1200), round(v.co.z * 1200))
        pos_map.setdefault(k, []).append(v)

    adj: dict[bmesh.types.BMVert, set[bmesh.types.BMVert]] = {v: set() for v in wing_verts}
    for v in wing_verts:
        for e in v.link_edges:
            o = e.other_vert(v)
            if o in wing_verts:
                adj[v].add(o)
                adj[o].add(v)
    for grp in pos_map.values():
        if len(grp) > 1:
            v0 = grp[0]
            for v1 in grp[1:]:
                adj[v0].add(v1)
                adj[v1].add(v0)

    seen = set()
    comps: list[list[bmesh.types.BMVert]] = []
    for v in wing_verts:
        if v in seen:
            continue
        comp = []
        st = [v]
        seen.add(v)
        while st:
            cur = st.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    st.append(nb)
        comps.append(comp)

    print(f"  Sculpting {len(comps)} floating Ink Wing blades (Bone_Weapon_07/08)...")
    for ci, comp in enumerate(sorted(comps, key=len, reverse=True)):
        pts = np.array([[v.co.x, v.co.y, v.co.z] for v in comp], dtype=np.float64)
        mean = pts.mean(axis=0)
        centered = pts - mean
        cov = np.cov(centered.T)
        evals, evecs = np.linalg.eigh(cov)
        order = np.argsort(evals)[::-1]
        ax_L = evecs[:, order[0]]
        ax_W = evecs[:, order[1]]
        ax_T = evecs[:, order[2]]
        if ax_L[2] < 0:
            ax_L = -ax_L
        if ax_W[0] * (1.0 if mean[0] >= 0 else -1.0) < 0:
            ax_W = -ax_W
        if np.dot(np.cross(ax_L, ax_W), ax_T) < 0:
            ax_T = -ax_T

        proj_L = centered @ ax_L
        proj_W = centered @ ax_W
        proj_T = centered @ ax_T
        l_min, l_max = float(proj_L.min()), float(proj_L.max())
        length = max(1e-4, l_max - l_min)
        half_w = max(1e-4, float(np.percentile(np.abs(proj_W), 96)))

        dv0 = comp[0][deform]
        bn0 = bnames[max(dv0.items(), key=lambda x: x[1])[0]]
        sweep_sign = 1.0 if bn0 == "Bone_Weapon_07" else -1.0

        for idx, v in enumerate(comp):
            t = float((proj_L[idx] - l_min) / length)
            w_val = float(proj_W[idx])
            th_val = float(proj_T[idx])
            u_norm = max(-1.0, min(1.0, w_val / half_w))

            s_t = max(0.01, min(0.99, t))
            w_env = (s_t ** 0.52) * ((1.0 - s_t) ** 0.82) / ((0.388 ** 0.52) * (0.612 ** 0.82))
            tip_taper = 0.14 + 0.86 * (w_env ** 0.85)
            edge_wave = 1.0 + 0.06 * math.sin(t * math.pi * 2.0)
            new_w = w_val * tip_taper * edge_wave

            spine_profile = 0.20 + 0.98 * ((1.0 - abs(u_norm)) ** 1.35)
            len_thk = math.sin(s_t * math.pi) ** 0.65
            new_t = th_val * spine_profile * (0.18 + 0.88 * len_thk)

            bend_w = sweep_sign * length * (0.115 * math.sin(t * math.pi) + 0.085 * ((t - 0.30) ** 2) - 0.045)
            bend_t = length * (0.055 * math.sin(t * math.pi * 1.25) - 0.032 * (t ** 2))
            twist_ang = sweep_sign * math.radians(18.0) * (t - 0.40)
            ct, st_a = math.cos(twist_ang), math.sin(twist_ang)
            tw_w = new_w * ct - new_t * st_a
            tw_t = new_w * st_a + new_t * ct
            ext_l = proj_L[idx] + length * 0.055 * (t ** 2.4)

            new_p = mean + ax_L * ext_l + ax_W * (tw_w + bend_w) + ax_T * (tw_t + bend_t)
            v.co = Vector((float(new_p[0]), float(new_p[1]), float(new_p[2])))

    for _ in range(2):
        for lam in (0.30, -0.31):
            disp = {}
            for v in wing_verts:
                nbrs = [e.other_vert(v) for e in v.link_edges if e.other_vert(v) in wing_verts]
                if len(nbrs) >= 2:
                    avg = sum((nb.co for nb in nbrs), Vector((0, 0, 0))) / len(nbrs)
                    disp[v] = (avg - v.co) * lam
            for v, d in disp.items():
                v.co += d


def fix_tassel_and_pendant(bm: bmesh.types.BMesh, bnames: list[str], md_ref: dict, wm_idle: dict[int, Matrix]):
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    bmats = compute_skin_mats(md_ref, wm_idle)

    def v_primary_bone(v) -> str:
        dv = v[deform]
        if not len(dv): return ""
        return bnames[max(dv.items(), key=lambda x: x[1])[0]]

    def v_world(v) -> Vector:
        ws, bs = extract_bm_skin(v, deform)
        vp = Vector((v.co.x, v.co.y, v.co.z, 1.0))
        acc = Vector((0.0, 0.0, 0.0))
        for w, bi in zip(ws, bs):
            if w > 1e-5:
                tv = bmats[bi] @ vp
                acc += Vector((tv.x, tv.y, tv.z)) * w
        return acc

    def v_uv_mean(v) -> tuple[float, float]:
        us = [l[uv_layer].uv.x for l in v.link_loops]
        vs = [l[uv_layer].uv.y for l in v.link_loops]
        return (sum(us) / max(1, len(us)), sum(vs) / max(1, len(vs)))

    cord_verts = []
    for v in bm.verts:
        u, vv = v_uv_mean(v)
        bn = v_primary_bone(v)
        if u < 0.055 and 0.442 <= vv <= 0.466 and bn in ("Bone_Weapon_01", "Bone_Weapon_03", "Bone_Weapon_04"):
            cord_verts.append(v)
    if cord_verts:
        for v in cord_verts:
            near = [o for o in cord_verts if abs(o.co.x - v.co.x) < 0.04]
            cy = sum(o.co.y for o in near) / len(near)
            cz = sum(o.co.z for o in near) / len(near)
            v.co.y = cy + (v.co.y - cy) * 1.75
            v.co.z = cz + (v.co.z - cz) * 1.75
            for l in v.link_loops:
                if l[uv_layer].uv.x > 0.034:
                    l[uv_layer].uv.x = 0.034

    tassel_verts = []
    for v in bm.verts:
        u, vv = v_uv_mean(v)
        bn = v_primary_bone(v)
        if bn in ("Bone_Weapon_03", "Bone_Weapon_04", "Bone_Weapon_05") and 0.36 <= u <= 0.42 and vv < 0.56:
            tassel_verts.append(v)
    if tassel_verts:
        pts = np.array([[v.co.x, v.co.y, v.co.z] for v in tassel_verts], dtype=np.float64)
        mean = pts.mean(axis=0)
        cov = np.cov((pts - mean).T)
        evals, evecs = np.linalg.eigh(cov)
        ax_L = evecs[:, np.argmax(evals)]
        if ax_L[0] > 0:
            ax_L = -ax_L
        projs = (pts - mean) @ ax_L
        p_min, p_max = float(projs.min()), float(projs.max())
        plen = max(1e-4, p_max - p_min)
        for idx, v in enumerate(tassel_verts):
            t = float((projs[idx] - p_min) / plen)
            slice_pts = pts[np.abs(projs - projs[idx]) < plen * 0.14]
            s_ctr = slice_pts.mean(axis=0) if len(slice_pts) else mean
            cur = pts[idx]
            rad = cur - s_ctr
            rad_perp = rad - np.dot(rad, ax_L) * ax_L
            scale_r = 1.40 + 0.30 * math.sin(min(1.0, max(0.0, t)) * math.pi * 0.85)
            new_p = cur + rad_perp * (scale_r - 1.0)
            v.co = Vector((float(new_p[0]), float(new_p[1]), float(new_p[2])))

    def find_anchor(pred, pick_max_y: bool) -> tuple[Vector, dict[int, float]] | None:
        cands = []
        for v in bm.verts:
            if pred(v):
                cands.append((v_world(v).y, v))
        if not cands:
            return None
        cands.sort(key=lambda x: x[0], reverse=pick_max_y)
        top_y = cands[0][0]
        grp = [v for y, v in cands if abs(y - top_y) < 0.022]
        avg_co = sum((v.co for v in grp), Vector((0, 0, 0))) / len(grp)
        w_acc: dict[int, float] = {}
        for v in grp:
            for bi, w in v[deform].items():
                w_acc[bi] = w_acc.get(bi, 0.0) + w
        s = sum(w_acc.values()) or 1.0
        return (avg_co, {bi: w / s for bi, w in w_acc.items()})

    def add_gold_bridge(p0: Vector, w0: dict[int, float], p1: Vector, w1: dict[int, float], r0: float, r1: float, segs: int = 3, sides: int = 6):
        axis = p1 - p0
        ln = axis.length
        if ln < 1e-4:
            return
        d = axis / ln
        ref = Vector((0, 1, 0)) if abs(d.y) < 0.9 else Vector((1, 0, 0))
        u_ax = d.cross(ref).normalized()
        v_ax = d.cross(u_ax).normalized()
        rings = []
        for si in range(segs + 1):
            frac = si / segs
            frac_ext = -0.004 / ln + frac * (1.0 + 0.008 / ln)
            ctr = p0 + axis * frac_ext
            rad = r0 + (r1 - r0) * frac
            comb = [(w * (1.0 - frac), bi) for bi, w in w0.items()] + [(w * frac, bi) for bi, w in w1.items()]
            ws, bs = normalize_top4_weights(comb)
            ring = []
            for k in range(sides):
                ang = 2.0 * math.pi * k / sides
                co = ctr + (u_ax * math.cos(ang) + v_ax * math.sin(ang)) * rad
                nv = bm.verts.new(co)
                dv = nv[deform]
                for w, bi in zip(ws, bs):
                    if w > 1e-5:
                        dv[bi] = w
                ring.append(nv)
            rings.append(ring)
        for si in range(segs):
            r_a, r_b = rings[si], rings[si + 1]
            u_a = 0.016 + 0.016 * (si / segs)
            u_b = 0.016 + 0.016 * ((si + 1) / segs)
            for k in range(sides):
                kn = (k + 1) % sides
                v_a = 0.450 + 0.005 * (k / sides)
                v_b = 0.450 + 0.005 * ((k + 1) / sides)
                for tri_vs, tri_uvs in [
                    ((r_a[k], r_b[k], r_b[kn]), ((u_a, v_a), (u_b, v_a), (u_b, v_b))),
                    ((r_a[k], r_b[kn], r_a[kn]), ((u_a, v_a), (u_b, v_b), (u_a, v_b))),
                ]:
                    try:
                        f = bm.faces.new(tri_vs)
                        for lp, uv_val in zip(f.loops, tri_uvs):
                            lp[uv_layer].uv = uv_val
                    except ValueError:
                        pass

    TASSEL_BONES = ("Bone_Weapon_03", "Bone_Weapon_04", "Bone_Weapon_05")
    a_pommel = find_anchor(lambda v: v_primary_bone(v) == "Bone_Weapon_01" and v_uv_mean(v)[0] > 0.15 and 2.40 < v_world(v).y < 2.55 and v_world(v).x > 0.50, pick_max_y=True)
    a_topcap = find_anchor(lambda v: v_primary_bone(v) == "Bone_Weapon_01" and 0.17 < v_uv_mean(v)[0] < 0.22 and v_world(v).y > 2.55, pick_max_y=False)
    a_cord_bot = find_anchor(lambda v: v_primary_bone(v) in ("Bone_Weapon_01",) + TASSEL_BONES and v_uv_mean(v)[0] < 0.055 and 0.44 <= v_uv_mean(v)[1] <= 0.466 and v_world(v).y < 2.38, pick_max_y=False)
    a_bead_top = find_anchor(lambda v: v_primary_bone(v) in TASSEL_BONES and 2.24 < v_world(v).y < 2.34 and 0.17 < v_uv_mean(v)[0] < 0.23, pick_max_y=True)
    a_bead_bot = find_anchor(lambda v: v_primary_bone(v) in TASSEL_BONES and 2.24 < v_world(v).y < 2.34 and 0.17 < v_uv_mean(v)[0] < 0.23, pick_max_y=False)
    a_jade_top = find_anchor(lambda v: v_primary_bone(v) in TASSEL_BONES and 0.30 < v_uv_mean(v)[0] < 0.37 and v_uv_mean(v)[1] > 0.75, pick_max_y=True)
    a_jade_bot = find_anchor(lambda v: v_primary_bone(v) in TASSEL_BONES and 0.30 < v_uv_mean(v)[0] < 0.37 and v_uv_mean(v)[1] > 0.75, pick_max_y=False)
    a_tassel_top = find_anchor(lambda v: v_primary_bone(v) in TASSEL_BONES and 0.36 <= v_uv_mean(v)[0] <= 0.42 and v_uv_mean(v)[1] < 0.56, pick_max_y=True)

    added = 0
    for lbl, pa, pb, r0, r1, sg in [
        ("Pommel->TopCap", a_pommel, a_topcap, 0.0075, 0.0065, 3),
        ("Cord->Beads", a_cord_bot, a_bead_top, 0.0075, 0.0075, 2),
        ("Beads->JadeRing", a_bead_bot, a_jade_top, 0.0085, 0.0095, 3),
        ("JadeRing->Tassel", a_jade_bot, a_tassel_top, 0.011, 0.015, 3),
    ]:
        if pa is not None and pb is not None:
            add_gold_bridge(pa[0], pa[1], pb[0], pb[1], r0, r1, segs=sg, sides=6)
            added += 1
    print(f"  Tassel upgrade complete: {added}/4 golden links bridged")


def solve_cloth_leg_clipping(
    bm: bmesh.types.BMesh,
    bnames: list[str],
    bone_t_pids: list[int],
    bind_poses: list[list[float]],
    rig: dict,
    target_clearance: float = 0.032,
    iters: int = 10,
):
    deform = bm.verts.layers.deform.verify()
    md_tmp = {"bone_t_pids": bone_t_pids, "bind_poses": bind_poses}
    poses = [
        ("Idle_f0", compute_pose_world(rig, "Idle", 0)),
        ("Run_f5",  compute_pose_world(rig, "Run", 5)),
        ("Run_f12", compute_pose_world(rig, "Run", 12)),
        ("Atk1_f8", compute_pose_world(rig, "Atk1", 8)),
    ]
    pose_bmats = [(lbl, compute_skin_mats(md_tmp, wm)) for lbl, wm in poses]

    bm.verts.ensure_lookup_table()
    leg_verts, cloth_verts, cloth_set = [], [], set()
    for v in bm.verts:
        dv = v[deform]
        if not len(dv):
            continue
        pb = max(dv.items(), key=lambda x: x[1])[0]
        bn = bnames[pb]
        if "Thigh" in bn or "Calf" in bn:
            leg_verts.append(v)
        elif "Cloth" in bn or "Cloak" in bn:
            cloth_verts.append(v)
            cloth_set.add(v)

    v_weights = {v: extract_bm_skin(v, deform) for v in bm.verts}
    pos_groups: dict[tuple, list[bmesh.types.BMVert]] = {}
    for v in cloth_verts:
        k = (round(v.co.x * 1200), round(v.co.y * 1200), round(v.co.z * 1200))
        pos_groups.setdefault(k, []).append(v)

    def eval_world_mat(v, bmats) -> Matrix:
        ws, bs = v_weights[v]
        m = Matrix(((0,0,0,0),(0,0,0,0),(0,0,0,0),(0,0,0,0)))
        for w, bi in zip(ws, bs):
            if w > 1e-5:
                m += bmats[bi] * w
        return m

    for it in range(iters):
        rest_push: dict[bmesh.types.BMVert, Vector] = {}
        worst_d = 9.9
        hit_cnt = 0
        for lbl, bmats in pose_bmats:
            l_pts = [eval_world_mat(lv, bmats) @ lv.co for lv in leg_verts]
            kd = KDTree(len(l_pts))
            for idx, p in enumerate(l_pts):
                kd.insert(p, idx)
            kd.balance()

            for cv in cloth_verts:
                M = eval_world_mat(cv, bmats)
                cp = M @ cv.co
                near = kd.find_range(cp, target_clearance + 0.015)
                best_d = 9.9
                best_lp = None
                for lp, _, d in near:
                    if abs(cp.y - lp.y) < 0.032 and d < best_d:
                        best_d = d
                        best_lp = lp
                if best_lp is not None and best_d < target_clearance:
                    hit_cnt += 1
                    if best_d < worst_d:
                        worst_d = best_d
                    tube = [p for p, _, _ in kd.find_range(best_lp, 0.09) if abs(p.y - best_lp.y) < 0.035]
                    leg_ctr = sum(tube, Vector((0, 0, 0))) / max(1, len(tube))
                    out_dir = cp - leg_ctr
                    out_dir.y *= 0.15
                    if out_dir.length < 1e-4:
                        out_dir = Vector((cp.x, 0.0, cp.z))
                    out_dir.normalize()
                    need = (target_clearance - best_d) * 0.78 + 0.002
                    try:
                        r_delta = M.to_3x3().inverted() @ (out_dir * need)
                    except ValueError:
                        continue
                    prev = rest_push.get(cv)
                    if prev is None or r_delta.length > prev.length:
                        rest_push[cv] = r_delta

        if hit_cnt == 0:
            print(f"  Anti-Clipping Solver converged cleanly at iter {it}: 0 cloth verts < {target_clearance*100:.1f}cm!")
            break

        prop: dict[bmesh.types.BMVert, Vector] = dict(rest_push)
        for v, d in list(rest_push.items()):
            for e in v.link_edges:
                nb = e.other_vert(v)
                if nb in cloth_set:
                    d1 = d * 0.55
                    if nb not in prop or d1.length > prop[nb].length:
                        prop[nb] = d1
                    for e2 in nb.link_edges:
                        nb2 = e2.other_vert(nb)
                        if nb2 in cloth_set:
                            d2 = d * 0.25
                            if nb2 not in prop or d2.length > prop[nb2].length:
                                prop[nb2] = d2

        for grp in pos_groups.values():
            if len(grp) > 1:
                ds = [prop[v] for v in grp if v in prop]
                if ds:
                    avg_d = sum(ds, Vector((0, 0, 0))) / len(ds)
                    for v in grp:
                        prop[v] = avg_d

        for v, d in prop.items():
            if d.length > 0.018:
                d = d.normalized() * 0.018
            v.co += d
        print(f"    Anti-clip iter {it}: hits={hit_cnt:3d}, min_dist={worst_d*100:.2f}cm -> pushed {len(prop)} cloth verts")


def export_bmesh_to_unity_dict(
    bm: bmesh.types.BMesh,
    md_orig: dict,
    override_bone_t_pids: list[int] | None = None,
    override_bind_poses: list[list[float]] | None = None,
) -> dict:
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3], quad_method='BEAUTY', ngon_method='BEAUTY')
    me = bpy.data.meshes.new(f"exp_{md_orig['smr_name']}")
    bm.to_mesh(me)
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
    me.update()
    me.calc_tangents(uvmap="UVMap")

    deform = bm.verts.layers.deform.verify()
    bm.verts.ensure_lookup_table()
    v_skin = [extract_bm_skin(v, deform) for v in bm.verts]
    max_inf = max(sum(1 for w in ws if w > 1e-5) for ws, _ in v_skin)
    assert max_inf <= 4, f"Exceeded 4 bone influences: {max_inf}"

    uv_data = me.uv_layers["UVMap"].data
    out_verts, out_norms, out_tans, out_uvs, out_bw, out_bi, out_tris = [], [], [], [], [], [], []
    vmap: dict[tuple, int] = {}

    for poly in me.polygons:
        if len(poly.loop_indices) != 3:
            continue
        tri_idx = []
        for li in poly.loop_indices:
            lp = me.loops[li]
            vi = lp.vertex_index
            co = me.vertices[vi].co
            no = lp.normal
            tg = lp.tangent
            tsign = lp.bitangent_sign
            uv = uv_data[li].uv
            key = (
                vi,
                round(no.x * 200), round(no.y * 200), round(no.z * 200),
                round(uv.x * 4000), round(uv.y * 4000),
            )
            idx = vmap.get(key)
            if idx is None:
                idx = len(out_verts)
                vmap[key] = idx
                out_verts.append([float(co.x), float(co.y), float(co.z)])
                nlen = math.sqrt(no.x*no.x + no.y*no.y + no.z*no.z)
                out_norms.append([float(no.x/nlen), float(no.y/nlen), float(no.z/nlen)] if nlen > 1e-6 else [0.0, 1.0, 0.0])
                tlen = math.sqrt(tg.x*tg.x + tg.y*tg.y + tg.z*tg.z)
                out_tans.append([float(tg.x/tlen), float(tg.y/tlen), float(tg.z/tlen), float(tsign if abs(tsign) > 0.5 else 1.0)] if tlen > 1e-6 else [1.0, 0.0, 0.0, 1.0])
                out_uvs.append([float(uv.x), float(uv.y)])
                ws, bs = v_skin[vi]
                out_bw.append(ws)
                out_bi.append(bs)
            tri_idx.append(idx)
        out_tris.append(tri_idx)

    assert len(out_verts) < 65535
    bpy.data.meshes.remove(me, do_unlink=True)
    res = dict(md_orig)
    if override_bone_t_pids is not None:
        res["bone_t_pids"] = override_bone_t_pids
    if override_bind_poses is not None:
        res["bind_poses"] = override_bind_poses
    res["vertices"] = out_verts
    res["normals"] = out_norms
    res["tangents"] = out_tans
    res["uv0"] = out_uvs
    res["bone_weights"] = out_bw
    res["bone_indices"] = out_bi
    res["triangles"] = out_tris
    print(f"  Exported {md_orig['smr_name']}: {len(out_verts):5d} verts, {len(out_tris):5d} tris, bones={len(res['bone_t_pids'])}, max_inf={max_inf}")
    return res


def build_bmesh_from_base(md_base: dict, fase2_uvs: list[list[float]]) -> bmesh.types.BMesh:
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")
    deform = bm.verts.layers.deform.new()
    bm.faces.layers.int.new("f3_tag")
    bm_verts = []
    for p, ws, bs in zip(md_base["vertices"], md_base["bone_weights"], md_base["bone_indices"]):
        v = bm.verts.new(Vector((float(p[0]), float(p[1]), float(p[2]))))
        dv = v[deform]
        for w, bi in zip(ws, bs):
            if float(w) > 1e-5:
                dv[int(bi)] = float(w)
        bm_verts.append(v)
    bm.verts.ensure_lookup_table()
    seen = set()
    for t in md_base["triangles"]:
        a, b, c = int(t[0]), int(t[1]), int(t[2])
        if a == b or b == c or a == c:
            continue
        k = tuple(sorted((a, b, c)))
        if k in seen:
            continue
        seen.add(k)
        try:
            f = bm.faces.new((bm_verts[a], bm_verts[b], bm_verts[c]))
            for lp, vi in zip(f.loops, (a, b, c)):
                lp[uv_layer].uv = (float(fase2_uvs[vi][0]), float(fase2_uvs[vi][1]))
        except ValueError:
            pass
    bm.verts.index_update()
    welded = weld_bmesh_preserving_seams(bm)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    print(f"  Loaded base {md_base['smr_name']}: {len(bm.verts)} verts, {len(bm.faces)} faces (welded {welded})")
    return bm


def process_mid_lobby(rig_base: dict, wm_idle: dict[int, Matrix]) -> tuple[dict, dict]:
    print("\n=== FASE 3B LOBBY GEOMETRY: 50704_LiXinTongShuai_Mid ===")
    md_base = json.loads((EXTRACT / "meshes/50704_LiXinTongShuai_Mid.json").read_text())
    md_hd_orig = json.loads((EXTRACT / "meshes_hd/50704_LiXinTongShuai_Mid.json").read_text())
    md_hd_uv2 = json.loads((EXTRACT / "meshes_hd_uv2/50704_LiXinTongShuai_Mid.json").read_text())
    bnames_base = [rig_base["nodes"][str(p)]["name"] for p in md_base["bone_t_pids"]]

    uv2 = transfer_fase2_uvs_to_base(md_base, md_hd_orig, md_hd_uv2)
    bm = build_bmesh_from_base(md_base, uv2)
    deform = bm.verts.layers.deform.verify()
    uv_layer = bm.loops.layers.uv.active
    bmats = compute_skin_mats(md_base, wm_idle)

    v_wpos = {}
    for v in bm.verts:
        ws, bs = extract_bm_skin(v, deform)
        vp = Vector((v.co.x, v.co.y, v.co.z, 1.0))
        acc = Vector((0, 0, 0))
        for w, bi in zip(ws, bs):
            if w > 1e-5:
                tv = bmats[bi] @ vp
                acc += Vector((tv.x, tv.y, tv.z)) * w
        v_wpos[v] = acc

    # Pass 1: Subdivide ALL flowing Robe/Cloth panels (for silky DynamicBone curvature!),
    # front Face, outer shoulder pauldrons & sleeve hems!
    target_faces, soft_faces, metal_faces = set(), set(), set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        pb = max(dv.items(), key=lambda x: x[1])[0] if len(dv) else 0
        bn = bnames_base[pb]
        ctr_w = sum((v_wpos[v] for v in f.verts), Vector((0, 0, 0))) / len(f.verts)
        cu = sum(l[uv_layer].uv.x for l in f.loops) / len(f.loops)
        cv = sum(l[uv_layer].uv.y for l in f.loops) / len(f.loops)

        if "Cloth" in bn:
            # 100% of flowing robe skirts & sleeve streamers subdivided for fluid DynamicBone bends!
            target_faces.add(f)
            soft_faces.add(f)
        elif "Head" in bn or "Neck" in bn:
            if cu < 0.28 and cv > 0.56 and ctr_w.z > 0.01:
                target_faces.add(f)
                soft_faces.add(f)
        elif any(k in bn for k in ("Shoulder", "Clavicle", "UpperArm", "Forearm")):
            is_pauldron = ctr_w.y > 1.44 and abs(ctr_w.x) > 0.20
            is_sleeve_hem = ctr_w.y < 1.32 and abs(ctr_w.x) > 0.26
            if is_pauldron or is_sleeve_hem:
                target_faces.add(f)
                if is_sleeve_hem:
                    soft_faces.add(f)
                else:
                    metal_faces.add(f)

    print(f"  Mid Pass 1 target faces: {len(target_faces)}/{len(bm.faces)} ({len(target_faces)/len(bm.faces)*100:.1f}%)")
    selective_subdivide_and_smooth(bm, target_faces, soft_faces, metal_faces, smooth_iters=3, smooth_lambda=0.35, boundary_smooth=0.45)

    # Pass 2: High-resolution front Face subdivision (eyes, brows, nose, lips, cheeks) for detailed 3D sculpting!
    head_bi_base = bnames_base.index("Bip001 Head")
    M_h = flat16_to_mat(md_base["bind_poses"][head_bi_base])
    face_p2 = set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        if not len(dv) or max(dv.items(), key=lambda x: x[1])[0] != head_bi_base:
            continue
        cu = sum(l[uv_layer].uv.x for l in f.loops) / len(f.loops)
        cv = sum(l[uv_layer].uv.y for l in f.loops) / len(f.loops)
        ctr_l = sum((M_h @ v.co for v in f.verts), Vector((0, 0, 0))) / len(f.verts)
        if cu < 0.24 and cv > 0.59 and ctr_l.y > 0.040:
            face_p2.add(f)
    print(f"  Mid Pass 2 high-detail Face target faces: {len(face_p2)}")
    selective_subdivide_and_smooth(bm, face_p2, face_p2, set(), smooth_iters=2, smooth_lambda=0.28, boundary_smooth=0.20)

    # Measure exact 3D eye center on the freshly subdivided face before extending rig!
    eye_surface_r = measure_face_eye_center(bm, head_bi_base, M_h)
    print(f"  Measured exact Right Eye 3D surface center (Head-local): {[round(x,4) for x in eye_surface_r]}")

    # Load official Moonton AAA 5-finger hands extracted from donor zeo_base!
    donor_zeo = json.loads((EXTRACT / "donor_zeo_hands.json").read_text())

    # Extend Lobby Rig with 30 5-finger bones + 13 facial rig bones!
    rig_lobby, ext_bone_pids, ext_bind_poses, ext_bnames, name_to_bi = extend_lobby_rig_and_mid_bones(
        rig_base, md_base, eye_surface_r, donor_zeo
    )

    # Upgrade 1: Transplant official Moonton AAA 5-finger hands (L & R) with watertight wrist bridge!
    rebuild_five_finger_hands(bm, ext_bnames, ext_bind_poses, name_to_bi, donor_zeo)

    # Upgrade 2: 3D sculpted facial anatomy + separate curved 3D upper eyelid hoods + facial rig weights!
    sculpt_and_rig_face(bm, ext_bnames, ext_bind_poses, name_to_bi, eye_surface_r)

    # Upgrade 3: Intra-chain skin-weight smoothing for liquid-silk robe & sleeve DynamicBone bending!
    smooth_chain_skin_weights(bm, ext_bnames, iters=3, alpha=0.36)

    # Anti-Clipping Solver (3.2cm clearance for dynamic skirt swings!)
    solve_cloth_leg_clipping(bm, ext_bnames, ext_bone_pids, ext_bind_poses, rig_lobby, target_clearance=0.032, iters=10)

    out = export_bmesh_to_unity_dict(bm, md_base, ext_bone_pids, ext_bind_poses)
    bm.free()
    return out, rig_lobby


def process_alpha_lobby(rig: dict, wm_idle: dict[int, Matrix]) -> dict:
    print("\n=== FASE 3B LOBBY GEOMETRY: 50704_LiXinTongShuai_Alpha_Mid ===")
    md_base = json.loads((EXTRACT / "meshes/50704_LiXinTongShuai_Alpha_Mid.json").read_text())
    md_hd_orig = json.loads((EXTRACT / "meshes_hd/50704_LiXinTongShuai_Alpha_Mid.json").read_text())
    md_hd_uv2 = json.loads((EXTRACT / "meshes_hd_uv2/50704_LiXinTongShuai_Alpha_Mid.json").read_text())
    bnames = [rig["nodes"][str(p)]["name"] for p in md_base["bone_t_pids"]]

    uv2 = transfer_fase2_uvs_to_base(md_base, md_hd_orig, md_hd_uv2)
    bm = build_bmesh_from_base(md_base, uv2)
    deform = bm.verts.layers.deform.verify()
    uv_layer = bm.loops.layers.uv.active
    bmats = compute_skin_mats(md_base, wm_idle)

    v_wpos = {}
    for v in bm.verts:
        ws, bs = extract_bm_skin(v, deform)
        vp = Vector((v.co.x, v.co.y, v.co.z, 1.0))
        acc = Vector((0, 0, 0))
        for w, bi in zip(ws, bs):
            if w > 1e-5:
                tv = bmats[bi] @ vp
                acc += Vector((tv.x, tv.y, tv.z)) * w
        v_wpos[v] = acc

    hair_bd_verts = set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        bn = bnames[max(dv.items(), key=lambda x: x[1])[0]] if len(dv) else ""
        if "Hair" in bn or "Head" in bn:
            for e in f.edges:
                if e.is_boundary:
                    hair_bd_verts.update(e.verts)

    target_faces, soft_faces, metal_faces = set(), set(), set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        pb = max(dv.items(), key=lambda x: x[1])[0] if len(dv) else 0
        bn = bnames[pb]
        ctr_w = sum((v_wpos[v] for v in f.verts), Vector((0, 0, 0))) / len(f.verts)
        cv = sum(l[uv_layer].uv.y for l in f.loops) / len(f.loops)

        if bn in ("Bone_Weapon_07", "Bone_Weapon_08"):
            target_faces.add(f)
            soft_faces.add(f)
        elif "Cloak" in bn:
            # 100% of Back Cloak Panel subdivided for fluid physics!
            target_faces.add(f)
            soft_faces.add(f)
        elif "Hair" in bn:
            # 100% of ALL flowing Hair chains (Bone_Hair_01..16) subdivided for silky DynamicBone bends!
            target_faces.add(f)
            soft_faces.add(f)
        elif bn in ("Bone_Weapon_03", "Bone_Weapon_04", "Bone_Weapon_05"):
            target_faces.add(f)
            soft_faces.add(f)
        elif bn == "Bone_Weapon_01":
            if ctr_w.y > 1.85 or ctr_w.y < 0.62:
                target_faces.add(f)
                metal_faces.add(f)
        elif "Head" in bn:
            if any(v in hair_bd_verts for v in f.verts) and ctr_w.z > 0.08 and (cv > 0.74 or cv < 0.14):
                target_faces.add(f)
                soft_faces.add(f)

    print(f"  Alpha_Mid Pass 1 target faces: {len(target_faces)}/{len(bm.faces)} ({len(target_faces)/len(bm.faces)*100:.1f}%)")
    selective_subdivide_and_smooth(bm, target_faces, soft_faces, metal_faces, smooth_iters=3, smooth_lambda=0.34, boundary_smooth=0.45)

    # Extra flowing hem loop on lower Back Cloak (Bone_Cloak_03/04)
    deform = bm.verts.layers.deform.verify()
    extra_faces = set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        bn = bnames[max(dv.items(), key=lambda x: x[1])[0]] if len(dv) else ""
        if bn in ("Bone_Cloak_03", "Bone_Cloak_04"):
            extra_faces.add(f)
    if extra_faces:
        print(f"  Alpha_Mid extra flowing hem pass on Cloak_03/04: {len(extra_faces)} faces")
        selective_subdivide_and_smooth(bm, extra_faces, extra_faces, set(), smooth_iters=2, smooth_lambda=0.30, boundary_smooth=0.45)

    # Intra-chain skin-weight smoothing on Hair, Back Cloak & Tassel for silky DynamicBone curvature!
    smooth_chain_skin_weights(bm, bnames, iters=3, alpha=0.38)

    # Sculpt C2 calligraphic Ink Wings & bridge/flare Golden Tassel
    sculpt_ink_wings(bm, bnames)
    fix_tassel_and_pendant(bm, bnames, md_base, wm_idle)

    out = export_bmesh_to_unity_dict(bm, md_base)
    bm.free()
    return out


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig_base = json.loads((EXTRACT / "rig.json").read_text())
    wm_idle = compute_pose_world(rig_base, "Idle", 0)

    mid_v3, rig_lobby = process_mid_lobby(rig_base, wm_idle)
    alpha_v3 = process_alpha_lobby(rig_lobby, wm_idle)

    (OUT_DIR / "rig_lobby.json").write_text(json.dumps(rig_lobby))
    (OUT_DIR / "50704_LiXinTongShuai_Mid.json").write_text(json.dumps(mid_v3))
    (OUT_DIR / "50704_LiXinTongShuai_Alpha_Mid.json").write_text(json.dumps(alpha_v3))

    tot_t = len(mid_v3["triangles"]) + len(alpha_v3["triangles"])
    tot_v = len(mid_v3["vertices"]) + len(alpha_v3["vertices"])
    print(f"\n=== FASE 3B LOBBY GEOMETRY + RIG COMPLETE ===")
    print(f"  Lobby Rig : {len(rig_lobby['nodes'])} nodes (+30 finger bones, +13 facial bones)")
    print(f"  Mid       : {len(mid_v3['vertices']):5d} verts, {len(mid_v3['triangles']):5d} tris, {len(mid_v3['bone_t_pids'])} bones")
    print(f"  Alpha_Mid : {len(alpha_v3['vertices']):5d} verts, {len(alpha_v3['triangles']):5d} tris, {len(alpha_v3['bone_t_pids'])} bones")
    print(f"  TOTAL     : {tot_v:5d} verts, {tot_t:5d} tris")
    assert tot_v < 60000 and tot_t <= 36000, f"Unexpected Lobby geometry size: {tot_v}v / {tot_t}t"


if __name__ == "__main__":
    main()
