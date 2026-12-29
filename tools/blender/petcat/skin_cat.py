"""猫模型重建第二步：程序化建低模猫网格 + 蒙皮权重，绑到 CatRig 骨架

流程（对应 docs/specs/2026-12-29-cat-rig-checklist.md 第 5 节）：
  1. 复用 rig_cat.py 生成骨架（单一真相：骨骼表只在 rig_cat.py 里）
  2. 程序化生成单个网格 CatBody（躯干沿脊柱放样、四肢沿骨链放样、头/耳/尾/爪）
  3. 逐顶点写顶点组权重（按骨链弧长线性混合，关节处 50/50，最多 2 根骨影响）
  4. 挂 Armature 修改器 → 抬爪 / 伸懒腰 / 转头 三组姿态做形变自检
  5. 保存 tools/blender/petcat/cat-skin.blend 并渲预览

用法：
  /Applications/Blender.app/Contents/MacOS/Blender --background --python tools/blender/petcat/skin_cat.py

口径：单位米、脸朝 −Y、+Z 向上、原点在四脚着地平面中心；左 = −X（.L）。
配色沿用 build_cat.py 的狸花猫：棕 #6b5540 / 白 #f2eee4 / 粉 #c9867c / 深棕虎斑 #3b2f24 / 琥珀 #c48a2e。
"""
import bpy
import bmesh
import math
import os
import sys
from mathutils import Vector, Matrix

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rig_cat as R  # noqa: E402  骨架单一真相

REPO = os.environ.get("MORROW_REPO_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT_BLEND = os.path.join(REPO, "tools", "blender", "petcat", "cat-skin.blend")
PREV_DIR = "/tmp/catskin"


# ---------------------------------------------------------------------------
# 颜色（sRGB hex → 线性 RGBA）
# ---------------------------------------------------------------------------
def srgb_lin(hex_color):
    h = hex_color.lstrip("#")

    def c(u):
        v = int(u, 16) / 255.0
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return (c(h[0:2]), c(h[2:4]), c(h[4:6]), 1.0)


COL = {
    "tabby": srgb_lin("#6b5540"),
    "tan": srgb_lin("#b28d62"),
    "white": srgb_lin("#f2eee4"),
    "pink": srgb_lin("#c9867c"),
    "stripe": srgb_lin("#3b2f24"),
    "iris": srgb_lin("#b8842c"),
}


# ---------------------------------------------------------------------------
# 网格累加器
# ---------------------------------------------------------------------------
class Builder:
    def __init__(self):
        self.v = []
        self.f = []
        self.col = []
        self.w = []

    def add_vert(self, p, color, weights):
        i = len(self.v)
        self.v.append((float(p[0]), float(p[1]), float(p[2])))
        self.col.append(color)
        self.w.append(dict(weights))
        return i

    def add_face(self, ids):
        self.f.append(tuple(ids))


def resolve_weights(weights, pos):
    return weights(pos) if callable(weights) else weights


# ---------------------------------------------------------------------------
# 权重工具
# ---------------------------------------------------------------------------
def chain_weights(s, starts, bones, blend):
    """沿参数 s（递增）给骨链权重：区域内 100%，越界附近 blend 半宽内线性过渡，边界处 50/50。"""
    n = len(bones)
    i = 0
    for k in range(1, n):
        if s >= starts[k]:
            i = k
    h = blend
    if i > 0 and s - starts[i] < h:
        t = 0.5 + 0.5 * (s - starts[i]) / h
        t = min(1.0, max(0.0, t))
        return {bones[i]: t, bones[i - 1]: 1.0 - t}
    if i < n - 1 and starts[i + 1] - s < h:
        t = 0.5 + 0.5 * (starts[i + 1] - s) / h
        t = min(1.0, max(0.0, t))
        return {bones[i]: t, bones[i + 1]: 1.0 - t}
    return {bones[i]: 1.0}


def clamp01(x):
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


# ---------------------------------------------------------------------------
# 基础几何：椭球 / 放样管
# ---------------------------------------------------------------------------
def basis_from_normal(n, up_hint=Vector((0.0, 0.0, 1.0))):
    """给定表面法线 n，构造本地坐标系（列 X,Y,Z；Z=法线）。"""
    n = Vector(n).normalized()
    up = up_hint - n * up_hint.dot(n)
    if up.length < 1e-5:
        up = Vector((0.0, 1.0, 0.0)) - n * Vector((0.0, 1.0, 0.0)).dot(n)
    up.normalize()
    x = up.cross(n).normalized()
    return Matrix((x, up, n)).transposed()


def add_ellipsoid(B, center, radii, color, weights, seg=16, rings=10, rot=None):
    """UV 椭球：本地 Z 为极轴。rot 为 3x3 旋转矩阵（列 = 本地轴）。"""
    center = Vector(center)
    rx, ry, rz = radii
    M = rot if rot is not None else Matrix.Identity(3)
    color_fn = color if callable(color) else (lambda p: color)

    def wpos(x, y, z):
        return center + M @ Vector((x * rx, y * ry, z * rz))

    top = wpos(0, 0, 1)
    bot = wpos(0, 0, -1)
    i_top = B.add_vert(top, color_fn(top), resolve_weights(weights, top))
    i_bot = B.add_vert(bot, color_fn(bot), resolve_weights(weights, bot))

    ring_ids = []
    for i in range(1, rings):
        theta = -math.pi / 2 + math.pi * i / rings
        z = math.sin(theta)
        rr = math.cos(theta)
        ring = []
        for j in range(seg):
            a = 2 * math.pi * j / seg
            p = wpos(rr * math.cos(a), rr * math.sin(a), z)
            ring.append(B.add_vert(p, color_fn(p), resolve_weights(weights, p)))
        ring_ids.append(ring)

    # 顶 / 底扇
    first = ring_ids[0]
    last = ring_ids[-1]
    for j in range(seg):
        B.add_face((i_top, first[j], first[(j + 1) % seg]))
        B.add_face((i_bot, last[(j + 1) % seg], last[j]))
    for i in range(len(ring_ids) - 1):
        a, b = ring_ids[i], ring_ids[i + 1]
        for j in range(seg):
            B.add_face((a[j], b[j], b[(j + 1) % seg], a[(j + 1) % seg]))


def add_loft(B, centers, radii, seg, color_fn, weight_fn, x_hint=Vector((1.0, 0.0, 0.0))):
    """沿 centers 放样：每站椭圆截面 (rx 沿 xdir, ry 沿 tangent×xdir)。color_fn(k, j, a, p)，weight_fn(k, s, p)。"""
    n = len(centers)
    # 弧长
    s_list = [0.0]
    for k in range(1, n):
        s_list.append(s_list[-1] + (centers[k] - centers[k - 1]).length)
    tangents = []
    for k in range(n):
        if k == 0:
            t = centers[1] - centers[0]
        elif k == n - 1:
            t = centers[-1] - centers[-2]
        else:
            t = centers[k + 1] - centers[k - 1]
        tangents.append(t.normalized())

    ring_ids = []
    for k in range(n):
        t = tangents[k]
        ax = x_hint - t * x_hint.dot(t)
        if ax.length < 1e-4:
            ax = Vector((0.0, 1.0, 0.0)) - t * Vector((0.0, 1.0, 0.0)).dot(t)
        ax.normalize()
        ay = t.cross(ax).normalized()
        rx, ry = radii[k]
        ring = []
        for j in range(seg):
            a = 2 * math.pi * j / seg
            p = centers[k] + ax * (math.cos(a) * rx) + ay * (math.sin(a) * ry)
            w = weight_fn(k, s_list[k], p)
            ring.append(B.add_vert(p, color_fn(k, j, a, p), w))
        ring_ids.append(ring)

    # 两端封口（中心顶点稍微外推，圆润收口）
    c0 = centers[0] - tangents[0] * (radii[0][0] * 0.35)
    c1 = centers[-1] + tangents[-1] * (radii[-1][0] * 0.35)
    i0 = B.add_vert(c0, color_fn(0, 0, 0.0, c0), weight_fn(0, 0.0, c0))
    i1 = B.add_vert(c1, color_fn(n - 1, 0, 0.0, c1), weight_fn(n - 1, s_list[-1], c1))
    for j in range(seg):
        B.add_face((i0, ring_ids[0][(j + 1) % seg], ring_ids[0][j]))
        B.add_face((i1, ring_ids[-1][j], ring_ids[-1][(j + 1) % seg]))
    for k in range(n - 1):
        a, b = ring_ids[k], ring_ids[k + 1]
        for j in range(seg):
            B.add_face((a[j], a[(j + 1) % seg], b[(j + 1) % seg], b[j]))


def sample_polyline(ctrl_pts, ctrl_radii, joint_indices=(), step=0.011, half_blend=0.010):
    """把控制点折线按弧长重采样成放样站点；返回 centers, radii, s_list, joint_s。"""
    pts = [Vector(p) for p in ctrl_pts]
    S = [0.0]
    for k in range(1, len(pts)):
        S.append(S[-1] + (pts[k] - pts[k - 1]).length)
    total = S[-1]

    def at(s):
        for k in range(1, len(pts)):
            if s <= S[k] + 1e-9:
                t = (s - S[k - 1]) / max(1e-9, S[k] - S[k - 1])
                p = pts[k - 1].lerp(pts[k], t)
                r0, r1 = ctrl_radii[k - 1], ctrl_radii[k]
                return p, (r0[0] + (r1[0] - r0[0]) * t, r0[1] + (r1[1] - r0[1]) * t)
        return pts[-1], ctrl_radii[-1]

    taken = [(0.0, True), (total, True)]
    for k in range(1, len(pts) - 1):
        taken.append((S[k], True))
    ns = int(math.ceil(total / step))
    for i in range(1, ns):
        taken.append((total * i / ns, False))
    joint_s = []
    for ji in joint_indices:
        sj = S[ji]
        joint_s.append(sj)
        if 0.0 < sj - half_blend < total:
            taken.append((sj - half_blend, True))
        if 0.0 < sj + half_blend < total:
            taken.append((sj + half_blend, True))
    taken.sort()
    # 相邻站点至少留 0.0035m，避免出现 <1mm 的短边在关节弯折时被放大成"假撕裂"；关节站点优先
    MIN_GAP = 0.0035
    uniq = []
    prio = []
    for s, pr in taken:
        s = min(total, max(0.0, s))
        if uniq and s - uniq[-1] < MIN_GAP:
            if pr and not prio[-1]:
                uniq[-1] = s
                prio[-1] = True
            continue
        uniq.append(s)
        prio.append(pr)
    centers, radii = [], []
    for s in uniq:
        p, r = at(s)
        centers.append(p)
        radii.append(r)
    return centers, radii, uniq, joint_s


def ellipsoid_surface(center, radii, direction):
    d = Vector(direction).normalized()
    p = Vector(center) + Vector((d.x * radii[0], d.y * radii[1], d.z * radii[2]))
    n = Vector((d.x / radii[0], d.y / radii[1], d.z / radii[2])).normalized()
    return p, n


# ---------------------------------------------------------------------------
# 造型参数（与 CatRig 关节坐标对齐）
# ---------------------------------------------------------------------------
HEAD_C = Vector((0.0, -0.126, 0.209))
HEAD_R = (0.046, 0.048, 0.042)
SHOULDER_L = (-0.044, -0.070, 0.155)
ELBOW_L = (-0.048, -0.045, 0.105)
WRIST_L = (-0.048, -0.072, 0.045)
BALL_F_L = (-0.048, -0.082, 0.018)
HIP_L = (-0.048, 0.082, 0.146)
KNEE_L = (-0.050, 0.042, 0.104)
HOCK_L = (-0.048, 0.088, 0.055)
BALL_H_L = (-0.048, 0.074, 0.018)


def _band(v, center, half, soft=0.035):
    """带软边的条带强度 0..1。"""
    return clamp01((half + soft - abs(v - center)) / soft)


def head_fur_color(p):
    """颅骨/腮统一的狸花配色：正脸渐变到浅暖棕，额纹 M + 脸颊纹直接画在顶点色上。"""
    d = Vector(((p.x - HEAD_C.x) / HEAD_R[0], (p.y - HEAD_C.y) / HEAD_R[1],
                (p.z - HEAD_C.z) / HEAD_R[2]))
    if d.length < 1e-6:
        return COL["tabby"]
    d.normalize()
    ax = abs(d.x)
    t = clamp01(((-d.y) * 0.85 + (-d.z) * 0.35 - 0.25) / 0.40)
    base = tuple(COL["tabby"][i] + (COL["tan"][i] - COL["tabby"][i]) * t for i in range(3)) + (1.0,)

    k = 0.0  # 条纹强度
    # 额头 M：中竖线 + 左右斜弧（眉间 → 耳根）
    if d.y < 0.20 and d.z > 0.26:
        k = max(k, _band(ax, 0.0, 0.050, 0.022) if d.z > 0.32 else 0.0)
        target = 0.17 + 0.70 * clamp01((d.z - 0.30) / 0.58)
        k = max(k, _band(ax, target, 0.055, 0.022) if d.z < 0.92 else 0.0)
    # 脸颊两道（从眼尾往后下方斜掠）
    if ax > 0.52 and d.y < 0.25 and -0.48 < d.z < 0.32:
        f = d.z - 0.30 * d.y
        k = max(k, _band(f, 0.02, 0.045, 0.022), _band(f, -0.22, 0.045, 0.022))
    k = clamp01(k)
    if k <= 0.0:
        return base
    a, b = base, COL["stripe"]
    return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k, 1.0)


def add_whisker(B, pts, weights):
    """细锥形白胡须：3 点微弯。"""
    ps = [Vector(p) for p in pts]
    ctrl = [ps[0], (ps[0] + ps[1]) * 0.5 + Vector((0.0, 0.0, 0.0022)), ps[1], ps[2]]
    rad = [(0.00072, 0.00072), (0.00052, 0.00052), (0.00034, 0.00034), (0.00014, 0.00014)]
    centers, radii, _, _ = sample_polyline(ctrl, rad, step=0.008)
    add_loft(B, centers, radii, seg=6,
             color_fn=lambda k, j, a, p: COL["white"],
             weight_fn=lambda k, s, p: weights)


def build_head(B):
    head_w = {"head": 1.0}
    # 颅骨：大而圆，细网格（条纹画在顶点色上）
    add_ellipsoid(B, HEAD_C, HEAD_R, head_fur_color, head_w, seg=56, rings=32)
    # 腮（左右，颜色跟颅骨同一函数，自然融合，不做成独立球）
    for side in (-1.0, 1.0):
        add_ellipsoid(B, (side * 0.029, -0.140, 0.193), (0.022, 0.021, 0.018),
                      head_fur_color, head_w, seg=20, rings=12)
    # 口鼻（白）：主鼻口 + 左右胡须垫
    add_ellipsoid(B, (0.0, -0.165, 0.1925), (0.025, 0.014, 0.0125), COL["white"], head_w, seg=20, rings=12)
    for side in (-1.0, 1.0):
        add_ellipsoid(B, (side * 0.012, -0.1685, 0.1895), (0.0098, 0.0088, 0.0072),
                      COL["white"], head_w, seg=14, rings=8)
    # 粉鼻（小巧）+ 人中
    add_ellipsoid(B, (0.0, -0.1778, 0.1995), (0.0060, 0.0042, 0.0042),
                  COL["pink"], head_w, seg=14, rings=8)
    add_ellipsoid(B, (0.0, -0.1786, 0.1938), (0.0009, 0.0016, 0.0036),
                  COL["stripe"], head_w, seg=8, rings=5)
    # 下巴（随 jaw）
    jaw_w = {"jaw": 0.85, "head": 0.15}
    add_ellipsoid(B, (0.0, -0.158, 0.1885), (0.010, 0.011, 0.0062), COL["white"], jaw_w, seg=16, rings=9)

    # 眼睛：贴颅骨表面、圆大、薄层不凸出（深色眼线 / 琥珀虹膜 / 圆瞳 / 双高光）
    for side in (-1.0, 1.0):
        d = Vector((0.36 * side, -0.90, 0.23))
        p, n = ellipsoid_surface(HEAD_C, HEAD_R, d)
        rot = basis_from_normal(n)
        layers = [
            ("stripe", (0.0122, 0.0134, 0.0032), 0.0000),
            ("iris", (0.0111, 0.0123, 0.0030), 0.0008),
            ("stripe", (0.0064, 0.0080, 0.0016), 0.0026),
        ]
        for mat, rad, off in layers:
            add_ellipsoid(B, p + n * off, rad, COL[mat], head_w, seg=20, rings=10, rot=rot)
        xh, yh = rot.col[0], rot.col[1]
        shine = p + n * 0.0039 + xh * (-0.0032 * side) + yh * 0.0036
        add_ellipsoid(B, shine, (0.0028, 0.0028, 0.0015), COL["white"], head_w, seg=10, rings=6, rot=rot)
        shine2 = p + n * 0.0039 + xh * (0.0020 * side) + yh * (-0.0032)
        add_ellipsoid(B, shine2, (0.0013, 0.0013, 0.0011), COL["white"], head_w, seg=8, rings=5, rot=rot)

    # 白胡须：左右各 3 根（长度约 0.6 个头宽） + 眉须各 1 根
    for side in (-1.0, 1.0):
        for (rz, tz, dx) in ((0.1935, 0.200, 0.060), (0.1905, 0.190, 0.066), (0.1875, 0.179, 0.060)):
            root = (side * 0.019, -0.168, rz)
            mid = (side * (0.019 + dx * 0.55), -0.178, (rz + tz) * 0.5 + 0.0022)
            tip = (side * (0.019 + dx), -0.174, tz)
            add_whisker(B, (root, mid, tip), head_w)
        root = (side * 0.020, -0.158, 0.230)
        mid = (side * 0.030, -0.166, 0.239)
        tip = (side * 0.040, -0.164, 0.246)
        add_whisker(B, (root, mid, tip), head_w)


def ear_weight(side):
    tag = "L" if side < 0 else "R"
    bones = ["head", "ear.01." + tag, "ear.02." + tag]
    starts = [-1.0, 0.228, 0.262]

    def fn(pos):
        return chain_weights(pos.z, starts, bones, 0.009)

    return fn


def build_ear(B, side):
    wfn = ear_weight(side)
    # 外侧耳廓：大三角（基部宽、向外上微倾、前后也有厚度）
    ctrl = [
        (side * 0.030, -0.106, 0.222),
        (side * 0.035, -0.106, 0.238),
        (side * 0.040, -0.106, 0.256),
        (side * 0.045, -0.106, 0.274),
        (side * 0.049, -0.106, 0.288),
        (side * 0.051, -0.106, 0.295),
    ]
    rad = [(0.0200, 0.0135), (0.0215, 0.0128), (0.0158, 0.0092),
           (0.0098, 0.0052), (0.0042, 0.0020), (0.0012, 0.0009)]
    centers, radii, svals, js = sample_polyline(ctrl, rad, joint_indices=(), step=0.0075)

    def cfn(k, j, a, p):
        return COL["tabby"]

    def wfn_ring(k, s, p):
        return wfn(p)

    add_loft(B, centers, radii, seg=14, color_fn=cfn, weight_fn=wfn_ring)

    # 粉色内耳：完整浮在耳廓前表面之前（不穿插 → 边界干净），比耳廓小一圈留棕色边
    ctrl_in = []
    for (x, y, z), (rx, ry) in zip(ctrl[1:5], rad[1:5]):
        ctrl_in.append((x, y - ry - 0.0003, z))
    rad_in = [(0.0108, 0.0008), (0.0080, 0.0008), (0.0048, 0.0007), (0.0018, 0.0006)]
    cin, rin, _, _ = sample_polyline(ctrl_in, rad_in, step=0.0075)
    add_loft(B, cin, rin, seg=12, color_fn=lambda k, j, a, p: COL["pink"], weight_fn=wfn_ring)


def torso_weight_fn():
    bones = ["hips", "spine.01", "spine.02", "chest"]
    starts = [0.0, 0.070, 0.105, 0.140]  # s = 0.115 - y：髋 0.080 / 脊1 0.045 / 脊2 0.010 / 胸 −0.025

    def fn(pos):
        return chain_weights(0.115 - pos.y, starts, bones, 0.020)

    return fn


TORSO_STATIONS = [
    # (y, cz, rx, rz)  —— 细长身形：腰收窄（rx 0.034），胸/臀略宽托住四肢
    (0.112, 0.146, 0.008, 0.009),
    (0.106, 0.147, 0.028, 0.030),
    (0.096, 0.147, 0.040, 0.042),
    (0.082, 0.148, 0.046, 0.048),
    (0.064, 0.150, 0.043, 0.046),
    (0.046, 0.152, 0.038, 0.042),
    (0.028, 0.153, 0.034, 0.040),
    (0.010, 0.155, 0.035, 0.041),
    (-0.010, 0.156, 0.038, 0.044),
    (-0.026, 0.158, 0.042, 0.047),
    (-0.046, 0.159, 0.047, 0.049),
    (-0.062, 0.160, 0.043, 0.046),
    (-0.074, 0.164, 0.033, 0.034),
    (-0.082, 0.168, 0.022, 0.023),
    (-0.088, 0.171, 0.008, 0.009),
]

# 背部/体侧虎斑条带中心（y，从臀到胸），画在顶点色上
TORSO_STRIPE = [(0.088, 0.0055), (0.064, 0.0070), (0.039, 0.0055),
                (0.015, 0.0068), (-0.010, 0.0055), (-0.035, 0.0062)]  # (中心 y, 半宽)


def torso_color(y, a, rz):
    """躯干配色：白肚皮（下侧）+ 沿体侧往下绕的狸花横纹（从脊背往两侧弯下来）。"""
    sin_a = math.sin(a)
    cos_a = abs(math.cos(a))
    if y < 0.078 and sin_a < -0.40:
        base = COL["white"]
    else:
        base = COL["tabby"]
    k = 0.0
    if sin_a > -0.34:
        yy = y + 0.016 * (cos_a ** 1.2) - 0.006 * (cos_a ** 2.0)  # 往两侧略往后弯
        for c, hw in TORSO_STRIPE:
            k = max(k, clamp01((hw + 0.0060 - abs(yy - c)) / 0.0060))
    k = clamp01(k)
    if k <= 0.0:
        return base
    if base is COL["white"]:
        return COL["white"]  # 白肚皮上不画深纹
    b = COL["stripe"]
    return (base[0] + (b[0] - base[0]) * k, base[1] + (b[1] - base[1]) * k, base[2] + (b[2] - base[2]) * k, 1.0)


def densify_stations(stations, max_gap=0.0085):
    out = [stations[0]]
    for i in range(1, len(stations)):
        y0, z0, rx0, rz0 = stations[i - 1]
        y1, z1, rx1, rz1 = stations[i]
        n = max(1, int(math.ceil(abs(y1 - y0) / max_gap)))
        for k in range(1, n + 1):
            t = k / n
            out.append((y0 + (y1 - y0) * t, z0 + (z1 - z0) * t,
                        rx0 + (rx1 - rx0) * t, rz0 + (rz1 - rz0) * t))
    return out


def build_torso(B):
    wfn = torso_weight_fn()
    seg = 36
    stations = densify_stations(TORSO_STATIONS)
    ring_ids = []
    for k, (y, cz, rx, rz) in enumerate(stations):
        ring = []
        for j in range(seg):
            a = 2 * math.pi * j / seg
            p = Vector((math.cos(a) * rx, y, cz + math.sin(a) * rz))
            ring.append(B.add_vert(p, torso_color(y, a, rz), wfn(p)))
        ring_ids.append(ring)
    # 封口
    p0 = Vector((0.0, 0.116, 0.146))
    p1 = Vector((0.0, -0.091, 0.172))
    i0 = B.add_vert(p0, COL["tabby"], wfn(p0))
    i1 = B.add_vert(p1, COL["white"], wfn(p1))
    for j in range(seg):
        B.add_face((i0, ring_ids[0][j], ring_ids[0][(j + 1) % seg]))
        B.add_face((i1, ring_ids[-1][(j + 1) % seg], ring_ids[-1][j]))
    for k in range(len(ring_ids) - 1):
        a, b = ring_ids[k], ring_ids[k + 1]
        for j in range(seg):
            B.add_face((a[j], b[j], b[(j + 1) % seg], a[(j + 1) % seg]))


def build_neck(B):
    ctrl = [
        (0.0, -0.062, 0.160),
        (0.0, -0.070, 0.164),
        (0.0, -0.086, 0.180),
        (0.0, -0.098, 0.192),
        (0.0, -0.112, 0.200),
    ]
    rad = [(0.030, 0.028), (0.027, 0.025), (0.024, 0.023), (0.023, 0.023), (0.024, 0.024)]
    centers, radii, svals, js = sample_polyline(ctrl, rad, joint_indices=(1, 3), step=0.010)
    # 边界：neck head（idx1）、neck tail = head head（idx3）
    bones = ["chest", "neck", "head"]
    starts = [0.0, js[0], js[1]]

    def wfn(k, s, p):
        return chain_weights(s, starts, bones, 0.013)

    def cfn(k, j, a, p):
        # 喉部白色（环截面朝下的一侧）
        return COL["white"] if math.sin(a) > 0.15 else COL["tabby"]

    add_loft(B, centers, radii, seg=14, color_fn=cfn, weight_fn=wfn)


def build_torso_extras(B):
    # 白色胸围兜（贴在胸前，随 chest）：单个竖长椭球，上接下巴、下垂到胸口（无拼缝）
    add_ellipsoid(B, (0.0, -0.072, 0.1425), (0.031, 0.016, 0.047), COL["white"],
                  {"chest": 1.0}, seg=24, rings=14)
    # 胸前虎斑小领（围兜上方一块深色？留白更干净，不加）


def leg_color_bands(frac, bands):
    for (c, h) in bands:
        if abs(frac - c) <= h:
            return COL["stripe"]
    return COL["tabby"]


def build_front_leg(B, side):
    tag = "L" if side < 0 else "R"
    sx = side
    ctrl = [
        (sx * 0.030, -0.056, 0.170),   # 0 肩顶（埋进躯干，scapula 区）
        (sx * 0.039, -0.070, 0.155),   # 1 肩关节（upperarm 头）
        (sx * 0.044, -0.057, 0.130),   # 2 上臂中段
        (sx * 0.048, -0.045, 0.105),   # 3 肘（forearm 头）
        (sx * 0.048, -0.059, 0.074),   # 4 前臂中段
        (sx * 0.048, -0.072, 0.045),   # 5 腕（metacarpus 头）
        (sx * 0.048, -0.082, 0.018),   # 6 球部（metacarpus 尾）
    ]
    rad = [(0.0160, 0.0160), (0.0195, 0.0195), (0.0180, 0.0180), (0.0162, 0.0162),
           (0.0148, 0.0148), (0.0122, 0.0122), (0.0118, 0.0118)]
    centers, radii, svals, js = sample_polyline(ctrl, rad, joint_indices=(1, 3, 5), step=0.010, half_blend=0.008)
    bones = ["scapula." + tag, "upperarm." + tag, "forearm." + tag, "metacarpus." + tag]
    starts = [0.0, js[0], js[1], js[2]]
    total = svals[-1]
    bands = [(0.18, 0.028), (0.35, 0.028), (0.51, 0.026), (0.66, 0.024)]

    def wfn(k, s, p):
        return chain_weights(s, starts, bones, 0.014)

    def cfn(k, j, a, p):
        frac = svals[k] / total
        if frac > 0.82:
            return COL["white"]  # 前臂下段到球部白袜子
        return leg_color_bands(frac, bands)

    add_loft(B, centers, radii, seg=12, color_fn=cfn, weight_fn=wfn)

    # 白爪（前爪掌垫 + 两个趾凸）
    ball_y = BALL_F_L[1]
    toes = "toes_front." + tag
    meta = "metacarpus." + tag

    def foot_w(p):
        t = clamp01(0.5 + (ball_y - p.y) / 0.020)
        return {toes: t, meta: 1.0 - t}

    add_ellipsoid(B, (sx * 0.048, -0.089, 0.0135), (0.0165, 0.024, 0.0125),
                  COL["white"], foot_w, seg=16, rings=9)
    for dx in (-0.0075, 0.0075):
        add_ellipsoid(B, (sx * 0.048 + dx, -0.104, 0.0115), (0.0075, 0.0085, 0.0090),
                      COL["white"], {toes: 1.0}, seg=10, rings=6)


def build_hind_leg(B, side):
    tag = "L" if side < 0 else "R"
    sx = side
    ctrl = [
        (sx * 0.030, 0.088, 0.148),    # 0 髋顶（埋进躯干，hips 区）
        (sx * 0.042, 0.082, 0.144),    # 1 髋关节（thigh 头）
        (sx * 0.045, 0.062, 0.125),    # 2 大腿中段
        (sx * 0.048, 0.042, 0.104),    # 3 膝（shin 头）
        (sx * 0.048, 0.066, 0.079),    # 4 小腿中段
        (sx * 0.048, 0.088, 0.055),    # 5 跗（metatarsus 头）
        (sx * 0.048, 0.081, 0.036),    # 6 跖中段
        (sx * 0.048, 0.074, 0.018),    # 7 球部（metatarsus 尾）
    ]
    rad = [(0.0160, 0.0160), (0.0220, 0.0220), (0.0205, 0.0205), (0.0160, 0.0160),
           (0.0148, 0.0148), (0.0122, 0.0122), (0.0112, 0.0112), (0.0116, 0.0116)]
    centers, radii, svals, js = sample_polyline(ctrl, rad, joint_indices=(1, 3, 5), step=0.010, half_blend=0.008)
    bones = ["hips", "thigh." + tag, "shin." + tag, "metatarsus." + tag]
    starts = [0.0, js[0], js[1], js[2]]
    total = svals[-1]
    bands = [(0.20, 0.028), (0.37, 0.026), (0.52, 0.025), (0.66, 0.023)]

    def wfn(k, s, p):
        return chain_weights(s, starts, bones, 0.020)

    def cfn(k, j, a, p):
        frac = svals[k] / total
        if frac > 0.80:
            return COL["white"]
        return leg_color_bands(frac, bands)

    add_loft(B, centers, radii, seg=12, color_fn=cfn, weight_fn=wfn)

    # 白爪（后爪）
    ball_y = BALL_H_L[1]
    toes = "toes_hind." + tag
    meta = "metatarsus." + tag

    def foot_w(p):
        t = clamp01(0.5 + (ball_y - p.y) / 0.020)
        return {toes: t, meta: 1.0 - t}

    add_ellipsoid(B, (sx * 0.048, 0.064, 0.0135), (0.0165, 0.025, 0.0125),
                  COL["white"], foot_w, seg=16, rings=9)
    for dx in (-0.0075, 0.0075):
        add_ellipsoid(B, (sx * 0.048 + dx, 0.048, 0.0115), (0.0075, 0.0085, 0.0090),
                      COL["white"], {toes: 1.0}, seg=10, rings=6)


def build_tail(B):
    ctrl = [
        (0.0, 0.070, 0.146),
        (0.0, 0.088, 0.148),
        (0.0, 0.118, 0.152),
        (0.0, 0.148, 0.162),
        (0.0, 0.176, 0.176),
        (0.0, 0.200, 0.196),
        (0.0, 0.218, 0.222),
        (0.0, 0.227, 0.238),
    ]
    rad = [(0.022, 0.022), (0.0200, 0.0200), (0.0175, 0.0175), (0.0155, 0.0155),
           (0.0140, 0.0140), (0.0122, 0.0122), (0.0100, 0.0100), (0.0030, 0.0030)]
    # 关节：tail.01 头（idx1）、tail.02（idx2）、tail.03（idx3）、tail.04（idx4）、tail.05（idx5）
    centers, radii, svals, js = sample_polyline(ctrl, rad, joint_indices=(1, 2, 3, 4, 5),
                                                step=0.009, half_blend=0.007)
    bones = ["hips", "tail.01", "tail.02", "tail.03", "tail.04", "tail.05"]
    starts = [0.0] + js
    total = svals[-1]
    bands = [(0.16, 0.032), (0.33, 0.030), (0.50, 0.028), (0.67, 0.026), (0.83, 0.024)]

    def wfn(k, s, p):
        return chain_weights(s, starts, bones, 0.011)

    def cfn(k, j, a, p):
        frac = svals[k] / total
        if frac > 0.93:
            return COL["stripe"]  # 深色尾尖
        return leg_color_bands(frac, bands)

    add_loft(B, centers, radii, seg=14, color_fn=cfn, weight_fn=wfn)


# ---------------------------------------------------------------------------
# 组装网格 + 绑定
# ---------------------------------------------------------------------------
def build_mesh(rig, arm):
    B = Builder()
    build_torso(B)
    build_torso_extras(B)
    build_neck(B)
    build_head(B)
    build_ear(B, -1.0)
    build_ear(B, 1.0)
    build_front_leg(B, -1.0)
    build_front_leg(B, 1.0)
    build_hind_leg(B, -1.0)
    build_hind_leg(B, 1.0)
    build_tail(B)
    return finalize_mesh(B, rig, arm)


def finalize_mesh(B, rig, arm):
    scn = bpy.context.scene
    me = bpy.data.meshes.new("CatBodyMesh")
    me.from_pydata(B.v, [], B.f)
    me.update()

    # 统一外法线
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()

    # 平滑着色
    me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))

    # 顶点色（POINT / FLOAT_COLOR，线性）
    attr = me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    flat = []
    for c in B.col:
        flat.extend(c)
    attr.data.foreach_set("color", flat)
    me.color_attributes.active_color = attr
    me.color_attributes.render_color_index = 0

    # 材质：Principled + Color Attribute
    mat = bpy.data.materials.new("PetCatSkin")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    bsdf.inputs["Roughness"].default_value = 0.82
    try:
        bsdf.inputs["Specular IOR Level"].default_value = 0.25
    except KeyError:
        pass
    ca = nt.nodes.new("ShaderNodeVertexColor")
    ca.layer_name = "Col"
    nt.links.new(ca.outputs["Color"], bsdf.inputs["Base Color"])
    me.materials.append(mat)

    ob = bpy.data.objects.new("CatBody", me)
    scn.collection.objects.link(ob)

    # 顶点组（按 deform 骨建组）
    deform_names = sorted(b.name for b in arm.bones if b.use_deform)
    for n in deform_names:
        ob.vertex_groups.new(name=n)
    vg = ob.vertex_groups
    for i, w in enumerate(B.w):
        # 归一化
        tot = sum(w.values())
        assert tot > 1e-6, "vertex %d 没有权重" % i
        for bone, val in w.items():
            if bone not in deform_names:
                raise RuntimeError("权重引用了非 deform 骨：%s" % bone)
            vg[bone].add([i], val / tot, "REPLACE")

    # 绑定：父级 + Armature 修改器
    ob.parent = rig
    mod = ob.modifiers.new("Armature", "ARMATURE")
    mod.object = rig
    mod.use_vertex_groups = True
    return ob


# ---------------------------------------------------------------------------
# 姿态工具
# ---------------------------------------------------------------------------
def reset_all(rig):
    R.reset_pose(rig)
    for b in rig.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.location = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()


def pose_rot(rig, name, x=0.0, y=0.0, z=0.0):
    b = rig.pose.bones[name]
    b.rotation_mode = "XYZ"
    b.rotation_euler = (math.radians(x), math.radians(y), math.radians(z))
    bpy.context.view_layer.update()


def pose_move(rig, name, dx=0.0, dy=0.0, dz=0.0):
    b = rig.pose.bones[name]
    m = b.matrix.copy()
    m.translation = m.translation + Vector((dx, dy, dz))
    b.matrix = m
    bpy.context.view_layer.update()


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
            continue  # 封口中心 / 尖端的小边不参与撕裂判定（绝对长度 <2.5mm）
        l1 = (posed[a] - posed[b]).length
        r = l1 / l0
        acc += r
        cnt += 1
        if r > worst:
            worst = r
            worst_edge = (a, b, l0, l1)
    return worst, (acc / max(1, cnt)), worst_edge


def edge_desc(ob, wed):
    if not wed:
        return "-"
    a, b, l0, l1 = wed
    me = ob.data
    va, vb = me.vertices[a], me.vertices[b]
    names = {g.index: g.name for g in ob.vertex_groups}

    def wstr(v):
        return ",".join("%s:%.2f" % (names[g.group], g.weight) for g in v.groups if g.weight > 0.01)

    return "a(%.3f,%.3f,%.3f)[%s] b(%.3f,%.3f,%.3f)[%s] l0=%.4f l1=%.4f" % (
        va.co.x, va.co.y, va.co.z, wstr(va), vb.co.x, vb.co.y, vb.co.z, wstr(vb), l0, l1)


def apply_iktest(rig):
    reset_all(rig)
    pose_move(rig, "ctrl_paw_front.L", dz=0.05, dy=-0.02)
    pose_move(rig, "ctrl_paw_hind.L", dz=0.05, dy=-0.02)


def apply_stretch(rig):
    """伸懒腰：抬起重心 + 前爪前伸 + 脊柱微弓 + 头前探 + 尾巴上翘。"""
    reset_all(rig)
    # 重心俯仰：绕 ctrl_COG 本地 X 转 +7° → 后腰抬起、前胸压低；前爪向前伸 46mm
    pose_rot(rig, "ctrl_COG", x=7.0)
    pose_move(rig, "ctrl_paw_front.L", dy=-0.046)
    pose_move(rig, "ctrl_paw_front.R", dy=-0.046)
    pose_rot(rig, "neck", x=16.0)
    pose_rot(rig, "head", x=-12.0)
    pose_rot(rig, "tail.01", x=10.0)
    pose_rot(rig, "tail.02", x=6.0)
    pose_rot(rig, "tail.03", x=4.0)
    pose_rot(rig, "jaw", x=-8.0)


def apply_look(rig):
    """转头（看左前方）+ 尾巴摆向一侧。"""
    reset_all(rig)
    pose_rot(rig, "neck", x=6.0, z=32.0)
    pose_rot(rig, "head", x=-4.0, z=24.0)
    pose_rot(rig, "ear.01.L", x=-10.0)
    pose_rot(rig, "ear.01.R", x=6.0)
    for i, nm in enumerate(("tail.01", "tail.02", "tail.03", "tail.04", "tail.05")):
        pose_rot(rig, nm, z=-10.0 - i * 2.0)


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------
def self_check(rig, arm, ob):
    fails = []

    def check(ok, msg, detail=""):
        if not ok:
            fails.append(msg + ("：" + detail if detail else ""))
        print("[check] %s %s %s" % ("PASS" if ok else "FAIL", msg, detail))

    reset_all(rig)
    me = ob.data
    nv = len(me.vertices)
    nf = len(me.polygons)
    deform_names = sorted(b.name for b in arm.bones if b.use_deform)

    # 1) 拓扑基本面数
    check(1500 <= nv <= 10000 and nf >= 1000, "网格规模适中", "verts=%d faces=%d" % (nv, nf))

    # 2) 权重完备 / 归一化 / 影响数 ≤2 / 全 deform 骨都有顶点
    bad_sum = 0
    max_inf = 0
    bad_group = 0
    used = {n: 0 for n in deform_names}
    name_by_idx = {g.index: g.name for g in ob.vertex_groups}
    for v in me.vertices:
        s = sum(g.weight for g in v.groups)
        if abs(s - 1.0) > 1e-3:
            bad_sum += 1
        max_inf = max(max_inf, len(v.groups))
        try:
            for g in v.groups:
                if g.weight > 1e-4:
                    used[name_by_idx[g.group]] += 1
        except Exception:
            bad_group += 1
    unused = [n for n, c in used.items() if c == 0]
    check(bad_sum == 0, "所有顶点权重归一化到 1", "异常 %d 个" % bad_sum)
    check(1 <= max_inf <= 4, "每顶点最多 4 根骨影响", "实际最大 %d" % max_inf)
    check(not unused, "34 根 deform 骨都分到了权重", "缺：%s" % unused)

    # 3) 尺寸 / 贴地 / 对称
    xs = [v.co.x for v in me.vertices]
    ys = [v.co.y for v in me.vertices]
    zs = [v.co.z for v in me.vertices]
    min_z = min(zs)
    check(-0.002 <= min_z <= 0.004, "rest 脚底贴地（最低 z≈0）", "min_z=%.4f" % min_z)
    check(abs(min(xs) + max(xs)) < 0.004, "左右对称", "x ∈ [%.4f, %.4f]" % (min(xs), max(xs)))
    check(-0.19 <= min(ys) and max(ys) >= 0.22, "身体前后长度覆盖头到尾巴",
          "y ∈ [%.3f, %.3f]" % (min(ys), max(ys)))
    check(0.26 <= max(zs) <= 0.30, "最高点（耳尖 + 耳廓顶点）合理", "max_z=%.3f" % max(zs))

    # 4) rest 姿态网格与绑定一致（Armature 不改变形状）
    rest = eval_coords(ob)
    max_rest_dev = max((rest[i] - me.vertices[i].co).length for i in range(nv))
    check(max_rest_dev < 1e-4, "rest 姿态网格零偏移", "max_dev=%.6f m" % max_rest_dev)

    edges = [(e.vertices[0], e.vertices[1]) for e in me.edges]

    # 5) IK 抬爪：左前/左后抬起，右爪贴地，形变不撕裂
    apply_iktest(rig)
    posed = eval_coords(ob)
    lift = max((posed[i] - rest[i]).length for i in range(nv))
    left_front_up = max(posed[i].z for i in range(nv) if rest[i].x < -0.02 and rest[i].y < -0.055)
    right_ground = min(posed[i].z for i in range(nv) if rest[i].x > 0.02 and rest[i].y < -0.055)
    wmax, wmean, wed = stretch_stats(rest, posed, edges)
    check(lift > 0.03, "IK 抬爪能带动网格", "最大位移 %.1f mm" % (lift * 1000))
    check(left_front_up > 0.055, "左前爪被抬起", "左前脚最低 z=%.3f" % left_front_up)
    check(right_ground < 0.004, "右前爪仍贴地", "右前脚最低 z=%.4f" % right_ground)
    check(wmax < 2.2 and wmean < 1.06, "抬爪姿态无撕裂（边长拉伸比）",
          "max=%.2f mean=%.3f worst@%s" % (wmax, wmean, edge_desc(ob, wed)))

    # 6) 伸懒腰：身体拉长、四爪仍接近地面、无撕裂
    apply_stretch(rig)
    posed = eval_coords(ob)
    # 步幅跨度：前爪最前点（着地部分）到后爪最后点，体现伸懒腰「前伸」
    def paw_span(cs):
        front_y = min(cs[i].y for i in range(nv) if rest[i].z < 0.030 and rest[i].y < 0.0)
        hind_y = max(cs[i].y for i in range(nv) if rest[i].z < 0.030 and rest[i].y > 0.0)
        return hind_y - front_y

    span_rest = paw_span(rest)
    span_posed = paw_span(posed)
    front_z = min(posed[i].z for i in range(nv) if rest[i].z < 0.030 and rest[i].y < 0.0)
    hind_z = min(posed[i].z for i in range(nv) if rest[i].z < 0.030 and rest[i].y > 0.0)
    front_err = max((rig.pose.bones["metacarpus." + sd].tail - rig.pose.bones["ctrl_paw_front." + sd].head).length
                    for sd in ("L", "R"))
    hind_err = max((rig.pose.bones["metatarsus." + sd].tail - rig.pose.bones["ctrl_paw_hind." + sd].head).length
                   for sd in ("L", "R"))
    wmax_s, wmean_s, wedge_s = stretch_stats(rest, posed, edges)
    check(span_posed > span_rest + 0.035, "伸懒腰前爪前伸（前后爪跨度明显变大）",
          "%.3f → %.3f m" % (span_rest, span_posed))
    check(front_z < 0.010 and hind_z < 0.010, "伸懒腰四爪贴地",
          "前最低 z=%.4f 后最低 z=%.4f err_f=%.1fmm err_h=%.1fmm"
          % (front_z, hind_z, front_err * 1000, hind_err * 1000))
    check(wmax_s < 2.2 and wmean_s < 1.10, "伸懒腰姿态无撕裂",
          "max=%.2f mean=%.3f worst@%s" % (wmax_s, wmean_s, edge_desc(ob, wedge_s)))

    # 7) 转头 + 尾巴侧摆：颈部与尾巴平滑，无 NaN
    apply_look(rig)
    posed = eval_coords(ob)
    sane = all(math.isfinite(p.x) and math.isfinite(p.y) and math.isfinite(p.z) for p in posed)
    head_x = max(abs(p.x) for p in posed)
    tail_x = max(abs(p.x) for i, p in enumerate(posed) if rest[i].y > 0.14)
    wmax_l, wmean_l, wedge_l = stretch_stats(rest, posed, edges)
    check(sane and head_x > 0.05, "转头能带动头/脸/耳", "头侧向最大 |x|=%.3f" % head_x)
    check(tail_x > 0.02, "尾巴侧摆有效", "尾部最大 |x|=%.3f" % tail_x)
    check(wmax_l < 2.2 and wmean_l < 1.06, "转头摆尾无撕裂",
          "max=%.2f mean=%.3f worst@%s" % (wmax_l, wmean_l, edge_desc(ob, wedge_l)))

    reset_all(rig)
    return fails


# ---------------------------------------------------------------------------
# 预览渲染
# ---------------------------------------------------------------------------
def setup_render(scn):
    os.makedirs(PREV_DIR, exist_ok=True)
    world = bpy.data.worlds.new("SkinPrevWorld")
    world.use_nodes = True
    bg = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (0.93, 0.93, 0.95, 1.0)
    bg.inputs[1].default_value = 0.85
    scn.world = world

    # 主光 + 补光
    sun_d = bpy.data.lights.new("KeySun", "SUN")
    sun_d.energy = 3.0
    sun_d.angle = math.radians(25)
    sun = bpy.data.objects.new("KeySun", sun_d)
    scn.collection.objects.link(sun)
    sun.rotation_euler = (math.radians(48), math.radians(-12), math.radians(35))

    fill_d = bpy.data.lights.new("FillSun", "SUN")
    fill_d.energy = 1.2
    fill = bpy.data.objects.new("FillSun", fill_d)
    scn.collection.objects.link(fill)
    fill.rotation_euler = (math.radians(60), math.radians(0), math.radians(-130))

    # 地台（仅预览）
    bm = bmesh.new()
    bmesh.ops.create_circle(bm, cap_ends=True, segments=48, radius=0.6)
    fm = bpy.data.meshes.new("PrevFloor")
    bm.to_mesh(fm)
    bm.free()
    floor = bpy.data.objects.new("PrevFloor", fm)
    floor.location = (0, 0.02, 0.0)
    fmat = bpy.data.materials.new("PrevFloorMat")
    fmat.use_nodes = True
    fb = next(n for n in fmat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    fb.inputs["Base Color"].default_value = (0.80, 0.80, 0.84, 1.0)
    fb.inputs["Roughness"].default_value = 1.0
    fm.materials.append(fmat)
    scn.collection.objects.link(floor)

    cam_d = bpy.data.cameras.new("SkinPrevCam")
    cam_d.type = "ORTHO"
    cam = bpy.data.objects.new("SkinPrevCam", cam_d)
    scn.collection.objects.link(cam)
    scn.camera = cam

    scn.render.engine = "BLENDER_EEVEE"
    scn.render.resolution_x = 820
    scn.render.resolution_y = 640
    scn.render.resolution_percentage = 100
    scn.render.image_settings.file_format = "PNG"
    scn.render.film_transparent = False
    scn.view_settings.view_transform = "Standard"
    return cam, cam_d


def render_face(scn, cam, cam_d, tag):
    center = Vector((0.0, -0.148, 0.212))
    views = {
        "face_front": (Vector((0.0, -1.0, 0.10)), 0.165),
        "face_34": (Vector((0.62, -0.78, 0.16)), 0.17),
        "face_side": (Vector((1.0, -0.10, 0.06)), 0.17),
    }
    for vname, (offset, scale) in views.items():
        cam.location = center + offset.normalized() * 1.2
        cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam_d.ortho_scale = scale
        path = os.path.join(PREV_DIR, "%s_%s.png" % (tag, vname))
        scn.render.filepath = path
        bpy.ops.render.render(write_still=True)
        print("[render] %s" % path)


def render_tag(scn, cam, cam_d, tag, center=Vector((0.0, 0.015, 0.135)), scale_side=0.46):
    views = {
        "side": (Vector((1.0, 0.0, 0.12)), scale_side, center),
        "front34": (Vector((0.62, -0.80, 0.30)), 0.44, center),
        "top": (Vector((0.0, -0.02, 1.0)), 0.47, Vector((0.0, 0.005, 0.14))),
    }
    for vname, (offset, scale, c) in views.items():
        cam.location = c + offset.normalized() * 1.4
        cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()
        cam_d.ortho_scale = scale
        path = os.path.join(PREV_DIR, "%s_%s.png" % (tag, vname))
        scn.render.filepath = path
        bpy.ops.render.render(write_still=True)
        print("[render] %s" % path)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    rig, arm = R.build_armature()
    R.add_constraints(rig)
    R.tune_pole_angles(rig, arm)
    R.reset_pose(rig)

    ob = build_mesh(rig, arm)

    fails = self_check(rig, arm, ob)
    if fails:
        print("[result] 自检失败 %d 条：" % len(fails))
        for f in fails:
            print("   -", f)
        sys.exit(1)

    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    print("[save] %s" % OUT_BLEND)

    scn = bpy.context.scene
    cam, cam_d = setup_render(scn)
    reset_all(rig)
    render_tag(scn, cam, cam_d, "rest")
    render_face(scn, cam, cam_d, "rest")

    apply_iktest(rig)
    render_tag(scn, cam, cam_d, "iktest")

    apply_stretch(rig)
    render_tag(scn, cam, cam_d, "stretch", center=Vector((0.0, -0.015, 0.130)), scale_side=0.52)

    apply_look(rig)
    render_tag(scn, cam, cam_d, "look", center=Vector((0.0, 0.015, 0.135)), scale_side=0.48)

    reset_all(rig)
    me = ob.data
    print("[stats] verts=%d faces=%d vgroups=%d"
          % (len(me.vertices), len(me.polygons), len(ob.vertex_groups)))
    print("SKIN_OK")


if __name__ == "__main__":
    main()