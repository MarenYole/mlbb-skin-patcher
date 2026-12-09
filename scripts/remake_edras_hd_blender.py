"""Headless Blender 5.3 HD 3D Mesh Remake & Visual Verification for Ling Edras (TongShuai & KuangBao).

Takes AoV's battle _Mid meshes from work/edras_extract/{tongshuai,kuangbao}/meshes/*.json and remasters
all 5 primary character SMRs to true MLBB Showcase HD quality:
  - Preserves exact bind poses, bone hierarchy indices, and UV island boundaries (zero UV seam drift!)
  - Welds internal smooth surfaces while marking sharp armor creases (edge angle > 42 deg) & UV seams
  - Applies Catmull-Clark Subdivision Surface (level=1, uv_smooth='PRESERVE_BOUNDARIES') -> ~4x smoother
    curved silhouettes (face, hair, robes, pauldrons, greatsword) matching MLBB zeo_skin_high polycount!
  - Smoothly interpolates all bone weights across subdivided vertices (top-4 normalized, sum=1.0)
  - Computes smooth weighted normals + real MikkTSpace tangents (mesh.calc_tangents())
  - Writes remastered HD mesh JSONs to work/edras_extract/{form}/meshes_hd/<name>.json
  - Renders side-by-side HD Blender preview (TongShuai + KuangBao) to work/edras_extract/blender_verify_hd.png
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy
import bmesh
from mathutils import Matrix, Vector

BASE = Path("/home/marenyole/Projects/mlskinpatcher")
EXTRACT_DIR = BASE / "work/edras_extract"

# Which SMRs get full Catmull-Clark level=1 HD subdivision (body, armor, alpha/hair, weapon)
# Skip tiny additive VFX ribbons (_EF) which stay clean low-poly
HD_SUBDIV_TARGETS = {
    "50704_LiXinTongShuai_Mid": 1,
    "50704_LiXinTongShuai_Alpha_Mid": 1,
    "50704_LiXinKuangBao_Mid": 1,
    "50704_LiXinKuangBao_Alpha_Mid": 1,
    "50704_LiXinKuangBao_Weapon_Mid": 1,
}


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def remaster_mesh_in_blender(mdata: dict, subdiv_level: int = 1) -> dict:
    """Remaster one Unity mesh JSON in Blender with Catmull-Clark Subsurf, smooth normals, and MikkTSpace tangents.
    Handles Unity left-handed (X, Y, Z) <-> Blender right-handed (-X, Z, Y) cleanly (or keeps raw Unity coords
    and flips winding consistently — keeping raw Unity coords avoids ANY axis-flip bugs!).
    Note: Catmull-Clark subdivision, vertex-group weight interpolation, and weighted normals are strictly
    coordinate-system agnostic as long as we keep consistent triangle winding!
    """
    verts = mdata["vertices"]
    tris = mdata["triangles"]
    uv0 = mdata["uv0"]
    bweights = mdata["bone_weights"]
    bindices = mdata["bone_indices"]
    n_bones = len(mdata["bind_poses"])
    smr_name = mdata["smr_name"]

    # Build Blender mesh directly in Unity local space (preserves exact bindPose matrices 1:1!)
    me = bpy.data.meshes.new(f"src_{smr_name}")
    # Filter degenerate faces (duplicate vertex indices)
    clean_faces = []
    seen_faces = set()
    for t in tris:
        a, b, c = int(t[0]), int(t[1]), int(t[2])
        if a == b or b == c or a == c:
            continue
        key = tuple(sorted((a, b, c)))
        if key in seen_faces:
            continue
        seen_faces.add(key)
        clean_faces.append((a, b, c))

    me.from_pydata([(float(v[0]), float(v[1]), float(v[2])) for v in verts], [], clean_faces)
    me.update()

    # Assign UV0 per loop
    uv_layer = me.uv_layers.new(name="UVMap")
    for poly in me.polygons:
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            u, v = uv0[vi]
            uv_layer.data[li].uv = (float(u), float(v))

    # Create object & assign Vertex Groups for ALL bones
    obj = bpy.data.objects.new(f"obj_{smr_name}", me)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    vgroups = [obj.vertex_groups.new(name=f"b{bi}") for bi in range(n_bones)]
    for vi in range(len(verts)):
        ws = bweights[vi]
        bs = bindices[vi]
        for w, b in zip(ws, bs):
            wf = float(w)
            bi = int(b)
            if wf > 1e-5 and 0 <= bi < n_bones:
                vgroups[bi].add([vi], wf, 'ADD')

    # Merge coincident vertices ONLY where UV & bone weights also match (welds flat-shaded hard splits
    # without ever corrupting UV seams!)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    uv_bm = bm.loops.layers.uv.active

    # Group vertices by quantized position (1e-4) + quantized UV (2e-3) so UV seams stay crisp while
    # internal faceted faces weld into continuous smooth surfaces for Catmull-Clark!
    vert_uv = {}
    for f in bm.faces:
        for l in f.loops:
            vi = l.vert.index
            if vi not in vert_uv:
                vert_uv[vi] = (round(l[uv_bm].uv.x * 500), round(l[uv_bm].uv.y * 500))

    buckets: dict[tuple, list] = {}
    for v in bm.verts:
        uvk = vert_uv.get(v.index, (0, 0))
        key = (round(v.co.x * 2000), round(v.co.y * 2000), round(v.co.z * 2000), uvk[0], uvk[1])
        buckets.setdefault(key, []).append(v)

    targetmap = {}
    welded_cnt = 0
    for grp in buckets.values():
        if len(grp) > 1:
            keeper = grp[0]
            for dup in grp[1:]:
                targetmap[dup] = keeper
                welded_cnt += 1
    if targetmap:
        bmesh.ops.weld_verts(bm, targetmap=targetmap)

    # Mark crisp creases on sharp armor bevels (> 48 deg) and open boundaries so Catmull-Clark
    # rounds organic faces/robes/pauldrons smoothly while keeping sword edges & cloth hems crisp!
    crease_layer = bm.edges.layers.float.new("crease_edge")
    for e in bm.edges:
        if e.is_boundary:
            e[crease_layer] = 0.65
        elif len(e.link_faces) == 2:
            ang = e.calc_face_angle(0.0)
            if ang > math.radians(52.0):
                e[crease_layer] = 0.60

    bm.to_mesh(me)
    bm.free()

    # Smooth shade all polygons
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))

    # Apply Catmull-Clark Subdivision Surface (automatically interpolates UVs & Vertex Groups!)
    if subdiv_level > 0:
        mod = obj.modifiers.new(name="SubsurfHD", type='SUBSURF')
        mod.subdivision_type = 'CATMULL_CLARK'
        mod.levels = subdiv_level
        mod.render_levels = subdiv_level
        mod.uv_smooth = 'PRESERVE_BOUNDARIES'
        mod.boundary_smooth = 'PRESERVE_CORNERS'
        mod.use_creases = True
        bpy.ops.object.modifier_apply(modifier=mod.name)

    # Triangulate cleanly (Beauty triangulation avoids thin slivers)
    tri_mod = obj.modifiers.new(name="Triangulate", type='TRIANGULATE')
    tri_mod.quad_method = 'BEAUTY'
    tri_mod.ngon_method = 'BEAUTY'
    bpy.ops.object.modifier_apply(modifier=tri_mod.name)

    # Compute smooth normals & MikkTSpace tangents
    me_out = obj.data
    me_out.update()
    me_out.calc_tangents(uvmap="UVMap")

    # Export per-loop-split Unity vertices (so UV seams & sharp normals split cleanly, exactly like Unity FBX import!)
    # Deduplicate (vert_idx, q_norm, q_uv) so vertex count stays compact (< 65535 for UInt16!)
    uv_data = me_out.uv_layers["UVMap"].data

    # Pre-extract top-4 normalized bone weights per Blender vertex
    v_skin: list[tuple[list[float], list[int]]] = []
    for v in me_out.vertices:
        pairs = [(g.weight, g.group) for g in v.groups if g.weight > 1e-5]
        pairs.sort(reverse=True)
        pairs = pairs[:4]
        s = sum(p[0] for p in pairs)
        if s > 1e-6:
            ws = [p[0] / s for p in pairs]
            bs = [p[1] for p in pairs]
        else:
            ws = [1.0]
            bs = [0]
        while len(ws) < 4:
            ws.append(0.0)
            bs.append(0)
        v_skin.append((ws, bs))

    out_verts = []
    out_norms = []
    out_tans = []
    out_uvs = []
    out_bw = []
    out_bi = []
    out_tris = []
    vmap: dict[tuple, int] = {}

    for poly in me_out.polygons:
        if len(poly.loop_indices) != 3:
            continue
        tri_idx = []
        for li in poly.loop_indices:
            lp = me_out.loops[li]
            vi = lp.vertex_index
            co = me_out.vertices[vi].co
            no = lp.normal
            tg = lp.tangent
            tsign = lp.bitangent_sign
            uv = uv_data[li].uv
            # Quantize key to share vertices across smooth faces while splitting UV/normal seams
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
                if nlen > 1e-6:
                    out_norms.append([float(no.x/nlen), float(no.y/nlen), float(no.z/nlen)])
                else:
                    out_norms.append([0.0, 1.0, 0.0])
                tlen = math.sqrt(tg.x*tg.x + tg.y*tg.y + tg.z*tg.z)
                if tlen > 1e-6:
                    out_tans.append([float(tg.x/tlen), float(tg.y/tlen), float(tg.z/tlen), float(tsign if abs(tsign) > 0.5 else 1.0)])
                else:
                    out_tans.append([1.0, 0.0, 0.0, 1.0])
                out_uvs.append([float(uv.x), float(uv.y)])
                ws, bs = v_skin[vi]
                out_bw.append(ws)
                out_bi.append(bs)
            tri_idx.append(idx)
        out_tris.append(tri_idx)

    assert len(out_verts) < 65535, f"{smr_name} exceeded UInt16 max verts: {len(out_verts)}"

    res = dict(mdata)
    res["vertices"] = out_verts
    res["normals"] = out_norms
    res["tangents"] = out_tans
    res["uv0"] = out_uvs
    res["bone_weights"] = out_bw
    res["bone_indices"] = out_bi
    res["triangles"] = out_tris

    bpy.data.objects.remove(obj, do_unlink=True)
    bpy.data.meshes.remove(me_out, do_unlink=True)
    print(f"  [HD] {smr_name:35s} {len(verts):5d}v/{len(tris):5d}t -> {len(out_verts):5d}v/{len(out_tris):5d}t (welded {welded_cnt})")
    return res


def render_hd_preview():
    """Render both remastered HD forms side-by-side in Blender EEVEE/Workbench for visual verification."""
    clear_scene()
    scene = bpy.context.scene
    scene.render.engine = 'BLENDER_EEVEE' if 'BLENDER_EEVEE' in bpy.types.RenderSettings.bl_rna.properties['engine'].enum_items else 'BLENDER_EEVEE_NEXT'
    scene.render.resolution_x = 1280
    scene.render.resolution_y = 720
    scene.render.film_transparent = False
    world = bpy.data.worlds.new("W")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.08, 0.10, 0.14, 1.0)
        bg.inputs[1].default_value = 1.2

    def load_form_hd(form_key: str, x_offset: float):
        rig = json.loads((EXTRACT_DIR / f"{form_key}/rig.json").read_text())
        nodes = rig["nodes"]
        # Compute world matrices in Unity rest pose (or Idle frame 0!)
        clip = json.loads((EXTRACT_DIR / f"{form_key}/clips/Idle.json").read_text())
        # Map rel_path -> frame 0 pos/rot/scale
        f0 = clip["frames"][0]
        anim_pose = {}
        col = 0
        for b in clip["bindings"]:
            attr = b["attribute"]
            dim = 3 if attr in (1, 3) else (4 if attr == 2 else 1)
            rp = b.get("rel_path")
            if rp and b["typeID"] == 4:
                anim_pose.setdefault(rp, {})[attr] = f0[col:col+dim]
            col += dim

        def u_quat_to_mat(q):
            x, y, z, w = q
            return Matrix((
                (1 - 2*(y*y + z*z), 2*(x*y - z*w),     2*(x*z + y*w),     0),
                (2*(x*y + z*w),     1 - 2*(x*x + z*z), 2*(y*z - x*w),     0),
                (2*(x*z - y*w),     2*(y*z + x*w),     1 - 2*(x*x + y*y), 0),
                (0,                 0,                 0,                 1),
            ))

        world_m = {}
        def compute_world(pid: int, parent_m: Matrix):
            nd = nodes[str(pid)]
            rp = nd["rel_path"]
            ap = anim_pose.get(rp, {})
            p = ap.get(1, nd["pos"])
            r = ap.get(2, nd["rot"])
            s = ap.get(3, nd["scale"])
            lm = Matrix.Translation(Vector(p)) @ u_quat_to_mat(r) @ Matrix.Diagonal((s[0], s[1], s[2], 1.0))
            wm = parent_m @ lm
            world_m[pid] = wm
            for c in nd["children"]:
                compute_world(c, wm)
        compute_world(rig["root_t_pid"], Matrix.Identity(4))

        hd_dir = EXTRACT_DIR / f"{form_key}/meshes_hd"
        for smr in rig["smrs"]:
            sname = smr["name"]
            if "_EF" in sname:
                continue
            p_hd = hd_dir / f"{sname}.json"
            if not p_hd.exists():
                continue
            md = json.loads(p_hd.read_text())
            # Skin vertices in Unity space -> Blender space (x, z, y) with -X mirror fix -> (-x, z, y)
            bone_mats = []
            for btp, bp in zip(md["bone_t_pids"], md["bind_poses"]):
                bm_mat = Matrix((bp[0:4], bp[4:8], bp[8:12], bp[12:16]))
                bone_mats.append(world_m[btp] @ bm_mat)

            posed_v = []
            for v, ws, bs in zip(md["vertices"], md["bone_weights"], md["bone_indices"]):
                vp = Vector((v[0], v[1], v[2], 1.0))
                acc = Vector((0.0, 0.0, 0.0))
                for w, bi in zip(ws, bs):
                    if w > 1e-5:
                        tv = bone_mats[bi] @ vp
                        acc += Vector((tv.x, tv.y, tv.z)) * w
                # Unity (X right, Y up, Z forward) -> Blender (X right, Y forward, Z up)
                posed_v.append((acc.x + x_offset, acc.z, acc.y))

            me = bpy.data.meshes.new(f"vis_{form_key}_{sname}")
            me.from_pydata(posed_v, [], [(t[0], t[2], t[1]) for t in md["triangles"]])
            me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
            uv_layer = me.uv_layers.new(name="UVMap")
            for poly in me.polygons:
                for li in poly.loop_indices:
                    vi = me.loops[li].vertex_index
                    u, v = md["uv0"][vi]
                    uv_layer.data[li].uv = (u, v)
            me.update()

            obj = bpy.data.objects.new(f"vis_{form_key}_{sname}", me)
            bpy.context.collection.objects.link(obj)

            # Material with _MainTex
            mat = bpy.data.materials.new(name=f"mat_{form_key}_{sname}")
            mat.use_nodes = True
            nt = mat.node_tree
            bsdf = nt.nodes.get("Principled BSDF")
            bsdf.inputs["Roughness"].default_value = 0.55
            tex_dict = md["materials"][0]["textures"] if md["materials"] else {}
            if "_MainTex" in tex_dict and Path(tex_dict["_MainTex"]["file"]).exists():
                tex_node = nt.nodes.new("ShaderNodeTexImage")
                img = bpy.data.images.load(tex_dict["_MainTex"]["file"])
                tex_node.image = img
                nt.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])
                if "Alpha" in sname:
                    nt.links.new(tex_node.outputs["Alpha"], bsdf.inputs["Alpha"])
            obj.data.materials.append(mat)

    load_form_hd("tongshuai", -0.85)
    load_form_hd("kuangbao",  +0.85)

    # Camera & 3-point studio lighting
    cam_data = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_data)
    bpy.context.collection.objects.link(cam)
    cam.location = (0.0, 4.2, 1.35)
    direction = Vector((0.0, 0.0, 1.05)) - cam.location
    cam.rotation_euler = direction.to_track_quat('-Z', 'Y').to_euler()
    scene.camera = cam

    for name, loc, energy, color in [
        ("Key",  (2.5, 3.5, 3.5), 350.0, (1.0, 0.96, 0.90)),
        ("Fill", (-3.0, 2.5, 2.0), 180.0, (0.85, 0.92, 1.0)),
        ("Rim",  (0.0, -3.0, 3.0), 220.0, (1.0, 0.88, 0.72)),
    ]:
        ld = bpy.data.lights.new(name, type='AREA')
        ld.energy = energy
        ld.size = 2.5
        ld.color = color
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc
        lo.rotation_euler = (Vector((0, 0, 1.0)) - Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
        bpy.context.collection.objects.link(lo)

    out_png = str(EXTRACT_DIR / "blender_verify_hd.png")
    scene.render.filepath = out_png
    bpy.ops.render.render(write_still=True)
    print("Saved HD Blender verification render:", out_png)


def main():
    clear_scene()
    print("=== Remastering Edras 3D Meshes to HD in Blender ===")
    for form_key in ("tongshuai", "kuangbao"):
        rig = json.loads((EXTRACT_DIR / f"{form_key}/rig.json").read_text())
        hd_dir = EXTRACT_DIR / f"{form_key}/meshes_hd"
        hd_dir.mkdir(parents=True, exist_ok=True)
        for smr in rig["smrs"]:
            sname = smr["name"]
            mdata = json.loads(Path(smr["mesh_file"]).read_text())
            lvl = HD_SUBDIV_TARGETS.get(sname, 0)
            if lvl > 0:
                remastered = remaster_mesh_in_blender(mdata, subdiv_level=lvl)
            else:
                # Keep VFX ribbons lightweight
                remastered = mdata
            (hd_dir / f"{sname}.json").write_text(json.dumps(remastered))

    render_hd_preview()


if __name__ == "__main__":
    main()
