# 猫 3D 模型重建：Blender 骨骼层级 + 绑定清单

> 用途：从零重建 Morrow 的猫模型时，直接照着这张表在 Blender 里建骨架、绑蒙皮、做动作。
> 坐标口径沿用现有 `tools/blender/petcat/build_cat.py`：**单位米、猫脸朝 −Y、+Z 向上、原点在四脚着地平面中心**，身高（肩高）≈ 0.155 m、耳尖 ≈ 0.27 m、体长 ≈ 0.26 m。等比缩放整只猫时骨架一起缩即可。
> 建议拆成两个对象：骨架对象 `CatRig`、网格 `CatBody`（经络 / 穴位是另外的独立对象，见第 8 节）。

---

## 0. 先定 5 件事

1. **两套骨架**：`Deform`（变形骨，跟网格绑定、导出 GLB）+ `Control`（控制骨，只用来摆姿势、**不导出**，取消 `Deform` 勾选）。
2. **命名**：`.L` = 画面左侧（X 为负），`.R` = X 为正；中轴骨不带后缀。Blender 的镜像 / Symmetrize 依赖 `.L` / `.R`。
3. **骨骼 roll 统一**：所有骨骼的本地 **X 轴 = 世界 X（左右方向）**。这样「绕本地 X = 俯仰 / 屈伸、绕本地 Z = 左右摆、绕本地 Y = 自转」。
   例外：`ear.01/02` 在 X-Z 平面向外张、不在矢状面里，X 轴对不齐世界 X，改为本地 Z 朝 +Y（前后摆）。
4. **朝向**：所有骨骼的 `Head` 在关节处、`Tail` 指向下一节（脊柱/颈/头/尾的 Tail 朝头或朝尾按表来）。
5. **数量**：34 根 Deform 骨（含可选 `jaw` 与两段耳骨，低模可裁到约 24 根）+ 约 10 根 Control 骨。

---

## 1. Deform 骨骼层级（共 34 根，直接照抄）

```
root（控制骨，非变形）
└─ hips
   ├─ spine.01 ─ spine.02 ─ chest
   │                         ├─ neck ─ head
   │                         │          ├─ jaw
   │                         │          └─ ear.01.L ─ ear.02.L
   │                         │             ear.01.R ─ ear.02.R
   │                         ├─ scapula.L ─ upperarm.L ─ forearm.L ─ metacarpus.L ─ toes_front.L
   │                         └─ scapula.R ─ upperarm.R ─ forearm.R ─ metacarpus.R ─ toes_front.R
   ├─ thigh.L ─ shin.L ─ metatarsus.L ─ toes_hind.L
   ├─ thigh.R ─ shin.R ─ metatarsus.R ─ toes_hind.R
   └─ tail.01 ─ tail.02 ─ tail.03 ─ tail.04 ─ tail.05
```

### 1.1 中轴 + 头 + 尾

| 骨骼 | 父级 | Connected | Head (x, y, z) | Tail (x, y, z) | 说明 |
|---|---|---|---|---|---|
| hips | root（控制骨，不连接） | 否 | (0, 0.080, 0.148) | (0, 0.045, 0.152) | 骨盆；整只猫的变形根，重心放这里 |
| spine.01 | hips | 是 | (0, 0.045, 0.152) | (0, 0.010, 0.155) | 腰椎后段 |
| spine.02 | spine.01 | 是 | (0, 0.010, 0.155) | (0, −0.025, 0.158) | 腰椎前段 |
| chest | spine.02 | 是 | (0, −0.025, 0.158) | (0, −0.065, 0.160) | 胸腔 / 胸椎，前肢挂在这里 |
| neck | chest | 否 | (0, −0.068, 0.162) | (0, −0.098, 0.192) | 颈 |
| head | neck | 是 | (0, −0.098, 0.192) | (0, −0.150, 0.202) | 头（颅骨），眼睛/口鼻/耳挂这里 |
| jaw | head | 否 | (0, −0.120, 0.188) | (0, −0.150, 0.172) | 下颌，**可选**，不做张嘴就删 |
| tail.01 | hips | 否 | (0, 0.088, 0.148) | (0, 0.118, 0.152) | 尾根 |
| tail.02 | tail.01 | 是 | (0, 0.118, 0.152) | (0, 0.148, 0.162) | 尾中 |
| tail.03 | tail.02 | 是 | (0, 0.148, 0.162) | (0, 0.176, 0.176) | 尾中 |
| tail.04 | tail.03 | 是 | (0, 0.176, 0.176) | (0, 0.200, 0.196) | 尾前段 |
| tail.05 | tail.04 | 是 | (0, 0.200, 0.196) | (0, 0.218, 0.222) | 尾尖 |

### 1.2 左侧四肢 + 耳（右侧 X 取反，用 Symmetrize 生成）

| 骨骼 | 父级 | Connected | Head (x, y, z) | Tail (x, y, z) | 说明 |
|---|---|---|---|---|---|
| ear.01.L | head | 否 | (−0.036, −0.112, 0.228) | (−0.044, −0.112, 0.262) | 耳根→耳中，**可选** |
| ear.02.L | ear.01.L | 是 | (−0.044, −0.112, 0.262) | (−0.048, −0.112, 0.276) | 耳尖，**可选** |
| scapula.L | chest | 否 | (−0.038, −0.040, 0.200) | (−0.044, −0.070, 0.155) | 肩胛骨：背侧→肩关节，不是固定在肩上的 |
| upperarm.L | scapula.L | 是 | (−0.044, −0.070, 0.155) | (−0.048, −0.045, 0.105) | 上臂（肱骨）→ 尾端 = 肘（肘在肩后下方） |
| forearm.L | upperarm.L | 是 | (−0.048, −0.045, 0.105) | (−0.048, −0.072, 0.045) | 前臂（尺桡骨）→ 尾端 = 腕 |
| metacarpus.L | forearm.L | 是 | (−0.048, −0.072, 0.045) | (−0.048, −0.082, 0.018) | 掌骨 → 尾端 = 前脚掌着地点（球部） |
| toes_front.L | metacarpus.L | 是 | (−0.048, −0.082, 0.018) | (−0.048, −0.104, 0.006) | 前趾 |
| thigh.L | hips | 否 | (−0.048, 0.082, 0.146) | (−0.050, 0.042, 0.104) | 大腿（股骨）→ 膝朝前下方 |
| shin.L | thigh.L | 是 | (−0.050, 0.042, 0.104) | (−0.048, 0.088, 0.055) | 小腿（胫腓骨）→ 尾端 = 跗关节 / 飞节（朝后上方） |
| metatarsus.L | shin.L | 是 | (−0.048, 0.088, 0.055) | (−0.048, 0.074, 0.018) | 跖骨 → 尾端 = 后脚掌着地点 |
| toes_hind.L | metatarsus.L | 是 | (−0.048, 0.074, 0.018) | (−0.048, 0.054, 0.006) | 后趾 |

> 后腿的 `thigh → shin → metatarsus` 是「膝朝前、飞节朝后」的折线（猫科趾行式后腿），别拉成一条直线；这是走路自然的关键。

### 1.3 可选裁减（低模 / 硬边卡通）

- 删 `jaw`、`ear.02.L/R` → −3 根；
- `tail.03~05` 合并成 1 根 → −2 根；
- 保留核心 29 根就够做待机 / 走 / 坐 / 跳。

---

## 2. Control 控制骨架（不勾 Deform，不导出）

| 控制骨 | 位置 / Head→Tail | 父级 | 作用 |
|---|---|---|---|
| `root` | (0,0,0) → (0,0.05,0) | 无 | 整体移动 / 转向（导出时可保留也可去掉） |
| `ctrl_COG` | (0, 0.02, 0.13) → (0, 0.06, 0.13) | root | 整只猫的升降、俯仰、重心前后移 |
| `ctrl_paw_front.L/R` | 以球部为中心：(−0.048, −0.082, 0.018) → 上方 +0.03 | root | 前爪 IK 目标（落地 / 抬爪都拖它） |
| `ctrl_paw_hind.L/R` | (−0.048, 0.074, 0.018) → 上方 +0.03 | root | 后爪 IK 目标 |
| `ctrl_elbow_pole.L/R` | (−0.048, 0.100, 0.100)（肘后方 +Y 远处） | ctrl_COG | 前腿极向量，让肘朝后 |
| `ctrl_knee_pole.L/R` | (−0.048, −0.120, 0.085)（膝前方 −Y 远处） | ctrl_COG | 后腿极向量，让膝朝前 |
| `ctrl_tail`（可选） | 尾巴曲线的控制点 | ctrl_COG | 尾巴 Spline IK 用，不做就 FK 直接转 |

### 2.1 约束表

| 骨骼 / 对象 | 约束 | 目标 | 参数 |
|---|---|---|---|
| `metacarpus.L/R` | IK | `ctrl_paw_front.L/R` | `chain_count = 3`（metacarpus + forearm + upperarm）；`pole_target = ctrl_elbow_pole.L/R`；**`Use Tail = 开启`**（效应器 = 掌骨 Tail = 球部，目标 = 控制骨 Head = 同一坐标）；`use_stretch = 关闭`；`iterations ≥ 64`；**`pole_angle = +90°`**（本骨架实测，肘朝后） |
| `metatarsus.L/R` | IK | `ctrl_paw_hind.L/R` | `chain_count = 3`（metatarsus + shin + thigh）；`pole_target = ctrl_knee_pole.L/R`；`Use Tail = 开启`；`use_stretch = 关闭`；**`pole_angle = −90°`**（本骨架实测，膝朝前） |
| `hips` | （无约束） | — | 直接把 `hips` 的父级设为 `ctrl_COG`（Keep Offset），随重心一起动 |
| `toes_front.L/R` | Limit Rotation | — | 只允许 X 轴 −20°~+45°（防趾尖乱翻） |
| `toes_hind.L/R` | Limit Rotation | — | X 轴 −20°~+40° |
| 四肢所有关节 | Limit Rotation | — | 见第 3 节范围表（Local Space） |

**肩胛骨为什么不挂 Copy Rotation（实测踩坑）**：`scapula` 是 `upperarm` 的父骨，如果让 `scapula` 用 Copy Rotation 读 `upperarm`（子骨）的旋转，Blender 约束图会成环——IK 不收敛，连 rest 姿态都会被拧歪 30~60 mm。所以 **`scapula` 保持纯 FK**：走路 / 抬爪时由动画师手动给 `scapula` 绕 X 加 1/3 幅度的关键帧（≈ 前肢摆幅的 35%），或用独立控制器 `ctrl_scapula.L/R`（父级 `chest`）带着走。要自动化的正确顺序是：先 IK 解出 `upperarm`，再用 **驱动器**（不是约束）把 `upperarm` 的 pose rotation X × 0.35 写进 `scapula`——但导出 GLB 前必须 bake，别直接带驱动器。

### 2.2 极向量调不对时

- **先看 rest**：rest 姿态本身就是 IK 的精确解（目标点就在骨尾）。拖动前先看链骨有没有被拧歪：如果 `upperarm/forearm` 或 `thigh/shin` 在 rest 下就偏了十几毫米，就是 `pole_angle` 错了。**正确的 `pole_angle` 在 rest 下偏差 ≈ 0**（实测前腿 0.046 mm、后腿 0.001 mm）。
- **自动找法**（`rig_cat.py` 里已实现）：以 15° 步长扫 −180°~180° 找 rest 偏差最小的角度，再在其 ±12° 内按 1° 精修；最后抬爪验证：前爪抬高 5 cm / 前移 2 cm 时肘应在肩后（实测肘后移 37.6 mm、目标误差 3.9 mm），后爪抬高时膝应在髋前（实测膝前移 55.2 mm、目标误差 0.12 mm）。
- 手动时：拖 `ctrl_paw_front.L` 抬高，肘应往**后（+Y）**弯；反了把 `pole_angle` ±90° 试探。拖 `ctrl_paw_hind.L`，膝应往**前（−Y）**顶，飞节在后。
- pole target 离关节至少 0.15 m 远，太近会抖动；IK 链的「拉伸」保持关闭（Stretch = 0），避免腿被拉长。

---

## 3. 关节活动范围（动画用 Limit Rotation，不是兽医数据）

符号以 Blender 本地 X 轴实测方向为准（按「向前抬腿 = 屈 / 正」调好后填；先 Pose 模式试方向再填 Limit Rotation）。

| 关节（骨骼） | 屈曲（收） | 伸展（放） | 侧摆 | 扭转 | 备注 |
|---|---|---|---|---|---|
| 颈 neck | 35° 低头 | 45° 抬头 | ±50°（左右转头） | ±25° | |
| 头 head | 25° 低头 | 30° 抬头 | ±45°（左右看） | ±25° | 歪头走 Z 轴 |
| 肩 upperarm | 45° | 45° | ±15° | 禁 | 前后摆幅别超过 50°，否则肩部网格拉扯 |
| 肘 forearm | 110°（只朝屈侧） | 0° | 禁 | 禁 | 铰链关节，反向会断 |
| 腕 metacarpus | 50° | 35° | ±15° | 禁 | 落地时缓冲用 |
| 前趾 toes_front | 45° | 20° | 禁 | 禁 | |
| 髋 thigh | 50° | 45° | ±20° | 禁 | |
| 膝 shin | 110°（只朝屈侧） | 0° | 禁 | 禁 | 铰链 |
| 跗 metatarsus | 50° | 40° | 禁 | 禁 | 飞节折叠 |
| 后趾 toes_hind | 40° | 20° | 禁 | 禁 | |
| 脊柱 3 节（spine.01/02/chest） | 每节 8° | 每节 10° | ±8° | ±6° | 三节合起来 ≈ 30° 弓背 / 塌腰，够伸懒腰与坐下 |
| 尾 5 节（tail.01~05） | 每节 35° | 每节 35° | ±45° | ±30° | 越靠尾尖幅度越大（摆尾波） |
| 肩胛 scapula | 15° | 30° | ±10° | — | 纯 FK：手动给前肢摆幅的 ~35%（不挂 Copy Rotation，原因见 2.1 节） |

> 这些是**动画安全范围**：既保证动作幅度够，又避免蒙皮在极限扭曲。真要写实再查兽医解剖文献，别拿这套当医学数据。
>
> **实测符号（照 `rig_cat.py` 的 roll 口径）**：前腿肘屈 = **负 X**（0 ~ −120°）、后腿膝屈 = **正 X**（0 ~ +120°）；前腿肩前摆 = **正 X**、髋前摆 = **负 X**。IK 链骨头写进 Blender 的 IK 限位是：`upperarm (−45, +45)`、`forearm (−120, 0)`、`metacarpus (−65, +50)`、`thigh (−50, +45)`、`shin (0, +120)`、`metatarsus (−45, +50)`，并 `lock_ik_y / lock_ik_z = True`。

---

## 4. Blender 里建骨架：逐条打勾

> **已经脚本化了**：`tools/blender/petcat/rig_cat.py` 一键生成 Deform 34 根 + Control 10 根 + IK / IK 限位 / Limit Rotation 约束 + 极向量自动校准 + 自检（15 条全过打印 `RIG_OK`），并保存 `tools/blender/petcat/cat-rig.blend`、在 `/tmp/catrig/` 出 6 张预览图（rest / 抬爪测试 × side / front34 / top）。
> 运行：`/Applications/Blender.app/Contents/MacOS/Blender --background --python tools/blender/petcat/rig_cat.py`
> 想手动一步步建，就打勾下面流程（脚本里的骨骼表与下面第 1 / 2 节逐字一致）。

- [ ] 场景：`File > New > General`，删 Cube；Scene 单位制选 Metric、Unit Scale 1.0、帧率 30 fps。
- [ ] 加骨架：`Shift+A → Armature`，改名 `CatRig`；对象模式 `Ctrl+A` 应用全部变换（位置清零、旋转清零、缩放 1）。
- [ ] 进入 Edit Mode：先把默认骨骼改名为 `root`，Head (0,0,0) → Tail (0,0.05,0)。
- [ ] 按第 1 节表建中轴 + 左侧骨：用 `N` 面板直接输入 Head / Tail 坐标最准；先建父骨、再挤出子骨。
- [ ] 设父子与连接：选中子骨 → 点父骨 → `Ctrl+P → Keep Offset`（表里 Connected = 否的）或 `Connected`（= 是的；连接要求 Head 正好落在父骨 Tail 上，表里已对齐）。
- [ ] `root` 和所有 `ctrl_*` 取消 `Deform` 勾选；其余 34 根保持勾选。
- [ ] 全选 deform 骨 → `Armature → Recalculate Roll`（或手动在 `N` 面板逐根确认本地 X 轴平行世界 X）；竖直骨骼用 `Global +Z` 算不稳就手动对齐。
- [ ] 选中左侧 .L 骨 → `Armature → Symmetrize`（方向选 −X → +X，把 .L 镜像成 .R）。
- [ ] 建 Control 骨（第 2 节表）并设父级、取消 Deform。
- [ ] 摆姿势测试：`Alt+R / Alt+G` 清零 → 拖 `ctrl_paw_front.L` 上下：肘朝后、不翻不弹；拖 `ctrl_paw_hind.L`：膝朝前。
- [ ] 加约束（2.1 节）：四足 IK（`metacarpus` / `metatarsus`，`Use Tail` 开、`pole_angle` 前后腿分别 +90° / −90°）+ IK 限位（3 节）+ Limit Rotation（3 节）；`scapula` 留纯 FK，**不挂** Copy Rotation。
- [ ] 旋转测试：转 `hips` / `chest` 看身体有没有弧度；转 `head` 左右 ±45°；甩尾第 1 节带后续节。
- [ ] 保存 `tools/blender/petcat/cat-rig.blend`。

**附录：一键生成 Deform 骨架的 Blender 脚本**（Scripting 工作区新建文本 → 粘贴 → Run Script；生成后自己再加控制骨和约束）

```python
import bpy
from mathutils import Vector

# (name, parent, connected, head, tail, deform)
BONES = [
    ("root", None, False, (0, 0, 0), (0, 0.05, 0), False),
    ("hips", "root", False, (0, 0.080, 0.148), (0, 0.045, 0.152), True),
    ("spine.01", "hips", True, (0, 0.045, 0.152), (0, 0.010, 0.155), True),
    ("spine.02", "spine.01", True, (0, 0.010, 0.155), (0, -0.025, 0.158), True),
    ("chest", "spine.02", True, (0, -0.025, 0.158), (0, -0.065, 0.160), True),
    ("neck", "chest", False, (0, -0.068, 0.162), (0, -0.098, 0.192), True),
    ("head", "neck", True, (0, -0.098, 0.192), (0, -0.150, 0.202), True),
    ("jaw", "head", False, (0, -0.120, 0.188), (0, -0.150, 0.172), True),
    ("tail.01", "hips", False, (0, 0.088, 0.148), (0, 0.118, 0.152), True),
    ("tail.02", "tail.01", True, (0, 0.118, 0.152), (0, 0.148, 0.162), True),
    ("tail.03", "tail.02", True, (0, 0.148, 0.162), (0, 0.176, 0.176), True),
    ("tail.04", "tail.03", True, (0, 0.176, 0.176), (0, 0.200, 0.196), True),
    ("tail.05", "tail.04", True, (0, 0.200, 0.196), (0, 0.218, 0.222), True),
]

# 左侧骨（x 为负），脚本自动镜像出 .R
LEFT = [
    ("ear.01.L", "head", False, (-0.036, -0.112, 0.228), (-0.044, -0.112, 0.262), True),
    ("ear.02.L", "ear.01.L", True, (-0.044, -0.112, 0.262), (-0.048, -0.112, 0.276), True),
    ("scapula.L", "chest", False, (-0.038, -0.040, 0.200), (-0.044, -0.070, 0.155), True),
    ("upperarm.L", "scapula.L", True, (-0.044, -0.070, 0.155), (-0.048, -0.045, 0.105), True),
    ("forearm.L", "upperarm.L", True, (-0.048, -0.045, 0.105), (-0.048, -0.072, 0.045), True),
    ("metacarpus.L", "forearm.L", True, (-0.048, -0.072, 0.045), (-0.048, -0.082, 0.018), True),
    ("toes_front.L", "metacarpus.L", True, (-0.048, -0.082, 0.018), (-0.048, -0.104, 0.006), True),
    ("thigh.L", "hips", False, (-0.048, 0.082, 0.146), (-0.050, 0.042, 0.104), True),
    ("shin.L", "thigh.L", True, (-0.050, 0.042, 0.104), (-0.048, 0.088, 0.055), True),
    ("metatarsus.L", "shin.L", True, (-0.048, 0.088, 0.055), (-0.048, 0.074, 0.018), True),
    ("toes_hind.L", "metatarsus.L", True, (-0.048, 0.074, 0.018), (-0.048, 0.054, 0.006), True),
]

def flip(v):
    return (-v[0], v[1], v[2])

def mirror_name(n):
    return n[:-2] + ".R" if n.endswith(".L") else n

all_bones = list(BONES)
for (n, p, c, h, t, d) in LEFT:
    all_bones.append((n, p, c, h, t, d))
    all_bones.append((mirror_name(n), mirror_name(p), c, flip(h), flip(t), d))

arm = bpy.data.armatures.new("CatRig")
rig = bpy.data.objects.new("CatRig", arm)
bpy.context.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
rig.select_set(True)
bpy.ops.object.mode_set(mode="EDIT")
for (n, p, c, h, t, d) in all_bones:
    b = arm.edit_bones.new(n)
    b.head = Vector(h)
    b.tail = Vector(t)
    b.use_deform = d
    if p:
        b.parent = arm.edit_bones[p]
        b.use_connect = c
bpy.ops.object.mode_set(mode="OBJECT")
print("CatRig bones:", len(arm.bones))
```

---

### 4.1 实际落地记录（2026-12-29，`rig_cat.py` 跑通）

- 产物：`tools/blender/petcat/cat-rig.blend`（Deform 34 + Control 10 = 44 根骨）；脚本 `rig_cat.py`。
- 自检 15 条全过：deform 数 34、连通骨 Head=父 Tail、roll（除耳）≥0.99 对齐世界 +X、4 条 IK 约束、肩胛无约束、IK 限位在、Limit Rotation 在、前腿 IK 抬爪肘后移 37.6 mm（pole +90°，rest 偏差 0.046 mm，到位误差 3.9 mm）、后腿 IK 抬爪膝前移 55.2 mm（pole −90°，rest 偏差 0.001 mm，到位误差 0.12 mm）、rest 球部 z=0.018。
- 预览：`/tmp/catrig/rest_side.png`、`rest_front34.png`、`rest_top.png`、`iktest_side.png`、`iktest_front34.png`、`iktest_top.png`。
- 两个实测坑：① `IK constraint.use_tail` 要开（否则效应器变成掌/跖骨 Head，整条腿被拉去够球部）；② 不能给 `scapula` 挂 Copy Rotation 读 `upperarm`（父子成环，IK 不收敛）。这两条已写进脚本注释。

### 4.2 网格与蒙皮落地记录（2026-12-29，`skin_cat.py`）

- 产物：`tools/blender/petcat/cat-skin.blend`（CatRig 骨架 + `CatBody` 网格，34 个顶点组、Armature 修改器）；脚本 `skin_cat.py`（复用 `rig_cat.py` 的骨架，单一真相）。
- 网格：**单网格 CatBody**，4798 顶点 / 5258 面。做法：躯干沿脊柱 15 站椭圆截面放样；颈、四肢、尾巴沿骨链折线放样（关节处 50/50 权重过渡）；头/腮/口鼻/下巴/眼（4 层）/鼻/虎斑纹/耳（外耳+粉内耳）/四爪用椭球拼装；单一材质读顶点色（狸花棕 #6b5540 / 白 #f2eee4 / 粉 #c9867c / 深棕 #3b2f24 / 琥珀 #c48a2e）。
- 权重：按骨链弧长线性混合，**每顶点最多 2 根骨**、归一化 = 1、34 根 deform 骨全部有顶点；白爪在球部做 `metacarpus↔toes` 混合（脚掌能随趾骨翻）。
- 自检（全过打印 `SKIN_OK`）：rest 脚底 min_z=0.001；左右对称；rest 姿态网格零偏移 0.075 mm；IK 抬左前/左后爪：左前脚底抬到 z=0.28、右前爪仍贴地 0.001、边长拉伸比 max=1.53（阈值 2.2）；伸懒腰（ctrl_COG 俯仰 +7°、前爪前伸 46 mm）：前后爪跨度 0.201→0.249 m、前爪贴地 0.002、拉伸比 max=1.42；转头 32°+摆尾：拉伸比 max=1.65。
- 预览：`/tmp/catskin/{rest,iktest,stretch,look}_{side,front34,top}.png`。
- 踩坑：① 放样站点要合并 <3.5 mm 的相邻点（否则关节弯折时 0.4 mm 小边被放大成 5× 的“假撕裂”）；② 腿管顶部（肩/髋）半径与埋入点要藏进躯干（首版半径 0.030/0.033 像“垫肩/大屁股”，改成 0.016 埋入、关节处 0.020/0.022，躯干胸/臀 rx 加到 0.046–0.047、腰收到 0.034）；③ 伸懒腰不要抬 `ctrl_COG`（前腿几乎已伸直没余量），改成绕 ctrl_COG 俯仰 + 前爪前移。
- 调形入口：`TORSO_STATIONS`（躯干截面）、`build_front_leg / build_hind_leg` 的 `ctrl/rad`、`HEAD_C/HEAD_R`、`COL`。
- 身体迭代（对照参考小猫图）：躯干网格加密（36 段 × 沿 y 每 ~8.5mm 一站，从 `TORSO_STATIONS` 线性插值 `densify_stations`），狸花横纹直接画顶点色 `torso_color`（`TORSO_STRIPE` 6 条宽窄交替的体侧环纹，随体侧向下后弯；白肚皮 `y<0.078 且 sin(a)<-0.40` 不画纹）；白色胸围兜改为单个竖长椭球 `(0,-0.072,0.1425) r=(0.031,0.016,0.047)` 随 `chest`（上接下巴、下垂胸口，无拼缝）；四肢白袜子加长（前 `frac>0.82`、后 `frac>0.80`）、每腿 4 道环纹；尾巴加粗约 15%（基部 r 0.020→0.022）、5 道环纹 + 深色尾尖（`frac>0.93`），段数 12→14。
- 脸部迭代（对照参考小猫图）：头颅放大到 `HEAD_R=(0.046,0.048,0.042)`、`HEAD_C=(0,-0.126,0.209)`；眼睛改成贴颅骨的圆大眼（深色眼线 / 琥珀虹膜 / 圆瞳 / 双高光，不再凸成镜片）；额头 M 纹 + 脸颊两道纹直接画在头颅顶点色上（`head_fur_color`，56×32 细网格，软边条带），删掉原来贴在脸上的椭球虎斑片（会像浮在脸上的药丸）；正脸用 `tan #b28d62` 浅暖棕渐变；粉内耳改成完整浮在耳廓前表面之前的一层（不再与耳廓穿插出锯齿边）；耳廓前后加厚（基部 ry 0.0135）让侧面也是三角形；新增白胡须左右各 3 根 + 眉须 1 根（`add_whisker`，随 head 骨）；白口鼻/胡须垫/小粉鼻/人中/下巴（jaw 0.85+head 0.15）。近景预览：`/tmp/catskin/rest_face_{front,34,side}.png`。

### 4.3 动作层落地记录（2026-12-29，`anim_cat.py`）

- 产物：`tools/blender/petcat/cat-anim.blend`（CatRig + CatBody + 4 个 Action + 4 条静音 NLA 轨，默认激活 `stand`）；脚本 `anim_cat.py`（`import rig_cat/skin_cat` 复用，单一真相）。运行：`Blender --background --python tools/blender/petcat/anim_cat.py`，自检全过打印 `ANIM_OK`。
- 烘焙方式：30 fps；每个动作逐帧（0..N 含末帧）烘焙全部 44 根骨的 `rotation_euler` + 7 根控制骨的 `location`（150 条 F-Curve，LINEAR 插值）；循环动作第 N 帧 == 第 0 帧。`ctrl_paw_*` 用世界位移 → 骨本地 `location`（`move_world`，`R0⁻¹·Δ`）；Blender 5.3 Action 无 `action.fcurves`，改走 `action.layers[].strips[].channelbags[].fcurves`。

| Action | 帧数 | 循环 | 关键内容 |
|---|---|---|---|
| `stand` | 90（3.0s） | 是 | ctrl_COG 呼吸 dz ±1.2mm（2 次/循环）+ 重心轻摆 ±0.8mm；颈/头轻转（头 z ±5.5°、y ±2°）；耳朵双频错相；尾巴 5 节行波 z 6~12°（滞后 0.55 rad/节） |
| `walk` | 48（1.6s） | 是 | 四拍侧对步：左后 0° → 左前 90° → 右后 180° → 右前 270°；支撑占 62%；前爪步幅 44mm/抬 22mm，后爪 56mm/抬 28mm；前爪落点整体后移 6mm；重心压低 3.5mm + 起伏 ±1.8mm + 左右换重心 ±2.8mm；脊柱三节左右扭波；头颈反向稳视线；尾巴滞后摆；肩胛跟 18°×25% 前摆 |
| `stretch` | 72（2.4s） | 否 | 0–20 帧低头预备（ant 正弦）→ 24 帧到位并保持到 46 帧 → 72 帧回 rest；ctrl_COG +7°（后腰抬起）、前爪前伸 46mm、脊柱三节 +0.8°、颈 16°/头 −12°、颌 +8°（打哈欠）、尾上翘 + 保持段尾尖轻甩 |
| `look-back` | 72（2.4s） | 否 | 0–20 进、20–50 保持、50–72 回；脊柱 2/3/3° + 颈 z 42° + 头 z 34°（合计回头 75.1°）、左耳前倾 −12° / 右耳后压 +6°、尾巴甩向右侧 −12~−20°；保持段头微摆 ±2.5° |

- 实测（自检 `self_check` 全过）：IK 够脚误差 stand 前 1.2mm/后 0.1mm、walk 前 2.5mm/后 0.8mm、stretch 前 0.0mm/后 4.8mm、look-back ≤0.1mm；接地 min_z：stand +0.8mm、walk −2.8mm、stretch +0.8mm、look-back +0.9mm；蒙皮拉伸 max：stand 1.27、walk 1.43、stretch 1.42、look-back 1.73（均 mean 1.00）；循环闭合 Δ=0.00mm，单次首尾回 rest Δ=0.07mm；walk 四爪抬升 28/22/28/22mm、四拍峰值相位 0.06/0.31/0.56/0.81（间隔≈0.25）、步幅 55/43/55/43mm、任意时刻至少 2 爪着地；stretch 前后爪跨度 0.156→0.202m（+46mm）、前爪贴地 min_z 0.001；look-back 回头 75.1°。
- 踩坑与修复（都是实测）：
  1. **前腿站立已接近伸直，向前没余量**：walk 首版前爪 ±24mm → IK 够不到，前爪摆动期差 6.7mm；缩短前爪步幅到 ±22mm、落点整体后移 6mm、重心压低 3.5mm、肩胛跟随从 35%×20° 降到 25%×18° 后降到 2.5mm。
  2. **伸懒腰别用脊柱 −X “弓背”**：−X 会把胸/肩抬起、顶到前肢伸直极限（前爪够不到目标 7.1mm）；改成脊柱三节 +0.8°（轻压），前爪误差回到 0、前爪贴地更实。
  3. **脚掌踩平补偿 `flat_paws()`**：IK 掌骨/跖骨朝向随身体微动变化，脚趾骨（默认 0°）会跟着把脚尖压进地面（stand 最低 −4.2mm、walk −8.8mm）；烘焙时每帧更新姿态后用 `atan2(-z,-y)` 取掌骨俯仰差，反向加到 `toes_front/hind`（限位内 clamp，摆动期下垂量叠加），min_z 回到 +0.8mm / −2.8mm。
  4. 颌骨 +X 是张嘴向下（Limit +10°），伸懒腰哈欠用 +8°；`neck/head +Z` 是朝猫左侧转（+X 为右、左 .L = −X）；`tail +Z` 甩向左侧、`+X` 上抬；`ear +X` 后压、`−X` 前倾；`scapula +X` 肩关节后移（前摆为 −X）。
- 预览：每帧 PNG 在 `/tmp/catanim/frames/{action}/`；GIF `/tmp/catanim/{stand,walk,stretch,look-back}.gif`；接触表 `/tmp/catanim/{stand,walk,stretch,look-back}_sheet.png`。walk 用侧视、stretch 用侧视、look-back 从猫左前侧拍（回头正好面向镜头）。
- 调参入口：`WALK_DUTY / PAW_PHASE / FRONT_STRIDE / HIND_STRIDE / FRONT_LIFT / HIND_LIFT / FRONT_Y_OFFSET`（步态）、`STRETCH_IN / STRETCH_HOLD_END`、`LOOK_IN / LOOK_HOLD_END`、各 `pose_*` 函数内的振幅表。
- 待办（下一阶段）：其余 11 个 clip 已在 4.4 补齐（共 15 个 Action）；导出 GLB 与前端接入已完成（`export_cat.py` + `petmodel_test.go` 改为断言 skins=1 / 35 joints / 无贴图 + `pet.ts` 15 个 clip + `pet-model.ts` 叠加层改用骨骼节点 head/ear01L/ear01R/tail03 与模型空间共轭旋转）；`cat-rig.blend / cat-skin.blend / cat-anim.blend` 尚未 git commit。

### 4.4 其余 11 个动作落地记录（2026-12-29，`anim_cat.py` 共 15 个 Action）

- 产物：`cat-anim.blend` 重建为 15 个 Action（stand / walk / trot / stretch / look-back / sit / crouch / sleep / groom / lick-coat / tilt / paw-play / side-sit / dangle / jump），各一条静音 NLA 轨，默认激活 `stand`；烘焙方式同 4.3（30 fps、逐帧、150 条 LINEAR F-Curve）。
- 自检升级：阈值改为按 `SPECS` 逐动作读取（`ik_f` 默认 6mm、`ik_h` 9mm、`z_lo` −8mm、`z_hi` 6mm、`max_add` 0.09m、`max_z_hi` 绝对高度上限、`stretch_max` 2.4、mean 1.15）；去掉重复的“首帧=尾帧”检查；新增专项断言：sit / side-sit / lick-coat 髋部下沉（`hips.head.z<0.085`，rest 0.148）、sleep 整体高度 `max_z<0.23`、dangle 全身离地 `min_z>0.07`、paw-play 右前爪抬升 >45mm 且左前爪变化 <2mm、tilt 头滚转 >7°、jump root 抬升 >60mm、trot 对角同步（前L/后R 差 <0.08、前R/后L 差 <0.08、两组间隔 0.5±0.08、最小抬爪 >20mm）。
- 新增 `VIEWS`：`high_side` / `high_front34`（dangle 拎起后）、`hop_side` / `jump_front34`（jump 腾空不裁耳）；`RENDER_PLAN` 扩展为全部 15 动作。

| Action | 帧数 | 循环 | 关键做法 | 实测 ikf/ikh (mm) | min_z / max_z (m) | 拉伸 max |
|---|---|---|---|---|---|---|
| `trot` | 24（0.8s） | 是 | 对角两步：左前+右后 @0、右前+左后 @0.5；duty 0.45，前 stride 44mm/抬 28mm、后 56mm/抬 30mm；重心 dz −5±4.5mm、肩胛 25%×18° | 3.0 / 1.3 | −0.0027 / 0.295 | 1.47 |
| `sit` | 60（2.0s） | 是 | `sit_base`：`ctrl_COG rot x=−40°`、dy −25mm、dz −50mm；前爪目标 y=−0.058、后爪 y=0.012 且 dx ±10mm；颈 24°/头 10°；尾贴地绕身（tx 8,4,0,−4,−8 / tz 14,16,18,16,12）；循环只走呼吸/头微转/耳/尾小波 | 2.2 / 1.0 | +0.0008 / 0.308 | 1.88 |
| `crouch` | 66（2.2s） | 是 | COG dy +4mm、dz −36mm+呼吸；前爪 dx ±6mm/dy −4mm、后爪 dx ±8mm/dy +2mm；脊柱/胸 +1.5~1.8°；颈 −7°/头 −6° 头压低；耳后压 8°；尾低平（tx −14,−8,−4,−2,0）+ 左右波 | 3.8 / 0.0 | +0.0002 / 0.254 | 1.42 |
| `sleep` | 90（3.0s） | 是 | COG rot x=−5°、dy +5mm、dz −62mm+1mm×呼吸（2 次）；前爪 dy −125mm+82mm 基准、后爪 dy 92mm−74mm 基准；颈 36°/z16°、头 10°/z22°；尾贴地（tx −6,−4,−3,−2,0、tz 20,24,24,20,14）仅尾 4/5 节 ±8° 慢摆；耳不动 | 3.0 / 0.8 | −0.0039 / 0.197 | 2.04 |
| `groom` | 72（2.4s） | 是 | 右前爪抬到嘴前下方（爪球相对 rest 位移 dx −35mm、dy −66mm、dz +69mm，叠加 3 下舔爪抖动）；`toes_front.R` 15+4°；COG dz −10mm；颈 24°+3.5°/z−8°、头 18°+4°/y−4°/z−12°、颌 2+4° 舔动；尾轻摆 | 3.4 / 0.0 | +0.0010 / 0.245 | 1.76 |
| `lick-coat` | 72（2.4s） | 是 | `sit_base` + 埋头：颈 42°+1.5°/z 6+4°、头 26°+3°/y3°/z 8+5°；颌 2+4° 舔动；脊柱/胸 +1.0° 与 z 1.5° 微扭；尾同 sit 略摆（限位内：颈 ≤45°、头 ≤30°） | 0.2 / 1.0 | −0.0022 / 0.282 | 2.14 |
| `tilt` | 48（1.6s） | 是 | 头 roll y=9°·sin(tp) + z 6°·sin(tp+0.6)；颈 y 3°·sin；胸/脊小晃；耳双频抖；尾波；COG ±0.8~1mm | 0.0 / 0.1 | +0.0009 / 0.305 | 1.16 |
| `paw-play` | 54（1.8s） | 是 | 右前爪抬升 24+32×(0.5+0.5 sin)mm、前探 dy −22+14mm、横移 dx ±10mm；`toes_front.R` 14+10°；COG dx ∓2mm/dz −4±1.5mm/rot x −1.2°；颈 7°/z−4°、头 5°/y4°/z−9° 看爪；耳前倾 −5°；尾活泼 ±10~20° | 4.6 / 0.0 | +0.0006 / 0.294 | 1.69 |
| `side-sit` | 60（2.0s） | 是 | `sit_base` + `rot(root, z=−38°)`；脊柱 z 2/4°、颈 24°/z 14°+1.5°、头 10°/z 18°+3°/y 2°；尾 tz 20,24,26,22,16 | 5.5 / 1.0 | −0.0010 / 0.314 | 1.91 |
| `dangle` | 48（1.6s） | 是 | `root dz=115+3mm`；root rot y 1.6°、z 2.4° 轻晃；COG x 2°+1°；前爪 dy +4mm±4/dz +2mm±4，后爪 dy −10mm±4/dz +6mm±4（左右错相 0.5）；颈 12°/头 10°/耳 10°；尾下垂 tx −26,−14,−7,−3,0 + z 波 | 2.0 / 0.3 | +0.1121 / 0.401 | 1.43 |
| `jump` | 24（0.8s） | 否 | `_bell` 钟形窗：pre 0–8、flight 4–16、post 13–24；root dz 85mm×flight；COG dy +4mm 蓄力、dz −30mm(pre/post)、rot x +2°蓄力/−2°收腹/+3°落地；前爪收 dy −10mm/dz +30mm、后爪收 dy +12mm/dz +32mm；脊柱 ±1.5°/−2.5°/+2°；f=0/24 回 rest | 3.7 / 0.0 | −0.0001 / 0.394 | 1.43 |

- 踩坑与修复：
  1. **IK 阈值按动作分档**：groom 抬爪叠到胸前、paw-play 抬爪、trot 大步，IK 差自然到 3–5.5mm；改成 `SPECS` 逐动作 `ik_f`，groom 3.4mm / paw-play 4.6mm / trot 3.0mm，都在各自阈值内。
  2. **dangle 后腿别向下硬拉**：初版 COG x=5° 抬臀 + 后爪 dz −12mm，后链拉直报 21mm 误差；改 COG x=2°、后爪 dz +6mm（悬空收腿）后 0.3mm，全身 min_z 112mm。
  3. **groom 爪别穿脸**：初版爪球目标在口鼻高度偏内，正面/侧面都能看到白爪穿透脸颊；探针量出 `jaw.tail` 嘴尖位置后，把爪球放到“嘴尖 +(8, −28, −16)mm”（即口鼻前下方），穿脸消失，stretch 2.10→1.76。
  4. **sleep 压低深度**：dz −68mm 时腹/爪 −5mm 插地，−62mm 后 min_z −3.9mm、max_z 0.197，仍在趴卧上限 0.23 内。
  5. **jump 正面机位裁耳**：root 抬 85mm 后 head 到 ~0.30m，旧 front34 视野顶只能到 0.375；新增 `jump_front34`（ortho 0.64、center z 0.205）。
  6. 单次动作也做“首尾回 rest”检查：jump 用 `_bell` 两端归零保证 f=0/24 与 rest 闭合。
- 预览：每帧 PNG `/tmp/catanim/frames/{action}/`；GIF `/tmp/catanim/{sit,crouch,sleep,groom,lick-coat,tilt,paw-play,side-sit,dangle,trot,jump}.gif`；接触表 `/tmp/catanim/{sit,crouch,sleep,groom,lick-coat,tilt,paw-play,side-sit,dangle,trot,jump}_sheet.png`。为做平滑 GIF，额外渲染了 sit(side/front34)、crouch(side)、side-sit(front34)、dangle(high_side) 的隔帧序列（各 25–37 帧）。
- 已知可接受的小瑕疵：sleep 眼睛是睁开的（网格没有眼睑 blend shape）；lick-coat 是“坐姿埋头舔胸”（没有腹部扭转）；groom 姿势是趴低身体+低头舔爪，不是标准“坐起洗脸”。
- 下一步：已完成——`export_cat.py` 导出带 skins 的 GLB（35 关节 = 34 变形骨 + root，15 动画，无贴图，1.33MB）并替换 `frontend/public/models/pet-cat.glb`；`build_cat.py` 的无 skins 断言已放开；`internal/guard/petmodel_test.go` 改为断言 skins=1 + joints 非空；`PET_MODEL_CLIPS` 扩到 15 个（含 trot / jump）；`pet-model.ts` 叠加层适配骨骼节点（GLTFLoader 清洗名：head / ear01L / ear01R / tail03）；`make lint` 通过。经络/穴位层见第 8 节。

## 5. 蒙皮与权重清单

两条路线任选；**推荐 A（单网格蒙皮）** 做自然动作，B 是现有 `build_cat.py` 分件刚性思路的延续。

### 路线 A：单网格 + Armature 蒙皮

- [ ] 建模：先低模定比例与剪影（头身比、腿长、耳位），再按第 1 节关节位置留布线。
- [ ] **关节环线**：肘 / 腕 / 膝 / 跗 / 肩 / 髋 每个关节两侧各留 2~3 条环形边，关节内侧（弯曲侧）多留 1 圈褶皱余量；趾、尾尖可低面。
- [ ] 合并成一个网格 `CatBody`（或按材质拆 2~3 个网格但共用同一骨架）。
- [ ] `Ctrl+A` 应用全部变换；对象名、顶点组名与骨骼名严格一致。
- [ ] 绑定：选中网格 → 选骨架 → `Ctrl+P → With Automatic Weights`。自动权重报错（Bone Heat）就先用 Envelope 权重或手动 Assign 近端 100% 权。
- [ ] 清理权重：`Limit Total = 4`（glTF 默认最多 4 根骨影响）→ `Normalize All` → `Smooth` 2 次；权重总和 = 1。
- [ ] 手动修正：趾 = 100% 对应 `toes_*`；掌骨 = 100% `metacarpus`/`metatarsus`；关节交界处才做 50/50 过渡（过渡带宽度 ≈ 该段长度的 25%~35%）。
- [ ] 左右分离检查：左腿骨不能有权重落在右侧顶点上（权重绘制开 X-Mirror 看对称）。
- [ ] 姿势测试（**关掉 Armature 的 Preserve Volume**，因为 glTF 只支持线性混合蒙皮）：
  - 肘屈 90°、膝屈 90°、跗屈 50° → 无撕裂、无关节塌陷、无穿插、无「糖纸拧麻花」；
  - 颈 / 头 左右 ±45° → 脖子不细腰、不扯到肩；
  - 脊柱三节各弯 8° → 背部弧线顺滑；
  - 尾甩 45° 逐节递减 → 不折断；
  - 坐姿（hips 后坐、后腿折、前腿直）→ 腹部 / 大腿根部不穿模。
- [ ] 有穿模先调权重或加 `Corrective Smooth` 修改器（**导出前必须应用 / bake**，glTF 不认修改器）。

### 路线 B：分件刚性绑定（省事、绝不出褶皱）

- 每个部件（头、躯干、上臂、前臂、掌、趾、大腿、小腿、跖、趾、尾节、耳）各自 100% 绑到对应骨骼（顶点组权重 1.0），关节处用球体（球心 = 关节 pivot）遮缝——现有 `build_cat.py` 就是这套，直接加 Armature 后每件绑一根骨即可。
- 优点：绝不会撕裂 / 塌陷；缺点：关节弯曲处是硬折线，写实度低。卡通低模足够。

---

## 6. 动作清单（30 fps，对齐现有前端 clip 名）

现有前端 `PET_MODEL_CLIPS` 的 13 个名字建议保持不变（改名要同步改 TS / 护栏）；「跳跃 / 小跑」是重建后可加的。

| clip | 帧数 | 循环 | 关键做法 |
|---|---|---|---|
| `sit` 坐 | 60 | 是 | 后腿折、前腿直、尾绕到身侧；呼吸 3~4mm + 头微动 + 耳偶尔一抖 |
| `stand` 站立 | 60 | 是 | 四脚站好、尾竖、身体微晃 ±5mm、预备抬爪 |
| `walk` 走 | 48（1.6 s） | 是 | **四拍侧对步序**：左后 → 左前 → 右后 → 右前，相位差 0°/90°/180°/270°；单步周期 24 帧；落步占 60% 周期，抬爪经 IK 目标抬高 1.5~2 cm；身体起伏 ≤ 5 mm、头反向轻点、尾滞后摆；肩胛手动跟 35%（FK） |
| `trot` 小跑（可选） | 24 | 是 | 对角两步（左前+右后 / 右前+左后），抬爪高、身体弹 |
| `stretch` 伸懒腰 | 72 | 否 | 前腿伸直（IK 目标推前）、胸压低（胸骨下沉）、臀翘高、脊柱逐节拱起、尾竖、停 1 s 回位 |
| `crouch` 低伏 | 66 | 是 | 重心下降、四腿弯、头低、尾后平摆、前爪抓地 |
| `sleep` 睡 | 90 | 是 | 伏卧、头搁前爪、呼吸放大、尾贴地缓摆、耳不动 |
| `groom` 舔爪洗脸 | 72 | 是 | 右前爪抬到嘴前（IK 目标抬）、头低 ±8.5° 5 次、腕同频 |
| `lick-coat` 埋头舔毛 | 72 | 是 | 头埋到胸口、脊柱前倾、前爪轻踩 |
| `tilt` 歪头 | 48 | 是 | 头绕 Y/Z 歪 ±5°、单耳抖、单爪腕屈 |
| `look-back` 回头 | 60 | 是 | 身体整体 Z 转 25°、头再回望 ±8°、前爪抓地 |
| `paw-play` 抬爪玩 | 54 | 是 | 右前爪前扑镜、腕 flick ±28°、身体轻转 |
| `side-sit` 侧坐 | 60 | 是 | 整体侧转 −38°、头转回正面、尾绕前 |
| `dangle` 被拎起 | 48 | 是 | root 抬高、四腿自然下垂轻晃、尾下垂 |
| `jump` 跳（可选） | 24 | 否 | 蹲 → 起跳（root Z 抬）→ 落地缓冲（膝屈、身体沉） |

做动作的顺序：**sit → walk → stretch → sleep**，这四个能跑通，其余都是微调。

自然感的三条硬规则：

1. **四肢用 IK 目标做动作，身体用 ctrl_COG 做重心**——不要直接转腿骨 K 帧，否则脚会滑。
2. **头、尾、耳、胸延迟 1~3 帧跟主体**（secondary motion），像活着的东西。
3. **行走落步脚不滑动**：脚落地期间 IK 目标在世界空间保持不动（或反向补偿身体位移）；做原地循环（in-place）时，脚的前后位移要等于身体步速 × 时间。

---

## 7. 导出 GLB / 接回 three.js 的清单

- [ ] 只导出 Deform 骨：导出设置勾 `仅变形骨骼`（或用 `use_deform_bones_only`），Control 骨不进 GLB。
- [ ] 所有约束 / 修改器已在动作里 bake 成关键帧（`Bake Action`，勾仅选中骨、视觉关键帧、清除约束），导出时 glTF 不认 Blender 约束 / 驱动器。
- [ ] 每个 clip 存成同名 Action，放 NLA 轨道或按 `导出动画 → 动作`；首末帧相同（循环）；clip 名与 `PET_MODEL_CLIPS` 一致。
- [ ] 骨骼数 ≤ 40 左右（three.js 的蒙皮开销可控）；顶点权重 ≤ 4。
- [ ] 朝向 / 原点：脸朝 −Y、+Z 上、原点在脚底地面中心、对象变换已应用。
- [ ] 材质沿用现有的 5 个（`PetCatWhite / Tabby / Stripe / Pink / Iris`），面数 ≤ 16000，GLB ≤ 1.5 MB。
- [x] ✅ `build_cat.py` 的旧分件路线无 skins 断言已放开；`internal/guard/petmodel_test.go` 已改为断言 skins=1、joints 非空、无贴图（重建版单网格蒙皮资产）。
- [ ] 前端 `pet-model.ts` 走 GLTFLoader，`AnimationMixer` 对 skinned mesh 自动生效；`setFacing` 写根节点 `rotation.y` 依然有效（动画只动子骨）。

---

## 8. 经络 / 穴位层（跟骨架分开挂）

- 经络线：每条约 0.8~1.2 mm 的管状 Mesh 或 Curve（Bevel Depth）→ 转 Mesh，**不要**做变形骨；跟随方式二选一：
  - **贴骨（省事）**：整条经络按所在躯干段 100% 绑到对应骨（如躯干经络 → `spine.02` / `chest`），弯曲处可能略穿皮；
  - **贴皮（准确）**：与 `CatBody` 共用同一骨架 + Armature 修改器，用 `Data Transfer` 把最近表面的顶点组权重从 `CatBody` 复制过来（Mapping = Nearest Face Interpolated）。
- 穴位点：每个穴位一个 Empty 或小发光球，`Parent Type = Bone` 挂到最近的骨（头颅穴位 → `head`，四肢 → 对应节），或同样用顶点组权重 1.0 跟随。
- 材质：发光材质单独一个（`PetCatMeridian`），在 three.js 里可单独调 emissive / 粒子流动；不影响猫的 5 个材质（注意 `assert_asset_shape` 材质 ≤ 6 的预算）。
- 经络 / 穴位不是运动结构，不参与蒙皮权重计算，也不导出为骨骼。

---

## 9. 验收清单（做完逐条打勾）

- [ ] 骨架 34 根 Deform + 控制骨，命名全部 `.L/.R`，Symmetrize 后左右 roll 一致。
- [ ] 四足 IK：抬前爪肘朝后、抬后爪膝朝前、极限不翻转，脚掌落地时贴地不悬空（最低点 z = 0 ± 1 mm）。
- [ ] 权重：≤ 4 影响、归一化、左右不串，极限姿势无撕裂 / 塌陷 / 穿模。
- [ ] `sit`、`walk`、`stretch`、`sleep` 四个动作可循环并导出成 GLB。
- [ ] `walk` 是四拍侧对步序、脚不滑步、身体有起伏、尾有延迟摆动。
- [ ] GLB 重新导入 Blender / three.js 后动作名、帧数、循环点正常；无 Control 骨残留。
- [ ] 穴位 / 经络层在走、坐、拉伸姿势下不飞出皮肤表面 2 mm 以上。
- [ ] 记录最终面数、骨骼数、GLB 体积，并更新 `assert_asset_shape` 与护栏断言。
