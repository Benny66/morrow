# tasks — pet-from-photo

> 分三段交付，每段都能独立验收：阶段 1 结束时"上传一张图就能用"，且**零网络零密钥**；
> 阶段 3 才引入火山方舟。阶段 0 的三项核实必须先做完——其中两项的结论会改动接线方式。
>
> **进度（2026-11-26）**：阶段 1、本地抠图（3.1/3.3）与拖入即换装（3.4）已完成，
> `make test` / `make lint` / `make build` 全绿。剩余：交互式擦除（3.2）、
> 火山生成（4.x）、真机验收（5.6/5.7）。

## 0. 先核实（结论会改设计，不做完别动代码）

- [x] 0.1 读 wails v3 模块缓存，确认**窗口级文件拖放** API 与回调签名。
      **结论**：`WebviewWindowOptions.EnableFileDrop = true` + Go 侧
      `win.OnWindowEvent(events.Common.WindowFilesDropped, cb)`，
      `event.Context().DroppedFiles()` 给真实路径；前端靠 `data-file-drop-target`
      标记落点。macOS 由原生层调用 `HandlePlatformFileDrop`（Windows 走 WebView2）。
      故"拖入即换装"可实现，接线留到 3.4
- [x] 0.2 确认选文件的扩展名过滤方法名。
      **结论**：不需要——上传走 HTML `<input type="file" accept>`（前端还要读像素做去背），
      `dialog.SelectFile` 只服务于"导入现成宠物包"那条老路径，保持无过滤
- [ ] 0.3 实测 `background: transparent` 的返回图是否真带 alpha（用一张带背景的猫照跑一次），
      并确认 `response_format` 是否只支持 `url`（需要 ARK_API_KEY）
- [ ] 0.4 真机实测：透明窗口里 192×208 的 PNG + `drop-shadow` + 12fps `transform` 的帧率与 CPU；
      不达标就地改方案（退回固定 SVG 椭圆落地影）

## 1. 契约与 Go 侧能力（阶段 1 前半）

- [x] 1.1 `internal/service/pet.go`：新增 `PetKindBuiltin/Sprite/Image` 常量（单一真相），
      `PetPack` 增 `Kind` / `Slots` / `Motion`，保留 `HasSprite` 兼容
- [x] 1.2 `petManifest` 增 `kind` / `images` / `motion`；`parsePetManifest` 按现有"宽松 + 别名兜底"
      风格解析，**缺 `kind` 视为 sprite**
- [x] 1.3 `image` 包校验：`images.idle` 必存在且非空、≤ 8MB、经 `resolveInside` 防穿越；
      不满足则跳过该包并 `slog.Warn`（不允许"有清单无图"）
- [x] 1.4 导入管线扩展：新增 `ImportPetImage(appName, dataURI, displayName)`——接 data URI
      而不是文件路径（图片是前端裁/去过背的产物，磁盘上没有原文件）；目录重名不覆盖，
      自动加 `-2`/`-3` 后缀
- [x] 1.5 新增绑定方法（全部写在 `app.go`，错误只经 `apperr`）：
      `GetPetPack`（形态查询）/ `GetPetImage`（按槽位取图）/ `ImportPetImage`；
      `GetPetSprite` 改为委托 `GetPetImage`，取图逻辑只有一处
- [x] 1.6 `pet_bubble_geometry` / `pet_window` 未改动；单图模式沿用 240×380 与 192×208 的内容区

## 2. 前端渲染与入口（阶段 1 后半）

- [x] 2.1 `frontend/src/lib/pet.ts`：`PetKind` / `PetSlot` 镜像常量、单图动效参数
      （呼吸周期、摇摆基准角、眨眼间隔上下界）、`PET_IMAGE_DEFAULT_MOTION`
- [x] 2.2 `Pet.vue`：`mode` 增 `'image'`；`<img>` + `object-fit: contain` +
      `filter: drop-shadow(var(--pet-art-shadow))`；L1 动效复用既有 `pet--waiting/waving/jumping` 类
- [x] 2.3 `Pet.vue`：L3 状态徽记（`!` / `✓` / `…` / `×`），形状+字形双编码；
      `image` 模式不渲染芽、不挂 `growthStageClass` 的颜色语义（档位仍由后端算）
- [x] 2.4 `Pet.vue`：按 `GetPetPack` 的 `kind` 分流（只在形象 ID 变化时查一次），
      保持 4 秒轮询只对齐设置
- [x] 2.5 `Settings.vue`：形象改为缩略图卡片墙（图集卡片用 `background-size` 只露第一帧）+
      末位「＋用自己的图片」；原「导入宠物包…」保留为高级入口
- [x] 2.6 `Settings.vue`：上传预览弹窗（棋盘格透明底 + 名字 + 去白底开关 + 提示），
      确认后才落盘；交互式擦除见 3.2

## 3. 本地抠图（阶段 2）

- [x] 3.1 前端 canvas：四角取色 + 容差泛洪 + 透明化（白底/纯色），输出带 alpha 的 PNG data URI；
      四角色差过大或吃到不足 8% 时**如实返回"帮不上忙"**，不假装成功
- [ ] 3.2 交互式擦除：前景/背景画笔 + 魔棒点击，实时预览，撤销一步
- [x] 3.3 前端统一缩放：长边 ≤ 1024 再交后端落盘（避免 IPC 卡死；也避开 Go 侧 webp 解码依赖）
- [x] 3.4 拖放接入：`pet_window.go` 开 `EnableFileDrop`；`pet_drop.go` 挂
      `events.Common.WindowFilesDropped`（回调只转发到 goroutine，不在原生事件线程里解码）；
      后端归一化 → 导入 → 复用 `SetPetSettings` 落盘并广播 `pet:appearance`；
      宠物窗口收事件后立即换装，失败时用一条 2.6s 的提示说明原因（不是静默失败）

## 4. 火山方舟 Seedream（阶段 3，可选能力）

- [ ] 4.1 `internal/config`：新增 `image_base_url` / `image_model` / `image_api_key`
      （默认 `https://ark.cn-beijing.volces.com/api/v3` 与 `doubao-seedream-5-5-261028`）；
      `GetImageSettings` 只回脱敏 key（对齐 `GetAISettings`）
- [ ] 4.2 新建 `internal/imagery`（或 `internal/ai/image.go`，择一，不出现两条客户端）：
      标准库 `net/http`，`images/generations`，请求体固定带 `background=transparent` +
      `output_format=png` + `watermark=false`；拿到 `url` 后再下载（超时 + 体积上限 + 仅 https）
- [ ] 4.3 校验返回图确实带 alpha；否则不落盘、返回可重试错误
- [ ] 4.4 同意流：每次生成前的确认弹层，文案点名"发送至火山方舟（字节跳动）"；
      取消即不发请求
- [ ] 4.5 设置页：图像模型配置区（BaseURL/Model/Key/测试连通），未配置时**隐藏**生成入口而不留死路
- [ ] 4.6 日志纪律：`pet` / `imagery` 相关日志不出现 base64、图片绝对路径、密钥

## 5. 护栏与验收

- [x] 5.1 `parity_test.go`：`PetKind` / `PetSlot` 与前端镜像双向校验（改 Go 不同步前端即红）
- [x] 5.2 fixture 测试：`kind: image` 但缺 `idle.png` → 包不可用（防"静默空宠物"）；
      另含路径穿越、同重名不覆盖、清单落盘形状四条
- [ ] 5.3 测试：生成请求体缺 `background`/`output_format` 即失败（防"不透明图静默落盘"，随阶段 3）
- [ ] 5.4 测试：错误信息与日志不含图片数据（断言格式化输出，随阶段 3）
- [x] 5.5 `make lint`（gofmt + 护栏 + vet + ESLint + vue-tsc）与 `make test` 全绿
- [ ] 5.6 前端回归：菜单/夹取不回归（本仓无 pet e2e 脚本，按 5.7 的真机项一次覆盖）
- [ ] 5.7 真机三项：上传→预览→换装、`image` 模式下点击/拖拽/贴边收起、气泡与单图共存不被裁
- [x] 5.8 更新 `docs/map.md`（`pet.go` 的三种形态、`lib/pet.ts` 新增的镜像职责）
- [x] 5.9 接线护栏 `TestPetFileDropIsWired`：窗口开关 / main.go 挂 watcher / 事件名三处缺一即红
      （已做破坏性验证：把 `EnableFileDrop` 改 false，护栏报出的正是"收不到任何拖入事件"）

## 6. 增量（不在 v1 验收范围）

- [ ] 6.1 用同一参考图再调一次生成 `happy`（5.5 多轮一致性），庆祝时切换
- [ ] 6.2 生成 `blink`（只改眼睛区域），开启眨眼
- [ ] 6.3 形象卡片墙支持删除自建形象（`RemovePetPack` 落盘清理）
