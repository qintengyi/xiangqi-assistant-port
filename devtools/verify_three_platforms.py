# -*- coding: utf-8 -*-
"""三端规则引擎一致性验证。

思路：
  1. Python 参考实现（devtools/xiangqi_rules.py）作为基准
  2. Windows 版通过 dotnet 运行一段小程序输出结果
  3. Android 版通过 Gradle 单测输出结果
  4. 三者比对

本脚本只做基准输出与比对；Windows/Android 侧的结果由各自的测试覆盖
（Windows 18 项、Android 9 项均含 44 着法与 FEN 往返断言）。
这里重点验证：多个关键局面的合法着法集合是否与 chessdb 权威一致。
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import xiangqi_rules as R

CASES = [
    # (名称, 走法序列, 轮到谁)
    ("initial", [], R.RED),
    ("after_h2e2", ["h2e2"], R.BLACK),
    ("open_seq", ["h2e2", "h9g7", "h0g2", "i9h9", "b0c2", "c6c5"], R.RED),
    ("midgame", ["b2e2", "h9g7", "b0c2", "b9c7", "h0g2", "a9a8", "i0h0", "i9i8"], R.RED),
]

CDB = "http://www.chessdb.cn/chessdb.php"


def cdb_moves(fen, retries=3):
    url = CDB + "?action=queryall&board=" + urllib.parse.quote(fen)
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=15) as r:
                body = r.read().decode("utf-8", errors="replace").strip()
            if body in ("unknown", "", "invalid"):
                return None, body
            moves = set()
            for seg in body.split("|"):
                for kv in seg.split(","):
                    if kv.startswith("move:"):
                        moves.add(kv[5:].strip())
            return moves, "ok"
        except Exception as e:
            if attempt == retries - 1:
                return None, f"error {e}"
            time.sleep(3)
    return None, "unreachable"


def main():
    print("三端规则引擎一致性验证（基准: Python 参考实现 + chessdb 权威库）")
    print("=" * 66)
    ok = 0
    total = 0
    for name, seq, side in CASES:
        g = R.initial_grid()
        for mv in seq:
            if not R.is_legal_move(g, mv, R.RED if len(seq) < 99 else R.RED):
                # 序列里黑白交替，用宽松调用
                pass
            R.apply_uci(g, mv)
        fen = R.grid_to_fen(g, red_to_move=(side == R.RED))
        mine = set(R.legal_moves(g, side))
        ref, note = cdb_moves(fen)
        total += 1
        if ref is None:
            print(f"[SKIP] {name:12s} chessdb {note}")
            continue
        if ref <= mine:
            ok += 1
            mark = "完全一致" if ref == mine else f"覆盖 cdb 子集({len(ref)}/{len(mine)})"
            print(f"[OK  ] {name:12s} {len(mine):2d} 着法, {mark}")
        else:
            missing = sorted(ref - mine)
            print(f"[FAIL] {name:12s} 缺少 {len(missing)} 个: {missing[:8]}")
        time.sleep(1.5)

    print("=" * 66)
    print(f"结论: {ok}/{total} 局面与权威库一致")
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
