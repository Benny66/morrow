//go:build darwin

package main

// 宠物窗口的「全局光标邻近感知」。
//
// 【解决什么真机问题】宠物画布在默认 0.5× 下只有 96×104，只靠窗内 mousemove 时，
// 光标从猫旁边经过不会有任何反应（用户真机验收原话「鼠标滑过，猫咪宠物没有和我互动」）。
// Wails v3 没有公开全局光标位置 API，自写 cgo 会破坏纯 Go SQLite 构建；故由
// tools/mousepos/main.swift 编译出的独立小工具 25Hz 采样 Quartz 最近光标坐标，
// 本文件读取 stdout、按与宠物窗口的距离换算成 gaze/hover 事件推给前端。
//
// 【坐标空间一致】mousepos 输出的 CGEvent.location 与 Wails macOS 的
// Window.Position()（windowGetPosition：以主屏左上角为原点、y 向下）是同一套全局
// Quartz 坐标，多屏时不需要额外换算（见 screen_darwin.go 的注释）。
//
// 【静默降级】辅助二进制没编译出来（如 make dev 或 Windows/Linux）时只写一条 info，
// 不报错、不影响任何其他功能；窗内 mousemove 跟随仍然有效。

import (
	"bufio"
	"io"
	"log/slog"
	"math"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"morrow/internal/event"
)

const (
	// petCursorNearBasePx / petCursorNearScalePx 决定邻近半径：
	// radius = base + scale × scalePx（0.5× → 240px，1.0× → 300px，2.0× → 420px）。
	// 比画布大一圈，让"从猫旁边经过"就能被察觉，又不至于整个屏幕都在动。
	petCursorNearBasePx  = 180.0
	petCursorNearScalePx = 120.0
	// petCursorEmitInterval 事件节流间隔：20Hz 足够让转头平滑，且避免事件洪泛。
	petCursorEmitInterval = 50 * time.Millisecond
	// petCursorHelperName 是 scripts/build.sh 编进 .app/Contents/MacOS 的辅助程序名。
	petCursorHelperName = "pet-mousepos"
)

// PetCursorPayload 是 pet:cursor 的载荷（镜像前端 PetCursorPayload）。
type PetCursorPayload struct {
	// Nx / Ny 以宠物画布中心为原点、邻近半径为 1 归一化到 [−1, 1]。
	Nx float64 `json:"nx"`
	Ny float64 `json:"ny"`
	// Near 光标是否进入邻近半径；false 时前端应回正并收起悬停反应。
	Near bool `json:"near"`
}

// startPetCursorWatcher 在宠物窗口创建后启动全局光标采样。
//
// 辅助进程随主进程退出（OnShutdown kill），不写临时文件、不开端口。
func (a *App) startPetCursorWatcher() {
	if a == nil || a.app == nil {
		slog.Warn("宠物光标邻近感知未启动：应用实例尚未注入（startPetCursorWatcher 必须在 attach 之后调用）")
		return
	}
	exe, err := os.Executable()
	if err != nil {
		return
	}
	helper := filepath.Join(filepath.Dir(exe), petCursorHelperName)
	if _, err := os.Stat(helper); err != nil {
		slog.Info("宠物光标邻近感知未启用（辅助采样器不存在）", "helper", petCursorHelperName)
		return
	}

	cmd := exec.Command(helper)
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return
	}
	if err := cmd.Start(); err != nil {
		slog.Info("宠物光标邻近感知启动失败", "err", err)
		return
	}
	a.app.OnShutdown(func() {
		if cmd.Process != nil {
			_ = cmd.Process.Kill()
		}
	})

	go a.consumePetCursor(stdout)
}

// consumePetCursor 逐行读坐标并换算成 pet:cursor 事件。
//
// 只在 near 状态变化、或 near 期间坐标变化时发射；光标远在别处时完全静默，
// 不把 25Hz 的采样变成 25Hz 的 IPC。
func (a *App) consumePetCursor(r io.ReadCloser) {
	defer r.Close()
	scanner := bufio.NewScanner(r)
	lastNear := false
	lastEmit := time.Time{}

	for scanner.Scan() {
		x, y, ok := parsePetCursorLine(scanner.Text())
		if !ok {
			continue
		}
		win := a.petWindow()
		if win == nil {
			continue
		}
		rect := petWindowRect(win)
		scale := a.cfg.PetScaleValue()
		radius := petCursorNearBasePx + petCursorNearScalePx*scale

		// 画布挂在窗口底部居中（FRAME_W=192, FRAME_H=208，见 frontend/src/lib/pet.ts）。
		cx := float64(rect.X) + float64(rect.W)/2
		cy := float64(rect.Y+rect.H) - 104*scale
		dx, dy := x-cx, y-cy
		dist := math.Hypot(dx, dy)
		near := dist <= radius

		now := time.Now()
		if !near && !lastNear {
			continue
		}
		if now.Sub(lastEmit) < petCursorEmitInterval {
			continue
		}
		// 只在「进入 / 离开邻近半径」时写一行日志：既是诊断线索，也不会刷屏。
		if near != lastNear {
			slog.Info("宠物感知光标靠近", "near", near)
		}
		lastNear, lastEmit = near, now
		a.emitPetCursor(PetCursorPayload{
			Nx:   clampUnitFloat(dx / radius),
			Ny:   clampUnitFloat(dy / radius),
			Near: near,
		})
	}
}

// parsePetCursorLine 解析 "x y" 一行；格式不对返回 false。
func parsePetCursorLine(line string) (float64, float64, bool) {
	fields := strings.Fields(line)
	if len(fields) != 2 {
		return 0, 0, false
	}
	x, err1 := strconv.ParseFloat(fields[0], 64)
	y, err2 := strconv.ParseFloat(fields[1], 64)
	if err1 != nil || err2 != nil || math.IsNaN(x) || math.IsNaN(y) {
		return 0, 0, false
	}
	return x, y, true
}

func clampUnitFloat(v float64) float64 {
	if v < -1 {
		return -1
	}
	if v > 1 {
		return 1
	}
	return v
}

// emitPetCursor 推送 pet:cursor 事件。
func (a *App) emitPetCursor(payload PetCursorPayload) {
	if a == nil || a.app == nil {
		return
	}
	a.app.Event.Emit(event.Name(petDomain, event.ActionCursor), payload)
}
