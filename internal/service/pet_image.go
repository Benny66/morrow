package service

// 用户图片的归一化：缩放 + 去纯色背景。
//
// 【为什么要在 Go 侧做】同一个处理有两类入口——设置页上传（图已经在前端被读成
// data URI）和把图片拖到宠物身上（只有磁盘路径）。若去背写在 canvas 里，拖放这条路
// 就得重写一遍；两处实现迟早会给出不同的结果（边缘啃得深浅不一），而这类差异
// 不报错、只是"看起来怪"。故像素处理只在 Go 做一次，前端只负责展示与确认。
//
// 全部走标准库：image / image/png / image/jpeg。刻意不支持 webp —— 标准库没有
// 解码器，为一个可选输入引入 x/image 不划算；用户把 webp 转成 png 的成本远低于
// 本仓长期跟一个依赖的成本。

import (
	"bytes"
	"encoding/base64"
	"image"
	"image/draw"
	_ "image/jpeg" // 注册 JPEG 解码器（用户照片的主要格式）
	"image/png"
	"math"
	"os"
	"path/filepath"
	"strings"

	"morrow/internal/apperr"
)

// dataURIPrefix 拼 data URI 的前半段（`data:image/png;base64,`）。
func dataURIPrefix(mime string) string {
	return "data:" + mime + ";base64,"
}

// base64Encode 把字节编码成标准 base64（data URI 的载荷部分）。
func base64Encode(data []byte) string {
	return base64.StdEncoding.EncodeToString(data)
}

// 去背结果的状态（单一真相）。
const (
	// PetCutApplied 已去背，Cut 字段是可用结果。
	PetCutApplied = "applied"
	// PetCutAlreadyTransparent 原图本来就有透明背景，无需再抠。
	PetCutAlreadyTransparent = "already_transparent"
	// PetCutNotFlat 背景不是纯色（或主体几乎占满），自动去背帮不上忙。
	PetCutNotFlat = "not_flat"
)

// 归一化参数。
const (
	// petImageMaxEdge 归一化后的长边上限。
	//
	// 与前端上传前的缩放同一个数量级：宠物只画在 192×208 里，1024 已经远超所需；
	// 再大只是让 base64 更长、窗口解码更慢。
	petImageMaxEdge = 1024
	// petCutTolerance 判定"与背景色相近"的通道容差（0–255）。
	//
	// 26 是折中：照片压缩噪声在 10 以内，而浅色毛发与白底的差通常超过 26；
	// 再大就会把猫的肚皮一起抠掉。
	petCutTolerance = 26
	// petCutMinRemovedRatio 判定"背景真的被去掉了"的最低比例。
	//
	// 低于 8% 说明背景不是纯色（或主体几乎占满），继续抠只会啃出锯齿洞。
	petCutMinRemovedRatio = 0.08
	// petCutAlphaFloor alpha 低于它的像素视为"已是透明"，不参与底色采样。
	petCutAlphaFloor = 16
)

// PetImagePreview 是一张用户图片归一化后的两种形态。
//
// 两个 data URI 一起返回而不是"要哪张给哪张"：用户在预览里来回切「去白底」时
// 不该每次都等一次 IPC 往返。
type PetImagePreview struct {
	// Original 缩放后的原图（PNG data URI）。
	Original string `json:"original"`
	// Cut 去背后的结果（PNG data URI）；为空表示没有可用结果，见 State。
	Cut string `json:"cut"`
	// State 去背结果，取值见 PetCut* 常量。
	State string `json:"state"`
}

// PreparePetImage 把一张用户图片归一化成可直接落盘的两种形态。
//
// 归一化 = 缩到长边 ≤ petImageMaxEdge + （可选）去纯色背景。
// 失败只可能是"这根本不是图片"或"图太大"，其余情况都会给出可用结果或明确状态。
func (s *Service) PreparePetImage(raw string) (PetImagePreview, error) {
	_, data, err := parseImageDataURI(raw)
	if err != nil {
		return PetImagePreview{}, err
	}
	preview, prepErr := preparePetImageBytes(data)
	if prepErr != nil {
		return PetImagePreview{}, prepErr
	}
	return preview, nil
}

// ReadPetSourceFile 把一个磁盘上的图片文件读成 data URI（拖放进来的入口用）。
//
// 【只认图片扩展名 + 文件头】宠物窗口是透明置顶窗，用户拖进来的东西什么都有；
// 这里挡在入口，比让后续解码失败更容易解释。
func (s *Service) ReadPetSourceFile(path string) (string, error) {
	text := strings.TrimSpace(path)
	if text == "" {
		return "", apperr.Validation("没有可用的文件")
	}
	info, err := os.Stat(text)
	if err != nil {
		return "", apperr.NotFound("文件不存在：" + filepath.Base(text))
	}
	if info.IsDir() {
		return "", apperr.Validation("不能拖入文件夹")
	}
	mime, ok := sourceImageMIME(text)
	if !ok {
		return "", apperr.Validation("只支持 PNG / JPEG 图片（" + filepath.Base(text) + "）")
	}
	if info.Size() > maxPetSpriteBytes {
		return "", apperr.Validation("图片过大（上限 8MB）")
	}
	data, err := os.ReadFile(text)
	if err != nil {
		return "", apperr.Wrap(err)
	}
	if !looksLikeImage(data) {
		return "", apperr.Validation("文件内容不是 PNG / JPEG：" + filepath.Base(text))
	}
	return dataURIPrefix(mime) + base64Encode(data), nil
}

// preparePetImageBytes 是归一化的实际实现（与入口无关，便于测试直接喂字节）。
func preparePetImageBytes(data []byte) (PetImagePreview, error) {
	src, _, err := image.Decode(bytes.NewReader(data))
	if err != nil {
		return PetImagePreview{}, apperr.Validation("这张图解不开，换一张试试")
	}
	scaled := downscaleToFit(src, petImageMaxEdge)
	original, err := encodePNGDataURI(scaled)
	if err != nil {
		return PetImagePreview{}, err
	}

	cut, state := cutFlatBackground(scaled)
	preview := PetImagePreview{Original: original, State: state}
	if cut != nil {
		encoded, encodeErr := encodePNGDataURI(cut)
		if encodeErr != nil {
			return PetImagePreview{}, encodeErr
		}
		preview.Cut = encoded
	}
	return preview, nil
}

// sourceImageMIME 按扩展名给出可接受图片的 MIME；不认识则返回 false。
func sourceImageMIME(path string) (string, bool) {
	switch strings.ToLower(filepath.Ext(path)) {
	case ".png":
		return "image/png", true
	case ".jpg", ".jpeg":
		return "image/jpeg", true
	default:
		return "", false
	}
}

// downscaleToFit 等比缩放到长边不超过 maxEdge（已足够小则只做格式归一）。
//
// 【为什么是 box filter 而不是最近邻】用户给的是照片：最近邻缩到 1/4 会出现
// 明显的锯齿与噪点，抠图时这些噪点会被当成"背景不纯"。box filter 对每个目标像素
// 取源矩形的均值，代价是 O(源像素数) 且只需一遍，1 秒内能处理完 4000×3000。
func downscaleToFit(src image.Image, maxEdge int) *image.RGBA {
	bounds := src.Bounds()
	width, height := bounds.Dx(), bounds.Dy()
	if width <= 0 || height <= 0 {
		return image.NewRGBA(image.Rect(0, 0, 1, 1))
	}
	full := toRGBA(src)

	longest := max(width, height)
	if longest <= maxEdge {
		return full
	}
	ratio := float64(maxEdge) / float64(longest)
	targetW := max(1, int(math.Round(float64(width)*ratio)))
	targetH := max(1, int(math.Round(float64(height)*ratio)))

	dst := image.NewRGBA(image.Rect(0, 0, targetW, targetH))
	for y := 0; y < targetH; y++ {
		y0 := y * height / targetH
		y1 := (y + 1) * height / targetH
		if y1 <= y0 {
			y1 = y0 + 1
		}
		for x := 0; x < targetW; x++ {
			x0 := x * width / targetW
			x1 := (x + 1) * width / targetW
			if x1 <= x0 {
				x1 = x0 + 1
			}
			var sr, sg, sb, sa, count uint64
			for sy := y0; sy < y1; sy++ {
				rowOffset := full.PixOffset(bounds.Min.X+x0, bounds.Min.Y+sy)
				for sx := x0; sx < x1; sx++ {
					sr += uint64(full.Pix[rowOffset])
					sg += uint64(full.Pix[rowOffset+1])
					sb += uint64(full.Pix[rowOffset+2])
					sa += uint64(full.Pix[rowOffset+3])
					rowOffset += 4
					count++
				}
			}
			offset := dst.PixOffset(x, y)
			dst.Pix[offset] = uint8(sr / count)
			dst.Pix[offset+1] = uint8(sg / count)
			dst.Pix[offset+2] = uint8(sb / count)
			dst.Pix[offset+3] = uint8(sa / count)
		}
	}
	return dst
}

// toRGBA 把任意图片转成可原地读写的 RGBA（JPEG 没有 alpha，转换后 alpha 全满）。
func toRGBA(src image.Image) *image.RGBA {
	bounds := src.Bounds()
	dst := image.NewRGBA(image.Rect(0, 0, bounds.Dx(), bounds.Dy()))
	draw.Draw(dst, dst.Bounds(), src, bounds.Min, draw.Src)
	return dst
}

// cutFlatBackground 去掉与四角同色且与边界连通的背景。
//
// 【为什么是泛洪而不是"把白色都变透明"】后者会把主体里的白点（眼睛高光、白毛）
// 一起打穿。泛洪只吃与边界连通的那一片，主体内部的白不受影响。
//
// 返回 nil 表示没有可用结果，状态由第二个返回值说明（已透明 / 不是纯色底）。
func cutFlatBackground(src *image.RGBA) (*image.RGBA, string) {
	bounds := src.Bounds()
	width, height := bounds.Dx(), bounds.Dy()
	if width < 3 || height < 3 {
		return nil, PetCutNotFlat
	}

	// 泛洪在副本上做，且副本恒为 (0,0)-(w,h)：之后所有像素偏移都可以直接用
	// index*4 算，不必反复处理源的 bounds.Min（JPEG 解码出来的 Min 就是 0,0，
	// 但本函数不应依赖这一点）。
	out := image.NewRGBA(image.Rect(0, 0, width, height))
	draw.Draw(out, out.Bounds(), src, bounds.Min, draw.Src)

	// 四角采样：既是底色来源，也是"这是不是纯色背景"的判据。
	corners := [4][2]int{{0, 0}, {width - 1, 0}, {0, height - 1}, {width - 1, height - 1}}
	var sumR, sumG, sumB int
	opaque := 0
	transparent := 0
	for _, corner := range corners {
		offset := (corner[1]*width + corner[0]) * 4
		if out.Pix[offset+3] < petCutAlphaFloor {
			transparent++
			continue
		}
		sumR += int(out.Pix[offset])
		sumG += int(out.Pix[offset+1])
		sumB += int(out.Pix[offset+2])
		opaque++
	}
	if opaque == 0 {
		// 四个角都透明：这张图本来就有透明背景，不需要（也不该）再抠。
		return nil, PetCutAlreadyTransparent
	}
	if transparent > 0 {
		// 有的角透明、有的不透明：不是"一张纯色底的图"，交给用户另想办法。
		return nil, PetCutNotFlat
	}
	baseR := sumR / opaque
	baseG := sumG / opaque
	baseB := sumB / opaque

	closeToBase := func(offset int) bool {
		return absInt(int(out.Pix[offset])-baseR) <= petCutTolerance &&
			absInt(int(out.Pix[offset+1])-baseG) <= petCutTolerance &&
			absInt(int(out.Pix[offset+2])-baseB) <= petCutTolerance
	}

	for _, corner := range corners {
		if !closeToBase((corner[1]*width + corner[0]) * 4) {
			return nil, PetCutNotFlat
		}
	}

	visited := make([]bool, width*height)
	queue := make([]int32, 0, width*height)
	total := width * height

	push := func(x, y int) {
		index := y*width + x
		if visited[index] {
			return
		}
		offset := index * 4
		alpha := out.Pix[offset+3]
		// 已经透明的像素视为背景的一部分：继续往外扩，但不计入"这次吃掉多少"。
		if alpha < petCutAlphaFloor {
			visited[index] = true
			queue = append(queue, int32(index))
			return
		}
		if !closeToBase(offset) {
			return
		}
		visited[index] = true
		queue = append(queue, int32(index))
	}

	for x := 0; x < width; x++ {
		push(x, 0)
		push(x, height-1)
	}
	for y := 0; y < height; y++ {
		push(0, y)
		push(width-1, y)
	}

	removed := 0
	for head := 0; head < len(queue); head++ {
		index := int(queue[head])
		offset := index * 4
		if out.Pix[offset+3] >= petCutAlphaFloor {
			removed++
		}
		out.Pix[offset+3] = 0
		x := index % width
		y := (index - x) / width
		if x > 0 {
			push(x-1, y)
		}
		if x+1 < width {
			push(x+1, y)
		}
		if y > 0 {
			push(x, y-1)
		}
		if y+1 < height {
			push(x, y+1)
		}
	}

	if removed == 0 || float64(removed)/float64(total) < petCutMinRemovedRatio {
		return nil, PetCutNotFlat
	}
	return out, PetCutApplied
}

// encodePNGDataURI 把图片编码成 PNG data URI。
func encodePNGDataURI(img image.Image) (string, error) {
	var buffer bytes.Buffer
	if err := png.Encode(&buffer, img); err != nil {
		return "", apperr.Wrap(err)
	}
	return dataURIPrefix("image/png") + base64Encode(buffer.Bytes()), nil
}

// absInt 返回绝对值（避免为一次比较引入 math.Abs 的 float 转换）。
func absInt(value int) int {
	if value < 0 {
		return -value
	}
	return value
}
