"""Morrow 3D 猫（高模写实重制）：按写实猫体型重建 CatRig（Deform 34 根 + Control 控制骨）

骨名 / 层级 / roll 约定沿用 petcat/rig_cat.py（前端与动作层依赖不改），仅按新体型重排骨位：
新猫胸厚、腿短、头大、尾巴短而上卷（+X 侧微弯），前爪朝前、后爪略靠前。

来源 / 口径：docs/specs/2026-12-29-cat-rig-checklist.md
  - 单位米、脸朝 −Y、+Z 向上、原点在四脚着地平面中心
  - 左 = −X（.L），右 = +X（.R）
  - 所有变形骨本地 X 轴对齐世界 X（绕本地 X = 俯仰屈伸）

用法：
  /Applications/Blender.app/Contents/MacOS/Blender --background --python tools/blender/petcat/rig_cat.py

产物：
  - tools/blender/petcat/cat-rig.blend       （干净骨架：Deform + Control + 约束 + IK 限位）
  - /tmp/catrig/preview_<view>.png           预览渲染（side / front34 / ik_test）
  - 自检断言全过才打印 RIG_OK；失败 exit 1 且不覆盖 blend
"""
import bpy
import bmesh
import math
import os
import sys
from mathutils import Vector, Matrix

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.environ.get("MORROW_REPO_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT_BLEND = os.path.join(REPO, "tools", "blender", "pethq", "cat-rig.blend")
PREV_DIR = "/tmp/pethq/rig"
D2R = math.pi / 180.0

# ---------------------------------------------------------------------------
# 骨骼表：(name, parent, connected, head, tail, deform)
# 名单与 docs/specs/2026-12-29-cat-rig-checklist.md 第 1 / 2 节逐字一致
# ---------------------------------------------------------------------------
CENTER = [
    ("root", None, False, (0, 0, 0), (0, 0.05, 0), False),
    ("ctrl_COG", "root", False, (0, 0.02, 0.105), (0, 0.06, 0.105), False),
    ("hips", "ctrl_COG", False, (0, 0.078, 0.132), (0, 0.040, 0.134), True),
    ("spine.01", "hips", True, (0, 0.040, 0.134), (0, 0.005, 0.136), True),
    ("spine.02", "spine.01", True, (0, 0.005, 0.136), (0, -0.030, 0.140), True),
    ("chest", "spine.02", True, (0, -0.030, 0.140), (0, -0.062, 0.148), True),
    ("neck", "chest", False, (0, -0.062, 0.152), (0, -0.084, 0.190), True),
    ("head", "neck", True, (0, -0.084, 0.190), (0, -0.128, 0.200), True),
    ("jaw", "head", False, (0, -0.102, 0.180), (0, -0.126, 0.164), True),
    ("tail.01", "hips", False, (0, 0.090, 0.136), (0.008, 0.103, 0.140), True),
    ("tail.02", "tail.01", True, (0.008, 0.103, 0.140), (0.016, 0.113, 0.142), True),
    ("tail.03", "tail.02", True, (0.016, 0.113, 0.142), (0.025, 0.121, 0.142), True),
    ("tail.04", "tail.03", True, (0.025, 0.121, 0.142), (0.034, 0.127, 0.140), True),
    ("tail.05", "tail.04", True, (0.034, 0.127, 0.140), (0.042, 0.132, 0.138), True),
]

# 左侧骨（x 为负），脚本自动镜像出 .R
LEFT = [
    ("ear.01.L", "head", False, (-0.022, -0.086, 0.226), (-0.030, -0.091, 0.246), True),
    ("ear.02.L", "ear.01.L", True, (-0.030, -0.091, 0.246), (-0.034, -0.096, 0.258), True),
    ("scapula.L", "chest", False, (-0.024, -0.028, 0.150), (-0.028, -0.033, 0.115), True),
    ("upperarm.L", "scapula.L", True, (-0.028, -0.033, 0.115), (-0.028, -0.030, 0.085), True),
    ("forearm.L", "upperarm.L", True, (-0.028, -0.030, 0.085), (-0.028, -0.052, 0.036), True),
    ("metacarpus.L", "forearm.L", True, (-0.028, -0.052, 0.036), (-0.028, -0.058, 0.016), True),
    ("toes_front.L", "metacarpus.L", True, (-0.028, -0.058, 0.016), (-0.028, -0.078, 0.007), True),
    ("thigh.L", "hips", False, (-0.028, 0.070, 0.118), (-0.028, 0.040, 0.082), True),
    ("shin.L", "thigh.L", True, (-0.028, 0.040, 0.082), (-0.028, 0.088, 0.048), True),
    ("metatarsus.L", "shin.L", True, (-0.028, 0.088, 0.048), (-0.028, 0.076, 0.016), True),
    ("toes_hind.L", "metatarsus.L", True, (-0.028, 0.076, 0.016), (-0.028, 0.056, 0.007), True),
]

# 控制骨（非变形）
CONTROLS_LEFT = [
    ("ctrl_paw_front.L", "root", (-0.028, -0.058, 0.016), (-0.028, -0.058, 0.046)),
    ("ctrl_paw_hind.L", "root", (-0.028, 0.076, 0.016), (-0.028, 0.076, 0.046)),
    ("ctrl_elbow_pole.L", "ctrl_COG", (-0.028, 0.055, 0.085), (-0.028, 0.055, 0.115)),
    ("ctrl_knee_pole.L", "ctrl_COG", (-0.028, -0.045, 0.075), (-0.028, -0.045, 0.105)),
]

# IK 限位（度，相对 rest；绕本地 X，正负号按本骨架 roll 推导：肘/膝 flexion = +X）
IK_LIMITS = {
    "upperarm": (-45.0, 45.0),    # 肩：前摆 + / 后摆 −
    "forearm": (-120.0, 0.0),     # 肘：只能向负 X 屈（实测）
    "metacarpus": (-65.0, 50.0),  # 腕
    "thigh": (-50.0, 45.0),       # 髋：前摆 − / 后伸 +
    "shin": (0.0, 120.0),         # 膝：只能向正 X 屈（实测）
    "metatarsus": (-45.0, 50.0),  # 跗
}

# 非 IK 可动骨头的 Limit Rotation（度，LOCAL）：(x_min, x_max, y_min, y_max, z_min, z_max)
LIMITS = {
    "neck": (-35, 45, -25, 25, -50, 50),
    "head": (-25, 30, -25, 25, -45, 45),
    "jaw": (-30, 10, 0, 0, 0, 0),
    "spine.01": (-10, 8, -6, 6, -8, 8),
    "spine.02": (-10, 8, -6, 6, -8, 8),
    "chest": (-8, 8, -6, 6, -8, 8),
    "toes_front": (-20, 45, 0, 0, 0, 0),
    "toes_hind": (-20, 40, 0, 0, 0, 0),
    "ear.01": (-25, 25, -15, 15, -20, 20),
    "ear.02": (-25, 25, -15, 15, -20, 20),
    "tail.01": (-35, 35, -30, 30, -45, 45),
    "tail.02": (-35, 35, -30, 30, -45, 45),
    "tail.03": (-35, 35, -30, 30, -45, 45),
    "tail.04": (-35, 35, -30, 30, -45, 45),
    "tail.05": (-35, 35, -30, 30, -45, 45),
}


def flip(v):
    return (-v[0], v[1], v[2])


def mirror_name(n):
    return n[:-2] + ".R" if n.endswith(".L") else n


# 新猫站姿左右不完全对称（前爪整体偏左、后爪偏右），腿/控爪骨按实际腿心 x 微调
FRONT = ("scapula", "upperarm", "forearm", "metacarpus", "toes_front", "ctrl_paw_front", "ctrl_elbow_pole")
HIND = ("thigh", "shin", "metatarsus", "toes_hind", "ctrl_paw_hind", "ctrl_knee_pole")


def side_dx(name):
    base = name[:-2] if name.endswith((".L", ".R")) else name
    if base.startswith(FRONT):
        return 0.0 if name.endswith(".L") else -0.011   # 右前腿 x 0.028 → 0.017
    if base.startswith(HIND):
        return 0.005 if name.endswith(".L") else 0.011   # 左后腿 → −0.023，右后腿 → +0.039
    return 0.0


def shifted(p, dx):
    return (p[0] + dx, p[1], p[2])


def all_bones():
    out = list(CENTER)
    for (n, p, c, h, t, d) in LEFT:
        dx = side_dx(n)
        out.append((n, p, c, shifted(h, dx), shifted(t, dx), d))
        rn = mirror_name(n)
        rdx = side_dx(rn)
        out.append((rn, mirror_name(p), c, shifted(flip(h), rdx), shifted(flip(t), rdx), d))
    for (n, p, h, t) in CONTROLS_LEFT:
        dx = side_dx(n)
        out.append((n, p, False, shifted(h, dx), shifted(t, dx), False))
        rn = mirror_name(n)
        rdx = side_dx(rn)
        out.append((rn, mirror_name(p), False, shifted(flip(h), rdx), shifted(flip(t), rdx), False))
    return out


# ---------------------------------------------------------------------------
# 建骨架
# ---------------------------------------------------------------------------
def build_armature():
    # 清空场景（后台新文件，幂等）
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scn = bpy.context.scene
    scn.render.fps = 30
    scn.unit_settings.system = "METRIC"
    scn.unit_settings.scale_length = 1.0

    arm = bpy.data.armatures.new("CatRig")
    rig = bpy.data.objects.new("CatRig", arm)
    scn.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    rig.show_in_front = True
    arm.display_type = "OCTAHEDRAL"

    bpy.ops.object.mode_set(mode="EDIT")
    table = all_bones()
    for (name, parent, conn, head, tail, deform) in table:
        eb = arm.edit_bones.new(name)
        eb.head = Vector(head)
        eb.tail = Vector(tail)
        eb.use_deform = deform
        if parent:
            eb.parent = arm.edit_bones[parent]
            eb.use_connect = conn

    # roll：本地 X 轴对齐世界 +X（绕本地 X 就是俯仰屈伸）
    wx = Vector((1.0, 0.0, 0.0))
    wy = Vector((0.0, 1.0, 0.0))
    for eb in arm.edit_bones:
        y = (eb.tail - eb.head).normalized()
        if eb.name.startswith("ear."):
            # 耳朵在 X-Z 平面外张（不在矢状面内），X 轴对不齐世界 X：改让本地 Z 朝 +Y（前后摆）
            z = (wy - y * wy.dot(y)).normalized()
            eb.align_roll(z)
            continue
        if abs(y.x) > 0.98:
            continue
        x = (wx - y * wx.dot(y)).normalized()
        z_des = x.cross(y).normalized()
        eb.align_roll(z_des)

    bpy.ops.object.mode_set(mode="OBJECT")

    # 骨骼分组（Blender 4.x bone collections，失败不致命）
    try:
        col_def = arm.collections.new("Deform")
        col_ctrl = arm.collections.new("Control")
        for b in arm.bones:
            (col_def if b.use_deform else col_ctrl).assign(b)
    except Exception as exc:  # pragma: no cover
        print("[warn] bone collections skipped:", exc)
    return rig, arm


def add_constraints(rig):
    pb = rig.pose.bones

    # hips 跟随 ctrl_COG 已由父子关系实现；root/ctrl 保持不动

    # ---- IK：前腿（metacarpus 为被约束骨，chain 3 = metacarpus + forearm + upperarm）
    for s in ("L", "R"):
        for (bone, tgt, pole, lim_key) in (
            ("metacarpus." + s, "ctrl_paw_front." + s, "ctrl_elbow_pole." + s, "metacarpus"),
            ("metatarsus." + s, "ctrl_paw_hind." + s, "ctrl_knee_pole." + s, "metatarsus"),
        ):
            c = pb[bone].constraints.new("IK")
            c.name = "IK"
            c.target = rig
            c.subtarget = tgt
            c.pole_target = rig
            c.pole_subtarget = pole
            c.chain_count = 3
            c.use_tail = True  # 效应器 = 被约束骨（掌/跖）的 Tail（球部）；目标 = 控制骨 Head（同一坐标）
            c.use_stretch = False
            c.iterations = 128
            c.pole_angle = 0.0

    # ---- IK 链骨头的 IK 限位（Blender IK 求解器认 pose bone 的 ik 限制）
    for base, (lo, hi) in IK_LIMITS.items():
        for s in ("L", "R"):
            name = base + "." + s
            if name not in pb:
                continue
            b = pb[name]
            b.lock_ik_y = True
            b.lock_ik_z = True
            b.use_ik_limit_x = True
            b.ik_min_x = lo * D2R
            b.ik_max_x = hi * D2R

    # ---- 非 IK 骨头的 Limit Rotation
    for base, (xlo, xhi, ylo, yhi, zlo, zhi) in LIMITS.items():
        if base in ("ear.01", "ear.02", "toes_front", "toes_hind"):
            names = [base + ".L", base + ".R"]
        else:
            names = [base]
        for name in names:
            if name not in pb:
                continue
            c = pb[name].constraints.new("LIMIT_ROTATION")
            c.name = "Limit"
            c.owner_space = "LOCAL"
            c.use_limit_x = True
            c.min_x = xlo * D2R
            c.max_x = xhi * D2R
            c.use_limit_y = True
            c.min_y = ylo * D2R
            c.max_y = yhi * D2R
            c.use_limit_z = True
            c.min_z = zlo * D2R
            c.max_z = zhi * D2R


# ---------------------------------------------------------------------------
# IK 极向量自调（找 pole_angle，让前肘朝后、后膝朝前）+ 自检
# ---------------------------------------------------------------------------
def reset_pose(rig):
    for b in rig.pose.bones:
        b.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def move_target(rig, bone_name, dz=0.0, dy=0.0, dx=0.0):
    b = rig.pose.bones[bone_name]
    m = b.matrix.copy()
    m.translation = m.translation + Vector((dx, dy, dz))
    b.matrix = m
    bpy.context.view_layer.update()


def knee_elbow_positions(rig, side):
    pb = rig.pose.bones
    return {
        "shoulder": pb["upperarm." + side].head.copy(),
        "elbow": pb["forearm." + side].head.copy(),
        "wrist": pb["metacarpus." + side].tail.copy(),
        "hip": pb["thigh." + side].head.copy(),
        "knee": pb["shin." + side].head.copy(),
        "hock": pb["metatarsus." + side].tail.copy(),
    }


def tune_pole_angles(rig, arm):
    """自动找 pole_angle：先 15° 粗扫 rest 偏差，再 ±10° 内 1° 精修；最后验证抬爪方向。"""
    pb = rig.pose.bones
    results = {}

    def rest_dev(chain_bones):
        bpy.context.view_layer.update()
        worst = 0.0
        for bn in chain_bones:
            worst = max(worst, (pb[bn].head - arm.bones[bn].head_local).length)
        return worst

    def find_rest_angle(c, chain_bones):
        """rest 姿态是 IK 的精确解：能让 rest 偏差最小的 pole_angle 就是对的平面朝向。"""
        scored = []
        for ang in range(-180, 180, 15):
            reset_pose(rig)
            c.pole_angle = ang * D2R
            scored.append((rest_dev(chain_bones), ang))
        scored.sort()
        coarse = scored[0][1]
        scored = []
        for ang in [coarse + d for d in range(-12, 13)]:
            reset_pose(rig)
            c.pole_angle = ang * D2R
            scored.append((rest_dev(chain_bones), ang))
        scored.sort()
        return scored[0][1]

    for s in ("L", "R"):
        chain_f = ["upperarm." + s, "forearm." + s, "metacarpus." + s]
        chain_h = ["thigh." + s, "shin." + s, "metatarsus." + s]

        # --- 前腿：rest 不应被极向量拧动；抬前爪（z +0.05, y −0.02），肘应朝后（+Y）
        c = pb["metacarpus." + s].constraints["IK"]
        ang = find_rest_angle(c, chain_f)
        c.pole_angle = ang * D2R
        reset_pose(rig)
        rd = rest_dev(chain_f)
        move_target(rig, "ctrl_paw_front." + s, dz=0.04, dy=-0.015)
        p = knee_elbow_positions(rig, s)
        tgt = rig.pose.bones["ctrl_paw_front." + s].head
        err = (p["wrist"] - tgt).length
        elbow_back = p["elbow"].y - p["shoulder"].y  # 越大越朝后
        ok = rd < 0.0015 and err < 0.004 and elbow_back > 0.007
        results[("front", s)] = (elbow_back, ang, err, elbow_back, ok, rd)

        # --- 后腿：抬后爪（z +0.05, y −0.02），膝应朝前（−Y）
        c = pb["metatarsus." + s].constraints["IK"]
        ang = find_rest_angle(c, chain_h)
        c.pole_angle = ang * D2R
        reset_pose(rig)
        rd = rest_dev(chain_h)
        move_target(rig, "ctrl_paw_hind." + s, dz=0.04, dy=-0.015)
        p = knee_elbow_positions(rig, s)
        tgt = rig.pose.bones["ctrl_paw_hind." + s].head
        err = (p["hock"] - tgt).length
        knee_front = p["hip"].y - p["knee"].y  # 越大越朝前
        ok = rd < 0.0015 and err < 0.004 and knee_front > 0.008
        results[("hind", s)] = (knee_front, ang, err, knee_front, ok, rd)

    reset_pose(rig)
    return results


def self_check(rig, arm, results):
    fails = []

    def check(ok, msg, detail=""):
        if not ok:
            fails.append(msg + ("：" + detail if detail else ""))
        print("[check] %s %s %s" % ("PASS" if ok else "FAIL", msg, detail))

    # 1) 骨骼数量 / 名单
    deform_names = sorted(b.name for b in arm.bones if b.use_deform)
    ctrl_names = sorted(b.name for b in arm.bones if not b.use_deform)
    check(len(deform_names) == 34, "deform 骨 34 根", "实际 %d：%s" % (len(deform_names), deform_names))
    check(not any(b.use_connect and (b.head_local - b.parent.tail_local).length > 1e-6
                  for b in arm.bones if b.parent and b.use_connect),
          "连通骨的 Head 都落在父骨 Tail 上")

    # 2) roll：所有 deform 骨本地 X ≈ 世界 +X
    worst = 0.0
    worst_bone = ""
    worst_tail = 0.0
    for b in arm.bones:
        if not b.use_deform or b.name.startswith("ear."):
            continue  # 耳朵在 X-Z 平面外张，单独处理
        xw = b.matrix_local.to_3x3().col[0].normalized()
        d = abs(xw.dot(Vector((1, 0, 0))))
        if b.name.startswith("tail."):
            # 新猫尾巴短且向 +X 上卷，骨方向本身带较大 X 分量，投影后 X 轴点积下限放宽
            worst_tail = min(worst_tail, d) if worst_tail else d
            continue
        if d < worst or worst == 0.0:
            worst = d
            worst_bone = b.name
    check(worst > 0.99, "全部 deform 骨（除耳/尾）本地 X 轴 ≈ 世界 +X（侧向微倾骨 ≥0.99）", "最差 %s %.4f" % (worst_bone, worst))
    check(worst_tail > 0.50, "尾巴 5 节本地 X 轴仍为世界 +X 的平面投影（新卷尾方向带 X 分量）", "%.4f" % worst_tail)

    # 3) 约束齐不齐
    pb = rig.pose.bones
    for s in ("L", "R"):
        for bone, tgt, pole, chain in (
            ("metacarpus." + s, "ctrl_paw_front." + s, "ctrl_elbow_pole." + s, 3),
            ("metatarsus." + s, "ctrl_paw_hind." + s, "ctrl_knee_pole." + s, 3),
        ):
            cs = [c for c in pb[bone].constraints if c.type == "IK"]
            ok = (len(cs) == 1 and cs[0].subtarget == tgt and cs[0].pole_subtarget == pole
                  and cs[0].chain_count == chain and cs[0].use_tail is True and cs[0].use_stretch is False)
            check(ok, "IK 约束 %s → %s" % (bone, tgt))
        sc = [c for c in pb["scapula." + s].constraints]
        check(len(sc) == 0, "肩胛 scalupa.%s 无约束（纯 FK，避免与 IK 形成依赖环）" % s)

    # 4) IK 限位 / Limit Rotation 存在性
    check(all(pb[k].use_ik_limit_x and pb[k].lock_ik_y and pb[k].lock_ik_z
              for k in ("upperarm.L", "forearm.L", "metacarpus.L", "thigh.L", "shin.L", "metatarsus.L")),
          "IK 链骨头都设了 IK 限位（X 可转、YZ 锁）")
    check(any(c.type == "LIMIT_ROTATION" for c in pb["neck"].constraints)
          and any(c.type == "LIMIT_ROTATION" for c in pb["tail.05"].constraints)
          and any(c.type == "LIMIT_ROTATION" for c in pb["spine.01"].constraints),
          "neck / spine / tail 有 Limit Rotation")

    # 5) 极向量实测结果
    for key, best in results.items():
        kind, s = key
        score, ang, err, side_val, ok, rd = best
        if kind == "front":
            check(ok, "前腿 IK %s：rest 不被拧动、抬爪肘朝后、目标到位" % s,
                  "pole_angle=%d° rest_dev=%.3fmm err=%.3fmm elbow_y-shoulder_y=%.1fmm"
                  % (ang, rd * 1000, err * 1000, side_val * 1000))
        else:
            check(ok, "后腿 IK %s：rest 不被拧动、抬爪膝朝前、目标到位" % s,
                  "pole_angle=%d° rest_dev=%.3fmm err=%.3fmm hip_y-knee_y=%.1fmm"
                  % (ang, rd * 1000, err * 1000, side_val * 1000))

    # 6) 静止状态脚底贴地（IK target head 与骨尾一致，rest z 应在 0.018 球心）
    rest_wrist = arm.bones["metacarpus.L"].tail_local
    rest_hock = arm.bones["metatarsus.L"].tail_local
    check(abs(rest_wrist.z - 0.016) < 1e-6 and abs(rest_hock.z - 0.016) < 1e-6,
          "rest 球部高度 z=0.016（四脚着地基准）")

    return fails


# ---------------------------------------------------------------------------
# 预览渲染（把骨架画成彩色细棒 + 关节球，不写进 blend）
# ---------------------------------------------------------------------------
COLORS = {
    "spine": (0.95, 0.65, 0.15),
    "head": (0.90, 0.25, 0.20),
    "ear": (0.95, 0.45, 0.60),
    "front": (0.15, 0.62, 0.62),
    "hind": (0.20, 0.40, 0.85),
    "tail": (0.58, 0.35, 0.85),
    "ctrl": (0.55, 0.55, 0.55),
}


def bone_group(name):
    if name.startswith("ctrl_") or name == "root":
        return "ctrl"
    if name.startswith("ear"):
        return "ear"
    if name.startswith("tail"):
        return "tail"
    if name.startswith(("scapula", "upperarm", "forearm", "metacarpus", "toes_front")):
        return "front"
    if name.startswith(("thigh", "shin", "metatarsus", "toes_hind")):
        return "hind"
    if name in ("head", "jaw", "neck"):
        return "head"
    return "spine"


def emat(name, rgb, strength=1.0):
    m = bpy.data.materials.get(name)
    if m:
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    em.inputs[1].default_value = strength
    nt.links.new(em.outputs[0], out.inputs[0])
    return m


def make_stick(col, p0, p1, r0, r1, mat, name):
    bm = bmesh.new()
    d = p1 - p0
    length = d.length
    if length < 1e-6:
        bm.free()
        return None
    bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=r0, radius2=r1, depth=length)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    ob.matrix_world = (Matrix.Translation((p0 + p1) / 2.0)
                       @ d.to_track_quat("Z", "Y").to_matrix().to_4x4())
    mesh.materials.append(mat)
    col.objects.link(ob)
    return ob


def make_sphere(col, p, r, mat, name):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=r)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    ob = bpy.data.objects.new(name, mesh)
    ob.location = p
    mesh.materials.append(mat)
    col.objects.link(ob)
    return ob


def build_preview_objects(scn, rig):
    col = bpy.data.collections.new("RigPreviewTmp")
    scn.collection.children.link(col)
    mats = {k: emat("RigPrev_" + k, v) for k, v in COLORS.items()}
    dg = bpy.context.evaluated_depsgraph_get()
    rig_eval = rig.evaluated_get(dg)
    mw = rig.matrix_world
    for pb in rig_eval.pose.bones:
        h = mw @ pb.head
        t = mw @ pb.tail
        g = bone_group(pb.name)
        is_ctrl = (g == "ctrl")
        r = 0.0022 if is_ctrl else 0.0040
        make_stick(col, h, t, r * 1.15, r * 0.85, mats[g], "pv_stick_" + pb.name)
        make_sphere(col, h, r * 1.35, mats[g], "pv_joint_" + pb.name)
    make_sphere(col, mw @ rig_eval.pose.bones["hips"].head, 0.0055, mats["spine"], "pv_hips")
    return col


def render_views(scn, rig, tag):
    os.makedirs(PREV_DIR, exist_ok=True)
    # world 亮灰底
    world = bpy.data.worlds.new("RigPrevWorld")
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (0.94, 0.94, 0.95, 1.0)
    bg.inputs[1].default_value = 1.0
    scn.world = world

    cam_data = bpy.data.cameras.new("RigPrevCam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("RigPrevCam", cam_data)
    scn.collection.objects.link(cam)
    scn.camera = cam

    scn.render.engine = "BLENDER_EEVEE"
    scn.render.resolution_x = 760
    scn.render.resolution_y = 620
    scn.render.resolution_percentage = 100
    scn.render.image_settings.file_format = "PNG"
    scn.render.film_transparent = False
    scn.view_settings.view_transform = "Standard"

    center = Vector((0.003, 0.0, 0.130))
    views = {
        "side": Vector((1.0, 0.0, 0.14)),
        "front34": Vector((0.55, -0.85, 0.34)),
        "top": Vector((0.0, -0.02, 1.0)),
    }
    for vname, offset in views.items():
        cam.location = center + offset.normalized() * 1.2
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        # 用正交尺度盖住整只猫：按世界点投影计算
        cam_data.ortho_scale = 0.40 if vname != "top" else 0.36
        path = os.path.join(PREV_DIR, "%s_%s.png" % (tag, vname))
        scn.render.filepath = path
        bpy.ops.render.render(write_still=True)
        print("[render] %s" % path)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    rig, arm = build_armature()
    add_constraints(rig)
    results = tune_pole_angles(rig, arm)

    fails = self_check(rig, arm, results)
    if fails:
        print("[result] 自检失败 %d 条：" % len(fails))
        for f in fails:
            print("   -", f)
        sys.exit(1)

    # 保存干净 blend（不含预览几何）；不产生 .blend1 备份
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    print("[save] %s" % OUT_BLEND)

    # 预览：rest 三视角 + IK 测试姿势（抬左前爪、左后爪）
    scn = bpy.context.scene
    col = build_preview_objects(scn, rig)
    render_views(scn, rig, "rest")
    # 抬爪测试姿势
    move_target(rig, "ctrl_paw_front.L", dz=0.04, dy=-0.015)
    move_target(rig, "ctrl_paw_hind.L", dz=0.04, dy=-0.015)
    for ob in list(col.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.collections.remove(col)
    col2 = build_preview_objects(scn, rig)
    render_views(scn, rig, "iktest")

    b = arm.bones["tail.05"]; e = arm.bones["ear.02.L"]
    n_def = sum(1 for x in arm.bones if x.use_deform)
    n_ctrl = len(arm.bones) - n_def
    print("[stats] deform=%d control=%d total=%d  tail.05 tail=(%.3f,%.3f,%.3f) ear.02.L tail=(%.3f,%.3f,%.3f)"
          % (n_def, n_ctrl, len(arm.bones), b.tail_local.x, b.tail_local.y, b.tail_local.z,
             e.tail_local.x, e.tail_local.y, e.tail_local.z))
    print("RIG_OK")


if __name__ == "__main__":
    main()