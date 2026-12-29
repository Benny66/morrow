<script lang="ts" setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { storeToRefs } from 'pinia'
import { useAppStore } from '../stores/app'
// v3 的绑定路径见 stores/app.ts 的说明。
import {
  ClearSitProfile,
  CheckForUpdates,
  Confirm,
  ExportDatabase,
  GetAISettings,
  GetAppInfo,
  GetAutostartEnabled,
  GetClipboardText,
  GetDataDir,
  GetDeferralState,
  GetMCPToken,
  GetPauseSettings,
  GetPauseState,
  GetPetImage,
  GetPetSettings,
  GetPresentationShortcut,
  GetReminderSettings,
  GetSitSettings,
  GetToggleWindowShortcut,
  GetUpdateState,
  ImportDatabase,
  ImportPetImage,
  ImportPetPack,
  ListPetPacks,
  OpenDataDir,
  OpenPrivacySettings,
  OpenUpdatePage,
  PreparePetImage,
  RequestCalendarAccess,
  RequestNotificationPermission,
  RequestFocusAccess,
  RequestScreenCapture,
  RotateMCPToken,
  SelectFile,
  SelectSaveFile,
  SendNotification,
  SetAISettings,
  SetAutostart,
  SetClipboardText,
  SetPauseSettings,
  SetPetSettings,
  SetPresentationShortcut,
  SetReminderSettings,
  SetSitProfileEnabled,
  SetSitSettings,
  SetToggleWindowShortcut,
  SetUpdateCheckEnabled,
  TestAIConnection,
} from '../../bindings/morrow/app.js'
import { Tone as SitToneEnum } from '../../bindings/morrow/internal/sit/models.js'
import { sitProfileStatusLabel } from '../lib/sit'
import { PET_COLS, PET_ROWS, PetCutState, PetKind } from '../lib/pet'
import { invoke, type AppError } from '../lib/invoke'
import { logError, logInfo, logWarn } from '../lib/log'

// 设置页：主题三档 + 数据目录/备份恢复 + 通知/自启/快捷键/MCP token。
// 演示三件事：响应式状态落盘、原生目录能力、绑定方法的组合调用（选路径 → 导出）。
const store = useAppStore()
const router = useRouter()
// 用 storeToRefs 建立真响应式，避免 ref(store.theme) 的断链快照。
const { theme, themeMode } = storeToRefs(store)

function onThemeChange(mode: '' | 'dark' | 'light') {
  store.setTheme(mode)
}

// 应用信息：版本/平台/路径。类型直接取自绑定返回值，避免手写镜像漂移。
type AppInfo = Awaited<ReturnType<typeof GetAppInfo>>
const info = ref<AppInfo | null>(null)

/** 更新状态：M1 只检查与提示，不下载安装。 */
type UpdateStateData = Awaited<ReturnType<typeof GetUpdateState>>
const updateState = ref<UpdateStateData | null>(null)
const updateAutoCheck = ref(true)
const updateChecking = ref(false)
const updateHint = ref('')
const actionError = ref<AppError | null>(null)
const exportHint = ref('')
// 导出默认包含应用画像；取消后副本不含应用与久坐明细，CheckIn 保留。
const exportIncludeSitProfile = ref(true)
const copyHint = ref('')
const notifyHint = ref('')
const autostartState = ref<'unknown' | 'enabled' | 'disabled'>('unknown')
const shortcutInput = ref('')
const shortcutHint = ref('')
const presentationShortcutInput = ref('')
const presentationShortcutSaved = ref('')
const presentationShortcutRegistered = ref(false)
const presentationShortcutHint = ref('')
const mcpTokenSet = ref(false)
const mcpHint = ref('')
const importHint = ref('')

// ---- AI 连接配置 ----
// 密钥走「写只写、读脱敏」：读取路径永远拿不到明文（见 ai.PublicSettings），
// 故输入框只用于"重新填写"，留空即保持原值不变。
type AIPublic = Awaited<ReturnType<typeof GetAISettings>>
const aiPublic = ref<AIPublic | null>(null)
const aiBaseURL = ref('')
const aiModel = ref('')
const aiAPIKey = ref('')
const aiHint = ref('')
const aiSaving = ref(false)
const aiTesting = ref(false)

// ---- 提醒行为 ----
// 用四个独立 ref 而不是一个可空对象：模板里 v-model 绑定到 `x.y` 时，
// x 为 null 会让 vue-tsc 直接报"可能为 null"，拆开就没有这个问题。
const quietStart = ref('22:00')
const quietEnd = ref('08:00')
const snoozeMinutes = ref(5)
const notifyEnabled = ref(true)
// 全屏强提醒：属于【提醒设置】（到点怎么提醒），不是宠物设置。
// 之所以不用 @change 立即保存：它与上面的静默时段/推迟分钟同属一组，
// 一起点「保存提醒与不被打断设置」提交，避免"改一半就已经生效"。
const strongAlertEnabled = ref(true)
// 001 契约扩展：先读写这三个字段，控件由后续切片加入。
// 若不随保存回传，Go 侧会收到零值，把用户已有的设置清零。
const presentationSuggestEnabled = ref(true)
const naturalPauseMaxSeconds = ref(60)
const naturalPauseSupported = ref(true)
const captureExclusionSupported = ref(false)
const presentationActive = ref(false)
const reminderHint = ref('')
const reminderSaving = ref(false)

// ---- 桌面宠物 ----
// 宠物包列表用绑定返回类型反推，不手写镜像（Go 侧字段一改这里立刻跟着变）。
type PetPack = NonNullable<Awaited<ReturnType<typeof ListPetPacks>>>[number]
const petPacks = ref<PetPack[]>([])
const petVisible = ref(true)
const petScale = ref(1)
const petPackID = ref('builtin')
const petHint = ref('')
const petImporting = ref(false)

/**
 * 形象缩略图（packID → data URI）。
 *
 * 内置形象没有素材文件，不进这张表（小满在模板里单独画一个小水滴，
 * 3D 猫走 pack.model_thumb_path 的静态 PNG，见 petModelThumbSrc）。
 * 缩略图与宠物窗口走同一个绑定（GetPetImage），不存在第二条取图通道。
 */
const petThumbs = ref<Record<string, string>>({})

// ---- 「用自己的图片」上传 ----
/** 隐藏的文件选择框（点卡片时代为触发）。 */
const petFileInput = ref<HTMLInputElement | null>(null)
/** 预览确认弹窗是否打开。 */
const petUploadOpen = ref(false)
/** 上传/落盘是否在途（防重复提交）。 */
const petUploadBusy = ref(false)
/** 用户给新形象起的名字（默认取文件名）。 */
const petUploadName = ref('')
/** 缩放后的原图 data URI（已裁到长边 ≤1024，避免 base64 过 IPC 卡死窗口）。 */
const petUploadSource = ref('')
/** 去白底后的图；空串表示没去背或去背不适用。 */
const petUploadCut = ref('')
/** 是否尝试自动去白底（默认开：绝大多数用户给的是白底/纯色底照片）。 */
const petRemoveBackground = ref(true)
/** 预览区当前显示哪一张：true = 去背后，false = 原图。 */
const petPreviewCut = ref(true)
/** 上传流程的提示/错误文案。 */
const petUploadError = ref('')
/** 去背结果状态（取值见 lib/pet 的 PetCutState）。 */
const petCutState = ref<string>('')

// ---- 久坐感知 ----
// 保留完整的 SitSettings 对象再改可写字段，避免把 profile_* 等未展示字段清零。
type SitSettings = Awaited<ReturnType<typeof GetSitSettings>>
const sitSettings = ref<SitSettings | null>(null)
const sitEnabled = ref(true)
const sitThreshold = ref(60)
const sitTone = ref<SitSettings['tone']>(SitToneEnum.ToneSassy)
const sitPlatformSupported = ref(true)
const sitProfileEnabled = ref(false)
const sitProfileStatus = ref('')
const sitHint = ref('')
const sitBusy = ref(false)
const sitProfileStatusText = computed(() =>
  sitProfileEnabled.value
    ? sitProfileStatusLabel(sitProfileStatus.value || 'no_data')
    : '基础模式',
)

// ---- 智能免打扰 ----
const idleEnabled = ref(true)
const lockEnabled = ref(true)
const meetingEnabled = ref(true)
const fullscreenEnabled = ref(false)
const idleMinutes = ref(5)
// 权限状态：只读回显；Windows/Linux 上 granted 恒 true 且 needsPermission 恒 false。
const screenGranted = ref(true)
const screenAsked = ref(false)
const platformNeedsPermission = ref(false)
// P1 敏感信号：专注与日历；默认关闭 + 显式开启 + 拒绝降级（ADR 0005）。
const focusEnabled = ref(false)
const focusGranted = ref(false)
const focusAsked = ref(false)
const focusSupported = ref(false)
// Denied 由后端算好：Granted=false && Asked=true && Supported=true 三条同时成立。
// 前端不再自己拼这三个布尔，避免语义漂移（见 pause/authorization.go）。
const focusDenied = ref(false)
const calendarEnabled = ref(false)
const calendarGranted = ref(false)
const calendarAsked = ref(false)
const calendarSupported = ref(false)
const calendarDenied = ref(false)
const pauseHint = ref('')
const pauseSaving = ref(false)
/**
 * 「刚在系统设置里授权完」的提示（US-25 的收尾）。
 *
 * 屏幕录制权限在部分 macOS 版本上要重启应用才真正生效；专注/日历通常即时生效。
 * 这里用「本次会话里从 false 变 true」判「是不是刚授权的」，只在那一刻提示一次，
 * 避免用户每次打开设置页都看到一句没头没尾的重启建议。
 */
const screenJustGranted = ref(false)
const focusJustGranted = ref(false)
const calendarJustGranted = ref(false)

/** 默认导出文件名：带日期，避免用户多次导出互相覆盖。 */
function defaultBackupName(): string {
  const d = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `backup-${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}.db`
}

// 导出数据库：先经系统「保存」对话框取路径（用户在那里确认覆盖），再交给后端导出。
// 两个绑定各自单一职责，前端按流程组合——比做一个「一步到位」的绑定更灵活。
async function exportDatabase() {
  actionError.value = null
  exportHint.value = ''
  try {
    const target = await invoke(() => SelectSaveFile('导出数据库', defaultBackupName()))
    if (!target) return // 用户取消
    await invoke(() => ExportDatabase(target, exportIncludeSitProfile.value))
    exportHint.value = exportIncludeSitProfile.value
      ? `已导出到 ${target}（含应用与久坐明细）`
      : `已导出到 ${target}（不含应用与久坐明细）`
    logInfo('数据库已导出', { target, include_sit_profile: exportIncludeSitProfile.value })
  } catch (e) {
    actionError.value = e as AppError
  }
}

// 恢复数据库：选备份文件 → 系统确认框二次确认 → 导入（失败后端自动回滚）。
// 恢复成功后页面状态仍是旧的，提示用户重启应用（见 design.md D6 的已知限制）。
async function importDatabase() {
  actionError.value = null
  importHint.value = ''
  try {
    const source = await invoke(() => SelectFile('选择备份文件'))
    if (!source) return // 用户取消
    const ok = await invoke(() => Confirm('恢复数据库', '将用所选备份替换当前数据库，确定继续吗？'))
    if (!ok) return
    await invoke(() => ImportDatabase(source))
    importHint.value = '已恢复，建议重启应用以加载新数据'
    logInfo('数据库已恢复', { source })
  } catch (e) {
    actionError.value = e as AppError
  }
}

// 剪贴板示范：把数据目录路径写进剪贴板（报障时让用户贴给别人）。
async function copyDataDir() {
  actionError.value = null
  copyHint.value = ''
  try {
    const dir = info.value?.data_dir ?? (await invoke(() => GetDataDir()))
    await invoke(() => SetClipboardText(dir))
    copyHint.value = '已复制'
    // 读回演练：剪贴板能力是成对的（写/读），读回失败说明平台侧异常。
    const back = await invoke(() => GetClipboardText())
    if (back !== dir) logError('剪贴板读回不一致', { expected: dir, got: back })
  } catch (e) {
    actionError.value = e as AppError
  }
}

// 系统通知：先请求授权（首次会弹系统授权框），再发测试通知。
async function requestNotifyPermission() {
  actionError.value = null
  notifyHint.value = ''
  try {
    const granted = await invoke(() => RequestNotificationPermission())
    notifyHint.value = granted ? '已授权' : '未授权'
  } catch (e) {
    actionError.value = e as AppError
  }
}

async function sendTestNotification() {
  actionError.value = null
  notifyHint.value = ''
  try {
    await invoke(() => SendNotification('测试通知', `来自 ${new Date().toLocaleTimeString()}`))
    notifyHint.value = '已发送'
  } catch (e) {
    actionError.value = e as AppError
  }
}

// 开机自启：状态查系统真实注册（macOS dev 态会报平台错误，如实展示）。
async function toggleAutostart() {
  actionError.value = null
  try {
    const enable = autostartState.value !== 'enabled'
    await invoke(() => SetAutostart(enable))
    await refreshAutostart()
  } catch (e) {
    actionError.value = e as AppError
  }
}

async function refreshAutostart() {
  try {
    autostartState.value = (await invoke(() => GetAutostartEnabled())) ? 'enabled' : 'disabled'
  } catch (e) {
    autostartState.value = 'unknown'
    actionError.value = e as AppError
  }
}

// 全局快捷键：输入 v3 accelerator 语法（如 CmdOrCtrl+Shift+Space），空 = 关闭。
// 注册失败（被其他应用占用）后端返回错误且保持原快捷键。
async function saveShortcut() {
  actionError.value = null
  shortcutHint.value = ''
  try {
    await invoke(() => SetToggleWindowShortcut(shortcutInput.value.trim()))
    shortcutHint.value = shortcutInput.value.trim() ? '已保存并生效' : '已关闭'
    logInfo('全局快捷键已更新', { accelerator: shortcutInput.value.trim() })
  } catch (e) {
    actionError.value = e as AppError
  }
}

/** 演示模式快捷键：独立于「唤起主窗」；注册失败不落盘，状态如实回显。 */
async function savePresentationShortcut() {
  actionError.value = null
  presentationShortcutHint.value = ''
  try {
    await invoke(() => SetPresentationShortcut(presentationShortcutInput.value.trim()))
    const sc = await invoke(() => GetPresentationShortcut())
    presentationShortcutInput.value = sc.accelerator
    presentationShortcutSaved.value = sc.accelerator
    presentationShortcutRegistered.value = sc.registered
    presentationShortcutHint.value = !sc.accelerator
      ? '已关闭'
      : sc.registered
        ? '已保存并生效'
        : '已保存，但当前未生效（可能被占用）'
  } catch (e) {
    actionError.value = e as AppError
  }
}

/** 已保存的演示快捷键是否处于生效状态；输入框里未保存的编辑不算。 */
function presentationShortcutStatusText(): string {
  if (!presentationShortcutSaved.value) return '未启用'
  return presentationShortcutRegistered.value ? '已生效' : '已配置但未生效（可能被占用）'
}

// MCP token：只生成/落盘，运行中的 MCP 服务在重启后启用鉴权（dev-mcp 场景）。
async function rotateMcpToken() {
  actionError.value = null
  mcpHint.value = ''
  try {
    await invoke(() => RotateMCPToken())
    mcpTokenSet.value = true
    mcpHint.value = '已生成，重启后生效'
  } catch (e) {
    actionError.value = e as AppError
  }
}

// 数据目录：数据库/配置/日志同目录。出问题时用户能自己把日志捞出来。
async function openDataDir() {
  actionError.value = null
  try {
    await invoke(() => OpenDataDir())
  } catch (e) {
    actionError.value = e as AppError
  }
}

// ---- AI 连接配置 ----
// 密钥是「写只写、读脱敏」：读取路径永远拿不到明文（见 ai.PublicSettings），
// 故输入框只用于重新填写，留空即保持原值不变（见 config.SaveAISettings）。

/** 读取 AI 配置并回显（密钥回显为脱敏串，输入框留空）。 */
async function refreshAISettings() {
  try {
    aiPublic.value = await invoke(() => GetAISettings(), 'GetAISettings')
    aiBaseURL.value = aiPublic.value?.base_url ?? ''
    aiModel.value = aiPublic.value?.model ?? ''
    aiAPIKey.value = ''
  } catch (e) {
    actionError.value = e as AppError
  }
}

/** 保存 AI 配置。 */
async function saveAISettings() {
  actionError.value = null
  aiHint.value = ''
  aiSaving.value = true
  try {
    await invoke(
      () => SetAISettings(aiBaseURL.value.trim(), aiModel.value.trim(), aiAPIKey.value.trim()),
      'SetAISettings',
    )
    aiHint.value = '已保存'
    logInfo('AI 配置已保存', { model: aiModel.value.trim() })
    await refreshAISettings()
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    aiSaving.value = false
  }
}

/** 测试连接：先落盘再试连，避免"测的是旧配置"这种误导。 */
async function testAIConnection() {
  actionError.value = null
  aiHint.value = ''
  aiTesting.value = true
  try {
    await invoke(
      () => SetAISettings(aiBaseURL.value.trim(), aiModel.value.trim(), aiAPIKey.value.trim()),
      'SetAISettings',
    )
    aiHint.value = await invoke(() => TestAIConnection(), 'TestAIConnection')
    await refreshAISettings()
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    aiTesting.value = false
  }
}

// ---- 提醒行为 ----

/** 读取提醒行为设置。 */
async function refreshReminderSettings() {
  try {
    const current = await invoke(() => GetReminderSettings(), 'GetReminderSettings')
    quietStart.value = current.quiet_start
    quietEnd.value = current.quiet_end
    snoozeMinutes.value = current.snooze_minutes
    notifyEnabled.value = current.notify_enabled
    strongAlertEnabled.value = current.strong_alert_enabled
    presentationSuggestEnabled.value = current.presentation_suggest_enabled
    // UI 只有「关闭 / 30 / 60」三档；enabled=false 统一映射到关闭。
    naturalPauseMaxSeconds.value = current.natural_pause_enabled
      ? current.natural_pause_max_seconds
      : 0
  } catch (e) {
    actionError.value = e as AppError
  }
}

/** 读取演示模式的平台能力；读不到时按不支持展示，避免给出错误承诺。 */
/** 读取演示模式/捕获排除/顺延的平台状态；一项失败不拖累另一项。 */
async function refreshUninterruptedState() {
  try {
    const state = await invoke(() => GetPauseState(), 'GetPauseState')
    captureExclusionSupported.value = state.capture_exclusion_supported
    presentationActive.value = state.presentation_active
  } catch (e) {
    captureExclusionSupported.value = false
    logWarn('读取演示模式状态失败', { err: String(e) })
  }
  try {
    const deferral = await invoke(() => GetDeferralState(), 'GetDeferralState')
    naturalPauseSupported.value = deferral.supported
  } catch (e) {
    naturalPauseSupported.value = false
    logWarn('读取顺延平台状态失败', { err: String(e) })
  }
}

/** 保存提醒行为与不被打断设置（静默时段格式由后端校验）。 */
async function saveReminderSettings() {
  actionError.value = null
  reminderHint.value = ''
  reminderSaving.value = true
  try {
    await invoke(
      () =>
        SetReminderSettings({
          quiet_start: quietStart.value.trim(),
          quiet_end: quietEnd.value.trim(),
          snooze_minutes: snoozeMinutes.value,
          notify_enabled: notifyEnabled.value,
          strong_alert_enabled: strongAlertEnabled.value,
          presentation_suggest_enabled: presentationSuggestEnabled.value,
          natural_pause_enabled: naturalPauseMaxSeconds.value > 0,
          natural_pause_max_seconds: naturalPauseMaxSeconds.value,
        }),
      'SetReminderSettings',
    )
    reminderHint.value = '已保存并生效'
    await refreshReminderSettings()
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    reminderSaving.value = false
  }
}

// ---- 桌面宠物 ----

/**
 * 读取宠物设置与可用素材包。
 *
 * 两个调用分开写：素材包列表可能因为用户刚删了目录而失败，但那不该让
 * 开关/缩放也回显不出来（设置页的半边表格比整页空白有用）。
 */
async function refreshPet() {
  try {
    const current = await invoke(() => GetPetSettings(), 'GetPetSettings')
    petVisible.value = current.pet_visible
    petScale.value = current.pet_scale
    petPackID.value = current.pet_pack_id
  } catch (e) {
    actionError.value = e as AppError
  }
  try {
    petPacks.value = (await invoke(() => ListPetPacks(), 'ListPetPacks')) ?? []
    void refreshPetThumbs()
  } catch (e) {
    petPacks.value = []
    actionError.value = e as AppError
  }
}

/**
 * 保存宠物设置并把结果回显。
 *
 * 后端在保存后【立即】作用到窗口（开关决定显隐、缩放决定窗口尺寸），
 * 故这里不需要再调一次 ShowPet/HidePet。
 */
async function savePetSettings() {
  actionError.value = null
  petHint.value = ''
  try {
    const message = await invoke(
      () =>
        SetPetSettings({
          pet_visible: petVisible.value,
          pet_scale: petScale.value,
          pet_pack_id: petPackID.value,
        }),
      'SetPetSettings',
    )
    petHint.value = message || '已保存'
    logInfo('宠物设置已保存', {
      visible: petVisible.value,
      scale: petScale.value,
      pack: petPackID.value,
    })
  } catch (e) {
    actionError.value = e as AppError
  }
}

/**
 * 导入宠物包：选文件 → 后端复制进数据目录 → 刷新列表并切到新包。
 *
 * 返回 null 表示用户在选择框里取消了，此时安静返回（不是错误）。
 */
async function importPetPack() {
  actionError.value = null
  petHint.value = ''
  petImporting.value = true
  try {
    const pack = await invoke(() => ImportPetPack(), 'ImportPetPack')
    if (!pack) return
    petPacks.value = (await invoke(() => ListPetPacks(), 'ListPetPacks')) ?? []
    petPackID.value = pack.id
    await savePetSettings()
    petHint.value = `已导入：${pack.name}`
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    petImporting.value = false
  }
}

// ---- 用自己的图片做一个形象 ----

/**
 * 上传图在【传输前】的缩放长边上限。
 *
 * 这一步只是为了压住 IPC 体积：手机原图 3000×4000 的 base64 有几十 MB，
 * 会把窗口卡死。真正的归一化（尺寸 + 去背）在 Go 侧做一次（`PreparePetImage`），
 * 拖放那条路没有前端参与也必须能走通——这里不是第二套规则。
 */
const PET_UPLOAD_MAX_EDGE = 1024

/** 点击「用自己的图片」：转去触发隐藏的文件框。 */
function openPetUpload(): void {
  petUploadError.value = ''
  petFileInput.value?.click()
}

/**
 * 用户选完文件：前端只做"缩到能过 IPC"，随后交给 Go 归一化。
 */
async function onPetFileChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  // 清空 value：否则连续选同一个文件不会再触发 change。
  input.value = ''
  if (!file) return

  petUploadError.value = ''
  try {
    const source = await preparePetImage(file)
    petUploadSource.value = source
    petUploadCut.value = ''
    petUploadName.value = file.name.replace(/\.[^.]+$/, '').slice(0, 24)
    petPreviewCut.value = false
    petRemoveBackground.value = true
    petUploadOpen.value = true
    await applyBackgroundRemoval()
  } catch (e) {
    petUploadError.value = e instanceof Error ? e.message : '这张图读不出来，换一张试试'
    logWarn('读取上传的宠物图片失败', { err: String(e) })
  }
}

/** 把用户选的文件读成缩放后的 PNG data URI。 */
async function preparePetImage(file: File): Promise<string> {
  if (!/^image\/(png|jpeg)$/i.test(file.type)) {
    throw new Error('只支持 PNG / JPEG（HEIC 请先转成 JPEG）')
  }
  // createImageBitmap 解码失败会 reject：这一步同时挡住了"扩展名对、内容坏"的文件。
  const bitmap = await createImageBitmap(file)
  const longest = Math.max(bitmap.width, bitmap.height)
  const ratio = longest > PET_UPLOAD_MAX_EDGE ? PET_UPLOAD_MAX_EDGE / longest : 1
  const width = Math.max(1, Math.round(bitmap.width * ratio))
  const height = Math.max(1, Math.round(bitmap.height * ratio))

  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) {
    throw new Error('当前环境无法处理图片')
  }
  ctx.drawImage(bitmap, 0, 0, width, height)
  bitmap.close()
  return canvas.toDataURL('image/png')
}

/**
 * 让 Go 侧做归一化（缩放 + 去纯色底），并按下发结果更新预览。
 *
 * 【为什么不在前端算】同一个处理有两个入口：设置页上传与"把图拖到宠物身上"。
 * 后者只有磁盘路径、没有 canvas，写在 JS 里就得再写一遍 Go 实现；
 * 两套泛洪迟早会给出不同的边缘，而这类差异不报错、只是"看起来怪"。
 */
async function applyBackgroundRemoval(): Promise<void> {
  if (!petUploadSource.value) return
  petUploadBusy.value = true
  petUploadError.value = ''
  try {
    const preview = await invoke(
      () => PreparePetImage(petUploadSource.value),
      'PreparePetImage',
    )
    // 归一化后的原图同时替换本地那份：Go 已经缩到长边上限，落盘用它即可。
    if (preview.original) {
      petUploadSource.value = preview.original
    }
    petUploadCut.value = preview.cut ?? ''
    petCutState.value = preview.state
    petPreviewCut.value = Boolean(preview.cut)
    if (preview.state === PetCutState.AlreadyTransparent) {
      petUploadError.value = '这张图本来就有透明背景，不用再去底。'
    } else if (preview.state === PetCutState.NotFlat) {
      // 如实说，不假装成功：带背景的矩形图贴到桌面上就是一块"照片砖"。
      petUploadError.value =
        '这张图的背景不是纯色，自动去底帮不上忙。可以直接用原图，或换一张纯色背景 / 透明背景的图。'
    }
  } catch (e) {
    petUploadError.value = e instanceof Error ? e.message : '图片处理失败，换一张试试'
    logWarn('宠物图片归一化失败', { err: String(e) })
  } finally {
    petUploadBusy.value = false
  }
}

/** 切换「去白底」开关：关掉就回到原图。 */
function onPetCutToggle(value: string | number | boolean): void {
  const enabled = Boolean(value)
  if (!enabled) {
    petPreviewCut.value = false
    return
  }
  if (petUploadCut.value) {
    petPreviewCut.value = true
    return
  }
  void applyBackgroundRemoval()
}

/** 预览区当前显示的图。 */
const petPreviewSrc = computed(() =>
  petPreviewCut.value && petUploadCut.value ? petUploadCut.value : petUploadSource.value,
)

/** 确认使用这张图：落盘成新形象并立即切过去。 */
async function confirmPetUpload(): Promise<void> {
  const payload = petPreviewSrc.value
  if (!payload) return
  petUploadBusy.value = true
  petUploadError.value = ''
  try {
    const pack = await invoke(
      () => ImportPetImage(payload, petUploadName.value.trim() || '我的宠物'),
      'ImportPetImage',
    )
    if (!pack) {
      petUploadError.value = '创建失败，请重试'
      return
    }
    await refreshPet()
    petPackID.value = pack.id
    await savePetSettings()
    petUploadOpen.value = false
    petHint.value = `已换成：${pack.name}`
    logInfo('宠物形象已创建', { pack: pack.id, cut: petPreviewCut.value })
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    petUploadBusy.value = false
  }
}

/** 点卡片切换形象（和下拉框同一条保存路径）。 */
async function choosePetPack(id: string): Promise<void> {
  if (petPackID.value === id) return
  petPackID.value = id
  await savePetSettings()
}

/**
 * 拉取每个形象的缩略图。
 *
 * 失败只留空（卡片显示占位）：缩略图取不到不该让整面墙消失。
 * 图集形态取回的是整张 1536×1872 的图集，模板里用 background-position 只露第一帧。
 */
async function refreshPetThumbs(): Promise<void> {
  const next: Record<string, string> = {}
  for (const pack of petPacks.value) {
    // 内置形象没有素材图（小满是 SVG，3D 猫是 GLB + 静态缩略图）：
    // 对它们调 GetPetImage 必然报错，只会白刷两条错误日志。
    if (pack.kind === PetKind.Builtin || pack.kind === PetKind.Model) continue
    try {
      next[pack.id] = await invoke(() => GetPetImage(pack.id, 'idle'), 'GetPetImage')
    } catch (e) {
      logWarn('读取宠物缩略图失败', { pack: pack.id, err: String(e) })
    }
  }
  petThumbs.value = next
}

/** 缩略图卡片的背景样式（图集只露第一帧，单图按 contain 居中）。 */
function petThumbStyle(pack: PetPack): Record<string, string> {
  const uri = petThumbs.value[pack.id]
  if (!uri) return {}
  if (pack.kind === PetKind.Sprite) {
    return {
      backgroundImage: `url(${uri})`,
      backgroundSize: `${PET_COLS * 100}% ${PET_ROWS * 100}%`,
      backgroundPosition: '0 0',
    }
  }
  return {
    backgroundImage: `url(${uri})`,
    backgroundSize: 'contain',
    backgroundPosition: 'center bottom',
    backgroundRepeat: 'no-repeat',
  }
}

/**
 * 3D 模型包的缩略图地址（静态 PNG，见 design.md D12）。
 *
 * 【为什么用 <img> 而不是 background，也不是 three 截帧】卡片墙一次渲染多张卡，
 * 为每张卡建一个 WebGL 上下文既重，又要在这里再管一遍上下文生命周期；
 * 缩略图是 Blender 离线渲好的透明底静帧，一个 <img> 就够。
 * 路径由 Go 侧下发（pack.model_thumb_path），这里只按 baseURI 解析、不自己拼字符串；
 * 没有路径或加载失败时返回空串，卡片退回占位（名称照旧显示）。
 */
const petModelThumbFailed = ref<Record<string, boolean>>({})

function petModelThumbSrc(pack: PetPack): string {
  const path = pack.model_thumb_path ?? ''
  if (!path) return ''
  if (petModelThumbFailed.value[pack.id]) return ''
  return new URL(path, document.baseURI).href
}

/** 缩略图加载失败（文件缺失/损坏）：改显占位，避免卡片上留一个碎图图标。 */
function onPetModelThumbError(pack: PetPack): void {
  petModelThumbFailed.value = { ...petModelThumbFailed.value, [pack.id]: true }
  logWarn('读取 3D 形象缩略图失败', { pack: pack.id, path: pack.model_thumb_path ?? '' })
}

// ---- 智能免打扰 ----

/** 读取智能免打扰设置与屏幕录制权限状态。 */
async function refreshPauseSettings() {
  try {
    const current = await invoke(() => GetPauseSettings(), 'GetPauseSettings')
    // 依次对比「上一次」与「这一次」的授权状态，标记「刚授权」用于重启提示。
    // 放在赋值之前：赋值之后就看不到旧值了。
    if (!screenGranted.value && current.screen_recording_granted) {
      screenJustGranted.value = true
    }
    if (!focusGranted.value && current.focus_granted) {
      focusJustGranted.value = true
    }
    if (!calendarGranted.value && current.calendar_granted) {
      calendarJustGranted.value = true
    }
    idleEnabled.value = current.idle_enabled
    lockEnabled.value = current.lock_enabled
    meetingEnabled.value = current.meeting_enabled
    fullscreenEnabled.value = current.fullscreen_enabled
    focusEnabled.value = current.focus_enabled
    calendarEnabled.value = current.calendar_enabled
    idleMinutes.value = current.idle_minutes
    screenGranted.value = current.screen_recording_granted
    screenAsked.value = current.screen_recording_asked
    platformNeedsPermission.value = current.platform_needs_permission
    focusGranted.value = current.focus_granted
    focusAsked.value = current.focus_asked
    focusSupported.value = current.focus_supported
    focusDenied.value = current.focus_denied
    calendarGranted.value = current.calendar_granted
    calendarAsked.value = current.calendar_asked
    calendarSupported.value = current.calendar_supported
    calendarDenied.value = current.calendar_denied
  } catch (e) {
    actionError.value = e as AppError
  }
}

// ---- 权限直达系统设置 ----

/** 三个可直达的隐私面板（与 internal/systemprefs.Pane 的字符串取值一致）。 */
type PrivacyPane = 'screen_recording' | 'focus' | 'calendar'

/** 深链失败时的文字兜底路径（与「去系统设置」按钮成对出现）。 */
function privacyFallback(pane: PrivacyPane): string {
  const name = pane === 'screen_recording' ? '屏幕录制' : pane === 'focus' ? '专注' : '日历'
  return `无法自动打开系统设置，请手动进入 系统设置 → 隐私与安全 → ${name}`
}

/**
 * 「去系统设置」按钮。
 *
 * 【按状态分两步】macOS 的隐私面板里，应用只有至少调用过一次申请 API 才会出现。
 * 所以：从未问过 → 先走一次说明窗 + 系统弹窗（让 Morrow 出现在列表里）；
 * 问过（被拒）→ 直接打开对应面板。这样不会出现「系统弹窗和设置页同时出来」。
 */
async function gotoSystemSettings(pane: PrivacyPane): Promise<void> {
  actionError.value = null
  pauseHint.value = ''
  try {
    // 第一步：从未问过 → 只走申请，不跳设置页。
    if (pane === 'screen_recording' && !screenAsked.value) {
      await invoke(() => RequestScreenCapture(), 'RequestScreenCapture')
      await refreshPauseSettings()
      return
    }
    if (pane === 'focus' && !focusAsked.value) {
      await invoke(() => RequestFocusAccess(), 'RequestFocusAccess')
      await refreshPauseSettings()
      return
    }
    if (pane === 'calendar' && !calendarAsked.value) {
      await invoke(() => RequestCalendarAccess(), 'RequestCalendarAccess')
      await refreshPauseSettings()
      return
    }
    // 第二步：问过 → 直接跳面板。
    await invoke(() => OpenPrivacySettings(pane), 'OpenPrivacySettings')
  } catch {
    // 深链失败（老系统/被策略禁用）：给文字路径，用户不会卡在无反应上。
    pauseHint.value = privacyFallback(pane)
  }
}

/**
 * 从系统设置切回本应用时刷新一次权限状态。
 *
 * 【为什么用 window focus 而不是定时轮询】用户去系统设置授权完，回来第一件事
 * 就是切窗口；此刻刷新一次即可，没必要在设置页常驻一个定时器白烧电。
 * 「刚授权」的提示由 refreshPauseSettings 里的前后对比置位。
 */
function onWindowFocus(): void {
  void refreshPauseSettings()
  void refreshUninterruptedState()
}

/**
 * 保存智能免打扰设置。
 *
 * 【如果用户勾了 fullscreen 但还没权限，先触发一次申请流程】这是 ADR 0005 说的
 * 「显式开启并授权」的落地：只有用户点过开关才弹窗，而不是首次启动就冲上来问。
 * 保存本身与申请分开走：申请被拒也不阻止保存——config 里 flag=true + 未授权，
 * pause 层的 FullscreenDetector 会自动降级（不暂停），下次页面刷新会看到
 * 「未授予」的提示。
 */
async function savePauseSettings() {
  actionError.value = null
  pauseHint.value = ''
  pauseSaving.value = true
  try {
    // 顺序：申请 → 保存 → 回读。反过来的话，用户拒了权限也已经落库了，
    // UI 会短暂显示「已开启」然后又退回「未授予」。
    //
    // 【hint 累加而不是独占】用户可能同时勾了 3 个 P1 敏感权限，一次拒绝
    // 就应该看到全部三项的降级提示；独占会让用户以为「只有一路出问题」，
    // 保存后才发现另外两路也降级了。
    const failed: string[] = []
    if (fullscreenEnabled.value && platformNeedsPermission.value && !screenGranted.value) {
      const granted = await invoke(() => RequestScreenCapture(), 'RequestScreenCapture')
      if (!granted) failed.push('全屏')
    }
    if (focusEnabled.value && focusSupported.value && !focusGranted.value) {
      const granted = await invoke(() => RequestFocusAccess(), 'RequestFocusAccess')
      if (!granted) failed.push('专注')
    }
    if (calendarEnabled.value && calendarSupported.value && !calendarGranted.value) {
      const granted = await invoke(() => RequestCalendarAccess(), 'RequestCalendarAccess')
      if (!granted) failed.push('日历')
    }
    const message = await invoke(
      () =>
        SetPauseSettings({
          idle_enabled: idleEnabled.value,
          lock_enabled: lockEnabled.value,
          meeting_enabled: meetingEnabled.value,
          fullscreen_enabled: fullscreenEnabled.value,
          focus_enabled: focusEnabled.value,
          calendar_enabled: calendarEnabled.value,
          idle_minutes: idleMinutes.value,
          screen_recording_granted: screenGranted.value,
          screen_recording_asked: screenAsked.value,
          platform_needs_permission: platformNeedsPermission.value,
          focus_granted: focusGranted.value,
          focus_asked: focusAsked.value,
          focus_supported: focusSupported.value,
          focus_denied: focusDenied.value,
          calendar_granted: calendarGranted.value,
          calendar_asked: calendarAsked.value,
          calendar_supported: calendarSupported.value,
          calendar_denied: calendarDenied.value,
        }),
      'SetPauseSettings',
    )
    if (failed.length > 0) {
      pauseHint.value = `未获得【${failed.join(' / ')}】权限，对应信号会静默降级；其余开关已保存`
    } else {
      pauseHint.value = message || '已保存'
    }
    await refreshPauseSettings()
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    pauseSaving.value = false
  }
}

// ---- 久坐感知 ----

async function refreshSitSettings(): Promise<void> {
  try {
    const current = await invoke(() => GetSitSettings(), 'GetSitSettings')
    sitSettings.value = current
    sitEnabled.value = current.enabled
    sitThreshold.value = current.threshold_minutes
    sitTone.value = current.tone
    sitPlatformSupported.value = current.platform_supported
    sitProfileEnabled.value = current.profile_enabled
    sitProfileStatus.value = current.profile_status
  } catch (e) {
    actionError.value = e as AppError
  }
}

async function onSitProfileToggle(enabled: boolean): Promise<void> {
  if (sitBusy.value) {
    sitProfileEnabled.value = !enabled
    return
  }
  sitBusy.value = true
  sitHint.value = ''
  try {
    if (enabled) {
      await invoke(() => SetSitProfileEnabled(true, false), 'SetSitProfileEnabled')
      sitHint.value = '应用画像已开启'
    } else {
      let deleteHistory = false
      try {
        await ElMessageBox.confirm('关闭后立即停止记录。历史记录怎么处理？', '关闭应用画像', {
          confirmButtonText: '保留历史',
          cancelButtonText: '同时删除',
          distinguishCancelAndClose: true,
          type: 'warning',
        })
      } catch (action) {
        if (action === 'cancel') {
          deleteHistory = true
        } else {
          sitProfileEnabled.value = true
          return
        }
      }
      await invoke(
        () => SetSitProfileEnabled(false, deleteHistory),
        'SetSitProfileEnabled',
      )
      sitHint.value = deleteHistory ? '已关闭并删除应用画像历史' : '已关闭，历史保留'
    }
    await refreshSitSettings()
  } catch (e) {
    actionError.value = e as AppError
    await refreshSitSettings()
  } finally {
    sitBusy.value = false
  }
}

async function saveSitSettings(): Promise<void> {
  if (sitBusy.value) return
  if (!sitSettings.value) {
    await refreshSitSettings()
  }
  const current = sitSettings.value
  if (!current) return
  sitBusy.value = true
  sitHint.value = ''
  try {
    const next = {
      ...current,
      enabled: sitEnabled.value,
      threshold_minutes: sitThreshold.value,
      tone: sitTone.value,
    }
    await invoke(() => SetSitSettings(next), 'SetSitSettings')
    sitSettings.value = next
    sitHint.value = '已保存并生效'
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    sitBusy.value = false
  }
}

async function clearSitProfileData(): Promise<void> {
  if (sitBusy.value) return
  sitHint.value = ''
  try {
    const ok = await invoke(
      () =>
        Confirm(
          '清空应用与久坐数据',
          '会删除应用会话、类别纠正、久坐会话、休息与宠物发言；已计入目标的打卡记录与连续天数保留。确定吗？',
        ),
      'Confirm',
    )
    if (!ok) return
    sitBusy.value = true
    await invoke(() => ClearSitProfile(), 'ClearSitProfile')
    sitHint.value = '已清空应用与久坐数据；画像开启时会继续记录新数据，打卡记录保留'
    await refreshSitSettings()
  } catch (e) {
    actionError.value = e as AppError
  } finally {
    sitBusy.value = false
  }
}

function openSitPage(): void {
  void router.push('/sit')
}

// 双保险：AppInfo 已含数据目录，若它整条拿不到（极端情况），退回单独查。
// 顺带拉起各设置项的初始状态。
// ---- 更新检查（M1：只检查与提示） ----

async function refreshUpdateState(): Promise<void> {
  try {
    const state = await invoke(() => GetUpdateState())
    updateState.value = state
    updateAutoCheck.value = state.auto_check
  } catch (e) {
    logWarn('读取更新状态失败', { err: String(e) })
  }
}

async function checkUpdates(): Promise<void> {
  updateChecking.value = true
  updateHint.value = ''
  try {
    const state = await invoke(() => CheckForUpdates())
    updateState.value = state
    updateHint.value = state.available ? `发现新版本 v${state.latest}` : '已是最新版本'
  } catch (e) {
    updateHint.value = (e as AppError).message || '检查更新失败'
  } finally {
    updateChecking.value = false
  }
}

async function onUpdateAutoChange(value: string | number | boolean): Promise<void> {
  const enabled = value === true
  try {
    await invoke(() => SetUpdateCheckEnabled(enabled))
    updateAutoCheck.value = enabled
    updateHint.value = enabled ? '已开启自动检查' : '已关闭自动检查'
  } catch (e) {
    updateAutoCheck.value = !enabled
    updateHint.value = (e as AppError).message || '保存失败'
  }
}

function openUpdatePage(): void {
  invoke(() => OpenUpdatePage()).catch((e) => {
    logWarn('打开更新页面失败', e)
  })
}

onMounted(async () => {
  try {
    info.value = await invoke(() => GetAppInfo())
  } catch (e) {
    actionError.value = e as AppError
    try {
      info.value = { data_dir: await invoke(() => GetDataDir()) } as AppInfo
    } catch {
      // 两次都失败：错误已记录，界面展示占位即可
    }
  }
  await refreshUpdateState()
  try {
    shortcutInput.value = await invoke(() => GetToggleWindowShortcut())
  } catch {
    // 快捷键状态拿不到不影响页面其余部分
  }
  try {
    const sc = await invoke(() => GetPresentationShortcut())
    presentationShortcutInput.value = sc.accelerator
    presentationShortcutSaved.value = sc.accelerator
    presentationShortcutRegistered.value = sc.registered
  } catch {
    // 同上
  }
  try {
    mcpTokenSet.value = (await invoke(() => GetMCPToken())) !== ''
  } catch {
    // 同上
  }
  await refreshAutostart()
  await refreshAISettings()
  await refreshReminderSettings()
  await refreshUninterruptedState()
  await refreshPet()
  await refreshPauseSettings()
  await refreshSitSettings()
  // 从系统设置切回来时刷新权限状态（见 onWindowFocus 的说明）。
  window.addEventListener('focus', onWindowFocus)
})

onUnmounted(() => {
  window.removeEventListener('focus', onWindowFocus)
})
</script>

<template>
  <section class="page">
    <h1 class="page__title">设置</h1>

    <div class="setting">
      <span class="setting__label">主题</span>
      <button
        class="setting__btn"
        :class="{ 'setting__btn--active': themeMode === '' }"
        @click="onThemeChange('')"
      >
        跟随系统
      </button>
      <button
        class="setting__btn"
        :class="{ 'setting__btn--active': theme === 'light' && themeMode !== '' }"
        @click="onThemeChange('light')"
      >
        亮色
      </button>
      <button
        class="setting__btn"
        :class="{ 'setting__btn--active': theme === 'dark' && themeMode !== '' }"
        @click="onThemeChange('dark')"
      >
        暗色
      </button>
    </div>

    <div class="setting">
      <span class="setting__label">数据目录</span>
      <span class="setting__path" :title="info?.data_dir">{{ info?.data_dir || '—' }}</span>
      <button class="setting__btn" @click="openDataDir">打开</button>
      <button class="setting__btn" @click="copyDataDir">复制</button>
      <span v-if="copyHint" class="setting__muted">{{ copyHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label">版本</span>
      <span class="setting__path">{{ info?.version || '—' }}</span>
      <span v-if="updateState?.available" class="setting__muted">→ 最新 v{{ updateState.latest }}</span>
      <span v-else class="setting__muted">{{ info?.platform || '' }}</span>
      <button class="setting__btn" :disabled="updateChecking" @click="checkUpdates">
        {{ updateChecking ? '检查中…' : '检查更新' }}
      </button>
      <button v-if="updateState?.available" class="setting__btn" @click="openUpdatePage">
        下载
      </button>
      <span v-if="updateHint" class="setting__muted">{{ updateHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label">自动检查更新</span>
      <el-switch v-model="updateAutoCheck" @change="onUpdateAutoChange" />
      <span class="setting__muted">只访问 GitHub Releases，不上传任何数据</span>
    </div>

    <div class="setting">
      <span class="setting__label">日志文件</span>
      <span class="setting__path" :title="info?.log_file">{{ info?.log_file || '—' }}</span>
    </div>

    <div class="setting">
      <span class="setting__label">导出选项</span>
      <el-checkbox v-model="exportIncludeSitProfile">包含应用使用明细（应用名与时长）</el-checkbox>
      <span class="setting__muted">
        默认包含；分享给他人前请取消。取消后备份不含应用与久坐明细，打卡记录与连续天数保留。
      </span>
    </div>

    <div class="setting">
      <span class="setting__label">数据备份</span>
      <button class="setting__btn" @click="exportDatabase">导出数据库…</button>
      <button class="setting__btn" @click="importDatabase">恢复数据库…</button>
      <span v-if="exportHint" class="setting__muted" :title="exportHint">已导出</span>
      <span v-if="importHint" class="setting__muted">{{ importHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label">系统通知</span>
      <button class="setting__btn" @click="requestNotifyPermission">请求授权</button>
      <button class="setting__btn" @click="sendTestNotification">发送测试通知</button>
      <span v-if="notifyHint" class="setting__muted">{{ notifyHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label">开机自启</span>
      <button class="setting__btn" @click="toggleAutostart">
        {{ autostartState === 'enabled' ? '停用' : '启用' }}
      </button>
      <span class="setting__muted">
        {{ autostartState === 'enabled' ? '已启用' : autostartState === 'disabled' ? '未启用' : '状态未知（打包后可用）' }}
      </span>
    </div>

    <div class="setting">
      <span class="setting__label">全局快捷键</span>
      <input
        v-model="shortcutInput"
        class="setting__input"
        placeholder="如 CmdOrCtrl+Shift+Space，留空关闭"
        spellcheck="false"
      />
      <button class="setting__btn" @click="saveShortcut">保存</button>
      <span v-if="shortcutHint" class="setting__muted">{{ shortcutHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label">MCP Token</span>
      <span class="setting__muted">{{ mcpTokenSet ? '已设置' : '未设置' }}</span>
      <button class="setting__btn" @click="rotateMcpToken">生成新 Token</button>
      <span v-if="mcpHint" class="setting__muted">{{ mcpHint }}</span>
    </div>
    <p class="setting__note">仅 dev-mcp 构建生效：设置后 MCP 请求需携带 Bearer Token，重启应用后生效。</p>

    <h2 class="setting__section">AI 生成计划</h2>

    <div class="setting">
      <span class="setting__label">接口地址</span>
      <input
        v-model="aiBaseURL"
        class="setting__input setting__input--wide"
        placeholder="https://api.deepseek.com/v1"
        spellcheck="false"
      />
    </div>

    <div class="setting">
      <span class="setting__label">模型</span>
      <input
        v-model="aiModel"
        class="setting__input"
        placeholder="deepseek-v4.1-flash"
        spellcheck="false"
      />
    </div>

    <div class="setting">
      <span class="setting__label">API Key</span>
      <input
        v-model="aiAPIKey"
        class="setting__input setting__input--wide"
        type="password"
        :placeholder="aiPublic?.api_key_masked || '尚未设置'"
        spellcheck="false"
      />
      <span class="setting__muted">
        {{ aiPublic?.api_key_set ? '已保存，留空则不修改' : '未设置' }}
      </span>
    </div>

    <div class="setting">
      <span class="setting__label">连接</span>
      <button class="setting__btn" :disabled="aiSaving" @click="saveAISettings">
        {{ aiSaving ? '保存中…' : '保存' }}
      </button>
      <button class="setting__btn" :disabled="aiTesting" @click="testAIConnection">
        {{ aiTesting ? '测试中…' : '测试连接' }}
      </button>
      <span v-if="aiHint" class="setting__muted">{{ aiHint }}</span>
    </div>

    <p class="setting__note">
      AI 只在「生成计划」时调用一次；之后所有提醒都由本地定时器触发，断网也能用。
    </p>

    <h2 class="setting__section">提醒行为</h2>

    <div class="setting">
      <span class="setting__label">静默时段</span>
      <input
        v-model="quietStart"
        class="setting__input setting__input--narrow"
        placeholder="22:00"
        spellcheck="false"
      />
      <span class="setting__muted">至</span>
      <input
        v-model="quietEnd"
        class="setting__input setting__input--narrow"
        placeholder="08:00"
        spellcheck="false"
      />
      <span class="setting__muted">这段时间不弹通知，但仍会记录</span>
    </div>

    <div class="setting">
      <span class="setting__label">推迟分钟</span>
      <el-input-number
        v-model="snoozeMinutes"
        :min="1"
        :max="120"
        :step="1"
        size="small"
        controls-position="right"
      />
      <span class="setting__muted">点「推迟」后多久再提醒一次</span>
    </div>

    <div class="setting">
      <span class="setting__label">系统通知</span>
      <el-switch v-model="notifyEnabled" />
      <span class="setting__muted">关闭后提醒仍会记录，并显示在首页待处理卡片</span>
    </div>

    <div class="setting">
      <span class="setting__label">全屏提醒</span>
      <el-switch v-model="strongAlertEnabled" />
      <span class="setting__muted">到点时全屏提醒，不容易漏掉</span>
    </div>

    <h2 class="setting__section">不被打断</h2>

    <p class="setting__note">
      演示模式会暂停提醒、隐藏桌宠与遮罩，并在系统支持时把它们排除出屏幕共享。
      入口在菜单栏；不会读取屏幕内容。
    </p>

    <div class="setting">
      <span class="setting__label">演示模式</span>
      <span class="setting__muted">
        {{ presentationActive
          ? '当前演示中；从菜单栏或快捷键退出'
          : '菜单栏或快捷键进入/退出；进入后不投递、不补发' }}
      </span>
    </div>

    <div class="setting">
      <span class="setting__label">捕获排除</span>
      <span class="setting__muted">
        {{ captureExclusionSupported
          ? '已支持：共享屏幕时看不到桌宠与遮罩'
          : '当前系统不支持；演示模式仍会暂停提醒' }}
      </span>
    </div>

    <div class="setting">
      <span class="setting__label">演示模式建议</span>
      <el-switch v-model="presentationSuggestEnabled" />
      <span class="setting__muted">会议/全屏持续 5 秒后，由宠物建议进入</span>
    </div>

    <div class="setting">
      <span class="setting__label">演示快捷键</span>
      <input
        v-model="presentationShortcutInput"
        class="setting__input"
        placeholder="如 CmdOrCtrl+Shift+P，留空关闭"
        spellcheck="false"
      />
      <button class="setting__btn" @click="savePresentationShortcut">保存</button>
      <span class="setting__muted">{{ presentationShortcutStatusText() }}</span>
      <span v-if="presentationShortcutHint" class="setting__muted">{{ presentationShortcutHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label">自然停顿顺延</span>
      <el-select
        v-model="naturalPauseMaxSeconds"
        class="setting__select"
        size="small"
        :disabled="!naturalPauseSupported"
      >
        <el-option :value="0" label="关闭" />
        <el-option :value="30" label="30 秒" />
        <el-option :value="60" label="60 秒" />
      </el-select>
      <span class="setting__muted">
        {{ naturalPauseSupported ? '正在输入时，最多延后这么久再提醒' : '当前平台不支持自然停顿顺延' }}
      </span>
    </div>

    <div class="setting">
      <span class="setting__label"></span>
      <button class="setting__btn" :disabled="reminderSaving" @click="saveReminderSettings">
        {{ reminderSaving ? '保存中…' : '保存提醒与不被打断设置' }}
      </button>
      <span v-if="reminderHint" class="setting__muted">{{ reminderHint }}</span>
    </div>

    <h2 class="setting__section">智能免打扰</h2>

    <p class="setting__note">
      离开、锁屏、开会或全屏时自动暂停投递；恢复后按原间隔重新计时，<strong>不补发</strong>。
      各项独立开关；数据只在本机判定，不落盘、不上传（详见 ADR 0004）。
    </p>

    <div class="setting">
      <span class="setting__label">空闲暂停</span>
      <el-switch v-model="idleEnabled" />
      <span class="setting__muted">连续一段时间无键鼠输入时暂停</span>
    </div>

    <div class="setting">
      <span class="setting__label">空闲阈值</span>
      <el-select v-model="idleMinutes" class="setting__select" size="small">
        <el-option :value="3" label="3 分钟" />
        <el-option :value="5" label="5 分钟" />
        <el-option :value="10" label="10 分钟" />
      </el-select>
      <span class="setting__muted">多久不动算「离开座位」</span>
    </div>

    <div class="setting">
      <span class="setting__label">锁屏暂停</span>
      <el-switch v-model="lockEnabled" />
      <span class="setting__muted">屏幕锁定或系统休眠时暂停；唤醒/解锁后恢复</span>
    </div>

    <div class="setting">
      <span class="setting__label">会议暂停</span>
      <el-switch v-model="meetingEnabled" />
      <span class="setting__muted">
        前台为 Zoom/Teams/Webex/腾讯会议/飞书/钉钉/FaceTime 时暂停；不读取会议内容
      </span>
    </div>

    <div class="setting">
      <span class="setting__label">全屏暂停</span>
      <el-switch v-model="fullscreenEnabled" />
      <span class="setting__muted">前台窗口铺满当前屏幕时暂停（看视频/演示/投屏）</span>
    </div>

    <div v-if="platformNeedsPermission && fullscreenEnabled && !screenGranted" class="setting">
      <span class="setting__label">屏幕录制权限</span>
      <el-tag v-if="screenAsked" type="warning" size="small">未授予</el-tag>
      <el-tag v-else type="info" size="small">等待授权</el-tag>
      <button class="setting__btn" @click="gotoSystemSettings('screen_recording')">
        去系统设置
      </button>
      <span class="setting__muted">
        Morrow 只读窗口位置与尺寸判定全屏，不截图、不录屏、不读取窗口标题。
        <template v-if="screenAsked">
          点「去系统设置」直达「隐私与安全 → 屏幕录制」。
        </template>
        <template v-else>点「去系统设置」会先弹出说明与系统授权窗。</template>
      </span>
    </div>

    <!-- 刚在系统设置里授权完：屏幕录制在部分 macOS 版本上要重启应用才真正生效。 -->
    <div v-if="screenJustGranted" class="setting">
      <span class="setting__label"></span>
      <el-tag type="success" size="small">已授权</el-tag>
      <span class="setting__muted">
        屏幕录制权限已获取。若全屏检测仍未生效，请重启 Morrow。
      </span>
    </div>

    <div v-if="focusSupported" class="setting">
      <span class="setting__label">专注联动</span>
      <el-switch v-model="focusEnabled" />
      <span class="setting__muted">macOS 系统专注模式开启时暂停；关闭后恢复</span>
      <el-tag v-if="focusEnabled && focusDenied" type="warning" size="small">已降级</el-tag>
      <el-tag v-else-if="focusEnabled && !focusGranted" type="info" size="small">等待授权</el-tag>
      <el-tag v-else-if="focusEnabled && focusGranted" type="success" size="small">已授权</el-tag>
      <button
        v-if="focusEnabled && !focusGranted"
        class="setting__btn"
        @click="gotoSystemSettings('focus')"
      >
        去系统设置
      </button>
    </div>

    <div v-if="focusEnabled && focusDenied" class="setting">
      <span class="setting__label"></span>
      <span class="setting__muted">
        系统专注读取被拒绝，专注信号会静默缺席；其余信号仍工作。
      </span>
    </div>

    <div v-if="calendarSupported" class="setting">
      <span class="setting__label">日历感知</span>
      <el-switch v-model="calendarEnabled" />
      <span class="setting__muted">当前落在日历忙碌时段时暂停；只读忙闲，不读事件内容</span>
      <el-tag v-if="calendarEnabled && calendarDenied" type="warning" size="small">已降级</el-tag>
      <el-tag v-else-if="calendarEnabled && !calendarGranted" type="info" size="small">
        等待授权
      </el-tag>
      <el-tag v-else-if="calendarEnabled && calendarGranted" type="success" size="small">
        已授权
      </el-tag>
      <button
        v-if="calendarEnabled && !calendarGranted"
        class="setting__btn"
        @click="gotoSystemSettings('calendar')"
      >
        去系统设置
      </button>
    </div>

    <div v-if="calendarEnabled && calendarDenied" class="setting">
      <span class="setting__label"></span>
      <span class="setting__muted">
        日历读取被拒绝，日历信号会静默缺席。
      </span>
    </div>

    <div class="setting">
      <span class="setting__label"></span>
      <button class="setting__btn" :disabled="pauseSaving" @click="savePauseSettings">
        {{ pauseSaving ? '保存中…' : '保存免打扰设置' }}
      </button>
      <span v-if="pauseHint" class="setting__muted">{{ pauseHint }}</span>
    </div>

    <h2 class="setting__section">桌面宠物</h2>

    <div class="setting">
      <span class="setting__label">显示宠物</span>
      <el-switch v-model="petVisible" @change="savePetSettings" />
      <span class="setting__muted">关掉只是隐藏窗口，提醒仍会记录并进首页的待处理卡片</span>
    </div>

    <div class="setting setting--top">
      <span class="setting__label">形象</span>
      <div class="petwall">
        <button
          v-for="pack in petPacks"
          :key="pack.id"
          class="petwall__card"
          :class="{ 'petwall__card--active': pack.id === petPackID }"
          :title="pack.description || pack.name"
          @click="choosePetPack(pack.id)"
        >
          <span v-if="pack.kind === PetKind.Builtin" class="petwall__thumb petwall__thumb--builtin">
            <!-- 内置形象没有素材图，这里画一个缩小版水滴当占位（同一套配色令牌） -->
            <svg viewBox="0 0 192 208" aria-hidden="true">
              <path
                d="M96 40C118 68 154 98 154 132A58 58 0 0 1 38 132C38 98 74 68 96 40Z"
                fill="var(--color-primary)"
              />
              <ellipse cx="74" cy="116" rx="8" ry="10" fill="var(--color-primary-900)" />
              <ellipse cx="118" cy="116" rx="8" ry="10" fill="var(--color-primary-900)" />
            </svg>
          </span>
          <span
            v-else-if="pack.kind === PetKind.Model && petModelThumbSrc(pack)"
            class="petwall__thumb petwall__thumb--model"
          >
            <!-- 3D 模型包的缩略图是离线渲的静态 PNG（design D12），不为它初始化 WebGL -->
            <img
              :src="petModelThumbSrc(pack)"
              :alt="pack.name"
              @error="onPetModelThumbError(pack)"
            />
          </span>
          <span v-else class="petwall__thumb" :style="petThumbStyle(pack)" />
          <span class="petwall__name">{{ pack.name }}</span>
        </button>

        <button class="petwall__card petwall__card--add" @click="openPetUpload">
          <span class="petwall__plus" aria-hidden="true">＋</span>
          <span class="petwall__name">用自己的图片</span>
        </button>
      </div>
      <input
        ref="petFileInput"
        class="petwall__file"
        type="file"
        accept="image/png,image/jpeg"
        @change="onPetFileChange"
      />
      <span v-if="petHint" class="setting__muted">{{ petHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label"></span>
      <button class="setting__btn" :disabled="petImporting" @click="importPetPack">
        导入宠物包…
      </button>
      <span class="setting__muted">
        已有 codexpet 素材包（pet.json + 图集）时走这条；日常用上面的「用自己的图片」即可
      </span>
    </div>

    <!-- 上传预览：先看清再去背，避免"贴上去才发现背景没去掉" -->
    <el-dialog
      v-model="petUploadOpen"
      title="用这张图做桌面宠物"
      width="420px"
      :close-on-click-modal="false"
    >
      <div class="petupload">
        <div class="petupload__preview">
          <img v-if="petPreviewSrc" class="petupload__img" :src="petPreviewSrc" alt="形象预览" />
          <span v-else class="setting__muted">还没有选图</span>
        </div>

        <div class="petupload__row">
          <span class="setting__label">名字</span>
          <input v-model="petUploadName" class="setting__input" maxlength="24" />
        </div>

        <div class="petupload__row">
          <el-switch
            :model-value="petRemoveBackground"
            :disabled="petUploadBusy"
            @change="onPetCutToggle"
          />
          <span class="setting__muted">去掉纯色背景（只对白底/单色底有效）</span>
        </div>

        <p v-if="petUploadError" class="setting__muted setting__error">{{ petUploadError }}</p>
        <p v-else class="setting__muted">
          预览里的棋盘格就是透明区域——贴到桌面上只会有宠物本体。
        </p>
      </div>
      <template #footer>
        <el-button size="small" :disabled="petUploadBusy" @click="petUploadOpen = false">
          取消
        </el-button>
        <el-button
          size="small"
          type="primary"
          :loading="petUploadBusy"
          :disabled="!petUploadSource"
          @click="confirmPetUpload"
        >
          用这张
        </el-button>
      </template>
    </el-dialog>

    <div class="setting">
      <span class="setting__label">缩放</span>
      <el-input-number
        v-model="petScale"
        :min="0.5"
        :max="2"
        :step="0.1"
        :precision="1"
        size="small"
        controls-position="right"
        @change="savePetSettings"
      />
      <span class="setting__muted">窗口会随缩放一起变大，保证宠物不被裁掉</span>
    </div>

    <p class="setting__note">
      素材可从 codexpet.top 下载（pet.json + spritesheet.webp）后点「导入宠物包」；
      若你已在 Codex 客户端装过宠物，这里会自动列出 ~/.codex/pets 下的素材，无需导入。
    </p>

    <h2 class="setting__section">久坐感知</h2>

    <p class="setting__note">
      用本机键鼠活跃度估算「连续用机」；只在当前场景含站立/走动提醒时启动。软提醒走桌面宠物气泡，
      不发系统通知、不进待处理；数据只存本机，不上传。
      {{ sitProfileEnabled ? '当前为应用画像模式，读取前台应用名称与使用时长。' : '当前为基础模式，不读取应用名称。' }}
    </p>

    <div class="setting">
      <span class="setting__label">总开关</span>
      <el-switch v-model="sitEnabled" />
      <span class="setting__muted">关闭后不再检测久坐；正式提醒不受影响</span>
    </div>

    <div class="setting">
      <span class="setting__label">久坐阈值</span>
      <el-select v-model="sitThreshold" class="setting__select" size="small">
        <el-option :value="45" label="45 分钟" />
        <el-option :value="60" label="60 分钟" />
        <el-option :value="90" label="90 分钟" />
      </el-select>
      <span class="setting__muted">连续用机多久后由宠物冒泡（临近正式站立/走动提醒时不冒）</span>
    </div>

    <div class="setting">
      <span class="setting__label">宠物语气</span>
      <el-select v-model="sitTone" class="setting__select" size="small">
        <el-option :value="SitToneEnum.ToneSassy" label="毒舌" />
        <el-option :value="SitToneEnum.ToneLively" label="活泼" />
        <el-option :value="SitToneEnum.ToneGentle" label="温和" />
      </el-select>
      <span class="setting__muted">默认毒舌；气泡里的「别这样说」也会切到温和</span>
    </div>

    <div class="setting">
      <span class="setting__label">应用使用画像</span>
      <el-switch
        v-model="sitProfileEnabled"
        :disabled="!sitPlatformSupported || sitBusy"
        @change="onSitProfileToggle"
      />
      <el-tag size="small" type="info">{{ sitProfileStatusText }}</el-tag>
      <span class="setting__muted">
        记录应用名、起止时间、时长与类别；只存本机，不读窗口标题/屏幕内容；关闭时可选择保留或删除历史。
      </span>
    </div>

    <div class="setting">
      <span class="setting__label">平台能力</span>
      <el-tag :type="sitPlatformSupported ? 'success' : 'info'" size="small">
        {{ sitPlatformSupported ? '基础支持' : '当前平台不支持' }}
      </el-tag>
      <span class="setting__muted">
        {{ sitPlatformSupported ? '可读取本机空闲/锁屏；Windows 锁屏识别受会话策略影响，不可用时只保留空闲检测' : '久坐感知不启动；正式提醒仍然可用' }}
      </span>
    </div>

    <div class="setting">
      <span class="setting__label"></span>
      <button class="setting__btn" @click="openSitPage">打开久坐页</button>
      <button class="setting__btn" :disabled="sitBusy" @click="clearSitProfileData">
        清空应用与久坐数据…
      </button>
      <span v-if="sitHint" class="setting__muted">{{ sitHint }}</span>
    </div>

    <div class="setting">
      <span class="setting__label"></span>
      <button class="setting__btn" :disabled="sitBusy" @click="saveSitSettings">
        {{ sitBusy ? '保存中…' : '保存久坐设置' }}
      </button>
    </div>

    <p v-if="actionError" class="setting__error">[{{ actionError.code }}] {{ actionError.message }}</p>
  </section>
</template>

<style scoped>
.page__title {
  font-size: var(--font-size-xl);
  margin: 0 0 var(--space-4);
}
.setting {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  margin-bottom: var(--space-3);
}
.setting__label {
  flex: none;
  width: 72px;
  color: var(--text-2);
}
.setting__path {
  max-width: 420px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-3);
  font-size: var(--font-size-sm);
}
.setting__muted {
  color: var(--text-3);
  font-size: var(--font-size-sm);
}
.setting__note {
  margin: calc(-1 * var(--space-2)) 0 var(--space-3) 84px;
  color: var(--text-3);
  font-size: var(--font-size-xs);
}
.setting__error {
  color: var(--color-danger);
}
.setting__btn {
  flex: none;
  border: 1px solid var(--border-subtle);
  background: var(--bg-raised);
  color: var(--text-2);
  padding: var(--space-2) var(--space-4);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all var(--motion-fast) var(--ease-standard);
}
.setting__btn--active {
  border-color: var(--color-primary);
  color: var(--color-primary);
  background: var(--color-primary-soft);
}
.setting__input {
  width: 260px;
  border: 1px solid var(--border-subtle);
  background: var(--bg-base);
  color: var(--text-1);
  padding: var(--space-2) var(--space-3);
  border-radius: var(--radius-md);
  font-size: var(--font-size-sm);
}
.setting__input:focus {
  outline: none;
  border-color: var(--color-primary);
}
/* 分组标题：把「AI」「提醒行为」与上面的通用设置分开，避免一长串同级行 */
.setting__section {
  font-size: var(--font-size-md);
  color: var(--text-2);
  margin: var(--space-6) 0 var(--space-3);
  padding-top: var(--space-4);
  border-top: 1px solid var(--border-subtle);
}
/* 地址类输入框要放得下完整 URL */
.setting__input--wide {
  width: 360px;
}
/* 钟点输入框只放 HH:MM */
.setting__input--narrow {
  width: 88px;
}
/* 宠物包下拉：名字可能较长（"内置小宠 / 像素小狗"），给足宽度但别撑破一行 */
.setting__select {
  width: 200px;
}

/* 形象卡片墙：一眼看到"有哪些形象"，比名字下拉框少一步想象。
   卡片高度固定、内容底部对齐，缩略图大小不一时也不会参差。 */
.setting--top {
  align-items: flex-start;
}
.petwall {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-3);
  flex: 1;
}
.petwall__card {
  width: 84px;
  padding: var(--space-2) var(--space-2) var(--space-1);
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-1);
  background: var(--bg-raised);
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all var(--motion-fast) var(--ease-standard);
}
.petwall__card:hover {
  border-color: var(--border-strong);
}
.petwall__card--active {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
}
.petwall__card--add {
  border-style: dashed;
  color: var(--text-3);
}
.petwall__thumb {
  width: 56px;
  height: 60px;
  display: flex;
  align-items: center;
  justify-content: center;
  /* 图集缩略图靠 background-size/position 只露第一帧（见 petThumbStyle） */
  background-repeat: no-repeat;
  background-position: center bottom;
  background-size: contain;
}
.petwall__thumb--builtin svg {
  width: 48px;
  height: 52px;
}
/* 3D 模型包的缩略图：透明底静态 PNG，等比缩放居中（不裁边） */
.petwall__thumb--model img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}
.petwall__name {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--font-size-xs);
  color: var(--text-2);
}
.petwall__card--active .petwall__name {
  color: var(--color-primary);
}
.petwall__plus {
  width: 56px;
  height: 60px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: var(--font-size-xl);
  line-height: 1;
}
/* 隐藏的文件框：用卡片代它触达（原生 file input 的样式在各平台不一致） */
.petwall__file {
  display: none;
}

/* 上传预览：棋盘格底 = 透明区域，让用户一眼看出背景有没有去掉 */
.petupload {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}
.petupload__preview {
  height: 200px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background-color: var(--bg-base);
  background-image: conic-gradient(
    from 0deg,
    var(--bg-hover) 0 25%,
    transparent 0 50%,
    var(--bg-hover) 0 75%,
    transparent 0
  );
  background-size: 16px 16px;
}
.petupload__img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}
.petupload__row {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
</style>
