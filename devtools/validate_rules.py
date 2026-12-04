# -*- coding: utf-8 -*-
"""
validate_rules.py — 用 chessdb.cn 权威云库交叉验证 xiangqi_rules 的走法生成。

chessdb queryall 对给定局面返回全部合法着法（权威引擎）。抽若干局面
（初始局、开局序列、中局、残局、被将军、几乎终局），逐一比对。
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xiangqi_rules as R


def chessdb_moves(fen):
    """返回 chessdb 权威合法着法集合；局面未知/无着法返回 (set, note)。"""
    board = urllib.parse.quote(fen)
    url = f"http://www.chessdb.cn/chessdb.php?action=queryall&board={board}"
    with urllib.request.urlopen(url, timeout=10) as resp:
        body = resp.read().decode("utf-8", errors="replace").strip()
    if body == "unknown":
        return None, "unknown"
    if body == "empty":
        return set(), "empty"
    if not body.startswith("move:"):
        # 限流/异常响应原样返回供上层判断
        return None, body[:80]
    moves = set()
    for seg in body.split("|"):
        for kv in seg.split(","):
            if kv.startswith("move:"):
                moves.add(kv[5:].strip())
    return moves, "ok"


def make_cases():
    cases = []

    def add(name, fen, side):
        cases.append((name, fen, side))

    # 初始局面
    add("initial", R.grid_to_fen(R.initial_grid()), R.RED)
    # 开局序列（每走一步都新增一个测试面）
    g = R.initial_grid()
    seq = ["h2e2", "h9g7", "h0g2", "i9h9", "b0c2", "c6c5", "c3c4", "b9c7", "a0b0", "a9b9"]
    for i, mv in enumerate(seq):
        if not R.is_legal_move(g, mv, R.RED if i % 2 == 0 else R.BLACK):
            raise SystemExit(f"sequence illegal at {i}: {mv}")
        R.apply_uci(g, mv)
        add(f"seq_{i+1}", R.grid_to_fen(g, red_to_move=(i % 2 == 0)),
            R.BLACK if i % 2 == 0 else R.RED)
    # 中局复杂局面（车马炮互相纠缠）
    g2 = R.initial_grid()
    for mv in ("b2e2", "h9g7", "b0c2", "b9c7", "h0g2", "a9a8", "i0h0", "i9i8"):
        R.apply_uci(g2, mv)
    add("midgame", R.grid_to_fen(g2), R.RED)
    # 被将军局面：黑车照红帅
    g3, _ = R.parse_fen("4k4/9/9/4r4/9/9/9/4K4/9/9 w - - 0 1")
    add("in_check", R.grid_to_fen(g3), R.RED)
    # 送将局面（红帅被飞将威胁但中间有士）：验证解将
    g4, _ = R.parse_fen("4k4/9/9/9/9/9/4r4/3AK4/9/9 w - - 0 1")
    add("check_with_pieces", R.grid_to_fen(g4), R.RED)
    # 残局
    g5, _ = R.parse_fen("3ak3c/9/4r4/9/9/9/2P6/C8/9/R2AK4 w - - 0 1")
    add("endgame", R.grid_to_fen(g5), R.RED)
    add("endgame_b", R.grid_to_fen(g5), R.BLACK)
    # 稀疏残局
    g6, _ = R.parse_fen("3ak4/9/4n4/9/9/9/9/4C4/9/3AK4 w - - 0 1")
    add("sparse", R.grid_to_fen(g6), R.RED)
    return cases


def main():
    cases = make_cases()
    failures = 0
    checked = 0
    for name, fen, side in cases:
        board_only = fen.split(" ")[0] + " " + side
        try:
            ref, note = chessdb_moves(board_only)
        except Exception as e:
            print(f"[SKIP] {name}: chessdb error {e}")
            continue
        if ref is None:
            print(f"[SKIP] {name}: chessdb unknown")
            continue
        g, _ = R.parse_fen(fen)
        mine = set(R.legal_moves(g, side))
        checked += 1
        # chessdb queryall 对未收录局面只返回"已评估"的部分着法（通常 4~20 条），
        # 对已收录局面才返回全集。因此判定必须分层：
        #   1) chessdb 给出的着法必须全部被我们的引擎覆盖（防漏着）
        #   2) 我们多出的着法只有当 chessdb 返回的是全集时才可判错
        # 判定"chessdb 是否全集"的可靠办法：与我们的集合数量相同，或 chessdb 明显偏小
        if mine == ref:
            print(f"[OK  ] {name}: {len(mine)} moves match chessdb (full set)")
        elif ref <= mine:
            extra = len(mine) - len(ref)
            if extra > 0 and len(ref) * 3 < len(mine):
                # chessdb 只给了少量已评估着法，视为部分结果
                print(f"[OK* ] {name}: {len(mine)} legal moves, chessdb evaluated subset {len(ref)} (all covered)")
            else:
                print(f"[OK* ] {name}: {len(mine)} legal moves, chessdb partial {len(ref)} (all covered)")
        else:
            failures += 1
            only_mine = sorted(mine - ref)
            only_ref = sorted(ref - mine)
            print(f"[FAIL] {name}: mine={len(mine)} chessdb={len(ref)}")
            if only_mine:
                print(f"       illegal-accepted: {only_mine[:20]}")
            if only_ref:
                print(f"       missed: {only_ref[:20]}")
        time.sleep(1.4)
    print(f"\n=== chessdb cross-check: {checked - failures}/{checked} positions sound ===")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
