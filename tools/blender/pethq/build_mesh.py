"""Morrow 3D 猫（高模写实重制）· 第 1 步：清理源网格 → 干净素体 + 珠眼/鼻 + 顶点色虎斑

源文件：tools/blender/pethq/src/cat-static.glb（Miora 生成的静态高模，几何毛刺/碎片壳）
口径沿用旧猫：
  - 单位米、脸朝 −Y、+Z 向上、原点在四脚着地平面中心
  - 左 = −X（.L），右 = +X（.R）
  - 身高对齐旧猫 0.2542m；无贴图、无 UV，虎斑靠顶点色 COLOR_0
  - 材质：PetCatSkin（读顶点色 Col）+ PetCatEye（亮黑珠眼）

把碎片壳先 Solidify 加厚 → 体素重建求并 → 外扩/内缩形态学闭运算补坑
→ 只留最大连通块 → 轻平滑 → 减面到约 10k 三角 → 加眼球/鼻子 → 刷顶点色。

产物：tools/blender/pethq/cat-body.blend
用法：
  /Applications/Blender.app/Contents/MacOS/Blender --background --python tools/blender/pethq/build_mesh.py
环境变量：
  PETHQ_NO_RENDER=1  跳过预览渲染
"""
import math
import os
import sys
import time

import bmesh
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("MORROW_REPO_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
SRC = os.path.join(HERE, "src", "cat-static.glb")
OUT_BLEND = os.path.join(HERE, "cat-body.blend")
PREV_DIR = "/tmp/pethq"

TARGET_HEIGHT = 0.2542
VOXEL = 0.0018
CLOSE = 0.006
TARGET_TRIS = 10000


def s2l(c):
    """sRGB(0..255) → 线性色（glTF COLOR_0 是线性空间）。"""
    def f(u):
        return u / 12.92 if u <= 0.04045 else ((u + 0.055) / 1.055) ** 2.4
    return (f(c[0] / 255.0), f(c[1] / 255.0), f(c[2] / 255.0))


FUR = s2l((154, 140, 122))
DARK = s2l((58, 49, 41))
WHITE = s2l((244, 239, 228))
PINK = s2l((198, 132, 120))
NOSE = s2l((180, 106, 100))
EYE = (0.03, 0.022, 0.018, 1.0)


def sstep(a, b, x):
    if a == b:
        return 1.0 if x >= b else 0.0
    t = max(0.0, min(1.0, (x - a) / (b - a)))
    return t * t * (3.0 - 2.0 * t)


def lerp(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def bake(ob, mod):
    """通过 depsgraph 烘焙 modifier（不依赖 bpy.ops / 活动对象上下文）。"""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
    ob.modifiers.clear()
    old = ob.data
    ob.data = me
    bpy.data.meshes.remove(old)
    me.name = "CatBody"


def add_voxel(ob, size):
    vr = ob.modifiers.new("Vox", "REMESH")
    vr.mode = "VOXEL"
    vr.voxel_size = size
    vr.adaptivity = 0.0
    vr.use_smooth_shade = True
    bake(ob, vr)


def add_displace(ob, strength):
    dp = ob.modifiers.new("Dp", "DISPLACE")
    dp.direction = "NORMAL"
    dp.strength = strength
    dp.mid_level = 0.0
    bake(ob, dp)


def load_and_normalize():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=SRC)
    ob = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
    ob.name = "CatBody"
    ob.data.name = "CatBody"
    pts = [ob.matrix_world @ v.co for v in ob.data.vertices]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    s = TARGET_HEIGHT / (mx.z - mn.z)
    cx = (mn.x + mx.x) * 0.5
    cy = (mn.y + mx.y) * 0.5
    bm = bmesh.new()
    bm.from_mesh(ob.data)
    for v in bm.verts:
        p = v.co
        v.co = Vector(((p.x - cx) * s, (p.y - cy) * s, (p.z - mn.z) * s))
    # 源网格是法线分裂的 "三角汤"：先按距离合并重复点
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.00025)
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(ob.data)
    bm.free()
    attr = ob.data.attributes.get("custom_normal")
    if attr:
        ob.data.attributes.remove(attr)
    return ob, s


def build_clean_body(ob):
    t0 = time.time()
    # 1) 碎片壳加厚成薄片实心，供体素求并
    so = ob.modifiers.new("Solid", "SOLIDIFY")
    so.thickness = 0.003
    so.offset = 0.0
    so.use_rim = True
    so.use_even_offset = False
    bake(ob, so)
    add_voxel(ob, VOXEL)
    # 2) 形态学闭运算：外扩填坑 → 体素并 → 内缩 → 体素并
    add_displace(ob, CLOSE)
    add_voxel(ob, VOXEL)
    add_displace(ob, -CLOSE)
    add_voxel(ob, VOXEL)
    # 3) 只保留最大连通块
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    parent = list(range(len(bm.verts)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for e in bm.edges:
        a = find(e.verts[0].index)
        b = find(e.verts[1].index)
        if a != b:
            parent[a] = b
    import collections
    cnt = collections.Counter(find(v.index) for v in bm.verts)
    big = cnt.most_common(1)[0][0]
    dead = [v for v in bm.verts if find(v.index) != big]
    if dead:
        bmesh.ops.delete(bm, geom=dead, context="VERTS")
    bm.to_mesh(me)
    bm.free()
    # 4) 平滑（保留体积）
    lp = ob.modifiers.new("Lap", "LAPLACIANSMOOTH")
    lp.lambda_factor = 0.6
    lp.lambda_border = 0.3
    lp.iterations = 3
    lp.use_volume_preserve = True
    bake(ob, lp)
    sm = ob.modifiers.new("Sm", "SMOOTH")
    sm.factor = 0.35
    sm.iterations = 2
    bake(ob, sm)
    # 5) 减面
    me = ob.data
    tri_before = sum(len(p.vertices) - 2 for p in me.polygons)
    dm = ob.modifiers.new("Dec", "DECIMATE")
    dm.decimate_type = "COLLAPSE"
    dm.ratio = min(1.0, float(TARGET_TRIS) / tri_before)
    bake(ob, dm)
    print("[mesh] clean body %d tris in %.1fs" % (sum(len(p.vertices) - 2 for p in ob.data.polygons), time.time() - t0))



def carve_gaps(ob):
    """切开左右腿之间的融合桥（recenter 后的最终坐标系）：前腿窄缝 + 后腿内侧缝。

    闭运算把两侧腿粘成一片，不切开的话走路/抬爪/坐下会把连接处拉成蹼。
    用布尔差集（EXACT 自动封口保持流形），切完补微洞并三角化。
    """
    boxes = [
        ("CutFront", (-0.016, -0.140, -0.005), (0.004, -0.020, 0.084)),
        ("CutHind", (0.000, 0.040, 0.036), (0.015, 0.103, 0.094)),
    ]
    for name, (x0, y0, z0), (x1, y1, z1) in boxes:
        cut_me = bpy.data.meshes.new(name)
        cbm = bmesh.new()
        bmesh.ops.create_cube(cbm, size=1.0)
        for v in cbm.verts:
            v.co = Vector((x0 + (v.co.x + 0.5) * (x1 - x0),
                           y0 + (v.co.y + 0.5) * (y1 - y0),
                           z0 + (v.co.z + 0.5) * (z1 - z0)))
        cbm.to_mesh(cut_me)
        cbm.free()
        cutter = bpy.data.objects.new(name, cut_me)
        bpy.context.scene.collection.objects.link(cutter)
        mod = ob.modifiers.new(name, "BOOLEAN")
        mod.operation = "DIFFERENCE"
        mod.solver = "EXACT"
        mod.object = cutter
        bake(ob, mod)
        bpy.data.objects.remove(cutter, do_unlink=True)
        bpy.data.meshes.remove(cut_me)
    cbm = bmesh.new()
    cbm.from_mesh(ob.data)
    for _ in range(3):
        b = [e for e in cbm.edges if len(e.link_faces) == 1]
        if not b:
            break
        res = bmesh.ops.holes_fill(cbm, edges=b, sides=0)
        if res.get("faces"):
            bmesh.ops.triangulate(cbm, faces=res["faces"])
    bmesh.ops.remove_doubles(cbm, verts=cbm.verts, dist=0.00012)
    loose = [e for e in cbm.edges if not e.link_faces]
    if loose:
        bmesh.ops.delete(cbm, geom=loose, context="EDGES")
    ng = [f for f in cbm.faces if len(f.verts) > 4]
    if ng:
        bmesh.ops.triangulate(cbm, faces=ng)
    bmesh.ops.recalc_face_normals(cbm, faces=cbm.faces)
    cbm.to_mesh(ob.data)
    cbm.free()
    print("[mesh] carved gaps tris:", sum(len(p.vertices) - 2 for p in ob.data.polygons))


def recenter(ob):
    """bbox 居中 + 脚底 z=0；再让躯干中线贴 x=0（骨架按 x=0 对称建）。"""
    me = ob.data
    pts = [v.co.copy() for v in me.vertices]
    mz = min(p.z for p in pts)
    cx = (min(p.x for p in pts) + max(p.x for p in pts)) * 0.5
    cy = (min(p.y for p in pts) + max(p.y for p in pts)) * 0.5
    for v in me.vertices:
        v.co.x -= cx
        v.co.y -= cy
        v.co.z -= mz
    me.update()
    torso_x = [v.co.x for v in me.vertices if -0.03 < v.co.y < 0.02 and 0.10 < v.co.z < 0.17]
    shift = sum(torso_x) / len(torso_x)
    for v in me.vertices:
        v.co.x -= shift
    me.update()
    pts = [v.co for v in me.vertices]
    print("[mesh] recenter shift %.4f bbox %s %s" % (
        shift,
        [round(min(p[i] for p in pts), 4) for i in range(3)],
        [round(max(p[i] for p in pts), 4) for i in range(3)],
    ))


def add_eyes_and_nose(ob):
    """眼睛按 9 分件眼球（part_1 右 +X / part_6 左 −X）相对静态源的坐标换算；
    鼻子放在口鼻区正中。"""
    me = ob.data
    head_x = sum(v.co.x for v in me.vertices if v.co.y < -0.08) / max(
        1, sum(1 for v in me.vertices if v.co.y < -0.08))
    mat_body = bpy.data.materials.new("PetCatSkin")
    mat_body.use_nodes = True
    mat_eye = bpy.data.materials.new("PetCatEye")
    mat_eye.use_nodes = True
    me.materials.clear()
    me.materials.append(mat_body)
    me.materials.append(mat_eye)

    bm = bmesh.new()
    bm.from_mesh(me)
    # 分件与静态 glb 同比例、沿深度差 0.0775（glTF y-up z 轴）；
    # 静态归一化时已乘 s 并减去 bbox 中心（raw cx=0.0106, cy=0.13895），再叠加 recenter 的 shift。
    # 这里直接用当前网格头部实际表面定位眼睛，避免依赖 recenter 的具体偏移：
    # 眼睛位置：由 9 分件眼球（part_1 右 +X / part_6 左 −X）换算到归一化坐标后
    # 相对头中心的偏移在实际网格上校准为 右 +0.0181 / 左 −0.0142，高度 z=0.2099
    eye_specs = [(head_x + 0.0181, 0.2099), (head_x - 0.0142, 0.2099)]
    rx, ry, rz = 0.0062, 0.0052, 0.0058
    for (ex, ez) in eye_specs:
        near = [v.co.y for v in me.vertices if abs(v.co.x - ex) < 0.006 and abs(v.co.z - ez) < 0.006]
        surf = min(near) if near else -0.118
        res = bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=1.0)
        vs = res["verts"]
        cen = Vector((ex, surf + 0.0012, ez))
        for v in vs:
            v.co = Vector((v.co.x * rx, v.co.y * ry, v.co.z * rz)) + cen
        for f in {f for v in vs for f in v.link_faces}:
            f.material_index = 1
        print("[face] eye x=%.4f z=%.4f surf_y=%.4f" % (ex, ez, surf))

    z_nose = 0.1885
    near = [v.co.y for v in me.vertices if abs(v.co.x - head_x) < 0.008 and abs(v.co.z - z_nose) < 0.008]
    nose_y = min(near) if near else -0.132
    res = bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=1.0)
    vs = res["verts"]
    cen = Vector((head_x, nose_y + 0.0017, z_nose))
    for v in vs:
        xx, yy, zz = v.co
        k = 1.0 - 0.35 * zz
        v.co = Vector((xx * 0.0042 * k, yy * 0.0022, zz * 0.0029)) + cen
    for f in {f for v in vs for f in v.link_faces}:
        f.material_index = 0
    bm.to_mesh(me)
    bm.free()
    me.update()
    for p in me.polygons:
        p.use_smooth = True
    print("[face] head_x=%.4f nose=(%.4f,%.4f,%.4f)" % (head_x, head_x, nose_y, z_nose))
    return mat_body, mat_eye, head_x, nose_y, z_nose


def paint(ob, mat_body, mat_eye, head_x, nose_y, z_nose):
    me = ob.data
    vnorm = {v.index: v.normal.copy() for v in me.vertices}
    nose_c = Vector((head_x, nose_y + 0.001, z_nose))
    nose_vs = {v.index for v in me.vertices
               if (v.co - nose_c).length < 0.009 and v.co.y < nose_y + 0.002}

    def color_at(p, n, vi):
        x, y, z = p.x, p.y, p.z
        hx = x - head_x
        if vi in nose_vs:
            return (NOSE[0], NOSE[1], NOSE[2], 1.0)
        w = 0.0
        # 口鼻白区
        m = ((1 - sstep(0.188, 0.204, z)) * (1 - sstep(0.150, 0.162, z))
             * (1 - sstep(0.017, 0.030, abs(hx))) * (1 - sstep(-0.095, -0.080, y)))
        w = max(w, m)
        # 胸兜（窄条，不盖前腿）
        c = (sstep(0.152, 0.130, z) * (1 - sstep(0.078, 0.060, z))
             * (1 - sstep(0.012, 0.026, abs(hx))) * (1 - sstep(-0.045, -0.028, y)))
        w = max(w, c)
        # 肚皮
        b = sstep(0.075, 0.060, z) * (1 - sstep(-0.025, -0.005, y)) * sstep(0.070, 0.085, y)
        b = max(b, 0.7 * (1 - sstep(0.030, 0.050, abs(hx))) * (1 - sstep(0.070, 0.085, z))
                * sstep(-0.010, 0.010, y) * sstep(0.090, 0.075, y))
        w = max(w, b)
        # 四只爪子
        w = max(w, 1 - sstep(0.030, 0.044, z))
        # 尾尖白
        wt = sstep(0.121, 0.132, y) * sstep(0.028, 0.040, x)
        w = max(w, 0.8 * wt)
        # 躯干竖向虎斑（沿 y 周期，越到腹侧越淡）
        st = 0.0
        if -0.055 < y < 0.115:
            phase = (y - 0.018 * (abs(x) / 0.05) ** 1.5 + 0.006 * math.sin(z * 70)) * (2 * math.pi / 0.044)
            band = sstep(0.60, 0.86, 0.5 + 0.5 * math.sin(phase))
            body_h = 1 - sstep(0.070, 0.048, z)
            st = max(st, band * body_h)
        # 四肢横纹
        if 0.030 < z < 0.135 and abs(hx) > 0.019:
            leg_band = sstep(0.52, 0.82, 0.5 + 0.5 * math.sin(z * (2 * math.pi / 0.034) + 0.9))
            st = max(st, leg_band * 0.95)
        # 尾巴环纹
        if y > 0.095:
            tb = 0.5 + 0.5 * math.sin((y * 0.75 + x * 0.66) * (2 * math.pi / 0.021))
            st = max(st, sstep(0.45, 0.80, tb))
        # 头部纹路
        if y < -0.060 and z > 0.150:
            top = sstep(0.224, 0.238, z)
            for off in (-0.015, 0.0, 0.015):
                st = max(st, top * (1 - sstep(0.0028, 0.0064, abs(hx - off)))
                         * (1 - sstep(-0.080, -0.066, y)) * sstep(-0.124, -0.108, y))
            st = max(st, (1 - sstep(0.0022, 0.0052, abs(hx))) * sstep(0.205, 0.214, z)
                     * (1 - sstep(0.232, 0.240, z)) * (1 - sstep(-0.086, -0.072, y))
                     * sstep(-0.125, -0.112, y))
            for zz in (0.194, 0.210):
                if abs(hx) > 0.024:
                    st = max(st, (1 - sstep(0.0032, 0.0062, abs(z - zz)))
                             * (1 - sstep(-0.072, -0.058, y)) * sstep(-0.120, -0.106, y))
            st = max(st, sstep(0.230, 0.244, z) * 0.9)
        inner = 0.0
        if z > 0.234 and abs(hx) > 0.018 and n.y < -0.15:
            inner = sstep(0.234, 0.244, z) * (1 - sstep(-0.15, -0.35, n.y))
        col = lerp(FUR, DARK, min(1.0, st * (1 - w)))
        col = lerp(col, WHITE, min(1.0, w))
        col = lerp(col, PINK, min(1.0, inner * 0.75) * (1 - w))
        return (col[0], col[1], col[2], 1.0)

    attr = me.color_attributes.new(name="Col", type="BYTE_COLOR", domain="CORNER")
    for poly in me.polygons:
        is_eye = poly.material_index == 1
        for li in poly.loop_indices:
            vi = me.loops[li].vertex_index
            attr.data[li].color = EYE if is_eye else color_at(me.vertices[vi].co, vnorm[vi], vi)
    nt = mat_body.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    vc = nt.nodes.new("ShaderNodeVertexColor")
    vc.layer_name = "Col"
    nt.links.new(vc.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = 0.78
    bsdf.inputs["Specular IOR Level"].default_value = 0.35
    nt2 = mat_eye.node_tree
    b2 = next(n for n in nt2.nodes if n.type == "BSDF_PRINCIPLED")
    b2.inputs["Base Color"].default_value = (0.02, 0.015, 0.012, 1.0)
    b2.inputs["Roughness"].default_value = 0.10
    b2.inputs["Specular IOR Level"].default_value = 0.9


def self_check(ob):
    me = ob.data
    tris = sum(len(p.vertices) - 2 for p in me.polygons)
    bm = bmesh.new()
    bm.from_mesh(me)
    islands = 0
    seen = set()
    for v in bm.verts:
        if v.index in seen:
            continue
        islands += 1
        stack = [v]
        while stack:
            cur = stack.pop()
            if cur.index in seen:
                continue
            seen.add(cur.index)
            for e in cur.link_edges:
                o = e.other_vert(cur)
                if o.index not in seen:
                    stack.append(o)
    bedges = [e for e in bm.edges if len(e.link_faces) == 1]
    boundary = len(bedges)
    nonman = sum(1 for e in bm.edges if len(e.link_faces) > 2)
    for e in bedges[:8]:
        m = (e.verts[0].co + e.verts[1].co) * 0.5
        print("[dbg] boundary edge at (%.4f,%.4f,%.4f)" % (m.x, m.y, m.z))
    bm.free()
    pts = [v.co for v in me.vertices]
    mn = [min(p[i] for p in pts) for i in range(3)]
    mx = [max(p[i] for p in pts) for i in range(3)]
    fails = []

    def check(ok, msg, detail=""):
        print("[check] %s %s %s" % ("PASS" if ok else "FAIL", msg, detail))
        if not ok:
            fails.append(msg)

    check(8000 <= tris <= 11500, "三角面 8k~11.5k", str(tris))
    check(3 <= islands <= 5, "连通块 4 个（身体 + 双眼 + 鼻子）", str(islands))
    check(boundary == 0, "无开放边界", str(boundary))
    check(nonman == 0, "无非流形边", str(nonman))
    check(abs(mx[2] - TARGET_HEIGHT) < 0.003, "身高对齐 0.2542", "%.4f" % mx[2])
    check(abs(mn[2]) < 0.002, "脚底贴地", "%.4f" % mn[2])
    check(len(me.materials) == 2 and me.materials[0].name == "PetCatSkin" and me.materials[1].name == "PetCatEye",
          "材质为 PetCatSkin + PetCatEye")
    col = me.color_attributes.get("Col")
    check(col is not None and len(col.data) == len(me.loops), "顶点色属性 Col 完整")
    check(len(bpy.data.images) == 0 and len(me.uv_layers) == 0, "无贴图/无 UV")
    if fails:
        print("[result] 自检失败 %d 条" % len(fails))
        sys.exit(1)
    print("[stats] verts=%d tris=%d bbox=%s..%s" % (len(me.vertices), tris, [round(v, 4) for v in mn], [round(v, 4) for v in mx]))


def render_previews(ob):
    if os.environ.get("PETHQ_NO_RENDER"):
        return
    os.makedirs(PREV_DIR, exist_ok=True)
    scn = bpy.context.scene
    scn.render.engine = "BLENDER_EEVEE"
    scn.render.resolution_x = 800
    scn.render.resolution_y = 800
    scn.view_settings.view_transform = "Standard"
    w = bpy.data.worlds.new("PrevWorld")
    scn.world = w
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs[0].default_value = (0.78, 0.80, 0.84, 1)
    w.node_tree.nodes["Background"].inputs[1].default_value = 0.7
    for nm, energy, rot in (("Key", 2.6, (52, -10, 38)), ("Fill", 0.9, (60, 25, -140))):
        sd = bpy.data.lights.new(nm, "SUN")
        sd.energy = energy
        o = bpy.data.objects.new(nm, sd)
        scn.collection.objects.link(o)
        o.rotation_euler = tuple(math.radians(a) for a in rot)
    cd = bpy.data.cameras.new("PrevCam")
    cd.type = "ORTHO"
    cd.ortho_scale = 0.30
    cam = bpy.data.objects.new("PrevCam", cd)
    scn.collection.objects.link(cam)
    scn.camera = cam
    center = Vector((0.0, 0.0, 0.1271))

    def shot(name, direction):
        d = Vector(direction).normalized()
        cam.location = center + d
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        scn.render.filepath = os.path.join(PREV_DIR, name)
        bpy.ops.render.render(write_still=True)

    for nm, d in (("body_34.png", (0.62, -0.78, 0.16)), ("body_side.png", (1, 0, 0.08)),
                  ("body_front.png", (0, -1, 0.10)), ("body_head.png", (0.35, -0.93, 0.14))):
        shot(nm, d)
    # 渲染临时对象不入库
    for nm in ("Key", "Fill", "PrevCam"):
        o = bpy.data.objects.get(nm)
        if o:
            bpy.data.objects.remove(o, do_unlink=True)


def main():
    t0 = time.time()
    ob, _ = load_and_normalize()
    build_clean_body(ob)
    recenter(ob)
    carve_gaps(ob)
    mat_body, mat_eye, head_x, nose_y, z_nose = add_eyes_and_nose(ob)
    paint(ob, mat_body, mat_eye, head_x, nose_y, z_nose)
    self_check(ob)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    print("[save] %s" % OUT_BLEND)
    render_previews(ob)
    print("[done] %.1fs" % (time.time() - t0))
    print("BODY_OK")


if __name__ == "__main__":
    main()