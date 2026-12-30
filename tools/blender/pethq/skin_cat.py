"""Morrow 3D 猫（高模写实重制）· 第 2 步：把干净猫网格绑到 CatRig

流程：打开 cat-rig.blend → 追加 cat-body.blend 里的 CatBody → 自动权重（bone heat）
→ 眼球/鼻子等小件固定绑到 head → 每顶点最多 4 影响 + 归一化 → 自检 → 存 cat-skin.blend
同时提供 eval_coords / stretch_stats 给动作层复用。

产物：tools/blender/pethq/cat-skin.blend
用法：
  /Applications/Blender.app/Contents/MacOS/Blender --background --python tools/blender/pethq/skin_cat.py
环境变量：PETHQ_NO_RENDER=1 跳过姿势预览渲染
"""
import collections
import math
import os
import sys

import bmesh
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("MORROW_REPO_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
RIG_BLEND = os.path.join(HERE, "cat-rig.blend")
BODY_BLEND = os.path.join(HERE, "cat-body.blend")
OUT_BLEND = os.path.join(HERE, "cat-skin.blend")
PREV_DIR = "/tmp/pethq"

MAX_INFLUENCES = 4


def eval_coords(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    coords = [v.co.copy() for v in me.vertices]
    ev.to_mesh_clear()
    return coords


def stretch_stats(rest, posed, edges):
    worst = 0.0
    worst_edge = None
    acc = 0.0
    cnt = 0
    for a, b in edges:
        l0 = (rest[a] - rest[b]).length
        if l0 < 0.0025:
            continue
        l1 = (posed[a] - posed[b]).length
        r = l1 / l0
        acc += r
        cnt += 1
        if r > worst:
            worst = r
            worst_edge = (a, b, l0, l1)
    return worst, (acc / max(1, cnt)), worst_edge


def islands_of(me):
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
    groups = collections.defaultdict(list)
    for v in bm.verts:
        groups[find(v.index)].append(v.index)
    bm.free()
    return sorted(groups.values(), key=len, reverse=True)


def apply_armature_auto(body, rig):
    bpy.ops.object.select_all(action="DESELECT")
    body.select_set(True)
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.parent_set(type="ARMATURE_AUTO")


def fix_side_weights(body):
    """左右腿串权修复：按“腿缝切口中线”平滑分侧。

    前腿缝切口 x∈[-0.016,0.004]（中线 -0.006），后腿缝 x∈[0,0.015]（中线 0.0075）。
    在切口宽度内按 smoothstep 把对侧腿骨权重平滑衰减到 0，切口侧壁得到纯单侧，
    缝顶横梁得到左右平滑过渡，避免硬切在切口边缘造成撕裂。
    """
    def smooth(a, b, x):
        if a == b:
            return 1.0 if x >= b else 0.0
        t = max(0.0, min(1.0, (x - a) / (b - a)))
        return t * t * (3.0 - 2.0 * t)

    groups = list(body.vertex_groups)
    for v in body.data.vertices:
        x, y, z = v.co
        if z > 0.12:
            continue
        if y < -0.01:
            mid, w = -0.006, 0.010
        elif y > 0.03:
            mid, w = 0.0075, 0.0075
        else:
            continue
        fR = smooth(mid - w, mid + w, x)   # 右侧权重比例
        fL = 1.0 - fR
        for g in groups:
            if g.name.endswith(".L"):
                fac = fL
            elif g.name.endswith(".R"):
                fac = fR
            else:
                continue
            try:
                wt = g.weight(v.index)
            except RuntimeError:
                continue
            if wt <= 0:
                continue
            if fac <= 1e-4:
                g.remove([v.index])
            elif fac < 0.999:
                g.add([v.index], wt * fac, "REPLACE")


def fix_accessory_weights(body, accessory_verts):
    """眼球/鼻子等独立小件整体绑 head=1。"""
    head = body.vertex_groups.get("head")
    if head is None:
        raise RuntimeError("缺少 head 顶点组")
    all_groups = [g for g in body.vertex_groups if g.name != "head"]
    for vi in accessory_verts:
        for g in all_groups:
            g.remove([vi])
        head.add([vi], 1.0, "REPLACE")


def _nearest_bone(body, rig, v):
    """零权重顶点兜底：取距离最近的变形骨（按顶点 x 侧别过滤对侧 .L/.R）。"""
    from mathutils import Vector
    best = None
    p = v.co
    for b in rig.data.bones:
        if not b.use_deform:
            continue
        if p.x >= 0 and b.name.endswith(".L"):
            continue
        if p.x < 0 and b.name.endswith(".R"):
            continue
        h, t = b.head_local, b.tail_local
        d = t - h
        u = max(0.0, min(1.0, (p - h).dot(d) / max(d.length_squared, 1e-9)))
        dist = (p - (h + d * u)).length
        if best is None or dist < best[0]:
            best = (dist, b.name)
    return best[1]


def clean_weights(body, rig=None):
    names = {g.index: g.name for g in body.vertex_groups}
    zero = 0
    max_inf = 0
    for v in body.data.vertices:
        gs = [(g.group, g.weight) for g in v.groups if g.weight > 1e-5]
        gs.sort(key=lambda t: t[1], reverse=True)
        if not gs and rig is not None:
            bn = _nearest_bone(body, rig, v)
            g = body.vertex_groups.get(bn) or body.vertex_groups.new(name=bn)
            g.add([v.index], 1.0, "REPLACE")
            gs = [(g.index, 1.0)]
        if not gs:
            zero += 1
            continue
        keep = gs[:MAX_INFLUENCES]
        drop = gs[MAX_INFLUENCES:]
        for gi, _ in drop:
            body.vertex_groups[gi].remove([v.index])
        tot = sum(w for _, w in keep)
        if tot <= 0:
            zero += 1
            continue
        for gi, w in keep:
            body.vertex_groups[gi].add([v.index], w / tot, "REPLACE")
        max_inf = max(max_inf, len(keep))
    return zero, max_inf


def self_check(body, rig):
    me = body.data
    fails = []

    def check(ok, msg, detail=""):
        print("[check] %s %s %s" % ("PASS" if ok else "FAIL", msg, detail))
        if not ok:
            fails.append(msg)

    deform = {b.name for b in rig.data.bones if b.use_deform}
    groups = {g.name for g in body.vertex_groups}
    check(groups <= deform | {"root"}, "顶点组都在变形骨名单内", "多余：%s" % sorted(groups - deform - {"root"}))
    mod = [m for m in body.modifiers if m.type == "ARMATURE"]
    check(len(mod) == 1 and mod[0].object == rig, "Armature 修改器指向 CatRig")
    zero = 0
    max_inf = 0
    bad_sum = 0
    used = set()
    for v in me.vertices:
        gs = [(g.group, g.weight) for g in v.groups if g.weight > 1e-5]
        if not gs:
            zero += 1
            continue
        max_inf = max(max_inf, len(gs))
        if abs(sum(w for _, w in gs) - 1.0) > 1e-3:
            bad_sum += 1
        for gi, _ in gs:
            used.add(body.vertex_groups[gi].name)
    check(zero == 0, "无零权重顶点", str(zero))
    check(bad_sum == 0, "权重归一化", str(bad_sum))
    check(max_inf <= MAX_INFLUENCES, "每顶点 ≤4 影响", str(max_inf))
    missing = sorted(deform - used)
    print("[info] 未被权重用到的变形骨：%s" % (missing or "无"))
    check(len(missing) <= 6, "绝大多数变形骨有绑定（允许细小骨无权重）", "%d 根未用" % len(missing))
    if fails:
        print("[result] 自检失败 %d 条" % len(fails))
        sys.exit(1)


def render_poses(body, rig):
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
    cd.ortho_scale = 0.32
    cam = bpy.data.objects.new("PrevCam", cd)
    scn.collection.objects.link(cam)
    scn.camera = cam
    center = Vector((0.003, 0.0, 0.128))

    def reset():
        for b in rig.pose.bones:
            b.rotation_mode = "XYZ"
            b.rotation_euler = (0.0, 0.0, 0.0)
            b.location = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()

    def move_world(name, dx=0.0, dy=0.0, dz=0.0):
        b = rig.pose.bones[name]
        r0 = b.bone.matrix_local.to_3x3()
        b.location = r0.inverted() @ Vector((dx, dy, dz))

    def rot(name, x=0.0, y=0.0, z=0.0):
        b = rig.pose.bones[name]
        b.rotation_mode = "XYZ"
        b.rotation_euler = (math.radians(x), math.radians(y), math.radians(z))

    def shot(name, direction=(0.62, -0.78, 0.16)):
        d = Vector(direction).normalized()
        cam.location = center + d
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.view_layer.update()
        scn.render.filepath = os.path.join(PREV_DIR, name)
        bpy.ops.render.render(write_still=True)

    reset()
    shot("skin_rest.png")

    # 抬左前爪 + 左后爪（测试 IK 屈曲）
    reset()
    move_world("ctrl_paw_front.L", dz=0.045, dy=-0.01)
    move_world("ctrl_paw_hind.L", dz=0.04, dy=-0.01)
    shot("skin_lift.png")
    shot("skin_lift_side.png", (1, 0, 0.08))

    # 转头 + 躯干转体 + 抬尾（测试颈/脊柱/尾）
    reset()
    rot("neck", x=-8, z=22)
    rot("head", x=4, z=18)
    rot("tail.01", z=18, x=8)
    rot("ctrl_COG", x=-12)
    shot("skin_turn.png")

    # 坐姿雏形（测试后腿折叠）
    reset()
    rot("ctrl_COG", x=-32)
    move_world("ctrl_COG", dy=-0.020, dz=-0.040)
    move_world("ctrl_paw_front.L", dy=0.0)
    move_world("ctrl_paw_front.R", dy=0.0)
    move_world("ctrl_paw_hind.L", dy=-0.048)
    move_world("ctrl_paw_hind.R", dy=-0.048)
    shot("skin_sit.png")
    shot("skin_sit_side.png", (1, 0, 0.08))
    reset()

    for nm in ("Key", "Fill", "PrevCam"):
        o = bpy.data.objects.get(nm)
        if o:
            bpy.data.objects.remove(o, do_unlink=True)


def main():
    bpy.ops.wm.open_mainfile(filepath=RIG_BLEND)
    rig = bpy.data.objects["CatRig"]
    with bpy.data.libraries.load(BODY_BLEND, link=False) as (src, dst):
        print("[info] body blend objects:", src.objects)
        dst.objects = [o for o in src.objects if o == "CatBody"]
    body = dst.objects[0]
    bpy.context.scene.collection.objects.link(body)
    if getattr(rig, "rigid_body_world", None):
        pass

    # 小件（眼球/鼻子）在大连通块之外
    islands = islands_of(body.data)
    print("[info] islands:", [len(x) for x in islands])
    accessory = [vi for isl in islands[1:] for vi in isl]

    apply_armature_auto(body, rig)
    fix_accessory_weights(body, accessory)
    fix_side_weights(body)
    zero, max_inf = clean_weights(body, rig)
    print("[weights] zero=%d max_inf=%d groups=%d" % (zero, max_inf, len(body.vertex_groups)))
    self_check(body, rig)

    # 保存（不含预览临时对象）
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    print("[save] %s" % OUT_BLEND)
    render_poses(body, rig)
    print("SKIN_OK")


if __name__ == "__main__":
    main()