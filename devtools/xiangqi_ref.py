# -*- coding: utf-8 -*-
"""
xiangqi_ref.py — 象棋助手移植项目的 Python 参考实现。

作用：
  1. 验证 shared-assets 两个 ONNX 模型的完整识别管线（pose 定位 + layout 整盘识别），
     保证三端（Windows/Android/iOS）移植前先弄清预处理与输出解析的每个细节。
  2. 生成三端共用的测试棋盘图片 + 期望结果（test vectors）。
  3. 提供规则引擎参考实现（FEN/走法/合法性/中文记谱），供三端测试向量比对。

仅依赖：numpy、onnxruntime、Pillow。用项目根的 .venv 运行。
"""
from __future__ import annotations
import json
import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "shared-assets", "models")
OUT = os.path.join(ROOT, "shared-assets", "test-vectors")

MEAN = np.array([123.675, 116.28, 103.53], dtype=np.float32)
STD = np.array([58.395, 57.12, 57.375], dtype=np.float32)

LABELS = [".", "x", "K", "A", "B", "N", "R", "C", "P",
          "k", "a", "b", "n", "r", "c", "p"]

# ---------------------------------------------------------------- 规则引擎参考


def initial_grid():
    """10 行 × 9 列，None=空。row0=黑方底线（屏显上），row9=红方底线。"""
    g = [[None] * 9 for _ in range(10)]
    back = ["r", "n", "b", "a", "k", "a", "b", "n", "r"]
    for c, p in enumerate(back):
        g[0][c] = p  # 黑
        g[9][c] = p.upper()  # 红
    g[2][1] = g[2][7] = "c"
    g[7][1] = g[7][7] = "C"
    for c in (0, 2, 4, 6, 8):
        g[3][c] = "p"
        g[6][c] = "P"
    return g


def apply_uci(grid, uci):
    """按内部行列（col0-8 左→右, row0-9 黑上红下）应用 'h2e2' 这类 UCI。
    UCI 约定：列 a-i 左→右；rank 数字 = 9 - row。"""
    fc = ord(uci[0]) - ord("a")
    fr = 9 - int(uci[1])
    tc = ord(uci[2]) - ord("a")
    tr = 9 - int(uci[3])
    grid[tr][tc] = grid[fr][fc]
    grid[fr][fc] = None
    return grid


def grid_to_fen(grid, red_to_move=True):
    rows = []
    for r in range(10):
        row = ""
        empty = 0
        for c in range(9):
            p = grid[r][c]
            if p is None:
                empty += 1
            else:
                if empty:
                    row += str(empty)
                    empty = 0
                row += p
        if empty:
            row += str(empty)
        rows.append(row)
    return "/".join(rows) + (" w" if red_to_move else " b") + " - - 0 1"


# ---------------------------------------------------------------- 图像预处理


def preprocess(img: Image.Image, w: int, h: int) -> np.ndarray:
    """拉伸到 w×h，RGB，CHW，(px-mean)/std。输入 [1,3,h,w] float32。"""
    im = img.convert("RGB").resize((w, h), Image.BILINEAR)
    a = np.asarray(im, dtype=np.float32)  # HWC
    chw = np.transpose(a, (2, 0, 1))  # CHW
    return ((chw - MEAN[:, None, None]) / STD[:, None, None])[None].astype(np.float32)


# ---------------------------------------------------------------- 识别管线


class Pipeline:
    def __init__(self):
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        self.pose = ort.InferenceSession(os.path.join(ASSETS, "pose.onnx"), so)
        self.layout = ort.InferenceSession(
            os.path.join(ASSETS, "layout_recognition.onnx"), so)

    def pose_rect(self, img: Image.Image):
        """返回归一化棋盘矩形 (x, y, w, h) 或 None。照搬 TheOnePoseRecognizer.swift。"""
        names = [o.name for o in self.pose.get_outputs()]
        outs = self.pose.run(None, {"input": preprocess(img, 256, 256)})
        by = dict(zip(names, outs))
        simx = by["simcc_x"]
        simy = by["simcc_y"]
        xa = np.asarray(simx)[0]  # [4,512]
        ya = np.asarray(simy)[0]
        iw, ih = img.size
        pts = []
        conf = 0.0
        for i in range(4):
            xb = int(np.argmax(xa[i]))
            yb = int(np.argmax(ya[i]))
            xv = float(xa[i][xb])
            yv = float(ya[i][yb])
            pts.append((xb / 2.0, yb / 2.0))
            conf += math.sqrt(max(0.0, xv * yv))
        if conf / 4.0 <= 0.15:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        min_x = min(xs) / 256.0 * iw
        max_x = max(xs) / 256.0 * iw
        min_y = min(ys) / 256.0 * ih
        max_y = max(ys) / 256.0 * ih
        pad_x = (max_x - min_x) * 0.06
        pad_y = (max_y - min_y) * 0.06
        rx = max(0.0, min_x - pad_x)
        ry = max(0.0, min_y - pad_y)
        rw = min(iw, max_x + pad_x) - rx
        rh = min(ih, max_y + pad_y) - ry
        aspect = rw / max(rh, 1e-3)
        if aspect <= 0.65 or aspect >= 1.15:
            return None
        # 水平微调（照搬上游）
        nx, ny = rx / iw, ry / ih
        nw, nh = rw / iw, rh / ih
        bias = min(0.008, max(0.0, 1.0 - (nx + nw)))
        nx += bias
        return (nx, ny, nw, nh)

    def layout_state(self, board_img: Image.Image):
        """识别棋盘区域 → (grid, confidence, wasReversed)。照搬 TheOneLayoutRecognizer.swift。"""
        names = [o.name for o in self.layout.get_outputs()]
        outs = self.layout.run(None, {"input": preprocess(board_img, 315, 280)})
        arr = np.asarray(outs[names.index("output")])[0]  # [90,16]
        if arr.shape[0] < 90:
            return None
        grid = [[None] * 9 for _ in range(10)]
        total = 0.0
        for idx in range(90):
            row = arr[idx]
            best = int(np.argmax(row))
            total += float(row[best])
            col, r = idx % 9, idx // 9
            lab = LABELS[best]
            if lab != "." and lab != "x":
                grid[r][col] = lab
        conf = total / 90.0

        def valid(g):
            # 双方各1将、将帅在九宫、兵种不超上限
            kinds = {}
            kings = {"K": 0, "k": 0}
            for r in range(10):
                for c in range(9):
                    p = g[r][c]
                    if p is None:
                        continue
                    kinds[p] = kinds.get(p, 0) + 1
                    if p == "K":
                        kings["K"] += 1
                        if not (7 <= r <= 9 and 3 <= c <= 5):
                            return False
                    if p == "k":
                        kings["k"] += 1
                        if not (0 <= r <= 2 and 3 <= c <= 5):
                            return False
            if kings["K"] != 1 or kings["k"] != 1:
                return False
            limits = {"K": 1, "A": 2, "B": 2, "N": 2, "R": 2, "C": 2, "P": 5,
                      "k": 1, "a": 2, "b": 2, "n": 2, "r": 2, "c": 2, "p": 5}
            return all(v <= limits[k] for k, v in kinds.items())

        def rot(g):
            return [[g[9 - r][8 - c] for c in range(9)] for r in range(10)]

        if valid(grid):
            return grid, conf, False
        rg = rot(grid)
        if valid(rg):
            return rg, conf, True
        return grid, conf, False

    def recognize(self, img: Image.Image, fixed_rect=None):
        rect = fixed_rect if fixed_rect is not None else self.pose_rect(img)
        if rect is None:
            return None
        nx, ny, nw, nh = rect
        W, H = img.size
        crop = img.crop((int(nx * W), int(ny * H),
                         int((nx + nw) * W), int((ny + nh) * H)))
        grid, conf, rev = self.layout_state(crop)
        return {"rect": rect, "grid": grid, "confidence": conf,
                "was_reversed": rev, "valid": self._is_valid(grid)}

    @staticmethod
    def _is_valid(g):
        kinds, kings = {}, {"K": 0, "k": 0}
        for r in range(10):
            for c in range(9):
                p = g[r][c]
                if p is None:
                    continue
                kinds[p] = kinds.get(p, 0) + 1
                if p == "K":
                    kings["K"] += 1
                    if not (7 <= r <= 9 and 3 <= c <= 5):
                        return False
                if p == "k":
                    kings["k"] += 1
                    if not (0 <= r <= 2 and 3 <= c <= 5):
                        return False
        if kings["K"] != 1 or kings["k"] != 1:
            return False
        limits = {"K": 1, "A": 2, "B": 2, "N": 2, "R": 2, "C": 2, "P": 5,
                  "k": 1, "a": 2, "b": 2, "n": 2, "r": 2, "c": 2, "p": 5}
        return all(v <= limits[k] for k, v in kinds.items())


# ---------------------------------------------------------------- 合成棋盘渲染

CN_CHAR = {
    "K": "帥", "A": "仕", "B": "相", "N": "馬", "R": "車", "C": "炮", "P": "兵",
    "k": "將", "a": "士", "b": "象", "n": "馬", "r": "車", "c": "砲", "p": "卒",
}

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
]


def _font(size):
    for p in FONT_CANDIDATES:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_board(grid, out_w=720, margin=60, style="wood", red_to_move=True):
    """画一张包含棋盘的图。board 区域 9:10。返回 PIL Image 与棋盘像素矩形。"""
    cell = min((out_w - 2 * margin) // 8, (int((out_w - 2 * margin) * 10 / 9)) // 9)
    bw = cell * 8
    bh = cell * 9
    bx = (out_w - bw) // 2
    by = margin
    out_h = by * 2 + bh
    img = Image.new("RGB", (out_w, out_h),
                    (240, 234, 214) if style == "wood" else (43, 122, 74))
    d = ImageDraw.Draw(img)
    line = (90, 60, 30) if style == "wood" else (230, 226, 200)
    # 网格
    for r in range(10):
        d.line([(bx, by + r * cell), (bx + bw, by + r * cell)], fill=line, width=2)
    for c in range(9):
        d.line([(bx + c * cell, by), (bx + c * cell, by + 4 * cell)], fill=line, width=2)
        d.line([(bx + c * cell, by + 5 * cell), (bx + c * cell, by + bh)], fill=line, width=2)
    # 楚河汉界
    if style == "wood":
        f_river = _font(int(cell * 0.5))
        d.text((bx + bw * 0.15, by + 4.35 * cell), "楚  河", font=f_river, fill=(150, 120, 80))
        d.text((bx + bw * 0.62, by + 4.35 * cell), "汉  界", font=f_river, fill=(150, 120, 80))
    # 九宫斜线
    for (r0, r1) in ((0, 2), (7, 9)):
        d.line([(bx + 3 * cell, by + r0 * cell), (bx + 5 * cell, by + r1 * cell)], fill=line, width=1)
        d.line([(bx + 5 * cell, by + r0 * cell), (bx + 3 * cell, by + r1 * cell)], fill=line, width=1)
    # 棋子
    f = _font(int(cell * 0.62))
    radius = int(cell * 0.46)
    for r in range(10):
        for c in range(9):
            p = grid[r][c]
            if p is None:
                continue
            cx, cy = bx + c * cell, by + r * cell
            red = p.isupper()
            fill = (236, 224, 196)
            ring = (200, 60, 40) if red else (20, 20, 20)
            d.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                      fill=fill, outline=ring, width=3)
            ch = CN_CHAR[p]
            d.text((cx, cy), ch, font=f, fill=ring, anchor="mm")
    return img, (bx, by, bw, bh)


def compose_screenshot(board_img, board_rect, canvas_w, canvas_h,
                       bg=(24, 26, 32), topbar=90):
    """把棋盘放进一张模拟手机截屏的大图（带顶部栏和底部区域）。"""
    bx, by, bw, bh = board_rect
    canvas = Image.new("RGB", (canvas_w, canvas_h), bg)
    d = ImageDraw.Draw(canvas)
    d.rectangle([0, 0, canvas_w, topbar], fill=(36, 40, 50))
    f = _font(28)
    d.text((24, topbar // 2), "天天象棋 · 对局中", font=f, fill=(220, 220, 220), anchor="lm")
    # 棋盘居中放置
    px = (canvas_w - bw) // 2
    py = topbar + (canvas_h - topbar - bh) // 2
    # 重新以偏移画棋盘：直接整图粘贴
    canvas.paste(board_img, (px - bx, py - by))
    d.rectangle([px - 4, py - 4, px + bw + 4, py + bh + 4], outline=(90, 90, 90), width=2)
    return canvas


# ---------------------------------------------------------------- 主流程


def rule_vectors():
    """规则引擎向量：FEN / 走法 / 记谱 / 旋转 / 共识 / 轮转推断。"""
    vec = {"fen_roundtrip": [], "legal_moves": [], "inferred_moves": [],
           "notation": [], "rotation": [], "terminal": []}

    def fen_case(fen, valid):
        vec["fen_roundtrip"].append({"fen": fen, "valid": valid})

    fen_case("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", True)
    fen_case("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR b - - 0 1", True)
    fen_case("4k4/9/9/9/9/9/9/9/9/4K4 w - - 0 1", True)
    fen_case("R3k4/9/4R4/9/9/9/9/9/9/4K4 b - - 0 1", True)
    fen_case("3ak4/9/4r4/9/9/9/2P6/C8/9/R2AK4 w - - 0 1", True)
    fen_case("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKAB w - - 0 1", False)
    fen_case("2k7/9/9/9/9/9/9/9/9/2K7 w - - 0 1", False)
    fen_case("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR1 w - - 0 1", False)

    # 合法走法判断: (fen, uci, movingSide w/b, expected)
    lm = [
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "h2e2", "w", True),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "b0c2", "w", True),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "e6e5", "w", True),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "e6e7", "w", False),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "h0g2", "w", True),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "e3e4", "w", False),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "b2e2", "w", False),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "i0h0", "w", False),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1", "h9g7", "w", False),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR b - - 0 1", "h9g7", "b", True),
        ("rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR b - - 0 1", "h2e2", "b", False),
        ("4k4/9/9/9/9/R3P4/9/9/9/4K4 w - - 0 1", "a5e5", "w", True),
        ("4k4/9/9/9/9/R3P4/9/9/9/4K4 w - - 0 1", "a5a9", "w", True),
        ("3ak3c/9/4r4/9/9/9/2P6/C8/9/R2AK4 w - - 0 1", "b7e7", "w", True),
        ("3ak3c/9/4r4/9/9/9/2P6/C8/9/R2AK4 w - - 0 1", "a9a3", "w", False),
        ("3ak3c/9/4r4/9/9/9/2P6/C8/9/R2AK4 b - - 0 1", "e2e6", "b", True),
        ("3ak3c/9/4r4/9/9/9/2P6/C8/9/R2AK4 b - - 0 1", "e1e0", "b", False),
    ]
    vec["legal_moves"] = [
        {"fen": f, "uci": u, "side": s, "legal": e} for (f, u, s, e) in lm]

    # 走法推断(局面转换): from_fen --apply--> to_fen, expected inferred uci
    def apply_seq(fen_board_side, moves):
        g = fen_to_grid(fen_board_side)
        for m in moves:
            apply_uci(g, m)
        return grid_to_fen(g, red_to_move=True)

    def fen_to_grid(fen):
        rows = fen.split(" ")[0].split("/")
        g = [[None] * 9 for _ in range(10)]
        for r, row in enumerate(rows):
            c = 0
            for ch in row:
                if ch.isdigit():
                    c += int(ch)
                else:
                    g[r][c] = ch
                    c += 1
        return g

    pairs = []
    f0 = "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR"
    pairs.append((f0 + " w", ["h2e2"], "h2e2"))
    f1 = apply_seq(f0, ["h2e2"])
    pairs.append((f1 + " b", ["h9g7"], "h9g7"))
    f2 = apply_seq(f0, ["h2e2", "h9g7"])
    pairs.append((f2 + " w", ["h0g2"], "h0g2"))
    # 吃子: 炮吃马(需先造成可吃局面)
    fc = "2nak3/9/2n5/9/9/9/9/4C4/9/2NAK3"
    pairs.append((fc + " w", ["e7c7"], "e7c7"))  # 红炮吃黑马(隔一子? 路径 e7->c7 横向, 无遮挡, 直接吃)
    vec["inferred_moves"] = [{"before": a, "after": apply_seq(a.replace(" w", "").replace(" b", "") + " w", [m]) + " b", "move": m}
                             for (a, m, _e) in [(p[0], p[1], None) for p in pairs]]

    # 中文记谱: (fen, uci, expected)
    vec["notation"] = [
        {"fen": "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1",
         "uci": "h2e2", "cn": "炮二平五"},
        {"fen": "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1",
         "uci": "h0g2", "cn": "马二进三"},
        {"fen": "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1",
         "uci": "e6e5", "cn": "兵五进一"},
        {"fen": "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR b - - 0 1",
         "uci": "h9g7", "cn": "马8进7"},
        {"fen": "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1",
         "uci": "b0c2", "cn": "马八进七"},
        {"fen": "rnbakabnr/9/1c5c1/p1p1p1p1p/9/9/P1P1P1P1P/1C5C1/9/RNBAKABNR w - - 0 1",
         "uci": "a0a1", "cn": "车九进一"},
        {"fen": "4k4/9/9/9/9/R3P4/9/9/9/4K4 w - - 0 1",
         "uci": "a5e5", "cn": "车五平五"},
        {"fen": "3ak3c/9/4r4/9/9/9/2P6/C8/9/R2AK4 w - - 0 1",
         "uci": "b7e7", "cn": "炮五平四"},
    ]

    # 旋转: reversed layout canonicalizes back
    vec["rotation"] = [
        {"initial_rotated": True,
         "note": "180度旋转后的初始局面 canonicalOrientation 应翻回并 wasReversed=true"},
    ]

    # 终局: 无合法走法
    vec["terminal"] = [
        {"fen": "R3k4/9/4R4/9/9/9/9/9/9/4K4 b - - 0 1", "side": "b", "no_legal_moves": True},
        {"fen": "3ak3c/9/4r4/9/9/9/2P6/C8/9/R2AK4 b - - 0 1", "side": "b", "no_legal_moves": False},
    ]
    return vec


def run_verify():
    os.makedirs(OUT, exist_ok=True)
    pipe = Pipeline()
    vectors = []

    scenarios = []

    # 1) 初始局面（纯棋盘图）
    g0 = initial_grid()
    img, rect = render_board(g0, style="wood")
    scenarios.append(("initial_board", img, [r[:] for r in g0], True))

    # 2) 开局四步（全合法）：炮二平五 马8进7 马二进三 车9平8
    g1 = initial_grid()
    for mv in ("h2e2", "h9g7", "h0g2", "i9h9"):
        apply_uci(g1, mv)
    img1, rect1 = render_board(g1, style="wood")
    scenarios.append(("opening_4ply", img1, [r[:] for r in g1], True))

    # 2b) 中局十步（全合法）：炮二平五 马8进7 马二进三 车9平8 马八进七 卒3进1 兵七进一 马2进3 车九平八 车1平2
    g1b = initial_grid()
    for mv in ("h2e2", "h9g7", "h0g2", "i9h9", "b0c2", "c6c5", "c2c3", "b9c7", "a0b0", "a9b9"):
        apply_uci(g1b, mv)
    img1b, rect1b = render_board(g1b, style="wood")
    scenarios.append(("midgame_10ply", img1b, [r[:] for r in g1b], True))

    # 2c) 残局稀疏1：车炮对车士
    g1c = [[None] * 9 for _ in range(10)]
    g1c[0][3] = "a"; g1c[0][4] = "k"; g1c[1][4] = "r"
    g1c[7][1] = "C"; g1c[9][4] = "K"; g1c[9][0] = "R"
    img1c, rect1c = render_board(g1c, style="wood")
    scenarios.append(("endgame_rook_cannon", img1c, [r[:] for r in g1c], True))

    # 2d) 残局稀疏2：马炮兵
    g1d = [[None] * 9 for _ in range(10)]
    g1d[0][4] = "k"; g1d[2][2] = "n"; g1d[3][5] = "c"
    g1d[6][4] = "P"; g1d[9][4] = "K"; g1d[9][3] = "A"; g1d[9][2] = "B"
    img1d, rect1d = render_board(g1d, style="wood")
    scenarios.append(("endgame_sparse2", img1d, [r[:] for r in g1d], True))

    # 3) 手机截图风格：初始局面嵌入深色截图
    g2 = initial_grid()
    img2, rect2 = render_board(g2, style="green")
    shot = compose_screenshot(img2, rect2, 1080, 2100)
    scenarios.append(("phone_screenshot_initial", shot, [r[:] for r in g2], True))

    # 4) 手机截图风格：中局
    g3 = initial_grid()
    for mv in ("h2e2", "h9g7", "h0g2", "i9h9", "i0i1", "b9c7"):
        apply_uci(g3, mv)
    img3, rect3 = render_board(g3, style="green")
    shot3 = compose_screenshot(img3, rect3, 1080, 2100)
    scenarios.append(("phone_screenshot_midgame", shot3, [r[:] for r in g3], True))

    # 5) 反转视角：黑在底部（渲染时把 grid 旋转 180 后画）
    g4 = initial_grid()
    for mv in ("h2e2", "h9g7"):
        apply_uci(g4, mv)
    rot = [[g4[9 - r][8 - c] for c in range(9)] for r in range(10)]
    img4, rect4 = render_board(rot, style="wood")
    scenarios.append(("reversed_view", img4, [r[:] for r in g4], True))

    results = []
    for name, img, truth, _red in scenarios:
        rec = pipe.recognize(img)
        expected_fen = grid_to_fen(truth)
        if rec is None:
            results.append({"name": name, "ok": False, "error": "pose failed"})
            print(f"[FAIL] {name}: pose 定位失败")
            continue
        got_fen = grid_to_fen(rec["grid"], red_to_move=True)
        # 识别的 grid 与期望比（忽略走子方）
        got_only = got_fen.split(" ")[0]
        exp_only = expected_fen.split(" ")[0]
        ok = got_only == exp_only and rec["valid"]
        results.append({
            "name": name, "ok": ok,
            "expected": exp_only, "got": got_only,
            "confidence": round(rec["confidence"], 4),
            "was_reversed": rec["was_reversed"],
            "rect": [round(v, 4) for v in rec["rect"]],
        })
        img.save(os.path.join(OUT, name + ".png"))
        print(f"[{'OK ' if ok else 'FAIL'}] {name}: conf={rec['confidence']:.3f} "
              f"rev={rec['was_reversed']} rect={[round(v,3) for v in rec['rect']]}")
        if not ok:
            print(f"       expected {exp_only}")
            print(f"       got      {got_only}")

    n_ok = sum(1 for r in results if r.get("ok"))
    print(f"\n=== {n_ok}/{len(results)} scenarios recognized correctly ===")
    with open(os.path.join(OUT, "recognition_vectors.json"), "w", encoding="utf-8") as f:
        json.dump({"scenarios": results}, f, ensure_ascii=False, indent=2)
    return n_ok, len(results)


if __name__ == "__main__":
    ok, total = run_verify()
    sys.exit(0 if ok == total else 1)
