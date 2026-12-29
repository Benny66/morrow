#!/usr/bin/env bash
# ==========================================================================
# smoke-pet-model.sh — 3D 宠物（kind = model）冒烟
# --------------------------------------------------------------------------
# 为什么需要它：3D 渲染成不成功，【在 Go 侧没有任何痕迹】——前端只打了两行日志
# （成功一条 info、失败一条 warn）。没有这个脚本，「默认启动能看到 3D 猫」就只能
# 靠人肉看一眼；而资产漏打包、clip 名写错、Go 路径与磁盘漂移这三类失效，症状
# 都是【安静地退回小满】，不报错也不崩溃。
#
# 断言（数据目录的 app.log，都针对本次运行新写入的内容）：
#   1. 有「宠物 3D 模型已就绪」——渲染通道真的跑通了（fetch + 解析 + 首帧）；
#   2. 没有「已退回内置形象」——Pet.vue 的 7 条回退文案共用这个短语，
#      出现任意一条都说明这次启动其实是回落到了小满。
#
# 【为什么用隔离的数据目录（沙箱 HOME），不像 smoke.sh 那样用真实数据目录】
#   a) 真实 config.json 里的 pet_pack_id 是用户自己的选择（可能正是小满或某个图集包），
#      拿它来验 3D 渲染，会因为「用户没选 3D」而红——那不是回归；
#   b) app.log 是追加写的：真实目录里留着上一轮的「已退回内置形象」，
#      就再也无法断言「本次没有回退」（反之亦然，旧的一行「已就绪」会让断言假绿）；
#   c) 顺带的好处：冒烟不再往用户真实数据库里写东西。
#   隔离方式只需一个临时 HOME（数据目录的唯一真相是 os.UserConfigDir()，
#   见 internal/appdir），全新配置的默认宠物包就是 builtin-cat（3D 猫），
#   验的正是「新装用户默认看到什么」。
#
# 【单实例守卫】本仓开了 SingleInstance（见 main.go）：如果已有 Morrow 在跑，
# 第二次启动会立刻退出并把窗口唤到前台。本脚本不会去 kill 用户的进程——
# 遇到这种情况直接失败并指名原因。
#
# 退出码非 0 即失败。可重复执行。
# ==========================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

# shellcheck source=lib/wails3-common.sh
. "$ROOT/scripts/lib/wails3-common.sh"

APP_NAME="$(bc_read_info productName)"
if [ -z "$APP_NAME" ]; then
  echo "错误：无法从 build/config.yml 的 info 段读取 productName" >&2
  exit 1
fi
VERSION="$(bc_version)"

# 平台相关的二进制路径与数据目录（相对沙箱 HOME 的那一份）。
# 沙箱 HOME 落在 build/bin/ 下：那里已被 gitignore（见 .gitignore），
# 且是构建产物所在的临时区，清掉不会碰到任何源资产。
BIN=""
case "$(uname -s)" in
  Darwin)
    BIN="build/bin/${APP_NAME}.app/Contents/MacOS/${APP_NAME}"
    SANDBOX="$ROOT/build/bin/smoke-pet"
    DATA_REL="Library/Application Support/${APP_NAME}"
    ;;
  Linux)
    BIN="build/bin/${APP_NAME}"
    SANDBOX="$ROOT/build/bin/smoke-pet"
    DATA_REL=".config/${APP_NAME}"
    ;;
  MINGW*|MSYS*|CYGWIN*)
    BIN="build/bin/${APP_NAME}.exe"
    SANDBOX="$ROOT/build/bin/smoke-pet"
    DATA_REL="AppData/Roaming/${APP_NAME}"
    ;;
  *)
    echo "不支持的平台: $(uname -s)" >&2
    exit 1
    ;;
esac
SANDBOX_HOME="$SANDBOX/home"
DATA_DIR="$SANDBOX_HOME/$DATA_REL"
SMOKE_LOG="$SANDBOX/stdout.log"
SMOKE_PASS=0

cleanup() {
  if [ -n "${APP_PID:-}" ] && kill -0 "$APP_PID" 2>/dev/null; then
    kill "$APP_PID" 2>/dev/null || true
    sleep 1
    kill -9 "$APP_PID" 2>/dev/null || true
  fi
  # 通过时把沙箱整棵清掉（可重复执行要求的幂等）；失败时留下现场供排查。
  if [ "$SMOKE_PASS" = "1" ]; then
    rm -rf "$SANDBOX"
    echo "已清理残留进程与沙箱"
  else
    echo "沙箱保留供排查：$SANDBOX" >&2
  fi
}
trap cleanup EXIT

# ---- 1. 构建（经 build.sh，与真实交付路径一致：前端产物 + 资产一起进二进制）----
# 模型资产在 frontend/public/models 下，走 vite 的 publicDir 复制进 dist，
# 再被根包 //go:embed 进产物——跳过构建就验不到"资产真的跟着产物走"。
echo "==> 构建 ${APP_NAME} ${VERSION} ..."
bash scripts/build.sh >/dev/null

if [ ! -f "$BIN" ]; then
  echo "错误：构建产物不存在 $BIN" >&2
  exit 1
fi

# ---- 2. 准备沙箱数据目录 ----
rm -rf "$SANDBOX"
mkdir -p "$SANDBOX_HOME"

# ---- 3. 启动（HOME 指向沙箱；XDG_CONFIG_HOME 一并覆盖以跨平台）----
echo "==> 启动二进制（沙箱数据目录）..."
HOME="$SANDBOX_HOME" XDG_CONFIG_HOME="$SANDBOX_HOME/.config" "$BIN" > "$SMOKE_LOG" 2>&1 &
APP_PID=$!

# ---- 4. 断言进程存活 ----
sleep 4
if ! kill -0 "$APP_PID" 2>/dev/null; then
  echo "错误：进程启动后立即退出。常见原因：" >&2
  echo "      · 已有 Morrow 实例在运行（单实例锁会阻止二次启动，本脚本不会替你 kill 它）；" >&2
  echo "      · 构建产物与当前平台不匹配。日志如下：" >&2
  cat "$SMOKE_LOG" >&2
  exit 1
fi
echo "✓ 进程存活 (pid $APP_PID)"

# ---- 5. 断言 startup 链路走通（与 smoke.sh 同一组客观证据）----
sleep 1
if [ ! -f "$DATA_DIR/config.json" ]; then
  echo "错误：沙箱里没有 config.json，startup 链路可能未走通（或没读沙箱 HOME）" >&2
  exit 1
fi
echo "✓ config.json 已落盘"

if [ ! -f "$DATA_DIR/${APP_NAME}.db" ]; then
  echo "错误：沙箱里没有数据库文件" >&2
  exit 1
fi
echo "✓ 数据库文件已落盘"

# 沙箱是空目录，app.log 里的每一行都是本次运行写的——不需要按偏移切片。
APP_LOG="$DATA_DIR/app.log"
if [ ! -f "$APP_LOG" ]; then
  echo "错误：app.log 未落盘" >&2
  exit 1
fi

# ---- 6. 等「3D 模型已就绪」出现（轮询而非定长 sleep）----
# 模型是宠物窗口挂载后【动态 import】three.js 再 fetch + 解析的：
# 打包产物首帧 + 600KB 依赖 + 200KB GLB，慢的时候要几秒。定长 sleep 要么白等、
# 要么在慢机器上假红。
READY_PHRASE="宠物 3D 模型已就绪"
READY=0
WAITED=0
while [ "$WAITED" -lt 40 ]; do
  if grep -aq "$READY_PHRASE" "$APP_LOG"; then
    READY=1
    break
  fi
  # 进程中途死掉就别再等满 40 秒了
  if ! kill -0 "$APP_PID" 2>/dev/null; then
    break
  fi
  sleep 1
  WAITED=$((WAITED + 1))
done

if [ "$READY" != "1" ]; then
  echo "错误：等了 ${WAITED} 秒，app.log 里没有「${READY_PHRASE}」。" >&2
  echo "      ——3D 渲染通道没跑通（资产没进产物 / 路径 404 / WebGL 不可用 / 宠物包不是 3D 猫）。" >&2
  echo "      沙箱 app.log 末尾 20 行：" >&2
  tail -20 "$APP_LOG" >&2 || true
  echo "      进程 stdout/stderr 末尾 20 行：" >&2
  tail -20 "$SMOKE_LOG" >&2 || true
  exit 1
fi
echo "✓ app.log 出现「${READY_PHRASE}」（第 ${WAITED} 秒）"

# ---- 7. 断言没有回退日志 ----
# Pet.vue 的 7 条失败路径（fetch 失败 / 解析失败 / 无 WebGL / 无可用 clip /
# 路径为空 / 画布未就绪 ...）文案里都带这个短语，grep 一处即可覆盖全部。
FALLBACK_PHRASE="已退回内置形象"
if grep -aq "$FALLBACK_PHRASE" "$APP_LOG"; then
  echo "错误：app.log 里出现「${FALLBACK_PHRASE}」——模型渲染失败并回落了内置形象。" >&2
  echo "      命中行如下：" >&2
  grep -a "$FALLBACK_PHRASE" "$APP_LOG" >&2
  exit 1
fi
echo "✓ app.log 无「${FALLBACK_PHRASE}」（没有回退到小满）"

SMOKE_PASS=1
echo ""
echo "3D 宠物冒烟通过 ✓"
