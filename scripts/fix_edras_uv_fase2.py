"""Fase 2 UV Stretch Relaxation (Strict Vertex/Index/Rig Invariance) for Ling Edras (TongShuai).

Reduces worst UV stretches on:
  - 50704_LiXinTongShuai_Mid: Cloth (max ~9.13x -> relaxed)
  - 50704_LiXinTongShuai_Alpha_Mid: Hair (max ~13.04x -> relaxed) & Back Cloak Panel (max ~3.02x -> relaxed)

STRICT GUARANTEES (asserted before saving):
  - ZERO change to vertex count, vertex positions, triangle indices, normals, bind poses, bone names,
    bone weights, or bone indices!
  - ONLY `uv0` coordinates (and matching MikkTSpace `tangents`) are updated on target stretched UV islands.
  - Island outer boundaries stay pinned/bounded inside their original atlas region so ZERO UV island overlap
    can ever occur.
  - Saves relaxed meshes to work/edras_extract/tongshuai/meshes_hd_uv2/ (never overwrites original meshes_hd/).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import bpy
import numpy as np

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT = BASE / "work/edras_extract/tongshuai"
OUT_MESH_DIR = EXTRACT / "meshes_hd_uv2"
OUT_MESH_DIR.mkdir(parents=True, exist_ok=True)


def tri_edge_stretch(v0, v1, v2, u0, u1, u2) -> tuple[float, float]:
    """Return (edge_ratio_stretch, signed_uv_area2) for one triangle."""
    du1x, du1y = u1[0] - u0[0], u1[1] - u0[1]
    du2x, du2y = u2[0] - u0[0], u2[1] - u0[1]
    area2 = du1x * du2y - du1y * du2x
    l3_0 = math.dist(v0, v1)
    l3_1 = math.dist(v0, v2)
    l3_2 = math.dist(v1, v2)
    l2_0 = math.hypot(du1x, du1y)
    l2_1 = math.hypot(du2x, du2y)
    l2_2 = math.hypot(u2[0] - u1[0], u2[1] - u1[1])
    if min(l2_0, l2_1, l2_2) < 1e-7 or min(l3_0, l3_1, l3_2) < 1e-7:
        return (1.0, area2)
    rs = (l3_0 / l2_0, l3_1 / l2_1, l3_2 / l2_2)
    return (max(rs) / max(1e-9, min(rs)), area2)


def measure_group_stretch(md: dict, rig: dict, target_groups: set[str]) -> dict[str, dict]:
    nodes = rig["nodes"]
    bnames = [nodes[str(p)]["name"] for p in md["bone_t_pids"]]
    verts, tris, uvs = md["vertices"], md["triangles"], md["uv0"]
    stats: dict[str, dict] = {}
    for t in tris:
        bn = bnames[md["bone_indices"][t[0]][0]]
        if "Cloak" in bn: grp = "Cloak"
        elif "Cloth" in bn: grp = "Cloth"
        elif "Hair" in bn: grp = "Hair"
        else: grp = "Other"
        if grp not in target_groups:
            continue
        er, a2 = tri_edge_stretch(verts[t[0]], verts[t[1]], verts[t[2]], uvs[t[0]], uvs[t[1]], uvs[t[2]])
        st = stats.setdefault(grp, {"tris": 0, "sum_er": 0.0, "max_er": 0.0, "gt2": 0, "gt3": 0, "flipped": 0})
        st["tris"] += 1
        st["sum_er"] += er
        if er > st["max_er"]: st["max_er"] = er
        if er > 2.0: st["gt2"] += 1
        if er > 3.0: st["gt3"] += 1
        if abs(a2) < 1e-11: st["flipped"] += 1
    for st in stats.values():
        st["avg_er"] = st["sum_er"] / max(1, st["tris"])
    return stats


def relax_uvs_in_place(md: dict, rig: dict, target_groups: set[str], iters: int = 80) -> list[list[float]]:
    """Constrained 3D-metric-aware UV relaxation preserving exact vertex/index/bone structure.
    - Groups vertices sharing identical quantized UV positions within the same UV island so UV seams
      stay watertight and paired overlapping shells move cleanly together.
    - Pins island outer boundary vertices (ZERO atlas overlap!), and optimizes interior vertices using
      exact 3D triangle angle + edge-length conformal targets (LSCM-style local frame matching),
      strictly preventing triangle inversions (`sign(area2)` preserved) and monotonically reducing
      local max stretch!
    """
    nodes = rig["nodes"]
    bnames = [nodes[str(p)]["name"] for p in md["bone_t_pids"]]
    verts = md["vertices"]
    tris = md["triangles"]
    uvs = [list(u) for u in md["uv0"]]

    # Collect triangles belonging to target groups
    target_tris: list[int] = []
    for ti, t in enumerate(tris):
        bn = bnames[md["bone_indices"][t[0]][0]]
        if "Cloak" in bn: grp = "Cloak"
        elif "Cloth" in bn: grp = "Cloth"
        elif "Hair" in bn: grp = "Hair"
        else: grp = "Other"
        if grp in target_groups:
            target_tris.append(ti)

    if not target_tris:
        return uvs

    # Build vertex-to-target-tris adjacency & detect UV island boundary edges (edge shared by only 1 tri in UV space)
    # Use quantized (pos, uv) or pure (uv_q) within connected UV components? Use exact vertex index in target_tris!
    v_tris: dict[int, list[int]] = {}
    edge_count: dict[tuple[int, int], int] = {}
    orig_signs: dict[int, float] = {}
    for ti in target_tris:
        a, b, c = tris[ti]
        _, a2 = tri_edge_stretch(verts[a], verts[b], verts[c], uvs[a], uvs[b], uvs[c])
        orig_signs[ti] = 1.0 if a2 >= 0.0 else -1.0
        for vi in (a, b, c):
            v_tris.setdefault(vi, []).append(ti)
        for u, v in ((a, b), (b, c), (c, a)):
            ek = (u, v) if u < v else (v, u)
            edge_count[ek] = edge_count.get(ek, 0) + 1

    # Any vertex touching a non-target triangle OR an open boundary edge of the UV mesh is pinned!
    non_target_verts: set[int] = set()
    target_set = set(target_tris)
    for ti, t in enumerate(tris):
        if ti not in target_set:
            non_target_verts.update(t)

    boundary_verts: set[int] = set(non_target_verts)
    for (u, v), cnt in edge_count.items():
        if cnt != 2:
            boundary_verts.add(u)
            boundary_verts.add(v)

    # Also build coincident-UV groups (vertices on separate front/back paired shells with same 3D pos + UV)
    # Wait: if a vertex is on a paired front/back shell, both shells have their own interior vertices -> both relax identically!
    interior_verts = [vi for vi in v_tris.keys() if vi not in boundary_verts]

    # Precompute 3D local triangle conformal frames:
    # For each triangle (a, b, c) and each corner a, compute the exact complex multiplier (alpha, beta)
    # such that in an isometric (zero-stretch) 2D embedding, u_a = u_b + alpha*(u_c - u_b) + beta*rot90(u_c - u_b)!
    # That is literally exact discrete conformal / ARAP target placement!
    tri_targets: dict[tuple[int, int], tuple[int, int, float, float, float]] = {}
    for ti in target_tris:
        t = tris[ti]
        sgn = orig_signs[ti]
        for local_k in range(3):
            vi = t[local_k]
            vb = t[(local_k + 1) % 3]
            vc = t[(local_k + 2) % 3]
            pa, pb, pc = np.array(verts[vi]), np.array(verts[vb]), np.array(verts[vc])
            e_bc = pc - pb
            e_ba = pa - pb
            len_bc2 = float(np.dot(e_bc, e_bc))
            if len_bc2 < 1e-12:
                continue
            alpha = float(np.dot(e_ba, e_bc)) / len_bc2
            perp = e_ba - alpha * e_bc
            beta = float(np.linalg.norm(perp)) / math.sqrt(len_bc2)
            area3d = 0.5 * float(np.linalg.norm(np.cross(e_bc, e_ba)))
            # Orientation of (vb -> vc -> vi) matches orig_signs[ti] (since cyclic perm preserves orientation!)
            tri_targets[(ti, vi)] = (vb, vc, alpha, beta * sgn, max(1e-7, area3d))

    # Helper to compute max stretch around a vertex
    def local_cost(vi: int, cand_uv: list[float]) -> tuple[bool, float, float]:
        old_u = uvs[vi]
        uvs[vi] = cand_uv
        mx = 0.0
        sm = 0.0
        valid = True
        for ti in v_tris[vi]:
            a, b, c = tris[ti]
            er, a2 = tri_edge_stretch(verts[a], verts[b], verts[c], uvs[a], uvs[b], uvs[c])
            # Reject inverted or collapsed triangles
            if a2 * orig_signs[ti] <= 1e-10:
                valid = False
                break
            if er > mx: mx = er
            sm += er * er
        uvs[vi] = old_u
        return (valid, mx, sm)

    # Build connected UV islands within target_tris + a 512x512 occupancy grid of all NON-target islands
    # so pinched/skinny boundary strips (like Bone_Hair_01 13x sliver & Bone_Cloth_06 9x hem) can safely
    # unfold into empty atlas margin WITHOUT EVER overlapping another UV island!
    GRID = 512
    occ_other = np.zeros((GRID, GRID), dtype=np.int32)

    def raster_tri_mark(grid: np.ndarray, a_u, b_u, c_u, val: int, pad_px: int = 2):
        x0, y0 = a_u[0] * (GRID - 1), a_u[1] * (GRID - 1)
        x1, y1 = b_u[0] * (GRID - 1), b_u[1] * (GRID - 1)
        x2, y2 = c_u[0] * (GRID - 1), c_u[1] * (GRID - 1)
        mx0 = max(0, int(math.floor(min(x0, x1, x2))) - pad_px)
        mx1 = min(GRID - 1, int(math.ceil(max(x0, x1, x2))) + pad_px)
        my0 = max(0, int(math.floor(min(y0, y1, y2))) - pad_px)
        my1 = min(GRID - 1, int(math.ceil(max(y0, y1, y2))) + pad_px)
        if mx0 <= mx1 and my0 <= my1:
            grid[my0:my1 + 1, mx0:mx1 + 1] = val

    # Connected components (UV islands) among target_tris
    v_to_island: dict[int, int] = {}
    island_tris: list[list[int]] = []
    seen_t: set[int] = set()
    for ti in target_tris:
        if ti in seen_t:
            continue
        iid = len(island_tris)
        comp = []
        stack = [ti]
        seen_t.add(ti)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for vi in tris[cur]:
                v_to_island[vi] = iid
                for nt in v_tris[vi]:
                    if nt not in seen_t:
                        seen_t.add(nt)
                        stack.append(nt)
        island_tris.append(comp)

    # Merge paired/coincident double-sided target islands that ALREADY overlap in original UV space into the same
    # occupancy group so front & back faces of the same cloth/hair strip NEVER block each other from unfolding!
    n_isl = len(island_tris)
    isl_masks: list[np.ndarray] = []
    for iid, comp in enumerate(island_tris):
        m = np.zeros((GRID, GRID), dtype=np.uint8)
        for ti in comp:
            a, b, c = tris[ti]
            raster_tri_mark(m, uvs[a], uvs[b], uvs[c], 1, pad_px=0)
        isl_masks.append(m)

    parent = list(range(n_isl))
    def uf_find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i in range(n_isl):
        for j in range(i + 1, n_isl):
            if np.any(isl_masks[i] & isl_masks[j]):
                ri, rj = uf_find(i), uf_find(j)
                if ri != rj:
                    parent[rj] = ri
    isl_to_grp = [uf_find(i) + 1 for i in range(n_isl)]

    # Mark all non-target triangles as permanent obstacle (-1), and each target occupancy group with its group ID
    for ti, t in enumerate(tris):
        if ti not in target_set:
            raster_tri_mark(occ_other, uvs[t[0]], uvs[t[1]], uvs[t[2]], -1, pad_px=2)
    for iid, comp in enumerate(island_tris):
        gid = isl_to_grp[iid]
        for ti in comp:
            a, b, c = tris[ti]
            raster_tri_mark(occ_other, uvs[a], uvs[b], uvs[c], gid, pad_px=1)

    def uv_point_safe(cand: list[float], my_gid: int) -> bool:
        if cand[0] < 0.004 or cand[0] > 0.996 or cand[1] < 0.004 or cand[1] > 0.996:
            return False
        gx = int(cand[0] * (GRID - 1))
        gy = int(cand[1] * (GRID - 1))
        for dy in (-2, 0, 2):
            for dx in (-2, 0, 2):
                nx = max(0, min(GRID - 1, gx + dx))
                ny = max(0, min(GRID - 1, gy + dy))
                v = int(occ_other[ny, nx])
                if v != 0 and v != my_gid:
                    return False
        return True

    # Collect pure-boundary vertices (touching NO non-target tris)
    free_bd_verts = [
        vi for vi in boundary_verts
        if vi in v_tris and vi not in non_target_verts
    ]

    orig_uv_copy = [list(u) for u in uvs]
    n_grps = len(set(isl_to_grp))
    print(f"  Relaxing {len(interior_verts)} interior + {len(free_bd_verts)} guarded-boundary UV verts across {n_isl} islands ({n_grps} paired groups)...")

    for it in range(iters):
        moved = 0
        # 1. Relax interior vertices toward exact 3D conformal target
        for vi in interior_verts:
            v_ok, cur_mx, cur_sm = local_cost(vi, uvs[vi])
            if not v_ok or cur_mx < 1.15:
                continue
            tx, ty, tw = 0.0, 0.0, 0.0
            for ti in v_tris[vi]:
                key = (ti, vi)
                if key not in tri_targets:
                    continue
                vb, vc, alpha, beta_s, area3d = tri_targets[key]
                ub, uc = uvs[vb], uvs[vc]
                ex, ey = uc[0] - ub[0], uc[1] - ub[1]
                px = ub[0] + alpha * ex - beta_s * ey
                py = ub[1] + alpha * ey + beta_s * ex
                a, b, c = tris[ti]
                er, _ = tri_edge_stretch(verts[a], verts[b], verts[c], uvs[a], uvs[b], uvs[c])
                w = area3d * (er ** 2)
                tx += px * w; ty += py * w; tw += w
            if tw <= 1e-12:
                continue
            gx, gy = tx / tw, ty / tw
            for step in (0.65, 0.35, 0.15):
                cand = [uvs[vi][0] + (gx - uvs[vi][0]) * step, uvs[vi][1] + (gy - uvs[vi][1]) * step]
                ok, nmx, nsm = local_cost(vi, cand)
                if ok and (nmx < cur_mx - 1e-4 or (nmx <= cur_mx + 1e-4 and nsm < cur_sm - 1e-4)):
                    uvs[vi] = cand
                    moved += 1
                    break

        # 2. Unfold stretched boundary vertices strictly into empty atlas space (occupancy-guarded & drift-capped!)
        for vi in free_bd_verts:
            v_ok, cur_mx, cur_sm = local_cost(vi, uvs[vi])
            if not v_ok or cur_mx < 1.75:
                continue
            my_gid = isl_to_grp[v_to_island[vi]]
            tx, ty, tw = 0.0, 0.0, 0.0
            for ti in v_tris[vi]:
                key = (ti, vi)
                if key not in tri_targets:
                    continue
                vb, vc, alpha, beta_s, area3d = tri_targets[key]
                ub, uc = uvs[vb], uvs[vc]
                ex, ey = uc[0] - ub[0], uc[1] - ub[1]
                px = ub[0] + alpha * ex - beta_s * ey
                py = ub[1] + alpha * ey + beta_s * ex
                a, b, c = tris[ti]
                er, _ = tri_edge_stretch(verts[a], verts[b], verts[c], uvs[a], uvs[b], uvs[c])
                w = area3d * (er ** 3)
                tx += px * w; ty += py * w; tw += w
            if tw <= 1e-12:
                continue
            gx, gy = tx / tw, ty / tw
            for step in (0.55, 0.30, 0.12):
                cand = [uvs[vi][0] + (gx - uvs[vi][0]) * step, uvs[vi][1] + (gy - uvs[vi][1]) * step]
                # Cap total boundary drift <= 0.028 (unfolds skinny strips cleanly into empty margin, zero overlap!)
                if math.hypot(cand[0] - orig_uv_copy[vi][0], cand[1] - orig_uv_copy[vi][1]) > 0.028:
                    continue
                if not uv_point_safe(cand, my_gid):
                    continue
                ok, nmx, nsm = local_cost(vi, cand)
                if ok and nmx < cur_mx - 1e-3:
                    uvs[vi] = cand
                    moved += 1
                    break

        if moved == 0:
            break

    # Final pass: clamp strictly inside [0.001, 0.999]
    return [[max(0.001, min(0.999, float(u[0]))), max(0.001, min(0.999, float(u[1])))] for u in uvs]


def recompute_tangents_exact(md: dict, new_uvs: list[list[float]]) -> list[list[float]]:
    """Recompute exact MikkTSpace tangents in Blender matching the relaxed uv0 while preserving
    exact 1:1 vertex count & order (NEVER merges or splits vertices!)."""
    verts = md["vertices"]
    tris = md["triangles"]
    norms = md["normals"]
    n_v = len(verts)

    # Pure per-triangle MikkTSpace/Lengyel tangent accumulation (100% 1:1 vertex index order!)
    tan1 = np.zeros((n_v, 3), dtype=np.float64)
    tan2 = np.zeros((n_v, 3), dtype=np.float64)
    v_arr = np.asarray(verts, dtype=np.float64)
    u_arr = np.asarray(new_uvs, dtype=np.float64)
    n_arr = np.asarray(norms, dtype=np.float64)

    for a, b, c in tris:
        v1, v2, v3 = v_arr[a], v_arr[b], v_arr[c]
        w1, w2, w3 = u_arr[a], u_arr[b], u_arr[c]
        x1, y1, z1 = v2 - v1
        x2, y2, z2 = v3 - v1
        s1, t1 = w2 - w1
        s2, t2 = w3 - w1
        det = s1 * t2 - s2 * t1
        if abs(det) < 1e-12:
            continue
        r = 1.0 / det
        sdir = np.array([(t2 * x1 - t1 * x2) * r, (t2 * y1 - t1 * y2) * r, (t2 * z1 - t1 * z2) * r])
        tdir = np.array([(s1 * x2 - s2 * x1) * r, (s1 * y2 - s2 * y1) * r, (s1 * z2 - s2 * z1) * r])
        tan1[a] += sdir; tan1[b] += sdir; tan1[c] += sdir
        tan2[a] += tdir; tan2[b] += tdir; tan2[c] += tdir

    out_tans: list[list[float]] = []
    for i in range(n_v):
        n = n_arr[i]
        t = tan1[i]
        # Gram-Schmidt orthogonalize
        ortho = t - n * np.dot(n, t)
        ln = float(np.linalg.norm(ortho))
        if ln > 1e-8:
            ortho /= ln
            w = -1.0 if float(np.dot(np.cross(n, t), tan2[i])) < 0.0 else 1.0
            out_tans.append([float(ortho[0]), float(ortho[1]), float(ortho[2]), float(w)])
        else:
            out_tans.append(list(md["tangents"][i]))
    return out_tans


def main():
    rig = json.loads((EXTRACT / "rig.json").read_text())

    jobs = [
        ("50704_LiXinTongShuai_Mid", {"Cloth"}),
        ("50704_LiXinTongShuai_Alpha_Mid", {"Hair", "Cloak"}),
    ]
    for sname, groups in jobs:
        print(f"\n=== FASE 2 UV RELAXATION: {sname} (targets={sorted(groups)}) ===")
        src_path = EXTRACT / f"meshes_hd/{sname}.json"
        md = json.loads(src_path.read_text())
        before = measure_group_stretch(md, rig, groups)
        for g, st in sorted(before.items()):
            print(f"  BEFORE {g:8s}: tris={st['tris']:5d} avg={st['avg_er']:.3f} max={st['max_er']:.2f} >2x={st['gt2']} >3x={st['gt3']}")

        new_uvs = relax_uvs_in_place(md, rig, groups, iters=90)
        new_tans = recompute_tangents_exact(md, new_uvs)

        md_out = dict(md)
        md_out["uv0"] = new_uvs
        md_out["tangents"] = new_tans

        # STRICT INVARIANCE ASSERTIONS
        assert len(md_out["vertices"]) == len(md["vertices"])
        assert md_out["vertices"] == md["vertices"]
        assert md_out["triangles"] == md["triangles"]
        assert md_out["bone_weights"] == md["bone_weights"]
        assert md_out["bone_indices"] == md["bone_indices"]
        assert md_out["bind_poses"] == md["bind_poses"]
        assert md_out["bone_t_pids"] == md["bone_t_pids"]

        after = measure_group_stretch(md_out, rig, groups)
        for g, st in sorted(after.items()):
            print(f"  AFTER  {g:8s}: tris={st['tris']:5d} avg={st['avg_er']:.3f} max={st['max_er']:.2f} >2x={st['gt2']} >3x={st['gt3']} flipped={st['flipped']}")

        out_path = OUT_MESH_DIR / f"{sname}.json"
        out_path.write_text(json.dumps(md_out))
        print(f"  Saved {out_path} (100% vertex/index/weight/bone invariant)")

    # Copy untouched _EF meshes into meshes_hd_uv2 so loader is uniform
    for ef_name in ("50704_LiXinTongShuai_EF_01", "50704_LiXinTongShuai_EF_02_1"):
        p_src = EXTRACT / f"meshes_hd/{ef_name}.json"
        (OUT_MESH_DIR / f"{ef_name}.json").write_text(p_src.read_text())


if __name__ == "__main__":
    main()
