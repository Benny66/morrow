# pet-appearance Specification

## Purpose

TBD - created by archiving change add-pet-pose-animation. Update Purpose after archive.

## Requirements

### Requirement: 第四种素材形态 kind = model

宠物素材形态 MUST 新增 `model` 取值（素材是一份带动画的 GLB，由 WebGL 实时渲染），
与既有 `builtin` / `sprite` / `image` 并列。形态仍只回答「怎么画」，与来源（`builtin`/`codex`/`imported`）正交。
新增形态 MUST NOT 改变任何既有包的判定结果。

#### Scenario: 形态取值前后端一致

- **WHEN** Go 侧新增 `PetKindModel = "model"` 常量
- **THEN** 前端 `PetKind.Model` 取值同为 `'model'`，且 `internal/guard/parity_test.go` 的「宠物素材形态」一项通过（任一侧多一个键或少一个键都失败）

#### Scenario: 老包判定不变

- **WHEN** 一个 `pet.json` 没有 `kind` 字段（codexpet 生态的老图集包）
- **THEN** 该包仍按 `sprite` 读取与渲染，行为与本次变更前逐项一致

#### Scenario: 未知 kind 仍回落 sprite

- **WHEN** 清单里 `kind` 写成 `"3d"`、`"glb"` 或拼写错误
- **THEN** 归一为 `sprite`（不是 `model`）——宁可继续按图集去画，也不要把一个没有 GLB 的包当模型渲染成空白

### Requirement: 内置 3D 猫是默认宠物，小满保留可切

应用 MUST 随包发布一只内置 3D 猫（ID `builtin-cat`，`kind = model`，`source = builtin`），
并把它作为全新安装的默认形象。原内置形象「小满」（ID `builtin`，`kind = builtin`）
MUST 保留且仍可在设置页选中。两个内置 ID 都是保留字。

#### Scenario: 全新安装开箱是 3D 猫

- **WHEN** 配置文件不存在，或 `pet_pack_id` 为空
- **THEN** 生效形象为 `builtin-cat`，宠物窗口用 WebGL 渲染这只猫并循环播放 `sit` clip

#### Scenario: 老用户的小满选择不被改写

- **WHEN** 配置里 `pet_pack_id` 已是 `"builtin"`
- **THEN** 生效形象仍是程序化 SVG 的小满（不做配置迁移、不静默换成 3D 猫）；用户可在卡片墙一键切到 3D 猫

#### Scenario: 两个内置 ID 都是保留字

- **WHEN** 导入或新建的宠物包 ID 与 `builtin` 或 `builtin-cat` 同名
- **THEN** 落盘 ID 追加 `-imported` 后缀，`ListPetPacks` 不会出现两个同名项

#### Scenario: 内置两项的顺序固定

- **WHEN** 设置页请求 `ListPetPacks`
- **THEN** 返回列表前两项固定为 `builtin-cat`、`builtin`（顺序不随 map 遍历变化），其后才是导入包与 Codex 包

### Requirement: 3D 模型在宠物窗口中实时渲染

宠物窗口 MUST 用 WebGL（three.js）把 GLB 渲染进既有的 192×208（× scale）内容区，
背景 MUST 保持透明。3D 画布 MUST NOT 吃掉指针事件（拖拽命中仍落在 `.pet__art` 上）。

#### Scenario: 模型就绪后循环播放待机 clip

- **WHEN** 选中 `kind = model` 的包且 GLB 解析成功
- **THEN** 画布按 `FRAME_W × FRAME_H × scale` 的 CSS 尺寸渲染，循环播放 `sit` clip，窗口无底色方块

#### Scenario: 画布不吃指针事件

- **WHEN** 用户在 3D 宠物上按下并拖动
- **THEN** 窗口跟随光标移动（与 `.pet__canvas` / `.pet__svg` 同一条约束：`pointer-events: none`，`--wails-draggable` 仍只声明在 `.pet__art` 上）

#### Scenario: 换形态或卸载时释放渲染上下文

- **WHEN** 从 `model` 切到 `builtin`/`sprite`/`image`，或宠物窗口卸载
- **THEN** 停止 rAF 循环、释放 renderer 与 WebGL 上下文，不留后台空转循环

### Requirement: 动画由 anim 状态机驱动

3D 形态 MUST 复用现有 `anim` 状态机（`idle`/`waving`/`waiting`/`jumping` 等）作为 clip 的唯一驱动源，
MUST NOT 在渲染层自建第二套状态判断。

#### Scenario: 有待处理提醒进入 waiting

- **WHEN** `ListPendingFires` 返回非空列表（状态机置 `waiting`）
- **THEN** 播放 `tilt` clip，气泡与文案链照旧不变

#### Scenario: 零位移点击进入 waving

- **WHEN** 在宠物上完成一次既有手势判定认可的零位移点击
- **THEN** 播放 `paw-play` clip，保持 900ms 后按当前待处理状态回到 `idle` 或 `waiting`

#### Scenario: 庆祝进入 jumping

- **WHEN** 打卡完成或待处理清空触发庆祝
- **THEN** 播放 `stretch` clip，保持 1600ms 后回位

#### Scenario: 非 idle 状态不被待机轮换打断

- **WHEN** `anim` 不是 `idle` 且待机轮换计时器到点
- **THEN** 不切换 clip（状态驱动的姿态优先级高于轮换）

### Requirement: 待机随机轮换

`anim` 为 `idle` 时，3D 形态 MUST 每 12 秒从待机 clip 池随机轮换一个与当前不同的 clip。
轮换池 MUST 只含纯待机 clip，MUST NOT 包含被状态占用的 clip。

#### Scenario: 待机每 12 秒换一个动作

- **WHEN** `anim` 持续为 `idle` 且距上次切换已过 12 秒
- **THEN** 从 `groom`/`sleep`/`stand`/`look-back`/`crouch`/`side-sit` 中随机挑一个且与当前不同，播放它

#### Scenario: 轮换池排除被状态占用的 clip

- **WHEN** 轮换发生
- **THEN** 选中的 clip 必在 6 个待机 clip 内；`sit`/`paw-play`/`tilt`/`stretch` 不会被轮换选中（它们分别是 `idle`/`waving`/`waiting`/`jumping` 的姿态）

#### Scenario: 回到 idle 先播 sit 再恢复轮换

- **WHEN** 一次 `waving` 或 `jumping` 结束并回到 `idle`
- **THEN** 立即切回 `sit`，轮换计时器从 0 重新计时

### Requirement: 缺 clip 回落 idle 并用状态徽记补语义

某状态没有对应 clip 时 MUST 回落到 `idle` 的 clip（`sit`），MUST NOT 报错或空白；
此时 MUST 用现有状态徽记（形状 + 字形双重编码）补足语义。

#### Scenario: 状态无对应 clip 时回落

- **WHEN** 模型的动画列表里没有该状态映射的 clip（例如把 GLB 换成只含 `sit` 的版本后重启）
- **THEN** 播放 `sit`，记一条 warn 日志说明回落，宠物不空白、不报错

#### Scenario: 缺 clip 时用徽记补语义

- **WHEN** 处于 `waiting` 且模型没有 `tilt` clip
- **THEN** 宠物右上角显示 `!` 徽记（与单图形态同一套 `.pet__badge` 样式与判定）

#### Scenario: 一个 clip 都没有视为资产不可用

- **WHEN** GLB 里 `animations` 为空
- **THEN** 该模型形态判定为不可用，按「资产不可用」规则回落内置小满

### Requirement: 资产不可用不白屏

模型资产取不到、解析失败或 WebGL 不可用时，宠物窗口 MUST 回落内置小满（SVG），
MUST 记一条 warn 日志。宠物的非渲染能力 MUST NOT 依赖模型。

#### Scenario: GLB 取不到

- **WHEN** 模型文件请求返回 404 或网络错误
- **THEN** 回落内置小满，日志含包 ID 与失败原因（不含绝对路径）

#### Scenario: 解析失败或 WebGL 不可用

- **WHEN** GLTFLoader 解析报错，或 canvas 取不到 WebGL 上下文
- **THEN** 同样回落小满并记 warn 日志

#### Scenario: 回落后其他能力不受影响

- **WHEN** 已回落到小满
- **THEN** 气泡、贴边收起、提醒、设置页切换形象全部照旧可用

### Requirement: 渲染节流与恢复

3D 渲染 MUST 按窗口可见性与焦点状态节流，MUST NOT 在窗口不可见时继续渲染。

#### Scenario: 窗口隐藏时不渲染

- **WHEN** 窗口不可见（`document.hidden`）
- **THEN** 不推进渲染帧，不产生渲染调用

#### Scenario: 可见但失焦时降到 30fps

- **WHEN** 窗口可见且 `document.hasFocus()` 为 false（宠物窗口的常态）
- **THEN** 渲染频率上限为 30fps

#### Scenario: 长时间挂起恢复后不跳帧

- **WHEN** 帧间隔超过 100ms（隐藏恢复或系统休眠）
- **THEN** 动画时间按 100ms 上限推进，姿态不瞬移

### Requirement: 设置页卡片墙支持 3D 猫

卡片墙 MUST 为 `kind = model` 的包显示随资产发布的静态缩略图 PNG，
MUST NOT 为显示缩略图而初始化 WebGL 上下文。

#### Scenario: 3D 猫卡片显示静态缩略图

- **WHEN** 打开设置页卡片墙
- **THEN** `builtin-cat` 卡片显示静态 PNG 缩略图，页面不创建 WebGL 上下文

#### Scenario: 缩略图取不到时卡片不消失

- **WHEN** 缩略图文件缺失
- **THEN** 卡片仍显示（占位 + 名称），整面墙不空

#### Scenario: 选中后宠物窗口切过去

- **WHEN** 在卡片墙点击 `builtin-cat` 并保存
- **THEN** 4 秒轮询内宠物窗口切到 3D 猫，无需重启应用

### Requirement: clip 清单与资产一致性护栏

GLB 的 animation 名集合与前端 clip 清单 MUST 由护栏双向校验，任一侧漂移 MUST 让 `make test` 变红。

#### Scenario: GLB 与前端清单双向一致

- **WHEN** 运行 `make test`
- **THEN** GLB 的 `animations[].name` 集合与前端 clip 清单逐项相等，多一个或少一个都失败

#### Scenario: 映射目标都在清单里

- **WHEN** 运行护栏
- **THEN** 每个 `PetAnim` 值的映射目标都是清单里的 clip 名，且待机轮换列表是清单的子集

#### Scenario: 护栏感知自己瞎了

- **WHEN** 解析不到 GLB 的 `animations` 或解析不到前端清单
- **THEN** 护栏 Fatal 并提示「写法可能已变更，请同步更新护栏解析规则」，不当作通过

### Requirement: 新增前端依赖必须登记

本变更引入的 `three` MUST 在 `deps.yaml` 登记版本与理由，并由既有依赖护栏双向校验。

#### Scenario: three 必须登记

- **WHEN** `frontend/package.json` 的 `dependencies` 含 `three`
- **THEN** `deps.yaml` 的 `frontend` 段有同名条目并写明版本与理由；缺登记、或登记了不存在的包，护栏都失败

### Requirement: 狸花加白的 3D 猫外观

内置 3D 猫（`builtin-cat`）的模型外观 MUST 收敛为「狸花加白」：浅棕底色上有**深棕虎斑纹**、
白毛分区为胸腹 / 口鼻 / 四爪、眼睛为**琥珀虹膜 + 竖瞳 + 高光**。
纹样 MUST 由**几何薄片 / 环带分件**表达，MUST NOT 引入贴图或 UV。
尺度、原点与朝向 MUST 与本变更前一致（见「模型资产结构与渲染层契约不变」）。

#### Scenario: 全身有虎斑纹，且纹样位置符合狸花特征

- **WHEN** 用生产脚本重建资产并渲染 `sit` 姿态的 384×416 缩略图
- **THEN** 图上能分辨出：额头两耳之间三道纵向深纹（M 纹）、左右脸颊各两道后掠横纹、四条腿各两道环纹、尾巴四道环纹；且这些纹样在正视图（渲染层机位 `VIEW_DIR=(0,0.14,1)`）下都可见——只在背面可见的纹样不计入本需求满足；被自身挡住的部位（如 `sit` 里的后腿内侧）用一张 3/4 视角预览图补验，不要求正视图全见

#### Scenario: 眼睛不再是「白圈眼镜」

- **WHEN** 看渲染结果的正面（含 `sit` 缩略图与 `tilt` 预览图）
- **THEN** 每只眼由内到外依次是「深色竖瞳 → 琥珀虹膜环 → 深色眼缘」，并在虹膜左上有一枚白色高光点；眼内 MUST NOT 出现白色眼球（`PetCatWhite`）材质，也没有任何一圈白色环包裹瞳孔

#### Scenario: 白毛分区成片而不是贴片与圆球

- **WHEN** 看渲染结果的正面
- **THEN** 白色区域为「口鼻（含下巴）→ 胸口上宽下窄的水滴形围兜」，两者在正面连成一片；四只爪是横向延展的扁椭圆（长宽比 ≥ 1.25）并带趾形凸起，MUST NOT 是圆球；围兜边缘与躯干之间看不出硬边的椭圆贴片轮廓

#### Scenario: 头身比例更像猫而不是玩偶

- **WHEN** 脚本打印 `sit` 姿态的包围盒与比例数据
- **THEN** 头宽 / 躯干最大宽 ∈ [0.72, 0.86]，头（含耳）高 / 总高 ∈ [0.36, 0.44]，头椭球 z 半径 / y 半径 ∈ [0.85, 1.00]（更圆），左右腮外沿各超出头球外沿 8–14mm（腮明显）；人工看图确认不再呈现「方脸 + 小腮 + 圆球爪」的玩偶比例

### Requirement: 模型资产结构与渲染层契约不变

外观与动作改造 MUST 只发生在资产生产侧：GLB 的**外部契约**（10 个 animation 名、无 skin、无贴图、
节点名 `PC_` 前缀、原点与朝向）MUST 逐条保持，**渲染层 MUST NOT 需要任何改动**。

#### Scenario: 12 个 clip 名逐字对齐

- **WHEN** 解析重建后 GLB 的 JSON chunk
- **THEN** `animations` 恰为 12 条，名字集合与 `frontend/src/lib/pet.ts` 的 `PET_MODEL_CLIPS` 逐字相等（原有 10 个 `sit` / `groom` / `tilt` / `sleep` / `stand` / `look-back` / `paw-play` / `stretch` / `crouch` / `side-sit` 一个不改，**新增 2 个 `walk` / `dangle`**），且每条时长仍在 1.5–3s（30fps 下 45–90 帧）

#### Scenario: 仍然无蒙皮、无贴图、无 UV

- **WHEN** 解析重建后 GLB 的 JSON chunk
- **THEN** 没有 `skins` 键、没有 `images` 键；所有 primitive 的 attributes 只有 `POSITION` / `NORMAL`（MUST NOT 出现 `TEXCOORD_0`）

#### Scenario: 预算在上限内

- **WHEN** 统计重建后资产
- **THEN** GLB 体积 ≤ 1.5MB、三角面总数 ≤ 16000、材质数 ≤ 6；分件节点名符合「四肢分节可屈伸」那条需求的分节命名，其余既有节点名（`PC_CatRoot` `PC_Body` `PC_Head` `PC_Tail1`…`PC_Tail3` `PC_EarL` `PC_EarR` `PC_ChestBib` `PC_Muzzle` `PC_Nose` 等）**不变**；被删掉的只有两类旧节点——眼睛那 4 个（`PC_EyeL` / `PC_EyeR` / `PC_PupilL` / `PC_PupilR`）与四肢那 4 个单刚体件（`PC_FrontLegL` / `PC_FrontLegR` / `PC_HindLegL` / `PC_HindLegR`）；新增的眼层与关节节点同样带 `PC_` 前缀，条纹薄片与环带并入所在分件的网格、不新增节点

#### Scenario: 既有护栏原样通过

- **WHEN** 运行 `go test ./internal/guard -run 'TestPetModel'`
- **THEN** 四条用例（clip 清单双向一致 / 映射闭合 / 资产存在与体积 / Go 常量路径对磁盘）全部通过，且 `internal/guard/petmodel_test.go` 相对本变更前**无 diff**

#### Scenario: 渲染层契约不变（叠加层是唯一新增）

- **WHEN** 本变更交付时对 `frontend/src/lib/pet-model.ts` 取 diff
- **THEN** 改动只有「按节点名取 `PC_Head` / `PC_EarL` / `PC_EarR` + 新增 `setGaze` / `setHover` 并做阻尼叠加」这一块；事件契约一个都不变——三类失败（`webgl` / `fetch` / `parse`）的抛出与日志文案、节流（`PET_MODEL_FPS` / `PET_MODEL_IDLE_FPS` / `PET_MODEL_MAX_DT_MS` / 隐藏不渲染）、交叉淡入 `CROSS_FADE_S`、`dispose()` 的资源释放清单、动态 `import()` 不许顶层 await（`check-entry-tla`）、`Box3` 自动 fit 全部原样；`frontend/src/lib/pet.ts` 里的 `PET_MODEL_FPS` / `PET_MODEL_IDLE_FPS` / `PET_MODEL_MAX_DT_MS` / `PET_MODEL_PIXEL_RATIO_MAX` / `PET_SETTINGS_POLL_MS` 取值不变（只允许追加新常量）

### Requirement: 每个 clip 都看得出在动

每个 clip MUST 在宠物窗口 192×208 px 的画布上肉眼可辨地动起来：每个 clip MUST 有一处幅度足够的主动作，
且 MUST 仍然是**首尾帧相同的循环**。**D19 口径修正**：用户反馈「这个猫咪不会舔毛」后，允许把 `groom` 时长从 60 改到 72 帧
并新增一个 `lick-coat`（埋头舔胸口 / 前腿毛）来达成「舔毛看得出来」；原有 12 个 clip 名与其余时长一律不动，
MUST NOT 再靠别的理由新增 clip。

#### Scenario: 每个 clip 有一处可辨的主动作

- **WHEN** 逐帧看某个 clip 的渲染结果（或对同一 clip 隔半周期截两帧对比）
- **THEN** 能指出至少一个部件在该 clip 内有 ≥ 6° 的转动或 ≥ 5mm 的位移（例如 `sit` 的头微转、`groom` 抬爪的舔爪节律、`stretch` 的翘尾、`crouch` 的蓄力下沉）；`sleep` 允许是最安静的，但其呼吸与耳朵动作仍须可辨

#### Scenario: 幅度下限由脚本自己断言（不是靠肉眼）

- **WHEN** 生产脚本对导出的 GLB 解码动画采样（BIN chunk 的 accessor）
- **THEN** 每个 clip 都满足：`PC_Head` 的旋转跨度（相对起始样本的最大角距）≥ 5°、`PC_Body` 的位移跨度 ≥ 2.6mm、左右耳至少一只旋转跨度 ≥ 5°、`PC_Tail2` 或 `PC_Tail3` 至少一节旋转跨度 ≥ 15°；任一条不成立即断言失败（肢体与爪的阈值见「四肢分节可屈伸」）

#### Scenario: 该断言「会红」

- **WHEN** 用同一段断言去跑**改造前**的 GLB（`git show HEAD:frontend/public/models/pet-cat.glb`）
- **THEN** 至少有一条断言不成立（改造前的 `sit` 头部跨度仅约 0.5°、躯干位移 2.2mm、耳朵 3°，三条都够不到阈值）——断言不是一句永远为真的空话

#### Scenario: 仍然是首尾帧相同的循环

- **WHEN** 对每个 clip 的首末样本逐通道比对（旋转按 `min(|q0−qn|, |q0+qn|)` 判等价）
- **THEN** 首末样本相等（旋转差 ≤ 1e-3、位移差 ≤ 1e-4 m），且每条曲线不是常值（不存在静帧通道）

### Requirement: 3D 资产生产脚本是唯一真相：幂等、产物同步、自检会红

`tools/blender/petcat/build_cat.py` MUST 继续是这只猫的唯一生产方式：一次重跑同时产出 GLB 与缩略图，
重跑不依赖上一次的结果，自检不通过时不得让半成品覆盖既有产物。

#### Scenario: 一次重跑同时刷新两个产物

- **WHEN** 运行 `blender --background --python tools/blender/petcat/build_cat.py`
- **THEN** `frontend/public/models/pet-cat.glb` 与 `frontend/public/models/pet-cat-thumb.png` 两个文件的修改时间都被刷新，且缩略图就是 `sit` 姿态的新外观（384×416、透明底、正交相机、猫居中不裁边）

#### Scenario: 重跑幂等

- **WHEN** 连续跑两次生产脚本
- **THEN** 两次的 `[report]` 输出里三角面数、材质数、对象数、10 条 clip 的帧范围完全一致，且第二次不残留上一次的 scene / collection / mesh / action（`bpy.data.actions` 里 `CLIP_NAMES` 的条目仍恰为 10 条）

#### Scenario: 自检覆盖本次新增的约束

- **WHEN** 读脚本的自检断言
- **THEN** 覆盖：12 条 animation 名、无 `skins`、无 `images`、无 `TEXCOORD_0`、体积 ≤ 1.5MB、三角面 ≤ 16000、材质数 ≤ 6、**12 个关节件节点名都存在**、**每 clip 的 channel 数 == 2 × 动画对象数（40）**、循环首末相等、每 clip 幅度下限（躯干侧 + 肢体侧 + 爪）、尺度 / 原点 / 朝向；且断言失败时打印可定位的具体数值（哪个 clip、哪个节点、实际多少）

#### Scenario: 自检失败不留半成品

- **WHEN** 任一断言不成立
- **THEN** 脚本以非零退出码中断、打印失败的断言与实测值，而 `frontend/public/models/` 下的两个产物仍是上一次成功构建的内容（产物先写临时文件，全部断言通过后再原子替换）

#### Scenario: 本变更不引入任何接口与错误码

- **WHEN** 审查本变更的失败面
- **THEN** 只有两类：构建期（生产脚本断言失败 → 中断、不留半成品）与运行期（沿用 `add-pet-pose-animation` D9 既有的三类 `PetModelError`：`webgl` / `fetch` / `parse`，本次未改）；本变更 MUST NOT 新增 HTTP 接口、业务错误码或用户可见的错误提示

### Requirement: 四肢分节可屈伸

内置 3D 猫的四肢 MUST 由**分节分件**组成并能屈伸：前腿 MUST 拆成「肩(上臂) → 肘(前臂) → 腕/爪」三段、
后腿 MUST 拆成「髋(大腿) → 膝(小腿) → 跗/爪」三段；每段 MUST 是独立分件、父级链式、pivot 落在关节处；
关节处 MUST 用**球形关节重叠**遮缝（球心 = 该段 pivot，转动时缝被球盖住）；
**爪 MUST 独立成件**并能在腕 / 跗处屈伸。MUST NOT 引入 `skins`（仍是分件 + 关键帧 TRS），
MUST NOT 改变 10 个 clip 的名字与时长。脚趾 MUST 只是静态几何凸起（不做独立关节），爪垫不做。

#### Scenario: 分节与命名

- **WHEN** 解析重建后 GLB 的 `nodes`
- **THEN** 12 个分节节点都在：`PC_FrontUpperL/R`、`PC_FrontForeL/R`、`PC_FrontPawL/R`、`PC_HindThighL/R`、`PC_HindShinL/R`、`PC_HindPawL/R`；前腿的父级链是 `PC_CatRoot → PC_FrontUpper* → PC_FrontFore* → PC_FrontPaw*`，后腿是 `PC_CatRoot → PC_HindThigh* → PC_HindShin* → PC_HindPaw*`；旧的 4 个单刚体节点（`PC_FrontLegL/R`、`PC_HindLegL/R`）MUST NOT 再出现；节点全部带 `PC_` 前缀

#### Scenario: 每个 clip 有一处肢体 / 爪的主动作

- **WHEN** 生产脚本对每个 clip 解码动画采样（BIN chunk 的 accessor）
- **THEN** 每个 clip 里 12 个肢体节点中至少一个的旋转跨度（相对起始样本的最大角距）≥ 10°，且至少一个爪节点（`PC_FrontPaw*` / `PC_HindPaw*`）≥ 6°；对应到画面上即每个 clip 都能指出一处肢体动作（`sit` 前爪轻换脚、`groom` 抬爪到脸 + 腕部舔爪节律、`paw-play` 前爪前扑 + wrist flick、`stretch` 前爪前伸撑趾、`crouch` 前爪抓地 + 后腿蓄力、`sleep` 收爪、`stand` 踏步预备、`tilt` / `look-back` / `side-sit` 爪部微动）

#### Scenario: 爪子相对小腿有独立转角（不是整条腿刚性旋转）

- **WHEN** 看 `groom` / `paw-play` / `stretch` / `crouch` 这几个 clip 的半周期两帧对比
- **THEN** 能看出爪在自己的关节上单独屈伸，而不是上臂 / 前臂 / 爪以同一个增量一起转：`groom` 里爪相对前臂有 ±14° 的舔爪节律，`paw-play` 里爪相对前臂的转角跨度 ≥ 20°（wrist flick ±28°），`stretch`（腕 +30°）与 `crouch`（腕 +20°）里爪保持在撑地 / 抓地角度且不随上臂同步摆动；若三段转角总是一致（整条腿像一根棍子），本需求不满足 —— 这正是「关节、手脚也不灵动」要修的东西

#### Scenario: 关节不露缝、不插地、不穿躯干

- **WHEN** 10 个 clip 全部渲出预览图，并对 `sit` / `crouch` / `sleep` 另看一张 3/4 视角
- **THEN** 关节转到姿态端点时看不出缝隙；所有 clip 的所有顶点最低点 `z ≥ −1mm`；收腿的 `crouch` / `sleep` 里爪不穿进躯干、尾不与腿交叉穿插

#### Scenario: 关节相关断言同样会红

- **WHEN** 用同一段断言去跑**改造前**的 GLB
- **THEN** 「12 个分节节点存在」与「每 clip 通道数 == 40」两条不成立（改造前只有 `PC_FrontLegL` 等 4 个单刚体件，通道数是 24），肢体与爪的幅度断言也取不到节点 —— 关节相关的断言不是永真

### Requirement: 眼神跟随光标与悬停反应

3D 猫的视线 MUST 跟随窗内及邻近光标：渲染层在每帧 `mixer.update` **之后**把偏转叠加到 `PC_Head`
（并带动 `PC_EarL/R`），偏转 MUST 被夹在 ±22°（yaw）/ ±15°（pitch）内并做阻尼平滑；
光标离开邻近半径或失焦 MUST 平滑回正，停在窗口内或邻近范围内时 MUST 持续看向光标。
macOS 侧后端 MUST 通过独立光标采样器提供邻近事件 `pet:cursor`，且采样器不可用时应静默降级为窗内跟随；
该事件 MUST 只驱动视线与悬停姿态，MUST NOT 驱动任何窗口位移。
悬停（`mouseenter`）MUST 给耳朵 / 头 / 尾尖一个在默认 0.5× 缩放下肉眼可见的姿态反应、
`mouseleave` 恢复，且 MUST NOT 打断正在进行的状态驱动 clip（不切 clip、不改 `anim`）。
叠加层 MUST 按节点名取件，缺件时 MUST 静默降级。

#### Scenario: 光标在窗内移动时头跟着看

- **WHEN** 在宠物窗口内移动鼠标
- **THEN** `PC_Head` 的 yaw / pitch 跟随光标方向变化，`|yaw| ≤ 22°`、`|pitch| ≤ 15°`，且相邻两帧之间不出现跳变（阻尼 τ ≈ 100ms）；光标移出窗口或窗口失焦后平滑回到正前方；这段时间 `anim` 与所播 clip 不因此改变

#### Scenario: 悬停有反应但不打断

- **WHEN** 触发 `mouseenter` / `mouseleave`（宠物本体），或后端 `pet:cursor` 报告光标进入 / 离开邻近半径（默认 0.5× 下 240px）
- **THEN** 耳朵竖起 14°、头抬起 8° 并伴随 ±5° 慢摆、尾尖 ±12° 慢摆（周期约 1.8s），移出后平滑恢复；头与视线朝向光标方向；当前 clip 与 `anim` MUST 不变 —— `waiting` 正播 `tilt` 时悬停不得把它切走

#### Scenario: 光标靠近只影响视线与姿态，不驱动位移

- **WHEN** `pet:cursor` 报告光标进入 / 离开邻近半径（含窗外邻近）
- **THEN** 猫抬头竖耳（悬停叠加层）并把视线转向光标，`anim` 与所播 clip 不因此改变；**宠物窗口 MUST NOT 因光标位置而移动**——上一版「光标靠近时主动跑向光标」（`PET_APPROACH_*` / `startApproach`）已按用户口径整段删除（design D14 / D17）；`check-pet-motion.mjs` 断言 `pet.ts` 不再含 `PET_APPROACH`、`Pet.vue` 不再含 `startApproach` / `canApproachNow`

#### Scenario: 缺件或非 model 形态静默降级

- **WHEN** GLB 里没有 `PC_Head` / 当前形态不是 `model` / 模型尚未就绪
- **THEN** 叠加层直接跳过，不抛错、不写 warn 刷日志；原有的渲染、clip 播放与失败三分支（`webgl` / `fetch` / `parse`）行为不变

#### Scenario: 跟随不新增渲染循环

- **WHEN** 看渲染层的 diff 与窗口隐藏 / 失焦时的行为
- **THEN** 不新增 rAF 循环（叠加写在既有 `frame()` 里、`mixer.update(dt)` 之后）；失焦 30fps / 隐藏不渲染 / `dt` 夹取三条节流原样；多次 `mousemove` 只更新目标值（不每次做矩阵更新或 scene 遍历）

### Requirement: 点击宠物 = 摸头反应（design D17）

model 形态下**点一下宠物**（零位移点击，判据沿用 `PET_CLICK_MAX_TRAVEL_PX`）MUST 触发一次「被摸头」反应：
叠加层让头低下 `PET_PETTED_HEAD_PITCH_DEG`（10°）、脑袋左右蹭 `PET_PETTED_HEAD_ROLL_DEG`（7°）慢摆、
耳朵贴平 `PET_PETTED_EAR_DEG`（12°，与悬停竖耳反号）、眼睛四层纵轴压扁 `PET_PETTED_EYE_SQUINT`（0.65）、
尾尖慢摆 `PET_PETTED_TAIL_WAG_DEG`（14°，周期 `PET_PETTED_SWAY_PERIOD_MS` = 1100ms），
持续 `PET_PETTED_MS`（1600ms）后阻尼收回；MUST NOT 切 clip、MUST NOT 改 `anim`、MUST NOT 新增 `PetAnim` 状态。
摸头期间悬停反应 MUST 被压掉（悬停项乘 `1 − petted`），避免「悬停抬头 8° + 摸头低头 10°」互相抵消。
非 model 形态（小满 / 图集 / 单图）MUST 保持原有「点击 → 挥手（`PetAnim.Waving`）」不变。
常量可见性下限 MUST 由 `check-pet-motion.mjs` 断言。

#### Scenario: 点一下猫，它低头蹭手、眯眼贴耳

- **WHEN** model 形态下零位移点击宠物（含正在小跑时点击）
- **THEN** 若正在小跑先停步回 `sit`；随后头低下 10° 并 ±7° 慢摆、耳朵贴平 12°、眼睛四层纵轴压到 35%、尾尖 ±14° 慢摆（周期 1.1s），1600ms 后回到原姿态；期间 `currentClip` 与 `anim` 都没被改动（`idle` 仍是 `sit` / `waiting` 仍是 `tilt`），日志出现「宠物被摸头」

#### Scenario: 连点重置计时，换形象收尾

- **WHEN** 摸头反应进行中再次点击 / 切换或释放 3D 模型
- **THEN** 再次点击重置 1600ms 计时而不是叠加时长；`disposeModel` 清掉摸头计时器，换形象后不再对旧句柄调用 `setPetted`

#### Scenario: 非 model 形态不受影响

- **WHEN** 小满 / 图集包 / 单图包形态下点击宠物
- **THEN** 仍走 `setAnim(PetAnim.Waving, PET_WAVE_MS)`（`paw-play` / 挥手），`PetAnim.Waving` 仍是可达状态（`petmodel_test.go` 的可达集合与轮换池断言原样通过、该测试文件零 diff）

### Requirement: 待机行为调度（替换机械轮换）

待机 MUST 改为「以 `sit` 为基准 + 加权不重复的待机 clip + 各自随机停留时长」的调度，
MUST NOT 继续「固定 12 秒随机挑一个」。权重与停留时长区间 MUST 是 `frontend/src/lib/pet.ts`
里的常量（单一真相），选片与时长计算 MUST 是纯函数并被单测覆盖。
非 `idle` 状态 MUST 立即切对应 clip 并停表；回到 `idle` MUST 先回 `sit` 再重新计时。
暂停期间 MUST 选 `sleep`——**D18 口径修正**：暂停取 `petPaused = paused && pauseReason !== 'fullscreen'`
（`lock` / `meeting` / `focus` / `calendar` / `idle` / `presentation`），**全屏 `fullscreen` MUST NOT 暂停宠物**：
工作时开着全屏应用，系统提醒仍由 Go 抑制，但宠物照常调度 / 小跑 / 不弹「检测到全屏应用，我先不打扰」气泡。
**MUST NOT 新增 `PetAnim` 状态**。

#### Scenario: 加权不重复

- **WHEN** 连续调度多轮
- **THEN** 相邻两个待机 clip 不相同；权重按 `groom` 3 / `lick-coat` 3 / `look-back` 3 / `crouch` 2 / `stand` 2 / `sleep` 1 / `walk` 4（`walk` 提到 4：用户要「工作的时候猫在桌面自己玩」，约 1/4 的待机段是小跑，折合约每 40–60 秒跑一次）；命中率与权重同序、权重为 0 的 clip 永不选中；`frontend/scripts/check-pet-motion.mjs` 用纯函数断言「权重归一 / 不重复 / 权重 0 不选中」并随 `npm run build` 与 `make lint` 跑

#### Scenario: 每个 clip 的停留时长各不相同且随机

- **WHEN** 播到某个待机 clip
- **THEN** 停留时长落在该 clip 的常量区间内随机取值（`sleep` 最长、`stand` 最短），`sit` 基准段另有独立区间；时长只来自 `pet.ts` 常量，不在 `Pet.vue` 里写死数字；`walk` 例外——它的调度区间（3100–8500ms）只当**兜底上限**用（Pet.vue 取 `maxMs`，不是随机值），正常路径由跑满 4 段自己收尾，防止随机到 3s 把四次段长抽满的小跑半路掐断

#### Scenario: 非 idle 立即切，回 idle 先回 sit 再计时

- **WHEN** 进入 `waiting` / `waving` / `jumping` 或任一非 `idle` 状态
- **THEN** 立刻切到对应 clip 且待机调度停表；回到 `idle` 时先切 `sit`，再重新起一轮计时

#### Scenario: 暂停时不打扰

- **WHEN** `petPaused` 为真（`paused` 为真且 `pauseReason !== 'fullscreen'`）
- **THEN** 待机段选 `sleep` 并停更久、小跑被闸门拦住、气泡显示「我先不打扰」；恢复后回到正常调度

#### Scenario: 全屏应用不暂停宠物（D18）

- **WHEN** `GetPauseState` 返回 `paused=true, reason='fullscreen'`（用户全屏工作）
- **THEN** 宠物照常按调度表换待机 clip、照常小跑、照常舔毛；**不显示**「检测到全屏应用，我先不打扰」气泡；
  `watch` 的是 `petPaused`，进出全屏不打断正在进行的 clip；Go 侧提醒抑制保持不变；`check-pet-motion.mjs` 的 5 条 D18 断言通过

#### Scenario: 不新增 anim 状态

- **WHEN** 看 `Pet.vue` 与 `PET_ANIM_CLIP` 的 diff
- **THEN** 没有新增 `PetAnim` 值、没有新增 `setAnim(PetAnim.X)` 调用（新行为走 clip 覆盖层）；`internal/guard/petmodel_test.go` 的映射闭合用例原样通过且文件零 diff

### Requirement: 窗口级行为：自主小跑与拖拽体态

在满足前提时宠物 MUST 在**当前位置附近左右折返小跑**（用户口径「猫咪左右跑，我在工作的时候猫咪会直接在桌面自己玩」）；拖拽时 MUST 换成被拎起的体态。
小跑 MUST 只在「`idle` + 未拖拽 + 未贴边收起 + 未扩窗 + 未暂停 + 窗口可见」时发生——**MUST NOT 要求宠物窗口聚焦**
（用户工作时焦点在别的应用里，旧版把 `focused` 写进前置等于「一认真干活它就不动了」）。
一次小跑 MUST 跑 `PET_RUN_LEGS`（4，偶数）段：每段距离在 `PET_RUN_LEG_MIN_PX`–`PET_RUN_LEG_MAX_PX`（70–180px）内独立随机，
以 `PET_RUN_SPEED_PX_S`（90px/s）水平移动并播 `walk` clip（`timeScale = PET_RUN_CLIP_TIME_SCALE`，2×）；
每段结束（跑满距离**或撞到边距**）MUST 掉头跑下一段，段数用完 MUST 停步回 `sit` 并重起待机计时。
位移 MUST 夹在**当前屏幕的 WorkArea** 内并保留至少 `PET_WALK_EDGE_MARGIN_PX`（48）的边距
——该边距 MUST 大于 Go 侧 `petDockThresholdPx`（24），否则停边时会被贴边监视器判成"用户拖到边上"而收起。
小跑 MUST NOT 破坏贴边 dock、气泡扩窗与拖拽命中；MUST NOT 出现由光标驱动的位移（见「点击宠物 = 摸头反应」与 D17）。

#### Scenario: 左右折返小跑

- **WHEN** `idle` 且前提都满足、调度选中 `walk`
- **THEN** 朝随机一侧以 90px/s 跑第一段（70–180px，`walk` clip 2× 倍速），跑满或撞到 48px 边距带即掉头跑下一段，共 4 段（左→右→左→右，结束在出发点附近）；段数用完停步、切回 `sit`、重新起待机计时；日志出现「宠物自主小跑开始」（含 `dir` / `legs`）

#### Scenario: 工作时（窗口失焦）也在桌面自己玩

- **WHEN** 用户切到别的应用工作、宠物窗口未聚焦，但 `idle` 且未贴边 / 未扩气泡 / 未暂停 / 可见
- **THEN** 待机调度照常轮换（groom / look-back / crouch / stand / sleep / walk），选中 `walk` 时照常小跑；`canWalkNow()` MUST NOT 含 `focused` 条件（`check-pet-motion.mjs` 不依赖它，由 spec 与代码注释约束）

#### Scenario: 不该跑就不跑

- **WHEN** 已贴边收起（dock 的 side 非空）/ 气泡已扩窗 / 已暂停（lock/meeting/fullscreen/focus/calendar/idle）/ 窗口隐藏 / 正在拖拽
- **THEN** 不进入小跑；调度选片时 `walk` 直接被排除在候选之外

#### Scenario: 小跑不会被贴边收走

- **WHEN** 小跑结束、窗口停在靠近屏幕边缘的位置
- **THEN** 窗口矩形与 WorkArea 四边的距离 ≥ `PET_WALK_EDGE_MARGIN_PX`(48) > `petDockThresholdPx`(24)，贴边监视器判定"未贴边"、不收起；护栏 `internal/guard/petwalk_test.go` 断言这个大小关系（任一常量改动都会红），纯函数单测覆盖「夹取」与「到边停」，脚本断言四条小跑常量（速度 60–200、段长 40–240 且 max>min、段数为 2–8 的偶数、倍率 1.5–3.5×）

#### Scenario: 拖拽时是 dangle

- **WHEN** 在宠物上按下并拖动（原生 `--wails-draggable` 与 `PET_JS_DRAG_FALLBACK` 两条通道都算）
- **THEN** 渲染切到 `dangle`（被拎起、四肢下垂轻晃），且待机调度与小跑都让位（覆盖层优先）；按下后窗口位置稳定下来（或松开）MUST 回到 `resolveClip(anim)`（`idle` 即 `sit`）；只点不拖不进入 `dangle`（落成一次摸头，见 D17）

### Requirement: 新增 clip 与前端常量同步

`walk` / `dangle` MUST 同时落进 GLB、`PET_MODEL_CLIPS`、`PET_ANIM_CLIP` 与护栏的双向比对；
`PetAnim.Running` / `RunningRight` / `RunningLeft` 的预置映射 MUST 指向 `walk`（不再回落 `sit`）；
待机池 `PET_MODEL_IDLE_CLIPS` MUST 含 `walk`，且仍 MUST NOT 含被**可达**状态占用的 clip。

#### Scenario: 12 条 clip 双向一致

- **WHEN** 运行 `go test ./internal/guard -run TestPetModel`
- **THEN** GLB 的 `animations[].name` 与 `PET_MODEL_CLIPS` 双向相等（各 13 条，含 `walk` / `dangle` / D19 加的 `lick-coat`）；少一个或多一个都红

#### Scenario: 映射与待机池闭合

- **WHEN** 读 `PET_ANIM_CLIP` 与 `PET_MODEL_IDLE_CLIPS`
- **THEN** `Running` / `RunningRight` / `RunningLeft` 都映射到 `walk` 且 `walk` ∈ `PET_MODEL_CLIPS`；待机池含 `walk`、`groom`、`lick-coat` 且不含被可达状态（`idle` / `waving` / `waiting` / `jumping`）占用的 clip；`TestPetModelAnimClipMappingClosed` 原样通过

#### Scenario: 加了两个 clip 之后预算仍守得住

- **WHEN** 统计重建后资产
- **THEN** GLB ≤ 1.5MB、三角面 ≤ 16000、材质 ≤ 6、无 `skins` / 无 `images` / 无 `TEXCOORD_0`；13 个 clip 的每 clip 通道数都仍是 `2 × 动画对象数`（40）；时长都仍在 45–90 帧之间

### Requirement: 侧身姿态——走动朝跑动方向、伸懒腰侧身（design D20）

用户口径（D20）：走路时**脚要在屏幕上左右迈**而不是朝镜头前后踏；**伸懒腰要看得到身体**。
因此 3D 模型 MUST 能整只绕竖轴转身：`walk` 期间朝向 `walkDir`（±90°），掉头跟着转，停下回正面（0°）；
`stretch` 显示时侧身（+90°）；其余 clip 一律正面朝用户。转身 MUST 带阻尼（τ = `PET_WALK_TURN_TAU_MS`），
**MUST NOT** 瞬移翻转；正交视锥 MUST 容得下侧身时的身长（不裁边）；**MUST NOT** 改 GLB / `build_cat.py` / 新增 `PetAnim`。

#### Scenario: 小跑时侧身迈步

- **WHEN** 自主小跑开始 / 掉头 / 结束（`startWalk` / `stepWalk` / `stopWalk`）
- **THEN** 整只猫绕竖轴转向 `walkDir × 90°`（右 +90°、左 −90°），腿的前后摆动在屏幕上呈左右迈步；掉头 180° 经后侧转过去；停下阻尼转回 0° 正面；`PET_WALK_TURN_DEG = 90`、`PET_WALK_TURN_TAU_MS = 180`

#### Scenario: 伸懒腰看得到身体

- **WHEN** `switchToClip('stretch')`（`PetAnim.Jumping` / 庆祝触发伸懒腰）
- **THEN** `modelHandle.setFacing(1)` 侧身朝右显示；切到其他 clip（走除外）时 `setFacing(0)` 回正面；`check-pet-motion.mjs` 钉住 `if (clip === 'stretch') modelHandle.setFacing(1)`

#### Scenario: 侧身不被裁边

- **WHEN** 模型加载时计算正交视锥
- **THEN** fit 用的包围盒并入「绕 Y 转 90° 后」的包围盒再算视锥，侧身时鼻尖 / 尾尖都在画面内

### Requirement: 侧身走路要看得到细长猫身、步态不笨（design D21）

用户口径（D21）：侧身走时要看出**细长的猫身**（不是圆球加小短腿），步幅要**自然不笨拙**。
因此 3D 模型的躯干椭球 MUST 是细长形：下腹 `BODY_LOWER_RADII` ry ≤ 0.048、rz ≥ 0.080；上胸 `BODY_UPPER_RADII`
ry ≤ 0.038、rz ≥ 0.056；rx MUST 不变（保持头宽 / 躯干宽等比例断言）。`walk` 的步幅 MUST 够大：肩摆 ≥ 28°、髋摆 ≥ 20°；
`walk` / `stand` MUST 带落地补偿（`WALK_LIFT` / `STAND_LIFT`）使爪底贴地。**MUST NOT** 改 clip 名 / 帧数 / 通道数（40），
**MUST NOT** 让任一关节越出 D10。

#### Scenario: 侧身轮廓是长条猫而不是球

- **WHEN** `build_cat.py` 重建并经 `check-pet-motion.mjs`
- **THEN** 躯干下腹 (0.064, 0.046, 0.082)、上胸 (0.048, 0.036, 0.058)、长厚比 rz/ry ≥ 1.7；侧身（Body rot 80°）预览呈长条猫身 + 头在前 + 四腿可见；`BUILD_OK` 且 bbox / 比例 / 幅度断言全过

#### Scenario: 步幅够大且脚贴地

- **WHEN** 播放 `walk`（48 帧 2 个步态周期）
- **THEN** `ACTIVE["walk"]` 肩 ±32°、髋 −58±22°、Body 起伏 ±4.5mm；`[amp]` walk limb ≥ 30°、Body ≥ 8mm；实测网格最低点 stand ≈ 0.0000、walk ≥ −3mm；D10 关节范围核对通过

### Requirement: 舔毛两式都看得出来（design D19）

用户口径「两种都要」：**`groom` 抬爪舔爪洗脸**与**`lick-coat` 埋头舔胸口 / 前腿毛** MUST 都在 GLB 里、
都在待机调度表里且权重同量级（≥3），待机时轮流出现。两条都 MUST 在 45–90 帧内、首末帧相等、关节在 D10 范围内。

#### Scenario: `groom` 舔爪洗脸看得出在舔

- **WHEN** 对 `groom` 取相隔半周期的两帧对比（或看真机）
- **THEN** 右前爪抬到嘴前贴脸、头埋向爪；头绕 X ±8.5° 跟着舔的节拍点头、腕 ±15° 同频（5 次 / 2.4s ≈ 2.1Hz），`[amp]` 实测 Head ≥13°、肢体 ≥10°、爪 ≥6°

#### Scenario: `lick-coat` 埋头舔毛看得出在舔

- **WHEN** 对 `lick-coat` 取相隔半周期的两帧对比（或看真机）
- **THEN** 坐着把头埋低（pitch 40° + 侧倾 14° + 转向右侧 32°）凑到胸口 / 右前腿，鼻子挨着胸口；头绕 X ±9° + 绕 Z ±4° 的舔毛节拍（4 次 / 1.7Hz），前爪交替轻踩；`[amp]` 实测 Head ≥13°、肢体 ≥10°、爪 ≥6°、Body ≥2.6mm、Ear ≥5°、Tail ≥15°

#### Scenario: 待机里两种舔毛轮流出现

- **WHEN** 读 `PET_MODEL_IDLE_SCHEDULE` 与 `PET_MODEL_IDLE_CLIPS`
- **THEN** 两者都含 `groom` 与 `lick-coat`，权重各 3、区间 4000–6000ms；`PET_MODEL_CLIPS` 含 `lick-coat`；`check-pet-motion.mjs` 的 7 条 D19 断言通过
