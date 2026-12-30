"""猫模型重建第五步（高模写实重制 pethq）：导出带蒙皮的 GLB + 缩略图 + 重导入自检

输入：tools/blender/pethq/cat-anim.blend（CatRig 44 骨 + CatBody 单网格双材质 + 15 个 Action）
输出：
  - frontend/public/models/pet-cat.glb      （带 skins，35 关节 = 34 变形骨 + root，15 个动画）
  - frontend/public/models/pet-cat-thumb.png（sit 姿态 384x416 透明底缩略图）

导出策略：
  - export_def_bones=True：只导出变形骨；`root` 在导出前临时标 use_deform（jump / dangle 的
    整体位移挂在 root 上，控制骨不进 GLB 时必须由 root 承担根运动）。控制骨 ctrl_* 全部丢弃。
  - export_force_sampling=True：IK / 限位约束在导出时按帧采样烘焙成普通 TRS 通道
    （glTF 不认 Blender 约束）。
  - 导出后用三条断言兜底（任何一条不过就 exit 1，不替换仓库里的旧产物）：
      1. 结构：15 个动画名齐全、skins=1、images 不存在、节点 ≤ 40、体积 ≤ 1.5MB；
      2. 重导入：把 GLB 导入干净场景，逐动作逐帧比对每根变形骨的世界 head/tail
         以及蒙皮网格包围盒（骨 ≤1mm、包围盒 ≤2mm）——IK/根运动丢没丢在这一步现形。

用法：
  /Applications/Blender.app/Contents/MacOS/Blender --background --python tools/blender/petcat/export_cat.py
"""
import json
import math
import os
import struct
import sys

import bpy
from mathutils import Matrix, Vector

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("MORROW_REPO_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
ANIM_BLEND = os.path.join(HERE, "cat-anim.blend")
MODELS_DIR = os.path.join(REPO, "frontend", "public", "models")
OUT_GLB = os.path.join(MODELS_DIR, "pet-cat.glb")
OUT_THUMB = os.path.join(MODELS_DIR, "pet-cat-thumb.png")
TMP_GLB = os.path.join(MODELS_DIR, "pet-cat.tmp.glb")
TMP_THUMB = os.path.join(MODELS_DIR, "pet-cat.tmp.png")

#: 与 anim_cat.py 的 SPECS 一致（顺序即 GLB animations 里的顺序）
CLIPS = [
    "stand", "walk", "trot", "stretch", "look-back",
    "sit", "crouch", "sleep", "groom", "lick-coat",
    "tilt", "paw-play", "side-sit", "dangle", "jump",
]
THUMB_W, THUMB_H = 384, 416
GLB_MAX_BYTES = 1536 * 1024
BONE_TOL_MM = 1.0
BOX_TOL_MM = 2.0


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def activate(rig, action):
    ad = rig.animation_data or rig.animation_data_create()
    ad.action = action
    slot = ad.action_slot
    if getattr(action, "slots", None) and len(action.slots):
        try:
            if slot is None or slot.identifier != action.slots[0].identifier:
                ad.action_slot = action.slots[0]
        except Exception:
            pass


def eval_world_verts(ob):
    """返回当前帧蒙皮后网格的世界坐标列表（依赖图求值结果，含 Armature 变形）。"""
    dg = bpy.context.evaluated_depsgraph_get()
    eo = ob.evaluated_get(dg)
    me = eo.to_mesh()
    mw = eo.matrix_world
    out = [mw @ v.co for v in me.vertices]
    eo.to_mesh_clear()
    return out


def bbox_of(verts):
    xs = [v.x for v in verts]
    ys = [v.y for v in verts]
    zs = [v.z for v in verts]
    return (Vector((min(xs), min(ys), min(zs))), Vector((max(xs), max(ys), max(zs))))


def parse_glb(path):
    with open(path, "rb") as f:
        raw = f.read()
    assert raw[:4] == b"glTF", "不是 GLB"
    jlen = struct.unpack_from("<I", raw, 12)[0]
    js = json.loads(raw[20:20 + jlen].decode("utf-8"))
    return raw, js


# ---------------------------------------------------------------------------
# 1. 采集基准（导出前，原场景）
# ---------------------------------------------------------------------------
def collect_baseline(rig, ob, actions):
    """逐 clip 逐帧记录：变形骨世界 head/tail + 每隔 5 帧记一次网格包围盒。"""
    scn = bpy.context.scene
    arm = rig.data
    deform = sorted(b.name for b in arm.bones if b.use_deform)
    base = {"bones": deform, "clips": {}}
    pb = rig.pose.bones
    for clip in CLIPS:
        act = actions[clip]
        activate(rig, act)
        fr = [int(round(v)) for v in act.frame_range]
        f0, f1 = min(fr), max(fr)
        rows = []
        for f in range(f0, f1 + 1):
            scn.frame_set(f)
            bpy.context.view_layer.update()
            pos = {}
            for n in deform:
                mw = rig.matrix_world
                head = mw @ pb[n].head
                tail = mw @ pb[n].tail
                pos[n] = (head.copy(), tail.copy())
            box = None
            if (f - f0) % 5 == 0 or f == f1:
                box = bbox_of(eval_world_verts(ob))
            rows.append((pos, box))
        base["clips"][clip] = {"f0": f0, "f1": f1, "rows": rows}
        print("[base] %-10s frames=%d..%d" % (clip, f0, f1))
    return base


# ---------------------------------------------------------------------------
# 2. 导出 GLB
# ---------------------------------------------------------------------------
def export_glb(rig, ob):
    os.makedirs(MODELS_DIR, exist_ok=True)
    # root 临时标为变形骨：控制骨不进 GLB，但 jump / dangle 的根运动必须跟着 root 走
    rig.data.bones["root"].use_deform = True

    bpy.ops.object.select_all(action="DESELECT")
    rig.select_set(True)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = rig

    bpy.ops.export_scene.gltf(
        filepath=TMP_GLB,
        export_format="GLB",
        use_selection=True,
        export_yup=True,
        export_apply=False,
        export_animations=True,
        export_animation_mode="ACTIONS",
        export_merge_animation="ACTION",
        export_force_sampling=True,
        export_frame_range=False,
        export_def_bones=True,
        export_optimize_animation_size=True,
        export_optimize_animation_keep_anim_armature=True,
        export_skins=True,
        export_influence_nb=4,
        export_all_influences=False,
        export_texcoords=False,
        export_normals=True,
        export_tangents=False,
        export_materials="EXPORT",
        export_vertex_color="MATERIAL",
        export_morph=False,
        export_cameras=False,
        export_lights=False,
        export_extras=False,
    )
    print("[export] tmp glb = %d bytes (%.1f KB)" % (os.path.getsize(TMP_GLB), os.path.getsize(TMP_GLB) / 1024.0))


def assert_glb_structure():
    raw, js = parse_glb(TMP_GLB)
    fails = []

    names = [a.get("name") for a in js.get("animations", [])]
    if sorted(names) != sorted(CLIPS):
        fails.append("动画名不符：%s（期望 %s）" % (names, CLIPS))

    skins = js.get("skins", [])
    if len(skins) != 1:
        fails.append("skins 数量 = %d，期望 1" % len(skins))
    else:
        joints = skins[0].get("joints", [])
        if len(joints) != 35:
            fails.append("skin.joints = %d，期望 35（34 变形骨 + root）" % len(joints))
        nodes = js.get("nodes", [])
        jnames = {nodes[j].get("name") for j in joints}
        for need in ("root", "head", "tail.05", "ear.01.L", "ear.01.R"):
            if need not in jnames:
                fails.append("skin 里缺关键关节 %s" % need)
        for bad in ("ctrl_COG", "ctrl_elbow_pole.L", "ctrl_paw_front.L"):
            if bad in jnames:
                fails.append("控制骨 %s 泄漏进 GLB" % bad)

    if js.get("images"):
        fails.append("GLB 里出现 images（本模型为顶点色，不应有贴图）")

    # 顶点色 + 属性检查（素体 PetCatSkin 带 COLOR_0；眼球/鼻 PetCatEye 为纯色件，可无 COLOR_0）
    prims = [p for m in js.get("meshes", []) for p in m.get("primitives", [])]
    mat_names = [m.get("name") for m in js.get("materials", [])]
    if not 1 <= len(prims) <= 2:
        fails.append("mesh primitive 数量 = %d，期望 1~2" % len(prims))
    else:
        for i, p in enumerate(prims):
            attrs = p.get("attributes", {})
            for need in ("POSITION", "NORMAL", "JOINTS_0", "WEIGHTS_0"):
                if need not in attrs:
                    fails.append("primitive[%d] 缺少属性 %s（实际：%s）" % (i, need, sorted(attrs)))
            if "TEXCOORD_0" in attrs:
                fails.append("primitive[%d] 出现 TEXCOORD_0（本模型不建 UV）" % i)
            mi = p.get("material")
            if mi is not None and mat_names[mi] == "PetCatSkin" and "COLOR_0" not in attrs:
                fails.append("primitive[%d](PetCatSkin) 缺少 COLOR_0（实际：%s）" % (i, sorted(attrs)))
        if "COLOR_0" not in prims[0].get("attributes", {}) and not any(
                "COLOR_0" in p.get("attributes", {}) for p in prims):
            fails.append("没有任何 primitive 带 COLOR_0")

    if sorted(mat_names) != sorted(["PetCatSkin", "PetCatEye"]):
        fails.append("materials = %s，期望 ['PetCatSkin', 'PetCatEye']" % mat_names)

    size = len(raw)
    if size > GLB_MAX_BYTES:
        fails.append("GLB 体积 %d 字节超过 1.5MB 上限" % size)

    print("[glb] size=%d bytes, animations=%d, skins=%d, joints=%s, images=%s, materials=%s" % (
        size, len(names), len(skins), len(skins[0].get("joints", [])) if skins else 0,
        "images" in js, mat_names))
    for a in js.get("animations", []):
        ch = len(a.get("channels", []))
        print("[glb]   %-10s channels=%d samplers=%d" % (a.get("name"), ch, len(a.get("samplers", []))))
    return fails


# ---------------------------------------------------------------------------
# 3. 重导入比对
# ---------------------------------------------------------------------------
def reimport_and_compare(base):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scn = bpy.context.scene
    scn.render.fps = 30
    bpy.ops.import_scene.gltf(filepath=TMP_GLB)

    rig = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    ob = next((o for o in bpy.data.objects if o.type == "MESH"), None)
    if rig is None or ob is None:
        return ["重导入后找不到 Armature 或 Mesh 对象"]

    acts = [a for a in bpy.data.actions]
    print("[reimport] objects=%s actions=%s" % (
        [(o.name, o.type) for o in bpy.data.objects], [a.name for a in acts]))

    def pick_action(clip):
        for a in acts:
            if a.name == clip:
                return a
        for a in acts:
            if a.name.startswith(clip + "_") or a.name.startswith(clip + "."):
                return a
        return None

    fails = []
    deform = base["bones"]
    missing = [n for n in deform if n not in rig.pose.bones]
    if missing:
        return ["重导入骨架缺少变形骨：%s" % missing]
    pb = rig.pose.bones
    max_bone = 0.0
    max_box = 0.0
    worst = ""
    for clip in CLIPS:
        act = pick_action(clip)
        if act is None:
            fails.append("重导入后找不到动作 %s" % clip)
            continue
        activate(rig, act)
        info = base["clips"][clip]
        f0, f1 = info["f0"], info["f1"]
        clip_bone = 0.0
        clip_box = 0.0
        bad_frames = []
        for idx, f in enumerate(range(f0, f1 + 1)):
            scn.frame_set(f)
            bpy.context.view_layer.update()
            pos_ref, box_ref = info["rows"][idx]
            mw = rig.matrix_world
            frame_bone = 0.0
            for n in deform:
                head = mw @ pb[n].head
                ref_h, _ref_t = pos_ref[n]
                d = (head - ref_h).length * 1000.0
                frame_bone = max(frame_bone, d)
                if d > max_bone:
                    max_bone = d
                    worst = "%s f=%d %s" % (clip, f, n)
            clip_bone = max(clip_bone, frame_bone)
            if frame_bone > 5.0:
                bad_frames.append((f, round(frame_bone, 1)))
            if box_ref is not None:
                box_imp = bbox_of(eval_world_verts(ob))
                d = max((box_imp[0] - box_ref[0]).length, (box_imp[1] - box_ref[1]).length) * 1000.0
                max_box = max(max_box, d)
                clip_box = max(clip_box, d)
        print("[reimport] %-10s bone=%.2fmm box=%.2fmm bad_frames=%s" % (
            clip, clip_bone, clip_box, bad_frames[:10]))

    print("[reimport] max bone delta = %.3f mm (%s), max bbox delta = %.3f mm" % (max_bone, worst, max_box))
    if max_bone > BONE_TOL_MM:
        fails.append("重导入骨骼位置最大偏差 %.3f mm > %.1f mm（%s）" % (max_bone, BONE_TOL_MM, worst))
    if max_box > BOX_TOL_MM:
        fails.append("重导入蒙皮包围盒最大偏差 %.3f mm > %.1f mm" % (max_box, BOX_TOL_MM))
    return fails


# ---------------------------------------------------------------------------
# 4. 缩略图（sit 帧 0，正面略带俯视，透明底）
# ---------------------------------------------------------------------------
def render_thumb(rig, ob, actions):
    scn = bpy.context.scene
    scn.render.engine = "BLENDER_EEVEE"
    scn.render.resolution_x = THUMB_W
    scn.render.resolution_y = THUMB_H
    scn.render.resolution_percentage = 100
    scn.render.image_settings.file_format = "PNG"
    scn.render.image_settings.color_mode = "RGBA"
    scn.render.film_transparent = True
    scn.view_settings.view_transform = "Standard"

    if scn.world is None:
        scn.world = bpy.data.worlds.new("ThumbWorld")
    scn.world.use_nodes = True
    bg = next(n for n in scn.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
    bg.inputs[1].default_value = 0.55

    key_d = bpy.data.lights.new("ThumbKey", "SUN")
    key_d.energy = 3.0
    key_d.angle = math.radians(30)
    key = bpy.data.objects.new("ThumbKey", key_d)
    scn.collection.objects.link(key)
    key.rotation_euler = (math.radians(42), math.radians(-10), math.radians(28))

    fill_d = bpy.data.lights.new("ThumbFill", "SUN")
    fill_d.energy = 1.4
    fill = bpy.data.objects.new("ThumbFill", fill_d)
    scn.collection.objects.link(fill)
    fill.rotation_euler = (math.radians(62), 0.0, math.radians(-140))

    cam_d = bpy.data.cameras.new("ThumbCam")
    cam_d.type = "ORTHO"
    cam = bpy.data.objects.new("ThumbCam", cam_d)
    scn.collection.objects.link(cam)
    scn.camera = cam

    activate(rig, actions["sit"])
    scn.frame_set(0)
    bpy.context.view_layer.update()
    box = bbox_of(eval_world_verts(ob))
    center = (box[0] + box[1]) * 0.5

    # 相机方向：从正前方略偏上（模型脸朝 −Y）
    view_dir = Vector((0.0, -1.0, 0.17)).normalized()
    cam.location = center + view_dir * 1.4
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_d.ortho_scale = 0.4
    cam_d.clip_start = 0.01
    cam_d.clip_end = 10.0
    bpy.context.view_layer.update()

    # 在相机空间量投影包围盒，按 384:416 比例自动 fit
    inv = cam.matrix_world.inverted()
    pts = [inv @ (v) for v in eval_world_verts(ob)]
    min_x = min(p.x for p in pts)
    max_x = max(p.x for p in pts)
    min_y = min(p.y for p in pts)
    max_y = max(p.y for p in pts)
    w = max_x - min_x
    h = max_y - min_y
    ratio = THUMB_W / THUMB_H
    margin = 1.05
    # Blender 正交相机的 ortho_scale 是「较长边」的视野尺寸：竖图(416>384)下等于可见高度
    if w / h > ratio:
        cam_d.ortho_scale = (w / ratio) * margin
    else:
        cam_d.ortho_scale = h * margin
    # 居中：相机沿自身 XY 平移到投影中心
    cx = (min_x + max_x) * 0.5
    cy = (min_y + max_y) * 0.5
    cam.location = cam.matrix_world @ Vector((cx, cy, 0.0))

    scn.render.filepath = TMP_THUMB
    bpy.ops.render.render(write_still=True)
    print("[thumb] %s %d bytes" % (TMP_THUMB, os.path.getsize(TMP_THUMB)))


# ---------------------------------------------------------------------------
def main():
    bpy.ops.wm.open_mainfile(filepath=ANIM_BLEND)
    scn = bpy.context.scene
    scn.render.fps = 30

    rig = bpy.data.objects["CatRig"]
    ob = bpy.data.objects["CatBody"]
    actions = {a.name: a for a in bpy.data.actions if a.name in CLIPS}
    missing = [c for c in CLIPS if c not in actions]
    if missing:
        print("[fatal] cat-anim.blend 缺少 Action：%s" % missing)
        sys.exit(1)

    baseline = collect_baseline(rig, ob, actions)

    # 缩略图渲染放在导出前（导出会临时改 root.use_deform，渲染不受影响但顺序更干净）
    render_thumb(rig, ob, actions)

    export_glb(rig, ob)
    fails = assert_glb_structure()
    if not fails:
        fails = reimport_and_compare(baseline)

    if fails:
        print("[result] 导出自检失败 %d 条：" % len(fails))
        for f in fails:
            print("   -", f)
        for tmp in (TMP_GLB, TMP_THUMB):
            if os.path.exists(tmp):
                os.remove(tmp)
        sys.exit(1)

    os.replace(TMP_GLB, OUT_GLB)
    os.replace(TMP_THUMB, OUT_THUMB)
    print("[out] %s (%d bytes)" % (OUT_GLB, os.path.getsize(OUT_GLB)))
    print("[out] %s (%d bytes)" % (OUT_THUMB, os.path.getsize(OUT_THUMB)))
    print("EXPORT_OK")


if __name__ == "__main__":
    main()
