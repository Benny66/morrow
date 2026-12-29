# design — 宠物 3D 实时渲染（add-pet-pose-animation）

> 读这份文档的人拿不到需求讨论的上下文。所有取舍的理由都写在决策里，
> 所有"不要做"的事写在 Non-Goals 与「不要动的文件」里。
> **推断，待确认**：本文标了「推断，待确认」的条目来自本轮推断而非用户明说，
> 实现时按此执行，但对外表述不得写成既定事实。

## Context

### 现状（读过的代码与它们的结论）

| 位置 | 事实 | 对本设计的约束 |
|---|---|---|
| `internal/service/pet.go` | 三种形态 `PetKindBuiltin/Sprite/Image`，`source` 与 `kind` 正交（`pet-from-photo` D1）；`PetPack` 已带 `Kind`/`Slots`/`Motion` | 加第四种形态走同一套：`PetKindModel` + `PetPack` 加字段，**不新增 source** |
| 同上 | `GetPetImage` 把图片读成 base64 data URI，上限 8MB；内置 ID（`config.DefaultPetPackID`）被 5 处当"保留字"判定 | 模型不走 data URI（见 D4）；保留字判定必须从「一个 ID」升级为「一组 ID」（见 D3） |
| `frontend/src/lib/pet.ts` | 形态/槽位/动效参数的前端镜像，`parity_test.go` 按 `PetKind*` 前缀双向校验 | 新增 `PetKindModel` 与 `PetKind.Model` 后护栏**自动覆盖，不必改护栏代码** |
| `frontend/src/views/Pet.vue` | `mode`（builtin/sprite/image）靠 `v-if` 三分支；`.pet__art` 尺寸 = `FRAME_W×FRAME_H×scale`（192×208×scale），整块是拖拽区；`setAnim()` 是 anim 的唯一写入口（4 个调用点 + `applyPending`）；`focused` 已有 focus/blur 监听；4 秒轮询 `pollSettings` | 加第四分支即可；`setAnim` 是唯一收口，**不要**在 5 个调用点各加一次联动 |
| 同上 | 画布/图片/SVG 全部 `pointer-events: none`，命中必须落在 `.pet__art` 上（wails 原生拖拽的前提） | 3D 画布同样 `pointer-events: none` |
| `pet_window.go` | 窗口 240×380（scale 1.0），透明 + 无边框 + 置顶；`petWindowSize` 与前端几何耦合 | **不动** |
| `internal/config/config.go` | `DefaultPetPackID = "builtin"`；`PetPackID` 为空时回落它 | 默认 ID 变更即"开箱默认"，见 D3 |
| `main.go` | `//go:embed all:frontend/dist` 嵌前端产物，经内置 asset server 提供 | 静态资产放 `frontend/public/` 即可随包发布，**打包链路零改动**（见 D4） |
| `frontend/eslint.config.js` | 禁 `#rrggbb` 文本、渲染层禁 import node 能力 | WebGL 光照用 `0xffffff` 数值常量（不被 hex 规则命中），模型颜色来自 GLB |
| `openspec/changes/pet-from-photo/design.md` | D3 已写明单图形态的 L1 天花板（只有整体变换）、D9 窗口几何不动、D11 芽只在 SVG 里有表达 | 本变更正是**拆掉 L1 天花板**：3D 能真表达姿态；D9/D11 继续成立 |

### 运行时真正会出现的 anim

`Pet.vue` 里 `setAnim()` 的调用点只有 4 处：`Idle`（待处理清空）、`Waiting`（有待处理 / 久坐待办）、
`Jumping`（庆祝，1600ms）、`Waving`（零位移点击，900ms）。
`Running`/`RunningRight`/`RunningLeft`/`Review`/`Failed` **当前没有任何代码会写进 `anim`**
（只在 `PET_ANIM_ROW` 与徽记 switch 里出现）。
→ 设计按"4 个可达状态必须做 clip，其余状态预置映射但不在验收范围"处理（见 D7、开放问题 Q3）。

## Goals / Non-Goals

**Goals**

1. 开箱就是这只 3D 猫，用 WebGL 实时渲染，透明背景、贴边 dock / 气泡 / 拖拽全部照旧。
2. 10 个动作 clip 与 10 张参考图一一对应；`anim` 状态机驱动 + 待机每 12 秒随机轮换。
3. 任何失败（资产 404、解析失败、无 WebGL、缺 clip）都不白屏、不静默。
4. 资产可复现（脚本入库）、可校验（护栏）、体积有界（≤1.5MB）。
5. 老包、老配置、老通道零回归。

**Non-Goals（明确不做，做了就是超配）**

1. **不做骨骼蒙皮（skinning）**：分件层级 + 关键帧 TRS 足够表达这 10 个姿态（见 D5）。
2. **不做贴图**：GLB 内无 `images`，狸花纹 v1 不做（见 D5、开放问题 Q5）。
3. **不做 Draco / KTX2 压缩**（见 D11）。
4. **不支持用户导入 model 包**：`ImportPetPack` / `ImportPetImage` 仍只收图集与单图；
   `kind = model` 在 v1 **只有内置那一个包**。导入管线一行不动。
5. **不给 model 加 `slots`**（`idle/happy/blink` 是 image 形态的概念，不要复用）。
6. **不改窗口几何**（240×380 / 192×208 / `PET_DOCK_PEEK_PX`）。
7. **不做左右镜像**来表达 `running-left`/`running-right`（那两个状态当前不可达，见 D7）。
8. **不做配置迁移**（老用户的 `pet_pack_id: "builtin"` 保持是小满，见 D3）。
9. **3D 形态没有「芽」与成长档位**（与 `pet-from-photo` D11 同一取舍：判定逻辑仍在 Go，只是没有可视载体）。

## Decisions

### D1 真 3D 实时渲染：GLB + three.js（已定口径）

**选**：Blender 建模 + 动画 → GLB → 前端 `three.js` 实时渲染。
**备选与否决**：
- *渲染成多张 PNG 多姿态图*：那是"幻灯片"。姿态之间没有过渡（坐→站会瞬移）、每个姿态无法各自
  呼吸/摇尾、10 个姿态 × 8 帧的图集成本高于一次建模，且与 `image` 形态的槽位方案重复造轮子。
  用户已明确否决这条。
- *CSS 3D transform（perspective + rotateY）*：只能整体转，做不出"抬爪""蜷睡"这种**局部**姿态变化。

### D2 新增第四种 `kind = "model"`，不动 `source`

延续 `pet-from-photo` D1：`kind` 回答"怎么画"，`source` 回答"包从哪来"，两者正交。
**备选与否决**：
- *塞进 `sprite` 形态（把 10 个 clip 画成 10 行图集）*：图集是 8 列定宽、每行 8 帧的静态图，
  3D 渲染出来的帧序列既不会比实时渲染更小，也丢掉了"任意姿态可插值"这个唯一的真收益。
- *新增 `source = "model"`*：`source` 的取值是"内置 / Codex / 导入"，`model` 既不回答来源也不与它们互斥
  （将来 Codex 生态真出 GLB 包，就是 `source=codex + kind=model`）。把形态塞进来源，
  这两件事就再也没法同时表达——这正是 D1 当初把两者分开的原因。
- *`kind` 缺失时的归一*：**保持** `normalizePetKind` 的既有兜底（未知一律 `sprite`）。
  不要因为新增了 model 就把未知值归到 model——那会让一个没有 GLB 的包渲染成空白。

### D3 两个内置包：`builtin-cat`（默认）+ `builtin`（小满）

```
config.DefaultPetPackID = "builtin-cat"   // 3D 猫，kind=model，全新安装的默认
config.SproutPetPackID  = "builtin"       // 小满，kind=builtin（程序化 SVG）
service.isBuiltinPackID(id)               // 上面两个都算保留字
```

- `ListPetPacks` 前两项固定为 `builtin-cat`、`builtin`（顺序不随 map 遍历变化）。
- `GetPetPack` 按 `isBuiltinPackID` 分发到两个内置包（**不要**再写 `id == config.DefaultPetPackID`）。
- 5 处 `== config.DefaultPetPackID` 的判定全部换成 `isBuiltinPackID(id)`：
  `GetPetPack`（分发）、`readPetPack`（同名跳过）、`ImportPetPack`（追加 `-imported`）、
  `ImportPetImage`（同上）、`GetPetImage`（拒绝并给准确文案）。
- **不做配置迁移**：老配置 `pet_pack_id: "builtin"` 继续是小满。
  理由：无法区分"用户显式选了小满"和"用户从没动过（当时默认就是它）"——猜错的代价是
  把用户主动选的形象换掉，比"老用户要多点一下"更糟。设置页卡片墙把 3D 猫放第一位即可。

**备选与否决**：*把 `builtin` 改义为 3D 猫、小满改叫 `builtin-sprout`*。
否决理由：`builtin` 一词会同时表示"3D 猫这个包"和"`kind=builtin` 程序化绘制这个形态"，
ID 与 kind 语义脱钩；读代码的人看到 `pack_id="builtin"` + `kind="model"` 必然要停下来查一遍。
（这个方案唯一的优点是不动 `DefaultPetPackID`，但代价是长期的可读性。）

### D4 资产放 `frontend/public/models/`，路径由 Go 下发

```
frontend/public/models/pet-cat.glb         # 10 个 clip，无贴图无 skin，目标 ≤1.5MB
frontend/public/models/pet-cat-thumb.png   # 卡片墙缩略图，384×416 透明底
```

Go 侧常量（单一真相，**前端不硬编码路径**）：

```go
petModelAssetPath = "models/pet-cat.glb"
petModelThumbPath = "models/pet-cat-thumb.png"
```

`PetPack` 新增 `ModelPath` / `ModelThumbPath`（`json:"model_path"` / `"model_thumb_path"`，
`omitempty`），只有 `builtin-cat` 会带值。前端：

```ts
const url = new URL(pack.model_path, document.baseURI).href   // 不要字符串拼接
```

**为什么不用 Go embed + base64 data URI（与 `GetPetImage` 同一条通道）**：
- 8MB 上限的 base64 通道是**为用户导入的磁盘包**准备的（`pet.json` 里的相对路径 + 防目录穿越）。
  模型是随应用发布的静态资产，走 HTTP 静态服务才是它的自然通道；
- base64 有 33% 膨胀（1.5MB → 2MB 字符串过 JSON IPC），且浏览器**无法缓存**——
  每次进设置页、每次切形象都要重传一遍；
- `//go:embed all:frontend/dist` 已经把 `frontend/public/` 的产物嵌进二进制，
  走 asset server 等于零新增打包步骤；dev 态由 vite 的 `publicDir`（默认 `public/`）提供，同样零配置。

**代价与兜底**：Go 无法在运行时便宜地确认资产存在（dev 态 embed 是旧的），
所以 **Go 不校验文件存在**——缺资产的症状由三处兜住：
① 前端 fetch 失败 → 回落小满 + warn 日志；② 护栏断言两个文件在 `frontend/public/` 下存在；
③ `make smoke-pet` 断言 `app.log` 里有「3D 模型已就绪」且**没有**回退日志。

### D5 建模：分件层级 + 关键帧 TRS，无 skin、无贴图

- **隔离**（照 `blender-operation` 技能「操作 5」的三原则，MCP 会话里 Blender GUI 可能开着用户自己的工程）：
  新建独立场景 `PetCat` + 专属集合 `PetCat`，对象全部 link 进该集合；
  **禁止** `read_factory_settings`、`select_all`、全局删灯。
- **造型**：基元 + 细分（椭球躯干、球头、锥耳、胶囊四肢、分 3 段的尾巴、白色胸腹/口鼻块）。
  面数预算 ≤ 8000 三角。**参考** `/tmp/petcat/build_cat.py`（本轮已在 Blender 里跑通的造型脚本，
  只读参考，不入库、不作为路径依赖），入库脚本重写在 `tools/blender/petcat/build_cat.py`。
- **朝向与原点**：Blender 里猫头朝 **−Y**（导出 `export_yup=True` 后即 glTF 的 **+Z**，
  three.js 默认相机在 +Z，正面朝相机）；**世界原点放在脚底中心**（四爪着地平面 z=0），
  这样前端把 `Box3` 的 `min.y` 对齐到 0 就是"站在地上"。
- **为什么不用 Armature + 蒙皮**：这 10 个姿态的变化集中在头/耳/尾/四肢的**旋转**，
  分件刚性完全够；蒙皮要写权重（脚本里最难写对、最难自查的部分）、GLB 多出 skin/inverseBindMatrices、
  运行时多一条 skinning 通道。分件的接缝靠**重叠几何**遮住——本仓已有同一套路数的先例
  （`Pet.vue` 里"手臂画在身体之前，关节被身体盖住，只露出袖口那一截"）。
  备选：*Armature + 自动权重* → 否决（成本/收益不成立）；若某天要"弯背""伸懒腰"的柔体形变，
  再单独评估，不影响本设计的分件结构。
- **为什么不做贴图**：GLB 里每张图都会内嵌进二进制（体积与解码时间双涨）；
  狸花纹 v1 用**纯色分色**（狸花棕 / 白 / 粉鼻）表达"狸花加白"的辨识度。
  若真需要条纹，优先走**顶点色**（`COLOR_0`，`export_vertex_color="ACTIVE"`，零贴图零体积）
  而不是贴图——列为开放问题 Q5。

### D6 clip 清单与命名：10 个 clip = 10 张参考图

**命名规范**：kebab-case、语义即姿态、全部小写。**clip 名 = Blender Action 名 = GLB `animations[].name`**
（`export_animation_mode="ACTIONS"` 下三者天然一致，这是整条链路的接缝，必须写死）。

| # | 参考图姿态 | clip 名 | 主要用途 |
|---|---|---|---|
| 1 | 坐正 | `sit` | `idle` 的映射目标（默认待机），也是缺 clip 的回落目标 |
| 2 | 坐姿抬爪（舔爪/洗脸） | `groom` | 待机轮换 |
| 3 | 歪头坐 | `tilt` | `waiting` 的映射目标 |
| 4 | 蜷睡 | `sleep` | 待机轮换；`failed` 的映射目标（预置） |
| 5 | 站立 | `stand` | 待机轮换 |
| 6 | 侧身回头坐 | `look-back` | 待机轮换 |
| 7 | 抬爪扑玩 | `paw-play` | `waving` 的映射目标 |
| 8 | 伸懒腰（前伸/翘尾） | `stretch` | `jumping` 的映射目标 |
| 9 | 低伏准备扑 | `crouch` | 待机轮换；`review` 的映射目标（预置） |
| 10 | 侧坐（回头） | `side-sit` | 待机轮换 |

**动画做法**：每个 Action 只对分件节点的 `rotation_euler` / `location` 打关键帧；
**首尾帧相同**（可无缝循环）；30fps、时长 1.5–3s（45–90 帧）；`action.use_fake_user = True`（否则保存/切换后会被回收）。
动作内容要"像在呼吸"：每个 clip 都带尾尖/耳朵的微幅循环，不要做成静帧。

**导出参数**（照技能「操作 5.2」的 collection 过滤，避免把用户场景里的对象一起导出去）：

```python
bpy.ops.export_scene.gltf(
    filepath=GLB, export_format="GLB",
    collection="PetCat", use_selection=False,
    export_yup=True, export_apply=True,
    export_animations=True, export_animation_mode="ACTIONS",
    export_optimize_animation_size=True,
    export_skins=False, export_texcoords=False, export_normals=True,
    export_materials="EXPORT", export_vertex_color="NONE",
)
```

导出后**立刻解析 GLB 的 JSON chunk** 核对：`animations` 恰为 10 个、名字与上表逐字相等、
`skins` 为空、`images` 不存在、文件 ≤1.5MB。这条核对与护栏（D14）是同一份数据的两道防线。

### D7 `anim → clip` 映射表放前端 `lib/pet.ts`，缺 clip 回落 `sit`

单一真相的归属：**clip 名的真相在 GLB**（Blender 产出），前端持有"状态 → clip"的映射与清单，
护栏把两者绑在一起（D14）。Go 完全不参与（它既不知道 clip，也不该知道）。

```ts
export const PET_MODEL_CLIPS = ['sit','groom','tilt','sleep','stand','look-back','paw-play','stretch','crouch','side-sit'] as const
export const PET_MODEL_IDLE_CLIP = 'sit'
export const PET_ANIM_CLIP: Record<PetAnimValue, string> = {
  idle: 'sit', waving: 'paw-play', waiting: 'tilt', jumping: 'stretch',
  running: 'sit', 'running-right': 'sit', 'running-left': 'sit',
  review: 'crouch', failed: 'sleep',
}
```

解析规则（**一处实现**，放 `lib/pet-model.ts` 或 `Pet.vue` 的单个函数里，不要在模板里散开）：

```
resolveClip(anim, available):
  want = PET_ANIM_CLIP[anim] ?? PET_MODEL_IDLE_CLIP
  if available.has(want)        → { clip: want,  missing: false }
  if available.has('sit')       → { clip: 'sit', missing: true  }   // 回落 + 记 warn + 出徽记
  else                          → null                              // 一个 clip 都没有 → 资产不可用
```

- `running*` 映射到 `sit` 是**回落**而非专属姿态：站立/行走需要步态循环，10 张参考图里没有，
  且这三个状态当前不可达（见 Context）。这是"缺 clip 回落 idle"规则在真实数据上的第一个用例。
- `review`/`failed` 的映射是**预置**（对应 `crouch`/`sleep`，两个 clip 本来就在清单里），
  当前不可达，不进验收（开放问题 Q3）。

### D8 待机轮换：6 个纯待机 clip、12 秒、不重复、非 idle 不计时

```ts
export const PET_MODEL_IDLE_CLIPS = ['groom','sleep','stand','look-back','crouch','side-sit']
export const PET_MODEL_IDLE_SWAP_MS = 12000
```

- 轮换池**排除** `sit`/`paw-play`/`tilt`/`stretch`：它们被 4 个可达状态占用，
  轮换选中它们会与状态驱动打架（`waiting` 正在播 `tilt` 时"轮换到 `tilt`"看起来像卡住）。
- 12 秒的选法：一个呼吸循环约 2–3s，12s ≈ 4–6 个循环——够看清"它在待机"，
  又不至于每两秒换一次像抽卡。
- 计时器只在 `anim === idle` 且模型就绪时存在；`setAnim` 切到非 idle **立即** `clearTimeout`；
  回到 `idle` 先播 `sit` 再重新计时（不是从上次的剩余时间继续）。
- 挑下一个时排除当前 clip（`available` 与 `current` 都在手上，一次 `filter` 就够，不要用 while 重试）。

### D9 渲染层隔离在 `lib/pet-model.ts`，`Pet.vue` 用动态 import

```ts
// frontend/src/lib/pet-model.ts —— 对 Pet.vue 只暴露这三个方法
export interface PetModelHandle {
  readonly clips: string[]                       // 从 GLB 读到的动画名
  setClip(name: string): void                    // 交叉淡入切换
  setFocused(focused: boolean): void             // 由 Pet.vue 的 focused 传入
  dispose(): void
}
export async function createPetModel(opts: {
  canvas: HTMLCanvasElement; url: string
}): Promise<PetModelHandle>
```

- **动态 import**（`const { createPetModel } = await import('../lib/pet-model')`，写在函数里）：
  切回小满/图集包的用户完全不用下载和解析 three（约 600KB）。
  **禁止顶层 await**——入口 chunk 含顶层 await 会让打包版白屏，`frontend/scripts/check-entry-tla.mjs` 会拦。
- **WebGL 参数**：`WebGLRenderer({canvas, alpha: true, antialias: true, premultipliedAlpha: true, powerPreference: 'low-power'})`，
  `setClearColor(0x000000, 0)`，`scene.background = null`，`setPixelRatio(Math.min(devicePixelRatio, 2))`。
- **相机**：`OrthographicCamera`，视锥由 `Box3` 自动 fit（把 `center.x/z` 归零、`min.y` 对齐 0，
  按 192:208 的容器比例算 left/right/top/bottom，留 8% 边距），
  机位 **正对且略俯视**：`VIEW_DIR = (0, 0.14, 1)`（x 必须为 0，只留约 8° 俯仰）。
  *为什么不是最初写的 3/4 视角*：真机验收时用户一眼看出"这猫没有盯着我看"——
  模型正面朝 +Z，机位偏到 +X 一侧 21° 会让视线落在屏幕左侧/斜下方；修正后 x=0 正视，
  截图核对脸部左右对称（偏差 1.6px）。模型整体包围盒因尾巴偏左而让头部略偏右 4.7%（不是偏航），
  按头居中会在切 clip 时让画面跳动，故接受。
  *为什么正交而不是透视*：透视会让宠物在缩放（0.5–2.0）时形状发生变化，
  与 sprite/builtin 的平面观感不一致；正交下改 `scale` 只是等比放大。
  *为什么自动 fit 而不是在 Blender 里死抠尺寸*：改模型不用改代码；Blender 里的尺度只需"量级合理"。
- **光照**：`HemisphereLight` + 一盏 `DirectionalLight`。**不开 `shadowMap`**——落地影用 CSS 椭圆
  （与 `.pet__shadow` 同一套路），每帧多一条阴影通道对透明 webview 是不划算的开销。
  光照颜色用 `0xffffff` 这类数值常量：它们是光照参数不是品牌色（tokens 是 CSS 变量，WebGL 读不到）；
  eslint 的 hex 规则只匹配 `#rrggbb` 文本，不会命中。**模型自身的颜色来自 GLB，不在代码里出现**。
- **切换 clip**：`next.reset().fadeIn(0.18).play()` + `prev.fadeOut(0.18)`，全部 `LoopRepeat`。
  180ms 交叉淡入是 3D 相对图集的真收益（姿态之间有过渡，不是硬切）；不要设 `clampWhenFinished`。
- **释放**：`cancelAnimationFrame` → `mixer.stopAllAction()` → `scene.traverse` 释放 geometry/material →
  `renderer.dispose()` → `renderer.forceContextLoss()`。一个 webview 的 WebGL 上下文数量有限，
  切形态不释放的话，来回切几次就会拿不到新上下文（症状是"切着切着就黑了"，且不报错）。

### D10 节流：聚焦 60 / 失焦 30 / 隐藏不渲染，`dt` 上限 100ms

```ts
export const PET_MODEL_FPS = 60          // 可见且聚焦
export const PET_MODEL_IDLE_FPS = 30     // 可见但失焦（宠物窗口的常态）
export const PET_MODEL_MAX_DT_MS = 100   // 帧间隔上限，防恢复后瞬移
```

- 与图集那套 `PET_FPS = 12 / PET_IDLE_FPS = 8` **不同**：图集的 12fps 是素材的设计节奏，
  3D 动画在 8fps 下会明显一顿一顿。失焦是宠物窗口的常态（见 `PET_IDLE_FPS` 的长注释），
  所以失焦给 30fps 而不是"更低"。
- `focused` **由 `Pet.vue` 传入**（它已有 focus/blur 监听），渲染层不自己读 `document.hasFocus()`
  ——两处各读一次就会出现"一个说聚焦一个说失焦"的抖动。
- 隐藏时 rAF 本就被 WebKit 暂停；循环里再加一道 `if (document.hidden) return` 兜住其它引擎。
- `dt = Math.min((now - lastRenderAt) / 1000, PET_MODEL_MAX_DT_MS / 1000)`：
  长时间隐藏/系统休眠后回来，`dt` 可能是几十秒，不夹取会让 `mixer` 把动画直接推到结尾（姿态瞬移）。

### D11 依赖：`three@^0.188.0`，不引额外 loader，不做 Draco/KTX2

- 版本：`0.188.0`（2026-12-29 查 npm 的最新稳定版）；`deps.yaml` 登记版本与理由（依赖护栏双向校验）。
- `GLTFLoader` 在 `three/examples/jsm/loaders/GLTFLoader.js`，**属于 three 包本身，无需额外依赖**。
  `package.json` 只多一行 `three`。
- **不做 Draco**：Draco 要在运行时额外加载 `draco_decoder.wasm`（又一份资产 + 又一条加载路径 +
  首次解码耗时），而我们的资产预算（无贴图、无 skin、≤8k 三角、10 个 1.5–3s 的短 clip）
  本身就在 1MB 量级——为一个不存在的体积问题引解码器是负收益。
  **KTX2 与本题无关**（无贴图）。若某天 GLB 超过 3MB，先砍 clip 时长与关键帧密度，再谈压缩。
- 加载方式：自己 `fetch(url)` → `res.ok` 判定 → `arrayBuffer()` → `loader.parse(buf, '', onLoad, onError)`。
  *为什么不用 `loader.load(url)`*：它的 onError 拿不到 HTTP 状态码，日志只能写"加载失败"，
  分不清"资产 404"（打包漏了）和"解析失败"（导出参数错了）——这两者的处置完全不同。

### D12 缩略图：静态 PNG，不用 three 截帧

卡片墙一次渲染多张卡；为缩略图初始化 N 个 WebGL 上下文既重又浪费（还要在设置页里管上下文生命周期）。
**选**：Blender 直接渲一张 384×416 透明底静帧（`sit` 姿态、正交相机、`film_transparent=True`），
卡片 `<img>` 直接用（同 `pack.model_thumb_path` + `document.baseURI` 解析）。
**兜底**：取不到就不显示图（卡片仍有名称与占位），整面墙不空——与现有 `refreshPetThumbs` 的失败策略一致。
`refreshPetThumbs` 要**跳过** `kind = model` 与 `kind = builtin` 的包（前者走 thumb 路径，后者没有素材图），
否则会给内置包打出两条无意义的 `GetPetImage` 错误日志。

### D13 验收：Go 单测 + 护栏 + 冒烟脚本 + 真机

| 层 | 入口 | 断言什么 |
|---|---|---|
| Go 单测 | `go test ./internal/service` | 两个内置包的 ID/kind/顺序；`isBuiltinPackID` 的五处判定；`GetPetImage` 对两个内置 ID 都拒绝 |
| 镜像护栏 | `make test`（`internal/guard/parity_test.go`） | `PetKindModel` ↔ `PetKind.Model`（**自动覆盖，不用改护栏代码**） |
| 新护栏 | `internal/guard/petmodel_test.go` | 见「护栏计划」 |
| 静态检查 | `make lint` | gofmt + 护栏 + vet + eslint（含禁 hex）+ `vue-tsc` |
| 冒烟 | `make smoke-pet` | `app.log` 有「3D 模型已就绪」且**无**「已退回内置形象」 |
| 真机 | 手工清单（tasks 6.5） | 透明、帧率、切动画、轮换、切回小满、拖拽命中 |

**为什么要冒烟脚本**：3D 渲染成功与否**在 Go 侧没有任何痕迹**，只有前端一行 `logInfo`。
把"它真的渲染出来了"变成可断言的事实，是本变更唯一能自动化的运行时证据（沿用 `smoke.sh` 的定位：
"把能跑变成可观察事实，而非嘴上说"）。

**响应码口径**：本变更**没有 HTTP 接口**，也没有新的业务错误码。
Go 侧新增分支只有两种结果——返回内置包（成功）或沿用既有的 `apperr.Validation`（`GetPetImage` 拒绝内置 ID）。
模型资产的缺失**不在 Go 侧判定**（D4），由前端 warn 日志 + 回落处理，
**不弹错误提示**（宠物窗口没有 DevTools，弹一个看不懂的错不如安静地退回小满）。

### D14 护栏计划（每条都必须"会红"）

`internal/guard/petmodel_test.go`，四条断言：

1. **GLB ↔ 前端清单双向相等**：解析 `frontend/public/models/pet-cat.glb` 的 JSON chunk，
   取 `animations[].name` 集合，与 `frontend/src/lib/pet.ts` 的 `PET_MODEL_CLIPS` 逐项比对
   （多一个少一个都红）。**解析到 0 个 animation 或 0 个条目 → `t.Fatal`**，附
   「写法可能已变更，请同步更新护栏解析规则」（铁律 5）。
2. **映射闭合**：`PET_ANIM_CLIP` 的 9 个值都 ∈ `PET_MODEL_CLIPS`；`PET_MODEL_IDLE_CLIPS` ⊂ `PET_MODEL_CLIPS`
   且与 `PET_ANIM_CLIP` 的值集**不相交**（轮换池不得含被状态占用的 clip，D8）。
3. **资产存在与体积**：两个文件在 `frontend/public/models/` 下存在；GLB ≤ 1.5MB（超了先砍再谈压缩）；
   解析出的 `skins` 为空、`images` 不存在（无 skin、无贴图，D5 的验收线）。
4. **Go 路径常量 ↔ 实际文件**：用既有的 `parseGoConstValues(t, "internal/service", "petModelAsset", "")`
   取出 `petModelAssetPath`，断言 `frontend/public/<值>` 存在（缩略图同理）。
   ——这条把"Go 下发的路径"和"磁盘上的文件"绑死；两者漂移的症状是运行期 404 回落（会被冒烟脚本抓到）。

### D15 与 `pet-from-photo` 的关系

- 该变更（未归档）在 `specs/pet-appearance/spec.md` 里以 `ADDED` 写了「三种素材形态共存」等 9 条需求。
  本变更**也以 `ADDED` 追加到同一能力**，需求名不重复、不写 `MODIFIED`/`REMOVED`：
  两个变更互不引用对方的需求名，**归档先后都不冲突**（合并以需求名为键）。
- 它的 D1（kind/source 正交）、D9（窗口几何不动）、D11（芽只在 SVG）在本设计里继续成立；
  它的 D3（单图动效四层）在本变更里**不适用**——那是 image 形态的固有天花板，3D 形态不继承。
- 唯一需要协调的措辞：它那条需求的标题叫「三种素材形态共存」，本变更之后形态是四种。
  但该需求正文约束的是"三者互不干扰、老包零改动"，新增第四种不改变这个判定。
  列为开放问题 Q6，**不在本变更里改它的文本**（改别人的 delta 会让两个变更互相依赖）。

## Risks / Trade-offs

| 风险 | 触发条件 | 处置 |
|---|---|---|
| 透明窗口里 WebGL 合成出黑边/灰底 | macOS 透明 webview + WebGL 的预乘 alpha 处理差异 | `alpha:true` + `premultipliedAlpha:true` + `setClearColor(0x000000, 0)`；真机确认（6.5）；不行则改 `premultipliedAlpha:false` 重测——**不要**退回"给画布加个背景色"（那就变成一个方块） |
| 帧率/功耗不达标 | 30fps × 小画布 × 透明合成 | 失焦 30fps、隐藏不渲染、`powerPreference:'low-power'`、`pixelRatio ≤ 2`；真机看 CPU 与风扇；仍不行则降到 20fps 并记录 |
| clip 名对不上 → 全部回落 `sit`（**没有报错**的失效） | Blender Action 名写错、导出模式选错 | 护栏 1（双向比对）+ 导出后立刻解析 GLB 核对 + 运行期 warn 日志 |
| 打包漏资产 → 运行期 404 → 悄悄回落小满 | `frontend/public` 未进 dist、未重新 `npm run build` | `make smoke-pet` 断言"已就绪"且无回退日志；`make test` 的护栏 3/4 断言文件存在 |
| three 升级破坏 API | `^0.188.0` 允许 minor 升级 | `package-lock.json` 锁定实际版本；升级是显式动作；`GLTFLoader` 路径变动会被 typecheck 立刻发现 |
| 模型与参考图"不像" | 程序化建模的表达力有限 | 交付时明确"这是按 10 张参考图做的风格化 3D 猫，不是写实复刻"；迭代只改脚本重跑，不在模型上手工改（技能「操作 3.1」） |
| 老用户升级后"我的小满变成猫了"（或反之） | 默认 ID 变更 | 默认 ID 变更**只影响全新安装**；老配置保持原样（D3）；卡片墙 3D 猫放第一位，一眼能切 |
| 待机轮换显得"抽卡" | 12s 太快或姿态差异过大 | 轮换池排除状态 clip；12s 是可调常量（改一处）；真机确认后按观感调整 |
| 一个 webview 的上下文泄漏 | 反复切形象未 `dispose` | D9 的释放清单；真机反复切 10 次确认不黑屏 |

## 开放问题（未解，标注清楚不假装有答案）

- **Q1 猫的显示名**：用户没给这只猫起名。暂用 `小猫`（`builtin-cat` 的 `Name`），
  描述「随应用发布的 3D 小猫，会自己换姿势」。要改名只需改 `service` 里一处。
- **Q2 是否需要专属的 `jump` / `walk` clip**：当前 `jumping` 借用 `stretch`、`running*` 回落 `sit`。
  若用户要"真的跳起来""真的走两步"，是加 2 个 clip 的增量，不改架构。
- **Q3 `review`/`failed` 当前不可达**：`Pet.vue` 从不写这两个 anim。映射已预置（`crouch`/`sleep`），
  但不进验收；等状态机真的用上它们时再验收。
- **Q4 `.blend` 是否入库**：当前决定**不入库**（二进制大、可由脚本重建），只入脚本 + 产物。
  若后续要手工精修模型，再补入库。
- **Q5 狸花条纹怎么表达**：v1 用纯色分色（无贴图）。若要条纹，优先顶点色（零贴图），
  其次才是小尺寸程序化贴图——后者会把 GLB 体积与解码时间一起抬上去。
- **Q6 `pet-from-photo` 那条「三种素材形态共存」的措辞**：见 D15，不在本变更里改。
- **Q7 落地影**：v1 用 CSS 椭圆（与 `.pet__shadow` 一致）。3D 模型站立高度不同时，
  椭圆位置是否要按 clip 调整——真机看过再定，先按容器底部固定。

## 不要动的文件（明确只读）

- `pet_window.go`、`pet_bubble.go`、`pet_bubble_geometry.go`（窗口几何/气泡扩窗，D9 已冻结）
- `internal/service/pet_image.go`（去背管线）、`internal/reminder/**`、`internal/sit/**`
- `internal/guard/parity_test.go` 的既有条目与解析器（`PetKind*` 自动覆盖，无需改）
- `internal/guard/deps_test.go`、`layers_test.go` 等既有护栏
- `openspec/changes/pet-from-photo/**`（别人的 delta，改它会让两个变更互相依赖）
- `openspec/specs/**`（主规格由归档流程合并，不手工拼接）
- `.codebuddy/skills/openspec-*`（上游生成，`openspec update --force` 会覆盖）
- `frontend/src/lib/pet.ts` 里既有常量的**取值**（`FRAME_W/H`、`PET_FPS`、`PET_ANIM_ROW`、
  `PET_SETTINGS_POLL_MS`、`PET_IDLE_FPS` 等）——只允许追加新常量
- `Pet.vue` 的拖拽/贴边/气泡/久坐/轮询逻辑与手势阈值（只加分支，不改既有判定）

## 推断，待确认（不得写成既定事实）

1. 10 张参考图**只作建模参考**，不入库、不直接用于运行时素材（成品是 GLB + 一张静帧缩略图）。
2. 新增 `kind = model` 作为第四种形态（而非复用 sprite/image）。
3. 模型资产**随应用打包、离线可用、不走 CDN**。
4. 缺 clip 回落 `sit` + 状态徽记（此条**已由用户本轮澄清**为已定口径，非推断——
   此处仅记录其落点在 `resolveClip` 一处实现）。
5. 内置 3D 猫的资产位置（`frontend/public/models/`）与"不走 data URI 通道"是**设计选择**，
   用户未表态；若用户要求"模型也走 Go 通道"，改 D4 即可，其余决策不受影响。
6. 猫的显示名 `小猫`（Q1）。
