// 宠物渲染的单一真相：图集布局、动画行序、帧率、气泡适配的等待窗口。
//
// 为什么集中在这里：Pet.vue（渲染）与设置页（文案提示）都要用同一组数值，
// 而图集布局是【外部约定】——它由 codexpet 生态的素材决定，改了就要连素材一起换。
// 写两遍的结果是某天只改了一处，宠物要么只画半只、要么错行。
//
// 图集规格（v1，codexpet 的 pet.json 里 spriteVersionNumber = 1）：
//   单帧 192×208，8 列 × 9 行 = 整图 1536×1872，每行一套动作、每列一帧循环。

import { eventName, EventAction } from './event'
// 【只导入类型】选片 / 时长两份纯函数在 pet-motion.ts（不 import three / wails / vue，
// 供 node 单测直接 import）。调度表的形状定义在那边，这里只是消费它——反向依赖会让
// 纯函数模块跟着拖进 event.ts → log.ts → wails bindings，node 单测就跑不起来了。
import type { HoldRange, IdleScheduleEntry } from './pet-motion'

/**
 * 宠物素材形态（镜像 Go 侧 `service.PetKind*` 常量，由 parity 护栏双向校验）。
 *
 * 形态回答「怎么画」，与来源（内置 / Codex / 导入）正交：
 *   - builtin：前端 SVG 程序化绘制；
 *   - sprite ：8×9 图集，canvas 按行裁剪；
 *   - image  ：单张静态图 + 本文件里的程序化动效参数；
 *   - model  ：GLB 资产，three.js 实时渲染（见 lib/pet-model.ts）。
 */
export const PetKind = {
  Builtin: 'builtin',
  Sprite: 'sprite',
  Image: 'image',
  Model: 'model',
} as const

/** 素材形态取值类型。 */
export type PetKindValue = (typeof PetKind)[keyof typeof PetKind]

/**
 * 单图素材包的槽位名（镜像 Go 侧 `service.PetSlot*`）。
 *
 * idle 必须存在；happy / blink 是可选增强，缺了只少一种表现，不影响形象可用。
 */
export const PetSlot = {
  Idle: 'idle',
  Happy: 'happy',
  Blink: 'blink',
} as const

/** 槽位取值类型。 */
export type PetSlotValue = (typeof PetSlot)[keyof typeof PetSlot]

/**
 * 去背结果（镜像 Go 侧 `service.PetCut*` 常量）。
 *
 * 它不是装饰性的状态码：`not_flat` 与 `already_transparent` 决定界面上那句提示
 * 说什么——说反了用户会一直换图，却永远不知道问题出在背景上。
 */
export const PetCutState = {
  Applied: 'applied',
  AlreadyTransparent: 'already_transparent',
  NotFlat: 'not_flat',
} as const

/** 精灵图单帧宽度（像素）。 */
export const FRAME_W = 192
/** 精灵图单帧高度（像素）。 */
export const FRAME_H = 208

/** 图集列数（每行的帧数）。 */
export const PET_COLS = 8

/** 图集行数（动作数，见 PET_ANIM_ROW）。 */
export const PET_ROWS = 9

/** 整图宽度（= FRAME_W * PET_COLS）。 */
export const PET_SHEET_W = FRAME_W * PET_COLS

/** 整图高度（= FRAME_H * PET_ROWS）。 */
export const PET_SHEET_H = FRAME_H * PET_ROWS

/** 正常播放帧率（12fps 是这批素材设计的节奏）。 */
export const PET_FPS = 12

/**
 * 可见但失焦时的帧率。
 *
 * 【为什么是 8 而不是更低】宠物窗口是 Frameless + AlwaysOnTop 的小窗，启动后
 * 通常拿不到键盘焦点——document.hasFocus() 一开始就是 false，即"失焦"是它的
 * 【常态】而不是例外。若按"失焦 = 可以慢"给到 4fps，宠物从第一眼起就是一顿一顿的，
 * 用户会以为功能卡住了。
 *
 * 真正省电的那一半浏览器已经给了：窗口不可见时 rAF 自动暂停。降帧只需要兜住
 * "可见但失焦"这一种情况，8fps（满帧 12 的 2/3）既省电又保持动作连续。
 * 不要把它调回 4——那不是省电，是让宠物看起来坏了。
 */
export const PET_IDLE_FPS = 8

/**
 * 动画枚举。
 *
 * 取值即语义名（不用数字），因为它在日志、状态机与模板里都要可读；
 * 行号映射见 PET_ANIM_ROW（单一真相）。
 */
export const PetAnim = {
  /** 默认循环：待机呼吸。 */
  Idle: 'idle',
  /** 挥手：点击宠物时的即时反馈。 */
  Waving: 'waving',
  /** 等待你处理：有待处理提醒时（reminder:fired 触发）。 */
  Waiting: 'waiting',
  /** 原地跑。 */
  Running: 'running',
  /** 向右走。 */
  RunningRight: 'running-right',
  /** 向左走。 */
  RunningLeft: 'running-left',
  /** 跳跃：打卡完成 / 待处理清空时的庆祝。 */
  Jumping: 'jumping',
  /** 审阅中：AI 正在生成计划。 */
  Review: 'review',
  /** 失败：AI 失败或提醒被跳过。 */
  Failed: 'failed',
} as const

/** 动画取值类型。 */
export type PetAnimValue = (typeof PetAnim)[keyof typeof PetAnim]

/**
 * 动画 → 图集行号。
 *
 * 【行序是外部约定，不要按"看起来更像"去调换】它来自 codexpet 素材的预览命名顺序
 * （idle / waving / waiting / running / running-right / running-left / jumping /
 * review / failed），换了顺序，宠物就会在"等待处理"时原地跑。
 */
export const PET_ANIM_ROW: Record<PetAnimValue, number> = {
  [PetAnim.Idle]: 0,
  [PetAnim.Waving]: 1,
  [PetAnim.Waiting]: 2,
  [PetAnim.Running]: 3,
  [PetAnim.RunningRight]: 4,
  [PetAnim.RunningLeft]: 5,
  [PetAnim.Jumping]: 6,
  [PetAnim.Review]: 7,
  [PetAnim.Failed]: 8,
}

/** 动画 → 中文标签（仅用于日志与调试，不进界面文案）。 */
export const PET_ANIM_LABEL: Record<PetAnimValue, string> = {
  [PetAnim.Idle]: '待机',
  [PetAnim.Waving]: '挥手',
  [PetAnim.Waiting]: '等待处理',
  [PetAnim.Running]: '原地跑',
  [PetAnim.RunningRight]: '向右走',
  [PetAnim.RunningLeft]: '向左走',
  [PetAnim.Jumping]: '庆祝',
  [PetAnim.Review]: '生成中',
  [PetAnim.Failed]: '失败',
}

/**
 * 芽生长档位（镜像 Go 侧 service.GrowthStage* 数值）。
 *
 * 只镜像数值与类型，**不镜像 growthStage 的判定逻辑**（铁律 1）——
 * 档位由后端计算好返回，前端只做「整数 → CSS class」的纯展示映射。
 */
export type GrowthStage = 0 | 1 | 2 | 3 | 4

/**
 * 把后端返回的档位夹取到 0..4 并生成 CSS class 名。
 *
 * 不含任何完成率阈值判定；夹取只是为了在异常输入下仍能稳定映射到一个合法 class。
 */
export function growthStageClass(stage: number): string {
  const n = Math.min(4, Math.max(0, Math.round(stage)))
  return `pet--growth-${n}`
}

/**
 * 庆祝动画的保持时长（毫秒）。
 *
 * 取值依据：跳跃一行 8 帧 @12fps ≈ 670ms 一轮，播放两轮半足够"看清发生了什么"，
 * 又不会让宠物一直跳着打扰人。
 */
export const PET_CELEBRATE_MS = 1600

/** 挥手动画的保持时长（毫秒）：一轮不到，点到即止。 */
export const PET_WAVE_MS = 900

// ---------------------------------------------------------------------------
// 单图形态（kind = image）
// ---------------------------------------------------------------------------

/**
 * 摇摆的基准角度（度）。单图只有整体变换，角度大了会像被风吹歪，小了看不出来。
 * 实际角度 = 本值 × 素材包声明的 motion.sway（后端已夹取到 0.5–2.0）。
 */
export const PET_IMAGE_SWAY_DEG = 2.2

/**
 * 单图形态的呼吸周期（毫秒）。比内置 SVG 的 3.4s 略快：
 * 静态图没有眨眼、没有表情，节奏稍快一点才不像一张贴纸。
 */
export const PET_IMAGE_BREATH_MS = 3000

/**
 * 眨眼间隔的上下界（毫秒）。
 *
 * 必须有下界：素材包给了 blink 图之后，间隔若随机到很小的值，宠物会变成
 * 一直在抽搐地眨眼——那比不眨眼更糟。上界只是"别久到用户以为坏了"。
 */
export const PET_IMAGE_BLINK_MIN_MS = 2600
/** 眨眼保持时长（毫秒）：一次真实的眨眼约 100–150ms。 */
export const PET_IMAGE_BLINK_HOLD_MS = 140
/** 眨眼间隔上界（毫秒）。 */
export const PET_IMAGE_BLINK_MAX_MS = 7200

/** 单图形态的动效参数默认值（后端未给 motion 时的兜底，与 Go 侧默认值一致）。 */
export const PET_IMAGE_DEFAULT_MOTION = { bob: 0.02, sway: 1 } as const

// ---------------------------------------------------------------------------
// 3D 模型形态（kind = model）
// ---------------------------------------------------------------------------

/**
 * GLB 里的 15 个动画 clip（= Blender Action 名 = GLB 的 animations[].name）。
 *
 * 【clip 名的真相在 GLB】这份清单是它的前端镜像，顺序同 design D6 的表；
 * internal/guard/petmodel_test.go 会把两边双向比对（多一个少一个都红），
 * 所以改这里之前先确认资产里真的改了名。
 *
 * 末尾两个 `walk` / `dangle` 是本变更新增（design D16）：走动窗口用 `walk`，
 * 拖拽时被拎起用 `dangle`。原有 10 个名字一个不改。
 * 末尾的 `lick-coat` 是 D19 新增：坐着埋头舔胸口 / 前腿毛（与 `groom` 的「抬爪舔爪擦脸」凑成两种舔毛）。
 * 末尾的 `trot` / `jump` 来自单网格蒙皮重建版（cat-anim.blend 的 15 个 Action）：
 * `trot` 是小跑步态，`jump` 是单次跳跃；当前只进清单，待机调度与状态映射尚未使用它们。
 */
export const PET_MODEL_CLIPS = ['sit', 'groom', 'tilt', 'sleep', 'stand', 'look-back', 'paw-play', 'stretch', 'crouch', 'side-sit', 'walk', 'dangle', 'lick-coat', 'trot', 'jump'] as const

/** 缺 clip 时的回落目标（也是 `idle` 的映射目标）。 */
export const PET_MODEL_IDLE_CLIP = 'sit'

/**
 * 动画状态 → clip 名。
 *
 * `running*` 三个状态映射到本变更新增的 `walk`（design D16）：从前它们回落 `sit`，
 * 因为 10 张参考图里没有步态循环；现在 GLB 里有 `walk` 了，映射指向它。
 * 这三个状态当前仍然没有任何代码会写进 `anim`（`Pet.vue` 没写过它们），
 * 所以这次改映射不会改变运行期行为，只是把「预置映射」修正到正确的姿态。
 * `review`/`failed` 的映射同样是预置（crouch/sleep 本来就在清单里），当前不可达。
 * 解析规则见 resolveClip（Pet.vue）。
 */
export const PET_ANIM_CLIP: Record<PetAnimValue, string> = {
  [PetAnim.Idle]: 'sit',
  [PetAnim.Waving]: 'paw-play',
  [PetAnim.Waiting]: 'tilt',
  [PetAnim.Jumping]: 'stretch',
  [PetAnim.Running]: 'walk',
  [PetAnim.RunningRight]: 'walk',
  [PetAnim.RunningLeft]: 'walk',
  [PetAnim.Review]: 'crouch',
  [PetAnim.Failed]: 'sleep',
}

/**
 * 待机轮换池（7 个纯待机 clip）。
 *
 * 【为什么排除 sit / paw-play / tilt / stretch】它们被 4 个**可达**状态占用：
 * 轮换选中它们会与状态驱动打架（`waiting` 正播 `tilt` 时"轮换到 tilt"看起来像卡住）。
 *
 * 【护栏断言的是"与可达状态占用的 clip 不相交"，不是"与 PET_ANIM_CLIP 的全部取值不相交"】
 * 那句话字面上不成立：PET_ANIM_CLIP 里 review → crouch、failed → sleep 是**预置**映射，
 * 而这两个状态当前没有任何代码会写进 anim（见 design 开放问题 Q3），
 * 偏偏 sleep / crouch 就是本清单里的两个纯待机 clip。
 * 所以 internal/guard/petmodel_test.go 按 design D8 的原话取"可达"这一层——
 * 从 Pet.vue 里真的写进 anim 的状态推导可达集合（不硬编码列表，免得状态机改动后悄悄过期），
 * 断言轮换池不含被可达状态占用的 clip。哪天状态机真用上 review/failed，护栏会先红。
 *
 * 【`walk` 是本变更新加的（design D13/D16）】它不在任何可达状态的映射目标里
 * （`idle` → `sit`），所以进池不违反上面那条断言。`walk` 只在走动前置条件全满足时才是候选，
 * 其余情况下由 pickIdleClip 的 canWalk 把它从候选里剔除。
 */
export const PET_MODEL_IDLE_CLIPS = ['groom', 'lick-coat', 'sleep', 'stand', 'look-back', 'crouch', 'side-sit', 'walk'] as const

/**
 * 待机调度表里没有的 clip 的默认停留时长（毫秒）。
 *
 * 【本变更后它不再是"轮换间隔"】待机节奏改由 PET_MODEL_IDLE_SCHEDULE（权重 + 各自区间）
 * 与 PET_MODEL_BASE_HOLD_MS（sit 基准段）决定，等间隔 12s 的轮换已经没有了。
 * 保留这个常量是因为它承载着"一个待机段不该短于一个呼吸循环（2–3s × 4–6）"这条知识，
 * 且删掉会与既有注释/引用对不上。语义只剩一条：调度表里查不到的 clip 用它兜底。
 */
export const PET_MODEL_IDLE_SWAP_MS = 12000

/**
 * `sit` 基准段的停留时长区间（毫秒，design D13）。
 *
 * 每一轮待机都是「sit 基准段 → 加权挑一个待机 clip → 回 sit 重新计时」，
 * 所以 `sit` 不进 PET_MODEL_IDLE_SCHEDULE（它同时是 `idle` 状态的映射目标，
 * 进池会与状态驱动打架，护栏也会红）。基准段 6–11s：比最长的 `sleep` 短、
 * 比 `stand` 长，看起来是"坐着歇一会儿再换个姿势"。
 */
export const PET_MODEL_BASE_HOLD_MS: HoldRange = { minMs: 6000, maxMs: 11000 }

/**
 * 待机调度表：权重 + 每个 clip 各自的停留区间（design D13，**单一真相**）。
 *
 * 【权重不预先归一】归一化交给 pickIdleClip 做。把权重写成百分比的话，
 * 改一条就要回去把整列重算，忘一次就整表偏；写成整数（合计 12）改一条只动一个数。
 *
 * 【区间为什么各 clip 不同】`sleep` 低频但久留（12–20s）、`stand` 最短（3–5s）——
 * 等间隔、等时长正是"机械轮换"的观感来源。
 *
 * 【`walk` 的区间是反推来的】小跑时长由「段数 × 段长 / 速度」决定（design D14），不是随机停留：
 * 4 段 × 70px / 90px·s⁻¹ ≈ 3.1s、4 段 × 180px / 90px·s⁻¹ = 8s，上限再加 0.5s 余量
 * 给取窗口位置与掉头那几帧。这两个数只作兜底上限（Pet.vue 取 maxMs 当计时器上限，
 * 走不动时到点也能回 sit），正常路径由跑满段数 / 到边提前收尾。
 *
 * 【`walk` 权重从 1 提到 4】用户要的是「工作的时候猫在桌面自己玩」——一坐十几秒、
 * 隔一分钟才挪一次不叫"自己玩"。提到 4（约 1/4 的待机段，折合每 40–60 秒左右跑一次）
 * 是"时不时动起来"又不至于一直跑个不停的量；再高就该把 sit 基准段一起调短了。
 *
 * 【池子里没有调度表条目的 clip（当前是 `side-sit`）权重视为 0、永不选中】
 * 这是刻意的：调度表就是权重的唯一来源，写进池子但不在表里等于没权重。
 */
export const PET_MODEL_IDLE_SCHEDULE: readonly IdleScheduleEntry[] = [
  { clip: 'groom', weight: 3, minMs: 4000, maxMs: 6000 },
  { clip: 'lick-coat', weight: 3, minMs: 4000, maxMs: 6000 },
  { clip: 'look-back', weight: 3, minMs: 4000, maxMs: 6000 },
  { clip: 'crouch', weight: 2, minMs: 5000, maxMs: 7000 },
  { clip: 'stand', weight: 2, minMs: 3000, maxMs: 5000 },
  { clip: 'sleep', weight: 1, minMs: 12000, maxMs: 20000 },
  { clip: 'walk', weight: 4, minMs: 3100, maxMs: 8500 },
]

/**
 * 眼神跟随的 yaw 上限（度，design D12）。
 *
 * 【为什么是 22° 而不是 12°】默认缩放下画布只有 96×104，12° 转头在屏幕上只挪约 5px，
 * 真机验收时肉眼几乎看不出"猫在看我"。22° 在这个尺寸下约 9–10px，既明显又不至于
 * 让头与身体脱节。叠加层把它乘上归一化的 nx（−1..1）得到目标角度，再由渲染层做阻尼与夹取。
 * 护栏 `check-pet-motion.mjs` 断言它 ≥18°，防止后续调小又退回"无症状的没反应"。
 */
export const PET_GAZE_YAW_MAX_DEG = 22

/** 眼神跟随的 pitch 上限（度，design D12）：俯仰比水平转收敛一些，但也要在 0.5× 下看得见。 */
export const PET_GAZE_PITCH_MAX_DEG = 15

/**
 * 眼神跟随的阻尼时间常数（毫秒，design D12）。
 *
 * 渲染层用 `k = 1 − exp(−dt/τ)` 做帧率无关的指数阻尼：τ=100ms 时 60fps 下每帧走 15%，
 * 30fps（失焦）下每帧走 28%——两种帧率下的收敛时间一致，不会"高清屏更跟手"。
 * 太小会跟着鼠标抖，太大看着像延迟（鼠标"滑过"小窗时只有几帧，太慢就来不及反应）。
 */
export const PET_GAZE_TAU_MS = 100

/**
 * 鼠标停住多久还没收到 mouseleave 时才把眼神收回正前方（毫秒，design D12）。
 *
 * 【为什么不再是"停在猫身上 400ms 就回正"】真机验收反馈：鼠标滑过并停在猫身上时，
 * 400ms 后眼神归零，只剩 +5° 的耳朵，看起来就是"完全没互动"。现在只要 `hovering`
 * 为真就一直保持看向光标；这条只在 mouseleave 漏送、且已经不在悬停态时兜底。
 */
export const PET_GAZE_IDLE_MS = 400

/**
 * 悬停时耳朵的额外竖起量（度，design D12）。
 *
 * 悬停反应**不切 clip**（切了会打断 `waiting` 正播的 `tilt`），只在叠加层里给耳朵 +
 * 这么点角度，阻尼 τ 见 PET_HOVER_TAU_MS。5° 在 0.5× 下只有约 1px，上调到 14° 才看得见。
 */
export const PET_HOVER_EAR_DEG = 14

/** 悬停时头微微抬起的角度（度，design D12）：配合竖耳，像"注意到你了"。 */
export const PET_HOVER_HEAD_PITCH_DEG = 8

/** 悬停时头轻微左右打量的摆幅（度，design D12）：随时间慢摆，停住鼠标也有生命感。 */
export const PET_HOVER_HEAD_ROLL_DEG = 5

/** 悬停时尾尖轻摆的摆幅（度，design D12）：猫打招呼的经典动作，不切 clip。 */
export const PET_HOVER_TAIL_WAG_DEG = 12

/** 悬停摆动的周期（毫秒，design D12）：头摆与尾摆共用，避免多个频率打架。 */
export const PET_HOVER_SWAY_PERIOD_MS = 1800

/** 悬停反应的阻尼时间常数（毫秒，design D12）：比眼神稍慢一点，看起来像"竖起来"。 */
export const PET_HOVER_TAU_MS = 180

// ---- 点击摸头（摸一次头，design D17）----
//
// 【口径】用户明确要的互动是「我理他的时候会摸摸他头」——**点一下猫 = 摸一次头**。
// 所以点击在 model 形态下不再切 `paw-play`（挥手），而是在叠加层上给一段摸头反应：
// 低头、脑袋左右蹭、耳朵贴平、眯眼、尾巴慢摆；不切 clip、不改 anim。
// 数值都按 0.5× 默认缩放的画布（96×104）定下限：小到看不出来等于没做（同 D12）。

/** 一次摸头反应的时长（毫秒）：够看清「低头 → 蹭两下 → 抬头」。 */
export const PET_PETTED_MS = 1600

/** 被摸头时头往下低的幅度（度）：正值 = 低头（与眼神 pitch 的"负 = 抬头"相反）。 */
export const PET_PETTED_HEAD_PITCH_DEG = 14

/** 被摸头时脑袋左右蹭的摆幅（度）：像往手心里蹭。 */
export const PET_PETTED_HEAD_ROLL_DEG = 9

/** 被摸头时耳朵贴平的幅度（度）：与悬停的"竖耳"反号。 */
export const PET_PETTED_EAR_DEG = 14

/** 被摸头时眼睛眯掉的比例（0 = 不眯、1 = 全闭）：眼睛四层绕自身中心压扁纵轴。 */
export const PET_PETTED_EYE_SQUINT = 0.65

/** 被摸头时尾尖慢摆的摆幅（度）：猫舒服时尾巴慢摇。 */
export const PET_PETTED_TAIL_WAG_DEG = 14

/** 被摸头时脑袋蹭与尾巴摆的周期（毫秒）：比悬停的 1.8s 慢，显得放松。 */
export const PET_PETTED_SWAY_PERIOD_MS = 1100

/** 摸头反应的阻尼时间常数（毫秒）：进门慢一点显得"顺势低头"，出门慢一点显得"舍不得"。 */
export const PET_PETTED_TAU_MS = 140

// ---- 持续摸头（按住不放，D17 增强）----
//
// 【口径】「摸摸头」不该只是点一下闪 1.6 秒：按住猫不放 = 一直摸，松手后保留一点余韵。
// 指尖不移动地按住（不触发拖拽）才进入持续摸；一旦位移超过点击阈值就立即让位给拖拽拎起。

/** 按住多久（毫秒）没有位移就算开始持续摸：够短才跟手，够长才不会和单击抢。 */
export const PET_PET_HOLD_MS = 260

/** 松手后的余韵（毫秒）：让叠加层慢慢退回、最后一轮爱心飘完，再恢复待机调度。 */
export const PET_PET_AFTERGLOW_MS = 1200

/** 持续摸期间每隔多久（毫秒）重新飘一次爱心。 */
export const PET_PET_HEART_PULSE_MS = 650

/** 摸头时压低眼神跟随的比例（0 = 照常盯光标、1 = 完全不理光标）：越摸越沉浸。 */
export const PET_PETTED_GAZE_DAMP = 0.65

/** 摸头时耳朵满足地轻轻抖动（度）：叠在贴平之上的小幅颤动。 */
export const PET_PETTED_EAR_FLUTTER_DEG = 2.2

/** 摸头时耳朵抖动的频率（Hz）：比呼吸快，像舒服得耳朵一动一动。 */
export const PET_PETTED_EAR_FLUTTER_HZ = 6.5

// ---- 拎起体态 dangle 的结束判据（三个时间参数，design D15）----
//
// 【为什么不能只靠 mouseup】原生 `--wails-draggable` 一旦启动就进系统模态循环，
// 后续 mousemove / mouseup 不再投递到页面——所以"拖动什么时候结束"必须也能靠位置采样判：
// 事件 + 位置轮询（见过位移后连续两次相同）+ 点击判定 + 硬上限，四条一起用。

/** 位置轮询间隔（毫秒）。 */
export const PET_DANGLE_POLL_MS = 200
/**
 * 「只点不拖」的判定窗口（毫秒）。
 *
 * 按下后这段时间内既没有位移也没有 mouseup → 按一次点击收尾（否则会挂着一只
 * 被拎起来的猫）。正常拖动在 200ms 那次采样就能看到位移，所以这个窗口不会被误判。
 */
export const PET_DANGLE_CLICK_MS = 320
/** 硬上限（毫秒）：轮询拿不到位置时的兜底，防 dangle 永远挂住。 */
export const PET_DANGLE_MAX_MS = 8000

/**
 * 自主小跑的速度（逻辑像素/秒，design D14）。
 *
 * 【为什么是 90 而不是 24】上一版 24px/s 真机被嫌「只是挪一下」；用户要的是
 * 「猫咪左右跑」——0.5× 下约 1 秒跑过 1.5 个猫身，看得出是在跑而不是漂移。
 * 上限不超 150：再快在 96×104 的画布上会像瞬移。
 */
export const PET_RUN_SPEED_PX_S = 90

/**
 * 跑动时 `walk` clip 的播放倍率（timeScale）。
 *
 * `walk` clip 是按 24px/s 的步子设计的（4 拍 / 1.6s）；速度提到 90px/s 后若仍按 1× 播，
 * 四条腿的步频明显对不上位移（滑步）。倍率 = 90 / 24 ≈ 3.75 会快到看不清腿，
 * 取 2×（步频翻倍）在"跟得上"与"看得清"之间折中——不追求逐帧锁步（design 开放问题 Q11）。
 */
export const PET_RUN_CLIP_TIME_SCALE = 2

/**
 * 跑动时身体朝向（度，design D20）：**侧身朝着跑的方向**，而不是正面朝向用户。
 *
 * 【为什么】用户原话「猫咪左右走，脚是对着屏幕的、脚是前后走，我希望的是脚是左右走的左右走」——
 * `walk` clip 的腿是前后摆（矢状面，肩/髋绕本地 X），猫正面朝屏幕时看起来是「朝镜头原地踏步」。
 * 把整只猫绕竖直轴转 ±90°，前后摆的腿就变成屏幕上的左右迈步，观感才是"侧身走路"。
 * +90° = 朝屏幕右（模型本地 +Z 是鼻尖，绕 Y +90° 把它转向 +X）；−90° = 朝屏幕左；0 = 转回正面。
 */
export const PET_WALK_TURN_DEG = 90

/**
 * 转身的阻尼时间常数（毫秒，design D20）。
 *
 * 180° 掉头约 3τ ≈ 0.5s 内转完：比段与段之间的转折（0.2–0.4s）稍长一点，看得出"转身再跑"
 * 而不是瞬移成镜像；太短像硬切，太长（>400ms）掉头时人会以为它卡了一下。
 */
export const PET_WALK_TURN_TAU_MS = 180

/** 单段（一口气不折返）跑动的距离下界（逻辑像素）。 */
export const PET_RUN_LEG_MIN_PX = 70

/** 单段跑动的距离上界（逻辑像素）：用户口径「小范围来回，几十到一百多像素就折返」。 */
export const PET_RUN_LEG_MAX_PX = 180

/**
 * 一次自主小跑的折返段数（必须是偶数）。
 *
 * 偶数段 = 左 → 右 → 左 → 右：跑出去再跑回来，结束位置在出发点附近（不是越跑越远），
 * 也不会跑成"巡场一整屏"——用户明确否掉了整屏往返，要的是当前位置附近来回跑。
 * 4 段 × 约 125px / 90px·s⁻¹ ≈ 5.6s，正好是一段"自己玩一会儿"的长度。
 */
export const PET_RUN_LEGS = 4

/**
 * 走动时窗口与 WorkArea 四边保留的边距（逻辑像素，design D14）。
 *
 * 【必须 > Go 的 petDockThresholdPx(24)】贴边监视器每 500ms 采样一次，判据是
 * "连续两次采样位置相同" → 走动一停它就会判一次"停稳"，再按 24px 阈值问"贴边了吗"。
 * 若停在离边 8px 的地方（"贴着边走"最自然的写法），宠物会被立刻收起——而这不是用户拖的。
 * 取 2× 阈值 = 48px；internal/guard/petwalk_test.go 把这个大小关系钉住。
 */
export const PET_WALK_EDGE_MARGIN_PX = 48

/**
 * 3D 渲染的正常帧率（可见且聚焦时）。
 *
 * 【与图集那套 PET_FPS = 12 不是一回事】图集的 12fps 是素材的设计节奏，
 * 而 3D 动画在 8fps 下会明显一顿一顿。
 */
export const PET_MODEL_FPS = 60

/**
 * 可见但失焦时的帧率。
 *
 * 失焦是宠物窗口的常态（见 PET_IDLE_FPS 的长注释），所以只降到 30 而不是更低：
 * 再低 3D 动画就看出卡顿了。
 */
export const PET_MODEL_IDLE_FPS = 30

/**
 * 帧间隔上限（毫秒）。
 *
 * 长时间隐藏 / 系统休眠后回来，`dt` 可能是几十秒；不夹取会让 mixer 把动画
 * 直接推到结尾——表现为姿态瞬移。
 */
export const PET_MODEL_MAX_DT_MS = 100

/**
 * 渲染时的 devicePixelRatio 上限。
 *
 * 画布只有 192×208 逻辑像素，Retina 上到 2 倍已经够清晰；再往上纯属白烧 GPU
 * （3 倍屏的填充面积是 2 倍的 2.25 倍）。
 */
export const PET_MODEL_PIXEL_RATIO_MAX = 2

/**
 * 设置轮询间隔（毫秒）。
 *
 * 宠物窗口与主窗是两个 webview，用户在设置页换宠物形象/缩放时，宠物窗口收不到
 * 通知（本仓【不为宠物新增事件常量】——事件契约里没有宠物域）。
 * 故用一次极廉价的本地绑定调用（读内存里的配置）轮询对齐，4 秒内的延迟
 * 对"换个形象"这种低频操作完全可以接受。
 */
export const PET_SETTINGS_POLL_MS = 4000

/**
 * 气泡适配等待窗口宽度生效的兜底（毫秒）。
 *
 * 隐藏页面的 rAF 会被 WebKit 暂停；只等 rAF 会让适配永远挂起。
 * 80ms 覆盖一次原生 resize + 一帧布局，正常路径下 rAF 会先到。
 */
export const PET_BUBBLE_FIT_WAIT_MS = 80

/**
 * 鼠标离开后多久把宠物收回边缘（毫秒）。
 *
 * 1200ms 是一个"确实走开了"与"只是划过"的分界：太快会在用户把手移向气泡按钮时
 * 就把宠物收走；太慢则贴边隐藏失去意义。
 */
export const PET_AUTO_COLLAPSE_MS = 1200

/**
 * 拖放换装的结果提示保持时长（毫秒）。
 *
 * 只在"拖进来的不是图片"或"已换装"这类一次性反馈上用；2600ms 足够读完一句话，
 * 又不会在宠物脸上长期挂着一条与提醒无关的文字。
 */
export const PET_TOAST_MS = 2600

/**
 * 展开后无条件停留的时间（毫秒）。
 *
 * 窗口从屏幕外移回原位时，鼠标可能已经不在窗口里了（它停在屏幕边缘）。
 * 此时会立刻收到一次 mouseleave，若不设宽限期，宠物会在"展开→收起"之间抖动。
 */
export const PET_EXPAND_GRACE_MS = 2500

/**
 * 判定「一次点击」而非「一次拖动」的最大光标位移（屏幕像素）。
 *
 * 【为什么不用原生 click 事件】宠物本体整块是窗口的拖拽区。wails 的拖拽逻辑
 * （drag.ts）对 click / contextmenu / dblclick 挂了捕获阶段的 suppressEvent：
 * 只要 dragging 为真就 stopImmediatePropagation + preventDefault。
 * 而 mouseup 会先把 dragging 置回 false（primaryUp）——于是「拖完之后的那次 click
 * 到底传不传得到页面」取决于 mouseup 与原生拖拽会话的时序，两边都不可靠。
 *
 * 【位移判定能做什么、不能做什么——不要高估它】
 * 它只在 mouseup 真的被投递到页面时才有机会执行。而原生拖拽只要 1px 位移就会启动
 * （drag.ts 的 onMouseMove 里 canDrag 一成立就 invoke('wails:drag')），随后进入系统
 * 模态循环，把后续 mousemove / mouseup 一起吞掉。
 * 所以实际效果是：**「点一下挥手」只在零位移点击上触发**；手抖出 1px，这一轮既不会
 * 拖也不会挥手。这是 wails 这条原生通道的固有限制，不是这个阈值选得不好，改大改小
 * 都变不出第二次机会。
 *
 * 【单位必须是屏幕坐标（screenX/screenY）】原生拖拽期间窗口跟着光标走，
 * clientX/clientY 几乎不变；只有屏幕坐标能反映光标真实走过的距离。
 */
export const PET_CLICK_MAX_TRAVEL_PX = 4

/**
 * 一次「按下」最多能挂多久（毫秒）：超过就不再把它当成一次待判定的手势。
 *
 * 【为什么需要一个上限：mouseup 可能永远不来】原生拖拽一旦启动就进入系统模态循环，
 * 后续 mousemove / mouseup 不再投递到页面。于是按压状态会一直挂着——而拖动自己的
 * 窗口并不会让窗口失焦，blur 兜不住这件事。
 * 之后用户去点气泡上的按钮，那次 mouseup 会先被当成「这轮手势松手了」，拿一个几分
 * 钟前的基准坐标去算位移；判出来的结果虽然不是点击，但状态机已经脏了一轮。
 *
 * 1200ms 的选法：正常人从按下到松手远小于它；它只影响「过期手势怎么收尾」，
 * 不影响拖拽本身（拖拽由原生通道负责，与这个计时器无关）。
 */
export const PET_PRESS_STALE_MS = 1200

/**
 * 方案 B（JS 手动拖拽）的启动阈值（屏幕像素）。
 *
 * 只有位移超过它才真正开始移动窗口：否则一次普通的点击会顺手把窗口推歪 1px。
 */
export const PET_DRAG_TRAVEL_PX = 3

/**
 * 是否启用【方案 B：JS 手动拖拽兜底通道】。
 *
 * 默认关闭。主通道是 wails 原生的 `--wails-draggable: drag`（见 Pet.vue 的
 * .pet__art），B 只是它的备用轮胎：用 @wailsio/runtime 的 Window.Position() /
 * Window.SetPosition() 在前端自己搬窗口，不经过 wails 的命中测试。
 *
 * 【什么时候该把它改成 true】原生拖拽仍然拖不动（例如某天 wails 换了命中测试的
 * 实现，或这个透明 + Frameless 的窗口形态在某个平台上不吃 CSS 属性）。
 * 切换方式：只改这一个常量。Pet.vue 会自动挂上 mousemove 通道，并在同一处把
 * .pet__art 的拖拽属性内联成 no-drag——**两条通道必须互斥**：原生拖拽一旦启动就进
 * 系统模态循环，会把兜底要用的 mousemove 掐断，两者同时开着只会互相覆盖。
 *
 * 【类型为什么显式写成 boolean】为了不让 TS 把类型收窄成字面量 false。只有保留
 * boolean 的类型语义，它才是一个「开关」而不是一处恒定假值：否则读代码的人（以及
 * 将来的常量折叠优化）都可以合法地把 `if (PET_JS_DRAG_FALLBACK)` 整段当成死代码，
 * 而它恰恰是这条兜底通道唯一的入口。改成 true 时也不会被 CFA 当成恒假分支处理。
 */
export const PET_JS_DRAG_FALLBACK: boolean = false

/**
 * 贴边收起时露在屏幕内的宽度（逻辑像素）。
 *
 * 与 Go 侧 petDockPeekPx 必须一致：后端按这个值把窗口移出屏幕边缘，
 * 前端按这个值把宠物平移到那条窄边里。两边写成不同数字的症状是
 * 「宠物露出来半张脸」或「只露出空白」。
 */
export const PET_DOCK_PEEK_PX = 20

/** 宠物领域的事件名（domain 与 Go 侧 emit 的 "pet" 一致）。 */
export const PET_DOMAIN = 'pet'

/**
 * 宠物事件。
 *
 * 只订阅这个：贴边收起/展开是后端移动窗口后必须告知前端的状态，
 * 前端据此把宠物平移到露出的窄边里（否则视觉上宠物凭空消失）。
 */
export const PetEvent = {
  Docked: eventName(PET_DOMAIN, EventAction.Dock),
  Appearance: eventName(PET_DOMAIN, EventAction.Appearance),
  Cursor: eventName(PET_DOMAIN, EventAction.Cursor),
} as const

/** pet:appearance 的载荷（镜像 Go 的 PetAppearancePayload）。 */
export interface PetAppearancePayload {
  /** 换装是否成功。 */
  ok: boolean
  /** 面向用户的一句话（失败原因 / 成功提示），可为空。 */
  message?: string
  /** 新的素材包 ID（成功时有）。 */
  pack_id?: string
}

/** pet:cursor 的载荷（镜像 Go 的 PetCursorPayload）。 */
export interface PetCursorPayload {
  /** 以宠物画布中心为原点、邻近半径为 1 归一化的光标方向，夹在 [−1, 1]。 */
  nx: number
  ny: number
  /** 光标是否进入邻近半径；false 时回正并收起悬停反应。 */
  near: boolean
}

/** 贴边方向；空串表示已展开。 */
export type PetDockSide = '' | 'left' | 'right' | 'top' | 'bottom'

/** pet:dock 的载荷（镜像 Go 的 PetDockPayload）。 */
export interface PetDockedPayload {
  /** 贴在哪个边；空串表示已展开。 */
  side: PetDockSide
}
