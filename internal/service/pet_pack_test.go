package service

// 两个内置宠物包（3D 猫 builtin-cat / 小满 builtin）的契约测试。
//
// 【为什么这些断言必须存在】内置 ID 是保留字，判定散在 5 个地方（GetPetPack 分发、
// readPetPack 跳过、ImportPetPack / ImportPetImage 追加后缀、GetPetImage 拒绝）。
// 漏掉任何一处的症状都是"悄悄画错东西"：用户导入的同名包被当成内置包、
// 或者 3D 猫被人拿去做 base64 读取，界面只是空白或错形象，不报错。

import (
	"path/filepath"
	"strings"
	"testing"

	"morrow/internal/appdir"
)

// isolatePetHome 把数据目录与 Codex 目录都重定向到测试临时目录。
//
// HOME 与 XDG_CONFIG_HOME 都设：os.UserConfigDir() 在 darwin 读 HOME，linux 优先读后者；
// appdir.Dir（数据目录）与 petRoots（~/.codex/pets）都读它们，故一处不能少。
func isolatePetHome(t *testing.T) {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, ".config"))
}

// TestListPetPacksBuiltinOrderAndKinds 列表前两项必须是内置的 3D 猫与小满，顺序固定。
func TestListPetPacksBuiltinOrderAndKinds(t *testing.T) {
	isolatePetHome(t)
	svc := New(nil)
	const app = "morrow-pet-test"

	packs, err := svc.ListPetPacks(app)
	if err != nil {
		t.Fatalf("列出宠物包失败: %v", err)
	}
	if len(packs) < 2 {
		t.Fatalf("列表里只有 %d 个宠物包，内置两个必须都在", len(packs))
	}

	cat := packs[0]
	if cat.ID != "builtin-cat" || cat.Kind != PetKindModel {
		t.Errorf("第 1 项 = %q/%q，期望 builtin-cat/%q（3D 猫是默认包）", cat.ID, cat.Kind, PetKindModel)
	}
	if cat.Source != PetSourceBuiltin {
		t.Errorf("3D 猫的 source = %q，期望 %q", cat.Source, PetSourceBuiltin)
	}
	if cat.ModelPath != "models/pet-cat.glb" {
		t.Errorf("3D 猫的 model_path = %q，期望 models/pet-cat.glb", cat.ModelPath)
	}
	if cat.ModelThumbPath != "models/pet-cat-thumb.png" {
		t.Errorf("3D 猫的 model_thumb_path = %q，期望 models/pet-cat-thumb.png", cat.ModelThumbPath)
	}
	if cat.HasSprite {
		t.Error("3D 猫不该有精灵图")
	}

	sprout := packs[1]
	if sprout.ID != "builtin" || sprout.Kind != PetKindBuiltin {
		t.Errorf("第 2 项 = %q/%q，期望 builtin/%q（小满）", sprout.ID, sprout.Kind, PetKindBuiltin)
	}
	if sprout.ModelPath != "" || sprout.ModelThumbPath != "" {
		t.Errorf("小满不该带模型路径：%q / %q", sprout.ModelPath, sprout.ModelThumbPath)
	}
}

// TestGetPetPackDispatchesBuiltinIDs 两个内置 ID 各自取到正确的包（分发不靠"默认 ID"）。
func TestGetPetPackDispatchesBuiltinIDs(t *testing.T) {
	isolatePetHome(t)
	svc := New(nil)
	const app = "morrow-pet-test"

	cat, err := svc.GetPetPack(app, "builtin-cat")
	if err != nil {
		t.Fatalf("取 builtin-cat 失败: %v", err)
	}
	if cat == nil {
		t.Fatal("builtin-cat 应当存在，实际返回 nil")
	}
	if cat.Kind != PetKindModel {
		t.Errorf("builtin-cat 的形态 = %q，期望 %q", cat.Kind, PetKindModel)
	}
	if cat.ModelPath != "models/pet-cat.glb" {
		t.Errorf("builtin-cat 的 model_path = %q，期望 models/pet-cat.glb", cat.ModelPath)
	}

	sprout, err := svc.GetPetPack(app, "builtin")
	if err != nil {
		t.Fatalf("取 builtin 失败: %v", err)
	}
	if sprout == nil {
		t.Fatal("builtin（小满）应当存在，实际返回 nil")
	}
	if sprout.Kind != PetKindBuiltin {
		t.Errorf("builtin 的形态 = %q，期望 %q", sprout.Kind, PetKindBuiltin)
	}
	if sprout.ModelPath != "" {
		t.Errorf("builtin 的 model_path 应为空，实际 %q", sprout.ModelPath)
	}
}

// TestImportPetPackRenamesBuiltinIDs 与内置 ID 同名的导入包必须加 -imported 后缀。
func TestImportPetPackRenamesBuiltinIDs(t *testing.T) {
	isolatePetHome(t)
	svc := New(nil)
	const app = "morrow-pet-test"

	cases := map[string]string{
		"builtin":     "builtin-imported",
		"builtin-cat": "builtin-cat-imported",
	}
	for sourceID, wantID := range cases {
		t.Run(sourceID, func(t *testing.T) {
			src := writePetDir(t, t.TempDir(), "pkg", map[string]string{
				petManifestFile: `{"id":"` + sourceID + `","displayName":"冒名的图集包"}`,
				petSheetFile:    "not-really-a-webp",
			})

			pack, err := svc.ImportPetPack(app, filepath.Join(src, petManifestFile))
			if err != nil {
				t.Fatalf("导入失败: %v", err)
			}
			if pack.ID != wantID {
				t.Errorf("导入后 ID = %q，期望 %q（内置 ID 是保留字）", pack.ID, wantID)
			}
		})
	}
}

// TestReadPetPackSkipsBothBuiltinIDs 素材目录里与内置 ID 同名的目录必须被跳过。
//
// 若漏了这条，下拉框会出现两个同名项（内置的那个 + 磁盘上的那个），
// 而 SetPetSettings 保存的 ID 无法区分它们。
func TestReadPetPackSkipsBothBuiltinIDs(t *testing.T) {
	isolatePetHome(t)
	svc := New(nil)
	const app = "morrow-pet-test"

	dataDir, err := appdir.Dir(app)
	if err != nil {
		t.Fatalf("取数据目录失败: %v", err)
	}
	packsDir := filepath.Join(dataDir, petPacksDirName)
	for _, id := range []string{"builtin", "builtin-cat"} {
		writePetDir(t, packsDir, id, map[string]string{
			petManifestFile: `{"id":"` + id + `","displayName":"冒名者"}`,
			petSheetFile:    "not-really-a-webp",
		})
	}

	packs, err := svc.ListPetPacks(app)
	if err != nil {
		t.Fatalf("列出宠物包失败: %v", err)
	}
	seen := map[string]int{}
	for _, pack := range packs {
		seen[pack.ID]++
	}
	for _, id := range []string{"builtin", "builtin-cat"} {
		if seen[id] != 1 {
			t.Errorf("ID %q 在列表里出现 %d 次，期望 1 次（磁盘同名目录应被跳过）", id, seen[id])
		}
	}
}

// TestGetPetImageRejectsBothBuiltinIDs 两个内置包都没有素材图这条路，且文案要说得清原因。
func TestGetPetImageRejectsBothBuiltinIDs(t *testing.T) {
	isolatePetHome(t)
	svc := New(nil)
	const app = "morrow-pet-test"

	for _, id := range []string{"builtin", "builtin-cat"} {
		t.Run(id, func(t *testing.T) {
			uri, err := svc.GetPetImage(app, id, "")
			if err == nil {
				t.Fatalf("内置包 %q 不该取到素材图，实际返回 %d 字节的 data URI", id, len(uri))
			}
			if !strings.Contains(err.Error(), "3D") {
				t.Errorf("错误文案应同时说明两个内置包（含 3D 渲染的原因），实际：%v", err)
			}
		})
	}
}

// TestPetModelAssetPathConsts 模型资产常量值必须与 design D4 一致。
//
// 之所以在 Go 侧也断言一次：护栏里那条"Go 下发的路径 ↔ 磁盘文件存在"的用例
// 按常量【名字】取值，若有人把值改成别的目录而不改文件名，护栏只会说"文件不存在"，
// 这条单测能让"值被改动"这件事本身先红一次。
func TestPetModelAssetPathConsts(t *testing.T) {
	if petModelAssetPath != "models/pet-cat.glb" {
		t.Errorf("petModelAssetPath = %q，期望 models/pet-cat.glb", petModelAssetPath)
	}
	if petModelThumbPath != "models/pet-cat-thumb.png" {
		t.Errorf("petModelThumbPath = %q，期望 models/pet-cat-thumb.png", petModelThumbPath)
	}
}

// TestBuiltinPackIDsAreDistinct 两个内置 ID 互不相同（service 侧的分发前提）。
func TestBuiltinPackIDsAreDistinct(t *testing.T) {
	if !isBuiltinPackID("builtin") || !isBuiltinPackID("builtin-cat") {
		t.Fatal("两个内置 ID 都应当被 isBuiltinPackID 认出")
	}
	if isBuiltinPackID("") || isBuiltinPackID("mimi") {
		t.Fatal("非内置 ID 不该被 isBuiltinPackID 认出")
	}
}
