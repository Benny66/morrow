package service

// 单图宠物包（kind = image）的契约测试。
//
// 这些断言的共同点：它们的失效都【没有症状】——缺主图不会 panic、路径越界不会报错，
// 只是那个形象在界面里悄悄消失，或者悄悄读到了别人的文件。故必须编译成会红的检查。

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"morrow/internal/appdir"
)

// testPetPNGDataURI 是一张真实的 1×1 PNG（魔数校验会过，内容不重要）。
const testPetPNGDataURI = "data:image/png;base64," +
	"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="

// testPetPNGBytes 与上面的 data URI 等价的原始字节，用于直接铺目录。
var testPetPNGBytes = mustDecodeTestPNG()

func mustDecodeTestPNG() []byte {
	_, data, err := parseImageDataURI(testPetPNGDataURI)
	if err != nil {
		panic("测试用 PNG 常量非法: " + err.Error())
	}
	return data
}

// writePetDir 在 root 下建一个目录并写入给定文件。
func writePetDir(t *testing.T, root, name string, files map[string]string) string {
	t.Helper()
	dir := filepath.Join(root, name)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatalf("建目录失败: %v", err)
	}
	for file, content := range files {
		if err := os.WriteFile(filepath.Join(dir, file), []byte(content), 0o644); err != nil {
			t.Fatalf("写 %s 失败: %v", file, err)
		}
	}
	return dir
}

// TestReadPetPackImageKind 单图包必须被识别为 image 形态并列出可用槽位。
func TestReadPetPackImageKind(t *testing.T) {
	root := t.TempDir()
	manifest := `{"id":"mimi","displayName":"咪咪","kind":"image","images":{"idle":"idle.png"}}`
	dir := writePetDir(t, root, "mimi", map[string]string{petManifestFile: manifest})

	if err := os.WriteFile(filepath.Join(dir, "idle.png"), testPetPNGBytes, 0o644); err != nil {
		t.Fatalf("写主图失败: %v", err)
	}

	pack, ok := readPetPack(dir, PetSourceImported)
	if !ok {
		t.Fatal("单图包应被读取成功，实际被跳过")
	}
	if pack.Kind != PetKindImage {
		t.Errorf("形态 = %q，期望 %q", pack.Kind, PetKindImage)
	}
	if len(pack.Slots) != 1 || pack.Slots[0] != PetSlotIdle {
		t.Errorf("槽位 = %v，期望只含 idle", pack.Slots)
	}
	if pack.Motion.Bob <= 0 || pack.Motion.Sway <= 0 {
		t.Errorf("动效参数未给默认值: %+v", pack.Motion)
	}
}

// TestReadPetPackImageWithoutIdleIsSkipped 没有主图的单图包必须整个不可用。
//
// 【为什么这条最重要】缺 idle 时若仍被列出，用户会选中一个"画不出来的形象"——
// 宠物窗口退回内置形象，界面上却显示选中了它，且没有任何报错。
func TestReadPetPackImageWithoutIdleIsSkipped(t *testing.T) {
	root := t.TempDir()
	manifest := `{"id":"ghost","kind":"image","images":{"happy":"happy.png"}}`
	dir := writePetDir(t, root, "ghost", map[string]string{petManifestFile: manifest})
	if err := os.WriteFile(filepath.Join(dir, "happy.png"), testPetPNGBytes, 0o644); err != nil {
		t.Fatalf("写庆祝图失败: %v", err)
	}

	if _, ok := readPetPack(dir, PetSourceImported); ok {
		t.Fatal("缺 idle 的单图包不应被列出（否则会出现选得中、画不出的形象）")
	}
}

// TestReadPetPackImageRejectsTraversal 清单里的路径越界必须被拒。
func TestReadPetPackImageRejectsTraversal(t *testing.T) {
	root := t.TempDir()
	// 在宠物包外面放一张"不该被读到"的图。
	if err := os.WriteFile(filepath.Join(root, "secret.png"), testPetPNGBytes, 0o644); err != nil {
		t.Fatalf("写外部文件失败: %v", err)
	}
	manifest := `{"id":"evil","kind":"image","images":{"idle":"../secret.png"}}`
	dir := writePetDir(t, root, "evil", map[string]string{petManifestFile: manifest})

	if _, ok := readPetPack(dir, PetSourceImported); ok {
		t.Fatal("images.idle 指向包外时不应被接受")
	}
}

// TestImportPetImageCreatesUniquePacks 同名两次上传必须产出两个包，且落盘内容可读。
//
// 【为什么不允许覆盖】覆盖会让用户"传了新图却还是老样子"，且旧图被无提示地毁掉。
func TestImportPetImageCreatesUniquePacks(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, ".config"))

	svc := New(nil)
	const app = "morrow-pet-test"

	first, err := svc.ImportPetImage(app, testPetPNGDataURI, "咪咪")
	if err != nil {
		t.Fatalf("第一次导入失败: %v", err)
	}
	second, err := svc.ImportPetImage(app, testPetPNGDataURI, "咪咪")
	if err != nil {
		t.Fatalf("第二次导入失败: %v", err)
	}
	if first.ID == second.ID {
		t.Fatalf("同名两次导入得到同一个 ID %q——旧形象会被覆盖", first.ID)
	}

	packs, err := svc.ListPetPacks(app)
	if err != nil {
		t.Fatalf("列出宠物包失败: %v", err)
	}
	found := 0
	for _, pack := range packs {
		if pack.ID == first.ID || pack.ID == second.ID {
			found++
			if pack.Kind != PetKindImage {
				t.Errorf("%s 的形态 = %q，期望 %q", pack.ID, pack.Kind, PetKindImage)
			}
			if !strings.Contains(pack.Name, "咪咪") {
				t.Errorf("%s 的显示名 = %q，应当保留用户输入的名字", pack.ID, pack.Name)
			}
		}
	}
	if found != 2 {
		t.Fatalf("列表里只找到 %d 个新形象，期望 2 个", found)
	}

	// 图片必须真的能取回来（data URI 能过 base64 与 MIME 判定）。
	uri, err := svc.GetPetImage(app, first.ID, PetSlotIdle)
	if err != nil {
		t.Fatalf("取主图失败: %v", err)
	}
	if !strings.HasPrefix(uri, "data:image/png;base64,") {
		t.Errorf("主图 data URI 前缀异常: %q", uri[:min(len(uri), 32)])
	}

	// 槽位回落：没上传 happy 时也必须能取到东西（庆祝不该画不出来）。
	fallback, err := svc.GetPetImage(app, first.ID, PetSlotHappy)
	if err != nil {
		t.Fatalf("取缺失槽位应当回落到主图，实际报错: %v", err)
	}
	if fallback != uri {
		t.Error("缺失槽位没有回落到主图")
	}
}

// TestImportPetImageWritesManifest 落盘清单必须是 kind=image 且指向 idle 图。
//
// 直接断言磁盘内容：这份清单是"重启后还能认出这是单图包"的唯一依据。
func TestImportPetImageWritesManifest(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, ".config"))

	svc := New(nil)
	const app = "morrow-pet-test"
	pack, err := svc.ImportPetImage(app, testPetPNGDataURI, "阿黄")
	if err != nil {
		t.Fatalf("导入失败: %v", err)
	}

	dataDir, err := appdir.Dir(app)
	if err != nil {
		t.Fatalf("取数据目录失败: %v", err)
	}
	raw, err := os.ReadFile(filepath.Join(dataDir, petPacksDirName, pack.ID, petManifestFile))
	if err != nil {
		t.Fatalf("读清单失败: %v", err)
	}
	var manifest petManifest
	if err := json.Unmarshal(raw, &manifest); err != nil {
		t.Fatalf("清单不是合法 JSON: %v", err)
	}
	if manifest.Kind != PetKindImage {
		t.Errorf("清单 kind = %q，期望 %q", manifest.Kind, PetKindImage)
	}
	if manifest.Images[PetSlotIdle] == "" {
		t.Error("清单没有写 idle 图")
	}
}

// TestParseImageDataURIRejects 非图片数据必须被拒，而不是落盘成坏图。
func TestParseImageDataURIRejects(t *testing.T) {
	cases := map[string]string{
		"不是 data URI": "hello",
		"不是图片 MIME":   "data:text/plain;base64,aGVsbG8=",
		"base64 非法":   "data:image/png;base64,!!!!",
		"内容不是图片":      "data:image/png;base64,aGVsbG8=",
	}
	for name, uri := range cases {
		if _, _, err := parseImageDataURI(uri); err == nil {
			t.Errorf("%s：应当报错，实际通过了", name)
		}
	}
}
