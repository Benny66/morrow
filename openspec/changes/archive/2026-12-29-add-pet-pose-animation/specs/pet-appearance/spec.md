## ADDED Requirements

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
