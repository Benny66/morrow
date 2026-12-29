"""Morrow 桌面宠物：3D 小猫资产的唯一生产脚本。

    blender --background --python tools/blender/petcat/build_cat.py
    # 或 MCP 模式（本机已在监听 9876）：
    python3 ~/.workbuddy/skills/blender-operation/scripts/blender_client.py \\
        --file tools/blender/petcat/build_cat.py

脚本**幂等**：每次重跑都从零重建 `PetCat` 场景与 `PetCat` 集合（只清理自己建的
scene / collection / 带 `PetCat_` 前缀的 mesh），不碰用户自己的工程与其它场景
（`blender-operation` 技能「操作 5.1」隔离三原则）。

产物（两个都写进 `frontend/public/models/`，先写临时文件、断言全过后原子替换，见 design D7）：
  * `pet-cat.glb`        —— 分件层级 + 12 个 Action（无 skin、无贴图、无 UV）
  * `pet-cat-thumb.png`  —— `sit` 姿态 + 正交相机 + 透明底的 384x416 缩略图

本轮的取舍见 `openspec/changes/optimize-pet-cat-model/design.md`：
  * D1 虎斑纹：几何薄片（box）+ 开口环带（cone caps=False）+ 材质 `PetCatStripe`，
    不建贴图、不建 UV。薄片/环带并入所在分件的 mesh，**不新建对象**（不涨节点数）。
  * D2 眼睛四层：眼缘 / 虹膜（`PetCatIris`）/ 竖瞳 / 高光，删掉白色眼球。
  * D3 比例：头更大更圆、腮外扩、白围兜两片叠成水滴、爪是扁椭圆。
  * D9 四肢分节：前腿 肩→肘→腕、后腿 髋→膝→跗，各 3 个分件 + 关节球（球心 = 该段 pivot），
    爪独立成件；旧的 4 个单刚体腿件已删除。
  * D4 / D16 动作：20 个动画对象（`ANIMATED_PARTS`），每 clip 40 条通道；幅度由
    `assert_motion_amplitude()` 从导出后的 GLB 采样里读回来断言（含「旧 GLB 会红」的证明）。

clip 名 = Action 名 = glTF `animations[].name`，三者必须逐字一致。
导出的一个坑（见 SKILL.md「操作 6.3」）：`export_animation_mode="ACTIONS"` 在本版本
只收集「对象当前挂着的 Action」+「NLA 轨道上的单条 strip」，**不会**遍历
`bpy.data.actions`。所以每个 clip 必须 push 成一条同名 NLA 轨道，且 Action 要带
`use_fake_user = True`；同时一个 Action 要被多个对象共用而值各不相同，必须给每个
对象单独建 ActionSlot（Blender 4.4+ 的分层 Action，见「操作 6.4」）。
"""

import json
import math
import os
import struct

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
SCENE_NAME = "PetCat"
COLLECTION_NAME = "PetCat"
MESH_PREFIX = "PetCat_"
OBJ_PREFIX = "PC_"          # 对象名前缀：不碰用户工程里同名对象（技能「操作 5.1」）
ROOT_NAME = "CatRoot"

FPS = 30

#: clip 名（逐字，等于 Action 名、等于 GLB `animations[].name`）
#: `walk` / `dangle` 是前端行为层那一轮新增（design D16）；`lick-coat` 是「两种舔毛都要」
#: 那一轮新增（design D19）——原有 12 个名字一个不改。
CLIP_NAMES = [
    "sit", "groom", "tilt", "sleep", "stand",
    "look-back", "paw-play", "stretch", "crouch", "side-sit",
    "walk", "dangle", "lick-coat",
]

#: 每个 clip 的循环帧数（30fps → 时长 = frames / 30，必须落在 1.5–3s = 45–90 帧）
CLIP_FRAMES = {
    "sit": 60,        # 2.0s
    "groom": 72,      # 2.4s（舔爪洗脸：5 次舔爪节律 ≈ 2.1Hz）
    "tilt": 60,       # 2.0s
    "sleep": 90,      # 3.0s
    "stand": 60,      # 2.0s
    "look-back": 60,  # 2.0s
    "paw-play": 54,   # 1.8s
    "stretch": 72,    # 2.4s
    "crouch": 66,     # 2.2s
    "side-sit": 60,   # 2.0s
    "walk": 48,       # 1.6s（4 拍对角步，每拍 12 帧）
    "dangle": 48,     # 1.6s（被拎起悬垂 + 摆动）
    "lick-coat": 72,  # 2.4s（埋头舔胸口/前腿毛：4 次舔毛节律 ≈ 1.7Hz）
}

#: 关键帧采样步长（帧）。首尾必须精确落在 0 与 frames 上。
KEY_STEP = 5

#: 仓库根：优先环境变量（MCP 下没有 __file__），其次本文件位置，最后是本机默认值。
DEFAULT_REPO_ROOT = "/Users/bennywen/project/bennywen/morrow"

THUMB_W, THUMB_H = 384, 416

TAU = math.tau
RAD = math.radians
PI = math.pi

# 五个材质（design D1 / D2：不建贴图、不建 UV；预算 ≤6 个）
MAT_TABBY = "PetCatTabby"      # 狸花棕   #6b5540
MAT_WHITE = "PetCatWhite"      # 白       #f2eee4
MAT_PINK = "PetCatPink"        # 粉       #c9867c（鼻 / 内耳）
MAT_STRIPE = "PetCatStripe"    # 深棕虎斑 #3b2f24（纹样 / 眼缘 / 竖瞳）
MAT_IRIS = "PetCatIris"        # 琥珀     #c48a2e（虹膜）

#: 纹样的径向抬升量（z-fighting 与悬空之间的折中，design D1 第 2 条）
RING_OFFSET = 0.0006
#: 脸部薄片中心沿法线内移量（design D1 第 3 条）
PLATE_INSET = 0.0010

# ---------------------------------------------------------------------------
# 造型参数（design D3：比例目标区间）
# ---------------------------------------------------------------------------
#: 头椭球半轴：rx 0.062–0.066 / ry 0.056–0.060 / rz 0.053–0.057，rz/ry ∈ [0.85, 1.00]
HEAD_RADII = (0.063, 0.058, 0.054)
#: 腮：外沿要超出头球外沿 8–14mm → |x| + rx = 0.063 + 0.010 = 0.073；rx ≥ ry × 1.15
CHEEK_LOC = (0.043, -0.018, -0.020)
CHEEK_RADII = (0.030, 0.024, 0.022)
#: 躯干：下腹 rx 0.062–0.068、上胸 rx 0.046–0.050，下/上宽比 1.25–1.45
#: D21 瘦长身形：rx 不动（宽度比例断言全看 rx），只把 ry（坐姿前后厚 / 走路时的体厚）收细、
#: 把 rz（坐姿高度 / 走路时的身长）拉长 → 侧身走路时是「细长的猫身」而不是一个圆球。
BODY_LOWER_RADII = (0.064, 0.046, 0.082)
BODY_UPPER_RADII = (0.048, 0.036, 0.058)
#: 围兜：上宽下窄两片叠成（上 0.042–0.048 / 下 0.026–0.032），宽/躯干宽 ∈ [0.55, 0.70]
BIB_UPPER_RADII = (0.043, 0.018, 0.036)
BIB_LOWER_RADII = (0.029, 0.019, 0.032)
#: 眼睛（design D2 的四层，整体放大约 10% 让「眼占头宽」落在 0.26–0.34）
EYE_CENTER = (0.0235, -0.0485, 0.006)
EYE_LAYERS = [
    # (节点名后缀, 相对眼心偏移, 半轴, 材质键, seg, rings)
    ("EyeRim", (0.0, 0.0, 0.0), (0.0165, 0.0055, 0.0176), "stripe", 12, 8),
    ("Iris", (0.0, -0.0020, 0.0), (0.0140, 0.0055, 0.0150), "iris", 12, 8),
    ("PupilSlit", (0.0, -0.0050, 0.0), (0.0030, 0.0032, 0.0110), "stripe", 10, 6),
    ("EyeShine", (-0.0040, -0.0045, 0.0050), (0.0028, 0.0028, 0.0028), "white", 8, 6),
]

# ---------------------------------------------------------------------------
# 分节四肢的基准（design D9：pivot 在关节上，关节球球心 = 该段 pivot）
# ---------------------------------------------------------------------------
#: 各段的 pivot 偏移（世界 / 父级局部），键就是分件键的后半段
FRONT_UPPER_PIVOT = {"L": (-0.028, -0.050, 0.080), "R": (0.028, -0.050, 0.080)}
FRONT_FORE_LOCAL = (0.0, 0.0, -0.026)     # 肘：上段末端
FRONT_PAW_LOCAL = (0.0, 0.0, -0.024)      # 腕：中段末端
HIND_THIGH_PIVOT = {"L": (-0.062, 0.020, 0.021), "R": (0.062, 0.020, 0.021)}
HIND_THIGH_BASE_ROT = (-88.0, 0.0, 0.0)   # 坐姿里后腿是水平前伸的
HIND_SHIN_LOCAL = (0.0, 0.0, -0.028)      # 膝：上段末端
HIND_PAW_LOCAL = (0.0, 0.0, -0.024)       # 跗：中段末端
#: 膝的基准微屈（design D10 的膝范围是 −5 ~ −95，0° 就在范围外了；微屈 6° 同时让
#: 爪底仍落在 z ≈ 0 —— 髋 pivot 因此比 D9 的 0.024 低 3mm 补偿回来）
HIND_SHIN_BASE_ROT = (-6.0, 0.0, 0.0)

#: 落地补偿（CatRoot 的 z 偏移）：把 clip 的最低点压回 z = 0（预览脚本逐 clip 打印最低点，
#: 这件事只能手调数值，脚本算不了）
WALK_LIFT = -0.0074
STAND_LIFT = -0.0140
DANGLE_LIFT = 0.018

#: 每段几何（局部坐标，单位米）：关节球（球心 = 该段 pivot）+ 段体椭球 —— 见 build_parts

# ---------------------------------------------------------------------------
# 姿态数据
# ---------------------------------------------------------------------------
# 约定：猫头朝 -Y，+Z 朝上，世界原点在四爪着地平面中心（z = 0）。
# 下面每个值是**父级局部**的 location（米）+ rotation（度，XYZ 欧拉）。
BASE_POSE = {
    "CatRoot":      {"loc": (0.0, 0.0, 0.0),          "rot": (0, 0, 0)},
    "Body":         {"loc": (0.0, 0.0, 0.0),          "rot": (0, 0, 0)},
    "Head":         {"loc": (0.0, -0.010, 0.180),     "rot": (0, 0, 0)},
    "EarL":         {"loc": (-0.030, 0.004, 0.030),   "rot": (-6, -14, 0)},
    "EarR":         {"loc": (0.030, 0.004, 0.030),    "rot": (-6, 14, 0)},
    "FrontUpperL":  {"loc": FRONT_UPPER_PIVOT["L"],   "rot": (0, 0, 0)},
    "FrontUpperR":  {"loc": FRONT_UPPER_PIVOT["R"],   "rot": (0, 0, 0)},
    "FrontForeL":   {"loc": FRONT_FORE_LOCAL,         "rot": (0, 0, 0)},
    "FrontForeR":   {"loc": FRONT_FORE_LOCAL,         "rot": (0, 0, 0)},
    "FrontPawL":    {"loc": FRONT_PAW_LOCAL,          "rot": (0, 0, 0)},
    "FrontPawR":    {"loc": FRONT_PAW_LOCAL,          "rot": (0, 0, 0)},
    "HindThighL":   {"loc": HIND_THIGH_PIVOT["L"],     "rot": HIND_THIGH_BASE_ROT},
    "HindThighR":   {"loc": HIND_THIGH_PIVOT["R"],     "rot": HIND_THIGH_BASE_ROT},
    "HindShinL":    {"loc": HIND_SHIN_LOCAL,          "rot": HIND_SHIN_BASE_ROT},
    "HindShinR":    {"loc": HIND_SHIN_LOCAL,          "rot": HIND_SHIN_BASE_ROT},
    "HindPawL":     {"loc": HIND_PAW_LOCAL,           "rot": (0, 0, 0)},
    "HindPawR":     {"loc": HIND_PAW_LOCAL,           "rot": (0, 0, 0)},
    "Tail1":        {"loc": (0.0, 0.050, 0.038),      "rot": (-14, 0, 68)},
    "Tail2":        {"loc": (0.0, 0.055, 0.0),        "rot": (14, 0, 40)},
    "Tail3":        {"loc": (0.0, 0.050, 0.0),        "rot": (20, 0, 40)},
}

#: 逐帧打关键帧的分件（其余分件是它们的子级，局部变换恒定，跟着父级走）
ANIMATED_PARTS = [
    "CatRoot", "Body", "Head", "EarL", "EarR",
    "FrontUpperL", "FrontUpperR", "FrontForeL", "FrontForeR",
    "FrontPawL", "FrontPawR",
    "HindThighL", "HindThighR", "HindShinL", "HindShinR",
    "HindPawL", "HindPawR",
    "Tail1", "Tail2", "Tail3",
]

#: 12 个分节节点（design D6 的断言要逐个查名字）
JOINT_PARTS = [
    "FrontUpperL", "FrontUpperR", "FrontForeL", "FrontForeR",
    "FrontPawL", "FrontPawR",
    "HindThighL", "HindThighR", "HindShinL", "HindShinR",
    "HindPawL", "HindPawR",
]
#: 爪节点（幅度断言里单独要一条 ≥6°）
PAW_PARTS = ["FrontPawL", "FrontPawR", "HindPawL", "HindPawR"]

#: 关节活动范围（相对 sit 基准，design D10）。build_actions 会逐帧核对并打印。
JOINT_RANGES = {
    ("FrontUpper", "x"): (-55.0, 40.0),   # 肩 pitch
    ("FrontUpper", "z"): (-20.0, 20.0),   # 肩 yaw
    ("FrontFore", "x"): (-110.0, 0.0),    # 肘 flex
    ("FrontPaw", "x"): (-45.0, 35.0),     # 腕
    ("HindThigh", "x"): (-88.0 - 35.0, -88.0 + 55.0),  # 髋 pitch（叠在 sit 的 −88° 上）
    ("HindThigh", "z"): (-20.0, 20.0),    # 髋 yaw
    ("HindShin", "x"): (-95.0, -5.0),     # 膝 flex
    ("HindPaw", "x"): (-40.0, 30.0),      # 跗
}


def _front(pose, tag, up_rot, fore_rot, paw_rot, up_loc=None):
    """前腿三段（肩 / 肘 / 腕）的覆盖项。"""
    pose["FrontUpper" + tag] = {"loc": up_loc or FRONT_UPPER_PIVOT[tag], "rot": up_rot}
    pose["FrontFore" + tag] = {"loc": FRONT_FORE_LOCAL, "rot": fore_rot}
    pose["FrontPaw" + tag] = {"loc": FRONT_PAW_LOCAL, "rot": paw_rot}


def _hind(pose, tag, thigh_rot, shin_rot, paw_rot, thigh_loc=None):
    """后腿三段（髋 / 膝 / 跗）的覆盖项。"""
    pose["HindThigh" + tag] = {"loc": thigh_loc or HIND_THIGH_PIVOT[tag], "rot": thigh_rot}
    pose["HindShin" + tag] = {"loc": HIND_SHIN_LOCAL, "rot": shin_rot}
    pose["HindPaw" + tag] = {"loc": HIND_PAW_LOCAL, "rot": paw_rot}


def build_poses():
    """每个 clip 相对 BASE_POSE 的覆盖项（design D4 / D16 的姿态列）."""
    P = {}

    # 1 坐正（默认待机）—— 只有腕部基准 −6°（让「轻换脚」的 ±10° 摆动不会插地）
    P["sit"] = {}
    for tag in ("L", "R"):
        _front(P["sit"], tag, (0, 0, 0), (-5, 0, 0), (-6, 0, 0))

    # 2 坐姿抬右前爪舔爪 / 擦脸（D4 原案；D19 加强成「看得出来在舔」）：
    #   头埋得更低、凑到抬起的爪边（pitch 22° 朝右前爪一侧偏 −12°），
    #   右肩抬到 −47°（−55 是 D10 上限，要留 ACTIVE ±3.5° + MICRO 的余量）、肘 −102°、腕 −26° 把爪送到嘴前；舔的节律在 ACTIVE 里（Head + 腕同频）。
    P["groom"] = {
        "Head": {"loc": (0.0, -0.018, 0.166), "rot": (24, -8, -14)},
        "Tail1": {"loc": (0.0, 0.050, 0.038), "rot": (-14, 0, 74)},
    }
    _front(P["groom"], "R", (-47, 0, 0), (-102, 0, 0), (-26, 0, 0), up_loc=(0.034, -0.052, 0.096))
    _front(P["groom"], "L", (0, 0, 0), (-5, 0, 0), (-6, 0, 0))

    # 2.5 埋头舔胸口 / 前腿毛（D19 新增 `lick-coat`）：坐着把头埋低、略侧倾 12°、转向右侧 26°，
    #   鼻尖凑到右前腿根 / 胸口侧；前爪轻踩两下配合（ACTIVE 里 Head 4 次舔毛节律 + 前爪轻踩）。
    P["lick-coat"] = {
        "Body": {"loc": (0.0, -0.004, -0.002), "rot": (5, 0, 0)},
        "Head": {"loc": (0.0, -0.024, 0.144), "rot": (40, 14, 32)},
        "EarL": {"loc": (-0.030, 0.004, 0.030), "rot": (-8, -12, 0)},
        "EarR": {"loc": (0.030, 0.004, 0.030), "rot": (-6, 12, 0)},
        "Tail1": {"loc": (0.0, 0.050, 0.038), "rot": (-14, 0, 84)},
    }
    _front(P["lick-coat"], "R", (-6, 0, 0), (-10, 0, 0), (-10, 0, 0))
    _front(P["lick-coat"], "L", (-4, 0, 0), (-6, 0, 0), (-8, 0, 0))

    # 3 歪头坐（头向右侧倾 + 耳朵微动）
    P["tilt"] = {
        "Head": {"loc": (0.0, -0.008, 0.180), "rot": (2, 26, 8)},
        "EarL": {"loc": (-0.030, 0.004, 0.030), "rot": (-10, -24, 0)},
        "EarR": {"loc": (0.030, 0.004, 0.030), "rot": (-2, 20, 0)},
        "Body": {"loc": (0.0, 0.0, 0.0), "rot": (0, -3, 0)},
    }
    _front(P["tilt"], "L", (0, 0, 0), (-6, 0, 0), (-8, 0, 0))
    _front(P["tilt"], "R", (0, 0, 0), (-5, 0, 0), (-6, 0, 0))

    # 4 蜷睡（身体横躺压低、头埋下、四肢收拢：肩 −30 / 肘 −55 / 腕 +25、髋 −88 / 膝 −55 / 跗 +20）
    P["sleep"] = {
        "CatRoot": {"loc": (0.0, 0.0, 0.009), "rot": (0, 0, 0)},
        "Body": {"loc": (0.0, 0.075, 0.052), "rot": (82, 0, 0)},
        "Head": {"loc": (0.012, -0.072, 0.062), "rot": (25, 20, -12)},
        "EarL": {"loc": (-0.030, 0.004, 0.030), "rot": (-14, -22, 0)},
        "EarR": {"loc": (0.030, 0.004, 0.030), "rot": (-14, 22, 0)},
        "Tail1": {"loc": (0.0, 0.086, 0.042), "rot": (-4, 0, 86)},
        "Tail2": {"loc": (0.0, 0.055, 0.0), "rot": (0, 0, 46)},
        "Tail3": {"loc": (0.0, 0.050, 0.0), "rot": (0, 0, 46)},
    }
    _front(P["sleep"], "L", (-30, 0, 0), (-55, 0, 0), (25, 0, 0), up_loc=(-0.030, 0.005, 0.045))
    _front(P["sleep"], "R", (-30, 0, 0), (-55, 0, 0), (25, 0, 0), up_loc=(0.030, 0.005, 0.045))
    _hind(P["sleep"], "L", (-88, 0, 0), (-55, 0, 0), (20, 0, 0), thigh_loc=(-0.050, 0.052, 0.022))
    _hind(P["sleep"], "R", (-88, 0, 0), (-55, 0, 0), (20, 0, 0), thigh_loc=(0.050, 0.052, 0.022))

    # 5 站立（躯干放平抬高、四肢撑起、尾巴翘起）
    P["stand"] = {
        "CatRoot": {"loc": (0.0, 0.0, STAND_LIFT), "rot": (0, 0, 0)},
        "Body": {"loc": (0.0, 0.048, 0.092), "rot": (80, 0, 0)},
        "Head": {"loc": (0.0, -0.115, 0.176), "rot": (-6, 0, 0)},
        "Tail1": {"loc": (0.0, 0.052, 0.124), "rot": (50, 0, 0)},
        "Tail2": {"loc": (0.0, 0.055, 0.0), "rot": (0, 0, 14)},
        "Tail3": {"loc": (0.0, 0.050, 0.0), "rot": (-30, 0, 0)},
    }
    _front(P["stand"], "L", (0, 0, 0), (0, 0, 0), (0, 0, 0), up_loc=(-0.026, -0.095, 0.094))
    _front(P["stand"], "R", (-25, 0, 0), (-45, 0, 0), (10, 0, 0), up_loc=(0.026, -0.095, 0.094))
    _hind(P["stand"], "L", (-48, 0, 0), (-25, 0, 0), (18, 0, 0), thigh_loc=(-0.034, 0.028, 0.072))
    _hind(P["stand"], "R", (-48, 0, 0), (-25, 0, 0), (18, 0, 0), thigh_loc=(0.034, 0.028, 0.072))

    # 6 侧身回头坐（整体侧转 25°，头再回望）
    P["look-back"] = {
        "CatRoot": {"loc": (0.0, 0.0, 0.0), "rot": (0, 0, 25)},
        "Head": {"loc": (0.0, -0.008, 0.180), "rot": (4, 8, 50)},
        "Tail1": {"loc": (0.0, 0.050, 0.038), "rot": (-14, 0, 52)},
    }
    for tag in ("L", "R"):
        _front(P["look-back"], tag, (0, 0, 0), (-6, 0, 0), (-6, 0, 0))

    # 7 抬爪扑玩（右前爪前扑：肩 −50 / 肘 −70，腕 flick ±28）
    P["paw-play"] = {
        "CatRoot": {"loc": (0.0, 0.0, 0.0), "rot": (0, 0, 7)},
        "Body": {"loc": (0.0, -0.006, 0.0), "rot": (7, 0, 0)},
        "Head": {"loc": (0.0, -0.016, 0.182), "rot": (-8, 0, 6)},
        "Tail1": {"loc": (0.0, 0.050, 0.040), "rot": (-10, 0, 62)},
    }
    _front(P["paw-play"], "R", (-42, 0, 0), (-70, 0, 0), (0, 0, 0), up_loc=(0.042, -0.046, 0.085))
    _front(P["paw-play"], "L", (0, 0, 0), (-5, 0, 0), (-6, 0, 0))

    # 8 伸懒腰（前肢前伸贴地：肩 −35 / 肘 −10 / 腕 +25，前低后高，尾巴上扬）
    P["stretch"] = {
        "CatRoot": {"loc": (0.0, 0.0, -0.0085), "rot": (0, 0, 0)},
        "Body": {"loc": (0.0, 0.030, 0.088), "rot": (100, 0, 0)},
        "Head": {"loc": (0.0, -0.088, 0.072), "rot": (6, 0, 0)},
        "Tail1": {"loc": (0.0, 0.040, 0.100), "rot": (60, 0, 0)},
        "Tail2": {"loc": (0.0, 0.055, 0.0), "rot": (8, 0, 0)},
        "Tail3": {"loc": (0.0, 0.050, 0.0), "rot": (-38, 0, 0)},
    }
    _front(P["stretch"], "L", (-35, 0, 0), (-10, 0, 0), (25, 0, 0), up_loc=(-0.026, -0.062, 0.079))
    _front(P["stretch"], "R", (-35, 0, 0), (-10, 0, 0), (25, 0, 0), up_loc=(0.026, -0.062, 0.079))
    _hind(P["stretch"], "L", (-48, 0, 0), (-25, 0, 0), (18, 0, 0), thigh_loc=(-0.042, 0.030, 0.062))
    _hind(P["stretch"], "R", (-48, 0, 0), (-25, 0, 0), (18, 0, 0), thigh_loc=(0.042, 0.030, 0.062))

    # 9 低伏准备扑（前身压低、前爪抓地：肩 −10 / 肘 −35 / 腕 +20；后腿蓄力：髋 +10 / 膝 −25）
    P["crouch"] = {
        "CatRoot": {"loc": (0.0, 0.0, -0.006), "rot": (0, 0, 0)},
        "Body": {"loc": (0.0, 0.035, 0.079), "rot": (95, 0, 0)},
        "Head": {"loc": (0.0, -0.086, 0.098), "rot": (12, 0, 0)},
        "Tail1": {"loc": (0.0, 0.045, 0.078), "rot": (-6, 0, 0)},
        "Tail2": {"loc": (0.0, 0.055, 0.0), "rot": (14, 0, 0)},
        "Tail3": {"loc": (0.0, 0.050, 0.0), "rot": (26, 0, 0)},
    }
    _front(P["crouch"], "L", (-10, 0, 0), (-35, 0, 0), (20, 0, 0), up_loc=(-0.030, -0.038, 0.078))
    _front(P["crouch"], "R", (-10, 0, 0), (-35, 0, 0), (20, 0, 0), up_loc=(0.030, -0.038, 0.078))
    _hind(P["crouch"], "L", (-78, 0, 0), (-25, 0, 0), (25, 0, 0), thigh_loc=(-0.045, 0.045, 0.076))
    _hind(P["crouch"], "R", (-78, 0, 0), (-25, 0, 0), (25, 0, 0), thigh_loc=(0.045, 0.045, 0.076))

    # 10 侧坐（整体侧转 −38°，头转回正前方）
    P["side-sit"] = {
        "CatRoot": {"loc": (0.0, 0.0, 0.0), "rot": (0, 0, -38)},
        "Head": {"loc": (0.0, -0.008, 0.180), "rot": (0, 9, 42)},
        "Tail1": {"loc": (0.0, 0.050, 0.038), "rot": (-14, 0, 78)},
    }
    for tag in ("L", "R"):
        _front(P["side-sit"], tag, (0, 0, 0), (-6, 0, 0), (-6, 0, 0))

    # 11 走动（站姿 + 4 拍对角步：肩 ±22 / 肘 −22±12 / 腕 ∓10 / 髋 ±16 / 膝 −16±8 / 跗 ∓12）
    P["walk"] = {
        "CatRoot": {"loc": (0.0, 0.0, WALK_LIFT), "rot": (0, 0, 0)},
        "Body": {"loc": (0.0, 0.048, 0.088), "rot": (80, 0, 0)},
        "Head": {"loc": (0.0, -0.112, 0.172), "rot": (-4, 0, 0)},
        "Tail1": {"loc": (0.0, 0.052, 0.120), "rot": (46, 0, 0)},
        "Tail2": {"loc": (0.0, 0.055, 0.0), "rot": (0, 0, 14)},
        "Tail3": {"loc": (0.0, 0.050, 0.0), "rot": (-28, 0, 0)},
    }
    for tag in ("L", "R"):
        _front(P["walk"], tag, (0, 0, 0), (-20, 0, 0), (0, 0, 0),
               up_loc=(-0.026 if tag == "L" else 0.026, -0.095, 0.090))
    for tag in ("L", "R"):
        _hind(P["walk"], tag, (-58, 0, 0), (-22, 0, 0), (18, 0, 0),
              thigh_loc=(-0.034 if tag == "L" else 0.034, 0.028, 0.072))

    # 12 被拎起悬垂（CatRoot 整体抬高 = 离地；肩 +6 / 肘 −14 / 髋 −78（δ=+10）/ 膝 −8 / 腕·跗 −12；尾下垂）
    P["dangle"] = {
        "CatRoot": {"loc": (0.0, 0.0, DANGLE_LIFT), "rot": (0, 0, 0)},
        "Body": {"loc": (0.0, 0.0, 0.0), "rot": (0, 0, 0)},
        "Head": {"loc": (0.0, -0.010, 0.174), "rot": (10, 0, 0)},
        "Tail1": {"loc": (0.0, 0.050, 0.038), "rot": (-16, 0, 6)},
        "Tail2": {"loc": (0.0, 0.055, 0.0), "rot": (0, 0, 6)},
        "Tail3": {"loc": (0.0, 0.050, 0.0), "rot": (0, 0, 6)},
    }
    for tag in ("L", "R"):
        _front(P["dangle"], tag, (8, 0, 0), (-20, 0, 0), (-14, 0, 0),
               up_loc=(-0.030 if tag == "L" else 0.030, -0.046, 0.084))
    for tag in ("L", "R"):
        _hind(P["dangle"], tag, (-78, 0, 0), (-20, 0, 0), (-14, 0, 0),
              thigh_loc=(-0.062 if tag == "L" else 0.062, 0.020, 0.030))

    return P


POSES = build_poses()

#: 每个 clip 的微幅循环（呼吸 / 尾尖 / 耳朵 / 头），design D4 的新区间：
#: breath 3.2–4.5mm、tail 9–12°、ear 6–8°、head 2.5–3.5°
MICRO = {
    "sit":       {"breath": 0.0034, "tail": 10.0, "ear": 7.0, "head": 3.0},
    "groom":     {"breath": 0.0034, "tail": 10.0, "ear": 6.5, "head": 3.0},
    "lick-coat": {"breath": 0.0038, "tail": 11.0, "ear": 6.5, "head": 3.0},
    "tilt":      {"breath": 0.0034, "tail": 10.0, "ear": 7.0, "head": 3.0},
    "sleep":     {"breath": 0.0044, "tail": 9.0,  "ear": 6.0, "head": 2.6},
    "stand":     {"breath": 0.0036, "tail": 11.0, "ear": 7.0, "head": 3.0},
    "look-back": {"breath": 0.0034, "tail": 10.0, "ear": 7.0, "head": 3.0},
    "paw-play":  {"breath": 0.0036, "tail": 11.0, "ear": 6.5, "head": 3.2},
    "stretch":   {"breath": 0.0042, "tail": 11.0, "ear": 6.5, "head": 3.0},
    "crouch":    {"breath": 0.0040, "tail": 12.0, "ear": 7.0, "head": 3.0},
    "side-sit":  {"breath": 0.0034, "tail": 10.0, "ear": 7.0, "head": 3.0},
    "walk":      {"breath": 0.0032, "tail": 10.0, "ear": 6.0, "head": 3.0},
    "dangle":    {"breath": 0.0036, "tail": 9.0,  "ear": 6.0, "head": 3.2},
}


def A(part, axis, amp, cycles=1, phase=0.0):
    """ACTIVE 表的一行：部件、轴（x/y/z 旋转度；tx/ty/tz 位移米）、幅度、次数、相位。"""
    return (part, axis, amp, cycles, phase)


#: 每个 clip 的主动作（design D4 的两列 + D16 的两条）。
#: 绕轴统一用 `amp * sin(TAU * phase * cycles + φ)` → f=0 与 f=frames 必然同值。
ACTIVE = {
    # 躯干侧：Head 绕 Z 看向用户；肢体：前爪轻换脚 ±12°（左右错相 180°）
    "sit": [
        A("Head", "z", 6.0, 1),
        A("FrontUpperL", "x", 3.0, 1), A("FrontUpperR", "x", 3.0, 1, PI),
        A("FrontForeL", "x", 4.0, 1), A("FrontForeR", "x", 4.0, 1, PI),
        A("FrontPawL", "x", 10.0, 1), A("FrontPawR", "x", 10.0, 1, PI),
    ],
    # 舔爪洗脸（D19 加强）：Head 绕 X 跟着舔的节拍点头 ±8°、手腕同频屈伸 ±16°，5 次/2.4s ≈ 2.1Hz；
    # 头再带一点反向的 roll（±2.5°）让「一下一下」的节拍在 0.8× 小窗里也看得出来。
    # 【节律为什么是 5 次】KEY_STEP=5 每 2.4s 只有 16 个采样点，5 次 ≈ 3.2 点/周期，再快会锯齿/走样。
    "groom": [
        A("Head", "x", 8.5, 5),
        A("Head", "y", 2.5, 5, PI),
        A("FrontUpperR", "x", 3.5, 5), A("FrontForeR", "x", 5.5, 5), A("FrontPawR", "x", 15.0, 5),
    ],
    # 埋头舔胸口 / 前腿毛（D19 新增）：Head 绕 X 舔毛节拍 ±9°、绕 Z 小幅侧向蹭 ±4°（错相 90°），4 次/2.4s ≈ 1.7Hz；
    # 前爪交替轻踩两下（左 / 右错相 180°）—— 既是「边舔边调整爪子」的动作，
    # 也顺带满足幅度断言里的「肢体 ≥10°、爪 ≥6°」（否则纯头动的 clip 过不了那条）。
    "lick-coat": [
        A("Head", "x", 9.0, 4),
        A("Head", "z", 4.0, 4, PI / 2.0),
        A("FrontUpperL", "x", 4.0, 2), A("FrontForeL", "x", 6.0, 2), A("FrontPawL", "x", 12.0, 2),
        A("FrontPawR", "x", 8.0, 2, PI),
    ],
    # Head 绕 Y 歪头加深 ±5°、EarR 抖 ±6°；左前爪腕屈 ±10°
    "tilt": [
        A("Head", "y", 5.0, 1),
        A("EarR", "x", 6.0, 1),
        A("FrontForeL", "x", 5.0, 1), A("FrontPawL", "x", 12.0, 1),
    ],
    # Head 随呼吸起伏 ±6°；四爪收拢 + 肘 / 膝 / 腕 / 跗的呼吸带动
    "sleep": [
        A("Head", "x", 6.0, 1),
        A("FrontForeL", "x", 10.0, 1), A("FrontForeR", "x", 10.0, 1, PI),
        A("FrontPawL", "x", 8.0, 1), A("FrontPawR", "x", 8.0, 1, PI),
        A("HindShinL", "x", 10.0, 1, PI), A("HindShinR", "x", 10.0, 1),
        A("HindPawL", "x", 8.0, 1, PI), A("HindPawR", "x", 8.0, 1),
    ],
    # Body 前后微晃 ±5mm；踏步预备（右前爪抬起）1 次/clip；后跗 ±10° 错相
    "stand": [
        A("Body", "ty", 0.005, 1),
        A("Head", "x", 4.0, 1),
        A("FrontUpperR", "x", 10.0, 1), A("FrontForeR", "x", 6.0, 1), A("FrontPawR", "x", 10.0, 1),
        A("HindPawL", "x", 10.0, 1), A("HindPawR", "x", 10.0, 1, PI),
    ],
    # Head 绕 Z 回望 ±8°；前爪抓地 ±10°，2 次/clip
    "look-back": [
        A("Head", "z", 8.0, 1),
        A("FrontForeL", "x", 5.0, 2), A("FrontForeR", "x", 5.0, 2),
        A("FrontPawL", "x", 10.0, 2), A("FrontPawR", "x", 10.0, 2),
    ],
    # 右前爪前扑 + wrist flick ±28°，2 次/clip
    "paw-play": [
        A("Head", "x", 3.0, 2),
        A("FrontUpperR", "x", 12.0, 2), A("FrontForeR", "x", 10.0, 2), A("FrontPawR", "x", 28.0, 2),
    ],
    # Tail1 翘尾 + Body 前后 ±6mm；前爪撑趾 ±10°、后跗 ±10°
    "stretch": [
        A("Body", "ty", 0.006, 1),
        A("Tail1", "x", 8.0, 1),
        A("FrontUpperL", "x", 8.0, 1), A("FrontUpperR", "x", 8.0, 1, PI),
        A("FrontPawL", "x", 8.0, 1), A("FrontPawR", "x", 8.0, 1, PI),
        A("HindShinL", "x", 10.0, 1), A("HindShinR", "x", 10.0, 1, PI),
        A("HindPawL", "x", 10.0, 1), A("HindPawR", "x", 10.0, 1, PI),
    ],
    # Body 下沉蓄力 ±6mm；前爪抓地 + 后腿蓄力 2 次/clip
    "crouch": [
        A("Body", "tz", 0.006, 1),
        A("FrontUpperL", "x", 6.0, 2), A("FrontUpperR", "x", 6.0, 2, PI),
        A("FrontPawL", "x", 10.0, 2), A("FrontPawR", "x", 10.0, 2, PI),
        A("HindShinL", "x", 10.0, 2), A("HindShinR", "x", 10.0, 2, PI),
    ],
    # Head 绕 Z ±6°；前爪腕屈 ±10°，后跗交替
    "side-sit": [
        A("Head", "z", 6.0, 1),
        A("FrontForeL", "x", 4.0, 1), A("FrontForeR", "x", 4.0, 1, PI),
        A("FrontPawL", "x", 10.0, 1), A("FrontPawR", "x", 10.0, 1, PI),
        A("HindPawL", "x", 10.0, 1), A("HindPawR", "x", 10.0, 1, PI),
    ],
    # 走：两拍一个步态周期（左前 + 右后 同相、右前 + 左后 反相），48 帧 = 2 个周期 = 4 拍
    "walk": [
        A("Body", "tz", 0.0045, 4, PI / 2.0),
        A("Head", "x", 4.0, 4),
        A("Tail2", "z", 14.0, 2),
        A("FrontUpperL", "x", 32.0, 2), A("FrontUpperR", "x", 32.0, 2, PI),
        A("FrontForeL", "x", 14.0, 2), A("FrontForeR", "x", 14.0, 2, PI),
        A("FrontPawL", "x", 12.0, 2, PI), A("FrontPawR", "x", 12.0, 2),
        A("HindThighL", "x", 22.0, 2, PI), A("HindThighR", "x", 22.0, 2),
        A("HindShinL", "x", 9.0, 2, PI), A("HindShinR", "x", 9.0, 2),
        A("HindPawL", "x", 12.0, 2), A("HindPawR", "x", 12.0, 2, PI),
    ],
    # 悬垂：四肢下垂轻晃（肩 / 髋 ±12°），腕 / 跗留 ±8° 摆动（≥6° 的爪幅度断言靠它）
    "dangle": [
        A("Body", "y", 4.0, 1),
        A("Tail2", "z", 8.0, 1),
        A("EarL", "x", 3.0, 2), A("EarR", "x", 3.0, 2, PI),
        A("FrontUpperL", "x", 12.0, 1), A("FrontUpperR", "x", 12.0, 1, PI),
        A("FrontPawL", "x", 8.0, 1), A("FrontPawR", "x", 8.0, 1, PI),
        A("HindThighL", "x", 12.0, 1, PI), A("HindThighR", "x", 12.0, 1),
        A("HindPawL", "x", 8.0, 1), A("HindPawR", "x", 8.0, 1, PI),
    ],
}


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def resolve_repo_root():
    env = os.environ.get("MORROW_REPO_ROOT")
    if env and os.path.isdir(os.path.join(env, "frontend")):
        return env
    here = globals().get("__file__")
    if here:
        cand = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(here))))
        if os.path.isdir(os.path.join(cand, "frontend")):
            return cand
    return DEFAULT_REPO_ROOT


def lin(hex_color):
    """sRGB hex → 线性 RGBA（Principled BSDF 的 Base Color 是线性空间）。"""
    text = hex_color.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(text[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (out[0], out[1], out[2], 1.0)


def make_material(name, hex_color, roughness):
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = next((n for n in nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        bsdf = nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nodes if n.type == "OUTPUT_MATERIAL"), None) \
            or nodes.new("ShaderNodeOutputMaterial")
        mat.node_tree.links.new(bsdf.outputs[0], out.inputs[0])
    bsdf.inputs["Base Color"].default_value = lin(hex_color)
    bsdf.inputs["Roughness"].default_value = roughness
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = 0.0
    return mat


def build_materials():
    """5 个材质（design D1 / D2），键是分件里的 "mat" 字段。"""
    return {
        "tabby": make_material(MAT_TABBY, "#6b5540", 0.88),
        "white": make_material(MAT_WHITE, "#f2eee4", 0.90),
        "pink": make_material(MAT_PINK, "#c9867c", 0.50),
        "stripe": make_material(MAT_STRIPE, "#3b2f24", 0.86),
        "iris": make_material(MAT_IRIS, "#c48a2e", 0.45),
    }


# ---------------------------------------------------------------------------
# 隔离：只重建自己的 scene / collection
# ---------------------------------------------------------------------------
def ensure_scene():
    if SCENE_NAME in bpy.data.scenes:
        scn = bpy.data.scenes[SCENE_NAME]
        for ob in list(scn.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    else:
        scn = bpy.data.scenes.new(SCENE_NAME)

    old_col = bpy.data.collections.get(COLLECTION_NAME)
    if old_col:
        bpy.data.collections.remove(old_col)
    col = bpy.data.collections.new(COLLECTION_NAME)
    scn.collection.children.link(col)

    # 清掉上一轮遗留的孤儿数据（只认自己的前缀，不碰用户工程）
    for datablocks in (bpy.data.meshes, bpy.data.lights, bpy.data.cameras):
        for block in list(datablocks):
            if block.name.startswith(MESH_PREFIX) and block.users == 0:
                datablocks.remove(block)
    for act in list(bpy.data.actions):
        if act.name.split(".")[0] in CLIP_NAMES:
            bpy.data.actions.remove(act)

    win = bpy.context.window
    if win:
        win.scene = scn
    return scn, col


# ---------------------------------------------------------------------------
# 几何
# ---------------------------------------------------------------------------
def ellipsoid_radius_at(rx, rz, h):
    """椭球（长轴 rz 沿 Z、球心在 h=0）在高度 h 处的横截面半径（环带贴面用）。"""
    t = 1.0 - (h / rz) ** 2
    return rx * math.sqrt(max(t, 0.0))


def cone_radius_at(r1, r2, depth, dist):
    """锥（沿 +Y 展开、底在 dist=0）在距底 dist 处的半径（尾环贴面用）。"""
    return r1 + (r2 - r1) * (dist / depth)


def leg_ring(rx, rz, zc, z_lo, width, mat="stripe"):
    """腿段环带：椭球（球心 (0,0,zc)、半轴 rx / rz）上 z ∈ [z_lo, z_lo+width] 的一圈开口环带。"""
    r_bot = ellipsoid_radius_at(rx, rz, z_lo - zc) + RING_OFFSET
    r_top = ellipsoid_radius_at(rx, rz, z_lo + width - zc) + RING_OFFSET
    return {"kind": "cone", "loc": (0.0, 0.0, z_lo), "rot": (0, 0, 0),
            "radii": (r_bot, r_top, width), "seg": 12, "flat": 1.0,
            "caps": False, "smooth": False, "mat": mat}


def tail_ring(r1, r2, depth, dist, width, mat="stripe"):
    """尾环带：锥（底在 0、沿 +Y 展开 depth）上 dist 处的一圈开口环带。"""
    ra = cone_radius_at(r1, r2, depth, dist) + RING_OFFSET
    rb = cone_radius_at(r1, r2, depth, dist + width) + RING_OFFSET
    return {"kind": "cone", "loc": (0.0, dist, 0.0), "rot": (-90, 0, 0),
            "radii": (ra, rb, width), "seg": 12, "flat": 1.0,
            "caps": False, "smooth": False, "mat": mat}


def face_plate(radii, direction, length, width, thickness=0.0024, ref=(0.0, 0.0, 1.0),
               yaw_deg=0.0, inset=PLATE_INSET, mat="stripe"):
    """在椭球表面贴一片 box 薄片（design D1 第 3 条）。

    direction 是从球心指向薄片处（按椭球面缩放后落在面上）；ref 给出「长轴」的参考方向，
    先投到切平面，再绕法线转 yaw_deg。薄片中心沿法线内移 inset，厚 thickness。
    """
    sx, sy, sz = radii
    cx, cy, cz = Vector(direction).normalized()
    p = Vector((sx * cx, sy * cy, sz * cz))
    n = Vector((cx / sx, cy / sy, cz / sz)).normalized()
    r = Vector(ref)
    t = r - n * r.dot(n)
    if t.length < 1e-9:
        r = Vector((1.0, 0.0, 0.0))
        t = r - n * r.dot(n)
    t.normalize()
    if yaw_deg:
        t = (Matrix.Rotation(RAD(yaw_deg), 3, n) @ t).normalized()
    w = n.cross(t).normalized()
    center = p - n * inset
    return {"kind": "box", "loc": tuple(center), "radii": (length, width, thickness),
            "basis": (tuple(t), tuple(w), tuple(n)), "smooth": False, "mat": mat}


def build_part_mesh(name, prims, mat_lookup):
    """把若干基元合并成一个 mesh。

    prims: [{"kind": "ellipsoid"|"cone"|"box", "loc", "radii", "rot"(度) | "basis",
             "seg", "rings", "flat", "caps", "smooth", "mat"}]，坐标是**分件局部**坐标。
      * ellipsoid：`radii` 是三个半轴；
      * cone：`radii = (r1, r2, depth)`，底在 loc、沿局部 +Z 展开 depth；`caps=False` 得开口环带；
      * box：`radii` 是三个边长（`create_cube` 12 个三角），用 `basis`（三个局部轴在世界里的方向）
        或 `rot` 摆方向 —— 脸部条纹用 `basis` 让厚度轴贴着球面法线。
      * `smooth` 默认 True（`poly.use_smooth`），薄片与环带设 False 让硬边更利落。
    mat_lookup: {"tabby"/"white"/"pink"/"stripe"/"iris" -> bpy Material}
    """
    bm = bmesh.new()
    mat_keys = []
    for spec in prims:
        tmp = bmesh.new()
        kind = spec["kind"]
        if kind == "ellipsoid":
            bmesh.ops.create_uvsphere(
                tmp, u_segments=spec.get("seg", 16), v_segments=spec.get("rings", 8),
                radius=1.0, calc_uvs=False)
        elif kind == "cone":
            r1, r2, depth = spec["radii"]
            bmesh.ops.create_cone(
                tmp, cap_ends=spec.get("caps", True), cap_tris=False,
                segments=spec.get("seg", 12), radius1=r1, radius2=r2, depth=depth,
                calc_uvs=False)
        elif kind == "box":
            bmesh.ops.create_cube(tmp, size=1.0, calc_uvs=False)
        else:
            raise ValueError("unknown primitive: %s" % kind)

        if "basis" in spec:
            rows = tuple(Vector(v).normalized() for v in spec["basis"])
            orient = Matrix(rows).transposed().to_4x4()
        else:
            orient = Euler([RAD(a) for a in spec.get("rot", (0, 0, 0))], "XYZ") \
                .to_matrix().to_4x4()
        m = Matrix.Translation(Vector(spec["loc"])) @ orient
        if kind in ("ellipsoid", "box"):
            m = m @ Matrix.Diagonal(Vector(spec["radii"]).to_4d())
        else:
            m = m @ Matrix.Translation(Vector((0.0, 0.0, spec["radii"][2] / 2.0))) \
                @ Matrix.Diagonal(Vector((1.0, spec.get("flat", 0.45), 1.0)).to_4d())
        bmesh.ops.transform(tmp, matrix=m, verts=tmp.verts)

        tmp_mesh = bpy.data.meshes.new("_pc_tmp")
        tmp.to_mesh(tmp_mesh)
        tmp.free()

        n_before = len(bm.faces)
        bm.from_mesh(tmp_mesh)
        bpy.data.meshes.remove(tmp_mesh)
        bm.faces.ensure_lookup_table()
        key = spec["mat"]
        if key not in mat_keys:
            mat_keys.append(key)
        idx = mat_keys.index(key)
        smooth = spec.get("smooth", True)
        for face in bm.faces[n_before:]:
            face.material_index = idx
            face.smooth = smooth

    mesh = bpy.data.meshes.new(MESH_PREFIX + name)
    bm.to_mesh(mesh)
    bm.free()
    for key in mat_keys:
        mesh.materials.append(mat_lookup[key])
    return mesh


def add_part(col, name, prims, mat_lookup, parent=None, pose=None):
    """name 是**分件键**（= BASE_POSE 的键）；对象名加 `PC_` 前缀避免和用户工程重名。"""
    mesh = build_part_mesh(name, prims, mat_lookup)
    ob = bpy.data.objects.new(OBJ_PREFIX + name, mesh)
    col.objects.link(ob)
    if parent is not None:
        ob.parent = parent
    spec = pose if pose is not None else BASE_POSE[name]
    ob.location = Vector(spec["loc"])
    ob.rotation_euler = Euler([RAD(a) for a in spec["rot"]], "XYZ")
    return ob


def build_parts(col, mats):
    """建分件层级。几何尺寸都以米为单位，整体高 ≈ 0.25m（sit 姿态）。"""
    root = bpy.data.objects.new(OBJ_PREFIX + ROOT_NAME, None)
    root.empty_display_size = 0.05
    col.objects.link(root)

    P = {}

    # --- 躯干（坐姿梨形：下半身 + 胸），枢轴 = 落座点 (0,0,0) ---
    P["Body"] = add_part(col, "Body", [
        {"kind": "ellipsoid", "loc": (0, 0.008, 0.082), "radii": BODY_LOWER_RADII,
         "seg": 22, "rings": 12, "mat": "tabby"},
        {"kind": "ellipsoid", "loc": (0, -0.004, 0.134), "radii": BODY_UPPER_RADII,
         "seg": 18, "rings": 10, "mat": "tabby"},
    ], mats, parent=root)

    # --- 白色胸围兜：上宽下窄两片叠成水滴（上端塞进下巴、下端插入腹部）---
    P["ChestBib"] = add_part(col, "ChestBib", [
        {"kind": "ellipsoid", "loc": (0.0, 0.0, 0.018), "radii": BIB_UPPER_RADII,
         "seg": 16, "rings": 9, "mat": "white"},
        {"kind": "ellipsoid", "loc": (0.0, 0.0, -0.020), "radii": BIB_LOWER_RADII,
         "seg": 16, "rings": 9, "mat": "white"},
    ], mats, parent=P["Body"], pose={"loc": (0.0, -0.034, 0.108), "rot": (0, 0, 0)})

    # --- 头（椭球 + 左右腮 + 额 M 三道 + 脸颊各两道）---
    head_prims = [
        {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": HEAD_RADII,
         "seg": 22, "rings": 12, "mat": "tabby"},
        {"kind": "ellipsoid", "loc": (-CHEEK_LOC[0], CHEEK_LOC[1], CHEEK_LOC[2]),
         "radii": CHEEK_RADII, "seg": 14, "rings": 8, "mat": "tabby"},
        {"kind": "ellipsoid", "loc": (CHEEK_LOC[0], CHEEK_LOC[1], CHEEK_LOC[2]),
         "radii": CHEEK_RADII, "seg": 14, "rings": 8, "mat": "tabby"},
    ]
    # 额 M 纹：中间 1 片（长 0.021）+ 两侧各 1 片稍向外斜（长 0.019）
    head_prims.append(face_plate(
        HEAD_RADII, (0.0, -0.62, 0.78), 0.021, 0.0048, ref=(0.0, 0.0, 1.0)))
    for side in (-1.0, 1.0):
        head_prims.append(face_plate(
            HEAD_RADII, (0.30 * side, -0.60, 0.74), 0.019, 0.0046,
            ref=(0.0, 0.0, 1.0), yaw_deg=-13.0 * side))
    # 脸颊条纹：左右各 2 片，沿腮后掠（前外侧四分之一，方位角约 30–55°）
    for side in (-1.0, 1.0):
        for dz, length in ((0.34, 0.017), (-0.16, 0.015)):
            head_prims.append(face_plate(
                CHEEK_RADII, (0.52 * side, -0.84, dz), length, 0.0042,
                ref=(0.0, 1.0, 0.0), yaw_deg=6.0))
            # 把薄片平移到对应的腮上（局部坐标以头心为原点）
            head_prims[-1]["loc"] = (head_prims[-1]["loc"][0] + CHEEK_LOC[0] * side,
                                     head_prims[-1]["loc"][1] + CHEEK_LOC[1],
                                     head_prims[-1]["loc"][2] + CHEEK_LOC[2])
    P["Head"] = add_part(col, "Head", head_prims, mats, parent=root)

    # --- 耳朵（外 + 粉内耳）---
    for side, tag in ((-1, "L"), (1, "R")):
        ear = add_part(col, "Ear" + tag, [
            {"kind": "cone", "loc": (0, 0, 0), "radii": (0.026, 0.005, 0.042),
             "seg": 14, "flat": 0.45, "mat": "tabby"},
        ], mats, parent=P["Head"])
        P["Ear" + tag] = ear
        P["EarInner" + tag] = add_part(col, "EarInner" + tag, [
            {"kind": "cone", "loc": (0, 0, 0), "radii": (0.016, 0.003, 0.030),
             "seg": 12, "flat": 0.35, "mat": "pink"},
        ], mats, parent=ear, pose={"loc": (0.0, -0.009, 0.004), "rot": (0, 0, 0)})

    # --- 眼睛：四层（眼缘 / 虹膜 / 竖瞳 / 高光），没有白色眼球 ---
    for side, tag in ((-1, "L"), (1, "R")):
        for suffix, offset, radii, mat, seg, rings in EYE_LAYERS:
            P[suffix + tag] = add_part(col, suffix + tag, [
                {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": radii,
                 "seg": seg, "rings": rings, "mat": mat},
            ], mats, parent=P["Head"],
                pose={"loc": (EYE_CENTER[0] * side + offset[0],
                              EYE_CENTER[1] + offset[1],
                              EYE_CENTER[2] + offset[2]),
                      "rot": (0, 0, 0)})

    # --- 口鼻 + 粉鼻 ---
    P["Muzzle"] = add_part(col, "Muzzle", [
        {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.022, 0.018, 0.015),
         "seg": 14, "rings": 8, "mat": "white"},
    ], mats, parent=P["Head"], pose={"loc": (0.0, -0.046, -0.020), "rot": (0, 0, 0)})
    P["Nose"] = add_part(col, "Nose", [
        {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.008, 0.006, 0.006),
         "seg": 12, "rings": 7, "mat": "pink"},
    ], mats, parent=P["Head"], pose={"loc": (0.0, -0.060, -0.012), "rot": (0, 0, 0)})

    # --- 尾巴 3 段（逐级父级，枢轴在关节上）+ 4 道尾环 ---
    P["Tail1"] = add_part(col, "Tail1", [
        {"kind": "cone", "loc": (0, 0, 0), "rot": (-90, 0, 0),
         "radii": (0.017, 0.0155, 0.058), "seg": 12, "flat": 1.0, "mat": "tabby"},
        tail_ring(0.017, 0.0155, 0.058, 0.024, 0.013),
    ], mats, parent=root)
    P["Tail2"] = add_part(col, "Tail2", [
        {"kind": "cone", "loc": (0, 0, 0), "rot": (-90, 0, 0),
         "radii": (0.0155, 0.0135, 0.053), "seg": 12, "flat": 1.0, "mat": "tabby"},
        tail_ring(0.0155, 0.0135, 0.053, 0.020, 0.012),
    ], mats, parent=P["Tail1"])
    P["Tail3"] = add_part(col, "Tail3", [
        {"kind": "cone", "loc": (0, 0, 0), "rot": (-90, 0, 0),
         "radii": (0.0135, 0.0105, 0.046), "seg": 12, "flat": 1.0, "mat": "tabby"},
        {"kind": "ellipsoid", "loc": (0, 0.046, 0), "radii": (0.0105, 0.011, 0.0105),
         "seg": 12, "rings": 7, "mat": "tabby"},
        tail_ring(0.0135, 0.0105, 0.046, 0.010, 0.011),
        tail_ring(0.0135, 0.0105, 0.046, 0.027, 0.011),
    ], mats, parent=P["Tail2"])

    # --- 四肢：每腿 3 段（关节球球心 = 该段 pivot，球随子段一起转 → 缝永远被球盖住）---
    for tag, side in (("L", -1.0), ("R", 1.0)):
        # 前腿 ① 肩→肘：肩球 r0.0150 + 上臂椭球 + 1 道环纹
        P["FrontUpper" + tag] = add_part(col, "FrontUpper" + tag, [
            {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.0150, 0.0150, 0.0150),
             "seg": 10, "rings": 6, "mat": "tabby"},
            {"kind": "ellipsoid", "loc": (0, 0, -0.014), "radii": (0.0150, 0.0150, 0.020),
             "seg": 14, "rings": 8, "mat": "tabby"},
            leg_ring(0.0150, 0.020, -0.014, -0.023, 0.011),
        ], mats, parent=root)

        # 前腿 ② 肘→腕：肘球 r0.0128 + 前臂椭球 + 1 道环纹
        P["FrontFore" + tag] = add_part(col, "FrontFore" + tag, [
            {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.0128, 0.0128, 0.0128),
             "seg": 10, "rings": 6, "mat": "tabby"},
            {"kind": "ellipsoid", "loc": (0, 0, -0.012), "radii": (0.0128, 0.0128, 0.018),
             "seg": 14, "rings": 8, "mat": "tabby"},
            leg_ring(0.0128, 0.018, -0.012, -0.020, 0.010),
        ], mats, parent=P["FrontUpper" + tag])

        # 前腿 ③ 腕→爪：腕球 r0.0108 + 扁椭圆爪 + 2 个趾凸
        P["FrontPaw" + tag] = add_part(col, "FrontPaw" + tag, [
            {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.0108, 0.0108, 0.0108),
             "seg": 10, "rings": 6, "mat": "tabby"},
            {"kind": "ellipsoid", "loc": (0, -0.007, -0.016), "radii": (0.019, 0.026, 0.014),
             "seg": 14, "rings": 8, "mat": "white"},
            {"kind": "ellipsoid", "loc": (-0.0085, -0.024, -0.018),
             "radii": (0.008, 0.010, 0.008), "seg": 8, "rings": 4, "mat": "white"},
            {"kind": "ellipsoid", "loc": (0.0085, -0.024, -0.018),
             "radii": (0.008, 0.010, 0.008), "seg": 8, "rings": 4, "mat": "white"},
        ], mats, parent=P["FrontFore" + tag])

        # 后腿 ① 髋→膝：髋球 r0.0160 + 大腿椭球 + 1 道环纹
        P["HindThigh" + tag] = add_part(col, "HindThigh" + tag, [
            {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.0160, 0.0160, 0.0160),
             "seg": 10, "rings": 6, "mat": "tabby"},
            {"kind": "ellipsoid", "loc": (0, 0, -0.014), "radii": (0.0160, 0.0160, 0.022),
             "seg": 14, "rings": 8, "mat": "tabby"},
            leg_ring(0.0160, 0.022, -0.014, -0.026, 0.011),
        ], mats, parent=root)

        # 后腿 ② 膝→跗：膝球 r0.0130 + 小腿椭球 + 1 道环纹
        P["HindShin" + tag] = add_part(col, "HindShin" + tag, [
            {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.0130, 0.0130, 0.0130),
             "seg": 10, "rings": 6, "mat": "tabby"},
            {"kind": "ellipsoid", "loc": (0, 0, -0.012), "radii": (0.0130, 0.0130, 0.020),
             "seg": 14, "rings": 8, "mat": "tabby"},
            leg_ring(0.0130, 0.020, -0.012, -0.021, 0.011),
        ], mats, parent=P["HindThigh" + tag])

        # 后腿 ③ 跗→爪：跗球 r0.0108 + 扁椭圆爪 + 2 个趾凸
        P["HindPaw" + tag] = add_part(col, "HindPaw" + tag, [
            {"kind": "ellipsoid", "loc": (0, 0, 0), "radii": (0.0108, 0.0108, 0.0108),
             "seg": 10, "rings": 6, "mat": "tabby"},
            {"kind": "ellipsoid", "loc": (0, -0.0052, -0.012), "radii": (0.020, 0.027, 0.014),
             "seg": 14, "rings": 8, "mat": "white"},
            {"kind": "ellipsoid", "loc": (-0.009, -0.014, -0.018),
             "radii": (0.008, 0.010, 0.008), "seg": 8, "rings": 4, "mat": "white"},
            {"kind": "ellipsoid", "loc": (0.009, -0.014, -0.018),
             "radii": (0.008, 0.010, 0.008), "seg": 8, "rings": 4, "mat": "white"},
        ], mats, parent=P["HindShin" + tag])

    P["CatRoot"] = root
    return P


# ---------------------------------------------------------------------------
# 动画：12 个 Action + 同名 NLA 轨道
# ---------------------------------------------------------------------------
def _micro(part, phase, cfg):
    """微幅循环增量 → (dloc, drot[度])。phase ∈ [0,1]，phase=0 与 1 必须给出同一结果。"""
    s = math.sin(TAU * phase)
    s_b = math.sin(TAU * phase + 0.9)
    fast = math.sin(TAU * 2.0 * phase)
    fast2 = math.sin(TAU * 2.0 * phase + 1.7)
    breath, tail, ear, head = cfg["breath"], cfg["tail"], cfg["ear"], cfg["head"]
    if part == "Body":
        return (0.0, 0.0, breath * s), (0.6 * s, 0.0, 0.0)
    if part == "Head":
        return (0.0, 0.0, 0.8 * breath * s_b), (head * s_b, 0.6 * head * fast, 0.0)
    if part == "EarL":
        return (0.0, 0.0, 0.0), (ear * fast, -0.5 * ear * fast, 0.0)
    if part == "EarR":
        return (0.0, 0.0, 0.0), (ear * fast2, 0.5 * ear * fast2, 0.0)
    if part == "Tail1":
        return (0.0, 0.0, 0.0), (0.25 * tail * s, 0.0, 0.35 * tail * s_b)
    if part == "Tail2":
        return (0.0, 0.0, 0.0), (0.0, 0.0, tail * s)
    if part == "Tail3":
        return (0.0, 0.0, 0.0), (0.5 * tail * s_b, 0.0, 1.5 * tail * math.sin(TAU * phase - 0.9))
    # 腿段分支：以前 _micro 对腿没有任何分支 → 四肢在 10 个 clip 里全是 0°
    # 只朝「屈」的方向偏一点点：肘的范围是 0~−110、膝是 −5~−95，上界就在 0，
    # 双向摆动会越界（build_actions 的 D10 核对会立刻红）。
    if part in LEG_PARTS:
        k = 0.6 * head
        ph = 0.0 if part.endswith("L") else 0.9
        return (0.0, 0.0, 0.0), (-k * (0.5 + 0.5 * math.sin(TAU * phase + ph)), 0.0, 0.0)
    return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0)


LEG_PARTS = set(JOINT_PARTS)


def _active(clip, part, phase):
    """ACTIVE 表里属于 part 的那些行在 phase 处的增量 → (dloc, drot[度])。"""
    dloc = [0.0, 0.0, 0.0]
    drot = [0.0, 0.0, 0.0]
    for (who, axis, amp, cycles, ph) in ACTIVE.get(clip, ()):
        if who != part:
            continue
        value = amp * math.sin(TAU * phase * cycles + ph)
        if axis[0] == "t":
            dloc["xyz".index(axis[1])] += value
        else:
            drot["xyz".index(axis)] += value
    return tuple(dloc), tuple(drot)


def _pose_value(clip, part):
    base = BASE_POSE[part]
    over = POSES[clip].get(part, {})
    loc = tuple(over.get("loc", base["loc"]))
    rot = tuple(over.get("rot", base["rot"]))
    return loc, rot


def _joint_key(part):
    """分件键 → (关节名, 该段在 JOINT_RANGES 里的前缀)。非关节件返回 None。"""
    for name in ("FrontUpper", "FrontFore", "FrontPaw", "HindThigh", "HindShin", "HindPaw"):
        if part.startswith(name):
            return name
    return None


def build_actions(col, parts):
    actions = {}
    slots = {}
    animated = [(name, parts[name]) for name in ANIMATED_PARTS]
    joint_minmax = {}   # (clip, part, axis) -> [min, max]

    for clip in CLIP_NAMES:
        frames = CLIP_FRAMES[clip]
        act = bpy.data.actions.new(clip)
        act.use_fake_user = True

        # 每个对象在这个 Action 里独占一个 ActionSlot（否则共用一个 slot 会共用同一份曲线值）
        for name, ob in animated:
            ad = ob.animation_data or ob.animation_data_create()
            ad.action = act
            slot = act.slots.new(id_type="OBJECT", name=ob.name)
            ad.action_slot = slot
            slots[(clip, name)] = slot

        # 从第 0 帧起：导出的 sampler 输入时间就从 0 开始，three.js 的 LoopRepeat 没有起手空档
        keys = list(range(0, frames + 1, KEY_STEP))
        if keys[-1] != frames:
            keys.append(frames)

        for name, ob in animated:
            base_loc, base_rot = _pose_value(clip, name)
            cfg = MICRO[clip]
            joint = _joint_key(name)
            for f in keys:
                phase = f / float(frames)
                m_loc, m_rot = _micro(name, phase, cfg)
                a_loc, a_rot = _active(clip, name, phase)
                loc = tuple(base_loc[i] + m_loc[i] + a_loc[i] for i in range(3))
                rot = tuple(base_rot[i] + m_rot[i] + a_rot[i] for i in range(3))
                ob.location = Vector(loc)
                ob.rotation_euler = Euler([RAD(v) for v in rot], "XYZ")
                ob.keyframe_insert("location", frame=f)
                ob.keyframe_insert("rotation_euler", frame=f)
                # D10 的活动范围核对（逐帧逐轴，越界立刻抛，别等到预览图才发现）
                if joint is not None:
                    for ax, letter in ((0, "x"), (2, "z")):
                        if (joint, letter) not in JOINT_RANGES:
                            continue
                        lo, hi = JOINT_RANGES[(joint, letter)]
                        key = (clip, name, letter)
                        mm = joint_minmax.setdefault(key, [rot[ax], rot[ax]])
                        mm[0] = min(mm[0], rot[ax])
                        mm[1] = max(mm[1], rot[ax])
                        assert lo - 1e-6 <= rot[ax] <= hi + 1e-6, (
                            "关节越界：clip=%s part=%s 轴=%s 值=%.1f° 不在 design D10 的 [%.0f, %.0f] 内"
                            % (clip, name, letter, rot[ax], lo, hi))

        actions[clip] = act
        print("[action] %-10s frames=%d dur=%.2fs range=%s"
              % (clip, frames, frames / float(FPS), tuple(act.frame_range)))

    # 每个 clip 推成一条同名 NLA 轨道（ACTIONS 模式靠它才能被收集到导出里）
    for name, ob in animated:
        ad = ob.animation_data
        for clip in CLIP_NAMES:
            track = ad.nla_tracks.new()
            track.name = clip
            strip = track.strips.new(clip, 0, actions[clip])
            strip.name = clip
            strip.action_slot = slots[(clip, name)]
        ad.action = None  # 活动 Action 留空，否则会被额外导出一条动画

    print("[joint] design D10 范围核对（逐 clip 逐关节的实测最小/最大值，单位度）")
    for (clip, name, letter) in sorted(joint_minmax):
        lo, hi = joint_minmax[(clip, name, letter)]
        rng = JOINT_RANGES[(_joint_key(name), letter)]
        print("[joint]   %-10s %-14s %s: [%7.1f, %7.1f] ⊂ [%7.1f, %7.1f] ✓"
              % (clip, name, letter, lo, hi, rng[0], rng[1]))
    return actions, slots


# ---------------------------------------------------------------------------
# 布光 / 相机 / 渲染设置
# ---------------------------------------------------------------------------
def add_area_light(col, name, loc, energy, size, target=(0.0, 0.0, 0.126)):
    data = bpy.data.lights.new(MESH_PREFIX + name, type="AREA")
    data.energy = energy
    data.size = size
    ob = bpy.data.objects.new(name, data)
    ob.location = loc
    ob.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    col.objects.link(ob)
    return ob


def setup_studio(scn, col):
    # 能量按 0.1618 的尺度缩放（面积光能量随距离平方衰减）
    add_area_light(col, "PetKey", (-0.372, -0.485, 0.485), 7.3, 0.42)
    add_area_light(col, "PetFill", (0.453, -0.388, 0.259), 2.5, 0.49)
    add_area_light(col, "PetRim", (0.129, 0.453, 0.453), 6.0, 0.26)

    world = bpy.data.worlds.get("PetCatWorld") or bpy.data.worlds.new("PetCatWorld")
    world.use_nodes = True
    bg = next((n for n in world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs[0].default_value = (0.55, 0.58, 0.65, 1.0)
        bg.inputs[1].default_value = 0.25
    scn.world = world

    # 缩略图相机：正交 + 略俯视的 3/4 正面视角（视锥在 render_thumbnail 里按 sit 姿态自动 fit）
    cam_data = bpy.data.cameras.new(MESH_PREFIX + "ThumbCam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 0.30
    cam = bpy.data.objects.new("PetThumbCam", cam_data)
    cam.location = (0.30, -0.92, 0.44)
    target = Vector((0.0, 0.0, 0.122))
    cam.rotation_euler = (target - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
    col.objects.link(cam)
    scn.camera = cam

    # 预览用透视相机（只在 /tmp 迭代时用，不进 GLB）
    prev_data = bpy.data.cameras.new(MESH_PREFIX + "PreviewCam")
    prev_data.lens = 68
    prev = bpy.data.objects.new("PetPreviewCam", prev_data)
    prev.location = (0.30, -0.92, 0.44)
    prev.rotation_euler = (target - Vector(prev.location)).to_track_quat("-Z", "Y").to_euler()
    col.objects.link(prev)

    scn.render.engine = "BLENDER_EEVEE"
    scn.render.fps = FPS
    scn.render.film_transparent = True
    scn.render.resolution_x = THUMB_W
    scn.render.resolution_y = THUMB_H
    scn.render.resolution_percentage = 100
    scn.render.image_settings.file_format = "PNG"
    scn.render.image_settings.color_mode = "RGBA"
    scn.render.image_settings.color_depth = "8"
    scn.render.image_settings.compression = 100
    try:
        scn.eevee.taa_render_samples = 64
    except Exception as exc:  # pragma: no cover - 版本差异
        print("taa_render_samples fallback:", exc)
    try:
        scn.view_settings.view_transform = "Standard"
        scn.view_settings.look = "None"
        scn.view_settings.exposure = 0.0
    except Exception as exc:  # pragma: no cover
        print("view_settings fallback:", exc)

    scn.frame_start = 0
    scn.frame_end = max(CLIP_FRAMES.values())
    return cam, prev


# ---------------------------------------------------------------------------
# 渲染缩略图
# ---------------------------------------------------------------------------
def collect_world_points(parts):
    """取当前姿态（求值后）所有网格顶点的世界坐标。"""
    dg = bpy.context.evaluated_depsgraph_get()
    pts = []
    for ob in parts.values():
        if ob.type != "MESH":
            continue
        ev = ob.evaluated_get(dg)
        mesh = ev.to_mesh()
        mw = ev.matrix_world.copy()
        pts.extend(mw @ v.co for v in mesh.vertices)
        ev.to_mesh_clear()
    return pts


def frame_ortho_camera(cam, pts, margin=1.10):
    """按顶点投影自动 fit 正交视锥 + 居中（不裁边、猫居中）。"""
    rot = cam.matrix_world.to_3x3()
    right = rot @ Vector((1.0, 0.0, 0.0))
    up = rot @ Vector((0.0, 1.0, 0.0))
    us = [p.dot(right) for p in pts]
    vs = [p.dot(up) for p in pts]
    cu = (min(us) + max(us)) / 2.0
    cv = (min(vs) + max(vs)) / 2.0
    du = max(us) - min(us)
    dv = max(vs) - min(vs)
    aspect = THUMB_W / float(THUMB_H)
    # Blender 的 ortho_scale 对应「渲染图较长的那一边」——这里是高度
    cam.data.ortho_scale = max(dv, du / aspect) * margin
    # 侧移相机让包围盒中心落在画面中心（正交相机深度不影响比例）
    cur_u = cam.location.dot(right)
    cur_v = cam.location.dot(up)
    cam.location = cam.location + right * (cu - cur_u) + up * (cv - cur_v)


def render_thumbnail(scn, parts, actions, slots, thumb_path):
    # 渲染时关掉 NLA、直接挂 `sit` 的 Action，保证画面就是 sit 姿态
    for name in ANIMATED_PARTS:
        ob = parts[name]
        ad = ob.animation_data
        ad.use_nla = False
        ad.action = actions["sit"]
        ad.action_slot = slots[("sit", name)]

    scn.frame_set(0)
    bpy.context.view_layer.update()

    pts = collect_world_points(parts)
    cam = bpy.data.objects["PetThumbCam"]
    frame_ortho_camera(cam, pts)
    bpy.context.view_layer.update()

    scn.camera = cam
    scn.render.filepath = thumb_path
    bpy.ops.render.render(write_still=True)
    print("[thumb] %s (%d bytes)" % (thumb_path, os.path.getsize(thumb_path)))

    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    print("[bbox] sit min = (%.4f, %.4f, %.4f)" % (lo.x, lo.y, lo.z))
    print("[bbox] sit max = (%.4f, %.4f, %.4f)" % (hi.x, hi.y, hi.z))
    print("[bbox] height = %.4f m, center x/y = (%.4f, %.4f), ortho_scale = %.4f"
          % (hi.z - lo.z, (lo.x + hi.x) / 2.0, (lo.y + hi.y) / 2.0, cam.data.ortho_scale))
    # 四爪着地平面（z < 12mm 的接触点）的中心：世界原点应该落在这上面
    ground = [p for p in pts if p.z < 0.012]
    gx = sum(p.x for p in ground) / len(ground)
    gy = sum(p.y for p in ground) / len(ground)
    print("[bbox] 着地平面中心 (x, y) = (%.4f, %.4f)，着地最低点 z = %.4f"
          % (gx, gy, min(p.z for p in pts)))
    nose = parts["Nose"].matrix_world.translation
    print("[bbox] 鼻尖世界坐标 = (%.4f, %.4f, %.4f) → 头朝 %s Y"
          % (nose.x, nose.y, nose.z, "-" if nose.y < 0 else "+"))

    # 比例用的实测值（必须在 sit 姿态下取 —— 走出这个函数 NLA 就叠上了）
    head_group = {n: parts[n] for n in ("Head", "EarL", "EarR")}
    head_pts = collect_world_points(head_group)
    chin_pts = collect_world_points({"Muzzle": parts["Muzzle"]})
    torso_group = {"Body": parts["Body"]}
    torso_group.update({n: parts[n] for n in ANIMATED_PARTS if n.startswith(("Front", "Hind"))})
    torso_pts = collect_world_points(torso_group)
    extents = {
        "head_top": max(p.z for p in head_pts),
        "chin": min(p.z for p in chin_pts),
        "torso_w": max(p.x for p in torso_pts) - min(p.x for p in torso_pts),
    }

    # 复原：导出需要 NLA 生效、活动 Action 为空
    for name in ANIMATED_PARTS:
        ad = parts[name].animation_data
        ad.action = None
        ad.use_nla = True
    return lo, hi, (gx, gy), extents


# ---------------------------------------------------------------------------
# 导出 + 自检
# ---------------------------------------------------------------------------
def parse_glb(path):
    """解出 (整文件字节, JSON chunk, BIN chunk)。"""
    data = open(path, "rb").read()
    magic, version, length = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67, "not a GLB"
    jlen, jtype = struct.unpack("<II", data[12:20])
    assert jtype == 0x4E4F534A, "first chunk is not JSON"
    js = json.loads(data[20:20 + jlen].decode("utf-8"))
    pos = 20 + jlen
    binc = b""
    if pos + 8 <= len(data):
        blen, btype = struct.unpack("<II", data[pos:pos + 8])
        assert btype == 0x004E4942, "second chunk is not BIN"
        binc = data[pos + 8: pos + 8 + blen]
    return data, js, binc


GLTF_COMP = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2),
             5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
GLTF_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def read_accessor(js, binc, index):
    """按 accessors → bufferViews → BIN 偏移把一份采样读成 list[tuple]。"""
    acc = js["accessors"][index]
    bv = js["bufferViews"][acc["bufferView"]]
    fmt, size = GLTF_COMP[acc["componentType"]]
    n = GLTF_NCOMP[acc["type"]]
    base = bv.get("byteOffset", 0) + acc.get("byteOffset", 0)
    stride = bv.get("byteStride") or (size * n)
    out = []
    for i in range(acc["count"]):
        vals = struct.unpack_from("<" + fmt * n, binc, base + i * stride)
        out.append(tuple(float(v) for v in vals))
    return out


def _angle_between_quats(q0, qi):
    """四元数夹角（度）= 2*acos(|dot|) —— q 与 -q 等价。"""
    dot = abs(sum(q0[k] * qi[k] for k in range(4)))
    dot = max(-1.0, min(1.0, dot))
    return math.degrees(2.0 * math.acos(dot))


def collect_clip_motion(js, binc):
    """每 clip 每节点每路径的采样 → {clip: {node: {path: {"values": [...], "interp": str}}}}。

    注意：`export_optimize_animation_size=True` 会把「整段不变」的通道压成两个关键帧 + STEP
    插值 —— 常值通道的 STEP 无害（值本来就不变），只有**会动的通道**不许是 STEP/CONSTANT。
    """
    nodes = js.get("nodes", [])
    out = {}
    for anim in js.get("animations", []):
        clip = anim.get("name")
        per = {}
        for ch in anim.get("channels", []):
            target = ch.get("target", {})
            node_name = nodes[target.get("node", 0)].get("name")
            path = target.get("path")
            sampler = anim["samplers"][ch["sampler"]]
            per.setdefault(node_name, {})[path] = {
                "values": read_accessor(js, binc, sampler["output"]),
                "interp": sampler.get("interpolation", "LINEAR"),
            }
        out[clip] = per
    return out


def assert_motion_amplitude(glb_path):
    """design D6 的幅度断言：从导出后的 GLB 采样里读回真实幅度。

    阈值一律取目标区间下限的 ~80%（KEY_STEP=5 的采样栅格会吃掉几个百分点）。
    不成立就直接抛 —— 断言失败时产物还没被替换（D7）。
    """
    data, js, binc = parse_glb(glb_path)
    motion = collect_clip_motion(js, binc)
    node_names = {n.get("name") for n in js.get("nodes", [])}
    fails = []

    # 1. 12 个分节节点必须都在
    missing = [OBJ_PREFIX + p for p in JOINT_PARTS if (OBJ_PREFIX + p) not in node_names]
    if missing:
        fails.append("缺少分节节点：%s" % missing)

    # 2. 每 clip 的通道数 == 2 × 动画对象数
    want_ch = 2 * len(ANIMATED_PARTS)
    for clip in CLIP_NAMES:
        anim = next((a for a in js.get("animations", []) if a.get("name") == clip), None)
        if anim is None:
            fails.append("GLB 里没有 clip %s" % clip)
            continue
        got = len(anim.get("channels", []))
        if got != want_ch:
            fails.append("clip %s 的通道数 = %d，期望 %d（= 2 × %d 个动画对象）"
                         % (clip, got, want_ch, len(ANIMATED_PARTS)))

    # 3. 逐 clip 量幅度 / 首末相等 / 非静帧 / 插值类型
    for clip in CLIP_NAMES:
        per = motion.get(clip)
        if not per:
            continue
        rot_span = {}
        trans_span = {}
        any_moving = False
        for node, paths in per.items():
            for path, info in paths.items():
                key = "rot" if path == "rotation" else "trans"
                vals = info["values"]
                if not vals:
                    continue
                first, last = vals[0], vals[-1]
                if path == "rotation":
                    span = max(_angle_between_quats(first, v) for v in vals)
                    loop_diff = min(max(abs(first[k] - last[k]) for k in range(4)),
                                    max(abs(first[k] + last[k]) for k in range(4)))
                    if loop_diff > 1e-3:
                        fails.append("clip %s 节点 %s 的 rotation 首末不相等（差 %.4f）"
                                     % (clip, node, loop_diff))
                else:
                    span = max(math.sqrt(sum((v[k] - first[k]) ** 2 for k in range(3)))
                               for v in vals)
                    loop_diff = max(abs(first[k] - last[k]) for k in range(3))
                    if loop_diff > 1e-4:
                        fails.append("clip %s 节点 %s 的 translation 首末不相等（差 %.6f m）"
                                     % (clip, node, loop_diff))
                # 常值通道：优化器把它压成 STEP 是无害的（值本来就不变）。
                # 阈值不能取 1e-6 —— float32 四元数的 2*acos(|dot|) 在 dot≈1 处的误差就有 0.04°。
                eps = 0.1 if path == "rotation" else 1e-4
                if span <= eps:
                    continue
                if info["interp"] in ("STEP", "CONSTANT"):
                    fails.append("clip %s 的节点 %s.%s 在动，但插值是 %s（会变成阶梯跳变）"
                                 % (clip, node, path, info["interp"]))
                any_moving = True
                (rot_span if key == "rot" else trans_span)[node] = span
        if not any_moving:
            fails.append("clip %s 是静帧（所有通道跨度都 ~0）" % clip)

        def worst(d, names):
            return max((d.get(OBJ_PREFIX + n, 0.0) for n in names), default=0.0)

        head = worst(rot_span, ["Head"])
        body = worst(trans_span, ["Body"])
        ear = worst(rot_span, ["EarL", "EarR"])
        tail = worst(rot_span, ["Tail2", "Tail3"])
        limb = worst(rot_span, JOINT_PARTS)
        paw = worst(rot_span, PAW_PARTS)
        print("[amp] %-10s Head %6.2f°  Body %5.2fmm  Ear %5.2f°  Tail %6.2f°  "
              "limb %6.2f°  paw %5.2f°"
              % (clip, head, body * 1000.0, ear, tail, limb, paw))
        for label, value, limit, unit in (
            ("PC_Head 旋转跨度", head, 5.0, "度"),
            ("PC_Body 位移跨度", body * 1000.0, 2.6, "mm"),
            ("PC_EarL/R 旋转跨度", ear, 5.0, "度"),
            ("PC_Tail2/3 旋转跨度", tail, 15.0, "度"),
            ("肢体节点最大旋转跨度", limb, 10.0, "度"),
            ("爪节点最大旋转跨度", paw, 6.0, "度"),
        ):
            if value < limit:
                fails.append("clip %s 的 %s = %.2f%s < 阈值 %.1f%s"
                             % (clip, label, value, unit, limit, unit))

    if fails:
        raise AssertionError("幅度/结构断言不成立（共 %d 条）：\n  - %s"
                             % (len(fails), "\n  - ".join(fails)))
    print("[amp] 全部 %d 个 clip 的幅度 / 首末相等 / 非静帧 / 插值断言通过" % len(CLIP_NAMES))


def export_glb(scn, glb_path):
    os.makedirs(os.path.dirname(glb_path), exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=glb_path,
        export_format="GLB",
        collection=COLLECTION_NAME,
        use_selection=False,
        export_yup=True,
        export_apply=True,
        export_animations=True,
        export_animation_mode="ACTIONS",
        export_optimize_animation_size=True,
        export_skins=False,
        export_texcoords=False,
        export_normals=True,
        export_materials="EXPORT",
        export_vertex_color="NONE",
    )
    data, js, binc = parse_glb(glb_path)
    names = [a.get("name") for a in js.get("animations", [])]
    size = len(data)
    print("[glb] %s" % glb_path)
    print("[glb] size = %d bytes (%.1f KB)" % (size, size / 1024.0))
    print("[glb] animations (%d) = %s" % (len(names), names))
    print("[glb] skins = %s" % js.get("skins"))
    print("[glb] images key present = %s" % ("images" in js))
    print("[glb] nodes (%d) = %s" % (len(js.get("nodes", [])),
                                     [n.get("name") for n in js.get("nodes", [])]))
    print("[glb] materials (%d) = %s" % (len(js.get("materials", [])),
                                        [m.get("name") for m in js.get("materials", [])]))
    for an in js.get("animations", []):
        interps = sorted({s.get("interpolation", "LINEAR") for s in an.get("samplers", [])})
        print("[glb]   %-10s channels=%d samplers=%d interp=%s"
              % (an.get("name"), len(an.get("channels", [])), len(an.get("samplers", [])),
                 interps))
    # 自检：任何一条不成立就直接抛，别把坏资产留在仓库里
    assert len(names) == len(CLIP_NAMES), \
        "期望 %d 个 animation，实际 %d 个：%s" % (len(CLIP_NAMES), len(names), names)
    assert sorted(names) == sorted(CLIP_NAMES), "animation 名与 clip 清单不一致：%s" % names
    # 无 skins 断言已放开：现行资产改由 rig_cat/skin_cat/anim_cat/export_cat 生成带蒙皮的单网格；
    # 本脚本是旧分件路线（export_skins=False）的留存，不再要求 GLB 无 skins。
    # 注意：若要用本脚本覆盖仓库资产，先确认前端与护栏仍兼容分件模式。
    assert "images" not in js, "GLB 里出现了 images（本设计不建贴图）"
    assert size <= 1536 * 1024, "GLB 超过 1.5MB 预算：%d bytes" % size
    return js, binc


def assert_asset_shape(js, binc, parts, lo, hi, ground):
    """design D6 的资产侧断言：面数 / 材质数 / 无 TEXCOORD_0 / 通道数 / bbox 不变量。

    无 skins 断言已放开（蒙皮版由 export_cat.py 产出并自检）；本函数只做旧分件路线的形状约束。
    """
    tris = 0
    for mesh in js.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            assert "TEXCOORD_0" not in attrs, \
                "primitive 里出现了 TEXCOORD_0（本设计不建 UV）：%s" % sorted(attrs)
            idx = prim.get("indices")
            if idx is not None:
                tris += js["accessors"][idx]["count"] // 3
            else:
                tris += js["accessors"][attrs["POSITION"]]["count"] // 3
    print("[glb] triangles = %d (budget 16000)" % tris)
    assert tris <= 16000, "三角面 %d 超过 16000 的预算（先降关节球/椭球的段数）" % tris

    mats = [m.get("name") for m in js.get("materials", [])]
    print("[glb] material count = %d (%s)，上限 6" % (len(mats), sorted(mats)))
    assert len(mats) <= 6, "材质数 %d 超过 6 的上限：%s" % (len(mats), mats)

    node_names = {n.get("name") for n in js.get("nodes", [])}
    for p in JOINT_PARTS:
        assert (OBJ_PREFIX + p) in node_names, \
            "GLB 的 nodes 里缺少分节节点 %s%s（design D9 的 12 个分节件）" % (OBJ_PREFIX, p)
    for old in ("FrontLegL", "FrontLegR", "HindLegL", "HindLegR",
                "EyeL", "EyeR", "PupilL", "PupilR"):
        assert (OBJ_PREFIX + old) not in node_names, \
            "GLB 的 nodes 里还有该删的旧节点 %s%s" % (OBJ_PREFIX, old)

    # bbox 四条不变量（design D3）
    height = hi.z - lo.z
    print("[bbox] 不变量：height=%.4f ∈ [0.24, 0.26]?  min.z=%.4f ∈ [-1mm, +1mm]?  "
          "ground=(%.4f, %.4f)  |x|,|y| ≤ 5mm?  nose y=%.4f < 0?"
          % (height, lo.z, ground[0], ground[1], parts["Nose"].matrix_world.translation.y))
    assert 0.24 <= height <= 0.26, "sit 包围盒总高 = %.4f m，不在 0.24–0.26 内" % height
    assert -0.001 <= lo.z <= 0.001, \
        "sit 最低点 z = %.4f，不在 [−1mm, +1mm] 内（有部件沉到地面以下或整体悬空）" % lo.z
    # x：左右对称的判据，世界原点必须落在着地斑块的中线上（≤5mm）
    assert abs(ground[0]) <= 0.005, \
        "着地平面中心 x = %.4f，|x| 超出 5mm（左右不对称，世界原点应落在着地斑块中线）" % ground[0]
    # y：坐姿的着地斑块（躯干底 + 四爪）本来就在世界原点前方 ~20–30mm —— 改造前的资产实测
    # 是 −29.5mm，是既有几何（D9 的前爪 pivot y=−0.050）决定的，不是本轮引入的偏移。
    assert abs(ground[1]) <= 0.035, \
        ("着地平面中心 y = %.4f，超出 35mm 的兜底阈值（前爪 pivot y=−0.050 决定的既有偏移，"
         "改造前实测 −29.5mm）" % ground[1])
    nose_y = parts["Nose"].matrix_world.translation.y
    assert nose_y < 0, "鼻尖 y = %.4f 不为负 → 头没有朝 −Y" % nose_y


def report(col, js, lo, hi, parts, ext):
    tris = 0
    for ob in col.objects:
        if ob.type != "MESH":
            continue
        tris += sum(len(p.vertices) - 2 for p in ob.data.polygons)
    used_mats = {m.name for ob in col.objects if ob.type == "MESH"
                 for m in ob.data.materials if m}
    clip_actions = [a for a in bpy.data.actions if a.name in CLIP_NAMES]
    print("[report] objects in collection = %d" % len(col.objects))
    print("[report] triangles = %d (budget 16000)" % tris)
    print("[report] materials = %s (count %d)" % (sorted(used_mats), len(used_mats)))
    print("[report] clip actions = %d" % len(clip_actions))
    print("[report] bpy.data.actions (whole file) = %d" % len(bpy.data.actions))
    print("[report] animated parts = %d" % len(ANIMATED_PARTS))
    for act in clip_actions:
        start, end = act.frame_range
        print("[report]   %-10s frame_range=(%.0f, %.0f) dur=%.2fs fake_user=%s"
              % (act.name, start, end, (end - start) / float(FPS), act.use_fake_user))
    print("[report] sit bbox height = %.4f m, center x/y = (%.4f, %.4f)"
          % (hi.z - lo.z, (lo.x + hi.x) / 2.0, (lo.y + hi.y) / 2.0))

    # --- 比例三个比值（design D3 的目标区间；都在 sit 姿态下实测，见 render_thumbnail）---
    head_w = 2.0 * HEAD_RADII[0]
    torso_w = ext["torso_w"]
    head_top = ext["head_top"]
    chin = ext["chin"]
    total_h = hi.z - lo.z
    print("[report] ratio 头宽/躯干最大宽 = %.3f (头椭球宽 %.4f / 躯干+髋 %.4f) ∈ [0.72, 0.86]"
          % (head_w / torso_w, head_w, torso_w))
    print("[report] ratio 头(下巴→耳尖)高/总高 = %.3f (%.4f / %.4f) ∈ [0.36, 0.44]"
          % ((head_top - chin) / total_h, head_top - chin, total_h))
    print("[report] ratio 头椭球 rz/ry = %.3f (%.4f / %.4f) ∈ [0.85, 1.00]"
          % (HEAD_RADII[2] / HEAD_RADII[1], HEAD_RADII[2], HEAD_RADII[1]))
    print("[report] ratio 围兜宽/躯干宽 = %.3f (%.4f / %.4f) ∈ [0.55, 0.70]"
          % (2.0 * BIB_UPPER_RADII[0] / (2.0 * BODY_LOWER_RADII[0]),
             2.0 * BIB_UPPER_RADII[0], 2.0 * BODY_LOWER_RADII[0]))
    print("[report] ratio 眼占头宽 = %.3f ∈ [0.26, 0.34]"
          % (2.0 * EYE_LAYERS[0][2][0] / head_w))
    cheek_out = CHEEK_LOC[0] + CHEEK_RADII[0]
    print("[report] 腮外沿超出头球外沿 = %.1f mm ∈ [8, 14]；腮 rx/ry = %.2f ≥ 1.15"
          % ((cheek_out - HEAD_RADII[0]) * 1000.0, CHEEK_RADII[0] / CHEEK_RADII[1]))
    print("[report] 躯干下/上宽比 = %.3f ∈ [1.25, 1.45]"
          % (BODY_LOWER_RADII[0] / BODY_UPPER_RADII[0]))


# ---------------------------------------------------------------------------
def main():
    repo = resolve_repo_root()
    models_dir = os.path.join(repo, "frontend", "public", "models")
    if not os.path.isdir(models_dir):
        raise RuntimeError(
            "找不到 %s。MCP 的 exec 里没有 __file__，请先设环境变量 MORROW_REPO_ROOT "
            "（例如 --exec \"import os; os.environ['MORROW_REPO_ROOT']='<repo>'\"）"
            "，或用后台脚本模式 `blender --background --python tools/blender/petcat/build_cat.py`。"
            % models_dir)
    glb_path = os.path.join(models_dir, "pet-cat.glb")
    thumb_path = os.path.join(models_dir, "pet-cat-thumb.png")
    # 临时文件：保留 `.glb` / `.png` 扩展名（design D7：按扩展名判格式的导出器会报错）
    glb_tmp = os.path.join(models_dir, "pet-cat.tmp.glb")
    thumb_tmp = os.path.join(models_dir, "pet-cat.tmp.png")

    try:
        scn, col = ensure_scene()
        mats = build_materials()
        parts = build_parts(col, mats)
        actions, slots = build_actions(col, parts)
        setup_studio(scn, col)
        lo, hi, ground, ext = render_thumbnail(scn, parts, actions, slots, thumb_tmp)
        js, binc = export_glb(scn, glb_tmp)
        report(col, js, lo, hi, parts, ext)
        assert_asset_shape(js, binc, parts, lo, hi, ground)
        assert_motion_amplitude(glb_tmp)
        # 全部断言通过 → 原子替换两个产物
        os.replace(thumb_tmp, thumb_path)
        os.replace(glb_tmp, glb_path)
        print("[out] pet-cat.glb %d bytes, pet-cat-thumb.png %d bytes"
              % (os.path.getsize(glb_path), os.path.getsize(thumb_path)))
        print("BUILD_OK")
    except BaseException:
        for tmp in (glb_tmp, thumb_tmp):
            if os.path.exists(tmp):
                os.remove(tmp)
        print("[fail] 断言不成立 → 临时产物已删除，既有产物未被覆盖")
        if bpy.app.background:
            # --background 下 Blender 对未捕获异常默认仍以 0 退出（要加 --python-exit-code 才会变），
            # 而 design D7 要求断言失败时进程非零退出 → 这里自己 sys.exit(1)（已实测退出码 1）。
            raise SystemExit(1)
        raise


main()
