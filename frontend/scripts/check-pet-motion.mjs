// 纯函数单测：待机调度（选片 / 时长）、WorkArea 夹取、走动积分。
//
// 【为什么是 node 脚本而不是单测框架】本仓前端没有单测框架（package.json 只有
// vite / vue-tsc / eslint），为四个纯函数拉一套 jest/vitest 进 devDependencies
// 会动 package-lock 与依赖面（design 明确不新增依赖）。
// 本机 Node 22.23.4 默认开启类型剥离，**可以直接 import `.ts`**——所以
// `node --experimental-strip-types scripts/check-pet-motion.mjs` 就够了，零依赖。
//
// 【为什么还要读 pet.ts 的文本】权重、区间、边距这些数值的真相在 pet.ts（单一真相），
// 但 pet.ts 是渲染层模块（import './event' → log → wails bindings），node 里解析不了
// （bindings 是无扩展名相对导入，node ESM 认不了）。所以这里用正则从源码里取那几个
// 数值与调度表，**取不到就 Fatal**——护栏得能感知自己瞎了（AGENTS.md 铁律 5），
// 否则 pet.ts 的写法一变，这几条断言就成了"永远为真"的空话。
//
// 【会红演练（已跑过）】
//   1. 把调度表里某条 weight 改成 0 → 「调度表权重全为正」红；
//   2. 把 PET_WALK_EDGE_MARGIN_PX 改成 -48 → 「走动边距为正」红。
//
// 挂在 `npm run build` 尾部（与 check-entry-tla.mjs 并列）与 `make lint` 里。

import { readFileSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

import {
  WALK_CLIP,
  advanceWalkStep,
  clampWindowToWorkArea,
  holdMsInRange,
  idleHoldMs,
  pickIdleClip,
} from '../src/lib/pet-motion.ts'

const HERE = dirname(fileURLToPath(import.meta.url))
const PET_TS = resolve(HERE, '../src/lib/pet.ts')

const failures = []
let passed = 0

/** 断言：不成立就记下来，最后由 exit(1) 统一报（一次跑完所有不合项，不用改一处跑一次）。 */
function assert(ok, name, detail) {
  if (ok) {
    passed += 1
    return
  }
  failures.push(detail ? `${name} —— ${detail}` : name)
}

function fatal(message) {
  console.error(`[check-pet-motion] 失败：${message}`)
  process.exit(1)
}

// ---------------------------------------------------------------------------
// 0. 从 pet.ts 源码里取真相（取不到即 Fatal）
// ---------------------------------------------------------------------------

const petSource = readFileSync(PET_TS, 'utf8')

/** 解析 `export const X = 123`（允许类型标注与负号——负号是为了让"改成负边距"能被读出来报错）。 */
function parseNumberConst(name) {
  const m = petSource.match(new RegExp(`export const ${name}\\s*(?::[^=\\n]+)?=\\s*(-?\\d+(?:\\.\\d+)?)`))
  if (!m) fatal(`在 pet.ts 里解析不到常量 ${name}——写法可能已变更，请同步更新本脚本的解析规则`)
  return Number(m[1])
}

/** 解析 `export const X = ['a', 'b'] as const`。 */
function parseStringArray(name) {
  const m = petSource.match(new RegExp(`export const ${name}\\s*(?::[^=\\n]+)?=\\s*\\[([^\\]]*)\\]`))
  if (!m) fatal(`在 pet.ts 里解析不到字符串数组 ${name}——写法可能已变更，请同步更新本脚本的解析规则`)
  const out = [...m[1].matchAll(/'([^']+)'/g)].map((x) => x[1])
  if (out.length === 0) fatal(`pet.ts 的 ${name} 解析到 0 个条目——写法可能已变更，请同步更新本脚本的解析规则`)
  return out
}

/** 解析待机调度表（每条一行 `{ clip: 'x', weight: n, minMs: a, maxMs: b }`）。 */
function parseSchedule() {
  const block = petSource.match(/export const PET_MODEL_IDLE_SCHEDULE[^=]*=\s*\[([\s\S]*?)\n\]/)
  if (!block) {
    fatal('在 pet.ts 里解析不到 PET_MODEL_IDLE_SCHEDULE ——写法可能已变更，请同步更新本脚本的解析规则')
  }
  const rowRe =
    /\{\s*clip:\s*'([^']+)'\s*,\s*weight:\s*(-?\d+)\s*,\s*minMs:\s*(-?\d+)\s*,\s*maxMs:\s*(-?\d+)\s*,?\s*\}/g
  const out = []
  for (const m of block[1].matchAll(rowRe)) {
    out.push({ clip: m[1], weight: Number(m[2]), minMs: Number(m[3]), maxMs: Number(m[4]) })
  }
  if (out.length === 0) {
    fatal('PET_MODEL_IDLE_SCHEDULE 解析到 0 条——条目写法可能已变更，请同步更新本脚本的解析规则')
  }
  return out
}

const schedule = parseSchedule()
const idlePool = parseStringArray('PET_MODEL_IDLE_CLIPS')
const edgeMargin = parseNumberConst('PET_WALK_EDGE_MARGIN_PX')
const runSpeed = parseNumberConst('PET_RUN_SPEED_PX_S')
const runLegMin = parseNumberConst('PET_RUN_LEG_MIN_PX')
const runLegMax = parseNumberConst('PET_RUN_LEG_MAX_PX')
const runLegs = parseNumberConst('PET_RUN_LEGS')
const runClipTimeScale = parseNumberConst('PET_RUN_CLIP_TIME_SCALE')
const walkTurnDeg = parseNumberConst('PET_WALK_TURN_DEG')
const walkTurnTau = parseNumberConst('PET_WALK_TURN_TAU_MS')
const baseHoldMin = petSource.match(/PET_MODEL_BASE_HOLD_MS[^=]*=\s*\{\s*minMs:\s*(-?\d+)/)
const baseHoldMax = petSource.match(/PET_MODEL_BASE_HOLD_MS[^=]*=\s*\{\s*minMs:\s*-?\d+\s*,\s*maxMs:\s*(-?\d+)/)
if (!baseHoldMin || !baseHoldMax) {
  fatal('在 pet.ts 里解析不到 PET_MODEL_BASE_HOLD_MS 的 minMs/maxMs ——写法可能已变更，请同步更新本脚本')
}

/** 固定种子的伪随机：脚本必须是可复现的，否则偶发飘红会被当成"改坏了"。 */
function mulberry32(seed) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

// ---------------------------------------------------------------------------
// A. 常量表自洽（T 层：先查"表本身对不对"，再查"函数算得对不对"）
// ---------------------------------------------------------------------------

for (const entry of schedule) {
  assert(
    entry.weight > 0,
    `调度表权重全为正（${entry.clip}）`,
    `weight = ${entry.weight}。权重 0 的条目是死配置（它永远不会被选中），要停用就把它从表里删掉`,
  )
  assert(
    entry.minMs >= 0 && entry.maxMs > entry.minMs,
    `调度表停留区间有效（${entry.clip}）`,
    `minMs = ${entry.minMs}、maxMs = ${entry.maxMs}；区间必须非负且 maxMs > minMs`,
  )
  assert(
    idlePool.includes(entry.clip),
    `调度表条目在待机池里（${entry.clip}）`,
    '表里有它、池里没有它 → 它永远不是候选，这条权重是死的',
  )
}

const scheduleClips = schedule.map((e) => e.clip)
assert(
  new Set(scheduleClips).size === scheduleClips.length,
  '调度表 clip 不重复',
  `重复项：${scheduleClips.filter((c, i) => scheduleClips.indexOf(c) !== i).join(', ')}`,
)
assert(idlePool.includes(WALK_CLIP), '待机池含 walk', `PET_MODEL_IDLE_CLIPS = ${idlePool.join(', ')}`)

assert(edgeMargin > 0, '走路边距为正', `PET_WALK_EDGE_MARGIN_PX = ${edgeMargin}；它必须大于 0 且大于 Go 的 petDockThresholdPx`)

// 自主小跑（design D14）：速度、段长、段数、clip 倍率。下限是「0.5× 下看得出在跑」，
// 上限是「别像瞬移」——两头都钉住，防止哪天又调回 24px/s 的"挪一下"。
assert(runSpeed >= 60, '小跑速度够快，看得出在跑（≥60px/s）', `PET_RUN_SPEED_PX_S = ${runSpeed}；上一版 24px/s 被嫌只是挪一下`)
assert(runSpeed <= 200, '小跑速度不至于像瞬移（≤200px/s）', `PET_RUN_SPEED_PX_S = ${runSpeed}`)
assert(
  runLegMin >= 40 && runLegMax > runLegMin && runLegMax <= 240,
  '折返段长区间有效（40–240px，且 max > min）',
  `PET_RUN_LEG_MIN_PX = ${runLegMin}、PET_RUN_LEG_MAX_PX = ${runLegMax}`,
)
assert(
  runLegs >= 2 && runLegs % 2 === 0 && runLegs <= 8,
  '折返段数为偶数且在 2–8 段之间（左→右→…回到出发点附近）',
  `PET_RUN_LEGS = ${runLegs}`,
)
assert(
  runClipTimeScale >= 1.5 && runClipTimeScale <= 3.5,
  '跑动时 walk 播放倍率跟着提速（1.5–3.5×，防滑步）',
  `PET_RUN_CLIP_TIME_SCALE = ${runClipTimeScale}`,
)

// 侧身走路（design D20）：整只猫绕竖轴转 ~90° 才看得成"侧身迈步"
assert(
  walkTurnDeg >= 75 && walkTurnDeg <= 105,
  '走动转身角度接近 90°（侧身朝跑动方向，75–105°）',
  `PET_WALK_TURN_DEG = ${walkTurnDeg}`,
)
assert(
  walkTurnTau >= 80 && walkTurnTau <= 400,
  '转身阻尼自然（0.08–0.4s，看得出转身又不拖沓）',
  `PET_WALK_TURN_TAU_MS = ${walkTurnTau}`,
)
const petModelSource = readFileSync(resolve(HERE, '../src/lib/pet-model.ts'), 'utf8')
assert(
  /setFacing\(dir: 1 \| -1 \| 0\)/.test(petModelSource) && /applyFacing\(dt\)/.test(petModelSource),
  'pet-model.ts 实现 setFacing / applyFacing（整只猫绕竖轴转身）',
  '找不到 setFacing(dir: 1 | -1 | 0) 或 applyFacing(dt)',
)

const baseMin = Number(baseHoldMin[1])
const baseMax = Number(baseHoldMax[1])
assert(baseMin > 0 && baseMax > baseMin, 'sit 基准段区间有效', `minMs = ${baseMin}、maxMs = ${baseMax}`)

// sleep 最长、stand 最短（spec「每个 clip 的停留时长各不相同且随机」）。
// walk 不参与这条比较：它的区间是从"距离 / 速度"反推的（design D14），不是随机停留。
const sleepEntry = schedule.find((e) => e.clip === 'sleep')
const standEntry = schedule.find((e) => e.clip === 'stand')
assert(!!sleepEntry && !!standEntry, '调度表含 sleep 与 stand', `实际：${scheduleClips.join(', ')}`)
if (sleepEntry && standEntry) {
  assert(
    schedule.every((e) => e.clip === 'sleep' || e.maxMs <= sleepEntry.maxMs),
    'sleep 停留最久',
    `sleep.maxMs = ${sleepEntry.maxMs}；其余条目：${schedule
      .filter((e) => e.clip !== 'sleep')
      .map((e) => `${e.clip}=${e.maxMs}`)
      .join(', ')}`,
  )
  const others = schedule.filter((e) => e.clip !== WALK_CLIP && e.clip !== 'stand')
  assert(
    others.every((e) => e.minMs >= standEntry.minMs && e.maxMs >= standEntry.maxMs),
    'stand 停留最短（walk 除外）',
    `stand = ${standEntry.minMs}–${standEntry.maxMs}；其余：${others
      .map((e) => `${e.clip}=${e.minMs}–${e.maxMs}`)
      .join(', ')}`,
  )
}

// ---------------------------------------------------------------------------
// B. 选片：权重归一 / 不重复 / 权重 0 永不选中 / canWalk
// ---------------------------------------------------------------------------

const realPool = idlePool.filter((c) => schedule.some((e) => e.clip === c && e.weight > 0))
if (realPool.length < 2) {
  fatal(`待机池与调度表的交集只有 ${realPool.length} 个 clip，选片断言无从验证——请检查调度表`)
}
const totalWeight = schedule.reduce((sum, e) => sum + Math.max(0, e.weight), 0)

const SAMPLES = 12000
const hits = new Map(realPool.map((c) => [c, 0]))
const seed = mulberry32(20240617)
for (let i = 0; i < SAMPLES; i += 1) {
  const picked = pickIdleClip({ pool: idlePool, schedule, current: 'sit', canWalk: true, rng: seed })
  if (!hits.has(picked)) {
    assert(false, '选片结果在候选内', `抽到了 ${picked}——它不在有正权重的候选里（权重 0 或表里没有它）`)
    break
  }
  hits.set(picked, hits.get(picked) + 1)
}

// 权重归一：每个候选的实测命中率都要贴着 weight / 合计（容差 0.05）。
// 12000 次采样下二项标准差 ≤ 0.0046，0.05 是 10σ 以上——飘红只可能是权重算错，不是运气。
for (const entry of schedule) {
  if (!hits.has(entry.clip)) continue
  const expected = entry.weight / totalWeight
  const actual = hits.get(entry.clip) / SAMPLES
  assert(
    Math.abs(actual - expected) <= 0.05,
    `权重归一（${entry.clip}）`,
    `实测命中率 ${actual.toFixed(4)}，期望 ${expected.toFixed(4)}（weight ${entry.weight} / 合计 ${totalWeight}）`,
  )
}

// 命中率与权重同序：权重更大的必须命中更多（同序即"加权"这件事真的生效）
const sortedByWeight = [...schedule].filter((e) => hits.has(e.clip)).sort((a, b) => a.weight - b.weight)
for (let i = 1; i < sortedByWeight.length; i += 1) {
  const lower = sortedByWeight[i - 1]
  const higher = sortedByWeight[i]
  if (higher.weight === lower.weight) continue
  assert(
    hits.get(higher.clip) > hits.get(lower.clip),
    `命中率与权重同序（${higher.clip} > ${lower.clip}）`,
    `${higher.clip} 权重 ${higher.weight} 命中 ${hits.get(higher.clip)}，` +
      `${lower.clip} 权重 ${lower.weight} 命中 ${hits.get(lower.clip)}`,
  )
}

// 相邻不重复：真实流程里 current 会在 sit 与待机 clip 之间来回，
// 这里直接按"最坏情况"跑——每一轮都把上一轮的结果当 current。
{
  let current = 'sit'
  const rng = mulberry32(777)
  let repeated = ''
  for (let i = 0; i < 4000; i += 1) {
    const picked = pickIdleClip({ pool: idlePool, schedule, current, canWalk: true, rng })
    if (picked === current) {
      repeated = current
      break
    }
    current = picked
    if (i % 2 === 1) current = 'sit' // 中间夹一个 sit，贴近真实节奏
  }
  assert(repeated === '', '相邻两次待机 clip 不相同', `连续两轮选中同一个 clip：${repeated}`)
}

// 权重 0 永不选中：合成一张含 0 权重条目的表（真实表不许有 0 权重，那条在 A 组已断言）
{
  const zeroSchedule = [
    { clip: 'groom', weight: 0, minMs: 4000, maxMs: 6000 },
    { clip: 'sleep', weight: 1, minMs: 12000, maxMs: 20000 },
  ]
  const rng = mulberry32(4242)
  let zeroHits = 0
  for (let i = 0; i < 4000; i += 1) {
    if (pickIdleClip({ pool: ['groom', 'sleep'], schedule: zeroSchedule, current: 'sit', canWalk: true, rng }) === 'groom') {
      zeroHits += 1
    }
  }
  assert(zeroHits === 0, '权重 0 永不选中', `权重 0 的 groom 被选中 ${zeroHits} 次`)
}

// 表里没有条目的池成员（当前是 side-sit）永不选中
{
  const noEntry = idlePool.filter((c) => !schedule.some((e) => e.clip === c))
  if (noEntry.length > 0) {
    const rng = mulberry32(909)
    let hits2 = 0
    for (let i = 0; i < 4000; i += 1) {
      if (noEntry.includes(pickIdleClip({ pool: idlePool, schedule, current: 'sit', canWalk: true, rng }))) hits2 += 1
    }
    assert(hits2 === 0, '调度表里没有条目的 clip 永不选中', `${noEntry.join(', ')} 被选中 ${hits2} 次`)
  }
}

// canWalk = false → walk 永不入选
{
  const rng = mulberry32(31337)
  let walkHits = 0
  for (let i = 0; i < 4000; i += 1) {
    if (pickIdleClip({ pool: idlePool, schedule, current: 'sit', canWalk: false, rng }) === WALK_CLIP) walkHits += 1
  }
  assert(walkHits === 0, 'canWalk=false 时 walk 永不入选', `walk 被选中 ${walkHits} 次`)
}

// 没有候选时返回 current（不返回空串、不抛错）
{
  const only = pickIdleClip({ pool: ['groom'], schedule, current: 'groom', canWalk: true })
  assert(only === 'groom', '无候选时返回 current', `返回了 ${JSON.stringify(only)}`)
  const empty = pickIdleClip({ pool: [], schedule, current: 'sit', canWalk: true })
  assert(empty === 'sit', '空池时返回 current', `返回了 ${JSON.stringify(empty)}`)
}

// ---------------------------------------------------------------------------
// C. 停留时长
// ---------------------------------------------------------------------------

{
  const rng = mulberry32(5150)
  for (const entry of schedule) {
    let minSeen = Infinity
    let maxSeen = -Infinity
    let allInt = true
    for (let i = 0; i < 400; i += 1) {
      const value = idleHoldMs(entry.clip, schedule, rng)
      if (!Number.isInteger(value)) allInt = false
      minSeen = Math.min(minSeen, value)
      maxSeen = Math.max(maxSeen, value)
    }
    assert(
      minSeen >= entry.minMs && maxSeen <= entry.maxMs,
      `idleHoldMs 落在区间内（${entry.clip}）`,
      `实测 ${minSeen}–${maxSeen}，区间 ${entry.minMs}–${entry.maxMs}`,
    )
    assert(allInt, `idleHoldMs 返回整毫秒（${entry.clip}）`, 'setTimeout 认小数，但整毫秒便于日志对账')
    assert(
      maxSeen > minSeen,
      `idleHoldMs 真的在区间里取值（${entry.clip}）`,
      `400 次采样只见到 ${minSeen}–${maxSeen} —— 没有随机化，等于固定时长`,
    )
  }
  const groom = schedule.find((e) => e.clip === 'groom')
  assert(
    idleHoldMs('groom', schedule, () => 0) === groom.minMs,
    'idleHoldMs 下界（rng → 0）',
    `得到 ${idleHoldMs('groom', schedule, () => 0)}，期望 ${groom.minMs}`,
  )
  assert(
    idleHoldMs('groom', schedule, () => 1) <= groom.maxMs && idleHoldMs('groom', schedule, () => 1) >= groom.maxMs - 1,
    'idleHoldMs 上界（rng → 1）',
    `得到 ${idleHoldMs('groom', schedule, () => 1)}，期望 ${groom.maxMs}（或 maxMs - 1）`,
  )
  assert(
    idleHoldMs('不存在的 clip', schedule, () => 0.5, 12000) === 12000,
    '表外 clip 用兜底时长',
    `得到 ${idleHoldMs('不存在的 clip', schedule, () => 0.5, 12000)}，期望 12000`,
  )
}

{
  const value = holdMsInRange({ minMs: baseMin, maxMs: baseMax }, mulberry32(11))
  assert(
    value >= baseMin && value <= baseMax,
    'sit 基准段时长落在区间内',
    `得到 ${value}，区间 ${baseMin}–${baseMax}`,
  )
}

// ---------------------------------------------------------------------------
// D. WorkArea 夹取
// ---------------------------------------------------------------------------

const workArea = { x: 0, y: 25, width: 1440, height: 800 }
const winSize = { width: 240, height: 360 }
const margin = edgeMargin

{
  const leftEdge = workArea.x + margin
  const rightEdge = workArea.x + workArea.width - margin - winSize.width
  const topEdge = workArea.y + margin
  const bottomEdge = workArea.y + workArea.height - margin - winSize.height

  assert(leftEdge < rightEdge && topEdge < bottomEdge, '夹取前提：可用区域容得下窗口与边距', '试算区域太小，D 组断言无意义')

  const pulledLeftTop = clampWindowToWorkArea({ x: -9999, y: -9999 }, winSize, workArea, margin)
  assert(
    pulledLeftTop.x === leftEdge && pulledLeftTop.y === topEdge,
    '越界（左上）被拉回并保住边距',
    `得到 (${pulledLeftTop.x}, ${pulledLeftTop.y})，期望 (${leftEdge}, ${topEdge})`,
  )

  const pulledRightBottom = clampWindowToWorkArea({ x: 99999, y: 99999 }, winSize, workArea, margin)
  assert(
    pulledRightBottom.x === rightEdge && pulledRightBottom.y === bottomEdge,
    '越界（右下）被拉回并保住边距',
    `得到 (${pulledRightBottom.x}, ${pulledRightBottom.y})，期望 (${rightEdge}, ${bottomEdge})`,
  )

  const inside = { x: 500, y: 200 }
  const untouched = clampWindowToWorkArea(inside, winSize, workArea, margin)
  assert(
    untouched.x === inside.x && untouched.y === inside.y,
    '区域内位置不被改动',
    `得到 (${untouched.x}, ${untouched.y})，期望 (${inside.x}, ${inside.y})`,
  )

  // 保边距：任意输入夹完之后，窗口矩形与 WorkArea 四边的距离都 ≥ margin
  let minGap = Infinity
  const rng = mulberry32(2024)
  for (let i = 0; i < 500; i += 1) {
    const raw = { x: rng() * 4000 - 1000, y: rng() * 2000 - 500 }
    const p = clampWindowToWorkArea(raw, winSize, workArea, margin)
    minGap = Math.min(
      minGap,
      p.x - workArea.x,
      workArea.x + workArea.width - (p.x + winSize.width),
      p.y - workArea.y,
      workArea.y + workArea.height - (p.y + winSize.height),
    )
  }
  assert(minGap >= margin - 1e-9, '夹取后四边距离 ≥ 边距', `最小距离 ${minGap.toFixed(2)}，边距 ${margin}`)

  // 窗口比可用区域还大时不许算出 NaN / 不倒退
  const tiny = { x: 0, y: 0, width: 200, height: 200 }
  const overflow = clampWindowToWorkArea({ x: 50, y: 50 }, winSize, tiny, margin)
  assert(
    Number.isFinite(overflow.x) && Number.isFinite(overflow.y) && overflow.x === tiny.x + margin,
    '窗口大于可用区域时退回下界（不出 NaN）',
    `得到 (${overflow.x}, ${overflow.y})`,
  )
}

// ---------------------------------------------------------------------------
// E. 走动积分
// ---------------------------------------------------------------------------

{
  const startX = 500
  const startY = 200

  // 走满距离：done 出现、总位移 ≈ 请求距离
  let pos = { x: startX, y: startY }
  let remaining = 100
  let total = 0
  let steps = 0
  let done = false
  while (!done && steps < 100000) {
    const step = advanceWalkStep(pos, winSize, 1, runSpeed, 16.7, remaining, workArea, margin)
    total += Math.abs(step.pos.x - pos.x)
    assert(step.pos.y === pos.y, '走动只改水平位置', `y 从 ${pos.y} 变成 ${step.pos.y}`)
    pos = step.pos
    remaining = step.remainingPx
    done = step.done
    steps += 1
  }
  assert(done, '走满距离后 done=true', `${steps} 步后仍未结束`)
  assert(Math.abs(total - 100) <= 0.01, '走满距离的总位移等于请求距离', `总位移 ${total.toFixed(3)}，请求 100`)
  assert(remaining <= 1e-6, '走满后 remainingPx 归零', `remainingPx = ${remaining}`)

  // 到边即停：从右侧边界附近往右走一步就该 done，且不越界
  const rightEdge = workArea.x + workArea.width - margin - winSize.width
  const nearEdge = { x: rightEdge - 2, y: startY }
  const step = advanceWalkStep(nearEdge, winSize, 1, runSpeed, 16.7 * 10, 100, workArea, margin)
  assert(step.done, '撞到边距时 done=true', `pos.x = ${step.pos.x.toFixed(2)}，边距线 ${rightEdge}`)
  assert(step.pos.x <= rightEdge + 1e-9, '到边后不越界', `pos.x = ${step.pos.x}，上界 ${rightEdge}`)

  // 方向：dir < 0 时向左，且同样受边界约束
  const leftStep = advanceWalkStep({ x: 500, y: startY }, winSize, -1, runSpeed, 16.7, 100, workArea, margin)
  assert(leftStep.pos.x < 500 && !leftStep.done, 'dir=-1 向左且未到边时继续走', `pos.x = ${leftStep.pos.x}`)

  const leftEdge = workArea.x + margin
  const leftStop = advanceWalkStep({ x: leftEdge + 2, y: startY }, winSize, -1, runSpeed, 16.7 * 10, 100, workArea, margin)
  assert(leftStop.done && leftStop.pos.x >= leftEdge - 1e-9, '向左到边即停且不越界', `pos.x = ${leftStop.pos.x}`)

  // dt = 0（第一帧只建立时间基准）：不位移、不算结束
  const zero = advanceWalkStep({ x: 500, y: startY }, winSize, 1, runSpeed, 0, 100, workArea, margin)
  assert(
    zero.pos.x === 500 && zero.remainingPx === 100 && !zero.done,
    'dt=0 不位移不结束',
    `pos.x = ${zero.pos.x}、remainingPx = ${zero.remainingPx}、done = ${zero.done}`,
  )

  // 单步位移不得超过"距离 / 速度 / dt"三者的约束（速度别写反成帧数）
  const one = advanceWalkStep({ x: 500, y: startY }, winSize, 1, runSpeed, 1000, 100, workArea, margin)
  assert(
    Math.abs(one.pos.x - 500 - runSpeed) < 1e-9,
    '1 秒位移等于 PET_RUN_SPEED_PX_S',
    `1 秒走了 ${(one.pos.x - 500).toFixed(3)}px，速度 ${runSpeed}px/s`,
  )
  const capped = advanceWalkStep({ x: 500, y: startY }, winSize, 1, runSpeed, 1000, 5, workArea, margin)
  assert(
    Math.abs(capped.pos.x - 505) < 1e-9 && capped.done && capped.remainingPx <= 1e-6,
    '单步不超过剩余距离',
    `pos.x = ${capped.pos.x}、remainingPx = ${capped.remainingPx}、done = ${capped.done}`,
  )
}

// ---------------------------------------------------------------------------
// 5. 悬停 / 眼神的可见性护栏（真机 7.2 ② 回归：幅度调太小会变成"没反应"）
//
// 这类退化不报错、不崩溃，只是猫在 0.5× 的 96×104 画布上肉眼看不出互动——
// 属于「没有任何症状的失效」，必须编译成会红的断言（AGENTS.md 铁律 5）。
// ---------------------------------------------------------------------------

const gazeYaw = parseNumberConst('PET_GAZE_YAW_MAX_DEG')
const gazePitch = parseNumberConst('PET_GAZE_PITCH_MAX_DEG')
const gazeTau = parseNumberConst('PET_GAZE_TAU_MS')
const hoverEar = parseNumberConst('PET_HOVER_EAR_DEG')
const hoverHeadPitch = parseNumberConst('PET_HOVER_HEAD_PITCH_DEG')
const hoverHeadRoll = parseNumberConst('PET_HOVER_HEAD_ROLL_DEG')
const hoverTailWag = parseNumberConst('PET_HOVER_TAIL_WAG_DEG')
const hoverSwayPeriod = parseNumberConst('PET_HOVER_SWAY_PERIOD_MS')
const pettedMs = parseNumberConst('PET_PETTED_MS')
const pettedHeadPitch = parseNumberConst('PET_PETTED_HEAD_PITCH_DEG')
const pettedHeadRoll = parseNumberConst('PET_PETTED_HEAD_ROLL_DEG')
const pettedEar = parseNumberConst('PET_PETTED_EAR_DEG')
const pettedEyeSquint = parseNumberConst('PET_PETTED_EYE_SQUINT')
const pettedTailWag = parseNumberConst('PET_PETTED_TAIL_WAG_DEG')
const pettedSwayPeriod = parseNumberConst('PET_PETTED_SWAY_PERIOD_MS')
const pettedTau = parseNumberConst('PET_PETTED_TAU_MS')

assert(gazeYaw >= 18, '眼神 yaw 上限在 0.5× 下肉眼可见（≥18°）', `当前 ${gazeYaw}°`)
assert(gazePitch >= 12, '眼神 pitch 上限在 0.5× 下肉眼可见（≥12°）', `当前 ${gazePitch}°`)
assert(gazeTau <= 120, '眼神阻尼足够跟手（≤120ms）', `当前 ${gazeTau}ms`)
assert(hoverEar >= 10, '悬停竖耳在 0.5× 下肉眼可见（≥10°）', `当前 ${hoverEar}°`)
assert(hoverHeadPitch >= 6, '悬停抬头在 0.5× 下肉眼可见（≥6°）', `当前 ${hoverHeadPitch}°`)
assert(hoverHeadRoll >= 4, '悬停歪头有摆幅（≥4°）', `当前 ${hoverHeadRoll}°`)
assert(hoverTailWag >= 8, '悬停尾尖有摆幅（≥8°）', `当前 ${hoverTailWag}°`)
assert(hoverSwayPeriod >= 800 && hoverSwayPeriod <= 4000, '悬停摆动周期自然（0.8–4s）', `当前 ${hoverSwayPeriod}ms`)

// 摸头反应（design D17）的可见性下限：同上，小到看不见等于没做。
assert(pettedHeadPitch >= 8, '摸头低头在 0.5× 下肉眼可见（≥8°）', `当前 ${pettedHeadPitch}°`)
assert(pettedHeadRoll >= 4, '摸头蹭头有摆幅（≥4°）', `当前 ${pettedHeadRoll}°`)
assert(pettedEar >= 8, '摸头贴耳在 0.5× 下肉眼可见（≥8°）', `当前 ${pettedEar}°`)
assert(pettedEyeSquint >= 0.4 && pettedEyeSquint <= 0.85, '摸头眯眼明显但不至于全闭（0.4–0.85）', `当前 ${pettedEyeSquint}`)
assert(pettedTailWag >= 8, '摸头尾巴慢摆有摆幅（≥8°）', `当前 ${pettedTailWag}°`)
assert(pettedSwayPeriod >= 600 && pettedSwayPeriod <= 2500, '摸头摆动周期比悬停慢、但看得见（0.6–2.5s）', `当前 ${pettedSwayPeriod}ms`)
assert(pettedTau <= 400, '摸头阻尼不至于慢到像卡住（≤400ms）', `当前 ${pettedTau}ms`)
assert(pettedMs >= 800 && pettedMs <= 4000, '摸头反应时长够看清低头→蹭→抬头（0.8–4s）', `当前 ${pettedMs}ms`)

// 持续摸头（按住不放，D17 增强）：时间参数不能失效到按不住 / 余韵闪没 / 飘心刷屏。
const petHoldMs = parseNumberConst('PET_PET_HOLD_MS')
const petAfterglowMs = parseNumberConst('PET_PET_AFTERGLOW_MS')
const petHeartPulseMs = parseNumberConst('PET_PET_HEART_PULSE_MS')
const pettedGazeDamp = parseNumberConst('PET_PETTED_GAZE_DAMP')
const pettedEarFlutter = parseNumberConst('PET_PETTED_EAR_FLUTTER_DEG')
const pettedEarFlutterHz = parseNumberConst('PET_PETTED_EAR_FLUTTER_HZ')
assert(petHoldMs >= 180 && petHoldMs <= 400, '按住起步阈值跟手且不和单击抢（0.18–0.4s）', `当前 ${petHoldMs}ms`)
assert(petAfterglowMs >= 600 && petAfterglowMs <= 2400, '松手余韵够飘完爱心又不过长（0.6–2.4s）', `当前 ${petAfterglowMs}ms`)
assert(petHeartPulseMs >= 350 && petHeartPulseMs <= 1200, '持续摸飘心节奏不刷屏也不断档（0.35–1.2s）', `当前 ${petHeartPulseMs}ms`)
assert(pettedGazeDamp >= 0.3 && pettedGazeDamp <= 0.9, '摸头时压低眼神跟随但不断联（0.3–0.9）', `当前 ${pettedGazeDamp}`)
assert(pettedEarFlutter >= 1 && pettedEarFlutter <= 5, '摸头耳朵轻抖在 0.5× 下看得见（1–5°）', `当前 ${pettedEarFlutter}°`)
assert(pettedEarFlutterHz >= 4 && pettedEarFlutterHz <= 10, '耳朵轻抖频率像舒服而非抽搐（4–10Hz）', `当前 ${pettedEarFlutterHz}Hz`)

// 追光标已删（design D17：真机口径被否，用户要的是自主小跑 + 摸头）：
// 常量一旦被谁加回来（连带整段逻辑复活），这条会红。Pet.vue 侧由
// `!petVueSource.includes('startApproach')` 一起守。
assert(
  !petSource.includes('PET_APPROACH'),
  'pet.ts 不再有 PET_APPROACH_* 追光标常量',
  '用户口径已删掉追光标（D17）；要恢复先改 spec 与 D17，别只把常量加回来',
)
const petVueSource = readFileSync(resolve(HERE, '../src/views/Pet.vue'), 'utf8')
assert(
  !petVueSource.includes('startApproach') && !petVueSource.includes('canApproachNow'),
  'Pet.vue 不再有追光标逻辑（startApproach / canApproachNow）',
  '追光标已删（D17）；残留函数说明迁移做了一半',
)

// 舔毛两式（design D19）：用户口径是「两种都要」——抬爪舔爪洗脸（groom）与埋头舔胸口 / 前腿毛（lick-coat），
// 待机轮流出现。两条都得在调度表里且权重同量级（≥3），不然其中一种会「几乎看不见」。
const groomEntry = schedule.find((e) => e.clip === 'groom')
const lickCoatEntry = schedule.find((e) => e.clip === 'lick-coat')
assert(!!groomEntry, '调度表含 groom（舔爪洗脸）', `实际：${scheduleClips.join(', ')}`)
assert(!!lickCoatEntry, '调度表含 lick-coat（埋头舔毛）', `实际：${scheduleClips.join(', ')}`)
if (groomEntry && lickCoatEntry) {
  assert(
    lickCoatEntry.weight >= 3 && groomEntry.weight >= 3,
    '两种舔毛的调度权重都 ≥3（待机里看得见）',
    `groom = ${groomEntry.weight}、lick-coat = ${lickCoatEntry.weight}`,
  )
  assert(
    lickCoatEntry.maxMs >= 4000,
    '埋头舔毛至少停 4s（舔 4–5 下才看得出在舔）',
    `lick-coat = ${lickCoatEntry.minMs}–${lickCoatEntry.maxMs}`,
  )
}
assert(
  idlePool.includes('lick-coat') && idlePool.includes('groom'),
  '待机池含两种舔毛 clip',
  `PET_MODEL_IDLE_CLIPS = ${idlePool.join(', ')}`,
)
const modelClips = parseStringArray('PET_MODEL_CLIPS')
assert(
  modelClips.includes('lick-coat'),
  'PET_MODEL_CLIPS 含 lick-coat（与 GLB animations 双向比对由 petmodel_test.go 负责）',
  `PET_MODEL_CLIPS = ${modelClips.join(', ')}`,
)

// 全屏暂停只拦提醒、不拦宠物（design D18）：用户工作时（VS Code / 浏览器全屏）猫要照常自己玩。
// 这条护栏钉住三件事：① 有 petPaused 且把 fullscreen 摘出去；② 待机调度 / 小跑读的是 petPaused；
// ③ 全屏时不再弹「检测到全屏应用，我先不打扰」的气泡。删掉或改回 paused 任一处都会红。
assert(
  /const petPaused = computed\(\(\) => paused\.value && pauseReason\.value !== 'fullscreen'\)/.test(petVueSource),
  'Pet.vue 有 petPaused（全屏不算宠物暂停）',
  '找不到 `const petPaused = computed(() => paused.value && pauseReason.value !== \'fullscreen\')`',
)
assert(
  !/if \(paused\.value\) \{[\s\S]{0,200}?playIdleSegment\('sleep'/.test(petVueSource),
  'pickNextIdleClip 不再用 paused 判 sleep',
  '仍用 paused.value 时会因全屏长期装睡——应改用 petPaused.value',
)
assert(
  !/!paused\.value &&\s*\n\s*document\.visibilityState === 'visible'/.test(petVueSource),
  'canWalkNow 不再用 paused 判小跑',
  '仍用 !paused.value 时全屏下不会自己跑——应改用 !petPaused.value',
)
assert(
  /const pauseBubbleVisible = computed\(\(\) => petPaused\.value\)/.test(petVueSource),
  '暂停气泡只跟 petPaused 走（全屏不弹「我先不打扰」）',
  'pauseBubbleVisible 仍直接读 paused 或已变更写法',
)
assert(
  /watch\(petPaused,/.test(petVueSource),
  'watch 的是 petPaused（切全屏不打断正在舔毛 / 小跑的猫）',
  'watch(paused, …) 会在每次全屏进出时把猫拽回 sit',
)

// 起点停在边距带里也要能跑（D18 真机排查追加）：旧版 `band.x !== pos.x` 直接回 sit，
// 猫停在贴边位置后就「永远不再跑」（真机 0 次小跑日志的根因之一）。
assert(
  /forcedDir/.test(petVueSource) && !/if \(band\.x !== pos\.x\) \{\s*\n\s*stopWalk\(\)/.test(petVueSource),
  'startWalk 起点在边距带里时不再直接放弃（撑宽边界 + 第一段朝内跑）',
  '看起来又被改回「band.x !== pos.x → stopWalk 回 sit」，贴边的猫将永远不跑',
)

// 走动时侧身朝跑动方向（design D20）：起跑 / 掉头都要调 setFacing(dir)，收尾回正面
const facingCalls = (petVueSource.match(/setFacing\(/g) ?? []).length
assert(
  facingCalls >= 3 && /setFacing\(walkDir\)/.test(petVueSource) && /setFacing\(0\)/.test(petVueSource),
  'Pet.vue 起跑 / 掉头 setFacing(walkDir)、停下 setFacing(0)',
  `setFacing( 调用 ${facingCalls} 处；需要 startWalk、stepWalk 掉头、stopWalk 三处`,
)
// 伸懒腰要看得到身体（D20 追加）：stretch 切过去必须是侧身（setFacing(1)），不能正面朝用户
assert(
  /if \(clip === 'stretch'\) modelHandle\.setFacing\(1\)/.test(petVueSource),
  "switchToClip 对 stretch 侧身（setFacing(1)）",
  "找不到 `if (clip === 'stretch') modelHandle.setFacing(1)`：伸懒腰会又变成正面看不到身体",
)

// 持续摸头（按住不放）：接线断了不会报错，只会「按了没反应 / 松手永远低头 / 拖动时挂着摸头姿态」。
assert(
  /function beginHoldPet\(\)/.test(petVueSource) &&
    /function releaseHoldPet\(graceful: boolean\)/.test(petVueSource) &&
    /petHoldTimer = window\.setTimeout\(/.test(petVueSource) &&
    /if \(holdPetting\) releaseHoldPet\(true\)/.test(petVueSource) &&
    /if \(petHoldActive\) releaseHoldPet\(false\)/.test(petVueSource),
  'Pet.vue 按住持续摸头接线完整（起步计时 → beginHoldPet → 松手余韵 / 取消兜底）',
  '抽查 beginHoldPet / releaseHoldPet / petHoldTimer / 松手与取消调用，缺少任一处都会让按住摸头失效',
)

// 侧身走路要有「细长的猫身」+ 不笨的步态（design D21）：旧躯干是坐姿梨形（三轴半径几乎相等），
// 转 80° 侧身后仍是一颗圆球，用户连续两次否决。这里直接盯建模脚本的真相数值：
// ① 躯干椭球收细 ry、拉长 rz → 侧身（Body rot80）时 rz 是身长、ry 是体厚，长厚比 ≥ 1.7；
// ② walk 的步幅（肩 / 髋摆幅）要够大，并保留落地补偿（WALK_LIFT / STAND_LIFT），避免脚悬空或插地。
const buildCatSource = readFileSync(resolve(HERE, '../../tools/blender/petcat/build_cat.py'), 'utf8')
function tupleConst(name) {
  const m = buildCatSource.match(new RegExp(`${name}\\s*=\\s*\\(([^)]*)\\)`))
  if (!m) fatal(`build_cat.py 里找不到 ${name} = (…)`)
  return m[1].split(',').map((x) => Number(x.trim()))
}
const lowerR = tupleConst('BODY_LOWER_RADII')
const upperR = tupleConst('BODY_UPPER_RADII')
assert(
  lowerR.length === 3 && lowerR[0] === 0.064 && lowerR[1] <= 0.048 && lowerR[2] >= 0.080,
  '躯干下腹椭球是细长形（rx 不变、ry ≤ 0.048、rz ≥ 0.080）',
  `BODY_LOWER_RADII = (${lowerR.join(', ')})`,
)
assert(
  upperR.length === 3 && upperR[0] === 0.048 && upperR[1] <= 0.038 && upperR[2] >= 0.056,
  '躯干上胸椭球是细长形（rx 不变、ry ≤ 0.038、rz ≥ 0.056）',
  `BODY_UPPER_RADII = (${upperR.join(', ')})`,
)
assert(
  lowerR[2] / lowerR[1] >= 1.7,
  '侧身身长 / 体厚 ≥ 1.7（细长猫身，不是圆球）',
  `rz/ry = ${(lowerR[2] / lowerR[1]).toFixed(2)}`,
)
const walkAct = buildCatSource.match(/"walk": \[([\s\S]*?)\n    \],/)
if (!walkAct) fatal('build_cat.py 里找不到 ACTIVE["walk"]')
const shoulderAmp = Number((walkAct[1].match(/A\("FrontUpperL", "x", ([\d.]+)/) ?? [])[1])
const thighAmp = Number((walkAct[1].match(/A\("HindThighL", "x", ([\d.]+)/) ?? [])[1])
assert(
  shoulderAmp >= 28 && thighAmp >= 20,
  'walk 步幅够大（肩摆 ≥ 28°、髋摆 ≥ 20°）',
  `FrontUpperL = ${shoulderAmp}°、HindThighL = ${thighAmp}°`,
)
assert(
  /WALK_LIFT\s*=\s*-[\d.]+/.test(buildCatSource) && /STAND_LIFT\s*=\s*-[\d.]+/.test(buildCatSource)
    && /P\["stand"\] = \{\s*\n\s*"CatRoot": \{"loc": \(0\.0, 0\.0, STAND_LIFT\)/.test(buildCatSource),
  'stand / walk 保留落地补偿（STAND_LIFT / WALK_LIFT），爪底贴地',
  '缺 STAND_LIFT 或 stand 的 CatRoot 没挂补偿 → 站立时整只猫悬空',
)

// ---------------------------------------------------------------------------

if (failures.length > 0) {
  for (const line of failures) console.error(`[check-pet-motion] 失败：${line}`)
  console.error(`[check-pet-motion] ${failures.length} 条断言不成立（通过 ${passed} 条）`)
  process.exit(1)
}
console.log(`[check-pet-motion] 通过：${passed} 条断言（调度表 ${schedule.length} 条、待机池 ${idlePool.length} 条）`)
