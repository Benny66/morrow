# proposal — 3D 猫灵动化：模型优化 + 交互行为 + 窗口行为（optimize-pet-cat-model）

> 变更名沿用 `optimize-pet-cat-model`（改名要动目录、状态文件与护栏引用，成本大于收益）；
> **范围已扩为「3D 猫灵动化」三块**：模型优化（外观 + 关节）＋ 前端行为层 ＋ 窗口级行为。

## Why

`add-pet-pose-animation` 已把内置 3D 猫（`builtin-cat`，`kind = model`）交付并置为全新安装的默认形象。
真机跑起来之后暴露的问题分三层，用户三次追加把它们**全都要了**：

**第一层：模型外观（第一次口径「3D 模型优化」）**

1. **通体纯棕色，没有狸花虎斑纹**——用户给的参考图是「狸花加白」（额头 M 纹、脸颊条纹、腿环纹、尾巴环纹），
   现在的猫从头到脚一个颜色，看不出是狸花；
2. **眼睛只有「白眼球 + 棕色瞳孔」两个椭球**——正面看像戴了一副白圈眼镜：没有虹膜、没有竖瞳、没有高光；
3. **形体是「玩偶」比例**——白胸是一块椭圆贴片、白爪是几个圆球、腮不够外扩、头不够圆；
4. **动作微动幅度过小**——`_micro` 里 head ≈ 0.9° / ear ≈ 3° / tail ≈ 7° / breath ≈ 2.2mm，
   在 192×208 的画布上几乎看不出在动。

**第二层：关节与手脚（第二次追加原话「关节，手脚也不灵动」）**

5. **结构性缺陷**：每条腿是**一个刚体椭球 + 烘在同一 mesh 里的白爪**，只有肩（前腿）/ 髋（后腿）一个
   旋转自由度；没有肘 / 膝 / 腕 / 跗，爪子不能屈伸；`_micro` 对腿**没有任何分支**，四肢在 10 个 clip 里全是 0°。
   这不是调幅度能解决的。

**第三层：行为与窗口（第三次追加原话「还有做做前端行为层（眼神跟随光标、行为调度、悬停反应）与窗口级行为」）**

6. **它不会看你**——3D 渲染起来之后没有任何交互：鼠标在窗内移动，猫的眼睛和头一动不动；
7. **待机是机械轮换**——现在每 12 秒从 6 个 clip 里 `Math.random()` 挑一个、等时长、不重复；
   既没有"以 sit 为主"，也不会因暂停 / 锁定而安静下来；
8. **它永远钉在原地**——不会偶尔走两步；被拖起来时还是坐着的样子，不像"被拎起来"。

**为什么现在做**：这只猫已经是默认形象，每天都被看到；上面 8 条全部是"看起来不像活的"的同一件事。
**成本**：模型与行为都落在已有代码上——资产脚本 `tools/blender/petcat/build_cat.py` 幂等重跑即重建，
前端只在 `pet-model.ts` / `pet.ts` / `Pet.vue` 三处叠加，Go 侧**不加绑定、不改窗口几何**（只多一个护栏测试文件）。

## What Changes

1. **外观：加上狸花虎斑纹（无贴图、无 UV）**——额头的「M」三道、脸颊两侧各两道、四条腿各两道环纹、
   尾巴四道环纹，用深棕色几何薄片 / 环带分件表达（新增材质 `PetCatStripe`），**不引入贴图**。
2. **外观：重做眼睛**——删掉白眼球，改成「深色眼缘 + 琥珀虹膜 + 竖瞳 + 白色高光」四层分件
   （新增材质 `PetCatIris`），去掉「白圈眼镜」观感。
3. **外观：修正形体比例**——头更大更圆、腮明显外扩、白胸改成上宽下窄的水滴形、爪改成扁椭圆并加趾形凸起。
   尺度、原点、朝向全部不变。
4. **结构：四肢分节可屈伸**——前腿「肩(上臂) → 肘(前臂) → 腕/爪」、后腿「髋(大腿) → 膝(小腿) → 跗/爪」各三段，
   每段独立分件、父级链式、pivot 在关节处；关节处用**球形关节重叠**遮缝（球心 = pivot）；
   **爪独立成件**并能在腕 / 跗处屈伸。旧 4 个单刚体件被 12 个分节件取代（节点 21 → 33）。
   仍然**不做蒙皮**（无 `skins`），**不做脚趾独立关节 / 爪垫**。
5. **动作：幅度调到「看得见」的量级，并给每个 clip 加主动作（含肢体 / 爪）**——
   `sit` 前爪轻换脚、`groom` 抬爪到脸 + 腕部舔爪、`paw-play` 前爪前扑 + wrist flick、
   `stretch` 前爪前伸撑趾、`crouch` 前爪抓地 + 后腿蓄力、`sleep` 收爪、`stand` 踏步预备……
   原有 10 个 clip 名一个不改，时长 1.5–3s、30fps、首末帧相同继续成立。
6. **自检与产物同步**——`build_cat.py` 断言补齐（三角面 ≤**16000**、材质 ≤6、无 `TEXCOORD_0`、
   **关节件存在**、**每 clip 通道数 == 2 × 动画对象数**、**动作幅度下限（躯干侧 + 肢体侧 + 爪）**、
   循环首末相等、非静帧、尺度 / 原点 / 朝向）；产物**先写临时文件、断言全通过再原子替换**。
7. **交互行为：眼神跟随 + 悬停**——渲染层在 `mixer.update` 之后叠一层姿态：`PC_Head`（与 `PC_EarL/R`）
   跟随窗内光标，夹在 ±12° / ±8°、阻尼平滑、移出回正；`mouseenter` / `mouseleave` 给耳朵 / 头一个轻微反应
   且**不打断**状态驱动 clip。**只做窗内**（wails v3 无公开全局光标 API）。
8. **行为调度：替换机械轮换**——`sit` 基准 + **加权不重复** + **各自随机时长**（权重与区间是 `pet.ts` 常量），
   非 idle 立即切、回 idle 先回 `sit` 再计时，`paused` 时选 `sleep`；
   选片与时长是**纯函数**并被 node 脚本单测覆盖。**不新增 `PetAnim` 状态**（走 clip 覆盖层）。
9. **窗口级行为：偶尔走动 + 拖拽体态**——`idle` 且前提满足时播新 clip `walk` 并在屏幕工作区内走一小段
   （前端 `Window.SetPosition` + `Screens.WorkArea` 夹取，**边距 48px > Go 的贴边阈值 24px**）；
   拖拽时切新 clip `dangle`（被拎起、四肢下垂轻晃），松开回 `sit`。
   贴边 dock、气泡扩窗、拖拽命中、4s 设置轮询、节流一条都不破坏。

**档位**：S（模型外观）→ M（+ 四肢分节）→ **L**（+ 前端行为层 + 窗口级行为）：
9 条需求 / 39 个场景 / 23 条任务 / 7 个批次，均**未超 L 档上限**（场景 ~40、任务 ~24）；
升 L 是因为跨**资产 / 渲染层 / 前端状态机 / 窗口行为 / Go 护栏**五处且要新增两类验证手段
（纯函数单测 + 真机验收清单）。理由见 design D11。

**明确不做（Non-Goals）**：

- 不改原有 10 个 clip 的名字、不改编舞时长（1.5–3s）与帧率（30fps）；**只新增 `walk` / `dangle` 两个 clip**；
- 不做骨骼蒙皮、不引贴图 / UV / Draco / KTX2；不做脚趾独立关节、不做爪垫；
- 不做窗外全局光标跟随（要自写 macOS NSEvent + CGO）；不做贴边探头（那条可选的）；
- 不新增 `PetAnim` 状态、不动状态徽记语义；
- 不新增 Go 绑定方法、不改 `app.go` / `pet_window.go` / `pet_dock.go` / `pet_bubble*.go` 的逻辑；
- 不动窗口几何 / 气泡链 / 设置轮询 / 拖拽判定本身 / 四形态切换；
- 不做写实复刻。

## Capabilities

### New Capabilities

- `pet-appearance`：宠物形象的形态、包契约、入口与渲染（含 3D 资产的外观、关节、动作，以及它在窗口里的
  交互行为与窗口级表现）。**本变更以 `ADDED` 追加 9 条需求到该能力**
  （主规格文件尚未存在于 `openspec/specs/`，由归档流程创建并合并）。
  同一能力下另有 `pet-from-photo`、`add-pet-pose-animation` 两个未归档变更在追加需求；
  本变更的需求名与它们**均不重复**，也不写 `MODIFIED`/`REMOVED`，归档先后都不冲突。

### Modified Capabilities

无。既有主规格（`design-tokens` / `sit-awareness` 等）不约束 3D 资产的细节与窗口行为；
本变更不改变任何既有需求的判定。

## Impact

**改（仓库内）**

- `tools/blender/petcat/build_cat.py` —— 几何 / 分节 / 材质 / 12 个 clip / 自检。
- `frontend/public/models/pet-cat.glb` —— 重跑生成（≤1.5MB；**12 个 clip**；无 skin / 无 images；
  节点 21 → 33；每 clip 通道 24 → 40）。
- `frontend/public/models/pet-cat-thumb.png` —— 重跑生成（sit 姿态、384×416 透明底、正交相机不变）。
- `frontend/src/lib/pet-model.ts` —— **只加**叠加姿态层（`setGaze` / `setHover`）与按名取三个节点；
  三类失败、节流、交叉淡入、`dispose`、动态 import、`fitCamera` 全部不动。
- `frontend/src/lib/pet.ts` —— 追加调度 / 走动 / 眼神常量，`PET_MODEL_CLIPS` 加 `walk` `dangle`，
  `Running*` → `walk`；既有常量取值不动。
- `frontend/src/views/Pet.vue` —— 调度循环、clip 覆盖层、悬停接线、走动、dangle；状态机与 `setAnim` 语义不动。
- 新增：`frontend/src/lib/pet-motion.ts`（纯函数）、`frontend/scripts/check-pet-motion.mjs`（单测）、
  `internal/guard/petwalk_test.go`（护栏）。
- `frontend/package.json` 的 `scripts.build` 与 `Makefile` 的 `lint` 各加一行 node 检查（不新增依赖）。

**改（仓库外，非代码）**

- `~/.workbuddy/skills/blender-operation/SKILL.md` —— 追加「操作 6.8 低面数角色的纹样与眼神做法」
  与「操作 6.9 用分节 + 关节球给低面数角色做可屈伸的四肢」，第七章补速查行、第十章追加版本记录。

**不改**

- `internal/guard/petmodel_test.go`（clip 清单双向比对与映射闭合**自动覆盖**两个新 clip，零 diff）、
  `internal/guard/parity_test.go`、`deps_test.go`、`layers_test.go`、`internal/service/**`。
- `app.go`（**不新增绑定**）、`main.go`、`pet_window.go`、`pet_dock.go`（贴边阈值与 500ms 采样不动）、
  `pet_bubble.go`、`pet_bubble_geometry.go`、`pet_drop.go`。
- `frontend/package.json` 的依赖段、`package-lock.json`、`deps.yaml`（**不新增依赖**）。
- `openspec/specs/**`、`openspec/changes/{pet-from-photo,add-pet-pose-animation}/**`、`.codebuddy/skills/openspec-*`。

**对运行时的影响**：无新接口、无新依赖、无新资产文件；GLB 路径与 clip 名沿用（多 2 个），
新增的是「它看你 / 它换动作有节奏 / 它偶尔走两步 / 被拎起来会垂着」四件事。
