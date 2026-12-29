<script lang="ts" setup>
// 桌面宠物窗口的渲染层（路由 /pet，meta.bare = true，故不套 AppShell）。
//
// 它是「提醒的化身」，不是装饰：
//   到点提醒 → 切到「等待你处理」并冒气泡说话；打卡完成（待处理清空）→ 庆祝。
//
// 四种渲染形态，统一在同一个容器里（形态由 Go 侧 PetPack.kind 说了算）：
//   1. builtin：程序化 SVG（呼吸 + 眨眼），不依赖任何素材文件——新用户开箱就有宠物；
//   2. sprite ：<canvas> 画图集（单帧 192×208，8 列 × 9 行），素材来自 codex/导入；
//   3. image  ：一张静态图 + 程序化动效（呼吸/摇摆/眨眼）；
//   4. model  ：GLB 资产 + three.js 实时渲染（渲染细节全在 lib/pet-model.ts）。
//
// 状态与事件：只订阅【既有】事件 reminder:fired / reminder:changed（见 lib/reminder），
// 不为宠物新增事件常量——事件契约里没有宠物域，多一个域就多一处镜像要维护。
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { Screens, Window } from '@wailsio/runtime'
import {
  AckSitBubble,
  CollapsePet,
  CompleteReminder,
  DismissPresentationSuggestion,
  ExpandPet,
  GetDeferralState,
  GetPauseState,
  GetPetGrowth,
  GetPetImage,
  GetPetPack,
  GetPetSettings,
  GetPetSprite,
  GetRestModeSnapshot,
  GetSitSnapshot,
  GetUpdateState,
  ListPendingFires,
  MuteSitToday,
  OpenMainWindow,
  OpenUpdatePage,
  SetPetBubbleHeight,
  SetPetBubbleVisible,
  SetPresentationMode,
  SetSitTone,
  SkipUpdateVersion,
  SnoozeReminder,
  SnoozeSitNudge,
  TakeActiveBreak,
} from '../../bindings/morrow/app.js'
import { invoke } from '../lib/invoke'
import { useEvent } from '../composables/useEvent'
import { ReminderEvent, type ReminderFiredPayload } from '../lib/reminder'
import { State as RestModeState, type Snapshot as RestModeSnapshot } from '../../bindings/morrow/internal/restmode/models.js'
import { logInfo, logWarn } from '../lib/log'
import { SitAction, sitActionLabel, sitMoodClass } from '../lib/sit'
import {
  ActionID,
  BubbleKind as SitBubbleKindEnum,
  State as SitStateEnum,
  Tone as SitToneEnum,
} from '../../bindings/morrow/internal/sit/models.js'
import {
  FRAME_H,
  FRAME_W,
  PET_ANIM_CLIP,
  PET_ANIM_ROW,
  PET_AUTO_COLLAPSE_MS,
  PET_BUBBLE_FIT_WAIT_MS,
  PET_CELEBRATE_MS,
  PET_CLICK_MAX_TRAVEL_PX,
  PET_COLS,
  PET_DANGLE_CLICK_MS,
  PET_DANGLE_MAX_MS,
  PET_DANGLE_POLL_MS,
  PET_DRAG_TRAVEL_PX,
  PET_EXPAND_GRACE_MS,
  PET_FPS,
  PET_GAZE_IDLE_MS,
  PET_IDLE_FPS,
  PET_IMAGE_BLINK_HOLD_MS,
  PET_IMAGE_BLINK_MAX_MS,
  PET_IMAGE_BLINK_MIN_MS,
  PET_IMAGE_BREATH_MS,
  PET_IMAGE_DEFAULT_MOTION,
  PET_IMAGE_SWAY_DEG,
  PET_JS_DRAG_FALLBACK,
  PET_MODEL_BASE_HOLD_MS,
  PET_MODEL_IDLE_CLIP,
  PET_MODEL_IDLE_CLIPS,
  PET_MODEL_IDLE_SCHEDULE,
  PET_MODEL_IDLE_SWAP_MS,
  PET_MODEL_MAX_DT_MS,
  PET_PET_AFTERGLOW_MS,
  PET_PET_HEART_PULSE_MS,
  PET_PET_HOLD_MS,
  PET_PETTED_MS,
  PET_PRESS_STALE_MS,
  PET_RUN_CLIP_TIME_SCALE,
  PET_RUN_LEG_MAX_PX,
  PET_RUN_LEG_MIN_PX,
  PET_RUN_LEGS,
  PET_RUN_SPEED_PX_S,
  PET_SETTINGS_POLL_MS,
  PET_TOAST_MS,
  PET_WALK_EDGE_MARGIN_PX,
  PET_WAVE_MS,
  PetAnim,
  PetEvent,
  PetKind,
  PetSlot,
  growthStageClass,
  type GrowthStage,
  type PetAnimValue,
  type PetAppearancePayload,
  type PetCursorPayload,
  type PetDockedPayload,
  type PetDockSide,
  type PetKindValue,
} from '../lib/pet'
// 待机选片 / 停留时长 / 走动积分是**纯函数**（lib/pet-motion.ts，不 import three / wails / vue），
// 由 frontend/scripts/check-pet-motion.mjs 做机器检查。数值的真相仍在 lib/pet.ts，这里只调算法。
import {
  WALK_CLIP,
  advanceWalkStep,
  clampWindowToWorkArea,
  holdMsInRange,
  idleHoldMs,
  pickIdleClip,
  type MotionRect,
  type MotionSize,
} from '../lib/pet-motion'
// 【只导入类型】`import type` 在编译后会被完全擦除，three（约 600KB）不会因此进主 chunk——
// 真正的运行时加载在 loadModelPack 里用动态 import。改成值导入就等于白做隔离（设计 D9）。
import type { PetModelHandle } from '../lib/pet-model'

/** 待处理提醒（用绑定返回类型反推，不手写镜像——Go 侧一改这里立刻跟着变）。 */
type PendingFire = NonNullable<Awaited<ReturnType<typeof ListPendingFires>>>[number]

/** 久坐快照/气泡同样用绑定返回类型反推，避免前端手写第二份快照。 */
type SitSnapshotData = Awaited<ReturnType<typeof GetSitSnapshot>>
type SitBubbleData = NonNullable<SitSnapshotData['bubble']>

/** 单个素材包的元信息（形态 / 槽位 / 动效参数），用于决定按哪种形态渲染。 */
type PetPackInfo = NonNullable<Awaited<ReturnType<typeof GetPetPack>>>

/** 更新状态同样由绑定类型反推；M1 只读，不下载安装。 */
type UpdateStateData = Awaited<ReturnType<typeof GetUpdateState>>

/**
 * `Screens.GetAll()` 返回项的骨架。
 *
 * 只声明本文件用到的 `WorkArea`（镜像 Go 侧 `a.app.Screen.GetAll()` 的 `wa`）：
 * 走动夹取要的是"排除菜单栏 / Dock 后的可用区域"，不是含 Dock 的 Bounds——
 * 按 Bounds 夹会让宠物走到 Dock 底下去（Go 的 petDockTarget 用的也是 WorkArea）。
 */
type WailsScreen = { WorkArea?: { X: number; Y: number; Width: number; Height: number } }

// ---- 渲染状态 ----

/** 精灵图缩放倍数（0.5–2.0，由设置页控制）。 */
const scale = ref(1)
/** 当前选中的素材包 ID（'builtin' = 内置 SVG 形象）。 */
const packID = ref('')
/**
 * 渲染模式（取值见 lib/pet 的 PetKind，与 Go 侧的 PetKind* 一一对应）。
 *
 * sprite 才需要 canvas 与逐帧循环；image 只用一张 <img> + CSS 动效；
 * model 是一块 WebGL 画布（详见 lib/pet-model.ts）；builtin 是纯 SVG。
 * 四者互斥，靠 v-if / v-else-if 切换。
 */
const mode = ref<PetKindValue>(PetKind.Builtin)
/** 单图形态的主图 data URI（空表示还没加载成功）。 */
const imageSrc = ref('')
/** 单图形态的闭眼图 data URI（空表示这个包没提供 blink）。 */
const blinkSrc = ref('')
/** 当前是否处在一次眨眼里（只在有 blink 图时有意义）。 */
const blinkOn = ref(false)
/** 单图形态的呼吸幅度（来自素材包，已在后端夹取）。 */
const imageBob = ref<number>(PET_IMAGE_DEFAULT_MOTION.bob)
/** 单图形态的摇摆倍数（同上）。 */
const imageSway = ref<number>(PET_IMAGE_DEFAULT_MOTION.sway)
/** 眨眼定时器句柄（0 表示没有排期）。 */
let blinkTimer = 0
/** 当前动画（决定画图集的哪一行）。 */
const anim = ref<PetAnimValue>(PetAnim.Idle)

/**
 * 芽生长档位（0–4，后端 GetPetGrowth 返回的 stage）。
 *
 * 初值 0：首启尚未拉到数据时显示健康小苗；读取失败时保持上一次值，不闪回。
 */
const growth = ref<GrowthStage>(0)

// ---- 一次性提示（拖放换装的结果）----

/** 提示文案（空串表示不显示）。 */
const petToast = ref('')
/** 提示是否为成功态（失败用危险色）。 */
const petToastOk = ref(true)
/** 提示的自动消失定时器。 */
let toastTimer = 0

/**
 * 显示一条一次性提示。
 *
 * 之所以不复用气泡链：气泡是"有正事要说"的通道，有一条待处理提醒时不该被
 * "已换装"顶掉；而拖放反馈只需要在宠物脸上停两秒半。
 */
function showPetToast(message: string, ok: boolean): void {
  petToast.value = message
  petToastOk.value = ok
  if (toastTimer !== 0) {
    window.clearTimeout(toastTimer)
  }
  toastTimer = window.setTimeout(() => {
    petToast.value = ''
    toastTimer = 0
  }, PET_TOAST_MS)
}

// ---- 暂停状态 ----

/** 是否处于暂停状态（智能免打扰）。 */
const paused = ref(false)
/** 暂停原因（idle/lock/meeting/fullscreen/focus/calendar；空串表示未暂停）。 */
const pauseReason = ref('')
/**
 * 宠物自己的暂停信号（design D18）：**全屏应用不算**。
 *
 * Go 侧的 `GetPauseState` 同时管两件事：① 抑制系统提醒 ② 让宠物装睡「我先不打扰」。
 * 用户口径是「我工作时（VS Code / 浏览器全屏）猫咪照常在桌面自己玩，只是不弹提醒」——
 * 全屏是"工作时态"，不是"人不在"：这时提醒仍由 Go 抑制（数据照旧），但宠物这边
 * 不再切 sleep、不再停小跑、也不再弹「检测到全屏应用，我先不打扰」的气泡。
 * 其余原因（锁屏 / 离开 / 会议 / 专注 / 日历 / 演示）仍然整只暂停——人确实不在或不该打扰。
 */
const petPaused = computed(() => paused.value && pauseReason.value !== 'fullscreen')
/** 是否显示「进入演示模式」建议（后端已过滤设置/触发/会话）。 */
const suggestionVisible = ref(false)
/** 建议气泡动作的忙碌态，避免重复点击。 */
const presentationBusy = ref(false)
/** 是否有提醒正在自然停顿顺延（宠物显示「等你停下」）。 */
const deferring = ref(false)

// ---- 休息模式状态 ----

/**
 * 休息模式快照。
 *
 * 三种可见状态在宠物上分别对应：
 *   - warning：气泡显示预警文案（Go 侧按真实剩余分三档算好放进 cue_text，US-9）
 *   - countdown：宠物切到「陪做」姿态 + 气泡「陪你休息」+ 剩余秒数（US-27）
 *   - 其他（idle/done/skipped）：宠物不介入，走原有 pending 通道
 */
const restSnap = ref<RestModeSnapshot | null>(null)

// ---- 久坐感知状态 ----

/** 宠物窗口 4 秒轮询的久坐快照；null 表示尚未拉到。 */
const sitSnapshot = ref<SitSnapshotData | null>(null)
/** 更新检查状态（4 秒轮询；自动检查在 Go 侧，前端只负责显示）。 */
const updateState = ref<UpdateStateData | null>(null)
/**
 * 已确认展示的气泡本地钉住到 TTL 结束。
 *
 * 后端 Ack 语义是“已展示”，不是“已处理”；Ack 后 PendingSitSpeech 不再返回它。
 * 若只依赖轮询，气泡会在 4 秒后被下一轮空快照抹掉，用户来不及点「更多」。
 */
const pinnedSitBubble = ref<SitBubbleData | null>(null)
/** 当前待展示的久坐/欢迎气泡：优先服务端新气泡，否则保留本地钉住的一条。 */
const sitBubble = computed<SitBubbleData | null>(() => sitSnapshot.value?.bubble ?? pinnedSitBubble.value)
/** 主按钮（去掉 more；more 单独渲染成展开入口）。 */
const sitMainActions = computed(() =>
  (sitBubble.value?.actions ?? []).filter((action) => action !== ActionID.ActionMore),
)
/** 当前气泡是否带「更多」入口。 */
const sitHasMore = computed(() => (sitBubble.value?.actions ?? []).includes(ActionID.ActionMore))
/** 温和语气下不再提供「别这样说」。 */
const sitCanGentle = computed(() => (sitSnapshot.value?.tone ?? SitToneEnum.ToneSassy) !== SitToneEnum.ToneGentle)
/** 「更多」第二行是否展开。 */
const sitMoreOpen = ref(false)
/** 久坐动作在途，防重复点击。 */
const sitBusy = ref(false)
/** 已确认展示的久坐气泡 ID；避免 4 秒轮询重复 Ack。 */
let ackedSitBubbleID = ''

// ---- 气泡状态 ----

/** 待处理提醒数量；>0 时气泡可见。 */
const pendingCount = ref(0)
/** 气泡标题（提醒标题）。 */
const bubbleTitle = ref('')
/** 气泡正文（提醒内容，可为空）。 */
const bubbleText = ref('')
/**
 * 气泡顶部的场景名（回答"这是哪个计划"）。
 *
 * 【只有 ListPendingFires 能给】reminder:fired 的载荷里只有 scenario_id、没有场景名，
 * 故它由 applyPending 从 service.PendingFire.scenario_name 填充，
 * 事件到达时先留空（那一瞬气泡只有标题），异步刷新后补齐。
 */
const bubbleScenario = ref('')

/** 是否正在提交打卡动作：防止一次点击被重复提交（后端会拒绝重复打卡，但请求不该成串发出）。 */
const busy = ref(false)

/**
 * 气泡内的失败提示；空串表示不显示。
 *
 * 【为什么要有它】动作失败时只写日志，用户看到的是「点了没反应」；这条文案
 * 把失败变成可见事实。已被别处处理的场景走自愈路径，不显示这条。
 */
const bubbleError = ref('')

// ---- 气泡扩窗的运行时句柄 ----

/** 当前可见气泡的 DOM 引用（四个互斥分支共用；同一时刻只有一个挂载）。 */
const bubbleRef = ref<HTMLElement | null>(null)
/** 宠物本体：测量气泡需求时要用它的实际高度。 */
const petArtRef = ref<HTMLElement | null>(null)
/** 上次上报给 Go 的气泡总高度；相同值不重复调用。 */
let lastBubbleNeed = -1
/** 气泡尺寸观察器；气泡切换/卸载时重建。 */
let bubbleObserver: ResizeObserver | undefined
/** 适配是否正在执行；并发触发只排队一次，避免旧的测量结果最后落地。 */
let bubbleFitRunning = false
let bubbleFitQueued = false

/**
 * 把气泡的绝对需求换算成窗口总高度。
 *
 * 用 DOM 实测而不是复制 CSS 常量：内边距、间距、字号一旦调整，这里自动跟随。
 * 气泡被窗口顶部裁掉时 offsetHeight 仍是完整高度，故不会越量越矮。
 */
function measureBubbleNeed(bubble: HTMLElement): number {
  const art = petArtRef.value
  const petEl = bubble.parentElement
  if (!art || !petEl) return 0
  const styles = getComputedStyle(petEl)
  const padTop = parseFloat(styles.paddingTop) || 0
  const padBottom = parseFloat(styles.paddingBottom) || 0
  // 间距用两块的实际几何差，而不是读 row-gap：跨引擎的 flex gap 取值更稳，
  // 且气泡被顶部裁掉时 getBoundingClientRect 仍是完整盒子。
  const gap = Math.max(0, art.getBoundingClientRect().top - bubble.getBoundingClientRect().bottom)
  return Math.ceil(padTop + bubble.offsetHeight + gap + art.offsetHeight + padBottom)
}

/**
 * 让窗口适配当前气泡：先加宽，下一帧按实际宽度测量，再设置高度。
 *
 * 【为什么先加宽再测量】气泡的换行行数取决于窗口宽度。先按窄窗量会得到一个
 * 过高的窗口，再被宽度变化纠正，用户会看到一次多余的跳变。
 */
async function applyBubbleFit(): Promise<void> {
  if (bubbleFitRunning) {
    bubbleFitQueued = true
    return
  }
  bubbleFitRunning = true
  try {
    do {
      bubbleFitQueued = false
      await fitBubbleOnce()
    } while (bubbleFitQueued)
  } finally {
    bubbleFitRunning = false
  }
}

/** 单轮适配。串行化由 applyBubbleFit 负责。 */
async function fitBubbleOnce(): Promise<void> {
  // 拖拽手势中不改窗口几何：宠物正跟着鼠标走，扩窗会与之抢位置。
  if (petPressed) return
  const bubble = bubbleRef.value
  if (!bubble || bubble.offsetWidth === 0 || bubble.offsetHeight === 0) {
    lastBubbleNeed = -1
    try {
      await invoke(() => SetPetBubbleVisible(false), 'SetPetBubbleVisible')
    } catch (e) {
      logWarn('恢复宠物窗口尺寸失败', { err: String(e) })
    }
    return
  }

  try {
    await invoke(() => SetPetBubbleVisible(true), 'SetPetBubbleVisible')
  } catch (e) {
    logWarn('切换宠物气泡形态失败', { err: String(e) })
    return
  }
  await nextTick()
  // WebKit 会把「可见但非前台」的窗口也报成 hidden，此时 rAF 会被暂停；
  // 只等 rAF 会让适配永远挂起。用超时兜底，保证测量一定会发生。
  await new Promise<void>((resolve) => {
    const timer = window.setTimeout(resolve, PET_BUBBLE_FIT_WAIT_MS)
    window.requestAnimationFrame(() => {
      window.clearTimeout(timer)
      resolve()
    })
  })

  const need = measureBubbleNeed(bubble)
  if (need <= 0) return
  if (need === lastBubbleNeed) return
  try {
    await invoke(() => SetPetBubbleHeight(need), 'SetPetBubbleHeight')
    lastBubbleNeed = need
  } catch (e) {
    logWarn('调整宠物窗口高度失败', { err: String(e) })
  }
}

/** 重建气泡尺寸观察器：切到另一个气泡元素时旧观察器必须断开。 */
function observeBubble(el: HTMLElement | null): void {
  bubbleObserver?.disconnect()
  bubbleObserver = undefined
  if (!el) return
  bubbleObserver = new ResizeObserver(() => {
    void applyBubbleFit()
  })
  bubbleObserver.observe(el)
}

/** 手势结束后补一次适配：拖动期间被主动跳过，松手后要追平当前文案。 */
function refitBubbleAfterGesture(): void {
  if (bubbleRef.value) void applyBubbleFit()
}

// 气泡出现/消失/切换分支：重建观察器并立即适配。
watch(
  bubbleRef,
  (el) => {
    observeBubble(el)
    void applyBubbleFit()
  },
  { flush: 'post' },
)

// 缩放在设置页变化时，宠物高度变了但气泡本身未必变——观察器抓不到，主动重测。
watch(
  scale,
  () => {
    void applyBubbleFit()
  },
  { flush: 'post' },
)

// ---- 画布 / 动画循环的运行时句柄（不是响应式数据）----

/** canvas 元素引用（仅 sprite 模式存在）。 */
const canvasRef = ref<HTMLCanvasElement | null>(null)
/** 3D 模型画布的元素引用（仅 model 模式存在）。 */
const modelCanvasRef = ref<HTMLCanvasElement | null>(null)
/**
 * 当前 3D 渲染句柄（null 表示没有模型在渲染）。
 *
 * 非响应式：句柄内部有一个 rAF 循环，放进 ref 只会白白触发 Proxy 包装，
 * 而模板从不需要读它（画布本身由 mode 控制）。
 */
let modelHandle: PetModelHandle | null = null
/** 模型里实际可用的 clip 名集合（来自 GLB；缺 clip 时只能回落 sit 并出徽记）。 */
let modelClips = new Set<string>()
/** 当前正在播的 clip 名（空串表示还没播过）。 */
let currentClip = ''

/**
 * 拎起体态的 clip 名（拖拽覆盖层）。
 *
 * 【为什么不新增 PetAnim 状态】"被拎起来"不是状态语义（徽记要表达的是等待 / 庆祝 / 失败），
 * 加一个状态就要改 PET_ANIM_CLIP、可达状态集合、护栏与徽记语义（design D13）。
 * 所以走动 / 被拎起都走 **clip 覆盖层**：优先级 `覆盖 > resolveClip(anim) > 待机调度`。
 */
const DANGLE_CLIP = 'dangle'

/** 待机调度的计时器句柄（undefined 表示没有排期）。 */
let idleTimer: number | undefined
/** clip 覆盖层：非 null 时它压过 resolveClip(anim) 与待机调度（目前只有 dangle 用它）。 */
let overrideClip: string | null = null

// ---- 自主小跑（空闲时在当前位置附近左右折返，design D14）----

/** 是否正在小跑（含"正在取窗口位置/屏幕区域"那一段）。 */
let walking = false
/** 小跑推进的 rAF 句柄（0 表示没有在推进）。 */
let walkRaf = 0
/**
 * 小跑期间窗口位置的浮点累积。
 *
 * 【必须独立于 jsDragWantX/Y】两者都写 Window.SetPosition：共用一个变量的话
 * 拖拽一发生就互相覆盖（design Risks「走动与拖拽抢窗口位置」）。
 * 浮点：90px/s、60fps 下每帧 1.5px，每帧取整会累计误差（见 advanceWalkStep）。
 */
let walkPosX = 0
/** 小跑只水平跑：y 始终写回这个基准值（上下边与菜单栏 / Dock 的关系更敏感）。 */
let walkPosY = 0
let walkDir: 1 | -1 = 1
/** 本段（不折返的一口气）还剩多少像素。 */
let walkRemainingPx = 0
/** 本次小跑还剩几段；每跑完一段掉头继续，到 0 收尾回 sit（`PET_RUN_LEGS` = 4：左→右→左→右）。 */
let walkLegsLeft = 0
let walkSize: MotionSize = { width: 0, height: 0 }
/** 小跑前取到的当前屏 WorkArea（与 Go 的 petDockTarget 同一判据：窗口左上角落在哪个屏）。 */
let walkArea: MotionRect = { x: 0, y: 0, width: 0, height: 0 }
/** 上一帧的推进时间（0 = 还没跑过第一帧，只用来建立基准）。 */
let walkLastAt = 0

// ---- 拎起体态 dangle 的结束判据（design D15）----

/** 本次按压是否已经真的进入了「拎起」视觉（dangle clip 已显示）。 */
let dangleClipShown = false
/** 拎起态是否生效（= overrideClip === DANGLE_CLIP 的那一段）。 */
let dangleActive = false
/** 是否已经见过一次窗口位移（没见过就不算"停稳"，否则刚按下就会被判结束）。 */
let dangleSeenMove = false
/** 见过位移之后，连续多少次采样位置相同（到 2 判结束）。 */
let dangleSameCount = 0
let dangleLastX = 0
let dangleLastY = 0
/** 200ms 位置轮询句柄。 */
let danglePollTimer: number | undefined
/** 320ms「只点不拖」判定句柄。 */
let dangleClickTimer: number | undefined
/** 8s 硬上限句柄（防轮询拿不到位置）。 */
let dangleHardTimer: number | undefined
/** 摸头反应的收尾计时器句柄（undefined 表示当前没在摸头）。 */
let pettedTimer: number | undefined
/** 是否正在摸头反应中（只给模板里的爱心飘起反馈用；姿态由渲染层叠加层负责）。 */
const petting = ref(false)
/** 摸头脉冲序号：连点 / 持续摸时用 :key 重挂载爱心动画，让每轮都有新的飘心。 */
const pettingPulse = ref(0)
/** 按住起步的判定计时器：按住超过 PET_PET_HOLD_MS 且没拖动，进入持续摸头。 */
let petHoldTimer: number | undefined
/** 持续摸头期间的重复飘心计时器。 */
let petHeartTimer: number | undefined
/** 是否正按住持续摸头（松手走余韵收尾）。 */
let petHoldActive = false

/** mouseleave 漏送时眼神兜底回正的定时器句柄。 */
let gazeIdleTimer: number | undefined

/** 3D 模型加载序号：每次加载自增，在途的旧加载回来发现自己过期就自行释放。 */
let modelLoadSeq = 0
/**
 * 3D 形态下是否缺 clip（→ 出状态徽记）。
 *
 * 缺 clip 会被静默回落成 sit，肉眼看只是"姿态不对"；徽记把它变成看得见的事实。
 */
const modelClipMissing = ref(false)
/** 已解码的图集。null 表示尚未就绪或加载失败（此时用内置形象）。 */
let sprite: HTMLImageElement | null = null
/** requestAnimationFrame 句柄；0 表示循环未运行。 */
let rafID = 0
/** 上一次推进帧的时间戳（毫秒），用于按固定帧率节流。 */
let lastPaintAt = 0
/** 当前帧序号（对 PET_COLS 取模得到列号）。 */
let frameIndex = 0
/** 窗口是否获得焦点：失焦时降到 PET_IDLE_FPS，避免常驻小窗满帧烧电。 */
let focused = true
/** 动画保持计时器（挥手/庆祝这类"临时动作"的回落）。 */
let holdTimer: number | undefined
/** 设置轮询计时器（主窗换素材后宠物窗口要跟着换）。 */
let pollTimer: number | undefined

/**
 * 贴边方向；空串表示已展开。
 *
 * 由后端的 pet:dock 事件驱动：窗口是后端移动的，"宠物该不该平移到露出的窄边里"
 * 只有前端能决定，所以必须靠这个状态配合，否则收起后视觉上是宠物凭空消失。
 */
const dockSide = ref<PetDockSide>('')
/** 鼠标是否停在宠物窗口内（普通变量：不参与渲染）。 */
let hovering = false
/** 全局光标是否进入宠物邻近半径（来自后端 pet:cursor）。 */
let cursorNear = false
/** 收起计时器；hover 期间取消。 */
let collapseTimer: number | undefined
/** 展开后的宽限期截止时间戳；期间忽略 mouseleave。 */
let expandGuardUntil = 0

// ---- 按下 / 拖拽手势的运行时状态（普通变量：不参与渲染）----

/**
 * 左键当前是否按在宠物本体上。
 *
 * 用它把「mousedown 在宠物上」与「mouseup 在窗口别处」配成一次手势——
 * 鼠标可能在拖动中离开窗口，那时 mouseup 落在哪个元素上是不确定的。
 */
let petPressed = false
/** 按下时的光标【屏幕】坐标：判「点击」还是「拖动」的基准。 */
let pressOriginX = 0
let pressOriginY = 0
/** 按下的时刻（毫秒）：用来判定这次按压是不是已经过期（见 PET_PRESS_STALE_MS）。 */
let pressAt = 0
/**
 * 本轮手势是否已经越过点击阈值（= 这是一次拖动）。
 *
 * 【为什么不用 jsDragMoving 代替】那个只在兜底分支里赋值，默认模式下恒为 false。
 * 而原生拖拽会吞掉 mouseup，pressAt 过期的兜底只能挡住"很久以前的那次"，挡不住
 * "刚刚按下去、走了一段、mouseup 侥幸送达"这一种；在 mousemove 里预先记下位移才是
 * 唯一可靠的判据（原生拖拽启动前一定会先来几条 mousemove）。
 */
let petDragged = false

/** 方案 B：本轮手势是否已经越过启动阈值（进入真正搬窗口的阶段）。 */
let jsDragMoving = false
/** 方案 B：窗口基准位置是否已就绪（Position() 是异步的，没就绪就动会把窗口甩到 0,0）。 */
let jsDragBaseReady = false
/** 方案 B：mousedown 时的窗口位置（全局坐标）。 */
let jsDragBaseX = 0
let jsDragBaseY = 0
/** 方案 B：本次要移到的目标位置（由 mousemove 持续覆盖）。 */
let jsDragWantX = 0
let jsDragWantY = 0
/** 方案 B：待执行的 rAF 句柄（0 表示没有排队）。 */
let jsDragRaf = 0

/** 宠物画布的 CSS 尺寸：图集单帧乘以缩放倍数。 */
const artStyle = computed(() => ({
  width: `${Math.round(FRAME_W * scale.value)}px`,
  height: `${Math.round(FRAME_H * scale.value)}px`,
}))

/**
 * 宠物本体的实际内联样式：尺寸 + 拖拽属性。
 *
 * 【为什么拖拽属性要内联，而不是只写在 CSS 里】
 * 兜底模式（PET_JS_DRAG_FALLBACK）必须把原生拖拽关掉：原生拖拽一旦启动就进系统
 * 模态循环，会把兜底要用的 mousemove 掐断——两条通道同时开着，兜底等于没跑，
 * 个别平台还会逐帧互相覆盖成抖动。
 * 内联样式的优先级高于 CSS 规则，所以关掉只发生在兜底模式，默认模式仍由
 * .pet__art 的那条 CSS 声明兜底（CSS 里那条保留，作为默认值与文档）。
 */
const artStyleWithDrag = computed(() => ({
  ...artStyle.value,
  '--wails-draggable': PET_JS_DRAG_FALLBACK ? 'no-drag' : 'drag',
}))

/**
 * 单图形态的动效参数（内联 CSS 变量）。
 *
 * 幅度由素材包的 motion 决定（后端已夹取）；角度 = 基准角度 × sway 倍数，
 * 这样换图时节奏能微调，而"最大能歪多少"仍在一个受控范围里。
 */
const petImageStyle = computed(() => ({
  '--pet-bob': `${imageBob.value}`,
  '--pet-sway': `${(PET_IMAGE_SWAY_DEG * imageSway.value).toFixed(2)}deg`,
  '--pet-image-breath': `${PET_IMAGE_BREATH_MS}ms`,
}))

/** 当前实际显示的那张图：眨眼时切到闭眼图（没有闭眼图则始终主图）。 */
const petImageSrc = computed(() => (blinkOn.value && blinkSrc.value ? blinkSrc.value : imageSrc.value))

/**
 * 状态徽记。
 *
 * 【为什么需要它】有些形态表达不出"我在等你"：单图只有整体变换，3D 缺 clip 时
 * 也只能回落成 sit——姿态上看不出差别，全靠它补。徽记用【形状 + 字形】双重编码
 * （不只靠颜色），保证色弱用户也读得出来。
 *
 * 触发条件有两处：单图形态恒触发（它压根没有姿态可切）；3D 形态只在**缺 clip**
 * 时触发（clip 齐的时候姿态自己会说话，再挂个徽记就是多余）。
 */
const stateBadge = computed(() => {
  const needsBadge =
    mode.value === PetKind.Image || (mode.value === PetKind.Model && modelClipMissing.value)
  if (!needsBadge) {
    return { kind: '', glyph: '' }
  }
  switch (anim.value) {
    case PetAnim.Waiting:
      return { kind: 'alert', glyph: '!' }
    case PetAnim.Jumping:
      return { kind: 'cheer', glyph: '✓' }
    case PetAnim.Review:
      return { kind: 'busy', glyph: '…' }
    case PetAnim.Failed:
      return { kind: 'failed', glyph: '×' }
    default:
      return { kind: '', glyph: '' }
  }
})

/** 是否显示气泡：有待处理提醒时才说话。 */
const bubbleVisible = computed(() => pendingCount.value > 0)
/**
 * 当前气泡对应的待处理提醒 ID（0 表示没有）。
 *
 * 气泡里的「完成 / 推迟」按钮直接作用于它——这就是"不用打开主窗口也能处理"的实现。
 * 取列表里的第一条：用户看得见的那一条，就该是按钮作用的那一条。
 */
const currentFireID = ref(0)

/** 气泡标题的兜底文案：提醒本身没标题时不至于出现一个空气泡。 */
const bubbleHeading = computed(() => bubbleTitle.value || '该起来动一下了')

/** 是否显示暂停气泡：宠物真的暂停时才显示「我先不打扰」（全屏不弹，见 petPaused）。 */
const pauseBubbleVisible = computed(() => petPaused.value)

/**
 * 是否显示演示建议：后端已过滤触发时长/设置/会话；这里只加 UI 优先级——
 * 有待处理提醒时让位，避免建议盖住真正的提醒。
 */
const presentationSuggestionVisible = computed(
  () => suggestionVisible.value && pendingCount.value === 0,
)

/**
 * 顺延气泡：用户正在输入时显示「等你停下」。
 * 有待处理提醒时让位——待处理是用户真正需要处理的东西。
 */
const deferringBubbleVisible = computed(
  () => deferring.value && pendingCount.value === 0,
)

/** 是否显示休息模式预警气泡（Warning 状态优先于普通待处理气泡）。 */
const restWarningVisible = computed(() => restSnap.value?.state === RestModeState.StateWarning)
const restWarningText = computed(() => restSnap.value?.cue_text ?? '')

/** 是否处于休息模式陪做状态（Countdown）。 */
const restAccompanying = computed(() => restSnap.value?.state === RestModeState.StateCountdown)
const restAccompanyingText = computed(() => {
  const s = restSnap.value
  if (!s) return ''
  const m = Math.floor(s.remaining_sec / 60)
  const sec = s.remaining_sec % 60
  const pad = (n: number) => String(n).padStart(2, '0')
  return `陪你休息 ${pad(m)}:${pad(sec)}`
})

/**
 * 久坐气泡是否可见：排在所有既有气泡之后，且贴边收起/静音当天不显示。
 *
 * 它是「正式提醒永远优先」的最后一道保险：即使后端已经生成了待展示气泡，
 * 只要有更高优先级内容，前端就不渲染、也不 Ack（避免没看见却消耗预算）。
 */
const sitBubbleVisible = computed(
  () =>
    sitBubble.value !== null &&
    !restAccompanying.value &&
    !restWarningVisible.value &&
    !deferringBubbleVisible.value &&
    !presentationSuggestionVisible.value &&
    !pauseBubbleVisible.value &&
    !bubbleVisible.value &&
    dockSide.value === '' &&
    // 「今天先这样」只压软提醒/记忆；动作确认与欢迎回来仍可见。
    (!sitSnapshot.value?.muted_today ||
      sitBubble.value?.kind === SitBubbleKindEnum.BubbleGreeting),
)

/**
 * 更新提示是否可见：气泡链的最后一支，永不压过任何提醒与休息流程。
 *
 * 模板顺序本身就是优先级（所有 v-else-if 都在它前面）。这里只排除三件事：
 * 已忽略该版本、今天先这样、贴边收起——收起态窗口只有一条窄边，冒气泡会被裁掉。
 */
const updateBubbleVisible = computed(
  () =>
    !!updateState.value?.available &&
    !updateState.value.skipped &&
    !sitSnapshot.value?.muted_today &&
    dockSide.value === '',
)

/** 情绪只在待机时露出来；等待/庆祝/休息陪做优先。 */
const sitMoodVisible = computed(
  () =>
    anim.value === PetAnim.Idle &&
    sitSnapshot.value?.state === SitStateEnum.StateTracking &&
    !sitSnapshot.value?.muted_today &&
    !restAccompanying.value &&
    !restWarningVisible.value,
)

const sitMoodClassValue = computed(() =>
  sitMoodVisible.value ? sitMoodClass(sitSnapshot.value?.mood) : '',
)

/** 暂停气泡的文案：根据暂停原因显示不同的提示。 */
const pauseBubbleText = computed(() => {
  if (!paused.value) return ''
  const reasonMap: Record<string, string> = {
    idle: '你好像离开了，我先不打扰',
    lock: '屏幕已锁定，我先不打扰',
    meeting: '检测到会议应用，我先不打扰',
    focus: '系统专注模式已开启，我先不打扰',
    calendar: '日历显示你正忙，我先不打扰',
    presentation: '演示模式中，我先隐身',
  }
  return reasonMap[pauseReason.value] || '我先不打扰'
})

// ---- 图集绘制 ----

/**
 * 把当前动画的当前帧画到 canvas 上。
 *
 * 每次都从图集【裁剪一帧】再缩放绘制：canvas 内部按 devicePixelRatio 放大，
 * 故在 Retina 上不会糊（CSS 尺寸由 scale 决定，与内部分辨率解耦）。
 */
function paintCurrentFrame(): void {
  const canvas = canvasRef.value
  if (!canvas || !sprite) return
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  const row = PET_ANIM_ROW[anim.value]
  const col = frameIndex % PET_COLS
  ctx.clearRect(0, 0, canvas.width, canvas.height)
  ctx.drawImage(
    sprite,
    col * FRAME_W,
    row * FRAME_H,
    FRAME_W,
    FRAME_H,
    0,
    0,
    canvas.width,
    canvas.height,
  )
}

/**
 * 动画循环。
 *
 * 用 requestAnimationFrame + 时间戳累加控制帧率，而不是每帧都重画或叠 setInterval：
 *   - rAF 在窗口不可见时会被浏览器自动暂停，无需自己判断"要不要停"；
 *   - 时间戳节流保证 12fps 是"最多 12 次/秒"，掉帧时不会补画一串中间帧（那会看起来在抽搐）。
 */
function loop(now: number): void {
  rafID = window.requestAnimationFrame(loop)
  const fps = focused && !document.hidden ? PET_FPS : PET_IDLE_FPS
  if (now - lastPaintAt < 1000 / fps) return
  lastPaintAt = now
  frameIndex += 1
  paintCurrentFrame()
}

/** 启动动画循环（重复调用安全）。 */
function startLoop(): void {
  if (rafID !== 0) return
  lastPaintAt = 0
  rafID = window.requestAnimationFrame(loop)
}

/** 停止动画循环（重复调用安全）。 */
function stopLoop(): void {
  if (rafID === 0) return
  window.cancelAnimationFrame(rafID)
  rafID = 0
}

/**
 * 按 devicePixelRatio 设置 canvas 的内部分辨率，并画第一帧。
 *
 * 【必须等 nextTick】canvas 元素是 v-if 渲染的（切到 sprite 模式才出现），
 * setup 里拿 ref 时它是 null。
 */
async function prepareCanvas(): Promise<void> {
  await nextTick()
  const canvas = canvasRef.value
  if (!canvas) return
  const dpr = window.devicePixelRatio || 1
  canvas.width = Math.round(FRAME_W * dpr)
  canvas.height = Math.round(FRAME_H * dpr)
  const ctx = canvas.getContext('2d')
  if (ctx) {
    // 像素风素材放大时必须关掉平滑，否则边缘发糊。
    ctx.imageSmoothingEnabled = false
  }
  paintCurrentFrame()
}

/**
 * 加载指定素材包的精灵图。
 *
 * 兜底：素材拿不到 / 解码失败 → 退回内置 SVG 形象并记一条 warn，
 * 绝不能白屏（宠物窗口白屏时用户只会以为"功能坏了"，且没有 DevTools 可查）。
 */
async function loadSprite(id: string): Promise<void> {
  // 'builtin' 是内置程序化形象「小满」的保留 ID（Go 侧 config.SproutPetPackID）。
  // 只有 GetPetPack 整个读不到时才会走到这里还带着它——那时按"没有图集"处置最安全。
  if (id === '' || id === 'builtin') {
    sprite = null
    mode.value = 'builtin'
    stopLoop()
    return
  }

  try {
    const dataURI = await invoke(() => GetPetSprite(id), 'GetPetSprite')
    if (!dataURI) {
      throw new Error('精灵图为空')
    }
    const image = new Image()
    image.onload = () => {
      sprite = image
      mode.value = 'sprite'
      void prepareCanvas().then(startLoop)
    }
    image.onerror = () => {
      sprite = null
      mode.value = 'builtin'
      stopLoop()
      logWarn('宠物精灵图解码失败，已退回内置形象', { pack: id })
    }
    image.src = dataURI
  } catch (e) {
    sprite = null
    mode.value = 'builtin'
    stopLoop()
    logWarn('宠物素材加载失败，已退回内置形象', { pack: id, err: String(e) })
  }
}

// ---- 单图形态 ----

/** 解码一张 data URI 图片；解码失败时抛错（用于在换形象之前就发现坏图）。 */
function decodeImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('图片解码失败'))
    image.src = src
  })
}

/** 停止眨眼排期，并把眼睛恢复成睁眼。 */
function stopBlink(): void {
  if (blinkTimer !== 0) {
    window.clearTimeout(blinkTimer)
    blinkTimer = 0
  }
  blinkOn.value = false
}

/**
 * 排下一次眨眼。
 *
 * 【为什么用随机间隔】固定频率的眨眼在 10 秒内就会被看出是循环，反而更假。
 * 间隔有下界（PET_IMAGE_BLINK_MIN_MS）：素材包给了闭眼图之后，随机到很小的值
 * 会让宠物看起来在抽搐。
 */
function scheduleBlink(): void {
  if (!blinkSrc.value) return
  const span = PET_IMAGE_BLINK_MAX_MS - PET_IMAGE_BLINK_MIN_MS
  blinkTimer = window.setTimeout(() => {
    blinkOn.value = true
    blinkTimer = window.setTimeout(() => {
      blinkOn.value = false
      scheduleBlink()
    }, PET_IMAGE_BLINK_HOLD_MS)
  }, PET_IMAGE_BLINK_MIN_MS + Math.random() * span)
}

/** 启动眨眼（重复调用安全；没有闭眼图时什么也不做）。 */
function startBlink(): void {
  stopBlink()
  scheduleBlink()
}

/**
 * 加载单图形态：主图 + 可选闭眼图，并记下动效参数。
 *
 * 任何一步失败都退回内置形象——宠物窗口白屏时用户没有 DevTools 可查，
 * 只能看到"功能坏了"。
 */
async function loadImagePack(id: string, pack: PetPackInfo): Promise<void> {
  try {
    const idleURI = await invoke(() => GetPetImage(id, PetSlot.Idle), 'GetPetImage')
    if (!idleURI) {
      throw new Error('主图为空')
    }
    await decodeImage(idleURI)

    // 闭眼图是可选增强：取不到只少一个眨眼，不该让整个形象退回内置。
    let blinkURI = ''
    if ((pack.slots ?? []).includes(PetSlot.Blink)) {
      try {
        blinkURI = await invoke(() => GetPetImage(id, PetSlot.Blink), 'GetPetImage')
      } catch (e) {
        logWarn('闭眼图加载失败，该形象不眨眼', { pack: id, err: String(e) })
      }
    }

    imageSrc.value = idleURI
    blinkSrc.value = blinkURI
    imageBob.value = pack.motion?.bob ?? PET_IMAGE_DEFAULT_MOTION.bob
    imageSway.value = pack.motion?.sway ?? PET_IMAGE_DEFAULT_MOTION.sway
    sprite = null
    mode.value = PetKind.Image
    // 单图形态没有逐帧动画：停下 canvas 循环，省掉每秒 12 次空转。
    stopLoop()
    startBlink()
  } catch (e) {
    sprite = null
    mode.value = PetKind.Builtin
    stopLoop()
    stopBlink()
    logWarn('单图形象加载失败，已退回内置形象', { pack: id, err: String(e) })
  }
}

// ---- 3D 模型形态（kind = model）----

/**
 * 动画状态 → clip 的解析（设计 D7 的规则，**只此一处**实现）。
 *
 * 缺 clip 时回落 PET_MODEL_IDLE_CLIP 并记 missing（用来出徽记）；
 * 连回落目标都没有说明资产不可用（GLB 里一个动画都没有），返回 null 交给调用方退小满。
 */
function resolveClip(
  state: PetAnimValue,
  available: Set<string>,
): { clip: string; missing: boolean } | null {
  const want = PET_ANIM_CLIP[state] ?? PET_MODEL_IDLE_CLIP
  if (available.has(want)) {
    return { clip: want, missing: false }
  }
  if (available.has(PET_MODEL_IDLE_CLIP)) {
    return { clip: PET_MODEL_IDLE_CLIP, missing: true }
  }
  return null
}

/**
 * 换个 clip（`handle.setClip` 的唯一薄封装）。
 *
 * 为什么要包一层：`currentClip` 是"当前播的是什么"的本地账本，切了不记账的话，
 * 后面所有"和当前不同才切"的判重都会失灵（渲染层自己也会判重，但它不知道我们改过账）。
 */
function switchToClip(clip: string): void {
  if (!modelHandle) return
  // 姿态朝向（design D20）：侧身只属于「要看清整条身体」的 clip——
  //   · `stretch`（伸懒腰，由 Jumping / 庆祝触发）：侧身朝右（+90°），弓背前伸的腿和身体轮廓才看得见；
  //   · `walk`：朝跑动方向，由 startWalk / stepWalk 写（这里不碰，免得切 clip 的瞬间被重置成正面）；
  //   · 其余一律转回正面朝用户。
  if (clip === 'stretch') modelHandle.setFacing(1)
  else if (clip !== WALK_CLIP) modelHandle.setFacing(0)
  if (currentClip === clip) return
  // 只有跑动的 walk 带播放倍率（步频跟上 90px/s，见 PET_RUN_CLIP_TIME_SCALE），其余 1×。
  modelHandle.setClip(clip, clip === WALK_CLIP ? PET_RUN_CLIP_TIME_SCALE : 1)
  currentClip = clip
}

/** 停掉待机调度计时器（重复调用安全）。 */
function stopIdleSchedule(): void {
  if (idleTimer !== undefined) {
    window.clearTimeout(idleTimer)
    idleTimer = undefined
  }
}

/**
 * 回到 `sit` 基准段并重新起表——待机调度的"锚"。
 *
 * 【为什么每轮都先回 sit】`sit` 不进 PET_MODEL_IDLE_SCHEDULE 的候选池：护栏断言
 * "轮换池不含被可达状态占用的 clip"，而可达状态 `idle` 的映射目标正是 `sit`。
 * 让 sit 当基准与回位位，天然满足"相邻两个待机 clip 不同"（中间永远夹着一个 sit）。
 */
function backToIdleBase(): void {
  if (mode.value !== PetKind.Model || !modelHandle) return
  const base = resolveClip(PetAnim.Idle, modelClips)
  if (!base) return
  stopWalk()
  stopIdleSchedule()
  switchToClip(base.clip)
  idleTimer = window.setTimeout(() => {
    idleTimer = undefined
    pickNextIdleClip()
  }, holdMsInRange(PET_MODEL_BASE_HOLD_MS))
}

/**
 * 基准段结束：按调度表挑下一个待机 clip，并停它自己的时长。
 *
 * 【暂停时固定 sleep、停上限时长】`petPaused`（design D18）是既有暂停信号的子集：4 秒轮询的
 * GetPauseState 含 lock / meeting / fullscreen / focus / calendar / idle，但全屏不算——
 * 工作时全屏要照常自己玩，只有人不在 / 不该打扰的那几种才装睡。这里只消费、不新增。
 *
 * 【没有候选就回 sit 重新计时】不硬挑一个——挑到不存在的 clip 会是一次"什么也没发生"的
 * 轮换（看起来像卡住）；也不 while 重试（只剩一个候选时会变成死循环风险）。
 */
function pickNextIdleClip(): void {
  if (mode.value !== PetKind.Model || !modelHandle) return
  if (anim.value !== PetAnim.Idle || overrideClip !== null) return

  if (petPaused.value) {
    const sleep = PET_MODEL_IDLE_SCHEDULE.find((entry) => entry.clip === 'sleep')
    if (sleep && modelClips.has('sleep')) {
      playIdleSegment('sleep', sleep.maxMs)
      return
    }
  }

  // 池子先过 available：护栏保证清单与 GLB 一致，但运行期仍要能活（缺 clip 的资产）
  const pool = PET_MODEL_IDLE_CLIPS.filter((clip) => modelClips.has(clip))
  const next = pickIdleClip({
    pool,
    schedule: PET_MODEL_IDLE_SCHEDULE,
    current: currentClip,
    canWalk: canWalkNow(),
  })
  if (next === currentClip || !modelClips.has(next)) {
    backToIdleBase()
    return
  }
  // 停留时长只来自 pet.ts 的常量：表里有条目就用它的区间，没有就用 PET_MODEL_IDLE_SWAP_MS 兜底
  playIdleSegment(next, idleHoldMs(next, PET_MODEL_IDLE_SCHEDULE, Math.random, PET_MODEL_IDLE_SWAP_MS))
}

/**
 * 播一段待机 clip 并排"回 sit"。
 *
 * `walk` 特殊：它的时长由距离 / 速度决定（design D14），所以除了按区间的兜底计时器，
 * 还要真的开始走动——走满 / 到边 / 前提失效时由 stopWalk 后的 backToIdleBase 收尾。
 * 兜底计时器保留：万一 SetPosition 一直失败（拿不到位置或屏幕信息），到点也能回到 sit，
 * 不会永远停在一段"原地踏步"上。
 */
function playIdleSegment(clip: string, holdMs: number): void {
  if (mode.value !== PetKind.Model || !modelHandle) return
  stopIdleSchedule()
  switchToClip(clip)
  // 小跑的兜底计时器必须用「上限」而不是随机停留：它的真实时长是 段数 × 段长 ÷ 速度，
  // 正常路径由 stepWalk 跑完段数后自己 stopWalk + backToIdleBase 收尾；这里只在
  // SetPosition 一直失败 / 拿不到窗口位置时兜底。若沿用随机区间，四次段长抽满时会
  // 被随机到 3s 的计时器半路掐断（跑两步就被拽回 sit）。
  const hold = clip === WALK_CLIP ? walkCeilingMs() : holdMs
  idleTimer = window.setTimeout(() => {
    idleTimer = undefined
    backToIdleBase()
  }, hold)
  if (clip === WALK_CLIP) startWalk()
}

/** 小跑兜底时长的上限：调度表里 walk 条目的 maxMs（= 4 段 × 180px ÷ 90px·s⁻¹ + 余量）。 */
function walkCeilingMs(): number {
  const entry = PET_MODEL_IDLE_SCHEDULE.find((e) => e.clip === WALK_CLIP)
  return entry ? entry.maxMs : PET_MODEL_IDLE_SWAP_MS
}

/**
 * 把当前状态同步到 3D 模型：优先级 **覆盖层 > resolveClip(anim) > 待机调度**。
 *
 * 【为什么挂在 setAnim 里，而不是 5 个调用点各加一次】setAnim 是 anim 的唯一写入口。
 * 每个调用点都补一遍，早晚漏一处，而症状是"点了没反应"这种最难查的漂移。
 *
 * 【非 idle 立即切、回 idle 先回 sit 再计时】非 idle 一律停表（不停表的话计时器到点会在
 * `waiting` 正播 `tilt` 时把它换掉）；回到 idle 由 backToIdleBase 先切回 sit 再起一轮。
 */
function syncModelClip(): void {
  if (mode.value !== PetKind.Model || !modelHandle) {
    stopIdleSchedule()
    stopWalk()
    return
  }

  const resolved = resolveClip(anim.value, modelClips)
  if (!resolved) {
    // 一个 clip 都没有：资产不可用（场景解析出来了但没有任何动画）→ 与加载失败同样处置
    stopIdleSchedule()
    stopWalk()
    disposeModel()
    mode.value = PetKind.Builtin
    logWarn('宠物 3D 模型缺少可用动画，已退回内置形象', { pack: packID.value })
    return
  }

  modelClipMissing.value = resolved.missing

  // 1) 覆盖层（拎起 dangle）：它压过状态映射与调度——不换别的 clip、不起待机表、不走动
  if (overrideClip !== null) {
    stopWalk()
    stopIdleSchedule()
    switchToClip(overrideClip)
    return
  }

  // 2) 状态驱动：非 idle 立即切对应的 clip 并停表
  stopWalk()
  stopIdleSchedule()
  if (anim.value !== PetAnim.Idle) {
    switchToClip(resolved.clip)
    return
  }

  // 3) idle：`resolveClip(idle)` 就是 sit —— 先回 sit 基准段，再重新起一轮计时
  backToIdleBase()
}

// ---- 自主小跑（空闲时在当前位置附近左右折返，design D14）----

/**
 * 小跑的前置条件（五条，全满足才跑；任一失效就立刻停步切回 sit）。
 *
 * ① `anim === idle` ② 没有按压 / 拖拽 ③ 没贴边收起 ④ 气泡没扩窗 ⑤ 没暂停 且窗口可见。
 *
 * 【为什么不再要求宠物窗口聚焦（focused）】用户口径是「我在工作的时候猫咪会直接在桌面
 * 自己玩」——工作时焦点在别的应用里，宠物窗口**天生拿不到焦点**；旧版把 focused 写进前置，
 * 等于"你一认真干活它就不动了"。去掉这一条后，失焦（30fps 渲染）时它照样自己跑、
 * 自己换姿势；隐藏 / 暂停 / 贴边 / 气泡 / 拖拽这些安全闸门一条不放松。
 *
 * 【"气泡没扩窗"为什么看 bubbleRef】窗口被气泡撑高时（Go 侧 petBubbleActive）它的几何
 * 正在变，小跑去写位置会与扩窗抢同一块矩形（气泡锚点会漂）。
 */
function canWalkNow(): boolean {
  return (
    anim.value === PetAnim.Idle &&
    !petPressed &&
    dockSide.value === '' &&
    bubbleRef.value === null &&
    !petPaused.value &&
    document.visibilityState === 'visible'
  )
}

/** 找窗口左上角所在屏的 WorkArea（判据与 Go 的 petDockTarget 一致：左上角落在哪个 WorkArea）。 */
function workAreaAt(screens: readonly WailsScreen[], x: number, y: number): MotionRect | null {
  for (const screen of screens) {
    const area = screen?.WorkArea
    if (!area) continue
    if (x < area.X || x >= area.X + area.Width || y < area.Y || y >= area.Y + area.Height) continue
    return { x: area.X, y: area.Y, width: area.Width, height: area.Height }
  }
  return null
}

/**
 * 开始一次小跑：在当前位置附近左右折返，取窗口位置 / 尺寸 / 当前屏 WorkArea，然后按帧推进。
 *
 * 第一段方向随机，之后每跑完一段就掉头（`PET_RUN_LEGS` 段，偶数 → 结束回到出发点附近）；
 * 段长每次在 `PET_RUN_LEG_MIN_PX`–`MAX` 里重新随机，速度 `PET_RUN_SPEED_PX_S`。
 *
 * 【为什么小跑由前端驱动】脚步与位移若分属两套时间线必然"滑步"；前端已有 rAF 与
 * `Window.SetPosition` 的节流先例；Go 侧加一个绑定方法就要动 app.go 与护栏
 * （铁律：绑定方法只写在 app.go）。
 *
 * 【拿不到位置 / 屏幕信息就放弃】`walking` 先置位（重入保护），失败时退回 sit 并重新计时，
 * 绝不赌一个猜出来的区域——猜错的方向是"走出屏幕"或"贴边被收起"。
 */
function startWalk(): void {
  if (walking) return
  if (!canWalkNow() || !modelHandle) {
    backToIdleBase()
    return
  }
  walking = true
  walkLegsLeft = PET_RUN_LEGS
  const firstDir: 1 | -1 = Math.random() < 0.5 ? -1 : 1
  void (async () => {
    try {
      const [pos, size] = await Promise.all([Window.Position(), Window.Size()])
      const screens = await Screens.GetAll()
      if (!walking) return // 期间已经停步（拖拽 / 切形态 / 卸载）
      const area = workAreaAt(screens ?? [], pos.x, pos.y)
      if (!area) {
        // 左上角不在任何 WorkArea 里（多屏切换的瞬态）：本次不走
        stopWalk()
        backToIdleBase()
        return
      }
      const winSize: MotionSize = { width: size.width, height: size.height }
      const band = clampWindowToWorkArea({ x: pos.x, y: pos.y }, winSize, area, PET_WALK_EDGE_MARGIN_PX)
      // 垂直方向不在可用带里（多屏切换瞬态 / 竖直异常）：本次不走，绝不猜。
      if (band.y !== pos.y) {
        stopWalk()
        backToIdleBase()
        return
      }
      // 【起点停在左右边距带里（之前贴过边、或被拖到屏幕边附近）怎么办】
      // 旧版直接放弃（band.x !== pos.x → 回 sit），结果猫一旦停在边上就「永远不再跑」，
      // 用户体感就是"根本不会左右跑"（真机日志 0 次「宠物自主小跑开始」的根因之一）。
      // 现在：不放弃、也不瞬移——把那一侧的边界**撑到恰好容纳当前窗口**，
      // 第一段强制朝屏幕内侧跑（朝外第一步就撞边，会原地掉头）。
      let walkAreaLocal: MotionRect = area
      let forcedDir: 1 | -1 | null = null
      if (band.x !== pos.x) {
        const left = area.x + PET_WALK_EDGE_MARGIN_PX
        const right = Math.max(left, area.x + area.width - PET_WALK_EDGE_MARGIN_PX - winSize.width)
        if (pos.x < left) {
          const delta = left - pos.x
          walkAreaLocal = { x: area.x - delta, y: area.y, width: area.width + delta, height: area.height }
          forcedDir = 1
        } else if (pos.x > right) {
          const delta = pos.x - right
          walkAreaLocal = { x: area.x, y: area.y, width: area.width + delta, height: area.height }
          forcedDir = -1
        }
      }
      walkPosX = pos.x
      walkPosY = pos.y
      walkDir = forcedDir ?? firstDir
      // 侧身朝着跑的方向（D20）：walk clip 的腿是前后摆的，转 ±90° 才在屏幕上左右迈步
      modelHandle?.setFacing(walkDir)
      walkRemainingPx = nextRunLegPx()
      walkSize = winSize
      walkArea = walkAreaLocal
      walkLastAt = 0
      // clip 已由 playIdleSegment 切到 walk（带倍率）；这里只记一行日志，真机验收靠它
      logInfo('宠物自主小跑开始', { dir: forcedDir ?? firstDir, legs: PET_RUN_LEGS, x: Math.round(pos.x) })
      scheduleWalkFrame()
    } catch (e) {
      logWarn('小跑取窗口位置/屏幕区域失败，本次不跑', { err: String(e) })
      if (walking) {
        stopWalk()
        backToIdleBase()
      }
    }
  })()
}

/** 取下一段（不折返的一口气）的跑动距离：每段独立随机，都在 `PET_RUN_LEG_MIN_PX`–`MAX` 之间。 */
function nextRunLegPx(): number {
  return PET_RUN_LEG_MIN_PX + Math.random() * (PET_RUN_LEG_MAX_PX - PET_RUN_LEG_MIN_PX)
}

/**
 * 排下一帧走动（一次性 rAF，跑完即停）。
 *
 * 【为什么不是复用 loop()】Pet.vue 里那个常驻 rAF 只服务图集（sprite）形态；
 * model 形态的渲染循环在渲染层 lib/pet-model.ts 里，Pet.vue 不该挂进去。
 * 所以这里沿用本文件既有的"一次性 rAF 节流"范式（见 scheduleJsDrag）：
 * 只在走动期间存在，结束即 cancel，不常驻、不新增 setInterval。
 */
function scheduleWalkFrame(): void {
  if (walkRaf !== 0 || !walking) return
  walkRaf = window.requestAnimationFrame(stepWalk)
}

/**
 * 推进一帧小跑：算新位置 → 写回窗口 → 跑完一段就掉头接着跑下一段；
 * 段数用完 / 前提失效就停步回 sit。
 */
function stepWalk(now: number): void {
  walkRaf = 0
  if (!walking) return
  if (!canWalkNow()) {
    stopWalk()
    backToIdleBase()
    return
  }
  // dt 夹取与渲染层同一个上限：隐藏 / 休眠回来后 dt 可能是几十秒，不夹会一步跨过整段距离
  const dtMs = walkLastAt === 0 ? 0 : Math.min(now - walkLastAt, PET_MODEL_MAX_DT_MS)
  walkLastAt = now
  const step = advanceWalkStep(
    { x: walkPosX, y: walkPosY },
    walkSize,
    walkDir,
    PET_RUN_SPEED_PX_S,
    dtMs,
    walkRemainingPx,
    walkArea,
    PET_WALK_EDGE_MARGIN_PX,
  )
  walkPosX = step.pos.x
  // 只水平跑：y 写回基准值（advanceWalkStep 也夹了 y，那只是为了让夹取对四边都成立）
  Window.SetPosition(Math.round(step.pos.x), Math.round(walkPosY)).catch((e: unknown) => {
    logWarn('小跑移动宠物窗口失败', { err: String(e) })
  })
  if (!step.done) {
    walkRemainingPx = step.remainingPx
    scheduleWalkFrame()
    return
  }
  // 这一段结束（跑满距离或撞到边距）→ 掉头。撞边时 remainingPx 不为 0，但下一段
  // 本来就该换新距离，所以两种情况合并处理：方向取反 + 重新取段长。
  walkLegsLeft -= 1
  if (walkLegsLeft <= 0) {
    stopWalk()
    backToIdleBase()
    return
  }
  walkDir = walkDir === 1 ? -1 : 1
  modelHandle?.setFacing(walkDir) // 掉头后身体跟着转向新方向（D20）
  walkRemainingPx = nextRunLegPx()
  scheduleWalkFrame()
}

/** 停掉小跑的推进与状态（不换 clip —— 换哪个 clip 由编排方决定）。 */
function stopWalk(): void {
  if (walkRaf !== 0) {
    window.cancelAnimationFrame(walkRaf)
    walkRaf = 0
  }
  walking = false
  walkLegsLeft = 0
  walkRemainingPx = 0
  walkLastAt = 0
  // 停下来就转回正面朝用户（D20）：侧身是走路的姿态，不是待机姿态
  modelHandle?.setFacing(0)
}

// ---- 拎起体态 dangle（design D15）----

/**
 * 左键按下即进入拎起体态（原生 `--wails-draggable` 与 JS 兜底两条通道都会走到 onPetPointerDown）。
 *
 * 【结束判据为什么不能只靠事件】原生拖拽一旦启动就进系统模态循环，mouseup 只是
 * "侥幸送达"（见 PET_CLICK_MAX_TRAVEL_PX 的长注释）。所以四条一起用：
 *   1. pointerup / mouseup 到了 → 立刻结束（见 onWindowPointerUp 的第一行）；
 *   2. 每 200ms 轮询 `Window.Position()`：**见过位移之后**连续两次相同 → 拖动停下来了；
 *   3. 320ms 内既无位移也无 mouseup → 这是一次点击（否则会挂着一只被拎起来的猫）；
 *   4. 8s 硬上限（防轮询拿不到位置）。
 */
function beginDangle(): void {
  if (mode.value !== PetKind.Model || !modelHandle || !modelClips.has(DANGLE_CLIP)) return
  if (dangleActive) return
  dangleActive = true
  dangleClipShown = false
  // 按下时不立刻切 dangle clip：普通单击也是从 mousedown 开始的，立刻切会让猫先闪一下
  // 「被拎起来」的姿势，再在 mouseup 后切回 sit 摸头，观感像卡了一下。
  // 真正开始拖动时才由 activateDangleClip() 切 dangle 并停掉走路 / 待机调度。

  dangleSeenMove = false
  dangleSameCount = 0
  Window.Position()
    .then((pos) => {
      dangleLastX = pos.x
      dangleLastY = pos.y
    })
    .catch(() => {
      // 读不到位置：靠 320ms 点击判定与 8s 上限收尾，不为它单刷一条日志
    })
  danglePollTimer = window.setInterval(pollDanglePosition, PET_DANGLE_POLL_MS)
  dangleClickTimer = window.setTimeout(() => {
    dangleClickTimer = undefined
    if (!dangleSeenMove) endDangle()
  }, PET_DANGLE_CLICK_MS)
  dangleHardTimer = window.setTimeout(() => {
    dangleHardTimer = undefined
    endDangle()
  }, PET_DANGLE_MAX_MS)
}

/**
 * 真正开始拖动时才切到拎起体态 dangle（设计 D15 优化）：
 * 单击不闪 dangle，只有检测到窗口位移或光标拖动位移后才切 clip。
 */
function activateDangleClip(): void {
  if (!dangleActive || dangleClipShown || !modelHandle) return
  dangleClipShown = true
  overrideClip = DANGLE_CLIP
  stopWalk()
  stopIdleSchedule()
  switchToClip(DANGLE_CLIP)
  // 拖拽优先级高于摸头：若此时还按着在摸（或原生拖拽直接吞掉 mousemove 才走到这里），
  // 立刻收手，不让持续摸头的姿态挂在拎起动作上。
  releaseHoldPet(false)
}

/** 每 200ms 采一次窗口位置：见过位移之后"连续两次相同"就是拖动停下来了。 */
function pollDanglePosition(): void {
  if (!dangleActive) return
  Window.Position()
    .then((pos) => {
      if (!dangleActive) return
      if (pos.x !== dangleLastX || pos.y !== dangleLastY) {
        dangleSeenMove = true
        // 窗口真的动了：这时才进入拎起视觉（拖拽开始后的前 200ms 内靠 mousemove 抢先触发）
        activateDangleClip()
        dangleSameCount = 0
        dangleLastX = pos.x
        dangleLastY = pos.y
        return
      }
      // 位置没变：必须先见过位移 —— 否则"刚按下还没动"会被误判成"已经停稳"
      if (!dangleSeenMove) return
      dangleSameCount += 1
      if (dangleSameCount >= 2) endDangle()
    })
    .catch(() => {
      // 拿不到位置就只靠事件、点击判定与 8s 上限，不刷日志
    })
}

/** 清掉拎起态的计时器与覆盖层（不换 clip）。卸载 / 释放模型时走它。 */
function clearDangle(): void {
  if (danglePollTimer !== undefined) {
    window.clearInterval(danglePollTimer)
    danglePollTimer = undefined
  }
  if (dangleClickTimer !== undefined) {
    window.clearTimeout(dangleClickTimer)
    dangleClickTimer = undefined
  }
  if (dangleHardTimer !== undefined) {
    window.clearTimeout(dangleHardTimer)
    dangleHardTimer = undefined
  }
  dangleActive = false
  dangleClipShown = false
  dangleSeenMove = false
  dangleSameCount = 0
  if (overrideClip === DANGLE_CLIP) overrideClip = null
}

/** 拎起态结束：清状态 → 只有真的显示过 dangle 才需要重切回普通 clip（design D15 的"恢复"）。 */
function endDangle(): void {
  const wasShown = dangleClipShown
  clearDangle()
  if (!wasShown) return
  syncModelClip()
}

/**
 * 释放 3D 模型（含待机调度 / 走动 / 拎起态的计时器）。换形象、缺 clip 回落、组件卸载都必须走它。
 *
 * 【为什么一定要 dispose】一个 webview 的 WebGL 上下文数量有限；不还上下文的话
 * 来回切几次形象就会拿不到新上下文——症状是"切着切着就黑了"，而且不报错。
 */
function disposeModel(): void {
  // 递增序号：在途的加载回来后会发现自己已过期，自己 dispose 掉，不留没人管的渲染循环
  modelLoadSeq += 1
  stopIdleSchedule()
  stopWalk()
  clearDangle()
  // 摸头计时器也要收：不收的话模型换掉后定时器还会对着旧句柄调 setPetted（句柄已空转）
  clearPetHoldTimers()
  petHoldActive = false
  if (pettedTimer !== undefined) {
    window.clearTimeout(pettedTimer)
    pettedTimer = undefined
  }
  petting.value = false
  if (modelHandle) {
    modelHandle.dispose()
    modelHandle = null
  }
  modelClips = new Set()
  currentClip = ''
  modelClipMissing.value = false
}

/** 从异常里读出模型失败的原因（渲染层抛的是带 reason 的 PetModelError）。 */
function modelFailReason(e: unknown): 'webgl' | 'fetch' | 'parse' | 'unknown' {
  const reason = (e as { reason?: unknown } | null)?.reason
  if (reason === 'webgl' || reason === 'fetch' || reason === 'parse') return reason
  return 'unknown'
}

/**
 * 加载 3D 模型形态。
 *
 * 任何一步失败都回落内置形象「小满」并记一条 warn：宠物窗口没有 DevTools，
 * 用户那边只该看到"小满还在"，而日志里必须**分得清**是哪一步坏的
 * （404 与解析失败是两件事：前者是打包漏了资产，后者是导出参数错了）。
 */
async function loadModelPack(id: string, pack: PetPackInfo): Promise<void> {
  const modelPath = pack.model_path ?? ''
  if (modelPath === '') {
    mode.value = PetKind.Builtin
    logWarn('宠物 3D 模型路径为空，已退回内置形象', { pack: id })
    return
  }

  const seq = modelLoadSeq
  // 先切模式，<canvas> 才会被 v-if 渲染出来；ref 要等 nextTick 才拿得到
  mode.value = PetKind.Model
  await nextTick()
  const canvas = modelCanvasRef.value
  if (!canvas) {
    mode.value = PetKind.Builtin
    logWarn('宠物 3D 模型画布未就绪，已退回内置形象', { pack: id })
    return
  }

  try {
    // 动态 import 写在函数里：切回小满/图集包的用户完全不下载 three（见文件头与设计 D9）
    const { createPetModel } = await import('../lib/pet-model')
    // 路径由 Go 下发（单一真相），前端只做解析，不拼字符串
    const url = new URL(modelPath, document.baseURI).href
    const handle = await createPetModel({ canvas, url })
    if (seq !== modelLoadSeq) {
      // 期间已经切走别的形象 / 组件卸载了：把刚拿到的上下文还回去
      handle.dispose()
      return
    }
    modelHandle = handle
    modelClips = new Set(handle.clips)
    currentClip = ''
    handle.setFocused(focused)
    logInfo('宠物 3D 模型已就绪', { pack: id, clips: handle.clips })
    // 模型就绪后立刻对齐当前 anim（可能不是 idle：加载期间来了提醒）
    syncModelClip()
  } catch (e) {
    const reason = modelFailReason(e)
    mode.value = PetKind.Builtin
    const message =
      reason === 'webgl'
        ? '宠物 3D 渲染不可用（拿不到 WebGL 上下文），已退回内置形象'
        : reason === 'fetch'
          ? '宠物 3D 模型下载失败，已退回内置形象'
          : reason === 'parse'
            ? '宠物 3D 模型解析失败，已退回内置形象'
            : '宠物 3D 模型加载失败，已退回内置形象'
    // detail 里只放 pack ID / reason / 异常文本：**不放 url**（那是绝对路径）
    logWarn(message, { pack: id, reason, err: String(e) })
  }
}

/**
 * 按素材包的形态加载形象（渲染模式的总入口）。
 *
 * 【形态只由 GetPetPack 返回的 kind 说了算，不能拿 ID 当形态用】内置包有两个
 * （builtin-cat = 3D 猫，builtin = 小满），`id === 'builtin'` 这种短路在第二个内置包
 * 出现之后必然把 3D 猫送进小满的分支。只在形象 ID 变化时问一次，不跟着 4 秒轮询走。
 */
async function loadPetArt(id: string): Promise<void> {
  // 先停掉上一轮的全部运行时（3D 上下文 + 轮换计时器 / 图集循环 / 单图眨眼）
  disposeModel()
  stopLoop()
  stopBlink()
  sprite = null
  imageSrc.value = ''
  blinkSrc.value = ''
  // 加载是异步的：中间态先落回内置形象，否则会露出上一只宠物
  mode.value = PetKind.Builtin

  if (id === '') return

  let pack: PetPackInfo | null = null
  try {
    pack = await invoke(() => GetPetPack(id), 'GetPetPack')
  } catch (e) {
    // 拿不到元信息不等于不能画：交给下面的图集分支按老路径试一次，
    // 最差也只是退回内置形象。
    logWarn('读取宠物包信息失败，按图集形态尝试', { pack: id, err: String(e) })
  }

  switch (pack?.kind) {
    case PetKind.Model:
      await loadModelPack(id, pack)
      return
    case PetKind.Image:
      await loadImagePack(id, pack)
      return
    case PetKind.Builtin:
      // 内置程序化形象（小满）：mode 已经落回 Builtin，没有别的要加载
      return
    default:
      // sprite 形态，或拿不到元信息（按老路径试一次图集）
      await loadSprite(id)
  }
}

// ---- 动画状态机 ----

/**
 * 切换动画。
 *
 * holdMs > 0 表示这是一个"临时动作"（挥手/庆祝）：到时后重新按待处理数量对齐状态，
 * 而不是硬写回 idle——期间可能又来了新提醒。
 */
function setAnim(next: PetAnimValue, holdMs = 0): void {
  // 只有真的换了状态才算一次切换：applyPending 在列表为空时会反复写 idle，
  // 每次都当成切换的话，3D 待机轮换会被 4 秒一轮的轮询按回 sit。
  const changed = anim.value !== next
  if (changed) {
    anim.value = next
    frameIndex = 0
  }
  if (holdTimer !== undefined) {
    window.clearTimeout(holdTimer)
    holdTimer = undefined
  }
  if (holdMs > 0) {
    holdTimer = window.setTimeout(() => {
      holdTimer = undefined
      void refreshPending()
    }, holdMs)
  }
  // 3D 形态的 clip 与待机轮换都跟着 anim 走；这里是**唯一**的同步点（见 syncModelClip）
  if (changed) syncModelClip()
}

/**
 * 把待处理列表映射成「宠物状态 + 气泡文案」。
 *
 * 这是状态机的唯一收口：待处理非空 → waiting + 气泡；空 → idle 且收起气泡。
 */
function applyPending(list: PendingFire[]): void {
  // 待处理数据一变，上一次的失败提示就过期了；真失败会在 catch 里重新设置。
  bubbleError.value = ''
  pendingCount.value = list.length
  const first = list[0]
  if (!first) {
    bubbleScenario.value = ''
    bubbleTitle.value = ''
    bubbleText.value = ''
    currentFireID.value = 0
    setAnim(PetAnim.Idle)
    return
  }
  // 场景名必须在标题之上：用户看到"喝水"却不知道属于哪套计划时，
  // 这条提醒就只是一句没头没尾的唠叨。
  bubbleScenario.value = first.scenario_name
  bubbleTitle.value = first.title
  bubbleText.value = first.content
  currentFireID.value = first.fire_id
  setAnim(PetAnim.Waiting)
}

/** 重新拉取待处理提醒（事件到达、临时动作结束、窗口启动时都会走到这里）。 */
async function refreshPending(): Promise<void> {
  try {
    const list = (await invoke(() => ListPendingFires(), 'ListPendingFires')) ?? []
    applyPending(list)
  } catch (e) {
    // 拉取失败不改状态：宁可维持上一帧的显示，也不要突然收起正在说话的气泡。
    logWarn('读取待处理提醒失败', { err: String(e) })
  }
}

/**
 * 拉取并应用芽生长档位（挂载 / reminder:changed 事件 / 4 秒轮询都会走到这里）。
 *
 * 档位计算在 Go 侧完成，前端只把返回的 stage 映射到 CSS class（见 growthStageClass）；
 * 失败时保持上一次值，不闪回、不报错。
 */
async function syncGrowth(): Promise<void> {
  try {
    const result = await invoke(() => GetPetGrowth(), 'GetPetGrowth')
    growth.value = (result?.stage ?? 0) as GrowthStage
  } catch (e) {
    // 读不到时保持上一次形态：宠物窗口没有 DevTools，静默降级优于报错。
    logWarn('读取芽生长档位失败', { err: String(e) })
  }
}

/**
 * 拉取并应用暂停、演示建议与顺延状态（4 秒轮询）。
 *
 * 两个调用独立失败：一个读不到时保留它上一次的值，不拖累另一个。
 */
async function syncInterruptionState(): Promise<void> {
  try {
    const result = await invoke(() => GetPauseState(), 'GetPauseState')
    paused.value = result?.paused ?? false
    pauseReason.value = result?.reason ?? ''
    suggestionVisible.value = result?.suggestion_visible ?? false
  } catch (e) {
    // 读不到时保持上一次状态：静默降级优于报错。
    logWarn('读取暂停/建议状态失败', { err: String(e) })
  }
  try {
    const deferral = await invoke(() => GetDeferralState(), 'GetDeferralState')
    deferring.value = deferral?.active ?? false
  } catch (e) {
    logWarn('读取顺延状态失败', { err: String(e) })
  }
}

/** 从宠物建议进入演示模式（source=suggested）。 */
async function enterPresentationFromSuggestion(): Promise<void> {
  if (presentationBusy.value) return
  presentationBusy.value = true
  try {
    await invoke(() => SetPresentationMode(true, 'suggested'), 'SetPresentationMode')
    await syncInterruptionState()
  } catch (e) {
    logWarn('进入演示模式失败', { err: String(e) })
  } finally {
    presentationBusy.value = false
  }
}

/** 忽略本次建议；同一会议会话内不再建议。 */
async function dismissPresentationSuggestion(): Promise<void> {
  if (presentationBusy.value) return
  presentationBusy.value = true
  try {
    await invoke(() => DismissPresentationSuggestion(), 'DismissPresentationSuggestion')
    suggestionVisible.value = false
  } catch (e) {
    logWarn('忽略演示建议失败', { err: String(e) })
  } finally {
    presentationBusy.value = false
  }
}

/**
 * 拉取并应用休息模式快照（4 秒轮询）。
 *
 * Warning → 气泡显示预警文案；Countdown → 宠物切「陪做」姿态并显示 mm:ss；
 * 其他状态一律收起休息气泡，走原有 pending/pause 通道。
 */
async function syncRestModeState(): Promise<void> {
  try {
    restSnap.value = (await invoke(() => GetRestModeSnapshot(), 'GetRestModeSnapshot')) ?? null
  } catch (e) {
    logWarn('读取休息模式快照失败', { err: String(e) })
  }
}

/** 拉取久坐快照；失败保持上一轮，避免气泡突然消失。 */
async function syncSitState(): Promise<void> {
  try {
    sitSnapshot.value = await invoke(() => GetSitSnapshot(), 'GetSitSnapshot')
    const bubble = sitSnapshot.value?.bubble
    if (bubble) {
      pinnedSitBubble.value = bubble
    } else if (pinnedSitBubble.value && pinnedSitBubble.value.expires_at * 1000 <= Date.now()) {
      pinnedSitBubble.value = null
    }
  } catch (e) {
    logWarn('读取久坐状态失败', { err: String(e) })
  }
}

/** 本地收起当前久坐气泡，等下一次轮询以服务端为准。 */
function clearSitBubble(): void {
  pinnedSitBubble.value = null
  if (sitSnapshot.value?.bubble) {
    sitSnapshot.value = { ...sitSnapshot.value, bubble: undefined }
  }
  sitMoreOpen.value = false
}

/** 立即确认当前气泡已被展示；幂等，失败只记日志。 */
async function ackSitBubbleNow(id: string): Promise<void> {
  if (!id || id === ackedSitBubbleID) return
  ackedSitBubbleID = id
  try {
    await invoke(() => AckSitBubble(id), 'AckSitBubble')
  } catch (e) {
    logWarn('确认久坐气泡失败', { err: String(e) })
  }
}

/** 久坐气泡动作分发：只按后端给的 action ID 走，不在前端猜业务。 */
async function onSitAction(action: string): Promise<void> {
  const bubble = sitBubble.value
  if (!bubble || sitBusy.value) return
  if (action === SitAction.More) {
    sitMoreOpen.value = !sitMoreOpen.value
    return
  }
  if (action === SitAction.OpenApp) {
    openMainWindow()
    return
  }
  if (action === SitAction.Dismiss) {
    await ackSitBubbleNow(bubble.id)
    clearSitBubble()
    return
  }

  sitBusy.value = true
  try {
    if (action === SitAction.StartBreak) {
      await invoke(() => TakeActiveBreak(bubble.id), 'TakeActiveBreak')
    } else if (action === SitAction.Snooze10) {
      await invoke(() => SnoozeSitNudge(bubble.id), 'SnoozeSitNudge')
    }
    clearSitBubble()
    await syncSitState()
  } catch (e) {
    logWarn('处理久坐气泡失败', { action, err: String(e) })
    await syncSitState()
  } finally {
    sitBusy.value = false
  }
}

/** 「今天先这样」：只看今天，正式提醒不受影响。 */
async function onSitMuteToday(): Promise<void> {
  if (sitBusy.value) return
  sitBusy.value = true
  try {
    await invoke(() => MuteSitToday(), 'MuteSitToday')
    // 后端会紧接着创建静音确认气泡；不要先清本地，避免轮询先 Ack 后把它抹掉。
    await syncSitState()
  } catch (e) {
    logWarn('静音今日久坐失败', { err: String(e) })
  } finally {
    sitBusy.value = false
  }
}

/** 「别这样说」：切到温和语气并持久化。 */
async function onSitGentle(): Promise<void> {
  if (sitBusy.value) return
  sitBusy.value = true
  try {
    await invoke(() => SetSitTone(String(SitToneEnum.ToneGentle)), 'SetSitTone')
    // 后端会创建温和确认气泡；交给 sync 替换，避免清掉刚渲染的确认。
    await syncSitState()
  } catch (e) {
    logWarn('切换宠物语气失败', { err: String(e) })
  } finally {
    sitBusy.value = false
  }
}

// 久坐气泡真正出现时才 Ack；贴边/被更高优先级气泡挡住时不消耗预算。
watch(
  [sitBubbleVisible, () => sitBubble.value?.id ?? ''],
  ([visible, id]) => {
    if (!visible || !id || id === ackedSitBubbleID) return
    void ackSitBubbleNow(id)
  },
  { flush: 'post' },
)

// 换了一条气泡就收起「更多」第二行，避免把上一条的菜单带到下一条。
watch(
  () => sitBubble.value?.id ?? '',
  () => {
    sitMoreOpen.value = false
  },
)

/** reminder:changed 的处理：只有"刚才有、现在没有"才庆祝。 */
async function handleChanged(): Promise<void> {
  const before = pendingCount.value
  await Promise.all([refreshPending(), syncGrowth()])
  if (before > 0 && pendingCount.value === 0) {
    setAnim(PetAnim.Jumping, PET_CELEBRATE_MS)
  }
}

// ---- 事件订阅（既有事件契约，不新增常量）----

useEvent<ReminderFiredPayload>(ReminderEvent.Fired, (payload) => {
  // 载荷已带展示文案：先让气泡立刻说话，再异步对齐总数（少一次往返的等待）。
  // 唯独场景名拿不到（载荷里只有 scenario_id），所以下面填的只能算"半条信息"——
  // 紧接着的 refreshPending 会以 ListPendingFires 的结果为【准】覆盖全部文案
  // （含 bubbleScenario），不要把这里当成最终真相。
  //
  // 【必须先清掉上一条的残留】否则 A 场景的提醒刚处理完、B 场景的提醒到点，
  // 这一瞬会把「A 的场景名」配在「B 的标题」上；而万一 refreshPending 失败
  // （那个函数的约定是"失败不改状态"），张冠李戴就会一直挂着。
  // 宁可这一瞬只有标题，也不要把场景名配错——场景名是"这是哪个计划"的唯一线索。
  bubbleScenario.value = ''
  bubbleError.value = ''
  currentFireID.value = 0
  bubbleTitle.value = payload.title
  bubbleText.value = payload.content
  pendingCount.value = Math.max(1, pendingCount.value)
  setAnim(PetAnim.Waiting)
  void refreshPending()
  // 顺延中的提醒被投递后，尽快让「等你停下」气泡收起。
  void syncInterruptionState()
})

useEvent(ReminderEvent.Changed, () => {
  void handleChanged()
})

// 贴边状态：后端把窗口移出/移回屏幕边缘后广播。
// 前端只做视觉配合（把宠物平移到露出的那条窄边里），窗口位置由后端负责。
useEvent<PetDockedPayload>(PetEvent.Docked, (payload) => {
  dockSide.value = payload.side
})

// 拖放换装：后端处理完（含失败）后广播。
// 【为什么不用等 4 秒轮询】用户此刻正盯着宠物，等一轮过去才换装会像"拖放没生效"。
useEvent<PetAppearancePayload>(PetEvent.Appearance, (payload) => {
  showPetToast(payload.message || (payload.ok ? '已换装' : '换装失败'), payload.ok)
  if (payload.ok) {
    void syncSettings()
  }
})

// ---- 交互 ----

/**
 * 点宠物：model 形态 = 摸一次头；其余形态仍是挥手。
 *
 * 【口径（design D17）】用户要的互动是「我理他的时候会摸摸他头」——所以 model 形态下
 * 点击不再切 `paw-play`（抬爪玩，不是摸头），而是给一段叠加层摸头反应：低头、脑袋蹭、
 * 贴耳、眯眼、尾慢摆；**不切 clip、不改 anim**（`setAnim` 仍是 anim 的唯一写入口）。
 * 小满 / 图集包 / 单图包没有叠加层可动，保留原来的挥手反馈。
 *
 * 【注意】宠物本体整块是拖拽区（--wails-draggable: drag，窗口没有标题栏，
 * 拖它就是唯一的移动方式）。所以「点击」不能靠原生 click 事件判（它会和拖拽
 * 抢同一串 mousedown/mouseup，见 lib/pet.ts 的 PET_CLICK_MAX_TRAVEL_PX），
 * 由 onWindowPointerUp 按位移判出来再调这里；打开主窗口的入口在气泡上。
 */
function onPetClick(): void {
  if (anim.value === PetAnim.Jumping) return
  if (mode.value === PetKind.Model && modelHandle) {
    triggerPetted()
    return
  }
  setAnim(PetAnim.Waving, PET_WAVE_MS)
}

/**
 * 触发一次「点一下」的摸头反应：正在小跑就先停下回 sit → 停掉待机调度（摸头期间不换动作）
 * → 开叠加层 → 按 `PET_PETTED_MS` 定时收尾（连点重置计时）。
 */
function triggerPetted(): void {
  if (!modelHandle) return
  if (walking) {
    stopWalk()
    backToIdleBase()
  }
  stopIdleSchedule()
  modelHandle.setPetted(true)
  petting.value = true
  pettingPulse.value += 1
  if (pettedTimer !== undefined) window.clearTimeout(pettedTimer)
  pettedTimer = window.setTimeout(() => {
    pettedTimer = undefined
    endPetted()
  }, PET_PETTED_MS)
  logInfo('宠物被摸头', { clip: currentClip })
}

/**
 * 摸头反应收尾：关叠加层、清爱心，然后恢复待机调度（回 sit 基准再起一轮）。
 * 持续摸头期间（petHoldActive）不在这里收尾，由 releaseHoldPet 接管。
 */
function endPetted(): void {
  petting.value = false
  modelHandle?.setPetted(false)
  if (!petHoldActive) syncModelClip()
}

/** 清掉按住起步 / 持续飘心的计时器（不影响叠加层状态）。 */
function clearPetHoldTimers(): void {
  if (petHoldTimer !== undefined) {
    window.clearTimeout(petHoldTimer)
    petHoldTimer = undefined
  }
  if (petHeartTimer !== undefined) {
    window.clearInterval(petHeartTimer)
    petHeartTimer = undefined
  }
}

/** 按住不放进入持续摸头：一旦开始就保持叠加层，直到松手（或拖动抢走手势）。 */
function beginHoldPet(): void {
  if (!modelHandle || petHoldActive) return
  if (anim.value === PetAnim.Jumping) return
  petHoldActive = true
  if (pettedTimer !== undefined) {
    window.clearTimeout(pettedTimer)
    pettedTimer = undefined
  }
  if (walking) {
    stopWalk()
    backToIdleBase()
  }
  stopIdleSchedule()
  modelHandle.setPetted(true)
  petting.value = true
  pettingPulse.value += 1
  petHeartTimer = window.setInterval(() => {
    if (!petHoldActive) return
    pettingPulse.value += 1
  }, PET_PET_HEART_PULSE_MS)
  logInfo('宠物被摸头', { clip: currentClip, hold: true })
}

/** 松手（或手势被抢）：结束持续摸头；`graceful=true` 时保留一段余韵再收尾。 */
function releaseHoldPet(graceful: boolean): void {
  if (!petHoldActive) return
  petHoldActive = false
  clearPetHoldTimers()
  if (pettedTimer !== undefined) {
    window.clearTimeout(pettedTimer)
    pettedTimer = undefined
  }
  if (!graceful) {
    endPetted()
    return
  }
  pettedTimer = window.setTimeout(() => {
    pettedTimer = undefined
    endPetted()
  }, PET_PET_AFTERGLOW_MS)
}

/** 左键按在宠物本体上：记录基准，供「点击 vs 拖动」判定使用。 */
function onPetPointerDown(event: MouseEvent): void {
  if (event.button !== 0) return
  petPressed = true
  petDragged = false
  pressAt = performance.now()
  pressOriginX = event.screenX
  pressOriginY = event.screenY
  // 拎起体态：两种拖拽通道（原生 --wails-draggable 与 JS 兜底）都会走到这里，
  // 所以入口只此一处。只点不拖时它会自己结束（320ms 无位移），见 beginDangle。
  beginDangle()
  // 按住不动 = 持续摸头：超过 PET_PET_HOLD_MS 仍没拖动就进入；一旦拖动会在
  // onWindowPointerMove 里立刻取消并让位给拎起体态。
  if (mode.value === PetKind.Model && modelHandle) {
    if (petHoldTimer !== undefined) window.clearTimeout(petHoldTimer)
    petHoldTimer = window.setTimeout(() => {
      petHoldTimer = undefined
      if (!petPressed || petDragged) return
      beginHoldPet()
    }, PET_PET_HOLD_MS)
  }
  if (!PET_JS_DRAG_FALLBACK) return
  // 方案 B 需要窗口当前的真实位置做基准：这里只管发起，不阻塞手势——
  // Position() 是异步的，若它返回得比第一次 mousemove 慢，jsDragBaseReady
  // 仍是 false，onWindowPointerMove 会跳过本轮而不是拿 0,0 去搬窗口。
  jsDragMoving = false
  jsDragBaseReady = false
  Window.Position()
    .then((pos) => {
      if (!petPressed) return
      jsDragBaseX = pos.x
      jsDragBaseY = pos.y
      jsDragBaseReady = true
    })
    .catch((e: unknown) => {
      logWarn('读取宠物窗口位置失败，本次手势不拖拽', { err: String(e) })
    })
}

/**
 * 光标移动：**无条件挂载**（两种模式都要用），但只有兜底模式才真的搬窗口。
 *
 * 无条件挂载的理由是前半段：原生拖拽启动前一定会先到几条 mousemove，用它们把
 * 「这一轮是拖动」记下来——一旦原生模态循环吞掉 mouseup，就再没有第二次机会判定。
 */
function onWindowPointerMove(event: MouseEvent): void {
  if (!petPressed) return
  const dx = event.screenX - pressOriginX
  const dy = event.screenY - pressOriginY
  const movedEnough = Math.hypot(dx, dy) >= PET_CLICK_MAX_TRAVEL_PX
  if (!petDragged && movedEnough) {
    petDragged = true
    // 越过点击阈值 = 这是一次拖动：放弃「按住摸头」（含尚未起步的计时），立刻切到拎起体态
    if (petHoldTimer !== undefined) {
      window.clearTimeout(petHoldTimer)
      petHoldTimer = undefined
    }
    activateDangleClip()
    releaseHoldPet(false)
  }

  // 以下是方案 B 的搬窗口逻辑，默认模式下不参与。
  if (!PET_JS_DRAG_FALLBACK) return
  if (!jsDragMoving) {
    if (Math.hypot(dx, dy) < PET_DRAG_TRAVEL_PX) return
    if (!jsDragBaseReady) return
    jsDragMoving = true
    activateDangleClip()
    releaseHoldPet(false)
  }
  jsDragWantX = jsDragBaseX + Math.round(dx)
  jsDragWantY = jsDragBaseY + Math.round(dy)
  scheduleJsDrag()
}

/**
 * 用 rAF 节流 SetPosition。
 *
 * 每一帧最多一次 IPC：mousemove 在 Retina 上可以一秒几百条，逐条搬窗口
 * 既费往返又会让窗口在两次刷新之间跳好几个位置，看起来是抖的。
 */
function scheduleJsDrag(): void {
  if (jsDragRaf !== 0) return
  jsDragRaf = window.requestAnimationFrame(() => {
    jsDragRaf = 0
    if (!jsDragMoving) return
    Window.SetPosition(jsDragWantX, jsDragWantY).catch((e: unknown) => {
      logWarn('拖拽移动宠物窗口失败', { err: String(e) })
    })
  })
}

/**
 * 松手：结束手势；零位移才算一次点击（挥手）。
 *
 * 【两道闸门缺一不可】
 *   1. 过期检查：原生拖拽吞掉 mouseup，这个基准可能已经放了几分钟（拖动自己的窗口
 *      并不会失焦，blur 兜不住）。过期的按压只清理状态，绝不拿它判一次点击。
 *   2. 拖动预判：petDragged 在 mousemove 里就已置位，所以即使 mouseup 侥幸送达、
 *      且窗口跟着光标走导致位移看起来很小，也不会把一次拖动误判成点击。
 */
function onWindowPointerUp(event: MouseEvent): void {
  // 拎起体态永远先收尾：原生拖拽吞掉 mouseup 时它可能压根到不了这里，
  // 所以这一步不能放在下面的 petPressed 判空之后（过期手势时 petPressed 已经是 false）。
  endDangle()
  // 持续摸头松手：走余韵收尾（叠加层慢慢退回），并且这一下不再当单击重复触发。
  const holdPetting = petHoldActive
  if (holdPetting) releaseHoldPet(true)
  if (!petPressed) return
  if (performance.now() - pressAt > PET_PRESS_STALE_MS) {
    cancelPetPress()
    refitBubbleAfterGesture()
    return
  }
  const dragged = petDragged
  cancelPetPress()
  refitBubbleAfterGesture()
  if (event.button !== 0) return
  if (dragged || holdPetting) return
  const dx = event.screenX - pressOriginX
  const dy = event.screenY - pressOriginY
  if (Math.hypot(dx, dy) > PET_CLICK_MAX_TRAVEL_PX) return
  onPetClick()
}

/**
 * 丢弃未完成的手势（窗口失焦 / 组件卸载 / 按压过期）。
 *
 * 鼠标可能在窗口外松开、也可能压根收不到 mouseup：不清掉的话，下一次 mouseup
 * 会拿着一个早已过期的基准坐标去判位移。
 */
function cancelPetPress(): void {
  clearPetHoldTimers()
  // 失焦 / 手势过期 / 卸载时可能还按着在摸：立刻收手，不能挂着一只永远低着头的猫
  if (petHoldActive) releaseHoldPet(false)
  petPressed = false
  petDragged = false
  jsDragMoving = false
  jsDragBaseReady = false
  if (jsDragRaf !== 0) {
    window.cancelAnimationFrame(jsDragRaf)
    jsDragRaf = 0
  }
}

/** 点气泡：把主窗口拉到前面（复用 Go 侧 restoreWindow）。 */
function openMainWindow(): void {
  invoke(() => OpenMainWindow(), 'OpenMainWindow').catch((e) => {
    logWarn('打开主窗口失败', e)
  })
}

/**
 * 处理当前气泡里的提醒：完成 / 推迟。
 *
 * 推迟的分钟数由后端配置决定（设置页里那个），这里不传——两处各存一份默认值
 * 早晚会漂移成"设置页说 5 分钟、实际 10 分钟"。
 */
async function actCurrent(kind: 'done' | 'snooze'): Promise<void> {
  const fireID = currentFireID.value
  if (fireID === 0 || busy.value) return
  busy.value = true
  bubbleError.value = ''
  const before = pendingCount.value
  try {
    if (kind === 'done') {
      await invoke(() => CompleteReminder(fireID), 'CompleteReminder')
    } else {
      await invoke(() => SnoozeReminder(fireID), 'SnoozeReminder')
    }
    await refreshPending()
    // 完成最后一条时当场庆祝：这条路径是前端主动调的，后端不会再发 changed 事件
    // （changed 由提醒引擎在自身动作后发出），不在这里补一下就少了一次反馈。
    if (kind === 'done' && before > 0 && pendingCount.value === 0) {
      setAnim(PetAnim.Jumping, PET_CELEBRATE_MS)
    }
  } catch (e) {
    logWarn('处理提醒失败', { kind, fire_id: fireID, err: String(e) })
    // 失败先自愈：这条可能已被别处处理，重拉后气泡自然收起。
    await refreshPending()
    // 重拉后仍是同一条 → 是真实失败；给用户可见提示，而不是只写日志。
    if (currentFireID.value === fireID) {
      bubbleError.value = '操作失败，请再试一次'
    }
  } finally {
    busy.value = false
  }
}

/** 模板里的按钮回调：包一层，避免模板表达式里产生未处理的 Promise。 */
function onDone(): void {
  void actCurrent('done')
}

/** 同上：推迟。 */
function onSnooze(): void {
  void actCurrent('snooze')
}

/** 安排一次收起；鼠标仍在宠物上则跳过。 */
function scheduleCollapse(delayMs: number): void {
  if (collapseTimer !== undefined) {
    window.clearTimeout(collapseTimer)
  }
  collapseTimer = window.setTimeout(() => {
    collapseTimer = undefined
    if (hovering) return
    invoke(() => CollapsePet(), 'CollapsePet').catch((e) => {
      logWarn('收起宠物失败', e)
    })
  }, delayMs)
}

/**
 * 把「窗内悬停」与「窗外邻近」两路信号合成一个悬停态给渲染层。
 *
 * 悬停反应只动叠加层（竖耳、抬头歪头、尾尖轻摆），**不切 clip、不改 anim** ——
 * 切了会把 `waiting` 正播的 `tilt` 打断（spec 明确不许）。
 */
function syncModelHover(): void {
  if (mode.value !== PetKind.Model) return
  modelHandle?.setHover(hovering || cursorNear)
}

/** 鼠标进入：若正处于贴边收起态，展开回原位置。 */
function onPetEnter(): void {
  hovering = true
  syncModelHover()
  if (collapseTimer !== undefined) {
    window.clearTimeout(collapseTimer)
    collapseTimer = undefined
  }
  if (dockSide.value === '') return
  // 宽限期：窗口移回原位后鼠标可能落在窗口外，会立刻收到一次 mouseleave。
  // 不设宽限期的话，宠物会在"展开→收起"之间快速抖动。
  expandGuardUntil = performance.now() + PET_EXPAND_GRACE_MS
  invoke(() => ExpandPet(), 'ExpandPet').catch((e) => {
    logWarn('展开宠物失败', e)
  })
}

/** 鼠标离开：延时收起（期间回来会取消）。 */
function onPetLeave(): void {
  hovering = false
  syncModelHover()
  // 光标刚出窗口但仍在邻近半径内时，由 pet:cursor 继续接管视线，不要闪一下回正
  if (mode.value === PetKind.Model && !cursorNear) setGazeToCenter()
  if (performance.now() < expandGuardUntil) return
  scheduleCollapse(PET_AUTO_COLLAPSE_MS)
}

// ---- 眼神跟随（窗口级 mousemove，design D12）----

/** 把归一化值夹到 [−1, 1]（光标滑到画布外时不该出现 2 倍以上的转头）。 */
function clampUnit(value: number): number {
  if (!Number.isFinite(value)) return 0
  if (value < -1) return -1
  if (value > 1) return 1
  return value
}

/** 眼神回正（鼠标移出窗口 / 窗口失焦 / 卸载）。 */
function setGazeToCenter(): void {
  if (gazeIdleTimer !== undefined) {
    window.clearTimeout(gazeIdleTimer)
    gazeIdleTimer = undefined
  }
  modelHandle?.setGaze(0, 0)
}

/**
 * 光标在窗内移动：只把归一化后的**目标值**写给渲染层。
 *
 * 【为什么单独挂一个 listener，不并进 onWindowPointerMove】那个函数服务拖拽手势
 * （只在乎按压期间，且带 jsDrag 分支）；眼神是"任何时刻都要跟"的另一件事，
 * 混在一起两边都难读，也容易在拖拽时误触发。
 *
 * 【为什么只写目标值】mousemove 在 Retina 上一秒几百条；阻尼与四元数叠加在渲染帧里
 * 做一次（渲染层的 applyOverlay），这里不做任何矩阵运算、也不遍历 scene。
 *
 * 【归一化基准是画布的矩形中心】光标在宠物脸上就是"看它正前方"，移动到角上就是最大偏转。
 */
function onWindowGazeMove(event: MouseEvent): void {
  if (mode.value !== PetKind.Model || !modelHandle) return
  const canvas = modelCanvasRef.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  if (rect.width <= 0 || rect.height <= 0) return
  const nx = clampUnit((event.clientX - (rect.left + rect.width / 2)) / (rect.width / 2))
  const ny = clampUnit((event.clientY - (rect.top + rect.height / 2)) / (rect.height / 2))
  modelHandle.setGaze(nx, ny)
  // 只要光标还在窗口里（hovering=true），就保持看向光标，不再"停住 400ms 就回正"——
  // 真机里小窗滑过只有几帧，回正太快会让猫看起来完全没反应。
  // 下面的定时器只在 mouseleave 漏送、且已离开悬停态时兜底回正。
  if (gazeIdleTimer !== undefined) window.clearTimeout(gazeIdleTimer)
  if (hovering) return
  gazeIdleTimer = window.setTimeout(() => {
    gazeIdleTimer = undefined
    modelHandle?.setGaze(0, 0)
  }, PET_GAZE_IDLE_MS)
}

// ---- 全局光标邻近感知（后端 pet:cursor，design D12）----
//
// 【为什么要有这条通道】窗内 mousemove 只覆盖 96×104 的小画布；用户真机反馈
// 「鼠标从猫旁边经过，猫没有互动」。Go 侧用独立 Swift 采样器读全局光标，按与
// 宠物窗口的距离算 nx/ny/near，20Hz 推来；这里只把它折进既有叠加层，不新增 rAF。
// 光标进了窗口时由 DOM mousemove 接管（更精确），出窗口但仍在邻近半径内时由
// 本事件接管，两条通道在边界上平滑衔接、不互相打架。
//
// 【这条事件只管"看"和"竖耳"，不再驱动任何位移】上一版曾在这里让猫主动跑向光标，
// 真机口径被否掉（用户要的是「工作的时候猫自己在桌面左右跑；我理它的时候摸摸头」，
// 见 design D17），追光标整段已删除——别再把位移接回这里。
useEvent<PetCursorPayload>(PetEvent.Cursor, (payload) => {
  cursorNear = payload.near
  if (mode.value !== PetKind.Model || !modelHandle) return
  syncModelHover()
  // 光标进了窗口时由 DOM mousemove 接管更精确的视线；窗外邻近由本事件接管
  if (!hovering) {
    if (payload.near) modelHandle.setGaze(payload.nx, payload.ny)
    else setGazeToCenter()
  }
})

// ---- 设置同步 ----

/** 拉取设置并应用；素材包变化时重新加载精灵图。 */
async function syncSettings(): Promise<void> {
  const settings = await invoke(() => GetPetSettings(), 'GetPetSettings')
  scale.value = settings.pet_scale
  if (settings.pet_pack_id !== packID.value) {
    packID.value = settings.pet_pack_id
    await loadPetArt(packID.value)
  }
}

/** 拉取更新状态；失败保持上一轮，避免气泡突然消失。 */
async function syncUpdateState(): Promise<void> {
  try {
    updateState.value = await invoke(() => GetUpdateState(), 'GetUpdateState')
  } catch (e) {
    logWarn('读取更新状态失败', { err: String(e) })
  }
}

/** 打开更新发布页（URL 由 Go 侧提供，前端不拼）。 */
function openUpdatePage(): void {
  invoke(() => OpenUpdatePage(), 'OpenUpdatePage').catch((e) => {
    logWarn('打开更新页面失败', e)
  })
}

/** 忽略当前新版本：只收气泡，设置页仍提示可更新。 */
async function ignoreUpdateVersion(): Promise<void> {
  const version = updateState.value?.latest
  if (!version) return
  try {
    await invoke(() => SkipUpdateVersion(version), 'SkipUpdateVersion')
    await syncUpdateState()
  } catch (e) {
    logWarn('忽略更新版本失败', { err: String(e) })
  }
}

/** 轮询设置、生长档位、暂停状态与休息模式（失败只记一条 warn，下一轮再试）。 */
async function pollSettings(): Promise<void> {
  try {
    await syncSettings()
  } catch (e) {
    logWarn('同步宠物设置失败', { err: String(e) })
  }
  // 生长档位、暂停状态、休息模式并入同一次 4 秒轮询：兜住「次日翻篇」这类没有
  // 打卡事件的情况。休息模式的预警与倒计时都靠这个通道刷新。
  await syncGrowth()
  await syncInterruptionState()
  await syncRestModeState()
  await syncSitState()
  await syncUpdateState()
  // 4 秒一次的兜底：原生窗口显隐、引擎差异都可能让观察器漏事件。
  // 有气泡时重报一次；Go 侧对相同尺寸是幂等的，不会反复 resize。
  if (bubbleRef.value) void applyBubbleFit()
}

// 暂停状态一变就让待机调度跟着换：暂停 → 立刻选 `sleep`（上限时长），恢复 → 回 sit 重起一轮。
// 【只在 idle 且没有覆盖层时动】否则会打断 waiting / waving 这些状态驱动的 clip。
// 【watch 的是 petPaused 不是 paused（D18）】看全屏进出的 `paused` 变化不该打断宠物：
// 否则每次切全屏都会把正在舔毛 / 小跑的猫硬拽回 sit，等于又变相暂停了它。
watch(petPaused, (now) => {
  if (anim.value !== PetAnim.Idle || overrideClip !== null) return
  if (mode.value !== PetKind.Model || !modelHandle) return
  if (now) pickNextIdleClip()
  else backToIdleBase()
})

// ---- 生命周期 ----

function onFocus(): void {
  focused = true
  // 帧率档位由 Pet.vue 传给渲染层：渲染层不自己读 document.hasFocus()，
  // 两处各读一次就会出现"一个说聚焦一个说失焦"的抖动（设计 D10）
  modelHandle?.setFocused(true)
  // 失焦时清掉了悬停态；若光标其实仍在窗内，回来后补一次。
  if (hovering && mode.value === PetKind.Model) modelHandle?.setHover(true)
}

function onBlur(): void {
  focused = false
  modelHandle?.setFocused(false)
  // 切到别的应用时清掉窗内悬停态；若全局光标仍在猫旁边，邻近感知会继续接管
  hovering = false
  syncModelHover()
  if (!cursorNear) setGazeToCenter()
}

onMounted(async () => {
  window.addEventListener('focus', onFocus)
  window.addEventListener('blur', onBlur)
  // 手势监听挂在 window 上而不是元素上：拖动中鼠标常常已经离开这个小窗口，
  // 挂在元素上的 mouseup 就永远等不到，手势状态会一直挂着。
  window.addEventListener('mouseup', onWindowPointerUp)
  window.addEventListener('blur', cancelPetPress)
  // mousemove 无条件挂载：它前半段要判「这一轮是不是拖动」，两种模式都用得上；
  // 搬窗口的后半段由函数内部按 PET_JS_DRAG_FALLBACK 自己挡掉。
  window.addEventListener('mousemove', onWindowPointerMove)
  // 眼神跟随单独挂一个 listener（不动上面那个）：它服务"任何时刻都要跟"的另一件事，
  // 非 model 形态或没有句柄时函数自己挡掉（见 onWindowGazeMove）。
  window.addEventListener('mousemove', onWindowGazeMove)
  focused = document.hasFocus()

  try {
    await syncSettings()
  } catch (e) {
    // 读不到设置不是致命错误：用内置形象 + 默认缩放先把宠物显示出来。
    mode.value = 'builtin'
    logWarn('读取宠物设置失败，使用内置形象', { err: String(e) })
  }

  await refreshPending()
  await syncGrowth()
  await syncSitState()
  await syncUpdateState()
  logInfo('宠物窗口已就绪', { pack: packID.value, mode: mode.value, scale: scale.value })

  pollTimer = window.setInterval(() => {
    void pollSettings()
  }, PET_SETTINGS_POLL_MS)
})

onUnmounted(() => {
  window.removeEventListener('focus', onFocus)
  window.removeEventListener('blur', onBlur)
  window.removeEventListener('mouseup', onWindowPointerUp)
  window.removeEventListener('blur', cancelPetPress)
  window.removeEventListener('mousemove', onWindowPointerMove)
  window.removeEventListener('mousemove', onWindowGazeMove)
  // 眼神的 400ms 回正计时器（setGazeToCenter 会清掉句柄）——卸载后它还活着就会
  // 去动一个已释放的句柄
  setGazeToCenter()
  cancelPetPress()
  stopLoop()
  stopBlink()
  // 3D 模型必须显式释放（含待机轮换计时器）：WebGL 上下文不会随 DOM 卸载自动归还
  disposeModel()
  if (toastTimer !== 0) {
    window.clearTimeout(toastTimer)
    toastTimer = 0
  }
  bubbleObserver?.disconnect()
  bubbleObserver = undefined
  sprite = null
  if (holdTimer !== undefined) {
    window.clearTimeout(holdTimer)
    holdTimer = undefined
  }
  if (pollTimer !== undefined) {
    window.clearInterval(pollTimer)
    pollTimer = undefined
  }
  // 收起计时器必须清掉：组件卸载后它还会去调绑定方法，那时窗口已经不存在了。
  if (collapseTimer !== undefined) {
    window.clearTimeout(collapseTimer)
    collapseTimer = undefined
  }
})
</script>

<template>
  <div
    class="pet"
    data-file-drop-target="pet"
    :class="[
      `pet--${anim}`,
      growthStageClass(growth),
      sitMoodClassValue,
      dockSide ? `pet--dock-${dockSide}` : '',
    ]"
    @mouseenter="onPetEnter"
    @mouseleave="onPetLeave"
  >
    <!-- 休息模式陪做气泡（Countdown）：宠物与 Alert 覆盖层同步的锚点，用户
         不看覆盖层也能余光扫到还剩多久。优先级最高——此刻用户正在【做】这件事。 -->
    <div v-if="restAccompanying" ref="bubbleRef" class="bubble bubble--rest">
      <p class="bubble__title">{{ restAccompanyingText }}</p>
    </div>

    <!-- 休息模式预警气泡（Warning）：到点前 60 秒的软提示，不发系统通知。 -->
    <div v-else-if="restWarningVisible" ref="bubbleRef" class="bubble bubble--warning">
      <p class="bubble__title">{{ restWarningText }}</p>
    </div>

    <!-- 顺延气泡：用户正在输入时显示「等你停下」；有更高优先级气泡时让位。 -->
    <div v-else-if="deferringBubbleVisible" ref="bubbleRef" class="bubble bubble--pause">
      <p class="bubble__title">等你停下</p>
      <p class="bubble__text">你在输入，我稍后再提醒。</p>
    </div>

    <!-- 演示建议：会议/全屏持续 5 秒后出现；有待处理/休息时让位，避免盖住真正的提醒。 -->
    <div
      v-else-if="presentationSuggestionVisible"
      ref="bubbleRef"
      class="bubble bubble--suggestion"
    >
      <p class="bubble__title">在开会或共享屏幕？</p>
      <p class="bubble__text">进入演示模式，暂停提醒并隐藏桌宠。</p>
      <div class="bubble__actions">
        <button
          class="bubble__btn bubble__btn--primary"
          :disabled="presentationBusy"
          @click="enterPresentationFromSuggestion"
        >
          进入
        </button>
        <button
          class="bubble__btn"
          :disabled="presentationBusy"
          @click="dismissPresentationSuggestion"
        >
          不用了
        </button>
      </div>
    </div>

    <!-- 暂停气泡：智能免打扰期间显示「我先不打扰」。 -->
    <div v-else-if="pauseBubbleVisible" ref="bubbleRef" class="bubble bubble--pause">
      <p class="bubble__title">{{ pauseBubbleText }}</p>
    </div>

    <!-- 待处理气泡：只有没有更高优先级气泡时才出现。按钮直接作用于第一条提醒，
         让用户不必打开主窗口就能处理。
         【必须是这条链的最后一支】陪做 > 预警 > 顺延 > 演示建议（仅无待处理） >
         暂停 > 待处理：同一时刻只显示一个气泡。倒计时期间用户正在「做」，再叠一个
         完成/推迟只会抢注意力，也会让「从宠物提前完成」绕过休息模式的会话收尾。 -->
    <div v-else-if="bubbleVisible" ref="bubbleRef" class="bubble">
      <!-- 场景名先行：先回答"这是哪个计划"，再说这条提醒本身 -->
      <p v-if="bubbleScenario" class="bubble__scenario">{{ bubbleScenario }}</p>
      <p class="bubble__title">{{ bubbleHeading }}</p>
      <p v-if="bubbleText" class="bubble__text">{{ bubbleText }}</p>
      <p v-if="bubbleError" class="bubble__error" role="alert">{{ bubbleError }}</p>
      <div class="bubble__actions">
        <button class="bubble__btn bubble__btn--primary" :disabled="busy" @click="onDone">
          完成
        </button>
        <button class="bubble__btn" :disabled="busy" @click="onSnooze">推迟</button>
      </div>
      <span class="bubble__hint" @click="openMainWindow">打开客户端</span>
    </div>

    <!-- 久坐软提醒/欢迎气泡：排在所有既有气泡之后，最低优先级。
         动作只按后端给的 action ID 分发；更多菜单在气泡内展开，避免小窗裁切。 -->
    <div v-else-if="sitBubbleVisible && sitBubble" ref="bubbleRef" class="bubble bubble--sit">
      <p class="bubble__title">{{ sitBubble.title }}</p>
      <p v-if="sitBubble.text" class="bubble__text">{{ sitBubble.text }}</p>
      <div class="bubble__actions">
        <template v-for="action in sitMainActions" :key="action">
          <button
            class="bubble__btn"
            :class="{ 'bubble__btn--primary': action === ActionID.ActionStartBreak }"
            :disabled="sitBusy"
            @click="onSitAction(action)"
          >
            {{ sitActionLabel(action) }}
          </button>
        </template>
        <button
          v-if="sitHasMore"
          class="bubble__btn"
          :disabled="sitBusy"
          @click="onSitAction(ActionID.ActionMore)"
        >
          更多
        </button>
      </div>
      <div v-if="sitMoreOpen" class="bubble__actions bubble__actions--secondary">
        <button class="bubble__btn" :disabled="sitBusy" @click="onSitMuteToday">
          今天先这样
        </button>
        <button v-if="sitCanGentle" class="bubble__btn" :disabled="sitBusy" @click="onSitGentle">
          别这样说
        </button>
        <button class="bubble__btn" :disabled="sitBusy" @click="openMainWindow">
          打开客户端
        </button>
      </div>
    </div>

    <!-- 更新提示：气泡链的最后一支（最低优先级），只有前面所有分支都不成立时才出现。
         只提示，不下载；「查看」跳转发布页，「忽略此版本」只收气泡，设置页仍提示。 -->
    <div v-else-if="updateBubbleVisible && updateState" ref="bubbleRef" class="bubble bubble--update">
      <p class="bubble__title">有新版本 v{{ updateState.latest }}</p>
      <p class="bubble__text">当前 v{{ updateState.current }}，要去发布页看看吗？</p>
      <div class="bubble__actions">
        <button class="bubble__btn bubble__btn--primary" @click="openUpdatePage">查看</button>
        <button class="bubble__btn" @click="ignoreUpdateVersion">忽略此版本</button>
      </div>
    </div>

    <!-- 宠物本体：整块是拖拽区（窗口无边框，拖它就是移动窗口的方式）。
         用 mousedown 而不是 click 起手势：click 与拖拽共用同一串鼠标事件，
         谁先谁后由 wails 的拖拽逻辑决定，靠它判「点击」是不可靠的。
         拖拽属性走内联样式，兜底模式下会被切成 no-drag（见 artStyleWithDrag）。 -->
    <!-- 一次性提示：拖放换装的结果。绝对定位在窗口顶部，不参与气泡链的优先级。 -->
    <div v-if="petToast" class="pet__toast" :class="{ 'pet__toast--error': !petToastOk }">
      {{ petToast }}
    </div>

    <div class="pet__art" ref="petArtRef" :style="artStyleWithDrag" @mousedown="onPetPointerDown">
      <canvas v-if="mode === 'sprite'" ref="canvasRef" class="pet__canvas" />

      <!-- 单图形态：一张图 + 程序化动效（呼吸/摇摆/跳）。
           落地影走 drop-shadow——它跟着 alpha 走，不需要预先合成阴影图；
           内联的 --pet-bob / --pet-sway 由素材包的 motion 参数决定。 -->
      <img
        v-else-if="mode === 'image'"
        class="pet__img"
        :src="petImageSrc"
        :style="petImageStyle"
        alt=""
        draggable="false"
      />

      <!-- 3D 模型形态：一块 WebGL 画布，内容由 lib/pet-model.ts 里的 rAF 循环画。
           与 .pet__canvas 同一约束——不吃命中测试，拖拽判定仍落在 .pet__art 上。 -->
      <canvas
        v-else-if="mode === 'model'"
        ref="modelCanvasRef"
        class="pet__canvas pet__canvas--model"
      />

      <!-- 内置形象「小满」：一滴水 + 头顶一株芽，纯程序化绘制（呼吸/眨眼/摇芽全靠 CSS），
           不依赖任何素材——新用户开箱就有宠物。设定与比例见 docs/pet-character.md。
           画板 192×208 与图集单帧一致，故切到 sprite 模式时尺寸不跳。 -->
      <svg v-else class="pet__svg" viewBox="0 0 192 208" role="img" aria-label="桌面宠物">
        <!-- 落地影：给一个「站在桌面上」的落点，浅色壁纸上不至于浮空 -->
        <ellipse class="pet__shadow" cx="96" cy="194" rx="46" ry="7" />

        <g class="pet__body-group">
          <!-- 手臂画在身体【之前】：关节被身体盖住，只露出袖口那一截。
               于是挥手时看不到接缝，动画里也不必处理关节连接。 -->
          <g class="pet__arm pet__arm--left"><line x1="50" y1="150" x2="36" y2="160" /></g>
          <g class="pet__arm pet__arm--right"><line x1="142" y1="150" x2="156" y2="160" /></g>

          <!-- 身体：水滴。这个轮廓是全图唯一必须在 96px（0.5 倍缩放）下仍然成立的东西 -->
          <path class="pet__body" d="M96 40C118 68 154 98 154 132A58 58 0 0 1 38 132C38 98 74 68 96 40Z" />
          <!-- 高光：水滴的「水感」全靠它，去掉就成了一颗普通的蛋 -->
          <ellipse class="pet__sheen" cx="72" cy="96" rx="11" ry="19" transform="rotate(-20 72 96)" />

          <ellipse class="pet__cheek" cx="58" cy="132" rx="11" ry="6.5" />
          <ellipse class="pet__cheek" cx="134" cy="132" rx="11" ry="6.5" />

          <!-- 两套眼睛：睁眼（负责眨眼）与弯眼（负责笑）。
               切透明度而不是加条件渲染——换形状要动 Vue 层的结构，只为一次眨眼不值得。 -->
          <g class="pet__eyes">
            <g class="pet__eyes-open">
              <ellipse class="pet__eye" cx="74" cy="116" rx="8.5" ry="10.5" />
              <ellipse class="pet__eye" cx="118" cy="116" rx="8.5" ry="10.5" />
            </g>
            <g class="pet__eyes-happy">
              <path d="M63 118q11-13 22 0" />
              <path d="M107 118q11-13 22 0" />
            </g>
          </g>

          <path class="pet__mouth" d="M88 140q8 8 16 0" />

          <!-- 芽：情绪指示器。它在头顶，比脸更早被余光看到——
               「等待」与「庆祝」的差别主要靠它，因为脸的表情要 192px 以上才看得清。 -->
          <g class="pet__sprout">
            <!-- 生长档位的静态形态层：整体 scale 与叶 rotate 作用在这一层，
                 与动态层 .pet__sprout（sway/alert/pop 的 rotate）是不同元素，互不覆盖。 -->
            <g class="pet__sprout-body">
              <!-- 情绪层：久坐担心/耷拉。与生长档位（父层 scale）分开，
                   避免两个 transform 互相覆盖。 -->
              <g class="pet__sprout-mood">
                <path class="pet__stem" d="M96 46V20" />
                <path class="pet__leaf pet__leaf--left" d="M96 30C87 29 74 22 72 12 84 11 94 19 96 30Z" />
                <path class="pet__leaf pet__leaf--right" d="M96 24C105 23 118 16 120 8 108 7 98 14 96 24Z" />
              </g>
            </g>
          </g>
        </g>
      </svg>

      <!-- 状态徽记：形状（圆/方/胶囊）+ 字形双重编码。
           单图没有九行动画，"等待处理"与"失败了"在姿态上无法区分；3D 缺 clip 时同理，靠它补。 -->
      <span
        v-if="stateBadge.kind"
        class="pet__badge"
        :class="`pet__badge--${stateBadge.kind}`"
        aria-hidden="true"
      >
        {{ stateBadge.glyph }}
      </span>

      <!-- 摸头飘心：点击 3D 猫后的轻量视觉反馈（不参与布局与命中测试）。
           连点用 :key="pettingPulse" 重挂载动画，每次点击都重新飘三颗。 -->
      <div v-if="mode === 'model' && petting" :key="pettingPulse" class="pet__hearts" aria-hidden="true">
        <span class="pet__heart pet__heart--1">♥</span>
        <span class="pet__heart pet__heart--2">♥</span>
        <span class="pet__heart pet__heart--3">♥</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 宠物窗口必须全透明——三层都要覆盖，缺一层就是一块底色方块。
   - html：WebKit 的 canvas 默认底色来自它，只覆盖 body 不够；
   - body：styles/index.css 给它设了 background-color: var(--bg-base)；
   - #app：Vue 挂载点，将来任一处给它加背景都会让整窗变成卡片。
   用 :global 是因为这些节点在组件外；!important 是为了不依赖样式插入顺序
   （开发态与打包态的顺序并不相同，靠特异性赌顺序是不可靠的）。
   注意：CSS 只解决"网页这一层"，macOS 上真正的透明还需要
   Mac.Backdrop=MacBackdropTransparent + private_mac_apis 构建标签（见 pet_window.go）。 */
:global(html),
:global(body),
:global(#app) {
  background: transparent !important;
  overflow: hidden;
}

.pet {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  gap: var(--space-2);
  height: 100vh;
  padding: var(--space-2);
  background: transparent;
  color: var(--text-1);
  overflow: hidden;
  user-select: none;
  /* 窗口没有标题栏，整窗就是拖拽区：这条负责窗口的空白/内边距部分，
     宠物本体由 .pet__art 自己显式声明（原因见那条长注释） */
  --wails-draggable: drag;
}

/* ---- 气泡 ---- */
.bubble {
  position: relative;
  /* 固定气泡的自然高度：默认 flex-shrink 会在窗口不够高时把气泡压扁，
     使 offsetHeight 量不到真实需求。 */
  flex: none;
  max-width: 100%;
  padding: var(--space-2) var(--space-3);
  background: var(--bg-raised);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-md);
  cursor: pointer;
  /* 气泡是点击区，必须显式排除拖拽：--wails-draggable 会从 .pet 继承下来，
     不覆盖的话点它只会拖动窗口，OpenMainWindow 永远等不到点击。 */
  --wails-draggable: no-drag;
}

/* 暂停气泡：使用次要色调，表达「我不打扰你」的温和感。 */
.bubble--pause {
  background: var(--bg-subtle);
  border-color: var(--border-subtle);
  opacity: 0.85;
}

/* 预警气泡（Warning）：稍亮的边框但不抢主色——是「提醒」而不是「指令」。 */
.bubble--warning {
  background: var(--bg-raised);
  border-color: var(--color-primary-300);
}

/* 演示建议气泡：比暂停气泡更主动，但仍用次要色调，不抢休息/待处理。 */
.bubble--suggestion {
  background: var(--color-primary-soft);
  border-color: var(--color-primary-300);
}

.bubble--suggestion::after {
  background: var(--color-primary-soft);
}

/* 久坐软提醒/欢迎气泡：最低优先级，仍用品牌软色，避免像错误提示。 */
.bubble--sit {
  background: var(--color-primary-soft);
  border-color: var(--color-primary-300);
}

.bubble--sit::after {
  background: var(--color-primary-soft);
  border-color: var(--color-primary-300);
}

/* 「更多」第二行：三个入口在 240px 宽气泡里换行，避免把按钮压成一条线。 */
.bubble__actions--secondary {
  flex-wrap: wrap;
}

.bubble__actions--secondary .bubble__btn {
  flex: 1 1 30%;
}

/* 陪做气泡（Countdown）：与休息模式覆盖层同色系（品牌主色），文字用 tabular-nums
   避免 mm:ss 跳动时视觉位移。 */
.bubble--rest {
  background: var(--color-primary-soft);
  border-color: var(--color-primary);
}

.bubble--rest .bubble__title {
  font-variant-numeric: tabular-nums;
}

/* 气泡尾巴：旋转 45° 的小方块，只留右下两条边，看起来像从气泡长出来的 */
.bubble::after {
  content: '';
  position: absolute;
  left: 50%;
  bottom: -6px;
  width: 10px;
  height: 10px;
  margin-left: -5px;
  background: var(--bg-raised);
  border-right: 1px solid var(--border-subtle);
  border-bottom: 1px solid var(--border-subtle);
  transform: rotate(45deg);
}

/* 场景名：气泡顶部的归属标签，回答"这是哪个计划"。
   比标题小一档并用品牌色，读起来是"标签"而不是第二行标题；
   单行 + 省略号——场景名再长也不该把气泡撑成四行。
   【高度预算】12px 字号 × 1.4 行高 ≈ 17px，加上与标题的 2px 间距 ≈ 20px，
   这正是宠物窗口高度从 360 提到 380 的原因（见 pet_window.go 的 petBaseHeight）。 */
.bubble__scenario {
  margin: 0;
  overflow: hidden;
  color: var(--color-primary);
  font-size: var(--font-size-xs);
  font-weight: 600;
  line-height: 1.4;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* 有场景名时标题下移 2px：这是气泡从 3 行变 4 行的唯一额外间距，
   不要顺手把它加到 .bubble__title 上——没场景名时标题会白白多出一截上边距。 */
.bubble__scenario + .bubble__title {
  margin-top: 2px;
}

.bubble__title {
  margin: 0;
  font-size: var(--font-size-sm);
  font-weight: 600;
  line-height: 1.4;
}

.bubble__text {
  margin: var(--space-1) 0 0;
  max-height: 2.8em;
  overflow: hidden;
  color: var(--text-2);
  font-size: var(--font-size-xs);
  line-height: 1.4;
}

.bubble__hint {
  display: block;
  margin-top: var(--space-1);
  color: var(--color-primary);
  font-size: var(--font-size-xs);
}

/* 失败提示：把「点了没反应」变成可见事实。只在这一条仍在待处理时出现；
   已被别处处理的场景由 applyPending 清掉并收起气泡。 */
.bubble__error {
  margin: var(--space-1) 0 0;
  color: var(--color-danger);
  font-size: var(--font-size-xs);
  line-height: 1.4;
}

/* ---- 气泡里的操作按钮 ----
   让用户不必打开主窗口就能处理当前这条提醒。 */
.bubble__actions {
  display: flex;
  gap: var(--space-1);
  margin-top: var(--space-2);
}

.bubble__btn {
  flex: 1;
  padding: 3px 0;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-2);
  font-size: var(--font-size-xs);
  cursor: pointer;
  /* 按钮是点击区，必须显式排除拖拽（--wails-draggable 会从 .pet 继承下来），
     否则点「完成」只会拖动窗口。 */
  --wails-draggable: no-drag;
}

.bubble__btn:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--text-1);
}

.bubble__btn:disabled {
  opacity: 0.5;
  cursor: default;
}

.bubble__btn--primary {
  border-color: var(--color-primary);
  color: var(--color-primary);
}

.bubble__btn--primary:hover:not(:disabled) {
  background: var(--color-primary-soft);
}

/* ---- 宠物本体 ----
   【为什么这里要显式写 --wails-draggable: drag，而不是靠从 .pet 继承】
   拖拽判定在 wails 的注入脚本里（v3.0.0 的
   internal/runtime/desktop/@wailsio/runtime/src/drag.ts），核心是：

     function isDraggableEvent(event) {
       const target = eventTarget(event);              // 见下方 utils.ts
       const style  = window.getComputedStyle(target);
       return style.getPropertyValue('--wails-draggable').trim() === 'drag'
         && event.offsetX >= 0 && event.offsetX < target.clientWidth   // ← 成败在这
         && event.offsetY >= 0 && event.offsetY < target.clientHeight;
     }

     // utils.ts：target 不是 HTMLElement 时【只向上一层】取 parentElement
     function eventTarget(event) {
       if (event.target instanceof HTMLElement) return event.target;
       else if (event.target instanceof Node) return event.target.parentElement ?? document.body;
       return document.body;
     }

   自定义属性会继承，所以「写在 .pet 上让子元素继承」本身没错——值确实传到了。
   真正卡住的是后半段尺寸判断：光标压在宠物身上时，最内层命中的是 SVG 的
   <circle>/<ellipse>/<path>，它们不是 HTMLElement，eventTarget() 只上溯一层，
   拿到的仍是 SVG 的 <g>；而 SVG 的几何元素【没有 CSS 布局盒】，
   clientWidth / clientHeight 恒为 0，于是 `offsetX < 0` 为假，整条判定返回 false。

   「SVG 元素的 clientWidth 恒为 0」是查 WebKit 源码确认的，不是推断——
   Source/WebCore/dom/Element.cpp 的 clientWidth() / clientHeight() 里
   没有任何 SVG 分支，只有：

     if (CheckedPtr renderer = renderBox()) {
         return convertToNonSubpixelValue(...renderer->paddingBoxWidth()...);
     }
     return 0;   // ← <circle>/<g> 渲染成 RenderSVGShape/RenderSVGContainer，
                 //   都不是 RenderBox，renderBox() 为空，直接走到这里

   【顺带说明】另有一种流传的解释是「WebKit 上 SVG 元素读不到继承来的自定义属性」。
   真正卡住的是上面那条尺寸判断，但无论哪种解释成立，修法都一样：让命中点不再是
   SVG 元素。本修法对两种解释同时成立，所以不需要先判定到底是哪一个。

   症状因此非常典型：拖窗口的空白处能动（命中 .pet 这个 div，有尺寸），
   一压到宠物本体就拖不动——与用户报告的现象完全一致。
   （sprite 模式命中 <canvas>，它是 HTMLElement、有尺寸，所以那种模式下本来是能拖的。）

   修法：让 SVG / canvas 不吃指针事件，命中点自然落到 .pet__art 这个有真实宽高的
   div 上，三条判定全部成立。显式声明 drag 是第二重保险：万一将来某个层把继承值
   覆盖成空，这里仍有一份自己的声明。 */
/* 一次性提示：宠物脸上的一条窄标签。
   绝对定位而不是进 flex 流——它出现/消失不应该让宠物上下跳动。 */
.pet__toast {
  position: absolute;
  top: var(--space-2);
  left: 50%;
  transform: translateX(-50%);
  z-index: 10;
  max-width: 224px;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-full);
  background: var(--bg-raised);
  color: var(--text-1);
  font-size: var(--font-size-xs);
  line-height: 1.4;
  text-align: center;
  box-shadow: var(--shadow-md);
  pointer-events: none;
  animation: pet-toast-in var(--motion-normal) var(--ease-standard);
}

.pet__toast--error {
  color: var(--color-danger);
}

/* 摸头飘心：从猫头附近向上飘散，纯反馈层，不吃拖拽/点击命中测试。 */
.pet__hearts {
  position: absolute;
  top: 20%;
  left: 50%;
  z-index: 6;
  width: 0;
  height: 0;
  pointer-events: none;
}

.pet__heart {
  position: absolute;
  font-size: 13px;
  line-height: 1;
  color: var(--color-danger);
  opacity: 0;
  animation: pet-heart-rise 1.15s var(--ease-standard) forwards;
}

.pet__heart--1 {
  left: -16px;
  top: 0;
}

.pet__heart--2 {
  left: 2px;
  top: -4px;
  animation-delay: 120ms;
}

.pet__heart--3 {
  left: 14px;
  top: 2px;
  animation-delay: 240ms;
}

/* 拖入中：给宠物一圈虚线，告诉用户"松手就把这张图装上去"。
   这个类由 wails 运行时的拖放逻辑自动加到 data-file-drop-target 元素上。 */
.pet.file-drop-target-active .pet__art {
  outline: 2px dashed var(--color-primary);
  outline-offset: 4px;
  border-radius: var(--radius-md);
}

.pet__art {
  position: relative;
  flex: none;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  cursor: grab;
  /* 窗口没有标题栏，宠物本体就是拖动窗口的把手。
     【注意这里不是唯一来源】模板上还有一条内联的 --wails-draggable
     （见 artStyleWithDrag）：兜底模式会把它切成 no-drag。内联样式优先级更高，
     会盖住这条声明。这里保留的意义是「默认值 + 文档」。 */
  --wails-draggable: drag;
}

.pet__art:active {
  cursor: grabbing;
}

.pet__canvas {
  width: 100%;
  height: 100%;
  /* 像素风素材：放大时保持硬边 */
  image-rendering: pixelated;
  /* 不吃命中测试：让拖拽判定落在 .pet__art 上（原因见上方长注释） */
  pointer-events: none;
}

/* 3D 模型画布（kind = model）。
   命中约束与 .pet__canvas 一致（显式再写一遍，不靠"继承"——这两条是拖拽还能用的前提）；
   但 image-rendering 要改回 auto：pixelated 是给像素风图集用的，用在 3D 上会把边缘糊成锯齿。 */
.pet__canvas--model {
  pointer-events: none;
  image-rendering: auto;
}

.pet__svg {
  width: 100%;
  height: 100%;
  transform-origin: 50% 100%;
  animation: pet-breathe 3.4s var(--ease-in-out) infinite;
  /* 不吃命中测试：SVG 几何元素没有布局盒，clientWidth 为 0，会让拖拽判定失败
     （原因见上方长注释） */
  pointer-events: none;
}

/* ---- 单图形态（kind = image）----
   一张用户给的图 + 程序化动效。要点三条：
   1. contain：用户图的宽高比任意，绝不能拉伸也不能裁掉半只猫；
   2. 底边对齐（object-position 50% 100%）：让宠物"站在"同一条地平线上，
      与内置形象的落地影位置一致，换形象时视觉不跳；
   3. drop-shadow 跟随 alpha：透明 PNG 的轮廓阴影不需要预先合成阴影图，
      比固定椭圆更贴合真实的猫/狗轮廓。 */
.pet__img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  object-position: 50% 100%;
  transform-origin: 50% 100%;
  filter: drop-shadow(var(--pet-art-shadow));
  animation: pet-image-breathe var(--pet-image-breath, 3000ms) var(--ease-in-out) infinite;
  /* 不吃命中测试：与 canvas/svg 同理，让拖拽判定落在 .pet__art 上 */
  pointer-events: none;
  user-select: none;
  -webkit-user-drag: none;
}

/* 等待处理时呼吸更快一档：与内置形象的表达保持一致，
   单图没有九行动画，节奏就是唯一"我在等你"的姿态信号。 */
.pet--waiting .pet__img {
  animation-duration: 1.6s;
}

.pet--waving .pet__img {
  animation: pet-wave 450ms var(--ease-in-out) 2;
}

.pet--jumping .pet__img {
  animation: pet-jump 520ms var(--ease-in-out) infinite;
}

/* 失败：去饱和。单图没有"耷拉"的帧，用颜色抽掉一点生气，
   与徽记的 × 一起表达（不只靠颜色，见徽记的形状编码）。 */
.pet--failed .pet__img {
  filter: drop-shadow(var(--pet-art-shadow)) saturate(0.45);
}

/* 状态徽记：单图形态的表情替代品。
   形状本身带语义——圆=提醒/庆祝，圆角方=失败，胶囊=进行中，
   色弱用户不依赖颜色也能分辨。 */
.pet__badge {
  position: absolute;
  top: 2px;
  right: 6px;
  min-width: 22px;
  height: 22px;
  padding: 0 5px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-full);
  font-size: var(--font-size-sm);
  font-weight: 700;
  line-height: 1;
  box-shadow: var(--shadow-sm);
  animation: pet-badge-pop var(--motion-normal) var(--ease-standard);
  pointer-events: none;
}

.pet__badge--alert {
  background: var(--color-warning);
  color: var(--color-on-warning);
}

.pet__badge--cheer {
  background: var(--color-success);
  color: var(--color-on-success);
}

.pet__badge--failed {
  /* 方形而不是圆形：形状本身就是与 alert 的第一层区分 */
  border-radius: var(--radius-sm);
  background: var(--color-danger);
  color: var(--color-on-danger);
}

.pet__badge--busy {
  background: var(--bg-raised);
  color: var(--text-2);
}

/* 等待处理时呼吸更快一档：不用额外素材也能表达"我在等你" */
.pet--waiting .pet__svg {
  animation-duration: 1.5s;
}

.pet--waving .pet__svg {
  animation: pet-wave 450ms var(--ease-in-out) 2;
}

.pet--jumping .pet__svg {
  animation: pet-jump 520ms var(--ease-in-out) infinite;
}

/* ---- 内置形象「小满」----
   配色全部走设计令牌，不写死色值（前端护栏会拦硬编码 hex）。
   换肤只改 --color-primary，角色跟着变——这也是它不引入专属色的原因。 */
.pet__shadow {
  fill: var(--color-primary-900);
  opacity: 0.18;
}

.pet__body {
  fill: var(--color-primary);
}

/* 高光：水滴的水感来源。透明度别超过 0.65，再高就像贴了块胶带 */
.pet__sheen {
  fill: var(--color-primary-50);
  opacity: 0.55;
}

.pet__cheek {
  fill: var(--color-primary-300);
  opacity: 0.7;
}

.pet__eye {
  fill: var(--color-primary-900);
}

.pet__mouth {
  fill: none;
  stroke: var(--color-primary-900);
  stroke-width: 3.5;
  stroke-linecap: round;
}

/* 手臂：用圆头粗线段画，关节藏在身体里。
   transform-origin 用百分比配 fill-box，不写 px——px 会依赖 transform-box 的
   初始值（各引擎历史上不一致），而百分比相对元素自身包围盒是确定的。 */
.pet__arm line {
  stroke: var(--color-primary);
  stroke-width: 16;
  stroke-linecap: round;
}

.pet__arm--right {
  transform-box: fill-box;
  transform-origin: 0% 0%;
}

/* 芽：绿色取自语义令牌 --color-success（健康 / 成长），不是新加的颜色。
   将来若要做「久坐太久 → 芽耷拉」，只改这一个类即可。 */
.pet__stem {
  fill: none;
  stroke: var(--color-success);
  stroke-width: 5;
  stroke-linecap: round;
}

.pet__leaf {
  fill: var(--color-success);
  transform-box: fill-box;
  transition: transform 300ms var(--ease-in-out);
}

/* 左叶旋转原点在「叶与茎的接点」(96,30)：fill-box 下即右下角。 */
.pet__leaf--left {
  transform-origin: 100% 100%;
}

/* 右叶旋转原点在「叶与茎的接点」(96,24)：fill-box 下即左下角。 */
.pet__leaf--right {
  transform-origin: 0% 100%;
}

.pet__sprout {
  transform-box: fill-box;
  transform-origin: 50% 100%;
  animation: pet-sprout-sway 3.8s var(--ease-in-out) infinite;
}

/* 生长档位的静态形态层：整体 scale 以茎基 (96,46) 为原点向上生长。
   与 .pet__sprout 的动态动画分属父子两个元素，父子 transform 自然叠加、互不覆盖。 */
.pet__sprout-body {
  transform-box: fill-box;
  transform-origin: 50% 100%;
  transition: transform 300ms var(--ease-in-out);
}

/* 久坐情绪层：在生长档位内部再做旋转/压扁，避免覆盖生长 scale。
   芽是头顶的情绪指示器；担心时轻微偏，耷拉时明显低头。 */
.pet__sprout-mood {
  transform-box: fill-box;
  transform-origin: 50% 100%;
  transition: transform 300ms var(--ease-in-out);
}

.pet--sit-concerned .pet__sprout-mood {
  transform: rotate(7deg) scaleY(0.96);
}

.pet--sit-droopy .pet__sprout-mood {
  transform: rotate(15deg) scaleY(0.84);
}

/* ---- 芽随今日完成率生长：五档 ----
   「叶展开角」负=内收、正=展开；左右两叶互为镜像：
   左叶正角=内收/负角=展开，右叶相反。整体 scale 见下表。
   | 档位 | scale | 叶展开角 | 左叶 rotate | 右叶 rotate |
   | 0    | 0.55  | -6°      | +6deg       | -6deg       |
   | 1    | 0.70  | 0°       | 0           | 0           |
   | 2    | 0.85  | +8°      | -8deg       | +8deg       |
   | 3    | 1.0   | +14°     | -14deg      | +14deg      |
   | 4    | 1.1   | +20°     | -20deg      | +20deg      |
   颜色继续用 --color-success（禁硬编码 hex）。 */
.pet--growth-0 .pet__sprout-body {
  transform: scale(0.55);
}
.pet--growth-1 .pet__sprout-body {
  transform: scale(0.7);
}
.pet--growth-2 .pet__sprout-body {
  transform: scale(0.85);
}
.pet--growth-3 .pet__sprout-body {
  transform: scale(1);
}
.pet--growth-4 .pet__sprout-body {
  transform: scale(1.1);
}

.pet--growth-0 .pet__leaf--left {
  transform: rotate(6deg);
}
.pet--growth-0 .pet__leaf--right {
  transform: rotate(-6deg);
}
.pet--growth-1 .pet__leaf--left {
  transform: rotate(0deg);
}
.pet--growth-1 .pet__leaf--right {
  transform: rotate(0deg);
}
.pet--growth-2 .pet__leaf--left {
  transform: rotate(-8deg);
}
.pet--growth-2 .pet__leaf--right {
  transform: rotate(8deg);
}
.pet--growth-3 .pet__leaf--left {
  transform: rotate(-14deg);
}
.pet--growth-3 .pet__leaf--right {
  transform: rotate(14deg);
}
.pet--growth-4 .pet__leaf--left {
  transform: rotate(-20deg);
}
.pet--growth-4 .pet__leaf--right {
  transform: rotate(20deg);
}

/* 眨眼只作用于睁眼那一套：给弯眼加眨运动会得到一条抽搐的线 */
.pet__eyes-open {
  transform-box: fill-box;
  transform-origin: center;
  animation: pet-blink 4.6s steps(1, end) infinite;
}

.pet__eyes-happy {
  opacity: 0;
}

.pet__eyes-happy path {
  fill: none;
  stroke: var(--color-primary-900);
  stroke-width: 4.5;
  stroke-linecap: round;
}

/* 笑眼在「挥手」与「庆祝」时顶替睁眼。两套都在 DOM 里，切透明度即可 */
.pet--waving .pet__eyes-open,
.pet--jumping .pet__eyes-open {
  opacity: 0;
}

.pet--waving .pet__eyes-happy,
.pet--jumping .pet__eyes-happy {
  opacity: 1;
}

/* 挥手：手臂绕肩部上抬。两轮 450ms = PET_WAVE_MS 的 900ms */
.pet--waving .pet__arm--right {
  animation: pet-arm-wave 450ms var(--ease-in-out) 2;
}

/* 等待处理：芽立起并小幅抖动。它比「呼吸变快」更容易被余光捕捉到 */
.pet--waiting .pet__sprout {
  animation: pet-sprout-alert 800ms var(--ease-in-out) infinite;
}

/* 庆祝：芽跟着整身一起弹 */
.pet--jumping .pet__sprout {
  animation: pet-sprout-pop 520ms var(--ease-in-out) infinite;
}

/* 尊重系统「减弱动态效果」。
   只停【常驻循环】，不停【事件触发的瞬时反馈】：
   前者是这类用户真正想关掉的东西（一个 24 小时在呼吸的小窗），
   后者是"我处理完了"的唯一视觉回执，停掉就只剩文字了。
   注意 specificity：下面这几条都低于 .pet--waving / .pet--jumping 的规则，
   所以挥手与庆祝照常播——这是刻意的，不是漏写。 */
@media (prefers-reduced-motion: reduce) {
  .pet__svg,
  .pet__sprout,
  .pet__eyes-open,
  .pet--waiting .pet__sprout {
    animation: none;
  }

  /* 情绪是静态状态，不是事件反馈；减弱动态时直接切换，不做过渡。 */
  .pet__sprout-mood {
    transition: none;
  }
}

@keyframes pet-breathe {
  0%,
  100% {
    transform: scale(1, 1);
  }
  50% {
    transform: scale(1.03, 0.97);
  }
}

/* 单图的呼吸 + 摇摆合在一组关键帧里：
   姿态只有"整体变换"一个自由度，拆成两层动画会因为 transform 互相覆盖而只剩一个。 */
@keyframes pet-image-breathe {
  0%,
  100% {
    transform: scaleY(1) rotate(calc(var(--pet-sway, 2.2deg) * -1));
  }
  50% {
    transform: scaleY(calc(1 + var(--pet-bob, 0.02))) rotate(var(--pet-sway, 2.2deg));
  }
}

@keyframes pet-toast-in {
  0% {
    opacity: 0;
    transform: translate(-50%, -6px);
  }
  100% {
    opacity: 1;
    transform: translate(-50%, 0);
  }
}

@keyframes pet-heart-rise {
  0% {
    opacity: 0;
    transform: translateY(4px) scale(0.5) rotate(-10deg);
  }
  25% {
    opacity: 0.95;
  }
  100% {
    opacity: 0;
    transform: translateY(-30px) scale(1.05) rotate(8deg);
  }
}

@keyframes pet-badge-pop {
  0% {
    transform: scale(0.6);
    opacity: 0;
  }
  100% {
    transform: scale(1);
    opacity: 1;
  }
}

@keyframes pet-blink {
  0%,
  92%,
  100% {
    transform: scaleY(1);
  }
  95% {
    transform: scaleY(0.12);
  }
}

@keyframes pet-wave {
  0%,
  100% {
    transform: rotate(0deg);
  }
  25% {
    transform: rotate(-5deg);
  }
  75% {
    transform: rotate(5deg);
  }
}

@keyframes pet-jump {
  0%,
  100% {
    transform: translateY(0);
  }
  40% {
    transform: translateY(-8%);
  }
}

/* 芽：待机时轻微摇摆，作为一个持续存在的「有生命」信号 */
@keyframes pet-sprout-sway {
  0%,
  100% {
    transform: rotate(-2.5deg);
  }
  50% {
    transform: rotate(2.5deg);
  }
}

/* 芽：等待处理——立起来并加快频率，幅度仍小（再大就成了摇头） */
@keyframes pet-sprout-alert {
  0%,
  100% {
    transform: rotate(0deg) scaleY(1.08);
  }
  50% {
    transform: rotate(6deg) scaleY(1.08);
  }
}

/* 芽：庆祝——大幅左右甩，配合整身的跳跃 */
@keyframes pet-sprout-pop {
  0%,
  100% {
    transform: rotate(-10deg) scaleY(1.1);
  }
  50% {
    transform: rotate(10deg) scaleY(1.1);
  }
}

/* 挥手：0 → 抬起 → 回落 → 抬起一半，读起来是"招手两下"而不是原地抖 */
@keyframes pet-arm-wave {
  0%,
  100% {
    transform: rotate(0deg);
  }
  35% {
    transform: rotate(-58deg);
  }
  65% {
    transform: rotate(-24deg);
  }
}

/* ==========================================================================
   贴边收起
   --------------------------------------------------------------------------
   后端把窗口移到屏幕边缘外，只留 20px 可见（Go 的 petDockPeekPx 与前端的
   PET_DOCK_PEEK_PX 必须一致）。

   这里用 flex 对齐把宠物贴到【露出的那一边】，而不是算像素平移：
   窗口尺寸会随缩放设置变化，硬算出来的偏移量迟早会错一截。
   ========================================================================== */

/* 藏在左边 → 露出的是窗口右缘 → 宠物靠右 */
.pet--dock-left {
  align-items: flex-end;
}

/* 藏在右边 → 露出左缘 → 宠物靠左 */
.pet--dock-right {
  align-items: flex-start;
}

/* 藏在上面 → 露出底缘 → 宠物贴底（.pet 默认就是 flex-end，这里只为对称写出来） */
.pet--dock-top {
  justify-content: flex-end;
}

/* 藏在下面 → 露出顶缘 → 宠物贴顶 */
.pet--dock-bottom {
  justify-content: flex-start;
}

/* 收起态去掉内边距：露出的那 20px 里不该再有空白把宠物顶走 */
.pet--dock-left,
.pet--dock-right,
.pet--dock-top,
.pet--dock-bottom {
  padding: 0;
}

/* 收起态不显示气泡：它会把宠物挤出露出的那 20px，用户也点不到 */
.pet--dock-left .bubble,
.pet--dock-right .bubble,
.pet--dock-top .bubble,
.pet--dock-bottom .bubble {
  display: none;
}
</style>
