"""Form A (PuTong — Bertopi) AAA Lobby Hero Viewer Geometry, 5-Finger Hands,
3D Sculpted Face & Facial Rig, and Fluid Hair/Cloak/Robe/Hat Topology.

Builds upgraded Form A Lobby meshes + extended Lobby skeleton in:
  work/edras_extract/putong/meshes_lobby_v3/
    - rig_lobby.json (+30 articulated zeo_base 5-finger bones + 13 facial rig bones)
    - 50704_LiXinPuTong_Mid.json
    - 50704_LiXinPuTong_Weapon_Mid.json
"""
from __future__ import annotations

import copy
import json
import math
import zlib
from pathlib import Path

import bpy
import bmesh
from mathutils import Matrix, Vector
from mathutils.kdtree import KDTree

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT = BASE / "work/edras_extract/putong"
DONOR_HANDS = BASE / "work/edras_extract/tongshuai/donor_zeo_hands.json"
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
    return [wm[btp] @ flat16_to_mat(bp) for btp, bp in zip(md["bone_t_pids"], md["bind_poses"])]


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


def weld_bmesh_preserving_seams(bm: bmesh.types.BMesh) -> int:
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
    smooth_lambda: float = 0.35,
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
    bmesh.ops.subdivide_edges(bm, edges=sub_edges, cuts=1, smooth=0.0, use_grid_fill=True, use_single_edge=False)
    bmesh.ops.triangulate(bm, faces=[f for f in bm.faces if len(f.verts) > 3], quad_method='BEAUTY', ngon_method='BEAUTY')

    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()

    smooth_verts, vert_mode, vert_bd_nbrs = [], {}, {}
    for v in bm.verts:
        lfs = list(v.link_faces)
        if not lfs or not all((f[tag_l] & 1) for f in lfs):
            continue
        is_soft = any((f[tag_l] & 2) for f in lfs)
        is_metal = any((f[tag_l] & 4) for f in lfs) and not is_soft
        bd_edges = [e for e in v.link_edges if e.is_boundary]
        if bd_edges:
            if is_soft and len(bd_edges) == 2:
                n0, n1 = bd_edges[0].other_vert(v), bd_edges[1].other_vert(v)
                if (n0.co - v.co).normalized().dot((n1.co - v.co).normalized()) < 0.55:
                    smooth_verts.append(v)
                    vert_mode[v] = "soft_bd"
                    vert_bd_nbrs[v] = [n0, n1]
            continue
        if is_metal:
            if any(len(e.link_faces) == 2 and e.calc_face_angle(0.0) > math.radians(46.0) for e in v.link_edges):
                continue
        smooth_verts.append(v)
        vert_mode[v] = "interior"

    pos_groups: dict[tuple, list] = {}
    for v in bm.verts:
        k = (round(v.co.x * 1500), round(v.co.y * 1500), round(v.co.z * 1500))
        pos_groups.setdefault(k, []).append(v)

    mu = -smooth_lambda * 1.03
    for _ in range(smooth_iters):
        for step_w in (smooth_lambda, mu):
            disp: dict = {}
            for v in smooth_verts:
                if vert_mode[v] == "soft_bd":
                    if step_w > 0:
                        n0, n1 = vert_bd_nbrs[v]
                        disp[v] = ((n0.co + n1.co) * 0.5 - v.co) * (boundary_smooth * 0.55)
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


HAND_SCALE = 1.24
HAND_OFFSET_LOC = Vector((-0.004, 0.003, 0.0))
EYE_YAW_DEG = 33.0
R_EYE_DIST = 0.0155

ZEO_FINGER_MAP = [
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
):
    rig = copy.deepcopy(rig_base)
    nodes = rig["nodes"]
    bone_t_pids = list(md_mid_base["bone_t_pids"])
    bind_poses = [list(bp) for bp in md_mid_base["bind_poses"]]
    bnames = [nodes[str(p)]["name"] for p in bone_t_pids]
    name_to_bi = {bn: i for i, bn in enumerate(bnames)}
    name_to_pid = {d["name"]: int(k) for k, d in nodes.items()}

    z_bnames = donor_zeo["bnames"]
    z_m_bp = {bn: flat16_to_mat(bp) for bn, bp in zip(z_bnames, donor_zeo["bind_poses"])}
    next_pid = [9200001]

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

    # 1. Add 30 official Moonton 5-finger bones (15 L + 15 R)
    for side in ("L", "R"):
        for z_suf, our_suf, zp_suf, op_suf in ZEO_FINGER_MAP:
            z_child = f"Bip001 {side} {z_suf}"
            z_parent = f"Bip001 {side} {zp_suf}"
            L_z = z_m_bp[z_parent] @ z_m_bp[z_child].inverted()
            t_loc = L_z.translation * HAND_SCALE
            if zp_suf == "Hand":
                t_loc = t_loc + HAND_OFFSET_LOC
            q_z = L_z.to_quaternion()
            q_u = [float(q_z.x), float(q_z.y), float(q_z.z), float(q_z.w)]
            our_parent = f"Bip001 {side} Hand" if op_suf == "Hand" else f"Bone_{side}_{op_suf}"
            add_bone(f"Bone_{side}_{our_suf}", our_parent, [t_loc.x, t_loc.y, t_loc.z], q_u)

    # 2. Add 13 Facial Animation Bones aligned to PuTong's exact 33-deg eye yaw!
    ex, ey, ez = float(eye_surface_r.x), float(eye_surface_r.y), abs(float(eye_surface_r.z))
    yaw_r = math.radians(EYE_YAW_DEG)
    ctr_r = [ex, ey - R_EYE_DIST * math.cos(yaw_r), +ez - R_EYE_DIST * math.sin(yaw_r)]
    ctr_l = [ex, ey - R_EYE_DIST * math.cos(yaw_r), -ez + R_EYE_DIST * math.sin(yaw_r)]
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
    add_bone("Bone_Lip_R",        "Bip001 Head", [-0.030, 0.088, +0.023])
    add_bone("Bone_Lip_L",        "Bip001 Head", [-0.030, 0.088, -0.023])
    add_bone("Bone_Jaw",          "Bip001 Head", [-0.066, 0.024,  0.000])

    print(f"  Extended PuTong Lobby Rig: {len(rig_base['nodes'])} -> {len(nodes)} nodes (+{len(nodes)-len(rig_base['nodes'])}); Mid bones: {len(md_mid_base['bone_t_pids'])} -> {len(bone_t_pids)}")
    return rig, bone_t_pids, bind_poses, bnames, name_to_bi


def rebuild_five_finger_hands(
    bm: bmesh.types.BMesh,
    bnames: list[str],
    bind_poses: list[list[float]],
    name_to_bi: dict[str, int],
    donor_zeo: dict,
):
    """Transplant official Moonton AAA 5-finger hands onto PuTong L & R arms:
      - L Hand: clean bare porcelain skin mapped strictly inside U=[0.700..0.778], V=[0.468..0.548]
      - R Hand: continuous single-island fingerless obsidian glove -> exposed porcelain fingers
                strictly inside U=[0.818..0.922], V=[0.362..0.525] (preserving R dorsal steel wrist guard!)
    """
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    z_bnames = donor_zeo["bnames"]
    z_bps = donor_zeo["bind_poses"]

    def v_uv_mean(v):
        if not v.link_loops:
            return (0.0, 0.0)
        return (
            sum(l[uv_layer].uv.x for l in v.link_loops) / len(v.link_loops),
            sum(l[uv_layer].uv.y for l in v.link_loops) / len(v.link_loops),
        )

    def v_primary_bn(v) -> str:
        dv = v[deform]
        return bnames[max(dv.items(), key=lambda x: x[1])[0]] if len(dv) else ""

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
            u, _ = v_uv_mean(v)
            if bn in old_finger_bns:
                old_hand_vs.add(v)
            elif bn == hand_bn:
                # Preserve L white sleeve cuff (u < 0.65) and R sculpted steel wrist guard (u < 0.35)!
                if side == "L" and u < 0.65:
                    continue
                if side == "R" and u < 0.35:
                    continue
                old_hand_vs.add(v)

        wrist_ring_vs = set()
        del_faces = set()
        for f in bm.faces:
            ins = [v for v in f.verts if v in old_hand_vs]
            outs = [v for v in f.verts if v not in old_hand_vs]
            if ins:
                del_faces.add(f)
                for ov in outs:
                    if v_primary_bn(ov) in (forearm_bn, hand_bn):
                        p_ov = M_bp @ ov.co
                        if p_ov.x > -0.045:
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

        # Continuous single-island UV projection on PuTong's Mid diffuse!
        # L Hand (bare porcelain skin): U=[0.700..0.778], V=[0.468..0.548]
        # R Hand (obsidian fingerless glove -> bare porcelain fingers): U=[0.818..0.922], V=[0.362..0.515]
        #   - Wrist/palm glove: V=0.515 down to 0.422
        #   - Glove knuckle border: V=0.422 down to 0.405
        #   - Exposed fingers & thumb tip: V=0.405 down to 0.362
        def hand_uv(p_loc: Vector) -> tuple[float, float]:
            if side == "L":
                u = 0.738 + max(-0.032, min(0.032, p_loc.z * 0.35))
                t_len = max(0.0, min(1.0, (-p_loc.x) / 0.22))
                vv = 0.544 - 0.072 * t_len
                return (float(u), float(vv))
            else:
                u = 0.870 + max(-0.040, min(0.040, p_loc.z * 0.40))
                eff_x = min(p_loc.x, -(0.068 + max(0.0, s * p_loc.z - 0.042) * 1.45)) if s * p_loc.z > 0.048 else p_loc.x
                if eff_x >= -0.105:
                    t_g = max(0.0, min(1.0, (-eff_x) / 0.105))
                    vv = 0.515 - 0.092 * t_g
                elif eff_x >= -0.118:
                    t_c = (-eff_x - 0.105) / 0.013
                    vv = 0.423 - 0.018 * t_c
                else:
                    t_f = max(0.0, min(1.0, (-eff_x - 0.118) / 0.107))
                    vv = 0.405 - 0.042 * t_f
                    u = 0.855 + max(-0.025, min(0.025, p_loc.z * 0.28))
                return (float(u), float(vv))

        z_hbi = z_bnames.index(hand_bn)
        M_z_bp = flat16_to_mat(z_bps[z_hbi])
        hd = donor_zeo[side]

        donor_bm_verts, donor_locs, donor_uvs = [], [], []
        pos_dedup: dict[tuple, int] = {}
        orig_to_dedup = []

        for zv, zws, zbs in zip(hd["vertices"], hd["bone_weights"], hd["bone_indices"]):
            p_loc = (M_z_bp @ Vector(zv)) * HAND_SCALE + HAND_OFFSET_LOC
            if p_loc.x > 0.004:
                p_loc.x = 0.004 + (p_loc.x - 0.004) * 0.20
            pk = (round(p_loc.x * 4000), round(p_loc.y * 4000), round(p_loc.z * 4000))
            di = pos_dedup.get(pk)
            if di is None:
                di = len(donor_bm_verts)
                pos_dedup[pk] = di
                pairs = [(float(w), z_to_e_bi.get(zbi, hand_bi)) for w, zbi in zip(zws, zbs) if w > 1e-5]
                ws, bs = normalize_top4_weights(pairs)
                nv = bm.verts.new(to_rest(p_loc))
                dv = nv[deform]
                for w, bi in zip(ws, bs):
                    if w > 1e-5:
                        dv[bi] = w
                donor_bm_verts.append(nv)
                donor_locs.append(p_loc)
                donor_uvs.append(hand_uv(p_loc))
            orig_to_dedup.append(di)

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

        # Watertight wrist bridge strictly with clean hand UVs
        d_bd_idx = [
            di for di, v in enumerate(donor_bm_verts)
            if any(e.is_boundary for e in v.link_edges) and donor_locs[di].x > -0.045
        ]
        if d_bd_idx and w_uniq:
            d_ctr = sum((donor_locs[di] for di in d_bd_idx), Vector((0, 0, 0))) / len(d_bd_idx)
            d_bd_idx.sort(key=lambda di: math.atan2(donor_locs[di].y - d_ctr.y, donor_locs[di].z - d_ctr.z))
            w_angs = [math.atan2(p.y - w_ctr.y, p.z - w_ctr.z) for _, p in w_uniq]
            d_to_w = [
                min(range(len(w_uniq)), key=lambda wi: abs(math.atan2(math.sin(ang_d - w_angs[wi]), math.cos(ang_d - w_angs[wi]))))
                for ang_d in (math.atan2(donor_locs[di].y - d_ctr.y, donor_locs[di].z - d_ctr.z) for di in d_bd_idx)
            ]
            n_db = len(d_bd_idx)
            for k in range(n_db):
                kn = (k + 1) % n_db
                di0, di1 = d_bd_idx[k], d_bd_idx[kn]
                wi0, wi1 = d_to_w[k], d_to_w[kn]
                vd0, vd1 = donor_bm_verts[di0], donor_bm_verts[di1]
                ud0, ud1 = donor_uvs[di0], donor_uvs[di1]
                vw0, pw0 = w_uniq[wi0]
                u_w0 = hand_uv(pw0)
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
                            add_oriented_tri(bm, uv_layer, (vc, vd1, vn), (hand_uv(pc), ud1, hand_uv(pn)), out_d2)
                            cur = nxt

        print(f"  Transplanted official AAA {side} Hand onto PuTong: {len(donor_bm_verts)} verts, {len(added_faces)} tris, 15 finger bones!")


def measure_face_eye_center(bm: bmesh.types.BMesh, head_bi: int, M_h: Matrix) -> Vector:
    """Measure exact Head-local 3D surface center of PuTong's Right Eye (Z > 0) at iris UV (0.130, 0.822)."""
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    u_t, v_t = 0.130, 0.822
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
    cands = []
    for v in bm.verts:
        dv = v[deform]
        if len(dv) and max(dv.items(), key=lambda x: x[1])[0] == head_bi and v.link_loops:
            uv = v.link_loops[0][uv_layer].uv
            pl = M_h @ v.co
            if pl.z > 0.005 and abs(uv.x - u_t) < 0.05 and abs(uv.y - v_t) < 0.03:
                cands.append(pl)
    return sum(cands, Vector((0, 0, 0))) / len(cands) if cands else Vector((-0.095, 0.072, 0.038))


def sculpt_and_rig_face(
    bm: bmesh.types.BMesh,
    bnames: list[str],
    bind_poses: list[list[float]],
    name_to_bi: dict[str, int],
    eye_surface_r: Vector,
):
    """Sculpt rich symmetrical 3D facial anatomy onto PuTong's subdivided face (calibrated to PuTong's exact
    UV landmarks: iris=(0.130, 0.822), brow=0.860, nose=0.757, lip_seam=0.680), add conformal 33-deg-yawed
    3D Upper Eyelid Hoods + Eyelash Rims, and assign smooth 13-bone facial rig weights."""
    uv_layer = bm.loops.layers.uv.active
    deform = bm.verts.layers.deform.verify()
    head_bi = name_to_bi["Bip001 Head"]
    M_h = flat16_to_mat(bind_poses[head_bi])
    M_h_inv = M_h.inverted()

    def gauss(dx, sx, dy, sy):
        return math.exp(-0.5 * ((dx / sx) ** 2 + (dy / sy) ** 2))

    ex, ey, ez = float(eye_surface_r.x), float(eye_surface_r.y), abs(float(eye_surface_r.z))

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
        if max(dv.items(), key=lambda x: x[1])[0] != head_bi or not v.link_loops:
            continue
        u = sum(l[uv_layer].uv.x for l in v.link_loops) / len(v.link_loops)
        vv = sum(l[uv_layer].uv.y for l in v.link_loops) / len(v.link_loops)
        pl = M_h @ v.co
        if not (u < 0.29 and vv > 0.56 and pl.y > 0.032):
            continue

        sculpted_cnt += 1
        dy = 0.0
        # A. Orbital Eye Socket Recess
        dy -= 0.0024 * gauss(u - 0.132, 0.052, vv - 0.822, 0.024)
        # B. Eyeball Corneal Convexity
        dy += 0.0018 * gauss(u - 0.130, 0.030, vv - 0.822, 0.011)
        # C. Soft Lower Eyelid Cushion
        dy += 0.0014 * gauss(u - 0.130, 0.044, vv - 0.798, 0.009)
        # D. Noble Masculine Supraorbital Brow Ridge
        dy += 0.0024 * gauss(u - 0.120, 0.068, vv - 0.862, 0.014)
        # E. Refined Nose Bridge, Tip, Alar Wings, Nostrils & Philtrum
        dy += 0.0026 * gauss(u - 0.000, 0.018, vv - 0.800, 0.048)
        dy += 0.0038 * gauss(u - 0.000, 0.022, vv - 0.752, 0.020)
        dy += 0.0019 * gauss(u - 0.035, 0.018, vv - 0.742, 0.014)
        dy -= 0.0016 * gauss(u - 0.026, 0.012, vv - 0.728, 0.008)
        dy -= 0.0011 * gauss(u - 0.000, 0.015, vv - 0.708, 0.010)
        # F. Sculpted 3D Upper Lip, Mouth Parting Seam, Lower Lip & Chin
        cupid = 0.86 + 0.14 * min(1.0, (u / 0.020) ** 2)
        dy += 0.0024 * cupid * gauss(u - 0.020, 0.036, vv - 0.690, 0.009)
        dy -= 0.0022 * gauss(u - 0.016, 0.042, vv - 0.678, 0.005)
        dy += 0.0027 * gauss(u - 0.014, 0.034, vv - 0.665, 0.009)
        dy -= 0.0015 * gauss(u - 0.014, 0.036, vv - 0.642, 0.010)
        dy += 0.0020 * gauss(u - 0.000, 0.038, vv - 0.610, 0.018)
        # G. Subtle Zygomatic Cheekbone Highlight
        dy += 0.0016 * gauss(u - 0.185, 0.048, vv - 0.755, 0.034)
        dy -= 0.0008 * gauss(u - 0.125, 0.038, vv - 0.695, 0.028)

        pl.y += dy
        v.co = M_h_inv @ pl

        # Smooth 13-Bone Facial Rig Weights
        is_r = (pl.z >= 0.0)
        w_pairs: list[tuple[float, int]] = []
        used_w = 0.0

        if abs(pl.z) > 0.015:
            w_eye = 0.82 * gauss(u - 0.130, 0.022, vv - 0.822, 0.009)
            if w_eye > 0.03:
                w_pairs.append((w_eye, bi_eye_r if is_r else bi_eye_l))
                used_w += w_eye
            w_llid = 0.62 * gauss(u - 0.130, 0.036, vv - 0.798, 0.010)
            if w_llid > 0.03:
                w_pairs.append((w_llid, bi_lid_lr if is_r else bi_lid_ll))
                used_w += w_llid
        if abs(pl.z) > 0.006:
            w_bin = 0.76 * gauss(u - 0.080, 0.034, vv - 0.858, 0.016)
            w_bout = 0.76 * gauss(u - 0.168, 0.038, vv - 0.864, 0.016)
            if w_bin > 0.03:
                w_pairs.append((w_bin, bi_bi_r if is_r else bi_bi_l))
                used_w += w_bin
            if w_bout > 0.03:
                w_pairs.append((w_bout, bi_bo_r if is_r else bi_bo_l))
                used_w += w_bout
        if abs(pl.z) > 0.005:
            w_lc = 0.78 * gauss(u - 0.064, 0.026, vv - 0.678, 0.016)
            if w_lc > 0.03:
                w_pairs.append((w_lc, bi_lip_r if is_r else bi_lip_l))
                used_w += w_lc
        w_jaw = 0.52 * gauss(u - 0.000, 0.072, vv - 0.635, 0.028)
        if vv > 0.676:
            w_jaw *= max(0.0, 1.0 - (vv - 0.676) / 0.008)
        if w_jaw > 0.03:
            w_pairs.append((w_jaw, bi_jaw))
            used_w += w_jaw

        if w_pairs:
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

    # 2. CONFORMAL 33-DEG-YAWED 3D UPPER EYELID HOODS + DARK EYELASH RIMS
    # Pure clean cheek-skin UV on PuTong Mid: U=[0.105..0.155], V=[0.742..0.762] (warm porcelain skin!)
    # Dark upper lash rim UV on PuTong Mid:   U=[0.110..0.175], V=0.837 (crisp dark lash band!)
    yaw_r = math.radians(EYE_YAW_DEG)
    N_U, N_V = 14, 6
    for side_s, lid_bi in ((+1.0, bi_lid_ur), (-1.0, bi_lid_ul)):
        ctr = Vector((ex, ey - R_EYE_DIST * math.cos(yaw_r), side_s * (ez - R_EYE_DIST * math.sin(yaw_r))))
        q_eye = [math.sin(side_s * yaw_r * 0.5), 0.0, 0.0, math.cos(side_s * yaw_r * 0.5)]
        R_eye_mat = u_quat_to_mat(q_eye).to_3x3()

        grid_v, grid_p, grid_u = [], [], []
        for iv in range(N_V + 1):
            tv = iv / N_V
            row_v, row_p, row_u = [], [], []
            for iu in range(N_U + 1):
                tu = iu / N_U
                az = math.radians(-52.0 + 106.0 * tu)
                arch_sin = math.sin(tu * math.pi)
                phi_top = math.radians(58.0 + 12.0 * arch_sin)
                phi_bot = math.radians(17.0 + 11.0 * (arch_sin ** 0.75)) + math.radians(3.0 * tu)
                phi = phi_top + (phi_bot - phi_top) * tv

                r_shell = (R_EYE_DIST + 0.0014) + 0.0007 * arch_sin * (tv ** 1.3)
                lx = -r_shell * math.sin(phi) * 0.96
                ly =  r_shell * math.cos(phi) * math.cos(az) * 1.00
                lz =  side_s * (r_shell * math.cos(phi) * math.sin(az) * 1.38)
                if iv == 0:
                    ly -= 0.0028
                if iu == 0 or iu == N_U:
                    ly -= 0.0014
                if iv == N_V:
                    ly += 0.0008 * arch_sin

                p_loc = ctr + (R_eye_mat @ Vector((lx, ly, lz)))
                if iv < N_V - 1:
                    u_uv = 0.105 + 0.050 * tu
                    v_uv = 0.762 - 0.016 * (iv / max(1, N_V - 2))
                elif iv == N_V - 1:
                    u_uv = 0.105 + 0.050 * tu
                    v_uv = 0.744
                else:
                    u_uv = 0.115 + 0.055 * tu
                    v_uv = 0.836  # dark curved upper lashes on PuTong texture!

                w_lid = 0.35 if iv == 0 else (0.85 if iv == 1 else 1.00)
                nv = bm.verts.new(M_h_inv @ p_loc)
                dv = nv[deform]
                dv[lid_bi] = w_lid
                if 1.0 - w_lid > 1e-4:
                    dv[head_bi] = 1.0 - w_lid
                row_v.append(nv); row_p.append(p_loc); row_u.append((float(u_uv), float(v_uv)))
            grid_v.append(row_v); grid_p.append(row_p); grid_u.append(row_u)

        for iv in range(N_V):
            for iu in range(N_U):
                v00, v01 = grid_v[iv][iu], grid_v[iv][iu + 1]
                v10, v11 = grid_v[iv + 1][iu], grid_v[iv + 1][iu + 1]
                u00, u01 = grid_u[iv][iu], grid_u[iv][iu + 1]
                u10, u11 = grid_u[iv + 1][iu], grid_u[iv + 1][iu + 1]
                if iv == N_V - 1:
                    u00 = (0.115 + 0.055 * (iu / N_U), 0.837)
                    u01 = (0.115 + 0.055 * ((iu + 1) / N_U), 0.837)
                mid_loc = (grid_p[iv][iu] + grid_p[iv + 1][iu + 1]) * 0.5
                out_d = M_h_inv.to_3x3() @ (mid_loc - ctr)
                add_oriented_tri(bm, uv_layer, (v00, v10, v11), (u00, u10, u11), out_d)
                add_oriented_tri(bm, uv_layer, (v00, v11, v01), (u00, u11, u01), out_d)

        under_v, under_u = [], []
        for iu in range(N_U + 1):
            p_bot = grid_p[N_V][iu]
            p_in = p_bot + (ctr - p_bot).normalized() * 0.0014
            nv = bm.verts.new(M_h_inv @ p_in)
            dv = nv[deform]
            for bi, w in grid_v[N_V][iu][deform].items():
                dv[bi] = w
            under_v.append(nv)
            under_u.append((0.120 + 0.045 * (iu / N_U), 0.836))
        out_down = M_h_inv.to_3x3() @ Vector((1.0, 0.0, 0.0))
        for iu in range(N_U):
            add_oriented_tri(bm, uv_layer, (grid_v[N_V][iu], under_v[iu], under_v[iu + 1]), (grid_u[N_V][iu], under_u[iu], under_u[iu + 1]), out_down)
            add_oriented_tri(bm, uv_layer, (grid_v[N_V][iu], under_v[iu + 1], grid_v[N_V][iu + 1]), (grid_u[N_V][iu], under_u[iu + 1], grid_u[N_V][iu + 1]), out_down)

    print(f"  Sculpted & rigged PuTong 3D Face ({sculpted_cnt} front face verts) + L/R Conformal 3D Upper Eyelids!")


PUTONG_DYNAMIC_CHAINS = [
    ["Bip001 Head", "Bone_Hair_01", "Bone_Hair_02", "Bone_Hair_03", "Bone_Hair_04", "Bone_Hair_05"],
    ["Bip001 Head", "Bone_Hair_06", "Bone_Hair_07"],
    ["Bip001 Head", "Bone_Hair_08", "Bone_Hair_09"],
    ["Bip001 Spine1", "Bone_Cloak_01", "Bone_Cloak_02", "Bone_Cloak_03", "Bone_Cloak_04", "Bone_Cloak_05", "Bone_Cloak_06"],
    ["Bip001 Pelvis", "Bone_Cloth_01", "Bone_Cloth_02", "Bone_Cloth_03", "Bone_Cloth_04"],
    ["Bip001 Pelvis", "Bone_Cloth_05", "Bone_Cloth_06", "Bone_Cloth_07", "Bone_Cloth_08"],
    ["Bip001 Pelvis", "Bone_Cloth_09", "Bone_Cloth_10", "Bone_Cloth_11"],
    ["Bip001 Pelvis", "Bone_Cloth_12", "Bone_Cloth_13"],
    ["Bip001 Pelvis", "Bone_Cloth_14", "Bone_Cloth_15", "Bone_Cloth_16"],
    ["Bip001 L Forearm", "Bone_Ribbon_01", "Bone_Ribbon_02", "Bone_Ribbon_03"],
    ["Bip001 L Forearm", "Bone_Ribbon_04", "Bone_Ribbon_05", "Bone_Ribbon_06"],
    ["Bone_Weapon_01", "Bone_Weapon_02", "Bone_Weapon_03", "Bone_Weapon_04"],
    ["Bone_Weapon_01", "Bone_Weapon_05", "Bone_Weapon_06", "Bone_Weapon_07", "Bone_Weapon_08"],
]


def smooth_chain_skin_weights(bm: bmesh.types.BMesh, bnames: list[str], iters: int = 3, alpha: float = 0.36):
    deform = bm.verts.layers.deform.verify()
    name_to_bi = {bn: i for i, bn in enumerate(bnames)}
    bi_to_chain: dict[int, set[int]] = {}
    for chain in PUTONG_DYNAMIC_CHAINS:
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
        updates = {}
        for v, allowed_bis in eligible:
            dv = v[deform]
            nbr_dvs = []
            for e in v.link_edges:
                nb = e.other_vert(v)
                ndv = nb[deform]
                if len(ndv) and max(ndv.items(), key=lambda x: x[1])[0] in allowed_bis:
                    nbr_dvs.append(ndv)
            if not nbr_dvs:
                continue
            acc: dict[int, float] = {bi: w * (1.0 - alpha) for bi, w in dv.items()}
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
    print(f"  Smoothed intra-chain skin weights on {len(eligible)} Hair/Cloak/Robe/Ribbon/Tassel verts ({iters} passes)")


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
        bn = bnames[max(dv.items(), key=lambda x: x[1])[0]]
        if "Thigh" in bn or "Calf" in bn:
            leg_verts.append(v)
        elif "Cloth" in bn:
            cloth_verts.append(v)
            cloth_set.add(v)
    if not cloth_verts or not leg_verts:
        return

    v_weights = {v: extract_bm_skin(v, deform) for v in bm.verts}
    pos_groups: dict[tuple, list] = {}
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
        rest_push = {}
        worst_d = 9.9
        hit_cnt = 0
        for _, bmats in pose_bmats:
            l_pts = [eval_world_mat(lv, bmats) @ lv.co for lv in leg_verts]
            kd = KDTree(len(l_pts))
            for idx, p in enumerate(l_pts):
                kd.insert(p, idx)
            kd.balance()
            for cv in cloth_verts:
                M = eval_world_mat(cv, bmats)
                cp = M @ cv.co
                near = kd.find_range(cp, target_clearance + 0.015)
                best_d, best_lp = 9.9, None
                for lp, _, d in near:
                    if abs(cp.y - lp.y) < 0.032 and d < best_d:
                        best_d, best_lp = d, lp
                if best_lp is not None and best_d < target_clearance:
                    hit_cnt += 1
                    worst_d = min(worst_d, best_d)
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
            print(f"  Anti-Clipping Solver converged at iter {it}: 0 cloth verts < {target_clearance*100:.1f}cm!")
            break
        prop = dict(rest_push)
        for v, d in list(rest_push.items()):
            for e in v.link_edges:
                nb = e.other_vert(v)
                if nb in cloth_set:
                    d1 = d * 0.55
                    if nb not in prop or d1.length > prop[nb].length:
                        prop[nb] = d1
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


def build_bmesh_from_base(md_base: dict) -> bmesh.types.BMesh:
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
                lp[uv_layer].uv = (float(md_base["uv0"][vi][0]), float(md_base["uv0"][vi][1]))
        except ValueError:
            pass
    bm.verts.index_update()
    welded = weld_bmesh_preserving_seams(bm)
    bm.verts.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    print(f"  Loaded base {md_base['smr_name']}: {len(bm.verts)} verts, {len(bm.faces)} faces (welded {welded})")
    return bm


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
            key = (vi, round(no.x * 200), round(no.y * 200), round(no.z * 200), round(uv.x * 4000), round(uv.y * 4000))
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

    # Smooth mirrored seam normals across colocated UV-split centerline verts (eliminates vertical face crease!)
    buckets: dict[tuple, list[int]] = {}
    for i, v in enumerate(out_verts):
        buckets.setdefault((round(v[0] * 2000), round(v[1] * 2000), round(v[2] * 2000)), []).append(i)
    sm_norms = [list(n) for n in out_norms]
    for idxs in buckets.values():
        if len(idxs) < 2:
            continue
        for i in idxs:
            ni = out_norms[i]
            ax, ay, az = ni[0], ni[1], ni[2]
            for j in idxs:
                if j == i:
                    continue
                nj = out_norms[j]
                if ni[0]*nj[0] + ni[1]*nj[1] + ni[2]*nj[2] >= 0.45:
                    ax += nj[0]; ay += nj[1]; az += nj[2]
            ln = math.sqrt(ax*ax + ay*ay + az*az)
            if ln > 1e-6:
                sm_norms[i] = [ax / ln, ay / ln, az / ln]

    assert len(out_verts) < 65535
    bpy.data.meshes.remove(me, do_unlink=True)
    res = dict(md_orig)
    if override_bone_t_pids is not None:
        res["bone_t_pids"] = override_bone_t_pids
    if override_bind_poses is not None:
        res["bind_poses"] = override_bind_poses
    res["vertices"] = out_verts
    res["normals"] = sm_norms
    res["tangents"] = out_tans
    res["uv0"] = out_uvs
    res["bone_weights"] = out_bw
    res["bone_indices"] = out_bi
    res["triangles"] = out_tris
    print(f"  Exported {md_orig['smr_name']}: {len(out_verts):5d} verts, {len(out_tris):5d} tris, bones={len(res['bone_t_pids'])}, max_inf={max_inf}")
    return res


def process_mid_lobby(rig_base: dict, wm_idle: dict[int, Matrix]):
    print("\n=== FORM A (PUTONG) LOBBY GEOMETRY: 50704_LiXinPuTong_Mid ===")
    md_base = json.loads((EXTRACT / "meshes/50704_LiXinPuTong_Mid.json").read_text())
    bnames_base = [rig_base["nodes"][str(p)]["name"] for p in md_base["bone_t_pids"]]
    bm = build_bmesh_from_base(md_base)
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

    # Pass 1: Subdivide ALL flowing Robe Skirts (Bone_Cloth_*), Sleeve Ribbons (Bone_Ribbon_*),
    # Front Face, Collar/Shoulders & Sleeve Hems!
    target_faces, soft_faces, metal_faces = set(), set(), set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        bn = bnames_base[max(dv.items(), key=lambda x: x[1])[0]] if len(dv) else ""
        ctr_w = sum((v_wpos[v] for v in f.verts), Vector((0, 0, 0))) / len(f.verts)
        cu = sum(l[uv_layer].uv.x for l in f.loops) / len(f.loops)
        cv = sum(l[uv_layer].uv.y for l in f.loops) / len(f.loops)
        if "Cloth" in bn or "Ribbon" in bn:
            target_faces.add(f)
            soft_faces.add(f)
        elif "Head" in bn or "Neck" in bn:
            if cu < 0.30 and cv > 0.55 and ctr_w.z > 0.01:
                target_faces.add(f)
                soft_faces.add(f)
        elif any(k in bn for k in ("Clavicle", "UpperArm", "Forearm", "Spine1")):
            if ctr_w.y > 1.38 or abs(ctr_w.x) > 0.24:
                target_faces.add(f)
                soft_faces.add(f)

    print(f"  Mid Pass 1 target faces: {len(target_faces)}/{len(bm.faces)} ({len(target_faces)/len(bm.faces)*100:.1f}%)")
    selective_subdivide_and_smooth(bm, target_faces, soft_faces, metal_faces, smooth_iters=3, smooth_lambda=0.34, boundary_smooth=0.45)

    # Pass 2: High-detail front Face subdivision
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
        if cu < 0.27 and cv > 0.57 and ctr_l.y > 0.036:
            face_p2.add(f)
    print(f"  Mid Pass 2 high-detail Face target faces: {len(face_p2)}")
    selective_subdivide_and_smooth(bm, face_p2, face_p2, set(), smooth_iters=2, smooth_lambda=0.28, boundary_smooth=0.20)

    eye_surface_r = measure_face_eye_center(bm, head_bi_base, M_h)
    print(f"  Measured exact PuTong Right Eye surface center (Head-local): {[round(x, 4) for x in eye_surface_r]}")

    donor_zeo = json.loads(DONOR_HANDS.read_text())
    rig_lobby, ext_bone_pids, ext_bind_poses, ext_bnames, name_to_bi = extend_lobby_rig_and_mid_bones(
        rig_base, md_base, eye_surface_r, donor_zeo
    )
    rebuild_five_finger_hands(bm, ext_bnames, ext_bind_poses, name_to_bi, donor_zeo)
    sculpt_and_rig_face(bm, ext_bnames, ext_bind_poses, name_to_bi, eye_surface_r)
    smooth_chain_skin_weights(bm, ext_bnames, iters=3, alpha=0.36)
    solve_cloth_leg_clipping(bm, ext_bnames, ext_bone_pids, ext_bind_poses, rig_lobby, target_clearance=0.032, iters=10)

    out = export_bmesh_to_unity_dict(bm, md_base, ext_bone_pids, ext_bind_poses)
    bm.free()
    return out, rig_lobby


def process_weapon_lobby(rig: dict) -> dict:
    print("\n=== FORM A (PUTONG) LOBBY GEOMETRY: 50704_LiXinPuTong_Weapon_Mid ===")
    md_base = json.loads((EXTRACT / "meshes/50704_LiXinPuTong_Weapon_Mid.json").read_text())
    bnames = [rig["nodes"][str(p)]["name"] for p in md_base["bone_t_pids"]]
    bm = build_bmesh_from_base(md_base)
    deform = bm.verts.layers.deform.verify()

    # Pass 1: Subdivide ALL flowing Hair (Bone_Hair_01..09), Back Cloak (Bone_Cloak_01..06),
    # Sword Calligraphy Ribbons (Bone_Weapon_02..08), Conical Hat (Bone_Hat_01), and Shoulder Guard!
    target_faces, soft_faces, metal_faces = set(), set(), set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        bn = bnames[max(dv.items(), key=lambda x: x[1])[0]] if len(dv) else ""
        if any(k in bn for k in ("Hair", "Cloak")) or bn in (
            "Bone_Weapon_02", "Bone_Weapon_03", "Bone_Weapon_04",
            "Bone_Weapon_05", "Bone_Weapon_06", "Bone_Weapon_07", "Bone_Weapon_08",
        ):
            target_faces.add(f)
            soft_faces.add(f)
        elif bn in ("Bone_Hat_01", "Bone_Shoulder_01"):
            target_faces.add(f)
            metal_faces.add(f)

    print(f"  Weapon_Mid Pass 1 target faces: {len(target_faces)}/{len(bm.faces)} ({len(target_faces)/len(bm.faces)*100:.1f}%)")
    selective_subdivide_and_smooth(bm, target_faces, soft_faces, metal_faces, smooth_iters=3, smooth_lambda=0.32, boundary_smooth=0.45)

    # Extra flowing hem loop on lower Back Cloak (Bone_Cloak_03..06) for silk ripple!
    deform = bm.verts.layers.deform.verify()
    extra_faces = set()
    for f in bm.faces:
        dv = f.verts[0][deform]
        bn = bnames[max(dv.items(), key=lambda x: x[1])[0]] if len(dv) else ""
        if bn in ("Bone_Cloak_03", "Bone_Cloak_04", "Bone_Cloak_05", "Bone_Cloak_06"):
            extra_faces.add(f)
    if extra_faces:
        print(f"  Weapon_Mid extra flowing hem pass on Cloak_03..06: {len(extra_faces)} faces")
        selective_subdivide_and_smooth(bm, extra_faces, extra_faces, set(), smooth_iters=2, smooth_lambda=0.30, boundary_smooth=0.45)

    smooth_chain_skin_weights(bm, bnames, iters=3, alpha=0.38)
    out = export_bmesh_to_unity_dict(bm, md_base)
    bm.free()
    return out


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    rig_base = json.loads((EXTRACT / "rig.json").read_text())
    wm_idle = compute_pose_world(rig_base, "Idle", 0)

    mid_v3, rig_lobby = process_mid_lobby(rig_base, wm_idle)
    wpn_v3 = process_weapon_lobby(rig_lobby)

    (OUT_DIR / "rig_lobby.json").write_text(json.dumps(rig_lobby))
    (OUT_DIR / "50704_LiXinPuTong_Mid.json").write_text(json.dumps(mid_v3))
    (OUT_DIR / "50704_LiXinPuTong_Weapon_Mid.json").write_text(json.dumps(wpn_v3))

    tot_v = len(mid_v3["vertices"]) + len(wpn_v3["vertices"])
    tot_t = len(mid_v3["triangles"]) + len(wpn_v3["triangles"])
    print(f"\n=== FORM A (PUTONG) LOBBY GEOMETRY COMPLETE ===")
    print(f"  Rig       : {len(rig_lobby['nodes'])} nodes (+30 finger bones, +13 facial bones)")
    print(f"  Mid       : {len(mid_v3['vertices']):5d} verts, {len(mid_v3['triangles']):5d} tris, {len(mid_v3['bone_t_pids'])} bones")
    print(f"  Weapon_Mid: {len(wpn_v3['vertices']):5d} verts, {len(wpn_v3['triangles']):5d} tris, {len(wpn_v3['bone_t_pids'])} bones")
    print(f"  TOTAL     : {tot_v:5d} verts, {tot_t:5d} tris")
    assert tot_v < 60000 and tot_t <= 36000


if __name__ == "__main__":
    main()
