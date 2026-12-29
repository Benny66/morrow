package service

// 桌面宠物的素材包读取与导入。
//
// 【为什么走文件系统而不是数据库】宠物素材是「用户从外部装进来的资源包」：
//   - 它跟着 pet.json 与 spritesheet.webp 走，本身就有目录结构，
//     复制进数据目录后就是一个自洽的包；
//   - 它不参与任何业务查询（没有按条件筛选、没有跨表关联），
//     落成一张表只会多一层迁移与同步负担；
//   - 复用 ~/.codex/pets 的前提是【只读同一个目录】——把它搬进 SQLite 之后，
//     用户在 Codex 客户端里换宠物，本应用还得重新扫一遍，反而更复杂。
//
// 故本文件里没有一行 gorm：宠物的真相就是磁盘上的目录。
//
// 三种素材来源统一成一个 PetPack 视图（见 PetPack 注释）：
//   - builtin：内置（3D 猫是 kind=model 的 GLB 静态资产，小满是程序化绘制），没有精灵图；
//   - codex：直接复用 ~/.codex/pets/<id>/pet.json（只读，不修改该目录）；
//   - imported：用户手动导入，复制到 <数据目录>/pets/<id>/ 后由本服务接管。

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"log/slog"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"morrow/internal/appdir"
	"morrow/internal/apperr"
	"morrow/internal/config"
)

// 宠物素材来源（单一真相）。前端只做展示，不据此分支。
const (
	// PetSourceBuiltin 内置的程序化绘制形象。
	PetSourceBuiltin = "builtin"
	// PetSourceCodex 复用 Codex 客户端的宠物包（只读）。
	PetSourceCodex = "codex"
	// PetSourceImported 用户手动导入、已复制进数据目录的宠物包。
	PetSourceImported = "imported"
)

// 宠物素材形态（单一真相）：决定【怎么画】，与 PetSource*（包从哪来）正交。
//
// 为什么必须分开：source 回答「这个包是内置的、Codex 的、还是导入的」，
// kind 回答「它是一张图还是一张图集」。两者可以任意组合——例如将来
// Codex 目录里出现单图包，就是 source=codex + kind=image；
// 若把形态塞进 source，这两件事就再也没法同时表达。
const (
	// PetKindBuiltin 程序化绘制（前端 SVG），没有任何素材文件。
	PetKindBuiltin = "builtin"
	// PetKindSprite 8 列 × 9 行图集，按行取动作（codexpet 生态的约定）。
	PetKindSprite = "sprite"
	// PetKindImage 单张静态图 + 前端程序化动效（用户在设置页传一张图得到的形态）。
	PetKindImage = "image"
	// PetKindModel 3D 模型（GLB），前端用 three.js 实时渲染并播放动画。
	// 素材是随应用发布的静态资产（见 petModelAssetPath），不走 base64 通道。
	PetKindModel = "model"
)

// 单图素材包的槽位名（单一真相）：清单里的 images 键名与绑定方法的 slot 参数共用。
const (
	// PetSlotIdle 待机主图。单图包必须提供，缺它这个包不成立。
	PetSlotIdle = "idle"
	// PetSlotHappy 庆祝图（可选）。缺失时前端用主图 + 庆祝徽记表达。
	PetSlotHappy = "happy"
	// PetSlotBlink 闭眼图（可选）。与主图同源、仅眼部不同，用于眨眼。
	PetSlotBlink = "blink"
)

// 宠物包的约定文件名与限制。
const (
	// petManifestFile 宠物包清单文件名（codexpet 生态的约定）。
	petManifestFile = "pet.json"
	// petSheetFile 默认精灵图文件名，也是导入后的统一落名（扩展名沿用源文件）。
	petSheetFile = "spritesheet.webp"
	// petPacksDirName 应用数据目录下存放导入宠物包的子目录名。
	petPacksDirName = "pets"
	// maxPetSpriteBytes 精灵图大小上限（8MB）。
	//
	// 为什么要卡：精灵图经绑定方法以 base64 字符串（约 1.33×）过 JSON 送到前端，
	// 一个几十 MB 的图集会让 IPC 直接卡死窗口，而且 base64 串还会进日志/错误详情。
	// 正常 v1 图集（1536×1872 webp）只有几百 KB，8MB 已是宽松上限。
	maxPetSpriteBytes = 8 << 20
	// maxPetIDLength 宠物包 ID 长度上限：ID 直接当目录名用，过长会撞系统路径限制。
	maxPetIDLength = 64
)

// 内置 3D 宠物包的静态资产路径（单一真相）。
//
// 【为什么由 Go 下发、前端不硬编码】这两个路径是"Go 说有哪些资产"与"磁盘上真有这些文件"
// 之间的接缝：前端只消费 PetPack.ModelPath/ModelThumbPath，护栏再把这里的常量值
// 与 frontend/public/ 下的实际文件绑死（把它们挪走或改名都会变红）。
// 路径相对前端静态根（vite 的 publicDir = frontend/public），故不带 public/ 前缀。
//
// 【命名不要改】护栏按命名约定取常量值（parseGoConstValues 的前缀匹配），
// 改名会让那条护栏取不到值而 Fatal。
const (
	// petModelAssetPath 内置 3D 猫的 GLB 模型相对路径。
	petModelAssetPath = "models/pet-cat.glb"
	// petModelThumbPath 内置 3D 猫的卡片墙缩略图相对路径（透明底 PNG）。
	petModelThumbPath = "models/pet-cat-thumb.png"
)

// codexPetsRelativePath 是 Codex 客户端宠物包相对用户主目录的位置（只读复用）。
var codexPetsRelativePath = filepath.Join(".codex", "pets")

// 单图动效的默认值与合法区间。
//
// 上限而不是"随便填"：这两个数字直接乘进 CSS 变换，用户手改清单写成 5
// 会让宠物在屏幕上抽风；越界一律回落默认值（与 PetScaleValue 的取舍一致）。
const (
	// defaultPetMotionBob 默认呼吸幅度（占画面高度的 2%，肉眼可见但不夸张）。
	defaultPetMotionBob = 0.02
	// maxPetMotionBob 呼吸幅度上限（8%）。
	maxPetMotionBob = 0.08
	// defaultPetMotionSway 默认摇摆倍数（1 = 基准角度）。
	defaultPetMotionSway = 1.0
	// maxPetMotionSway 摇摆倍数上限（2 = 基准角度的两倍）。
	maxPetMotionSway = 2.0
)

// PetPack 是一个可用的宠物素材包。
//
// 三种来源（builtin / codex / imported）在界面上是同一个下拉框里的选项，
// 故统一成本结构；前端据 HasSprite 决定用 canvas 画图集还是用内置 SVG。
type PetPack struct {
	// ID 素材包标识，也是目录名（导入后不可变）。
	ID string `json:"id"`
	// Name 展示名（pet.json 的 displayName，缺失时回落为 ID）。
	Name string `json:"name"`
	// Description 一句话说明，可为空。
	Description string `json:"description"`
	// Source 来源，取值见 PetSource* 常量。
	Source string `json:"source"`
	// Kind 形态，取值见 PetKind* 常量。前端据此决定渲染方式，
	// 【不要】再用 HasSprite 反推形态——单图包也没有「精灵图」。
	Kind string `json:"kind"`
	// SpritePath 精灵图在素材包目录内的相对路径；空表示没有图集（builtin / image）。
	SpritePath string `json:"sprite_path"`
	// HasSprite 是否真的有可用图集（仅 sprite 形态可能为 true）。
	//
	// 保留它是为了不让既有调用方（含设置页脚注文案）因新增 kind 而失效；
	// 新代码请判 Kind。
	HasSprite bool `json:"has_sprite"`
	// Slots 单图包实际提供的槽位（取值见 PetSlot* 常量，按 idle/happy/blink 顺序）。
	// 仅 image 形态非空；sprite 与 builtin 恒为空。
	Slots []string `json:"slots,omitempty"`
	// Motion 程序化动效参数（已归一化，前端直接消费，不再自己夹取）。
	// 仅 image 形态有意义。
	Motion PetMotion `json:"motion"`
	// ModelPath 3D 模型在前端静态根下的相对路径；空表示没有模型（只有 model 形态非空）。
	//
	// 前端用 new URL(pack.model_path, document.baseURI) 组地址，不要自己拼字符串。
	ModelPath string `json:"model_path,omitempty"`
	// ModelThumbPath 模型包在卡片墙上的静态缩略图相对路径（透明底 PNG）。
	// 仅 model 形态非空——缩略图是离线渲的静态图，不为它初始化 WebGL。
	ModelThumbPath string `json:"model_thumb_path,omitempty"`
}

// PetMotion 是单图形态的程序化动效参数。
//
// 【为什么由后端下发而不是让前端读清单】清单是用户可写的 JSON，
// 前端若自己去读就会多出一条"解析素材包"的路径；而这里已经在解析了，
// 顺手归一化后随 PetPack 一起给出去，前端只消费数字。
type PetMotion struct {
	// Bob 呼吸的纵向幅度（相对高度的比例）。
	Bob float64 `json:"bob"`
	// Sway 摇摆幅度的倍数（1 = 默认角度）。
	Sway float64 `json:"sway"`
}

// petManifest 是 pet.json 里本服务关心的字段。
//
// 【字段缺失一律给兜底，不因缺字段失败】实测不同的宠物包写法并不统一
// （有的没有 spriteVersionNumber、有的用 display_name/spritesheet_path 下划线写法），
// 把它们当作错误只会让用户「导入了却看不到」。故解析走 map + 别名兜底，
// 见 parsePetManifest。
type petManifest struct {
	// ID 素材包 ID。
	ID string `json:"id"`
	// DisplayName 展示名。
	DisplayName string `json:"displayName"`
	// Description 说明。
	Description string `json:"description"`
	// Kind 形态（sprite / image）。缺失视为 sprite——老包全部属于这种情况。
	Kind string `json:"kind,omitempty"`
	// Images 单图形态的槽位 → 相对路径（键为 idle/happy/blink）。
	Images map[string]string `json:"images,omitempty"`
	// Motion 单图形态的程序化动效参数（原样保留，读取时归一化）。
	Motion map[string]float64 `json:"motion,omitempty"`
	// SpriteVersionNumber 图集版本号。本服务不校验版本（只支持 v1 的 8×9 布局），
	// 但会原样写回导入后的清单，保留来源信息。
	SpriteVersionNumber int `json:"spriteVersionNumber,omitempty"`
	// SpritesheetPath 图集相对路径，缺省时按约定文件名探测。
	SpritesheetPath string `json:"spritesheetPath,omitempty"`
}

// petRoot 是一个宠物包根目录及其来源标记。
type petRoot struct {
	dir    string
	source string
}

// ---------------------------------------------------------------------------
// 列出素材包
// ---------------------------------------------------------------------------

// ListPetPacks 返回全部可用宠物包：内置项 + 数据目录里的导入项 + Codex 目录里的项。
//
// 同名 ID 以后者为准——顺序是「先 codex、后 imported」，故导入的包会覆盖同 ID 的
// codex 包（用户手动导入的意图更明确，应当生效）。
// 目录不存在不算错误：绝大多数用户没有装过宠物，那是正常状态而不是故障。
func (s *Service) ListPetPacks(appName string) ([]PetPack, error) {
	roots, err := s.petRoots(appName)
	if err != nil {
		return nil, err
	}

	// key 为 ID：后扫到的同名包覆盖先扫到的（见函数注释里的优先级）。
	byID := map[string]PetPack{}
	for _, root := range roots {
		for _, pack := range listPetPacksIn(root) {
			byID[pack.ID] = pack
		}
	}

	out := make([]PetPack, 0, len(byID)+2)
	// 两个内置包固定排在前面，顺序写死（不随 map 遍历变化）：
	// 3D 猫是全新安装的默认，小满紧随其后。
	out = append(out, builtinCatPetPack(), builtinSproutPetPack())
	// 分组输出：内置 → 导入的 → Codex 复用的，各自按名称排序。
	// 固定顺序是为了让下拉框在多次打开之间不跳动（map 遍历顺序是随机的）。
	for _, source := range []string{PetSourceImported, PetSourceCodex} {
		group := make([]PetPack, 0, len(byID))
		for _, pack := range byID {
			if pack.Source == source {
				group = append(group, pack)
			}
		}
		sort.Slice(group, func(i, j int) bool {
			if group[i].Name == group[j].Name {
				return group[i].ID < group[j].ID
			}
			return group[i].Name < group[j].Name
		})
		out = append(out, group...)
	}
	return out, nil
}

// GetPetPack 返回单个素材包的元信息；找不到时返回 nil（不是错误）。
//
// 【为什么需要它】前端要知道"这个包该按哪种形态画"，而形态不是配置项、
// 是磁盘上的清单说了算。让宠物窗口每 4 秒轮询时顺带扫一遍全部目录太浪费，
// 故只在形象 ID 变化时按 ID 取一次。
func (s *Service) GetPetPack(appName, packID string) (*PetPack, error) {
	id := sanitizePetID(packID)
	if id == "" {
		return nil, apperr.Validation("宠物包 ID 非法")
	}
	// 内置包不出现在任何素材目录里（也没有目录），只能在这里分发。
	if pack, ok := builtinPetPackByID(id); ok {
		return &pack, nil
	}

	roots, err := s.petRoots(appName)
	if err != nil {
		return nil, err
	}
	// 与 GetPetImage 同序（导入的包优先）。
	for i := len(roots) - 1; i >= 0; i-- {
		dir := filepath.Join(roots[i].dir, id)
		if !isInside(dir, roots[i].dir) {
			continue
		}
		pack, ok := readPetPack(dir, roots[i].source)
		if !ok || pack.ID != id {
			continue
		}
		return &pack, nil
	}
	return nil, nil
}

// isBuiltinPackID 判断 id 是否是内置包的保留 ID（3D 猫与小满两个都算）。
//
// 【为什么要有它】内置 ID 是保留字：任何判定"这个 ID 是不是内置包"的地方都必须
// 【两个都算】。只判其中一个的症状是——用户导入一个叫 builtin 的图集包，
// 结果被当成小满，或 GetPetImage 放它进了素材读取分支。判定收口在这一处（铁律 1）。
func isBuiltinPackID(id string) bool {
	return id == config.DefaultPetPackID || id == config.SproutPetPackID
}

// builtinPetPackByID 按内置 ID 分发到对应的内置包；非内置 ID 返回 false。
func builtinPetPackByID(id string) (PetPack, bool) {
	if !isBuiltinPackID(id) {
		return PetPack{}, false
	}
	if id == config.SproutPetPackID {
		return builtinSproutPetPack(), true
	}
	return builtinCatPetPack(), true
}

// builtinCatPetPack 返回内置的 3D 猫宠物包（默认包）。
//
// 它带 ModelPath/ModelThumbPath：模型是随应用发布的静态资产，由 Go 下发路径、
// 前端用 new URL(...) 组地址去取（见 petModelAssetPath 的注释）。
func builtinCatPetPack() PetPack {
	return PetPack{
		ID:             config.DefaultPetPackID,
		Name:           "小猫",
		Description:    "内置的 3D 小猫，实时渲染，会自己换姿态",
		Source:         PetSourceBuiltin,
		Kind:           PetKindModel,
		SpritePath:     "",
		HasSprite:      false,
		ModelPath:      petModelAssetPath,
		ModelThumbPath: petModelThumbPath,
	}
}

// builtinSproutPetPack 返回内置的程序化绘制形象「小满」（无素材文件）。
//
// 它的名字与描述沿用原内置包的内容：这是老用户一直看到的那个形象，
// 只是默认包换成了 3D 猫之后它需要自己的 ID（见 config.SproutPetPackID 的注释）。
func builtinSproutPetPack() PetPack {
	return PetPack{
		ID:          config.SproutPetPackID,
		Name:        "内置小宠",
		Description: "程序化绘制的占位形象，无需任何素材文件",
		Source:      PetSourceBuiltin,
		Kind:        PetKindBuiltin,
		SpritePath:  "",
		HasSprite:   false,
	}
}

// petRoots 返回宠物包根目录列表（顺序即优先级：codex 在前，导入的在后并覆盖之）。
func (s *Service) petRoots(appName string) ([]petRoot, error) {
	dataDir, err := appdir.Dir(appName)
	if err != nil {
		return nil, apperr.Wrap(err)
	}
	roots := make([]petRoot, 0, 2)
	// Codex 目录排在前：它可能不存在，且优先级低于导入的包。
	if home, homeErr := os.UserHomeDir(); homeErr == nil && strings.TrimSpace(home) != "" {
		roots = append(roots, petRoot{dir: filepath.Join(home, codexPetsRelativePath), source: PetSourceCodex})
	}
	roots = append(roots, petRoot{dir: filepath.Join(dataDir, petPacksDirName), source: PetSourceImported})
	return roots, nil
}

// listPetPacksIn 扫描一个根目录下的全部宠物包。目录不存在/不可读时返回空切片。
func listPetPacksIn(root petRoot) []PetPack {
	entries, err := os.ReadDir(root.dir)
	if err != nil {
		// 目录不存在是常态（用户没装过宠物），不打扰用户、也不必报错。
		return nil
	}
	out := make([]PetPack, 0, len(entries))
	for _, entry := range entries {
		if !entry.IsDir() {
			continue
		}
		pack, ok := readPetPack(filepath.Join(root.dir, entry.Name()), root.source)
		if !ok {
			continue
		}
		out = append(out, pack)
	}
	return out
}

// readPetPack 读取单个宠物包目录；清单缺失或非法时返回 false（跳过该目录）。
//
// 跳过而不报错：一个坏目录不该让整个下拉框变空——用户还有别的包可用。
// 但坏目录必须留日志，否则「我明明放进去了却不显示」无从排查。
func readPetPack(dir, source string) (PetPack, bool) {
	manifestPath := filepath.Join(dir, petManifestFile)
	data, err := os.ReadFile(manifestPath)
	if err != nil {
		return PetPack{}, false
	}
	manifest, ok := parsePetManifest(data)
	if !ok {
		slog.Warn("宠物包清单解析失败，已跳过", "path", manifestPath)
		return PetPack{}, false
	}

	id := sanitizePetID(manifest.ID)
	if id == "" {
		// 清单没写 id 时用目录名兜底：目录名天然唯一，且用户看得懂。
		id = sanitizePetID(filepath.Base(dir))
	}
	// ID 与任一内置包同名会让下拉框出现两个同名项且 SetPetSettings 无法区分，
	// 故直接跳过（内置包永远赢）。
	if id == "" || isBuiltinPackID(id) {
		return PetPack{}, false
	}

	name := strings.TrimSpace(manifest.DisplayName)
	if name == "" {
		name = id
	}

	kind := normalizePetKind(manifest.Kind)
	if kind == PetKindImage {
		slots, ok := petImageSlots(dir, manifest)
		if !ok {
			// 【这条必须有日志】没有主图的单图包在界面上表现为"我传了图却没有这个形象"，
			// 不报错、不崩溃，是最难自查的一类失效。
			slog.Warn("单图宠物包缺少可用的 idle 图，已跳过", "path", dir)
			return PetPack{}, false
		}
		return PetPack{
			ID:          id,
			Name:        name,
			Description: strings.TrimSpace(manifest.Description),
			Source:      source,
			Kind:        kind,
			Slots:       slots,
			Motion:      manifest.motionValue(),
		}, true
	}

	sheet, hasSheet := findPetSheet(dir, manifest.SpritesheetPath)
	return PetPack{
		ID:          id,
		Name:        name,
		Description: strings.TrimSpace(manifest.Description),
		Source:      source,
		Kind:        PetKindSprite,
		SpritePath:  sheet,
		HasSprite:   hasSheet,
		Motion:      defaultPetMotion(),
	}, true
}

// normalizePetKind 把清单里的形态字段归一为已知取值。
//
// 未知写法（拼错、留空、老包没有这个字段）一律当作 sprite：
// 那是历史上唯一存在的形态，回落它至少不会让一个本来能用的包消失。
func normalizePetKind(raw string) string {
	if strings.EqualFold(strings.TrimSpace(raw), PetKindImage) {
		return PetKindImage
	}
	return PetKindSprite
}

// defaultPetMotion 返回默认动效参数。
func defaultPetMotion() PetMotion {
	return PetMotion{Bob: defaultPetMotionBob, Sway: defaultPetMotionSway}
}

// motionValue 取出清单里的动效参数并夹取到合法区间。
func (m petManifest) motionValue() PetMotion {
	out := defaultPetMotion()
	if bob, ok := m.Motion["bob"]; ok && bob > 0 && bob <= maxPetMotionBob {
		out.Bob = bob
	}
	if sway, ok := m.Motion["sway"]; ok && sway > 0 && sway <= maxPetMotionSway {
		out.Sway = sway
	}
	return out
}

// petImageSlots 返回单图包里真正可用的槽位（按 idle → happy → blink 的固定顺序）。
//
// idle 缺失即返回 false：一个没有主图的单图包不成立，宁可跳过也不要让界面出现
// 一个"选得中、画不出"的形象。其余槽位缺失只是少了对应表现，不影响包可用。
func petImageSlots(dir string, manifest petManifest) ([]string, bool) {
	candidates := []string{PetSlotIdle, PetSlotHappy, PetSlotBlink}
	slots := make([]string, 0, len(candidates))
	for _, slot := range candidates {
		path, ok := resolvePetImage(dir, manifest, slot)
		if !ok {
			continue
		}
		if _, statErr := os.Stat(path); statErr != nil {
			continue
		}
		slots = append(slots, slot)
	}
	if len(slots) == 0 || slots[0] != PetSlotIdle {
		return nil, false
	}
	return slots, true
}

// resolvePetImage 把某个槽位的相对路径解析成绝对路径（越界/缺声明返回 false）。
//
// 与 resolveInside 的关系：本函数只负责"从清单里取哪个键"，路径安全全部交给
// resolveInside（pet.json 是用户可写字段，一句 ../ 就能读任意文件）。
func resolvePetImage(dir string, manifest petManifest, slot string) (string, bool) {
	for key, rel := range manifest.Images {
		if !strings.EqualFold(strings.TrimSpace(key), slot) {
			continue
		}
		return resolveInside(dir, rel)
	}
	return "", false
}

// ---------------------------------------------------------------------------
// 读取精灵图
// ---------------------------------------------------------------------------

// GetPetSprite 返回图集形态的精灵图 data URI。
//
// 保留这个入口是为了让既有调用方（宠物窗口、设置页缩略图）不改名；
// 实现委托给 GetPetImage，规则只有一处（铁律 1）。
func (s *Service) GetPetSprite(appName, packID string) (string, error) {
	return s.GetPetImage(appName, packID, "")
}

// GetPetImage 返回指定素材包某个槽位的图片 data URI。
//
// slot 只对 image 形态有意义（idle/happy/blink）；空串表示"主图"。
// 对 sprite 形态，任何 slot 都返回那张图集——前端在 sprite 模式下走 canvas 裁剪，
// 本来就不该按槽位取图。
func (s *Service) GetPetImage(appName, packID, slot string) (string, error) {
	id := sanitizePetID(packID)
	if id == "" {
		return "", apperr.Validation("宠物包 ID 非法")
	}
	if isBuiltinPackID(id) {
		// 两个内置包都没有"素材图"这条路：3D 猫走 GLB 静态资产（不走本方法的 base64 通道），
		// 小满是前端程序化绘制。要在这里挡住，否则调用方会收到一条难懂的"找不到宠物包"。
		return "", apperr.Validation("内置宠物没有素材图（3D 猫用 GLB 渲染，小满为程序化绘制）")
	}

	roots, err := s.petRoots(appName)
	if err != nil {
		return "", err
	}
	// 导入的包优先（与 ListPetPacks 的优先级一致）：倒序查找。
	for i := len(roots) - 1; i >= 0; i-- {
		dir := filepath.Join(roots[i].dir, id)
		// 兜底防线：即使 sanitizePetID 漏掉了某种写法，也不许解析出根目录之外。
		if !isInside(dir, roots[i].dir) {
			continue
		}
		path, ok := petArtworkPath(dir, slot)
		if !ok {
			continue
		}
		dataURI, readErr := readSpriteDataURI(path)
		if readErr != nil {
			return "", readErr
		}
		return dataURI, nil
	}
	return "", apperr.NotFound("找不到宠物包：" + id + "（或它没有可用的图片）")
}

// petArtworkPath 返回某个宠物包目录里指定槽位的图片绝对路径。
//
// 单图包按 slot 取（缺失的槽位回落到 idle——庆祝图没做时仍要能画出来）；
// 图集包忽略 slot，返回图集本身。
func petArtworkPath(dir, slot string) (string, bool) {
	data, err := os.ReadFile(filepath.Join(dir, petManifestFile))
	if err != nil {
		return "", false
	}
	manifest, ok := parsePetManifest(data)
	if !ok {
		return "", false
	}
	if normalizePetKind(manifest.Kind) != PetKindImage {
		return petSheetPath(dir)
	}

	wanted := strings.ToLower(strings.TrimSpace(slot))
	if wanted == "" {
		wanted = PetSlotIdle
	}
	if path, found := resolvePetImage(dir, manifest, wanted); found {
		if info, statErr := os.Stat(path); statErr == nil && !info.IsDir() && info.Size() > 0 {
			return path, true
		}
	}
	// 回落到主图：单图包的 happy/blink 都是可选增强，缺了不该让整只宠物画不出来。
	return resolvePetImage(dir, manifest, PetSlotIdle)
}

// petSheetPath 返回某个宠物包目录里精灵图的绝对路径；没有可用精灵图时返回 false。
func petSheetPath(dir string) (string, bool) {
	declared := ""
	if data, err := os.ReadFile(filepath.Join(dir, petManifestFile)); err == nil {
		if manifest, ok := parsePetManifest(data); ok {
			declared = manifest.SpritesheetPath
		}
	}
	rel, ok := findPetSheet(dir, declared)
	if !ok {
		return "", false
	}
	path, ok := resolveInside(dir, rel)
	if !ok {
		return "", false
	}
	return path, true
}

// findPetSheet 在 dir 下定位精灵图，返回相对路径与是否找到。
//
// 顺序：清单声明的路径优先，其次按约定文件名探测（webp → png → jpg → gif）。
// 只返回【相对路径】：绝对路径或越界路径一律跳过（见 resolveInside）。
func findPetSheet(dir, declared string) (string, bool) {
	candidates := make([]string, 0, 6)
	if path := strings.TrimSpace(declared); path != "" {
		candidates = append(candidates, path)
	}
	candidates = append(candidates,
		petSheetFile,
		"spritesheet.png",
		"spritesheet.jpg",
		"spritesheet.jpeg",
		"spritesheet.gif",
	)

	for _, candidate := range candidates {
		path, ok := resolveInside(dir, candidate)
		if !ok {
			continue
		}
		info, err := os.Stat(path)
		if err != nil || info.IsDir() {
			continue
		}
		if info.Size() > maxPetSpriteBytes || info.Size() == 0 {
			continue
		}
		return candidate, true
	}
	return "", false
}

// resolveInside 把相对路径解析到 dir 之内；越界（../、绝对路径）返回 false。
//
// 这是防目录穿越的唯一入口：pet.json 的 spritesheetPath 是用户可写的字段，
// 一句 "../../../../etc/passwd" 就能把任意文件读成 base64 交给渲染层。
func resolveInside(dir, rel string) (string, bool) {
	text := strings.TrimSpace(rel)
	if text == "" {
		return "", false
	}
	// 清单可能来自 Windows（反斜杠）或手写，统一成正斜杠再判。
	text = strings.ReplaceAll(text, "\\", "/")
	if strings.HasPrefix(text, "/") || filepath.IsAbs(text) {
		return "", false
	}
	path := filepath.Join(dir, filepath.FromSlash(text))
	if !isInside(path, dir) {
		return "", false
	}
	return path, true
}

// readSpriteDataURI 把精灵图读成 data URI（含大小上限与 MIME 判定）。
func readSpriteDataURI(path string) (string, error) {
	info, err := os.Stat(path)
	if err != nil {
		return "", apperr.NotFound("精灵图不存在：" + filepath.Base(path))
	}
	if info.IsDir() {
		return "", apperr.Validation("精灵图路径指向目录")
	}
	if info.Size() > maxPetSpriteBytes {
		return "", apperr.Validation(fmt.Sprintf("精灵图过大（上限 %dMB）", maxPetSpriteBytes>>20))
	}

	file, err := os.Open(path)
	if err != nil {
		return "", apperr.Wrap(err)
	}
	defer func() {
		// 只读文件，关闭失败没有可补救的动作；仍留日志便于排查句柄泄漏。
		if closeErr := file.Close(); closeErr != nil {
			slog.Warn("关闭精灵图文件失败", "path", path, "err", closeErr)
		}
	}()

	// 再按上限 +1 读：Stat 与 Open 之间文件可能被替换成更大的，这道限制才真正生效。
	data, err := io.ReadAll(io.LimitReader(file, maxPetSpriteBytes+1))
	if err != nil {
		return "", apperr.Wrap(fmt.Errorf("读取精灵图失败: %w", err))
	}
	if len(data) == 0 {
		return "", apperr.Validation("精灵图是空文件")
	}
	if len(data) > maxPetSpriteBytes {
		return "", apperr.Validation(fmt.Sprintf("精灵图过大（上限 %dMB）", maxPetSpriteBytes>>20))
	}
	return "data:" + spriteMIME(path) + ";base64," + base64.StdEncoding.EncodeToString(data), nil
}

// spriteMIME 按扩展名给出图集 MIME。未知扩展名按 webp 处理（本仓的约定格式）。
func spriteMIME(path string) string {
	switch strings.ToLower(filepath.Ext(path)) {
	case ".png":
		return "image/png"
	case ".jpg", ".jpeg":
		return "image/jpeg"
	case ".gif":
		return "image/gif"
	case ".webp":
		return "image/webp"
	default:
		return "image/webp"
	}
}

// ---------------------------------------------------------------------------
// 导入素材包
// ---------------------------------------------------------------------------

// ImportPetPack 把 sourcePath 指向的宠物包复制进应用数据目录，返回导入后的包信息。
//
// sourcePath 由调用方（app.go 的绑定方法）经系统「选择文件」对话框取得，
// 因此可能是 pet.json，也可能用户直接选了精灵图。两种入口都接受：
//   - 选了 pet.json：以它为准，精灵图按清单声明/约定名在【同一目录】找；
//   - 选了精灵图：从同一目录找 pet.json（缺清单时用文件名当 ID 与名称）。
//
// 只读源目录，不做任何修改（Codex 目录尤其不能被写）。
func (s *Service) ImportPetPack(appName, sourcePath string) (PetPack, error) {
	path := strings.TrimSpace(sourcePath)
	if path == "" {
		return PetPack{}, apperr.Validation("未选择宠物包文件")
	}
	path = filepath.Clean(path)
	info, err := os.Stat(path)
	if err != nil {
		return PetPack{}, apperr.NotFound("所选文件不存在：" + filepath.Base(path))
	}
	if info.IsDir() {
		return PetPack{}, apperr.Validation("请选择宠物包里的 pet.json 或精灵图文件")
	}

	sourceDir := filepath.Dir(path)
	baseName := filepath.Base(path)

	manifest, err := resolveImportManifest(path, baseName)
	if err != nil {
		return PetPack{}, err
	}

	sheetRel, ok := findPetSheet(sourceDir, manifest.SpritesheetPath)
	if !ok {
		return PetPack{}, apperr.Validation("所选宠物包里找不到可用的精灵图（spritesheet.webp）")
	}

	id := sanitizePetID(manifest.ID)
	if id == "" {
		// 清单没写 ID：用精灵图文件名（去掉扩展名）兜底。
		id = sanitizePetID(strings.TrimSuffix(filepath.Base(sheetRel), filepath.Ext(sheetRel)))
	}
	if id == "" {
		return PetPack{}, apperr.Validation("宠物包 ID 非法（只允许字母、数字、点、横线、下划线）")
	}
	if isBuiltinPackID(id) {
		// 内置 ID 是保留字：导入的包若与它同名，改动配置时无法区分两者。
		id += "-imported"
	}

	name := strings.TrimSpace(manifest.DisplayName)
	if name == "" {
		name = id
	}

	dataDir, err := appdir.Dir(appName)
	if err != nil {
		return PetPack{}, apperr.Wrap(err)
	}
	packsDir := filepath.Join(dataDir, petPacksDirName)
	targetDir := filepath.Join(packsDir, id)
	if !isInside(targetDir, packsDir) {
		return PetPack{}, apperr.Validation("宠物包 ID 非法：" + id)
	}
	if mkErr := os.MkdirAll(targetDir, 0o755); mkErr != nil {
		return PetPack{}, apperr.Wrap(fmt.Errorf("创建宠物包目录失败: %w", mkErr))
	}

	// 精灵图沿用源扩展名落盘：MIME 由扩展名推导（见 spriteMIME），
	// 强行改名成 .webp 会让 data URI 的 MIME 与内容不符。
	sheetName := "spritesheet" + strings.ToLower(filepath.Ext(sheetRel))
	sourceSheet := filepath.Join(sourceDir, filepath.FromSlash(sheetRel))
	if copyErr := copyFileLimited(sourceSheet, filepath.Join(targetDir, sheetName)); copyErr != nil {
		return PetPack{}, copyErr
	}

	// 写一份归一化清单：路径统一成刚落盘的文件名，
	// 这样即使源清单里写的是 "assets/sheet.webp" 之类的相对路径，导入后也不会失效。
	imported := petManifest{
		ID:                  id,
		DisplayName:         name,
		Description:         strings.TrimSpace(manifest.Description),
		SpriteVersionNumber: manifest.SpriteVersionNumber,
		SpritesheetPath:     sheetName,
	}
	if writeErr := writePetManifest(filepath.Join(targetDir, petManifestFile), imported); writeErr != nil {
		return PetPack{}, writeErr
	}

	slog.Info("宠物包已导入", "id", id, "source", sourceDir, "sheet", sheetName)
	return PetPack{
		ID:          id,
		Name:        name,
		Description: imported.Description,
		Source:      PetSourceImported,
		SpritePath:  sheetName,
		HasSprite:   true,
	}, nil
}

// ImportPetImage 用一张用户提供的图片新建一个「单图」宠物包。
//
// 与 ImportPetPack 的区别：那一支收的是**磁盘上的文件路径**（用户选了一个现成的包），
// 这一支收的是**data URI**——因为图片常常是前端刚裁好/去过背景的产物，
// 磁盘上并不存在对应的原文件；让前端先落一个临时文件再传路径，
// 只会多出一条"临时文件谁来清理"的账。
//
// 落盘布局见 design.md 的 D2：pets/<id>/pet.json + idle.<ext>。
func (s *Service) ImportPetImage(appName, dataURI, displayName string) (PetPack, error) {
	mime, data, err := parseImageDataURI(dataURI)
	if err != nil {
		return PetPack{}, err
	}

	name := strings.TrimSpace(displayName)
	if name == "" {
		name = "我的宠物"
	}
	id := sanitizePetID(name)
	if id == "" {
		// 纯中文名会被归一成空串（sanitizePetID 只留 ASCII）：ID 需要一个稳定兜底，
		// 显示名仍然用用户输入的那个。
		id = "my-pet"
	}
	if isBuiltinPackID(id) {
		// 内置 ID 是保留字：同名的单图包会让 SetPetSettings 无法区分两者。
		id += "-imported"
	}

	dataDir, err := appdir.Dir(appName)
	if err != nil {
		return PetPack{}, apperr.Wrap(err)
	}
	packsDir := filepath.Join(dataDir, petPacksDirName)
	if mkErr := os.MkdirAll(packsDir, 0o755); mkErr != nil {
		return PetPack{}, apperr.Wrap(fmt.Errorf("创建宠物目录失败: %w", mkErr))
	}

	// 目录唯一化：重名直接覆盖会让用户「传了新图却还是老样子」，
	// 且旧图被无提示地毁掉——宁可多出一个包，也不要静默替换。
	targetDir, finalID := uniquePetDir(packsDir, id)
	if targetDir == "" {
		return PetPack{}, apperr.Validation("同名宠物包过多，请换一个名字")
	}

	fileName := PetSlotIdle + imageExt(mime)
	targetPath := filepath.Join(targetDir, fileName)
	if !isInside(targetPath, packsDir) {
		return PetPack{}, apperr.Validation("宠物包 ID 非法：" + finalID)
	}
	if writeErr := os.WriteFile(targetPath, data, 0o644); writeErr != nil {
		// 半截文件（目录建了、图没写成）会让这个包在下次列出时"有清单无图"，
		// 故失败时把目录一起清掉。
		_ = os.RemoveAll(targetDir)
		return PetPack{}, apperr.Wrap(fmt.Errorf("写入宠物图片失败: %w", writeErr))
	}

	imported := petManifest{
		ID:          finalID,
		DisplayName: name,
		Kind:        PetKindImage,
		Images:      map[string]string{PetSlotIdle: fileName},
	}
	if manifestErr := writePetManifest(filepath.Join(targetDir, petManifestFile), imported); manifestErr != nil {
		_ = os.RemoveAll(targetDir)
		return PetPack{}, manifestErr
	}

	slog.Info("宠物形象已创建", "id", finalID, "name", name, "format", mime)
	return PetPack{
		ID:        finalID,
		Name:      name,
		Source:    PetSourceImported,
		Kind:      PetKindImage,
		HasSprite: false,
		Slots:     []string{PetSlotIdle},
		Motion:    defaultPetMotion(),
	}, nil
}

// uniquePetDir 在 packsDir 下为 id 找一个尚不存在的目录，返回目录绝对路径与最终 ID。
//
// 编号上限存在的意义只是别让一个异常输入把死循环挂在绑定方法里。
func uniquePetDir(packsDir, id string) (string, string) {
	const maxAttempts = 50
	for attempt := 1; attempt <= maxAttempts; attempt++ {
		candidate := id
		if attempt > 1 {
			candidate = fmt.Sprintf("%s-%d", id, attempt)
		}
		dir := filepath.Join(packsDir, candidate)
		if !isInside(dir, packsDir) {
			return "", ""
		}
		if _, err := os.Stat(dir); os.IsNotExist(err) {
			if mkErr := os.MkdirAll(dir, 0o755); mkErr != nil {
				return "", ""
			}
			return dir, candidate
		}
	}
	return "", ""
}

// parseImageDataURI 拆解 data URI，返回 MIME 与解码后的字节。
//
// 只认 base64 编码的 image/*：本应用从不产生其它形式，
// 放宽只会让"传了一串莫名其妙的东西"变成更难查的落盘失败。
func parseImageDataURI(raw string) (string, []byte, error) {
	text := strings.TrimSpace(raw)
	const prefix = "data:"
	if !strings.HasPrefix(text, prefix) {
		return "", nil, apperr.Validation("图片数据格式不正确（需要 data URI）")
	}
	comma := strings.IndexByte(text, ',')
	if comma < 0 {
		return "", nil, apperr.Validation("图片数据格式不正确（缺少分隔符）")
	}
	meta := text[len(prefix):comma]
	base64Idx := strings.LastIndexByte(meta, ';')
	if base64Idx <= 0 || !strings.EqualFold(strings.TrimSpace(meta[base64Idx+1:]), "base64") {
		return "", nil, apperr.Validation("图片数据必须是 base64 编码")
	}
	mime := strings.ToLower(strings.TrimSpace(meta[:base64Idx]))
	if !strings.HasPrefix(mime, "image/") {
		return "", nil, apperr.Validation("只支持图片数据")
	}

	payload := strings.TrimSpace(text[comma+1:])
	data, err := base64.StdEncoding.DecodeString(payload)
	if err != nil {
		return "", nil, apperr.Validation("图片数据不是合法的 base64")
	}
	if len(data) == 0 {
		return "", nil, apperr.Validation("图片是空文件")
	}
	if len(data) > maxPetSpriteBytes {
		return "", nil, apperr.Validation(fmt.Sprintf("图片过大（上限 %dMB）", maxPetSpriteBytes>>20))
	}
	if !looksLikeImage(data) {
		return "", nil, apperr.Validation("图片内容不是 PNG/JPEG")
	}
	return mime, data, nil
}

// imageExt 按 MIME 给出落盘扩展名（MIME 决定解码方式，扩展名必须与内容一致）。
func imageExt(mime string) string {
	switch strings.ToLower(mime) {
	case "image/jpeg", "image/jpg":
		return ".jpg"
	default:
		return ".png"
	}
}

// looksLikeImage 按文件头判断内容是不是真的图片。
//
// 只做魔数校验，不解码：目的是挡住"扩展名说是 PNG、内容其实是任意字节"的输入，
// 那种文件落盘后会让前端解码失败并静默退回内置形象——查起来非常费劲。
func looksLikeImage(data []byte) bool {
	if len(data) >= 8 && data[0] == 0x89 && data[1] == 'P' && data[2] == 'N' && data[3] == 'G' {
		return true
	}
	return len(data) >= 3 && data[0] == 0xFF && data[1] == 0xD8 && data[2] == 0xFF
}

// resolveImportManifest 依据用户选中的文件类型得出待导入包的清单。
func resolveImportManifest(path, baseName string) (petManifest, error) {
	if strings.EqualFold(baseName, petManifestFile) {
		data, err := os.ReadFile(path)
		if err != nil {
			return petManifest{}, apperr.Wrap(fmt.Errorf("读取 pet.json 失败: %w", err))
		}
		manifest, ok := parsePetManifest(data)
		if !ok {
			return petManifest{}, apperr.Validation("pet.json 不是合法的 JSON 对象")
		}
		return manifest, nil
	}

	if !isSpriteFileName(baseName) {
		return petManifest{}, apperr.Validation("请选择宠物包里的 pet.json 或精灵图（webp/png/jpg/gif）")
	}

	// 用户直接选了精灵图：从同一目录找清单，缺清单就用文件名兜底。
	manifest := petManifest{}
	if data, err := os.ReadFile(filepath.Join(filepath.Dir(path), petManifestFile)); err == nil {
		if parsed, ok := parsePetManifest(data); ok {
			manifest = parsed
		} else {
			slog.Warn("同目录的 pet.json 解析失败，按文件名推断宠物信息", "dir", filepath.Dir(path))
		}
	}
	manifest.SpritesheetPath = baseName
	if strings.TrimSpace(manifest.ID) == "" {
		manifest.ID = strings.TrimSuffix(baseName, filepath.Ext(baseName))
	}
	return manifest, nil
}

// isSpriteFileName 判断文件名是否是受支持的精灵图。
func isSpriteFileName(name string) bool {
	switch strings.ToLower(filepath.Ext(name)) {
	case ".webp", ".png", ".jpg", ".jpeg", ".gif":
		return true
	default:
		return false
	}
}

// copyFileLimited 复制文件，并施加与读取侧一致的大小上限。
func copyFileLimited(source, target string) error {
	info, err := os.Stat(source)
	if err != nil {
		return apperr.NotFound("源文件不存在：" + filepath.Base(source))
	}
	if info.IsDir() {
		return apperr.Validation("源路径是目录")
	}
	if info.Size() > maxPetSpriteBytes {
		return apperr.Validation(fmt.Sprintf("精灵图过大（上限 %dMB）", maxPetSpriteBytes>>20))
	}

	in, err := os.Open(source)
	if err != nil {
		return apperr.Wrap(fmt.Errorf("打开源文件失败: %w", err))
	}
	defer func() {
		if closeErr := in.Close(); closeErr != nil {
			slog.Warn("关闭宠物素材源文件失败", "path", source, "err", closeErr)
		}
	}()

	out, err := os.OpenFile(target, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o644)
	if err != nil {
		return apperr.Wrap(fmt.Errorf("写入宠物素材失败: %w", err))
	}
	if _, copyErr := io.Copy(out, io.LimitReader(in, maxPetSpriteBytes)); copyErr != nil {
		// 失败时删掉半截文件：数据目录里留一个残缺的图集，
		// 会让这个包在下次列出时「有清单、图集却是坏的」，比没有更难查。
		// 删除本身失败无副作用（下次导入会以 O_TRUNC 覆盖）。
		_ = os.Remove(target)
		if closeErr := out.Close(); closeErr != nil {
			slog.Warn("关闭宠物素材目标文件失败", "path", target, "err", closeErr)
		}
		return apperr.Wrap(fmt.Errorf("复制宠物素材失败: %w", copyErr))
	}
	if closeErr := out.Close(); closeErr != nil {
		return apperr.Wrap(fmt.Errorf("关闭宠物素材目标文件失败: %w", closeErr))
	}
	return nil
}

// writePetManifest 把清单写回磁盘（缩进 2 空格，便于用户手工查看/修改）。
func writePetManifest(path string, manifest petManifest) error {
	data, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return apperr.Wrap(fmt.Errorf("序列化宠物清单失败: %w", err))
	}
	if writeErr := os.WriteFile(path, data, 0o644); writeErr != nil {
		return apperr.Wrap(fmt.Errorf("写入宠物清单失败: %w", writeErr))
	}
	return nil
}

// ---------------------------------------------------------------------------
// 解析与归一化
// ---------------------------------------------------------------------------

// parsePetManifest 解析 pet.json。
//
// 【为什么不用 struct 直解】字段名在不同来源的包里写法不一致
// （displayName / display_name、spritesheetPath / spritesheet_path），
// 且 spriteVersionNumber 有时是字符串 "1"。先解成 map 再按键名归一，
// 才能做到「缺字段给兜底、写法不同也认得」——本函数只在 JSON 本身非法时失败。
func parsePetManifest(data []byte) (petManifest, bool) {
	var raw map[string]any
	if err := json.Unmarshal(data, &raw); err != nil {
		return petManifest{}, false
	}
	// 键名统一小写后查找：JSON 的键是大小写敏感的，而归一化才是我们想要的语义。
	fields := make(map[string]any, len(raw))
	for key, value := range raw {
		fields[strings.ToLower(key)] = value
	}

	manifest := petManifest{
		ID:              firstString(fields, "id", "petid", "pet_id"),
		DisplayName:     firstString(fields, "displayname", "display_name", "name", "title"),
		Description:     firstString(fields, "description", "desc", "summary"),
		Kind:            firstString(fields, "kind", "type", "form"),
		Images:          firstStringMap(fields["images"]),
		Motion:          firstFloatMap(fields["motion"]),
		SpritesheetPath: firstString(fields, "spritesheetpath", "spritesheet_path", "sprite", "sheet", "sheetpath"),
	}
	// 版本号单独赋值：它在不同包里可能是数字 1，也可能是字符串 "1"，
	// 故统一走 firstString → toInt 这条宽松路径。缺失即 0，不当作错误。
	manifest.SpriteVersionNumber = toInt(firstString(fields,
		"spriteversionnumber", "sprite_version_number", "version"))
	return manifest, true
}

// firstString 按候选键顺序取第一个非空字符串值。
func firstString(fields map[string]any, keys ...string) string {
	for _, key := range keys {
		value, ok := fields[key]
		if !ok {
			continue
		}
		switch v := value.(type) {
		case string:
			if text := strings.TrimSpace(v); text != "" {
				return text
			}
		case float64:
			// 少数包的 id 被写成数字，转成字符串同样可用。
			return strconv.FormatFloat(v, 'f', -1, 64)
		}
	}
	return ""
}

// firstStringMap 把一个嵌套对象解析成 字符串→字符串 映射（键统一小写）。
//
// 非法条目（值为数字/数组/对象）直接跳过：清单是用户可写文件，
// 一个写错的槽位不该让整张清单作废——其余槽位仍然可用。
func firstStringMap(raw any) map[string]string {
	obj, ok := raw.(map[string]any)
	if !ok || len(obj) == 0 {
		return nil
	}
	out := make(map[string]string, len(obj))
	for key, value := range obj {
		if text, isText := value.(string); isText && strings.TrimSpace(text) != "" {
			out[strings.ToLower(strings.TrimSpace(key))] = strings.TrimSpace(text)
		}
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

// firstFloatMap 把一个嵌套对象解析成 字符串→浮点 映射（键统一小写）。
//
// 兼容数字与字符串两种写法（手写的清单常常给 "0.02"），无法解析的条目跳过。
func firstFloatMap(raw any) map[string]float64 {
	obj, ok := raw.(map[string]any)
	if !ok || len(obj) == 0 {
		return nil
	}
	out := make(map[string]float64, len(obj))
	for key, value := range obj {
		switch v := value.(type) {
		case float64:
			out[strings.ToLower(strings.TrimSpace(key))] = v
		case string:
			if parsed, err := strconv.ParseFloat(strings.TrimSpace(v), 64); err == nil {
				out[strings.ToLower(strings.TrimSpace(key))] = parsed
			}
		}
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

// toInt 把宽松取值转成整数（无法解析时返回 0）。
func toInt(text string) int {
	if text == "" {
		return 0
	}
	value, err := strconv.Atoi(text)
	if err != nil {
		return 0
	}
	return value
}

// sanitizePetID 把任意字符串归一为安全的宠物包 ID。
//
// 只保留 [A-Za-z0-9._-]，其余字符替换成 '-'；并拒绝 "." / ".."（目录穿越的两种写法）。
// ID 会直接作为目录名使用，故这一步是路径安全的第一道闸。
func sanitizePetID(raw string) string {
	text := strings.TrimSpace(raw)
	if text == "" {
		return ""
	}
	var b strings.Builder
	b.Grow(len(text))
	for _, r := range text {
		switch {
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9':
			b.WriteRune(r)
		case r == '-', r == '_', r == '.':
			b.WriteRune(r)
		default:
			b.WriteByte('-')
		}
	}
	// 去掉首尾的点与横线：'.hidden' 与 '..' 都不可接受。
	id := strings.Trim(b.String(), ".-")
	if id == "" || id == "." || id == ".." {
		return ""
	}
	if len(id) > maxPetIDLength {
		// 归一化后全是 ASCII，按字节截断不会切坏字符。
		id = id[:maxPetIDLength]
	}
	return strings.Trim(id, ".-")
}
