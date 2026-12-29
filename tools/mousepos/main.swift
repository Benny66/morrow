// 全局光标位置采样器（macOS 专用，零第三方依赖、零 cgo）。
//
// 【为什么需要它】Morrow 的宠物是一个透明置顶小窗，默认 0.5× 下画布只有 96×104。
// 只靠窗内 mousemove 时，光标从猫旁边经过不会有任何反应——用户真机验收原话
// 「鼠标滑过，猫咪宠物没有和我互动（从猫旁边经过）」。
// Wails v3 没有公开的全局光标位置 API，自写 NSEvent cgo 会破坏纯 Go SQLite 构建；
// 故用一个独立的 Swift 小工具采样 Quartz 的「最近一次鼠标事件坐标」，stdout 每行
// 输出 `x y`，由 Go 侧读取并按与宠物窗口的距离换算成 gaze/hover 事件。
//
// 【为什么不需要辅助功能权限】CGEvent(source: nil) 读的是系统最近一次事件的只读快照，
// 不像 CGEventTap 那样需要 Accessibility 授权；实测在默认沙箱下直接可用。
// 代价是它只能"轮询最后位置"而非"监听每一次移动"，25Hz 对桌面宠物的转头足够。

import CoreGraphics
import Foundation

/// 采样间隔（微秒）：25Hz。再高对转头观感没有收益，只会多烧 CPU。
private let intervalUS: useconds_t = 40_000

/// 所有在线显示器的边界并集，用来排除偶发的无效坐标（如 (-1e6, -1e6)）。
private func activeDisplayBounds() -> [CGRect] {
  var count: UInt32 = 0
  CGGetActiveDisplayList(16, nil, &count)
  var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
  CGGetActiveDisplayList(16, &ids, &count)
  return ids.map(CGDisplayBounds)
}

private let displays = activeDisplayBounds()
private var last = CGPoint(x: -1, y: -1)

while true {
  // 【不要按 event.type 过滤】CGEvent(source: nil) 在系统空闲时返回的是 type=0 的
  // null 事件，但它的 location 仍是当前光标位置（实测）；按 type>=1 过滤会恒无输出。
  if let point = CGEvent(source: nil)?.location,
     point.x.isFinite && point.y.isFinite,
     displays.contains(where: { $0.insetBy(dx: -100, dy: -100).contains(point) }),
     abs(point.x - last.x) >= 1 || abs(point.y - last.y) >= 1 {
    last = point
    // 保留一位小数即可：Go 侧按像素距离判定邻近，不需要亚像素精度。
    print(String(format: "%.1f %.1f", point.x, point.y))
    fflush(stdout)
  }
  usleep(intervalUS)
}
