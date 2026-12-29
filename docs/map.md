# docs/map.md — 代码导航地图

> 目的：告诉 AI「哪类代码在哪个文件」，先读这里再动手，避免 `find` 全库盲扫。

## 顶层

| 路径 | 内容 |
|---|---|
| `main.go` | 应用入口，wails 启动配置（窗口/绑定/assets/错误格式化） |
| `app.go` | App 结构体与绑定方法（前端可直接调用的 Go 方法都在这） |
| `pet_window.go` | 桌面宠物窗口的建窗参数与尺寸换算（透明 + 置顶 + 位置还原） |
| `pet_cursor.go` | macOS 全局光标邻近感知（读 `pet-mousepos` 采样器 stdout，按距离发 `pet:cursor`；仅 darwin 编译） |
| `pet_bubble.go` | 宠物气泡扩窗的窗口接线（工作区选择、扩窗状态、还原、持久化反算） |
| `pet_bubble_geometry.go` | 气泡扩窗的几何纯函数（底边锚定 / 工作区夹取 / 基础矩形反算） |
| `sit_runtime.go` | 久坐感知运行时：5 秒 tick、Tracker 编排、前台应用采样、气泡/预算、主动休息与锁屏抵扣 |
| `AGENTS.md` | 跨端通用铁律 |
| `CLAUDE.md` | Go 域规范 |
| `frontend/CLAUDE.md` | Vue 域规范 |
| `Makefile` | 统一命令入口 |
| `wails.json` | wails 打包/构建配置 |
| `deps.yaml` | 依赖登记清单（依赖唯一真相，护栏双向校验） |

## Go 侧（`internal/`）

| 路径 | 内容 |
|---|---|
| `internal/model/` | 数据模型 + `AllModels()` 注册表（模型唯一真相） |
| `internal/database/` | gorm + SQLite 连接、模型迁移执行（含 reminders 旧表重建迁移） |
| `internal/service/` | 业务服务层（绑定方法经此访问数据库；`reminder.go` 提醒 CRUD、`quickadd.go` AI 快速添加、`pet.go` 宠物素材包（三种形态 builtin/sprite/image：图集与单图包的读取、导入、单图落盘）、`scenario_template.go` 场景模板实例化、`sit.go` 久坐会话/休息/发言/抵扣/应用画像与原生日聚合） |
| `internal/service/export.go` | 数据库导出：`VACUUM INTO` 一致性快照、可选排除应用/久坐表、POSIX 0600 |
| `internal/appdir/` | **单一真相**：应用数据目录（数据库/配置/日志/崩溃日志同目录） |
| `internal/appinfo/` | 版本/平台/关键路径（版本注入目标见 `scripts/package.sh`） |
| `internal/config/` | `config.json` 读写（主题 + 窗口几何 + 提醒行为 + 桌面宠物） |
| `internal/logging/` | 日志初始化（文件轮转 + 分级）+ Wails logger 适配器 |
| `internal/dialog/` | 原生对话框封装 |
| `internal/reveal/` | 在系统文件管理器中打开目录（跨平台） |
| `internal/tray/` | 系统托盘（macOS 为 no-op，见其包注释） |
| `internal/update/` | GitHub Releases 版本检查：API 优先、`releases/latest` 302 回退；M1 只检查与提示，见 ADR 0013 |
| `internal/crash/` | panic 落盘（供业务显式包裹长驻 goroutine） |
| `internal/apperr/` | **契约**：错误协议（code/message + `Format`） |
| `internal/page/` | **契约**：分页协议（`Request` / `Result[T]`） |
| `internal/event/` | **契约**：事件协议（`<domain>:<action>` + payload） |
| `internal/reminder/` | 本地提醒调度引擎（`schedule.go` 纯时间计算 + `engine.go` 调度循环 + 一次性提醒全局扫描 + `contract.go` 接口与事件载荷 + `BreakProvider` 休息跳过） |
| `internal/sit/` | 久坐领域层：全局时钟/分级空闲/情绪/专注会话/软提醒策略/记忆/文案/类别与对外契约 |
| `internal/scenariotemplate/` | 场景模板唯一真相：5 个内置模板、目录、按目标过滤/按工作时段裁切/目标夹取的纯函数 |
| `internal/ai/` | OpenAI 兼容的最小客户端（计划生成 + `quickadd.go` 一次性/周期草稿解析；`parse.go` 容错 JSON） |
| `internal/guard/` | 架构护栏（以 go test 形式运行，含契约护栏、**前端镜像一致性**护栏、**预警措辞单一出处**护栏 `warning_wording_test.go`，以及 3D 宠物的 clip 与资产护栏 `petmodel_test.go`） |

## 前端（`frontend/src/`）

| 路径 | 内容 |
|---|---|
| `main.ts` | 前端入口（挂载前解析首次引导门禁） |
| `App.vue` | 根组件（完整应用 / 首次引导布局 / 裸页面三态） |
| `components/` | 通用组件（TitleBar 等） |
| `layouts/` | 布局（AppShell：标题栏 + 侧栏 + 内容区） |
| `stores/` | Pinia 状态 |
| `router/` | 路由（hash 模式） |
| `lib/invoke.ts` | **契约**：绑定调用包装（错误归一化 + 耗时采样，镜像 Go 的错误码） |
| `lib/error-report.ts` | **契约**：异常上报（全局兜底 + Vue 错误钩子） |
| `lib/event.ts` | **契约**：事件协议前端镜像（事件名 / payload / `onEvent` 订阅） |
| `lib/page.ts` | **契约**：分页协议前端镜像（类型 / 页大小常量） |
| `lib/reminder.ts` | **契约**：提醒领域前端镜像（事件名 / 载荷 / kind 枚举与展示元数据） |
| `lib/sit.ts` | **契约**：久坐状态/情绪/语气/类别/动作镜像与展示标签（不含应用名） |
| `lib/template.ts` | 场景模板展示文案（提醒日程 / 类型标签 / 下一次计划提醒格式化） |
| `lib/attachment.ts` | 附件展示常量与文件名/类型判断（真正限额在 Go 侧 `ai_input.go`） |
| `lib/pet.ts` | 宠物渲染的单一真相（素材形态 `PetKind` 与槽位 `PetSlot` 的 Go 镜像、图集布局 / 动画行序 / 帧率、单图的呼吸/摇摆/眨眼参数、3D 模型的 clip 清单 `PET_MODEL_CLIPS` 与状态映射 `PET_ANIM_CLIP`） |
| `lib/pet-model.ts` | **3D 渲染层**（`createPetModel`：three.js 的 WebGL 渲染器 / 正交相机自动 fit / `AnimationMixer` 播放 GLB clip / 帧率节流 / `dispose` 释放上下文；只在 `Pet.vue` 里动态 import） |
| `lib/app.ts` | **契约**：应用级事件（`onSecondInstance`）与启动参数 |
| `lib/log.ts` | **契约**：前端日志出口 + 全局错误兜底（唯一正确出口） |
| `composables/` | 组合式函数（`useEvent` 自动解绑、`usePagedList` 列表加载） |
| `styles/` | 设计令牌与主题（tokens / theme / element 覆盖） |
| `views/` | 页面（`make gen` 生成的模块页面落在此处；`Home.vue` 含快速添加/即将到来，`Plan.vue` 计划维护，`Scenarios.vue` 场景与 AI 计划/模板库，`Sit.vue` 久坐时长/休息/抵扣/7 天/按日应用明细与类别纠正，`Welcome.vue` 首次引导，`Pet.vue` 宠物裸页面） |

## 模板与工具

| 路径 | 内容 |
|---|---|
| `_example/` | 模块生成器模板 + 契约用法范例（**非产品页面**） |
| `scripts/set-version.sh` | **版本写入唯一实现**（本地发布与 CI 发布共用） |
| `scripts/build.sh` | **版本注入唯一入口**：读 `build/config.yml` 的 `info.productName` / `info.version`，同时喂给产物与 `-ldflags` |
| `.github/workflows/` | `build.yml`（检查 + 编译矩阵）、`release.yml`（tag 触发自动发布） |
| `scripts/gen.sh` | 模块生成器（`make gen name=<module>`） |
| `scripts/verify-gen.sh` | 生成器端到端验证（`make verify-gen`） |
| `scripts/package.sh` | 打包（dmg / NSIS 安装器） |
| `scripts/release.sh` | 版本号 + 打包 + release 说明 |
| `scripts/smoke.sh` | 冒烟测试（构建 → 启动 → 断言 → 清理） |
| `scripts/smoke-pet-model.sh` | 3D 宠物冒烟（`make smoke-pet`）：隔离数据目录启动，断言 `app.log` 有「3D 模型已就绪」且无回退 |
| `frontend/public/models/` | 内置 3D 资产（`pet-cat.glb`：10 个 animation、无 skin 无贴图；`pet-cat-thumb.png`：卡片墙缩略图）。vite 的 `publicDir` 原样复制进 `dist`，再被根包 `//go:embed` |
| `tools/blender/petcat/` | 内置 3D 猫的**资产生产脚本**（`build_cat.py`：程序化建模 + 12 个 Action + GLB 导出 + 缩略图渲染；改资产只改脚本重跑，不在 Blender 里手工改） |
| `tools/mousepos/main.swift` | macOS 全局光标采样器（25Hz 读 `CGEvent(source: nil)?.location`，编进 `.app` 的 `pet-mousepos`，无 cgo / 无辅助功能权限） |
| `frontend/scripts/check-entry-tla.mjs` | 产物护栏：入口 chunk 含顶层 await 会让打包版白屏（挂在 `npm run build` 之后） |
| `build/darwin/` | macOS 打包资源（Info.plist、dmg 背景模板） |
| `build/windows/` | Windows 打包资源（manifest、NSIS 脚本） |

## 自动生成（勿手改）

| 路径 | 内容 |
|---|---|
| `frontend/bindings/` | wails 自动生成的 Go↔TS 绑定，由 `wails3 generate bindings -clean=true -ts -i` / `make dev` / `make build` 重新生成 |
| `frontend/dist/` | 前端构建产物 |

## 规约与规格

| 路径 | 内容 |
|---|---|
| `openspec/specs/` | 能力规格基线（唯一真相） |
| `openspec/specs/sit-awareness/spec.md` | 久坐感知/应用画像/软提醒/记忆/数据控制能力基线 |
| `openspec/changes/` | 进行中的变更提案 |
| `docs/specs/` | `to-spec` 产出的规格说明书（供拆任务） |
| `docs/competitive-analysis.md` | 第一轮竞品差异与基础能力补齐的取舍（2026-10） |
| `docs/competitive-analysis-round2.md` | 第二轮竞品差异、用户痛点证据与功能候选（2026-10） |
| `docs/specs/2026-10-20-baseline-parity.md` | 本轮规格：智能免打扰 + 场景化休息模式 + 桌面集成（P0/P1） |
| `docs/specs/2026-10-21-uninterrupted-slice.md` | 「不被打断」切片规格：演示模式 + 自然停顿顺延 |
| `docs/specs/2026-10-21-pet-bubble-expansion-and-refresh.md` | 宠物气泡扩窗 + 打卡刷新 + 休息结算规格 |
| `docs/specs/2026-10-21-scenario-templates-and-onboarding.md` | 场景模板 + 首次引导规格（旧版三步；现行为四步，见 `CONTEXT.md`） |
| `docs/specs/2026-10-22-sit-awareness-and-sassy-pet.md` | 久坐感知 + 应用使用画像 + 毒舌宠物 + 久坐页规格 |
| `docs/adr/` | 不可逆决策记录（如一次性提醒独立于场景） |
| `CONTEXT.md` | 领域术语表（一次性 / 每日单点 / 快速添加等） |
| `docs/代码规范.md` | 命名与管道契约的编码约定 |
| `docs/脚手架搭建经验.md` | 基座方法论（从零搭新基座时读） |
