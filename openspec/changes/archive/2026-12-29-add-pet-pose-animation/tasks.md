# tasks — add-pet-pose-animation

> 六个批次，按依赖排序：**批次 1（契约）→ 批次 3（资产）→ 批次 4（渲染）→ 批次 5（设置页）→ 批次 6（护栏/冒烟/文档）**。
> 批次 2 与批次 1 可并行。
>
> **批次 3 全部依赖 Blender MCP**（本机已就绪：Blender 5.3.1，`localhost:9876`）。
> 命令统一走技能客户端：`python "<skill_dir>/scripts/blender_client.py" --file <脚本>`；
> 提交前先 `--self-test`，跑完先 `--screenshot` 看图再迭代（技能「四、标准工作流」）。
> 批次 3 的建模/动画/导出必须写进 `tools/blender/petcat/build_cat.py` 并**只通过重跑脚本**迭代
> —— 不要在 Blender 里手工改模型（技能「操作 3.1」）。
>
> 每条任务后面写 **验证**：验证方式写不出来的任务说明还没拆够细，别开工。

## 1. 契约与 Go 侧（`internal/config/config.go`、`internal/service/pet.go`）

- [x] 1.1 `internal/config/config.go`：`DefaultPetPackID` 由 `"builtin"` 改为 `"builtin-cat"`，
      新增 `SproutPetPackID = "builtin"`（内置程序化形象「小满」的保留 ID），
      并改写 `DefaultPetPackID` 上方那段注释（它现在说的是"内置的程序化绘制形象"，已经不对了）。
      **验证**：`go build ./...`；新增单测断言两个常量不相等、`DefaultPetPackID == "builtin-cat"`。
- [x] 1.2 `internal/service/pet.go`：新增 `PetKindModel = "model"` 常量；
      `PetPack` 增 `ModelPath` / `ModelThumbPath`（`json:"model_path"` / `"model_thumb_path"`, `omitempty`）；
      新增两个包内常量 `petModelAssetPath = "models/pet-cat.glb"`、
      `petModelThumbPath = "models/pet-cat-thumb.png"`（**命名必须严格是这样**——
      护栏用既有的 `parseGoConstValues(prefix="petModelAsset"/"petModelThumb")` 取它们，见 6.2）。
      **验证**：`go build ./internal/service`；`go test ./internal/service`（既有用例不红）。
- [x] 1.3 `internal/service/pet.go`：把 `builtinPetPack()` 拆成两个——
      `builtinCatPetPack()`（ID=`config.DefaultPetPackID`，`Kind=PetKindModel`，`Source=PetSourceBuiltin`，
      带 `ModelPath`/`ModelThumbPath`，`Name="小猫"`）与 `builtinSproutPetPack()`
      （ID=`config.SproutPetPackID`，`Kind=PetKindBuiltin`，沿用原来的名称/描述）。
      `ListPetPacks` 前两项固定 `builtinCatPetPack(), builtinSproutPetPack()`；
      `GetPetPack` 改成按 `isBuiltinPackID(id)` 分发到对应的内置包（**不要**再判 `== config.DefaultPetPackID`）。
      **验证**：单测断言 `ListPetPacks` 返回的 `[0].ID=="builtin-cat" && [0].Kind=="model"`、
      `[1].ID=="builtin" && [1].Kind=="builtin"`；`GetPetPack("builtin")` 与 `GetPetPack("builtin-cat")`
      各自返回正确 kind；`GetPetPack("builtin-cat").ModelPath == "models/pet-cat.glb"`。
- [x] 1.4 `internal/service/pet.go`：新增 `isBuiltinPackID(id string) bool`（两个内置 ID 都算），
      把 5 处 `== config.DefaultPetPackID` 的判定全换掉：`readPetPack`（同名跳过）、
      `ImportPetPack`（追加 `-imported`）、`ImportPetImage`（同上）、`GetPetImage`（拒绝）。
      `GetPetImage` 的文案改成能同时解释两者（例："内置宠物没有素材图（3D 猫用 GLB 渲染，小满为程序化绘制）"）。
      **验证**：单测——导入一个 `id="builtin"` 的包得到 `builtin-imported`；导入 `id="builtin-cat"` 同样加后缀；
      `GetPetImage(app, "builtin", "")` 与 `GetPetImage(app, "builtin-cat", "")` 都返回错误且文案含"3D"。

## 2. 依赖与静态资产位置（`frontend/package.json`、`deps.yaml`、`frontend/public/`）

- [x] 2.1 `frontend`：`npm install three@^0.188.0`（`GLTFLoader` 在 `three/examples/jsm/loaders/` 里，
      **不要再装别的 loader 包**）；`deps.yaml` 的 `frontend` 段追加一条，写明版本与理由
      （理由要提到：WebGL 实时渲染 3D 宠物 + GLB 动画播放，以及"GLTFLoader 随包自带，无额外 loader 依赖"）。
      **验证**：`go test ./internal/guard/ -run TestDependencyRegistryBidirectional` 通过；
      `cd frontend && npm ls three` 打出 0.188.x。
- [x] 2.2 建目录 `frontend/public/models/`（vite 的 `publicDir` 默认就是 `public/`，无需改 `vite.config.ts`），
      确认 `.gitignore` 不会忽略它（`frontend/public` 是源资产，必须入库；被忽略的只有 `frontend/dist`）。
      **验证**：`cd frontend && npm run build` 后 `ls frontend/dist/models` 能看到目录内容；
      `git check-ignore -v frontend/public/models/x.glb` 无输出（即未被忽略）。

## 3. Blender 资产生产（`tools/blender/petcat/build_cat.py` → `frontend/public/models/`）

> 本批次每条都依赖 Blender MCP。隔离三原则（技能「操作 5.1」）：新建独立场景 `PetCat` +
> 专属集合 `PetCat`，**禁止** `read_factory_settings` / `select_all` / 全局删灯。
> 造型可只读参考 `/tmp/petcat/build_cat.py`（本轮跑通过的脚本），但入库脚本要重写、不依赖该路径。

- [x] 3.1 写 `tools/blender/petcat/build_cat.py` 的造型段：程序化建一只狸花加白小猫
      （椭球躯干、球头、锥耳、口鼻、胶囊四肢、分 3 段的尾巴、白色胸腹块），
      3 个 Principled BSDF 材质（狸花棕 / 白 / 粉鼻，**不建贴图、不建 UV**），面数 ≤8000 三角。
      **验证**：`blender_client.py --file tools/blender/petcat/build_cat.py` 后
      `--scene-info` 列出 PetCat 集合里的对象；`--screenshot /tmp/petcat_v1.png` 后用 Read 看图，
      确认"狸花加白小猫"这个辨识度成立（不像就改脚本重跑，别手工改模型）。
- [x] 3.2 定朝向/原点/尺度：猫头朝 **−Y**（导出 yup 后即 glTF 的 +Z，正面朝相机）、
      世界原点落在四爪着地平面中心（z=0）、整体高 ≈0.25m。
      **验证**：脚本里 `--exec` 打印根对象的世界包围盒（min.z ≈ 0、中心 x/y ≈ 0）；
      导出一版后在 three.js 里先做一次"正面朝向"确认（或在 6.5 真机验收时确认没有躺倒/背对）。
- [x] 3.3 写 10 个 Action，名字**逐字**为：`sit` / `groom` / `tilt` / `sleep` / `stand` /
      `look-back` / `paw-play` / `stretch` / `crouch` / `side-sit`（对应 10 张参考图，见 design D6 的表）。
      每个 Action 只对分件节点的 `rotation_euler`/`location` 打关键帧，**首尾帧相同**（可循环）、
      30fps、时长 1.5–3s，`action.use_fake_user = True`；每个 clip 都带尾尖/耳朵的微幅循环（不要做成静帧）。
      **验证**：`--exec` 打印 `len(bpy.data.actions) == 10` 与每个 action 的 `frame_range`（时长落在 1.5–3s）。
- [x] 3.4 导出段：`bpy.ops.export_scene.gltf(collection="PetCat", use_selection=False, export_format="GLB",
      export_yup=True, export_apply=True, export_animations=True, export_animation_mode="ACTIONS",
      export_optimize_animation_size=True, export_skins=False, export_texcoords=False,
      export_normals=True, export_materials="EXPORT", export_vertex_color="NONE")`
      → `frontend/public/models/pet-cat.glb`。
      **验证**：导出后立刻解析 GLB 的 JSON chunk（与护栏 6.1 同一段逻辑）：`animations` 恰 10 个且名字
      与 3.3 的清单逐字相等、`skins` 为空、无 `images` 键、文件 ≤1.5MB。
- [x] 3.5 渲染缩略图：`sit` 姿态 + 正交相机 + `scene.render.film_transparent = True` + EEVEE，
      384×416 RGBA PNG → `frontend/public/models/pet-cat-thumb.png`（落地影**不**烘进图里）。
      **验证**：Read 打开 PNG 确认透明底、猫居中、不裁边；文件 ≤200KB。
- [x] 3.6 按 `blender-operation` 技能「六、操作技能收录及迭代」把本次可复用经验收录进 SKILL.md
      （至少：分件层级替代蒙皮的取舍、Action 名 = glTF animation 名的导出模式选择、
      `export_animation_mode="ACTIONS"` + `use_fake_user` 的坑），并按「十、版本记录」追加一行
      （整行同一物理行、①②③ 编号、单元格内不换行）。**验证**：SKILL.md 版本表新增一行且版本号递增。

## 4. 前端渲染层（`frontend/src/lib/pet.ts`、`lib/pet-model.ts`、`views/Pet.vue`）

- [x] 4.1 `frontend/src/lib/pet.ts`：`PetKind` 增 `Model: 'model'`（**不加 Go 侧没有的键**，
      parity 护栏双向校验）；追加常量 `PET_MODEL_CLIPS`（10 个，顺序同 design D6 表）、
      `PET_MODEL_IDLE_CLIP = 'sit'`、`PET_ANIM_CLIP`（9 个 PetAnim → clip）、
      `PET_MODEL_IDLE_CLIPS`（6 个：groom/sleep/stand/look-back/crouch/side-sit）、
      `PET_MODEL_IDLE_SWAP_MS = 12000`、`PET_MODEL_FPS = 60`、`PET_MODEL_IDLE_FPS = 30`、
      `PET_MODEL_MAX_DT_MS = 100`、`PET_MODEL_PIXEL_RATIO_MAX = 2`。
      既有常量的**取值一律不动**。
      **验证**：`cd frontend && npm run typecheck`；`go test ./internal/guard -run TestFrontendMirrorsMatchGoSourceOfTruth`
      的「宠物素材形态」子用例通过（Go 与 TS 都有 `Model`）。
- [x] 4.2 新建 `frontend/src/lib/pet-model.ts`：`createPetModel({canvas, url})` → `PetModelHandle`
      （`clips` / `setClip` / `setFocused` / `dispose`）。内含：`WebGLRenderer({alpha:true, antialias:true,
      premultipliedAlpha:true, powerPreference:'low-power'})` + `setClearColor(0x000000, 0)` +
      `setPixelRatio(min(dpr, PET_MODEL_PIXEL_RATIO_MAX))`；`OrthographicCamera` + `Box3` 自动 fit
      （center.x/z 归零、min.y 对齐 0、按 192:208 算视锥、留 8% 边距）；半球光 + 一盏方向光，
      **不开 shadowMap**；`AnimationMixer` + `LoopRepeat` + 180ms 交叉淡入；
      rAF 节流（聚焦 `PET_MODEL_FPS` / 失焦 `PET_MODEL_IDLE_FPS` / `document.hidden` 直接 return）、
      `dt` 夹到 `PET_MODEL_MAX_DT_MS`；自己 `fetch(url)` → `res.ok` → `arrayBuffer()` →
      `GLTFLoader.parse()`；`dispose()` 释放 geometry/material/renderer 并 `forceContextLoss()`。
      光照颜色用 `0xffffff` 这类数值常量并在注释里写明"光照参数不是品牌色"（不要写 `#rrggbb`，eslint 会红）。
      **验证**：`npm run typecheck`；`cd frontend && npx eslint "src/**/*.{vue,ts,js}"` 无报错。
- [x] 4.3 `frontend/src/views/Pet.vue`：加 `mode === 'model'` 分支——模板里在 `image` 分支之后、
      SVG 之前插 `<canvas v-else-if="mode === 'model'" ref="modelCanvasRef" class="pet__canvas pet__canvas--model" />`，
      样式上 `.pet__canvas--model` 必须 `pointer-events: none`（与 `.pet__canvas` 同一约束，拖拽命中仍落在 `.pet__art`）。
      新增 `loadModelPack(id, pack)`：**动态** `await import('../lib/pet-model')`（写在函数里，**禁止顶层 await**）、
      先 `mode.value = 'model'` 让 canvas 出现再 `nextTick()` 取 ref、`new URL(pack.model_path, document.baseURI).href`
      组 URL、失败一律回落 `mode.value = PetKind.Builtin`（小满）并 `logWarn`。
      `loadPetArt` 里**删掉 `id === PetKind.Builtin` 这个短路**（它把"形态"当"ID"用，两个内置包之后必然出错），
      改为一律 `GetPetPack` 取 `kind` 再分发到 builtin/sprite/image/model 四支。
      `loadPetArt` 顶部与 `onUnmounted` 里都要 `disposeModel()`（含取消轮换计时器）。
      **验证**：`npm run typecheck`；真机——默认启动看到 3D 猫；`make dev` 切到图集包/单图包/小满来回切 10 次
      不出现黑屏（上下文泄漏的症状）。
- [x] 4.4 `Pet.vue`：在 `setAnim()` 这个**唯一收口**里（改完 `anim` 之后）调用 `syncModelClip()`，
      不要在 5 个调用点各加一次。`syncModelClip()` 做三件事：① 用 `resolveClip(anim, available)`
      得到 `{clip, missing}`（缺 clip 回落 `PET_MODEL_IDLE_CLIP`，一个都没有则视为资产不可用回落小满）；
      ② 调 `handle.setClip(clip)`；③ 管轮换计时器——`anim === idle` 且模型就绪时确保有一个
      `PET_MODEL_IDLE_SWAP_MS` 计时器，到点从 `PET_MODEL_IDLE_CLIPS` 里挑一个 **≠ 当前** 的播放；
      非 idle 立即 `clearTimeout`；回到 idle 先播 `sit` 再重新计时。
      **验证**：真机——待机等 12s 观察姿态切换且不与当前重复；制造一条到点提醒，`waiting` 期间等 12s
      确认姿态不被轮换打断；零位移点击后 900ms 回到 `sit`。
- [x] 4.5 `Pet.vue`：徽记条件从 `mode === PetKind.Image` 放宽为
      `mode === Image || (mode === Model && missing)`（`missing` 来自 4.4 的解析结果），
      模板里的 `imageBadge` 相应改名为 `stateBadge`（语义已不是"单图专属"）。
      **验证**：把 GLB 临时换成只含 `sit` 的版本后启动，制造一条提醒 → 右上角出现 `!` 徽记；
      换回完整 GLB 后 `waiting` 不再出现徽记（有 `tilt` clip）。
- [x] 4.6 `Pet.vue`：模型就绪时 `logInfo('宠物 3D 模型已就绪', { pack, clips })`；
      三条失败路径（fetch 失败 / 解析失败 / 无 WebGL）各打一条 `logWarn`，
      文案里**必须**出现"已退回内置形象"这个可被 grep 的短语（冒烟脚本靠它判失败），
      且**不得**包含绝对路径或 base64。
      **验证**：`make dev` 后 `tail` 数据目录的 `app.log` 能看到「3D 模型已就绪」；
      临时把 `frontend/dist/models/pet-cat.glb` 改名后重启，日志出现回退 warn。

## 5. 设置页（`frontend/src/views/Settings.vue`）

- [x] 5.1 卡片墙对 `kind === PetKind.Model` 显示静态缩略图（`new URL(pack.model_thumb_path, document.baseURI).href`，
      `<img>` 而不是 `petThumbStyle` 的 background 方案），**不要**为缩略图初始化 WebGL；
      `refreshPetThumbs` 里跳过 `kind === Builtin || kind === Model` 的包（否则会给内置包打出两条
      无意义的 `GetPetImage` 错误日志）；缩略图取不到时卡片仍显示（占位 + 名称）。
      **验证**：`make dev` 看卡片墙——`builtin-cat` 卡片有图、`builtin` 仍是水滴 SVG；
      点 `builtin-cat` 保存后 4 秒内宠物窗口切到 3D 猫（不重启应用）。

## 6. 护栏、冒烟与文档（`internal/guard/petmodel_test.go`、`scripts/`、`Makefile`、`docs/map.md`）

- [x] 6.1 新增 `internal/guard/petmodel_test.go`：解析 `frontend/public/models/pet-cat.glb` 的 JSON chunk
      取 `animations[].name` 集合，与 `frontend/src/lib/pet.ts` 的 `PET_MODEL_CLIPS` 双向比对；
      再断言 `PET_ANIM_CLIP` 的 9 个值都 ∈ 清单、`PET_MODEL_IDLE_CLIPS` ⊂ 清单且与 `PET_ANIM_CLIP` 值集不相交。
      **解析到 0 个 animation 或 0 个条目必须 `t.Fatal`** 并提示"写法可能已变更，请同步更新护栏解析规则"
      （铁律 5：护栏必须感知自己瞎了）。解析方式沿用 `parity_test.go` 的行级正则（不引第三方解析器）。
      **验证**：`go test ./internal/guard -run TestPetModel` 通过；故意把 TS 里某个 clip 名改错一个字，护栏变红。
- [x] 6.2 同文件再加两条：① 两个资产文件存在、GLB ≤1.5MB、`skins` 为空、无 `images`（2026-12-29 重建为单网格蒙皮版后改为断言 `skins == 1` 且 `joints` 非空，见 optimize-pet-cat-model D22）；
      ② 用既有 `parseGoConstValues(t, "internal/service", "petModelAsset", "")` 取 `petModelAssetPath`
      （缩略图用 `"petModelThumb"`），断言 `frontend/public/<值>` 存在——把 Go 下发的路径与磁盘文件绑死。
      **验证**：`go test ./internal/guard -run TestPetModelAsset` 通过；把 GLB 挪走一个目录，护栏变红。
- [x] 6.3 新增 `scripts/smoke-pet-model.sh` + `Makefile` 的 `smoke-pet` 目标（`##` 注释进 `make help`）：
      复用 `scripts/smoke.sh` 的构建/启动/清理骨架，断言数据目录 `app.log` 里**有**「宠物 3D 模型已就绪」
      且**没有**「已退回内置形象」；退出码非 0 即失败。
      **验证**：`make smoke-pet` 退出码 0（可重复执行）；故意改坏 `pet-cat.glb` 的路径后再跑，脚本失败。
- [x] 6.4 `docs/map.md` 更新：`frontend/src/lib/pet-model.ts`（3D 渲染层）、
      `frontend/public/models/`（内置 3D 资产）、`tools/blender/petcat/`（资产生产脚本）、
      `internal/guard/petmodel_test.go`（clip 与资产护栏）、`scripts/smoke-pet-model.sh`。
      **验证**：`grep -n "pet-model" docs/map.md` 有命中。
- [x] 6.5 真机验收（人工，验收结论：**通过（含待人工确认）**；资产已重建为单网格蒙皮 15 clip，D22 真机反馈覆盖渲染与状态切换；待人工确认项：④ 失焦 30fps 下 CPU 实测值、⑤ 10 次来回切形象不黑屏、⑦ 断模型资产回落小满，其余由用户真机使用与安装后启动日志覆盖）。原清单：① 透明背景无黑边/灰底；② 待机轮换 12s 一次且观感不抽卡；③ 提醒→`tilt`、点击→`paw-play`、打卡→`stretch` 三条切换都成立（D22 后点击改为摸头、`stretch` 为庆祝）。（已记录于 state.md）
