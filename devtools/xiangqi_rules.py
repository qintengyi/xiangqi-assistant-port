# -*- coding: utf-8 -*-
"""
xiangqi_rules.py — 规则引擎参考实现（与上游 BoardState.swift 语义一致），作为三端测试向量的真值源。

坐标约定（与上游一致）：
  - grid[row][col]：row0 = 黑方底线（屏显上），row9 = 红方底线（屏显下）；col0-8 左→右。
  - UCI：列 a-i 左→右；rank 数字 = 9 - row（红底线 rank0，黑底线 rank9）。
  - FEN：10 段斜杠，段0 = row0；KABNRCP 大写红小写黑；走子方 w/b。
  - 中文记谱：GB/T 14085，红黑均用汉字数字（一二三…九），红从右往左数列（9-col），黑从左往右（col+1）。
"""
from __future__ import annotations
import math

RED = "w"
BLACK = "b"

PIECE_ORDER = "KABNRCP"


def initial_grid():
    g = [[None] * 9 for _ in range(10)]
    back = ["r", "n", "b", "a", "k", "a", "b", "n", "r"]
    for c, p in enumerate(back):
        g[0][c] = p
        g[9][c] = p.upper()
    g[2][1] = g[2][7] = "c"
    g[7][1] = g[7][7] = "C"
    for c in (0, 2, 4, 6, 8):
        g[3][c] = "p"
        g[6][c] = "P"
    return g


def parse_fen(fen):
    """FEN → (grid, side)。非法抛 ValueError。只接受完整 10 行。"""
    parts = fen.strip().split()
    if len(parts) < 2:
        raise ValueError("fen needs board and side")
    rows = parts[0].split("/")
    if len(rows) != 10:
        raise ValueError("fen needs 10 rows")
    g = [[None] * 9 for _ in range(10)]
    for r, row in enumerate(rows):
        c = 0
        for ch in row:
            if ch.isdigit():
                c += int(ch)
            elif ch.isalpha() and ch in "KABNRCPkabnrcp":
                if c > 8:
                    raise ValueError("row overflow")
                g[r][c] = ch
                c += 1
            else:
                raise ValueError(f"bad char {ch}")
        if c != 9:
            raise ValueError(f"row {r} has {c} cols")
    if parts[1] not in ("w", "b"):
        raise ValueError("side must be w/b")
    return g, parts[1]


def grid_to_fen(g, red_to_move=True):
    rows = []
    for r in range(10):
        row = ""
        e = 0
        for c in range(9):
            p = g[r][c]
            if p is None:
                e += 1
            else:
                if e:
                    row += str(e)
                    e = 0
                row += p
        if e:
            row += str(e)
        rows.append(row)
    return "/".join(rows) + (" w" if red_to_move else " b") + " - - 0 1"


def is_valid(g):
    """上游 BoardState.isValid 语义：双方各1将、将在九宫、兵种不超上限（不查缺子）。"""
    kings = {"K": 0, "k": 0}
    counts = {}
    for r in range(10):
        for c in range(9):
            p = g[r][c]
            if p is None:
                continue
            counts[p] = counts.get(p, 0) + 1
            if p == "K":
                kings["K"] += 1
                if not (7 <= r <= 9 and 3 <= c <= 5):
                    return False
            elif p == "k":
                kings["k"] += 1
                if not (0 <= r <= 2 and 3 <= c <= 5):
                    return False
    if kings["K"] != 1 or kings["k"] != 1:
        return False
    limits = {"K": 1, "A": 2, "B": 2, "N": 2, "R": 2, "C": 2, "P": 5,
              "k": 1, "a": 2, "b": 2, "n": 2, "r": 2, "c": 2, "p": 5}
    return all(v <= limits[k] for k, v in counts.items())


def _can_piece_move(g, piece, fc, fr, tc, tr):
    """兵种走位（不含自将检查）。与上游 canPieceMove 一致（含飞将需通路）。"""
    dc = tc - fc
    dr = tr - fr
    ac = abs(dc)
    ar = abs(dr)
    upper = piece.isupper()

    if piece.upper() == "K":
        if ac + ar == 1:
            if not (3 <= tc <= 5):
                return False
            return (7 <= tr <= 9) if upper else (0 <= tr <= 2)
        # 飞将：同列直通对方将
        if fc == tc and g[tr][tc] is not None and g[tr][tc].upper() == "K" \
                and g[tr][tc].isupper() != upper:
            lo, hi = min(fr, tr), max(fr, tr)
            for r in range(lo + 1, hi):
                if g[r][fc] is not None:
                    return False
            return True
        return False

    if piece.upper() == "A":
        return ac == 1 and ar == 1 and (3 <= tc <= 5) and \
            ((7 <= tr <= 9) if upper else (0 <= tr <= 2))

    if piece.upper() == "B":
        if not (ac == 2 and ar == 2):
            return False
        if upper and tr < 5:
            return False
        if not upper and tr > 4:
            return False
        return g[fr + dr // 2][fc + dc // 2] is None

    if piece.upper() == "N":
        if not ((ac == 1 and ar == 2) or (ac == 2 and ar == 1)):
            return False
        if ar == 2:
            leg = (fc, fr + dr // 2)
        else:
            leg = (fc + dc // 2, fr)
        return g[leg[1]][leg[0]] is None

    if piece.upper() == "R":
        if fc != tc and fr != tr:
            return False
        return _blockers(g, fc, fr, tc, tr) == 0

    if piece.upper() == "C":
        if fc != tc and fr != tr:
            return False
        n = _blockers(g, fc, fr, tc, tr)
        return (g[tr][tc] is None and n == 0) or (g[tr][tc] is not None and n == 1)

    if piece.upper() == "P":
        fwd = -1 if upper else 1
        if dr == fwd and dc == 0:
            return True
        crossed = (fr <= 4) if upper else (fr >= 5)
        return crossed and dr == 0 and ac == 1

    return False


def _blockers(g, fc, fr, tc, tr):
    n = 0
    cs = (tc > fc) - (tc < fc)
    rs = (tr > fr) - (tr < fr)
    c, r = fc + cs, fr + rs
    while (c, r) != (tc, tr):
        if g[r][c] is not None:
            n += 1
        c += cs
        r += rs
    return n


def king_pos(g, side):
    target = "K" if side == RED else "k"
    for r in range(10):
        for c in range(9):
            if g[r][c] == target:
                return (c, r)
    return None


def in_check(g, side):
    kp = king_pos(g, side)
    if kp is None:
        return True
    opp_black = side == RED
    for r in range(10):
        for c in range(9):
            p = g[r][c]
            if p is None:
                continue
            if (p.islower()) == opp_black:
                if _can_piece_move(g, p, c, r, kp[0], kp[1]):
                    return True
    return False


def is_legal_move(g, uci, side):
    """uci 如 'h2e2'；side 'w'/'b'。含自将检查。"""
    try:
        fc = ord(uci[0]) - ord("a")
        fr = 9 - int(uci[1])
        tc = ord(uci[2]) - ord("a")
        tr = 9 - int(uci[3])
    except (IndexError, ValueError):
        return False
    if not (0 <= fc <= 8 and 0 <= tc <= 8 and 0 <= fr <= 9 and 0 <= tr <= 9):
        return False
    if (fc, fr) == (tc, tr):
        return False
    p = g[fr][fc]
    if p is None:
        return False
    if p.isupper() != (side == RED):
        return False
    d = g[tr][tc]
    if d is not None and d.isupper() == p.isupper():
        return False
    if not _can_piece_move(g, p, fc, fr, tc, tr):
        return False
    g2 = [row[:] for row in g]
    g2[tr][tc] = p
    g2[fr][fc] = None
    return not in_check(g2, side)


def legal_moves(g, side):
    out = []
    for fr in range(10):
        for fc in range(9):
            p = g[fr][fc]
            if p is None or p.isupper() != (side == RED):
                continue
            for tr in range(10):
                for tc in range(9):
                    uci = chr(ord("a") + fc) + str(9 - fr) + chr(ord("a") + tc) + str(9 - tr)
                    if is_legal_move(g, uci, side):
                        out.append(uci)
    return out


def apply_uci(g, uci):
    fc = ord(uci[0]) - ord("a")
    fr = 9 - int(uci[1])
    tc = ord(uci[2]) - ord("a")
    tr = 9 - int(uci[3])
    g[tr][tc] = g[fr][fc]
    g[fr][fc] = None


def inferred_move(ga, gb):
    """从局面 ga 到 gb 推断的单步走法（结构层面）。与上游 inferredMove 一致。"""
    removed, added = [], []
    for r in range(10):
        for c in range(9):
            a, b = ga[r][c], gb[r][c]
            if a == b:
                continue
            if a is not None:
                removed.append(((c, r), a))
            if b is not None:
                added.append(((c, r), b))
    if len(added) != 1:
        return None
    (tc, tr), piece = added[0]
    matching = [(pos, p) for (pos, p) in removed if p == piece and pos != (tc, tr)]
    if len(matching) != 1:
        return None
    (fc, fr), _ = matching[0]
    if ga[fr][fc] != piece or gb[fr][fc] is not None or gb[tr][tc] != piece:
        return None
    captured = ga[tc][tr]
    if captured is not None:
        if captured.isupper() == piece.isupper():
            return None
        if len(removed) != 2 or not any(pos == (tc, tr) and p == captured for pos, p in removed):
            return None
    elif len(removed) != 1:
        return None
    return chr(ord("a") + fc) + str(9 - fr) + chr(ord("a") + tc) + str(9 - tr)


def rotated180(g):
    return [[g[9 - r][8 - c] for c in range(9)] for r in range(10)]


def canonical_orientation(g):
    if is_valid(g):
        return g, False
    rg = rotated180(g)
    if is_valid(rg):
        return rg, True
    return g, False


def temporal_consensus(observations, minimum_agreement=0.67):
    """多次观测逐格投票。返回共识 grid 或 None。"""
    if not observations:
        return None
    required = max(1, math.ceil(len(observations) * minimum_agreement))
    consensus = [[None] * 9 for _ in range(10)]
    for r in range(10):
        for c in range(9):
            votes = {}
            for obs in observations:
                votes[obs[r][c]] = votes.get(obs[r][c], 0) + 1
            winner = None
            best = -1
            for k, v in votes.items():
                if v > best:
                    best = v
                    winner = k
            if winner is None or best < required:
                return None
            consensus[r][c] = winner
    return consensus if is_valid(consensus) else None


# ---------------------------------------------------------------- 中文记谱

CN_NAME = {
    ("K", True): "帅", ("K", False): "将",
    ("A", True): "仕", ("A", False): "士",
    ("B", True): "相", ("B", False): "象",
    ("N", True): "马", ("N", False): "马",
    ("R", True): "车", ("R", False): "车",
    ("C", True): "炮", ("C", False): "炮",
    ("P", True): "兵", ("P", False): "卒",
}
CN_DIGITS = ["一", "二", "三", "四", "五", "六", "七", "八", "九"]


def chinese_notation(g, uci):
    """UCI → 中文纵线记谱。与上游 ChineseNotation.swift 一致。"""
    fc = ord(uci[0]) - ord("a")
    fr = 9 - int(uci[1])
    tc = ord(uci[2]) - ord("a")
    tr = 9 - int(uci[3])
    piece = g[fr][fc]
    if piece is None:
        return uci
    is_red = piece.isupper()
    name = CN_NAME[(piece.upper(), is_red)]
    from_cn = 9 - fc if is_red else fc + 1
    to_cn = 9 - tc if is_red else tc + 1

    # 同列同兵种消歧
    rows = [r for r in range(10) if g[r][fc] == piece]
    prefix = None
    if len(rows) == 2:
        if is_red:
            prefix = ("前" if fr == rows[0] else "后") + name
        else:
            prefix = ("前" if fr == rows[1] else "后") + name
    elif len(rows) == 3:
        if is_red:
            prefix = ("前" if fr == rows[0] else "后" if fr == rows[2] else "中") + name
        else:
            prefix = ("前" if fr == rows[2] else "后" if fr == rows[0] else "中") + name
    subject = prefix if prefix else f"{name}{CN_DIGITS[from_cn - 1]}"

    if fr == tr:
        return subject + "平" + CN_DIGITS[to_cn - 1]
    advancing = (tr < fr) if is_red else (tr > fr)
    direction = "进" if advancing else "退"
    if piece.upper() in ("N", "B", "A"):
        dest = CN_DIGITS[to_cn - 1]
    else:
        dest = CN_DIGITS[abs(tr - fr) - 1]
    return subject + direction + dest
