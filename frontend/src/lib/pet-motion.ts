// 宠物窗口的高层行为**纯函数**：待机选片、停留时长、WorkArea 夹取、走动积分。
//
// 【为什么单独一个文件，且不 import three / wails / vue】
// 这四个函数承载的是"调度与走动的规则"，规则错了症状是"节奏很怪""宠物走出屏幕"——
// 都是肉眼看半天说不清的问题。本仓前端没有单测框架，能给它加机器检查的唯一办法是
// `frontend/scripts/check-pet-motion.mjs`：用 node 直接 import 这个 `.ts`（node 22.6+
// 默认类型剥离，零依赖）跑断言。所以这里**不许**出现 three / @wailsio/runtime / vue
// 的任何 import，也不许 import `./pet`——`pet` 会拉进 event → log → wails bindings，
// node 里连解析都过不去（bindings 是无扩展名相对导入，node ESM 认不了）。
//
// ⇒ 权重、时长区间、边距这些数值的真相仍在 `frontend/src/lib/pet.ts`（单一真相），
// 由调用方（Pet.vue）传进来；这里只放"怎么算"。唯一写死在本文里的是 clip 名 `walk`
// （canWalk=false 时要从候选里剔除它），它必须与 pet.ts 的 PET_MODEL_IDLE_CLIPS 一致。

/** 随机源。默认 `Math.random`；单测传定值/可复现的伪随机，避免用例偶发飘红。 */
export type Rng = () => number

/** 停留时长的区间（毫秒，两端闭区间）。 */
export interface HoldRange {
  readonly minMs: number
  readonly maxMs: number
}

/** 待机调度表的一条：clip 名 + 权重 + 它自己的停留区间。 */
export interface IdleScheduleEntry extends HoldRange {
  readonly clip: string
  readonly weight: number
}

/** 窗口位置（左上角，屏幕逻辑像素）。 */
export interface MotionPoint {
  readonly x: number
  readonly y: number
}

/** 窗口尺寸（逻辑像素）。 */
export interface MotionSize {
  readonly width: number
  readonly height: number
}

/** 矩形区域（WorkArea 的形状与 wails 的 `Screen.WorkArea` 一致）。 */
export interface MotionRect {
  readonly x: number
  readonly y: number
  readonly width: number
  readonly height: number
}

/** 走动一步的结果。 */
export interface WalkStep {
  /** 走完这一步之后窗口该在的位置（**浮点**——整数取整交给 IPC 边界）。 */
  readonly pos: MotionPoint
  /** 还差多少像素没走完。 */
  readonly remainingPx: number
  /** 走完了（走满距离或撞到边距）——调用方该停步回 sit 了。 */
  readonly done: boolean
}

/** 走动用的 clip 名（canWalk=false 时它从候选中剔除，见 pickIdleClip）。 */
export const WALK_CLIP = 'walk'

/**
 * 在区间内随机取一个整毫秒数（向下取整）。
 *
 * 【为什么单独抽出来】`sit` 基准段（PET_MODEL_BASE_HOLD_MS）与"某个 clip 的停留区间"
 * （PET_MODEL_IDLE_SCHEDULE 的条目）是同一个形状的两个东西，随机取值只该写一遍。
 * 区间退化成 min === max 时返回该值（不做 `Math.random()`，省一次无意义的取值）。
 */
export function holdMsInRange(range: HoldRange, rng: Rng = Math.random): number {
  const min = Math.max(0, Math.floor(range.minMs))
  const max = Math.max(min, Math.floor(range.maxMs))
  if (max <= min) return min
  return min + Math.floor(clamp01(rng()) * (max - min))
}

/**
 * 某个待机 clip 该停多久（毫秒）。
 *
 * 调度表里查不到这个 clip 时返回 `fallbackMs`（对应 pet.ts 里
 * "PET_MODEL_IDLE_SWAP_MS = 调度表里没有的 clip 的默认停留时长"这句话）——
 * 把兜底值做成入参而不是在这里写死，是为了不让本文成为第二处真相。
 */
export function idleHoldMs(
  clip: string,
  schedule: readonly IdleScheduleEntry[],
  rng: Rng = Math.random,
  fallbackMs = 0,
): number {
  const entry = schedule.find((e) => e.clip === clip)
  if (!entry) return Math.max(0, Math.floor(fallbackMs))
  return holdMsInRange(entry, rng)
}

/** pickIdleClip 的入参（全部显式传入：纯函数不读模块级状态，单测才好钉）。 */
export interface PickIdleClipOptions {
  /** 候选 clip 池（= PET_MODEL_IDLE_CLIPS 与"模型里真有这个 clip"的交集）。 */
  readonly pool: readonly string[]
  /** 权重与停留区间的唯一来源（= PET_MODEL_IDLE_SCHEDULE）。 */
  readonly schedule: readonly IdleScheduleEntry[]
  /** 当前正在播的 clip：它不进候选 → 相邻两轮必然不相同。 */
  readonly current: string
  /** 能不能走动。false 时把 `walk` 从候选里剔除（design D14 的六条前置条件）。 */
  readonly canWalk: boolean
  readonly rng?: Rng
}

/**
 * 待机选片：加权、不重复、权重 0 永不选中；没有候选时返回 `current`。
 *
 * 【不重复是结构性保证，不是重试出来的】`current` 直接不进候选表，
 * 而不是"抽到了相同的就再抽一次"——重试在只剩一个候选时会死循环。
 * 又因为每轮待机都是「sit → 挑一个 → sit」，两次挑出的待机 clip 中间永远隔着 sit。
 *
 * 【权重不预先归一】这里按 权重/合计 落到区间上取一个 roll；表里的权重是整数（合计 12），
 * 改一条只动一个数。
 *
 * 【权重 0 / 表里没有的 clip 永不选中】池子里可能有表里没条目的 clip（当前是 side-sit）：
 * 调度表是权重的唯一来源，没有条目 = 没有权重 = 不是候选。
 */
export function pickIdleClip(opts: PickIdleClipOptions): string {
  const { pool, schedule, current, canWalk } = opts
  const rng = opts.rng ?? Math.random

  const weights = new Map<string, number>()
  for (const entry of schedule) {
    if (entry.weight > 0) weights.set(entry.clip, entry.weight)
  }

  const candidates: { clip: string; weight: number }[] = []
  let total = 0
  for (const clip of pool) {
    if (clip === current) continue
    // canWalk=false 时 walk 直接不参与（不走就不该"播一段原地踏步"）
    if (!canWalk && clip === WALK_CLIP) continue
    const weight = weights.get(clip) ?? 0
    if (weight <= 0) continue
    candidates.push({ clip, weight })
    total += weight
  }
  if (candidates.length === 0 || total <= 0) return current

  let roll = clamp01(rng()) * total
  for (const candidate of candidates) {
    roll -= candidate.weight
    if (roll < 0) return candidate.clip
  }
  // 浮点边界（roll 恰好等于 total，或 rng() 返回了 1）落在最后一个候选上
  return candidates[candidates.length - 1].clip
}

/**
 * 把窗口矩形夹进 WorkArea，并保住 margin 边距。
 *
 * 【为什么要保边距而不是"贴边停"】Go 的贴边监视器每 500ms 采样一次、
 * 判据是"连续两次采样位置相同"，然后按 petDockThresholdPx(24) 问"贴边了吗"。
 * 停在 8px 的地方会被它判成"用户拖到边上"并收起——所以 margin 必须大于那个阈值
 * （PET_WALK_EDGE_MARGIN_PX = 48），夹取也必须真的留出这个边距。
 *
 * 【回退】窗口比可用区域还大（缩放 2.0 撞上小屏）时上界会掉到下界之下：
 * 此时退回下界（= WorkArea 左上 + margin），绝不让 lo > hi 把坐标算成 NaN 或乱跳。
 */
export function clampWindowToWorkArea(
  pos: MotionPoint,
  size: MotionSize,
  workArea: MotionRect,
  margin: number,
): MotionPoint {
  const safeMargin = Math.max(0, margin)
  const left = workArea.x + safeMargin
  const top = workArea.y + safeMargin
  const right = workArea.x + workArea.width - safeMargin - size.width
  const bottom = workArea.y + workArea.height - safeMargin - size.height
  return {
    x: Math.min(Math.max(pos.x, left), Math.max(left, right)),
    y: Math.min(Math.max(pos.y, top), Math.max(top, bottom)),
  }
}

/**
 * 走动推进一步（只水平）。
 *
 * 入参的 `pos` 里带 y，返回的 `pos` 也被夹过 y（`clampWindowToWorkArea` 是二维的，
 * 不夹 y 的话夹取就只对一半边界成立）；"只水平走"这条约束由调用方执行——它只采纳
 * 返回值里的 x（见 Pet.vue 的 stepWalk）。
 *
 * `pos` 用**浮点**传递：速度 24px/s、60fps 下每帧只有 0.4px，每帧取整会把位移抹成 0，
 * 宠物永远走不动。取整放在 IPC 边界（`Window.SetPosition` 前 `Math.round`）。
 *
 * `done` 有两条成立路径：走满 remainingPx，或撞到边距（实际位移小于本帧应走量）。
 */
export function advanceWalkStep(
  pos: MotionPoint,
  size: MotionSize,
  dir: number,
  speedPxPerS: number,
  dtMs: number,
  remainingPx: number,
  workArea: MotionRect,
  margin: number,
): WalkStep {
  const sign = dir < 0 ? -1 : 1
  const stepPx = Math.min(
    Math.max(0, Math.abs(speedPxPerS) * Math.max(0, dtMs) * 0.001),
    Math.max(0, remainingPx),
  )
  if (stepPx <= 0) {
    return { pos: { x: pos.x, y: pos.y }, remainingPx: Math.max(0, remainingPx), done: remainingPx <= 0 }
  }

  const wanted = pos.x + sign * stepPx
  const clamped = clampWindowToWorkArea({ x: wanted, y: pos.y }, size, workArea, margin)
  const moved = Math.abs(clamped.x - pos.x)
  const remaining = Math.max(0, remainingPx - moved)
  // 撞到边距：应走量没走完（浮点比较留 1e-6 容差）
  const hitEdge = Math.abs(clamped.x - wanted) > 1e-6
  return {
    pos: clamped,
    remainingPx: remaining,
    done: hitEdge || remaining <= 1e-6,
  }
}

/** 把随机数夹到 [0, 1]：传入的 rng 返回 1、负数或 NaN 时不让权重区间算歪。 */
function clamp01(value: number): number {
  if (!Number.isFinite(value)) return 0
  if (value < 0) return 0
  if (value > 1) return 1
  return value
}
