package guard

import (
	"encoding/binary"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// ---------------------------------------------------------------------------
// 护栏 18：3D 宠物的 clip 清单与资产
//
// 背景：`kind = model` 这个形态的"渲染成功"在 Go 侧没有任何痕迹——clip 名对不上、
// 资产没打包进 dist、GLB 被换成只含两个动画的版本，症状全都只是"看起来不太对"：
//
//   - clip 名与 `animations[].name` 不一致 → 运行期一个都匹配不上，全部回落 sit，
//     连一条错误日志都没有（design Risks 表里的"No symptom"项）；
//   - `frontend/public/models/` 没被 vite 带进 dist → 运行期 404，宠物悄悄退回小满；
//   - Go 下发的 `model_path` 与磁盘上的文件名各写一份 → 谁改了一个就 404。
//
// 本文件把这三件事编译成会红的检查：
//
//	TestPetModelClipsMatchGLB        GLB 的 animations[].name ↔ pet.ts 的 PET_MODEL_CLIPS（双向）
//	TestPetModelAnimClipMappingClosed 映射闭合：状态 → clip 都在清单里，轮换池与状态占用不打架
//	TestPetModelAssetFiles           两个资产文件存在、GLB ≤1.5MB、1 个 skin 且有 joints、无贴图
//	TestPetModelAssetPathsMatchGoConsts  Go 的 petModelAssetPath/petModelThumbPath ↔ 磁盘文件
//
// 铁律 5：解析到 0 个 animation / 0 个 TS 条目必须 Fatal——护栏得能感知自己瞎了，
// 否则 Blender 换一版导出格式，"clip 一致"就变成一句永远为真的空话。
// ---------------------------------------------------------------------------

const (
	// petModelGLBRel 内置 3D 猫的模型（相对项目根）。
	petModelGLBRel = "frontend/public/models/pet-cat.glb"
	// petModelThumbRel 内置 3D 猫的卡片墙缩略图（相对项目根）。
	petModelThumbRel = "frontend/public/models/pet-cat-thumb.png"
	// petModelTSRel 前端 clip 清单与映射的唯一出处。
	petModelTSRel = "frontend/src/lib/pet.ts"
	// petModelVueRel 宠物页——「哪些状态真的会被写进 anim」的唯一出处（见映射闭合用例）。
	petModelVueRel = "frontend/src/views/Pet.vue"
	// petModelGLBMaxBytes GLB 体积上限（1.5MB，design D14 的验收线）。
	// 超了先砍 clip 时长与关键帧密度，再谈压缩——不要为此引 KTX2/meshopt 解码器。
	petModelGLBMaxBytes = 1536 * 1024
)

// glbJSONChunkType 是 GLB 首个 chunk 的 type 字段（小端 "JSON"）。
const glbJSONChunkType = 0x4E4F534A

// glbManifest 是护栏关心的 GLB JSON chunk 子集。
//
// 只解这三个键：多解一个键就多一处将来会被导出选项改动打翻的脆弱点。
type glbManifest struct {
	Animations []struct {
		Name string `json:"name"`
	} `json:"animations"`
	// Skins 只解 joints：护栏要断言"确实有蒙皮且关节清单非空"，不需要关节之外的结构。
	// Images 用 RawMessage：护栏只需要知道"有没有"。
	Skins []struct {
		Joints []int `json:"joints"`
	} `json:"skins"`
	Images []json.RawMessage `json:"images"`
}

// readGLBManifest 读 GLB 并解出 JSON chunk。
//
// 手写 GLB 头解析（12 字节头 + chunk 头）而不是引第三方 glTF 库：
// 护栏只需要一个 JSON chunk，为它拉一个解码器进 go.mod 是负收益。
// 结构不合法一律 Fatal——那说明导出参数或资产文件本身坏了，不该被当成"解析不到"。
func readGLBManifest(t *testing.T, path string) glbManifest {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("护栏读不到 GLB %s: %v——资产被移动/删除，请同步更新护栏路径", path, err)
	}
	// 头部 12 字节 + 首个 chunk 头 8 字节 = 20 字节，小于它连头都读不完。
	if len(raw) < 20 {
		t.Fatalf("GLB %s 只有 %d 字节，不足以容纳文件头与首个 chunk 头", path, len(raw))
	}
	if magic := string(raw[:4]); magic != "glTF" {
		t.Fatalf("GLB %s 的 magic = %q，期望 \"glTF\"——不是 GLB 文件", path, magic)
	}
	if version := binary.LittleEndian.Uint32(raw[4:8]); version != 2 {
		t.Fatalf("GLB %s 的容器版本 = %d，期望 2（glTF 2.0）", path, version)
	}
	if declared := binary.LittleEndian.Uint32(raw[8:12]); int(declared) != len(raw) {
		t.Fatalf("GLB %s 头里的总长度 = %d，实际 %d 字节——文件被截断或拼接过", path, declared, len(raw))
	}

	chunkLen := int(binary.LittleEndian.Uint32(raw[12:16]))
	chunkType := binary.LittleEndian.Uint32(raw[16:20])
	if chunkType != glbJSONChunkType {
		t.Fatalf("GLB %s 首个 chunk 的 type = 0x%X，期望 0x%X（JSON）——导出格式已变，请同步更新护栏解析规则",
			path, chunkType, glbJSONChunkType)
	}
	if end := 20 + chunkLen; end > len(raw) {
		t.Fatalf("GLB %s 的 JSON chunk 长度 %d 超出文件范围（共 %d 字节）", path, chunkLen, len(raw))
	}

	var m glbManifest
	if err := json.Unmarshal(raw[20:20+chunkLen], &m); err != nil {
		t.Fatalf("解析 GLB %s 的 JSON chunk 失败: %v", path, err)
	}
	return m
}

// glbClipNames 取出 animations[].name 的集合。
// 0 个 animation 一律 Fatal：那时下面的双向比对会"两边都空 → 相等 → 通过"。
func glbClipNames(t *testing.T, m glbManifest) map[string]bool {
	t.Helper()
	if len(m.Animations) == 0 {
		t.Fatal("GLB 里没有任何 animation（animations[] 为空或键不存在）——" +
			"导出参数或 GLB 结构可能已变更，请同步更新护栏解析规则")
	}
	out := make(map[string]bool, len(m.Animations))
	for i, a := range m.Animations {
		if a.Name == "" {
			t.Fatalf("GLB 的第 %d 个 animation 没有 name——clip 名是前端唯一的匹配键，导出时必须带上", i)
		}
		out[a.Name] = true
	}
	return out
}

// ---------------------------------------------------------------------------
// 6.1 clip 清单一致 + 映射闭合
// ---------------------------------------------------------------------------

// TestPetModelClipsMatchGLB 双向比对 GLB 的 animations[].name 与 pet.ts 的 PET_MODEL_CLIPS。
//
// 单向比对会漏掉"TS 里多写了一个 GLB 没有的 clip"（那正是拼错字的高发形态），故两个方向都查。
func TestPetModelClipsMatchGLB(t *testing.T) {
	root := projectRoot()

	manifest := readGLBManifest(t, filepath.Join(root, petModelGLBRel))
	glbClips := glbClipNames(t, manifest)
	tsClips := parseTSStringArray(t, filepath.Join(root, petModelTSRel), "PET_MODEL_CLIPS")

	tsSet := make(map[string]bool, len(tsClips))
	for _, c := range tsClips {
		tsSet[c] = true
	}

	// 正向：GLB 里有的 clip，前端清单必须有
	for name := range glbClips {
		if !tsSet[name] {
			t.Errorf("GLB 里有 clip %q，但 pet.ts 的 PET_MODEL_CLIPS 没有它——"+
				"前端无法映射到这个动画（改 pet.ts 前请先确认资产里真的改了名）", name)
		}
	}
	// 反向：前端清单里有的 clip，GLB 必须有（拼错一个字就落在这里）
	for _, name := range tsClips {
		if !glbClips[name] {
			t.Errorf("pet.ts 的 PET_MODEL_CLIPS 里有 %q，但 GLB 的 animations 里没有同名 clip——"+
				"这个动画永远匹配不上，运行期会静默回落 sit。GLB 实际包含：%s", name, sortedKeys(glbClips))
		}
	}
}

// TestPetModelAnimClipMappingClosed 断言映射闭合（design D14 第 2 条 / D8）。
//
// 三条：
//  1. 每个 PetAnim 状态都有映射（多一条少一条都报错）；
//  2. 映射目标全在 PET_MODEL_CLIPS 里；
//  3. 待机轮换池 ⊂ 清单，且【不含被可达状态占用的 clip】。
//
// 【第 3 条为什么不是"与 PET_ANIM_CLIP 的全部取值不相交"】
// PET_ANIM_CLIP 里 review → crouch、failed → sleep 是**预置映射**，而这两个状态当前
// 没有任何代码会写进 anim（见 pet.ts 的注释与 design 开放问题 Q3）。若要求轮换池与
// 整个取值集不相交，那么"sleep/crouch 在轮换池里"就必然报错——而它们恰恰是 D8 明列的
// 6 个纯待机 clip 之一。
// D8 的原话是"排除 sit/paw-play/tilt/stretch：它们被 4 个**可达**状态占用"，故这里按
// D8 取"可达"这一层：可达集合从 Pet.vue 实际写入 anim 的状态推导（setAnim(PetAnim.X)
// 与 anim 的初值），不硬编码列表——硬编码会在状态机改动后悄悄过期。
func TestPetModelAnimClipMappingClosed(t *testing.T) {
	root := projectRoot()
	tsPath := filepath.Join(root, petModelTSRel)

	clips := map[string]bool{}
	for _, c := range parseTSStringArray(t, tsPath, "PET_MODEL_CLIPS") {
		clips[c] = true
	}

	animClip := parseTSAnimClipMap(t, tsPath, "PET_ANIM_CLIP", "PetAnim")
	states := parseTSObject(t, tsPath, "PetAnim")

	// 1. 映射必须覆盖每个状态，且不含已不存在的状态（双向）
	for state := range states {
		if _, ok := animClip[state]; !ok {
			t.Errorf("PetAnim.%s 在 PET_ANIM_CLIP 中缺映射——该状态没有可播的 clip", state)
		}
	}
	for state := range animClip {
		if _, ok := states[state]; !ok {
			t.Errorf("PET_ANIM_CLIP 里有 [PetAnim.%s]，但 PetAnim 中已无此状态——映射成了孤儿", state)
		}
	}

	// 2. 每个映射目标都在清单里
	for state, clip := range animClip {
		if !clips[clip] {
			t.Errorf("PET_ANIM_CLIP[PetAnim.%s] = %q 不在 PET_MODEL_CLIPS 里——"+
				"该状态运行期会静默回落 sit", state, clip)
		}
	}

	// 3. 轮换池 ⊂ 清单，且与"可达状态"占用的 clip 不相交
	idleClips := parseTSStringArray(t, tsPath, "PET_MODEL_IDLE_CLIPS")
	for _, c := range idleClips {
		if !clips[c] {
			t.Errorf("PET_MODEL_IDLE_CLIPS 里的 %q 不在 PET_MODEL_CLIPS 里——轮换可能选中一个不存在的动画", c)
		}
	}

	reachable := parseReachableAnimStates(t, filepath.Join(root, petModelVueRel))
	for state := range reachable {
		clip, ok := animClip[state]
		if !ok {
			// 上一步已经报过缺映射，这里不重复刷屏
			continue
		}
		for _, c := range idleClips {
			if c == clip {
				t.Errorf("待机轮换池含 %q，而它被可达状态 PetAnim.%s 占用——"+
					"轮换到它时会与状态驱动打架（看起来像卡住）。请从 PET_MODEL_IDLE_CLIPS 移出", c, state)
			}
		}
	}

	// 轮换池非空且不与自身重复：池子空掉的话"轮换"就是个永真空转。
	if len(idleClips) == 0 {
		t.Fatal("PET_MODEL_IDLE_CLIPS 解析到 0 个条目——待机轮换会静默失效，" +
			"写法可能已变更，请同步更新护栏解析规则")
	}
	seen := map[string]bool{}
	for _, c := range idleClips {
		if seen[c] {
			t.Errorf("PET_MODEL_IDLE_CLIPS 里 %q 出现多次——轮换池的重复项会让「挑一个≠当前」偏向它", c)
		}
		seen[c] = true
	}
}

// ---------------------------------------------------------------------------
// 6.2 资产存在性、体积与 Go 路径常量
// ---------------------------------------------------------------------------

// TestPetModelAssetFiles 断言两个资产文件在磁盘上、GLB 体积达标、有 1 个 skin 且无贴图。
//
// 单网格 + 1 个 Armature（skins=1、joints=34 变形骨 + root）是重建版猫的资产形态：
// 顶点色材质、不建贴图（images 仍须为 0）。skins 回归为 0 的症状是整只猫不再跟骨骼动；
// joints 为空说明蒙皮导出坏了但动画名还在——两种情况都"能加载"，所以在这里编译成会红的检查。
func TestPetModelAssetFiles(t *testing.T) {
	root := projectRoot()

	glbPath := filepath.Join(root, petModelGLBRel)
	info, err := os.Stat(glbPath)
	if err != nil {
		t.Fatalf("3D 模型资产缺失 %s: %v——frontend/public 下的资产未入库或被挪走", glbPath, err)
	}
	if info.Size() > petModelGLBMaxBytes {
		t.Errorf("GLB 体积 %d 字节超过上限 %d（1.5MB）——先砍 clip 时长与关键帧密度，别急着引解码器",
			info.Size(), petModelGLBMaxBytes)
	}

	manifest := readGLBManifest(t, glbPath)
	if len(manifest.Skins) != 1 {
		t.Errorf("GLB 里有 %d 个 skin，期望 1——单网格蒙皮资产必须带 1 个 Armature skin", len(manifest.Skins))
	} else if len(manifest.Skins[0].Joints) == 0 {
		t.Fatal("GLB 的 skin.joints 为空——蒙皮导出坏了，动画通道可能指向了不存在的骨骼，请同步更新护栏解析规则")
	}
	if len(manifest.Images) != 0 {
		t.Errorf("GLB 里有 %d 张贴图，期望 0——材质是顶点色 Principled BSDF，不建贴图也不建 UV", len(manifest.Images))
	}
	if len(manifest.Animations) == 0 {
		t.Fatal("GLB 里没有任何 animation——导出参数可能已变更，请同步更新护栏解析规则")
	}

	thumbPath := filepath.Join(root, petModelThumbRel)
	thumbInfo, err := os.Stat(thumbPath)
	if err != nil {
		t.Fatalf("缩略图资产缺失 %s: %v——卡片墙会退回无图占位", thumbPath, err)
	}
	if thumbInfo.Size() == 0 {
		t.Errorf("缩略图 %s 是空文件", thumbPath)
	}
}

// TestPetModelAssetPathsMatchGoConsts 把"Go 下发给前端的路径"与"磁盘上的文件"绑死。
//
// 两者的漂移不会编译失败、不会有 Go 侧报错：前端拿到一个 404 的 URL，宠物悄悄退回小满
// （只有一行 warn）。故用 Go 的常量本身去磁盘上找文件——改成什么名就得有什么文件。
func TestPetModelAssetPathsMatchGoConsts(t *testing.T) {
	root := projectRoot()
	goDir := filepath.Join(root, "internal/service")

	cases := []struct {
		name   string
		prefix string
		// 常量名去掉前缀后剩下的键（parseGoConstValues 的约定）
		key string
	}{
		{name: "3D 模型 GLB", prefix: "petModelAsset", key: "Path"},
		{name: "3D 模型缩略图", prefix: "petModelThumb", key: "Path"},
	}

	for _, c := range cases {
		values := parseGoConstValues(t, goDir, c.prefix, "")
		rel, ok := values[c.key]
		if !ok {
			t.Fatalf("%s：internal/service 里没解析到 %s%s 常量——命名约定或写法可能已变更，"+
				"请同步更新护栏解析规则", c.name, c.prefix, c.key)
		}
		if strings.TrimSpace(rel) == "" {
			t.Errorf("%s：%s%s 是空字符串——前端会拼出一个指向站点根的 URL", c.name, c.prefix, c.key)
			continue
		}
		if strings.HasPrefix(rel, "/") || strings.Contains(rel, "..") {
			t.Errorf("%s：%s%s = %q 必须是 frontend/public 下的相对路径（前端用 new URL(值, baseURI) 解析）",
				c.name, c.prefix, c.key, rel)
			continue
		}
		onDisk := filepath.Join(root, "frontend/public", filepath.FromSlash(rel))
		if _, err := os.Stat(onDisk); err != nil {
			t.Errorf("%s：Go 下发 %s = %q，但磁盘上没有 %s ——"+
				"运行期会 404 并静默退回内置形象", c.name, c.prefix+c.key, rel, onDisk)
		}
	}
}

// ---------------------------------------------------------------------------
// TS 解析辅助（沿用 parity_test.go 的行级正则，不引 TS 解析器）
// ---------------------------------------------------------------------------

// parseTSStringArray 解析 `export const <name> = ['a', 'b'] as const` 这类字符串数组常量。
// 单行与多行写法都支持；解析到 0 个条目即 Fatal（护栏要能感知自己瞎了）。
func parseTSStringArray(t *testing.T, path, name string) []string {
	t.Helper()
	data := readGuardSource(t, path)

	startRe := regexp.MustCompile(`^export const ` + regexp.QuoteMeta(name) + `\s*(?::[^=\n]+)?=\s*\[`)

	var body strings.Builder
	inBlock := false
	closed := false
	for _, line := range strings.Split(data, "\n") {
		trimmed := strings.TrimSpace(line)
		if !inBlock {
			if !startRe.MatchString(trimmed) {
				continue
			}
			inBlock = true
			// 只保留 `[` 之后的部分：单行数组的全部内容就落在这一行
			trimmed = trimmed[strings.Index(trimmed, "[")+1:]
		}
		if strings.HasPrefix(trimmed, "//") {
			continue
		}
		if i := strings.Index(trimmed, "]"); i >= 0 {
			body.WriteString(trimmed[:i])
			closed = true
			break
		}
		body.WriteString(trimmed)
		body.WriteString("\n")
	}
	if !inBlock {
		t.Fatalf("在 %s 中找不到 `export const %s = [`——写法可能已变更，请同步更新护栏解析规则",
			path, name)
	}
	if !closed {
		t.Fatalf("在 %s 中 %s 的数组没有闭合的 `]`——写法可能已变更，请同步更新护栏解析规则", path, name)
	}

	strRe := regexp.MustCompile(`'([^']*)'|"([^"]*)"`)
	var out []string
	for _, m := range strRe.FindAllStringSubmatch(body.String(), -1) {
		if m[1] != "" {
			out = append(out, m[1])
			continue
		}
		out = append(out, m[2])
	}
	if len(out) == 0 {
		t.Fatalf("%s 的 %s 解析到 0 个条目——写法可能已变更，请同步更新护栏解析规则", path, name)
	}
	return out
}

// parseTSAnimClipMap 解析 `export const PET_ANIM_CLIP: Record<...> = { [PetAnim.Idle]: 'sit', ... }`。
//
// 计算键（`[PetAnim.Idle]:`）不是标识符键，parity_test.go 的 parseTSObject 认不出来，
// 故单写一条受约束的正则；脆弱性同样由「解析不到即 Fatal」兜住。
func parseTSAnimClipMap(t *testing.T, path, objName, keyPrefix string) map[string]string {
	t.Helper()
	data := readGuardSource(t, path)

	startRe := regexp.MustCompile(`^export const ` + regexp.QuoteMeta(objName) + `\s*(?::[^=\n]+)?=\s*\{`)
	entryRe := regexp.MustCompile(`^\[` + regexp.QuoteMeta(keyPrefix) + `\.([A-Za-z0-9_]+)\]\s*:\s*(?:'([^']*)'|"([^"]*)")\s*,?\s*$`)

	out := map[string]string{}
	inBlock := false
	for _, line := range strings.Split(data, "\n") {
		trimmed := strings.TrimSpace(line)
		if !inBlock {
			if startRe.MatchString(trimmed) {
				inBlock = true
			}
			continue
		}
		if strings.HasPrefix(trimmed, "}") {
			break
		}
		if strings.HasPrefix(trimmed, "/") || strings.HasPrefix(trimmed, "*") {
			continue
		}
		m := entryRe.FindStringSubmatch(trimmed)
		if m == nil {
			continue
		}
		if m[2] != "" {
			out[m[1]] = m[2]
			continue
		}
		out[m[1]] = m[3]
	}
	if !inBlock {
		t.Fatalf("在 %s 中找不到 `export const %s = {`——写法可能已变更，请同步更新护栏解析规则",
			path, objName)
	}
	if len(out) == 0 {
		t.Fatalf("%s 的 %s 解析到 0 个条目——写法可能已变更，请同步更新护栏解析规则", path, objName)
	}
	return out
}

// parseReachableAnimStates 从 Pet.vue 推导"真的会被写进 anim 的状态"集合。
//
// 两条来源：setAnim(PetAnim.X) 的调用点与 anim 的初值（ref<PetAnimValue>(PetAnim.X)）。
// 只认字面量实参：本仓的 setAnim 是写 anim 的唯一收口（tasks 4.4），实参全是枚举常量；
// 若哪天改成传变量，这里会解析到 0 个而 Fatal——那正是该来改护栏的时候。
func parseReachableAnimStates(t *testing.T, vuePath string) map[string]bool {
	t.Helper()
	src := readGuardSource(t, vuePath)

	pats := []*regexp.Regexp{
		regexp.MustCompile(`setAnim\(\s*PetAnim\.([A-Za-z0-9_]+)`),
		regexp.MustCompile(`ref<PetAnimValue>\(\s*PetAnim\.([A-Za-z0-9_]+)\s*\)`),
	}
	out := map[string]bool{}
	for _, re := range pats {
		for _, m := range re.FindAllStringSubmatch(src, -1) {
			out[m[1]] = true
		}
	}
	if len(out) == 0 {
		t.Fatal("未能从 Pet.vue 解析到任何写入 anim 的状态（setAnim(PetAnim.X)）——" +
			"写法可能已变更，请同步更新护栏解析规则")
	}
	return out
}

// sortedKeys 返回集合的稳定有序键列表（错误信息里要可读、可比对）。
func sortedKeys(set map[string]bool) string {
	keys := make([]string, 0, len(set))
	for k := range set {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return strings.Join(keys, ", ")
}
