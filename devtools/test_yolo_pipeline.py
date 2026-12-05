# -*- coding: utf-8 -*-
"""用智囊同款 YOLO CoreML 模型在测试向量上验证识别管线（coremltools + PIL）。
模拟 iOS 端 YoloRecognizer 的完整逻辑：letterbox → 640 检测 → 网格映射 → BoardState。"""
import sys, glob, os
from PIL import Image

COREML_DIR = r"C:\Users\Administrator\Desktop\象棋移植\reference-analysis\app1\Payload\Chess.app"
TEST_DIR = r"C:\Users\Administrator\Desktop\象棋移植\shared-assets\test-vectors"

# 类名映射：b*/r* 黑/红; c车 h马 e象 g士 k将 p炮 s兵 (dk/dt/bd 忽略, bd=棋盘)
KIND = {"c": "R", "h": "N", "e": "B", "g": "A", "k": "K", "p": "C", "s": "P"}

def letterbox(img, size=640):
    scale = size / max(img.size)
    w, h = img.size[0] * scale, img.size[1] * scale
    canvas = Image.new("RGB", (size, size), (114, 114, 114))
    canvas.paste(img.resize((int(w), int(h)), Image.LANCZOS), (int((size - w) / 2), int((size - h) / 2)))
    return canvas

def run_model(model, img):
    """coremltools prediction，返回 [(label, conf, (x,y,w,h) 归一化)]"""
    import coremltools as ct
    pred = model.predict({"image": img})
    out = []
    conf = pred.get("confidence")
    coords = pred.get("coordinates")
    if conf is None:
        return out
    import numpy as np
    conf = np.array(conf) if not isinstance(conf, np.ndarray) else conf
    coords = np.array(coords) if not isinstance(coords, np.ndarray) else coords
    names = ["bc","rc","bh","rh","be","re","bg","rg","bk","rk","bp","rp","bs","rs","dk","dt"]
    for i in range(conf.shape[0]):
        cls = int(np.argmax(conf[i]))
        c = float(conf[i][cls])
        if c < 0.25: continue
        x, y, w, h = [float(v) for v in coords[i]]
        out.append((names[cls], c, (x, y, w, h)))
    return out

def board_to_fen(cells):
    """cells: {(col,row): 'R'/'r'...}，row0=黑上红下同 ONNX 管线"""
    fen_rows = []
    for r in range(10):
        row, empty = [], 0
        for c in range(9):
            p = cells.get((c, r))
            if p:
                if empty: row.append(str(empty)); empty = 0
                row.append(p)
            else:
                empty += 1
        if empty: row.append(str(empty))
        fen_rows.append("".join(row))
    return "/".join(fen_rows)

def main():
    import coremltools as ct
    board_m = ct.models.MLModel(os.path.join(COREML_DIR, "BoardDetector.mlmodelc"))
    piece_m = ct.models.MLModel(os.path.join(COREML_DIR, "PieceDetector.mlmodelc"))
    print("== models loaded ==")

    for path in sorted(glob.glob(os.path.join(TEST_DIR, "*.png"))):
        name = os.path.basename(path)
        img = Image.open(path).convert("RGB")
        W, H = img.size
        # 阶段1：整图 → BoardDetector
        dets = run_model(board_m, letterbox(img))
        bd = [d for d in dets if d[0] == "bd"]
        if bd:
            x, y, w, h = max(bd, key=lambda d: d[1])[2]
            bx, by, bw, bh = x * W, y * H, w * W, h * H
        else:
            pieces = [d for d in dets if d[0] not in ("bd", "dk", "dt")]
            if not pieces:
                print(f"{name}: NO BOARD, dets={[(d[0], round(d[1],2)) for d in dets]}")
                continue
            xs = [d[2][0] * W for d in pieces]; ys = [d[2][1] * H for d in pieces]
            ws = [d[2][2] * W for d in pieces]; hs = [d[2][3] * H for d in pieces]
            bx = min([x for x in xs] + [x + w for x, w in zip(xs, ws)])
            by = min([y for y in ys] + [y + h for y, h in zip(ys, hs)])
            bx2 = max([x for x in xs] + [x + w for x, w in zip(xs, ws)])
            by2 = max([y for y in ys] + [y + h for y, h in zip(ys, hs)])
            bx, by = max(0, bx - (bx2 - bx) * 0.06), max(0, by - (by2 - by) * 0.06)
            bw, bh = bx2 + (bx2 - bx) * 0.06 - bx, by2 + (by2 - by) * 0.06 - by
        # 阶段2：裁剪棋盘 → PieceDetector
        crop = img.crop((bx, by, bx + bw, by + bh))
        pdets = run_model(piece_m, letterbox(crop))
        cells = {}
        confs = []
        for label, conf, (x, y, w, h) in pdets:
            if label in ("bd", "dk", "dt"): continue
            side = label[0]
            kind = KIND.get(label[1])
            if not kind: continue
            ch = kind.upper() if side == "r" else kind.lower()
            cw, chh = crop.size
            col = round(x * cw and (x + w / 2) * 8)
            # 归一化中心 → 网格
            cx, cy = (x + w / 2), (y + h / 2)
            col = min(8, max(0, int(round(cx * 8))))
            row = min(9, max(0, int(round(cy * 9))))
            cells[(col, row)] = ch
            confs.append(conf)
        fen = board_to_fen(cells)
        avg = sum(confs) / len(confs) if confs else 0
        print(f"{name}: pieces={len(cells)} conf={avg:.2f}")
        print(f"  FEN: {fen} w")

if __name__ == "__main__":
    sys.exit(main())
