package service

// 图片归一化（缩放 + 去纯色底）的契约测试。
//
// 这里的失效同样"没有症状"：泛洪多吃了主体的黑色边缘、缩放把长宽比压歪，
// 都不会报错，只会让用户觉得"我的猫看起来怪怪的"。故逐条钉住。

import (
	"bytes"
	"image"
	"image/color"
	"image/png"
	"os"
	"path/filepath"
	"testing"
)

// newTestCanvas 造一张指定底色、中央有一块不透明色块的图。
func newTestCanvas(width, height int, background, subject color.RGBA) *image.RGBA {
	img := image.NewRGBA(image.Rect(0, 0, width, height))
	for y := 0; y < height; y++ {
		for x := 0; x < width; x++ {
			img.Set(x, y, background)
		}
	}
	margin := width / 4
	for y := height / 4; y < height*3/4; y++ {
		for x := margin; x < width-margin; x++ {
			img.Set(x, y, subject)
		}
	}
	return img
}

// TestCutFlatBackgroundRemovesOnlyBackground 白底必须被去掉，主体必须完好。
//
// 【为什么断言主体中心】泛洪一旦把"与背景连通的近色像素"判得太宽，
// 最先被吃掉的就是主体的边缘；中心仍在、边缘没了，看起来像被啃过。
func TestCutFlatBackgroundRemovesOnlyBackground(t *testing.T) {
	white := color.RGBA{R: 255, G: 255, B: 255, A: 255}
	black := color.RGBA{R: 20, G: 20, B: 20, A: 255}
	src := newTestCanvas(64, 64, white, black)

	cut, state := cutFlatBackground(src)
	if state != PetCutApplied {
		t.Fatalf("状态 = %q，期望 %q", state, PetCutApplied)
	}
	if cut == nil {
		t.Fatal("状态说是 applied，却没有返回结果")
	}
	if alphaAt(cut, 0, 0) != 0 {
		t.Error("四角应当被去掉（alpha = 0）")
	}
	if alphaAt(cut, 32, 32) != 255 {
		t.Error("主体中心必须保持不透明")
	}
	// 原图不能被就地改写：调用方可能还要用它当 Original。
	if alphaAt(src, 0, 0) != 255 {
		t.Error("cutFlatBackground 不应修改入参")
	}
}

// TestCutFlatBackgroundKeepsAlreadyTransparent 已有透明背景的图不该被"再抠一次"。
func TestCutFlatBackgroundKeepsAlreadyTransparent(t *testing.T) {
	transparent := color.RGBA{}
	src := newTestCanvas(32, 32, transparent, color.RGBA{R: 200, A: 255})
	if _, state := cutFlatBackground(src); state != PetCutAlreadyTransparent {
		t.Fatalf("状态 = %q，期望 %q", state, PetCutAlreadyTransparent)
	}
}

// TestCutFlatBackgroundRejectsNonFlat 四角颜色不一致（真实场景照）必须被判为不适用。
func TestCutFlatBackgroundRejectsNonFlat(t *testing.T) {
	src := image.NewRGBA(image.Rect(0, 0, 32, 32))
	// 四角四种颜色：没有任何一种"背景色"可采样。
	src.Set(0, 0, color.RGBA{R: 255, A: 255})
	src.Set(31, 0, color.RGBA{G: 255, A: 255})
	src.Set(0, 31, color.RGBA{B: 255, A: 255})
	src.Set(31, 31, color.RGBA{R: 255, G: 255, A: 255})

	cut, state := cutFlatBackground(src)
	if state != PetCutNotFlat {
		t.Fatalf("状态 = %q，期望 %q", state, PetCutNotFlat)
	}
	if cut != nil {
		t.Error("不可用时不应返回结果")
	}
}

// TestDownscaleToFitKeepsAspect 缩放只按长边限幅，且不改变宽高比。
func TestDownscaleToFitKeepsAspect(t *testing.T) {
	src := image.NewRGBA(image.Rect(0, 0, 2000, 1000))
	scaled := downscaleToFit(src, 1024)
	bounds := scaled.Bounds()
	if bounds.Dx() != 1024 {
		t.Errorf("宽 = %d，期望 1024", bounds.Dx())
	}
	if bounds.Dy() != 512 {
		t.Errorf("高 = %d，期望 512（保持 2:1）", bounds.Dy())
	}
}

// TestDownscaleToFitKeepsSmallImage 小于上限的图不放大。
func TestDownscaleToFitKeepsSmallImage(t *testing.T) {
	src := image.NewRGBA(image.Rect(0, 0, 30, 40))
	scaled := downscaleToFit(src, 1024)
	if scaled.Bounds().Dx() != 30 || scaled.Bounds().Dy() != 40 {
		t.Errorf("尺寸 = %v，期望保持 30×40", scaled.Bounds())
	}
}

// TestPreparePetImageProducesBothForms 归一化必须同时给出原图与去背结果。
func TestPreparePetImageProducesBothForms(t *testing.T) {
	white := color.RGBA{R: 255, G: 255, B: 255, A: 255}
	src := newTestCanvas(40, 40, white, color.RGBA{R: 10, G: 10, B: 10, A: 255})

	var buffer []byte
	buffer, err := encodeTestPNG(src)
	if err != nil {
		t.Fatalf("编码测试图失败: %v", err)
	}

	preview, err := New(nil).PreparePetImage(dataURIPrefix("image/png") + base64Encode(buffer))
	if err != nil {
		t.Fatalf("归一化失败: %v", err)
	}
	if preview.Original == "" {
		t.Error("缺少原图")
	}
	if preview.Cut == "" {
		t.Error("白底图应当给出可用的去背结果")
	}
	if preview.State != PetCutApplied {
		t.Errorf("状态 = %q，期望 %q", preview.State, PetCutApplied)
	}
}

// TestReadPetSourceFileRejectsNonImage 拖进来的非图片必须被拒（宠物窗口什么都可能收到）。
func TestReadPetSourceFileRejectsNonImage(t *testing.T) {
	dir := t.TempDir()
	txt := filepath.Join(dir, "note.txt")
	if err := os.WriteFile(txt, []byte("hello"), 0o644); err != nil {
		t.Fatalf("写文件失败: %v", err)
	}
	if _, err := New(nil).ReadPetSourceFile(txt); err == nil {
		t.Error("文本文件应当被拒绝")
	}

	// 扩展名对、内容不对：也必须挡住（否则落盘后解码失败，表现是"形象不见了"）。
	fake := filepath.Join(dir, "fake.png")
	if err := os.WriteFile(fake, []byte("not a real png"), 0o644); err != nil {
		t.Fatalf("写文件失败: %v", err)
	}
	if _, err := New(nil).ReadPetSourceFile(fake); err == nil {
		t.Error("内容不是图片的 .png 应当被拒绝")
	}
}

// TestReadPetSourceFileAcceptsPNG 正常 PNG 读成 data URI。
func TestReadPetSourceFileAcceptsPNG(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "cat.png")
	if err := os.WriteFile(path, testPetPNGBytes, 0o644); err != nil {
		t.Fatalf("写文件失败: %v", err)
	}
	uri, err := New(nil).ReadPetSourceFile(path)
	if err != nil {
		t.Fatalf("读取失败: %v", err)
	}
	if uri[:15] != "data:image/png;" {
		t.Errorf("data URI 前缀异常: %q", uri[:min(len(uri), 24)])
	}
}

// alphaAt 读某点的 alpha（越界返回 -1，便于断言写错时立刻暴露）。
func alphaAt(img *image.RGBA, x, y int) int {
	if img == nil || !(image.Point{X: x, Y: y}).In(img.Bounds()) {
		return -1
	}
	return int(img.Pix[img.PixOffset(x, y)+3])
}

// encodeTestPNG 把图片编码成 PNG 字节（测试辅助）。
func encodeTestPNG(img image.Image) ([]byte, error) {
	var buffer bytes.Buffer
	if err := png.Encode(&buffer, img); err != nil {
		return nil, err
	}
	return buffer.Bytes(), nil
}
