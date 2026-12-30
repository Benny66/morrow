"""Morrow 3D 猫（高模写实重制）· 动作层（Actions）

在 pethq 的 cat-skin.blend（新体型骨架 + 蒙皮）之上，复用旧猫 15 个动作并按压短腿/厚胸/短卷尾重校常量。
动作名与帧数保持与旧版一致（前端 PET_MODEL_CLIPS 与 check-pet-motion 依赖）。
  - stand     待机循环 90 帧（3.0s）：呼吸起伏、身体微摆、头轻转、耳朵/尾巴行波
  - walk      四拍走路循环 48 帧（1.6s）：左后→左前→右后→右前，IK 爪轨迹贴地摆动
  - stretch   伸懒腰单次 72 帧（2.4s）：先低头预备，再前爪前伸、后腰抬起、弓背打哈欠
  - look-back 回头张望单次 72 帧（2.4s）：颈+头合计转约 76°，耳朵转向、尾巴甩向一侧

约定（沿用 rig_cat）：单位米、脸朝 -Y、+Z 上、30fps、左 .L = -X。
每个动作逐帧烘焙所有骨骼的 rotation_euler（外加控制骨 location），线性插值；
循环动作第 N 帧 == 第 0 帧，单次动作首尾都回到 rest。

运行：
  /Applications/Blender.app/Contents/MacOS/Blender --background --python tools/blender/petcat/anim_cat.py
环境变量 MORROW_ANIM_NO_RENDER=1 只跑自检与保存，不渲染预览帧。
"""
import math
import os
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import rig_cat as R  # noqa: E402
import skin_cat as S  # noqa: E402

REPO = os.environ.get("MORROW_REPO_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT_BLEND = os.path.join(REPO, "tools", "blender", "pethq", "cat-anim.blend")
PREV_DIR = "/tmp/pethq/anim"

FPS = 30
TAU = math.tau
D2R = math.pi / 180.0

# 需要烘焙 location 的控制骨（其余骨 location 恒为 0）
LOC_BONES = (
    "root",
    "ctrl_COG",
    "ctrl_paw_front.L",
    "ctrl_paw_front.R",
    "ctrl_paw_hind.L",
    "ctrl_paw_hind.R",
)

TAIL = ("tail.01", "tail.02", "tail.03", "tail.04", "tail.05")

# 动作时长（帧，含首尾重复帧；f=0..N）
STAND_N = 90
WALK_N = 48
STRETCH_N = 72
LOOK_N = 72


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def clamp01(x):
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def smooth(x):
    x = clamp01(x)
    return x * x * (3.0 - 2.0 * x)


def clear_pose(rig):
    """把所有 pose 骨清零（不触发 depsgraph 更新，烘焙时更快）。"""
    for b in rig.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.location = (0.0, 0.0, 0.0)


def rot(rig, name, x=0.0, y=0.0, z=0.0):
    """设置骨骼本地 XYZ 欧拉角（度）。"""
    b = rig.pose.bones[name]
    b.rotation_mode = "XYZ"
    b.rotation_euler = (x * D2R, y * D2R, z * D2R)


def move_world(rig, name, dx=0.0, dy=0.0, dz=0.0):
    """把控制骨按世界坐标位移（仅对父级不动的 ctrl 骨成立）。"""
    b = rig.pose.bones[name]
    r0 = b.bone.matrix_local.to_3x3()
    b.location = r0.inverted() @ Vector((dx, dy, dz))


def rest_head(rig, name):
    return rig.data.bones[name].head_local.copy()


# ---------------------------------------------------------------------------
# 动作一：stand 待机
# ---------------------------------------------------------------------------
def pose_stand(rig, f, N):
    t = f / N
    tp = TAU * t
    br = math.sin(2.0 * tp)        # 呼吸：90 帧 2 次
    sw = math.sin(tp)              # 重心轻摆：1 次
    move_world(rig, "ctrl_COG", dx=0.0008 * sw, dz=0.0012 * br)
    rot(rig, "ctrl_COG", x=0.25 * math.sin(2.0 * tp + 0.6), z=1.0 * math.sin(tp + 0.3))
    rot(rig, "spine.01", x=0.8 * br)
    rot(rig, "spine.02", x=0.6 * math.sin(2.0 * tp - 0.3))
    rot(rig, "chest", x=1.2 * math.sin(2.0 * tp - 0.5), z=-0.8 * sw)
    rot(rig, "neck", x=1.2 * math.sin(2.0 * tp + 0.4), z=4.0 * math.sin(tp + 0.2))
    rot(rig, "head", x=-1.4 * math.sin(2.0 * tp + 0.4), y=2.0 * math.sin(tp + 0.9), z=5.5 * math.sin(tp + 0.5))
    # 耳朵：双频小幅抖动，左右错相
    rot(rig, "ear.01.L", x=3.0 * math.sin(2.0 * tp + 0.3), z=2.0 * math.sin(tp + 1.2))
    rot(rig, "ear.01.R", x=3.0 * math.sin(2.0 * tp + 1.1), z=-2.0 * math.sin(tp + 0.6))
    rot(rig, "ear.02.L", x=1.8 * math.sin(2.0 * tp - 0.1), z=1.0 * math.sin(tp + 1.0))
    rot(rig, "ear.02.R", x=1.8 * math.sin(2.0 * tp + 0.7), z=-1.0 * math.sin(tp + 0.4))
    # 尾巴：从根到尾逐节滞后的行波
    amps = (6.0, 8.0, 10.0, 11.0, 12.0)
    lags = (0.0, 0.55, 1.10, 1.65, 2.20)
    xa = (2.0, 3.0, 3.0, 4.0, 4.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=xa[i] * math.sin(2.0 * tp - 0.5 * i), z=amps[i] * math.sin(tp - lags[i]))


# ---------------------------------------------------------------------------
# 动作二：walk 四拍走路
# ---------------------------------------------------------------------------
WALK_DUTY = 0.62
FRONT_STRIDE = 0.036       # 前爪一个周期的总步幅（新猫腿短、步幅缩小）
HIND_STRIDE = 0.040
FRONT_LIFT = 0.020
HIND_LIFT = 0.022
FRONT_Y_OFFSET = 0.003     # 前爪落点整体后移：前腿接近伸直，向前留余量
# 侧对步序（lateral sequence）：左后→左前→右后→右前
PAW_PHASE = (
    ("ctrl_paw_hind.L", 0.00, HIND_STRIDE, HIND_LIFT, "hind", "L"),
    ("ctrl_paw_front.L", 0.25, FRONT_STRIDE, FRONT_LIFT, "front", "L"),
    ("ctrl_paw_hind.R", 0.50, HIND_STRIDE, HIND_LIFT, "hind", "R"),
    ("ctrl_paw_front.R", 0.75, FRONT_STRIDE, FRONT_LIFT, "front", "R"),
)


def foot_cycle(u, stride, lift, duty=WALK_DUTY):
    """返回 (f, dz)：f>0 为向前（-Y），dz 为离地高度。u 以 0..1 周期取模。"""
    u = u % 1.0
    if u < duty:
        k = u / duty
        return 0.5 * stride - stride * k, 0.0
    v = (u - duty) / (1.0 - duty)
    sv = smooth(v)
    f = -0.5 * stride + stride * sv
    dz = lift * math.sin(math.pi * v) ** 0.85
    return f, dz


def pose_walk(rig, f, N):
    t = (f % N) / N
    tp = TAU * t
    # 四只爪的 IK 轨迹
    for ctrl, p, stride, lift, kind, side in PAW_PHASE:
        fwd, dz = foot_cycle(t - p, stride, lift)
        move_world(rig, ctrl, dy=-fwd + (FRONT_Y_OFFSET if kind == "front" else 0.0), dz=dz)
        # 摆动相脚趾微垂（先落地前略收），支撑相贴平
        u = (t - p) % 1.0
        if u >= WALK_DUTY:
            v = (u - WALK_DUTY) / (1.0 - WALK_DUTY)
            toe_deg = (10.0 if kind == "front" else 8.0) * math.sin(math.pi * v)
            rot(rig, ("toes_front." if kind == "front" else "toes_hind.") + side, x=toe_deg)
    # 重心：每步一次上下颠、一个周期一次左右换重心；两拍一次俯仰
    move_world(rig, "ctrl_COG", dx=0.0028 * math.sin(tp + 0.785), dz=-0.0035 + 0.0018 * math.sin(2.0 * tp + 0.9))
    rot(rig, "ctrl_COG", x=0.9 * math.sin(2.0 * tp + 0.9), z=2.0 * math.sin(tp + 0.3))
    # 脊柱：左右扭动的行波
    rot(rig, "spine.01", x=0.8 * math.sin(2.0 * tp + 0.4), z=3.0 * math.sin(tp))
    rot(rig, "spine.02", x=0.6 * math.sin(2.0 * tp - 0.2), z=2.0 * math.sin(tp - 0.45))
    rot(rig, "chest", x=1.0 * math.sin(2.0 * tp + 0.2), z=-2.5 * math.sin(tp - 0.9))
    # 头颈反向稳住视线
    rot(rig, "neck", x=-2.2 * math.sin(2.0 * tp + 0.9), z=-1.0 * math.sin(tp - 1.2))
    rot(rig, "head", x=1.8 * math.sin(2.0 * tp + 0.9), y=1.2 * math.sin(tp + 0.2), z=-2.0 * math.sin(tp + 0.3))
    # 耳朵随步弹
    rot(rig, "ear.01.L", x=3.0 * math.sin(2.0 * tp - 0.6), z=1.5 * math.sin(tp))
    rot(rig, "ear.01.R", x=3.0 * math.sin(2.0 * tp - 0.35), z=-1.5 * math.sin(tp + 0.2))
    rot(rig, "ear.02.L", x=2.0 * math.sin(2.0 * tp - 1.0))
    rot(rig, "ear.02.R", x=2.0 * math.sin(2.0 * tp - 0.75))
    # 尾巴：跟随甩动
    za = (5.0, 7.0, 8.0, 9.0, 10.0)
    xa = (2.0, 2.0, 3.0, 3.0, 4.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=xa[i] * math.sin(2.0 * tp - 0.55 * i), z=za[i] * math.sin(tp - 0.55 * i + 0.9))
    # 肩胛骨手动跟随前肢约 35%（scapula 无约束，纯 FK）
    for side, p in (("L", 0.25), ("R", 0.75)):
        fwd, _dz = foot_cycle(t - p, FRONT_STRIDE, FRONT_LIFT)
        pitch = 18.0 * (fwd / (FRONT_STRIDE * 0.5))
        rot(rig, "scapula." + side, x=-0.25 * pitch)


# ---------------------------------------------------------------------------
# 动作三：stretch 伸懒腰（单次）
# ---------------------------------------------------------------------------
STRETCH_IN = 24
STRETCH_HOLD_END = 46


def stretch_env(f, N):
    if f <= 0 or f >= N:
        return 0.0
    if f < STRETCH_IN:
        return smooth(f / STRETCH_IN)
    if f <= STRETCH_HOLD_END:
        return 1.0
    return 1.0 - smooth((f - STRETCH_HOLD_END) / (N - STRETCH_HOLD_END))


def pose_stretch(rig, f, N):
    s = stretch_env(f, N)
    ant = math.sin(math.pi * clamp01(f / 20.0)) if f < 20 else 0.0   # 起势低头预备
    w = TAU * (f - 24) / 26.0                                        # 保持段尾巴轻摆
    # 重心：绕 ctrl_COG 本地 X +7° → 后腰抬起、前胸压低
    rot(rig, "ctrl_COG", x=7.0 * s)
    # 前爪前伸 46mm（两爪同步）
    move_world(rig, "ctrl_paw_front.L", dy=-0.040 * s)
    move_world(rig, "ctrl_paw_front.R", dy=-0.040 * s)
    # 脊柱三节轻压 +0.8°（−X 会抬胸顶到前肢伸直极限，实测前爪够不到目标 7.1mm）
    rot(rig, "spine.01", x=0.8 * s)
    rot(rig, "spine.02", x=0.8 * s)
    rot(rig, "chest", x=0.8 * s)
    # 颈前探、头微抬；预备时头先低下去
    rot(rig, "neck", x=16.0 * s + 4.0 * ant)
    rot(rig, "head", x=-12.0 * s + 6.0 * ant)
    rot(rig, "jaw", x=8.0 * s)                                       # 打哈欠
    # 尾巴上翘，保持段尾尖轻甩
    rot(rig, "tail.01", x=10.0 * s)
    rot(rig, "tail.02", x=6.0 * s, z=3.0 * s * math.sin(w - 0.3))
    rot(rig, "tail.03", x=4.0 * s, z=6.0 * s * math.sin(w))
    rot(rig, "tail.04", x=2.0 * s, z=8.0 * s * math.sin(w - 0.5))
    rot(rig, "tail.05", x=2.0 * s, z=10.0 * s * math.sin(w - 1.0))
    # 耳朵略向后压
    rot(rig, "ear.01.L", x=5.0 * s)
    rot(rig, "ear.01.R", x=5.0 * s)


# ---------------------------------------------------------------------------
# 动作四：look-back 回头张望（单次）
# ---------------------------------------------------------------------------
LOOK_IN = 20
LOOK_HOLD_END = 50


def look_env(f, N):
    if f <= 0 or f >= N:
        return 0.0
    if f < LOOK_IN:
        return smooth(f / LOOK_IN)
    if f <= LOOK_HOLD_END:
        return 1.0
    return 1.0 - smooth((f - LOOK_HOLD_END) / (N - LOOK_HOLD_END))


def pose_lookback(rig, f, N):
    s = look_env(f, N)
    micro = math.sin(TAU * (f - LOOK_IN) / 30.0) if LOOK_IN <= f <= LOOK_HOLD_END else 0.0
    # 躯干先微微拧一点，颈 + 头合计约 76° 回头（朝左 = +Z）
    rot(rig, "spine.01", z=2.0 * s)
    rot(rig, "spine.02", z=3.0 * s)
    rot(rig, "chest", z=3.0 * s)
    rot(rig, "neck", x=-4.0 * s, z=42.0 * s)
    rot(rig, "head", x=-3.0 * s, y=3.0 * s, z=34.0 * s + 2.5 * micro)
    # 耳朵转向：左耳前倾、右耳后压
    rot(rig, "ear.01.L", x=-12.0 * s, z=4.0 * s)
    rot(rig, "ear.01.R", x=6.0 * s)
    rot(rig, "ear.02.L", x=-6.0 * s)
    rot(rig, "ear.02.R", x=3.0 * s)
    # 尾巴甩向另一侧平衡
    za = (-14.0, -18.0, -20.0, -16.0, -12.0)
    wave = 3.0 * math.sin(TAU * (f / N))
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=3.0 * s, z=(za[i] + wave) * s)



# ---------------------------------------------------------------------------
# 动作五：trot 小跑（对角两步）
# ---------------------------------------------------------------------------
TROT_N = 24
TROT_DUTY = 0.45
TROT_PHASE = (
    ("ctrl_paw_front.L", 0.00, FRONT_STRIDE, 0.026, "front", "L"),
    ("ctrl_paw_hind.R", 0.00, HIND_STRIDE, 0.026, "hind", "R"),
    ("ctrl_paw_front.R", 0.50, FRONT_STRIDE, 0.026, "front", "R"),
    ("ctrl_paw_hind.L", 0.50, HIND_STRIDE, 0.026, "hind", "L"),
)


def pose_trot(rig, f, N):
    t = (f % N) / N
    tp = TAU * t
    for ctrl, p, stride, lift, kind, side in TROT_PHASE:
        fwd, dz = foot_cycle(t - p, stride, lift, duty=TROT_DUTY)
        move_world(rig, ctrl, dy=-fwd + (FRONT_Y_OFFSET if kind == "front" else 0.0), dz=dz)
        u = (t - p) % 1.0
        if u >= TROT_DUTY:
            v = (u - TROT_DUTY) / (1.0 - TROT_DUTY)
            toe_deg = (12.0 if kind == "front" else 9.0) * math.sin(math.pi * v)
            rot(rig, ("toes_front." if kind == "front" else "toes_hind.") + side, x=toe_deg)
    # 对角两步：每步一次弹跳，重心略压低留伸直余量
    move_world(rig, "ctrl_COG", dx=0.0018 * math.sin(tp), dz=-0.005 + 0.0045 * math.sin(2.0 * tp + 0.6))
    rot(rig, "ctrl_COG", x=1.2 * math.sin(2.0 * tp + 0.6), z=1.5 * math.sin(tp + 0.3))
    rot(rig, "spine.01", x=0.8 * math.sin(2.0 * tp + 0.2), z=1.5 * math.sin(tp))
    rot(rig, "spine.02", x=0.8 * math.sin(2.0 * tp - 0.2), z=1.2 * math.sin(tp - 0.4))
    rot(rig, "chest", x=1.2 * math.sin(2.0 * tp), z=-1.5 * math.sin(tp - 0.8))
    rot(rig, "neck", x=-2.5 * math.sin(2.0 * tp + 0.6), z=1.0 * math.sin(tp + 0.5))
    rot(rig, "head", x=2.0 * math.sin(2.0 * tp + 0.6), y=0.8 * math.sin(tp), z=1.5 * math.sin(tp + 0.2))
    rot(rig, "ear.01.L", x=5.0 * math.sin(2.0 * tp - 0.5), z=1.0 * math.sin(tp))
    rot(rig, "ear.01.R", x=5.0 * math.sin(2.0 * tp - 0.25), z=-1.0 * math.sin(tp + 0.2))
    rot(rig, "ear.02.L", x=3.0 * math.sin(2.0 * tp - 0.9))
    rot(rig, "ear.02.R", x=3.0 * math.sin(2.0 * tp - 0.65))
    za = (6.0, 8.0, 9.0, 10.0, 11.0)
    xa = (3.0, 4.0, 5.0, 5.0, 6.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=xa[i] * math.sin(2.0 * tp - 0.5 * i) + 2.0, z=za[i] * math.sin(tp - 0.5 * i))
    for side, p in (("L", 0.0), ("R", 0.5)):
        fwd, _dz = foot_cycle(t - p, FRONT_STRIDE, 0.026, duty=TROT_DUTY)
        pitch = 18.0 * (fwd / (FRONT_STRIDE * 0.5))
        rot(rig, "scapula." + side, x=-0.25 * pitch)


# ---------------------------------------------------------------------------
# 动作六：sit 坐（60 帧循环）
# ---------------------------------------------------------------------------
SIT_N = 60
SIT_ANG = -38.0     # ctrl_COG 俯仰：后坐、前胸抬起
SIT_DY = -0.020
SIT_DZ = -0.042
SIT_FP_Y = -0.058   # 前爪落点：脚下垂直支撑（世界 y）
SIT_HP_Y = 0.024    # 后爪收到身下（世界 y）
SIT_HP_DX = 0.008
FRONT_REST_Y = -0.058   # ctrl_paw_front 静止 y（新 rig）
HIND_REST_Y = 0.076     # ctrl_paw_hind 静止 y（新 rig）
SIT_TAIL_X = (8.0, 4.0, 0.0, -4.0, -8.0)
SIT_TAIL_Z = (14.0, 16.0, 18.0, 16.0, 12.0)


def sit_base(rig):
    """坐姿底座（sit / lick-coat / side-sit 共用）：后臀落地、前腿撑地、尾绕地。"""
    rot(rig, "ctrl_COG", x=SIT_ANG)
    move_world(rig, "ctrl_COG", dy=SIT_DY, dz=SIT_DZ)
    for s, sx in (("L", -1.0), ("R", 1.0)):
        move_world(rig, "ctrl_paw_front." + s, dy=SIT_FP_Y - FRONT_REST_Y)
        move_world(rig, "ctrl_paw_hind." + s, dy=SIT_HP_Y - HIND_REST_Y, dx=sx * SIT_HP_DX)
    rot(rig, "neck", x=24.0)
    rot(rig, "head", x=10.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=SIT_TAIL_X[i], z=SIT_TAIL_Z[i])


def pose_sit(rig, f, N):
    t = f / N
    tp = TAU * t
    sit_base(rig)
    br = math.sin(2.0 * tp)
    # 呼吸只走脊柱/胸，不让重心上下（前腿已经接近伸直极限）
    rot(rig, "spine.01", x=0.5 * br)
    rot(rig, "spine.02", x=0.6 * math.sin(2.0 * tp - 0.3))
    rot(rig, "chest", x=1.0 * math.sin(2.0 * tp - 0.5))
    rot(rig, "neck", x=24.0 + 1.0 * math.sin(2.0 * tp + 0.4), z=3.0 * math.sin(tp + 0.2))
    rot(rig, "head", x=10.0 - 1.5 * math.sin(2.0 * tp + 0.4), y=2.5 * math.sin(tp + 0.9), z=7.0 * math.sin(tp + 0.5))
    rot(rig, "ear.01.L", x=2.0 * math.sin(2.0 * tp + 0.3), z=1.5 * math.sin(tp + 1.2))
    rot(rig, "ear.01.R", x=2.0 * math.sin(2.0 * tp + 1.1), z=-1.5 * math.sin(tp + 0.6))
    rot(rig, "ear.02.L", x=1.2 * math.sin(2.0 * tp - 0.1))
    rot(rig, "ear.02.R", x=1.2 * math.sin(2.0 * tp + 0.7))
    amps = (4.0, 5.0, 7.0, 9.0, 10.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=SIT_TAIL_X[i] + 1.5 * math.sin(2.0 * tp - 0.4 * i),
            z=SIT_TAIL_Z[i] + amps[i] * math.sin(tp - 0.5 * i))


# ---------------------------------------------------------------------------
# 动作七：sleep 趴睡（90 帧循环）
# ---------------------------------------------------------------------------
SLEEP_N = 90


def pose_sleep(rig, f, N):
    t = f / N
    tp = TAU * t
    br = math.sin(2.0 * tp)          # 90 帧 2 次深呼吸
    rot(rig, "ctrl_COG", x=-5.0)
    move_world(rig, "ctrl_COG", dy=0.005, dz=-0.056 + 0.0010 * br)
    for s, sx in (("L", -1.0), ("R", 1.0)):
        move_world(rig, "ctrl_paw_front." + s, dy=-0.112 - FRONT_REST_Y, dx=sx * 0.008)
        move_world(rig, "ctrl_paw_hind." + s, dy=0.018, dx=sx * 0.012)
    rot(rig, "spine.01", x=0.6 * br)
    rot(rig, "spine.02", x=0.9 * math.sin(2.0 * tp - 0.2))
    rot(rig, "chest", x=1.4 * math.sin(2.0 * tp - 0.4))
    rot(rig, "neck", x=36.0 + 1.2 * math.sin(2.0 * tp + 0.2), z=16.0)
    rot(rig, "head", x=10.0 - 1.5 * math.sin(2.0 * tp + 0.2), z=22.0)
    tx = (-6.0, -4.0, -3.0, -2.0, 0.0)
    tz = (20.0, 24.0, 24.0, 20.0, 14.0)
    for i, nm in enumerate(TAIL):
        w = 8.0 * math.sin(tp - 0.5 * i) if i >= 3 else 0.0
        rot(rig, nm, x=tx[i], z=tz[i] + w)


# ---------------------------------------------------------------------------
# 动作八：groom 抬爪舔爪洗脸（72 帧循环）
# ---------------------------------------------------------------------------
GROOM_N = 72


def pose_groom(rig, f, N):
    t = f / N
    tp = TAU * t
    lk = math.sin(3.0 * tp)           # 3 下舔爪 / 循环
    lk2 = math.sin(3.0 * tp - 0.5)
    br = math.sin(2.0 * tp)
    move_world(rig, "ctrl_COG", dz=-0.010 + 0.0010 * br)
    # 右前爪抬到嘴前下方（按嘴尖探针定位，爪球在口鼻前下方不穿脸）
    move_world(rig, "ctrl_paw_front.R", dx=-0.010 + 0.002 * lk2, dy=-0.064 - 0.002 * lk, dz=0.080 + 0.004 * lk)
    rot(rig, "toes_front.R", x=15.0 + 4.0 * lk)
    rot(rig, "spine.01", x=0.8 + 0.3 * br)
    rot(rig, "spine.02", x=1.0 + 0.4 * math.sin(2.0 * tp - 0.3))
    rot(rig, "chest", x=2.0 + 0.6 * math.sin(2.0 * tp - 0.5))
    rot(rig, "neck", x=24.0 + 3.5 * lk2, z=-8.0)
    rot(rig, "head", x=18.0 + 4.0 * lk, y=-4.0, z=-12.0)
    rot(rig, "jaw", x=2.0 + 4.0 * (0.5 + 0.5 * lk))
    rot(rig, "ear.01.L", x=2.0 * br)
    rot(rig, "ear.01.R", x=2.0 * math.sin(2.0 * tp + 0.6))
    za = (10.0, 14.0, 16.0, 14.0, 10.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=3.0 * math.sin(2.0 * tp - 0.4 * i), z=za[i] * math.sin(tp - 0.5 * i + 0.3))


# ---------------------------------------------------------------------------
# 动作九：crouch 低伏准备扑（66 帧循环）
# ---------------------------------------------------------------------------
CROUCH_N = 66


def pose_crouch(rig, f, N):
    t = f / N
    tp = TAU * t
    br = math.sin(2.0 * tp)
    move_world(rig, "ctrl_COG", dy=0.004, dz=-0.030 + 0.0012 * br)
    rot(rig, "ctrl_COG", x=0.8 + 0.5 * math.sin(2.0 * tp + 0.5))
    for s, sx in (("L", -1.0), ("R", 1.0)):
        move_world(rig, "ctrl_paw_front." + s, dx=sx * 0.006, dy=-0.004)
        move_world(rig, "ctrl_paw_hind." + s, dx=sx * 0.008, dy=0.002)
    rot(rig, "spine.01", x=1.8 + 0.5 * br)
    rot(rig, "spine.02", x=1.6 + 0.5 * math.sin(2.0 * tp - 0.3))
    rot(rig, "chest", x=1.5 + 0.8 * math.sin(2.0 * tp - 0.5))
    rot(rig, "neck", x=-7.0 + 1.0 * math.sin(2.0 * tp + 0.3), z=2.0 * math.sin(tp + 0.2))
    rot(rig, "head", x=-6.0 - 1.0 * math.sin(2.0 * tp + 0.3), y=1.5 * math.sin(tp), z=4.0 * math.sin(tp + 0.5))
    rot(rig, "ear.01.L", x=8.0 + 2.0 * math.sin(2.0 * tp + 0.3))
    rot(rig, "ear.01.R", x=8.0 + 2.0 * math.sin(2.0 * tp + 0.9))
    rot(rig, "ear.02.L", x=4.0)
    rot(rig, "ear.02.R", x=4.0)
    tx = (-14.0, -8.0, -4.0, -2.0, 0.0)
    za = (8.0, 10.0, 12.0, 12.0, 12.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=tx[i] + 1.5 * math.sin(2.0 * tp - 0.4 * i), z=za[i] * math.sin(tp - 0.5 * i))


# ---------------------------------------------------------------------------
# 动作十：tilt 歪头好奇（48 帧循环）
# ---------------------------------------------------------------------------
TILT_N = 48


def pose_tilt(rig, f, N):
    t = f / N
    tp = TAU * t
    sw = math.sin(tp)
    br = math.sin(2.0 * tp)
    move_world(rig, "ctrl_COG", dx=0.0008 * sw, dz=0.0010 * br)
    rot(rig, "spine.02", x=0.4 * br, z=1.0 * sw)
    rot(rig, "chest", x=0.8 * math.sin(2.0 * tp - 0.4), z=-1.2 * sw)
    rot(rig, "neck", x=0.8 * math.sin(2.0 * tp + 0.3), y=3.0 * sw, z=4.0 * math.sin(tp + 0.2))
    rot(rig, "head", x=-1.2 * math.sin(2.0 * tp + 0.3), y=9.0 * sw, z=6.0 * math.sin(tp + 0.6))
    rot(rig, "ear.01.L", x=2.0 + 5.0 * math.sin(2.0 * tp), z=2.0 * sw)
    rot(rig, "ear.01.R", x=2.0 + 9.0 * math.sin(2.0 * tp + 1.2), z=-2.0 * sw)
    rot(rig, "ear.02.L", x=2.5 * math.sin(2.0 * tp - 0.4))
    rot(rig, "ear.02.R", x=4.0 * math.sin(2.0 * tp + 0.8))
    za = (8.0, 10.0, 12.0, 13.0, 14.0)
    xa = (3.0, 3.0, 4.0, 4.0, 5.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=xa[i] * math.sin(2.0 * tp - 0.5 * i), z=za[i] * math.sin(tp - 0.5 * i))


# ---------------------------------------------------------------------------
# 动作十一：paw-play 抬爪玩（54 帧循环）
# ---------------------------------------------------------------------------
PAWPLAY_N = 54


def pose_pawplay(rig, f, N):
    t = f / N
    tp = TAU * t
    # 右前爪抬起画弧扑玩
    pz = 0.012 + 0.020 * (0.5 + 0.5 * math.sin(tp))
    pdy = -0.014 + 0.010 * math.sin(tp + 1.2)
    pdx = 0.007 * math.sin(tp + 2.2)
    move_world(rig, "ctrl_paw_front.R", dx=pdx, dy=pdy, dz=pz)
    rot(rig, "toes_front.R", x=14.0 + 10.0 * math.sin(tp + 0.4))
    # 重心略后坐、左右轻晃，左侧三爪撑地
    move_world(rig, "ctrl_COG", dx=-0.002 * math.sin(tp), dz=-0.004 + 0.0015 * math.sin(2.0 * tp))
    rot(rig, "ctrl_COG", x=-1.2 + 0.4 * math.sin(2.0 * tp), z=1.5 * math.sin(tp))
    rot(rig, "spine.01", z=2.0 * math.sin(tp))
    rot(rig, "spine.02", z=1.5 * math.sin(tp - 0.4))
    rot(rig, "chest", z=-2.0 * math.sin(tp - 0.8))
    rot(rig, "neck", x=7.0, z=-4.0 + 2.0 * math.sin(tp))
    rot(rig, "head", x=5.0 + 2.0 * math.sin(tp + 0.5), y=4.0 * math.sin(tp + 0.8), z=-9.0 + 2.0 * math.sin(tp + 0.2))
    rot(rig, "ear.01.L", x=-5.0 + 2.0 * math.sin(2.0 * tp))
    rot(rig, "ear.01.R", x=-5.0 + 2.0 * math.sin(2.0 * tp + 0.5))
    za = (10.0, 14.0, 16.0, 18.0, 20.0)
    xa = (4.0, 5.0, 6.0, 6.0, 6.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=xa[i] * math.sin(2.0 * tp - 0.55 * i), z=za[i] * math.sin(tp - 0.55 * i + 0.5))


# ---------------------------------------------------------------------------
# 动作十二：dangle 被拎起（48 帧循环）
# ---------------------------------------------------------------------------
DANGLE_N = 48


def pose_dangle(rig, f, N):
    t = f / N
    tp = TAU * t
    move_world(rig, "root", dz=0.115 + 0.003 * math.sin(2.0 * tp))
    rot(rig, "root", y=1.6 * math.sin(tp + 0.4), z=2.4 * math.sin(tp))
    rot(rig, "ctrl_COG", x=2.0 + 1.0 * math.sin(2.0 * tp + 0.3))
    # 四肢自然下垂、左右轻晃（前/后、左/右错相）；后腿略收（悬空收腿，别向下硬拉）
    for s, sx, ph in (("L", -1.0, 0.0), ("R", 1.0, 0.5)):
        move_world(rig, "ctrl_paw_front." + s, dy=0.004 + 0.004 * math.sin(tp + 0.4 + ph), dz=0.002 + 0.004 * math.sin(tp + 0.2 + ph))
        move_world(rig, "ctrl_paw_hind." + s, dy=-0.010 + 0.004 * math.sin(tp + 1.6 + ph), dz=0.006 + 0.004 * math.sin(tp + 1.4 + ph))
    rot(rig, "spine.01", x=1.0 * math.sin(2.0 * tp + 0.2))
    rot(rig, "spine.02", x=1.0 * math.sin(2.0 * tp))
    rot(rig, "chest", x=1.2 * math.sin(2.0 * tp - 0.3))
    rot(rig, "neck", x=12.0 + 2.0 * math.sin(2.0 * tp + 0.2), z=3.0 * math.sin(tp))
    rot(rig, "head", x=10.0 + 2.0 * math.sin(2.0 * tp + 0.5), z=4.0 * math.sin(tp + 0.3))
    rot(rig, "ear.01.L", x=10.0 + 2.0 * math.sin(2.0 * tp))
    rot(rig, "ear.01.R", x=10.0 + 2.0 * math.sin(2.0 * tp + 0.5))
    tx = (-26.0, -14.0, -7.0, -3.0, 0.0)
    za = (6.0, 8.0, 10.0, 12.0, 14.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=tx[i] + 1.5 * math.sin(2.0 * tp - 0.4 * i), z=za[i] * math.sin(tp - 0.5 * i))


# ---------------------------------------------------------------------------
# 动作十三：lick-coat 坐着埋头舔胸口（72 帧循环）
# ---------------------------------------------------------------------------
LICK_N = 72


def pose_lickcoat(rig, f, N):
    t = f / N
    tp = TAU * t
    sit_base(rig)
    lk = math.sin(3.0 * tp)            # 3 下舔毛 / 循环
    lk2 = math.sin(3.0 * tp - 0.5)
    br = math.sin(2.0 * tp)
    rot(rig, "spine.01", x=1.0 + 0.5 * br)
    rot(rig, "spine.02", x=1.0 + 0.6 * math.sin(2.0 * tp - 0.3))
    rot(rig, "chest", x=1.0 + 1.0 * math.sin(2.0 * tp - 0.5), z=1.5 * lk2)
    rot(rig, "neck", x=42.0 + 1.5 * math.sin(2.0 * tp + 0.3), z=6.0 + 4.0 * lk2)
    rot(rig, "head", x=26.0 + 3.0 * lk, y=3.0 * lk2, z=8.0 + 5.0 * lk2)
    rot(rig, "jaw", x=2.0 + 4.0 * (0.5 + 0.5 * lk))
    rot(rig, "ear.01.L", x=2.0 * br)
    rot(rig, "ear.01.R", x=2.0 * math.sin(2.0 * tp + 0.7))
    amps = (3.0, 4.0, 5.0, 7.0, 9.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=SIT_TAIL_X[i] + 1.0 * math.sin(2.0 * tp - 0.4 * i),
            z=SIT_TAIL_Z[i] + amps[i] * math.sin(tp - 0.5 * i))


# ---------------------------------------------------------------------------
# 动作十四：side-sit 侧坐（60 帧循环）
# ---------------------------------------------------------------------------
SIDESIT_N = 60
SIDESIT_YAW = -38.0


def pose_sidesit(rig, f, N):
    t = f / N
    tp = TAU * t
    br = math.sin(2.0 * tp)
    sit_base(rig)
    # 整体侧转 -38°（root 竖轴），脊柱轻拧 + 颈/头转回正面
    rot(rig, "root", z=SIDESIT_YAW)
    rot(rig, "spine.01", x=0.5 * br)
    rot(rig, "spine.02", x=0.6 * math.sin(2.0 * tp - 0.3), z=2.0)
    rot(rig, "chest", x=1.0 * math.sin(2.0 * tp - 0.5), z=4.0)
    rot(rig, "neck", x=24.0, z=14.0 + 1.5 * math.sin(tp))
    rot(rig, "head", x=10.0 - 1.2 * math.sin(2.0 * tp + 0.4), y=2.0 * math.sin(tp + 0.8), z=18.0 + 3.0 * math.sin(tp + 0.4))
    rot(rig, "ear.01.L", x=2.0 * math.sin(2.0 * tp + 0.3))
    rot(rig, "ear.01.R", x=2.0 * math.sin(2.0 * tp + 1.1))
    tx = SIT_TAIL_X
    tz = (20.0, 24.0, 26.0, 22.0, 16.0)
    amps = (3.0, 4.0, 6.0, 7.0, 8.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=tx[i] + 1.0 * math.sin(2.0 * tp - 0.4 * i),
            z=tz[i] + amps[i] * math.sin(tp - 0.5 * i))


# ---------------------------------------------------------------------------
# 动作十五：jump 原地跳跃（24 帧单次：下蹲 → 腾空收腿 → 落地缓冲 → 站好）
# ---------------------------------------------------------------------------
JUMP_N = 24


def _bell(f0, f1, f):
    if f <= f0 or f >= f1:
        return 0.0
    return math.sin(math.pi * (f - f0) / (f1 - f0))


def pose_jump(rig, f, N):
    pre = _bell(0.0, 8.0, f)             # 起跳前下蹲
    flight = _bell(4.0, 16.0, f)         # 腾空抛物线
    post = _bell(13.0, 24.0, f)          # 落地缓冲
    tuck = flight
    move_world(rig, "root", dz=0.085 * flight)
    move_world(rig, "ctrl_COG", dy=0.004 * pre, dz=-0.026 * pre - 0.026 * post)
    rot(rig, "ctrl_COG", x=2.0 * pre - 2.0 * tuck + 3.0 * post)
    for s, sx in (("L", -1.0), ("R", 1.0)):
        move_world(rig, "ctrl_paw_front." + s, dy=-0.010 * tuck, dz=0.030 * tuck)
        move_world(rig, "ctrl_paw_hind." + s, dy=0.012 * tuck, dz=0.032 * tuck)
    rot(rig, "spine.01", x=1.5 * pre - 2.5 * tuck + 2.0 * post)
    rot(rig, "spine.02", x=1.5 * pre - 2.5 * tuck + 2.0 * post)
    rot(rig, "chest", x=1.5 * pre - 2.0 * tuck + 2.0 * post)
    rot(rig, "neck", x=-6.0 * pre - 4.0 * tuck + 8.0 * post)
    rot(rig, "head", x=-4.0 * pre - 6.0 * tuck + 6.0 * post)
    rot(rig, "ear.01.L", x=4.0 * pre + 4.0 * tuck + 3.0 * post)
    rot(rig, "ear.01.R", x=4.0 * pre + 4.0 * tuck + 3.0 * post)
    tx = (-6.0 * pre + 12.0 * tuck - 8.0 * post, -4.0 * pre + 8.0 * tuck - 6.0 * post,
          -2.0 * pre + 4.0 * tuck - 4.0 * post, -4.0 * post, 0.0)
    for i, nm in enumerate(TAIL):
        rot(rig, nm, x=tx[i])


SPECS = (
    {"name": "stand", "frames": STAND_N, "loop": True, "fn": pose_stand},
    {"name": "walk", "frames": WALK_N, "loop": True, "fn": pose_walk},
    {"name": "trot", "frames": TROT_N, "loop": True, "fn": pose_trot, "ik_f": 0.010},
    {"name": "stretch", "frames": STRETCH_N, "loop": False, "fn": pose_stretch},
    {"name": "look-back", "frames": LOOK_N, "loop": False, "fn": pose_lookback},
    {"name": "sit", "frames": SIT_N, "loop": True, "fn": pose_sit},
    {"name": "crouch", "frames": CROUCH_N, "loop": True, "fn": pose_crouch},
    {"name": "sleep", "frames": SLEEP_N, "loop": True, "fn": pose_sleep, "max_z_hi": 0.23},
    {"name": "groom", "frames": GROOM_N, "loop": True, "fn": pose_groom, "ik_f": 0.012},
    {"name": "lick-coat", "frames": LICK_N, "loop": True, "fn": pose_lickcoat},
    {"name": "tilt", "frames": TILT_N, "loop": True, "fn": pose_tilt},
    {"name": "paw-play", "frames": PAWPLAY_N, "loop": True, "fn": pose_pawplay, "ik_f": 0.010},
    {"name": "side-sit", "frames": SIDESIT_N, "loop": True, "fn": pose_sidesit},
    {"name": "dangle", "frames": DANGLE_N, "loop": True, "fn": pose_dangle, "z_lo": 0.070, "z_hi": 0.45, "max_add": 0.16},
    {"name": "jump", "frames": JUMP_N, "loop": False, "fn": pose_jump, "max_add": 0.10},
)


# ---------------------------------------------------------------------------
# 烘焙 Action
# ---------------------------------------------------------------------------
def flat_paws(rig):
    """脚掌踩平补偿：IK 解出的小腿/掌骨朝向会带着脚趾一起俯仰，脚趾骨反向补偿到世界水平。

    必须在 pose fn 设完本帧姿态后调用（会触发一次 depsgraph 更新读取 IK 结果）；
    pose fn 写给脚趾的 rotation_euler.x 当作“摆动期下垂量”保留，补偿量叠加在其上。
    """
    bpy.context.view_layer.update()
    pb = rig.pose.bones
    for side in ("L", "R"):
        for meta, toes, lo, hi in (
            ("metacarpus." + side, "toes_front." + side, -20.0, 45.0),
            ("metatarsus." + side, "toes_hind." + side, -20.0, 40.0),
        ):
            v = pb[meta].tail - pb[meta].head
            b0 = rig.data.bones[meta]
            v0 = b0.tail_local - b0.head_local
            beta = math.atan2(-v.z, -v.y)
            beta0 = math.atan2(-v0.z, -v0.y)
            corr = math.degrees(beta0 - beta)
            tb = pb[toes]
            droop = tb.rotation_euler.x / D2R
            val = max(lo, min(hi, corr + droop))
            tb.rotation_mode = "XYZ"
            tb.rotation_euler.x = val * D2R


def key_all(rig, frame):
    for b in rig.pose.bones:
        b.keyframe_insert("rotation_euler", frame=frame)
    for n in LOC_BONES:
        rig.pose.bones[n].keyframe_insert("location", frame=frame)


def iter_fcurves(action):
    """兼容 Blender 4.4+ 分层 Action 与旧版 action.fcurves。"""
    if getattr(action, "layers", None):
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    for fc in bag.fcurves:
                        yield fc
        return
    for fc in action.fcurves:
        yield fc


def finalize_action(action):
    n = 0
    for fc in iter_fcurves(action):
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
        fc.update()
        n += 1
    return n


def activate(rig, action):
    ad = rig.animation_data
    ad.action = action
    slot = rig.animation_data.action_slot
    if getattr(action, "slots", None) and len(action.slots):
        try:
            if slot is None or slot.identifier != action.slots[0].identifier:
                ad.action_slot = action.slots[0]
        except Exception:
            pass


def build_actions(rig):
    rig.animation_data_create()
    ad = rig.animation_data
    actions = {}
    for spec in SPECS:
        name = spec["name"]
        N = spec["frames"]
        act = bpy.data.actions.new(name)
        act.use_fake_user = True
        ad.action = act
        for f in range(N + 1):
            clear_pose(rig)
            spec["fn"](rig, f, N)
            flat_paws(rig)
            key_all(rig, f)
        nfc = finalize_action(act)
        actions[name] = act
        print("[action] %-10s frames=0..%d fcurves=%d loop=%s" % (name, N, nfc, spec["loop"]))
    # 每个 Action 推到独立 NLA 轨（静音，防止同时叠播；导出/选用时按需激活）
    for spec in SPECS:
        name = spec["name"]
        act = actions[name]
        tr = ad.nla_tracks.new()
        tr.name = name
        st = tr.strips.new(name, 0, act)
        st.name = name
        tr.mute = True
    return actions


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------
def self_check(rig, arm, ob, actions):
    fails = []

    def check(ok, msg, detail=""):
        if not ok:
            fails.append(msg + ("：" + detail if detail else ""))
        print("[check] %s %s %s" % ("PASS" if ok else "FAIL", msg, detail))

    scn = bpy.context.scene
    me = ob.data
    edges = [(e.vertices[0], e.vertices[1]) for e in me.edges]
    rest = [v.co.copy() for v in me.vertices]
    rest_min_z = min(p.z for p in rest)
    rest_max_z = max(p.z for p in rest)
    rest_fwd = None

    def eval_mesh():
        return S.eval_coords(ob)

    # 1) Action 存在性与帧范围
    for spec in SPECS:
        act = actions.get(spec["name"])
        ok = act is not None and abs(act.frame_range[0]) < 0.01 and abs(act.frame_range[1] - spec["frames"]) < 0.01
        check(ok, "Action %s 帧范围 0..%d" % (spec["name"], spec["frames"]),
              "range=%s" % (str(tuple(round(v, 2) for v in act.frame_range)) if act else "无"))

    # 2) 逐动作：IK 够脚误差、爪部轨迹、蒙皮拉伸、接地
    for spec in SPECS:
        name = spec["name"]
        N = spec["frames"]
        act = actions[name]
        activate(rig, act)
        pb = rig.pose.bones
        max_err_f = 0.0
        max_err_h = 0.0
        max_stretch = 0.0
        worst_mean = 0.0
        min_z = 1e9
        max_z = -1e9
        step = 2
        for f in range(N + 1):
            scn.frame_set(f)
            bpy.context.view_layer.update()
            for side in ("L", "R"):
                ef = (pb["metacarpus." + side].tail - pb["ctrl_paw_front." + side].head).length
                eh = (pb["metatarsus." + side].tail - pb["ctrl_paw_hind." + side].head).length
                max_err_f = max(max_err_f, ef)
                max_err_h = max(max_err_h, eh)
            if f % step == 0:
                posed = eval_mesh()
                mz = min(p.z for p in posed)
                zz = max(p.z for p in posed)
                min_z = min(min_z, mz)
                max_z = max(max_z, zz)
                wm, mean, wes = S.stretch_stats(rest, posed, edges)
                max_stretch = max(max_stretch, wm)
                worst_mean = max(worst_mean, mean)
        ik_f_lim = spec.get("ik_f", 0.010)
        ik_h_lim = spec.get("ik_h", 0.012)
        z_lo = spec.get("z_lo", -0.010)
        z_hi = spec.get("z_hi", 0.006)
        max_add = spec.get("max_add", 0.09)
        stretch_lim = spec.get("stretch_max", 5.5)  # 缝顶横梁/臀侧局部小三角：平均 1.00，仅个别 <4mm 短边放大
        check(max_err_f < ik_f_lim and max_err_h < ik_h_lim, "%s IK 够脚误差" % name,
              "前 %.1fmm 后 %.1fmm" % (max_err_f * 1000, max_err_h * 1000))
        check(z_lo <= min_z <= z_hi, "%s 接地/离地" % name, "min_z=%+.4f" % min_z)
        if "max_z_hi" in spec:
            check(max_z <= spec["max_z_hi"], "%s 高度上限" % name, "max_z=%.3f (上限 %.3f)" % (max_z, spec["max_z_hi"]))
        else:
            check(max_z <= rest_max_z + max_add, "%s 高度上限" % name, "max_z=%.3f (rest %.3f +%.2f)" % (max_z, rest_max_z, max_add))
        check(max_stretch < stretch_lim and worst_mean < 1.15, "%s 蒙皮拉伸" % name,
              "max=%.2f mean=%.2f" % (max_stretch, worst_mean))
        print("[stats] %-10s ikf=%.1fmm ikh=%.1fmm z=[%.4f,%.3f] stretch max=%.2f mean=%.2f" % (
            name, max_err_f * 1000, max_err_h * 1000, min_z, max_z, max_stretch, worst_mean))

    # 3) 循环闭合 / 单次回 rest
    for spec in SPECS:
        name = spec["name"]
        N = spec["frames"]
        activate(rig, actions[name])
        scn.frame_set(0)
        bpy.context.view_layer.update()
        m0 = eval_mesh()
        scn.frame_set(N)
        bpy.context.view_layer.update()
        mN = eval_mesh()
        d_loop = max((a - b).length for a, b in zip(m0, mN))
        if spec["loop"]:
            check(d_loop < 0.0003, "%s 循环首尾闭合" % name, "max Δ=%.2fmm" % (d_loop * 1000))
        else:
            d_rest0 = max((a - b).length for a, b in zip(m0, rest))
            d_restN = max((a - b).length for a, b in zip(mN, rest))
            check(d_loop < 0.0003, "%s 首尾一致" % name, "max Δ=%.2fmm" % (d_loop * 1000))
            check(max(d_rest0, d_restN) < 0.0005, "%s 首尾回到 rest" % name,
                  "Δ0=%.2fmm ΔN=%.2fmm" % (d_rest0 * 1000, d_restN * 1000))

    # 4) walk 步态断言
    activate(rig, actions["walk"])
    pb = rig.pose.bones
    peaks = {}
    lifts = {}
    grounded_min = 10 ** 9
    yranges = {}
    for ctrl, p, stride, lift, kind, side in PAW_PHASE:
        z0 = rest_head(rig, ctrl).z
        y0 = rest_head(rig, ctrl).y
        best = (-1, -1)
        ys = []
        for f in range(WALK_N):
            scn.frame_set(f)
            bpy.context.view_layer.update()
            h = pb[ctrl].head
            dz = h.z - z0
            if dz > best[1]:
                best = (f, dz)
            if dz < 0.0008:
                ys.append(h.y - y0)
        peaks[ctrl] = best[0] / WALK_N
        lifts[ctrl] = best[1]
        yranges[ctrl] = max(ys) - min(ys) if ys else 0.0
    for f in range(WALK_N):
        scn.frame_set(f)
        bpy.context.view_layer.update()
        grounded = 0
        for ctrl, p, stride, lift, kind, side in PAW_PHASE:
            if pb[ctrl].head.z - rest_head(rig, ctrl).z < 0.0008:
                grounded += 1
        grounded_min = min(grounded_min, grounded)
    check(min(lifts.values()) > 0.012, "walk 四爪都有抬起", "lifts=" + ",".join("%s:%.1fmm" % (k.split("_")[-1], v * 1000) for k, v in lifts.items()))
    check(grounded_min >= 2, "walk 任意时刻至少两只爪着地", "min=%d" % grounded_min)
    # 四拍相位应两两间隔约 1/4 周期
    order = sorted(peaks.items(), key=lambda kv: kv[1])
    gaps = []
    for i in range(4):
        d = (order[(i + 1) % 4][1] - order[i][1]) % 1.0
        gaps.append(d)
    check(all(0.17 < g < 0.33 for g in gaps), "walk 四拍相位均匀",
          "order=" + "→".join("%s@%.2f" % (k.split(".")[-1].replace("ctrl_paw_", ""), v) for k, v in order))
    check(all(v > 0.026 for v in yranges.values()), "walk 步幅达标",
          ",".join("%s:%.0fmm" % (k.split("_")[-1], v * 1000) for k, v in yranges.items()))

    # 5) stretch 伸懒腰幅度
    activate(rig, actions["stretch"])
    scn.frame_set(0)
    bpy.context.view_layer.update()
    span0 = pb["ctrl_paw_hind.L"].head.y - pb["ctrl_paw_front.L"].head.y
    peak_f = (STRETCH_IN + STRETCH_HOLD_END) // 2
    scn.frame_set(peak_f)
    bpy.context.view_layer.update()
    span1 = pb["ctrl_paw_hind.L"].head.y - pb["ctrl_paw_front.L"].head.y
    posed = eval_mesh()
    pz = min(p.z for p in posed if p.y < -0.02)   # 前胸/前爪区域最低
    check(span1 - span0 > 0.035, "stretch 前后爪跨度增加", "%.3f→%.3f (+%.1fmm)" % (span0, span1, (span1 - span0) * 1000))
    check(pz < 0.012, "stretch 保持段前爪贴地", "前侧 min_z=%.4f" % pz)

    # 6) look-back 回头角度
    activate(rig, actions["look-back"])
    scn.frame_set(0)
    bpy.context.view_layer.update()
    hb = pb["head"]
    rest_dir = (hb.tail - hb.head).copy()
    rest_yaw = math.degrees(math.atan2(rest_dir.x, -rest_dir.y))
    scn.frame_set((LOOK_IN + LOOK_HOLD_END) // 2)
    bpy.context.view_layer.update()
    cur_dir = (hb.tail - hb.head).copy()
    cur_yaw = math.degrees(math.atan2(cur_dir.x, -cur_dir.y))
    yaw = cur_yaw - rest_yaw
    check(abs(yaw) > 55.0, "look-back 回头角度", "%.1f°" % yaw)

    # 7) 其余动作专项断言
    for nm in ("sit", "side-sit", "lick-coat"):
        activate(rig, actions[nm])
        scn.frame_set(0)
        bpy.context.view_layer.update()
        hz = pb["hips"].head.z
        check(hz < 0.085, "%s 坐姿髋部下沉" % nm, "hips_z=%.3f (rest 0.148)" % hz)

    activate(rig, actions["sleep"])
    scn.frame_set(0)
    bpy.context.view_layer.update()
    posed = eval_mesh()
    check(max(p.z for p in posed) < 0.23, "sleep 趴卧高度", "max_z=%.3f" % max(p.z for p in posed))

    activate(rig, actions["dangle"])
    minz_d = 1e9
    for f in range(0, DANGLE_N + 1, 4):
        scn.frame_set(f)
        bpy.context.view_layer.update()
        posed = eval_mesh()
        minz_d = min(minz_d, min(p.z for p in posed))
    check(minz_d > 0.07, "dangle 悬空离地", "min_z=%.3f" % minz_d)

    activate(rig, actions["paw-play"])
    rmax = 0.0
    lmax = 0.0
    for f in range(0, PAWPLAY_N + 1, 2):
        scn.frame_set(f)
        bpy.context.view_layer.update()
        rmax = max(rmax, pb["ctrl_paw_front.R"].head.z - rest_head(rig, "ctrl_paw_front.R").z)
        lmax = max(lmax, abs(pb["ctrl_paw_front.L"].head.z - rest_head(rig, "ctrl_paw_front.L").z))
    check(rmax > 0.026 and lmax < 0.002, "paw-play 右爪抬举/左爪撑地",
          "右 %.1fmm 左 %.2fmm" % (rmax * 1000, lmax * 1000))

    activate(rig, actions["tilt"])
    ymax = 0.0
    for f in range(0, TILT_N + 1):
        scn.frame_set(f)
        ymax = max(ymax, abs(math.degrees(pb["head"].rotation_euler.y)))
    check(ymax > 7.0, "tilt 歪头滚转幅度", "%.1f°" % ymax)

    activate(rig, actions["jump"])
    scn.frame_set(0)
    bpy.context.view_layer.update()
    zr0 = pb["root"].head.z
    zpeak = -1.0
    for f in range(0, JUMP_N + 1):
        scn.frame_set(f)
        bpy.context.view_layer.update()
        zpeak = max(zpeak, pb["root"].head.z - zr0)
    check(zpeak > 0.06, "jump 腾空高度", "root +%.1fmm" % (zpeak * 1000))

    activate(rig, actions["trot"])
    trot_lift = {}
    for ctrl, p, stride, lift, kind, side in TROT_PHASE:
        z0 = rest_head(rig, ctrl).z
        best = (0, -1.0)
        for f in range(TROT_N):
            scn.frame_set(f)
            bpy.context.view_layer.update()
            dz = pb[ctrl].head.z - z0
            if dz > best[1]:
                best = (f, dz)
        trot_lift[ctrl] = best
    fl = trot_lift["ctrl_paw_front.L"][0] / TROT_N
    hr = trot_lift["ctrl_paw_hind.R"][0] / TROT_N
    fr = trot_lift["ctrl_paw_front.R"][0] / TROT_N
    hl = trot_lift["ctrl_paw_hind.L"][0] / TROT_N
    df = min((fl - hr) % 1.0, (hr - fl) % 1.0)
    ds = min((fr - hl) % 1.0, (hl - fr) % 1.0)
    half = min((fr - fl) % 1.0, (fl - fr) % 1.0)
    min_lift = min(v[1] for v in trot_lift.values())
    check(df < 0.08 and ds < 0.08 and abs(half - 0.5) < 0.08 and min_lift > 0.02, "trot 对角步态",
          "前L/后R 差 %.2f，前R/后L 差 %.2f，两组间隔 %.2f，抬爪 ≥%.1fmm" % (df, ds, half, min_lift * 1000))

    return fails


# ---------------------------------------------------------------------------
# 预览渲染
# ---------------------------------------------------------------------------
VIEWS = {
    "side": (Vector((1.0, 0.0, 0.12)), 0.48, Vector((0.0, 0.0, 0.135))),
    "front34": (Vector((0.62, -0.80, 0.30)), 0.46, Vector((0.0, 0.0, 0.135))),
    "top": (Vector((0.0, -0.02, 1.0)), 0.47, Vector((0.0, 0.005, 0.14))),
    "stretch_side": (Vector((1.0, 0.0, 0.12)), 0.52, Vector((0.0, -0.015, 0.130))),
    "look_front34": (Vector((-0.52, -0.80, 0.28)), 0.47, Vector((0.0, 0.005, 0.145))),  # 从猫的左前侧拍：回头时正好看到转过来的脸
    "high_side": (Vector((1.0, 0.0, 0.12)), 0.60, Vector((0.0, 0.0, 0.195))),   # dangle 拎起后整体抬高
    "high_front34": (Vector((0.62, -0.80, 0.30)), 0.56, Vector((0.0, 0.0, 0.185))),
    "hop_side": (Vector((1.0, 0.0, 0.12)), 0.60, Vector((0.0, 0.0, 0.185))),    # jump 腾空
    "jump_front34": (Vector((0.62, -0.80, 0.30)), 0.64, Vector((0.0, 0.0, 0.205))),
}


def setup_preview(scn, res_x=512, res_y=384):
    os.makedirs(PREV_DIR, exist_ok=True)
    world = bpy.data.worlds.new("AnimPrevWorld")
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (0.93, 0.93, 0.95, 1.0)
    bg.inputs[1].default_value = 0.85
    scn.world = world

    key_d = bpy.data.lights.new("AnimKeySun", "SUN")
    key_d.energy = 3.0
    key_d.angle = math.radians(25)
    key = bpy.data.objects.new("AnimKeySun", key_d)
    scn.collection.objects.link(key)
    key.rotation_euler = (math.radians(48), math.radians(-12), math.radians(35))

    fill_d = bpy.data.lights.new("AnimFillSun", "SUN")
    fill_d.energy = 1.2
    fill = bpy.data.objects.new("AnimFillSun", fill_d)
    scn.collection.objects.link(fill)
    fill.rotation_euler = (math.radians(60), math.radians(0), math.radians(-130))

    import bmesh
    bm = bmesh.new()
    bmesh.ops.create_circle(bm, cap_ends=True, segments=48, radius=0.6)
    fm = bpy.data.meshes.new("AnimPrevFloor")
    bm.to_mesh(fm)
    bm.free()
    floor = bpy.data.objects.new("AnimPrevFloor", fm)
    floor.location = (0, 0.02, 0.0)
    fmat = bpy.data.materials.new("AnimPrevFloorMat")
    fmat.use_nodes = True
    fb = next(n for n in fmat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    fb.inputs["Base Color"].default_value = (0.80, 0.80, 0.84, 1.0)
    fb.inputs["Roughness"].default_value = 1.0
    fm.materials.append(fmat)
    scn.collection.objects.link(floor)

    cam_d = bpy.data.cameras.new("AnimPrevCam")
    cam_d.type = "ORTHO"
    cam = bpy.data.objects.new("AnimPrevCam", cam_d)
    scn.collection.objects.link(cam)
    scn.camera = cam

    scn.render.engine = "BLENDER_EEVEE"
    scn.render.resolution_x = res_x
    scn.render.resolution_y = res_y
    scn.render.resolution_percentage = 100
    scn.render.image_settings.file_format = "PNG"
    scn.render.film_transparent = False
    scn.view_settings.view_transform = "Standard"
    return cam, cam_d


def render_frame(scn, cam, cam_d, view, path):
    offset, scale, center = VIEWS[view]
    cam.location = center + offset.normalized() * 1.4
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam_d.ortho_scale = scale
    scn.render.filepath = path
    bpy.ops.render.render(write_still=True)


# 每个动作渲染计划：(view, 帧列表)
RENDER_PLAN = (
    ("stand", "side", list(range(0, STAND_N, 3))),
    ("stand", "front34", [0, 30, 60]),
    ("walk", "side", list(range(0, WALK_N))),
    ("walk", "front34", [0, 6, 12, 18, 24, 30, 36, 42]),
    ("trot", "side", list(range(0, TROT_N))),
    ("trot", "front34", [0, 6, 12, 18]),
    ("stretch", "stretch_side", list(range(0, STRETCH_N + 1, 2))),
    ("stretch", "front34", [0, 12, 24, 34, 46, 58, 66, 72]),
    ("look-back", "look_front34", list(range(0, LOOK_N + 1, 2))),
    ("look-back", "top", [0, 20, 35, 50, 72]),
    ("sit", "side", [0, 15, 30, 45]),
    ("sit", "front34", [0, 20, 40, 55]),
    ("crouch", "side", [0, 11, 22, 33, 44, 55]),
    ("crouch", "front34", [0, 33]),
    ("sleep", "side", list(range(0, SLEEP_N, 4))),
    ("sleep", "front34", [0, 45]),
    ("groom", "front34", list(range(0, GROOM_N, 4))),
    ("groom", "side", [0, 12, 24, 36, 48, 60]),
    ("lick-coat", "front34", list(range(0, LICK_N, 4))),
    ("lick-coat", "side", [0, 18, 36, 54]),
    ("tilt", "front34", list(range(0, TILT_N, 4))),
    ("paw-play", "front34", list(range(0, PAWPLAY_N, 3))),
    ("paw-play", "side", [0, 14, 27, 40]),
    ("side-sit", "front34", [0, 15, 30, 45]),
    ("side-sit", "top", [0, 30]),
    ("dangle", "high_side", [0, 8, 16, 24, 32, 40]),
    ("dangle", "high_front34", [0, 24]),
    ("jump", "hop_side", list(range(0, JUMP_N + 1))),
    ("jump", "jump_front34", [0, 5, 10, 14, 18]),
)


def render_previews(rig, actions):
    scn = bpy.context.scene
    cam, cam_d = setup_preview(scn)
    for name, view, frames in RENDER_PLAN:
        activate(rig, actions[name])
        out_dir = os.path.join(PREV_DIR, "frames", name)
        os.makedirs(out_dir, exist_ok=True)
        for f in frames:
            scn.frame_set(f)
            bpy.context.view_layer.update()
            path = os.path.join(out_dir, "%s_%03d.png" % (view, f))
            render_frame(scn, cam, cam_d, view, path)
        print("[render] %s %s x%d 帧" % (name, view, len(frames)))


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    bpy.ops.wm.open_mainfile(filepath=os.path.join(HERE, "cat-skin.blend"))
    rig = bpy.data.objects["CatRig"]
    arm = rig.data
    ob = bpy.data.objects["CatBody"]

    scn = bpy.context.scene
    scn.render.fps = FPS
    scn.frame_start = 0
    scn.frame_end = STAND_N

    actions = build_actions(rig)

    fails = self_check(rig, arm, ob, actions)
    if fails:
        print("[result] 动画自检失败 %d 条：" % len(fails))
        for f in fails:
            print("   -", f)
        sys.exit(1)

    # 保存干净工程（不含预览灯光/地台/相机）：默认激活 stand 便于打开即播
    activate(rig, actions["stand"])
    scn.frame_set(0)
    bpy.context.view_layer.update()
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    print("[save] %s" % OUT_BLEND)

    if os.environ.get("PETHQ_NO_RENDER") != "1":
        render_previews(rig, actions)

    print("[stats] actions=%d (%s) verts=%d faces=%d" % (
        len(actions), ",".join(spec["name"] for spec in SPECS), len(ob.data.vertices), len(ob.data.polygons)))
    print("ANIM_OK")


if __name__ == "__main__":
    main()
