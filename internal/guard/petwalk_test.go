package guard

import (
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"testing"
)

// ---------------------------------------------------------------------------
// 护栏 19：走动边距必须大于 Go 的贴边阈值
//
// 背景（design D14）：宠物"偶尔走动"是前端 rAF 驱动的——它在渲染层用
// `PET_WALK_EDGE_MARGIN_PX` 把窗口夹在 WorkArea 内。而 Go 侧的贴边监视器
// （pet_dock.go，500ms 采样，判据是「连续两次采样位置相同」）在走动一停的瞬间
// 就会判一次"停稳"，再按 `petDockThresholdPx` 问"是不是贴边了"。
//
// 两者的失效组合是【静默】的：
//   - 若边距 ≤ 阈值（例如写成"贴着边走"的 8px），走动一停，宠物就被立刻收起——
//     用户没拖它，它自己贴到屏幕边上不见了，且 Go 侧只会记一条正常的贴边日志；
//   - 若把边距调大、阈值调小到"边距 > 阈值"不成立，同样的症状换个方向复现。
//
// 这类"两个常量之间的大小关系"没法靠编译期发现：一边在 Go 根包（px），
// 一边在 TypeScript（px），中间没有任何类型或命名约束。故用护栏把它钉住：
// 任一侧改动而破坏关系就会红。
//
// 铁律 5：两个常量任一解析不到必须 Fatal——解析失效时"关系成立"是假绿。
// ---------------------------------------------------------------------------

// TestPetWalkEdgeMarginExceedsDockThreshold 断言 frontend 的走动边距 > Go 的贴边阈值。
//
// 取值来源：
//   - Go：根包 pet_dock.go 的 `petDock*` 常量，用既有 parseGoConstValues 走 AST 取
//     （parseGoConstValues 把常量名去掉前缀后剩余的部分当 key，故
//     `petDockThresholdPx` → key `ThresholdPx`）；
//   - TS：frontend/src/lib/pet.ts 的 `PET_WALK_EDGE_MARGIN_PX`，行级正则取数值。
//
// 行级正则而非 TS 解析器：与 parity_test.go 同一取舍——不引第三方依赖，
// 脆弱性由「解析不到即 Fatal」兜住。
func TestPetWalkEdgeMarginExceedsDockThreshold(t *testing.T) {
	root := projectRoot()

	// ---- Go 侧：贴边阈值 ----
	goValues := parseGoConstValues(t, root, "petDock", "")
	thresholdRaw, ok := goValues["ThresholdPx"]
	if !ok {
		t.Fatalf("护栏未在根包解析到 petDockThresholdPx（parseGoConstValues 的 key 为 ThresholdPx，已解析到：%v）——"+
			"常量改名/移包/字面量写法变更都会让本护栏失明，请同步更新护栏解析规则", goValues)
	}
	threshold, err := strconv.Atoi(strings.TrimSpace(thresholdRaw))
	if err != nil {
		t.Fatalf("petDockThresholdPx 的取值 %q 不是纯整数字面量: %v——"+
			"写法可能已变更（例如引入了单位换算），请同步更新护栏解析规则", thresholdRaw, err)
	}
	// 阈值非正数时「边距 > 阈值」几乎必然成立，护栏会退化成永远为真的空话。
	if threshold <= 0 {
		t.Fatalf("petDockThresholdPx = %d 不是正数——此时大小关系失去约束力，请核对 pet_dock.go", threshold)
	}

	// ---- 前端侧：走动边距 ----
	margin := parseTSIntConst(t, filepath.Join(root, "frontend/src/lib/pet.ts"), "PET_WALK_EDGE_MARGIN_PX")

	t.Logf("走动边距 PET_WALK_EDGE_MARGIN_PX = %dpx，贴边阈值 petDockThresholdPx = %dpx", margin, threshold)

	if margin <= threshold {
		t.Errorf("走动边距 %dpx 不大于 Go 的贴边阈值 %dpx —— "+
			"走动一停，贴边监视器（500ms 采样 + 「连续两次位置相同」判停稳）就会把宠物判为贴边并【自动收起】，"+
			"而用户并没有拖它。请把 frontend/src/lib/pet.ts 的 PET_WALK_EDGE_MARGIN_PX 调到明显大于 %d"+
			"（design D14：取 2× 阈值 = 48px）",
			margin, threshold, threshold)
	}
}

// parseTSIntConst 从 TS 文件里取 `export const <name> = <整数>` 的整数取值。
//
// 只认「单个整数字面量」这一种写法（含可选类型标注与行尾注释）：
// 一旦改成表达式（如 `24 * 2`）、换成变量或改成字符串，这里就应该 Fatal——
// 那说明护栏的解析规则需要跟着更新，而不是静默返回一个猜测值。
// 解析到 0 条或多于 1 条都 Fatal（重复声明会让"assert"落到哪一条上变得不可预期）。
func parseTSIntConst(t *testing.T, path, name string) int {
	t.Helper()
	data := readGuardSource(t, path)

	re := regexp.MustCompile(`^export const ` + regexp.QuoteMeta(name) + `\s*(?::[^=\n]+)?=\s*(\d+)\s*(?://.*)?$`)

	var found []string
	for _, line := range strings.Split(data, "\n") {
		if m := re.FindStringSubmatch(strings.TrimSpace(line)); m != nil {
			found = append(found, m[1])
		}
	}
	switch len(found) {
	case 0:
		t.Fatalf("在 %s 中找不到 `export const %s = <整数>`——写法可能已变更，"+
			"请同步更新护栏解析规则", path, name)
	case 1:
		// 继续
	default:
		t.Fatalf("在 %s 中解析到 %d 处 `export const %s = <整数>`（取值 %v）——"+
			"重复声明会让断言落到哪一条上不可预期，请修正源码", path, len(found), name, found)
	}

	value, err := strconv.Atoi(found[0])
	if err != nil {
		t.Fatalf("%s 的 %s 取值 %q 无法转成整数: %v", path, name, found[0], err)
	}
	return value
}
