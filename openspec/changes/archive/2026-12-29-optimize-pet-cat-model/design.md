# design — optimize-pet-cat-model：把这只 3D 猫的外观、关节与动作观感做到位

## Context

### 事实核验（本设计基于的这些数字都是实测的，不是估的）

**资产（改造前，`frontend/public/models/pet-cat.glb`，216,568 字节）**

| 项 | 实测值 |
|---|---|
| JSON chunk 键 | `accessors` `animations` `asset` `bufferViews` `buffers` `materials` `meshes` `nodes` `scene` `scenes` |
| `animations` | 10 条：`crouch` `groom` `look-back` `paw-play` `side-sit` `sit` `sleep` `stand` `stretch` `tilt` |
| `materials` | 3 个：`PetCatWhite` `PetCatTabby` `PetCatPink` |
| `meshes` / `nodes` | 20 / 21 |
| 节点名（全 21 个） | `PC_CatRoot` `PC_Body` `PC_Head` `PC_ChestBib` `PC_Muzzle` `PC_Nose` `PC_EarL` `PC_EarR` `PC_EarInnerL` `PC_EarInnerR` `PC_EyeL` `PC_EyeR` `PC_PupilL` `PC_PupilR` `PC_Tail1` `PC_Tail2` `PC_Tail3` `PC_FrontLegL` `PC_FrontLegR` `PC_HindLegL` `PC_HindLegR` |
| 顶点属性 | 只有 `POSITION` / `NORMAL`（**没有** `TEXCOORD_0`） |
| 三角面 | 4988 |
| 每 clip 通道数 | 24 = 12 个动画对象 ×（`translation` + `rotation`） |
| `skins` / `images` | 都没有 |

**生产脚本（`tools/blender/petcat/build_cat.py`，826 行，幂等）**

- 分件：Body / ChestBib / Head / EarL,R / EarInnerL,R / EyeL,R / PupilL,R / Muzzle / Nose /
  Tail1–3 / FrontLegL,R / HindLegL,R。逐帧打关键帧的是 `ANIMATED_PARTS` 这 **12 个对象**
  （其余是它们的子级，局部变换恒定）。
- **四肢的真实结构（闸门追加需求就落在这一条上）**：每条腿是**一个刚体椭球 + 烘在同一 mesh 里的白爪**，
  只有肩（前腿）/ 髋（后腿）**一个旋转自由度**；没有肘 / 膝 / 腕 / 跗，爪子不能屈伸。
  所以「关节、手脚也不灵动」是**结构决定的必然**，不是幅度不够。
- 造型只用两种图元：`ellipsoid`（`create_uvsphere`）与 `cone`（`create_cone`，`cap_ends=True`）。
- 关键帧：`keys = range(0, frames+1, 5)`，`phase = f / frames`，`_micro()` 返回增量，
  旋转/位移都是 `sin(TAU*phase)` 或它的 2 倍频 / 带相位偏移的变体 → **首末必然同值**。
  但 `_micro()` 对四条腿**没有任何分支**（落进末尾 `return (0,0,0),(0,0,0)`）→ 四肢在 10 个 clip 里全是死的。
- `keyframe_insert` 的插值类型**脚本没有显式设置**，取决于 `preferences.edit.keyframe_new_interpolation_type`
  （出厂默认 BEZIER）；这一点本设计要把它变成被断言的事实，而不是假设（见 D4）。
- 导出参数：`export_vertex_color="NONE"`、`export_texcoords=False`、`export_skins=False`、
  `export_animation_mode="ACTIONS"`、`export_optimize_animation_size=True`。
- 顺序：**先渲缩略图 → 再导 GLB → 最后断言**。断言失败时磁盘上已经躺着一份半成品（见 D7）。

**护栏（`internal/guard/petmodel_test.go`）**

- 只解 GLB JSON chunk 的**三个键**（`animations` / `skins` / `images`），文件里逐字写着
  「多解一个键就多一处将来会被导出选项改动打翻的脆弱点」。
- 四条用例：clip 清单双向一致、映射闭合、资产存在 + ≤1.5MB + 无 skin 无贴图、
  Go 常量路径 ↔ 磁盘文件。**本变更后这四条必须继续通过且文件零 diff。**

**渲染层（`frontend/src/lib/pet-model.ts`，330 行）**

- 只吃三样东西：`gltf.scene`、`gltf.animations`（按 `clip.name` 建 `AnimationAction`）、
  以及 `dispose()` 时遍历 `Mesh` 的 `geometry` / `material`。**不按节点名查找任何东西**
  —— 节点名换掉一整套也不影响渲染。
- 机位 `VIEW_DIR = (0, 0.14, 1)`（正对、约 8° 俯视）；`fitCamera` 用 `Box3` 自动 fit，`FIT_MARGIN=1.08`。
- 画布 192×208 CSS px（`FRAME_W/FRAME_H`），`shadowMap.enabled = false`，无贴图假设。
- 依赖 `three@0.188.0`；`GLTFLoader.js:3580` 处 `useVertexColors = geometry.attributes.color !== undefined`，
  `:3639` 处克隆材质并 `cachedMaterial.vertexColors = true` —— **顶点色由 GLTFLoader 自动处理，渲染层不必改**。

**前端行为层（`frontend/src/views/Pet.vue` 2842 行、`frontend/src/lib/pet.ts` 449 行）**

- 待机「轮换」现状：`syncModelClip()`（anim 的唯一写入口 `setAnim` 内调用）→ `resolveClip(anim, modelClips)` →
  `ensureClipSwap()` 排 `PET_MODEL_IDLE_SWAP_MS = 12000` 的定时器 → `rotateIdleClip()` 从
  `PET_MODEL_IDLE_CLIPS`（6 个：`groom` `sleep` `stand` `look-back` `crouch` `side-sit`）里
  `Math.random()` 挑一个 ≠ 当前的播。**等间隔、等时长、纯随机** —— 这就是"机械轮换"。
- `PET_ANIM_CLIP` 9 个状态映射；`Running` / `RunningRight` / `RunningLeft` 目前都回落 `sit`，
  且**三个都不可达**（`Pet.vue` 从没写过它们）；可达状态只有 `Idle` / `Waving` / `Waiting` / `Jumping`。
- 拖拽两条通道：原生 `--wails-draggable: drag`（`PET_JS_DRAG_FALLBACK` 为假时）与 JS 兜底
  （`onPetPointerDown` + `onWindowPointerMove` + `Window.Position()` / `Window.SetPosition()` 的 rAF 节流版）。
  **原生拖拽没有可靠的 mouseup**（文件里已有注释：「mouseup 侥幸送达」），所以"拖动何时结束"不能只靠事件。
- 悬停信号已有：`@mouseenter="onPetEnter"` / `@mouseleave="onPetLeave"`（当前只服务于贴边展开）。
- 暂停信号已有：`paused` + `pauseReason` ∈ `idle` / `lock` / `meeting` / `fullscreen` / `focus` / `calendar`
  （来自 `GetPauseState()` 轮询）—— 「暂停时切 sleep」就用它，不新增信号。
- 前端**没有单测框架**（`package.json` 只有 vite / vue-tsc / eslint）。现有护栏脚本是 node 脚本
  （`frontend/scripts/check-entry-tla.mjs`）。本机 Node **v22.23.4**，已实测**可以直接 `import` 一个 `.ts` 文件**
  （node 默认类型剥离），所以纯函数单测可以不加任何依赖地写成 node 脚本。

**窗口级能力（Go 侧与 wails v3，实测）**

- `Window.Position()` / `Window.SetPosition(x, y)` 前端已可用（拖拽兜底路径正在用）。
- `Screens.GetAll()` / `Screens.GetCurrent()` 前端可用，返回 `Screen.WorkArea`（已排除菜单栏 / Dock），
  与 Go 侧 `petDockTarget` 用的是同一个东西（`a.app.Screen.GetAll()` 的 `wa`）。
- 贴边阈值 `petDockThresholdPx = 24`、露边宽度 `petDockPeekPx = 20`（前端镜像 `PET_DOCK_PEEK_PX = 20`，
  **两者之间没有护栏**，只有一句注释约束）。贴边监视器每 500ms 采样，判据是「连续两次采样位置相同」→
  调 `tryDockPet`；**这意味着任何程序化移动窗口的行为都可能被它当成一次拖动**（D14 会用到这个事实）。
- **wails v3（`v3.0.0-beta.23`）的 `pkg/application` 里没有公开的全局光标位置 API**
  （只有 linux 的环境探测私有函数与 Win 的 `ShowAtCursor`）。要拿窗外光标只能自己写平台代码（macOS NSEvent + CGO）。

**真机反馈（第一轮 4 条 + 闸门追加 1 条）**

1. 通体纯棕、没有狸花虎斑纹，看不出是狸花；
2. 眼睛是「白眼球 + 棕色瞳孔」，正面像戴了一副白圈眼镜，眼神呆；
3. 白胸是一块椭圆贴片、白爪是圆球、头身比例像玩偶；
4. 微动幅度过小（`_micro` 里 head≈0.9° / ear≈3° / tail≈7° / breath≈2.2mm），几乎看不出在动；
5. **「关节，手脚也不灵动」**（用户原话，闸门追加）—— 结构性指出：四肢只有肩/髋一个自由度。
   本轮把四肢拆成「上段 → 下段 → 爪」三节，给肘 / 膝 / 腕 / 跗四个关节自由度，并让爪独立成件。
6. **「还有做做前端行为层（眼神跟随光标、行为调度、悬停反应）与窗口级行为」**（用户原话，第三次追加）
   —— 用户把最初的三档**全要了**：资产（模型）+ 前端行为层 + 窗口级行为。所以本变更的范围从
   「3D 猫模型优化」扩成 **「3D 猫灵动化：模型优化 + 交互行为 + 窗口行为」**（变更名不改，改名的成本
   大于收益：目录、状态文件、护栏引用都已建立）。

### 用户口径（已定，不得改）

- 方向 = **「3D 猫灵动化」**：模型优化（外观 + 关节）＋ 前端行为层（眼神跟随 / 行为调度 / 悬停）
  ＋ 窗口级行为（偶尔走动 / 拖拽体态）。
- 肢体分节（第二次追加）：前腿 肩→肘→腕/爪、后腿 髋→膝→跗/爪，每段独立分件、父级链式、pivot 在关节处，
  关节处用球关节重叠遮缝。
- **新增 2 个 clip**（这次口径反转）：`walk`、`dangle`。**原有 10 个 clip 名一个不改**，
  时长 1.5–3s、30fps、首末帧相同继续成立。
- 材质数上限 **≤6** 不变；GLB ≤1.5MB 不变；无 `images` / 无 `skins` 不变。
- 三角面上限按需放宽（原 12000 → 16000，见 D8）。
- 档位：**升 L**（D11、proposal、tasks 三处一致）。

## Goals / Non-Goals

**Goals**

1. 一眼能认出是「狸花加白」：额头 M 纹、脸颊条纹、腿环纹、尾环纹（无贴图、无 UV）。
2. 眼睛有虹膜 / 竖瞳 / 高光，去掉「白圈」观感。
3. 形体比例靠近参考图：头更大更圆、腮明显、白胸成片（不是椭圆贴片）、爪是扁椭圆（不是圆球）。
4. **四肢分节可屈伸**：前后腿各 3 段 + 关节球遮缝 + 爪独立成件、能在腕 / 跗处屈伸。
5. 每个 clip 在 192×208 上肉眼可辨在动，**且每个 clip 都有一处肢体 / 爪的主动作**；仍是首尾帧相同的循环。
6. 这些要求**由脚本自检断言机器守住**（含「会红」证明），产物一次重跑同步刷新。
7. **眼神跟随光标**（窗内）：头（带耳）跟着鼠标看，夹在 ±22°/±15°、阻尼平滑；悬停有肉眼可见的竖耳 / 抬头歪头 / 尾尖摆动反应且不打断当前 clip。
8. **待机行为调度**：以 `sit` 为基准 + 加权不重复 + 各自随机时长，替换「每 12 秒随机挑一个」；
   暂停时选 `sleep`；非 idle 立即切、回 idle 先回 `sit`；**不新增 `PetAnim` 状态**。
9. **窗口级行为**：偶尔在屏幕内走一小段（新 clip `walk`）+ 拖拽时被拎起（新 clip `dangle`），
   且不破坏贴边 dock、气泡扩窗、拖拽命中与既有节流。

**Non-Goals（明确不做）**

| 不做 | 理由 |
|---|---|
| 改原有 10 个 clip 的名字 / 改编舞时长与帧率 | 护栏与前端 `PET_MODEL_CLIPS` 一一对上；改了要两处一起改。**只新增 `walk` / `dangle` 两个** |
| 骨骼蒙皮（Armature + 权重） | 前序 D5 已否决；分节分件 + 关节球已能给出多自由度，且护栏硬断言不许有 `skins` |
| **脚趾独立关节 / 爪垫** | 趾头做成**静态几何凸起**（不单独打关键帧）；爪垫只在爪底可见，而机位俯角只有 8°，做了永远看不见 —— 「量力而行」的落点，见 D9 |
| 贴图 / UV / Draco / KTX2 | 会引入 `images` → 护栏立刻红；且体积与解码双涨 |
| **窗外全局光标跟随** | wails v3 无公开光标 API（实测），只能自写 macOS NSEvent + CGO 轮询；宠物窗口本来就小，"看窗外"感知极弱，收益不抵新增平台代码的风险（详见 D12） |
| **贴边探头（可选的那条）** | 要跟 dock 的 CSS 平移联动（`PET_DOCK_PEEK_PX` 已冻结），风险大于收益；列为开放问题 Q8 |
| 新增 `PetAnim` 状态 / 改状态徽记语义 | 新行为走「clip 覆盖层」，不动状态机 → 映射闭合护栏零 diff（D13） |
| 新增 Go 绑定方法 / 新增 Go 逻辑 | 走动与拖拽都在前端用已可用的 `Window.SetPosition` + `Screens` 完成（D14）；Go 侧只多一个护栏测试文件 |
| 改窗口几何 / 气泡链 / 设置轮询 / 拖拽判定逻辑本身 | 只在其上叠加行为；`pet_window.go` / `pet_bubble*.go` / `pet_dock.go` 一字不改 |
| 写实复刻参考图 | 程序化低面数建模的表达力边界；定位仍是「按参考图做的风格化 3D 猫」 |

## Decisions

### D1 虎斑纹：选「几何薄片 + 环带 + 1 个新材质」（方案 b）

| 方案 | 三角增量 | 192×208 上的清晰度 | 依赖 / 风险 | 结论 |
|---|---|---|---|---|
| (a) 顶点色 `COLOR_0` | 0（但要加密网格才清晰，实测需 +3000~5000 面） | **差**：条纹边界由顶点密度决定，M 纹只有 3–4px 宽，12 环的球上会糊成渐晕 | 要改导出参数；`COLOR_0` 是**乘**在 `baseColorFactor` 上的，等于把 3 个材质从「直接给颜色」改成「给颜色乘数」，白 / 粉材质语义被牵连；FLOAT_COLOR(线性) 与 BYTE_COLOR(sRGB) 极易搞错 | 否 |
| (b) 几何薄片 / 环带 + 新材质 `PetCatStripe` | **+约 900** | **锐利**：任何分辨率下边界都是硬边 | 有 z-fighting / 薄片悬空风险 → 靠「内插 1.0mm + 长轴 ≤0.45R + 环带半径 +0.6mm」压住 | **选它** |
| (c) 程序化贴图 | 0 | 最好 | 引入 `images` → `TestPetModelAssetFiles` 立刻红（要连护栏一起改）；GLB 体积与解码时间双涨 | 否 |

**为什么 (b) 赢**：真正的判据不是"哪种更高级"，而是**这只猫最终只有 192×208 像素可见**。
在这个尺寸下纹样必须是硬边色块而不是渐变；而硬边靠顶点密度堆出来要 +3000~5000 面，
反而比 (b) 的 +900 面更贵，还多两处易错点（导出参数、色彩空间）。

**实现规格（给写代码的人）**

1. `build_part_mesh` 增两个能力：
   - `kind="box"`：`bmesh.ops.create_cube(size=1.0)` + `Diagonal(size)` 缩放（12 个三角，用作脸部条纹）；
   - `cone` 支持 `"caps": False`（`cap_ends=False`）→ 一圈开口环带（12 seg = 24 三角），用作腿环 / 尾环；
   - 每个图元支持 `"smooth": False`：条纹薄片与环带设 `use_smooth=False`（硬边更利落），其余保持 `True`。
2. 环带尺寸必须**贴住被包的面**，写一个帮助函数按截面插值，别手抄半径：
   - 锥（尾）：`r(y) = r1 + (r2-r1) * (y / depth)`，环带半径 = `r(y) + 0.0006`，宽度 10–14mm；
   - 椭球（腿段）：`r(h) = rx * sqrt(1 - (h/rz)^2)`，环带半径 = `r(h) + 0.0006`，宽度 10–12mm。
3. 薄片（脸部条纹）放置规则：中心沿法线**内移 1.0mm**、径向厚度 2.0–2.6mm（外凸 ≤1.4mm），
   长轴长度 ≤ `0.45 × 所在球半径`。*为什么*：球半径 0.05 上放 0.022 长的薄片，弦高 = l²/(8R) ≈ 1.2mm，
   正好被外凸量吃掉，两端不悬空。
4. **条纹不新建对象**：薄片 / 环带作为 primitive 并入所在分件的 mesh（脸纹 → `Head`、腿环 → 对应的腿段、
   尾环 → 对应尾节），靠 `material_index = PetCatStripe` 区分材质。*为什么*：新增对象会让节点数、
   子级挂接、`ANIMATED_PARTS` 的维护一起变复杂；纹样本来就是"贴在本体上的颜色"，不是独立部件。
5. 纹样清单（数量写死，便于核对）：

   | 位置 | 数量 | 形态 | 尺寸 |
   |---|---|---|---|
   | 额头 M 纹 | 3 片（中间 1 片、两侧各 1 片稍向外斜） | box 薄片 | 长 0.018–0.022 / 宽 0.004–0.005 |
   | 脸颊条纹 | 左右各 2 片，沿腮后掠（放在腮的**前外侧四分之一**，方位角约 30–55°，否则正视图里被侧边投影压成一条线） | box 薄片 | 长 0.014–0.018 / 宽 0.004 |
   | 腿环纹 | 4 条腿各 2 道：前腿「上臂 1 道 + 前臂 1 道」、后腿「大腿 1 道 + 小腿 1 道」（按 D9 分节后分配） | 开口环带 | 宽 0.010–0.012 |
   | 尾环纹 | 沿尾 4 道（Tail1 一道、Tail2 一道、Tail3 两道） | 开口环带 | 宽 0.010–0.014 |

6. **背面条纹不做**：渲染机位是正对（`VIEW_DIR=(0,0.14,1)`），背脊纹在运行期永不可见，
   做了等于白花面数。这条写下来是为了防止后来的人"补全"它。

### D2 眼睛：四层分件 + 2 个新材质，删掉白眼球

现状：`PC_EyeL/R`（白球 0.0135/0.012/0.0145）+ `PC_PupilL/R`（棕椭球 0.0095/0.008/0.010）。
白球比棕瞳大一圈 → 正面看就是一副白圈眼镜。

**改成每眼 4 层**（都是 `Head` 的子级，局部变换恒定 → **不增加任何关键帧**）：

| 层 | 节点名 | 材质 | 相对眼心偏移 | radii | 作用 |
|---|---|---|---|---|---|
| 眼缘 | `PC_EyeRimL/R` | `PetCatStripe`（深棕） | 0 | 0.0150 / 0.0050 / 0.0160 | 一圈深色描边，替掉白圈 |
| 虹膜 | `PC_IrisL/R` | `PetCatIris`（琥珀，roughness 0.45） | y −0.0020 | 0.0128 / 0.0050 / 0.0136 | 琥珀虹膜环 |
| 竖瞳 | `PC_PupilSlitL/R` | `PetCatStripe` | y −0.0035 | 0.0030 / 0.0032 / 0.0108 | **竖椭圆**（x:z ≈ 1:3.6）—— 猫的标志 |
| 高光 | `PC_EyeShineL/R` | `PetCatWhite` | x −0.0040, y −0.0045, z +0.0050 | 0.0028 | 白色高光点（左上） |

- **材质数 3 → 5**：新增 `PetCatStripe`（`#3b2f24`，roughness 0.86）与 `PetCatIris`（`#c48a2e`，roughness 0.45），
  上限 6（留 1 个余量）。*为什么不给瞳孔单开一个纯黑材质*：瞳孔直径 ~3mm，深棕 `#3b2f24` 在 1–2px 上
  与纯黑无法区分，省下的这个额度比 1 个色阶值钱。
- **高光不新开材质**：复用 `PetCatWhite`（roughness 0.90）。它要的是"看得见一个白点"，
  不是"能反射一盏灯"。
- **必须删掉 `PC_EyeL/R` 的白球**（不是缩小）：只要还留着白色椭球，"白圈"就还在。
- 位置数值是起点，眼心 y 要落在头椭球表面上（新头半径更大，`y ≈ −0.048 ~ −0.050`），
  最终以渲染正视图为准：**眼占头宽的比例 0.26–0.34**（猫的眼占比比人高得多，太小就回到"玩偶"）。

### D3 形体比例目标区间（数值范围，不是绝对值）

| 部位 | 现状 | 目标区间 | 说明 |
|---|---|---|---|
| 头椭球 radii | (0.058, 0.052, 0.050) | (0.062–0.066, 0.056–0.060, 0.053–0.057) | 更大更圆；`rz / ry ∈ [0.85, 1.00]`（现状 0.96 已在区间内，重点是整体放大） |
| 腮（左 / 右） | ±0.030, −0.018, −0.020，radii (0.030, 0.026, 0.024) | 外沿超出头球外沿 **8–14mm**；横椭球 `rx ≥ ry × 1.15` | 「腮明显」的判据是可测的外沿超出量 |
| 躯干（下腹 / 上胸） | (0.060, 0.055, 0.068) + (0.050, 0.044, 0.046) | 下腹 `rx 0.062–0.068`、上胸 `rx 0.046–0.050`；下 / 上宽比 **1.25–1.45** | 梨形更明显 |
| 白围兜 `ChestBib` | 1 个椭球 (0.040, 0.030, 0.044) | **2 个椭球**叠成上宽下窄（上 0.042–0.048、下 0.026–0.032）；围兜宽 / 躯干宽 **0.55–0.70** | 上端塞进下巴、下端插入腹部 → 边界消失 |
| 白爪 | 球 (0.019, 0.024, 0.016)，烘在腿件里 | 扁椭圆 (0.019–0.024, 0.026–0.030, 0.012–0.014) + 2 个趾凸（各 (0.008, 0.010, 0.008)）；`ry / rx ≥ 1.25`；**独立成 `PC_*Paw*` 分件**（D9） | 爪上沿插进腿段 4–6mm，避免"球串" |
| 头宽 / 躯干最大宽 | ≈0.80 | **0.72–0.86** | 现状在区间内；加腮后不要越过 0.86（否则成"大头公仔"） |
| 头（含耳）高 / 总高 | — | **0.36–0.44** | "头更大"的量化判据 |
| 尾 | radii 0.017 → 0.0105、3 节 | **不动**（只加环纹）；**不加第 4 段** | 3 段已能做出 10 个 clip 的尾姿态与 4 道环纹；再加段要多 1 个节点 + 每 clip 多 2 条通道，收益不抵成本 |
| 耳 | 锥 0.026 / 0.005 / 0.042，flat 0.45 | **不动**（可选 +10% 高度） | 同上 |

**不变量（每条都要在 `[bbox]` 输出里看到）**

- `sit` 姿态包围盒总高 **0.24–0.26 m**；
- 所有顶点最低点 `z ∈ [−0.001, +0.001]`（不许有部件沉到地面以下）；
- 四爪着地平面中心 `|x| ≤ 0.005`、`|y| ≤ 0.035`（世界原点在着地中心；**修订 2026-12-29**：原文写 `|y| ≤ 0.005`，但改造前的旧资产实测就是 y=−0.0295——坐姿着地斑块（躯干底+四爪）天然在世界原点前方 20–30mm，前爪 pivot y=−0.050 是既有几何；新资产实测 y=−0.0208。故取 |y| ≤ 35mm 作兜底，|x| 仍守 5mm 左右对称）；
- 鼻尖 `y < 0`（头朝 −Y；`export_yup=True` 后即 glTF 的 +Z，渲染层相机在 +Z 看到正脸）。

数值超出区间就是没做到，不要"差不多就行"——这几个数脚本已经在打印（`[bbox]` 三行），
加断言即可（见 D6）。

### D4 动作灵性：抬幅度、加主动作（含肢体）、把"在动"变成断言

**现状为什么"看不出在动"**（复核 `_micro` 的实际放大系数）：

| 部件 | 现状基础值 | 经过 `_micro` 里的放大 | 实际跨度（相对起始样本） |
|---|---|---|---|
| Head 绕 X | `head=0.9` | `head * sin(TAU·p + 0.9)` | ≈ **0.49°** |
| Head 绕 Y | 同上 | `0.6·head·sin(2·TAU·p)` | ≈ **0.54°** |
| Body 沿 Z | `breath=2.2mm` | `breath * sin(TAU·p)` | **2.2mm** |
| EarL 绕 X | `ear=3` | `ear·sin(2·TAU·p)` | **3.0°** |
| Tail2 绕 Z | `tail=7` | `tail·sin(TAU·p)` | 7.0° |
| Tail3 绕 Z | 同上 | `1.5·tail·sin(TAU·p − 0.9)` | **18.7°**（够大，但只有尾巴在动） |
| **四肢** | — | `_micro` 对腿**没有任何分支** | **0°** —— 四肢在全部 10 个 clip 里都是死的 |

最后一行是闸门追加需求的根因：四肢不仅结构上只有一个自由度（D9），连微动都没有。

**目标值（`MICRO` 新值区间）**

| 键 | 现状范围 | 新目标范围 |
|---|---|---|
| `breath` | 2.0–3.0 mm | **3.2–4.5 mm** |
| `tail` | 4–10 ° | **9–12 °** |
| `ear` | 1.6–4 ° | **6–8 °** |
| `head` | 0.8–1.6 ° | **2.5–3.5 °** |

**每个 clip 的两类主动作**（新增 `ACTIVE` 表：`{clip: [(part, axis, 幅度, 次数, 相位), ...]}`，
仍是 `sin(TAU*phase*cycles + φ)` 形式 → 首末必然同值）：

| clip | 躯干 / 头 / 耳 / 尾 主动作 | **肢体 / 爪 主动作（本轮新增）** | 幅度 | 次数/clip |
|---|---|---|---|---|
| `sit` | Head 绕 Z（看向用户） | 前爪轻换脚：`PC_FrontPawL/R` 腕屈 ±12°，左右错相 180°（一只抬起、另一只抓地） | ±6° / ±12° | 1 |
| `groom` | Head 点头 | 右前爪抬到脸（肩 −55°、肘 −95°、腕 −30°）＋**腕部舔爪节律** `PC_FrontPawR` ±14° | ±4° / ±14° | 2 |
| `tilt` | Head 绕 Y（歪头加深）＋ EarR 抖 | 左前爪腕屈 ±10°（歪头时一只爪微抬） | ±4° / ±6° / ±10° | 1 |
| `sleep` | Head 绕 X（随呼吸起伏） | 四爪收拢：肘 / 膝 −55°、腕 / 跗 +25°，爪尖内扣；呼吸带动 `PC_*Paw*` ±4° | ±6° / ±4° | 1 |
| `stand` | Body 前后微晃 | **踏步预备**：右前爪抬起（肩 −25°、肘 −45°）1 次/clip；`PC_HindPawL/R` 跗 ±10° 错相 | ±5mm / ±10° | 1 |
| `look-back` | Head 绕 Z（回望） | 前爪抓地：`PC_FrontPawL/R` 腕 ±10°，2 次/clip | ±8° / ±10° | 1 |
| `paw-play` | — | 右前爪前扑（肩 −50°、肘 −70°）＋**wrist flick** `PC_FrontPawR` ±28° | ±28° | 2 |
| `stretch` | Tail1 翘尾＋Body 前后 | 前爪前伸贴地（肩 −35°、肘 −10°、腕 +30° 撑开趾）＋ `PC_HindPawL/R` 跗 −20° | ±12° / ±6mm / ±30° | 1 |
| `crouch` | Body 下沉蓄力 | 前爪抓地（肩 −10°、肘 −35°、腕 +20°）＋后腿蓄力（髋 +10°、膝 −25°）2 次/clip 微颤 | ±6mm / ±25° | 2 |
| `side-sit` | Head 绕 Z | `PC_FrontPawL/R` 腕屈 ±10°，`PC_HindPaw*` 跗 −15° 交替 | ±6° / ±15° | 1 |

- `sleep` 也给了 `±6°` 的头起伏：**不做逐 clip 豁免**（豁免是"永远为真"的起点）。猫睡着时头随呼吸
  起伏本来就存在，幅度 6° 仍是很静的画面。
- 尾摆从 4–10 提到 9–12：`Tail3` 会拿到 `1.5×tail` ⇒ 三节累计偏航峰值约 **26°–34°**（现状约 20°），
  **必须在预览图上核对尾巴不穿身、不插地**（`crouch` / `sleep` 的缠尾姿态最容易出问题）。
- `_micro()` 必须新增腿段分支：否则四肢仍是 0°（现状就是这样），这是本轮最容易漏掉的一处。
- 上表是**原有 10 个 clip** 的主动作。第 3 次追加引入的 `walk` / `dangle` 各有自己的 `ACTIVE` 条目，
  见 D16（两张表合并覆盖全部 12 个 clip）。

**为什么不做「把插值改成 BEZIER / 加 easing 曲线」**

1. `keyframe_insert` 的插值类型取决于用户偏好（默认 BEZIER）；但**导出到 glTF 之后 sampler 只有 LINEAR**
   （glTF 2.0 的 interpolation 枚举就 `LINEAR` / `STEP` / `CUBICSPLINE`，Blender 导出器默认 LINEAR），
   所以 Blender 侧的曲线类型对成片的影响只体现在"导出器如何采样"。
2. 导出的采样密度足够：`export_force_sampling` 默认开（逐帧采样），一个 2s 的 clip 有 60 个样本/周期；
   即便退化成只导 `KEY_STEP=5` 的关键帧（6 样本/秒、每周期 12 个样本），**正弦的线性重建误差上限只有
   幅度的 3.4%**（`(2π/12)²/8`）——12° 的幅度误差 0.4°，看不见。
3. 而且**正弦本身自带缓入缓出**（极值处导数为 0）：不是"从直线运动里硬起停"，天然没有生硬感。
4. 真正会生硬只有一种情况：曲线被设成 `CONSTANT`（阶梯跳变）。所以**不做"改插值"的动作，
   只做"断言插值不是 CONSTANT + 打印实际类型"**（D6）。

**采样栅格提醒**：`KEY_STEP=5` 会让 2 倍频的峰值踩不到最优点（例：`sleep` 的 `frames=90`，
2 倍频峰值在 f=22.5，采样到的是 f=20/25 → 只剩 98.5%）。这就是为什么**断言阈值一律取目标区间下限的
~80%**，给采样栅格留余量。

### D5 渲染层的契约不变，唯一新增是一层「叠加姿态」（第三次追加后改写）

> 前两轮这里写的是「渲染层零改动」——**那一版结论已作废**：眼神跟随与悬停反应必须要在
> 渲染层里改姿态（`Pet.vue` 拿不到 three 的节点矩阵）。改写后的界线是：**契约不动，只加一层叠加**。

**契约（一条都不许变，改动要被 diff 说清楚）**

1. 三类失败（`webgl` / `fetch` / `parse`）的抛出与日志文案、`PetModelError` 的形状；
2. 节流：`PET_MODEL_FPS`(60) / `PET_MODEL_IDLE_FPS`(30) / `PET_MODEL_MAX_DT_MS`(100) / 隐藏不渲染；
3. `CROSS_FADE_S = 0.18` 的交叉淡入、`setClip` 的 `reset().fadeIn().play()` 顺序；
4. `dispose()` 的资源释放清单（几何 / 材质 / `forceContextLoss`）；
5. 动态 `import()` 不许顶层 await（`check-entry-tla` 会拦）；
6. `fitCamera` 的 `Box3` 自动 fit 与 `VIEW_DIR`；
7. `Pet.vue` 里 `PET_MODEL_FPS` 等取值不改（`pet.ts` 只允许**追加**新常量）。

**新增的（唯一一处）**：`PetModelHandle` 增加 `setGaze(nx, ny)` 与 `setHover(on)`，
渲染层按节点名取 `PC_Head` / `PC_EarL` / `PC_EarR`，在 `frame()` 里 **`mixer.update(dt)` 之后**
把偏转叠加上去（D12 给了公式与阻尼）。**节点名从此被渲染层有限使用** ——
所以取不到时必须静默降级（跳过叠加，不抛错、不写 warn），并且不影响 clip 播放。

**为什么叠加要写在 `mixer.update()` 之后**：`AnimationMixer` 每帧会把动画通道的
**绝对**四元数写回 `node.quaternion`；我们在它之后乘一个附加旋转，下一帧它又写回基值 →
永远只叠加一次、不会累积漂移。反过来（先叠后 update）会被覆盖掉，等于没写。

**其余论证（仍然成立）**

- 模型侧新增分件继续带 `PC_` 前缀（不撞用户工程里的对象名，技能「操作 5.1」）；
- 自动 fit 吃掉比例变化（头变大、腿分节后包围盒变了只是自动跟着变）；
- 无贴图假设继续成立（仍是 Base Color + Roughness 两个输入 → `MeshStandardMaterial`）；
- （备选，本次不用）顶点色路线 `GLTFLoader.js:3580` 已核：`attributes.color` 存在即 `vertexColors = true`。

**失败面与错误码口径**：本变更**没有 HTTP 接口、没有业务错误码**。失败只有两类：
① 构建期——生产脚本断言不成立 → 非零退出、产物不被覆盖（D7）；
② 运行期——沿用 `add-pet-pose-animation` D9 既有的三类 `PetModelError`（`webgl` / `fetch` / `parse`），
本次不改、不新增用户可见提示。

### D6 自检断言：把"看得出在动"与"关节真的存在"变成会红的机器检查

| 断言 | 现状 | 本次 |
|---|---|---|
| animation 名逐字相等 | 有（写死 `len(names) == 10`） | 保留比对，但**把写死的 10 改成 `len(CLIP_NAMES)`**（本次 12）——写死数字在新增 clip 时会是假红 |
| 无 `skins` / 无 `images` | 有 | 保留 |
| GLB ≤ 1.5MB | 有 | 保留 |
| 三角面 | **只打印**「budget 8000」 | 改为 **≤16000 并断言**（理由见 D8） |
| 材质数 | 只打印 | 新增 **断言 ≤6**，打印清单 |
| 无 `TEXCOORD_0` | 无 | 新增：遍历所有 primitive 的 attributes，出现 `TEXCOORD_0` 即失败 |
| **关节件存在** | 无 | 新增：`nodes[].name` 必须含 **12 个分节节点** `PC_FrontUpperL/R` `PC_FrontForeL/R` `PC_FrontPawL/R` `PC_HindThighL/R` `PC_HindShinL/R` `PC_HindPawL/R`；缺任一即失败 |
| **每 clip 通道数** | 无（实测 24 = 12 对象 × 2） | 新增：每 clip `channels` 数 == `2 × len(ANIMATED_PARTS)`（本轮 40）——盯的是「某个对象的 ActionSlot 没绑上 → 整条 strip 被导出器忽略」（技能 6.4 的坑） |
| 循环首末相等 | 无 | 新增：逐 clip 逐通道比对（旋转按 `min(|q0−qn|, |q0+qn|)`），旋转差 ≤1e-3、位移差 ≤1e-4 m |
| 非静帧 | 无 | 新增：每 clip 至少一个通道的跨度 > 0（常值曲线即失败） |
| 插值类型不是 CONSTANT | 无 | 新增：读实际曲线，出现 `CONSTANT` 即失败；把实际类型打印进 `[report]` |
| **动作幅度下限（躯干侧）** | 无 | `assert_motion_amplitude(glb_path)`，见下表 |
| **动作幅度下限（肢体侧）** | 无 | 同一函数：每 clip 至少一个肢体节点旋转跨度 ≥10°，且至少一个**爪**节点（`PC_FrontPaw*` / `PC_HindPaw*`）≥6° |
| 尺度 / 原点 / 朝向（`[bbox]` 三行） | 只打印 | 新增断言：总高 0.24–0.26、最低点 `z ∈ [−1mm,+1mm]`、着地中心 `|x| ≤ 5mm`、`|y| ≤ 35mm`（见上方修订）、鼻尖 `y < 0` |

**`assert_motion_amplitude` 的契约**（阈值取目标下限的 ~80%）：

| 断言 | 阈值 | 改造前 `sit` | 会红？ |
|---|---|---|---|
| 12 个分节节点存在于 `nodes` | 全部存在 | 不存在（只有 `PC_FrontLegL` 等 4 个） | ✅ |
| Head 旋转跨度（相对起始样本的最大角距） | **≥ 5°** | ≈0.49° | ✅ |
| Body 位移跨度 | **≥ 2.6mm** | 2.2mm | ✅ |
| EarL 或 EarR 旋转跨度 | **≥ 5°** | 3.0° | ✅ |
| Tail2 或 Tail3 旋转跨度 | **≥ 15°** | 18.7° | ➖ 已满足（防回归） |
| 每 clip 至少一个肢体节点旋转跨度 | **≥ 10°** | 节点不存在 | ✅ |
| 每 clip 至少一个爪节点旋转跨度 | **≥ 6°** | 节点不存在 | ✅ |
| 每 clip 通道数 | **== 40** | 24 | ✅ |

- **必须解码 BIN chunk**：读 `accessors` → `bufferViews` → BIN 全字节偏移，取 `sampler.output` 的
  VEC3（translation）/ VEC4（rotation）数组。约 40 行 Python，就在脚本里。
- **必须有「会红」证明**：拿改造前的 GLB（`git show HEAD:frontend/public/models/pet-cat.glb > /tmp/pet-cat-old.glb`）
  跑同一个断言函数，上表里 6 条标 ✅ 的必须不成立。不验证这一条，断言就可能是"永远为真"的空话。

**为什么幅度断言放脚本里，不进 Go 护栏**

- `petmodel_test.go` 逐字写着「只解这三个键：多解一个键就多一处脆弱点」。幅度断言必须解码 accessor，
  会把护栏变成半个 glTF 解析器；而且每次调网格密度、加关节、改导出参数都会惊动它。
- 分工清楚：**护栏守跨模块契约**（clip 名一致、无 skin、无贴图、体积、Go 路径 ↔ 磁盘），
  **脚本守资产生产质量**（面数、材质数、循环、幅度、尺度、关节是否在、通道数是否齐）。
  脚本是这只猫的唯一生产者，把质量断言放在生产侧 = 造不出不合格的资产。
- ⇒ `internal/guard/petmodel_test.go` **零 diff**（验收项写在 spec 与 tasks 里）。

### D7 产物原子替换：断言失败不留半成品

现状是「先渲缩略图 → 再导 GLB → 最后断言」，断言失败时磁盘上已经是一份半成品，而它是被 git 跟踪的资产。
改成：

1. 缩略图渲到 `frontend/public/models/pet-cat.tmp.png`；
2. GLB 导到 `frontend/public/models/pet-cat.tmp.glb`（**保留 `.glb` 扩展名**——不要写 `pet-cat.glb.tmp`，
   按扩展名判格式的旧版导出器会报错）；
3. 全部断言在临时文件上跑完；
4. 通过 → `os.replace(tmp, final)` 两个都替换；不通过 → 删临时文件、抛断言错误、非零退出。

代价：多 5 行代码 + 两个临时文件名（提交前 `git status` 要确认没有残留 `.tmp.*`）。

### D8 预算与体积

| 项 | 现状 | 预计 | 上限 |
|---|---|---|---|
| 三角面 | 4988 | **9500–12000**（纹样 +900 ／ 眼睛净 +250 ／ 头 +200 ／ 围兜 +200 ／ **四肢分节 +2848**） | **16000** |
| 材质 | 3 | **5** | 6 |
| 节点 | 21 | **33**（−4 眼旧节点 +8 眼层 −4 单刚体腿件 +12 分节腿件） | — |
| 动画对象 | 12 | **20**（`ANIMATED_PARTS`） | — |
| 每 clip 通道 | 24 | **40** | — |
| GLB | 216 KB | **700 KB–1.0 MB**（第三次追加多了 `walk` + `dangle` 两个 clip，动画数据约 +16%） | 1536 KB |

**四肢分节的三角账**（单腿）：旧 = 腿椭球 224 + 爪椭球 224 = 448；
新 = 3 个关节球（10×6，各 120）+ 3 段椭球（14×8，各 224）+ 2 个趾凸（8×4，各 64）= 1160。
单腿 +712，四条腿 **+2848**。

**为什么把上限从 12000 提到 16000**：四肢分节是不可绕过的几何增量（+2848，已按最省的球段数 10×6、
椭球 14×8 算过；再省就要砍关节球 → 转动露缝，与本轮目的相反）。12000 的旧上限只剩不到 300 面余量，
任何一次看图迭代都会顶穿它。给到 16000 = 现估上限 12000 × 1.3，留一次迭代余量。
**体积不受影响**：16000 三角的几何约 200–270KB，通道数 40×10 的动画约 250–350KB，合计仍只有 1.5MB
上限的一半。*上限放宽不等于鼓励堆面*：超了先降 `seg/rings`（关节球 10×6 → 8×5，椭球 14×8 → 12×6），
不要为了细节去动 1.5MB 的线。

### D9 四肢分节：12 个分节件 + 关节球遮缝（闸门追加需求）

**分节与命名**（沿用 `PC_` + 分件键；**键就是节点名后半段**，也进 `BASE_POSE` / `POSES` / `ANIMATED_PARTS`）：

| 腿 | 段序 | 分件键 → 节点名 | 父级 | pivot（sit 基准，世界） | 该段几何（局部） |
|---|---|---|---|---|---|
| 前 | ① 肩→肘 | `FrontUpperL/R` → `PC_FrontUpperL/R` | `PC_CatRoot` | (±0.028, −0.050, 0.080) | 肩球 r 0.0150 @ (0,0,0)；上臂椭球 (0,0,−0.014) radii (0.0150,0.0150,0.020) |
| 前 | ② 肘→腕 | `FrontForeL/R` → `PC_FrontForeL/R` | 上段 | 局部 (0,0,−0.026)（世界 z ≈ 0.054） | 肘球 r 0.0128 @ (0,0,0)；前臂椭球 (0,0,−0.012) radii (0.0128,0.0128,0.018) |
| 前 | ③ 腕→爪 | `FrontPawL/R` → `PC_FrontPawL/R` | 中段 | 局部 (0,0,−0.024)（世界 z ≈ 0.030） | 腕球 r 0.0108；爪椭球 (0,−0.007,−0.014) radii (0.019,0.026,0.014)；2 趾凸（`PetCatWhite`） |
| 后 | ① 髋→膝 | `HindThighL/R` → `PC_HindThighL/R` | `PC_CatRoot` | (±0.062, 0.020, 0.024)，rot (−88,0,0) | 髋球 r 0.0160 @ (0,0,0)；大腿椭球 (0,0,−0.014) radii (0.0160,0.0160,0.022) |
| 后 | ② 膝→跗 | `HindShinL/R` → `PC_HindShinL/R` | 上段 | 局部 (0,0,−0.028) | 膝球 r 0.0130；小腿椭球 (0,0,−0.012) radii (0.0130,0.0130,0.020) |
| 后 | ③ 跗→爪 | `HindPawL/R` → `PC_HindPawL/R` | 中段 | 局部 (0,0,−0.024) | 跗球 r 0.0108；爪椭球 (0,−0.008,−0.012) radii (0.020,0.027,0.014)；2 趾凸（`PetCatWhite`） |

- **被删掉的是旧 4 个单刚体件**：`PC_FrontLegL/R`、`PC_HindLegL/R`（白爪不再烘在腿里）。节点数 21 → 33。
- 前腿 肩→爪底总长 **0.080 ± 0.005**（与旧件一致 → `sit` 的高度 / 着地不变量不用改），
  后腿 髋→爪底 **0.078–0.082**；爪底面 `|z| ≤ 1mm`。**最终以 `[bbox]` 三条断言 + 预览图为准。**
- **关节球必须并入子段 mesh**（球心 = 该段 pivot）：球随子段一起转，而球心在 pivot 上 → 球心不动 →
  转动时缝永远被球盖住；**不新建对象**（不加节点、不加通道）。这是分件代替蒙皮的关键手法
  （技能操作 6.1「接缝靠重叠几何遮住」的关节专用版）。
- **遮缝判据**：关节球半径 ≥ 相邻两段截面半径 + 0.6mm；父段长度覆盖到子段 pivot 之后 4–6mm。
- **趾头是静态几何凸起**（不单独打关键帧）；**爪垫不做**——机位俯角只有 8°，爪底永远看不见。
  「趾抓地」用腕 / 跗屈伸表达。
- **尾仍 3 段、耳仍 2 只**，不进本轮改造。

### D10 关节活动范围与穿模防护

| 关节 | 节点 | 轴 | 范围（相对 `sit` 基准） | 服务的动作 |
|---|---|---|---|---|
| 肩 | `PC_FrontUpperL/R` | X（pitch） | **−55° ~ +40°** | 抬爪到脸、前扑、前伸 |
| 肩 | 同上 | Z（yaw） | ±20° | 向内外摆、抓地 |
| 肘 | `PC_FrontForeL/R` | X（flex） | **0 ~ −110°** | 前臂前收（猫肘向后折） |
| 腕 | `PC_FrontPawL/R` | X | **−45° ~ +35°** | 爪下垂 / 上翘撑地 / flick |
| 髋 | `PC_HindThighL/R` | X（pitch） | **−35° ~ +55°** | 蹲、坐、蓄力（叠加在 sit 的 −88° 上） |
| 髋 | 同上 | Z（yaw） | ±20° | 侧坐、侧转 |
| 膝 | `PC_HindShinL/R` | X（flex） | **−5° ~ −95°** | 蹲坐、收腿 |
| 跗 | `PC_HindPawL/R` | X | **−40° ~ +30°** | 猫的跗关节反向弯、蹬地 |

**穿模防护（三条，每条都要能被看见）**

1. **不露缝**：关节球遮缝判据（D9）——转到范围端点时，3/4 视角预览图不得看见缝隙。
2. **不插地**：任何 clip 的 `最低点 z ≥ −1mm`（`[bbox]` 断言覆盖 `sit`；其余 9 个 clip 由预览脚本
   逐 clip 打印最低点）。
3. **不穿躯干**：`crouch` / `sleep` 收腿时髋 + 膝**必须同时弯**（只弯一个会把爪甩进躯干）；
   尾与腿的交叉在 `sleep` 最容易发生 —— 10 个 clip 全渲预览核对。

越界处置：**先调姿态数值** → 再收缩该 clip 的关节幅度 → 最后才动 D9 的段长（段长一改，整条链的
基准姿态都要跟着改，成本最高）。

### D11 档位：S → M → L

三次范围变化，档位跟着走：**S（模型外观）→ M（+ 四肢分节）→ L（+ 前端行为层 + 窗口级行为）**。

**为什么是 L（这次不是"超限才升"，是"跨三端"）**

- 本轮跨了三条边界：Blender 资产脚本、three 渲染层（`pet-model.ts`）、Vue 状态机与调度（`Pet.vue` / `pet.ts`）、
  窗口级行为（`Window.SetPosition` / `Screens.WorkArea`）、以及 Go 侧一条新护栏；
  单批任务的"主文件"再也无法只有一处；
- 需要新增两类此前不存在的验证手段：**前端纯函数单测**（node 脚本 + Node 22 的类型剥离，见 D13）
  与**真机验收清单**（眼神跟随流畅度、走动不出屏不抖、拖拽切换、CPU 不飙升）；
- 反过来说：不升档就得把「渲染层 + 调度 + 窗口」压成一条任务，验官根本无从判断哪一段不过。

**体量与上限（L 档：场景 >40 / 任务 >24 需说明理由）**

| 项 | 当前 | L 档上限 | 是否超限 |
|---|---|---|---|
| 需求 | 9 条 | — | — |
| 场景 | 39 个 | ~40 | 未超（贴线，所以**没有再加"贴边探头"那条可选场景**） |
| 任务 | 23 条 | ~24 | 未超（7 个组，每组 ≤8 条） |

**既不删需求，也不靠拆细任务充数**：23 条每条都是「一个能独立验证的交付单元」，且每批主文件写死。

### D12 眼神跟随与悬停：渲染层的「叠加姿态层」（第三次追加）

**放在哪一层**：`frontend/src/lib/pet-model.ts` 的 `frame()` 里，`mixer.update(dt)` **之后**、`renderer.render` 之前。

```
k = 1 - exp(-dt / GAZE_TAU_S)              // τ = 0.10s，帧率无关的指数阻尼
cur += (target - cur) * k                  // 目标：yaw = ±22° × nx、pitch = ∓15° × ny
node.quaternion.multiply(qDelta)           // qDelta = Euler(pitch, yaw, 0, 'YXZ')
```

- **幅度为什么上调（真机 7.2 ② 反馈）**：默认缩放 0.5× 时画布只有 96×104，原先 ±12° 转头只挪 ~5px、
  耳朵 +5° 只有 ~1px，且鼠标停住 400ms 眼神就回正——肉眼几乎看不出"猫跟我互动"。
  上调到 yaw ±22° / pitch ±15° / 耳 +14°，并加悬停抬头 8° + 歪头 ±5° 慢摆 + 尾尖 ±12° 慢摆
  （周期 1.8s），鼠标停在猫身上时保持看向光标，不再 400ms 回正。`check-pet-motion.mjs`
  新增可见性下限断言（yaw ≥18° / pitch ≥12° / 耳 ≥10° / 抬头 ≥6°），防止再退化成"无症状的没反应"。
- **输入**：`window` 级 `mousemove`（`Pet.vue` 里已有 `onWindowPointerMove`，新逻辑单独挂一个 listener，
  不动它），把 `clientX/clientY` 对画布矩形中心归一成 `nx, ny ∈ [−1, 1]` 再 clamp；
  `mouseleave` / 窗口失焦 → 目标回 (0, 0)（400ms 定时器只在 `mouseleave` 漏送且已不悬停时兜底）。
  **只写目标值**，矩阵/四元数只在渲染帧里算一次（mousemove 在 Retina 上一秒几百条，不能每条都去动 scene）。
- **节点**：`PC_Head`（yaw 绕 Y、pitch 绕 X、悬停 roll 绕 Z）；`PC_EarL` / `PC_EarR` 取 `0.35 × yaw`
  作为跟随带动（转头时耳朵略跟）；`PC_Tail3` 悬停时绕 glTF Y 轴左右轻摆。取不到节点就跳过该节点，
  不抛错、不写日志。
- **悬停**：`setHover(true/false)` → 耳朵 `+PET_HOVER_EAR_DEG(14°)` 竖起、头抬 `8°` + 轻微歪头慢摆、
  尾尖 `±12°` 慢摆（阻尼 τ = 0.18s），移出归零。**不切 clip、不改 `anim`** ——
  切 clip 会把 `waiting` 正在播的 `tilt` 打断（spec 明确不许）。
- **窗外邻近感知（真机 7.2 ② 二次反馈后追加）**：用户反馈「鼠标从猫旁边经过，猫没有互动」——
  只靠窗内 mousemove 时，默认 0.5× 的 120×190 窗口之外完全收不到信号。
  改法：`tools/mousepos/main.swift`（25Hz 读 `CGEvent(source: nil)?.location`，无 cgo、无需辅助功能权限，
  已实测）编译为 `.app/Contents/MacOS/pet-mousepos`，由 `pet_cursor.go` 读 stdout、
  按与宠物窗口底部画布中心的距离算 `nx/ny/near`（半径 `180 + 120×scale` px，0.5×→240px），
  20Hz 推 `pet:cursor` 给前端。坐标空间与 Wails `Window.Position()` 同为 Quartz 全局坐标
  （主屏左上角原点、y 向下，多屏无需换算）。进入窗口时 DOM mousemove 接管（更精确），
  出窗口但仍在邻近半径内时由 `pet:cursor` 接管，两路在边界平滑衔接。
  辅助程序缺失时静默降级为「仅窗内跟随」，不影响其他功能；`wiring_test.go` 的
  `TestPetCursorProximityIsWired` 把四段接线（编译 / 启动顺序 / 事件名 / 前端订阅）编译成会红的检查。
- **为什么不做「切 tilt clip 当悬停反应」**：会与状态驱动打架（同 `PET_MODEL_IDLE_CLIPS` 排除 tilt 的理由）。
- **摸头叠加层（D17）**：同一叠加层增加 `setPetted`（低头 / 蹭 / 贴耳 / 眯眼 / 尾慢摆），与悬停共用 τ 阻尼框架；
  两层不各算各的——悬停项乘 `hoverEff = hoverCur × (1 − pettedCur)`，摸头盖过悬停。

### D13 待机行为调度：sit 基准 + 加权不重复 + 各自时长（第三次追加）

**结构**（替换现在的等间隔随机轮换）：

```
sit（基准段，PET_MODEL_BASE_HOLD_MS 区间内随机）
  → pickIdleClip()：从池里加权挑一个 ≠ 当前、且（!canWalk 时）不含 walk
  → 播它，停留 idleHoldMs()（该 clip 自己的区间内随机）
  → 回 sit（重新计时）→ …
```

- **为什么 `sit` 不进池**：护栏第 3 条断言「`PET_MODEL_IDLE_CLIPS` 不含被**可达**状态占用的 clip」，
  而可达状态 `idle` 的映射目标正是 `sit`。所以 `sit` 作为**基准/回位**存在，不进池 ——
  护栏零 diff，且天然满足「相邻两个待机 clip 不同」（中间永远夹一个 `sit`）。
- **权重与时长表**（`frontend/src/lib/pet.ts`，单一真相）：

  | clip | weight | 停留区间 |
  |---|---|---|
  | `groom` | 3 | 4.0–6.0 s |
  | `look-back` | 3 | 4.0–6.0 s |
  | `crouch` | 2 | 5.0–7.0 s |
  | `stand` | 2 | 3.0–5.0 s |
  | `sleep` | 1 | 12.0–20.0 s（低频但久留） |
  | `walk` | 1 | 由距离 / 速度决定（D14），不走则从候选里剔除 |
  | （`sit` 基准） | — | 6.0–11.0 s（`PET_MODEL_BASE_HOLD_MS`） |

  权重合计 12，归一化在纯函数里做（不预除，避免改表时忘归一）。
- **`PET_MODEL_IDLE_SWAP_MS = 12000` 的处置**：**保留**，语义改为「调度表里没有的 clip 的默认停留时长」。
  不删是因为它承载着「待机段不该短于一个呼吸周期」这条知识，且删了会与既有注释/引用对不上。
- **暂停时选 sleep**：`paused`（`pauseReason` ∈ `idle`/`lock`/`meeting`/`fullscreen`/`focus`/`calendar`，
  全部是既有信号）→ 待机段固定选 `sleep` 并用上限时长。**不新增信号、不新增状态**。
- **纯函数**（新文件 `frontend/src/lib/pet-motion.ts`，不 import three / wails / vue）：

  | 函数 | 职责 |
  |---|---|
  | `pickIdleClip({pool, schedule, current, canWalk, rng})` | 加权、不重复、权重 0 永不选中；无候选时返回 `current` |
  | `idleHoldMs(clip, rng)` | 该 clip 区间内随机，向下取整毫秒 |
  | `clampWindowToWorkArea(pos, size, workArea, margin)` | 把窗口矩形夹进 WorkArea 并保边距 |
  | `advanceWalkStep(pos, dir, speedPxPerS, dtMs, remainingPx, workArea, margin)` | 走一步；到边/走满返回 `done` |

  单测脚本 `frontend/scripts/check-pet-motion.mjs`：**node 直接 `import` 那个 `.ts`**
  （本机 Node v22.23.4 已实测可行，类型剥离默认开，**不加任何依赖**），断言：
  权重归一（1000 次采样命中率与权重同序）、相邻不重复、权重 0 永不选中、`idleHoldMs` 落在区间内、
  夹取越界输入被拉回且保边距、走到边界 `done=true` 且不再越界。挂进 `npm run build` 尾部
  （与 `check-entry-tla.mjs` 并列）并加进 `make lint`。
- **为什么不新增 `PetAnim` 状态**：加了就要改 `PET_ANIM_CLIP`、改可达状态集合、改护栏与徽记语义；
  而「走动 / 被拎起 / 悬停」都不是"状态语义"（徽记要表达的是等待/庆祝/失败）。⇒ 走 **clip 覆盖层**
  （`overrideClip`），优先级 `覆盖 > resolveClip(anim) > 待机调度`。

### D14 自主小跑：前端驱动 + 附近左右折返 + WorkArea 夹取 + 48px 边距（D17 口径改写）

> 本节按 D17 用户口径整体改写：旧版是「偶尔走一段（24px/s、60–160px、到边停）」+
> 「光标靠近时追光标（110px/s）」，两者都被真机口径否掉——**追光标整段删除**，
> 走动换成**当前位置附近左右折返的小跑**，且**不再要求窗口聚焦**（工作时也要自己玩）。

- **前置条件（全满足才跑）**：`anim === idle`、未在拖拽（`!petPressed`）、未贴边收起（dock 的 `side` 为空）、
  气泡未扩窗、未暂停、窗口 `visibilityState === 'visible'`。
  **不再含 `focused`**：用户工作时焦点在别的应用里，旧版把它写进前置等于「一认真干活它就不动了」。
  任一失效 → 立刻停步、切回 `sit`、重起待机计时。调度器侧也把 `walk` 从候选里剔除（`canWalk=false`）。
- **只水平跑**：垂直方向不动 —— 上下边的贴边阈值与菜单栏/Dock 关系更敏感，收益却相同。
- **折返跑法**：一次小跑 = `PET_RUN_LEGS = 4` 段（偶数）：第一段方向随机，每段距离在
  `PET_RUN_LEG_MIN_PX = 70`–`PET_RUN_LEG_MAX_PX = 180` 里独立随机；一段结束时（跑满距离 **或** 撞到边距带）
  掉头跑下一段；4 段跑完（左→右→左→右）位置回到出发点附近，停步回 `sit`、重起待机计时。
  这正对用户原话「在当前位置左右各跑几十到一百多像素就折返」。
- **速度与倍率**：`PET_RUN_SPEED_PX_S = 90`（旧版 24px/s 被嫌「只是挪一下」；0.5× 下约 1 秒跑 1.5 个猫身）；
  `walk` clip 以 `PET_RUN_CLIP_TIME_SCALE = 2` 播（clip 按 24px/s 的步子设计，1× 播会明显滑步；
  2× 在「跟得上」与「看得清腿」之间折中，不追求逐帧锁步——Q11）。
  倍率经 `PetModelHandle.setClip(name, timeScale)` 传入，只对 `walk` 生效，其余 clip 恒 1×。
- **位移实现**：在既有 rAF（一次性 `requestAnimationFrame`，不新开 `setInterval`）里按速度 × dt 累加，
  `Window.Position()` 取基准、`Window.SetPosition(x, y)` 写回，用独立变量（不共用 `jsDragWantX/Y`）。
- **兜底计时器用上限不是随机值**：`walk` 的调度区间（3100–8500ms）是反推的上限
  （4 段 × 180px ÷ 90px/s + 0.5s 余量），`playIdleSegment` 对 `walk` 取 `maxMs` 当兜底计时器
  （`walkCeilingMs()`）——沿用随机区间会在段长抽满时被随机的 3s 计时器半路掐断（跑两步就被拽回 sit）。
- **调度权重 `walk` 1 → 4**（PRD「工作的时候猫在桌面自己玩」）：合计 15，约 1/4 的待机段是小跑，
  折合每 40–60 秒跑一次；其余待机 clip 的权重与区间不变。
- **夹取**：`Screens.GetAll()` 取窗口左上角所在屏（与 Go `petDockTarget` 同一判据：左上角落在哪个 `WorkArea`），
  用 `clampWindowToWorkArea(..., margin = PET_WALK_EDGE_MARGIN_PX = 48)` 夹住。
- **⚠️ 48 必须大于 Go 的 `petDockThresholdPx = 24`**：贴边监视器每 500ms 采样、判据是「连续两次采样位置相同」
  → 小跑一停，它就会判一次"停稳"，接着 `petDockTarget` 判断是否贴边。若停在离边 8px 的地方，宠物会被**立刻收起**
  ——而这不是用户拖的。所以边距取 2× 阈值 = 48px，并由护栏 `internal/guard/petwalk_test.go` 钉住大小关系。
- **和贴边监视器共处**：小跑期间位置每帧都在变 → "连续两次相同"不成立 → 不会被误判；
  停下后判一次 → 距边 ≥48 > 24 → 走 `clearPetDock()`（未贴边时本就是空操作）。
- **为什么前端驱动而不是 Go 侧定时器**：两套时间线必然"滑步"；前端已有 rAF 与 `Window.SetPosition` 的节流先例；
  Go 侧不用加绑定（**铁律：绑定方法只写在 `app.go`**）。
- **追光标删除（D17）**：`PET_APPROACH_SPEED_PX_S` / `PET_APPROACH_STOP_NX` / `PET_APPROACH_MAX_DISTANCE_PX`、
  `startApproach` / `canApproachNow` / `approachNx` / `approaching` 整段移除；`pet:cursor` 只保留视线与悬停姿态，
  不驱动任何位移。`check-pet-motion.mjs` 断言两者都已不存在（防止半迁移或悄悄复活）。

### D15 拖拽体态 `dangle`（第三次追加）

- **起点**：`onPetPointerDown`（两种拖拽通道都会走到它：原生 `--wails-draggable` 与 `PET_JS_DRAG_FALLBACK`）。
- **终点**（原生拖拽拿不到可靠的 mouseup，文件注释已写明「mouseup 侥幸送达」，所以不能只靠事件）：
  1. `pointerup` / `mouseup` 到了 → 立刻结束；
  2. 按下后每 200ms 轮询 `Window.Position()`：见过"位置变化"之后，连续两次相同 → 判定拖动结束；
  3. **只点不拖**：320ms 内既没位移也没 mouseup → 视为点击，立刻结束（否则会挂着一个"被拎起来"的猫）；
  4. 8s 硬上限兜底（防轮询拿不到位置）。
- **恢复**：清除 `overrideClip` 后按优先级回到 `resolveClip(anim)`（`idle` → `sit`），并重起待机计时。
- **让位**：`dangle` 期间待机调度停表、`walk` 从候选中剔除（`canWalk=false`）。

### D16 两个新 clip：`walk` 与 `dangle`（资产侧）

| clip | 帧数 / 时长 | 姿态要点（`POSES` + `ACTIVE`） |
|---|---|---|
| `walk` | 48 帧 / 1.6s | 4 拍对角步（左前+右后 → 右前+左后 交替，每拍 12 帧）：肩 ±22°、肘 −10~−35°、腕 ∓10°、髋 ±16°、膝 −8~−25°、跗 ∓12°；Body 上下 ±3mm（2 倍频）；头随步点头 ±2°；尾摆 ±10° |
| `dangle` | 48 帧 / 1.6s | 被拎起：四肢下垂（肩 +18°、肘 −8°、髋 +10°、膝 −8°、腕 / 跗 −12°）+ 身体左右轻晃 ±4°（1 次/clip）+ 尾下垂摆动 ±8° + 耳朵微抖 |

- 两者都**必须满足既有的幅度断言**（每 clip 至少一个肢体节点 ≥10°、至少一个爪节点 ≥6°）——
  `dangle` 的腕要留 ±8° 的摆动，否则「爪 ≥6°」那条会红（这是个真实的踩点）。
- 时长 48 帧 = 1.6s，在 45–90 帧的既有约束内；首末同值由 `phase = f / frames` 保证。
- **`build_cat.py` 里 `assert len(names) == 10` 必须改成 `len(CLIP_NAMES)`**：写死数字会在这次变成假红。
- GLB 体积：多两个 clip 的动画采样（20 对象 × 2 通道 × 48 帧 × 2），预估 700 KB–1.0 MB，仍低于 1.5MB。

### D17 真机口径定稿：删追光标、自主左右小跑、点一下 = 摸头（第四次口径修正）

**用户原话**：「上一版修改的宠物还未完成，我希望的是猫咪左右跑，我在工作的时候猫咪会直接在桌面自己玩；
我理他的时候会摸摸他头」。闸门三问的答复：摸头触发 = **点一下猫 = 摸一次头**；跑法 = **当前位置附近小范围来回跑**；
追光标 = **删掉**。

1. **删追光标的全部代码**（见 D14 末条）：`pet:cursor` 退回到「只服务眼神 + 悬停」的原始职责。
2. **小跑**：D14 改写——4 段偶数折返、90px/s、段长 70–180px、`walk` 2×、`walk` 权重 4、去 `focused` 门槛。
3. **点一下 = 摸头**（本节重点）：
   - 入口仍是 `onWindowPointerUp` 判出的零位移点击 → `onPetClick()`；
   - model 形态下不再 `setAnim(PetAnim.Waving)`（那是 `paw-play` 抬爪，不是摸头），改调 `triggerPetted()`；
     非 model 形态保持挥手不变（`PetAnim.Waving` 仍可达，`petmodel_test.go` 可达集合不变、文件零 diff）；
   - 渲染层新增 `setPetted(on)`：与悬停共用一个叠加层与同一套指数阻尼（τ = `PET_PETTED_TAU_MS` 140ms），
     `pettedCur` 由 Pet.vue 按 `PET_PETTED_MS`（1600ms）定时收尾（连点重置计时；`disposeModel` 清计时器）；
   - 动作：头绕本地 X **正**转 `PET_PETTED_HEAD_PITCH_DEG` 10°（低头）+ roll 慢摆 `PET_PETTED_HEAD_ROLL_DEG` 7°
     （脑袋往手心里蹭，周期 `PET_PETTED_SWAY_PERIOD_MS` 1100ms）；耳绕本地 X 反号 12°（贴平，与悬停竖耳反号）；
     尾尖沿 Y 慢摆 ±14°（与悬停共用 `PC_Tail3`、各用各的周期）；眼睛四层
     （`PC_EyeRim*` / `PC_Iris*` / `PC_PupilSlit*` / `PC_EyeShine*`）纵轴缩放 `1 − 0.65 × pettedCur`（眯眼）。
   - **符号已按 GLB 几何核过**：`PC_Head` 局部无旋转（父级 `PC_CatRoot` / `PC_Body` 也无旋转），
     对 `PC_Head` 绕本地 X +10° 时脸朝向向量（本地 +Z）世界 y 从 −0.217 降到 −0.383 → **正 = 低头**；
     悬停的「抬头」用的是负号（−8°），两者一致。
   - **眼睛节点不在任何 clip 的动画通道里**（40 条通道只打 20 个节点：Body / Head / Ear* / 四肢 12 段 / Tail1–3 / CatRoot），
     所以每帧写 `scale.y` 不会被 mixer 覆盖；`eyeBaseScaleY` 记住初值，`pettedCur → 0` 时自然还原；缺件静默跳过。
   - **摸头盖过悬停**：点猫时鼠标必在它身上（`hovering=true`），若两层各算各的，「悬停抬头 8° + 摸头低头 10°」
     会抵消成几乎看不出的 2° → 悬停项统一乘 `hoverEff = hoverCur × (1 − pettedCur)`。
   - 小跑中点击：先 `stopWalk()` + `backToIdleBase()` 回 sit，再进摸头。
4. **常量可见性护栏**：`check-pet-motion.mjs` 新增 8 条摸头断言（低头 ≥8°、蹭头 ≥4°、贴耳 ≥8°、
   眯眼 0.4–0.85、尾摆 ≥8°、周期 0.6–2.5s、τ ≤400ms、时长 0.8–4s）、5 条小跑断言与 2 条「追光标已删」断言。
5. **不动的东西**：不新增 `PetAnim` 状态、不新增 Go 绑定、不新增依赖、不改 GLB 与 `petmodel_test.go`。

### D18 全屏暂停只拦提醒、不拦宠物自己玩（口径确认：照常自己玩，只是不弹提醒）

**用户原话**：「这个猫咪不会舔毛」；排查时真机宠物窗显示「检测到全屏应用，我先不打扰」。
闸门答复：**① 照常自己玩，只是不弹提醒**。

1. **问题链**：`GetPauseState` 同时服务两件事——Go 侧 `internal/reminder/engine.go:241` /
   `sit_runtime.go:175` 用 `IsPaused()` 抑制系统提醒；前端 `Pet.vue` 用同一个 `paused` 让宠物装睡
   （`pickNextIdleClip` → `sleep`、`canWalkNow` 的 `!paused`、`pauseBubbleVisible` 弹「我先不打扰」）。
   用户工作时开着全屏的应用（VS Code / 浏览器），`internal/pause/fullscreen_darwin.go` 判成
   `fullscreen` 暂停 → 宠物长期装睡、不跑不舔毛。
2. **口径拆成两层**：**全屏 = 工作时态，不是「人不在」**——系统提醒仍由 Go 抑制（不动 Go），
   但宠物这边**不暂停**：不切 sleep、不停小跑、不弹暂停气泡。
   锁屏 / 离开 / 会议 / 专注 / 日历 / 演示仍整只暂停（人确实不在或不该打扰）。
3. **实现（只在 `Pet.vue`，不新增 Go 绑定、不改 `GetPauseState` 契约）**：
   - 新增 `petPaused = computed(() => paused.value && pauseReason.value !== 'fullscreen')`；
   - `pauseBubbleVisible`、`pickNextIdleClip` 的 sleep 分支、`canWalkNow` 的暂停闸门三处改读 `petPaused`；
   - `watch(paused, …)` 改 `watch(petPaused, …)`——否则每次进出全屏都会把正在舔毛 / 小跑的猫拽回 `sit`；
   - `pauseBubbleText` 去掉 `fullscreen` 一条（已不可达）。
4. **护栏**：`check-pet-motion.mjs` 钉住 5 条（`petPaused` 定义存在、sleep 分支不用 `paused`、
   `canWalkNow` 不用 `!paused`、`pauseBubbleVisible` 读 `petPaused`、`watch(petPaused`）。
5. **顺带修掉的真机阻断（同一次排查发现）**：`startWalk` 旧版在起点落在左右 48px 边距带里时
   直接 `stopWalk + backToIdleBase`（"不瞬移"），结果猫停在贴边位置（真机 x=1254，右边界 1224）后
   **永远不再跑**——这是日志 0 次「宠物自主小跑开始」的另一根因。现改为：不放弃、不瞬移，
   把那一侧边界撑到恰好容纳当前窗口，第一段强制朝屏幕内侧跑（`forcedDir`）；垂直不在带内仍放弃。
   `check-pet-motion.mjs` 加 1 条断言（含 `forcedDir` 且旧 `band.x !== pos.x → stopWalk` 模式不得回来）。
6. **不动**：Go 侧 `IsPaused()` 全部保留；提醒在全屏下仍然沉默（用户口径「只是不弹提醒」）。
   其它消费 `GetPauseState` 的页面（Settings / Alert 只做展示）不动。

### D19 舔毛两式：加强 `groom`（抬爪舔爪擦脸）+ 新增 `lick-coat`（埋头舔胸口 / 前腿毛）

**用户矛盾点**：上一版 `groom` 渲染预览里头只 ±4° 点头、腕 ±14°（2 次/2.5s），两帧几乎看不出在动
→ 体感就是「不会舔毛」。闸门答复：**两种都要**（舔爪洗脸 + 埋头舔身上），待机轮流出现。

1. **加时长**：`groom` 60 → 72 帧（2.4s，落在 D6 的 45–90 帧内）；新增 `lick-coat` 72 帧。
   `CLIP_NAMES` 末尾追加 `lick-coat`（共 13 个 clip；原有 12 个名字一个不改）。
2. **`groom` 加强**：
   - pose：头埋到 `rot(24, −8, −14)`、`loc(0, −0.018, 0.166)`，凑近抬起的右前爪；右肩 −47°（−55 是 D10 上限，
     留 ACTIVE ±3.5° + MICRO 余量）、肘 −102°、腕 −26°、`up_loc(0.034, −0.052, 0.096)` 把爪送到嘴前；
   - ACTIVE：Head 绕 X ±8.5°（5 次）+ 绕 Y ±2.5°（错相 90°），腕 ±15°、肘 ±5.5°、肩 ±3.5° 与头同频（5 次/2.4s ≈ 2.1Hz）；
     `KEY_STEP=5` 下 2.4s 只有 16 个采样点，5 次 ≈ 3.2 点/周期，再快会走样——所以频率封顶在 5。
3. **`lick-coat` 新增**（埋头舔胸口 / 前腿毛）：
   - pose：Body 前倾 5°；Head `loc(0, −0.024, 0.144)`、`rot(40, 14, 32)`（埋头 + 侧倾 + 转向猫右侧）；
     EarL/EarR 随头略压（−8/−6°）；Tail1 翘尾 `(−14, 0, 84)`；两条前腿几乎站直（R −6/−10/−10、L −4/−6/−8）。
     渲染预览确认：头埋到胸前，鼻子挨着胸口 / 右前腿，眼睛基本被头挡住——读得出「埋头舔毛」。
   - ACTIVE：Head 绕 X ±9°、绕 Z ±4°（错相 90°）做舔毛节拍（4 次/2.4s ≈ 1.7Hz）；前爪交替轻踩两下
     （左肩/肘/腕 ±4/6/12° 2 次、右腕 ±8° 错相）——既是「边舔边调整爪子」，也满足幅度断言的「肢体 ≥10°、爪 ≥6°」
     （纯头动的 clip 过不了那条）。
   - MICRO：`{"breath": 0.0038, "tail": 11.0, "ear": 6.5, "head": 3.0}`（不写会 `MICRO[clip]` KeyError）。
4. **实测幅度（build_cat.py `[amp]`）**：`groom` Head 14.04° / limb 14.29° / paw 14.29°；
   `lick-coat` Head 13.38° / Body 3.79mm / Ear 14.14° / Tail 29.91° / limb 12.64° / paw 12.64°。
   全部 13 个 clip 断言通过；GLB 493,036 字节（≤1.5MB）、8344 三角面、5 材质、无 images / 无 skins。
5. **前端调度**：`PET_MODEL_CLIPS` 追加 `lick-coat`；`PET_MODEL_IDLE_CLIPS` 加 `lick-coat`；
   `PET_MODEL_IDLE_SCHEDULE` 加 `{ clip: 'lick-coat', weight: 3, minMs: 4000, maxMs: 6000 }`
   （与 `groom` 同量级；调度表 6 → 7 条，sleep 最长 / stand 最短 / walk 4 不变）。
6. **护栏**：`check-pet-motion.mjs` 新增 7 条（调度表含 groom 与 lick-coat、两者权重 ≥3、lick-coat maxMs ≥4s、
   待机池含两者、`PET_MODEL_CLIPS` 含 lick-coat）；GLB ↔ TS 的双向比对由 `petmodel_test.go` 负责（未改测试文件，仍零 diff 通过）。

### D20 侧身姿态：走动朝跑动方向、伸懒腰侧身（口径追加：脚要左右走、伸懒腰要看到身体）

**用户原话**：「现在猫咪左右走，脚是对着屏幕的，脚是前后走，我希望的是脚是左右走的左右走」；
「还是猫咪伸懒腰也是要能看到身体的」。

1. **根因**：`walk` clip 的腿是沿矢状面摆的（肩/髋绕本地 X），猫正面朝屏幕（+Z 朝镜头）时
   看起来就是「朝镜头原地踏步」。整只猫绕竖轴转 ±90° 后，前后摆的腿在屏幕上就是左右迈步。
   `stretch`（伸懒腰，映射自 `PetAnim.Jumping`，庆祝/完成提醒时触发）同理：正面看不出弓背与腿前伸的轮廓。
2. **渲染层（`pet-model.ts`）**：
   - `PetModelHandle` 增 `setFacing(dir: 1 | −1 | 0)`：只写目标角（1 = 朝屏幕右 +90°、−1 = 朝左 −90°、0 = 正面）；
   - 新增 `applyFacing(dt)`：最短角差 + `k = 1 − exp(−dt/τ)` 阻尼（τ = `PET_WALK_TURN_TAU_MS` 180ms），
     180° 掉头固定取 +π 从后侧绕过去（不从正面甩过去）；写 `gltf.scene` 根节点 `rotation.y`（整只猫一起转，
     不与节点级叠加层冲突，mixer 只动子节点）；
   - `fitCamera` 的盒子改为并入「转过 90° 的包围盒」（`baseRotationY + π/2` 量一次再还原）：
     侧身时水平占位从正面宽度换成身长，不并入会被画面左右裁掉。
3. **前端（`Pet.vue`）**：
   - `startWalk` 起跑 `setFacing(walkDir)`；`stepWalk` 掉头后 `setFacing(walkDir)`；`stopWalk` 回 `setFacing(0)`；
   - `switchToClip(clip)` 统一收口：`stretch` → `setFacing(1)`（侧身朝右）；`walk` 不碰（由小跑自己写）；
     其余 clip → `setFacing(0)` 回正面朝用户（舔毛、睡觉、坐姿仍是正脸，眼神跟随照旧）。
4. **常量（`pet.ts`）**：`PET_WALK_TURN_DEG = 90`、`PET_WALK_TURN_TAU_MS = 180`。
5. **护栏（`check-pet-motion.mjs`）**：+5 条——角度 75–105°、τ 80–400ms、`pet-model.ts` 含 `setFacing(dir: 1 | -1 | 0)`
   与 `applyFacing(dt)`、`Pet.vue` 含 `setFacing(walkDir)` 与 `setFacing(0)`、`switchToClip` 对 `stretch` 调 `setFacing(1)`。
6. **不动**：GLB 与 `build_cat.py` 不改（`walk` / `stretch` 的姿态本来就对，缺的只是转身）；不新增 `PetAnim`；
   `stretch` 不进待机池（它被可达状态 `Jumping` 占用，`petmodel_test.go` 的可达集合不变）。

### D21 瘦长猫身 + 不笨的步态（口径追加：走路要看到细长的身体、动作别笨）

**用户原话**：「而且猫咪的左右走的动作太笨了，没看到猫咪细长的身体」。

1. **根因**：躯干两个椭球是**坐姿梨形**——下腹 (rx 0.064, ry 0.062, rz 0.058)、上胸 (0.048, 0.047, 0.050)，
   三轴几乎相等；侧身（Body 绕 X 转 80°）后 rz 变成身长、ry 变成体厚，0.165 × 0.116 的跨度仍是一颗圆球。
   同时 `walk` 步幅小（肩 ±22° / 髋 ±16°）、肩髋位置偏低（肩 z 0.078），侧身看就是「圆球下面缩着几条小短腿」。
2. **躯干（`build_cat.py` 常量）**：`BODY_LOWER_RADII = (0.064, 0.046, 0.082)`、`BODY_UPPER_RADII = (0.048, 0.036, 0.058)`，
   两片椭球 loc 改 (0, 0.008, 0.082) / (0, −0.004, 0.134)。**rx 不动**（头宽 / 躯干宽、围兜 / 躯干、下 / 上宽比
   三条比例断言全看 rx），只收细 ry、拉长 rz → 侧身长厚比 ≈ 2.0（新 y[−0.142, 0.050] 长 0.19、z[0.049, 0.144] 厚 0.095）。
3. **侧身锚点（walk / stand）**：头前移下压（walk (0, −0.112, 0.172) rot(−4,0,0)、stand (0, −0.115, 0.176)），
   前肩 (±0.026, −0.095, 0.090/0.094)、后髋 (±0.034, 0.028, 0.072)、尾根随之上移；新加 `STAND_LIFT = −0.0140`、
   `WALK_LIFT = −0.0074` 做 CatRoot 落地补偿（实测 mesh 最低点：stand 0.0000、walk −0.0022）。
4. **walk 步态**：肩 ±32°（原 22）、肘 −20±14、腕 ±12；髋 −58±22°（原 −50±16，基准更前收让摆动留在 D10 内）、
   膝 −22±9、跗 18±12；Body 起伏 ±4.5mm（4 拍）、Head ±4°、Tail2 ±14°。`[amp]` 实测 walk limb 22.64° → 32.64°、
   Body 8.26mm → 11.26mm；D10 全在范围内（最大：肩 −32.7~31.7、髋 −80.7~−36.0、跗 ≤29.7）。
5. **其他 clip**：stretch / crouch / sleep 的 Body 旋转及其余坐姿 clip 的锚点**不动**；渲染双视角预览（sit / stand /
   stretch / crouch / sleep / dangle 的 side + front）确认新躯干下轮廓成立：伸懒腰是前低后高长条弓身、crouch 低伏、
   sleep 蜷卧、sit / dangle 仍是正面端正坐姿；build 的 bbox / 比例 / 幅度断言全部通过，GLB 493,176 B、13 clip、40 通道、8344 面、5 材质。
6. **护栏（`check-pet-motion.mjs`）**：+5 条（192 → 197）——`BODY_LOWER_RADII` / `BODY_UPPER_RADII` 的细长区间、
   长厚比 rz/ry ≥ 1.7、`ACTIVE["walk"]` 肩摆 ≥ 28° 与髋摆 ≥ 20°、`STAND_LIFT` / `WALK_LIFT` 存在且 stand 的 CatRoot 挂上补偿。
7. **不动**：前端 TS（`pet.ts` / `pet-model.ts` / `Pet.vue`）零 diff；clip 名 / 帧数 / 时长 / 通道数不变；`petmodel_test.go` 零 diff。

### D22 单网格蒙皮版重建 + 交互手感优化（口径：先暂停 miora 写实模型，走程序化蒙皮；随后「优化和宠物的交互 / 摸摸头的交互」）

**背景**：miora 写实坐姿 GLB 的「坐姿→站姿逆蒙皮」实测失败（单网格融合、无权重拓扑，站姿撕裂成团），
搁置后回到程序化路线，把旧的分件无蒙皮 GLB 重建为**单网格蒙皮 GLB**，再做交互手感。

1. **资产重建（`tools/blender/petcat/`：`rig_cat.py` / `skin_cat.py` / `anim_cat.py` / `export_cat.py` + `build_cat.py`）**：
   `frontend/public/models/pet-cat.glb` 1,334,212 B，`skins = 1`、`joints = 35`（34 变形骨 + root）、
   `animations = 15`（crouch / dangle / groom / jump / lick-coat / look-back / paw-play / side-sit / sit / sleep / stand / stretch / tilt / trot / walk）、
   无贴图（顶点色 `COLOR_0`）、材质 1 个 `PetCatSkin`；`pet-cat-thumb.png` 384×416。
   `internal/guard/petmodel_test.go` 的无 skins 断言改为 `skins == 1` 且 `joints` 非空；`PET_MODEL_CLIPS` 扩为 15 个（追加 `trot` / `jump`）。
2. **叠加层改用骨骼节点（`pet-model.ts`）**：GLTFLoader 会清洗节点名（`ear.01.L` → `ear01L`、`tail.03` → `tail03`），
   叠加层取 `neck` / `head` / `ear01L` / `ear01R` / `tail03`；`rotateInModelSpace` 求父骨在模型空间朝向 P 后做共轭
   `P⁻¹·D·P`，每帧在 `mixer.update` 之后只叠一次；帧循环顺序改为 `mixer.update → applyFacing → applyOverlay`；
   单网格无眼部节点，`PET_PETTED_EYE_SQUINT` 摸头眯眼静默降级。
3. **头颈分摊**：头部偏转由 `neck` 承担 0.3、`head` 承担 0.7（`NECK_FOLLOW_RATIO = 0.3`，先 neck 后 head 保证共轭父骨朝向最新），
   总角度不变但弯曲分摊到两节，低头不再像整颗头硬转。
4. **点击不闪 dangle**：把「按压」与「显示 dangle clip」拆开——`beginDangle` 只置 `dangleActive`；
   只有光标越过点击阈值（`petDragged`）或窗口位置轮询看到位移时才 `activateDangleClip()` 切 `dangle`、停走停调度；
   普通点击不再先闪一段被拎起的姿势。
5. **摸头反馈（点击）**：叠加幅度调为低头 14° / 蹭 ±9° / 贴耳 14° / 尾慢摆 ±14°；`Pet.vue` 增加 `petting` + `pettingPulse`，
   猫头附近飘三颗爱心（`var(--color-danger)`，连点用 `:key` 重挂载）；摸头期间停掉待机调度（不中途换动作），收尾后 `syncModelClip()` 恢复。
6. **持续摸头（按住不放）**：`PET_PET_HOLD_MS = 260` 无位移 → `beginHoldPet()`（叠加层常开、停走停调度、每 `PET_PET_HEART_PULSE_MS = 650` 飘一轮爱心）；
   松手 `releaseHoldPet(true)` 保留 `PET_PET_AFTERGLOW_MS = 1200` 余韵再收尾；一旦拖动/失焦/卸载走 `releaseHoldPet(false)` 立即收手，不挂姿态；
   摸头时眼神跟随压低 `PET_PETTED_GAZE_DAMP = 0.65`，耳朵叠 `±2.2° @ 6.5Hz` 轻抖（`PET_PETTED_EAR_FLUTTER_DEG/HZ`）。
7. **护栏**：`check-pet-motion.mjs` 197 → 204 条（持续摸头时间/幅度/频率区间 + `Pet.vue` 接线正则）；
   `make lint`、`go test ./internal/guard`、`vue-tsc`、`check-pet-motion` 全绿；`make install` 覆盖 `/Applications/Morrow.app`，
   日志确认「宠物 3D 模型已就绪」含 15 个 clip、无回退告警。

## Risks / Trade-offs

| 风险 | 触发条件 | 处置 |
|---|---|---|
| 关节转动露缝 | 球半径不够 / 球心没落在 pivot 上 | 球半径 = 相邻段截面 + 0.6mm 且**球心 = pivot**；3/4 视角逐 clip 看缝 |
| 关节球与段体闪烁（z-fighting） | 球半径只比段截面大一点点 | 球半径 ≥ 段截面 + 0.6mm；仍闪就加到 +1.0mm |
| 收腿插地 / 穿躯干 | `crouch` / `sleep` 只弯一个关节 | 髋 + 膝同弯；最低点 `z ≥ −1mm`；逐 clip 打印最低点 |
| 尾摆放大后穿身 / 插地 | `crouch` / `sleep` 的缠尾姿态 | 10 个 clip 全渲预览图，越界按 clip 单独回调 `tail` |
| 薄片悬空 / 端部翘起 | 球面上的直边与曲面偏差 > 外凸量 | 内插 1.0mm、长轴 ≤0.45R、厚度 2.0–2.6mm；正视图 + 3/4 视角各看一次 |
| 环带闪纹（z-fighting） | 环带与锥面 / 椭球面几乎共面 | 半径统一 +0.6mm、宽 10–14mm；仍闪就 +0.8mm |
| 纹样在 192×208 上糊成一片 | 条纹太细或与底色对比不足 | 条纹宽 ≥10mm、与底色明度比 ≤0.75；**以真机截图为准** |
| 某个分节对象没绑上 ActionSlot → 整条 strip 被忽略 | 对象数从 12 涨到 20，逐个 `act.slots.new` 容易漏（技能 6.4 的坑） | 断言「每 clip 通道数 == 40」；缺通道立刻红 |
| 动画数据量随对象数涨 → 体积超线 | 20 对象 × 10 clip × 2 通道 | 预计 550–800KB，1.5MB 线仍宽松；真超线先降 `KEY_STEP` 密度（5 → 6） |
| 三角面顶穿 16000 | 逐代加细节 + 四肢分节 | 断言 ≤16000；超了先降关节球 / 椭球段数（D8 末尾） |
| 幅度断言被采样栅格骗过 | `KEY_STEP=5` 让 2 倍频峰值掉 1–3% | 阈值取目标下限 80%；断言打印每 clip 每节点实测跨度 |
| `export_optimize_animation_size` 削平曲线，幅度变小 | 削掉"看起来冗余"的关键帧 | 断言读的是 **GLB 里的采样**（不是 Blender 曲线），真变了立刻红 |
| 插值被设成 `CONSTANT` → 阶梯跳变 | 用户偏好被改过 | D6 的断言直接查并打印实际插值类型 |
| 断言失败却留下半成品 | 现状顺序是先写后查 | D7 的临时文件 + `os.replace` |
| 材质数超 6 | 后续再加新材质 | 断言 ≤6；新颜色优先复用 `PetCatStripe` / `PetCatWhite` |
| 改了资产但真机没变 | 忘了 `npm run build`（`frontend/public` 要进 dist） | 验收命令里带 `make build`；`make smoke-pet` 看日志 |
| 眼睛高光被光位压掉 | 高光点在虹膜左上，主光在左上 | 预览图确认白点可见；不可见换象限或加大高光半径 |
| 新增 `.tmp.*` 产物被误提交 | 临时文件留在 `frontend/public/models/` | 断言失败路径删临时文件；提交前 `git status` 核对 |
| **走动停下后被贴边监视器收起** | 走动保留的边距 ≤ Go 的 `petDockThresholdPx`(24) | 边距 `PET_WALK_EDGE_MARGIN_PX = 48`（2× 阈值）+ 新护栏 `internal/guard/petwalk_test.go` 钉住大小关系 + 纯函数单测覆盖夹取（D14） |
| 走动与拖拽抢窗口位置 | 两者都写 `Window.SetPosition` 且共用变量 | 用独立变量（不共用 `jsDragWantX/Y`）；拖拽优先级最高，拖拽期间 `canWalk=false` |
| 原生拖拽没有 mouseup → `dangle` 挂住 | 只靠事件判结束 | 位置轮询 + "先见过位移"门槛 + 320ms 点击判定 + 8s 上限（D15） |
| 眼神 / 悬停打断了状态驱动 clip | 误用 `setClip` 做悬停反应 | 叠加层只改 `quaternion`，**不切 clip**；spec 有「悬停不得切走 tilt」的场景 |
| `mousemove` 频率打爆渲染 | 每条 mousemove 都算矩阵 / 遍历 scene | 只写目标值，渲染帧里算一次；失焦 30fps / 隐藏不渲染 / `dt` 夹取原样 |
| 叠加姿态累积漂移 | 先叠后 update 被覆盖，或在叠过的值上反复乘 | 每帧 `mixer.update` 覆盖基值后**只乘一次** `qDelta`（D5 已解释机制） |
| 缺 `PC_Head`（旧资产或改坏）时抛错 | 按名字取件时假设节点必在 | 取不到就跳过该节点，不抛错不写日志；spec 有降级场景 |
| 纯函数单测不稳（依赖 `Math.random`） | 直接调全局随机 | 函数收 `rng` 参数（默认 `Math.random`），单测传定值（D13） |
| 小跑被随机兜底计时器半路掐断 | `walk` 的 idle 计时器沿用随机区间 | `playIdleSegment` 对 `walk` 取调度表 `maxMs`（`walkCeilingMs()`），不是随机值（D14） |
| 摸头与悬停互相抵消 | 点猫时 `hovering` 必为真 | 悬停项统一乘 `1 − pettedCur`（D17） |
| 摸头眯眼写坏眼睛缩放 / 换资产缺件 | eye 节点被动画通道覆盖 / 缺件 | eye 不在任何动画通道（已核 40 条通道）；缺件跳过；`eyeBaseScaleY` 记初值逐帧乘（D17） |
| 失焦（工作常态）时 rAF 降频导致小跑一顿一顿 | 浏览器对失焦/后台窗口 rAF 降频 | `stepWalk` 的 dt 夹到 `PET_MODEL_MAX_DT_MS`（100ms），30fps 下每帧 3px 仍平滑；真机验收看观感 |
| 舔毛体感为「不会舔毛」复发 | 动作频率 / 幅度太低（旧 groom 头 ±4°、腕 ±14°，预览两帧几乎一样） | D19：groom 5 次/2.4s + 头 ±8.5°，新增 lick-coat 埋头舔毛；`[amp]` 实测 Head ≥13°、limb ≥12° |
| 舔毛 clip 关节越界（D10） | 抬爪抬高 / 加 ACTIVE 摆幅后累计超上限 | 肩 −47°（上限 −55）、腕 −26°（上限 −45）留 MICRO+ACTIVE 余量；越界 build_cat.py 直接红 |
| 全屏下宠物仍被暂停 | `Pet.vue` 某处仍读 `paused` | D18：统一读 `petPaused`（`fullscreen` 摘出去）+ 5 条护栏断言钉住 |
| 全屏进出打断正在舔毛 / 小跑的猫 | 仍 `watch(paused, …)` | 改 `watch(petPaused, …)`（D18）+ 护栏 |
| 侧身跑被画面左右裁掉 | 正交视锥按正面宽度 fit，侧身时身长更宽 | `fitCamera` 并入转 90° 的包围盒（D20） |
| 掉头时甩头 / 闪一下正面 | 180° 最短角差取到 −π 经过正面 | 固定取 +π 从后侧绕（D20） |
| 侧身走路还是圆球（D21 复发） | 躯干椭球三轴几乎相等，转 80° 后仍是球 | `BODY_*_RADII` 收细 ry 拉长 rz（长厚比 ≥1.7）+ 5 条护栏钉住（D21） |
| 改躯干后 stand / walk 脚悬空或插地 | 抬高肩髋却没用 CatRoot 落地补偿 | `STAND_LIFT = −0.0140`、`WALK_LIFT = −0.0074`；minz 实测 stand 0.0000 / walk −0.0022 |
| 单测脚本在某些机器上不能 import `.ts` | 老 Node（< 22.6）不支持类型剥离 | 脚本用 `node --experimental-strip-types` 调（22.6+ 都认，vite 7 的 Node 下限是 22.12）；本机 22.23.4 已实测 |

## 开放问题（未解，标注清楚不假装有答案）

- **Q1 纹样疏密**：4 道尾环 / 2 道腿环 / 脸颊 2 条是按参考图目测定的。真机看过若觉得"太密"或"不够狸花"，
  改 D1 表里的数量即可（一处常量），不动结构。
- **Q2 要不要胡须**：0.25m 尺度下胡须是 0.1mm 级细线，192×208 上都不可见。本轮不做。
- **Q3 鼻 / 嘴是否要更写实**：保持「椭圆鼻 + 白口鼻」的结构；倒三角鼻 + 嘴线要再走一遍薄片工艺，收益未验证。
- **Q4 「看得出在动」的判定基准**：按 192×208（默认缩放 1.0）判定。缩放调到 0.5 时观感打折——既有行为，不改。
- **Q5 顶点色路线留档**：若后续要更密的斑纹（背脊条纹、毛流渐变），密度上去了顶点色（D1 方案 a）更省；
  那条路不需要改渲染层（D5 第 4 条已核）。
- **Q6 关节段数是否还要更细**：本轮前 / 后腿各 3 段。猫后肢真实有 4 段（股 / 胫 / 跖 / 趾），
  本轮把「跖 + 趾」合成一段「跗 / 爪」。要更细的爪部动作，拆第 4 段是增量（+2 节点 / 腿）。
- **Q7 趾头要不要单独成关节**：本轮定为静态几何凸起（D9）。若「趾抓地」观感不够，再加
  `PC_FrontToeL/R` 之类是增量。
- **Q8 贴边探头（可选那条）没做**：要跟 dock 的 CSS 平移（`PET_DOCK_PEEK_PX = 20`，已冻结）联动，
  改错会变成"只露出半张脸"或"露出空白"。本轮不做；要做请单独开一条，并先补 `PET_DOCK_PEEK_PX` ↔ `petDockPeekPx` 的护栏（现在两者只有注释约束）。
- **Q9 窗外也跟随光标没做**：要平台代码（macOS `NSEvent.mouseLocation` + CGO 轮询），wails v3 无公开 API（D12）。
- **Q10 走动的"回原位 / 走走停停换方向"** → **已在 D17 改成 4 段左右折返**（左→右→左→右，结束在出发点附近）；
  每段长度独立随机所以每轮落点略有漂移，连续多轮的间隔与观感留真机验收。
- **Q11 `walk` 的步频与位移速度只是同量级近似**：clip 原按 24px/s 设计，现在 90px/s 配 2× 倍率；
  不严格锁步（要严丝合缝得让 Blender 导出每拍步长、前端按步长积分），真机若明显滑步再调 `PET_RUN_CLIP_TIME_SCALE`。

## 不要动的文件（明确只读）

**本变更会改的文件（第三次追加后）**

- 资产：`tools/blender/petcat/build_cat.py`、`frontend/public/models/pet-cat.glb`、`pet-cat-thumb.png`
- 渲染层：`frontend/src/lib/pet-model.ts`（**只加** D12 的叠加层与两个 handle 方法）
- 前端常量与状态：`frontend/src/lib/pet.ts`（追加常量 + `PET_MODEL_CLIPS` 加 2 个 + `Running*` → `walk`）、
  `frontend/src/views/Pet.vue`（调度 / 覆盖层 / 悬停 / 走动 / dangle 接线）
- 新增：`frontend/src/lib/pet-motion.ts`、`frontend/scripts/check-pet-motion.mjs`、
  `internal/guard/petwalk_test.go`
- 构建脚本各加一行：`frontend/package.json` 的 `scripts.build`、`Makefile` 的 `lint`（只加这一条 node 检查）

**一个字都不改的（只读）**

- `internal/guard/petmodel_test.go` —— clip 名双向比对与映射闭合**自动覆盖**新增的两个 clip，不需要改。
- `internal/guard/parity_test.go`、`deps_test.go`、`layers_test.go` 等既有护栏。
- `internal/service/pet.go`、`internal/service/pet_image.go`、`internal/reminder/**`、`internal/sit/**`。
- `app.go`（**不新增绑定方法**）、`main.go`、`pet_window.go`、`pet_dock.go`
  （`petDockThresholdPx` / `petDockPeekPx` / 500ms 采样逻辑一律不动）、`pet_bubble.go`、`pet_bubble_geometry.go`、`pet_drop.go`。
- `frontend/src/lib/pet.ts` 里既有常量的**取值**（`PET_MODEL_FPS` / `PET_MODEL_IDLE_FPS` /
  `PET_MODEL_MAX_DT_MS` / `PET_MODEL_PIXEL_RATIO_MAX` / `PET_SETTINGS_POLL_MS` / `PET_DOCK_PEEK_PX` / `FRAME_W` / `FRAME_H`）。
- `frontend/package.json` 的 `dependencies` / `devDependencies`、`package-lock.json`、`deps.yaml`（**不新增依赖**）。
- `openspec/specs/**`（主规格由归档流程合并）、`openspec/changes/{pet-from-photo,add-pet-pose-animation}/**`。
- `.codebuddy/skills/openspec-*`（`openspec update --force` 会覆盖）。
- 参考图 `/Users/bennywen/Downloads/生成猫的不同动作图片 (1..10).png`：**只作参考，不入库**。

## 推断，待确认（不得写成既定事实）

1. **纹样取「额 M 三道 + 脸颊各两道 + 腿环两道 + 尾环四道」**（D1 表）—— 参考图上有这些特征，
   但**具体条数、粗细、对比度是我按参考图目测的推断**，用户只说了"看不出是狸花"。
2. **形体比例目标区间**（D3 表）—— 从参考图目测推的，用户没有给数。
3. **动作幅度目标区间**（D4 表）—— 用户只说"几乎看不出来在动"，没有给量级。
4. **眼睛做成「深色眼缘 + 琥珀虹膜 + 竖瞳 + 白高光」四层** —— 用户说"眼神呆 / 像戴眼镜"，具体做法是推断。
5. **瞳孔复用 `PetCatStripe` 而不再开一个纯黑材质** —— 材质预算（≤6）下的取舍，是我定的。
6. **肢体分段数取「前 肩-肘-腕 / 后 髋-膝-跗」各 3 段**（D9）—— 用户只说「关节，手脚也不灵动」，
   没指定分几段；3 段是我按"能做出抬爪 / 舔爪 / 前扑 / 收腿"的最小可用选择（后肢真实 4 段，本轮合成 3 段，见 Q6）。
7. **关节节点命名**（`PC_FrontUpperL/R` `PC_FrontForeL/R` `PC_FrontPawL/R` `PC_HindThighL/R`
   `PC_HindShinL/R` `PC_HindPawL/R`）—— 沿用 `PC_` 前缀与既有风格，但名字本身是我定的。
8. **关节活动范围**（D10 表）—— 按「能做出 D4 的主动作且不穿模」反推，不是用户给的。
9. **趾头做静态几何、爪垫不做**（D9）—— 「量力而行」的落点由我判定（爪垫在当前机位永不可见）。
10. **三角面上限 12000 → 16000** —— 主理人授权按需放宽，理由见 D8；若仍超限，处置见该行「处置」列。
11. **本变更不动 `pet.ts` 里的 3D 相关常量取值**（`PET_MODEL_FPS` 等）—— 只追加新常量与两个 clip 名。
12. **待机调度的权重表与停留区间**（D13：`groom` 3 / `look-back` 3 / `crouch` 2 / `stand` 2 / `sleep` 1 / `walk` 4，
   区间 3–20s；`walk` 权重在 D17 从 1 提到 4、区间改为反推的 3.1–8.5s 兜底上限）—— 用户只说现状「机械轮换」，
   没给权重量化；「一直接近每 40–60 秒跑一次」是按「工作的时候自己玩」定的体感取值。
13. **眼神与悬停的参数**（D12：yaw ±22°、pitch ±15°、阻尼 τ=100ms、耳跟随 0.35×、悬停耳 +14° + 抬头 8° + 歪头 ±5° + 尾尖 ±12°、摆动周期 1.8s、τ=180ms；`check-pet-motion.mjs` 守可见性下限）
   与**「只做窗内跟随」**—— 参数是我按"看得出来但不夸张"定的；不做窗外跟随是基于 wails v3 无公开光标 API 的技术判断。
14. **小跑参数**（D14 / D17：只水平、90px/s、段长 70–180px、4 段折返、边距 48px、`walk` 2×、调度权重 4）——
   用户只给了口径（「附近左右跑」「几十到一百多像素折返」「工作的时候自己在桌面玩」），速度 / 段数 / 权重 / 倍率是我按体感定的；
   真机若嫌太快 / 太勤 / 滑步，分别调 `PET_RUN_SPEED_PX_S` / `PET_RUN_LEGS` / `walk` 权重 / `PET_RUN_CLIP_TIME_SCALE`。
15. **`dangle` 的结束判据**（D15：事件 + 200ms 位置轮询 + "先见过位移"门槛 + 320ms 点击判定 + 8s 上限）
   与**"只点不拖不算拖拽"**——用户没说，但原生拖拽拿不到可靠 mouseup 是事实。
16. **新 clip 名 `walk` / `dangle` 与帧数 48（1.6s）**——名字沿用 kebab-case 与语义即姿态的既有规范。
17. **不新增 `PetAnim` 状态、走 clip 覆盖层**（D13）—— 让护栏与徽记语义零改动，是我的取舍。
18. **暂停时选 `sleep`** 复用既有 `paused` / `pauseReason`（不新增信号）。
19. **摸头反应的具体姿态与幅度**（D17：低头 10° + 蹭 ±7° + 贴耳 12° + 眯眼 0.65 + 尾慢摆 ±14°、时长 1.6s、周期 1.1s、τ 140ms）——
   用户只定了**触发方式**（「点一下猫 = 摸一次头」）与要的效果（「摸摸他头」），具体怎么用手头这 20 个节点表现是推断；
   不新增 clip 是我按「不动 GLB / 不新增 `PetAnim`」的约束做的取舍。真机若觉得像「低头打瞌睡」不像「被摸」，
   优先调幅度，其次考虑 Blender 加一个 `petted` clip（需另开变更）。
20. **眯眼用「眼睛四层纵轴压扁」而不是真眼睑**：资产没有眼睑件，压扁是现有几何下最接近眯眼的手段；若真机看着像眼睛消失，把 `PET_PETTED_EYE_SQUINT` 降到 0.45 左右。
