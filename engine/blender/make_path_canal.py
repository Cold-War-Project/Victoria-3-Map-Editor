"""Build a custom Victoria 3 canal 3D mesh along a planned route, reusing Kiel's materials.

Creates stone banks along both sides, a canal-water strip, and lock gates with keeper huts at
even spacing. Built around the route's centre so its map locator needs no rotation.
Blender x = map east, Blender y = map north (io_pdx_mesh swaps Blender y/z into game z/y).

Run:
    blender -b --python engine/blender/make_path_canal.py -- <kiel.mesh> <path.json> <out.mesh> [gates] [width] [name]
"""

import importlib
import json
import math
import sys


def canal_mesh_base(name):
    """Deterministic Paradox mesh-settings base name for any canal key."""
    stem = (name or "custom_canal").strip()
    if stem.startswith("m_"):
        stem = stem[2:]
    return f"m_{stem}"


def _load_pdx_mesh_addon():
    for mod_name in (
        "bl_ext.user_default.io_pdx_mesh.pdx_blender.blender_import_export",
        "io_pdx_mesh.pdx_blender.blender_import_export",
    ):
        try:
            return importlib.import_module(mod_name)
        except ImportError:
            continue
    print(
        "VIC3MAP_ERROR: MISSING_IO_PDX_MESH: Install the free IO PDX Mesh add-on in Blender "
        "(Edit -> Preferences -> Get Extensions / Add-ons) to export Victoria 3 .mesh files.",
        file=sys.stderr,
    )
    raise SystemExit(2)


def main():
    import bmesh
    import bpy

    pdx_io = _load_pdx_mesh_addon()
    if "--" not in sys.argv:
        print("VIC3MAP_ERROR: MISSING_ARGS: Expected '-- <kiel.mesh> <path.json> <out.mesh>'", file=sys.stderr)
        raise SystemExit(1)
    args = sys.argv[sys.argv.index("--") + 1 :]
    if len(args) < 3:
        print("VIC3MAP_ERROR: MISSING_ARGS: Expected <kiel.mesh> <path.json> <out.mesh>", file=sys.stderr)
        raise SystemExit(1)

    kiel, path_file, out = args[:3]
    gates = int(args[3]) if len(args) > 3 else 6
    width = float(args[4]) if len(args) > 4 else 1.6
    name = args[5] if len(args) > 5 else "custom_canal"
    base = canal_mesh_base(name)

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    pdx_io.import_meshfile(kiel)

    mats = {}
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            for mt in obj.data.materials:
                if "structure" in mt.name:
                    mats["stone"] = mt
                if "m_water" in mt.name:
                    mats["water"] = mt

    if "stone" not in mats or "water" not in mats:
        print(
            "VIC3MAP_ERROR: MISSING_KIEL_MATERIALS: Reference Kiel canal mesh did not contain "
            "expected 'structure' and 'm_water' materials.",
            file=sys.stderr,
        )
        raise SystemExit(3)

    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for mesh in list(bpy.data.meshes):
        bpy.data.meshes.remove(mesh)

    with open(path_file, encoding="utf-8") as f:
        pts = json.load(f)["points"]

    n = len(pts)
    tan, right, dist = [], [], [0.0]
    for i in range(n):
        a, b = pts[max(i - 1, 0)], pts[min(i + 1, n - 1)]
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy) or 1.0
        tan.append((dx / length, dy / length))
        right.append((dy / length, -dx / length))
        if i:
            dist.append(dist[-1] + math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]))

    def off(i, d):
        return (pts[i][0] + right[i][0] * d, pts[i][1] + right[i][1] * d)

    def strip(bm, d0, d1, z0, z1, uvl, scale):
        rows = []
        for i in range(n):
            (ax, ay), (bx, by) = off(i, d0), off(i, d1)
            rows.append([bm.verts.new(v) for v in ((ax, ay, z0), (ax, ay, z1), (bx, by, z1), (bx, by, z0))])
        for i in range(n - 1):
            r, s = rows[i], rows[i + 1]
            for k in range(3):
                face = bm.faces.new((r[k], s[k], s[k + 1], r[k + 1]))
                for lp in face.loops:
                    j = 0 if lp.vert in r else 1
                    kk = (r if j == 0 else s).index(lp.vert)
                    lp[uvl].uv = ((dist[i + j] * scale) % 1.0 * 0.25, (kk / 3.0) * 0.25)

    def block(bm, i, along0, along1, d0, d1, z0, z1, uvl):
        t, r, c = tan[i], right[i], pts[i]

        def pt(a, d):
            return (c[0] + t[0] * a + r[0] * d, c[1] + t[1] * a + r[1] * d)

        vs = [bm.verts.new((*pt(a, d), z)) for a in (along0, along1) for d in (d0, d1) for z in (z0, z1)]
        for q in ((0, 2, 6, 4), (1, 5, 7, 3), (0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6)):
            face = bm.faces.new([vs[k] for k in q])
            for lp, uv in zip(face.loops, ((0, 0), (0.25, 0), (0.25, 0.25), (0, 0.25)), strict=False):
                lp[uvl].uv = uv

    def finish(mesh_name, bm, mat):
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        me = bpy.data.meshes.new(mesh_name)
        bm.to_mesh(me)
        bm.free()
        ob = bpy.data.objects.new(mesh_name, me)
        bpy.context.collection.objects.link(ob)
        me.materials.append(mat)
        return ob

    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("map1")
    h = 0.3
    strip(bm, -width / 2 - 0.35, -width / 2, -0.15, h, uvl, 0.5)
    strip(bm, width / 2, width / 2 + 0.35, -0.15, h, uvl, 0.5)
    gate_at = [int(n * (k + 1) / (gates + 1)) for k in range(gates)]
    for i in gate_at:
        block(bm, i, -0.2, 0.2, -width / 2, width / 2, 0.0, h + 0.08, uvl)
        block(bm, i, -0.5, 0.5, width / 2 + 0.5, width / 2 + 1.3, -0.1, 0.65, uvl)
    finish(f"{base}_stone", bm, mats["stone"])

    bm = bmesh.new()
    uvl = bm.loops.layers.uv.new("map1")
    rows = [[bm.verts.new((*off(i, d), 0.06)) for d in (-width / 2, 0, width / 2)] for i in range(n)]
    for i in range(n - 1):
        for k in range(2):
            face = bm.faces.new((rows[i][k], rows[i + 1][k], rows[i + 1][k + 1], rows[i][k + 1]))
            for lp in face.loops:
                j = 0 if lp.vert in rows[i] else 1
                lp[uvl].uv = (dist[i + j] * 0.1 % 1.0, (rows[i + j].index(lp.vert)) * 0.5)
    finish(f"{base}_water", bm, mats["water"])

    pdx_io.export_meshfile(out, exp_skel=False, exp_locs=False)


if __name__ == "__main__":
    main()
