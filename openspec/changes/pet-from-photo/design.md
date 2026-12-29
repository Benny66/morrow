# design — 一张图变成桌面宠物

## 上游 API 核实（本次逐页读过官方文档，非凭记忆）

### 火山方舟 Seedream（阶段 2 用）

| 项 | 核实结果 |
|---|---|
| 端点 | `POST https://ark.cn-beijing.volces.com/api/v3/images/generations`，`Authorization: Bearer $ARK_API_KEY` |
| 必填字段 | `model`（Model ID 或推理接入点 `ep-*`）、`prompt` |
| 图片输入 | `image`：`string[]`，URL 或 `data:image/<fmt>;base64,`（格式名必须小写） |
| 尺寸 | `size`：档位 `1K`/`1.5K`/`2K`，或像素区间 `[1280x720, 2048x2048x1.1025]` |
| 透明背景 | **`background`：`auto` / `transparent` / `opaque`**（5.5 默认 `auto`，5.0 pro/flash 默认 `opaque`） |
| 输出格式 | `output_format`：`png`（5.5 默认）/ `jpeg` |
| 返回 | `response_format`：`url`（文档示例均为此）→ `data[].url` / `data[].size`；另有 `usage` |
| 水印 | `watermark: false` 可关 |
| 组图 | `sequential_image_generation`（`auto`/`disabled`）+ `_options`，**仅 4.0 系 / 4.5 / 5.0-lite** |

模型能力对照（决定选型的那几行）：

| | Seedream 5.5 | 5.0 pro | 5.0 flash | 4.0 |
|---|---|---|---|---|
| Model ID | `doubao-seedream-5-5-261028` | `doubao-seedream-5-0-pro-260628` | `doubao-seedream-5-0-flash-260915` | `doubao-seedream-4-0-260415` |
| 图生图 | ✓ ≤10 张参考图 | ✓ ≤10 张 | ✓ ≤10 张 | ✓ ≤14 张 |
| 原生 RGBA（图生图） | ✓ **输入图无需透明通道** | ✓ **仅支持输入 1 张带透明通道的 PNG** | 同左 | ✗ |
| 输出格式 | png / jpeg | png / jpeg | png / jpeg | **仅 jpeg** |
| 组图 | ✗ | ✗ | ✗ | ✓ |

**结论：锁 Seedream 5.5。** 理由见 D6——5.0 pro/flash 的图生 RGBA 要求"输入一张透明 PNG"，
而用户给的是带背景的手机照，这正是我们要解决的问题本身（鸡生蛋）；4.0 只出 jpeg。

### Wails v3 / 本仓既有能力

| 能力 | 现状 | 备注 |
|---|---|---|
| 选文件 | `dialog.SelectFile(app, title)`，**无扩展名过滤** | 需补一个带 `Filters` 的变体；`OpenFileDialogStruct` 的过滤方法名**待核实** |
| 文件拖放 | **未核实** | 需读 v3 模块缓存确认窗口级拖放 API 与回调签名，再定"拖入即换装"的接线方式 |
| 精灵图传输 | `GetPetSprite` 返回 data URI，上限 8MB（`maxPetSpriteBytes`） | `image` 模式复用同一条通道 |
| 前端渲染 | `Pet.vue` 的 `mode: 'builtin' | 'sprite'` | 加第三值 `'image'` |
| 设置轮询 | `PET_SETTINGS_POLL_MS = 4000` | 换形象靠轮询对齐，无需新增事件 |
| 绑定护栏 | `internal/guard/bindings_test.go` 只解析 `app.go` | 新绑定方法**必须**写在 `app.go` |

## Decisions

### D1 用 `kind` 表达形态，不新增 `source`

`source` 现在表达"包从哪来"（`builtin` / `codex` / `imported`），`kind` 表达"怎么渲染"
（`sprite` / `image`）。两者正交：将来 codexpet 生态若出现单图包，`source=codex` +
`kind=image` 也说得通。缺 `kind` 一律视为 `sprite`，**老包零改动、codex 通道不碰**。

### D2 `image` 包的磁盘契约

```
pets/<id>/
  pet.json      { "kind": "image",
                  "displayName": "咪咪",
                  "images": { "idle": "idle.png", "happy": "happy.png", "blink": "blink.png" },
                  "motion": { "bob": 0.02, "sway": 1.0 } }
  idle.png      必需——缺它这个包不成立
  happy.png     可选——庆祝/清空待办时切
  blink.png     可选——只有眼睛闭合、其余像素与 idle 同源，用于眨眼
```

`idle` 缺失必须让这个包**读不出来**（跳过并留日志），不能静默降级成一只看不见的宠物。
`motion` 是可选的白名单数值，越界回落默认（与 `PetScaleValue` 的夹取风格一致）。

### D3 动效分四层，前三层不联网

```
L4 眨眼        blink.png 与 idle.png 交替 + 随机间隔          可选、逐包声明
L3 状态徽记    !/zzz/汗滴/爱心，SVG 覆盖在图右上角            ← 补单图缺失的表情
L2 落地影      filter: drop-shadow(0 6px 8px …)              ← 跟随 alpha，零成本
L1 整体动作    breathe(scaleY 1↔1.02) / sway / hop / tumble   ← 纯 CSS transform
```

**L1 只有整体变换**，所以状态语义必须整体搬到 L3：`waiting` / `failed` 靠徽记 + 气泡文案
区分，而不是靠姿态。这是单图方案的固有天花板，接受它、不假装能绕过。

### D4 抠图分三档，明确不引入 cgo

| 档 | 输入 | 手段 | 成本 |
|---|---|---|---|
| ① | 已是透明 PNG | 直接收 | 0 |
| ② | 白底 / 纯色背景 | 四角取色 → 容差泛洪 → 边缘羽化（纯 Go，标准库） | ~200 行 |
| ③ | 真实场景照片 | **不自动抠**：进入交互式擦除（canvas 魔棒 + 画笔擦/补），或推荐走 D6 的生成通道 | 前端 |

**实现偏差（2026-11-26，实现后回填）**：去背最终**没有**落在前端 canvas，而是落在
Go 侧（`internal/service/pet_image.go`）。原因是拖放这条入口只有磁盘路径、没有 canvas：
写在 JS 里就得再写一遍 Go 实现，两套泛洪迟早给出不同的边缘（不报错，只是"看起来怪"）。
现在的分工是：前端只把图缩到能过 IPC（传输约束），归一化（尺寸 + 去背）只有一处。
「交互式擦除」仍留在前端（3.2 未做）——它天然是交互，不属于归一化。

**为什么否决 macOS Vision 前景遮罩（虽然它质量最好）**：调 Vision 必须开 cgo，而本仓
选纯 Go SQLite（`deps.yaml` 明写"无 CGO，跨平台交叉编译零痛苦"）正是为了 `CGO_ENABLED=0`
的编译矩阵。为一个可选功能翻转全仓构建前提，代价与收益不成比例。

交互式擦除反而是更好的产品解：跨平台一致、零原生代码、用户擦两下就干净，且**不假装全自动**。

### D5 入口：卡片墙 + 拖入，主路径不是设置页

```
形象
┌─────┐ ┌─────┐ ┌─────┐ ┌─────┐ ┌──────────┐
│ 小满 │ │ 咪咪 │ │ 阿黄 │ │ …   │ │ ＋ 用自己的│
│(内置)│ │(图) │ │(图) │ │     │ │   图片    │
└─────┘ └─────┘ └─────┘ └─────┘ └──────────┘
```

缩略图由 `GetPetSprite` 的同一份 data URI 渲染（避免第二条取图通道）。拖入是**零解释**
的入口：把 PNG/JPEG 拖到宠物身上就换装，比任何向导都短——两者共用同一条导入管线。

### D6 阶段 2 锁 Seedream 5.5，独立于聊天 AI 的配置

```jsonc
{ "image_base_url": "https://ark.cn-beijing.volces.com/api/v3",
  "image_model":    "doubao-seedream-5-5-261028",
  "image_api_key":  "…" }
```

不复用 `ai.Settings`：那是 `chat/completions` 的形状（`DefaultBaseURL` 指向 DeepSeek），
路径、请求体、返回体全不同。复用会逼出 `if isImage` 分支——一件规则两个实现。

请求定型（一次调用出一张透明立绘）：

```jsonc
{ "model": "doubao-seedream-5-5-261028",
  "prompt": "<统一模板：保留主体特征，收成单个角色，透明背景>",
  "image":  ["data:image/jpeg;base64,…"],
  "background": "transparent",
  "output_format": "png",
  "size": "2K",
  "watermark": false,
  "response_format": "url" }
```

`response_format` 文档只给了 `url`：拿到 url 后需**再下载一次**再落盘。下载必须带超时
（`internal/ai` 的 60s 量级）与体积上限，且只接受 `https`。

### D7 一次生成 idle，多姿态是后续增量

第一版只生成 `idle`：失败面最小、成本最低、链路最短。`happy` / `blink` 用**同一张参考图**
再调一次（5.5 主打多轮编辑一致性），作为第二版增量——不进 v1 的验收范围。

### D8 隐私边界：每次显式同意，不做常驻开关

本应用到处写着"数据只存本机，不上传"（久坐、应用画像）。宠物生成是**唯一**例外，
所以它不能是一个藏在设置里的开关，而必须是**每次动作前的确认**：

- 确认文案点名去向："照片将发送至火山方舟（字节跳动）用于生成形象，不会上传到其他服务器"
- 生成结果落本机后即完成，不做云端留存（我方无服务端）
- 日志**禁止**记录 base64、图片绝对路径、API Key（沿用 `internal/ai` 的既有纪律）

### D9 窗口几何：v1 不动尺寸

`petBaseWidth=240` / `petBaseHeight=380` 与 `PET_DOCK_PEEK_PX` / 贴边收起几何耦合，
`overflow: hidden` 会从顶部裁掉气泡。故 v1 **保持固定窗口**，把任意宽高比的图片
`object-fit: contain` 进 192×208 的内容区；只有当图片极端竖长导致宠物过小时，才考虑
按比例加宽内容区——那是独立议题，不与本变更捆绑。

### D10 体积与落盘

手机原图 3000×4000 直接 base64 过 IPC 会卡死窗口。管线在**前端**先缩（canvas，长边
≤1024、PNG），把 data URI 交给绑定方法落盘。好处是彻底绕开 Go 侧解码 webp 的新依赖
（标准库无 webp 解码器），并且擦除结果天然就是这个形状。

约束沿用以有的 8MB 上限：`.png` 1024px 立绘通常 300KB~1.5MB，60fps 的 `drop-shadow`
在透明 webview 上需要实测（见 tasks 的验证项）。

### D11 「芽」与成长档位降级

`growthStageClass()` 只在 SVG 里有表达（`pet--growth-*` 改芽的 scale）。`image` 模式
没有芽可长，v1 直接不渲染芽、不改 `growthStage` 判定（判定逻辑唯一真相仍在 Go 侧）。

## Risks

| 风险 | 触发条件 | 处置 |
|---|---|---|
| 单图动效"假" | 用户期待"我的猫活过来"，只得到摇头晃脑的卡片 | L4 眨眼是分水岭；不达标就别宣称"活"，文案说"桌面立牌" |
| 状态读不出来 | waiting 与 failed 只差徽记 | 徽记做形状 + 文字双重编码，不只用颜色 |
| 抠图失败率高 | 真实照片占多数 | ③ 档不硬撑，直接引导交互擦除 / 生成通道，并给"上传透明 PNG"的说明 |
| 生成质量抽卡 | 一张图就出废片 | 保留"再生成一次"；单次成本与失败率写入设置页提示 |
| 透明窗口阴影性能 | `drop-shadow` + 12fps 变换 | 真机实测；不行则退回"半透明椭圆落地影"（固定 SVG，零 blur） |
| 与 codex 通道打架 | codex 目录出现 `kind: image` 包 | 只读、不改写；`kind` 缺失即 sprite，行为不变 |

## 护栏计划（每一条都必须是"会红"的检查）

1. **`kind` 镜像一致**：`PetKind*` 常量与前端 `lib/pet.ts` 的镜像由 `parity_test.go` 双向校验。
2. **`image` 包不许"有清单无图"**：读取时 `idle` 缺失即跳过并告警；加一条 fixture 测试，
   防止某天改成"静默返回空宠物"。
3. **绑定方法位置**：新方法全部写在 `app.go`（`bindings_test.go` 的解析前提）。
4. **日志不落敏感**：一条测试断言 `pet` 相关日志格式化不包含 `base64` / key 字段。
5. **生成请求体形状**：`background=transparent` + `output_format=png` 缺失即失败——
   这两个字段一旦漏了，结果是"一张不透明的图"，不报错、只是难看，正是必须护栏的那类失效。
