package main

// 「把一张图拖到宠物身上就换装」的接线。
//
// 【为什么入口挂在宠物窗口而不是主窗口】宠物一直在桌面上、贴着用户的视线；
// 主窗口经常是关到托盘里的。把入口挂在一个用户看不见的窗口上，等于没有入口。
//
// 【为什么文件拖放要开在窗口选项里】wails v3 的拖放是**窗口级**能力：
// 不开 EnableFileDrop 时，WebKit 会按默认行为处理拖入（打开文件 / 忽略），
// 页面上再怎么写 dragover 也收不到事件。
//
// 【为什么处理要另起 goroutine】WindowFilesDropped 的回调跑在原生事件线程上。
// 在里面读文件、解码几百万像素、再写盘，会把整个窗口的事件循环卡住——
// 表现为"拖进去之后宠物定住不动了"。故回调只做转发。

import (
	"log/slog"
	"path/filepath"
	"strings"

	"github.com/wailsapp/wails/v3/pkg/application"
	"github.com/wailsapp/wails/v3/pkg/events"

	"morrow/internal/event"
)

// PetAppearancePayload 是 pet:appearance 的载荷。
//
// 带 ok/message 而不是只广播"变了"：拖进来的东西不是图片是**确定会发生的事**，
// 静默失败会让用户以为拖放根本没做。
type PetAppearancePayload struct {
	// Ok 是否已成功换装。
	Ok bool `json:"ok"`
	// Message 面向用户的一句话（失败原因 / 成功提示）。
	Message string `json:"message,omitempty"`
	// PackID 新形象 ID（成功时有）。
	PackID string `json:"pack_id,omitempty"`
}

// attachPetDropWatcher 让宠物窗口接收文件拖放。
//
// 只在这个窗口开启：主窗拖入图片没有任何含义，开了反而会吞掉浏览器默认行为。
func (a *App) attachPetDropWatcher(window *application.WebviewWindow) {
	if window == nil {
		return
	}
	window.OnWindowEvent(events.Common.WindowFilesDropped, func(e *application.WindowEvent) {
		files := e.Context().DroppedFiles()
		go a.applyDroppedPetPhotos(files)
	})
}

// applyDroppedPetPhotos 用拖进来的第一张图片换掉当前形象。
//
// 选第一张而不是"全部"：一次拖多个文件是常见误操作（尤其是从相册拖），
// 逐个导入会做出好几个形象，用户还得自己删。
func (a *App) applyDroppedPetPhotos(files []string) {
	path := firstImagePath(files)
	if path == "" {
		a.emitPetAppearance(false, "拖进来的不是图片，我需要一张 PNG / JPEG", "")
		return
	}

	raw, err := a.svc.ReadPetSourceFile(path)
	if err != nil {
		a.emitPetAppearance(false, err.Error(), "")
		return
	}
	preview, err := a.svc.PreparePetImage(raw)
	if err != nil {
		a.emitPetAppearance(false, err.Error(), "")
		return
	}

	// 去背成功就用去背结果；否则用原图（用户至少能先看到自己的猫）。
	payload := preview.Original
	if preview.Cut != "" {
		payload = preview.Cut
	}
	name := strings.TrimSpace(strings.TrimSuffix(filepath.Base(path), filepath.Ext(path)))
	pack, err := a.svc.ImportPetImage(appName, payload, name)
	if err != nil {
		a.emitPetAppearance(false, err.Error(), "")
		return
	}

	// 复用设置页的同一条保存路径：它负责落盘、把窗口尺寸/显隐对齐。
	// 顺带把显隐打开——用户刚把图拖过来，就是想看见它。
	settings := a.cfg.LoadPetSettings()
	settings.PetPackID = pack.ID
	settings.PetVisible = true
	if _, err := a.SetPetSettings(settings); err != nil {
		a.emitPetAppearance(false, err.Error(), "")
		return
	}

	slog.Info("拖放换装完成", "pack", pack.ID, "cut", preview.State, "source", filepath.Base(path))
	a.emitPetAppearance(true, "已换装："+pack.Name, pack.ID)
}

// firstImagePath 返回第一个扩展名像图片的路径（不做 IO 判断，读文件时再校验）。
func firstImagePath(files []string) string {
	for _, file := range files {
		switch strings.ToLower(filepath.Ext(file)) {
		case ".png", ".jpg", ".jpeg":
			return file
		}
	}
	return ""
}

// emitPetAppearance 广播换装结果。
//
// app 为 nil 只可能发生在窗口都还没建好的极早期；那时也没有人订阅，直接跳过。
func (a *App) emitPetAppearance(ok bool, message, packID string) {
	if a == nil || a.app == nil {
		return
	}
	a.app.Event.Emit(event.Name(petDomain, event.ActionAppearance), PetAppearancePayload{
		Ok:      ok,
		Message: message,
		PackID:  packID,
	})
}
