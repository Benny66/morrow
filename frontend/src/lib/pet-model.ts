// 3D 模型形态（kind = model）的渲染层：GLB + three.js 实时渲染。
//
// 【为什么单独一个文件，且由 Pet.vue 动态 import（见设计 D9）】
// three 约 600KB。切回小满 / 图集包 / 单图包的用户完全用不到它，静态 import 会让
// 每个打开宠物窗口的人都下载并解析一遍。动态 import 把这份开销推迟到"确实要用 3D"的时刻。
// 代价是 Pet.vue 只能在函数里 `await import('./pet-model')`——**不要**在模块顶层 await
// （入口 chunk 含顶层 await 会让打包产物白屏，frontend/scripts/check-entry-tla.mjs 会拦）。
//
// 【对 Pet.vue 只暴露 PetModelHandle 的七个成员】clip 名清单（clips）、切 clip、聚焦态、
// 眼神目标、悬停态、摸头态、释放。状态机（anim → clip 的映射、待机调度）留在 Pet.vue——
// 那是宠物状态的真相，不该沉到渲染层。
//
// 【失败一定要能被区分】宠物窗口没有 DevTools，唯一线索是 app.log 里的一行 warn。
// 所以三种失败（无 WebGL / 下载失败 / 解析失败）各自抛带 reason 的 PetModelError，
// 由 Pet.vue 翻成三条不同的中文日志（冒烟脚本靠"已退回内置形象"这个短语判失败）。

import {
  AnimationMixer,
  Box3,
  DirectionalLight,
  Euler,
  HemisphereLight,
  LoopRepeat,
  Mesh,
  OrthographicCamera,
  Quaternion,
  Scene,
  Vector3,
  WebGLRenderer,
  type AnimationAction,
  type AnimationClip,
  type Object3D,
} from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import {
  FRAME_H,
  FRAME_W,
  PET_GAZE_PITCH_MAX_DEG,
  PET_GAZE_TAU_MS,
  PET_GAZE_YAW_MAX_DEG,
  PET_HOVER_EAR_DEG,
  PET_HOVER_HEAD_PITCH_DEG,
  PET_HOVER_HEAD_ROLL_DEG,
  PET_HOVER_SWAY_PERIOD_MS,
  PET_HOVER_TAIL_WAG_DEG,
  PET_HOVER_TAU_MS,
  PET_MODEL_FPS,
  PET_MODEL_IDLE_CLIP,
  PET_MODEL_IDLE_FPS,
  PET_MODEL_MAX_DT_MS,
  PET_MODEL_PIXEL_RATIO_MAX,
  PET_PETTED_EAR_DEG,
  PET_PETTED_EAR_FLUTTER_DEG,
  PET_PETTED_EAR_FLUTTER_HZ,
  PET_PETTED_GAZE_DAMP,
  PET_PETTED_HEAD_PITCH_DEG,
  PET_PETTED_HEAD_ROLL_DEG,
  PET_PETTED_SWAY_PERIOD_MS,
  PET_PETTED_TAIL_WAG_DEG,
  PET_PETTED_TAU_MS,
  PET_WALK_TURN_DEG,
  PET_WALK_TURN_TAU_MS,
} from './pet'

/** 失败原因。Pet.vue 据它写不同的登录文案（分不清 404 与解析失败就没法排查）。 */
export type PetModelFailReason = 'webgl' | 'fetch' | 'parse'

/**
 * 渲染层抛出的失败。
 *
 * 【message 里不得出现绝对路径或 base64】它会原样进 app.log（detail 也会），
 * 而日志是要贴给外部看的：绝对路径泄漏用户名，base64 会把日志冲成一片乱码。
 */
export class PetModelError extends Error {
  readonly reason: PetModelFailReason

  constructor(reason: PetModelFailReason, message: string) {
    super(message)
    this.name = 'PetModelError'
    this.reason = reason
  }
}

/** 渲染层对外的句柄（Pet.vue 只认这几个成员）。 */
export interface PetModelHandle {
  /** GLB 里读到的动画名（= Blender Action 名）。 */
  readonly clips: string[]
  /**
   * 交叉淡入切到某个 clip；名字不存在则什么也不做。
   * `timeScale` 缺省 1：只有跑动时的 `walk` 用倍率（`PET_RUN_CLIP_TIME_SCALE`）。
   */
  setClip(name: string, timeScale?: number): void
  /** 聚焦态由 Pet.vue 传入（它已有 focus/blur 监听，渲染层不自己读 document.hasFocus）。 */
  setFocused(focused: boolean): void
  /**
   * 眼神目标（归一化到 [−1, 1]，0 = 正前方）。
   *
   * 【只写目标值】mousemove 在 Retina 上一秒几百条，逐条去算矩阵 / 遍历 scene 是白烧 CPU；
   * 阻尼与四元数叠加只在渲染帧里做一次（见 applyOverlay）。
   */
  setGaze(nx: number, ny: number): void
  /** 悬停态（耳朵微竖）；同样只写目标值。不切 clip、不改 anim —— 切了会打断 `tilt`。 */
  setHover(on: boolean): void
  /**
   * 摸头反应开关（点击宠物触发，design D17）：低头 + 蹭 + 贴耳 + 眯眼 + 尾慢摆。
   * 同悬停一样**只叠姿态、不切 clip、不改 anim**，由 Pet.vue 按 `PET_PETTED_MS` 定时收尾。
   */
  setPetted(on: boolean): void
  /**
   * 走动转身（点击宠物之外的第二类"整只猫绕竖轴"姿态，design D20）：
   * `dir` 1 = 侧身朝屏幕右、−1 = 侧身朝屏幕左、0 = 转回正面朝用户。
   * **只写目标角**，阻尼与角度归一化在渲染帧里做（见 applyFacing）；不切 clip、不改 anim。
   */
  setFacing(dir: 1 | -1 | 0): void
  /** 释放 GLB 占用的 GPU 资源并丢弃 WebGL 上下文（重复调用安全）。 */
  dispose(): void
}

/** 切换 clip 的交叉淡入时长（秒）。 */
const CROSS_FADE_S = 0.18

/** 自动 fit 时四周留的边距比例（8%）。 */
const FIT_MARGIN = 1.08

/**
 * 机位方向（从内容中心指向相机）：**正对用户**，只留一点点俯视。
 *
 * 【x 必须是 0】模型正面朝 +Z（Blender 里猫头朝 −Y，`export_yup=True` 后即 glTF 的 +Z），
 * 相机一旦偏到 +X 一侧，猫的视线就会落在屏幕侧面、看起来是斜着/没在看你——
 * 真机验收就是因为原来的 3/4 机位（x=0.38，偏航约 21°）被用户一眼看出"这猫怎么没盯着我"。
 * 正交相机下偏移 x 不改变大小，只改变"看的是哪个面"，所以这里没有把 x 调小的余地：只能归零。
 *
 * 【y 只留 0.14】纯 0 俯仰时头顶几乎与视平线齐平，模型自带的耳尖/尾尖容易贴到画面上缘被切；
 * 0.14 约 8°，一点俯视即可兜住，同时不会变成"从上面看下去"。别低于 0.10——那会显得仰视，
 * 脸的下半部被自己的胸口挡住。
 *
 * 用正交相机时"距离"不影响大小，方向只决定看到哪个面与投影后的包围盒形状（见 fitCamera）。
 */
const VIEW_DIR = new Vector3(0, 0.14, 1).normalize()

// ---- 叠加姿态层（眼神跟随 + 悬停的反应，design D12）----
//
// 【这是渲染层唯一按节点名取件的地方】本文件其余部分对节点名一无所知（节点名换掉一整套
// 也不影响渲染）。眼神必须动到具体的件，所以这一层按名字取重建版 GLB 的骨骼节点：
// head / ear.01.L / ear.01.R / tail.03。**取不到就跳过该节点**——不抛错、不写日志
// （spec「缺件或非 model 形态静默降级」）。记 warn 会把"旧资产缺件"变成每个用户一份日志噪音。
//
// 【重建版是单网格蒙皮，不再有眼部独立节点】旧分件模型的 8 个眼睛节点（PC_EyeRim/Iris/...）
// 已经合并进唯一网格，摸头眯眼（PET_PETTED_EYE_SQUINT）在当前资产上无件可取、静默降级；
// 常量保留在 pet.ts 供动作护栏使用，等有贴图/形态键方案再恢复。
// 【骨骼节点的旋转轴与旧分件不同】骨骼本地 Y 轴沿骨骼方向，直接右乘欧拉角会转歪；
// 叠加层统一用 rotateInModelSpace() 把「模型空间（+X 右、+Y 上、+Z 鼻尖）」的旋转差
// 共轭到骨骼本地空间：qLocalDelta = P⁻¹·D·P（P 为父骨在模型空间的朝向）。
// 【名字是 three 清洗后的，不是 GLB 原始名】GLTFLoader 会用 PropertyBinding.sanitizeNodeName
// 把节点名里的 `.` 去掉：GLB 里的 `ear.01.L` → `ear01L`、`tail.03` → `tail03`（`head` 无点不变）。
// 写原始名会 getObjectByName 返回 undefined 然后静默降级——叠加层整个不工作且没有任何报错，
// 改名时先用「GLTFLoader 解析后 traverse 打印 name」核对，不要照抄 glTF JSON 里的名字。
const OVERLAY_NECK_NODE = 'neck'
const OVERLAY_HEAD_NODE = 'head'
const OVERLAY_EAR_NODES = ['ear01L', 'ear01R'] as const
const OVERLAY_TAIL_NODE = 'tail03'
/** 头颈分摊比例：一部分动作分给 neck，避免只有 head 单点大角度转头时脖子出现折痕。 */
const NECK_FOLLOW_RATIO = 0.3

/** 耳朵跟随头转的比例（design D12：0.35 × yaw）。转 12° 头，耳尖再偏 4.2°，像被带着走。 */
const EAR_FOLLOW_RATIO = 0.35

/** 角度 → 弧度。叠加上层的角度常量都在 pet.ts 里用"度"写（可读），乘这个常数换算。 */
const DEG_TO_RAD = Math.PI / 180

// ---- 光照参数（**不是品牌色**）----
// 这几个数值只描述"光从哪来、多亮"：色值全部走中性白/中性灰，模型自身的颜色来自 GLB，
// 界面配色则一律走 CSS 变量（设计令牌）——WebGL 画在 canvas 里，读不到 CSS 变量。
// 也正因如此这里写的是 0x 数值常量而不是 #rrggbb 文本（后者会被 eslint 的硬编码 hex 规则拦下）。
const HEMI_SKY = 0xffffff
const HEMI_GROUND = 0x8a8f98
const HEMI_INTENSITY = 1.6
const SUN_COLOR = 0xffffff
const SUN_INTENSITY = 2.2
const SUN_POSITION = new Vector3(0.6, 1.2, 1)
/** 清屏色：黑 + alpha 0 = 完全透明（黑底是预乘 alpha 下唯一安全的清法）。 */
const CLEAR_COLOR = 0x000000

/**
 * 创建 3D 宠物模型。
 *
 * 顺序是刻意的：**先确认 WebGL 可用 → 再下载 → 最后解析**。
 * 反过来（先下载再开上下文）在无 WebGL 的环境里白下一份 1MB 的资产。
 */
export async function createPetModel(opts: {
  canvas: HTMLCanvasElement
  url: string
}): Promise<PetModelHandle> {
  const { canvas, url } = opts

  // ---- 1. WebGL ----
  let renderer: WebGLRenderer
  try {
    renderer = new WebGLRenderer({
      canvas,
      // 透明底三件套：alpha + 预乘 + 清屏 alpha 0。少一条在 macOS 的透明 webview 里
      // 就会合成出黑块（见设计 Risks 第一条）。
      alpha: true,
      antialias: true,
      premultipliedAlpha: true,
      // 失焦是宠物窗口的常态，别为它占一块高性能 GPU 上下文
      powerPreference: 'low-power',
    })
  } catch {
    throw new PetModelError('webgl', '无法创建 WebGL 上下文')
  }
  renderer.setClearColor(CLEAR_COLOR, 0)
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, PET_MODEL_PIXEL_RATIO_MAX))
  // updateStyle=false：CSS 尺寸由 .pet__canvas 的 100%/100% 决定（跟着宠物缩放走），
  // 这里只设绘图缓冲区大小，不能让它覆盖掉 style。
  renderer.setSize(FRAME_W, FRAME_H, false)
  // 不开阴影贴图：落地影走 CSS 椭圆（与 .pet__shadow 同一套路），
  // 透明 webview 里每帧多一条阴影通道不划算。
  renderer.shadowMap.enabled = false

  /** 失败时把上下文还回去：一个 webview 的 WebGL 上下文数量有限。 */
  const abortRenderer = (reason: PetModelFailReason, message: string): never => {
    renderer.dispose()
    renderer.forceContextLoss()
    throw new PetModelError(reason, message)
  }

  // ---- 2. 取字节流 ----
  // 【为什么自己 fetch 而不是 loader.load(url)】后者的 onError 拿不到 HTTP 状态码，
  // 日志只能写"加载失败"——分不清"资产 404（打包漏了）"与"解析失败（导出参数错了）"。
  let buffer: ArrayBuffer
  try {
    const res = await fetch(url)
    if (!res.ok) throw new Error(`HTTP ${res.status}`)
    buffer = await res.arrayBuffer()
  } catch (e) {
    // message 只留状态码/简述：**不要把 url 写进去**（那是绝对路径）
    return abortRenderer('fetch', e instanceof Error ? `下载失败（${e.message}）` : '下载失败')
  }

  // ---- 3. 解析 GLB ----
  const loader = new GLTFLoader()
  let gltf: { scene: Object3D; animations: AnimationClip[] }
  try {
    gltf = await new Promise<{ scene: Object3D; animations: AnimationClip[] }>((resolve, reject) => {
      // path 传空串：字节流已经在手上，不需要它再拼相对路径去取外部资源（GLB 自包含）
      loader.parse(buffer, '', resolve, reject)
    })
  } catch (e) {
    return abortRenderer('parse', e instanceof Error ? `解析失败（${e.message}）` : '解析失败')
  }

  // ---- 4. 场景 ----
  const scene = new Scene()
  scene.background = null
  const model = gltf.scene

  // 半球光给"天光/地面反射"的柔和底色，一盏方向光定出明暗关系。
  // 不开阴影（见上），模型本身也不带贴图（设计 D5）。
  const hemi = new HemisphereLight(HEMI_SKY, HEMI_GROUND, HEMI_INTENSITY)
  scene.add(hemi)
  const sun = new DirectionalLight(SUN_COLOR, SUN_INTENSITY)
  sun.position.copy(SUN_POSITION).normalize()
  scene.add(sun)

  scene.add(model)

  // 把水平中心移到原点、脚底对齐 y=0：模型在 Blender 里的尺度只需"量级合理"，
  // 靠这一步把它拉到统一的基准上，改模型不用改代码。
  model.updateMatrixWorld(true)
  const rawBox = new Box3().setFromObject(model)
  const rawCenter = rawBox.getCenter(new Vector3())
  model.position.x -= rawCenter.x
  model.position.z -= rawCenter.z
  model.position.y -= rawBox.min.y
  model.updateMatrixWorld(true)

  // 走动侧身（D20）后水平占位从"正面宽度"换成"身长"（鼻尖到尾尖通常更宽）：
  // 把转过 90° 时的包围盒一并并进 fit 用的盒子，否则侧身跑会被画面左右裁掉。
  const fitted = new Box3().setFromObject(model)
  const baseRotationY = model.rotation.y
  model.rotation.y = baseRotationY + Math.PI / 2
  model.updateMatrixWorld(true)
  const sideBox = new Box3().setFromObject(model)
  fitted.min.x = Math.min(fitted.min.x, sideBox.min.x)
  fitted.max.x = Math.max(fitted.max.x, sideBox.max.x)
  fitted.min.y = Math.min(fitted.min.y, sideBox.min.y)
  fitted.max.y = Math.max(fitted.max.y, sideBox.max.y)
  fitted.min.z = Math.min(fitted.min.z, sideBox.min.z)
  fitted.max.z = Math.max(fitted.max.z, sideBox.max.z)
  model.rotation.y = baseRotationY
  model.updateMatrixWorld(true)
  const camera = new OrthographicCamera(-1, 1, 1, -1, 0.01, 100)
  fitCamera(camera, fitted)
  scene.add(camera)

  // ---- 5. 动画 ----
  const mixer = new AnimationMixer(model)
  const actions = new Map<string, AnimationAction>()
  for (const clip of gltf.animations ?? []) {
    const action = mixer.clipAction(clip)
    // 15 个 clip 都是首尾帧相同的循环动作（设计 D6），一律 LoopRepeat；
    // 不设 clampWhenFinished——那会在落到末帧时把姿态冻住，看起来像卡死。
    action.setLoop(LoopRepeat, Infinity)
    action.clampWhenFinished = false
    actions.set(clip.name, action)
  }
  const clips = Array.from(actions.keys())

  let current: AnimationAction | null = null
  /** 当前正在播的 clip 名（没有则为空串）。 */
  let currentName = ''

  function setClip(name: string, timeScale = 1): void {
    const next = actions.get(name)
    if (!next || name === currentName) return
    // 倍率只影响播放速度：非正值 / NaN 一律回 1，别把 clip 冻住
    const rate = Number.isFinite(timeScale) && timeScale > 0 ? timeScale : 1
    // 180ms 交叉淡入：姿态之间有过渡而不是硬切（这是 3D 相对图集的真收益）。
    // 顺序是 three 官方示例的 `reset().setEffectiveTimeScale(1).setEffectiveWeight(1).fadeIn(d).play()`。
    next.reset().setEffectiveTimeScale(rate).setEffectiveWeight(1).fadeIn(CROSS_FADE_S).play()
    current?.fadeOut(CROSS_FADE_S)
    current = next
    currentName = name
  }

  // 先播默认待机（clip 名缺失时什么也不做，交给 Pet.vue 的 resolveClip 兜）
  setClip(PET_MODEL_IDLE_CLIP)

  // ---- 5.5 叠加姿态层（眼神跟随 + 悬停反应，design D12）----
  // 按名字取件：取不到就是 null / 空数组，后面每一处都判空，静默降级。
  const neckNode: Object3D | null = model.getObjectByName(OVERLAY_NECK_NODE) ?? null
  const headNode: Object3D | null = model.getObjectByName(OVERLAY_HEAD_NODE) ?? null
  const earNodes: Object3D[] = OVERLAY_EAR_NODES.map((name) => model.getObjectByName(name) ?? null).filter(
    (node): node is Object3D => node !== null,
  )
  const tailNode: Object3D | null = model.getObjectByName(OVERLAY_TAIL_NODE) ?? null

  /** 眼神目标（归一化 −1..1）：setGaze 只写这里。 */
  let gazeTargetX = 0
  let gazeTargetY = 0
  /** 阻尼后的当前值：每帧向目标靠 k，而不是直接等于目标。 */
  let gazeCurX = 0
  let gazeCurY = 0
  /** 悬停目标 / 当前值（0 = 没悬停、1 = 悬停），同样带阻尼。 */
  let hoverTarget = 0
  let hoverCur = 0
  /** 摸头目标 / 当前值（0 = 没摸、1 = 摸头反应中），同样带阻尼。 */
  let pettedTarget = 0
  let pettedCur = 0
  /** 悬停摆动累计时间（毫秒）：鼠标停住不动时头/尾仍轻轻打量，而不是一静止就"死掉"。 */
  let swayMs = 0
  /** 摸头摆动累计时间（毫秒）：低头时脑袋蹭与尾慢摆共用（周期与悬停不同）。 */
  let pettedSwayMs = 0
  /** 摸头时耳朵轻抖的相位（毫秒，0–1000 循环）：与摆动周期解耦，避免相位在周期折返处跳变。 */
  let pettedFlutterMs = 0
  // 每帧复用的临时量：60fps 下每帧 new 几个对象没有意义，只会给 GC 添堵。
  const overlayEuler = new Euler(0, 0, 0, 'YXZ')
  const deltaQuat = new Quaternion()
  const parentWorldQuat = new Quaternion()
  const modelInvQuat = new Quaternion()
  const parentModelQuat = new Quaternion()
  const parentModelInvQuat = new Quaternion()

  /**
   * 把「模型空间」的旋转差 euler 叠到骨骼节点上（右乘在动画姿态之后）。
   *
   * 模型空间约定（glTF 右手系，猫脸朝 +Z）：+X = 屏幕右、+Y = 上、+Z = 鼻尖。
   * 骨骼本地 Y 轴沿骨方向，所以不能直接右乘：先求父骨在模型空间的朝向 P，
   * 再做共轭 P⁻¹·D·P 得到骨骼本地旋转差，最后左乘到节点四元数上。
   * 逐帧从 mixer 写回的绝对姿态重新算，不会累积漂移。
   */
  function rotateInModelSpace(node: Object3D, euler: Euler): void {
    const parent = node.parent
    if (parent === null) return
    deltaQuat.setFromEuler(euler)
    parent.updateWorldMatrix(true, false)
    parent.getWorldQuaternion(parentWorldQuat)
    modelInvQuat.copy(model.quaternion).invert()
    parentModelQuat.copy(modelInvQuat).multiply(parentWorldQuat)
    parentModelInvQuat.copy(parentModelQuat).invert()
    deltaQuat.multiply(parentModelQuat)
    deltaQuat.premultiply(parentModelInvQuat)
    node.quaternion.premultiply(deltaQuat)
  }

  /** 把输入夹到 [−1, 1]：光标落在画布外（画布比窗口小）时不该出现 2 倍以上的转头。 */
  function clampUnit(value: number): number {
    if (!Number.isFinite(value)) return 0
    if (value < -1) return -1
    if (value > 1) return 1
    return value
  }

  function setGaze(nx: number, ny: number): void {
    gazeTargetX = clampUnit(nx)
    gazeTargetY = clampUnit(ny)
  }

  function setHover(on: boolean): void {
    hoverTarget = on ? 1 : 0
  }

  function setPetted(on: boolean): void {
    pettedTarget = on ? 1 : 0
  }

  // ---- 走动转身（design D20）----
  /** 目标朝向（弧度，0 = 正面、±90° = 侧身朝右 / 左）；`setFacing` 只写这里。 */
  let facingTargetRad = 0
  /** 阻尼后的当前朝向（弧度，**不做模 360 归一化**：掉头时从后侧连续转过去，不倒退）。 */
  let facingCurRad = 0

  function setFacing(dir: 1 | -1 | 0): void {
    facingTargetRad = dir * PET_WALK_TURN_DEG * DEG_TO_RAD
  }

  /**
   * 把当前朝向阻尼推向目标并写到模型根节点（**整只猫一起转**，包括叠加层动的头/耳/尾）。
   *
   * 用最短角差 + `k = 1 − exp(−dt/τ)`（与眼神同一套阻尼，30/60fps 收敛一致）。
   * 180° 掉头时最短角差是 ±π 两个等价的解——固定取 +π（从后侧绕过去），
   * 不取 −π，否则猫会先转回正面「正脸对着你」再转成背面，像甩了一下头而不是掉头。
   */
  function applyFacing(dt: number): void {
    if (facingCurRad === facingTargetRad) return
    const k = 1 - Math.exp(-dt / (PET_WALK_TURN_TAU_MS / 1000))
    let delta = facingTargetRad - facingCurRad
    delta = ((((delta + Math.PI) % (Math.PI * 2)) + Math.PI * 2) % (Math.PI * 2)) - Math.PI
    if (delta <= -Math.PI + 1e-4) delta = Math.PI
    facingCurRad += delta * k
    if (Math.abs(facingTargetRad - facingCurRad) < 1e-4) facingCurRad = facingTargetRad
    model.rotation.y = baseRotationY + facingCurRad
  }

  /**
   * 把叠加姿态乘到节点上。**必须在 `mixer.update(dt)` 之后调**（见 frame）。
   *
   * 【为什么必须在之后】AnimationMixer 每帧把动画通道的**绝对**四元数写回 node.quaternion；
   * 我们在它之后乘一个 qDelta，下一帧它又写回基值 → 永远只叠加一次、不会累积漂移。
   * 反过来（先叠后 update）会被直接覆盖，等于没写。
   * 依赖一个前提：这三个节点在每个 clip 里都有通道（Head / EarL / EarR 在 ANIMATED_PARTS 里），
   * 所以每帧都会被写回基值。若哪天某个 clip 不再给它们打关键帧，叠加就会逐帧累积 —— 这时
   * 应当先记住节点进入叠加层之前的四元数，而不是继续往当前值上乘。
   *
   * 阻尼用 `k = 1 − exp(−dt/τ)`：τ 固定时 60fps（聚焦）与 30fps（失焦）的收敛时间一致，
   * 不会"聚焦时更跟手"。dt 已由 frame 夹到 PET_MODEL_MAX_DT_MS，休眠回来不会一步到位。
   */
  function applyOverlay(dt: number): void {
    if (neckNode === null && headNode === null && earNodes.length === 0 && tailNode === null) return

    const kGaze = 1 - Math.exp(-dt / (PET_GAZE_TAU_MS / 1000))
    gazeCurX += (gazeTargetX - gazeCurX) * kGaze
    gazeCurY += (gazeTargetY - gazeCurY) * kGaze
    const kHover = 1 - Math.exp(-dt / (PET_HOVER_TAU_MS / 1000))
    hoverCur += (hoverTarget - hoverCur) * kHover
    const kPetted = 1 - Math.exp(-dt / (PET_PETTED_TAU_MS / 1000))
    pettedCur += (pettedTarget - pettedCur) * kPetted
    // 摸头盖过悬停：点猫时鼠标必然在它身上（hovering=true），两层若各算各的，
    // 「悬停抬头 8° + 摸头低头 10°」会互相抵消成几乎看不出的 2°。
    const hoverEff = hoverCur * (1 - pettedCur)

    swayMs = (swayMs + dt * 1000) % PET_HOVER_SWAY_PERIOD_MS
    const sway = Math.sin((swayMs / PET_HOVER_SWAY_PERIOD_MS) * Math.PI * 2)
    pettedSwayMs = (pettedSwayMs + dt * 1000) % PET_PETTED_SWAY_PERIOD_MS
    const pettedSway = Math.sin((pettedSwayMs / PET_PETTED_SWAY_PERIOD_MS) * Math.PI * 2)
    pettedFlutterMs = (pettedFlutterMs + dt * 1000) % 1000
    const pettedFlutter = Math.sin((pettedFlutterMs / 1000) * Math.PI * 2 * PET_PETTED_EAR_FLUTTER_HZ)

    // 越摸越"沉浸"：摸头时压低眼神跟随，脑袋不再死盯光标，而是顺着蹭的节奏晃。
    const gazeEff = 1 - PET_PETTED_GAZE_DAMP * pettedCur
    const yaw = PET_GAZE_YAW_MAX_DEG * gazeCurX * gazeEff * DEG_TO_RAD
    // 模型空间绕 +X 正转 = 鼻尖朝下（glTF 右手系）。光标在画布下方（ny > 0）想低头 → 正转；
    // 光标在画布上方（ny < 0）抬头 → 负转，故 pitch 直接带 gazeCurY 的符号。
    const pitch = PET_GAZE_PITCH_MAX_DEG * gazeCurY * gazeEff * DEG_TO_RAD
    // 悬停时额外抬头 + 轻微歪头打量（roll）；与竖耳一起构成"注意到你了"的可见反应。
    const hoverPitch = -PET_HOVER_HEAD_PITCH_DEG * hoverEff * DEG_TO_RAD
    const hoverRoll = PET_HOVER_HEAD_ROLL_DEG * sway * hoverEff * DEG_TO_RAD
    // 摸头（design D17）：低头（模型空间绕 +X 正转 = 鼻尖朝下）+ 脑袋左右蹭（roll 慢摆）。
    const pettedPitch = PET_PETTED_HEAD_PITCH_DEG * pettedCur * DEG_TO_RAD
    const pettedRoll = PET_PETTED_HEAD_ROLL_DEG * pettedSway * pettedCur * DEG_TO_RAD

    const pitchAll = pitch + hoverPitch + pettedPitch
    const rollAll = hoverRoll + pettedRoll
    // 头颈联动：先让 neck 走 30%（顺序很重要：head 的共轭要拿到 neck 转动后的父骨朝向），
    // head 自己再走 70%，总角度与原来单转 head 基本一致，但弯曲分摊到两节更顺滑。
    if (neckNode !== null) {
      overlayEuler.set(pitchAll * NECK_FOLLOW_RATIO, yaw * NECK_FOLLOW_RATIO, rollAll * NECK_FOLLOW_RATIO, 'YXZ')
      rotateInModelSpace(neckNode, overlayEuler)
    }
    if (headNode !== null) {
      const headShare = 1 - NECK_FOLLOW_RATIO
      overlayEuler.set(pitchAll * headShare, yaw * headShare, rollAll * headShare, 'YXZ')
      rotateInModelSpace(headNode, overlayEuler)
    }
    if (earNodes.length > 0) {
      // 耳：跟着头转 0.35×yaw；模型空间绕 +X 正转 = 耳尖朝前上方（竖起来），负转 = 耳尖贴后（贴平）。
      // 悬停竖耳取正、摸头贴耳取负，各自乘自己的强度（悬停被摸头压掉，见 hoverEff）。
      // 悬停/摸头都**只动姿态不切 clip** —— 切 clip 会把 `waiting` 正播的 `tilt` 打断（spec 明确不许）。
      const earPitch =
        (PET_HOVER_EAR_DEG * hoverEff -
          PET_PETTED_EAR_DEG * pettedCur +
          PET_PETTED_EAR_FLUTTER_DEG * pettedFlutter * pettedCur) *
        DEG_TO_RAD
      overlayEuler.set(earPitch, yaw * EAR_FOLLOW_RATIO, 0, 'YXZ')
      for (const ear of earNodes) rotateInModelSpace(ear, overlayEuler)
    }
    if (tailNode !== null) {
      // 尾中段绕竖直轴（模型 +Y）左右轻摆；悬停是快摆、摸头是慢摆。只叠姿态，不切 clip。
      const tailY =
        (PET_HOVER_TAIL_WAG_DEG * sway * hoverEff + PET_PETTED_TAIL_WAG_DEG * pettedSway * pettedCur) * DEG_TO_RAD
      if (Math.abs(tailY) > 1e-5) {
        overlayEuler.set(0, tailY, 0, 'YXZ')
        rotateInModelSpace(tailNode, overlayEuler)
      }
    }
  }

  // ---- 6. 渲染循环 ----
  let focused = true
  let disposed = false
  let rafID = 0
  let lastRenderAt = 0

  function frame(now: number): void {
    if (disposed) return
    rafID = window.requestAnimationFrame(frame)
    // 隐藏时不渲染：多数引擎的 rAF 本就暂停，这条兜住其余引擎
    if (document.hidden) return
    const fps = focused ? PET_MODEL_FPS : PET_MODEL_IDLE_FPS
    // 阈值留 1ms 容差：60Hz 屏上 rAF 间隔是 16.67ms，硬卡 1000/60 会让 60fps 掉成 30fps
    if (now - lastRenderAt < 1000 / fps - 1) return
    // dt 夹到 PET_MODEL_MAX_DT_MS：休眠/隐藏后回来 dt 可能是几十秒，
    // 不夹会让 mixer 把动画直接推到结尾——表现为姿态瞬移。
    const dt = Math.min((now - lastRenderAt) / 1000, PET_MODEL_MAX_DT_MS / 1000)
    lastRenderAt = now
    mixer.update(dt)
    // 整只猫的朝向（侧身跑 / 转回正面）：先写根节点 rotation.y，让后面的叠加层拿到最新
    // 模型空间朝向做共轭（applyOverlay 会读 model.quaternion 去掉 facing 转角）。
    applyFacing(dt)
    // 叠加层必须紧跟 mixer.update：mixer 刚把基值写回，这里乘一次 qDelta（见 applyOverlay）
    applyOverlay(dt)
    renderer.render(scene, camera)
  }
  rafID = window.requestAnimationFrame(frame)

  // ---- 7. 句柄 ----
  function setFocused(next: boolean): void {
    focused = next
  }

  function dispose(): void {
    if (disposed) return
    disposed = true
    if (rafID !== 0) {
      window.cancelAnimationFrame(rafID)
      rafID = 0
    }
    mixer.stopAllAction()
    scene.traverse((node) => {
      if (!(node instanceof Mesh)) return
      node.geometry.dispose()
      const materials = Array.isArray(node.material) ? node.material : [node.material]
      for (const material of materials) material.dispose()
    })
    mixer.uncacheRoot(model)
    // forceContextLoss：光有 dispose() 不够——WebGL 上下文不会自动归还，
    // 来回切几次形象就会拿不到新上下文（症状是"切着切着就黑了"，且不报错）。
    renderer.dispose()
    renderer.forceContextLoss()
  }

  return { clips, setClip, setFocused, setGaze, setHover, setPetted, setFacing, dispose }
}

/**
 * 按 192:208 的容器比例算正交视锥（留 FIT_MARGIN 边距），并让内容居中。
 *
 * 【为什么是正交而不是透视】透视会让宠物在缩放（0.5–2.0）时形状发生变化，
 * 与 sprite / builtin 的平面观感不一致；正交下改 scale 只是等比放大。
 *
 * 【为什么在这里自动 fit，而不是在 Blender 里死抠尺寸】改模型不用改代码。
 */
function fitCamera(camera: OrthographicCamera, content: Box3): void {
  const center = content.getCenter(new Vector3())
  const size = content.getSize(new Vector3())
  // 退化输入（空场景/零尺寸）兜一个半径，避免投影矩阵出现 0 或 NaN
  const radius = Math.max(size.length(), 1)
  const distance = radius * 4

  // 机位：从内容中心沿 VIEW_DIR 退开。正交相机的距离不影响成像大小，只影响裁剪面。
  camera.position.copy(center).addScaledVector(VIEW_DIR, distance)
  camera.lookAt(center)
  camera.near = 0.01
  camera.far = distance * 4
  camera.updateProjectionMatrix()
  // lookAt 之后必须刷新世界矩阵：下面要用 matrixWorldInverse 把包围盒换到相机空间
  camera.updateMatrixWorld(true)

  // 俯视/侧视会改变"投影后的宽高"，所以在相机空间里重新量一次包围盒
  const viewBox = content.clone().applyMatrix4(camera.matrixWorldInverse)
  const viewCenter = viewBox.getCenter(new Vector3())
  const viewSize = viewBox.getSize(new Vector3())

  // 视锥宽高比锁定容器比例（192:208）：先满足高度，宽度不够反过来撑高
  const ratio = FRAME_W / FRAME_H
  const frustumH = Math.max(viewSize.y, viewSize.x / ratio) * FIT_MARGIN
  const frustumW = frustumH * ratio

  camera.left = viewCenter.x - frustumW / 2
  camera.right = viewCenter.x + frustumW / 2
  camera.top = viewCenter.y + frustumH / 2
  camera.bottom = viewCenter.y - frustumH / 2
  camera.updateProjectionMatrix()
}
