// Package event 定义管道契约中的「事件协议」。
//
// 契约（约定式，非结构强制）：Go 侧向前端推送事件时——
//   - 事件名 MUST 遵循 `<domain>:<action>`，domain 与业务模块名一致；
//   - 进度类 payload MUST 含 done / total；
//   - 结束类 MUST 含 ok，失败时附 message。
//
// 为何是约定式而非结构强制：不同业务的 payload 差异大，硬套结构会变成教条，
// 违背「管道只定契约、不定产品面」的定位。本包提供事件名与 payload 的
// 最小构造辅助，让「正确用法」成为「最省事的用法」，但不禁止自定义 payload。
package event

import "fmt"

// 动作常量（单一真相）。事件名 = domain + ":" + action。
const (
	// ActionProgress 进度（长任务推进中）。
	ActionProgress = "progress"
	// ActionDone 成功结束。
	ActionDone = "done"
	// ActionError 失败结束。
	ActionError = "error"
	// ActionFired 一条提醒已送达（domain 为 reminder，见 internal/reminder）。
	ActionFired = "fired"
	// ActionChanged 数据变更，前端应重新拉取（打卡 / 推迟 / 计划或场景改动）。
	ActionChanged = "changed"
	// ActionDock 桌面宠物贴边收起 / 展开的状态变化（domain 为 pet）。
	//
	// 【为什么需要它】贴边时窗口被移到屏幕边缘外，只留一条窄边可见；而"宠物该不该
	// 平移到那条窄边里"是纯视觉问题，只有前端能决定。故后端把窗口移出去之后必须
	// 把"现在贴在哪个边"告诉前端，否则用户看到的是宠物凭空消失。
	ActionDock = "dock"
	// ActionAppearance 宠物形象被换掉了（domain 为 pet），前端应重新加载素材。
	//
	// 【为什么不能只靠 4 秒轮询】形象可以由"拖一张图到宠物身上"直接改变，
	// 那一刻用户正盯着宠物——再等最多 4 秒才换装，看起来就像拖放没生效。
	// 载荷同时带 ok/message：拖进来的不是图片时，宠物要能当场说一句。
	ActionAppearance = "appearance"
	// ActionCursor 全局光标靠近 / 离开宠物（domain 为 pet）。
	//
	// 【为什么需要它】宠物窗口只有 96×104 的画布，只靠窗内 mousemove 时，
	// 光标从猫旁边经过不会有任何反应。Go 侧采样全局光标位置，按与宠物窗口的距离
	// 算出归一化方向与 near 标志，实时推给前端叠加层；事件名与 EventAction 镜像双向校验。
	ActionCursor = "cursor"
	// ActionShowPending 菜单栏「查看待处理」入口触发（domain 为 app，US-16）。
	//
	// 【为什么单独一个 action 而不是复用 Changed】Changed 的语义是「数据变了，
	// 前端重新拉」；ShowPending 的语义是「数据没变，但请把 UI 滚到待处理区」。
	// 混用会让 Home.vue 每次数据刷新都莫名其妙滚一下。
	ActionShowPending = "show_pending"
)

// Name 拼装符合约定的事件名（`<domain>:<action>`）。
func Name(domain, action string) string {
	return fmt.Sprintf("%s:%s", domain, action)
}

// Progress 是进度事件的载荷约定。
type Progress struct {
	// Done 已完成数量。
	Done int64 `json:"done"`
	// Total 总数。未知时可传 0，前端应做「不确定进度」处理。
	Total int64 `json:"total"`
}

// Result 是结束事件的载荷约定。
type Result struct {
	// Ok 是否成功。
	Ok bool `json:"ok"`
	// Message 失败时的中文提示（成功可为空）。
	Message string `json:"message,omitempty"`
}
