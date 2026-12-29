# proposal — 让宠物用真 3D 动起来（add-pet-pose-animation）

## Why

桌面宠物现在有三种形态（`builtin` 程序化 SVG / `sprite` 8×9 图集 / `image` 单图 + CSS 变换），
**都不能表达"姿态"**：

- `image` 只有整体变换（呼吸/摇摆/跳），`pet-from-photo` 的 D3 已把这条天花板写明：
  「L1 只有整体变换，状态语义必须整体搬到徽记」——"等待你处理"和"失败了"在姿态上一样；
- `sprite` 能逐帧表达动作，但它是 codexpet 生态的像素风图集，**换动作等于换一整套素材**，
  且素材是别人的猫，不是"我的猫"；
- `builtin` 是一滴水和一株芽，与用户想要的那只猫无关。

用户这一轮把猫拆成了 10 张动作参考图（坐正 / 抬爪舔爪 / 歪头坐 / 蜷睡 / 站立 / 侧身回头坐 /
抬爪扑玩 / 伸懒腰 / 低伏准备扑 / 侧坐回头），要求「根据不同的动作做 3d 模型，让这个客户端的宠物动起来」。

**为什么是 3D 实时渲染而不是多姿态图集**：10 个姿态若走 `image` 形态的槽位方案，就要
10 张 PNG + 前端逐张切换——那是"幻灯片"，不是"动起来"（姿态之间没有过渡，且每个姿态
无法各自呼吸/摇尾）；若走 `sprite` 形态，10 个动作 × 8 帧 = 80 帧，手绘成本高且每帧仍要
重画。一个 GLB + 10 个动画 clip 能用**一次建模**换来：任意姿态之间的插值过渡、可循环的呼吸、
以及后续加动作只加 clip 不改代码。这是本轮已定口径（不得更改）。

## What Changes

**新增**

1. **第四种素材形态 `kind = "model"`**：素材是一份带动画的 GLB，前端用 WebGL（three.js）实时渲染。
   与既有 `builtin` / `sprite` / `image` 并列，**不改变任何老包的判定**（缺 `kind` 仍是 `sprite`）。
2. **内置 3D 猫 `builtin-cat`**：随应用发布、离线可用、**开箱即默认宠物**。
   原来的内置形象「小满」保留（ID `builtin`），设置页卡片墙里仍可切回；
   图集包（含 Codex 通道）与单图包照旧。
3. **10 个动作 clip**：由 Blender 程序化建模 + 分件动画产出，clip 名与 10 张参考图一一对应。
   参考图只作建模参考，**不入库、不进运行时素材**（推断口径，见 design 的「推断，待确认」）。
4. **动画驱动规则**：沿用现有 `anim` 状态机（`idle`/`waving`/`waiting`/`jumping`…）切 clip；
   **待机时每 12 秒随机轮换一个待机动作**；某状态没有对应 clip 时回落到 `idle` 的 clip，
   并用现有状态徽记补语义。
5. **资产生产链路**：Blender bpy 脚本入库（`tools/blender/petcat/`），产物 GLB + 缩略图 PNG
   入库（`frontend/public/models/`），经 vite 进 `frontend/dist`，再由 `//go:embed all:frontend/dist`
   进二进制——**不需要新的打包步骤**。
6. **新依赖**：`three`（前端），按依赖登记制写入 `deps.yaml`。

**不改**

- 图集/单图/Codex 三种来源的读取与导入管线、`GetPetImage` 语义（除内置保留字判定外）。
- 宠物窗口几何（240×380 / 192×208 内容区 / `PET_DOCK_PEEK_PX`）、贴边 dock、气泡链、
  拖拽命中约束、4 秒设置轮询。
- 提醒、久坐、休息模式、气泡文案——一个字段都不动。

## Capabilities

### New Capabilities

- `pet-appearance`：宠物形象的形态、包契约、入口与渲染。**本变更以 `ADDED` 追加到该能力**
  （`pet-from-photo` 这个尚未归档的变更也在往同一能力追加，两者互不引用对方的需求名，
  归档先后都不冲突；本变更不写 `MODIFIED`/`REMOVED`，不动 `pet-from-photo` 的任何需求文本）。

### Modified Capabilities

无。既有主规格（`sit-awareness` 等）只约束久坐/文案行为，不约束宠物渲染形态，
本变更不与任何既有需求冲突。

## Impact

**Go（只读约束下的改动面很小）**

- `internal/config/config.go`：`DefaultPetPackID` 由 `builtin` 改为 `builtin-cat`；
  新增小满的保留 ID 常量。老配置 `pet_pack_id: "builtin"` 仍指向小满（**不迁移**，见 design D3）。
- `internal/service/pet.go`：新增 `PetKindModel`、`PetPack.ModelPath` / `ModelThumbPath`、
  两个内置包（3D 猫 + 小满）、`isBuiltinPackID` 取代 5 处 `== config.DefaultPetPackID`。
- 新增 `internal/guard/petmodel_test.go`：GLB 的 animation 名 ↔ 前端 clip 清单双向校验、
  资产存在与体积预算。

**前端**

- `frontend/src/lib/pet.ts`：`PetKind.Model`、clip 清单、`PetAnim → clip` 映射、
  待机轮换列表与节流常量（全部是单一真相，`Pet.vue` 与护栏都从这里取）。
- 新增 `frontend/src/lib/pet-model.ts`：three.js 渲染层（WebGL 上下文、正交相机、
  AnimationMixer、rAF 节流），对 `Pet.vue` 只暴露 `setClip()` / `dispose()`。
- `frontend/src/views/Pet.vue`：`mode === 'model'` 分支、`loadPetModel`、`setAnim` 联动、
  待机轮换计时器、徽记条件放宽、失败回落内置小满。
- `frontend/src/views/Settings.vue`：卡片墙对 `kind === 'model'` 显示静态缩略图 PNG。
- `frontend/package.json` + `deps.yaml`：`three`。

**资产与工具**

- `frontend/public/models/pet-cat.glb`（目标 ≤1.5MB，无贴图、无 skin）、
  `frontend/public/models/pet-cat-thumb.png`（384×416 透明底静帧，2× 于 192×208 容器）。
- `tools/blender/petcat/build_cat.py`（可复现的建模 + 动画 + 导出脚本，入库）。
- `scripts/smoke-pet-model.sh` + `make smoke-pet`：以 `app.log` 里「3D 模型已就绪」为
  客观证据，把"真的渲染出来了"变成可断言的事实。

**依赖与打包**

- 新增 `three@^0.188.0`（2026-12-29 查 npm 最新稳定版）。`GLTFLoader` 在 `three/examples/jsm` 内，
  **不引入额外 loader 依赖**；**不做 Draco/KTX2 压缩**（理由见 design D11）。
- 打包链路零改动：`frontend/public/` → vite → `frontend/dist/` → `//go:embed all:frontend/dist`。
  产物净增约 1.5MB（GLB）+ 0.2MB（缩略图）+ three 的 bundle 体积。
