# pet-from-photo — 一张图变成桌面宠物

## Why

现在的「宠物自定义」不是难用，是**只有素材工人能用**。

设置页的链路是：`形象下拉框 → 导入宠物包… → 原生选文件`，而选中的文件必须是一个
codexpet 生态的素材包：`pet.json` + `spritesheet.webp`，图集规格为单帧 192×208、
8 列 × 9 行（整图 1536×1872）、行序固定、背景透明。这条规格写在
`frontend/src/lib/pet.ts` 里，是**外部约定**，不是我们的产品契约——但用户被要求直接满足它。

于是出现了三重门槛叠在一起：

| 门槛 | 具体表现 |
|---|---|
| 发现成本 | 得先知道素材从哪来（设置页脚注指向 codexpet.top），还得看懂"宠物包"这个概念 |
| 格式门槛 | 72 帧图集、固定行序、透明背景——这是素材生产，不是配置 |
| 无预览 | 下拉框只有名字，选错了看不到效果，只能去桌面窗口看 |

而用户手里真正有的东西是一张照片：自家的猫、狗、小孩。**两者交集为空。**

这解释了一个反直觉的现象：功能"有"，但用户"不会用"——因为我们在要求他先成为素材作者。

## What Changes

核心判断：**不要把用户素材硬塞进 8×9 图集，而是给渲染层补第三种形态。**

`Pet.vue` 现有两种渲染模式（`builtin` 程序化 SVG / `sprite` canvas 画图集），加第三种
`image`（单图 + 程序化动效）是补位而不是入侵——它比 sprite 模式还简单（无图集布局、无帧循环）。

| # | 变更 | 形态 |
|---|---|---|
| 1 | 素材包新增 `kind: "image"` | `pet.json` 增 `kind` / `images` / `motion` 字段；缺 `kind` 视为 `sprite`，老包零改动 |
| 2 | 单图动效四层 | L1 整体变换（呼吸/摇摆/跳）+ L2 drop-shadow 落地影 + L3 状态徽记 + L4 可选眨眼图 |
| 3 | 导入入口重做 | 形象改成**预览卡片墙** + 末位「＋用自己的图片」；**支持把图片拖到宠物身上直接换装** |
| 4 | 本地抠图 | 边缘泛洪（白底/纯色，纯 Go）+ 交互式擦除（canvas 魔棒 + 画笔）；不引入 cgo |
| 5 | 可选：火山方舟 Seedream 生成 | 一张手机照 → 透明背景立绘（`background: transparent`），独立于聊天 AI 的一套配置 |
| 6 | 状态可读性降级方案 | `image` 模式不显示「芽」，成长档位改为徽记表达；不改 `growthStage` 判定 |

## Capabilities

### New Capabilities

- `pet-appearance`: 宠物形象的能力契约——三种素材形态（builtin / sprite / image）、
  `image` 包格式、动效分层、导入入口与抠图分档、以及「照片何时离开本机」的隐私边界。

### Modified Capabilities

无。宠物配置（`PetSettings`）与久坐/提醒行为不变；`sprite` 与 `codex` 通道原样保留。

## Impact

- Affected specs: `pet-appearance`（新增）
- Affected code:
  - `internal/service/pet.go`（`kind` 解析、`image` 包校验、导入归一化）
  - `internal/config/config.go`（`PetSettings` 不变；新增独立的图像模型配置字段）
  - `internal/ai/` 或新包（Seedream 调用；与聊天客户端同构，不复用 `chat/completions`）
  - `app.go`（新绑定方法，全部落在此文件——`internal/guard/bindings_test.go` 只认它）
  - `frontend/src/lib/pet.ts`（动效参数与 `kind` 镜像，受 `parity_test.go` 双向校验）
  - `frontend/src/views/Pet.vue`（第三种渲染模式 + 拖放接收）
  - `frontend/src/views/Settings.vue`（形象卡片墙 + 生成流程）
- 依赖：阶段 1 **不新增任何依赖**（PNG/JPEG 走标准库 `image`，webp 输入暂不支持）；
  阶段 2 只走标准库 `net/http`（与 `internal/ai` 一致）。
- 隐私：这是本应用**唯一**会把用户照片送出本机的路径，按「每次显式同意」设计，不做开关。

## Non-goals

- **不自动生成 8×9 图集。** 72 帧、跨帧同角色、透明、精确网格，当前模型稳定做不到；
  产出会是 72 个长得像的陌生人。产品需要的是「状态看得出来」，不是帧数。
- 不做 Live2D 式部位分割（头/身/肢独立骨骼）——工程量大一个数量级。
- 不做视频转帧（体积、解码器、成本都不划算）。
- 不改变宠物窗口的贴边收起几何（`PET_DOCK_PEEK_PX` / `petDockPeekPx` 联动太脆）。
- 不做宠物形象市场/在线素材库。
