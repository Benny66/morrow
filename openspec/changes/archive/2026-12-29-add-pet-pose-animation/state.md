# 变更状态

mode: standard
档位: L（升档：用户选定「真 3D 实时渲染 GLB + WebGL」，引入 three.js 渲染通道与内置 3D 资产，跨 Go + 前端 + 资产生产三条线）
形态: 桌面客户端宠物 3D 实时渲染（Wails v3 + Vue3 + WebGL/three.js + GLB 动画）；资产侧 Blender 5.3.1 建模与动画导出
技术栈: Go 1.26 + Wails v3；Vue 3 + TypeScript + Vite；three.js（新增依赖，须登记 deps.yaml）；Blender 5.3.1 + BlenderMCP（localhost:9876）
已定口径:
  - 3D 产出形态 = 真 3D 实时渲染（GLB 动画 + 前端 WebGL）
  - 动起来规则 = anim 状态机驱动 + 待机随机轮换
  - 猫的身份 = 内置默认宠物，随应用发布
推断口径（待确认）: 参考图仅作建模参考不入库；缺 clip 回落 idle + 徽记；新增 PetKind 表示 3D 形态
验收方式: make test / make lint / make build 全绿；Go 侧槽位与镜像单测 + parity 护栏；真机确认 3D 宠物渲染与按状态切动画（待人工确认）
验收结论: 通过（含待人工确认）—— 自动化（make test / make lint / npm run build / smoke-pet / 204 条 check-pet-motion）全绿；真机覆盖渲染与状态切换；待人工确认：失焦 CPU 实测、10 次切换形象不黑屏、断资产回落
更新: 2026-12-29（归档；资产已重建为单网格蒙皮 15 clip，见 optimize-pet-cat-model D22）
